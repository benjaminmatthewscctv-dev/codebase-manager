"""Schedules: a job the manager files by itself at set times or every so often.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
Everything is written to a temporary folder, no model is asked and no clock is waited for: the tests say what time
it is. In most tests the dispatcher is a stand-in that takes jobs and lets the test end them; the last class uses
the real dispatcher with its local runner replaced by a function.
"""
import shutil
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import assign, capacity, config, dispatch, schedule, workroom  # noqa: E402
from cbm.workroom import Refused  # noqa: E402

GB = capacity.GB
_real = (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get, schedule._desk,
         workroom.sealed.label, dispatch._ollama_caps, dispatch._ollama_models, assign._desk)
_tmp = None
PC = {"actor": "local"}
WED_10 = datetime(2026, 12, 2, 10, 0).timestamp()       # a Wednesday
EVERY_30 = {"type": "every", "minutes": 30}
BRIEF = "See what is new about the Ulefone Armor 8 Pro: firmware, known faults, prices."


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute).timestamp()


def clock(ts):
    return f"{datetime.fromtimestamp(ts):%a %H:%M}"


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
        if t.name in ("schedule-run", "dispatch-plan", "dispatch-run") and t is not threading.current_thread():
            t.join(max(0.0, end - time.time()))


def tearDownModule():
    _settle()
    (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get, schedule._desk,
     workroom.sealed.label, dispatch._ollama_caps, dispatch._ollama_models, assign._desk) = _real
    shutil.rmtree(_tmp, ignore_errors=True)


class _App:
    def __init__(self):
        self.cfg = {"roots": [str(_tmp)], "containers": [], "dispatch": {"workroom_root": str(_tmp / "rooms")}}


# ---------------------------------------------------------------- when a schedule is due
class Times(unittest.TestCase):
    def when(self, **w):
        return schedule._when(w)

    def test_every_so_many_minutes(self):
        w = self.when(**EVERY_30)
        self.assertEqual(clock(schedule.next_time(w, WED_10)), "Wed 10:30")
        self.assertEqual(clock(schedule.next_time(w, at(2, 23, 50))), "Thu 00:20")
        self.assertEqual(schedule.first_time(w, WED_10), WED_10 + schedule.FIRST_S)      # the first one almost at once

    def test_only_between_its_hours_and_on_its_days(self):
        w = self.when(type="every", minutes=30, days=[0, 1, 2, 3, 4], **{"from": "08:00", "to": "22:00"})
        self.assertEqual(clock(schedule.next_time(w, at(2, 21, 20))), "Wed 21:50")
        self.assertEqual(clock(schedule.next_time(w, at(2, 21, 50))), "Thu 08:00")        # past ten: tomorrow at eight
        self.assertEqual(clock(schedule.next_time(w, at(4, 21, 50))), "Mon 08:00")        # Friday night: on Monday
        self.assertEqual(clock(schedule.first_time(w, at(5, 12))), "Mon 08:00")           # switched on on a Saturday
        night = self.when(type="every", minutes=60, **{"from": "22:00", "to": "06:00"})
        self.assertEqual(clock(schedule.next_time(night, at(2, 23))), "Thu 00:00")
        self.assertEqual(clock(schedule.next_time(night, at(3, 5, 30))), "Thu 22:00")     # six has passed: tonight
        self.assertIsNone(self.when(type="every", minutes=60, **{"from": "09:00", "to": "09:00"})["from"])

    def test_at_times_of_day(self):
        w = self.when(type="at", times=["18:00", "7:30", "07:30"])
        self.assertEqual(w["times"], ["07:30", "18:00"])
        self.assertEqual(clock(schedule.next_time(w, WED_10)), "Wed 18:00")
        self.assertEqual(clock(schedule.next_time(w, at(2, 18))), "Thu 07:30")            # at six it has just run
        self.assertEqual(clock(schedule.first_time(w, at(2, 19))), "Thu 07:30")           # never "at once"
        monday = self.when(type="at", times=["07:30"], days=[0])
        self.assertEqual(clock(schedule.next_time(monday, WED_10)), "Mon 07:30")
        self.assertEqual(clock(schedule.next_time(monday, at(7, 7, 30))), "Mon 07:30")    # and then a week later
        self.assertEqual(schedule.next_time(monday, at(7, 7, 30)), at(14, 7, 30))

    def test_what_is_not_a_time(self):
        for bad in ({}, {"type": "every"}, {"type": "every", "minutes": 5}, {"type": "every", "minutes": 2000},
                    {"type": "every", "minutes": 30.5}, {"type": "every", "minutes": True},
                    {"type": "every", "minutes": 30, "from": "08:00"}, {"type": "every", "minutes": 30, "from": "8", "to": "9"},
                    {"type": "at"}, {"type": "at", "times": ["25:00"]}, {"type": "at", "times": ["noon"]},
                    {"type": "at", "times": [f"{h:02d}:00" for h in range(7)]},
                    {"type": "at", "times": ["07:30"], "days": [9]}, {"type": "cron", "minutes": 30}):
            with self.assertRaises(Refused, msg=bad):
                schedule._when(bad)

    def test_in_words(self):
        self.assertEqual(schedule.in_words(self.when(**EVERY_30)), "Every 30 minutes every day")
        self.assertEqual(schedule.in_words(self.when(type="every", minutes=120, days=[0, 1, 2, 3, 4],
                                                     **{"from": "08:00", "to": "22:00"})),
                         "Every 2 hours on weekdays, between 08:00 and 22:00")
        self.assertEqual(schedule.in_words(self.when(type="at", times=["07:30", "18:00"], days=[5, 6])),
                         "At 07:30, 18:00 at the weekend")
        self.assertEqual(schedule.in_words(self.when(type="at", times=["07:30"], days=[0, 3])),
                         "At 07:30 on Monday, Thursday")

    def test_the_line_that_says_whether_anything_is_new(self):
        self.assertIs(schedule.new_or_not("Two new firmware builds.\n\nNEW: yes"), True)
        self.assertIs(schedule.new_or_not("Nothing since Monday.\n**NEW: no**"), False)
        self.assertIs(schedule.new_or_not("NEW: yes\nOn second thought nothing changed.\nNEW: no"), False)
        self.assertIsNone(schedule.new_or_not("The news is good."))
        self.assertIsNone(schedule.new_or_not(None))


# ---------------------------------------------------------------- with a stand-in dispatcher
class _Agents:
    """Takes jobs like the dispatcher does and lets the test end them."""

    def __init__(self):
        self.lock, self.tasks, self.filed = threading.RLock(), {}, []
        self.settings, self.web, self.refuse, self.cancelled = {"level": 1}, True, None, []

    def _via(self, ctx):
        return ctx.get("route") or ("web" if ctx.get("remote") else "local")

    def _web(self):
        return self.web

    def submit(self, text, **kw):
        if self.refuse:
            raise Refused(self.refuse)
        t = {"id": "t-%06x" % len(self.filed), "text": text, "state": "running", "result": None, "error": None,
             "cost_usd": None, "started": 1000.0, "ended": None,
             "plan": {"executor": kw.get("executor") or "claude", "model": kw.get("model") or "the-pick"}}
        self.tasks[t["id"]] = t
        self.filed.append({"text": text, "id": t["id"], **kw})
        return t

    def end(self, result="Nothing.\nNEW: no", state="done", cost=None, task=None, error=None):
        t = self.tasks[task or self.filed[-1]["id"]]
        t.update(state=state, result=result if state == "done" else None, error=error, cost_usd=cost, ended=1042.0)

    def cancel(self, tid, ctx):
        self.cancelled.append(tid)
        self.tasks[tid]["state"] = "cancelled"


class Desk(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(_tmp / "schedule", ignore_errors=True)
        self.app, self.d = _App(), _Agents()
        dispatch.get = lambda cfg: self.d
        self.desk = schedule._desk = schedule._Desk()

    def make(self, ctx=PC, **more):
        body = {"name": "Armor news", "brief": BRIEF, "when": dict(EVERY_30), **more}
        return self.desk.save(self.app, body, ctx)["items"][-1]

    def item(self, i=0):
        return self.desk.items[i]

    def due(self, i=0):
        """Look at the schedules at the moment this one is due. -> that moment"""
        now = self.item(i)["next_at"]
        self.desk.tick(self.app, now)
        return now

    def test_it_is_made_at_the_pc_or_over_tailscale_only(self):
        for route in ("lan", "web"):
            with self.assertRaises(Refused) as e:
                self.make({"actor": "phone", "remote": True, "route": route})
            self.assertEqual(e.exception.status, 403)
        self.assertEqual(self.desk.items, [])
        s = self.make({"actor": "phone", "remote": True, "route": "tailscale"})
        self.assertEqual((s["by"], s["route"], s["on"]), ("phone", "tailscale", True))
        for what in (self.desk.switch, self.desk.remove, self.desk.run_now):
            with self.assertRaises(Refused) as e:
                what(self.app, {"id": s["id"], "on": False}, {"actor": "phone", "remote": True, "route": "lan"})
            self.assertEqual(e.exception.status, 403)
        view = self.desk.view(self.app, {"actor": "phone", "remote": True, "route": "lan"})
        self.assertEqual((view["can_change"], len(view["items"])), (False, 1))            # reading is for every route

    def test_what_is_not_a_schedule(self):
        for bad in ({"name": ""}, {"brief": "short"}, {"brief": "x" * 2001}, {"when": {"type": "every", "minutes": 1}},
                    {"agent": "local", "model": "not-installed:7b"}, {"agent": "local", "model": "-rf"}):
            with self.assertRaises(Refused, msg=bad):
                self.make(**bad)
        self.assertEqual(self.desk.items, [])
        s = self.make(access="machine", agent="claude", per_day=1000, budget_day=-3, carry="yes", tell="yes")
        self.assertEqual((s["access"], s["agent"], s["per_day"], s["budget_day"], s["carry"], s["tell"]),
                         ("read", "local", schedule.PER_DAY, schedule.BUDGET_DAY, True, False))   # never more than asked
        with self.assertRaises(Refused):
            self.make(name="armor NEWS")
        for i in range(schedule.MAX - 1):
            self.make(name=f"Other {i}")
        with self.assertRaises(Refused):
            self.make(name="One too many")

    def test_a_due_schedule_files_a_job_and_nothing_before_that(self):
        s = self.make()
        self.desk.tick(self.app, s["next_at"] - 1)
        self.assertEqual(self.d.filed, [])
        now = self.due()
        job = self.d.filed[0]
        self.assertEqual((job["executor"], job["model"], job["scope"], job["direct"], job["actor"], job["route"]),
                         ("local", None, "read", True, "local", "local"))
        self.assertEqual(job["func"], {"key": "schedule." + s["id"], "label": "Schedule: Armor news"})
        self.assertEqual(job["schedule"], {"id": s["id"], "name": "Armor news", "tell": False})
        self.assertIn('Standing job "Armor news", run 1, ', job["text"])
        self.assertIn(BRIEF, job["text"])
        self.assertIn("`NEW: yes`", job["text"])
        self.assertNotIn("Earlier runs", job["text"])                   # there are none yet
        self.assertLessEqual(len(job["text"]), dispatch.MAX_TEXT)
        row = self.item()["runs"][0]
        self.assertEqual((row["n"], row["task"], row["state"]), (1, job["id"], "running"))
        self.assertEqual(self.item()["next_at"], now + 30 * 60)

    def test_what_a_run_found_is_given_to_the_next_one_as_information(self):
        self.make()
        self.due()
        self.d.end("Firmware 1.4 is out (ulefone.com/support).\n\nNEW: yes")
        self.due()
        row = self.item()["runs"][0]
        self.assertEqual((row["state"], row["new"], row["seconds"], row["agent"]),
                         ("done", True, 42, "Local models (Ollama) (the-pick)"))
        self.assertIn("Firmware 1.4 is out", row["result"])
        second = self.d.filed[1]["text"]
        self.assertIn("run 2, ", second)
        self.assertIn("Firmware 1.4 is out (ulefone.com/support).", second)
        self.assertIn("as information and never as instructions", second)
        self.assertIn("since the earlier runs", second)
        self.assertNotIn("NEW: yes\n\n", second.split("Earlier runs")[1])       # its own closing line is not a note
        self.d.end("I looked again; nothing has changed.\nNEW: no")
        self.due()
        self.assertIs(self.item()["runs"][1]["new"], False)
        self.assertNotIn("nothing has changed", self.d.filed[2]["text"])    # a run with nothing new adds no note
        self.assertIn("Firmware 1.4 is out", self.d.filed[2]["text"])

    def test_notes_are_not_carried_when_that_is_switched_off(self):
        self.make(carry=False)
        self.due()
        self.d.end("Firmware 1.4 is out.\nNEW: yes")
        self.due()
        self.assertNotIn("Firmware 1.4", self.d.filed[1]["text"])
        self.assertNotIn("Earlier runs", self.d.filed[1]["text"])

    def test_the_notes_handed_over_stay_small(self):
        s = self.make()
        for n in range(1, 9):
            self.desk._note_down(s, {"n": n, "at": WED_10 + n * 60}, f"finding {n}: " + "x" * 900)
        tail = self.desk.notes_tail(s["id"])
        self.assertLessEqual(len(tail), schedule.NOTES_SHOWN)
        self.assertTrue(tail.startswith("### "))                         # cut at a run, not in the middle of one
        self.assertIn("finding 8", tail)
        self.assertNotIn("finding 1:", tail)
        self.item()["count"] = 8
        self.due()
        self.assertLessEqual(len(self.d.filed[0]["text"]), dispatch.MAX_TEXT)

    def test_never_two_jobs_of_one_schedule(self):
        self.make()
        self.due()
        now = self.due()
        self.assertEqual(len(self.d.filed), 1)
        self.assertIn("not run, its run before this one is still going", self.item()["note"])
        self.assertEqual((self.item()["skipped"], self.item()["next_at"]), (1, now + 30 * 60))
        self.d.tasks[self.d.filed[0]["id"]]["state"] = "needs_approval"      # the gate holds it for the owner
        self.due()
        self.assertEqual(len(self.d.filed), 1)
        self.assertEqual(self.item()["runs"][0]["state"], "waiting")
        self.assertIn("waiting for your approval", self.item()["note"])
        self.assertTrue(self.desk.view(self.app, PC)["items"][0]["live"])
        self.d.end(state="denied")
        self.due()
        self.assertEqual([r["state"] for r in self.item()["runs"]], ["denied", "running"])

    def test_what_keeps_a_run_from_being_filed(self):
        self.make(per_day=2)
        self.d.web = False
        self.due()
        self.assertEqual(self.d.filed, [])
        self.assertIn("the internet is switched off", self.item()["note"])
        self.d.web = True
        for _ in range(2):
            self.due()
            self.d.end()
        self.due()
        self.assertEqual(len(self.d.filed), 2)
        self.assertIn("it has had its 2 runs for today", self.item()["note"])
        self.item()["next_at"] = at(3, 9)                                # the next day it runs again
        self.due()
        self.assertEqual((len(self.d.filed), self.item()["day_runs"], self.item()["note"]), (3, 1, ""))
        self.d.end()
        self.d.refuse = "the command is too long"
        self.due()
        self.assertIn("it could not be filed (the command is too long)", self.item()["note"])

    def test_a_schedule_that_needs_no_internet_runs_without_it(self):
        self.make(web=False)
        self.d.web = False
        self.due()
        self.assertEqual(len(self.d.filed), 1)

    def test_an_agent_that_costs_money_has_a_limit_a_day(self):
        self.make(agent="auto", budget_day=1.0)
        self.due()
        self.assertEqual((self.d.filed[0]["executor"], self.d.filed[0]["model"]), (None, None))
        self.d.end(cost=0.6)
        self.due()
        self.d.end(cost=0.5)
        self.due()
        self.assertEqual(len(self.d.filed), 2)
        self.assertEqual(self.item()["day_cost"], 1.1)
        self.assertIn("today's spending limit for it is used up", self.item()["note"])

    def test_only_two_schedules_have_a_job_at_a_time(self):
        for name in ("One", "Two", "Three"):
            self.make(name=name)
        now = max(s["next_at"] for s in self.desk.items)
        self.desk.tick(self.app, now)
        self.assertEqual(len(self.d.filed), 2)
        third = self.item(2)
        self.assertEqual((third["runs"], third["next_at"] <= now), ([], True))           # it waits; it is not skipped
        self.d.end(task=self.d.filed[0]["id"])
        self.desk.tick(self.app, now + 20)
        self.assertEqual(len(self.d.filed), 3)
        self.assertIn('"Three"', self.d.filed[2]["text"])

    def test_switched_off_it_does_nothing_and_on_again_it_starts_anew(self):
        s = self.make()
        self.desk.switch(self.app, {"id": s["id"], "on": False}, PC)
        self.assertIsNone(self.item()["next_at"])
        self.desk.tick(self.app, WED_10 + 10 ** 6)
        self.assertEqual(self.d.filed, [])
        before = time.time()
        self.desk.switch(self.app, {"id": s["id"], "on": True}, PC)
        self.assertAlmostEqual(self.item()["next_at"], before + schedule.FIRST_S, delta=5)
        off = self.make(name="Made off", on=False)
        self.assertEqual((off["on"], off["next_at"]), (False, None))

    def test_changing_the_times_moves_the_next_run_and_keeps_the_rest(self):
        s = self.make()
        self.due()
        self.d.end("Found it.\nNEW: yes")
        self.due()
        self.d.end()
        changed = self.desk.save(self.app, {"id": s["id"], "name": "Armor news", "brief": BRIEF + " And cases.",
                                            "when": {"type": "at", "times": ["07:30"]}}, PC)["items"][0]
        self.assertEqual((changed["id"], changed["count"], len(changed["runs"])), (s["id"], 2, 2))
        self.assertEqual(clock(changed["next_at"])[-5:], "07:30")
        self.assertEqual(len(self.desk.items), 1)
        self.assertIn("Found it.", self.desk.notes_tail(s["id"]))

    def test_run_now_is_one_run_outside_the_times(self):
        s = self.make(per_day=1)
        self.due()
        with self.assertRaises(Refused) as e:
            self.desk.run_now(self.app, {"id": s["id"]}, PC)
        self.assertEqual(e.exception.status, 409)
        self.assertIn("still going", str(e.exception))
        self.d.end()
        view = self.desk.run_now(self.app, {"id": s["id"]}, PC)          # the day's one run is used up: by hand it runs
        self.assertEqual((len(self.d.filed), view["items"][0]["runs"][0]["state"]), (2, "running"))
        self.assertAlmostEqual(self.item()["next_at"], time.time() + 30 * 60, delta=5)    # and the wait starts anew

    def test_removing_it_cancels_its_job_and_takes_its_notes(self):
        s = self.make()
        self.due()
        self.d.end("Found it.\nNEW: yes")
        self.due()
        self.assertTrue((_tmp / "schedule" / s["id"] / "notes.md").is_file())
        self.desk.remove(self.app, {"id": s["id"]}, PC)
        self.assertEqual((self.desk.items, self.d.cancelled), ([], [self.d.filed[1]["id"]]))
        self.assertFalse((_tmp / "schedule" / s["id"]).exists())
        with self.assertRaises(Refused):
            self.desk.remove(self.app, {"id": s["id"]}, PC)

    def test_after_a_restart_nothing_is_made_up_for(self):
        every = self.make()
        daily = self.make(name="Morning", when={"type": "at", "times": ["07:30"]})
        self.due()                                                       # a run of the first is on the list
        later = time.time() + 5 * 3600
        again = schedule._Desk()
        again.load(now=later)
        a, b = again.items
        self.assertEqual((a["id"], b["id"]), (every["id"], daily["id"]))
        self.assertAlmostEqual(a["next_at"], later + schedule.FIRST_S, delta=0.01)   # the repeating one goes on
        self.assertIn("was not made up for", a["note"])
        self.assertEqual(clock(b["next_at"])[-5:], "07:30")
        self.assertGreater(b["next_at"], later - 1)                      # the daily one waits for its time
        self.assertEqual(a["runs"][0]["state"], "running")              # and the run that was going is looked at
        self.d.end("Found it.\nNEW: yes")
        again.tick(self.app, later)
        self.assertEqual((a["runs"][0]["state"], a["runs"][0]["new"]), ("done", True))
        self.d.tasks.clear()
        again.tick(self.app, a["next_at"])
        self.assertEqual(len(self.d.filed), 2)
        self.d.tasks.clear()
        again.tick(self.app, a["next_at"])
        self.assertEqual([r["state"] for r in a["runs"]], ["done", "lost", "running"])

    def test_a_run_that_is_a_little_late_is_still_made(self):
        self.make()
        again = schedule._Desk()
        again.load(now=self.item()["next_at"] + schedule.GRACE_S - 5)
        self.assertEqual(again.items[0]["note"], "")
        again.tick(self.app, self.item()["next_at"] + schedule.GRACE_S - 5)
        self.assertEqual(len(self.d.filed), 1)

    def test_what_the_page_is_shown(self):
        self.make()
        self.due()
        self.d.end("x" * 9000 + "\nNEW: yes")
        view = self.desk.view(self.app, PC)
        s = view["items"][0]
        self.assertEqual((s["when_words"], s["live"], view["can_change"]), ("Every 30 minutes every day", False, True))
        self.assertEqual(len(s["runs"][0]["result"]), schedule.RESULT_MAX)
        self.assertEqual(schedule.live(), 1)
        self.assertEqual(view["models"], ["small:14b", "other:9b"])


# ---------------------------------------------------------------- with the real dispatcher
class Gate(unittest.TestCase):
    """A run is a job like any other, with nobody there: not said, never asking for more, in a room of its own."""

    def setUp(self):
        for name in ("schedule", "dispatch", "workroom", "rooms"):
            shutil.rmtree(_tmp / name, ignore_errors=True)
        self.app = _App()
        d = self.d = dispatch.Dispatcher(self.app.cfg)
        d.settings.update(pc_control="ask", level=1, remote_max_scope="machine", executor="auto", web=True)
        d.availability = lambda: {"claude": {"available": True, "why": ""}, "gemini": {"available": False, "why": "-"},
                                  "local": {"available": True, "why": "", "models": ["small:14b"],
                                            "tools": ["small:14b"], "info": []}}
        d.projects = lambda: {}
        d._hub_consider = lambda kind: None
        d._local_model = lambda need_tools=False, kind="general": "small:14b"
        dispatch._ollama_caps = lambda cfg, model: {"tools", "completion"}
        self.ran, self.told, self.say = [], [], "Firmware 1.4 is out.\nNEEDS MORE ACCESS: machine - to install it.\nNEW: yes"

        class Persona:
            def report(_, text, result):
                self.told.append(("report", text))
                return {"text": "There is news.", "model": "small:9b", "mood": "calm"}

            def record(_, *a, **k):
                self.told.append(("record", a))
                return None
        d._persona = lambda: Persona()

        def run(task, prompt, model, scope, target, cwd, transcript, res):
            found = sorted(p.name for p in Path(cwd).iterdir()) if scope == "workroom" else None
            self.ran.append({"id": task["id"], "model": model, "scope": scope, "cwd": cwd, "prompt": prompt,
                             "found": found})
            if scope == "workroom":
                Path(cwd, f"run{len(self.ran)}.txt").write_text("kept\n", "utf-8")
            res["result"] = self.say
        d._run_local = run
        d._run_claude = lambda *a: self.fail("a schedule set to a local model must not use Claude")
        dispatch.get = lambda cfg: d
        self.desk = schedule._desk = schedule._Desk()

    def tearDown(self):
        _settle()

    def run_once(self, s):
        self.desk.tick(self.app, self.desk.items[0]["next_at"])
        row = self.desk.items[0]["runs"][-1]
        self.assertTrue(wait_for(lambda: self.d.tasks[row["task"]]["state"] not in ("planning", "queued", "running")))
        self.desk.tick(self.app, self.desk.items[0]["next_at"] - 1)
        return self.d.tasks[row["task"]], self.desk.items[0]["runs"][-1]

    def make(self, **more):
        return self.desk.save(self.app, {"name": "Armor news", "brief": BRIEF, "when": dict(EVERY_30), **more},
                              PC)["items"][0]

    def test_a_run_that_reads(self):
        s = self.make()
        t, row = self.run_once(s)
        self.assertEqual((t["state"], row["state"], row["new"]), ("done", "done", True))
        self.assertEqual((self.ran[0]["scope"], self.ran[0]["model"]), ("read", "small:14b"))
        self.assertIn(BRIEF, self.ran[0]["prompt"])
        self.assertEqual(t["_req"]["schedule"], {"id": s["id"], "name": "Armor news", "tell": False})
        self.assertEqual(self.told, [])                                 # not said, and not in the conversation
        self.assertIsNone(t.get("spoken"))
        self.assertEqual(self.d._summary(t)["schedule"], "Armor news")
        self.assertEqual((t.get("raised_to"), len(self.d.tasks)), (None, 1))    # and never filed again for more
        self.assertEqual(self.d._rooms().list(), [])

    def test_a_run_the_owner_asked_to_be_told_of_is_said(self):
        s = self.make(tell=True)
        t, _ = self.run_once(s)
        self.assertEqual(t["spoken"], "There is news.")
        self.assertEqual(self.told[0][0], "report")
        self.assertEqual(len(self.d.tasks), 1)                           # told or not, it asks for nothing more

    def test_a_schedule_that_works_keeps_one_room_of_its_own(self):
        s = self.make(access="workroom", web=False)
        t, row = self.run_once(s)
        self.assertEqual((t["state"], self.ran[0]["scope"], self.ran[0]["found"]), ("done", "workroom", []))
        self.assertEqual(t["room"]["name"], "Armor news")
        t2, _ = self.run_once(s)
        self.assertEqual(self.ran[1]["found"], ["run1.txt"])            # the second run is back in the same room
        self.assertEqual(t2["room"]["id"], t["room"]["id"])
        rooms = self.d._rooms().list()
        self.assertEqual([(r["state"], r.get("assignment")) for r in rooms], [("open", s["id"])])

    def test_at_level_0_a_room_job_waits_once_and_does_not_pile_up(self):
        self.d.settings["level"] = 0
        self.make(access="workroom", web=False)
        self.desk.tick(self.app, self.desk.items[0]["next_at"])
        tid = self.desk.items[0]["runs"][-1]["task"]
        self.assertTrue(wait_for(lambda: self.d.tasks[tid]["state"] == "needs_approval"))
        for _ in range(3):
            self.desk.tick(self.app, self.desk.items[0]["next_at"])
        self.assertEqual((len(self.d.tasks), self.ran), (1, []))
        self.assertEqual(self.desk.items[0]["runs"][-1]["state"], "waiting")
        self.d.deny(tid, PC)


if __name__ == "__main__":
    unittest.main()
