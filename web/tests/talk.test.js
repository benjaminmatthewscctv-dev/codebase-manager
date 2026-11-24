'use strict';
// Run with: node --test web/tests/
const test = require('node:test');
const assert = require('node:assert/strict');
const T = require('../talk.js');

const tone = (hz, rate, seconds, amp) => Float32Array.from({ length: Math.round(rate * seconds) }, (_, i) => (amp == null ? 0.5 : amp) * Math.sin(2 * Math.PI * hz * i / rate));
const near = (a, b, eps, what) => assert.ok(Math.abs(a - b) <= eps, `${what || 'value'}: ${a} is not within ${eps} of ${b}`);

test('mixMono averages the channels and always returns a new array', () => {
  const a = Float32Array.from([1, 0, -1, 0.5]), b = Float32Array.from([0, 0, 1, 0.5]);
  assert.deepEqual([...T.mixMono([a, b])], [0.5, 0, 0, 0.5]);
  const one = T.mixMono([a]);
  assert.deepEqual([...one], [...a]);
  assert.notEqual(one, a);
  assert.equal(T.mixMono([]).length, 0);
});

test('resample: 48 kHz to 16 kHz keeps the length, the tone and its loudness', () => {
  const out = T.resample(tone(440, 48000, 1), 48000, 16000);
  assert.equal(out.length, 16000);
  near(T.frameEnergy(out), 0.5 / Math.SQRT2, 0.01, 'loudness');
  let crossings = 0;
  for (let i = 1; i < out.length; i++) if ((out[i - 1] < 0) !== (out[i] < 0)) crossings++;
  near(crossings, 880, 3, 'zero crossings of a 440 Hz tone in one second');
});

test('resample: 44.1 kHz to 16 kHz, and 8 kHz up to 16 kHz', () => {
  const down = T.resample(tone(300, 44100, 1), 44100, 16000);
  near(down.length, 16000, 2, 'length');
  near(T.frameEnergy(down), 0.5 / Math.SQRT2, 0.01, 'loudness');
  const up = T.resample(tone(300, 8000, 1), 8000, 16000);
  near(up.length, 16000, 3, 'length');
  near(T.frameEnergy(up), 0.5 / Math.SQRT2, 0.02, 'loudness');
  const same = T.resample(Float32Array.from([0.1, 0.2, 0.3]), 16000, 16000);
  assert.deepEqual([...same].map((v) => +v.toFixed(3)), [0.1, 0.2, 0.3]);
});

test('resampler gives the same samples whether the sound arrives whole or in pieces', () => {
  const src = tone(523, 44100, 0.5), whole = T.resample(src, 44100, 16000);
  const push = T.resampler(44100, 16000), parts = [];
  for (let at = 0; at < src.length; at += 1000) parts.push(Float32Array.from(push(src.subarray(at, at + 1000))));
  const joined = Float32Array.from(parts.flatMap((p) => [...p]));
  assert.equal(joined.length, whole.length);
  for (let i = 0; i < whole.length; i += 97) near(joined[i], whole[i], 1e-6, 'sample ' + i);
});

test('frameEnergy and levelOf', () => {
  assert.equal(T.frameEnergy(new Float32Array(320)), 0);
  assert.equal(T.frameEnergy(new Float32Array(0)), 0);
  near(T.frameEnergy(Float32Array.from({ length: 320 }, () => 0.25)), 0.25, 1e-6);
  assert.equal(T.levelOf(0), 0);
  assert.equal(T.levelOf(0.001), 0);       // -60 dB
  near(T.levelOf(0.01), 0.4, 0.001);       // -40 dB
  assert.equal(T.levelOf(1), 1);
  assert.ok(T.levelOf(0.1) > T.levelOf(0.03));
});

// Feed the detector a script of [milliseconds, energy] spans; collect its events with their times.
function run(detector, script) {
  const events = [];
  for (const [ms, energy] of script) {
    for (let t = 0; t < ms; t += 20) {
      const r = detector.step(typeof energy === 'function' ? energy(t) : energy);
      if (r.event) events.push([r.event, r.ms]);
    }
  }
  return events;
}

test('vad: speech is noticed, and the recording ends after the silence that follows it', () => {
  const ev = run(T.vad({ silenceMs: 1300 }), [[600, 0.002], [1500, 0.08], [2000, 0.002]]);
  assert.deepEqual(ev.map((e) => e[0]), ['speech', 'end']);
  assert.equal(ev[0][1], 700);          // 600 ms of quiet, then 100 ms of speech
  assert.equal(ev[1][1], 2100 + 1300);  // the last loud frame ends at 2100 ms
});

test('vad: a short pause inside a sentence does not end it', () => {
  const ev = run(T.vad({ silenceMs: 1300 }), [[300, 0.002], [800, 0.07], [900, 0.002], [800, 0.07], [1500, 0.002]]);
  assert.deepEqual(ev.map((e) => e[0]), ['speech', 'end']);
  assert.equal(ev[1][1], 2800 + 1300);
});

test('vad: a click shorter than a syllable is not speech, and silence gives up after 8 seconds', () => {
  const ev = run(T.vad({}), [[1000, 0.002], [60, 0.2], [9000, 0.002]]);
  assert.deepEqual(ev, [['no_speech', 8000]]);
});

test('vad: nothing more is reported after it has ended', () => {
  const d = T.vad({ noSpeechMs: 200 });
  const ev = run(d, [[1000, 0.001]]);
  assert.deepEqual(ev, [['no_speech', 200]]);
  const after = d.step(0.5);
  assert.equal(after.event, null);
  assert.equal(after.over, 'no_speech');
});

test('vad: without autoStop only the hard limit ends a recording that holds speech', () => {
  const ev = run(T.vad({ autoStop: false, maxMs: 5000 }), [[300, 0.002], [500, 0.08], [6000, 0.002]]);
  assert.deepEqual(ev, [['speech', 400], ['max', 5000]]);
});

test('vad: the hard limit also ends speech that never pauses', () => {
  const ev = run(T.vad({ maxMs: 3000 }), [[200, 0.002], [5000, 0.09]]);
  assert.deepEqual(ev.map((e) => e[0]), ['speech', 'max']);
  assert.equal(ev[1][1], 3000);
});

test('vad: the noise floor adapts, so steady room noise is not taken for speech', () => {
  const hum = (t) => 0.02 + 0.002 * Math.sin(t / 50);
  const d = T.vad({});
  const ev = run(d, [[3000, hum], [1000, 0.2], [2000, hum]]);
  assert.deepEqual(ev.map((e) => e[0]), ['speech', 'end']);
  assert.ok(ev[0][1] > 3000 && ev[0][1] <= 3200, 'speech starts with the loud part, not the hum: ' + ev[0][1]);
  const quiet = T.vad({});
  run(quiet, [[2000, 0.0005]]);
  assert.equal(quiet.step(0.0005).threshold, 0.01); // never lower than the floor
});

test('vad: speaking from the very first frame is still heard', () => {
  const ev = run(T.vad({}), [[1000, 0.1], [2000, 0.001]]);
  assert.deepEqual(ev.map((e) => e[0]), ['speech', 'end']);
  assert.ok(ev[0][1] <= 200);
});

test('trimLead keeps half a second before the first speech', () => {
  const s = new Float32Array(16000 * 5);
  assert.equal(T.trimLead(s, 16000 * 3, 8000).length, 16000 * 2 + 8000);
  assert.equal(T.trimLead(s, 4000, 8000).length, s.length);
});

test('encodeWav writes a 16 kHz, one channel, 16-bit PCM file', () => {
  const buf = T.encodeWav(Float32Array.from([0, 1, -1, 0.5, 2, -2]), 16000), v = new DataView(buf);
  const tag = (at) => String.fromCharCode(v.getUint8(at), v.getUint8(at + 1), v.getUint8(at + 2), v.getUint8(at + 3));
  assert.equal(buf.byteLength, 44 + 12);
  assert.equal(tag(0), 'RIFF'); assert.equal(tag(8), 'WAVE'); assert.equal(tag(12), 'fmt '); assert.equal(tag(36), 'data');
  assert.equal(v.getUint32(4, true), 36 + 12);
  assert.equal(v.getUint16(20, true), 1);       // PCM
  assert.equal(v.getUint16(22, true), 1);       // channels
  assert.equal(v.getUint32(24, true), 16000);   // sample rate
  assert.equal(v.getUint32(28, true), 32000);   // bytes a second
  assert.equal(v.getUint16(32, true), 2);       // bytes a sample
  assert.equal(v.getUint16(34, true), 16);      // bits
  assert.equal(v.getUint32(40, true), 12);
  const got = [0, 1, 2, 3, 4, 5].map((i) => v.getInt16(44 + i * 2, true));
  assert.deepEqual(got, [0, 32767, -32768, 16384, 32767, -32768]); // too-loud samples are clipped, not wrapped
});

test('speakable removes marks that should not be read aloud', () => {
  assert.equal(T.speakable('**Done.** See `cbm.py`\n- one\n- two\n# Title\nhttps://example.com/x ok'), 'Done. See cbm.py one two Title a link ok');
  assert.equal(T.speakable(null), '');
  assert.equal(T.speakable('bm_george is 3.5 x'), 'bm_george is 3.5 x');
});

test('speechChunks cuts at sentence ends, with a short first piece', () => {
  const text = 'Seven times eight is fifty-six. Is there anything else you would like to know? I can also look things up in your projects. '
    + 'Version 3.5 is installed. Just say the word and I will get started on it straight away.';
  const parts = T.speechChunks(text, 120, 60);
  assert.equal(parts.join(' '), text.trim());
  assert.equal(parts[0], 'Seven times eight is fifty-six.');
  for (const p of parts) assert.ok(p.length <= 120, p);
  assert.ok(parts.some((p) => p.includes('3.5')), 'a decimal point is not a sentence end');
  assert.deepEqual(T.speechChunks('Hello there.'), ['Hello there.']);
  assert.deepEqual(T.speechChunks(''), []);
  const long = T.speechChunks('word '.repeat(200).trim(), 100);
  assert.ok(long.length > 5 && long.every((p) => p.length <= 100));
  assert.equal(long.join(' '), 'word '.repeat(200).trim());
});

test('problems carry a code and plain words', () => {
  assert.equal(T.problem('busy', 'x').code, 'busy');
  assert.equal(T.problem('made-up', 'x').code, 'server');
  assert.equal(T.micProblem('NotAllowedError', true).code, 'permission');
  assert.equal(T.micProblem('NotFoundError', true).code, 'unavailable');
  assert.equal(T.micProblem('NotAllowedError', false).code, 'unavailable');
  assert.match(T.micProblem('NotAllowedError', false).message, /https/);
  assert.ok(T.micProblem('Whatever', true) instanceof Error);
});
