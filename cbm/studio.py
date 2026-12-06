"""Scrapwired Studio panel: cached status, an allow-listed proxy to the studio's API, and a start route.

Settings (config.json -> "studio"): url (default http://127.0.0.1:8200), source (default D:/salavage/scrapwired-studio).
Only paths that exist in the studio's studio/main.py and that its own dashboard uses are forwarded:
  /api/studio/call   JSON calls (GET/POST/PUT/PATCH), body {path, method, body}
  /api/studio/raw    non-JSON bodies: the WHEP offer (SDP text) and "upload a file as a take" (raw file bytes).
                     POST handlers get no query string, so the target travels in the body: one JSON line
                     {"path": "...", "type": "<content type for the studio>"}, a newline, then the raw bytes.
  /api/studio/upload POST ?source=&name=&ext=...: "upload a file as a take" for a file of any size. The body is
                     passed on to the studio as it arrives; nothing of it is kept here.
  /api/studio/media  GET ?path=...: take files, proxies and renders, passed on as they arrive with byte ranges, so
                     a video plays and seeks on every route the dashboard is opened on (home network and internet
                     included, where the studio's own port cannot be reached and plain http would be blocked).
  /api/studio/hls/*  GET: the stream server's (MediaMTX) HLS page, player script, playlists and segments for one
                     source, for the live view where WebRTC cannot connect. Nothing else under its port is reachable.
Device-only routes (heartbeat, MediaMTX hooks, legacy deck/phone routes and their uploads) are refused. None of the
allowed routes is sent the studio's deck token or the caller's own cookie; none is read here.
"""
import http.client
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib import error, request
from urllib.parse import unquote, urlencode, urlparse

from . import config
from .server import Raw, Stream

SEG = r"[^/?#]+"
# (method, regex for the path without its query string)
ALLOW = [
    ("GET", r"/api/status"), ("GET", r"/api/sources"), ("GET", r"/api/devices"),
    ("GET", r"/api/episodes"), ("POST", r"/api/episodes"), ("POST", r"/api/episodes/select"),
    ("PATCH", rf"/api/episodes/{SEG}"), ("GET", rf"/api/episodes/{SEG}/plan"), ("PUT", rf"/api/episodes/{SEG}/plan"),
    ("GET", r"/api/director"), ("GET", r"/api/director/markers"),
    ("POST", r"/api/director/(plan|beat|record|mark|auto_advance)"),
    ("GET", r"/api/takes"), ("GET", r"/api/takes/\d+"), ("PATCH", r"/api/takes/\d+"),
    ("POST", r"/api/editor/(transcribe|rough_cut|titles|render)"),
    ("GET", r"/api/jobs"), ("GET", rf"/api/jobs/{SEG}"),
    ("GET", r"/api/editor/(cut|metadata)"),
    ("GET", r"/api/obs"), ("POST", r"/api/obs/scene"), ("POST", r"/api/obs/sources/sync"),
]
# Routes that take a raw (non-JSON) body; reached only through /api/studio/raw.
ALLOW_RAW = [("POST", r"/api/whep/[A-Za-z0-9_-]+"), ("POST", r"/api/takes/upload")]
# Files, streamed through /api/studio/media.
ALLOW_MEDIA = [("GET", r"/api/takes/\d+/file"), ("GET", rf"/api/editor/render/{SEG}/{SEG}")]
_ALLOW_MEDIA = [(m, re.compile(p + r"\Z")) for m, p in ALLOW_MEDIA]
# Under /api/studio/hls/: "<source>/" (the player page) or "<source>/<file>" with one of the types HLS is made of.
_HLS_OK = re.compile(r"[A-Za-z0-9_-]{1,64}/(?:[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}\.(?:m3u8|mp4|m4s|ts|js))?\Z")
_QUERY_OK = re.compile(r"[A-Za-z0-9_=&.%-]{0,300}\Z")
MEDIA_HEADERS = ("Content-Type", "Content-Range", "Accept-Ranges", "Content-Disposition", "Last-Modified", "ETag")
HLS_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; "
           "media-src 'self' blob:; worker-src 'self' blob:; connect-src 'self'; frame-ancestors 'self'")
_ALLOW = [(m, re.compile(p + r"\Z")) for m, p in ALLOW]
_ALLOW_RAW = [(m, re.compile(p + r"\Z")) for m, p in ALLOW_RAW]
_PATH_OK = re.compile(r"[\x21-\x7e]{1,2000}\Z")  # printable ASCII, no spaces or control characters
_TYPE_OK = re.compile(r"[A-Za-z0-9!#$&^_.+-]{1,60}/[A-Za-z0-9!#$&^_.+-]{1,60}\Z")
MAX_BODY = 64_000_000
MAX_HEAD = 4000  # the JSON line in front of a raw body
_lock = threading.Lock()
_cache = {"online": False, "checked": 0, "error": "not checked yet"}
_full = {"status": None}  # the studio's last /api/status payload, for the Devices view
_started = {"proc": None}


def _settings(app):
    c = app.cfg.get("studio", {}) or {}
    return {"url": str(c.get("url") or "http://127.0.0.1:8200").rstrip("/"),
            "source": str(c.get("source") or "D:/salavage/scrapwired-studio")}


def _port(url):
    try:
        return urlparse(url).port or 80
    except ValueError:
        return 80


_OPENER = request.build_opener(request.ProxyHandler({}))  # local studio service: never via a web proxy


def _fetch(base, path, method="GET", body=None, timeout=5, ctype=None):
    """-> (status, content-type, bytes). body: bytes are sent as they are (with ctype), anything else as JSON.
    Raises OSError when the studio cannot be reached."""
    headers = {}
    if isinstance(body, (bytes, bytearray)):
        data = bytes(body)
        headers["Content-Type"] = ctype or "application/octet-stream"
    elif body is None:
        data = None
    else:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    try:
        req = request.Request(base + path, data=data, method=method, headers=headers)
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read(MAX_BODY + 1)
    except error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read(MAX_BODY + 1)
    except error.URLError as e:
        raise OSError(str(e.reason)) from e
    except (http.client.HTTPException, ValueError) as e:
        raise OSError(f"{e.__class__.__name__}: {e}") from e


def _json(base, path, timeout=5):
    st, _, raw = _fetch(base, path, timeout=timeout)
    if st != 200:
        raise OSError(f"HTTP {st}")
    return json.loads(raw.decode("utf-8", "replace"))


def _refresh(app):
    base = _settings(app)["url"]
    out = {"checked": time.time()}
    full = None
    try:
        st = _json(base, "/api/status", timeout=12)  # the studio probes OBS/LLM/STT, which can take ~5 s
        if not isinstance(st, dict):
            raise ValueError("unexpected /api/status reply")
        full = st
        d = st.get("director") or {}
        rec = d.get("recording")
        out.update(online=True, error=None, name=st.get("name"), disk=st.get("disk"),
                   services={"mediamtx": {"ok": bool((st.get("hub") or {}).get("ok")), "live": (st.get("hub") or {}).get("live", [])},
                             "obs": st.get("obs") or {}, "llm": st.get("llm") or {}, "stt": st.get("stt") or {}},
                   episode=d.get("episode"), topic=d.get("topic"), beats=len(d.get("beats") or []),
                   current_beat=d.get("current_beat", 0),
                   recording=bool(rec), recording_info=rec,
                   sources=[{"name": s.get("name"), "live": bool(s.get("live"))} for s in st.get("sources") or []])
        try:
            out["takes"] = len(_json(base, "/api/takes", timeout=5).get("takes") or [])
        except (OSError, ValueError):
            out["takes"] = None
        try:
            jobs = _json(base, "/api/jobs", timeout=5).get("jobs") or []
            out["jobs_running"] = sum(1 for j in jobs if j.get("status") in ("queued", "running"))
        except (OSError, ValueError):
            out["jobs_running"] = None
    except (OSError, ValueError) as e:
        out.update(online=False, error=str(e)[:200], services={}, recording=False)
    with _lock:
        _cache.clear()
        _cache.update(out)
        _full["status"] = full


def start(app):
    def loop():
        while True:
            try:
                _refresh(app)
            except Exception as e:
                with _lock:
                    _cache.update(online=False, error=f"{e.__class__.__name__}: {e}")
            time.sleep(3)
    threading.Thread(target=loop, daemon=True, name="studio-status").start()


def state(app):
    url = _settings(app)["url"]
    with _lock:
        return {**_cache, "url": url, "port": _port(url)}


def _allowed(method, path, table=None):
    if not isinstance(path, str) or not path.startswith("/api/") or "\\" in path or "#" in path or not _PATH_OK.match(path):
        return False
    bare = path.split("?", 1)[0]
    if "//" in bare or any(seg in ("..", ".") for seg in unquote(bare).split("/")) or "%2f" in bare.lower():
        return False
    return any(m == method and rx.match(bare) for m, rx in (_ALLOW if table is None else table))


def _timeout(path):
    bare = path.split("?", 1)[0]
    if bare == "/api/director/plan":
        return 180  # the studio waits for its LLM (ai.llm.timeout_s, 120 s by default)
    if bare == "/api/takes/upload":
        return 180
    if bare.startswith("/api/editor/") or bare == "/api/obs/sources/sync":
        return 60
    return 15


def _reply(status, ctype, raw):
    if len(raw) > MAX_BODY:
        return 413, {"error": "response too large"}
    if "json" in ctype.lower():
        try:
            out = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            out = None
        if out is not None:
            # FastAPI reports errors as {"detail": ...}; the page's fetch helper reads "error"
            if status >= 400 and isinstance(out, dict) and "error" not in out and out.get("detail") is not None:
                d = out["detail"]
                out["error"] = d if isinstance(d, str) else json.dumps(d)[:300]
            return status, out
    return Raw(raw, ctype.split(";")[0].strip() or "application/octet-stream", status)


def _base(app):
    base = _settings(app)["url"]
    return base if urlparse(base).scheme == "http" else None


def _call(app, params, ctx):
    method = str(params.get("method") or "GET").upper()
    path = params.get("path") or ""
    if not _allowed(method, path):
        return 403, {"error": f"studio path not allowed: {method} {str(path)[:80]}"}
    base = _base(app)
    if not base:
        return 500, {"error": "studio url must be http"}
    body = params.get("body") if method != "GET" else None
    if method != "GET" and body is None:
        body = {}
    try:
        status, ctype, raw = _fetch(base, path, method, body, timeout=_timeout(path))
    except OSError as e:
        return 502, {"error": f"studio not reachable: {e}"}
    return _reply(status, ctype, raw)


def _get_call(app, params, ctx):
    p = dict(params)
    p["method"] = "GET"
    return _call(app, p, ctx)


def _raw(app, params, ctx):
    """POST with a non-JSON body for the studio. Body: {"path": ..., "type": ...} + newline + the raw bytes."""
    head, sep, data = (ctx.get("raw") or b"").partition(b"\n")
    try:
        meta = json.loads(head.decode("utf-8")) if sep and len(head) <= MAX_HEAD else None
    except ValueError:
        meta = None
    if not isinstance(meta, dict):
        return 400, {"error": 'expected a JSON line {"path", "type"}, a newline, then the body'}
    path = meta.get("path") or ""
    if not _allowed("POST", path, _ALLOW_RAW):
        return 403, {"error": f"studio path not allowed: POST {str(path)[:80]}"}
    if not data:
        return 400, {"error": "empty body"}
    ctype = str(meta.get("type") or "application/octet-stream").split(";")[0].strip().lower()
    if not _TYPE_OK.match(ctype) or "json" in ctype:
        ctype = "application/octet-stream"
    base = _base(app)
    if not base:
        return 500, {"error": "studio url must be http"}
    try:
        status, rtype, raw = _fetch(base, path, "POST", data, timeout=_timeout(path), ctype=ctype)
    except OSError as e:
        return 502, {"error": f"studio not reachable: {e}"}
    return _reply(status, rtype, raw)


UPLOAD_KEYS = ("source", "name", "ext", "note", "role", "beat", "episode")   # what the studio's upload route takes
MAX_UPLOAD = 100_000_000_000


def _upload(app, params, ctx):
    """A file for the studio to keep as a take, passed on block by block (see server.py, "STREAM" routes)."""
    n, body = int(ctx.get("length") or 0), ctx.get("body")
    if n <= 0 or body is None:
        return 400, {"error": "empty body (the upload needs a Content-Length)"}
    if n > MAX_UPLOAD:
        return 413, {"error": "too large"}
    query = {k: str(params[k])[:200] for k in UPLOAD_KEYS if params.get(k) not in (None, "")}
    ctype = str(ctx.get("type") or "application/octet-stream")
    if not _TYPE_OK.match(ctype) or "json" in ctype:
        ctype = "application/octet-stream"
    base = _base(app)
    if not base:
        return 500, {"error": "studio url must be http"}
    u = urlparse(base)
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=60)
    try:
        conn.putrequest("POST", "/api/takes/upload?" + urlencode(query))
        conn.putheader("Content-Type", ctype)
        conn.putheader("Content-Length", str(n))
        conn.endheaders()
        left = n
        while left:
            block = body.read(min(262144, left))
            if not block:
                raise OSError("the upload stopped before the whole file had arrived")
            conn.send(block)
            left -= len(block)
        conn.sock.settimeout(900)       # the studio checks and probes the whole file before it answers
        r = conn.getresponse()
        return _reply(r.status, r.getheader("Content-Type", ""), r.read(MAX_BODY + 1))
    except (OSError, http.client.HTTPException) as e:
        return 502, {"error": f"upload to the studio failed: {e.__class__.__name__}: {e}"[:240]}
    finally:
        conn.close()


def _pipe(host, port, path, headers=None, timeout=30, extra=()):
    """GET http://host:port/path and hand the reply back as a Stream; redirects are not followed or passed on."""
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", path, headers={k: v for k, v in (headers or {}).items() if v})
        r = conn.getresponse()
    except (OSError, http.client.HTTPException) as e:
        conn.close()
        return 502, {"error": f"studio not reachable: {e.__class__.__name__}: {e}"[:200]}
    if 300 <= r.status < 400:
        conn.close()
        return 502, {"error": f"the studio answered with a redirect ({r.status})"}
    try:
        length = int(r.getheader("Content-Length"))
    except (TypeError, ValueError):
        length = None

    def chunks():
        while True:
            block = r.read1(65536)
            if not block:
                return
            yield block

    head = [(k, r.getheader(k)) for k in MEDIA_HEADERS if r.getheader(k)]
    return Stream(r.status, head + [("Cache-Control", "private, no-store")] + list(extra), chunks(), length, conn.close)


def _media(app, params, ctx):
    """A take, proxy or render file, with the caller's byte range passed on so the player can seek."""
    path = params.get("path") or ""
    if not _allowed("GET", path, _ALLOW_MEDIA):
        return 403, {"error": f"studio path not allowed: GET {str(path)[:80]}"}
    base = _base(app)
    if not base:
        return 500, {"error": "studio url must be http"}
    u = urlparse(base)
    return _pipe(u.hostname, u.port or 80, path.split("?", 1)[0],
                 {"Range": ctx.get("range"), "If-Range": ctx.get("if_range")})


def _hls_port(app):
    """The stream server's HLS port: from config ("studio": {"hls_port"}), else as the studio reports it."""
    c = app.cfg.get("studio", {}) or {}
    if c.get("hls_port"):
        return int(c["hls_port"])
    with _lock:
        full = _full["status"] or {}
    for s in full.get("sources") or []:
        try:
            port = urlparse(str((s.get("urls") or {}).get("read_hls") or "")).port
        except ValueError:
            port = None
        if port:
            return port
    return 8888


def _hls(app, params, ctx):
    """One source's HLS player page and the files it loads, from the stream server beside the studio."""
    rest, query = ctx.get("rest") or "", ctx.get("query") or ""
    if not _HLS_OK.match(rest) or ".." in rest or not _QUERY_OK.match(query):
        return 404, {"error": "not found"}
    base = _base(app)
    if not base:
        return 500, {"error": "studio url must be http"}
    if rest.endswith("/index.m3u8") and "cookieCheck=" not in query:
        # Without this the stream server redirects to set a cookie; with it, and no cookie, it puts the session in
        # the playlist's own addresses instead, which is what a pass-through needs.
        query = (query + "&" if query else "") + "cookieCheck=1"
    page = rest.endswith("/")
    return _pipe(urlparse(base).hostname, _hls_port(app), "/" + rest + ("?" + query if query else ""), timeout=20,
                 extra=[("Content-Security-Policy", HLS_CSP)] if page else ())


def _status(app, params, ctx):
    names = lambda p: p.replace(SEG, "{x}").replace(r"\d+", "{id}").replace("[A-Za-z0-9_-]+", "{name}")
    ep = sorted({f"{m} {names(p)}" for m, p in ALLOW} | {f"{m} {names(p)} (raw body)" for m, p in ALLOW_RAW})
    with _lock:
        full = _full["status"]
    return {**state(app), "studio": full, "endpoints": ep, "source": _settings(app)["source"],
            "command": f'powershell -ExecutionPolicy Bypass -File "{_settings(app)["source"]}/scripts/run.ps1"'}


def _start(app, params, ctx):
    if ctx.get("remote"):
        return 403, {"error": "the studio can only be started from the PC itself"}
    s = _settings(app)
    try:
        _fetch(s["url"], "/api/director", timeout=2)
        return {"ok": True, "already": True, "message": "already running"}
    except OSError:
        pass
    proc = _started["proc"]
    if proc is not None and proc.poll() is None:
        return {"ok": True, "already": True, "message": "starting; give it a few seconds"}
    script = Path(s["source"]) / "scripts" / "run.ps1"
    if not script.is_file():
        return 404, {"error": f"{script} not found"}
    log = config.DATA / "studio" / "run.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    with open(log, "ab") as out:
        _started["proc"] = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            cwd=str(script.parent.parent), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
            creationflags=flags, close_fds=True)
    return {"ok": True, "already": False, "message": "starting", "log": str(log)}


def routes(app):
    return {
        ("GET", "/api/studio/status"): _status,
        ("GET", "/api/studio/call"): _get_call,
        ("POST", "/api/studio/call"): _call,
        ("POST", "/api/studio/raw"): _raw,
        ("STREAM", "/api/studio/upload"): _upload,
        ("GET", "/api/studio/media"): _media,
        ("GET", "/api/studio/hls/*"): _hls,
        ("POST", "/api/studio/start"): _start,
    }
