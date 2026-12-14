"""A piece of furniture is drawn on the floor space it is given.

`cbm/interiors.py` gives every kind of piece a floor space (its width and depth in the catalogue): that is what is
kept clear of other pieces and of the walls when a room is furnished. `web/world.js` draws the piece
(`buildDetailedInteriorMesh`). The two have to agree, or a sofa that the rules say is clear of the wall is drawn
through it. This draws every kind with the viewer's own code (in Node, with the three.js the page uses) and
measures it against its floor space."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import interiors

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

RUNNER = r"""
const fs = require('fs');
const [,, worldPath, threePath, catPath] = process.argv;
const THREE = require(threePath);
const src = fs.readFileSync(worldPath, 'utf8');
const a = src.indexOf('  function buildDetailedInteriorMesh(it) {');
const b = src.indexOf('\n  }\n', a) + 5;
const build = new Function('THREE', 'getTerrainHeight', 'getSoftBoxGeo', 'world',
  src.slice(a, b) + '; return buildDetailedInteriorMesh;')(THREE, () => 0, (w, h, d) => new THREE.BoxGeometry(w, h, d), {});
const cat = JSON.parse(fs.readFileSync(catPath, 'utf8'));
const out = {}, r = (v) => Math.round(v * 100) / 100;
Object.entries(cat).forEach(([key, c]) => {
  const g = build({ kind: c.kind, x: 0, z: 0, color: c.color });
  g.position.set(0, 0, 0); g.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(g);
  out[key] = { left: r(-box.min.x - c.w / 2), right: r(box.max.x - c.w / 2), back: r(-box.min.z - c.d / 2), front: r(box.max.z - c.d / 2),
    wide: r(box.max.x - box.min.x), deep: r(box.max.z - box.min.z), offX: r((box.min.x + box.max.x) / 2), offZ: r((box.min.z + box.max.z) / 2) };
});
console.log(JSON.stringify(out));
"""

# What is drawn beyond a piece's floor space on purpose, in metres: [left, right, back, front].
#  - the chair of a desk stands in front of it, and the chairs of a table round it: in the space the piece's tag
#    keeps clear for whoever uses it
#  - a palm's leaves spread over its pot, above head height; the bar of a power rack is longer than its frame
BEYOND = {
    "triple_monitor_rig": [0, 0, 0, 0.55], "desk": [0, 0, 0, 0.55],
    "dining_conference_table": [0, 0, 0.45, 0.45],
    "indoor_palm_planter": [0.25, 0.25, 0.25, 0.25], "plant": [0.25, 0.25, 0.25, 0.25],
    "gym_power_rack": [0.1, 0.1, 0.15, 0],
}
SLACK = 0.06        # a rounded edge, a lamp's shade


@unittest.skipUnless(NODE, "node is not installed")
class FurnitureIsDrawnOnItsFloorSpace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        td = Path(cls.td.name)
        (td / "cat.json").write_text(json.dumps(interiors.INTERIOR_CATALOG), encoding="utf-8")
        (td / "run.js").write_text(RUNNER, encoding="utf-8")
        done = subprocess.run([NODE, str(td / "run.js"), str(ROOT / "web" / "world.js"),
                               str(ROOT / "web" / "vendor" / "three.min.js"), str(td / "cat.json")],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        if done.returncode != 0:
            raise AssertionError(done.stderr[-3000:])
        cls.got = json.loads(done.stdout)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_every_kind_in_the_catalogue_is_drawn(self):
        self.assertEqual(set(self.got), set(interiors.INTERIOR_CATALOG))
        for key, m in self.got.items():
            self.assertGreater(m["wide"], 0.3, key)
            self.assertGreater(m["deep"], 0.05, key)

    def test_no_piece_is_drawn_beyond_the_floor_space_it_is_given(self):
        for key, m in self.got.items():
            allowed = BEYOND.get(key, [0, 0, 0, 0])
            for side, most in zip(("left", "right", "back", "front"), allowed):
                self.assertLessEqual(m[side], most + SLACK, f"{key} is drawn {m[side]} m beyond its floor space at the {side}")

    def test_the_sofa_stands_in_the_middle_of_its_floor_space(self):
        # (it was drawn 0.4 m forward of it: clear of the wall by the rules, and through it on the screen)
        for key in ("sectional_sofa", "sofa"):
            m = self.got[key]
            self.assertLessEqual(abs(m["offZ"]), 0.05, key)
            self.assertLessEqual(abs(m["offX"]), 0.05, key)
            self.assertLessEqual(max(m["front"], m["back"]), SLACK, key)


if __name__ == "__main__":
    unittest.main()
