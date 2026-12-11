"""The Agents page's routes: limits and model choices, who may change them, the video workflow and its drafts.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
Everything is written to a temporary folder. No studio, no Ollama and no agent is started: the studio is a table of
canned answers and the agent is a thread that writes a result.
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
from cbm import capacity, config, crew, dispatch, hub, modelpick, studio  # noqa: E402

GB = capacity.GB
_real = (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get, crew._studio)
_tmp = None
INFO = [{"name": "small:9b", "size": 6 * GB, "params": "9.7B", "caps": ["completion", "tools"]},
        {"name": "coder:14b", "size": 8 * GB, "params": "14.8B", "caps": ["completion", "tools"]},
        {"name": "plain:14b", "size": 8 * GB, "params": "14.8B", "caps": ["completion", "tools"]}]
ANSWER = """TITLES:
1. I Put a 15 Ah Pack in BiMo
2. "BiMo Gets a Real Battery"
- The Battery Swap That Doubled BiMo's Range
**DESCRIPTION:**
BiMo ran out of power on every outing. This is the fix.

What is covered:
- the pack
## Chapters
00:00 The problem
01:10 Wiring the BMS
TAGS: bimo, robot battery , lifepo4,
Thumbnail text:
DOUBLE THE RANGE
PINNED COMMENT: What should BiMo carry next?
SHORTS:
- The first drive: "it actually moves"
"""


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


class _App:
    def __init__(self, d):
        self.cfg = d.cfg


def new_app(**dispatch_cfg):
    d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": [], "dispatch": dispatch_cfg})
    d.settings.update(pc_control="ask", level=1, remote_max_scope="machine", executor="auto")
    d.availability = lambda: {"claude": {"available": True, "why": ""}, "gemini": {"available": True, "why": ""},
                              "local": {"available": True, "why": "", "models": [m["name"] for m in INFO],
                                        "tools": [m["name"] for m in INFO], "info": INFO}}
    d.projects = lambda: {}
    d._hub_consider = lambda kind: None
    dispatch.get = lambda cfg: d
    return _App(d), d


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    dispatch.elevate.get = lambda cfg: _Elevation()
    dispatch._http = lambda url, *a, **k: {"models": []}
    capacity.probe = _probe


def tearDownModule():
    config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get, crew._studio = _real
    shutil.rmtree(_tmp, ignore_errors=True)


def ctx(route):
    return {"actor": "local" if route == "local" else "device:phone", "remote": route != "local", "route": route}


def call(app, method, path, body=None, route="tailscale"):
    out = crew.routes(app)[(method, path)](app, body or {}, ctx(route))
    return out if isinstance(out, tuple) else (200, out)


def wait_for(cond, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


class Limits(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(_tmp / "crew", ignore_errors=True)
        self.app, self.d = new_app()

    def test_the_overview_says_what_runs_what_waits_and_who_may_change_it(self):
        code, body = call(self.app, "GET", "/api/crew")
        self.assertEqual(code, 200)
        self.assertEqual({k: v["value"] for k, v in body["limits"].items()},
                         {"total": 8, "claude": 6, "gemini": 4, "local": 4})
        self.assertTrue(all(v["auto"] and not v["mine"] for v in body["limits"].values()))
        self.assertEqual((body["can_change"], body["waiting"], body["jobs"]), (True, 0, []))
        self.assertFalse(call(self.app, "GET", "/api/crew", route="lan")[1]["can_change"])

    def test_a_limit_set_here_is_in_force_at_once_and_says_who_set_it(self):
        pumped = []
        self.d._pump = lambda: pumped.append(1)
        code, body = call(self.app, "POST", "/api/crew/limits", {"total": 3, "local": 2})
        self.assertEqual(code, 200)
        self.assertEqual((body["limits"]["total"]["value"], body["limits"]["local"]["value"]), (3, 2))
        self.assertTrue(body["limits"]["total"]["mine"] and not body["limits"]["total"]["auto"])
        self.assertEqual(self.d.limits()["why"]["total"], crew.BY_PAGE)
        self.assertEqual(self.d.limits()["claude"], 3)              # an automatic limit follows the total down
        self.assertEqual(pumped, [1])
        self.app, self.d = new_app()                                # a restart: the choice is still there
        crew.apply(self.app.cfg)
        self.assertEqual(self.d.limits()["total"], 3)
        body = call(self.app, "POST", "/api/crew/limits", {"total": "auto"})[1]
        self.assertEqual((body["limits"]["total"]["value"], body["limits"]["total"]["auto"]), (8, True))
        self.assertEqual(body["limits"]["local"]["value"], 2)       # the other one was not touched

    def test_auto_hands_a_limit_back_to_config_json_not_to_nothing(self):
        self.app, self.d = new_app(limits={"total": 5})
        call(self.app, "POST", "/api/crew/limits", {"total": 2})
        self.assertEqual(self.d.limits()["total"], 2)
        call(self.app, "POST", "/api/crew/limits", {"total": "auto"})
        self.assertEqual((self.d.limits()["total"], self.d.limits()["why"]["total"]), (5, "set in config.json"))

    def test_limits_have_a_floor_a_ceiling_and_ollamas_own(self):
        for body in ({"total": 0}, {"total": 13}, {"claude": True}, {"gemini": "many"}, {"local": 5}, {"local": 2.5}):
            self.assertEqual(call(self.app, "POST", "/api/crew/limits", body)[0], 400, body)
        self.assertIn("OLLAMA_NUM_PARALLEL", call(self.app, "POST", "/api/crew/limits", {"local": 5})[1]["error"])
        self.assertEqual(self.d.limits()["total"], 8)

    def test_only_the_pc_and_tailscale_change_anything(self):
        for route in ("lan", "web", None, "something-new"):
            for path, body in (("/api/crew/limits", {"total": 2}), ("/api/crew/models", {"mode": "fixed"}),
                               ("/api/crew/models", {"kind": "code", "model": "plain:14b"})):
                code, out = call(self.app, "POST", path, body, route=route)
                self.assertEqual(code, 403, (route, path))
                self.assertIn("Tailscale", out["error"])
        self.assertEqual(self.d.limits()["total"], 8)
        self.assertFalse((_tmp / "crew" / "settings.json").exists())
        self.assertEqual(call(self.app, "POST", "/api/crew/limits", {"total": 2}, route="local")[0], 200)

    def test_the_internet_is_switched_at_the_pc_and_nowhere_else(self):
        self.assertTrue(call(self.app, "GET", "/api/crew")[1]["control"]["web"])
        for route in ("tailscale", "lan", "web"):
            self.assertEqual(call(self.app, "POST", "/api/crew/internet", {"on": False}, route=route)[0], 403)
        self.assertTrue(self.d._web())
        self.assertEqual(call(self.app, "POST", "/api/crew/internet", {"on": "no"}, route="local")[0], 400)
        code, o = call(self.app, "POST", "/api/crew/internet", {"on": False}, route="local")
        self.assertEqual((code, o["control"]["web"], o["control"]["web_can_change"], self.d._web()),
                         (200, False, True, False))
        self.assertFalse(call(self.app, "GET", "/api/crew", route="tailscale")[1]["control"]["web_can_change"])
        call(self.app, "POST", "/api/crew/internet", {"on": True}, route="local")

    def test_the_state_every_page_polls_carries_counts_only(self):
        self.assertEqual(crew.state(self.app), {"running": 0, "waiting": 0, "workflows": 0, "assignments": 0,
                                                "practice": False, "harness": False, "notes_offered": 0,
                                                "schedules": 0, "services_down": 0, "asks": [],
                                                "desktop_held": False})

    def test_a_waiting_program_request_shows_as_its_id_and_nothing_else(self):
        from cbm import programs
        waiting = [{"id": "p-1a2b3c4d", "task": "t-1", "program": "git", "severity": "high", "line": "git push"}]
        with mock.patch.object(programs, "waiting", lambda: waiting):
            self.assertEqual(crew.state(self.app)["asks"], ["p-1a2b3c4d"])


class Models(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(_tmp / "crew", ignore_errors=True)
        self.app, self.d = new_app()

    def test_a_model_settled_for_a_kind_is_the_one_picked(self):
        code, body = call(self.app, "GET", "/api/crew/models")
        self.assertEqual((code, body["mode"], body["pins"]), (200, "auto", {}))
        self.assertEqual(body["picks"]["code"]["model"], "coder:14b")
        self.assertEqual(set(body["picks"]), set(modelpick.KINDS))
        body = call(self.app, "POST", "/api/crew/models", {"kind": "code", "model": "plain:14b"})[1]
        self.assertEqual(body["picks"]["code"]["model"], "plain:14b")
        self.assertEqual(body["pins"], {"code": {"model": "plain:14b", "mine": True}})
        body = call(self.app, "POST", "/api/crew/models", {"kind": "code", "model": None})[1]
        self.assertEqual((body["picks"]["code"]["model"], body["pins"]), ("coder:14b", {}))

    def test_only_an_installed_model_and_a_real_kind(self):
        for body in ({"kind": "code", "model": "not-here:1b"}, {"kind": "poetry", "model": "plain:14b"},
                     {"mode": "sometimes"}, {"kind": "code", "model": "plain:14b; rm -rf"}):
            self.assertEqual(call(self.app, "POST", "/api/crew/models", body)[0], 400, body)

    def test_a_writing_job_is_not_given_to_the_coding_model(self):
        for text in ("Draft a YouTube title and description for the BiMo battery build video",
                     "Write a script for the next video about the cyberdeck",
                     "Edit the camera 2 take and cut the dead air",
                     "Suggest five thumbnail ideas for the radar detector episode"):
            self.assertEqual(modelpick.kind_of(text, "read"), "writing", text)
        self.assertEqual(modelpick.kind_of("fix the bug in the video uploader function", "read"), "code")
        self.assertEqual(modelpick.kind_of("fix the video player", "workroom"), "code")
        self.assertEqual(modelpick.kind_of("what is in this video screenshot.png", "read"), "vision")
        self.assertEqual(self.d.picks()["writing"]["model"], "plain:14b")
        self.assertEqual(hub.SAME_AS["writing"], "general")         # no second look at the Hub, no second offer

    def test_a_model_the_dispatcher_offers_by_itself_always_waits_for_the_owner(self):
        self.d.settings.update(level=3, pc_control="auto")
        self.assertTrue(self.d._auto("machine", "local"))
        self.assertFalse(self.d._auto("machine", "dispatcher"))
        self.assertFalse(self.d._auto("workroom", "dispatcher"))


class Direct(unittest.TestCase):
    def test_a_brief_sent_as_it_is_meets_no_router_and_reads(self):
        app, d = new_app()
        d._route = lambda task: self.fail("the router was asked")
        ran = []
        d._run = lambda task: (ran.append(task["plan"]), d._update(task, "done", "Done", "done", result="ok",
                                                                    ended=time.time()))
        task = d.submit("Draft the YouTube package for the episode \"x\".", scope="admin", executor="local",
                        direct=True)
        self.assertTrue(wait_for(lambda: task["state"] == "done"))
        self.assertEqual((ran[0]["scope"], ran[0]["router"], ran[0]["task_kind"]), ("read", "the Agents page", "writing"))
        self.assertEqual(ran[0]["model"], "plain:14b")

    def test_one_given_control_of_the_pc_waits_for_the_owner_like_any_job(self):
        app, d = new_app()
        d._route = lambda task: self.fail("the router was asked")
        d._run = lambda task: self.fail("it ran without an approval")
        task = d.submit("Draft the YouTube package for the episode \"x\".", scope="machine", executor="claude",
                        direct=True)
        self.assertTrue(wait_for(lambda: task["state"] == "needs_approval"))
        self.assertEqual((task["plan"]["scope"], task["plan"]["target"]), ("machine", "this PC"))
        over_lan = d.submit("Draft the YouTube package for the episode \"x\".", scope="machine", executor="claude",
                            direct=True, route="lan", actor="device:phone")
        self.assertTrue(wait_for(lambda: over_lan["state"] == "failed"))
        self.assertIn("Tailscale", over_lan["error"])
        d.deny(task["id"], {"actor": "local", "route": "local"})       # nothing is left waiting for the next test


EPISODES = {"episodes": [{"name": "BiMo battery", "topic": "Fitting the 15 Ah pack", "status": "editing",
                          "plan": {"beats": [{"title": "The problem"}, {"title": "Wiring the BMS"}]}}],
            "current": "BiMo battery"}
TAKES = {"takes": [{"id": 1, "source": "fold7", "beat": 0, "transcript": "BiMo dies after twenty minutes. " * 40},
                   {"id": 2, "source": "glasses", "beat": 1, "transcript": "Red to B plus, black to B minus."},
                   {"id": 3, "source": "mic", "beat": 1, "transcript": ""}]}
CUT = {"clips": [{"beat": 0, "in": 0, "out": 70}, {"beat": 0, "in": 5, "out": 10}, {"beat": 1, "in": 0, "out": 30}]}


class _Studio:
    """Scrapwired Studio as a table: what was asked, and jobs that finish on the second look."""

    def __init__(self, fail=None):
        self.asked, self.looks, self.fail = [], {}, fail

    def __call__(self, app, method, path, body=None, timeout=20):
        self.asked.append((method, path.split("?")[0], body))
        bare = path.split("?")[0]
        if bare == "/api/episodes":
            return EPISODES
        if bare == "/api/takes":
            return TAKES
        if bare == "/api/editor/cut":
            return CUT
        if bare == "/api/editor/metadata":
            return {"titles": ["A first pass"]}
        if method == "POST" and bare.startswith("/api/editor/"):
            return {"id": "job-" + bare.rsplit("/", 1)[1], "status": "queued"}
        if bare.startswith("/api/jobs/"):
            kind = bare.rsplit("-", 1)[1]
            self.looks[kind] = self.looks.get(kind, 0) + 1
            if kind == self.fail:
                return {"status": "error", "result": {"error": "no kept takes with files for this episode"}, "log": ""}
            if self.looks[kind] < 2:
                return {"status": "running", "progress": 0.5, "log": "12:00:01 working\n"}
            return {"status": "done", "progress": 1.0, "log": "12:00:01 working\n12:00:02 done\n"}
        raise AssertionError(f"the studio was asked something else: {method} {path}")


class _Agent:
    """Stands in for the dispatcher: a job is 'run' by a thread that writes the answer."""

    def __init__(self, answer=ANSWER, state="done"):
        self.lock, self.sent, self.cancelled = threading.RLock(), [], []
        self.answer, self.end = answer, state
        self.tasks, self.pc, self.web = {}, "ask", True
        self.second = None      # (state, answer) of the job filed again when the first agent asks for more access

    @staticmethod
    def _via(ctx):
        return ctx.get("route") or "local"

    def _pc(self):
        return self.pc

    def _web(self):
        return self.web

    def submit(self, text, **kw):
        task = {"id": "t-abc123", "state": "planning", "status": "Planning", "text": text, "result": None,
                "plan": {"executor": "local", "model": "plain:14b"}}
        self.sent.append((text, kw))
        self.tasks[task["id"]] = task

        def run():
            time.sleep(0.05)
            with self.lock:
                if task["state"] != "planning":
                    return
                if self.second:         # the agent said read was too small: the same job, filed again
                    state, answer = self.second
                    after = {"id": "t-def456", "state": "needs_approval", "result": None,
                             "status": "Waiting for approval: machine access to this PC",
                             "plan": {"executor": "local", "model": "coder:14b"}}
                    self.tasks[after["id"]] = after
                    task["raised_to"] = after["id"]
                task.update(state=self.end, status="Done" if self.end == "done" else "Failed: no local model",
                            result=self.answer)
            if self.second:
                time.sleep(0.1)
                with self.lock:
                    after.update(state=state, status="Done" if state == "done" else "Denied", result=answer)
        threading.Thread(target=run, daemon=True).start()
        return task

    def cancel(self, task_id, ctx):
        self.cancelled.append(task_id)


class Video(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(_tmp / "crew", ignore_errors=True)
        self.app, _ = new_app()
        self.studio, self.agent = _Studio(), _Agent()
        crew._studio = self.studio
        dispatch.get = lambda cfg: self.agent
        studio._cache.update(online=True, error=None)
        crew._video = crew._Video()
        self._run = crew._Video._run
        crew._Video._run = lambda v, app, flow, wait=0.01: self._run(v, app, flow, wait)

    def tearDown(self):
        wait_for(lambda: not crew._video.live(), 4)     # a workflow still running would send to the next test's agent
        crew._Video._run = self._run
        studio._cache.update(online=False, error="not checked yet")

    def flow(self, body, seconds=6.0):
        code, flow = call(self.app, "POST", "/api/crew/video/run", body, route="lan")
        self.assertEqual(code, 200, flow)
        self.assertTrue(wait_for(lambda: not crew._video.live(), seconds))
        return crew._video.all(body["episode"])[0]

    def test_the_whole_workflow_ends_in_a_draft_the_owner_can_edit(self):
        flow = self.flow({"episode": "BiMo battery", "notes": "mention the fuse"})
        self.assertEqual((flow["state"], [s["state"] for s in flow["steps"]]), ("done", ["done"] * 4))
        posted = [(p, b) for m, p, b in self.studio.asked if m == "POST"]
        self.assertEqual(posted, [("/api/editor/transcribe", {"episode": "BiMo battery"}),
                                  ("/api/editor/rough_cut", {"render": True, "episode": "BiMo battery"}),
                                  ("/api/editor/titles", {"episode": "BiMo battery"})])
        text, kw = self.agent.sent[0]
        self.assertLessEqual(len(text), dispatch.MAX_TEXT)
        self.assertIn("The owner adds: mention the fuse", text)
        self.assertIn("00:00 The problem\n01:15 Wiring the BMS", text)
        self.assertIn("Red to B plus", text)                       # a short take is not crowded out by a long one
        self.assertEqual((kw["scope"], kw["direct"], kw["actor"], kw["route"]), ("read", True, "device:phone", "lan"))
        d = call(self.app, "GET", "/api/crew/video", {"episode": "BiMo battery"}, route="lan")[1]
        f = d["draft"]["fields"]
        self.assertEqual(f["titles"], ["I Put a 15 Ah Pack in BiMo", "BiMo Gets a Real Battery",
                                       "The Battery Swap That Doubled BiMo's Range"])
        self.assertEqual((f["title"], f["tags"]), ("I Put a 15 Ah Pack in BiMo", ["bimo", "robot battery", "lifepo4"]))
        self.assertTrue(f["description"].startswith("BiMo ran out of power") and "- the pack" in f["description"])
        self.assertEqual((f["chapters"], f["thumbnail"]), ("00:00 The problem\n01:10 Wiring the BMS", ["DOUBLE THE RANGE"]))
        self.assertEqual(f["pinned"], "What should BiMo carry next?")
        self.assertEqual(f["shorts"], ['The first drive: "it actually moves"'])     # a quote inside a line is kept
        self.assertEqual(d["facts"], {"takes": 3, "transcribed": 2, "clips": 3, "seconds": 105, "metadata": True})
        code, saved = call(self.app, "POST", "/api/crew/video/draft",
                           {"episode": "BiMo battery", "fields": {"title": "x" * 300, "tags": "a\nb\n", "pinned": "Hi"}},
                           route="web")
        self.assertEqual((code, len(saved["fields"]["title"]), saved["fields"]["tags"], saved["fields"]["pinned"]),
                         (200, 100, ["a", "b"], "Hi"))
        self.assertEqual(saved["fields"]["titles"], f["titles"])    # what was not sent is kept
        self.assertEqual(saved["edited_by"], "device:phone")

    def test_a_step_the_studio_cannot_do_stops_the_rest(self):
        self.studio.fail = "rough_cut"
        flow = self.flow({"episode": "BiMo battery"})
        self.assertEqual((flow["state"], [s["state"] for s in flow["steps"]]),
                         ("failed", ["done", "failed", "skipped", "skipped"]))
        self.assertIn("no kept takes", flow["error"])
        self.assertEqual(self.agent.sent, [])

    def test_only_the_steps_asked_for_and_an_answer_without_headings_is_kept(self):
        self.agent.answer = "Here is a title: BiMo's new battery"
        flow = self.flow({"episode": "BiMo battery", "steps": ["draft", "bake a cake"]})
        self.assertEqual([(s["key"], s["state"]) for s in flow["steps"]], [("draft", "done")])
        self.assertEqual([m for m, _, _ in self.studio.asked if m == "POST"], [])
        d = crew.draft("BiMo battery")
        self.assertEqual((d["headings"], d["fields"]["description"]), (False, "Here is a title: BiMo's new battery"))

    def test_an_agent_that_fails_fails_the_step_with_its_reason(self):
        self.agent.end = "failed"
        flow = self.flow({"episode": "BiMo battery", "steps": ["draft"]})
        self.assertEqual((flow["state"], flow["error"]), ("failed", "Failed: no local model"))
        self.assertIsNone(crew.draft("BiMo battery"))

    def test_what_cannot_be_started(self):
        for body, code in (({"episode": ""}, 400), ({"episode": "No such episode"}, 404),
                           ({"episode": "a/../b"}, 400), ({"episode": "BiMo battery", "steps": ["nothing"]}, 400)):
            self.assertEqual(call(self.app, "POST", "/api/crew/video/run", body)[0], code, body)
        studio._cache.update(online=False)
        code, out = call(self.app, "POST", "/api/crew/video/run", {"episode": "BiMo battery"})
        self.assertEqual(code, 409)
        self.assertIn("not running", out["error"])
        view = call(self.app, "GET", "/api/crew/video")[1]
        self.assertEqual((view["studio"]["online"], view["episodes"]), (False, []))

    def test_the_drafting_agent_is_given_what_was_chosen_and_the_pc_only_where_it_may_be(self):
        body = {"episode": "BiMo battery", "steps": ["draft"], "access": "machine"}
        code, out = call(self.app, "POST", "/api/crew/video/run", body, route="lan")
        self.assertEqual(code, 403, out)
        self.agent.pc = "off"
        self.assertEqual(call(self.app, "POST", "/api/crew/video/run", body, route="tailscale")[0], 409)
        self.assertEqual(self.agent.sent, [])
        self.agent.pc = "ask"
        code, flow = call(self.app, "POST", "/api/crew/video/run", body, route="tailscale")
        self.assertEqual((code, flow["access"]), (200, "machine"))
        self.assertTrue(wait_for(lambda: not crew._video.live()))
        self.assertEqual(self.agent.sent[0][1]["scope"], "machine")
        view = call(self.app, "GET", "/api/crew/video", {"episode": "BiMo battery"}, route="lan")[1]["access"]
        self.assertEqual([(c["key"], bool(c["off"])) for c in view["choices"]],
                         [("read", False), ("workroom", False), ("machine", True)])
        self.assertEqual(call(self.app, "POST", "/api/crew/video/run",       # an unknown choice is read
                              {"episode": "BiMo battery", "steps": ["draft"], "access": "everything"})[1]["access"], "read")

    def test_an_agent_that_asks_for_more_is_waited_for_and_its_second_run_is_the_draft(self):
        self.agent.answer = "I could not open the footage.\nNEEDS MORE ACCESS: machine - to run ffprobe on the takes"
        self.agent.second = ("done", ANSWER)
        flow = self.flow({"episode": "BiMo battery", "steps": ["draft"]})
        self.assertEqual((flow["state"], flow["steps"][0]["task"]), ("done", "t-def456"))
        d = crew.draft("BiMo battery")
        self.assertEqual((d["task"], d["headings"], d["agent"]), ("t-def456", True, "local coder:14b"))

    def test_when_the_owner_says_no_to_more_the_first_answer_is_what_is_kept(self):
        self.agent.answer = ANSWER + "\nNEEDS MORE ACCESS: machine - to check the render"
        self.agent.second = ("denied", None)
        flow = self.flow({"episode": "BiMo battery", "steps": ["draft"]})
        self.assertEqual(flow["state"], "done")
        d = crew.draft("BiMo battery")
        self.assertEqual((d["task"], d["fields"]["title"]), ("t-abc123", "I Put a 15 Ah Pack in BiMo"))
        self.agent.answer = "I could not open the footage.\nNEEDS MORE ACCESS: machine - to run ffprobe"
        flow = self.flow({"episode": "BiMo battery", "steps": ["draft"]})      # nothing was drafted the first time
        self.assertEqual(flow["state"], "failed")
        self.assertIn("asked for more access", flow["error"])
        self.assertEqual(crew.draft("BiMo battery")["task"], "t-abc123")        # the earlier draft is still there

    def test_the_brief_says_the_internet_may_be_searched_only_while_it_is_on(self):
        self.flow({"episode": "BiMo battery", "steps": ["draft"]})
        self.assertIn("search the internet", self.agent.sent[0][0])
        self.agent.web = False
        self.flow({"episode": "BiMo battery", "steps": ["draft"]})
        self.assertNotIn("search the internet", self.agent.sent[1][0])

    def test_a_workflow_cut_short_by_a_restart_says_so(self):
        crew.index._write_json(_tmp / "crew" / "workflows.json", [
            {"id": "w-1", "episode": "BiMo battery", "state": "running",
             "steps": [{"key": "transcribe", "state": "running", "detail": "50%"}]}])
        crew._video.load()
        flow = crew._video.all()[0]
        self.assertEqual((flow["state"], flow["steps"][0]["state"]), ("failed", "failed"))
        self.assertEqual(crew._video.live(), [])


class Reading(unittest.TestCase):
    def test_chapters_start_where_each_beat_starts_in_the_cut(self):
        rows, seconds = crew.chapters_from(CUT, [{"title": "The problem"}, {}])
        self.assertEqual((rows, seconds), (["00:00 The problem", "01:15 beat 1"], 105.0))
        self.assertEqual(crew.chapters_from({}, []), ([], 0.0))
        self.assertEqual(crew.chapters_from({"clips": [{"beat": None, "in": "x"}, "junk"]}, [])[0], [])


if __name__ == "__main__":
    unittest.main()
