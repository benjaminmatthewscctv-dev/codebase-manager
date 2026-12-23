"""Web server for the manager.

The main listener binds to 127.0.0.1 only: read endpoints serve the index; write endpoints need the
X-CBM header, which a page on another site cannot send, and every request must address localhost,
which blocks DNS rebinding. An optional second listener (remote.py) serves paired devices over the
tailnet and requires a device token on every request.

Feature modules plug in without editing this file. A module named in EXTENSIONS may define:
  routes(app) -> {("GET" | "POST", "/api/..."): handler}
      handler(app, params, ctx) -> JSON-able object, or (status, object), or Raw(bytes, content_type), or
                                   Stream(...) for a reply passed on as it arrives. A GET path ending in "/*"
                                   answers everything under it (ctx["rest"] is the remainder).
                                   A ("STREAM", path) route is a POST whose body is not read first: the handler
                                   gets ctx["body"] (a file to read ctx["length"] bytes from) and the query string
                                   as params, so an upload of any size passes through without being held here.
      params: the query string (GET) or the JSON body (POST) as a dict
      ctx: {"actor": "local" | "device:<name>", "remote": bool, "route": "local" | "tailscale" | "lan" | "web"
            (the listener, told from the port the connection came in on), "raw": POST body bytes,
            "type": content type}
  state(app) -> object merged into GET /api/state under the module's name (polled every 3 s by the page)
  start(app) -> called once when the server starts
"""
import gzip
import importlib
import json
import mimetypes
import os
import re
import ssl
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import agents, config, desktop, index, programs, query, remote, sealed, security

EXTENSIONS = ("ram_cache", "model_scout", "office", "world_hub", "lanes", "entities", "reinforce", "context_engine", "toolbox", "integrations", "supervisor", "search", "studio", "dispatch", "talk", "persona", "workroom", "elevate", "security", "appupdate", "crew")
STATIC_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
                ".png": "image/png", ".ico": "image/x-icon", ".webmanifest": "application/manifest+json",
                ".json": "application/json", ".woff2": "font/woff2"}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
MAX_BODY = 30_000_000  # room for a short voice recording
MAX_URL = 8192         # on the phone listeners; nothing the pages ask for comes near it
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")


class Raw:
    """A non-JSON reply from a route handler."""

    def __init__(self, body, ctype="text/plain", status=200):
        self.body, self.ctype, self.status = body, ctype, status


class Stream:
    """A reply passed on as it arrives (video files, live segments) instead of being held in memory.
    headers: [(name, value)]; chunks: an iterator of bytes; length: the body size, or None when it is not known
    (sent chunked); close: called when the reply ends, however it ends."""

    def __init__(self, status, headers, chunks, length=None, close=None):
        self.status, self.headers, self.chunks, self.length, self.close = status, headers, chunks, length, close


class App:
    def __init__(self, cfg):
        self.cfg = cfg
        self.mgr = agents.Manager(cfg)
        self.mgr.on_update = self._job_update
        self.cache = {}
        self.lock = threading.Lock()
        self._load_extensions()
        # A GET route whose path ends in "/*" answers everything under it; the rest of the path is ctx["rest"].
        self.prefixes = [(path[:-1], h) for (method, path), h in self.routes.items()
                         if method == "GET" and path.endswith("/*")]
        self.routes.update({
            ("GET", "/api/remote"): lambda app, p, ctx: {**remote.settings(app.cfg), "ip": remote.tailscale_ip(),
                                                         "devices": remote.devices(),
                                                         "lan_info": remote.lan_info(app.cfg),
                                                         "web_info": remote.web_info(app.cfg, bool(p.get("fresh")))},
            ("GET", "/api/remote/routes"): lambda app, p, ctx: remote.routes(app.cfg),
            ("POST", "/api/remote/pair"): self._pair,
            ("POST", "/api/remote/revoke"): lambda app, p, ctx: (403, {"error": "local only"}) if ctx["remote"]
            else {"ok": remote.revoke(p.get("id", ""))},
        })

    def _load_extensions(self):
        """Import each module and take its routes. Two modules that claim one address are noted: the later one
        would answer, and the earlier one's page would be handed its answer."""
        self.routes, self.ext = {}, {}
        self.route_clashes = []
        self._module_files = None
        for name in EXTENSIONS:
            try:
                mod = importlib.import_module("cbm." + name)
            except ImportError as e:
                if e.name != "cbm." + name:
                    print(f"extension {name} failed to load: {e}")
                continue
            self.ext[name] = mod
            if hasattr(mod, "routes"):
                for key, handler in mod.routes(self).items():
                    if key in self.routes:
                        self.route_clashes.append((key, name))
                        print(f"extension {name} claims {key[0]} {key[1]}, which another module already answers")
                    self.routes[key] = handler

    def _pair(self, app, p, ctx):
        if ctx["remote"]:
            return 403, {"error": "devices are paired from the PC's own dashboard"}
        s = remote.settings(self.cfg)
        device, token = remote.pair(p.get("name"))
        ip = remote.tailscale_ip()
        return {"device": {k: device[k] for k in ("id", "name")}, "token": token, "enabled": s["enabled"], "ip": ip,
                "url": f"http://{ip}:{s['port']}/pair?t={token}" if ip else None,
                # opens the Android app directly when tapped on the phone
                "app_url": f"codemap://{ip}:{s['port']}/pair?t={token}" if ip else None}

    def project(self, name):
        """Parsed index for a project, re-read only when the file on disk changes."""
        path = config.INDEX_DIR / f"{name}.json"
        try:
            mt = path.stat().st_mtime_ns
        except OSError:
            return None
        with self.lock:
            hit = self.cache.get(name)
            if hit and hit[0] == mt:
                return hit[1]
        proj = index.load_project(name)
        with self.lock:
            self.cache[name] = (mt, proj)
        return proj

    def summarize(self):
        """Recount fresh/stale/unmapped without rescanning the disk."""
        ws = index.load_workspace()
        if not ws:
            return
        for p in ws["projects"]:
            proj = self.project(p["name"])
            if not proj:
                continue
            status = index.section_status(proj, index.load_cards(p["name"]))
            for k in ("fresh", "stale", "unmapped"):
                p[k] = sum(1 for s in status.values() if s["state"] == k)
        with index.file_lock("index"):
            index._write_json(config.DATA / "workspace.json", ws)

    def _job_update(self, job):
        if job["state"] == "done":
            self.summarize()

    def state(self):
        ws = index.load_workspace() or {"root": self.cfg["root"], "generated": 0, "projects": []}
        out = {**ws, "jobs": self.mgr.snapshot(), "busy": self.mgr.busy(), "blocked": self.mgr.blocked,
               "claude": bool(agents.claude_path()), "model": self.cfg["agent_model"],
               "budget": self.cfg["agent_budget_usd"], "watch": self.cfg["watch_seconds"],
               "changes": index.recent_changes(20), "now": time.time(), "modules": sorted(self.ext),
               "module_files": self.module_files(), "active": self.active()}
        for name, mod in self.ext.items():
            if hasattr(mod, "state"):
                try:
                    out[name] = mod.state(self)
                except Exception as e:
                    out[name] = {"error": f"{e.__class__.__name__}: {e}"}
        return out

    def module_files(self):
        """Which modules have a page script or a stylesheet: {name: ["js", "css"]}. Most modules are server-side
        only, and the page asking for files they do not have costs a phone two wasted round trips each."""
        if self._module_files is None:
            self._module_files = {
                name: kinds for name in sorted(self.ext)
                if (kinds := [k for k in ("js", "css") if (config.WEB_DIR / f"{name}.{k}").is_file()])
            }
        return self._module_files

    def active(self):
        """Running work announced by any manager process on this PC (the CLI's `sync` included)."""
        out = []
        folder = config.DATA / "active"
        try:
            files = list(folder.glob("*.json"))
        except OSError:
            return out
        for f in files:
            try:
                if time.time() - f.stat().st_mtime > 1800:  # its process died without cleaning up
                    f.unlink(missing_ok=True)
                    continue
                rows = index._read_json(f, []) or []
            except OSError:
                continue
            out.extend(r for r in rows if r.get("state") == "running")
        return out[:60]

    def watch(self):
        every = float(self.cfg.get("watch_seconds") or 0)
        while every > 0:
            time.sleep(every)
            try:
                index.build_all(self.cfg)
            except Exception as e:
                print(f"watch: index failed: {e}")

    # ---- actions
    def reindex(self, body):
        only = {body["project"]} if body.get("project") else None
        ws, log = index.build_all(self.cfg, only=only, force=bool(body.get("force")))
        return {"ok": True, "changes": log}

    def dispatch(self, body):
        if not agents.claude_path():
            return {"ok": False, "error": "the 'claude' command was not found on PATH"}
        project = body.get("project")
        sections = body.get("sections")
        mode = body.get("mode") or "needed"
        if sections is not None and mode == "force":
            pairs = [(project, s) for s in sections]
        else:
            pairs = agents.plan(self.cfg, project=project, stale_only=(mode == "stale"),
                                sections=set(sections) if sections is not None else None)
        limit = int(body.get("limit") or 0)
        if limit:
            pairs = pairs[:limit]
        jobs = self.mgr.submit(pairs, body.get("model") or None)
        return {"ok": True, "queued": len(jobs)}

    def cancel(self, body):
        if body.get("all"):
            return {"ok": True, "cancelled": self.mgr.cancel_all()}
        return {"ok": self.mgr.cancel(body.get("id", ""))}

    def source(self, q):
        proj = self.project(q.get("project", ""))
        rel = q.get("file", "")
        rec = next((f for f in proj["files"] if f["p"] == rel), None) if proj else None
        if rec is None:  # only files that are in the index
            return None
        if rec.get("sens"):
            return {"start": 1, "total": rec["lines"],
                    "lines": ["[contents hidden: this file may hold credentials]"]}
        start = max(1, int(q.get("line", 1)) - 2)
        end = min(int(q.get("end", start + 60)) + 2, start + 400)
        try:
            with open(Path(proj["root"]) / rel, encoding="utf-8", errors="replace") as f:
                lines = f.read().split("\n")
        except OSError:
            return None
        return {"start": start, "lines": lines[start - 1:end], "total": len(lines)}

    def search(self, q):
        needle = (q.get("q") or "").strip().lower()
        if len(needle) < 2:
            return []
        ws = index.load_workspace() or {"projects": []}
        exact, partial = [], []
        for p in ws["projects"]:
            if q.get("project") and p["name"] != q["project"]:
                continue
            proj = self.project(p["name"])
            if not proj:
                continue
            for fi, f in enumerate(proj["files"]):
                for si, s in enumerate(f["sy"]):
                    if s["k"] == "module":
                        continue
                    n = s["n"].lower()
                    if needle in n:
                        row = {"project": p["name"], "file": f["p"], "fi": fi, "si": si, "name": s["n"],
                               "parent": s["p"], "kind": s["k"], "line": s["l"]}
                        (exact if n == needle else partial).append(row)
                        if len(partial) > 400:
                            break
        partial.sort(key=lambda r: (not r["name"].lower().startswith(needle), len(r["name"])))
        return (exact + partial)[:60]


class Handler(BaseHTTPRequestHandler):
    app = None
    remote = False  # True on the listeners for phones: every request needs a paired device's token
    near_only = False   # True on the home-network listener
    forwarded = False   # True on the listener Tailscale Funnel publishes: the caller's address is in a header
    deny = 401          # what a refused caller is answered with; _actor sets it
    ports = {}          # {port: route} for every listener (remote.port_routes), set once when the server starts
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "Dispatcher", ""      # the Server header names no software or version

    @property
    def route(self):
        """Which listener this request came in on: local, tailscale, lan or web. It is read from the port the
        connection was accepted on, this PC's own end of the socket, so nothing a caller sends (a header, a host
        name, an address) has a say in it. A port no listener was set up for counts as the website, the least
        trusted route."""
        try:
            port = self.connection.getsockname()[1]
        except (OSError, AttributeError, IndexError):
            return "web"
        return self.ports.get(port, "web")

    def _caller(self):
        """The address a request came from. Behind Funnel every connection is from Tailscale's proxy on this PC,
        which appends the real caller to X-Forwarded-For: the last entry is the one it wrote."""
        ip = self.client_address[0]
        if self.forwarded and remote.near(ip) and self.headers is not None:
            last = self.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
            if last:
                return last[:64]
        return ip

    # ---- the security log: every request a phone listener answers is written down (security.py)
    def handle_one_request(self):
        self.headers = None
        self._sec = {"status": None, "out": 0, "why": None, "who": None, "device": None, "t0": None, "body": None,
                     "made": None, "parsed": False}
        try:
            super().handle_one_request()
        finally:
            if self.remote and not self._sec.get("quiet"):
                try:
                    self._record()
                except Exception:   # the log must never be why a request fails
                    pass

    def parse_request(self):
        ok = super().parse_request()
        self._sec["parsed"], self._sec["t0"] = bool(ok), time.time()
        return ok

    def send_response(self, code, message=None):
        self._sec["status"] = code
        super().send_response(code, message)

    def _request_id(self):
        """The ID this request is logged under. On the website route the proxy in front gives every request one
        (X-Request-Id) and it is kept, so the proxy's log and the manager's name the request alike; on every other
        route, or when what arrived is not an ID, one is made here."""
        rid = getattr(self, "_rid", None)
        if not rid:
            sent = (self.headers.get("X-Request-Id", "") if self.headers is not None else "").strip()
            rid = sent if self.route == "web" and REQUEST_ID_RE.match(sent) else uuid.uuid4().hex
            self._rid = rid
        return rid

    def _health(self, path):
        """The proxy's health check: GET /healthz from this PC itself is answered "ok" and nothing else, without a
        token and without a line in the security log. A request that was passed on for someone else carries
        X-Forwarded-For (Tailscale's proxy and the front door both write it), and is not answered here."""
        if path != "/healthz" or self.route not in ("web", "local"):
            return False
        if self.client_address[0] not in ("127.0.0.1", "::1") or self.headers.get("X-Forwarded-For"):
            return False
        self._sec["quiet"] = True
        self._send(200, "ok", "text/plain")
        return True

    def _broke(self, e):
        """A request that failed inside the manager. The PC's own page is told what broke. A phone listener is told
        only that something did, with the request's ID; what broke is printed to the manager's log under that ID."""
        if not self.remote:
            return self._send(500, {"error": f"{e.__class__.__name__}: {e}"})
        rid = self._request_id()
        url = self._url()
        print(f"request {rid} failed ({self.route}, {self.command} {url.path if url else '?'}): "
              f"{e.__class__.__name__}: {e}", flush=True)
        self._send(500, {"error": "something went wrong on the PC", "request": rid})

    def _url(self):
        """The request's address taken apart, or None when it cannot be (it is then answered 400)."""
        try:
            return urlparse(self.path)
        except ValueError:
            return None

    def _record(self):
        s = self._sec
        if s["status"] is None:
            return                  # the connection closed without asking for anything
        h = self.headers if s["parsed"] else None
        url = self._url() if s["parsed"] else None
        head = lambda name: (h.get(name, "") if h is not None else "")
        rec = {"route": self.route, "ip": self._caller(), "method": self.command or "",
               "path": url.path if url else "", "query": url.query if url else "", "status": s["status"],
               "ua": head("User-Agent")}
        if s["who"]:
            rec.update(device=s["who"], out=s["out"], body=s["body"], made=s["made"],
                       ms=int((time.time() - s["t0"]) * 1000) if s["t0"] else None)
            security.accepted(rec)
            return
        rec.update(why=s["why"] or ("bad_request" if url is None or s["status"] in (400, 414, 431, 501, 505)
                                    else "refused"),
                   device=s["device"], host=head("Host"), referer=head("Referer"), origin=head("Origin"),
                   type=head("Content-Type"), length=head("Content-Length"), via=head("X-Forwarded-For"),
                   peer=self.client_address[0])
        if url is None:
            rec["line"] = (getattr(self, "raw_requestline", b"") or b"")[:200].decode("latin-1", "replace").strip()
        security.refused(rec)

    def _actor(self):
        """-> "local", "device:<name>", or None when the request may not proceed."""
        if not self.remote:
            return "local" if self._local() else None
        token = None
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:].strip()
        if not token:
            for part in self.headers.get("Cookie", "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == "cbm_token":
                    token = v
        ip = self._caller()
        # A phone must be able to tell "this PC no longer knows you" (401) from "not from here" and "slow down":
        # only the first means the pairing is gone.
        if self.near_only and not remote.near(ip):
            self.deny = 421             # the home-network listener answers the home network, the tailnet and this PC
            self._sec["why"] = "not_near"
            return None
        if security.banned(ip):
            self.deny = 429             # banned for what it sent before: turned away before the token is looked at
            self._sec["why"] = "banned"
            return None
        if remote.throttled(ip):
            self.deny = 429
            self._sec["why"] = "throttled"
            return None
        device = remote.check(token)
        if not device:
            remote.throttled(ip, failed=True)
            self._sec["why"] = "bad_token" if token else "no_token"
            return None
        self._sec["who"] = device["name"]
        return f"device:{device['name']}"

    def _stream(self, out):
        """Pass a Stream on chunk by chunk. Once the headers are out nothing else can be sent on this connection,
        so whatever goes wrong after that (either side going away, the source stalling) just closes it."""
        try:
            self.connection.settimeout(60)      # a caller that stops reading must not hold the source open for ever
            self.send_response(out.status)
            for k, v in out.headers:
                self.send_header(k, v)
            if out.length is None:
                self.send_header("Transfer-Encoding", "chunked")
            else:
                self.send_header("Content-Length", str(out.length))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            sent = 0
            for chunk in out.chunks:
                if not chunk:
                    continue
                sent += len(chunk)
                self._sec["out"] += len(chunk)
                self.wfile.write(chunk if out.length is not None else b"%x\r\n%s\r\n" % (len(chunk), chunk))
            if out.length is None:
                self.wfile.write(b"0\r\n\r\n")
            elif sent != out.length:
                self.close_connection = True
            self.connection.settimeout(self.timeout)
        except Exception:
            self.close_connection = True
        finally:
            if out.close:
                out.close()

    def _reply(self, out):
        if isinstance(out, Stream):
            return self._stream(out)
        if isinstance(out, Raw):
            return self._send(out.status, out.body, out.ctype)
        if isinstance(out, tuple):
            return self._send(out[0], out[1])
        return self._send(200, out)

    def _static(self, path):
        name = "index.html" if path == "/" else path.lstrip("/")
        ctype = STATIC_TYPES.get(os.path.splitext(name)[1].lower())
        target = (config.WEB_DIR / name).resolve()
        if not ctype or config.WEB_DIR.resolve() not in target.parents or not target.is_file():
            return False
        if name == "index.html":
            self._send(200, target.read_bytes(), ctype)
            return True
        # A script or a style sheet the page already has is not sent again: the browser asks each time whether it
        # has changed (so an edited file is seen at once), and is told "no" in a few bytes instead of 2.6 MB.
        st = target.stat()
        tag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        if tag in (self.headers.get("If-None-Match") or ""):
            self.send_response(304)
            self.send_header("ETag", tag)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            return True
        self._send(200, target.read_bytes(), ctype, tag=tag)
        return True

    def log_message(self, *a):
        pass

    def _local(self):
        host = self.headers.get("Host", "")
        name = host.rsplit(":", 1)[0] if not host.endswith("]") else host
        return name in LOCAL_HOSTS

    def _send(self, code, body, ctype="application/json", tag=None):
        if isinstance(body, dict) and isinstance(body.get("id"), str):
            self._sec["made"] = body["id"][:80]         # what this request created (a task), for the security log
        if isinstance(body, (dict, list)):
            body = json.dumps(body, separators=(",", ":")).encode()
        elif isinstance(body, str):
            body = body.encode()
        if len(body) > 2000 and "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, 5)
            enc = "gzip"
        else:
            enc = None
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache" if tag else "no-store")
        if tag:
            self.send_header("ETag", tag)
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if ctype == "text/html":
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
                             "frame-ancestors 'none'; base-uri 'self'")
        if enc:
            self.send_header("Content-Encoding", enc)
        self.end_headers()
        self.wfile.write(body)
        self._sec["out"] += len(body)

    def _bad_url(self):
        """An address that cannot be read, or on a phone listener one far longer than any page asks for."""
        if self._url() is None:
            self._sec["why"] = "bad_request"
            self.close_connection = True
            self._send(400, {"error": "bad request"})
            return True
        if self.remote and len(self.path) > MAX_URL:
            self._sec["why"] = "oversize"
            self.close_connection = True
            self._send(414, {"error": "address too long"})
            return True
        return False

    def do_GET(self):
        if self._bad_url():
            return
        url = urlparse(self.path)
        if self._health(url.path):
            return
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if self.remote and url.path == "/pair":
            # First visit from a new phone: swap the one-time link for a cookie, then load the page.
            ip = self._caller()
            paired = None
            if not (security.banned(ip) or remote.throttled(ip) or (self.near_only and not remote.near(ip))):
                paired = remote.check(q.get("t"))
            if not paired:
                remote.throttled(ip, failed=True)
                self._sec["why"] = "bad_pair"
                return self._send(401, "This pairing link is not valid. Create a new one on the PC.", "text/plain")
            self._sec["who"], self._sec["made"] = paired["name"], "pairing cookie"
            secure = "; Secure" if self.near_only or self.forwarded else ""      # both of those are https
            self.send_response(302)
            self.send_header("Set-Cookie", f"cbm_token={q['t']}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict"
                                           + secure)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.deny = 401
        actor = self._actor()
        if actor is None:
            if self.remote:
                return self._send(self.deny, "Not paired. Open the Dispatcher on the PC and pair this device."
                                  if self.deny == 401 else "Not available from here right now.", "text/plain")
            return self._send(403, {"error": "local access only"})
        ctx = {"actor": actor, "remote": self.remote, "route": self.route, "raw": b"", "type": "",
               "query": url.query, "range": self.headers.get("Range"), "if_range": self.headers.get("If-Range")}
        try:
            handler = self.app.routes.get(("GET", url.path))
            if handler:
                return self._reply(handler(self.app, q, ctx))
            for prefix, handler in self.app.prefixes:
                if url.path.startswith(prefix):
                    ctx["rest"] = url.path[len(prefix):]
                    return self._reply(handler(self.app, q, ctx))
            if not url.path.startswith("/api/") and self._static(url.path):
                return
            if url.path == "/api/state":
                return self._send(200, {**self.app.state(), "you": actor})   # "you": how this caller's tasks are signed
            if url.path == "/api/project":
                proj = self.app.project(q.get("name", ""))
                if not proj:
                    return self._send(404, {"error": "unknown project"})
                return self._send(200, query.project_view(proj, index.load_cards(proj["name"])))
            if url.path == "/api/source":
                src = self.app.source(q)
                return self._send(200, src) if src else self._send(404, {"error": "not an indexed file"})
            if url.path == "/api/search":
                return self._send(200, self.app.search(q))
            return self._send(404, {"error": "not found"})
        except (BrokenPipeError, ConnectionError):
            pass
        except Exception as e:
            self._broke(e)

    def do_POST(self):
        if self._bad_url():
            return
        # Read the body before any reply so a rejected request cannot corrupt a kept-alive connection.
        url = urlparse(self.path)
        stream = self.app.routes.get(("STREAM", url.path))      # takes its body as it arrives, of any size
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or (n > MAX_BODY and not stream):
            self.close_connection = True
            return self._send(413, {"error": "bad request size"})
        if stream:
            self.close_connection = True                        # its body is never read here, so nothing may follow it
        self.deny = 401
        actor = self._actor()
        if self.remote and (actor is None or self.headers.get("X-CBM") != "1"):
            # Whoever has no token is answered before a byte of the body is read, and the connection is closed.
            self.close_connection = True
            if actor is not None:
                # The token was right but the header every page of the manager sends was not there: another site
                # trying to act through this device's browser. Written down as an attack, not as the device's own.
                self._sec.update(why="forged", device=self._sec["who"], who=None)
            return self._send(self.deny if actor is None else 401, {"error": "forbidden"})
        raw = self.rfile.read(n) if n and not stream else b""
        if self.remote:
            self._sec["body"] = security.clean_body(self.headers.get("Content-Type", "").split(";")[0].strip().lower(),
                                                    raw, n)
        if actor is None or self.headers.get("X-CBM") != "1":
            return self._send(401 if self.remote else 403, {"error": "forbidden"})
        if not self.remote:
            # The local listener trusts whoever is at this PC, which must not include a command sealed in the
            # workroom: it could otherwise approve its own work here. Its requests change nothing.
            who = sealed.peer(self.client_address[1], self.server.server_address[1])
            if who != "owner":
                return self._send(403, {"error": "requests from inside the workroom cannot change anything here"
                                        if who == "sealed" else
                                        "could not tell which program on this PC sent this request, so it was refused"})
            # A program an agent was let use outside the seal (programs.py) is the owner's account all the same:
            # what it sends here changes nothing either.
            if programs.guest_peer(self.client_address[1], self.server.server_address[1]):
                return self._send(403, {"error": "requests from a program an agent was let use cannot change "
                                                 "anything here"})
            # While an agent holds the real desktop (desktop.py) it could click in the owner's own browser, so
            # this PC's page can take the desktop back and nothing else. The phone is not held up by this.
            if url.path not in desktop.OPEN_WHILE_HELD and desktop.held():
                return self._send(423, {"error": "an agent holds this PC's desktop right now, so this PC's own page "
                                                 "can stop it and change nothing else until that ends. Press Stop "
                                                 "under Agents, Desk, or use your phone."})
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        ctx = {"actor": actor, "remote": self.remote, "route": self.route, "raw": raw, "type": ctype}
        try:
            if stream:
                self.connection.settimeout(120)                 # an upload that stalls gives up its thread
                ctx.update(body=self.rfile, length=n)
                return self._reply(stream(self.app, {k: v[0] for k, v in parse_qs(url.query).items()}, ctx))
            path = url.path
            body = json.loads(raw or b"{}") if ctype in ("application/json", "") else {}
            if not isinstance(body, dict):
                body = {}
            handler = self.app.routes.get(("POST", path))
            if handler:
                return self._reply(handler(self.app, body, ctx))
            route = {"/api/reindex": self.app.reindex, "/api/agents": self.app.dispatch,
                     "/api/agents/cancel": self.app.cancel}.get(path)
            if not route:
                return self._send(404, {"error": "not found"})
            self._send(200, route(body))
        except (BrokenPipeError, ConnectionError):
            pass
        except Exception as e:
            self._broke(e)


IDLE_S = 120    # a phone listener gives up on a caller that sends nothing for this long (a page asks every few seconds)


class _TlsServer(ThreadingHTTPServer):
    """An HTTPS listener. The handshake is done in each connection's own thread, with a time limit, so a caller that
    connects and then says nothing cannot hold everyone else up."""
    daemon_threads = True
    ctx = None

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(10)
            request = self.ctx.wrap_socket(request, server_side=True)
            request.settimeout(None)
        except (OSError, ssl.SSLError) as e:
            # The firewall keeps everyone but the home network away from this port. Something from further off that
            # got here and could not even finish the handshake is worth a line (a phone giving up is not).
            if not remote.near(client_address[0]):
                security.refused({"route": "lan", "ip": client_address[0], "why": "not_near", "status": 0,
                                  "line": f"no TLS handshake: {e.__class__.__name__}"})
            self.shutdown_request(request)
            return
        super().process_request_thread(request, client_address)


def _stop_when_moved(httpd, host, every=60):
    """Stop a listener once this PC no longer has the address it was bound to (a new lease, another network)."""
    while True:
        time.sleep(every)
        if remote.lan_bind() != host:
            httpd.shutdown()
            return


def _serve_lan(rs):
    """The listener for phones on the home network. Windows Firewall decides which networks reach it (the rule made
    by RUN-10 allows only private networks, and only their own subnet); the handler also turns away any address
    that is not nearby."""
    state = remote._lan_state
    while True:
        try:
            cert, key, _ = remote.lan_cert()
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(cert, key)
            # Bound to this PC's own home-network address and no other, so the listener does not answer on the
            # tailnet, a tunnel or a virtual switch. When that address goes away the listener stops and the loop
            # binds the new one.
            host = remote.lan_bind()
            if not host:
                raise OSError("this PC has no home-network address yet")
            httpd = _TlsServer((host, rs["lan_port"]), type("LanHandler", (Handler,), {
                "remote": True, "near_only": True, "timeout": IDLE_S}))
            httpd.ctx = ctx
            state.update(listening=True, error=None)
            print(f"Home-network access for paired devices: https://{host}:{rs['lan_port']}", flush=True)
            threading.Thread(target=_stop_when_moved, args=(httpd, host), daemon=True, name="lan-address").start()
            try:
                httpd.serve_forever()
            finally:
                httpd.server_close()
            state.update(listening=False, error=None)
        except (OSError, RuntimeError, ssl.SSLError) as e:
            if state["error"] != str(e):
                print(f"Home-network listener could not start on port {rs['lan_port']}: {e}; trying again every "
                      f"60 s.", flush=True)
            state.update(listening=False, error=str(e))
        time.sleep(60)


def _serve_web(rs):
    """The listener Tailscale Funnel publishes. It answers only on this PC (127.0.0.1): the only way in from
    outside is Funnel's own proxy, which ends the public https connection here and passes the request on."""
    state = remote._web_state
    while True:
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", rs["web_port"]), type("WebHandler", (Handler,), {
                "remote": True, "forwarded": True, "timeout": IDLE_S}))
            httpd.daemon_threads = True
            state.update(listening=True, error=None)
            print(f"Web access for paired devices: listening on 127.0.0.1:{rs['web_port']} for Tailscale Funnel "
                  f"({remote.funnel_url(rs['web_port'], fresh=True) or (rs['web_front_port'] and remote.funnel_url(rs['web_front_port'], fresh=True)) or 'Funnel is not publishing it yet'})",
                  flush=True)
            httpd.serve_forever()
        except OSError as e:
            if state["error"] != str(e):
                print(f"Web listener could not start on port {rs['web_port']}: {e}; trying again every 60 s.",
                      flush=True)
            state.update(listening=False, error=str(e))
        time.sleep(60)


def _serve_remote(rs):
    """The listener for paired phones. The manager now starts when the owner logs on, often before Tailscale has an
    address, so this keeps trying until it can listen, and tries again if the listener ever stops."""
    told = None
    while True:
        host = remote.tailscale_ip() if rs["host"] == "tailscale" else rs["host"]
        if not host:
            if told != "down":
                told = "down"
                print("Remote access is enabled but Tailscale is not up yet; trying again every 20 s.", flush=True)
        else:
            try:
                rhttpd = ThreadingHTTPServer((host, rs["port"]), type("RemoteHandler", (Handler,), {
                    "remote": True, "timeout": IDLE_S}))
                rhttpd.daemon_threads = True
                told = None
                print(f"Remote access for paired devices: http://{host}:{rs['port']}", flush=True)
                rhttpd.serve_forever()
            except OSError as e:
                if told != str(e):
                    told = str(e)
                    print(f"Remote listener could not start on {host}:{rs['port']}: {e}; trying again every 20 s.",
                          flush=True)
        time.sleep(20)


def serve(cfg, port=8765):
    if index.load_workspace() is None:
        print("Building the first index...")
    index.build_all(cfg)
    app = App(cfg)
    Handler.app = app
    Handler.ports = remote.port_routes(cfg)
    httpd = ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("PORT") or port)), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=app.watch, daemon=True).start()
    for name, mod in app.ext.items():
        if hasattr(mod, "start"):
            try:
                mod.start(app)
            except Exception as e:
                print(f"extension {name} did not start: {e}")
    print(f"Codebase Manager: http://127.0.0.1:{httpd.server_address[1]}  (workspace {cfg['root']})")
    rs = remote.settings(cfg)
    if rs["enabled"]:
        threading.Thread(target=_serve_remote, args=(rs,), daemon=True, name="remote-listener").start()
    if rs["lan"]:
        threading.Thread(target=_serve_lan, args=(rs,), daemon=True, name="lan-listener").start()
    if rs["web"]:
        threading.Thread(target=_serve_web, args=(rs,), daemon=True, name="web-listener").start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("stopping")
        app.mgr.cancel_all()
