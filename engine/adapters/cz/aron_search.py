#!/usr/bin/env python3
"""Search for volumes on the ARON portal (SOA Zámrsk, fond Sbírka matrik Východočeského kraje).
Usage: aron_search.py "<text in the description, e.g. a village>" [fond name filter] [max]
  Several words separated by commas must all be in the description: "Vinice,Hořice" = Vinice in the parish of Hořice
  (there are often several villages with the same name, so the results are sorted by parish / first village in the description).
Prints: apu_id | reference code, type and years | description (the villages the volume covers).
It also lists volumes without scans (mostly 20th century). `aron_img.py <apu_id> info` shows whether a volume is online (scans: 0 = not online)."""
import json, re, sys, time, urllib.request
if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):   # show help instead of crashing
    sys.exit(__doc__.strip())
import os as _os, sys as _sys; _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
_sys.path.append(_os.path.normpath(_os.path.join(_sys.path[0], "..", "common")))   # run in place in the engine; last, so a workspace's tools/slusne.py still comes first
import slusne as brake  # noqa: E402 - the brake, imported by its old file name: in a workspace whose tools/slusne.py forwards to the engine, that forwarder stays the brake child processes run (issue #17)
for _s in (sys.stdout, sys.stderr):   # UTF-8 output on Windows too without -X utf8 (cp1250 cannot encode "→", for example)
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

API = "https://aron.vychodoceskearchivy.cz/api/aron"

def post(path, body, tries=3):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    for attempt in range(tries):   # ARON sometimes does not answer (timeout); retry after a pause
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.load(r)
        except OSError:
            if attempt == tries - 1:
                raise
            time.sleep(5 * (attempt + 1))

def search(desc, name="Sbírka matrik Východočeského kraje", maxn=500):
    out, offset = [], 0
    while True:
        d = post("/apu/listview?listType=SEARCH", {
            "filters": [{"field": "type", "operation": "EQ", "value": "ARCH_DESC"},
                        {"operation": "FTXF", "field": "name", "value": name},
                        *({"operation": "FTXF", "field": "description", "value": w.strip()}
                          for w in desc.split(",") if w.strip())],
            "sort": [], "offset": offset, "size": 100, "aggregations": []})
        items = d.get("items", [])
        out += items
        offset += len(items)
        if not items or offset >= min(d.get("count", 0), maxn):
            return out, d.get("count")

def place(desc):
    """Sort key: the description without the leading book type ("římskokatolická matrika NAROZENÝCH, ..."), i.e. from the parish / first village."""
    parts = (desc or "").split(", ")
    while parts and re.search(r"matrika|index", parts[0]):
        parts.pop(0)
    return re.sub(r"^\(?(farnost|soudní okres) ", "", ", ".join(parts))

if __name__ == "__main__":
    desc = sys.argv[1]
    name = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else "Sbírka matrik Východočeského kraje"
    maxn = int(sys.argv[3]) if len(sys.argv) > 3 else 500
    items, cnt = search(desc, name, maxn)
    print("count", cnt)
    for i in sorted(items, key=lambda i: (place(i.get("description")), i["name"])):
        n = i["name"].split(": ", 1)[-1]
        print(i["id"], "|", n.replace("Sbírka matrik Východočeského kraje, ", ""), "|", (i.get("description") or "")[:220])
