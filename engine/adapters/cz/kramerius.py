#!/usr/bin/env python3
"""Kramerius NKP full-text search (API v5). Usage: kramerius.py 'SOLR_QUERY' [rows] [--public-only]
e.g. kramerius.py 'text_ocr:"Jan Novák" AND datum_begin:[1860 TO 1920]'
Searches all works by default so OCR highlight snippets from private works are still shown as research clues,
with non-public works clearly tagged (do not fetch TEXT_OCR for private pages — HTTP 403 trips the rate-limit brake).
--public-only: restrict results to dostupnost:public only.
Legacy --all / --vse flags are accepted as no-ops (all works are included by default)."""
import json
import os as _os
import sys
import urllib.parse
import urllib.request

_sys_path = _os.path.dirname(_os.path.abspath(__file__))
sys.path.insert(0, _sys_path)   # even if it is on the path already: a workspace's forwarder puts the engine's folders first
_common = _os.path.normpath(_os.path.join(_sys_path, "..", "common"))
if _common not in sys.path:
    sys.path.append(_common)   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
import slusne as brake  # noqa: E402 - the brake, imported by its old file name: in a workspace whose tools/slusne.py forwards to the engine, that forwarder stays the brake child processes run (issue #17)

API_SEARCH = "https://kramerius5.nkp.cz/search/api/v5.0/search"
PRIVATE_TAG = "PRIVATE (do not fetch TEXT_OCR: HTTP 403; snippet only — the user reads the full page on ndk.cz by hand, signed in)"


def build_search_params(query, rows="30", public_only=False):
    """Build Solr query parameters for Kramerius v5 page search."""
    q = f"({query}) AND fedora.model:page"
    if public_only:
        q += " AND dostupnost:public"
    return {
        "q": q,
        "fl": "PID,root_title,root_pid,datum_str,details,dostupnost",
        "rows": str(rows),
        "wt": "json",
        "hl": "true",
        "hl.fl": "text_ocr",
        "hl.fragsize": "250",
    }


def format_results(data):
    """Format Kramerius v5 search response lines, tagging non-public works clearly while keeping OCR snippets."""
    lines = [f"found {data['response']['numFound']}"]
    hl = data.get("highlighting", {})
    for doc in data["response"]["docs"]:
        access = doc.get("dostupnost")
        access_label = access if access == "public" else f"{access or 'unknown'} [{PRIVATE_TAG}]"
        lines.append(
            f"- {doc.get('datum_str')} | {str(doc.get('root_title'))[:60]} | "
            f"{doc.get('details')} | {doc['PID']} | {access_label}"
        )
        snippet = " | ".join(hl.get(doc["PID"], {}).get("text_ocr", []))[:400].replace("\n", " ")
        if snippet:
            lines.append(f"    {snippet}")
    return lines


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if not args or args[0] in ("-h", "--help"):
        sys.exit(__doc__)
    query = args[0]
    rest = args[1:]
    unknown = [a for a in rest if a not in ("--public-only", "--all", "--vse") and not a.isdigit()]
    if unknown:
        sys.exit(__doc__)
    rows = next((a for a in rest if a.isdigit()), "30")
    public_only = "--public-only" in rest
    params = build_search_params(query, rows=rows, public_only=public_only)
    url = API_SEARCH + "?" + urllib.parse.urlencode(params)
    data = json.load(urllib.request.urlopen(url, timeout=90))
    for line in format_results(data):
        print(line)


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too without -X utf8 (cp1250 cannot encode "→", for example)
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    main()
