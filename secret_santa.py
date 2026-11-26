#!/usr/bin/env python3
"""Secret Santa entry point: `python3 secret_santa.py --help`."""

import os
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
VENV_PYTHON = PROJECT_DIR / '.venv' / 'bin' / 'python'
SOURCE_DIR = PROJECT_DIR / 'src'


def use_project_venv() -> None:
    """Re-run with the project's .venv (created by `uv sync`) when it exists and is not already in use."""
    if VENV_PYTHON.exists() and Path(sys.prefix).resolve() != VENV_PYTHON.parent.parent.resolve():
        os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), __file__, *sys.argv[1:]])


if __name__ == '__main__':
    use_project_venv()

    # Imported only after the venv switch, so the project code runs on the venv's Python.
    sys.path.insert(0, str(SOURCE_DIR))
    from secret_santa.cli import main

    sys.exit(main())
