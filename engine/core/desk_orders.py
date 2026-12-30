"""Private desk metadata. A change and its one-step inverse share a transaction."""
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import date

from .desk_queue import QueueConflict

STAGES = ("planned", "quoted", "progress", "complete")


def _text(data, key, limit=200, default=""):
    value = data.get(key, default)
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("Invalid text")
    return value.strip()


def _ids(values, known):
    if not isinstance(values, list) or any(not isinstance(v, str) or v not in known for v in values):
        raise ValueError("Unknown reference")
    return sorted(set(values))


def _details(data):
    fields = dict(brief=_text(data, "brief", 1000), provider=_text(data, "provider"),
                  result=_text(data, "result", 10000), due=_text(data, "due", 10),
                  stage=_text(data, "stage", default="planned"), quote=_text(data, "quote", 24),
                  currency=_text(data, "currency", 3, "EUR").upper())
    if not fields["brief"] or fields["stage"] not in STAGES or not re.fullmatch("[A-Z]{3}", fields["currency"]):
        raise ValueError("Invalid order")
    if fields["quote"] and not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,4})?", fields["quote"]):
        raise ValueError("Invalid amount")
    if fields["due"] and date.fromisoformat(fields["due"]).isoformat() != fields["due"]:
        raise ValueError("Invalid deadline")
    return fields


def _read(con):
    revision, undo = con.execute("SELECT revision, undo FROM order_state").fetchone()
    orders = {key: dict(json.loads(data), id=key, questions=[]) for key, data in
              con.execute("SELECT id, data FROM desk_orders ORDER BY rowid DESC")}
    for key, item in con.execute("SELECT order_id, item FROM order_questions ORDER BY item"):
        orders[key]["questions"].append(item)
    labels = defaultdict(list)
    for thread, person in con.execute("SELECT thread, person FROM thread_people ORDER BY person"):
        labels[thread].append(person)
    return dict(revision=revision, can_undo=bool(undo), orders=orders, labels=dict(labels),
                links=dict(con.execute("SELECT thread, order_id FROM order_threads")))


def _apply(con, patch):
    if "thread" in patch:
        thread = patch["thread"]
        if "people" in patch:
            con.execute("DELETE FROM thread_people WHERE thread=?", (thread,))
            con.executemany("INSERT INTO thread_people VALUES (?,?)", [(thread, p) for p in patch["people"]])
        else:
            con.execute("DELETE FROM order_threads WHERE thread=?", (thread,))
            if patch.get("link"):
                con.execute("INSERT INTO order_threads VALUES (?,?)", (thread, patch["link"]))
    if "order" in patch:
        key, order = patch["id"], patch["order"]
        con.execute("DELETE FROM order_questions WHERE order_id=?", (key,))
        if order is None:
            con.execute("DELETE FROM desk_orders WHERE id=?", (key,))
        else:
            fields = {k: v for k, v in order.items() if k not in ("questions", "id")}
            con.execute("INSERT INTO desk_orders VALUES (?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                        (key, json.dumps(fields)))
            con.executemany("INSERT INTO order_questions VALUES (?,?)", [(key, q) for q in order["questions"]])


class Orders:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS order_state (
                  singleton INTEGER PRIMARY KEY, revision INTEGER, undo TEXT);
                INSERT OR IGNORE INTO order_state VALUES (1,0,NULL);
                CREATE TABLE IF NOT EXISTS desk_orders (id TEXT PRIMARY KEY, data TEXT);
                CREATE TABLE IF NOT EXISTS order_questions (order_id TEXT, item TEXT, PRIMARY KEY(order_id,item));
                CREATE TABLE IF NOT EXISTS order_threads (thread TEXT PRIMARY KEY, order_id TEXT);
                CREATE TABLE IF NOT EXISTS thread_people (thread TEXT, person TEXT, PRIMARY KEY(thread,person));
            """)

    def read(self):
        with closing(sqlite3.connect(self.path)) as con:
            con.execute("BEGIN")
            return _read(con)

    def change(self, revision, action, data, questions, threads, people):
        with closing(sqlite3.connect(self.path)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            state = _read(con)
            if type(revision) is not int or revision != state["revision"]:
                raise QueueConflict("Refresh orders")
            if action == "undo" and state["can_undo"]:
                patch = json.loads(con.execute("SELECT undo FROM order_state").fetchone()[0])
                if (any(q not in questions for q in (patch.get("order") or {}).get("questions", []))
                        or any(p not in people for p in patch.get("people", []))
                        or ((patch.get("link") or patch.get("people")) and patch["thread"] not in threads)):
                    raise QueueConflict("Reference no longer available")
                inverse = None
            else:
                patch, inverse = self._patch(state, action, data, questions, threads, people)
            _apply(con, patch)
            con.execute("UPDATE order_state SET revision=revision+1, undo=?",
                        (json.dumps(inverse) if inverse else None,))
            return patch.get("id")

    @staticmethod
    def _patch(state, action, data, questions, threads, people):
        key = _text(data, "id")
        old = state["orders"].get(key)
        if key and not old:
            raise ValueError("Unknown order")
        thread = _text(data, "thread", 1000)
        if thread or action in ("labels", "link"):
            detaching = action == "link" and not key and thread in state["links"]
            if thread not in threads and not detaching:
                raise ValueError("Unknown thread")
            if action == "labels":
                return (dict(thread=thread, people=_ids(data.get("people"), people)),
                        dict(thread=thread, people=state["labels"].get(thread, [])))
            if action == "link" and not (old and old["archived"]):
                return dict(thread=thread, link=key), dict(thread=thread, link=state["links"].get(thread))
            if action != "save" or old or thread in state["links"]:
                raise ValueError("Cannot link thread")
        if action == "save":
            key = key or f"R-{state['revision'] + 1}"
            order = dict(_details(data), archived=bool(old and old["archived"]),
                         questions=_ids(data.get("questions", []), questions))
        elif old and action in ("archive", "restore"):
            order = dict(old, archived=action == "archive")
        elif old and action == "remove" and old["archived"] and key not in state["links"].values():
            order = None
        else:
            raise ValueError("Invalid order change")
        patch, inverse = dict(id=key, order=order), dict(id=key, order=old)
        if thread:
            patch.update(thread=thread, link=key)
            inverse.update(thread=thread, link=None)
        return patch, inverse
