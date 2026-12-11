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
}

COLAB_NOTEBOOK_NAME = "SpAIce_Colab_GPU_World_Builder.ipynb"
COLAB_JOB_MANIFEST_NAME = "colab_job_manifest.json"
COLAB_CODE_BUNDLE_NAME = "spaice_code_bundle.zip"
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


def build_colab_notebook_and_job(world, radius_chunks=3, center_ix=0, center_iz=0):
    """Generate `colab_job_manifest.json`, `spaice_code_bundle.zip`, and GPU-accelerated `SpAIce_Colab_GPU_World_Builder.ipynb`."""
    geo = (world or {}).get("geo_anchor") or {"origin_lat": 25.7650, "origin_lon": -80.1918, "city": "Miami, FL", "sector_id": "us-fl-mia"}
    rad = max(1, min(8, int(radius_chunks or 3)))
    cix, ciz = int(center_ix or 0), int(center_iz or 0)
    job_id = f"colab_{time.strftime('%Y%m%d_%H%M%S')}"
    job = {
        "job_id": job_id,
        "created_at": time.time(),
        "geo_anchor": geo,
        "scenery_override": (world or {}).get("scenery_override", "auto_regional"),
        "terrain_relief_scale": float((world or {}).get("terrain_relief_scale", 1.0)),
        "radius_chunks": rad,
        "center_ix": cix,
        "center_iz": ciz,
        "chunk_count": (rad * 2 + 1) ** 2,
        "github_url": DEFAULT_GITHUB_URL,
        "drive_folders": DEFAULT_DRIVE_FOLDERS,
    }
    work_dir = config.DATA / "colab"
    work_dir.mkdir(parents=True, exist_ok=True)
    job_path = work_dir / COLAB_JOB_MANIFEST_NAME
    job_path.write_text(json.dumps(job, indent=2), encoding="utf-8")
    bundle_info = build_colab_code_bundle(work_dir / COLAB_CODE_BUNDLE_NAME)

    cell1_md = [
        "# SpAIce 3D World — Google Colab GPU Builder\n",
        "\n",
        "Generates 3D terrain heightfields, hillside-pitched roads, regional biome flora, and zoned 3D buildings on Colab GPU (T4 / L4 / A100),\n",
        "saves the generated world patches to **Google Drive (`SpAIce/colab_outputs/`)**, and syncs with **GitHub (`benjaminmatthewscctv-dev/SpAIce`)**.\n",
        "\n",
        "> **Private GitHub Repo Support:** Because `benjaminmatthewscctv-dev/SpAIce` is private, Cell 1 automatically uses `GITHUB_TOKEN` from Colab Secrets (`🔑` sidebar) when configured, **or seamlessly unpacks `spaice_code_bundle.zip` directly from your mounted `SpAIce` Google Drive folder** so it works out-of-the-box with zero setup!\n",
    ]
    cell2_code = [
        "# 1. Mount Google Drive & Load SpAIce Codebase (Authenticated Private GitHub OR Automatic Drive Bundle Fallback)\n",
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
        "for _sub in ('colab_outputs', 'telemetry_logs', 'backups', 'replay_buffers', 'model_weights'):\n",
        "    (SPAICE_DRIVE / _sub).mkdir(parents=True, exist_ok=True)\n",
        "\n",
        "# Keep scratch chunk vault on Colab's fast local NVMe SSD instead of FUSE Drive mount\n",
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
        "        _code_source = f'Existing /content/SpAIce workspace'\n",
        "    else:\n",
        "        raise FileNotFoundError(\n",
        "            f'Could not find {BUNDLE_ZIP} on Drive and GITHUB_TOKEN secret is not set for private repo SpAIce. '\n",
        "            f'Click \"Send Job to Colab GPU\" in Dispatch (or add GITHUB_TOKEN in Colab Secrets).'\n",
        "        )\n",
        "\n",
        "if str(REPO_DIR) not in sys.path:\n",
        "    sys.path.insert(0, str(REPO_DIR))\n",
        "\n",
        "import torch\n",
        "device = 'cuda' if torch.cuda.is_available() else 'cpu'\n",
        "gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU Fallback'\n",
        "print(f'✅ Loaded SpAIce codebase from: {_code_source}')\n",
        "print(f'🚀 Active Colab Compute: {device.upper()} ({gpu_name})')\n",
    ]
    cell3_code = [
        "# 2. GPU-Accelerated 3D Terrain Heightfields, Hillside Roads & 16-Agent World Chunk Generation\n",
        "import math\n",
        "from cbm import earth_stream, world_sim\n",
        "\n",
        "job_file = SPAICE_DRIVE / 'colab_job_manifest.json'\n",
        "job = json.loads(job_file.read_text(encoding='utf-8')) if job_file.exists() else {\n",
        "    'job_id': f'colab_{int(time.time())}',\n",
        "    'geo_anchor': {'origin_lat': 25.7650, 'origin_lon': -80.1918, 'city': 'Miami, FL', 'sector_id': 'us-fl-mia'},\n",
        "    'scenery_override': 'auto_regional',\n",
        "    'terrain_relief_scale': 1.0,\n",
        "    'radius_chunks': 3,\n",
        "    'center_ix': 0,\n",
        "    'center_iz': 0,\n",
        "}\n",
        "\n",
        "world_ctx = {\n",
        "    'geo_anchor': job['geo_anchor'],\n",
        "    'scenery_override': job.get('scenery_override', 'auto_regional'),\n",
        "    'terrain_relief_scale': float(job.get('terrain_relief_scale', 1.0)),\n",
        "    'buildings': [],\n",
        "    'city_props': [],\n",
        "}\n",
        "world_sim.ensure_builder_squad(world_ctx)\n",
        "\n",
        "def gpu_terrain_grid(cx, cz, tp, subs=32):\n",
        "    half = 160.0\n",
        "    xs = torch.linspace(cx - half, cx + half, subs + 1, device=device, dtype=torch.float32)\n",
        "    zs = torch.linspace(cz - half, cz + half, subs + 1, device=device, dtype=torch.float32)\n",
        "    gz, gx = torch.meshgrid(zs, xs, indexing='ij')\n",
        "    amp = float(tp.get('amp', 12.0))\n",
        "    if amp <= 0.01:\n",
        "        z_grid = torch.zeros_like(gx).cpu().tolist()\n",
        "        return z_grid, 0.0, 0.0\n",
        "    freq = float(tp.get('hill_freq', 0.0039))\n",
        "    u = (gx + float(tp.get('seed_x', 0.0))) * freq\n",
        "    v = (gz + float(tp.get('seed_z', 0.0))) * freq\n",
        "    h1 = torch.sin(u) * torch.cos(v * 0.88) + 0.55 * torch.sin(u * 0.62 + v * 0.74)\n",
        "    h2 = 0.48 * torch.sin(u * 2.35 + 1.1) * torch.cos(v * 2.15 - 0.7) + 0.24 * torch.cos((u - v) * 3.1)\n",
        "    h3 = 0.14 * torch.sin(u * 5.2 + v * 4.1)\n",
        "    rb = float(tp.get('ridge_sharpness', 0.22))\n",
        "    ridge = (1.0 - torch.abs(torch.sin(u * 1.45 - v * 1.15))) * 2.0 - 1.0\n",
        "    raw = (h1 * 0.58 + h2 * 0.72 + h3 * 0.50) * (1.0 - rb) + ridge * rb\n",
        "    terrace = float(tp.get('terrace_strength', 0.0))\n",
        "    if terrace > 0.01:\n",
        "        steps = 3.5\n",
        "        scaled = raw * steps\n",
        "        fl = torch.floor(scaled)\n",
        "        frac = scaled - fl\n",
        "        terraced = (fl + 0.5 * (1.0 - torch.cos(math.pi * frac))) / steps\n",
        "        raw = raw * (1.0 - terrace) + terraced * terrace\n",
        "    dist = torch.hypot(gx, gz)\n",
        "    plaza = 0.55 + 0.45 * torch.clamp(dist / 48.0, max=1.0)\n",
        "    y = torch.clamp((raw * 0.5 + 0.36) * amp * plaza, min=float(tp.get('min_y_m', -1.5)))\n",
        "    y_round = torch.round(y * 100.0).div(100.0)\n",
        "    return y_round.cpu().tolist(), float(y_round.min().item()), float(y_round.max().item())\n",
        "\n",
        "t0 = time.perf_counter()\n",
        "rad = int(job.get('radius_chunks', 3))\n",
        "cix, ciz = int(job.get('center_ix', 0)), int(job.get('center_iz', 0))\n",
        "chunks_built = []\n",
        "for dx in range(-rad, rad + 1):\n",
        "    for dz in range(-rad, rad + 1):\n",
        "        chk = earth_stream.stream_chunk(world_ctx, ix=cix + dx, iz=ciz + dz, live_osm=False, delivery_mode='ultra')\n",
        "        tp = chk.get('terrain_params') or {}\n",
        "        grid, min_y, max_y = gpu_terrain_grid(chk['center']['x'], chk['center']['z'], tp, subs=32)\n",
        "        chk['elevation']['heights'] = grid\n",
        "        chk['elevation']['subdivisions'] = 32\n",
        "        chk['elevation']['step_m'] = 10.0\n",
        "        chk['elevation']['min_y_m'] = round(min_y, 2)\n",
        "        chk['elevation']['max_y_m'] = round(max_y, 2)\n",
        "        chk['elevation']['relief_span_m'] = round(max_y - min_y, 2)\n",
        "        chk['generated_by'] = f'colab_{device}'\n",
        "        chunks_built.append(chk)\n",
        "\n",
        "wave = world_sim.run_parallel_world_build_wave(world_ctx, pets={}, idle_leads=['Atlas', 'Nova', 'Koda', 'Vega'], actions_per_wave=16)\n",
        "patch = {\n",
        "    'job_id': job['job_id'],\n",
        "    'generated_at': time.time(),\n",
        "    'gpu_device': gpu_name,\n",
        "    'elapsed_s': round(time.perf_counter() - t0, 2),\n",
        "    'geo_anchor': job['geo_anchor'],\n",
        "    'chunks': chunks_built,\n",
        "    'buildings': world_ctx.get('buildings') or [],\n",
        "    'city_props': world_ctx.get('city_props') or [],\n",
        "    'wave_summary': wave.get('summary', ''),\n",
        "}\n",
        "out_patch = SPAICE_DRIVE / 'colab_outputs' / f\"colab_world_patch_{job['job_id']}.json\"\n",
        "out_patch.write_text(json.dumps(patch), encoding='utf-8')\n",
        "print(f\"✅ Built {len(chunks_built)} GPU 3D chunks + {len(patch['buildings'])} buildings + {len(patch['city_props'])} props in {patch['elapsed_s']}s -> {out_patch}\")\n",
    ]
    cell4_code = [
        "# 3. Save Telemetry, Drive Backup Zip & Optional Private GitHub Push\n",
        "telemetry_doc = {\n",
        "    'job_id': job['job_id'],\n",
        "    'gpu_device': gpu_name,\n",
        "    'code_source': _code_source,\n",
        "    'geo_anchor': job['geo_anchor'],\n",
        "    'chunks_built': len(chunks_built),\n",
        "    'buildings_built': len(patch['buildings']),\n",
        "    'props_built': len(patch['city_props']),\n",
        "    'elapsed_s': patch['elapsed_s'],\n",
        "    'completed_at': time.time(),\n",
        "}\n",
        "telemetry_out = SPAICE_DRIVE / 'telemetry_logs' / 'colab_last_run.json'\n",
        "telemetry_out.write_text(json.dumps(telemetry_doc, indent=2), encoding='utf-8')\n",
        "\n",
        "backup_zip = SPAICE_DRIVE / 'backups' / f\"colab_world_backup_{job['job_id']}.zip\"\n",
        "with zipfile.ZipFile(backup_zip, 'w', compression=zipfile.ZIP_DEFLATED) as _bz:\n",
        "    _bz.write(out_patch, arcname=out_patch.name)\n",
        "    _bz.write(telemetry_out, arcname='colab_last_run.json')\n",
        "print(f'💾 Saved telemetry & backup archive -> {backup_zip}')\n",
        "\n",
        "if gh_tok and (REPO_DIR / '.git').exists():\n",
        "    auth_url = f'https://x-access-token:{gh_tok}@github.com/benjaminmatthewscctv-dev/SpAIce.git'\n",
        "    subprocess.run(['git', '-C', str(REPO_DIR), 'config', 'user.email', 'colab@spaice.local'], check=False)\n",
        "    subprocess.run(['git', '-C', str(REPO_DIR), 'config', 'user.name', 'SpAIce Colab GPU'], check=False)\n",
        "    (REPO_DIR / 'colab_last_manifest.json').write_text(json.dumps(telemetry_doc, indent=2), encoding='utf-8')\n",
        "    subprocess.run(['git', '-C', str(REPO_DIR), 'add', 'colab_last_manifest.json'], check=False)\n",
        "    subprocess.run(['git', '-C', str(REPO_DIR), 'commit', '-m', f\"colab(gpu): world build {job['job_id']}\"], check=False)\n",
        "    _pr = subprocess.run(['git', '-C', str(REPO_DIR), 'push', auth_url, 'HEAD:main'], env=_git_env, capture_output=True, text=True)\n",
        "    if _pr.returncode == 0:\n",
        "        print('✅ Pushed colab_last_manifest.json to private GitHub repo SpAIce!')\n",
        "    else:\n",
        "        print(f'ℹ️ GitHub push skipped ({_pr.stderr.strip()[:120]}); patch is safely stored in Google Drive SpAIce/colab_outputs.')\n",
        "else:\n",
        "    print('✅ Patch ready in Google Drive SpAIce/colab_outputs! Click \"Pull Colab GPU World\" in Dispatch to merge into your live 3D world.')\n",
        "    print('   (Optional: add a GitHub PAT named GITHUB_TOKEN in Colab Secrets 🔑 if you also want Colab to push git commits directly.)')\n",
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
        ],
    }
    nb_path = work_dir / COLAB_NOTEBOOK_NAME
    nb_path.write_text(json.dumps(nb, indent=2), encoding="utf-8")
    return {"job": job, "job_path": job_path, "bundle_path": bundle_info["path"], "notebook_path": nb_path}


def dispatch_colab_job(world, radius_chunks=3, center_ix=0, center_iz=0):
    """Export current world job manifest, code bundle zip, and Colab GPU notebook to Google Drive `SpAIce`."""
    state = _load_state()
    folders = state.setdefault("folders", dict(DEFAULT_DRIVE_FOLDERS))
    built = build_colab_notebook_and_job(world, radius_chunks=radius_chunks, center_ix=center_ix, center_iz=center_iz)
    bundle_res = upload_or_update_drive_file(built["bundle_path"], folders["root"], state, logical_key=f"root:{COLAB_CODE_BUNDLE_NAME}")
    job_res = upload_or_update_drive_file(built["job_path"], folders["root"], state, logical_key=f"root:{COLAB_JOB_MANIFEST_NAME}")
    nb_res = upload_or_update_drive_file(
        built["notebook_path"],
        folders["root"],
        state,
        logical_key=f"root:{COLAB_NOTEBOOK_NAME}",
        mime_type="application/vnd.google-colaboratory",
    )
    nb_id = nb_res.get("id") or ""
    colab_url = f"https://colab.research.google.com/drive/{nb_id}" if nb_id else f"https://drive.google.com/drive/folders/{folders['root']}"
    state["last_colab"] = {
        "dispatched_at": time.time(),
        "job_id": built["job"]["job_id"],
        "notebook_id": nb_id,
        "colab_url": colab_url,
        "chunk_count": built["job"]["chunk_count"],
    }
    _save_state(state)
    return {
        "ok": nb_res.get("action") != "error",
        "job": built["job"],
        "notebook_id": nb_id,
        "colab_url": colab_url,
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

    existing_b_labels = {str(b.get("label") or "").lower() for b in (world.get("buildings") or [])}
    existing_p_ids = {str(p.get("id") or "") for p in (world.get("city_props") or [])}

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
        ingested.add(fid)
        patches_merged += 1

    if chunks_merged or buildings_added or props_added:
        del world.setdefault("buildings", [])[:-40]
        del world.setdefault("city_props", [])[:-220]
        megaworld_storage.ram_cache_invalidate_prefix("")
        megaworld_storage.mark_dirty()

    state["ingested_colab_patches"] = sorted(ingested)[-100:]
    state.setdefault("last_colab", {}).update({
        "pulled_at": time.time(),
        "patches_merged": patches_merged,
        "chunks_merged": chunks_merged,
        "buildings_added": buildings_added,
        "props_added": props_added,
    })
    _save_state(state)
    return {
        "ok": True,
        "patches_merged": patches_merged,
        "chunks_merged": chunks_merged,
        "buildings_added": buildings_added,
        "props_added": props_added,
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
