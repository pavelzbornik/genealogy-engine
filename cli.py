#!/usr/bin/env python3
"""Standalone CLI wrapper (works with `python -I -X utf8 cli.py ...`)."""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from engine.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
