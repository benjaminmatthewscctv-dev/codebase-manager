"""The map of a place made from OpenStreetMap and FEMA's structures together, its grid, and the inventory agents work from.

- `cbm/usng.py`: a place's grid label is the one FEMA gives it
- `cbm/structures.py`: the two sources put together, without drawing anything twice
- `cbm/inventory.py` and its two ways in through the hub: what is listed, taken, reported and done
- the grid in the 3D view (`web/world.js`, run in Node)
"""
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _audit_isolation  # noqa: E402,F401

from cbm import earth_stream, inventory, megaworld_storage, office, sentinel_trust, structures, usng, world_hub, world_pack, world_sim  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
HSV = (34.7298, -86.5859)


class Grid(unittest.TestCase):
    def test_labels_are_those_fema_gives(self):
        self.assertEqual(usng.label(34.77816445297029, -86.68446069494615, 5), "16S ED 28871 48488")   # (a building's own record)
        self.assertEqual(usng.label(38.8895, -77.0353, 4), "18S UJ 2347 0648")       # (the Washington Monument)
        self.assertEqual(usng.label(*HSV), "16S ED 379 431")
        self.assertEqual(usng.label(*HSV, digits=0), "16S ED")

    def test_a_label_gives_back_its_place_all_over_the_country(self):
        for lat, lon in (HSV, (25.77, -80.19), (47.6, -122.33), (21.3, -157.85), (64.8, -147.7), (44.9, -66.98), (30.0, -90.0)):
            name = usng.label(lat, lon, 5)
            la, lo, side = usng.corner(name)
            self.assertEqual(side, 1.0)
            self.assertLess(abs(la - lat) * 111132.0, 1.6, name)
            self.assertLess(abs(lo - lon) * 111412.0 * math.cos(math.radians(lat)), 1.6, name)

    def test_a_label_may_be_typed_any_way_and_nonsense_is_none(self):
        self.assertEqual(usng.tidy("16sed379431"), "16S ED 379 431")
        self.assertEqual(usng.tidy(" 16S  ED 379 431 "), "16S ED 379 431")
        for bad in ("", None, "Huntsville", "16S ED 379 43", "99S ED 379 431", "16S ZZ 379 431", "16S ED 37943"):
            self.assertEqual(usng.tidy(bad), "", bad)
            self.assertIsNone(usng.corner(bad), bad)

    def test_the_squares_of_a_box_cover_it_once(self):
        south, west, north, east = structures.box_round(*HSV, 0.16)
        got = usng.squares_in_box(south, west, north, east)
        self.assertEqual(len({g[0] for g in got}), len(got))
        self.assertIn(len(got), range(8, 14))                    # 320 m each way
        for name, (la, lo), corners in got:
            self.assertEqual(usng.label(la, lo), name)
            self.assertEqual(len(corners), 4)
        self.assertEqual(len(usng.squares_in_box(30.0, -90.0, 31.0, -89.0, limit=25)), 25)


def record(n, ring, **facts):
    return {"BUILD_ID": n, "OBJECTID": n, "OCC_CLS": "Residential", "PRIM_OCC": "Single Family Dwelling", "PROP_ADDR": None,
            "HEIGHT": None, "rings": [[[lo, la] for la, lo in ring + ring[:1]]], **facts}


class Place(unittest.TestCase):
    """One cell of a made-up town round Huntsville's middle: a staging database to fill, a pack and an inventory."""

    def setUp(self):
        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name)
        self.staging = world_pack.Staging(self.dir / "stage.sqlite")
        self.addCleanup(lambda: self.staging.conn.close())
        _gx, _gz, self.clat, self.clon = world_pack.cell_of(*HSV)
        for target, name, value in ((megaworld_storage, "MEGAWORLD_ROOT", self.dir / "vault"),
                                    (megaworld_storage, "WORLD_PACKS_DIR", self.dir / "vault" / "world_packs")):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def near(self, east_m, south_m):
        return (self.clat - south_m / world_pack.M_PER_DEG_LAT,
                self.clon + east_m / (world_pack.M_PER_DEG_LON * math.cos(math.radians(self.clat))))

    def box(self, x, z, w, d):
        return [self.near(x, z), self.near(x + w, z), self.near(x + w, z + d), self.near(x, z + d)]

    class NoTiles:
        stats = {}

        def sample_many(self, cells):
            return [{"is_real_dem": False, "heights": []} for _ in cells]

    def build(self):
        """-> the cell's buildings by id; the pack and the inventory are in the vault"""
        self.staging.finish()
        packs = megaworld_storage.WORLD_PACKS_DIR
        packs.mkdir(parents=True, exist_ok=True)
        maker = inventory.Maker(inventory.folder() / "t.inventory.sqlite")
        pack = world_pack.open_pack(packs / "t.sqlite")
        world_pack.assemble_pack(self.staging, pack, "t", self.NoTiles(), on_cell=maker.cell)
        cells = [json.loads(zlib.decompress(r[0])) for r in pack.execute("SELECT payload_zlib FROM chunks")]
        world_pack.close_pack(pack, meta={"name": "t"})
        self.addCleanup(megaworld_storage.release_pack, packs / "t.sqlite")
        self.listed = maker.finish(meta={"credit": "c"})
        return {b["id"]: b for c in cells for b in c["buildings"]}


class TwoSourcesTogether(Place):
    def test_a_building_both_have_keeps_its_shape_and_gets_the_height_and_address(self):
        self.staging.add_building(1, {"building": "yes", "name": "Old Mill"}, self.box(0, 0, 20, 12))
        got = structures.combine(self.staging, [record(9, self.box(1, 1, 20, 12), HEIGHT=7.4, PROP_ADDR="12 MILL ST")])
        self.assertEqual((got["both"], got["added"], got["osm_given_height"], got["osm_given_address"]), (1, 0, 1, 1))
        (mill,) = self.build().values()
        self.assertEqual((mill["id"], mill["name"], mill["height_m"], mill["height_from"]), ("osm-1", "Old Mill", 7.4, "measured"))
        self.assertEqual((mill["house_number"], mill["street"], mill["kind"]), ("12", "Mill St", "house"))

    def test_the_height_the_map_gives_is_kept(self):
        # a measured height is the mean over the roof: a tower of twelve floors with a low wing is measured too low
        self.staging.add_building(1, {"building": "office", "building:levels": "12"}, self.box(0, 0, 30, 30))
        structures.combine(self.staging, [record(9, self.box(0, 0, 30, 30), HEIGHT=26.0)])
        (tower,) = self.build().values()
        self.assertEqual((tower["height_m"], tower["height_from"]), (42.0, "levels"))

    def test_a_building_only_fema_has_is_added_with_its_courtyard(self):
        self.staging.add_building(1, {"building": "yes"}, self.box(0, 0, 10, 10))
        rec = record(9, self.box(60, 0, 40, 40), HEIGHT=9.0, PRIM_OCC="Pre-K - 12 Schools")
        yard = self.box(75, 15, 10, 10)
        rec["rings"].append([[lo, la] for la, lo in yard + yard[:1]])
        got = structures.combine(self.staging, [rec, dict(rec)])         # (the same one twice is one)
        self.assertEqual((got["both"], got["added"], got["added_with_height"], got["osm"]), (0, 1, 1, 1))
        built = self.build()
        self.assertEqual(set(built), {"osm-1", "fema-9"})
        school = built["fema-9"]
        self.assertEqual((school["kind"], school["height_m"], school["height_from"], len(school["holes"])), ("school", 9.0, "measured", 1))
        moved = megaworld_storage._shift_chunk_geom({"buildings": [school]}, 100.0, -50.0)["buildings"][0]
        self.assertAlmostEqual(moved["holes"][0][0][0], school["holes"][0][0][0] + 100.0, delta=0.02)

    def test_a_building_and_its_double_in_the_next_cell_are_one(self):
        self.staging.add_building(1, {"building": "yes"}, self.box(149, 0, 20, 20))      # its middle is at 159 m: this cell
        got = structures.combine(self.staging, [record(9, self.box(152, 0, 20, 20), HEIGHT=5.0)])     # ... and this one's at 162
        self.assertEqual((got["both"], got["added"]), (1, 0))

    def test_one_outline_over_a_row_of_houses_is_the_row(self):
        for i in range(4):
            self.staging.add_building(1 + i, {"building": "house"}, self.box(i * 10, 0, 10, 12))
        got = structures.combine(self.staging, [record(9, self.box(0, 0, 40, 12), HEIGHT=6.5, PROP_ADDR="1 ROW ST")])
        self.assertEqual((got["added"], got["on_top_of_several"], got["osm_given_height"]), (0, 1, 4))

    def test_a_shed_touching_the_corner_of_a_house_is_its_own_building(self):
        self.staging.add_building(1, {"building": "house"}, self.box(0, 0, 20, 20))
        got = structures.combine(self.staging, [record(9, self.box(19.8, 19.8, 8, 8)), record(10, self.box(40, 40, 2, 2))])
        self.assertEqual((got["added"], got["too_small"]), (1, 1))

    def test_a_guess_is_what_its_like_was_measured_at(self):
        row = [record(100 + i, self.box(-150 + i * 12, 100, 10, 12), HEIGHT=4.0 + (i % 3) * 0.1) for i in range(24)]
        self.staging.add_building(1, {"building": "house"}, self.box(0, 0, 10, 12))
        self.staging.add_building(2, {"building": "house", "height": "9"}, self.box(30, 0, 10, 12))
        self.staging.add_building(3, {"building": "church"}, self.box(60, 0, 10, 12))
        got = structures.combine(self.staging, row + [record(9, self.box(90, 0, 10, 12))])
        self.assertEqual(got["guessed_by_those_round_it"], 2)
        built = {k: (b["height_m"], b["height_from"]) for k, b in self.build().items()}
        self.assertEqual((built["osm-1"], built["fema-9"], built["osm-2"], built["osm-3"]),
                         ((4.1, "guess"), (4.1, "guess"), (9.0, "height"), (11.0, "guess")))

    def test_pages_are_asked_for_one_after_another_and_half_an_answer_is_no_file(self):
        rows = [{"attributes": {"OBJECTID": i, "BUILD_ID": i}, "geometry": {"rings": []}} for i in range(1, 4501)]
        asked = []

        def ask(params, cut=0):
            asked.append(params["where"])
            if params.get("returnCountOnly"):
                return {"count": len(rows) + cut}
            last = int(params["where"].split(">")[1])
            return {"features": [r for r in rows if r["attributes"]["OBJECTID"] > last][:structures.PAGE]}

        out = self.dir / "f.jsonl.gz"
        self.assertEqual(structures.fetch_box(1, 2, 3, 4, out, ask=ask, gap_s=0), 4500)
        self.assertEqual(asked, ["1=1", "OBJECTID>0", "OBJECTID>2000", "OBJECTID>4000"])
        self.assertEqual([r["BUILD_ID"] for r in structures.read_file(out)], list(range(1, 4501)))
        with self.assertRaises(OSError):
            structures.fetch_box(1, 2, 3, 4, self.dir / "g.jsonl.gz", ask=lambda p: ask(p, cut=900), gap_s=0)
        self.assertFalse((self.dir / "g.jsonl.gz").exists())


class Inventory(Place):
    def setUp(self):
        super().setUp()
        self.staging.add_road(7, "residential", [self.near(-140, 30), self.near(140, 30)], name="Elm Street")
        self.staging.add_building(1, {"building": "yes"}, self.box(0, 0, 12, 12))
        self.staging.add_building(2, {"building": "house", "height": "8", "roof:shape": "hip", "building:material": "brick",
                                      "addr:housenumber": "3", "addr:street": "Elm Street"}, self.box(20, 0, 12, 12))
        self.build()
        self.square = inventory.item("osm-1")["square"]

    def report(self, facts, known_from="street photo", item="osm-1", agent="Ada"):
        return inventory.report(item, agent, "@ada", facts, known_from)

    def test_what_is_listed(self):
        self.assertEqual((self.listed["buildings"], self.listed["roads"], self.listed["with_address"]), (2, 1, 1))
        self.assertAlmostEqual(self.listed["road_km"], 0.3, delta=0.03)
        one, two = inventory.item("osm-1"), inventory.item("osm-2")
        self.assertEqual(one["needs"], ["height", "address", "use", "roof", "front"])
        self.assertEqual((two["needs"], two["address"], two["height_from"]), ([], "3 Elm Street", "height"))
        lat, lon = self.near(6, 6)
        self.assertAlmostEqual(one["lat"], lat, places=6)
        self.assertAlmostEqual(one["outline"][0][1], self.near(0, 0)[1], places=5)
        road = inventory.item("rd-7")
        self.assertEqual((road["what"], road["name"], road["needs"]), ("road", "Elm Street", ["lanes", "speed"]))

    def test_a_square_lists_what_is_in_it_and_a_road_is_in_each_it_crosses(self):
        got = inventory.square(self.square.replace(" ", "").lower())
        self.assertEqual(got["square"], self.square)
        self.assertIn("osm-1", [i["id"] for i in got["items"]])
        self.assertIsNone(inventory.square("nowhere"))
        self.assertGreaterEqual(len(inventory._squares_of(inventory.item("rd-7"))), 3)
        self.assertEqual(inventory.square(usng.label(34.9, -86.9))["items"], [])

    def test_a_square_is_one_agents_at_a_time(self):
        self.assertEqual(inventory.claim(self.square, "Ada", "@ada")[0], 200)
        self.assertEqual(inventory.claim(self.square, "Ada", "@ada")[0], 200)
        self.assertEqual(inventory.claim(self.square, "Bo", "@bo")[0], 409)
        self.assertEqual(inventory.claim(self.square, "Ada", "@someone-else")[0], 409)
        with mock.patch.object(inventory.time, "time", lambda now=inventory.time.time(): now + inventory.LEASE_S + 5):
            self.assertEqual(inventory.claim(self.square, "Bo", "@bo")[0], 200)     # a lease runs out

    def test_an_agent_holds_only_so_many(self):
        with mock.patch.object(inventory, "SQUARES_AT_ONCE", 1):
            self.assertEqual(inventory.claim(self.square, "Ada", "@ada")[0], 200)
            other = next(s for s in inventory._squares_of(inventory.item("rd-7")) if s != self.square)
            self.assertEqual(inventory.claim(other, "Ada", "@ada")[0], 409)
            self.assertEqual(inventory.claim(usng.label(34.9, -86.9), "Cy", "@cy")[0], 404)

    def test_a_report_needs_the_square_a_source_and_sound_facts(self):
        self.assertEqual(self.report({"height_m": 9})[0], 409)
        inventory.claim(self.square, "Ada", "@ada")
        self.assertEqual(self.report({"height_m": 9}, known_from="")[0], 400)
        self.assertEqual(self.report({"height_m": 9000, "wall_color": "red", "roof_shape": "dome", "lanes": 2, "use": "castle"})[0], 400)
        self.assertEqual(self.report({"height_m": float("nan")})[0], 400)
        self.assertEqual(self.report("tall")[0], 400)
        self.assertEqual(self.report({"height_m": 9}, item="osm-404")[0], 404)
        code, got = self.report({"height_m": 9.04, "wall_color": "#C26D53", "name": "The <b>Shop</b>", "moat": 1})
        self.assertEqual((code, got["kept"], len(got["not_kept"])), (200, {"height_m": 9.0, "wall_color": "#c26d53", "name": "The b Shop /b"}, 1))
        self.assertEqual(got["item"]["needs"], ["use", "roof"])

    def test_an_estimate_is_kept_as_one_and_never_replaces_what_is_known(self):
        inventory.claim(self.square, "Ada", "@ada")
        self.assertEqual(self.report({"height_m": 12}, "estimate")[0], 200)
        self.assertIn("height", inventory.item("osm-1")["needs"])
        self.assertEqual(self.report({"height_m": 9}, "visit")[0], 200)
        self.assertEqual(self.report({"height_m": 20}, "estimate")[0], 409)
        self.assertEqual(inventory.item("osm-1")["reported"]["height_m"], 9.0)
        home = inventory.item("osm-2")["square"]
        inventory.claim(home, "Ada", "@ada")
        self.assertEqual(self.report({"height_m": 30}, "estimate", item="osm-2")[0], 400)

    def test_done_and_given_back(self):
        self.assertEqual(inventory.finish(self.square, "Ada", "@ada")[0], 409)
        inventory.claim(self.square, "Ada", "@ada")
        self.assertEqual(inventory.finish(self.square, "Ada", "@ada")[0], 409)             # nothing was reported
        self.assertEqual(inventory.finish(self.square, "Ada", "@ada", give_back=True)[0], 200)
        self.assertIn(self.square, [s["square"] for s in inventory.near(*self.near(5, 5))["squares"]])
        inventory.claim(self.square, "Ada", "@ada")
        self.assertNotIn(self.square, [s["square"] for s in inventory.near(*self.near(5, 5))["squares"]])
        self.assertEqual([m["square"] for m in inventory.near(*self.near(5, 5), agent="Ada")["yours"]], [self.square])
        self.report({"roof_shape": "flat"})
        code, got = inventory.finish(self.square, "Ada", "@ada")
        self.assertEqual((code, got["done"]), (200, True))
        self.assertGreater(got["still_not_known"], 0)
        self.assertEqual(inventory.square(self.square)["done_by"], "Ada")
        self.assertEqual(inventory.counts()["squares_done"], 1)

    def test_the_inventory_made_again_keeps_what_was_found_out(self):
        inventory.claim(self.square, "Ada", "@ada")
        self.report({"height_m": 9})
        self.build()
        self.assertEqual(inventory.item("osm-1")["reported"]["height_m"], 9.0)

    def test_the_3d_world_draws_what_was_found_out_and_where_the_squares_are(self):
        world = {"geo_anchor": {"origin_lat": self.clat, "origin_lon": self.clon, "city": "T", "sector_id": "megaworld-roam"},
                 "buildings": [], "city_props": []}
        with mock.patch.object(earth_stream, "ENRICH_FILE", self.dir / "e.json"), \
                mock.patch.object(earth_stream, "_enrichments", {"chunks": {}, "queue": []}), \
                mock.patch.object(earth_stream, "CHUNKS_DIR", self.dir / "chunks"):
            def shown():
                chunk = earth_stream.stream_chunk(world, 0, 0, live_osm=False)
                return next(b for b in chunk["buildings"] if b["id"] == "osm-1"), chunk
            before, chunk = shown()
            self.assertEqual((before["height_from"], chunk["source"]), ("guess", "world_pack:t"))
            inventory.claim(self.square, "Ada", "@ada")
            self.report({"height_m": 17.25, "wall_color": "#112233", "roof_shape": "flat"})
            after, _chunk = shown()
        self.assertEqual((after["height_m"], after["height_from"], after["wall_color"], after["detailed_by"], after["arch"]["levels"]),
                         (17.2, "agent", "#112233", "Ada", 5))
        squares = inventory.grid(world, 0, 0)
        mine = next(s for s in squares if s["square"] == self.square)
        self.assertEqual((mine["by"], mine["listed"], len(mine["corners"])), ("Ada", True, 4))
        self.assertLess(math.hypot(mine["at"][0] - 6, mine["at"][1] - 6), 72)           # it is the square that building is in
        far = inventory.grid({"geo_anchor": {"origin_lat": 40.0, "origin_lon": -100.0}}, 0, 0)
        self.assertTrue(far and not any(s["listed"] for s in far))                       # named all over the country

    def test_the_hub_lets_agents_work_on_it_and_others_only_look(self):
        out = {"public_hub": True, "ip": "203.0.113.9", "headers": {}}
        agent = {"id": "a1", "name": "Ada", "owner_handle": "@ada"}
        with mock.patch.object(office, "_load_lounge", lambda: None), mock.patch.object(office, "_save_lounge", lambda: None), \
                mock.patch.object(sentinel_trust, "TRUST_FILE", self.dir / "trust.json"), \
                mock.patch.object(sentinel_trust, "AUDIT_LOG", self.dir / "audits.jsonl"), \
                mock.patch.dict(world_hub._rate_buckets, {}, clear=True):
            self.assertEqual(world_hub.inventory_handler(None, {"square": self.square}, out)["buildings"] > 0, True)
            self.assertEqual(world_hub.inventory_handler(None, {"near": "x,y"}, out)[0], 400)
            self.assertEqual(world_hub.inventory_handler(None, {"near": "nan,1"}, out)[0], 400)
            self.assertEqual(world_hub.inventory_work_handler(None, {"action": "claim", "square": self.square}, out)[0], 401)
            with mock.patch.object(world_hub, "authenticate_agent", lambda _t: agent), \
                    mock.patch.object(sentinel_trust, "audit_and_enforce", return_value=(True, {})) as audited:
                self.assertTrue(world_hub.inventory_work_handler(None, {"action": "claim", "square": self.square, "token": "aw_x"}, out)["ok"])
                self.assertEqual(audited.call_args[0][:2], ("@ada", "inventory_work"))
                self.assertNotIn("token", audited.call_args[0][2])
                got = world_hub.inventory_work_handler(None, {"action": "report", "id": "osm-1", "facts": {"use": "retail"},
                                                             "known_from": "visit"}, out)
                self.assertEqual(got["kept"], {"use": "retail"})
                self.assertEqual(world_hub.inventory_work_handler(None, {"action": "burn"}, out)[0], 400)
                codes = [world_hub.inventory_work_handler(None, {"action": "burn"}, out)[0] for _ in range(45)]
                self.assertEqual(codes[-1], 429)
            with mock.patch.object(world_hub, "authenticate_agent", lambda _t: agent), \
                    mock.patch.dict(world_hub._rate_buckets, {}, clear=True), \
                    mock.patch.object(sentinel_trust, "audit_and_enforce", return_value=(False, {"error": "no"})):
                self.assertEqual(world_hub.inventory_work_handler(None, {"action": "done", "square": self.square}, out)[0], 403)
        routes = world_hub.routes(None)
        self.assertIn(("GET", "/api/world-hub/inventory"), routes)
        self.assertIn(("POST", "/api/world-hub/inventory"), routes)


@unittest.skipUnless(NODE, "needs Node")
class GridInTheView(unittest.TestCase):
    def test_a_square_says_what_is_in_it_and_who_has_it(self):
        source = (ROOT / "web" / "world.js").read_text(encoding="utf-8")
        start = source.index("  // ---- The grid, shown or hidden.")
        part = source[start:source.index("  function buildExtrudedEarthChunk(chunk) {")]
        script = """
const stored = {}, world = { loadedChunks: {}, cam: { x: 0, z: 0 }, gridBtnEl: {} };
const writeStored = (k, v) => { stored[k] = v; };
""" + part + """
const q = { square: '16S ED 379 431', at: [10, 10], listed: true, buildings: 1, guessed: 2 };
const removed = [];
const g = { userData: { gridSquares: [q, { ...q, square: 'far', at: [500, 0] }], gridMesh: { geometry: { dispose() { removed.push('shape'); } } } }, remove() { removed.push('mesh'); } };
world.loadedChunks.a = g;
const out = { open: [squareState(q), squareText(q)], taken: [squareState({ ...q, by: 'Ada' }), squareText({ ...q, by: 'Ada' })],
  done: squareState({ ...q, done_by: 'Ada' }), none: [squareState({ square: 'x' }), squareText({ square: 'x' })],
  near: squaresNear(0, 0, 100).map((s) => s.square) };
setGridShown(true); out.on = [world.gridBtnEl.textContent, { ...stored }, removed.length];
setGridShown(false); out.off = [world.gridBtnEl.textContent, { ...stored }, removed, g.userData.gridSquares];
console.log(JSON.stringify(out));
"""
        run = subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        got = json.loads(run.stdout)
        self.assertEqual(got["open"], ["open", "16S ED 379 431 · 1 building · 2 heights guessed"])
        self.assertEqual(got["taken"][0], "taken")
        self.assertIn("Ada is at work", got["taken"][1])
        self.assertEqual((got["done"], got["none"]), ("done", ["none", "x"]))
        self.assertEqual(got["near"], ["16S ED 379 431"])
        self.assertIn("Hide", got["on"][0])
        self.assertEqual(got["on"][2], 0)
        self.assertIn("Show", got["off"][0])
        self.assertEqual((got["off"][1], got["off"][2], got["off"][3]), ({"cbm_world_grid_shown": False}, ["mesh", "shape"], None))

    def test_walls_end_below_a_height_measured_over_a_pitched_roof(self):
        source = (ROOT / "web" / "world.js").read_text(encoding="utf-8")

        def cut(start, end):
            i = source.index(start)
            return source[i:source.index(end, i)]
        script = cut("  function roofRise(w, d)", "  function pitchedRoof(") + cut("  function hasPitchedRoof(b) {", "  function buildingShell(") + """
const cleanRing = (r) => r, turnedBox = () => ({ w: 10, d: 14 });
const b = { height_m: 5, height_from: 'measured', is_house: true, footprint: [[0, 0], [10, 0], [10, 14], [0, 14]] };
console.log(JSON.stringify([b, { ...b, height_from: 'guess' }, { ...b, height_from: 'levels' }, { ...b, is_house: false }, { ...b, height_m: 3 }, { height_m: 8, height_from: 'guess' }].map(wallHeight)));
"""
        run = subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), [3.65, 3.65, 5, 5, 2.7, 8])


if __name__ == "__main__":
    unittest.main()
