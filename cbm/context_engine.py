"""Personal Context Engine (cbm/context_engine.py) — Per-User Longitudinal Concept & Allusion Memory.

Learns from each user over time so the Dispatcher and Office agents understand the concepts, shorthand,
allusions, preferences, and ongoing threads the user refers to — without needing them re-explained.

Multi-user by design:
- Starts with a single default user ("owner"), with isolated per-user profiles under
  `data/context_engine/profiles/<user_id>.json` and a registry (`registry.json`) so additional users
  can be added, switched, or bound to specific device aliases anytime.
- Real-time fast extraction (explicit teaching patterns + concept mentions + co-occurrence graph) runs
  synchronously with zero latency on every message.
- Background local-LLM distillation periodically extracts implicit allusions, shorthand meanings, and
  working preferences without blocking user requests.

Standard library only.
"""
import difflib
import json
import math
import os
import re
import threading
import time
import uuid

from . import audit, config, remote

MAX_CONCEPTS = 120
MAX_PREFS = 40
MAX_EPISODES = 80
DISTILL_EVERY = 3

_STOPWORDS = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "have", "what", "when", "where", "which", "would",
    "could", "should", "about", "into", "your", "just", "like", "make", "want", "need", "they", "them",
    "their", "there", "here", "been", "being", "will", "were", "also", "some", "more", "than", "then",
    "only", "very", "much", "good", "please", "thanks", "thank", "can", "you", "are", "was", "not", "but",
    "all", "any", "get", "got", "how", "why", "who", "our", "out", "use", "using", "able", "over", "time",
})

_TEACH_PATTERNS = (
    re.compile(r"\bwhen\s+i\s+say\s+[\"']?([^\"',.;:\n]{2,40})[\"']?\s*,?\s*i\s+mean\s+([^.\n]{3,160})", re.I),
    re.compile(r"\bremember\s+that\s+[\"']?([^\"',.;:\n]{2,40})[\"']?\s+(?:is|means|refers\s+to)\s+([^.\n]{3,160})", re.I),
    re.compile(r"\b[\"']?([a-zA-Z0-9][a-zA-Z0-9 _-]{1,34})[\"']?\s+(?:refers\s+to|stands\s+for)\s+([^.\n]{3,160})", re.I),
)

_DISTILL_SYSTEM = (
    "You are a Personal Context Engine distilling what a user means and alludes to from their recent interactions.\n"
    "Given the user's existing concepts/preferences and their recent messages, extract ONLY genuinely useful, "
    "reusable personal concepts, shorthand/allusions, ongoing projects/ideas, and communication preferences.\n"
    "Do NOT store passwords, API keys, secrets, or one-off noise.\n"
    "Reply with ONE JSON object and nothing else:\n"
    '{"concepts": [{"label": "<short name>", "kind": "project|idea|shorthand|workflow|topic", '
    '"meaning": "<1 concise sentence explaining what the user is alluding to>", '
    '"aliases": ["<shorthand phrase they use>"], "related": ["<other concept label>"]}], '
    '"preferences": ["<concise preference about style, tools, models, or workflow>"]}'
)

_INTENT_TRAIN_SYSTEM = (
    "You are the Downtime Context & Intent Training Agent for the Dispatch workstation.\n"
    "Your job is to study the Owner's recent requests, phrasing, typos/shorthand, and task outcomes so BOTH the "
    "Dispatcher router and local LLMs learn EXACTLY what the Owner's words mean and what intended result they expect.\n"
    "Focus on:\n"
    "- Hardware, projects, devices, and shorthand the Owner mentions (including common speech-to-text typos like 'cyberdack' -> 'cyberdeck').\n"
    "- Exact intended action & deliverable (e.g., when they say 'flash giga r1 wifi via USB', they want firmware built & flashed on a local COM port with machine access, NOT web browsing).\n"
    "- Never store passwords, API keys, or secrets.\n"
    "Reply with ONE JSON object and nothing else:\n"
    '{"mappings": [{"term": "<word or phrase>", "aliases": ["<typo or shorthand>"], '
    '"meaning": "<what it means on this PC>", '
    '"intended_result": "<exact outcome/action the Owner expects>", '
    '"preferred_lane": "code|research|chat|crew"}], '
    '"guardrail": "<1 concise intent-routing rule for the Dispatcher & LLMs>"}'
)

_lock = threading.RLock()
_registry = None
_profiles = {}          # user_id -> profile dict
_distilling = set()     # user_ids currently running background LLM distillation


def _base_dir():
    return config.DATA / "context_engine"


def _registry_path():
    return _base_dir() / "registry.json"


def _profile_path(user_id):
    safe = re.sub(r"[^a-z0-9_-]+", "_", str(user_id or "owner").lower()).strip("_") or "owner"
    return _base_dir() / "profiles" / f"{safe}.json"


def _short(text, limit=180):
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")[:48]


_SPOKEN_NUMS = {
    "zero": "0", "one": "1", "two": "2", "to": "2", "three": "3", "four": "4", "for": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
}


def _normalize_spoken(text):
    """Normalize common voice-dictation & spacing quirks for fuzzy matching."""
    s = re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()
    words = s.split()
    out = []
    for i, w in enumerate(words):
        # Only convert 'for'/'to' when adjacent to a short tech token like 'r1'/'qwen'/'giga'
        if w in ("to", "for") and not (i > 0 and len(words[i - 1]) <= 6):
            out.append(w)
        else:
            out.append(_SPOKEN_NUMS.get(w, w))
    return " ".join(out)


def _phonetic_key(word):
    """Lightweight English phonetic key to catch voice-to-text & spelling variants (cyberdack==cyberdeck, quinn==qwen)."""
    w = re.sub(r"[^a-z0-9]", "", str(word or "").lower())
    if len(w) < 3:
        return w
    w = w.replace("ph", "f").replace("ck", "k").replace("qu", "kw").replace("qw", "kw")
    w = w.replace("gh", "").replace("wh", "w").replace("kn", "n").replace("wr", "r")
    w = w.replace("x", "ks").replace("z", "s").replace("c", "k")
    # Collapse repeated chars
    w = re.sub(r"(.)\1+", r"\1", w)
    # Keep first char + strip internal vowels so vowel typos (cyberdack/cyberdeck, quinn/qwen) collide cleanly
    head, tail = w[0], re.sub(r"[aeiouy]", "", w[1:])
    return (head + tail)[:10]


def _query_ngrams(text):
    norm = _normalize_spoken(text)
    words = norm.split()
    bigrams = [f"{words[i]} {words[i + 1]}" for i in range(len(words) - 1)]
    joined = [f"{words[i]}{words[i + 1]}" for i in range(len(words) - 1)]
    trigrams = [f"{words[i]} {words[i + 1]} {words[i + 2]}" for i in range(len(words) - 2)]
    return norm, words, bigrams, joined, trigrams


def _fuzzy_term_match(term, norm_q, q_words, q_bigrams, q_joined, q_trigrams):
    """Return match score (0.0 .. 1.0) accounting for exact, spacing, misspelling, and spoken phonetic forms."""
    t_norm = _normalize_spoken(term)
    if not t_norm or len(t_norm) < 3:
        return 0.0
    t_compact = t_norm.replace(" ", "")
    if t_norm in norm_q or (len(t_compact) >= 5 and t_compact in norm_q.replace(" ", "")):
        return 1.0

    t_words = t_norm.split()
    t_phon = _phonetic_key(t_compact)
    candidates = q_words + q_joined if len(t_words) == 1 else (q_bigrams + q_trigrams + q_joined)
    best = 0.0
    for cand in candidates:
        c_compact = cand.replace(" ", "")
        if len(c_compact) < 3:
            continue
        if len(t_phon) >= 4 and _phonetic_key(c_compact) == t_phon:
            best = max(best, 0.90)
            continue
        if abs(len(c_compact) - len(t_compact)) <= max(2, len(t_compact) // 3):
            ratio = difflib.SequenceMatcher(None, t_compact, c_compact).ratio()
            if ratio >= 0.78:
                best = max(best, ratio)
    return best


def resolve_mentions(text, actor=None, user_id=None):
    """Fuzzy + phonetic lookup of Personal Context concepts mentioned/spoken in `text`.
    Returns list of {label, key, meaning, kind, score, preferred_lane} sorted by score.
    """
    uid = resolve_user(actor=actor, user_id=user_id)
    with _lock:
        prof = _load_profile(uid)
        concepts = dict(prof.get("concepts") or {})
    if not concepts or not text:
        return []
    norm_q, q_words, q_bigrams, q_joined, q_trigrams = _query_ngrams(text)
    hits = []
    for key, c in concepts.items():
        terms = [c.get("label", "")] + list(c.get("aliases") or [])
        best = 0.0
        for t in terms:
            sc = _fuzzy_term_match(t, norm_q, q_words, q_bigrams, q_joined, q_trigrams)
            if sc > best:
                best = sc
        if best >= 0.78:
            meaning = str(c.get("meaning") or "")
            lm = re.search(r"\[lane:\s*(code|research|chat|crew)\]", meaning, re.I)
            hits.append({
                "key": key,
                "label": c.get("label") or key,
                "meaning": meaning,
                "kind": c.get("kind") or "topic",
                "score": round(best, 3),
                "preferred_lane": lm.group(1).lower() if lm else "",
            })
    hits.sort(key=lambda x: -x["score"])
    return hits


def _tokens(text):
    return [w for w in re.findall(r"[a-z0-9]{3,}", str(text or "").lower()) if w not in _STOPWORDS]


def _atomic_write(path, data):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _default_registry():
    now = time.time()
    return {
        "active_user": "owner",
        "users": {
            "owner": {
                "id": "owner",
                "name": "Owner",
                "role": "primary",
                "aliases": ["local", "owner", "device:phone"],
                "created": now,
            }
        },
    }


def _default_profile(user_id, name="Owner"):
    now = time.time()
    return {
        "user_id": user_id,
        "name": name,
        "created": now,
        "updated": now,
        "unsynced_turns": 0,
        "concepts": {},       # key -> concept dict
        "preferences": [],    # list of {text, confidence, updated}
        "episodes": [],       # list of {id, at, text, outcome, source, project, concepts}
    }


def _load_registry():
    global _registry
    with _lock:
        if _registry is not None:
            return _registry
        p = _registry_path()
        try:
            if p.exists():
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("users"), dict) and raw["users"]:
                    _registry = raw
                    if _registry.get("active_user") not in _registry["users"]:
                        _registry["active_user"] = next(iter(_registry["users"]))
                    return _registry
        except Exception:
            pass
        _registry = _default_registry()
        _atomic_write(p, _registry)
        return _registry


def _save_registry():
    with _lock:
        if _registry is not None:
            _atomic_write(_registry_path(), _registry)


def resolve_user(actor=None, user_id=None):
    """Resolve which user profile owns a request: explicit user_id -> actor alias -> active_user."""
    reg = _load_registry()
    with _lock:
        users = reg["users"]
        if user_id:
            uid = _slug(user_id)
            if uid in users:
                return uid
        if actor:
            a_low = str(actor).strip().lower()
            if a_low in users:
                return a_low
            for uid, u in users.items():
                if a_low in [str(x).lower() for x in (u.get("aliases") or [])]:
                    return uid
        return reg.get("active_user") or "owner"


def _load_profile(user_id):
    reg = _load_registry()
    with _lock:
        uid = user_id if user_id in reg["users"] else reg["active_user"]
        if uid in _profiles:
            return _profiles[uid]
        p = _profile_path(uid)
        name = reg["users"].get(uid, {}).get("name") or uid
        prof = None
        try:
            if p.exists():
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    prof = _default_profile(uid, name)
                    prof.update({k: raw[k] for k in ("created", "updated", "unsynced_turns", "concepts", "preferences", "episodes") if k in raw})
        except Exception:
            prof = None
        if prof is None:
            prof = _default_profile(uid, name)
            _atomic_write(p, prof)
        _profiles[uid] = prof
        return prof


def _save_profile(uid):
    with _lock:
        prof = _profiles.get(uid)
        if prof is not None:
            prof["updated"] = time.time()
            _atomic_write(_profile_path(uid), prof)


def _upsert_concept(prof, label, meaning, kind="topic", aliases=None, related=None, confidence=0.75):
    label = _short(label, 48)
    meaning = _short(meaning, 220)
    key = _slug(label)
    if not key or not meaning:
        return None
    now = time.time()
    concepts = prof.setdefault("concepts", {})
    cur = concepts.get(key)
    clean_aliases = [_short(a, 44) for a in (aliases or []) if str(a or "").strip()]
    clean_related = [_slug(r) for r in (related or []) if _slug(r) and _slug(r) != key]
    if cur:
        cur["label"] = label
        if len(meaning) >= len(cur.get("meaning") or "") * 0.6:
            cur["meaning"] = meaning
        if kind in ("project", "idea", "shorthand", "workflow", "topic", "preference"):
            cur["kind"] = kind
        seen_a = {a.lower() for a in (cur.get("aliases") or [])}
        for a in clean_aliases:
            if a.lower() not in seen_a:
                cur.setdefault("aliases", []).append(a)
                seen_a.add(a.lower())
        cur["aliases"] = (cur.get("aliases") or [])[:10]
        seen_r = set(cur.get("related") or [])
        for r in clean_related:
            if r not in seen_r:
                cur.setdefault("related", []).append(r)
                seen_r.add(r)
        cur["related"] = (cur.get("related") or [])[:10]
        cur["mentions"] = int(cur.get("mentions") or 1) + 1
        cur["confidence"] = round(min(1.0, max(float(cur.get("confidence") or 0.6), confidence) + 0.04), 2)
        cur["last_seen"] = now
    else:
        concepts[key] = {
            "key": key,
            "label": label,
            "kind": kind if kind in ("project", "idea", "shorthand", "workflow", "topic", "preference") else "topic",
            "meaning": meaning,
            "aliases": clean_aliases[:10],
            "related": clean_related[:10],
            "mentions": 1,
            "confidence": round(min(1.0, confidence), 2),
            "last_seen": now,
        }
        # Prune lowest-salience concepts if over MAX_CONCEPTS
        if len(concepts) > MAX_CONCEPTS:
            victim = min(concepts.values(), key=lambda c: (c.get("mentions", 1), c.get("last_seen", 0)))
            concepts.pop(victim["key"], None)
    return concepts[key]


def _add_preference(prof, text, confidence=0.8):
    clean = _short(text, 180)
    if len(clean) < 4:
        return None
    norm = re.sub(r"[^a-z0-9]+", " ", clean.lower()).strip()
    prefs = prof.setdefault("preferences", [])
    now = time.time()
    for p in prefs:
        if re.sub(r"[^a-z0-9]+", " ", (p.get("text") or "").lower()).strip() == norm:
            p["updated"] = now
            p["confidence"] = round(min(1.0, float(p.get("confidence") or 0.7) + 0.05), 2)
            return p
    entry = {"text": clean, "confidence": round(min(1.0, confidence), 2), "updated": now}
    prefs.append(entry)
    del prefs[:-MAX_PREFS]
    return entry


def _distill_llm(cfg, uid):
    """Background local-LLM distillation of recent user episodes into concepts, allusions & preferences."""
    try:
        from . import dispatch
        with _lock:
            prof = _load_profile(uid)
            recent = list(prof.get("episodes") or [])[-8:]
            existing_c = [f"{c['label']}: {c['meaning']}" for c in list((prof.get("concepts") or {}).values())[:20]]
            existing_p = [p.get("text") for p in (prof.get("preferences") or [])[-12:]]
        if not recent:
            return
        ep_lines = "\n".join(
            f"- [{e.get('source','chat')}] {e.get('text')}" + (f" => {e.get('outcome')}" if e.get("outcome") else "")
            for e in recent
        )
        user_prompt = (
            f"User: {prof.get('name', uid)}\n"
            f"Existing learned concepts:\n" + ("\n".join(existing_c) or "(none yet)") + "\n\n"
            f"Existing preferences:\n" + ("\n".join(existing_p) or "(none yet)") + "\n\n"
            f"Recent user interactions:\n{ep_lines}\n\n"
            "Extract any new or refined concepts/allusions/shorthand and preferences."
        )
        # Prefer CPU offload or resident local-only model so we never interrupt active GPU tasks
        model = dispatch._opt(cfg, "cpu_model") or dispatch._ollama_resident(cfg) or dispatch._opt(cfg, "local_model") or "qwen3:14b"
        if ":cloud" in model.lower():
            model = dispatch._opt(cfg, "local_model") or "qwen3:14b"
        url = dispatch._opt(cfg, "ollama_url") + "/api/chat"
        opts = dispatch._ollama_options_for(cfg, model, desired_ctx=4096, compute="cpu", temperature=0.2, num_predict=360)
        body = {
            "model": model,
            "stream": False,
            "think": False,
            "format": "json",
            "keep_alive": dispatch.OLLAMA_KEEP_ALIVE,
            "options": opts,
            "messages": [
                {"role": "system", "content": _DISTILL_SYSTEM},
                {"role": "user", "content": user_prompt},
            ],
        }
        r = dispatch._http(url, body, timeout=45)
        raw = ((r.get("message") or {}).get("content") or "").strip()
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            return
        parsed = json.loads(m.group(0))
        if not isinstance(parsed, dict):
            return
        with _lock:
            prof = _load_profile(uid)
            for c in (parsed.get("concepts") or [])[:8]:
                if isinstance(c, dict) and c.get("label") and c.get("meaning"):
                    _upsert_concept(
                        prof, c["label"], c["meaning"],
                        kind=str(c.get("kind") or "topic"),
                        aliases=c.get("aliases") if isinstance(c.get("aliases"), list) else [],
                        related=c.get("related") if isinstance(c.get("related"), list) else [],
                        confidence=0.78,
                    )
            for p_txt in (parsed.get("preferences") or [])[:5]:
                if isinstance(p_txt, str):
                    _add_preference(prof, p_txt, confidence=0.78)
            prof["unsynced_turns"] = 0
        _save_profile(uid)
        audit.log("context.distilled", actor=uid, concepts=len(parsed.get("concepts") or []),
                  prefs=len(parsed.get("preferences") or []))
    except Exception:
        pass
    finally:
        with _lock:
            _distilling.discard(uid)


def observe(cfg, text, outcome="", source="dispatch", actor=None, user_id=None, project=None, allow_llm=True):
    """Record a user interaction, extract immediate explicit allusions/co-occurrences, and schedule distillation."""
    clean = _short(text, 400)
    if len(clean) < 2:
        return None
    uid = resolve_user(actor=actor, user_id=user_id)
    now = time.time()
    low = clean.lower()
    with _lock:
        prof = _load_profile(uid)
        # 1. Explicit teaching patterns ("when I say X I mean Y", "remember that X is Y")
        matched_keys = []
        for pat in _TEACH_PATTERNS:
            for m in pat.finditer(clean):
                c = _upsert_concept(prof, m.group(1).strip(), m.group(2).strip(), kind="shorthand",
                                    aliases=[m.group(1).strip()], confidence=0.95)
                if c:
                    matched_keys.append(c["key"])
        # 2. If a known project was active, reinforce it as a project concept
        if project:
            c = _upsert_concept(prof, project, f"User workspace project '{project}'", kind="project",
                                aliases=[project], confidence=0.8)
            if c:
                matched_keys.append(c["key"])
        # 3. Reinforce any existing concepts mentioned or alluded to (including misspellings & spoken forms)
        toks = set(_tokens(clean))
        norm_q, q_words, q_bigrams, q_joined, q_trigrams = _query_ngrams(clean)
        for key, c in list((prof.get("concepts") or {}).items()):
            terms = [c.get("label", "")] + list(c.get("aliases") or [])
            if any(_fuzzy_term_match(t, norm_q, q_words, q_bigrams, q_joined, q_trigrams) >= 0.78 for t in terms if t):
                c["mentions"] = int(c.get("mentions") or 1) + 1
                c["last_seen"] = now
                matched_keys.append(key)
        # 4. Link co-occurring concepts so allusions expand across the graph
        uniq_keys = list(dict.fromkeys(matched_keys))
        for k1 in uniq_keys:
            c1 = prof["concepts"].get(k1)
            if not c1:
                continue
            rel = list(c1.get("related") or [])
            for k2 in uniq_keys:
                if k2 != k1 and k2 not in rel:
                    rel.append(k2)
            c1["related"] = rel[:10]
        # 5. Append compact episode
        ep = {
            "id": "ep-" + uuid.uuid4().hex[:8],
            "at": now,
            "text": clean,
            "outcome": _short(outcome, 180) if outcome else "",
            "source": source,
            "project": project or "",
            "concepts": uniq_keys[:6],
            "tokens": list(toks)[:20],
        }
        prof.setdefault("episodes", []).append(ep)
        del prof["episodes"][:-MAX_EPISODES]
        prof["unsynced_turns"] = int(prof.get("unsynced_turns") or 0) + 1
        should_distill = allow_llm and cfg is not None and prof["unsynced_turns"] >= DISTILL_EVERY and uid not in _distilling
        if should_distill:
            _distilling.add(uid)
    _save_profile(uid)
    if should_distill:
        threading.Thread(target=_distill_llm, args=(cfg, uid), daemon=True, name=f"ctx-distill-{uid}").start()
    return ep


def retrieve(query="", actor=None, user_id=None, max_chars=1600):
    """Retrieve personalized concepts, allusions, preferences, and recent episodes relevant to `query`."""
    uid = resolve_user(actor=actor, user_id=user_id)
    with _lock:
        prof = _load_profile(uid)
        concepts = dict(prof.get("concepts") or {})
        prefs = list(prof.get("preferences") or [])
        episodes = list(prof.get("episodes") or [])
        name = prof.get("name") or uid

    if not concepts and not prefs and not episodes:
        return ""

    q_low = str(query or "").lower()
    q_toks = set(_tokens(query))
    now = time.time()

    # Score concepts by exact, fuzzy misspelling, & spoken phonetic match + token overlap + recency
    norm_q, q_words, q_bigrams, q_joined, q_trigrams = _query_ngrams(query)
    scores = {}
    for key, c in concepts.items():
        s = 0.0
        terms = [c.get("label", "")] + list(c.get("aliases") or [])
        best_match = max((_fuzzy_term_match(t, norm_q, q_words, q_bigrams, q_joined, q_trigrams) for t in terms if t), default=0.0)
        if best_match >= 0.78:
            s += 8.0 * best_match
        c_toks = set(_tokens(f"{c.get('label','')} {c.get('meaning','')} {' '.join(c.get('aliases') or [])}"))
        overlap = len(q_toks & c_toks)
        if overlap:
            s += overlap * 2.2
        age_days = max(0.0, (now - float(c.get("last_seen") or 0)) / 86400.0)
        recency = 1.0 / (1.0 + age_days * 0.25)
        salience = math.log1p(int(c.get("mentions") or 1)) * 0.6 + recency * 1.1
        scores[key] = s + salience

    # 1-hop graph expansion: boost concepts linked to strong direct matches
    for key, sc in list(scores.items()):
        if sc >= 7.0:
            for rel in (concepts[key].get("related") or []):
                if rel in scores:
                    scores[rel] += 2.0

    top_concepts = sorted(concepts.values(), key=lambda c: -scores.get(c["key"], 0))[:7]
    # Score recent episodes (favor recent + token overlap)
    scored_eps = []
    for idx, ep in enumerate(reversed(episodes[-25:])):
        ep_toks = set(ep.get("tokens") or _tokens(ep.get("text", "")))
        ov = len(q_toks & ep_toks)
        rec_bonus = 2.0 if idx < 3 else 0.5 / (1 + idx * 0.2)
        scored_eps.append((ov * 2.0 + rec_bonus, ep))
    scored_eps.sort(key=lambda x: -x[0])
    top_eps = [ep for _, ep in scored_eps[:3]]

    lines = [f"Personal Context for {name} (learned over time — use to understand what they are alluding to):"]
    if top_concepts:
        lines.append("Concepts & shorthand:")
        for c in top_concepts:
            al = f" (aliases: {', '.join(c['aliases'][:4])})" if c.get("aliases") else ""
            lines.append(f"- {c['label']} [{c.get('kind','topic')}]{al}: {c['meaning']}")
    if prefs:
        lines.append("User preferences:")
        for p in sorted(prefs, key=lambda x: -(x.get("confidence", 0) + (x.get("updated", 0) / 1e12)))[:5]:
            lines.append(f"- {p['text']}")
    if top_eps:
        lines.append("Recent relevant interactions:")
        for ep in top_eps:
            age_m = max(0, int((now - (ep.get("at") or now)) // 60))
            out_s = f" -> {ep['outcome']}" if ep.get("outcome") else ""
            lines.append(f"- [{age_m}m ago] {_short(ep['text'], 110)}{out_s}")
    return "\n".join(lines)[:max_chars]


# ---------------------------------------------------------------- Multi-User Management & API
def _owner_guard(ctx):
    route = (ctx or {}).get("route") or (None if (ctx or {}).get("remote") else "local")
    if route not in remote.ROUTES:
        return 403, {"error": "Context Engine controls require a paired device or local access"}
    return None


def view(app, params, ctx):
    reg = _load_registry()
    uid = resolve_user(actor=(ctx or {}).get("actor"), user_id=(params or {}).get("user"))
    with _lock:
        prof = _load_profile(uid)
        concepts = sorted((prof.get("concepts") or {}).values(), key=lambda c: (-c.get("mentions", 0), -c.get("last_seen", 0)))
        prefs = list(reversed(prof.get("preferences") or []))
        eps = list(reversed((prof.get("episodes") or [])[-15:]))
        users = list(reg["users"].values())
        active = reg["active_user"]
    q = str((params or {}).get("q") or "").strip()
    return {
        "active_user": active,
        "viewing_user": uid,
        "users": users,
        "profile": {
            "user_id": uid,
            "name": prof.get("name", uid),
            "concepts": concepts,
            "preferences": prefs,
            "episodes": eps,
            "counts": {"concepts": len(concepts), "preferences": len(prefs), "episodes": len(prof.get("episodes") or [])},
        },
        "preview": retrieve(q, user_id=uid) if q else "",
    }


def manage_user(app, body, ctx):
    denied = _owner_guard(ctx)
    if denied:
        return denied
    b = body or {}
    action = str(b.get("action") or "").strip().lower()
    reg = _load_registry()
    with _lock:
        if action == "add":
            name = _short(b.get("name") or "", 40)
            uid = _slug(b.get("user_id") or name)
            if not name or not uid:
                return 400, {"error": "Provide a user name"}
            if uid in reg["users"]:
                return 409, {"error": f"User '{uid}' already exists"}
            aliases = [_short(a, 40) for a in (b.get("aliases") or []) if str(a or "").strip()]
            reg["users"][uid] = {"id": uid, "name": name, "role": "member", "aliases": aliases, "created": time.time()}
            _profiles[uid] = _default_profile(uid, name)
            if b.get("activate", True):
                reg["active_user"] = uid
            _save_registry()
            _save_profile(uid)
            audit.log("context.user.add", actor=ctx.get("actor", "owner"), user=uid)
            return {"ok": True, "user": reg["users"][uid], "active_user": reg["active_user"]}
        if action == "switch":
            uid = _slug(b.get("user_id") or "")
            if uid not in reg["users"]:
                return 404, {"error": f"Unknown user '{uid}'"}
            reg["active_user"] = uid
            _save_registry()
            audit.log("context.user.switch", actor=ctx.get("actor", "owner"), user=uid)
            return {"ok": True, "active_user": uid}
        if action == "delete":
            uid = _slug(b.get("user_id") or "")
            if uid == "owner":
                return 400, {"error": "Cannot delete primary owner profile"}
            if uid not in reg["users"]:
                return 404, {"error": f"Unknown user '{uid}'"}
            reg["users"].pop(uid, None)
            _profiles.pop(uid, None)
            if reg.get("active_user") == uid:
                reg["active_user"] = "owner"
            _save_registry()
            try:
                _profile_path(uid).unlink(missing_ok=True)
            except OSError:
                pass
            audit.log("context.user.delete", actor=ctx.get("actor", "owner"), user=uid)
            return {"ok": True, "active_user": reg["active_user"]}
    return 400, {"error": "Unknown user action (use add, switch, or delete)"}


def teach(app, body, ctx):
    denied = _owner_guard(ctx)
    if denied:
        return denied
    b = body or {}
    uid = resolve_user(actor=(ctx or {}).get("actor"), user_id=b.get("user_id"))
    with _lock:
        prof = _load_profile(uid)
        out = {}
        if b.get("preference"):
            out["preference"] = _add_preference(prof, b["preference"], confidence=0.95)
        if b.get("label") and b.get("meaning"):
            aliases = b.get("aliases") if isinstance(b.get("aliases"), list) else (
                [x.strip() for x in str(b.get("aliases") or "").split(",") if x.strip()]
            )
            out["concept"] = _upsert_concept(
                prof, b["label"], b["meaning"],
                kind=str(b.get("kind") or "shorthand"), aliases=aliases, confidence=0.95,
            )
    if not out:
        return 400, {"error": "Provide label+meaning or preference"}
    _save_profile(uid)
    audit.log("context.teach", actor=uid, keys=list(out))
    return {"ok": True, "user_id": uid, **out}


def forget(app, body, ctx):
    denied = _owner_guard(ctx)
    if denied:
        return denied
    b = body or {}
    uid = resolve_user(actor=(ctx or {}).get("actor"), user_id=b.get("user_id"))
    removed = False
    with _lock:
        prof = _load_profile(uid)
        if b.get("key"):
            removed = prof.get("concepts", {}).pop(_slug(b["key"]), None) is not None
        elif b.get("preference"):
            needle = str(b["preference"]).strip().lower()
            before = len(prof.get("preferences") or [])
            prof["preferences"] = [p for p in (prof.get("preferences") or []) if (p.get("text") or "").strip().lower() != needle]
            removed = len(prof["preferences"]) < before
        elif b.get("episode_id"):
            before = len(prof.get("episodes") or [])
            prof["episodes"] = [e for e in (prof.get("episodes") or []) if e.get("id") != b["episode_id"]]
            removed = len(prof["episodes"]) < before
    if removed:
        _save_profile(uid)
    return {"ok": True, "removed": removed}


def train_intent_from_downtime(cfg, user_id=None, actor="Nova", max_tasks=10):
    """Downtime agent job: studies recent Owner requests & task outcomes to train Dispatcher + LLMs on word meanings & intended results."""
    uid = resolve_user(user_id=user_id)
    with _lock:
        if uid in _distilling:
            return {"ok": False, "reason": "already_running"}
        _distilling.add(uid)
    try:
        from . import dispatch, modelpick, reinforce
        # Gather recent Dispatch tasks (text, lane, scope, state, error/result snippet)
        tdir = config.DATA / "dispatch" / "tasks"
        samples = []
        if tdir.exists():
            files = sorted(tdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:max_tasks]
            for f in files:
                try:
                    t = json.loads(f.read_text(encoding="utf-8"))
                    plan = t.get("plan") or {}
                    samples.append(
                        f"- Request: {_short(t.get('text'), 160)} | lane={plan.get('lane') or '?'} scope={plan.get('scope') or '?'} "
                        f"state={t.get('state')} | outcome={_short(t.get('error') or t.get('result') or t.get('status') or '', 120)}"
                    )
                except Exception:
                    continue
        if not samples:
            return {"ok": False, "reason": "no_recent_tasks"}

        prof = _load_profile(uid)
        existing = [f"{c.get('label')}: {c.get('meaning')}" for c in list((prof.get("concepts") or {}).values())[:20]]
        user_prompt = (
            "Already-learned concepts:\n" + ("\n".join(existing) or "(none yet)")
            + "\n\nRecent Owner requests & task outcomes:\n" + "\n".join(samples)
            + "\n\nExtract the top 1-4 high-value word/phrase -> meaning -> intended_result mappings so future requests are understood accurately."
        )

        # Training is downtime work: it uses the model that is loaded already and never throws out another one for
        # itself. Only with nothing loaded does it pick a fast local model (gemma4:12b) to load.
        model = dispatch._ollama_resident(cfg) or ""
        if not model or ":cloud" in model.lower():
            models = [{"name": m, "size": 0, "params": None, "caps": []} for m in (dispatch._ollama_models(cfg) or [])]
            model = modelpick.pick_fast_router(models, fallback=dispatch._opt(cfg, "local_model") or "gemma4:12b")
        url = dispatch._opt(cfg, "ollama_url") + "/api/chat"
        opts = dispatch._ollama_options_for(cfg, model, desired_ctx=4096, compute="gpu", temperature=0.3, num_predict=550)
        body = {
            "model": model, "stream": False, "think": False, "format": "json",
            "keep_alive": dispatch.OLLAMA_KEEP_ALIVE, "options": opts,
            "messages": [
                {"role": "system", "content": _INTENT_TRAIN_SYSTEM},
                {"role": "user", "content": user_prompt},
            ],
        }
        r = dispatch._http(url, body, timeout=45)
        raw = ((r.get("message") or {}).get("content") or "").strip()
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            return {"ok": False, "reason": "no_json"}
        data = json.loads(m.group(0))
        mappings = data.get("mappings") if isinstance(data.get("mappings"), list) else []
        learned = []
        with _lock:
            prof = _load_profile(uid)
            for mp in mappings[:5]:
                if not isinstance(mp, dict):
                    continue
                term = _short(mp.get("term") or "", 42)
                meaning = _short(mp.get("meaning") or "", 140)
                intent = _short(mp.get("intended_result") or "", 150)
                if not term or not (meaning or intent):
                    continue
                full_meaning = f"{meaning}" + (f" → Intended result: {intent}" if intent else "")
                lane_hint = str(mp.get("preferred_lane") or "").strip().lower()
                if lane_hint in ("code", "research", "chat", "crew"):
                    full_meaning += f" [lane: {lane_hint}]"
                aliases = [str(a).strip() for a in (mp.get("aliases") or []) if str(a).strip()][:5]
                _upsert_concept(prof, term, full_meaning, kind="workflow", aliases=aliases, confidence=0.88)
                learned.append(term)
            if learned:
                _save_profile(uid)

        guardrail = _short(data.get("guardrail") or "", 200)
        if guardrail:
            reinforce.record_reward(
                level="context_trainer", actor=actor, reward=0.6,
                lesson=guardrail, scope="all", context=f"Downtime intent training ({', '.join(learned[:4])})",
            )
        audit.log("context.train_intent", actor=actor, learned=learned, guardrail=guardrail)
        return {"ok": True, "learned": learned, "guardrail": guardrail, "model": model}
    except Exception as e:
        return {"ok": False, "error": str(e)}
    finally:
        with _lock:
            _distilling.discard(uid)


def train_now(app, body, ctx):
    denied = _owner_guard(ctx)
    if denied:
        return denied
    b = body or {}
    uid = resolve_user(actor=(ctx or {}).get("actor"), user_id=b.get("user_id"))
    if b.get("sync"):
        return train_intent_from_downtime(app.cfg, user_id=uid, actor=str(b.get("agent") or "Nova"))
    threading.Thread(target=train_intent_from_downtime, args=(app.cfg, uid, str(b.get("agent") or "Nova")),
                     daemon=True, name="ctx-intent-train").start()
    return {"ok": True, "started": True, "user_id": uid}


def distill_now(app, body, ctx):
    denied = _owner_guard(ctx)
    if denied:
        return denied
    uid = resolve_user(actor=(ctx or {}).get("actor"), user_id=(body or {}).get("user_id"))
    with _lock:
        if uid in _distilling:
            return {"ok": True, "started": False, "reason": "already_running"}
        _distilling.add(uid)
    threading.Thread(target=_distill_llm, args=(app.cfg, uid), daemon=True, name=f"ctx-distill-{uid}").start()
    return {"ok": True, "started": True, "user_id": uid}


def state(app):
    reg = _load_registry()
    uid = reg.get("active_user") or "owner"
    prof = _load_profile(uid)
    return {
        "active_user": uid,
        "user_name": prof.get("name", uid),
        "users": len(reg.get("users") or {}),
        "concepts": len(prof.get("concepts") or {}),
        "preferences": len(prof.get("preferences") or {}),
    }


def routes(app):
    return {
        # /api/context itself is the search module's (context for a query); without a query it hands over to
        # view() here, which is how a page or an app written before this address existed still asks
        ("GET", "/api/context/profile"): lambda a, p, ctx: view(a, p, ctx),
        ("POST", "/api/context/user"): lambda a, p, ctx: manage_user(a, p, ctx),
        ("POST", "/api/context/teach"): lambda a, p, ctx: teach(a, p, ctx),
        ("POST", "/api/context/forget"): lambda a, p, ctx: forget(a, p, ctx),
        ("POST", "/api/context/distill"): lambda a, p, ctx: distill_now(a, p, ctx),
        ("POST", "/api/context/train"): lambda a, p, ctx: train_now(a, p, ctx),
    }
