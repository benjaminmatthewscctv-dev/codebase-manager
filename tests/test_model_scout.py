"""Tests for Dispatcher Coding & Groundbreaking Research Model Scout, Web Review Dossiers & Auto-Pull."""
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import capacity, config, dispatch, hub, model_scout, modelpick, webtools  # noqa: E402

GB = capacity.GB


def _fake_probe(cfg=None, fresh=False):
    return {
        "threads": 24,
        "card": "AMD Radeon RX 9070 XT",
        "memory": {
            "ram_total": 64 * GB,
            "ram_free": 38 * GB,
            "commit_limit": 96 * GB,
            "commit_free": 44 * GB,
        },
        "vram": {
            "total": 16 * GB,
            "known": True,
            "used": 1 * GB,
            "ours": 0,
            "servers": 0,
            "others": 1 * GB,
            "spilled": 0,
            "holders": [],
        },
        "ollama": {"parallel": 4, "source": "OLLAMA_NUM_PARALLEL", "runners": []},
    }


class _Elevation:
    listeners = []

    def ready(self):
        return False, "not in test"


class ModelScoutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cbm-scout-"))
        self.orig_data = config.DATA
        self.orig_intel = model_scout.WORLD_INTEL_FILE
        config.DATA = self.tmp / "data"
        config.DATA.mkdir(parents=True, exist_ok=True)
        model_scout.WORLD_INTEL_FILE = self.tmp / "world_db" / "model_intelligence.json"

    def tearDown(self):
        config.DATA = self.orig_data
        model_scout.WORLD_INTEL_FILE = self.orig_intel
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pareto_scoring_web_review_harvesting_and_agent_briefing(self):
        vram_budget = int(14.25 * GB)  # 16 GB card minus 1 GB desktop minus 0.75 GB reserve

        # 30B-A3B MoE in IQ4_XS (12.8 GB) fits 100% in 16 GB VRAM with 2+ slots and outscores a 14B dense model,
        # while a 70B dense model (40 GB) is penalized because it spills out of 16 GB VRAM!
        moe_30b = model_scout.compute_pareto_score(
            "unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF",
            int(12.8 * GB),
            30.5,
            ["completion", "tools"],
            "coding",
            vram_budget,
            created="2026-06-01",
        )
        dense_7b = model_scout.compute_pareto_score(
            "bartowski/Qwen2.5-Coder-7B-Instruct-GGUF",
            int(4.4 * GB),
            7.6,
            ["completion", "tools"],
            "coding",
            vram_budget,
            created="2025-02-01",
        )
        spilled_70b = model_scout.compute_pareto_score(
            "unsloth/Qwen2.5-Coder-70B-Instruct-GGUF",
            int(40.0 * GB),
            70.0,
            ["completion", "tools"],
            "coding",
            vram_budget,
        )
        self.assertTrue(moe_30b["is_moe"])
        self.assertEqual(moe_30b["active_params_b"], 3.0)
        self.assertTrue(moe_30b["fits_vram"])
        self.assertGreater(moe_30b["pareto_score"], dense_7b["pareto_score"])
        self.assertFalse(spilled_70b["fits_vram"])
        self.assertGreater(dense_7b["pareto_score"], spilled_70b["pareto_score"])

        # Web review & benchmark harvester extracts SWE-bench, LiveCodeBench, GPQA, strengths & sources
        fake_hits = [
            {
                "title": "Qwen3-Coder-30B-A3B Review & Coding Benchmarks",
                "url": "https://example.org/qwen3-coder-review",
                "text": "Achieves SWE-bench Verified 54.2% and LiveCodeBench 66.8% with reliable tool-calling and repo-level refactoring at 3B active parameters.",
            },
            {
                "title": "Frontier STEM Evaluation",
                "url": "https://example.org/stem-eval",
                "text": "Strong chain-of-thought reasoning with GPQA Diamond 64.5% and AIME 72.0%.",
            },
        ]
        with mock.patch.object(webtools, "results", lambda q, n=5: fake_hits), \
                mock.patch.object(model_scout, "_fetch_hf_readme_excerpt", lambda repo, timeout=8.0: ""), \
                mock.patch.object(capacity, "probe", _fake_probe):
            dos = model_scout.research_model_on_web(
                {},
                "hf.co/unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF:IQ4_XS",
                track="coding",
                size_bytes=int(12.8 * GB),
                params_b=30.5,
                caps=["completion", "tools"],
                allow_web=True,
            )
            self.assertEqual(dos["benchmarks"]["SWE-bench"], 54.2)
            self.assertEqual(dos["benchmarks"]["LiveCodeBench"], 66.8)
            self.assertEqual(dos["benchmarks"]["GPQA"], 64.5)
            self.assertEqual(dos["web_sources_count"], 2)
            self.assertTrue(any("coding" in s or "refactoring" in s for s in dos["strengths"]))

            st = model_scout._default_state()
            st["dossiers"][dos["key"]] = dos
            model_scout._save_state(st)
            self.assertTrue(model_scout.WORLD_INTEL_FILE.is_file())

            brief = model_scout.agent_briefing_block(
                {"dispatch": {"model_scout_share_with_agents": True}},
                "local",
                "hf.co/unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF:IQ4_XS",
                "code",
            )
            self.assertIn("DISPATCHER MODEL INTELLIGENCE BRIEFING", brief)
            self.assertIn("SWE-bench 54.2%", brief)

            bonus, why = model_scout.dossier_bonus_points(
                "hf.co/unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF:IQ4_XS", "code"
            )
            self.assertGreater(bonus, 4.0)
            self.assertIn("SWE-bench", why)

    def test_scout_triggers_auto_pull_for_coding_and_frontier_research_upgrades(self):
        def fake_hf_get(path, timeout=20):
            if path.startswith("/models?search=Qwen3-Coder"):
                return [{"id": "unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF", "downloads": 42000, "tags": ["gguf"]}]
            if path.startswith("/models?search=Qwen3-30B-A3B"):
                return [{"id": "unsloth/Qwen3-30B-A3B-Reasoning-GGUF", "downloads": 38000, "tags": ["gguf"]}]
            if path.startswith("/models?"):
                return []
            repo = urllib.parse_unquote(path.split("/models/")[1].split("?")[0].replace("/tree/main", ""))
            base = repo.split("/")[1].replace("-GGUF", "")
            if path.endswith("/tree/main"):
                return [{"path": f"{base}-IQ4_XS.gguf", "size": int(12.6 * GB)}]
            return {
                "id": repo,
                "downloads": 40000,
                "likes": 120,
                "gated": False,
                "createdAt": "2026-08-15T00:00:00Z",
                "gguf": {
                    "total": 30.5e9,
                    "context_length": 32768,
                    "chat_template": "{% if tools %}<tool_call><think>{% endif %}",
                },
                "siblings": [{"rfilename": f"{base}-IQ4_XS.gguf"}],
            }

        import urllib.parse
        urllib.parse_unquote = urllib.parse.unquote

        cfg = {
            "roots": [str(self.tmp)],
            "containers": [],
            "dispatch": {
                "model_scout_enabled": True,
                "model_scout_auto_pull": True,
                "model_scout_min_gain": 3.0,
            },
        }
        with mock.patch.object(hub, "_get", fake_hf_get), \
                mock.patch.object(hub, "_ollama_manifest_ok", lambda repo, q: True), \
                mock.patch.object(webtools, "results", lambda q, n=5: [
                    {"title": "Benchmark Review", "url": "https://example.org/rev", "text": "SWE-bench 55.0% and GPQA 66.2% with fast MoE tool calling."}
                ]), \
                mock.patch.object(model_scout, "_fetch_hf_readme_excerpt", lambda repo, timeout=8.0: ""), \
                mock.patch.object(capacity, "probe", _fake_probe), \
                mock.patch.object(dispatch.elevate, "get", lambda c: _Elevation()), \
                mock.patch.object(dispatch, "_http", lambda url, *a, **k: {"models": []}):
            d = dispatch.Dispatcher(cfg)
            d.settings.update(pc_control="ask", level=1, web=True)
            d.availability = lambda: {
                "claude": {"available": False, "why": ""},
                "gemini": {"available": False, "why": ""},
                "local": {
                    "available": True,
                    "why": "",
                    "models": ["bartowski/Qwen2.5-Coder-7B-Instruct-GGUF:Q4_K_M"],
                    "tools": ["bartowski/Qwen2.5-Coder-7B-Instruct-GGUF:Q4_K_M"],
                    "info": [{
                        "name": "bartowski/Qwen2.5-Coder-7B-Instruct-GGUF:Q4_K_M",
                        "size": int(4.4 * GB),
                        "params": "7.6B",
                        "caps": ["completion", "tools"],
                    }],
                },
            }
            queued_tasks = []
            d._enqueue = lambda task: queued_tasks.append(task)

            res = model_scout.scout_and_pull(cfg, dispatcher=d, fresh_web=True, allow_auto_pull=True)
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["triggered_pulls"]), 2)
            tracks_pulled = {p["track"] for p in res["triggered_pulls"]}
            self.assertEqual(tracks_pulled, {"coding", "frontier_research"})

            # Wait briefly for `_plan` threads to self-approve both `auto_scout=True` pulls even at level=1!
            deadline = time.time() + 3.0
            while time.time() < deadline and len(queued_tasks) < 2:
                time.sleep(0.02)
            self.assertEqual(len(queued_tasks), 2)
            self.assertTrue(all(t["grant"]["auto"] for t in queued_tasks))


if __name__ == "__main__":
    unittest.main()
