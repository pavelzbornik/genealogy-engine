"""Read-only Connections API for research agents."""

from __future__ import annotations

import hashlib
import heapq
import json
from collections import Counter

from .connection_index import Index
from .connection_leads import Leads, UNAVAILABLE
from .year_text import year_text

MODES = {
    "person": ("person",),
    "record": ("record",),
    "witness": ("person",),
    "between": ("person_a", "person_b"),
    "branch": ("lineage", "branch"),
    "house": ("address",),
    "place": ("place",),
    "organization": ("organization",),
    "scan": (),
}
DISCOVERY = {"person", "branch", "scan"}
CONTEXT = {"house", "place", "organization"}
INVALID = "Invalid connection options."


def _validate(mode, ids, options):
    if (
        not isinstance(mode, str)
        or mode not in MODES
        or not isinstance(ids, (tuple, list))
        or len(ids) != len(MODES[mode])
    ):
        raise ValueError(INVALID)
    allowed = {"limit", "offset", "evidence"}
    if mode in DISCOVERY:
        allowed.update(("expand", "frequent_only"))
    if mode in CONTEXT:
        allowed.update(("from_year", "to_year"))
    if options.keys() - allowed:
        raise ValueError(INVALID)
    expand = options.get("expand", [])
    if not isinstance(expand, (list, tuple)) or not all(isinstance(v, str) and v for v in [*ids, *expand]):
        raise ValueError(INVALID)
    for key, lo, hi in [("limit", 1, 100), ("offset", 0, 2**31 - 1), ("from_year", 1, 9999), ("to_year", 1, 9999)]:
        if key in options and (type(options[key]) is not int or not lo <= options[key] <= hi):
            raise ValueError(INVALID)
    if options.get("from_year", 1) > options.get("to_year", 9999):
        raise ValueError(INVALID)
    if type(options.get("frequent_only", False)) is not bool:
        raise ValueError(INVALID)
    if "evidence" in options and (
        not isinstance(options["evidence"], str) or not options["evidence"] or options.get("frequent_only")
    ):
        raise ValueError(INVALID)


def _note(index, shown, steps, partial):
    lines = []
    for r in shown:
        e = index.events[r.event]
        date = year_text(e["year"], e["precision"], e["year_end"], "en") or "undated"
        subject = index.names.get(r.subject)
        label = e["kind"] + (f" of {subject}" if subject and r.participant != r.subject else "")
        lines.append(f"{index.names[r.participant]} ({r.role}), {label}, {date} [{r.record}].")
    for step in steps:
        a, b = index.names[step["from"]], index.names[step["to"]]
        sources = ", ".join(c["record_id"] for c in step["citations"]) or "uncited tree link"
        lines.append(f"{a} is recorded as {step['role']} of {b} [{sources}].")
    if partial:
        lines.append("This note covers a selection of the evidence.")
    lines.append("Check the original records before drawing conclusions about kinship.")
    return " ".join(lines)


class Report:
    def __init__(self, index, mode, ids, options):
        self.index = index
        self.mode = mode
        self.ids = ids
        self.offset = options.get("offset", 0)
        self.limit = options.get("limit", 20)
        self.end = self.offset + self.limit
        self.evidence = options.get("evidence")
        self.scope = {"ids": list(ids)}
        for key in ("from_year", "to_year"):
            if key in options:
                self.scope[key] = options[key]
        if options.get("expand"):
            self.scope["expand"] = sorted(set(options["expand"]))
        self.groups = []
        self.frequent = {"total": 0, "rows": []}
        self.warnings = []
        self.total = 0
        self.status = None

    def key(self, ids):
        raw = json.dumps([self.mode, self.scope, ids], sort_keys=True)
        return hashlib.sha256(raw.encode()).hexdigest()[:24]

    def add(self, kind, ids, rows, info, explain=None):
        ordered = sorted(rows, key=self.index.order)
        if self.evidence:
            self.total = len(ordered)
            shown = ordered[self.offset : self.end]
        else:
            shown = ordered[:5]
        if explain:
            info.update(explain(ids, shown))
        partial = len(shown) < len(ordered)
        if partial and "partial_evidence" not in self.warnings:
            self.warnings.append("partial_evidence")
        follow = [["report", "record", r, "--json"] for r in sorted({row.record for row in shown})]
        if kind == "family":
            follow.append(["connections", "between", *ids, "--json"])
        self.groups.append(
            dict(
                kind=kind,
                ids=list(ids),
                key=self.key(ids),
                evidence_count=len(rows),
                appearances=[self.index.describe(row) for row in shown],
                note=_note(self.index, shown, info.get("steps", []), partial),
                next_queries=follow,
                **info,
            )
        )

    def discovery(self, con, options):
        leads = Leads(con, self.index, self.mode, self.ids, self.scope.get("expand", []))
        if leads.target in leads.source:
            self.status = "already_connected"
            self.total = 1
            if self.evidence:
                raise ValueError(UNAVAILABLE)
            if not self.offset:
                self.add("path", self.ids, [], {"steps": self.index.path(*self.ids)})
            return
        frequent = leads.frequent()
        only = options.get("frequent_only")
        self.frequent = {
            "total": len(frequent),
            "rows": frequent[self.offset : self.end] if only else frequent[:5],
        }
        if only:
            self.total = len(frequent)
            return
        counts = Counter()

        def matching():
            for score, pair, via in leads.ranked():
                counts[score] += 1
                if not self.evidence or self.key(pair) == self.evidence:
                    yield score, pair, via

        page = heapq.nsmallest(1 if self.evidence else self.end, matching())
        self.total = sum(counts.values())
        if not self.total and frequent:
            self.status = "frequent_only"
        for score, pair, via in page if self.evidence else page[self.offset :]:
            rows, info = leads.detail(pair, via, counts[score] > 1)
            self.add("family", pair, rows, info, leads.explain)

    def result(self, options):
        if self.evidence and not self.groups:
            raise ValueError(UNAVAILABLE)
        returned = len(self.groups)
        if self.evidence:
            returned = len(self.groups[0]["appearances"])
        if options.get("frequent_only"):
            returned = len(self.frequent["rows"])
        page = dict(
            total=self.total,
            limit=self.limit,
            offset=self.offset,
            returned=returned,
            next_offset=self.end if self.end < self.total else None,
        )
        return dict(
            schema_version=1,
            mode=self.mode,
            status=self.status or ("ok" if self.total else "empty"),
            scope=self.scope,
            groups=self.groups,
            frequent=self.frequent,
            page=page,
            warnings=self.warnings,
        )


def query(con, mode, ids, **options):
    """Use one snapshot. Preserve the caller's connection and any transaction it already owns."""
    _validate(mode, ids, options)
    own = not con.in_transaction
    if own:
        con.execute("BEGIN")
    try:
        report = Report(Index(con), mode, ids, options)
        report.discovery(con, options)
        return report.result(options)
    finally:
        if own:
            con.rollback()
