"""Reed family from the approved profile mock, plus two indistinguishable links."""
import sys
from pathlib import Path

from engine.core.db import sync_db
from engine.core.storage import CanonicalStore
from engine.core.scaffold import URL_POLICIES


def make(root, locale):
    if any(Path(root).iterdir()):
        raise ValueError("The test needs an empty workspace")
    store = CanonicalStore(root)
    store.save_project({"id": "tree", "name": "Family Tree", "locale": locale, "adapters": ["global"],
                        "url_policy": URL_POLICIES[locale], "root_person_id": "rose"})
    store.upsert_sharded_dict(store.volumes_path(), {"vol_x": {"title": "Civil registers", "portal": "iiif"}})
    links = {}
    unknown = {"kind": "unknown"}

    def person(pid, given="", surname="Reed", living_override=False, **fields):
        p = dict(id=pid, given_name=given, surname=surname, full_name=f"{given} {surname}".strip(),
                 slug=pid, living_override=living_override, **fields)
        if not given:
            p.setdefault("name_status", unknown)
        store.upsert_sharded_dict(store.person_shard_path(pid), {pid: p})

    def parents(pid, father, mother):
        for role, parent in (("father", father), ("mother", mother)):
            links[pid + role] = dict(kind="parent_child", status="accepted", from_person_id=parent,
                                     to_person_id=pid, role=role, evidence=[{"confidence": "doc"}])

    def event(pid, kind, year, outcome="", age="", private=False, second_source=None, others=()):
        rid = "rec_" + pid + kind
        date = dict(iso=f"{year}-05-12", year=year, month=5, day=12, precision="exact")
        rec = dict(id=rid, kind=kind, volume_id="vol_x", title=f"{kind.title()} register, {year}",
                   date=date, private=private)
        store.upsert_sharded_dict(store.record_shard_path("vol_x"), {rid: rec})
        participant = dict(person_id=pid, role="principal")
        if age:
            participant["age_text"] = age
        ev = dict(id=pid + kind, date=date, kind=kind, participants=[participant, *others], status="accepted",
                  evidence=[{"record_id": rid, "confidence": "doc"}])
        if second_source:
            ev["evidence"].append({"record_id": second_source, "confidence": "doc"})
        if outcome:
            ev["birth_outcome"] = dict(kind=outcome, record_id=rid)
        store.upsert_sharded_dict(store.event_shard_path(ev, {rid: "vol_x"}), {ev["id"]: ev})

    person("thomas", "Thomas", sex="M")
    person("father", surname="", sex="M")
    person("mother", "Martha", "Dale", sex="F")
    person("ellen", "Ellen", "Brook", sex="F")
    parents("thomas", "father", "mother")
    for pid, born, died in [("thomas", 1842, 1909), ("mother", 1817, 1896), ("rose", 1868, 1932)]:
        event(pid, "birth", born)
        event(pid, "death", died)
    links["couple"] = dict(kind="couple", status="accepted", from_person_id="thomas", to_person_id="ellen")
    person("rose", "Rose")
    person("daughter", sex="F")
    event("daughter", "birth", 1871)
    event("daughter", "death", 1871, "live_birth", "two hours")
    person("son", name_status=dict(kind="never_named", record_id="rec_sonbirth"))
    event("son", "birth", 1873, "stillborn")
    person("mary", "Mary")
    event("mary", "birth", 1875, "stillborn")
    for pid in ("twin1", "twin2"):
        person(pid)
        event(pid, "burial", 1878)
    for pid in ("rose", "daughter", "son", "mary", "twin1", "twin2"):
        parents(pid, "thomas", "ellen")
    person("private", name_status=dict(kind="never_named", record_id="rec_privatedeath"))
    event("private", "death", 1877, "live_birth", "three hours", private=True)
    person("named", "Alice")
    event("named", "birth", 1880, "live_birth")
    event("named", "death", 1880, age="four hours", private=True)
    person("mixed")
    event("mixed", "death", 1880, age="two hours", second_source="rec_nameddeath")
    person("hidden", privacy="restricted")
    person("infant")
    event("infant", "birth", 1880)
    event("infant", "death", 1880, age="three hours", others=[dict(person_id="hidden", role="witness")])
    person("shared", "Ada")
    event("shared", "birth", 1880, "live_birth", others=[dict(person_id="hidden", role="godparent")])
    event("shared", "death", 1880, age="four hours", private=True,
          others=[dict(person_id="father", role="witness", age_text="sixty years")])
    person("ordinary", "John")
    event("ordinary", "death", 1880, age="fifty years", private=True)
    person("kept")
    event("kept", "death", 1880, age="five hours", second_source="rec_infantdeath")
    for pid, evidence in [("uncited", []), ("unlinked", [{"confidence": "known"}])]:
        person(pid)
        ev = dict(id=pid + "death", kind="death", status="accepted", evidence=evidence,
                  participants=[dict(person_id=pid, role="principal", age_text="one day")])
        store.upsert_sharded_dict(store.event_shard_path(ev), {ev["id"]: ev})
    person("recent", living_override=None)
    event("recent", "birth", 2024, "live_birth")
    store.upsert_sharded_dict(store.relationship_shard_path("parent_child"), links)
    db = str(Path(root) / "work" / "engine.sqlite")
    sync_db(root, db_path=db, force=True)
    return db


if __name__ == "__main__":
    print(make(*sys.argv[1:]))
