"""A tone for every ancestor's branch. Each of the four family lines keeps its colour. Inside it the line that hands
down the surname, father to father, is dark, and the four great-grandparent branches have soft tones next to the
family's own, so that the eye can follow one of them outwards.

Tones are worked out in OKLCH, where the same step looks the same on every colour."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, Mapping, Tuple

# Lightness added, chroma kept, and hue turned in degrees, for the branch of (father's, mother's) side and again.
_SOFT = {"1": (.04, .85, 20), "00": (0, 1, 0), "01": (.07, .8, -8), "10": (-.05, .85, 24), "11": (.07, .85, 42)}
_DARK = (-.13, 1.12, 0)
# The neighbouring lines turn away from each other, so that two families never meet in the same tone.
_TURN = {"g0": -1, "g1": 1, "g2": -1, "g3": 1}
_STRONG, _PALE = .95, .56       # how strong a branch is against the paper


@dataclass(frozen=True)
class Tone:
    color: str
    share: float
    surname: bool = False           # on the line that hands down the surname


def _lch(color: str) -> Tuple[float, float, float]:
    r, g, b = (c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
               for c in (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    p, q, s = (x ** (1 / 3) for x in (.4122214708 * r + .5363325363 * g + .0514459929 * b,
                                      .2119034982 * r + .6806995451 * g + .1073969566 * b,
                                      .0883024619 * r + .2817188376 * g + .6299787005 * b))
    a = 1.9779984951 * p - 2.428592205 * q + .4505937099 * s
    b = .0259040371 * p + .7827717662 * q - .808675766 * s
    return .2104542553 * p + .793617785 * q - .0040720468 * s, math.hypot(a, b), math.atan2(b, a)


def shifted(color: str, lighter: float, chroma: float, turn: float) -> str:
    """`color` with its lightness, chroma and hue moved. What print cannot show is cut off per channel."""
    lum, c, h = _lch(color)
    lum, c, h = lum + lighter, c * chroma, h + math.radians(turn)
    a, b = c * math.cos(h), c * math.sin(h)
    p, q, s = ((lum + .3963377774 * a + .2158037573 * b) ** 3, (lum - .1055613458 * a - .0638541728 * b) ** 3,
               (lum - .0894841775 * a - 1.291485548 * b) ** 3)
    out = []
    for x in (4.0767416621 * p - 3.3077115913 * q + .2309699292 * s, -1.2684380046 * p + 2.6097574011 * q - .3413193965 * s,
              -.0041960863 * p - .7034186147 * q + 1.707614701 * s):
        x = min(1.0, max(0.0, x))
        out.append(round(255 * (12.92 * x if x <= .0031308 else 1.055 * x ** (1 / 2.4) - .055)))
    return "#" + "".join(f"{x:02X}" for x in out)


def tones(nodes: Iterable[str], colors: Mapping[str, str]) -> Dict[str, Tone]:
    """The tone of every place `a<n>` from the grandparents' or the partners' parents' generation (4 to 7) outwards.
    The parents of `n` stand at 2n and 2n+1. Only the place counts, never who stands there."""
    out: Dict[str, Tone] = {}
    for node in nodes:
        if not node.startswith("a") or int(node[1:]) < 4:
            continue
        steps = bin(int(node[1:]))[3:]                  # from the centre outwards, 0 to the father and 1 to the mother
        group, way = f"g{int(steps[:2], 2)}", steps[2:]
        color = colors[group]
        if "1" not in way:
            out[node] = Tone(shifted(color, *_DARK), _STRONG, True)
        else:
            lighter, chroma, turn = _SOFT[way[:2]]
            out[node] = Tone(shifted(color, lighter, chroma, turn * _TURN[group]), _PALE)
    return out
