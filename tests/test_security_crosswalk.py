import pytest

from cyber_compliance_mcp.crosswalk import get_framework_crosswalk
from cyber_compliance_mcp.security import request_context, reset_rate_limits


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    reset_rate_limits()
    yield
    reset_rate_limits()


def test_crosswalk_ok():
    out = get_framework_crosswalk("access_control")
    assert out["ok"] is True
    assert "nist_csf" in out["mapping"]


def test_crosswalk_bad_topic():
    out = get_framework_crosswalk("weird")
    assert out["ok"] is False
    assert out["error"]["code"] == "INVALID_TOPIC"


def test_request_context_auth_and_limits(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "true")
    monkeypatch.setenv("CYBER_MCP_API_TOKEN", "secret")
    monkeypatch.setenv("CYBER_MCP_CLIENT_TOKEN", "wrong")
    out = request_context("x", "a")
    assert out["ok"] is False
    assert out["error"]["code"] == "UNAUTHORIZED"


def test_request_context_auth_success(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "true")
    monkeypatch.setenv("CYBER_MCP_API_TOKEN", "secret")
    monkeypatch.setenv("CYBER_MCP_CLIENT_TOKEN", "secret")
    out = request_context("auth_ok", "a")
    assert out["ok"] is True
    assert "request_id" in out


def test_request_context_auth_config_error(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "true")
    monkeypatch.delenv("CYBER_MCP_API_TOKEN", raising=False)
    monkeypatch.delenv("CYBER_MCP_CLIENT_TOKEN", raising=False)
    out = request_context("auth_cfg", "a")
    assert out["ok"] is False
    assert out["error"]["code"] == "AUTH_CONFIG_ERROR"


def test_request_context_rejects_oversized_payload(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "false")
    monkeypatch.setenv("CYBER_MCP_MAX_CHARS", "10")
    out = request_context("size", "abcdefghijk")
    assert out["ok"] is False
    assert out["error"]["code"] == "REQUEST_TOO_LARGE"


def test_request_context_rate_limits_auth_failures(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "true")
    monkeypatch.setenv("CYBER_MCP_API_TOKEN", "secret")
    monkeypatch.setenv("CYBER_MCP_CLIENT_TOKEN", "wrong")
    monkeypatch.setenv("CYBER_MCP_RATE_LIMIT", "2")
    monkeypatch.setenv("CYBER_MCP_RATE_WINDOW_SEC", "60")

    assert request_context("rl", "a")["error"]["code"] == "UNAUTHORIZED"
    assert request_context("rl", "a")["error"]["code"] == "UNAUTHORIZED"
    third = request_context("rl", "a")
    assert third["ok"] is False
    assert third["error"]["code"] == "RATE_LIMITED"


def test_request_context_invalid_int_env_falls_back(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "false")
    monkeypatch.setenv("CYBER_MCP_MAX_CHARS", "not-a-number")
    monkeypatch.setenv("CYBER_MCP_RATE_LIMIT", "bad")
    monkeypatch.setenv("CYBER_MCP_RATE_WINDOW_SEC", "also-bad")
    out = request_context("ints", "ok")
    assert out["ok"] is True


def test_request_context_accepts_matching_non_ascii_tokens(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "true")
    monkeypatch.setenv("CYBER_MCP_API_TOKEN", "tökén-🔐")
    monkeypatch.setenv("CYBER_MCP_CLIENT_TOKEN", "tökén-🔐")
    out = request_context("auth_unicode_ok", "a")
    assert out["ok"] is True
    assert "request_id" in out


def test_request_context_rejects_mismatched_non_ascii_tokens(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "true")
    monkeypatch.setenv("CYBER_MCP_API_TOKEN", "tökén-🔐")
    monkeypatch.setenv("CYBER_MCP_CLIENT_TOKEN", "tökén-wrong")
    out = request_context("auth_unicode_bad", "a")
    assert out["ok"] is False
    assert out["error"]["code"] == "UNAUTHORIZED"


def test_request_context_rejects_ascii_vs_non_ascii_tokens(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "true")
    monkeypatch.setenv("CYBER_MCP_API_TOKEN", "secret")
    monkeypatch.setenv("CYBER_MCP_CLIENT_TOKEN", "sécret")
    out = request_context("auth_unicode_mixed", "a")
    assert out["ok"] is False
    assert out["error"]["code"] == "UNAUTHORIZED"
