"""Audit log of the dispatcher: an append-only, hash-chained JSONL file.

Every command, plan, approval and agent action is one line in data/dispatch/audit.jsonl:
  {"seq", "t", "iso", "type", "task", "actor", "data", "prev", "hash"}
`hash` is sha256(prev + canonical JSON of the entry without "hash"), and `prev` is the hash of the
line before, so changing, removing or reordering any earlier line breaks every hash after it.
The file is only ever appended to: nothing here rotates, truncates or rewrites it. A small side file
(audit.head) remembers the last entry written, so cutting lines off the end is noticed too.
"""
import hashlib
import json
import os
import re
import threading
import time

from . import config, index

GENESIS = "0" * 64
MAX_STR = 2000      # longer strings in `data` are cut and their full length recorded
MAX_DATA = 12000    # whole `data` object, as JSON
_SECRET = [  # values that look like credentials never reach the log
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}"
                r"|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}"
                r"|eyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{8,})"), "[redacted]"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{12,}"), r"\1 [redacted]"),
    (re.compile(r"(?i)((?:pass(?:word|wd)?|secret|token|api[_-]?key|private[_-]?key)\w*[\"']?\s*[:=]\s*)"
                r"(\"[^\"\n]{3,}\"|'[^'\n]{3,}'|[^\s\"',;]{3,})"), r"\1[redacted]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), "[redacted key]"),
]
_mutex = threading.Lock()
_cache = {"path": None, "size": -1, "seq": 0, "hash": GENESIS}


def path():
    return config.DATA / "dispatch" / "audit.jsonl"


def _anchor():
    return config.DATA / "dispatch" / "audit.head"


def scrub(text):
    for rx, repl in _SECRET:
        text = rx.sub(repl, text)
    return text


def _trim(v, depth=0):
    """Small, secret-free copy of a value for the log."""
    if isinstance(v, str):
        s = scrub(v.encode("utf-8", "replace").decode("utf-8"))  # no lone surrogates: the line must encode
        return s if len(s) <= MAX_STR else f"{s[:MAX_STR]} ... [trimmed; {len(v)} chars in full]"
    if isinstance(v, (bool, int, float)) or v is None:
        return v
    if depth >= 4:
        return _trim(json.dumps(v, default=str), depth)
    if isinstance(v, dict):
        return {str(k)[:80]: _trim(x, depth + 1) for k, x in list(v.items())[:60]}
    if isinstance(v, (list, tuple)):
        return [_trim(x, depth + 1) for x in list(v)[:60]]
    return _trim(str(v), depth)


def _canon(entry):
    return json.dumps({k: v for k, v in entry.items() if k != "hash"}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _digest(prev, entry):
    return hashlib.sha256((prev + _canon(entry)).encode("utf-8")).hexdigest()


def _last(p):
    """(seq, hash) of the last complete entry, read from the end of the file."""
    try:
        size = p.stat().st_size
    except OSError:
        return 0, GENESIS, 0
    with open(p, "rb") as f:
        block, tail = 65536, b""
        pos = size
        while pos > 0:
            step = min(block, pos)
            pos -= step
            f.seek(pos)
            tail = f.read(step) + tail
            for ln in reversed(tail.split(b"\n")[1 if pos else 0:]):
                try:
                    e = json.loads(ln)
                    return int(e["seq"]), str(e["hash"]), size
                except (ValueError, KeyError, TypeError):
                    continue
    return 0, GENESIS, size


def log(type, task=None, actor="dispatcher", **data):
    """Append one entry and return it. Safe from any thread or process."""
    p = path()
    data = _trim(data)
    raw = json.dumps(data, ensure_ascii=False, default=str)
    if len(raw) > MAX_DATA:
        data = {"trimmed": raw[:MAX_DATA], "len": len(raw)}
    with _mutex, index.file_lock("audit", timeout=60, stale=30):
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        torn = False
        if _cache["path"] == str(p) and _cache["size"] == size:
            seq, prev = _cache["seq"], _cache["hash"]
        else:
            seq, prev, size = _last(p)
            if size:  # a line cut short by a crash must not swallow this one
                with open(p, "rb") as r:
                    r.seek(size - 1)
                    torn = r.read(1) != b"\n"
        now = time.time()
        entry = {"seq": seq + 1, "t": round(now, 3), "iso": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)),
                 "type": str(type), "task": task, "actor": str(actor), "data": data, "prev": prev}
        entry["hash"] = _digest(prev, entry)
        line = (json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        if torn:
            line = b"\n" + line
        with open(p, "ab") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        _cache.update(path=str(p), size=size + len(line), seq=entry["seq"], hash=entry["hash"])
        try:
            index._write_json(_anchor(), {"seq": entry["seq"], "hash": entry["hash"]})
        except OSError:
            pass
    return entry


def _entries(p=None):
    try:
        f = open(p or path(), encoding="utf-8", errors="replace")
    except OSError:
        return
    with f:
        for ln in f:
            if ln.strip():
                try:
                    e = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(e, dict):
                    yield e


def read(task=None, after=0, limit=200, before=None):
    """Entries in ascending order. With `after` > 0: the next `limit` entries after that sequence
    number. Without it: the newest `limit` entries (older than `before`, when given)."""
    limit = max(1, min(int(limit or 200), 1000))
    after = int(after or 0)
    out = []
    for e in _entries():
        seq = e.get("seq", 0)
        if seq <= after or (task and e.get("task") != task) or (before and seq >= int(before)):
            continue
        out.append(e)
        if after > 0 and len(out) >= limit:
            break
        if after <= 0 and len(out) > limit:
            out.pop(0)
    return out


def head():
    seq, h, _ = _last(path())
    return {"seq": seq, "hash": h}


def verify(file=None):
    """Recompute the whole chain. -> {"ok", "entries", "first_bad", "head"}; `first_bad` is the sequence
    number of the first entry that does not check out (the expected number, for a damaged line)."""
    p = file or path()
    prev, n, bad = GENESIS, 0, None
    try:
        f = open(p, encoding="utf-8", errors="strict")
    except OSError:
        f = None
    if f:
        with f:
            try:
                for ln in f:
                    if not ln.strip():
                        continue
                    try:
                        e = json.loads(ln)
                        ok = (isinstance(e, dict) and e.get("seq") == n + 1 and e.get("prev") == prev
                              and e.get("hash") == _digest(prev, e))
                    except (ValueError, TypeError):
                        ok = False
                    if not ok:
                        bad = n + 1
                        break
                    n, prev = n + 1, e["hash"]
            except UnicodeDecodeError:
                bad = n + 1
    if bad is None and file is None:  # the head recorded at the last append: lines cut off the end show here
        mark = index._read_json(_anchor())
        if isinstance(mark, dict) and isinstance(mark.get("seq"), int):
            if n < mark["seq"]:
                bad = n + 1
            elif n == mark["seq"] and prev != mark.get("hash"):
                bad = n
    return {"ok": bad is None, "entries": n, "first_bad": bad, "head": prev}
