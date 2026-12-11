#!/usr/bin/env python3
"""
ALPURIS OS MCP Control-Plane Server
- Exposes the city HTTP API (server.py) as 5 MCP tools over JSON-RPC 2.0 stdio
- Mirrors the episoda-core-mcp stdio pattern: initialize handshake enforced, stdlib only
- Requests to the city server time out after 10s and surface as JSON-RPC errors

Env:
  ALPURIS_URL    Base URL of the running city server (default http://127.0.0.1:9090)
  ALPURIS_TOKEN  Optional Bearer token; sent as "Authorization: Bearer <token>"
                 only when set (the city server requires it on mutating POST routes)

Run: python3 -m mcp_server.server
"""

import gzip
import json
import os
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request

ALPURIS_URL = os.environ.get("ALPURIS_URL", "http://127.0.0.1:9090").rstrip("/")
ALPURIS_TOKEN = os.environ.get("ALPURIS_TOKEN", "").strip()
REQUEST_TIMEOUT_SEC = 10
PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "alpuris-mcp", "version": "1.0.0"}
MAX_RESPONSE_BYTES = 32 * 1024 * 1024

_INITIALIZED = False


class AlpurisTransportError(Exception):
    """City server unreachable, too slow, or returning an unusable payload."""


# ── HTTP LAYER ──────────────────────────────────────────────────────────────


def _http_request(method: str, path: str, query: str = "", body=None) -> dict:
    """Call the city HTTP API and return the parsed JSON object (10s timeout)."""
    url = ALPURIS_URL + path + ("?" + query if query else "")
    headers = {"Accept": "application/json"}
    if ALPURIS_TOKEN:
        headers["Authorization"] = f"Bearer {ALPURIS_TOKEN}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SEC) as resp:
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
            encoding = (resp.headers.get("Content-Encoding") or "").lower()
    except urllib.error.HTTPError as exc:
        raise AlpurisTransportError(f"ALPURIS server returned HTTP {exc.code} for {method} {path}") from None
    except (TimeoutError, socket.timeout):
        raise AlpurisTransportError(f"ALPURIS request timed out after {REQUEST_TIMEOUT_SEC}s: {method} {path}") from None
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise AlpurisTransportError(f"ALPURIS request timed out after {REQUEST_TIMEOUT_SEC}s: {method} {path}") from None
        raise AlpurisTransportError(f"Cannot reach ALPURIS server at {ALPURIS_URL} ({reason or exc}): {method} {path}") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise AlpurisTransportError(f"ALPURIS response exceeds the {MAX_RESPONSE_BYTES} byte limit for {method} {path}")
    if encoding == "gzip":
        try:
            raw = gzip.decompress(raw)
        except OSError:
            raise AlpurisTransportError(f"ALPURIS server returned corrupt gzip payload for {method} {path}") from None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise AlpurisTransportError(f"ALPURIS server returned invalid JSON for {method} {path}") from None
    if not isinstance(parsed, dict):
        raise AlpurisTransportError(f"ALPURIS server returned an unexpected payload for {method} {path}")
    return parsed


# ── TOOL FUNCTIONS ──────────────────────────────────────────────────────────


def t_city_info(args):
    return _http_request("GET", "/api/world/info")


def t_world_state(args):
    return _http_request("GET", "/api/state")


def t_citizen_profile(args):
    citizen_id = urllib.parse.quote(str(args["id"]).strip(), safe="")
    return _http_request("GET", "/api/citizen/profile", query=f"id={citizen_id}")


def t_events(args):
    query = ""
    topic = str(args.get("topic", "") or "").strip()
    if topic:
        query = "topic=" + urllib.parse.quote(topic, safe="")
    return _http_request("GET", "/api/events/bus", query=query)


def t_command(args):
    params = args.get("params")
    if params is None:
        params = {}
    return _http_request("POST", "/api/command", body={"command": str(args["command"]).strip(), "params": params})


# ── REGISTRY ────────────────────────────────────────────────────────────────

TOOLS = {
    "alpuris_city_info": {
        "fn": t_city_info,
        "description": "Alpuris OS runtime metadata: city name, engine version, citizen count and sector count (GET /api/world/info).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "alpuris_world_state": {
        "fn": t_world_state,
        "description": "Full world simulation snapshot: tick, world time, GDP economy, BLR-TECH stock index, weather and live conversations (GET /api/state).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "alpuris_citizen_profile": {
        "fn": t_citizen_profile,
        "description": "Citizen dossier by id or name: role, department, location, wallet, energy and cognitive state (GET /api/citizen/profile).",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string", "description": "Citizen id (e.g. AARAV) or display name"}},
            "required": ["id"],
        },
    },
    "alpuris_events": {
        "fn": t_events,
        "description": "Recent event-bus entries, optionally filtered by topic (GET /api/events/bus).",
        "inputSchema": {
            "type": "object",
            "properties": {"topic": {"type": "string", "description": "Optional event topic filter"}},
        },
    },
    "alpuris_command": {
        "fn": t_command,
        "description": "Executive command dispatch: broadcast, macro_event, step, toggle_auto, set_time, direct_message (POST /api/command; Bearer-protected server-side when ALPURIS_TOKEN is set).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "One of: broadcast, macro_event, step, toggle_auto, set_time, direct_message",
                },
                "params": {"type": "object", "description": "Command parameters, e.g. {\"message\": \"...\"} for broadcast"},
            },
            "required": ["command"],
        },
    },
}


# ── JSON-RPC 2.0 STDIO ──────────────────────────────────────────────────────


def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _validate_tool_args(schema, args):
    if not isinstance(args, dict):
        return "arguments must be an object"
    props = schema.get("properties", {})
    for req in schema.get("required", []):
        if req not in args or args[req] is None:
            return f"missing required argument: {req}"
        if props.get(req, {}).get("type") == "string":
            if not isinstance(args[req], str) or not args[req].strip():
                return f"invalid argument {req}: must be a non-empty string"
    for key, val in args.items():
        if val is None or key not in props:
            continue
        expected = props[key].get("type")
        if expected == "string" and not isinstance(val, str):
            return f"invalid argument {key}: expected string"
        if expected == "integer" and (isinstance(val, bool) or not isinstance(val, int)):
            return f"invalid argument {key}: expected integer"
        if expected == "object" and not isinstance(val, dict):
            return f"invalid argument {key}: expected object"
    return None


def handle(msg):
    global _INITIALIZED
    method = msg.get("method", "")
    mid = msg.get("id")
    if msg.get("jsonrpc") != "2.0":
        if mid is not None:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32600, "message": "Invalid Request: jsonrpc must be '2.0'"}})
        return
    if method == "ping":
        send({"jsonrpc": "2.0", "id": mid, "result": {}})
        return
    if method == "initialize":
        _INITIALIZED = True
        send({
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        })
        return
    if method in ("notifications/initialized", "notifications/cancelled"):
        return
    if not _INITIALIZED:
        if mid is not None:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32002, "message": "Server not initialized"}})
        return
    if method == "tools/list":
        send({
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "tools": [
                    {"name": name, "description": meta["description"], "inputSchema": meta["inputSchema"]}
                    for name, meta in TOOLS.items()
                ]
            },
        })
        return
    if method == "tools/call":
        if mid is None:
            return
        params = msg.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "Invalid params: params must be an object"}})
            return
        name = params.get("name", "")
        args = params.get("arguments")
        if args is None:
            args = {}
        if not isinstance(name, str) or name not in TOOLS:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"Unknown tool: {name}"}})
            return
        err = _validate_tool_args(TOOLS[name]["inputSchema"], args)
        if err:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"Invalid params: {err}"}})
            return
        try:
            result = TOOLS[name]["fn"](args)
        except AlpurisTransportError as exc:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32000, "message": str(exc)}})
            return
        except Exception as exc:
            sys.stderr.write(f"[alpuris-mcp] {name} failed: {exc}\n")
            send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": f"ERR:{exc}"}], "isError": True}})
            return
        send({
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                "isError": isinstance(result, dict) and "error" in result,
            },
        })
        return
    if mid is not None:
        send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown method: {method}"}})


def main():
    sys.stderr.write(f"[alpuris-mcp v{SERVER_INFO['version']}] Control plane for {ALPURIS_URL}\n")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", newline="\n", errors="replace")
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        if not isinstance(req, dict) or "method" not in req:
            req_id = req.get("id") if isinstance(req, dict) else None
            send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32600, "message": "Invalid Request"}})
            continue
        try:
            handle(req)
        except Exception as exc:
            sys.stderr.write(f"[alpuris-mcp] {exc}\n")
            send({"jsonrpc": "2.0", "id": req.get("id"), "error": {"code": -32603, "message": "Internal error"}})


if __name__ == "__main__":
    main()
