# /// script
# requires-python = ">=3.11"
# dependencies = ["pymupdf>=1.25", "weasyprint==70.0", "pillow"]
# ///
"""Run with uv after a workspace sync. Nothing is written to the static site."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from engine.core.book_library import install, publish, snapshot
from engine.core.layout import folder

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--jobs", default=2, type=int)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--database", type=Path, help="Isolated deployment database")
    step = parser.add_mutually_exclusive_group()
    step.add_argument("--snapshot", type=Path, metavar="FILE",
                      help="Only copy the database for a build on another machine, unless the books are current")
    step.add_argument("--install", type=Path, metavar="BOOKS", help="Put a books folder built from a snapshot online")
    args = parser.parse_args()
    root = args.workspace.resolve()
    database = args.database or Path(folder(root, "work")) / "engine.sqlite"
    if args.snapshot:
        changed, done = snapshot(database, args.snapshot), "Copied the database"
    elif args.install:
        changed, done = install(root, database, args.install), "Published books"
    else:
        changed, done = publish(root, database, args.jobs, args.force), "Published books"
    print(done if changed else "Books are current")
