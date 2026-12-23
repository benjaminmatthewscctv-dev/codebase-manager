"""What the dispatcher does for the proxy in front of it: a health check that only this PC can ask for, errors that
say nothing about the inside, a Server header that names no software, and the proxy's request ID kept.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
Everything is written to a temporary folder; the manager's own data is not touched.
"""
import contextlib
import http.client
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import config, remote, server  # noqa: E402

_real_data, _real_check, _tmp = config.DATA, remote.check, None
TOKEN = "a-token-that-exists-only-in-this-test"


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    remote.check = lambda token: {"id": "test0001", "name": "test phone"} if token == TOKEN else None


def tearDownModule():
    config.DATA = _real_data
    remote.check = _real_check
    shutil.rmtree(_tmp, ignore_errors=True)


def _boom(app, q, ctx):
    raise RuntimeError("could not open D:\\private\\place.db for user pcowner")


class _App:
    prefixes = []
    routes = {("GET", "/api/boom"): _boom,
              ("GET", "/api/id"): lambda app, q, ctx: {"ok": True}}


class Listeners(unittest.TestCase):
    """Three listeners as the manager starts them: the website route, the tailnet route and the PC's own."""

    @classmethod
    def setUpClass(cls):
        app, cls.servers, ports = _App(), {}, {}
        for route, attrs in (("web", {"remote": True, "forwarded": True}), ("tailscale", {"remote": True}),
                             ("local", {})):
            handler = type(route.title() + "Handler", (server.Handler,), {"app": app, "ports": ports, **attrs})
            s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            s.daemon_threads = True
            threading.Thread(target=s.serve_forever, daemon=True).start()
            cls.servers[route] = s
            ports[s.server_address[1]] = route

    @classmethod
    def tearDownClass(cls):
        for s in cls.servers.values():
            s.shutdown()
            s.server_close()

    def ask(self, route, path, headers=None, token=False):
        h = dict(headers or {})
        if token:
            h["Authorization"] = "Bearer " + TOKEN
        c = http.client.HTTPConnection("127.0.0.1", self.servers[route].server_address[1], timeout=10)
        try:
            c.request("GET", path, headers=h)
            r = c.getresponse()
            return r.status, r.read().decode(), dict(r.getheaders())
        finally:
            c.close()

    def refusals(self):
        try:
            return (config.DATA / "security" / "attacks.jsonl").read_text(encoding="ascii").count("\n")
        except OSError:
            return 0

    # ---- the health check
    def test_this_pc_gets_ok_without_a_token_and_without_a_log_line(self):
        before = self.refusals()
        for route in ("web", "local"):
            status, body, _ = self.ask(route, "/healthz")
            self.assertEqual((status, body), (200, "ok"))
        self.assertEqual(self.refusals(), before)

    def test_a_request_passed_on_for_someone_else_is_not_answered(self):
        status, body, _ = self.ask("web", "/healthz", {"X-Forwarded-For": "203.0.113.20"})
        self.assertEqual(status, 401)
        self.assertNotEqual(body, "ok")

    def test_the_tailnet_listener_has_no_health_check(self):
        self.assertEqual(self.ask("tailscale", "/healthz")[0], 401)

    def test_only_that_exact_address_is_the_health_check(self):
        for path in ("/healthz/", "/healthz/x", "/Healthz", "/api/healthz"):
            self.assertEqual(self.ask("web", path)[0], 401, path)

    # ---- errors
    def test_a_phone_listener_says_only_that_something_went_wrong(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status, body, _ = self.ask("web", "/api/boom", {"X-Request-Id": "abc12345-proxy-id"}, token=True)
        self.assertEqual(status, 500)
        self.assertEqual(json.loads(body), {"error": "something went wrong on the PC", "request": "abc12345-proxy-id"})
        for word in ("RuntimeError", "private", "pcowner", "place.db"):
            self.assertNotIn(word, body)
        self.assertIn("abc12345-proxy-id", out.getvalue())     # the detail is in the manager's log, under the ID
        self.assertIn("place.db", out.getvalue())

    def test_the_pcs_own_page_is_still_told_what_broke(self):
        status, body, _ = self.ask("local", "/api/boom")
        self.assertEqual(status, 500)
        self.assertIn("RuntimeError", body)

    # ---- request IDs
    def test_an_id_from_the_proxy_is_kept_only_on_the_website_route_and_only_when_it_is_one(self):
        def rid(route, sent):
            with contextlib.redirect_stdout(io.StringIO()):
                headers = {"X-Request-Id": sent} if sent is not None else {}
                return json.loads(self.ask(route, "/api/boom", headers, token=True)[1])["request"]
        self.assertEqual(rid("web", "0f8b2c1e-aaaa-bbbb-cccc-1234567890ab"), "0f8b2c1e-aaaa-bbbb-cccc-1234567890ab")
        for bad in ("short", "has spaces in it", "x" * 80, "<script>alert(1)</script>", None):
            made = rid("web", bad)
            self.assertNotEqual(made, bad)
            self.assertRegex(made, r"^[0-9a-f]{32}$")
        self.assertRegex(rid("tailscale", "0f8b2c1e-aaaa-bbbb-cccc-1234567890ab"), r"^[0-9a-f]{32}$")

    # ---- what the answer gives away
    def test_the_server_header_names_no_software(self):
        for route in ("web", "tailscale", "local"):
            head = self.ask(route, "/api/id", token=True)[2].get("Server", "")
            self.assertNotIn("Python", head)
            self.assertNotIn("BaseHTTP", head)
            self.assertNotRegex(head, r"\d")


class PublicAddress(unittest.TestCase):
    """The app is told the internet route only when the manager can see Funnel publishing it. With the proxy in
    front, Funnel points at the proxy's port, not the listener's: that must still count."""
    NAME = "pc.example.ts.net:10000"

    def funnel(self, target):
        status = {"Web": {self.NAME: {"Handlers": {"/": {"Proxy": target}}}}, "AllowFunnel": {self.NAME: True}}
        return lambda *a, **k: json.dumps(status)

    def setUp(self):
        self.real = remote._tailscale
        remote._funnel.clear()
        remote._web_state.update(listening=True, error=None)
        self.addCleanup(lambda: (setattr(remote, "_tailscale", self.real), remote._funnel.clear(),
                                 remote._web_state.update(listening=False, error=None)))

    def kinds(self, cfg):
        real_ip, real_cert = remote.tailscale_ip, remote.lan_cert
        remote.tailscale_ip = lambda: "100.64.0.1"
        try:
            return {r["kind"]: r["urls"] for r in remote.routes(cfg)["routes"]}
        finally:
            remote.tailscale_ip, remote.lan_cert = real_ip, real_cert

    def test_funnel_straight_to_the_listener(self):
        remote._tailscale = self.funnel("http://127.0.0.1:8769")
        cfg = {"remote": {"enabled": True, "web": True}}
        self.assertEqual(remote.web_url(cfg, fresh=True), "https://pc.example.ts.net:10000")
        self.assertEqual(self.kinds(cfg)["web"], ["https://pc.example.ts.net:10000"])

    def test_funnel_to_the_proxy_in_front_still_counts(self):
        remote._tailscale = self.funnel("http://127.0.0.1:8770")
        cfg = {"remote": {"enabled": True, "web": True, "web_front_port": 8770}}
        self.assertEqual(remote.web_url(cfg, fresh=True), "https://pc.example.ts.net:10000")
        self.assertEqual(self.kinds(cfg)["web"], ["https://pc.example.ts.net:10000"])

    def test_without_the_setting_a_funnel_to_another_port_does_not_count(self):
        remote._tailscale = self.funnel("http://127.0.0.1:8770")
        cfg = {"remote": {"enabled": True, "web": True}}
        self.assertIsNone(remote.web_url(cfg, fresh=True))
        self.assertNotIn("web", self.kinds(cfg))

    def test_funnel_off_means_no_internet_route(self):
        remote._tailscale = lambda *a, **k: json.dumps({"Web": {}, "AllowFunnel": {}})
        cfg = {"remote": {"enabled": True, "web": True, "web_front_port": 8770}}
        self.assertIsNone(remote.web_url(cfg, fresh=True))
        self.assertNotIn("web", self.kinds(cfg))

    def test_the_two_ports_do_not_share_one_remembered_answer(self):
        remote._tailscale = self.funnel("http://127.0.0.1:8770")
        self.assertIsNone(remote.funnel_url(8769, fresh=True))
        self.assertEqual(remote.funnel_url(8770), "https://pc.example.ts.net:10000")


class HomeNetworkAddress(unittest.TestCase):
    def test_the_listener_binds_to_the_first_home_address_only(self):
        real = remote.lan_addresses
        try:
            remote.lan_addresses = lambda: ["192.168.1.30", "10.66.66.1", "172.26.208.1"]
            self.assertEqual(remote.lan_bind(), "192.168.1.30")
            remote.lan_addresses = lambda: []
            self.assertIsNone(remote.lan_bind())
        finally:
            remote.lan_addresses = real

    def test_the_listener_stops_when_its_address_is_gone(self):
        real = remote.lan_bind
        stopped = threading.Event()

        class _Server:
            def shutdown(self):
                stopped.set()
        try:
            remote.lan_bind = lambda: "192.168.1.77"
            threading.Thread(target=server._stop_when_moved, args=(_Server(), "192.168.1.30", 0.01),
                             daemon=True).start()
            self.assertTrue(stopped.wait(5))
        finally:
            remote.lan_bind = real


if __name__ == "__main__":
    unittest.main()
