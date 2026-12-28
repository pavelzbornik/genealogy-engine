# Weak parent links and line ends

One wrong parent sends all research above it into another family. The engine stores the evidence of each child-to-parent link, but no report ranks the doubtful ones. `person_computed.derived_status` does not help: it is the best confidence over all of a person's events and links, so a well documented stranger attached by a `prob` link shows as `doc`. No report says where each line stops and whether anyone is working on it either.

Two read-only commands answer this. `report weak-links` says which link to check first. `report line-ends` says where each line stops and why. Both derive everything from existing data and store nothing.

All people in this spec and in the tests are invented. The commands print text, so there is no mock. A web or chart view is out of scope.

## Shared rules

1. **Direct line.** The walk starts at the root person and follows accepted `parent_child` links upward, within the people marked `is_direct_ancestor`. Adoptive links are skipped, as in the ancestor numbering. A person is visited once, so a cycle ends the walk.
2. **Strength of a link.** The best confidence among its evidence, in the ontology's order: `doc`, `prob`, `fam`, `mh`. A link with no evidence, or only `unk`, has the strength `none`.
3. **Links among the living.** When child and parent are both living and the link is `fam` or `none`, the family itself is the source. Both reports treat such links as sound. `weak-links` counts them in one line and never ranks them. Without this rule the first two generations would hide every documented ancestor above them. `prob` and `mh` links among the living are still ranked.
4. **Disputed parents.** Only accepted links count. A disputed parent for the same role is printed as a note beside the link or the line end. The backlog already lists the dispute itself as `conflicting_parent`.
5. **Repeated ancestors.** A person who appears twice is one person with several numbers. They count once in every total.

Both commands take `--json` and `--no-sync` like the other reports. The text is in English, like `report handoff` and `report branches`. Both are private working reports and may name living people, as `report person` does.

## `report weak-links [--json] [--limit N]`

A link is weak when its strength is `prob`, `fam`, `mh` or `none` and rule 3 does not apply.

**Rank.** For each weak link, count the parent and everyone above them, leaving out people whom another route reaches through sound links only. The highest count comes first, then the lowest ancestor number of the child. An ancestor behind two weak routes counts under both, because neither route is sound. A link whose parent and ancestors all have a sound route counts 0 and comes last.

**Summary number.** Ancestors reached through sound links only, out of all known ancestors.

**No evidence.** Links with the strength `none` get their own list after the ranked one, in the same order. They may be many on a first run, and they often need a citation rather than research.

`--limit N` cuts each list. The text shows 20 by default and says how many are left. The JSON is complete unless `--limit` is given, and its totals always cover everything.

```
Ancestors reached through documented links only: 7 of 13

Doubtful links, most dependent ancestors first (3)
  4 ancestors  prob  Karl Alder (K4, p_karl) -> father Josef Alder (K8, p_josef)
                     disputed father: Josef Alder the younger (p_josef2)
  1 ancestor   fam   Jane Birch (K3, p_jane) -> mother Ida Dale (K7, p_ida)
  1 ancestor   mh    Matej Alder (K16, p_matej) -> father Vit Alder (K32, p_vit)

Links with no evidence (1)
  1 ancestor         Tom Birch (K6, p_tom) -> mother Marie Grove (K13, p_marie)

2 links between living people rest on family knowledge and are not ranked.
```

JSON: `summary` (`ancestors`, `documented_only`, `weak`, `no_evidence`, `living_family_knowledge`), `links` and `no_evidence`. Each link has `relationship_id`, `child`, `parent` (each with `id`, `full_name`, `kekules`), `role`, `confidence`, `ancestors_behind`, `record_ids` and `disputed`.

**Backlog.** Each ranked link becomes a P1 item of kind `weak_parent_link`, in rank order, after the date-order findings and before the disputed vital events. Its key is the relationship ID, so `--diff` shows a strengthened link as resolved. All links without evidence become one P2 item of the same kind with their count, so a first run cannot flood P1.

## `report line-ends [--json]`

A line end is a deceased person on the direct line without an accepted father or without an accepted mother. An adoptive parent does not fill the place. Each person is listed once with all their numbers. Living people with a missing parent are only counted.

Each end shows:

- the missing parent or parents, and for each whether `person unnamed-parent` marks it, with the record that leaves the parent out;
- a disputed candidate for the place, if there is one;
- the weakest link between this person and the root. With several routes, the route whose weakest link is strongest counts. Among equally weak links on it, the one nearest the root is shown, because more depends on it;
- every research item linked to the person: ID, title, status, closing reason and next step;
- the searches logged for the person: how many name them by ID, how many only match the name, and the date and outcome of the latest. The JSON lists them all. Audit entries, such as a privacy change, are not searches and are left out.

**Order.** Four groups, and inside each the lowest ancestor number first:

1. no research item;
2. an open item;
3. only closed items;
4. every missing parent is marked as unnamed. These ends are explained and need no item, so they come last even without one.

The report shows every linked item, because the data does not say whether an item is about the parents.

Items are read the way `report handoff` reads them, by replaying the research events. The `research_items` table has the replayed status, but not the closing reason or next step that an event set.

```
Line ends: 8 (5 without a research item, 1 open, 1 closed, 1 unnamed in the records)

No research item
  Ida Dale (K7, p_ida): father and mother missing
    weakest link to the root: fam, Jane Birch -> mother Ida Dale
    searches: none
  Matej Alder (K16, p_matej): mother missing
    weakest link to the root: prob, Karl Alder -> father Josef Alder
    searches: 2, latest 2026-11-02 not_found; 1 more by name only
  ...

Open item
  Adam Birch (K12, p_adam): father and mother missing
    weakest link to the root: none, all documented
    item Q7 (waiting for a reply): Baptism of Adam Birch
      next: read the Milltown register for 1801 to 1805
    searches: 4, latest 2026-12-01 limited

Only closed items
  Eva Frost (K17, p_eva): father and mother missing
    weakest link to the root: prob, Karl Alder -> father Josef Alder
    item Q3 (closed, sources exhausted): Parents of Eva Frost
    searches: 6, latest 2026-10-14 not_found

Parent unnamed in the records
  Vit Alder (K32, p_vit): father and mother missing, both marked as unnamed (record r_vit)
    weakest link to the root: mh, Matej Alder -> father Vit Alder
    searches: none

0 living people on the direct line also lack a parent.
```

The text spells out statuses and closing reasons in English. The JSON keeps the stored codes, such as `cekame` and `vycerpano`.

## Not included

- No filter for one line or place. `--json` covers that until someone needs it.
- No judgement about whether an item or search covered the right question.
- No stored field, no schema change and no write.

## Errors

A workspace without a root person, or whose root is unknown, exits with code 2 and a message that names `root_person_id`. The backlog has more to report than these links, so it leaves the kind out instead. A negative `--limit` is refused. Empty results print one line and exit 0.

## Done when

- `report weak-links` on the invented family above prints that ranking and `7 of 13`.
- `report line-ends` on the same family lists the eight ends in the four groups shown.
- Tests cover a repeated ancestor with one sound route, a repeated ancestor with two weak routes, an adoptive link, a disputed parent, `fam`, `mh` and missing evidence among the living, a cycle, and a missing root.
- `report backlog --kind weak_parent_link` lists the ranked links in P1 and one grouped item in P2.
- `docs/research-tracking.md` has a section on both commands.
- `uvx --from pytest pytest -q` passes.

## Build

Each task starts with failing tests and ends with a commit. Tasks 1 and 2 are the first PR. Task 3 is the second PR and builds on the first.

1. **Weak links.** `engine/core/reports.py`, `engine/__main__.py`, `tests/test_line_reports.py`, `docs/research-tracking.md`. Depends on: none.
2. **Backlog kind.** `engine/core/backlog.py`, `tests/test_backlog.py`. Depends on: 1.
3. **Line ends.** The files of task 1. Depends on: 1.

`engine/skills/` belongs to another change. The first PR's description carries the sentence proposed for `identity.md`.
