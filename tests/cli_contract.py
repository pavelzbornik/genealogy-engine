"""Call the public entry point and read exactly what a stdout consumer gets."""
from contextlib import redirect_stdout
from functools import lru_cache
from io import StringIO
import json
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import __main__ as cli


# The parser has hundreds of commands. Reuse its grammar across invocations,
# but let main parse a fresh namespace and perform the actual dispatch each time.
_parser = lru_cache(maxsize=1)(cli.build_parser)


def run_cli(root, argv, code=0):
    out = StringIO()
    with redirect_stdout(out), patch.object(cli, "build_parser", _parser):
        try:
            actual = cli.main(["--root", str(root), *argv])
        except SystemExit as exc:
            actual = exc.code
    assert actual == code, (argv, actual, out.getvalue())
    return out.getvalue()


def json_cli(root, argv, code=0):
    return json.loads(run_cli(root, argv, code))
