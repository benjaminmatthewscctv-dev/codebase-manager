"""Launcher so the manager runs from any directory: python D:/salavage/codebase-manager/cbm.py <command>

Run it with --help for the command list, or with `serve` for the interactive manager.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cbm.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()
