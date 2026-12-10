"""Which local model does a job: the best one installed for that kind of work that fits on the graphics card.

A job has a kind, read from the owner's own words and the scope: quick, general, code, reasoning, vision or
writing (titles, descriptions, scripts and notes for a video: words for people, not for a compiler). Every
installed model gets points for that kind and the highest that fits is used. The points are a rule of thumb, not
a benchmark, and they are meant to be read:
  size        10 x log2(billions of parameters + 1): a bigger model is better, with diminishing returns
  speciality  +18 for a coding model on a code job, +12 for a thinking model on a reasoning job, +10 for a model
              that sees on a vision job
  generation  2 x the version in the name (qwen3.5 -> 7), at most 10: newer of the same line wins a tie
  resident    +6 for the model already loaded (nothing is evicted, nothing has to load); on a quick job it
              simply wins
  preferred   +5 for dispatch.local_model
  derived     -12 for a model built on another one with a Modelfile (a persona for some other program): it
              works, but the plain model it was built on is the better agent
  writing     -8 for a coding model on a writing job: it was trained on programs, not prose
  practice    once a model has done at least PRACTICE_MIN practice jobs of the matching kinds (practice.py), what
              it passed counts too: from -6 (passes nothing) to +8 (passes everything), on a smoothed pass rate so a
              short lucky or unlucky run does not swing it
A quick job turns the size rule round: it wants a mid-sized model that answers at once.

A model that does not fit on the card spills into system RAM and runs several times slower, so it is left out
while anything good enough fits. When nothing does, the one that spills least is used and the plan says so.
The owner can settle a kind outright in config.json: {"dispatch": {"model_for": {"code": "devstral:24b"}}}.
"""
import math
import re

from . import capacity

KINDS = ("quick", "general", "code", "reasoning", "vision", "writing")
FLOOR_B = 7.0       # billions of parameters below which a model is not trusted with tools, when there is a choice
FIT_SLACK = 1.05    # what a model needs is an estimate: within 5% of the room there is counts as fitting
PRACTICE_MIN = 10   # practice jobs of the matching kinds before their results count
PRACTICE_UP, PRACTICE_DOWN = 8.0, 6.0
# The practice kinds (practice.py) that tell about a kind of job here. "all": every practice job together.
PRACTICE_KINDS = {"code": ("build", "fix", "test", "review"), "reasoning": ("review", "research"),
                  "general": ("all",), "quick": ("all",), "writing": ("all",), "vision": ()}
_VISION_RE = re.compile(r"\b(image|images|photo|photos|picture|pictures|screenshot|screenshots|camera|webcam|"
                        r"diagram|drawing|scan(?:ned)?)\b|\.(?:png|jpe?g|gif|webp|bmp)\b", re.I)
# A picture is certainly meant (vision) / a camera is mentioned, which a video job does too.
_PICTURE_RE = re.compile(r"\b(image|images|photo|photos|picture|pictures|screenshot|screenshots|diagram|drawing|"
                         r"scan(?:ned)?)\b|\.(?:png|jpe?g|gif|webp|bmp)\b", re.I)
# Work on a video or what is published with it. "script", "build" and "cut" are a programmer's words too, so a
# job is a writing job only when one of these is there and nothing in _HARD_CODE_RE is.
_MEDIA_RE = re.compile(r"\b(youtube|videos?|episodes?|footage|vlog|podcast|rough cut|final cut|jump cuts?|dead air|"
                       r"b-?roll|thumbnails?|transcripts?|voice-?over|narration|subtitles|captions|shorts|"
                       r"pinned comment|show notes|(?:camera|cam) \d+ take|takes? \d+)\b", re.I)
_HARD_CODE_RE = re.compile(r"\b(code|bug|bugs|function|class|method|refactor|compile|unit tests?|stack ?trace|"
                           r"traceback|exception|implement|patch|repo|repository|commit|merge|lint|python|kotlin|"
                           r"java|javascript|typescript|rust|golang|c\+\+|firmware|sketch|api|endpoint|regex|sql|"
                           r"json|yaml|dockerfile|makefile)\b", re.I)
_CODE_RE = re.compile(r"\b(code|bug|bugs|function|class|method|refactor|compile|build|unit tests?|tests?|script|"
                      r"stack ?trace|traceback|exception|implement|fix|patch|repo|repository|commit|merge|lint|"
                      r"python|kotlin|java|javascript|typescript|rust|golang|c\+\+|firmware|sketch|api|endpoint|"
                      r"regex|sql|json|yaml|dockerfile|makefile)\b", re.I)
_REASON_RE = re.compile(r"\b(why|explain|analy[sz]e|analysis|compare|comparison|plan|design|architecture|"
                        r"trade-?offs?|investigate|diagnose|root cause|review|evaluate|assess|strategy|"
                        r"think (?:through|about)|pros and cons|what would happen|research|hypothesis|experiment|"
                        r"spatial sensing|wi-?fi|csi|tomography|physics|scientific|groundbreaking|frontier)\b", re.I)
_CODER_RE = re.compile(r"coder|code|devstral|codestral|starcoder|codegemma|granite-code", re.I)
_THINKER_RE = re.compile(r"(?:^|[-_/:])r1(?:$|[-_:])|reason|think|cogito|gpt-oss|qwq|magistral", re.I)
_ABLITERATED_RE = re.compile(r"obliterat|abliterat|uncensored", re.I)
_PARAMS_RE = re.compile(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*([bm])(?![A-Za-z])", re.I)
_VERSION_RE = re.compile(r"[A-Za-z]-?(\d{1,2}(?:\.\d+)?)(?!\d)")      # qwen3.5, phi-4; not a date like 2512
_NOISE_RE = re.compile(r"instruct|chat|gguf|latest|preview|\bit\b|uncensored|abliterated|\ba\d+b\b|q\d[_a-z0-9]*|"
                       r"iq\d[_a-z0-9]*|f16|bf16|fp16|mxfp4", re.I)


def kind_of(text, scope="read"):
    """The kind of a job, from what was asked and the access it runs with."""
    text = str(text or "")
    if _PICTURE_RE.search(text):
        return "vision"
    if scope != "workroom" and _MEDIA_RE.search(text) and not _HARD_CODE_RE.search(text):
        return "writing"
    if _VISION_RE.search(text):
        return "vision"
    if scope == "workroom" or _CODE_RE.search(text):
        return "code"
    if _REASON_RE.search(text):
        return "reasoning"
    if scope == "read" and len(text) < 80:
        return "quick"
    return "general"


def params_b(name, said=None):
    """Billions of parameters: what Ollama or the Hub says ("14.8B", a count), else the size written in the name."""
    if isinstance(said, (int, float)) and not isinstance(said, bool) and said > 0:
        return float(said) / 1e9 if said > 1e6 else float(said)
    for src in (said, name):
        m = _PARAMS_RE.search(str(src or ""))
        if m:
            n = float(m.group(1))
            return n / 1000.0 if m.group(2).lower() == "m" else n
    return 0.0


def stem(name):
    """The model's own name without publisher, tag, size, quantisation or filler: 'qwen2.5-coder'."""
    base = str(name or "").split("/")[-1].split(":")[0].lower()
    base = _PARAMS_RE.sub(" ", base)
    base = _NOISE_RE.sub(" ", base)
    return "-".join(p for p in re.split(r"[^a-z0-9.]+", base) if p)


def version(name):
    """The generation written in the name (qwen3.5 -> 3.5), or 0."""
    m = _VERSION_RE.search(stem(name))
    try:
        return float(m.group(1)) if m else 0.0
    except ValueError:
        return 0.0


def line(name):
    """The family a model belongs to, whatever its generation: 'qwen-coder' for qwen2.5-coder and qwen3-coder."""
    return re.sub(r"-+", "-", re.sub(r"\d+(?:\.\d+)?", "", stem(name))).strip("-.")


def same_model(a, a_params, b, b_params):
    """Whether two names are the same model (an installed one and a Hub repository, say)."""
    if re.sub(r"[^a-z0-9]", "", stem(a)) != re.sub(r"[^a-z0-9]", "", stem(b)):
        return False
    return not a_params or not b_params or abs(a_params - b_params) <= 0.12 * max(a_params, b_params)


def facts(entry):
    """What is known about one model. `entry`: {"name", "size", "params", "caps"} (Ollama's or the Hub's)."""
    name = str(entry.get("name") or "")
    caps = [str(c) for c in entry.get("caps") or []]
    return {"name": name, "size": int(entry.get("size") or 0), "params": params_b(name, entry.get("params")),
            "caps": caps, "version": version(name), "line": line(name), "stem": stem(name),
            "derived": bool(entry.get("derived")), "coder": bool(_CODER_RE.search(name)),
            "thinker": "thinking" in caps or bool(_THINKER_RE.search(name)), "sees": "vision" in caps,
            "abliterated": bool(_ABLITERATED_RE.search(name))}


def practice_points(stats, kind):
    """Points from what a model passed in practice. `stats`: {practice kind: [passed, tried], "all": [...]}.
    -> (points, why or None)"""
    keys = PRACTICE_KINDS.get(kind, ("all",))
    if not isinstance(stats, dict) or not keys:
        return 0.0, None
    passed = tried = 0
    for k in keys:
        cell = stats.get(k)
        if isinstance(cell, (list, tuple)) and len(cell) == 2:
            passed, tried = passed + int(cell[0]), tried + int(cell[1])
    if tried < PRACTICE_MIN:
        return 0.0, None
    rate = (passed + 2.0) / (tried + 4.0)          # smoothed: 0 of 10 is not "never", 10 of 10 is not "always"
    pts = (rate - 0.5) * 2.0 * (PRACTICE_UP if rate >= 0.5 else PRACTICE_DOWN)
    return round(pts, 1), f"{round(100.0 * passed / tried)}% on {tried} practice jobs"


def score(f, kind, resident=None, preferred=None, practice=None):
    """Points for a model on a kind of job. `practice`: what practice showed of this model (practice_points).
    -> (points, [what earned them])"""
    b = f["params"] or (f["size"] / 0.62e9 if f["size"] else 0.0)      # about 0.62 GB per billion at 4 bits
    why = []
    if kind == "quick":
        pts = 34.0 - 7.0 * abs(math.log2(max(b, 0.5) / 9.0))            # best near 9 billion parameters
    else:
        pts = 10.0 * math.log2(b + 1.0)
    why.append(f"{b:.0f}B" if b else "size unknown")
    if kind == "code" and f["coder"]:
        pts += 18.0
        why.append("a coding model")
    elif kind == "reasoning" and f["thinker"]:
        pts += 12.0
        why.append("a thinking model")
    elif kind == "vision" and f["sees"]:
        pts += 10.0
        why.append("it can see")
    elif kind == "writing" and f["coder"]:
        pts -= 8.0
        why.append("a coding model, not a writer")
    # Smart specialization: prefer clean instruct/coder models for strict tool-calling code jobs,
    # and prefer unfiltered/abliterated models for open-ended reasoning, strategy & creative work.
    if f.get("abliterated"):
        if kind == "code":
            pts -= 10.0
            why.append("unfiltered fine-tune (less strict on code tool JSON)")
        elif kind in ("reasoning", "general", "writing"):
            pts += 8.0
            why.append("unfiltered reasoning & strategy")
    pts += min(10.0, 2.0 * f["version"])
    # Live reinforcement learning reliability score from cbm.reinforce
    try:
        from . import reinforce
        rel = reinforce.reliability_hint("local", f["name"])
        if rel and int(rel.get("total") or 0) >= 2:
            ema = float(rel.get("ema_reward") or 0.0)
            rl_pts = round(max(-8.0, min(8.0, ema * 6.0)), 1)
            if abs(rl_pts) >= 0.5:
                pts += rl_pts
                why.append(f"RL reliability {rl_pts:+.1f}")
    except Exception:
        pass
    if f.get("derived"):
        pts -= 12.0
        why.append("built on another model")
    if resident and f["name"] == resident:
        pts += 30.0 if kind == "quick" else 6.0
        why.append("already loaded")
    if preferred and f["name"] == preferred:
        pts += 5.0
        why.append("your preferred model")
    extra, said = practice_points(practice, kind)
    if said:
        pts += extra
        why.append(said)
    try:
        from . import model_scout
        sc_pts, sc_why = model_scout.dossier_bonus_points(f["name"], kind)
        if sc_pts:
            pts += sc_pts
            if sc_why:
                why.append(f"web dossier ({sc_why})")
    except Exception:
        pass
    return round(pts, 1), why


def pick(models, kind="general", need_tools=False, budget=None, resident=None, preferred=None, pinned=None,
         slots=1, ctx=capacity.SLOT_CTX, practice=None):
    """Choose a model. `models`: [{"name", "size", "params", "caps"}]; `budget`: bytes of graphics memory it may
    plan on (None: unknown, so nothing is left out for size); `practice`: {model: its practice results}
    (practice.record()), or None to go by the rules of thumb alone.
    -> {"model", "kind", "fits", "why", "warning", "ranked": [{"name", "points", "need", "fits", "why"}]}"""
    kind = kind if kind in KINDS else "general"
    rows = []
    for entry in models or []:
        f = facts(entry)
        if not f["name"] or "embedding" in f["caps"] or "embed" in f["name"].lower():
            continue
        if need_tools and "tools" not in f["caps"]:
            continue
        pts, why = score(f, kind, resident, preferred, (practice or {}).get(f["name"]))
        need = capacity.model_bytes(f["size"], slots, ctx) if f["size"] else 0
        rows.append({"name": f["name"], "points": pts, "need": need, "params": f["params"],
                     "fits": budget is None or need <= budget * FIT_SLACK, "why": why})
    rows.sort(key=lambda r: (-r["points"], r["name"]))
    out = {"model": "", "kind": kind, "fits": True, "why": "", "warning": None, "ranked": rows[:12]}
    if not rows:
        out["why"] = ("no installed model can use tools" if need_tools else "no chat model is installed")
        return out
    by_name = {r["name"]: r for r in rows}
    if pinned and pinned in by_name:
        r = by_name[pinned]
        out.update(model=pinned, fits=r["fits"], why=f"settled for {kind} jobs by you")
        if not r["fits"]:
            out["warning"] = _spill(r, budget)
        return out
    fitting = [r for r in rows if r["fits"]]
    good = [r for r in fitting if r["params"] >= FLOOR_B or not need_tools]
    if good:
        r = good[0]
        out.update(model=r["name"], why=f"best fit for a {kind} job: " + ", ".join(r["why"]))
        return out
    # Nothing good enough fits. Among the capable models that spill least (within 1.5 GB of the least), take
    # the one with most points: a little more overflow is worth a better model, a lot more is not.
    able = [r for r in rows if r["params"] >= FLOOR_B] or rows
    least = min(max(0, r["need"] - (budget or 0)) for r in able)
    near = [r for r in able if max(0, r["need"] - (budget or 0)) <= least + 1.5 * capacity.GB]
    r = max(near, key=lambda r: r["points"])
    out.update(model=r["name"], fits=r["fits"], why=f"nothing suited to a {kind} job fits on the card; this one "
               "overflows least: " + ", ".join(r["why"]))
    if not r["fits"]:
        out["warning"] = _spill(r, budget)
    return out


def pick_fast_router(models, fallback=""):
    """Pick the fastest capable local model (<= 16B, non-embedding) for front-door routing and closing summaries."""
    best, best_score = "", -999.0
    for entry in models or []:
        f = facts(entry)
        nm = f["name"]
        if not nm or "embedding" in f["caps"] or "embed" in nm.lower() or ":cloud" in nm.lower():
            continue
        b = f["params"] or (f["size"] / 0.62e9 if f["size"] else 12.0)
        if b <= 2.0 or b > 18.0:
            continue
        sc = 25.0 - abs(b - 10.0) * 1.4
        if not f.get("abliterated"):
            sc += 6.0
        if "gemma" in nm.lower() or "qwen" in nm.lower():
            sc += 4.0
        if sc > best_score:
            best, best_score = nm, sc
    return best or fallback


def _spill(r, budget):
    over = max(0, r["need"] - (budget or 0)) / capacity.GB
    return (f"{r['name']} needs {r['need'] / capacity.GB:.1f} GB of graphics memory and {(budget or 0) / capacity.GB:.1f} "
            f"GB is free, so about {over:.1f} GB of it will sit in system RAM and it will run slowly.")
