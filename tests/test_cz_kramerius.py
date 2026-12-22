"""Offline unit tests for engine/adapters/cz/kramerius.py (non-public work tagging and --public-only)."""
import importlib
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CZ_DIR = ROOT / "engine" / "adapters" / "cz"
COMMON_DIR = ROOT / "engine" / "adapters" / "common"
for _p in (str(ROOT), str(CZ_DIR), str(COMMON_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


SAMPLE_RESPONSE = {
    "response": {
        "numFound": 2,
        "docs": [
            {
                "PID": "uuid:11111111-1111-4111-8111-111111111111",
                "root_title": "Prague Gazette",
                "root_pid": "uuid:aaaa",
                "datum_str": "1905",
                "details": ["p. 4"],
                "dostupnost": "public",
            },
            {
                "PID": "uuid:22222222-2222-4222-8222-222222222222",
                "root_title": "Postwar Directory",
                "root_pid": "uuid:bbbb",
                "datum_str": "1938",
                "details": ["p. 12"],
                "dostupnost": "private",
            },
        ],
    },
    "highlighting": {
        "uuid:11111111-1111-4111-8111-111111111111": {
            "text_ocr": ["... <em>Jan Novak</em>, master baker ..."],
        },
        "uuid:22222222-2222-4222-8222-222222222222": {
            "text_ocr": ["... <em>Jan Novak</em>, Main St 14 ..."],
        },
    },
}


def test_kramerius_default_includes_private_and_public_only_filters():
    kr = importlib.import_module("kramerius")

    params_default = kr.build_search_params('text_ocr:"Jan Novak"')
    assert params_default["q"] == 'text_ocr:"Jan Novak" AND fedora.model:page'
    assert params_default["rows"] == "30"
    assert "dostupnost:public" not in params_default["q"]

    params_public = kr.build_search_params('text_ocr:"Jan Novak"', rows="15", public_only=True)
    assert params_public["q"] == 'text_ocr:"Jan Novak" AND fedora.model:page AND dostupnost:public'
    assert params_public["rows"] == "15"


def test_kramerius_format_results_tags_private_works_and_keeps_snippets():
    kr = importlib.import_module("kramerius")

    lines = kr.format_results(SAMPLE_RESPONSE)
    text = "\n".join(lines)
    assert lines[0] == "found 2"
    # Public work keeps public marker without private warning
    pub_line = next(l for l in lines if "uuid:11111111" in l)
    assert "public" in pub_line
    assert "PRIVATE" not in pub_line
    # Private work is clearly tagged so agents don't fetch TEXT_OCR (403)
    priv_line = next(l for l in lines if "uuid:22222222" in l)
    assert "PRIVATE" in priv_line
    assert "403" in priv_line
    # OCR highlight snippet from private work is preserved
    assert "Main St 14" in text


def test_kramerius_main_cli_flags(monkeypatch, capsys):
    kr = importlib.import_module("kramerius")
    requested_urls = []

    def fake_urlopen(url, timeout=90):
        requested_urls.append(url)
        return io.BytesIO(json.dumps(SAMPLE_RESPONSE).encode("utf-8"))

    monkeypatch.setattr(kr.urllib.request, "urlopen", fake_urlopen)

    # Default: all works, snippets kept, private tagged
    kr.main(['text_ocr:"Jan Novak"', "20"])
    out = capsys.readouterr().out
    assert "dostupnost%3Apublic" not in requested_urls[-1]
    assert "rows=20" in requested_urls[-1]
    assert "PRIVATE" in out and "Main St 14" in out

    # --public-only restricts to dostupnost:public
    kr.main(['text_ocr:"Jan Novak"', "--public-only", "10"])
    capsys.readouterr()
    assert "dostupnost%3Apublic" in requested_urls[-1]
    assert "rows=10" in requested_urls[-1]

    # Legacy --all / --vse remains accepted as a no-op
    kr.main(['text_ocr:"Jan Novak"', "--all"])
    capsys.readouterr()
    assert "dostupnost%3Apublic" not in requested_urls[-1]
    kr.main(['text_ocr:"Jan Novak"', "--vse", "15"])
    capsys.readouterr()
    assert "dostupnost%3Apublic" not in requested_urls[-1]
    assert "rows=15" in requested_urls[-1]


def test_kramerius_runs_in_place_without_pythonpath(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    res = subprocess.run([sys.executable, "-I", "-X", "utf8", str(CZ_DIR / "kramerius.py"), "--help"],
                         cwd=tmp_path, env=env, capture_output=True, encoding="utf-8")
    assert "ModuleNotFoundError" not in res.stderr
    assert "Kramerius NKP full-text search" in res.stderr


def test_kramerius_prefers_a_brake_forwarder_beside_the_tool(tmp_path):
    """A workspace runs this file's code from tools/kramerius.py; its tools/slusne.py must stay the brake (issue #17)."""
    (tmp_path / "slusne.py").write_text("print('forwarder used')\n", encoding="utf-8")
    shutil.copy(CZ_DIR / "kramerius.py", tmp_path / "kramerius.py")
    res = subprocess.run([sys.executable, "-I", "-X", "utf8", str(tmp_path / "kramerius.py"), "--help"],
                         capture_output=True, encoding="utf-8")
    assert "forwarder used" in res.stdout


def test_kramerius_only_searches_a_source_open_to_scripts():
    kr = importlib.import_module("kramerius")
    from engine.adapters.common import sources

    src = sources.source_for(kr.API_SEARCH)
    assert src is not None and src.name == "kramerius-nkp"
    assert kr.API_SEARCH.endswith("/search")   # hits and snippets only, never page images or a work's full OCR
    assert "by hand" in kr.PRIVATE_TAG         # ndk.cz is manual only
