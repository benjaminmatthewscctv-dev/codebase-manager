"""Tests for D:\\ -> Hot CPU RAM mmap Model Cache & Dispatcher Max-Agent Flow."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import capacity, config, crew, dispatch, ram_cache  # noqa: E402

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
            "used": 8 * GB,
            "ours": 7 * GB,
            "servers": 0,
            "others": 1 * GB,
            "spilled": 0,
            "holders": [],
        },
        "ollama": {"parallel": 4, "source": "OLLAMA_NUM_PARALLEL", "runners": []},
    }


class RamCacheAndMaxFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cbm-ramcache-"))
        self.orig_data = config.DATA
        config.DATA = self.tmp / "data"
        config.DATA.mkdir(parents=True, exist_ok=True)
        ram_cache.unpin_all()
        ram_cache._modelfile_cache.clear()

        # Build a miniature OCI Ollama storage directory (`manifests/` + `blobs/`)
        self.store = self.tmp / "ollama_models"
        (self.store / "blobs").mkdir(parents=True)
        self.blob_a = self.store / "blobs" / "sha256-aaaa1111"
        self.blob_b = self.store / "blobs" / "sha256-bbbb2222"
        self.blob_a.write_bytes(b"G" * (3 * 1024 * 1024))  # 3 MB synthetic GGUF
        self.blob_b.write_bytes(b"M" * (4 * 1024 * 1024))  # 4 MB synthetic GGUF

        mf_a = self.store / "manifests" / "registry.ollama.ai" / "library" / "qwen3.5" / "9b"
        mf_a.parent.mkdir(parents=True, exist_ok=True)
        mf_a.write_text(json.dumps({
            "schemaVersion": 2,
            "layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:aaaa1111", "size": self.blob_a.stat().st_size}],
        }), encoding="utf-8")

        mf_b = self.store / "manifests" / "hf.co" / "bartowski" / "Qwen2.5-Coder-7B-GGUF" / "Q4_K_M"
        mf_b.parent.mkdir(parents=True, exist_ok=True)
        mf_b.write_text(json.dumps({
            "schemaVersion": 2,
            "layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:bbbb2222", "size": self.blob_b.stat().st_size}],
        }), encoding="utf-8")

    def tearDown(self):
        ram_cache.unpin_all()
        config.DATA = self.orig_data
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_manifest_discovery_mmap_pinning_lru_eviction_and_vram_options(self):
        cfg = {"dispatch": {"hot_ram_cache": True, "max_agent_flow": True, "hot_ram_budget_gb": 24.0}}
        with mock.patch.object(ram_cache, "_candidate_storage_roots", lambda: [self.store]), \
                mock.patch.object(ram_cache, "_http_json", side_effect=OSError("offline")), \
                mock.patch.object(capacity, "probe", _fake_probe):
            models = ram_cache.discover_models(cfg)
            names = {m["name"] for m in models}
            self.assertIn("qwen3.5:9b", names)
            self.assertIn("hf.co/bartowski/Qwen2.5-Coder-7B-GGUF:Q4_K_M", names)

            p1 = ram_cache.pin_model(cfg, "qwen3.5:9b")
            self.assertTrue(p1["ok"])
            self.assertFalse(p1["already_hot"])
            self.assertEqual(p1["total_bytes"], 3 * 1024 * 1024)
            self.assertTrue(ram_cache.is_pinned("qwen3.5:9b"))

            # Second touch is a Hot-RAM hit
            self.assertTrue(ram_cache.touch_for_vram(cfg, "qwen3.5:9b"))
            st = ram_cache.status(cfg, include_models=False)
            self.assertGreaterEqual(st["stats"]["ram_hits"], 1)
            self.assertEqual(st["tier2_hot_ram"]["pinned_count"], 1)

            # LRU eviction when budget is tighter than combined models (5 MB budget < 3 MB + 4 MB)
            with mock.patch.object(ram_cache, "load_settings", lambda c=None: {
                "enabled": True, "max_agent_flow": True, "auto_pin": True, "vram_handoff": True,
                "budget_gb": (5 * 1024 * 1024) / GB, "min_free_ram_gb": 1.0, "pinned_models": [],
            }):
                p2 = ram_cache.pin_model(cfg, "hf.co/bartowski/Qwen2.5-Coder-7B-GGUF:Q4_K_M", auto=True, persist=False)
                self.assertTrue(p2["ok"])
                self.assertIn("qwen3.5:9b", p2["evicted"])
                self.assertFalse(ram_cache.is_pinned("qwen3.5:9b"))
                self.assertTrue(ram_cache.is_pinned("hf.co/bartowski/Qwen2.5-Coder-7B-GGUF:Q4_K_M"))

            opts = ram_cache.plan_vram_options(cfg, "hf.co/bartowski/Qwen2.5-Coder-7B-GGUF:Q4_K_M", desired_ctx=8192, probe_data=_fake_probe())
            self.assertEqual(opts["num_gpu"], 999)
            self.assertEqual(opts["num_ctx"], 8192)

            unp = ram_cache.unpin_model(cfg, "hf.co/bartowski/Qwen2.5-Coder-7B-GGUF:Q4_K_M")
            self.assertTrue(unp["removed"])
            self.assertEqual(ram_cache.pinned_bytes(), 0)

    def test_max_agent_flow_scales_capacity_and_coalesces_gpu_cohorts_without_starvation(self):
        p = _fake_probe()
        # Standard mode keeps legacy 12 / parallel=4 behavior
        std_lim = capacity.limits({}, p)
        self.assertEqual(std_lim["total"], 12)
        self.assertEqual(std_lim["local"], 4)

        # Max-Agent Flow scales total up to 24 (on 24 threads / 38 GB free RAM) and local to 12 (4 GPU + 6 CPU + 4 staged, capped by total)
        flow_cfg = {"dispatch": {"max_agent_flow": True, "hot_ram_cache": True}}
        flow_lim = capacity.limits(flow_cfg, p)
        self.assertGreater(flow_lim["total"], 12)
        self.assertGreaterEqual(flow_lim["local"], 12)
        ceil = capacity.max_limits_ceiling(flow_cfg, p)
        self.assertEqual(ceil["total"], 32)
        self.assertGreaterEqual(ceil["local"], 12)

        # Gate cohort coalescing: m1 is active in VRAM (4 slots), m2 arrives, then m1_b and m1_c arrive:
        # With coalesce=True (max_overtake=2), m1_b and m1_c share the open m1 GPU slots immediately,
        # then a 3rd late m1_d does NOT overtake m2 so m2 is never starved!
        gate = dispatch._Gate(max_overtake=2)
        t_m1_a = gate.join("gemma4:12b")
        self.assertTrue(gate.enter(t_m1_a, slots=4, timeout=0, coalesce=True))
        t_m2 = gate.join("qwen3:14b")
        t_m1_b = gate.join("gemma4:12b")
        t_m1_c = gate.join("gemma4:12b")
        t_m1_d = gate.join("gemma4:12b")

        self.assertEqual(gate.next_other_model("gemma4:12b"), "qwen3:14b")
        self.assertFalse(gate.enter(t_m2, slots=4, timeout=0, coalesce=True))
        self.assertTrue(gate.enter(t_m1_b, slots=4, timeout=0, coalesce=True))
        self.assertTrue(gate.enter(t_m1_c, slots=4, timeout=0, coalesce=True))
        # Anti-starvation cap hit (2 overtakes): t_m1_d must wait for t_m2's cohort!
        self.assertFalse(gate.enter(t_m1_d, slots=4, timeout=0, coalesce=True))

        # Drain m1 cohort -> last leave() signals empty=True and next_distinct="qwen3:14b" for VRAM->RAM handoff!
        self.assertEqual(gate.leave(), (False, "qwen3:14b"))
        self.assertEqual(gate.leave(), (False, "qwen3:14b"))
        self.assertEqual(gate.leave(), (True, "qwen3:14b"))

        # Now t_m2 enters GPU VRAM cleanly
        self.assertTrue(gate.enter(t_m2, slots=4, timeout=0, coalesce=True))
        self.assertEqual(gate.leave(), (True, "gemma4:12b"))
        self.assertTrue(gate.enter(t_m1_d, slots=4, timeout=0, coalesce=True))
        gate.leave()


if __name__ == "__main__":
    unittest.main()
