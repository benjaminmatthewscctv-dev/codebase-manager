"""Dispatch shares one Ollama with the household robot, and must not make it reload the model that is loaded.

Ollama reloads a model when a request names other loading options than it was loaded with. Dispatch named
`num_gpu` on every request and the robot named none, so each threw the other's copy out, 42 times in the morning
of 22 December 2026; the last reload never finished, and the agents' chat was silent for the rest of the day
without a word about it in any log.
"""
import io
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import audit, context_engine, dispatch, office  # noqa: E402

CFG = {"dispatch": {"gpu_primary": True, "cpu_small_concurrent": True, "cpu_threads": 12, "hot_ram_cache": False,
                    "local_model": "big:35b", "ollama_url": "http://127.0.0.1:9"}}
GB = 1024 ** 3


def _loaded(*rows):
    """Stands in for Ollama: /api/ps lists `rows` (name, context, GB, GB on the card); `chats` keeps what is asked."""
    chats = []

    def http(url, body=None, timeout=5, **kw):
        if url.endswith("/api/ps"):
            return {"models": [{"name": n, "context_length": c, "size": int(s * GB), "size_vram": int(v * GB)}
                               for n, c, s, v in rows]}
        if url.endswith("/api/tags"):
            return {"models": [{"name": "small:4b"}]}
        chats.append(body)
        return {"message": {"content": '{"say": "hello"}'}}

    return mock.patch.object(dispatch, "_http", http), chats


class OptionsForTheLoadedModel(unittest.TestCase):
    def opts(self, rows, model, **kw):
        patch, _ = _loaded(*rows)
        with patch:
            return dispatch._ollama_options_for(CFG, model, desired_ctx=4096, temperature=0.5, **kw)

    def test_the_loaded_model_is_asked_nothing_that_reloads_it(self):
        for compute in ("gpu", "cpu"):
            got = self.opts([("robot:latest", 8192, 6, 6)], "robot:latest", compute=compute)
            self.assertEqual(got, {"use_mmap": False, "num_ctx": 8192, "temperature": 0.5}, compute)

    def test_it_is_found_behind_another_loaded_model_and_by_its_short_name(self):
        rows = [("nomic-embed-text:latest", 512, 1, 0), ("other:9b", 4096, 6, 6), ("robot:latest", 8192, 6, 6)]
        for name in ("robot:latest", "robot"):
            got = self.opts(rows, name)
            self.assertNotIn("num_gpu", got, name)
            self.assertEqual(got["num_ctx"], 8192, name)

    def test_a_model_that_is_not_loaded_still_says_where_it_is_to_run(self):
        rows = [("robot:latest", 8192, 6, 6)]
        self.assertEqual(self.opts(rows, "other:9b")["num_gpu"], 999)
        cpu = self.opts(rows, "other:9b", compute="cpu")
        self.assertEqual((cpu["num_gpu"], cpu["num_thread"], cpu["num_ctx"]), (0, 12, 4096))

    def test_a_model_left_on_the_processor_is_moved_to_the_card_for_the_main_work(self):
        rows = [("other:9b", 4096, 6, 0)]
        self.assertEqual(self.opts(rows, "other:9b")["num_gpu"], 999)
        self.assertNotIn("num_gpu", self.opts(rows, "other:9b", compute="cpu"))


class TrainingInDowntime(unittest.TestCase):
    def trained_on(self, *rows):
        patch, chats = _loaded(*rows)
        with tempfile.TemporaryDirectory() as td:
            tasks = Path(td) / "dispatch" / "tasks"
            tasks.mkdir(parents=True)
            (tasks / "t1.json").write_text('{"text": "check the deck", "state": "done", "result": "ok"}', encoding="utf-8")
            with patch, mock.patch.object(context_engine.config, "DATA", Path(td)):
                context_engine.train_intent_from_downtime(CFG)
        self.assertEqual(len(chats), 1)
        return chats[0]

    def test_it_uses_the_loaded_model_and_does_not_throw_it_out(self):
        body = self.trained_on(("robot:latest", 8192, 6, 6))
        self.assertEqual(body["model"], "robot:latest")
        self.assertNotIn("num_gpu", body["options"])

    def test_with_nothing_loaded_it_picks_one_itself(self):
        self.assertEqual(self.trained_on()["model"], "small:4b")


class TroubleIsWrittenDown(unittest.TestCase):
    def setUp(self):
        self.log = []
        for p in (mock.patch.object(audit, "log", lambda type, **kw: self.log.append((type, kw))),
                  mock.patch.object(office, "_card_is_medias", lambda: False, create=True),
                  mock.patch.dict(office._model_trouble, {"what": "", "at": 0.0})):
            p.start()
            self.addCleanup(p.stop)

    def ask(self, answer):
        def http(url, body=None, timeout=5, **kw):
            if url.endswith("/api/ps"):
                return {"models": [{"name": "robot:latest", "context_length": 8192}]}
            if isinstance(answer, Exception):
                raise answer
            return answer
        with mock.patch.object(dispatch, "_http", http):
            return office._call_lounge_llm(CFG, "system", "prompt")

    def busy(self):
        return urllib.error.HTTPError("u", 503, "Service Unavailable", {}, io.BytesIO(b'{"error":"server busy"}'))

    def test_a_refusal_is_logged_once_with_its_reason_and_so_is_the_recovery(self):
        for _ in range(3):
            with self.assertRaises(urllib.error.HTTPError):
                self.ask(self.busy())
        self.assertEqual([t for t, _ in self.log], ["office.model_trouble"])
        self.assertIn("server busy", self.log[0][1]["error"])
        self.assertIn("503", self.log[0][1]["error"])
        good = {"message": {"content": '{"say": "hello"}'}}
        for _ in range(2):
            self.assertEqual(self.ask(good), {"say": "hello"})
        self.assertEqual([t for t, _ in self.log], ["office.model_trouble", "office.model_answers_again"])

    def test_a_timeout_is_logged_and_said_again_after_a_while(self):
        for _ in range(2):
            with self.assertRaises(TimeoutError):
                self.ask(TimeoutError("timed out"))
        self.assertEqual(len(self.log), 1)
        office._model_trouble["at"] -= office.MODEL_TROUBLE_EVERY_S + 1
        with self.assertRaises(TimeoutError):
            self.ask(TimeoutError("timed out"))
        self.assertEqual(len(self.log), 2)


if __name__ == "__main__":
    unittest.main()
