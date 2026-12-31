"""A fictional family with living people, for the test that reads the whole website (../livingPrivacy.mjs).

Teodora is the start person. She, her father Barnaby, her sister Odalys, her husband Florizel and her daughter Isolde live.
Nobody has recorded a death for Ignatz either, but he was born too long ago to be living.
Each living person's names, years and places appear nowhere else, so any trace of them on the site is a leak.
"""

import json
import sys
from pathlib import Path

from engine.core.db import sync_db
from engine.core.storage import CanonicalStore, append_jsonl, write_json_atomic

PREFIXES = {"ancestor_prefix": "/person/", "relative_prefix": "/relative/", "house_prefix": "/house/",
            "place_prefix": "/place/", "record_prefix": "/record/", "line_prefix": "/lineage/",
            "organization_prefix": "/organization/"}

PEOPLE = {
    "I1": ("Teodora", "Vale", "F", "teodora-vale-1988", {"legacy_ids": ["@OLDTEODORA@"], "notes": "Teodora keeps the archive."}),
    "I2": ("Barnaby", "Vale", "M", "barnaby-vale-1959", {"side_notes": [{"name": "Barnaby's workshop", "text": "Barnaby repairs clocks."}]}),
    "I3": ("Rosalind", "Marchbanks", "F", "rosalind-marchbanks", {}),
    "I4": ("Cuthbert", "Vale", "M", "cuthbert-vale", {
        "notes": "Cuthbert ran the mill.",
        "side_notes": [{"name": "Heir", "text": "The clocks went to him.", "linked": ["I2"]}, {"name": "Mill", "text": "The wheel still turns."},
                       {"name": "Repairs", "text": "Last done by:\nBarnaby Vale"}]}),
    "I5": ("Philippa", "Marrowby", "F", "philippa-marrowby", {}),
    "I6": ("Ignatz", "Vale", "M", "ignatz-vale", {}),
    "odalys_vale": ("Odalys", "Vale", "F", None, {}),  # without dates, and with an id that names her
    "odalys_vale-son": ("Perrin", "Tolliver", "M", None, {}),  # died young; his id is his address
    "I9": ("Florizel", "Wexcombe", "M", "florizel-wexcombe", {}),
    "I10": ("Isolde", "Wexcombe", "F", "isolde-wexcombe", {}),
    "I11": ("Cassius", "Vale", "M", "cassius-vale", {"privacy": "restricted"}),
}
PARENTS = [("I2", "I1", "father"), ("I3", "I1", "mother"), ("I4", "I2", "father"), ("I5", "I2", "mother"), ("I6", "I4", "father"),
           ("I2", "odalys_vale", "father"), ("I3", "odalys_vale", "mother"), ("odalys_vale", "odalys_vale-son", "mother"),
           ("I9", "I10", "father"), ("I1", "I10", "mother"), ("I6", "I11", "father")]
COUPLES = [("I2", "I3"), ("I4", "I5"), ("I9", "I1")]

# id: (kind, date, place, address, [(person, role)], record, more)
EVENTS = {
    "birth_teodora": ("birth", "1988-04-17", "pl_zanfordham", None, [("I1", "principal"), ("I2", "father"), ("I3", "mother")], "rec_teodora", {}),
    "home_teodora": ("residence", "2019", "pl_zanfordham", "addr_zanfordham_41", [("I1", "resident"), ("I9", "resident")], None, {}),
    "work_teodora": ("occupation", "2016", "pl_zanfordham", None, [("I1", "principal")], None, {"organization_id": "org_teodora", "occupation": "horologist"}),
    "birth_barnaby": ("birth", "1959-02-03", "pl_yelverby", None, [("I2", "principal"), ("I4", "father")], "rec_barnaby", {}),
    "wed_barnaby": ("marriage", "1984-06-09", "pl_brookford", None, [("I2", "groom"), ("I3", "bride")], "rec_wedding", {"detail": "Barnaby wore grey."}),
    "home_barnaby": ("residence", "1970", "pl_brookford", "addr_brookford_3",
                     [("I4", "household_head"), ("I2", "resident")], "rec_census", {"detail": "With Barnaby, aged 11."}),
    "birth_florizel": ("birth", "1985-11-30", "pl_quennerby", None, [("I9", "principal")], None, {}),
    "birth_isolde": ("birth", "2015-08-21", "pl_zanfordham", None, [("I10", "principal")], None, {}),
    "birth_rosalind": ("birth", "1961-01-05", "pl_brookford", None, [("I3", "principal")], "rec_rosalind", {}),
    "death_rosalind": ("death", "2010-10-10", "pl_brookford", None, [("I3", "principal")], None, {}),
    "birth_cuthbert": ("birth", "1930-03-12", "pl_brookford", "addr_brookford_3", [("I4", "principal"), ("I6", "father")], "rec_cuthbert", {}),
    "death_cuthbert": ("death", "1999-12-01", "pl_brookford", None, [("I4", "principal")], None, {}),
    "birth_philippa": ("birth", "1932-07-07", "pl_brookford", None, [("I5", "principal")], None, {}),
    "death_philippa": ("death", "2005-05-05", "pl_brookford", None, [("I5", "principal")], None, {}),
    "birth_ignatz": ("birth", "1890-09-09", "pl_brookford", None, [("I6", "principal")], None, {}),
    "death_perrin": ("death", "1996-03-03", "pl_brookford", None, [("odalys_vale-son", "principal")], None, {}),
    "birth_cassius": ("birth", "1927-01-01", "pl_brookford", None, [("I11", "principal")], None, {}),
}
RECORDS = {
    "rec_teodora": ("birth", "1988-04-17", "Birth certificate of Teodora Vale"),
    "rec_barnaby": ("birth", "1959-02-03", "Baptism of Barnaby Vale"),
    "rec_wedding": ("marriage", "1984-06-09", "Wedding of Barnaby Vale and Rosalind Marchbanks"),
    "rec_census": ("census", "1970", "House list with Cuthbert and Barnaby Vale"),
    "rec_rosalind": ("birth", "1961-01-05", "Baptism of Rosalind Marchbanks"),
    "rec_cuthbert": ("birth", "1930-03-12", "Baptism of Cuthbert Vale"),
}


def date(text):
    parts = [int(p) for p in text.split("-")]
    return {"iso": text, "year": parts[0], "precision": "exact" if len(parts) == 3 else "year"}


def populate(store, locale, show):
    store.save_project({
        "schema_version": 1, "layout": "english", "id": "vale", "name": "Vale family", "locale": locale, "root_person_id": "I1",
        "url_policy": PREFIXES, "living_policy": {"show_on_web": show, "presumed_dead_after_years": 100},
        "lineages": [{"slug": "vale", "name": "Vale", "anchor_person_id": "I2", "legacy_k": 8, "forms": ["Vale"],
                      "surname_line": ["barnaby-vale-1959", "cuthbert-vale", "ignatz-vale"]}],
        "branch_redirects": {"branches": {}, "persons": {"/lineage/vale/old/barnaby-vale-1959/": "I2"}},
    })
    for pid, (given, surname, sex, slug, more) in PEOPLE.items():
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: {
            "id": pid, "given_name": given, "surname": surname, "full_name": f"{given} {surname}", "sex": sex, "slug": slug, **more}})
    for i, (parent, child, role) in enumerate(PARENTS):
        rid = f"rel_{i}"
        store.upsert_sharded_dict(store.relationship_shard_path(rid), {rid: {
            "id": rid, "kind": "parent_child", "from_person_id": parent, "to_person_id": child, "role": role, "status": "accepted"}})
    for i, (a, b) in enumerate(COUPLES):
        rid = f"couple_{i}"
        store.upsert_sharded_dict(store.relationship_shard_path(rid), {rid: {
            "id": rid, "kind": "couple", "from_person_id": a, "to_person_id": b, "role": "spouse", "status": "accepted"}})
    write_json_atomic(store.volumes_path(), {"vol": {"title": "Brookford register", "archive": "Town archive"}})
    write_json_atomic(store.record_shard_path("vol"), {rid: {
        "id": rid, "volume_id": "vol", "kind": kind, "date": date(day), "title": title, "summary": title + ", as written.",
        "transcription": {"orig": title}} for rid, (kind, day, title) in RECORDS.items()})
    for eid, (kind, day, place, address, people, record, more) in EVENTS.items():
        event = {"id": eid, "kind": kind, "status": "accepted", "date": date(day), "place_id": place, "address_id": address,
                 "participants": [{"person_id": p, "role": r, "recorded": {"name": PEOPLE[p][0]}} for p, r in people],
                 "evidence": [{"record_id": record, "confidence": "doc", "note": RECORDS[record][2]}] if record else [], **more}
        store.upsert_sharded_dict(store.event_shard_path(event), {eid: event})
    write_json_atomic(store.places_path(), {
        f"pl_{name.lower()}": {"name": name, "country": "GB", "lat": 50 + i, "lon": 1 + i}
        for i, name in enumerate(("Brookford", "Zanfordham", "Yelverby", "Quennerby"))})
    write_json_atomic(store.addresses_path(), {
        "addr_brookford_3": {"place_id": "pl_brookford", "label": "No. 3", "house_number": "3", "lat": 50.5, "lon": 1.5},
        "addr_zanfordham_41": {"place_id": "pl_zanfordham", "label": "No. 41", "house_number": "41", "lat": 51.5, "lon": 2.5}})
    write_json_atomic(store.organizations_path(), {
        "org_teodora": {"id": "org_teodora", "name": "Teodora Clocks", "kind": "company", "seat_place_id": "pl_zanfordham"}})
    write_json_atomic(store.documents_path(), {
        "doc_barnaby": {"caption": "Barnaby at the bench", "person_ids": ["I2"]},
        # The face that nobody marked as deceased is a name to keep back on every site.
        "doc_cuthbert": {"caption": "Cuthbert at the mill", "person_ids": ["I4"], "marks": [
            {"id": "m1", "box": [0.1, 0.1, 0.2, 0.3], "person_id": "I4"},
            {"id": "m2", "box": [0.4, 0.1, 0.5, 0.3], "name": "Percival Yelverby", "note": "Percival Yelverby of the bank"},
            {"id": "m3", "box": [0.7, 0.1, 0.8, 0.3], "unknown": True, "note": "By the wheel"}]},
        "doc_group": {"caption": "The mill in summer", "person_ids": ["I4", "I5"], "marks": [
            {"id": "m1", "box": [0.1, 0.1, 0.2, 0.3], "person_id": "I4"},
            {"id": "m2", "box": [0.4, 0.1, 0.5, 0.3], "person_id": "I5"},
            {"id": "m3", "box": [0.7, 0.1, 0.8, 0.3], "person_id": "I1", "note": "Teodora on her birthday", "uncertain": True}]}})
    root = Path(store.root)
    (root / "data" / "stories").mkdir(parents=True, exist_ok=True)
    with (root / "data" / "stories" / "vale.md").open("w", encoding="utf-8", newline="\n") as story:
        story.write("# The mill\n\n[Cuthbert](/person/cuthbert-vale/) left the mill to [his son](/person/barnaby-vale-1959/).\n")
    with (root / "data" / "news.md").open("w", encoding="utf-8", newline="\n") as news:
        news.write("# News\n\n## 2026-01-02\n\n- Found [the baptism](/record/rec_cuthbert/) of [Cuthbert](/person/cuthbert-vale/), "
                   "grandfather of [the owner](/person/teodora-vale-1988/).\n")
    write_json_atomic(str(Path(store.research_dir()) / "items.json"), [
        {"id": "q_barnaby", "title": "x", "public": True, "public_title": "Where did Barnaby go to school?", "person_ids": ["I2"]},
        {"id": "q_ignatz", "title": "x", "public": True, "public_title": "When did Ignatz die?", "person_ids": ["I6"]}])
    append_jsonl(store.log_month_path("2026-01"), {"id": "log_1", "date": "2026-01-01", "text": "Looked for Teodora Vale", "person_ids": ["I1"]})
    append_jsonl(store.log_month_path("2026-01"), {"id": "log_2", "date": "2026-01-01", "text": "Looked for Ignatz", "person_ids": ["I6"],
                                                  "coverage": [{"collection": "Brookford estates", "pages": "1-4"}]})
    for i, more in enumerate(({"coverage": [{"collection": "Estate of Barnaby Vale", "pages": "5"}]}, {"result": "Letter of Teodora Vale"},
                              {"scans": "3, Isolde Wexcombe"}, {"coverage": [{"collection": "Papers", "pages": "7, Odalys Vale"}]},
                              # Written another way than the tree has it.
                              {"result": "LETTER OF TEODORA  VALE"}, {"scans": "3, Isolde\nWexcombe"}, {"coverage": [{"collection": "Owners:\nBARNABY\u00a0VALE"}]})):
        append_jsonl(store.log_month_path("2026-01"), {"id": f"log_named_{i}", "date": "2026-01-01", "text": "Read the estates", **more})
    for folder in ("crops", "sources"):
        (root / folder).mkdir(exist_ok=True)
        for name in [*RECORDS, "doc_barnaby", "doc_cuthbert", "doc_group"]:
            (root / folder / f"{name}.jpg").write_bytes(b"\xff\xd8 picture of " + name.encode())


if __name__ == "__main__":
    root, locale, show = sys.argv[1:]
    store = CanonicalStore(root)
    if Path(store.project_path).exists() and store.load_project().get("id") != "vale":
        raise ValueError("Expected an empty folder or the Vale fixture")
    if Path(store.project_path).exists():
        project = store.load_project()
        project["locale"], project["living_policy"]["show_on_web"] = locale, json.loads(show)
        store.save_project(project)
    else:
        populate(store, locale, json.loads(show))
    sync_db(root)
