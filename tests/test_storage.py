import json
import os
import stat
from pathlib import Path

from cyber_compliance_mcp import storage
from cyber_compliance_mcp.storage_backend import JsonFileStorageBackend


def test_storage_crud(tmp_path: Path, monkeypatch):
    db = tmp_path / "db.json"
    monkeypatch.setattr(storage, "DEFAULT_DB", db)

    c = storage.create_assessment("a1", "nist_csf")
    assert c["ok"] is True
    assert c["assessment_id"] == "a1"

    u = storage.update_control_status("a1", "GV.OV-01", "implemented")
    assert u["ok"] is True
    assert u["statuses"]["GV.OV-01"] == "implemented"

    g = storage.get_assessment("a1")
    assert g["ok"] is True
    assert g["assessment_id"] == "a1"

    lst = storage.list_assessments()
    assert lst["ok"] is True
    assert len(lst["assessments"]) == 1


def test_storage_validation_errors(tmp_path: Path, monkeypatch):
    db = tmp_path / "db.json"
    monkeypatch.setattr(storage, "DEFAULT_DB", db)

    bad = storage.create_assessment("", "nist_csf")
    assert bad["error"]["code"] == "INVALID_ASSESSMENT_ID"

    storage.create_assessment("ok-id", "nist_csf")
    bad2 = storage.update_control_status("ok-id", "", "implemented")
    assert bad2["error"]["code"] == "INVALID_CONTROL"

    bad3 = storage.update_control_status("ok-id", "GV.OV-01", "nope")
    assert bad3["error"]["code"] == "INVALID_STATUS"


def test_storage_env_path_backend(tmp_path: Path, monkeypatch):
    db = tmp_path / "env-db.json"
    monkeypatch.setenv("CYBER_MCP_DB_PATH", str(db))
    out = storage.create_assessment("env-id", "nist_csf")
    assert out["ok"] is True
    assert db.exists()


def test_storage_compact(tmp_path: Path, monkeypatch):
    db = tmp_path / "compact.json"
    monkeypatch.setenv("CYBER_MCP_DB_PATH", str(db))
    storage.create_assessment("c1", "nist_csf")
    out = storage.compact_storage()
    assert out["ok"] is True


def test_storage_schema_version_and_migration(tmp_path: Path):
    db = tmp_path / "legacy.json"
    db.write_text(json.dumps({"assessments": {"a": {"assessment_id": "a", "framework": "nist_csf"}}}), encoding="utf-8")

    backend = JsonFileStorageBackend(db)
    data = backend.load()

    assert data["schema_version"] == 1
    assert "statuses" in data["assessments"]["a"]


def test_create_assessment_rejects_unknown_framework(tmp_path: Path, monkeypatch):
    db = tmp_path / "db.json"
    monkeypatch.setattr(storage, "DEFAULT_DB", db)
    out = storage.create_assessment("fw1", "not-a-framework")
    assert out["ok"] is False
    assert out["error"]["code"] == "INVALID_FRAMEWORK"


def test_update_control_rejects_oversized_control_name(tmp_path: Path, monkeypatch):
    db = tmp_path / "db.json"
    monkeypatch.setattr(storage, "DEFAULT_DB", db)
    storage.create_assessment("c1", "nist_csf")
    out = storage.update_control_status("c1", "x" * 300, "implemented")
    assert out["ok"] is False
    assert out["error"]["code"] == "INVALID_CONTROL"


def test_json_update_is_atomic_under_lock(tmp_path: Path):
    db = tmp_path / "atomic.json"
    backend = JsonFileStorageBackend(db)

    def mutator(data):
        data.setdefault("assessments", {})["m1"] = {
            "assessment_id": "m1",
            "framework": "nist_csf",
            "statuses": {},
        }
        return "done"

    assert backend.update(mutator) == "done"
    loaded = backend.load()
    assert "m1" in loaded["assessments"]


def test_json_backend_rejects_corrupt_file(tmp_path: Path):
    db = tmp_path / "corrupt.json"
    db.write_text("{not-json", encoding="utf-8")
    backend = JsonFileStorageBackend(db)
    try:
        backend.load()
        assert False, "expected ValueError for corrupt DB"
    except ValueError as exc:
        assert "Corrupt" in str(exc)


def test_json_write_preserves_existing_file_mode(tmp_path: Path):
    db = tmp_path / "mode.json"
    db.write_text(json.dumps({"schema_version": 1, "assessments": {}}), encoding="utf-8")
    os.chmod(db, 0o644)

    backend = JsonFileStorageBackend(db)
    backend.save({"schema_version": 1, "assessments": {"a": {"assessment_id": "a"}}})

    assert stat.S_IMODE(db.stat().st_mode) == 0o644


def test_json_write_preserves_group_readable_mode(tmp_path: Path):
    db = tmp_path / "group.json"
    db.write_text(json.dumps({"schema_version": 1, "assessments": {}}), encoding="utf-8")
    os.chmod(db, 0o640)

    backend = JsonFileStorageBackend(db)
    backend.save({"schema_version": 1, "assessments": {}})

    assert stat.S_IMODE(db.stat().st_mode) == 0o640


def test_failed_json_update_does_not_create_empty_db(tmp_path: Path, monkeypatch):
    db = tmp_path / "missing.json"
    monkeypatch.setattr(storage, "DEFAULT_DB", db)

    out = storage.update_control_status("no-such", "GV.OV-01", "implemented")
    assert out["ok"] is False
    assert out["error"]["code"] == "ASSESSMENT_NOT_FOUND"
    assert not db.exists()


def test_failed_json_backend_update_does_not_create_empty_db(tmp_path: Path):
    db = tmp_path / "absent.json"
    backend = JsonFileStorageBackend(db)

    def mutator(data):
        return {"ok": False, "error": {"code": "NOPE", "message": "failed"}}

    result = backend.update(mutator)
    assert result["ok"] is False
    assert not db.exists()


def test_failed_json_serialization_does_not_create_empty_db(tmp_path: Path):
    db = tmp_path / "serialize.json"
    backend = JsonFileStorageBackend(db)

    def mutator(data):
        data["assessments"]["bad"] = object()
        return True

    try:
        backend.update(mutator)
        assert False, "expected serialization failure"
    except TypeError:
        pass
    assert not db.exists()


def test_failed_json_update_leaves_existing_db_unchanged(tmp_path: Path, monkeypatch):
    db = tmp_path / "existing.json"
    monkeypatch.setattr(storage, "DEFAULT_DB", db)
    created = storage.create_assessment("keep-me", "nist_csf")
    assert created["ok"] is True
    before = db.read_text(encoding="utf-8")

    out = storage.update_control_status("missing", "GV.OV-01", "implemented")
    assert out["ok"] is False
    assert db.read_text(encoding="utf-8") == before
