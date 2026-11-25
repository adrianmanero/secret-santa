#!/usr/bin/env python3
"""Secret Santa entry point: `python3 secret_santa.py --help`."""

import sys

from santa.cli import main

if __name__ == '__main__':
    sys.exit(main())
