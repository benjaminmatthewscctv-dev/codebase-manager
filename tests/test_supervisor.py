"""Dispatcher Supervisor (Qwen 4 pre-flight prep & corrective steering) tests."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import supervisor  # noqa: E402


class SupervisorTests(unittest.TestCase):
    def test_prepare_builds_execution_package_with_prechecks(self):
        cfg = {"dispatch": {"supervisor_model": supervisor.DEFAULT_MODEL}}
        task = {"id": "t-sup1", "text": "Build an Android companion app screen", "plan": {"project": "Dispatch"}}

        def fake_qwen(c, sys_p, usr_p, **kw):
            return {
                "blueprint": "Build Compose screen in MainActivity.kt with clean state hoisting.",
                "files": ["android/app/src/main/java/MainActivity.kt"],
                "tools": ["read_file", "write_file", "run_command"],
                "apps": ["gradle", "adb"],
                "pre_approve": [{"tool": "run_pc_app", "target": "adb", "why": "Deploy debug APK"}],
                "web_query": "",
                "acceptance": ["Gradle assembleDebug succeeds with 0 errors"],
            }

        prep = supervisor.prepare(cfg, task, "Build Android screen", "workroom", "Dispatch", "D:/Dispatch",
                                  ["read_file", "write_file", "run_command", "run_pc_app"], web=False, call_fn=fake_qwen)
        self.assertEqual(prep["model"], supervisor.DEFAULT_MODEL)
        self.assertIn("Compose screen", prep["blueprint"])
        self.assertEqual(prep["pre_checks"][0]["tool"], "run_pc_app")
        block = supervisor.format_prep_block(prep)
        self.assertIn("Qwen4-35B-A3B-OBLITERATED", block)
        self.assertIn("Gradle assembleDebug", block)

    def test_checkin_returns_corrective_guidance_and_manual_trigger(self):
        cfg = {"dispatch": {"supervisor_model": supervisor.DEFAULT_MODEL}}
        task = {"id": "t-sup2", "text": "Build an Android app"}

        def fake_steer(c, sys_p, usr_p, **kw):
            return {
                "status": "steer",
                "quality_score": 58,
                "diagnosis": "Worker is missing manifest permission and using deprecated API.",
                "guidance": "Add INTERNET permission to AndroidManifest.xml and switch to ViewModel state.",
            }

        res = supervisor.checkin(cfg, task, {"blueprint": "Clean Compose app"},
                                 ["step 1: read_file(build.gradle)", "step 2: write_file(Main.kt) -> Exit code 1"],
                                 step_num=2, consecutive_errors=2, call_fn=fake_steer)
        self.assertEqual(res["status"], "steer")
        self.assertEqual(res["quality_score"], 58)
        self.assertIn("AndroidManifest.xml", res["guidance"])

        r = supervisor.request_checkin("t-sup2", {"actor": "local"})
        self.assertTrue(r["ok"])
        self.assertTrue(supervisor.consume_manual_checkin("t-sup2"))
        self.assertFalse(supervisor.consume_manual_checkin("t-sup2"))


if __name__ == "__main__":
    unittest.main()
