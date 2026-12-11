"""Updates for the Dispatch app: reading an APK's own version, publishing a build, and what phones are told and sent.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
Everything is written to a temporary folder; the manager's own data is not touched. The APKs read are the builds
kept in android/ (a test is skipped when one is not there).
"""
import hashlib
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import appupdate, config  # noqa: E402
from cbm.server import Stream  # noqa: E402

OLD, NEW = ROOT / "android" / "Dispatch-1.7.apk", ROOT / "android" / "Dispatch-1.8.apk"
_real_data, _tmp = config.DATA, None


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp


def tearDownModule():
    config.DATA = _real_data
    shutil.rmtree(_tmp, ignore_errors=True)


def call(path, query=None):
    out = appupdate.routes(None)[("GET", path)](None, query or {}, {"actor": "device:phone", "remote": True,
                                                                    "route": "web"})
    return out if isinstance(out, (tuple, Stream)) else (200, out)


@unittest.skipUnless(OLD.exists() and NEW.exists(), "the 1.7 and 1.8 builds are not in android/")
class Publishing(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(appupdate.folder(), ignore_errors=True)

    def test_an_apk_says_what_it_is(self):
        self.assertEqual(appupdate.manifest_facts(OLD), {"package": "com.cyberdeck.dispatch", "code": 8, "name": "1.7"})
        self.assertEqual(appupdate.manifest_facts(NEW)["code"], 9)

    def test_what_is_not_an_apk_is_refused(self):
        junk = _tmp / "junk.apk"
        junk.write_bytes(b"PK\x03\x04 not really")
        for path in (junk, ROOT / "README.md", _tmp / "missing.apk"):
            with self.assertRaises(ValueError):
                appupdate.publish(path)
        self.assertIsNone(appupdate.current())

    def test_publish_then_phones_are_told_and_sent_that_file(self):
        self.assertEqual(appupdate.state(None), {"code": 0, "name": ""})
        self.assertEqual(call("/api/app/latest"), (200, {"code": 0}))
        self.assertEqual(call("/api/app/apk")[0], 404)

        rec = appupdate.publish(NEW, notes="  Updates itself\n from the PC  ")
        want = hashlib.sha256(NEW.read_bytes()).hexdigest()
        self.assertEqual((rec["code"], rec["name"], rec["size"], rec["sha256"]), (9, "1.8", NEW.stat().st_size, want))
        self.assertEqual(rec["notes"], "Updates itself from the PC")
        self.assertEqual(appupdate.state(None), {"code": 9, "name": "1.8"})

        code, latest = call("/api/app/latest")
        self.assertEqual(code, 200)
        self.assertEqual(set(latest), {"code", "name", "size", "sha256", "notes", "published"})    # no path on this PC
        self.assertEqual(latest["sha256"], want)

        out = call("/api/app/apk", {"code": "9"})
        self.assertIsInstance(out, Stream)
        try:
            body = b"".join(out.chunks)
        finally:
            out.close()
        self.assertEqual((out.status, out.length, hashlib.sha256(body).hexdigest()), (200, rec["size"], want))
        self.assertIn(("Content-Type", "application/vnd.android.package-archive"), out.headers)

    def test_a_phone_that_was_shown_another_build_is_not_sent_this_one(self):
        appupdate.publish(NEW)
        code, body = call("/api/app/apk", {"code": "8"})
        self.assertEqual((code, body["code"]), (409, 9))

    def test_an_older_build_is_not_published_over_a_newer_one(self):
        appupdate.publish(NEW)
        with self.assertRaises(ValueError) as e:
            appupdate.publish(OLD)
        self.assertIn("not newer", str(e.exception))
        with self.assertRaises(ValueError):
            appupdate.publish(NEW)                                  # the same one again
        self.assertEqual(appupdate.current()["code"], 9)
        self.assertEqual(appupdate.publish(OLD, force=True)["code"], 8)     # said in so many words
        self.assertEqual([p.name for p in appupdate.folder().glob("*.apk")], ["Dispatch-1.7-8.apk"])

    def test_a_record_whose_file_has_gone_or_changed_offers_nothing(self):
        rec = appupdate.publish(NEW)
        path = appupdate.folder() / rec["file"]
        with open(path, "ab") as f:
            f.write(b"x")
        self.assertIsNone(appupdate.current())
        self.assertEqual(appupdate.state(None)["code"], 0)
        path.unlink()
        self.assertEqual(call("/api/app/apk")[0], 404)

    def test_withdraw(self):
        appupdate.publish(NEW)
        self.assertTrue(appupdate.withdraw())
        self.assertEqual(call("/api/app/latest"), (200, {"code": 0}))
        self.assertFalse(appupdate.withdraw())


class NoRouteToPublish(unittest.TestCase):
    def test_the_routes_only_read(self):
        self.assertEqual(sorted(appupdate.routes(None)), [("GET", "/api/app/apk"), ("GET", "/api/app/latest")])


if __name__ == "__main__":
    unittest.main()
