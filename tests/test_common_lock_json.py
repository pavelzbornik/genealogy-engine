"""common/zamek.py: concurrent rewrites of a whole JSON file under the lock lose no change.

Several processes rewriting the same data file at once (one incident had ten sessions at the same time) used to
overwrite each other's changes; update_json reads and rewrites the file under the lock."""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.adapters.common  # noqa: E402,F401  (puts common/ on sys.path)

zamek = importlib.import_module("zamek")
COMMON = ROOT / "engine" / "adapters" / "common"
WRITER = ("import sys, time; sys.path.insert(0, sys.argv[1]); import zamek\n"
          "for n in range(int(sys.argv[4])):\n"
          "    def change(d, n=n):\n"
          "        d[f'{sys.argv[3]}_{n}'] = {'x': 'y' * 2000}\n"
          "        time.sleep(0.005)\n"
          "    zamek.update_json(sys.argv[2], change)\n")


def test_concurrent_updates_lose_nothing(tmp_path):
    path = tmp_path / "places.json"
    path.write_text(json.dumps({"Lhota": {"lat": 49.2}}, ensure_ascii=False, indent=1), encoding="utf-8")
    procs = [subprocess.Popen([sys.executable, "-I", "-X", "utf8", "-c", WRITER, str(COMMON), str(path), f"p{i}", "10"])
             for i in range(5)]
    assert all(p.wait(timeout=180) == 0 for p in procs)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data) == 1 + 5 * 10
    assert not [f for f in os.listdir(tmp_path) if f != "places.json"]   # no lock or temp file left behind


def test_update_json_keeps_the_given_format(tmp_path):
    path = tmp_path / "parishes.json"
    zamek.update_json(str(path), lambda d: d.update(b=1, a="č"), serialize=lambda d: json.dumps(
        dict(sorted(d.items())), ensure_ascii=False, indent=1) + "\n")
    assert path.read_text(encoding="utf-8") == '{\n "a": "č",\n "b": 1\n}\n'


def test_carry_changes_applies_only_the_changes_since_reading():
    original = {"A": 1, "B": 2, "C": 3}
    new = {"A": 1, "B": 20, "D": 4}               # B changed, C deleted, D added
    on_disk = {"A": 1, "B": 2, "C": 3, "X": 9}    # meanwhile another process added X
    zamek.carry_changes(original, new)(on_disk)
    assert on_disk == {"A": 1, "B": 20, "D": 4, "X": 9}
