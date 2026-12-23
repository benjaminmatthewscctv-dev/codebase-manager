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
from cbm import office, relationships, world_pack, world_sim  # noqa: E402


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
            world_sim.keep_newest_props(world["city_props"], world_sim.CITY_PROPS_MAX)
            world["city_props"].append({"id": f"prp-new-{n}", "kind": "street_bench", "x": float(n), "z": 9.0})
        world_sim.keep_newest_props(world["city_props"], world_sim.CITY_PROPS_MAX)
        self.assertEqual(len(world["city_props"]), 220)
        self.assertIn(item["id"], [p["id"] for p in world["city_props"]])
        self.assertNotIn("prp-bench", [p["id"] for p in world["city_props"]])       # an ordinary old prop does go
        after = self.restart(world)                                 # and a restart takes none of them away
        self.assertEqual(len(after["city_props"]), 220)
        self.assertIn(item["id"], [p["id"] for p in after["city_props"]])
        self.assertEqual(after["city_props"][-1]["id"], "prp-new-399")

    def test_the_agents_still_know_each_other(self):
        world, _item = self.a_world_in_use()
        now = 1_797_800_000.0
        for _ in range(4):
            relationships.happened(world, "shared_work", "Atlas", "Nova", now=now)
        relationships.happened(world, "argument", "Koda", "Vega", now=now)
        after = self.restart(world)
        for kept in ("relationships", "relationship_meta", "relationship_log"):
            self.assertEqual(after[kept], world[kept], kept)
        self.assertEqual(relationships.feeling(after, "Atlas", "Nova"), relationships.REST + relationships.BIG_A_DAY)
        self.assertLess(relationships.feeling(after, "Koda", "Vega"), relationships.REST)
        # nor does a restart hand out a new day: what one day allows is still used up
        self.assertEqual(relationships.happened(after, "shared_work", "Atlas", "Nova", now=now), (0, 0))

    def test_the_builders_and_the_sky_are_as_they_were_left(self):
        world, _item = self.a_world_in_use()
        world["builder_squad"][0].update(xp=12536, builds_completed=568)
        world["world_build_stats"].update(waves_executed=418)
        world.update(weather="rain", city_hour=9.25, active_biome={"id": "southern_piedmont_texan"})
        after = self.restart(world)
        self.assertEqual((after["builder_squad"][0]["xp"], after["builder_squad"][0]["builds_completed"]), (12536, 568))
        self.assertEqual(after["builder_squad"][0]["level"], 1 + 12536 // 120)
        self.assertEqual(after["world_build_stats"]["waves_executed"], 418)
        self.assertEqual((after["weather"], after["city_hour"], after["active_biome"]["id"]), ("rain", 9.25, "southern_piedmont_texan"))

    def test_a_restart_forgets_nothing_unless_on_purpose(self):
        """The read names what it takes, field by field: a new one that nobody adds there is forgotten in silence."""
        world, _item = self.a_world_in_use()
        relationships.happened(world, "chat", "Atlas", "Nova")
        world["builder_capacity"] = {"total": 27}
        after = self.restart(world)
        self.assertEqual(set(world) - set(after), {"builder_capacity"})     # (who can build now is worked out again)

    def test_a_damaged_part_does_not_cost_the_rest(self):
        world, item = self.a_world_in_use()
        world.update(relationships={"Atlas": {"Nova": "much", "Koda": 1e999, "Vega": 40}, "Nova": 3}, relationship_meta=[1],
                     relationship_log="x", builder_squad=[None, 4], world_build_stats=7, weather="frogs", city_hour="late", active_biome=[])
        after = self.restart(world)
        self.assertIn(item["id"], [p["id"] for p in after["city_props"]])
        self.assertEqual((after["relationships"]["Atlas"]["Vega"], after["relationships"]["Atlas"]["Koda"]), (40, 100))
        self.assertEqual(relationships.feeling(after, "Atlas", "Nova"), relationships.REST)
        self.assertEqual(len(after["builder_squad"]), len(world_sim.WORLD_BUILDER_CORPS))
        self.assertIn(after["weather"], world_sim.WEATHER_MODES)
        self.assertEqual(after["city_hour"], 17.5)

    def test_the_one_time_world_changes_do_not_run_again(self):
        world, _item = self.a_world_in_use()
        world["cars"][0]["x"] = 123.0                               # the zoning change would put the cars back
        after = self.restart(world)
        self.assertEqual((after["zoning_version"], after["mission_schema_version"]),
                         (world["zoning_version"], world["mission_schema_version"]))
        self.assertEqual(after["cars"][0]["x"], 123.0)


if __name__ == "__main__":
    unittest.main()
