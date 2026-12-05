# Family sources and session handoff

The original rodokmen skill keeps three free-text notes per workspace. The engine replaces each with data it already models or with a small addition:

| Original note | Engine equivalent |
|---|---|
| `archivni_dotazy.md`, `zadosti.md` (sources that are not online, letters to archives) | Already covered by the research store (`engine research`: items, sources, requests, events, 30-day follow-up). This change only adds a skill sentence. |
| `udaje_od_rodiny.md` (what the family told us, copies of certificates, gravestone photos) | **New:** records in a family source, with their text kept off the website. |
| `STAV.md` "in progress" section (handoff to the next session) | **New:** `engine report handoff`, built only from existing data. The other parts of `STAV.md` are already in `project.json` → `site` and in the skills. |

## Family sources

### Data model
Family testimony uses the existing record model. Nothing new is added to the canonical format.

- A **family volume** is a volume with `"portal": "family"`. Its `title` names the informant or the collection, for example `"Pavel Zbornik (family testimony)"` or `"Gravestone photos"`. Its `archive` is `"Family"`. Register it with `engine registry upsert volumes`.
- Each interview, certificate copy, gravestone photo or relative's tree is one **record** in that volume, applied with `engine record apply`. Use these record kinds: `interview`, `family_document`, `gravestone`, `family_tree`. `date` is the day the family gave it, `orig_text` holds what was said or the document's text, and `summary` is a one-line description. Photos and scans go through `engine record media` as usual.
- Events cite the record like any other record. Use confidence `fam` for what someone remembers or a relative's tree says, and `doc` for an official document copy read directly (for example a birth certificate).

### Privacy
A family record's text never reaches the website, unless its volume sets `"extra": {"public": true}`.

- During `sync`, a private family record keeps its id, volume, kind, date and title in `records`. Its `summary`, `orig_text` and `translation_text` go into a new table, `private_record_texts(record_id, summary, orig_text, translation_text)`, and are blank in `records`. `SCHEMA_VERSION` goes up, so the next sync rebuilds the database.
- The full-text index stores private text under `entity_type = 'private_record'`. `engine search` finds it. The website's search leaves out `private_record` (`engine/web/src/lib/db.ts`, both `search_fts` queries).
- `engine report record` merges the private text back in, so agents still read it.
- The GEDCOM export reads `records`, so it writes no text for private family records without any change.
- The website shows the record page with its title, date and the facts that cite it, but no text.

### Lifecycle
| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Family volume | `registry upsert volumes` | `report volume` | `registry upsert volumes` again | no | The registry has no delete for any volume today. Not added here; proposed as a follow-up. |
| Family record | `record apply` | `report record` (with the private text) | `record apply` again (the existing guard stops a bundle from erasing fields) | no | The engine has no delete for any record. This change doesn't add a create path, so the missing remove goes to a follow-up instead of being built here. |

## Session handoff

`engine report handoff [--today YYYY-MM-DD] [--json]` prints what the next session needs, read-only:

1. **In progress:** research items with status `probiha` (in progress) or `cekame` (waiting), and every item not closed that has a `next_step`, each shown with its next step.
2. **Overdue requests:** requests sent more than 30 days ago without a reply (from `research.status`).
3. **Recent log:** the last 3 log entries.
4. **Content warnings:** the `content` audit findings with severity `warning` or `error` (lineages ready for a story, sensitive text, empty stories).

At session start, `genealogy-core` runs `report handoff` in place of `research status` and `report log --last 3`. At session end, it records each unfinished thread as a research next step (`engine research event` with kind `dalsi_krok`, creating the item first when needed). That way the next handoff shows it, and nobody keeps a free-text status file up to date.

## Skills
- `genealogy-core`: a "Family sources" section covering the family volume, record kinds, confidence and privacy. The session start and end steps change as above.
- `genealogy-requests`: a source that isn't online (a register only on request, a parish office, a military archive) becomes a research item with that source, not a note in a file.

## Out of scope
- Moving the content of an existing `udaje_od_rodiny.md` or `STAV.md` into the new form. That's a task in each family workspace, done after this merges.
- Record and volume removal (see Lifecycle).
- Web design changes beyond hiding the text.

## Done when
- `engine record apply` on a record in a `portal: "family"` volume, followed by `sync`, leaves `records.orig_text`, `summary` and `translation_text` empty and fills `private_record_texts`. A test covers this, and another covers a volume with `extra.public: true`, whose record keeps its text in `records`.
- `engine report record <id>` shows the private text. `engine search <word from the interview>` finds it.
- The website's search query excludes `private_record` (web test in `engine/web/scripts/db.test.mjs`). The GEDCOM export of a private family record has no `TEXT` line (test).
- `engine report handoff` on a workspace with an in-progress item, an overdue request, log entries and a deep lineage without a story prints all four sections (test). `--json` returns the same data.
- `genealogy-core` and `genealogy-requests` describe the new flow. `uvx --from pytest pytest -q` passes, and so do `npm test` and `npm run smoke:ssr` in `engine/web`.

## Build
Write the failing test first, then the code. Commit after each task with a Conventional Commits message. Use English only in code, messages and docs.

1. **Private family records.** Change sync (`engine/core/db.py`), `report record`, the web search filter and the schema version. Tests: `tests/test_family_sources.py` covers private, public, report, search and GEDCOM. Web: `db.test.mjs`.
2. **Handoff report.** Add `reports.handoff_report(con, root, today)` and the `report handoff` CLI entry. Test in `tests/test_family_sources.py`.
3. **Skills and README.** `genealogy-core`, `genealogy-requests`, and a README line for `report handoff`.
