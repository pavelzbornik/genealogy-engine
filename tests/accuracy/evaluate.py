"""Score the engine in the current checkout against the fictional records beside this file."""

import argparse
import hashlib
import json
import sys
from contextlib import closing
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    if not Path("engine/__init__.py").is_file():
        sys.exit("Run from the root of the engine checkout to evaluate.")
    sys.path.insert(0, str(Path.cwd()))

from engine.core import calendars, connections, consistency, db, open_data, writer
from engine.core.duplicates import DuplicateCheck
from engine.core.extraction_coverage import name_key, names_match
from engine.core.storage import CanonicalStore

CASES = Path(__file__).with_name("v1.json")
LINKS = ("parent", "identity")


def act(con, rid, person, kind, year, role="principal"):
    con.execute("INSERT INTO records(id,kind,year,volume_id,source_file) VALUES (?,?,?,'v','')",
                (rid, kind, year))
    con.execute("""INSERT INTO events(id,kind,year,precision,place_id,status,source_file)
                   VALUES (?,?,?,'year','parish','accepted','')""", (rid, kind, year))
    con.execute("INSERT INTO event_participants(event_id,person_id,role,source_file) VALUES (?,?,?,'')",
                (rid, person, role))
    con.execute("INSERT INTO event_evidence(event_id,record_id,confidence,source_file) VALUES (?,?,'doc','')",
                (rid, rid))


def link(con, child, parent, role):
    con.execute("""INSERT INTO relationships
                   (id,kind,from_person_id,to_person_id,role,status,source_file)
                   VALUES (?,'parent_child',?,?,?,'accepted','')""", (child + role, parent, child, role))


def records(con, task, data):
    db._init_schema(con)
    con.execute("""INSERT INTO _meta VALUES ('project_json','{"root_person_id":"child"}')""")
    con.execute("INSERT INTO volumes(id,portal,source_file) VALUES ('v','iiif','')")
    con.execute("INSERT INTO places(id,name,source_file) VALUES ('parish','Orivelle','')")
    names = dict(data.get("names", {"child": "Léa Brume", "paul": "Paul Brume", "anne": "Anne Nive"}))
    if "second_father" in data:
        names.update(twin="Léa Brume", father=data["second_father"])
    con.executemany("""INSERT INTO persons(id,full_name,given_name,surname,living_override,source_file)
                       VALUES (?,?,?,?,0,'')""", [(p, name, *name.split()) for p, name in names.items()])
    if data.get("groom"):
        act(con, "first", "child", "marriage", 1845, "groom")
    else:
        act(con, "first", "child", "birth", 1820)
    if "text" in data:
        con.execute("UPDATE records SET orig_text=?,orig_lang=?,reading_confidence=? WHERE id='first'",
                    (data["text"], data["lang"], data.get("reading", "clear")))
        if task == "contradiction":
            link(con, "child", "paul", "father")
            link(con, "child", "anne", "mother")
    elif "second_father" in data:
        act(con, "second", "twin", "birth", 1820)
        link(con, "child", "paul", "father")
        link(con, "twin", "father", "father")
    elif "second_birth" in data:
        act(con, "second", "child", "birth", data["second_birth"])
    else:
        act(con, "second", "paul", data["event"], data["year"])
    ont = db.load_ontology(["cz", "fr", "it"])
    db._split_private_records(con)
    db._recompute_derived(con, ont)

    if "second_father" in data:
        return ["different_parents"] if DuplicateCheck(con, ont).parents_differ("child", "twin") else []
    if "second_birth" in data:
        return sorted(c.part for c in consistency.person_conflicts(con, ont, ["child"]))
    if "text" in data:
        groups = connections.query(con, "gaps", [], record="first")["groups"]
        if not groups:
            return []
        firm = [g for g in groups if g["kind"] != "pointer"
                and g["reasons"][0] not in ("competing_candidates", "uncertain_reading")]
        if task == "contradiction":
            return sorted({g["reasons"][0] for g in firm}) or None
        return sorted({g["subject_id"] + ":" + pid for g in firm for pid in g["candidates"]}) or None
    groups = connections.query(con, "compare", ["child"], role=data["role"], candidate=["paul", "anne"])["groups"]
    row = next(g for g in groups if g["candidate_id"] == "paul")
    if task == "contradiction":
        return None if "lifespan" in row["unknowns"] else row["conflicts"]
    check = row["next_check"]
    return [f"{check['kind']}:{check['reason']}:{check.get('record_id', 'search')}"]


def predict(task, data):
    if task == "identity":
        data = data.copy()
        death = data.pop("existing_death", "1899-01-03")
        existing = dict(id="lea", first_given="lea", surname_keys={"brume"}, places={"orivelle"},
                        birth_dates={"1841-02-04"}, birth_years={1841},
                        death_dates={death} if len(death) == 10 else set(), death_years={int(death[:4])})
        # Both readings are firm death records, without burial dates or bounds.
        existing.update(firm_death_dates=existing["death_dates"], firm_death_years=existing["death_years"])
        years = {k.replace("_date", "_year"): int(v[:4]) for k, v in data.items() if k.endswith("_date")}
        match = open_data._match_existing_person({**data, **years}, [existing], "FR")
        if not match:
            return []
        return [match[0]] if match[2] == "matched" else None
    if task == "calendar":
        date = calendars.parse_date(data)
        if date["precision"] == "unknown":
            return None
        end = ":" + str(date["year_end"]) if date.get("year_end") else ""
        return [f"{date['orig_calendar']}:{date['iso']}:{date['precision']}{end}"]
    if task == "name":
        return ["match"] if names_match(*map(name_key, data)) else []
    if task == "confidence":
        rel = dict(id="r", kind="parent_child", role="mother", from_person_id=data["claim"], to_person_id="child")
        if "confidence" in data:
            rel["evidence"] = [{"confidence": data["confidence"]}]
        bundle = {"record": {"id": "source", "kind": data["kind"]}, "relationships": [rel]}
        with TemporaryDirectory() as root:
            stored, *_, errors = writer._add_to_stored(CanonicalStore(root), bundle, relocate=False)
        if errors:
            raise ValueError(errors)
        proof, = stored["relationships"][0]["evidence"]
        return [proof["confidence"]]
    if task in ("parent", "contradiction", "recommendation"):
        with closing(db.connect_db(":memory:")) as con:
            return records(con, task, data)
    raise ValueError(task)


def score(task, language, expected, actual):
    for answers in (expected, actual):
        if answers is not None and not (isinstance(answers, list) and all(isinstance(a, str) and a for a in answers)
                                        and answers == sorted(set(answers))):
            raise ValueError("answers must be sorted unique strings or null")
    gold, found = set(expected or []), set(actual or [])
    return dict(task=task, language=language, expected=expected, actual=actual, correct=actual == expected,
                tp=len(found & gold), fp=sorted(found - gold), fn=sorted(gold - found))


def metrics(rows):
    tp = sum(r["tp"] for r in rows)
    fp = sum(len(r["fp"]) for r in rows)
    fn = sum(len(r["fn"]) for r in rows)
    correct = sum(r["correct"] for r in rows)
    abstentions = sum(r["actual"] is None for r in rows)
    serious = sum(len(r["fp"]) for r in rows if r["task"] in LINKS)
    return dict(cases=len(rows), correct=correct, accuracy=correct / len(rows),
                abstentions=abstentions, coverage=1 - abstentions / len(rows),
                expected=tp + fn, predicted=tp + fp, tp=tp, fp=fp, fn=fn, serious_false_links=serious,
                precision=tp / (tp + fp) if tp + fp else None, recall=tp / (tp + fn) if tp + fn else None)


def run():
    cases = json.loads(CASES.read_bytes())
    # Include the adapters and shared fixture defaults, which also define the experiment.
    suite = hashlib.sha256(Path(__file__).read_text(encoding="utf-8").encode())
    suite.update(json.dumps(cases, sort_keys=True).encode())
    results, truth = {}, {}
    for case in cases:
        key, data = case["id"], case["input"]
        task = key.split("-")[0]
        if key in results:
            raise ValueError(f"duplicate case {key}")
        lang = data["lang"] if isinstance(data, dict) and "lang" in data else case.get("language", "und")
        actual = predict(task, data)
        results[key] = score(task, lang, case["expected"], actual)
        if task == "confidence":
            bucket = truth.setdefault(actual[0], {"true": 0, "total": 0})
            bucket["true"] += int(data["claim"] == case["mother"])
            bucket["total"] += 1

    def slices(field):
        return {k: metrics([r for r in results.values() if r[field] == k]) for k in {r[field] for r in results.values()}}

    tasks, languages = slices("task"), slices("language")
    return dict(suite=f"v1:{suite.hexdigest()}", results=results, overall=metrics(results.values()), metrics=tasks,
                languages=languages, claim_truth=truth,
                serious_false_link_ids=sorted(k for k, r in results.items() if r["task"] in LINKS and r["fp"]),
                macro_task_accuracy=mean(r["accuracy"] for r in tasks.values()),
                macro_language_accuracy=mean(r["accuracy"] for k, r in languages.items() if k != "und"))


def compare(report, baseline):
    old = baseline["results"]
    if baseline["suite"] != report["suite"] or old.keys() != report["results"].keys():
        raise ValueError("different evaluation suite")
    regressions, improvements = [], []
    for key, row in report["results"].items():
        previous = score(row["task"], row["language"], row["expected"], old[key]["actual"])
        if previous != old[key]:
            raise ValueError(f"inconsistent baseline at {key}")
        if row == previous:
            continue
        # A wrong link withdrawn in favour of abstention still leaves a miss.
        fewer_errors = (set(row["fp"]) <= set(previous["fp"]) and set(row["fn"]) <= set(previous["fn"])
                        and (row["fp"], row["fn"]) != (previous["fp"], previous["fn"]))
        if row["correct"] or fewer_errors:
            improvements.append(key)
        else:
            regressions.append(key)
    report.update(regressions=regressions, improvements=improvements)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, help="also write the JSON report to a new file")
    parser.add_argument("--baseline", type=Path, help="compare a saved report and exit 1 on any regression")
    args = parser.parse_args(argv)
    report = run()
    if args.baseline:
        try:
            compare(report, json.loads(args.baseline.read_bytes()))
        except (KeyError, TypeError, AttributeError, ValueError, OSError) as exc:
            parser.error(f"invalid baseline: {exc}")
    output = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.save:
        try:
            with args.save.open("x", encoding="utf-8", newline="\n") as f:
                f.write(output)
        except OSError as exc:
            parser.error(f"cannot save report: {exc}")
    sys.stdout.write(output)
    return int(bool(report.get("regressions")))


if __name__ == "__main__":
    sys.exit(main())
