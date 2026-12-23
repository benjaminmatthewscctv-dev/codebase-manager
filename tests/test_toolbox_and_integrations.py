"""Toolbox Agent, Permission Broker, Working Memory, and Integrations/MCP tests."""
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import config, dpapi, integrations, toolbox  # noqa: E402
from cbm.workroom import Refused  # noqa: E402

_real_data = config.DATA
_tmp = None
PC = {"actor": "local"}
WEB = {"actor": "phone", "remote": True, "route": "web"}


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-tb-"))
    config.DATA = _tmp / "data"


def tearDownModule():
    config.DATA = _real_data
    shutil.rmtree(_tmp, ignore_errors=True)


class ToolboxBrokerTests(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(config.DATA, ignore_errors=True)
        self.b = toolbox._Broker()
        self.b.llm_fn = None

    def test_deterministic_severity_floor_and_llm_can_only_raise(self):
        self.assertLessEqual(toolbox.deterministic_floor("list_installed_apps")[0], 24)
        self.assertGreaterEqual(toolbox.deterministic_floor("read_secret_file", "C:\\.env")[0], 75)
        self.assertGreaterEqual(toolbox.deterministic_floor("write_pc_file", r"C:\Windows\System32\x.dll")[0], 75)
        self.assertGreaterEqual(toolbox.deterministic_floor("run_pc_app", "powershell")[0], 75)

        # Low read auto-allows without pausing
        r = self.b.request({}, "t-1", "qwen3:14b", "list_installed_apps", why="", use_llm=False)
        self.assertTrue(r["allowed"])
        self.assertEqual(r["decision"], "allow")

    def test_medium_requires_why_and_pauses_until_owner_answers(self):
        bad = self.b.request({}, "t-1", "qwen3:14b", "http_request", "https://example.org/api",
                             {"method": "POST"}, why="", use_llm=False)
        self.assertFalse(bad["allowed"])
        self.assertIn("Explain why", bad["note"])

        out = {}

        def worker():
            out["r"] = self.b.request({}, "t-2", "qwen3:14b", "http_request", "https://example.org/api",
                                      {"method": "POST"}, why="Create a test issue", wait_s=5, use_llm=False)

        th = threading.Thread(target=worker)
        th.start()
        for _ in range(100):
            if self.b.pending:
                break
            time.sleep(0.01)
        req_id = next(iter(self.b.pending))
        with self.assertRaises(Refused):
            self.b.answer({"id": req_id, "decision": "allow_once"}, WEB)
        self.b.answer({"id": req_id, "decision": "always", "note": "Safe API host"}, PC)
        th.join(5)
        self.assertTrue(out["r"]["allowed"])
        # Working memory & standing rule now auto-allow subsequent calls to that host
        again = self.b.request({}, "t-3", "qwen3:14b", "http_request", "https://example.org/other",
                               {"method": "POST"}, why="Second call", use_llm=False)
        self.assertTrue(again["allowed"])
        self.assertIn("Safe API host", self.b.precedent_for("http_request:example.org")["summary"])

    def test_critical_cannot_be_set_to_always_allow(self):
        out = {}

        def worker():
            out["r"] = self.b.request({}, "t-c1", "qwen3:14b", "run_pc_app", "powershell",
                                      {"args": ["-c", "dir"]}, why="Inspect folder", wait_s=5, use_llm=False)

        th = threading.Thread(target=worker)
        th.start()
        for _ in range(100):
            if self.b.pending:
                break
            time.sleep(0.01)
        req_id = next(iter(self.b.pending))
        ans = self.b.answer({"id": req_id, "decision": "always"}, PC)
        th.join(5)
        self.assertEqual(ans["decision"], "allow_once")
        self.assertNotIn("run_pc_app:powershell", self.b.rules)


class IntegrationsHubTests(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(config.DATA, ignore_errors=True)
        self.h = integrations._Hub()
        integrations.hub = self.h

    def test_toggles_secrets_masking_and_ssrf_block(self):
        v = self.h.view(PC)
        self.assertFalse(v["features"]["internet_api"])
        self.h.toggle({"internet_api": True, "coding_platforms": True, "mcp_client": True}, PC)
        self.h.set_secret({"key": "github_token", "value": "ghp_supersecret123"}, PC)
        v2 = self.h.view(PC)
        self.assertTrue(v2["github_token_set"])
        self.assertNotIn("ghp_supersecret123", str(v2))
        # SSRF to localhost is blocked even with internet_api ON
        msg, refused = self.h.http_request({}, "t-1", "local", "GET", "http://127.0.0.1:8765/api/state", why="probe")
        self.assertTrue(refused)
        self.assertIn("SSRF", msg)

    def _file(self):
        return config.DATA / "integrations" / "secrets.json"

    @unittest.skipUnless(dpapi.available(), "Windows' data protection is not here")
    def test_a_saved_key_is_encrypted_in_its_file_and_read_back_after_a_restart(self):
        self.h.set_secret({"key": "github_token", "value": "ghp_supersecret123"}, PC)
        text = self._file().read_text(encoding="utf-8")
        self.assertNotIn("ghp_supersecret123", text)
        self.assertNotIn("github_token", text)
        again = integrations._Hub()
        self.assertTrue(again.view(PC)["github_token_set"])
        self.assertEqual(again.secrets["github_token"], "ghp_supersecret123")

    @unittest.skipUnless(dpapi.available(), "Windows' data protection is not here")
    def test_a_file_from_before_is_encrypted_when_it_is_read(self):
        self._file().parent.mkdir(parents=True, exist_ok=True)
        self._file().write_text('{"github_token": "ghp_supersecret123"}', encoding="utf-8")
        self.assertTrue(self.h.view(PC)["github_token_set"])
        self.assertNotIn("ghp_supersecret123", self._file().read_text(encoding="utf-8"))
        self.assertTrue(integrations._Hub().view(PC)["github_token_set"])

    def test_a_file_that_cannot_be_opened_is_no_key_and_no_crash(self):
        self._file().parent.mkdir(parents=True, exist_ok=True)
        for sealed in ("bm90IHNlYWxlZA==", "%%%", None):
            self._file().write_text(json.dumps({"v": 1, "sealed": sealed}), encoding="utf-8")
            self.assertFalse(integrations._Hub().view(PC)["github_token_set"])

    def test_without_windows_a_key_is_never_written_down(self):
        with mock.patch.object(dpapi, "available", return_value=False):
            self.h.set_secret({"key": "github_token", "value": "ghp_supersecret123"}, PC)
            self.assertTrue(self.h.view(PC)["github_token_set"])
            self.assertFalse(self._file().exists())

    def test_mcp_stdio_discovery_against_own_codemap_server(self):
        self.h.toggle({"mcp_client": True}, PC)
        self.h.save_mcp({"name": "codemap", "transport": "stdio", "command": sys.executable,
                         "args": [str(config.TOOL_DIR / "cbm.py"), "mcp"]}, PC)
        res = self.h.discover_mcp("codemap", PC)
        self.assertTrue(res["ok"])
        names = [t["name"] for t in res["tools"]]
        self.assertIn("list_projects", names)
        self.assertIn("search_code", names)


class GpuPrimaryCpuConcurrentTests(unittest.TestCase):
    def test_gpu_primary_and_cpu_small_task_options(self):
        from cbm import dispatch
        cfg = {"dispatch": {"gpu_primary": True, "cpu_small_concurrent": True, "cpu_threads": 12}}
        asked = mock.patch.object(dispatch, "_ollama_resident_info", lambda cfg, model=None: None)   # nothing loaded
        asked.start()
        self.addCleanup(asked.stop)
        gpu_opts = dispatch._ollama_options_for(cfg, "qwen3:14b", desired_ctx=8192, compute="gpu")
        self.assertEqual(gpu_opts["num_gpu"], 999)
        cpu_opts = dispatch._ollama_options_for(cfg, "qwen3:14b", desired_ctx=8192, compute="cpu")
        self.assertEqual(cpu_opts["num_gpu"], 0)
        self.assertEqual(cpu_opts["num_thread"], 12)
        self.assertLessEqual(cpu_opts["num_ctx"], 4096)

        self.assertTrue(dispatch.Dispatcher._is_small_task({"plan": {"kind": "quick"}}, "what port?", "read"))
        self.assertFalse(dispatch.Dispatcher._is_small_task({"plan": {"kind": "code"}}, "edit file", "workroom"))
        self.assertFalse(dispatch.Dispatcher._is_small_task({"plan": {"kind": "vision"}}, "check pic", "read"))

    def test_new_session_resets_conversation_context_and_delete_removes_chat(self):
        from cbm import dispatch
        d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": []})
        now = time.time()
        old = {"id": "t-old111", "text": "Work on Project A", "state": "done", "result": "Done A",
               "created": now - 30, "updated": now - 25}
        cur = {"id": "t-cur222", "text": "Work on Project B", "state": "planning", "status": "Planning",
               "created": now, "updated": now}
        d.tasks["t-old111"] = old
        d.tasks["t-cur222"] = cur
        d.order = ["t-old111", "t-cur222"]
        said_before, _ = d._conversation(cur)
        self.assertEqual(len(said_before), 1)
        # Starting a new session resets conversation context so Project A never leaks into Project B
        d.new_session(PC)
        said_after, _ = d._conversation(cur)
        self.assertEqual(said_after, [])
        # Deleting a finished chat removes it; deleting a live chat is refused
        self.assertTrue(d.delete("t-old111", PC)["ok"])
        self.assertNotIn("t-old111", d.tasks)
        with self.assertRaises(Refused):
            d.delete("t-cur222", PC)

    def test_ollama_stream_recovers_from_http_402_by_switching_local_model(self):
        import io
        import json
        import urllib.error
        from unittest import mock
        from cbm import dispatch

        d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": []})
        task = {"id": "t-402", "state": "running", "status": "Running", "events": [], "updated": time.time()}
        seen_models = []

        class _FakeResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_open(req, timeout=60):
            body = json.loads(req.data.decode("utf-8"))
            seen_models.append(body["model"])
            if len(seen_models) == 1:
                raise urllib.error.HTTPError(req.full_url, 402, "Payment Required", {}, io.BytesIO(b"cloud quota"))
            line = json.dumps({"message": {"content": "Recovered on local fallback!"}, "done": True}).encode("utf-8") + b"\n"
            return _FakeResp(line)

        with mock.patch.object(dispatch._OPENER, "open", side_effect=fake_open), \
                mock.patch.object(dispatch, "_ollama_models", lambda cfg: ["bad:cloud", "gemma4:12b"]):
            text, calls = d._ollama_stream(
                task,
                {"model": "bad:cloud", "messages": [{"role": "user", "content": "hi"}], "stream": True, "options": {}},
                time.time() + 60, io.StringIO(), {}, lambda n: None,
            )
        self.assertEqual(seen_models, ["bad:cloud", "gemma4:12b"])
        self.assertEqual(text, "Recovered on local fallback!")
        self.assertEqual(calls, [])

    def test_claude_code_tool_parity_and_aliases(self):
        from cbm import localagent, workroom
        room = _tmp / "cc-room"
        room.mkdir(exist_ok=True)
        g = {"secret": workroom.SECRET_NAMES, "work": str(room), "room": str(room), "timeout_s": 30}
        box = localagent.Toolbox("workroom", room, g, time.time() + 60, can_run=True)
        for tool in ("read_file", "write_file", "replace_in_file", "multi_edit", "delete_file", "move_file",
                     "glob_files", "search_text", "run_command"):
            self.assertIn(tool, box.names)
        # Test Claude Code aliases (Write with file_path, MultiEdit, Glob, move_file, delete_file)
        msg, denied = box.call("Write", {"file_path": "demo.py", "content": "a = 1\nb = 2\n"})
        self.assertFalse(denied, msg)
        msg, denied = box.call("MultiEdit", {"file_path": "demo.py", "edits": [
            {"old_string": "a = 1", "new_string": "a = 10"},
            {"old_string": "b = 2", "new_string": "b = 20"},
        ]})
        self.assertFalse(denied, msg)
        self.assertEqual((room / "demo.py").read_text("utf-8"), "a = 10\nb = 20\n")
        msg, denied = box.call("Glob", {"pattern": "*.py"})
        self.assertFalse(denied)
        self.assertIn("demo.py", msg)
        msg, denied = box.call("move_file", {"path": "demo.py", "destination": "renamed.py"})
        self.assertFalse(denied)
        self.assertTrue((room / "renamed.py").exists())
        msg, denied = box.call("delete_file", {"path": "renamed.py"})
        self.assertFalse(denied)
        self.assertFalse((room / "renamed.py").exists())


if __name__ == "__main__":
    unittest.main()
