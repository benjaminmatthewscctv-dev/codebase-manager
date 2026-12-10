"""3-Tier Model Memory Manager: D:\\ Cold Storage -> Hot CPU RAM mmap Cache -> 100% GPU VRAM Execution.

Tier 1 (Storage on D:\\):
  Models live on D:\\ (`D:\\blobs`, `D:\\manifests`, `D:\\ollama\\models` via `OLLAMA_MODELS`).
Tier 2 (Hot CPU RAM Cache):
  Selected GGUF model blobs are memory-mapped (`mmap.ACCESS_READ`) and pre-faulted into physical CPU RAM
  (using Windows `PrefetchVirtualMemory` + sequential page touch) within a bounded RAM budget (default 24 GB
  on a 64 GB PC, preserving >=10 GB free RAM). Because Windows shares physical Standby/Working-Set pages
  between `mmap` and `ReadFile`, Ollama loads pinned models across PCIe into GPU VRAM at RAM speed (~15-30 GB/s)
  with zero physical disk wait, even when `use_mmap` is false.
Tier 3 (Active GPU VRAM Execution):
  While an agent works, models that fit the graphics card (e.g. 16 GB Radeon RX 9070 XT) execute 100% in GPU
  VRAM (`num_gpu: 999`) with dynamic KV context sizing so layers never spill into slow system memory. When a
  different model cohort is waiting in the Dispatcher's queue, finished models can evict from VRAM (`keep_alive: 0`)
  while remaining pinned hot in CPU RAM for sub-second swap-back.

Pure Python standard library.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import mmap
import os
from pathlib import Path
import re
import sys
import threading
import time
import urllib.error
import urllib.request

from . import audit, capacity, config, index, modelpick

GB = 1024 ** 3
MB = 1024 ** 2
PAGE_STRIDE = 256 * 1024        # 256 KB touch stride faults rapid read-ahead clusters into physical RAM
WARM_CHUNK = 16 * MB            # yield lock between 16 MB prefetch windows
MIN_FREE_RAM_GB = 10.0          # always leave >=10 GB physical RAM free for OS, workrooms & 3D world
DEFAULT_BUDGET_GB = 24.0        # default Hot CPU RAM budget on a 64 GB machine
MAX_BUDGET_GB = 48.0
MIN_BUDGET_GB = 2.0

_FROM_BLOB_RE = re.compile(r"^FROM\s+(.+)$", re.M)
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

_lock = threading.RLock()
_warm_lock = threading.Lock()
_pinned: dict[str, dict] = {}   # model_name -> {blobs: [{path, size, fh, mm}], total_bytes, pinned_at, last_used, warm_ms, mb_per_s, auto}
_warming: set[str] = set()
_modelfile_cache: dict[str, tuple[float, list[Path]]] = {}
_stats = {
    "ram_hits": 0,
    "cold_misses": 0,
    "prefetches": 0,
    "vram_handoffs": 0,
    "bytes_warmed": 0,
    "last_warm_model": "",
    "last_warm_mb_s": 0.0,
    "last_error": "",
}
_started = False


def _settings_path() -> Path:
    return config.DATA / "dispatch" / "ram_cache.json"


def _default_budget_for_pc() -> float:
    mem = capacity.memory()
    total_gb = (mem.get("ram_total") or 0) / GB
    if total_gb >= 48:
        return DEFAULT_BUDGET_GB
    if total_gb >= 28:
        return 12.0
    if total_gb >= 15:
        return 5.0
    return 2.0


def load_settings(cfg: dict | None = None) -> dict:
    """Merged Hot-RAM & Max-Agent Flow settings from `config.json` and `data/dispatch/ram_cache.json`."""
    d_cfg = (cfg or {}).get("dispatch") or {}
    saved = index._read_json(_settings_path(), {})
    saved = saved if isinstance(saved, dict) else {}

    cfg_hot = d_cfg.get("hot_ram_cache")
    cfg_flow = d_cfg.get("max_agent_flow")
    enabled = saved["enabled"] if isinstance(saved.get("enabled"), bool) else (
        bool(cfg_hot) if cfg_hot is not None else False
    )
    max_flow = saved["max_agent_flow"] if isinstance(saved.get("max_agent_flow"), bool) else (
        bool(cfg_flow) if cfg_flow is not None else False
    )
    auto_pin = saved["auto_pin"] if isinstance(saved.get("auto_pin"), bool) else bool(d_cfg.get("hot_ram_auto_pin", True))
    vram_handoff = saved["vram_handoff"] if isinstance(saved.get("vram_handoff"), bool) else bool(
        d_cfg.get("vram_cohort_handoff", True)
    )
    raw_budget = saved.get("budget_gb", d_cfg.get("hot_ram_budget_gb"))
    try:
        budget_gb = float(raw_budget) if raw_budget is not None else _default_budget_for_pc()
    except (TypeError, ValueError):
        budget_gb = _default_budget_for_pc()
    budget_gb = round(max(MIN_BUDGET_GB, min(MAX_BUDGET_GB, budget_gb)), 1)

    pinned_names = saved.get("pinned_models")
    if not isinstance(pinned_names, list):
        pinned_names = list(d_cfg.get("hot_ram_models") or [])
    pinned_names = [str(x).strip() for x in pinned_names if str(x).strip()]

    return {
        "enabled": enabled,
        "max_agent_flow": max_flow,
        "auto_pin": auto_pin,
        "vram_handoff": vram_handoff,
        "budget_gb": budget_gb,
        "min_free_ram_gb": float(d_cfg.get("hot_ram_min_free_gb") or MIN_FREE_RAM_GB),
        "pinned_models": pinned_names,
    }


def save_settings(cfg: dict | None, patch: dict) -> dict:
    cur = load_settings(cfg)
    for k in ("enabled", "max_agent_flow", "auto_pin", "vram_handoff"):
        if k in patch and isinstance(patch[k], bool):
            cur[k] = patch[k]
    if "budget_gb" in patch and patch["budget_gb"] is not None:
        try:
            val = float(patch["budget_gb"])
        except (TypeError, ValueError):
            raise ValueError("budget_gb must be a number of gigabytes")
        cur["budget_gb"] = round(max(MIN_BUDGET_GB, min(MAX_BUDGET_GB, val)), 1)
    if "pinned_models" in patch and isinstance(patch["pinned_models"], list):
        cur["pinned_models"] = [str(x).strip() for x in patch["pinned_models"] if str(x).strip()]

    index._write_json(_settings_path(), cur)
    if isinstance(cfg, dict):
        d = cfg.setdefault("dispatch", {})
        d["hot_ram_cache"] = cur["enabled"]
        d["max_agent_flow"] = cur["max_agent_flow"]
        d["hot_ram_budget_gb"] = cur["budget_gb"]
    return cur


def apply_to_cfg(cfg: dict) -> dict:
    """Overlay persisted `ram_cache.json` switches onto running `cfg['dispatch']` when present."""
    if not _settings_path().is_file():
        return load_settings(cfg)
    cur = load_settings(cfg)
    d = cfg.setdefault("dispatch", {})
    d["hot_ram_cache"] = cur["enabled"]
    d["max_agent_flow"] = cur["max_agent_flow"]
    d["hot_ram_budget_gb"] = cur["budget_gb"]
    return cur


def is_max_flow_enabled(cfg: dict | None) -> bool:
    """Fast, zero-I/O check used by `capacity.limits` & `dispatch._pump`.
    Returns True only when explicitly configured on `cfg['dispatch']` (or synced from `ram_cache.json`)."""
    if not isinstance(cfg, dict):
        return False
    d = cfg.get("dispatch")
    return bool(isinstance(d, dict) and d.get("max_agent_flow"))


# ---------------------------------------------------------------- D:\ Storage & Ollama Blob Discovery
def _ollama_url(cfg: dict | None) -> str:
    d = (cfg or {}).get("dispatch") or {}
    return str(d.get("ollama_url") or "http://localhost:11434").rstrip("/")


def _http_json(url: str, body: dict | None = None, timeout: float = 4.0) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    with _OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _candidate_storage_roots() -> list[Path]:
    """Candidate Ollama storage directories, prioritizing D:\\ drives."""
    roots: list[Path] = []
    env_dir = os.environ.get("OLLAMA_MODELS")
    if env_dir:
        roots.append(Path(env_dir))
    for p in (Path(r"D:\ollama\models"), Path("D:\\"), Path.home() / ".ollama" / "models"):
        try:
            if (p / "manifests").is_dir() and (p / "blobs").is_dir():
                roots.append(p)
        except OSError:
            pass
    dedup: list[Path] = []
    seen = set()
    for r in roots:
        try:
            key = os.path.normcase(os.path.realpath(str(r)))
        except OSError:
            key = str(r).lower()
        if key not in seen:
            seen.add(key)
            dedup.append(r)
    return dedup


def _is_on_d_drive(path: Path | str) -> bool:
    try:
        real = os.path.realpath(str(path))
    except OSError:
        real = str(path)
    drv = os.path.splitdrive(real)[0].upper()
    return drv == "D:"


def _manifest_name_from_rel(rel_parts: tuple[str, ...]) -> str:
    """Convert OCI manifest relative path under `manifests/` to Ollama's model tag."""
    if len(rel_parts) < 2:
        return ""
    host = rel_parts[0].lower()
    if host == "registry.ollama.ai":
        if len(rel_parts) == 3:
            return f"{rel_parts[1]}:{rel_parts[2]}"
        if len(rel_parts) >= 4 and rel_parts[1] == "library":
            return f"{'/'.join(rel_parts[2:-1])}:{rel_parts[-1]}"
        if len(rel_parts) >= 4:
            return f"{'/'.join(rel_parts[1:-1])}:{rel_parts[-1]}"
    if host == "hf.co" and len(rel_parts) >= 4:
        return f"hf.co/{'/'.join(rel_parts[1:-1])}:{rel_parts[-1]}"
    return f"{'/'.join(rel_parts[:-1])}:{rel_parts[-1]}"


def _scan_disk_manifests(roots: list[Path] | None = None) -> dict[str, list[Path]]:
    """Scan OCI manifest files on disk (`D:\\manifests`, `D:\\ollama\\models\\manifests`) -> {model_name: [blob_paths]}."""
    found: dict[str, list[Path]] = {}
    for root in (roots if roots is not None else _candidate_storage_roots()):
        mdir = root / "manifests"
        bdir = root / "blobs"
        if not mdir.is_dir() or not bdir.is_dir():
            continue
        for dirpath, _, filenames in os.walk(mdir):
            for fn in filenames:
                mf = Path(dirpath) / fn
                try:
                    rel = mf.relative_to(mdir).parts
                    name = _manifest_name_from_rel(rel)
                    if not name:
                        continue
                    raw = json.loads(mf.read_text(encoding="utf-8", errors="replace"))
                    blobs = []
                    for layer in (raw.get("layers") or []):
                        mtype = str(layer.get("mediaType") or "")
                        digest = str(layer.get("digest") or "")
                        if not digest or ("model" not in mtype and "projector" not in mtype):
                            continue
                        bp = bdir / digest.replace(":", "-")
                        if bp.is_file():
                            blobs.append(bp)
                    if blobs and name not in found:
                        found[name] = blobs
                except (OSError, ValueError):
                    continue
    return found


def resolve_model_blobs(cfg: dict | None, model: str, disk_map: dict[str, list[Path]] | None = None) -> list[Path]:
    """Resolve exact `.gguf` weight blob files on `D:\\` for an Ollama model name."""
    model = str(model or "").strip()
    if not model:
        return []
    now = time.time()
    with _lock:
        cached = _modelfile_cache.get(model)
        if cached and now - cached[0] < 120 and all(p.is_file() for p in cached[1]):
            return list(cached[1])

    blobs: list[Path] = []
    # 1. Ask the live Ollama daemon via `/api/show` (`FROM D:\blobs\sha256-...`) for 100% ground-truth blob paths
    try:
        info = _http_json(_ollama_url(cfg) + "/api/show", {"model": model}, timeout=3.5)
        mf_txt = str(info.get("modelfile") or "")
        for m in _FROM_BLOB_RE.finditer(mf_txt):
            candidate = m.group(1).strip().strip('"')
            cp = Path(candidate)
            if cp.is_file():
                blobs.append(cp)
    except Exception:
        pass

    # 2. Fallback to OCI manifest scan across D:\ storage roots
    if not blobs:
        dmap = disk_map if disk_map is not None else _scan_disk_manifests()
        blobs = list(dmap.get(model) or dmap.get(f"{model}:latest") or [])

    if blobs:
        with _lock:
            _modelfile_cache[model] = (now, list(blobs))
    return blobs


# ---------------------------------------------------------------- Windows / POSIX Physical RAM Pre-Faulting
class _Win32MemoryRangeEntry(ctypes.Structure):
    _fields_ = [("VirtualAddress", ctypes.c_void_p), ("NumberOfBytes", ctypes.c_size_t)]


def _os_prefetch_mmap(mm: mmap.mmap, size: int) -> str:
    """Fault `mm` pages from `D:\\` into physical CPU RAM using Windows `PrefetchVirtualMemory` + stride touch."""
    method = "stride_touch"
    if sys.platform == "win32" and size > 0:
        try:
            k32 = ctypes.windll.kernel32
            prefetch_fn = getattr(k32, "PrefetchVirtualMemory", None)
            if prefetch_fn is not None:
                buf_addr = ctypes.addressof(ctypes.c_char.from_buffer(mm))
                entry = _Win32MemoryRangeEntry(ctypes.c_void_p(buf_addr), ctypes.c_size_t(size))
                proc = k32.GetCurrentProcess()
                prefetch_fn.argtypes = [wintypes.HANDLE, ctypes.c_ulong, ctypes.POINTER(_Win32MemoryRangeEntry), wintypes.ULONG]
                prefetch_fn.restype = wintypes.BOOL
                if prefetch_fn(proc, 1, ctypes.byref(entry), 0):
                    method = "win32_prefetch+touch"
        except Exception:
            pass
    elif hasattr(mm, "madvise") and hasattr(mmap, "MADV_WILLNEED"):
        try:
            mm.madvise(mmap.MADV_WILLNEED)
            method = "madv_willneed+touch"
        except Exception:
            pass

    # Touch 1 byte per PAGE_STRIDE across the mapping so pages are faulted into physical RAM working/standby set
    acc = 0
    pos = 0
    while pos < size:
        end = min(size, pos + WARM_CHUNK)
        for off in range(pos, end, PAGE_STRIDE):
            acc ^= mm[off]
        pos = end
    if acc == -1:  # prevent dead-code elimination side effects
        raise RuntimeError("unreachable")
    return method


def _close_entry_unlocked(entry: dict) -> None:
    for b in entry.get("blobs") or []:
        mm = b.get("mm")
        fh = b.get("fh")
        if mm is not None:
            try:
                mm.close()
            except Exception:
                pass
        if fh is not None:
            try:
                fh.close()
            except Exception:
                pass


def pinned_bytes() -> int:
    with _lock:
        return sum(int(e.get("total_bytes") or 0) for e in _pinned.values())


def is_pinned(model: str) -> bool:
    with _lock:
        return str(model or "").strip() in _pinned


def _evict_lru_until_fits(needed_bytes: int, budget_bytes: int, min_free_bytes: int, protect: str = "") -> list[str]:
    """Evict least-recently-used pinned models from Hot CPU RAM when adding `needed_bytes` would exceed budget or min free RAM."""
    evicted: list[str] = []
    with _lock:
        while _pinned:
            cur_used = sum(int(e.get("total_bytes") or 0) for e in _pinned.values())
            mem = capacity.memory()
            ram_free = int(mem.get("ram_free") or 0)
            over_budget = (cur_used + needed_bytes) > budget_bytes
            low_free = ram_free > 0 and (ram_free - needed_bytes) < min_free_bytes
            if not over_budget and not low_free:
                break
            candidates = [
                (nm, ent) for nm, ent in _pinned.items()
                if nm != protect
            ]
            if not candidates:
                break
            # Evict auto-pinned items before manually-pinned items, oldest `last_used` first
            candidates.sort(key=lambda kv: (0 if kv[1].get("auto") else 1, float(kv[1].get("last_used") or 0)))
            victim_name, victim_ent = candidates[0]
            _close_entry_unlocked(victim_ent)
            _pinned.pop(victim_name, None)
            evicted.append(victim_name)
    return evicted


def pin_model(cfg: dict | None, model: str, auto: bool = False, persist: bool = True) -> dict:
    """Memory-map and pre-warm `model`'s `D:\\` GGUF blobs into Hot CPU RAM."""
    model = str(model or "").strip()
    if not model:
        raise ValueError("model name is required")

    with _lock:
        existing = _pinned.get(model)
        if existing:
            existing["last_used"] = time.time()
            if not auto:
                existing["auto"] = False
            _stats["ram_hits"] += 1
            return {
                "ok": True,
                "model": model,
                "already_hot": True,
                "total_bytes": existing["total_bytes"],
                "warm_ms": existing["warm_ms"],
                "mb_per_s": existing["mb_per_s"],
                "on_d_drive": existing["on_d_drive"],
            }

    blobs = resolve_model_blobs(cfg, model)
    if not blobs:
        raise RuntimeError(f"Could not locate GGUF blob files on disk for '{model}'")

    total_sz = sum(p.stat().st_size for p in blobs if p.is_file())
    if total_sz <= 0:
        raise RuntimeError(f"Model '{model}' has 0-byte blob files")

    settings = load_settings(cfg)
    budget_bytes = int(settings["budget_gb"] * GB)
    min_free_bytes = int(settings["min_free_ram_gb"] * GB)
    if total_sz > budget_bytes:
        raise RuntimeError(
            f"'{model}' is {total_sz / GB:.1f} GB, which exceeds the Hot CPU RAM budget of {settings['budget_gb']:.1f} GB. "
            f"Raise the Hot RAM budget on the Agents page first."
        )

    with _warm_lock:
        with _lock:
            if model in _pinned:
                _pinned[model]["last_used"] = time.time()
                return {"ok": True, "model": model, "already_hot": True, "total_bytes": _pinned[model]["total_bytes"]}
            _warming.add(model)
        try:
            evicted = _evict_lru_until_fits(total_sz, budget_bytes, min_free_bytes, protect=model)
            mem_now = capacity.memory()
            if mem_now.get("ram_free", 0) > 0 and (mem_now["ram_free"] - total_sz) < int(4.0 * GB):
                raise RuntimeError(
                    f"Not enough free physical RAM ({mem_now['ram_free'] / GB:.1f} GB free) to safely pin {total_sz / GB:.1f} GB"
                )
            t0 = time.perf_counter()
            mapped_blobs = []
            method_used = "stride_touch"
            try:
                for bp in blobs:
                    sz = bp.stat().st_size
                    if sz <= 0:
                        continue
                    fh = open(bp, "rb")
                    mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
                    method_used = _os_prefetch_mmap(mm, sz)
                    mapped_blobs.append({
                        "path": str(bp),
                        "real_path": os.path.realpath(str(bp)),
                        "on_d_drive": _is_on_d_drive(bp),
                        "size": sz,
                        "fh": fh,
                        "mm": mm,
                    })
            except Exception:
                _close_entry_unlocked({"blobs": mapped_blobs})
                raise

            elapsed = max(1e-4, time.perf_counter() - t0)
            warm_ms = round(elapsed * 1000.0, 1)
            mb_s = round((total_sz / MB) / elapsed, 1)
            on_d = all(b["on_d_drive"] for b in mapped_blobs)
            now = time.time()
            entry = {
                "model": model,
                "blobs": mapped_blobs,
                "total_bytes": total_sz,
                "on_d_drive": on_d,
                "method": method_used,
                "pinned_at": now,
                "last_used": now,
                "warm_ms": warm_ms,
                "mb_per_s": mb_s,
                "auto": bool(auto),
            }
            with _lock:
                _pinned[model] = entry
                _stats["bytes_warmed"] += total_sz
                _stats["last_warm_model"] = model
                _stats["last_warm_mb_s"] = mb_s
                _stats["last_error"] = ""

            if persist and not auto:
                cur_s = load_settings(cfg)
                if model not in cur_s["pinned_models"]:
                    save_settings(cfg, {"pinned_models": cur_s["pinned_models"] + [model]})

            audit.log(
                "ram_cache.pinned",
                model=model,
                size_gb=round(total_sz / GB, 2),
                warm_ms=warm_ms,
                mb_per_s=mb_s,
                on_d_drive=on_d,
                auto=auto,
                evicted=evicted,
            )
            return {
                "ok": True,
                "model": model,
                "already_hot": False,
                "total_bytes": total_sz,
                "warm_ms": warm_ms,
                "mb_per_s": mb_s,
                "on_d_drive": on_d,
                "evicted": evicted,
            }
        except Exception as e:
            with _lock:
                _stats["last_error"] = str(e)[:240]
            raise
        finally:
            with _lock:
                _warming.discard(model)


def unpin_model(cfg: dict | None, model: str, persist: bool = True) -> dict:
    """Release `model`'s `mmap` pages from Hot CPU RAM (leaving its file untouched on `D:\\`)."""
    model = str(model or "").strip()
    removed = False
    freed = 0
    with _lock:
        ent = _pinned.pop(model, None)
        if ent:
            freed = int(ent.get("total_bytes") or 0)
            _close_entry_unlocked(ent)
            removed = True
    if persist:
        cur_s = load_settings(cfg)
        if model in cur_s["pinned_models"]:
            save_settings(cfg, {"pinned_models": [m for m in cur_s["pinned_models"] if m != model]})
    if removed:
        audit.log("ram_cache.unpinned", model=model, freed_gb=round(freed / GB, 2))
    return {"ok": True, "model": model, "removed": removed, "freed_bytes": freed}


def unpin_all() -> int:
    with _lock:
        items = list(_pinned.values())
        _pinned.clear()
    for ent in items:
        _close_entry_unlocked(ent)
    return len(items)


def touch_for_vram(cfg: dict | None, model: str, sync_if_enabled: bool = False) -> bool:
    """Called by the Dispatcher before a model runs on GPU VRAM.
    Records a Hot-RAM hit if already pinned, or triggers an async/sync warm from `D:\\` into CPU RAM."""
    model = str(model or "").strip()
    if not model:
        return False
    with _lock:
        ent = _pinned.get(model)
        if ent:
            ent["last_used"] = time.time()
            _stats["ram_hits"] += 1
            return True
        _stats["cold_misses"] += 1

    settings = load_settings(cfg)
    if not settings["enabled"]:
        return False
    if sync_if_enabled:
        try:
            pin_model(cfg, model, auto=True, persist=False)
            return True
        except Exception:
            return False
    prefetch_async(cfg, model)
    return False


def prefetch_async(cfg: dict | None, model: str) -> None:
    """Asynchronously pre-warm `model` from `D:\\` into Hot CPU RAM while the GPU finishes its current batch."""
    model = str(model or "").strip()
    if not model:
        return
    settings = load_settings(cfg)
    if not settings["enabled"]:
        return
    with _lock:
        if model in _pinned or model in _warming:
            return
        _stats["prefetches"] += 1

    def _bg():
        try:
            pin_model(cfg, model, auto=True, persist=False)
        except Exception:
            pass

    threading.Thread(target=_bg, daemon=True, name=f"ram-prefetch-{model[:20]}").start()


# ---------------------------------------------------------------- GPU VRAM Fit & Handoff Execution
def load_into_vram(cfg: dict | None, model: str, keep_alive: str = "30m") -> dict:
    """Ensure `model` is warm in CPU RAM, then pre-load 100% of layers into GPU VRAM via Ollama."""
    model = str(model or "").strip()
    if not model:
        raise ValueError("model name is required")
    settings = load_settings(cfg)
    warm_info = None
    if settings["enabled"] and not is_pinned(model):
        try:
            warm_info = pin_model(cfg, model, auto=True, persist=False)
        except Exception:
            warm_info = None
    t0 = time.perf_counter()
    p = capacity.probe(cfg)
    opts = plan_vram_options(cfg, model, desired_ctx=capacity.SLOT_CTX, probe_data=p)
    _http_json(
        _ollama_url(cfg) + "/api/chat",
        {"model": model, "messages": [], "stream": False, "keep_alive": keep_alive, "options": opts},
        timeout=180.0,
    )
    vram_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    audit.log("ram_cache.vram_loaded", model=model, vram_ms=vram_ms, from_hot_ram=is_pinned(model))
    return {"ok": True, "model": model, "vram_load_ms": vram_ms, "from_hot_ram": is_pinned(model), "warm": warm_info}


def evict_vram_keep_ram(cfg: dict | None, model: str) -> dict:
    """Unload `model` from GPU VRAM (`keep_alive: 0`) while keeping its `mmap` pinned hot in CPU RAM!"""
    model = str(model or "").strip()
    if not model:
        raise ValueError("model name is required")
    settings = load_settings(cfg)
    if settings["enabled"] and not is_pinned(model):
        try:
            pin_model(cfg, model, auto=True, persist=False)
        except Exception:
            pass
    try:
        _http_json(
            _ollama_url(cfg) + "/api/chat",
            {"model": model, "messages": [], "stream": False, "keep_alive": 0},
            timeout=15.0,
        )
    except Exception as e:
        raise RuntimeError(f"Ollama could not unload '{model}' from VRAM: {e}")
    with _lock:
        _stats["vram_handoffs"] += 1
    audit.log("ram_cache.vram_evicted_to_ram", model=model, kept_in_hot_ram=is_pinned(model))
    return {"ok": True, "model": model, "evicted_from_vram": True, "kept_in_hot_ram": is_pinned(model)}


def plan_vram_options(cfg: dict | None, model: str, desired_ctx: int = 8192, probe_data: dict | None = None) -> dict:
    """Compute Ollama `options` so models that fit run 100% in GPU VRAM without KV-cache overflow into shared RAM."""
    p = probe_data or capacity.probe(cfg)
    budget = capacity.vram_budget(cfg, p, nominal=True)
    ctx = int(desired_ctx or capacity.SLOT_CTX)
    opts: dict = {"num_gpu": 999, "num_ctx": ctx}
    # If the model is pinned in Hot CPU RAM and isn't already the non-mmap resident, allow fast RAM page sharing;
    # keep `use_mmap: False` compatibility when matching an already-loaded resident so Ollama never double-loads.
    blobs = []
    with _lock:
        if model in _pinned:
            blobs = _pinned[model]["blobs"]
    size = sum(int(b.get("size") or 0) for b in blobs)
    if not size:
        resolved = resolve_model_blobs(cfg, model)
        size = sum(bp.stat().st_size for bp in resolved if bp.is_file())
    if budget and size > 0:
        parallel = max(1, int((p.get("ollama") or {}).get("parallel") or 1))
        full_need = capacity.model_bytes(size, slots=parallel, ctx=ctx)
        if full_need > budget and size + int(0.35 * GB * parallel) <= budget:
            # Trim per-slot KV context slightly (e.g. 8192 -> 4096) so 100% of weights + KV stay inside GPU VRAM!
            opts["num_ctx"] = max(4096, ctx // 2)
    return opts


# ---------------------------------------------------------------- Inventory, Auto-Warming & Dashboard View
def discover_models(cfg: dict | None = None) -> list[dict]:
    """Inventory all local Ollama models on `D:\\`, merging live Ollama tags, `/api/ps` VRAM residency, and Hot-RAM pin status."""
    p = capacity.probe(cfg)
    vram_budget_b = capacity.vram_budget(cfg, p, nominal=True)
    parallel = max(1, int((p.get("ollama") or {}).get("parallel") or 1))
    disk_map = _scan_disk_manifests()

    live_tags: dict[str, dict] = {}
    try:
        for m in (_http_json(_ollama_url(cfg) + "/api/tags", timeout=2.5).get("models") or []):
            nm = str(m.get("name") or "").strip()
            if nm:
                live_tags[nm] = m
    except Exception:
        pass

    vram_loaded: dict[str, dict] = {}
    try:
        for m in (_http_json(_ollama_url(cfg) + "/api/ps", timeout=2.5).get("models") or []):
            nm = str(m.get("name") or "").strip()
            if nm:
                vram_loaded[nm] = m
    except Exception:
        pass

    all_names = sorted(set(live_tags.keys()) | set(disk_map.keys()))
    rows: list[dict] = []
    with _lock:
        pinned_snap = dict(_pinned)
        warming_snap = set(_warming)

    for nm in all_names:
        t_info = live_tags.get(nm) or {}
        ps_info = vram_loaded.get(nm)
        pin_ent = pinned_snap.get(nm)
        blobs = (
            [Path(b["path"]) for b in pin_ent["blobs"]]
            if pin_ent
            else (resolve_model_blobs(cfg, nm, disk_map=disk_map) if nm in live_tags else (disk_map.get(nm) or []))
        )
        disk_bytes = sum(bp.stat().st_size for bp in blobs if bp.is_file()) if blobs else int(t_info.get("size") or 0)
        first_path = str(blobs[0]) if blobs else ""
        on_d = all(_is_on_d_drive(bp) for bp in blobs) if blobs else _is_on_d_drive(first_path)
        need_1 = capacity.model_bytes(disk_bytes, slots=1) if disk_bytes else 0
        need_par = capacity.model_bytes(disk_bytes, slots=parallel) if disk_bytes else 0
        fits_vram = bool(vram_budget_b is None or (need_1 > 0 and need_1 <= vram_budget_b * modelpick.FIT_SLACK))
        max_vram_slots = capacity.suggest_parallel(cfg or {}, p, disk_bytes) if disk_bytes else 0
        vram_bytes = int((ps_info or {}).get("size_vram") or 0)
        total_ps = int((ps_info or {}).get("size") or 0)
        vram_pct = round(100.0 * vram_bytes / total_ps, 1) if total_ps > 0 else (100.0 if ps_info else 0.0)

        rows.append({
            "name": nm,
            "registered_in_ollama": nm in live_tags,
            "size_bytes": disk_bytes,
            "size_gb": round(disk_bytes / GB, 2),
            "params": ((t_info.get("details") or {}).get("parameter_size")) or f"{modelpick.params_b(nm):.1f}B",
            "quant": ((t_info.get("details") or {}).get("quantization_level")) or "",
            "blob_path": first_path,
            "on_d_drive": on_d,
            "fits_vram": fits_vram,
            "fits_all_parallel_slots": bool(vram_budget_b and need_par <= vram_budget_b * modelpick.FIT_SLACK),
            "max_vram_slots": max_vram_slots,
            "in_vram": ps_info is not None,
            "vram_bytes": vram_bytes,
            "vram_pct": vram_pct,
            "in_hot_ram": pin_ent is not None,
            "warming": nm in warming_snap,
            "auto_pinned": bool(pin_ent and pin_ent.get("auto")),
            "warm_ms": pin_ent.get("warm_ms") if pin_ent else None,
            "mb_per_s": pin_ent.get("mb_per_s") if pin_ent else None,
        })

    # Sort: In VRAM first -> Pinned in Hot RAM -> Registered in Ollama & Fits VRAM -> Size ascending
    rows.sort(key=lambda r: (
        0 if r["in_vram"] else 1,
        0 if r["in_hot_ram"] else 1,
        0 if (r["registered_in_ollama"] and r["fits_vram"]) else 1,
        0 if r["registered_in_ollama"] else 1,
        r["size_bytes"],
    ))
    return rows


def auto_warm_roster(cfg: dict | None) -> dict:
    """Automatically select and pre-warm the best VRAM-fitting agent models on `D:\\` into Hot CPU RAM."""
    settings = load_settings(cfg)
    models = discover_models(cfg)
    budget_bytes = int(settings["budget_gb"] * GB)
    min_free_bytes = int(settings["min_free_ram_gb"] * GB)

    # 1. Explicit user-saved pinned models first
    explicit = [m for m in settings["pinned_models"]]
    # 2. Plus registered Ollama models that fit 100% in GPU VRAM (smallest/fastest workhorses + top coding/general models)
    auto_candidates = [
        r["name"] for r in models
        if r["registered_in_ollama"] and r["fits_vram"] and "embed" not in r["name"].lower() and r["size_bytes"] > 0
    ]
    ordered: list[tuple[str, bool]] = [(nm, False) for nm in explicit]
    if settings["auto_pin"]:
        for nm in auto_candidates:
            if nm not in explicit:
                ordered.append((nm, True))

    warmed: list[dict] = []
    skipped: list[dict] = []
    for nm, is_auto in ordered:
        mem = capacity.memory()
        if mem.get("ram_free", 0) > 0 and mem["ram_free"] <= min_free_bytes + int(1.5 * GB):
            skipped.append({"model": nm, "reason": "free RAM reserve reached"})
            continue
        if pinned_bytes() >= budget_bytes:
            skipped.append({"model": nm, "reason": "Hot RAM budget full"})
            break
        try:
            res = pin_model(cfg, nm, auto=is_auto, persist=False)
            warmed.append(res)
        except Exception as e:
            skipped.append({"model": nm, "reason": str(e)[:140]})

    return {
        "ok": True,
        "warmed": warmed,
        "skipped": skipped,
        "pinned_bytes": pinned_bytes(),
        "pinned_gb": round(pinned_bytes() / GB, 2),
    }


def status(cfg: dict | None = None, include_models: bool = True) -> dict:
    """Complete 3-Tier (`D:\\` -> Hot CPU RAM -> GPU VRAM) + Max-Agent Flow snapshot for `/api/crew` and UI."""
    settings = load_settings(cfg)
    p = capacity.probe(cfg)
    mem = p["memory"]
    vram = p["vram"]
    vram_b = capacity.vram_budget(cfg, p, nominal=True)
    roots = _candidate_storage_roots()

    with _lock:
        used_ram_b = sum(int(e.get("total_bytes") or 0) for e in _pinned.values())
        pinned_list = [
            {
                "model": nm,
                "size_bytes": ent["total_bytes"],
                "size_gb": round(ent["total_bytes"] / GB, 2),
                "on_d_drive": ent["on_d_drive"],
                "warm_ms": ent["warm_ms"],
                "mb_per_s": ent["mb_per_s"],
                "auto": ent["auto"],
                "last_used": ent["last_used"],
            }
            for nm, ent in sorted(_pinned.items(), key=lambda kv: -float(kv[1].get("last_used") or 0))
        ]
        warming_list = sorted(_warming)
        stats_snap = dict(_stats)

    d_free_gb = 0.0
    d_total_gb = 0.0
    try:
        import shutil as _sh
        du = _sh.disk_usage("D:\\") if os.path.isdir("D:\\") else None
        if du:
            d_total_gb = round(du.total / GB, 1)
            d_free_gb = round(du.free / GB, 1)
    except OSError:
        pass

    out = {
        "settings": settings,
        "tier1_storage": {
            "roots": [str(r) for r in roots],
            "primary_root": str(roots[0]) if roots else r"D:\ollama\models",
            "on_d_drive": any(_is_on_d_drive(r) for r in roots),
            "d_total_gb": d_total_gb,
            "d_free_gb": d_free_gb,
        },
        "tier2_hot_ram": {
            "pinned_count": len(pinned_list),
            "pinned_bytes": used_ram_b,
            "pinned_gb": round(used_ram_b / GB, 2),
            "budget_gb": settings["budget_gb"],
            "budget_bytes": int(settings["budget_gb"] * GB),
            "ram_total_gb": round((mem.get("ram_total") or 0) / GB, 1),
            "ram_free_gb": round((mem.get("ram_free") or 0) / GB, 1),
            "min_free_ram_gb": settings["min_free_ram_gb"],
            "warming": warming_list,
            "pinned": pinned_list,
        },
        "tier3_gpu_vram": {
            "card": p.get("card") or "GPU",
            "vram_total_gb": round((vram.get("total") or 0) / GB, 2),
            "vram_used_gb": round((vram.get("used") or 0) / GB, 2),
            "vram_budget_gb": round((vram_b or 0) / GB, 2) if vram_b else None,
            "spilled_gb": round((vram.get("spilled") or 0) / GB, 2),
            "parallel_slots": int((p.get("ollama") or {}).get("parallel") or 1),
        },
        "stats": stats_snap,
    }
    if include_models:
        out["models"] = discover_models(cfg)
    return out


def start(app) -> None:
    """Extension hook: apply saved Hot-RAM & Max-Agent settings on startup and warm pinned models in background."""
    global _started
    cfg = app.cfg if app else {}
    cur = apply_to_cfg(cfg)
    with _lock:
        if _started:
            return
        _started = True
    if cur.get("enabled"):
        def _boot_warm():
            time.sleep(1.5)
            try:
                auto_warm_roster(cfg)
            except Exception as e:
                with _lock:
                    _stats["last_error"] = str(e)[:240]

        threading.Thread(target=_boot_warm, daemon=True, name="ram-cache-boot-warmer").start()
