"""Regression tests for Phase 1 hardening fixes in ALPURIS OS."""

import inspect
import json
import os
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest

import server
import world_engine


def _start_test_server():
    httpd = server.MetropolisServer(("127.0.0.1", 0), server.WorldHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port


def test_default_host_is_loopback():
    """P0-1: server defaults to 127.0.0.1 rather than 0.0.0.0."""
    sig = inspect.signature(server.run_server)
    assert sig.parameters["host"].default == "127.0.0.1"


def test_post_auth_with_and_without_alpuris_token(monkeypatch):
    """P0-1 & P2-8: POST routes work open on loopback when ALPURIS_TOKEN unset, require Bearer when set, and omit wildcard CORS."""
    httpd, port = _start_test_server()
    try:
        # Mode 1: ALPURIS_TOKEN unset -> POST works, no wildcard CORS
        monkeypatch.delenv("ALPURIS_TOKEN", raising=False)
        req_open = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/toggle_auto",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_open, timeout=5) as resp:
            assert resp.status == 200
            assert resp.headers.get("Access-Control-Allow-Origin") is None

        # Mode 2: ALPURIS_TOKEN set -> missing/wrong Bearer returns 401, valid returns 200
        monkeypatch.setenv("ALPURIS_TOKEN", "secret-alpuris-token")
        req_noauth = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/toggle_auto",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req_noauth, timeout=5)
        assert exc.value.code == 401

        req_auth = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/toggle_auto",
            data=b"{}",
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer secret-alpuris-token",
            },
            method="POST",
        )
        with urllib.request.urlopen(req_auth, timeout=5) as resp:
            assert resp.status == 200
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_computer_use_disabled_by_default(monkeypatch):
    """P1-3: per-tick Docker computer-use execution is disabled unless ENABLE_COMPUTER_USE=true."""
    monkeypatch.delenv("ENABLE_COMPUTER_USE", raising=False)
    world = world_engine.LivingWorld()
    with patch.object(world.computer, "launch_browser") as mock_browser, patch.object(
        world.computer, "execute_bash"
    ) as mock_bash, patch.object(world.computer, "capture_screenshot") as mock_shot:
        world.step()
    mock_browser.assert_not_called()
    mock_bash.assert_not_called()
    mock_shot.assert_not_called()


def test_dashboard_uses_vendored_threejs_and_serves_locally():
    """P1-6 & P2-9: dashboard loads Three.js/OrbitControls locally (no CDN) and every referenced local script exists."""
    httpd, port = _start_test_server()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
        assert "cdnjs.cloudflare.com" not in html
        assert "cdn.jsdelivr.net" not in html
        assert "unpkg.com" not in html

        # every local script src the dashboard references must be served from this checkout
        srcs = re.findall(r'<script[^>]+src="(/static/[^"]+)"', html)
        assert srcs, "dashboard references no local scripts"
        for src in srcs:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{src}", timeout=5) as js_resp:
                assert js_resp.status == 200
                assert len(js_resp.read()) > 1_000
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_runtime_artifacts_routed_to_data_dir():
    """P2-7 (genesis layout): PID file under data/, world DB inside the checkout next to pyproject.toml
    so the live world history is never orphaned by a path override."""
    assert Path(server.PID_FILE).parent.name == "data"
    import runtime_paths
    assert Path(world_engine.DB_PATH) == Path(runtime_paths.DB_PATH)
    assert (Path(world_engine.DB_PATH).parent / "pyproject.toml").is_file()
