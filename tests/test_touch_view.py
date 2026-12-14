"""The 3D world in the hand (web/world.js, "A phone in the hand" and "On a touch screen").

On a phone the world is explored with thumbs: a stick that comes to where the thumb is put down, buttons big enough
to hit, a view that glides on a little after a swipe, two taps to come closer, a full-screen button that is always
in reach, and a town drawn only as sharp as the phone can keep up with. The sums behind these are plain functions;
this runs the viewer's own code for them in Node, and reads the page's code for where they are used."""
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
const a = src.indexOf('  // ---- A phone in the hand');
const b = src.indexOf('  // ---- The character: how they look');
if (a < 0 || b < a) throw new Error('the tested functions were not found in world.js');
const api = new Function(src.slice(a, b) + `; return { STICK_DEAD, stickVector, stickHome, swipeSpeed, glideStep,
  GLIDE_FROM_PX_S, GLIDE_MOST_PX_S, SHARP_STEPS, SHARP_SLOW_MS, SHARP_QUICK_MS, sharpnessStep, sharpnessOf };`)();
const out = { dead: api.STICK_DEAD, steps: api.SHARP_STEPS, slowMs: api.SHARP_SLOW_MS, quickMs: api.SHARP_QUICK_MS,
  glideFrom: api.GLIDE_FROM_PX_S, glideMost: api.GLIDE_MOST_PX_S };

// the stick
out.stick = {
  still: api.stickVector(0, 0, 28),
  resting: api.stickVector(2, -2, 28),                    // inside the dead middle
  half: api.stickVector(0, -14, 28),
  full: api.stickVector(0, -28, 28),
  beyond: api.stickVector(60, 80, 28),                     // a thumb well past the ring
  justOut: api.stickVector(28 * api.STICK_DEAD + 0.5, 0, 28),
};
out.home = {
  middle: api.stickHome(90, 100, 172, 190, 42),
  corner: api.stickHome(4, 186, 172, 190, 42),
  farCorner: api.stickHome(170, 3, 172, 190, 42),
  small: api.stickHome(10, 10, 60, 60, 42),                // a corner smaller than the ring: it stays in one place
};

// the glide
const trail = (speed, n, step) => Array.from({ length: n }, (_, i) => ({ t: 10 + i * step, x: 100 + speed * i * step, y: 50 }));
const moving = trail(900, 6, 0.016);
out.swipe = {
  moving: api.swipeSpeed(moving, moving[5].t + 0.01),
  rested: api.swipeSpeed(moving, moving[5].t + 0.25),      // the finger stopped a quarter of a second before lifting
  slow: api.swipeSpeed(trail(60, 6, 0.016), 10.09),
  fast: api.swipeSpeed(trail(9000, 6, 0.016), 10.09),
  one: api.swipeSpeed([{ t: 10, x: 1, y: 1 }], 10.01),
  none: api.swipeSpeed([], 10),
  // an old move a long way back in the trail does not count: only the last moments do
  lastMoments: api.swipeSpeed([{ t: 9, x: -5000, y: 50 }].concat(moving), moving[5].t + 0.01),
};
{
  let v = [900, 0], far = 0, t = 0, frames = 0;
  while (v && frames < 2000) { far += v[0] / 60; v = api.glideStep(v, 1 / 60); t += 1 / 60; frames++; }
  out.glide = { far, t, ended: v === null, slower: api.glideStep([900, 0], 0.1)[0], same: api.glideStep([900, 0], 0)[0] };
}

// how sharp the town is drawn
const run = (state, gap, work, seconds) => { let s = state; for (let i = 0; i < seconds * 60; i++) s = api.sharpnessStep(s, gap, work, 1 / 60); return s; };
{
  const fine = run(null, 16.7, 6, 30);
  const slow1 = run(null, 33, 8, 1.5), slow3 = run(null, 33, 8, 2.5), slowLong = run(null, 33, 8, 60);
  const busy = run(null, 33, 30, 60);                      // slow, but it is the page's own code that is slow
  const between = run({ step: 2 }, 21, 6, 60);             // neither too slow nor with room to spare: it stays
  const up = run({ step: 2 }, 16.7, 6, 7), upAll = run({ step: 2 }, 16.7, 6, 30);
  // it goes up a step, cannot hold it, and comes back down: then it waits before trying again, longer each time
  let s = run({ step: 2 }, 16.7, 6, 6.5);
  const wentUp = s.step;
  s = run(s, 33, 8, 2.5);
  const cameDown = s.step, wait1 = s.wait, backoff1 = s.backoff;
  const during = run(s, 16.7, 6, 20).step;                 // room to spare, but still waiting
  let s2 = run(s, 16.7, 6, 40);
  const after = s2.step;
  s2 = run(s2, 33, 8, 2.5);
  out.sharp = { fine: fine.step, slow1: slow1.step, slow3: slow3.step, slowLong: slowLong.step, busy: busy.step, between: between.step,
    up: up.step, upAll: upAll.step, wentUp, cameDown, wait1, backoff1, during, after, wait2: s2.wait, backoff2: s2.backoff, downAgain: s2.step };
}
out.of = {
  phone: api.SHARP_STEPS.map((_, i) => api.sharpnessOf(i, 3)),
  two: api.SHARP_STEPS.map((_, i) => api.sharpnessOf(i, 2)),
  plain: api.SHARP_STEPS.map((_, i) => api.sharpnessOf(i, 1)),
  zoomedOut: api.SHARP_STEPS.map((_, i) => api.sharpnessOf(i, 0.8)),
  wild: [api.sharpnessOf(-3, 2), api.sharpnessOf(99, 2), api.sharpnessOf(0, undefined)],
};
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TheSums(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            runner = Path(tmp) / "run.js"
            runner.write_text(RUNNER, encoding="utf-8")
            done = subprocess.run([NODE, str(runner), str(WORLD_JS)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        if done.returncode != 0:
            raise AssertionError(done.stderr[-3000:])
        cls.out = json.loads(done.stdout)

    def test_a_thumb_resting_on_the_stick_is_not_a_step(self):
        s = self.out["stick"]
        self.assertEqual((s["still"]["x"], s["still"]["y"]), (0, 0))
        self.assertEqual((s["resting"]["x"], s["resting"]["y"]), (0, 0))
        # the knob still follows the thumb, so the thumb sees it is held
        self.assertAlmostEqual(s["resting"]["kx"], 2, places=6)
        self.assertGreater(s["justOut"]["x"], 0)
        self.assertLess(s["justOut"]["x"], 0.05)

    def test_the_push_grows_evenly_to_full_at_the_ring(self):
        s, dead = self.out["stick"], self.out["dead"]
        self.assertAlmostEqual(s["half"]["y"], -(0.5 - dead) / (1 - dead), places=6)
        self.assertAlmostEqual(s["full"]["y"], -1, places=6)
        self.assertEqual(s["full"]["x"], 0)
        # held right over is what makes a sprint (`stickFullFor` asks for more than 0.92)
        self.assertGreater(abs(s["full"]["y"]), 0.92)

    def test_a_thumb_past_the_ring_is_a_full_push_and_the_knob_stays_in_it(self):
        b = self.out["stick"]["beyond"]
        self.assertAlmostEqual((b["x"] ** 2 + b["y"] ** 2) ** 0.5, 1, places=6)
        self.assertAlmostEqual(b["x"] / b["y"], 60 / 80, places=6)
        self.assertAlmostEqual((b["kx"] ** 2 + b["ky"] ** 2) ** 0.5, 28, places=6)

    def test_the_stick_comes_to_the_thumb_and_stays_whole_on_the_screen(self):
        h = self.out["home"]
        self.assertEqual(h["middle"], [90, 100])
        self.assertEqual(h["corner"], [42, 148])
        self.assertEqual(h["farCorner"], [130, 42])
        self.assertEqual(h["small"], [42, 42])

    def test_a_finger_lifted_while_moving_glides_and_one_that_rested_does_not(self):
        s = self.out["swipe"]
        self.assertAlmostEqual(s["moving"][0], 900, delta=1)
        self.assertAlmostEqual(s["moving"][1], 0, delta=1e-6)
        self.assertIsNone(s["rested"])
        self.assertIsNone(s["slow"])
        self.assertIsNone(s["one"])
        self.assertIsNone(s["none"])
        self.assertAlmostEqual(s["lastMoments"][0], 900, delta=1)

    def test_a_flick_is_held_to_a_top_speed(self):
        self.assertAlmostEqual(self.out["swipe"]["fast"][0], self.out["glideMost"], delta=1)

    def test_a_glide_is_short_and_ends(self):
        g = self.out["glide"]
        self.assertTrue(g["ended"])
        self.assertLess(g["t"], 0.8)                             # over in under a second
        self.assertGreater(g["far"], 60)                         # it carries on by some of what the finger was doing
        self.assertLess(g["far"], 900 * 0.15)                    # and by no more than a seventh of a second of it
        self.assertLess(g["slower"], 900 * 0.5)
        self.assertEqual(g["same"], 900)

    def test_a_phone_that_keeps_up_is_drawn_at_full_sharpness(self):
        self.assertEqual(self.out["sharp"]["fine"], 0)

    def test_frames_that_come_slowly_for_two_seconds_cost_a_step_of_sharpness(self):
        s = self.out["sharp"]
        self.assertEqual(s["slow1"], 0)                          # a second and a half of it: not yet
        self.assertEqual(s["slow3"], 1)
        self.assertEqual(s["slowLong"], len(self.out["steps"]) - 1)     # and it goes no lower than the last step

    def test_a_frame_slow_in_the_pages_own_code_is_not_helped_by_fewer_dots(self):
        self.assertEqual(self.out["sharp"]["busy"], 0)

    def test_it_stays_where_it_is_between_too_slow_and_room_to_spare(self):
        self.assertEqual(self.out["sharp"]["between"], 2)

    def test_room_to_spare_for_six_seconds_gives_a_step_back(self):
        s = self.out["sharp"]
        self.assertEqual(s["up"], 1)
        self.assertEqual(s["upAll"], 0)

    def test_a_step_up_it_cannot_hold_makes_it_wait_longer_each_time(self):
        s = self.out["sharp"]
        self.assertEqual((s["wentUp"], s["cameDown"]), (1, 2))
        self.assertGreater(s["wait1"], 30)
        self.assertEqual(s["during"], 2)                         # room to spare, and it does not try again yet
        self.assertEqual(s["after"], 1)                          # the wait over, it tries
        self.assertEqual(s["downAgain"], 2)
        self.assertGreater(s["wait2"], s["wait1"] * 1.5)
        self.assertEqual(s["backoff2"], s["backoff1"] * 2)

    def test_sharpness_is_never_more_than_twice_nor_under_one(self):
        o, steps = self.out["of"], self.out["steps"]
        self.assertEqual(steps[0], 1)
        self.assertEqual(steps, sorted(steps, reverse=True))
        self.assertEqual(o["phone"][0], 2)                       # a screen of three dots to one is drawn at two
        self.assertEqual(o["phone"], o["two"])
        self.assertEqual(o["two"][-1], 1)
        self.assertTrue(all(a > b for a, b in zip(o["two"], o["two"][1:])))
        self.assertEqual(o["plain"], [1] * len(steps))           # a plain screen is left as it is
        self.assertEqual(o["zoomedOut"], [0.8] * len(steps))
        self.assertEqual(o["wild"], [2, 1, 1])


class WhereTheyAreUsed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = WORLD_JS.read_text(encoding="utf-8")

    def has(self, text):
        self.assertTrue(text in self.src, "not in world.js: " + text[:120])

    def test_a_first_touch_makes_the_controls_those_of_a_touch_screen(self):
        self.has("world.touchUi = world.touchUi || touchScreen();")
        self.assertEqual(self.src.count("sawTouch();"), 2)       # the view and the stick's corner
        self.has("(world.navBtnEls || []).forEach((b) => round(b, touch ? 42 : 32")
        self.has("(world.actBtnEls || []).forEach((b) => round(b, touch ? 46 : 38")
        # a phone zooms with two fingers: its zoom buttons make way
        self.has("(world.zoomBtnEls || []).forEach((b) => { b.style.display = touch ? 'none' : 'flex'; });")

    def test_the_stick_stands_where_the_thumb_comes_down(self):
        self.has("const [hx, hy] = stickHome(t.clientX - r.left, t.clientY - r.top, r.width, r.height, half);")
        self.has("const v = stickVector(cx - world.joyOrigin.x, cy - world.joyOrigin.y, world.joyReach || 23);")
        # a tap in the stick's corner that does not move is still a tap on what is under it
        self.has("if (down && down.moved < 10 && performance.now() - down.t < 300) tapForPieceTag(t.clientX, t.clientY);")
        self.has("joyZone.addEventListener('touchcancel', resetJoy);")

    def test_full_screen_is_in_reach_and_nothing_covers_the_map(self):
        self.has("world.navBtnEls = [world.fsBtnEl, world.navModeBtnEl, zoomIn, zoomOut, tiltBtn, homeBtn];")
        self.has("world.fsBtnEl = h('button', { style: navPillStyle + ';border-color:rgba(56,189,248,.6)', onclick: () => toggleFullscreen() }, '⛶');")
        self.has("[world.fsBtnEl, world.fsTopBtnEl].forEach((b) => {")
        self.assertNotIn("of-fs-exit", self.src)                 # (the old way out sat on top of the little map)

    def test_the_view_glides_and_two_taps_come_closer(self):
        self.has("    stepGlide(dt);\n    stepWorld(dt, nowSec);")
        self.has("const v = swipeSpeed(world.lookTrail, now);")
        self.has("zoomAtPointer(0.6, up.clientX, up.clientY);")
        # a finger put down stops a glide
        self.has("        sawTouch();\n        world.glide = null;\n        world.lookTrail = [];")

    def test_the_town_is_drawn_as_sharp_as_the_phone_keeps_up_with(self):
        self.has("const sharp = sharpnessNow(dpr, away);")
        self.has("renderer.setPixelRatio(sharp);\n      renderer.setSize(W, H, false);")
        # the words and the little map over the town keep the screen's own sharpness
        self.has("const hw = Math.round(W * dpr), hh = Math.round(H * dpr);")
        self.has("if (world.sharpSeenFor > 4) world.sharp = sharpnessStep(world.sharp, world.sharpGapMs, world.frameMs || 0, away);")

    def test_a_long_press_selects_nothing_and_a_lost_touch_lets_go(self):
        self.has("user-select:none;-webkit-user-select:none;-webkit-touch-callout:none;-webkit-tap-highlight-color:transparent;overscroll-behavior:none")
        self.has("ontouchcancel: holdSpace ? () => { delete world.keys[' ']; } : null,")

    def test_the_numbers_can_be_read_from_outside(self):
        self.has("sharpness: Math.round(world.renderer.getPixelRatio() * 100) / 100")
        self.has("touch: { on: !!world.touchUi,")


if __name__ == "__main__":
    unittest.main()
