"""Where the things of the street stand (cbm/world_sim.py, PROP_RULES): nothing the town is given stands on a
carriageway, each kind keeps its own place by the kerb or behind the pavement and is turned to the road, and what
stood wrongly before is put right."""
import math
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import earth_stream, megaworld_storage, world_sim  # noqa: E402

MIA = (25.7650, -80.1918)
ROOT = Path(__file__).resolve().parent.parent


class StreetThings(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        tmp = Path(self.td.name)
        for p in (mock.patch.object(megaworld_storage, "WORLD_PACKS_DIR", tmp / "none"),
                  mock.patch.object(megaworld_storage, "mark_dirty", lambda *a, **k: None),
                  mock.patch.object(earth_stream, "CHUNKS_DIR", tmp / "chunks"),
                  mock.patch.object(earth_stream, "TILES_DIR", tmp / "tiles"),
                  mock.patch.object(earth_stream, "ENRICH_FILE", tmp / "enrich.json")):
            p.start()
            self.addCleanup(p.stop)
        earth_stream._enrich_loaded = False
        earth_stream._enrichments = {"chunks": {}, "queue": []}
        self.world = {"geo_anchor": {"origin_lat": MIA[0], "origin_lon": MIA[1], "city": "Miami, FL", "sector_id": "us-miami"},
                      "buildings": [], "city_props": []}
        self.pets = {}
        world_sim.ensure_sim_state(self.world, self.pets, [{"name": n} for n in ("Atlas", "Nova", "Koda", "Vega")])
        self.world["city_props"] = []

    def waves(self, n, jobs=32):
        res = None
        for i in range(n):
            res = world_sim.run_parallel_world_build_wave(self.world, self.pets, idle_leads=["Atlas", "Nova", "Koda", "Vega"],
                                                          seed=700 + i, actions_per_wave=jobs)
        return res

    def roads_about(self, x, z):
        return [r for c in world_sim._chunks_about(self.world, x, z) for r in (c.get("roads") or [])]

    def from_the_edge(self, x, z):
        """-> (metres from the edge of the nearest carriageway: negative is on it, the point on its middle line)."""
        best = (1e9, (x, z))
        for rd in self.roads_about(x, z):
            half = float(rd.get("width_m") or 9.0) / 2.0
            for (ax, az), (bx, bz) in zip(rd["points"], rd["points"][1:]):
                ax, az, bx, bz = float(ax), float(az), float(bx), float(bz)
                seg2 = (bx - ax) ** 2 + (bz - az) ** 2 or 1.0
                t = max(0.0, min(1.0, ((x - ax) * (bx - ax) + (z - az) * (bz - az)) / seg2))
                px, pz = ax + (bx - ax) * t, az + (bz - az) * t
                if math.hypot(x - px, z - pz) - half < best[0]:
                    best = (math.hypot(x - px, z - pz) - half, (px, pz))
        return best

    def a_road_middle(self):
        """-> a point on the middle line of a street, well away from its ends, and the way the street runs."""
        chunk = earth_stream.stream_chunk(self.world, ix=0, iz=0, live_osm=False)
        for rd in chunk["roads"]:
            for (ax, az), (bx, bz) in zip(rd["points"], rd["points"][1:]):
                seg = math.hypot(bx - ax, bz - az)
                if seg >= 80.0 and str(rd.get("highway")) in world_sim.PAVED_ROADS:
                    return ((ax + bx) / 2.0, (az + bz) / 2.0), ((bx - ax) / seg, (bz - az) / seg), rd
        self.fail("the made-up town has no long street")

    def faces(self, prop, local):
        """-> how much nearer the road a step of 1 m along one of the prop's own axes ("x" or "z") takes it."""
        turn = math.radians(prop["heading_deg"])
        dx, dz = (math.cos(turn), -math.sin(turn)) if local == "x" else (math.sin(turn), math.cos(turn))
        _, (px, pz) = self.from_the_edge(prop["x"], prop["z"])
        return math.hypot(prop["x"] - px, prop["z"] - pz) - math.hypot(prop["x"] + dx - px, prop["z"] + dz - pz)

    def test_what_the_builders_put_up_stands_by_its_rule_and_never_on_a_road(self):
        self.waves(12)
        props = self.world["city_props"]
        kinds = {p["kind"] for p in props}
        self.assertGreaterEqual(len(props), 40)
        self.assertTrue({"fire_hydrant", "street_bench", "solar_streetlight", "neon_arch", "park_gazebo", "bus_shelter"} <= kinds, kinds)
        for p in props:
            self.assertEqual(world_sim.prop_misplaced(self.world, p), "", p)
            self.assertIs(p.get("stood"), True, p)
            if p["kind"] == "osm_building":
                continue
            rule = world_sim.PROP_RULES[p["kind"]]
            edge, _ = self.from_the_edge(p["x"], p["z"])
            self.assertAlmostEqual(edge, rule["gap"] + rule["deep"] / 2.0, delta=0.05, msg=p)     # the place its kind has
            self.assertGreater(self.faces(p, "x" if rule["turn"] == "arm" else "z"), 0.95, p)     # turned to the road
        for kind, rule in world_sim.PROP_RULES.items():
            same = [p for p in props if p["kind"] == kind]
            self.assertLessEqual(len(same), rule["most"] or 10 ** 6, kind)
            for i, a in enumerate(same):
                for b in same[i + 1:]:
                    self.assertGreaterEqual(math.hypot(a["x"] - b["x"], a["z"] - b["z"]), rule["apart"], kind)
        self.assertLessEqual(len([p for p in props if p["kind"] == "neon_arch"]), 6)
        self.assertFalse([p for p in props if p["kind"] == "neon_arch" and "Pavilion" in p["label"]])   # a pavilion is a pavilion

    def test_the_kerb_things_are_on_the_pavement_and_the_rest_behind_it(self):
        pavement = 1.8                                                              # web/world.js, ROAD_VERGE_M
        self.assertEqual(float(re.search(r"const ROAD_VERGE_M = ([\d.]+);", (ROOT / "web" / "world.js").read_text(encoding="utf-8")).group(1)), pavement)
        for kind in ("fire_hydrant", "solar_streetlight", "crosswalk_signal", "utility_pole", "mailbox_usps"):
            rule = world_sim.PROP_RULES[kind]
            self.assertLess(rule["gap"] + rule["deep"], pavement * 0.75, kind)      # at the kerb, room to walk behind
        for kind in ("street_bench", "bus_shelter", "charging_station", "holo_billboard", "neon_arch", "park_gazebo"):
            self.assertGreaterEqual(world_sim.PROP_RULES[kind]["gap"], pavement, kind)   # the pavement is left clear
        for kind, _ in world_sim.BUILDER_PROPS:
            self.assertIn(kind, world_sim.ASSET_CATALOG)                            # (an unknown kind came out as an arch)

    def test_a_thing_asked_for_on_a_road_goes_to_the_nearest_proper_place_and_one_clear_of_it_stays(self):
        (mx, mz), (ux, uz), rd = self.a_road_middle()
        half = float(rd["width_m"]) / 2.0
        for kind in ("fire_hydrant", "street_bench", "neon_arch", "crosswalk_signal"):
            p = world_sim.spawn_city_prop(self.world, kind=kind, x=mx - uz * 0.5, z=mz + ux * 0.5)   # just right of the middle line
            self.assertEqual(world_sim.prop_misplaced(self.world, p), "", kind)
            self.assertLess(math.hypot(p["x"] - mx, p["z"] - mz), half + 40.0, kind)
            self.assertGreater((p["x"] - mx) * -uz + (p["z"] - mz) * ux, half, kind)                  # on the side it was nearer
            self.assertEqual((p["lat"], p["lon"]), world_sim.xz_to_latlon(p["x"], p["z"], MIA[0], MIA[1]))
        # 30 m off the road, in the open: it is left where it was asked for, turned as it was asked
        ox, oz = mx - uz * (half + 30.0), mz + ux * (half + 30.0)
        free = {"kind": "sculpture", "x": ox, "z": oz}
        if not world_sim.prop_misplaced(self.world, free):
            p = world_sim.spawn_city_prop(self.world, kind="sculpture", x=ox, z=oz, heading_deg=30.0)
            self.assertEqual((p["x"], p["z"], p["heading_deg"]), (round(ox, 2), round(oz, 2), 30.0))
            self.assertIsNone(p.get("stood"))
        # a gantry spans the road it is built over, and "" leaves anything exactly where it was put
        g = world_sim.spawn_city_prop(self.world, kind="highway_gantry", x=mx, z=mz)
        self.assertEqual((g["x"], g["z"]), (round(mx, 2), round(mz, 2)))
        raw = world_sim.spawn_city_prop(self.world, kind="street_bench", x=mx, z=mz, settle="")
        self.assertEqual((raw["x"], raw["z"]), (round(mx, 2), round(mz, 2)))
        self.assertEqual(world_sim.prop_misplaced(self.world, raw), "road")

    def test_what_stood_wrongly_before_is_put_right(self):
        (mx, mz), (ux, uz), rd = self.a_road_middle()
        old = []
        for n in range(30):                                     # as the builders left them: on a ring, some on a road
            ang, rad = n * 0.7, 34.0 + (n % 7) * 24.0
            kind, label = world_sim.BUILDER_PROPS[n % len(world_sim.BUILDER_PROPS)]
            if kind in ("park_gazebo", "osm_building"):
                kind = "neon_arch"                              # (the pavilions came out as arches)
            old.append({"id": f"prp-old{n}", "kind": kind, "label": label, "emoji": "🌈", "color": "#f472b6",
                        "x": round(math.cos(ang) * rad, 1), "z": round(math.sin(ang) * rad, 1), "heading_deg": 0.0})
        on_road = [{"id": f"prp-road{n}", "kind": "neon_arch", "label": "District Gateway Light Arch",
                    "x": round(mx + ux * (n - 5) * 3.0, 1), "z": round(mz + uz * (n - 5) * 3.0, 1), "heading_deg": 0.0} for n in range(10)]
        mine = {"id": "prp-mine", "kind": "sculpture", "label": "My Sculpture", "x": round(mx, 1), "z": round(mz, 1), "heading_deg": 0.0}
        dock = {"id": "itm-dock", "kind": "custom_item_pack", "label": "solar drone dock", "stood": True, "parts": [{"shape": "box"}],
                "width_m": 2.0, "depth_m": 2.0, "x": round(mx, 1), "z": round(mz, 1)}     # stood, and then the roads changed
        self.world["city_props"] = old + on_road + [mine, dock]
        self.assertGreater(len([p for p in self.world["city_props"] if world_sim.prop_misplaced(self.world, p)]), 12)
        notes = []
        for n in range(4):
            notes += world_sim.tidy_city_props(self.world, seed=n, most=24)
        props = self.world["city_props"]
        self.assertEqual([p for p in props if world_sim.prop_misplaced(self.world, p)], [])
        self.assertTrue(any("moved off the road" in n for n in notes), notes[:5])
        arches = [p for p in props if p["kind"] == "neon_arch"]
        self.assertLessEqual(len(arches), world_sim.PROP_RULES["neon_arch"]["most"])
        self.assertTrue([p for p in props if p["kind"] == "park_gazebo" and "Pavilion" in p["label"]])
        self.assertFalse([p for p in arches if "Pavilion" in p["label"]])
        ids = {p["id"] for p in props}
        self.assertTrue({"prp-mine", "itm-dock"} <= ids)                            # a person's thing is moved, never taken away
        self.assertEqual(world_sim.tidy_city_props(self.world, seed=9), [])         # and then there is nothing left to do

    def test_the_viewer_turns_every_kind_as_it_was_stood(self):
        src = (ROOT / "web" / "world.js").read_text(encoding="utf-8")
        body = src[src.index("function buildCityPropMesh(p)"):src.index("const CITY_PROP_SOLID")]
        self.assertEqual(body.count("g.rotation.y = (Number(p.heading_deg)"), 1)
        self.assertLess(body.rindex("TorusKnotGeometry"), body.index("g.rotation.y = (Number(p.heading_deg)"))   # after every kind
        self.assertIn("k === 'park_gazebo'", body)
        self.assertIn("cityPropSolids(p).forEach", src)


if __name__ == "__main__":
    unittest.main()
