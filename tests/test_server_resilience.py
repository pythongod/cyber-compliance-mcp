from cyber_compliance_mcp import server


def test_run_tool_attaches_request_id(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "false")
    monkeypatch.delenv("CYBER_MCP_POLICY_ENFORCE", raising=False)

    out = server._run_tool("get_framework_overview", lambda: {"ok": True, "framework": "nist_csf"}, "nist_csf")
    assert out["ok"] is True
    assert "request_id" in out


def test_run_tool_masks_internal_exceptions(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "false")
    monkeypatch.delenv("CYBER_MCP_POLICY_ENFORCE", raising=False)

    def boom():
        raise RuntimeError("secret db path /var/lib/secret.db")

    out = server._run_tool("get_assessment", boom, "a1")
    assert out["ok"] is False
    assert out["error"]["code"] == "INTERNAL_ERROR"
    assert out["error"]["message"] == "Unexpected server error"
    assert "secret" not in out["error"]["message"]
    assert "request_id" in out["error"]


def test_run_tool_attaches_request_id_to_domain_errors(monkeypatch):
    monkeypatch.setenv("CYBER_MCP_AUTH_REQUIRED", "false")
    monkeypatch.delenv("CYBER_MCP_POLICY_ENFORCE", raising=False)

    out = server._run_tool(
        "get_framework_overview",
        lambda: {"ok": False, "error": {"code": "INVALID_FRAMEWORK", "message": "bad"}},
        "nope",
    )
    assert out["ok"] is False
    assert out["error"]["code"] == "INVALID_FRAMEWORK"
    assert "request_id" in out["error"]
