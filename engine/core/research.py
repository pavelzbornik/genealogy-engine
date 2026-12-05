"""Append-only research evidence and its current view."""
import datetime
import os
import re
import uuid

from .db import sync_db
from .storage import CanonicalStore, append_jsonl, read_json, read_jsonl, workspace_lock, write_json_atomic

KINDS = {"zalozeni", "koncept", "odeslani", "odpoved", "konec_zadosti", "pokus",
         "vycerpano_u_zdroje", "uzavreni", "znovuotevreni", "dalsi_krok"}


def _check_public(text, sources):
    if not isinstance(text, str):
        return
    patterns = (r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
                r"(?<!\d)(?:\+\d{3}\s?)?\d{3}[\s-]?\d{3}[\s-]?\d{3}(?!\d)",
                r"\d\s*(?:,\s*[-–]+\s*)?(?:Kč|korun)")
    contacts = [name for source in sources.values() for name in (source.get("contacts") or [])
                if isinstance(name, str) and name.strip()]
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns) or any(
        re.search(r"(?<!\w)" + re.escape(name.strip()) + r"(?!\w)", text, re.IGNORECASE)
        for name in contacts
    ):
        raise ValueError("Sensitive information in public text")


def _check_public_item(item, sources):
    _check_public(item.get("public_title"), sources)
    _check_public((item.get("extra") or {}).get("public_remaining"), sources)
    if item.get("public"):
        for source in (item.get("extra") or {}).get("sources", []):
            _check_public(sources.get(source.get("id"), {}).get("name"), sources)


def latest_events(rows, include_cancelled=False):
    originals = {row["id"]: dict(row) for row in rows if not row.get("corrects")}
    for row in rows:
        target = row.get("corrects")
        if target in originals:
            originals[target] = dict(row["event"], id=target)
    return [event for event in originals.values() if include_cancelled or not event.get("cancel")]


def _registry(path):
    """items/requests/sources as {id: object}. Older `init` wrote these files as lists; read those too."""
    data = read_json(path, {})
    if isinstance(data, list):
        out = {}
        for n, row in enumerate(data, 1):
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
                raise ValueError(f"{os.path.basename(path)}: entry {n} is a row without an id; "
                                 "give it an id or remove it before writing")
            if row["id"] in out:
                raise ValueError(f"{os.path.basename(path)}: id {row['id']} appears twice; merge the two rows first")
            out[row["id"]] = row
        return out
    return data or {}


def _paths(root):
    directory = CanonicalStore(root).research_dir()
    return [os.path.join(directory, name) for name in ("items.json", "events.jsonl", "requests.json", "sources.json")]


def _date(value):
    try:
        if not isinstance(value, str) or datetime.datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d") != value:
            raise ValueError()
    except ValueError:
        raise ValueError("Invalid date: %r" % value)


def _validate(event, items, requests, sources):
    if not event.get("cancel"):
        _check_public(event.get("public_text"), sources)
    for item in items.values():
        _check_public_item(item, sources)
    kind = event.get("kind")
    if kind not in KINDS:
        raise ValueError("Unknown event kind: %s" % kind)
    if event.get("date") is not None:
        _date(event["date"])
    ids = event.get("item_ids")
    if not isinstance(ids, list) or (not ids and kind != "konec_zadosti"):
        raise ValueError("Event requires item_ids")
    for item in ids:
        if item not in items:
            raise ValueError("Unknown item: %s" % item)
    source, request = event.get("source_id"), event.get("request_id")
    if source and source not in sources:
        raise ValueError("Unknown source: %s" % source)
    if kind in ("pokus", "vycerpano_u_zdroje") and not source:
        raise ValueError("Event requires source_id")
    if kind in ("koncept", "odeslani", "odpoved", "konec_zadosti") and request not in requests:
        raise ValueError("Unknown request: %s" % request)
    allowed = requests.get(request, {}).get("item_ids")
    if allowed is not None and any(item not in allowed for item in ids):
        raise ValueError("Item is not part of request: %s" % request)
    if kind == "konec_zadosti" and event.get("result") not in ("vyrizeno", "zamitnuto", "bez_odpovedi", "zruseno"):
        raise ValueError("Invalid request result")
    if kind == "uzavreni" and event.get("reason") not in ("vyreseno", "vyloucena", "vycerpano", "odlozeno"):
        raise ValueError("Invalid closure reason")
    if kind == "dalsi_krok" and not isinstance(event.get("next_step"), str):
        raise ValueError("Event requires next_step")


def _sequence_errors(events):
    closed, sent, errors = set(), set(), set()
    for event in sorted(events, key=lambda e: (e.get("date") is not None, e.get("date") or "", e.get("recorded_at") or "", e["id"])):
        kind, uid = event.get("kind"), event["id"]
        request = event.get("request_id")
        if kind == "odeslani":
            sent.add(request)
        elif kind == "odpoved" and request not in sent:
            errors.add((uid, "answer without a sent request"))
        for item in event.get("item_ids") or []:
            if kind == "uzavreni":
                if item in closed:
                    errors.add((uid, "item already closed: " + item))
                closed.add(item)
            elif kind == "znovuotevreni":
                if item not in closed:
                    errors.add((uid, "item already open: " + item))
                closed.discard(item)
    return errors


def add_item(root, item, db_path=None):
    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip() or not item.get("title"):
        raise ValueError("Item requires id and title")
    items_path, _, _, _ = _paths(root)
    with workspace_lock(root):
        _check_public_item(item, _registry(_paths(root)[3]))
        items = _registry(items_path)
        if item["id"] in items:
            raise ValueError("Item already exists: " + item["id"])
        items[item["id"]] = dict({"status": "k_provereni", "person_ids": [], "public": False, "extra": {}}, **item)
        write_json_atomic(items_path, items)
        sync_db(root, db_path=db_path)
    return items[item["id"]]


def write_event(root, fields, target=None, db_path=None):
    if not isinstance(fields, dict):
        raise ValueError("Expected an event object")
    items_path, events_path, requests_path, sources_path = _paths(root)
    with workspace_lock(root):
        rows = read_jsonl(events_path)
        current = {row["id"]: row for row in latest_events(rows, include_cancelled=True)}
        if target:
            if target not in current:
                raise ValueError("Unknown event: " + target)
            if not fields or any(k in fields for k in ("id", "corrects", "event")):
                raise ValueError("Invalid correction fields")
            event = dict(current[target], **fields)
            if "cancel" not in fields:
                event.pop("cancel", None)
            if "cancel" in fields and (fields["cancel"] is not True or len(fields) != 1):
                raise ValueError("Cancellation cannot include other fields")
        else:
            reserved = set(fields) & {"id", "corrects", "event", "cancel", "recorded_at"}
            if reserved:
                raise ValueError("Reserved event fields: " + ", ".join(sorted(reserved)))
            event = dict(fields)
            event.setdefault("date", datetime.date.today().isoformat())
            event.setdefault("item_ids", [])
            event["id"] = "u-" + uuid.uuid4().hex
            recorded = datetime.datetime.now().replace(microsecond=0)
            for existing in rows:
                previous = existing.get("recorded_at") or (existing.get("event") or {}).get("recorded_at")
                if previous:
                    parsed = datetime.datetime.fromisoformat(previous)
                    if parsed.tzinfo is not None:
                        parsed = parsed.astimezone().replace(tzinfo=None)
                    recorded = max(recorded, parsed + datetime.timedelta(seconds=1))
            event["recorded_at"] = recorded.isoformat()
        _validate(event, _registry(items_path), _registry(requests_path), _registry(sources_path))
        row = {"id": "u-" + uuid.uuid4().hex, "corrects": target, "event": event} if target else event
        errors = _sequence_errors(latest_events(rows + [row])) - _sequence_errors(latest_events(rows))
        if errors:
            raise ValueError("Invalid sequence: " + "; ".join(message for _, message in sorted(errors)))
        append_jsonl(events_path, row)
        try:
            sync_db(root, db_path=db_path)
        except Exception as exc:
            row = dict(row, sync_error=str(exc))
    return row


def status(root, today=None):
    items_path, events_path, requests_path, _ = _paths(root)
    today = today or datetime.date.today().isoformat()
    _date(today)
    items = _registry(items_path)
    requests = _registry(requests_path)
    rows = read_jsonl(events_path)
    events = sorted(latest_events(rows), key=lambda e: (e.get("date") or "", e.get("recorded_at") or "", e["id"]))
    result = {key: dict(item, events=[], sources={
        source["id"]: {"status": "k_provereni", "next_step": source.get("next_step")}
        for source in (item.get("extra") or {}).get("sources", [])
    }) for key, item in items.items()}
    for event in latest_events(rows, include_cancelled=True):
        for item_id in event.get("item_ids") or []:
            if item_id in result:
                result[item_id]["status"] = "k_provereni"
                result[item_id]["reason"] = None
    request_view = {key: dict(value) for key, value in requests.items()}
    source_steps = {(item_id, source_id): source["next_step"] for item_id, item in result.items()
                    for source_id, source in item["sources"].items()}
    sent = {}
    for event in events:
        kind, request = event.get("kind"), event.get("request_id")
        if request in requests:
            if kind == "odeslani":
                sent[request] = event.get("date")
                request_view[request].update(status="odeslano", sent_date=event.get("date"))
            elif kind in ("odpoved", "konec_zadosti"):
                sent.pop(request, None)
                request_view[request]["status"] = "odpoved" if kind == "odpoved" else event.get("result")
            elif kind == "koncept":
                sent.pop(request, None)
                request_view[request]["status"] = "koncept"
        for item_id in event.get("item_ids") or []:
            if item_id not in result:
                continue
            item = result[item_id]
            item["events"].append(event)
            source_id = requests.get(request, {}).get("source_id") if kind in ("koncept", "odeslani", "odpoved", "konec_zadosti") else event.get("source_id")
            source = item["sources"].get(source_id)
            if kind == "uzavreni":
                item.update(status="uzavreno", reason=event.get("reason", items[item_id].get("reason")))
                for source_state in item["sources"].values():
                    if source_state["status"] not in ("vycerpano", "uzavreno"):
                        source_state["status"] = "uzavreno"
            elif kind == "znovuotevreni":
                item.update(status="probiha", reason=None)
            elif item.get("status") != "uzavreno":
                if kind in ("zalozeni", "odeslani", "odpoved", "pokus"):
                    item["status"] = {"zalozeni": "k_provereni", "odeslani": "cekame", "odpoved": "probiha", "pokus": "probiha"}[kind]
                if source_id and kind in ("odeslani", "odpoved", "pokus", "vycerpano_u_zdroje"):
                    source = item["sources"].setdefault(source_id, {"status": "k_provereni", "next_step": source_steps.get((item_id, source_id))})
                    source["status"] = {"odeslani": "cekame", "odpoved": "probiha", "pokus": "probiha", "vycerpano_u_zdroje": "vycerpano"}[kind]
            if kind == "dalsi_krok":
                item["next_step"] = event.get("next_step")
                if source_id:
                    source_steps[(item_id, source_id)] = event.get("next_step")
                    if source:
                        source["next_step"] = event.get("next_step")
    cutoff = datetime.date.fromisoformat(today) - datetime.timedelta(days=30)
    overdue = sorted(key for key, date in sent.items() if date and datetime.date.fromisoformat(date) < cutoff)
    return {"items": result, "requests": request_view, "overdue_requests": overdue}
