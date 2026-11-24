'use strict';
/* Talk: hearing and speaking for the Dispatcher, through the engines BMO runs on this PC. No screen parts of its own.
   It talks only to this dashboard (/api/talk/hear, /api/talk/tts) and, inside the phone app, to window.CBMNative.
   Recordings go nowhere else and nothing is kept in the browser's storage.

   window.CBM.talk:
     can()          -> {listen: 'native' | 'pcm' | '', speak: bool, why}     why: plain words when it cannot listen
     listen(opts)   -> promise of {text, clip, engine, seconds, no_speech, logprob, learned, via}
                       opts: {autoStop (true), silenceMs (1300), maxS (30), noSpeechMs (8000),
                              onState('starting' | 'listening' | 'speech' | 'transcribing' | 'idle'), onLevel(0..1)}
                       A failure is an Error with .code: permission, no_speech, network, server, busy, unavailable, cancelled.
     stop()         stop recording now and transcribe what there is
     cancel()       stop and throw the recording away (listen() fails with code 'cancelled')
     speak(text, {voice, speed}) -> promise of {ok, how: 'pc' | 'browser' | 'app' | '', hushed}
                       Calls queue. Speech never plays while the microphone records: it waits, and listen() hushes first.
     hush()         stop all speech now and empty the queue
     state()        -> {phase: 'idle' | 'starting' | 'listening' | 'transcribing', speech, engine, speaking, queued}
     on(type, fn)   -> function that unsubscribes. Types: 'state', and 'mic_button' (the app's own microphone button:
                       fn returns true when it dealt with the press, otherwise the app opens Android's speech dialog).
     pure           the signal helpers below, which web/tests/talk.test.js also loads */
(function () {
  const W = typeof window !== 'undefined' ? window : null;

  /* ---------------------------------------------------------------- pure signal helpers */
  const RATE = 16000;     // what the recogniser wants: 16 kHz, one channel, 16 bits
  const FRAME_MS = 20;

  // Several channels -> one, by averaging. Always a new array.
  function mixMono(channels) {
    const n = channels && channels.length ? channels[0].length : 0, out = new Float32Array(n);
    if (!n) return out;
    if (channels.length === 1) { out.set(channels[0]); return out; }
    for (let c = 0; c < channels.length; c++) { const ch = channels[c]; for (let i = 0; i < n; i++) out[i] += ch[i]; }
    for (let i = 0; i < n; i++) out[i] /= channels.length;
    return out;
  }
  // A streaming sample-rate converter: push(chunk) -> the samples that are ready. Going down it averages each
  // span of input (which also keeps high tones from folding back); going up it draws straight lines.
  function resampler(from, to) {
    const ratio = from / to;
    let tail = new Float32Array(0), made = 0, base = 0; // samples given out so far; input samples already dropped
    return function push(chunk) {
      const buf = new Float32Array(tail.length + chunk.length); // buf[i] is input sample base + i
      buf.set(tail); buf.set(chunk, tail.length);
      if (ratio === 1) { tail = new Float32Array(0); return buf; }
      const out = new Float32Array(Math.ceil(buf.length / ratio) + 2);
      let n = 0;
      // Output sample k covers the input from k * ratio to (k + 1) * ratio: counted from k, so cutting the sound
      // into pieces differently cannot change the result.
      if (ratio > 1) {
        for (;;) {
          const pos = made * ratio - base, end = (made + 1) * ratio - base;
          if (Math.ceil(end) > buf.length) break;
          const a = Math.floor(pos), b = Math.floor(end);
          let sum = buf[a] * (Math.min(end, a + 1) - pos);
          for (let i = a + 1; i < b; i++) sum += buf[i];
          if (b > a && end > b) sum += buf[b] * (end - b);
          out[n++] = sum / ratio; made++;
        }
      } else {
        for (;;) {
          const pos = made * ratio - base;
          if (pos + 1 >= buf.length) break;
          const i = Math.floor(pos), f = pos - i;
          out[n++] = buf[i] * (1 - f) + buf[i + 1] * f; made++;
        }
      }
      const keep = Math.max(0, Math.min(buf.length, Math.floor(made * ratio - base)));
      tail = buf.slice(keep); base += keep;
      return out.subarray(0, n);
    };
  }
  function resample(samples, from, to) { return Float32Array.from(resampler(from, to)(samples)); }
  // Loudness of one frame: root mean square, 0 (silence) .. 1 (full scale).
  function frameEnergy(frame) {
    let s = 0;
    for (let i = 0; i < frame.length; i++) s += frame[i] * frame[i];
    return frame.length ? Math.sqrt(s / frame.length) : 0;
  }
  // The same on a scale for a meter: -60 dB is 0, -10 dB is 1.
  function levelOf(energy) {
    if (!(energy > 0)) return 0;
    return Math.max(0, Math.min(1, (20 * Math.log10(energy) + 60) / 50));
  }
  /* Voice activity: feed it the energy of each frame. step() answers {event, speech, threshold, noise, ms} where event is
       'speech'     the first speech was heard (it lasted startMs)
       'end'        autoStop only: silenceMs of quiet followed speech
       'no_speech'  nothing was said in the first noSpeechMs
       'max'        maxMs was reached
     The noise floor follows the room: down quickly, up slowly, and hardly at all while someone is speaking. */
  function vad(opts) {
    opts = opts || {};
    const frameMs = opts.frameMs || FRAME_MS, autoStop = opts.autoStop !== false;
    const silenceMs = opts.silenceMs == null ? 1300 : opts.silenceMs, noSpeechMs = opts.noSpeechMs == null ? 8000 : opts.noSpeechMs;
    const maxMs = opts.maxMs == null ? 30000 : opts.maxMs, startMs = opts.startMs == null ? 100 : opts.startMs;
    const FLOOR = 0.01, CEIL = 0.12, SEED = 5;
    let ms = 0, n = 0, noise = 0, loud = 0, quiet = 0, speech = false, over = '';
    const threshold = () => Math.min(CEIL, Math.max(FLOOR, noise * 3));
    function step(energy) {
      if (over) return { event: null, speech, threshold: threshold(), noise, ms, over };
      ms += frameMs; n++;
      if (n <= SEED) noise += (Math.min(energy, 0.02) - noise) / n; // the first frames set the floor; a loud start cannot set it high
      const th = threshold(), isLoud = energy > th;
      if (n > SEED) {
        if (energy < noise) noise += (energy - noise) * 0.2;
        else if (!isLoud) noise += (energy - noise) * 0.02;
        else if (speech) noise += (energy - noise) * 0.0005;
      }
      let event = null;
      if (isLoud) { loud += frameMs; quiet = 0; } else { loud = 0; quiet += frameMs; }
      if (!speech && loud >= startMs) { speech = true; quiet = 0; event = 'speech'; }
      else if (speech && autoStop && quiet >= silenceMs) event = 'end';
      else if (!speech && noSpeechMs > 0 && ms >= noSpeechMs) event = 'no_speech';
      if (event !== 'end' && event !== 'no_speech' && ms >= maxMs) event = 'max';
      if (event && event !== 'speech') over = event;
      return { event, speech, threshold: th, noise, ms, over };
    }
    return { step, startMs, frameMs };
  }
  // Keep at most `keep` samples of the quiet before the first speech.
  function trimLead(samples, speechAt, keep) {
    const from = Math.max(0, Math.floor(speechAt - keep));
    return from > 0 ? samples.subarray(from) : samples;
  }
  // Float samples -> a 16-bit PCM WAV file (one channel), as an ArrayBuffer.
  function encodeWav(samples, rate) {
    const n = samples.length, buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
    const tag = (at, s) => { for (let i = 0; i < s.length; i++) v.setUint8(at + i, s.charCodeAt(i)); };
    tag(0, 'RIFF'); v.setUint32(4, 36 + n * 2, true); tag(8, 'WAVE'); tag(12, 'fmt ');
    v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    tag(36, 'data'); v.setUint32(40, n * 2, true);
    for (let i = 0; i < n; i++) {
      const s = Math.max(-1, Math.min(1, samples[i] || 0));
      v.setInt16(44 + i * 2, Math.round(s < 0 ? s * 32768 : s * 32767), true);
    }
    return buf;
  }
  // Text ready to be read aloud: no list marks, code marks or web addresses.
  function speakable(text) {
    return String(text == null ? '' : text).replace(/```[\s\S]*?```/g, ' ').replace(/https?:\/\/\S+/g, ' a link ')
      .replace(/^\s*(?:[#>]+|[-*•]|\d+[.)])\s+/gm, '').replace(/[*`]+/g, '').replace(/\s+/g, ' ').trim();
  }
  // Cut speech into pieces at sentence ends so the first piece can start playing while the rest is made.
  function speechChunks(text, max, first) {
    text = speakable(text); max = max || 240; first = first || Math.min(max, 110);
    const parts = [];
    let start = 0;
    for (let i = 0; i < text.length; i++) {
      if ('.!?'.includes(text[i]) && (i + 1 === text.length || /\s/.test(text[i + 1]))) { parts.push(text.slice(start, i + 1).trim()); start = i + 1; }
    }
    if (start < text.length) parts.push(text.slice(start).trim());
    const out = [];
    let cur = '';
    const limit = () => (out.length ? max : first);
    for (let part of parts.filter(Boolean)) {
      while (part.length > max) { // one very long sentence: cut it at a comma or a space
        if (cur) { out.push(cur); cur = ''; }
        let at = part.lastIndexOf(', ', max);
        if (at < max * 0.4) at = part.lastIndexOf(' ', max);
        if (at < 1) at = max;
        out.push(part.slice(0, at + 1).trim()); part = part.slice(at + 1).trim();
      }
      if (!part) continue;
      if (cur && (cur + ' ' + part).length > limit()) { out.push(cur); cur = part; } else cur = cur ? cur + ' ' + part : part;
    }
    if (cur) out.push(cur);
    return out;
  }
  const CODES = ['permission', 'no_speech', 'network', 'server', 'busy', 'unavailable', 'cancelled'];
  function problem(code, message) {
    const e = new Error(message || 'Listening did not work.');
    e.code = CODES.includes(code) ? code : 'server';
    return e;
  }
  // Why the microphone would not open, in plain words. name is the browser's error name.
  function micProblem(name, secure) {
    if (secure === false) return problem('unavailable', 'This page was opened over plain http, and browsers only open the microphone on https or on the PC itself. Typing still works.');
    if (['NotAllowedError', 'PermissionDeniedError', 'SecurityError'].includes(name)) {
      return problem('permission', 'The microphone is blocked for this page. Allow it in the site settings (the icon beside the address), then try again.');
    }
    if (['NotFoundError', 'DevicesNotFoundError', 'OverconstrainedError'].includes(name)) return problem('unavailable', 'No microphone was found on this device.');
    if (['NotReadableError', 'TrackStartError', 'AbortError'].includes(name)) return problem('unavailable', 'The microphone is in use by another program.');
    return problem('unavailable', `The microphone could not be started (${name || 'unknown error'}).`);
  }

  const pure = { RATE, FRAME_MS, mixMono, resampler, resample, frameEnergy, levelOf, vad, trimLead, encodeWav, speakable, speechChunks, problem, micProblem, CODES };
  if (typeof module === 'object' && module && module.exports) module.exports = pure;
  if (!W || !W.document) return;

  /* ---------------------------------------------------------------- shared state */
  const NOTHING = 'Nothing was heard.';
  const listeners = { mic_button: new Set(), state: new Set() };
  let job = null;                                       // the one recording in progress
  const voice = { queue: [], cur: null, native: null }; // speech waiting, speech playing, the app's speech in progress
  const call = (fn, ...args) => { if (typeof fn === 'function') { try { return fn(...args); } catch (e) { console.error(e); } } return undefined; };
  // True only when a listener said it dealt with the event (it returned true).
  function emit(type, arg) {
    let handled = false;
    for (const fn of [...(listeners[type] || [])]) if (call(fn, arg) === true) handled = true;
    return handled;
  }
  function on(type, fn) {
    if (!listeners[type] || typeof fn !== 'function') return () => {};
    listeners[type].add(fn);
    return () => listeners[type].delete(fn);
  }
  // The app's bridge. info() can take a couple of seconds, so it is asked once. It answers {} to a page that is not the
  // paired dashboard, and then there is no bridge to use.
  let bridge;
  function nativeInfo() {
    if (bridge !== undefined) return bridge;
    const N = W.CBMNative;
    bridge = {};
    if (N && typeof N.info === 'function') {
      try { const v = JSON.parse(N.info()); if (v && typeof v === 'object') bridge = v; } catch (e) { bridge = {}; }
    }
    return bridge;
  }
  const native = () => { const N = W.CBMNative; return N && nativeInfo().bridge ? N : null; };
  const AC = () => W.AudioContext || W.webkitAudioContext;
  function can() {
    const N = native(), info = nativeInfo(), md = navigator.mediaDevices;
    let listen = '', why = '';
    if (N && info.record === true) listen = 'native';
    else if (md && typeof md.getUserMedia === 'function' && AC()) listen = 'pcm';
    else if (N) why = 'This phone has no microphone the app can use. Typing still works.';
    else if (W.isSecureContext === false) why = 'This page was opened over plain http, and browsers only open the microphone on https or on the PC itself. Typing still works, and so does the microphone in the phone app.';
    else why = 'This browser cannot record sound. Typing still works.';
    const speak = !!(W.Audio || (W.speechSynthesis && W.SpeechSynthesisUtterance) || (N && info.speak === true));
    return { listen, speak, why };
  }
  function state() {
    return { phase: job ? job.phase : 'idle', speech: !!(job && job.speech), engine: job ? job.engine : '', speaking: !!voice.cur, queued: voice.queue.length };
  }
  const shape = (r, via) => ({ text: r && r.text ? String(r.text).trim() : '', clip: (r && r.clip) || null, engine: r && r.engine ? String(r.engine) : '',
    seconds: r && typeof r.seconds === 'number' ? r.seconds : null, no_speech: r && typeof r.no_speech === 'number' ? r.no_speech : null,
    logprob: r && typeof r.logprob === 'number' ? r.logprob : null, learned: !!(r && (r.learned || r.clip)), via });

  /* ---------------------------------------------------------------- listening */
  function listen(opts) {
    opts = opts || {};
    const how = can();
    if (!how.listen) return Promise.reject(problem('unavailable', how.why));
    if (job) return Promise.reject(problem('busy', 'The microphone is already in use on this page.'));
    hush(); // the dispatcher must not hear itself
    return new Promise((resolve, reject) => {
      const j = job = { engine: how.listen, phase: 'starting', speech: false, opts, settled: false, watch: 0, cleanup: null, stop: null, cancel: null };
      j.state = (phase) => {
        if (j.settled) return;
        if (phase === 'speech') { if (j.speech) return; j.speech = true; } else { if (j.phase === phase) return; j.phase = phase; }
        call(opts.onState, phase); emit('state', state());
      };
      j.level = (v) => { if (!j.settled) call(opts.onLevel, Math.max(0, Math.min(1, Number(v) || 0))); };
      j.settle = (err, result) => {
        if (j.settled) return;
        j.settled = true;
        if (job === j) job = null;
        clearTimeout(j.watch);
        call(j.cleanup);
        call(opts.onState, 'idle'); emit('state', state());
        if (err) reject(err); else resolve(result);
        pump(); // speech that waited for the microphone to close
      };
      call(opts.onState, 'starting'); emit('state', state());
      if (how.listen === 'native') startNative(j); else startPcm(j);
    });
  }
  function stop() { if (job) { if (job.stop) job.stop(); else job.settle(problem('cancelled', 'Listening was stopped before it began.')); } }
  function cancel() { if (job) { if (job.cancel) job.cancel(); else job.settle(problem('cancelled', 'Listening was cancelled.')); } }

  /* ---- in a browser: raw sound from the microphone, measured and cut here, transcribed on the PC */
  const WORKLET = `const mixMono = ${mixMono.toString()};
class CbmTap extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Float32Array(2048); this.n = 0; }
  process(inputs) {
    const inp = inputs[0];
    if (inp && inp.length && inp[0].length) {
      const mono = mixMono(inp);
      for (let i = 0; i < mono.length; i++) {
        this.buf[this.n++] = mono[i];
        if (this.n === this.buf.length) { this.port.postMessage(this.buf, [this.buf.buffer]); this.buf = new Float32Array(2048); this.n = 0; }
      }
    }
    return true;
  }
}
registerProcessor('cbm-tap', CbmTap);`;
  const within = (promise, ms) => Promise.race([promise, new Promise((done) => setTimeout(done, ms))]);
  const clampN = (v, lo, hi, dflt) => { v = Number(v); return Math.max(lo, Math.min(hi, isFinite(v) && v > 0 ? v : dflt)); };

  async function startPcm(j) {
    const o = j.opts, maxS = clampN(o.maxS, 1, 120, 30);
    const detect = vad({ autoStop: o.autoStop !== false, silenceMs: clampN(o.silenceMs, 300, 10000, 1300), noSpeechMs: o.noSpeechMs, maxMs: maxS * 1000 });
    const frame = new Float32Array(RATE * FRAME_MS / 1000), chunks = [];
    let stream = null, ctx = null, node = null, src = null, fill = 0, frames = 0, total = 0, peak = 0, speechAt = -1, ended = false, lastSound = Date.now();
    const halt = () => {
      if (stream) { for (const t of stream.getTracks()) { try { t.stop(); } catch (e) { /* already stopped */ } } stream = null; }
      if (node) { try { if (node.port) node.port.onmessage = null; node.onaudioprocess = null; node.disconnect(); } catch (e) { /* already gone */ } node = null; }
      if (src) { try { src.disconnect(); } catch (e) { /* already gone */ } src = null; }
      if (ctx) { try { ctx.close(); } catch (e) { /* already closed */ } ctx = null; }
    };
    j.cleanup = halt;
    async function finish(kind) {
      if (ended || j.settled) return;
      ended = true; halt();
      if (kind === 'cancel') return j.settle(problem('cancelled', 'Listening was cancelled.'));
      if (kind === 'no_speech') return j.settle(problem('no_speech', NOTHING));
      let pcm = new Float32Array(total), at = 0;
      for (const c of chunks) { pcm.set(c, at); at += c.length; }
      if (speechAt >= 0) pcm = trimLead(pcm, speechAt, RATE / 2);
      if (pcm.length < RATE * 0.3) return j.settle(problem('no_speech', NOTHING));
      j.state('transcribing');
      try {
        const r = await W.CBM.apiRaw('/api/talk/hear', new Blob([encodeWav(pcm, RATE)], { type: 'audio/wav' }));
        j.settle(null, shape(r, 'pcm'));
      } catch (e) {
        if (e instanceof TypeError) return j.settle(problem('network', 'The PC could not be reached to work out what was said.'));
        if (/too short/i.test(e.message || '')) return j.settle(problem('no_speech', NOTHING));
        j.settle(problem('server', 'The PC could not work out what was said: ' + (e.message || 'unknown error')));
      }
    }
    j.stop = () => finish('stop');
    j.cancel = () => finish('cancel');
    function feed(samples) {
      if (ended || j.settled) return;
      lastSound = Date.now();
      chunks.push(samples); total += samples.length;
      for (let i = 0; i < samples.length; i++) {
        frame[fill++] = samples[i];
        if (fill < frame.length) continue;
        fill = 0; frames++;
        const energy = frameEnergy(frame), r = detect.step(energy);
        if (energy > peak) peak = energy;
        if (frames % 5 === 0) { j.level(levelOf(peak)); peak = 0; }
        if (r.event === 'speech') { speechAt = Math.max(0, frames * frame.length - RATE * (detect.startMs + 60) / 1000); j.state('speech'); }
        else if (r.event) { finish(r.event); return; }
      }
    }

    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } }); } catch (e) {
      return j.settle(micProblem(e && e.name, W.isSecureContext));
    }
    if (j.settled || ended) return halt(); // cancelled while the permission question was open
    try {
      ctx = new (AC())();
      if (ctx.state === 'suspended' && ctx.resume) await within(ctx.resume().catch(() => {}), 1500);
      if (j.settled || ended) return halt();
      src = ctx.createMediaStreamSource(stream);
      const convert = resampler(ctx.sampleRate, RATE);
      if (ctx.audioWorklet && W.AudioWorkletNode) {
        try {
          const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }));
          try { await ctx.audioWorklet.addModule(url); } finally { URL.revokeObjectURL(url); }
          node = new W.AudioWorkletNode(ctx, 'cbm-tap');
          node.port.onmessage = (ev) => feed(convert(ev.data));
        } catch (e) { node = null; }
        if (j.settled || ended) return halt();
      }
      if (!node) {
        const chans = Math.max(1, Math.min(2, src.channelCount || 1));
        node = ctx.createScriptProcessor(2048, chans, 1);
        node.onaudioprocess = (ev) => {
          const b = ev.inputBuffer, list = [];
          for (let c = 0; c < b.numberOfChannels; c++) list.push(b.getChannelData(c));
          feed(convert(mixMono(list)));
        };
      }
      const mute = ctx.createGain(); // the graph must reach the output to run; this keeps it silent
      mute.gain.value = 0;
      src.connect(node); node.connect(mute); mute.connect(ctx.destination);
    } catch (e) {
      halt();
      return j.settle(problem('unavailable', 'The microphone opened, but this browser could not read sound from it.'));
    }
    j.state('listening');
    // If the browser stops handing over sound, or its clock stalls, time still ends the recording.
    const began = Date.now();
    j.watch = setInterval(() => {
      if (j.settled || ended) return clearInterval(j.watch);
      if (Date.now() - lastSound > 4000) { ended = true; halt(); return j.settle(problem('unavailable', 'The microphone opened, but no sound came from it.')); }
      if (Date.now() - began > (maxS + 3) * 1000) finish('max');
    }, 500);
  }

  /* ---- in the phone app: the app records and uploads, and reports through window.CBMNativeEvent.
     Every listen ends with exactly one of heard, error or idle. The app also answers idle to each cancel() and hush()
     this page sends; those are counted so that they are not mistaken for the end of a later recording. */
  const idleDue = []; // until when (ms) each idle this page asked for is still expected
  const expectIdle = () => idleDue.push(Date.now() + 3000);
  function startNative(j) {
    const N = native(), o = j.opts, maxS = clampN(o.maxS, 1, 120, 30);
    j.began = false; // set by the app's 'listening': a 'heard' before it belongs to an older recording
    j.stop = () => { try { N.stop(); } catch (e) { j.settle(problem('unavailable', 'The app did not answer.')); } };
    j.cancel = () => {
      try { N.cancel(); expectIdle(); } catch (e) { /* the app is gone: nothing is recording */ }
      j.settle(problem('cancelled', 'Listening was cancelled.'));
    };
    j.watch = setTimeout(() => {
      try { N.cancel(); expectIdle(); } catch (e) { /* nothing to cancel */ }
      j.settle(problem('unavailable', 'The app did not answer. Close it, open it again and try once more.'));
    }, (maxS + 60) * 1000);
    try {
      N.listen(JSON.stringify({ auto_stop: o.autoStop !== false, silence_ms: Math.round(clampN(o.silenceMs, 300, 10000, 1300)), max_s: Math.round(maxS) }));
    } catch (e) { j.settle(problem('unavailable', 'The app could not start its microphone.')); }
  }
  // Returns true when the page dealt with the event. For mic_button the app acts on exactly that answer.
  function nativeEvent(ev) {
    if (typeof ev === 'string') { try { ev = JSON.parse(ev); } catch (e) { return false; } }
    if (!ev || typeof ev !== 'object') return false;
    const j = job && job.engine === 'native' ? job : null;
    switch (ev.type) {
      case 'listening': if (j) { j.began = true; j.state('listening'); } return true;
      case 'level': if (j) j.level(ev.level); return true;
      case 'speech': if (j) j.state('speech'); return true;
      case 'transcribing': if (j) j.state('transcribing'); return true;
      case 'heard': if (j && j.began) j.settle(null, shape(ev, 'native')); return true;
      case 'error':
        if (j) j.settle(problem(ev.code, ev.message || (ev.code === 'no_speech' ? NOTHING : 'The app could not record.')));
        return true;
      case 'idle': {
        while (idleDue.length && idleDue[0] < Date.now()) idleDue.shift();
        if (idleDue.length) { idleDue.shift(); return true; } // the answer to this page's own cancel() or hush()
        if (j) j.settle(problem('cancelled', 'The app stopped listening.'));
        if (voice.native) voice.native(true); // the app stopped its own speech
        return true;
      }
      case 'spoke': if (voice.native) voice.native(true); return true;
      case 'speak_error': if (voice.native) voice.native(false); return true;
      case 'mic_button': return emit('mic_button', ev) === true;
      default: return false;
    }
  }

  /* ---------------------------------------------------------------- speaking */
  function speak(text, opts) {
    text = speakable(text);
    if (!text) return Promise.resolve({ ok: false, how: '', hushed: false });
    return new Promise((resolve) => { voice.queue.push({ text, opts: opts || {}, resolve, dead: false, stop: null }); pump(); });
  }
  function pump() {
    if (voice.cur || !voice.queue.length || job) return; // one at a time, and never while the microphone records
    const item = voice.cur = voice.queue.shift();
    emit('state', state());
    play(item).catch(() => '').then((how) => {
      if (voice.cur === item) voice.cur = null;
      item.resolve({ ok: !!how && !item.dead, how: how || '', hushed: item.dead });
      emit('state', state());
      pump();
    });
  }
  function hush() {
    for (const it of voice.queue.splice(0)) it.resolve({ ok: false, how: '', hushed: true });
    const cur = voice.cur;
    if (cur) { cur.dead = true; call(cur.stop); }
    try { if (W.speechSynthesis) W.speechSynthesis.cancel(); } catch (e) { /* nothing was being spoken */ }
  }
  async function play(item) {
    if (await playPc(item)) return 'pc';
    if (item.dead) return '';
    if (await playBrowser(item)) return 'browser';
    if (item.dead) return '';
    if (await playApp(item)) return 'app';
    return '';
  }
  // BMO's voice: the PC makes a WAV for each piece of the text; the next piece is fetched while one plays.
  async function playPc(item) {
    if (!W.Audio || !W.fetch) return false;
    const parts = speechChunks(item.text), ask = new W.AbortController();
    const fetchPart = async (text) => {
      const body = { text };
      if (item.opts.voice) body.voice = item.opts.voice;
      if (item.opts.speed) body.speed = item.opts.speed;
      const r = await fetch('/api/talk/tts', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CBM': '1' }, body: JSON.stringify(body), signal: ask.signal });
      if (!r.ok) throw new Error('speech service: ' + r.status);
      return r.blob();
    };
    let next = fetchPart(parts[0]).catch(() => null);
    for (let i = 0; i < parts.length; i++) {
      item.stop = () => ask.abort();
      const blob = await next;
      if (item.dead) return true;
      next = i + 1 < parts.length ? fetchPart(parts[i + 1]).catch(() => null) : null;
      const ok = blob && blob.size > 44 ? await playBlob(item, blob) : false;
      if (item.dead) { ask.abort(); return true; }
      if (!ok) { ask.abort(); item.text = parts.slice(i).join(' '); return false; } // the rest goes to the next way of speaking
    }
    return true;
  }
  function playBlob(item, blob) {
    return new Promise((done) => {
      if (job) return done(true); // the microphone opened in the meantime: say nothing over it
      const url = URL.createObjectURL(blob), a = new W.Audio();
      let over = false, guard = setTimeout(() => end(true), 60000);
      function end(ok) {
        if (over) return;
        over = true; clearTimeout(guard); item.stop = null;
        a.onended = a.onerror = a.onloadedmetadata = null;
        try { a.pause(); } catch (e) { /* not playing */ }
        URL.revokeObjectURL(url);
        done(ok);
      }
      item.stop = () => end(true);
      a.onended = () => end(true);
      a.onerror = () => end(false);
      a.onloadedmetadata = () => { if (isFinite(a.duration)) { clearTimeout(guard); guard = setTimeout(() => end(true), a.duration * 1000 + 3000); } };
      a.src = url;
      try { const p = a.play(); if (p && p.catch) p.catch(() => end(false)); } catch (e) { end(false); }
    });
  }
  function playBrowser(item) {
    return new Promise((done) => {
      if (!(W.speechSynthesis && W.SpeechSynthesisUtterance) || job) return done(false);
      let over = false;
      const end = (ok) => { if (over) return; over = true; clearTimeout(guard); item.stop = null; done(ok); };
      const guard = setTimeout(() => end(true), Math.max(5000, item.text.length * 110)); // some browsers never report the end
      try {
        const u = new W.SpeechSynthesisUtterance(item.text);
        u.lang = navigator.language || 'en-US';
        if (item.opts.speed) u.rate = item.opts.speed;
        u.onend = () => end(true);
        u.onerror = () => end(item.dead);
        item.stop = () => { try { W.speechSynthesis.cancel(); } catch (e) { /* already quiet */ } end(true); };
        W.speechSynthesis.speak(u);
      } catch (e) { end(false); }
    });
  }
  function playApp(item) {
    return new Promise((done) => {
      const N = native();
      if (!N || nativeInfo().speak !== true || job) return done(false); // the app refuses to speak while it records
      let over = false;
      const end = (ok) => { if (over) return; over = true; clearTimeout(guard); voice.native = null; item.stop = null; done(ok); };
      const guard = setTimeout(() => end(true), Math.max(5000, item.text.length * 110));
      voice.native = end;
      // The app sends nothing for speech that is replaced, so the promise is settled here and not by waiting for an event.
      item.stop = () => { try { N.hush(); expectIdle(); } catch (e) { /* already quiet */ } end(true); };
      try { N.speak(item.text); } catch (e) { end(false); }
    });
  }

  const api = { can, listen, stop, cancel, speak, hush, state, on, pure };
  W.CBMNativeEvent = nativeEvent;
  W.CBMTalk = api;
  if (W.CBM) W.CBM.talk = api;
})();
