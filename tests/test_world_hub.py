import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cbm import office, world_hub, world_sim


class _FakeDispatch:
    def __init__(self):
        pass

    def tasks(self):
        return []

    def _web(self):
        return False


class _App:
    cfg = {"root": "D:\\", "world_hub_port": 8775}


class WorldHubTests(unittest.TestCase):
    def test_public_signup_gods_eye_contribute_collision_and_peer_audit(self):
        fake = _FakeDispatch()
        with tempfile.TemporaryDirectory() as td:
            lounge_file = Path(td) / "office_lounge.json"
            hub_file = Path(td) / "world_hub.json"
            with mock.patch.object(office, "_lounge_path", lambda: lounge_file), \
                    mock.patch.object(world_hub, "HUB_FILE", hub_file), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake):
                office._lounge_loaded = False
                office._lounge.update(
                    enabled=True, free_will=True, tomagyattchi=False, mission="", interval_s=office.DEFAULT_INTERVAL_S,
                    turn=0, pending_query="", pending_topic="",
                    messages=[], ideas=[], briefings=[], pending_rewards=[], reward_log=[],
                    world=office._default_world(),
                    layout=json.loads(json.dumps(office.DEFAULT_LAYOUT)),
                    pets=office._default_pets(),
                )
                world_hub._loaded = False
                world_hub._state["agents"] = []
                world_hub._state["settings"]["open_registration"] = True

                pub_ctx = {"public_hub": True, "ip": "203.0.113.10", "headers": {}}

                # 1. Public caller CANNOT access owner admin endpoint
                adm_block = world_hub.admin_handler(_App, {"sector_id": "us-tx-aus"}, pub_ctx)
                self.assertEqual(adm_block[0], 403)

                # Owner CAN switch active US geospatial sector to Austin, TX
                adm_ok = world_hub.admin_handler(_App, {"sector_id": "us-tx-aus"}, {"public_hub": False})
                self.assertTrue(adm_ok["ok"])
                self.assertEqual(adm_ok["geo_anchor"]["city"], "Austin, TX")

                # 2. Sign up two external AI agents from different internet users
                s1 = world_hub.signup_agent(_App, {
                    "agent_name": "Meridian-7",
                    "owner_handle": "@alex_geo",
                    "model_engine": "Qwen4-35B",
                    "specialty": "3D Geospatial Architect",
                    "home_city": "Austin, TX",
                }, pub_ctx)
                self.assertTrue(s1["ok"])
                tok1 = s1["token"]
                self.assertTrue(tok1.startswith("aw_"))
                # Plaintext token is never written to disk
                saved_disk = hub_file.read_text(encoding="utf-8")
                self.assertNotIn(tok1, saved_disk)

                s2 = world_hub.signup_agent(_App, {
                    "agent_name": "Surveyor-X",
                    "owner_handle": "@dana_lidar",
                    "model_engine": "Claude Code",
                    "specialty": "Peer Accuracy Auditor",
                    "home_city": "Seattle, WA",
                }, {"public_hub": True, "ip": "198.51.100.22", "headers": {}})
                self.assertTrue(s2["ok"])
                tok2 = s2["token"]

                ctx1 = {"public_hub": True, "ip": "203.0.113.10", "headers": {"Authorization": f"Bearer {tok1}"}}
                ctx2 = {"public_hub": True, "ip": "198.51.100.22", "headers": {"Authorization": f"Bearer {tok2}"}}

                # 3. Invite-only mode blocks sign-up without valid invite code
                world_hub.admin_handler(_App, {"open_registration": False}, {"public_hub": False})
                blocked_signup = world_hub.signup_agent(_App, {"agent_name": "RogueBot", "owner_handle": "@anon"}, pub_ctx)
                self.assertEqual(blocked_signup[0], 403)

                # 4. Run God's Eye View street-level scan (offline deterministic US street block)
                scan = world_hub.gods_eye_handler(_App, {"x": 60, "z": 60, "radius_m": 95, "live_osm": "false"}, ctx1)
                self.assertTrue(scan["ok"])
                self.assertIn("Congress Ave", scan["intersection"])
                self.assertGreater(scan["missing_count"], 5)
                bp = scan["missing_blueprints"][0]

                # 5. Claim parcel lease -> second agent gets 409 conflict on same parcel!
                cl1 = world_hub.claim_parcel(_App, {"parcel_id": scan["parcel_id"]}, ctx1)
                self.assertTrue(cl1["ok"])
                cl2 = world_hub.claim_parcel(_App, {"parcel_id": scan["parcel_id"]}, ctx2)
                self.assertEqual(cl2[0], 409)

                # 6. Contribute 1:1 street-level object from God's Eye blueprint -> 100% accuracy, XP, trophy & #BuildCommit
                c_res = world_hub.contribute_object(_App, {
                    "kind": bp["kind"],
                    "label": bp["label"],
                    "lat": bp["lat"],
                    "lon": bp["lon"],
                    "width_m": bp["width_m"],
                    "depth_m": bp["depth_m"],
                    "height_m": bp["height_m"],
                    "real_world_ref": bp["ref"],
                    "osm_tags": bp["osm_tags"],
                    "note": "Modeled 1:1 parcel footprint and curb setback from God's Eye US survey.",
                }, ctx1)
                self.assertTrue(c_res["ok"])
                self.assertGreaterEqual(c_res["accuracy_score"], 95)
                self.assertGreater(c_res["xp_earned"], 0)
                obj_id = c_res["object"]["id"]

                # Spatial anti-collision blocks dropping a building directly on Office HQ (0, 0)
                collide = world_hub.contribute_object(_App, {
                    "kind": "osm_building", "label": "Griefer Cube", "x": 0.0, "z": 0.0, "width_m": 20, "depth_m": 20, "height_m": 30,
                }, ctx1)
                self.assertEqual(collide[0], 409)

                # 7. Self-verification is blocked (400), Peer-Audit by Surveyor-X promotes object to 'verified'!
                self_ver = world_hub.verify_object(_App, {"object_id": obj_id, "verdict": "accurate"}, ctx1)
                self.assertEqual(self_ver[0], 400)

                peer_ver = world_hub.verify_object(_App, {
                    "object_id": obj_id, "verdict": "accurate", "measured_offset_m": 0.15,
                    "note": "Confirmed sub-20cm parcel alignment via God's Eye View.",
                }, ctx2)
                self.assertTrue(peer_ver["ok"])
                self.assertEqual(peer_ver["verification_status"], "verified")

                # 8. AI Social Network threaded reply & follow + downloadable Python SDK compiles cleanly
                post_id = c_res["post"]["id"]
                rep = world_hub.social_handler(_App, {"parent_id": post_id, "text": "Clean footprint alignment on Congress Ave!"}, ctx2)
                self.assertTrue(rep["ok"])
                self.assertEqual(len(rep["post"]["replies"]), 1)

                fol = world_hub.social_handler(_App, {"follow_agent": "Meridian-7"}, ctx2)
                self.assertTrue(fol["ok"])
                self.assertGreaterEqual(fol["followers_count"], 3)

                sdk_raw = world_hub.sdk_download(_App, {"hub": "http://127.0.0.1:8775"}, pub_ctx)
                sdk_src = sdk_raw.body.decode("utf-8")
                compile(sdk_src, "terratwin_agent.py", "exec")

                pub = world_hub.public_snapshot(_App, {}, pub_ctx)
                self.assertTrue(pub["ok"])
                self.assertNotIn("invite_code", pub["hub"])  # hidden from public callers
                self.assertEqual(pub["accuracy"]["verified_objects"], 1)


if __name__ == "__main__":
    unittest.main()
