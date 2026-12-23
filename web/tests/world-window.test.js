'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { makeApi } = require('../world-window.js');

test('only the state and the blocks of the map are asked of the PC', async () => {
  const asked = [];
  const api = makeApi(async (p) => { asked.push(p); return { ok: true, steady: 'abc' }; }, () => {});
  for (const [p, b] of [['/api/office/lounge', { action: 'world_build' }], ['/api/world-hub/town', { view: 'x' }], ['/api/world-hub/weather'],
    ['/api/world-hub/teleport', { query: 'Rome' }], ['/api/world/visit', {}], ['/api/world/state', { x: 1 }], ['/api/dispatch', { text: 'hi' }]]) {
    assert.equal((await api(p, b)).ok, false, p);
  }
  assert.deepEqual(asked, []);
  await api('/api/world/state'); await api('/api/office');
  assert.deepEqual(asked, ['/state?have=', '/state?have=abc']);
});

test('a batch of blocks is asked one by one, with what is already on show', async () => {
  const asked = [];
  const api = makeApi(async (p) => { asked.push(p); return p.includes('digest=d1') ? { ok: true, unchanged: true, chunk_key: 'k' } : { ok: true, digest: 'n' }; }, () => {});
  const r = await api('/api/world-hub/chunk-batch', { coords: [[0, 0], [-1, 2]], known_digests: { '34.7298_-86.5859_-1_2': 'd1' } });
  assert.deepEqual(asked, ['/chunk?ix=0&iz=0&digest=', '/chunk?ix=-1&iz=2&digest=d1']);
  assert.equal(r.chunks.length, 1); assert.deepEqual(r.unchanged, ['k']);
  await api('/api/world-hub/chunk-batch', { coords: Array.from({ length: 80 }, (_, i) => [i, 0]) });
  assert.equal(asked.length, 27);
});

test('one lost block does not lose the rest; all lost is an error', async () => {
  let n = 0;
  const some = makeApi(async () => { if (n++ === 0) throw new Error('x'); return { ok: true }; }, () => {});
  assert.equal((await some('/api/world-hub/chunk-batch', { coords: [[0, 0], [1, 0]] })).chunks.length, 1);
  const none = makeApi(async () => { throw new Error('x'); }, () => {});
  await assert.rejects(none('/api/world-hub/chunk-batch', { coords: [[0, 0]] }));
});
