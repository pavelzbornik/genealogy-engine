"""Call the public entry point and read exactly what a stdout consumer gets."""
from contextlib import redirect_stderr, redirect_stdout
from functools import lru_cache
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import traceback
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


def cli_result(root, *argv):
    """The exit code, stdout and stderr that the command gives in a process of its own."""
    out, err = StringIO(), StringIO()
    args = ["--root", str(root), *argv]
    with redirect_stdout(out), redirect_stderr(err), patch.object(cli, "build_parser", _parser):
        try:
            code = cli.main(args)
        except SystemExit as exc:
            code = exc.code
            if isinstance(code, str):
                print(code, file=err)
                code = 1
        except Exception:
            traceback.print_exc()
            code = 1
    return subprocess.CompletedProcess(args, code or 0, out.getvalue(), err.getvalue())
