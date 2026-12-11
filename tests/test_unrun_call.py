"""A local model that writes a tool call out as text: the call is run when the reply ends on it, and a reply that
ends on a call nothing could run is not taken for a report. Neither is one that shows a call it never made and
then reports as if it had.

Everything is written to a temporary folder and no model is asked: the agent's replies are a script.
"""
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import config, dispatch, localagent  # noqa: E402

_real = (config.DATA, dispatch.elevate.get, dispatch._http)
_tmp = None
READ = ["read_file", "list_files", "search_text"]
FENCE = "`" * 3
RUN = '{"name": "run_command", "arguments": {"command": "python -m unittest"}}'
LIST = '{"name": "list_files", "arguments": {"path": "."}}'
# what the real model wrote, 29 Nov 2026 (job t-af010b): the tests never ran and the part was counted as done
SEEN = ("Great, the `tempconv.py` and `test_tempconv.py` files are present in the `tempconv_project` folder. Now, I "
        "will run the unit tests using `python -m unittest` in the `tempconv_project` folder to verify that all "
        f"tests pass.\n\n{FENCE}json\n{RUN}\n{FENCE}")
# what the real model wrote, 30 Nov 2026 (practice job t-7eb263): the call first, then a report that the file
# exists. Nothing was written and the job was counted as done.
WRITE = '{"name": "write_file", "arguments": {"path": "roman.py", "content": "def to_roman(n):\\n    return 1\\n"}}'
MID = (f"{FENCE}json\n{WRITE}\n{FENCE}\n\n**Report:**\n- Created `roman.py` in the working folder.\n"
       "- No commands were run in this session.")
LIST_MID = (f"{FENCE}json\n{LIST}\n{FENCE}\n\n**Report:**\n- The folder holds roman.py and its tests.\n"
            "- Nothing else was needed.")


class _Elevation:
    listeners = []

    def ready(self):
        return False, "not in this test"


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    dispatch.elevate.get = lambda cfg: _Elevation()
    dispatch._http = lambda url, *a, **k: {"models": []}


def tearDownModule():
    config.DATA, dispatch.elevate.get, dispatch._http = _real
    shutil.rmtree(_tmp, ignore_errors=True)


class Reading(unittest.TestCase):
    def names(self, text, known):
        return [c["function"]["name"] for c in localagent.parse_calls(text, known)]

    def test_a_call_a_reply_ends_on_is_a_call_whatever_is_said_first(self):
        self.assertEqual(self.names(SEEN, READ + ["run_command"]), ["run_command"])
        got = localagent.parse_calls(SEEN, READ + ["run_command"])
        self.assertEqual(got[0]["function"]["arguments"], {"command": "python -m unittest"})
        self.assertEqual(self.names("I will look first.\n" + LIST, READ), ["list_files"])
        self.assertEqual(self.names(f"Two things.\n{FENCE}json\n{LIST}\n{FENCE}\n{FENCE}json\n"
                                    '{"name": "read_file", "arguments": {"path": "a.py"}}\n' + FENCE, READ),
                         ["list_files", "read_file"])
        self.assertEqual(self.names('Next:\n{"function": {"name": "list_files", "arguments": {}}}', READ),
                         ["list_files"])
        # the forms it already read are read as before
        self.assertEqual(self.names(LIST, READ), ["list_files"])
        self.assertEqual(self.names(f"{FENCE}json\n{LIST}\n{FENCE}", READ), ["list_files"])
        self.assertEqual(self.names(f"<tool_call>{LIST}</tool_call>", READ), ["list_files"])

    def test_a_call_shown_inside_a_report_is_not_run(self):
        report = f"I listed the folder with:\n{FENCE}json\n{LIST}\n{FENCE}\nIt holds three files and all is in order."
        self.assertEqual(self.names(report, READ), [])
        self.assertFalse(localagent.unrun(report))
        self.assertEqual(self.names('The settings are {"name": "x", "size": 3}', READ), [])

    def test_a_tool_it_does_not_have_is_not_run_and_is_not_a_report_either(self):
        self.assertEqual(self.names(SEEN, READ), [])
        self.assertTrue(localagent.unrun(SEEN))
        self.assertEqual(self.names(f"First this.\n{LIST}\n{RUN}", READ), [])     # all of them or none
        for text in ("I will run it.\n<tool_call>" + RUN + "</tool_call>",
                     "Now:\n<tool_call><function=run_command><parameter=command>dir</parameter></function></tool_call>",
                     'Running the tests now.\n```json\n{"name": "run_command", "arguments": {"command": "python -m unit',
                     RUN):
            self.assertTrue(localagent.unrun(text), text)

    def test_a_call_shown_before_a_report_is_found_and_told_from_one_that_was_made(self):
        self.assertEqual(self.names(MID, READ + ["write_file"]), [])          # more words after it: never run
        self.assertFalse(localagent.unrun(MID))
        got = localagent.written_calls(MID)
        self.assertEqual([n for n, _ in got], ["write_file"])
        self.assertEqual(got[0][1]["path"], "roman.py")
        self.assertEqual([n for n, _ in localagent.unmade(MID, set())], ["write_file"])
        made = {localagent.mark("write_file", {"path": "roman.py ", "content": "def to_roman(n):\r\n    return 1"})}
        self.assertEqual(localagent.unmade(MID, made), [])                    # the same call, quoted afterwards
        other = {localagent.mark("write_file", {"path": "roman.py", "content": "pass\n"})}
        self.assertEqual(len(localagent.unmade(MID, other)), 1)               # another file body is another call
        two = f"First:\n{LIST}\nthen\n{FENCE}json\n{RUN}\n{FENCE}\nBoth went well."
        self.assertEqual([n for n, _ in localagent.written_calls(two)], ["list_files", "run_command"])
        self.assertEqual([n for n, _ in localagent.unmade(two, {localagent.mark("list_files", {"path": "."})})],
                         ["run_command"])
        wrapped = 'Done.\n{"function": {"name": "list_files", "arguments": {"path": "."}}}\nAll in order.'
        self.assertEqual(localagent.written_calls(wrapped), [("list_files", {"path": "."})])

    def test_json_that_is_no_call_of_ours_is_left_alone(self):
        for text in ('The package file is {"name": "tempconv", "arguments": {"x": 1}} and I left it as it was.',
                     'The settings are {"name": "x", "size": 3}, unchanged.',
                     f"The config is:\n{FENCE}json\n" + '{"port": 8765}' + f"\n{FENCE}\nNothing to change.",
                     'It was cut off: {"name": "list_files", "arguments": {"path": and then nothing more.'):
            self.assertEqual(localagent.unmade(text, set()), [], text)

    def test_desk_and_desktop_calls_are_caught_and_xml_types_coerced(self):
        desk_mid = (f'{FENCE}json\n{{"name": "desk_browser", "arguments": {{"action": "click", "n": 4}}}}\n{FENCE}\n'
                    "I clicked button 4 and finished signing up.")
        self.assertEqual([n for n, _ in localagent.unmade(desk_mid, set())], ["desk_browser"])
        prog_mid = (f'{FENCE}json\n{{"name": "use_program", "arguments": {{"program": "adb", "reason": "check"}}}}\n'
                    f'{FENCE}\nDevice connected.')
        self.assertEqual([n for n, _ in localagent.unmade(prog_mid, set())], ["use_program"])
        xml = ("<tool_call><function=desk_browser><parameter=action>type</parameter><parameter=n>5</parameter>"
               "<parameter=text>hi</parameter><parameter=enter>false</parameter></function></tool_call>")
        got = localagent.parse_calls(xml, ["desk_browser"])
        self.assertEqual(got[0]["function"]["arguments"],
                         {"action": "type", "n": 5, "text": "hi", "enter": False})

    def test_an_ordinary_report_is_a_report(self):
        for text in ("", "All seven tests pass:\n\nRan 7 tests in 0.001s\n\nOK",
                     'The file holds {"name": "tempconv", "version": 1} and nothing else.',
                     f"The config is:\n{FENCE}json\n" + '{"port": 8765}' + f"\n{FENCE}",
                     f"{FENCE}json\n{RUN}\n{FENCE}\n\nThat is the call that failed earlier; I did not repeat it."):
            self.assertFalse(localagent.unrun(text), text)


class Agent(unittest.TestCase):
    """The agent loop itself, with the model's replies scripted."""

    def setUp(self):
        self.d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": []})
        self.d.settings.update(web=False)
        self.work = _tmp / "work"
        self.work.mkdir(exist_ok=True)
        (self.work / "tempconv.py").write_text("print(212.0)\n", "utf-8")
        self.task = {"id": "t-unrun1", "state": "running", "events": [], "status": "", "updated": 0,
                     "text": "Run the tests", "plan": {}}
        self.asked = []

    def run_agent(self, *replies, steps=None):
        left = list(replies)

        def stream(task, body, deadline, out, hold, status):
            self.asked.append({"tools": [t["function"]["name"] for t in body.get("tools") or []],
                               "last": body["messages"][-1]})
            hold["done_reason"] = "stop"
            say = left.pop(0)
            return say if isinstance(say, tuple) else (say, [])
        self.d._ollama_stream = stream
        if steps:
            self.d.cfg.setdefault("dispatch", {})["local_agent_steps"] = steps
        res = {"result": None, "error": None, "cost": None, "turns": None, "exit": None}
        self.d._local_agent(self.task, "Run the tests and report.", "small:9b", "read", "this PC", str(self.work),
                            _tmp / "t-unrun1.stream.jsonl", res, None, False, None, time.time() + 600)
        return res

    def tools_run(self):
        return [e for e in self.task["events"] if e.get("kind") == "tool"]

    def test_a_call_written_after_some_words_is_run(self):
        res = self.run_agent(f"Let me look at the folder first.\n\n{FENCE}json\n{LIST}\n{FENCE}",
                             "The folder holds tempconv.py and nothing else.")
        self.assertEqual(res["result"], "The folder holds tempconv.py and nothing else.")
        self.assertNotIn("unrun", res)
        self.assertEqual(self.asked[1]["last"]["role"], "tool")             # the listing went back to the model
        self.assertIn("tempconv.py", self.asked[1]["last"]["content"])

    def test_a_call_nothing_can_run_is_said_back_once(self):
        res = self.run_agent(SEEN, "I cannot run commands here, so the tests were NOT run. The files are present.")
        self.assertNotIn("unrun", res)
        self.assertIn("were NOT run", res["result"])
        self.assertNotIn("did NOT run", res["result"])
        told = self.asked[1]["last"]
        self.assertEqual(told["role"], "user")
        self.assertIn("You wrote a tool call out as text, so nothing ran", told["content"])
        self.assertIn("read_file, list_files, glob_files, search_text", told["content"])

    def test_one_that_ends_that_way_again_is_marked_as_not_done(self):
        res = self.run_agent(SEEN, SEEN)
        self.assertIs(res["unrun"], True)
        self.assertTrue(res["result"].startswith("Great, the `tempconv.py`"))
        self.assertIn("That step did NOT run", res["result"])
        self.assertEqual(len(self.asked), 2)                                # asked once more, never a third time

    def test_at_its_last_step_there_is_nobody_left_to_ask(self):
        res = self.run_agent(("", [{"function": {"name": "list_files", "arguments": {"path": "."}}}]), SEEN, steps=1)
        self.assertEqual(self.asked[1]["tools"], [])                        # the closing step offers no tools
        self.assertIs(res["unrun"], True)
        self.assertIn("That step did NOT run", res["result"])

    def test_a_call_shown_before_its_report_is_said_back_and_then_made(self):
        res = self.run_agent(LIST_MID, LIST, "The folder holds tempconv.py and nothing else.")
        self.assertEqual(res["result"], "The folder holds tempconv.py and nothing else.")
        self.assertNotIn("unrun", res)
        told = self.asked[1]["last"]
        self.assertEqual(told["role"], "user")
        self.assertIn("shows a tool call written out as text (list_files .)", told["content"])
        self.assertIn("never made", told["content"])
        self.assertEqual(self.asked[2]["last"]["role"], "tool")             # the second time it was run
        self.assertIn("tempconv.py", self.asked[2]["last"]["content"])
        self.assertEqual(len(self.tools_run()), 1)

    def test_one_that_keeps_reporting_a_call_it_never_made_is_marked(self):
        res = self.run_agent(LIST_MID, LIST_MID, LIST_MID)
        self.assertIs(res["unrun"], True)
        self.assertIn("only wrote out and never made: list_files .", res["result"])
        self.assertIn("That step did NOT run", res["result"])
        self.assertEqual(len(self.asked), 3)                                # said back twice, then no more
        self.assertEqual(self.tools_run(), [])

    def test_a_tool_it_does_not_have_is_said_back_once(self):
        res = self.run_agent(MID, MID)                                      # write_file, in a job that only reads
        self.assertIs(res["unrun"], True)
        self.assertIn("never made: write_file roman.py", res["result"])
        self.assertEqual(len(self.asked), 2)
        self.assertFalse((self.work / "roman.py").exists())

    def test_a_report_may_quote_a_call_it_really_made(self):
        quoted = f"I listed the folder with:\n{FENCE}json\n{LIST}\n{FENCE}\nIt holds tempconv.py and nothing else."
        res = self.run_agent(("", [{"function": {"name": "list_files", "arguments": {"path": "."}}}]), quoted)
        self.assertEqual(res["result"], quoted)
        self.assertNotIn("unrun", res)
        self.assertEqual(len(self.asked), 2)                                # nothing was said back

    def test_at_its_last_step_a_call_it_never_made_is_marked_at_once(self):
        res = self.run_agent(("", [{"function": {"name": "list_files", "arguments": {"path": "."}}}]), MID, steps=1)
        self.assertIs(res["unrun"], True)
        self.assertIn("never made: write_file roman.py", res["result"])
        self.assertEqual(len(self.asked), 2)


if __name__ == "__main__":
    unittest.main()
