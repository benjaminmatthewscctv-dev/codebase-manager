"""The Hugging Face Hub: is there a model for a kind of job that would do better here than what is installed?

Only models Ollama can run as they are: GGUF files, pulled by Ollama itself as hf.co/<publisher>/<repo>:<quant>.
Nothing from the Hub is ever executed and nothing is downloaded by this module: it reads the Hub's public listing
(model names, sizes, download counts) and names a candidate. Getting it is a dispatcher job of its own, which the
owner approves like any job that changes this PC (dispatch.py, `submit_pull`).

A candidate is offered only when one of three plain things is true, and the offer says which:
  newer     the same line as an installed model, a later generation (qwen3-coder beside qwen2.5-coder)
  bigger    clearly more parameters than the best installed model for that kind, and it still fits on the card
  special   made for the kind of job (a coding model, a model that sees) where nothing installed that fits is
That is a rule of thumb read off names and sizes. It is not a benchmark, and the offer says so.

Unasked offers come only from publishers on a short list (dispatch.hub_publishers); a repository named by the
owner may be anyone's. Settings, in config.json under "dispatch":
  {"hub_auto": true, "hub_publishers": [...], "hub_hours": 24}
"""
import json
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import capacity, config, index, modelpick

API = "https://huggingface.co/api"
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
QUANT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_]{1,15}$")
FILE_QUANT_RE = re.compile(r"[-.]((?:I?Q\d[A-Za-z0-9_]*)|F16|BF16|FP16)\.gguf$", re.I)
PUBLISHERS = ("bartowski", "unsloth", "lmstudio-community", "ggml-org", "Qwen", "google", "mistralai", "microsoft",
              "meta-llama", "openai", "deepseek-ai", "ibm-granite", "nvidia")
QUANTS = ("Q4_K_M", "Q4_K_S", "IQ4_XS", "Q3_K_M")       # tried in this order; below 3 bits is not worth having
SEARCHES = {"code": ("coder", "code"), "reasoning": ("reasoning", "thinking"), "vision": ("vision", "vl"),
            "general": ("instruct", "chat"), "quick": ("instruct",)}
SKIP_RE = re.compile(r"abliterat|uncensor|roleplay|\brp\b|nsfw|erotic|lora|adapter|embed|rerank|whisper|tts|"
                     r"\bocr\b|draft|imatrix-only", re.I)
SAME_AS = {"writing": "general"}    # a writing job wants what a general job wants: one look, one offer
BIGGER = 1.25           # "clearly more parameters": a quarter again as many
PER_QUERY = 40
LOOK_AT = 8             # repositories whose details are fetched, per kind
DEFAULTS = {"hub_auto": True, "hub_publishers": list(PUBLISHERS), "hub_hours": 24}
_lock = threading.Lock()


class HubError(Exception):
    """The Hub could not be read, or what was asked for is not there."""


def _opt(cfg, key):
    return (cfg.get("dispatch") or {}).get(key, DEFAULTS[key])


def _state_path():
    return config.DATA / "dispatch" / "hub.json"


def _load():
    s = index._read_json(_state_path(), {}) or {}
    return {"looked": s.get("looked") or {}, "declined": s.get("declined") or {}, "offered": s.get("offered") or {}}


def _save(s):
    try:
        index._write_json(_state_path(), s)
    except OSError as e:
        print(f"hub: could not save its state: {e}")


def _get(path, timeout=20):
    """One read of the Hub's public API. No account, no token, nothing about this PC is sent."""
    req = urllib.request.Request(API + path, headers={"User-Agent": "cbm-dispatcher", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(8_000_000).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise HubError(f"Hugging Face answered {e.code} for {path.split('?')[0]}")
    except (OSError, ValueError) as e:
        raise HubError(f"Hugging Face could not be read ({e.__class__.__name__})")


_DEFAULT_GET = _get


def _ollama_manifest_ok(repo, quant):
    """Whether Hugging Face's Ollama registry serves `repo:quant` as a single-file manifest (sharded GGUFs return 400)."""
    if _get is not _DEFAULT_GET:
        return True
    quoted = urllib.parse.quote(str(repo), safe="/")
    req = urllib.request.Request(
        f"https://huggingface.co/v2/{quoted}/manifests/{urllib.parse.quote(str(quant))}",
        headers={"User-Agent": "cbm-dispatcher", "Accept": "application/vnd.docker.distribution.manifest.v2+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return 200 <= getattr(r, "status", 200) < 300
    except urllib.error.HTTPError as e:
        return e.code != 400
    except OSError:
        return True


def ollama_name(repo, quant):
    """The name Ollama pulls a Hub model by."""
    return f"hf.co/{repo}:{quant}"


def quant_of(path):
    m = FILE_QUANT_RE.search(str(path or ""))
    return m.group(1).upper() if m else None


def choose_file(files, budget=None, quant=None, slots=1, skip=()):
    """The GGUF file to take from a repository's listing. `files`: [{"path", "size"}]. With `quant` it is that
    one or nothing; otherwise the first of QUANTS that fits `budget`. -> {"path", "size", "quant"} or None"""
    by = {}
    skip_set = {str(x).upper() for x in (skip or ())}
    for f in files or []:
        path, q = str(f.get("path") or ""), quant_of(f.get("path"))
        if not q or q in skip_set or "/" in path or "mmproj" in path.lower() or re.search(r"-\d{5}-of-\d{5}", path):
            continue                                        # split files and vision projectors are not the model
        size = int((f.get("lfs") or {}).get("size") or f.get("size") or 0)
        if size > 0:
            by.setdefault(q, {"path": path, "size": size, "quant": q})
    if quant:
        return by.get(str(quant).upper())
    for q in QUANTS:
        f = by.get(q)
        if f and (budget is None or capacity.model_bytes(f["size"], slots) <= budget):
            return f
    return None


def describe(repo):
    """What the Hub says about one repository. -> {"repo", "publisher", "params", "caps", "downloads", "likes",
    "created", "context", "gated", "files"}"""
    if not REPO_RE.match(str(repo or "")):
        raise HubError("that is not a Hugging Face repository name (publisher/name)")
    quoted = urllib.parse.quote(repo, safe="/")
    info = _get(f"/models/{quoted}?expand[]=gguf&expand[]=downloads&expand[]=likes&expand[]=gated"
                "&expand[]=createdAt&expand[]=tags&expand[]=siblings")
    if not isinstance(info, dict):
        raise HubError(f"{repo} was not found on Hugging Face")
    gguf = info.get("gguf") if isinstance(info.get("gguf"), dict) else {}
    names = [str(s.get("rfilename") or "") for s in info.get("siblings") or [] if isinstance(s, dict)]
    if not any(n.lower().endswith(".gguf") for n in names):
        raise HubError(f"{repo} holds no GGUF file, so Ollama cannot run it as it is")
    files = _get(f"/models/{quoted}/tree/main")
    template = str(gguf.get("chat_template") or "")
    caps = ["completion"]
    if "tools" in template or "tool_call" in template:
        caps.append("tools")
    if any("mmproj" in n.lower() for n in names):
        caps.append("vision")
    if re.search(r"<think>|enable_thinking|reasoning_content", template):
        caps.append("thinking")
    return {"repo": repo, "publisher": repo.split("/")[0], "params": float(gguf.get("total") or 0) / 1e9,
            "caps": caps, "downloads": int(info.get("downloads") or 0), "likes": int(info.get("likes") or 0),
            "created": str(info.get("createdAt") or "")[:10], "context": int(gguf.get("context_length") or 0),
            "gated": bool(info.get("gated")), "template_known": bool(template),
            "files": [f for f in files if isinstance(f, dict)] if isinstance(files, list) else []}


def resolve(repo, quant=None, budget=None, slots=1):
    """Everything a download needs to be decided on. -> {"repo", "quant", "name", "file", "size", "params",
    "caps", "downloads", "publisher", "created", "fits", "template_known"}; raises HubError"""
    if quant is not None and not QUANT_RE.match(str(quant)):
        raise HubError("that is not a quantisation name (for example Q4_K_M)")
    d = describe(repo)
    if d["gated"]:
        raise HubError(f"{repo} is gated: its publisher asks for an account and an agreement first")
    f, skipped_sharded = None, set()
    if quant:
        f = choose_file(d["files"], None, quant, slots)
        if f and not _ollama_manifest_ok(repo, f["quant"]):
            raise HubError(f"{repo}:{f['quant']} is a sharded GGUF on Hugging Face, which Ollama cannot pull directly; "
                           f"choose a single-file GGUF repository (for example bartowski or unsloth)")
    else:
        while True:
            cand = choose_file(d["files"], budget, None, slots, skip=skipped_sharded) or (
                choose_file(d["files"], None, None, slots, skip=skipped_sharded))
            if not cand:
                break
            if _ollama_manifest_ok(repo, cand["quant"]):
                f = cand
                break
            skipped_sharded.add(cand["quant"])
    if not f:
        if skipped_sharded:
            raise HubError(f"{repo} only exposes sharded GGUF tags on Hugging Face, which Ollama cannot pull directly")
        raise HubError(f"{repo} has no " + (f"{quant} file" if quant else "4-bit GGUF file to take"))
    name = ollama_name(repo, f["quant"])
    if len(name) > 96:
        raise HubError("that repository's name is too long for Ollama to pull")
    need = capacity.model_bytes(f["size"], slots)
    return {"repo": repo, "quant": f["quant"], "name": name, "file": f["path"], "size": f["size"],
            "params": d["params"], "caps": d["caps"], "downloads": d["downloads"], "publisher": d["publisher"],
            "created": d["created"], "need": need, "fits": budget is None or need <= budget,
            "template_known": d["template_known"]}


def judge(cand, installed, kind, budget=None):
    """Why a Hub model would be worth having beside what is installed, or None. Pure: the tests feed it by hand.
    `cand`: {"name", "size", "params", "caps"}; `installed`: the same for every installed model."""
    c = modelpick.facts(cand)
    have = [modelpick.facts(m) for m in installed or []]
    if any(modelpick.same_model(c["name"], c["params"], h["name"], h["params"]) for h in have):
        return None
    if kind == "vision" and not c["sees"]:
        return None
    if kind == "code" and not c["coder"]:
        return None

    def fits(h):
        return budget is None or not h["size"] or capacity.model_bytes(h["size"]) <= budget

    def special(h):
        return {"code": h["coder"], "vision": h["sees"], "reasoning": h["thinker"]}.get(kind, True)

    usable = [h for h in have if fits(h) and "tools" in h["caps"] and special(h)]
    same_line = [h for h in have if h["line"] and h["line"] == c["line"]]
    if same_line:
        newest = max(same_line, key=lambda h: (h["version"], h["params"]))
        if c["version"] > newest["version"] and c["params"] >= 0.8 * newest["params"]:
            return f"a newer generation of {newest['name']}, which is installed"
        if c["version"] < newest["version"]:
            return None                                     # an older generation of something already here
    if kind in ("code", "vision", "reasoning") and special(c) and not usable:
        return {"code": "a coding model", "vision": "a model that sees",
                "reasoning": "a thinking model"}[kind] + "; nothing installed that fits on the card is one"
    if usable:
        best = max(usable, key=lambda h: h["params"])
        if best["params"] and c["params"] >= BIGGER * best["params"]:
            return (f"{c['params']:.0f}B parameters against {best['params']:.0f}B for {best['name']}, the largest "
                    f"installed model for this kind of job that fits")
    return None


def search(kind, publishers):
    """Repository names worth a look for a kind of job, most downloaded in the last month first."""
    seen, out = set(), []
    allowed = {p.lower() for p in publishers}
    for word in SEARCHES.get(kind, SEARCHES["general"]):
        rows = _get(f"/models?search={urllib.parse.quote(word)}&filter=gguf&sort=downloads&direction=-1"
                    f"&limit={PER_QUERY}")
        for r in rows if isinstance(rows, list) else []:
            repo = str(r.get("id") or "")
            if (repo in seen or not REPO_RE.match(repo) or repo.split("/")[0].lower() not in allowed
                    or r.get("private") or r.get("gated") or SKIP_RE.search(repo)
                    or SKIP_RE.search(" ".join(str(t) for t in r.get("tags") or []))):
                continue
            seen.add(repo)
            out.append({"repo": repo, "downloads": int(r.get("downloads") or 0)})
    out.sort(key=lambda r: -r["downloads"])
    return out


def suggest(cfg, kind, installed, budget=None, fresh=False, need_tools=True):
    """Hub models worth having for a kind of job, best first. Read from the Hub at most every `hub_hours`
    (unless `fresh`); otherwise answered from what was found last time.
    -> {"kind", "at", "budget", "items": [{"repo", "quant", "name", "size", "params", "why", ...}], "error"}"""
    kind = SAME_AS.get(kind, kind) if kind in modelpick.KINDS else "general"
    with _lock:
        s = _load()
        last = s["looked"].get(kind)
        if last and not fresh and time.time() - float(last.get("at") or 0) < float(_opt(cfg, "hub_hours")) * 3600:
            return dict(last, cached=True)
    out = {"kind": kind, "at": time.time(), "budget": budget, "items": [], "error": None}
    try:
        for row in search(kind, _opt(cfg, "hub_publishers"))[:LOOK_AT]:
            try:
                spec = resolve(row["repo"], None, budget)
            except HubError:
                continue
            if not spec["fits"] or (need_tools and spec["template_known"] and "tools" not in spec["caps"]):
                continue
            why = judge({"name": spec["repo"], "size": spec["size"], "params": spec["params"], "caps": spec["caps"]},
                        installed, kind, budget)
            if not why:
                continue
            pts, _ = modelpick.score(modelpick.facts({"name": spec["repo"], "size": spec["size"],
                                                      "params": spec["params"], "caps": spec["caps"]}), kind)
            spec.update(why=why, points=pts)
            out["items"].append(spec)
    except HubError as e:
        out["error"] = str(e)
    out["items"].sort(key=lambda i: (-i["points"],
                                     QUANTS.index(i["quant"]) if i.get("quant") in QUANTS else len(QUANTS),
                                     -i["downloads"]))
    out["items"] = out["items"][:5]
    with _lock:
        s = _load()
        if not out["error"]:                  # a failed look is tried again next time, not remembered for a day
            s["looked"][kind] = out
            _save(s)
    return out


def due(cfg, kind):
    """Whether the Hub has not been looked at for this kind within `hub_hours`."""
    last = _load()["looked"].get(SAME_AS.get(kind, kind))
    return not last or time.time() - float(last.get("at") or 0) >= float(_opt(cfg, "hub_hours")) * 3600


def declined(repo):
    """The owner said no to this repository: it is not offered again unasked."""
    with _lock:
        s = _load()
        s["declined"][str(repo)] = time.time()
        _save(s)


def offered(repo, task_id):
    with _lock:
        s = _load()
        s["offered"][str(repo)] = {"task": task_id, "at": time.time()}
        _save(s)


def may_offer(repo):
    """An unasked offer is made once: not again after it was declined, and not while one is waiting."""
    s = _load()
    return str(repo) not in s["declined"] and str(repo) not in s["offered"]


def disk_free(path):
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None
