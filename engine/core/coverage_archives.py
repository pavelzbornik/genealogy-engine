"""Group the coverage worklist by archive (`coverage --by archive`), so that each archive can have one owner.

An archive is only ever read from the workspace's data: the portal of the volumes catalogued for the place, then the
volumes of its parish seat and the portal named by its jurisdictions or the parish file. A place with none of these is
listed under its country and region, which name no archive, and the rest under "unknown".
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..adapters.common.sources import extract_host, source_for
from ..adapters.cz.parishes import load_normalized_parishes
from .coverage import STEP_2_UNKNOWN, PlaceCatalogue, _fold, step_2_unknown

UNKNOWN = "unknown"
# Volume portals that are not an archive: family papers, an imported tree, the index of parish registers.
NOT_ARCHIVES = ("family", "gedcom", "matriky-index")
PLACES_SHOWN = 10


def portal_archive(portal: str, url: str = "") -> Optional[Tuple[str, Optional[str]]]:
    """(name, source) of a portal: the registry name that `access status` prints when sources.py knows it, else its
    host, else the portal as written with no source. None when it names no archive."""
    portal, url = (portal or "").strip(), (url or "").strip()
    if portal.lower() in NOT_ARCHIVES:
        return None
    for text in (portal, "-".join(_fold(portal).split()), url):     # "SOA Třeboň" is the source soa-trebon
        source = source_for(text)
        if source:
            return source.name, source.name
    host = extract_host(url) or (extract_host(portal) if "." in portal and " " not in portal else "")
    name = host[4:] if host.startswith("www.") else host
    return (name or portal, None) if name or portal else None


def place_archives(con, root) -> Dict[str, Dict[str, Any]]:
    """Place ID -> {archive, kind, source, from, other_archives} for every place of the catalogue."""
    catalogue = PlaceCatalogue.from_db(con)
    volumes: Dict[str, Tuple[str, Optional[str]]] = {}
    linked: Dict[str, set] = defaultdict(set)            # place -> IDs of the volumes catalogued for it
    for r in con.execute("SELECT id, portal, url, extra_json FROM volumes"):
        found = portal_archive(r["portal"], r["url"])
        if not found:
            continue
        volumes[r["id"]] = found
        extra = json.loads(r["extra_json"] or "{}")
        for pid in [extra.get("place_id")] + list(extra.get("place_ids") or []):
            if pid:
                linked[pid].add(r["id"])
    seats: Dict[str, set] = defaultdict(set)
    named: Dict[str, List[Tuple[str, Optional[str]]]] = defaultdict(list)
    for r in con.execute("SELECT place_id, volume_ids_json, seat_place_id, extra_json FROM place_jurisdictions"):
        linked[r["place_id"]].update(v for v in json.loads(r["volume_ids_json"] or "[]") if v in volumes)
        if r["seat_place_id"]:
            seats[r["place_id"]].add(r["seat_place_id"])
        found = portal_archive(json.loads(r["extra_json"] or "{}").get("portal"))
        if found:
            named[r["place_id"]].append(found)
    for village, record in load_normalized_parishes(root).items():
        pid, found = catalogue.resolve(village), portal_archive(record["portal"])
        if pid and found:
            named[pid].append(found)

    result = {}
    for r in con.execute("SELECT id, country, extra_json FROM places"):
        pid = r["id"]
        own = Counter(volumes[v] for v in linked.get(pid, ()))
        parish = Counter(volumes[v] for seat in seats.get(pid, ()) for v in linked.get(seat, ())) \
            or Counter(a for place in (pid, *sorted(seats.get(pid, ()))) for a in named.get(place, ()))
        held = own or parish
        if held:
            # most volumes first; the others are listed, since the place needs them too
            ranked = sorted(held, key=lambda a: (-held[a], a[0]))
            result[pid] = {"archive": ranked[0][0], "kind": "archive", "source": ranked[0][1],
                           "from": "volumes" if own else "parish", "other_archives": [a[0] for a in ranked[1:]]}
            continue
        extra = json.loads(r["extra_json"] or "{}")
        region = [t for t in (r["country"], extra.get("departement") or extra.get("region")) if t]
        result[pid] = {"archive": ", ".join(region) or UNKNOWN, "kind": "region" if region else "unknown",
                       "source": None, "from": "region" if region else None, "other_archives": []}
    return result


def _lowest(rows) -> Optional[int]:
    return min((r["k"] for r in rows if r.get("k")), default=None)


def _order(entry):
    return -entry["people"], entry["lowest_ancestor"] or float("inf")


def group_by_archive(con, root, rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The coverage rows grouped by the archive of each person's place (row key `place_id`), every person once.
    Groups with most people come first, regions after archives and "unknown" last."""
    archives = place_archives(con, root)
    nowhere = {"archive": UNKNOWN, "kind": "unknown", "source": None, "from": None, "other_archives": []}
    groups: Dict[Tuple[str, str], Dict[Tuple[Optional[str], Optional[str]], List[Dict[str, Any]]]] = {}
    names = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM places")}
    for row in rows:
        info = archives.get(row.get("place_id"), nowhere)
        spot = (row.get("place_id"), names.get(row.get("place_id")) or row.get("place"))
        groups.setdefault((info["kind"], info["archive"]), {}).setdefault(spot, []).append(row)
    out = []
    for (kind, archive), spots in groups.items():
        people = [r for rows_here in spots.values() for r in rows_here]
        places = [dict(place_id=pid, name=name, people=len(rows_here), lowest_ancestor=_lowest(rows_here),
                       **{key: archives.get(pid, nowhere)[key] for key in ("from", "other_archives")})
                  for (pid, name), rows_here in spots.items()]
        places.sort(key=lambda p: (*_order(p), p["name"] or ""))
        people.sort(key=lambda r: r.get("k") or float("inf"))
        out.append({"archive": archive, "kind": kind,
                    "source": next((archives[pid]["source"] for pid, _ in spots if pid in archives), None),
                    "people": len(people), "lowest_ancestor": _lowest(people), "places": places,
                    "person_ids": [r["person_id"] for r in people]})
    kinds = ("archive", "region", "unknown")
    return sorted(out, key=lambda g: (kinds.index(g["kind"]), *_order(g), g["archive"]))


def _label(group):
    return group["archive"] + (" (no archive catalogued)" if group["kind"] == "region" else "")


def _places_text(group):
    shown = [f"{p['name'] or 'no place'} {p['people']}" for p in group["places"][:PLACES_SHOWN]]
    more = len(group["places"]) - len(shown)
    return ", ".join(shown) + (f", +{more} more" if more else "")


def format_archives(data: Dict[str, Any], markdown: bool = False, limit: Optional[int] = None) -> str:
    """Text or Markdown of the grouped worklist; `--json` has every place and person ID."""
    groups = data["archives"]
    shown = groups[:limit] if limit else groups
    lines = [STEP_2_UNKNOWN, ""] if step_2_unknown(data) else []
    if markdown:
        lines += ["| Archive | People | Lowest ancestor | Places |", "|---|---:|---:|---|"]
        for g in shown:
            cells = _label(g), g["people"], g["lowest_ancestor"] or "", _places_text(g)
            lines.append("| " + " | ".join(str(c).replace("|", "\\|") for c in cells) + " |")
        lines.append("")
    for g in shown if not markdown else ():
        ancestor = f", lowest ancestor {g['lowest_ancestor']}" if g["lowest_ancestor"] else ""
        lines.append(f"{_label(g)}: {g['people']} people{ancestor}\n  {_places_text(g)}")
    lines.append(f"{data['queue_total']} people in {len(groups)} groups"
                 + (f", {len(shown)} shown (--limit)" if len(shown) < len(groups) else ""))
    return "\n".join(lines) + "\n"
