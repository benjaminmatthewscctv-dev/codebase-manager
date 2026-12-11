import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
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

    def test_context_engine_fuzzy_and_phonetic_misspelling_matching(self):
        from cbm import context_engine
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            with mock.patch.object(context_engine, "_base_dir", lambda: td_path):
                context_engine._registry = None
                context_engine._profiles.clear()
                context_engine.teach(
                    None,
                    {"label": "Cyberdeck", "kind": "project", "aliases": ["the deck"],
                     "meaning": "Local Cyberdeck hardware device [lane: code]"},
                    {"actor": "local", "route": "local"},
                )
                context_engine.teach(
                    None,
                    {"label": "ScrapWired", "kind": "project", "aliases": [],
                     "meaning": "Electronics reverse-engineering YouTube channel"},
                    {"actor": "local", "route": "local"},
                )
                context_engine.teach(
                    None,
                    {"label": "Qwen 4", "kind": "workflow", "aliases": [],
                     "meaning": "Local Qwen 4 reasoning model"},
                    {"actor": "local", "route": "local"},
                )
                # Misspelling: "cyberdack" -> Cyberdeck
                h1 = context_engine.resolve_mentions("connect to the cyberdack over ssh")
                self.assertTrue(h1 and h1[0]["label"] == "Cyberdeck")
                self.assertEqual(h1[0]["preferred_lane"], "code")
                # Spoken spacing / misspelling: "scrap wire" -> ScrapWired
                h2 = context_engine.resolve_mentions("give me a scrap wire short idea")
                self.assertTrue(h2 and h2[0]["label"] == "ScrapWired")
                # Spoken phonetic homophone: "quinn four" -> Qwen 4
                h3 = context_engine.resolve_mentions("ask quinn four to brainstorm")
                self.assertTrue(h3 and h3[0]["label"] == "Qwen 4")

    def test_entity_registry_canonicalizer_and_misdirect_learning(self):
        from cbm import entities
        with tempfile.TemporaryDirectory() as td:
            ep = Path(td) / "entities.json"
            with mock.patch.object(entities, "_path", lambda: ep):
                entities._loaded = False
                ents = entities.resolve_entities("connect to the cyberdack and flash giga r1 wifi")
                names = [e["name"] for e in ents]
                self.assertIn("Cyberdeck", names)
                self.assertIn("GIGA R1 WiFi", names)
                hdr, no_web = entities.canonicalize_prompt("connect to cyberdack", ents)
                self.assertTrue(no_web)
                self.assertIn("RESOLVED ENTITIES", hdr)


if __name__ == "__main__":
    unittest.main()
