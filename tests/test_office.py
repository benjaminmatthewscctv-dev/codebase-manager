"""The Office: live 4-agent workspace snapshot (cbm/office.py)."""
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cbm import office  # noqa: E402


class _FakeDispatch:
    def __init__(self, tasks):
        self.lock = threading.Lock()
        self.tasks = {t["id"]: t for t in tasks}
        self.settings = {"level": 1}

    def _web(self):
        return True


class _App:
    cfg = {"port": 8765}


class OfficeSnapshot(unittest.TestCase):
    def test_caps_concurrent_office_desks_at_four_and_overflows_to_queue(self):
        now = time.time()
        tasks = [
            {"id": f"t-{i}", "text": f"Job {i}", "state": "running", "status": f"Working {i}",
             "started": now - i, "created": now - i, "plan": {"executor": "local", "model": "qwen3:14b"}}
            for i in range(1, 6)
        ]
        tasks.append({"id": "t-done", "text": "Finished chat", "state": "done", "say": "All set!",
                      "updated": now - 10, "created": now - 20, "plan": {"executor": "claude"}})
        fake = _FakeDispatch(tasks)
        with mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                mock.patch.object(office.assign, "live", lambda: []):
            snap = office.snapshot(_App, {"actor": "local"})
        self.assertEqual(snap["max_agents"], 4)
        self.assertEqual(len(snap["slots"]), 4)
        self.assertEqual((snap["summary"]["running"], snap["summary"]["idle"]), (4, 0))
        self.assertEqual(len(snap["queued"]), 1)
        self.assertTrue(any(c["task_id"] == "t-done" for c in snap["chats"]))

    def test_idle_desks_and_broadcast_note(self):
        fake = _FakeDispatch([])
        with mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                mock.patch.object(office.assign, "live", lambda: []):
            r = office.note(_App, {"text": "Standup in 5"}, {"actor": "local"})
            self.assertTrue(r["ok"])
            snap = office.snapshot(_App, {"actor": "local"})
        self.assertEqual((snap["summary"]["running"], snap["summary"]["idle"]), (0, 4))
        self.assertTrue(all(s["state"] == "idle" for s in snap["slots"]))
        self.assertTrue(any(m["text"] == "Standup in 5" for m in snap["comms"]))


if __name__ == "__main__":
    unittest.main()
