from __future__ import annotations

import hmac
import os
import time
import uuid
from collections import defaultdict, deque
from typing import Any

from .errors import err

REQUESTS: dict[str, deque[float]] = defaultdict(deque)


def _now() -> float:
    return time.time()


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = int(str(raw).strip())
    except ValueError:
        return default
    return value if value > 0 else default


def _check_rate_limit(tool_name: str, limit: int, window: int, request_id: str) -> dict | None:
    dq = REQUESTS[tool_name]
    ts = _now()
    while dq and dq[0] < ts - window:
        dq.popleft()
    if len(dq) >= limit:
        return err(
            "RATE_LIMITED",
            f"Too many requests for {tool_name}",
            request_id=request_id,
            retry_after_sec=window,
        )
    dq.append(ts)
    return None


def reset_rate_limits() -> None:
    """Clear in-memory rate-limit state (intended for tests)."""
    REQUESTS.clear()


def _tokens_equal(provided: str, expected: str) -> bool:
    """Constant-time compare that accepts non-ASCII tokens."""
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def request_context(tool_name: str, *args: Any) -> dict:
    request_id = str(uuid.uuid4())[:8]

    max_chars = _env_int("CYBER_MCP_MAX_CHARS", 12000)
    limit = _env_int("CYBER_MCP_RATE_LIMIT", 60)
    window = _env_int("CYBER_MCP_RATE_WINDOW_SEC", 60)

    # Reject oversized payloads before auth/rate bookkeeping work grows.
    total_chars = sum(len(str(a)) for a in args)
    if total_chars > max_chars:
        return err(
            "REQUEST_TOO_LARGE",
            f"Request exceeds char limit ({max_chars})",
            request_id=request_id,
        )

    # Count every accepted-size attempt (including auth failures) toward the limit.
    rate_err = _check_rate_limit(tool_name, limit, window, request_id)
    if rate_err is not None:
        return rate_err

    token_required = os.getenv("CYBER_MCP_AUTH_REQUIRED", "false").lower() == "true"
    expected = os.getenv("CYBER_MCP_API_TOKEN", "") or ""
    provided = os.getenv("CYBER_MCP_CLIENT_TOKEN", "") or ""

    if token_required:
        if not expected:
            return err(
                "AUTH_CONFIG_ERROR",
                "CYBER_MCP_API_TOKEN is required when auth is enabled",
                request_id=request_id,
            )
        # Constant-time compare; reject empty client token explicitly.
        if not provided or not _tokens_equal(provided, expected):
            return err(
                "UNAUTHORIZED",
                "Invalid or missing CYBER_MCP_CLIENT_TOKEN",
                request_id=request_id,
            )

    return {"ok": True, "request_id": request_id}
