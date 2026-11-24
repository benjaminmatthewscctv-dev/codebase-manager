"""Talk: the dispatcher's ears and voice, and what it learns about how its owner speaks.

Speech goes through the two engines BiMo (BMO) already runs on this PC: Whisper (stt_url, port 8099) turns a
recording into words and Kokoro (tts_url, port 8098) turns a reply into sound. No audio leaves the PC.

While learning is on, every recording is kept as a 16 kHz mono WAV together with what the recogniser heard,
what was actually sent (the owner may have corrected it) and measurements of the speech itself: pace, pauses,
loudness, background noise and pitch. `bundle()` turns that into a folder BMO's engines can be tuned or trained
from: checked recordings with transcripts, the words the recogniser gets wrong, and a speaker profile.

Files, all under data/talk/:
  settings.json     learn, quick, voice, speed
  utterances.json   one record per recording (see _public for the fields the page sees)
  clips/<id>.wav    the recordings
  bundles/          what bundle() wrote
"""
import array
import csv
import difflib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave
import zipfile
from collections import Counter
from pathlib import Path

from . import audit, config, dispatch, index
from .dispatch import Refused

RATE = 16000
SETTINGS = {"learn": True, "quick": True, "voice": "", "speed": 1.0}
TTS_MAX_CHARS = 1200
ID_RE = re.compile(r"^u-[0-9a-f]{8}$")
VOICE_RE = re.compile(r"^[a-z]{2}_[a-z0-9]{1,24}$")
WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’.-]*[A-Za-z0-9]|[A-Za-z0-9]")
POLITE_RE = re.compile(r"\b(please|thanks|thank you|could you|would you|cheers|appreciate)\b", re.I)
# Words too common to be worth teaching a recogniser.
COMMON = set("""a about after again all also am an and any are as ask at back be because been before but by can
could did do does doing done down each for from get give go going good got had has have he her here him his how i
if in into is it its just know let like look make many may me more most much my need new no not now of off ok okay
on one only open or other our out over please put right run say see set she should show so some stop take tell than
that the their them then there these they thing this those to too try two up us use very want was way we well were
what when where which who why will with would yes you your""".split())


def _dir():
    return config.DATA / "talk"


def _url(cfg, key):
    return str((cfg.get("dispatch") or {}).get(key) or {"tts_url": "http://127.0.0.1:8098",
                                                        "stt_url": "http://127.0.0.1:8099"}[key]).rstrip("/")


def _words(text):
    return WORD_RE.findall(text or "")


def _norm(word):
    return re.sub(r"[^a-z0-9]+", "", word.lower())


def _median(values):
    v = sorted(values)
    if not v:
        return None
    m = len(v) // 2
    return v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2.0


def _pct(values, q):
    v = sorted(values)
    if not v:
        return None
    return v[min(len(v) - 1, max(0, int(round(q * (len(v) - 1)))))]


def _db(mean_square):
    return 10.0 * math.log10(max(mean_square, 1e-3) / (32768.0 * 32768.0))


# ---------------------------------------------------------------- measuring one recording
def measure(pcm, rate=RATE):
    """Numbers about the speech in 16-bit mono PCM: how long, how loud, how noisy, where the pauses are and the
    pitch of the voice. Pure Python, about a tenth of a second for a ten-second recording."""
    a = array.array("h")
    a.frombytes(pcm[:len(pcm) // 2 * 2])
    if sys.byteorder == "big":
        a.byteswap()
    n, frame = len(a), rate // 50          # 20 ms frames
    if n < frame * 10:
        return None
    ms, clipped = [], 0
    for i in range(0, n - frame + 1, frame):
        seg = a[i:i + frame]
        ms.append(sum(x * x for x in seg) / frame)
        if max(seg) >= 32000 or min(seg) <= -32000:
            clipped += 1
    dbs = [_db(m) for m in ms]
    noise_db = _pct(dbs, 0.10)
    thr = max(noise_db + 10.0, -55.0)
    loud = [d > thr for d in dbs]
    idx = [i for i, on in enumerate(loud) if on]
    out = {"seconds": round(n / rate, 2), "noise_db": round(noise_db, 1), "clipped_pct": round(100.0 * clipped / len(ms), 2)}
    if len(idx) < 5:                        # under a tenth of a second of sound: no speech to measure
        return {**out, "speech_s": 0.0, "span_s": 0.0, "pauses_ms": []}
    first, last = idx[0], idx[-1]
    pauses, run = [], 0
    for i in range(first, last + 1):
        if loud[i]:
            if run >= 8:                    # 160 ms or more of quiet inside the speech is a pause
                pauses.append(run * 20)
            run = 0
        else:
            run += 1
    span_s = (last - first + 1) * 0.02
    speech_s = span_s - sum(pauses) / 1000.0
    speech_ms = [ms[i] for i in idx]
    speech_db = _db(sum(speech_ms) / len(speech_ms))
    out.update({"speech_s": round(speech_s, 2), "span_s": round(span_s, 2), "lead_s": round(first * 0.02, 2),
                "pauses_ms": pauses[:40], "speech_db": round(speech_db, 1), "snr_db": round(speech_db - noise_db, 1)})
    f0 = _pitch(a, rate, [i * frame for i in idx[::max(1, len(idx) // 40)]][:40])
    if len(f0) >= 5:
        out.update({"f0_hz": round(_median(f0)), "f0_low_hz": round(_pct(f0, 0.1)), "f0_high_hz": round(_pct(f0, 0.9))})
    return out


def _pitch(a, rate, starts):
    """Fundamental frequency of some 40 ms windows by autocorrelation at 8 kHz (70 to 400 Hz)."""
    found, win = [], rate // 25
    step = rate // 8000 or 1
    lo, hi = 8000 // 400, 8000 // 70
    for s in starts:
        seg = a[s:s + win]
        if len(seg) < win:
            continue
        x = [sum(seg[i:i + step]) / step for i in range(0, win - step + 1, step)]
        mean = sum(x) / len(x)
        x = [v - mean for v in x]
        r0 = sum(v * v for v in x)
        if r0 < len(x) * 2500.0:            # too quiet to have a pitch worth trusting
            continue
        best, best_lag, scores = 0.0, 0, {}
        for lag in range(lo, min(hi, len(x) - 40) + 1):
            r = sum(x[i] * x[i + lag] for i in range(len(x) - lag)) / r0
            scores[lag] = r
            if r > best:
                best, best_lag = r, lag
        if best < 0.45:
            continue                        # unvoiced (s, f, t ...) or noise
        for lag in range(lo, best_lag):     # the shortest lag nearly as good: avoids reporting an octave too low
            if scores[lag] >= 0.9 * best and scores[lag] >= scores.get(lag - 1, 0) and scores[lag] >= scores.get(lag + 1, 0):
                best_lag = lag
                break
        found.append(8000.0 / best_lag)
    return found


def speakable(text, limit=TTS_MAX_CHARS):
    """Text as it should be read aloud: no markup, no code, no links, cut at a sentence end."""
    t = re.sub(r"```.*?```", " (code omitted) ", str(text or ""), flags=re.S)
    t = re.sub(r"https?://\S+", "a link", t)
    t = re.sub(r"[`*_#>|~]+", "", t)
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    t = re.sub(r"\s*\n\s*", ". ", t.strip())
    t = re.sub(r"([.!?:;,])\s*\.(\s|$)", r"\1\2", t)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= limit:
        return t
    cut = t[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return (cut[:end + 1] if end > limit // 2 else cut.rsplit(" ", 1)[0]) + " That is the short version."


# ---------------------------------------------------------------- the store
class Talk:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.settings = dict(SETTINGS)
        saved = index._read_json(_dir() / "settings.json", {}) or {}
        for k, default in SETTINGS.items():
            v = saved.get(k)
            if isinstance(default, bool):
                if isinstance(v, bool):
                    self.settings[k] = v
            elif isinstance(default, float):
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    self.settings[k] = max(0.7, min(1.4, float(v)))
            elif isinstance(v, str) and (not v or VOICE_RE.match(v)):
                self.settings[k] = v
        since = saved.get("since")
        self.since = float(since) if isinstance(since, (int, float)) and not isinstance(since, bool) else None
        if self.since is None:   # first run: wording typed before now was not written with learning in mind
            self.since = time.time()
            index._write_json(_dir() / "settings.json", {**self.settings, "since": self.since})
        rows = index._read_json(_dir() / "utterances.json", []) or []
        self.items = {r["id"]: r for r in rows if isinstance(r, dict) and ID_RE.match(str(r.get("id", "")))}
        self.rev = 0
        self._profile = (-1, None)
        self._health = (0.0, {"tts": False, "stt": False, "voices": [], "voice": "", "stt_engine": ""})
        self._probing = False
        self.last_bundle = index._read_json(_dir() / "bundle.json")

    # ---- storage
    def _save(self):
        with self.lock:
            rows = sorted(self.items.values(), key=lambda r: r.get("t", 0))
            self.rev += 1
        index._write_json(_dir() / "utterances.json", rows)

    def _clip_path(self, uid):
        return _dir() / "clips" / f"{uid}.wav"

    @staticmethod
    def _public(r):
        keep = ("id", "t", "actor", "seconds", "heard", "text", "verified", "corrected", "no_speech", "logprob", "task")
        out = {k: r.get(k) for k in keep}
        out["has_clip"] = bool(r.get("clip"))
        return out

    # ---- the engines
    def health(self, wait=False):
        """Whether BMO's two speech services answer. Checked in the background at most every 20 s."""
        at, val = self._health
        if time.time() - at < 20 and not wait:
            return val
        if wait:
            return self._probe()
        with self.lock:
            if not self._probing:
                self._probing = True
                threading.Thread(target=self._probe, daemon=True, name="talk-probe").start()
        return val

    def _probe(self):
        val = {"tts": False, "stt": False, "voices": [], "voice": "", "stt_engine": ""}
        try:
            info = dispatch._http(_url(self.cfg, "tts_url") + "/", timeout=2)
            val["tts"] = isinstance(info, dict) and "engine" in info
            val["voice"] = str(info.get("voice") or "")
            voices = dispatch._http(_url(self.cfg, "tts_url") + "/voices", timeout=4)
            val["voices"] = [v for v in voices if isinstance(v, str) and VOICE_RE.match(v)] if isinstance(voices, list) else []
        except Exception:   # a service that is down, slow or answering nonsense is simply not available
            pass
        try:
            info = dispatch._http(_url(self.cfg, "stt_url") + "/", timeout=2)
            val["stt"] = isinstance(info, dict) and "engine" in info
            val["stt_engine"] = " ".join(str(x) for x in (info.get("engine"), info.get("model")) if x)
        except Exception:   # a service that is down, slow or answering nonsense is simply not available
            pass
        self._health = (time.time(), val)
        self._probing = False
        return val

    def tts(self, text, voice=None, speed=None):
        said = speakable(text)
        if not said:
            raise Refused("there is nothing to say")
        voice = voice if voice and VOICE_RE.match(str(voice)) else self.settings["voice"]
        body = {"text": said, "speed": max(0.7, min(1.4, float(speed or self.settings["speed"] or 1.0)))}
        if voice:
            body["voice"] = voice           # none chosen: the service's own default, which is BMO's voice
        req = urllib.request.Request(_url(self.cfg, "tts_url") + "/tts", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with dispatch._OPENER.open(req, timeout=90) as r:
                wav = r.read()
        except (OSError, ValueError) as e:
            raise Refused(f"BMO's speech service is not answering ({e.__class__.__name__})", 503)
        if wav[:4] != b"RIFF":
            raise Refused("BMO's speech service returned something that is not audio", 502)
        return wav

    def _to_pcm(self, raw, ctype, work):
        """Any supported recording -> (16 kHz mono 16-bit PCM bytes, path of that WAV)."""
        ext = dispatch.STT_TYPES.get(ctype or "application/octet-stream")
        if not ext:
            raise Refused(f"unsupported audio type '{ctype}'", 415)
        src, wav = work / ("in" + ext), work / "speech.wav"
        src.write_bytes(raw)
        ready = False
        if ext == ".wav":
            try:
                with wave.open(str(src), "rb") as w:
                    ready = (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getcomptype()) == (RATE, 1, 2, "NONE")
            except (wave.Error, EOFError):
                ready = False
        if ready:
            shutil.copyfile(src, wav)
        else:
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                raise Refused("ffmpeg is not installed, so the recording cannot be converted", 503)
            try:
                p = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(src),
                                    "-t", str(dispatch.STT_MAX_SECONDS + 1), "-vn", "-ac", "1", "-ar", str(RATE),
                                    "-c:a", "pcm_s16le", str(wav)],
                                   capture_output=True, timeout=90, creationflags=dispatch._no_window())
            except subprocess.SubprocessError:
                raise Refused("the recording could not be converted in time", 400)
            if p.returncode != 0 or not wav.is_file():
                raise Refused("the recording could not be decoded as audio")
        with wave.open(str(wav), "rb") as w:
            return w.readframes(w.getnframes()), wav

    def hear(self, raw, ctype, actor):
        """A recording -> the words in it. Keeps the recording and its measurements while learning is on."""
        if not raw:
            raise Refused("no audio was sent")
        if len(raw) > dispatch.STT_MAX_BYTES:
            raise Refused(f"the recording is too large (limit {dispatch.STT_MAX_BYTES // 1_000_000} MB)", 413)
        d = dispatch.get(self.cfg)
        t0 = time.time()
        with d.stt_lock:
            work = Path(tempfile.mkdtemp(prefix="cbm-talk-"))
            try:
                pcm, wav = self._to_pcm(raw, ctype, work)
                seconds = len(pcm) / 2.0 / RATE
                if seconds > dispatch.STT_MAX_SECONDS:
                    raise Refused(f"the recording is too long (limit {dispatch.STT_MAX_SECONDS} s)", 413)
                if seconds < 0.25:
                    raise Refused("the recording is too short to hold speech")
                no_speech = logprob = None
                try:
                    info = dispatch._http(_url(self.cfg, "stt_url") + "/", timeout=1.5)
                    got = dispatch._http(_url(self.cfg, "stt_url") + "/stt", raw=pcm, ctype="application/octet-stream",
                                         timeout=90)
                    text = str(got["text"]).strip()
                    engine = "whisper-service (" + " ".join(str(x) for x in (info.get("engine"), info.get("model")) if x) + ")"
                    no_speech, logprob = got.get("no_speech"), got.get("logprob")
                except (OSError, ValueError, KeyError, AttributeError):
                    text, engine = d._stt_cli(wav, work)
                uid, stats = None, None
                if self.settings["learn"] and text:
                    stats = measure(pcm)
                    uid = "u-" + uuid.uuid4().hex[:8]
                    self._clip_path(uid).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(wav, self._clip_path(uid))
            finally:
                shutil.rmtree(work, ignore_errors=True)
        if uid:
            rec = {"id": uid, "t": time.time(), "actor": actor, "seconds": round(seconds, 2), "heard": text, "text": text,
                   "verified": False, "corrected": False, "no_speech": no_speech, "logprob": logprob, "task": None,
                   "clip": True, "engine": engine, "stats": stats}
            with self.lock:
                self.items[uid] = rec
            self._save()
        audit.log("talk.heard", None, actor, engine=engine, seconds=round(seconds, 1), bytes=len(raw), content_type=ctype,
                  ms=int((time.time() - t0) * 1000), text=text, clip=uid, no_speech=no_speech, logprob=logprob)
        return {"text": text, "clip": uid, "engine": engine, "seconds": round(seconds, 2), "no_speech": no_speech,
                "logprob": logprob, "learned": bool(uid)}

    def sent(self, clip, text, heard, task_id, actor):
        """The message that came from a recording was sent as `text`: that is the best label the recording has."""
        if not clip or not ID_RE.match(str(clip)):
            return
        with self.lock:
            rec = self.items.get(clip)
            if not rec:
                return
            rec["task"] = task_id
            rec["text"] = str(text or "").strip() or rec["heard"]
            a, b = [_norm(w) for w in _words(rec["heard"])], [_norm(w) for w in _words(rec["text"])]
            rec["corrected"] = a != b
            if rec["corrected"]:
                rec["verified"] = True      # the owner changed the words before sending, so they were read
        self._save()

    # ---- review
    def utterances(self, limit=30, before=None):
        with self.lock:
            rows = sorted(self.items.values(), key=lambda r: r.get("t", 0), reverse=True)
        if before:
            rows = [r for r in rows if r.get("t", 0) < before]
        limit = max(1, min(int(limit or 30), 200))
        return {"items": [self._public(r) for r in rows[:limit]], "more": len(rows) > limit}

    def edit(self, uid, body, actor):
        with self.lock:
            rec = self.items.get(str(uid or ""))
            if not rec:
                raise Refused("unknown recording", 404)
            if body.get("delete"):
                del self.items[rec["id"]]
        if body.get("delete"):
            try:
                self._clip_path(rec["id"]).unlink()
            except OSError:
                pass
            self._save()
            audit.log("talk.recording.deleted", rec.get("task"), actor, clip=rec["id"])
            return {"ok": True}
        with self.lock:
            if "text" in body:
                text = " ".join(str(body["text"] or "").split())
                if not text:
                    raise Refused("the words cannot be empty: delete the recording instead")
                if len(text) > 2000:
                    raise Refused("that is too long for one recording")
                a, b = [_norm(w) for w in _words(rec["heard"])], [_norm(w) for w in _words(text)]
                rec["text"], rec["corrected"], rec["verified"] = text, a != b, True
            if "verified" in body:
                rec["verified"] = bool(body["verified"])
            out = self._public(rec)
        self._save()
        return out

    def clip(self, uid):
        if not ID_RE.match(str(uid or "")) or uid not in self.items:
            raise Refused("unknown recording", 404)
        try:
            return self._clip_path(uid).read_bytes()
        except OSError:
            raise Refused("that recording's audio is missing", 404)

    def forget(self, body, actor):
        if body.get("confirm") != "erase":
            raise Refused('send {"confirm": "erase"} to erase every recording')
        with self.lock:
            n = len(self.items)
            self.items.clear()
        shutil.rmtree(_dir() / "clips", ignore_errors=True)
        self.since = time.time()            # typed wording learned so far is forgotten too
        index._write_json(_dir() / "settings.json", {**self.settings, "since": self.since})
        self._save()
        audit.log("talk.recordings.erased", None, actor, count=n)
        return {"ok": True, "erased": n}

    # ---- settings
    def set_settings(self, body, ctx):
        if ctx.get("remote"):
            raise Refused("voice settings are changed on the PC's own dashboard", 403)
        new = {}
        for k in ("learn", "quick"):
            if k in body:
                new[k] = bool(body[k])
        if "voice" in body:
            v = str(body["voice"] or "")
            if v and not VOICE_RE.match(v):
                raise Refused("that is not a voice name")
            new["voice"] = v
        if "speed" in body:
            try:
                new["speed"] = round(max(0.7, min(1.4, float(body["speed"]))), 2)
            except (TypeError, ValueError):
                raise Refused("speed must be a number between 0.7 and 1.4")
        changed = {k: {"from": self.settings[k], "to": v} for k, v in new.items() if self.settings[k] != v}
        if changed:
            audit.log("talk.settings.changed", None, ctx.get("actor", "local"), changed=changed)
            with self.lock:
                self.settings.update(new)
                snap = {**self.settings, "since": self.since}
            index._write_json(_dir() / "settings.json", snap)
        return self.state()

    def state(self):
        h = self.health()
        with self.lock:
            rows = list(self.items.values())
        return {"learn": self.settings["learn"], "quick": self.settings["quick"],
                "tts": {"ok": h["tts"], "voice": self.settings["voice"] or h["voice"], "chosen": self.settings["voice"],
                        "speed": self.settings["speed"], "voices": h["voices"]},
                "stt": {"ok": h["stt"], "engine": h["stt_engine"]},
                "counts": {"utterances": len(rows), "with_clip": sum(1 for r in rows if r.get("clip")),
                           "verified": sum(1 for r in rows if r.get("verified")),
                           "seconds": round(sum(r.get("seconds") or 0 for r in rows), 1), "typed": len(self._typed())},
                "profile": self.profile(), "bundle": self.last_bundle}

    # ---- what was learned
    def _typed(self):
        """Typed messages to the dispatcher: they say nothing about the voice, but a lot about the wording."""
        d = dispatch.get(self.cfg)
        with d.lock:
            return [t["text"] for t in d.tasks.values() if t.get("source") == "text" and len(t.get("text") or "") < 600
                    and t.get("created", 0) >= self.since]

    def profile(self):
        with self.lock:
            rev, cached = self._profile
            if rev == self.rev and cached is not None:
                return cached or None
            rows = [dict(r) for r in self.items.values()]
            rev = self.rev
        typed = self._typed()
        prof = build_profile(rows, typed, list(dispatch.get(self.cfg).projects()))
        self._profile = (rev, prof or {})
        return prof

    def bundle(self, actor="local"):
        with self.lock:
            rows = sorted((dict(r) for r in self.items.values()), key=lambda r: r.get("t", 0))
        prof = build_profile(rows, self._typed(), list(dispatch.get(self.cfg).projects())) or {}
        from . import persona
        out = write_bundle(_dir() / "bundles", rows, prof, self._clip_path, self.health(wait=True),
                           persona=lambda into: persona.get(self.cfg).pack(actor, into=into))
        self.last_bundle = {k: out[k] for k in ("dir", "zip", "utterances", "verified", "minutes")} | {"built": time.time()}
        index._write_json(_dir() / "bundle.json", self.last_bundle)
        audit.log("talk.bundle.built", None, actor, dir=out["dir"], utterances=out["utterances"], verified=out["verified"])
        return out


# ---------------------------------------------------------------- the profile
def _usable(r):
    """A recording whose words can be trusted enough to learn from without having been checked."""
    if r.get("verified"):
        return True
    lp, ns = r.get("logprob"), r.get("no_speech")
    return bool(r.get("text")) and (lp is None or lp >= -0.6) and (ns is None or ns <= 0.4)


def corrections(rows):
    """Word groups the recogniser heard one way and the owner meant another, most frequent first."""
    pairs, shape = Counter(), {}
    for r in rows:
        if not r.get("corrected"):
            continue
        hw, mw = _words(r.get("heard") or ""), _words(r.get("text") or "")
        hn, mn = [_norm(w) for w in hw], [_norm(w) for w in mw]
        for op, a1, a2, b1, b2 in difflib.SequenceMatcher(None, hn, mn, autojunk=False).get_opcodes():
            if op != "replace" or a2 - a1 > 3 or b2 - b1 > 3:
                continue
            key = (" ".join(hn[a1:a2]), " ".join(mn[b1:b2]))
            if not key[0] or not key[1] or key[0] == key[1]:
                continue
            pairs[key] += 1
            shape[key] = (" ".join(hw[a1:a2]).lower(), " ".join(mw[b1:b2]))
    return [{"heard": shape[k][0], "meant": shape[k][1], "count": n} for k, n in pairs.most_common(40)]


def build_profile(rows, typed, projects):
    voice = [r for r in rows if r.get("text")]
    texts = [r["text"] for r in voice if _usable(r)] + list(typed)
    if not texts:
        return None
    prof = {"updated": time.time(), "utterances": len(voice)}
    st = [r["stats"] for r in voice if isinstance(r.get("stats"), dict) and r["stats"].get("speech_s")]
    if st:
        prof["speech_minutes"] = round(sum(s["speech_s"] for s in st) / 60.0, 2)
        pace = [(len(_words(r["text"])), r["stats"]) for r in voice
                if _usable(r) and isinstance(r.get("stats"), dict) and (r["stats"].get("speech_s") or 0) >= 1.0
                and len(_words(r["text"])) >= 4]
        if pace:
            prof["pace"] = {"wpm": round(_median([w / s["span_s"] * 60 for w, s in pace])),
                            "articulation_wpm": round(_median([w / s["speech_s"] * 60 for w, s in pace]))}
        pauses = [p for s in st for p in s.get("pauses_ms") or []]
        if pauses:
            prof["pauses"] = {"median_ms": round(_median(pauses)), "p95_ms": round(_pct(pauses, 0.95)), "count": len(pauses)}
        level = [s for s in st if "speech_db" in s]
        if level:
            prof["level"] = {"speech_db": round(_median([s["speech_db"] for s in level]), 1),
                             "noise_db": round(_median([s["noise_db"] for s in level]), 1),
                             "snr_db": round(_median([s["snr_db"] for s in level]), 1),
                             "clipped_pct": round(max(s.get("clipped_pct", 0) for s in level), 2)}
        f0 = [s for s in st if "f0_hz" in s]
        if f0:
            prof["pitch"] = {"median_hz": round(_median([s["f0_hz"] for s in f0])),
                             "low_hz": round(_median([s["f0_low_hz"] for s in f0])),
                             "high_hz": round(_median([s["f0_high_hz"] for s in f0]))}
    lps = [r["logprob"] for r in voice if isinstance(r.get("logprob"), (int, float))]
    if lps:
        prof["recogniser"] = {"mean_logprob": round(sum(lps) / len(lps), 2),
                              "low_confidence_pct": round(100.0 * sum(1 for x in lps if x < -0.6) / len(lps)),
                              "corrected_pct": round(100.0 * sum(1 for r in voice if r.get("corrected")) / len(voice))}
    fixes = corrections(voice)
    if fixes:
        prof["corrections"] = fixes
    # Terms worth teaching: project names that get said, names and jargon (capitals, digits), and what had to be corrected.
    proj = {_norm(p): p for p in projects if len(_norm(p)) >= 3}
    counts, shape = Counter(), {}
    for t in texts:
        ws = _words(t)
        for i, w in enumerate(ws):
            k = _norm(w)
            if len(k) < 2 or k in COMMON:
                continue
            special = k in proj or any(c.isdigit() for c in w) or (w[:1].isupper() and i > 0) or (w.isupper() and len(w) > 1)
            if special:
                counts[k] += 1
                shape.setdefault(k, Counter())[proj.get(k, w)] += 1
    for f in fixes:
        for w in _words(f["meant"]):
            k = _norm(w)
            if len(k) >= 2 and k not in COMMON:
                counts[k] += 2 * f["count"]
                shape.setdefault(k, Counter())[w] += 1
    prof["terms"] = [shape[k].most_common(1)[0][0] for k, _ in counts.most_common(40)]
    openers, lens, questions, polite = Counter(), [], 0, 0
    for t in texts:
        ws = [w.lower() for w in _words(t)]
        if not ws:
            continue
        lens.append(len(ws))
        if len(ws) >= 2:
            openers[" ".join(ws[:2])] += 1
        questions += t.strip().endswith("?") or ws[0] in ("what", "where", "when", "why", "how", "who", "which", "is", "are",
                                                          "can", "could", "does", "do", "did", "will", "would", "should")
        polite += bool(POLITE_RE.search(t))
    prof["style"] = {"messages": len(lens), "avg_words": round(sum(lens) / len(lens), 1),
                     "questions_pct": round(100.0 * questions / len(lens)), "polite_pct": round(100.0 * polite / len(lens)),
                     "openers": [o for o, n in openers.most_common(8) if n >= 2]}
    prof["phrases"] = prof["style"]["openers"]
    prof["advice"] = _advice(prof)
    return prof


def end_of_speech_ms(prof):
    """How long a silence should be before a listener decides the sentence is over: a little longer than the long pauses."""
    p95 = (prof.get("pauses") or {}).get("p95_ms")
    return int(max(700, min(2000, round((p95 + 350) / 50.0) * 50))) if p95 else None


def _advice(prof):
    out = []
    lv = prof.get("level") or {}
    if lv.get("speech_db") is not None and lv["speech_db"] < -35:
        out.append(f"Speech is quiet ({lv['speech_db']} dB): move closer to the microphone or raise its gain.")
    if lv.get("clipped_pct", 0) > 1:
        out.append(f"Some recordings are distorted by loudness ({lv['clipped_pct']}% of frames clip): lower the microphone gain.")
    if lv.get("snr_db") is not None and lv["snr_db"] < 15:
        out.append(f"The background is loud next to the voice (only {lv['snr_db']} dB apart): recordings made somewhere "
                   "quieter will train better.")
    eos = end_of_speech_ms(prof)
    if eos:
        out.append(f"Pauses inside a sentence last up to about {prof['pauses']['p95_ms']} ms: wait {eos} ms of silence "
                   "before deciding the sentence is over.")
    rc = prof.get("recogniser") or {}
    if rc.get("low_confidence_pct", 0) >= 25:
        out.append(f"The recogniser was unsure about {rc['low_confidence_pct']}% of recordings: check those first.")
    return out


# ---------------------------------------------------------------- the bundle for BMO
def _profile_text(prof):
    """The profile in plain sentences, short enough to hand to BMO's language model as background."""
    lines = ["# The owner's speech, as learned by the Dispatcher", ""]
    if prof.get("pace"):
        lines.append(f"- The owner speaks at about {prof['pace']['wpm']} words a minute "
                     f"({prof['pace']['articulation_wpm']} not counting pauses).")
    if prof.get("pauses"):
        lines.append(f"- Pauses inside a sentence are typically {prof['pauses']['median_ms']} ms and up to about "
                     f"{prof['pauses']['p95_ms']} ms. A pause does not mean the sentence is over.")
    if prof.get("pitch"):
        lines.append(f"- The voice sits around {prof['pitch']['median_hz']} Hz (roughly {prof['pitch']['low_hz']} to "
                     f"{prof['pitch']['high_hz']} Hz).")
    if prof.get("level"):
        lines.append(f"- Typical loudness at the microphone: {prof['level']['speech_db']} dB, with the room at "
                     f"{prof['level']['noise_db']} dB.")
    st = prof.get("style") or {}
    if st:
        lines.append(f"- A typical message is {st['avg_words']} words. {st['questions_pct']}% are questions and "
                     f"{st['polite_pct']}% carry a please or thank you.")
        if st.get("openers"):
            lines.append("- Messages often start with: " + ", ".join(f'"{o}"' for o in st["openers"]) + ".")
    if prof.get("terms"):
        lines.append("- Names and terms the owner uses: " + ", ".join(prof["terms"][:30]) + ".")
    if prof.get("corrections"):
        lines += ["", "## Words that are often misheard", ""]
        lines += [f'- "{c["heard"]}" usually means "{c["meant"]}" (seen {c["count"]} time{"s" if c["count"] != 1 else ""}).'
                  for c in prof["corrections"][:20]]
    if prof.get("advice"):
        lines += ["", "## Advice", ""] + [f"- {a}" for a in prof["advice"]]
    return "\n".join(lines) + "\n"


README = """# Voice bundle for BMO

Built {when} by the Codebase Manager's Dispatcher from spoken conversations with its owner.
Everything here was recorded and measured on this PC; no audio was sent anywhere.

## What is inside

| File | What it is |
|---|---|
| `speaker_profile.json` | Everything learned, as data: pace, pauses, loudness, noise, pitch, vocabulary, misheard words, advice. |
| `speaker_profile.md` | The same in plain sentences. Short enough to give BMO's language model as background about its owner. |
| `wavs/` | {clips} recordings, 16 kHz mono 16-bit WAV: the format BMO's Whisper service takes. |
| `metadata.csv` | `id|text|text` for every recording (LJSpeech layout, which most speech trainers read). |
| `metadata_checked.csv` | The same, only recordings whose words the owner checked or corrected ({verified} so far). |
| `manifest.jsonl` | One JSON object per recording: file, text, seconds, checked or not, the recogniser's confidence, measurements. |
| `reference/` | The cleanest few recordings with their words, picked as reference samples for cloning a voice. |
| `apply/whisper_initial_prompt.txt` | A prompt for Whisper that names the terms the owner uses. |
| `apply/hotwords.txt` | The same terms, one per line. |
| `apply/corrections.json` | Misheard words and what they should have been, for a fix-up step after recognition. |
| `apply/endpointing.json` | How long to wait in silence before deciding the owner has finished speaking. |
| `persona/` | The Dispatcher's character, what it learned about the owner and {exchanges} conversation exchanges, in the shape BMO's brain uses. It has its own README. |

## Using it to make BMO's hearing clearer

1. **Prompt (no training, works today).** BMO's Whisper service (`tts/stt_server.py`) passes an `initial_prompt`
   to the model. Replace its text with the one line in `apply/whisper_initial_prompt.txt`. It starts with the same
   words as the current prompt, so the service's check that drops an echoed prompt keeps working.
2. **Fix-ups (no training).** Apply `apply/corrections.json` to the recognised text before it is used:
   whole-word, case-insensitive replacement of `heard` by `meant`. Start with the pairs seen more than once.
3. **Endpointing.** `apply/endpointing.json` gives the silence, in milliseconds, after which the owner has really
   stopped. BMO's `voice.py` decides the end of an utterance; a shorter wait than this cuts the sentence off in the middle.
4. **Fine-tuning Whisper.** `metadata_checked.csv` and `wavs/` are a training set. Fine-tuning needs hours of
   checked speech to help more than it harms; this bundle has {minutes} minutes of speech (recordings checked: {verified}).
   Until there is much more, steps 1 to 3 give the gain.

## Using it for BMO's own voice

BMO speaks with Kokoro (`tts/tts_server.py`), whose voices are fixed: it cannot be trained on these recordings.
Its header notes that a voice cloned from the owner's samples (F5-TTS or XTTS) can sit behind the same endpoint.
Those engines want a clean reference recording of about 10 to 30 seconds with its exact words: `reference/` holds
the best candidates found so far, each with a `.txt` beside it. `speaker_profile.json` gives the pace to match
(`pace.articulation_wpm`) when choosing Kokoro's `speed`.

## Using it for BMO's character

`persona/README.md` says how each file there maps onto BMO's brain: the persona text and extra rules, the people
book entry for the owner, and the conversations as examples or as a training set.

## How good is this bundle

{notes}

The recordings are of a real person's voice. Keep the bundle on machines you control.
"""


def write_bundle(root, rows, prof, clip_path, health, persona=None):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = Path(root) / f"bmo-voice-{stamp}"
    (out / "wavs").mkdir(parents=True, exist_ok=True)
    (out / "apply").mkdir(exist_ok=True)
    (out / "reference").mkdir(exist_ok=True)
    kept = []
    for r in rows:
        src = clip_path(r["id"])
        if not r.get("clip") or not r.get("text") or not _usable(r) or not src.is_file():
            continue
        shutil.copyfile(src, out / "wavs" / f"{r['id']}.wav")
        kept.append(r)
    one = lambda s: " ".join(str(s).replace("|", " ").split())
    for name, pick in (("metadata.csv", kept), ("metadata_checked.csv", [r for r in kept if r.get("verified")])):
        with open(out / name, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, delimiter="|", quoting=csv.QUOTE_NONE, escapechar="\\", lineterminator="\n")
            for r in pick:
                w.writerow([r["id"], one(r["text"]), one(r["text"])])
    with open(out / "manifest.jsonl", "w", encoding="utf-8") as f:
        for r in kept:
            f.write(json.dumps({"audio_filepath": f"wavs/{r['id']}.wav", "text": r["text"], "duration": r.get("seconds"),
                                "checked": bool(r.get("verified")), "heard": r.get("heard"), "logprob": r.get("logprob"),
                                "no_speech": r.get("no_speech"), "recorded": r.get("t"), "device": r.get("actor"),
                                "measurements": r.get("stats")}, ensure_ascii=False) + "\n")
    # Reference samples for voice cloning: long enough, clean, undistorted, and with words that were checked if possible.
    def score(r):
        s = r.get("stats") or {}
        return (bool(r.get("verified")), min(s.get("snr_db") or 0, 40) - 4 * (s.get("clipped_pct") or 0) + min(r.get("seconds") or 0, 12))
    refs = sorted((r for r in kept if 3.0 <= (r.get("seconds") or 0) <= 20 and ((r.get("stats") or {}).get("snr_db") or 0) >= 15),
                  key=score, reverse=True)[:5]
    for r in refs:
        shutil.copyfile(clip_path(r["id"]), out / "reference" / f"{r['id']}.wav")
        (out / "reference" / f"{r['id']}.txt").write_text(r["text"] + "\n", encoding="utf-8")
    terms = prof.get("terms") or []
    prompt = "BiMo the robot. " + ", ".join(terms[:28]) + "." if terms else "BiMo the robot."
    (out / "apply" / "whisper_initial_prompt.txt").write_text(prompt + "\n", encoding="utf-8")
    (out / "apply" / "hotwords.txt").write_text("\n".join(terms) + ("\n" if terms else ""), encoding="utf-8")
    index._write_json(out / "apply" / "corrections.json", prof.get("corrections") or [])
    index._write_json(out / "apply" / "endpointing.json", {
        "end_of_speech_silence_ms": end_of_speech_ms(prof), "pause_median_ms": (prof.get("pauses") or {}).get("median_ms"),
        "pause_p95_ms": (prof.get("pauses") or {}).get("p95_ms"), "pauses_measured": (prof.get("pauses") or {}).get("count", 0)})
    with open(out / "speaker_profile.json", "w", encoding="utf-8") as f:
        json.dump({**prof, "engines": {"speech_to_text": health.get("stt_engine"), "text_to_speech_voice": health.get("voice")}},
                  f, indent=1, ensure_ascii=False)
    (out / "speaker_profile.md").write_text(_profile_text(prof), encoding="utf-8")
    verified = sum(1 for r in kept if r.get("verified"))
    minutes = round(sum(r.get("seconds") or 0 for r in kept) / 60.0, 1)
    notes = []
    if not kept:
        notes.append("There are no recordings yet: talk to the Dispatcher by voice with voice learning switched on.")
    else:
        if verified < len(kept):
            notes.append(f"{len(kept) - verified} of the {len(kept)} recordings have words nobody checked. They were kept "
                         "because the recogniser was confident, but only checked recordings should be trained on: check "
                         "them in Dispatcher, Settings, Voice learning.")
        if minutes < 30:
            notes.append(f"{minutes} minutes of speech is enough to set the prompt, the fix-ups and the endpointing, and to "
                         "pick a cloning reference. It is far too little to fine-tune a recogniser.")
        if not refs:
            notes.append("No recording was long and clean enough to serve as a voice-cloning reference "
                         "(3 to 20 seconds, voice at least 15 dB above the room).")
        if not prof.get("corrections"):
            notes.append("No misheard words were recorded yet: they appear when the words are corrected before sending, "
                         "or in the voice learning list.")
    notes += prof.get("advice") or []
    pinfo = None
    if persona:   # the dispatcher's character and conversations, in the shape BiMo's brain uses
        try:
            pinfo = persona(out / "persona")
            pinfo = {k: v for k, v in pinfo.items() if k != "dir"}
        except Exception as e:
            notes.append(f"The persona pack could not be written ({e.__class__.__name__}: {e}).")
    (out / "README.md").write_text(README.format(
        when=time.strftime("%Y-%m-%d %H:%M"), clips=len(kept), verified=verified, minutes=minutes,
        exchanges=(pinfo or {}).get("exchanges", 0),
        notes="\n".join(f"- {n}" for n in notes) or "- Nothing to flag."), encoding="utf-8")
    zpath = out.with_suffix(".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(out.rglob("*")):
            if p.is_file():
                z.write(p, f"{out.name}/{p.relative_to(out).as_posix()}")
    files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() and p.parent.name not in ("wavs", "reference"))
    return {"dir": str(out), "zip": str(zpath), "utterances": len(kept), "verified": verified, "minutes": minutes,
            "references": len(refs), "files": files, "notes": notes, "persona": pinfo}


# ---------------------------------------------------------------- module interface
_inst = None
_inst_lock = threading.Lock()


def get(cfg):
    global _inst
    with _inst_lock:
        if _inst is None:
            _inst = Talk(cfg)
        return _inst


def _wrap(fn):
    def handler(app, p, ctx):
        try:
            return fn(get(app.cfg), p, ctx)
        except Refused as e:
            return e.status, {"error": str(e)}
    return handler


def _local_only(fn):
    def inner(t, p, ctx):
        if ctx.get("remote"):
            raise Refused("this is done on the PC's own dashboard", 403)
        return fn(t, p, ctx)
    return inner


def routes(app):
    from .server import Raw
    get(app.cfg)

    def tts(t, p, ctx):
        return Raw(t.tts(p.get("text"), p.get("voice"), p.get("speed")), "audio/wav")

    def before(p):
        try:
            return float(p["before"]) if p.get("before") else None
        except (TypeError, ValueError):
            return None

    return {
        ("POST", "/api/talk/hear"): _wrap(lambda t, p, ctx: t.hear(ctx.get("raw") or b"", ctx.get("type") or "",
                                                                   ctx.get("actor", "local"))),
        ("POST", "/api/talk/tts"): _wrap(tts),
        ("GET", "/api/talk/state"): _wrap(lambda t, p, ctx: t.state()),
        ("POST", "/api/talk/settings"): _wrap(lambda t, p, ctx: t.set_settings(p, ctx)),
        ("GET", "/api/talk/utterances"): _wrap(lambda t, p, ctx: t.utterances(dispatch._int(p.get("limit"), 30), before(p))),
        ("POST", "/api/talk/utterance"): _wrap(lambda t, p, ctx: t.edit(p.get("id"), p, ctx.get("actor", "local"))),
        ("GET", "/api/talk/clip"): _wrap(lambda t, p, ctx: Raw(t.clip(p.get("id")), "audio/wav")),
        ("POST", "/api/talk/bundle"): _wrap(_local_only(lambda t, p, ctx: t.bundle(ctx.get("actor", "local")))),
        ("POST", "/api/talk/forget"): _wrap(_local_only(lambda t, p, ctx: t.forget(p, ctx.get("actor", "local")))),
    }


def state(app):
    t = get(app.cfg)
    h = t.health()
    return {"learn": t.settings["learn"], "tts": h["tts"], "stt": h["stt"]}


def start(app):
    threading.Thread(target=get(app.cfg).health, kwargs={"wait": True}, daemon=True, name="talk-probe").start()


# ---------------------------------------------------------------- command line
def _cmd_talk(a, cfg):
    t = get(cfg)
    if a.what == "bundle":
        out = t.bundle()
        print(f"{out['dir']}\n{out['zip']}\n{out['utterances']} recordings ({out['verified']} checked), {out['minutes']} minutes")
        for n in out["notes"]:
            print(" -", n)
    elif a.what == "profile":
        print(_profile_text(t.profile() or {}), end="")
    else:
        h = t.health(wait=True)
        s = t.state()
        print(f"learning {'on' if s['learn'] else 'off'}; {s['counts']['utterances']} recordings "
              f"({s['counts']['verified']} checked, {s['counts']['seconds']} s); "
              f"speech-to-text {'up' if h['stt'] else 'DOWN'}; text-to-speech {'up' if h['tts'] else 'DOWN'}")


def add_cli(subparsers):
    p = subparsers.add_parser("talk", help="voice learning: status, the learned profile, or build the bundle for BMO")
    p.add_argument("what", nargs="?", default="status", choices=("status", "profile", "bundle"))
    return {"talk": _cmd_talk}
