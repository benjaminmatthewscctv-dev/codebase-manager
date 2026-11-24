---
name: codemap
description: Locate code across the projects on this PC with the codemap index (sections, functions, connectors, written notes) before searching the drive with grep or glob. Use when a task asks where something is implemented, what calls a function, how files or folders connect, or which files to read before an edit.
---

# codemap

The Codebase Manager keeps an index of every project on the drive: folders as sections with written
notes, files, functions and classes, imports, calls and HTTP routes. Querying it is much faster than
scanning the drive, which is mostly vendored toolchains, libraries and build output.

## Connector tools (MCP server "codemap")

| Tool | Use it to |
|---|---|
| `list_projects` | see the project names and sizes |
| `search_code` | find sections, files, functions, routes or dependencies by identifier or description |
| `get_section` | read one folder's purpose, gotchas, files and functions |
| `find_connections` | see callers and callees of a function, imports of a file, links of a section |
| `get_context` | collect notes and function source for a task, sized to a character budget |
| `read_file` | read a line range of an indexed file |

A usual order: `search_code` with the task in plain words, then `get_section` for the best section,
`find_connections` on the function to change, then `read_file` for the lines to edit. `get_context`
does the first steps in one call when a quick briefing is enough.

## Command line fallback

```bash
python D:/salavage/codebase-manager/cbm.py search "where is the GPS parsing" --project NAME --kind function
python D:/salavage/codebase-manager/cbm.py connections NAME load_project
python D:/salavage/codebase-manager/cbm.py context "add a retry to the uploader" --budget 12000
python D:/salavage/codebase-manager/cbm.py map NAME
```

## Reading results

- Results are leads. Calls are matched by name, so read the file before relying on a link.
- Line numbers come from the last index run; after edits, `cbm.py index` refreshes them in about a second.
- Notes marked "out of date" describe an earlier version of the files.
- Sensitive files appear by name only, and their contents are not returned.
- Paths are relative to the project root, and `read_file` accepts the same form.
- Other tools remain useful for text that is not code: logs, data files and unindexed folders.
