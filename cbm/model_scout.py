"""Dispatcher Model Intelligence Scout, Web Review Harvester & Auto-Pull Engine (cbm/model_scout.py).

Keeps the local `D:\\` model roster current for two mission-critical domains while maximizing
 BOTH parameter count AND concurrent agent count (`Max-Params x Max-Agents Pareto Frontier`):
  1. `coding`            Software engineering, multi-file bug-hunting, tool-calling & code synthesis
  2. `frontier_research` Groundbreaking scientific/STEM/math/RF/Wi-Fi spatial sensing R&D & MoE reasoning

Capabilities:
  - Queries Hugging Face GGUF repositories (single-file Ollama-compatible quants: `Q4_K_M`, `Q4_K_S`, `IQ4_XS`,
    `Q3_K_M`) across trusted publishers, prioritizing Mixture-of-Experts (`30B-A3B`) and high-density `7B-24B`
    models that fit 100% inside GPU VRAM with multiple parallel agent KV slots.
  - Queries the public internet (`webtools.results`, strictly respecting the owner's Internet switch) + Hugging Face
    model cards to harvest real community reviews, benchmark scores (`SWE-bench`, `LiveCodeBench`, `HumanEval`,
    `Aider`, `GPQA`, `AIME`, `MATH`, `BFCL`), strengths, and caveats.
  - Persists structured Model Intelligence Dossiers to `D:\\TerraTwinMegaWorld\\world_db\\model_intelligence.json`
    (and `data/dispatch/model_scout.json`) and formats concise runtime briefings injected into working agents
    and the Dispatcher's model picker.
  - Automatically files (and, when `model_scout_auto_pull` is enabled, automatically executes) Ollama model pulls
    onto `D:\\` whenever a Pareto-superior Coding or Frontier Research model is released, then warms it into
    Hot CPU RAM (`ram_cache`).

Pure Python standard library.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import threading
import time
import urllib.parse
import urllib.request

from . import audit, capacity, config, hub, index, megaworld_storage, modelpick, ram_cache, webtools

GB = capacity.GB
WORLD_INTEL_FILE = megaworld_storage.WORLD_DB_DIR / "model_intelligence.json"

TRACKS = {
    "coding": {
        "id": "coding",
        "hub_kind": "code",
        "label": "Coding, Bug-Hunt & Tool Engineering",
        "queries": ("Qwen3-Coder", "Coder", "Devstral", "Codestral", "DeepSeek-Coder"),
        "web_focus": "coding benchmark SWE-bench LiveCodeBench tool calling review strengths",
    },
    "frontier_research": {
        "id": "frontier_research",
        "hub_kind": "reasoning",
        "label": "Groundbreaking Research, STEM & MoE Reasoning",
        "queries": ("Qwen3-30B-A3B", "Reasoning", "DeepSeek-R1", "QwQ", "Phi-4-reasoning", "Cogito"),
        "web_focus": "reasoning STEM research benchmark GPQA AIME math review strengths",
    },
}

SCOUT_PUBLISHERS = (
    "unsloth", "bartowski", "lmstudio-community", "ggml-org",
    "Qwen", "deepseek-ai", "mistralai", "google", "microsoft", "nvidia", "ibm-granite",
)
SCOUT_QUANTS = ("IQ4_XS", "Q4_K_M", "Q4_K_S", "Q3_K_M")

_MOE_ACTIVE_RE = re.compile(r"\b(\d+(?:\.\d+)?)B[-_ ]A(\d+(?:\.\d+)?)B\b", re.I)
_BENCH_PATTERNS = (
    ("SWE-bench", re.compile(r"SWE[- ]?bench(?:\s+Verified)?[^0-9\n]{0,28}(\d{2}(?:\.\d+)?)\s*%", re.I)),
    ("LiveCodeBench", re.compile(r"LiveCodeBench[^0-9\n]{0,28}(\d{2}(?:\.\d+)?)\s*%?", re.I)),
    ("HumanEval", re.compile(r"HumanEval(?:\+)?[^0-9\n]{0,24}(\d{2}(?:\.\d+)?)\s*%", re.I)),
    ("Aider", re.compile(r"Aider[^0-9\n]{0,24}(\d{2}(?:\.\d+)?)\s*%", re.I)),
    ("GPQA", re.compile(r"GPQA(?:\s+Diamond)?[^0-9\n]{0,28}(\d{2}(?:\.\d+)?)\s*%", re.I)),
    ("AIME", re.compile(r"AIME(?:[\s'-]*202[456]|[\s'-]*2[456](?!\s*%|[\d.]))?[^0-9\n]{0,20}(\d{2}(?:\.\d+)?)\s*%?", re.I)),
    ("MATH-500", re.compile(r"MATH(?:-500)?[^0-9\n]{0,24}(\d{2}(?:\.\d+)?)\s*%", re.I)),
    ("BFCL Tool-Use", re.compile(r"BFCL[^0-9\n]{0,24}(\d{2}(?:\.\d+)?)\s*%?", re.I)),
)

_STRENGTH_SIGNALS = (
    ("multi-file coding & repository refactoring", re.compile(r"\b(multi[- ]file|repository|repo[- ]level|swe[- ]bench|refactor|codebase|patch)\b", re.I)),
    ("reliable JSON function & tool calling", re.compile(r"\b(tool[- ]call|function[- ]call|agentic|bfcl|structured output)\b", re.I)),
    ("first-principles math, physics & scientific derivation", re.compile(r"\b(gpqa|aime|math|physics|scientific|stem|theorem|derivation|research)\b", re.I)),
    ("deep chain-of-thought hypothesis verification", re.compile(r"\b(chain[- ]of[- ]thought|reasoning|step[- ]by[- ]step|self[- ]verif|thinking)\b", re.I)),
    ("MoE high-parameter knowledge at small active-param speed", re.compile(r"\b(mixture[- ]of[- ]experts|\bmoe\b|a3b|active parameters)\b", re.I)),
    ("long-context code & paper synthesis (32k-128k)", re.compile(r"\b(32k|64k|128k|long[- ]context|yarn)\b", re.I)),
    ("multimodal diagram & visual inspection", re.compile(r"\b(vision|multimodal|diagram|ocr|image)\b", re.I)),
)

_CAVEAT_SIGNALS = (
    ("emits <think> reasoning traces — allow generous max_tokens and low temperature (0.1-0.3) for tool JSON",
     re.compile(r"\b(r1|qwq|reason|thinking|cogito)\b", re.I)),
    ("unfiltered/abliterated fine-tune — strongest on open-ended research brainstorming; pair with strict coder model for JSON edits",
     re.compile(r"\b(obliterat|abliterat|uncensored)\b", re.I)),
    ("compact 7B-9B footprint — maximizes concurrent GPU agent slots (6-8+ parallel); escalate 20+ file refactors to 14B/30B-A3B",
     re.compile(r"\b([789](?:\.\d+)?b)\b", re.I)),
)

_lock = threading.RLock()
_scout_busy = False
_started = False


def _state_path() -> Path:
    return config.DATA / "dispatch" / "model_scout.json"


def _default_state() -> dict:
    return {
        "version": 1,
        "last_scout_at": 0.0,
        "last_web_refresh_at": 0.0,
        "dossiers": {},          # model_or_repo_key -> structured intelligence dossier
        "candidates": {          # track -> [ranked candidate specs with web dossiers]
            "coding": [],
            "frontier_research": [],
        },
        "auto_pulls": [],        # history of automatic / scout-triggered pulls
        "last_error": "",
    }


def _load_state() -> dict:
    raw = index._read_json(_state_path(), None)
    st = _default_state()
    if isinstance(raw, dict):
        st.update({k: raw[k] for k in st if k in raw})
        if not isinstance(st["dossiers"], dict):
            st["dossiers"] = {}
        if not isinstance(st["candidates"], dict):
            st["candidates"] = {"coding": [], "frontier_research": []}
        if not isinstance(st["auto_pulls"], list):
            st["auto_pulls"] = []
    return st


def _save_state(st: dict) -> None:
    try:
        index._write_json(_state_path(), st)
    except OSError:
        pass
    try:
        WORLD_INTEL_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = WORLD_INTEL_FILE.with_suffix(".json.tmp")
        export_payload = {
            "updated_at": time.time(),
            "purpose": "Researched LLM Reviews, Strengths, Benchmarks & Pareto Agent-Density Ratings for Dispatch & Open Range Agents",
            "dossiers": st.get("dossiers") or {},
            "recommended_upgrades": st.get("candidates") or {},
            "auto_pulls": (st.get("auto_pulls") or [])[-25:],
        }
        tmp.write_text(json.dumps(export_payload, indent=2), encoding="utf-8")
        os.replace(tmp, WORLD_INTEL_FILE)
    except OSError:
        pass


def load_settings(cfg: dict | None = None) -> dict:
    d_cfg = (cfg or {}).get("dispatch") or {}
    saved = index._read_json(config.DATA / "dispatch" / "model_scout_settings.json", {})
    saved = saved if isinstance(saved, dict) else {}

    auto_pull = saved["auto_pull"] if isinstance(saved.get("auto_pull"), bool) else bool(
        d_cfg.get("model_scout_auto_pull", False)
    )
    enabled = saved["enabled"] if isinstance(saved.get("enabled"), bool) else bool(
        d_cfg.get("model_scout_enabled", True)
    )
    share_agents = saved["share_with_agents"] if isinstance(saved.get("share_with_agents"), bool) else bool(
        d_cfg.get("model_scout_share_with_agents", True)
    )
    web_reviews = saved["web_reviews"] if isinstance(saved.get("web_reviews"), bool) else bool(
        d_cfg.get("model_scout_web_reviews", True)
    )
    try:
        hours = float(saved.get("interval_hours", d_cfg.get("model_scout_hours", 12)))
    except (TypeError, ValueError):
        hours = 12.0
    hours = max(1.0, min(168.0, hours))
    try:
        min_gain = float(saved.get("min_pareto_gain", d_cfg.get("model_scout_min_gain", 3.5)))
    except (TypeError, ValueError):
        min_gain = 3.5

    return {
        "enabled": enabled,
        "auto_pull": auto_pull,
        "share_with_agents": share_agents,
        "web_reviews": web_reviews,
        "interval_hours": round(hours, 1),
        "min_pareto_gain": round(max(1.0, min(25.0, min_gain)), 1),
        "min_free_disk_gb": 20.0,
    }


def save_settings(cfg: dict | None, patch: dict) -> dict:
    cur = load_settings(cfg)
    for k in ("enabled", "auto_pull", "share_with_agents", "web_reviews"):
        if k in patch and isinstance(patch[k], bool):
            cur[k] = patch[k]
    if "interval_hours" in patch and patch["interval_hours"] is not None:
        cur["interval_hours"] = round(max(1.0, min(168.0, float(patch["interval_hours"]))), 1)
    if "min_pareto_gain" in patch and patch["min_pareto_gain"] is not None:
        cur["min_pareto_gain"] = round(max(1.0, min(25.0, float(patch["min_pareto_gain"]))), 1)

    index._write_json(config.DATA / "dispatch" / "model_scout_settings.json", cur)
    if isinstance(cfg, dict):
        d = cfg.setdefault("dispatch", {})
        d["model_scout_enabled"] = cur["enabled"]
        d["model_scout_auto_pull"] = cur["auto_pull"]
        d["model_scout_share_with_agents"] = cur["share_with_agents"]
        d["model_scout_hours"] = cur["interval_hours"]
    return cur


def apply_to_cfg(cfg: dict) -> dict:
    p = config.DATA / "dispatch" / "model_scout_settings.json"
    if not p.is_file():
        return load_settings(cfg)
    cur = load_settings(cfg)
    d = cfg.setdefault("dispatch", {})
    d["model_scout_enabled"] = cur["enabled"]
    d["model_scout_auto_pull"] = cur["auto_pull"]
    d["model_scout_share_with_agents"] = cur["share_with_agents"]
    d["model_scout_hours"] = cur["interval_hours"]
    return cur


def is_auto_pull_enabled(cfg: dict | None) -> bool:
    if not isinstance(cfg, dict):
        return False
    d = cfg.get("dispatch")
    return bool(isinstance(d, dict) and d.get("model_scout_auto_pull"))


# ---------------------------------------------------------------- Max-Params x Max-Agents Pareto Scoring
def parse_moe_info(name: str, total_params_b: float = 0.0) -> dict:
    """Detect Mixture-of-Experts (`30B-A3B`, `35B-A3B`) -> high total parameter knowledge at tiny active compute!"""
    m = _MOE_ACTIVE_RE.search(str(name or ""))
    if m:
        tot = float(m.group(1))
        act = float(m.group(2))
        return {"is_moe": True, "total_b": tot, "active_b": act}
    tb = float(total_params_b or modelpick.params_b(name) or 0.0)
    return {"is_moe": False, "total_b": tb, "active_b": tb}


def compute_pareto_score(
    name: str,
    size_bytes: int,
    params_b: float,
    caps: list[str],
    track: str,
    vram_budget_bytes: int | None,
    created: str = "",
    benchmarks: dict | None = None,
) -> dict:
    """Score a model on the joint objective:
      Highest Total Parameters + Most Concurrent GPU VRAM Agent Slots + Coding/Research Track Fit + Recency."""
    f = modelpick.facts({"name": name, "size": size_bytes, "params": params_b, "caps": caps})
    moe = parse_moe_info(name, f["params"] or params_b)
    tot_b = moe["total_b"] or (size_bytes / 0.58e9 if size_bytes else 7.0)

    # 1. VRAM Fit & Concurrent Agent Slot Density on this GPU (e.g. 16 GB RX 9070 XT)
    if vram_budget_bytes and size_bytes > 0:
        fits_vram = capacity.model_bytes(size_bytes, slots=1) <= vram_budget_bytes * modelpick.FIT_SLACK
        raw_slots = max(0, int((vram_budget_bytes - size_bytes) // capacity.SLOT_BYTES))
        parallel_vram_slots = min(12, max(1 if fits_vram else 0, raw_slots))
    else:
        fits_vram = True
        parallel_vram_slots = 4

    # 2. Parameter Knowledge Score (log-scaled so 14B > 9B > 7B, and 30B-A3B MoE shines!)
    param_pts = 11.5 * math.log2(max(1.0, tot_b) + 1.0)
    moe_bonus = 9.5 if (moe["is_moe"] and moe["active_b"] <= 6.0 and fits_vram) else 0.0

    # 3. Concurrent Agent Density Score (rewards fitting 4-10 simultaneous agents in 16 GB VRAM!)
    density_pts = min(16.0, parallel_vram_slots * 2.1) if fits_vram else -28.0

    # 4. Track Specialty Score (`coding` vs `frontier_research`)
    spec_pts = 0.0
    if track == "coding":
        if f["coder"]:
            spec_pts += 18.0
        if "tools" in caps:
            spec_pts += 6.0
        if f["abliterated"]:
            spec_pts -= 8.0
    else:  # frontier_research
        if f["thinker"]:
            spec_pts += 15.0
        if moe["is_moe"]:
            spec_pts += 5.0
        if "tools" in caps:
            spec_pts += 5.0
        if f["coder"]:
            spec_pts += 3.0   # coding + math helps computational R&D simulations (e.g. Wi-Fi CSI Python models)

    # 5. Generation & Release Recency Bonus
    gen_pts = min(11.0, 2.2 * f["version"])
    recency_pts = 0.0
    if created and len(created) >= 4:
        if created.startswith("2026"):
            recency_pts = 4.5
        elif created.startswith("2025"):
            recency_pts = 2.0

    # 6. Web-Researched Benchmark Bonus (when real SWE-bench / LiveCodeBench / GPQA / AIME scores were harvested)
    bench_pts = 0.0
    if isinstance(benchmarks, dict) and benchmarks:
        vals = [float(v) for v in benchmarks.values() if isinstance(v, (int, float))]
        if vals:
            bench_pts = min(8.0, round(sum(vals) / len(vals) / 14.0, 1))

    total = round(param_pts + moe_bonus + density_pts + spec_pts + gen_pts + recency_pts + bench_pts, 1)
    return {
        "pareto_score": total,
        "total_params_b": round(tot_b, 1),
        "active_params_b": round(moe["active_b"], 1),
        "is_moe": moe["is_moe"],
        "fits_vram": fits_vram,
        "parallel_vram_slots": parallel_vram_slots,
        "breakdown": {
            "params": round(param_pts + moe_bonus, 1),
            "agent_density": round(density_pts, 1),
            "specialty": round(spec_pts, 1),
            "generation_recency": round(gen_pts + recency_pts, 1),
            "benchmarks": round(bench_pts, 1),
        },
    }


# ---------------------------------------------------------------- Web Review & Benchmark Harvester
def _dossier_key(name_or_repo: str) -> str:
    s = str(name_or_repo or "").strip()
    if s.startswith("hf.co/"):
        s = s[6:]
    return s.split(":")[0].lower() if "/" in s else s.lower()


def _fetch_hf_readme_excerpt(repo: str, timeout: float = 8.0) -> str:
    if not repo or "/" not in repo or not hub.REPO_RE.match(repo):
        return ""
    quoted = urllib.parse.quote(repo, safe="/")
    url = f"https://huggingface.co/{quoted}/raw/main/README.md"
    why_closed = webtools.closed_url(url)
    if why_closed:
        return ""
    req = urllib.request.Request(url, headers={"User-Agent": "cbm-model-scout"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(64_000).decode("utf-8", "replace")
            # Strip YAML frontmatter
            if raw.startswith("---"):
                end = raw.find("\n---", 3)
                if end > 0:
                    raw = raw[end + 4:]
            return raw[:14_000]
    except Exception:
        return ""


def _extract_benchmarks_and_traits(corpus: str, model_name: str, caps: list[str], pareto: dict) -> dict:
    benchmarks: dict[str, float] = {}
    for label, pat in _BENCH_PATTERNS:
        m = pat.search(corpus)
        if m:
            try:
                val = float(m.group(1))
                if 5.0 <= val <= 100.0:
                    benchmarks[label] = round(val, 1)
            except ValueError:
                pass

    strengths: list[str] = []
    combined = f"{model_name}\n{corpus}"
    for desc, pat in _STRENGTH_SIGNALS:
        if pat.search(combined) and desc not in strengths:
            strengths.append(desc)
    if not strengths:
        if "tools" in caps:
            strengths.append("structured tool-calling & multi-step local execution")
        strengths.append("fast 100% GPU VRAM inference with low latency")

    caveats: list[str] = []
    for desc, pat in _CAVEAT_SIGNALS:
        if pat.search(model_name) and desc not in caveats:
            caveats.append(desc)
    if not pareto.get("fits_vram", True):
        caveats.append("exceeds 16 GB GPU VRAM — partial CPU offload reduces tokens/s; reserve for offline deep synthesis")

    best_for: list[str] = []
    f = modelpick.facts({"name": model_name, "caps": caps})
    if f["coder"]:
        best_for.extend(["Codebase Bug-Hunts", "Workroom Patches & Unit Tests", "AST & Refactoring Tool Calls"])
    if f["thinker"] or pareto.get("is_moe"):
        best_for.extend(["Groundbreaking Frontier R&D (Wi-Fi Spatial Sensing, RF/Math Models)", "Architecture & Root-Cause Analysis"])
    if f["sees"]:
        best_for.append("UI Screenshot & Schematic Vision Audits")
    if not best_for:
        best_for.extend(["High-Concurrency Swarm Tasks", "Fast Routing & Synthesis"])

    return {
        "benchmarks": benchmarks,
        "strengths": strengths[:5],
        "caveats": caveats[:3],
        "best_for": best_for[:4],
    }


def research_model_on_web(
    cfg: dict | None,
    name_or_repo: str,
    track: str = "coding",
    size_bytes: int = 0,
    params_b: float = 0.0,
    caps: list[str] | None = None,
    created: str = "",
    allow_web: bool = True,
    vram_budget_bytes: int | None = None,
) -> dict:
    """Query the public web + Hugging Face README to assemble a review, strengths & performance dossier."""
    caps_list = list(caps or ["completion", "tools"])
    repo = ""
    raw_name = str(name_or_repo or "").strip()
    if raw_name.startswith("hf.co/"):
        repo = raw_name[6:].split(":")[0]
    elif "/" in raw_name and ":" not in raw_name:
        repo = raw_name

    stem_clean = modelpick.stem(raw_name) or raw_name.split("/")[-1].split(":")[0]
    moe = parse_moe_info(raw_name, params_b)
    size_tag = f"{int(round(moe['total_b']))}B" if moe["total_b"] >= 1 else ""
    focus_words = TRACKS.get(track, TRACKS["coding"])["web_focus"]
    search_query = " ".join(p for p in (stem_clean, size_tag, focus_words) if p)[:160]

    snippets: list[dict] = []
    readme_txt = ""
    if allow_web:
        if repo:
            readme_txt = _fetch_hf_readme_excerpt(repo)
        try:
            hits = webtools.results(search_query, n=5)
            for h in hits:
                snippets.append({
                    "title": str(h.get("title") or "")[:140],
                    "url": str(h.get("url") or "")[:320],
                    "snippet": str(h.get("text") or "")[:280],
                })
        except Exception:
            pass

    corpus = "\n".join(
        [readme_txt] + [f"{s['title']}. {s['snippet']}" for s in snippets]
    )
    if vram_budget_bytes is None:
        p = capacity.probe(cfg)
        vram_budget_bytes = capacity.vram_budget(cfg or {}, p, nominal=True)

    pareto_initial = compute_pareto_score(raw_name, size_bytes, params_b, caps_list, track, vram_budget_bytes, created)
    traits = _extract_benchmarks_and_traits(corpus, raw_name, caps_list, pareto_initial)
    pareto = compute_pareto_score(
        raw_name, size_bytes, params_b, caps_list, track, vram_budget_bytes, created, benchmarks=traits["benchmarks"]
    )

    review_highlights = [s["snippet"] for s in snippets if s.get("snippet")][:3]
    summary_parts = [
        f"{pareto['total_params_b']}B" + (f" MoE ({pareto['active_params_b']}B active/token)" if pareto["is_moe"] else " dense"),
        f"fits {pareto['parallel_vram_slots']} parallel GPU VRAM agent slot(s)" if pareto["fits_vram"] else "exceeds 16 GB VRAM",
        "Strengths: " + "; ".join(traits["strengths"][:3]),
    ]
    if traits["benchmarks"]:
        b_str = ", ".join(f"{k} {v}%" for k, v in list(traits["benchmarks"].items())[:4])
        summary_parts.append(f"Reported benchmarks: {b_str}")

    return {
        "key": _dossier_key(raw_name),
        "model": raw_name,
        "repo": repo,
        "track": track,
        "researched_at": time.time(),
        "query": search_query,
        "web_sources_count": len(snippets),
        "sources": snippets[:4],
        "review_highlights": review_highlights,
        "benchmarks": traits["benchmarks"],
        "strengths": traits["strengths"],
        "caveats": traits["caveats"],
        "best_for": traits["best_for"],
        "pareto": pareto,
        "agent_guidance": " | ".join(summary_parts),
    }


# ---------------------------------------------------------------- Hugging Face Pareto Candidate Discovery
def _search_track_repos(track: str, publishers: tuple[str, ...] = SCOUT_PUBLISHERS) -> list[dict]:
    t_spec = TRACKS.get(track, TRACKS["coding"])
    allowed = {p.lower() for p in publishers}
    seen: set[str] = set()
    rows: list[dict] = []
    for q_word in t_spec["queries"]:
        try:
            api_rows = hub._get(
                f"/models?search={urllib.parse.quote(q_word)}&filter=gguf&sort=downloads&direction=-1&limit=30"
            )
        except hub.HubError:
            continue
        for r in (api_rows if isinstance(api_rows, list) else []):
            repo = str(r.get("id") or "")
            if (
                not repo
                or repo in seen
                or not hub.REPO_RE.match(repo)
                or repo.split("/")[0].lower() not in allowed
                or r.get("private")
                or r.get("gated")
                or hub.SKIP_RE.search(repo)
                or hub.SKIP_RE.search(" ".join(str(t) for t in r.get("tags") or []))
            ):
                continue
            seen.add(repo)
            rows.append({"repo": repo, "downloads": int(r.get("downloads") or 0)})
    rows.sort(key=lambda x: -x["downloads"])
    return rows


def _choose_best_vram_quant(files: list[dict], budget: int | None, repo: str) -> dict | None:
    """Pick the highest-fidelity single-file GGUF quant that fits inside GPU VRAM with >=2 parallel agent slots when possible."""
    for target_slots in (2, 1):
        for q in SCOUT_QUANTS:
            cand = hub.choose_file(files, budget=budget, quant=q, slots=target_slots)
            if cand and ( budget is None or capacity.model_bytes(cand["size"], target_slots) <= budget ):
                if hub._ollama_manifest_ok(repo, cand["quant"]):
                    return cand
    return None


def scout_and_pull(
    cfg: dict,
    dispatcher=None,
    tracks: tuple[str, ...] = ("coding", "frontier_research"),
    fresh_web: bool = True,
    allow_auto_pull: bool = True,
) -> dict:
    """Run a full Coding & Frontier-Research Model Scout pass:
      1. Research web reviews, strengths & benchmarks for installed `D:\\` models so agents immediately have dossiers.
      2. Search Hugging Face GGUF releases for Pareto-superior Coding & Frontier Research models that fit GPU VRAM.
      3. Research web reviews/benchmarks for top candidates.
      4. Automatically trigger `submit_pull` onto `D:\\` if `auto_pull` is enabled and a candidate beats the best
         installed track model by `>= min_pareto_gain`!"""
    global _scout_busy
    with _lock:
        if _scout_busy:
            return {"ok": True, "busy": True, **status(cfg)}
        _scout_busy = True

    try:
        settings = load_settings(cfg)
        st = _load_state()
        p = capacity.probe(cfg)
        vram_budget = capacity.vram_budget(cfg, p, nominal=True)
        web_on = bool(settings["web_reviews"] and (dispatcher._web() if dispatcher else True))

        # 1. Gather installed models
        installed = []
        if dispatcher is not None:
            installed = list((dispatcher.availability()["local"].get("info") or []))
        if not installed:
            for m in ram_cache.discover_models(cfg):
                if m.get("registered_in_ollama"):
                    installed.append({
                        "name": m["name"],
                        "size": m["size_bytes"],
                        "params": m["params"],
                        "caps": ["completion", "tools"],
                    })

        # Research & refresh dossiers for installed models
        best_installed_by_track = {"coding": 0.0, "frontier_research": 0.0}
        best_installed_name = {"coding": "", "frontier_research": ""}
        now = time.time()

        for m in installed:
            m_name = str(m.get("name") or "")
            if not m_name or "embed" in m_name.lower():
                continue
            d_key = _dossier_key(m_name)
            f = modelpick.facts(m)
            primary_track = "coding" if f["coder"] else "frontier_research"
            existing_dos = st["dossiers"].get(d_key)
            if not existing_dos or (fresh_web and now - float(existing_dos.get("researched_at") or 0) > 86400):
                dos = research_model_on_web(
                    cfg,
                    m_name,
                    track=primary_track,
                    size_bytes=int(m.get("size") or 0),
                    params_b=f["params"],
                    caps=m.get("caps") or ["completion", "tools"],
                    allow_web=web_on,
                    vram_budget_bytes=vram_budget,
                )
                st["dossiers"][d_key] = dos

            for tr in ("coding", "frontier_research"):
                sc = compute_pareto_score(
                    m_name,
                    int(m.get("size") or 0),
                    f["params"],
                    m.get("caps") or ["completion", "tools"],
                    tr,
                    vram_budget,
                    benchmarks=(st["dossiers"].get(d_key) or {}).get("benchmarks"),
                )
                if sc["fits_vram"] and "tools" in (m.get("caps") or ["tools"]):
                    if sc["pareto_score"] > best_installed_by_track[tr]:
                        best_installed_by_track[tr] = sc["pareto_score"]
                        best_installed_name[tr] = m_name

        # 2. Search Hugging Face for Coding & Frontier Research upgrades
        triggered_pulls: list[dict] = []
        for tr in tracks:
            if tr not in TRACKS:
                continue
            cand_list: list[dict] = []
            for row in _search_track_repos(tr)[:10]:
                repo = row["repo"]
                try:
                    desc = hub.describe(repo)
                except hub.HubError:
                    continue
                if desc.get("gated"):
                    continue
                # Skip if already installed
                if any(modelpick.same_model(repo, desc["params"], im["name"], modelpick.params_b(im["name"], im.get("params"))) for im in installed):
                    continue
                if desc["template_known"] and "tools" not in desc["caps"]:
                    continue
                f_choice = _choose_best_vram_quant(desc["files"], vram_budget, repo)
                if not f_choice:
                    continue
                ollama_nm = hub.ollama_name(repo, f_choice["quant"])
                if len(ollama_nm) > 96:
                    continue

                # Score & research web reviews for top viable upgrades
                pre_pareto = compute_pareto_score(
                    repo, f_choice["size"], desc["params"], desc["caps"], tr, vram_budget, created=desc["created"]
                )
                if not pre_pareto["fits_vram"]:
                    continue

                d_key = _dossier_key(repo)
                dos = st["dossiers"].get(d_key)
                if not dos or (fresh_web and len(cand_list) < 3 and now - float(dos.get("researched_at") or 0) > 86400):
                    dos = research_model_on_web(
                        cfg,
                        repo,
                        track=tr,
                        size_bytes=f_choice["size"],
                        params_b=desc["params"],
                        caps=desc["caps"],
                        created=desc["created"],
                        allow_web=web_on and len(cand_list) < 3,
                        vram_budget_bytes=vram_budget,
                    )
                    st["dossiers"][d_key] = dos

                pareto = dos["pareto"]
                gain = round(pareto["pareto_score"] - best_installed_by_track.get(tr, 0.0), 1)
                cand_entry = {
                    "track": tr,
                    "repo": repo,
                    "quant": f_choice["quant"],
                    "name": ollama_nm,
                    "file": f_choice["path"],
                    "size": f_choice["size"],
                    "size_gb": round(f_choice["size"] / GB, 2),
                    "params": round(desc["params"], 1),
                    "is_moe": pareto["is_moe"],
                    "active_params_b": pareto["active_params_b"],
                    "parallel_vram_slots": pareto["parallel_vram_slots"],
                    "pareto_score": pareto["pareto_score"],
                    "pareto_gain": gain,
                    "baseline_model": best_installed_name.get(tr) or "none",
                    "baseline_score": best_installed_by_track.get(tr, 0.0),
                    "downloads": desc["downloads"],
                    "created": desc["created"],
                    "caps": desc["caps"],
                    "benchmarks": dos.get("benchmarks") or {},
                    "strengths": dos.get("strengths") or [],
                    "review_highlights": dos.get("review_highlights") or [],
                    "sources": dos.get("sources") or [],
                    "why": (
                        f"[{TRACKS[tr]['label']}] {pareto['total_params_b']}B"
                        + (f" MoE ({pareto['active_params_b']}B active)" if pareto["is_moe"] else "")
                        + f" in {f_choice['quant']} ({round(f_choice['size'] / GB, 1)} GB) -> fits {pareto['parallel_vram_slots']} "
                        f"concurrent GPU VRAM agent slots (Pareto {pareto['pareto_score']} vs {best_installed_by_track.get(tr, 0.0)} "
                        f"on {best_installed_name.get(tr) or 'none'}). "
                        + (f"Strengths: {'; '.join((dos.get('strengths') or [])[:2])}." if dos.get("strengths") else "")
                    ),
                }
                cand_list.append(cand_entry)

            cand_list.sort(key=lambda c: (-c["pareto_score"], -c["downloads"]))
            st["candidates"][tr] = cand_list[:5]

            # 3. Auto-Pull onto D:\ when a clearly superior Coding or Frontier Research model is found!
            if (
                allow_auto_pull
                and dispatcher is not None
                and cand_list
                and settings["enabled"]
                and dispatcher._pc() != "off"
            ):
                top = cand_list[0]
                if top["pareto_gain"] >= settings["min_pareto_gain"] and hub.may_offer(top["repo"]):
                    d_free = hub.disk_free("D:\\") if os.path.isdir("D:\\") else None
                    if d_free is None or (d_free - top["size"]) >= settings["min_free_disk_gb"] * GB:
                        try:
                            hub_kind = TRACKS[tr]["hub_kind"]
                            task = dispatcher.submit_pull(
                                top["repo"],
                                top["quant"],
                                actor="dispatcher",
                                route="local",
                                why=top["why"],
                                kind=hub_kind,
                                auto_scout=bool(settings["auto_pull"]),
                            )
                            hub.offered(top["repo"], task["id"])
                            pull_rec = {
                                "at": time.time(),
                                "track": tr,
                                "repo": top["repo"],
                                "quant": top["quant"],
                                "name": top["name"],
                                "task_id": task["id"],
                                "auto_approved": bool(settings["auto_pull"]),
                                "pareto_score": top["pareto_score"],
                                "pareto_gain": top["pareto_gain"],
                            }
                            st["auto_pulls"].append(pull_rec)
                            st["auto_pulls"] = st["auto_pulls"][-40:]
                            triggered_pulls.append(pull_rec)
                            audit.log(
                                "model_scout.pull_triggered",
                                task["id"],
                                track=tr,
                                repo=top["repo"],
                                quant=top["quant"],
                                auto_approved=bool(settings["auto_pull"]),
                                pareto_gain=top["pareto_gain"],
                            )
                        except Exception as e:
                            st["last_error"] = f"Pull trigger for {top['repo']}: {e}"[:240]

        st["last_scout_at"] = time.time()
        if web_on:
            st["last_web_refresh_at"] = time.time()
        st["last_error"] = ""
        _save_state(st)
        return {"ok": True, "triggered_pulls": triggered_pulls, **status(cfg)}
    except Exception as e:
        st = _load_state()
        st["last_error"] = f"{e.__class__.__name__}: {e}"[:240]
        _save_state(st)
        return {"ok": False, "error": st["last_error"], **status(cfg)}
    finally:
        with _lock:
            _scout_busy = False


def on_model_pulled(cfg: dict | None, model_name: str, kind: str | None = None, allow_web: bool = True) -> None:
    """Hook called right after `_run_pull` downloads a new model onto `D:\\`:
      1. Harvests web reviews, benchmarks & strengths into the Model Intelligence Dossier so agents can use it at once.
      2. Pre-warms the new model from `D:\\` into Hot CPU RAM (`ram_cache.prefetch_async`)!"""
    def _bg():
        try:
            tr = "coding" if kind == "code" else "frontier_research"
            blobs = ram_cache.resolve_model_blobs(cfg, model_name)
            sz = sum(b.stat().st_size for b in blobs if b.is_file())
            dos = research_model_on_web(
                cfg,
                model_name,
                track=tr,
                size_bytes=sz,
                allow_web=allow_web,
            )
            with _lock:
                st = _load_state()
                st["dossiers"][_dossier_key(model_name)] = dos
                _save_state(st)
            ram_cache.prefetch_async(cfg, model_name)
        except Exception:
            pass

    threading.Thread(target=_bg, daemon=True, name="scout-post-pull").start()


# ---------------------------------------------------------------- Agent & Router Intelligence Injection
def dossier_bonus_points(model_name: str, kind: str) -> tuple[float, str | None]:
    """Optional bonus for `modelpick.score` when a web-researched dossier exists on disk (zero effect in unit tests with empty DATA)."""
    p = _state_path()
    if not p.is_file():
        return 0.0, None
    st = _load_state()
    dos = (st.get("dossiers") or {}).get(_dossier_key(model_name))
    if not isinstance(dos, dict):
        return 0.0, None
    pareto = dos.get("pareto") or {}
    pts = 0.0
    notes = []
    if pareto.get("is_moe") and pareto.get("fits_vram"):
        pts += 4.5
        notes.append(f"MoE {pareto.get('total_params_b')}B/{pareto.get('active_params_b')}B active")
    benches = dos.get("benchmarks") or {}
    if kind == "code":
        for bk in ("SWE-bench", "LiveCodeBench", "Aider", "HumanEval"):
            if bk in benches:
                pts += min(4.0, round(float(benches[bk]) / 22.0, 1))
                notes.append(f"{bk} {benches[bk]}%")
                break
    elif kind in ("reasoning", "general"):
        for bk in ("GPQA", "AIME", "MATH-500"):
            if bk in benches:
                pts += min(4.0, round(float(benches[bk]) / 22.0, 1))
                notes.append(f"{bk} {benches[bk]}%")
                break
    slots = int(pareto.get("parallel_vram_slots") or 0)
    if slots >= 4:
        pts += min(3.0, round(slots * 0.4, 1))
        notes.append(f"{slots} VRAM agent slots")
    return round(pts, 1), (", ".join(notes) if notes else None)


def agent_briefing_block(cfg: dict | None, executor: str, model_name: str, task_kind: str = "") -> str:
    """Concise web-researched model strengths, benchmarks & roster intelligence given directly to working agents."""
    if not _state_path().is_file():
        return ""
    settings = load_settings(cfg)
    if not settings.get("share_with_agents", True):
        return ""
    st = _load_state()
    dossiers = st.get("dossiers") or {}
    if not dossiers:
        return ""

    lines = ["[DISPATCHER MODEL INTELLIGENCE BRIEFING (Web-Researched Strengths & Benchmarks)]:"]
    my_dos = dossiers.get(_dossier_key(model_name)) if executor == "local" and model_name else None
    if my_dos:
        lines.append(f"- Your Active Model (`{model_name}`): {my_dos.get('agent_guidance') or ''}")
        if my_dos.get("caveats"):
            lines.append(f"- Execution Guidance: {my_dos['caveats'][0]}")

    # Also summarize top Coding & Frontier Research specialists available on D:\ / Hot CPU RAM
    specialists = []
    for d in list(dossiers.values())[:12]:
        if not isinstance(d, dict):
            continue
        m_nm = str(d.get("model") or "")
        if not m_nm or m_nm == model_name or "/" in m_nm and not m_nm.startswith("hf.co/") and ":" not in m_nm:
            continue
        par = d.get("pareto") or {}
        if not par.get("fits_vram"):
            continue
        bf = ", ".join((d.get("best_for") or [])[:2])
        specialists.append(
            f"`{m_nm}` ({par.get('total_params_b')}B, {par.get('parallel_vram_slots')} VRAM slots — {bf})"
        )
    if specialists:
        lines.append("- Hot D:\\ / RAM Specialist Roster: " + "; ".join(specialists[:4]))
    lines.append(f"- Full Web Review & Benchmark Atlas on disk: `{WORLD_INTEL_FILE}`")
    return "\n".join(lines)


def status(cfg: dict | None = None) -> dict:
    settings = load_settings(cfg)
    st = _load_state()
    with _lock:
        busy = _scout_busy
    dossiers_list = sorted(
        (st.get("dossiers") or {}).values(),
        key=lambda d: -float(((d or {}).get("pareto") or {}).get("pareto_score") or 0),
    )
    return {
        "busy": busy,
        "settings": settings,
        "last_scout_at": st.get("last_scout_at") or 0.0,
        "last_web_refresh_at": st.get("last_web_refresh_at") or 0.0,
        "last_error": st.get("last_error") or "",
        "world_intel_file": str(WORLD_INTEL_FILE),
        "tracks": TRACKS,
        "dossiers": dossiers_list[:24],
        "candidates": st.get("candidates") or {"coding": [], "frontier_research": []},
        "auto_pulls": (st.get("auto_pulls") or [])[-15:][::-1],
    }


def start(app) -> None:
    """Extension hook: start periodic background Coding & Frontier Research Model Scout."""
    global _started
    cfg = app.cfg if app else {}
    apply_to_cfg(cfg)
    with _lock:
        if _started:
            return
        _started = True

    def _loop():
        time.sleep(8.0)
        while True:
            try:
                s = load_settings(cfg)
                st = _load_state()
                due = (time.time() - float(st.get("last_scout_at") or 0)) >= float(s["interval_hours"]) * 3600.0
                if s.get("enabled") and (due or not st.get("dossiers")):
                    from . import dispatch
                    d = dispatch.get(cfg)
                    scout_and_pull(cfg, dispatcher=d, fresh_web=True, allow_auto_pull=True)
            except Exception:
                pass
            time.sleep(600.0)

    threading.Thread(target=_loop, daemon=True, name="model-scout-daemon").start()
