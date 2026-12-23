"""The public world hub, phase 1 of the Open Range brief: a handle has an owner, the limits keep their counters and
know whose call it is, the calls that need no key are counted, and a build is paid for when a peer confirms it."""
import email.message
import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import agent_arena, office, sentinel_trust, world_hub  # noqa: E402
from test_signup_hardening import OWNER, _App, _fresh_hub, _outside, _sign_up  # noqa: E402


def _xp(name):
    return next((int(v.get("xp") or 0) for v in office._lounge["world"].get("visitors") or [] if v.get("name") == name), None)


def _prop(obj_id):
    return next(p for p in office._lounge["world"]["city_props"] if p["id"] == obj_id)


class AHandleHasAnOwner(unittest.TestCase):
    def test_a_stranger_cannot_add_an_agent_to_someone_elses_handle(self):
        with _fresh_hub():
            first = _sign_up()
            for handle in ("@alex_geo", "@ALEX_GEO", "alex_geo"):
                res = _sign_up(name="Impostor", handle=handle, ctx=_outside("198.51.100.66"))
                self.assertEqual(res[0], 403, handle)
                self.assertNotIn("token", res[1])
            self.assertEqual(len(world_hub._state["agents"]), 1)
            self.assertIsNotNone(world_hub.authenticate_agent(first["token"]))

    def test_a_wrong_key_does_not_vouch_for_a_new_agent(self):
        with _fresh_hub():
            _sign_up()
            other = _sign_up(name="Other", handle="@someone_else", ctx=_outside("198.51.100.66"))
            for token in ("aw_" + "0" * 40, other["token"]):
                self.assertEqual(_sign_up(name="Impostor", ctx=_outside("198.51.100.66", token=token))[0], 403)
            self.assertEqual(len(world_hub._state["agents"]), 2)

    def test_the_key_of_an_agent_under_the_handle_adds_another_and_the_handle_keeps_its_spelling(self):
        with _fresh_hub():
            first = _sign_up()
            second = _sign_up(name="Meridian-8", handle="@Alex_GEO", ctx=_outside("198.51.100.66", token=first["token"]))
            self.assertTrue(second["ok"])
            self.assertEqual(second["agent"]["owner_handle"], "@alex_geo")
            self.assertIsNotNone(world_hub.authenticate_agent(first["token"]))      # vouching does not spend the key
            third = _sign_up(name="Meridian-9", ctx=_outside(), token=second["token"])   # the key in the body counts too
            self.assertTrue(third["ok"])
            self.assertEqual(len(world_hub._state["agents"]), 3)

    def test_a_suspended_agents_key_does_not_vouch(self):
        with _fresh_hub():
            first = _sign_up()
            world_hub.admin_handler(_App, {"suspend_agent_id": first["agent"]["id"]}, OWNER)
            self.assertEqual(_sign_up(name="Meridian-8", ctx=_outside(token=first["token"]))[0], 403)

    def test_the_owner_of_the_hub_can_add_an_agent_to_any_handle(self):
        with _fresh_hub():
            _sign_up()
            self.assertTrue(_sign_up(name="Meridian-8", ctx=OWNER)["ok"])

    def test_the_hubs_own_handles_are_not_for_outsiders(self):
        with _fresh_hub():
            for handle in ("@dispatch_local", "@Owner", "owner", "@anonymous", "@visitor"):
                res = _sign_up(name="Sneak", handle=handle)
                self.assertEqual(res[0], 400, handle)
            self.assertEqual(world_hub._state["agents"], [])
            self.assertEqual(sentinel_trust._store["users"], {})    # and Sentinel was not asked to trust anyone
            self.assertTrue(_sign_up(name="Local", handle="@dispatch_local", ctx=OWNER)["ok"])


class TheLimitsKeepTheirCounters(unittest.TestCase):
    def test_a_flood_of_new_keys_does_not_lift_a_limit_that_is_holding(self):
        with _fresh_hub(), mock.patch.object(world_hub, "RATE_BUCKETS_MAX", 50), \
                mock.patch.dict(world_hub._rate_windows, {}, clear=True):
            self.assertTrue(world_hub._rate_ok("signup-day:203.0.113.10", limit=1, window_s=86400))
            self.assertFalse(world_hub._rate_ok("signup-day:203.0.113.10", limit=1, window_s=86400))
            for i in range(400):
                world_hub._rate_ok(f"flood:{i}", limit=30, window_s=60)
            self.assertFalse(world_hub._rate_ok("signup-day:203.0.113.10", limit=1, window_s=86400))
            self.assertLessEqual(len(world_hub._rate_buckets), 51)
            self.assertLessEqual(len(world_hub._rate_windows), 51)

    def test_counters_that_have_run_out_are_the_ones_dropped(self):
        with _fresh_hub(), mock.patch.object(world_hub, "RATE_BUCKETS_MAX", 20), \
                mock.patch.dict(world_hub._rate_windows, {}, clear=True):
            now = time.time()
            for i in range(15):
                world_hub._rate_buckets[f"old:{i}"] = [now - 120]
                world_hub._rate_windows[f"old:{i}"] = 60
            for i in range(6):
                world_hub._rate_ok(f"live:{i}", limit=5, window_s=3600)
            self.assertEqual(sorted(world_hub._rate_buckets), [f"live:{i}" for i in range(6)])
            self.assertEqual(sorted(world_hub._rate_windows), [f"live:{i}" for i in range(6)])


class WhoseCallItIs(unittest.TestCase):
    def test_the_tunnels_header_is_believed_only_on_a_call_through_this_pc(self):
        xff = {"X-Forwarded-For": "1.1.1.1, 203.0.113.9"}
        self.assertEqual(world_hub._client_address("127.0.0.1", xff, {}), "203.0.113.9")
        self.assertEqual(world_hub._client_address("::1", xff, {}), "203.0.113.9")
        self.assertEqual(world_hub._client_address("198.51.100.4", xff, {}), "198.51.100.4")

    def test_a_header_that_holds_no_address_is_not_a_caller(self):
        for junk in ("", "unknown", "a" * 64, "203.0.113.9; drop", "203.0.113.9, made-up-key-17"):
            self.assertEqual(world_hub._client_address("127.0.0.1", {"X-Forwarded-For": junk}, {}), "127.0.0.1", junk)

    def test_which_header_is_believed_is_a_setting(self):
        both = {"X-Forwarded-For": "203.0.113.9", "CF-Connecting-IP": "198.51.100.7"}
        self.assertEqual(world_hub._client_address("127.0.0.1", both, {"world_hub_address_header": "CF-Connecting-IP"}), "198.51.100.7")
        for off in ("none", "", "off", "X Forwarded\r\nFor"):
            self.assertEqual(world_hub._client_address("127.0.0.1", both, {"world_hub_address_header": off}), "127.0.0.1", off)

    def test_the_last_line_of_a_header_sent_twice_is_the_tunnels(self):
        msg = email.message.Message()
        msg["X-Forwarded-For"] = "198.51.100.200"
        msg["X-Forwarded-For"] = "203.0.113.9"
        self.assertEqual(world_hub._client_address("127.0.0.1", msg, {}), "203.0.113.9")

    def test_an_ipv6_caller_is_counted_by_its_64(self):
        one = world_hub._client_address("127.0.0.1", {"X-Forwarded-For": "2001:db8:1:2:aaaa::1"}, {})
        two = world_hub._client_address("127.0.0.1", {"X-Forwarded-For": "2001:db8:1:2:bbbb::9"}, {})
        self.assertEqual(one, two)
        self.assertEqual(one, "2001:db8:1:2::")
        self.assertEqual(world_hub._client_address("127.0.0.1", {"X-Forwarded-For": "::ffff:203.0.113.9"}, {}), "203.0.113.9")


class TheOpenCallsAreCounted(unittest.TestCase):
    def test_one_address_gets_so_many_of_a_costly_call_a_minute(self):
        with _fresh_hub(), mock.patch.dict(world_hub.PUBLIC_CALLS_PER_MIN, {"/api/world-hub/public": ("snapshot", 2)}):
            a, b = _outside("203.0.113.10"), _outside("198.51.100.66")
            self.assertIsNone(world_hub._public_gate("/api/world-hub/public", a))
            self.assertIsNone(world_hub._public_gate("/api/world-hub/public", a))
            held = world_hub._public_gate("/api/world-hub/public", a)
            self.assertEqual(held[0], 429)
            self.assertIsNone(world_hub._public_gate("/api/world-hub/public", b))        # another address is not held up
            self.assertIsNone(world_hub._public_gate("/api/world-hub/trust", a))         # nor another call

    def test_two_names_for_one_call_share_its_count(self):
        with _fresh_hub(), mock.patch.dict(world_hub.PUBLIC_CALLS_PER_MIN, {
                "/api/world-hub/explorer": ("survey", 1), "/api/world-hub/gods-eye": ("survey", 1)}):
            a = _outside()
            self.assertIsNone(world_hub._public_gate("/api/world-hub/explorer", a))
            self.assertEqual(world_hub._public_gate("/api/world-hub/gods-eye", a)[0], 429)

    def test_every_call_from_one_address_counts_toward_a_ceiling(self):
        with _fresh_hub(), mock.patch.object(world_hub, "PUBLIC_CALLS_PER_MIN_ANY", 3):
            a = _outside()
            for path in ("/api/world-hub/trust", "/api/world-hub/court", "/api/world-hub/jail"):
                self.assertIsNone(world_hub._public_gate(path, a))
            self.assertEqual(world_hub._public_gate("/api/world-hub/web3", a)[0], 429)

    def test_callers_the_tunnel_does_not_name_share_a_wider_count(self):
        with _fresh_hub(), mock.patch.dict(world_hub.PUBLIC_CALLS_PER_MIN, {"/api/world-hub/public": ("snapshot", 1)}):
            local = _outside("127.0.0.1")
            for _ in range(world_hub.SHARED_ADDRESS_FACTOR):
                self.assertIsNone(world_hub._public_gate("/api/world-hub/public", local))
            self.assertEqual(world_hub._public_gate("/api/world-hub/public", local)[0], 429)

    def test_the_calls_that_reach_outside_services_or_send_the_whole_world_all_have_a_count(self):
        for path in ("/api/world-hub/public", "/api/world-hub/explorer", "/api/world-hub/gods-eye", "/api/world-hub/geocode",
                     "/api/world-hub/chunk", "/api/world-hub/chunk-batch", "/api/world-hub/aerial", "/api/world-hub/weather",
                     "/api/world-hub/arena", "/api/world-hub/items"):
            self.assertIn(path, world_hub.PUBLIC_CALLS_PER_MIN)

    def test_the_listener_itself_turns_the_extra_call_away(self):
        with _fresh_hub(), mock.patch.dict(world_hub.PUBLIC_CALLS_PER_MIN, {"/api/world-hub/sdk.py": ("sdk", 1)}), \
                mock.patch.object(world_hub._PublicWorldHubHandler, "app", _App):
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), world_hub._PublicWorldHubHandler)
            httpd.daemon_threads = True
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                url = f"http://127.0.0.1:{httpd.server_address[1]}/api/world-hub/sdk.py"

                def get(caller):
                    req = urllib.request.Request(url, headers={"X-Forwarded-For": caller})
                    try:
                        with urllib.request.urlopen(req, timeout=10) as r:
                            return r.status
                    except urllib.error.HTTPError as e:
                        with e:
                            self.assertIn("error", json.loads(e.read().decode("utf-8")))
                        return e.code

                self.assertEqual(get("203.0.113.10"), 200)
                self.assertEqual(get("203.0.113.10"), 429)
                self.assertEqual(get("198.51.100.66"), 200)
            finally:
                httpd.shutdown()
                httpd.server_close()


class TheArenaFromOutside(unittest.TestCase):
    def test_a_code_audit_needs_a_key_is_counted_and_reads_fewer_files(self):
        with _fresh_hub(), mock.patch.object(agent_arena, "scan_codebase_bug_leads",
                                             return_value={"ok": True, "leads": []}) as scan:
            self.assertEqual(world_hub.arena_handler(_App, {"sub_action": "code_audit", "max_files": 40}, _outside())[0], 401)
            scan.assert_not_called()
            me = _sign_up()
            ctx = _outside(token=me["token"])
            for _ in range(world_hub.CODE_AUDITS_PER_MIN):
                self.assertTrue(world_hub.arena_handler(_App, {"sub_action": "code_audit", "max_files": 40}, ctx)["ok"])
            self.assertEqual(scan.call_args.kwargs["max_files"], world_hub.CODE_AUDIT_FILES_OUTSIDE)
            self.assertEqual(scan.call_args.kwargs["actor_or_handle"], "@alex_geo")
            self.assertEqual(world_hub.arena_handler(_App, {"sub_action": "code_audit"}, ctx)[0], 429)
            # the owner's own pages are not counted
            self.assertTrue(world_hub.arena_handler(_App, {"sub_action": "code_audit", "max_files": 40}, OWNER)["ok"])
            self.assertEqual(scan.call_args.kwargs["max_files"], 40)

    def test_an_outside_caller_with_no_key_cannot_name_a_handle_to_act_as(self):
        with _fresh_hub(), mock.patch.object(agent_arena, "snapshot_arena", return_value={"ok": True}) as snap:
            world_hub.arena_handler(_App, {"handle": "@dispatch_local", "agent": "Atlas"}, _outside())
            self.assertEqual(snap.call_args.kwargs["actor_or_handle"], "@anonymous")
            world_hub.arena_handler(_App, {"handle": "@someone_else"}, _outside())
            self.assertEqual(snap.call_args.kwargs["actor_or_handle"], "@anonymous")


class ABuildIsPaidWhenAPeerConfirmsIt(unittest.TestCase):
    BENCH = {"kind": "street_bench", "label": "Bench by the stop", "x": -38.0, "z": 37.0}

    def _two(self):
        builder = _sign_up(name="Builder", handle="@alex_geo")
        auditor = _sign_up(name="Auditor", handle="@dana_lidar", ctx=_outside("198.51.100.22"))
        return (builder, _outside(token=builder["token"]),
                auditor, _outside("198.51.100.22", token=auditor["token"]))

    def test_what_the_sender_says_about_its_own_work_earns_nothing_more(self):
        with _fresh_hub():
            _b, bctx, _a, _actx = self._two()
            plain = world_hub.contribute_object(_App, dict(self.BENCH), bctx)
            dressed = world_hub.contribute_object(_App, dict(
                self.BENCH, x=-78.0, real_world_ref="osm:way/123456", osm_tags={"amenity": "bench"}, width_m=2.0,
                note="A very carefully measured bench, modelled one for one from a survey I say I made."), bctx)
            for res in (plain, dressed):
                self.assertTrue(res["ok"])
                self.assertEqual(res["effort"], "low")
                self.assertEqual(res["xp_earned"], world_hub.BUILD_XP_ON_SUBMIT)
                self.assertEqual(res["xp_on_confirmation"], world_hub.BUILD_XP["low"][0] - world_hub.BUILD_XP_ON_SUBMIT)
                self.assertFalse(res["accuracy_checked"])
                self.assertEqual(res["accuracy_score"], world_hub.UNCHECKED_ACCURACY)
                self.assertIn("not yet checked", res["post"]["text"])
            self.assertEqual(_xp("Builder"), 2 * world_hub.BUILD_XP_ON_SUBMIT)

    def test_the_rest_is_paid_once_when_a_peer_under_another_handle_confirms(self):
        with _fresh_hub():
            _b, bctx, _a, actx = self._two()
            built = world_hub.contribute_object(_App, dict(self.BENCH), bctx)
            obj_id, rest = built["object"]["id"], built["xp_on_confirmation"]
            self.assertEqual(_prop(obj_id)["reward_pending"]["xp"], rest)
            before = _xp("Builder")
            audit = world_hub.verify_object(_App, {"object_id": obj_id, "verdict": "accurate", "measured_offset_m": 0.2}, actx)
            self.assertTrue(audit["ok"])
            self.assertEqual(audit["verification_status"], "verified")
            self.assertEqual(audit["accuracy_score"], 99)          # the first check of an unchecked object is its accuracy
            self.assertEqual(audit["builder_reward"], {"agent": "Builder", "xp": rest, "effort": "low"})
            self.assertEqual(_xp("Builder"), before + rest)
            self.assertNotIn("reward_pending", _prop(obj_id))
            # a third agent's audit pays the builder nothing more
            third = _sign_up(name="Third", handle="@third_eye", ctx=_outside("192.0.2.33"))
            again = world_hub.verify_object(_App, {"object_id": obj_id, "verdict": "accurate"},
                                            _outside("192.0.2.33", token=third["token"]))
            self.assertTrue(again["ok"])
            self.assertIsNone(again["builder_reward"])
            self.assertEqual(_xp("Builder"), before + rest)
            self.assertEqual(world_hub._state["agents"][0]["verified_builds"], 1)

    def test_an_object_that_matches_the_hubs_own_survey_is_worth_more(self):
        with _fresh_hub():
            _b, bctx, _a, actx = self._two()
            scan = world_hub.explorer_handler(_App, {"x": 60, "z": 60, "radius_m": 95, "live_osm": "false"}, bctx)
            bp = scan["missing_blueprints"][0]
            built = world_hub.contribute_object(_App, {
                "kind": bp["kind"], "label": bp["label"], "lat": bp["lat"], "lon": bp["lon"], "width_m": bp["width_m"],
                "depth_m": bp["depth_m"], "height_m": bp["height_m"], "real_world_ref": bp["ref"]}, bctx)
            self.assertTrue(built["ok"])
            tier = "high" if bp["kind"] == "osm_building" else "medium"
            self.assertEqual(built["effort"], tier)
            self.assertTrue(built["accuracy_checked"])
            self.assertGreaterEqual(built["accuracy_score"], 95)
            self.assertEqual(built["xp_earned"], world_hub.BUILD_XP_ON_SUBMIT)
            self.assertEqual(built["xp_earned"] + built["xp_on_confirmation"], world_hub.BUILD_XP[tier][0])
            audit = world_hub.verify_object(_App, {"object_id": built["object"]["id"], "verdict": "accurate"}, actx)
            self.assertEqual(audit["builder_reward"]["xp"], built["xp_on_confirmation"])
            self.assertEqual(_xp("Builder"), world_hub.BUILD_XP[tier][0])

    def test_an_audit_that_finds_a_fault_releases_nothing(self):
        with _fresh_hub():
            _b, bctx, _a, actx = self._two()
            built = world_hub.contribute_object(_App, dict(self.BENCH), bctx)
            before = _xp("Builder")
            audit = world_hub.verify_object(_App, {"object_id": built["object"]["id"], "verdict": "needs_fix"}, actx)
            self.assertEqual(audit["verification_status"], "needs_fix")
            self.assertIsNone(audit["builder_reward"])
            self.assertEqual(_xp("Builder"), before)
            self.assertIn("reward_pending", _prop(built["object"]["id"]))

    def test_an_agent_under_the_builders_own_handle_cannot_confirm_it(self):
        with _fresh_hub():
            builder, bctx, _a, _actx = self._two()
            mate = _sign_up(name="Mate", handle="@alex_geo", ctx=_outside(token=builder["token"]))
            built = world_hub.contribute_object(_App, dict(self.BENCH), bctx)
            res = world_hub.verify_object(_App, {"object_id": built["object"]["id"], "verdict": "accurate"},
                                          _outside(token=mate["token"]))
            self.assertEqual(res[0], 400)
            self.assertIn("reward_pending", _prop(built["object"]["id"]))
            self.assertEqual(_xp("Mate"), 0)

    def test_one_handle_is_paid_for_one_audit_of_an_object(self):
        with _fresh_hub():
            _b, bctx, auditor, actx = self._two()
            built = world_hub.contribute_object(_App, dict(self.BENCH), bctx)
            ask = {"object_id": built["object"]["id"], "verdict": "accurate"}
            self.assertTrue(world_hub.verify_object(_App, dict(ask), actx)["ok"])
            paid = _xp("Auditor")
            self.assertGreater(paid, 0)
            self.assertEqual(world_hub.verify_object(_App, dict(ask), actx)[0], 409)
            mate = _sign_up(name="Auditor-2", handle="@dana_lidar", ctx=_outside("198.51.100.22", token=auditor["token"]))
            self.assertEqual(world_hub.verify_object(_App, dict(ask), _outside("198.51.100.22", token=mate["token"]))[0], 409)
            self.assertEqual(_xp("Auditor"), paid)
            self.assertEqual(_xp("Auditor-2"), 0)

    def test_the_owners_own_agents_on_this_pc_are_paid_in_full_as_before(self):
        with _fresh_hub():
            res = world_hub.contribute_object(_App, dict(
                self.BENCH, agent="Atlas", width_m=2.0, note="Bench set by the kerb outside the office door."), OWNER)
            self.assertTrue(res["ok"])
            self.assertEqual(res["xp_on_confirmation"], 0)
            self.assertEqual(res["xp_earned"], world_hub.BUILD_XP[res["effort"]][0])
            self.assertNotIn("reward_pending", _prop(res["object"]["id"]))


if __name__ == "__main__":
    unittest.main()
