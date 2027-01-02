"""Static book maps drawn from the workspace's places and public life events."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
import math
import re
from collections import Counter
from dataclasses import dataclass, field

from .layout import find_media
from .vocab import read_text_field
from .year_text import written_year


@dataclass
class Geography:
    title: str = ""
    intro: str = ""
    origin_id: str = ""
    plates: list = field(default_factory=list)
    points: list = field(default_factory=list)
    journeys: list = field(default_factory=list)


def geography(places, people, root, origin, seen, safe_text, reserved=(), locale=None):
    """Select an overview and documented endpoints, never infer a family route."""
    counts = Counter()
    pairs = []
    for p in people:
        if p["withheld"]:
            continue
        a, b = p["birth_place_id"], p["death_place_id"]
        counts.update(k for k in (a, b) if k in places)
        if (a and b and a != b and p["birth_year"] and p["death_year"]
                and p["birth_year"] <= p["death_year"] and p["full_name"]):
            born, died = (written_year(p[f"{k}_year"], p.get(f"{k}_precision"), p.get(f"{k}_year_end"), locale) for k in ("birth", "death"))
            pairs.append((born, died, p["full_name"], a, b))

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
                    result.plates.append((key, row["name"], path, safe_text(read_text_field(item, "caption", "popis"))))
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
    """Fit the same Web Mercator bounds to both the print map and its markers."""
    radius = 6378137
    xs = [radius * math.radians(p[3]) for p in points]
    ys = [radius * math.asinh(math.tan(math.radians(max(-85, min(85, p[2]))))) for p in points]
    x = (min(xs) + max(xs)) / 2
    y = (min(ys) + max(ys)) / 2
    unit = max((max(xs) - min(xs)) / 255, (max(ys) - min(ys)) / 140, 10)
    bbox = (x - 150 * unit, y - 90 * unit, x + 150 * unit, y + 90 * unit)
    positions = {p[0]: ((u - bbox[0]) / unit, (bbox[3] - v) / unit)
                 for p, u, v in zip(points, xs, ys)}
    return positions, 1000 * math.cosh(y / radius) / unit, bbox


def _download_map(url):
    # A worker process must be able to pass the error on: an HTTPError holds its open response and can't be pickled.
    try:
        with urlopen(url, timeout=25) as response:
            return response.read()
    except HTTPError as error:
        error.close()
        raise RuntimeError(f"The topographic map service answered HTTP {error.code}") from None
    except (URLError, OSError) as error:
        raise RuntimeError(f"The topographic map service could not be reached: {error}") from None


def static_map(bbox, cache):
    """Fetch one public map export per extent. No names or individual pins leave the device."""
    extent = ",".join(f"{n:.2f}" for n in bbox)
    url = ("https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/export"
           f"?bbox={extent}&bboxSR=3857&imageSR=3857&size=1000,600&format=jpg&f=image")
    name = "topo-" + hashlib.sha256(url.encode()).hexdigest()[:20] + ".jpg"
    path = Path(cache) / name if cache else None
    if path is None or not path.is_file():
        data = _download_map(url)
        if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
            raise ValueError("The topographic map service did not return a JPEG")
        if path is None:
            return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
        path.parent.mkdir(parents=True, exist_ok=True)
        new = path.with_name(f"{path.name}.{os.getpid()}")
        new.write_bytes(data)
        os.replace(new, path)  # another process may be waiting for the same map
    return path.resolve().as_uri()


def label_positions(points, positions):
    """Fit short labels in projection units, or use the existing numbered key for the whole map."""
    boxes = [(0, 0, 23, 16), (0, 161, 76, 180)]
    boxes.extend((x-5, y-5, x+5, y+5) for x, y in positions.values())
    result = {}
    for key, name, *_ in sorted(points, key=lambda p: -len(p[1])):
        x, y = positions[key]
        width = 8 + sum(5.8 if c.isupper() or c in "mw" else 4.1 for c in name)
        for offset in (0, -15, 15, -29, 29, -43, 43):
            for side in (1, -1):
                u, v = x + side*12, y + offset
                left, right = sorted((u, u + side*width))
                if not (3 <= left and right <= 297 and 9 <= v <= 171):
                    continue
                if any(left < b and right > a and v-8 < d and v+8 > c for a, c, b, d in boxes):
                    continue
                boxes.append((left, v-8, right, v+8))
                result[key] = (u, v, left)
                break
            if key in result:
                break
        if key not in result:
            return {}
    return result
