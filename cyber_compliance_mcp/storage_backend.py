from __future__ import annotations

import json
import os
import sqlite3
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Protocol, TypeVar

CURRENT_SCHEMA_VERSION = 1
T = TypeVar("T")


class StorageBackend(Protocol):
    def load(self) -> Dict[str, Any]: ...

    def save(self, data: Dict[str, Any]) -> None: ...

    def update(self, mutator: Callable[[Dict[str, Any]], T]) -> T: ...

    def compact(self) -> Dict[str, Any]: ...


@contextmanager
def _advisory_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    f = lock_path.open("a+")
    locked = False
    try:
        try:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            locked = True
        except ImportError:
            # Platforms without fcntl (e.g. Windows) skip advisory locking.
            pass
        except OSError:
            # Locking unavailable; proceed without it rather than failing closed on I/O.
            pass
        yield
    finally:
        if locked:
            try:
                import fcntl

                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except (ImportError, OSError):
                pass
        f.close()


def _mutator_failed(result: Any) -> bool:
    return isinstance(result, dict) and result.get("ok") is False


def _default_file_mode() -> int:
    current = os.umask(0)
    os.umask(current)
    return 0o666 & ~current


def _target_file_mode(path: Path) -> int:
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        return _default_file_mode()


def _atomic_write_text(path: Path, text: str) -> None:
    """Write via temp file + replace to avoid truncated JSON on crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = _target_file_mode(path)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


class JsonFileStorageBackend:
    def __init__(self, path: str | Path | None = None) -> None:
        env_path = os.getenv("CYBER_MCP_DB_PATH")
        self.path = Path(path or env_path or "assessments-db.json")
        self.lock_path = Path(str(self.path) + ".lock")

    def _normalize(self, data: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(data, dict):
            data = {}
        data.setdefault("assessments", {})
        current = int(data.get("schema_version", 0) or 0)
        if current < CURRENT_SCHEMA_VERSION:
            data = self._migrate(data)
        else:
            data.setdefault("schema_version", CURRENT_SCHEMA_VERSION)
        return data

    def _migrate(self, data: Dict[str, Any]) -> Dict[str, Any]:
        data.setdefault("assessments", {})
        for _, entry in list(data["assessments"].items()):
            if not isinstance(entry, dict):
                continue
            entry.setdefault("statuses", {})
            if not isinstance(entry["statuses"], dict):
                entry["statuses"] = {}
        data["schema_version"] = CURRENT_SCHEMA_VERSION
        return data

    def _read_unlocked(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {"schema_version": CURRENT_SCHEMA_VERSION, "assessments": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Corrupt assessments database at {self.path.name}") from exc
        normalized = self._normalize(data)
        if normalized.get("schema_version") != data.get("schema_version"):
            _atomic_write_text(self.path, json.dumps(normalized, indent=2))
        return normalized

    def _write_unlocked(self, data: Dict[str, Any]) -> None:
        normalized = self._normalize(data)
        payload = json.dumps(normalized, indent=2)
        _atomic_write_text(self.path, payload)

    def load(self) -> Dict[str, Any]:
        with _advisory_lock(self.lock_path):
            return self._read_unlocked()

    def save(self, data: Dict[str, Any]) -> None:
        with _advisory_lock(self.lock_path):
            self._write_unlocked(data)

    def update(self, mutator: Callable[[Dict[str, Any]], T]) -> T:
        """Apply a read-modify-write under a single advisory lock."""
        with _advisory_lock(self.lock_path):
            data = self._read_unlocked()
            result = mutator(data)
            if _mutator_failed(result):
                return result
            self._write_unlocked(data)
            return result

    def compact(self) -> Dict[str, Any]:
        data = self.load()
        self.save(data)
        return {"ok": True, "backend": "json", "path": str(self.path)}


class SQLiteStorageBackend:
    def __init__(self, path: str | Path | None = None) -> None:
        env_path = os.getenv("CYBER_MCP_DB_PATH")
        self.path = Path(path or env_path or "assessments.db")

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.path), timeout=30)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=30000;")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)"
        )
        return conn

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _normalize(self, data: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(data, dict):
            data = {}
        data.setdefault("assessments", {})
        current = int(data.get("schema_version", 0) or 0)
        if current < CURRENT_SCHEMA_VERSION:
            data.setdefault("assessments", {})
            for _, entry in list(data["assessments"].items()):
                if not isinstance(entry, dict):
                    continue
                entry.setdefault("statuses", {})
                if not isinstance(entry["statuses"], dict):
                    entry["statuses"] = {}
            data["schema_version"] = CURRENT_SCHEMA_VERSION
        else:
            data.setdefault("schema_version", CURRENT_SCHEMA_VERSION)
        return data

    def _load_conn(self, conn: sqlite3.Connection) -> Dict[str, Any]:
        row = conn.execute("SELECT v FROM kv WHERE k='db' LIMIT 1").fetchone()
        if not row:
            return {"schema_version": CURRENT_SCHEMA_VERSION, "assessments": {}}
        try:
            data = json.loads(row[0])
        except json.JSONDecodeError as exc:
            raise ValueError(f"Corrupt assessments database at {self.path.name}") from exc
        return self._normalize(data)

    def _begin_immediate(self, conn: sqlite3.Connection) -> None:
        if conn.in_transaction:
            conn.commit()
        conn.execute("BEGIN IMMEDIATE")

    def load(self) -> Dict[str, Any]:
        with self._conn() as conn:
            return self._load_conn(conn)

    def save(self, data: Dict[str, Any]) -> None:
        normalized = self._normalize(data)
        with self._conn() as conn:
            self._begin_immediate(conn)
            conn.execute(
                "INSERT OR REPLACE INTO kv(k,v) VALUES('db',?)",
                (json.dumps(normalized),),
            )

    def update(self, mutator: Callable[[Dict[str, Any]], T]) -> T:
        """Apply a read-modify-write inside one IMMEDIATE SQLite transaction."""
        with self._conn() as conn:
            self._begin_immediate(conn)
            data = self._load_conn(conn)
            result = mutator(data)
            if _mutator_failed(result):
                return result
            normalized = self._normalize(data)
            conn.execute(
                "INSERT OR REPLACE INTO kv(k,v) VALUES('db',?)",
                (json.dumps(normalized),),
            )
            return result

    def compact(self) -> Dict[str, Any]:
        with self._conn() as conn:
            conn.execute("VACUUM")
        return {"ok": True, "backend": "sqlite", "path": str(self.path)}


def get_backend() -> StorageBackend:
    kind = os.getenv("CYBER_MCP_BACKEND", "json").strip().lower()
    if kind == "sqlite":
        return SQLiteStorageBackend()
    return JsonFileStorageBackend()
