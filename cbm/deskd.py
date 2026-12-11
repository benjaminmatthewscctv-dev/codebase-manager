#!/usr/bin/env python3
"""deskd: the hands inside the agents' machine (desk.py is the other end, on Windows).

This file is not part of the manager's own process. desk.py copies it into the agents' Linux machine and starts it
there as the agents' user, which is not root. It is spoken to over its standard input and output and listens on no
port: one line of JSON for each request, one line for each answer.

    {"id": 7, "op": "run", "slot": 1, "command": "python3 --version"}   ->   {"id": 7, "ok": true, "exit": 0, ...}

Each slot (1 to MAX_SLOTS) is an isolated virtual desktop space of its own: its own Xvfb display (:1, :2, ...), its
own openbox window manager, its own working directory (~/work for slot 1, ~/spaces/... for isolated slots or named
workspaces), and its own Chromium browser driven over a private pipe. Concurrent agents can therefore operate full
desktops and browsers side by side without colliding on windows, mouse focus or tabs.

Everything it can touch is inside the machine: what the machine may reach is decided outside this file, by rules
only root can change (desk.py, BOOT and NET).

Python 3 standard library only. It must stay runnable by the python3 of Debian stable.
"""
import base64
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

HOME = os.path.expanduser("~")
WORK = os.path.join(HOME, "work")
SPACES_DIR = os.path.join(HOME, "spaces")
PROFILE = os.path.join(HOME, ".config", "desk-chromium")
SCREEN = "1280x800x24"
MAX_SLOTS = 8
OUT_HEAD, OUT_TAIL = 3000, 9000         # a command's output is cut to its start and its end
READ_CHARS, WRITE_MAX = 12000, 2_000_000
PAGE_CHARS, PAGE_ELS, PAGE_TEXT_MAX = 4500, 60, 200000
SCREEN_ELS_MAX = 80
LOAD_S, SETTLE_S = 20, 0.9
DEVNULL = subprocess.DEVNULL
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

BASE_ENV = {k: v for k, v in os.environ.items()
            if not re.match(r"WSL|WAYLAND|PULSE|XDG_RUNTIME|DISPLAY|WT_", k)}
BASE_ENV.update(HOME=HOME, LANG="C.UTF-8")

# Self-contained AT-SPI2 inspector run in a short-lived subprocess when gir1.2-atspi-2.0 is installed.
_ATSPI_SCRIPT = r"""
import json, sys
try:
    import gi
    gi.require_version('Atspi', '2.0')
    from gi.repository import Atspi
except Exception:
    print('[]'); raise SystemExit(0)
ROLES = {'push button': 'button', 'toggle button': 'toggle', 'check box': 'checkbox', 'radio button': 'radio',
         'text': 'field', 'entry': 'field', 'password text': 'password', 'combo box': 'choice',
         'menu item': 'menuitem', 'page tab': 'tab', 'link': 'link', 'list item': 'item', 'spin button': 'field',
         'slider': 'slider', 'terminal': 'terminal'}
want = (sys.argv[1] if len(sys.argv) > 1 else '').strip().lower()
out = []
def walk(node, depth):
    if len(out) >= 80 or depth > 18 or node is None:
        return
    try:
        role = (node.get_role_name() or '').lower()
        name = ' '.join((node.get_name() or '').split())[:90]
        st = node.get_state_set()
        vis = st.contains(Atspi.StateType.VISIBLE) and st.contains(Atspi.StateType.SHOWING)
        if vis and role in ROLES:
            comp = node.get_component_iface()
            if comp:
                ext = comp.get_extents(Atspi.CoordType.SCREEN)
                if ext.width >= 4 and ext.height >= 4 and 0 <= ext.x < 4000 and 0 <= ext.y < 4000:
                    val = ''
                    if ROLES[role] == 'field':
                        ti = node.get_text_iface()
                        if ti:
                            val = ' '.join((ti.get_text(0, min(120, ti.get_character_count())) or '').split())[:60]
                    lbl = name + (f' = "{val}"' if val and val != name else '')
                    if lbl or ROLES[role] in ('field', 'checkbox', 'radio', 'terminal'):
                        out.append({'kind': ROLES[role], 'label': lbl or role,
                                    'x': int(ext.x + ext.width // 2), 'y': int(ext.y + ext.height // 2),
                                    'w': int(ext.width), 'h': int(ext.height)})
        cnt = node.get_child_count()
        for i in range(min(cnt, 120)):
            walk(node.get_child_at_index(i), depth + 1)
    except Exception:
        return
try:
    desk = Atspi.get_desktop(0)
    for i in range(desk.get_child_count()):
        app = desk.get_child_at_index(i)
        if not app:
            continue
        for j in range(app.get_child_count()):
            win = app.get_child_at_index(j)
            if not win:
                continue
            wtitle = (win.get_name() or '').strip().lower()
            if want and want not in wtitle and wtitle not in want:
                continue
            walk(win, 0)
except Exception:
    pass
print(json.dumps(out))
"""


class Bad(Exception):
    """A request that cannot be carried out; its words go back as the answer."""


def _clip(text, head=OUT_HEAD, tail=OUT_TAIL):
    if len(text) <= head + tail:
        return text, False
    return text[:head] + f"\n... ({len(text) - head - tail} characters left out) ...\n" + text[-tail:], True


def _num(v, low, high, default):
    if isinstance(v, str) and re.fullmatch(r"-?\d+", v.strip()):
        v = int(v.strip())
    return min(high, max(low, v)) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def _flag(v):
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes")
    return bool(v)


def _kill(p):
    if not p:
        return
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        try:
            p.kill()
        except OSError:
            pass
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        pass


def _answers(sock):
    """Whether an X11 screen is really listening there: the file alone can be left over from before a restart."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(2)
        s.connect(sock)
        return True
    except OSError:
        return False
    finally:
        s.close()


# ---------------------------------------------------------------- the browser (one per virtual space)
_READ_JS = r"""(() => {
  const vw = window.innerWidth || 1280, vh = window.innerHeight || 800;
  const vis = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none'; };
  document.querySelectorAll('[data-deskn]').forEach((e) => e.removeAttribute('data-deskn'));
  const q = 'a[href], button, input:not([type=hidden]), textarea, select, [role=button], [role=link], [role=tab], '
    + '[role=menuitem], [role=checkbox], [contenteditable=true], summary';
  const say = (t) => (t || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const raw = [];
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
    const r = e.getBoundingClientRect();
    const inView = r.bottom > 0 && r.top < vh && r.right > 0 && r.left < vw;
    const prio = (e.closest('dialog, [role=dialog], form') ? 0 : e.closest('main, [role=main], article') ? 1 : 2)
      + (kind.startsWith('field') || kind.startsWith('choice') || kind === 'button' ? 0 : 1) + (inView ? 0 : 2);
    raw.push({e, kind, label, href: tag === 'a' ? e.href : '', prio, idx: raw.length});
    if (raw.length >= 400) break;
  }
  if (raw.length > %d) {
    raw.sort((a, b) => (a.prio - b.prio) || (a.idx - b.idx));
    raw.length = 240;
    raw.sort((a, b) => a.idx - b.idx);
  }
  const out = raw.slice(0, 240).map((it, i) => {
    const n = i + 1;
    it.e.setAttribute('data-deskn', String(n));
    return {n, kind: it.kind, label: it.label, href: it.href};
  });
  return JSON.stringify({url: location.href, title: document.title,
    text: (document.body ? document.body.innerText : '').slice(0, %d), els: out,
    scroll_y: Math.round(window.scrollY || 0), scroll_h: Math.round(document.documentElement.scrollHeight || vh)});
})()""" % (PAGE_ELS, PAGE_TEXT_MAX)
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

_CDP_KEYS = {
    "enter": ("Enter", "Enter", 13, "\r"), "return": ("Enter", "Enter", 13, "\r"),
    "escape": ("Escape", "Escape", 27, ""), "esc": ("Escape", "Escape", 27, ""),
    "tab": ("Tab", "Tab", 9, ""), "backspace": ("Backspace", "Backspace", 8, ""),
    "delete": ("Delete", "Delete", 46, ""), "space": (" ", "Space", 32, " "),
    "arrowdown": ("ArrowDown", "ArrowDown", 40, ""), "down": ("ArrowDown", "ArrowDown", 40, ""),
    "arrowup": ("ArrowUp", "ArrowUp", 38, ""), "up": ("ArrowUp", "ArrowUp", 38, ""),
    "arrowleft": ("ArrowLeft", "ArrowLeft", 37, ""), "left": ("ArrowLeft", "ArrowLeft", 37, ""),
    "arrowright": ("ArrowRight", "ArrowRight", 39, ""), "right": ("ArrowRight", "ArrowRight", 39, ""),
    "pagedown": ("PageDown", "PageDown", 34, ""), "pageup": ("PageUp", "PageUp", 33, ""),
    "home": ("Home", "Home", 36, ""), "end": ("End", "End", 35, ""),
}
_PIPE_LOCK = threading.Lock()       # serializes fd 3/4 duplication when starting Chromium across slots


class Browser:
    """One virtual space's Chromium, on that space's virtual screen, driven with the DevTools protocol over a pipe
    that only this process holds: JSON messages that end in a zero byte."""

    def __init__(self, space):
        self.space = space
        self.proc, self.rd, self.wr = None, None, None
        self.lock, self.wlock, self.one = threading.Lock(), threading.Lock(), threading.RLock()
        self.n, self.waiting, self.events = 0, {}, []
        self.target, self.session, self.known, self.said, self.errors = None, None, set(), [], []

    def alive(self):
        return self.proc is not None and self.proc.poll() is None and self.rd is not None

    def start(self):
        if self.alive():
            return
        self.stop()
        self.space.ensure_display()
        prof = self.space.profile
        os.makedirs(prof, exist_ok=True)
        dl = os.path.join(HOME, "Downloads")
        os.makedirs(dl, exist_ok=True)
        for name in os.listdir(prof):           # left by a Chromium that was ended with the machine
            if name.startswith("Singleton"):
                try:
                    os.unlink(os.path.join(prof, name))
                except OSError:
                    pass
        subprocess.run(["pkill", "-f", "--", "--user-data-dir=" + prof], stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL)
        args = ["chromium", "--remote-debugging-pipe", "--user-data-dir=" + prof, "--no-first-run",
                "--no-default-browser-check", "--password-store=basic", "--disable-gpu", "--start-maximized",
                "--window-position=0,0", "--window-size=1280,800", "--disable-features=Translate", "about:blank"]
        with _PIPE_LOCK:
            to_r, to_w = os.pipe()
            from_r, from_w = os.pipe()
            hi_r, hi_w = fcntl.fcntl(to_r, fcntl.F_DUPFD, 20), fcntl.fcntl(from_w, fcntl.F_DUPFD, 20)

            def pre():      # Chromium reads its orders on 3 and answers on 4
                os.dup2(hi_r, 3)
                os.dup2(hi_w, 4)

            try:
                self.proc = subprocess.Popen(args, env=self.space.env, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL,
                                             preexec_fn=pre, pass_fds=(3, 4), start_new_session=True)
            except OSError as e:
                for fd in (to_w, from_r):
                    os.close(fd)
                raise Bad(f"Chromium could not be started ({e})")
            finally:
                for fd in (to_r, from_w, hi_r, hi_w):
                    os.close(fd)
        self.rd, self.wr = from_r, to_w
        self.waiting, self.events, self.known, self.target, self.session = {}, [], set(), None, None
        self.said, self.errors = [], []
        threading.Thread(target=self._reader, args=(from_r,), daemon=True).start()
        try:
            self.send("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": dl})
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
                method = msg.get("method")
                if "id" in msg:
                    with self.lock:
                        slot = self.waiting.get(msg["id"])
                    if slot:
                        slot[1] = msg
                        slot[0].set()
                elif method == "Page.javascriptDialogOpening":          # an alert must not hold a page up
                    self.said.append("The page showed a box saying: "
                                     + str((msg.get("params") or {}).get("message"))[:200] + " (it was closed)")
                    try:
                        self._write({"id": self._next(), "method": "Page.handleJavaScriptDialog",
                                     "params": {"accept": True}, "sessionId": msg.get("sessionId")})
                    except Bad:
                        pass
                elif method == "Runtime.exceptionThrown":
                    det = (msg.get("params") or {}).get("exceptionDetails") or {}
                    exc = (det.get("exception") or {}).get("description") or det.get("text") or ""
                    if exc:
                        with self.lock:
                            self.errors.append(" ".join(str(exc).split())[:220])
                            del self.errors[:-8]
                elif method == "Runtime.consoleAPICalled" and (msg.get("params") or {}).get("type") == "error":
                    vals = [str(a.get("value") or a.get("description") or "") for a in (msg.get("params") or {}).get("args") or []]
                    line = " ".join(" ".join(vals).split())[:220]
                    if line:
                        with self.lock:
                            self.errors.append(line)
                            del self.errors[:-8]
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
        try:
            self.send("Runtime.enable", session=self.session, wait=5)
        except Bad:
            pass
        self.send("Target.activateTarget", {"targetId": target})

    def _page_targets(self):
        return [t for t in self.send("Target.getTargets").get("targetInfos", []) if t.get("type") == "page"]

    def _tabs(self):
        """Keep hold of the tab that is in use; a tab the page opened becomes the one in use. -> whether it moved"""
        infos = self._page_targets()
        pages = [t["targetId"] for t in infos]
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
            if re.match(r"([\w.-]+\.[a-z]{2,}|localhost|127\.\d+\.\d+\.\d+)(:\d+)?(/|$)", url, re.I):
                url = ("http://" if re.match(r"(localhost|127\.)", url, re.I) else "https://") + url
            else:
                raise Bad("give the page's full address, starting with https://")
        with self.one:
            self.start()
            self._tabs()
            with self.lock:
                self.errors = []
            r = self.send("Page.navigate", {"url": url}, session=self.session, wait=LOAD_S + 10)
            if r.get("errorText") and r["errorText"] != "net::ERR_ABORTED":
                raise Bad(f"that page did not open ({r['errorText']})")
            self._settle()
            return self.read(0, 0)

    def read(self, start=0, els_start=0):
        with self.one:
            self.start()
            moved = self._tabs()
            raw = self._js(_READ_JS)
            try:
                page = json.loads(raw)
            except (TypeError, ValueError):
                raise Bad("the page could not be read just now")
            start = int(_num(start, 0, PAGE_TEXT_MAX, 0))
            els_start = int(_num(els_start, 0, 240, 0))
            text = page["text"]
            part = text[start:start + PAGE_CHARS]
            all_els = page["els"]
            shown_els = all_els[els_start:els_start + PAGE_ELS] if (start == 0 or els_start > 0) else []
            els_next = els_start + len(shown_els) if shown_els and els_start + len(shown_els) < len(all_els) else None
            with self.lock:
                errs, self.errors = list(self.errors), []
            said, self.said = self.said, []
            return {"url": page["url"], "title": page["title"], "text": part, "start": start, "total": len(text),
                    "next": start + len(part) if start + len(part) < len(text) else None,
                    "els": shown_els, "els_total": len(all_els), "els_next": els_next,
                    "scroll_y": page.get("scroll_y", 0), "scroll_h": page.get("scroll_h", 0),
                    "new_tab": moved, "said": said, "errors": errs}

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
            return self.read(0, 0)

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
                self._press_one("enter")
                time.sleep(0.6)
                self._tabs()
                self._settle(12)
            else:
                time.sleep(0.3)
            return self.read(0, 0)

    def _press_one(self, name):
        low = str(name or "").strip().lower()
        if low in _CDP_KEYS:
            key, code, vk, txt = _CDP_KEYS[low]
        elif len(low) == 1 and low.isprintable():
            key, code, vk, txt = name, f"Key{name.upper()}", ord(name.upper()), name
        else:
            raise Bad(f"key {name!r} is not supported (use Escape, Enter, Tab, ArrowDown, ArrowUp, PageDown, PageUp)")
        for kind in ("rawKeyDown", *(["char"] if txt else []), "keyUp"):
            self.send("Input.dispatchKeyEvent", {"type": kind, "key": key, "code": code,
                                                 **({"text": txt} if txt and kind != "keyUp" else {}),
                                                 "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk},
                      session=self.session)

    def press(self, keys):
        parts = str(keys or "").split()
        if not parts or len(parts) > 12:
            raise Bad("give 1 to 12 key names separated by spaces, e.g. 'Escape' or 'Tab Enter'")
        with self.one:
            self.start()
            self._tabs()
            for k in parts:
                self._press_one(k)
                time.sleep(0.08)
            time.sleep(0.4)
            self._tabs()
            return self.read(0, 0)

    def scroll(self, amount=None, n=None):
        with self.one:
            self.start()
            self._tabs()
            if n is not None:
                self._spot(n)
            else:
                dy = int(_num(amount, -4000, 4000, 520))
                self._js(f"window.scrollBy(0, {dy})")
            time.sleep(0.35)
            return self.read(0, 0)

    def tabs(self, n=None):
        with self.one:
            self.start()
            infos = self._page_targets()
            if n is not None:
                idx = int(_num(n, 1, max(1, len(infos)), 0))
                if not (1 <= idx <= len(infos)):
                    raise Bad(f"there are {len(infos)} open tab(s)")
                self._attach(infos[idx - 1]["targetId"])
                self._settle(6)
                out = self.read(0, 0)
                out["tabs"] = [{"tab": i + 1, "title": t.get("title") or "", "url": t.get("url") or "",
                                "active": t["targetId"] == self.target} for i, t in enumerate(self._page_targets())]
                return out
            self._tabs()
            out = self.read(0, 0)
            out["tabs"] = [{"tab": i + 1, "title": t.get("title") or "", "url": t.get("url") or "",
                            "active": t["targetId"] == self.target} for i, t in enumerate(infos)]
            return out

    def back(self):
        with self.one:
            self.start()
            self._js("history.back()")
            self._settle(12)
            return self.read(0, 0)


# ---------------------------------------------------------------- virtual desktop spaces (slots 1..MAX_SLOTS)
class Space:
    """One isolated virtual desktop inside the Linux machine: Xvfb + openbox + working folder + Chromium."""

    def __init__(self, slot, workspace=None):
        self.slot = int(slot)
        self.workspace = workspace if workspace and SLUG_RE.match(workspace) else None
        self.display = f":{self.slot}"
        if self.slot == 1 and not self.workspace:
            self.work = WORK
            self.profile = PROFILE
            self.runtime = "/tmp/desk-run"
        else:
            folder = self.workspace or f"desk-{self.slot}"
            self.work = os.path.join(SPACES_DIR, folder)
            self.profile = os.path.join(HOME, ".config", f"desk-chromium-{self.slot}")
            self.runtime = f"/tmp/desk-run-{self.slot}"
        self.env = dict(BASE_ENV, DISPLAY=self.display, XDG_RUNTIME_DIR=self.runtime)
        self.xvfb, self.wm = None, None
        self.dlock = threading.Lock()
        self.browser = Browser(self)
        self.running, self.rlock = {}, threading.Lock()
        self.last_els = []

    def path(self, p, base=None):
        base = base or self.work
        s = str(p or "").strip() or "."
        if s == "~/work" and self.work != WORK:
            return self.work
        if s.startswith("~/work/") and self.work != WORK:
            return os.path.normpath(os.path.join(self.work, s[len("~/work/"):]))
        s = os.path.expanduser(s)
        return os.path.normpath(s if os.path.isabs(s) else os.path.join(base, s))

    def ensure_display(self):
        """Start this space's Xvfb and openbox if they are not already answering."""
        sock = f"/tmp/.X11-unix/X{self.slot}"
        if _answers(sock):
            return
        with self.dlock:
            if _answers(sock):
                return
            for left in (sock, f"/tmp/.X{self.slot}-lock"):
                try:
                    os.unlink(left)
                except OSError:
                    pass
            os.makedirs(self.runtime, mode=0o700, exist_ok=True)
            os.makedirs(self.work, exist_ok=True)
            self.xvfb = subprocess.Popen(["Xvfb", self.display, "-screen", "0", SCREEN, "-nolisten", "tcp"],
                                         env=self.env, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL,
                                         start_new_session=True)
            end = time.time() + 8
            while not _answers(sock):
                if time.time() > end:
                    _kill(self.xvfb)
                    raise Bad(f"the virtual screen ({self.display}) did not start")
                time.sleep(0.1)
            self.wm = subprocess.Popen(["openbox"], env=self.env, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL,
                                       start_new_session=True)
            time.sleep(0.35)

    def tool(self, argv, wait=15, data=False, input_bytes=None):
        self.ensure_display()
        try:
            p = subprocess.run(argv, env=self.env, input=input_bytes,
                               stdin=DEVNULL if input_bytes is None else None,
                               capture_output=True, timeout=wait)
        except FileNotFoundError:
            raise Bad(f"{argv[0]} is not installed in the desk")
        except subprocess.TimeoutExpired:
            raise Bad(f"{argv[0]} did not answer")
        if p.returncode != 0 and not data:
            raise Bad((p.stderr or p.stdout).decode("utf-8", "replace").strip()[:300] or f"{argv[0]} failed")
        return p.stdout if data else p.stdout.decode("utf-8", "replace")

    def windows(self):
        out, active_id, active_title = [], None, ""
        try:
            active_id = int(self.tool(["xdotool", "getactivewindow"]).strip(), 0)
        except (Bad, ValueError):
            try:
                active_title = self.tool(["xdotool", "getactivewindow", "getwindowname"]).strip()
            except Bad:
                pass
        for line in self.tool(["wmctrl", "-l", "-G"]).splitlines():
            parts = line.split(None, 7)
            if len(parts) >= 8:
                try:
                    wid = int(parts[0], 16)
                except ValueError:
                    wid = 0
                front = (wid == active_id) if active_id else (parts[7] == active_title)
                out.append({"id": parts[0], "x": int(parts[2]), "y": int(parts[3]), "w": int(parts[4]),
                            "h": int(parts[5]), "title": parts[7], "front": front})
        return out

    def _atspi_elements(self, front_title=""):
        try:
            p = subprocess.run([sys.executable, "-c", _ATSPI_SCRIPT, front_title], env=self.env, stdin=DEVNULL,
                               capture_output=True, timeout=3.5)
            if p.returncode == 0 and p.stdout:
                got = json.loads(p.stdout.decode("utf-8", "replace"))
                if isinstance(got, list):
                    return [e for e in got if isinstance(e, dict)]
        except Exception:
            pass
        return []

    def _ocr_elements(self, shot_png, front_win=None):
        if not shot_png or not shutil.which("tesseract"):
            return []
        try:
            p = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "11", "tsv"], env=self.env,
                               input=shot_png, capture_output=True, timeout=4.0)
            if p.returncode != 0:
                return []
        except Exception:
            return []
        lines = {}
        for row in p.stdout.decode("utf-8", "replace").splitlines()[1:]:
            cols = row.split("\t")
            if len(cols) < 12:
                continue
            try:
                conf = float(cols[10])
                x, y, w, h = int(cols[6]), int(cols[7]), int(cols[8]), int(cols[9])
                word = cols[11].strip()
            except ValueError:
                continue
            if conf < 35 or not word or w < 3 or h < 3:
                continue
            if front_win:
                fx, fy, fw, fh = front_win["x"], front_win["y"], front_win["w"], front_win["h"]
                if not (fx - 8 <= x + w // 2 <= fx + fw + 8 and fy - 32 <= y + h // 2 <= fy + fh + 8):
                    continue
            key = (cols[2], cols[3], cols[4])       # block, paragraph, line
            cur = lines.get(key)
            if cur and x - (cur["x2"]) <= max(28, h * 2):
                cur["words"].append(word)
                cur["x1"], cur["y1"] = min(cur["x1"], x), min(cur["y1"], y)
                cur["x2"], cur["y2"] = max(cur["x2"], x + w), max(cur["y2"], y + h)
            else:
                lines[key + (len(lines),)] = {"words": [word], "x1": x, "y1": y, "x2": x + w, "y2": y + h}
        out = []
        for g in lines.values():
            label = " ".join(g["words"]).strip()[:90]
            if not label:
                continue
            w, h = g["x2"] - g["x1"], g["y2"] - g["y1"]
            out.append({"kind": "text", "label": label, "x": g["x1"] + w // 2, "y": g["y1"] + h // 2, "w": w, "h": h})
            if len(out) >= SCREEN_ELS_MAX:
                break
        return out

    def inspect(self, wins, shot_png=None):
        front = next((w for w in wins if w.get("front")), wins[0] if wins else None)
        if not front:
            self.last_els = []
            return []
        els = self._atspi_elements(front.get("title") or "")
        if not els:
            if shot_png is None and shutil.which("tesseract"):
                try:
                    shot_png = self.tool(["maim", "-f", "png", "-m", "3"], data=True)
                except Bad:
                    shot_png = b""
            els = self._ocr_elements(shot_png, front)
        numbered = []
        for i, e in enumerate(els[:SCREEN_ELS_MAX], 1):
            numbered.append({"n": i, "kind": e["kind"], "label": e["label"], "x": int(e["x"]), "y": int(e["y"]),
                             "w": int(e.get("w") or 0), "h": int(e.get("h") or 0)})
        self.last_els = numbered
        return numbered

    def screen(self, a):
        fmt = "png" if a.get("fmt") == "png" else "jpg"
        want_pic = _flag(a.get("picture", True))
        want_els = _flag(a.get("inspect", False))
        shot = self.tool(["maim", "-f", fmt, "-m", "7" if fmt == "jpg" else "3"], data=True) if want_pic else b""
        wins = self.windows()
        els = self.inspect(wins, shot if fmt == "png" and want_pic else None) if want_els else []
        return {"slot": self.slot, "display": self.display, "fmt": fmt,
                "picture": base64.b64encode(shot).decode("ascii") if want_pic else "",
                "windows": wins, "elements": els, "size": [int(x) for x in SCREEN.split("x")[:2]]}

    def _pick_window(self, spec):
        wins = self.windows()
        if not wins:
            raise Bad("no window is open on this screen")
        if isinstance(spec, int) or (isinstance(spec, str) and spec.strip().isdigit()):
            idx = int(spec)
            if 1 <= idx <= len(wins):
                return wins[idx - 1]
            raise Bad(f"there is no window number {idx} (1 to {len(wins)})")
        needle = str(spec or "").strip().lower()
        hit = next((w for w in wins if needle and needle in w["title"].lower()), None)
        if not hit:
            raise Bad(f"no open window matches {spec!r}")
        return hit

    def input(self, a):
        did = []
        w, h = (int(v) for v in SCREEN.split("x")[:2])
        if a.get("focus_window") is not None:
            win = self._pick_window(a["focus_window"])
            if win.get("id"):
                self.tool(["wmctrl", "-i", "-a", win["id"]])
            else:
                self.tool(["wmctrl", "-a", win["title"]])
            time.sleep(0.2)
            did.append(f"focused \"{win['title'][:60]}\"")
        if a.get("close_window") is not None:
            win = self._pick_window(a["close_window"])
            if win.get("id"):
                self.tool(["wmctrl", "-i", "-c", win["id"]])
            else:
                self.tool(["wmctrl", "-c", win["title"]])
            time.sleep(0.2)
            did.append(f"closed \"{win['title'][:60]}\"")
        click_xy = a.get("click")
        if click_xy is None and a.get("click_n") is not None:
            n = int(_num(a.get("click_n"), 1, 999, 0))
            hit = next((e for e in self.last_els if e["n"] == n), None)
            if not hit:
                raise Bad(f"there is no [{n}] from the last screen look: call desk_screen first to read its numbers")
            click_xy = [hit["x"], hit["y"]]
        if click_xy is not None:
            try:
                x, y = (int(v) for v in click_xy)
            except (TypeError, ValueError):
                raise Bad("click is [x, y] in screen pixels")
            if not (0 <= x < w and 0 <= y < h):
                raise Bad(f"the screen is {w} by {h}")
            button = str(_num(a.get("button"), 1, 3, 1))
            self.tool(["xdotool", "mousemove", str(x), str(y), "click"]
                      + (["--repeat", "2", "--delay", "120"] if _flag(a.get("double")) else []) + [button])
            bname = {"1": "clicked", "2": "middle-clicked", "3": "right-clicked"}[button]
            did.append(f"{'double-' if _flag(a.get('double')) and button == '1' else ''}{bname} at {x},{y}")
        if a.get("drag") is not None:
            try:
                x1, y1, x2, y2 = (int(v) for v in a["drag"])
            except (TypeError, ValueError):
                raise Bad("drag is [from_x, from_y, to_x, to_y] in screen pixels")
            if not (0 <= x1 < w and 0 <= y1 < h and 0 <= x2 < w and 0 <= y2 < h):
                raise Bad(f"the screen is {w} by {h}")
            self.tool(["xdotool", "mousemove", str(x1), str(y1), "mousedown", "1",
                       "mousemove", "--sync", str(x2), str(y2), "mouseup", "1"])
            did.append(f"dragged {x1},{y1} to {x2},{y2}")
        if a.get("scroll") is not None:
            steps = int(_num(a.get("scroll"), -20, 20, 0))
            if steps != 0:
                btn = "4" if steps > 0 else "5"
                self.tool(["xdotool", "click", "--repeat", str(abs(steps)), "--delay", "35", btn])
                did.append(f"scrolled {'up' if steps > 0 else 'down'} {abs(steps)}")
        if a.get("set_clipboard") is not None:
            clip = str(a["set_clipboard"])[:50000].encode("utf-8")
            if shutil.which("xclip"):
                self.tool(["xclip", "-selection", "clipboard", "-i"], input_bytes=clip)
                did.append(f"copied {len(clip)} bytes to clipboard")
        if a.get("text"):
            text = str(a["text"])[:4000]
            self.tool(["xdotool", "type", "--clearmodifiers", "--delay", "12", "--", text], wait=60)
            did.append(f"typed {len(text)} characters")
        if a.get("keys"):
            keys = str(a["keys"]).split()
            if not keys or len(keys) > 20 or not all(re.fullmatch(r"[A-Za-z0-9_+]{1,40}", k) for k in keys):
                raise Bad('keys are names like "Return", "ctrl+l" or "alt+F4", with a space between two of them')
            self.tool(["xdotool", "key", "--clearmodifiers", "--delay", "40"] + keys)
            did.append("pressed " + " ".join(keys))
        clip_out = None
        if _flag(a.get("get_clipboard")):
            if shutil.which("xclip"):
                try:
                    clip_out = self.tool(["xclip", "-selection", "clipboard", "-o"])[:8000]
                except Bad:
                    clip_out = ""
                did.append("read clipboard")
            else:
                raise Bad("xclip is not installed in the desk")
        if not did:
            raise Bad("say what to do: click, click_n, drag, scroll, focus_window, close_window, text or keys")
        time.sleep(0.3)
        wins = self.windows()
        els = self.inspect(wins) if _flag(a.get("inspect", False)) else []
        return {"slot": self.slot, "did": did, "windows": wins, "elements": els,
                **({"clipboard": clip_out} if clip_out is not None else {})}

    def run(self, a, rid=None):
        command = str(a.get("command") or "").strip()
        if not command:
            raise Bad("there is no command to run")
        self.ensure_display()
        os.makedirs(self.work, exist_ok=True)
        cwd = self.path(a.get("cwd") or self.work)
        if not os.path.isdir(cwd):
            raise Bad(f"there is no folder {cwd}")
        limit = _num(a.get("timeout_s"), 1, 3600, 120)
        with tempfile.TemporaryFile(dir="/tmp") as f:
            p = subprocess.Popen(["bash", "-lc", command], cwd=cwd, env=self.env, stdin=DEVNULL, stdout=f,
                                 stderr=subprocess.STDOUT, start_new_session=True)
            with self.rlock:
                self.running[rid] = p
            timed = False
            try:
                p.wait(limit)
            except subprocess.TimeoutExpired:
                timed = True
                _kill(p)
            finally:
                with self.rlock:
                    self.running.pop(rid, None)
            size = os.fstat(f.fileno()).st_size
            f.seek(0)
            if size > 4 * (OUT_HEAD + OUT_TAIL):
                head = f.read(4 * OUT_HEAD)
                f.seek(size - 4 * OUT_TAIL)
                raw = head + b"\n" + f.read()
            else:
                raw = f.read()
        out, cut = _clip(raw.decode("utf-8", "replace"))
        return {"slot": self.slot, "exit": p.returncode, "timed_out": timed, "out": out,
                "cut": cut or size > len(raw), "seconds": limit}

    def cancel(self):
        with self.rlock:
            procs = list(self.running.values())
        for p in procs:
            _kill(p)
        return len(procs)

    def close(self, keep_display=False):
        self.cancel()
        self.browser.stop()
        if not keep_display:
            _kill(self.wm)
            _kill(self.xvfb)
            self.wm = self.xvfb = None
            for left in (f"/tmp/.X11-unix/X{self.slot}", f"/tmp/.X{self.slot}-lock"):
                try:
                    os.unlink(left)
                except OSError:
                    pass


_spaces, _spaces_lock = {}, threading.RLock()


def _space_of(a, create=True):
    slot = int(_num(a.get("slot"), 1, MAX_SLOTS, 1))
    ws = str(a.get("workspace") or "").strip()
    ws = ws if SLUG_RE.match(ws) else None
    with _spaces_lock:
        sp = _spaces.get(slot)
        if sp is None:
            if not create:
                return None
            sp = _spaces[slot] = Space(slot, ws)
        elif ws and sp.workspace != ws and slot >= 2:
            sp.work = os.path.join(SPACES_DIR, ws)
            sp.workspace = ws
            os.makedirs(sp.work, exist_ok=True)
        return sp


# ---------------------------------------------------------------- top-level operations
def op_hello(a):
    st = os.statvfs(HOME)
    sp = _space_of(a)
    return {"user": os.environ.get("USER") or str(os.getuid()), "uid": os.getuid(), "home": HOME,
            "python": sys.version.split()[0], "disk_total": st.f_blocks * st.f_frsize,
            "disk_free": st.f_bavail * st.f_frsize, "browser": sp.browser.alive(), "slot": sp.slot,
            "max_slots": MAX_SLOTS}


def op_run(a, rid=None):
    return _space_of(a).run(a, rid)


def op_cancel(a):
    if a.get("slot") is not None:
        sp = _space_of(a, create=False)
        return {"ended": sp.cancel() if sp else 0}
    with _spaces_lock:
        all_sp = list(_spaces.values())
    return {"ended": sum(s.cancel() for s in all_sp)}


def op_read(a):
    sp = _space_of(a)
    full = sp.path(a.get("path"))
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
    sp = _space_of(a)
    full, text = sp.path(a.get("path")), a.get("content")
    if not isinstance(text, str):
        raise Bad("content must be text")
    if len(text) > WRITE_MAX:
        raise Bad(f"that is too much for one write ({len(text)} characters; the limit is {WRITE_MAX})")
    if os.path.isdir(full):
        raise Bad(f"{full} is a folder")
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "a" if _flag(a.get("append")) else "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return {"path": full, "bytes": os.path.getsize(full)}


def op_screen(a):
    return _space_of(a).screen(a)


def op_input(a):
    return _space_of(a).input(a)


def op_browser(a):
    b = _space_of(a).browser
    act = str(a.get("action") or "").strip().lower()
    if act == "open":
        return b.open(a.get("url"))
    if act == "read":
        return b.read(a.get("start") or 0, a.get("els_start") or 0)
    if act == "click":
        return b.click(a.get("n"))
    if act == "type":
        return b.type(a.get("n"), a.get("text"), _flag(a.get("enter")))
    if act == "scroll":
        return b.scroll(a.get("amount"), a.get("n"))
    if act == "press":
        return b.press(a.get("keys") or a.get("text"))
    if act == "tabs":
        return b.tabs(a.get("n"))
    if act == "back":
        return b.back()
    if act == "close":
        b.stop()
        return {"closed": True}
    raise Bad("action is one of: open, read, click, type, scroll, press, tabs, back, close")


def op_spaces(a):
    with _spaces_lock:
        items = sorted(_spaces.items())
    out = []
    for slot, sp in items:
        sock = f"/tmp/.X11-unix/X{slot}"
        up = _answers(sock)
        out.append({"slot": slot, "display": sp.display, "work": sp.work, "workspace": sp.workspace,
                    "screen_up": up, "browser": sp.browser.alive()})
    return {"spaces": out, "max_slots": MAX_SLOTS}


def op_close_slot(a):
    slot = int(_num(a.get("slot"), 1, MAX_SLOTS, 0))
    if not slot:
        raise Bad("name a slot (1 to 8)")
    with _spaces_lock:
        sp = _spaces.pop(slot, None) if slot >= 2 else _spaces.get(1)
    if sp:
        sp.close(keep_display=(slot == 1 and not _flag(a.get("full"))))
    return {"closed": slot}


OPS = {"hello": op_hello, "run": op_run, "cancel": op_cancel, "read": op_read, "write": op_write,
       "screen": op_screen, "input": op_input, "browser": op_browser, "spaces": op_spaces,
       "close_slot": op_close_slot}


def main():
    out = os.fdopen(os.dup(1), "wb", buffering=0)       # answers go here and nowhere else
    os.dup2(2, 1)                                        # anything a library prints goes to the log instead
    while True:                                          # 3 and 4 must exist here, so that a child can be given them
        fd = os.open(os.devnull, os.O_RDWR)
        if fd > 4:
            os.close(fd)
            break
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(SPACES_DIR, exist_ok=True)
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
    with _spaces_lock:
        for sp in list(_spaces.values()):
            sp.close(keep_display=False)


if __name__ == "__main__":
    main()
