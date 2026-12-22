"""A building is drawn on its own outline, whichever way its street runs.

`web/world.js` draws a chunk's buildings. Their roofs, plinths and lots were once sized from the north-facing box
round the outline, so that on a street that runs aslant (downtown Huntsville) every roof stood out far past its walls.
This makes buildings with the viewer's own code (in Node, with the three.js the page uses) and measures them."""
import json
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

RUNNER = r"""
const fs = require('fs');
const [,, worldPath, threePath, casesPath] = process.argv;
const THREE = require(threePath);
const src = fs.readFileSync(worldPath, 'utf8');
const cut = (from, to) => { const a = src.indexOf(from), b = src.indexOf(to, a); if (a < 0 || b < 0) throw new Error('not found: ' + from); return src.slice(a, b); };
const textHash = (s) => { let n = 7; for (const c of String(s)) n = (n * 31 + c.charCodeAt(0)) % 1000; return n / 1000; };
const api = new Function('THREE', 'textHash',
  cut('  function pointInRing(x, z, pts) {', '\n  }\n') + '\n  }\n' + cut('  // ---- The shape of a building.', '  // ---- Land and street objects read from the map')
  + '; return { turnedBox, cleanRing, ringArea, grownRing, roofRects, frontBox, wallShape, wallTone, ringHit, buildingShell, boxPoint, FRONT_CELLS, WALL_TONES };')(THREE, textHash);
const inside = (x, z, ring) => { let n = false; for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) { const [a, b] = ring[i], [c, d] = ring[j]; if ((b > z) !== (d > z) && x < ((c - a) * (z - b)) / (d - b) + a) n = !n; } return n; };
const away = (x, z, ring) => {          // how far outside the outline a place is (0: on it or in it)
  if (inside(x, z, ring)) return 0;
  let far = Infinity;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [ax, az] = ring[j], vx = ring[i][0] - ax, vz = ring[i][1] - az, l2 = vx * vx + vz * vz;
    const t = l2 ? Math.max(0, Math.min(1, ((x - ax) * vx + (z - az) * vz) / l2)) : 0;
    far = Math.min(far, Math.hypot(x - ax - vx * t, z - az - vz * t));
  }
  return far;
};
const beyond = (geo, ring) => { const p = geo.attributes.position; let m = 0; for (let i = 0; i < p.count; i++) m = Math.max(m, away(p.getX(i), p.getZ(i), ring)); return m; };
const flatArea = (geo, side) => {       // the area, seen from above (side 1) or below (-1), of the faces that look that way
  const p = geo.index ? geo.toNonIndexed().attributes.position : geo.attributes.position; let a = 0;
  for (let i = 0; i < p.count; i += 3) {
    const s = ((p.getZ(i + 1) - p.getZ(i)) * (p.getX(i + 2) - p.getX(i)) - (p.getX(i + 1) - p.getX(i)) * (p.getZ(i + 2) - p.getZ(i))) / 2;
    if (s * side > 0) a += s * side;
  }
  return a;
};
const cases = JSON.parse(fs.readFileSync(casesPath, 'utf8'));
const out = {};
Object.entries(cases).forEach(([key, c]) => {
  const b = c.b, ring = api.cleanRing(b.footprint), s = api.buildingShell(b, c.roads || [], b.height_m, 3.2);
  if (!s) { out[key] = null; return; }
  const all = s.roof.map(([g]) => g);
  let wrongWay = 0;                      // walls whose outside face looks into the building
  const p = s.walls.attributes.position, n = s.walls.attributes.normal, uv = s.walls.attributes.uv;
  for (let i = 0; i < p.count; i += 6) {
    const mx = (p.getX(i) + p.getX(i + 1)) / 2, mz = (p.getZ(i) + p.getZ(i + 1)) / 2;
    const isIn = (x, z) => inside(x, z, s.rings[0]) && !s.rings.slice(1).some((h) => inside(x, z, h));
    if (isIn(mx + n.getX(i) * 0.05, mz + n.getZ(i) * 0.05)) wrongWay++;
    // the face itself (its corners' order) looks the way its normal says
    const a = new THREE.Vector3().fromBufferAttribute(p, i), e = new THREE.Vector3().fromBufferAttribute(p, i + 1).sub(a), f = new THREE.Vector3().fromBufferAttribute(p, i + 2).sub(a);
    if (e.cross(f).dot(new THREE.Vector3().fromBufferAttribute(n, i)) <= 0) wrongWay++;
  }
  const top = Math.max(...all.map((g) => { g.computeBoundingBox(); return g.boundingBox.max.y; }));
  out[key] = {
    walls: beyond(s.walls, ring), roof: Math.max(...all.map((g) => beyond(g, ring))), lot: beyond({ attributes: { position: { count: s.lot.length, getX: (i) => s.lot[i][0], getZ: (i) => s.lot[i][1] } } }, ring), plinth: beyond(s.plinth, ring),
    covered: all.reduce((m, g) => Math.max(m, flatArea(g, 1)), 0), area: Math.abs(api.ringArea(ring)) - (b.holes || []).reduce((m, h) => m + Math.abs(api.ringArea(h)), 0),
    flat: s.flat, top, wrongWay, tone: s.tone, parts: s.roof.map((r) => r[1]),
    cells: [...new Set([...Array(uv.count).keys()].map((i) => uv.getX(i) * (b.is_house ? 4 : 8)).concat([...Array(uv.count).keys()].map((i) => uv.getY(i) * (b.is_house ? 4 : 8))))].every((v) => Math.abs(v - Math.round(v)) < 1e-4),
    front: s.front, door: api.boxPoint(s.front, 0, s.front.d / 2), hits: (c.hits || []).map(([x, z, r]) => api.ringHit(x, z, r, s.rings)),
    nan: [s.walls, s.plinth, ...all].some((g) => [...g.attributes.position.array].some((v) => !Number.isFinite(v))),
  };
});
out.tones = api.WALL_TONES;
console.log(JSON.stringify(out));
"""


def turn(pts, deg, at=(0.0, 0.0)):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [[round(at[0] + x * c - z * s, 2), round(at[1] + x * s + z * c, 2)] for x, z in pts]


def building(ring, **more):
    xs, zs = [p[0] for p in ring], [p[1] for p in ring]
    return {"id": "osm-1", "footprint": ring, "cx": (min(xs) + max(xs)) / 2, "cz": (min(zs) + max(zs)) / 2, "height_m": 7.0,
            "span_x": max(xs) - min(xs), "span_z": max(zs) - min(zs), "wall_color": "#cbd5e1", "roof_shape": "flat",
            "is_house": False, "arch": {"cornice": True, "facade_type": "modern_ribbon"}, **more}


HOUSE = {"is_house": True, "roof_shape": "gable", "wall_color": "#e2d5c3", "arch": {}}
OBLONG = [(-10, -4), (10, -4), (10, 4), (-10, 4)]
ELL = [(0, 0), (16, 0), (16, 8), (7, 8), (7, 18), (0, 18)]
ROUND = [(9 * math.cos(i * math.pi / 12), 9 * math.sin(i * math.pi / 12)) for i in range(24)]
SQUARE = [(-20, -20), (20, -20), (20, 20), (-20, 20)]
YARD = [(-8, -8), (8, -8), (8, 8), (-8, 8)]
STREET = [{"points": turn([(-60, 14), (60, 14)], 35, (100, 50))}]           # it runs along the oblong's +z side

CASES = {
    "shop": {"b": building(turn(OBLONG, 35, (100, 50))), "roads": STREET,
             "hits": [[100, 50, 0.4], *[[*turn([p], 35, (100, 50))[0], 0.4] for p in ((0, 4.2), (0, 5.0), (9.5, 9.0))]]},
    "shop_other_way_round": {"b": building(turn(OBLONG, 35, (100, 50))[::-1])},
    "house": {"b": building(turn(OBLONG, 35, (100, 50)), **HOUSE)},
    "hip_house": {"b": building(turn(OBLONG, -62), **{**HOUSE, "roof_shape": "hip"})},
    "ell_house": {"b": building(turn(ELL, 20), **HOUSE)},
    "round_house": {"b": building([[round(x, 2), round(z, 2)] for x, z in ROUND], **HOUSE)},
    "yard": {"b": building(turn(SQUARE, 30), holes=[turn(YARD, 30)]), "hits": [[0, 0, 1.0], [*turn([(14, 0)], 30)[0], 1.0]]},
    "said_colour": {"b": building(turn(OBLONG, 35), wall_color="#c26d53")},
    "a_line": {"b": building([[0, 0], [5, 0], [10, 0]])},
}


@unittest.skipUnless(NODE, "node is not installed")
class BuildingsAreDrawnOnTheirOutline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "cases.json").write_text(json.dumps(CASES), encoding="utf-8")
            (td / "run.js").write_text(RUNNER, encoding="utf-8")
            done = subprocess.run([NODE, str(td / "run.js"), str(ROOT / "web" / "world.js"),
                                   str(ROOT / "web" / "vendor" / "three.min.js"), str(td / "cases.json")],
                                  capture_output=True, text=True, encoding="utf-8", timeout=120)
        if done.returncode != 0:
            raise AssertionError(done.stderr[-3000:])
        cls.got = json.loads(done.stdout)
        cls.src = (ROOT / "web" / "world.js").read_text(encoding="utf-8")

    def shown(self):
        return {k: v for k, v in self.got.items() if k in CASES and v}

    def test_no_roof_stands_out_past_its_walls(self):
        for key, g in self.shown().items():
            with self.subTest(key):
                self.assertLess(g["walls"], 0.02)
                self.assertLess(g["plinth"], 0.15)
                self.assertLess(g["roof"], 0.6)                                   # eaves, and their corners
                self.assertLess(g["lot"], 2.8)
                self.assertFalse(g["nan"])

    def test_the_roof_covers_the_building(self):
        for key, g in self.shown().items():
            with self.subTest(key):
                self.assertGreater(g["covered"], g["area"] * 0.98)

    def test_every_wall_looks_outward_whichever_way_the_outline_runs(self):
        self.assertEqual({k: g["wrongWay"] for k, g in self.shown().items()}, {k: 0 for k in self.shown()})

    def test_walls_get_whole_windows_and_floors(self):
        self.assertTrue(all(g["cells"] for g in self.shown().values()))

    def test_which_roof_a_building_gets(self):
        flat = {k: g["flat"] for k, g in self.shown().items()}
        self.assertEqual(flat, {"shop": True, "shop_other_way_round": True, "house": False, "hip_house": False,
                                "ell_house": False, "round_house": True, "yard": True, "said_colour": True})
        self.assertIn("wall", self.got["house"]["parts"])                         # its gable ends
        self.assertNotIn("wall", self.got["hip_house"]["parts"])
        self.assertAlmostEqual(self.got["house"]["top"], 7.0 + 8 * 0.27, delta=0.05)

    def test_a_flat_roof_is_where_the_plant_on_it_is_set_down(self):
        from cbm import dressing
        self.assertAlmostEqual(self.got["shop"]["top"], dressing.roof_top_m(CASES["shop"]["b"]), delta=0.01)

    def test_the_door_is_on_the_side_of_the_street(self):
        g = self.got["shop"]
        want = turn([(0, 4)], 35, (100, 50))[0]
        self.assertAlmostEqual(g["door"][0], want[0], delta=0.1)
        self.assertAlmostEqual(g["door"][1], want[1], delta=0.1)
        self.assertTrue(g["front"]["open"])
        self.assertAlmostEqual(g["front"]["w"], 20.0, delta=0.1)

    def test_you_bump_into_its_walls_and_not_into_the_air_beside_them(self):
        in_it, at_the_wall, clear, by_the_corner = self.got["shop"]["hits"]
        self.assertTrue(in_it and at_the_wall)
        self.assertIsNone(clear)
        self.assertIsNone(by_the_corner)                                          # (in the box round it, not in it)
        out = turn([(0, 1)], 35)[0]                                               # pushed straight out from the wall
        self.assertAlmostEqual(at_the_wall["nx"], out[0], delta=0.03)
        self.assertAlmostEqual(at_the_wall["nz"], out[1], delta=0.03)
        yard, wing = self.got["yard"]["hits"]
        self.assertIsNone(yard)                                                   # a courtyard can be stood in
        self.assertTrue(wing)

    def test_a_colour_the_map_gives_is_kept(self):
        self.assertEqual(self.got["said_colour"]["tone"], "#c26d53")
        self.assertIn(self.got["shop"]["tone"], self.got["tones"])

    def test_an_outline_that_is_no_shape_is_left_out(self):
        self.assertIsNone(self.got["a_line"])

    def test_the_page_uses_them(self):
        for line in ("const shell = buildingShell(b, chunk.roads, bh, bFoundH);", "rings: shell.rings,",
                     "c.shape === 'ring'", "vertexColors: true, "):
            self.assertIn(line, self.src)


if __name__ == "__main__":
    unittest.main()
