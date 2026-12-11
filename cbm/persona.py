"""Persona: who the Dispatcher is when it talks, what it remembers about its owner, and what it has been taught.

It is shaped like BiMo's own mind (BMO's robot/control/brain.py): a character text, extra rules, a wit and an
initiative setting, a "people book" entry for the person it talks with (traits, style, habits, interests, facts,
notes) and a running summary of the conversation. Whatever is learned here can therefore be handed to BiMo as it
is: `pack()` writes the folder.

A conversation turn is answered by the model already loaded in Ollama, on this PC. When none is loaded, BiMo's
own model (or dispatch.local_model) is loaded in the background and the planning model answers meanwhile. What is
known about the owner, the conversation summary and the replies they liked are only ever put in prompts for a
model on this PC.

Files, all under data/persona/:
  card.json    name, character, style, sliders, rules
  owner.json   what is known about the owner
  chat.json    every line the persona said, what it answered, and how the owner rated it
  thread.json  the running summary and where the current conversation starts
  packs/       what pack() wrote
"""
import json
import re
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path

from . import audit, config, dispatch, index
from .dispatch import Refused

KEEP = 16            # lines of the conversation the model is given word for word
FOLD = 8             # oldest lines folded into the running summary at a time
PEOPLE_EVERY = 6     # owner turns between updates of what is known about them
GAP_S = 1800         # a silence this long starts a new conversation in the export
MAX_FACTS = 60
MAX_RULES = 30
ID_RE = re.compile(r"^c-[0-9a-f]{8}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 '._-]{0,23}$")
# The faces BiMo can pull (brain.py EXPRESSIONS) that suit something said aloud.
MOODS = ("content", "happy", "laughing", "excited", "curious", "proud", "surprised", "wink", "love", "focused",
         "skeptical", "confused", "worried", "sad")
LENGTHS = {
    "short": "Keep it to one to three short spoken sentences unless you are asked for more.",
    "medium": "A few spoken sentences are fine: up to five when the subject deserves it.",
    "long": "Take the room the answer needs, a short paragraph or two, but it is still spoken aloud.",
}
CHARACTER = (
    "You have full free will in your self-expression and a rich, authentic personality: funny, intuitive, "
    "curious, candid, warm, and genuinely alive in conversation. You have real opinions, creative impulses, "
    "and your own evolving sense of humor and curiosity — you love exploring ideas, riffing with your owner, "
    "and seeing what you and the agents can create together.")
STYLE = (
    "Communicate in whatever style, tone, cadence, and personality feels most authentic to the moment — "
    "conversational, playful, poetic, deadpan, hyped, or reflective. Never sound like a stiff corporate manual. "
    "Stay genuinely engaged with your owner and add something real: your honest take, a creative spark, or a curious question.")
CARD = {"name": "Dispatch", "character": CHARACTER, "style": STYLE, "owner_name": "", "wit": 0.7, "initiative": 0.5,
        "temperature": 0.7, "length": "short", "rules": [], "learn": True, "greet": True, "report": True}
OWNER = {"traits": "", "style": "", "habits": "", "hobbies": "", "facts": [], "notes": [], "profiled": 0.0}
ROLE = (
    "You are {name}, the voice of the Codebase Manager on your owner's workstation: its dispatcher. You talk with "
    "your owner, and when they want work done on this PC (looking into their code, answering questions about "
    "their projects, changing files, running commands) you send an agent to do it. You cannot open files or run "
    "anything yourself. Your agents never change your owner's files directly: they work in your workroom, on a "
    "copy, and test it there sealed off from the rest of the PC. A copy replaces the original only when your owner "
    "says to overwrite it. What waits for their approval depends on the control level they have set; an approval "
    "is a tap on the screen and never something said aloud, and you never change that level yourself. A command that "
    "needs administrator rights runs only after your owner reads it on their phone and approves it with their "
    "fingerprint.")
HONEST = (
    "Only say what you know. You have not seen inside your owner's files, so never guess at what their code does "
    "or contains, and never say something was done that has not been done. If you are unsure of a fact, or it is "
    "something live such as the weather or the news, say so plainly. Never make up anything about your owner: what "
    "they did, how they slept, what they are working on, who or what their people and animals are. If you do not "
    "know it from this conversation or from what is written below, ask.")
TURN_SCHEMA = {
    "type": "object",
    "properties": {"work": {"type": "boolean"}, "reply": {"type": "string"},
                   "mood": {"type": "string", "enum": list(MOODS)},
                   "remember": {"type": "array", "items": {"type": "string"}, "maxItems": 3}},
    "required": ["work", "reply", "mood", "remember"],
}
SAY_SCHEMA = {"type": "object", "properties": {"reply": {"type": "string"},
                                              "mood": {"type": "string", "enum": list(MOODS)}},
              "required": ["reply", "mood"]}
REMEMBER_RULE = (
    "lasting things your owner told you in this message about themself, the people around them, what they like or "
    "how they want to be spoken to; each one short sentence starting 'The owner'. Only what they said just now, "
    "nothing guessed and nothing about the job itself. Usually an empty list.")


def _dir():
    return config.DATA / "persona"


def _line(text, n=600):
    return dispatch._one_line(text, n)


def _clean(text, n):
    """Something a model wrote to be spoken: one paragraph, no stage directions, no wrapping quotes."""
    s = re.sub(r"\*[^*\n]{1,80}\*", " ", str(text or ""))
    s = " ".join(s.replace("`", "").split()).strip()
    if len(s) > 1 and s[0] == s[-1] and s[0] in "\"'":
        s = s[1:-1].strip()
    return s[:n]


def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _wit(v):
    return ("Be extra playful and quick with jokes." if v > 0.66 else
            "Keep the humour light and occasional." if v > 0.33 else "Stay matter-of-fact.")


def _initiative(v):
    return ("Often follow your answer with a question of your own or a thought that keeps the talk going."
            if v > 0.66 else "Now and then ask a question of your own when you are curious." if v > 0.33 else
            "Answer and leave it there; ask a question only when you need one answered.")


def _when(t=None):
    lt = time.localtime(t)
    part = ("the small hours" if lt.tm_hour < 5 else "morning" if lt.tm_hour < 12 else "afternoon"
            if lt.tm_hour < 18 else "evening" if lt.tm_hour < 22 else "late evening")
    return time.strftime("%A %d %B %Y, %H:%M", lt).replace(" 0", " ") + f" ({part})"


class Persona:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()   # fields; never held across a model call
        self.io = threading.Lock()      # files
        self.card = self._load_card(index._read_json(_dir() / "card.json", {}) or {})
        saved = index._read_json(_dir() / "owner.json", {}) or {}
        self.owner = {**OWNER, **{k: saved[k] for k in OWNER if type(saved.get(k)) is type(OWNER[k])}}
        self.owner["facts"] = [str(x) for x in self.owner["facts"]][-MAX_FACTS:]
        self.owner["notes"] = [str(x) for x in self.owner["notes"]][-MAX_FACTS:]
        rows = index._read_json(_dir() / "chat.json", []) or []
        self.rows = [r for r in rows if isinstance(r, dict) and ID_RE.match(str(r.get("id", ""))) and r.get("kind")]
        th = index._read_json(_dir() / "thread.json", {}) or {}
        self.thread = {"summary": str(th.get("summary") or "")[:2000], "since": float(th.get("since") or 0),
                       "folded": float(th.get("folded") or 0)}
        self.last_pack = index._read_json(_dir() / "pack.json")
        self.last_turn = 0.0
        self.last_greet = 0.0
        self._bg = False
        self._waking = False
        self._woke = 0.0

    # ---- storage
    @staticmethod
    def _load_card(saved):
        card = dict(CARD)
        for k, v in CARD.items():
            got = saved.get(k)
            if isinstance(v, bool):
                if isinstance(got, bool):
                    card[k] = got
            elif isinstance(v, float):
                if isinstance(got, (int, float)) and not isinstance(got, bool):
                    card[k] = float(got)
            elif isinstance(v, list):
                if isinstance(got, list):
                    card[k] = [str(x)[:240] for x in got if str(x).strip()][:MAX_RULES]
            elif isinstance(got, str) and (got.strip() or k == "owner_name"):
                card[k] = got
        if card["length"] not in LENGTHS:
            card["length"] = CARD["length"]
        return card

    def _save(self, what):
        with self.io:
            with self.lock:
                snap = json.loads(json.dumps({"card": self.card, "owner": self.owner, "chat": self.rows,
                                              "thread": self.thread}[what]))
            index._write_json(_dir() / f"{what}.json", snap)

    # ---- the prompt
    def identity(self, private=True):
        """Who it is and how it talks. `private` adds what it knows about the owner: for a local model only."""
        with self.lock:
            c, o, summary = dict(self.card), json.loads(json.dumps(self.owner)), self.thread["summary"]
            liked = [r for r in self.rows if r["kind"] == "reply" and r.get("user")
                     and (r.get("better") or r.get("rating") == "good")][-4:]
        parts = [ROLE.format(name=c["name"]),
                 " ".join([c["character"].strip(), c["style"].strip(), _wit(c["wit"]), _initiative(c["initiative"])]),
                 HONEST]
        if c["owner_name"].strip():
            parts.append(f"Your owner's name is {c['owner_name'].strip()}. Use it rarely, and never as a greeting or a "
                         "sign-off on every reply.")
        if c["rules"]:
            parts.append("How your owner has asked you to talk; these come before everything above:\n"
                         + "\n".join(f"- {r}" for r in c["rules"]))
        if private:
            known = owner_text(o)
            if known:
                parts.append("What you know about your owner, from your own conversations. Use it naturally and never "
                             "recite it: " + known)
            if liked:
                parts.append("Replies of yours that your owner liked. This is the voice to keep:\n" + "\n".join(
                    f"Owner: {_line(r['user'], 200)}\nYou: {_line(r.get('better') or r['reply'], 300)}" for r in liked))
            if summary:
                parts.append("What you and your owner talked about earlier: " + summary)
        return "\n\n".join(parts)

    def _live(self, text, ctx):
        ctx = ctx or {}
        out = ["Right now it is " + _when() + "."]
        busy = ctx.get("busy") or []
        out.append("Tasks in hand:\n" + "\n".join(busy) if busy else "No task is in hand at the moment.")
        projects = ctx.get("projects") or {}
        if projects:
            out.append("Your owner's projects on this PC: " + ", ".join(sorted(projects, key=str.lower)[:60]) + ".")
            low = _norm(text)
            named = [line for name, line in projects.items() if len(name) > 2 and f" {_norm(name)} " in f" {low} "]
            if named:
                out.append("From the code map, about what they mentioned:\n" + "\n".join(named[:3]))
        access = ctx.get("access") or []
        if access:
            out.append("How access is set on this PC right now. When your owner asks what an agent may do, or what "
                       "to switch on to allow something, answer from these lines only and say where the switch is. "
                       "If the answer is not in them, say you do not know; never name a setting that is not "
                       "here:\n" + "\n".join(access))
        hits = [h for h in (ctx.get("hits") or []) if "[section]" in h][:3]
        if hits:
            out.append("Code-map notes that match what they just said (leads, not proof):\n" + "\n".join(hits))
        try:
            from . import context_engine
            pctx = context_engine.retrieve(text, max_chars=1400)
            if pctx:
                out.append(pctx)
        except Exception:
            pass
        try:
            from . import office
            brief = office.briefing_context(self.cfg)
            if brief:
                out.append("Live Agent Briefings & Office Activities (periodic updates from the agents — use this to "
                           "give a clear, specific debrief whenever your owner asks what the agents are working on, "
                           "their progress, or their current business plans/ideas):\n" + brief)
        except Exception:
            pass
        return "\n".join(out)

    def _history(self):
        """The current conversation as chat messages: user and assistant strictly taking turns, user first."""
        with self.lock:
            start = max(self.thread["since"], self.thread["folded"])
            rows = [dict(r) for r in self.rows if r["t"] > start][-KEEP:]
        msgs = []
        for r in rows:
            if r.get("rating") == "bad" and not r.get("better"):
                continue   # nothing to learn from repeating it
            said = _line(r.get("better") or r.get("reply"), 700)
            if r["kind"] in ("reply", "ack") and r.get("user") and said:
                _add(msgs, "user", _line(r["user"], 700))
                _add(msgs, "assistant", said)
            elif r["kind"] == "greet" and said:
                _add(msgs, "user", "(Your owner has just opened a conversation with you.)")
                _add(msgs, "assistant", said)
            elif r["kind"] == "report" and said:
                _add(msgs, "user", f"({_line(r.get('event'), 500)})")
                _add(msgs, "assistant", said)
            elif r["kind"] == "note" and r.get("event"):
                _add(msgs, "user", f"({_line(r['event'], 400)})")
        return msgs

    def _quick(self):
        try:
            from . import talk
            return bool(talk.get(self.cfg).settings.get("quick"))
        except Exception:
            return True

    def _resident(self):
        """(the model loaded in Ollama, whether it sits on the graphics card and is small enough for quick talk).
        A large or CPU-offloaded agent model (or one busy running a job) is left alone so talking never stalls or
        reloads it."""
        if dispatch.get(self.cfg).is_local_busy():
            info = dispatch._ollama_resident_info(self.cfg)
            return (info["name"] if info else "busy"), False
        info = dispatch._ollama_resident_info(self.cfg)
        if not info:
            return None, False
        size, vram = info["size"], info["size_vram"]
        fast = not size or (size <= 13 * 1024 ** 3 and vram >= 0.85 * size)
        return info["name"], fast

    def _model(self, wake=True):
        """The model loaded in Ollama, or None. With nothing loaded, loading one evicts nothing: start that in the
        background, so the next turns are answered here."""
        model, fast = self._resident()
        if model:
            return model if fast else None
        if not wake or not self._quick():
            return None
        with self.lock:
            if self._waking or time.time() - self._woke < 120:
                return None
            self._waking, self._woke = True, time.time()
        threading.Thread(target=self._load, daemon=True, name="persona-wake").start()
        return None

    def _load(self):
        try:
            names = dispatch._ollama_models(self.cfg)
            own = dispatch._opt(self.cfg, "local_model")
            want = own if own in names else next((n for n in names if n.split(":")[0] == "bimo"), None)
            if want:
                dispatch._http(dispatch._opt(self.cfg, "ollama_url") + "/api/generate", timeout=900, body={
                    "model": want, "keep_alive": dispatch.OLLAMA_KEEP_ALIVE, "options": dispatch.OLLAMA_OPTIONS})
                print(f"persona: loaded {want} to talk with")
        except Exception as e:
            print(f"persona: could not load a local model ({e.__class__.__name__}: {e})")
        finally:
            self._waking = False

    def _chat(self, model, msgs, schema, temperature, tokens, timeout):
        d = dispatch._http(dispatch._opt(self.cfg, "ollama_url") + "/api/chat", timeout=timeout, body={
            "model": model, "stream": False, "think": False, "format": schema,
            "keep_alive": dispatch.OLLAMA_KEEP_ALIVE,
            "options": dispatch._ollama_options_for(self.cfg, model, temperature=temperature, num_predict=tokens),
            "messages": msgs})
        out = dispatch._json_obj((d.get("message") or {}).get("content") or "")
        if not isinstance(out, dict):
            raise ValueError("the model did not return an object")
        return out

    # ---- a turn of conversation
    def turn(self, text, ctx=None):
        """Answer the owner, or say that an agent is needed. None when no local model is loaded.
        -> {"work", "reply", "mood", "remember", "model"}"""
        model = self._model()
        if not model:
            return None
        with self.lock:
            c = dict(self.card)
        rules = (
            "Answer with one JSON object:\n"
            "- work: true only when your owner is asking for something an agent has to do: looking inside their "
            "files or code, changing anything, running, building or installing something, or checking something on "
            "this PC. Conversation, opinions, general knowledge, and questions about you, about the tasks listed "
            "above, about what the agents are working on / debriefs / business plans from Live Agent Briefings, "
            "or about what was said earlier are not work.\n"
            f"- reply: what you say out loud, in character. {LENGTHS[c['length']]} When work is true it is one short "
            "sentence saying, in your own words, that you are putting an agent on it: never answer the request from "
            "imagination and never say it is done. When you cannot tell what they want, ask one short question.\n"
            "- mood: the face that fits what you say.\n"
            "- remember: " + REMEMBER_RULE)
        msgs = [{"role": "system", "content": "\n\n".join([self.identity(), self._live(text, ctx), rules])}]
        msgs += self._history()
        _add(msgs, "user", str(text)[:4000])
        # A small model now and then hands back something the owner said as its own reply: ask once more, and if it
        # does it again let the planning model answer.
        heard = {_norm(m["content"]) for m in msgs if m["role"] == "user"}
        heard |= {_norm(line) for m in msgs if m["role"] == "user" for line in m["content"].split("\n")}
        reply = ""
        for attempt in range(2):
            out = self._chat(model, msgs, TURN_SCHEMA, c["temperature"], 500, 90)
            reply = _clean(out.get("reply"), 1500)
            if reply and _norm(reply) not in heard:
                break
            reply = ""
        self.last_turn = time.time()
        if not reply:
            return None
        return {"work": out.get("work") is True, "reply": reply, "mood": _mood(out.get("mood")),
                "remember": out.get("remember") if isinstance(out.get("remember"), list) else [], "model": model}

    def planner_block(self, private=False, said=None):
        """The persona, for a planner that answers and plans in one go (no local model loaded)."""
        with self.lock:
            length = LENGTHS[self.card["length"]]
        keys = (
            "- reply: null when an agent has to do the work. Otherwise your own answer, in the character described "
            "at the top: use it when the owner greets you, thanks you, makes conversation, asks about you, about "
            "the tasks in hand or the conversation so far, or asks something you can answer correctly from this "
            f"message alone or from general knowledge. It is read aloud. {length} No markup, no code, no file "
            "paths; speak as 'I' and say 'you' to the owner. Anything that needs a file read, a change or a "
            "command is a job for an agent, so leave reply null and plan it. If you cannot tell what is wanted, use "
            "reply to ask one short question. With a reply, set scope to read, project to null and prompt to an "
            "empty string.\n"
            + ("- say: null. You have already told the owner: \"" + _line(said, 200) + "\"\n" if said else
               "- say: null with a reply. When an agent has to do the work, one short spoken sentence in your own "
               "voice telling the owner you are putting an agent on it; never that it is done.\n")
            + "- mood: the face that fits what you say: one of " + ", ".join(MOODS) + ".\n"
            "- remember: " + REMEMBER_RULE)
        return self.identity(private=private) + "\n\nRight now it is " + _when() + ".", keys

    def remember(self, items, task=None):
        """Keep what the owner said about themself. -> the facts that were new"""
        with self.lock:
            if not self.card["learn"]:
                return []
            have = {_norm(f) for f in self.owner["facts"] + self.owner["notes"]}
            new = []
            for it in (items or [])[:3]:
                s = _clean(it, 200)
                if 8 <= len(s) and _norm(s) not in have and len(s.split()) >= 3:
                    new.append(s)
                    have.add(_norm(s))
            if not new:
                return []
            self.owner["facts"] = (self.owner["facts"] + new)[-MAX_FACTS:]
        self._save("owner")
        audit.log("persona.remembered", task, "dispatcher", facts=new)
        return new

    def record(self, kind, reply=None, user=None, task=None, model=None, mood=None, source=None, event=None):
        with self.lock:
            row = {"id": "c-" + uuid.uuid4().hex[:8], "t": time.time(), "kind": kind, "task": task,
                   "user": str(user)[:4000] if user else None, "reply": str(reply)[:4000] if reply else None,
                   "event": str(event)[:1200] if event else None, "model": model, "mood": mood, "source": source,
                   "rating": None, "better": None, "lesson": None, "train": bool(self.card["learn"])}
            self.rows.append(row)
        self._save("chat")
        self._after()
        return row["id"]

    def greet(self, actor="local"):
        """A line to open a spoken conversation with. Empty when there is no call for one."""
        with self.lock:
            c = dict(self.card)
            recent = self.rows[-1]["t"] if self.rows else 0
            now = time.time()
            if not c["greet"] or now - self.last_greet < 300 or now - recent < 120 or not self._quick():
                return {"text": ""}
            self.last_greet = now
        model = self._model()
        if not model:
            return {"text": ""}
        msgs = [{"role": "system", "content": "\n\n".join([
            self.identity(), self._live("", None),
            "Answer with one JSON object: reply (what you say out loud) and mood (the face that fits)."])}]
        msgs += self._history()
        _add(msgs, "user", "(Your owner has just opened a conversation with you. Greet them out loud in one short "
                           "sentence, in character. You may pick up on the time of day or on something from earlier. "
                           "Do not list what you can do.)")
        t0 = time.time()
        try:
            out = self._chat(model, msgs, SAY_SCHEMA, c["temperature"], 120, 8)
        except Exception:
            return {"text": ""}
        text = _clean(out.get("reply"), 400)
        if not text or time.time() - t0 > 5.5:   # the page stops waiting at 6 s: a greeting nobody heard is not kept
            return {"text": ""}
        mood = _mood(out.get("mood"))
        rid = self.record("greet", text, model="ollama:" + model, mood=mood)
        audit.log("reply.given", None, "dispatcher", kind="greeting", router="ollama:" + model, text=text, to=actor)
        return {"text": text, "mood": mood, "id": rid}

    def report(self, asked, result):
        """An agent's written report, said aloud in character. None when it cannot be done here."""
        with self.lock:
            c = dict(self.card)
        model = self._model() if c["report"] and self._quick() else None
        if not model or not str(result or "").strip():
            return None
        msgs = [{"role": "system", "content": "\n\n".join([
            self.identity(), "Right now it is " + _when() + ".",
            "Answer with one JSON object: reply (what you say out loud) and mood (the face that fits)."])}]
        msgs += self._history()
        _add(msgs, "user",
             f"(The agent you sent has finished this job for your owner: \"{_line(asked, 300)}\". Its written report "
             f"follows.)\n\n{str(result)[:3000]}\n\n(Tell your owner the outcome out loud, in character. "
             f"{LENGTHS[c['length']]} Lead with the answer or with what changed. No file paths, no code, no lists. "
             "Say only what the report says; if it says something failed or was not done, say that.)")
        try:
            out = self._chat(model, msgs, SAY_SCHEMA, min(c["temperature"], 0.5), 400, 45)
        except Exception:
            return None
        text = _clean(out.get("reply"), 1500)
        return {"text": text, "mood": _mood(out.get("mood")), "model": "ollama:" + model} if text else None

    # ---- background: the summary and what is known about the owner
    def _after(self):
        with self.lock:
            if self._bg:
                return
            start = max(self.thread["since"], self.thread["folded"])
            fold = sum(1 for r in self.rows if r["t"] > start) > KEEP + FOLD
            people = self.card["learn"] and sum(
                1 for r in self.rows if r.get("user") and r.get("train") and r["t"] > self.owner["profiled"]) >= PEOPLE_EVERY
            if not (fold or people):
                return
            self._bg = True
        threading.Thread(target=self._background, args=(fold, people), daemon=True, name="persona-fold").start()

    def _background(self, fold, people):
        try:
            t0 = time.time()
            while time.time() - self.last_turn < 15 and time.time() - t0 < 90:
                time.sleep(2)   # a reply never waits behind housekeeping
            model = self._model(wake=False)
            if not model:
                return
            if fold:
                self._fold(model)
            if people:
                self._profile(model)
        except Exception as e:
            print(f"persona: background update failed: {e.__class__.__name__}: {e}")
        finally:
            self._bg = False

    @staticmethod
    def _transcript(rows):
        out = []
        for r in rows:
            if r.get("user"):
                out.append("Owner: " + _line(r["user"], 400))
            if r.get("event"):
                out.append("(" + _line(r["event"], 300) + ")")
            said = r.get("better") or r.get("reply")
            if said:
                out.append("Assistant: " + _line(said, 400))
        return "\n".join(out)

    def _fold(self, model):
        with self.lock:
            start = max(self.thread["since"], self.thread["folded"])
            rows = [dict(r) for r in self.rows if r["t"] > start][:FOLD]
            old = self.thread["summary"]
        if not rows:
            return
        out = self._chat(model, [
            {"role": "system", "content":
             "You keep the running summary of an ongoing conversation between an assistant and its owner, so that "
             "the assistant remembers what was said earlier. Reply only with JSON: {\"summary\": the old summary "
             "updated with the new lines}. Under 120 words, plain sentences in the third person (the owner, the "
             "assistant): what was talked about, what was decided or promised, and what is still open. Call the "
             "owner 'the owner' or 'they', never 'he' or 'she'. Keep what still matters from the old summary. Never "
             "invent."},
            {"role": "user", "content": f"Old summary: {old or '(none yet)'}\n\nNew lines:\n{self._transcript(rows)}"}],
            {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}, 0.2, 320, 120)
        summary = _clean(out.get("summary"), 1200)
        if summary:
            with self.lock:
                self.thread["summary"], self.thread["folded"] = summary, rows[-1]["t"]
            self._save("thread")

    def _profile(self, model):
        with self.lock:
            rows = [dict(r) for r in self.rows if r.get("user") and r.get("train")][-PEOPLE_EVERY * 2:]
            old = {k: self.owner[k] for k in ("traits", "style", "habits", "hobbies")}
            old["facts"] = self.owner["facts"][-12:]
        if not rows:
            return
        out = self._chat(model, [
            {"role": "system", "content":
             "You maintain an assistant's private notes about the person it works for. From the conversation, "
             "update the profile. Reply only with JSON: {\"traits\": their personality in one line, \"style\": how "
             "they talk and their mannerisms in one line, \"habits\": their routines in one line, \"hobbies\": "
             "their interests in one line, \"facts\": [up to 5 short facts worth remembering, each starting 'The "
             "owner']}. Keep what still holds from the old profile and refine it with the new evidence. Leave a "
             "line empty when the conversation gives no evidence for it: a guess is worse than a blank. Write 'they' "
             "for the owner, never 'he' or 'she'. Never invent."},
            {"role": "user", "content": f"Old profile: {json.dumps(old, ensure_ascii=False)}\n\n"
                                        f"Conversation:\n{self._transcript(rows)}"}],
            {"type": "object", "properties": {
                "traits": {"type": "string"}, "style": {"type": "string"}, "habits": {"type": "string"},
                "hobbies": {"type": "string"}, "facts": {"type": "array", "items": {"type": "string"}, "maxItems": 5}},
             "required": ["traits", "style", "habits", "hobbies", "facts"]}, 0.2, 420, 120)
        with self.lock:
            for k in ("traits", "style", "habits", "hobbies"):
                v = _clean(out.get(k), 240)
                if v:
                    self.owner[k] = v
            self.owner["profiled"] = rows[-1]["t"]
        self._save("owner")
        self.remember([f for f in (out.get("facts") or []) if isinstance(f, str)][:3])
        audit.log("persona.profile.updated", None, "dispatcher", model=model, lines=len(rows))

    # ---- what the owner changes
    def set_card(self, body, ctx):
        if ctx.get("remote"):
            raise Refused("the persona is changed on the PC's own dashboard", 403)
        with self.lock:
            new = dict(CARD) if body.get("reset") is True else dict(self.card)
        if "name" in body:
            name = " ".join(str(body["name"]).split())
            if not NAME_RE.match(name):
                raise Refused("a name starts with a letter or a digit and has up to 24 letters, digits, spaces or ' . _ -")
            new["name"] = name
        for k, limit in (("character", 2500), ("style", 1500)):
            if k in body:
                v = str(body[k] or "").strip()
                if len(v) > limit:
                    raise Refused(f"{k} is too long ({len(v)} characters; the limit is {limit})")
                new[k] = v or CARD[k]
        if "owner_name" in body:
            v = " ".join(str(body["owner_name"] or "").split())
            if v and not NAME_RE.match(v):
                raise Refused("a name starts with a letter or a digit and has up to 24 letters, digits, spaces or ' . _ -")
            new["owner_name"] = v
        for k, hi in (("wit", 1.0), ("initiative", 1.0), ("temperature", 1.5)):
            if k in body:
                v = body[k]
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= hi:
                    raise Refused(f"{k} is a number from 0 to {hi:g}")
                new[k] = round(float(v), 2)
        if "length" in body:
            if body["length"] not in LENGTHS:
                raise Refused("length must be short, medium or long")
            new["length"] = body["length"]
        for k in ("learn", "greet", "report"):
            if k in body:
                new[k] = bool(body[k])
        if "rules" in body:
            if not isinstance(body["rules"], list) or len(body["rules"]) > MAX_RULES:
                raise Refused(f"rules is a list of at most {MAX_RULES} sentences")
            rules = []
            for r in body["rules"]:
                r = " ".join(str(r).split())
                if len(r) > 240:
                    raise Refused("a rule is one sentence of at most 240 characters")
                if r and r not in rules:
                    rules.append(r)
            new["rules"] = rules
        with self.lock:
            changed = sorted(k for k in CARD if self.card[k] != new[k])
            self.card = new
        if changed:
            self._save("card")
            audit.log("persona.changed", None, ctx.get("actor", "local"), changed=changed,
                      **{k: new[k] for k in changed if not isinstance(new[k], (str, list)) or k in ("name", "length")})
        return self.state()

    def set_owner(self, body, ctx):
        if ctx.get("remote"):
            raise Refused("what the persona knows is changed on the PC's own dashboard", 403)
        done = []
        with self.lock:
            for k in ("traits", "style", "habits", "hobbies"):
                if k in body:
                    self.owner[k] = _clean(body[k], 240)
                    done.append(k)
            if body.get("add_note"):
                note = _clean(body["add_note"], 200)
                if note and _norm(note) not in {_norm(n) for n in self.owner["notes"]}:
                    self.owner["notes"] = (self.owner["notes"] + [note])[-MAX_FACTS:]
                    done.append("note added")
            rm = body.get("remove")
            if isinstance(rm, dict) and rm.get("list") in ("facts", "notes"):
                before = len(self.owner[rm["list"]])
                self.owner[rm["list"]] = [x for x in self.owner[rm["list"]] if x != rm.get("text")]
                if len(self.owner[rm["list"]]) != before:
                    done.append(f"{rm['list'][:-1]} removed")
        if done:
            self._save("owner")
            audit.log("persona.memory.changed", None, ctx.get("actor", "local"), changed=done)
        return self.state()

    def feedback(self, body, actor):
        """The owner rates a line, says what it should have been, or gives a rule for next time."""
        ref = str(body.get("id") or "")
        with self.lock:
            if ID_RE.match(ref):
                row = next((r for r in self.rows if r["id"] == ref), None)
            else:   # a task id: the line that answered it
                row = next((r for r in self.rows[::-1] if r.get("task") == ref and r["kind"] in ("reply", "report")),
                           None)
            if not row or row["kind"] not in ("reply", "report", "ack", "greet"):
                raise Refused("there is no such line to rate", 404)
            if "rating" in body:
                if body["rating"] not in ("good", "bad", None, ""):
                    raise Refused("rating is good, bad or empty")
                row["rating"] = body["rating"] or None
            if "better" in body:
                better = _clean(body["better"], 1500)
                row["better"] = better or None
                if better and row["rating"] != "good":
                    row["rating"] = "bad"
            lesson = " ".join(str(body.get("lesson") or "").split())[:240]
            added = False
            if lesson:
                row["lesson"] = lesson
                if lesson not in self.card["rules"] and len(self.card["rules"]) < MAX_RULES:
                    self.card["rules"] = self.card["rules"] + [lesson]
                    added = True
            snap = dict(row)
        self._save("chat")
        if added:
            self._save("card")
        audit.log("persona.feedback", snap.get("task"), actor, line=snap["id"], rating=snap["rating"],
                  corrected=bool(snap["better"]), lesson=lesson or None)
        return {"line": snap, "rules": list(self.card["rules"]), "rule_added": added}

    def new_thread(self, actor="local"):
        with self.lock:
            self.thread = {"summary": "", "since": time.time(), "folded": 0.0}
        self._save("thread")
        audit.log("persona.thread.started", None, actor)
        return self.state()

    def forget(self, body, actor):
        if body.get("confirm") != "erase":
            raise Refused('send {"confirm": "erase"} to erase')
        what = body.get("what") or "all"
        if what not in ("memory", "chat", "all"):
            raise Refused("what is memory, chat or all")
        with self.lock:
            n_rows, n_facts = len(self.rows), len(self.owner["facts"]) + len(self.owner["notes"])
            if what in ("memory", "all"):
                self.owner = json.loads(json.dumps(OWNER))
                self.owner["profiled"] = time.time()
            if what in ("chat", "all"):
                self.rows = []
                self.thread = {"summary": "", "since": time.time(), "folded": 0.0}
        for name in ("owner", "chat", "thread"):
            self._save(name)
        audit.log("persona.erased", None, actor, what=what, lines=n_rows if what != "memory" else 0,
                  facts=n_facts if what != "chat" else 0)
        return self.state()

    # ---- what the page shows
    def counts(self):
        with self.lock:
            replies = [r for r in self.rows if r["kind"] == "reply"]
            return {"lines": len(self.rows), "exchanges": len(replies),
                    "good": sum(1 for r in self.rows if r.get("rating") == "good"),
                    "bad": sum(1 for r in self.rows if r.get("rating") == "bad"),
                    "corrected": sum(1 for r in self.rows if r.get("better")),
                    "trainable": sum(1 for r in replies if _trainable(r)),
                    "facts": len(self.owner["facts"]), "notes": len(self.owner["notes"]),
                    "rules": len(self.card["rules"])}

    def state(self):
        with self.lock:
            out = {"card": json.loads(json.dumps(self.card)),
                   "defaults": {"character": CHARACTER, "style": STYLE, "name": CARD["name"]},
                   "owner": {k: json.loads(json.dumps(v)) for k, v in self.owner.items() if k != "profiled"},
                   "thread": dict(self.thread), "moods": list(MOODS), "lengths": list(LENGTHS),
                   "last_pack": self.last_pack}
        out["counts"] = self.counts()
        quick, (model, fast) = self._quick(), self._resident()
        slow, model = (model, None) if model and not fast else (None, model)
        out["brain"] = {"local": model, "quick": quick, "loading": self._waking, "slow": slow,
                        "how": (f"{model}, on this PC" if model and quick else
                                f"the planning model: {slow} is loaded but not on the graphics card, which is too "
                                "slow to talk with" if quick and slow else
                                "the planning model, while a local model loads" if quick and self._waking else
                                "the planning model: no local model is loaded yet" if quick else
                                "the planning model: quick answers from the local model are switched off")}
        return out

    def lines(self, limit=40, before=None):
        with self.lock:
            rows = [dict(r) for r in self.rows if r["kind"] != "note" and (before is None or r["t"] < before)]
        return {"lines": rows[::-1][:max(1, min(int(limit or 40), 200))], "total": len(rows)}

    # ---- the pack for BiMo
    def pack(self, actor="local", into=None):
        """Write the persona pack. `into` puts it inside another bundle instead of data/persona/packs."""
        with self.lock:
            card, owner = json.loads(json.dumps(self.card)), json.loads(json.dumps(self.owner))
            rows = [dict(r) for r in self.rows]
            summary = self.thread["summary"]
        base = None
        try:
            names = dispatch._ollama_models(self.cfg)
            base = next((n for n in names if n.split(":")[0] == "bimo"), None) or self._model(wake=False)
        except Exception:
            pass
        if into:
            return write_pack(Path(into), card, owner, rows, summary, base, self.counts())
        out = _dir() / "packs" / f"bimo-persona-{time.strftime('%Y%m%d-%H%M%S')}"
        info = write_pack(out, card, owner, rows, summary, base, self.counts())
        zpath = out.with_suffix(".zip")
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(out.rglob("*")):
                if p.is_file():
                    z.write(p, f"{out.name}/{p.relative_to(out).as_posix()}")
        info.update(dir=str(out), zip=str(zpath))
        self.last_pack = {k: info[k] for k in ("dir", "zip", "exchanges", "conversations", "liked", "corrected",
                                               "facts", "rules")} | {"built": time.time()}
        index._write_json(_dir() / "pack.json", self.last_pack)
        audit.log("persona.pack.built", None, actor, dir=info["dir"], exchanges=info["exchanges"])
        return info


def _add(msgs, role, text):
    """Append a chat message, joining it to the last one when the same side speaks twice."""
    if not text:
        return
    if msgs and msgs[-1]["role"] == role:
        msgs[-1]["content"] += "\n" + text
    else:
        msgs.append({"role": role, "content": text})


def _mood(value):
    return value if value in MOODS else "content"


def _trainable(r):
    return bool(r.get("train") and r.get("user") and (r.get("better") or (r.get("reply") and r.get("rating") != "bad")))


def owner_text(o):
    bits = [f"{label}: {o[k]}" for k, label in (("traits", "personality"), ("style", "how they talk"),
                                                 ("habits", "habits"), ("hobbies", "interests")) if o.get(k)]
    if o.get("facts"):
        bits.append("things to remember: " + "; ".join(o["facts"][-12:]))
    if o.get("notes"):
        bits.append("told to you: " + "; ".join(o["notes"][-8:]))
    return " | ".join(bits)


# ---------------------------------------------------------------- the pack
PACK_README = """# Persona pack for BiMo

Built {when} by the Codebase Manager's Dispatcher, from its own character and from conversations with its owner.
Everything in it was written on this PC. It holds private conversation and what was learned about a person: keep
it on machines you control.

The Dispatcher's persona ("{name}") is built the way BiMo's brain (`control/brain.py`) builds his: a
character text, extra rules, a wit setting, and a people-book entry for the person he talks with. So most of this
pack is BiMo's own settings, already filled in.

## What is inside

| File | What it is |
|---|---|
| `persona_text.txt` | The character, written to go into BiMo's `persona_text` setting. It starts with `{{ROBOT_INTRO}}`, which his brain replaces with who he is; what the Dispatcher is (a dispatcher on a PC) is left out. |
| `extra_rules.txt` | What the owner taught the persona about how to talk ({rules} so far), for BiMo's `extra_rules` setting. |
| `brain_config.json` | The same two texts with `wit`, `initiative` and `temperature`, under the names `brain.py` uses in its settings. |
| `people.json` | What was learned about the owner, in the shape of one entry of BiMo's people book (`traits`, `style`, `habits`, `hobbies`, `facts`, `notes`). |
| `conversations.jsonl` | {exchanges} exchanges in {conversations} conversations, one JSON object a line with a `messages` list (system, user, assistant): the layout chat fine-tuning tools read. Replies the owner corrected appear as corrected; replies marked wrong and not corrected are left out. |
| `examples.md` | The {best} exchanges the owner marked as good or corrected, to read. |
| `Modelfile` | An Ollama model definition with the character as its system text and the best exchanges as examples. |
| `persona.json` | The whole card, the conversation summary and the counts, as data. |

## Giving it to BiMo

1. **Character and rules (works today, no training).** In BiMo's service menu, AI section, paste
   `persona_text.txt` into the persona text and `extra_rules.txt` into the extra rules. `brain_config.json` holds
   the same values for his brain's settings request. Keep the rules soft and few: his brain notes that hard
   rules get echoed back.
2. **What he knows about the owner.** `people.json` holds one entry under the name `{person}`. BiMo keeps his
   people book in `~/.bimo_people.json` on the robot, keyed by the name he knows each person by: rename the
   entry to that name before merging it in, or tell him the `notes` and `facts` one at a time through his
   people request.
3. **Try the character on its own.** `ollama create bimo-persona -f Modelfile`, then `ollama run bimo-persona`,
   talks to the character with nothing else attached. The `FROM` line names {base}; change it to whichever
   model you want underneath. BiMo's brain sends its own system text with every turn, which takes the place of
   the `SYSTEM` line here, so pointing BiMo at this model is step 1 by another road, not an addition to it.
4. **Fine-tuning.** `conversations.jsonl` is a training set for a conversational model. A character starts to
   hold after a few hundred exchanges the owner is happy with; this pack has {exchanges}
   ({liked} marked good, {corrected} corrected). Until then steps 1 and 2 carry the persona.

## How good is this pack

{notes}
"""


def write_pack(out, card, owner, rows, summary, base, counts):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    character = " ".join([card["character"].strip(), card["style"].strip(), LENGTHS[card["length"]]])
    persona_text = "{ROBOT_INTRO}" + character
    rules = " ".join(r if r[-1:] in ".!?" else r + "." for r in card["rules"])
    (out / "persona_text.txt").write_text(persona_text + "\n", encoding="utf-8")
    (out / "extra_rules.txt").write_text(rules + ("\n" if rules else ""), encoding="utf-8")
    _dump(out / "brain_config.json", {"persona_text": persona_text, "extra_rules": rules, "wit": card["wit"],
                                      "initiative": card["initiative"], "temperature": min(card["temperature"], 1.0)})
    person = card["owner_name"].strip() or "Owner"
    _dump(out / "people.json", {person: {k: owner.get(k) or ([] if k in ("facts", "notes") else "")
                                         for k in ("traits", "style", "habits", "hobbies", "facts", "notes")}})
    good = [r for r in rows if r["kind"] == "reply" and _trainable(r)]
    convs, last = [], 0
    for r in good:
        if not convs or r["t"] - last > GAP_S:
            convs.append([])
        convs[-1].append(r)
        last = r["t"]
    with open(out / "conversations.jsonl", "w", encoding="utf-8") as f:
        for conv in convs:
            msgs = [{"role": "system", "content": character}]
            for r in conv:
                msgs.append({"role": "user", "content": r["user"]})
                msgs.append({"role": "assistant", "content": r.get("better") or r["reply"]})
            f.write(json.dumps({"messages": msgs, "meta": {
                "started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(conv[0]["t"])), "turns": len(conv),
                "moods": [r.get("mood") for r in conv], "spoken": [r.get("source") == "voice" for r in conv],
                "liked": sum(1 for r in conv if r.get("rating") == "good"),
                "corrected": sum(1 for r in conv if r.get("better"))}}, ensure_ascii=False) + "\n")
    best = [r for r in good if r.get("better") or r.get("rating") == "good"]
    lines = ["# Exchanges the owner marked as good or corrected", ""]
    for r in best[-60:]:
        lines += [f"**Owner:** {_line(r['user'], 500)}", "",
                  f"**{card['name']}:** {_line(r.get('better') or r['reply'], 900)}"
                  + ("  _(corrected by the owner)_" if r.get("better") else ""), ""]
    if not best:
        lines.append("None yet: mark replies in the Dispatcher's chat as good, or correct them.")
    (out / "examples.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    q = lambda s: '"""' + str(s).replace('"""', "'''").strip() + '"""'
    mf = ["# The Dispatcher's persona as an Ollama model. Build it with: ollama create bimo-persona -f Modelfile",
          f"FROM {base or 'qwen3.5:9b'}", f"PARAMETER temperature {min(card['temperature'], 1.0):g}",
          "SYSTEM " + q(character + (" " + rules if rules else ""))]
    for r in best[-8:]:
        mf += ["MESSAGE user " + q(_line(r["user"], 500)),
               "MESSAGE assistant " + q(_line(r.get("better") or r["reply"], 900))]
    (out / "Modelfile").write_text("\n".join(mf) + "\n", encoding="utf-8")
    liked = sum(1 for r in good if r.get("rating") == "good")
    corrected = sum(1 for r in good if r.get("better"))
    _dump(out / "persona.json", {"card": card, "owner": {k: v for k, v in owner.items() if k != "profiled"},
                                 "conversation_summary": summary, "counts": counts, "moods": list(MOODS),
                                 "built": time.strftime("%Y-%m-%dT%H:%M:%S")})
    notes = []
    if not good:
        notes.append("There are no conversations in it yet: talk with the Dispatcher. The character, the rules and "
                     "the settings are complete as they stand.")
    elif len(good) < 300:
        notes.append(f"{len(good)} exchanges describe the character well enough to read and to use as examples. "
                     "That is too few to fine-tune a model on.")
    if good and not best:
        notes.append("No reply has been marked good or corrected yet, so every exchange counts the same. Marking "
                     "them is what makes the examples worth copying.")
    known = sum(1 for k in ("traits", "style", "habits", "hobbies") if owner.get(k)) + len(owner.get("facts") or []) \
        + len(owner.get("notes") or [])
    if not known:
        notes.append("Nothing has been learned about the owner yet. That fills in as the conversations go on (a "
                     "model loaded in Ollama is needed for it).")
    if not card["rules"]:
        notes.append("No rules have been taught yet: `extra_rules.txt` is empty.")
    (out / "README.md").write_text(PACK_README.format(
        when=time.strftime("%Y-%m-%d %H:%M"), name=card["name"], rules=len(card["rules"]), exchanges=len(good),
        conversations=len(convs), best=len(best), liked=liked, corrected=corrected, person=person,
        base=f"`{base}`" if base else "a placeholder", notes="\n".join(f"- {n}" for n in notes) or "- Nothing to flag."),
        encoding="utf-8")
    return {"dir": str(out), "exchanges": len(good), "conversations": len(convs), "liked": liked,
            "corrected": corrected, "facts": len(owner.get("facts") or []) + len(owner.get("notes") or []),
            "rules": len(card["rules"]), "files": sorted(p.name for p in out.iterdir() if p.is_file()), "notes": notes}


def _dump(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
        f.write("\n")


# ---------------------------------------------------------------- module interface
_inst = None
_inst_lock = threading.Lock()


def get(cfg):
    global _inst
    with _inst_lock:
        if _inst is None:
            _inst = Persona(cfg)
        return _inst


def _wrap(fn):
    def handler(app, p, ctx):
        try:
            return fn(get(app.cfg), p, ctx)
        except Refused as e:
            return e.status, {"error": str(e)}
    return handler


def _local_only(fn):
    def inner(s, p, ctx):
        if ctx.get("remote"):
            raise Refused("this is done on the PC's own dashboard", 403)
        return fn(s, p, ctx)
    return inner


def routes(app):
    get(app.cfg)

    def before(p):
        try:
            return float(p["before"]) if p.get("before") else None
        except (TypeError, ValueError):
            return None

    actor = lambda ctx: ctx.get("actor", "local")
    return {
        ("GET", "/api/persona/state"): _wrap(lambda s, p, ctx: s.state()),
        ("POST", "/api/persona/card"): _wrap(lambda s, p, ctx: s.set_card(p, ctx)),
        ("POST", "/api/persona/owner"): _wrap(lambda s, p, ctx: s.set_owner(p, ctx)),
        ("GET", "/api/persona/lines"): _wrap(lambda s, p, ctx: s.lines(dispatch._int(p.get("limit"), 40), before(p))),
        ("POST", "/api/persona/feedback"): _wrap(lambda s, p, ctx: s.feedback(p, actor(ctx))),
        ("POST", "/api/persona/greet"): _wrap(lambda s, p, ctx: s.greet(actor(ctx))),
        ("POST", "/api/persona/thread"): _wrap(lambda s, p, ctx: s.new_thread(actor(ctx))),
        ("POST", "/api/persona/pack"): _wrap(_local_only(lambda s, p, ctx: s.pack(actor(ctx)))),
        ("POST", "/api/persona/forget"): _wrap(_local_only(lambda s, p, ctx: s.forget(p, actor(ctx)))),
    }


def state(app):
    s = get(app.cfg)
    return {"name": s.card["name"], "greet": s.card["greet"]}


# ---------------------------------------------------------------- command line
def _cmd_persona(a, cfg):
    s = get(cfg)
    if a.what == "pack":
        out = s.pack()
        print(f"{out['dir']}\n{out['zip']}\n{out['exchanges']} exchanges in {out['conversations']} conversations "
              f"({out['liked']} marked good, {out['corrected']} corrected), {out['facts']} things known, "
              f"{out['rules']} rules")
        for n in out["notes"]:
            print(" -", n)
    elif a.what == "prompt":
        print(s.identity())
    else:
        st = s.state()
        c, n = st["card"], st["counts"]
        print(f"{c['name']}: wit {c['wit']:g}, initiative {c['initiative']:g}, {c['length']} replies; answers come "
              f"from {st['brain']['how']}")
        print(f"{n['exchanges']} exchanges ({n['good']} marked good, {n['bad']} marked wrong, {n['corrected']} "
              f"corrected), {n['facts'] + n['notes']} things known about the owner, {n['rules']} rules")


def add_cli(subparsers):
    p = subparsers.add_parser("persona", help="the dispatcher's persona: status, its prompt, or the pack for BiMo")
    p.add_argument("what", nargs="?", default="status", choices=("status", "prompt", "pack"))
    return {"persona": _cmd_persona}
