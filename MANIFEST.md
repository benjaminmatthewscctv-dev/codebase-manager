# Dispatch — Self-Contained Folder Manifest

Everything the Dispatcher application needs to run and mirror cleanly onto another Windows PC lives inside this single `Dispatch\` folder. The backend uses **100% Python 3 standard library** (zero third-party `pip` packages).

## Uniform Directory Layout

| Path | Purpose |
| :--- | :--- |
| `cbm.py` | Main CLI and HTTP server entry point |
| `config.json` | Portable settings (uses relative `workroom` and `desk` paths) |
| `start.cmd` | Quick launcher (`start.cmd`, `start.cmd status`, `start.cmd restart`, `start.cmd bootstrap`) |
| `models.txt` | Snapshot of installed Ollama local models for automatic pull on a mirrored PC |
| `README.md` | Complete user and architecture reference |
| `cbm/` | Python backend modules (Dispatcher, Desk, Assignments, Practice, Harness, Schedules, Security, etc.) |
| `web/` | Web dashboard UI (`HTML`/`CSS`/`JS`) and Node.js frontend unit tests (`web/tests/`) |
| `tests/` | Python unit test suite (`python -m unittest discover -s tests`) |
| `scripts/` | Windows setup, firewall, elevation, Harbor, `bootstrap.ps1`, and `export-desk.ps1` |
| `data/` | Persistent state: code index, cards, tasks, audit log, assignments, practice scores, schedules, persona, device pairing |
| `workroom/` | Sealed Windows Low-Integrity workrooms (`dispatch.workroom_root = "workroom"`) |
| `desk/` | Virtual Linux Desk (`agent-desk`) WSL2 snapshot (`agent-desk.tar`) & target VHDX folder (`dispatch.desk_dir = "desk"`) |
| `android/` | Clean Android companion app source (Gradle/NDK build caches excluded) |
| `docs/` | Architecture & design plans |
| `skill/` | Agent skill definitions |

## Mirroring to Another PC

1. **Before copying** (optional, if you made changes inside the Linux Desk VM):
   ```powershell
   .\scripts\export-desk.ps1
   ```
2. **Copy the entire `Dispatch\` folder** to any drive/path on the target PC (e.g. `D:\Dispatch` or `C:\Dispatch`).
3. **Ensure OS runtimes are installed on the target PC:**
   - Python 3.10+ (stdlib only — no `pip install` required)
   - Ollama (for local offline AI models)
   - WSL2 (`wsl --install --no-distribution`, if using the Virtual Linux Desk)
   - Optional: Tailscale (for phone/remote access), Node.js (only needed to run `web/tests/*.test.js`)
4. **Update `config.json`** (`roots` and `containers`) if the target PC stores projects on a different drive/folder.
5. **Run bootstrap once** from inside the mirrored `Dispatch\` folder:
   ```cmd
   start.cmd bootstrap
   ```
   This pulls any missing models from `models.txt`, imports `desk\agent-desk.tar` into WSL2 at `Dispatch\desk\`, registers the `Codebase Manager` logon task pointing to the new folder, rebuilds the index, and starts Dispatch on `http://127.0.0.1:8765`.
