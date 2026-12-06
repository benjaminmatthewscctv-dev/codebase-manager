"""deckroute.py - a request that is for the cyberdeck goes to the cyberdeck's own dispatcher.

The owner's rule (2026-11-28): whatever they ask for - at this PC, from the phone app, on the dashboard - is routed to
the place it belongs. "I need the cyberdeck to browse the internet for ways to enhance the map" belongs on the deck: its
dispatcher (AI-Cyberdeck/pi/deckdispatch/deckdispatch.py on the Pi, reached over Tailscale) has full control there, so
it carries the request out and this PC only follows along. Nothing on this PC changes, so the hand-over needs no
approval here; but, like any job that controls a real machine, it is taken only at the PC or over Tailscale.

What this PC adds to the hand-over is the model: the kind of job as this Dispatcher sees it, the local model it would
pick for that kind right now, and its picks for the other kinds - the deck uses them while it can reach this PC's
models ("online"), and its own small model when it cannot.

Settings: {"deck": {"url": "http://100.x.y.z:8145", "enabled": true}} in config.json, and the deck's token (the
contents of ~/.config/deckdispatch/token on the Pi) in data/dispatch/deck.json as {"url": ..., "token": ...}. The
token never goes in config.json, which is in the repository. Standard library only.
"""
import json
import re
import time
import urllib.error
import urllib.request

from . import config, modelpick

_NOUN = r"(?:cyber\s?deck|deck\s?hub|deck)"
# The deck is being addressed or named as the place - not merely mentioned, the way a code job in the AI-Cyberdeck
# project mentions it ("fix the test in the AI-Cyberdeck project" stays here).
WANTS_RE = re.compile(
    rf"\b(?:need|want|tell|ask|get)\s+(?:the|my)\s+{_NOUN}\s+to\b"
    rf"|\b(?:have|make|let)\s+(?:the|my)\s+{_NOUN}\s+\w+"
    rf"|\b(?:on|from|through|via|using|with)\s+(?:the|my)\s+{_NOUN}\b"
    rf"|^\s*(?:hey\s+|ok\s+)?{_NOUN}\s*[,:]"
    rf"|\b(?:the|my)\s+{_NOUN}\s+(?:should|needs?\s+to|must|can\s+you|could)\b"
    r"|\b(?:send|text|message)\b[^.]{0,80}\b(?:lora|decklink)\b|\b(?:lora|decklink)\b[^.]{0,80}\b(?:send|text|message)\b",
    re.I)
_HERE_RE = re.compile(r"\b(?:on|at)\s+(?:this|the|my)\s+(?:home\s+)?(?:pc|computer|workstation)\b|\bworkroom\b|\bAI-Cyberdeck\b", re.I)
POLL_S = 1.5
LOST_AFTER = 40             # polls that may fail in a row (about a minute) before the deck counts as lost
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # tailnet/local: never via a web proxy


def settings(cfg):
    """-> {"url", "token", "enabled"}: config.json's "deck", with data/dispatch/deck.json laid over it"""
    out = {"url": "", "token": "", "enabled": True}
    out.update({k: v for k, v in (cfg.get("deck") or {}).items() if k in out})
    try:
        with open(config.DATA / "dispatch" / "deck.json", encoding="utf-8") as f:
            out.update({k: v for k, v in (json.load(f) or {}).items() if k in out})
    except (OSError, ValueError):
        pass
    out["url"] = str(out["url"] or "").rstrip("/")
    return out


def ready(cfg):
    s = settings(cfg)
    return bool(s["enabled"] and s["url"] and s["token"])


def wants(text, cfg):
    """True when the request is for the cyberdeck and there is a deck to hand it to"""
    text = str(text or "")
    return bool(WANTS_RE.search(text)) and not _HERE_RE.search(text) and ready(cfg)


def _call(s, path, body=None, timeout=20):
    req = urllib.request.Request(s["url"] + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Deck-Token": s["token"]})
    with _OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def plan(d, task, router):
    """The plan for a hand-over. Read scope: this PC changes nothing. Raises when the request came over a route that
    may not control a machine."""
    from . import dispatch as dp
    refusal = d._machine_refusal(task)
    if refusal:
        raise RuntimeError(refusal.replace("controls this PC", "controls the cyberdeck"))
    kind = modelpick.kind_of(task["text"], "machine")
    try:
        model = str(d._pick_local(kind, need_tools=True).get("model") or "")
    except Exception:
        model = ""
    return {"kind": "deck", "summary": "Hand to the cyberdeck: " + dp._one_line(task["text"], 120), "project": None,
            "cwd": dp._drive(d.cfg["roots"][0])[1], "executor": "manager", "model": "deck", "scope": "read",
            "target": "the cyberdeck",
            "reason": "This is for the cyberdeck. Its own dispatcher carries it out there, under the deck's rules; "
                      "nothing on this PC changes.",
            "prompt": task["text"], "router": router, "deck": {"job": kind, "model": model},
            "_body": task["text"], "_leads": [], "_local_note": None}


def run(d, task, plan_):
    """Send the request to the deck's dispatcher and follow it to its end, line by line."""
    from . import audit
    from . import dispatch as dp
    s = settings(d.cfg)
    if not d._update(task, "running", "Running: handing this to the cyberdeck's dispatcher", started=time.time()):
        return
    try:
        picks = {k: v.get("model") for k, v in d.picks().items() if isinstance(v, dict) and v.get("model")}
    except Exception:
        picks = {}
    body = {"text": task["text"], "source": "voice" if task.get("source") == "voice" else "text",
            "actor": "pc:" + str(task.get("actor") or "local")[:30], "kind": plan_["deck"]["job"],
            "model": plan_["deck"]["model"], "home_models": picks, "home_default": dp._opt(d.cfg, "local_model")}
    t0 = time.time()
    try:
        there = _call(s, "/api/dispatch", body)
        rid = there["id"]
    except Exception as e:
        audit.log("deck.handover", task["id"], state="failed", error=dp._one_line(e, 200))
        return d._fail(task, "the cyberdeck's dispatcher did not take it "
                             f"({e.__class__.__name__}: {dp._one_line(e, 140)}). Is the deck on, and on Tailscale?")
    audit.log("deck.handover", task["id"], state="sent", deck_task=rid, kind=body["kind"], model=body["model"])
    last_t, misses, asked = 0.0, 0, False
    while True:
        with d.lock:
            if task["state"] != "running":          # cancelled here: stop it there too
                try:
                    _call(s, "/api/dispatch/cancel", {"id": rid}, timeout=8)
                except Exception:
                    pass
                return
        time.sleep(POLL_S)
        try:
            there = _call(s, "/api/dispatch/task?id=" + rid, timeout=12)
            misses = 0
        except Exception as e:
            misses += 1
            if misses > LOST_AFTER:
                audit.log("deck.handover", task["id"], state="lost", deck_task=rid)
                return d._fail(task, f"lost the cyberdeck while it was working ({dp._one_line(e, 140)}). The job may "
                                     f"still be running there as {rid}")
            continue
        for e in there.get("events") or []:
            if float(e.get("t") or 0) > last_t:
                last_t = float(e["t"])
                if e.get("kind") != "result":       # tool output stays on the deck: it can be long, and it is not ours
                    d._event(task, "agent", "Deck: " + str(e.get("text") or ""), status=e.get("kind") in ("status", "tool"))
        state = there.get("state")
        if state == "needs_approval" and not asked:
            asked = True
            d._event(task, "status", "Deck: waiting for you to approve this on the deck's display", status=True)
        if state != "needs_approval":
            asked = False
        if state == "done":
            result = str(there.get("result") or "Done.")
            brain = "the home PC's model" if there.get("brain") == "home" else "its own on-deck model"
            audit.log("deck.handover", task["id"], state="done", deck_task=rid, brain=there.get("brain"),
                      model=there.get("model"), seconds=round(time.time() - t0, 1))
            fields = {"result": result, "turns": None, "cost_usd": 0.0}
            fields.update(d._spoken(task, result))
            fields["ended"] = time.time()
            d._update(task, "done", f"Done on the cyberdeck (with {brain})", "done", **fields)
            return
        if state in ("failed", "cancelled", "denied"):
            audit.log("deck.handover", task["id"], state=state, deck_task=rid, error=there.get("error"))
            return d._fail(task, "on the cyberdeck: " + str(there.get("error") or state))
