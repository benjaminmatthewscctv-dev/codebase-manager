"""Paths and settings. Optional overrides live in codebase-manager/config.json:
  {"roots": ["D:/"], "containers": ["D:/salavage"], "ignore_projects": ["7.1"],
   "ignore_dirs": ["extra"], "agent_model": "haiku",
   "agent_budget_usd": 0.5, "agent_concurrency": 2, "watch_seconds": 60, "port": 8765}
"""
import json
import os
import re
import sys
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent.parent
DATA = TOOL_DIR / "data"
INDEX_DIR = DATA / "index"
CARDS_DIR = DATA / "cards"
WEB_DIR = TOOL_DIR / "web"
SCRIPTS_DIR = TOOL_DIR / "scripts"


def resolve_path(raw):
    """Resolve a configured path: absolute paths stay as given; relative paths resolve under TOOL_DIR."""
    p = Path(str(raw))
    return p if p.is_absolute() else (TOOL_DIR / p).resolve()


def script_path(name, fallback=r"D:\_migration"):
    """Locate a Windows setup/helper script: prefer TOOL_DIR/scripts/<name>, else the legacy folder."""
    p = SCRIPTS_DIR / name
    return str(p) if p.exists() else os.path.join(fallback, name)

# Directory names that hold vendored, generated or tool-owned files, never the user's own source.
IGNORE_DIRS = {
    "node_modules", "build", "dist", "out", "obj", "target", "venv", "env", "__pycache__", "site-packages",
    "libdeps", "managed_components", "Pods", "vendor", "third_party", "thirdparty", "bower_components",
    "coverage", "tc", "esp-idf", "ephemeral", "generated",
}
# "secret" keeps credential folders out of the index and out of the source viewer.
IGNORE_DIR_RE = re.compile(r"toolchain|^cmake-build|\.egg-info$|secret|credential", re.I)
IGNORE_FILE_RE = re.compile(r"\.min\.(js|mjs|css)$|\.bundle\.js$|\.d\.ts$|\.g\.dart$|\.freezed\.dart$|_pb2\.py$", re.I)
# Files that may hold credentials (secrets.h, arduino_secrets.h, credentials.py). They stay on the map by
# name and function list, but their contents are never shown in the viewer or pasted into an agent brief.
SENSITIVE_FILE_RE = re.compile(r"secret|credential|passw(or)?d|private[_-]?key|api[_-]?key", re.I)
MAX_FILE_BYTES = 1_500_000

DEFAULTS = {
    # Every child folder of a root is a project, except a container: its children are the projects.
    "roots": [str(TOOL_DIR.parent)],
    "containers": [],
    "ignore_projects": [],
    "ignore_dirs": [],
    "agent_model": "haiku",
    "agent_budget_usd": 0.5,
    "agent_concurrency": 2,
    "agent_timeout_s": 600,
    "watch_seconds": 60,
    "port": 8765,
}


def load():
    cfg = dict(DEFAULTS)
    path = TOOL_DIR / "config.json"
    if path.exists():
        try:
            cfg.update(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            print(f"config.json ignored: {e}", file=sys.stderr)  # stdout may be a protocol stream
    if os.environ.get("CBM_ROOT"):
        cfg["roots"], cfg["containers"] = [os.environ["CBM_ROOT"]], []
    elif cfg.get("root") and "roots" not in _user_keys(path):
        cfg["roots"] = [cfg["root"]]  # config written before multiple roots existed
    cfg["roots"] = [str(Path(r).resolve()) for r in cfg["roots"]]
    cfg["containers"] = [str(Path(c).resolve()) for c in cfg["containers"]]
    cfg["root"] = "; ".join(cfg["roots"])
    return cfg


def _user_keys(path):
    try:
        return set(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def ignored_dir(name, extra=()):
    return name.startswith(".") or name in IGNORE_DIRS or name in extra or bool(IGNORE_DIR_RE.search(name))
