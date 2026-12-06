"""The security log of the phone listeners (Tailscale, home network, website), and the lockouts.

Every request one of those listeners answers is written down here, in data/security/:

  attacks.jsonl   one line for every request that was refused: when, over which route, the caller's address, what
                  was asked for and how it was answered. A request for a page nothing here has (/.env, /wp-login.php)
                  or one carrying an exploit string is marked as that. Harbor's Sentry reads this file.
  access.jsonl    what paired devices asked for and changed: every request that was let in, with the device, its
                  address, a short copy of what a POST carried and the task it started. A request repeated inside
                  five minutes (the page asks for its state every few seconds) is counted, not written again.
  events.jsonl    bans, a device used from an address it has not used before, and what the connection watcher
                  (conns.py) noticed.
  bans.json       the addresses that are turned away, and until when.
  known.json      the networks each device has used on the website route.

Lockouts. remote.throttled slows guessing: twelve refused requests in a minute and the address waits out the
minute. On top of that, an address that is locked out three times in an hour is banned for an hour, an address
that asks for a trap page or sends an exploit string is banned for a day, and an address banned before is banned
for longer. A ban is checked before the token is looked at. Addresses on this PC, the home network and the
tailnet are never banned (the minute's wait still applies to them).

Nothing here is a secret, but it is the owner's. The log and its controls (the Security tab, web/security.js) are
served on the PC's own page and to a paired phone that comes in over Tailscale, and to nothing else: not over the
home network and never over the website route, so a copied token cannot read the log or lift a ban from outside.

The same tab manages Harbor's Sentry (the attack watch of the Harbor server on this PC) without holding any of
Harbor's passwords: Sentry writes what it knows to data/security/harbor/state.json and runs the commands this
module appends to commands.jsonl beside it (ban, unban, allow, disallow, trace). The two switches that need
administrator rights, Windows' log of dropped packets (port scans) and blocking at the firewall, are asked for as an
admin request (elevate.py): a fixed command, run only after the phone signs it with a fingerprint.
"""
import ipaddress
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qsl, unquote

from . import audit, config, remote

MAX_FILE = 20_000_000       # a log this large is set aside (one older copy is kept) and started again
FOLD_S = 300                # a repeated request is counted for this long before it is written again
HOUR, DAY = 3600, 86400
LOCKOUTS, LOCKOUT_WINDOW = 3, HOUR
# Paths no page of the manager has: only something probing for other software asks for them.
TRAPS = ("/.env", "/.git", "/.aws", "/.ssh", "/.svn", "/.vscode", "/.ds_store", "/wp-", "/wordpress", "/xmlrpc.php",
         "/phpmyadmin", "/pma", "/mysql", "/admin", "/administrator", "/login", "/cgi-bin", "/vendor/", "/actuator",
         "/boaform", "/owa", "/autodiscover", "/ecp", "/server-status", "/config.", "/backup", "/shell", "/solr",
         "/jenkins", "/hudson", "/manager/html", "/hnap1", "/sdk", "/console", "/telescope", "/_ignition",
         "/api/v1/", "/v1/", "/v2/", "/remote/login", "/geoserver", "/druid", "/nacos", "/portal")
EXPLOITS = ("../", "..\\", "%2e%2e", "/etc/passwd", "/etc/shadow", "win.ini", "<script", "union select",
            "select%20", "${jndi", "jndi:", "cmd.exe", "powershell", "/bin/sh", "/bin/bash", "wget ", "curl ",
            "php://", "base64_decode", "eval(", "system(", "%00", "\x00", "() {", "<?php", "{{", "sleep(")
SCORE = {"trap": 100, "exploit": 90, "bad_token": 60, "bad_pair": 60, "forged": 60, "not_near": 50,
         "bad_request": 50, "oversize": 50, "throttled": 40, "no_token": 25, "banned": 10}
_HIDE = re.compile(r"^t$|token|passw|secret|key|auth|signature|cookie", re.I)

_write_lock = threading.Lock()
_lock = threading.Lock()
_bans, _bans_at, _bans_seen = {}, 0.0, 0.0
_lockouts = {}              # address -> [when the minute's limit was reached]
_folds = {}                 # (route, address, device, method, path, query, status) -> [first, last, again, bytes out]
_known, _known_dirty = None, False
_recent = []                # the newest alerts, for the page
_count = {"refused": 0, "accepted": 0, "alerts": 0, "since": time.time()}
_flusher = None


def folder():
    return config.DATA / "security"


def _append(name, rec):
    path = folder() / name
    line = json.dumps(rec, separators=(",", ":"), default=str) + "\n"      # ASCII, one line, whatever was sent
    with _write_lock:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                if path.stat().st_size > MAX_FILE:
                    os.replace(path, path.with_name(path.stem + ".1" + path.suffix))
            except OSError:
                pass
            with open(path, "a", encoding="ascii") as f:
                f.write(line)
        except OSError:
            pass            # a log that cannot be written must not stop the manager answering


def _cut(s, n=200):
    s = str(s if s is not None else "")
    return s if len(s) <= n else f"{s[:n]}...[{len(s)} in all]"


# ---------------------------------------------------------------- what is kept of a request
def clean_query(query):
    """The query string with every value that could be a credential taken out, and nothing overlong."""
    if not query:
        return ""
    try:
        pairs = parse_qsl(query, keep_blank_values=True, max_num_fields=40)
    except ValueError:
        return _cut(re.sub(r"=[^&]*", "=<cut>", query), 300)
    return _cut("&".join(f"{_cut(k, 60)}={'<hidden>' if _HIDE.search(k) else _cut(v, 200)}" for k, v in pairs), 800)


def _small(v, key="", depth=0):
    if key and _HIDE.search(key):
        return "<hidden>"
    if isinstance(v, str):
        return _cut(audit.scrub(v), 300)
    if isinstance(v, (bool, int, float)) or v is None:
        return v
    if depth >= 3:
        return "..."
    if isinstance(v, dict):
        return {_cut(k, 60): _small(x, str(k), depth + 1) for k, x in list(v.items())[:20]}
    if isinstance(v, (list, tuple)):
        return [_small(x, key, depth + 1) for x in list(v)[:10]]
    return _cut(v, 100)


def clean_body(ctype, raw, length=None):
    """A short copy of what a POST carried: a JSON body with long values cut and credentials taken out; of anything
    else (a recording, an upload) only its type and size."""
    if not raw:
        return {"type": ctype, "bytes": int(length)} if length else None
    if ctype in ("application/json", ""):
        try:
            small = _small(json.loads(raw))
        except (ValueError, RecursionError):
            return {"type": ctype, "bytes": len(raw), "unreadable": True}
        text = json.dumps(small, default=str)
        return small if len(text) <= 2400 else {"cut": text[:2400], "bytes": len(raw)}
    return {"type": ctype, "bytes": len(raw)}


def classify(why, path, query):
    """What a refused request was: a trap page, an exploit string, or the plain reason it was refused for."""
    p = (path or "").lower()
    if any(p == t or p.startswith(t) for t in TRAPS):
        return "trap"
    s = p + "?" + (query or "").lower()
    for text in (s, unquote(s)):
        if any(m in text for m in EXPLOITS):
            return "exploit"
    return why or "refused"


# ---------------------------------------------------------------- bans
def ban_key(ip):
    """What a ban is kept under: the address itself, or the /64 network of an IPv6 address (one caller has all
    of it). None for an address that is never banned: this PC, the home network, the tailnet, or not an address."""
    try:
        a = ipaddress.ip_address(str(ip).split("%")[0].strip())
    except ValueError:
        return None
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    if remote.near(str(a)):
        return None
    return _net64(a)


def _net64(a):
    return str(a) if a.version == 4 else str(ipaddress.IPv6Network((int(a) >> 64 << 64, 64)))


def _bans_file():
    return folder() / "bans.json"


def _load_bans(now):
    """Called with the lock held. The file is read again when it has changed (the command line can lift a ban)."""
    global _bans, _bans_at, _bans_seen
    if now - _bans_seen < 2:
        return
    _bans_seen = now
    try:
        at = _bans_file().stat().st_mtime
    except OSError:
        at = 0.0
    if at == _bans_at:
        return
    _bans_at = at
    try:
        data = json.loads(_bans_file().read_text(encoding="utf-8")) if at else {}
        _bans = {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        _bans = {}


def _save_bans(now):
    global _bans_at
    for k in [k for k, b in _bans.items() if now - b.get("until", 0) > 30 * DAY]:      # long over: forgotten
        _bans.pop(k, None)
    path = _bans_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(path) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_bans, f, indent=1)
        os.replace(tmp, path)
        _bans_at = path.stat().st_mtime
    except OSError:
        pass


def banned(ip, now=None):
    key = ban_key(ip)
    if not key:
        return False
    now = time.time() if now is None else now
    with _lock:
        _load_bans(now)
        b = _bans.get(key)
        return bool(b and b.get("until", 0) > now)


def ban(ip, seconds, reason, now=None, exact=False):
    """Turn an address away for a while. One banned before is banned for longer: a day, then a week (exact: for
    just as long as asked, the owner's own choice). -> the ban, or None for an address that is never banned."""
    key = ban_key(ip)
    if not key:
        return None
    now = time.time() if now is None else now
    with _lock:
        _bans_seen_reset()
        _load_bans(now)
        b = dict(_bans.get(key) or {"first": now, "count": 0})
        if exact:
            b["until"] = 0
        elif b["count"] >= 2:
            seconds = max(seconds, 7 * DAY)
        elif b["count"] >= 1:
            seconds = max(seconds, DAY)
        b.update(until=max(b.get("until", 0), now + seconds), reason=_cut(reason, 200), last=now, count=b["count"] + 1)
        _bans[key] = b
        _save_bans(now)
    # The owner's own block is a change they made, not something to be alerted about.
    event("ban", "notice" if exact else "alert", address=key, hours=round(seconds / HOUR, 2), reason=reason,
          times=b["count"])
    return b


def _bans_seen_reset():
    global _bans_seen
    _bans_seen = 0.0


def unban(ip):
    try:
        key = _net64(ipaddress.ip_address(str(ip).split("/")[0].strip()))
    except ValueError:
        return False
    now = time.time()
    with _lock:
        _bans_seen_reset()
        _load_bans(now)
        had = _bans.pop(key, None)
        if had:
            _save_bans(now)
    if had:
        event("unban", "notice", address=key)
    return bool(had)


def bans(now=None):
    now = time.time() if now is None else now
    with _lock:
        _load_bans(now)
        return [{"address": k, **b} for k, b in sorted(_bans.items(), key=lambda kv: -kv[1].get("until", 0))
                if b.get("until", 0) > now]


# ---------------------------------------------------------------- events
def event(kind, level="notice", **facts):
    """Something worth a line of its own: a ban, a new address, a connection that should not be there."""
    rec = {"t": round(time.time(), 3), "kind": kind, "level": level, **{k: _small(v) for k, v in facts.items()}}
    _append("events.jsonl", rec)
    if level == "alert":
        with _lock:
            _count["alerts"] += 1
            _recent.append(rec)
            del _recent[:-30]
    return rec


# ---------------------------------------------------------------- requests
def refused(rec, now=None):
    """A request a phone listener turned away. rec: route, ip, method, path, query, status, why, and whatever else
    is known of the caller. Written to attacks.jsonl, and counted towards a ban. -> the line as written."""
    now = time.time() if now is None else now
    ip = rec.get("ip") or ""
    kind = classify(rec.get("why"), rec.get("path"), rec.get("query"))
    line = {"t": round(now, 3), "route": rec.get("route"), "ip": ip, "kind": kind, "score": SCORE.get(kind, 25),
            "method": _cut(rec.get("method"), 12), "path": _cut(rec.get("path"), 300),
            "q": clean_query(rec.get("query")), "status": rec.get("status"), "why": rec.get("why")}
    for k, n in (("ua", 200), ("host", 120), ("referer", 200), ("origin", 120), ("type", 80), ("via", 200),
                 ("peer", 64), ("line", 200)):
        if rec.get(k):
            line[k] = _cut(rec[k], n)
    if rec.get("length"):
        line["length"] = rec["length"]
    if rec.get("device"):
        line["device"] = rec["device"]          # a paired device that left out what a POST needs
    _append("attacks.jsonl", line)
    with _lock:
        _count["refused"] += 1
    if kind in ("trap", "exploit"):
        ban(ip, DAY, f"{kind}: {line['method']} {line['path']}", now)
    elif kind == "throttled":
        hit = False
        with _lock:
            times = [t for t in _lockouts.get(ip, []) if now - t < LOCKOUT_WINDOW]
            if not times or now - times[-1] >= 60:          # one lockout a minute, however often it is refused in it
                times.append(now)
            _lockouts[ip] = times
            if len(times) >= LOCKOUTS:
                _lockouts.pop(ip, None)
                hit = True
            if len(_lockouts) > 5000:
                _lockouts.clear()
        if hit:
            ban(ip, HOUR, f"locked out {LOCKOUTS} times in an hour for requests without a valid token", now)
    return line


def _net(ip):
    try:
        a = ipaddress.ip_address(str(ip).split("%")[0])
    except ValueError:
        return None
    if a.version == 4:
        return str(ipaddress.IPv4Network((int(a) >> 8 << 8, 24)))
    return str(ipaddress.IPv6Network((int(a) >> 80 << 80, 48)))


def _known_file():
    return folder() / "known.json"


def _note_address(device, ip, now):
    """The first time a device is let in over the website from a network it has not used, that is written down:
    a token that turns up somewhere new is how a stolen one shows itself."""
    global _known, _known_dirty
    net = _net(ip)
    if not net or not device:
        return
    with _lock:
        if _known is None:
            try:
                _known = json.loads(_known_file().read_text(encoding="utf-8"))
                if not isinstance(_known, dict):
                    _known = {}
            except (OSError, ValueError):
                _known = {}
        nets = _known.setdefault(device, {})
        new = net not in nets
        first = not nets
        row = nets.setdefault(net, {"first": now, "n": 0})
        row["last"], row["n"] = now, row["n"] + 1
        if len(nets) > 400:                                  # a phone on mobile data collects many; the oldest go
            for k in sorted(nets, key=lambda k: nets[k].get("last", 0))[:100]:
                nets.pop(k, None)
        _known_dirty = True
    if new:
        event("new_address", "notice", device=device, address=ip, network=net,
              note="the first network this device used on the website route" if first else
              "this device had not used the website route from this network before")
        _save_known()


def _save_known():
    global _known_dirty
    with _lock:
        if not _known_dirty or _known is None:
            return
        data, _known_dirty = json.dumps(_known), False
    try:
        folder().mkdir(parents=True, exist_ok=True)
        tmp = str(_known_file()) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, _known_file())
    except OSError:
        pass


def accepted(rec, now=None):
    """A request from a paired device that was let in. rec: route, ip, device, method, path, query, status, out
    (bytes sent), ms, body (a POST's, already made small), made (the id of what it created).
    -> the line written, or None when it was only counted."""
    now = time.time() if now is None else now
    q = clean_query(rec.get("query"))
    key = (rec.get("route"), rec.get("ip"), rec.get("device"), rec.get("method"), rec.get("path"), q, rec.get("status"))
    with _lock:
        _count["accepted"] += 1
        fold = _folds.get(key)
        # A POST changes something, so each one is written; reads that repeat are counted.
        if fold and rec.get("method") != "POST" and now - fold[0] < FOLD_S:
            fold[1], fold[2], fold[3] = now, fold[2] + 1, fold[3] + int(rec.get("out") or 0)
            return None
        if rec.get("method") != "POST" and len(_folds) < 5000:
            _folds[key] = [now, now, 0, 0]
    line = {"t": round(now, 3), "route": rec.get("route"), "ip": rec.get("ip"), "device": rec.get("device"),
            "method": _cut(rec.get("method"), 12), "path": _cut(rec.get("path"), 300), "q": q,
            "status": rec.get("status"), "out": int(rec.get("out") or 0), "ms": rec.get("ms")}
    for k in ("body", "made", "ua"):
        if rec.get(k) not in (None, ""):
            line[k] = _cut(rec[k], 160) if k == "ua" else rec[k]
    _append("access.jsonl", line)
    if rec.get("route") == "web":
        _note_address(rec.get("device"), rec.get("ip"), now)
    return line


def flush(now=None, everything=False):
    """Write down the repeats that were only counted: one line for each request asked again, with how often."""
    now = time.time() if now is None else now
    out = []
    with _lock:
        for key, (first, last, again, size) in list(_folds.items()):
            if everything or now - first >= FOLD_S:
                _folds.pop(key, None)
                if again:
                    out.append({"t": round(last, 3), "route": key[0], "ip": key[1], "device": key[2], "method": key[3],
                                "path": _cut(key[4], 300), "q": key[5], "status": key[6], "again": again,
                                "since": round(first, 3), "out": size})
    for line in out:
        _append("access.jsonl", line)
    _save_known()
    return len(out)


# ---------------------------------------------------------------- reading it back
def read(name, since=0.0, limit=20000):
    """The lines of one log from `since` on, oldest first (the copy set aside at 20 MB is read too)."""
    out = []
    path = folder() / name
    for p in (path.with_name(path.stem + ".1" + path.suffix), path):
        try:
            with open(p, encoding="ascii", errors="replace") as f:
                for raw in f:
                    try:
                        rec = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(rec, dict) and rec.get("t", 0) >= since:
                        out.append(rec)
        except OSError:
            continue
    return out[-limit:]


def summary(hours=24.0, ip=None):
    """What happened in the last `hours`: who was refused and what they tried, who was let in and what they read and
    changed, the bans, and what else was noticed."""
    now = time.time()
    since = now - hours * HOUR
    flush(now)
    attacks = [a for a in read("attacks.jsonl", since) if not ip or a.get("ip") == ip]
    access = [a for a in read("access.jsonl", since) if not ip or a.get("ip") == ip]
    callers = {}
    for a in attacks:
        c = callers.setdefault(a.get("ip") or "?", {"address": a.get("ip") or "?", "requests": 0, "kinds": {},
                                                    "routes": set(), "first": a["t"], "last": a["t"], "tried": [],
                                                    "agents": set(), "worst": 0})
        c["requests"] += 1
        c["kinds"][a.get("kind")] = c["kinds"].get(a.get("kind"), 0) + 1
        c["routes"].add(a.get("route"))
        c["last"] = a["t"]
        c["worst"] = max(c["worst"], a.get("score") or 0)
        what = f"{a.get('method')} {a.get('path')}" + (f"?{a['q']}" if a.get("q") else "")
        if what not in c["tried"] and len(c["tried"]) < 12:
            c["tried"].append(what)
        if a.get("ua") and len(c["agents"]) < 4:
            c["agents"].add(a["ua"])
    active = {b["address"] for b in bans(now)}
    who = sorted(callers.values(), key=lambda c: (-c["worst"], -c["requests"]))
    for c in who:
        c["routes"], c["agents"] = sorted(r for r in c["routes"] if r), sorted(c["agents"])
        c["banned"] = ban_key(c["address"]) in active
        c["own"] = ban_key(c["address"]) is None        # this PC, the home network, the tailnet: never blocked
    devices = {}
    for a in access:
        d = devices.setdefault((a.get("device"), a.get("route"), a.get("ip")),
                               {"device": a.get("device"), "route": a.get("route"), "address": a.get("ip"),
                                "requests": 0, "out": 0, "first": a["t"], "last": a["t"], "read": {}, "changed": []})
        n = int(a["again"]) if a.get("again") else 1       # a line of repeats stands for that many requests
        d["requests"] += n
        d["out"] += int(a.get("out") or 0)
        d["last"] = max(d["last"], a["t"])
        if a.get("method") == "POST":
            if len(d["changed"]) < 40:
                d["changed"].append({k: a[k] for k in ("t", "path", "status", "body", "made") if a.get(k) is not None})
        else:
            what = a.get("path") + (f"?{a['q']}" if a.get("q") else "")
            d["read"][what] = d["read"].get(what, 0) + n
    seen = sorted(devices.values(), key=lambda d: -d["last"])
    for d in seen:
        d["read"] = [{"what": k, "times": v} for k, v in sorted(d["read"].items(), key=lambda kv: -kv[1])[:40]]
    return {"hours": hours, "now": now, "refused": len(attacks), "callers": who[:50], "devices": seen[:50],
            "alerts_since_start": recent(),
            "bans": bans(now), "events": [e for e in read("events.jsonl", since) if e.get("level") != "info"
                                          and (not ip or ip in json.dumps(e))][-60:],
            "files": str(folder())}


# ---------------------------------------------------------------- the manager's hooks
def start(app):
    """Start writing down the repeats every minute, and watch the manager's own connections."""
    global _flusher
    try:
        # The attack log exists from the start, empty: whatever reads it (Harbor's Sentry) begins at its end, and
        # must not take the first refusals ever written for old ones.
        folder().mkdir(parents=True, exist_ok=True)
        open(folder() / "attacks.jsonl", "a", encoding="ascii").close()
    except OSError:
        pass
    if _flusher is None:
        def loop():
            while True:
                time.sleep(60)
                try:
                    flush()
                except Exception:
                    pass
        _flusher = threading.Thread(target=loop, daemon=True, name="security-log")
        _flusher.start()
    expect = remote.port_routes(app.cfg)
    try:
        from . import conns
        if (app.cfg.get("security") or {}).get("watch_connections", True):
            conns.start(expect, event)
    except Exception as e:      # the request log works without it
        event("watch_failed", "notice", error=f"{e.__class__.__name__}: {e}")


def state(app):
    """Counts only: /api/state is also what a phone's page asks for, and the log itself stays at the PC."""
    with _lock:
        out = {"refused": _count["refused"], "alerts": _count["alerts"], "since": _count["since"]}
    out["blocked"] = len(bans())
    return out


def recent():
    with _lock:
        return list(_recent[-10:])


# ---------------------------------------------------------------- Harbor's Sentry, through a shared folder
HARBOR_STALE_S = 60         # Sentry writes its state at least every 15 s; older than this and Harbor is not running
HARBOR_DO = ("ban", "unban", "allow", "disallow", "trace", "refresh")
SWITCH_SCRIPT = config.script_path("14-harbor-sentry-switch.ps1")
SWITCHES = {"portscan": ("-PortScan", "Windows' log of dropped packets, which Sentry's port-scan watch reads"),
            "blocking": ("-Blocking", "Harbor's Sentry blocking banned addresses at Windows Firewall"),
            # Not an on/off switch: it lets the Security page show and manage Sentry (two lines of Harbor's settings).
            "link": ("-Link -PortScan on", "link Harbor's Sentry to the Security page and turn on Windows' log of "
                                           "dropped packets for its port-scan watch")}
RUN_LINK = config.script_path("RUN-13-HARBOR-PORT-SCAN-LOG.cmd")
_fwlog = {"at": 0.0, "on": None}


def harbor_dir():
    return folder() / "harbor"


def harbor_state():
    """What Harbor's Sentry last wrote for the Security page: its status, bans, sources, events and allow list."""
    path = harbor_dir() / "state.json"
    data = None
    for _ in range(4):          # Sentry replaces the file every few seconds; a read can land on the swap
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            break
        except FileNotFoundError:
            return {"linked": False, "why": "Harbor is not sharing its Sentry with this page yet.", "run": RUN_LINK}
        except (OSError, ValueError):
            time.sleep(0.05)
    if not isinstance(data, dict):
        return {"linked": False, "why": "What Harbor wrote could not be read.", "run": RUN_LINK}
    age = time.time() - float(data.get("t") or 0)
    return {**data, "linked": True, "age": int(age), "alive": age < HARBOR_STALE_S}


def harbor_do(do, ip="", hours=None, note="", by="local"):
    """Ask Harbor's Sentry for one thing. -> the command as written; Sentry reports what came of it in its state."""
    if do not in HARBOR_DO:
        raise ValueError("not something Sentry can be asked for")
    cmd = {"id": secrets.token_hex(6), "do": do, "ip": _cut(str(ip or "").strip(), 60), "t": time.time(), "by": by}
    if hours:
        cmd["hours"] = max(0.1, min(float(hours), 24 * 365))
    if note:
        cmd["note"] = _cut(str(note), 100)
    path = harbor_dir() / "commands.jsonl"
    with _write_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if path.stat().st_size > 1_000_000:      # Sentry starts a smaller file from its beginning
                os.replace(path, path.with_name("commands.1.jsonl"))
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(cmd) + "\n")
    if do not in ("refresh", "trace"):
        event("harbor_command", "notice", do=do, address=cmd["ip"], by=by, id=cmd["id"])
    return cmd


def firewall_log_on(now=None):
    """Whether Windows Firewall logs the packets it drops (True, False, or None when it cannot be told)."""
    now = time.time() if now is None else now
    if now - _fwlog["at"] < 20:
        return _fwlog["on"]
    _fwlog["at"] = now
    on = None
    if sys.platform == "win32":
        try:
            out = subprocess.run(["netsh", "advfirewall", "show", "allprofiles", "logging"], capture_output=True,
                                 text=True, timeout=6, creationflags=subprocess.CREATE_NO_WINDOW).stdout
            rows = [ln.split() for ln in out.splitlines() if ln.strip().startswith("LogDroppedConnections")]
            if rows:
                on = all(r[-1].lower() == "enable" for r in rows)
        except (OSError, subprocess.SubprocessError):
            on = None
    _fwlog["on"] = on
    return on


def switches(cfg, harbor=None):
    """The two switches that need administrator rights, as they stand, and whether they can be asked for now."""
    from . import elevate
    harbor = harbor if harbor is not None else harbor_state()
    status = harbor.get("status") or {}
    try:
        can, why = elevate.get(cfg).ready()
    except Exception as e:          # the helper is not installed, or cannot be asked
        can, why = False, str(e)
    if can and not os.path.exists(SWITCH_SCRIPT):
        can, why = False, f"{SWITCH_SCRIPT} is missing"
    return {"portscan": {"on": firewall_log_on(), "reading": bool((status.get("port_scan_watch") or {}).get("reading"))},
            "blocking": {"on": bool(status.get("enforcing")) if harbor.get("linked") else None},
            "can": bool(can), "why": "" if can else str(why)}


def switch(cfg, name, on, actor):
    """File the admin request that turns a switch on or off. Nothing changes until the phone signs it."""
    from . import elevate
    from .workroom import Refused
    if name not in SWITCHES:
        return 400, {"error": "there is no such switch"}
    if not os.path.exists(SWITCH_SCRIPT):
        return 409, {"error": f"{SWITCH_SCRIPT} is missing"}
    flag, what = SWITCHES[name]
    word = "on" if on else "off"
    if name == "link":
        command, reason = f"& '{SWITCH_SCRIPT}' {flag}", what
    else:
        command, reason = f"& '{SWITCH_SCRIPT}' {flag} {word}", f"turn {word} {what}"
    try:
        r = elevate.get(cfg).request(command, "", f"{reason} (asked from the Security page)", None, actor, 300)
    except Refused as e:
        return e.status, {"error": str(e)}
    event("switch_asked", "notice", switch=name, on=bool(on), by=actor, request=r["id"])
    _fwlog["at"] = 0.0
    return {"ok": True, "request": r["id"], "expires": r["exp"]}


def routes(app):
    """Served at the PC and to a paired phone on Tailscale (remote.MACHINE_ROUTES), and to no other route."""
    def guarded(fn):
        def handler(app, p, ctx):
            if ctx["remote"] and ctx.get("route") not in remote.MACHINE_ROUTES:
                return 403, {"error": "Security is managed at the PC or over Tailscale, not over this route.",
                             "route": ctx.get("route")}
            return fn(p, ctx)
        return handler

    def hours(p, most=24 * 90):
        try:
            return max(0.1, min(float(p.get("hours") or 24), most))
        except (TypeError, ValueError):
            return 24.0

    def log(p, ctx):
        name = {"attacks": "attacks.jsonl", "access": "access.jsonl", "events": "events.jsonl"}.get(p.get("name"))
        if not name:
            return 400, {"error": "name is attacks, access or events"}
        try:
            limit = max(1, min(int(p.get("limit") or 200), 1000))
        except (TypeError, ValueError):
            limit = 200
        flush()
        ip, q = str(p.get("ip") or ""), str(p.get("q") or "").lower()
        rows = read(name, time.time() - hours(p) * HOUR)
        if ip:
            rows = [r for r in rows if ip in (r.get("ip"), r.get("address"), r.get("peer"))]
        if q:
            rows = [r for r in rows if q in json.dumps(r).lower()]
        return {"name": p.get("name"), "total": len(rows), "rows": rows[-limit:][::-1]}

    def block(p, ctx):
        address = str(p.get("address") or "").strip()
        b = ban(address, hours(p, 24 * 365) * HOUR, f"blocked by {ctx['actor']}", exact=True)
        if b is None:
            return 400, {"error": "That is not an address that can be blocked here: this PC, the home network and "
                                  "the tailnet are never blocked."}
        return {"ok": True, "address": ban_key(address), "until": b["until"]}

    def lift(p, ctx):
        return {"ok": unban(str(p.get("address") or ""))}

    def harbor(p, ctx):
        h = harbor_state()
        return {**h, "switches": switches(app.cfg, h)}

    def harbor_ask(p, ctx):
        try:
            cmd = harbor_do(p.get("do"), p.get("ip"), p.get("hours"), p.get("note"), ctx["actor"])
        except (TypeError, ValueError) as e:
            return 400, {"error": str(e)}
        return {"ok": True, "id": cmd["id"]}

    return {("GET", "/api/security"): guarded(lambda p, ctx: {**summary(hours(p), p.get("ip") or None),
                                                              "route": ctx.get("route") or "local"}),
            ("GET", "/api/security/log"): guarded(log),
            ("POST", "/api/security/ban"): guarded(block),
            ("POST", "/api/security/unban"): guarded(lift),
            ("GET", "/api/security/harbor"): guarded(harbor),
            ("POST", "/api/security/harbor"): guarded(harbor_ask),
            ("POST", "/api/security/switch"): guarded(lambda p, ctx: switch(app.cfg, str(p.get("switch") or ""),
                                                                            bool(p.get("on")), ctx["actor"]))}


# ---------------------------------------------------------------- command line
def _when(t):
    return time.strftime("%m-%d %H:%M:%S", time.localtime(t))


def cmd_security(a, cfg):
    if a.what == "unban":
        if not a.address:
            raise RuntimeError("which address? cbm.py security unban <address>")
        print(f"{a.address}: the ban was lifted" if unban(a.address) else f"{a.address} is not banned")
        return
    if a.what in ("attacks", "access", "events"):
        rows = read(a.what + ".jsonl", time.time() - a.hours * HOUR)
        for r in rows[-a.limit:]:
            if not a.address or a.address in json.dumps(r):
                print(_when(r.get("t", 0)), json.dumps({k: v for k, v in r.items() if k != "t"}))
        return
    s = summary(a.hours, a.address)
    if a.json:
        print(json.dumps(s, indent=1, default=list))
        return
    print(f"Security log, last {a.hours:g} h  ({s['files']})")
    print(f"\nRefused requests: {s['refused']}, from {len(s['callers'])} address(es)")
    for c in s["callers"][:a.limit]:
        kinds = ", ".join(f"{k} x{n}" for k, n in sorted(c["kinds"].items(), key=lambda kv: -kv[1]))
        print(f"  {c['address']:<39} {c['requests']:>5} request(s)  {_when(c['first'])} to {_when(c['last'])}"
              f"  via {'/'.join(c['routes'])}{'  BANNED' if c['banned'] else ''}")
        print(f"      {kinds}")
        for t in c["tried"][:6]:
            print(f"      tried: {t[:150]}")
        for u in c["agents"][:2]:
            print(f"      said it was: {u[:120]}")
    print(f"\nBans in force: {len(s['bans'])}")
    for b in s["bans"]:
        print(f"  {b['address']:<39} until {_when(b['until'])}  ({b.get('reason', '')})")
    print(f"\nPaired devices that were let in: {len(s['devices'])}")
    for d in s["devices"][:a.limit]:
        print(f"  {d['device']} via {d['route']} from {d['address']}: {d['requests']} request(s), "
              f"{d['out']} bytes sent, {_when(d['first'])} to {_when(d['last'])}")
        for c in d["changed"][-8:]:
            made = f" -> {c['made']}" if c.get("made") else ""
            print(f"      changed {_when(c['t'])}: POST {c['path']} ({c['status']}){made}  "
                  f"{json.dumps(c.get('body'))[:140] if c.get('body') else ''}")
        for r in d["read"][:8]:
            print(f"      read x{r['times']}: {r['what'][:140]}")
    print(f"\nNoticed: {len(s['events'])}")
    for e in s["events"][-a.limit:]:
        print(f"  {_when(e['t'])} [{e.get('level')}] {e.get('kind')}: "
              + ", ".join(f"{k}={v}" for k, v in e.items() if k not in ("t", "kind", "level")))


def add_cli(sub):
    p = sub.add_parser("security", help="what the phone listeners refused and let in, the bans, and alerts")
    p.add_argument("what", nargs="?", default="report", choices=("report", "attacks", "access", "events", "unban"))
    p.add_argument("address", nargs="?", help="only this address (for unban: the address to let back in)")
    p.add_argument("--hours", type=float, default=24.0)
    p.add_argument("--limit", type=int, default=30)
    p.add_argument("--json", action="store_true")
    return {"security": cmd_security}
