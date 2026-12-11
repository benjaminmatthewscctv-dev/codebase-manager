"""Personal Context Engine unit tests (cbm/context_engine.py)."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import context_engine  # noqa: E402


class _App:
    cfg = {"port": 8765}


class ContextEngineTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._base = Path(self._td.name) / "context_engine"
        self._p = mock.patch.object(context_engine, "_base_dir", lambda: self._base)
        self._p.start()
        context_engine._registry = None
        context_engine._profiles = {}
        context_engine._distilling.clear()

    def tearDown(self):
        self._p.stop()
        self._td.cleanup()

    def test_learns_explicit_allusions_and_retrieves_personalized_context(self):
        context_engine.observe(
            _App.cfg,
            "Remember that the deck is my portable AI-Cyberdeck workstation.",
            source="dispatch", actor="local", allow_llm=False,
        )
        context_engine.observe(
            _App.cfg,
            "When I say the phone app I mean the Dispatch Android APK.",
            source="office", actor="device:phone", allow_llm=False,
        )
        ctx = context_engine.retrieve("can we push an update to the phone app from the deck?")
        self.assertIn("Personal Context for Owner", ctx)
        self.assertIn("Dispatch Android APK", ctx)
        self.assertIn("AI-Cyberdeck workstation", ctx)

    def test_multi_user_isolation_add_switch_and_delete(self):
        # Owner teaches a private shorthand
        r1 = context_engine.teach(_App, {"label": "venture lab", "meaning": "Our automated micro-SaaS pipeline"}, {"actor": "local"})
        self.assertTrue(r1["ok"])

        # Add a second user ("Alex") and switch to them
        add_r = context_engine.manage_user(_App, {"action": "add", "name": "Alex", "aliases": ["device:alex"]}, {"actor": "local"})
        self.assertTrue(add_r["ok"])
        self.assertEqual(add_r["active_user"], "alex")

        # Alex teaches their own concept — must stay isolated from Owner
        context_engine.teach(_App, {"label": "studio rig", "meaning": "Alex's audio synth desk", "user_id": "alex"}, {"actor": "local"})
        alex_ctx = context_engine.retrieve("check the studio rig and venture lab", user_id="alex")
        owner_ctx = context_engine.retrieve("check the studio rig and venture lab", user_id="owner")
        self.assertIn("audio synth desk", alex_ctx)
        self.assertNotIn("micro-SaaS pipeline", alex_ctx)
        self.assertIn("micro-SaaS pipeline", owner_ctx)
        self.assertNotIn("audio synth desk", owner_ctx)

        # Cannot delete primary owner; can delete added user
        bad = context_engine.manage_user(_App, {"action": "delete", "user_id": "owner"}, {"actor": "local"})
        self.assertEqual(bad[0], 400)
        ok_del = context_engine.manage_user(_App, {"action": "delete", "user_id": "alex"}, {"actor": "local"})
        self.assertTrue(ok_del["ok"])
        self.assertEqual(ok_del["active_user"], "owner")

    def test_teach_and_forget_concept(self):
        context_engine.teach(_App, {"label": "qwen4", "meaning": "Our lead architect model", "preference": "Keep replies concise"}, {"actor": "local"})
        v = context_engine.view(_App, {}, {"actor": "local"})
        self.assertEqual(v["profile"]["counts"]["concepts"], 1)
        self.assertEqual(v["profile"]["counts"]["preferences"], 1)

        f = context_engine.forget(_App, {"key": "qwen4"}, {"actor": "local"})
        self.assertTrue(f["removed"])
        v2 = context_engine.view(_App, {}, {"actor": "local"})
        self.assertEqual(v2["profile"]["counts"]["concepts"], 0)


if __name__ == "__main__":
    unittest.main()
