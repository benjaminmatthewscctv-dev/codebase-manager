"""The agents' town can be hidden, so that the real place it stands on is seen.

- a chunk brings the real buildings the town stands on apart from the others (`under_town` in `stream_chunk`)
- the view draws them when the town is hidden, and draws, meets and walks into nothing of the town (`web/world.js`,
  run in Node)
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _audit_isolation  # noqa: E402,F401

from cbm import earth_stream, megaworld_storage, world_sim  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


def square(x, z, side):
    return [(x, z), (x + side, z), (x + side, z + side), (x, z + side), (x, z)]


class UnderTheTown(unittest.TestCase):
    """Two real buildings; the agents have built on one of them, or somebody's home stands there."""
    n = 0

    def setUp(self):
        UnderTheTown.n += 1
        self.origin = (round(39.0 + UnderTheTown.n * 0.013, 4), -101.5)
        self.world = {"geo_anchor": {"origin_lat": self.origin[0], "origin_lon": self.origin[1], "city": "Test",
                                     "sector_id": "megaworld-roam"}, "buildings": [], "city_props": []}
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        for target, name, value in ((megaworld_storage, "WORLD_PACKS_DIR", Path(td.name) / "none"),
                                    (earth_stream, "TILES_DIR", Path(td.name) / "tiles"),
                                    (earth_stream, "ENRICH_FILE", Path(td.name) / "enrich.json"),
                                    (earth_stream, "_enrich_loaded", False),
                                    (earth_stream, "_enrichments", {"chunks": {}, "queue": []}),
                                    (earth_stream, "_stand_in_asked", {}), (earth_stream, "_live_osm_down_until", 0.0),
                                    (earth_stream, "_area_kept", {}), (earth_stream, "_map_server_rest", {}),
                                    (earth_stream, "_ask_map_servers", self.answer)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def answer(self, _query):
        ways = []
        for osm_id, name, at in ((1, "Courthouse", (-20, -20)), (2, "Bakery", (90, 90))):
            geometry = [world_sim.xz_to_latlon(x, z, *self.origin) for x, z in square(*at, 24)]
            ways.append({"type": "way", "id": osm_id, "tags": {"building": "yes", "name": name},
                         "geometry": [{"lat": la, "lon": lo} for la, lo in geometry]})
        return {"elements": ways}

    def chunk(self):
        return earth_stream.stream_chunk(self.world, 0, 0, live_osm=True)

    @staticmethod
    def names(buildings):
        return sorted(b["name"] for b in buildings)

    def test_with_no_town_there_is_nothing_under_it(self):
        chunk = self.chunk()
        self.assertEqual(self.names(chunk["buildings"]), ["Bakery", "Courthouse"])
        self.assertEqual(chunk["under_town"], [])

    def test_what_the_town_stands_on_comes_apart_and_ready_to_draw(self):
        self.world["buildings"] = [{"id": "lab", "x": -8, "z": -8, "w": 14, "d": 12}]
        chunk = self.chunk()
        self.assertEqual(self.names(chunk["buildings"]), ["Bakery"])
        self.assertEqual(self.names(chunk["under_town"]), ["Courthouse"])
        hidden, shown = chunk["under_town"][0], chunk["buildings"][0]
        self.assertEqual(set(shown) - set(hidden), set())          # the same facts as any other building
        self.assertGreaterEqual(hidden["foundation_h"], 1.2)

    def test_what_a_home_stands_on_is_not_the_towns(self):
        # a real-life home stays in the view when the town is hidden: nothing is drawn through it
        lat, lon = world_sim.xz_to_latlon(-8, -8, *self.origin)
        home = {"id": "h1", "space_id": "home_h1", "lat": lat, "lon": lon, "width_m": 14, "depth_m": 12}
        with mock.patch.object(megaworld_storage, "list_real_homes", lambda *a, **k: [home]):
            chunk = self.chunk()
        self.assertEqual(len(chunk["real_homes"]), 1)
        self.assertNotIn("Courthouse", self.names(chunk["buildings"]) + self.names(chunk["under_town"]))


RUNNER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
const cut = (from, to) => { const a = src.indexOf(from), b = src.indexOf(to, a); if (a < 0 || b < 0) throw new Error('not found: ' + from); return src.slice(a, b); };
const stored = {}, log = [];
const group = () => ({ visible: true });
const VENUES = [{ id: 'office', x: 0, z: 0, w: 10, d: 10 }];
const chunkA = { chunk_key: 'A', ix: 0, iz: 0, buildings: [{ id: 'b' }], under_town: [{ id: 'real' }] };
const chunkB = { chunk_key: 'B', ix: 5, iz: 5, buildings: [{ id: 'c' }] };          // (a chunk of before `under_town`)
const held = (c) => ({ userData: { chunkData: c, centerXZ: [c.ix * 320, c.iz * 320] } });
const world = { scene: {}, cam: { x: 0, z: 0 }, buildings: [{ id: 'lab', x: 5, z: 5, w: 14, d: 12 }], cityProps: [], earthFlyActive: false,
  viceBackdropGroup: group(), dynamicGroup: group(), propsGroup: group(), blueprintGroup: group(),
  loadedChunks: { B: held(chunkB), A: held(chunkA) }, streamedRealHomes: [{ id: 'mine', x: 60, z: 60, w: 10, d: 10 }],
  dynamicColliders: [{ shape: 'aabb', minX: -2, maxX: 12, minZ: -1, maxZ: 11, cx: 5, cz: 5 }], viceColliders: [], colliders: [], earthColliders: [] };
const api = new Function('world', 'VENUES', 'writeStored', 'rebuildDynamicSceneObjects', 'removeLoadedEarthChunk', 'buildExtrudedEarthChunk', 'setTimeout', 'ringHit', 'solidsNear', `
  ${cut('  function queryObstacleHit(x, z, r, but) {', '\n  function isBlocked')}
  ${cut('  function isBlocked', '\n  }\n')}\n  }
  ${cut("  // ---- The agents' town, shown or hidden.", '  function buildExtrudedEarthChunk(chunk) {')}
  ${cut('  function interiorSpaceDrawn(sid) {', '\n  }\n')}\n  }
  ${cut('  function detectInsideBuilding(px, pz) {', '\n  }\n')}\n  }
  return { queryObstacleHit, buildingsToDraw, setTownHidden, clearSpotNear, interiorSpaceDrawn, detectInsideBuilding, townButtonText, showTownGroups, chunkHasTown };`)(
  world, VENUES, (k, v) => { stored[k] = v; }, () => log.push('town'), (k) => { log.push('-' + k); delete world.loadedChunks[k]; },
  (c) => { log.push('+' + c.chunk_key + ':' + api.buildingsToDraw(c).map((b) => b.id).join(',')); world.loadedChunks[c.chunk_key] = held(c); }, (fn) => fn(), () => null, require(require('path').join(require('path').dirname(process.argv[2]), 'world-ground.js')) && globalThis.CBMRules.solidsNear);
const state = () => ({
  groups: ['viceBackdropGroup', 'dynamicGroup', 'propsGroup', 'blueprintGroup'].map((g) => world[g].visible), button: api.townButtonText(),
  hit: !!api.queryObstacleHit(5, 5, 0.5), inside: (api.detectInsideBuilding(5, 5) || {}).id || null, room: !!api.interiorSpaceDrawn('lab'),
  home: !!api.interiorSpaceDrawn('mine'), inHome: (api.detectInsideBuilding(60, 60) || {}).id || null, kept: stored.cbm_world_town_hidden, log: log.splice(0) });
const out = { before: state() };
api.setTownHidden(true); out.hidden = state();
world.earthFlyActive = true; api.setTownHidden(false); out.shown_elsewhere = state();
world.earthFlyActive = false; api.showTownGroups(); out.shown = state();
// a wall comes up where somebody stands: they are put by the nearest clear place, not left in it
world.earthColliders = [{ shape: 'aabb', minX: -10, maxX: 10, minZ: -30, maxZ: 30, cx: 0, cz: 0 }];
world.cam = { x: 6, z: 0 }; api.setTownHidden(true);
out.stepped = [world.cam.x, world.cam.z, !!api.queryObstacleHit(world.cam.x, world.cam.z, 0.45)];
out.free = api.clearSpotNear(3, 4, 1, () => false); out.nowhere = api.clearSpotNear(3, 4, 1, () => true);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "Node is needed to run the viewer's own functions")
class TheView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as td:
            runner = Path(td) / "run.js"
            runner.write_text(RUNNER, encoding="utf-8")
            done = subprocess.run([NODE, str(runner), str(ROOT / "web" / "world.js")], capture_output=True, text=True,
                                  encoding="utf-8", timeout=60)
        assert done.returncode == 0, done.stderr
        cls.got = json.loads(done.stdout)

    def test_hidden_nothing_of_the_town_is_drawn_met_or_walked_into(self):
        before, hidden = self.got["before"], self.got["hidden"]
        self.assertEqual((before["groups"], before["hit"], before["inside"], before["room"]), ([True] * 4, True, "lab", True))
        self.assertEqual((hidden["groups"], hidden["hit"], hidden["inside"], hidden["room"]), ([False] * 4, False, None, False))

    def test_a_real_life_home_stays(self):
        for when in ("before", "hidden", "shown"):
            self.assertEqual((self.got[when]["home"], self.got[when]["inHome"]), (True, "mine"), when)

    def test_the_real_buildings_under_it_are_drawn_in_its_stead(self):
        # only the block the town stands on is drawn again, with them and then without them
        self.assertEqual(self.got["hidden"]["log"], ["town", "-A", "+A:b,real"])
        self.assertEqual(self.got["shown_elsewhere"]["log"], ["town", "-A", "+A:b"])

    def test_shown_again_it_is_as_before(self):
        self.assertEqual({**self.got["shown"], "kept": None}, {**self.got["before"], "kept": None, "log": []})
        # somewhere else on Earth the venues are not drawn anyway: showing the town does not bring them there
        self.assertEqual(self.got["shown_elsewhere"]["groups"], [False, True, True, True])

    def test_the_choice_is_kept_and_the_button_says_what_it_does(self):
        self.assertEqual([self.got[k]["kept"] for k in ("hidden", "shown")], [True, False])
        self.assertIn("Show", self.got["hidden"]["button"])
        self.assertIn("Hide", self.got["shown"]["button"])

    def test_nobody_is_left_standing_in_a_wall(self):
        x, z, stuck = self.got["stepped"]
        self.assertFalse(stuck)
        self.assertLess(abs(x - 6) + abs(z), 8)                     # the near side, not somewhere far off
        self.assertEqual(self.got["free"], [3, 4])
        self.assertEqual(self.got["nowhere"], [3, 4])

    def test_nothing_hidden_offers_its_tag(self):
        # the (i) of an object: one of the town's has none while the town is hidden, one of the place's own keeps it
        run = r"""
const src = require('fs').readFileSync(process.argv[2], 'utf8');
const cut = (from, to) => { const a = src.indexOf(from); return src.slice(a, src.indexOf(to, a)) + to; };
const world = { itemLibrary: { items: { bench: ['', '', 1], tree: ['', '', 3] } }, cam: { x: 0, z: 0 }, buildings: [], earthFlyActive: true,
  cityProps: [{ kind: 'bench', x: 1, z: 1 }], loadedChunks: { A: { userData: { tagged: [['tree', 2, 0]], dress: { kinds: ['bench'], quarters: [{ box: [0, 0, 9, 9], ground: [[0, 1.5, 1.5]] }] } } } } };
const f = new Function('world', 'VENUES', 'libraryKind', 'INFO_NEAR_M', 'INFO_BUTTON_UP_M', 'DRESS_FLAT', `${cut('  function builtLots() {', '\n  }\n')}${cut('  function inAnyBox(', '\n  }\n')}${cut('  function infoSpotsHere() {', '\n  }\n')} return infoSpotsHere;`)(
  world, [], (k) => k, 5, 2, {});
const seen = () => f().map((s) => [s.kind, s.x]);
const shown = seen(); world.townHidden = true; console.log(JSON.stringify([shown, seen()]));
"""
        with tempfile.TemporaryDirectory() as td:
            runner = Path(td) / "run.js"
            runner.write_text(run, encoding="utf-8")
            done = subprocess.run([NODE, str(runner), str(ROOT / "web" / "world.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        shown, hidden = json.loads(done.stdout)
        self.assertEqual(shown, [["bench", 1], ["tree", 2]])          # (the street's own bench is not drawn: the town's is there)
        self.assertEqual(hidden, [["tree", 2], ["bench", 1.5]])

    def test_the_button_is_in_the_page(self):
        src = (ROOT / "web" / "world.js").read_text(encoding="utf-8")
        self.assertEqual(src.count("setTownHidden(!world.townHidden)"), 2)      # over the view, and in the controls


if __name__ == "__main__":
    unittest.main()
