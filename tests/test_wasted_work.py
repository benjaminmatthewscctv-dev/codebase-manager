"""Work the manager and the 3D view no longer do for nothing (December 2026).

The manager looked at every project again each minute, wrote improvement records of buildings long gone to every open
page, and looked for its folders a thousand times a step; the view went through eight thousand hidden car parts a
frame, asked how high each parked car stood though none had moved, and never let go of a block it had left. These
tests hold each of those down, and that the answers are the same as before."""
import json
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import agents, config, index, megaworld_storage, office, server, world_sim  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


class LookingForChangedFiles(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cbm-idx-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.proj = self.dir / "root" / "alpha"
        self.proj.mkdir(parents=True)
        (self.proj / "a.py").write_text("def one():\n    return 1\n", encoding="utf-8")
        (self.dir / "data" / "index").mkdir(parents=True)
        (self.dir / "data" / "cards").mkdir(parents=True)
        for name, at in (("DATA", self.dir / "data"), ("INDEX_DIR", self.dir / "data" / "index"), ("CARDS_DIR", self.dir / "data" / "cards")):
            p = mock.patch.object(config, name, at)
            p.start()
            self.addCleanup(p.stop)
        for kept in (index._SEEN, index._COUNTS):
            p = mock.patch.dict(kept, clear=True)
            p.start()
            self.addCleanup(p.stop)
        self.cfg = dict(config.load(), root=str(self.dir / "root"))

    def built(self, **kw):
        real, made = index.build_project, []
        with mock.patch.object(index, "projects", return_value={"alpha": self.proj}), \
                mock.patch.object(index, "build_project", side_effect=lambda n, *a, **k: (made.append(n), real(n, *a, **k))[1]):
            ws, _ = index.build_all(self.cfg, **kw)
        return made, next(p for p in ws["projects"] if p["name"] == "alpha")

    def test_a_project_nobody_touched_is_read_once(self):
        made, first = self.built()
        self.assertEqual(made, ["alpha"])
        made, again = self.built()
        self.assertEqual(made, [])
        self.assertEqual(again, first)                       # (its time too: or every page would fetch it again)

    def test_a_changed_a_new_and_a_lost_file_are_seen(self):
        self.built()
        (self.proj / "a.py").write_text("def one():\n    return 11\n\ndef two():\n    return 2\n", encoding="utf-8")
        self.assertEqual(self.built()[0], ["alpha"])
        (self.proj / "b.py").write_text("x = 1\n", encoding="utf-8")
        self.assertEqual(self.built()[0], ["alpha"])
        (self.proj / "b.py").unlink()
        self.assertEqual(self.built()[0], ["alpha"])
        self.assertEqual(self.built()[0], [])

    def test_a_lost_index_file_or_a_wish_reads_it_again(self):
        self.built()
        (config.INDEX_DIR / "alpha.json").unlink()
        self.assertEqual(self.built()[0], ["alpha"])
        self.assertEqual(self.built(force=True)[0], ["alpha"])


class TheTownsFile(unittest.TestCase):
    @staticmethod
    def world():
        return {"buildings": [{"id": "bld-1"}], "city_props": [{"id": "prp-1"}],
                "building_upgrades": {k: {"id": k, "detail_level": 3, "by": "Atlas"} for k in ("bld-1", "prp-1", "prp-old", "bld-old", next(iter(world_sim.CITY_VENUES)))}}

    def test_records_of_things_long_gone_are_taken_out_and_still_counted(self):
        w = self.world()
        before = world_sim.upgrades_made(w)
        gone = world_sim.drop_upgrades_of_gone(w)
        self.assertEqual({g["id"] for g in gone}, {"prp-old", "bld-old"})
        self.assertEqual(world_sim.upgrades_made(w), before)
        self.assertEqual(len(w["building_upgrades"]), 3)
        self.assertEqual(world_sim.drop_upgrades_of_gone(w), [])

    def test_a_page_is_sent_the_levels_only(self):
        self.assertEqual(world_sim.upgrades_for_view({"building_upgrades": {"a": {"detail_level": 4, "note": "x" * 999}, "b": {}}}),
                         {"a": {"detail_level": 4}, "b": {"detail_level": 1}})
        self.assertEqual(world_sim.upgrades_for_view({}), {})

    def saved(self):
        folder = Path(tempfile.mkdtemp(prefix="cbm-save-"))
        self.addCleanup(shutil.rmtree, folder, True)
        p = mock.patch.object(office, "_lounge_path", return_value=folder / "office_lounge.json")
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.dict(office._saved, {"path": None, "text": None, "n": 0})
        p.start()
        self.addCleanup(p.stop)
        return folder

    def test_what_is_taken_out_is_kept_beside_it_and_the_same_is_not_written_twice(self):
        folder = self.saved()
        with mock.patch.dict(office._lounge, {"world": {**office._default_world(), **self.world()}}):
            office._save_lounge()
            f = folder / "office_lounge.json"
            self.assertEqual(len(json.loads(f.read_text(encoding="utf-8"))["world"]["building_upgrades"]), 3)
            lines = (folder / "office_upgrades_of_gone.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual({json.loads(x)["id"] for x in lines}, {"prp-old", "bld-old"})
            with mock.patch.object(office.os, "replace", side_effect=AssertionError("written again")):
                office._save_lounge()
            f.unlink()                                       # (lost meanwhile: then it is written all the same)
            office._save_lounge()
            self.assertTrue(f.is_file())

    def test_saving_from_many_sides_at_once_neither_hangs_nor_breaks_the_file(self):
        folder = self.saved()
        with mock.patch.dict(office._lounge, {"world": {**office._default_world(), **self.world()}}):
            def hand(k):
                for i in range(12):
                    if k % 2:
                        with office._lock:                   # (many callers save while they hold the office)
                            office._lounge["world"]["probe"] = (k, i)
                            office._save_lounge()
                    else:
                        office._save_lounge()
            hands = [threading.Thread(target=hand, args=(k,), daemon=True) for k in range(6)]
            [t.start() for t in hands]
            [t.join(30) for t in hands]
            self.assertFalse(any(t.is_alive() for t in hands))
            kept = json.loads((folder / "office_lounge.json").read_text(encoding="utf-8"))
            self.assertEqual(kept["world"]["probe"], list(office._lounge["world"]["probe"]))


class LookingThingsUpOnce(unittest.TestCase):
    def test_where_claude_is(self):
        with mock.patch.object(agents.shutil, "which", return_value="C:/x/claude.exe") as which:
            self.assertEqual([agents.claude_path() for _ in range(5)], ["C:/x/claude.exe"] * 5)
            self.assertEqual(which.call_count, 1)
            with mock.patch.dict(agents.os.environ, {"PATH": "elsewhere"}):
                agents.claude_path()
            self.assertEqual(which.call_count, 2)

    def test_the_vaults_folders(self):
        megaworld_storage.ensure_vault_dirs()
        with mock.patch.object(Path, "mkdir", side_effect=AssertionError("looked again")):
            megaworld_storage.ensure_vault_dirs()
        with mock.patch.object(megaworld_storage, "_dirs_seen", ((), 0.0)), mock.patch.object(Path, "mkdir") as made:
            megaworld_storage.ensure_vault_dirs()
        self.assertGreater(made.call_count, 3)

    def test_spikes_come_out_of_the_ground_as_they_did(self):
        rnd = random.Random(4)

        def ends(rows, reach):                               # the plain way of asking
            n, m = len(rows), len(rows[0])
            box = [[[rows[j][i] for j in range(max(0, z - reach), min(n, z + reach + 1)) for i in range(max(0, x - reach), min(m, x + reach + 1))]
                    for x in range(m)] for z in range(n)]
            return [[min(b) for b in r] for r in box], [[max(b) for b in r] for r in box]
        for n, m in ((9, 9), (17, 13), (4, 21)):
            rows = [[rnd.gauss(100, 3) for _ in range(m)] for _ in range(n)]
            self.assertEqual(megaworld_storage._window_ends(rows, 3), ends(rows, 3))
        flat = [[100.0] * 17 for _ in range(17)]
        flat[8][8] = 180.0
        got = megaworld_storage.despike_heights(flat)
        got = got[0] if isinstance(got, tuple) else got
        self.assertLess(max(map(max, got)), 101)


class APageThatIsStillTheSame(unittest.TestCase):
    def ask(self, name, tag=None):
        got = {"headers": {}, "body": b""}
        h = types.SimpleNamespace(headers={"If-None-Match": tag} if tag else {}, _sec={"out": 0})
        h.send_response = lambda code: got.update(code=code)
        h.send_header = lambda k, v: got["headers"].__setitem__(k, v)
        h.end_headers = lambda: None
        h.wfile = types.SimpleNamespace(write=lambda b: got.update(body=b))
        h._send = types.MethodType(server.Handler._send, h)
        serve = next(getattr(server.Handler, n) for n in ("_static", "_file", "_serve_static") if hasattr(server.Handler, n))
        self.assertTrue(serve(h, name))
        return got

    def test_a_script_is_sent_once(self):
        first = self.ask("world.js")
        self.assertEqual((first["code"], first["headers"]["Cache-Control"]), (200, "no-cache"))
        again = self.ask("world.js", first["headers"]["ETag"])
        self.assertEqual((again["code"], again["body"]), (304, b""))
        self.assertEqual(self.ask("world.js", '"an-older-one"')["code"], 200)

    def test_the_page_itself_is_never_kept(self):
        page = self.ask("index.html")
        self.assertNotIn("ETag", page["headers"])
        self.assertEqual(page["headers"]["Cache-Control"], "no-store")


RUNNER = r"""
const fs = require('fs');
const [,, worldPath, threePath] = process.argv;
const THREE = require(threePath);
const src = fs.readFileSync(worldPath, 'utf8');
const cut = (from, to) => { const a = src.indexOf(from), b = src.indexOf(to, a); if (a < 0 || b < 0) throw new Error('not found: ' + from); return src.slice(a, b); };
const world = { loadedChunks: {}, loadedChunkDigests: {}, demChunks: {}, streetObjectCounts: {}, landCounts: {}, trafficNet: { lanes: [], signalSpots: [] }, chunkTraffic: [], passers: [], beacons: [],
  earthColliders: [], streamedCars: [], earthGroup: new THREE.Group(), cam: { yaw: 0, pitch: 0 } };
let asked = 0;
const code = [cut('  // ---- Drawing less', '  // What a kind of vehicle is made of, merged'), cut('  function seatCar(', '  function getTerrainSlopePitch('),
  cut('  function freeChunkShapes(', '  function removeLoadedEarthChunk('), cut('  function removeLoadedEarthChunk(', '    world.passers = (world.passers || []).filter('),
  '}', cut('  function skyWay()', '  function lightFromSky('), cut('  const SHADOW_REACH', '  function applyCityLook(')].join('\n');
const api = new Function('THREE', 'world', 'getStandHeight', 'getTerrainSlopePitch', 'CAMERA_FOV_DEG', 'applyCityLook',
  code + `; return { carDrawnTogether, drawCarsTogether, holdStill, holdChunkStill, paler, seatCar, dropFarChunks, removeLoadedEarthChunk, skyRows, aimShadows, shadowReach };`)(
  THREE, world, (x, z) => { asked++; return x + z; }, () => { asked++; return 0.1; }, 68, () => ({ sun: { dir: [0.4, 0.8, 0.45] } }));
const out = {};
{ // where a car stands is looked up when it has moved, or the ground has
  const rec = {}, look = (...a) => { const n = asked; const s = api.seatCar(rec, ...a); return [s.y, asked - n]; };
  out.seat = { first: look(3, 4, 0, null), still: look(3, 4, 0, null), moved: look(3.5, 4, 0, null), farLittle: look(4, 4, 0, { x: 900, z: 0 }), farMore: look(6, 4, 0, { x: 900, z: 0 }) };
  world.groundRev = 9; out.seat.newGround = look(6, 4, 0, { x: 900, z: 0 });
}
{ // a car's parts are not in its group; where it goes, they are drawn
  const geo = new THREE.BoxGeometry(1, 1, 1), g = new THREE.Group(), mat = new THREE.MeshStandardMaterial({ roughness: 0.19 });
  const body = new THREE.Mesh(geo, mat), glass = new THREE.Mesh(geo, new THREE.MeshStandardMaterial());
  body.position.y = 1; g.add(body, glass); g.userData.paint = mat; g.userData.body = body;
  world.scene = new THREE.Scene(); world.camera = new THREE.PerspectiveCamera(68, 1, 0.2, 3000); world.camera.position.set(0, 5, 30); world.camera.lookAt(0, 0, 0); world.camera.updateMatrixWorld();
  world.scene.add(g); api.carDrawnTogether(g, 'k', { paint: body, glass });
  out.car = { kids: g.children.length };
  const at = () => { const m = new THREE.Matrix4(); world.carDraw.sets.get('k|paint').inst.getMatrixAt(0, m); return new THREE.Vector3().setFromMatrixPosition(m).toArray(); };
  world.scene.updateMatrixWorld(); api.drawCarsTogether(); out.car.at = at();
  g.position.x = 4; world.scene.updateMatrixWorld(); api.drawCarsTogether(); out.car.then = at();
  mat.roughness = 0.6; api.drawCarsTogether(); out.car.dented = [body.parent === g, body.layers.mask === 1];
  mat.roughness = 0.19; api.drawCarsTogether(); out.car.mended = [body.parent === g, body.layers.mask === 1];
  world.scene.remove(g); api.drawCarsTogether(); out.car.gone = [g.children.length, g.matrixWorldAutoUpdate];
}
{ // a block's things are placed once; what comes later still is
  const grp = new THREE.Group(), a = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1)); a.position.set(5, 0, 0); grp.add(a); api.holdChunkStill(grp);
  const late = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1)); late.position.set(7, 0, 0); grp.add(late);
  const s = new THREE.Scene(); s.add(grp); s.updateMatrixWorld();
  out.block = [a.matrixWorld.elements[12], late.matrixWorld.elements[12], a.matrixWorldAutoUpdate];
}
{ // blocks left well behind are taken down, their shapes freed, and may be sent again
  let freed = 0;
  for (let i = -1; i <= 6; i++) { const g = new THREE.Group(), m = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1)); m.geometry.addEventListener('dispose', () => { freed++; }); g.add(m); g.userData.centerXZ = [i * 320, 0];
    world.earthGroup.add(g); world.loadedChunks['c' + i] = g; world.loadedChunkDigests['c' + i] = 'd'; }
  const n = api.dropFarChunks(0, 0, 1);
  out.far = { n, freed, left: Object.keys(world.loadedChunks).sort(), digests: Object.keys(world.loadedChunkDigests).length, kids: world.earthGroup.children.length };
}
out.paler = [api.paler('#1e2430', 0.33), api.paler('#a0a0a0', 0.33), api.paler('red', 0.33)];
out.sky = { level: api.skyRows(0, 1000)[3], down: api.skyRows(-0.3, 1000)[3], order: api.skyRows(-0.3, 1000).every((v, i, a) => !i || v > a[i - 1]) };
{ // shadows: made again every other frame while nothing moves, at once when the view does; they step by whole dots
  world.sunLight = new THREE.DirectionalLight(); world.sunLight.shadow.mapSize.set(2048, 2048); world.renderer = { shadowMap: { needsUpdate: false } }; world.camPose = {}; world.zoomDist = 7;
  const go = (x) => { world.renderer.shadowMap.needsUpdate = false; api.aimShadows(x, 0, 0); return world.renderer.shadowMap.needsUpdate; };
  out.shadow = { still: [go(0), go(0), go(0), go(0), go(0)], moved: go(40), street: api.shadowReach(7), high: api.shadowReach(230) };
  const d = world.sunLight.position.clone().sub(world.sunLight.target.position).normalize(); out.shadow.dir = d.toArray().map((v) => Math.round(v * 100) / 100);
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "Node.js is needed to run the viewer's own code")
class TheView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run.js"
            run.write_text(RUNNER, encoding="utf-8")
            r = subprocess.run([NODE, str(run), str(ROOT / "web" / "world.js"), str(ROOT / "web" / "vendor" / "three.min.js")], capture_output=True, text=True, encoding="utf-8", timeout=120)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.out = json.loads(r.stdout.strip().splitlines()[-1])
        cls.src = (ROOT / "web" / "world.js").read_text(encoding="utf-8")

    def test_a_parked_car_is_not_looked_up_again(self):
        s = self.out["seat"]
        self.assertEqual(s["first"], [7, 2])
        self.assertEqual(s["still"], [7, 0])
        self.assertEqual(s["moved"], [7.5, 2])
        self.assertEqual(s["farLittle"][1], 0)
        self.assertEqual(s["farMore"], [10, 2])
        self.assertEqual(s["newGround"][1], 2)

    def test_a_cars_parts_follow_it_from_outside_its_group(self):
        c = self.out["car"]
        self.assertEqual(c["kids"], 0)
        self.assertEqual(c["at"], [0, 1, 0])
        self.assertEqual(c["then"], [4, 1, 0])
        self.assertEqual(c["dented"], [True, True])
        self.assertEqual(c["mended"], [False, False])
        self.assertEqual(c["gone"], [2, True])

    def test_a_block_stays_put_and_can_still_be_added_to(self):
        self.assertEqual(self.out["block"], [5, 7, False])

    def test_blocks_left_behind_are_let_go_and_can_come_back(self):
        f = self.out["far"]
        self.assertEqual((f["n"], f["freed"], f["kids"]), (3, 3, 5))
        self.assertEqual(f["left"], ["c-1", "c0", "c1", "c2", "c3"])
        self.assertEqual(f["digests"], 5)        # (else the PC answers "unchanged" and the block never comes back)

    def test_shadows_are_made_again_only_as_often_as_shows(self):
        s = self.out["shadow"]
        self.assertEqual(s["still"], [True, False, True, False, True])
        self.assertTrue(s["moved"])
        self.assertLess(s["street"], 160)
        self.assertGreater(s["high"], 160)
        self.assertEqual(s["dir"], [0.4, 0.8, 0.45])

    def test_the_sky_begins_at_the_horizon(self):
        s = self.out["sky"]
        self.assertAlmostEqual(s["level"], 500)
        self.assertLess(s["down"], 500)
        self.assertTrue(s["order"])

    def test_colours_are_the_ones_that_were_written(self):
        dark, light, word = self.out["paler"]
        self.assertGreater(int(dark[1:3], 16), 0x1e)
        self.assertEqual((light, word), ("#a0a0a0", "red"))
        self.assertLess(self.src.index("ColorManagement.legacyMode = false"), self.src.index("new THREE.WebGLRenderer("))
        self.assertEqual(self.src.count("new THREE.CanvasTexture("), self.src.count("encoding = THREE.sRGBEncoding") - 1)   # (and the aerial pictures)

    def test_pages_nobody_looks_at_rest(self):
        self.assertIn("restWhenHidden: true", self.src)
        self.assertIn("restWhenHidden: true", (ROOT / "web" / "office.js").read_text(encoding="utf-8"))
        self.assertIn("cur.restWhenHidden && document.hidden", (ROOT / "web" / "app.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
