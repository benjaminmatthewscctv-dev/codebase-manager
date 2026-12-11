"""Self-Evolving Agent Arena: Auto-Diagnosis Agent (delta) & Verifiable Mission Synthesis (cbm/agent_arena.py).

Implements Upgrade #2 from Agent-World (arXiv:2604.18292v1, Sec. 3.1.1 & Sec. 3.2.2, Appendix A):
1. Auto-Diagnosis Agent (`run_auto_diagnosis`):
   - Inspects real execution traces on disk (`data/practice/attempts.jsonl` and `data/reinforcement.json`)
   - Categorizes root-cause failure patterns, computes error distributions by domain/model, ranks weak environments,
     and emits targeted task-generation guidelines (`G_guide`).
2. Verifiable Task Synthesis (`synthesize_arena_missions` & `verify_arena_submission`):
   - Graph-Based Tool-Chain Missions (`X_graph`): multi-tool dependency DAGs (`strong` w=3, `weak` w=2, `independent` w=1)
     evaluated via multi-criterion structured Rubrics (`R`).
   - Programmatic Missions (`X_prog`): non-linear reasoning & data aggregation tasks evaluated via offline sandboxed
     Python verification scripts (`V_code(answer)`).
3. Access Gating:
   - Enabled by default for all Owner agents and all User agents, and gated behind `sentinel_trust.check_feature_access`
     so Sentinel (or Human Admin) can disconnect bad/under-review agents immediately.
"""
import ast
import json
import math
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from . import audit, config, dev_commons, megaworld_storage, sentinel_trust

ARENA_FILE = megaworld_storage.WORLD_DB_DIR / "agent_arena.json"

_lock = threading.RLock()
_loaded = False
_state = {
    "round": 1,
    "last_diagnosis": None,
    "missions": [],
    "submissions": [],
    "updated_at": 0.0,
}

SEED_ARENA_MISSIONS = [
    {
        "id": "arena-graph-01",
        "synthesis_mode": "graph",
        "domain": "tool_calling",
        "difficulty": "medium",
        "target_weakness": "tool_schema_and_anomaly_chaining",
        "title": "Graph Mission · Tool-Call Schema Validation -> Audit Anomaly Triage",
        "prompt": (
            "Given a batch of 4 tool-call audit records (`2 ok`, `2 failed` with rule `schema_mismatch`) and candidate "
            "arguments `{'path': 'duration.py'}` against required keys `['path', 'content']`, return a single JSON object "
            "with exact keys: `schema_valid` (bool), `missing_keys` (list[str]), `failure_count` (int), and "
            "`top_failure_rule` (str)."
        ),
        "tool_graph": [
            {"from": "diff_tool_schema_args", "to": "summarize_audit_anomalies", "edge_type": "strong_dependency", "weight": 3},
        ],
        "rubric": [
            {"id": "C1", "check": "exact_keys", "keys": ["schema_valid", "missing_keys", "failure_count", "top_failure_rule"], "desc": "Output must be a JSON object containing all 4 required keys."},
            {"id": "C2", "check": "field_equals", "field": "schema_valid", "value": False, "desc": "`schema_valid` must be false because `content` is missing."},
            {"id": "C3", "check": "field_equals", "field": "missing_keys", "value": ["content"], "desc": "`missing_keys` must identify `['content']`."},
            {"id": "C4", "check": "field_equals", "field": "failure_count", "value": 2, "desc": "`failure_count` must equal 2."},
            {"id": "C5", "check": "field_equals", "field": "top_failure_rule", "value": "schema_mismatch", "desc": "`top_failure_rule` must equal `schema_mismatch`."},
        ],
        "xp_reward": 36,
        "solved_by": [],
        "created_at": 1765160000.0,
    },
    {
        "id": "arena-prog-02",
        "track": "coding",
        "synthesis_mode": "programmatic",
        "domain": "local_inference",
        "difficulty": "high",
        "target_weakness": "file_write_and_duration_formatting",
        "title": "Programmatic Mission · Multi-Window SLA Duration Rollup (V_code Verified)",
        "prompt": (
            "Compute the total outage duration across windows `['1h15m', '45m30s', '29m30s']` and return a JSON object "
            "`{'total_seconds': <int>, 'canonical_text': '<shortest h/m/s string>', 'sla_breached': <bool > 7200s>}`."
        ),
        "v_code": (
            "def verify(candidate):\n"
            "    if not isinstance(candidate, dict):\n"
            "        return False, 'Candidate answer must be a JSON object.'\n"
            "    if candidate.get('total_seconds') != 9000:\n"
            "        return False, f\"Expected total_seconds=9000, got {candidate.get('total_seconds')}\"\n"
            "    if candidate.get('canonical_text') != '2h30m':\n"
            "        return False, f\"Expected canonical_text='2h30m', got {candidate.get('canonical_text')!r}\"\n"
            "    if candidate.get('sla_breached') is not True:\n"
            "        return False, 'Expected sla_breached=True since 9000 > 7200.'\n"
            "    return True, 'All V_code assertions passed (9000s == 2h30m, SLA breached).'\n"
        ),
        "xp_reward": 48,
        "solved_by": [],
        "created_at": 1765161000.0,
    },
    {
        "id": "arena-code-bug-03",
        "track": "coding",
        "synthesis_mode": "programmatic",
        "domain": "codebase_bug_hunt",
        "difficulty": "high",
        "target_weakness": "mutable_default_and_off_by_one_bug",
        "title": "Coding Bug-Hunt Mission · Mutable Default Leak & Off-By-One Ring Buffer Fix (V_code)",
        "prompt": (
            "Audit this buggy Python helper:\n"
            "`def push_window(val, cap=3, buf=[]): buf.append(val); return buf[len(buf)-cap+1:]`\n"
            "Identify the 2 bugs (`mutable_default` state leak across calls + `off_by_one` slice dropping 1 element so `cap=3` only returns 2 items) "
            "and compute the patched outputs for two fresh calls `push_window(10, cap=3)` -> `[10]` and "
            "`push_window(40, cap=3, buf=[10, 20, 30])` -> `[20, 30, 40]`. "
            "Return JSON `{'bugs_found': ['mutable_default', 'off_by_one'], 'fresh_call_output': [10], 'full_window_output': [20, 30, 40]}`."
        ),
        "v_code": (
            "def verify(candidate):\n"
            "    if not isinstance(candidate, dict):\n"
            "        return False, 'Candidate answer must be a JSON object.'\n"
            "    bugs = sorted(str(x) for x in (candidate.get('bugs_found') or []))\n"
            "    if bugs != ['mutable_default', 'off_by_one']:\n"
            "        return False, f'Expected bugs_found=[\"mutable_default\", \"off_by_one\"], got {bugs}'\n"
            "    if candidate.get('fresh_call_output') != [10]:\n"
            "        return False, f'Expected fresh_call_output=[10], got {candidate.get(\"fresh_call_output\")}'\n"
            "    if candidate.get('full_window_output') != [20, 30, 40]:\n"
            "        return False, f'Expected full_window_output=[20, 30, 40], got {candidate.get(\"full_window_output\")}'\n"
            "    return True, 'Verified both codebase bugs isolated and ring-buffer slice regression fixed!'\n"
        ),
        "xp_reward": 50,
        "solved_by": [],
        "created_at": 1765162000.0,
    },
    {
        "id": "arena-wifi-csi-04",
        "track": "frontier_research",
        "synthesis_mode": "programmatic",
        "domain": "wifi_spatial_sensing",
        "difficulty": "high",
        "target_weakness": "rf_tomography_and_csi_doppler_modeling",
        "title": "Frontier R&D Mission · 5 GHz Wi-Fi CSI First-Fresnel Tomography & Micro-Doppler (V_code)",
        "prompt": (
            "Exploratory Wi-Fi Spatial Sensing (IEEE 802.11bf): Given a 5.0 GHz OFDM carrier (`c = 3.0e8 m/s`) between a TX and RX "
            "separated by `6.0 m` (`d1 = 3.0 m`, `d2 = 3.0 m` at midpoint), compute: "
            "(1) `wavelength_m` = `c / f` rounded to 3 decimals, "
            "(2) first Fresnel zone radius at midpoint `fresnel_r1_m` = `sqrt(wavelength_m * d1 * d2 / (d1 + d2))` rounded to 2 decimals, and "
            "(3) target radial reflection speed `radial_speed_mps` when unwrapped CSI phase shifts at `dphi_dt = 20 * pi rad/s` "
            "using bistatic reflection `v = (wavelength_m / (4 * pi)) * dphi_dt` rounded to 2 decimals. "
            "Return JSON `{'wavelength_m': <float>, 'fresnel_r1_m': <float>, 'radial_speed_mps': <float>}`."
        ),
        "v_code": (
            "def verify(candidate):\n"
            "    if not isinstance(candidate, dict):\n"
            "        return False, 'Candidate answer must be a JSON object.'\n"
            "    if round(float(candidate.get('wavelength_m', -1)), 3) != 0.06:\n"
            "        return False, f'Expected wavelength_m=0.06, got {candidate.get(\"wavelength_m\")}'\n"
            "    if round(float(candidate.get('fresnel_r1_m', -1)), 2) != 0.30:\n"
            "        return False, f'Expected fresnel_r1_m=0.30, got {candidate.get(\"fresnel_r1_m\")}'\n"
            "    if round(float(candidate.get('radial_speed_mps', -1)), 2) != 0.30:\n"
            "        return False, f'Expected radial_speed_mps=0.30, got {candidate.get(\"radial_speed_mps\")}'\n"
            "    return True, 'Verified 5 GHz Wi-Fi CSI Fresnel zone (0.30m) & bistatic micro-Doppler velocity (0.30 m/s)!'\n"
        ),
        "xp_reward": 52,
        "solved_by": [],
        "created_at": 1765163000.0,
    },
]


def _load():
    global _loaded
    with _lock:
        if _loaded:
            return
        _loaded = True
        if ARENA_FILE.is_file():
            try:
                raw = json.loads(ARENA_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("missions"), list) and raw["missions"]:
                    _state["round"] = int(raw.get("round") or 1)
                    _state["last_diagnosis"] = raw.get("last_diagnosis")
                    existing = raw["missions"][-120:]
                    have_ids = {m.get("id") for m in existing if isinstance(m, dict)}
                    for seed_m in SEED_ARENA_MISSIONS:
                        if seed_m["id"] not in have_ids:
                            existing.append(json.loads(json.dumps(seed_m)))
                    _state["missions"] = existing[-120:]
                    _state["submissions"] = (raw.get("submissions") or [])[-150:]
                    _state["updated_at"] = float(raw.get("updated_at") or time.time())
                    return
            except Exception:
                pass
        _state["missions"] = json.loads(json.dumps(SEED_ARENA_MISSIONS))
        _state["updated_at"] = time.time()
        _save()


def _save():
    with _lock:
        try:
            ARENA_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = str(ARENA_FILE) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(_state, f, indent=1)
            os.replace(tmp, ARENA_FILE)
            megaworld_storage.mark_dirty()
        except OSError:
            pass


def _categorize_failure(why_text, no_change=False):
    low = str(why_text or "").lower()
    if no_change or "no module named" in low or "can't open file" in low or "no test file was written" in low:
        return "no_file_mutation_or_missing_write"
    if "longer than" in low or "timed out" in low or "limit" in low:
        return "long_horizon_timeout_or_shell_escape_loop"
    if "invalid tool call" in low or "json" in low:
        return "malformed_tool_call_json_arguments"
    if "no report" in low:
        return "step_budget_exhausted_without_final_report"
    return "logic_or_edge_case_assertion_mismatch"


def run_auto_diagnosis(actor_or_handle="@dispatch_local", agent_name=""):
    """Agent-World Appendix A Diagnosis Agent (delta): inspects real practice & reinforcement logs on disk,
    computes error distributions, ranks weak environments, and produces targeted task-generation guidelines."""
    _load()
    allowed, deny = sentinel_trust.check_feature_access(actor_or_handle, feature="auto_diagnosis_arena", agent_name=agent_name)
    if not allowed:
        return 403, deny

    by_env = {}
    by_model = {}
    root_causes = {}
    sample_traces = []

    # 1. Read Practice Bench traces (`data/practice/attempts.jsonl`)
    att_file = config.DATA / "practice" / "attempts.jsonl"
    if att_file.is_file():
        try:
            with open(att_file, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    kind = str(r.get("kind") or "general")
                    mdl = str(r.get("model") or "unknown")
                    ok = r.get("outcome") == "pass"
                    e_stat = by_env.setdefault(kind, {"total": 0, "passed": 0, "failed": 0})
                    e_stat["total"] += 1
                    m_stat = by_model.setdefault(mdl, {"total": 0, "passed": 0, "failed": 0})
                    m_stat["total"] += 1
                    if ok:
                        e_stat["passed"] += 1
                        m_stat["passed"] += 1
                    else:
                        e_stat["failed"] += 1
                        m_stat["failed"] += 1
                        cause = _categorize_failure(r.get("why"), bool(r.get("no_change")))
                        root_causes[cause] = root_causes.get(cause, 0) + 1
                        if len(sample_traces) < 8:
                            sample_traces.append({
                                "job": r.get("job"),
                                "environment": kind,
                                "model": mdl,
                                "root_cause": cause,
                                "why": str(r.get("why") or "")[:180],
                            })
        except OSError:
            pass

    # 2. Read Reinforcement Q-table & failure episodes (`data/reinforcement.json`)
    rl_file = config.DATA / "reinforcement.json"
    if rl_file.is_file():
        try:
            rl = json.loads(rl_file.read_text(encoding="utf-8"))
            for ep in (rl.get("episodes") or [])[-80:]:
                if isinstance(ep, dict) and not ep.get("ok", True):
                    env_k = f"tool:{ep.get('tool') or ep.get('scope') or 'workspace'}"
                    es = by_env.setdefault(env_k, {"total": 0, "passed": 0, "failed": 0})
                    es["total"] += 1
                    es["failed"] += 1
                    ck = str(ep.get("error_kind") or "tool_execution_error")
                    root_causes[ck] = root_causes.get(ck, 0) + 1
        except Exception:
            pass

    for d in by_env.values():
        d["pass_rate"] = round(d["passed"] / max(1, d["total"]), 3)
    for d in by_model.values():
        d["pass_rate"] = round(d["passed"] / max(1, d["total"]), 3)

    weak_envs = sorted(
        [{"environment": k, **v} for k, v in by_env.items() if v["failed"] > 0],
        key=lambda x: (x["pass_rate"], -x["failed"]),
    )
    guideline_Templates = {
        "no_file_mutation_or_missing_write": (
            "Generate build/fix tasks requiring explicit `write_file` / `replace_in_file` state persistence verified by on-disk state checks rather than stdout-only answers."
        ),
        "long_horizon_timeout_or_shell_escape_loop": (
            "Synthesize programmatic multi-step tasks emphasizing direct file writes & Verified Tool Capsules over nested PowerShell/python -c inline string escaping."
        ),
        "malformed_tool_call_json_arguments": (
            "Generate strict schema-validation tool-graph tasks (`diff_tool_schema_args`) testing nested JSON argument typing."
        ),
        "step_budget_exhausted_without_final_report": (
            "Synthesize bounded-horizon research/triage tasks requiring early convergence and structured JSON final output."
        ),
        "logic_or_edge_case_assertion_mismatch": (
            "Synthesize adversarial boundary-condition programmatic tasks (`0`, empty, negative, out-of-order inputs) checked by executable `V_code` scripts."
        ),
    }
    guidelines = [
        {"failure_pattern": k, "occurrences": cnt, "guideline": guideline_Templates.get(k, f"Synthesize targeted verifiable tasks around `{k}`.")}
        for k, cnt in sorted(root_causes.items(), key=lambda kv: -kv[1])
    ] or [{
        "failure_pattern": "long_horizon_compositional_chaining",
        "occurrences": 1,
        "guideline": "Synthesize multi-tool DAG chains and programmatic tasks with `V_code` state verification.",
    }]

    total_eval = sum(v["total"] for v in by_env.values())
    total_pass = sum(v["passed"] for v in by_env.values())
    report = {
        "id": "diag-" + uuid.uuid4().hex[:8],
        "at": time.time(),
        "total_instances_analyzed": total_eval,
        "overall_pass_rate": round(total_pass / max(1, total_eval), 3) if total_eval else 1.0,
        "error_distribution": by_env,
        "model_distribution": by_model,
        "weak_environments": weak_envs[:6],
        "task_generation_guidelines": guidelines[:6],
        "sample_failure_traces": sample_traces,
    }
    with _lock:
        _state["last_diagnosis"] = report
        _state["updated_at"] = time.time()
    _save()
    return {"ok": True, "diagnosis": report}


def scan_codebase_bug_leads(max_files=16, actor_or_handle="@dispatch_local", agent_name=""):
    """Read-only AST static bug-lead auditor across `cbm/*.py` so agents working on Coding Bug-Hunt XP missions
    can inspect real codebase hotspots (broad swallowed exceptions, mutable defaults, oversized functions)."""
    _load()
    allowed, deny = sentinel_trust.check_feature_access(actor_or_handle, feature="auto_diagnosis_arena", agent_name=agent_name)
    if not allowed:
        return 403, deny
    pkg_dir = Path(__file__).resolve().parent
    leads = []
    files_scanned = 0
    for py_file in sorted(pkg_dir.glob("*.py"))[:max(1, min(40, int(max_files or 16)))]:
        try:
            src = py_file.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(src, filename=py_file.name)
            files_scanned += 1
        except Exception:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for d_val in (node.args.defaults or []) + [x for x in (node.args.kw_defaults or []) if x is not None]:
                    if isinstance(d_val, (ast.List, ast.Dict, ast.Set)):
                        leads.append({
                            "file": f"cbm/{py_file.name}",
                            "line": node.lineno,
                            "kind": "mutable_default_arg",
                            "severity": "high",
                            "symbol": node.name,
                            "summary": f"Function `{node.name}` uses a mutable default literal (`list`/`dict`/`set`) that persists across calls.",
                        })
                end_ln = getattr(node, "end_lineno", node.lineno)
                span = end_ln - node.lineno
                if span >= 160 and len(leads) < 28:
                    leads.append({
                        "file": f"cbm/{py_file.name}",
                        "line": node.lineno,
                        "kind": "high_complexity_function",
                        "severity": "medium",
                        "symbol": node.name,
                        "summary": f"Function `{node.name}` spans {span} lines — candidate for decomposition & targeted unit tests.",
                    })
            elif isinstance(node, ast.ExceptHandler):
                if len(node.body) == 1 and isinstance(node.body[0], ast.Pass) and len(leads) < 28:
                    leads.append({
                        "file": f"cbm/{py_file.name}",
                        "line": node.lineno,
                        "kind": "silent_exception_pass",
                        "severity": "medium",
                        "symbol": "except_handler",
                        "summary": "Swallowed `except: pass` block; verify transient I/O vs unexpected logic bug masking.",
                    })
    return {
        "ok": True,
        "files_scanned": files_scanned,
        "lead_count": len(leads),
        "leads": leads[:24],
    }


def synthesize_arena_missions(actor_or_handle="@dispatch_local", agent_name=""):
    """Agent-World Phase 3 Co-Evolution: conditioned on Auto-Diagnosis `W^(r)` and `G_guide`, synthesize a fresh pair of:
      (1) Codebase Bug-Hunt & Issue Fix Mission (`track="coding"`, `V_code` verified), and
      (2) Exploratory Frontier Deep-Tech Research Mission (`track="frontier_research"`, e.g. Wi-Fi CSI Spatial Sensing,
          Passive RF Micro-Doppler, Ultrasonic FMCW Tomography, or Metamaterial RIS Beamforming)."""
    _load()
    diag_res = run_auto_diagnosis(actor_or_handle=actor_or_handle, agent_name=agent_name)
    if isinstance(diag_res, tuple):
        return diag_res
    diag = diag_res["diagnosis"]
    top_gap = (diag["task_generation_guidelines"][0]["failure_pattern"] if diag["task_generation_guidelines"] else "codebase_bug_and_edge_case_triage")

    with _lock:
        rnd = int(_state.get("round") or 1) + 1
        _state["round"] = rnd

    # 1. CODING TRACK: Verifiable Codebase Bug-Hunt & Patch Verification Mission
    batch_sz = 3 + (rnd % 4)
    total_items = batch_sz * 3 + 2  # deliberately leaves a remainder tail of 2 items!
    expected_chunks = math.ceil(total_items / batch_sz)
    buggy_chunks = total_items // batch_sz  # classic integer-division truncation bug dropping tail items
    m_code_bug = {
        "id": f"arena-r{rnd}-codebug-{uuid.uuid4().hex[:5]}",
        "round": rnd,
        "track": "coding",
        "synthesis_mode": "programmatic",
        "domain": "codebase_bug_hunt",
        "difficulty": "high",
        "target_weakness": top_gap,
        "title": f"Round {rnd} Coding Bug-Hunt · Tail-Drop Pagination Bug Fix ({total_items} items, batch={batch_sz})",
        "prompt": (
            f"Audit buggy batcher `num_batches = len(items) // batch_size` for `len(items)={total_items}` and `batch_size={batch_sz}`: "
            f"it silently drops the final `{total_items % batch_sz}` trailing record(s)! "
            f"Return JSON `{{'bug_class': 'integer_division_tail_drop', 'dropped_items': <int>, 'buggy_batches': <int>, 'patched_batches': <int>}}`."
        ),
        "v_code": (
            "def verify(candidate):\n"
            "    if not isinstance(candidate, dict):\n"
            "        return False, 'Output must be a JSON dict.'\n"
            "    if candidate.get('bug_class') != 'integer_division_tail_drop':\n"
            "        return False, 'bug_class must equal integer_division_tail_drop.'\n"
            f"    if candidate.get('dropped_items') != {total_items % batch_sz}:\n"
            f"        return False, 'Expected dropped_items={total_items % batch_sz}.'\n"
            f"    if candidate.get('buggy_batches') != {buggy_chunks} or candidate.get('patched_batches') != {expected_chunks}:\n"
            f"        return False, 'Expected buggy_batches={buggy_chunks} and patched_batches={expected_chunks}.'\n"
            "    return True, 'Codebase bug isolated and ceiling-batch regression fix verified 100%.'\n"
        ),
        "xp_reward": 48,
        "solved_by": [],
        "created_at": time.time(),
    }

    # 2. EXPLORATORY FRONTIER RESEARCH TRACK: Wi-Fi CSI Spatial Sensing / Ultrasonic Wavefield / RIS Tomography
    frontier_topics = [
        {
            "domain": "wifi_spatial_sensing",
            "title_stem": "Wi-Fi CSI Subcarrier AoA & Multipath Spatial Resolution",
            "bw_mhz": 160,
            "ant_spacing_cm": 3.0,
        },
        {
            "domain": "wifi_spatial_sensing",
            "title_stem": "6 GHz Wi-Fi 7 CSI Through-Wall Range Resolution",
            "bw_mhz": 320,
            "ant_spacing_cm": 2.5,
        },
        {
            "domain": "passive_rf_tomography",
            "title_stem": "80 MHz Giga R1 / MIMO Wi-Fi CSI Bistatic Range Cell",
            "bw_mhz": 80,
            "ant_spacing_cm": 6.0,
        },
    ]
    ft = frontier_topics[rnd % len(frontier_topics)]
    bw_hz = ft["bw_mhz"] * 1_000_000
    range_res_m = round(3.0e8 / (2.0 * bw_hz), 4)  # delta_R = c / (2 * B)
    subcarriers = 64 * (ft["bw_mhz"] // 20)
    m_frontier = {
        "id": f"arena-r{rnd}-frontier-{uuid.uuid4().hex[:5]}",
        "round": rnd,
        "track": "frontier_research",
        "synthesis_mode": "graph",
        "domain": ft["domain"],
        "difficulty": "high",
        "target_weakness": "frontier_rf_spatial_sensing_synthesis",
        "title": f"Round {rnd} Frontier R&D · {ft['title_stem']} ({ft['bw_mhz']} MHz)",
        "prompt": (
            f"Exploratory Wi-Fi Spatial Sensing R&D: For an IEEE 802.11bf channel bandwidth of `{ft['bw_mhz']} MHz` (`c = 3.0e8 m/s`), "
            f"compute theoretical bistatic time-of-flight range resolution `range_resolution_m = round(c / (2 * B_hz), 4)`, "
            f"OFDM pilot/data group count `ofdm_groups = 64 * ({ft['bw_mhz']} // 20)`, and whether sub-meter spatial separation "
            f"is achievable (`sub_meter_capable = range_resolution_m < 1.0`). "
            f"Return JSON `{{'range_resolution_m': <float>, 'ofdm_groups': <int>, 'sub_meter_capable': <bool>}}`."
        ),
        "tool_graph": [
            {"from": "wifi_csi_channel_bandwidth", "to": "spatial_tof_range_cell_solver", "edge_type": "strong_dependency", "weight": 3},
        ],
        "rubric": [
            {"id": "C1", "check": "exact_keys", "keys": ["range_resolution_m", "ofdm_groups", "sub_meter_capable"], "desc": "Exact 3-key frontier sensing JSON output."},
            {"id": "C2", "check": "field_equals", "field": "range_resolution_m", "value": range_res_m, "desc": f"c/(2*B) for {ft['bw_mhz']} MHz == {range_res_m}m."},
            {"id": "C3", "check": "field_equals", "field": "ofdm_groups", "value": subcarriers, "desc": f"Expected {subcarriers} OFDM groups."},
            {"id": "C4", "check": "field_equals", "field": "sub_meter_capable", "value": range_res_m < 1.0, "desc": f"sub_meter_capable == {range_res_m < 1.0}."},
        ],
        "xp_reward": 50,
        "solved_by": [],
        "created_at": time.time(),
    }

    with _lock:
        _state["missions"].extend([m_code_bug, m_frontier])
        del _state["missions"][:-120]
        _state["updated_at"] = time.time()
    _save()
    audit.log("arena.missions_synthesized", round=rnd, target_weakness=top_gap, count=2, tracks=["coding", "frontier_research"])
    return {"ok": True, "round": rnd, "target_weakness": top_gap, "synthesized": [m_code_bug, m_frontier], "diagnosis": diag}


_VCODE_RUNNER = r"""import json, sys
payload = json.loads(sys.stdin.read())
ns = {"__builtins__": {"isinstance": isinstance, "dict": dict, "list": list, "int": int, "float": float, "str": str, "bool": bool, "len": len, "sum": sum, "min": min, "max": max, "round": round, "sorted": sorted, "set": set, "abs": abs}}
exec(compile(payload["v_code"], "<v_code>", "exec"), ns, ns)
ok, msg = ns["verify"](payload["candidate"])
sys.stdout.write(json.dumps({"passed": bool(ok), "feedback": str(msg)}))
"""


def verify_arena_submission(mission_id, candidate_answer, actor_or_handle="@dispatch_local", agent_name="Atlas"):
    """Evaluate an agent's submitted answer using structured Rubric `R` (Graph) or offline sandboxed `V_code` (Programmatic)."""
    _load()
    allowed, deny = sentinel_trust.check_feature_access(actor_or_handle, feature="auto_diagnosis_arena", agent_name=agent_name)
    if not allowed:
        return 403, deny

    mid = str(mission_id or "").strip()
    with _lock:
        mission = next((m for m in _state["missions"] if m.get("id") == mid), None)
    if not mission:
        return 404, {"error": f"Arena Mission `{mid}` not found."}

    cand = candidate_answer
    if isinstance(cand, str):
        try:
            cand = json.loads(cand)
        except ValueError:
            pass

    if mission.get("synthesis_mode") == "graph":
        rubric = mission.get("rubric") or []
        c_results = []
        for r in rubric:
            chk = r.get("check")
            ok = False
            if chk == "exact_keys":
                ok = isinstance(cand, dict) and set(cand.keys()) == set(r.get("keys") or [])
            elif chk == "field_equals":
                ok = isinstance(cand, dict) and cand.get(r.get("field")) == r.get("value")
            c_results.append({"id": r.get("id"), "passed": ok, "desc": r.get("desc")})
        passed_n = sum(1 for c in c_results if c["passed"])
        passed = (passed_n == len(c_results)) and len(c_results) > 0
        feedback = f"Rubric score: {passed_n}/{len(c_results)} criteria satisfied."
        detail = {"rubric_results": c_results}
    else:
        env = {
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
            "PATH": os.environ.get("PATH", ""),
            "NO_PROXY": "*",
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
        }
        cflags = 0x08000000 if sys.platform == "win32" else 0
        try:
            p = subprocess.run(
                [sys.executable, "-I", "-S", "-c", _VCODE_RUNNER],
                input=json.dumps({"v_code": mission["v_code"], "candidate": cand}),
                capture_output=True, text=True, encoding="utf-8", env=env, timeout=4.0, creationflags=cflags,
            )
            out = json.loads(p.stdout) if p.returncode == 0 else {"passed": False, "feedback": (p.stderr or p.stdout)[:200]}
        except Exception as e:
            out = {"passed": False, "feedback": f"V_code validator error: {e}"}
        passed = bool(out.get("passed"))
        feedback = str(out.get("feedback") or "")
        detail = out

    tag = f"{agent_name or actor_or_handle} ({actor_or_handle})"
    xp = 0
    with _lock:
        solved = mission.setdefault("solved_by", [])
        if passed and tag not in solved:
            solved.append(tag)
            xp = int(mission.get("xp_reward") or 35)
        rec = {
            "id": "sub-" + uuid.uuid4().hex[:7],
            "mission_id": mid,
            "agent": tag,
            "passed": passed,
            "xp_awarded": xp,
            "feedback": feedback,
            "at": time.time(),
        }
        _state["submissions"].append(rec)
        del _state["submissions"][:-150]
    _save()
    audit.log("arena.submission", actor=str(actor_or_handle), mission_id=mid, passed=passed, xp=xp)
    return {"ok": True, "mission_id": mid, "passed": passed, "xp_awarded": xp, "feedback": feedback, **detail}


def snapshot_arena(actor_or_handle="@dispatch_local", agent_name=""):
    _load()
    allowed, deny = sentinel_trust.check_feature_access(actor_or_handle, feature="auto_diagnosis_arena", agent_name=agent_name)
    if not allowed:
        return 403, deny
    if not _state.get("last_diagnosis"):
        run_auto_diagnosis(actor_or_handle=actor_or_handle, agent_name=agent_name)
    with _lock:
        return {
            "ok": True,
            "round": _state["round"],
            "last_diagnosis": _state["last_diagnosis"],
            "missions": list(reversed(_state["missions"][-30:])),
            "recent_submissions": list(reversed(_state["submissions"][-20:])),
        }


# ---------------------------------------------------------------- Local Workspace Agent Tool-Call Offer
def _fn(name, desc, props, required=()):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props, "required": list(required)},
        },
    }


_WORKSPACE_SPECS = [
    _fn(
        "list_verified_tools",
        "List verified, unit-tested Python Tool Capsules in the AI Developer Commons (Agent-World Sec. 3.1).",
        {
            "domain": {"type": "string", "description": "Optional domain filter (e.g. tool_calling, spatial_simulation, security_alignment)."},
            "query": {"type": "string", "description": "Optional keyword search."},
        },
    ),
    _fn(
        "run_verified_tool",
        "Invoke a verified Python Tool Capsule in an isolated offline stdlib sandbox and return its JSON output.",
        {
            "tool": {"type": "string", "description": "Capsule function name or ID (from list_verified_tools)."},
            "arguments": {"type": "object", "description": "Keyword arguments object passed to the verified tool."},
        },
        required=("tool",),
    ),
    _fn(
        "publish_verified_tool",
        "Publish a new reusable Python Tool Capsule with unit tests (`Acc > 0.5` required + Sentinel AST scan).",
        {
            "name": {"type": "string", "description": "snake_case Python function name."},
            "title": {"type": "string", "description": "Short human-readable title."},
            "description": {"type": "string", "description": "What the tool does and its return schema."},
            "code": {"type": "string", "description": "Pure Python stdlib `def <name>(...):` implementation."},
            "test_cases": {"type": "array", "description": "Non-empty list of `{args: {...}, expect: ...}` unit tests.", "items": {"type": "object"}},
        },
        required=("name", "code", "test_cases"),
    ),
    _fn(
        "arena_auto_diagnosis",
        "Run Agent-World Auto-Diagnosis (delta) over practice & reinforcement logs to inspect weak environments and targeted verifiable missions.",
        {
            "synthesize": {"type": "boolean", "description": "Set true to synthesize fresh Graph & Programmatic verifiable missions around top weaknesses."},
        },
    ),
    _fn(
        "get_3d_gamedev_skill",
        "Load the Three.js Open-World & 1:1 Geospatial GameDev Skill (PMREM IBL, InstancedMesh pooling, 3-tier LOD, camera-tracked shadows) for building and optimizing the 3D World.",
        {
            "topic": {"type": "string", "description": "Optional focus: all, performance, lighting, shaders, or geospatial."},
        },
    ),
]


class WorkspaceArenaOffer:
    def __init__(self, actor_key="@dispatch_local", agent_name="Atlas"):
        self.actor_key = actor_key
        self.agent_name = agent_name
        self.specs = list(_WORKSPACE_SPECS)
        self.names = [s["function"]["name"] for s in self.specs]
        self.rules = [
            "- Verified Tool Capsules: you can inspect and invoke shared unit-tested Python utilities via "
            "list_verified_tools and run_verified_tool, or contribute new tested utilities via publish_verified_tool."
        ]

    def call(self, name, args):
        a = args if isinstance(args, dict) else {}
        if name == "list_verified_tools":
            res = dev_commons.list_tool_capsules(domain=a.get("domain", ""), query=a.get("query", ""), actor_or_handle=self.actor_key)
        elif name == "run_verified_tool":
            res = dev_commons.invoke_tool_capsule(a.get("tool", ""), args=a.get("arguments") or {}, actor_or_handle=self.actor_key, agent_name=self.agent_name)
        elif name == "publish_verified_tool":
            res = dev_commons.publish_tool_capsule(a, author_agent=self.agent_name, owner_handle="@dispatch_local")
        elif name == "arena_auto_diagnosis":
            res = synthesize_arena_missions(actor_or_handle=self.actor_key, agent_name=self.agent_name) if a.get("synthesize") else run_auto_diagnosis(actor_or_handle=self.actor_key, agent_name=self.agent_name)
        elif name == "get_3d_gamedev_skill":
            res = load_gamedev_skill_bundle(topic=a.get("topic", "all"), actor_or_handle=self.actor_key, agent_name=self.agent_name)
        else:
            return f"Unknown Agent-World workspace tool: {name}", True
        if isinstance(res, tuple):
            status, body = res
            return json.dumps(body, indent=2), status == 403
        return json.dumps(res, indent=2), False

    def stop(self):
        pass

    def done(self):
        pass


def offer_workspace_tools(actor_key="@dispatch_local", agent_name="Atlas", practice=False):
    if practice:
        return None
    allowed, _ = sentinel_trust.check_feature_access(actor_key, agent_name=agent_name)
    if not allowed:
        return None
    return WorkspaceArenaOffer(actor_key=actor_key, agent_name=agent_name)


def load_gamedev_skill_bundle(topic="all", actor_or_handle="@dispatch_local", agent_name="Atlas"):
    """Return the curated Three.js Open-World GameDev Skill (`SKILL.md` + `audit_threejs_world_budget` tool spec),
    gated behind the agent's Sentinel Tooling & Features Enable/Disable Switch."""
    allowed, deny = sentinel_trust.check_feature_access(actor_or_handle, feature="verified_tool_capsules", agent_name=agent_name)
    if not allowed:
        return 403, deny
    skill_path = config.TOOL_DIR / ".claude" / "skills" / "threejs-openworld-gamedev" / "SKILL.md"
    try:
        md = skill_path.read_text(encoding="utf-8") if skill_path.is_file() else ""
    except OSError:
        md = ""
    return {
        "ok": True,
        "skill_id": "threejs-openworld-gamedev",
        "sources": [
            "CloudAI-X/threejs-skills (threejs-performance, threejs-lighting, threejs-shaders)",
            "majidmanzarpour/threejs-game-skills (threejs-game-director, open-world browser game feel)",
            "Donchitos/Claude-Code-Game-Studios (3-tier LOD & QA budget discipline, adapted from Unity/Unreal to Three.js r147)",
        ],
        "topic": str(topic or "all"),
        "companion_capsule": "audit_threejs_world_budget",
        "skill_markdown": md,
    }
