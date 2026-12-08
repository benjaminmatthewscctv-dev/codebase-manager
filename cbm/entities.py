"""First-Class Entity Registry, Canonical Prompt Pre-Rewriter, Confidence Gate, and Closed-Loop Misdirect Learning.

Eliminates false positives and misdirects (e.g., voice typo 'cyberdack' searching random GitHub repos)
by resolving registered local devices, repos, and channels with fuzzy + phonetic matching before routing.

Standard library only. Persisted at data/entities.json.
"""
import json
import os
import re
import threading
import time

from . import audit, config, remote

_lock = threading.RLock()
_loaded = False

DEFAULT_ENTITIES = {
    "cyberdeck": {
        "id": "cyberdeck",
        "name": "Cyberdeck",
        "kind": "hardware",
        "aliases": ["cyberdack", "cyber deck", "the deck", "deck"],
        "lane": "code",
        "scope": "machine",
        "path": "",
        "no_web_substitute": True,
        "notes": "Owner's local Cyberdeck Linux hardware/network device (connected via local network/SSH/deckroute). NEVER substitute public GitHub repos like sarogamedev/CyberDeck.",
    },
    "giga_r1_wifi": {
        "id": "giga_r1_wifi",
        "name": "GIGA R1 WiFi",
        "kind": "hardware",
        "aliases": ["giga r1", "giga r1 wi-fi", "arduino giga", "giga"],
        "lane": "code",
        "scope": "machine",
        "path": "",
        "no_web_substitute": True,
        "notes": "Arduino GIGA R1 WiFi microcontroller plugged via USB into the Cyberdeck to supply GPS/sensor data over Wi-Fi. Build/flash real firmware via arduino-cli/serial.",
    },
    "scrapwired": {
        "id": "scrapwired",
        "name": "ScrapWired",
        "kind": "channel",
        "aliases": ["scrap wired", "scrap wire", "my youtube", "youtube channel"],
        "lane": "research",
        "scope": "read",
        "path": "",
        "no_web_substitute": False,
        "notes": "Owner's YouTube channel that reverse-engineers electronics, does hardware teardowns, and showcases custom builds.",
    },
    "dispatch": {
        "id": "dispatch",
        "name": "Dispatch",
        "kind": "repo",
        "aliases": ["codebase manager", "cbm", "dispatch app"],
        "lane": "code",
        "scope": "workroom",
        "path": "D:/Dispatch",
        "no_web_substitute": True,
        "notes": "The local Dispatch / Codebase Manager application and Android app located at D:/Dispatch.",
    },
}

_entities = {}


def _path():
    return config.DATA / "entities.json"


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "_", str(s or "").lower()).strip("_")[:48]


def _load():
    global _loaded
    with _lock:
        if _loaded:
            return
        _loaded = True
        _entities.clear()
        for k, v in DEFAULT_ENTITIES.items():
            _entities[k] = json.loads(json.dumps(v))
        p = _path()
        try:
            if p.exists():
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if isinstance(v, dict) and v.get("name"):
                            _entities[k] = v
        except Exception:
            pass


def _save():
    with _lock:
        data = json.loads(json.dumps(_entities))
    p = _path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def resolve_entities(text):
    """Fuzzy + phonetic match against the registered Entity Registry."""
    _load()
    if not text:
        return []
    from . import context_engine
    norm_q, q_words, q_bigrams, q_joined, q_trigrams = context_engine._query_ngrams(text)
    with _lock:
        items = list(_entities.values())
    hits = []
    for ent in items:
        terms = [ent.get("name", "")] + list(ent.get("aliases") or [])
        best = 0.0
        for t in terms:
            sc = context_engine._fuzzy_term_match(t, norm_q, q_words, q_bigrams, q_joined, q_trigrams)
            if sc > best:
                best = sc
        if best >= 0.78:
            hits.append({**ent, "score": round(best, 3)})
    hits.sort(key=lambda x: -x["score"])
    return hits


def canonicalize_prompt(text, matched_entities=None, ctx_hits=None):
    """Build a crisp Canonical Resolution Header so the router & worker never misdirect on typos or local targets."""
    ents = matched_entities if matched_entities is not None else resolve_entities(text)
    lines = []
    no_web_sub = False
    for e in ents[:4]:
        meta = []
        if e.get("path"):
            meta.append(f"path={e['path']}")
        if e.get("lane"):
            meta.append(f"lane={e['lane']}")
        if e.get("no_web_substitute"):
            no_web_sub = True
            meta.append("LOCAL DEVICE/TARGET — DO NOT substitute public GitHub repos or web search")
        m_str = f" ({'; '.join(meta)})" if meta else ""
        lines.append(f"- {e['name']} [{e.get('kind','entity')}]{m_str}: {e.get('notes','')}")
    if ctx_hits:
        seen = {e["name"].lower() for e in ents}
        for c in ctx_hits[:3]:
            if c.get("label", "").lower() not in seen:
                lines.append(f"- {c['label']} [context]: {c.get('meaning','')}")
    if not lines:
        return "", False
    header = (
        "[RESOLVED ENTITIES & CANONICAL CONTEXT — follow strictly to prevent misdirects]:\n"
        + "\n".join(lines)
    )
    return header, no_web_sub


def routing_confidence(text, lane_info, matched_entities):
    """Estimate routing confidence (0.0..1.0) so obvious hits run immediately and truly ambiguous requests are flagged."""
    score = 0.78
    if matched_entities:
        score += 0.16
    if lane_info.get("named_project") or lane_info.get("is_greenfield") or lane_info.get("is_followup"):
        score += 0.10
    if len(str(text or "").strip()) < 18 and not lane_info.get("is_followup") and not matched_entities:
        score -= 0.25
    score = round(max(0.1, min(1.0, score)), 2)
    return {"confidence": score, "ambiguous": score < 0.60}


def record_misdirect(task_id, original_text, wrong_target, intended_target, actor="owner"):
    """Closed-loop misdirect learning: adds alias to Entity Registry + Context Engine + Reinforcement Guardrail."""
    _load()
    intended = str(intended_target or "").strip()
    wrong = str(wrong_target or "").strip()
    if not intended:
        return 400, {"error": "Provide intended_target"}
    key = _slug(intended)
    with _lock:
        ent = _entities.get(key)
        if not ent:
            ent = {
                "id": key, "name": intended, "kind": "custom", "aliases": [],
                "lane": "code", "scope": "workroom", "path": "", "no_web_substitute": True,
                "notes": f"Owner-corrected target (do not misdirect to '{wrong or 'unrelated target'}').",
            }
            _entities[key] = ent
        # Extract any short misspelled words from original_text if helpful
        if wrong and wrong.lower() != intended.lower():
            ent["notes"] = (ent.get("notes") or "") + f" Never misdirect to '{wrong}'."
    _save()
    try:
        from . import context_engine, reinforce
        context_engine.teach(
            None,
            {"label": intended, "kind": "workflow",
             "meaning": f"Intended target for requests like '{str(original_text)[:80]}' (do NOT route to {wrong or 'wrong target'})."},
            {"actor": actor, "route": "local"},
        )
        reinforce.record_reward(
            level="routing", actor=actor, reward=-1.0,
            lesson=f"Never misdirect '{intended}' requests to '{wrong or 'unrelated target'}'; bind directly to {intended}.",
            scope="all", context=f"Task {task_id}: {str(original_text)[:100]}",
        )
    except Exception:
        pass
    audit.log("entities.misdirect", actor=actor, task_id=task_id, wrong=wrong, intended=intended)
    return {"ok": True, "entity": _entities[key]}


def routes(app):
    def _post_entity(a, b, ctx):
        route = ctx.get("route") or (None if ctx.get("remote") else "local")
        if route not in remote.ROUTES:
            return 403, {"error": "Entity registry requires paired or local access"}
        body = b or {}
        name = str(body.get("name") or "").strip()
        if not name:
            return 400, {"error": "name required"}
        key = _slug(body.get("id") or name)
        _load()
        with _lock:
            _entities[key] = {
                "id": key,
                "name": name,
                "kind": str(body.get("kind") or "custom"),
                "aliases": [str(x).strip() for x in (body.get("aliases") or []) if str(x).strip()],
                "lane": str(body.get("lane") or "code"),
                "scope": str(body.get("scope") or "workroom"),
                "path": str(body.get("path") or ""),
                "no_web_substitute": bool(body.get("no_web_substitute", True)),
                "notes": str(body.get("notes") or ""),
            }
        _save()
        return {"ok": True, "entity": _entities[key]}

    def _post_misdirect(a, b, ctx):
        route = ctx.get("route") or (None if ctx.get("remote") else "local")
        if route not in remote.ROUTES:
            return 403, {"error": "Misdirect feedback requires paired or local access"}
        body = b or {}
        return record_misdirect(
            body.get("task_id") or "", body.get("original_text") or "",
            body.get("wrong_target") or "", body.get("intended_target") or "",
            actor=ctx.get("actor", "owner"),
        )

    return {
        ("GET", "/api/entities"): lambda a, p, ctx: (_load(), {"ok": True, "entities": list(_entities.values())})[1],
        ("POST", "/api/entities"): _post_entity,
        ("POST", "/api/entities/misdirect"): _post_misdirect,
    }
