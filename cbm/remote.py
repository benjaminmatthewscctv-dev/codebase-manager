"""Paired devices: how a phone on the tailnet proves who it is.

The manager's main listener answers only on 127.0.0.1 and trusts whoever is at the keyboard. The
remote listener (off until config.json has {"remote": {"enabled": true}}) answers on the Tailscale
address and trusts nobody: every request must carry a device token. A token is created from the local
dashboard, shown once, and stored only as a SHA-256 hash.
"""
import base64
import hashlib
import ipaddress
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time

from . import config

DEVICES = config.DATA / "dispatch" / "devices.json"
_lock = threading.Lock()


def _load():
    try:
        with open(DEVICES, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _save(devices):
    DEVICES.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(DEVICES) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(devices, f, indent=1)
    os.replace(tmp, DEVICES)


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def pair(name):
    """Create a device and return its one-time-visible token."""
    token = secrets.token_urlsafe(32)
    device = {"id": secrets.token_hex(4), "name": (name or "phone").strip()[:40], "hash": _hash(token),
              "created": time.time(), "last_seen": None}
    with _lock:
        devices = _load()
        devices.append(device)
        _save(devices)
    return device, token


def devices():
    return [{k: d[k] for k in ("id", "name", "created", "last_seen")} for d in _load()]


def revoke(device_id):
    with _lock:
        kept = [d for d in _load() if d["id"] != device_id]
        _save(kept)
    return True


def check(token):
    """-> the device a token belongs to, or None."""
    if not token:
        return None
    h = _hash(token)
    with _lock:
        all_devices = _load()
        for d in all_devices:
            if secrets.compare_digest(d["hash"], h):
                if time.time() - (d["last_seen"] or 0) > 60:
                    d["last_seen"] = time.time()
                    _save(all_devices)
                return d
    return None


def tailscale_ip():
    """This machine's tailnet IPv4 address, or None when Tailscale is not up."""
    exe = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        out = subprocess.run([exe, "ip", "-4"], capture_output=True, text=True, timeout=8, creationflags=flags).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    ip = out.strip().splitlines()[0].strip() if out.strip() else ""
    return ip if ip.startswith("100.") else None


def settings(cfg):
    r = dict(cfg.get("remote") or {})
    return {"enabled": bool(r.get("enabled")), "host": r.get("host") or "tailscale", "port": int(r.get("port") or 8766),
            # The same listener again for phones on the home network, encrypted: Tailscale encrypts its own traffic,
            # a home network does not.
            "lan": bool(r.get("enabled") and r.get("lan")), "lan_port": int(r.get("lan_port") or 8768),
            # And once more for the internet: a listener on this PC only, which Tailscale Funnel publishes at a
            # public https address (encrypted up to this PC). web_url overrides the address found from Tailscale.
            "web": bool(r.get("enabled") and r.get("web")), "web_port": int(r.get("web_port") or 8769),
            # The port of a proxy on this PC that stands between Funnel and the web listener (the Web Guardian's
            # front door), or 0 when Funnel forwards to the listener itself. Funnel then publishes the proxy's port.
            "web_front_port": int(r.get("web_front_port") or 0),
            "web_url": str(r.get("web_url") or "").rstrip("/")}


ROUTES = ("local", "tailscale", "lan", "web")
# The routes a job that acts on the real PC ("machine" scope) may be sent and approved over: the PC's own page
# and the tailnet. Not the website address and not the home network.
MACHINE_ROUTES = ("local", "tailscale")


def port_routes(cfg):
    """Which listener answers on which port: {port: "local" | "tailscale" | "lan" | "web"}. The server tells the
    route of a request from the port its connection was accepted on, so this is the whole of that decision. Were
    two listeners ever given the same port, the less trusted route keeps it."""
    s = settings(cfg)
    out = {int(cfg.get("port") or 8765): "local"}
    if os.environ.get("PORT", "").isdigit():
        out[int(os.environ["PORT"])] = "local"
    if s["enabled"]:
        out[s["port"]] = "tailscale"
    if s["lan"]:
        out[s["lan_port"]] = "lan"
    if s["web"]:
        out[s["web_port"]] = "web"
    return out


# ---------------------------------------------------------------- the home network
TAILNET =ipaddress.ip_network("100.64.0.0/10")
HOME_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")]
NEAR_NETS = HOME_NETS + [TAILNET] + [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "169.254.0.0/16", "::1/128",
                                                                       "fe80::/10")]
_fails = {}                 # address -> [times of recent requests with a wrong or missing token]
_fails_lock = threading.Lock()


def near(ip):
    """True for an address on this PC, its home network or its tailnet: the only callers the LAN listener answers."""
    try:
        a = ipaddress.ip_address(str(ip).split("%")[0])
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return any(a.version == n.version and a in n for n in NEAR_NETS)


def throttled(ip, failed=None, limit=12, window=60):
    """Guessing at tokens is slowed to a crawl: after `limit` refused requests in a minute an address is turned away
    until the minute has passed. failed=True records one more; failed=None only asks."""
    now = time.time()
    with _fails_lock:
        times = [t for t in _fails.get(ip, []) if now - t < window]
        if failed:
            times.append(now)
        if times:
            _fails[ip] = times
        else:
            _fails.pop(ip, None)
        if len(_fails) > 5000:
            _fails.clear()
        return len(times) >= limit


def _openssl():
    for p in (shutil.which("openssl"), r"C:\Program Files\Git\mingw64\bin\openssl.exe",
              r"C:\Program Files\Git\usr\bin\openssl.exe"):
        if p and os.path.isfile(p):
            return p
    return None


def lan_cert():
    """This PC's own certificate for the home-network listener, made once. -> (cert file, key file, sha256 of the
    certificate). The app is told that sha256 over a connection it already trusts and accepts no other certificate,
    so nothing depends on a certificate authority or on the PC's name."""
    d = config.DATA / "remote"
    cert, key = d / "lan-cert.pem", d / "lan-key.pem"
    if not (cert.is_file() and key.is_file()):
        exe = _openssl()
        if not exe:
            raise RuntimeError("openssl was not found (it comes with Git for Windows), so no certificate could be made")
        d.mkdir(parents=True, exist_ok=True)
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        r = subprocess.run([exe, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                            "-keyout", str(key), "-out", str(cert), "-days", "3650", "-sha256", "-subj",
                            f"/CN=Codebase Manager {socket.gethostname()}"], capture_output=True, text=True,
                           timeout=60, creationflags=flags)
        if r.returncode != 0 or not cert.is_file():
            raise RuntimeError(f"openssl could not make the certificate: {(r.stderr or r.stdout).strip()[-200:]}")
    pem = cert.read_text(encoding="ascii")
    body = pem.split("-----BEGIN CERTIFICATE-----")[1].split("-----END CERTIFICATE-----")[0]
    return str(cert), str(key), hashlib.sha256(base64.b64decode("".join(body.split()))).hexdigest()


def lan_addresses():
    """This PC's addresses on local networks, the one the internet is reached through first."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:   # no packet is sent: this only picks a route
            s.connect(("192.0.2.1", 9))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    out = []
    for ip in found:
        a = ipaddress.ip_address(ip)
        if any(a in n for n in HOME_NETS if n.version == 4) and ip not in out:
            out.append(ip)
    return out[:4]


def lan_bind():
    """The one address the home-network listener binds to: the local address the internet is reached through.
    None while this PC has no such address."""
    found = lan_addresses()
    return found[0] if found else None


_lan_state = {"listening": False, "error": None}
_web_state = {"listening": False, "error": None}
_funnel = {}                # port -> (when asked, the public address Funnel gives it)
FUNNEL_PORT = 10000         # Funnel offers 443, 8443 and 10000; the first two are in use on this PC
WEB_SCRIPT = config.script_path("RUN-11-DISPATCH-WEB-FUNNEL.cmd")


def _tailscale(*args, timeout=8):
    exe = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    return subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout, creationflags=flags).stdout


def funnel_url(port, fresh=False):
    """The public https address Tailscale Funnel gives the listener on `port`, or None when Funnel is not publishing
    it. Read from Tailscale itself (at most once a minute), so it is right whatever was typed to switch it on."""
    at, val = _funnel.get(port, (0.0, None))
    if not fresh and time.time() - at < 60:
        return val
    val = None
    try:
        st = json.loads(_tailscale("funnel", "status", "--json") or "{}")
        allowed = st.get("AllowFunnel") or {}
        for hostport, web in (st.get("Web") or {}).items():
            target = ((web.get("Handlers") or {}).get("/") or {}).get("Proxy") or ""
            if allowed.get(hostport) and target.rstrip("/").endswith(f":{port}"):
                val = "https://" + (hostport[:-4] if hostport.endswith(":443") else hostport)
                break
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        val = None
    _funnel[port] = (time.time(), val)
    return val


def web_url(cfg, fresh=False):
    """The public address of the web listener, or None when nothing publishes it. Funnel forwards either to the
    listener itself or, when a proxy stands in front of it (web_front_port), to that proxy: both count."""
    s = settings(cfg)
    if not s["web"]:
        return None
    return (s["web_url"] or funnel_url(s["web_port"], fresh)
            or (funnel_url(s["web_front_port"], fresh) if s["web_front_port"] else None))


def web_info(cfg, fresh=False):
    s = settings(cfg)
    url = web_url(cfg, fresh)
    return {"enabled": s["web"], "port": s["web_port"], "listening": _web_state["listening"],
            "error": _web_state["error"], "url": url, "script": WEB_SCRIPT, "funnel_port": FUNNEL_PORT}


def routes(cfg):
    """Every way a paired phone can reach this PC, for the app to remember. Asked over a connection the phone
    already trusts; the certificate's sha256 it carries is what the phone then insists on at home."""
    s = settings(cfg)
    out = {"host": socket.gethostname(), "routes": []}
    ip = tailscale_ip() if s["host"] == "tailscale" else s["host"]
    if s["enabled"] and ip:
        out["routes"].append({"kind": "tailscale", "urls": [f"http://{ip}:{s['port']}"]})
    if s["lan"]:
        try:
            sha = lan_cert()[2]
            urls = [f"https://{a}:{s['lan_port']}" for a in [lan_bind()] if a]     # the address it is bound to
            urls.append(f"https://{socket.gethostname()}.local:{s['lan_port']}")
            out["routes"].append({"kind": "lan", "urls": urls, "cert_sha256": sha})
        except (RuntimeError, OSError, ValueError, IndexError):
            pass
    web = web_info(cfg)
    if web["enabled"] and web["listening"] and web["url"]:
        out["routes"].append({"kind": "web", "urls": [web["url"]]})
    return out


def lan_info(cfg):
    s = settings(cfg)
    info = {"enabled": s["lan"], "port": s["lan_port"], "listening": _lan_state["listening"],
            "error": _lan_state["error"], "addresses": [a for a in [lan_bind()] if a] if s["lan"] else [],
            "cert_sha256": None,
            "firewall": config.script_path("RUN-10-DISPATCH-LAN-FIREWALL.cmd")}
    if s["lan"]:
        try:
            info["cert_sha256"] = lan_cert()[2]
        except (RuntimeError, OSError, ValueError, IndexError) as e:
            info["error"] = info["error"] or str(e)
    return info
