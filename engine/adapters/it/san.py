"""Portale Archivi Nazionali (SIAS/SAN) holdings lookup: which series a comune or parish archive keeps, and for which years.

The portal's robots.txt allows all agents. It serves JSON to the same Liferay endpoints its own pages call. The network
fetchers import the shared brake (`common/slusne.py`), which holds this host to one request every 3 s for all processes.
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional

BASE = "https://archivinazionali.cultura.gov.it/it/"
SEARCH_URL = (BASE + "risultati-di-ricerca?p_p_id=it_inera_multiple_search_MultipleSearchPortlet&p_p_lifecycle=2"
              "&p_p_state=normal&p_p_mode=view&p_p_resource_id=%2Fsearch&p_p_cacheability=cacheLevelPage&")
CHILDREN_URL = (BASE + "patrimonio-documentario?p_p_id=it_inera_icar_search_complessi_DetailComplessiPortlet"
                "&p_p_lifecycle=2&p_p_state=normal&p_p_mode=view&p_p_resource_id=%2Fentita%2Ftree%2Fsearch%2Fchildren"
                "&p_p_cacheability=cacheLevelPage&_it_inera_icar_search_complessi_DetailComplessiPortlet_entitaId=")
DETAIL_URL = BASE + "patrimonio-documentario/-/ca/view/"
ARK = {"ca": "https://n2t.net/ark:/22580/ca_", "sdr": "https://n2t.net/ark:/22580/sr_"}
KINDS = {"ca": "fonds", "ag": "agent", "sdr": "finding_aid", "sc": "place", "ua": "file", "ud": "item", "pist": "profile",
         "pdr": "path"}
USER_AGENT = "genealogy-engine/1.0 (+https://github.com/pavelzbornik/genealogy-engine)"

# Labels on a SIAS detail page, in page order. The value of one label runs up to the next label.
_LABELS = ("Estremi cronologici", "Consistenza", "Criteri di ordinamento", "Ambiti e contenuto",
           "Condizioni di accesso e di utilizzo", "Compilatori", "Enti, Famiglie, Persone")


def parse_search(data: Dict[str, Any]) -> List[Dict[str, str]]:
    """Flatten a portal search response into [{title, kind, id, url, ark}]."""
    out = []
    for unit in (data.get("data") or {}).get("units") or []:
        for item in unit.get("items") or []:
            route = item.get("route") or ""
            m = re.search(r"/-/([a-z]+)/view/(\d+)", route)
            seg, ident = (m.group(1), m.group(2)) if m else ("", "")
            row = {"title": (item.get("title") or "").strip(), "kind": KINDS.get(seg, seg or "other"), "id": ident,
                   "url": route}
            if seg in ARK:
                row["ark"] = ARK[seg] + ident
            out.append(row)
    return out


def _years(node: Dict[str, Any]) -> str:
    spans = (node.get("data") or {}).get("estremiCronologici") or []
    return ", ".join(re.sub(r"\s*-\s*", "-", s.strip()) for s in spans)


def parse_children(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Child nodes of an archival description (fonds, sub-fonds, series)."""
    return [{"id": str(n.get("id")), "title": (n.get("title") or "").strip(), "years": _years(n),
             "type": n.get("type") or "", "has_children": bool(n.get("hasChildren")),
             "digital": bool(n.get("hasOggettiDigitali") or n.get("hasDescendantsOggettiDigitali")),
             "url": DETAIL_URL + str(n.get("id"))}
            for n in (data.get("data") or {}).get("nodi") or []]


def _page_text(page: str) -> str:
    page = re.sub(r"<(script|style|head)\b[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def parse_detail_text(page: str) -> Dict[str, str]:
    """Years, extent, contents and access conditions from a SIAS series page."""
    text = _page_text(page)
    found: Dict[str, str] = {}
    for i, label in enumerate(_LABELS):
        start = text.find(label + " ")
        if start < 0:
            continue
        start += len(label) + 1
        ends = [p for p in (text.find(" " + nxt + " ", start) for nxt in _LABELS[i + 1:]) if p >= 0]
        found[label] = text[start:min(ends) if ends else start + 400].strip()
    access = found.get("Condizioni di accesso e di utilizzo", "")
    access = re.sub(r"^Condizioni di accesso\s*(Note:\s*)?", "", access).strip()
    extent = re.sub(r"^(Integrazione alla descrizione|Consistenza totale)\s*", "", found.get("Consistenza", ""))
    return {"years": found.get("Estremi cronologici", ""), "extent": extent,
            "arrangement": found.get("Criteri di ordinamento", ""), "content": found.get("Ambiti e contenuto", ""),
            "access": access}


def access_kind(detail: Optional[Dict[str, str]], digital: bool = False) -> str:
    """Map a SIAS access note onto the log coverage vocabulary."""
    note = ((detail or {}).get("access") or "").lower()
    if any(w in note for w in ("esclus", "non consultabil", "riservat")):
        return "blocked"
    return "browser" if digital else "on_request"


def _fetch_json(url: str) -> Dict[str, Any]:
    from ..common import slusne  # noqa: F401 – import patches http.client with the shared brake
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "X-Requested-With": "XMLHttpRequest"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _fetch_text(url: str) -> str:
    from ..common import slusne  # noqa: F401
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def holdings(
    place: str,
    *,
    fetch_json: Callable[[str], Dict[str, Any]] = _fetch_json,
    fetch_text: Callable[[str], str] = _fetch_text,
    depth: int = 2,
    match: Optional[str] = None,
    max_nodes: int = 60,
) -> Dict[str, Any]:
    """Find a place's archival fonds and list their series with years.

    Only series whose title matches `match` (a regular expression) get their detail page fetched for extent and access
    conditions, and become coverage entries. `max_nodes` caps all requests a single run sends, the search included.
    Each coverage entry names the fonds it belongs to as its repository, without the fonds' date span.
    """
    pattern = re.compile(match, re.I) if match else None
    budget, skipped = [max_nodes], [False]

    def spend() -> bool:
        if budget[0] <= 0:
            skipped[0] = True
            return False
        budget[0] -= 1
        return True

    if not spend():
        return {"place": place, "repository": "", "matches": [], "fonds": [], "coverage": [], "truncated": True}
    hits = parse_search(fetch_json(SEARCH_URL + urllib.parse.urlencode({"keywords": place})))
    folded = place.lower()
    fonds = [h for h in hits if h["kind"] == "fonds" and folded in h["title"].lower()]
    # A place returns its root fonds and its sub-fonds. A sub-fonds already reached from its root is not walked twice.
    seen: set = set()
    coverage: List[Dict[str, str]] = []
    repository = next((h["title"] for h in hits if h["kind"] == "place"), "")

    def walk(node_id: str, level: int, holder: str) -> List[Dict[str, Any]]:
        if level > depth or not spend():
            return []
        kids = parse_children(fetch_json(CHILDREN_URL + node_id))
        for kid in kids:
            seen.add(kid["id"])
            if pattern and pattern.search(kid["title"]) and spend():
                kid["detail"] = parse_detail_text(fetch_text(kid["url"]))
                coverage.append({"repository": holder, "collection": kid["title"],
                                 "ref": "SIAS " + kid["id"], "years": kid["years"], "checked": "catalog",
                                 "access": access_kind(kid["detail"], kid["digital"]), "url": ARK["ca"] + kid["id"]})
            if kid["has_children"]:
                kid["children"] = walk(kid["id"], level + 1, holder)
        return kids

    out = []
    for f in fonds:
        if f["id"] in seen:
            continue
        f = dict(f)
        f["children"] = walk(f["id"], 1, re.sub(r"\s*\(\d{3,4}\s*-\s*\d{0,4}\)\s*$", "", f["title"]) or place)
        out.append(f)
    out = [f for f in out if f["id"] not in seen]
    coverage = list({c["ref"]: c for c in coverage}.values())
    return {"place": place, "repository": repository, "matches": hits, "fonds": out, "coverage": coverage,
            "truncated": skipped[0]}


def format_holdings(res: Dict[str, Any]) -> str:
    lines = [f"# {res['place']}: {len(res['fonds'])} fonds in Portale Archivi Nazionali"]

    def emit(nodes: List[Dict[str, Any]], indent: int) -> None:
        for n in nodes:
            flag = " [digital]" if n.get("digital") else ""
            years = "" if n.get("years") and n["years"] in n["title"] else f" ({n.get('years') or '?'})"
            lines.append(f"{'  ' * indent}- {n['title']}{years} {n.get('type', '')} SIAS {n['id']}{flag}")
            det = n.get("detail")
            if det:
                for key in ("extent", "content", "access"):
                    if det.get(key):
                        lines.append(f"{'  ' * indent}    {key}: {det[key]}")
            emit(n.get("children") or [], indent + 1)

    for f in res["fonds"]:
        lines.append(f"## {f['title']} – {f.get('ark') or f['url']}")
        emit(f["children"], 0)
    if res.get("truncated"):
        lines.append("(stopped at the request cap; rerun with a narrower --match or a higher --max-nodes)")
    if res["coverage"]:
        lines.append("\ncoverage (for `log add`):")
        lines.append(json.dumps(res["coverage"], ensure_ascii=False, indent=1))
    return "\n".join(lines) + "\n"
