"""Exhibit's entrypoint.

``python -m agent.app`` runs one review and prints it (the CLI), or — with
``--protocol`` — serves the JSON-line protocol the TUI drives.
"""

from __future__ import annotations

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
