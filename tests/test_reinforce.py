import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import reinforce


class ReinforceTests(unittest.TestCase):
    def _reset(self, tmp_file):
        reinforce._loaded = False
        reinforce._dirty = False
        reinforce._last_save = 0.0
        reinforce._state["episodes"] = []
        reinforce._state["lessons"] = []
        reinforce._state["scores"] = {"executors": {}, "tools": {}}
        reinforce._state["stats"] = {"total_episodes": 0, "total_ok": 0, "total_fail": 0, "total_rewards": 0}
        return mock.patch.object(reinforce, "_path", lambda: tmp_file)

    def test_tool_and_task_errors_distill_guardrails_and_inject_lessons(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "reinforcement.json"
            with self._reset(p):
                reinforce.record_tool_outcome("read_file", "workroom", ok=False, error="FileNotFoundError: no such file 'foo.py'")
                reinforce.record_tool_outcome("read_file", "workroom", ok=True)
                reinforce.record_task_outcome(
                    "t-1", "Refactor parser", executor="local", model="qwen4", scope="workroom",
                    ok=False, error="returned no report after 17 tool call(s)", turns=17, seconds=42.0,
                )
                reinforce.record_task_outcome(
                    "t-2", "Add unit tests", executor="local", model="qwen4", scope="workroom",
                    ok=True, turns=5, seconds=12.0,
                )

                block = reinforce.lessons_for(query="read foo.py and refactor parser", scope="workroom", tool_names=["read_file"])
                self.assertIn("LEARNED FROM PAST EXPERIENCE", block)
                self.assertIn("list_files or glob_files", block)
                self.assertIn("plain-text final report", block)

                rel = reinforce.reliability_hint("local", "qwen4")
                self.assertIsNotNone(rel)
                self.assertEqual(rel["ok"], 1)
                self.assertEqual(rel["fail"], 1)
                self.assertTrue(p.exists())

    def test_positive_reward_and_feedback_api(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "reinforcement.json"
            with self._reset(p):
                res = reinforce.feedback(
                    None,
                    {"reward": 1.2, "lesson": "Always verify Android Gradle builds with JBR JAVA_HOME", "scope": "machine", "actor": "Atlas"},
                    {"actor": "local", "route": "local"},
                )
                self.assertTrue(res["ok"])
                self.assertIsNotNone(res["lesson"])
                lid = res["lesson"]["id"]

                snap = reinforce.snapshot()
                self.assertEqual(snap["stats"]["total_rewards"], 1)
                self.assertEqual(len(snap["lessons"]), 1)

                del_res = reinforce.feedback(None, {"action": "delete_lesson", "id": lid}, {"actor": "local", "route": "local"})
                self.assertTrue(del_res["removed"])
                self.assertEqual(len(reinforce.snapshot()["lessons"]), 0)

    def test_ollama_stream_captures_thinking_when_content_empty(self):
        import io
        import time
        from cbm import dispatch as disp_mod

        class _FakeResp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False

        d = disp_mod.Dispatcher.__new__(disp_mod.Dispatcher)
        d.cfg = {"root": "D:\\"}
        d.lock = disp_mod.threading.Lock()
        d._event = lambda *a, **kw: None
        task = {"id": "t-think", "state": "running"}
        hold = {}
        payload = (
            b'{"message":{"content":"","thinking":"Checked files and drafted MVP plan."},"done":false}\n'
            b'{"message":{"content":"","thinking":" Ready to summarize."},"done":true,"done_reason":"stop"}\n'
        )
        with mock.patch.object(disp_mod._OPENER, "open", return_value=_FakeResp(payload)):
            txt, calls = d._ollama_stream(
                task,
                {"model": "qwen4", "messages": [{"role": "user", "content": "hi"}]},
                time.time() + 60, io.StringIO(), hold, lambda n: None,
            )
        self.assertEqual(txt, "")
        self.assertEqual(calls, [])
        self.assertIn("drafted MVP plan", hold["last_thinking"])

    def test_smart_fast_router_and_abliterated_specialization(self):
        from cbm import modelpick
        models = [
            {"name": "hf.co/OBLITERATUS/Qwen4-35B-A3B-OBLITERATED:Q4_K_M", "size": 33_000_000_000, "params": 35.0, "caps": ["tools", "thinking"]},
            {"name": "gemma4:12b", "size": 7_000_000_000, "params": 12.0, "caps": ["tools"]},
            {"name": "qwen2.5-coder:14b", "size": 9_000_000_000, "params": 14.0, "caps": ["tools"]},
        ]
        fast = modelpick.pick_fast_router(models)
        self.assertIn(fast, ("gemma4:12b", "qwen2.5-coder:14b"))

        picked_code = modelpick.pick(models, kind="code", need_tools=True)
        self.assertEqual(picked_code["model"], "qwen2.5-coder:14b")


if __name__ == "__main__":
    unittest.main()
