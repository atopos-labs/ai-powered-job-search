"""Build the Chrome extension ZIP from its reviewed runtime files."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
from zipfile import ZipFile, ZipInfo


EXTENSION_DIR = Path(__file__).resolve().parents[2] / "extension"
EXTENSION_ID = "ckkbfnhlhiklpnepebgmgblcoeknkgnh"
ICONS = {str(size): f"icons/compass-{size}.png" for size in (16, 32, 48, 128)}
RUNTIME_FILES = (
    "manifest.json",
    "popup.css",
    "popup.html",
    "popup.js",
    "service-worker.js",
    *ICONS.values(),
)
MANIFEST_POLICY = {
    "manifest_version": 3,
    "permissions": ["activeTab", "storage", "scripting"],
    "host_permissions": ["http://127.0.0.1/*", "http://localhost/*"],
    "background": {"service_worker": "service-worker.js"},
    "icons": ICONS,
    "action": {
        "default_title": "Job Search Companion",
        "default_popup": "popup.html",
        "default_icon": {size: ICONS[size] for size in ("16", "32")},
    },
}


def validate_store_id(value: str) -> str:
    if re.fullmatch(r"[a-p]{32}", value) is None:
        raise ValueError("Use the 32-letter Chrome Web Store item ID from the Developer Dashboard.")
    return value


def configured_store_id(root: Path) -> str | None:
    value = os.environ.get("MISSION_CONTROL_CHROME_STORE_ID")
    if value is None:
        try:
            value = (root / "chrome-store-id.txt").read_text(encoding="ascii").strip()
        except FileNotFoundError:
            return None
    return validate_store_id(value) if value else None


def _validated_version(blob: bytes) -> str:
    manifest = json.loads(blob)
    expected_fields = MANIFEST_POLICY.keys() | {"name", "description", "version", "key"}
    if not isinstance(manifest, dict) or manifest.keys() != expected_fields:
        raise ValueError("Extension manifest fields do not match the package policy.")
    if any(manifest[field] != value for field, value in MANIFEST_POLICY.items()):
        raise ValueError("Extension manifest permissions or entry points changed.")

    version = manifest["version"]
    if not isinstance(version, str) or not re.fullmatch(r"(0|[1-9][0-9]{0,4})(\.(0|[1-9][0-9]{0,4})){0,3}", version):
        raise ValueError("Extension manifest version is invalid.")
    version_parts = [int(part) for part in version.split(".")]
    if not any(version_parts) or max(version_parts) > 65535:
        raise ValueError("Extension manifest version is outside Chrome's supported range.")

    key = manifest["key"]
    if not isinstance(key, str):
        raise ValueError("Extension manifest key must be a string.")
    digest = hashlib.sha256(base64.b64decode(key, validate=True)).hexdigest()[:32]
    extension_id = digest.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
    if extension_id != EXTENSION_ID:
        raise ValueError("Extension manifest key changed the stable extension ID.")
    if any(not isinstance(manifest[field], str) or not manifest[field].strip() for field in ("name", "description")):
        raise ValueError("Extension manifest name and description are required.")
    return version


def _is_filesystem_link(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def build_extension_zip(source: Path = EXTENSION_DIR, *, chrome_store: bool = False) -> tuple[str, bytes]:
    """Return a versioned filename and deterministic ZIP with manifest at the root."""
    if _is_filesystem_link(source):
        raise ValueError("Extension source cannot be a filesystem link.")
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        for name in sorted(RUNTIME_FILES):
            path = source / name
            if not path.is_file():
                raise ValueError(f"Extension runtime file is missing: {name}")
            if any(_is_filesystem_link(entry) for entry in (path.parent, path)):
                raise ValueError(f"Extension runtime file cannot be a filesystem link: {name}")
            blob = path.read_bytes()
            if not blob:
                raise ValueError(f"Extension runtime file is empty: {name}")
            if name == "manifest.json":
                version = _validated_version(blob)
                if chrome_store:
                    # The Chrome Web Store assigns the listing's signing identity.
                    manifest = json.loads(blob)
                    manifest.pop("key")
                    blob = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, blob)
    suffix = "-chrome-web-store" if chrome_store else ""
    return f"job-search-companion-{version}{suffix}.zip", output.getvalue()
