"""Tests for the ALPURIS OS MCP control-plane server.

Covers the JSON-RPC 2.0 stdio protocol (initialize handshake enforcement,
tool dispatch, arg validation) and the HTTP wrapper against a stubbed city
server (in-process http.server fixture), plus an end-to-end subprocess run
of `python3 -m mcp_server.server`.
"""

import gzip
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from mcp_server import server as mcp

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STUB_INFO = {
    "metropolis_name": "Alpuris OS — Living Agent Metropolis",
    "city_name": "Alpuris",
    "version": "4.5-PRO",
    "total_citizens": 100,
    "total_sectors": 23,
    "engine": "Alpuris OS Engine by Lalith Alpuri",
}
STUB_STATE = {"tick": 42, "world_time": "09:00", "blr_tech_index": 1024.5, "economy": {}, "stocks": {}}
STUB_EVENTS = [
    {"topic": "ECONOMY", "tick": 42, "message": "Cafe sale"},
    {"topic": "WEATHER", "tick": 43, "message": "Monsoon shower"},
]
STUB_PROFILE = {"id": "AARAV", "name": "Aarav Sharma", "role": "Architect", "wallet_inr": 4200}


class _StubCityHandler(BaseHTTPRequestHandler):
    """Minimal stand-in for the Alpuris OS HTTP API. Records every request."""

    def log_message(self, fmt, *args):  # silence request logging
        pass

    def _record(self):
        parsed = urlparse(self.path)
        self.server.record.update({
            "method": self.command,
            "path": parsed.path,
            "query": {key: values[-1] for key, values in parse_qs(parsed.query).items()},
            "headers": {key.lower(): value for key, value in self.headers.items()},
        })
        return parsed

    def _respond(self, payload, status=200, extra_headers=None):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = self._record()
        if parsed.path == "/api/world/info":
            self._respond(STUB_INFO)
        elif parsed.path == "/api/state":
            if self.server.gzip_state:
                body = gzip.compress(json.dumps(STUB_STATE).encode("utf-8"))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.server.slow_state:
                time.sleep(1.0)
            self._respond(STUB_STATE)
        elif parsed.path == "/api/events/bus":
            topic = self.server.record["query"].get("topic")
            events = [event for event in STUB_EVENTS if not topic or event["topic"] == topic]
            self._respond({"events": events, "total_events": len(events)})
        elif parsed.path == "/api/citizen/profile":
            cid = self.server.record["query"].get("id", "")
            if cid.upper() == "AARAV":
                self._respond(STUB_PROFILE)
            else:
                self._respond({"error": f"Citizen {cid} not found"})
        else:
            self._respond({"status": "error", "message": "Not found"}, status=404)

    def do_POST(self):
        parsed = self._record()
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        self.server.record["body"] = json.loads(raw.decode("utf-8"))
        if parsed.path == "/api/command":
            if self.server.require_token and self.server.record["headers"].get("authorization") != f"Bearer {self.server.expected_token}":
                self._respond({"status": "error", "message": "Unauthorized"}, status=401)
                return
            self._respond({"status": "ok", "command": self.server.record["body"].get("command")})
        else:
            self._respond({"status": "error", "message": "Not found"}, status=404)


class _StubCityServer(ThreadingHTTPServer):
    daemon_threads = True


@pytest.fixture()
def stub_city():
    httpd = _StubCityServer(("127.0.0.1", 0), _StubCityHandler)
    httpd.record = {}
    httpd.slow_state = False
    httpd.gzip_state = False
    httpd.require_token = False
    httpd.expected_token = "city-secret"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture()
def initialized(monkeypatch):
    monkeypatch.setattr(mcp, "_INITIALIZED", True)


@pytest.fixture()
def mcp_env(stub_city, monkeypatch):
    monkeypatch.setattr(mcp, "ALPURIS_URL", f"http://127.0.0.1:{stub_city.server_address[1]}")
    monkeypatch.setattr(mcp, "ALPURIS_TOKEN", "")
    monkeypatch.setattr(mcp, "_INITIALIZED", True)
    return stub_city


def rpc(monkeypatch, payload):
    """Feed one JSON-RPC message to handle() and capture what it sends back."""
    sent = []
    monkeypatch.setattr(mcp, "send", lambda obj: sent.append(obj))
    mcp.handle(payload)
    return sent


def call_tool(monkeypatch, name, arguments, req_id=7):
    return rpc(monkeypatch, {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    })


def result_payload(sent):
    assert "result" in sent[0], f"expected result, got: {sent[0]}"
    return json.loads(sent[0]["result"]["content"][0]["text"])


def _fake_http(monkeypatch, calls, response=None):
    def fake(method, path, query="", body=None):
        calls.append({"method": method, "path": path, "query": query, "body": body})
        return response if response is not None else {"status": "ok"}

    monkeypatch.setattr(mcp, "_http_request", fake)


# ── JSON-RPC PROTOCOL ───────────────────────────────────────────────────────


def test_initialize_handshake(monkeypatch):
    monkeypatch.setattr(mcp, "_INITIALIZED", False)
    sent = rpc(monkeypatch, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    result = sent[0]["result"]
    assert result["protocolVersion"] == mcp.PROTOCOL_VERSION
    assert result["serverInfo"] == {"name": "alpuris-mcp", "version": "1.0.0"}
    assert result["capabilities"] == {"tools": {}}


def test_tools_rejected_before_initialize(monkeypatch):
    monkeypatch.setattr(mcp, "_INITIALIZED", False)
    sent = rpc(monkeypatch, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert sent[0]["error"]["code"] == -32002
    assert "not initialized" in sent[0]["error"]["message"].lower()
    sent = call_tool(monkeypatch, "alpuris_city_info", {})
    assert sent[0]["error"]["code"] == -32002


def test_tools_list_after_initialize(initialized, monkeypatch):
    sent = rpc(monkeypatch, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    tools = sent[0]["result"]["tools"]
    assert [tool["name"] for tool in tools] == [
        "alpuris_city_info",
        "alpuris_world_state",
        "alpuris_citizen_profile",
        "alpuris_events",
        "alpuris_command",
    ]
    for tool in tools:
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"


def test_ping_invalid_jsonrpc_and_unknown_method(initialized, monkeypatch):
    sent = rpc(monkeypatch, {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert sent[0]["result"] == {}
    sent = rpc(monkeypatch, {"jsonrpc": "1.0", "id": 2, "method": "tools/list"})
    assert sent[0]["error"]["code"] == -32600
    sent = rpc(monkeypatch, {"jsonrpc": "2.0", "id": 3, "method": "no/such"})
    assert sent[0]["error"]["code"] == -32601


# ── TOOL DISPATCH (stubbed HTTP layer) ──────────────────────────────────────


def test_dispatch_city_info(initialized, monkeypatch):
    calls = []
    _fake_http(monkeypatch, calls, STUB_INFO)
    sent = call_tool(monkeypatch, "alpuris_city_info", {})
    assert calls[0]["method"] == "GET"
    assert calls[0]["path"] == "/api/world/info"
    assert result_payload(sent) == STUB_INFO
    assert sent[0]["result"]["isError"] is False


def test_dispatch_world_state(initialized, monkeypatch):
    calls = []
    _fake_http(monkeypatch, calls, STUB_STATE)
    sent = call_tool(monkeypatch, "alpuris_world_state", {})
    assert calls[0]["method"] == "GET"
    assert calls[0]["path"] == "/api/state"
    assert result_payload(sent) == STUB_STATE


def test_dispatch_citizen_profile(initialized, monkeypatch):
    calls = []
    _fake_http(monkeypatch, calls, STUB_PROFILE)
    sent = call_tool(monkeypatch, "alpuris_citizen_profile", {"id": "AARAV"})
    assert calls[0]["method"] == "GET"
    assert calls[0]["path"] == "/api/citizen/profile"
    assert calls[0]["query"] == "id=AARAV"
    assert result_payload(sent) == STUB_PROFILE
    call_tool(monkeypatch, "alpuris_citizen_profile", {"id": "Aarav Sharma"})
    assert calls[1]["query"] == "id=Aarav%20Sharma"


def test_dispatch_events_with_and_without_topic(initialized, monkeypatch):
    calls = []
    _fake_http(monkeypatch, calls, {"events": STUB_EVENTS, "total_events": len(STUB_EVENTS)})
    sent = call_tool(monkeypatch, "alpuris_events", {"topic": "ECONOMY"})
    assert calls[0]["path"] == "/api/events/bus"
    assert calls[0]["query"] == "topic=ECONOMY"
    assert result_payload(sent)["total_events"] == 2
    call_tool(monkeypatch, "alpuris_events", {})
    assert calls[1]["query"] == ""
    call_tool(monkeypatch, "alpuris_events", {"topic": ""})
    assert calls[2]["query"] == ""


def test_dispatch_command_body(initialized, monkeypatch):
    calls = []
    _fake_http(monkeypatch, calls)
    sent = call_tool(monkeypatch, "alpuris_command", {"command": "broadcast", "params": {"message": "Namaskara"}})
    assert calls[0]["method"] == "POST"
    assert calls[0]["path"] == "/api/command"
    assert calls[0]["body"] == {"command": "broadcast", "params": {"message": "Namaskara"}}
    assert result_payload(sent) == {"status": "ok"}
    call_tool(monkeypatch, "alpuris_command", {"command": "step"})
    assert calls[1]["body"] == {"command": "step", "params": {}}


def test_unknown_tool_rejected(initialized, monkeypatch):
    sent = call_tool(monkeypatch, "alpuris_nuke", {})
    assert sent[0]["error"]["code"] == -32602
    assert "Unknown tool" in sent[0]["error"]["message"]


def test_missing_required_argument_rejected(initialized, monkeypatch):
    sent = call_tool(monkeypatch, "alpuris_citizen_profile", {})
    assert sent[0]["error"]["code"] == -32602
    assert "missing required argument: id" in sent[0]["error"]["message"]


def test_non_object_params_rejected(initialized, monkeypatch):
    sent = call_tool(monkeypatch, "alpuris_command", "broadcast")
    assert sent[0]["error"]["code"] == -32602


# ── HTTP LAYER (real stub city server) ──────────────────────────────────────


def test_city_info_over_http(mcp_env, monkeypatch):
    sent = call_tool(monkeypatch, "alpuris_city_info", {})
    payload = result_payload(sent)
    assert payload["city_name"] == "Alpuris"
    assert payload["total_citizens"] == 100
    assert mcp_env.record["path"] == "/api/world/info"


def test_world_state_gzip_decompressed(mcp_env, monkeypatch):
    mcp_env.gzip_state = True
    sent = call_tool(monkeypatch, "alpuris_world_state", {})
    assert result_payload(sent) == STUB_STATE


def test_citizen_profile_over_http_found_and_not_found(mcp_env, monkeypatch):
    sent = call_tool(monkeypatch, "alpuris_citizen_profile", {"id": "AARAV"})
    assert result_payload(sent)["id"] == "AARAV"
    sent = call_tool(monkeypatch, "alpuris_citizen_profile", {"id": "NOPE"})
    assert sent[0]["result"]["isError"] is True
    assert "not found" in sent[0]["result"]["content"][0]["text"]


def test_events_topic_filter_over_http(mcp_env, monkeypatch):
    sent = call_tool(monkeypatch, "alpuris_events", {"topic": "WEATHER"})
    payload = result_payload(sent)
    assert payload["total_events"] == 1
    assert payload["events"][0]["topic"] == "WEATHER"
    sent = call_tool(monkeypatch, "alpuris_events", {})
    assert result_payload(sent)["total_events"] == 2


def test_command_sends_bearer_when_token_set(mcp_env, monkeypatch):
    monkeypatch.setattr(mcp, "ALPURIS_TOKEN", "gov-secret")
    sent = call_tool(monkeypatch, "alpuris_command", {"command": "broadcast", "params": {"message": "Namaskara"}})
    record = mcp_env.record
    assert record["method"] == "POST"
    assert record["path"] == "/api/command"
    assert record["headers"].get("authorization") == "Bearer gov-secret"
    assert record["body"] == {"command": "broadcast", "params": {"message": "Namaskara"}}
    assert result_payload(sent) == {"status": "ok", "command": "broadcast"}


def test_command_omits_auth_header_without_token(mcp_env, monkeypatch):
    monkeypatch.setattr(mcp, "ALPURIS_TOKEN", "")
    call_tool(monkeypatch, "alpuris_command", {"command": "step", "params": {}})
    assert "authorization" not in mcp_env.record["headers"]


def test_command_http_401_surfaces_as_jsonrpc_error(mcp_env, monkeypatch):
    mcp_env.require_token = True
    monkeypatch.setattr(mcp, "ALPURIS_TOKEN", "wrong-token")
    sent = call_tool(monkeypatch, "alpuris_command", {"command": "broadcast", "params": {}})
    assert sent[0]["error"]["code"] == -32000
    assert "401" in sent[0]["error"]["message"]


def test_timeout_surfaces_as_jsonrpc_error(mcp_env, monkeypatch):
    monkeypatch.setattr(mcp, "REQUEST_TIMEOUT_SEC", 0.2)
    mcp_env.slow_state = True
    sent = call_tool(monkeypatch, "alpuris_world_state", {})
    assert sent[0]["error"]["code"] == -32000
    assert "timed out" in sent[0]["error"]["message"]
    assert "/api/state" in sent[0]["error"]["message"]


def test_connection_refused_surfaces_as_jsonrpc_error(initialized, monkeypatch):
    monkeypatch.setattr(mcp, "ALPURIS_URL", "http://127.0.0.1:1")  # nothing listens here
    sent = call_tool(monkeypatch, "alpuris_city_info", {})
    assert sent[0]["error"]["code"] == -32000
    assert "Cannot reach ALPURIS server" in sent[0]["error"]["message"]


# ── END-TO-END SUBPROCESS (`python3 -m mcp_server.server`) ──────────────────


def test_stdio_subprocess_end_to_end(stub_city):
    env = dict(os.environ)
    env["ALPURIS_URL"] = f"http://127.0.0.1:{stub_city.server_address[1]}"
    env["ALPURIS_TOKEN"] = ""
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_server.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=REPO_ROOT,
        env=env,
        text=True,
        encoding="utf-8",
    )
    try:
        # Garbage line → JSON-RPC parse error, then the initialize handshake.
        proc.stdin.write("this is not json\n")
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n")
        proc.stdin.flush()
        parse_error = json.loads(proc.stdout.readline())
        assert parse_error["error"]["code"] == -32700
        init = json.loads(proc.stdout.readline())
        assert init["result"]["serverInfo"]["name"] == "alpuris-mcp"

        proc.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "alpuris_city_info", "arguments": {}},
        }) + "\n")
        proc.stdin.flush()
        call = json.loads(proc.stdout.readline())
        assert json.loads(call["result"]["content"][0]["text"])["city_name"] == "Alpuris"

        proc.stdin.close()
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
