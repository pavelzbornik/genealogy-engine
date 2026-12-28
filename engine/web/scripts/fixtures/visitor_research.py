"""A fictional tree for the visitor test. Withdrawal changes only publication flags."""

import sqlite3
import sys
from pathlib import Path

from engine.core.db import sync_db
from engine.core.desk_queue import DeskQueue
from engine.core.storage import CanonicalStore, append_jsonl, read_json, write_json_atomic


def populate(store, directory):
    store.save_project({
        "id": "vale", "name": "Vale family", "locale": "en", "root_person_id": "A",
        "url_policy": {"ancestor_prefix": "/person/", "relative_prefix": "/relative/"},
        "lineages": [{"slug": "vale", "name": "Vale"}],
    })
    note = {"name": "School", "text": "veilednote"}
    people = {
        "A": {"slug": "mara", "full_name": "Mara Vale", "side_notes": [note]},
        "B": {"slug": "ivy", "full_name": "Ivy Vale", "side_text": [dict(note, anchor_id="A")],
              "side_notes": [{"name": "Letters", "text": "Independent memoir"}]},
    }
    for pid, person in people.items():
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: dict(person, id=pid)})
    write_json_atomic(store.relationship_shard_path("R"), {
        "R": {"from_person_id": "A", "to_person_id": "B", "role": "mother"},
    })
    write_json_atomic(store.branches_path(), {
        "mill": {"line_slug": "vale", "slug": "mill", "extra": {"person_map": {"mara": "A"}}},
    })
    write_json_atomic(directory / "sources.json", [
        {"id": "S", "name": "Town archive", "internal": {"contacts": ["veiledcontact"]}},
    ])
    write_json_atomic(directory / "requests.json", [
        {"id": "R", "source_id": "S", "item_ids": ["moveitem"], "draft": "veileddraft"},
    ])
    items = [
        {"id": "moveitem", "title": "veiledtitle", "public": True,
         "public_title": "When did Mara move to Brookford?", "next_step": "veiledstep",
         "reason": "veiledreason", "extra": {
             "sources": [{"id": "S"}],
             "public_remaining": "Check the Brookford school register for 1891. Look for Łukasz, Søren and Großheim.",
         }},
        {"id": "shopitem", "title": "veiledtitle", "public": True, "status": "cekame",
         "public_title": "Where was the family bakery?", "next_step": "veiledstep"},
        {"id": "veiledid", "title": "veiledtitle", "public": False,
         "public_title": "veileddecoy", "extra": {"side_cards": ["School"]}},
        {"id": "veiledidflag", "title": "veiledtitle", "public": "true", "public_title": "veiledflag"},
        {"id": "veiledidabsent", "title": "veiledtitle", "public_title": "veiledflag"},
    ]
    for suffix, title in [("missing", None), ("empty", ""), ("blank", " \t "), ("number", 123)]:
        item = {"id": "veiledid" + suffix, "title": "veiledtitle", "public": True}
        if title is not None:
            item["public_title"] = title
        items.append(item)
    write_json_atomic(directory / "items.json", [dict(item, person_ids=list(people)) for item in items])
    append_jsonl(directory / "events.jsonl", {
        "id": "E", "kind": "odpoved", "date": "2026-01-02", "item_ids": ["moveitem"],
        "source_id": "S", "request_id": "R", "text": "veiledevent",
        "public_text": "The 1891 register lists Mara at Brookford School.",
    })


if __name__ == "__main__":
    root, state = sys.argv[1:]
    store = CanonicalStore(root)
    directory = Path(store.research_dir())
    if state == "published":
        if Path(store.project_path).exists() or Path(store.data_dir).exists():
            raise ValueError("The test needs an empty workspace")
        populate(store, directory)
        DeskQueue(root).change("add", dict(revision=0, item_id="moveitem", source="S",
                                          instruction="veiledtask", fingerprint="fixture"))
    elif state == "withdrawn":
        if store.load_project().get("id") != "vale":
            raise ValueError("Expected the Vale fixture")
        path = directory / "items.json"
        items = read_json(path)
        for item in items:
            if item["id"] in {"moveitem", "shopitem"}:
                item["public"] = False
        write_json_atomic(path, items)
    else:
        raise ValueError(state)
    sync_db(root)
    # A check finding about both people: it stays in the data and must not reach any page.
    con = sqlite3.connect(Path(root) / "engine.sqlite")
    with con:
        con.execute(
            "INSERT INTO reasoner_findings(severity, rule_id, entity_ids_json, message, explanation_chain_json)"
            " VALUES ('hard', 'rawrule_origin', '[\"A\", \"B\"]', 'rawmessage', '[\"rawchain_record_1728\"]')")
    con.close()
