"""Research queues built from accepted events in a read-only projection."""
from collections import defaultdict
import json

from ..it.rubrica import FIRST_CLASS, LAST_CLASS
from .europe import canonical, key, lookup


def events(db, place, country, start, end, kinds, district=None):
    """Include explicit places and address-only events, never incidental mentions."""
    for row in db.execute("""
        SELECT DISTINCT p.id AS person, p.surname, p.given_name, p.sex,
          e.id AS event, e.year, e.year_end, e.precision, e.kind, e.occupation,
          a.label AS address, l.name AS place, l.country, l.extra_json, l.id AS place_id,
          EXISTS(SELECT 1 FROM event_evidence v WHERE v.event_id=e.id AND v.record_id<>'' AND v.confidence='doc') AS documented
        FROM persons p JOIN event_participants ep ON p.id=ep.person_id
        JOIN events e ON ep.event_id=e.id
        LEFT JOIN addresses a ON a.id=e.address_id
        JOIN places l ON l.id=coalesce(e.place_id,a.place_id)
        WHERE e.status='accepted' AND (ep.role='principal' OR
          (e.kind='residence' AND ep.role='resident') OR
          (e.kind='marriage' AND ep.role IN ('bride','groom','spouse')))
        ORDER BY p.id,e.year,e.id
    """):
        if row["kind"] not in kinds or (row["country"] and row["country"].lower() != country):
            continue
        if place and key(canonical(row["place"])) != key(canonical(place)):
            continue
        year = row["year"]
        lo = None if row["precision"] in ("before", "approx") else year
        hi = None if row["precision"] in ("after", "approx") else row["year_end"] or year
        if (start and hi and hi < start) or (end and lo and lo > end):
            continue
        item = dict(row)
        extra = json.loads(item.pop("extra_json"))
        item["region"] = extra.get("region", "")
        if district and key(district) not in {key(item["region"]), key(extra.get("district")),
                                              key(extra.get("okres")), key(item["place_id"])}:
            continue
        yield item


def searches(db, city):
    terms = {
        "Praha": ("polic", "konskrip", "prihla", "soupispraz", "diginacr"),
        "Wien": ("lehmann", "meldezettel", "meldeunterlagen"),
        "Introd": ("denombrement", "12249624", "censimento"),
        "Trieste": ("foglidi", "scartissimi"),
    }
    found = defaultdict(set)
    mentions = defaultdict(set)
    for row in db.execute("""
        SELECT DISTINCT p.person_id, l.id, l.text, l.volume_id, v.title, v.portal, p.role
        FROM search_log_persons p JOIN search_log l ON l.id=p.log_id
        LEFT JOIN volumes v ON v.id=l.volume_id ORDER BY l.id
    """):
        text = key(" ".join(str(x or "") for x in tuple(row)[2:-1]))
        if any(t in text for t in terms.get(city, ())):
            target = found if row["role"] == "searched" else mentions
            target[row["person_id"]].add(row["id"])
    return found, mentions


def residence(args, db):
    city = canonical(args.place)
    result = lookup(args.cmd, args.place, args.start, args.end, "residence", args.district)
    census = lookup(args.cmd, args.place, args.start, args.end, "census")
    if census["sources"]:
        result["sources"].extend(census["sources"])
        result["gaps"] = census["gaps"]
    sources = result["sources"]
    if args.draft:
        if not sources:
            raise ValueError("Local series unknown. Verify the archive before drafting.")
        drafts = []
        for row in sources:
            start = max(args.start or 1, row["start"] or 1)
            end = min(args.end or 9999, row["end"] or 9999)
            drafts.append(f"Spett.le Archivio, vorrei consultare {row['reference']} ({row['url']}) "
                          f"per {city}, anni {start}–{end}, per [nome e cognome, indirizzo]. "
                          "Quali unità sono conservate? Potreste indicare modalità e costi per una copia? "
                          "Grazie, [firma]")
        result["draft"] = "\n\n".join(drafts)
    if db is None:
        return result
    prior, mentions = searches(db, city)
    people = {}
    kinds = {"residence"}
    if args.cmd == "it" and sources:
        kinds.update(("birth", "baptism", "marriage", "death"))
    for event in events(db, city, args.cmd, args.start, args.end, kinds, args.district):
        year = event["year"]
        if event["kind"] != "residence" and (not year or not any(
                (r["start"] or 1) <= (event["year_end"] or year) and year <= (r["end"] or 9999)
                for r in sources)):
            continue
        pid = event["person"]
        person = people.setdefault(pid, dict(person=pid, events=[], missing_evidence=[],
                                            prior_searches=sorted(prior[pid]),
                                            mentions=sorted(mentions[pid] - prior[pid]),
                                            history="possible search" if prior[pid] else "unknown"))
        person["events"].append(event)
        if not event["documented"]:
            person["missing_evidence"].append(event["event"])
    result["people"] = list(people.values())
    return result


def military(args, db):
    result = lookup("it", "Ivrea", args.start, args.end, "military")
    result.update(people=[], uncertain=[], place=args.place, district="Ivrea",
                  note="Birth class only. Check the rubrica and request the service record by matricola.")
    seen = set()
    for row in events(db, args.place, "it", args.start, args.end, {"birth"}, args.district):
        if row["sex"] == "F":
            continue
        year = row["year"]
        region = key(row["region"])
        if canonical(row["place"]) not in ("Ivrea", "Introd", "Aosta") and region not in (
                "valledaosta", "valledaoste", "valleedaoste", "valledaostavalleedaoste"):
            result["uncertain"].append(dict(person=row["person"], reason="Verify district"))
            continue
        token = (row["person"], year)
        if token in seen:
            continue
        seen.add(token)
        initial = key(row["surname"])[:1].upper()
        if (row["sex"] != "M" or not year or not FIRST_CLASS <= year <= LAST_CLASS or not initial
                or row["precision"] in ("before", "after", "approx", "range")):
            result["uncertain"].append(dict(person=row["person"], reason="Check sex, surname or birth class", year=year))
            continue
        result["people"].append({"person": row["person"], "class": year, "initial": initial,
                                 "uncertain_class": row["precision"] in ("about", "unknown"),
                                 "event": row["event"], "lookup": f"it rubrica {year} --letter {initial}"})
    return result
