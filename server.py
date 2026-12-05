"""
Bengaluru Living Agent Metropolis OS: Unified Web Dashboard & 24/7 City Runner (Port 9090)
- 100 Autonomous Citizens executing concurrently across 23 Iconic Bengaluru Sectors
- HTML5 Canvas 2D Spatial Map of Bengaluru with Moving Metro Trains & Live Speech Bubbles
- Living Bengaluru Economy (₹ INR GDP, Metro Fares, Tech Bounties, Cafe Food Expenses)
- BLR-TECH-30 Stock Market Ticker & Startup Valuation Tracker
- Dynamic Bengaluru Weather (22°C Breeze, Monsoons) & Silk Board Congestion Index
- Namma Radio 91.1 FM Live Broadcast Stream (RJ Disha & RJ Raaj)
- City Governor "God Mode" Console (Broadcast, Direct Citizen Calling & Macro Triggers)
- The Bengaluru Chronicle Newsroom Tabloid & Municipal Civic Voting
"""

import os
import sys
import json
import time
import threading
import queue as _queue
import signal
import atexit
import socket
import gzip
import hmac
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote
from typing import Any, Dict, List, Set, Optional

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("ALPURIS_DATA_DIR", os.path.join(PROJECT_ROOT, "data"))
os.makedirs(DATA_DIR, exist_ok=True)
MAX_JSON_BODY = 1_048_576
_STATIC_CONTENT_TYPES = {
    ".js": "application/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".html": "text/html; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}


def _query_params(parsed) -> Dict[str, str]:
    """Decode a query string. Values may contain '=' and percent-escapes."""
    raw = parse_qs(parsed.query, keep_blank_values=True)
    return {key: values[-1] for key, values in raw.items() if values}


def _bounded_int(raw: Any, default: int, low: int, high: int) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    if value < low:
        return low
    if value > high:
        return high
    return value


def _resolve_static_file(url_path: str) -> Optional[str]:
    """Map a /static/ URL onto a file inside the static directory.

    Rejects traversal via '..', absolute paths, and percent-encoded equivalents.
    """
    prefix = "/static/"
    if not url_path.startswith(prefix):
        return None
    rel = unquote(url_path[len(prefix):])
    if not rel or rel.startswith(("/", "\\")) or "\\" in rel or "\x00" in rel:
        return None
    static_root = os.path.realpath(os.path.join(PROJECT_ROOT, "static"))
    candidate = os.path.realpath(os.path.join(static_root, rel))
    try:
        if os.path.commonpath([static_root, candidate]) != static_root:
            return None
    except ValueError:
        return None
    if not os.path.isfile(candidate):
        return None
    return candidate


try:
    from ray_agent_world.world_engine import (
        LivingWorld, WORKSPACE_DIR, ZONE_COORDINATES, ZONE_METADATA,
        METRO_LINES, BENGALURU_ZONES, INITIAL_STOCKS, WEATHER_STATES, CITY_BILLS
    )
except ModuleNotFoundError:
    from world_engine import (
        LivingWorld, WORKSPACE_DIR, ZONE_COORDINATES, ZONE_METADATA,
        METRO_LINES, BENGALURU_ZONES, INITIAL_STOCKS, WEATHER_STATES, CITY_BILLS
    )

WORLD = LivingWorld()
WORLD_LOCK = threading.Lock()

# Initialize telemetry directly from world step
LAST_TELEMETRY = WORLD.step()
LAST_TELEMETRY_BYTES = b"{}"
LAST_TELEMETRY_GZIP = b""
LAST_TELEMETRY_SSE = b""
WORKSPACE_CACHE = {"timestamp": 0.0, "data": {}}

def update_telemetry_cache(data):
    global LAST_TELEMETRY_BYTES, LAST_TELEMETRY_GZIP, LAST_TELEMETRY_SSE
    try:
        raw = json.dumps(data).encode("utf-8")
        gz = gzip.compress(raw, compresslevel=6)
        sse = ("data: " + json.dumps(data) + "\n\n").encode("utf-8")
        with WORLD_LOCK:
            LAST_TELEMETRY_BYTES = raw
            LAST_TELEMETRY_GZIP = gz
            LAST_TELEMETRY_SSE = sse
    except Exception as e:
        print(f"✗ [Cache Error] {e}")

update_telemetry_cache(LAST_TELEMETRY)

AUTO_RUNNING = True
TICK_INTERVAL_SEC = 3.5

# PID and Advisory Process Lock Management
PID_FILE = os.path.join(DATA_DIR, "server.pid")
SHUTDOWN_EVENT = threading.Event()
CURRENT_SERVER = None

def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def acquire_pid_lock(pid_file: str) -> bool:
    """Acquire a single-instance lock, reclaiming stale PID files from crashed instances."""
    for _ in range(2):
        try:
            fd = os.open(pid_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            try:
                with open(pid_file, "r", encoding="utf-8") as handle:
                    content = handle.read().strip()
                old_pid = int(content) if content else -1
            except (OSError, ValueError):
                old_pid = -1
            if old_pid == os.getpid():
                return True
            if _pid_is_alive(old_pid):
                print(f"✗ [Bengaluru OS] Another simulator instance is running with PID {old_pid}.")
                return False
            print(f"✓ [Bengaluru OS] Cleaned up stale PID file from crashed process {old_pid}.")
            try:
                os.remove(pid_file)
            except FileNotFoundError:
                pass
            except OSError as exc:
                print(f"✗ [Bengaluru OS] Failed to remove stale PID file {pid_file}: {exc}")
                return False
            continue
        try:
            os.write(fd, str(os.getpid()).encode("ascii"))
        except OSError as exc:
            print(f"✗ [Bengaluru OS] Failed to write PID file {pid_file}: {exc}")
            return False
        finally:
            os.close(fd)
        return True
    print(f"✗ [Bengaluru OS] Failed to acquire PID lock {pid_file}.")
    return False

def release_pid_lock(pid_file: str):
    """Release and delete the PID file on clean shutdown."""
    try:
        if os.path.exists(pid_file):
            with open(pid_file, "r") as f:
                content = f.read().strip()
                if content and int(content) == os.getpid():
                    os.remove(pid_file)
    except Exception:
        pass

def handle_shutdown_signal(signum, frame):
    """Graceful SIGINT/SIGTERM termination handler."""
    sig_name = "SIGTERM" if signum == signal.SIGTERM else "SIGINT"
    print(f"\n⚡ [Bengaluru OS] Received {sig_name}. Initiating graceful shutdown...")
    global AUTO_RUNNING
    AUTO_RUNNING = False
    SHUTDOWN_EVENT.set()

    # Notify all SSE clients
    try:
        shutdown_frame = ("data: " + json.dumps({"status": "SHUTDOWN", "message": "Simulator shutting down cleanly"}) + "\n\n").encode()
        with SSE_LOCK:
            for q in list(SSE_SUBSCRIBERS):
                try:
                    q.put_nowait(shutdown_frame)
                except Exception:
                    pass
    except Exception:
        pass

    release_pid_lock(PID_FILE)
    if CURRENT_SERVER:
        threading.Thread(target=CURRENT_SERVER.shutdown, daemon=True).start()

# SSE subscribers — list of queue.Queue objects, one per connected client
SSE_SUBSCRIBERS: list = []
SSE_LOCK = threading.Lock()

def _push_sse(data: dict):
    """Push telemetry snapshot to all SSE subscribers with automatic broken-pipe eviction."""
    global LAST_TELEMETRY_SSE
    if data is LAST_TELEMETRY and LAST_TELEMETRY_SSE:
        encoded = LAST_TELEMETRY_SSE
    else:
        encoded = ("data: " + json.dumps(data) + "\n\n").encode()
    dead = []
    with SSE_LOCK:
        for q in list(SSE_SUBSCRIBERS):
            try:
                q.put_nowait(encoded)
            except Exception:
                dead.append(q)
        for q in dead:
            if q in SSE_SUBSCRIBERS:
                SSE_SUBSCRIBERS.remove(q)

def background_autonomous_runner():
    """24/7 Background daemon simulating Bengaluru metropolis."""
    global LAST_TELEMETRY, AUTO_RUNNING
    print(f"⚡ [Bengaluru OS] 100-Citizen simulation active. Stepping every {TICK_INTERVAL_SEC}s.")
    while not SHUTDOWN_EVENT.is_set():
        if AUTO_RUNNING:
            try:
                new_data = WORLD.step()
                with WORLD_LOCK:
                    LAST_TELEMETRY = new_data
                update_telemetry_cache(new_data)
                print(f"✓ [Bengaluru OS] Tick #{LAST_TELEMETRY['tick']} | {LAST_TELEMETRY['world_time']} ({LAST_TELEMETRY['circadian_phase']}) | Dialogues: {len(LAST_TELEMETRY['active_conversations'])} | GDP: {LAST_TELEMETRY['economy']['total_gdp_inr']} | BLR-TECH: {LAST_TELEMETRY['blr_tech_index']}")
                _push_sse(new_data)

                # Granular sleep to immediately respond to shutdown signals
                sleep_slices = int(TICK_INTERVAL_SEC * 10)
                for _ in range(sleep_slices):
                    if SHUTDOWN_EVENT.is_set():
                        break
                    time.sleep(0.1)
            except Exception as e:
                print(f"✗ [Bengaluru OS] Tick Error: {e}")
                time.sleep(2)
        else:
            time.sleep(1)
    print("✓ [Bengaluru OS] Autonomous daemon cleanly terminated.")

with open(os.path.join(PROJECT_ROOT, "templates", "dashboard.html"), "r", encoding="utf-8") as _tpl_f:
    HTML_TEMPLATE = _tpl_f.read()


class WorldHandler(SimpleHTTPRequestHandler):
    def _send_cors_headers(self):
        origin = self.headers.get("Origin", "")
        configured = os.environ.get("ALPURIS_ALLOWED_ORIGIN", "").strip()
        if configured:
            if configured == "*" or origin in {o.strip() for o in configured.split(",") if o.strip()}:
                self.send_header("Access-Control-Allow-Origin", "*" if configured == "*" else origin)
        elif origin:
            parsed_orig = urlparse(origin)
            if parsed_orig.scheme in ("http", "https") and (parsed_orig.hostname or "").lower() in ("localhost", "127.0.0.1", "::1"):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _check_auth(self) -> bool:
        required_token = os.environ.get("ALPURIS_TOKEN", "").strip()
        if not required_token:
            return True
        auth_header = self.headers.get("Authorization", "")
        scheme, _, token = auth_header.partition(" ")
        if scheme.lower() != "bearer":
            return False
        return hmac.compare_digest(token.strip(), required_token)

    def _send_json(self, data: Any, status: int = 200):
        encoded = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(encoded)
        self.wfile.flush()

    def _read_json_body(self) -> Optional[Dict[str, Any]]:
        """Read a JSON object body. Sends 400 and returns None when the body is unusable."""
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            self._send_json({"status": "error", "message": "Invalid Content-Length"}, status=400)
            return None
        if length < 0 or length > MAX_JSON_BODY:
            self._send_json({"status": "error", "message": "Request body is outside the allowed size"}, status=400)
            return None
        if length == 0:
            return {}
        try:
            payload = self.rfile.read(length)
            body = json.loads(payload.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json({"status": "error", "message": "Invalid JSON body"}, status=400)
            return None
        if not isinstance(body, dict):
            self._send_json({"status": "error", "message": "JSON body must be an object"}, status=400)
            return None
        return body

    def do_OPTIONS(self):
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/" or parsed.path == "/index.html":
            self.send_response(200)
            self.send_header("Content-type", "text/html")
            self._send_cors_headers()
            self.end_headers()
            self.wfile.write(HTML_TEMPLATE.encode())
        elif parsed.path == "/api/state":
            accept_enc = self.headers.get("Accept-Encoding", "")
            with WORLD_LOCK:
                gz_data = LAST_TELEMETRY_GZIP
                raw_data = LAST_TELEMETRY_BYTES
            if "gzip" in accept_enc and gz_data:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(gz_data)))
                self._send_cors_headers()
                self.end_headers()
                self.wfile.write(gz_data)
                self.wfile.flush()
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw_data)))
                self._send_cors_headers()
                self.end_headers()
                self.wfile.write(raw_data)
                self.wfile.flush()
        elif parsed.path.startswith("/api/zone_blocks"):
            query_params = _query_params(parsed)
            zone = query_params.get("zone", "Manyata_Tech_Park")
            blocks = WORLD.voxel_world.get_zone_blocks(zone)
            self._send_json({"zone": zone, "blocks": blocks})
        elif parsed.path == "/api/tv/channels":
            with WORLD_LOCK:
                tv_data = WORLD.tv_network.get_all_channels()
            self._send_json(tv_data)
        elif parsed.path == "/api/social/feed":
            with WORLD_LOCK:
                s_data = WORLD.social_os.get_social_state()
            self._send_json(s_data)
        elif parsed.path == "/api/realtime/intel":
            with WORLD_LOCK:
                i_data = WORLD.realtime_harvester.get_intel()
            self._send_json(i_data)
        elif parsed.path in ("/api/stream", "/api/sse"):
            # Server-Sent Events — push on every world tick with TCP_NODELAY and Keepalive
            try:
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            except Exception:
                pass
            client_q = _queue.Queue(maxsize=4)
            with SSE_LOCK:
                SSE_SUBSCRIBERS.append(client_q)
            self.send_response(200)
            self.send_header("Content-type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self._send_cors_headers()
            self.end_headers()
            # Send current pre-serialized state immediately so browser doesn't wait
            try:
                with WORLD_LOCK:
                    init_payload = LAST_TELEMETRY_SSE if LAST_TELEMETRY_SSE else ("data: " + json.dumps(LAST_TELEMETRY) + "\n\n").encode()
                self.wfile.write(init_payload)
                self.wfile.flush()
            except Exception:
                pass
            while not SHUTDOWN_EVENT.is_set():
                try:
                    chunk = client_q.get(timeout=15)
                    self.wfile.write(chunk)
                    self.wfile.flush()
                except _queue.Empty:
                    # Heartbeat keepalive
                    try:
                        self.wfile.write(b": heartbeat\n\n")
                        self.wfile.flush()
                    except Exception:
                        break
                except Exception:
                    break
            with SSE_LOCK:
                try:
                    SSE_SUBSCRIBERS.remove(client_q)
                except ValueError:
                    pass
            return
        elif parsed.path == "/api/conversations":
            limit = 20
            try:
                convs = WORLD.get_recent_conversations(limit=limit)
            except Exception:
                with WORLD_LOCK:
                    convs = LAST_TELEMETRY.get("recent_conversations", [])
            self._send_json(convs)
        elif parsed.path == "/api/events":
            try:
                evts = WORLD.get_recent_events(limit=30)
            except Exception:
                with WORLD_LOCK:
                    evts = LAST_TELEMETRY.get("recent_events", [])
            self._send_json(evts)
        elif parsed.path == "/api/campaigns":
            with WORLD_LOCK:
                data = WORLD.consumer_marketing.get_campaign_analytics()
            self._send_json(data)
        elif parsed.path == "/api/sandbox":
            with WORLD_LOCK:
                s_runs = WORLD.sandbox_engine.get_recent_runs()
            self._send_json(s_runs)
        elif parsed.path == "/api/lifecycle":
            with WORLD_LOCK:
                l_stats = WORLD.lifecycle_engine.get_lifecycle_stats()
            self._send_json(l_stats)
        elif parsed.path == "/api/diffusion":
            with WORLD_LOCK:
                d_hops = WORLD.spatial_diffusion.step_spatial_diffusion(WORLD.personas, WORLD.tick_count)
            self._send_json(d_hops)
        elif parsed.path == "/api/workspace":
            now = time.time()
            if now - WORKSPACE_CACHE.get("timestamp", 0.0) < 5.0 and WORKSPACE_CACHE.get("data"):
                self._send_json(WORKSPACE_CACHE["data"])
            else:
                workspace_files = {}
                tracked_files = {
                    "bengaluru_chronicle_tabloid.md": "bengaluru_chronicle_tabloid.md",
                    "bengaluru_cloud_architecture.md": "bengaluru_cloud_architecture.md",
                    "electronic_city_security_audit.log": "security_audit_log.txt",
                    "indiranagar_startup_pulse.json": "indiranagar_startup_pulse.json",
                }
                for public_name, disk_name in tracked_files.items():
                    fpath = os.path.join(WORKSPACE_DIR, disk_name)
                    if os.path.exists(fpath):
                        try:
                            with open(fpath, "r") as f:
                                workspace_files[public_name] = f.read()[-500:]
                        except Exception:
                            pass
                WORKSPACE_CACHE["timestamp"] = now
                WORKSPACE_CACHE["data"] = workspace_files
                self._send_json(workspace_files)
        elif parsed.path == "/api/citizen/phone":
            query_params = _query_params(parsed)
            cid = query_params.get("id", "AARAV")
            with WORLD_LOCK:
                p_data = WORLD.smartphone_engine.get_citizen_phone(cid)
                if not p_data:
                    for k, v in WORLD.smartphone_engine.smartphones.items():
                        if k.lower() == cid.lower() or v.get("citizen_name", "").lower() == cid.lower():
                            p_data = v
                            break
                if not p_data and WORLD.smartphone_engine.smartphones:
                    p_data = list(WORLD.smartphone_engine.smartphones.values())[0]
            self._send_json(p_data or {})
        elif parsed.path == "/api/citizen/home":
            query_params = _query_params(parsed)
            cid = query_params.get("id", "AARAV")
            with WORLD_LOCK:
                h_data = WORLD.housing_engine.get_citizen_home(cid)
                if not h_data:
                    for k, v in WORLD.housing_engine.citizen_homes.items():
                        if k.lower() == cid.lower() or v.get("citizen_name", "").lower() == cid.lower():
                            h_data = v
                            break
                if not h_data and WORLD.housing_engine.citizen_homes:
                    h_data = list(WORLD.housing_engine.citizen_homes.values())[0]
            self._send_json(h_data or {})
        elif parsed.path == "/api/fauna/state":
            with WORLD_LOCK:
                f_data = {
                    "dogs": WORLD.fauna_engine.dogs,
                    "cats": WORLD.fauna_engine.cats,
                    "parks": WORLD.fauna_engine.parks,
                    "recent_interactions": WORLD.fauna_engine.recent_interactions[-10:]
                }
            self._send_json(f_data)
        elif parsed.path == "/api/events/bus":
            query_params = _query_params(parsed)
            topic = query_params.get("topic") or None
            limit = _bounded_int(query_params.get("limit"), 50, 0, 250)
            with WORLD_LOCK:
                events = WORLD.event_bus.get_recent(limit=limit, topic=topic)
            self._send_json({"events": events, "total_events": len(events)})
        elif parsed.path == "/api/citizen/profile":
            query_params = _query_params(parsed)
            cid = query_params.get("id", "AARAV")
            with WORLD_LOCK:
                p = WORLD.personas.get(str(cid).upper())
                if not p:
                    for k, v in WORLD.personas.items():
                        if k.lower() == str(cid).lower() or v.name.lower() == str(cid).lower():
                            p = v
                            break
                if not p and str(cid).isdigit():
                    ordered = list(WORLD.personas.values())
                    index = int(cid)
                    if 0 <= index < len(ordered):
                        p = ordered[index]
                if p:
                    life = WORLD.life_economy.citizen_records.get(p.id, {})
                    thought = getattr(p, "last_action", "") or ""
                    if not thought and getattr(p, "memory", None) and p.memory.nodes:
                        thought = p.memory.nodes[-1].content
                    profile = {
                        "id": p.id,
                        "name": p.name,
                        "role": p.role,
                        "department": p.department,
                        "location": p.location,
                        "wallet_inr": p.wallet_inr,
                        "net_worth": life.get("current_net_worth", p.wallet_inr),
                        "energy": p.energy,
                        "stress_arousal": p.current_arousal,
                        "piano_thought": thought,
                        "status": "active"
                    }
                else:
                    profile = {"error": f"Citizen {cid} not found"}
            self._send_json(profile)
        elif parsed.path == "/api/world/info":
            info = {
                "metropolis_name": os.getenv("METROPOLIS_NAME", "Alpuris OS — Living Agent Metropolis"),
                "city_name": os.getenv("METROPOLIS_SHORT_NAME", "Alpuris"),
                "version": "4.5-PRO",
                "total_citizens": len(WORLD.personas),
                "total_sectors": len(ZONE_METADATA),
                "engine": "Alpuris OS Engine by Lalith Alpuri"
            }
            self._send_json(info)
        elif parsed.path.startswith("/static/"):
            file_path = _resolve_static_file(parsed.path)
            if file_path:
                self.send_response(200)
                ext = os.path.splitext(file_path)[1].lower()
                self.send_header("Content-Type", _STATIC_CONTENT_TYPES.get(ext, "application/octet-stream"))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                with open(file_path, "rb") as f:
                    self.wfile.write(f.read())
            else:
                self.send_error(404)
        else:
            self.send_error(404)

    def do_POST(self):
        global LAST_TELEMETRY, AUTO_RUNNING
        if not self._check_auth():
            self._send_json({"status": "error", "message": "Unauthorized"}, status=401)
            return
        parsed = urlparse(self.path)
        if parsed.path == "/api/command":
            body = self._read_json_body()
            if body is None:
                return
            cmd = body.get("command", "")
            params = body.get("params", {})
            if not isinstance(params, dict):
                self._send_json({"status": "error", "message": "params must be an object"}, status=400)
                return
            res = {"status": "error", "message": f"Unknown command: {cmd}"}
            if cmd == "broadcast":
                with WORLD_LOCK:
                    res = WORLD.broadcast_executive_directive(params.get("message", ""))
            elif cmd == "macro_event":
                with WORLD_LOCK:
                    res = WORLD.trigger_macro_event(params.get("event_type", "MONSOON_FLOOD"))
            elif cmd == "step":
                with WORLD_LOCK:
                    new_data = WORLD.step()
                    LAST_TELEMETRY = new_data
                update_telemetry_cache(new_data)
                _push_sse(new_data)
                res = {"status": "ok", "tick": new_data.get("tick")}
            elif cmd == "toggle_auto":
                AUTO_RUNNING = not AUTO_RUNNING
                res = {"status": "ok", "auto_running": AUTO_RUNNING}
            elif cmd == "set_time":
                try:
                    h = int(params.get("hour", 9))
                    m = int(params.get("minute", 0))
                except (TypeError, ValueError):
                    self._send_json({"status": "error", "message": "hour and minute must be integers"}, status=400)
                    return
                with WORLD_LOCK:
                    WORLD.clock.set_time(hour=h, minute=m)
                    WORLD._update_weather_and_traffic()
                    new_data = WORLD.step()
                    LAST_TELEMETRY = new_data
                update_telemetry_cache(new_data)
                _push_sse(new_data)
                res = {"status": "ok", "time": f"{h:02d}:{m:02d}"}
            elif cmd == "direct_message":
                with WORLD_LOCK:
                    res = WORLD.direct_message_citizen(params.get("persona_id", "AARAV"), params.get("message", ""))
            self._send_json(res)
        elif parsed.path == "/api/step":
            with WORLD_LOCK:
                new_data = WORLD.step()
                LAST_TELEMETRY = new_data
            update_telemetry_cache(new_data)
            _push_sse(new_data)
            self._send_json(new_data)
        elif parsed.path == "/api/set_time":
            body = self._read_json_body()
            if body is None:
                return
            try:
                hour = int(body.get("hour", 9))
                minute = int(body.get("minute", 0))
            except (TypeError, ValueError):
                self._send_json({"status": "error", "message": "hour and minute must be integers"}, status=400)
                return
            with WORLD_LOCK:
                WORLD.clock.set_time(hour=hour, minute=minute)
                WORLD._update_weather_and_traffic()
                new_data = WORLD.step()
                LAST_TELEMETRY = new_data
            update_telemetry_cache(new_data)
            _push_sse(new_data)
            self._send_json(new_data)
        elif parsed.path == "/api/toggle_auto":
            AUTO_RUNNING = not AUTO_RUNNING
            self._send_json({"status": "toggled", "auto_running": AUTO_RUNNING})
        elif parsed.path == "/api/broadcast":
            body = self._read_json_body()
            if body is None:
                return
            msg = body.get("message", "")
            with WORLD_LOCK:
                res = WORLD.broadcast_executive_directive(msg)
            self._send_json(res)
        elif parsed.path == "/api/place_voxel":
            body = self._read_json_body()
            if body is None:
                return
            zone = body.get("zone", "Manyata_Tech_Park")
            try:
                x = int(body.get("x", 10))
                y = int(body.get("y", 10))
            except (TypeError, ValueError):
                self._send_json({"status": "error", "message": "x and y must be integers"}, status=400)
                return
            btype = body.get("block_type", "solar_panel")
            with WORLD_LOCK:
                res = WORLD.voxel_world.place_block("GOVERNOR", "Lalith (City Governor)", zone, x, y, btype, WORLD.tick_count)
            self._send_json(res)
        elif parsed.path == "/api/direct_message":
            body = self._read_json_body()
            if body is None:
                return
            pid = body.get("persona_id", "AARAV")
            msg = body.get("message", "")
            with WORLD_LOCK:
                res = WORLD.direct_message_citizen(pid, msg)
            self._send_json(res)
        elif parsed.path == "/api/macro_event":
            body = self._read_json_body()
            if body is None:
                return
            ev_type = body.get("event_type", "MONSOON_FLOOD")
            with WORLD_LOCK:
                res = WORLD.trigger_macro_event(ev_type)
            self._send_json(res)
        elif parsed.path == "/api/campaign/launch":
            body = self._read_json_body()
            if body is None:
                return
            try:
                price_inr = float(body.get("price_inr", 1999.0))
                claimed_utility = float(body.get("claimed_utility", 8.0))
                actual_quality = float(body.get("actual_quality", 8.0))
            except (TypeError, ValueError):
                self._send_json({"status": "error", "message": "Numeric campaign fields must be numbers"}, status=400)
                return
            with WORLD_LOCK:
                res = WORLD.consumer_marketing.create_or_update_campaign(
                    campaign_id=body.get("id", f"CAMP-{int(time.time()*1000)%100000}"),
                    name=body.get("name", "New Innovation"),
                    tagline=body.get("tagline", "High-performance solution"),
                    sector=body.get("sector", "TECH_DEV_TOOL"),
                    price_inr=price_inr,
                    claimed_utility=claimed_utility,
                    actual_quality=actual_quality,
                    variant=body.get("variant", "A"),
                    channel=body.get("channel", "ALL"),
                    target_audience=body.get("target_audience", "ALL"),
                    tick=WORLD.tick_count
                )
            self._send_json(res)
        elif parsed.path == "/api/campaign/ab_test":
            body = self._read_json_body()
            if body is None:
                return
            try:
                variant_a_price = float(body.get("variant_a_price", 1999.0))
                variant_b_price = float(body.get("variant_b_price", 2999.0))
                claimed_utility = float(body.get("claimed_utility", 8.5))
                actual_quality = float(body.get("actual_quality", 8.5))
            except (TypeError, ValueError):
                self._send_json({"status": "error", "message": "Numeric campaign fields must be numbers"}, status=400)
                return
            with WORLD_LOCK:
                camp_a, camp_b = WORLD.consumer_marketing.create_ab_test(
                    base_id=body.get("base_id", f"AB-{int(time.time()*1000)%100000}"),
                    name=body.get("name", "Product Test"),
                    sector=body.get("sector", "TECH_DEV_TOOL"),
                    variant_a_tagline=body.get("variant_a_tagline", "Technical & Benchmark-Driven"),
                    variant_a_price=variant_a_price,
                    variant_b_tagline=body.get("variant_b_tagline", "Supercharge your workflow! 10x speed"),
                    variant_b_price=variant_b_price,
                    claimed_utility=claimed_utility,
                    actual_quality=actual_quality,
                    tick=WORLD.tick_count
                )
            self._send_json({"variant_a": camp_a, "variant_b": camp_b})
        elif parsed.path == "/api/campaign/focus_group":
            body = self._read_json_body()
            if body is None:
                return
            q = body.get("question", "Would you buy this product?")
            camp_id = body.get("campaign_id")
            cohort = body.get("cohort_filter", "ALL")
            with WORLD_LOCK:
                fg_res = WORLD.consumer_marketing.run_synthetic_focus_group(
                    question=q,
                    campaign_id=camp_id,
                    cohort_filter=cohort,
                    citizens=WORLD.personas,
                    tick=WORLD.tick_count
                )
                target_p = fg_res.get("summary", {}).get("target_product", "New Bangalore Innovation")
                target_price = fg_res.get("summary", {}).get("target_price_inr", 2499.0)
                sector = fg_res.get("summary", {}).get("detected_sector", "TECH_DEV_TOOL")
                fg_res["visual_creative"] = WORLD.creative_engine.generate_ad_creative(target_p, q, target_price, sector)
            self._send_json(fg_res)
        elif parsed.path == "/api/citizen/call":
            body = self._read_json_body()
            if body is None:
                return
            c_name = str(body.get("citizen_name", "Aarav Sharma") or "")
            u_msg = body.get("message", "How is your architecture scaling today?")
            with WORLD_LOCK:
                cit = None
                for p in WORLD.personas.values():
                    if p.name.lower() == c_name.lower():
                        cit = p
                        break
                if not cit:
                    cit = list(WORLD.personas.values())[0]

                task_desc = getattr(cit, 'current_task', getattr(cit, 'last_action', 'Deep Architecture & Systems Execution'))
                spoken = f"Namaskara! This is {cit.name}, {cit.role}. I am currently at {cit.location} working on {task_desc}. My wallet balance is ₹{cit.wallet_inr:,.0f} and energy is {cit.energy:.0f}%. We are shipping at high velocity in Bengaluru today!"
                WORLD.vector_brain.store_memory(cit.id, cit.name, f"Governor phone call: {u_msg}", "PHONE_CALL", WORLD.tick_count)
            self._send_json({
                "status": "CONNECTED",
                "citizen": cit.name,
                "role": cit.role,
                "location": cit.location,
                "wallet_inr": cit.wallet_inr,
                "spoken_response": spoken
            })
        elif parsed.path == "/api/creative/generate":
            body = self._read_json_body()
            if body is None:
                return
            p_name = body.get("product_name", "DevPulse AI")
            pitch = body.get("pitch", "High-performance developer tooling for Bangalore architects")
            try:
                price = float(body.get("price_inr", 2499.0))
            except (TypeError, ValueError):
                self._send_json({"status": "error", "message": "price_inr must be a number"}, status=400)
                return
            sector = body.get("sector", "TECH_DEV_TOOL")
            with WORLD_LOCK:
                ad = WORLD.creative_engine.generate_ad_creative(p_name, pitch, price, sector)
            self._send_json(ad)
        elif parsed.path == "/api/social/post":
            body = self._read_json_body()
            if body is None:
                return
            txt = str(body.get("text", "") or "")
            with WORLD_LOCK:
                tweet = WORLD.social_os.post_user_tweet(txt)
            self._send_json(tweet)
        elif parsed.path == "/api/fauna/interact":
            body = self._read_json_body()
            if body is None:
                return
            c_name = body.get("citizen_name", "Aarav Sharma")
            a_id = body.get("animal_id", "d1")
            act = body.get("action", "PET")
            with WORLD_LOCK:
                res = WORLD.fauna_engine.interact_with_fauna(c_name, a_id, act)
            self._send_json(res)
        else:
            self.send_error(404)

class MetropolisServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        """Suppress broken pipe and connection reset logs when browser tabs disconnect."""
        ex_type, _, _ = sys.exc_info()
        if ex_type in (BrokenPipeError, ConnectionResetError):
            return
        super().handle_error(request, client_address)

def run_server(port: int = 9090, host: str = "127.0.0.1", interval: float = 3.5, auto: bool = True):
    global CURRENT_SERVER, TICK_INTERVAL_SEC, AUTO_RUNNING
    TICK_INTERVAL_SEC = interval
    AUTO_RUNNING = auto
    if not acquire_pid_lock(PID_FILE):
        print("✗ [Bengaluru OS] Aborting startup to prevent duplicate process collision.")
        sys.exit(1)

    atexit.register(release_pid_lock, PID_FILE)
    signal.signal(signal.SIGINT, handle_shutdown_signal)
    signal.signal(signal.SIGTERM, handle_shutdown_signal)

    bg_thread = threading.Thread(target=background_autonomous_runner, daemon=True)
    bg_thread.start()

    server = MetropolisServer((host, port), WorldHandler)
    CURRENT_SERVER = server
    print(f"⚡ Bengaluru Living Metropolis OS Dashboard live at: http://{host}:{port} (PID: {os.getpid()})")
    try:
        server.serve_forever()
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        server.server_close()
        release_pid_lock(PID_FILE)
        print("✓ [Bengaluru OS] Server socket closed cleanly.")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Bengaluru Living Agent Metropolis OS Runner")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 9090)), help="HTTP Port (default: 9090)")
    parser.add_argument("--host", type=str, default=os.environ.get("HOST", "127.0.0.1"), help="Host address (default: 127.0.0.1)")
    parser.add_argument("--interval", type=float, default=float(os.environ.get("TICK_INTERVAL_SEC", 3.5)), help="Tick interval in seconds (default: 3.5)")
    parser.add_argument("--no-auto", action="store_true", help="Start with autonomous runner paused")
    args = parser.parse_args()
    run_server(port=args.port, host=args.host, interval=args.interval, auto=not args.no_auto)
