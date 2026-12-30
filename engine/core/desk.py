"""Private dashboard service shared by the local web UI and the agent's CLI."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from ..adapters.common import access, sources
from .db import connect_db, sync_db
from . import research as tracker
from .desk_evidence import Evidence, source as linked_source
from .desk_fs import FamilySearch
from .desk_inbox import Inbox
from .desk_orders import Orders
from .desk_paths import Paths
from .desk_tree import Tree
from .surnames import load_surnames
from .desk_queue import DeskQueue, QueueConflict
from .desk_research import Research, _classify, history_page
from .storage import CanonicalStore, read_json, workspace_lock


def check_access(source):
    """Check policy and current portal ownership. This never acquires a ticket."""
    if source == "local":
        return ""
    try:
        info = access.status(source)[0]
    except (ValueError, OSError):
        return "Unknown archive access"
    archive = sources.source_for(source)
    if archive and archive.ban_message and (
            "://" not in source or not archive.script_paths or not archive.script_paths.match(urlsplit(source).path or "/")):
        return "Archive requires a separate access decision"
    if info["stopped"] or info["queue"]:
        return "Archive stopped or busy"
    if info["policy"] != "scripts_allowed":
        return "Archive requires a separate access decision"
    return ""


def _source_portal(source):
    if source.get("url"):
        return source["url"]
    if source.get("kind") == "local":
        return "local"
    return source["id"] if source["id"] != "local" else ""


def _portal(row, detail):
    for source in detail["sources"]:
        if source["id"] == row["source"]:
            return _source_portal(source)
    return ""


def _research(con, root, queue):
    report = Research(con, root, queue.assessments())
    for key, priority in queue.priorities().items():
        if key in report.items:
            report.items[key]["priority"] = report.detail(key)["priority"] = priority
    decisions = {}
    for key, row in report.items.items():
        if row["status"] != "ai":
            continue
        detail = report.detail(key)
        portal = _portal(row, detail)
        if portal not in decisions:
            decisions[portal] = check_access(portal) if portal else "Unknown source"
        if decisions[portal]:
            for record in (row, detail):
                record.update(status="unknown", access_reason=decisions[portal], instruction="")
    return report


def _task_revision(detail):
    # Replacing an assessment can change the proposed task without changing the research evidence.
    return hashlib.sha256(json.dumps(detail["assessment"], sort_keys=True).encode()).hexdigest()


def _archive_key(report, task):
    item = task["item_id"]
    if item not in report.items:
        return task["source"]
    portal = _portal(task, report.detail(item))
    if portal == "local":
        return None
    archive = sources.source_for(portal)
    return sources.brake_key(archive) if archive else task["source"]


def _checks(report, tasks):
    checks = {}
    claimed = {_archive_key(report, t) for t in tasks if t["status"] == "claimed"} - {None}
    for task in tasks:
        item = task["item_id"]
        row = report.items.get(item)
        if not row:
            continue
        reason = row.get("access_reason")
        if row["status"] != "ai" or task["source"] != row["source"]:
            reason = reason or "Reassess this search"
        elif _archive_key(report, task) in claimed:
            reason = "Source already in use"
        checks[item] = dict(fingerprint=_task_revision(report.detail(item)), eligible=not reason, reason=reason or "")
    return checks


def change(root, db, action, fields):
    """CLI only. Never accept access checks or evidence fingerprints from a client."""
    if not isinstance(fields, dict):
        raise ValueError("Expected a JSON object")
    queue = DeskQueue(root)
    if action == "state":
        return queue.state()
    if action in ("assess", "claim"):
        with workspace_lock(root):
            # Bind eligibility to the exact task list used for the archive ownership check.
            state = queue.state()
            payload = {**fields, "revision": state["revision"]}
            sync_db(root, db_path=db)
            with closing(connect_db(db, read_only=True)) as con:
                research = _research(con, root, queue)
                if action == "assess":
                    item = research.detail(fields.get("item_id"))
                    payload["fingerprint"] = item["fingerprint"]
                    if fields.get("status") == "ai":
                        source = fields.get("source")
                        if not source or not any(s["id"] == source and not s.get("missing")
                                                 for s in item["sources"]):
                            raise ValueError("Choose a linked research source")
                else:
                    payload["checks"] = _checks(research, state["tasks"])
                return queue.change(action, payload)
    return queue.change(action, {"revision": queue.state()["revision"], **fields})


def command(root, db, action, fields, port):
    if not Path(root, "project.json").is_file():
        raise ValueError("Choose an initialized workspace with project.json")
    if os.environ.get("GENEALOGY_ENGINE_DB") and db == os.environ["GENEALOGY_ENGINE_DB"]:
        raise ValueError("Unset GENEALOGY_ENGINE_DB before opening the private workspace")
    if action != "serve":
        result = change(root, db, action, fields)
        if action != "state":
            result.pop("history", None)
        print(json.dumps(result, ensure_ascii=False))
        return
    from .desk_server import server
    key = os.environ.pop("GENEALOGY_DESK_KEY", "")
    if len(key) < 20:
        raise ValueError("Set GENEALOGY_DESK_KEY from 1Password (at least 20 characters)")
    if not 0 <= port <= 65535:
        raise ValueError("Invalid port")
    with closing(Desk(root, db)) as desk, server(desk, key, port) as httpd:
        print("http://127.0.0.1:%d" % httpd.server_port, flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


PAGE = 12
DIMENSIONS = ("connection", "lineage", "branch")
OPERATIONS = ("add", "edit", "move", "remove", "undo", "release")


def _counts(report, ids):
    result = Counter({s: 0 for s in ("ai", "manual", "waiting", "unknown", "exhausted", "answered", "closed")})
    for item in report.items.values():
        if ids is None or not ids.isdisjoint(item["person_ids"]):
            result[item["status"]] += 1
            result.update(report.focus(item))
    result["open"] = result["steps"] + result["plan"]
    for key in ("steps", "plan", "overdue", "conflicts", "stale", "access_reason"):
        result.setdefault(key, 0)
    return result


def _page(rows, offset):
    return dict(total=len(rows), rows=rows[offset:offset + PAGE])


def _strings(params):
    return isinstance(params, dict) and all(isinstance(v, str) for v in params.values())


def _groups(analytics, research, scope, args, offset):
    by = args.get("by", "connection")
    sort = args.get("sort", "people")
    if by not in DIMENSIONS or sort not in ("people", "label", "birth_year", "birth_place", "parents", "source",
                                             "flags", "open", "ai", "steps"):
        raise ValueError("Invalid grouping")
    rows = []
    for group in analytics.groups(scope, by):
        ids = group.pop("ids")
        data = analytics.summary(ids)
        questions = _counts(research, ids)
        row = dict(group, people=len(ids), flags=data["flags"], open=questions["open"], steps=questions["steps"], ai=questions["ai"])
        row.update({name: round(100 * n / len(ids), 1) for name, n in data["fields"].items()})
        rows.append(row)
    rows.sort(key=lambda r: r[sort] if r[sort] is not None else -1, reverse=args.get("desc", True) is True)
    return _page(rows, offset)


class Desk:
    """Replace the whole view after a successful refresh. Keep the prior snapshot on error."""

    def __init__(self, root, db):
        self.root, self.db = root, db
        self.queue = DeskQueue(root)
        self.orders = Orders(self.queue.path)
        self.lock = threading.Lock()
        self.stale = False
        self._refresh()

    def _refresh(self):
        from .desk_analytics import Analytics
        with workspace_lock(self.root):
            sync_db(self.root, db_path=self.db)
            with closing(connect_db(self.db, read_only=True)) as con:
                con.execute("BEGIN")
                project = CanonicalStore(self.root).load_project()
                state = self.queue.state()
                report = _research(con, self.root, self.queue)
                analytics = Analytics(con, self.root)
                fs = FamilySearch(con, self.root)
                branches = analytics.groups({}, "branch")
                paths = Paths(con, project.get("root_person_id"), branches)
                evidence = Evidence(con)
                tree = Tree(con, analytics.tree_facts(), branches, project, load_surnames(self.root))
        self.evidence = evidence
        self.tree = tree
        self.paths = paths
        self.project = project
        self.analytics, self.research, self.fs = analytics, report, fs
        self.as_of = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.seen_revision = state["revision"]
        self.stale = False

    def close(self):
        # The report objects own no open file handles or persistent connections.
        self.analytics = self.research = self.fs = self.tree = None

    def _decide(self, args):
        """Check the displayed evidence against a fresh snapshot before a revisioned write."""
        key = args.get("item_id")
        if self.stale or self.research.detail(key)["fingerprint"] != args.get("fingerprint"):
            return {"error": "conflict"}
        with workspace_lock(self.root):
            sync_db(self.root, db_path=self.db)
            with closing(connect_db(self.db, read_only=True)) as con:
                fresh = _research(con, self.root, self.queue)
            if key not in fresh.items or fresh.detail(key)["fingerprint"] != args["fingerprint"]:
                self.stale = True
                return {"error": "conflict"}
            item = fresh.detail(key)
            status = args.get("status")
            action = status if status in ("priority", "withdraw") else "assess"
            data = {k: args[k] for k in ("revision", "priority", "source", "status", "reason",
                                         "instruction", "references", "reopen") if k in args}
            data.update(item_id=key, actor="Researcher", fingerprint=item["fingerprint"])
            if item["status"] in ("closed", "answered") or "priority" not in data:
                return {"error": "invalidDecision"}
            if action == "assess":
                if (status not in ("ai", "manual", "waiting", "exhausted")
                        or not all(isinstance(data.get(k, ""), str) for k in ("instruction", "reason", "reopen", "source"))
                        or (status != "manual" and not any(s["id"] == data.get("source") and not s.get("missing")
                                                           for s in item["sources"]))
                        or _classify(item, item["sources"], item["letters"], data, False) != status):
                    return {"error": "invalidDecision"}
            try:
                state = self.queue.change(action, data)
            except QueueConflict:
                return {"error": "conflict"}
            except ValueError:
                return {"error": "invalidDecision"}
        # A committed decision must never be reported as a failed write if refresh fails.
        self.stale = True
        try:
            self._refresh()
        except (ValueError, KeyError, TypeError, sqlite3.Error, OSError, RuntimeError):
            pass
        return dict(revision=state["revision"], stale=self.stale)

    def _write(self, op, args):
        payload = {k: args[k] for k in ("revision", "item_id", "instruction", "position", "claim_id", "reason")
                   if k in args}
        if op == "add":
            item = self.research.detail(payload.get("item_id"))
            if item["status"] != "ai" or self.stale:
                raise ValueError("Refresh this assessment")
            payload.update(source=item["source"], title=item["title"], fingerprint=_task_revision(item),
                           references=item["assessment"].get("references", []))
        if op == "release":
            payload["actor"] = "Researcher"
        return self.queue.change(op, payload)

    def __call__(self, args):
        with self.lock:
            return self._dispatch(args)

    def _organize(self, args):
        # A stale assessment snapshot does not invalidate a draft. Check live references here.
        with workspace_lock(self.root):
            view = tracker.status(self.root)
            people = set()
            if args.get("action") in ("labels", "undo"):
                for shard in Path(CanonicalStore(self.root).data_dir, "persons").glob("*.json"):
                    people.update(read_json(str(shard), {}))
            try:
                key = self.orders.change(args.get("order_revision"), args.get("action"), args,
                                         view["items"], view["requests"], people)
            except QueueConflict:
                return {"error": "conflict"}
        return dict(id=key, order_revision=args["order_revision"] + 1)

    def _dispatch(self, args):
        op = args.get("op")
        scope = args.get("scope", {})
        offset = args.get("offset", 0)
        history_offset = args.get("history_offset", 0)
        value = args.get("value", "")
        filters = args.get("filters", {})
        if (not _strings(scope) or not _strings(filters) or not isinstance(value, str)
                or type(history_offset) is not int or not 0 <= history_offset <= 2**31
                or type(offset) is not int or not 0 <= offset <= 2**31 or not isinstance(op, str)):
            raise ValueError("Invalid report parameters")
        if op == "refresh":
            self.stale = True
            try:
                self._refresh()
            except (ValueError, KeyError, TypeError, sqlite3.Error, OSError, RuntimeError):
                return {"error": "refreshFailed"}
            op = "home"
            scope = {}
        state = self.queue.state(history_after=0 if op == "queue" else self.seen_revision)
        if state["revision"] != self.seen_revision:
            for event in state["history"]:
                if event["revision"] <= self.seen_revision:
                    continue
                if event["action"] in ("assess", "withdraw", "result"):
                    self.stale = True
                elif event["action"] == "priority":
                    # Ordering changes do not invalidate evidence or queued work.
                    key = event["item_id"]
                    if key in self.research.items:
                        self.research.items[key]["priority"] = self.research.detail(key)["priority"] = event["priority"]
            self.seen_revision = state["revision"]
        if op == "organize":
            return self._organize(args)
        if op == "decide":
            return self._decide(args)
        if op in OPERATIONS:
            try:
                state = self._write(op, args)
            except QueueConflict:
                return {"error": "conflict"}
            op = "queue"
        ids = self.analytics.members(scope) if scope else None
        tasks = []
        for task in state["tasks"]:
            row = self.research.items.get(task["item_id"])
            if task["status"] != "claimed" and (self.stale or not row or row["status"] != "ai"
                    or task["fingerprint"] != _task_revision(self.research.detail(task["item_id"]))):
                task = dict(task, status="blocked", reason=task.get("reason") or "Reassess this search")
            tasks.append(task)
        out = dict(project=self.project.get("name") or self.project.get("id"), locale=self.project.get("locale"),
                   as_of=self.as_of, stale=self.stale, revision=state["revision"], queued=len(tasks),
                   tasks=tasks[:3], can_undo=state["can_undo"])
        if op == "record":
            with closing(connect_db(self.db, read_only=True)) as con:
                con.execute("BEGIN")
                result = linked_source(con, self.root, value, filters.get("record"), offset)
            if result["record"]:
                rid = result["record"]["id"]
                result["record"]["facts"] = [dict(kind=e["kind"], year=e["year"], place=e["place"],
                                                       date=e["date_iso"] or e["orig_date"], original=e["orig_date"],
                                                       detail=e["occupation"] if e["kind"] == "occupation" else e["detail"])
                                              for e in self.evidence.timeline(value)
                                              if any(r["id"] == rid for r in e["records"])]
            return result
        if op == "event":
            if value not in self.evidence.states or value not in self.tree.names:
                raise ValueError("Unknown person")
            kind = filters.get("event")
            events = [e for e in self.evidence.timeline(value) if e["kind"] == kind]
            return dict(name=self.tree.names[value], states=self.evidence.states[value],
                        events=_page(events, offset),
                        questions=self.research.page({value}, "questions", {"status": "open"}, 0, 4))
        if op == "tree":
            kind = args.get("kind") or "groups"
            if kind == "picker":
                return self.tree.picker(filters, offset)
            if kind == "choices":
                return self.tree.choices(value, filters.get("area"), filters.get("search"), offset)
            out.update(self.tree.report(filters, kind, value, offset, history_offset))
            if out["mode"] == "graph":
                for lead in out["leads"]:
                    lead["evidence"] = [self.analytics.record_summary(rid) for rid in lead["records"]]
                person = self.analytics.profile(value, limit=6)
                out["person"] = {k: person[k] for k in ("id", "full_name", "birth_year", "death_year",
                                                        "missing", "sources", "family_url")}
                out["person"]["display_name"] = self.tree.names[value]
                out["questions"] = self.research.page({value}, "questions", {"status": "open"}, 0, 4)
                out["citation_titles"] = {
                    rid: self.analytics.record_summary(rid).get("title") for row in out["relatives"]["rows"]
                    for rid in row["records"]}
                out["states"] = self.evidence.summary(p["id"] for p in out["graph"]["nodes"])
                out["states"].update(self.evidence.summary([value]))
            elif out["mode"] == "people":
                out["states"] = self.evidence.summary(p["id"] for p in out["page"]["rows"])
            elif out["mode"] == "branches":
                selected = self.tree.select(out["filters"]).keys()
                for row in out["page"]["rows"]:
                    row["coverage"] = self.evidence.coverage(self.tree.branches[row["key"]]["ids"] & selected)
            return out
        if op in ("home", "branches", "letters", "orders", "branchTasks", "person", "questions", "question", "pick"):
            private = self.orders.read()
            inbox = Inbox(private, self.research, self.analytics)
            out.update(order_revision=private["revision"], order_undo=private["can_undo"])
        if op == "pick":
            return inbox.pick(args.get("kind"), value, offset, PAGE)
        if op in ("queue", "branchTasks"):
            out["root"] = self.paths.info(self.paths.root) if self.paths.root else None
        if op in ("home", "branches", "quality", "ontology", "fs", "branchTasks", "questions", "activity", "researchers",
                  "people", "cases"):
            out["selection"] = self.analytics.selection(scope)
            out["population"] = len(self.analytics.members({}))
            out["size"] = len(ids) if ids is not None else out["population"]
        if op in ("home", "branches", "quality", "ontology"):
            out["summary"] = self.analytics.summary(ids)
        if op == "branches":
            out["coverage"] = self.evidence.coverage(ids if ids is not None else self.evidence.states)
        if op in ("home", "branches", "questions"):
            out["questions"] = _counts(self.research, ids)
        if op in ("home", "branches"):
            out["groups"] = _groups(self.analytics, self.research, scope, args, offset)
            mail = inbox.letters(ids, {}, "", 0, 0, 3)
            out["mail"] = dict(mail["counts"], overdue=mail["counts"]["overdue"])
            out["letters"] = mail["page"]
            if op == "home":
                focus = filters.get("focus") or ("steps" if out["questions"]["steps"] else "plan")
                out["focus"] = focus
                out["branches"] = _groups(self.analytics, self.research, scope, {"by": "branch"}, 0)["rows"][:3]
                out["page"] = self.research.page(ids, "questions", {"focus": focus}, offset, 3)
            out["cases"] = self.research.page(ids, "cases", {}, 0, 3)
            out["activity"] = self.research.page(ids, "activity", {}, 0, 3)
            # Keep long reply chains, draft text and case evidence off the overview.
            for key, columns in (("letters", ("id", "source_id", "title", "sent_date", "plan", "overdue")),
                                 ("cases", ("id", "subject"))):
                preview = out[key]
                preview["rows"] = [{k: row.get(k) for k in columns} for row in preview["rows"]]
        if op in ("home", "fs"):
            out["fs"] = self.fs.summary(ids)
        thread_start = history_offset if filters.get("history") == "threads" else 0
        if op == "person":
            out["person"] = self.analytics.profile(value, filters.get("section"), history_offset, PAGE)
            start = history_offset if filters.get("section") == "timeline" else 0
            timeline = self.evidence.timeline(value)
            out.update(timeline=timeline[start:start + PAGE], timeline_total=len(timeline))
            out["connection"] = self.paths.connection(value)
            out["relation"] = self.paths.info(value, connection=out["connection"])
            history = history_page(self.research.logs, value, self.research.volumes,
                                   history_offset if filters.get("section") == "searches" else 0,
                                   PAGE, filters.get("log"))
            linked = self.analytics.record_ids(value)
            out["root_name"] = self.tree.names.get(self.paths.root)
            out["record_count"] = len(linked)
            for entry in history["rows"]:
                entry["references"] = []
                for rid in entry["record_ids"]:
                    ref = dict(self.analytics.record_summary(rid), linked=rid in linked)
                    # Compare only when one event can be identified, including beyond the timeline page.
                    matches = [e for e in timeline if e["kind"] == ref.get("kind")]
                    if len(matches) == 1:
                        event = matches[0]
                        ref["tree"] = dict(date=event["date_iso"] or event["orig_date"] or event["year"],
                                           place=event["place"], records=[r for r in event["records"]
                                                                         if r["id"] in linked])
                    entry["references"].append(ref)
            out["searches"] = history
            out["sync"] = next(iter(self.fs.page({value}, "eligible", 0, 1)["rows"]), None)
            out["page"] = self.research.page({value}, "questions", {}, offset, PAGE)
            out["selection"] = self.analytics.selection(scope)
            out["size"] = len(self.analytics.members(scope))
            out["population"] = len(self.analytics.members({}))
        elif op == "fs":
            out["page"] = self.fs.page(ids, value or "eligible", offset, PAGE)
        elif op in ("quality", "ontology", "people"):
            default = {"quality": "missing", "ontology": "ontology", "people": "people"}[op]
            kind = args.get("kind") or default
            if kind not in ("missing", "people", "ontology", "line_ends", "weak_links", "audit"):
                raise ValueError("Invalid detail report")
            if kind == "people":
                value = filters.get("search", "")
            out["page"] = self.analytics.page(ids, kind, value or ("birth_place" if kind == "missing" else ""),
                                                offset, PAGE)
        elif op == "letters":
            out.update(inbox.letters(ids if args.get("linked") else None, filters, value, offset, history_offset, PAGE))
            if args.get("linked"):
                out.update(selection=self.analytics.selection(scope), size=len(self.analytics.members(scope)),
                           population=len(self.analytics.members({})))
        elif op == "orders":
            out.update(inbox.register(filters, value, offset, PAGE, thread_start))
        elif op == "branchTasks":
            starts = args.get("starts", {})
            if not isinstance(starts, dict) or any(type(n) is not int or n < 0 for n in starts.values()):
                raise ValueError("Invalid branch page")
            listing = self.research.page(ids, "questions", {"status": "open", "search": filters.get("search")},
                                         0, len(self.research.items) + 1)
            out["page"] = self.paths.grouped(listing["rows"], ids, filters, offset, PAGE, starts)
            if value and any(r["id"] == value for g in out["page"]["rows"] for r in g["rows"]):
                out["detail"] = self.research.detail(value)
                out["task"] = next((t for t in tasks if t["item_id"] == value), None)
                out["paths"] = [dict(self.paths.info(pid), steps=self.paths.path(pid))
                                for pid in out["detail"]["person_ids"]]
        elif op in ("questions", "researchers", "cases", "activity"):
            if filters.get("unassigned"):
                filters = dict(filters, unassigned=True)
            out["page"] = self.research.page(ids, op, filters, offset, PAGE)
        elif op == "question":
            out["detail"] = self.research.detail(value)
            out["task"] = next((t for t in tasks if t["item_id"] == value), None)
        elif op == "queue":
            out["page"] = _page(tasks, offset)
            out["page"]["rows"] = [
                dict(t, closest=self.paths.closest(pids), branches=self.analytics.branches(pids))
                for t in out["page"]["rows"]
                for pids in [self.research.items.get(t["item_id"], {}).get("person_ids", [])]]
            out["history"] = _page(list(reversed(state["history"])), history_offset)
        elif op not in ("home", "branches"):
            raise ValueError("Unknown action")
        rows = out.get("page", {}).get("rows", [])
        if op == "home":
            for i, row in enumerate(rows):
                rows[i] = dict(row, branches=self.analytics.branches(row["person_ids"]))
        if op in ("person", "questions") and rows:
            key = args.get("question") or rows[0]["id"]
            linked = (op == "person" and isinstance(key, str) and key in self.research.items
                      and value in self.research.items[key]["person_ids"])
            if not linked and not any(row["id"] == key for row in rows):
                key = rows[0]["id"]
                history_offset = 0
            out["detail"] = self.research.detail(key)
            out["task"] = next((t for t in tasks if t["item_id"] == key), None)
        if op == "person":
            out.update(inbox.profile(value, thread_start, PAGE))
        if op == "cases":
            for i, row in enumerate(rows):
                people = set(row.get("person_ids", []))
                for key in row["item_ids"]:
                    people.update(self.research.items.get(key, {}).get("person_ids", []))
                rows[i] = dict(row, person_ids=sorted(people))
        ids_to_show = {pid for r in rows for pid in r.get("person_ids", [])}
        if out.get("selected"):
            ids_to_show.update(out["selected"]["person_ids"])
        if "detail" in out:
            out["related_orders"] = inbox.related(out["detail"]["id"])
            ids_to_show.update(out["detail"]["person_ids"])
            detail = dict(out["detail"])
            # Preview current restrictions only on the selected question. They are
            # transient and must not become part of the evidence fingerprint.
            detail["sources"] = [
                dict(source, access_reason=check_access(_source_portal(source))) if not source.get("missing")
                else source for source in detail["sources"]
            ]
            field = filters.get("history", "")
            detail["totals"] = {}
            for key in ("events", "logs", "history", "records", "letters", "cases"):
                start = history_offset if field == key else 0
                detail["totals"][key] = len(detail[key])
                detail[key] = detail[key][start:start + PAGE]
            detail["letters"] = [dict({k: v for k, v in r.items() if k != "events"}, **self.research.mail_info(r))
                                 for r in detail["letters"]]
            out["detail"] = detail
        evidence_ids = set(ids_to_show)
        if op == "person":
            evidence_ids.add(value)
        if op in ("people", "quality", "ontology"):
            for row in rows:
                evidence_ids.add(row.get("id"))
                for key in ("person", "child", "parent"):
                    evidence_ids.add((row.get(key) or {}).get("id"))
        if op in ("queue", "branchTasks"):
            tasks = rows if op == "queue" else [task for group in rows for task in group["rows"]]
            evidence_ids.update(task["closest"]["id"] for task in tasks if task.get("closest"))
        out["states"] = self.evidence.summary(evidence_ids)
        out["names"] = self.analytics.names(ids_to_show)
        return out
