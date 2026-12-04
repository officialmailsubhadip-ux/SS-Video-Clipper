"""Application entry point for SS-Video Clipper."""

from __future__ import annotations

import sys
from pathlib import Path

# Support running either `python -m src.main` or `python src/main.py` / PyInstaller
if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from src.gui import launch_gui
else:
    from .gui import launch_gui


def main() -> None:
    launch_gui()


if __name__ == "__main__":
    main()
