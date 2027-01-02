"""Read-only research reports for the private desk."""
import datetime
import hashlib
import json
from collections import defaultdict

from . import cases, reports, research
from .db import _INTERNAL_LOG_KINDS
from .history import validate_coverage
from .storage import read_jsonl
from .vocab import (
    canonical_closure_reason,
    canonical_research_event_kind,
    canonical_research_status,
    is_closed_research_status,
)


def _fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _date(value):
    raw = reports._log_date_key(value)
    try:
        return datetime.date.fromisoformat(raw).isoformat()
    except ValueError:
        return ""


def _order(event):
    return _date(event.get("date")), event.get("recorded_at") or "", event["id"]


def _correspondence(view, events):
    by_request = defaultdict(list)
    for event in events:
        by_request[event.get("request_id")].append(event)
    letters = {}
    for key, request in sorted(view["requests"].items()):
        history = by_request[key]
        linked = set(request.get("item_ids") or [])
        for event in history:
            linked.update(event.get("item_ids") or [])
        warnings = [w for w in view["request_warnings"]
                    if w.startswith(key + " and ") or f" and {key} are both open at " in w]
        letters[key] = dict(request, item_ids=sorted(linked), events=history, warnings=warnings,
                            overdue=key in view["overdue_requests"])
    return letters


def _by_item(entries):
    index = defaultdict(list)
    for entry in entries.values():
        for key in entry["item_ids"]:
            index[key].append(entry)
    return index


def _history(rows, letters):
    """Keep all versions together, even when a correction moved the event."""
    linked = defaultdict(set)
    for row in rows:
        event = row.get("event", row)
        keys = linked[row.get("corrects", row["id"])]
        keys.update(event.get("item_ids") or [])
        keys.update(letters.get(event.get("request_id"), {}).get("item_ids", []))
    result = defaultdict(list)
    for row in rows:
        for key in linked[row.get("corrects", row["id"])]:
            result[key].append(row)
    return result


def _logs(con):
    """Keep candidate name matches separate even on logs with several linked people."""
    links = defaultdict(list)
    for row in con.execute("SELECT log_id, person_id, role, how FROM search_log_persons "
                           "ORDER BY log_id, person_id, role, how"):
        links[row["log_id"]].append(dict(row))
    by_person = defaultdict(dict)
    for row in con.execute("SELECT id, log_date AS date, volume_id, scans, result, record_ids_json, person_ids_json, "
                           "text, outcome, same_attempt, coverage_json, kind FROM search_log"):
        if row["kind"] in _INTERNAL_LOG_KINDS:
            continue
        log = dict(row)
        log["record_ids"] = json.loads(log.pop("record_ids_json"))
        log["coverage"] = json.loads(log.pop("coverage_json"))
        log["links"] = links[log["id"]]
        known = {link["person_id"] for link in log["links"]}
        for pid in sorted(set(json.loads(log.pop("person_ids_json"))) - known):
            log["links"].append(dict(log_id=log["id"], person_id=pid, role="mentioned", how="id"))
        for link in log["links"]:
            by_person[link["person_id"]][log["id"]] = log
    return by_person


def _searches(by_person, people):
    logs = {k: log for pid in people for k, log in by_person[pid].items()}
    result = []
    for log in sorted(logs.values(), key=_order):
        explicit = [link for link in log["links"] if link["person_id"] in people and link["how"] == "id"]
        searched = any(link["role"] == "searched" for link in explicit)
        negative = searched and log["outcome"] == "not_found"
        if negative:
            try:
                validate_coverage(log)
                negative = not any(c.get("gaps") or c.get("access") == "blocked" for c in log["coverage"])
            except ValueError:
                negative = False
        result.append(dict(log, match="confirmed" if explicit else "possible", searched=searched, negative=negative))
    return result


def history_page(logs, pid, volumes, offset, limit, focus=""):
    """Match the selected person independently of other participants in the same log."""
    rows = sorted(_searches(logs, [pid]), key=lambda r: (r["match"] != "confirmed", _order(r)))
    index = next((i for i, row in enumerate(rows) if row["id"] == focus), None)
    if index is not None:
        offset = index // limit * limit
    if offset >= len(rows):
        offset = 0
    warning = next((r["id"] for r in rows if r["searched"] and
                    (not r["coverage"] or r["outcome"] in ("limited", "not_found") and not r["negative"])), None)
    selected = rows[offset:offset + limit]
    for row in selected:
        row["volume"] = volumes.get(row["volume_id"])
        row["multiple"] = len({link["person_id"] for link in row["links"]}) > 1
    return dict(rows=selected, total=len(rows), offset=offset, warning=warning,
                focus=focus if index is not None else "")


def _records(con, pid):
    rows = con.execute(
        "SELECT pr.*, r.volume_id, r.scan, COALESCE(p.title, r.title) AS title, "
        "COALESCE(p.summary, r.summary) AS summary, r.reading_confidence, "
        "r.orig_text, r.translation_text, p.orig_text AS private_orig, p.translation_text AS private_translation, m.marks_json "
        "FROM person_records pr JOIN records r ON r.id=pr.record_id "
        "LEFT JOIN private_record_texts p ON p.record_id=r.id "
        "LEFT JOIN private_record_marks m ON m.record_id=r.id "
        "WHERE pr.person_id=? ORDER BY pr.record_id, pr.via, pr.role", (pid,))
    records = [dict(row) for row in rows]
    for record in records:
        # A corrected transcription or mark is new evidence. The desk doesn't show them, so their fingerprint is enough.
        record["reading"] = _fingerprint([record.pop(key) for key in (
            "orig_text", "translation_text", "private_orig", "private_translation", "marks_json")])
    return records


def _cases(con, root, items):
    """Link case files through their attachments. A shared record says nothing about kinship."""
    result = {}
    for key in cases.list_cases(root):
        case = cases.show_case(root, key)
        attachments = list(case["anchors"])
        for candidate in case["candidates"].values():
            attachments.extend(candidate.get("records") or [])
        records = {a["record_id"] for a in attachments}
        people = {row[0] for rid in records for row in con.execute(
            "SELECT person_id FROM person_records WHERE record_id=?", (rid,))}
        linked = []
        for item_id, item in items.items():
            if (people.intersection(item.get("person_ids") or []) or records.intersection(research._item_sources(item))
                    or key in (item.get("case_ids") or []) or item.get("case_id") == key):
                linked.append(item_id)
        result[key] = dict(case, person_ids=sorted(people), item_ids=sorted(linked))
    return result


def _source(con, registry, key):
    if key in registry:
        return registry[key]
    row = con.execute("SELECT * FROM volumes WHERE id=?", (key,)).fetchone()
    private = None
    if row is None:
        row = con.execute("SELECT * FROM records WHERE id=?", (key,)).fetchone()
        private = con.execute("SELECT * FROM private_record_texts WHERE record_id=?", (key,)).fetchone()
    if row is None:
        return {"id": key, "name": key, "missing": True}
    return {"id": key, "name": (private and private["title"]) or row["title"] or key,
            "url": row["url"], "revision": _fingerprint([dict(row), private and dict(private)])}


def _sources(con, registry, item, letters):
    keys = dict.fromkeys(research._item_sources(item))
    keys.update(item["sources"])
    keys.update({letter["source_id"]: None for letter in letters if letter.get("source_id")})
    return [dict(_source(con, registry, key), **item["sources"].get(key, {})) for key in keys]


def _current(assessment, key, fingerprint):
    if not assessment or assessment.get("item_id") != key or assessment.get("fingerprint") != fingerprint:
        return False
    try:
        datetime.date.fromisoformat(assessment.get("date") or "")
    except (TypeError, ValueError):
        return False
    return True


def _classify(item, sources, letters, assessment, stale):
    if is_closed_research_status(item.get("status")):
        return "answered" if canonical_closure_reason(item.get("reason")) == "vyreseno" else "closed"
    if stale:
        return "unknown"
    sent = {letter["source_id"] for letter in letters
            if letter["plan"] == "sent" and letter.get("sent_date") and letter.get("source_id")}
    if assessment is None:
        # A recorded send can stand on its own only when no other route is visible.
        if (sent and not item.get("source_errors") and not item.get("next_step")
                and all(s["id"] in sent and not s.get("missing") and not s.get("next_step") for s in sources)
                and all(letter["plan"] in ("sent", "closed") for letter in letters)):
            return "waiting"
        return "unknown"
    status = assessment.get("status")
    source = (assessment.get("source") or "").strip()
    linked = next((s for s in sources if s["id"] == source and not s.get("missing")), None)
    if (status == "ai" and linked and source not in sent and (assessment.get("instruction") or "").strip()
            and canonical_research_status(linked.get("status")) not in ("vycerpano", "uzavreno", "cekame")):
        return "ai"
    if status == "waiting" and linked and source in sent:
        return "waiting"
    if (assessment.get("reason") or "").strip():
        if status == "manual":
            return "manual"
        if (status == "exhausted" and not sent and linked and assessment.get("references")
                and (assessment.get("reopen") or "").strip() and not item.get("source_errors")
                and all(letter["plan"] in ("closed", "replied") for letter in letters)
                and not any(s.get("missing") for s in sources)):
            return "exhausted"
    return "unknown"


def _latest(events, logs, assessment):
    updates = []
    seen = set()
    for event in events:
        kind = canonical_research_event_kind(event["kind"])
        if kind == "uzavreni":
            kind = {"vyreseno": "answered", "vyloucena": "excluded"}.get(canonical_closure_reason(event.get("reason")), kind)
        if kind == "pokus":
            kind = "partial" if event.get("source_id") in seen else "new_source"
        seen.add(event.get("source_id"))
        updates.append(dict(event, kind=kind))
    for log in logs:
        if log["searched"]:
            kind = "partial" if log["outcome"] == "limited" or (
                log["outcome"] == "not_found" and not log["negative"]) else log["outcome"]
            updates.append(dict(id=log["id"], date=log["date"], kind=kind, text=log["text"]))
    if assessment:
        updates.append(dict(id=assessment["item_id"], kind="assessment", date=assessment["date"],
                            actor=assessment.get("actor"), text=assessment.get("reason")))
    dated = sorted((u for u in updates if _date(u.get("date"))), key=_order, reverse=True)
    return (dated[0] if dated else None), next((u["actor"] for u in dated if u.get("actor")), "Unknown")


def _researchers(rows):
    groups = {}
    for row in rows:
        actor = row["actor"]
        group = groups.setdefault(actor, {"actor": actor, "count": 0, "date": None})
        group["count"] += 1
        if _date(row["date"]) > _date(group["date"]):
            group["date"] = row["date"]
    return list(groups.values())


class Research:
    """Materialize corrected tracker state and SQLite evidence once per snapshot."""

    def __init__(self, con, root, assessments):
        view = research.status(root)
        _, path, _, source_path = research._paths(root)
        registry = research._registry(source_path)
        history = read_jsonl(path)
        events = sorted(research.latest_events(history), key=_order)
        self.letters = _correspondence(view, events)
        self.recipients = {key: value.get("name") for key, value in registry.items()}
        self.cases = _cases(con, root, view["items"])
        letters_by_item = _by_item(self.letters)
        cases_by_item = _by_item(self.cases)
        revisions = _history(history, self.letters)
        self.logs = logs = _logs(con)
        self.volumes = {k: dict(title=t, archive=a) for k, t, a in con.execute("SELECT id,title,archive FROM volumes")}
        names = dict(con.execute("SELECT id, full_name FROM persons"))
        person_ids = {pid for item in view["items"].values() for pid in item.get("person_ids") or []}
        records = {pid: _records(con, pid) for pid in person_ids}
        conflicts = {r[0] for r in con.execute("SELECT person_id FROM person_computed WHERE has_conflict=1")}
        self.items = {}
        self._details = {}
        self._search = {}
        for key, item in sorted(view["items"].items()):
            people = sorted(set(item.get("person_ids") or []))
            letters = letters_by_item[key]
            related = cases_by_item[key]
            sources = _sources(con, registry, item, letters)
            searches = _searches(logs, people)
            # Include replies to a shared letter even when the reply names just one question.
            current = {e["id"]: e for e in item["events"]}
            current.update((e["id"], e) for letter in letters for e in letter["events"])
            evidence = dict(sources=sources, events=sorted(current.values(), key=_order), history=revisions[key],
                            people=[{"id": pid, "name": names.get(pid) or pid} for pid in people],
                            records=[record for pid in people for record in records[pid]],
                            logs=searches, letters=letters, cases=related, source_errors=item.get("source_errors", []))
            stable_letters = [{k: v for k, v in letter.items() if k not in ("overdue", "warnings")}
                              for letter in letters]
            fingerprint = _fingerprint([item, dict(evidence, letters=stable_letters)])
            assessment = assessments.get(key)
            valid = assessment if _current(assessment, key, fingerprint) else None
            stale = assessment is not None and valid is None
            status = _classify(item, sources, letters, assessment, stale)
            activity, actor = _latest(evidence["events"], searches, valid)
            attempts = {log["same_attempt"] or log["id"] for log in searches
                        if log["searched"] and log["outcome"] in ("limited", "not_found")}
            sent = sorted(letter["sent_date"] for letter in letters
                          if letter["plan"] == "sent" and letter.get("sent_date"))
            due = (datetime.date.fromisoformat(sent[0]) + datetime.timedelta(days=30)).isoformat() if sent else None
            row = dict(next_step=(item.get("next_step") or "").strip(), due=due,
                       overdue=any(letter["overdue"] for letter in letters),
                       plans=sorted({letter["plan"] for letter in letters}),
                       conflicts=bool(conflicts.intersection(people)), priority="", id=key, title=item.get("title") or key, person_ids=people, status=status,
                       engine_status=item.get("status") or "", reason=item.get("reason"), fingerprint=fingerprint,
                       source=(valid or {}).get("source") or "",
                       instruction=valid["instruction"] if status == "ai" else "",
                       actor=actor, date=(activity or {}).get("date"),
                       case_ids=[case["id"] for case in related], stale=stale)
            self.items[key] = row
            self._details[key] = dict(row, **evidence, assessment=assessment,
                                      activity=activity, stalled=len(attempts) >= 2)
            self._search[key] = " ".join([key, row["title"], row["actor"], item.get("next_step") or "",
                                          *(names.get(pid, pid) for pid in people),
                                          *(s.get("name") or s["id"] for s in sources)]).casefold()

    def mail_info(self, row):
        date = row.get("sent_date") if row["plan"] == "sent" else None
        due = (datetime.date.fromisoformat(date) + datetime.timedelta(days=30)).isoformat() if date else None
        return dict(recipient=row.get("recipient") or self.recipients.get(row.get("source_id")), due=due)

    @staticmethod
    def focus(row):
        if row["status"] in ("answered", "closed"):
            return ()
        return ("steps" if row["next_step"] else "plan", *(
            k for k in ("overdue", "conflicts", "stale", "access_reason") if row.get(k)))

    def detail(self, item_id):
        if not isinstance(item_id, str) or item_id not in self.items:
            raise ValueError("Unknown question")
        return self._details[item_id]

    def page(self, ids, kind, filters, offset, limit):
        if offset < 0 or limit < 1:
            raise ValueError("Invalid page")
        selected = {k for k, r in self.items.items() if ids is None or not ids.isdisjoint(r["person_ids"])}
        if kind == "letters":
            rows = [r for r in self.letters.values() if (ids is None or selected.intersection(r["item_ids"]))
                    and (not filters.get("id") or r["id"] == filters["id"])
                    and (not filters.get("overdue") or r["overdue"])
                    and (not filters.get("plan") or r["plan"] == filters["plan"])]
        elif kind == "cases":
            rows = [r for r in self.cases.values()
                    if (ids is None or selected.intersection(r["item_ids"]) or not ids.isdisjoint(r["person_ids"]))
                    and (not filters.get("case_id") or r["id"] == filters["case_id"])]
        elif kind in ("questions", "activity", "researchers"):
            status = filters.get("status")
            search = (filters.get("search") or "").strip().casefold()
            rows = [r for key, r in self.items.items() if key in selected
                    and (not status or r["status"] == status or
                         (status == "open" and r["status"] not in ("answered", "closed")))
                    and (not filters.get("focus") or filters["focus"] in self.focus(r))
                    and (not filters.get("reason") or canonical_closure_reason(filters["reason"]) == canonical_closure_reason(r["reason"]))
                    and (not filters.get("actor") or filters["actor"] == r["actor"])
                    and (not filters.get("case_id") or filters["case_id"] in r["case_ids"])
                    and (not filters.get("unassigned") or not r["person_ids"])
                    and search in self._search[key]]
            if kind == "researchers":
                rows = _researchers(rows)
            elif kind == "activity":
                rows = [dict(r, activity=self._details[r["id"]]["activity"]) for r in rows if r["date"]]
                rows.sort(key=_order, reverse=True)
            else:
                ranks = {"high": 0, "normal": 1, "": 1, "low": 2}
                rows.sort(key=lambda r: _date(r["date"]), reverse=True)
                rows.sort(key=lambda r: (ranks[r["priority"]], r["due"] if r["overdue"] else "9999"))
        else:
            raise ValueError("Unknown research view")
        return {"total": len(rows), "rows": rows[offset:offset + limit]}
