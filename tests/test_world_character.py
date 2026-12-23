"""The character in the 3D world: what they look like and how they move.

The rules live in `web/world.js` and are run here in Node exactly as they are in the page:
- a look is always whole and valid, whatever was saved or asked for
- a figure is built from a look: feet on the ground, the same either side, dressed as the look says
- on foot they pick up speed and lose it, turn to face the way they go, crouch and jump
"""
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

RUNNER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
// the rules of the roads, the traffic, the people on foot and the town are files of their own, loaded before the viewer
['world-roads.js', 'world-traffic.js', 'world-people.js', 'world-town.js', 'world-ground.js'].forEach((f) => require(require('path').join(require('path').dirname(process.argv[2]), f)));
const a = src.indexOf('  // ---- The rules of the town');
const b = src.indexOf('  // ---- Land and street objects read from the map');
if (a < 0 || b < a) throw new Error('the tested functions were not found in world.js');
const api = new Function(src.slice(a, b) + `; return { LOOK_OPTIONS, LOOK_LABELS, LOOK_COLOURS, LOOK_DEFAULT, LOOK_PRESETS, cleanLook, lookFromSeed,
  randomLook, outfitOf, wearOutfit, figureParts, WALKER, newWalker, stepWalker, walkerPose };`)();

// where each part of a figure is, standing: [tag, joint, lowest, highest, left, right, back, front, colour, made of]
const placed = (fig) => {
  const at = (name) => {
    let x = 0, y = 0, z = 0;
    for (let j = fig.joints[name]; j; j = fig.joints[j.parent]) { x += j.at[0]; y += j.at[1]; z += j.at[2]; }
    return [x, y, z];
  };
  return fig.parts.map((p) => {
    const o = at(p.j);
    return { tag: p.tag, j: p.j, lo: o[1] + p.p[1] - p.s[1] / 2, hi: o[1] + p.p[1] + p.s[1] / 2, x: o[0] + p.p[0], w: p.s[0],
      z: o[2] + p.p[2], d: p.s[2], c: p.c, k: p.k };
  });
};
const span = (parts) => ({ lo: Math.min(...parts.map((p) => p.lo)), hi: Math.max(...parts.map((p) => p.hi)) });
const of = (look, tag) => placed(api.figureParts(look)).filter((p) => p.tag === tag || p.tag === tag + 'L' || p.tag === tag + 'R');
const bare = { hair: 'bald', hat: 'none', beard: 'none' };

// every choice there is, tried one at a time on the usual look
const sound = [];
Object.keys(api.LOOK_OPTIONS).forEach((key) => api.LOOK_OPTIONS[key].forEach((value) => {
  const fig = api.figureParts(Object.assign({}, api.LOOK_DEFAULT, { [key]: key === 'extras' ? [value] : value }));
  const all = placed(fig);
  const names = Object.keys(fig.joints);
  sound.push({
    key, value, parts: fig.parts.length,
    jointsInOrder: names.every((n, i) => fig.joints[n].parent === 'root' || names.indexOf(fig.joints[n].parent) < i),
    partsHang: fig.parts.every((p) => !!fig.joints[p.j]),
    sizes: fig.parts.every((p) => p.s.every((v) => v > 0.005 && v < 0.7)),
    colours: fig.parts.every((p) => /^#[0-9a-f]{6}$/.test(p.c)),
    feet: Math.round(span(all).lo * 1000) / 1000,
    labelled: key === 'extras' || !!api.LOOK_LABELS[value],
    // whatever is on the left has its twin on the right
    twins: all.filter((p) => p.tag.endsWith('L')).every((l) => all.some((r) => r.tag === l.tag.slice(0, -1) + 'R'
      && Math.abs(r.x + l.x) < 1e-9 && Math.abs(r.lo - l.lo) < 1e-9 && r.c === l.c)) || value === 'watch',
  });
}));

// walking: run a walker for a while and say where it got to
const run = (inp, secs, w0) => {
  const w = w0 || api.newWalker(0);
  let x = 0, z = 0, top = 0, high = 0;
  const speeds = [];
  for (let t = 0; t < secs; t += 1 / 60) {
    api.stepWalker(w, Object.assign({ fwd: 0, right: 0, camYaw: 0 }, inp), 1 / 60);
    x += w.vx / 60; z += w.vz / 60; top = Math.max(top, w.speed); high = Math.max(high, w.y);
    speeds.push(w.speed);
  }
  return { w: Object.assign({}, w), x, z, top, high, speeds };
};
const jog = run({ fwd: 1 }, 2);
const stopping = run({}, 1, Object.assign(api.newWalker(0), { vx: 0, vz: 4.6, speed: 4.6 }));
const jumper = api.newWalker(0);
let jumps = 0, wasUp = false, peak = 0;
for (let t = 0; t < 3; t += 1 / 60) {
  api.stepWalker(jumper, { fwd: 0, right: 0, camYaw: 0, jump: true }, 1 / 60);     // the key is held all the while
  if (!jumper.onGround && !wasUp) jumps++;
  wasUp = !jumper.onGround; peak = Math.max(peak, jumper.y);
}
const tap = api.newWalker(0); let taps = 0, tapUp = false;
for (let i = 0; i < 240; i++) {
  api.stepWalker(tap, { fwd: 0, right: 0, camYaw: 0, jump: i % 90 < 5 }, 1 / 60);    // pressed again once landed
  if (!tap.onGround && !tapUp) taps++;
  tapUp = !tap.onGround;
}
const poseAt = (speed, phase, more) => api.walkerPose(Object.assign(api.newWalker(0), { speed, phase }, more || {}), 0);

console.log(JSON.stringify({
  clean: {
    junk: [api.cleanLook(null), api.cleanLook('x'), api.cleanLook({ top: 'cape', skin: 'red', height: 'tall', extras: 'chain' })],
    usual: api.cleanLook(api.LOOK_DEFAULT),
    limits: [api.cleanLook({ height: 3 }).height, api.cleanLook({ height: 0.1 }).height, api.cleanLook({ height: 1.034 }).height],
    extras: api.cleanLook({ extras: ['backpack', 'jetpack', 'chain', 'chain'] }).extras,
    colour: api.cleanLook({ topColor: '#AbCdEf', hairColor: '#12345', shoeColor: 'javascript:1' }),
    twice: JSON.stringify(api.cleanLook(api.cleanLook({ hat: 'cap', glasses: 'round' }))) === JSON.stringify(api.cleanLook({ hat: 'cap', glasses: 'round' })),
  },
  seeded: {
    same: JSON.stringify(api.lookFromSeed('Atlas', '#38bdf8')) === JSON.stringify(api.lookFromSeed('Atlas', '#38bdf8')),
    different: new Set(['Atlas', 'Nova', 'Koda', 'Vega', 'builder:1', 'builder:2', 'visitor:a', 'visitor:b'].map((n) => JSON.stringify(api.lookFromSeed(n)))).size,
    ownColour: api.lookFromSeed('Atlas', '#38bdf8').topColor,
    whole: ['Atlas', 'Nova', 'x', ''].every((n) => JSON.stringify(api.cleanLook(api.lookFromSeed(n))) === JSON.stringify(api.lookFromSeed(n))),
    dressed: ['Atlas', 'Nova', 'Koda', 'Vega', 'a', 'b', 'c', 'd', 'e', 'f'].every((n) => api.lookFromSeed(n).top !== 'none'),
  },
  random: (() => {
    let n = 0; const rand = () => { n = (n * 9301 + 49297) % 233280; return n / 233280; };
    const looks = Array.from({ length: 40 }, () => api.randomLook(rand));
    return { whole: looks.every((l) => JSON.stringify(api.cleanLook(l)) === JSON.stringify(l)), different: new Set(looks.map((l) => JSON.stringify(l))).size };
  })(),
  outfit: (() => {
    const me = api.cleanLook({ skin: '#633a20', build: 'athletic', height: 1.08, hair: 'afro', hairColor: '#b3321f', beard: 'goatee', frame: 'narrow' });
    const suit = api.LOOK_PRESETS.find((p) => p.id === 'suit');
    const worn = api.wearOutfit(me, suit.look);
    const back = api.wearOutfit(worn, api.outfitOf(me));
    return {
      body: ['skin', 'build', 'height', 'hair', 'hairColor', 'beard', 'frame'].every((k) => worn[k] === me[k]),
      clothes: [worn.top, worn.bottom, worn.shoes], backAgain: JSON.stringify(back) === JSON.stringify(me),
      presets: api.LOOK_PRESETS.map((p) => JSON.stringify(api.cleanLook(Object.assign({}, api.LOOK_DEFAULT, p.look))) === JSON.stringify(api.wearOutfit(api.LOOK_DEFAULT, p.look))),
      presetCount: api.LOOK_PRESETS.length,
    };
  })(),
  sound,
  figure: {
    standing: span(placed(api.figureParts(bare))),
    eye: api.figureParts(bare).eye,
    tall: [api.figureParts({ height: 0.9 }).scale, api.figureParts({ height: 1.1 }).scale, api.figureParts({ height: 1.1 }).eye],
    widths: ['slim', 'average', 'athletic', 'heavy'].map((build) => of({ build }, 'chest')[0].w),
    waists: ['slim', 'average', 'athletic', 'heavy'].map((build) => of({ build }, 'abdomen')[0].w),
    narrower: of({ frame: 'narrow' }, 'chest')[0].w < of({ frame: 'broad' }, 'chest')[0].w,
    legsApart: ['slim', 'average', 'athletic', 'heavy'].map((build) => { const t = of({ build }, 'thigh'); return Math.min(...t.map((p) => Math.abs(p.x) - p.w / 2)); }),
    skin: '#633a20',
    shorts: of({ bottom: 'shorts', skin: '#633a20' }, 'shin').map((p) => [p.c, p.k]),
    jeans: of({ bottom: 'jeans', bottomColor: '#27364f', skin: '#633a20' }, 'shin').map((p) => [p.c, p.k]),
    teeArms: [of({ top: 'tee', skin: '#633a20' }, 'forearm')[0].c, of({ top: 'tee', topColor: '#ef4444' }, 'sleeve')[0].c],
    hoodieArms: of({ top: 'hoodie', topColor: '#ef4444', skin: '#633a20' }, 'forearm')[0].c,
    noTop: of({ top: 'none', skin: '#633a20' }, 'chest')[0].c,
    hands: of({ top: 'suit', skin: '#633a20' }, 'hand').map((p) => p.c),
    hatOverHair: [of({ hair: 'afro', hat: 'cap' }, 'hairAfro').length, of({ hair: 'afro', hat: 'none' }, 'hairAfro').length, of({ hair: 'afro', hat: 'visor' }, 'hairAfro').length],
    hatColour: of({ hat: 'cap', hatColor: '#ef4444' }, 'hatCrown')[0].c,
    hairColour: of({ hair: 'long', hairColor: '#f472b6' }, 'hairLong')[0].c,
    sandals: of({ shoes: 'sandals', skin: '#633a20' }, 'foot').map((p) => p.c),
    faceForward: ['eye', 'nose', 'mouth'].every((t) => of({}, t).every((p) => p.z > 0.1)),
    backpackBehind: of({ extras: ['backpack'] }, 'backpack')[0].z < -0.1,
  },
  walk: {
    jog: { top: jog.top, after: [jog.speeds[2], jog.speeds[8], jog.speeds[30]], z: jog.z, x: jog.x, gait: jog.w.gait },
    sprint: run({ fwd: 1, sprint: true }, 2).w,
    stroll: run({ fwd: 1, walk: true }, 2).w,
    crouch: run({ fwd: 1, crouch: true }, 2).w,
    crouchSprint: run({ fwd: 1, crouch: true, sprint: true }, 2).w.speed,
    halfStick: run({ fwd: 0.4 }, 2).w,
    diagonal: run({ fwd: 1, right: 1 }, 2).w.speed,
    stopping: { after: [stopping.speeds[5], stopping.speeds[20]], gait: stopping.w.gait },
    right: run({ right: 1 }, 2),
    back: run({ fwd: -1 }, 2),
    camTurned: run({ fwd: 1, camYaw: Math.PI / 2 }, 2),
    firstPerson: run({ right: 1, firstPerson: true, camYaw: 0.4 }, 1).w.heading,
    turnInOneFrame: Math.abs(run({ right: 1 }, 1 / 60).w.heading),
    stillFacing: run({}, 1, Object.assign(api.newWalker(1.2), {})).w.heading,
    jumps, peak, taps, landed: jumper.onGround && jumper.y === 0,
    inTheAir: (() => { const w = api.newWalker(0); api.stepWalker(w, { fwd: 0, right: 0, camYaw: 0, jump: true }, 1 / 60); const up = !w.onGround;
      for (let i = 0; i < 10; i++) api.stepWalker(w, { fwd: 1, right: 0, camYaw: 0 }, 1 / 60);
      const g = api.newWalker(0); for (let i = 0; i < 10; i++) api.stepWalker(g, { fwd: 1, right: 0, camYaw: 0 }, 1 / 60);
      return { up, air: w.speed, ground: g.speed }; })(),
    speeds: api.WALKER,
  },
  pose: {
    still: poseAt(0, 1.3),
    walkA: poseAt(1.7, Math.PI / 2), walkB: poseAt(1.7, 3 * Math.PI / 2),
    sprint: poseAt(8.2, Math.PI / 2),
    crouched: poseAt(0, 0, { crouch: 1 }),
    air: poseAt(3, 1, { onGround: false, y: 0.5 }),
    kneesNeverBackwards: Array.from({ length: 64 }, (_, i) => poseAt(1 + (i % 8), i * 0.2)).every((p) => p.kneeL >= 0 && p.kneeR >= 0),
    finite: Array.from({ length: 64 }, (_, i) => poseAt(i % 9, i * 0.37, { crouch: (i % 3) / 2, landed: (i % 4) * 0.05 }))
      .every((p) => Object.values(p).every((v) => Number.isFinite(v))),
  },
}));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TheCharacter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as td:
            runner = Path(td) / "run.js"
            runner.write_text(RUNNER, encoding="utf-8")
            done = subprocess.run([NODE, str(runner), str(ROOT / "web" / "world.js")], capture_output=True, text=True,
                                  encoding="utf-8", timeout=120)
        if done.returncode != 0:
            raise AssertionError(done.stderr[-2000:])
        cls.out = json.loads(done.stdout)
        cls.src = (ROOT / "web" / "world.js").read_text(encoding="utf-8")

    # ---- a look
    def test_a_look_is_always_whole_whatever_was_saved(self):
        clean = self.out["clean"]
        for look in clean["junk"]:
            self.assertEqual(look, clean["usual"])
        self.assertTrue(clean["twice"])

    def test_height_stays_within_a_tenth_and_extras_are_only_what_there_is(self):
        clean = self.out["clean"]
        self.assertEqual(clean["limits"], [1.1, 0.9, 1.03])
        self.assertEqual(clean["extras"], ["chain", "backpack"])

    def test_a_colour_is_a_six_figure_hex_or_the_usual_one(self):
        colour = self.out["clean"]["colour"]
        self.assertEqual(colour["topColor"], "#abcdef")
        self.assertEqual(colour["hairColor"], self.out["clean"]["usual"]["hairColor"])
        self.assertEqual(colour["shoeColor"], self.out["clean"]["usual"]["shoeColor"])

    def test_everybody_starts_with_a_look_of_their_own_in_their_own_colour(self):
        seeded = self.out["seeded"]
        self.assertTrue(seeded["same"])
        self.assertGreaterEqual(seeded["different"], 7)
        self.assertEqual(seeded["ownColour"], "#38bdf8")
        self.assertTrue(seeded["whole"])
        self.assertTrue(seeded["dressed"])

    def test_a_random_look_is_whole_and_they_differ(self):
        self.assertTrue(self.out["random"]["whole"])
        self.assertGreaterEqual(self.out["random"]["different"], 38)

    def test_an_outfit_changes_the_clothes_and_never_the_body(self):
        outfit = self.out["outfit"]
        self.assertTrue(outfit["body"])
        self.assertEqual(outfit["clothes"], ["suit", "slacks", "dress"])
        self.assertTrue(outfit["backAgain"])
        self.assertGreaterEqual(outfit["presetCount"], 5)
        self.assertTrue(all(outfit["presets"]))

    # ---- the figure
    def test_every_choice_builds_a_sound_figure_with_its_feet_on_the_ground(self):
        self.assertGreaterEqual(len(self.out["sound"]), 50)
        for one in self.out["sound"]:
            with self.subTest(choice=f'{one["key"]}={one["value"]}'):
                self.assertTrue(one["jointsInOrder"] and one["partsHang"])
                self.assertTrue(one["sizes"])
                self.assertTrue(one["colours"])
                self.assertEqual(one["feet"], 0)
                self.assertTrue(one["twins"])
                self.assertTrue(one["labelled"])
                self.assertLessEqual(one["parts"], 80)

    def test_they_stand_one_metre_eighty_three_and_height_scales_them(self):
        fig = self.out["figure"]
        self.assertAlmostEqual(fig["standing"]["lo"], 0, places=6)
        self.assertAlmostEqual(fig["standing"]["hi"], 1.83, delta=0.01)
        self.assertAlmostEqual(fig["eye"], 1.72, delta=0.01)
        self.assertEqual(fig["tall"][:2], [0.9, 1.1])
        self.assertAlmostEqual(fig["tall"][2], 1.72 * 1.1, places=6)

    def test_builds_differ_and_the_legs_never_run_into_each_other(self):
        fig = self.out["figure"]
        self.assertEqual(fig["widths"], sorted(fig["widths"]))
        self.assertGreater(fig["widths"][-1] - fig["widths"][0], 0.08)
        self.assertGreater(fig["waists"][3], fig["waists"][1])
        self.assertTrue(fig["narrower"])
        self.assertTrue(all(gap > 0.005 for gap in fig["legsApart"]), fig["legsApart"])

    def test_clothes_cover_what_they_cover_and_skin_shows_elsewhere(self):
        fig = self.out["figure"]
        self.assertEqual(fig["shorts"], [[fig["skin"], "skin"]] * 2)
        self.assertEqual(fig["jeans"], [["#27364f", "cloth"]] * 2)
        self.assertEqual(fig["teeArms"], [fig["skin"], "#ef4444"])
        self.assertEqual(fig["hoodieArms"], "#ef4444")
        self.assertEqual(fig["noTop"], fig["skin"])
        self.assertEqual(fig["hands"], [fig["skin"]] * 2)
        self.assertEqual(fig["sandals"], [fig["skin"]] * 2)

    def test_a_hat_sits_where_tall_hair_would_be(self):
        fig = self.out["figure"]
        self.assertEqual(fig["hatOverHair"], [0, 1, 1])
        self.assertEqual(fig["hatColour"], "#ef4444")
        self.assertEqual(fig["hairColour"], "#f472b6")

    def test_the_face_is_on_the_front_and_the_backpack_on_the_back(self):
        self.assertTrue(self.out["figure"]["faceForward"])
        self.assertTrue(self.out["figure"]["backpackBehind"])

    # ---- on foot
    def test_they_pick_up_speed_over_a_moment_and_settle_at_a_jog(self):
        jog = self.out["walk"]["jog"]
        speeds = self.out["walk"]["speeds"]
        self.assertLess(jog["after"][0], 1.0)                 # not at full speed in three frames
        self.assertLess(jog["after"][0], jog["after"][1])
        self.assertAlmostEqual(jog["after"][2], speeds["jog"], places=6)
        self.assertAlmostEqual(jog["top"], speeds["jog"], places=6)
        self.assertEqual(jog["gait"], "jog")
        self.assertGreater(jog["z"], 8)
        self.assertAlmostEqual(jog["x"], 0, places=6)

    def test_sprint_walk_and_crouch_each_have_their_own_speed(self):
        walk, speeds = self.out["walk"], self.out["walk"]["speeds"]
        self.assertEqual((walk["sprint"]["gait"], walk["stroll"]["gait"], walk["crouch"]["gait"]), ("sprint", "walk", "crouch"))
        self.assertAlmostEqual(walk["sprint"]["speed"], speeds["sprint"], places=6)
        self.assertAlmostEqual(walk["stroll"]["speed"], speeds["walk"], places=6)
        self.assertAlmostEqual(walk["crouch"]["speed"], speeds["crouch"], places=6)
        self.assertAlmostEqual(walk["crouchSprint"], speeds["crouch"], places=6)      # nobody sprints crouched
        self.assertLess(speeds["crouch"], speeds["walk"])
        self.assertLess(speeds["walk"], speeds["jog"])
        self.assertLess(speeds["jog"], speeds["sprint"])
        self.assertLess(speeds["sprint"], 10)                 # a person, not a car

    def test_a_thumbstick_half_way_over_is_a_walk_and_a_diagonal_is_no_faster(self):
        walk, speeds = self.out["walk"], self.out["walk"]["speeds"]
        self.assertEqual(walk["halfStick"]["gait"], "walk")
        self.assertLessEqual(walk["halfStick"]["speed"], speeds["walk"] + 1e-9)
        self.assertAlmostEqual(walk["diagonal"], speeds["jog"], places=6)

    def test_they_come_to_a_stop_quickly_but_not_at_once(self):
        stopping = self.out["walk"]["stopping"]
        self.assertGreater(stopping["after"][0], 1.0)
        self.assertEqual(stopping["after"][1], 0)
        self.assertEqual(stopping["gait"], "idle")

    def test_they_turn_to_face_the_way_they_go_and_the_camera_does_not_turn_them(self):
        walk = self.out["walk"]
        # the camera looks north (+z): right of it is -x
        self.assertLess(walk["right"]["x"], -6)
        self.assertAlmostEqual(walk["right"]["z"], 0, places=6)
        self.assertAlmostEqual(walk["right"]["w"]["heading"], -math.pi / 2, places=3)
        self.assertAlmostEqual(abs(walk["back"]["w"]["heading"]), math.pi, places=3)
        self.assertLess(walk["back"]["z"], -6)
        self.assertGreater(walk["camTurned"]["x"], 6)         # forward is wherever the camera looks
        self.assertAlmostEqual(walk["camTurned"]["w"]["heading"], math.pi / 2, places=3)
        self.assertLess(walk["turnInOneFrame"], 0.2)          # a turn, not a snap
        self.assertEqual(walk["stillFacing"], 1.2)            # standing still, they keep facing where they were

    def test_in_first_person_they_face_where_the_camera_looks(self):
        self.assertAlmostEqual(self.out["walk"]["firstPerson"], 0.4, places=9)

    def test_a_jump_goes_up_and_comes_down_once_for_each_press(self):
        walk = self.out["walk"]
        self.assertEqual(walk["jumps"], 1)                    # held down: one jump
        self.assertEqual(walk["taps"], 3)                     # pressed three times: three
        self.assertGreater(walk["peak"], 0.6)
        self.assertLess(walk["peak"], 1.1)
        self.assertTrue(walk["landed"])
        self.assertTrue(walk["inTheAir"]["up"])
        self.assertLess(walk["inTheAir"]["air"], walk["inTheAir"]["ground"] * 0.5)      # little steering in the air

    # ---- how they hold themselves
    def test_standing_still_the_legs_are_straight(self):
        still = self.out["pose"]["still"]
        self.assertEqual((still["hipL"], still["hipR"], still["kneeL"], still["kneeR"]), (0, 0, 0, 0))
        self.assertLess(abs(still["lean"]), 0.01)
        self.assertLess(abs(still["shoulderL"]), 0.03)

    def test_walking_the_legs_swing_opposite_and_each_arm_goes_with_the_other_leg(self):
        a, b = self.out["pose"]["walkA"], self.out["pose"]["walkB"]
        self.assertGreater(a["hipL"], 0.3)
        self.assertAlmostEqual(a["hipL"], -a["hipR"], places=9)
        self.assertLess(a["shoulderL"], -0.2)                 # left leg forward, left arm back
        self.assertGreater(a["shoulderR"], 0.2)
        self.assertAlmostEqual(a["hipL"], -b["hipL"], places=9)       # half a stride on, the other way round
        self.assertTrue(self.out["pose"]["kneesNeverBackwards"])
        self.assertTrue(self.out["pose"]["finite"])

    def test_a_sprint_is_a_longer_stride_with_bent_arms_leaning_in(self):
        walk, sprint = self.out["pose"]["walkA"], self.out["pose"]["sprint"]
        self.assertGreater(sprint["hipL"], walk["hipL"] + 0.2)
        self.assertGreater(sprint["elbowL"], walk["elbowL"] + 0.5)
        self.assertGreater(sprint["lean"], walk["lean"] + 0.1)

    def test_crouched_they_are_lower_and_in_the_air_their_knees_come_up(self):
        pose = self.out["pose"]
        self.assertGreater(pose["crouched"]["drop"], 0.2)
        self.assertGreater(pose["crouched"]["kneeL"], 1.0)
        self.assertGreater(pose["air"]["kneeL"], 0.5)
        self.assertGreater(pose["air"]["armOut"], 0.3)
        self.assertEqual(pose["air"]["drop"], 0)

    # ---- in the page
    def test_everybody_in_the_world_is_built_from_a_look(self):
        self.assertNotIn("getSoftBoxGeo(0.68, 0.84, 0.40", self.src)       # the old one-size figure is gone
        self.assertIn("buildHumanoidMesh(a.color, false, lookFor(a.name, a.color))", self.src)
        self.assertIn("buildHumanoidMesh('#f59e0b', false, lookFor('Owner'))", self.src)
        self.assertEqual(self.src.count("return dressFigure(g, look || lookFromSeed("), 1)

    def test_on_foot_the_page_uses_the_walker_and_nobody_walks_at_car_speed(self):
        self.assertIn("stepWalker(w, {", self.src)
        self.assertNotIn("world.keys['shift'] ? 18.0 : 10.5", self.src)
        self.assertIn("ag.yaw = world.inCarId ? cam.yaw : world.walker.heading", self.src)

    def test_the_wardrobe_is_reachable_and_keeps_what_was_chosen(self):
        for needle in ("openWardrobe, closeWardrobe, setWardrobeTab", "'👕 Wardrobe'", "k === 'o'",
                       "writeStored(LOOKS_KEY, world.looks)", "const isOrbitCamera = !!world.wardrobe ||"):
            self.assertIn(needle, self.src)


if __name__ == "__main__":
    unittest.main()
