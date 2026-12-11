"""A local model that sends nothing for ten minutes is reported as a slow model, not as Ollama being down.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import config, dispatch  # noqa: E402

_real = (config.DATA, dispatch.elevate.get, dispatch._http, dispatch._OPENER)
_tmp = None


class _Elevation:
    listeners = []

    def ready(self):
        return False, "not in this test"


class _Opener:
    def __init__(self, error):
        self.error, self.calls = error, 0

    def open(self, req, timeout=None):
        self.calls += 1
        raise self.error


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    dispatch.elevate.get = lambda cfg: _Elevation()
    dispatch._http = lambda url, *a, **k: {"models": [{"name": "big:27b", "size": 16_500_000_000},
                                                      {"name": "small:9b", "size": 6_100_000_000}]}


def tearDownModule():
    config.DATA, dispatch.elevate.get, dispatch._http, dispatch._OPENER = _real
    shutil.rmtree(_tmp, ignore_errors=True)


class SlowModel(unittest.TestCase):
    def setUp(self):
        self.d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": []})
        self.task = {"id": "t-slow01", "state": "running", "events": [], "status": "", "updated": 0}

    def stream(self, error):
        dispatch._OPENER = _Opener(error)
        with self.assertRaises(dispatch._Stop) as e:
            self.d._ollama_stream(self.task, {"model": "big:27b", "messages": []}, None, None, {}, lambda n: None)
        return str(e.exception)

    def test_silence_for_ten_minutes_is_called_a_slow_model(self):
        said = self.stream(TimeoutError("timed out"))
        self.assertIn("big:27b sent nothing for 10 minutes", said)
        self.assertIn("Ollama itself is running", said)
        self.assertIn("16 GB model", said)
        self.assertIn("smaller model", said)
        self.assertNotIn("is not answering", said)
        self.assertEqual(dispatch._OPENER.calls, 1)         # ten minutes were already spent: it is not asked again
        self.assertLessEqual(len(said), 600)                # kept whole in the task's error

    def test_a_timeout_wrapped_by_the_http_library_reads_the_same(self):
        import urllib.error
        self.assertIn("sent nothing for 10 minutes", self.stream(urllib.error.URLError("timed out")))

    def test_the_message_still_reads_when_the_size_is_not_known(self):
        said = dispatch._too_slow(self.d.cfg, "unknown:1b")
        self.assertIn("unknown:1b sent nothing", said)
        self.assertIn("A model too big", said)


if __name__ == "__main__":
    unittest.main()
