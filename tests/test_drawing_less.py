"""The 3D view draws fewer separate things (web/world.js, "Drawing less").

A frame costs most in how many separate meshes it draws. A building the builders put up, a street prop and a piece
of furniture are each merged into at most three shapes (what is lit, what glows, what is glass) that look the
same; the props of a square of town share those three; and a room's furniture is drawn only when the room is
near. The buildings of a quarter of a map cell are merged the same way, with the pictured fronts that share a
picture and the outlines; every car of a kind is drawn from one shared set of shapes; and the dressing of a street
(the small things a chunk brings, `cbm/dressing.py`) is one shape a quarter, made and drawn when it is near. This runs the viewer's own code in Node, with the three.js the page uses."""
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

RUNNER = r"""
const fs = require('fs');
const [,, worldPath, threePath] = process.argv;
const THREE = require(threePath);
require(require('path').join(require('path').dirname(worldPath), 'world-ground.js'));
const src = fs.readFileSync(worldPath, 'utf8');
const cut = (from, to) => { const a = src.indexOf(from), b = src.indexOf(to, a); if (a < 0 || b < 0) throw new Error('not found: ' + from); return src.slice(a, b); };
const code = [
  cut('  // ---- Drawing less', '  // What a kind of vehicle is made of, merged'),
  cut('  function buildCityPropMesh(p) {', '  // What of a prop is solid'),
  cut('  function getSoftBoxGeo(w, h, d, radius) {', '  function addPooledBox('),
  cut('  function siteOf(b) {', '  function flatTris(ring, holes) {'),
  cut('  function rampGeo(ramp, base, low) {', '  function groundChangedAt('),
  cut('  function addWalkInBuilding(outerParent, b) {', '  function rebuildCanonicalVenues() {'),
].join('\n');
const world = { beacons: [], cityProps: [], buildings: [], propsGroup: new THREE.Group(), decorGroup: new THREE.Group(), buildingUpgrades: {} };
let propsBuilt = 0;
const VENUES = [{ id: 'v', x: 500, z: 500, w: 20, d: 20 }];
const api = new Function('THREE', 'world', 'getStandHeight', 'getTerrainHeight', 'makeCanvasTex', 'addCollider', '_softBoxPool', '_pooledStdMats', 'VENUES', 'getStreetHeight', 'buildingSite', 'doorRamp',
  code + `; const built = buildCityPropMesh; buildCityPropMesh = (p) => { api_count(); return built(p); };
  return { bakeGroup, bakeKind, rebuildCityProps, roomSeen, showRoomsNear, addWalkInBuilding, buildProp: built, ROOM_SEEN_M, PROP_CELL_M,
    mergeEdges, disposeBaked, carDrawnTogether, drawCarsTogether, CAR_FAR_M, dressTemplate, dressShape, dressMesh, dressOfChunk, showDressingNear,
    DRESS_SEEN_M, DRESS_ROOF_SEEN_M };`
    .replace('api_count()', 'world.__built++'))(THREE, world, (x, z) => (world.__ground ? world.__ground(x, z) : 0), () => 0, () => new THREE.Texture(), () => {}, new Map(), new Map(), VENUES, () => 0, globalThis.CBMRules.buildingSite, globalThis.CBMRules.doorRamp);
world.__built = 0;

const meshes = (root) => { let n = 0; root.traverse((o) => { if (o.isMesh) n++; }); return n; };
const tris = (root) => { let n = 0; root.traverse((o) => { if (o.isMesh) n += (o.geometry.index ? o.geometry.index.count : o.geometry.attributes.position.count) / 3; }); return n; };
const box = (root) => { root.updateMatrixWorld(true); const b = new THREE.Box3().setFromObject(root, true); return [b.min.x, b.min.y, b.min.z, b.max.x, b.max.y, b.max.z].map((v) => Math.round(v * 100) / 100); };
const near = (a, b) => a.every((v, i) => Math.abs(v - b[i]) <= 0.02);       // (a merged corner is kept as a 32-bit number)
const out = {};

// 1. a group of boxes of the three kinds, a textured one, one that flashes and one that is switched off
{
  const g = new THREE.Group(); g.position.set(40, 2, -30); g.rotation.y = 0.7;
  const red = new THREE.MeshStandardMaterial({ color: '#ff0000' }), blue = new THREE.MeshStandardMaterial({ color: '#0000ff', roughness: 0.2 });
  const neon = new THREE.MeshStandardMaterial({ color: '#111111', emissive: '#00ff00', emissiveIntensity: 1.1 });
  const glass = new THREE.MeshStandardMaterial({ color: '#88ccff', transparent: true, opacity: 0.4 });
  const tex = new THREE.MeshStandardMaterial({ map: new THREE.Texture() });
  const flash = new THREE.MeshStandardMaterial({ color: '#ff0000', emissive: '#ff0000', emissiveIntensity: 1.5 });
  world.beacons.push({ a: flash, b: flash });
  const add = (mat, x, sx) => { const m = new THREE.Mesh(new THREE.BoxGeometry(sx || 1, 1, 1), mat); m.position.x = x; m.castShadow = true; g.add(m); return m; };
  for (let i = 0; i < 6; i++) add(i % 2 ? red : blue, i * 2);
  add(neon, 12); add(neon, 14); add(glass, 16); add(tex, 18); add(flash, 20); add(red, 22).visible = false;
  const inner = new THREE.Group(); inner.position.set(0, 3, 0); inner.rotation.x = 0.4; inner.scale.set(1, 2, 1); g.add(inner);
  inner.add(new THREE.Mesh(new THREE.CylinderGeometry(0.5, 0.5, 2, 8), blue));
  const before = { meshes: meshes(g), tris: tris(g), box: box(g) };
  api.bakeGroup(g);
  const kinds = g.children.filter((c) => c.userData.baked).map((c) => c.userData.baked).sort();
  const lit = g.children.find((c) => c.userData.baked === 'lit'), glow = g.children.find((c) => c.userData.baked === 'glow');
  const cols = new Set(); for (let i = 0; i < lit.geometry.attributes.color.count; i++) cols.add([0, 1, 2].map((k) => Math.round(lit.geometry.attributes.color.array[i * 3 + k] * 10) / 10).join(','));
  const gcol = [0, 1, 2].map((k) => glow.geometry.attributes.color.array[k]);
  let unit = true; const na = lit.geometry.attributes.normal; for (let i = 0; i < na.count; i++) if (Math.abs(Math.hypot(na.getX(i), na.getY(i), na.getZ(i)) - 1) > 1e-3) unit = false;
  out.group = { before, after: { meshes: meshes(g), tris: tris(g), box: box(g) }, kinds, litColours: [...cols].sort(), glowColour: gcol, unitNormals: unit,
    keptTextured: g.children.some((c) => c.material === tex), keptFlashing: g.children.some((c) => c.material === flash),
    keptHidden: g.children.some((c) => c.material === red && !c.visible), litShadow: lit.castShadow, glowShadow: glow.castShadow };
  world.beacons.length = 0;
}

// 2. every kind of street prop: merged, it fills the same space
{
  const kinds = ['neon_arch', 'holo_billboard', 'food_truck', 'charging_station', 'street_stage', 'yacht', 'helipad', 'basketball_court', 'osm_building',
    'fire_hydrant', 'bus_shelter', 'crosswalk_signal', 'utility_pole', 'mailbox_usps', 'street_bench', 'park_gazebo', 'solar_streetlight', 'highway_gantry', 'sculpture'];
  out.props = {};
  kinds.forEach((kind) => {
    const p = { id: 'p-' + kind, kind, x: 10, z: 20, heading_deg: 90, color: '#f472b6', height_m: 18 };
    const g = api.buildProp(p); const before = { meshes: meshes(g), tris: tris(g), box: box(g) };
    api.bakeGroup(g);
    out.props[kind] = { before: before.meshes, after: meshes(g), sameTris: tris(g) === before.tris, sameBox: near(box(g), before.box), boxes: [before.box, box(g)] };
  });
}

// 3. a town's worth of props: three shapes a square, and a prop that has not changed is not built again
{
  const kinds = ['fire_hydrant', 'street_bench', 'solar_streetlight', 'neon_arch', 'bus_shelter', 'charging_station', 'osm_building', 'park_gazebo'];
  world.cityProps = [];
  for (let i = 0; i < 160; i++) world.cityProps.push({ id: 'prp-' + i, kind: kinds[i % kinds.length], x: -170 + (i % 16) * 22, z: -170 + Math.floor(i / 16) * 36, heading_deg: (i * 37) % 360, height_m: 18 });
  let apart = 0, t = 0;
  world.cityProps.forEach((p) => { const g = api.buildProp(p); apart += meshes(g); t += tris(g); });
  world.__built = 0;
  api.rebuildCityProps();
  const first = { built: world.__built, meshes: meshes(world.propsGroup), tris: tris(world.propsGroup), squares: world.propCounts.squares, box: box(world.propsGroup) };
  const whole = new THREE.Group(); world.cityProps.forEach((p) => whole.add(api.buildProp(p)));
  world.__built = 0;
  world.cityProps[5] = { ...world.cityProps[5], x: world.cityProps[5].x + 3 };
  world.cityProps.push({ id: 'prp-new', kind: 'street_bench', x: 0, z: 0 });
  world.cityProps.splice(40, 1);
  api.rebuildCityProps();
  out.town = { apart, apartTris: t, first, sameBox: near(first.box, box(whole)), builtAgain: world.__built, after: meshes(world.propsGroup),
    kept: world.propBakes.size, cell: api.PROP_CELL_M,
    widest: Math.max(...world.propsGroup.children.map((c) => { c.geometry.computeBoundingBox(); const b = c.geometry.boundingBox; return Math.max(b.max.x - b.min.x, b.max.z - b.min.z); })) };
}

// 4. a building the builders put up
{
  const outer = new THREE.Group();
  const b = { id: 'bld-1', x: 60, z: -40, w: 14, h: 6.6, d: 12, door: 'south', wall: '#273142', col: '#38bdf8', style: 'data_center', detail_level: 5 };
  api.addWalkInBuilding(outer, b);
  const lit = []; outer.traverse((o) => { if (o.isMesh && o.userData.baked) lit.push(o.userData.baked); });
  const em = new THREE.Group(); api.addWalkInBuilding(em, { ...b, id: 'bld-2', style: 'emergency', detail_level: 1 });
  out.building = { meshes: meshes(outer), baked: lit.sort(), box: box(outer), textured: (() => { let n = 0; outer.traverse((o) => { if (o.isMesh && o.material.map) n++; }); return n; })(),
    emergency: meshes(em), flashing: (() => { let n = 0; em.traverse((o) => { if (o.isMesh && world.beacons.some((x) => x.a === o.material || x.b === o.material)) n++; }); return n; })() };
}

// 5. a room's furniture is drawn when the room is near
{
  const room = { x: 100, z: 50, w: 14, d: 12 }, R = api.ROOM_SEEN_M;
  out.room = { reach: R, inside: api.roomSeen(room, [[100, 50]], false), near: api.roomSeen(room, [[100 + 7 + R - 1, 50]], false),
    far: api.roomSeen(room, [[100 + 7 + R + 1, 50]], false), stays: api.roomSeen(room, [[100 + 7 + R + 1, 50]], true), goes: api.roomSeen(room, [[100 + 7 + R + 7, 50]], true),
    either: api.roomSeen(room, [[900, 900], [100, 40]], false), corner: api.roomSeen(room, [[100 + 7 + R, 50 + 6 + R]], false) };
  const a = new THREE.Group(); a.userData.room = room; a.visible = false; a.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial()));
  const c = new THREE.Group(); c.userData.room = { x: 400, z: 400, w: 14, d: 12 }; c.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial()));
  world.decorGroup.add(a, c); world.cam = { x: 95, z: 55 }; world.camera = new THREE.PerspectiveCamera(); world.camera.position.set(95, 20, 70);
  api.showRoomsNear();
  out.rooms = { near: a.visible, far: c.visible, counts: world.roomCounts };
}

// 6. the buildings of a quarter of a map cell: plain parts, fronts that share a picture, and outlines
{
  const q = new THREE.Group(); q.position.set(160, 0, -160);
  const wall = new THREE.MeshStandardMaterial({ color: '#888888' });
  const front = new THREE.MeshStandardMaterial({ map: new THREE.Texture() }), other = new THREE.MeshStandardMaterial({ map: new THREE.Texture() });
  const lineMat = new THREE.LineBasicMaterial({ color: '#000000' });
  for (let i = 0; i < 6; i++) {
    const b = new THREE.Group(); b.position.set(i * 20, 0, 0); b.rotation.y = i * 0.3; q.add(b);
    b.add(new THREE.Mesh(new THREE.BoxGeometry(8, 10, 8), wall));
    const f = new THREE.Mesh(new THREE.PlaneGeometry(8, 10), i < 4 ? front : other); f.position.set(0, 0, 4.01); f.castShadow = true; b.add(f);
    const e = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(8, 10, 8)), lineMat); b.add(e);
  }
  const before = { meshes: meshes(q), tris: tris(q), box: box(q) };
  let lineCorners = 0; q.traverse((o) => { if (o.isLineSegments) lineCorners += o.geometry.attributes.position.count; });
  api.bakeGroup(q, true); api.mergeEdges(q);
  const pictured = q.children.filter((c) => c.userData.baked === 'pictured'), lines = []; q.traverse((o) => { if (o.isLineSegments) lines.push(o); });
  const uvs = pictured.map((p) => { const u = p.geometry.attributes.uv; let lo = 9, hi = -9; for (let i = 0; i < u.count; i++) { lo = Math.min(lo, u.getX(i), u.getY(i)); hi = Math.max(hi, u.getX(i), u.getY(i)); } return [lo, hi]; });
  const plain = new THREE.Group(); for (let i = 0; i < 3; i++) { const f = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), front); f.position.x = i * 3; plain.add(f); }
  api.bakeGroup(plain);                                    // (without `withPictures` a pictured mesh is left as it was)
  out.quarter = { before, after: { meshes: meshes(q), tris: tris(q), box: box(q) }, children: q.children.length,
    pictured: pictured.map((p) => [p.material === front ? 'front' : p.material === other ? 'other' : '?', p.geometry.attributes.position.count / 3, p.castShadow]).sort(),
    uvs, lines: lines.length, lineCorners: [lineCorners, lines[0].geometry.attributes.position.count], lineKind: lines[0].userData.baked,
    plainLeft: meshes(plain) };
  let freed = 0; q.traverse((o) => { if (o.geometry) o.geometry.addEventListener('dispose', () => freed++); });
  api.disposeBaked(q);
  out.quarter.freed = freed;
}

// 7. cars: every car of a kind is drawn from the same few shapes
{
  world.scene = new THREE.Scene(); world.carsDrawn = null; world.carDraw = null;
  world.camera = new THREE.PerspectiveCamera(60, 1.5, 0.5, 2000); world.camera.position.set(0, 12, 40); world.camera.lookAt(0, 0, 0);
  world.camera.updateMatrixWorld(true); world.camera.updateProjectionMatrix();
  const geos = { paint: new THREE.BoxGeometry(2, 1, 4), glass: new THREE.BoxGeometry(1.8, 0.6, 2), head: new THREE.BoxGeometry(0.3, 0.2, 0.1), chrome: new THREE.BoxGeometry(2, 0.1, 0.1) };
  const glassMat = new THREE.MeshStandardMaterial({ color: '#223344', transparent: true, opacity: 0.6 }), chromeMat = new THREE.MeshStandardMaterial({ color: '#cccccc' });
  const car = (x, z, colour, kind) => {
    const g = new THREE.Group(); g.position.set(x, 0, z);
    const paint = new THREE.Mesh(geos.paint, new THREE.MeshStandardMaterial({ color: colour, roughness: 0.19 }));
    const glass = new THREE.Mesh(geos.glass, glassMat), chrome = new THREE.Mesh(geos.chrome, chromeMat);
    const head = new THREE.Mesh(geos.head, new THREE.MeshBasicMaterial({ color: '#ffffee' }));
    [paint, glass, chrome, head].forEach((m) => g.add(m));
    g.userData.paint = paint.material;
    api.carDrawnTogether(g, kind, { paint, glass, chrome, head });
    world.scene.add(g);
    return { g, paint, glass, chrome, head };
  };
  const cars = [];
  for (let i = 0; i < 40; i++) cars.push(car(-20 + (i % 10) * 4, -10 + Math.floor(i / 10) * 6, i % 2 ? '#ff0000' : '#0000ff', i < 30 ? 'sedan|0' : 'van|0'));
  const behind = car(0, 400, '#00ff00', 'sedan|0'), far = car(0, -200, '#00ff00', 'sedan|0');       // behind the eye; in view but far off
  const sets = () => Object.fromEntries([...world.carDraw.sets].map(([k, s]) => [k, s.inst.count]));
  const drawnParts = () => { let n = 0; world.scene.traverse((o) => { if (o.isMesh && !o.isInstancedMesh && o.layers.mask === 1) n++; }); return n; };
  api.drawCarsTogether();
  const first = { sets: sets(), cars: world.carDraw.cars, own: drawnParts(), shapes: world.carDraw.group.children.length };
  const paintSet = world.carDraw.sets.get('sedan|0|paint').inst, c0 = new THREE.Color(), c1 = new THREE.Color(), m0 = new THREE.Matrix4();
  paintSet.getColorAt(0, c0); paintSet.getColorAt(1, c1); paintSet.getMatrixAt(3, m0);
  first.colours = [c0.getHexString(), c1.getHexString()]; first.placed = new THREE.Vector3().setFromMatrixPosition(m0).toArray();
  first.sharedPaint = world.carDraw.sets.get('sedan|0|paint').inst.material === world.carDraw.sets.get('van|0|paint').inst.material;
  // one is hidden, one is driven off, one is dented, one's lamp is switched off, one leaves the world
  cars[0].g.visible = false; cars[3].g.position.set(-8, 0, 2); cars[4].paint.material.roughness = 0.5; cars[5].head.visible = false; world.scene.remove(cars[6].g);
  api.drawCarsTogether();
  paintSet.getMatrixAt(2, m0);                                 // (the hidden one is gone from the front: the fourth car is third)
  out.cars = { first, then: { sets: sets(), cars: world.carDraw.cars, own: drawnParts(), moved: new THREE.Vector3().setFromMatrixPosition(m0).toArray(),
    dentedDrawsItself: cars[4].paint.layers.mask === 1, goneDrawsItself: [cars[6].paint, cars[6].glass].every((m) => m.layers.mask === 1), known: world.carsDrawn.size },
    far: api.CAR_FAR_M };
  world.scene = null;
}

// 8. the dressing of a street
{
  const KINDS = ['bike_rack', 'bollard', 'cafe_set', 'drain', 'kerb_bench', 'litter_bin', 'mailbox_post', 'manhole', 'news_box', 'park_bench', 'park_bin', 'parking_meter', 'picnic_table',
    'planter', 'roof_ac', 'roof_dish', 'roof_hatch', 'roof_solar', 'roof_vent', 'sandwich_board', 'street_sign', 'tree_tub', 'wheelie_bins'];
  out.dressKinds = {};
  KINDS.concat(['a_kind_from_later']).forEach((kind) => {
    const g = api.dressTemplate(kind, 1), s = api.dressShape(kind, 1), b = new THREE.Box3().setFromObject(g, true);
    let lo = 9, hi = -9; for (let i = 0; i < s.col.length; i++) { lo = Math.min(lo, s.col[i]); hi = Math.max(hi, s.col[i]); }
    out.dressKinds[kind] = { tris: s.pos.length / 9, same: tris(g) === s.pos.length / 9, once: api.dressShape(kind, 1) === s, size: [b.max.x - b.min.x, b.max.y - b.min.y, b.max.z - b.min.z].map((v) => Math.round(v * 100) / 100),
      low: Math.round(b.min.y * 100) / 100, colours: [lo, hi] };
  });
  // a sign turned a quarter, on ground that is 5 m up; a cover; a thing on a roof with its own height; one skipped
  world.__ground = () => 5;
  const one = api.dressMesh([[KINDS.indexOf('parking_meter'), 100, -40, 90]], KINDS, (x, z) => 5, null);
  one.geometry.computeBoundingBox();
  const ob = one.geometry.boundingBox;
  // the meter's face (a thin plate 0.065 m in front of its middle, on local +z) is turned to +x by a turn of 90
  let faceX = -1e9; { const p = one.geometry.attributes.position; for (let i = 0; i < p.count; i++) faceX = Math.max(faceX, p.getX(i)); }
  const many = api.dressMesh([[KINDS.indexOf('manhole'), 0, 0, 0], [KINDS.indexOf('roof_ac'), 10, 10, 0, 33.5], [KINDS.indexOf('bollard'), 20, 0, 0], [KINDS.indexOf('bollard'), 30, 0, 0], [99, 1, 1, 0], [1, 'x', 0, 0]],
    KINDS, () => 5, (x, z, onRoof) => x === 30 && !onRoof);
  many.geometry.computeBoundingBox();
  const mb = many.geometry.boundingBox;
  const cover = api.dressMesh([[KINDS.indexOf('manhole'), 0, 0, 0]], KINDS, () => 5, () => true);     // (a cover is never skipped: it lies in the road)
  cover.geometry.computeBoundingBox();
  out.dressMesh = { one: { things: one.userData.things, box: [ob.min.x, ob.min.y, ob.min.z, ob.max.x, ob.max.y, ob.max.z].map((v) => Math.round(v * 100) / 100), faceX: Math.round((faceX - 100) * 1000) / 1000,
      baked: one.userData.baked, shadow: one.castShadow, tris: one.geometry.attributes.position.count / 3 },
    many: { things: many.userData.things, low: Math.round(mb.min.y * 100) / 100, high: Math.round(mb.max.y * 100) / 100, wide: Math.round(mb.max.x * 100) / 100 },
    cover: [cover.geometry.boundingBox.min.y, cover.geometry.boundingBox.max.y], none: api.dressMesh([], KINDS, () => 0, null) };
  // a chunk's dressing, sorted into the quarters of its cell and drawn as the eye comes near
  const at = [], roof = [];
  for (let i = 0; i < 80; i++) at.push([i % 13, 320 - 150 + (i % 10) * 30 + 5, -640 - 150 + Math.floor(i / 10) * 37 + 5, (i * 45) % 360]);
  for (let i = 0; i < 12; i++) roof.push([KINDS.indexOf('roof_vent'), 320 - 140 + i * 24, -640 + (i % 2 ? 60 : -60), 0, 20 + i]);
  const grp = new THREE.Group(), chunk = { ix: 1, iz: -2, dressing: { v: 1, kinds: KINDS, at, roof } };
  const dress = api.dressOfChunk(chunk, grp);
  grp.userData.dress = dress; dress.notDrawn = [[320 - 140, -640 - 60, 6, 6]];             // the building under the first roof thing is not drawn
  world.loadedChunks = { '1_-2': grp, other: new THREE.Group() };
  world.cityProps = [{ id: 'p', kind: 'street_bench', x: at[0][1], z: at[0][2] }];         // a builder's bench stands where the first thing was
  world.buildings = []; world.earthFlyActive = false;
  const look = (px, pz, times) => { world.cam = { x: px, z: pz }; world.camera = null; for (let i = 0; i < (times || 1); i++) api.showDressingNear();
    return { shapes: grp.children.length, seen: grp.children.filter((c) => c.visible).map((c) => c.userData.dressing).sort(), counts: world.dressCounts }; };
  const sorted = dress.quarters.map((q) => [q.ground.length, q.roof.length, q.box]);
  const farOff = look(5000, 5000);
  const skyline = look(320 + 400, -640, 4);                    // the roofs are seen from here, the ground things are not
  const once = look(320 - 80, -640 - 80, 1);                   // in the north-west quarter: two new shapes a look at most
  const settled = look(320 - 80, -640 - 80, 6);
  const nw = dress.quarters[0];
  const groundThings = nw.groundMesh.userData.things, roofThings = nw.roofMesh.userData.things;
  nw.groundMesh.geometry.computeBoundingBox();
  const gb = nw.groundMesh.geometry.boundingBox;
  let freed = 0; grp.children.forEach((c) => { if (c.geometry) c.geometry.addEventListener('dispose', () => freed++); });
  const before = grp.children.length;
  const stepBack = look(320 + 155, -640 - 80, 2);              // east of it: the west quarters are hidden, not thrown away
  const kept = grp.children.length;
  const gone = look(320 + 430, -640, 2);                       // far: the ground shapes are given back, the roofs stay
  out.dress = { things: dress.things, sorted, farOff, skyline, once, settled, groundThings, nwGround: nw.ground.length, roofThings, nwRoof: nw.roof.length,
    groundBox: [gb.min.x, gb.min.y, gb.min.z, gb.max.x, gb.max.z].map((v) => Math.round(v)), stepBack, before, kept, gone, freed,
    reach: [api.DRESS_SEEN_M, api.DRESS_ROOF_SEEN_M], nothing: api.dressOfChunk({ ix: 0, iz: 0 }, grp), old: api.dressOfChunk({ ix: 0, iz: 0, dressing: { at: [] } }, grp) };
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class DrawingLess(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        td = Path(cls.td.name)
        (td / "run.js").write_text(RUNNER, encoding="utf-8")
        done = subprocess.run([NODE, str(td / "run.js"), str(ROOT / "web" / "world.js"), str(ROOT / "web" / "vendor" / "three.min.js")],
                              capture_output=True, text=True, encoding="utf-8", timeout=180)
        if done.returncode != 0:
            raise AssertionError(done.stderr[-3000:])
        cls.got = json.loads(done.stdout)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_a_group_becomes_three_shapes_that_look_the_same(self):
        g = self.got["group"]
        self.assertEqual(g["before"]["meshes"], 13)
        self.assertEqual(g["kinds"], ["glass", "glow", "lit"])
        self.assertEqual(g["after"]["meshes"], 3 + 3)                               # and the three that are left as they were
        self.assertEqual(g["after"]["tris"], g["before"]["tris"])                   # nothing is lost, nothing is added
        self.assertEqual(g["after"]["box"], g["before"]["box"])                     # and it fills the same space, turned as it was
        self.assertEqual(g["litColours"], ["0,0,1", "1,0,0"])                       # each corner keeps the colour of its part
        for got, want in zip(g["glowColour"], [0, 1, 0]):                           # what glows, the colour it glows in
            self.assertAlmostEqual(got, want, places=1)
        self.assertTrue(g["unitNormals"])                                           # (a stretched part is still lit properly)
        self.assertTrue(g["keptTextured"] and g["keptFlashing"] and g["keptHidden"])
        self.assertTrue(g["litShadow"])
        self.assertFalse(g["glowShadow"])

    def test_every_kind_of_street_prop_is_at_most_three_meshes_and_fills_the_same_space(self):
        for kind, p in self.got["props"].items():
            self.assertLessEqual(p["after"], 3, kind)
            self.assertLessEqual(p["after"], p["before"], kind)
            self.assertTrue(p["sameTris"], kind)
            self.assertTrue(p["sameBox"], (kind, p["boxes"]))
        self.assertGreaterEqual(self.got["props"]["osm_building"]["before"], 8)

    def test_the_props_of_a_town_are_a_few_shapes_a_square_and_only_what_changed_is_built_again(self):
        t = self.got["town"]
        self.assertGreater(t["apart"], 600)                                         # drawn one by one, as they were
        self.assertLessEqual(t["first"]["meshes"], 3 * t["first"]["squares"])
        self.assertLess(t["first"]["meshes"], t["apart"] / 15)
        self.assertEqual(t["first"]["tris"], t["apartTris"])
        self.assertTrue(t["sameBox"])
        self.assertEqual(t["first"]["built"], 160)
        self.assertEqual(t["builtAgain"], 2)                                        # the one that moved and the new one
        self.assertEqual(t["kept"], 160)                                            # the one that went is forgotten
        self.assertLessEqual(t["after"], 3 * t["first"]["squares"] + 3)
        self.assertLess(t["widest"], t["cell"] + 30)                                # a shape covers one square, so the view can leave it out

    def test_a_building_the_builders_put_up_is_three_shapes_and_its_floor(self):
        b = self.got["building"]
        self.assertEqual(b["baked"], ["glass", "glow", "lit"])
        self.assertEqual(b["textured"], 1)
        self.assertEqual(b["meshes"], 4)
        self.assertEqual(b["flashing"], 2)                                          # an emergency station's two lamps still flash
        self.assertLessEqual(b["emergency"], 3 + 1 + 2)
        self.assertLess(b["box"][0], 60 - 7)                                        # it stands where it was put
        self.assertGreater(b["box"][3], 60 + 7)

    def test_furniture_is_drawn_only_in_a_room_that_is_near(self):
        r = self.got["room"]
        self.assertTrue(r["inside"] and r["near"] and r["either"])
        self.assertFalse(r["far"] or r["corner"])
        self.assertTrue(r["stays"])                                                 # it does not come and go at the line
        self.assertFalse(r["goes"])
        self.assertEqual(self.got["rooms"], {"near": True, "far": False, "counts": {"drawn": 1, "hidden": 1}})

    def test_the_viewer_uses_them(self):
        src = (ROOT / "web" / "world.js").read_text(encoding="utf-8")
        self.assertIn("bakeGroup(parent);", src)                                    # a walk-in building
        self.assertIn("rebuildCityProps();", src)                                   # the street props
        self.assertIn("bakeGroup(buildDetailedInteriorMesh(", src)                  # a piece of furniture
        self.assertIn("showRoomsNear(); showDressingNear(); }", src)                # looked at as the view moves
        self.assertEqual(src.count("world.propsGroup.add(buildCityPropMesh(p))"), 1)        # only with `?apart=1`, for comparing
        self.assertIn("if (DRAW_APART) return root;", src)
        self.assertIn("bakeGroup(q.main, true); bakeGroup(q.detail, true); mergeEdges(q.detail);", src)   # the buildings of a map cell
        self.assertIn("disposeBaked(oldGrp)", src)
        self.assertIn("carDrawnTogether(g, `${cls}|", src)                         # every vehicle that is built
        self.assertIn("drawCarsTogether();" + chr(10) + "    renderer.render(world.scene, world.camera);", src)
        self.assertIn("grp.userData.dress = dressOfChunk(chunk, grp);", src)       # the dressing a chunk brings
        self.assertIn("dressing: world.dressCounts || null,", src)

    def test_the_buildings_of_a_quarter_are_merged_with_their_pictured_fronts_and_outlines(self):
        q = self.got["quarter"]
        self.assertEqual(q["before"]["meshes"], 12)
        self.assertEqual(q["after"]["meshes"], 1 + 2)                               # the walls; the fronts, one mesh a picture
        self.assertEqual(q["after"]["tris"], q["before"]["tris"])
        self.assertEqual(q["after"]["box"], q["before"]["box"])
        self.assertEqual(q["pictured"], [["front", 8, True], ["other", 4, True]])   # each keeps its picture and its shadow
        for lo, hi in q["uvs"]:
            self.assertEqual((lo, hi), (0, 1))                                      # and each corner its place on the picture
        self.assertEqual((q["lines"], q["lineKind"]), (1, "lines"))
        self.assertEqual(q["lineCorners"][0], q["lineCorners"][1])
        self.assertEqual(q["children"], 4)                                          # the six emptied groups are gone
        self.assertEqual(q["plainLeft"], 3)
        self.assertEqual(q["freed"], 4)                                             # a chunk that is unloaded gives it all back

    def test_every_car_of_a_kind_is_drawn_from_the_same_shapes(self):
        c = self.got["cars"]
        first, then = c["first"], c["then"]
        self.assertEqual(first["own"], 0)                                           # no part of a car draws itself
        self.assertEqual(first["shapes"], 8)                                        # two kinds of car, four parts each
        self.assertEqual(first["cars"], 41)                                         # the forty, and the far one; not the one behind
        self.assertEqual(first["sets"], {"sedan|0|paint": 31, "sedan|0|glass": 31, "sedan|0|chrome": 30, "sedan|0|head": 30,
                                         "van|0|paint": 10, "van|0|glass": 10, "van|0|chrome": 10, "van|0|head": 10})   # (far off: no small parts)
        self.assertEqual(first["colours"], ["0000ff", "ff0000"])                    # each car its own paint
        self.assertEqual(first["placed"], [-8, 0, -10])
        self.assertTrue(first["sharedPaint"])
        self.assertEqual(then["cars"], 39)                                          # one hidden, one gone
        self.assertEqual(then["sets"]["sedan|0|paint"], 28)                         # ... and one dented, whose dull paint is its own
        self.assertEqual(then["sets"]["sedan|0|glass"], 29)
        self.assertEqual(then["sets"]["sedan|0|head"], 27)                          # ... and one with its lamp off
        self.assertEqual(then["moved"], [-8, 0, 2])                                 # a car that drives is drawn where it now is
        self.assertTrue(then["dentedDrawsItself"] and then["goneDrawsItself"])
        self.assertEqual(then["own"], 1)
        self.assertEqual(then["known"], 41)

    def test_every_kind_of_dressing_is_a_few_plain_shapes_standing_on_the_ground(self):
        sys.path.insert(0, str(ROOT))
        from cbm import dressing
        kinds = self.got["dressKinds"]
        self.assertEqual(sorted(k for k in kinds if k != "a_kind_from_later"), dressing.KIND_LIST)      # the viewer knows every kind
        block = kinds["a_kind_from_later"]
        for kind, k in kinds.items():
            self.assertTrue(k["same"] and k["once"], kind)
            self.assertLessEqual(k["tris"], 260, kind)                              # cheap: a few boxes and tubes
            self.assertAlmostEqual(k["low"], 0.0, delta=0.03, msg=kind)             # it stands on the ground
            self.assertTrue(0.0 <= k["colours"][0] and k["colours"][1] <= 1.0, kind)
            if kind == "a_kind_from_later":
                continue
            self.assertNotEqual((k["tris"], k["size"]), (block["tris"], block["size"]), kind)           # (not the stand-in block)
            rule = dressing.KINDS[kind]
            # it is no bigger on the ground than the space the rules keep clear for it (a parasol, the blades of
            # a street sign and the crown of a young tree are overhead)
            if kind not in ("cafe_set", "street_sign", "tree_tub"):
                self.assertLessEqual(k["size"][0], rule["wide"] + 0.25, kind)
                self.assertLessEqual(k["size"][2], rule["deep"] + 0.25, kind)
            if kind in dressing.FLAT:
                self.assertLess(k["size"][1], 0.05, kind)                           # a cover lies flat: a wheel goes over it

    def test_dressing_is_merged_where_it_stands(self):
        m = self.got["dressMesh"]
        one = m["one"]
        self.assertEqual((one["things"], one["baked"], one["shadow"]), (1, "lit", False))
        self.assertAlmostEqual(one["box"][1], 5.0, places=2)                        # on the ground, where the ground is
        self.assertAlmostEqual(one["box"][4], 5.0 + 1.36, places=2)
        self.assertAlmostEqual((one["box"][0] + one["box"][3]) / 2, 100.0, delta=0.1)
        self.assertAlmostEqual((one["box"][2] + one["box"][5]) / 2, -40.0, delta=0.1)
        self.assertAlmostEqual(one["faceX"], 0.075, places=2)                       # its front, turned to face +x
        many = m["many"]
        self.assertEqual(many["things"], 3)                                         # the skipped one, the unknown kind and the broken one are out
        self.assertAlmostEqual(many["low"], 5.0, places=2)
        self.assertAlmostEqual(m["cover"][0], 5.03, delta=0.011)                    # a cover, just above the road
        self.assertLess(m["cover"][1], 5.07)
        self.assertAlmostEqual(many["high"], 33.5 + 1.06, places=2)                 # the roof plant, at the height it was sent with
        self.assertLess(many["wide"], 21.0)
        self.assertIsNone(m["none"])

    def test_a_chunks_dressing_is_one_shape_a_quarter_drawn_when_it_is_near(self):
        d = self.got["dress"]
        self.assertEqual(d["things"], 92)
        self.assertEqual(sum(s[0] for s in d["sorted"]), 80)
        self.assertEqual(sum(s[1] for s in d["sorted"]), 12)
        self.assertEqual(d["sorted"][0][2], [160, -800, 320, -640])                 # the north-west quarter of cell (1, -2)
        self.assertEqual((d["farOff"]["shapes"], d["nothing"], d["old"]), (0, None, None))
        self.assertEqual(d["skyline"]["seen"], ["roof"] * 4)                        # from far, the roofs only
        self.assertEqual(d["skyline"]["counts"]["drawn"], 11)                       # (not the one whose building is not drawn)
        self.assertLessEqual(d["once"]["shapes"] - d["skyline"]["shapes"], 2)       # nothing stutters: two new shapes a look
        self.assertEqual(d["settled"]["shapes"], 8)                                 # four quarters: the ground and the roofs of each
        self.assertEqual(d["settled"]["seen"], ["ground"] * 4 + ["roof"] * 4)
        self.assertEqual(d["settled"]["counts"], {"things": 92, "drawn": 90, "quarters": 8, "shapes": 8})
        self.assertEqual(d["groundThings"], d["nwGround"] - 1)                      # a builder's bench stands where one was
        self.assertEqual(d["roofThings"], d["nwRoof"] - 1)
        x0, y0, z0, x1, z1 = d["groundBox"]
        self.assertTrue(160 <= x0 + 2 and x1 - 2 <= 320 and -800 <= z0 + 2 and z1 - 2 <= -640)   # a shape covers its quarter
        self.assertEqual(y0, 5)
        self.assertEqual(d["kept"], d["before"])                                    # a step away hides, it does not throw away
        self.assertIn("roof", d["stepBack"]["seen"])
        self.assertLess(len(d["stepBack"]["seen"]), 8)
        self.assertEqual(d["gone"]["seen"], ["roof"] * 4)
        self.assertEqual(d["gone"]["shapes"], 4)                                    # from far the ground shapes are given back
        self.assertEqual(d["freed"], 4)
        self.assertGreater(d["reach"][1], d["reach"][0])


if __name__ == "__main__":
    unittest.main()
