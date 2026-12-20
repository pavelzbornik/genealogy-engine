# Shared book privacy

Status: approved scope, 20 December 2026. This extends PR #176 (GEDCOM restrictions in books).

## Problem

PR #176 withholds restricted people, but a page-level check of the invented fixture found two gaps.

1. When the importer leaves out a restricted event, the book prints an estimate in its place. A permitted person whose birth event carries `RESN` shows "~1865–1980" in the fan, the pedigree, the generation summary, the lineage legend and the chapter heading. The estimate comes from the reasoner, not from the hidden date. It is still a date standing in for a restricted fact.
2. The book is a private proof. It labels withheld slots ("Protected person", "private"), counts them ("G3 4/4", "Additional protected descendants (1)") and says that restricted people were omitted. Someone the author shares the book with can read the family structure around a restricted person from those clues.

## Decisions

### Restricted events keep a marker, not a value

The importer still leaves out an event that carries `RESN privacy` or `RESN confidential`, and a family event whose family carries one. It now records the event's kind on each person concerned, as `restricted_events` (a sorted list such as `["birth"]`). The marker has no date, place or text. Sync keeps it in `persons.extra_json`, so it survives a rebuild.

Both renditions treat a restricted kind as unknown for that person. A restricted `birth` or `baptism` clears the person's birth date, year, place and estimated birth window. A restricted `death` or `burial` clears the death date, year and place. Nothing derived from those fields prints: no years, no "~" estimate, no generation era, no chapter or legend year.

### Two renditions

`export_book(..., rendition="proof")` is the default and the author's private review. It keeps today's labels, counts and notes, so the author can see what was withheld.

`rendition="shared"` is the file for other readers:

- A withheld person (living or restricted) is removed from every chart and register. Their slot looks like an unknown slot: no name, no label, no colour, no link.
- The ancestors of a restricted person are left out as well. A known grandparent above an empty slot would show that the slot hides someone. The ancestors of a living person stay, since every reader expects a living parent. This is the difference between the two kinds of withholding.
- No counts of withheld people: no generation counts that include them, no "additional descendants" lines, no restriction note in the front matter.
- A lineage whose anchor is not published is left out.

The proof's result reports how many ancestors the shared rendition would leave out, so the author can decide before sharing.

### Clearance

A shared export is blocked when clearance cannot be established. The engine builds the shared HTML and checks it before writing anything. It blocks when:

- a withheld person's name (one that no published person shares), id or anchor appears;
- a proof-only label or note appears ("Protected person", the restriction note, the descendant count lines);
- a chart slot or register row holds a withheld person.

A blocked export writes no HTML or PDF. It raises `SharedEditionBlocked` with the reasons. The reasons name GEDCOM ids and rules, never hidden values. The CLI prints them and exits with status 2.

Clearance covers what the engine generates. It cannot establish that free text, a scan or an image is safe. The shared result says so in `needs_owner_review`.

### Interface, version 1

`engine/core/publication_privacy.py`:

- `PRIVACY_API_VERSION = 1`
- `is_restricted(person) -> bool` and `is_withheld(person) -> bool` (unchanged)
- `restricted_events(person) -> FrozenSet[str]`. It reads `restricted_events` from the mapping, or from its `extra_json` string.
- `clearance_problems(html, withheld, published_names, labels) -> List[str]`. Charts and other renderers can run it on their own output.
- `class SharedEditionBlocked(Exception)` with `.problems`.

`export_book()` gains `rendition` and returns a `privacy` block. `restricted_events` counts restricted event kinds summed over the people in scope:

```json
{"version": 1, "rendition": "shared", "restricted": 2, "restricted_events": 1,
 "left_out_ancestors": 2, "clearance": "passed", "needs_owner_review": ["stories", "images"]}
```

CLI: `export book --rendition {proof,shared}`.

## Out of scope

The website, GEDCOM export, an edit command for `privacy`, the guided publisher, couple charts and any hosting or printing service. Other owners call this interface.

## Done when

1. `pytest -q tests/test_gedcom_privacy.py` passes. It includes a regression that fails on a9a305c: no "~" estimate or year for a person whose birth event was restricted, in any rendition.
2. A shared export of the invented fixture passes clearance. Its rendered pages show no "Protected person", "private" slot label, withheld count, restriction note, restricted name, or ancestor of a restricted person. Permitted relatives who stay keep their dates.
3. A shared export whose project title names a restricted person (a path the text filters do not cover) is blocked, and no HTML or PDF is written.
4. The proof export of the same fixture still shows the labels, the note and `left_out_ancestors`.
5. `uvx --from pytest pytest -q` passes.

## Build

Test first, then code, then commit, for each task.

1. **Restricted-event markers.** `import_gedcom.py` records `restricted_events`. `book_model.py` clears the matching fields at load. `publication_privacy.restricted_events`. Depends on: none.
2. **Shared rendition.** `build_book_model(..., rendition=)` drops withheld people from charts and registers in shared mode, leaves out restricted people's ancestors, drops counts and proof notes, and leaves out lineages whose anchor is not published. `export_book` and the CLI get `rendition`. Depends on: 1.
3. **Clearance and docs.** `clearance_problems`, `SharedEditionBlocked`, the `privacy` result block, and `docs/book-export.md`. Depends on: 2.
