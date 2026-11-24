"""Model Context Protocol server ("codemap") over stdio: newline-delimited JSON-RPC 2.0.

Started with `python cbm.py mcp`. Only protocol messages go to stdout; diagnostics go to stderr.
Tools expose the Codebase Manager index: project list, ranked search, section notes, connections,
a context bundle for a task, and bounded file reads (indexed, non-sensitive files only).
"""
import json
import sys

from . import search

SUPPORTED = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
KIND_ENUM = list(search.KINDS)


def _obj(props, required=()):
    return {"type": "object", "properties": props, "required": list(required)}


TOOLS = [
    {"name": "list_projects",
     "description": "List every indexed project with file, function and section counts, languages and how many "
                    "section notes are current. Start here to learn which project names the other tools accept.",
     "inputSchema": _obj({})},
    {"name": "search_code",
     "description": "Ranked search over all indexed projects: sections (folders with written purpose notes), files, "
                    "functions and classes, HTTP routes and external dependencies. Accepts identifiers "
                    "(parseGps, load_project), file names, or plain descriptions (where is the GPS parsing). "
                    "Each hit shows project/path:line and why it matched.",
     "inputSchema": _obj({
         "query": {"type": "string", "description": "Identifier, file name or natural-language description."},
         "project": {"type": "string", "description": "Limit to one project (from list_projects)."},
         "kind": {"type": "string", "description": "Comma-separated filter: " + ", ".join(KIND_ENUM)},
         "limit": {"type": "integer", "description": "Maximum hits (default 25, up to 100)."}}, ["query"])},
    {"name": "get_section",
     "description": "One section (a folder of source files) in full: purpose, category, gotchas, connectors to other "
                    "sections, its files and every function with a line number and a one-line summary where notes exist.",
     "inputSchema": _obj({
         "project": {"type": "string"},
         "section": {"type": "string", "description": "Section id: folder path relative to the project, '.' for the root."}},
         ["project", "section"])},
    {"name": "find_connections",
     "description": "What a function, file or section is connected to. Function: callers and callees. File: imports, "
                    "imported-by, routes defined and requested. Section: sections it uses and that use it, routes, "
                    "external dependencies. Calls are matched by name, so treat entries as leads.",
     "inputSchema": _obj({
         "project": {"type": "string"},
         "target": {"type": "string", "description": "Function name (optionally Class.method), file path, or section id."}},
         ["project", "target"])},
    {"name": "get_context",
     "description": "Bundle for a task: the most relevant section notes, source of the best-matching functions, and "
                    "related file paths, as markdown sized to a character budget. Use it to gather background "
                    "before reading or editing code.",
     "inputSchema": _obj({
         "task": {"type": "string", "description": "What is being worked on, in plain words or with identifiers."},
         "project": {"type": "string", "description": "Limit to one project."},
         "budget_chars": {"type": "integer", "description": "Size of the bundle in characters (default 24000)."}},
         ["task"])},
    {"name": "read_file",
     "description": "Read lines of an indexed source file (path relative to the project root, as shown by the other "
                    "tools). Sensitive files, unindexed files and anything outside the project folder are not returned. "
                    "Returns at most 400 lines per call; pass start/end to page.",
     "inputSchema": _obj({
         "project": {"type": "string"},
         "path": {"type": "string"},
         "start": {"type": "integer", "description": "First line, 1-based (default 1)."},
         "end": {"type": "integer", "description": "Last line (default start + 399)."}}, ["project", "path"])},
]


def _int(v, default=None, lo=1, hi=1_000_000):
    try:
        return max(lo, min(int(v), hi))
    except (TypeError, ValueError):
        return default


def call_tool(name, args):
    """-> (text, is_error)"""
    args = args or {}
    if name == "list_projects":
        return search.projects_text(), False
    if name == "search_code":
        if not str(args.get("query") or "").strip():
            return "query is required", True
        res = search.search(args["query"], args.get("project") or None, args.get("kind") or None,
                            _int(args.get("limit"), 25, 1, 100))
        return search.format_results(res), False
    if name == "get_section":
        if not args.get("project") or args.get("section") is None:
            return "project and section are required", True
        text = search.section_text(args["project"], str(args["section"]))
        return text, text.startswith(("unknown project", "no section"))
    if name == "find_connections":
        if not args.get("project") or not args.get("target"):
            return "project and target are required", True
        res = search.connections(args["project"], str(args["target"]))
        return search.format_connections(res), bool(res.get("error") and not res.get("matches"))
    if name == "get_context":
        if not str(args.get("task") or "").strip():
            return "task is required", True
        return search.context(args["task"], args.get("project") or None,
                              _int(args.get("budget_chars"), 24000, 2000, 200_000))["text"], False
    if name == "read_file":
        if not args.get("project") or not args.get("path"):
            return "project and path are required", True
        r = search.read_file(args["project"], args["path"], _int(args.get("start"), 1), _int(args.get("end"), None))
        if "error" in r:
            return r["error"], True
        first = r["start"]
        body = "\n".join(f"{first + i:5}  {ln}" for i, ln in enumerate(r["text"].split("\n")))
        more = f"\n(more lines follow: call again with start={r['end'] + 1})" if r["end"] < r["total"] else ""
        return f"{r['project']}/{r['path']}  lines {r['start']}-{r['end']} of {r['total']}\n{body}{more}", False
    raise KeyError(name)


def handle(msg):
    """-> response dict, or None for notifications."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        if isinstance(msg, dict) and "id" in msg and "method" not in msg:
            return None  # a response to something we never sent
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "invalid request"}}
    method, mid, params = msg["method"], msg.get("id"), msg.get("params") or {}
    note = "id" not in msg

    def ok(result):
        return None if note else {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code, text):
        return None if note else {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}

    if method == "initialize":
        want = params.get("protocolVersion")
        return ok({"protocolVersion": want if want in SUPPORTED else SUPPORTED[1], "capabilities": {"tools": {}},
                   "serverInfo": {"name": "codemap", "version": "1.0.0"},
                   "instructions": "Index of the projects on this PC. Prefer these tools over searching the drive."})
    if method.startswith("notifications/"):
        return None
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        if name not in {t["name"] for t in TOOLS}:
            return err(-32602, f"unknown tool '{name}'")
        try:
            text, bad = call_tool(name, params.get("arguments"))
        except Exception as e:  # a tool failure is reported to the model, not as a protocol error
            print(f"codemap: {name} failed: {e.__class__.__name__}: {e}", file=sys.stderr)
            text, bad = f"{name} failed: {e.__class__.__name__}: {e}", True
        res = {"content": [{"type": "text", "text": text}]}
        if bad:
            res["isError"] = True
        return ok(res)
    return err(-32601, f"method not found: {method}")


def _send(obj):
    sys.stdout.buffer.write(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()


def main():
    print("codemap MCP server ready (stdio)", file=sys.stderr)
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            _send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        for m in (msg if isinstance(msg, list) else [msg]):
            try:
                out = handle(m)
            except Exception as e:
                print(f"codemap: internal error: {e}", file=sys.stderr)
                out = {"jsonrpc": "2.0", "id": m.get("id") if isinstance(m, dict) else None,
                       "error": {"code": -32603, "message": "internal error"}}
            if out is not None:
                _send(out)


if __name__ == "__main__":
    main()
