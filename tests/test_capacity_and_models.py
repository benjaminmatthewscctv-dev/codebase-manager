"""How many jobs may run at once, which local model a job gets, and what the Hub is allowed to offer.

Nothing here starts a process, talks to Ollama or reads the Hub: the probes and the Hub's answers are fed by hand.
Run from the codebase-manager folder:  python -m unittest discover -s tests -v
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import capacity, config, hub, modelpick  # noqa: E402

GB = capacity.GB
_real = (config.DATA, hub._get)
_tmp = None


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp


def tearDownModule():
    config.DATA, hub._get = _real
    shutil.rmtree(_tmp, ignore_errors=True)


def probe(total=16, others=4.0, servers=0.0, ours=0.0, parallel=1, threads=16, commit_free=20, ram_free=32):
    return {"threads": threads, "card": "test card",
            "memory": {"ram_total": 64 * GB, "ram_free": ram_free * GB, "commit_limit": 84 * GB,
                       "commit_free": commit_free * GB},
            "vram": {"total": int(total * GB), "known": True, "used": int((others + servers + ours) * GB),
                     "ours": int(ours * GB), "servers": int(servers * GB), "others": int(others * GB),
                     "spilled": 0, "holders": []},
            "ollama": {"parallel": parallel, "source": "test", "runners": []}}


# What this PC had installed when the picker was written: name, GB on disk, parameters, capabilities.
INSTALLED = [{"name": n, "size": int(s * GB), "params": p, "caps": c.split()} for n, s, p, c in (
    ("deepseek-r1:1.5b", 1.0, "1.8B", "tools thinking completion"),
    ("qwen3.5:9b", 6.1, "9.7B", "completion vision tools thinking"),
    ("bimo:latest", 6.1, "9.7B", "completion vision tools thinking"),      # a persona built on qwen3.5:9b
    ("maralgpt:latest", 5.2, "9.0B", "tools thinking completion"),
    ("qwen3:14b", 8.6, "14.8B", "completion tools thinking"),
    ("qwen2.5-coder:14b", 8.4, "14.8B", "completion tools insert"),
    ("gpt-oss:20b", 12.8, "20.9B", "completion tools thinking"),
    ("devstral:24b", 13.3, "23.6B", "completion tools"),
    ("orcarouter/Qwen3.8-27B-Uncensored:latest", 16.5, "27.3B", "completion vision tools thinking"),
    ("llava:latest", 4.4, "7B", "completion vision"),
    ("nomic-embed-text:latest", 0.3, "137M", "embedding"))]
next(m for m in INSTALLED if m["name"] == "bimo:latest")["derived"] = True


class Probe(unittest.TestCase):
    ROWS = {"ok": True, "owner": 100, "rows": [
        {"pid": 1, "parent": 100, "name": "llama-server.exe", "dedicated": 5 * GB, "shared": 4 * GB,
         "cmd": "llama-server.exe --model x -c 8192 -np 1 --flash-attn on"},
        {"pid": 2, "parent": 100, "name": "llama-server.exe", "dedicated": 0, "shared": 0,
         "cmd": "llama-server.exe --model e -c 512 -np 1 --embedding"},
        {"pid": 3, "parent": 200, "name": "llama-server.exe", "dedicated": 6 * GB, "shared": 0,
         "cmd": "llama-server.exe --model v -c 8192 -np 1"},
        {"pid": 4, "parent": 9, "name": "dwm.exe", "dedicated": 2 * GB, "shared": 0, "cmd": None}]}

    def test_graphics_memory_is_split_into_ours_other_servers_and_the_rest(self):
        got = capacity.read_rows(self.ROWS)
        self.assertEqual((got["ours"], got["servers"], got["others"]), (5 * GB, 6 * GB, 2 * GB))
        self.assertEqual(got["used"], 13 * GB)
        self.assertEqual(got["spilled"], 4 * GB)                     # only our own model's overflow is counted
        self.assertEqual([h["name"] for h in got["holders"]], ["llama-server", "dwm"])
        self.assertTrue(got["holders"][0]["server"])

    def test_a_runner_of_another_ollama_is_not_ours(self):
        runners = {r["pid"]: r for r in capacity.read_rows(self.ROWS)["runners"]}
        self.assertTrue(runners[1]["ours"])
        self.assertFalse(runners[3]["ours"])
        self.assertEqual((runners[1]["parallel"], runners[1]["ctx"]), (1, 8192))
        self.assertTrue(runners[2]["embedding"])

    def test_the_cards_own_count_is_believed_over_the_sum_of_the_processes(self):
        got = capacity.read_rows(dict(self.ROWS, card=12 * GB))     # the desktop's 2 GB was partly counted twice
        self.assertEqual((got["used"], got["ours"], got["servers"], got["others"]), (12 * GB, 5 * GB, 6 * GB, 1 * GB))
        self.assertEqual(capacity.read_rows(dict(self.ROWS, card=3 * GB))["others"], 0)

    def test_one_row_arrives_as_an_object_and_nothing_arrives_as_unknown(self):
        self.assertEqual(capacity.read_rows({"ok": True, "owner": 1, "rows": self.ROWS["rows"][3]})["others"], 2 * GB)
        self.assertFalse(capacity.read_rows(None)["known"])
        self.assertFalse(capacity.read_rows({"ok": False, "rows": []})["known"])

    def test_the_budget_counts_ollamas_own_memory_as_free(self):
        p = probe(total=16, others=4, servers=6, ours=5)
        self.assertEqual(capacity.vram_budget({}, p), int((16 - 4 - 6 - 0.75) * GB))
        self.assertEqual(capacity.vram_budget({}, p, nominal=True), int((16 - 4 - 0.75) * GB))
        self.assertIsNone(capacity.vram_budget({}, probe(total=0)))

    def test_every_slot_is_another_context_window(self):
        self.assertEqual(capacity.model_bytes(9 * GB), 9 * GB + capacity.SLOT_BYTES)
        self.assertEqual(capacity.model_bytes(9 * GB, slots=4), 9 * GB + 4 * capacity.SLOT_BYTES)
        self.assertEqual(capacity.suggest_parallel({}, probe(total=16, others=4), 6 * GB), 8)
        self.assertEqual(capacity.suggest_parallel({}, probe(total=16, others=4), 9 * GB), 3)
        self.assertEqual(capacity.suggest_parallel({}, probe(total=16, others=4), 14 * GB), 0)


class Limits(unittest.TestCase):
    def test_auto_follows_the_tightest_of_threads_commit_and_ram(self):
        lim = capacity.limits({}, probe(threads=16, commit_free=17, ram_free=32))
        self.assertEqual((lim["total"], lim["claude"], lim["gemini"], lim["local"]), (8, 6, 4, 1))
        self.assertEqual(capacity.limits({}, probe(commit_free=7))["total"], 3)
        self.assertIn("committed memory", capacity.limits({}, probe(commit_free=7))["why"]["total"])

    def test_auto_never_falls_below_two_nor_climbs_above_twelve(self):
        self.assertEqual(capacity.limits({}, probe(commit_free=1))["total"], 2)
        self.assertEqual(capacity.limits({}, probe(threads=64, commit_free=200, ram_free=200))["total"], 12)

    def test_local_is_the_number_of_requests_ollama_answers_side_by_side(self):
        self.assertEqual(capacity.limits({}, probe(parallel=4))["local"], 4)

    def test_a_number_in_the_config_wins_and_nonsense_is_ignored(self):
        cfg = {"dispatch": {"limits": {"total": 5, "claude": 2, "local": 3, "gemini": "auto"}}}
        lim = capacity.limits(cfg, probe())
        self.assertEqual((lim["total"], lim["claude"], lim["gemini"], lim["local"]), (5, 2, 4, 3))
        for bad in (0, -1, "many", True, None):
            self.assertEqual(capacity.limits({"dispatch": {"limits": {"total": bad}}}, probe())["total"], 8)

    def test_the_old_concurrency_setting_is_still_the_total(self):
        self.assertEqual(capacity.limits({"dispatch": {"concurrency": 3}}, probe())["total"], 3)
        self.assertEqual(capacity.limits({"dispatch": {"concurrency": "auto"}}, probe())["total"], 8)


class Kinds(unittest.TestCase):
    def test_the_kind_is_read_from_the_owners_words_and_the_scope(self):
        for text, scope, kind in (
                ("what is in this screenshot.png", "read", "vision"),
                ("fix the bug in the uploader", "workroom", "code"),
                ("add a line to notes.txt", "workroom", "code"),          # work in a room is work on files
                ("why does the function return None", "read", "code"),
                ("compare the two designs and explain the trade-offs for me in some depth please", "read", "reasoning"),
                ("what time is it", "read", "quick"),
                ("tell me everything there is to know about the projects on this drive and how they relate to one "
                 "another", "read", "general"),
                ("restart the print spooler", "machine", "general")):
            self.assertEqual(modelpick.kind_of(text, scope), kind, text)

    def test_names_are_read_for_size_generation_and_family(self):
        self.assertEqual(modelpick.params_b("qwen3:14b"), 14.0)
        self.assertEqual(modelpick.params_b("anything", "14.8B"), 14.8)
        self.assertEqual(modelpick.params_b("nomic", "137M"), 0.137)
        self.assertEqual(modelpick.params_b("repo", 14_770_033_664), 14.770033664)
        self.assertEqual(modelpick.stem("bartowski/Qwen2.5-Coder-14B-Instruct-GGUF"), "qwen2.5-coder")
        self.assertEqual(modelpick.stem("hf.co/bartowski/Qwen2.5-Coder-14B-Instruct-GGUF:Q4_K_M"), "qwen2.5-coder")
        self.assertEqual(modelpick.stem("orcarouter/Qwen3.8-27B-Uncensored:latest"), "qwen3.8")
        self.assertEqual((modelpick.version("qwen3.5:9b"), modelpick.version("devstral:24b")), (3.5, 0.0))
        self.assertEqual(modelpick.version("mistralai/Ministral-3-14B-Reasoning-2512-GGUF"), 3.0)   # not the date
        self.assertEqual(modelpick.line("unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF"), "qwen-coder")
        self.assertEqual(modelpick.line("qwen2.5-coder:14b"), modelpick.line("unsloth/Qwen3-Coder-30B-GGUF"))
        self.assertNotEqual(modelpick.line("qwen3:14b"), modelpick.line("qwen2.5-coder:14b"))

    def test_an_installed_model_and_its_hub_repository_are_the_same_model(self):
        self.assertTrue(modelpick.same_model("qwen2.5-coder:14b", 14.8, "bartowski/Qwen2.5-Coder-14B-Instruct-GGUF",
                                             14.77))
        self.assertFalse(modelpick.same_model("qwen2.5-coder:14b", 14.8, "bartowski/Qwen2.5-Coder-32B-Instruct-GGUF",
                                              32.8))
        self.assertFalse(modelpick.same_model("qwen3:14b", 14.8, "bartowski/Qwen2.5-Coder-14B-Instruct-GGUF", 14.77))


class Picking(unittest.TestCase):
    def pick(self, kind, budget_gb=10.3, **kw):
        kw.setdefault("need_tools", True)
        return modelpick.pick(INSTALLED, kind, budget=None if budget_gb is None else int(budget_gb * GB), **kw)

    def test_a_code_job_gets_the_coding_model_that_fits(self):
        got = self.pick("code", resident="qwen3:14b")
        self.assertEqual(got["model"], "qwen2.5-coder:14b")
        self.assertTrue(got["fits"])
        self.assertIsNone(got["warning"])
        self.assertIn("a coding model", got["why"])

    def test_a_bigger_coding_model_wins_once_it_fits(self):
        self.assertEqual(self.pick("code", budget_gb=15)["model"], "devstral:24b")
        self.assertEqual(self.pick("code", budget_gb=None)["model"], "devstral:24b")    # size unknown: nothing left out

    def test_a_model_larger_than_the_card_is_never_picked_while_something_fits(self):
        for kind in modelpick.KINDS:
            got = self.pick(kind, preferred="orcarouter/Qwen3.8-27B-Uncensored:latest")
            self.assertNotEqual(got["model"], "orcarouter/Qwen3.8-27B-Uncensored:latest", kind)
            self.assertTrue(got["fits"], kind)

    def test_a_reasoning_job_gets_a_thinking_model_and_a_quick_one_the_loaded_model(self):
        self.assertEqual(self.pick("reasoning", resident="qwen3:14b")["model"], "qwen3:14b")
        self.assertEqual(self.pick("quick", resident="qwen3:14b")["model"], "qwen3:14b")
        self.assertEqual(self.pick("quick")["model"], "qwen3.5:9b")           # nothing loaded: the mid-sized one

    def test_a_stock_model_beats_a_persona_built_on_it(self):
        got = self.pick("general", budget_gb=7)
        rows = {r["name"]: r for r in got["ranked"]}
        self.assertEqual(got["model"], "qwen3.5:9b")
        self.assertGreater(rows["qwen3.5:9b"]["points"], rows["bimo:latest"]["points"] + 10)
        self.assertIn("built on another model", rows["bimo:latest"]["why"])

    def test_when_nothing_good_fits_the_one_that_overflows_least_is_used_and_it_says_so(self):
        got = self.pick("code", budget_gb=4.65, resident="qwen3:14b")
        # Not the 1.5B that fits, not the 14B that is loaded, and not the slightly smaller model with fewer points.
        self.assertEqual(got["model"], "qwen3.5:9b")
        self.assertFalse(got["fits"])
        self.assertIn("will sit in system RAM", got["warning"])
        self.assertIn("overflows least", got["why"])

    def test_tools_are_required_only_when_asked_for(self):
        self.assertNotIn("llava:latest", [r["name"] for r in self.pick("vision")["ranked"]])
        self.assertIn("llava:latest", [r["name"] for r in self.pick("vision", need_tools=False)["ranked"]])
        self.assertNotIn("nomic-embed-text:latest", [r["name"] for r in self.pick("general", need_tools=False)["ranked"]])

    def test_the_owner_can_settle_a_kind_outright(self):
        got = self.pick("code", pinned="devstral:24b")
        self.assertEqual(got["model"], "devstral:24b")
        self.assertFalse(got["fits"])
        self.assertIsNotNone(got["warning"])                        # their choice stands, and they are told the cost
        self.assertEqual(self.pick("code", pinned="not-installed:1b")["model"], "qwen2.5-coder:14b")

    def test_a_model_a_hair_over_the_room_there_is_still_counts_as_fitting(self):
        self.assertEqual(self.pick("general", budget_gb=6.6)["model"], "qwen3.5:9b")      # needs 6.7: an estimate
        self.assertEqual(self.pick("general", budget_gb=6.0)["model"], "maralgpt:latest")  # needs 5.8; 6.7 is too far

    def test_more_slots_need_more_room(self):
        self.assertEqual(self.pick("code", budget_gb=10.3, slots=1)["model"], "qwen2.5-coder:14b")
        self.assertEqual(self.pick("code", budget_gb=10.3, slots=5)["model"], "qwen3.5:9b")

    def test_nothing_installed_says_so(self):
        self.assertEqual(modelpick.pick([], "code")["model"], "")
        self.assertIn("no installed model can use tools", modelpick.pick(INSTALLED[-2:], "code", need_tools=True)["why"])

    def test_practice_results_count_once_there_are_enough_of_them(self):
        self.assertEqual(modelpick.practice_points({"build": [9, 9]}, "code"), (0.0, None))       # too few yet
        up, why = modelpick.practice_points({"build": [10, 10], "fix": [10, 10]}, "code")
        self.assertTrue(0 < up <= modelpick.PRACTICE_UP)
        self.assertEqual(why, "100% on 20 practice jobs")
        down, _ = modelpick.practice_points({"all": [0, 30]}, "general")
        self.assertTrue(-modelpick.PRACTICE_DOWN <= down < 0)
        self.assertEqual(modelpick.practice_points({"all": [30, 30]}, "vision"), (0.0, None))    # it says nothing
        # Two coding models that both fit: the bigger one fails practice builds while the 14B passes them, so the 14B wins.
        learned = {"devstral:24b": {"build": [0, 40], "all": [0, 40]},
                   "qwen2.5-coder:14b": {"build": [38, 40], "all": [38, 40]}}
        self.assertEqual(self.pick("code", budget_gb=15)["model"], "devstral:24b")
        got = self.pick("code", budget_gb=15, practice=learned)
        self.assertEqual(got["model"], "qwen2.5-coder:14b")
        self.assertIn("95% on 40 practice jobs", got["why"])


def tree(stem_name, sizes):
    return [{"path": f"{stem_name}-{q}.gguf", "size": 1, "lfs": {"size": int(gb * GB)}} for q, gb in sizes.items()]


class HubFiles(unittest.TestCase):
    FILES = tree("Model-14B", {"Q2_K": 5.4, "Q3_K_M": 6.8, "Q4_K_S": 8.0, "Q4_K_M": 8.4, "Q8_0": 14.6, "f16": 27.5}) + [
        {"path": "mmproj-Model-14B-Q4_K_M.gguf", "size": int(0.8 * GB)},
        {"path": "Model-14B-Q4_K_M-00001-of-00002.gguf", "size": int(4 * GB)},
        {"path": "sub/Model-14B-Q4_K_M.gguf", "size": int(8 * GB)},
        {"path": "README.md", "size": 900}]

    def test_the_four_bit_file_is_taken_when_it_fits_and_a_smaller_one_when_it_does_not(self):
        self.assertEqual(hub.choose_file(self.FILES)["quant"], "Q4_K_M")
        self.assertEqual(hub.choose_file(self.FILES, budget=int(9.1 * GB))["quant"], "Q4_K_M")
        self.assertEqual(hub.choose_file(self.FILES, budget=int(8.8 * GB))["quant"], "Q4_K_S")
        self.assertEqual(hub.choose_file(self.FILES, budget=int(7.5 * GB))["quant"], "Q3_K_M")
        self.assertIsNone(hub.choose_file(self.FILES, budget=int(6 * GB)))       # 2-bit is never offered

    def test_a_named_quantisation_is_that_file_or_nothing(self):
        self.assertEqual(hub.choose_file(self.FILES, quant="q8_0")["size"], int(14.6 * GB))
        self.assertIsNone(hub.choose_file(self.FILES, quant="Q5_K_M"))

    def test_projectors_split_files_and_subfolders_are_not_the_model(self):
        self.assertEqual(hub.choose_file(self.FILES, quant="Q4_K_M")["path"], "Model-14B-Q4_K_M.gguf")

    def test_names_that_are_not_repositories_are_refused_before_anything_is_asked(self):
        hub._get = lambda path, timeout=20: self.fail("the Hub was asked about " + path)
        for bad in ("", "noslash", "a/b/c", "../etc/passwd", "a/b?x=1", "a b/c", "-x/y", "a/" + "b" * 120):
            with self.assertRaises(hub.HubError):
                hub.describe(bad)
        with self.assertRaises(hub.HubError):
            hub.resolve("good/repo", quant="Q4;rm")


class HubJudgement(unittest.TestCase):
    def judge(self, name, params, caps="completion tools", kind="code", budget_gb=10.3, size_gb=8.4):
        return hub.judge({"name": name, "size": int(size_gb * GB), "params": params, "caps": caps.split()},
                         INSTALLED, kind, int(budget_gb * GB))

    def test_what_is_already_installed_is_not_offered(self):
        self.assertIsNone(self.judge("bartowski/Qwen2.5-Coder-14B-Instruct-GGUF", 14.77))
        self.assertIsNone(self.judge("bartowski/Qwen_Qwen3-14B-GGUF".replace("Qwen_", ""), 14.8, kind="general"))

    def test_a_newer_generation_of_an_installed_line_is(self):
        why = self.judge("unsloth/Qwen3-Coder-14B-Instruct-GGUF", 14.8)
        self.assertIn("newer generation of qwen2.5-coder:14b", why)
        self.assertIsNone(self.judge("bartowski/Qwen2-Coder-14B-GGUF", 14.8))           # an older one is not

    def test_a_clearly_bigger_model_is_and_a_slightly_bigger_one_is_not(self):
        self.assertIn("20B parameters against 15B", self.judge("bartowski/Other-Coder-20B-GGUF", 20.0))
        self.assertIsNone(self.judge("bartowski/Other-Coder-16B-GGUF", 16.0))

    def test_a_specialist_is_when_nothing_installed_that_fits_is_one(self):
        self.assertIn("nothing installed that fits", self.judge("bartowski/Tiny-Coder-7B-GGUF", 7.0, budget_gb=7,
                                                                 size_gb=4.4))
        self.assertIsNone(self.judge("bartowski/Tiny-Coder-7B-GGUF", 7.0, size_gb=4.4))   # a coder that fits is here

    def test_a_model_that_is_not_for_the_job_is_not_offered_for_it(self):
        self.assertIsNone(self.judge("bartowski/Big-Chat-30B-GGUF", 30.0, kind="code"))
        self.assertIsNone(self.judge("bartowski/Big-Chat-30B-GGUF", 30.0, kind="vision"))


class HubLooking(unittest.TestCase):
    def setUp(self):
        self.asked = []
        shutil.rmtree(_tmp / "dispatch", ignore_errors=True)

        def get(path, timeout=20):
            self.asked.append(path)
            if path.startswith("/models?"):
                return [{"id": "bartowski/Qwen3-Coder-14B-Instruct-GGUF", "downloads": 9000, "tags": ["gguf", "code"]},
                        {"id": "bartowski/Qwen3-Coder-14B-abliterated-GGUF", "downloads": 99999, "tags": ["gguf"]},
                        {"id": "stranger/Great-Coder-14B-GGUF", "downloads": 88888, "tags": ["gguf"]},
                        {"id": "bartowski/Gated-Coder-14B-GGUF", "downloads": 500, "tags": ["gguf"], "gated": "auto"},
                        {"id": "unsloth/Huge-Coder-70B-GGUF", "downloads": 7000, "tags": ["gguf"]},
                        {"id": "bartowski/Qwen2.5-Coder-14B-Instruct-GGUF", "downloads": 6000, "tags": ["gguf"]}]
            repo = path.split("/models/")[1].split("?")[0].replace("/tree/main", "")
            base = repo.split("/")[1].replace("-GGUF", "")
            gb = 43.0 if "70B" in repo else 8.4
            if path.endswith("/tree/main"):
                return tree(base, {"Q4_K_M": gb, "Q3_K_M": gb * 0.8})
            return {"id": repo, "downloads": 9000, "likes": 5, "gated": False, "createdAt": "2026-09-01T00:00:00Z",
                    "gguf": {"total": 70e9 if "70B" in repo else 14.8e9, "context_length": 32768,
                             "chat_template": "{% if tools %}<tool_call>{% endif %}"},
                    "siblings": [{"rfilename": f"{base}-Q4_K_M.gguf"}]}

        hub._get = get

    def test_only_listed_publishers_and_plain_models_are_looked_at(self):
        found = [r["repo"] for r in hub.search("code", hub.PUBLISHERS)]
        self.assertEqual(found, ["bartowski/Qwen3-Coder-14B-Instruct-GGUF", "unsloth/Huge-Coder-70B-GGUF",
                                 "bartowski/Qwen2.5-Coder-14B-Instruct-GGUF"])

    def test_an_offer_fits_is_not_installed_and_says_why(self):
        got = hub.suggest({}, "code", INSTALLED, int(10.3 * GB), fresh=True)
        self.assertIsNone(got["error"])
        self.assertEqual([i["repo"] for i in got["items"]], ["bartowski/Qwen3-Coder-14B-Instruct-GGUF"])
        item = got["items"][0]
        self.assertEqual((item["name"], item["quant"]), ("hf.co/bartowski/Qwen3-Coder-14B-Instruct-GGUF:Q4_K_M",
                                                         "Q4_K_M"))
        self.assertIn("newer generation", item["why"])
        self.assertIn("tools", item["caps"])

    def test_the_hub_is_read_once_a_day_for_each_kind(self):
        self.assertTrue(hub.due({}, "code"))
        hub.suggest({}, "code", INSTALLED, int(10.3 * GB))
        self.assertFalse(hub.due({}, "code"))
        self.assertTrue(hub.due({}, "vision"))
        n = len(self.asked)
        again = hub.suggest({}, "code", INSTALLED, int(10.3 * GB))
        self.assertEqual(len(self.asked), n)
        self.assertTrue(again["cached"])
        self.assertEqual(len(again["items"]), 1)

    def test_a_look_that_failed_is_not_remembered(self):
        def down(path, timeout=20):
            raise hub.HubError("Hugging Face could not be read (URLError)")
        hub._get = down
        got = hub.suggest({}, "code", INSTALLED, int(10.3 * GB))
        self.assertIn("could not be read", got["error"])
        self.assertTrue(hub.due({}, "code"))

    def test_a_gated_repository_cannot_be_resolved(self):
        get = hub._get
        hub._get = lambda path, timeout=20: dict(get(path), gated="manual") if "?expand" in path else get(path)
        with self.assertRaises(hub.HubError) as e:
            hub.resolve("bartowski/Qwen3-Coder-14B-Instruct-GGUF")
        self.assertIn("gated", str(e.exception))

    def test_an_offer_is_made_once_and_never_after_a_no(self):
        self.assertTrue(hub.may_offer("a/b"))
        hub.offered("a/b", "t-000001")
        self.assertFalse(hub.may_offer("a/b"))
        hub.declined("c/d")
        self.assertFalse(hub.may_offer("c/d"))
        self.assertTrue(hub.may_offer("e/f"))

    def test_sharded_ollama_manifest_tags_are_skipped_or_refused(self):
        orig = hub._ollama_manifest_ok
        try:
            hub._ollama_manifest_ok = lambda repo, q: q != "Q4_K_M"
            with self.assertRaises(hub.HubError) as e:
                hub.resolve("bartowski/Qwen3-Coder-14B-Instruct-GGUF", quant="Q4_K_M")
            self.assertIn("sharded GGUF", str(e.exception))
            spec = hub.resolve("bartowski/Qwen3-Coder-14B-Instruct-GGUF", budget=int(10.3 * GB))
            self.assertEqual(spec["quant"], "Q3_K_M")
        finally:
            hub._ollama_manifest_ok = orig


if __name__ == "__main__":
    unittest.main()
