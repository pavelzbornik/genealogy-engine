"""Static book maps drawn from the workspace's places and public life events."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field

from .layout import find_media


@dataclass
class Geography:
    title: str = ""
    intro: str = ""
    origin_id: str = ""
    plates: list = field(default_factory=list)
    points: list = field(default_factory=list)
    journeys: list = field(default_factory=list)


def geography(places, people, root, origin, seen, safe_text, reserved=()):
    """Select an overview and documented endpoints, never infer a family route."""
    counts = Counter()
    pairs = []
    for p in people:
        if p["is_living"]:
            continue
        a, b = p["birth_place_id"], p["death_place_id"]
        counts.update(k for k in (a, b) if k in places)
        if (a and b and a != b and p["birth_year"] and p["death_year"]
                and p["birth_year"] <= p["death_year"] and p["full_name"]):
            pairs.append((p["birth_year"], p["death_year"], p["full_name"], a, b))

    start = origin.get("place_id")
    if start and start not in places:
        raise ValueError(f"Unknown book origin place {start!r}")
    result = Geography(safe_text(origin.get("title") or (places[start]["name"] if start else "")),
                       safe_text(origin.get("intro", "")), start)
    ids = list(dict.fromkeys(([start] if start else []) + origin.get("places", [])
                             + sorted(counts, key=lambda k: (-counts[k], k))))
    for key in ids:
        if key not in places:
            raise ValueError(f"Unknown book place {key!r}")
        row = places[key]
        lat, lon = row["lat"], row["lon"]
        if lat is not None and lon is not None and len(result.points) < 8:
            result.points.append((key, row["name"], lat, lon))
        if key in seen or (key in reserved and key != start):
            continue
        for item in json.loads(row["maps_json"] or "[]") or []:
            image = item.get("img", "")
            if not re.fullmatch(r"[\w.-]+", image):
                continue
            for ext in (".jpg", ".jpeg", ".png", ".webp"):
                path = find_media(root, "crops", image + ext)
                if path:
                    result.plates.append((key, row["name"], path, safe_text(item.get("popis") or "")))
                    seen.add(key)
                    break
            if key in seen:
                break
    visible = {p[0] for p in result.points}
    for birth, death, name, a, b in sorted(pairs):
        if a in visible and b in visible:
            result.journeys.append((name, birth, death, a, b))
            break
    return result


def project(points):
    """Local equirectangular projection in a 300 by 180 point drawing."""
    scale_x = math.cos(math.radians(sum(p[2] for p in points) / len(points)))
    xs = [p[3] * scale_x for p in points]
    ys = [-p[2] for p in points]
    scale = min(262 / max(max(xs) - min(xs), .001), 145 / max(max(ys) - min(ys), .001))
    positions = {p[0]: (150 + (x - (min(xs) + max(xs)) / 2) * scale,
                   90 + (y - (min(ys) + max(ys)) / 2) * scale)
            for p, x, y in zip(points, xs, ys)}
    # One latitude degree is approximately 111 km at this scale.
    return positions, scale / 111.2
