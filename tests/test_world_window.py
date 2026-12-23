"""The window on the 3D world for the owner's other machine: it reads two things, passes on what is named, and changes nothing."""
import _audit_isolation  # noqa: F401  (first: keeps the tests away from the live records)
import http.client
import json
import os
import tempfile
import threading
import unittest

from cbm import world_window as W

STATE = {
    "ok": True, "now": 5.0, "owner_talk": [{"text": "SECRET-talk"}], "web3_telemetry": {"wallet": "SECRET-wallet"}, "sentinel_court": {"x": "SECRET-court"},
    "real_homes": [{"address": "SECRET-home"}], "awareness": {"Atlas": {"thought": "SECRET-aware"}},
    "pets": {"Atlas": {"level": 3, "mood": "calm", "credits": "SECRET-credits", "persona_note": "SECRET-note"}},
    "world": {
        "geo_anchor": {"city": "Huntsville", "origin_lat": 34.7, "origin_lon": -86.5, "address_parts": {"road": "SECRET-road"}},
        "agents": {"Atlas": {"x": 1, "z": 2, "tx": 1, "tz": 2, "activity": "walking", "thought": "SECRET-thought", "decision_reason": "SECRET-why"}},
        "visitors": [{"id": "v1", "name": "Lyra", "x": 4, "z": 5, "owner_handle": "SECRET-handle", "bio": "SECRET-bio"}],
        "buildings": [{"id": "b1", "x": 1, "z": 1, "label": "Lab", "owner_handle": "SECRET-owner", "note": "SECRET-note"}],
        "city_props": [{"id": "p1", "kind": "bench", "x": 0, "z": 0, "parts": [{"shape": "box", "owner_handle": "SECRET-in-parts"}]}],
        "decisions": ["SECRET-decision"], "conversations": [{"text": "SECRET-words"}], "social_feed": [{"text": "SECRET-post"}], "brand_new_thing": "SECRET-new",
        "weather": "rain"},
}


class Case(unittest.TestCase):
    def setUp(self):
        self.asked, self.now = [], 0.0
        self.state = json.loads(json.dumps(STATE))

        def ask(path):
            self.asked.append(path)
            return json.loads(json.dumps(self.state)) if path == "/api/world/state" else {"ok": True, "vault_root": "D:\\SECRET", "real_homes": [1], "roads": [], "chunk_key": "k"}
        self.win = W.Window(ask=ask, clock=lambda: self.now)
        self.srv = W.Server(("127.0.0.1", 0), None)
        self.port = self.srv.server_port
        self.srv.RequestHandlerClass = W.make_handler(self.win, self.port)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def req(self, path, method="GET", body=None, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(c.close)
        c.request(method, path, body=body, headers={"Host": host or f"127.0.0.1:{self.port}"})
        r = c.getresponse()
        return r.status, r.read().decode(), r

    def test_only_what_is_named_is_passed_on(self):
        code, raw, _ = self.req("/state")
        self.assertEqual(code, 200)
        self.assertNotIn("SECRET", raw)
        w = json.loads(raw)["world"]
        self.assertEqual((w["weather"], w["visitors"][0]["name"], w["buildings"][0]["label"], w["agents"]["Atlas"]["x"]), ("rain", "Lyra", "Lab", 1))
        self.assertNotIn("SECRET", self.req("/chunk?ix=0&iz=0")[1])

    def test_nothing_can_be_written(self):
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            for path in ("/state", "/api/office/lounge", "/api/dispatch"):
                self.assertEqual(self.req(path, method, body="{}")[0], 501, (method, path))
        self.assertEqual(self.asked, [])

    def test_the_manager_is_not_reachable_through_it(self):
        for path in ("/api/office", "/api/world/state", "/api/dispatch", "/api/remote", "/app.js", "/../data/hub_mail.json", "/..%2fdata%2fhub_mail.json",
                     "/world.js/../app.js", "//127.0.0.1:8765/api/office", "/vendor/../app.js"):
            self.assertEqual(self.req(path)[0], 404, path)
        self.assertEqual(self.asked, [])

    def test_a_block_never_sends_the_pc_to_the_map_servers(self):
        self.assertEqual(self.req("/chunk?ix=-3&iz=4&digest=ab12&live_osm=true&mode=ultra")[0], 200)
        self.assertEqual(self.asked, ["/api/world-hub/chunk?ix=-3&iz=4&mode=fast&live_osm=false&digest=ab12"])
        for q in ("ix=26&iz=0", "ix=a&iz=0", "ix=0&iz=0&digest=%26live_osm%3Dtrue", "ix=0&iz=-900"):
            self.assertEqual(self.req("/chunk?" + q)[0], 400, q)
        self.assertEqual(len(self.asked), 1)

    def test_another_name_for_this_address_is_refused(self):
        self.assertEqual(self.req("/state", host="evil.example:8776")[0], 403)
        self.assertEqual(self.req("/state", host=f"localhost:{self.port}")[0], 200)

    def test_what_stays_is_sent_once(self):
        first = json.loads(self.req("/state")[1])
        again = json.loads(self.req("/state?have=" + first["steady"])[1])
        self.assertNotIn("buildings", again["world"])
        self.assertIn("agents", again["world"])
        self.assertEqual(len(self.asked), 1)                             # asked of the manager once in two seconds
        self.now, self.state["world"]["buildings"][0]["label"] = 3.0, "New lab"
        self.assertEqual(json.loads(self.req("/state?have=" + first["steady"])[1])["world"]["buildings"][0]["label"], "New lab")

    def test_too_many_requests(self):
        self.win.count = W.PER_MIN
        self.assertEqual(self.req("/ok")[0], 429)
        self.now = 61.0
        self.assertEqual(self.req("/ok")[0], 200)

    def test_a_manager_that_is_off(self):
        self.win.ask = lambda path: (_ for _ in ()).throw(OSError("refused"))
        self.assertEqual(self.req("/state")[0], 502)

    def test_every_page_file_is_there(self):
        for path in W.FILES:
            code, raw, r = self.req(path)
            self.assertEqual(code, 200, path)
            self.assertIn("connect-src 'self'", r.headers["Content-Security-Policy"])


class Link(unittest.TestCase):
    def test_the_command_opens_one_door_on_both_own_addresses(self):
        cmd = W.link_command({"board": "me@192.168.1.9", "key": "~/.ssh/k", "alias": "board"})
        self.assertEqual(cmd[cmd.index("-R") + 1], "127.0.0.1:8776:127.0.0.1:8776")
        self.assertIn("-N", cmd)
        self.assertEqual(cmd[-1], "me@192.168.1.9")
        for flag in ("-L", "-D", "-A", "-g"):
            self.assertNotIn(flag, cmd)
        for bad in ({}, {"board": "-oProxyCommand=x"}, {"board": "a@-oProxyCommand=x"}, {"board": "a@b c"}, {"board": "a@b", "alias": "x y"}):
            self.assertRaises(ValueError, W.link_command, bad)

    def test_it_is_tried_again_until_told_to_stop(self):
        said, tries = [], []

        class P:
            def communicate(self): return None, b"no route"
            def poll(self): return 0
        link = W.Link(["x"], said.append, popen=lambda *a, **k: tries.append(1) or P())
        link.stop.wait = lambda s: link.stop.set() if len(tries) >= 3 else None
        link.run()
        self.assertEqual(len(tries), 3)
        self.assertIn("no route", said[1])

    def test_settings_that_cannot_be_read(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            self.assertEqual(W.settings(p), {})
            with open(p, "w") as f:
                f.write("[1]")
            self.assertEqual(W.settings(p), {})


if __name__ == "__main__":
    unittest.main()
