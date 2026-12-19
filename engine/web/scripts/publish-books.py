# /// script
# requires-python = ">=3.11"
# dependencies = ["pymupdf>=1.25", "weasyprint==70.0", "pillow"]
# ///
"""Run with uv after a workspace sync. Nothing is written to the static site."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from engine.core.book_library import publish
from engine.core.layout import folder

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--jobs", default=2, type=int)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--database", type=Path, help="Isolated deployment database")
    args = parser.parse_args()
    root = args.workspace.resolve()
    changed = publish(root, args.database or Path(folder(root, "work")) / "engine.sqlite", args.jobs, args.force)
    print("Published books" if changed else "Books are current")
