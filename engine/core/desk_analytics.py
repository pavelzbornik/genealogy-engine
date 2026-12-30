"""People, data quality and checks for one private, read-only research snapshot."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone

from . import audit, history, reasoner, reports, restricted
from .ontology import load_ontology


FIELDS = ("birth_year", "birth_place", "death_year", "death_place", "parents", "source")
_BUCKETS = ("hard", "soft", "info", "suppressed_soft", "suppressed_info")
_LEVELS = ("hard", "soft", "info", "exceptions")
_PARTS = {"line": "Main line", "twig": "Small offshoots", "rest": "Unplaced"}


class _Rows:
    """Keep the original report order and index each row under all affected people."""

    def __init__(self, rows):
        self.rows = rows
        self.by_person = defaultdict(list)
        for n, row in enumerate(rows):
            for pid in row["person_ids"]:
                self.by_person[pid].append(n)

    def selected(self, ids):
        if ids is None:
            return self.rows
        indices = {n for pid in ids for n in self.by_person.get(pid, ())}
        return [self.rows[n] for n in sorted(indices)]


def _branch_groups(con, project, people):
    """Read the branch report's projection. Named parts overlap their parent branch."""
    names = {line["slug"]: line.get("name") or line["slug"]
             for line in project.get("lineages") or [] if line.get("slug")}
    members, children, parts = defaultdict(set), defaultdict(list), defaultdict(set)
    unlinked = set()
    for line, pid, parent, part, slug in con.execute(
            "SELECT line_slug,person_id,parent_id,part,branch_slug FROM derived_branch_members"):
        members[line].add(pid)
        parts[line, part, slug].add(pid)
        children[line, parent].append(pid)
        if part == "unlinked":
            unlinked.add(pid)

    lineages, branches = {}, {}
    for line, name in names.items():
        key = json.dumps([line])
        lineages[key] = dict(key=key, label=name, ids=members[line], kind="lineage", lineage=line)
        for kind, label in _PARTS.items():
            key = json.dumps([line, kind])
            branches[key] = dict(key=key, label=f"{name} / {label}", short_label=label, ids=parts[line, kind, ""],
                                 kind=kind, lineage=line)
    for line, slug, kind, root, name, parent in con.execute(
            "SELECT line_slug,slug,kind,root_person_id,name,parent_slug FROM derived_branches "
            "ORDER BY line_slug,position"):
        key = json.dumps([line, "part" if kind == "part" else "branch", slug])
        ids = parts[line, kind, slug]
        if kind == "part":
            stack = [root]
            while stack:
                pid = stack.pop()
                if pid not in ids:
                    ids.add(pid)
                    stack.extend(children[line, pid])
        branches[key] = dict(key=key, label=f"{names.get(line, line)} / {name or slug}",
                             short_label=name or slug, ids=ids,
                             kind=kind, lineage=line, parent=json.dumps([line, "branch", parent]) if parent else None)
    unmatched = people.difference(*members.values())
    for dimension in (lineages, branches):
        dimension["unmatched"] = dict(key="unmatched", label="Unmatched", ids=unmatched,
                                      kind="unmatched", lineage=None)
    return lineages, branches, unlinked


def _participants(con):
    people = defaultdict(set)
    for event, pid in con.execute("SELECT event_id,person_id FROM event_participants"):
        people[event].add(pid)
    for rel, parent, child in con.execute("SELECT id,from_person_id,to_person_id FROM relationships"):
        people[rel].update((parent, child))
    for item, pid in con.execute("SELECT item_id,person_id FROM research_item_persons"):
        people[item].add(pid)
    for log, pid in con.execute("SELECT log_id,person_id FROM search_log_persons WHERE how='id'"):
        people[log].add(pid)
    return people


def _index_findings(rows, people, participants):
    for row in rows:
        entities = row["entity_ids"]
        linked = people.intersection(entities)
        for entity in entities:
            linked.update(participants.get(entity, ()))
        row["person_ids"] = sorted(linked & people)
    return _Rows(rows)


def _ontology(con, project, population):
    manifest = hashlib.sha256()
    has_files = False
    for path, digest in con.execute("SELECT path,sha1 FROM _file_manifest ORDER BY path"):
        manifest.update(json.dumps([path, digest]).encode())
        has_files = True
    check = dict(checked_at=datetime.now(timezone.utc).isoformat(),
                 source_revision=manifest.hexdigest() if has_files else None,
                 rule_version=None, population=None, status="failed")
    try:
        adapters = project.get("adapters") or ("cz", "fr")
        ont = load_ontology(adapters)
        rules = json.dumps([ont.core, ont.adapters], sort_keys=True).encode()
        check["rule_version"] = ont.core["version"] + "/" + hashlib.sha256(rules).hexdigest()
        result = reasoner.run_reasoner(con, ont=ont, write_results=False, only_main_component=False)
    except Exception as error:
        # A broken check must not hide field coverage or expose filesystem paths.
        check["error"] = type(error).__name__
        return check, []
    check["missing"] = sorted(set(adapters) - ont.adapters.keys())
    if not isinstance(result, dict) or any(
            not isinstance(result.get(key), list) or type(result.get(key + "_count")) is not int
            or result[key + "_count"] != len(result[key])
            or any(not isinstance(row, dict) or not isinstance(row.get("rule_id"), str)
                   or not isinstance(row.get("message"), str) or "exception_id" not in row
                   or (row["exception_id"] is not None and not isinstance(row["exception_id"], str))
                   or not isinstance(row.get("entity_ids"), list)
                   or not all(isinstance(v, str) for v in row["entity_ids"]) for row in result[key])
            for key in _BUCKETS):
        check["error"] = "Invalid rule output"
        return check, []
    check.update(status="partial" if check["missing"] else "full", population=population)
    reasons = dict(con.execute("SELECT id,reason FROM exceptions"))
    rows = []
    for bucket in _BUCKETS:
        for finding in result[bucket]:
            rows.append(dict(finding, level="exceptions" if finding["exception_id"] else bucket,
                             exception_reason=reasons.get(finding["exception_id"])))
    return check, rows


def _audit(con, root):
    rows = audit.run_audit(con, root, sections=("graph", "duplicates", "research"))["findings"]
    from .db import _INTERNAL_LOG_KINDS
    for lid, outcome, coverage, kind in con.execute(
            "SELECT id,outcome,coverage_json,kind FROM search_log WHERE outcome IN ('limited','not_found') ORDER BY id"):
        if kind in _INTERNAL_LOG_KINDS:
            continue
        message = "The search was limited."
        if outcome == "not_found":
            try:
                history.validate_coverage({"outcome": outcome, "coverage": json.loads(coverage)})
                continue
            except ValueError as error:
                message = str(error)
        rows.append(dict(category="research", severity="warning", code="incomplete_search",
                         message=message, entity_ids=[lid]))
    return rows


def _profiles(con):
    people = {}
    origin = os.environ.get("GENEALOGY_DESK_FAMILY_ORIGIN", "").rstrip("/")
    configured = re.fullmatch(r"https?://[a-zA-Z0-9.-]+(?::[0-9]+)?", origin)
    hidden = restricted._marks(con)[0] | restricted.living_ids(con) if configured else set()
    for row in con.execute("""
        SELECT c.birth_date, c.death_date, c.has_conflict, c.profile_url, p.id, p.full_name, p.extra_json, p.name_variants_json, c.person_id, c.is_direct_ancestor, c.in_main_component,
               c.is_living, c.all_kekules_json, c.derived_status, c.reader_facts_json,
               c.birth_year, c.birth_precision, c.birth_year_end, b.name AS birth_place, c.birth_place_derived,
               c.death_year, c.death_precision, c.death_year_end, d.name AS death_place, c.death_place_derived
        FROM persons p LEFT JOIN person_computed c ON c.person_id=p.id
        LEFT JOIN places b ON b.id=c.birth_place_id LEFT JOIN places d ON d.id=c.death_place_id
        ORDER BY p.full_name COLLATE NOCASE,p.id
    """):
        person = dict(row)
        if person.pop("person_id") is None:
            raise ValueError("Incomplete person projection")
        path = person.pop("profile_url") or ""
        safe = re.fullmatch(r"(?:/[\w~-][\w.~-]*)+/", path)
        person["family_url"] = origin + path if configured and safe and row["id"] not in hidden else None
        person["kekules"] = json.loads(person.pop("all_kekules_json"))
        variants = json.loads(person.pop("name_variants_json"))
        person["variants"] = [v if isinstance(v, str) else v["name"] for v in variants
                              if isinstance(v, str) or isinstance(v, dict) and v.get("name")]
        person["unnamed"] = json.loads(person.pop("extra_json")).get("unnamed_parents") or {}
        # Use the visibility-checked projection, never the claims in extra_json.
        facts = json.loads(person.pop("reader_facts_json"))
        for key in ("name_status", "birth_outcome"):
            if key in facts:
                person[key] = facts[key]
        person.update(parents={}, disputed={}, sources=[])
        people[row["id"]] = person
    for child, parent, role, status in con.execute("""
        SELECT to_person_id,from_person_id,role,status FROM relationships
        WHERE kind='parent_child' AND role IN ('father','mother') AND status IN ('accepted','disputed')
        ORDER BY id
    """):
        if parent in people and child in people:
            key = "parents" if status == "accepted" else "disputed"
            people[child][key].setdefault(role, []).append(parent)
    for pid, rid, via, role, confidence in con.execute(
            "SELECT person_id,record_id,via,role,confidence FROM person_records ORDER BY person_id,record_id,via,role"):
        if pid in people:
            people[pid]["sources"].append(dict(record_id=rid, via=via, role=role, confidence=confidence))
    return people


def _relatives(con, people):
    proofs = defaultdict(list)
    for rid, confidence in con.execute("""SELECT e.relationship_id, e.confidence
            FROM relationship_evidence e JOIN records r ON r.id=e.record_id"""):
        proofs[rid].append(confidence)
    related = defaultdict(list)
    for rid, kind, a, b, role, status in con.execute(
            "SELECT id,kind,from_person_id,to_person_id,role,status FROM relationships ORDER BY id"):
        if a in people and b in people:
            for pid, other, label in ((a, b, "child" if kind == "parent_child" else kind),
                                      (b, a, role if kind == "parent_child" else kind)):
                related[pid].append(dict(id=other, name=people[other]["full_name"], role=label,
                                         year=people[other]["birth_year"], status=status, confidence=proofs[rid]))
    return related


def _generations(people, ids):
    counts = defaultdict(Counter)
    for pid in ids:
        person = people[pid]
        for k in person["kekules"]:
            if k >= 2:
                counts[k.bit_length() - 1][person["derived_status"]] += 1
    return [dict(gen=gen, possible=2**gen, known=sum(counts[gen].values()),
                 **{status: counts[gen][status] for status in ("doc", "prob", "fam", "mh", "unk")})
            for gen in sorted(counts)]


def _line_ends(con):
    items = {}
    for row in con.execute("""
        SELECT i.id,i.title,i.status,i.reason,i.next_step,p.person_id
        FROM research_item_persons p JOIN research_items i ON i.id=p.item_id
    """):
        items.setdefault(row["id"], dict(row, person_ids=[]))["person_ids"].append(row["person_id"])
    return [dict(end, person_ids=[end["person"]["id"]])
            for end in reports.line_ends_for_items(con, items)["ends"]]


class Analytics:
    """Build once on a consistent sqlite3.Row snapshot. Subsequent requests need no SQL."""

    def __init__(self, con: sqlite3.Connection, root: str):
        row = con.execute("SELECT value FROM _meta WHERE key='project_json'").fetchone()
        project = json.loads(row[0]) if row else {}
        self._events = con.execute("SELECT count(*) FROM events").fetchone()[0]
        self._records = con.execute("SELECT count(*) FROM records").fetchone()[0]
        self._people = _profiles(con)
        self._all = set(self._people)
        self._related = _relatives(con, self._people)
        self._titles = {r["id"]: dict(r) for r in con.execute("""
            SELECT r.id, COALESCE(p.title, r.title) AS title, r.volume_id, r.scan, r.kind, coalesce(p.year,r.year) AS year,
                   coalesce(p.date_iso,r.date_iso) AS date,
                   substr(COALESCE(p.summary, r.summary),1,500) AS summary
            FROM records r LEFT JOIN private_record_texts p ON p.record_id=r.id""")}
        self._search = {pid: " ".join((pid, person["full_name"] or "", person["birth_place"] or "",
                                       person["death_place"] or "")).casefold() for pid, person in self._people.items()}
        self._order = {pid: n for n, pid in enumerate(self._people)}
        self._filled = {field: set() for field in FIELDS}
        connections = {key: dict(key=key, label=label, ids=set()) for key, label in (
            ("direct", "Direct ancestors"), ("main", "Other connected"), ("outside", "Outside main tree"))}
        for pid, person in self._people.items():
            connection = "direct" if person["is_direct_ancestor"] else "main" if person["in_main_component"] else "outside"
            connections[connection]["ids"].add(pid)
            for field in ("birth_year", "birth_place", "death_year", "death_place"):
                if person[field] is not None:
                    self._filled[field].add(pid)
            if len(person["parents"]) == 2:
                self._filled["parents"].add(pid)
            if person["sources"]:
                self._filled["source"].add(pid)
        lines, branches, self._unlinked = _branch_groups(con, project, self._all)
        self._groups = dict(connection=connections, lineage=lines, branch=branches)
        for group in branches.values():
            if group["kind"] != "part":
                for pid in group["ids"]:
                    self._people[pid].setdefault("branches", []).append(group["label"])

        participants = _participants(con)
        self._check, findings = _ontology(con, project, len(self._all))
        self._findings = _index_findings(findings, self._all, participants)
        self._reports = dict(audit=None, weak_links=None, line_ends=None)
        try:
            self._reports["audit"] = _index_findings(_audit(con, root), self._all, participants)
        except (OSError, ValueError, sqlite3.Error):
            # Independent evidence checks can be unavailable even after a complete ontology run.
            pass
        if project.get("root_person_id") in connections["direct"]["ids"]:
            report = reports.weak_links_report(con)
            weak = []
            for link in report["links"] + report["no_evidence"]:
                weak.append(dict(link, person_ids=[link["child"]["id"], link["parent"]["id"]]))
            self._reports["weak_links"] = _Rows(weak)
            self._reports["line_ends"] = _Rows(_line_ends(con))

    def record_ids(self, pid):
        return {s["record_id"] for s in self._people[pid]["sources"] if s["record_id"] in self._titles}

    def record_summary(self, rid):
        return self._titles.get(rid, {"id": rid})

    def tree_facts(self):
        return {pid: (p["birth_year"], p["death_year"], any(pid not in ids for ids in self._filled.values()))
                for pid, p in self._people.items()}

    def branches(self, ids):
        return sorted({name for pid in ids for name in self._people.get(pid, {}).get("branches", [])})

    def names(self, ids):
        return {pid: self._people[pid]["full_name"] or pid for pid in ids if pid in self._people}

    def profile(self, pid, section="", offset=0, limit=12):
        if pid not in self._people:
            raise ValueError("Unknown person")
        person = self._people[pid]
        issues = {key: self.page({pid}, key, "", offset if section == key else 0, limit)
                  for key in ("ontology", "audit", "weak_links", "line_ends")}
        result = dict(person, issues=issues, missing=[k for k in FIELDS if pid not in self._filled[k]])
        for key, rows in (("sources", person["sources"]), ("related", self._related.get(pid, []))):
            start = offset if section == key else 0
            result[key + "_total"] = len(rows)
            result[key] = rows[start:start + limit]
        result["memberships"] = [dict(key=g["key"], label=g["label"], kind=g["kind"])
                                 for g in self._groups["branch"].values() if pid in g["ids"] and g["kind"] != "part"]
        result["sources"] = [dict(row, **self._titles.get(row["record_id"], {})) for row in result["sources"]]
        return result

    def members(self, scope: dict) -> set:
        try:
            sets = [self._groups[by][key]["ids"] for by, key in scope.items()]
        except (KeyError, TypeError) as error:
            raise ValueError("Unknown group") from error
        return self._all.intersection(*sorted(sets, key=len))

    def selection(self, scope):
        """Labels for validated scope keys, even when a group has become empty."""
        return {by: self._groups[by][key]["label"] for by, key in scope.items()}

    def groups(self, scope: dict, by: str) -> list:
        if by not in self._groups:
            raise ValueError("Unknown grouping")
        ids = self.members(scope)
        return [dict(group, ids=selected, parent=group.get("parent")) for group in self._groups[by].values()
                if (selected := group["ids"] & ids)]

    def summary(self, ids) -> dict:
        """Return filled counts. The caller computes shares only for nonempty populations."""
        selected = self._all if ids is None else ids
        scope = None if selected == self._all else selected
        check = dict(self._check)
        flags = None
        if check["population"] is not None:
            findings = self._findings.selected(scope)
            levels = Counter(f["level"] for f in findings)
            rules = Counter((f["rule_id"], f["level"]) for f in findings)
            check.update({level: levels[level] for level in _LEVELS})
            check["rules"] = [dict(rule_id=rule, severity=level, count=count)
                              for (rule, level), count in sorted(rules.items())]
            flags = levels["hard"] + levels["soft"]
            check["affected"] = len({pid for f in findings if f["level"] in ("hard", "soft")
                                     for pid in f["person_ids"] if pid in selected})
        else:
            check.update(dict.fromkeys(_LEVELS))
            check["rules"] = None
        return dict(people=len(selected), events=self._events if scope is None else None,
                    records=self._records if scope is None else None, unlinked=len(selected & self._unlinked),
                    fields={key: len(selected & values) for key, values in self._filled.items()},
                    flags=flags, ontology=check, generations=_generations(self._people, selected),
                    **{key: len(report.selected(scope)) if report else None for key, report in self._reports.items()})

    def page(self, ids, kind: str, value: str, offset: int, limit: int) -> dict:
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
            raise ValueError("Invalid page")
        scope = None if ids == self._all else ids
        if kind in ("people", "missing"):
            selected = self._all if scope is None else scope
            if kind == "people" and value.strip():
                query = value.strip().casefold()
                selected = {pid for pid in selected if query in self._search[pid]}
            if kind == "missing":
                if value not in self._filled:
                    raise ValueError("Unknown field")
                selected = selected - self._filled[value]
            keys = sorted(selected, key=self._order.__getitem__)[offset:offset + limit]
            return dict(total=len(selected), rows=[self._people[pid] for pid in keys])
        if kind == "ontology":
            if self._check["population"] is None:
                return dict(total=None, rows=[])
            rows = self._findings.selected(scope)
            if value == "flags":
                rows = [r for r in rows if r["level"] in ("hard", "soft")]
            elif value and ":" in value:
                level, rule = value.split(":", 1)
                rows = [r for r in rows if r["level"] == level and r["rule_id"] == rule]
            elif value:
                field = "level" if value in _LEVELS else "rule_id"
                rows = [r for r in rows if r[field] == value]
        elif kind in self._reports:
            report = self._reports[kind]
            if report is None:
                return dict(total=None, rows=[])
            rows = report.selected(scope)
        else:
            raise ValueError("Unknown detail")
        return dict(total=len(rows), rows=rows[offset:offset + limit])
