"""SpAIce GitHub & Google Drive Sync Engine (`cbm/spaice_sync.py`).

Keeps the local Dispatch / TerraTwin workspace synced with:
  1. GitHub repository `benjaminmatthewscctv-dev/SpAIce` (`spaice` remote).
  2. Dedicated Google Drive `SpAIce` folder (`model_weights`, `replay_buffers`, `telemetry_logs`, `backups`).
"""
import hashlib
import json
import os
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
}

STATE_FILE = config.DATA / "spaice_sync_state.json"


def _load_state():
    if STATE_FILE.is_file():
        try:
            d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                d.setdefault("folders", dict(DEFAULT_DRIVE_FOLDERS))
                d.setdefault("files", {})
                return d
        except Exception:
            pass
    return {"folders": dict(DEFAULT_DRIVE_FOLDERS), "files": {}, "last_sync": {}}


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


def _run_gdrive(args, timeout=180):
    proc = subprocess.run(["gdrive", *args], capture_output=True, text=True, timeout=timeout, check=False)
    return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()


def upload_or_update_drive_file(local_path, folder_id, state, logical_key=None):
    """Upload `local_path` to Google Drive `folder_id`, or update in-place if already tracked in `state`."""
    p = Path(local_path)
    key = logical_key or f"{folder_id}:{p.name}"
    existing = (state.get("files") or {}).get(key)
    file_hash = hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.stat().st_size < 32 * 1024 * 1024 else f"sz:{p.stat().st_size}"
    if existing and existing.get("id") and existing.get("hash") == file_hash:
        return {"action": "unchanged", "name": p.name, "id": existing["id"], "size_bytes": p.stat().st_size}

    if existing and existing.get("id"):
        rc, out, err = _run_gdrive(["mutate", "update", existing["id"], str(p)], timeout=300)
        if rc == 0:
            state["files"][key] = {"id": existing["id"], "name": p.name, "folder_id": folder_id, "hash": file_hash, "updated": time.time()}
            return {"action": "updated", "name": p.name, "id": existing["id"], "size_bytes": p.stat().st_size}

    rc, out, err = _run_gdrive(["mutate", "upload", str(p), "--parent", folder_id, "--json"], timeout=300)
    if rc != 0:
        return {"action": "error", "name": p.name, "error": err or out or f"exit {rc}"}
    file_id = ""
    try:
        parsed = json.loads(out)
        if isinstance(parsed, dict):
            file_id = str(parsed.get("id") or "")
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


def status():
    st = _load_state()
    return {
        "ok": True,
        "github_remote": DEFAULT_GITHUB_REMOTE,
        "github_url": DEFAULT_GITHUB_URL,
        "drive_folders": st.get("folders", DEFAULT_DRIVE_FOLDERS),
        "tracked_files_count": len(st.get("files") or {}),
        "last_sync": st.get("last_sync") or {},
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
