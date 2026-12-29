"""An invented family for both sides of the website's pedigree contract."""
import json
import sys
from pathlib import Path

from engine.core.ancestry_query import LineEndCode
from engine.core.db import sync_db
from engine.core.storage import CanonicalStore, append_jsonl, write_json_atomic


def sync_family(folder):
    if any(folder.iterdir()):
        raise ValueError("The test needs an empty workspace")
    root = str(folder)
    store = CanonicalStore(root)
    store.save_project({"id": "reed", "name": "Reed", "locale": "en", "root_person_id": "lea"})
    people = {
        "iris": {"privacy": "restricted"},
        "jill": {"restricted_events": ["birth"]},
        "evan": {"unnamed_parents": {"mother": {"public": True}}},
    }
    # Dean has two routes, one certain. The only route to Jill crosses a hidden weak step.
    links = [
        ("lea", "ben", "father", "doc"), ("lea", "cara", "mother", "fam"),
        ("ben", "dean", "father", "prob"), ("cara", "dean", "father", "doc"),
        ("ben", "iris", "mother", "mh"), ("iris", "jill", "mother", "doc"),
        ("dean", "evan", "father", "fam"), ("dean", "faye", "mother", None),
        ("evan", "gus", "father", "doc"), ("gus", "hank", "father", "doc"),
        ("hank", "kate", "mother", "doc"), ("kate", "luz", "mother", "doc"),
        ("luz", "max", "father", "doc"), ("max", "nell", "mother", "doc"),
    ]
    for pid in sorted({p for child, parent, *_ in links for p in (child, parent)}):
        person = dict(people.get(pid, {}), id=pid, full_name=pid.title() + " Reed", living_override=False)
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: person})
    write_json_atomic(store.relationship_shard_path("parent_child"), {
        f"{child}_{parent}": {"kind": "parent_child", "from_person_id": parent, "to_person_id": child,
                              "role": role, "status": "accepted", "evidence": [{"confidence": conf}] if conf else []}
        for child, parent, role, conf in links
    })
    questions = {"cara": "probiha", "gus": "cekame", "hank": "probiha", "kate": "uzavreno", "nell": "k_provereni"}
    items = [
        {"id": "q_" + pid, "title": "Private notes", "person_ids": [pid], "status": status,
         "public": pid != "cara", "public_title": "Who were the parents?"}
        for pid, status in questions.items()
    ]
    # Even a published question cannot supply a reason when it names Iris.
    items.append({"id": "q_faye", "title": "Notes", "person_ids": ["faye", "iris"], "status": "k_provereni",
                  "public": True, "public_title": "Where did the family live?"})
    write_json_atomic(Path(store.research_dir()) / "items.json", items)
    append_jsonl(Path(store.research_dir()) / "events.jsonl", {
        "id": "closed", "kind": "uzavreni", "item_ids": ["q_kate"], "date": "2026-01-01", "reason": "vycerpano",
    })
    for pid, years in [("faye", "1821"), ("jill", "1813"), ("luz", "1742-1748"), ("max", "1711")]:
        # A log that also names Iris stays private.
        ids = [pid, "iris"] if pid == "faye" else [pid]
        append_jsonl(store.log_month_path("2026-01"), {
            "id": "log_" + pid, "date": "2026-01-01", "text": "Read the register",
            "persons": [{"id": p, "role": "searched", "how": "id"} for p in ids],
            "outcome": "limited" if pid == "max" else "not_found", "coverage": [{"years": years}],
        })
    sync_db(root, db_path=str(folder / "engine.sqlite"))
    return folder / "engine.sqlite"


if __name__ == "__main__":
    sync_family(Path(sys.argv[1]))
    print(json.dumps([reason.value for reason in LineEndCode]))
