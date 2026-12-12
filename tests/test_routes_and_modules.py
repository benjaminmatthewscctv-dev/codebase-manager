"""The manager's modules as the server loads them: no two answer one address, the owner's personal context is
reachable at its own address and at the old one, and the page is told which modules have files to fetch.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import config, context_engine, server  # noqa: E402


def _app():
    """The server's app with its modules loaded and nothing started: no agents manager, no listeners."""
    app = server.App.__new__(server.App)
    app.cfg = config.load()
    app._load_extensions()
    return app


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def test_no_two_modules_answer_one_address(self):
        self.assertEqual(self.app.route_clashes, [])

    def test_personal_context_has_its_own_address_and_the_old_one_still_answers(self):
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(context_engine, "_base_dir", lambda: Path(td)):
            ctx = {"actor": "local", "remote": False}
            own = self.app.routes[("GET", "/api/context/profile")](self.app, {}, ctx)
            self.assertIn("active_user", own)
            self.assertIn("users", own)
            # the phone app up to 4.0 and older pages ask the search module's address with no query
            old = self.app.routes[("GET", "/api/context")](self.app, {}, ctx)
            self.assertEqual(old["active_user"], own["active_user"])
            self.assertIn("users", old)

    def test_context_for_a_query_is_still_the_search_modules(self):
        out = self.app.routes[("GET", "/api/context")](self.app, {"q": "pairing link"}, {"actor": "local"})
        self.assertNotIn("active_user", out if isinstance(out, dict) else {})


class ModuleFiles(unittest.TestCase):
    def test_only_modules_with_page_files_are_listed(self):
        files = _app().module_files()
        self.assertEqual(files["office"], ["js", "css"])
        for name, kinds in files.items():
            for kind in kinds:
                self.assertTrue((config.WEB_DIR / f"{name}.{kind}").is_file(), f"{name}.{kind}")
        # server-side only: asking for their files was a wasted round trip for every page load
        for name in ("ram_cache", "context_engine", "world_hub", "supervisor"):
            self.assertNotIn(name, files)

    def test_the_page_skips_files_a_module_does_not_have(self):
        src = (config.WEB_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn("module_files", src)
        self.assertIn("if (!has(n, 'js'))", src)


if __name__ == "__main__":
    unittest.main()
