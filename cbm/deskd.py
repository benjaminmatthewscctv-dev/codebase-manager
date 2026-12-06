#!/usr/bin/env python3
"""deskd: the hands inside the agents' machine (desk.py is the other end, on Windows).

This file is not part of the manager's own process. desk.py copies it into the agents' Linux machine and starts it
there as the agents' user, which is not root. It is spoken to over its standard input and output and listens on no
port: one line of JSON for each request, one line for each answer.

    {"id": 7, "op": "run", "command": "python3 --version"}   ->   {"id": 7, "ok": true, "exit": 0, "out": "..."}

It keeps the machine's screen (a virtual display with a window manager), runs commands, reads and writes files,
takes pictures of the screen, moves the mouse and types, and drives the machine's own Chromium over a private pipe.
Everything it can touch is inside the machine: what the machine may reach is decided outside this file, by rules
only root can change (desk.py, BOOT and NET).

Python 3 standard library only. It must stay runnable by the python3 of Debian stable.
"""
import base64
import fcntl
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

HOME = os.path.expanduser("~")
WORK = os.path.join(HOME, "work")
PROFILE = os.path.join(HOME, ".config", "desk-chromium")
DISPLAY, SCREEN = ":1", "1280x800x24"
OUT_HEAD, OUT_TAIL = 3000, 9000         # a command's output is cut to its start and its end
READ_CHARS, WRITE_MAX = 12000, 2_000_000
PAGE_CHARS, PAGE_ELS, PAGE_TEXT_MAX = 4500, 60, 200000
LOAD_S, SETTLE_S = 20, 0.9
DEVNULL = subprocess.DEVNULL

ENV = {k: v for k, v in os.environ.items()
       if not re.match(r"WSL|WAYLAND|PULSE|XDG_RUNTIME|DISPLAY|WT_", k)}
ENV.update(DISPLAY=DISPLAY, HOME=HOME, LANG="C.UTF-8", XDG_RUNTIME_DIR="/tmp/desk-run")


class Bad(Exception):
    """A request that cannot be carried out; its words go back as the answer."""


def _clip(text, head=OUT_HEAD, tail=OUT_TAIL):
    if len(text) <= head + tail:
        return text, False
    return text[:head] + f"\n... ({len(text) - head - tail} characters left out) ...\n" + text[-tail:], True


def _path(p, base=WORK):
    p = os.path.expanduser(str(p or "").strip() or ".")
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p))


def _num(v, low, high, default):
    return min(high, max(low, v)) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


# ---------------------------------------------------------------- the screen
def _answers(sock):
    """Whether a screen is really listening there: the file alone can be left over from before a restart."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(2)
        s.connect(sock)
        return True
    except OSError:
        return False
    finally:
        s.close()


def display():
    """The virtual screen and its window manager, started once. Nothing of it is shown on Windows."""
    sock = "/tmp/.X11-unix/X" + DISPLAY[1:]
    if _answers(sock):
        return
    for left in (sock, f"/tmp/.X{DISPLAY[1:]}-lock"):       # left by a screen that ended with the machine
        try:
            os.unlink(left)
        except OSError:
            pass
    os.makedirs(ENV["XDG_RUNTIME_DIR"], mode=0o700, exist_ok=True)
    subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", SCREEN, "-nolisten", "tcp"], env=ENV, stdin=DEVNULL,
                     stdout=DEVNULL, stderr=DEVNULL, start_new_session=True)
    end = time.time() + 8
    while not _answers(sock):
        if time.time() > end:
            raise Bad("the virtual screen did not start")
        time.sleep(0.1)
    subprocess.Popen(["openbox"], env=ENV, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL, start_new_session=True)
    time.sleep(0.4)


def _tool(argv, wait=15, data=False):
    display()
    try:
        p = subprocess.run(argv, env=ENV, stdin=DEVNULL, capture_output=True, timeout=wait)
    except FileNotFoundError:
        raise Bad(f"{argv[0]} is not installed in the desk")
    except subprocess.TimeoutExpired:
        raise Bad(f"{argv[0]} did not answer")
    if p.returncode != 0 and not data:
        raise Bad((p.stderr or p.stdout).decode("utf-8", "replace").strip()[:300] or f"{argv[0]} failed")
    return p.stdout if data else p.stdout.decode("utf-8", "replace")


def windows():
    out, active = [], ""
    try:
        active = _tool(["xdotool", "getactivewindow", "getwindowname"]).strip()
    except Bad:
        pass
    for line in _tool(["wmctrl", "-l", "-G"]).splitlines():
        parts = line.split(None, 7)
        if len(parts) >= 8:
            out.append({"x": int(parts[2]), "y": int(parts[3]), "w": int(parts[4]), "h": int(parts[5]),
                        "title": parts[7], "front": parts[7] == active})
    return out


def op_screen(a):
    """A picture of the screen, and the windows on it."""
    fmt = "png" if a.get("fmt") == "png" else "jpg"
    shot = _tool(["maim", "-f", fmt, "-m", "7" if fmt == "jpg" else "3"], data=True) if a.get("picture", True) else b""
    return {"fmt": fmt, "picture": base64.b64encode(shot).decode("ascii"), "windows": windows(),
            "size": [int(x) for x in SCREEN.split("x")[:2]]}


def op_input(a):
    """The mouse and the keyboard of the screen: {"click": [x, y], "button": 1, "double": false}, {"text": "..."},
    {"keys": "ctrl+l"}. One or more of them, done in that order."""
    did = []
    if a.get("click") is not None:
        try:
            x, y = (int(v) for v in a["click"])
        except (TypeError, ValueError):
            raise Bad("click is [x, y] in screen pixels")
        w, h = (int(v) for v in SCREEN.split("x")[:2])
        if not (0 <= x < w and 0 <= y < h):
            raise Bad(f"the screen is {w} by {h}")
        button = str(_num(a.get("button"), 1, 3, 1))
        _tool(["xdotool", "mousemove", str(x), str(y), "click"]
              + (["--repeat", "2", "--delay", "120"] if a.get("double") else []) + [button])
        did.append(f"clicked at {x},{y}")
    if a.get("text"):
        text = str(a["text"])[:4000]
        _tool(["xdotool", "type", "--clearmodifiers", "--delay", "12", "--", text], wait=60)
        did.append(f"typed {len(text)} characters")
    if a.get("keys"):
        keys = str(a["keys"]).split()
        if not keys or len(keys) > 20 or not all(re.fullmatch(r"[A-Za-z0-9_+]{1,40}", k) for k in keys):
            raise Bad('keys are names like "Return", "ctrl+l" or "alt+F4", with a space between two of them')
        _tool(["xdotool", "key", "--clearmodifiers", "--delay", "40"] + keys)
        did.append("pressed " + " ".join(keys))
    if not did:
        raise Bad("say what to do: click, text or keys")
    time.sleep(0.3)
    return {"did": did, "windows": windows()}


# ---------------------------------------------------------------- commands and files
_running, _run_lock = {}, threading.Lock()


def op_run(a, rid=None):
    command = str(a.get("command") or "").strip()
    if not command:
        raise Bad("there is no command to run")
    display()
    cwd = _path(a.get("cwd") or WORK)
    os.makedirs(WORK, exist_ok=True)
    if not os.path.isdir(cwd):
        raise Bad(f"there is no folder {cwd}")
    limit = _num(a.get("timeout_s"), 1, 3600, 120)
    # the output goes to a file, not a pipe: a program the command leaves running (a window, a server) does not
    # hold the answer up
    with tempfile.TemporaryFile(dir="/tmp") as f:
        p = subprocess.Popen(["bash", "-lc", command], cwd=cwd, env=ENV, stdin=DEVNULL, stdout=f,
                             stderr=subprocess.STDOUT, start_new_session=True)
        with _run_lock:
            _running[rid] = p
        timed = False
        try:
            p.wait(limit)
        except subprocess.TimeoutExpired:
            timed = True
            _kill(p)
        finally:
            with _run_lock:
                _running.pop(rid, None)
        size = os.fstat(f.fileno()).st_size
        f.seek(0)
        if size > 4 * (OUT_HEAD + OUT_TAIL):
            head = f.read(4 * OUT_HEAD)
            f.seek(size - 4 * OUT_TAIL)
            raw = head + b"\n" + f.read()
        else:
            raw = f.read()
    out, cut = _clip(raw.decode("utf-8", "replace"))
    return {"exit": p.returncode, "timed_out": timed, "out": out, "cut": cut or size > len(raw), "seconds": limit}


def _kill(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        pass


def op_cancel(a):
    with _run_lock:
        procs = list(_running.values())
    for p in procs:
        _kill(p)
    return {"ended": len(procs)}


def op_read(a):
    full = _path(a.get("path"))
    if os.path.isdir(full):
        names = sorted(os.listdir(full))
        rows = []
        for n in names[:300]:
            st = os.stat(os.path.join(full, n), follow_symlinks=False)
            rows.append(f"{n}/" if os.path.isdir(os.path.join(full, n)) else f"{n}  ({st.st_size} bytes)")
        return {"path": full, "folder": True, "text": "\n".join(rows) or "(empty)", "more": len(names) > 300}
    if not os.path.isfile(full):
        raise Bad(f"there is no file {full}")
    start = int(_num(a.get("start"), 0, 10 ** 12, 0))
    with open(full, "rb") as f:
        raw = f.read(20_000_000)
    if b"\0" in raw[:4000]:
        raise Bad(f"{full} is not a text file ({len(raw)} bytes)")
    text = raw.decode("utf-8", "replace")
    part = text[start:start + READ_CHARS]
    return {"path": full, "text": part, "start": start, "total": len(text),
            "next": start + len(part) if start + len(part) < len(text) else None}


def op_write(a):
    full, text = _path(a.get("path")), a.get("content")
    if not isinstance(text, str):
        raise Bad("content must be text")
    if len(text) > WRITE_MAX:
        raise Bad(f"that is too much for one write ({len(text)} characters; the limit is {WRITE_MAX})")
    if os.path.isdir(full):
        raise Bad(f"{full} is a folder")
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "a" if a.get("append") else "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return {"path": full, "bytes": os.path.getsize(full)}


def op_hello(a):
    st = os.statvfs(HOME)
    return {"user": os.environ.get("USER") or str(os.getuid()), "uid": os.getuid(), "home": HOME,
            "python": sys.version.split()[0], "disk_total": st.f_blocks * st.f_frsize,
            "disk_free": st.f_bavail * st.f_frsize, "browser": browser.alive()}


# ---------------------------------------------------------------- the browser
_READ_JS = r"""(() => {
  const vis = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none'; };
  document.querySelectorAll('[data-deskn]').forEach((e) => e.removeAttribute('data-deskn'));
  const out = []; let n = 0;
  const q = 'a[href], button, input:not([type=hidden]), textarea, select, [role=button], [role=link], [role=tab], '
    + '[role=menuitem], [role=checkbox], [contenteditable=true], summary';
  const say = (t) => (t || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  for (const e of document.querySelectorAll(q)) {
    if (!vis(e) || e.disabled) continue;
    const tag = e.tagName.toLowerCase(), type = (e.type || '').toLowerCase();
    let kind = 'button', label = say(e.innerText || e.value || e.getAttribute('aria-label') || e.title || e.alt);
    if (tag === 'a') kind = 'link';
    else if (tag === 'textarea' || e.isContentEditable) kind = 'field (long text)';
    else if (tag === 'select') {
      kind = 'choice';
      label = say(e.getAttribute('aria-label') || e.name) + ' = "' + say(e.selectedOptions[0] && e.selectedOptions[0].text)
        + '" of [' + [...e.options].slice(0, 12).map((o) => say(o.text)).join(' | ') + ']';
    } else if (tag === 'input' && (type === 'checkbox' || type === 'radio')) {
      kind = type + (e.checked ? ' (on)' : ' (off)');
      label = say(e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].innerText) || e.name || e.value);
    } else if (tag === 'input' && !['submit', 'button', 'reset', 'image'].includes(type)) {
      kind = 'field (' + (type || 'text') + ')';
      label = say(e.getAttribute('aria-label') || e.placeholder || (e.labels && e.labels[0] && e.labels[0].innerText) || e.name || e.id)
        + (e.value && type !== 'password' ? ' = "' + e.value.slice(0, 40) + '"' : '');
    }
    if (kind.startsWith('field') && tag !== 'input' && !label) label = say(e.getAttribute('aria-label') || e.placeholder || e.name || e.id);
    if (!label && kind === 'link') continue;
    n += 1; e.setAttribute('data-deskn', String(n));
    out.push({n, kind, label, href: tag === 'a' ? e.href : ''});
    if (n >= 200) break;
  }
  return JSON.stringify({url: location.href, title: document.title,
    text: (document.body ? document.body.innerText : '').slice(0, %d), els: out});
})()""" % PAGE_TEXT_MAX
_FIND_JS = r"""((n) => {
  const e = document.querySelector('[data-deskn="' + n + '"]');
  if (!e) return JSON.stringify({gone: true});
  e.scrollIntoView({block: 'center', inline: 'center'});
  const r = e.getBoundingClientRect();
  return JSON.stringify({x: r.x + r.width / 2, y: r.y + r.height / 2, tag: e.tagName.toLowerCase(),
    type: (e.type || '').toLowerCase(), edit: !!e.isContentEditable});
})(%d)"""
_FOCUS_JS = r"""((n, text) => {
  const e = document.querySelector('[data-deskn="' + n + '"]');
  if (!e) return 'gone';
  if (e.tagName === 'SELECT') {
    const want = text.trim().toLowerCase();
    const o = [...e.options].find((x) => x.text.trim().toLowerCase() === want)
      || [...e.options].find((x) => x.text.toLowerCase().includes(want));
    if (!o) return 'no such choice';
    e.value = o.value;
    e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true}));
    return 'chosen';
  }
  e.focus();
  if (e.select) e.select();
  else if (e.isContentEditable) { const s = getSelection(); s.selectAllChildren(e); }
  return 'ready';
})(%d, %s)"""


class Browser:
    """The machine's own Chromium, on the virtual screen, driven with the DevTools protocol over a pipe that only
    this process holds: JSON messages that end in a zero byte."""

    def __init__(self):
        self.proc, self.rd, self.wr = None, None, None
        self.lock, self.wlock, self.one = threading.Lock(), threading.Lock(), threading.RLock()
        self.n, self.waiting, self.events = 0, {}, []
        self.target, self.session, self.known, self.said = None, None, set(), []

    def alive(self):
        return self.proc is not None and self.proc.poll() is None and self.rd is not None

    def start(self):
        if self.alive():
            return
        self.stop()
        display()
        os.makedirs(PROFILE, exist_ok=True)
        os.makedirs(os.path.join(HOME, "Downloads"), exist_ok=True)
        for name in os.listdir(PROFILE):        # left by a Chromium that was ended with the machine
            if name.startswith("Singleton"):
                try:
                    os.unlink(os.path.join(PROFILE, name))
                except OSError:
                    pass
        subprocess.run(["pkill", "-f", "--", "--user-data-dir=" + PROFILE], stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL)
        to_r, to_w = os.pipe()
        from_r, from_w = os.pipe()
        hi_r, hi_w = fcntl.fcntl(to_r, fcntl.F_DUPFD, 20), fcntl.fcntl(from_w, fcntl.F_DUPFD, 20)

        def pre():      # Chromium reads its orders on 3 and answers on 4
            os.dup2(hi_r, 3)
            os.dup2(hi_w, 4)

        args = ["chromium", "--remote-debugging-pipe", "--user-data-dir=" + PROFILE, "--no-first-run",
                "--no-default-browser-check", "--password-store=basic", "--disable-gpu", "--start-maximized",
                "--window-position=0,0", "--window-size=1280,800", "--disable-features=Translate", "about:blank"]
        try:
            self.proc = subprocess.Popen(args, env=ENV, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL, preexec_fn=pre,
                                         pass_fds=(3, 4), start_new_session=True)
        except OSError as e:
            raise Bad(f"Chromium could not be started ({e})")
        finally:
            for fd in (to_r, from_w, hi_r, hi_w):
                os.close(fd)
        self.rd, self.wr = from_r, to_w
        self.waiting, self.events, self.known, self.target, self.session = {}, [], set(), None, None
        threading.Thread(target=self._reader, args=(from_r,), daemon=True).start()
        try:
            self.send("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": os.path.join(HOME, "Downloads")})
            self._tabs()
        except Bad:
            self.stop()
            raise Bad("Chromium started but did not answer")

    def stop(self):
        proc, self.proc = self.proc, None
        for fd in (self.rd, self.wr):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        self.rd = self.wr = None
        if proc and proc.poll() is None:
            _kill(proc)

    def _reader(self, rd):
        buf = b""
        while True:
            try:
                chunk = os.read(rd, 65536)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\0" in buf:
                raw, buf = buf.split(b"\0", 1)
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if "id" in msg:
                    with self.lock:
                        slot = self.waiting.get(msg["id"])
                    if slot:
                        slot[1] = msg
                        slot[0].set()
                elif msg.get("method") == "Page.javascriptDialogOpening":      # an alert must not hold a page up
                    self.said.append("The page showed a box saying: "
                                     + str((msg.get("params") or {}).get("message"))[:200] + " (it was closed)")
                    self._write({"id": self._next(), "method": "Page.handleJavaScriptDialog",
                                 "params": {"accept": True}, "sessionId": msg.get("sessionId")})
                else:
                    with self.lock:
                        self.events.append(msg)
                        del self.events[:-100]
        with self.lock:
            if self.rd == rd:
                self.rd = None
            for slot in self.waiting.values():
                slot[0].set()

    def _next(self):
        with self.lock:
            self.n += 1
            return self.n

    def _write(self, msg):
        try:
            with self.wlock:
                os.write(self.wr, json.dumps(msg).encode("utf-8") + b"\0")
        except (OSError, TypeError):
            raise Bad("the browser is not there any more")

    def send(self, method, params=None, session=None, wait=20):
        if not self.alive():
            raise Bad("the browser is not running")
        me, slot = self._next(), [threading.Event(), None]
        with self.lock:
            self.waiting[me] = slot
        try:
            self._write({"id": me, "method": method, "params": params or {}, **({"sessionId": session} if session else {})})
            slot[0].wait(wait)
        finally:
            with self.lock:
                self.waiting.pop(me, None)
        if slot[1] is None:
            raise Bad(f"the browser did not answer ({method})")
        if "error" in slot[1]:
            raise Bad(f"{method}: {slot[1]['error'].get('message', 'refused')}")
        return slot[1].get("result") or {}

    def _attach(self, target):
        self.session = self.send("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        self.target = target
        self.send("Page.enable", session=self.session)
        self.send("Target.activateTarget", {"targetId": target})

    def _tabs(self):
        """Keep hold of the tab that is in use; a tab the page opened becomes the one in use. -> whether it moved"""
        pages = [t["targetId"] for t in self.send("Target.getTargets").get("targetInfos", []) if t.get("type") == "page"]
        new = [t for t in pages if t not in self.known]
        first, self.known = not self.known, set(pages)
        if not pages:
            self._attach(self.send("Target.createTarget", {"url": "about:blank"})["targetId"])
            self.known.add(self.target)
            return True
        if new and (not first or self.target is None):
            self._attach(new[-1])
            return not first
        if self.target not in pages:
            self._attach(pages[-1])
            return True
        return False

    def _js(self, code, wait=15):
        r = self.send("Runtime.evaluate", {"expression": code, "returnByValue": True, "awaitPromise": False},
                      session=self.session, wait=wait)
        if r.get("exceptionDetails"):
            raise Bad("the page could not be read just now")
        return (r.get("result") or {}).get("value")

    def _settle(self, wait=LOAD_S):
        end = time.time() + wait
        time.sleep(SETTLE_S)
        while time.time() < end:
            try:
                if self._js("document.readyState", wait=5) == "complete":
                    break
            except Bad:
                pass
            time.sleep(0.4)
        time.sleep(0.3)

    # ---- what an agent can do
    def open(self, url):
        url = str(url or "").strip()
        if not re.match(r"(https?://|file:///|about:blank$)", url, re.I):
            if re.match(r"[\w.-]+\.[a-z]{2,}(/|$)", url, re.I):
                url = "https://" + url
            else:
                raise Bad("give the page's full address, starting with https://")
        with self.one:
            self.start()
            self._tabs()
            r = self.send("Page.navigate", {"url": url}, session=self.session, wait=LOAD_S + 10)
            if r.get("errorText") and r["errorText"] != "net::ERR_ABORTED":
                raise Bad(f"that page did not open ({r['errorText']})")
            self._settle()
            return self.read(0)

    def read(self, start=0):
        with self.one:
            self.start()
            moved = self._tabs()
            raw = self._js(_READ_JS)
            try:
                page = json.loads(raw)
            except (TypeError, ValueError):
                raise Bad("the page could not be read just now")
            start = int(_num(start, 0, PAGE_TEXT_MAX, 0))
            text = page["text"]
            part = text[start:start + PAGE_CHARS]
            said, self.said = self.said, []
            return {"url": page["url"], "title": page["title"], "text": part, "start": start, "total": len(text),
                    "next": start + len(part) if start + len(part) < len(text) else None,
                    "els": page["els"][:PAGE_ELS] if start == 0 else [], "els_total": len(page["els"]),
                    "new_tab": moved, "said": said}

    def _spot(self, n):
        try:
            n = int(n)
        except (TypeError, ValueError):
            raise Bad("n is the number in front of a thing on the page, as the last reading listed it")
        at = json.loads(self._js(_FIND_JS % n))
        if at.get("gone"):
            raise Bad(f"there is no [{n}] on the page as it is now: read the page again and use its numbers")
        time.sleep(0.25)
        at = json.loads(self._js(_FIND_JS % n))
        return n, at

    def click(self, n):
        with self.one:
            self.start()
            n, at = self._spot(n)
            for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
                self.send("Input.dispatchMouseEvent", {"type": kind, "x": at["x"], "y": at["y"], "button": "left",
                                                       "buttons": 1 if kind == "mousePressed" else 0,
                                                       "clickCount": 0 if kind == "mouseMoved" else 1}, session=self.session)
            time.sleep(0.6)
            self._tabs()
            self._settle(12)
            return self.read(0)

    def type(self, n, text, enter=False):
        text = str(text if text is not None else "")
        with self.one:
            self.start()
            n, at = self._spot(n)
            how = self._js(_FOCUS_JS % (n, json.dumps(text)))
            if how == "no such choice":
                raise Bad(f"[{n}] has no choice like {text!r}: its choices are in the reading of the page")
            if how == "gone":
                raise Bad(f"there is no [{n}] on the page as it is now: read the page again")
            if how == "ready":
                if at["tag"] not in ("input", "textarea") and not at["edit"]:
                    raise Bad(f"[{n}] is not something to type into")
                self.send("Input.insertText", {"text": text}, session=self.session)
            if enter:
                for kind in ("rawKeyDown", "char", "keyUp"):
                    self.send("Input.dispatchKeyEvent", {"type": kind, "key": "Enter", "code": "Enter", "text": "\r",
                                                         "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13},
                              session=self.session)
                time.sleep(0.6)
                self._tabs()
                self._settle(12)
            else:
                time.sleep(0.3)
            return self.read(0)

    def back(self):
        with self.one:
            self.start()
            self._js("history.back()")
            self._settle(12)
            return self.read(0)


browser = Browser()


def op_browser(a):
    act = str(a.get("action") or "").strip().lower()
    if act == "open":
        return browser.open(a.get("url"))
    if act == "read":
        return browser.read(a.get("start") or 0)
    if act == "click":
        return browser.click(a.get("n"))
    if act == "type":
        return browser.type(a.get("n"), a.get("text"), bool(a.get("enter")))
    if act == "back":
        return browser.back()
    if act == "close":
        browser.stop()
        return {"closed": True}
    raise Bad("action is one of: open, read, click, type, back")


OPS = {"hello": op_hello, "run": op_run, "cancel": op_cancel, "read": op_read, "write": op_write,
       "screen": op_screen, "input": op_input, "browser": op_browser}


def main():
    out = os.fdopen(os.dup(1), "wb", buffering=0)       # answers go here and nowhere else
    os.dup2(2, 1)                                        # anything a library prints goes to the log instead
    while True:                                          # 3 and 4 must exist here, so that a child can be given them
        fd = os.open(os.devnull, os.O_RDWR)
        if fd > 4:
            os.close(fd)
            break
    os.makedirs(WORK, exist_ok=True)
    wlock = threading.Lock()

    def answer(msg):
        with wlock:
            out.write(json.dumps(msg, ensure_ascii=True).encode("ascii") + b"\n")

    def handle(req):
        rid = req.get("id")
        try:
            fn = OPS.get(req.get("op"))
            if not fn:
                raise Bad("no such thing to do")
            got = fn(req, rid) if fn is op_run else fn(req)
            answer({"id": rid, "ok": True, **got})
        except Bad as e:
            answer({"id": rid, "ok": False, "error": str(e)})
        except Exception as e:      # one request that went wrong must not end the helper
            answer({"id": rid, "ok": False, "error": f"{e.__class__.__name__}: {e}"[:300]})

    answer({"id": 0, "ok": True, "ready": True})
    for line in sys.stdin.buffer:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        if isinstance(req, dict):
            threading.Thread(target=handle, args=(req,), daemon=True).start()
    browser.stop()


if __name__ == "__main__":
    main()
