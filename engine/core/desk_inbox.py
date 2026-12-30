"""Join private order metadata to corrected tracker requests without modifying evidence."""
from collections import Counter

from .desk_research import _order


def _matches(search, *values):
    return not search or search.casefold() in " ".join(str(v or "") for v in values).casefold()


def _message(event):
    return str(event.get("text") or event.get("note") or event.get("summary") or "")


def _page(rows, offset, limit):
    return dict(rows=rows[offset:offset + limit], total=len(rows))


class Inbox:
    def __init__(self, state, report, analytics):
        self.state, self.report, self.analytics = state, report, analytics
        self.orders, self.links = state["orders"], state["links"]

    def _people(self, items):
        return {p for q in items for p in self.report.items.get(q, {}).get("person_ids", [])}

    def _thread(self, key):
        row = self.report.letters.get(key)
        if not row:
            return dict(id=key, missing=True)
        last = row["events"][-1] if row["events"] else {}
        labels = self.state["labels"].get(key, [])
        people = sorted(self._people(row["item_ids"]) | set(labels) | set(row.get("person_ids") or []))
        return dict(id=key, title=row.get("title") or row.get("note") or key,
                    source=row.get("source_id"), channel=row.get("channel"), plan=row["plan"],
                    overdue=row["overdue"], sent_date=row.get("sent_date"), date=last.get("date"),
                    preview=(_message(last) or row.get("note") or "")[:180], person_ids=people,
                    labels=labels, order=self.links.get(key), **self.report.mail_info(row))

    def _order(self, key):
        row = self.orders[key]
        return dict(id=key, brief=row["brief"], stage=row["stage"], archived=row["archived"],
                    provider=row["provider"], due=row["due"], quote=row["quote"], currency=row["currency"])

    def related(self, key):
        return [self._order(k) for k, o in self.orders.items() if key in o["questions"]]

    def _threads(self, keys, start, limit):
        return dict(threads=[self._thread(k) for k in keys[start:start + limit]], thread_count=len(keys))

    def profile(self, pid, start, limit):
        keys = [k for k, row in self.report.letters.items()
                if pid in self._people(row["item_ids"]) or pid in self.state["labels"].get(k, [])
                or pid in (row.get("person_ids") or [])]
        return self._threads(keys, start, limit)

    def pick(self, kind, query, offset, limit):
        if kind == "branches":
            rows = [dict(id=g["key"], title=g["label"]) for g in self.analytics.groups({}, "branch")
                    if _matches(query, g["label"])]
            return _page(rows, offset, limit)
        if kind == "people":
            page = self.analytics.page(None, "people", query, offset, limit)
            page["rows"] = [dict(id=p["id"], title=p["full_name"] or p["id"], year=p["birth_year"],
                                branches=p.get("branches", [])) for p in page["rows"]]
            return page
        if kind == "questions":
            page = self.report.page(None, kind, {"search": query}, offset, limit)
            page["rows"] = [dict(id=q["id"], title=q["title"]) for q in page["rows"]]
            return page
        if kind == "threads":
            rows = [self._thread(k) for k in self.report.letters]
            return _page([r for r in rows if _matches(query, r["title"], r["id"], r["recipient"])], offset, limit)
        if kind == "orders":
            return _page([self._order(k) for k, r in self.orders.items() if not r["archived"]
                          and _matches(query, k, r["brief"], r["provider"])], offset, limit)
        raise ValueError("Invalid selector")

    def _questions(self, items):
        return [dict(id=k, title=self.report.items[k]["title"], next_step=self.report.items[k]["next_step"])
                if k in self.report.items else dict(id=k, missing=True) for k in items]

    def letters(self, ids, filters, selected, offset, history, limit):
        rows, counts = [], Counter()
        for key, source in self.report.letters.items():
            row = self._thread(key)
            if ids is not None and ids.isdisjoint(row["person_ids"]):
                continue
            if filters.get("id") and filters["id"] != key:
                continue
            search = filters.get("search", "").strip()
            if search and not _matches(search, key, row["title"], row["recipient"], row["order"],
                                       self.orders.get(row["order"], {}).get("provider"),
                                       *self.analytics.names(row["person_ids"]).values(),
                                       *(_message(e) for e in source["events"])):
                continue
            counts.update(["all", row["plan"]])
            counts["overdue"] += row["overdue"]
            if filters.get("plan") and filters["plan"] != row["plan"]:
                continue
            if not filters.get("overdue") or row["overdue"]:
                rows.append(row)
        rows.sort(key=_order, reverse=True)
        page = _page(rows, offset, limit)
        thread = next((r for r in page["rows"] if r["id"] == selected), next(iter(page["rows"]), None))
        detail = None
        if thread:
            source = self.report.letters[thread["id"]]
            events = list(reversed(source["events"]))
            detail = dict(thread, events=_page(events, history, limit), questions=self._questions(source["item_ids"]),
                          warnings=source["warnings"], blocked_by=source.get("blocked_by"), status=source.get("status"),
                          inherited=sorted(self._people(source["item_ids"])), note=source.get("note"),
                          commission=self._order(thread["order"]) if thread["order"] else None)
        moved = bool(selected and (not thread or selected != thread["id"]))
        return dict(page=page, counts=counts, selected=detail, moved=moved)

    def register(self, filters, selected, offset, limit, start):
        rows, counts = [], Counter()
        stage = filters.get("stage", "active")
        threads = Counter(self.links.values())
        for key, order in self.orders.items():
            items = order["questions"]
            if not _matches(filters.get("search", "").strip(), key, order["provider"], order["brief"],
                            *items, *(q.get("title") for q in self._questions(items))):
                continue
            status = "archived" if order["archived"] else order["stage"]
            active = status not in ("archived", "complete")
            counts[status] += 1
            counts["active"] += active
            if stage == status or (stage == "active" and active):
                rows.append(dict(self._order(key), thread_count=threads[key], question_count=len(items)))
        page = _page(rows, offset, limit)
        key = selected or (rows[offset]["id"] if offset < len(rows) else "")
        detail = None
        if key in self.orders:
            order = self.orders[key]
            linked = [k for k, v in self.links.items() if v == key]
            detail = dict(order, **self._threads(linked, start, limit),
                          items=self._questions(order["questions"]), person_ids=sorted(self._people(order["questions"])))
        return dict(page=page, counts=counts, selected=detail)
