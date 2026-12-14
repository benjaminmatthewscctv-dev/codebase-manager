"""Keeps a test run out of the manager's own files: its audit log, and the office and world it is running.

`cbm/audit.py` appends to `data/dispatch/audit.jsonl`, the hash-chained record of what was asked, approved and done
on this PC. Code under test logs to it like any other code, so before this module every run of the suite left its
made-up sign-ups, strikes and approvals in the real record, where nothing can take them out again without breaking
the chain. Importing this module (every test module does, before it imports `cbm`) points the log, and the lock
taken to write it, at a folder that exists only for the run. A test that wants its own log still patches
`audit.path` as before.

The office and its world are kept out of reach the same way. `cbm/office.py` holds the agents' levels, trophies,
ideas, chat and the town they built in one file (`data/office_lounge.json`) and mirrors the town to the world
vault (the `TerraTwinMegaWorld` folder on D:). A test that finishes a task credits a trophy and saves the office, and a test
that builds a fresh office for itself leaves that fresh office in memory when it is done; between them a run of
the suite wrote an empty office over the real one, which a manager restarted at that moment then loaded
(12 December 2026: two hours of the agents' progress were lost and the rest was put back from a copy). So for
the length of a run the office file, the world vault, the hub, tower and sentinel files, the Owner's context
profile and the agents' lessons all live in the run's own folder. A test that patches one of them for itself, as `test_world_feed._town` does, still can.
"""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_DIR = Path(tempfile.mkdtemp(prefix="cbm-test-audit-"))
# the world vault takes its place from this when `cbm.megaworld_storage` is first imported: set it before that
os.environ["TERRATWIN_STORAGE_ROOT"] = str(_DIR / "megaworld")

from cbm import audit, config, index  # noqa: E402

LIVE_DATA = config.DATA
LIVE_LOG = audit.path()


def _base():
    # A test that gave the manager a data folder of its own (config.DATA) reads its log there, as before.
    # Only while the data folder is still the real one does the log go to the run's own folder instead.
    return _DIR if config.DATA == LIVE_DATA else config.DATA / "dispatch"


def _path():
    return _base() / "audit.jsonl"


def _anchor():
    return _base() / "audit.head"


class _Lock(index.file_lock):
    """The lock that goes with the log: the run's own for as long as the log is. Taken in the real data folder it
    was the one the running manager takes for every line it writes, so a run and the manager made each other wait,
    and on Windows two processes at one lock file now and then failed (PermissionError) or left it behind."""

    def __init__(self, name, *a, **kw):
        super().__init__(name, *a, **kw)
        if name == "audit" and config.DATA == LIVE_DATA:
            self.path = _DIR / ".audit.lock"


audit.path = _path
audit._anchor = _anchor
audit._cache.update(path=None, size=-1, seq=0, hash=audit.GENESIS)
index.file_lock = _Lock
atexit.register(shutil.rmtree, str(_DIR), True)


def _own(name):
    """Where a file of the office's is kept for this run: the run's folder while the data folder is the real one."""
    return (_DIR if config.DATA == LIVE_DATA else config.DATA) / name


from cbm import context_engine, hub_mail, hub_owners, megaworld_storage, office, office_tower, reinforce, sentinel_trust, world_hub  # noqa: E402

assert _DIR in megaworld_storage.MEGAWORLD_ROOT.parents or megaworld_storage.MEGAWORLD_ROOT == _DIR / "megaworld",     "the world vault was imported before the test run could move it"
office._lounge_path = lambda: _own("office_lounge.json")
# what the Owner says to the office is studied for what they mean, and what a trophy was given or refused for is
# kept as a lesson for the agents: a test's made-up lines and verdicts must reach neither
context_engine._base_dir = lambda: _own("context_engine")
reinforce._path = lambda: _own("reinforcement.json")
world_hub.HUB_FILE = _DIR / "world_hub.json"
# A run never sends mail and never touches the owners the hub has paired: the mail settings it reads are a file that
# is not there (so mail is "not set up" unless a test says otherwise), and the environment's settings are put aside.
hub_mail.FILE = _DIR / "hub_mail.json"
hub_owners.FILE = _DIR / "hub_owners.json"
for _name in hub_mail.ENV.values():
    os.environ.pop(_name, None)
office_tower.TOWER_FILE = _DIR / "office_tower.json"
sentinel_trust.TRUST_FILE = _DIR / "sentinel_trust.json"
sentinel_trust.AUDIT_LOG = _DIR / "sentinel_world_audits.jsonl"
