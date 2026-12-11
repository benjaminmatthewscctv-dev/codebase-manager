"""Practice: small jobs for local agents whose results a program checks, and the score that is kept.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
Everything is written to a temporary folder and no model is asked. In most tests the dispatcher is a stand-in whose
"agent" writes what a script says into the job's room; the last class uses the real dispatcher with its local runner
replaced by a function. Checks run Python plainly here; in the manager they run sealed.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import assign, capacity, config, dispatch, practice, practice_bank, workroom  # noqa: E402

GB = capacity.GB
_real = (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get, practice._desk,
         workroom.sealed.label, dispatch._ollama_caps, dispatch._ollama_models, assign._desk)
_tmp = None
BY_ID = {j["id"]: j for j in practice_bank.JOBS}
PC = {"actor": "local"}


class _Elevation:
    listeners = []

    def ready(self):
        return False, "not in this test"


def _probe(cfg, fresh=False):
    return {"threads": 16, "card": "test card",
            "memory": {"ram_total": 64 * GB, "ram_free": 32 * GB, "commit_limit": 84 * GB, "commit_free": 20 * GB},
            "vram": {"total": 16 * GB, "known": True, "used": 5 * GB, "ours": 0, "servers": 0, "others": 5 * GB,
                     "spilled": 0, "holders": []},
            "ollama": {"parallel": 4, "source": "test", "runners": []}}


def _no_label(folder):
    raise workroom.sealed.SealError("not in this test")


def plain(args, cwd):
    p = subprocess.run([sys.executable, *args], cwd=str(cwd), capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


def wait_for(fn, seconds=20.0):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.02)
    return False


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    dispatch.elevate.get = lambda cfg: _Elevation()
    dispatch._http = lambda url, *a, **k: {"models": []}
    dispatch._ollama_models = lambda cfg: ["small:14b", "other:9b"]
    capacity.probe = _probe
    workroom.sealed.label = _no_label
    assign._desk = assign._Desk()


def _settle(seconds=8.0):
    """Wait for every thread a test started: one that outlives the module would write into the real data folder."""
    end = time.time() + seconds
    for t in threading.enumerate():
        if t.name in ("practice-run", "dispatch-plan", "dispatch-run") and t is not threading.current_thread():
            t.join(max(0.0, end - time.time()))


def tearDownModule():
    _settle()
    (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get, practice._desk,
     workroom.sealed.label, dispatch._ollama_caps, dispatch._ollama_models, assign._desk) = _real
    shutil.rmtree(_tmp, ignore_errors=True)


class _App:
    def __init__(self):
        self.cfg = {"roots": [str(_tmp)], "containers": [], "dispatch": {"workroom_root": str(_tmp / "rooms")}}


# ---------------------------------------------------------------- the jobs and their checks
class Bank(unittest.TestCase):
    """Every job can be passed, and is not passed by the room as the agent finds it."""

    def room(self, job):
        work = Path(tempfile.mkdtemp(prefix="job-", dir=_tmp))
        for name, text in job["files"].items():
            (work / name).write_text(text, "utf-8", newline="")
        return work

    def test_every_job_is_complete_and_named_once(self):
        ids = [j["id"] for j in practice_bank.JOBS]
        self.assertEqual(len(ids), len(set(ids)))
        for j in practice_bank.JOBS:
            self.assertIn(j["kind"], practice.KINDS, j["id"])
            self.assertTrue(j["title"] and j["brief"] and j["solution"], j["id"])
            self.assertLessEqual(len(j["brief"]), 3000, j["id"])
            for text in (j["solution"].values() if isinstance(j["solution"], dict) else [j["solution"]]):
                self.assertNotIn(text.strip(), j["brief"], j["id"])     # the answer is never in the brief
        self.assertEqual({j["kind"] for j in practice_bank.JOBS}, {"build", "fix", "test", "review"})

    def test_a_job_with_files_fails_as_given_and_passes_with_its_solution(self):
        for job in practice_bank.JOBS:
            if job["check"]["type"] not in ("tests", "mutants"):
                continue
            with self.subTest(job=job["id"]):
                work = self.room(job)
                ok, why = practice.check(job, work, "All tests pass.", plain)
                self.assertFalse(ok, why)
                for name, text in job["solution"].items():
                    (work / name).write_text(text, "utf-8", newline="")
                ok, why = practice.check(job, work, "", plain)
                self.assertTrue(ok, why)
                left = sorted(p.name for p in work.iterdir() if p.name != "__pycache__")
                self.assertEqual(left, sorted({*job["files"], *job["solution"]}))      # the hidden tests are gone
                for name, text in job["files"].items():
                    if name not in job["solution"]:
                        self.assertEqual((work / name).read_text("utf-8"), text)         # and the file is as given

    def test_tests_that_test_nothing_do_not_pass_a_test_job(self):
        job = BY_ID["test-slug"]
        work = self.room(job)
        (work / "test_slug.py").write_text("import unittest\nfrom slug import slugify\n\n\nclass T(unittest.TestCase):\n"
                                           "    def test_it(self):\n        self.assertEqual(slugify('a'), 'a')\n", "utf-8")
        ok, why = practice.check(job, work, "", plain)
        self.assertFalse(ok)
        self.assertRegex(why, r"caught [0-3] of 4 faulty copies")
        (work / "test_slug.py").write_text("import unittest\n\n\nclass T(unittest.TestCase):\n"
                                           "    def test_it(self):\n        self.assertEqual(1, 2)\n", "utf-8")
        ok, why = practice.check(job, work, "", plain)
        self.assertFalse(ok)
        self.assertIn("do not pass against the file as it was given", why)
        # an agent that changed the file under test is still judged against the file as it was given
        (work / "slug.py").write_text("def slugify(text):\n    return 'a'\n", "utf-8")
        (work / "test_slug.py").write_text(job["solution"]["test_slug.py"], "utf-8")
        self.assertTrue(practice.check(job, work, "", plain)[0])
        self.assertEqual((work / "slug.py").read_text("utf-8"), job["files"]["slug.py"])

    def test_a_review_is_judged_by_the_line_it_names(self):
        for job in practice_bank.REVIEW:
            line = job["check"]["lines"][0]
            self.assertTrue(practice.check(job, None, f"The fault is there.\n{job['solution']}", None)[0], job["id"])
            self.assertFalse(practice.check(job, None, f"I think it is fine.\nLINE: {line + 1}", None)[0])
            self.assertIn(f"{line:2d}  ", job["brief"])
        job = practice_bank.REVIEW[0]
        self.assertTrue(practice.check(job, None, "LINE: 2\nNo, wait.\n**LINE:** 8", None)[0])      # the last one counts
        self.assertTrue(practice.check(job, None, "line: line 8", None)[0])
        ok, why = practice.check(job, None, "Line 8 divides by one too few.", None)
        self.assertFalse(ok)
        self.assertIn("does not end with LINE:", why)

    def test_an_answer_is_compared_as_the_paper_compares(self):
        job = {"check": {"type": "answer", "answers": ["Major League Soccer", "MLS"]}}
        for said in ("ANSWER: MLS", "It is this.\nANSWER: the Major League Soccer.", "**ANSWER:** major league soccer"):
            self.assertTrue(practice.check(job, None, said, None)[0], said)
        for said in ("ANSWER: Major League Soccer (MLS)", "Major League Soccer", "ANSWER: NASL", ""):
            self.assertFalse(practice.check(job, None, said, None)[0], said)


# ---------------------------------------------------------------- a session, with a stand-in dispatcher
class _Agents:
    """Stands in for the dispatcher. `script(job id, n)` says what the n-th agent given a job does:
    {"solve": write the job's solution into its room, "result", "state", "takes", "scope", "model", "unrun"}."""

    def __init__(self, cfg, script=None):
        self.lock = threading.RLock()
        self.tasks, self.sent, self.cancelled, self.count = {}, [], [], {}
        self.settings = {"level": 1, "remote_max_scope": "machine"}
        self.web, self.script = False, script or (lambda job, n: None)
        self.rooms = workroom.Rooms(cfg)

    @staticmethod
    def _via(ctx):
        return ctx.get("route") or "local"

    def _web(self):
        return self.web

    def _rooms(self):
        return self.rooms

    def real_job(self, state="running"):
        with self.lock:
            tid = f"t-real{len(self.tasks):02d}"
            self.tasks[tid] = {"id": tid, "state": state, "_req": {}}
        return self.tasks[tid]

    def submit(self, text, **kw):
        pid, job_id = kw["practice"]["id"], kw["practice"]["name"][len("practice-"):]
        job = BY_ID.get(job_id) or {"solution": "ANSWER: MLS", "files": {}}
        with self.lock:
            n = self.count[job_id] = self.count.get(job_id, 0) + 1
            task = {"id": f"t-{len(self.tasks) + 1:06x}", "state": "running", "status": "Running", "text": text,
                    "result": None, "started": time.time(), "ended": None, "_req": {"practice": kw["practice"]},
                    "plan": {"executor": "local", "model": kw.get("model") or "picked:14b", "scope": kw.get("scope")}}
            self.tasks[task["id"]] = task
            self.sent.append((job_id, text, kw, task["id"]))
        say = {"state": "done", "result": "All tests pass.", "takes": 0.02, **(self.script(job_id, n) or {})}
        room = self.rooms.find(None, pid) if kw.get("scope") == "workroom" else None

        def run():
            time.sleep(say["takes"])
            with self.lock:
                if task["state"] != "running":
                    return
                if say.get("solve"):
                    if isinstance(job["solution"], dict):
                        for name, body in job["solution"].items():
                            Path(room["work"], name).write_text(body, "utf-8", newline="")
                    else:
                        say["result"] = "I looked at it.\n" + job["solution"]
                if say.get("scope"):
                    task["plan"]["scope"] = say["scope"]
                task.update(state=say["state"], result=say["result"], ended=time.time(), status=say["state"],
                            unrun=bool(say.get("unrun")))
        if say["state"] == "needs_approval":
            task["state"] = "needs_approval"
        else:
            threading.Thread(target=run, daemon=True, name="stand-in-agent").start()     # touches only its own task
        return task

    def cancel(self, task_id, ctx):
        with self.lock:
            t = self.tasks[task_id]
            if t["state"] not in ("running", "needs_approval"):
                raise workroom.Refused("this task has already ended", 409)
            t["state"] = "cancelled"
            self.cancelled.append(task_id)


class Session(unittest.TestCase):
    def setUp(self):
        for name in ("practice", "rooms", "workroom"):
            shutil.rmtree(_tmp / name, ignore_errors=True)
        self.app = _App()
        self.d = _Agents(self.app.cfg)
        dispatch.get = lambda cfg: self.d
        self.desk = practice._desk = practice._Desk()
        self.desk.run_check, self.desk.wait = plain, 0.02

    def tearDown(self):
        if self.desk.session:
            self.desk.session["stop"] = True
        _settle()

    def run_session(self, n, **body):
        """Start a session and stop it once n attempts are on record."""
        self.desk.start(self.app, {"minutes": 5, **body}, PC)
        self.assertTrue(wait_for(lambda: len(self.desk.attempts) >= n or self.desk.session["state"] != "running"))
        self.desk.session["stop"] = True
        self.assertTrue(wait_for(lambda: self.desk.session["state"] != "running"))
        return self.desk.attempts

    def test_the_check_decides_and_the_report_does_not(self):
        self.d.script = lambda job, n: {"solve": job in ("build-roman", "review-average"), "result": "All tests pass."}
        rows = self.run_session(5)
        got = {r["job"]: r for r in rows}
        self.assertEqual([r["kind"] for r in rows[:5]], ["build", "fix", "test", "review", "build"])    # by turns
        self.assertEqual((got["build-roman"]["outcome"], got["review-average"]["outcome"]), ("pass", "pass"))
        self.assertEqual((got["fix-search"]["outcome"], got["test-slug"]["outcome"]), ("fail", "fail"))
        self.assertIn("hidden tests fail", got["fix-search"]["why"])
        self.assertEqual(got["test-slug"]["why"], "no test file was written (test*.py)")
        self.assertEqual(got["build-roman"]["model"], "picked:14b")
        sent = {j: kw for j, _, kw, _ in self.d.sent}
        self.assertEqual((sent["build-roman"]["executor"], sent["build-roman"]["scope"]), ("local", "workroom"))
        self.assertEqual((sent["review-average"]["scope"], sent["review-average"]["direct"]), ("read", True))
        self.assertEqual(sent["fix-search"]["func"], {"key": "practice.fix", "label": "Practice: fix"})
        for _, text, _, _ in self.d.sent:           # an agent is told the job and nothing of the answer
            self.assertNotIn("_practice_check", text)

    def test_every_room_is_thrown_away_and_every_attempt_is_written_down(self):
        self.d.script = lambda job, n: {"solve": True}
        rows = self.run_session(4)
        self.assertTrue(wait_for(lambda: all(r["state"] == "discarded" for r in self.d.rooms.list())))
        self.assertFalse([p for p in (_tmp / "rooms").iterdir() if p.is_dir() and (p / ".room").is_dir()])
        lines = [json.loads(x) for x in (_tmp / "practice" / "attempts.jsonl").read_text("utf-8").splitlines()]
        self.assertEqual([x["id"] for x in lines], [r["id"] for r in rows])
        v = self.desk.view(self.app, PC)
        self.assertEqual(v["table"][0]["model"], "picked:14b")
        counted = [r for r in rows if r["outcome"] != "void"]         # the one cut off by the stop is not counted
        self.assertGreaterEqual(len(counted), 4)
        self.assertEqual(v["table"][0]["all"], [len(counted), len(counted)])
        self.assertEqual(v["session"]["state"], "stopped")
        self.assertEqual((v["session"]["done"], v["session"]["passed"]), (len(counted), len(counted)))
        self.assertEqual(v["kinds"]["research"]["jobs"], 0)
        again = practice._Desk()            # after a restart the score is still there
        again.load()
        self.assertEqual(len(again.attempts), len(rows))

    def test_the_job_tried_least_comes_next_and_a_named_model_is_asked_for(self):
        self.d.script = lambda job, n: {"solve": True}
        rows = self.run_session(13, model="small:14b", kinds=["fix", "review"])
        jobs = [r["job"] for r in rows][:12]
        # the kinds take turns, so a kind with few jobs gets as many attempts as one with many; within a kind
        # every job comes once before any comes a second time
        self.assertEqual([j.split("-")[0] for j in jobs], ["fix", "review"] * 6)
        self.assertEqual(jobs[:4], ["fix-search", "review-average", "fix-dates", "review-largest"])
        self.assertEqual(jobs[8:12], ["fix-search", "review-merge", "fix-dates", "review-chunks"])
        self.assertEqual({r["model"] for r in rows}, {"small:14b"})
        self.assertEqual({kw["model"] for _, _, kw, _ in self.d.sent}, {"small:14b"})

    def test_practice_gives_way_to_a_real_job(self):
        self.d.script = lambda job, n: {"solve": True, "takes": 30} if n == 1 and job == "build-roman" else {"solve": True}
        self.desk.start(self.app, {"minutes": 5}, PC)
        self.assertTrue(wait_for(lambda: self.d.sent))
        real = self.d.real_job()
        self.assertTrue(wait_for(lambda: self.desk.attempts))
        first = self.desk.attempts[0]
        self.assertEqual((first["outcome"], first["why"]), ("void", "a real job arrived, so it gave way"))
        self.assertEqual(self.d.cancelled, [first["task"]])
        self.assertTrue(wait_for(lambda: self.desk.session["note"] == "Waiting: a job of yours is running"))
        time.sleep(0.2)
        self.assertEqual(len(self.d.sent), 1)                           # nothing is started while it runs
        real["state"] = "done"
        self.assertTrue(wait_for(lambda: len(self.desk.attempts) >= 2))
        self.assertEqual(self.desk.attempts[1]["job"], "build-roman")   # the one that gave way was not counted
        self.assertEqual(self.desk.view(self.app, PC)["table"][0]["all"][1], len(self.desk.attempts) - 1)

    def test_a_job_waiting_for_approval_does_not_hold_practice_up_but_an_assignment_does(self):
        self.d.real_job("needs_approval")
        self.assertIsNone(self.desk._real_work(self.d))
        assign._desk.items["a-0a0a0a"] = {"id": "a-0a0a0a", "name": "x", "state": "running", "note": "", "started": 0}
        try:
            self.assertEqual(self.desk._real_work(self.d), "an assignment is running")
        finally:
            assign._desk.items.clear()

    def test_it_never_fills_the_approval_list(self):
        self.d.script = lambda job, n: {"state": "needs_approval"}
        self.desk.start(self.app, {"minutes": 5}, PC)
        self.assertTrue(wait_for(lambda: self.desk.session["state"] != "running"))
        s = self.desk.session
        self.assertEqual(s["state"], "stopped")
        self.assertIn("wait for your approval", s["note"])
        self.assertEqual((len(self.d.sent), len(self.d.cancelled), s["done"], s["void"]), (1, 1, 0, 1))

    def test_an_agent_given_no_room_or_one_that_fails_is_a_failed_attempt(self):
        self.d.script = lambda job, n: ({"solve": False, "scope": "read", "result": "Here is how I would do it."}
                                        if job == "build-roman" else {"state": "failed", "result": None})
        rows = self.run_session(2)
        self.assertEqual((rows[0]["outcome"], rows[1]["outcome"]), ("fail", "fail"))
        self.assertIn("given no room to work in", rows[0]["why"])
        self.assertIn("its job failed", rows[1]["why"])

    def test_it_ends_when_its_minutes_are_used_up(self):
        self.d.script = lambda job, n: {"solve": True}
        self.desk.start(self.app, {"minutes": 5}, PC)
        self.assertTrue(wait_for(lambda: self.desk.attempts))
        self.desk.session["deadline"] = time.time() - 1
        self.assertTrue(wait_for(lambda: self.desk.session["state"] != "running"))
        self.assertEqual((self.desk.session["state"], self.desk.session["note"]), ("done", "Its 5 minutes are used up."))

    def test_what_cannot_be_started(self):
        def refused(body, ctx=PC):
            with self.assertRaises(workroom.Refused) as c:
                self.desk.start(self.app, body, ctx)
            return str(c.exception), c.exception.status
        self.assertEqual(refused({}, {"actor": "phone", "remote": True, "route": "lan"})[1], 403)
        self.assertEqual(refused({}, {"actor": "phone", "remote": True, "route": "web"})[1], 403)
        self.assertEqual(refused({"model": "nothere:1b"})[1], 404)
        self.assertIn("internet", refused({"kinds": ["research"]})[0])
        self.d.settings["level"] = 0
        self.assertIn("level 0", refused({})[0])
        self.d.settings["level"] = 1
        self.assertEqual(self.desk.attempts, [])
        self.assertEqual(self.d.sent, [])
        self.d.script = lambda job, n: {"takes": 30}
        self.desk.start(self.app, {"minutes": 999}, {"actor": "phone", "remote": True, "route": "tailscale"})
        self.assertEqual(self.desk.session["minutes"], practice.MINUTES)
        self.assertEqual(refused({})[1], 409)                           # one at a time
        with self.assertRaises(workroom.Refused):
            practice._Desk().stop(self.app, {}, PC)

    def test_research_questions_come_from_a_file_and_need_the_internet(self):
        (_tmp / "practice").mkdir(exist_ok=True)
        (_tmp / "practice" / "research.json").write_text(json.dumps([
            {"id": "q1", "question": "What league was the team that Jose Cancela was a member of in?",
             "answers": ["Major League Soccer", "MLS"]}, {"id": "bad id!", "question": "x", "answers": ["y"]},
            {"id": "q3", "question": "No answers", "answers": []}]), "utf-8")
        self.desk.load()
        self.assertEqual([j["id"] for j in self.desk.research], ["research-q1"])
        self.assertIn("ANSWER: <answer>", self.desk.research[0]["brief"])
        self.d.web = True
        self.d.script = lambda job, n: {"result": "I searched.\nANSWER: MLS"}
        self.desk.start(self.app, {"minutes": 5, "kinds": ["research", "review"]}, PC)
        self.assertTrue(wait_for(lambda: len(self.desk.attempts) >= 4))
        self.desk.session["stop"] = True
        rows = self.desk.attempts
        # one research question a minute at most: the search engines are not asked again and again
        self.assertEqual([r["kind"] for r in rows[:4]], ["review", "research", "review", "review"])
        self.assertEqual((rows[1]["job"], rows[1]["outcome"]), ("research-q1", "pass"))
        self.assertEqual(self.d.sent[1][2]["scope"], "read")
        self.assertEqual(self.desk._next(self.d, {"model": None, "kinds": ["research"]}), "wait")
        old, practice.RESEARCH_GAP_S = practice.RESEARCH_GAP_S, 0
        try:
            self.assertEqual(self.desk._next(self.d, {"model": None, "kinds": ["research"]})["id"], "research-q1")
        finally:
            practice.RESEARCH_GAP_S = old

    def test_a_session_cut_short_by_a_restart_is_over(self):
        (_tmp / "practice").mkdir(exist_ok=True)
        (_tmp / "practice" / "session.json").write_text(json.dumps(
            {"id": "s-0a0a0a", "state": "running", "note": "Practising", "done": 2, "passed": 1, "void": 0,
             "minutes": 60, "started": 1.0, "deadline": 3601.0, "model": None, "kinds": ["build"], "stop": False}), "utf-8")
        self.desk.load()
        self.assertEqual(self.desk.session["state"], "stopped")
        self.assertIn("restarted", self.desk.session["note"])
        self.assertFalse(practice.live())


# ---------------------------------------------------------------- with the real dispatcher
class Gate(unittest.TestCase):
    """A practice attempt is a job like any other, in the room opened for it, and outside the conversation."""

    def setUp(self):
        for name in ("practice", "dispatch", "workroom", "rooms"):
            shutil.rmtree(_tmp / name, ignore_errors=True)
        self.app = _App()
        d = self.d = dispatch.Dispatcher(self.app.cfg)
        d.settings.update(pc_control="ask", level=1, remote_max_scope="machine", executor="auto", web=False)
        d.availability = lambda: {"claude": {"available": True, "why": ""}, "gemini": {"available": False, "why": "-"},
                                  "local": {"available": True, "why": "", "models": ["small:14b"],
                                            "tools": ["small:14b"], "info": []}}
        d.projects = lambda: {}
        d._hub_consider = lambda kind: None
        d._local_model = lambda need_tools=False, kind="general": "small:14b"
        dispatch._ollama_caps = lambda cfg, model: {"tools", "completion"}
        self.ran, self.told, self.does = [], [], {}

        class Persona:
            def report(_, text, result):
                self.told.append(text)
                return {"text": "It is done.", "model": "small:9b", "mood": "calm"}

            def record(_, *a, **k):
                self.told.append(("record", a, k))
                return None
        d._persona = lambda: Persona()

        def run(task, prompt, model, scope, target, cwd, transcript, res):
            self.ran.append({"id": task["id"], "model": model, "scope": scope, "cwd": cwd, "prompt": prompt,
                             "found": sorted(p.name for p in Path(cwd).iterdir()) if scope == "workroom" else None})
            res["result"] = self.does.get("say", "Done.")
            for name, text in (self.does.get("write") or {}).items():
                Path(cwd, name).write_text(text, "utf-8", newline="")
        d._run_local = run
        d._run_claude = lambda *a: self.fail("practice must not use Claude")
        dispatch.get = lambda cfg: d
        self.desk = practice._desk = practice._Desk()
        self.desk.run_check, self.desk.wait = plain, 0.02

    def tearDown(self):
        if self.desk.session:
            self.desk.session["stop"] = True
        _settle()

    def one(self, job_id, **does):
        self.does = does
        left = [BY_ID[job_id]]
        self.desk._next = lambda d, s: left.pop() if left else None     # this one job, once; then the session ends
        self.desk.start(self.app, {"minutes": 5}, PC)
        self.assertTrue(wait_for(lambda: self.desk.session["state"] != "running"))
        self.assertEqual(self.desk.session["note"], "There is no practice job left that can be run.")
        return self.desk.attempts[0]

    def test_a_fix_job_through_the_real_dispatcher(self):
        job = BY_ID["fix-search"]
        row = self.one("fix-search", write=job["solution"], say="Fixed it. NEEDS MORE ACCESS: machine, to be sure.")
        self.assertEqual((row["outcome"], row["why"], row["model"]), ("pass", "the hidden tests pass", "small:14b"))
        ran = self.ran[0]
        self.assertEqual((ran["scope"], ran["found"]), ("workroom", ["search.py"]))     # its room, with its file
        self.assertIn("practice-fix-search", ran["cwd"])
        self.assertIn(job["brief"], ran["prompt"])
        t = self.d.tasks[row["task"]]
        self.assertEqual(t["_req"]["practice"], {"id": row["id"], "name": "practice-fix-search"})
        self.assertEqual((t["state"], t.get("spoken"), t.get("raised_to")), ("done", None, None))
        self.assertEqual(self.told, [])                                 # not said, and not in the conversation
        self.assertIs(self.d._summary(t)["practice"], True)             # which keeps it out of the page's dock
        self.assertEqual(len(self.d.tasks), 1)                          # and never filed again for more access
        self.assertIs(row["no_change"], False)                          # it changed a file, so nothing is added
        self.assertNotIn("no_change", t)
        self.assertNotIn("Note from the dispatcher", t["result"])
        self.assertTrue(wait_for(lambda: self.d._rooms().get(t["room"]["id"])["state"] == "discarded"))
        self.assertFalse(Path(t["room"]["work"]).exists())

    def test_a_report_that_claims_success_does_not_pass(self):
        row = self.one("fix-search", say="I fixed the off-by-one and all the tests pass.")
        self.assertEqual(row["outcome"], "fail")
        self.assertIn("hidden tests fail", row["why"])
        # and the room is as the job found it (the file the desk put there is not the job's doing): that is said
        # under the report, whatever the report claims
        t = self.d.tasks[row["task"]]
        self.assertIs(row["no_change"], True)
        self.assertIs(t["no_change"], True)
        self.assertTrue(t["result"].startswith("I fixed the off-by-one and all the tests pass."))
        self.assertTrue(t["result"].endswith(dispatch.NO_CHANGE_NOTE))
        self.assertIn("added, changed and deleted no file in its workroom", t["result"])
        self.assertIn("no file was changed", t["status"])

    def test_a_file_written_back_as_it_was_is_no_change(self):
        row = self.one("fix-search", write=BY_ID["fix-search"]["files"], say="I rewrote search.py with the fix.")
        self.assertEqual((row["outcome"], row["no_change"]), ("fail", True))
        self.assertTrue(self.d.tasks[row["task"]]["result"].endswith(dispatch.NO_CHANGE_NOTE))

    def test_a_new_file_is_a_change(self):
        row = self.one("fix-search", write={"notes.txt": "looked at it\n"}, say="I left a note.")
        self.assertEqual((row["outcome"], row["no_change"]), ("fail", False))
        self.assertNotIn("Note from the dispatcher", self.d.tasks[row["task"]]["result"])

    def test_a_review_job_only_reads(self):
        row = self.one("review-merge", say="b is cut from the wrong place.\nLINE: 12")
        self.assertEqual((row["outcome"], self.ran[0]["scope"]), ("pass", "read"))
        self.assertEqual(self.d._rooms().list(), [])
        t = self.d.tasks[row["task"]]                                   # a job with no room is told nothing of rooms
        self.assertEqual((row["no_change"], t.get("no_change"), t["result"]),
                         (False, None, "b is cut from the wrong place.\nLINE: 12"))

    def test_at_level_0_nothing_is_started(self):
        self.d.settings["level"] = 0
        with self.assertRaises(workroom.Refused):
            self.desk.start(self.app, {}, PC)
        self.assertEqual(len(self.d.tasks), 0)

    def test_peeking_at_the_practice_bank_is_blocked_and_fails(self):
        from cbm import guard, localagent
        bank = Path(_tmp) / "cbm" / "practice_bank.py"
        bank.parent.mkdir(parents=True, exist_ok=True)
        bank.write_text("JOBS = []\n", "utf-8")
        g = {"secret": workroom.SECRET_NAMES, "work": str(_tmp), "room": str(_tmp), "practice": True}
        self.assertEqual(guard.decide({"tool_name": "Read", "cwd": str(_tmp),
                                       "tool_input": {"file_path": str(bank)}}, g)[0], "deny")
        box = localagent.Toolbox("read", str(_tmp), g, time.time() + 60)
        text, denied = box.call("read_file", {"path": str(bank)})
        self.assertTrue(denied)
        real, practice.peeked = practice.peeked, lambda tid: True
        try:
            row = self.one("review-merge", say="LINE: 12")
        finally:
            practice.peeked = real
        self.assertEqual((row["outcome"], row["why"]),
                         ("fail", "it looked the practice job up in the manager's own files"))


if __name__ == "__main__":
    unittest.main()
