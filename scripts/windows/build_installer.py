"""Build the Windows testing installer from the pinned upstream runtime packages."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

from backend.services.extension_package import RUNTIME_FILES, validate_store_id

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "build/windows-tools"
PYTHON_ZIP = "python-3.14.7-embed-amd64.zip"
NODE_ZIP = "node-v24.23.0-win-x64.zip"
INNO_EXE = "innosetup-6.7.3.exe"
GERMAN_SNAPSHOT = "pipeline/defaults/sponsor_evidence/bulk/DE.json"


def artifact(name, url, sha256):
    path = TOOLS / name
    if not path.exists():
        with urlopen(url, timeout=60) as response, tempfile.NamedTemporaryFile(
            dir=TOOLS, delete=False
        ) as download:
            pending = Path(download.name)
            try:
                shutil.copyfileobj(response, download)
            except BaseException:
                download.close()
                pending.unlink()
                raise
        pending.replace(path)
    with path.open("rb") as archive:
        actual = hashlib.file_digest(archive, "sha256").hexdigest()
    if actual != sha256:
        raise RuntimeError(f"SHA-256 mismatch for {path}. Remove the cache file before retrying.")
    return path


def copy_tracked_files(destination, *paths, exclude=()):
    files = subprocess.check_output(["git", "ls-files", "-z", "--", *paths], cwd=ROOT)
    files = files.decode("utf-8").rstrip("\0").split("\0")
    for name in files:
        if name in exclude:
            continue
        source = ROOT / name
        if source.resolve() != source or not source.is_file():
            raise RuntimeError(f"Installer source must be a regular file: {name}")
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def build(chrome_store_id=None):
    if sys.platform != "win32" or sys.version_info[:2] != (3, 14) or platform.machine().upper() != "AMD64":
        raise SystemExit("Build with 64-bit Python 3.14 on Windows.")
    TOOLS.mkdir(parents=True, exist_ok=True)
    python_zip = artifact(PYTHON_ZIP, f"https://www.python.org/ftp/python/3.14.7/{PYTHON_ZIP}",
                          "d297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15")
    node_zip = artifact(NODE_ZIP, f"https://nodejs.org/dist/v24.23.0/{NODE_ZIP}",
                        "7f8cb5585b380e593928948c25f94dedea987f5f5a8d51fbbf3b2a1511cc8772")
    inno = artifact(INNO_EXE, f"https://github.com/jrsoftware/issrc/releases/download/is-6_7_3/{INNO_EXE}",
                    "9c73c3bae7ed48d44112a0f48e66742c00090bdb5bef71d9d3c056c66e97b732")
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    # The frontend linter respects Git ignore rules, including this repo's build/ directory.
    with tempfile.TemporaryDirectory(prefix="job-search-installer-build-") as temporary:
        work = Path(temporary)
        payload = work / "payload"
        app = payload / "app"
        python = payload / "runtime/python"
        node = payload / "runtime/node"
        compiler = work / "compiler"
        subprocess.run([str(inno), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                        "/CURRENTUSER", "/PORTABLE=1", f"/DIR={compiler}"], check=True, cwd=work)

        with ZipFile(python_zip) as archive:
            archive.extractall(python)
        (python / "python314._pth").write_text(
            "python314.zip\n.\nLib/site-packages\n../../app\nimport site\n", encoding="ascii",
        )
        with ZipFile(node_zip) as archive:
            archive.extractall(work)
        shutil.move(str(work / NODE_ZIP.removesuffix(".zip")), str(node))

        subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                        "--only-binary=:all:", "--target", str(python / "Lib/site-packages"),
                        "-r", str(ROOT / "backend/requirements.lock.txt")], check=True)
        copy_tracked_files(app, "backend", "pipeline", "scripts/launcher.py", "LICENSE",
                           exclude={GERMAN_SNAPSHOT})
        copy_tracked_files(app, *(f"extension/{name}" for name in RUNTIME_FILES))
        if chrome_store_id:
            (app / "chrome-store-id.txt").write_text(chrome_store_id + "\n", encoding="ascii")

        frontend = work / "frontend"
        copy_tracked_files(work, "frontend")
        env = {**os.environ, "PATH": f"{node}{os.pathsep}{os.environ['PATH']}"}
        env["VITE_MISSION_CONTROL_CHROME_STORE_ID"] = chrome_store_id or ""
        npm = [str(node / "node.exe"), str(node / "node_modules/npm/bin/npm-cli.js")]
        subprocess.run([*npm, "ci"], cwd=frontend, env=env, check=True)
        subprocess.run([*npm, "run", "build"], cwd=frontend, env=env, check=True)
        shutil.copytree(frontend / "dist", app / "frontend/dist")
        package_lock = json.loads((frontend / "package-lock.json").read_text(encoding="utf-8"))
        for name, package in package_lock["packages"].items():
            if name.startswith("node_modules/") and not package.get("dev"):
                for notice in (frontend / name).iterdir():
                    if notice.is_file() and notice.name.upper().startswith(("LICENSE", "LICENCE", "NOTICE")):
                        target = app / "frontend/licenses" / name / notice.name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(notice, target)

        png = (app / "extension/icons/compass-128.png").read_bytes()
        icon = payload / "JobSearch.ico"
        icon.write_bytes(struct.pack("<HHHBBBBHHII", 0, 1, 1, 128, 128, 0, 0, 1, 32, len(png), 22) + png)
        csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([str(csc), "/nologo", "/target:winexe", f"/win32icon:{icon}",
                        f"/out:{payload / 'Job Search.exe'}", str(ROOT / "scripts/windows/JobSearchLauncher.cs")],
                       check=True)
        version = json.loads((app / "extension/manifest.json").read_text(encoding="utf-8"))["version"]
        subprocess.run([str(compiler / "ISCC.exe"), "/Qp", f"/DPayload={payload}", f"/DVersion={version}",
                        f"/O{work}", str(ROOT / "scripts/windows/JobSearch.iss")], check=True)
        installer = f"Job-Search-Setup-{version}-x64.exe"
        pending = output / (installer + ".tmp")
        shutil.copy2(work / installer, pending)
        pending.replace(output / installer)
    print(f"Built {output / installer}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome-store-id", help="Enable the assigned Chrome Web Store item ID")
    arguments = parser.parse_args()
    try:
        store_id = validate_store_id(arguments.chrome_store_id) if arguments.chrome_store_id else None
    except ValueError as exc:
        parser.error(str(exc))
    build(store_id)
