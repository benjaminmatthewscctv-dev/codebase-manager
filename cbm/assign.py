"""Assignments: one large job, done in parts by several agents until it is finished.

The owner says what they want made or done ("build an application that ..."). The dispatcher then
  plans     one agent breaks the assignment into parts: research, design, build, test, review, write-up
  works     each part is one dispatcher job done by one agent. Parts that only find things out run side by side;
            parts that build take turns in one room. Every part is told the assignment, the list of parts, and what
            the parts before it reported (their full reports are files in data/assign/<id>/notes)
  checks    an agent that did none of the work looks at the result against the assignment (and runs it) and says
            COMPLETE or NOT COMPLETE, with the work still needed
  repeats   what the check finds missing becomes new parts, and it is checked again: until it is complete, or the
            rounds or the spending limit the owner set are used up. Then it says what is still open, and the owner
            may let it go on.

Nothing here runs an agent or changes a file of a project. Every part is filed with dispatch.submit as a brief the
manager wrote itself, as the person who started the assignment and over their route, so it passes the same gate as
any job: reading runs, a room is used at control level 1 or when the owner (or a rule of theirs) approves, and
nothing here asks for control of the PC. An agent that finds its access too small says so, and the dispatcher's own
rule for that applies (dispatch._more). A new thing is built in a room of its own, which the dispatcher opens for
the first approved building part (workroom.py marks it with the assignment); work on a project happens in that
project's room, and its original changes only when the owner says overwrite. A finished new thing can be copied out
as a new project folder when the owner asks for that at the PC or over Tailscale: never over a folder that exists.
"""
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from . import audit, config, desk, dispatch, index, remote, workroom
from .workroom import Refused

ID_RE = re.compile(r"^a-[0-9a-f]{6}$")
GOAL_MAX, NAME_MAX, BRIEF_MAX, RESULT_MAX = 6000, 60, 2000, 8000
GOAL_SHOWN, LISTED = 2400, 16      # of the assignment and of the list of parts, in a part's brief
ROUNDS, ROUNDS_MIN, ROUNDS_MAX = 3, 1, 6            # how many times it is checked, and so how often it may fix
BUDGET, BUDGET_MIN, BUDGET_MAX = 10.0, 1.0, 200.0   # dollars; only agents that report a cost (Claude) count
PLAN_MAX, FIX_MAX, PARTS_MAX = 10, 6, 40
TRIES = 2               # a part whose job fails is sent once more
SIDE = 3                # parts of one assignment that run at the same time (building parts take turns anyway)
RUNNING_MAX = 2
KEEP = 30
ENDED = ("done", "failed", "cancelled", "denied")       # a dispatcher job that is over
LIVE = ("running", "planned")                           # an assignment that is not over
# key: (what the page calls it, the access its agent is given, whether it needs the stronger model when it only reads)
KINDS = {"plan": ("Plan", "read", True), "research": ("Research", "read", False), "design": ("Design", "read", True),
         "build": ("Build", "workroom", False), "test": ("Test", "workroom", False),
         "review": ("Review", "read", True), "write": ("Write-up", "workroom", False),
         "check": ("Check", "read", True)}
PLANNABLE = ("research", "design", "build", "test", "review", "write")
ALIASES = {"code": "build", "coding": "build", "implement": "build", "implementation": "build", "fix": "build",
           "develop": "build", "testing": "test", "qa": "test", "docs": "write", "doc": "write", "document": "write",
           "documentation": "write", "writeup": "write", "plan": "design", "architecture": "design",
           "investigate": "research", "audit": "review"}
# What the standing approvals know a part by, should one ever need control of the PC: its words differ every time.
FUNCS = {k: {"key": "assign." + k, "label": "Assignment: " + v[0].lower()} for k, v in KINDS.items()}
RULES = {
    "research": "Find out what your part asks; change nothing. Your report is the result, and the agents after you "
                "rely on it: give the facts, where each one comes from, and what you recommend. Say plainly what "
                "you could not find out.",
    "design": "Decide how it will be built; change nothing. Your report is the design the building agents follow: "
              "what it consists of, the files and what each one does, the data it keeps, what it depends on, the "
              "order to build in and how it will be tested. Be concrete enough that nobody has to guess.",
    "build": "Build it in your working folder and run it. Finish what you start: no placeholders and nothing left "
             "as a TODO for later. Keep what earlier parts built working. If something cannot be done, say exactly "
             "what and why in your report.",
    "test": "Run what was built and try to break it: the ordinary use, the edges, wrong input. Fix what fails and "
            "add tests that can be run again. Report what you ran, what failed and what you fixed, and put the "
            "output of the last run in your report: a report that only says the tests pass, or that you are about "
            "to run them, counts as not run.",
    "review": "Read what was built against the assignment; change nothing. List what is wrong or missing, each "
              "with the file and what should be done about it. Do not pad the list: a clean result is a fine "
              "answer.",
    "write": "Write what the owner needs to use the result, as files in your working folder (a README first): "
             "what it is, how to install and run it, how to use it, what it does not do. Check every command you "
             "write down by running it.",
}
PLAN_BRIEF = """Assignment "{name}": the plan.

The owner of this PC has given the dispatcher the assignment below. You are its planner: break it into parts that
separate agents will do, so that the end result is finished and usable, not a sketch. You do none of the work
yourself and you change nothing.

THE ASSIGNMENT
{goal}

{where}

Each part is done by one agent, which is told the assignment, your list of parts and what the parts before it
reported, and nothing else. The kinds of part:
  research  finds things out: reads this PC{web}. Changes nothing
  design    decides how it will be built. Changes nothing
  build     writes the code or the files in the working folder, and runs them
  test      runs what was built, tries to break it, fixes what fails
  review    reads what was built and lists what is wrong. Changes nothing
  write     writes what the owner needs to use it (a README: how to run it, what it does)
Use as few parts as do the job well, and at most {limit}. Split a large build into parts that can each be finished
and run on their own. Parts that find things out can run side by side; for each part name the parts that must be
finished first. Look at this PC first where that tells you what is already there. The dispatcher checks the result
against the assignment itself when the parts are done: do not plan that.

Answer with the parts and nothing else, each exactly in this form:
PART: a short title
KIND: research, design, build, test, review or write
AFTER: the numbers of the parts that must be finished first, separated by commas, or none
DO: what that agent must do and what it must hand over, in full sentences"""
PART_BRIEF = """Assignment "{name}", part {n} ({label}): {title}

You are one of several agents working on one assignment for the owner of this PC. The dispatcher hands out the
parts; yours is part {n}. Do your part completely and nothing of the others.

THE ASSIGNMENT
{goal}

{where}

THE PARTS
{listing}

WHAT THE PARTS BEFORE YOU REPORTED
{earlier}

YOUR PART
{brief}

{rule}"""
CHECK_BRIEF = """Assignment "{name}", check {round}: is it finished?

You are the dispatcher's checker for the assignment below. Other agents have done every part. Decide whether the
owner can be handed a finished, usable result. Do not take the reports' word for it: look at what is there{run}.
A report that says something works or passes without showing the output proves nothing; neither does one that
ends by saying what it is about to do. Say in your summary only that you checked what you did check yourself.
Change nothing that was built; where something is wrong, say what, and it is given to another agent.

THE ASSIGNMENT
{goal}

{where}

THE PARTS THAT WERE DONE
{listing}

WHAT THEY REPORTED
{earlier}

Answer in exactly this form and with nothing before it:
VERDICT: COMPLETE or NOT COMPLETE
SUMMARY: for the owner: what was made, where it is, how to run or use it, and what you checked yourself
Then, only when it is NOT COMPLETE, one block for each piece of work still needed (at most {limit}):
PART: a short title
KIND: research, design, build, test, review or write
AFTER: the numbers of these new parts that must be finished first, or none
DO: what that agent must do, in full sentences"""
# What is done when the planner's answer cannot be read: one part of each kind, in order.
STANDARD = (
    ("Find out what this needs", "research",
     "Find out what is needed to do this assignment well: what already exists on this PC that it should build on "
     "or fit in with, which tools, libraries and formats suit it, and what is likely to go wrong. Recommend one "
     "way of doing it."),
    ("Decide how it is built", "design",
     "From the assignment and the research, write the design: what the result consists of, each file and what it "
     "does, what it depends on, the order to build in and how it will be tested."),
    ("Build it", "build", "Build the whole thing as the design says, and run it until it works."),
    ("Test it", "test", "Run what was built the way its owner will use it, and with wrong input. Fix what fails "
                        "and leave tests that can be run again."),
    ("Write how to use it", "write", "Write the README: what it is, how to install, run and use it, and what it "
                                     "does not do."))
_FIELD_RE = re.compile(r"^[\s#>*_`\-]*(PART|KIND|AFTER|DO|VERDICT|SUMMARY)[\s*_`]*(?:\d+[\s*_`.)]*)?[:：][\s*_`]*(.*)$",
                       re.I)

_lock = threading.RLock()


def _dir():
    return config.DATA / "assign"


def _notes(aid):
    return _dir() / aid / "notes"


def _route(ctx):
    return ctx.get("route") or (None if ctx.get("remote") else "local")


def _num(v, default, low, high, whole=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high or (whole and v != int(v)):
        return default
    return int(v) if whole else float(v)


# ---------------------------------------------------------------- reading what the planner and the checker wrote
def _blocks(text):
    """-> ({"verdict", "summary"} as far as given, [{"part", "kind", "after", "do"}], the words before the first
    heading). A line that begins with one of the headings starts a field; anything else continues DO or SUMMARY."""
    head, parts, before, cur, field = {}, [], [], None, None
    for line in str(text or "").splitlines():
        m = _FIELD_RE.match(line)
        name = m.group(1).lower() if m else None
        if name == "part":
            cur, field = {"part": m.group(2).strip(), "kind": "", "after": "", "do": ""}, "part"
            parts.append(cur)
        elif name in ("verdict", "summary") and cur is None:
            head[name], field = m.group(2).strip(), name
        elif name in ("kind", "after", "do") and cur is not None:
            cur[name], field = m.group(2).strip(), name
        elif field == "do" and cur is not None:
            cur["do"] += "\n" + line
        elif field == "summary" and cur is None:
            head["summary"] += "\n" + line
        elif cur is None and not head:
            before.append(line)
    return head, parts, "\n".join(before).strip()


def _parts_from(blocks, limit):
    out, kept = [], {}
    for i, b in enumerate(blocks, 1):
        title, do = dispatch._one_line(b["part"].strip(" .*_`\"'"), 90), b["do"].strip()
        if not title and not do:
            continue
        word = (re.findall(r"[a-z]+", b["kind"].lower()) or [""])[0]
        kind = word if word in PLANNABLE else ALIASES.get(word, "build")
        after = sorted({kept[n] for n in (int(x) for x in re.findall(r"\d+", b["after"])) if n in kept})
        out.append({"title": title or dispatch._one_line(do, 90), "kind": kind, "after": after,
                    "brief": (do or title)[:BRIEF_MAX]})
        kept[i] = len(out)
        if len(out) >= limit:
            break
    return out


def parse_plan(text, limit=PLAN_MAX):
    """The planner's answer -> [{"title", "kind", "after": [positions in this list, from 1], "brief"}]"""
    return _parts_from(_blocks(text)[1], limit)


def parse_check(text, limit=FIX_MAX):
    """The checker's answer -> {"verdict": "complete" | "not complete" | "unclear", "summary", "parts"}"""
    head, blocks, before = _blocks(text)
    said = head.get("verdict", "").lower()
    verdict = ("not complete" if re.search(r"\bnot\b|incomplete|unfinished", said) else
               "complete" if re.search(r"complete|finished", said) else "unclear")
    summary = (head.get("summary") or before or "").strip()
    parts = _parts_from(blocks, limit) if verdict == "not complete" else []
    if verdict == "not complete" and not parts:
        parts = [{"title": "Finish what the check found missing", "kind": "build", "after": [],
                  "brief": ("The check of this assignment found it not complete. Its findings:\n"
                            + (summary or "(none were given: compare the result with the assignment yourself)")
                            )[:BRIEF_MAX]}]
    return {"verdict": verdict, "summary": summary[:RESULT_MAX], "parts": parts}


# ---------------------------------------------------------------- the assignments
class _Desk:
    def __init__(self):
        self.lock = _lock
        self.io = threading.Lock()      # one writer at a time: two threads would share the same temporary file
        self.items, self.order = {}, []

    def _file(self):
        return _dir() / "assignments.json"

    def load(self):
        """Read what was there before a restart. One that was running stops where it was; its owner continues it."""
        rows = index._read_json(self._file(), [])
        with self.lock:
            self.items, self.order = {}, []
            for a in rows if isinstance(rows, list) else []:
                if not isinstance(a, dict) or not ID_RE.match(str(a.get("id"))) or not isinstance(a.get("parts"), list):
                    continue
                if a.get("state") == "running":
                    a.update(state="stopped", ended=time.time(), stop=False,
                             note="The manager restarted while this ran. Continue picks it up where it was.")
                    for p in a["parts"]:
                        if p.get("state") == "running":
                            p.update(state="waiting", detail="interrupted by a restart", tries=0)
                self.items[a["id"]] = a
                self.order.append(a["id"])

    def _save(self):
        with self.io:           # the newest picture is always the last one written
            with self.lock:
                self.order = self.order[-KEEP:] if len(self.order) > KEEP else self.order
                for gone in [i for i in self.items if i not in self.order]:
                    del self.items[gone]
                snap = json.loads(json.dumps([self.items[i] for i in self.order]))
            try:
                index._write_json(self._file(), snap)
            except OSError as e:
                print(f"assign: could not save the assignments: {e}")

    def _set(self, target, **fields):
        with self.lock:
            target.update(fields)
        self._save()

    def _need(self, aid):
        with self.lock:
            a = self.items.get(str(aid or ""))
        if not a:
            raise Refused("there is no assignment by that id", 404)
        return a

    def running(self):
        with self.lock:
            return sum(1 for a in self.items.values() if a["state"] == "running")

    # ---- what the page is shown
    @staticmethod
    def _show(a):
        out = {k: a.get(k) for k in ("id", "name", "goal", "project", "executor", "by", "state", "note", "started",
                                     "ended", "rounds", "round", "budget", "spent", "hold", "planned_by", "verdict",
                                     "result", "open", "room", "saved", "error", "checks", "space",
                                     "desk_workspace")}
        out["space"] = out["space"] or "workroom"
        out["parts"] = [{k: p.get(k) for k in ("n", "title", "kind", "scope", "after", "round", "state", "task",
                                               "tries", "detail", "started", "ended", "cost", "agent", "summary")}
                        | {"label": KINDS[p["kind"]][0]} for p in a["parts"]]
        out["pending"] = len(a.get("pending") or [])
        out["notes"] = str(_notes(a["id"]))
        return json.loads(json.dumps(out))

    def all(self):
        with self.lock:
            return [self._show(self.items[i]) for i in self.order[::-1]]

    # ---- what the owner does
    def start(self, app, body, ctx):
        d = dispatch.get(app.cfg)
        goal = str(body.get("goal") or "").strip()
        if len(goal) < 12:
            raise Refused("say what you want made or done, in a sentence or more")
        if len(goal) > GOAL_MAX:
            raise Refused(f"that is too long ({len(goal)} characters; the limit is {GOAL_MAX})")
        project = str(body.get("project") or "").strip() or None
        if project and project not in d.projects():
            raise Refused(f"'{project}' is not a project on this PC", 404)
        name = dispatch._one_line(str(body.get("name") or "").strip() or goal, NAME_MAX)
        # "space": where its parts build and test. "workroom" (the default): a sealed copy on this PC. "desk": a folder
        # of its own inside the agents' machine, on its own virtual desktop with its own browser. The desk is given to
        # local models only, so a desk assignment is done by local models.
        space = "desk" if body.get("space") == "desk" else "workroom"
        if space == "desk" and not desk.ready():
            raise Refused("the desk is switched off or not made yet (Agents, Desk), so it cannot build there", 409)
        executor = body.get("executor") if body.get("executor") in dispatch.EXECUTORS else None
        if space == "desk":
            executor = "local"
        a = {"id": "a-" + uuid.uuid4().hex[:6], "name": name, "goal": goal, "project": project,
             "executor": executor, "space": space, "desk_workspace": None, "seeded": False,
             "by": ctx.get("actor", "local"), "route": d._via(ctx), "state": "running", "note": "Planning the parts",
             "started": time.time(), "ended": None, "stop": False, "went": False,
             "rounds": _num(body.get("rounds"), ROUNDS, ROUNDS_MIN, ROUNDS_MAX, whole=True), "round": 1,
             "budget": _num(body.get("budget"), BUDGET, BUDGET_MIN, BUDGET_MAX), "spent": 0.0,
             "hold": bool(body.get("hold")), "planned_by": None, "verdict": None, "result": None, "open": [],
             "pending": [], "checks": [], "room": None, "saved": None, "error": None,
             "parts": [self._part(1, "Break the assignment into parts", "plan", [], "", 0)]}
        with self.lock:
            if sum(1 for x in self.items.values() if x["state"] == "running") >= RUNNING_MAX:
                raise Refused(f"{RUNNING_MAX} assignments are running already; wait for one, or stop one", 409)
            while a["id"] in self.items:
                a["id"] = "a-" + uuid.uuid4().hex[:6]
            if space == "desk":
                a["desk_workspace"] = "assign-" + a["id"]
            self.items[a["id"]] = a
            self.order.append(a["id"])
        audit.log("assign.started", actor=a["by"], assignment=a["id"], name=name, goal=goal, project=project,
                  route=a["route"], rounds=a["rounds"], budget=a["budget"], executor=a["executor"], hold=a["hold"],
                  space=space)
        try:
            _notes(a["id"]).mkdir(parents=True, exist_ok=True)
            (_notes(a["id"]) / "00-assignment.md").write_text(f"# The assignment: {name}\n\n{goal}\n", "utf-8")
        except OSError as e:
            print(f"assign: could not write the assignment's text for {a['id']}: {e}")
        self._save()
        self._go(app, a)
        return self._show(a)

    def _go(self, app, a):
        threading.Thread(target=self._run, args=(app, a), daemon=True, name="assign-run").start()

    def stop(self, app, body, ctx):
        a = self._need(body.get("id"))
        with self.lock:
            if a["state"] == "planned":
                a.update(state="stopped", ended=time.time(), note="Stopped before any work started.")
            elif a["state"] != "running":
                raise Refused("that assignment is not running", 409)
            a["stop"] = True
        audit.log("assign.stop_asked", actor=ctx.get("actor", "local"), assignment=a["id"])
        self._save()
        return self._show(a)

    def go_on(self, app, body, ctx):
        """Continue one that is waiting for the go-ahead, stopped, failed, or was left open at its limit. One left
        open gets one more round; one that reached its spending limit gets the same amount again."""
        a = self._need(body.get("id"))
        with self.lock:
            if a["state"] == "running":
                raise Refused("that assignment is running", 409)
            if a["state"] == "done":
                raise Refused("that assignment is finished", 409)
            if sum(1 for x in self.items.values() if x["state"] == "running") >= RUNNING_MAX:
                raise Refused(f"{RUNNING_MAX} assignments are running already; wait for one, or stop one", 409)
            was = a["state"]
            for p in a["parts"]:
                if p["state"] in ("failed", "stopped", "running"):
                    p.update(state="waiting", tries=0, detail="")
            if was == "open":
                a["rounds"] = max(a["rounds"], a["round"]) + 1
                a["round"] += 1
                self._add_round(a, a.get("pending") or [])
                a["pending"], a["open"] = [], []
            if a["budget"] and a["spent"] >= a["budget"]:
                a["budget"] = round(a["spent"] + _num(body.get("budget"), BUDGET, BUDGET_MIN, BUDGET_MAX), 2)
            a.update(state="running", stop=False, went=True, ended=None, error=None, verdict=None,
                     note="Going on from where it was")
        audit.log("assign.continued", actor=ctx.get("actor", "local"), assignment=a["id"], was=was,
                  rounds=a["rounds"], budget=a["budget"])
        self._save()
        self._go(app, a)
        return self._show(a)

    def remove(self, app, body, ctx):
        a = self._need(body.get("id"))
        with self.lock:
            if a["state"] == "running":
                raise Refused("stop it first", 409)
            self.order.remove(a["id"])
            del self.items[a["id"]]
        folder = _dir() / a["id"]
        if ID_RE.match(a["id"]) and folder.parent == _dir():
            shutil.rmtree(folder, ignore_errors=True)       # its notes: the manager's own files, nothing else
        audit.log("assign.removed", actor=ctx.get("actor", "local"), assignment=a["id"], name=a["name"])
        self._save()
        return {"ok": True}

    def save_out(self, app, body, ctx):
        """Copy a new thing out of its room into a project folder of its own. Asked for by the owner, at the PC or
        over Tailscale; never over a folder that is already there."""
        a = self._need(body.get("id"))
        d = dispatch.get(app.cfg)
        via = d._via(ctx)
        if via not in remote.MACHINE_ROUTES:
            raise Refused("a folder is made on this PC at the PC or over Tailscale, not over "
                          + dispatch.ROUTE_NAMES.get(via, "this route"), 403)
        if ctx.get("remote") and dispatch.RANK[d.settings["remote_max_scope"]] < dispatch.RANK["overwrite"]:
            raise Refused("this phone may not have files written on the PC (Dispatcher, Settings: the most a phone "
                          "may approve). Do it at the PC", 403)
        with self.lock:
            if a["state"] in LIVE:
                raise Refused("it is still being worked on", 409)
            if a.get("saved"):
                raise Refused(f"it was already saved to {a['saved']['path']}", 409)
            in_desk = a.get("space") == "desk" and a.get("desk_workspace") and not a["project"]
            if not in_desk and (a["project"] or not a.get("room")):
                raise Refused("there is no room of its own to copy out of" if not a["project"] else
                              "this was work on a project: its room is copied over the original from the Workroom "
                              "tab, when you say overwrite", 409)
        base = Path((app.cfg.get("containers") or app.cfg["roots"])[0])
        dest = base / workroom._safe_name(body.get("name") or a["name"])
        if dest.exists():
            raise Refused(f"{dest} is already there. Give it another name: nothing is ever written over a folder "
                          "that exists", 409)
        if workroom.inside(dest, workroom.root(app.cfg)) or not workroom.inside(dest, base):
            raise Refused("that is not a place for a project")
        if in_desk:
            # Built inside the desk: its folder there is copied out (never over a folder that exists).
            got = desk.export_workspace(a["desk_workspace"], dest, web=d._web())
            got = got if isinstance(got, dict) else {}
            saved = {"path": str(dest), "at": time.time(), "by": ctx.get("actor", "local"),
                     "files": got.get("files"), "bytes": got.get("bytes"), "from": "desk"}
            audit.log("assign.saved", actor=saved["by"], assignment=a["id"], desk=a["desk_workspace"],
                      path=str(dest), files=saved["files"], bytes=saved["bytes"], route=via)
            self._set(a, saved=saved)
            return self._show(a)
        rooms = d._rooms()
        room = rooms.get(a["room"]["id"])
        if room["state"] != "open" or room.get("assignment") != a["id"] or room.get("source"):
            raise Refused("its room is no longer there", 409)
        with rooms.hold(room["id"], wait=False):
            files = list(workroom._walk(room["work"], set(app.cfg.get("ignore_dirs") or ())))
            if not files:
                raise Refused("the room is empty: nothing was built in it", 409)
            size = 0
            try:
                for rel, e in files:
                    to = dest / rel
                    to.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(e.path, to)
                    size += to.stat().st_size
            except OSError as err:
                raise Refused(f"copying stopped ({err.__class__.__name__}: {dispatch._one_line(err, 160)}); what "
                              f"was copied so far is in {dest}", 500)
        saved = {"path": str(dest), "at": time.time(), "by": ctx.get("actor", "local"), "files": len(files),
                 "bytes": size}
        audit.log("assign.saved", actor=saved["by"], assignment=a["id"], room=room["id"], path=str(dest),
                  files=len(files), bytes=size, route=via)
        self._set(a, saved=saved)
        return self._show(a)

    # ---- the parts
    @staticmethod
    def _part(n, title, kind, after, brief, rnd):
        return {"n": n, "title": title, "kind": kind, "scope": KINDS[kind][1], "after": after, "brief": brief,
                "round": rnd, "state": "waiting", "task": None, "tasks": [], "tries": 0, "detail": "",
                "started": None, "ended": None, "cost": None, "agent": None, "summary": None}

    def _add_round(self, a, parts):
        """Put planned parts on the list, and after them the check of the round. `after` in a planned part counts
        from 1 within that plan. Called with the lock held or before the assignment is shared."""
        base = len(a["parts"])
        room = max(0, PARTS_MAX - base - 1)
        new = [self._part(base + i, p["title"], p["kind"], [base + n for n in p["after"] if n <= room], p["brief"],
                          a["round"]) for i, p in enumerate(parts[:room], 1)]
        a["parts"].extend(new)
        a["parts"].append(self._part(len(a["parts"]) + 1, "Check the result against the assignment", "check",
                                     [p["n"] for p in new], "", a["round"]))

    def _where(self, app, d, a):
        if a.get("space") == "desk" and a.get("desk_workspace"):
            folder = f"/home/agent/spaces/{a['desk_workspace']}"
            return ((f"It is work on the project {a['project']}; a copy of it is in the desk. " if a["project"] else
                     "It is something new. ")
                    + f"It is built and tested inside the desk, the agents' own Linux machine, in the folder "
                    f"{folder} (nothing on this PC is changed). Work there with desk_run and desk_write_file; start "
                    "what you build there (a server on 127.0.0.1:PORT, a program with a window) and try it as its "
                    "user would, with desk_browser and desk_screen. The owner copies it out when it is finished.")
        if a["project"]:
            return (f"It is work on the project {a['project']}, which is at {d.projects().get(a['project'], '?')}. "
                    "Agents that build work on a copy of it in a workroom; the original is not touched.")
        room = a.get("room")
        return ("It is something new. It is built in a room of its own"
                + (f", whose working folder is {room['work']}." if room else
                   ", which the first building agent is given as its working folder."))

    def _note_text(self, a, p, limit):
        try:
            text = (_notes(a["id"]) / f"{p['n']:02d}-{p['kind']}.md").read_text("utf-8", "replace")
        except OSError:
            return p.get("summary") or ""
        body = text.split("\n\n", 1)[-1].strip()
        return body if len(body) <= limit else body[:limit - 1].rstrip() + "…"

    @staticmethod
    def _goal(a, shown):
        if len(a["goal"]) <= shown:
            return a["goal"]
        return (a["goal"][:shown].rstrip() + "…\n(That is the beginning. All of it is in the file "
                + str(_notes(a["id"]) / "00-assignment.md") + ": read it first.)")

    @staticmethod
    def _listed(rows):
        if len(rows) <= LISTED:
            return rows
        return [f"(and {len(rows) - LISTED} parts before these, in the notes)"] + rows[-LISTED:]

    def _brief(self, app, d, a, p):
        kind, label = p["kind"], KINDS[p["kind"]][0]
        where = self._where(app, d, a)
        if kind == "plan":
            return PLAN_BRIEF.format(name=a["name"], goal=self._goal(a, 5000), where=where, limit=PLAN_MAX,
                                     web=" and searches the internet" if d._web() else "")[:dispatch.MAX_TEXT]
        goal = self._goal(a, GOAL_SHOWN)
        others = [q for q in a["parts"] if q["kind"] != "plan" and q is not p]
        words = {"done": "done", "running": "being done now", "waiting": "later", "failed": "failed",
                 "stopped": "not done"}
        if kind == "check":
            rows = [f"{q['n']}. {KINDS[q['kind']][0]}: {q['title'][:60]}" for q in others
                    if q["state"] == "done" and q["kind"] != "check"]
            listing = "\n".join(self._listed(rows)) or "(none)"
            make = lambda earlier: CHECK_BRIEF.format(      # noqa: E731
                name=a["name"], round=p["round"], goal=goal, where=where, listing=listing, earlier=earlier,
                limit=FIX_MAX, run=(", and run it" if p["scope"] == "workroom" or a.get("space") == "desk" else ""))
        else:
            rows = [f"{q['n']}. {KINDS[q['kind']][0]}: {q['title'][:60]} "
                    f"[{'YOURS' if q is p else words.get(q['state'], q['state'])}]"
                    for q in a["parts"] if q["kind"] not in ("plan", "check")]
            listing = "\n".join(self._listed(rows)) or "(only yours)"
            make = lambda earlier: PART_BRIEF.format(       # noqa: E731
                name=a["name"], n=p["n"], label=label, title=p["title"], goal=goal, where=where,
                listing=listing, earlier=earlier, brief=p["brief"], rule=RULES[kind])
        # What earlier parts reported: the parts this one waits for in more words, the rest in fewer, the newest
        # first, as much as the brief has room for. All of each report is in its file.
        done = [q for q in others if q["state"] == "done" and q["kind"] not in ("plan", "check")]
        head = (f"(All of each report is a file in {_notes(a['id'])}, named by the part's number. Read the ones "
                f"your part builds on before you start.)") if done else "(Nothing yet: yours is among the first.)"
        left = dispatch.MAX_TEXT - len(make(head)) - 20
        lines = {}
        for q in sorted(done, key=lambda q: (q["n"] not in p["after"] and kind != "check", -q["n"])):
            text = f"Part {q['n']}, {KINDS[q['kind']][0]} ({q['title']}): " + \
                   dispatch._one_line(self._note_text(a, q, 4000), 900 if q["n"] in p["after"] or kind == "check" else 350)
            if len(text) + 1 > left:
                continue
            lines[q["n"]] = text
            left -= len(text) + 1
        return make("\n".join([head] + [lines[n] for n in sorted(lines)]))[:dispatch.MAX_TEXT]

    def _send(self, app, d, a, p):
        """File one part as a dispatcher job. Raises Refused when the dispatcher will not take it."""
        if p["kind"] == "check":
            p["scope"] = "workroom" if a.get("room") else "read"
        in_desk = a.get("space") == "desk" and a.get("desk_workspace")
        # A desk part works inside the desk's folder: it needs no room on this PC, so it reads only here.
        scope = "read" if in_desk else p["scope"]
        task = d.submit(self._brief(app, d, a, p), actor=a["by"], executor=a["executor"], project=a["project"],
                        scope=scope, route=a["route"], direct=True, func=FUNCS[p["kind"]],
                        deep=KINDS[p["kind"]][2], assignment={"id": a["id"], "name": a["name"]},
                        desk_workspace=a["desk_workspace"] if in_desk else None)
        with self.lock:
            p.update(state="running", task=task["id"], tries=p["tries"] + 1, started=p["started"] or time.time(),
                     ended=None, detail="waiting for an agent")
            p["tasks"].append(task["id"])
            p.pop("first", None)
        self._save()

    def _spend(self, a, p, cost):
        if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost > 0:
            with self.lock:
                p["cost"] = round((p["cost"] or 0) + cost, 4)
                a["spent"] = round(a["spent"] + cost, 4)

    def _watch(self, app, d, a, p):
        """Look at a running part's job. -> None, or (state, why) when the assignment cannot go on past it."""
        with d.lock:
            t = d.tasks.get(p["task"] or "")
            if t is not None:
                state, status, result = t["state"], t["status"], t.get("result")
                plan, cost, room = dict(t.get("plan") or {}), t.get("cost_usd"), t.get("room")
                unrun = bool(t.get("unrun"))
                after = t.get("raised_to") if state == "done" and not p.get("first") else None
                after = after if after and after in d.tasks else None
        if t is None:
            return self._failed(app, d, a, p, "its job is no longer on the dispatcher's list")
        agent = (f"{dispatch.LABELS.get(plan.get('executor'), plan.get('executor'))} ({plan.get('model')})"
                 if plan.get("executor") else None)
        if after:       # its agent said the access was too small: the job filed again is the one to wait for
            self._spend(a, p, cost)
            with self.lock:
                p["first"] = {"task": p["task"], "result": str(result or "")[:20000], "agent": agent, "room": room}
                p["task"] = after
                p["tasks"].append(after)
                p["detail"] = "its agent asked for more access"
            self._save()
            return None
        if state in ENDED and state != "done" and p.get("first") and not a["stop"]:
            # more access was not given, or that run failed: what the first run reported is what there is
            self._spend(a, p, cost)
            first = p["first"]
            with self.lock:
                p["task"] = first["task"]
            return self._done(app, d, a, p, first["result"], first["agent"], None, first.get("room"),
                              "done with the access it had; more was not given")
        if state == "done" and p["scope"] == "workroom" and plan.get("scope") == "read" and a.get("space") != "desk":
            # the dispatcher could not give this agent a room (a local model without tools): nothing was built
            self._spend(a, p, cost)
            return self._failed(app, d, a, p, "its agent was given no room to work in ("
                                + dispatch._one_line(plan.get("reason") or "no reason given", 160) + ")")
        if state == "done" and unrun and p["kind"] not in ("plan", "check"):
            # a local model that wrote a command out as text (at the end of its reply, or before a report that
            # says it was done) and never made it. (A plan or a check that cannot be read has its own way out.)
            self._spend(a, p, cost)
            return self._failed(app, d, a, p, "its agent only wrote a command out as text, so that step never ran")
        if state == "done":
            return self._done(app, d, a, p, result, agent, cost, room, "done")
        if state in ENDED:
            self._spend(a, p, cost)
            if state == "failed" and not a["stop"]:
                return self._failed(app, d, a, p, dispatch._one_line(status, 200))
            why = "you said no to it" if state == "denied" else "its job was stopped" if state == "cancelled" \
                else dispatch._one_line(status, 160)
            self._set(p, state="stopped", ended=time.time(), detail=why)
            return None if a["stop"] else ("stopped", f"Part {p['n']} ({p['title']}) was not done: {why}.")
        line = dispatch._one_line(status, 160)
        if line != p["detail"]:
            self._set(p, detail=line)
        return None

    def _failed(self, app, d, a, p, why):
        if p["tries"] < TRIES and not a["stop"]:
            try:
                self._send(app, d, a, p)
                self._set(p, detail=f"failed once ({dispatch._one_line(why, 100)}); sent again")
                return None
            except Refused as e:
                why = f"{why}; and it could not be sent again ({e})"
        self._set(p, state="failed", ended=time.time(), detail=dispatch._one_line(why, 240))
        return "failed", f"Part {p['n']} ({p['title']}) failed: {dispatch._one_line(why, 240)}"

    def _done(self, app, d, a, p, result, agent, cost, room, detail):
        text = str(result or "").strip()
        self._spend(a, p, cost)
        try:
            _notes(a["id"]).mkdir(parents=True, exist_ok=True)
            (_notes(a["id"]) / f"{p['n']:02d}-{p['kind']}.md").write_text(
                f"# Part {p['n']}, {KINDS[p['kind']][0]}: {p['title']}\n"
                f"(assignment \"{a['name']}\"; by {agent or 'an agent'}; job {p['task']})\n\n{text or '(no report)'}\n",
                "utf-8")
        except OSError as e:
            print(f"assign: could not write a note for {a['id']} part {p['n']}: {e}")
        with self.lock:
            p.update(state="done", ended=time.time(), agent=agent, detail=detail,
                     summary=dispatch._one_line(text, 300) or "(no report)")
            if isinstance(room, dict) and room.get("id") and room.get("work"):
                a["room"] = {"id": room["id"], "name": room.get("name"), "work": room["work"]}
        self._save()
        if p["kind"] == "plan":
            return self._planned(app, d, a, p, text)
        if p["kind"] == "check":
            return self._checked(app, d, a, p, text)
        return None

    def _planned(self, app, d, a, p, text):
        parts = parse_plan(text)
        by = "the planner"
        if not parts and p["tries"] < TRIES and not a["stop"]:
            try:
                self._send(app, d, a, p)
                self._set(p, detail="its answer could not be read as parts; asked again")
                return None
            except Refused:
                pass
        if not parts:
            parts = [{"title": t, "kind": k, "after": [i] if i else [], "brief": b}
                     for i, (t, k, b) in enumerate(STANDARD)]
            by = "the standard plan (the planner's answer could not be read as parts)"
        with self.lock:
            a["planned_by"] = by
            self._add_round(a, parts)
            hold = a["hold"] and not a["went"]
            a["note"] = (f"The plan has {len(parts)} parts. It waits for your go-ahead." if hold else
                         f"Working: {len(parts)} parts, then a check")
            if hold:
                a["state"] = "planned"
        audit.log("assign.planned", actor=a["by"], assignment=a["id"], by=by,
                  parts=[f"{q['kind']}: {q['title']}" for q in parts], task=p["task"])
        self._save()
        return None

    def _checked(self, app, d, a, p, text):
        got = parse_check(text)
        if got["verdict"] == "unclear" and p["tries"] < TRIES and not a["stop"]:
            try:
                self._send(app, d, a, p)
                self._set(p, detail="it gave no verdict; asked again")
                return None
            except Refused:
                pass
        with self.lock:
            a["checks"].append({"round": p["round"], "task": p["task"], "verdict": got["verdict"], "at": time.time(),
                                "summary": dispatch._one_line(got["summary"], 600),
                                "more": [q["title"] for q in got["parts"]]})
            a["verdict"] = got["verdict"]
            a["result"] = got["summary"] or a.get("result")
            p["detail"] = {"complete": "complete", "not complete": f"not complete: {len(got['parts'])} more to do",
                           "unclear": "it gave no clear verdict"}[got["verdict"]]
            if got["verdict"] == "complete":
                a["open"], a["pending"] = [], []
            elif got["verdict"] == "not complete" and a["round"] < a["rounds"] \
                    and len(a["parts"]) + 2 <= PARTS_MAX:
                a["round"] += 1
                self._add_round(a, got["parts"])
                a["note"] = f"Round {a['round']} of {a['rounds']}: fixing what the check found"
            else:
                a["pending"] = got["parts"]
                a["open"] = [q["title"] for q in got["parts"]] or ["The check gave no clear verdict: read its report"]
        audit.log("assign.checked", actor=a["by"], assignment=a["id"], round=p["round"], verdict=got["verdict"],
                  more=[q["title"] for q in got["parts"]], task=p["task"])
        self._save()
        return None

    def _ready(self, app, d, a):
        """Start every part whose turn it is. -> None, or (state, why) when nothing more may be started."""
        with self.lock:
            parts = list(a["parts"])
        running = [p for p in parts if p["state"] == "running"]
        room_busy = any(p["scope"] == "workroom" or p["kind"] == "check" for p in running)
        done = {p["n"] for p in parts if p["state"] == "done"}
        for p in parts:
            if p["state"] != "waiting" or not set(p["after"]) <= done:
                continue
            if len(running) >= SIDE:
                break
            if p["scope"] == "workroom" or p["kind"] == "check":
                if room_busy:
                    continue
                room_busy = True
            if a["budget"] and a["spent"] >= a["budget"]:
                return "stopped", (f"It reached its spending limit of ${a['budget']:.2f} (${a['spent']:.2f} spent). "
                                   "Continue gives it the same amount again.")
            try:
                self._send(app, d, a, p)
            except Refused as e:
                self._set(p, state="failed", ended=time.time(), detail=str(e))
                return "failed", f"Part {p['n']} ({p['title']}) could not be sent: {e}"
            running.append(p)
        return None

    def _run(self, app, a, wait=1.0):
        d = dispatch.get(app.cfg)
        halt = None             # (state, why): nothing new is started, and what runs is waited for
        try:
            if a.get("space") == "desk" and a.get("desk_workspace") and not a.get("seeded"):
                self._set(a, note="Making its folder in the desk")
                try:
                    src = d.projects().get(a["project"]) if a["project"] else None
                    desk.seed_workspace(a["desk_workspace"], source_dir=src, web=d._web())
                    self._set(a, seeded=True, note="Planning the parts")
                except Exception as e:
                    halt = ("failed", f"its folder in the desk could not be made: {dispatch._one_line(e, 200)}")
                    return
            while True:
                if a["stop"] and not halt:
                    halt = ("stopped", "Stopped. Continue picks it up where it was.")
                    for p in [p for p in a["parts"] if p["state"] == "running" and p["task"]]:
                        try:
                            d.cancel(p["task"], {"actor": a["by"], "route": a["route"]})
                        except Refused:
                            pass        # it ended by itself in the meantime
                for p in [p for p in a["parts"] if p["state"] == "running"]:
                    got = self._watch(app, d, a, p)
                    halt = halt or got
                if a["state"] != "running":         # the plan waits for the owner's go-ahead
                    return
                running = [p for p in a["parts"] if p["state"] == "running"]
                if halt:
                    if not running:
                        break
                elif not running and not any(p["state"] == "waiting" for p in a["parts"]):
                    break
                else:
                    halt = self._ready(app, d, a)
                    if halt:
                        continue
                    line = self._line(a)
                    if line != a["note"]:
                        self._set(a, note=line)
                time.sleep(wait)
        except Exception as e:      # one assignment must never take the manager's thread down unseen
            halt = ("failed", f"{e.__class__.__name__}: {dispatch._one_line(e, 200)}")
        finally:
            if a["state"] == "running":
                if halt:
                    state, note = halt
                elif a["verdict"] == "complete":
                    state, note = "done", "Finished: the check found it complete."
                else:
                    state = "open"
                    note = (f"Checked {len(a['checks'])} time(s) and it is not complete yet. Continue gives it "
                            "another round." if a["verdict"] == "not complete" else
                            "The parts are done, but the check gave no clear verdict. Read its report, or continue "
                            "to have it checked again.")
                self._set(a, state=state, note=note, ended=time.time(), error=note if state == "failed" else None)
                audit.log("assign.finished", actor=a["by"], assignment=a["id"], state=state, note=note,
                          parts=len(a["parts"]), checks=len(a["checks"]), spent=a["spent"],
                          room=(a.get("room") or {}).get("id"))

    @staticmethod
    def _line(a):
        running = [p for p in a["parts"] if p["state"] == "running"]
        if not running:
            return a["note"]
        if any(p["kind"] == "plan" for p in running):
            return "Planning the parts"
        if any(p["kind"] == "check" for p in running):
            return f"Checking the result (check {a['round']} of at most {a['rounds']})"
        todo = [p for p in a["parts"] if p["kind"] not in ("plan", "check")]
        return (f"Working on part {', '.join(str(p['n']) for p in running)}: "
                f"{sum(1 for p in todo if p['state'] == 'done')} of {len(todo)} done"
                + (f" (round {a['round']})" if a["round"] > 1 else ""))


_desk = _Desk()


# ---------------------------------------------------------------- what crew.py hands on
def view(app, ctx):
    d = dispatch.get(app.cfg)
    route = _route(ctx)
    return {"items": _desk.all(), "route": route, "can_save": route in remote.MACHINE_ROUTES,
            "level": d.settings["level"], "web": d._web(), "projects": sorted(d.projects()),
            "kinds": {k: {"label": v[0], "scope": v[1]} for k, v in KINDS.items()},
            "limits": {"goal": GOAL_MAX, "name": NAME_MAX, "rounds": [ROUNDS_MIN, ROUNDS_MAX, ROUNDS],
                       "budget": [BUDGET_MIN, BUDGET_MAX, BUDGET], "running": RUNNING_MAX},
            "save_to": str(Path((app.cfg.get("containers") or app.cfg["roots"])[0])), "desk_ready": desk.ready()}


def live():
    """What the overview shows: the ones being worked on, in a line each."""
    with _lock:
        return [{"id": a["id"], "name": a["name"], "state": a["state"], "note": a["note"], "started": a["started"]}
                for a in _desk.items.values() if a["state"] in LIVE]


def routes(wrap):
    return {
        ("GET", "/api/crew/assign"): wrap(lambda app, p, ctx: view(app, ctx)),
        ("POST", "/api/crew/assign/start"): wrap(lambda app, p, ctx: _desk.start(app, p, ctx)),
        ("POST", "/api/crew/assign/stop"): wrap(lambda app, p, ctx: _desk.stop(app, p, ctx)),
        ("POST", "/api/crew/assign/continue"): wrap(lambda app, p, ctx: _desk.go_on(app, p, ctx)),
        ("POST", "/api/crew/assign/remove"): wrap(lambda app, p, ctx: _desk.remove(app, p, ctx)),
        ("POST", "/api/crew/assign/save"): wrap(lambda app, p, ctx: _desk.save_out(app, p, ctx)),
    }


def start(app):
    _desk.load()
    _desk._save()
