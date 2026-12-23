"""What the characters of the 3D world stand on and what stops them (web/world-ground.js, and how world.js uses it).

The rules are plain arithmetic and run in Node as they are; that world.js goes by them is read from its text."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import _audit_isolation  # noqa: F401  (before anything of cbm)

WEB = Path(__file__).resolve().parent.parent / "web"
NODE = shutil.which("node")

RUNNER = r"""
require(process.argv[2]);
const R = globalThis.CBMRules, out = {};
const round = (v) => Math.round(v * 1000) / 1000;

// --- the drawn ground: a net of two squares a side, folded along one diagonal of each
{
  const net = { cx: 10, cz: 10, size: 20, subs: 2, ys: [0, 0, 0, 0, 4, 0, 0, 0, 0] };
  const at = (x, z) => { const y = R.netHeight(net, x, z, true); return y === null ? null : round(y); };
  out.net = [at(10, 10), at(0, 0), at(2.5, 2.5), at(7.5, 7.5), R.netHeight(net, 30, 5)];
}

// --- a building on a slope: floor over the highest ground under it, ramp down to the ground before its door
const slope = (x, z) => -0.12 * z;                       // falls away to the south
const b = { x: 0, z: 0, w: 14, d: 12, door: 'south' };
const site = R.buildingSite(b, slope), ramp = R.doorRamp(b, site.floor, slope), floors = R.floorsOf(b, site.floor, ramp);
{
  const stand = (x, z) => { const f = R.floorHeight([floors], x, z); return f === null ? slope(x, z) : Math.max(f, slope(x, z)); };
  let highest = -9; for (let x = -7; x <= 7; x += 0.5) for (let z = -6; z <= 6; z += 0.5) highest = Math.max(highest, slope(x, z));
  out.floorOverGround = round(site.floor - highest);
  // walking in at the door: the biggest step up or down in 10 cm
  let most = 0; for (let z = 20; z > -4; z -= 0.1) most = Math.max(most, Math.abs(stand(0, z - 0.1) - stand(0, z)));
  out.biggestStepIn = round(most);
  out.rampNull = R.doorRamp(b, 0.05, () => 0);
  out.crack = []; for (let z = 5.9; z < 6.8; z += 0.01) if (R.floorHeight([floors], 0, z) === null) out.crack.push(round(z));
}

// --- the walls of a walk-in building: nobody gets through but at the door
const walls = R.walkInWalls(b).map(([x, z, w, d]) => ({ minX: x - w / 2, maxX: x + w / 2, minZ: z - d / 2, maxZ: z + d / 2 }));
const hits = (list, x, z, r) => Boolean(R.solidsNear(list, x, z, r, (c) => Math.hypot(x - Math.max(c.minX, Math.min(c.maxX, x)), z - Math.max(c.minZ, Math.min(c.maxZ, z))) < r));
{
  let open = 0, tried = 0, door = false;
  const cross = (x, z, dx, dz) => { for (let o = -1; o <= 1; o += 0.05) if (hits(walls, x + dx * o, z + dz * o, 0.35)) return false; return true; };
  for (let u = -6.5; u <= 6.5; u += 0.25) { tried += 1; if (cross(u, -6, 0, 1)) open += 1; if (Math.abs(u) > 2.2) { tried += 1; if (cross(u, 6, 0, 1)) open += 1; } }
  for (let u = -5.5; u <= 5.5; u += 0.25) { tried += 2; if (cross(-7, u, 1, 0)) open += 1; if (cross(7, u, 1, 0)) open += 1; }
  door = cross(0, 6, 0, 1);
  out.walls = { tried: tried > 100, open, door };
}

// --- a step is taken in strides shorter than a wall is thick, however fast
{
  const free = (x, z) => !hits(walls, x, z, 0.35), ends = [];
  for (const far of [1, 5, 30, 300]) { const got = R.slideStep({ x: 0, z: -12 }, 0, far, free); ends.push(got.z < -6); }
  out.fastStopped = ends;
}

// --- the squares the solids are sorted in give the same answer as asking every one, also after more are added
{
  let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const list = [], add = (n) => { for (let i = 0; i < n; i++) { const x = (rnd() - 0.5) * 400, z = (rnd() - 0.5) * 400, w = rnd() * 60, d = rnd() * 60; list.push({ minX: x, maxX: x + w, minZ: z, maxZ: z + d }); } };
  const slow = (x, z, r) => list.some((c) => Math.hypot(x - Math.max(c.minX, Math.min(c.maxX, x)), z - Math.max(c.minZ, Math.min(c.maxZ, z))) < r);
  let wrong = 0; add(60);
  for (let k = 0; k < 3; k++) { for (let i = 0; i < 500; i++) { const x = (rnd() - 0.5) * 460, z = (rnd() - 0.5) * 460; if (hits(list, x, z, 0.5) !== slow(x, z, 0.5)) wrong += 1; } add(20); }
  out.sortedWrong = wrong;
}

// --- the way round: every stretch of it is clear, and it is found through the door of a room and round its furniture
{
  const solid = walls.concat([{ minX: -2.1, maxX: 2.1, minZ: 1.6, maxZ: 2.9 }, { minX: 2.6, maxX: 6.7, minZ: -1, maxZ: 0.2 }]);
  const free = (x, z) => !hits(solid, x, z, 0.35), any = () => true;
  const walk = (way, x, z) => { const rec = { x, z }, trail = way.map((p) => p.slice()); let bad = 0, n = 0; while (trail.length && n++ < 5000) { R.goAlong(rec, trail, 0.1); if (hits(solid, rec.x, rec.z, 0.2)) bad += 1; } return { bad, x: round(rec.x), z: round(rec.z) }; };
  const outDoor = R.findWay(0, -4, 0, 9, 0.3, 19, free, any), inside = R.findWay(5, 3, 5, -3, 0.3, 12, free, any), about = R.findWay(0, -12, 0, 12, 0.7, 32, (x, z) => free(x, z) && !(Math.abs(x) < 7 && Math.abs(z) < 6), any);
  out.ways = { outDoor: outDoor && walk(outDoor, 0, -4), inside: inside && walk(inside, 5, 3), about: about && walk(about, 0, -12) };
  out.shutIn = R.findWay(0, 0, 30, 0, 0.5, 40, (x, z) => Math.hypot(x, z) < 4, any);
  const off = R.findWay(0, 0, 500, 0, 0.7, 32, any, any); out.farOff = off && [off[off.length - 1][0] > 30, off.length];
  out.tooHigh = R.findWay(0, 0, 10, 0, 0.5, 14, any, (x, z, fx) => !(x > 5 && fx <= 5));
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "Node is not here")
class GroundRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "run.js"
            run.write_text(RUNNER, encoding="utf-8")
            got = subprocess.run([NODE, str(run), str(WEB / "world-ground.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if got.returncode:
            raise AssertionError(got.stderr)
        cls.out = json.loads(got.stdout)

    def test_feet_are_on_the_folded_triangles_that_are_drawn(self):
        # (a smooth sum of the four corners would give 0.25 and 2.25 at the two places between the knots)
        self.assertEqual(self.out["net"], [4, 0, 0, 2, None])

    def test_floor_is_over_the_highest_ground_under_the_building(self):
        self.assertGreater(self.out["floorOverGround"], 0.0)
        self.assertLess(self.out["floorOverGround"], 0.3)

    def test_the_ramp_leads_in_without_a_jump_or_a_crack(self):
        self.assertLess(self.out["biggestStepIn"], 0.15)
        self.assertEqual(self.out["crack"], [])
        self.assertIsNone(self.out["rampNull"])

    def test_walls_are_shut_everywhere_but_at_the_door(self):
        self.assertEqual(self.out["walls"], {"tried": True, "open": 0, "door": True})

    def test_nothing_is_fast_enough_to_get_through_a_wall(self):
        self.assertEqual(self.out["fastStopped"], [True] * 4)

    def test_sorted_solids_answer_as_the_whole_list_does(self):
        self.assertEqual(self.out["sortedWrong"], 0)

    def test_a_way_is_found_and_touches_nothing(self):
        self.assertEqual(self.out["ways"]["outDoor"], {"bad": 0, "x": 0, "z": 9})
        self.assertEqual(self.out["ways"]["inside"], {"bad": 0, "x": 5, "z": -3})
        self.assertEqual(self.out["ways"]["about"], {"bad": 0, "x": 0, "z": 12})

    def test_no_way_is_said_and_a_far_place_is_made_for(self):
        self.assertIsNone(self.out["shutIn"])
        self.assertIsNone(self.out["tooHigh"])
        self.assertTrue(self.out["farOff"][0])


class WorldGoesByThem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = (WEB / "world.js").read_text(encoding="utf-8")
        cls.page = (WEB / "index.html").read_text(encoding="utf-8")

    def part(self, start, end):
        i = self.src.index(start)
        return self.src[i:self.src.index(end, i)]

    def test_the_rules_are_loaded_before_the_world(self):
        self.assertLess(self.page.index("/world-ground.js"), self.page.index('src="/world.js'))

    def test_agents_and_builders_go_by_ways_that_were_looked_for(self):
        go = self.part("  function goTowards(", "  function driveOn(")
        self.assertIn("planWay(", go)
        self.assertIn("world.plansLeft", go)
        self.assertEqual(self.src.count("goTowards(a, gx, gz,"), 1)
        self.assertEqual(self.src.count("b.walking = goTowards(b,"), 1)

    def test_walk_in_buildings_put_up_walls_floors_and_fittings(self):
        stand = self.part("  function standWalkIn(", "  // What a building of each style")
        for what in ("walkInWalls(at)", "floorsOf(at, floor, ramp", "FITTED[", "clearOfDoor(", "doorPlanters(b)"):
            self.assertIn(what, stand)

    def test_furniture_is_solid_and_leaves_the_door_free(self):
        piece = self.part("  function solidPiece(", "  function flatTris(")
        self.assertIn("clearOfDoor(", piece)
        self.assertIn("'room'", piece)
        self.assertIn("world.roomColliders", self.part("  function queryObstacleHit(", "  function isBlocked("))


if __name__ == "__main__":
    unittest.main()
