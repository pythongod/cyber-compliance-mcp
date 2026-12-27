from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Dict, TypeVar

from .core import FRAMEWORK_CONTROLS
from .errors import err, ok
from .storage_backend import JsonFileStorageBackend, StorageBackend, get_backend

DEFAULT_DB = Path("assessments-db.json")
ALLOWED_STATUSES = {"implemented", "partial", "missing"}
ASSESSMENT_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{1,63}$")
MAX_CONTROL_LEN = 256

T = TypeVar("T")


def _validate_assessment_id(assessment_id: str) -> Dict[str, Any] | None:
    if not assessment_id or not str(assessment_id).strip():
        return err("INVALID_ASSESSMENT_ID", "assessment_id cannot be empty")
    if not ASSESSMENT_ID_RE.match(str(assessment_id)):
        return err(
            "INVALID_ASSESSMENT_ID",
            "assessment_id must match ^[a-zA-Z0-9][a-zA-Z0-9._:-]{1,63}$",
        )
    return None


def _validate_control(control: str) -> Dict[str, Any] | None:
    if not control or not str(control).strip():
        return err("INVALID_CONTROL", "control cannot be empty")
    if len(str(control)) > MAX_CONTROL_LEN:
        return err(
            "INVALID_CONTROL",
            f"control exceeds max length ({MAX_CONTROL_LEN})",
        )
    return None


def _validate_status(status: str) -> Dict[str, Any] | None:
    normalized = str(status).lower().strip()
    if normalized not in ALLOWED_STATUSES:
        return err(
            "INVALID_STATUS",
            f"Unsupported status: {status}",
            allowed=sorted(ALLOWED_STATUSES),
        )
    return None


def _backend(path: Path | None = None) -> StorageBackend:
    if path is not None:
        return JsonFileStorageBackend(path)
    # Preserve testability via monkeypatching DEFAULT_DB; if env path is set,
    # JsonFileStorageBackend() will use it.
    if DEFAULT_DB != Path("assessments-db.json"):
        return JsonFileStorageBackend(DEFAULT_DB)
    return get_backend()


def _load_db(path: Path | None = None) -> Dict[str, Any]:
    return _backend(path).load()


def _save_db(data: Dict[str, Any], path: Path | None = None) -> None:
    _backend(path).save(data)


def _update_db(mutator: Callable[[Dict[str, Any]], T], path: Path | None = None) -> T:
    return _backend(path).update(mutator)


def create_assessment(assessment_id: str, framework: str, org_type: str = "saas") -> Dict[str, Any]:
    bad_id = _validate_assessment_id(assessment_id)
    if bad_id:
        return bad_id
    if not framework or not str(framework).strip():
        return err("INVALID_FRAMEWORK", "framework cannot be empty")
    fw = str(framework).strip().lower()
    if fw not in FRAMEWORK_CONTROLS:
        return err(
            "INVALID_FRAMEWORK",
            f"Unsupported framework: {framework}",
            allowed=sorted(FRAMEWORK_CONTROLS.keys()),
        )
    if not org_type or not str(org_type).strip():
        return err("INVALID_ORG_TYPE", "org_type cannot be empty")

    def mutator(db: Dict[str, Any]) -> Dict[str, Any]:
        assessments = db.setdefault("assessments", {})
        if assessment_id in assessments:
            return err("ASSESSMENT_EXISTS", "assessment already exists", assessment_id=assessment_id)

        assessments[assessment_id] = {
            "assessment_id": assessment_id,
            "framework": fw,
            "org_type": str(org_type).strip(),
            "statuses": {},
        }
        return ok(assessments[assessment_id])

    return _update_db(mutator)


def update_control_status(assessment_id: str, control: str, status: str) -> Dict[str, Any]:
    bad_id = _validate_assessment_id(assessment_id)
    if bad_id:
        return bad_id
    bad_control = _validate_control(control)
    if bad_control:
        return bad_control
    bad_status = _validate_status(status)
    if bad_status:
        return bad_status

    normalized_status = str(status).lower().strip()
    control_key = str(control).strip()

    def mutator(db: Dict[str, Any]) -> Dict[str, Any]:
        assessments = db.setdefault("assessments", {})
        entry = assessments.get(assessment_id)
        if not entry:
            return err("ASSESSMENT_NOT_FOUND", "assessment not found", assessment_id=assessment_id)

        entry.setdefault("statuses", {})[control_key] = normalized_status
        return ok(entry)

    return _update_db(mutator)


def get_assessment(assessment_id: str) -> Dict[str, Any]:
    bad_id = _validate_assessment_id(assessment_id)
    if bad_id:
        return bad_id

    db = _load_db()
    entry = db.get("assessments", {}).get(assessment_id)
    if not entry:
        return err("ASSESSMENT_NOT_FOUND", "assessment not found", assessment_id=assessment_id)
    return ok(entry)


def list_assessments() -> Dict[str, Any]:
    db = _load_db()
    return ok({"assessments": list(db.get("assessments", {}).values())})


def compact_storage() -> Dict[str, Any]:
    backend = get_backend()
    return backend.compact()
