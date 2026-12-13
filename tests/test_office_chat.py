"""The agents' chat as the Owner hears it (cbm/office.py).

- Automatic notices (trophy verdicts, training notes, things built) are kept apart from the talk, so a run of
  them cannot push the conversation out of the list, and every line is also written to a file for its day.
- A line is stored as said to whoever it actually opens by calling, not to whoever the model filled in.
- The Owner can speak to one agent by name; the answer is marked as the answer to that line and is waited
  for when the office is mid-turn.
- An agent that says again what it has said is told so once, and a line that still repeats is not kept.
- An idea can be put to the Owner, who says yes (it becomes a Dispatcher task) or no.
"""
import contextlib
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
import test_world_feed as town  # noqa: E402  its helpers build a fresh office and world in a temporary folder
from cbm import dispatch, office  # noqa: E402

_App = town._App
LOCAL = {"actor": "local", "route": "local", "remote": False}
PHONE = {"actor": "device:phone", "route": "tailscale", "remote": True}


def _line(who="Koda", to="Office", text="Who wants tacos?", **extra):
    return {"id": "msg-" + str(time.time_ns()), "at": time.time(), "from": who, "to": to,
            "executor": "lounge", "kind": "lounge", "text": text, "task_id": None, **extra}


@contextlib.contextmanager
def _no_waiting():
    """The waits of the thread that is under test are skipped, and listed. `time.sleep` is one function for the
    whole run, so putting a stand-in there puts it under every other thread too: one that an earlier test left
    looking at something now and then would spin on it, and be counted. Those sleep as they always did."""
    me, real, naps = threading.get_ident(), time.sleep, []

    def nap(seconds):
        if threading.get_ident() == me:
            naps.append(seconds)
        else:
            real(seconds)

    with mock.patch.object(office.time, "sleep", nap):
        yield naps


class _Office(unittest.TestCase):
    """A fresh office; `self.llm` stands in for the local model and `self.seen` keeps what it was asked."""

    def llm(self, cfg, system, prompt, **kw):
        return {"to": "Office", "say": "Morning, everyone. Coffee is on."}

    def setUp(self):
        self.seen = []

        def llm(cfg, system, prompt, **kw):
            self.seen.append(prompt)
            return self.llm(cfg, system, prompt, **kw)

        ctx = town._town(llm)
        ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.fake = office.dispatch.get(None)


class TalkAndNotices(_Office):
    def test_a_line_is_talk_unless_it_is_posted_as_a_notice(self):
        with office._lock:
            a = office._post(_line())
            b = office._post(_line("Dispatcher", "Koda", "credited a cup", kind="trophy"), notice=True)
        self.assertFalse(a["notice"])
        self.assertTrue(b["notice"])
        self.assertEqual([m["text"] for m in office._talk()], ["Who wants tacos?"])

    def test_lines_stored_before_the_two_were_told_apart_are_told_by_their_kind(self):
        self.assertTrue(office._is_notice({"kind": "trophy", "text": "x"}))
        self.assertTrue(office._is_notice({"kind": "lounge", "vibe": "training", "text": "x"}))
        self.assertTrue(office._is_notice({"kind": "lounge", "executor": "owner", "text": "Sent Atlas to the gym"}))
        self.assertFalse(office._is_notice({"kind": "lounge", "executor": "lounge", "text": "hello"}))
        self.assertFalse(office._is_notice({"kind": "owner", "executor": "owner", "text": "hello"}))
        self.assertFalse(office._is_notice({"kind": "world", "executor": "meeting", "text": "hello"}))

    def test_a_run_of_notices_cannot_push_the_talk_out(self):
        with office._lock:
            for i in range(5):
                office._post(_line(text=f"talk {i}"))
            for i in range(office.LOUNGE_MAX_NOTICES + 40):
                office._post(_line("Dispatcher", "Koda", f"verdict {i}", kind="trophy"), notice=True)
        msgs = office._lounge["messages"]
        self.assertEqual([m["text"] for m in office._talk()], [f"talk {i}" for i in range(5)])
        self.assertEqual(sum(1 for m in msgs if m["notice"]), office.LOUNGE_MAX_NOTICES)
        self.assertEqual(msgs[-1]["text"], f"verdict {office.LOUNGE_MAX_NOTICES + 39}")

    def test_the_talk_has_its_own_limit_and_keeps_the_newest(self):
        with office._lock:
            for i in range(office.LOUNGE_MAX_TALK + 7):
                office._post(_line(text=f"talk {i}"))
        talk = office._talk()
        self.assertEqual(len(talk), office.LOUNGE_MAX_TALK)
        self.assertEqual(talk[0]["text"], "talk 7")

    def test_agents_read_back_the_talk_and_not_the_notices(self):
        with office._lock:
            office._post(_line(text="Who wants tacos?"))
            for i in range(12):
                office._post(_line("Dispatcher", "Koda", f"credited trophy {i}", kind="trophy"), notice=True)
        self.assertTrue(office.step_lounge(_App)["ok"])
        self.assertIn("Who wants tacos?", self.seen[-1])
        self.assertNotIn("credited trophy", self.seen[-1])

    def test_the_page_is_told_which_lines_are_notices(self):
        with office._lock:
            office._post(_line(text="hello"))
            office._lounge["messages"].append({"at": time.time(), "from": "Dispatcher", "to": "Koda",
                                               "kind": "trophy", "text": "an old verdict"})
        feed = {m["text"]: m for m in office._comms_feed([], [])}
        self.assertFalse(feed["hello"]["notice"])
        self.assertTrue(feed["an old verdict"]["notice"])


class TheArchive(_Office):
    def test_every_line_is_written_to_the_file_for_its_day(self):
        with office._lock:
            office._post(_line(text="kept"))
            office._post(_line("Dispatcher", "Koda", "a verdict", kind="trophy"), notice=True)
        day = time.strftime("%Y-%m-%d")
        rows = (office._chat_dir() / f"{day}.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(rows), 2)
        self.assertIn("kept", rows[0])

    def test_older_talk_is_read_back_newest_first_without_the_notices(self):
        now = time.time()
        with office._lock:
            for i in range(6):
                office._post(_line(text=f"line {i}", at=now - 600 + i))
            office._post(_line("Dispatcher", "Koda", "a verdict", kind="trophy", at=now - 590), notice=True)
            office._lounge["messages"].clear()          # the live list has moved on; the files have not
        out = office.chat_history(_App, {"limit": "4"}, LOCAL)
        self.assertEqual([m["text"] for m in out["items"]], ["line 5", "line 4", "line 3", "line 2"])
        self.assertTrue(out["more"])
        older = office.chat_history(_App, {"before": str(now - 600 + 2)}, LOCAL)
        self.assertEqual([m["text"] for m in older["items"]], ["line 1", "line 0"])
        self.assertFalse(older["more"])
        with_notices = office.chat_history(_App, {"notices": "1"}, LOCAL)
        self.assertIn("a verdict", [m["text"] for m in with_notices["items"]])

    def test_days_past_the_limit_are_deleted_and_nothing_else_is(self):
        folder = office._chat_dir()
        folder.mkdir(parents=True, exist_ok=True)
        old = time.strftime("%Y-%m-%d", time.localtime(time.time() - (office.CHAT_ARCHIVE_DAYS + 3) * 86400))
        recent = time.strftime("%Y-%m-%d", time.localtime(time.time() - 2 * 86400))
        (folder / f"{old}.jsonl").write_text("{}\n", encoding="utf-8")
        (folder / f"{recent}.jsonl").write_text("{}\n", encoding="utf-8")
        (folder / "notes.jsonl").write_text("{}\n", encoding="utf-8")
        office._archive_pruned = ""
        with office._lock:
            office._post(_line())
        self.assertFalse((folder / f"{old}.jsonl").exists())
        self.assertTrue((folder / f"{recent}.jsonl").exists())
        self.assertTrue((folder / "notes.jsonl").exists())


class WhoALineIsSaidTo(unittest.TestCase):
    def test_the_name_a_line_opens_with_wins_over_what_the_model_filled_in(self):
        to = office._addressee
        self.assertEqual(to("Koda, for the 'Meltdown' series, focus on the failure.", "Atlas", "Vega"), "Koda")
        self.assertEqual(to("Facts, Nova! That is the hook.", "Atlas", "Koda"), "Nova")
        self.assertEqual(to("Yo, Atlas, you're preaching to the choir!", "Office", "Koda"), "Atlas")
        self.assertEqual(to("@Vega check the trace logs.", "Office", "Nova"), "Vega")
        self.assertEqual(to("Owner, the metrics are clear.", "Koda", "Atlas"), "Owner")

    def test_a_name_that_is_only_mentioned_changes_nothing(self):
        to = office._addressee
        self.assertEqual(to("Yo, Atlas just hit the nail on the head with that look.", "Owner", "Koda"), "Owner")
        self.assertEqual(to("Nova's terrace upgrade is looking crisp.", "Vega", "Koda"), "Vega")
        self.assertEqual(to("I hear you both. Nova, keep the visuals crisp.", "Office", "Koda"), "Office")
        self.assertEqual(to("Nova-style shaders everywhere.", "Vega", "Koda"), "Vega")

    def test_what_the_model_filled_in_is_put_in_the_offices_own_words(self):
        to = office._addressee
        self.assertEqual(to("Morning.", "the team", "Koda"), "Office")
        self.assertEqual(to("Morning.", "", "Koda"), "Office")
        self.assertEqual(to("Morning.", None, "Koda"), "Office")
        self.assertEqual(to("Morning.", "boss", "Koda"), "Owner")
        self.assertEqual(to("Morning.", "nova", "Koda"), "Nova")
        self.assertEqual(to("Morning.", "Meridian", "Koda"), "Meridian")      # a visitor's name is left alone

    def test_nobody_talks_to_themselves_and_an_answer_owed_to_the_owner_is_to_the_owner(self):
        to = office._addressee
        self.assertEqual(to("Morning.", "Koda", "Koda"), "Office")
        self.assertEqual(to("Koda, as I said.", "Atlas", "Koda"), "Atlas")
        self.assertEqual(to("Atlas, tell them.", "Atlas", "Koda", answering_owner=True), "Owner")


class TheOwnerSpeaksToOneAgent(_Office):
    def test_a_name_at_the_start_of_the_owners_line_is_who_it_is_said_to(self):
        named = office._named_agent
        self.assertEqual(named("Nova, how is the shader?"), "Nova")
        self.assertEqual(named("hey koda what's up"), "Koda")              # typed by voice: no comma
        self.assertEqual(named("yo Atlas"), "Atlas")
        self.assertEqual(named("tell @vega to stop"), "Vega")
        self.assertEqual(named("Nova is quiet today"), "")                 # about her, not to her
        self.assertEqual(named("Atlas and Koda, sync up"), "")             # to more than one: the room
        self.assertEqual(named("What does Vega think?"), "")
        self.assertEqual(named("ok team, sync up"), "")

    def test_a_note_that_names_an_agent_goes_to_that_agent(self):
        with mock.patch.object(office, "_answer_owner") as answer:
            out = office.note(_App, {"text": "Nova, how is the shader?"}, PHONE)
            self._join()
        self.assertEqual(out["item"]["to"], "Nova")
        self.assertEqual(out["item"]["from"], "device:phone")
        self.assertEqual(answer.call_args[0][2], "Nova")

    def test_a_note_to_nobody_in_particular_goes_to_the_room(self):
        with mock.patch.object(office, "_answer_owner") as answer:
            out = office.note(_App, {"text": "How is everyone?"}, PHONE)
            self._join()
        self.assertEqual(out["item"]["to"], "Office")
        self.assertEqual(answer.call_args[0][2], "")

    def test_only_a_paired_device_or_the_pc_may_speak(self):
        self.assertEqual(office.note(_App, {"text": "hi"}, {"remote": True})[0], 403)

    def _join(self):
        import threading
        for t in threading.enumerate():
            if t.name in ("office-reply", "office-direct-talk"):
                t.join(5)

    def test_the_answer_is_marked_as_the_answer_and_is_to_the_owner(self):
        self.llm = lambda *a, **kw: {"to": "Atlas", "say": "The shader is done. Atlas, back me up."}
        row = office._owner_says(_App, PHONE, "Nova, how is the shader?", agent="Nova", reply=False)
        out = office._answer_owner(_App, row, "Nova")
        self.assertTrue(out["ok"])
        msg = out["message"]
        self.assertEqual((msg["from"], msg["to"], msg["reply_to"]), ("Nova", "Owner", row["id"]))
        self.assertTrue(msg["for_owner"])
        self.assertIn("The Owner is talking directly to you (Nova)", self.seen[-1])

    def test_an_answer_waits_for_a_turn_that_is_in_flight(self):
        row = office._owner_says(_App, PHONE, "Hello?", reply=False)
        real, calls = office.step_lounge, []

        def step(app, **kw):
            calls.append(kw)
            return {"ok": False, "reason": "busy"} if len(calls) < 3 else real(app, **kw)

        with mock.patch.object(office, "step_lounge", step), _no_waiting() as naps:
            out = office._answer_owner(_App, row)
        self.assertTrue(out["ok"])
        self.assertEqual(len(calls), 3)
        self.assertEqual(naps.count(office.OWNER_REPLY_WAIT_S), 2)     # its waits for the turn, not one for a file
        self.assertEqual(out["message"]["reply_to"], row["id"])

    def test_a_model_that_says_nothing_is_asked_once_more_and_then_left(self):
        row = office._owner_says(_App, PHONE, "Hello?", reply=False)
        self.llm = lambda *a, **kw: None
        with _no_waiting():
            out = office._answer_owner(_App, row)
        self.assertEqual(out["reason"], "no_reply")
        self.assertEqual(len(self.seen), 2)

    def test_walking_up_to_an_agent_in_the_world_says_where(self):
        with mock.patch.object(office, "_answer_owner") as answer:
            code = office.lounge_action(_App, {"action": "talk", "agent": "koda", "text": "Nice spot.",
                                               "place": "Harbor  Marina\n<b>"}, LOCAL)
            self._join()
        row = code["item"]
        self.assertEqual((row["to"], row["place"]), ("Koda", answer.call_args[0][3]))
        self.assertNotIn("\n", row["place"])
        self.llm = lambda *a, **kw: {"to": "Owner", "say": "Best view in town."}
        out = office._answer_owner(_App, row, "Koda", row["place"])
        self.assertIn("walked up to you at", self.seen[-1])
        with office._lock:
            shown = office._owner_talk_in_world()
        self.assertEqual([m["text"] for m in shown], ["Nice spot.", "Best view in town."])
        self.assertEqual(shown[1]["reply_to"], row["id"])
        self.assertEqual(out["message"]["id"], shown[1]["id"])

    def test_talk_in_the_office_is_not_shown_over_agents_in_the_world(self):
        row = office._owner_says(_App, PHONE, "Nova, hello.", agent="Nova", reply=False)
        office._answer_owner(_App, row, "Nova")
        with office._lock:
            self.assertEqual(office._owner_talk_in_world(), [])


class WhatTheOwnerIsToldAbout(_Office):
    def test_an_answer_an_idea_and_now_and_then_a_question(self):
        with office._lock:
            chatter = office._post(_line("Koda", "Owner", "The rain looks great tonight."))
            answer = office._post(_line("Nova", "Owner", "Done.", reply_to="msg-1"))
            idea = office._post(_line("Atlas", "Owner", "An idea for you.", kind="idea"))
            ask = office._post(_line("Vega", "Owner", "Which board do you want first?"))
            again = office._post(_line("Koda", "Owner", "And which colour?"))
            team = office._post(_line("Koda", "Atlas", "Which colour, Atlas?"))
            own = office._post(_line("device:phone", "Office", "Any news?", executor="owner", kind="owner"))
        self.assertNotIn("for_owner", chatter)
        self.assertTrue(answer["for_owner"] and idea["for_owner"] and ask["for_owner"])
        self.assertNotIn("for_owner", again)          # one question in passing at a time
        self.assertNotIn("for_owner", team)
        self.assertNotIn("for_owner", own)

    def test_a_later_question_is_flagged_once_the_gap_has_passed(self):
        with office._lock:
            office._post(_line("Vega", "Owner", "Which board first?", at=time.time() - office.OWNER_QUESTION_GAP_S - 5))
            later = office._post(_line("Koda", "Owner", "And which colour?"))
        self.assertTrue(later["for_owner"])

    def test_the_state_lists_them_oldest_first_for_the_phone(self):
        now = time.time()
        with office._lock:
            office._post(_line("Nova", "Owner", "First.", reply_to="msg-1", at=now - 20))
            office._post(_line("Koda", "Atlas", "Not for the owner.", at=now - 15))
            office._post(_line("Atlas", "Owner", "Second.", kind="idea", at=now - 10))
            office._post(_line("Vega", "Owner", "Long ago.", reply_to="msg-0", at=now - 90000))
        st = office.state(_App)
        self.assertEqual([m["text"] for m in st["to_owner"]], ["First.", "Second."])
        self.assertEqual(set(st["to_owner"][0]), {"id", "at", "from", "text"})


class SayingItAgain(_Office):
    def test_what_counts_as_saying_it_again(self):
        said = ["Yo, the rain outside is hitting that synth-wave aesthetic perfectly right now.",
                "The 'Point of No Return' hook is solid. Sync Vega's threshold data with the overlays."]
        rep = office._repeats
        self.assertTrue(rep("Yo, the rain's hitting the glass just right, but we're running light on hooks.", said))
        self.assertTrue(rep("That 'Point of No Return' hook is solid, so sync the threshold data with Vega's overlays.", said))
        self.assertFalse(rep("Espresso's hitting different tonight, Vega. You keeping your systems running smooth?", said))
        self.assertFalse(rep("Agreed.", said))
        self.assertFalse(rep("Something entirely new about antennas and field strength meters today.", []))

    def test_an_agent_is_shown_what_it_said_lately(self):
        with office._lock:
            office._post(_line("Atlas", "Office", "The harbour cranes are loading the night freight."))
        self.assertTrue(office.step_lounge(_App, target_agent="Atlas")["ok"])
        self.assertIn("What you yourself said lately", self.seen[-1])
        self.assertIn("harbour cranes", self.seen[-1].split("What you yourself said lately")[1])

    def test_a_repeat_is_tried_once_more_and_the_new_line_is_kept(self):
        first = "The harbour cranes are loading the night freight again tonight."
        with office._lock:
            office._post(_line("Atlas", "Office", first))
        answers = iter([{"to": "Office", "say": "The harbour cranes are loading the night freight, as ever."},
                        {"to": "Koda", "say": "Koda, did the new antenna survive the storm?"}])
        self.llm = lambda *a, **kw: next(answers)
        out = office.step_lounge(_App, target_agent="Atlas")
        self.assertTrue(out["ok"])
        self.assertEqual(out["message"]["text"], "Koda, did the new antenna survive the storm?")
        self.assertEqual(len(self.seen), 2)
        self.assertIn("Your draft repeats what you already said", self.seen[1])

    def test_a_line_that_still_repeats_is_not_kept_and_the_turn_moves_on(self):
        first = "The harbour cranes are loading the night freight again tonight."
        with office._lock:
            office._post(_line("Atlas", "Office", first))
        turn = office._lounge["turn"]
        self.llm = lambda *a, **kw: {"to": "Office", "say": "The harbour cranes are loading the night freight, as ever."}
        out = office.step_lounge(_App, target_agent="Atlas")
        self.assertEqual((out["ok"], out["reason"], out["agent"]), (False, "repeat", "Atlas"))
        self.assertEqual(len(office._talk()), 1)
        self.assertEqual(len(self.seen), 2)                       # asked once more, and no more than that
        self.assertEqual(office._lounge["turn"], turn + 1)       # the next turn is somebody else's

    def test_an_answer_the_owner_waits_for_is_kept_even_if_it_repeats(self):
        first = "The harbour cranes are loading the night freight again tonight."
        with office._lock:
            office._post(_line("Atlas", "Office", first))
        self.llm = lambda *a, **kw: {"to": "Owner", "say": "The harbour cranes are loading the night freight, as ever."}
        out = office.step_lounge(_App, reply_to_owner=True, force=True, target_agent="Atlas", reply_to="msg-1")
        self.assertTrue(out["ok"])
        self.assertEqual(out["message"]["reply_to"], "msg-1")


class IdeasPutToTheOwner(_Office):
    IDEA = {"title": "Field-Fail teardowns", "summary": "Film hardware failing in the field and take it apart on camera.",
            "model": "sponsorship", "est_revenue": "$400 a video", "effort": "medium",
            "next_step": "Pick three boards that failed outdoors."}

    def _idea(self, **over):
        return office._record_idea({**self.IDEA, **over}, "Atlas", [])

    def test_a_new_idea_is_new(self):
        self.assertEqual(self._idea()["status"], "new")

    def test_an_agent_puts_one_idea_to_the_owner_at_a_time(self):
        a, b = self._idea(), self._idea(title="Second idea")
        line = office._put_idea_to_owner(a["id"], "Atlas", 1)
        self.assertEqual((line["to"], line["kind"], line["idea_id"]), ("Owner", "idea", a["id"]))
        self.assertTrue(line["for_owner"])
        self.assertIn("Field-Fail teardowns", line["text"])
        self.assertIn("Pick three boards", line["text"])
        self.assertIsNone(office._put_idea_to_owner(b["id"], "Koda", 3))          # one is waiting already
        self.assertIsNone(office._put_idea_to_owner(a["id"], "Atlas", 1))         # and is not put twice
        stored = {i["id"]: i for i in office._lounge["ideas"]}
        self.assertEqual((stored[a["id"]]["status"], stored[b["id"]]["status"]), ("proposed", "new"))
        self.assertEqual(office.state(_App)["ideas_waiting"], 1)

    def test_after_an_answer_the_next_idea_still_waits_out_the_gap(self):
        a, b = self._idea(), self._idea(title="Second idea")
        office._put_idea_to_owner(a["id"], "Atlas", 1)
        office.lounge_action(_App, {"action": "idea_decline", "idea_id": a["id"]}, LOCAL)
        self.assertIsNone(office._put_idea_to_owner(b["id"], "Koda", 3))
        for i in office._lounge["ideas"]:
            if i.get("proposed_at"):
                i["proposed_at"] -= office.IDEA_PROPOSE_GAP_S + 1
        self.assertIsNotNone(office._put_idea_to_owner(b["id"], "Koda", 3))

    def test_a_turn_that_records_an_idea_worth_acting_on_puts_it_to_the_owner(self):
        self.llm = lambda *a, **kw: {"to": "Office", "say": "Here is a plan worth filming.", "idea": dict(self.IDEA)}
        self.assertTrue(office.step_lounge(_App)["ok"])
        kinds = [m["kind"] for m in office._talk()]
        self.assertIn("idea", kinds)
        self.assertEqual(office._lounge["ideas"][0]["status"], "proposed")

    def test_yes_hands_the_idea_to_the_dispatcher_as_the_one_who_said_it(self):
        idea, sent = self._idea(), []

        def submit(text, source="text", actor="local", **kw):
            sent.append((text, source, actor, kw))
            return {"id": "t-123", "state": "queued"}

        self.fake.submit = submit
        out = office.lounge_action(_App, {"action": "idea_approve", "idea_id": idea["id"]}, PHONE)
        self.assertEqual((out["ok"], out["task_id"], out["idea"]["status"]), (True, "t-123", "task"))
        text, source, actor, kw = sent[0]
        self.assertIn("Field-Fail teardowns", text)
        self.assertIn("Pick three boards", text)
        self.assertEqual((source, actor, kw), ("text", "device:phone", {"route": "tailscale"}))
        note = office._lounge["messages"][-1]
        self.assertTrue(note["notice"])
        self.assertEqual(note["task_id"], "t-123")
        again = office.lounge_action(_App, {"action": "idea_approve", "idea_id": idea["id"]}, PHONE)
        self.assertEqual(again[0], 400)
        self.assertEqual(len(sent), 1)

    def test_a_refusal_from_the_dispatcher_is_passed_on_and_the_idea_is_left(self):
        idea = self._idea()

        def submit(*a, **kw):
            raise dispatch.Refused("the dispatcher is paused", 403)

        self.fake.submit = submit
        out = office.lounge_action(_App, {"action": "idea_approve", "idea_id": idea["id"]}, PHONE)
        self.assertEqual(out, (403, {"error": "the dispatcher is paused"}))
        self.assertEqual(office._lounge["ideas"][0]["status"], "new")

    def test_no_marks_it_declined_and_an_unknown_idea_is_not_found(self):
        idea = self._idea()
        out = office.lounge_action(_App, {"action": "idea_decline", "idea_id": idea["id"]}, LOCAL)
        self.assertEqual(out["idea"]["status"], "declined")
        self.assertEqual(office.lounge_action(_App, {"action": "idea_approve", "idea_id": "nope"}, LOCAL)[0], 404)

    def test_an_idea_follows_its_task_to_the_end(self):
        idea = self._idea()
        self.fake.submit = lambda *a, **kw: {"id": "t-9", "state": "queued"}
        office.lounge_action(_App, {"action": "idea_approve", "idea_id": idea["id"]}, LOCAL)
        states = {"t-9": {"state": "running"}}
        self.fake.get = lambda tid: states.get(tid)
        office._sync_idea_tasks(self.fake)
        self.assertEqual((office._lounge["ideas"][0]["status"], office._lounge["ideas"][0]["task_state"]), ("task", "running"))
        states["t-9"] = {"state": "done"}
        office._sync_idea_tasks(self.fake)
        self.assertEqual(office._lounge["ideas"][0]["status"], "done")

    def test_only_a_paired_device_or_the_pc_may_answer(self):
        idea = self._idea()
        out = office.lounge_action(_App, {"action": "idea_approve", "idea_id": idea["id"]}, {"remote": True})
        self.assertEqual(out[0], 403)


if __name__ == "__main__":
    unittest.main()
