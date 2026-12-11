"""Keeps a test run out of the manager's own audit log.

`cbm/audit.py` appends to `data/dispatch/audit.jsonl`, the hash-chained record of what was asked, approved and done
on this PC. Code under test logs to it like any other code, so before this module every run of the suite left its
made-up sign-ups, strikes and approvals in the real record, where nothing can take them out again without breaking
the chain. Importing this module (every test module does, before it imports `cbm`) points the log at a folder that
exists only for the run. A test that wants its own log still patches `audit.path` as before.
"""
import atexit
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cbm import audit, config  # noqa: E402

LIVE_DATA = config.DATA
LIVE_LOG = audit.path()
_DIR = Path(tempfile.mkdtemp(prefix="cbm-test-audit-"))


def _base():
    # A test that gave the manager a data folder of its own (config.DATA) reads its log there, as before.
    # Only while the data folder is still the real one does the log go to the run's own folder instead.
    return _DIR if config.DATA == LIVE_DATA else config.DATA / "dispatch"


def _path():
    return _base() / "audit.jsonl"


def _anchor():
    return _base() / "audit.head"


audit.path = _path
audit._anchor = _anchor
audit._cache.update(path=None, size=-1, seq=0, hash=audit.GENESIS)
atexit.register(shutil.rmtree, str(_DIR), True)
