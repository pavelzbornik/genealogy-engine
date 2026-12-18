#!/usr/bin/env python3
"""AHMP: convert legacy permalink URLs to the new digi.ahmp.cz path format (since 12 Dec 2026 the archive
flags permalink?xid=...&scan=... as deprecated).

Old format: https://digi.ahmp.cz/pragapublica/permalink?xid=<BOOK>&scan=<N>   (or katalog.ahmp.cz)
New format: https://digi.ahmp.cz/pragapublica/permalink/<BOOK>/<SCAN_UUID>    (or .../<BOOK> without scan)

The scan UUID cannot be derived from the scan number; supply a JSON map {xid: {scan_number: scan_uuid}}
collected from the viewer's select[name=imageNumber] options ("<order> <uuid>") on the book page.
Book UUID case is preserved as in the old link (some books are rejected if uppercased); scan UUID is lowercased.

Usage: ahmp_links.py MAP.json FILE [FILE...] [--write]
  Without --write, only reports what would be converted and what is missing from the map.
"""
import json
import re
import sys

OLD_LINK_RE = re.compile(
    r"https?://(?:digi|katalog)\.ahmp\.cz/pragapublica/permalink\?[^\s)\"'<>`\]]+"
)
STRICT_OLD_LINK_RE = re.compile(
    r"^https?://(?:digi|katalog)\.ahmp\.cz/pragapublica/permalink\?xid=([0-9A-Fa-f]{32})(?:&(?:amp;)?scan=(\d+))?$"
)
NEW_PREFIX = "https://digi.ahmp.cz/pragapublica/permalink/"


def load_map(path):
    """Load {xid: {scan_num: scan_uuid}} with normalized uppercase book keys and lowercase scan UUIDs."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    return {k.upper(): {str(n): u.lower() for n, u in v.items()} for k, v in raw.items()}


def new_link(xid, scan, mapping):
    """Return the new digi.ahmp.cz URL, or None if the book or scan number is missing from mapping."""
    if scan is None:
        return NEW_PREFIX + xid
    scan_uuid = mapping.get(xid.upper(), {}).get(str(int(scan)))
    return f"{NEW_PREFIX}{xid}/{scan_uuid}" if scan_uuid else None


def convert_links(text, mapping):
    """Return (updated_text, converted_count, unmapped_urls)."""
    unmapped = []
    count = [0]

    def replace(match):
        raw = match.group(0)
        url = raw.rstrip(".,;:")
        trail = raw[len(url):]
        strict = STRICT_OLD_LINK_RE.match(url)
        if not strict:
            unmapped.append(url)
            return raw
        converted = new_link(strict.group(1), strict.group(2), mapping)
        if converted is None:
            unmapped.append(url)
            return raw
        count[0] += 1
        return converted + trail

    return OLD_LINK_RE.sub(replace, text), count[0], unmapped


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    write = "--write" in args
    positional = [a for a in args if a != "--write"]
    if len(positional) < 2 or positional[0] in ("-h", "--help"):
        sys.exit(__doc__.strip())
    mapping = load_map(positional[0])
    total = 0
    for path in positional[1:]:
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
        updated, count, unmapped = convert_links(text, mapping)
        total += count
        suffix = "" if write else " (dry run; pass --write to apply)"
        print(f"{path}: converted {count}, unmapped {len(unmapped)}{suffix}")
        for u in unmapped:
            print("  unmapped:", u)
        if write and count:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(updated)
    print(f"Total converted: {total}.")


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    main()
