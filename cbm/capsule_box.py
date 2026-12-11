"""Run a tool capsule's code inside the seal (`cbm/sealed.py`), in a box of its own.

A tool capsule is Python that an agent wrote. The static check in `dev_commons.validate_capsule_ast` is a list of
things not to write, and a list like that is never complete: before this module a capsule that got past it ran as the
owner, with nothing else in the way. Here the code runs the way a workroom command does: at Windows Low integrity,
privileges removed, in a job that caps memory and processes and ends with it. It can write only inside its own box
folder under `data/capsule_box`.

What the seal does not do (see sealed.py): it does not stop reading and it does not cut the network. The runner
closes Python's own sockets as a second obstacle, not as a wall. So code from strangers is still not something to run
here by default; `dev_commons` keeps the hub's outside agents from running capsules unless the owner allows it.

sealed.run() hands its own output handles to the sealed process, so it is only ever called from a fresh launcher
process: this file run as a script. `run()` below starts that launcher.

Standard library only. Without the seal (not Windows, or the box cannot be labelled) nothing is run.
"""
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

LIMITS = {"memory_mb": 512, "processes": 2}
MAX_OUT_BYTES = 1_000_000
MARK = ".low-labelled"


def box_dir():
    from . import config
    return config.DATA / "capsule_box"


def _ensure_box(sealed):
    """The box folder, labelled Low once so that sealed code may write in it (and nowhere else)."""
    box = Path(box_dir())
    box.mkdir(parents=True, exist_ok=True)
    mark = box / MARK
    if not mark.exists():
        sealed.label(box)
        mark.write_text("sealed tool capsules write here and nowhere else\n", encoding="utf-8")
    return box


def run(runner_src, payload, timeout_s=4.0):
    """Run `runner_src` (Python) sealed. It is given two arguments: the path of a JSON file holding `payload`, and
    the path it must write its JSON answer to. -> (True, answer) or (False, {"error": why})."""
    from . import sealed
    if not sealed.supported():
        return False, {"error": "Tool capsules run only inside the seal, which needs Windows; nothing was run."}
    try:
        box = _ensure_box(sealed)
    except (OSError, sealed.SealError) as e:
        return False, {"error": f"Tool capsules run only inside the seal, and its box could not be prepared: {str(e)[:160]}"}
    call = box / ("c-" + uuid.uuid4().hex[:12])
    try:
        call.mkdir()
        p_in, p_out = call / "payload.json", call / "out.json"
        p_in.write_text(json.dumps(payload), encoding="utf-8")
        try:
            lp = subprocess.run(
                [sys.executable, "-I", str(Path(__file__).resolve()), "--cwd", str(call), "--payload", str(p_in),
                 "--out", str(p_out), "--timeout", str(float(timeout_s))],
                input=runner_src, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=float(timeout_s) + 10.0, creationflags=0x08000000,
            )
        except subprocess.TimeoutExpired:
            return False, {"error": f"Tool Capsule timed out after {timeout_s:.1f}s sandbox limit."}
        if lp.returncode == 124:
            return False, {"error": f"Tool Capsule timed out after {timeout_s:.1f}s sandbox limit."}
        if lp.returncode == 126:
            return False, {"error": f"The seal could not be started, so nothing was run: {(lp.stderr or '').strip()[:200]}"}
        if lp.returncode != 0:
            return False, {"error": f"Capsule runtime error: {(lp.stderr or lp.stdout or '').strip()[-240:]}"}
        try:
            if p_out.stat().st_size > MAX_OUT_BYTES:
                return False, {"error": "Tool Capsule output is too large."}
            return True, json.loads(p_out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False, {"error": "Tool Capsule did not return JSON-serializable output."}
    finally:
        shutil.rmtree(call, ignore_errors=True)


def _launch(argv):
    """The launcher: reads the runner's source on standard input and runs it sealed. -> exit code"""
    import argparse
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from cbm import sealed
    ap = argparse.ArgumentParser()
    for name in ("--cwd", "--payload", "--out"):
        ap.add_argument(name, required=True)
    ap.add_argument("--timeout", type=float, default=4.0)
    a = ap.parse_args(argv)
    runner_src = sys.stdin.read()
    env = {
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "PATH": os.environ.get("PATH", ""),
        "TEMP": a.cwd, "TMP": a.cwd,
        "PYTHONDONTWRITEBYTECODE": "1",
        "NO_PROXY": "", "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
        "ALL_PROXY": "http://127.0.0.1:9",
    }
    try:
        code, _late = sealed.run([sys.executable, "-I", "-S", "-c", runner_src, a.payload, a.out], a.cwd, env,
                                 timeout=a.timeout, limits=LIMITS)
    except sealed.SealError as e:
        print(str(e), file=sys.stderr)
        return 126
    return code


if __name__ == "__main__":
    sys.exit(_launch(sys.argv[1:]))
