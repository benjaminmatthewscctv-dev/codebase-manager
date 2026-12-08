import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cbm import lanes


class LanesTests(unittest.TestCase):
    def _reset(self, tmp_file):
        lanes._loaded = False
        lanes._sessions.clear()
        lanes._sessions["default"] = {
            "id": "default", "lane_override": "auto", "project": None,
            "workspace": "", "topic": "", "last_lane": "chat", "turns": [], "updated": 0.0,
        }
        return mock.patch.object(lanes, "_path", lambda: tmp_file)

    def test_followup_inherits_meta_interview_context_and_routes_to_research(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sessions.json"
            with self._reset(p):
                c1 = lanes.classify(
                    "Send all agents to research the Interview Prep — Meta Controls Subject Matter Expert, Data Center Facility Operations",
                    projects={"codebase-manager": "D:/Dispatch"},
                )
                self.assertEqual(c1["lane"], "crew")
                self.assertIsNone(c1["named_project"])

                lanes.record_turn(
                    "Send all agents to research the Interview Prep — Meta Controls Subject Matter Expert, Data Center Facility Operations",
                    "Master interview roadmap covering BMS, EPMS, uptime, and troubleshooting.",
                    lane="crew", task_id="t-1",
                )

                c2 = lanes.classify(
                    "Additionally I want to fully understand the needs of the role and what I need to study.",
                    projects={"codebase-manager": "D:/Dispatch"},
                )
                self.assertEqual(c2["lane"], "research")
                self.assertTrue(c2["is_followup"])
                ctx = lanes.format_session_context("default")
                self.assertIn("Meta Controls Subject Matter Expert", ctx)
                self.assertIn("BMS, EPMS", ctx)

    def test_greenfield_business_creates_dedicated_workspace(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sessions.json"
            proj_root = Path(td) / "Projects"
            with self._reset(p):
                c = lanes.classify(
                    "I need to build a business that can generate 5k to 10k+ a month",
                    projects={"codebase-manager": "D:/Dispatch"},
                )
                self.assertEqual(c["lane"], "code")
                self.assertTrue(c["is_greenfield"])
                self.assertIsNone(c["named_project"])
                ws = lanes.ensure_greenfield_workspace("build a business that can generate 5k to 10k a month", root=proj_root)
                self.assertTrue(Path(ws).is_dir())
                self.assertTrue(str(ws).startswith(str(proj_root)))

    def test_crew_fanout_runs_all_four_agents_and_synthesizes(self):
        with mock.patch.object(lanes, "_ollama_chat_text", side_effect=lambda cfg, model, sys_p, usr_p, **kw: f"Detailed output for {sys_p[:45]}"), \
                mock.patch("cbm.webtools.search", return_value=[]):
            master = lanes.run_crew_fanout(
                {}, {"id": "t-crew"}, "Research Meta Controls SME Interview Prep",
                model="gemma4:12b", web_enabled=False,
            )
            self.assertIn("# Executive Summary (All 4 Agents)", master)
            for agent_name in ("Atlas", "Nova", "Koda", "Vega"):
                self.assertIn(f"## {agent_name} —", master)


if __name__ == "__main__":
    unittest.main()
