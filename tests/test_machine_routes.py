"""A job that acts on the real PC is taken only at the PC or over Tailscale, and the route of a request is told
from the port its connection came in on, never from anything the caller sends.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
Everything is written to a temporary folder; the manager's own data is not touched.
"""
import http.client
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
from cbm import config, dispatch, remote, server  # noqa: E402

_real_data, _real_elevation, _tmp = config.DATA, dispatch.elevate.get, None


class _Elevation:
    """Stands in for the elevation helper's client, so no test talks to the real helper."""
    listeners = []

    def ready(self):
        return False, "not in this test"


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    dispatch.elevate.get = lambda cfg: _Elevation()


def tearDownModule():
    config.DATA = _real_data
    dispatch.elevate.get = _real_elevation
    shutil.rmtree(_tmp, ignore_errors=True)


class PortRoutes(unittest.TestCase):
    def test_each_listener_has_its_route(self):
        cfg = {"port": 8765, "remote": {"enabled": True, "lan": True, "web": True}}
        self.assertEqual(remote.port_routes(cfg), {8765: "local", 8766: "tailscale", 8768: "lan", 8769: "web"})

    def test_listeners_that_are_off_have_no_port(self):
        self.assertEqual(remote.port_routes({"port": 8765, "remote": {"enabled": True}}),
                         {8765: "local", 8766: "tailscale"})
        self.assertEqual(remote.port_routes({"port": 8765}), {8765: "local"})

    def test_a_shared_port_goes_to_the_less_trusted_route(self):
        cfg = {"port": 9000, "remote": {"enabled": True, "port": 9000, "web": True, "web_port": 9000}}
        self.assertEqual(remote.port_routes(cfg), {9000: "web"})


class _App:
    """Just enough of the manager for the request handler: one page that says which route it was asked over."""
    prefixes = []
    routes = {("GET", "/api/which"): lambda app, q, ctx: {"route": ctx["route"]}}


class RouteFromThePort(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.handler = type("TestHandler", (server.Handler,), {"app": _App(), "ports": {}})
        cls.servers = [ThreadingHTTPServer(("127.0.0.1", 0), cls.handler) for _ in range(3)]
        for s in cls.servers:
            s.daemon_threads = True
            threading.Thread(target=s.serve_forever, daemon=True).start()
        cls.tail, cls.web, cls.unknown = (s.server_address[1] for s in cls.servers)
        cls.handler.ports = {cls.tail: "tailscale", cls.web: "web"}

    @classmethod
    def tearDownClass(cls):
        for s in cls.servers:
            s.shutdown()
            s.server_close()

    def ask(self, port, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            c.request("GET", "/api/which", headers=headers or {})
            r = c.getresponse()
            return r.status, json.loads(r.read())
        finally:
            c.close()

    def test_the_port_decides(self):
        self.assertEqual(self.ask(self.tail), (200, {"route": "tailscale"}))
        self.assertEqual(self.ask(self.web), (200, {"route": "web"}))

    def test_a_port_nobody_set_up_is_the_website(self):
        self.assertEqual(self.ask(self.unknown), (200, {"route": "web"}))

    def test_nothing_the_caller_sends_changes_it(self):
        forged = {"Host": f"127.0.0.1:{self.tail}", "X-Forwarded-For": "100.101.188.108",
                  "X-Forwarded-Port": str(self.tail), "X-Forwarded-Host": f"127.0.0.1:{self.tail}",
                  "Forwarded": f"for=100.101.188.108;host=127.0.0.1:{self.tail}", "X-Route": "tailscale",
                  "X-Real-IP": "100.101.188.108", "Route": "local", "Via": "tailscale"}
        self.assertEqual(self.ask(self.web, forged), (200, {"route": "web"}))


class MachineJobs(unittest.TestCase):
    def setUp(self):
        self.d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": []})
        self.d.settings.update(pc_control="ask", level=1, remote_max_scope="machine", executor="auto")
        self.d.availability = lambda: {"claude": {"available": True, "why": ""},
                                       "gemini": {"available": False, "why": "not in this test"},
                                       "local": {"available": False, "why": "not in this test", "tools": []}}
        self.d.projects = lambda: {}
        self.queued = []
        self.d._enqueue = self.queued.append

    def task(self, route, actor="device:phone", **extra):
        t = {"id": "t-" + route[:3] + str(len(self.d.tasks)), "text": "restart the print spooler", "source": "text",
             "actor": actor, "created": 1.0, "updated": 1.0, "state": "needs_approval", "status": "", "events": [],
             "plan": {"scope": "machine", "target": "this PC", "executor": "claude", "model": "sonnet"},
             "grant": None, "_req": {"executor": None, "model": None, "project": None, "scope": None, "room": None},
             "_grant_used": False}
        if route != "none":
            t["route"] = route
        t.update(extra)
        self.d.tasks[t["id"]] = t
        return t

    def ctx(self, route):
        return {"actor": "local" if route == "local" else "device:phone", "remote": route != "local", "route": route}

    # ---- sending
    def test_planning_refuses_a_machine_job_sent_over_the_website_or_the_home_network(self):
        for route in ("web", "lan"):
            with self.assertRaises(RuntimeError) as e:
                self.d._finish_plan(self.task(route), {"scope": "machine"}, "test")
            self.assertIn("at the PC or over Tailscale", str(e.exception))
            self.assertLessEqual(len(str(e.exception)), 160)        # shown whole in the task's status line

    def test_planning_takes_a_machine_job_sent_at_the_pc_or_over_tailscale(self):
        for route, actor in (("tailscale", "device:phone"), ("local", "local")):
            plan = self.d._finish_plan(self.task(route, actor), {"scope": "machine"}, "test")
            self.assertEqual((plan["scope"], plan["target"]), ("machine", "this PC"))

    def test_asking_for_machine_scope_outright_is_refused_too(self):
        t = self.task("web")
        t["_req"]["scope"] = "machine"
        with self.assertRaises(RuntimeError):
            self.d._finish_plan(t, {"scope": "read"}, "test")

    def test_other_scopes_are_planned_as_before_over_the_website(self):
        plan = self.d._finish_plan(self.task("web"), {"scope": "workroom"}, "test")
        self.assertEqual(plan["scope"], "workroom")

    def test_a_task_saved_without_a_route_counts_as_the_website_unless_the_pc_sent_it(self):
        self.assertEqual(self.d._origin(self.task("none")), "web")
        self.assertEqual(self.d._origin(self.task("none", actor="local")), "local")
        self.assertEqual(self.d._origin(self.task("made-up", actor="local")), "local")
        self.assertEqual(self.d._origin(self.task("made-up")), "web")

    def test_submit_writes_the_route_down_and_takes_an_unknown_one_as_the_website(self):
        self.d._plan = lambda task: None
        self.assertEqual(self.d.submit("hello", actor="device:phone", route="tailscale")["route"], "tailscale")
        self.assertEqual(self.d.submit("hello", actor="device:phone", route="internal")["route"], "web")
        self.assertEqual(self.d.submit("hello")["route"], "local")

    # ---- approving
    def test_approval_over_the_website_or_the_home_network_is_refused(self):
        for via in ("web", "lan"):
            t = self.task("tailscale")
            with self.assertRaises(dispatch.Refused) as e:
                self.d.approve(t["id"], "machine", None, self.ctx(via))
            self.assertEqual(e.exception.status, 403)
            self.assertEqual(t["state"], "needs_approval")
            self.assertIsNone(t["grant"])
        self.assertEqual(self.queued, [])

    def test_approval_at_the_pc_or_over_tailscale_goes_through(self):
        for via in ("tailscale", "local"):
            t = self.task("tailscale")
            self.d.approve(t["id"], "machine", None, self.ctx(via))
            self.assertEqual((t["grant"]["scope"], t["grant"]["route"]), ("machine", via))
        self.assertEqual(len(self.queued), 2)

    def test_a_job_sent_over_the_website_cannot_be_approved_anywhere(self):
        for via in ("local", "tailscale"):
            t = self.task("web")
            with self.assertRaises(dispatch.Refused):
                self.d.approve(t["id"], "machine", None, self.ctx(via))
            self.assertIsNone(t["grant"])

    def test_a_request_with_no_route_on_it_counts_as_the_website(self):
        t = self.task("tailscale")
        with self.assertRaises(dispatch.Refused):
            self.d.approve(t["id"], "machine", None, {"actor": "device:phone", "remote": True})
        with self.assertRaises(dispatch.Refused):
            self.d.approve(t["id"], "machine", None, {"actor": "device:phone", "remote": True, "route": "Tailscale"})

    def test_narrowing_a_machine_job_to_the_workroom_is_still_allowed_over_the_website(self):
        t = self.task("web")
        self.d.approve(t["id"], "workroom", None, self.ctx("web"))
        self.assertEqual(t["grant"]["scope"], "workroom")

    # ---- starting
    def test_the_check_where_a_job_starts(self):
        refusal = self.d._machine_refusal
        self.assertIsNone(refusal(self.task("tailscale"), "tailscale"))
        self.assertIsNone(refusal(self.task("local", "local"), None))          # approved by the control level
        self.assertIsNotNone(refusal(self.task("tailscale"), "web"))           # a grant that came over the website
        self.assertIsNotNone(refusal(self.task("lan"), "local"))

    def test_run_refuses_a_machine_grant_that_did_not_come_from_the_tailnet_or_the_pc(self):
        t = self.task("web", state="queued", grant={"scope": "machine", "target": "this PC", "by": "x", "at": 1.0,
                                                    "route": "local"})
        t["plan"]["cwd"] = str(_tmp)
        self.d._run(t)
        self.assertEqual(t["state"], "failed")
        self.assertIn("at the PC or over Tailscale", t["error"])


if __name__ == "__main__":
    unittest.main()
