"""Research Desk actions and loopback server."""
from __future__ import annotations

import argparse
import sqlite3
import sys

from .common import _json_arg


def register(sub) -> None:
    desk = sub.add_parser("desk", help="Private research dashboard and next-session queue")
    desk_commands = desk.add_subparsers(dest="action", required=True)
    desk.set_defaults(payload=None, port=0)
    serve = desk_commands.add_parser("serve", help="Open the loopback dashboard")
    serve.add_argument("--port", type=int, default=0, help="Local port (default: choose a free port)")
    desk_commands.add_parser("state", help="Read the queue and history without claiming work")
    for action, help_text in (
        ("assess", "Record or replace a source assessment"), ("withdraw", "Withdraw an assessment"),
        ("claim", "Claim the first eligible task"), ("release", "Return an interrupted task"),
        ("result", "Record the result of a claim"), ("correct", "Append a correction to history"),
    ):
        desk_commands.add_parser(action, help=help_text).add_argument("payload", help="JSON file or object")


def run(args: argparse.Namespace, root: str, db_path: str, parser: argparse.ArgumentParser) -> int:
    from ..core.desk import command
    try:
        command(root, db_path, args.action, _json_arg(args.payload) if args.payload else {}, args.port)
        return 0
    except (ValueError, OSError, sqlite3.Error, TimeoutError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
