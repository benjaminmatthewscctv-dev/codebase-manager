"""The item library and the tag of an object (cbm/item_library.py; web/world.js, "The tag of an object").

An object in the town carries only its kind. What the kind is, where it goes and its rules are written once, in
the library. This checks that every kind of object the town can hold has an entry, that an agent can ask for the
index, for one entry and for what stands near a place, that one of the office's own agents can ask in a turn and
reads the answer in its next, and that the 3D world shows nothing of a tag until the (i) button of an object that
has been walked right up to is pressed."""
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import dressing, earth_stream, interiors, item_library, office, world_hub, world_sim  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
WORLD_JS = ROOT / "web" / "world.js"


class TheLibrary(unittest.TestCase):
    def test_every_kind_of_object_in_the_town_has_an_entry(self):
        kinds = set(dressing.KINDS) | set(world_sim.ASSET_CATALOG) \
            | {kind for kind, _rank in earth_stream.STREET_OBJECTS.values()} \
            | {k for k in interiors.PIECE_TAGS if k in interiors.INTERIOR_CATALOG}
        self.assertEqual(sorted(k for k in kinds if not item_library.entry(k)), [])
        self.assertEqual(set(item_library.kinds()), kinds)

    def test_an_entry_says_what_the_object_is_and_where_it_goes(self):
        for kind in item_library.kinds():
            e = item_library.entry(kind)
            self.assertEqual(e["kind"], kind)
            self.assertIn(e["group"], item_library.GROUPS, kind)
            for field in ("name", "emoji", "what", "where"):
                self.assertTrue(str(e[field]).strip(), f"{kind}: {field}")
            self.assertTrue(e["what"].endswith("."), kind)
            self.assertTrue(e["where"].endswith("."), kind)
            self.assertLess(len(e["what"]) + len(e["where"]), 330, kind)     # short: it is read on a phone
            self.assertIsInstance(e["rules"], list)

    def test_furniture_is_read_from_the_rooms_own_tags(self):
        e = item_library.entry("sectional_sofa")
        self.assertEqual(e["what"], interiors.PIECE_TAGS["sectional_sofa"]["what"])
        self.assertEqual(e["rules"], interiors.tag_rules("sectional_sofa"))
        self.assertEqual(e["size_m"], [2.8, 1.9, 0.92])
        self.assertEqual(e["group"], "furniture")

    def test_a_thing_of_the_street_has_the_rules_it_is_placed_by(self):
        bench = item_library.entry("kerb_bench")
        self.assertEqual(bench["group"], "street")
        self.assertTrue(any("carriageway" in r for r in bench["rules"]))
        self.assertTrue(any("22 m" in r for r in bench["rules"]))
        self.assertTrue(any("flat" in r for r in item_library.entry("manhole")["rules"]))
        self.assertEqual(item_library.entry("roof_solar")["group"], "roof")
        self.assertEqual(item_library.entry("neon_arch")["rules"], [])
        self.assertIn("never across a road", item_library.entry("neon_arch")["where"])

    def test_other_names_lead_to_the_same_entry(self):
        self.assertEqual(item_library.entry("hydrant")["kind"], "fire_hydrant")
        self.assertEqual(item_library.entry("sofa")["kind"], "sectional_sofa")        # a quick pick of the strip
        self.assertEqual(item_library.entry("Fire Hydrant")["kind"], "fire_hydrant")
        self.assertIsNone(item_library.entry("hover_throne"))
        self.assertIsNone(item_library.entry(""))
        self.assertIsNone(item_library.entry(None))

    def test_a_word_or_two_finds_an_entry_or_says_what_it_might_be(self):
        found, maybe = item_library.find("fish tank")
        self.assertEqual((found["kind"], maybe), ("aquarium_reef", []))
        found, maybe = item_library.find("bin")
        self.assertEqual(found["kind"], "bin")                                     # the kind itself comes first
        found, maybe = item_library.find("park")
        self.assertIsNone(found)
        self.assertIn("park_bench", maybe)
        self.assertLessEqual(len(maybe), 8)
        self.assertEqual(item_library.find("zzzz"), (None, []))
        self.assertEqual(item_library.find(""), (None, []))

    def test_the_index_is_one_short_row_a_kind(self):
        idx = item_library.index()
        self.assertEqual(idx["count"], len(item_library.kinds()))
        self.assertEqual([r[0] for r in idx["items"]], item_library.kinds())
        for kind, name, group in idx["items"]:
            self.assertEqual((name, group), (item_library.entry(kind)["name"], item_library.entry(kind)["group"]))
        self.assertEqual(set(idx["groups"]), set(item_library.GROUPS))
        text = json.dumps(idx)
        self.assertLess(len(text), 6000)
        self.assertNotIn(interiors.PIECE_TAGS["sectional_sofa"]["what"], text)    # the words are in the entries

    def test_an_entry_on_one_line(self):
        line = item_library.line("hydrant")
        self.assertTrue(line.startswith("Fire hydrant (fire_hydrant): "))
        self.assertIn("Where it goes: ", line)
        self.assertNotIn("\n", line)
        self.assertEqual(item_library.line("hover_throne"), "")

    def test_what_the_page_is_sent(self):
        lib = item_library.for_viewer()
        self.assertEqual(sorted(lib["items"]), item_library.kinds())
        name, emoji, tall, what, where, group, rules = lib["items"]["kerb_bench"]
        self.assertEqual((name, group), ("Pavement bench", "street"))
        self.assertGreater(tall, 0)
        self.assertTrue(what and where and emoji)
        self.assertEqual(rules, item_library.entry("kerb_bench")["rules"])
        self.assertEqual(lib["items"]["sectional_sofa"][6], [])                  # (its rules come with the room's catalogue)
        self.assertEqual(lib["alias"]["sofa"], "sectional_sofa")
        self.assertEqual(lib["alias"]["hydrant"], "fire_hydrant")
        self.assertLess(len(json.dumps(lib)), 24000)


WORLD = {
    "city_props": [
        {"id": "prp-1", "kind": "food_truck", "x": 4.0, "z": 0.0, "label": "Taco Uno"},
        {"id": "prp-2", "kind": "sculpture", "x": 30.0, "z": 0.0},
        {"id": "prp-3", "kind": "osm_building", "x": 1.0, "z": 1.0},
        {"id": "prp-4", "kind": "not_a_kind", "x": 1.0, "z": 0.0},
        {"id": "prp-5", "kind": "helipad", "x": "east", "z": 0.0},
    ],
    "interiors": {"lounge": [
        {"id": "dec-1", "kind": "sofa", "mesh_kind": "sectional_sofa", "dx": 0, "dz": 1},
        {"id": "dec-2", "kind": "espresso_bar", "dx": 2, "dz": 0},
        {"id": "dec-3", "kind": "hover_throne"},
        "not a piece",
    ]},
}
CHUNK = {
    "world_objects": [{"kind": "fire_hydrant", "x": 2.0, "z": 0.0}, {"kind": "streetlight", "x": 0.0, "z": 5.0},
                      {"kind": "bench", "x": 50.0, "z": 50.0}],
    "dressing": {"kinds": ["bollard", "kerb_bench"], "at": [[1, 1.0, 0.0, 90], [0, 0.0, 3.0, 0], [7, 0.0, 0.5, 0],
                                                           [0, 200.0, 0.0, 0]], "roof": [[0, 0.0, 0.0, 0, 9.0]]},
}


class WhatStandsNearAPlace(unittest.TestCase):
    def test_out_of_doors_nearest_first_each_thing_as_its_tag(self):
        got = item_library.tags_near(WORLD, x=0, z=0, reach_m=6, chunk=CHUNK)
        self.assertEqual(got["outdoors"], [["kerb_bench", 1.0, 0.0, 1.0], ["fire_hydrant", 2.0, 0.0, 2.0],
                                           ["bollard", 0.0, 3.0, 3.0], ["food_truck", 4.0, 0.0, 4.0],
                                           ["streetlight", 0.0, 5.0, 5.0]])
        self.assertEqual(got["room"], [])
        self.assertEqual(got["names"]["kerb_bench"], "Pavement bench")
        self.assertEqual(set(got["names"]), {r[0] for r in got["outdoors"]})

    def test_without_the_cell_only_what_the_builders_put_up(self):
        got = item_library.tags_near(WORLD, x=0, z=0, reach_m=40)
        self.assertEqual([r[0] for r in got["outdoors"]], ["food_truck", "sculpture"])

    def test_reach_and_how_many(self):
        self.assertEqual(item_library.tags_near(WORLD, x=0, z=0, reach_m=1.5, chunk=CHUNK)["outdoors"],
                         [["kerb_bench", 1.0, 0.0, 1.0]])
        self.assertEqual(len(item_library.tags_near(WORLD, x=0, z=0, reach_m=6, chunk=CHUNK, most=2)["outdoors"]), 2)
        far = item_library.tags_near(WORLD, x=0, z=0, reach_m=100000, chunk=CHUNK)
        self.assertNotIn("bench", [r[0] for r in far["outdoors"]])                 # (60 m is as far as it looks)
        self.assertEqual(item_library.tags_near(WORLD, x="east", z=0, chunk=CHUNK)["outdoors"], [])
        self.assertEqual(item_library.tags_near(None, x=0, z=0)["outdoors"], [])

    def test_a_room_gives_its_furniture(self):
        got = item_library.tags_near(WORLD, space_id="lounge")
        self.assertEqual(got["room"], [["sectional_sofa", "dec-1"], ["espresso_bar", "dec-2"]])
        self.assertEqual(got["outdoors"], [])
        self.assertEqual(item_library.tags_near(WORLD, space_id="nowhere")["room"], [])

    def test_the_kinds_an_agent_could_ask_about(self):
        self.assertEqual(item_library.kinds_near(WORLD, x=0, z=0, space_id="lounge"), ["sectional_sofa", "espresso_bar"])
        self.assertEqual(item_library.kinds_near(WORLD, x=0, z=0), ["food_truck", "sculpture"])
        self.assertEqual(item_library.kinds_near(WORLD, x=0, z=0, most=1), ["food_truck"])
        self.assertEqual(item_library.kinds_near({}, x=0, z=0), [])


class AnAgentAsks(unittest.TestCase):
    """GET /api/world-hub/items"""

    def test_the_index(self):
        r = world_hub.items_handler(None, {}, {})
        self.assertTrue(r["ok"])
        self.assertEqual(r["count"], len(item_library.kinds()))
        self.assertIn("?kind=", r["how"])

    def test_one_entry_by_kind_or_by_a_word(self):
        self.assertEqual(world_hub.items_handler(None, {"kind": "kerb_bench"}, {})["item"]["name"], "Pavement bench")
        self.assertEqual(world_hub.items_handler(None, {"kind": "hydrant"}, {})["item"]["kind"], "fire_hydrant")
        self.assertEqual(world_hub.items_handler(None, {"q": "fish tank"}, {})["item"]["kind"], "aquarium_reef")
        self.assertEqual(world_hub.items_handler(None, {"kind": "reef"}, {})["item"]["kind"], "aquarium_reef")

    def test_a_kind_the_library_does_not_hold(self):
        status, body = world_hub.items_handler(None, {"kind": "hover_throne"}, {})
        self.assertEqual(status, 404)
        self.assertFalse(body["ok"])
        self.assertIn("hover_throne", body["error"])
        status, body = world_hub.items_handler(None, {"q": "park"}, {})
        self.assertEqual(status, 404)
        self.assertIn("park_bench", body["maybe"])

    def test_what_stands_near_a_place(self):
        asked = []

        def cell(world, ix=0, iz=0, live_osm=True, delivery_mode="ultra"):
            asked.append((ix, iz, live_osm, delivery_mode))
            return CHUNK

        world = json.loads(json.dumps(WORLD))
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(office, "_lounge_path", lambda: Path(td) / "office_lounge.json"), \
                    mock.patch.object(earth_stream, "stream_chunk", cell), \
                    mock.patch.object(world_sim, "ensure_sim_state", lambda *a, **kw: None):
                office._lounge_loaded = False
                office._load_lounge()
                office._lounge["world"] = world
                near = world_hub.items_handler(None, {"x": "0", "z": "0", "reach": "2.5"}, {})
                self.assertEqual([r[0] for r in near["outdoors"]], ["kerb_bench", "fire_hydrant"])
                self.assertTrue(near["cell_read"])
                self.assertEqual(asked, [(0, 0, False, "ultra")])               # the map service is not asked
                world_hub.items_handler(None, {"x": "170", "z": "-500"}, {"public_hub": True})
                self.assertEqual(asked[-1], (1, -2, False, "fast"))
                room = world_hub.items_handler(None, {"space_id": "lounge"}, {})
                self.assertEqual([r[0] for r in room["room"]], ["sectional_sofa", "espresso_bar"])
                self.assertFalse(room["cell_read"])
                self.assertEqual(len(asked), 2)                                    # a room needs no cell
                # a cell that cannot be read: what the builders put up is still told
                with mock.patch.object(earth_stream, "stream_chunk", side_effect=RuntimeError("no cell")):
                    bare = world_hub.items_handler(None, {"x": "0", "z": "0", "reach": "10"}, {})
                self.assertEqual(([r[0] for r in bare["outdoors"]], bare["cell_read"]), (["food_truck"], False))
        office._lounge_loaded = False

    def test_the_route_is_served_and_named_to_an_agent_that_joins(self):
        self.assertIn(("GET", "/api/world-hub/items"), world_hub.routes(None))
        src = (ROOT / "cbm" / "world_hub.py").read_text(encoding="utf-8")
        self.assertIn('"/api/world-hub/items": items_handler,', src)            # the hub other agents reach
        self.assertIn("ask the item library: GET {primary_url}/api/world-hub/items", src)
        self.assertIn('"item_library": item_library.index(),', src)


class _FakeDispatch:
    def __init__(self):
        self.lock = threading.Lock()
        self.tasks = {}
        self.settings = {"level": 1}

    def _web(self):
        return False


class _App:
    cfg = {"port": 8765}


class AnOfficeAgentLooksSomethingUp(unittest.TestCase):
    def test_the_turn_can_ask_and_the_next_turn_reads_the_answer_once(self):
        prompts = []
        replies = iter([
            {"to": "Office", "say": "What is that glowing arch for, anyway?", "look_up": "neon arch"},
            {"to": "Office", "say": "So it marks the way into a district. Good to know.", "look_up": ""},
            {"to": "Office", "say": "Back to the soldering bench for me.", "look_up": "hover throne"},
        ])

        def llm(cfg, system, user_prompt, **kw):
            prompts.append((system, user_prompt))
            return next(replies)

        fake = _FakeDispatch()
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(office, "_lounge_path", lambda: Path(td) / "office_lounge.json"), \
                    mock.patch.object(office.dispatch, "get", lambda cfg: fake), \
                    mock.patch.object(office.persona, "get", side_effect=RuntimeError("no persona")), \
                    mock.patch.object(office.assign, "live", lambda: []), \
                    mock.patch.object(office, "_call_lounge_llm", side_effect=llm):
                office._lounge_loaded = False
                office._lounge.update(enabled=True, tomagyattchi=False, free_will=True, turn=0, pending_query="",
                                      pending_topic="", messages=[], ideas=[], pets=office._default_pets())
                w = office._lounge.setdefault("world", office._default_world())
                w["city_props"] = [{"id": "prp-1", "kind": "neon_arch", "x": 3.0, "z": 0.0}]
                w.setdefault("agents", {})["Atlas"] = {"x": 0.0, "z": 0.0, "location": "street"}

                r1 = office.step_lounge(_App, force=True, target_agent="Atlas")
                self.assertTrue(r1["ok"])
                self.assertEqual(r1["message"].get("looked_up"), "neon_arch")
                note = office._lounge["pets"]["Atlas"]["item_note"]
                self.assertEqual(note["kind"], "neon_arch")
                self.assertEqual(note["line"], item_library.line("neon_arch"))
                self.assertNotIn("From the item library", prompts[0][1])
                self.assertIn('"look_up"', prompts[0][0])                         # the turn is told it may ask

                r2 = office.step_lounge(_App, force=True, target_agent="Atlas")
                self.assertTrue(r2["ok"])
                self.assertIn("From the item library, as you asked: Neon archway (neon_arch): ", prompts[1][1])
                self.assertNotIn("item_note", office._lounge["pets"]["Atlas"])    # read once
                self.assertNotIn("looked_up", r2["message"])

                r3 = office.step_lounge(_App, force=True, target_agent="Atlas")
                self.assertTrue(r3["ok"])
                self.assertNotIn("From the item library", prompts[2][1])
                self.assertNotIn("item_note", office._lounge["pets"]["Atlas"])    # the library has no such thing
        office._lounge_loaded = False

    def test_the_turn_is_told_which_things_near_it_can_be_looked_up(self):
        src = (ROOT / "cbm" / "office.py").read_text(encoding="utf-8")
        self.assertIn("item_library.kinds_near(", src)
        self.assertIn("Things near you that the item library explains (name one in `look_up` to read ", src)
        self.assertIn('"item_library": item_library.for_viewer(),', src)        # and the page is sent the library


RUNNER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
const lib = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const catalog = JSON.parse(fs.readFileSync(process.argv[4], 'utf8'));
const a = src.indexOf('  // ---- The tag a piece of furniture carries');
const b = src.indexOf('  // ---- Looking round the world: the sums behind zoom, pan and tilt');
if (a < 0 || b < a) throw new Error('the tested functions were not found in world.js');
const api = new Function(src.slice(a, b) + `; return { pieceTagCard, libraryKind, objectCard, infoSpotsNear,
  infoSpotKey, infoButtonSpot, INFO_NEAR_M, INFO_AWAY_M, INFO_MOST, INFO_BUTTON_UP_M };`)();
const out = { near: api.INFO_NEAR_M, away: api.INFO_AWAY_M, most: api.INFO_MOST, up: api.INFO_BUTTON_UP_M };
out.kind = {
  own: api.libraryKind('kerb_bench', lib), alias: api.libraryKind('hydrant', lib), quick: api.libraryKind('sofa', lib),
  unknown: api.libraryKind('hover_throne', lib), empty: api.libraryKind('', lib), noLibrary: api.libraryKind('kerb_bench', null),
};
out.card = {
  street: api.objectCard({ kind: 'kerb_bench', x: 1, z: 2 }, lib, catalog),
  alias: api.objectCard({ kind: 'hydrant' }, lib, catalog),
  built: api.objectCard({ kind: 'food_truck', label: 'Taco Uno', by: 'Koda' }, lib, catalog),
  builtPlain: api.objectCard({ kind: 'food_truck', label: lib.items.food_truck[0] }, lib, catalog),
  piece: api.objectCard({ kind: 'sectional_sofa', it: { kind: 'sofa', mesh_kind: 'sectional_sofa', label: 'Reading Nook', placed_by: 'Atlas' } }, lib, catalog),
  bareKind: api.objectCard({ kind: 'sectional_sofa', it: { kind: 'sectional_sofa' } }, lib, catalog),
  unknown: api.objectCard({ kind: 'hover_throne' }, lib, catalog),
  nothing: api.objectCard(null, lib, catalog),
  noLibrary: api.objectCard({ kind: 'kerb_bench' }, null, {}),
};
const spots = [
  { kind: 'bollard', x: 2.9, z: 0 }, { kind: 'kerb_bench', x: 1, z: 0 }, { kind: 'litter_bin', x: 0, z: 2 },
  { kind: 'planter', x: 0, z: -2.5 }, { kind: 'bollard', x: 3.2, z: 0 }, { kind: 'kerb_bench', x: 1.2, z: 0.1 },
  { kind: 'drain', x: 1, z: 0.1 },
];
out.spots = {
  near: api.infoSpotsNear(spots, 0, 0, api.INFO_NEAR_M, api.INFO_MOST).map((s) => [s.kind, Math.round(s.far * 100) / 100]),
  all: api.infoSpotsNear(spots, 0, 0, api.INFO_NEAR_M, 9).map((s) => s.kind),
  none: api.infoSpotsNear(spots, 40, 40, api.INFO_NEAR_M, api.INFO_MOST),
  empty: api.infoSpotsNear(null, 0, 0, 3, 3),
  keeps: api.infoSpotsNear([{ kind: 'bench', x: 1, z: 0, it: { id: 'dec-1' } }], 0, 0, 3, 3)[0].it.id,
};
out.key = { one: api.infoSpotKey({ kind: 'bollard', x: 2.94, z: -0.06 }), same: api.infoSpotKey({ kind: 'bollard', x: 2.9, z: -0.1 }),
  other: api.infoSpotKey({ kind: 'bollard', x: 3.2, z: 0 }), none: api.infoSpotKey(null) };
out.button = {
  middle: api.infoButtonSpot(0, 0, 0.5, 400, 300, 16),
  topLeft: api.infoButtonSpot(-0.5, 0.5, 0.5, 400, 300, 16),
  behind: api.infoButtonSpot(0, 0, 1.2, 400, 300, 16),
  tooNear: api.infoButtonSpot(0, 0, -1.5, 400, 300, 16),
  offSide: api.infoButtonSpot(1.4, 0, 0.5, 400, 300, 16),
  atEdge: api.infoButtonSpot(-0.96, 0, 0.5, 400, 300, 16),
  bad: api.infoButtonSpot(NaN, 0, NaN, 400, 300, 16),
};
process.stdout.write(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TheTagInTheView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as td:
            runner, lib, cat = Path(td) / "run.js", Path(td) / "lib.json", Path(td) / "cat.json"
            runner.write_text(RUNNER, encoding="utf-8")
            lib.write_text(json.dumps(item_library.for_viewer()), encoding="utf-8")
            cat.write_text(json.dumps(interiors.INTERIOR_CATALOG), encoding="utf-8")
            done = subprocess.run([NODE, str(runner), str(WORLD_JS), str(lib), str(cat)], capture_output=True,
                                  text=True, encoding="utf-8", timeout=60)
        if done.returncode != 0:
            raise AssertionError(done.stderr[-2000:])
        cls.out = json.loads(done.stdout)

    def test_really_close(self):
        o = self.out
        self.assertEqual(o["near"], 3)                       # metres: an object's (i) button shows inside this
        self.assertGreater(o["away"], o["near"])             # an open tag outlasts a step back
        self.assertEqual(o["most"], 3)
        self.assertLessEqual(o["up"], 1.8)                   # a button is within reach of the eye, not up a lamp post

    def test_the_kind_an_object_is_filed_under(self):
        self.assertEqual(self.out["kind"], {"own": "kerb_bench", "alias": "fire_hydrant", "quick": "sectional_sofa",
                                            "unknown": "", "empty": "", "noLibrary": ""})

    def test_the_tag_of_a_thing_of_the_street(self):
        card = self.out["card"]["street"]
        e = item_library.entry("kerb_bench")
        self.assertEqual(card["kind"], "kerb_bench")
        self.assertEqual(card["title"], f"{e['emoji']} {e['name']}")
        self.assertEqual((card["what"], card["where"], card["rules"]), (e["what"], e["where"], e["rules"]))
        self.assertEqual((card["name"], card["by"]), ("", ""))
        self.assertEqual(self.out["card"]["alias"]["kind"], "fire_hydrant")

    def test_the_tag_of_a_thing_a_builder_put_up_keeps_its_own_name(self):
        card = self.out["card"]["built"]
        self.assertEqual((card["name"], card["by"], card["kind"]), ("Taco Uno", "Koda", "food_truck"))
        self.assertEqual(self.out["card"]["builtPlain"]["name"], "")

    def test_the_tag_of_a_piece_of_furniture_has_its_rules(self):
        card = self.out["card"]["piece"]
        self.assertEqual(card["kind"], "sectional_sofa")
        self.assertEqual(card["rules"], interiors.tag_rules("sectional_sofa"))
        self.assertEqual((card["name"], card["by"]), ("Reading Nook", "Atlas"))
        self.assertEqual(self.out["card"]["bareKind"]["what"], interiors.PIECE_TAGS["sectional_sofa"]["what"])

    def test_no_tag_for_what_the_library_does_not_hold(self):
        for case in ("unknown", "nothing", "noLibrary"):
            self.assertIsNone(self.out["card"][case], case)

    def test_only_the_nearest_objects_within_reach_get_a_button(self):
        s = self.out["spots"]
        self.assertEqual(s["near"], [["kerb_bench", 1], ["drain", 1], ["litter_bin", 2]])
        # the bollard 3.2 m off is out of reach; the second bench, a hand's breadth from the first, is the same button
        self.assertEqual(s["all"], ["kerb_bench", "drain", "litter_bin", "planter", "bollard"])
        self.assertEqual((s["none"], s["empty"]), ([], []))
        self.assertEqual(s["keeps"], "dec-1")

    def test_one_object_is_told_from_the_next(self):
        k = self.out["key"]
        self.assertEqual(k["one"], k["same"])
        self.assertNotEqual(k["one"], k["other"])
        self.assertEqual(k["none"], "")

    def test_where_a_button_goes_on_the_view(self):
        b = self.out["button"]
        self.assertEqual(b["middle"], [200, 150])
        self.assertEqual(b["topLeft"], [100, 75])
        for case in ("behind", "tooNear", "offSide", "atEdge", "bad"):
            self.assertIsNone(b[case], case)


class WhereTheTagIsShown(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = WORLD_JS.read_text(encoding="utf-8")

    def has(self, text):
        self.assertIn(text, self.src)

    def test_nothing_is_shown_by_walking_up_or_by_a_tap(self):
        for gone in ("tapForPieceTag", "pieceAtPointer", "tagCardPinned", "nearestPiece("):
            self.assertNotIn(gone, self.src)
        self.has("if (world.tagLookAt > 0.25) { world.tagLookAt = 0; lookForInfo(); }")
        a = self.src.index("  function lookForInfo() {")
        body = self.src[a:self.src.index("  function placeInfoButtons() {", a)]
        self.assertNotIn("showObjectTag(s", body)                # looking for buttons opens no tag
        self.assertIn("world.infoSpots = cam ? infoSpotsNear(infoSpotsHere(), cam.x, cam.z, INFO_NEAR_M, INFO_MOST) : [];", body)
        self.assertIn("> INFO_AWAY_M) showObjectTag(null);", body)   # ...and puts down one that was left behind

    def test_the_tag_is_shown_by_the_button_alone(self):
        calls = [i for i in range(len(self.src)) if self.src.startswith("showObjectTag(", i)]
        self.assertEqual(len(calls), 6)      # its own definition, close, the strip's wrapper, left behind, and the button twice
        a = self.src.index("  function pressInfo(i) {")
        body = self.src[a:self.src.index("\n  }\n", a)]
        self.assertIn("if (world.tagCardKey && world.tagCardKey === infoSpotKey(s)) showObjectTag(null);", body)
        self.assertIn("else showObjectTag(s);", body)
        self.has("onclick: (e) => { e.stopPropagation(); pressInfo(i); },")
        # the furnishing strip: its tag button asks; choosing a kind only changes a tag that is open
        self.has("decorKind.addEventListener('change', () => { if (world.tagCardFor) showPieceTag({ kind: decorKind.value }); });")

    def test_the_buttons_start_hidden_and_sit_over_the_view_without_taking_its_touches(self):
        self.has("style: 'position:absolute;left:0;top:0;display:none;align-items:center;")
        self.has("world.infoLayerEl = h('div', { style: 'position:absolute;inset:0;z-index:5;overflow:hidden;pointer-events:none' }, ...world.infoBtnEls);")
        self.has("      world.hudCanvas,\n      world.infoLayerEl,\n")
        self.has("(world.infoBtnEls || []).forEach((b) => round(b, touch ? 36 : 28, touch ? 20 : 17));")
        self.has("    renderer.render(world.scene, world.camera);\n    placeInfoButtons();\n")

    def test_no_buttons_while_driving_over_the_map_or_dressing(self):
        self.has("if (!lib || !lib.items || !world.cam || world.inCarId || world.camMode === 'explorer' || world.wardrobe) return [];")

    def test_every_kind_of_object_can_carry_a_button(self):
        a = self.src.index("  function infoSpotsHere() {")
        body = self.src[a:self.src.index("  function lookForInfo() {", a)]
        self.assertIn("(world.decorSpots || []).forEach(", body)             # furniture, in the room one is in
        self.assertIn("(world.cityProps || []).forEach(", body)              # what the builders put up
        self.assertIn("(u.tagged || []).forEach(", body)                     # street objects read from the map
        self.assertIn("q.ground.forEach(", body)                             # the dressing of a street
        self.assertNotIn("q.roof", body)                                     # (nobody walks up to a roof)
        self.has("grp.userData.tagged = (chunk.world_objects || []).filter((o) => o && o.kind && o.kind !== 'tree'")
        self.has("if (officeData.item_library && officeData.item_library.items) world.itemLibrary = officeData.item_library;")

    def test_the_view_can_be_asked_what_it_shows(self):
        self.has("tagShown: world.tagCardFor ? { kind: world.tagCardFor.kind || null, placed: world.tagCardFor.x !== null } : null,")
        self.has("info: { library: world.itemLibrary ? Object.keys(world.itemLibrary.items || {}).length : 0,")


if __name__ == "__main__":
    unittest.main()
