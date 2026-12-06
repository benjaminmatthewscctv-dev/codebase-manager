"""Standing approvals: a record of what the owner was asked to approve, and the rules that come from it.

Every job that waits for the owner belongs to a *function*: the same kind of thing asked the same way (what()).
The record counts, per function, how often it was asked, approved and denied. When the owner has approved one
function a set number of times in a row, a rule is made for it; from then on the dispatcher approves that function
itself, and writes every such approval in the audit log and on the rule.

A function is deliberately narrow. Work in the workroom and an overwrite are one function per project. A model
download is one function. A job with control of the real PC is one function per request, word for word, and per
agent: such a job is not confined, so "the same kind of job" can only mean "the same job again". A named step of a
workflow (crew.py) is its own function.

What no rule does is decided in dispatch.py, before a rule is asked: an administrator command takes a fingerprint,
a job nobody asked for waits for the owner, control of the PC stays off while it is switched off, and a phone's job
is never approved above what that phone could approve by hand.
"""
import copy
import hashlib
import re
import threading
import time
import uuid

from . import index

SCOPES = ("workroom", "overwrite", "machine")     # what a job can wait for approval of, short of a fingerprint
MODES = ("off", "offer", "auto")                  # no rule approves / rules are offered / rules are made by themselves
MODE, AFTER, AFTER_MIN, AFTER_MAX = "auto", 3, 2, 10
ACTIONS = ("on", "pause", "remove", "forget")
KEEP = 300                                        # functions remembered; the oldest without a rule go first
WHO = {"claude": "Claude Code", "gemini": "Google Gemini", "local": "a local model", "manager": "the manager"}
FUNC_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")


def _line(text, n):
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


def words(text):
    """A request as it is compared: case, spacing and the full stop at the end do not make it another request."""
    return " ".join(str(text or "").lower().split()).strip(" .!?")


def func(value):
    """A named function that a part of the manager files its jobs under. -> {"key", "label"} or None"""
    if not isinstance(value, dict) or not FUNC_RE.match(str(value.get("key") or "")):
        return None
    return {"key": str(value["key"]), "label": _line(value.get("label") or value["key"], 80)}


def what(task, plan):
    """The function a planned job belongs to. -> {"key", "label", "scope"}, or None for a job that is never
    recorded here: one that only reads, an administrator command, and one nobody asked for."""
    scope = plan.get("scope")
    if scope not in SCOPES or task.get("actor") == "dispatcher":
        return None
    req = task.get("_req") or {}
    project, named = plan.get("project"), func(req.get("func"))
    if plan.get("kind") == "pull":
        key, label = "machine|pull", "Download a model from Hugging Face into Ollama"
    elif scope == "overwrite":
        key, label = f"overwrite|{project or '-'}", f"Overwrite {project or plan.get('target') or 'an original'} " \
                                                    f"with its workroom copy"
    elif scope == "workroom":
        key = f"workroom|{project or '-'}"
        label = f"Work on a workroom copy of {project}" if project else "Work in a scratch room"
    else:
        who = plan.get("executor")
        by = WHO.get(who, str(who))
        if named:
            key, label = f"machine|{who}|func:{named['key']}", f"{named['label']}, with control of this PC, by {by}"
        else:
            said = words(task.get("text"))
            digest = hashlib.sha256(said.encode("utf-8", "replace")).hexdigest()[:20]
            key = f"machine|{who}|{project or '-'}|say:{digest}"
            label = f"On this PC, by {by}: \"{_line(task.get('text'), 90)}\""
    if req.get("raised"):
        key, label = key + "|raised", label + " (when its agent asks for more access)"
    return {"key": key, "label": label, "scope": scope}


class Book:
    """The record and the rules, in one file. Its own lock; nothing here calls back into the dispatcher."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        raw = index._read_json(path, {})
        items = raw.get("functions") if isinstance(raw, dict) else None
        self.items = {k: v for k, v in (items if isinstance(items, dict) else {}).items()
                      if isinstance(v, dict) and v.get("scope") in SCOPES and v.get("key") == k}

    def _save(self):
        try:
            index._write_json(self.path, {"functions": self.items})
        except OSError as e:
            print(f"standing: could not save the standing approvals: {e}")

    def _trim(self):
        spare = sorted((v for v in self.items.values() if not v.get("rule")), key=lambda v: v.get("last") or 0)
        while len(self.items) > KEEP and spare:
            self.items.pop(spare.pop(0)["key"], None)

    def asked(self, fn, task_id):
        """The owner is being asked about this function."""
        with self.lock:
            now = time.time()
            it = self.items.get(fn["key"])
            if it is None:
                it = self.items[fn["key"]] = {
                    "key": fn["key"], "label": fn["label"], "scope": fn["scope"], "asked": 0, "approved": 0,
                    "denied": 0, "streak": 0, "first": now, "last": now, "last_task": None, "quiet": False,
                    "rule": None}
                self._trim()
            it.update(label=fn["label"], asked=it["asked"] + 1, last=now, last_task=task_id)
            self._save()
            return copy.deepcopy(it)

    def decided(self, key, approved, task_id, mode=MODE, after=AFTER):
        """What the owner answered: True (approved as asked), False (denied), None (approved as something narrower,
        which is neither). -> ("made" | "offered" | "paused", the function) when that changed a rule, else None"""
        with self.lock:
            it = self.items.get(key)
            if it is None:
                return None
            now, rule, out = time.time(), it.get("rule"), None
            it.update(last=now, last_task=task_id)
            if approved is True:
                it["approved"] += 1
                it["streak"] += 1
                if not rule and not it.get("quiet") and mode in ("offer", "auto") and it["streak"] >= max(1, after):
                    it["rule"] = {"id": "r-" + uuid.uuid4().hex[:6], "state": "on" if mode == "auto" else "offered",
                                  "by": "your approvals", "at": now, "after": it["streak"], "used": 0,
                                  "last_used": None, "last_task": None, "why": None}
                    out = "made" if mode == "auto" else "offered"
            else:
                it["streak"] = 0
                if approved is False:
                    it["denied"] += 1
                    if rule and rule["state"] == "offered":
                        it["rule"] = None
                    elif rule and rule["state"] == "on":        # the owner said no to what a rule would approve
                        rule.update(state="paused", why="you said no to it")
                        out = "paused"
            self._save()
            return (out, copy.deepcopy(it)) if out else None

    def rule(self, key):
        """The function, when a rule for it is switched on."""
        with self.lock:
            it = self.items.get(key)
            return copy.deepcopy(it) if it and (it.get("rule") or {}).get("state") == "on" else None

    def used(self, key, task_id):
        with self.lock:
            rule = (self.items.get(key) or {}).get("rule")
            if rule:
                rule.update(used=int(rule.get("used") or 0) + 1, last_used=time.time(), last_task=task_id)
                self._save()

    def change(self, key, action, actor="local"):
        """Switch a rule on (made here when there is none), pause it, remove it (it is then not learned again), or
        forget the function altogether. -> the function as it now is, or None when there is no such function"""
        with self.lock:
            it = self.items.get(key)
            if it is None or action not in ACTIONS:
                return None
            now, rule = time.time(), it.get("rule")
            if action == "on":
                if rule:
                    rule.update(state="on", why=None)
                else:
                    it["rule"] = {"id": "r-" + uuid.uuid4().hex[:6], "state": "on", "by": f"you ({actor})", "at": now,
                                  "after": None, "used": 0, "last_used": None, "last_task": None, "why": None}
                it["quiet"] = False
            elif action == "pause":
                if not rule:
                    return None
                rule.update(state="paused", why=f"paused by {actor}")
            elif action == "remove":
                if not rule:
                    return None
                it.update(rule=None, quiet=True, streak=0)
            else:
                self.items.pop(key, None)
            self._save()
            return copy.deepcopy(it)

    def view(self, after=AFTER):
        """-> {"rules": functions that have a rule, newest first, "record": the others, last asked first}"""
        with self.lock:
            items = copy.deepcopy(list(self.items.values()))
        for it in items:
            it["left"] = None if it.get("rule") or it.get("quiet") else max(0, after - int(it.get("streak") or 0))
        return {"rules": sorted((i for i in items if i.get("rule")), key=lambda i: -(i["rule"].get("at") or 0)),
                "record": sorted((i for i in items if not i.get("rule")), key=lambda i: -(i.get("last") or 0))}
