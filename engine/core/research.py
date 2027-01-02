"""Append-only research evidence and its current view."""
import datetime
import json
import os
import re
import uuid

from .db import is_post_sync_deferred, sync_db
from .mailto import parse_addresses
from .storage import CanonicalStore, append_jsonl, read_json, read_jsonl, workspace_lock, write_json_atomic
from .vocab import (
    CANONICAL_CLOSURE_REASONS,
    CANONICAL_REQUEST_RESULTS,
    RESEARCH_EVENT_KINDS,
    canonical_closure_reason,
    canonical_request_result,
    canonical_request_status,
    canonical_research_event_kind,
    canonical_research_status,
    is_closed_research_status,
)

KINDS = set(RESEARCH_EVENT_KINDS)


def _check_public(text, sources, field="public text", *, new_contacts=None):
    if not isinstance(text, str):
        return
    patterns = (r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
                r"(?<!\d)(?:\+\d{3}\s?)?\d{3}[\s-]?\d{3}[\s-]?\d{3}(?!\d)",
                r"\d\s*(?:,\s*[-–]+\s*)?(?:Kč|korun)")
    contacts = new_contacts or [name for source in sources.values() for name in (source.get("contacts") or [])
                if isinstance(name, str) and name.strip()]
    if (new_contacts is None and any(re.search(p, text, re.IGNORECASE) for p in patterns)) or any(
        re.search(r"(?<!\w)" + re.escape(name.strip()) + r"(?!\w)", text, re.IGNORECASE)
        for name in contacts
    ):
        raise ValueError(f"Sensitive information in {field}")


def _source_links(item):
    """The usable `extra.sources` entries. Older items can hold plain strings or other malformed entries."""
    extra = item.get("extra")
    links = extra.get("sources") if isinstance(extra, dict) else None
    return [link for link in links if isinstance(link, dict) and _strings([link.get("id")])] \
        if isinstance(links, list) else []


def source_errors(item):
    """What is wrong with the shape of an item's `extra.sources`, one message per bad entry."""
    extra = item.get("extra")
    links = extra.get("sources") if isinstance(extra, dict) else None
    if links is None:
        return []
    if not isinstance(links, list):
        return ['extra.sources must be a list of objects like {"id": "S1"}']
    return [f'extra.sources[{n}] must be an object with an id, like {{"id": "S1"}}, not '
            + json.dumps(link, ensure_ascii=False)
            for n, link in enumerate(links) if not isinstance(link, dict) or not _strings([link.get("id")])]


def source_findings(root):
    """`check` findings for stored items whose sources are malformed. Soft, so existing data does not fail."""
    try:
        found = [([key], f"Research item {key}: " + "; ".join(errors))
                 for key, item in _registry(_paths(root)[0]).items() for errors in [source_errors(item)] if errors]
    except ValueError as exc:
        found = [([], f"Research item sources not checked: {exc}")]
    return [{"severity": "soft", "rule_id": "research_source_shape", "entity_ids": ids, "message": message,
             "explanation_chain": []} for ids, message in found]


def _item_sources(item):
    yield from item.get("source_ids") or []
    if item.get("source_id"):
        yield item["source_id"]
    for link in _source_links(item):
        yield link["id"]


def _check_public_item(item, sources, *, extended=True, new_contacts=None):
    def check(field, value):
        _check_public(value, sources, f"item {item['id']} {field}", new_contacts=new_contacts)

    extra = item.get("extra") or {}
    check("public_title", item.get("public_title"))
    check("extra.public_remaining", extra.get("public_remaining"))
    if not item.get("public"):
        return
    for key in _item_sources(item):
        source = sources.get(key, {})
        check(f"source {key} name", source.get("name"))
        if extended:
            check(f"source {key} kind", source.get("kind"))
    if extended:
        if not item.get("public_title"):
            check("title", item.get("title"))
        check("reason", item.get("reason"))
        for link in _source_links(item):
            check("extra.sources.status", link.get("status") or link.get("stav"))
        for step in extra.get("public_steps") or []:
            check("extra.public_steps.text", step.get("text"))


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
    if not isinstance(data, dict):
        raise ValueError(f"{os.path.basename(path)}: expected a registry")
    for key, row in data.items():
        if not isinstance(row, dict) or row.get("id", key) != key:
            raise ValueError(f"{os.path.basename(path)}: expected matching IDs for {key}")
        row.setdefault("id", key)
    return data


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
        _check_public_item(item, sources, extended=False)
    kind = event.get("kind")
    if kind not in KINDS:
        raise ValueError("Unknown event kind: %s" % kind)
    ckind = canonical_research_event_kind(kind)
    if event.get("date") is not None:
        _date(event["date"])
    ids = event.get("item_ids")
    if not isinstance(ids, list) or (not ids and ckind != "konec_zadosti"):
        raise ValueError("Event requires item_ids")
    for item in ids:
        if item not in items:
            raise ValueError("Unknown item: %s" % item)
    source, request = event.get("source_id"), event.get("request_id")
    if source and source not in sources:
        raise ValueError("Unknown source: %s" % source)
    if ckind in ("pokus", "vycerpano_u_zdroje") and not source:
        raise ValueError("Event requires source_id")
    if ckind in ("koncept", "odeslani", "odpoved", "konec_zadosti") and request not in requests:
        raise ValueError("Unknown request: %s" % request)
    allowed = requests.get(request, {}).get("item_ids")
    if allowed is not None and any(item not in allowed for item in ids):
        raise ValueError("Item is not part of request: %s" % request)
    if ckind == "konec_zadosti" and canonical_request_result(event.get("result")) not in CANONICAL_REQUEST_RESULTS:
        raise ValueError("Invalid request result")
    if ckind == "uzavreni" and canonical_closure_reason(event.get("reason")) not in CANONICAL_CLOSURE_REASONS:
        raise ValueError("Invalid closure reason")
    if ckind == "dalsi_krok" and not isinstance(event.get("next_step"), str):
        raise ValueError("Event requires next_step")


def _sequence_errors(events):
    closed, sent, errors = set(), set(), set()
    for event in sorted(events, key=lambda e: (e.get("date") is not None, e.get("date") or "", e.get("recorded_at") or "", e["id"])):
        ckind, uid = canonical_research_event_kind(event.get("kind")), event["id"]
        request = event.get("request_id")
        if ckind == "odeslani":
            sent.add(request)
        elif ckind == "odpoved" and request not in sent:
            errors.add((uid, "answer without a sent request"))
        for item in event.get("item_ids") or []:
            if ckind == "uzavreni":
                if item in closed:
                    errors.add((uid, "item already closed: " + item))
                closed.add(item)
            elif ckind == "znovuotevreni":
                if item not in closed:
                    errors.add((uid, "item already open: " + item))
                closed.discard(item)
    return errors


def add_item(root, item, db_path=None):
    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip() or not item.get("title"):
        raise ValueError("Item requires id and title")
    items_path, _, _, sources_path = _paths(root)
    with workspace_lock(root):
        sources = _registry(sources_path)
        _check_item_sources(root, item, sources)
        _check_public_item(item, sources)
        items = _registry(items_path)
        if item["id"] in items:
            raise ValueError("Item already exists: " + item["id"])
        # The stored status is only the default before the first event; replay_events derives the current one.
        items[item["id"]] = dict({"status": "k_provereni", "person_ids": [], "public": False, "extra": {}}, **item)
        write_json_atomic(items_path, items)
        if not is_post_sync_deferred():
            sync_db(root, db_path=db_path)
    return items[item["id"]]


def inspect_research(root, group, key=None):
    with workspace_lock(root):
        entries = status(root)["items"] if group == "item" else _registry(_paths(root)[3])
        if key is None:
            return entries
        if key not in entries:
            raise ValueError(f"Unknown {group}: {key}")
        return entries[key]


def _blockers(group, key, items, requests, rows):
    if group == "source":
        for uid, item in items.items():
            if key in _item_sources(item):
                yield "items.json: " + uid

    def refers(entry):
        if group == "item":
            return key in (entry.get("item_ids") or [])
        return entry.get("source_id") == key

    for uid, request in requests.items():
        if refers(request):
            yield "requests.json: " + uid
    # Retain links in the original and every correction, even after cancellation.
    for row in rows:
        if refers(row["event"] if row.get("corrects") else row):
            yield "events.jsonl: " + row["id"]


def _patch(entry, fields):
    result = dict(entry)
    for key, value in fields.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict):
            previous = result.get(key)
            if previous is not None and not isinstance(previous, dict):
                raise ValueError(f"Cannot merge object into {key}")
            result[key] = _patch(previous or {}, value)
        else:
            result[key] = value
    return result


def _strings(values):
    return isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values)


def _check_item_sources(root, item, sources, *, old=None, new_links=True):
    """A lead may name research sources, records and volumes. Ids already stored in `old` are not looked up again."""
    extra = {} if item.get("extra") is None else item["extra"]
    if not isinstance(extra, dict):
        raise ValueError("Expected an object for extra")
    errors = source_errors(item)
    if errors:
        raise ValueError(f"Item {item['id']}: " + "; ".join(errors))
    links, ids = ([] if value is None else value for value in (extra.get("sources"), item.get("source_ids")))
    if not _strings(ids):
        raise ValueError("Expected a list of sources")
    if not isinstance(item.get("source_id") or "", str):
        raise ValueError("Expected text for source_id")
    for link in links:
        if new_links and (set(link) - {"id", "next_step", "status", "stav"} or any(
                v is not None and not isinstance(v, str) for v in link.values())):
            raise ValueError("Invalid source fields")
    unknown = [uid for uid in _item_sources(item) if uid not in sources]
    if unknown and old:
        stored = set(_item_sources(old))
        unknown = [uid for uid in unknown if uid not in stored]
    if unknown:
        store = CanonicalStore(root)
        known = set(read_json(store.volumes_path(), {}))
        for _, path, kind in store.iter_canonical_files():
            if kind == "records":
                known.update(read_json(path, {}))
        for uid in unknown:
            if uid not in known:
                raise ValueError(f"Unknown research source: {uid} (expected a research source, record or volume id)")


def _validate_patch(root, group, entry, fields, sources, old):
    if group == "source":
        text = {"name", "kind", "url"}
        allowed = text | {"contacts", "internal"}
        if not _strings(entry.get("contacts", [])) or not isinstance(entry.get("internal", {}), dict):
            raise ValueError("Expected a contacts list and an internal object")
    else:
        text = {"title", "public_title", "reason", "next_step"}
        allowed = text | {"person_ids", "public", "source_ids", "extra"}
        if not isinstance(entry.get("public", False), bool):
            raise ValueError("Expected a boolean for public")
        extra = entry.get("extra", {})
        patch = fields.get("extra", {})
        if not isinstance(extra, dict) or not isinstance(patch, dict) or set(patch) - {"sources", "public_remaining"}:
            raise ValueError("Expected extra.sources or extra.public_remaining")
        if extra.get("public_remaining") is not None and not isinstance(extra["public_remaining"], str):
            raise ValueError("Expected text for public_remaining")
        _check_item_sources(root, entry, sources, old=old, new_links="sources" in patch)
        if "person_ids" in fields:
            people = entry.get("person_ids", [])
            store = CanonicalStore(root)
            if not _strings(people) or any(pid not in read_json(store.person_shard_path(pid), {}) for pid in people):
                raise ValueError("Unknown person in person_ids")
    if set(fields) - allowed:
        raise ValueError(f"Unknown {group} fields: " + ", ".join(sorted(set(fields) - allowed)))
    required = "title" if group == "item" else "name"
    if not isinstance(entry.get(required), str) or not entry[required].strip():
        raise ValueError(f"Expected a nonempty {required}")
    for name in text:
        if entry.get(name) is not None and not isinstance(entry[name], str):
            raise ValueError(f"Expected text for {name}")


def _check_source_edit(key, old, sources, items, events_path, changed):
    source = sources[key]
    # Check a renamed source against contacts removed by the same patch too.
    if any(item.get("public") and key in _item_sources(item) for item in items.values()):
        contacts = (old.get("contacts") or []) + source.get("contacts", [])
        checked = {**sources, key: dict(source, contacts=contacts)}
        for field in {"name", "kind"}.intersection(changed):
            _check_public(source.get(field), checked, f"source {key} {field}")

    # Only newly added contacts can make unrelated public text unsafe.
    added = set(source.get("contacts", [])) - set(old.get("contacts") or [])
    if added:
        for item in items.values():
            _check_public_item(item, sources, new_contacts=added)
        for event in latest_events(read_jsonl(events_path)):
            _check_public(event.get("public_text"), sources, f"event {event['id']} public_text", new_contacts=added)


def edit_research(root, group, key, fields=None, *, remove=False, dry_run=False, db_path=None):
    items_path, events_path, requests_path, sources_path = _paths(root)
    with workspace_lock(root):
        items, sources = _registry(items_path), _registry(sources_path)
        path, entries = (items_path, items) if group == "item" else (sources_path, sources)
        if not key.strip() or (key not in entries and (remove or group == "item")):
            raise ValueError(f"Unknown {group}: {key}")
        result = {"id": key, "files": [os.path.relpath(path, root)], "dry_run": dry_run}
        if remove:
            blockers = list(_blockers(group, key, items, _registry(requests_path), read_jsonl(events_path)))
            result["blockers"] = blockers
            if blockers and not dry_run:
                raise ValueError(f"Cannot remove {group} {key}: " + ", ".join(blockers))
            del entries[key]
        else:
            if not isinstance(fields, dict) or not fields:
                raise ValueError("Expected a nonempty JSON object")
            old = entries.get(key, {"id": key})
            updated = _patch(old, fields)
            _validate_patch(root, group, updated, fields, sources, old)
            entries[key] = updated
            changed = sorted(k for k in fields if old.get(k) != updated.get(k) or (k in old) != (k in updated))
            result["changed"] = changed
            if group == "source":
                _check_source_edit(key, old, sources, items, events_path, changed)
            else:
                _check_public_item(updated, sources)
                if updated.get("public"):
                    for event in latest_events(read_jsonl(events_path)):
                        if key in (event.get("item_ids") or []):
                            _check_public(event.get("public_text"), sources, f"event {event['id']} public_text")
        if not dry_run:
            write_json_atomic(path, entries)
            if not is_post_sync_deferred():
                sync_db(root, db_path=db_path)
        return result


def change_item_status(root, item_id, action, *, dry_run=False, db_path=None):
    fields = {"archive": {"kind": "uzavreni", "reason": "odlozeno"}, "reopen": {"kind": "znovuotevreni"}}
    return write_event(root, dict(fields[action], item_ids=[item_id]), dry_run=dry_run, db_path=db_path)


def write_event(root, fields, target=None, db_path=None, *, dry_run=False):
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
        if dry_run:
            return {"item_ids": event["item_ids"], "kind": event["kind"], "dry_run": True,
                    "files": [os.path.relpath(events_path, root)]}
        append_jsonl(events_path, row)
        if not is_post_sync_deferred():
            try:
                sync_db(root, db_path=db_path)
            except Exception as exc:
                row = dict(row, sync_error=str(exc))
    return row


def replay_events(items, requests, rows):
    """Return CLI state and the items whose registry defaults the log supersedes."""
    affected = set()
    events = sorted(latest_events(rows), key=lambda e: (e.get("date") or "", e.get("recorded_at") or "", e["id"]))
    result = {key: dict(item, events=[], sources={
        source["id"]: {"status": "k_provereni", "next_step": source.get("next_step")}
        for source in _source_links(item)
    }) for key, item in items.items()}
    for event in latest_events(rows, include_cancelled=True):
        for item_id in event.get("item_ids") or []:
            if item_id in result:
                affected.add(item_id)
                result[item_id]["status"] = "k_provereni"
                result[item_id]["reason"] = None
    request_view = {key: dict(value) for key, value in requests.items()}
    source_steps = {(item_id, source_id): source["next_step"] for item_id, item in result.items()
                    for source_id, source in item["sources"].items()}
    sent = {}
    for event in events:
        ckind, request = canonical_research_event_kind(event.get("kind")), event.get("request_id")
        if request in requests:
            if ckind == "odeslani":
                sent[request] = event.get("date")
                request_view[request].update(status="odeslano", sent_date=event.get("date"))
            elif ckind in ("odpoved", "konec_zadosti"):
                sent.pop(request, None)
                request_view[request]["status"] = "odpoved" if ckind == "odpoved" else event.get("result")
            elif ckind == "koncept":
                sent.pop(request, None)
                request_view[request]["status"] = "koncept"
        for item_id in event.get("item_ids") or []:
            if item_id not in result:
                continue
            item = result[item_id]
            item["events"].append(event)
            source_id = requests.get(request, {}).get("source_id") if ckind in ("koncept", "odeslani", "odpoved", "konec_zadosti") else event.get("source_id")
            source = item["sources"].get(source_id)
            if ckind == "uzavreni":
                item.update(status="uzavreno", reason=event.get("reason", items[item_id].get("reason")))
                for source_state in item["sources"].values():
                    if canonical_research_status(source_state["status"]) not in ("vycerpano", "uzavreno"):
                        source_state["status"] = "uzavreno"
            elif ckind == "znovuotevreni":
                item.update(status="probiha", reason=None)
            elif not is_closed_research_status(item.get("status")):
                if ckind in ("zalozeni", "odeslani", "odpoved", "pokus"):
                    item["status"] = {"zalozeni": "k_provereni", "odeslani": "cekame", "odpoved": "probiha", "pokus": "probiha"}[ckind]
                if source_id and ckind in ("odeslani", "odpoved", "pokus", "vycerpano_u_zdroje"):
                    source = item["sources"].setdefault(source_id, {"status": "k_provereni", "next_step": source_steps.get((item_id, source_id))})
                    source["status"] = {"odeslani": "cekame", "odpoved": "probiha", "pokus": "probiha", "vycerpano_u_zdroje": "vycerpano"}[ckind]
            if ckind == "dalsi_krok":
                item["next_step"] = event.get("next_step")
                if source_id:
                    source_steps[(item_id, source_id)] = event.get("next_step")
                    if source:
                        source["next_step"] = event.get("next_step")
    return result, request_view, sent, affected


def status(root, today=None):
    today = today or datetime.date.today().isoformat()
    _date(today)
    items_path, events_path, requests_path, _ = _paths(root)
    items = _registry(items_path)
    requests = _registry(requests_path)
    rows = read_jsonl(events_path)
    result, request_view, sent, _ = replay_events(items, requests, rows)
    for key, item in items.items():
        errors = source_errors(item)
        if errors:
            result[key]["source_errors"] = errors
    cutoff = datetime.date.fromisoformat(today) - datetime.timedelta(days=30)
    overdue = sorted(key for key, date in sent.items() if date and datetime.date.fromisoformat(date) < cutoff)
    plan, warnings = _request_plan(request_view)
    return {"items": result, "requests": request_view, "overdue_requests": overdue,
            "request_plan": plan, "request_warnings": warnings}


_ID_LINE = re.compile(r'^\+\s*"id":\s*"((?:[^"\\]|\\.)*)"')
_KEY_LINE = re.compile(r'^\+\s*"((?:[^"\\]|\\.)*)":\s*\{')


def _first_commits(root, pathspecs):
    """{path kind: {id: (commit number, commit time)}} from git history, or None when root is not in a git work tree.

    Records and events carry no time of their own, so the commit that first added an id stands in for it.
    Commits are numbered oldest first, so two commits in the same second still sort in order."""
    import subprocess
    try:
        out = subprocess.run(["git", "-C", root, "log", "--reverse", "--no-renames", "--no-color", "-p", "-U0",
                              "--format=%x01%cI", "--", *pathspecs], capture_output=True, text=True, encoding="utf-8")
    except OSError:
        return None
    if out.returncode != 0:
        return None
    seen = {"items": {}, "log": {}, "events": {}, "records": {}}
    when, kind, number = None, None, 0
    for line in out.stdout.splitlines():
        if line.startswith("\x01"):
            number += 1
            when = (number, datetime.datetime.fromisoformat(line[1:].strip()))
        elif line.startswith("+++ "):
            path = line[4:]
            kind = ("items" if path.endswith("items.json") else "log" if path.endswith("events.jsonl")
                    else "records" if "/records/" in path else "events")
        elif line.startswith("+") and when and kind:
            if kind == "log":
                try:
                    uid = json.loads(line[1:]).get("id")
                except (ValueError, AttributeError):
                    continue
            else:
                # Keyed item registries may leave out the id field, so their keys count too.
                match = _ID_LINE.match(line) or (kind == "items" and _KEY_LINE.match(line))
                uid = match and match.group(1)
            if isinstance(uid, str):
                seen[kind].setdefault(uid, when)
    return seen


# What an item asks about, read from its id and title. Stems match at a word start in accent-folded text,
# in the languages workspaces write items in (fr, cs, it, en).
_ASKS = (
    (("death", "burial"), r"deces|decede|deced|death|died|umrti|zemrel|decesso|mort[eaos]?\b|morto|"
                          r"inhum|sepult|burial|buried|pohreb|seppel"),
    (("banns", "marriage"), r"mariage|marriage|married|snatek|oddav|matrimon|nozze|sposal|bans\b|banns\b"),
    (("birth", "baptism"), r"naissance|birth|born\b|bapt(?!ist)|narozen|krest|nascit|battes|nato\b|nata\b"),
    (("census", "residence"), r"recensement|denombrement|census|scitani|censiment|residen|domicil|bydlist"),
    (("military",), r"militaire|military|matric[uo]l|leva\b|soldat|conscri|recrut|vojen"),
    (("property", "succession"), r"succession|testament|inheritance|dedictv|pozustal|eredit|cadast|katastr|propert|propriet|majet"),
    (("legitimation",), r"legitim"),
)
# Roles in which a person is the subject of an event rather than a witness, officiant or relative named in it.
_OWN_ROLES = {"principal", "groom", "bride", "resident", "household_head"}
_OWN_ROLES_BY_KIND = {"marriage": {"spouse"}, "banns": {"spouse"}, "census": {"spouse"}, "residence": {"spouse"}}


def item_kinds(item):
    """The event kinds an item asks about, from its id, title and public title; empty when none can be told."""
    import unicodedata
    text = " ".join(str(item.get(key) or "") for key in ("id", "title", "public_title"))
    text = unicodedata.normalize("NFKD", text.replace("-", " ").replace("_", " ")).lower()
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return {kind for kinds, stems in _ASKS if re.search(r"\b(?:%s)" % stems, text) for kind in kinds}


def stale_items(root, broad=False):
    """Open items whose people gained accepted `doc` events after the item last changed. Reports only.

    "After" compares the commits that first added each id. A doc event counts from the newest of its own id
    and its doc record ids, so an older event that a newly read act documents is listed too. An id not yet
    committed counts as now, and things added in the same commit count as already seen. Without git every
    doc event is listed.

    By default only events the item asks about count: their kind must be one `item_kinds` reads from the
    item, and the item's person must be the event's subject (not a witness, officiant or relative named in
    it). Items whose kinds cannot be told match any kind, are marked `"match": "broad"` and rank last. An
    item is `strong` when one of its events comes from a doc record read after the item last changed, and
    `event` when only the event id is new. `broad=True` lists every newer doc event of every linked person."""
    store = CanonicalStore(root)
    items_path, events_path, _, _ = _paths(root)
    view = status(root)["items"]
    rows = read_jsonl(events_path)
    rel = lambda path: os.path.relpath(path, root)
    history = _first_commits(root, [rel(items_path), rel(events_path), rel(os.path.join(store.data_dir, "events")),
                                    rel(os.path.join(store.data_dir, "records"))])
    now = (float("inf"), datetime.datetime.now(datetime.timezone.utc))

    def added(kind, uid):
        return None if history is None else history[kind].get(uid, now)

    item_times = {key: added("items", key) for key in view}
    if history is not None:
        for row in rows:
            for key in row.get("item_ids") or (row.get("event") or {}).get("item_ids") or []:
                if key in item_times:
                    item_times[key] = max(item_times[key], added("log", row.get("id")))
    by_person = {}
    for _, path, kind in store.iter_canonical_files():
        if kind != "events":
            continue
        for eid, event in (read_json(path, {}) or {}).items():
            if not isinstance(event, dict) or (event.get("status") or "accepted") != "accepted":
                continue
            records = sorted({e.get("record_id") for e in event.get("evidence") or []
                              if isinstance(e, dict) and e.get("confidence") == "doc" and e.get("record_id")})
            if not records:
                continue
            for part in event.get("participants") or []:
                if isinstance(part, dict) and part.get("person_id"):
                    roles = by_person.setdefault(part["person_id"], {}).setdefault(eid, (event, records, []))[2]
                    roles.append(part.get("role") or "")
    found = []
    for key, item in sorted(view.items()):
        if is_closed_research_status(item.get("status")):
            continue
        since = item_times[key]
        asks = set() if broad else item_kinds(item)
        hits = {}
        for pid in item.get("person_ids") or []:
            for eid, (event, records, roles) in by_person.get(pid, {}).items():
                kind = event.get("kind")
                own = sorted(r for r in roles if r in _OWN_ROLES | _OWN_ROLES_BY_KIND.get(kind, set()))
                if not broad and (not own or (asks and kind not in asks)):
                    continue
                when = None if history is None else max([added("events", eid)] +
                                                        [added("records", rid) for rid in records])
                if since is None or when is None or when > since:
                    fresh = since is None or any(added("records", rid) > since for rid in records)
                    role = (own or sorted(roles))[0]
                    hit = hits.setdefault(eid, {"event_id": eid, "kind": kind,
                                                "date": (event.get("date") or {}).get("iso"),
                                                "person_ids": [], "record_ids": records,
                                                "added": when[1].isoformat() if when else None,
                                                "role": role, "record_new": fresh, "why": []})
                    hit["person_ids"].append(pid)
                    hit["why"].append("%s of %s (%s), record %s%s" % (
                        kind, pid, role, ", ".join(records), " read since the item changed" if fresh
                        else "; only the event is new"))
        if hits:
            for hit in hits.values():
                hit["why"] = "; ".join(hit["why"])
            dates = [e.get("date") for e in item["events"] if e.get("date")]
            found.append({"id": key, "title": item.get("title"), "status": item.get("status"),
                          "last_event_date": max(dates) if dates else None,
                          "match": "all" if broad else "kind" if asks else "broad", "asks": sorted(asks),
                          "strength": "strong" if any(h["record_new"] for h in hits.values()) else "event",
                          "doc_events": [hits[k] for k in sorted(hits)]})
    if not broad:
        found.sort(key=lambda row: (row["match"] != "kind", row["strength"] != "strong", -len(row["doc_events"]),
                                    row["id"]))
    return {"git": history is not None, "items": found}


REQUEST_RESULTS = ("vyrizeno", "zamitnuto", "bez_odpovedi", "zruseno")
REQUEST_FIELDS = {"id", "source_id", "item_ids", "channel", "waits_on", "title", "note"}
CHANNEL_KINDS = ("email", "data_box", "post", "web_form", "in_person")


def _request_plan(view):
    """Sort requests by what to do next. A request waits until each request in its waits_on has a reply or ended."""
    answered = {
        key for key, request in view.items()
        if canonical_request_status(request.get("status") or "") in REQUEST_RESULTS + ("odpoved",)
    }
    plan = {group: [] for group in ("send_now", "blocked", "sent", "replied", "closed", "unclear")}
    for key in sorted(view):
        request = view[key]
        state = canonical_request_status(request.get("status") or "")
        request["blocked_by"] = [other for other in request.get("waits_on") or [] if other not in answered]
        if state in REQUEST_RESULTS:
            group = "closed"
        elif state == "odpoved":
            group = "replied"
        elif state == "odeslano":
            group = "sent"
        elif state in ("", "koncept"):
            group = "blocked" if request["blocked_by"] else "send_now"
        else:   # free text migrated from an older workspace
            group = "unclear"
        request["plan"] = group
        plan[group].append(key)
    warnings = []
    open_by_source = {}
    for key in sorted(view):
        if view[key]["plan"] != "closed" and view[key].get("source_id"):
            open_by_source.setdefault(view[key]["source_id"], []).append(key)
    for source, keys in sorted(open_by_source.items()):
        for n, first in enumerate(keys):
            for second in keys[n + 1:]:
                if first in (view[second].get("waits_on") or []) or second in (view[first].get("waits_on") or []):
                    continue
                warnings.append(f"{first} and {second} are both open at {source}: merge them if neither is sent, "
                                f"otherwise set waits_on on the later one (one open request per source)")
    return plan, warnings


def _check_channel(channel):
    if not isinstance(channel, dict) or channel.get("kind") not in CHANNEL_KINDS or set(channel) - {"kind", "address"}:
        raise ValueError("channel must be {\"kind\": %s, \"address\": \"...\"}" % "|".join(CHANNEL_KINDS))
    address = channel.get("address")
    if address is None:
        return
    if not isinstance(address, str) or not address.strip():
        raise ValueError("channel address must be text")
    if channel["kind"] == "email":
        parse_addresses(address)
    if channel["kind"] == "data_box" and not re.fullmatch(r"[a-z0-9]{7}", address.strip(), re.IGNORECASE):
        raise ValueError("A data box ID has 7 letters and digits: %s" % address)


def set_request(root, request_id, fields, db_path=None):
    """Create a request or change some of its fields. A field set to null is removed; status comes from events."""
    if not isinstance(request_id, str) or not request_id.strip() or not isinstance(fields, dict) or not fields:
        raise ValueError("Expected a request ID and an object with fields")
    unknown = set(fields) - REQUEST_FIELDS
    if unknown:
        raise ValueError("Unknown request fields: %s (status comes from research events)" % ", ".join(sorted(unknown)))
    if fields.get("id", request_id) != request_id:
        raise ValueError("Request ID does not match key")
    items_path, events_path, requests_path, sources_path = _paths(root)
    with workspace_lock(root):
        requests = _registry(requests_path)
        request = dict(requests.get(request_id) or {}, id=request_id)
        for key, value in fields.items():
            if value is None:
                if key in ("id", "source_id"):
                    raise ValueError("%s cannot be removed" % key)
                request.pop(key, None)
            else:
                request[key] = value
        if not request.get("source_id") or request["source_id"] not in _registry(sources_path):
            raise ValueError("Unknown source: %s" % request.get("source_id"))
        items = _registry(items_path)
        item_ids = request.get("item_ids", [])
        if not isinstance(item_ids, list) or any(item not in items for item in item_ids):
            raise ValueError("Unknown item in item_ids: %s" % item_ids)
        if "item_ids" in request:
            used = {item for event in latest_events(read_jsonl(events_path), include_cancelled=True) if event.get("request_id") == request_id
                    for item in event.get("item_ids") or []}
            if used - set(item_ids):
                raise ValueError("Events of %s use items %s; keep them in item_ids"
                                 % (request_id, ", ".join(sorted(used - set(item_ids)))))
        if "channel" in request:
            _check_channel(request["channel"])
        waits_on = request.get("waits_on", [])
        if not isinstance(waits_on, list) or any(not isinstance(other, str) for other in waits_on):
            raise ValueError("waits_on must be a list of request IDs")
        for other in waits_on:
            if other == request_id or other not in requests:
                raise ValueError("waits_on names an unknown request or the request itself: %s" % other)
        requests[request_id] = request
        seen, stack = set(), list(waits_on)
        while stack:
            other = stack.pop()
            if other == request_id:
                raise ValueError("waits_on makes a cycle through %s" % request_id)
            if other not in seen:
                seen.add(other)
                stack.extend(requests.get(other, {}).get("waits_on") or [])
        write_json_atomic(requests_path, requests)
        if not is_post_sync_deferred():
            sync_db(root, db_path=db_path)
    return request


def remove_request(root, request_id, db_path=None):
    """Delete a request no event refers to, cancelled ones included. One with events ends with konec_zadosti instead."""
    _, events_path, requests_path, _ = _paths(root)
    with workspace_lock(root):
        requests = _registry(requests_path)
        if request_id not in requests:
            raise ValueError("Unknown request: %s" % request_id)
        dependants = sorted(key for key, request in requests.items() if request_id in (request.get("waits_on") or []))
        if dependants:
            raise ValueError("Requests %s wait on %s; change their waits_on first" % (", ".join(dependants), request_id))
        if any(event.get("request_id") == request_id for event in latest_events(read_jsonl(events_path), include_cancelled=True)):
            raise ValueError("%s has events; end it with a konec_zadosti event (result zruseno) instead" % request_id)
        removed = requests.pop(request_id)
        write_json_atomic(requests_path, requests)
        if not is_post_sync_deferred():
            sync_db(root, db_path=db_path)
    return {"removed": removed}


def request_email(root, request_id):
    """The email address on a request's channel, for `research mailto --request`."""
    request = _registry(_paths(root)[2]).get(request_id)
    if request is None:
        raise ValueError("Unknown request: %s" % request_id)
    channel = request.get("channel") or {}
    if channel.get("kind") != "email" or not channel.get("address"):
        raise ValueError("%s goes by %s, not by email with an address" % (request_id, channel.get("kind") or "no channel"))
    return channel["address"]
