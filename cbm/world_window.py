"""A window on the 3D world for the owner's other machine (the VENTUNO Q board), and nothing but a window.

The world is drawn from the manager, which also holds the controls of this PC, so the manager itself is never passed on.
This is a separate small program between the two:

    board's browser -> 127.0.0.1:8776 on the board =ssh, opened from this PC=> 127.0.0.1:8776 here -> the manager

- It listens on this PC's own address only, and answers GET only. It has no way to change anything: no request that
  writes exists here, and what it asks of the manager is two reads, /api/world/state and /api/world-hub/chunk.
- What it passes on is named below (WORLD, VISITOR, ...); anything new in the town's state stays here until it is added.
  Left out on purpose: talk, thoughts, tasks, wallets, the court, saved homes, who has what.
- It never lets a block of the map be asked of the public map servers (live_osm=false): the view shows what this PC has.
- The other machine is written in data/world_window.json: {"board": "user@address", "key": "~/.ssh/...", "alias": "..."}.

    python -m cbm.world_window run      the window and the link to the board, until stopped
    python -m cbm.world_window status | stop
"""
import gzip
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
DATA = os.path.join(ROOT, "data")
PORT = 8776
MANAGER = "http://127.0.0.1:8765"
PER_MIN = 900                   # requests a minute, all callers together: opening the view takes about 60
STATE_S = 2.0                   # the town's state is asked of the manager at most this often
REACH = 25                      # blocks either way of the middle, as the manager itself limits it

FILES = {
    "/": ("world-window.html", "text/html"),
    "/world-window.js": ("world-window.js", "application/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/office.css": ("office.css", "text/css"),
    "/vendor/three.min.js": ("vendor/three.min.js", "application/javascript"),
    **{f"/{n}.js": (f"{n}.js", "application/javascript")
       for n in ("world-roads", "world-traffic", "world-people", "world-town", "world-ground", "world-winter", "world")},
}

# what of the town is passed on. STEADY changes seldom and is most of the bytes: sent again only when it has changed
STEADY = ("buildings", "building_upgrades", "city_props", "interiors", "interior_styles", "placed_vehicles")
MOVING = ("scenery_override", "terrain_relief_scale", "graphics", "live_weather", "weather", "city_hour", "shader_preset",
          "active_biome", "damage_map")
GEO = ("sector_id", "city", "label", "origin_lat", "origin_lon", "target_country", "grid_extent_m", "updated")
MOVER = ("location", "x", "z", "tx", "tz", "yaw", "in_car", "route", "vehicle_class", "activity", "knocked_down_until", "health")
VISITOR = MOVER + ("id", "name", "emoji", "color", "title", "level", "in_jail", "in_court")
BUILDER = MOVER + ("id", "name", "emoji", "color", "role", "level", "is_builder_corps")
CAR = ("id", "label", "color", "x", "z", "yaw", "health", "damage", "police")
PET = ("level", "mood")
HIDDEN = {"owner_handle", "verified_by", "osm_tags", "note"}      # inside the steady lists, dropped wherever they are


def _some(d, keys):
    return {k: d[k] for k in keys if k in d} if isinstance(d, dict) else {}


def _bare(v):
    if isinstance(v, dict):
        return {k: _bare(x) for k, x in v.items() if k not in HIDDEN}
    return [_bare(x) for x in v] if isinstance(v, list) else v


def _each(v, keys):
    return [_some(x, keys) for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def town(state):
    """-> (what moves, what stays, a mark for what stays) out of the manager's /api/world/state"""
    w = state.get("world") if isinstance(state.get("world"), dict) else {}
    agents = w.get("agents") if isinstance(w.get("agents"), dict) else {}
    pets = state.get("pets") if isinstance(state.get("pets"), dict) else {}
    moving = {**_some(w, MOVING), "geo_anchor": _some(w.get("geo_anchor"), GEO),
              "agents": {str(n): _some(a, MOVER) for n, a in agents.items()},
              "visitors": _each(w.get("visitors"), VISITOR), "builder_squad": _each(w.get("builder_squad"), BUILDER),
              "cars": _each(w.get("cars"), CAR)}
    if not moving["geo_anchor"]:
        del moving["geo_anchor"]
    out = {"ok": True, "now": state.get("now"), "pets": {str(n): _some(p, PET) for n, p in pets.items()}, "world": moving}
    steady = _bare(_some(w, STEADY))
    mark = hashlib.sha256(json.dumps(steady, sort_keys=True).encode()).hexdigest()[:16]
    return out, steady, mark


class Window:
    def __init__(self, ask=None, web=WEB, clock=time.monotonic):
        self.ask = ask or self._ask
        self.web, self.clock = web, clock
        self.lock = threading.Lock()
        self.kept, self.at = None, 0.0
        self.count, self.since = 0, clock()

    @staticmethod
    def _ask(path):
        with urllib.request.urlopen(MANAGER + path, timeout=25) as r:
            return json.loads(r.read())

    def busy(self):
        with self.lock:
            now = self.clock()
            if now - self.since >= 60:
                self.count, self.since = 0, now
            self.count += 1
            return self.count > PER_MIN

    def state(self, have=""):
        with self.lock:
            if self.kept is None or self.clock() - self.at >= STATE_S:
                self.kept = town(self.ask("/api/world/state"))
                self.at = self.clock()
            out, steady, mark = self.kept
        if have == mark:
            return {**out, "steady": mark}
        return {**out, "steady": mark, "world": {**out["world"], **steady}}

    def chunk(self, q):
        ix, iz = int(q.get("ix") or 0), int(q.get("iz") or 0)           # (ValueError: said as a bad request)
        if abs(ix) > REACH or abs(iz) > REACH:
            raise ValueError("outside the map")
        digest = q.get("digest") or ""
        if not re.fullmatch(r"[0-9a-f]{0,64}", digest):
            raise ValueError("bad digest")
        r = self.ask("/api/world-hub/chunk?" + urllib.parse.urlencode(
            {"ix": ix, "iz": iz, "mode": "fast", "live_osm": "false", "digest": digest}))
        if isinstance(r, dict):
            r.pop("vault_root", None)                                    # a folder on this PC
            r["real_homes"] = []
        return r


def make_handler(win, port=PORT):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version, sys_version = "WorldWindow", ""
        timeout = 60

        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body, separators=(",", ":")).encode()
            packed = len(body) > 2000 and "gzip" in self.headers.get("Accept-Encoding", "")
            if packed:
                body = gzip.compress(body, 5)
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            if packed:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                             "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            try:
                if self.headers.get("Host", "").lower() not in hosts:    # a web site that points its own name here
                    self.close_connection = True
                    return self._send(403, {"error": "forbidden"})
                if len(self.path) > 300:
                    return self._send(414, {"error": "address too long"})
                if win.busy():
                    return self._send(429, {"error": "slow down"})
                url = urllib.parse.urlsplit(self.path)
                q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
                if url.path in FILES:
                    name, ctype = FILES[url.path]
                    with open(os.path.join(win.web, *name.split("/")), "rb") as f:
                        return self._send(200, f.read(), ctype)
                if url.path == "/ok":
                    return self._send(200, {"ok": True, "window": "open-range"})
                if url.path == "/state":
                    return self._send(200, win.state(q.get("have") or ""))
                if url.path == "/chunk":
                    return self._send(200, win.chunk(q))
                return self._send(404, {"error": "not here"})
            except ValueError:
                self._send(400, {"error": "bad request"})
            except (ConnectionError, TimeoutError) as e:
                self._gone(e)
            except OSError as e:                                         # urllib's own errors are among these
                self._gone(e)

        def _gone(self, _e):
            try:
                self._send(502, {"error": "the manager is not answering"})
            except OSError:
                self.close_connection = True

    return H


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False         # on Windows it would let a second one take the port over

    def handle_error(self, request, client_address):
        pass                            # somebody hung up


# ---- the link to the board

def settings(path=None):
    try:
        with open(path or os.path.join(DATA, "world_window.json"), encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        return {}
    return c if isinstance(c, dict) else {}


def link_command(c, port=PORT):
    """The ssh command: it opens one door, on the board's own address, that leads to this window. No shell, no other door."""
    board, key, alias = str(c.get("board") or ""), str(c.get("key") or ""), str(c.get("alias") or "")
    if not re.fullmatch(r"[A-Za-z0-9._-]+@[A-Za-z0-9][A-Za-z0-9.:-]*", board):
        raise ValueError('data/world_window.json needs "board": "user@address"')
    if alias and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]*", alias):
        raise ValueError("alias is a host name")
    cmd = [shutil.which("ssh") or "ssh", "-N", "-T", "-R", f"127.0.0.1:{port}:127.0.0.1:{port}",
           "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=yes",
           "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3", "-o", "ForwardAgent=no", "-o", "ForwardX11=no"]
    if key:
        cmd += ["-i", os.path.expanduser(key), "-o", "IdentitiesOnly=yes"]
    if alias:
        cmd += ["-o", f"HostKeyAlias={alias}"]
    return cmd + [board]


class Link:
    """Keeps the link up: a board that is off or away is tried again, less and less often, at most every minute."""

    def __init__(self, cmd, note, popen=subprocess.Popen):
        self.cmd, self.note, self.popen = cmd, note, popen
        self.stop, self.proc = threading.Event(), None

    def run(self):
        wait = 3
        while not self.stop.is_set():
            began = time.monotonic()
            try:
                self.proc = self.popen(self.cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                self.note("link: opening")
                said = (self.proc.communicate()[1] or b"").decode("utf-8", "replace").strip()[-300:]
            except OSError as e:
                said = str(e)
            if time.monotonic() - began > 60:
                wait = 3
            if not self.stop.is_set():
                self.note(f"link: down ({said or 'closed'}); trying again in {wait} s")
                self.stop.wait(wait)
                wait = min(60, wait * 2)

    def close(self):
        self.stop.set()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


LOG = os.path.join(DATA, "world_window.log")


def note(text):
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 200_000:
            os.replace(LOG, LOG + ".1")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + " ".join(text.split()) + "\n")
    except OSError:
        pass


def running():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/ok", timeout=3) as r:
            return json.loads(r.read()).get("window") == "open-range"
    except (OSError, ValueError):
        return False


def main(argv):
    what = argv[0] if argv else ""
    if what == "status":
        print("open" if running() else "not running")
        return 0
    if what == "stop":
        with open(os.path.join(DATA, "world_window.stop"), "w") as f:
            f.write("stop")
        for _ in range(20):
            if not running():
                print("stopped")
                return 0
            time.sleep(0.5)
        print("it did not stop")
        return 1
    if what != "run":
        print(__doc__)
        return 2
    cmd = link_command(settings())
    stop = os.path.join(DATA, "world_window.stop")
    try:
        srv = Server(("127.0.0.1", PORT), make_handler(Window()))
    except OSError:
        print("already running" if running() else f"port {PORT} is taken")
        return 1
    if os.path.exists(stop):
        os.remove(stop)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    link = Link(cmd, note)
    threading.Thread(target=link.run, daemon=True).start()
    note("window: open")
    try:
        while not os.path.exists(stop):
            time.sleep(0.5)
        os.remove(stop)
    except KeyboardInterrupt:
        pass
    link.close()
    srv.shutdown()
    note("window: closed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
