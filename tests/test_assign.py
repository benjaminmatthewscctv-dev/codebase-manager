"""Assignments: one large job planned, handed out in parts, checked, and fixed until the check finds it complete.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
Everything is written to a temporary folder. No agent is started: in most tests the dispatcher is a stand-in whose
jobs are threads that write what a script says; the last class uses the real dispatcher with its Claude runner
replaced by a function.
"""
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import assign, audit, capacity, config, crew, dispatch, index, workroom  # noqa: E402

GB = capacity.GB
_real = (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get, assign._desk,
         workroom.sealed.label)
_tmp = None
GOAL = "Build a small tool that keeps the parts inventory of my workshop, with search and a low-stock list."
COMPLETE = "VERDICT: COMPLETE\nSUMMARY: The inventory tool is built.\nRun it with: python inventory.py"


def plan(*parts):
    return "\n".join(f"PART: {t}\nKIND: {k}\nAFTER: {a or 'none'}\nDO: Do the work called {t} completely."
                     for t, k, a in parts)


THREE = plan(("Look into storage", "research", ""), ("Build the tool", "build", "1"), ("Write the README", "write", "2"))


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


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    dispatch.elevate.get = lambda cfg: _Elevation()
    dispatch._http = lambda url, *a, **k: {"models": []}
    capacity.probe = _probe
    workroom.sealed.label = _no_label


def _settle(seconds=6.0):
    """Wait for every assignment and dispatcher thread a test started. One that outlives its test would write its
    last record and log line wherever config.DATA points by then, and after this module that is the real data."""
    end = time.time() + seconds
    for t in threading.enumerate():
        if t.name in ("assign-run", "dispatch-plan", "dispatch-run") and t is not threading.current_thread():
            t.join(max(0.0, end - time.time()))


def tearDownModule():
    _settle()
    (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get, assign._desk,
     workroom.sealed.label) = _real
    shutil.rmtree(_tmp, ignore_errors=True)


class _App:
    def __init__(self, cfg=None):
        self.cfg = cfg or {"roots": [str(_tmp)], "containers": [], "dispatch": {}}


class _Agents:
    """Stands in for the dispatcher. `script(kind, n, text)` says how the n-th job of a kind ends:
    {"state", "result", "cost", "room", "takes", "more": (state, result) of the job filed again for more access}."""

    def __init__(self, script=None):
        self.lock = threading.RLock()
        self.tasks, self.sent, self.cancelled, self.count = {}, [], [], {}
        self.settings = {"level": 1, "remote_max_scope": "machine"}
        self.web, self.script = True, script or (lambda kind, n, text: None)
        self.live, self.peak, self.room_peak = 0, 0, 0
        self.gate = {}          # kind -> an Event its jobs wait for before they end

    @staticmethod
    def _via(ctx):
        return ctx.get("route") or "local"

    def _web(self):
        return self.web

    def projects(self):
        return {"gauge": "D:/salavage/gauge"}

    def kinds(self):
        return [k for k, _, _, _ in self.sent]

    def of(self, kind, n=1):
        return [s for s in self.sent if s[0] == kind][n - 1]

    def submit(self, text, **kw):
        kind = kw["func"]["key"].split(".", 1)[1]
        with self.lock:
            n = self.count[kind] = self.count.get(kind, 0) + 1
            task = {"id": f"t-{len(self.tasks) + 1:06x}", "state": "running", "status": "Running", "text": text,
                    "result": None, "cost_usd": None, "room": None,
                    "plan": {"executor": "claude", "model": "sonnet", "scope": kw.get("scope")}}
            self.tasks[task["id"]] = task
            self.sent.append((kind, text, kw, task["id"]))
            self.live += 1
            self.peak = max(self.peak, self.live)
            self.room_peak = max(self.room_peak, sum(1 for _, _, w, i in self.sent if w.get("scope") == "workroom"
                                                     and self.tasks[i]["state"] == "running"))
        say = {"state": "done", "result": f"{kind} report {n}", **(self.script(kind, n, text) or {})}

        def run():
            if kind in self.gate:
                self.gate[kind].wait(5)
            else:
                time.sleep(say.get("takes", 0.02))
            after = None
            with self.lock:
                self.live -= 1
                if task["state"] != "running":
                    return
                if say.get("more"):
                    after = {"id": task["id"] + "m", "state": "needs_approval", "result": None, "cost_usd": None,
                             "status": "Waiting for approval: machine access to this PC", "room": None,
                             "plan": {"executor": "claude", "model": "opus"}}
                    self.tasks[after["id"]] = after
                    task["raised_to"] = after["id"]
                done = say["state"] == "done"
                task.update(state=say["state"], result=say["result"] if done else None, cost_usd=say.get("cost"),
                            room=say.get("room"), unrun=bool(say.get("unrun")), status="Done" if done else "Denied" if say["state"] == "denied"
                            else "Failed: " + say.get("why", "it broke"))
            if after:
                time.sleep(0.05)
                with self.lock:
                    after.update(state=say["more"][0], result=say["more"][1],
                                 status="Done" if say["more"][0] == "done" else "Denied")
        threading.Thread(target=run, daemon=True).start()
        return task

    def cancel(self, task_id, ctx):
        with self.lock:
            self.cancelled.append(task_id)
            if self.tasks[task_id]["state"] == "running":
                self.tasks[task_id].update(state="cancelled", status="Cancelled")


def ctx(route):
    return {"actor": "local" if route == "local" else "device:phone", "remote": route != "local", "route": route}


def call(app, method, path, body=None, route="local"):
    out = assign.routes(crew._wrap)[(method, path)](app, body or {}, ctx(route))
    return out if isinstance(out, tuple) else (200, out)


def wait_for(cond, seconds=6.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def entries(kind):
    return [e for e in audit.read(None, 0, 400) if e.get("type") == kind]


class Reading(unittest.TestCase):
    def test_a_plan_is_read_however_the_planner_dressed_it(self):
        got = assign.parse_plan("""Here is my plan.
**PART 1:** Look around.
**KIND:** Research
AFTER: none
DO: Find out what is on the PC.
It may be a lot.

## PART 2: Decide the design
KIND: plan
AFTER: 1
DO: Write the design.
- PART: Build
KIND: coding (python)
AFTER: 1, 2, 3, 9
DO: Build all of it.
PART: Odd one
KIND: dancing
AFTER: Build
DO: Something else.
""")
        self.assertEqual([(p["title"], p["kind"], p["after"]) for p in got],
                         [("Look around", "research", []), ("Decide the design", "design", [1]),
                          ("Build", "build", [1, 2]), ("Odd one", "build", [])])
        self.assertEqual(got[0]["brief"], "Find out what is on the PC.\nIt may be a lot.")
        self.assertEqual(assign.parse_plan("I would start by looking around, then build it."), [])
        self.assertEqual(len(assign.parse_plan(plan(*[(f"Part {i}", "build", "") for i in range(30)]))),
                         assign.PLAN_MAX)

    def test_a_check_says_complete_or_what_is_still_needed(self):
        got = assign.parse_check(COMPLETE + "\nPART: Polish\nKIND: build\nAFTER: none\nDO: Not needed.")
        self.assertEqual((got["verdict"], got["parts"]), ("complete", []))
        self.assertIn("python inventory.py", got["summary"])
        got = assign.parse_check("**VERDICT:** NOT COMPLETE\nSUMMARY: Search crashes on an empty list.\n"
                                 "PART: Fix the search\nKIND: build\nAFTER: none\nDO: Make an empty list work.")
        self.assertEqual((got["verdict"], [p["title"] for p in got["parts"]]), ("not complete", ["Fix the search"]))
        got = assign.parse_check("VERDICT: incomplete\nSUMMARY: The README is missing.")
        self.assertEqual((got["verdict"], got["parts"][0]["kind"]), ("not complete", "build"))
        self.assertIn("The README is missing", got["parts"][0]["brief"])
        got = assign.parse_check("It looks fine to me.")
        self.assertEqual((got["verdict"], got["summary"], got["parts"]), ("unclear", "It looks fine to me.", []))


class Work(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(_tmp / "assign", ignore_errors=True)
        self.agents = _Agents()
        dispatch.get = lambda cfg: self.agents
        assign._desk = assign._Desk()
        self._run = assign._Desk._run
        assign._Desk._run = lambda desk, app, a, wait=0.01: self._run(desk, app, a, wait)
        self.app = _App()

    def tearDown(self):
        for a in assign._desk.items.values():
            a["stop"] = True
        for ev in self.agents.gate.values():
            ev.set()
        wait_for(lambda: not assign._desk.running(), 3)
        _settle()
        assign._Desk._run = self._run

    def script(self, **by_kind):
        """What each kind of job answers: a value, or a list with one value per job of that kind."""
        def say(kind, n, text):
            v = by_kind.get(kind)
            v = v[min(n, len(v)) - 1] if isinstance(v, list) else v
            return {"result": v} if isinstance(v, str) else v
        self.agents.script = say

    def show(self, aid):
        return next(a for a in assign._desk.all() if a["id"] == aid)

    def wait(self, aid, until=("done", "open", "failed", "stopped", "planned"), seconds=6.0):
        self.assertTrue(wait_for(lambda: self.show(aid)["state"] in until, seconds), self.show(aid))
        return self.show(aid)

    def go(self, body=None, route="local", **kw):
        code, a = call(self.app, "POST", "/api/crew/assign/start", {"goal": GOAL, **(body or {})}, route)
        self.assertEqual(code, 200, a)
        return self.wait(a["id"], **kw)

    def test_built_and_tried_inside_the_desk_then_saved_out(self):
        seeded, exported = [], []
        with mock.patch.object(assign.desk, "ready", lambda: False):
            code, out = call(self.app, "POST", "/api/crew/assign/start", {"goal": GOAL, "space": "desk"})
            self.assertEqual(code, 409, out)
        with mock.patch.object(assign.desk, "ready", lambda: True), \
                mock.patch.object(assign.desk, "seed_workspace", lambda ws, source_dir=None, web=True:
                                  seeded.append((ws, source_dir))), \
                mock.patch.object(assign.desk, "export_workspace", lambda ws, dest, web=True:
                                  (exported.append((ws, str(dest))), {"files": 3, "bytes": 99})[1]):
            self.script(plan=THREE, check=COMPLETE)
            a = self.go({"name": "Desk tool", "space": "desk", "executor": "claude"})
            self.assertEqual((a["state"], a["space"], a["executor"]), ("done", "desk", "local"))
            ws = "assign-" + a["id"]
            self.assertEqual((a["desk_workspace"], seeded), (ws, [(ws, None)]))
            for kind, text, kw, _ in self.agents.sent:      # nothing on this PC is written: the desk folder is
                self.assertEqual((kw["scope"], kw["desk_workspace"]), ("read", ws), kind)
                self.assertIn(f"/home/agent/spaces/{ws}", text)
            code, a = call(self.app, "POST", "/api/crew/assign/save", {"id": a["id"]})
            self.assertEqual(code, 200, a)
            self.assertEqual((a["saved"]["files"], a["saved"]["from"]), (3, "desk"))
            self.assertEqual(exported[0][0], ws)

    def test_planned_handed_out_in_parts_checked_and_finished(self):
        self.script(plan=THREE, check=COMPLETE)
        a = self.go({"name": "Parts inventory"}, route="tailscale")
        self.assertEqual((a["state"], a["verdict"], a["planned_by"]), ("done", "complete", "the planner"))
        self.assertEqual(self.agents.kinds(), ["plan", "research", "build", "write", "check"])
        self.assertEqual([(p["n"], p["kind"], p["state"], p["after"]) for p in a["parts"]],
                         [(1, "plan", "done", []), (2, "research", "done", []), (3, "build", "done", [2]),
                          (4, "write", "done", [3]), (5, "check", "done", [2, 3, 4])])
        self.assertIn("python inventory.py", a["result"])
        for kind, text, kw, _ in self.agents.sent:      # every part is a job of the person who asked, as they asked
            self.assertEqual((kw["actor"], kw["route"], kw["direct"], kw["project"]),
                             ("device:phone", "tailscale", True, None), kind)
            self.assertEqual(kw["assignment"], {"id": a["id"], "name": "Parts inventory"})
            self.assertEqual(kw["scope"], assign.KINDS[kind][1], kind)
            self.assertEqual(kw["deep"], kind in ("plan", "check"), kind)
            self.assertLessEqual(len(text), dispatch.MAX_TEXT)
            self.assertIn(GOAL, text)
        build = self.agents.of("build")[1]
        self.assertIn("research report 1", build)                   # what the part before it found
        self.assertIn(str(_tmp / "assign" / a["id"] / "notes"), build)
        self.assertIn("Do the work called Build the tool completely.", build)
        self.assertIn(assign.RULES["build"], build)
        self.assertIn("2. Research: Look into storage [done]", build)
        self.assertIn("3. Build: Build the tool [YOURS]", build)
        self.assertIn("searches the internet", self.agents.of("plan")[1])
        notes = sorted(p.name for p in (_tmp / "assign" / a["id"] / "notes").iterdir())
        self.assertEqual(notes, ["00-assignment.md", "01-plan.md", "02-research.md", "03-build.md", "04-write.md",
                                 "05-check.md"])
        self.assertTrue(wait_for(lambda: entries("assign.finished")))
        self.assertEqual(entries("assign.finished")[-1]["data"]["state"], "done")
        self.assertEqual(entries("assign.planned")[-1]["data"]["parts"][1], "build: Build the tool")
        self.assertEqual(assign.live(), [])

    def test_parts_that_find_out_run_side_by_side_and_builders_take_turns(self):
        self.script(plan=plan(("A", "research", ""), ("B", "research", ""), ("C", "review", ""), ("X", "build", ""),
                              ("Y", "test", "")), check=COMPLETE,
                    research={"takes": 0.15}, review={"takes": 0.15}, build={"takes": 0.1}, test={"takes": 0.1})
        a = self.go()
        self.assertEqual(a["state"], "done")
        self.assertEqual(self.agents.peak, assign.SIDE)
        self.assertEqual(self.agents.room_peak, 1)

    def test_what_the_check_finds_missing_is_done_and_checked_again(self):
        self.script(plan=THREE, check=["VERDICT: NOT COMPLETE\nSUMMARY: Search crashes.\nPART: Fix the search\n"
                                       "KIND: build\nAFTER: none\nDO: Make an empty list work.", COMPLETE])
        a = self.go()
        self.assertEqual((a["state"], a["round"], [c["verdict"] for c in a["checks"]]),
                         ("done", 2, ["not complete", "complete"]))
        self.assertEqual(self.agents.kinds(), ["plan", "research", "build", "write", "check", "build", "check"])
        self.assertEqual([(p["n"], p["title"], p["round"], p["after"]) for p in a["parts"][5:]],
                         [(6, "Fix the search", 2, []), (7, "Check the result against the assignment", 2, [6])])
        self.assertIn("Make an empty list work.", self.agents.of("build", 2)[1])
        self.assertIn("build report 1", self.agents.of("check", 2)[1])

    def test_at_its_limit_it_says_what_is_open_and_another_round_is_the_owners_to_give(self):
        self.script(plan=THREE, check=["VERDICT: NOT COMPLETE\nSUMMARY: No README.\nPART: Write it\nKIND: write\n"
                                       "AFTER: none\nDO: Write the README.", COMPLETE])
        a = self.go({"rounds": 1})
        self.assertEqual((a["state"], a["open"], a["pending"], a["rounds"]), ("open", ["Write it"], 1, 1))
        self.assertEqual(self.agents.kinds().count("check"), 1)
        self.assertIn("not complete yet", a["note"])
        code, _ = call(self.app, "POST", "/api/crew/assign/continue", {"id": a["id"]}, route="lan")
        self.assertEqual(code, 200)
        a = self.wait(a["id"], until=("done", "open", "failed"))
        self.assertEqual((a["state"], a["round"], a["rounds"], a["open"]), ("done", 2, 2, []))
        self.assertEqual(self.agents.kinds()[-2:], ["write", "check"])
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/continue", {"id": a["id"]})[0], 409)

    def test_a_check_with_no_verdict_is_asked_again_and_then_left_to_the_owner(self):
        self.script(plan=THREE, check="It all looks fine to me.")
        a = self.go()
        self.assertEqual((a["state"], a["verdict"], self.agents.kinds().count("check")), ("open", "unclear", 2))
        self.assertIn("no clear verdict", a["note"])

    def test_a_plan_that_cannot_be_read_is_asked_for_again_then_the_standard_one_is_used(self):
        self.script(plan="First I would look around and then build it.", check=COMPLETE)
        a = self.go()
        self.assertEqual(a["state"], "done")
        self.assertEqual(self.agents.kinds(), ["plan", "plan", "research", "design", "build", "test", "write", "check"])
        self.assertIn("standard plan", a["planned_by"])
        self.assertEqual([p["after"] for p in a["parts"][1:6]], [[], [2], [3], [4], [5]])

    def test_a_part_that_fails_is_sent_once_more_and_then_the_assignment_waits_for_the_owner(self):
        self.script(plan=THREE, check=COMPLETE, build=[{"state": "failed", "why": "no agent"}, "built at last"])
        a = self.go()
        self.assertEqual((a["state"], self.agents.kinds().count("build"), a["parts"][2]["tries"]), ("done", 2, 2))
        self.agents.sent.clear()
        self.agents.count.clear()
        self.script(plan=THREE, check=COMPLETE, build=[{"state": "failed", "why": "no agent"}] * 2 + ["built"])
        a = self.go()
        self.assertEqual((a["state"], a["parts"][2]["state"], a["parts"][3]["state"]), ("failed", "failed", "waiting"))
        self.assertIn("Part 3 (Build the tool) failed: Failed: no agent", a["note"])
        self.assertNotIn("write", self.agents.kinds())
        call(self.app, "POST", "/api/crew/assign/continue", {"id": a["id"]})
        a = self.wait(a["id"], until=("done", "failed"))
        self.assertEqual((a["state"], self.agents.kinds()[-3:]), ("done", ["build", "write", "check"]))

    def test_a_part_whose_agent_only_wrote_its_last_command_out_is_not_a_finished_part(self):
        about_to = {"result": "The files are there. Now I will run the tests.", "unrun": True}
        self.script(plan=THREE, check=COMPLETE, build=[about_to, "built, and the tests pass: Ran 7 tests OK"])
        a = self.go()
        self.assertEqual((a["state"], self.agents.kinds().count("build"), a["parts"][2]["tries"]), ("done", 2, 2))
        notes = Path(a["notes"])
        self.assertIn("Ran 7 tests OK", (notes / "03-build.md").read_text("utf-8"))
        self.assertNotIn("Now I will run the tests", (notes / "03-build.md").read_text("utf-8"))
        self.agents.sent.clear()
        self.agents.count.clear()
        self.script(plan=THREE, check=COMPLETE, build=[about_to, about_to])
        a = self.go()
        self.assertEqual((a["state"], a["parts"][2]["state"], a["parts"][3]["state"]), ("failed", "failed", "waiting"))
        self.assertIn("only wrote a command out as text, so that step never ran", a["note"])
        self.assertNotIn("check", self.agents.kinds())
        # a check that ends that way is read for its verdict like any other: no verdict, and the owner decides
        self.agents.sent.clear()
        self.agents.count.clear()
        self.script(plan=THREE, check={"result": COMPLETE, "unrun": True})
        a = self.go()
        self.assertEqual((a["state"], a["verdict"]), ("done", "complete"))

    def test_a_part_the_owner_says_no_to_stops_it_there(self):
        self.script(plan=THREE, build={"state": "denied"})
        a = self.go()
        self.assertEqual((a["state"], a["parts"][2]["state"], a["parts"][2]["detail"]),
                         ("stopped", "stopped", "you said no to it"))
        self.assertEqual(self.agents.kinds(), ["plan", "research", "build"])
        self.assertIn("was not done: you said no to it", a["note"])

    def test_stopping_stops_the_job_that_runs_and_it_can_be_continued(self):
        self.script(plan=THREE, check=COMPLETE)
        self.agents.gate["build"] = threading.Event()
        code, a = call(self.app, "POST", "/api/crew/assign/start", {"goal": GOAL})
        self.assertTrue(wait_for(lambda: "build" in self.agents.kinds()))
        self.assertEqual(len(assign.live()), 1)
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/remove", {"id": a["id"]})[0], 409)
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/stop", {"id": a["id"]}, route="lan")[0], 200)
        a = self.wait(a["id"], until=("stopped",))
        self.assertEqual(self.agents.cancelled, [self.agents.of("build")[3]])
        self.assertEqual([p["state"] for p in a["parts"]], ["done", "done", "stopped", "waiting", "waiting"])
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/stop", {"id": a["id"]})[0], 409)
        del self.agents.gate["build"]
        call(self.app, "POST", "/api/crew/assign/continue", {"id": a["id"]})
        self.assertEqual(self.wait(a["id"], until=("done", "failed"))["state"], "done")

    def test_the_plan_can_wait_for_the_go_ahead(self):
        self.script(plan=THREE, check=COMPLETE)
        a = self.go({"hold": True})
        self.assertEqual((a["state"], self.agents.kinds(), len(a["parts"])), ("planned", ["plan"], 5))
        self.assertIn("waits for your go-ahead", a["note"])
        time.sleep(0.1)
        self.assertEqual(self.agents.kinds(), ["plan"])
        call(self.app, "POST", "/api/crew/assign/continue", {"id": a["id"]})
        self.assertEqual(self.wait(a["id"], until=("done", "failed"))["state"], "done")
        b = self.go({"hold": True})
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/stop", {"id": b["id"]})[1]["state"], "stopped")

    def test_it_stops_at_the_spending_limit_and_continue_gives_it_the_same_again(self):
        self.script(plan={"result": THREE, "cost": 0.4}, research={"cost": 0.9}, build={"cost": 0.5}, check=COMPLETE)
        a = self.go({"budget": 1})
        self.assertEqual((a["state"], a["spent"], self.agents.kinds()), ("stopped", 1.3, ["plan", "research"]))
        self.assertIn("spending limit of $1.00", a["note"])
        call(self.app, "POST", "/api/crew/assign/continue", {"id": a["id"], "budget": 5})
        a = self.wait(a["id"], until=("done", "failed"))
        self.assertEqual((a["state"], a["budget"], a["spent"], a["parts"][2]["cost"]), ("done", 6.3, 1.8, 0.5))

    def test_an_agent_that_asks_for_more_access_is_waited_for(self):
        ask = "I looked.\nNEEDS MORE ACCESS machine: to install the driver"
        self.script(plan=THREE, check=COMPLETE, research={"result": ask, "more": ("done", "Installed and measured.")})
        a = self.go()
        self.assertEqual((a["state"], a["parts"][1]["summary"]), ("done", "Installed and measured."))
        self.assertTrue(a["parts"][1]["task"].endswith("m"))
        self.agents.sent.clear()
        self.script(plan=THREE, check=COMPLETE, research={"result": ask, "more": ("denied", None)})
        a = self.go()
        self.assertEqual((a["state"], a["parts"][1]["detail"]),
                         ("done", "done with the access it had; more was not given"))
        self.assertIn("I looked.", a["parts"][1]["summary"])
        self.assertIn("I looked.", self.agents.of("build")[1])

    def test_the_check_runs_the_result_when_there_is_a_room_and_only_reads_when_there_is_none(self):
        room = {"id": "r-abc123", "name": "Parts inventory", "source": None, "work": "D:/Dispatch-Workroom/x/x"}
        self.script(plan=THREE, check=COMPLETE, build={"room": room})
        a = self.go()
        self.assertEqual(a["room"], {"id": "r-abc123", "name": "Parts inventory", "work": room["work"]})
        self.assertEqual((self.agents.of("check")[2]["scope"], a["parts"][4]["scope"]), ("workroom", "workroom"))
        self.assertIn(", and run it", self.agents.of("check")[1])
        self.assertIn("whose working folder is " + room["work"], self.agents.of("write")[1])
        self.agents.sent.clear()
        self.script(plan=plan(("Compare the options", "research", "")), check=COMPLETE)
        a = self.go()
        self.assertEqual((a["room"], self.agents.of("check")[2]["scope"]), (None, "read"))
        self.assertNotIn("and run it", self.agents.of("check")[1])

    def test_a_building_part_whose_agent_got_no_room_is_not_counted_as_built(self):
        submit = self.agents.submit

        def no_tools(text, **kw):       # what the dispatcher does with a local model that cannot use tools
            task = submit(text, **kw)
            if kw["scope"] == "workroom":
                task["plan"].update(scope="read", reason="The local model plain:9b cannot use tools.")
            return task
        self.agents.submit = no_tools
        self.script(plan=THREE, check=COMPLETE)
        a = self.go()
        self.assertEqual((a["state"], a["parts"][2]["state"], self.agents.kinds().count("build")),
                         ("failed", "failed", assign.TRIES))
        self.assertIn("was given no room to work in (The local model plain:9b cannot use tools.)", a["note"])

    def test_work_on_a_project_is_sent_as_work_on_that_project(self):
        self.script(plan=THREE, check=COMPLETE)
        a = self.go({"project": "gauge", "executor": "local"})
        self.assertEqual(a["state"], "done")
        self.assertTrue(all(kw["project"] == "gauge" and kw["executor"] == "local" for _, _, kw, _ in self.agents.sent))
        self.assertIn("work on the project gauge, which is at D:/salavage/gauge", self.agents.of("build")[1])

    def test_a_long_assignment_with_many_parts_still_fits_and_keeps_its_rules(self):
        long_goal = "Build the inventory. " + "It must also do this and that. " * 190
        self.assertGreater(len(long_goal), 5800)
        big = "\n".join(f"PART: Piece number {i} of the build\nKIND: build\nAFTER: {i - 1 or 'none'}\nDO: "
                        + "Build this piece with care. " * 80 for i in range(1, 11))
        self.script(plan=big, check=COMPLETE, build="It was built. " * 200)
        a = self.go({"goal": long_goal}, seconds=15)
        self.assertEqual((a["state"], len(a["parts"])), ("done", 12))
        for kind, text, kw, _ in self.agents.sent:
            self.assertLessEqual(len(text), dispatch.MAX_TEXT, kind)
        last = self.agents.of("build", 10)[1]
        self.assertTrue(last.endswith(assign.RULES["build"]))
        self.assertIn("00-assignment.md", last)
        self.assertIn("Part 10, Build", last)       # the part it waits for is among what it is told
        self.assertIn(long_goal.strip(), (_tmp / "assign" / a["id"] / "notes" / "00-assignment.md").read_text("utf-8"))

    def test_what_cannot_be_started(self):
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/start", {"goal": "an app"})[0], 400)
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/start", {"goal": "x" * 6001})[0], 400)
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/start", {"goal": GOAL, "project": "nope"})[0], 404)
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/stop", {"id": "a-000000"})[0], 404)
        self.agents.gate["plan"] = threading.Event()
        for _ in range(assign.RUNNING_MAX):
            self.assertEqual(call(self.app, "POST", "/api/crew/assign/start", {"goal": GOAL})[0], 200)
        code, body = call(self.app, "POST", "/api/crew/assign/start", {"goal": GOAL})
        self.assertEqual((code, "running already" in body["error"]), (409, True))
        a = assign._desk.all()[0]
        self.assertEqual((a["rounds"], a["budget"], a["hold"]), (assign.ROUNDS, assign.BUDGET, False))   # odd values
        code, v = call(self.app, "GET", "/api/crew/assign", route="lan")
        self.assertEqual((code, len(v["items"]), v["can_save"], v["level"], v["projects"]), (200, 2, False, 1, ["gauge"]))

    def test_one_cut_short_by_a_restart_stops_where_it_was_and_removing_takes_its_notes(self):
        self.script(plan=THREE, check=COMPLETE)
        a = self.go()
        rows = index._read_json(_tmp / "assign" / "assignments.json")
        rows[0].update(state="running", ended=None)
        rows[0]["parts"][3].update(state="running", tries=1)
        index._write_json(_tmp / "assign" / "assignments.json", rows)
        assign._desk = assign._Desk()
        assign.start(self.app)
        b = self.show(a["id"])
        self.assertEqual((b["state"], b["parts"][3]["state"], b["parts"][3]["tries"]), ("stopped", "waiting", 0))
        self.assertIn("restarted", b["note"])
        self.assertTrue((_tmp / "assign" / a["id"] / "notes" / "02-research.md").is_file())
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/remove", {"id": a["id"]})[0], 200)
        self.assertFalse((_tmp / "assign" / a["id"]).exists())
        self.assertEqual(assign._desk.all(), [])


class Gate(unittest.TestCase):
    """With the real dispatcher: a part is a job like any other, and a new thing gets a room of its own."""

    def setUp(self):
        for name in ("assign", "dispatch", "workroom", "rooms", "kept"):
            shutil.rmtree(_tmp / name, ignore_errors=True)
        (_tmp / "kept").mkdir()
        cfg = {"roots": [str(_tmp)], "containers": [str(_tmp / "kept")],
               "dispatch": {"workroom_root": str(_tmp / "rooms")}}
        d = self.d = dispatch.Dispatcher(cfg)
        d.settings.update(pc_control="ask", level=1, remote_max_scope="machine", executor="auto", web=False)
        d.availability = lambda: {"claude": {"available": True, "why": ""}, "gemini": {"available": False, "why": "-"},
                                  "local": {"available": False, "why": "-", "models": [], "tools": [], "info": []}}
        d.projects = lambda: {}
        d._hub_consider = lambda kind: None
        self.ran = []

        def run(task, prompt, model, scope, target, cwd, transcript, res):
            self.ran.append({"id": task["id"], "model": model, "scope": scope, "cwd": cwd, "prompt": prompt})
            if scope == "workroom":
                Path(cwd, f"made-by-{task['id']}.py").write_text("print('hello')\n", "utf-8")
                Path(cwd, "node_modules").mkdir(exist_ok=True)
                Path(cwd, "node_modules", "big.js").write_text("x", "utf-8")
            res["result"] = COMPLETE if "is it finished?" in prompt else THREE if ": the plan." in prompt else "did it"
        d._run_claude = run
        dispatch.get = lambda cfg: d
        assign._desk = assign._Desk()
        self.app = _App(cfg)

    def tearDown(self):
        for a in assign._desk.items.values():
            a["stop"] = True
        _settle()

    def job(self, text, **kw):
        t = self.d.submit(text, **kw)
        self.assertTrue(wait_for(lambda: t["state"] in ("done", "failed", "needs_approval")), t["status"])
        return t

    def test_a_new_thing_is_built_in_a_room_that_no_other_job_is_given(self):
        mine = {"id": "a-0a0a0a", "name": "Parts inventory"}
        one = self.job("Build part one", scope="workroom", direct=True, assignment=mine, func=assign.FUNCS["build"])
        two = self.job("Build part two", scope="workroom", direct=True, assignment=mine, func=assign.FUNCS["test"])
        other = self.job("Try something", scope="workroom", direct=True)
        else_ = self.job("Build theirs", scope="workroom", direct=True, assignment={"id": "a-0b0b0b", "name": "B"})
        self.assertEqual((one["state"], two["state"], other["state"]), ("done", "done", "done"))
        self.assertEqual(one["room"]["id"], two["room"]["id"])
        self.assertEqual(len({one["room"]["id"], other["room"]["id"], else_["room"]["id"]}), 3)
        rooms = self.d._rooms()
        self.assertEqual((rooms.get(one["room"]["id"])["assignment"], rooms.get(one["room"]["id"])["name"]),
                         ("a-0a0a0a", "Parts inventory"))
        self.assertIsNone(rooms.get(other["room"]["id"]).get("assignment"))
        self.assertEqual(rooms.find(None)["id"], other["room"]["id"])       # the scratch room is still the scratch room
        self.assertEqual(sorted(p.name for p in Path(one["room"]["work"]).glob("*.py")),
                         sorted(f"made-by-{t['id']}.py" for t in (one, two)))
        # not from the page's own submit: only a brief the manager wrote can name an assignment
        loose = self.d.submit("Build it", scope="workroom", assignment=mine, deep=True)
        self.assertEqual((loose["_req"]["assignment"], loose["_req"]["deep"]), (None, False))

    def test_planning_and_checking_get_the_stronger_model_and_a_room_still_waits_at_level_0(self):
        plain = self.job("Read this", direct=True)
        deep = self.job("Plan this", direct=True, deep=True, func=assign.FUNCS["plan"])
        self.assertEqual((plain["plan"]["model"], deep["plan"]["model"]), ("haiku", "sonnet"))
        self.d.settings["level"] = 0
        held = self.job("Build part one", scope="workroom", direct=True, func=assign.FUNCS["build"],
                        assignment={"id": "a-0c0c0c", "name": "C"}, actor="device:phone", route="lan")
        self.assertEqual(held["state"], "needs_approval")
        self.assertEqual([r for r in self.d._rooms().list() if r.get("assignment") == "a-0c0c0c"], [])

    def test_an_unrun_last_step_is_on_the_job_and_a_part_is_not_told_to_the_owner_one_by_one(self):
        told = []

        class Persona:
            def report(self, asked, result):
                told.append(asked)
                return None

            def record(self, *a, **k):
                return None
        self.d._persona = lambda: Persona()
        run = self.d._run_claude

        def about_to(task, prompt, model, scope, target, cwd, transcript, res):
            run(task, prompt, model, scope, target, cwd, transcript, res)
            res["unrun"] = True
        plain = self.job("Read this", direct=True)
        self.assertEqual((told, plain.get("unrun")), (["Read this"], None))
        part = self.job("Read part one", direct=True, func=assign.FUNCS["research"],
                        assignment={"id": "a-0d0d0d", "name": "D"})
        self.assertEqual((part["state"], told), ("done", ["Read this"]))    # the persona was not asked to retell it
        self.d._run_claude = about_to
        t = self.job("Test part two", direct=True, func=assign.FUNCS["test"], assignment={"id": "a-0d0d0d", "name": "D"})
        self.assertEqual((t["state"], t["unrun"]), ("done", True))
        self.assertIn("a step was only written out and did not run", t["status"])

    def test_a_whole_assignment_through_the_real_dispatcher_and_saved_as_a_project(self):
        run = assign._Desk._run
        assign._Desk._run = lambda desk, app, a, wait=0.02: run(desk, app, a, wait)
        try:
            code, a = call(self.app, "POST", "/api/crew/assign/start", {"goal": GOAL, "name": "Parts inventory"})
            self.assertEqual(code, 200, a)
            self.assertTrue(wait_for(lambda: assign._desk.all()[0]["state"] != "running", 20), assign._desk.all()[0])
        finally:
            assign._Desk._run = run
        a = assign._desk.all()[0]
        self.assertEqual((a["state"], [p["state"] for p in a["parts"]]), ("done", ["done"] * 5), a["note"])
        self.assertEqual([r["scope"] for r in self.ran], ["read", "read", "workroom", "workroom", "workroom"])
        room = self.d._rooms().get(a["room"]["id"])
        self.assertEqual((room["assignment"], room["source"]), (a["id"], None))
        self.assertTrue(all(r["cwd"] == room["work"] for r in self.ran[2:]))
        self.assertIn("Create and change files only inside " + room["work"], self.ran[2]["prompt"])
        # saving it out: at the PC or over Tailscale, into a new folder, never over one that is there
        for route in ("lan", "web"):
            self.assertEqual(call(self.app, "POST", "/api/crew/assign/save", {"id": a["id"]}, route=route)[0], 403)
        self.d.settings["remote_max_scope"] = "workroom"
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/save", {"id": a["id"]}, route="tailscale")[0], 403)
        self.d.settings["remote_max_scope"] = "machine"
        (_tmp / "kept" / "Parts-inventory").mkdir()
        code, body = call(self.app, "POST", "/api/crew/assign/save", {"id": a["id"]}, route="tailscale")
        self.assertEqual((code, "already there" in body["error"]), (409, True))
        self.assertEqual(list((_tmp / "kept" / "Parts-inventory").iterdir()), [])
        code, body = call(self.app, "POST", "/api/crew/assign/save", {"id": a["id"], "name": "Inventory 2"},
                          route="tailscale")
        self.assertEqual(code, 200, body)
        dest = _tmp / "kept" / "Inventory-2"
        self.assertEqual(body["saved"]["path"], str(dest))
        self.assertEqual(sorted(p.name for p in dest.iterdir()), sorted(f"made-by-{r['id']}.py" for r in self.ran[2:]))
        self.assertTrue(Path(room["work"], "node_modules", "big.js").is_file())     # the room is left as it was
        self.assertEqual(call(self.app, "POST", "/api/crew/assign/save", {"id": a["id"], "name": "Again"})[0], 409)
        self.assertEqual(entries("assign.saved")[-1]["data"]["path"], str(dest))


if __name__ == "__main__":
    unittest.main()
