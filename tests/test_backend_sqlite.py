from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cyber_compliance_mcp.storage_backend import SQLiteStorageBackend


def test_sqlite_backend_roundtrip(tmp_path: Path):
    db = tmp_path / "assessments.db"
    backend = SQLiteStorageBackend(db)

    data = backend.load()
    assert data["schema_version"] >= 1

    data["assessments"]["x1"] = {"assessment_id": "x1", "framework": "nist_csf", "statuses": {}}
    backend.save(data)

    loaded = backend.load()
    assert "x1" in loaded["assessments"]


def test_sqlite_compact(tmp_path: Path):
    db = tmp_path / "assessments.db"
    backend = SQLiteStorageBackend(db)
    out = backend.compact()
    assert out["ok"] is True
    assert out["backend"] == "sqlite"


def test_sqlite_update_transaction(tmp_path: Path):
    db = tmp_path / "assessments.db"
    backend = SQLiteStorageBackend(db)

    def mutator(data):
        data.setdefault("assessments", {})["t1"] = {
            "assessment_id": "t1",
            "framework": "nist_csf",
            "statuses": {"c": "partial"},
        }
        return True

    assert backend.update(mutator) is True
    loaded = backend.load()
    assert loaded["assessments"]["t1"]["statuses"]["c"] == "partial"


def test_sqlite_concurrent_updates_do_not_lose_writes(tmp_path: Path):
    db = tmp_path / "concurrent.db"
    seed = SQLiteStorageBackend(db)
    seed.save({"schema_version": 1, "assessments": {}, "counter": 0})

    workers = 20

    def worker(i: int) -> None:
        backend = SQLiteStorageBackend(db)

        def mutator(data):
            data["counter"] = int(data.get("counter", 0)) + 1
            data.setdefault("assessments", {})[f"a{i}"] = {
                "assessment_id": f"a{i}",
                "framework": "nist_csf",
                "statuses": {},
            }
            return True

        backend.update(mutator)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(worker, range(workers)))

    loaded = seed.load()
    assert loaded["counter"] == workers
    assert len(loaded["assessments"]) == workers
