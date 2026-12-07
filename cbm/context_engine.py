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
        # 3. Reinforce any existing concepts mentioned or alluded to in this message
        toks = set(_tokens(clean))
        for key, c in list((prof.get("concepts") or {}).items()):
            terms = [c.get("label", "").lower()] + [a.lower() for a in (c.get("aliases") or [])]
            if any(t and len(t) >= 3 and t in low for t in terms):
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

    # Score concepts by alias/label match, token overlap, recency, and mention frequency
    scores = {}
    for key, c in concepts.items():
        s = 0.0
        terms = [c.get("label", "").lower()] + [a.lower() for a in (c.get("aliases") or [])]
        if any(t and len(t) >= 3 and t in q_low for t in terms):
            s += 8.0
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
    if route not in remote.MACHINE_ROUTES:
        return 403, {"error": "Context Engine controls are allowed at the PC or over Tailscale"}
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
        ("GET", "/api/context"): lambda a, p, ctx: view(a, p, ctx),
        ("POST", "/api/context/user"): lambda a, p, ctx: manage_user(a, p, ctx),
        ("POST", "/api/context/teach"): lambda a, p, ctx: teach(a, p, ctx),
        ("POST", "/api/context/forget"): lambda a, p, ctx: forget(a, p, ctx),
        ("POST", "/api/context/distill"): lambda a, p, ctx: distill_now(a, p, ctx),
    }
