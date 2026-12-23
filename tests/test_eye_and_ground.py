"""The view keeps out of the walls, and the land round the loaded ground lies under it (web/world.js).

From behind somebody the eye used to go through the wall at their back, and the wide plane round the loaded land lay
at a fixed height: where the real ground falls lower (downtown Huntsville does, by eight metres), the plane covered
the roads and whoever stood on them. This runs the viewer's own sums for both in Node."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
WORLD_JS = ROOT / "web" / "world.js"

RUNNER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
const cut = (from, to) => { const a = src.indexOf(from), b = src.indexOf(to, a); if (a < 0 || b < 0) throw new Error('not found: ' + from); return src.slice(a, b); };
const api = new Function(cut('  function pointInRing(', '\n  }\n') + '\n  }\n' + cut('  function ringHit(', '  // ---- The eye and the walls.')
  + cut('  // ---- The eye and the walls.', '  // ---- (end of the eye and the walls)') + '; return { eyeReach, roofUnder, backdropLevel, inBuilding, drapeOn };')();
const out = {};
const solid = { rings: [[[2, -5], [12, -5], [12, 5], [2, 5]]], top: 9 };
const court = { rings: [[[2, -10], [22, -10], [22, 10], [2, 10]], [[6, -6], [18, -6], [18, 6], [6, 6]]], top: 9 };
const room = { x: 0, z: 0, w: 12, d: 10, top: 6, ceiling: 4.5, room: true };
const me = [0, 1.5, 0], at = [0, 0];
out.clear = api.eyeReach(me, [-7, 3, 0], [solid], at);
out.wall = api.eyeReach(me, [7, 3, 0], [solid], at);
out.overTheRoof = api.eyeReach(me, [1, 20, 0], [solid], at);
out.low = api.eyeReach(me, [7, 3, 0], [{ ...solid, top: 1 }], at);
out.backToTheWall = api.eyeReach([1.5, 1.5, 0], [8, 3, 0], [solid], [1.5, 0]);
out.courtyard = api.eyeReach([12, 1.5, 0], [16, 2, 0], [court], [12, 0]);
out.courtyardWall = api.eyeReach([12, 1.5, 0], [20, 2, 0], [court], [12, 0]);
out.indoors = api.eyeReach(me, [9, 2, 0], [room], at);
out.ceiling = api.eyeReach(me, [0, 12, 0.5], [room], at);
out.fromOutside = api.eyeReach([-8, 1.5, 0], [0, 2, 0], [room], [-8, 0]);
out.stuckInside = api.eyeReach([7, 1.5, 0], [7, 4, 9], [solid], [7, 0]);
out.roofs = [api.roofUnder(5, 0, [solid, { ...solid, top: 14 }], at), api.roofUnder(-5, 0, [solid], at), api.roofUnder(1, 0, [room], at)];
out.levels = [api.backdropLevel(-1.6, {}), api.backdropLevel(-1.6, { a: { low: -8.2 }, b: { low: 3 } }), api.backdropLevel(-1.6, { b: { low: 3 } }), api.backdropLevel(undefined, null)];
// a field of 47 m by 33 m, slantwise, over ground that dips
const ground = (x, z) => 6 * Math.sin(x / 17) - 4 * Math.cos(z / 13);
const field = [[-21, 3], [20, -14], [33, 17], [-8, 34]];
const laid = api.drapeOn([[field[0], field[1], field[2]], [field[0], field[2], field[3]]], 10, -160, -160, ground);
let area = 0, up = true, off = 0, unit = true;
const drawn = (x, z) => {                                        // the height of the ground as it is drawn
  const i = Math.floor((x + 160) / 10), j = Math.floor((z + 160) / 10), u = (x + 160) / 10 - i, v = (z + 160) / 10 - j, h = (a, b) => ground(a * 10 - 160, b * 10 - 160);
  return u + v <= 1 ? h(i, j) + u * (h(i + 1, j) - h(i, j)) + v * (h(i, j + 1) - h(i, j))
    : h(i + 1, j + 1) + (1 - u) * (h(i, j + 1) - h(i + 1, j + 1)) + (1 - v) * (h(i + 1, j) - h(i + 1, j + 1));
};
for (let t = 0; t < laid.pos.length; t += 9) {
  const [a, b, c] = [0, 3, 6].map((k) => laid.pos.slice(t + k, t + k + 3));
  const ny = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]);
  if (ny < -1e-9) up = false;
  area += ny / 2;
  const m = [0, 1, 2].map((k) => (a[k] + b[k] + c[k]) / 3);
  off = Math.max(off, Math.abs(m[1] - drawn(m[0], m[2])));
}
for (let t = 0; t < laid.nor.length; t += 3) if (Math.abs(Math.hypot(laid.nor[t], laid.nor[t + 1], laid.nor[t + 2]) - 1) > 1e-6 || laid.nor[t + 1] <= 0) unit = false;
let flat = 0; field.forEach((p, i) => { const q = field[(i + 1) % 4]; flat += (p[0] * q[1] - q[0] * p[1]) / 2; });
out.field = { area, flat: Math.abs(flat), up, off, unit, triangles: laid.pos.length / 9 };
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "needs Node")
class EyeAndGroundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "run.js"
            f.write_text(RUNNER, encoding="utf-8")
            r = subprocess.run([NODE, str(f), str(WORLD_JS)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.out = json.loads(r.stdout)

    def test_with_nothing_behind_the_eye_stays_where_it_was_put(self):
        self.assertAlmostEqual(self.out["clear"], 7.159, places=2)
        self.assertGreater(self.out["overTheRoof"], 18)          # up and over is no wall
        self.assertAlmostEqual(self.out["low"], 7.159, places=2)  # nor is a thing lower than the eye

    def test_the_eye_stops_before_a_wall(self):
        self.assertLess(self.out["wall"], 1.7)                   # the wall is 2 m off
        self.assertGreater(self.out["wall"], 1.0)
        self.assertAlmostEqual(self.out["backToTheWall"], 0.45, places=2)

    def test_a_courtyard_is_open_up_to_its_walls(self):
        self.assertGreater(self.out["courtyard"], 4.0)
        self.assertLess(self.out["courtyardWall"], 5.8)

    def test_indoors_the_eye_stays_in_the_room(self):
        self.assertLess(self.out["indoors"], 5.75)
        self.assertGreater(self.out["indoors"], 5.0)
        self.assertLess(self.out["ceiling"], 3.1)
        self.assertLess(self.out["fromOutside"], 1.7)            # and one outside does not look in through the wall

    def test_somebody_inside_a_solid_building_is_still_seen(self):
        self.assertGreater(self.out["stuckInside"], 9)

    def test_a_place_under_a_roof_is_looked_at_from_above(self):
        self.assertEqual(self.out["roofs"], [14, None, None])    # (not the roof over the one being followed)

    def test_the_land_around_lies_under_the_lowest_real_ground(self):
        self.assertEqual([round(v, 2) for v in self.out["levels"]], [-4.0, -10.6, -4.0, -3.9])

    def test_a_park_lies_on_the_ground_and_does_not_span_its_dips(self):
        f = self.out["field"]
        self.assertAlmostEqual(f["area"], f["flat"], places=4)   # all of it, once
        self.assertLess(f["off"], 1e-6)                          # exactly as the ground under it is drawn
        self.assertTrue(f["up"] and f["unit"])
        self.assertLess(f["triangles"], 200)

    def test_the_viewer_uses_them(self):
        src = WORLD_JS.read_text(encoding="utf-8")
        self.assertIn("const skirtY = backdropLevel(tpSkirt.min_y_m, world.demChunks);", src)
        self.assertIn("eyeReach([focusX, targetY, focusZ]", src)
        self.assertIn("top: bGroundY + roofEnd,", src)
        self.assertIn("const laid = drapeOn(tris, net.size / net.subs,", src)


if __name__ == "__main__":
    unittest.main()
