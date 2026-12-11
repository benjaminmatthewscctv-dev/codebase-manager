"""Practice: the manager sets its local agents small jobs whose results a program can check, and keeps the score.

This is the bench (docs/agent-practice-loop-plan.md, stage 1). It measures; it teaches nothing yet.

  jobs      practice_bank.py: build a small program, fix a planted fault, write tests, find the faulty line; and
            research questions with accepted answers, read from data/practice/research.json when that file is there
  a session the owner starts one for a number of minutes, at the PC or over Tailscale. Research is practised
            only when the owner ticks it, and then at most one question a minute: it reaches the internet. One job at a time is filed
            with dispatch.submit as a brief the manager wrote itself, for a local model, in a room of its own that
            holds the job's starting files. It passes the same gate as any job: at control level 0 it would wait for
            the owner, so practice does not run there
  the check when the agent has ended, the job's own check decides pass or fail, never the agent's report of its
            work: hidden tests are put in the room and run there sealed (the same launcher an agent's commands go
            through), or the last line of the report is compared with the accepted answer. What an agent wrote is
            run sealed or not at all. The room is discarded afterwards
  the score every attempt is a line in data/practice/attempts.jsonl; the Agents page shows pass rates by model and
            kind of job

Practice gives way to real work: while a job of the owner's or an assignment is running nothing is started, and a
practice job that is running is cancelled and not counted. Nothing here uses Claude or Gemini, asks for control of
the PC, or changes a project.
"""
import base64
import json
import re
import shutil
import string
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from . import assign, audit, config, dispatch, index, localagent, practice_bank, remote, workroom
from .workroom import Refused

ID_RE = re.compile(r"^p-[0-9a-f]{6}$")
# key: (what the page calls it, the access its agent is given)
KINDS = {"build": ("Build", "workroom"), "fix": ("Fix", "workroom"), "test": ("Write tests", "workroom"),
         "review": ("Review", "read"), "research": ("Research", "read")}
FUNCS = {k: {"key": "practice." + k, "label": "Practice: " + v[0].lower()} for k, v in KINDS.items()}
MINUTES, MINUTES_MIN, MINUTES_MAX = 60, 5, 240
ATTEMPT_S = 600             # a practice job that runs longer is cancelled and counts as failed
CHECK_S = 120               # one run of a check
VOIDS = 3                   # attempts in a row that could not be run at all: the session stops
RESEARCH_GAP_S = 60         # between two research questions, which search the internet
RESEARCH_WAIT = "Waiting a minute before the next research question"
RECENT = 40
ENDED = ("done", "failed", "cancelled", "denied")
PEEKS = ("practice_bank", "test_practice", "test_harness")


def peeked(task_id):
    """Whether a practice run opened or searched the files that hold the practice jobs and their answers."""
    if not task_id:
        return False
    try:
        with open(dispatch._tasks_dir() / f"{task_id}.stream.jsonl", encoding="utf-8") as f:
            return any(any(p in line for p in PEEKS) for line in f)
    except OSError:
        return False
RESEARCH_BRIEF = """Find the answer to this question. Search the internet, and read a page before you rely on it.

Question: {question}

End your report with one line of exactly this form, the answer in a few words and nothing else:
ANSWER: <answer>"""

_lock = threading.RLock()


def _dir():
    return config.DATA / "practice"


# ---------------------------------------------------------------- the checks
def _tail(text, limit=240):
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    return dispatch._one_line(" | ".join(lines[-4:]), limit)


def normal(text):
    """An answer as it is compared: lower case, no punctuation, no a/an/the."""
    s = "".join(ch for ch in str(text).lower() if ch not in string.punctuation)
    return " ".join(re.sub(r"\b(a|an|the)\b", " ", s).split())


def _last(report, word):
    found = re.findall(r"^[\s>*_`#-]*" + word + r"[*_`]*\s*[:：][*_`\s]*(.+?)[*_`\s]*$", str(report or ""), flags=re.M | re.I)
    return found[-1].strip() if found else None


def check(job, work, report, run):
    """Whether one attempt at a job passed. -> (passed, why in a line)
    `run(args, cwd)` runs Python with those arguments in that folder -> (exit code, what it printed)."""
    c = job["check"]
    if c["type"] == "line":
        said = _last(report, "LINE")
        m = re.match(r"\D{0,6}(\d+)", said or "")
        if not m:
            return False, "the report does not end with LINE: and a number"
        return int(m.group(1)) in c["lines"], f"it named line {m.group(1)}"
    if c["type"] == "answer":
        said = _last(report, "ANSWER")
        if said is None:
            return False, "the report does not end with ANSWER:"
        ok = normal(said) in {normal(a) for a in c["answers"]} - {""}
        return ok, dispatch._one_line(f"it answered {said!r}" + ("" if ok else f"; accepted: {c['answers'][0]!r}"), 240)
    work = Path(work)
    shutil.rmtree(work / "__pycache__", ignore_errors=True)
    if c["type"] == "tests":
        try:
            for name, text in c["files"].items():
                (work / name).write_text(text, "utf-8", newline="")
            code, out = run(["-B", "-m", "unittest", c["module"]], work)
        finally:
            for name in c["files"]:
                (work / name).unlink(missing_ok=True)
        return code == 0, ("the hidden tests pass" if code == 0 else "the hidden tests fail: " + _tail(out, 180))
    if c["type"] == "mutants":
        target, given = work / c["target"], job["files"][c["target"]]
        if not list(work.glob("test*.py")):
            return False, "no test file was written (test*.py)"
        args = ["-B", "-m", "unittest", "discover", "-p", "test*.py"]
        try:
            target.write_text(given, "utf-8", newline="")
            code, out = run(args, work)
            ran = re.search(r"^Ran (\d+) test", out, flags=re.M)
            if code != 0 or not ran or int(ran.group(1)) < 1:
                return False, "its tests do not pass against the file as it was given: " + _tail(out, 150)
            missed = []
            for i, text in enumerate(c["mutants"], 1):
                target.write_text(text, "utf-8", newline="")
                if run(args, work)[0] == 0:
                    missed.append(i)
        finally:
            target.write_text(given, "utf-8", newline="")
        n = len(c["mutants"])
        return not missed, f"its tests caught {n - len(missed)} of {n} faulty copies"
    return False, f"this job has a check of a kind that is not known ({c['type']})"


def _q(arg):
    return "'" + str(arg).replace("'", "''") + "'"


def sealed_runner(cfg, room_dir):
    """Python run sealed in a room, through the launcher an agent's own commands go through."""
    def run(args, cwd):
        command = "& " + " ".join(_q(a) for a in [sys.executable, *args])
        argv = [sys.executable, workroom.CBM, "room", "exec", "--dir", str(room_dir),
                "--memory-mb", str(int(workroom.opt(cfg, "workroom_memory_mb"))),
                "--processes", str(int(workroom.opt(cfg, "workroom_processes"))), "--timeout", str(CHECK_S),
                "--b64", base64.b64encode(command.encode("utf-8")).decode()]
        try:
            p = subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=CHECK_S + 60, stdin=subprocess.DEVNULL,
                               creationflags=localagent._no_window())
        except subprocess.TimeoutExpired:
            return 124, f"the check ran past its {CHECK_S} s limit"
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    return run


# ---------------------------------------------------------------- the desk
def _num(v, default, low, high):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
        return default
    return int(v)


class _Desk:
    def __init__(self):
        self.lock = _lock
        self.io = threading.Lock()
        self.attempts, self.session, self.research = [], None, []
        self.run_check = None       # the tests put a plain runner here; otherwise checks run sealed
        self.wait = 1.0             # seconds between two looks at a running job

    # ---- what is kept
    def load(self):
        rows = []
        try:
            with open(_dir() / "attempts.jsonl", encoding="utf-8") as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(r, dict) and r.get("job") and r.get("outcome") in ("pass", "fail", "void"):
                        rows.append(r)
        except OSError:
            pass
        s = index._read_json(_dir() / "session.json", None)
        if isinstance(s, dict) and s.get("state") == "running":
            s.update(state="stopped", ended=time.time(), now=None, stop=False,
                     note="The manager restarted while this ran.")
        found = []
        for q in index._read_json(_dir() / "research.json", []) or []:
            if isinstance(q, dict) and isinstance(q.get("question"), str) and isinstance(q.get("answers"), list) \
                    and q["answers"] and re.match(r"^[A-Za-z0-9_.-]{1,60}$", str(q.get("id") or "")):
                found.append({"id": "research-" + str(q["id"]), "kind": "research",
                              "title": dispatch._one_line(q["question"], 70), "files": {},
                              "brief": RESEARCH_BRIEF.format(question=q["question"].strip()[:1000]),
                              "check": {"type": "answer", "answers": [str(a) for a in q["answers"]][:20]}})
        with self.lock:
            self.attempts, self.session, self.research = rows, s if isinstance(s, dict) else None, found

    def jobs(self):
        return practice_bank.JOBS + self.research

    def _save(self):
        with self.io:
            with self.lock:
                snap = json.loads(json.dumps(self.session))
            try:
                _dir().mkdir(parents=True, exist_ok=True)
                index._write_json(_dir() / "session.json", snap)
            except OSError as e:
                print(f"practice: could not save the session: {e}")

    def _set(self, s, **fields):
        with self.lock:
            s.update(fields)
        self._save()

    def _record(self, row):
        with self.lock:
            self.attempts.append(row)
        with self.io:
            try:
                _dir().mkdir(parents=True, exist_ok=True)
                with open(_dir() / "attempts.jsonl", "a", encoding="utf-8", newline="") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except OSError as e:
                print(f"practice: could not write an attempt down: {e}")

    # ---- what the page is shown
    def view(self, app, ctx):
        d = dispatch.get(app.cfg)
        route = ctx.get("route") or (None if ctx.get("remote") else "local")
        with self.lock:
            rows = [r for r in self.attempts if r["outcome"] != "void"]
            recent = [dict(r) for r in self.attempts[-RECENT:][::-1]]
            session = json.loads(json.dumps(self.session))
        models, per_job = {}, {}
        for r in rows:
            m = models.setdefault(r.get("model") or "?", {"kinds": {}, "all": [0, 0], "seconds": 0})
            for cell in (m["kinds"].setdefault(r["kind"], [0, 0]), m["all"],
                         per_job.setdefault(r["job"], {}).setdefault(r.get("model") or "?", [0, 0])):
                cell[0] += r["outcome"] == "pass"
                cell[1] += 1
            m["seconds"] += r.get("seconds") or 0
        table = [{"model": name, "kinds": m["kinds"], "all": m["all"],
                  "seconds": round(m["seconds"] / max(1, m["all"][1]))}
                 for name, m in sorted(models.items(), key=lambda x: -x[1]["all"][1])]
        jobs = self.jobs()
        try:
            installed = dispatch._ollama_models(app.cfg)
        except Exception:
            installed = []
        return {"session": session, "running": bool(session and session["state"] == "running"), "table": table,
                "jobs": [{"id": j["id"], "kind": j["kind"], "title": j["title"], "by_model": per_job.get(j["id"], {})}
                         for j in jobs],
                "recent": recent, "attempts": len(rows),
                "kinds": {k: {"label": v[0], "scope": v[1], "jobs": sum(1 for j in jobs if j["kind"] == k)}
                          for k, v in KINDS.items()},
                "models": installed, "level": d.settings["level"], "web": d._web(), "route": route,
                "can_start": route in remote.MACHINE_ROUTES,
                "limits": {"minutes": [MINUTES_MIN, MINUTES_MAX, MINUTES], "attempt_s": ATTEMPT_S,
                           "research_gap_s": RESEARCH_GAP_S}}

    # ---- what the owner does
    def start(self, app, body, ctx):
        d = dispatch.get(app.cfg)
        via = d._via(ctx)
        if via not in remote.MACHINE_ROUTES:
            raise Refused("Practice is started at the PC or over Tailscale, not over "
                          + dispatch.ROUTE_NAMES.get(via, "this route") + ".", 403)
        if d.settings["level"] < 1:
            raise Refused("At control level 0 every job in the workroom waits for you, so practice does not run. "
                          "It runs at level 1 and above.", 409)
        model = str(body.get("model") or "").strip() or None
        if model:
            try:
                installed = dispatch._ollama_models(app.cfg)
            except Exception:
                installed = []
            if not dispatch.MODEL_RE.match(model) or model not in installed:
                raise Refused(f"'{model}' is not a local model that is installed", 404)
        # research searches the internet, so it is practised only when it is asked for by name
        kinds = [k for k in KINDS if k in (body.get("kinds") or [])] or [k for k in KINDS if k != "research"]
        if not any(j["kind"] in kinds and (j["kind"] != "research" or d._web()) for j in self.jobs()):
            raise Refused("there is no practice job of that kind to run"
                          + (" (research needs the internet switched on)" if "research" in kinds else ""), 409)
        now = time.time()
        minutes = _num(body.get("minutes"), MINUTES, MINUTES_MIN, MINUTES_MAX)
        s = {"id": "s-" + uuid.uuid4().hex[:6], "state": "running", "by": ctx.get("actor", "local"), "route": via,
             "model": model, "kinds": kinds, "minutes": minutes, "started": now, "deadline": now + minutes * 60,
             "ended": None, "stop": False, "note": "Starting", "done": 0, "passed": 0, "void": 0, "now": None}
        with self.lock:
            if self.session and self.session["state"] == "running":
                raise Refused("a practice session is running already; stop it first", 409)
            from . import harness       # it builds on this module, so it is not imported at the top
            if type(self) is _Desk and harness.live():
                raise Refused("a harness session is running; stop it first", 409)
            self.session = s
        audit.log("practice.started", actor=s["by"], session=s["id"], model=model, kinds=kinds, minutes=minutes,
                  route=via)
        self._save()
        threading.Thread(target=self._run, args=(app, s, self.wait), daemon=True, name="practice-run").start()
        return self.view(app, ctx)

    def stop(self, app, body, ctx):
        with self.lock:
            s = self.session
            if not s or s["state"] != "running":
                raise Refused("no practice session is running", 409)
            s["stop"] = True
        audit.log("practice.stop_asked", actor=ctx.get("actor", "local"), session=s["id"])
        self._save()
        return self.view(app, ctx)

    # ---- a session
    @staticmethod
    def _real_work(d):
        """What of the owner's is running now, in words, or None. Practice waits for it."""
        with d.lock:
            for t in d.tasks.values():
                if t["state"] in dispatch.LIVE and not (t.get("_req") or {}).get("practice"):
                    return "a job of yours is running"
        if any(a["state"] == "running" for a in assign.live()):
            return "an assignment is running"
        return None

    def _next(self, d, s):
        """The kind of job tried least in sessions like this one, and of that kind the job tried least: so every
        kind gets as many attempts however many jobs it has. A research question is only due RESEARCH_GAP_S after
        the last one, so the search engines are not asked dozens of times in a few minutes.
        -> a job, None when there is none, or "wait" when only a research question is left and it is not due."""
        with self.lock:
            by_job, by_kind, last_research = {}, {}, 0
            for r in self.attempts:
                if r["kind"] == "research":
                    last_research = max(last_research, r["at"])
                if r["outcome"] != "void" and r.get("asked") == s["model"]:
                    by_job[r["job"]] = by_job.get(r["job"], 0) + 1
                    by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
        web, ranked, held = d._web(), [], False
        for i, j in enumerate(self.jobs()):
            kind = j["kind"]
            if kind not in s["kinds"] or (kind == "research" and not web):
                continue
            if kind == "research" and time.time() - last_research < RESEARCH_GAP_S:
                held = True
                continue
            ranked.append((by_kind.get(kind, 0), list(KINDS).index(kind), by_job.get(j["id"], 0), i, j))
        return min(ranked, key=lambda x: x[:4])[4] if ranked else "wait" if held else None

    def _run(self, app, s, wait=1.0):
        d = dispatch.get(app.cfg)
        state, why, voids = "done", None, 0
        try:
            while why is None:
                if s["stop"]:
                    state, why = "stopped", "Stopped."
                elif time.time() >= s["deadline"]:
                    why = f"Its {s['minutes']} minutes are used up."
                elif d.settings["level"] < 1:
                    state, why = "stopped", "The control level was set to 0, where practice does not run."
                else:
                    busy = self._real_work(d)
                    if busy:
                        if s["note"] != "Waiting: " + busy:
                            self._set(s, note="Waiting: " + busy, now=None)
                        time.sleep(wait)
                        continue
                    job = self._next(d, s)
                    if job == "wait":
                        if s["note"] != RESEARCH_WAIT:
                            self._set(s, note=RESEARCH_WAIT, now=None)
                        time.sleep(wait)
                        continue
                    if not job:
                        why = "There is no practice job left that can be run."
                        break
                    outcome, halt = self._attempt(app, d, s, job, wait)
                    voids = voids + 1 if outcome == "void" and not halt and not self._real_work(d) else 0
                    if halt:
                        state, why = "stopped", halt
                    elif voids >= VOIDS and not s["stop"]:
                        state, why = "failed", f"{VOIDS} practice jobs in a row could not be run at all."
        except Exception as e:      # a session must never take the manager's thread down unseen
            state, why = "failed", f"{e.__class__.__name__}: {dispatch._one_line(e, 200)}"
        finally:
            self._set(s, state=state, note=why or "Ended.", ended=time.time(), now=None)
            audit.log("practice.finished", actor=s["by"], session=s["id"], state=state, note=why, done=s["done"],
                      passed=s["passed"], void=s["void"])

    def _attempt(self, app, d, s, job, wait, brief=None):
        """One job, once: a room with its files, a dispatcher job, the check. -> (outcome, why the session must
        stop or None). `brief` is the job as it is put to the agent when that is more than the job's own words
        (harness.py adds working notes to try); a session may name another executor than a local model."""
        pid, kind = "p-" + uuid.uuid4().hex[:6], job["kind"]
        scope, rooms, room, task, t0 = KINDS[kind][1], d._rooms(), None, None, time.time()
        row = {"id": pid, "session": s["id"], "at": t0, "job": job["id"], "kind": kind, "title": job["title"],
               "asked": s["model"], "model": None, "outcome": "void", "why": "", "seconds": 0, "task": None,
               "unrun": False, "no_change": False}
        halt = None
        try:
            if scope == "workroom":
                room, _ = rooms.open("practice-" + job["id"], None, actor=s["by"], assignment=pid)
                for name, text in job["files"].items():
                    Path(room["work"], name).write_text(text, "utf-8", newline="")
            task = d.submit(brief or job["brief"], actor=s["by"], executor=s.get("executor") or "local",
                            model=s["model"], scope=scope,
                            route=s["route"], direct=True, func=FUNCS[kind],
                            practice={"id": pid, "name": "practice-" + job["id"]})
            row["task"] = task["id"]
            self._set(s, note=f"Practising: {job['title']}",
                      now={"job": job["id"], "title": job["title"], "kind": kind, "task": task["id"], "since": t0})
            got = self._watch(d, s, task["id"], t0, wait)
            row.update(model=got.get("model"), unrun=bool(got.get("unrun")), seconds=got.get("seconds") or 0,
                       no_change=bool(got.get("no_change")))
            halt = got.get("halt")
            if got["state"] != "done":
                row.update(outcome=got["outcome"], why=got["why"])
            elif scope == "workroom" and got.get("scope") != "workroom":
                row.update(outcome="fail", why="its agent was given no room to work in ("
                           + dispatch._one_line(got.get("reason") or "no reason given", 140) + ")")
            else:
                if scope == "workroom" and not self.run_check:
                    if not (room.get("sealed") and rooms.seal().get("ok")):
                        row["why"] = "commands cannot be sealed on this PC, so the result could not be checked safely"
                        return "void", "Practice stopped: " + row["why"] + "."
                run = self.run_check or (sealed_runner(app.cfg, room["dir"]) if room else None)
                passed, why = check(job, room["work"] if room else None, got.get("result"), run)
                if passed and peeked(task["id"]):
                    passed, why = False, "it looked the practice job up in the manager's own files"
                row.update(outcome="pass" if passed else "fail", why=why)
        except Refused as e:
            row["why"] = f"it could not be filed: {e}"
        except Exception as e:
            row["why"] = f"{e.__class__.__name__}: {dispatch._one_line(e, 160)}"
        finally:
            row.update(why=dispatch._one_line(row["why"], 240), seconds=round(row["seconds"] or time.time() - t0))
            self._record(row)
            with self.lock:
                s["done"] += row["outcome"] != "void"
                s["passed"] += row["outcome"] == "pass"
                s["void"] += row["outcome"] == "void"
                s["now"] = None
            self._save()
            audit.log("practice.attempt", row["task"], actor=s["by"], session=s["id"], attempt=pid, job=job["id"],
                      model=row["model"], outcome=row["outcome"], why=row["why"], seconds=row["seconds"])
            if room:
                self._discard(rooms, room["id"])
        return row["outcome"], halt

    def _watch(self, d, s, tid, t0, wait):
        """Wait for a practice job to end. -> what is known of it, with "state" and, when it is not done, the
        "outcome" and "why" of the attempt."""
        def cancel():
            try:
                d.cancel(tid, {"actor": s["by"], "route": s["route"]})
            except Refused:
                pass        # it ended by itself in the meantime
        while True:
            with d.lock:
                t = d.tasks.get(tid)
                if t is not None:
                    plan = dict(t.get("plan") or {})
                    got = {"state": t["state"], "result": t.get("result"), "model": plan.get("model"),
                           "scope": plan.get("scope"), "reason": plan.get("reason"), "unrun": t.get("unrun"),
                           "no_change": t.get("no_change"),
                           "seconds": (t.get("ended") or time.time()) - (t.get("started") or t0),
                           "status": t.get("status")}
            if t is None:
                return {"state": "gone", "outcome": "void", "why": "its job is no longer on the dispatcher's list"}
            if got["state"] == "done":
                return got
            if got["state"] == "failed":
                return {**got, "outcome": "fail", "why": "its job failed: " + dispatch._one_line(got["status"], 160)}
            if got["state"] in ENDED:
                return {**got, "outcome": "void", "why": "its job was " + got["state"]}
            if got["state"] == "needs_approval":
                cancel()
                return {**got, "state": "cancelled", "outcome": "void", "why": "it waited for approval",
                        "halt": "Practice stopped: its jobs wait for your approval as things are set, and practice "
                                "is not meant to fill your approval list."}
            if s["stop"]:
                cancel()
                return {**got, "state": "cancelled", "outcome": "void", "why": "the session was stopped"}
            if self._real_work(d):
                cancel()
                return {**got, "state": "cancelled", "outcome": "void", "why": "a real job arrived, so it gave way"}
            if time.time() - t0 > ATTEMPT_S:
                cancel()
                return {**got, "state": "cancelled", "outcome": "fail",
                        "why": f"it took longer than {ATTEMPT_S // 60} minutes"}
            time.sleep(wait)

    @staticmethod
    def _discard(rooms, room_id):
        for _ in range(5):          # the agent's last process may still be letting go of the folder
            try:
                rooms.discard(room_id, actor="practice")
                return
            except Refused:
                time.sleep(1.0)
            except Exception as e:
                print(f"practice: could not discard the room {room_id}: {e}")
                return
        print(f"practice: the room {room_id} is still in use and was left; discard it from the Workroom tab")


_desk = _Desk()


def record():
    """What practice has shown of each model, for modelpick: {model: {kind: [passed, tried], "all": [passed, tried]}}.
    Attempts that could not be run at all (void) say nothing about the model and are left out."""
    with _lock:
        rows = [(r.get("model"), r.get("kind"), r.get("outcome")) for r in _desk.attempts
                if r.get("outcome") in ("pass", "fail") and r.get("model")]
    out = {}
    for model, kind, outcome in rows:
        m = out.setdefault(model, {"all": [0, 0]})
        for cell in (m.setdefault(kind, [0, 0]), m["all"]):
            cell[0] += outcome == "pass"
            cell[1] += 1
    return out


def live():
    with _lock:
        return bool(_desk.session and _desk.session["state"] == "running")


def routes(wrap):
    return {
        ("GET", "/api/crew/practice"): wrap(lambda app, p, ctx: _desk.view(app, ctx)),
        ("POST", "/api/crew/practice/start"): wrap(lambda app, p, ctx: _desk.start(app, p, ctx)),
        ("POST", "/api/crew/practice/stop"): wrap(lambda app, p, ctx: _desk.stop(app, p, ctx)),
    }


def start(app):
    _desk.load()
