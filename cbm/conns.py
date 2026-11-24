"""Which TCP connections the manager itself has, in and out, read from Windows' own table.

The security log (security.py) records every request a phone listener answers. This looks one layer lower: the
sockets the manager's process owns. It notices a listener that should not be there, a caller on a listener that
its address should not be able to reach, and the manager connecting out to the internet, which it has no reason
to do (its model, studio and voice services are on this PC or on the home network or tailnet).

It is a sample, taken every couple of seconds, not a packet capture: a connection that opens and closes between
two looks is not seen here. Requests are not missed that way; each one is written down as it is answered.
"""
import ctypes
import ipaddress
import os
import socket
import struct
import threading
import time

LISTEN, ESTABLISHED = 2, 5
EVERY_S = 2.0
AGAIN_S = 3600          # the same peer is written down again after this long
_V4 = struct.Struct("<I4sI4sII")            # MIB_TCPROW_OWNER_PID
_V6 = struct.Struct("<16sII16sIIII")        # MIB_TCP6ROW_OWNER_PID
LOOPBACK = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128")]
TAILNET = [ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48")]
NEAR = LOOPBACK + TAILNET + [ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "fc00::/7", "fe80::/10")]


def _port(dword):
    return socket.ntohs(dword & 0xFFFF)


def _rows4(raw):
    n = struct.unpack_from("<I", raw, 0)[0]
    out = []
    for i in range(min(n, (len(raw) - 4) // _V4.size)):
        state, la, lp, ra, rp, pid = _V4.unpack_from(raw, 4 + i * _V4.size)
        out.append((state, socket.inet_ntoa(la), _port(lp), socket.inet_ntoa(ra), _port(rp), pid))
    return out


def _rows6(raw):
    n = struct.unpack_from("<I", raw, 0)[0]
    out = []
    for i in range(min(n, (len(raw) - 4) // _V6.size)):
        la, _, lp, ra, _, rp, state, pid = _V6.unpack_from(raw, 4 + i * _V6.size)
        out.append((state, socket.inet_ntop(socket.AF_INET6, la), _port(lp), socket.inet_ntop(socket.AF_INET6, ra),
                    _port(rp), pid))
    return out


def table():
    """Every TCP socket on this PC and the process that owns it: [(state, local address, local port, remote
    address, remote port, pid)]. Empty where Windows' table cannot be read (or this is not Windows)."""
    out = []
    if os.name != "nt":
        return out
    try:
        call = ctypes.windll.iphlpapi.GetExtendedTcpTable
    except (AttributeError, OSError):
        return out
    for family, rows in ((socket.AF_INET, _rows4), (socket.AF_INET6, _rows6)):
        size = ctypes.c_ulong(0)
        call(None, ctypes.byref(size), False, family, 5, 0)        # 5: every socket, with its owner's pid
        for _ in range(4):
            buf = ctypes.create_string_buffer(size.value + 8192)   # room for sockets opened since the size was asked
            size = ctypes.c_ulong(len(buf))
            rc = call(buf, ctypes.byref(size), False, family, 5, 0)
            if rc == 0:
                try:
                    out += rows(buf.raw)
                except (struct.error, OSError, ValueError):
                    pass
                break
            if rc != 122:                                          # anything but "buffer too small"
                break
    return out


def _in(ip, nets):
    try:
        a = ipaddress.ip_address(str(ip).split("%")[0])
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return any(a.version == n.version and a in n for n in nets)


def allowed(kind, ip):
    """Whether a caller's address is one that listener may be reached from. The main listener and the one behind
    Tailscale Funnel answer on this PC only; the tailnet listener answers the tailnet; the home-network listener
    answers nearby addresses (Windows Firewall and the handler both hold it to that)."""
    if kind == "tailscale":
        return _in(ip, TAILNET + LOOPBACK)
    if kind == "lan":
        return _in(ip, NEAR)
    return _in(ip, LOOPBACK)


class Watch:
    """Looks at the manager's own sockets and reports what is new: note(kind, level, **facts).
    expect maps a listener's port to its kind: "local", "tailscale", "lan" or "web"."""

    def __init__(self, pid, expect, note):
        self.pid, self.expect, self.note = pid, dict(expect), note
        self.listeners = None
        self.seen = {}          # (direction, port, peer) -> when it was last written down

    def _once(self, key, now):
        last = self.seen.get(key)
        if last is not None and now - last < AGAIN_S:
            return False
        self.seen[key] = now
        if len(self.seen) > 4000:
            for k in [k for k, t in self.seen.items() if now - t >= AGAIN_S]:
                self.seen.pop(k, None)
        return True

    def scan(self, rows=None, now=None):
        now = time.time() if now is None else now
        mine = [r for r in (table() if rows is None else rows) if r[5] == self.pid]
        listening = {(r[1], r[2]) for r in mine if r[0] == LISTEN}
        if self.listeners is None:
            self.note("listeners", "info", listening=sorted(f"{a}:{p}" for a, p in listening))
        else:
            for addr, port in sorted(listening - self.listeners):
                # A listener nobody configured that answers beyond this PC is the one thing that must not appear.
                odd = port not in self.expect and not _in(addr, LOOPBACK)
                self.note("listener_opened", "alert" if odd else "notice", address=f"{addr}:{port}",
                          listener=self.expect.get(port, "not one of the manager's own"))
            for addr, port in sorted(self.listeners - listening):
                self.note("listener_closed", "notice", address=f"{addr}:{port}", listener=self.expect.get(port, ""))
        self.listeners = listening
        ports = {p for _, p in listening}
        for state, laddr, lport, raddr, rport, _ in mine:
            if state != ESTABLISHED:
                continue
            if lport in ports:
                kind = self.expect.get(lport, "local")
                if not allowed(kind, raddr):
                    if self._once(("in!", lport, raddr), now):
                        self.note("inbound_unexpected", "alert", listener=kind, port=lport, peer=raddr)
                elif not _in(raddr, LOOPBACK) and self._once(("in", lport, raddr), now):
                    self.note("inbound", "info", listener=kind, port=lport, peer=raddr)
            elif _in(raddr, LOOPBACK):
                continue                                           # the manager asking a service on this PC
            elif _in(raddr, NEAR):
                if self._once(("out", rport, raddr), now):
                    self.note("outbound", "info", peer=f"{raddr}:{rport}")
            elif self._once(("out!", rport, raddr), now):
                self.note("outbound_internet", "alert", peer=f"{raddr}:{rport}")


def start(expect, note, pid=None):
    """Watch this process's sockets from now on, in a thread of its own. -> the Watch, or None where the table
    cannot be read."""
    if not table():
        return None
    watch = Watch(pid or os.getpid(), expect, note)

    def loop():
        time.sleep(5)               # the phone listeners open a moment after the manager starts
        while True:
            try:
                watch.scan()
            except Exception:       # a bad look must not end the watching
                pass
            time.sleep(EVERY_S)

    threading.Thread(target=loop, daemon=True, name="connection-watch").start()
    return watch
