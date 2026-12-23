"""SpAIce GitHub & Google Drive Sync Engine (`cbm/spaice_sync.py`).

Keeps the local Dispatch / Open Range workspace synced with:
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


def personal_files():
    """Files that hold what the owner said, what the manager learned about the owner, or the names of the owner's
    private projects and files. The README's rule is that these stay on this PC, so nothing here puts them in an
    archive or a folder that is uploaded unless a caller asks for it by name (`include_personal=True`)."""
    return (
        config.DATA / "sessions.json",                      # the conversation, turn by turn
        config.DATA / "context_engine" / "registry.json",   # what was learned about the owner
        config.DATA / "office_lounge.json",                 # the agents' talk, the owner's messages among it
        config.DATA / "jobs.jsonl",                         # project and section names
        config.DATA / "changes.jsonl",                      # file names in the owner's projects
        config.DATA / "briefs.json",                        # notes on the owner's code
    )


def _without_personal(paths):
    held = {os.path.normcase(os.path.abspath(str(p))) for p in personal_files()}
    return [p for p in paths if p and os.path.normcase(os.path.abspath(str(p))) not in held]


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


def create_spaice_backup_zip(out_dir=None, include_personal=False):
    """Create a timestamped SpAIce backup archive containing config, replay buffers, and JSON telemetry logs.
    This archive is uploaded to Drive, so the files named by personal_files() are left out of it by default."""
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
    if not include_personal:
        candidates = _without_personal(candidates)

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


def collect_spaice_artifacts(include_large_weights=False, include_personal=False):
    """Return categorized artifact file lists for the 4 SpAIce Google Drive folders. The files named by
    personal_files() are not among them unless `include_personal=True`."""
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

    backup_info = create_spaice_backup_zip(include_personal=include_personal)
    backups = [backup_info["path"]]
    mw_zips = sorted(megaworld_storage.BACKUPS_DIR.glob("megaworld_backup_*.zip")) if megaworld_storage.BACKUPS_DIR.is_dir() else []
    if mw_zips:
        backups.append(mw_zips[-1])

    def _keep(lst):
        out = []
        seen = set()
        for item in (lst if include_personal else _without_personal(lst)):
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


# ---------------------------------------------------------------- the notebooks' cells
# A notebook holds only the steps: where Drive is, which code to load, which job to run, where the answer goes.
# The building itself is `cbm/world_pack.py`, which the notebook loads and which is tested on this PC. The words
# between @@ are filled in when a notebook is made.

_NB_SETUP = r'''# 1. Drive, the code, and where work files go
import base64, json, os, shutil, subprocess, sys, time, zipfile
from pathlib import Path

try:
    from google.colab import drive
    if not Path('/content/drive/MyDrive').exists() and not Path('/content/drive/My Drive').exists():
        drive.mount('/content/drive')
except ImportError:
    pass

_drive_base = Path('/content/drive/MyDrive') if Path('/content/drive/MyDrive').exists() else Path('/content/drive/My Drive')
SPAICE_DRIVE = Path(os.environ.get('SPAICE_DRIVE_DIR') or str(_drive_base / 'SpAIce'))
for _sub in ('world_assets', 'colab_outputs', 'telemetry_logs'):
    (SPAICE_DRIVE / _sub).mkdir(parents=True, exist_ok=True)
os.environ.setdefault('TERRATWIN_STORAGE_ROOT', '/content/spaice_vault')
WORK = Path(os.environ['TERRATWIN_STORAGE_ROOT'])
WORK.mkdir(parents=True, exist_ok=True)

REPO_DIR = Path(os.environ.get('SPAICE_REPO_DIR') or '/content/SpAIce')
BUNDLE_ZIP = SPAICE_DRIVE / '@@BUNDLE@@'
CODE_STAMP = '@@STAMP@@'
code_source = ''

# The bundle on Drive was made together with this notebook, from the same code. It comes first: there is nothing
# to sign in to, and it cannot be older than the notebook.
if BUNDLE_ZIP.is_file():
    with zipfile.ZipFile(BUNDLE_ZIP) as _zf:
        _info = json.loads(_zf.read('BUNDLE_INFO.json')) if 'BUNDLE_INFO.json' in _zf.namelist() else {}
        _zf.extractall(REPO_DIR)
    code_source = 'the code bundle on Drive'
    if _info.get('stamp') != CODE_STAMP:
        print('Note: the bundle on Drive was not made with this notebook. If a step fails, send the job again from Dispatch.')
elif (REPO_DIR / 'cbm' / 'world_pack.py').is_file():
    code_source = f'the code already in {REPO_DIR}'
else:
    try:
        from google.colab import userdata
        _tok = (userdata.get('GITHUB_TOKEN') or '').strip()
    except Exception:
        _tok = (os.environ.get('GITHUB_TOKEN') or '').strip()
    if _tok:
        # The token goes in a request header for this one command. It is not written into the clone's settings.
        _hdr = 'AUTHORIZATION: basic ' + base64.b64encode(f'x-access-token:{_tok}'.encode()).decode()
        if REPO_DIR.exists():
            shutil.rmtree(REPO_DIR)
        _r = subprocess.run(['git', '-c', f'http.extraheader={_hdr}', 'clone', '--depth', '1', '--branch', 'main',
                             '@@REPO_URL@@', str(REPO_DIR)],
                            env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'}, capture_output=True, text=True)
        if _r.returncode == 0:
            code_source = 'GitHub (main)'
        del _hdr, _tok
if not (REPO_DIR / 'cbm' / 'world_pack.py').is_file():
    raise FileNotFoundError(f'No builder code. {BUNDLE_ZIP} is not on Drive, and GitHub gave none (or an older copy '
                            'without cbm/world_pack.py). Send the job again from Dispatch: that puts the bundle on Drive.')
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))
print(f'Code: {code_source}')
'''

_NB_COMPUTE = r'''
import torch
device = 'cuda' if torch.cuda.is_available() else 'cpu'
compute = torch.cuda.get_device_name(0) if device == 'cuda' else 'processor only'
print(f'Runs on: {compute}')
'''

_NB_OSMIUM = r'''
try:
    import osmium  # noqa: F401  reads the state map files
except ImportError:
    if not os.environ.get('SPAICE_SKIP_PIP'):
        subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'osmium'])
        import osmium  # noqa: F401  if the install did not work, it shows here and not an hour into the build
'''

_NB_JOB = r'''# 2. The job, what is already built, and the elevation sampler
from cbm import world_pack

job_file = SPAICE_DRIVE / '@@MANIFEST@@'
job = json.loads(job_file.read_text(encoding='utf-8')) if job_file.exists() else @@JOB@@
print(f"Job {job.get('job_id')}: states {job.get('target_states') or 'none'}, cities {len(job.get('major_cities') or [])}")

PROGRESS_FILE = SPAICE_DRIVE / 'world_assets' / 'world_build_progress.json'
progress = {}
if PROGRESS_FILE.exists() and not os.environ.get('SPAICE_REBUILD'):
    progress = json.loads(PROGRESS_FILE.read_text(encoding='utf-8'))
if progress.get('pack_version') != world_pack.PACK_VERSION:
    # Packs from the earlier builder are made again: it kept about one road or building in fifty.
    progress = {'pack_version': world_pack.PACK_VERSION, 'completed_packs': [], 'cities_done': [], 'stats': {}}
if progress['completed_packs']:
    print(f"Already built, left alone: {progress['completed_packs']}. To build one again, take its name out of {PROGRESS_FILE.name}.")

def save_progress():
    _tmp = PROGRESS_FILE.with_name(PROGRESS_FILE.name + '.part')
    _tmp.write_text(json.dumps(progress, indent=2), encoding='utf-8')
    os.replace(_tmp, PROGRESS_FILE)

sampler = world_pack.DemSampler(WORK / 'dem_tiles', zoom=12, device=device,
                                offline=bool(os.environ.get('SPAICE_OFFLINE_DEM')), fallback=world_pack.synthetic_grid)
'''

_NB_CITIES = r'''# 3. The cities pack (us_major_cities.sqlite). A city that is done is kept if the session ends.
cities_local = WORK / 'us_major_cities.sqlite'
cities_drive = SPAICE_DRIVE / 'world_assets' / 'us_major_cities.sqlite'
cities_unfinished = SPAICE_DRIVE / 'world_assets' / 'us_major_cities.unfinished'

if job.get('include_cities', True) and job.get('major_cities') and 'us_major_cities' not in progress['completed_packs']:
    cities_done = set(progress.get('cities_done') or [])
    if cities_done and not cities_local.is_file():
        if cities_unfinished.is_file():
            shutil.copy2(cities_unfinished, cities_local)      # carry on from the last session
        else:
            cities_done = set()
    t_cities = time.perf_counter()

    def _city_done(city, count):
        cities_done.add(city['id'])
        world_pack.copy_when_whole(cities_local, cities_unfinished)
        progress['cities_done'] = sorted(cities_done)
        save_progress()
        print(f"  {city['name']}: {count} cells ({len(cities_done)} of {len(job['major_cities'])} cities)")

    world_pack.build_cities_pack(job['major_cities'], cities_local, sampler, done=cities_done,
                                 live_osm=not os.environ.get('SPAICE_OFFLINE_OSM'), on_city=_city_done)
    world_pack.copy_when_whole(cities_local, cities_drive)
    cities_unfinished.unlink(missing_ok=True)
    progress['completed_packs'].append('us_major_cities')
    progress['stats']['us_major_cities'] = {'cities': len(cities_done), 'elapsed_s': round(time.perf_counter() - t_cities, 1),
                                            'dem': dict(sampler.stats)}
    save_progress()
    print(f'Saved {cities_drive}')
else:
    print('Cities: not part of this job, or already built.')
'''

_NB_STATES = r'''# 4. One pack for each state, from its OpenStreetMap file and the elevation tiles
for st_name in job.get('target_states') or []:
    if st_name in progress['completed_packs']:
        print(f'{st_name}: already built.')
        continue
    pbf_path = WORK / f'{st_name}-latest.osm.pbf'
    if not pbf_path.is_file() and not os.environ.get('SPAICE_SKIP_PBF_DOWNLOAD'):
        pbf_url = f'https://download.geofabrik.de/north-america/us/{st_name}-latest.osm.pbf'
        print(f'{st_name}: fetching {pbf_url}')
        world_pack.download(pbf_url, pbf_path)
    if not pbf_path.is_file():
        print(f'{st_name}: left out, there is no map file at {pbf_path}')
        continue
    db_local = WORK / f'{st_name}.sqlite'
    db_local.unlink(missing_ok=True)                           # a half-made one from a run that stopped
    _t0, _last = time.perf_counter(), [0.0]

    def _tick(stats):
        if time.perf_counter() - _last[0] >= 60.0:
            _last[0] = time.perf_counter()
            print(f"  {st_name}: {stats['cells']} of {stats['of']} cells, {round((_last[0] - _t0) / 60.0, 1)} min")

    print(f'{st_name}: reading the map file (no output until it is read through)')
    st_stats = world_pack.build_state_pack(pbf_path, st_name, db_local, sampler, progress=_tick)
    db_drive = world_pack.copy_when_whole(db_local, SPAICE_DRIVE / 'world_assets' / f'{st_name}.sqlite')
    _size_mb = round(db_local.stat().st_size / 1e6, 1)
    db_local.unlink(missing_ok=True)                           # room for the next state
    if not os.environ.get('SPAICE_KEEP_PBF'):
        pbf_path.unlink(missing_ok=True)
    progress['completed_packs'].append(st_name)
    progress['stats'][st_name] = {**st_stats, 'size_mb': _size_mb}
    save_progress()
    print(f"{st_name}: {st_stats['cells']} cells, {st_stats['roads']} road pieces, {st_stats['buildings']} buildings, "
          f"{_size_mb} MB in {st_stats['seconds']['all']} s -> {db_drive}")
    print(f"   left out by the limits for one cell: {st_stats['left_out']}; cells with no elevation tile: {st_stats['dem']['cells_fallback']}")

(SPAICE_DRIVE / 'telemetry_logs' / 'colab_last_run.json').write_text(
    json.dumps({'job_id': job['job_id'], 'gpu': compute, 'progress': progress, 'completed_at': time.time()}, indent=2), encoding='utf-8')
print('Done. In Dispatch, "Pull Colab GPU World" brings the packs to the PC.')
'''

_NB_ITEMS = r'''# 2. Build the items. Their sizes and colours come from their names: no graphics card is used.
from cbm import world_pack

manifest_file = SPAICE_DRIVE / '@@MANIFEST@@'
job = json.loads(manifest_file.read_text(encoding='utf-8')) if manifest_file.exists() else @@JOB@@
out_doc = world_pack.item_pack_doc(job, built_by='Colab')
_text = json.dumps(out_doc, indent=2)
out_f = SPAICE_DRIVE / 'colab_outputs' / f"item_pack_{job['job_id']}.json"
out_f.write_text(_text, encoding='utf-8')
(SPAICE_DRIVE / 'world_assets' / f"item_pack_{out_doc['pack_name']}.json").write_text(_text, encoding='utf-8')
(SPAICE_DRIVE / 'telemetry_logs' / 'colab_last_item_pack.json').write_text(json.dumps(
    {'job_id': job['job_id'], 'pack_name': out_doc['pack_name'], 'count': len(out_doc['item_pack']), 'gpu': 'not used',
     'completed_at': time.time()}, indent=2), encoding='utf-8')
print(f"{len(out_doc['item_pack'])} items -> {out_f}. In Dispatch, \"Pull Colab GPU World\" brings them in.")
'''


def _fill(template, **values):
    for key, val in values.items():
        template = template.replace(f"@@{key}@@", str(val))
    return template


def _code_cell(src):
    return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [],
            "source": src.strip("\n").splitlines(keepends=True)}


def _setup_cell(stamp):
    return _fill(_NB_SETUP, BUNDLE=COLAB_CODE_BUNDLE_NAME, STAMP=stamp, REPO_URL=DEFAULT_GITHUB_URL)


def _world_builder_cells(job, manifest_name, stamp):
    """The code cells of a world-builder notebook, as text. The job is also written into the notebook, for when
    its manifest is not on Drive."""
    kept = {k: job.get(k) for k in ("job_id", "include_cities", "major_cities", "target_states")}
    setup = _setup_cell(stamp) + (_NB_OSMIUM if job.get("target_states") else "") + _NB_COMPUTE
    return [setup, _fill(_NB_JOB, MANIFEST=manifest_name, JOB=repr(kept)), _NB_CITIES, _NB_STATES]


def _item_pack_cells(job, stamp):
    kept = {k: job.get(k) for k in ("job_id", "pack_name", "items")}
    return [_setup_cell(stamp), _fill(_NB_ITEMS, MANIFEST=COLAB_ITEM_PACK_MANIFEST, JOB=repr(kept))]


def build_colab_code_bundle(out_path=None):
    """Package `cbm/*.py` and top-level world builder scripts into `spaice_code_bundle.zip`, which a notebook loads
    from Drive. The bundle carries a stamp of its contents (`BUNDLE_INFO.json`); a notebook made with it carries the
    same stamp, and says so when the two do not match."""
    work_dir = config.DATA / "colab"
    work_dir.mkdir(parents=True, exist_ok=True)
    zpath = Path(out_path) if out_path else (work_dir / COLAB_CODE_BUNDLE_NAME)
    root = config.TOOL_DIR
    files = []
    cbm_pkg = root / "cbm"
    if cbm_pkg.is_dir():
        files += [(pyf, pyf.relative_to(root).as_posix()) for pyf in sorted(cbm_pkg.rglob("*.py"))
                  if "__pycache__" not in pyf.parts]
    files += [(root / n, n) for n in ("cbm.py", "build_us_sector.py", "build_asset_library.py", "README.md")
              if (root / n).is_file()]
    digest = hashlib.sha256()
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, arc in files:
            data = path.read_bytes()
            digest.update(arc.encode("utf-8") + b"\0" + data)
            # A fixed date: the same code then gives the same file, which is not sent to Drive a second time.
            zf.writestr(zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0)), data, compress_type=zipfile.ZIP_DEFLATED)
        stamp = digest.hexdigest()[:16]
        zf.writestr(zipfile.ZipInfo("BUNDLE_INFO.json", date_time=(2026, 1, 1, 0, 0, 0)),
                    json.dumps({"stamp": stamp, "files": len(files)}), compress_type=zipfile.ZIP_DEFLATED)
    return {"path": zpath, "files": len(files), "size_bytes": zpath.stat().st_size, "stamp": stamp}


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

    if target_states == [st_slug] and st_slug:
        scope_desc = f"**Builds:** `{st_slug}` (`https://download.geofabrik.de/north-america/us/{st_slug}-latest.osm.pbf`)"
    elif not target_states:
        scope_desc = f"**Builds:** {len(job['major_cities'])} cities"
    else:
        scope_desc = f"**Builds:** {len(job['major_cities'])} cities and {', '.join(s.title() for s in target_states)}"
    md_text = (
        f"# SpAIce world packs ({ws_tag.replace('_', ' ')})\n"
        "\n"
        f"{scope_desc}\n"
        "\n"
        "Run all cells, top to bottom. Each pack is one `.sqlite` file of 320 m cells, saved to `SpAIce/world_assets/` on Drive; "
        "**Pull Colab GPU World** in Dispatch then brings it to `D:\\TerraTwinMegaWorld\\world_packs\\`.\n"
        "\n"
        "- **State packs** hold the roads, buildings and street objects OpenStreetMap has for the state, and ground heights "
        "from the public Terrarium elevation tiles (about 30 m apart).\n"
        "- **The cities pack** holds what Dispatch itself shows around each city centre: live OpenStreetMap for the middle "
        "3 x 3 cells, generated streets beyond, and the same real ground heights.\n"
        "- **If the session ends**, run all cells again: a finished state or city is not built twice.\n"
        "- **A graphics card is not needed.** Reading the map file and packing the cells is processor work; an ordinary "
        "runtime does it, and leaves the GPU allowance alone.\n"
        "- The builder is `cbm/world_pack.py`, loaded from the code bundle Dispatch put on Drive with this notebook.\n"
    )
    cell1_md = md_text.splitlines(keepends=True)
    code_cells = _world_builder_cells(job, manifest_name, bundle_info["stamp"])

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "colab": {"provenance": []},
            "kernelspec": {"display_name": "Python 3", "name": "python3"},
        },
        "cells": [{"cell_type": "markdown", "metadata": {}, "source": cell1_md}] + [_code_cell(src) for src in code_cells],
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


# What an item pack holds when no names are given: what stands and drives on a city's streets. (The first eight
# were the whole list once; an item keeps its id by its name, so those already in a world are refreshed, not doubled.)
DEFAULT_ITEM_NAMES = (
    "solar drone dock, roadside taco stand, retro phone booth, traffic cone cluster, park fountain, ev scooter rack, "
    "weather radar beacon, cyber vending machine, "
    "yellow taxi cab, police cruiser, city bus, pickup truck, delivery van, ambulance, fire truck, sports coupe, "
    "family sedan, off-road suv, food truck, stretch limo, chopper motorcycle, delivery moped, bmx bike, "
    "news kiosk, bank atm, hot dog cart, fruit market stall, bike rack, street lamp, billboard sign, bus stop sign, "
    "park bench, flower planter, palm tree planter, bronze statue, shipping crate"
)


def _parse_item_specs(items_prompt):
    raw = str(items_prompt or "").strip()
    if not raw:
        raw = DEFAULT_ITEM_NAMES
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

    md_text = (
        f"# SpAIce item pack (`{clean_pack}`)\n"
        "\n"
        "Turns the item names from Dispatch into placeable multi-part items and saves them to `SpAIce/colab_outputs/` "
        "and `SpAIce/world_assets/` on Drive. **Pull Colab GPU World** in Dispatch then adds them to the world.\n"
        "\n"
        "This takes a few seconds and uses no graphics card: an item's sizes and colours are worked out from its name.\n"
    )
    cell1_md = md_text.splitlines(keepends=True)
    code_cells = _item_pack_cells(job, bundle_info["stamp"])

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "colab": {"provenance": []},
            "kernelspec": {"display_name": "Python 3", "name": "python3"},
        },
        "cells": [{"cell_type": "markdown", "metadata": {}, "source": cell1_md}] + [_code_cell(src) for src in code_cells],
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


def _pack_is_whole(path, expected_size=None):
    """Whether a fetched pack is all there: the size Drive gave for it, when it gave one, and a database that opens
    and counts its cells."""
    import sqlite3
    try:
        if expected_size not in (None, "") and int(expected_size) != Path(path).stat().st_size:
            return False
    except (TypeError, ValueError):
        pass
    try:
        conn = sqlite3.connect(str(path))
        try:
            count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
            conn.execute("SELECT length(payload_zlib) FROM chunks ORDER BY rowid DESC LIMIT 1").fetchone()
        finally:
            conn.close()
        return count > 0
    except sqlite3.Error:
        return False


def _refresh_item(have, item):
    """An item that is in the world already, built again in more detail: its shape is replaced where it stands.
    -> 1 when it was, else 0."""
    for cur in (have or []):
        if str(cur.get("id") or "") == str(item.get("id") or ""):
            if int(item.get("detail") or 1) > int(cur.get("detail") or 1) and item.get("parts"):
                for key in ("parts", "width_m", "height_m", "depth_m", "detail", "item_kind", "color", "label"):
                    if key in item:
                        cur[key] = item[key]
                return 1
            return 0
    return 0


def pull_colab_outputs(world, include_packs=True):
    """Download & merge Colab GPU-generated `colab_world_patch_*.json` files from `SpAIce/colab_outputs` into D:\\ and live world.
    With `include_packs=False` only those patches (items, props, chunks) are merged; the `.sqlite` world packs, which
    can be gigabytes each, are left on Drive."""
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
    items_refreshed = 0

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
            elif pid:
                items_refreshed += _refresh_item(world.get("city_props"), pr)
        for it in (patch.get("item_pack") or []):
            iid = str(it.get("id") or "")
            if iid in existing_item_ids:
                _refresh_item(world.get("agent_item_packs"), it)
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

    if chunks_merged or buildings_added or props_added or items_imported or items_refreshed:
        del world.setdefault("buildings", [])[:-40]
        from . import world_sim
        world_sim.keep_newest_props(world.setdefault("city_props", []), world_sim.CITY_PROPS_MAX)
        del world.setdefault("agent_item_packs", [])[:-120]
        megaworld_storage.ram_cache_invalidate_prefix("")
        megaworld_storage.mark_dirty()

    # Also pull any compiled *.sqlite World Packs (`us_major_cities.sqlite`, `alabama.sqlite`, `florida.sqlite`, `georgia.sqlite`) from SpAIce/world_assets
    packs_synced = 0
    packs_refused = []
    assets_fid = folders.get("world_assets") or DEFAULT_DRIVE_FOLDERS["world_assets"]
    rc_wa, out_wa = 1, ""
    if include_packs:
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
            # A state pack can be gigabytes. It is fetched under another name and looked into before it takes the
            # place of the pack in use, so a fetch that stopped half way never does.
            fresh = dest.with_name(name + ".download")
            try:
                rc_dl, _, _ = _run_gdrive(["readonly", "download", fid, "--out", str(fresh)], timeout=4 * 3600)
            except subprocess.TimeoutExpired:
                rc_dl = 1
            if rc_dl == 0 and fresh.is_file() and _pack_is_whole(fresh, it.get("size")):
                megaworld_storage.release_pack(dest)
                os.replace(fresh, dest)
                pulled_packs[name] = mod_t
                packs_synced += 1
            else:
                packs_refused.append(name)
                try:
                    fresh.unlink()
                except OSError:
                    pass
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
        "items_refreshed": items_refreshed,
        "packs_synced": packs_synced,
        "packs_refused": packs_refused,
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
