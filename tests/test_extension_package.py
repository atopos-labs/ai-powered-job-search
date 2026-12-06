"""The local Chrome download contains only the approved runtime files."""

import io
import json
import shutil
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.services.extension_package import EXTENSION_DIR, RUNTIME_FILES, build_extension_zip, configured_store_id


def test_package_is_repeatable_and_excludes_local_files(tmp_path):
    source = tmp_path / "extension"
    shutil.copytree(EXTENSION_DIR, source, ignore=shutil.ignore_patterns("dist"))
    (source / "local-fixture.txt").write_text("disposable fixture", encoding="utf-8")
    (source / "icons" / "local-fixture.png").write_bytes(b"disposable fixture")

    name, content = build_extension_zip(source)
    assert (name, content) == build_extension_zip()
    with ZipFile(io.BytesIO(content)) as archive:
        assert archive.testzip() is None
        assert archive.namelist() == sorted(RUNTIME_FILES)
        manifest = json.loads(archive.read("manifest.json"))
        assert name == f"job-search-companion-{manifest['version']}.zip"
        assert manifest["name"] == manifest["action"]["default_title"] == "Job Search Companion"
        assert {manifest["background"]["service_worker"], manifest["action"]["default_popup"],
                *manifest["icons"].values()}.issubset(archive.namelist())


def test_package_rejects_permissions_drift_and_missing_runtime(tmp_path):
    source = tmp_path / "extension"
    shutil.copytree(EXTENSION_DIR, source, ignore=shutil.ignore_patterns("dist"))
    manifest_path = source / "manifest.json"
    original = manifest_path.read_bytes()
    manifest = json.loads(original)
    manifest["host_permissions"].append("https://example.test/*")
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="permissions"):
        build_extension_zip(source)

    manifest_path.write_bytes(original)
    (source / "popup.js").unlink()
    with pytest.raises(ValueError, match="missing: popup.js"):
        build_extension_zip(source)


def test_store_package_preserves_runtime_and_permissions_without_unpackaged_identity():
    _, local = build_extension_zip()
    store_name, store = build_extension_zip(chrome_store=True)
    assert (store_name, store) == build_extension_zip(chrome_store=True)
    with ZipFile(io.BytesIO(local)) as local_zip, ZipFile(io.BytesIO(store)) as store_zip:
        assert store_zip.testzip() is None
        assert store_zip.namelist() == local_zip.namelist()
        expected = json.loads(local_zip.read("manifest.json"))
        expected.pop("key")
        assert json.loads(store_zip.read("manifest.json")) == expected
        assert store_name == f"job-search-companion-{expected['version']}-chrome-web-store.zip"
        assert all(store_zip.read(name) == local_zip.read(name) for name in RUNTIME_FILES if name != "manifest.json")


def test_configured_store_id_reads_only_explicit_valid_identity(tmp_path, monkeypatch):
    monkeypatch.delenv("MISSION_CONTROL_CHROME_STORE_ID", raising=False)
    assert configured_store_id(tmp_path) is None
    (tmp_path / "chrome-store-id.txt").write_text("b" * 32 + "\n", encoding="ascii")
    assert configured_store_id(tmp_path) == "b" * 32
    monkeypatch.setenv("MISSION_CONTROL_CHROME_STORE_ID", "untrusted")
    with pytest.raises(ValueError, match="item ID"):
        configured_store_id(tmp_path)


def test_local_download_matches_offline_package():
    filename, content = build_extension_zip()
    client = TestClient(main.app, base_url="http://127.0.0.1:8050")
    try:
        response = client.get("/api/extension/download", headers={"Referer": "http://127.0.0.1:8050/"})
        forbidden = client.get("/api/extension/download", headers={"Origin": "https://example.test"})
    finally:
        client.close()

    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/zip"
    assert response.headers["Content-Disposition"] == f'attachment; filename="{filename}"'
    assert response.headers["Cache-Control"] == "no-store"
    assert response.content == content
    assert forbidden.status_code == 403
