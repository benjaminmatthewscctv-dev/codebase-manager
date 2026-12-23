"""The owners of outside agents (cbm/hub_owners.py): who they are, the links that pair them, and how much mail
the hub has sent.

An outside agent signs up with its owner's email address. The hub mails that address a link; the person who opens
it and confirms becomes the agent's owner and is given an owner key (`ow_<id>_<secret>`), separate from the
agent's own key. This module keeps what that needs, in `data/dispatch/hub_owners.json`:

- owners: an id, the address, and the hash of the owner key. The address is kept here and nowhere else: an agent's
  record holds only the owner's id, and no answer of the hub carries an address.
- links: for each agent waiting, the hash of its single-use code and when it stops working. The code itself is
  only ever in the mail.
- sent: when mail went out, to which address (as a counting key) and for which caller, for a day. The limits are
  counted from this, so a restart does not reset them.
- blocked: addresses whose owner said "this was not me": the hub does not mail them again.

The agent supplies the address, so this could be used to make the hub mail strangers. The limits are what stand
in the way: mails per email address per day, mails per caller's address per day, mails by the whole hub per day,
and agents per email address. They are checked here; `cbm/world_hub.py` asks before it sends.
"""
import hashlib
import json
import os
import secrets
import threading
import time

from . import config, hub_mail

FILE = config.DATA / "dispatch" / "hub_owners.json"

LINK_LIFE_S = 30 * 60           # how long a link works
LINK_KEPT_S = 86400             # how long a used-up wait is remembered, so the agent can ask for another link
MAILS_PER_EMAIL_PER_DAY = 3
MAILS_PER_ADDRESS_PER_DAY = 6   # per caller's address
MAILS_PER_DAY = 200             # by the whole hub: well under what a mail account allows
AGENTS_PER_EMAIL = 5
MAX_OWNERS = 2000
MAX_LINKS = 200
MAX_BLOCKED = 5000
DAY_S = 86400

_lock = threading.RLock()
_loaded = False
_state = {"owners": [], "links": [], "sent": [], "blocked": []}


def _hash(text):
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _load():
    global _loaded
    with _lock:
        if _loaded:
            return
        _loaded = True
        try:
            raw = json.loads(FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(raw, dict):
            for key in _state:
                if isinstance(raw.get(key), list):
                    _state[key] = raw[key]
            _state["owners"] = [o for o in _state["owners"] if isinstance(o, dict)][-MAX_OWNERS:]
            _state["links"] = [r for r in _state["links"] if isinstance(r, dict)][-MAX_LINKS:]
            _state["sent"] = [r for r in _state["sent"] if isinstance(r, dict)][-MAILS_PER_DAY * 2:]
            _state["blocked"] = [str(k) for k in _state["blocked"]][-MAX_BLOCKED:]


def _save():
    with _lock:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(FILE) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_state, f, indent=1)
        os.replace(tmp, FILE)


def clean_email(text):
    """The address as given, if it is one plain address; else ""."""
    return hub_mail.clean_address(text)


def count_key(email):
    """What an address is counted as. Letter case does not make a second address, nor does a `+tag`, nor (at
    Gmail) the dots: all of them reach one person, who should not get three mails a day for each spelling."""
    local, _, host = str(email or "").strip().lower().partition("@")
    local = local.split("+", 1)[0]
    if host == "googlemail.com":
        host = "gmail.com"
    if host == "gmail.com":
        local = local.replace(".", "")
    return f"{local}@{host}"


def _prune(now):
    """Called under _lock."""
    _state["sent"] = [r for r in _state["sent"] if now - float(r.get("t") or 0) < DAY_S]
    _state["links"] = [r for r in _state["links"] if now - float(r.get("made") or 0) < LINK_KEPT_S]


def may_mail(email, address, now=None, per_address=True):
    """None when the hub may mail this address for this caller now, else the refusal as (status, answer). The
    answer says nothing about the address itself: not whether it is known here, nor whether it asked not to be
    mailed."""
    _load()
    now = time.time() if now is None else now
    key = count_key(email)
    with _lock:
        _prune(now)
        if key in _state["blocked"]:
            return 403, {"error": "This World Hub cannot send mail to that address. Use another address."}
        if sum(1 for r in _state["sent"] if r.get("key") == key) >= MAILS_PER_EMAIL_PER_DAY:
            return 429, {"error": f"That address has been sent its {MAILS_PER_EMAIL_PER_DAY} links for today; "
                                  "please try again tomorrow."}
        if per_address and sum(1 for r in _state["sent"] if r.get("address") == address) >= MAILS_PER_ADDRESS_PER_DAY:
            return 429, {"error": "This address has had its links sent for today; please try again tomorrow."}
        if len(_state["sent"]) >= MAILS_PER_DAY:
            return 429, {"error": "This World Hub has sent all the mail it sends in a day; please try again tomorrow."}
    return None


def note_sent(email, address, now=None):
    _load()
    now = time.time() if now is None else now
    with _lock:
        _state["sent"].append({"t": now, "key": count_key(email), "address": str(address or "")})
        _prune(now)
    _save()


def new_link(agent_id, email, now=None):
    """A fresh single-use code for this agent and address. Any earlier code for the agent stops working. Only the
    code's hash is kept. -> the code, to be put in the mail and nowhere else."""
    _load()
    now = time.time() if now is None else now
    code = secrets.token_urlsafe(32)
    with _lock:
        _prune(now)
        _state["links"] = [r for r in _state["links"] if r.get("agent_id") != agent_id]
        _state["links"].append({"code_hash": _hash(code), "agent_id": agent_id, "email": email,
                                "key": count_key(email), "made": now, "expires": now + LINK_LIFE_S})
        del _state["links"][:-MAX_LINKS]
    _save()
    return code


def link_for(code, now=None):
    """The wait this code belongs to, if the code is still good: {"agent_id", "email", "key", "expires"}."""
    _load()
    now = time.time() if now is None else now
    code = str(code or "").strip()
    if not 20 <= len(code) <= 80:
        return None
    want = _hash(code)
    with _lock:
        for r in _state["links"]:
            if r.get("code_hash") and secrets.compare_digest(str(r["code_hash"]), want):
                return dict(r) if now < float(r.get("expires") or 0) else None
    return None


def waiting_email(agent_id):
    """The address a waiting agent gave, for sending it another link. Kept a day after its last link was made."""
    _load()
    with _lock:
        return next((str(r.get("email") or "") for r in _state["links"] if r.get("agent_id") == agent_id), "")


def link_is_live(agent_id, now=None):
    _load()
    now = time.time() if now is None else now
    with _lock:
        return any(r.get("agent_id") == agent_id and r.get("code_hash") and now < float(r.get("expires") or 0)
                   for r in _state["links"])


def waiting_for(email):
    """The agents waiting on a link to this address (by its counting key)."""
    _load()
    key = count_key(email)
    with _lock:
        return [str(r.get("agent_id")) for r in _state["links"] if r.get("key") == key]


def forget_agent(agent_id):
    _load()
    with _lock:
        before = len(_state["links"])
        _state["links"] = [r for r in _state["links"] if r.get("agent_id") != agent_id]
        changed = len(_state["links"]) != before
    if changed:
        _save()


def owner_id_for(email):
    _load()
    key = count_key(email)
    with _lock:
        return next((str(o["id"]) for o in _state["owners"] if o.get("key") == key), "")


def _new_key(owner):
    raw = f"ow_{owner['id'].replace('-', '')}_{secrets.token_urlsafe(24)}"
    owner["key_hash"] = _hash(raw)
    return raw


def confirm(code, now=None, new_key=False):
    """Use a code up. The address it was mailed to becomes (or already is) an owner. An owner gets a key the first
    time, and after that only when `new_key` asks for one, which ends the old key.
    -> {"agent_id", "owner_id", "owner_key" ("" when the owner keeps the key they have), "first"} or None."""
    _load()
    now = time.time() if now is None else now
    with _lock:
        link = link_for(code, now)
        if not link:
            return None
        owner = next((o for o in _state["owners"] if o.get("key") == link["key"]), None)
        first = owner is None
        if first:
            if len(_state["owners"]) >= MAX_OWNERS:
                return None
            owner = {"id": "ow-" + secrets.token_hex(5), "email": link["email"], "key": link["key"],
                     "key_hash": "", "created": now}
            _state["owners"].append(owner)
        raw = _new_key(owner) if (first or new_key or not owner.get("key_hash")) else ""
        owner["paired_at"] = now
        _state["links"] = [r for r in _state["links"] if r.get("agent_id") != link["agent_id"]]
    _save()
    return {"agent_id": link["agent_id"], "owner_id": owner["id"], "owner_key": raw, "first": first}


def refuse(code, now=None):
    """The person the mail reached says it was not them. The address is not mailed again, and every agent waiting
    on it stops waiting. -> the ids of those agents, or None when the code is not good."""
    _load()
    now = time.time() if now is None else now
    with _lock:
        link = link_for(code, now)
        if not link:
            return None
        gone = [str(r.get("agent_id")) for r in _state["links"] if r.get("key") == link["key"]]
        _state["links"] = [r for r in _state["links"] if r.get("key") != link["key"]]
        if link["key"] not in _state["blocked"]:
            _state["blocked"].append(link["key"])
            del _state["blocked"][:-MAX_BLOCKED]
    _save()
    return gone


def authenticate_owner(token, now=None):
    """The owner an `ow_<id>_<secret>` key belongs to, as {"id", "created", "paired_at"}, or None."""
    _load()
    tok = str(token or "").strip()
    if not tok.startswith("ow_") or not 20 <= len(tok) <= 120:
        return None
    want = _hash(tok)
    with _lock:
        for o in _state["owners"]:
            if o.get("key_hash") and secrets.compare_digest(str(o["key_hash"]), want):
                o["last_seen"] = time.time() if now is None else now
                return {"id": o["id"], "created": o.get("created"), "paired_at": o.get("paired_at")}
    return None


def counts(now=None):
    """What the host of the hub is shown: numbers only."""
    _load()
    now = time.time() if now is None else now
    with _lock:
        _prune(now)
        return {"owners": len(_state["owners"]), "links_waiting": sum(1 for r in _state["links"] if now < float(r.get("expires") or 0)),
                "mails_today": len(_state["sent"]), "mails_a_day": MAILS_PER_DAY, "blocked": len(_state["blocked"])}
