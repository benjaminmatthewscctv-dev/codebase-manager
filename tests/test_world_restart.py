"""The 3D world is still there after the manager restarts.

A restart reads the saved world back (`office._load_lounge`) and then prepares it (`world_sim.ensure_sim_state`).
For a time the read failed on the world's common goal, the failure was swallowed, and every restart began the
world again: no agent buildings, no props, no items from Colab, no land claims."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import office, world_pack, world_sim  # noqa: E402


class WorldAfterRestart(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.file = Path(self.td.name) / "office_lounge.json"
        patch = mock.patch.object(office, "_lounge_path", lambda: self.file)
        patch.start()
        self.addCleanup(patch.stop)
        before = copy.deepcopy(office._lounge)

        def put_back():
            office._lounge.clear()
            office._lounge.update(before)
            office._lounge_loaded = True
        self.addCleanup(put_back)

    def a_world_in_use(self):
        """A world as the manager has it after running a while, with things built in it."""
        world = office._default_world()
        world_sim.ensure_sim_state(world, office._default_pets(), office.AGENT_ROSTER)
        items = world_pack.item_pack_doc({"job_id": "j1", "items": [{"slug": "park_fountain", "label": "park fountain"}]},
                                         built_by="Colab")["item_pack"]
        world["buildings"].append({"id": "bld-1", "kind": "data_center", "label": "Test Annex", "x": 60.0, "z": 60.0,
                                   "w": 14.0, "h": 7.0, "d": 12.0})
        world["city_props"] += [{"id": "prp-bench", "kind": "street_bench", "x": 5.0, "z": 5.0}] + items
        world["agent_item_packs"] = list(items)
        world["parcel_claims"]["p-1"] = {"owner": "Atlas"}
        world["geo_anchor"].update(origin_lat=33.5186, origin_lon=-86.8104, city="Birmingham, AL", sector_id="us-al-bhm")
        return world, items[0]

    def restart(self, world):
        self.file.write_text(json.dumps({"enabled": True, "world": world}), encoding="utf-8")
        office._lounge["world"] = office._default_world()           # a new process starts from the default
        office._lounge_loaded = False
        office._load_lounge()
        after = office._lounge["world"]
        world_sim.ensure_sim_state(after, office._lounge.setdefault("pets", office._default_pets()), office.AGENT_ROSTER)
        return after

    def test_what_was_built_is_still_there(self):
        world, item = self.a_world_in_use()
        self.assertGreaterEqual(world.get("zoning_version") or 0, 2)
        self.assertTrue(world["common_goal"].get("title"))          # the part the read used to fail on
        after = self.restart(world)
        self.assertEqual([b["id"] for b in after["buildings"]], [b["id"] for b in world["buildings"]])
        self.assertIn("bld-1", [b["id"] for b in after["buildings"]])
        self.assertEqual([p["id"] for p in after["city_props"]], [p["id"] for p in world["city_props"]])
        self.assertEqual(after["parcel_claims"], {"p-1": {"owner": "Atlas"}})
        self.assertEqual(after["geo_anchor"]["city"], "Birmingham, AL")
        self.assertEqual(after["common_goal"]["title"], world["common_goal"]["title"])

    def test_an_item_from_colab_keeps_its_parts(self):
        world, item = self.a_world_in_use()
        after = self.restart(world)
        kept = next(p for p in after["city_props"] if p["id"] == item["id"])
        self.assertEqual(kept["parts"], item["parts"])
        self.assertEqual([it["id"] for it in after["agent_item_packs"]], [item["id"]])

    def test_an_item_from_colab_is_not_pushed_out_by_the_props_agents_keep_building(self):
        world, item = self.a_world_in_use()
        for n in range(400):                                        # agents build several props a minute
            world_sim.keep_newest_props(world["city_props"], 220)
            world["city_props"].append({"id": f"prp-new-{n}", "kind": "street_bench", "x": float(n), "z": 9.0})
        world_sim.keep_newest_props(world["city_props"], 220)
        self.assertEqual(len(world["city_props"]), 220)
        self.assertIn(item["id"], [p["id"] for p in world["city_props"]])
        self.assertNotIn("prp-bench", [p["id"] for p in world["city_props"]])       # an ordinary old prop does go
        after = self.restart(world)                                 # and a restart keeps the newest 120, the item among them
        self.assertEqual(len(after["city_props"]), 120)
        self.assertIn(item["id"], [p["id"] for p in after["city_props"]])
        self.assertEqual(after["city_props"][-1]["id"], "prp-new-399")

    def test_the_one_time_world_changes_do_not_run_again(self):
        world, _item = self.a_world_in_use()
        world["cars"][0]["x"] = 123.0                               # the zoning change would put the cars back
        after = self.restart(world)
        self.assertEqual((after["zoning_version"], after["mission_schema_version"]),
                         (world["zoning_version"], world["mission_schema_version"]))
        self.assertEqual(after["cars"][0]["x"], 123.0)


if __name__ == "__main__":
    unittest.main()
