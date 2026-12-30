"""One fictional family for the Python outputs and the website's privacy suite."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.core.db import sync_db
from engine.core.import_gedcom import import_gedcom_to_workspace
from engine.core.scaffold import init_workspace
from engine.core.storage import CanonicalStore, append_jsonl, read_json, write_json_atomic
from publication_fixture import FIXTURE


def create(root: Path):
    root.mkdir()
    init_workspace(str(root), project_id="ashwell-privacy-test", name="Ashwell & Corran", locale="en", build_db=False)
    # Keep Ned's restricted year unique. The Fennick timeline labels the midpoint of 1895 and 2001.
    gedcom = root / "ashwell.ged"
    data = (FIXTURE / "family.ged").read_text(encoding="utf-8")
    gedcom.write_text(data.replace("2 DATE 1895", "2 DATE 1891"), encoding="utf-8")
    import_gedcom_to_workspace(str(gedcom), str(root), root_person="Ned Ashwell")
    gedcom.unlink()
    store = CanonicalStore(str(root))
    project = store.load_project()
    project.pop("site", None)  # No invite gate on the local test site.
    project["lineages"] = [{"slug": "ashwell", "name": "Ashwell", "forms": ["Ashwell"], "anchor_person_id": "I1"}]
    store.save_project(project)

    # Mark an existing birth. An imported RESN on the event would discard the date on input.
    for pid, fields in [("I3", {"restricted_events": ["birth"]}), ("I4", {"notes": "Sealednote"})]:
        path = store.person_shard_path(pid)
        people = read_json(path)
        people[pid].update(fields)
        write_json_atomic(path, people)

    volumes = read_json(store.volumes_path())
    volumes["parish"] = {"title": "Brockmere register", "archive": "Town archive"}
    write_json_atomic(store.volumes_path(), volumes)
    date = {"iso": "1948", "year": 1948, "precision": "year"}
    write_json_atomic(store.record_shard_path("parish"), {
        "sealedbirth": {"id": "sealedbirth", "volume_id": "parish", "kind": "birth", "date": date,
                        "title": "Sealedcertificate", "url": "https://example.invalid/sealedbirth"}})
    event = {"id": "christening", "kind": "baptism", "date": date, "status": "accepted",
             "participants": [{"person_id": "I3", "role": "principal"}, {"person_id": "I1", "role": "father"}],
             "evidence": [{"record_id": "sealedbirth", "confidence": "doc"}]}
    store.upsert_sharded_dict(store.event_shard_path(event), {event["id"]: event})
    places = read_json(store.places_path())
    places["lane"] = {"name": "Milltown", "country": "GB"}
    write_json_atomic(store.places_path(), places)
    write_json_atomic(store.addresses_path(), {"house": {"place_id": "lane", "house_number": "76"}})
    trade = dict(event, id="trade", kind="occupation", occupation="Sealedtrade", place_id="lane", address_id="house",
                 participants=[{"person_id": "I3", "role": "principal"}])
    store.upsert_sharded_dict(store.event_shard_path(trade), {trade["id"]: trade})

    research = Path(store.research_dir())
    write_json_atomic(research / "items.json", [
        {"id": "millcase", "person_ids": ["I1"], "title": "Sealedtitle", "next_step": "Sealedstep",
         "public": True, "public_title": "Millwrights at Brockmere", "extra": {"public_remaining": "Check the millrace."}},
        {"id": "hidden", "person_ids": ["I1", "I8"], "title": "Sealedcase", "public": True,
         "public_title": "Sealedquestion"},
        {"id": "living", "person_ids": ["I4", "I1"], "title": "Sealedcase", "public": True,
         "public_title": "Sealedliving"},
    ])
    append_jsonl(research / "events.jsonl", {
        "id": "reply", "item_ids": ["millcase"], "date": "2026-01-02", "kind": "odpoved",
        "text": "Sealedreply", "public_text": "The waterwheel was repaired."})
    append_jsonl(store.log_month_path("2026-01"), {
        "id": "log_hidden", "date": "2026-01-03", "text": "Sealedsearch", "person_ids": ["I4"]})

    docs = {
        "mill": {"caption": "Mill gate", "person_ids": ["I1"],
                 "marks": [{"id": "m1", "person_id": "I1", "box": [0.1, 0.1, 0.2, 0.3]}]},
        "sealedgroup": {"caption": "Sealedcaption", "person_ids": ["I1", "I4"], "approved_for_book": True,
                        "marks": [{"id": "m1", "person_id": "I1", "box": [0.1, 0.1, 0.2, 0.3]}]},
        "sealedface": {"caption": "Sealedface", "person_ids": ["I2"], "approved_for_book": True,
                       "marks": [{"id": "m1", "person_id": "I8", "box": [0.1, 0.1, 0.2, 0.3]}]},
        "bookonly": {"caption": "Wheelwright portrait", "person_ids": ["I1"], "private": True,
                     "approved_for_book": True},
    }
    write_json_atomic(store.documents_path(), docs)
    for key in docs:
        image = "brockmere.jpg" if key == "mill" else "tom-1950.jpg"
        data = (FIXTURE / "media" / image).read_bytes()
        if key != "mill":
            # A JPEG comment, so a leaked file can be found even under a different name.
            comment = b"Sealedcamera" + key.encode()
            data = data[:2] + b"\xff\xfe" + (len(comment) + 2).to_bytes(2, "big") + comment + data[2:]
        (root / "documents" / (key + ".jpg")).write_bytes(data)
        if not docs[key].get("private"):
            for folder in ("crops", "sources"):
                (root / folder / (key + ".jpg")).write_bytes(data)
    sync_db(str(root))


def withdraw(root: Path):
    store = CanonicalStore(str(root))
    if store.load_project()["id"] != "ashwell-privacy-test":
        raise ValueError("Expected the Ashwell privacy fixture")
    path = Path(store.research_dir()) / "items.json"
    items = read_json(path)
    items[0]["public"] = False
    write_json_atomic(path, items)
    docs = read_json(store.documents_path())
    docs["bookonly"]["approved_for_book"] = False
    write_json_atomic(store.documents_path(), docs)
    sync_db(str(root))


if __name__ == "__main__":
    os.environ.pop("GENEALOGY_ENGINE_DB", None)
    {"create": create, "withdraw": withdraw}[sys.argv[1]](Path(sys.argv[2]))
