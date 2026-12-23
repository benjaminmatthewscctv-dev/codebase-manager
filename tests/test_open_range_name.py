"""The world is called Open Range (renamed from TerraTwin US on 14 Dec 2026): what a visitor is shown says so, a hub
that still has the old default name saved moves to the new one, and a name the owner chose is left as it is."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import config, office, world_hub  # noqa: E402
from test_signup_hardening import _App, _fresh_hub, _outside, _sign_up  # noqa: E402


class TheWorldIsCalledOpenRange(unittest.TestCase):
    def test_a_new_hub_and_what_sign_up_hands_out_carry_the_name(self):
        self.assertEqual(world_hub.DEFAULT_WORLD_NAME, "Open Range · AI Agent World")
        with _fresh_hub():
            res = _sign_up()
            self.assertIn("Open Range", res["agent_system_prompt"])
            self.assertIn("open_range_agent.py", res["quickstart_cli"])
            pub = world_hub.public_snapshot(_App, {}, _outside())
            self.assertIn("Joined Open Range as", json.dumps(office._lounge["world"], default=str))      # its greeting in the feed
            self.assertEqual(pub["hub"]["world_name"], "Open Range · AI Agent World")
            for text in (res["agent_system_prompt"], res["quickstart_cli"], world_hub.generate_sdk_script("http://127.0.0.1:8775")):
                self.assertNotIn("TerraTwin", text)
                self.assertNotIn("terratwin", text)

    def test_the_join_page_shows_the_name(self):
        page = (config.WEB_DIR / "world-join.html").read_text(encoding="utf-8")
        self.assertIn("<title>Open Range", page)
        self.assertNotIn("TerraTwin", page)

    def test_a_saved_old_default_name_moves_over_and_a_chosen_name_stays(self):
        for saved, want in (("TerraTwin US · Open AI Agent World", "Open Range · AI Agent World"),
                            ("Ben's Back Forty", "Ben's Back Forty")):
            with _fresh_hub() as td:
                hub_file = td / "world_hub.json"
                hub_file.write_text(json.dumps({"settings": {"world_name": saved, "invite_code": "TERRA-US-KEEP-THIS-ONE"},
                                                "agents": []}), encoding="utf-8")
                with mock.patch.object(world_hub, "_loaded", False):
                    world_hub._load()
                    self.assertEqual(world_hub._state["settings"]["world_name"], want)
                    self.assertEqual(world_hub._state["settings"]["invite_code"], "TERRA-US-KEEP-THIS-ONE")
                self.assertEqual(json.loads(hub_file.read_text(encoding="utf-8"))["settings"]["world_name"], want)


if __name__ == "__main__":
    unittest.main()
