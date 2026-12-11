"""The dispatcher's slots: how many jobs of each kind run at once, who talks to Ollama, and the download job.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
"""
import io
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import capacity, config, dispatch, hub  # noqa: E402

GB = capacity.GB
_real = (config.DATA, dispatch.elevate.get, dispatch._http, dispatch._OPENER, capacity.probe, hub.resolve)
_tmp = None

INFO = [{"name": "small:9b", "size": 6 * GB, "params": "9.7B", "caps": ["completion", "tools"]},
        {"name": "coder:14b", "size": 8 * GB, "params": "14.8B", "caps": ["completion", "tools"]},
        {"name": "huge:27b", "size": 17 * GB, "params": "27.3B", "caps": ["completion", "tools"]},
        {"name": "talker:14b", "size": 8 * GB, "params": "14.8B", "caps": ["completion"]}]
SPEC = {"repo": "bartowski/New-Coder-14B-GGUF", "quant": "Q4_K_M", "name": "hf.co/bartowski/New-Coder-14B-GGUF:Q4_K_M",
        "file": "New-Coder-14B-Q4_K_M.gguf", "size": 8 * GB, "params": 14.8, "caps": ["completion", "tools"],
        "downloads": 1234, "publisher": "bartowski", "created": "2026-09-01", "need": 9 * GB, "fits": True,
        "template_known": True}


class _Elevation:
    listeners = []

    def ready(self):
        return False, "not in this test"


def _probe(cfg, fresh=False):
    return {"threads": 16, "card": "test card",
            "memory": {"ram_total": 64 * GB, "ram_free": 32 * GB, "commit_limit": 84 * GB, "commit_free": 20 * GB},
            "vram": {"total": 16 * GB, "known": True, "used": 5 * GB, "ours": 0, "servers": 0, "others": 5 * GB,
                     "spilled": 0, "holders": []},
            "ollama": {"parallel": 1, "source": "test", "runners": []}}


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    dispatch.elevate.get = lambda cfg: _Elevation()
    dispatch._http = lambda url, *a, **k: {"models": []}
    capacity.probe = _probe
    hub.resolve = lambda repo, quant=None, budget=None, slots=1: dict(SPEC, repo=repo)


def tearDownModule():
    config.DATA, dispatch.elevate.get, dispatch._http, dispatch._OPENER, capacity.probe, hub.resolve = _real
    shutil.rmtree(_tmp, ignore_errors=True)


def wait_for(cond, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def new_dispatcher(**dispatch_cfg):
    d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": [], "dispatch": dispatch_cfg})
    d.settings.update(pc_control="ask", level=1, remote_max_scope="machine", executor="auto")
    d.availability = lambda: {"claude": {"available": True, "why": ""},
                              "gemini": {"available": True, "why": ""},
                              "local": {"available": True, "why": "", "models": [m["name"] for m in INFO],
                                        "tools": [m["name"] for m in INFO if "tools" in m["caps"]], "info": INFO}}
    d.projects = lambda: {}
    d._hub_consider = lambda kind: None
    return d


class Gate(unittest.TestCase):
    def test_jobs_on_the_same_model_share_ollama_up_to_its_slots(self):
        g = dispatch._Gate()
        a, b, c = g.join("m1"), g.join("m1"), g.join("m1")
        self.assertTrue(g.enter(a, 2, 0))
        self.assertTrue(g.enter(b, 2, 0))
        self.assertFalse(g.enter(c, 2, 0))
        g.leave()
        self.assertTrue(g.enter(c, 2, 0))

    def test_one_slot_is_one_job_at_a_time(self):
        g = dispatch._Gate()
        a, b = g.join("m1"), g.join("m1")
        self.assertTrue(g.enter(a, 1, 0))
        self.assertFalse(g.enter(b, 1, 0))

    def test_another_model_waits_until_ollama_is_empty_and_is_not_overtaken(self):
        g = dispatch._Gate()
        a = g.join("m1")
        self.assertTrue(g.enter(a, 4, 0))
        other, late = g.join("m2"), g.join("m1")
        self.assertFalse(g.enter(other, 4, 0))
        self.assertFalse(g.enter(late, 4, 0))            # there is room for it, but m2 came first
        g.leave()
        self.assertTrue(g.enter(other, 4, 0))
        self.assertFalse(g.enter(late, 4, 0))
        g.leave()
        self.assertTrue(g.enter(late, 4, 0))

    def test_a_cancelled_job_leaves_the_line(self):
        g = dispatch._Gate()
        a = g.join("m1")
        self.assertTrue(g.enter(a, 1, 0))
        gone, next_ = g.join("m2"), g.join("m1")
        g.drop(gone)
        g.leave()
        self.assertTrue(g.enter(next_, 1, 0))

    def test_a_waiter_is_woken_when_the_slot_frees(self):
        g = dispatch._Gate()
        a, b = g.join("m1"), g.join("m1")
        g.enter(a, 1, 0)
        got = []
        t = threading.Thread(target=lambda: got.append(g.enter(b, 1, 5.0)))
        t.start()
        time.sleep(0.05)
        g.leave()
        t.join(2)
        self.assertEqual(got, [True])


class Slots(unittest.TestCase):
    def setUp(self):
        self.d = new_dispatcher()
        self.d.limits = lambda: {"total": 3, "claude": 2, "gemini": 1, "local": 1, "why": {}}
        self.release, self.started = threading.Event(), []

        def run(task):
            self.started.append(task["id"])
            self.release.wait(5)
        self.d._run = run
        self.n = 0

    def tearDown(self):
        self.release.set()

    def queue(self, executor, kind=None):
        self.n += 1
        t = {"id": f"t-{executor[:2]}{self.n:03d}", "text": "do it", "source": "text", "actor": "local",
             "route": "local", "created": 1.0, "updated": 1.0, "state": "planning", "status": "", "events": [],
             "plan": {"scope": "read", "target": "D:", "executor": executor, "model": "m", "kind": kind,
                      "pull": {"name": "hf.co/a/b:Q4_K_M"}}, "grant": None, "error": None,
             "_req": {}, "_grant_used": False}
        self.d.tasks[t["id"]] = t
        self.d.order.append(t["id"])
        self.d._enqueue(t)
        return t

    def running(self):
        return list(self.started)

    def test_each_kind_of_agent_has_its_own_limit(self):
        c1, c2, c3 = self.queue("claude"), self.queue("claude"), self.queue("claude")
        self.assertTrue(wait_for(lambda: len(self.started) == 2))
        self.assertEqual(sorted(self.started), [c1["id"], c2["id"]])
        self.assertEqual(self.d.pending, [c3["id"]])
        self.assertIn("Claude Code is running its limit of 2", c3["status"])

    def test_a_full_kind_does_not_hold_back_another_kind(self):
        self.queue("claude"), self.queue("claude")
        held = self.queue("claude")
        g = self.queue("gemini")
        self.assertTrue(wait_for(lambda: g["id"] in self.started))
        self.assertNotIn(held["id"], self.started)

    def test_the_total_holds_everything_back(self):
        self.queue("claude"), self.queue("claude"), self.queue("gemini")
        local = self.queue("local")
        self.assertTrue(wait_for(lambda: len(self.started) == 3))
        time.sleep(0.05)
        self.assertNotIn(local["id"], self.started)
        self.assertIn("all 3 agent slots are in use", local["status"])

    def test_a_finished_job_hands_its_slot_to_the_next(self):
        self.queue("claude"), self.queue("claude")
        c3 = self.queue("claude")
        self.assertTrue(wait_for(lambda: len(self.started) == 2))
        self.release.set()
        self.assertTrue(wait_for(lambda: c3["id"] in self.started))
        self.assertTrue(wait_for(lambda: not any(self.d.active.values())))

    def test_the_managers_own_work_is_never_held_back(self):
        self.queue("claude"), self.queue("claude"), self.queue("gemini")
        pull = self.queue("manager", kind="pull")
        self.assertTrue(wait_for(lambda: pull["id"] in self.started))

    def test_a_job_cancelled_while_it_waited_is_dropped(self):
        self.queue("claude"), self.queue("claude")
        c3 = self.queue("claude")
        c3["state"] = "cancelled"
        self.release.set()
        self.assertTrue(wait_for(lambda: not self.d.pending and not any(self.d.active.values())))
        self.assertNotIn(c3["id"], self.started)

    def test_a_job_that_blows_up_gives_its_slot_back(self):
        def boom(task):
            raise ValueError("no")
        self.d._run = boom
        t = self.queue("claude")
        self.assertTrue(wait_for(lambda: t["state"] == "failed"))
        self.assertTrue(wait_for(lambda: not any(self.d.active.values())))


class LocalModel(unittest.TestCase):
    def task(self, text, **req):
        base = {"executor": "local", "model": None, "project": None, "scope": None, "room": None, "pull": None}
        return {"id": "t-loc001", "text": text, "source": "text", "actor": "local", "route": "local", "created": 1.0,
                "updated": 1.0, "state": "planning", "status": "", "events": [], "plan": None, "grant": None,
                "_req": dict(base, **req), "_grant_used": False}

    def test_a_job_gets_the_best_model_that_fits_and_the_plan_says_why(self):
        plan = new_dispatcher()._finish_plan(self.task("fix the bug in the uploader"), {"scope": "workroom"}, "test")
        self.assertEqual((plan["executor"], plan["model"], plan["task_kind"]), ("local", "coder:14b", "code"))
        self.assertIn("Model coder:14b: best fit for a code job", plan["reason"])

    def test_the_model_that_is_larger_than_the_card_is_not_used_even_when_it_is_the_configured_one(self):
        d = new_dispatcher(local_model="huge:27b")
        self.assertEqual(d._local_model(need_tools=True, kind="code"), "coder:14b")
        self.assertEqual(new_dispatcher(local_model="huge:27b", model_pick="fixed")._local_model(need_tools=True),
                         "huge:27b")                                 # the old behaviour is one setting away

    def test_a_model_the_owner_named_is_used_as_named(self):
        plan = new_dispatcher()._finish_plan(self.task("fix the bug", model="huge:27b"), {"scope": "read"}, "test")
        self.assertEqual(plan["model"], "huge:27b")

    def test_a_kind_can_be_settled_in_the_config(self):
        d = new_dispatcher(model_for={"code": "small:9b"})
        self.assertEqual(d._local_model(need_tools=True, kind="code"), "small:9b")
        self.assertEqual(d._local_model(need_tools=True, kind="general"), "coder:14b")

    def test_a_model_without_tools_is_only_picked_to_answer(self):
        d = new_dispatcher()
        self.assertNotEqual(d._local_model(need_tools=True, kind="general"), "talker:14b")
        self.assertEqual(set(d.picks()), {"quick", "general", "code", "reasoning", "vision", "writing"})

    def test_the_hub_is_asked_only_when_a_model_was_picked(self):
        d, asked = new_dispatcher(), []
        d._hub_consider = asked.append
        d._finish_plan(self.task("fix the bug", model="small:9b"), {"scope": "read"}, "test")
        self.assertEqual(asked, [])
        d._finish_plan(self.task("fix the bug"), {"scope": "read"}, "test")
        self.assertEqual(asked, ["code"])


class _Pull:
    """Ollama's /api/pull, as a stream of lines."""

    def __init__(self, lines):
        self.lines, self.asked = lines, []

    def open(self, req, timeout=None):
        self.asked.append(json.loads(req.data.decode()))
        return io.BytesIO(b"".join(json.dumps(x).encode() + b"\n" for x in self.lines))


class Download(unittest.TestCase):
    def setUp(self):
        try:
            (_tmp / "dispatch" / "hub.json").unlink()
        except OSError:
            pass
        self.d = new_dispatcher()
        self.queued = []
        self.d._enqueue = self.queued.append
        self.d._record = lambda *a, **k: None          # no persona in this test

    def planned(self, route="local", actor="local"):
        t = self.d.submit_pull("bartowski/New-Coder-14B-GGUF", actor=actor, route=route, why="Offered for code jobs.")
        self.assertTrue(wait_for(lambda: t["state"] != "planning" or self.queued))
        return t

    def test_a_download_waits_for_the_owner_and_shows_what_it_is(self):
        t = self.planned()
        self.assertEqual(t["state"], "needs_approval")
        plan = t["plan"]
        self.assertEqual((plan["kind"], plan["scope"], plan["executor"], plan["target"]),
                         ("pull", "machine", "manager", "this PC"))
        for part in ("Offered for code jobs.", "8.0 GB from bartowski", "1,234 downloads", "nothing from it is run"):
            self.assertIn(part, plan["reason"])
        self.assertEqual(self.queued, [])

    def test_it_is_refused_over_the_website_and_with_pc_control_off(self):
        t = self.planned(route="web", actor="device:phone")
        self.assertEqual(t["state"], "failed")
        self.assertIn("at the PC or over Tailscale", t["error"])
        self.d.settings["pc_control"] = "off"
        t = self.planned()
        self.assertEqual(t["state"], "failed")
        self.assertIn("switched off", t["error"])

    def test_it_runs_unasked_only_at_full_control(self):
        self.d.settings.update(level=3, pc_control="auto")
        t = self.planned()
        self.assertEqual(self.queued, [t])
        self.assertTrue(t["grant"]["auto"])

    def test_it_cannot_be_approved_as_anything_less(self):
        t = self.planned()
        for scope in ("read", "workroom"):
            with self.assertRaises(dispatch.Refused) as e:
                self.d.approve(t["id"], scope, None, {"actor": "local", "route": "local"})
            self.assertIn("approved as it is, or denied", str(e.exception))
        self.d.approve(t["id"], "machine", None, {"actor": "local", "route": "local"})
        self.assertEqual(self.queued, [t])
        self.assertEqual(t["plan"]["prompt"], SPEC["name"])         # the plan is the listing, not a brief

    def test_a_no_is_remembered_so_it_is_not_offered_again(self):
        t = self.planned()
        self.assertTrue(hub.may_offer(SPEC["repo"]))
        self.d.deny(t["id"], {"actor": "local"})
        self.assertFalse(hub.may_offer(SPEC["repo"]))

    def test_a_name_ollama_could_not_pull_is_never_planned(self):
        hub_resolve = hub.resolve
        hub.resolve = lambda repo, quant=None, budget=None, slots=1: dict(SPEC, name="--config=x", repo=repo)
        try:
            t = self.planned()
        finally:
            hub.resolve = hub_resolve
        self.assertEqual(t["state"], "failed")

    def run_pull(self, lines, scope="machine"):
        t = self.planned()
        t["grant"] = {"scope": scope, "target": "this PC", "by": "local", "at": 1.0, "route": "local"}
        t["state"] = "queued"
        dispatch._OPENER = _Pull(lines)
        self.d._spoken = lambda task, result: {}
        self.d._run(t)
        return t

    def test_an_approved_download_is_pulled_by_ollama_and_reported(self):
        t = self.run_pull([{"status": "pulling manifest"}, {"status": "downloading", "completed": 4 * GB,
                                                            "total": 8 * GB}, {"status": "success"}])
        self.assertEqual(t["state"], "done", t.get("error"))
        self.assertEqual(dispatch._OPENER.asked, [{"model": SPEC["name"], "stream": True}])
        self.assertIn("Downloaded hf.co/bartowski/New-Coder-14B-GGUF:Q4_K_M (8.0 GB)", t["result"])
        self.assertTrue(t["_grant_used"])

    def test_a_download_ollama_refuses_fails_with_its_reason(self):
        t = self.run_pull([{"status": "pulling manifest"}, {"error": "pull model manifest: file does not exist"}])
        self.assertEqual(t["state"], "failed")
        self.assertIn("file does not exist", t["error"])

    def test_a_download_that_stops_short_is_not_called_done(self):
        t = self.run_pull([{"status": "downloading", "completed": 1, "total": 8 * GB}])
        self.assertEqual(t["state"], "failed")
        self.assertIn("ended early", t["error"])

    def test_a_grant_of_less_than_machine_access_downloads_nothing(self):
        t = self.run_pull([{"status": "success"}], scope="workroom")
        self.assertEqual(t["state"], "failed")
        self.assertIn("needs machine access", t["error"])
        self.assertEqual(dispatch._OPENER.asked, [])


class Offer(unittest.TestCase):
    def test_the_best_find_is_offered_once_as_a_download_job(self):
        try:
            (_tmp / "dispatch" / "hub.json").unlink()
        except OSError:
            pass
        d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": []})
        d.settings.update(pc_control="ask", level=1)
        d.availability = lambda: {"local": {"available": True, "info": INFO}}
        item = dict(SPEC, why="a newer generation of coder:14b, which is installed", points=60.0)
        looks, pulls = [], []
        d.hub_suggestions = lambda kind, fresh=False: looks.append(kind) or {"items": [item]}

        def submit_pull(repo, quant=None, actor="local", route="local", why=None, kind=None):
            pulls.append((repo, quant, actor, kind, why))
            return {"id": "t-offer1"}
        d.submit_pull = submit_pull
        d._hub_consider("code")
        self.assertTrue(wait_for(lambda: pulls and not d._hub_busy))
        self.assertEqual(pulls[0][:4], (SPEC["repo"], "Q4_K_M", "dispatcher", "code"))
        self.assertIn("not by a benchmark", pulls[0][4])
        self.assertFalse(hub.may_offer(SPEC["repo"]))
        d._hub_consider("code")                         # the same find again: it was offered already
        self.assertTrue(wait_for(lambda: len(looks) == 2 and not d._hub_busy))
        self.assertEqual(len(pulls), 1)

    def test_nothing_is_offered_when_offers_are_switched_off(self):
        d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": [], "dispatch": {"hub_auto": False}})
        d.hub_suggestions = lambda kind, fresh=False: self.fail("the Hub was asked")
        d._hub_consider("code")
        self.assertEqual(d._hub_busy, set())


if __name__ == "__main__":
    unittest.main()
