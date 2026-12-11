"""SpAIce GitHub & Google Drive Sync Engine (`cbm/spaice_sync.py`).

Keeps the local Dispatch / TerraTwin workspace synced with:
  1. GitHub repository `benjaminmatthewscctv-dev/SpAIce` (`spaice` remote).
  2. Dedicated Google Drive `SpAIce` folder (`model_weights`, `replay_buffers`, `telemetry_logs`, `backups`).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

from . import config, megaworld_storage

DEFAULT_GITHUB_REMOTE = "spaice"
DEFAULT_GITHUB_URL = "https://github.com/benjaminmatthewscctv-dev/SpAIce.git"

DEFAULT_DRIVE_FOLDERS = {
    "root": "17QXCawA_mK-WSE-hfCHJMPEsZMQo0poy",
    "model_weights": "1GrssnJ32V1DCXmyymwtSKe6wKnz_ukNz",
    "replay_buffers": "1nv7T4RdU3HtxkESEBjts93nlmNeEBfVf",
    "telemetry_logs": "1Eay-g_NswA_bMMHvPxx_B4Vla6xPMKpZ",
    "backups": "1xARfuAzReTF35a00vCgJ-IEJERi2s-II",
    "colab_outputs": "1VKTkqbOGdmVsGe1KAIicgjzrtPwBf__k",
    "world_assets": "13nqkeDxuYNYDTzw8l8cIeSAOURjhyqwN",
}

DEFAULT_MAJOR_US_CITIES = [
    {"id": "miami", "name": "Miami, FL", "lat": 25.7650, "lon": -80.1918, "radius": 6},
    {"id": "atlanta", "name": "Atlanta, GA", "lat": 33.7490, "lon": -84.3880, "radius": 6},
    {"id": "birmingham", "name": "Birmingham, AL", "lat": 33.5186, "lon": -86.8104, "radius": 5},
    {"id": "huntsville", "name": "Huntsville, AL", "lat": 34.7304, "lon": -86.5861, "radius": 5},
    {"id": "mobile", "name": "Mobile, AL", "lat": 30.6954, "lon": -88.0399, "radius": 4},
    {"id": "montgomery", "name": "Montgomery, AL", "lat": 32.3792, "lon": -86.3077, "radius": 4},
    {"id": "orlando", "name": "Orlando, FL", "lat": 28.5383, "lon": -81.3792, "radius": 5},
    {"id": "tampa", "name": "Tampa, FL", "lat": 27.9506, "lon": -82.4572, "radius": 5},
    {"id": "jacksonville", "name": "Jacksonville, FL", "lat": 30.3322, "lon": -81.6557, "radius": 5},
    {"id": "savannah", "name": "Savannah, GA", "lat": 32.0809, "lon": -81.0912, "radius": 4},
    {"id": "new_york", "name": "New York, NY", "lat": 40.7580, "lon": -73.9855, "radius": 6},
    {"id": "los_angeles", "name": "Los Angeles, CA", "lat": 34.0522, "lon": -118.2437, "radius": 6},
    {"id": "chicago", "name": "Chicago, IL", "lat": 41.8870, "lon": -87.6270, "radius": 6},
    {"id": "austin", "name": "Austin, TX", "lat": 30.2672, "lon": -97.7431, "radius": 5},
    {"id": "san_francisco", "name": "San Francisco, CA", "lat": 37.7952, "lon": -122.4028, "radius": 5},
    {"id": "seattle", "name": "Seattle, WA", "lat": 47.6205, "lon": -122.3493, "radius": 5},
    {"id": "denver", "name": "Denver, CO", "lat": 39.7392, "lon": -104.9903, "radius": 5},
    {"id": "washington_dc", "name": "Washington, DC", "lat": 38.8977, "lon": -77.0365, "radius": 5},
    {"id": "boston", "name": "Boston, MA", "lat": 42.3601, "lon": -71.0589, "radius": 5},
    {"id": "nashville", "name": "Nashville, TN", "lat": 36.1627, "lon": -86.7816, "radius": 5},
]

DEFAULT_TARGET_STATES = ["alabama", "florida", "georgia"]

COLAB_NOTEBOOK_NAME = "SpAIce_Colab_GPU_World_Builder.ipynb"
COLAB_JOB_MANIFEST_NAME = "colab_job_manifest.json"
COLAB_CODE_BUNDLE_NAME = "spaice_code_bundle.zip"
COLAB_ITEM_PACK_NOTEBOOK = "SpAIce_Colab_GPU_Item_Pack.ipynb"
COLAB_ITEM_PACK_MANIFEST = "colab_item_pack_manifest.json"
_ID_RE = re.compile(r"\(ID:\s*([A-Za-z0-9_-]+)\)")

STATE_FILE = config.DATA / "spaice_sync_state.json"


def _load_state():
    if STATE_FILE.is_file():
        try:
            d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                merged_folders = {**DEFAULT_DRIVE_FOLDERS, **(d.get("folders") or {})}
                d["folders"] = merged_folders
                d.setdefault("files", {})
                d.setdefault("ingested_colab_patches", [])
                return d
        except Exception:
            pass
    return {"folders": dict(DEFAULT_DRIVE_FOLDERS), "files": {}, "ingested_colab_patches": [], "last_sync": {}, "last_colab": {}}


def _save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(STATE_FILE)


def build_model_weights_manifest(out_path=None):
    """Build a JSON inventory of all local model weights, manifests, and SHA-256 digests on `D:\\`."""
    entries = []
    manifests_root = Path("D:/manifests")
    blobs_root = Path("D:/blobs")
    if manifests_root.is_dir():
        for mf in sorted(manifests_root.rglob("*")):
            if not mf.is_file():
                continue
            rel = mf.relative_to(manifests_root).as_posix()
            parts = rel.split("/")
            model_name = "/".join(parts[:-1]) + ":" + parts[-1] if len(parts) >= 2 else rel
            if model_name.startswith("registry.ollama.ai/library/"):
                model_name = model_name[len("registry.ollama.ai/library/"):]
            layers = []
            total_bytes = 0
            try:
                raw = json.loads(mf.read_text(encoding="utf-8"))
                for lyr in raw.get("layers") or []:
                    dig = str(lyr.get("digest") or "")
                    sz = int(lyr.get("size") or 0)
                    total_bytes += sz
                    blob_name = dig.replace(":", "-")
                    blob_exists = (blobs_root / blob_name).is_file() if blobs_root.is_dir() else False
                    layers.append({
                        "mediaType": lyr.get("mediaType"),
                        "digest": dig,
                        "size_bytes": sz,
                        "blob_path": str(blobs_root / blob_name),
                        "blob_present": blob_exists,
                    })
            except Exception:
                pass
            entries.append({
                "model": model_name,
                "manifest_file": str(mf),
                "total_bytes": total_bytes,
                "total_gb": round(total_bytes / (1024 ** 3), 3),
                "layers": layers,
            })
    doc = {
        "generated_at": time.time(),
        "blobs_root": str(blobs_root),
        "manifests_root": str(manifests_root),
        "model_count": len(entries),
        "models": entries,
    }
    target = Path(out_path) if out_path else (config.DATA / "spaice_model_weights_manifest.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return target, doc


def create_spaice_backup_zip(out_dir=None):
    """Create a timestamped SpAIce backup archive containing config, replay buffers, and JSON telemetry logs."""
    bdir = Path(out_dir) if out_dir else megaworld_storage.BACKUPS_DIR
    bdir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    zpath = bdir / f"spaice_full_backup_{ts}.zip"
    candidates = [
        config.TOOL_DIR / "config.json",
        config.DATA / "reinforcement.json",
        config.DATA / "office_lounge.json",
        config.DATA / "briefs.json",
        config.DATA / "sessions.json",
        config.DATA / "jobs.jsonl",
        config.DATA / "changes.jsonl",
        config.DATA / "crew" / "settings.json",
        config.DATA / "context_engine" / "registry.json",
    ]
    wdb = megaworld_storage.WORLD_DB_DIR
    if wdb.is_dir():
        candidates.extend(sorted(wdb.glob("*.json")))

    manifest_file, _ = build_model_weights_manifest()
    candidates.append(manifest_file)

    added = 0
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        seen = set()
        for p in candidates:
            if not p or not Path(p).is_file():
                continue
            p = Path(p)
            arc = f"world_db/{p.name}" if p.parent == wdb else f"data/{p.name}"
            if arc in seen:
                continue
            seen.add(arc)
            zf.write(p, arcname=arc)
            added += 1
    return {"path": zpath, "files": added, "size_bytes": zpath.stat().st_size}


def collect_spaice_artifacts(include_large_weights=False):
    """Return categorized artifact file lists for the 4 SpAIce Google Drive folders."""
    manifest_file, _ = build_model_weights_manifest()
    wdb = megaworld_storage.WORLD_DB_DIR

    model_weights = [
        manifest_file,
        wdb / "model_intelligence.json",
    ]
    if include_large_weights and Path("D:/blobs").is_dir():
        # Include compact/medium weight blobs (<250 MB) or all when explicitly requested
        for b in sorted(Path("D:/blobs").iterdir(), key=lambda x: x.stat().st_size):
            if b.is_file() and b.stat().st_size > 1024 * 1024:
                model_weights.append(b)
    else:
        # Include the compact 175 MB projection/adapter layer if present so actual weight bytes reside in Drive too
        compact_blob = Path("D:/blobs/sha256-675ad6e68101ca9413ec806855c452362f0213f2dfc5800996b086fdb8119842")
        if compact_blob.is_file():
            model_weights.append(compact_blob)

    replay_buffers = [
        config.DATA / "reinforcement.json",
        config.DATA / "context_engine" / "registry.json",
        wdb / "dev_experience_atlas.json",
        wdb / "agent_arena.json",
        wdb / "tool_capsules.json",
    ]

    telemetry_logs = [
        wdb / "world_progress.json",
        wdb / "buildings_3d.json",
        wdb / "map_manifest.json",
        wdb / "web3_protocol_ledger.json",
        wdb / "review_vault_state.json",
        wdb / "weather_cache.json",
        wdb / "locations_atlas.json",
        config.DATA / "jobs.jsonl",
        config.DATA / "changes.jsonl",
        config.DATA / "briefs.json",
        config.DATA / "sessions.json",
        config.DATA / "office_lounge.json",
    ]

    backup_info = create_spaice_backup_zip()
    backups = [backup_info["path"]]
    mw_zips = sorted(megaworld_storage.BACKUPS_DIR.glob("megaworld_backup_*.zip")) if megaworld_storage.BACKUPS_DIR.is_dir() else []
    if mw_zips:
        backups.append(mw_zips[-1])

    def _keep(lst):
        out = []
        seen = set()
        for item in lst:
            p = Path(item)
            if p.is_file() and str(p) not in seen:
                seen.add(str(p))
                out.append(p)
        return out

    return {
        "model_weights": _keep(model_weights),
        "replay_buffers": _keep(replay_buffers),
        "telemetry_logs": _keep(telemetry_logs),
        "backups": _keep(backups),
    }


def _find_gdrive_bin():
    found = shutil.which("gdrive")
    if found:
        return found
    plugin_cmd = Path.home() / ".gemini" / "config" / "plugins" / "gdrive" / "skills" / "gdrive" / "scripts" / "gdrive.cmd"
    if plugin_cmd.is_file():
        return str(plugin_cmd)
    temp_dir = Path(os.environ.get("LOCALAPPDATA") or "") / "Temp"
    if temp_dir.is_dir():
        for cand in sorted(temp_dir.glob("agy-plugin-cli-*/gdrive.cmd"), reverse=True):
            if cand.is_file():
                return str(cand)
    return "gdrive"


def _run_gdrive(args, timeout=180):
    gbin = _find_gdrive_bin()
    proc = subprocess.run([gbin, *args], capture_output=True, text=True, timeout=timeout, check=False)
    return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()


def build_colab_code_bundle(out_path=None):
    """Package `cbm/*.py` and top-level world builder scripts into `spaice_code_bundle.zip` so Google Colab can run
    immediately from mounted Google Drive even when the GitHub `SpAIce` repository is private and no PAT is set."""
    work_dir = config.DATA / "colab"
    work_dir.mkdir(parents=True, exist_ok=True)
    zpath = Path(out_path) if out_path else (work_dir / COLAB_CODE_BUNDLE_NAME)
    root = config.TOOL_DIR
    added = 0
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        cbm_pkg = root / "cbm"
        if cbm_pkg.is_dir():
            for pyf in sorted(cbm_pkg.rglob("*.py")):
                if "__pycache__" in pyf.parts:
                    continue
                rel = pyf.relative_to(root).as_posix()
                zf.write(pyf, arcname=rel)
                added += 1
        for top_name in ("cbm.py", "build_us_sector.py", "build_asset_library.py", "README.md"):
            tp = root / top_name
            if tp.is_file():
                zf.write(tp, arcname=top_name)
                added += 1
    return {"path": zpath, "files": added, "size_bytes": zpath.stat().st_size}


def upload_or_update_drive_file(local_path, folder_id, state, logical_key=None, mime_type=None):
    """Upload `local_path` to Google Drive `folder_id`, or update in-place if already tracked or present in Drive."""
    p = Path(local_path)
    key = logical_key or f"{folder_id}:{p.name}"
    existing = (state.get("files") or {}).get(key)
    file_hash = hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.stat().st_size < 32 * 1024 * 1024 else f"sz:{p.stat().st_size}"
    if existing and existing.get("id") and existing.get("hash") == file_hash:
        return {"action": "unchanged", "name": p.name, "id": existing["id"], "size_bytes": p.stat().st_size}

    existing_id = str(existing.get("id") or "") if isinstance(existing, dict) else ""
    if not existing_id and logical_key:
        # Check if file already exists in target folder on Drive so we update in-place instead of duplicating
        rc_pre, out_pre, _ = _run_gdrive(["readonly", "search", "--name-exact", p.name, "--parent-id", folder_id, "--json"], timeout=30)
        if rc_pre == 0 and out_pre:
            try:
                arr_pre = json.loads(out_pre)
                if isinstance(arr_pre, list) and arr_pre and arr_pre[0].get("id"):
                    existing_id = str(arr_pre[0]["id"])
            except Exception:
                pass

    extra_mime = ["--mime-type", mime_type] if mime_type else []
    if existing_id:
        rc, out, err = _run_gdrive(["mutate", "update", existing_id, str(p), *extra_mime], timeout=300)
        if rc == 0:
            state["files"][key] = {"id": existing_id, "name": p.name, "folder_id": folder_id, "hash": file_hash, "updated": time.time()}
            return {"action": "updated", "name": p.name, "id": existing_id, "size_bytes": p.stat().st_size}

    rc, out, err = _run_gdrive(["mutate", "upload", str(p), "--parent", folder_id, *extra_mime, "--json"], timeout=300)
    if rc != 0:
        return {"action": "error", "name": p.name, "error": err or out or f"exit {rc}"}
    file_id = ""
    try:
        parsed = json.loads(out)
        if isinstance(parsed, dict):
            file_id = str(parsed.get("id") or "")
    except Exception:
        pass
    if not file_id:
        m = _ID_RE.search(out or "")
        if m:
            file_id = m.group(1)
    if not file_id:
        rc_s, out_s, _ = _run_gdrive(["readonly", "search", "--name-exact", p.name, "--parent-id", folder_id, "--json"], timeout=30)
        if rc_s == 0 and out_s:
            try:
                arr = json.loads(out_s)
                if isinstance(arr, list) and arr:
                    file_id = str(arr[0].get("id") or "")
            except Exception:
                pass
    if file_id:
        state["files"][key] = {"id": file_id, "name": p.name, "folder_id": folder_id, "hash": file_hash, "updated": time.time()}
    return {"action": "uploaded", "name": p.name, "id": file_id, "size_bytes": p.stat().st_size}


def sync_github(repo_dir=None, remote=DEFAULT_GITHUB_REMOTE, target_branch="main"):
    """Ensure `spaice` remote points to SpAIce repo and push current HEAD cleanly."""
    rdir = str(repo_dir or config.TOOL_DIR)
    git_base = ["git", "-c", f"safe.directory={Path(rdir).as_posix()}", "-C", rdir]
    rem = subprocess.run([*git_base, "remote", "get-url", remote], capture_output=True, text=True, check=False)
    if rem.returncode != 0:
        subprocess.run([*git_base, "remote", "add", remote, DEFAULT_GITHUB_URL], capture_output=True, text=True, check=False)

    branch_p = subprocess.run([*git_base, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, check=False)
    cur_branch = (branch_p.stdout or "").strip() or "HEAD"
    sha_p = subprocess.run([*git_base, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False)
    head_sha = (sha_p.stdout or "").strip()

    push_main = subprocess.run([*git_base, "push", remote, f"HEAD:refs/heads/{target_branch}"], capture_output=True, text=True, check=False)
    if push_main.returncode != 0:
        return {
            "ok": False,
            "remote": remote,
            "url": DEFAULT_GITHUB_URL,
            "branch": cur_branch,
            "head": head_sha,
            "error": (push_main.stderr or push_main.stdout or "").strip(),
        }
    return {
        "ok": True,
        "remote": remote,
        "url": DEFAULT_GITHUB_URL,
        "branch": cur_branch,
        "target_branch": target_branch,
        "head": head_sha,
        "message": (push_main.stderr or push_main.stdout or "synced").strip(),
    }


def sync_drive(include_large_weights=False):
    """Upload/update model weights, replay buffers, JSON telemetry logs, and backups into Google Drive `SpAIce`."""
    state = _load_state()
    folders = state.setdefault("folders", dict(DEFAULT_DRIVE_FOLDERS))
    artifacts = collect_spaice_artifacts(include_large_weights=include_large_weights)
    results = {}
    for cat, files in artifacts.items():
        fid = folders[cat]
        cat_res = []
        for fpath in files:
            logical_k = f"{cat}:{fpath.name}" if cat != "backups" else None
            cat_res.append(upload_or_update_drive_file(fpath, fid, state, logical_key=logical_k))
        results[cat] = cat_res
    state["last_sync"] = {"at": time.time(), "summary": {k: len(v) for k, v in results.items()}}
    _save_state(state)
    return {"ok": True, "folders": folders, "results": results}


def _normalize_state_slug(raw_state):
    s = re.sub(r"[^a-z0-9\s_-]+", "", str(raw_state or "").strip().lower())
    s = re.sub(r"[\s_]+", "-", s).strip("-")
    aliases = {
        "al": "alabama", "fl": "florida", "ga": "georgia", "tx": "texas", "ca": "california",
        "ny": "new-york", "nc": "north-carolina", "sc": "south-carolina", "tn": "tennessee",
        "wa": "washington", "co": "colorado", "il": "illinois", "ma": "massachusetts",
        "dc": "district-of-columbia", "va": "virginia", "az": "arizona", "nv": "nevada",
        "oh": "ohio", "pa": "pennsylvania", "mi": "michigan", "la": "louisiana", "ms": "mississippi",
    }
    return aliases.get(s, s)


def build_colab_notebook_and_job(world, radius_chunks=3, center_ix=0, center_iz=0, target_state="", include_cities=None, separate_workspace=True):
    """Generate job manifest, `spaice_code_bundle.zip`, and GPU-accelerated `.ipynb` notebook.
    When `target_state` is set (e.g. `'alabama'`), creates a dedicated per-state Colab workspace notebook & manifest."""
    geo = (world or {}).get("geo_anchor") or {"origin_lat": 25.7650, "origin_lon": -80.1918, "city": "Miami, FL", "sector_id": "us-fl-mia"}
    rad = max(1, min(8, int(radius_chunks or 3)))
    cix, ciz = int(center_ix or 0), int(center_iz or 0)
    st_slug = _normalize_state_slug(target_state)
    is_cities_only = st_slug in ("us-major-cities", "cities", "major-cities")
    if is_cities_only:
        st_slug = ""
        target_states = []
        inc_cities = True
        ws_tag = "US_Major_Cities"
        manifest_name = "colab_job_us_major_cities.json" if separate_workspace else COLAB_JOB_MANIFEST_NAME
        nb_name = "SpAIce_Colab_GPU_US_Major_Cities.ipynb" if separate_workspace else COLAB_NOTEBOOK_NAME
    elif st_slug and st_slug not in ("all", "bundle", "al-fl-ga"):
        target_states = [st_slug]
        inc_cities = bool(include_cities) if include_cities is not None else False
        ws_tag = st_slug.replace("-", "_").title()
        manifest_name = f"colab_job_{st_slug}.json" if separate_workspace else COLAB_JOB_MANIFEST_NAME
        nb_name = f"SpAIce_Colab_GPU_{ws_tag}.ipynb" if separate_workspace else COLAB_NOTEBOOK_NAME
    else:
        st_slug = ""
        target_states = list(DEFAULT_TARGET_STATES)
        inc_cities = bool(include_cities) if include_cities is not None else True
        ws_tag = "US_Cities_AL_FL_GA"
        manifest_name = COLAB_JOB_MANIFEST_NAME
        nb_name = COLAB_NOTEBOOK_NAME

    job_id = f"colab_{st_slug or 'multi'}_{time.strftime('%Y%m%d_%H%M%S')}"
    job = {
        "job_id": job_id,
        "workspace_tag": ws_tag,
        "target_state": st_slug or ("us_major_cities" if is_cities_only else "al_fl_ga_bundle"),
        "include_cities": inc_cities,
        "created_at": time.time(),
        "geo_anchor": geo,
        "scenery_override": (world or {}).get("scenery_override", "auto_regional"),
        "terrain_relief_scale": float((world or {}).get("terrain_relief_scale", 1.0)),
        "radius_chunks": rad,
        "center_ix": cix,
        "center_iz": ciz,
        "chunk_count": (rad * 2 + 1) ** 2,
        "major_cities": DEFAULT_MAJOR_US_CITIES if inc_cities else [],
        "target_states": target_states,
        "manifest_name": manifest_name,
        "notebook_name": nb_name,
        "github_url": DEFAULT_GITHUB_URL,
        "drive_folders": DEFAULT_DRIVE_FOLDERS,
    }
    work_dir = config.DATA / "colab"
    work_dir.mkdir(parents=True, exist_ok=True)
    job_path = work_dir / manifest_name
    job_path.write_text(json.dumps(job, indent=2), encoding="utf-8")
    bundle_info = build_colab_code_bundle(work_dir / COLAB_CODE_BUNDLE_NAME)

    scope_desc = (
        f"**Target State:** `{st_slug.upper()}` (`https://download.geofabrik.de/north-america/us/{st_slug}-latest.osm.pbf`)"
        if target_states == [st_slug] and st_slug
        else ("**Target Scope:** `20 Major US Cities`" if not target_states else "**Target Scope:** `20 Major US Cities + Alabama, Florida, Georgia`")
    )
    cell1_md = [
        f"# SpAIce 1:1 3D World — Colab GPU Builder ({ws_tag.replace('_', ' ')})\n",
        "\n",
        f"{scope_desc}\n",
        "\n",
        "Builds permanent, local-ready **SQLite 3D World Packs** (`.sqlite`) once on Colab GPU and saves them to **`SpAIce/world_assets/`** on Google Drive:\n",
        "1. **Real US Topography:** Downloads `30m` AWS Terrarium DEM tiles and bicubic-upsamples them on CUDA GPU (`T4` / `L4` / `A100`) into `chunk.elevation.heights`.\n",
        "2. **Real 1:1 Streets, Buildings, Signs & Flora:** Streams Geofabrik `.osm.pbf` state extracts + GPU DEM into resumable, checkpointed `.sqlite` packs.\n",
        "\n",
        "> **Zero Colab Streaming at Runtime:** Once built, click **`Pull Colab GPU World`** in Dispatch to download the `.sqlite` packs onto `D:\\TerraTwinMegaWorld\\world_packs\\` so your 16+ agents explore locally at `<1 ms`!\n",
    ]
    cell2_code = [
        "# 1. Mount Google Drive, Load SpAIce Codebase & Ensure PBF/DEM Dependencies\n",
        "import os, sys, json, shutil, subprocess, time, zipfile\n",
        "from pathlib import Path\n",
        "\n",
        "try:\n",
        "    from google.colab import drive\n",
        "    if not Path('/content/drive/MyDrive').exists() and not Path('/content/drive/My Drive').exists():\n",
        "        drive.mount('/content/drive')\n",
        "except ImportError:\n",
        "    pass\n",
        "\n",
        "_drive_base = Path('/content/drive/MyDrive') if Path('/content/drive/MyDrive').exists() else Path('/content/drive/My Drive')\n",
        "SPAICE_DRIVE = Path(os.environ.get('SPAICE_DRIVE_DIR') or str(_drive_base / 'SpAIce'))\n",
        "for _sub in ('world_assets', 'colab_outputs', 'telemetry_logs', 'backups', 'replay_buffers', 'model_weights'):\n",
        "    (SPAICE_DRIVE / _sub).mkdir(parents=True, exist_ok=True)\n",
        "\n",
        "os.environ.setdefault('TERRATWIN_STORAGE_ROOT', '/content/spaice_vault')\n",
        "Path(os.environ['TERRATWIN_STORAGE_ROOT']).mkdir(parents=True, exist_ok=True)\n",
        "\n",
        "gh_tok = ''\n",
        "try:\n",
        "    from google.colab import userdata\n",
        "    gh_tok = (userdata.get('GITHUB_TOKEN') or '').strip()\n",
        "except Exception:\n",
        "    gh_tok = (os.environ.get('GITHUB_TOKEN') or '').strip()\n",
        "\n",
        "REPO_DIR = Path(os.environ.get('SPAICE_REPO_DIR') or '/content/SpAIce')\n",
        "BUNDLE_ZIP = SPAICE_DRIVE / 'spaice_code_bundle.zip'\n",
        "_git_env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0'}\n",
        "_code_source = ''\n",
        "\n",
        "if gh_tok:\n",
        "    _auth_url = f'https://x-access-token:{gh_tok}@github.com/benjaminmatthewscctv-dev/SpAIce.git'\n",
        "    if (REPO_DIR / '.git').exists():\n",
        "        _r = subprocess.run(['git', '-C', str(REPO_DIR), 'pull', _auth_url, 'main', '--ff-only'], env=_git_env, capture_output=True, text=True)\n",
        "        if _r.returncode == 0:\n",
        "            _code_source = 'GitHub private repo (git pull)'\n",
        "    else:\n",
        "        if REPO_DIR.exists():\n",
        "            shutil.rmtree(REPO_DIR)\n",
        "        _r = subprocess.run(['git', 'clone', _auth_url, str(REPO_DIR)], env=_git_env, capture_output=True, text=True)\n",
        "        if _r.returncode == 0:\n",
        "            _code_source = 'GitHub private repo (git clone)'\n",
        "\n",
        "if not _code_source:\n",
        "    if BUNDLE_ZIP.is_file():\n",
        "        REPO_DIR.mkdir(parents=True, exist_ok=True)\n",
        "        with zipfile.ZipFile(BUNDLE_ZIP, 'r') as _zf:\n",
        "            _zf.extractall(REPO_DIR)\n",
        "        _code_source = f'Google Drive bundle ({BUNDLE_ZIP})'\n",
        "    elif (REPO_DIR / 'cbm').is_dir():\n",
        "        _code_source = 'Existing /content/SpAIce workspace'\n",
        "    else:\n",
        "        raise FileNotFoundError(f'Missing {BUNDLE_ZIP} on Drive and GITHUB_TOKEN not set.')\n",
        "\n",
        "if str(REPO_DIR) not in sys.path:\n",
        "    sys.path.insert(0, str(REPO_DIR))\n",
        "\n",
        "try:\n",
        "    import osmium  # noqa: F401\n",
        "except ImportError:\n",
        "    if not os.environ.get('SPAICE_SKIP_PIP'):\n",
        "        subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'osmium', 'pillow'], check=False)\n",
        "\n",
        "import torch\n",
        "device = 'cuda' if torch.cuda.is_available() else 'cpu'\n",
        "gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU Fallback'\n",
        "print(f'✅ Loaded SpAIce codebase from: {_code_source}')\n",
        "print(f'🚀 Active Colab Compute: {device.upper()} ({gpu_name})')\n",
    ]
    cell3_code = [
        "# 2. Real AWS Terrarium 30m DEM GPU Sampler + SQLite World Pack Utilities\n",
        "import io, math, sqlite3, zlib, urllib.request\n",
        "import torch.nn.functional as F\n",
        "from PIL import Image\n",
        "import numpy as np\n",
        "from cbm import earth_stream, world_sim\n",
        "\n",
        f"job_file = SPAICE_DRIVE / '{manifest_name}'\n",
        "if not job_file.exists():\n",
        "    job_file = SPAICE_DRIVE / 'colab_job_manifest.json'\n",
        "job = json.loads(job_file.read_text(encoding='utf-8')) if job_file.exists() else {\n",
        f"    'job_id': '{job_id}',\n",
        "    'geo_anchor': {'origin_lat': 25.7650, 'origin_lon': -80.1918, 'city': 'Miami, FL', 'sector_id': 'us-fl-mia'},\n",
        "    'scenery_override': 'auto_regional',\n",
        "    'terrain_relief_scale': 1.0,\n",
        "    'radius_chunks': 3,\n",
        f"    'include_cities': {repr(inc_cities)},\n",
        f"    'major_cities': {repr(DEFAULT_MAJOR_US_CITIES if inc_cities else [])},\n",
        f"    'target_states': {repr(target_states)},\n",
        "}\n",
        "print(f\"📋 Active Job: {job.get('job_id')} | States: {job.get('target_states')} | Cities: {len(job.get('major_cities') or [])}\")\n",
        "\n",
        "PROGRESS_FILE = SPAICE_DRIVE / 'world_assets' / 'world_build_progress.json'\n",
        "progress = json.loads(PROGRESS_FILE.read_text(encoding='utf-8')) if PROGRESS_FILE.exists() else {'completed_packs': [], 'stats': {}}\n",
        "DEM_CACHE_DIR = Path(os.environ['TERRATWIN_STORAGE_ROOT']) / 'dem_tiles'\n",
        "DEM_CACHE_DIR.mkdir(parents=True, exist_ok=True)\n",
        "_dem_tensor_cache = {}\n",
        "\n",
        "def _latlon_to_tile_xy(lat, lon, z):\n",
        "    n = 2.0 ** z\n",
        "    tx = (lon + 180.0) / 360.0 * n\n",
        "    lat_r = math.radians(max(-85.0, min(85.0, lat)))\n",
        "    ty = (1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n\n",
        "    return tx, ty\n",
        "\n",
        "def _get_terrarium_tensor(z, ix, iy):\n",
        "    key = (z, ix, iy)\n",
        "    if key in _dem_tensor_cache:\n",
        "        return _dem_tensor_cache[key]\n",
        "    tfile = DEM_CACHE_DIR / f'{z}_{ix}_{iy}.png'\n",
        "    if not tfile.is_file() and not os.environ.get('SPAICE_OFFLINE_DEM'):\n",
        "        url = f'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{ix}/{iy}.png'\n",
        "        try:\n",
        "            req = urllib.request.Request(url, headers={'User-Agent': 'SpAIce-Colab-WorldBuilder/1.0'})\n",
        "            with urllib.request.urlopen(req, timeout=8.0) as resp:\n",
        "                tfile.write_bytes(resp.read())\n",
        "        except Exception:\n",
        "            pass\n",
        "    if tfile.is_file():\n",
        "        arr = np.asarray(Image.open(tfile).convert('RGB'), dtype=np.float32)\n",
        "        elev = (arr[:, :, 0] * 256.0 + arr[:, :, 1] + arr[:, :, 2] / 256.0) - 32768.0\n",
        "        ten = torch.from_numpy(elev).to(device).unsqueeze(0).unsqueeze(0)\n",
        "        if len(_dem_tensor_cache) > 128:\n",
        "            _dem_tensor_cache.clear()\n",
        "        _dem_tensor_cache[key] = ten\n",
        "        return ten\n",
        "    return None\n",
        "\n",
        "def sample_gpu_dem_grid(clat, clon, datum_asl_m=None, subs=16, zoom=11):\n",
        "    cos_lat = max(0.25, math.cos(math.radians(clat)))\n",
        "    dlat = 160.0 / 111132.0\n",
        "    dlon = 160.0 / (111412.0 * cos_lat)\n",
        "    tx0, ty0 = _latlon_to_tile_xy(clat + dlat, clon - dlon, zoom)\n",
        "    tx1, ty1 = _latlon_to_tile_xy(clat - dlat, clon + dlon, zoom)\n",
        "    cx_tile, cy_tile = int(math.floor((tx0 + tx1) * 0.5)), int(math.floor((ty0 + ty1) * 0.5))\n",
        "    ten = _get_terrarium_tensor(zoom, cx_tile, cy_tile)\n",
        "    if ten is None:\n",
        "        biome = earth_stream.classify_us_biome(clat, clon)\n",
        "        tp = earth_stream.build_terrain_params(clat, clon, biome)\n",
        "        eg = earth_stream.build_chunk_elevation_grid(0.0, 0.0, tp, subdivisions=subs)\n",
        "        eg['is_real_dem'] = False\n",
        "        return eg\n",
        "    u0 = (tx0 - cx_tile) * 2.0 - 1.0\n",
        "    u1 = (tx1 - cx_tile) * 2.0 - 1.0\n",
        "    v0 = (ty0 - cy_tile) * 2.0 - 1.0\n",
        "    v1 = (ty1 - cy_tile) * 2.0 - 1.0\n",
        "    xs = torch.linspace(u0, u1, subs + 1, device=device)\n",
        "    zs = torch.linspace(v0, v1, subs + 1, device=device)\n",
        "    gz, gx = torch.meshgrid(zs, xs, indexing='ij')\n",
        "    grid = torch.stack([gx, gz], dim=-1).unsqueeze(0)\n",
        "    sampled = F.grid_sample(ten, grid, mode='bicubic', padding_mode='border', align_corners=True).squeeze()\n",
        "    base_m = float(datum_asl_m) if datum_asl_m is not None else float(sampled.min().item())\n",
        "    rel = torch.round((sampled - base_m) * 100.0) / 100.0\n",
        "    min_y, max_y = float(rel.min().item()), float(rel.max().item())\n",
        "    return {\n",
        "        'subdivisions': subs,\n",
        "        'step_m': round(320.0 / subs, 2),\n",
        "        'min_y_m': round(min_y, 2),\n",
        "        'max_y_m': round(max_y, 2),\n",
        "        'relief_span_m': round(max_y - min_y, 2),\n",
        "        'base_asl_m': round(base_m, 1),\n",
        "        'is_real_dem': True,\n",
        "        'heights': rel.cpu().tolist(),\n",
        "    }\n",
        "\n",
        "def open_world_pack_db(db_path):\n",
        "    conn = sqlite3.connect(str(db_path))\n",
        "    conn.execute('PRAGMA journal_mode=WAL')\n",
        "    conn.execute('PRAGMA synchronous=NORMAL')\n",
        "    conn.execute('''CREATE TABLE IF NOT EXISTS chunks (\n",
        "        cell_key TEXT PRIMARY KEY,\n",
        "        lat REAL NOT NULL,\n",
        "        lon REAL NOT NULL,\n",
        "        payload_zlib BLOB NOT NULL\n",
        "    )''')\n",
        "    conn.execute('CREATE INDEX IF NOT EXISTS idx_chunks_latlon ON chunks(lat, lon)')\n",
        "    conn.commit()\n",
        "    return conn\n",
        "\n",
        "print('✅ GPU DEM Sampler & SQLite World Pack engine ready.')\n",
    ]
    cell4_code = [
        "# 3. Build Major US Cities Pack (us_major_cities.sqlite) with Real DEM Hills + OSM Streets, Buildings & Signs\n",
        "cities_db_local = Path(os.environ['TERRATWIN_STORAGE_ROOT']) / 'us_major_cities.sqlite'\n",
        "cities_db_drive = SPAICE_DRIVE / 'world_assets' / 'us_major_cities.sqlite'\n",
        "\n",
        "if job.get('include_cities', True) and job.get('major_cities') and 'us_major_cities' not in progress.get('completed_packs', []):\n",
        "    conn = open_world_pack_db(cities_db_local)\n",
        "    t_cities = time.perf_counter()\n",
        "    total_city_chunks = 0\n",
        "    use_live_osm = not bool(os.environ.get('SPAICE_OFFLINE_OSM'))\n",
        "    for city in job.get('major_cities', []):\n",
        "        olat, olon = float(city['lat']), float(city['lon'])\n",
        "        rad = int(city.get('radius', 4))\n",
        "        datum_eg = sample_gpu_dem_grid(olat, olon, datum_asl_m=None, subs=16, zoom=12)\n",
        "        datum_asl = datum_eg.get('base_asl_m', 18.0)\n",
        "        w_ctx = {\n",
        "            'geo_anchor': {'origin_lat': olat, 'origin_lon': olon, 'city': city['name'], 'sector_id': f\"us-{city['id']}\"},\n",
        "            'buildings': [], 'city_props': [],\n",
        "        }\n",
        "        batch_rows = []\n",
        "        for dx in range(-rad, rad + 1):\n",
        "            for dz in range(-rad, rad + 1):\n",
        "                chk = earth_stream.stream_chunk(w_ctx, ix=dx, iz=dz, live_osm=use_live_osm and abs(dx) <= 1 and abs(dz) <= 1, delivery_mode='ultra')\n",
        "                clat, clon = chk['center']['lat'], chk['center']['lon']\n",
        "                cx, cz = chk['center']['x'], chk['center']['z']\n",
        "                dem_eg = sample_gpu_dem_grid(clat, clon, datum_asl_m=datum_asl, subs=16, zoom=12)\n",
        "                # Store chunk geometry relative to its own center (0, 0) so any origin anchor can load it!\n",
        "                import importlib\n",
        "                from cbm import megaworld_storage\n",
        "                if not hasattr(megaworld_storage, '_shift_chunk_geom'):\n",
        "                    importlib.reload(megaworld_storage)\n",
        "                _shift_fn = getattr(megaworld_storage, '_shift_chunk_geom', None)\n",
        "                if _shift_fn is not None:\n",
        "                    rel_chk = _shift_fn(chk, -cx, -cz)\n",
        "                else:\n",
        "                    rel_chk = dict(chk)\n",
        "                    rel_chk['buildings'] = [{**b, 'cx': round(float(b.get('cx', 0)) - cx, 2), 'cz': round(float(b.get('cz', 0)) - cz, 2), 'footprint': [[round(p[0] - cx, 2), round(p[1] - cz, 2)] for p in (b.get('footprint') or [])]} for b in (chk.get('buildings') or [])]\n",
        "                    rel_chk['roads'] = [{**r, 'points': [[round(p[0] - cx, 2), round(p[1] - cz, 2)] for p in (r.get('points') or [])]} for r in (chk.get('roads') or [])]\n",
        "                    for _lk in ('world_objects', 'flora', 'guardrails', 'crosswalks', 'parked_cars'):\n",
        "                        rel_chk[_lk] = [{**it, 'x': round(float(it.get('x', 0)) - cx, 2), 'z': round(float(it.get('z', 0)) - cz, 2)} for it in (chk.get(_lk) or [])]\n",
        "                rel_chk['elevation'] = dem_eg\n",
        "                rel_chk['source'] = 'world_pack:us_major_cities'\n",
        "                cell_key = f\"{city['id']}:{dx}:{dz}\"\n",
        "                blob = zlib.compress(json.dumps(rel_chk, separators=(',', ':')).encode('utf-8'), level=6)\n",
        "                batch_rows.append((cell_key, clat, clon, blob))\n",
        "                total_city_chunks += 1\n",
        "        conn.executemany('INSERT OR REPLACE INTO chunks(cell_key, lat, lon, payload_zlib) VALUES (?, ?, ?, ?)', batch_rows)\n",
        "        conn.commit()\n",
        "        print(f\"  🏙️ {city['name']}: compiled {len(batch_rows)} 3D chunks (DEM base {datum_asl}m ASL)\")\n",
        "    conn.close()\n",
        "    shutil.copy2(cities_db_local, cities_db_drive)\n",
        "    progress.setdefault('completed_packs', []).append('us_major_cities')\n",
        "    progress.setdefault('stats', {})['us_major_cities'] = {'chunks': total_city_chunks, 'elapsed_s': round(time.perf_counter() - t_cities, 1)}\n",
        "    PROGRESS_FILE.write_text(json.dumps(progress, indent=2), encoding='utf-8')\n",
        "    print(f'✅ Saved us_major_cities.sqlite ({total_city_chunks} chunks) -> {cities_db_drive}')\n",
        "else:\n",
        "    print('⏭️ Major US Cities skipped (disabled for single-state workspace or already completed).')\n",
    ]
    cell5_code = [
        "# 4. Compile Full 1:1 State Packs (Alabama, Florida, Georgia) via Geofabrik .osm.pbf + GPU 30m DEM\n",
        "from collections import defaultdict\n",
        "import osmium\n",
        "\n",
        "class StateCellCollector(osmium.SimpleHandler):\n",
        "    def __init__(self):\n",
        "        super().__init__()\n",
        "        self.cells = defaultdict(lambda: {'roads': [], 'buildings': [], 'world_objects': []})\n",
        "        self.node_count = 0\n",
        "        self.way_count = 0\n",
        "\n",
        "    def _cell_coords(self, lat, lon):\n",
        "        lat_step = 320.0 / 111132.0\n",
        "        lon_step = 320.0 / (111412.0 * max(0.25, math.cos(math.radians(lat))))\n",
        "        gx = int(math.floor(lon / lon_step))\n",
        "        gz = int(math.floor(lat / lat_step))\n",
        "        clat = (gz + 0.5) * lat_step\n",
        "        clon = (gx + 0.5) * lon_step\n",
        "        return (gx, gz), clat, clon\n",
        "\n",
        "    def _to_local(self, lat, lon, clat, clon):\n",
        "        cos_lat = max(0.25, math.cos(math.radians(clat)))\n",
        "        return round((lon - clon) * 111412.0 * cos_lat, 2), round(-(lat - clat) * 111132.0, 2)\n",
        "\n",
        "    def node(self, n):\n",
        "        if not n.location.valid():\n",
        "            return\n",
        "        t = n.tags\n",
        "        hw = t.get('highway')\n",
        "        em = t.get('emergency')\n",
        "        nat = t.get('natural')\n",
        "        if hw in ('traffic_signals', 'stop', 'give_way', 'street_lamp', 'crossing', 'bus_stop') or em == 'fire_hydrant' or nat == 'tree':\n",
        "            (gx, gz), clat, clon = self._cell_coords(n.location.lat, n.location.lon)\n",
        "            lx, lz = self._to_local(n.location.lat, n.location.lon, clat, clon)\n",
        "            kind = 'fire_hydrant' if em == 'fire_hydrant' else ('tree' if nat == 'tree' else ('bus_shelter' if hw == 'bus_stop' else ('streetlight' if hw == 'street_lamp' else 'traffic_signal')))\n",
        "            cell = self.cells[(gx, gz, round(clat, 5), round(clon, 5))]\n",
        "            if len(cell['world_objects']) < 60:\n",
        "                cell['world_objects'].append({'kind': kind, 'x': lx, 'z': lz, 'label': t.get('name') or hw or kind})\n",
        "            self.node_count += 1\n",
        "\n",
        "    def way(self, w):\n",
        "        t = w.tags\n",
        "        hw = t.get('highway')\n",
        "        bld = t.get('building')\n",
        "        if not hw and not bld:\n",
        "            return\n",
        "        pts_ll = [(nd.lat, nd.lon) for nd in w.nodes if nd.location.valid()]\n",
        "        if len(pts_ll) < 2:\n",
        "            return\n",
        "        lat0, lon0 = pts_ll[0]\n",
        "        (gx, gz), clat, clon = self._cell_coords(lat0, lon0)\n",
        "        cell = self.cells[(gx, gz, round(clat, 5), round(clon, 5))]\n",
        "        if hw and len(cell['roads']) < 24:\n",
        "            pts_xz = [list(self._to_local(la, lo, clat, clon)) for la, lo in pts_ll[:20]]\n",
        "            rw = 13.0 if hw in ('motorway', 'trunk', 'primary') else (10.0 if hw in ('secondary', 'tertiary') else 7.5)\n",
        "            cell['roads'].append({'id': f'w{w.id}', 'highway': hw, 'width_m': rw, 'points': pts_xz})\n",
        "        elif bld and len(pts_ll) >= 3 and len(cell['buildings']) < 45:\n",
        "            fp = [list(self._to_local(la, lo, clat, clon)) for la, lo in pts_ll[:12]]\n",
        "            xs, zs = [p[0] for p in fp], [p[1] for p in fp]\n",
        "            cx, cz = round(sum(xs) / len(xs), 2), round(sum(zs) / len(zs), 2)\n",
        "            sx, sz = round(max(4.5, max(xs) - min(xs)), 2), round(max(4.5, max(zs) - min(zs)), 2)\n",
        "            try:\n",
        "                lvls = max(1, min(40, int(str(t.get('building:levels') or '2').split('.')[0])))\n",
        "            except ValueError:\n",
        "                lvls = 2\n",
        "            is_house = bld in ('house', 'detached', 'residential', 'bungalow') or lvls <= 2\n",
        "            biome = earth_stream.classify_us_biome(clat, clon)\n",
        "            cell['buildings'].append({\n",
        "                'id': f'b{w.id}', 'cx': cx, 'cz': cz, 'span_x': sx, 'span_z': sz,\n",
        "                'height_m': round(lvls * 3.4, 1), 'is_house': is_house,\n",
        "                'zone': 'residential' if is_house else 'business',\n",
        "                'wall_color': biome['residential_walls'][0] if is_house else biome['commercial_walls'][0],\n",
        "                'roof_color': biome['residential_roofs'][0],\n",
        "                'footprint': fp,\n",
        "                'arch': earth_stream._building_architecture_details(biome, 'residential' if is_house else 'business', lvls * 3.4, is_house, w.id % 100),\n",
        "            })\n",
        "        self.way_count += 1\n",
        "\n",
        "for st_name in job.get('target_states', ['alabama', 'florida', 'georgia']):\n",
        "    if st_name in progress.get('completed_packs', []):\n",
        "        print(f'⏭️ {st_name}.sqlite already completed (skipping).')\n",
        "        continue\n",
        "    pbf_path = Path(os.environ['TERRATWIN_STORAGE_ROOT']) / f'{st_name}-latest.osm.pbf'\n",
        "    if not pbf_path.is_file() and not os.environ.get('SPAICE_SKIP_PBF_DOWNLOAD'):\n",
        "        pbf_url = f'https://download.geofabrik.de/north-america/us/{st_name}-latest.osm.pbf'\n",
        "        print(f'⬇️ Downloading {pbf_url} ...')\n",
        "        urllib.request.urlretrieve(pbf_url, str(pbf_path))\n",
        "    if not pbf_path.is_file():\n",
        "        print(f'⚠️ Skipping {st_name} (offline / no PBF file at {pbf_path})')\n",
        "        continue\n",
        "    t_st = time.perf_counter()\n",
        "    handler = StateCellCollector()\n",
        "    handler.apply_file(str(pbf_path), locations=True, idx='flex_mem')\n",
        "    db_local = Path(os.environ['TERRATWIN_STORAGE_ROOT']) / f'{st_name}.sqlite'\n",
        "    db_drive = SPAICE_DRIVE / 'world_assets' / f'{st_name}.sqlite'\n",
        "    conn = open_world_pack_db(db_local)\n",
        "    batch, cnt = [], 0\n",
        "    for idx_c, ((gx, gz, clat, clon), cell) in enumerate(handler.cells.items()):\n",
        "        biome = earth_stream.classify_us_biome(clat, clon)\n",
        "        so, fl, gr, cw, pc, tl = earth_stream._synthesize_street_life(cell['roads'], cell['buildings'], abs(gx * 31 + gz * 17), biome=biome)\n",
        "        dem_eg = sample_gpu_dem_grid(clat, clon, datum_asl_m=biome.get('base_elevation_asl_m', 40.0), subs=16, zoom=11)\n",
        "        payload_obj = {\n",
        "            'source': f'world_pack:{st_name}',\n",
        "            'biome_id': biome['id'],\n",
        "            'buildings': cell['buildings'],\n",
        "            'roads': cell['roads'],\n",
        "            'zones': [],\n",
        "            'world_objects': (cell['world_objects'] + so)[:80],\n",
        "            'flora': fl,\n",
        "            'guardrails': gr,\n",
        "            'crosswalks': cw,\n",
        "            'parked_cars': pc,\n",
        "            'traffic_lanes': tl,\n",
        "            'elevation': dem_eg,\n",
        "        }\n",
        "        blob = zlib.compress(json.dumps(payload_obj, separators=(',', ':')).encode('utf-8'), level=6)\n",
        "        batch.append((f'{st_name}:{gx}:{gz}', clat, clon, blob))\n",
        "        cnt += 1\n",
        "        if len(batch) >= 5000:\n",
        "            conn.executemany('INSERT OR REPLACE INTO chunks(cell_key, lat, lon, payload_zlib) VALUES (?, ?, ?, ?)', batch)\n",
        "            conn.commit()\n",
        "            batch.clear()\n",
        "    if batch:\n",
        "        conn.executemany('INSERT OR REPLACE INTO chunks(cell_key, lat, lon, payload_zlib) VALUES (?, ?, ?, ?)', batch)\n",
        "        conn.commit()\n",
        "    conn.close()\n",
        "    shutil.copy2(db_local, db_drive)\n",
        "    progress.setdefault('completed_packs', []).append(st_name)\n",
        "    progress.setdefault('stats', {})[st_name] = {'chunks': cnt, 'ways': handler.way_count, 'nodes': handler.node_count, 'elapsed_s': round(time.perf_counter() - t_st, 1)}\n",
        "    PROGRESS_FILE.write_text(json.dumps(progress, indent=2), encoding='utf-8')\n",
        "    print(f'✅ Completed {st_name}.sqlite ({cnt} chunks) in {progress[\"stats\"][st_name][\"elapsed_s\"]}s -> {db_drive}')\n",
        "\n",
        "telemetry_out = SPAICE_DRIVE / 'telemetry_logs' / 'colab_last_run.json'\n",
        "telemetry_out.write_text(json.dumps({'job_id': job['job_id'], 'gpu': gpu_name, 'progress': progress, 'completed_at': time.time()}, indent=2), encoding='utf-8')\n",
        "print('🎉 All scheduled World Packs saved to Drive SpAIce/world_assets! Click \"Pull Colab GPU World\" in Dispatch to sync to D:\\\\.')\n",
    ]

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "colab": {"provenance": [], "gpuType": "T4"},
            "kernelspec": {"display_name": "Python 3", "name": "python3"},
            "accelerator": "GPU",
        },
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": cell1_md},
            {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": cell2_code},
            {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": cell3_code},
            {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": cell4_code},
            {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": cell5_code},
        ],
    }
    nb_path = work_dir / nb_name
    nb_path.write_text(json.dumps(nb, indent=2), encoding="utf-8")
    return {
        "job": job,
        "job_path": job_path,
        "bundle_path": bundle_info["path"],
        "notebook_path": nb_path,
        "manifest_name": manifest_name,
        "notebook_name": nb_name,
        "target_state": st_slug or ("us_major_cities" if is_cities_only else "all"),
    }


def dispatch_colab_job(world, radius_chunks=3, center_ix=0, center_iz=0, target_state="", include_cities=None, separate_workspace=True):
    """Export current world job manifest, code bundle zip, and Colab GPU notebook to Google Drive `SpAIce`."""
    state = _load_state()
    folders = state.setdefault("folders", dict(DEFAULT_DRIVE_FOLDERS))
    built = build_colab_notebook_and_job(
        world,
        radius_chunks=radius_chunks,
        center_ix=center_ix,
        center_iz=center_iz,
        target_state=target_state,
        include_cities=include_cities,
        separate_workspace=separate_workspace,
    )
    bundle_res = upload_or_update_drive_file(built["bundle_path"], folders["root"], state, logical_key=f"root:{COLAB_CODE_BUNDLE_NAME}")
    job_res = upload_or_update_drive_file(built["job_path"], folders["root"], state, logical_key=f"root:{built['manifest_name']}")
    nb_res = upload_or_update_drive_file(
        built["notebook_path"],
        folders["root"],
        state,
        logical_key=f"root:{built['notebook_name']}",
        mime_type="application/vnd.google-colaboratory",
    )
    nb_id = nb_res.get("id") or ""
    colab_url = f"https://colab.research.google.com/drive/{nb_id}" if nb_id else f"https://drive.google.com/drive/folders/{folders['root']}"
    ws_key = built["target_state"]
    state.setdefault("colab_workspaces", {})[ws_key] = {
        "target_state": ws_key,
        "notebook_name": built["notebook_name"],
        "manifest_name": built["manifest_name"],
        "notebook_id": nb_id,
        "colab_url": colab_url,
        "updated_at": time.time(),
    }
    state["last_colab"] = {
        "dispatched_at": time.time(),
        "job_id": built["job"]["job_id"],
        "target_state": ws_key,
        "notebook_name": built["notebook_name"],
        "notebook_id": nb_id,
        "colab_url": colab_url,
        "chunk_count": built["job"]["chunk_count"],
    }
    _save_state(state)
    return {
        "ok": nb_res.get("action") != "error",
        "job": built["job"],
        "target_state": ws_key,
        "notebook_name": built["notebook_name"],
        "notebook_id": nb_id,
        "colab_url": colab_url,
        "colab_workspaces": state.get("colab_workspaces", {}),
        "drive_bundle": bundle_res,
        "drive_job": job_res,
        "drive_notebook": nb_res,
    }


def _parse_item_specs(items_prompt):
    raw = str(items_prompt or "").strip()
    if not raw:
        raw = "solar drone dock, roadside taco stand, retro phone booth, traffic cone cluster, park fountain, ev scooter rack, weather radar beacon, cyber vending machine"
    parts = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"[,;\n]+", raw) if p.strip()]
    out = []
    seen = set()
    for p in parts[:40]:
        slug = re.sub(r"[^a-z0-9]+", "_", p.lower()).strip("_")[:36] or f"item_{len(out)+1}"
        if slug in seen:
            continue
        seen.add(slug)
        out.append({"slug": slug, "label": p[:48]})
    return out


def build_colab_item_pack_notebook_and_job(world, items_prompt="", pack_name="custom_agent_items"):
    """Generate a dedicated Colab GPU Item Pack workspace (`SpAIce_Colab_GPU_Item_Pack.ipynb`) + manifest
    to synthesize multi-part 3D miscellaneous objects & props for agents to place and use in the 3D world."""
    items = _parse_item_specs(items_prompt)
    clean_pack = re.sub(r"[^a-z0-9_-]+", "_", str(pack_name or "custom_agent_items").strip().lower()).strip("_") or "custom_agent_items"
    job_id = f"itempack_{clean_pack}_{time.strftime('%Y%m%d_%H%M%S')}"
    geo = (world or {}).get("geo_anchor") or {"origin_lat": 25.7650, "origin_lon": -80.1918, "city": "Miami, FL"}
    job = {
        "job_id": job_id,
        "pack_name": clean_pack,
        "created_at": time.time(),
        "geo_anchor": geo,
        "items_prompt": str(items_prompt or ""),
        "items": items,
        "drive_folders": DEFAULT_DRIVE_FOLDERS,
    }
    work_dir = config.DATA / "colab"
    work_dir.mkdir(parents=True, exist_ok=True)
    job_path = work_dir / COLAB_ITEM_PACK_MANIFEST
    job_path.write_text(json.dumps(job, indent=2), encoding="utf-8")
    bundle_info = build_colab_code_bundle(work_dir / COLAB_CODE_BUNDLE_NAME)

    cell1_md = [
        f"# SpAIce 3D Agent Item Pack Builder (`{clean_pack}`)\n",
        "\n",
        "Generates multi-part PBR 3D miscellaneous objects & interactive props on Colab GPU from your Dispatch prompt box,\n",
        "exports them to **`SpAIce/colab_outputs/`** & **`SpAIce/world_assets/`**, and syncs directly into your agents' 3D world inventory!\n",
    ]
    cell2_code = [
        "# 1. Mount Google Drive, Load SpAIce Codebase & Initialize GPU\n",
        "import os, sys, json, shutil, time, zipfile\n",
        "from pathlib import Path\n",
        "\n",
        "try:\n",
        "    from google.colab import drive\n",
        "    if not Path('/content/drive/MyDrive').exists() and not Path('/content/drive/My Drive').exists():\n",
        "        drive.mount('/content/drive')\n",
        "except ImportError:\n",
        "    pass\n",
        "\n",
        "_drive_base = Path('/content/drive/MyDrive') if Path('/content/drive/MyDrive').exists() else Path('/content/drive/My Drive')\n",
        "SPAICE_DRIVE = Path(os.environ.get('SPAICE_DRIVE_DIR') or str(_drive_base / 'SpAIce'))\n",
        "for _sub in ('world_assets', 'colab_outputs', 'telemetry_logs', 'backups'):\n",
        "    (SPAICE_DRIVE / _sub).mkdir(parents=True, exist_ok=True)\n",
        "\n",
        "REPO_DIR = Path(os.environ.get('SPAICE_REPO_DIR') or '/content/SpAIce')\n",
        "BUNDLE_ZIP = SPAICE_DRIVE / 'spaice_code_bundle.zip'\n",
        "if BUNDLE_ZIP.is_file():\n",
        "    REPO_DIR.mkdir(parents=True, exist_ok=True)\n",
        "    with zipfile.ZipFile(BUNDLE_ZIP, 'r') as _zf:\n",
        "        _zf.extractall(REPO_DIR)\n",
        "if str(REPO_DIR) not in sys.path:\n",
        "    sys.path.insert(0, str(REPO_DIR))\n",
        "\n",
        "import torch\n",
        "device = 'cuda' if torch.cuda.is_available() else 'cpu'\n",
        "gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU Fallback'\n",
        "print(f'🚀 Colab Item Pack Compute: {device.upper()} ({gpu_name})')\n",
    ]
    cell3_code = [
        "# 2. GPU Procedural Multi-Part 3D Asset Synthesis for Agent Item Pack\n",
        "import hashlib, math\n",
        "manifest_file = SPAICE_DRIVE / 'colab_item_pack_manifest.json'\n",
        "job = json.loads(manifest_file.read_text(encoding='utf-8')) if manifest_file.exists() else {\n",
        f"    'job_id': '{job_id}', 'pack_name': '{clean_pack}',\n",
        f"    'items': {repr(items)},\n",
        "    'geo_anchor': {'origin_lat': 25.7650, 'origin_lon': -80.1918, 'city': 'Miami, FL'},\n",
        "}\n",
        "\n",
        "_PALETTE = ['#38bdf8', '#f59e0b', '#4ade80', '#f472b6', '#a855f7', '#fb7185', '#facc15', '#2dd4bf']\n",
        "def synthesize_gpu_item_blueprint(spec, idx):\n",
        "    slug, label = spec['slug'], spec['label']\n",
        "    h_val = int(hashlib.sha1(slug.encode('utf-8')).hexdigest()[:8], 16)\n",
        "    t_vec = torch.tensor([(h_val % 97) / 97.0, ((h_val >> 5) % 89) / 89.0, ((h_val >> 11) % 83) / 83.0], device=device)\n",
        "    dims = (torch.tensor([1.2, 1.4, 1.2], device=device) + t_vec * torch.tensor([2.4, 2.2, 2.0], device=device)).cpu().tolist()\n",
        "    w_m, h_m, d_m = [round(x, 2) for x in dims]\n",
        "    col = _PALETTE[(h_val + idx) % len(_PALETTE)]\n",
        "    parts = [\n",
        "        {'shape': 'box', 'x': 0.0, 'y': 0.12, 'z': 0.0, 'w': round(w_m * 1.05, 2), 'h': 0.24, 'd': round(d_m * 1.05, 2), 'color': '#334155', 'metalness': 0.65, 'roughness': 0.35},\n",
        "        {'shape': 'box', 'x': 0.0, 'y': round(0.24 + h_m * 0.42, 2), 'z': 0.0, 'w': round(w_m * 0.86, 2), 'h': round(h_m * 0.84, 2), 'd': round(d_m * 0.86, 2), 'color': col, 'metalness': 0.25, 'roughness': 0.45},\n",
        "        {'shape': 'cylinder', 'x': 0.0, 'y': round(0.24 + h_m * 0.90, 2), 'z': 0.0, 'w': round(min(w_m, d_m) * 0.55, 2), 'h': 0.28, 'd': round(min(w_m, d_m) * 0.55, 2), 'color': '#e2e8f0', 'emissive': col, 'metalness': 0.4, 'roughness': 0.2},\n",
        "    ]\n",
        "    if any(k in slug for k in ('cone', 'beacon', 'tower', 'pole', 'fountain')):\n",
        "        parts.append({'shape': 'cylinder', 'x': 0.0, 'y': round(h_m + 0.55, 2), 'z': 0.0, 'w': 0.22, 'h': 0.75, 'd': 0.22, 'color': '#fde047', 'emissive': '#f59e0b', 'metalness': 0.5, 'roughness': 0.25})\n",
        "    elif any(k in slug for k in ('stand', 'booth', 'dock', 'rack', 'kiosk', 'vending')):\n",
        "        parts.append({'shape': 'box', 'x': 0.0, 'y': round(h_m + 0.28, 2), 'z': round(d_m * 0.15, 2), 'w': round(w_m * 1.12, 2), 'h': 0.18, 'd': round(d_m * 1.18, 2), 'color': '#1e293b', 'metalness': 0.55, 'roughness': 0.35})\n",
        "    ang = idx * 0.85\n",
        "    rad = 26.0 + (idx % 5) * 9.0\n",
        "    return {\n",
        "        'id': f'itm-{slug[:18]}-{h_val % 9999:04d}',\n",
        "        'kind': 'custom_item_pack',\n",
        "        'slug': slug,\n",
        "        'label': label,\n",
        "        'emoji': '🧩',\n",
        "        'pack_name': job.get('pack_name', 'custom_agent_items'),\n",
        "        'width_m': w_m, 'height_m': round(h_m + 0.35, 2), 'depth_m': d_m,\n",
        "        'color': col,\n",
        "        'parts': parts,\n",
        "        'x': round(math.cos(ang) * rad, 1),\n",
        "        'z': round(math.sin(ang) * rad, 1),\n",
        "        'built_by': f'Colab-{device.upper()}',\n",
        "    }\n",
        "\n",
        "generated_items = [synthesize_gpu_item_blueprint(sp, i) for i, sp in enumerate(job.get('items', []))]\n",
        "out_doc = {\n",
        "    'job_id': job['job_id'],\n",
        "    'pack_name': job.get('pack_name', 'custom_agent_items'),\n",
        "    'generated_at': time.time(),\n",
        "    'gpu_device': gpu_name,\n",
        "    'item_pack': generated_items,\n",
        "    'city_props': generated_items,\n",
        "}\n",
        "out_f = SPAICE_DRIVE / 'colab_outputs' / f\"item_pack_{job['job_id']}.json\"\n",
        "out_f.write_text(json.dumps(out_doc, indent=2), encoding='utf-8')\n",
        "wa_f = SPAICE_DRIVE / 'world_assets' / f\"item_pack_{job.get('pack_name', 'custom_agent_items')}.json\"\n",
        "wa_f.write_text(json.dumps(out_doc, indent=2), encoding='utf-8')\n",
        "(SPAICE_DRIVE / 'telemetry_logs' / 'colab_last_item_pack.json').write_text(json.dumps({'job_id': job['job_id'], 'pack_name': out_doc['pack_name'], 'count': len(generated_items), 'gpu': gpu_name, 'completed_at': time.time()}, indent=2), encoding='utf-8')\n",
        "print(f\"✅ Generated {len(generated_items)} multi-part 3D items for agents -> {out_f}\")\n",
    ]

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "colab": {"provenance": [], "gpuType": "T4"},
            "kernelspec": {"display_name": "Python 3", "name": "python3"},
            "accelerator": "GPU",
        },
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": cell1_md},
            {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": cell2_code},
            {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": cell3_code},
        ],
    }
    nb_path = work_dir / COLAB_ITEM_PACK_NOTEBOOK
    nb_path.write_text(json.dumps(nb, indent=2), encoding="utf-8")
    return {"job": job, "job_path": job_path, "bundle_path": bundle_info["path"], "notebook_path": nb_path}


def dispatch_colab_item_pack(world, items_prompt="", pack_name="custom_agent_items"):
    """Export an Agent Item Pack manifest + dedicated Colab GPU notebook to Google Drive `SpAIce`."""
    state = _load_state()
    folders = state.setdefault("folders", dict(DEFAULT_DRIVE_FOLDERS))
    built = build_colab_item_pack_notebook_and_job(world, items_prompt=items_prompt, pack_name=pack_name)
    bundle_res = upload_or_update_drive_file(built["bundle_path"], folders["root"], state, logical_key=f"root:{COLAB_CODE_BUNDLE_NAME}")
    job_res = upload_or_update_drive_file(built["job_path"], folders["root"], state, logical_key=f"root:{COLAB_ITEM_PACK_MANIFEST}")
    nb_res = upload_or_update_drive_file(
        built["notebook_path"],
        folders["root"],
        state,
        logical_key=f"root:{COLAB_ITEM_PACK_NOTEBOOK}",
        mime_type="application/vnd.google-colaboratory",
    )
    nb_id = nb_res.get("id") or ""
    colab_url = f"https://colab.research.google.com/drive/{nb_id}" if nb_id else f"https://drive.google.com/drive/folders/{folders['root']}"
    state.setdefault("colab_workspaces", {})["item_pack"] = {
        "target_state": f"item_pack:{built['job']['pack_name']}",
        "notebook_name": COLAB_ITEM_PACK_NOTEBOOK,
        "manifest_name": COLAB_ITEM_PACK_MANIFEST,
        "notebook_id": nb_id,
        "colab_url": colab_url,
        "updated_at": time.time(),
    }
    _save_state(state)
    return {
        "ok": nb_res.get("action") != "error",
        "job": built["job"],
        "notebook_name": COLAB_ITEM_PACK_NOTEBOOK,
        "notebook_id": nb_id,
        "colab_url": colab_url,
        "colab_workspaces": state.get("colab_workspaces", {}),
        "drive_bundle": bundle_res,
        "drive_job": job_res,
        "drive_notebook": nb_res,
    }


def pull_colab_outputs(world):
    """Download & merge Colab GPU-generated `colab_world_patch_*.json` files from `SpAIce/colab_outputs` into D:\\ and live world."""
    state = _load_state()
    folders = state.setdefault("folders", dict(DEFAULT_DRIVE_FOLDERS))
    colab_fid = folders.get("colab_outputs") or DEFAULT_DRIVE_FOLDERS["colab_outputs"]
    rc, out, err = _run_gdrive(["readonly", "ls", colab_fid, "--json"], timeout=45)
    if rc != 0:
        return {"ok": False, "error": err or out or "Failed to list SpAIce/colab_outputs"}
    try:
        items = json.loads(out) if out else []
    except Exception:
        items = []

    ingested = set(state.get("ingested_colab_patches") or [])
    dl_dir = config.DATA / "colab" / "downloads"
    dl_dir.mkdir(parents=True, exist_ok=True)
    patches_merged = 0
    chunks_merged = 0
    buildings_added = 0
    props_added = 0
    items_imported = 0

    existing_b_labels = {str(b.get("label") or "").lower() for b in (world.get("buildings") or [])}
    existing_p_ids = {str(p.get("id") or "") for p in (world.get("city_props") or [])}
    existing_item_ids = {str(it.get("id") or "") for it in (world.get("agent_item_packs") or [])}

    for item in items:
        fid = str(item.get("id") or "")
        name = str(item.get("name") or "")
        if not fid or not name.endswith(".json") or fid in ingested:
            continue
        local_f = dl_dir / name
        rc_d, _, _ = _run_gdrive(["readonly", "download", fid, "--out", str(local_f)], timeout=120)
        if rc_d != 0 or not local_f.is_file():
            continue
        try:
            patch = json.loads(local_f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(patch, dict):
            continue
        for chk in (patch.get("chunks") or []):
            ck = str(chk.get("chunk_key") or "")
            if not ck:
                continue
            h_key = hashlib.sha1(ck.encode("utf-8")).hexdigest()[:16]
            cpath = megaworld_storage.chunk_file_path(h_key)
            cpath.parent.mkdir(parents=True, exist_ok=True)
            cpath.write_text(json.dumps(chk), encoding="utf-8")
            chunks_merged += 1
        for b in (patch.get("buildings") or []):
            lbl = str(b.get("label") or "").lower()
            if lbl and lbl not in existing_b_labels:
                world.setdefault("buildings", []).append(b)
                existing_b_labels.add(lbl)
                buildings_added += 1
        for pr in (patch.get("city_props") or []):
            pid = str(pr.get("id") or "")
            if pid and pid not in existing_p_ids:
                world.setdefault("city_props", []).append(pr)
                existing_p_ids.add(pid)
                props_added += 1
        for it in (patch.get("item_pack") or []):
            iid = str(it.get("id") or "")
            if iid and iid not in existing_item_ids:
                world.setdefault("agent_item_packs", []).append(it)
                existing_item_ids.add(iid)
                items_imported += 1
                try:
                    megaworld_storage.save_custom_3d_asset(
                        "@colab_gpu", it.get("built_by") or "Colab-GPU",
                        {
                            "label": it.get("label"),
                            "category": it.get("pack_name") or "agent_item_pack",
                            "width_m": it.get("width_m") or 1.5,
                            "depth_m": it.get("depth_m") or 1.5,
                            "height_m": it.get("height_m") or 1.5,
                            "color": it.get("color") or "#38bdf8",
                            "parts": it.get("parts") or [],
                        },
                    )
                except Exception:
                    pass
        ingested.add(fid)
        patches_merged += 1

    if chunks_merged or buildings_added or props_added or items_imported:
        del world.setdefault("buildings", [])[:-40]
        del world.setdefault("city_props", [])[:-220]
        del world.setdefault("agent_item_packs", [])[:-120]
        megaworld_storage.ram_cache_invalidate_prefix("")
        megaworld_storage.mark_dirty()

    # Also pull any compiled *.sqlite World Packs (`us_major_cities.sqlite`, `alabama.sqlite`, `florida.sqlite`, `georgia.sqlite`) from SpAIce/world_assets
    packs_synced = 0
    assets_fid = folders.get("world_assets") or DEFAULT_DRIVE_FOLDERS["world_assets"]
    rc_wa, out_wa, _ = _run_gdrive(["readonly", "ls", assets_fid, "--json"], timeout=45)
    if rc_wa == 0 and out_wa:
        try:
            wa_items = json.loads(out_wa)
        except Exception:
            wa_items = []
        pulled_packs = state.setdefault("pulled_world_packs", {})
        megaworld_storage.WORLD_PACKS_DIR.mkdir(parents=True, exist_ok=True)
        for it in (wa_items if isinstance(wa_items, list) else []):
            fid = str(it.get("id") or "")
            name = str(it.get("name") or "")
            mod_t = str(it.get("modifiedTime") or "")
            if not fid or not name.endswith(".sqlite"):
                continue
            dest = megaworld_storage.WORLD_PACKS_DIR / name
            if pulled_packs.get(name) == mod_t and dest.is_file():
                continue
            rc_dl, _, _ = _run_gdrive(["readonly", "download", fid, "--out", str(dest)], timeout=900)
            if rc_dl == 0 and dest.is_file():
                pulled_packs[name] = mod_t
                packs_synced += 1
        if packs_synced:
            megaworld_storage.ram_cache_invalidate_prefix("")

    state["ingested_colab_patches"] = sorted(ingested)[-100:]
    state.setdefault("last_colab", {}).update({
        "pulled_at": time.time(),
        "patches_merged": patches_merged,
        "chunks_merged": chunks_merged,
        "buildings_added": buildings_added,
        "props_added": props_added,
        "packs_synced": packs_synced,
    })
    _save_state(state)
    return {
        "ok": True,
        "patches_merged": patches_merged,
        "chunks_merged": chunks_merged,
        "buildings_added": buildings_added,
        "props_added": props_added,
        "items_imported": items_imported,
        "packs_synced": packs_synced,
        "world_packs": megaworld_storage.world_pack_summary(),
    }


def status():
    st = _load_state()
    return {
        "ok": True,
        "github_remote": DEFAULT_GITHUB_REMOTE,
        "github_url": DEFAULT_GITHUB_URL,
        "drive_folders": st.get("folders", DEFAULT_DRIVE_FOLDERS),
        "tracked_files_count": len(st.get("files") or {}),
        "last_sync": st.get("last_sync") or {},
        "last_colab": st.get("last_colab") or {},
        "colab_workspaces": st.get("colab_workspaces") or {},
    }


def add_cli(sub):
    p = sub.add_parser("spaice", help="Sync project with GitHub SpAIce repo and Google Drive SpAIce folder")
    p.add_argument("action", nargs="?", default="status", choices=["status", "sync", "github", "drive"])
    p.add_argument("--include-large-weights", action="store_true", help="Also upload multi-GB model weight blobs to Drive")

    def _run(a, _cfg):
        if a.action == "status":
            print(json.dumps(status(), indent=2))
        elif a.action == "github":
            print(json.dumps(sync_github(), indent=2))
        elif a.action == "drive":
            print(json.dumps(sync_drive(include_large_weights=a.include_large_weights), indent=2))
        else:
            gh = sync_github()
            dr = sync_drive(include_large_weights=a.include_large_weights)
            print(json.dumps({"github": gh, "drive": dr}, indent=2))

    return {"spaice": _run}
