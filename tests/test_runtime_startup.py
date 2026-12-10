import gzip
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

ROOT = Path(__file__).resolve().parents[1]


def launch_command(*args):
    return [sys.executable, "-u", str(ROOT / "server.py"), *args]


def json_request(url, body=None, headers=None):
    req = Request(url, data=body, headers=headers or {})
    with urlopen(req, timeout=10) as response:
        payload = response.read()
        if response.headers.get("Content-Encoding") == "gzip":
            payload = gzip.decompress(payload)
        return json.loads(payload)


@pytest.fixture
def runtime(tmp_path):
    db = tmp_path / "world.sqlite"
    env = dict(os.environ, ALPURIS_DB_PATH=str(db),
               ALPURIS_WORKSPACE_DIR=str(tmp_path / "workspace"),
               ALPURIS_SANDBOX_DIR=str(tmp_path / "sandbox"))
    children = []

    def start():
        logfile = tmp_path / f"server-{len(children)}.log"
        with logfile.open("w") as log:
            child = subprocess.Popen(launch_command("--port", "0", "--no-auto", "--offline"),
                                     env=env, stdout=log, stderr=log)
        children.append(child)
        import time
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and child.poll() is None:
            output = logfile.read_text()
            match = re.search(r"Dashboard ready at (http://127\.0\.0\.1:\d+)", output)
            if match:
                return child, match[1]
            time.sleep(0.025)
        pytest.fail(logfile.read_text())

    yield db, env, start
    for child in children:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=10)


def test_pause_duplicate_and_restart_preserve_world(runtime):
    db, env, start = runtime
    child, url = start()
    health = json_request(url + "/api/health")
    assert health == {"status": "ok", "tick": 0, "auto_running": False, "offline": True}
    assert json_request(url + "/api/realtime/intel")["status"] == "offline"
    assert json_request(url + "/api/state", headers={"Accept-Encoding": "gzip"})["total_citizens"] == 100
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM world_events").fetchone() == (0,)

    duplicate = subprocess.run(launch_command("--port", "0", "--offline"), env=env,
                               capture_output=True, text=True, timeout=5)
    assert duplicate.returncode == 1
    assert "already owns" in duplicate.stderr
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM world_events").fetchone() == (0,)

    clock = json_request(url + "/api/set_time", b'{"hour": 23, "minute": 45}',
                         {"Content-Type": "application/json"})
    assert clock["world_time"] == "Day 1 • 11:45 PM"
    assert clock["tick"] == 0
    stepped = json_request(url + "/api/step", b"")
    assert stepped["tick"] == 1
    assert stepped["world_time"] == "Day 2 • 12:00 AM"
    with urlopen(url + "/api/stream", timeout=3) as stream:
        assert json.loads(stream.readline().removeprefix(b"data: "))["tick"] == 1
    child.terminate()
    assert child.wait(timeout=10) == 0

    _, url = start()
    resumed = json_request(url + "/api/state")
    assert resumed["tick"] == stepped["tick"]
    assert resumed["world_time"] == stepped["world_time"]
    assert [p["id"] for p in resumed["citizens"]] == [p["id"] for p in stepped["citizens"]]
    with sqlite3.connect(db) as conn:
        checkpoint = json.loads(conn.execute("SELECT state_json FROM world_checkpoint").fetchone()[0])
        wallet = checkpoint["citizens"]["AARAV"]["wallet_inr"]
    assert json_request(url + "/api/citizen/profile?id=AARAV")["wallet_inr"] == wallet
    assert json_request(url + "/api/step", b"")["tick"] == 2


def test_occupied_port_does_not_initialize_database(runtime):
    db, env, _ = runtime
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        port.listen()
        result = subprocess.run(launch_command("--port", str(port.getsockname()[1])),
                                env=env, capture_output=True, text=True, timeout=5)
    assert result.returncode == 1
    assert "Startup failed" in result.stderr
    assert not db.exists()


def test_api_validates_input_and_diffusion_read_has_no_side_effect(runtime):
    _, _, start = runtime
    _, url = start()
    for route, body, headers, code in (
        ("/api/set_time", b"[23, 45]", {"Content-Type": "application/json"}, 400),
        ("/api/set_time", b'{"hour": 24}', {"Content-Type": "application/json"}, 400),
        ("/api/citizen/home?id=missing", None, {}, 404),
        ("/api/toggle_auto", b"", {"Origin": "https://unrelated.invalid"}, 403),
    ):
        with pytest.raises(HTTPError) as error:
            json_request(url + route, body, headers)
        assert error.value.code == code
        error.value.close()
    # invalid event-bus limits are clamped to the default, never an error
    assert json_request(url + "/api/events/bus?limit=invalid")["events"] == \
        json_request(url + "/api/events/bus")["events"]
    assert json_request(url + "/api/diffusion") == json_request(url + "/api/diffusion")
    assert json_request(url + "/api/health")["tick"] == 0


def test_security_headers_cover_dashboard_static_and_api(runtime):
    _, _, start = runtime
    _, url = start()
    for route in ('/', '/static/admissions_review.html', '/api/health'):
        with urlopen(url + route, timeout=5) as response:
            assert response.headers['X-Content-Type-Options'] == 'nosniff'
            assert response.headers['X-Frame-Options'] == 'DENY'
            assert response.headers['Cache-Control'] == 'no-store'


def test_connection_capacity_recovers():
    import threading
    from http.server import BaseHTTPRequestHandler
    from server import MetropolisServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    class LimitedServer(MetropolisServer):
        max_connections = 1

    with LimitedServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            assert server._connection_slots.acquire(blocking=False)
            with socket.create_connection(server.server_address, timeout=2) as connection:
                connection.sendall(b'GET / HTTP/1.0\r\n\r\n')
                try:
                    assert connection.recv(1024) == b''
                except ConnectionResetError:
                    pass
            server._connection_slots.release()
            with urlopen('http://127.0.0.1:%s/' % server.server_port, timeout=2) as response:
                assert response.status == 204
        finally:
            server.shutdown()
            thread.join(timeout=3)
