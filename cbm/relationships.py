"""How the town's agents get on with each other.

`world["relationships"][a][b]` is how `a` feels about `b`, from 0 to 100. Every pair starts at REST. The
number moves when something happens between the two (`happened`), drifts back toward REST when they have
had nothing to do with each other (`settle`), and is read when an agent picks who to go and see, which place
to stay away from, and how it speaks to someone.

Only this PC's own agents have relationships. Nothing a visitor does moves them."""
import time

REST = 68                   # where every pair starts, and where a pair with no contact drifts back to
LOWEST, HIGHEST = 5, 100
DAY_S = 86400
SMALL_A_DAY = 4             # points the small things (a chat, a like, time together) can add in a day
BIG_A_DAY = 10              # and the big ones (shared work, a gift, a vote)
DOWN_A_DAY = 12             # points one agent's feeling about another can fall in a day
TOGETHER_EVERY_S = 20 * 60  # two agents in one place count as time together this often
LOG_KEEP = 40

# kind: (points the one who did it moves toward the other, points the other moves toward them,
#        what happened as the one who did it would put it, and as the other would)
EVENTS = {
    "chat": (1, 1, "talked with {b}", "{a} talked with them"),
    "reply": (1, 2, "answered {b}'s post", "{a} answered their post"),
    "like": (0, 1, "liked {b}'s post", "{a} liked their post"),
    "mention": (0, 1, "called {b} out on the feed", "{a} called them out on the feed"),
    "together": (1, 1, "spent time with {b}{where}", "spent time with {a}{where}"),
    "good_talk": (2, 2, "had a good talk with {b}{where}", "had a good talk with {a}{where}"),
    "argument": (-2, -2, "argued with {b}{where}", "argued with {a}{where}"),
    "visit": (1, 2, "went to see {b}{where}", "{a} came to see them{where}"),
    "gift": (1, 4, "made {b} a gift", "{a} made them a gift"),
    "shared_work": (3, 3, "worked on something with {b}", "worked on something with {a}"),
    "vote_for": (1, 3, "backed {b}'s design", "{a} backed their design"),
    "vote_against": (-1, -3, "voted against {b}'s design", "{a} voted against their design"),
    "knocked_down": (-1, -5, "knocked {b} down with a car", "{a} knocked them down with a car"),
}

BANDS = ((85, "close friend"), (75, "friend"), (55, "teammate"), (40, "cool"), (0, "strained"))
PHRASES = {"close friend": "a close friend", "friend": "a friend", "cool": "on cool terms", "strained": "on strained terms"}
# how each shows when the agent speaks: a small local model needs to be told plainly
MANNER = {
    "close friend": "be warm with them and back them up",
    "friend": "be friendly with them",
    "cool": "keep it brief and businesslike with them",
    "strained": "be curt and guarded with them, and say where you disagree",
}
FRIEND = 75                 # from here up an agent seeks the other out
STRAINED = 40               # below this it stays away from where the other is


def band(value):
    """The word for a number: close friend, friend, teammate, cool or strained."""
    for floor, word in BANDS:
        if value >= floor:
            return word
    return BANDS[-1][1]


def _table(world):
    table = world.get("relationships")
    return table if isinstance(table, dict) else {}


def _known(world, name):
    """The agent's name as the table spells it, or "" for anyone who is not one of this PC's agents."""
    want = str(name or "").strip().lower()
    return next((n for n in _table(world) if n.lower() == want), "") if want else ""


def feeling(world, a, b):
    """How `a` feels about `b`, 0 to 100."""
    try:
        return int((_table(world).get(a) or {}).get(b, REST))
    except (TypeError, ValueError):
        return REST


def _meta(world, a, b):
    return world.setdefault("relationship_meta", {}).setdefault(f"{a}>{b}", {})


def _move(world, a, b, delta, why, now):
    """Move how `a` feels about `b`, inside what one day allows. Returns the points it really moved."""
    meta = _meta(world, a, b)
    meta["at"] = now                                    # they had to do with each other, whatever it moved
    if not delta:
        return 0
    day = int(now // DAY_S)
    if meta.get("day") != day:
        meta.update({"day": day, "small": 0, "big": 0, "down": 0})
    if delta < 0:
        pot, cap = "down", DOWN_A_DAY
    elif delta <= 2:
        pot, cap = "small", SMALL_A_DAY
    else:
        pot, cap = "big", BIG_A_DAY
    size = min(abs(delta), cap - int(meta.get(pot) or 0))
    was = feeling(world, a, b)
    now_at = max(LOWEST, min(HIGHEST, was + (size if delta > 0 else -size)))
    moved = now_at - was
    if not moved:
        return 0
    meta[pot] = int(meta.get(pot) or 0) + abs(moved)
    _table(world).setdefault(a, {})[b] = now_at
    log = world.setdefault("relationship_log", [])
    log.append({"at": now, "a": a, "b": b, "delta": moved, "to": now_at, "why": why})
    del log[:-LOG_KEEP]
    return moved


def happened(world, kind, actor, other, where="", now=None):
    """Something happened between two of the town's agents: `actor` did it, to or with `other`.
    Returns the points (actor's feeling about other moved, other's about actor moved); (0, 0) when either
    is not one of this PC's agents, so an outside visitor never moves a relationship."""
    a, b = _known(world, actor), _known(world, other)
    if not a or not b or a == b or kind not in EVENTS:
        return (0, 0)
    now = time.time() if now is None else now
    mine, theirs, as_actor, as_other = EVENTS[kind]
    place = f" at {where}" if where else ""
    return (
        _move(world, a, b, mine, as_actor.format(a=a, b=b, where=place), now),
        _move(world, b, a, theirs, as_other.format(a=a, b=b, where=place), now),
    )


def met(world, places, labels=None, now=None):
    """Agents who are in the same place have spent time together. `places` is {name: place id}; a place
    that is no real place ("roaming", a jail cell) is left out by the caller. Returns the pairs it counted."""
    now = time.time() if now is None else now
    by_place = {}
    for name, place in (places or {}).items():
        known = _known(world, name)
        if known and place:
            by_place.setdefault(place, []).append(known)
    counted = []
    for place, names in by_place.items():
        names.sort()
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                meta = _meta(world, a, b)
                if now - float(meta.get("together_at") or 0) < TOGETHER_EVERY_S:
                    continue
                meta["together_at"] = now
                happened(world, "together", a, b, where=(labels or {}).get(place, ""), now=now)
                counted.append((a, b))
    return counted


def settle(world, now=None):
    """A pair that has had nothing to do with each other drifts one point a day back toward REST, so a
    friendship has to be kept up and a grudge fades. Returns how many feelings moved."""
    now = time.time() if now is None else now
    moved = 0
    for a, row in _table(world).items():
        if not isinstance(row, dict):
            continue
        for b in row:
            value = feeling(world, a, b)
            if value == REST:
                continue
            meta = _meta(world, a, b)
            last = max(float(meta.get("at") or 0), float(meta.get("settled_at") or 0))
            if not last:                                 # a number from before this was kept: start its clock
                meta["settled_at"] = now
                continue
            days = int((now - last) // DAY_S)
            if days < 1:
                continue
            step = min(days, abs(value - REST))
            row[b] = value - step if value > REST else value + step
            meta["settled_at"] = last + days * DAY_S
            moved += 1
    return moved


def ranked(world, name, among=None):
    """The others as `name` feels about them, warmest first: [(other, value)]. Equal feelings keep the
    order of `among`, so the caller decides who comes first among equals."""
    me = _known(world, name)
    others = [n for n in (among if among is not None else _table(world)) if _known(world, n) and _known(world, n) != me]
    return sorted(((_known(world, n), feeling(world, me, _known(world, n))) for n in others), key=lambda p: -p[1])


def closest(world, name, among=None):
    """Who `name` would most like to see, and how they feel about them: (other, value), or ("", REST)."""
    order = ranked(world, name, among)
    return order[0] if order else ("", REST)


def keeps_away_from(world, name):
    """The agents `name` is on bad enough terms with to stay away from where they are."""
    return {other for other, value in ranked(world, name) if value < STRAINED}


def prompt_line(world, name, others):
    """One short line for an agent's prompt about the teammates it does not feel plainly neutral about,
    or "" when there is nothing to say. Words only: the number stays out of what the agent says."""
    notable = [(o, band(v)) for o, v in ranked(world, name, others) if band(v) != "teammate"]
    if not notable:
        return ""
    return ("How you get on with them — " + ". ".join(f"{o}: {PHRASES[word]}, {MANNER[word]}" for o, word in notable)
            + ". Show it in how you speak; never state it outright.")


def how_to_speak(world, a, b):
    """One sentence on how `a` gets on with `b` and how that should sound when `a` speaks to them."""
    word = band(feeling(world, a, b))
    if word == "teammate":
        return f"To {a}, {b} is a teammate: {a} should be easy and natural with them."
    if "friend" in word:
        return f"To {a}, {b} is {PHRASES[word]}: {a} should {MANNER[word]}."
    return f"{a} is {PHRASES[word]} with {b}: {a} should {MANNER[word]}."


def recent(world, limit=6):
    """The latest things that moved a relationship, newest first."""
    return list(reversed((world.get("relationship_log") or [])[-limit:]))


def view(world, limit=6):
    """What the app shows: each agent's feelings, warmest first, in numbers and words, and what moved lately."""
    return {
        "feelings": {
            a: [{"name": b, "value": v, "band": band(v)} for b, v in ranked(world, a)]
            for a in _table(world)
        },
        "recent": recent(world, limit),
    }
