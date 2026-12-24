'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
require('../world-roads.js');
const R = require('../world-winter.js');

const at = (m, d, h = 12) => new Date(2026, m - 1, d, h).getTime();

test('winter is on Christmas Eve and Christmas Day, and the address can say otherwise', () => {
  assert.equal(R.winterOn(at(12, 24, 0), ''), true); assert.equal(R.winterOn(at(12, 25, 23), ''), true);
  assert.equal(R.winterOn(at(12, 23, 23), ''), false); assert.equal(R.winterOn(at(12, 26, 0), ''), false);
  assert.equal(R.winterOn(at(7, 1), '?snow=1'), true); assert.equal(R.winterOn(at(12, 24), '?a=1&snow=0'), false);
});

test('it snows all day, now lightly and now hard, and never jumps', () => {
  const day = Array.from({ length: 24 * 60 }, (_, i) => R.snowfallAt(at(12, 24, 0) + i * 60000));
  assert.ok(day.every((v) => v >= R.LEAST_FALL - 1e-9 && v <= 1));
  assert.ok(Math.max(...day) > 0.9 && day.filter((v) => v < 0.2).length > 30);
  assert.ok(day.every((v, i) => !i || Math.abs(v - day[i - 1]) < 0.12));
  assert.equal(R.snowfallAt(at(12, 24)), R.snowfallAt(at(12, 24)));
});

test('rain falls as snow in winter and stays rain otherwise', () => {
  assert.equal(R.winterWeather('rain', true), 'overcast'); assert.equal(R.winterWeather('rain', false), 'rain'); assert.equal(R.winterWeather('night', true), 'night');
});

test('trees and snowmen keep off the roads, the buildings and the water, and stand the same every time', () => {
  const box = (a, b, c, d) => [[a, b], [c, b], [c, d], [a, d]];
  const chunk = { ix: 0, iz: 0, size_m: 320, center: { x: 0, z: 0 }, roads: [{ width_m: 8, points: [[-160, 0], [160, 0]] }],
    buildings: [{ footprint: box(20, 20, 60, 60) }], zones: [{ kind: 'water', points: box(-150, -150, -20, -20) }, { kind: 'park', points: box(-160, -160, 160, 160) }] };
  const got = R.winterSpots(chunk, (x) => x > 120), all = [...got.trees, ...got.men];
  assert.ok(got.trees.length > 10 && got.men.length > 3);
  all.forEach(([x, z]) => {
    assert.ok(Math.abs(z) > 7 && x <= 120);
    assert.ok(!(x > 19 && x < 61 && z > 19 && z < 61) && !(x > -150 && x < -20 && z > -150 && z < -20));
  });
  assert.deepEqual(R.winterSpots(chunk, (x) => x > 120), got);
});
