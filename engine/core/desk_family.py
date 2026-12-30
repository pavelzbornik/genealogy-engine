"""Two-level picker over the existing lineage report. Expanding never changes membership."""
from collections import Counter, defaultdict
import json

from .branches import fold, surname_forms
from .desk_paths import _term, _walk


def _order(label, locale):
    if locale != "cs":
        return fold(label)
    # Czech sorts ch after h, and gives these letters their own positions.
    return "".join({"č": "c~", "ř": "r~", "š": "s~", "ž": "z~"}.get(c, fold(c))
                   for c in label.lower().replace("ch", "h~"))


def _initial(label, locale):
    if locale == "cs":
        if label[:2].lower() == "ch":
            return "Ch"
        if label[:1].upper() in {"Č", "Ř", "Š", "Ž"}:
            return label[:1].upper()
    return fold(label)[:1].upper()


def _path(root, anchor, previous, names, citations):
    if root not in names or anchor not in names or anchor not in previous:
        return dict(path=[], reason="noRoot" if root not in names else
                    "noAnchor" if anchor not in names else "noFamilyPath")
    steps = []
    while previous[anchor]:
        owner, rid, role = previous[anchor]
        steps.append(dict(name=names[anchor], role=role, cited=bool(citations.get(rid))))
        anchor = owner
    steps.reverse()
    return dict(path=steps, relation=_term([s["role"] for s in steps], None))


class FamilyIndex:
    def __init__(self, tree, con, project, surnames, uncertain):
        self.filters = dict(tree.branches)
        self.locale = project.get("locale")
        root = project.get("root_person_id")
        self.root = tree.names.get(root)
        parents = defaultdict(list)
        for pid, edges in tree.edges.items():
            parents[pid] = [(other, rid, role) for other, role, rid in edges if role in ("father", "mother")]
        previous = _walk(root, parents)
        numbers = {}
        for pid, values in con.execute("SELECT person_id,all_kekules_json FROM person_computed ORDER BY person_id"):
            for number in json.loads(values):
                numbers.setdefault(number, pid)

        self.main, self.children, self.terms = [], {}, {}
        self.primary = set()
        ranks = {"line": 0, "twig": 2, "unlinked": 3, "rest": 4}
        for line in project.get("lineages") or []:
            slug = line.get("slug")
            if not slug:
                continue
            anchor = line.get("anchor_person_id")
            if anchor not in tree.names:
                try:
                    number = int(line.get("legacy_k") or line.get("root_kekule") or 0)
                except (ValueError, TypeError, OverflowError):
                    number = 0
                anchor = numbers.get(number) if number > 0 else None
            label = line.get("name") or slug
            key = json.dumps([slug])
            groups = [g for g in tree.branches.values() if g.get("lineage") == slug and g["ids"]]
            groups.sort(key=lambda g: (ranks.get(g["kind"], 1), _order(g["label"], self.locale), g["key"]))
            members = set().union(*(g["ids"] for g in groups))
            self.filters[key] = dict(ids=members, label=label, kind="lineage")
            self.children[slug] = [dict(key=g["key"], kind=g["kind"], count=len(g["ids"]),
                                        label=g.get("short_label") or g["label"],
                                        parent=tree.branches.get(g.get("parent"), {}).get("short_label"))
                                   for g in groups]
            forms = surname_forms(line, surnames.get(slug) or {}, None)
            self.terms[slug] = fold(" ".join([label, *forms, *(g["label"] for g in groups)]))
            self.primary.update(tree.surname[p] for p in members if tree.surname[p] != "?" and p not in uncertain)
            self.primary.update(forms.intersection(tree.spellings))
            self.main.append(dict(key=key, slug=slug, label=label, count=len(members), branches=len(groups),
                                  **_path(root, anchor, previous, tree.names, tree.citations)))
        self.main.sort(key=lambda r: (_order(r["label"], self.locale), r["key"]))
        self.other = []
        for kind, members in (("unknown", {p for p, k in tree.surname.items() if k == "?"}),
                              ("uncertain", uncertain), ("unmatched", tree.branches.get("unmatched", {}).get("ids"))):
            if members:
                key = "unmatched" if kind == "unmatched" else "other:" + kind
                self.filters[key] = dict(ids=members, label=kind, kind=kind)
                self.other.append(dict(key=key, label=kind, kind=kind, count=len(members)))
        counts = Counter(tree.surname.values())
        self.keys = {k: (2 if k == "?" or k.startswith("(") else 0 if k in self.primary else 1,
                         _order(label, self.locale), k) for k, label in tree.spellings.items()}
        self.az = [dict(key=k, label=tree.spellings[k], count=counts[k])
                   for k in sorted(counts, key=self.keys.get) if self.keys[k][0] != 2]
        self.letters = {r["key"]: _initial(r["label"], self.locale) for r in self.az}
        self.aliases = {k: fold(label) + " " + k for k, label in tree.spellings.items()}
        for name, (key, _) in tree.aliases.items():
            if key in self.aliases:
                self.aliases[key] += " " + name

    def page(self, filters, offset, limit=20):
        query, letter = fold(filters.get("query")), _order(filters.get("letter") or "", self.locale)
        tier, slug = filters.get("tier", "main"), filters.get("expand")
        children = self.children.get(slug, [])
        if query and slug and query not in fold(next((r["label"] for r in self.main if r["slug"] == slug), "")):
            children = [r for r in children if query in fold(r["label"])] or children
        child_offset = offset if tier == "children" and offset < len(children) else 0
        main = [r for r in self.main if query in self.terms[r["slug"]]]
        az = [r for r in self.az if (query or r["key"] not in self.primary)
              and query in self.aliases[r["key"]] and (not letter or _order(self.letters[r["key"]], self.locale) == letter)]
        rows = self.other if tier == "other" else az if tier == "az" else main
        start = offset if offset < len(rows) else 0
        branch_limit = min(limit, 6)
        return dict(root=self.root, branch_limit=branch_limit, rows=rows[start:start + limit], total=len(rows), offset=start, limit=limit,
                    main=len(main), az=len(az), other=len(self.other),
                    letters=sorted({v for k, v in self.letters.items() if k not in self.primary and v},
                                   key=lambda v: _order(v, self.locale)),
                    children=children[child_offset:child_offset + branch_limit], child_total=len(children),
                    child_offset=child_offset)
