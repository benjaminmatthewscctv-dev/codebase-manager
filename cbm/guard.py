"""The guard on an agent working in a room. The agent's CLI runs this before every tool call.

    python -I guard.py <guard.json>        (the tool call arrives as JSON on standard input)

- Read, Grep, Glob: allowed anywhere on the PC, except files whose names say they hold credentials.
- Edit, Write, NotebookEdit: allowed only inside the room. Anywhere else is refused.
- PowerShell: never run as written. The command is rewritten to go through the launcher, which runs it sealed
  (sealed.py): it can read everything and write only inside the room.
- WebSearch, WebFetch: while the internet is switched on this guard gives no answer, and the web hook
  (webtools.py), which runs beside it, decides. Switched off, they are refused like anything else.
- Anything else: refused.

The agent's own permission settings refuse the same things, so the guard is the second of two locks: if it fails
to run, reads outside the room and every command that could change something are refused rather than let through.

Run on its own, standard library only (it starts once per tool call, so it loads nothing it does not need).
"""
import base64
import json
import os
import re
import sys

READ = ("Read", "Grep", "Glob")
WRITE = ("Edit", "Write", "NotebookEdit")
WEB = ("WebSearch", "WebFetch")     # with the internet switched on: this guard says nothing, the web hook decides
PRACTICE_CLOSED = re.compile(r"^(practice_bank\.py|test_practice\.py|test_harness\.py)$", re.I)


def _real(path):
    return os.path.normcase(os.path.realpath(path))


def inside(path, folder):
    p, f = _real(path), _real(folder)
    return p == f or p.startswith(f.rstrip("\\/") + os.sep)


def _quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def decide(call, g):
    """-> (decision, reason, updated input or None)"""
    name = call.get("tool_name")
    inp = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    cwd = call.get("cwd") or g["work"]

    def full(p):
        p = str(p or "").strip()
        if re.match(r"^[A-Za-z]:$", p):
            p += "\\"
        return p if os.path.isabs(p) else os.path.join(cwd, p)

    if name in WEB and g.get("web"):
        return None, "left to the web hook", None
    if name in READ:
        secret = re.compile(g["secret"], re.I)
        practising = bool(g.get("practice"))
        for key in ("file_path", "path"):
            v = inp.get(key)
            if isinstance(v, str) and v:
                resolved = full(v)
                parts = [p for p in re.split(r"[\\/]+", resolved) if p and not p.endswith(":")]
                if any(secret.search(p) for p in parts):
                    return "deny", "Credential files stay closed: their contents are never read into a conversation.", None
                if practising and (any(PRACTICE_CLOSED.search(p) for p in parts)
                                   or re.search(r"[\\/]data[\\/]practice([\\/]|$)", resolved, re.I)):
                    return "deny", "Practice bank and answer files stay closed during practice.", None
        v = inp.get("glob")
        if isinstance(v, str) and v:
            gparts = [p for p in re.split(r"[\\/]+", v) if p]
            if any(secret.search(p) for p in gparts):
                return "deny", "Credential files stay closed: their contents are never read into a conversation.", None
            if practising and any(PRACTICE_CLOSED.search(p) for p in gparts):
                return "deny", "Practice bank and answer files stay closed during practice.", None
        return "allow", "reading is allowed anywhere on this PC", None
    if name in WRITE:
        path = inp.get("file_path") or inp.get("notebook_path") or ""
        target_work = g.get("work") or g["room"]
        if isinstance(path, str) and path and inside(full(path), target_work):
            return "allow", "inside the workroom", None
        return "deny", (f"You can change files only inside your workroom ({target_work}). The original is read-only "
                        f"to you: change the copy in the workroom instead."), None
    if name == "PowerShell":
        command = inp.get("command")
        if not isinstance(command, str) or not command.strip():
            return "deny", "There is no command to run.", None
        if not g.get("sealed"):
            return "deny", ("Commands are switched off in this workroom because they cannot be sealed on this PC. "
                            "Work with the file tools and say in your report what should be run."), None
        if not inside(cwd, g["room"]):
            return "deny", f"Commands run inside your workroom. Go back to {g['work']} first.", None
        b64 = base64.b64encode(command.encode("utf-8")).decode()
        if len(b64) > 24000:
            return "deny", ("That command is too long to pass on. Write it to a .ps1 file in the workroom and run "
                            "the file."), None
        new = dict(inp)
        net_flag = " --no-network" if (g.get("no_network") or not g.get("web", True)) else ""
        new["command"] = (f"& {_quote(g['python'])} {_quote(g['cbm'])} room exec --dir {_quote(g['room'])} "
                          f"--memory-mb {int(g['memory_mb'])} --processes {int(g['processes'])} "
                          f"--timeout {int(g['timeout_s'])}{net_flag} --b64 {b64}")
        return "allow", "runs sealed inside the workroom", new
    return "deny", f"The tool {name} is not available in the workroom.", None


def main():
    try:
        with open(sys.argv[1], encoding="utf-8") as f:
            g = json.load(f)
        call = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        decision, reason, new = decide(call, g)
    except Exception as e:      # no decision: the CLI's own permissions then refuse what they would have refused
        print(f"workroom guard: {e.__class__.__name__}: {e}", file=sys.stderr)
        sys.exit(1)
    if decision is None:        # not this guard's call: the web hook's yes or no stands, or the CLI refuses
        return
    out = {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}
    if new is not None:
        out["updatedInput"] = new
    sys.stdout.write(json.dumps({"hookSpecificOutput": out}))


if __name__ == "__main__":
    main()
