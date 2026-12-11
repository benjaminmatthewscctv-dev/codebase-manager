"""Agents: the control plane for the dispatcher's agents, and the video workflow they run.

What the Agents page (web/crew.js) shows and changes, in a browser at the PC and in the phone app alike:
  slots     how many jobs run at once, by kind of agent, against what is running and waiting (capacity.py)
  limits    the owner's own ceilings, changed while the manager runs and kept in data/crew/settings.json. "auto"
            hands a limit back to the measurement. A limit is 1 to 12 jobs, and the local one is never above what
            Ollama answers side by side, because more than that only waits inside Ollama
  models    which local model each kind of job gets and why (modelpick.py), a model the owner settles for a kind,
            and what the Hub has that would do better (hub.py). A download is a dispatcher job that waits for
            approval; nothing in this module downloads anything
  video     a workflow for one episode of Scrapwired Studio: transcribe, rough cut, the studio's own titles, then
            an agent drafts the YouTube package (titles, description, chapters, tags, thumbnail text, a pinned
            comment, ideas for Shorts). The first three are the studio's own jobs, asked for through its API; the
            last is a dispatcher job at read scope, counted in the slots and written to the audit log like any
            other. Drafts are kept in data/crew/drafts and are the owner's to edit. Nothing is ever uploaded.
  assign    assignments: one large job done in parts by several agents until a check finds it complete. All of
            that is assign.py; this module only hands its routes on and counts what runs.
  practice  practice sessions: small jobs with a check a program runs, and the pass rates by model. All of that
            is practice.py; this module only hands its routes on.
  schedule  jobs the manager files by itself at set times or every so often (schedule.py), handed on likewise.
  social    the social sites local agents may read in a Chrome of their own (social.py), handed on likewise.
  services  what the features stand on, checked, and restarted with the owner's button (services.py), likewise.

Reading is answered wherever the manager answers. Limits and model choices are changed at the PC or over Tailscale
only, like every other change to how this PC is used. The control level is not touched from here at all.
"""
import hashlib
import json
import re
import threading
import time
import uuid
from urllib.parse import quote

from . import (assign, audit, capacity, config, desk, desktop, dispatch, elevate, harness, hub, index, model_scout,
               modelpick, practice, programs, ram_cache, remote, schedule, services, social, studio)
from .workroom import Refused

LIMIT_KEYS = ("total",) + capacity.KINDS
MAX_LIMIT = 12
BY_PAGE = "set on the Agents page"
ENDED = ("done", "failed", "cancelled", "denied")
# (key, what the page calls it, who does it)
STEPS = (("transcribe", "Transcribe the takes", "studio"), ("rough_cut", "Rough cut and proxy", "studio"),
         ("titles", "Studio titles and chapters", "studio"), ("draft", "Draft the YouTube package", "agent"))
STEP_BODY = {"rough_cut": {"render": True}}
STEP_TIMEOUT = {"transcribe": 3 * 3600, "rough_cut": 3 * 3600, "titles": 1800, "draft": 3600}
EPISODE_RE = re.compile(r"[^\x00-\x1f\\/?#%&]{1,120}\Z")
MATERIAL_CHARS = 5600           # of the 8000 a dispatcher job may be: the rest is the brief around it
KEEP_FLOWS = 20
# YouTube's own ceilings, which the page counts against
TITLE_MAX, DESCRIPTION_MAX, TAGS_MAX = 100, 5000, 500
HEADS = (("titles", "TITLES"), ("description", "DESCRIPTION"), ("chapters", "CHAPTERS"), ("tags", "TAGS"),
         ("thumbnail", "THUMBNAIL TEXT"), ("pinned", "PINNED COMMENT"), ("shorts", "SHORTS"))
LISTS = ("titles", "tags", "thumbnail", "shorts")
_HEAD_RE = re.compile(r"^\s*(?:#{1,4}\s*|\*\*)?(" + "|".join(re.escape(h) for _, h in HEADS) + r")(?:\*\*)?\s*:?\s*(?:\*\*)?\s*(.*)$",
                      re.I)
BRIEF = """Draft the YouTube package for the episode "{episode}".

You are writing for the owner of a maker channel. Below is what the studio knows about the episode: the topic, the
plan, where the chapters start in the rough cut, and what was said on camera. Take every fact about the episode
from that and from nothing else.{web} Do not invent specs, prices, names or links; where a fact is missing write
[check]. Plain, concrete language; no clickbait the video does not keep.{notes}

Answer with exactly these seven headings, each on its own line, and nothing before the first:
TITLES:
(five titles, one per line, each under {title_max} characters)
DESCRIPTION:
(two short paragraphs, then what is covered as a list)
CHAPTERS:
(one per line as MM:SS Title, the first at 00:00, taken from the chapter starts given)
TAGS:
(15 to 20 search terms on one line, separated by commas)
THUMBNAIL TEXT:
(three options of at most four words, one per line)
PINNED COMMENT:
(one short comment that asks viewers a question)
SHORTS:
(three moments worth a Short, one per line, each with what is said)

--- material ---
{material}"""
WEB_LINE = (" You may search the internet to see how videos on this subject are titled and which words people "
            "search for, and use that for the titles and the tags only.")
# What the drafting agent may be given. Above read the job passes the dispatcher's gate like any other.
ACCESS = (("read", "Look and search", "Reads the material and searches the internet. Changes nothing."),
          ("workroom", "Workroom", "Also writes files and runs commands in a room of its own, sealed from the PC."),
          ("machine", "This PC", "Full control of this PC, shell commands included. You approve it first, until a "
                                 "rule of yours does."))
# What the standing approvals know the drafting job by: its brief differs with every episode, its function does not.
DRAFT_FUNC = {"key": "video.draft", "label": "Video workflow: the drafting agent"}

_lock = threading.RLock()
_bases = {}                   # id(cfg) -> what config.json itself says, so "auto" can hand a choice back to it
_picks = {"at": 0.0, "val": None, "busy": False}


def _dir():
    return config.DATA / "crew"


def _saved():
    s = index._read_json(_dir() / "settings.json", {})
    return s if isinstance(s, dict) else {}


def _count(v):
    """A whole number of jobs, or None."""
    return v if isinstance(v, int) and not isinstance(v, bool) else None


# ---------------------------------------------------------------- limits and model choices
def apply(cfg):
    """Lay the owner's saved choices over config.json's in the running configuration. The dispatcher, the capacity
    probe and the model picker all read that configuration, so nothing else needs telling."""
    with _lock:
        d = cfg.setdefault("dispatch", {})
        base = _bases.setdefault(id(cfg), {
            "limits": dict(d["limits"]) if isinstance(d.get("limits"), dict) else {},
            "model_pick": d.get("model_pick"),
            "model_for": dict(d["model_for"]) if isinstance(d.get("model_for"), dict) else {}})
        saved = _saved()
        mine = {k: v for k, v in (saved.get("limits") or {}).items() if k in LIMIT_KEYS and _count(v)}
        d["limits"] = {**base["limits"], **mine}
        d["limits_by"] = {k: BY_PAGE for k in mine}
        if saved.get("model_pick") in ("auto", "fixed"):
            d["model_pick"] = saved["model_pick"]
        elif base["model_pick"] is None:
            d.pop("model_pick", None)
        else:
            d["model_pick"] = base["model_pick"]
        pins = {k: v for k, v in (saved.get("model_for") or {}).items()
                if k in modelpick.KINDS and isinstance(v, str) and v}
        d["model_for"] = {**base["model_for"], **pins}
        return {"limits": mine, "model_for": pins, "base": base}


def _route(ctx):
    return ctx.get("route") or (None if ctx.get("remote") else "local")


def _may_change(ctx):
    if _route(ctx) not in remote.MACHINE_ROUTES:
        raise Refused("Limits and models are changed at the PC or over Tailscale, not over this route.", 403)


def set_limits(app, body, ctx):
    _may_change(ctx)
    d = dispatch.get(app.cfg)
    cap_view = d.capacity_view()
    parallel = max(1, int(cap_view["ollama"]["parallel"] or 1))
    ceil = capacity.max_limits_ceiling(app.cfg)
    with _lock:
        saved = _saved()
        mine = {k: v for k, v in (saved.get("limits") or {}).items() if k in LIMIT_KEYS and _count(v)}
        changed = {}
        for key in LIMIT_KEYS:
            if key not in body:
                continue
            want = body[key]
            if want in ("auto", None, ""):
                if key in mine:
                    changed[key] = {"from": mine.pop(key), "to": "auto"}
                continue
            n, top = _count(want), (ceil["local"] if key == "local" else ceil["total"])
            if n is None or n < 1:
                raise Refused(f"the {key} limit is a whole number of jobs, or auto")
            if n > top:
                raise Refused(f"Ollama answers {parallel} request(s) at a time for one model, so more local jobs than "
                              f"{top} would only wait inside it. Switch on Max-Agent Flow or raise OLLAMA_NUM_PARALLEL at the PC."
                              if key == "local" else f"the {key} limit is at most {top} jobs")
            if mine.get(key) != n:
                changed[key] = {"from": mine.get(key, "auto"), "to": n}
                mine[key] = n
        if changed:
            saved["limits"] = mine
            index._write_json(_dir() / "settings.json", saved)
            apply(app.cfg)
            audit.log("crew.limits.changed", actor=ctx.get("actor", "local"), changed=changed, route=_route(ctx))
    if changed:
        d._pump()               # a raised limit starts whoever was waiting for it
    return overview(app, ctx)


def set_models(app, body, ctx):
    """{"mode": "auto" | "fixed"} and/or {"kind": ..., "model": name or null}."""
    _may_change(ctx)
    d = dispatch.get(app.cfg)
    with _lock:
        saved, changed = _saved(), {}
        if "mode" in body:
            if body["mode"] not in ("auto", "fixed"):
                raise Refused("mode is auto or fixed")
            if saved.get("model_pick") != body["mode"]:
                changed["model_pick"] = {"from": saved.get("model_pick") or "config.json's", "to": body["mode"]}
                saved["model_pick"] = body["mode"]
        if "kind" in body:
            kind, model = body["kind"], body.get("model")
            if kind not in modelpick.KINDS:
                raise Refused("kind is one of " + ", ".join(modelpick.KINDS))
            pins = {k: v for k, v in (saved.get("model_for") or {}).items() if k in modelpick.KINDS}
            if model in (None, "", "auto"):
                if kind in pins:
                    changed[kind] = {"from": pins.pop(kind), "to": "auto"}
            else:
                installed = d.availability()["local"].get("models") or []
                if not isinstance(model, str) or model not in installed:
                    raise Refused("that model is not installed in Ollama")
                if pins.get(kind) != model:
                    changed[kind] = {"from": pins.get(kind, "auto"), "to": model}
                    pins[kind] = model
            saved["model_for"] = pins
        if changed:
            index._write_json(_dir() / "settings.json", saved)
            apply(app.cfg)
            _picks.update(at=0.0)
            audit.log("crew.models.changed", actor=ctx.get("actor", "local"), changed=changed, route=_route(ctx))
    return models(app, ctx)


def _pick_view(d, wait=False):
    """Which model each kind of job gets. Working it out asks Ollama what is loaded, so the overview is given the
    last answer and a new one is fetched behind it; the Models view waits for it."""
    def work():
        try:
            val = d.picks()
        except Exception as e:      # Ollama went away mid-question: say so, the page still draws
            val = {"error": f"{e.__class__.__name__}: {e}"}
        _picks.update(at=time.time(), val=val, busy=False)
        return val

    if wait:
        return work()
    with _lock:
        stale = time.time() - _picks["at"] > 20 and not _picks["busy"]
        if stale:
            _picks["busy"] = True
    if stale:
        threading.Thread(target=work, daemon=True, name="crew-picks").start()
    return _picks["val"]


def set_internet(app, body, ctx):
    """Switch the internet on or off for agents. Like the control level it is one of the dispatcher's own settings,
    so it is changed on the PC's own page and nowhere else."""
    if _route(ctx) != "local" or ctx.get("remote"):
        raise Refused("the internet is switched on and off at the PC", 403)
    if not isinstance(body.get("on"), bool):
        raise Refused("say on: true or on: false")
    dispatch.get(app.cfg).set_settings({"web": body["on"]}, ctx)
    return overview(app, ctx)


def _rules(d, ctx):
    """The standing approvals, with what this route may do to them."""
    route = _route(ctx)
    return {**d.rules_view(), "can_change": route == "local" and not ctx.get("remote")}


def set_rules(app, body, ctx):
    """{"mode": "off" | "offer" | "auto"} and/or {"after": n}: how rules are made, changed at the PC only like the
    control level. {"key": ..., "action": "on" | "pause" | "remove" | "forget"}: one rule or one line of the record;
    switching a rule on is for the PC, the rest only ever asks the owner more."""
    d = dispatch.get(app.cfg)
    if "mode" in body or "after" in body:
        if _route(ctx) != "local" or ctx.get("remote"):
            raise Refused("how rules are made is set at the PC", 403)
        d.set_settings({**({"rules": body["mode"]} if "mode" in body else {}),
                        **({"rule_after": body["after"]} if "after" in body else {})}, ctx)
    if "key" in body:
        d.rule_change(body, {**ctx, "route": _route(ctx)})
    return _rules(d, ctx)


def _job(d, task, waiting):
    plan, grant = task.get("plan") or {}, task.get("grant") or {}
    return {"id": task["id"], "text": dispatch._one_line(task["text"], 200), "state": task["state"],
            "status": task["status"], "actor": task["actor"], "created": task.get("created"),
            "started": task.get("started"), "ended": task.get("ended"), "updated": task.get("updated"),
            "executor": plan.get("executor"), "model": plan.get("model"),
            "scope": grant.get("scope") or plan.get("scope"), "target": grant.get("target") or plan.get("target"),
            "kind": plan.get("task_kind") or plan.get("kind"), "slot": d._slot(task) if plan else None,
            "waiting": task["id"] in waiting}


def overview(app, ctx):
    d = dispatch.get(app.cfg)
    cap = d.capacity_view()
    mine = apply(app.cfg)["limits"]
    ceil = capacity.max_limits_ceiling(app.cfg)
    with d.lock:
        waiting = set(d.pending)
        rows = [_job(d, d.tasks[i], waiting) for i in d.order[-300:] if i in d.tasks]
    live = [r for r in rows if r["state"] not in ENDED]
    recent = [r for r in rows if r["state"] in ENDED][-15:][::-1]
    limits = {k: {"value": cap["limits"][k], "auto": not str(cap["why"].get(k, "")).startswith("set "),
                  "mine": k in mine, "why": cap["why"].get(k, ""),
                  "max": ceil["local"] if k == "local" else ceil["total"],
                  "active": int(cap["active"].get(k, 0)) if k != "total" else
                  sum(int(n) for kk, n in cap["active"].items() if kk in capacity.KINDS)} for k in LIMIT_KEYS}
    route = _route(ctx)
    return {"route": route, "can_change": route in remote.MACHINE_ROUTES, "limits": limits,
            "waiting": cap["waiting"], "manager_jobs": int(cap["active"].get("manager", 0)),
            "machine": {"threads": cap["threads"], "memory": cap["memory"], "card": cap["card"], "vram": cap["vram"],
                        "ollama": cap["ollama"], "flow": cap.get("flow"), "lines": cap["lines"]},
            "ram_cache": ram_cache.status(app.cfg, include_models=False),
            "model_scout": model_scout.status(app.cfg),
            "jobs": live[::-1], "recent": recent, "picks": _pick_view(d),
            "control": {"level": d.settings["level"], "pc_control": d._pc(), "web": d._web(),
                        "web_can_change": route == "local"},
            "rules": _rules(d, ctx),
            "video": {"studio": bool(studio.state(app).get("online")), "flows": _video.live()},
            "assign": assign.live(), "schedules": schedule.live(), "services_down": services.down(),
            "asks": len(programs.waiting()), "desktop_held": desktop.held()}


def models(app, ctx):
    d = dispatch.get(app.cfg)
    av = d.availability()["local"]
    got = apply(app.cfg)
    s = hub._load()
    route = _route(ctx)
    cfg_d = app.cfg.get("dispatch") or {}
    return {"route": route, "can_change": route in remote.MACHINE_ROUTES, "kinds": list(modelpick.KINDS),
            "picks": _pick_view(d, wait=True), "mode": cfg_d.get("model_pick") or "auto",
            "pins": {k: {"model": v, "mine": k in got["model_for"]} for k, v in (cfg_d.get("model_for") or {}).items()},
            "installed": [{"name": m["name"], "size": m["size"], "params": m.get("params"), "caps": m.get("caps") or []}
                          for m in av.get("info") or []],
            "local": {"available": bool(av.get("available")), "why": av.get("why") or ""},
            "ram_cache": ram_cache.status(app.cfg, include_models=True),
            "model_scout": model_scout.status(app.cfg),
            "hub": {"auto": bool(hub._opt(app.cfg, "hub_auto")), "hours": hub._opt(app.cfg, "hub_hours"),
                    "looked": {k: {"at": v.get("at"), "error": v.get("error"), "items": v.get("items") or []}
                               for k, v in s["looked"].items() if isinstance(v, dict)},
                    "offered": s["offered"], "declined": sorted(s["declined"])},
            "pc_control": d._pc()}


def manage_ram_cache(app, body, ctx):
    """Configure or operate the 3-Tier (D:\\ -> Hot CPU RAM -> GPU VRAM) cache & Max-Agent Dispatcher Flow."""
    _may_change(ctx)
    body = body if isinstance(body, dict) else {}
    d = dispatch.get(app.cfg)
    action = str(body.get("action") or "").strip().lower()
    result_meta = {}

    patch = {}
    for k in ("enabled", "max_agent_flow", "auto_pin", "vram_handoff"):
        if k in body:
            if not isinstance(body[k], bool):
                raise Refused(f"{k} must be true or false")
            patch[k] = body[k]
    if "budget_gb" in body:
        try:
            patch["budget_gb"] = float(body["budget_gb"])
        except (TypeError, ValueError):
            raise Refused("budget_gb must be a number of gigabytes")

    if patch:
        updated = ram_cache.save_settings(app.cfg, patch)
        audit.log("crew.ram_cache.settings", actor=ctx.get("actor", "local"), patch=patch, route=_route(ctx))
        if patch.get("enabled") is False:
            ram_cache.unpin_all()
        elif patch.get("enabled") is True and updated.get("auto_pin"):
            threading.Thread(target=ram_cache.auto_warm_roster, args=(app.cfg,), daemon=True).start()
        if "max_agent_flow" in patch:
            d._pump()

    try:
        if action == "pin":
            result_meta["op"] = ram_cache.pin_model(app.cfg, str(body.get("model") or ""), auto=False, persist=True)
        elif action == "unpin":
            result_meta["op"] = ram_cache.unpin_model(app.cfg, str(body.get("model") or ""), persist=True)
        elif action == "unpin_all":
            result_meta["op"] = {"unpinned": ram_cache.unpin_all()}
        elif action == "warm_auto":
            if not ram_cache.load_settings(app.cfg).get("enabled"):
                ram_cache.save_settings(app.cfg, {"enabled": True})
            result_meta["op"] = ram_cache.auto_warm_roster(app.cfg)
        elif action == "load_vram":
            result_meta["op"] = ram_cache.load_into_vram(app.cfg, str(body.get("model") or ""))
        elif action == "evict_vram":
            result_meta["op"] = ram_cache.evict_vram_keep_ram(app.cfg, str(body.get("model") or ""))
        elif action:
            raise Refused(f"unknown ram_cache action '{action}'")
    except (ValueError, RuntimeError) as e:
        raise Refused(str(e))

    return {**ram_cache.status(app.cfg, include_models=True), **result_meta, "flow": d.capacity_view().get("flow")}


def manage_model_scout(app, body, ctx):
    """Configure or run the Coding & Groundbreaking Research Model Scout, Web Review Harvester & Auto-Puller."""
    _may_change(ctx)
    body = body if isinstance(body, dict) else {}
    d = dispatch.get(app.cfg)
    action = str(body.get("action") or "").strip().lower()
    extra = {}

    patch = {}
    for k in ("enabled", "auto_pull", "share_with_agents", "web_reviews"):
        if k in body:
            if not isinstance(body[k], bool):
                raise Refused(f"{k} must be true or false")
            patch[k] = body[k]
    if "interval_hours" in body:
        try:
            patch["interval_hours"] = float(body["interval_hours"])
        except (TypeError, ValueError):
            raise Refused("interval_hours must be a number")
    if "min_pareto_gain" in body:
        try:
            patch["min_pareto_gain"] = float(body["min_pareto_gain"])
        except (TypeError, ValueError):
            raise Refused("min_pareto_gain must be a number")
    if patch:
        model_scout.save_settings(app.cfg, patch)
        audit.log("crew.model_scout.settings", actor=ctx.get("actor", "local"), patch=patch, route=_route(ctx))

    if action == "scout_now":
        res = model_scout.scout_and_pull(
            app.cfg,
            dispatcher=d,
            fresh_web=bool(body.get("fresh_web", True)),
            allow_auto_pull=bool(body.get("allow_auto_pull", True)),
        )
        return res
    if action == "research_model":
        m_name = str(body.get("model") or "").strip()
        if not m_name:
            raise Refused("model name is required")
        tr = str(body.get("track") or "coding")
        dos = model_scout.research_model_on_web(app.cfg, m_name, track=tr, allow_web=bool(d._web()))
        with model_scout._lock:
            st_s = model_scout._load_state()
            st_s["dossiers"][dos["key"]] = dos
            model_scout._save_state(st_s)
        extra["dossier"] = dos
    elif action == "pull_candidate":
        repo = str(body.get("repo") or "").strip()
        quant = str(body.get("quant") or "").strip() or None
        tr = str(body.get("track") or "coding")
        hub_kind = "code" if tr == "coding" else "reasoning"
        why = str(body.get("why") or f"Selected from Model Scout ({tr})")
        auto_ok = bool(model_scout.load_settings(app.cfg).get("auto_pull"))
        task = d.submit_pull(
            repo, quant, actor=ctx.get("actor", "local"), route=_route(ctx), why=why, kind=hub_kind, auto_scout=auto_ok
        )
        hub.offered(repo, task["id"])
        extra["task"] = d._view(task)
    elif action:
        raise Refused(f"unknown model_scout action '{action}'")

    return {**model_scout.status(app.cfg), **extra}


# ---------------------------------------------------------------- the studio, asked through its own API
def _studio(app, method, path, body=None, timeout=20):
    """One JSON call to Scrapwired Studio. Raises Refused with what a person should read."""
    base = studio._base(app)
    if not base:
        raise Refused("the studio's address in config.json is not an http address", 500)
    try:
        status, _, raw = studio._fetch(base, path, method, body, timeout=timeout)
    except OSError as e:
        raise Refused(f"Scrapwired Studio is not answering ({dispatch._one_line(e, 120)}). Start it from the Studio "
                      f"tab.", 502)
    try:
        data = json.loads(raw.decode("utf-8", "replace")) if raw else {}
    except ValueError:
        data = {}
    if status >= 400:
        detail = data.get("detail") or data.get("error") if isinstance(data, dict) else None
        raise Refused(f"the studio refused that ({status}): {dispatch._one_line(detail or 'no reason given', 200)}", 502)
    return data


def _episode(name):
    name = str(name or "").strip()
    if not EPISODE_RE.match(name):
        raise Refused("choose an episode")
    return name


def _mmss(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def chapters_from(cut, beats):
    """Where each beat starts in the rough cut, as the studio's own titles job works it out. -> (lines, seconds)"""
    t, rows, last = 0.0, [], object()
    for c in (cut or {}).get("clips") or []:
        try:
            beat, length = c.get("beat"), float(c.get("out") or 0) - float(c.get("in") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
        if beat != last:
            b = beats[beat] if isinstance(beat, int) and 0 <= beat < len(beats) and isinstance(beats[beat], dict) else {}
            rows.append(f"{_mmss(t)} {b.get('title') or 'beat ' + str(beat)}")
            last = beat
        t += max(0.0, length)
    return rows, t


def material(app, episode, limit=MATERIAL_CHARS):
    """What the studio knows about an episode, as text for an agent, within `limit` characters.
    -> (text, {"takes", "transcribed", "clips", "seconds", "metadata"})"""
    q = "?episode=" + quote(episode, safe="")
    eps = _studio(app, "GET", "/api/episodes").get("episodes") or []
    ep = next((e for e in eps if isinstance(e, dict) and e.get("name") == episode), None)
    if ep is None:
        raise Refused("the studio has no episode by that name", 404)
    plan = ep.get("plan") or ep.get("plan_json") or {}
    if isinstance(plan, str):
        try:
            plan = json.loads(plan)
        except ValueError:
            plan = {}
    beats = [b for b in (plan.get("beats") or []) if isinstance(b, dict)] if isinstance(plan, dict) else []
    takes = [t for t in _studio(app, "GET", "/api/takes" + q).get("takes") or [] if isinstance(t, dict)]
    said = [t for t in takes if str(t.get("transcript") or "").strip()]
    cut = _studio(app, "GET", "/api/editor/cut" + q)
    meta = _studio(app, "GET", "/api/editor/metadata" + q)
    chapters, seconds = chapters_from(cut, beats)
    head = [f"Episode: {episode}", f"Topic: {dispatch._one_line(ep.get('topic') or '', 400) or '(none given)'}"]
    if beats:
        head.append("Plan: " + "; ".join(f"{i + 1}. {dispatch._one_line(b.get('title') or '', 80)}"
                                         for i, b in enumerate(beats[:20])))
    if chapters:
        head.append(f"The rough cut is {_mmss(seconds)} long. Chapter starts from the cut:\n" + "\n".join(chapters[:25]))
    else:
        head.append("There is no rough cut yet, so chapter times are not known: write the chapter titles in order "
                    "and put [check] for each time after 00:00.")
    if isinstance(meta, dict) and meta.get("titles"):
        head.append("The studio's own first pass at titles: " + " | ".join(str(t) for t in meta["titles"][:5]))
    text = "\n".join(head)
    room = max(400, limit - len(text) - 40)
    if said:
        each = max(160, room // len(said))
        lines = [f"[{t.get('source') or 'take'} beat {t.get('beat')}] "
                 + dispatch._one_line(t["transcript"], each) for t in said]
        text += "\nWhat was said on camera:\n" + "\n".join(lines)[:room]
    else:
        text += "\nNo take has a transcript yet, so nothing that was said is known."
    return text[:limit], {"takes": len(takes), "transcribed": len(said), "clips": len((cut or {}).get("clips") or []),
                          "seconds": round(seconds), "metadata": bool(isinstance(meta, dict) and meta.get("titles"))}


# ---------------------------------------------------------------- drafts
def _item(line):
    """One entry of a list: without its bullet or number, and without quotes when they wrap the whole of it."""
    line = re.sub(r"^\s*(?:[-*•]|\d{1,2}[.)])\s*", "", line).strip()
    if len(line) > 1 and line[0] == line[-1] == '"':
        line = line[1:-1].strip()
    return line


def parse(text):
    """Read an agent's answer into the draft's fields. Whatever does not sit under a heading is kept as the
    description, so nothing a model wrote is lost to a missing heading."""
    out = {k: [] for k, _ in HEADS}
    names = {h.lower(): k for k, h in HEADS}
    cur, found = "description", False
    for line in str(text or "").replace("\r", "").split("\n"):
        m = _HEAD_RE.match(line)
        if m:
            cur, found, line = names[m.group(1).lower()], True, m.group(2)
            if not line.strip():
                continue
        out[cur].append(line)
    fields = {}
    for key, _ in HEADS:
        if key in LISTS:
            raw = ",".join(out[key]).split(",") if key == "tags" else out[key]
            items = [_item(x) for x in raw]
            fields[key] = [x[:300] for x in items if x][:30 if key == "tags" else 10]
        else:
            fields[key] = "\n".join(out[key]).strip()[:DESCRIPTION_MAX if key == "description" else 3000]
    fields["title"] = fields["titles"][0][:TITLE_MAX] if fields["titles"] else ""
    return fields, found


def _draft_path(episode):
    return _dir() / "drafts" / (hashlib.sha1(episode.encode("utf-8")).hexdigest()[:16] + ".json")


def draft(episode):
    d = index._read_json(_draft_path(episode))
    return d if isinstance(d, dict) and d.get("episode") == episode else None


def drafts():
    out = []
    for p in sorted((_dir() / "drafts").glob("*.json")) if (_dir() / "drafts").is_dir() else []:
        d = index._read_json(p)
        if isinstance(d, dict) and d.get("episode"):
            out.append({"episode": d["episode"], "at": d.get("at"), "edited": d.get("edited"),
                        "title": (d.get("fields") or {}).get("title") or ""})
    return sorted(out, key=lambda r: -(r["edited"] or r["at"] or 0))


def save_draft(body, ctx):
    """The owner's own edits to a draft. Every field is text; nothing here is run or sent anywhere."""
    episode = _episode(body.get("episode"))
    old = draft(episode) or {"episode": episode, "at": time.time(), "task": None, "by": ctx.get("actor", "local"),
                             "fields": {}, "raw": ""}
    given = body.get("fields") if isinstance(body.get("fields"), dict) else {}
    fields = dict(old.get("fields") or {})
    for key, _ in HEADS:
        if key not in given:
            continue
        v = given[key]
        if key in LISTS:
            v = [x.strip() for x in (v if isinstance(v, list) else str(v).split("\n"))] if v is not None else []
            fields[key] = [str(x)[:300] for x in v if isinstance(x, str) and x][:30 if key == "tags" else 10]
        else:
            fields[key] = str(v or "")[:DESCRIPTION_MAX if key == "description" else 3000]
    if "title" in given:
        fields["title"] = str(given["title"] or "")[:TITLE_MAX]
    old.update(fields=fields, edited=time.time(), edited_by=ctx.get("actor", "local"))
    index._write_json(_draft_path(episode), old)
    return old


# ---------------------------------------------------------------- the workflow
class _Video:
    def __init__(self):
        self.lock = threading.Lock()
        self.io = threading.Lock()      # one writer at a time: two threads would share the same temporary file
        self.flows, self.order = {}, []

    def _file(self):
        return _dir() / "workflows.json"

    def load(self):
        """Read what was running before a restart; a workflow cut short by one says so."""
        rows = index._read_json(self._file(), [])
        with self.lock:
            self.flows, self.order = {}, []
            for f in rows if isinstance(rows, list) else []:
                if not isinstance(f, dict) or not f.get("id"):
                    continue
                if f.get("state") == "running":
                    f.update(state="failed", ended=time.time(), error="the manager restarted while this ran")
                    for s in f.get("steps") or []:
                        if s.get("state") == "running":
                            s.update(state="failed", detail="interrupted by a restart; the studio may have finished it")
                self.flows[f["id"]] = f
                self.order.append(f["id"])

    def _save(self):
        with self.io:           # the newest picture is always the last one written
            with self.lock:
                rows = [self.flows[i] for i in self.order[-KEEP_FLOWS:]]
                snap = json.loads(json.dumps(rows))
            try:
                index._write_json(self._file(), snap)
            except OSError as e:
                print(f"crew: could not save the workflows: {e}")

    def live(self):
        with self.lock:
            return [json.loads(json.dumps(self.flows[i])) for i in self.order if self.flows[i]["state"] == "running"]

    def all(self, episode=None):
        with self.lock:
            rows = [self.flows[i] for i in self.order[::-1] if not episode or self.flows[i]["episode"] == episode]
            return json.loads(json.dumps(rows[:8]))

    def start(self, app, body, ctx):
        episode = _episode(body.get("episode"))
        asked = body.get("steps") if isinstance(body.get("steps"), list) else [k for k, _, _ in STEPS]
        steps = [{"key": k, "label": label, "by": who, "state": "waiting", "detail": "", "job": None, "task": None}
                 for k, label, who in STEPS if k in asked]
        if not steps:
            raise Refused("choose at least one step")
        executor = body.get("executor") if body.get("executor") in dispatch.EXECUTORS else None
        notes = dispatch._one_line(body.get("notes") or "", 600)
        d = dispatch.get(app.cfg)
        access = body.get("access") if body.get("access") in [k for k, _, _ in ACCESS] else "read"
        if access == "machine" and any(s["key"] == "draft" for s in steps):
            if d._pc() == "off":
                raise Refused("control of this PC is switched off (Dispatcher, Settings, Control level)", 409)
            if d._via(ctx) not in remote.MACHINE_ROUTES:
                raise Refused("a job that controls this PC is sent at the PC or over Tailscale", 403)
        if not studio.state(app).get("online"):
            raise Refused("Scrapwired Studio is not running, and the takes and what was said in them are there. "
                          "Start it under Agents, Services, or from the Studio tab.", 409)
        eps = _studio(app, "GET", "/api/episodes").get("episodes") or []
        if not any(isinstance(e, dict) and e.get("name") == episode for e in eps):
            raise Refused("the studio has no episode by that name", 404)
        flow = {"id": "w-" + uuid.uuid4().hex[:6], "episode": episode, "state": "running", "steps": steps,
                "by": ctx.get("actor", "local"), "route": dispatch.get(app.cfg)._via(ctx), "started": time.time(),
                "ended": None, "error": None, "stop": False, "notes": notes, "executor": executor, "access": access}
        with self.lock:
            if any(f["state"] == "running" and f["episode"] == episode for f in self.flows.values()):
                raise Refused("a workflow is already running for this episode", 409)
            if sum(1 for f in self.flows.values() if f["state"] == "running") >= 2:
                raise Refused("two workflows are running already; wait for one to finish", 409)
            self.flows[flow["id"]] = flow
            self.order.append(flow["id"])
        audit.log("crew.workflow.started", actor=flow["by"], workflow=flow["id"], episode=episode,
                  steps=[s["key"] for s in steps], route=flow["route"], access=access)
        self._save()
        threading.Thread(target=self._run, args=(app, flow), daemon=True, name="crew-video").start()
        return json.loads(json.dumps(flow))

    def stop(self, app, flow_id, ctx):
        with self.lock:
            flow = self.flows.get(str(flow_id or ""))
            if not flow or flow["state"] != "running":
                raise Refused("that workflow is not running", 409)
            flow["stop"] = True
            task = next((s["task"] for s in flow["steps"] if s["state"] == "running" and s.get("task")), None)
        audit.log("crew.workflow.stop_asked", actor=ctx.get("actor", "local"), workflow=flow["id"])
        if task:
            try:
                dispatch.get(app.cfg).cancel(task, ctx)
            except Refused:
                pass            # it ended by itself in the meantime
        return {"ok": True}

    def _set(self, flow, step=None, **fields):
        with self.lock:
            (step if step is not None else flow).update(fields)
        self._save()

    def _run(self, app, flow, wait=3.0):
        error = None
        try:
            for step in flow["steps"]:
                if flow["stop"]:
                    break
                self._set(flow, step, state="running", started=time.time(), detail="starting")
                try:
                    done = (self._draft_step if step["key"] == "draft" else self._studio_step)(app, flow, step, wait)
                except Refused as e:
                    done, error = None, str(e)
                except Exception as e:      # one workflow must never take the manager's thread down unseen
                    done, error = None, f"{e.__class__.__name__}: {dispatch._one_line(e, 200)}"
                if done is None:
                    if flow["stop"] and not error:
                        self._set(flow, step, state="stopped", ended=time.time(),
                                  detail="stopped here" + ("; the studio finishes the job it had started"
                                                           if step["by"] == "studio" else ""))
                    else:
                        error = error or "it did not finish"
                        self._set(flow, step, state="failed", ended=time.time(), detail=error)
                    break
                self._set(flow, step, state="done", ended=time.time(), detail=done)
        finally:
            state = "failed" if error else "stopped" if flow["stop"] else "done"
            for step in flow["steps"]:
                if step["state"] == "waiting":
                    step["state"] = "skipped"
            self._set(flow, state=state, ended=time.time(), error=error)
            audit.log("crew.workflow.finished", actor=flow["by"], workflow=flow["id"], episode=flow["episode"],
                      state=state, error=error)

    def _studio_step(self, app, flow, step, wait):
        """One of the studio's own jobs: asked for, then watched. -> a line for the page, or None if stopped"""
        body = dict(STEP_BODY.get(step["key"], {}), episode=flow["episode"])
        job = _studio(app, "POST", "/api/editor/" + step["key"], body, timeout=30)
        jid = str(job.get("id") or "")
        if not jid:
            raise Refused("the studio did not say which job it started")
        self._set(flow, step, job=jid, detail="the studio has the job")
        end = time.time() + STEP_TIMEOUT[step["key"]]
        misses = 0
        while time.time() < end:
            if flow["stop"]:
                return None
            time.sleep(wait)
            try:
                j = _studio(app, "GET", "/api/jobs/" + quote(jid, safe=""), timeout=15)
                misses = 0
            except Refused:
                misses += 1
                if misses >= 10:
                    raise Refused("the studio stopped answering while it worked on this")
                continue
            status = j.get("status")
            last = str(j.get("log") or "").strip().splitlines()[-1:] or [""]
            pct = j.get("progress")
            line = dispatch._one_line(last[0], 160)
            if isinstance(pct, (int, float)) and 0 < pct < 1:
                line = f"{round(pct * 100)}% {line}".strip()
            if status == "done":
                return line or "done"
            if status == "error":
                res = j.get("result") or j.get("result_json") or {}
                if isinstance(res, str):
                    try:
                        res = json.loads(res)
                    except ValueError:
                        res = {"error": res}
                raise Refused("the studio could not finish it: " + dispatch._one_line(
                    (res.get("error") if isinstance(res, dict) else None) or line or "no reason given", 300))
            if line and line != step["detail"]:
                self._set(flow, step, detail=line)
        raise Refused("the studio took longer than this step is given")

    def _draft_step(self, app, flow, step, wait):
        """An agent drafts the YouTube package: a dispatcher job sent as it is, at the access chosen for the
        workflow (read unless the owner chose more). Above read it passes the dispatcher's gate like any job, and
        an agent that finds read too small may ask for more (dispatch._more); this step then waits for that job."""
        d = dispatch.get(app.cfg)
        text, facts = material(app, flow["episode"])
        notes = f"\nThe owner adds: {flow['notes']}" if flow.get("notes") else ""
        brief = BRIEF.format(episode=flow["episode"], notes=notes, title_max=TITLE_MAX, material=text,
                             web=WEB_LINE if d._web() else "")
        task = d.submit(brief[:dispatch.MAX_TEXT], actor=flow["by"], executor=flow.get("executor"),
                        scope=flow.get("access") or "read", route=flow["route"], direct=True, func=DRAFT_FUNC)
        self._set(flow, step, task=task["id"], detail="waiting for an agent")
        end = time.time() + STEP_TIMEOUT["draft"]
        first = None            # the job whose agent asked for more access, kept in case the second run is not allowed
        while time.time() < end:
            with d.lock:
                state, status = task["state"], task["status"]
                result = task.get("result") if state == "done" else None
                plan = task.get("plan") or {}
                after = d.tasks.get(task.get("raised_to") or "") if state == "done" and not first else None
            if after:           # its agent said the access was too small: the job filed again is the one to wait for
                first, task = (task, result, plan), after
                self._set(flow, step, task=task["id"], detail="the agent asked for more access")
                continue
            if state == "needs_approval":
                end += min(wait, 1.0)       # waiting for the owner does not spend the step's time
            if state in ENDED and state != "done" and first and not flow["stop"]:
                if not parse(first[1])[1]:      # the first run wrote no draft: an earlier draft is left as it is
                    raise Refused("the agent asked for more access to finish, and that job did not run ("
                                  + dispatch._one_line(status, 160) + ")")
                task, result, plan = first      # not allowed, or it failed: what the first run wrote still stands
                state = "done"
            if state == "done":
                fields, found = parse(result)
                rec = {"episode": flow["episode"], "at": time.time(), "task": task["id"], "by": flow["by"],
                       "agent": f"{plan.get('executor')} {plan.get('model')}", "facts": facts, "fields": fields,
                       "raw": str(result or "")[:20000], "headings": found, "edited": None}
                index._write_json(_draft_path(flow["episode"]), rec)
                return ("the draft is ready" if found else
                        "the agent answered without the headings: its whole answer is in the description")
            if state in ENDED:
                if flow["stop"]:
                    return None
                raise Refused(dispatch._one_line(status, 300))
            if flow["stop"]:
                return None
            line = dispatch._one_line(status, 160)
            if line != step["detail"]:
                self._set(flow, step, detail=line)
            time.sleep(min(wait, 1.0))
        try:
            d.cancel(task["id"], {"actor": "dispatcher"})
        except Refused:
            pass
        raise Refused("the agent took longer than this step is given")


_video = _Video()


def video(app, params, ctx):
    """Everything the Video view needs for one episode, or the list of episodes when none is named."""
    online = bool(studio.state(app).get("online"))
    out = {"studio": {"online": online, "error": None if online else (studio.state(app).get("error") or "not running")},
           "episodes": [], "current": None, "episode": None, "facts": None, "draft": None, "drafts": drafts(),
           "steps": [{"key": k, "label": label, "by": who} for k, label, who in STEPS],
           "limits": {"title": TITLE_MAX, "description": DESCRIPTION_MAX, "tags": TAGS_MAX}}
    d = dispatch.get(app.cfg)
    here = _route(ctx) in remote.MACHINE_ROUTES
    out["access"] = {"web": d._web(), "pc_control": d._pc(), "choices": [
        {"key": k, "label": label, "text": text,
         "off": ("control of this PC is switched off" if d._pc() == "off" else
                 "" if here else "only at the PC or over Tailscale") if k == "machine" else ""}
        for k, label, text in ACCESS]}
    name = str(params.get("episode") or "").strip()
    if online:
        try:
            got = _studio(app, "GET", "/api/episodes")
            out["episodes"] = [{"name": e.get("name"), "topic": e.get("topic") or "", "status": e.get("status") or ""}
                               for e in got.get("episodes") or [] if isinstance(e, dict) and e.get("name")]
            out["current"] = got.get("current")
        except Refused as e:
            out["studio"] = {"online": False, "error": str(e)}
    name = name or out["current"] or (out["episodes"][0]["name"] if out["episodes"] else "")
    if name and EPISODE_RE.match(name):
        out["episode"] = name
        out["draft"] = draft(name)
        if out["studio"]["online"] and any(e["name"] == name for e in out["episodes"]):
            try:
                out["facts"] = material(app, name)[1]
            except Refused as e:
                out["studio"]["error"] = str(e)
    out["flows"] = _video.all(out["episode"])
    return out


# ---------------------------------------------------------------- the extension's hooks
def _wrap(fn):
    def handler(app, p, ctx):
        try:
            return fn(app, p, ctx)
        except Refused as e:
            return e.status, {"error": str(e), **({"route": _route(ctx)} if e.status == 403 else {})}
    return handler


def routes(app):
    return {
        ("GET", "/api/crew"): _wrap(lambda app, p, ctx: overview(app, ctx)),
        ("GET", "/api/crew/models"): _wrap(lambda app, p, ctx: models(app, ctx)),
        ("GET", "/api/crew/ram-cache"): _wrap(lambda app, p, ctx: ram_cache.status(app.cfg, include_models=True)),
        ("POST", "/api/crew/ram-cache"): _wrap(manage_ram_cache),
        ("GET", "/api/crew/model-scout"): _wrap(lambda app, p, ctx: model_scout.status(app.cfg)),
        ("POST", "/api/crew/model-scout"): _wrap(manage_model_scout),
        ("POST", "/api/crew/limits"): _wrap(set_limits),
        ("POST", "/api/crew/models"): _wrap(set_models),
        ("POST", "/api/crew/internet"): _wrap(set_internet),
        ("POST", "/api/crew/rules"): _wrap(set_rules),
        ("GET", "/api/crew/video"): _wrap(video),
        ("POST", "/api/crew/video/run"): _wrap(lambda app, p, ctx: _video.start(app, p, ctx)),
        ("POST", "/api/crew/video/stop"): _wrap(lambda app, p, ctx: _video.stop(app, p.get("id"), ctx)),
        ("POST", "/api/crew/video/draft"): _wrap(lambda app, p, ctx: save_draft(p, ctx)),
        **assign.routes(_wrap),
        **practice.routes(_wrap),
        **harness.routes(_wrap),
        **desk.routes(_wrap),
        **programs.routes(_wrap),
        **desktop.routes(_wrap),
        **schedule.routes(_wrap),
        **social.routes(_wrap),
        **services.routes(_wrap),
    }


def state(app):
    """Counts only: what the tab's badge shows. (And the bare ids of the program requests that wait, so that the
    phone can alert once for each; which program and why is read under Agents, Desk, not here.)"""
    d = dispatch.get(app.cfg)
    with d.lock:
        running = sum(int(n) for k, n in d.active.items() if k in capacity.KINDS)
        waiting = len(d.pending)
    return {"running": running, "waiting": waiting, "workflows": len(_video.live()),
            "assignments": len(assign.live()), "practice": practice.live(), "harness": harness.live(),
            "notes_offered": harness.waiting(),
            "schedules": schedule.live(), "services_down": len(services.down()),
            "asks": [a["id"] for a in programs.waiting()], "desktop_held": desktop.held()}


def start(app):
    apply(app.cfg)
    _video.load()
    _video._save()
    assign.start(app)
    practice.start(app)
    harness.start(app)
    desk.start(app)
    programs.start_up(app)
    desktop.start_up(app)
    elevate.get(app.cfg).kinds[desktop.KIND] = desktop.grant_kind()     # a fingerprint can grant the desktop
    schedule.start(app)
    social.start(app)
    services.start(app)
