# Workspaces, merge drivers, and regional CLI tools

This guide covers concurrent Git research branches, workspace folder migration, family branches, and regional CLI commands.

## Working from the engine checkout

Keep the engine and family repositories side by side as in the [quick start](../README.md#try-the-sample-tree). Run these commands from the engine directory. Where a guide uses `python -I -X utf8 -m engine` or `genealogy-engine`, use `python -m engine` from this checkout and point `--root` at your workspace. Python's isolated mode (`-I`) expects an installed module.

```sh
python -m engine --root ../my-family-tree sync
python -m engine --root ../my-family-tree check --main-only
python -m engine --root ../my-family-tree audit --section links --section content
python -m engine --root ../my-family-tree export gedcom -o ../my-family-tree/work/tree.ged
```

`sync` refreshes `work/engine.sqlite` from the JSON and JSONL files. Run it after an engine upgrade. The database uses SQLite FTS5 for search. The reasoner combines [core rules](../engine/ontology/core.json), regional rules and workspace exceptions to check dates, lifespans and roles.

Run `python -m engine --root ../my-family-tree skills sync` after changing `adapters` or upgrading the engine. Commit the updated skills with the new engine version. With `hook install`, the pre-commit hook rejects stale skills when a commit changes the engine version or stages skills. Other commits get a warning.

## Family website

The [Astro app](../engine/web/) requires Node.js 22.23.4 or later and reads the database through the built-in `node:sqlite` module. It supports English, Czech and French, including dates in the French Republican calendar (1792–1805). Profiles keep disputed events separate from accepted milestones. When sources agree on the same event, the profile groups their wording and links. The person's timeline and map distinguish events in their own life from mentions in someone else's records.

See the [website guide](../engine/skills/genealogy-web/SKILL.md) for local preview (`npm run build:ssr`) and static builds with Pagefind search (`npm run build:static`). Netlify Edge can restrict access to personal invitations. Use `invites add|list|rename|renew|revoke` to manage them.

`deploy netlify` rebuilds invite-only sites and their [PDF books](book-export.md#netlify-deployments) for every draft or production deployment. Open sites use the existing static build. Supply `NETLIFY_AUTH_TOKEN` and `NETLIFY_SITE_ID` through the workspace's `.env` so each family site uses its own account. Run under `op run --env-file .env -- ...` for `op://` references.

## Merging concurrent research branches

Several research threads can push to the same workspace branch. `merge-driver install` adds merge attributes to the workspace's `.gitattributes` and registers three Git merge drivers in `.git/config`. `init` runs it for you, but every new clone needs it once because Git does not copy `.git/config`.

```bash
python -I -X utf8 -m engine --root ./my-family-tree merge-driver install
```

- `genealogy-json` merges `project.json` and `data/**/*.json` key by key, down into nested objects, and merges lists of objects by `id`.
- `genealogy-jsonl` merges `data/**/*.jsonl` logs by appending the other side's new rows. It refuses when a side rewrote or removed an existing row, or when both sides added the same `id` with different content.
- `genealogy-news` merges `data/news.md` and `data/novinky.md` entry by entry inside each `## <date>` section, so entries both sides added are all kept.

Git keeps the path of the Python that starts the drivers, for all worktrees of the clone. The install registers one that stays: the Python below a virtual environment or uv, or the system's. It refuses when it finds only one in a cache, a temporary folder, or a virtual environment. A registered Python that still works is left alone, and running the install again replaces one that doesn't. The workspace must be the top of its repository. For a workspace that is meant to be a subfolder, add `--subfolder`.

If a driver can't start, the file gets both sides with conflict markers and a message, and Git stops. Don't `git add` such a file. Run `git rebase --abort` or `git merge --abort`, then `merge-driver install` with the system's Python, and start again. `hook install` adds a pre-commit check, and `prepare-commit-msg` and `pre-rebase` hooks that stop a commit or a rebase, `git rebase --continue` included, while a driver can't start. `check` and `sync` report a registered Python that is gone, doesn't start or won't last, drivers that an older engine registered, and a clone without registered drivers. In such a clone Git merges line by line and leaves markers even in the logs.

When both sides changed the same key, row, or entry differently, the driver prints the keys involved, leaves conflict markers in the file, and Git stops the merge or rebase. It never picks a side on its own.

## Workspace folder names and migration

A workspace made by `init` uses `work/`, `sources/`, `crops/`, `documents/`, and `data/news.md`, and `project.json` sets `"layout": "english"`.

A workspace made before that keeps `pracovni/`, `zdroje/`, `vyrezy/`, `dokumenty/`, `data/novinky.md`, `data/fary.json`, and the other Czech file names in the table, and the engine and web keep using them. To move one to the English names, back it up, commit everything, then run:

```bash
python -I -X utf8 -m engine migrate --dry-run
python -I -X utf8 -m engine migrate
```

| Old name | New name |
| --- | --- |
| `pracovni/`, `zdroje/`, `vyrezy/`, `dokumenty/` | `work/`, `sources/`, `crops/`, `documents/` |
| `data/novinky.md` | `data/news.md` |
| `data/pribeh.md`, `data/pribehy/` | `data/story.md`, `data/stories/` |
| `data/zajimavosti.md` | `data/curiosities.md` |
| `data/fary.json` | `data/parishes.json`, with English keys |
| `data/pozvanky.json` | `data/invites.json`, with English keys |

`migrate` also rewrites the rules in `.gitignore` and `.gitattributes` for the renamed paths, and path values in `data/` and `project.json` that name a moved file, such as the book's `omit_stories`. Website addresses stay the same. When `data/pozvanky.json` is not in Git, the new `data/invites.json` is not staged.

The old module and command names (`slusne.py stav`, `fary.py zapis` ...) keep working until every known workspace has moved over.

## Importing a tree from another program

`import gedcom PATH` reads a GEDCOM 5.5 or 5.5.1 file, a folder holding one, or a ZIP of one. It replaces the workspace's people, relationships and events, so run it in a new workspace (`init`) unless that is what you want, or add `--merge`. Nothing is fetched from the network.

- Each `0 @S1@ SOUR` becomes a volume with `portal: "gedcom"` and `kind: "external_tree"`. It names a source the other researcher used, and proves nothing by itself.
- Each distinct source and `PAGE` becomes a record with `extraction_state: "cited"`: cited by the other researcher, not read in this workspace. Events cite it with the confidence `QUAY` gives (3 `doc`, 2 `prob`, 1 `fam`, otherwise `mh`). A citation on a person rather than an event links the person through `legacy_record_links`. Reading the entry and running `record apply` makes the record `complete`.
- Cited records stay private, like family volumes, until you review a volume and mark it public: `registry upsert volumes <volume_id> '{"extra":{"public":true}}'`. Until then the book's source register and the website leave them out: the website shows no title, date, text or source details for them, and `report record` shows them only to you. `registry show volumes` shows the source as imported.
- Julian dates such as `@#DJULIAN@ 5 FEB 1700` and dual years such as `5 FEB 1750/51` keep their full wording in `date.orig_text`. Their precision is `unknown` and their numeric date fields stay empty. Only the living-person check uses the possible years, allowing for a change of year. French Republican dates still convert to Gregorian dates.
- A full GEDCOM export repeats these event dates when they contain a single year, month and year, or day, month and year in GEDCOM syntax. It accepts the qualifiers `ABT`, `BEF`, `AFT`, `CAL` and `EST`. Dates with extra words or ranges stay in the workspace. The `web` and `private` exports omit these text-only dates. Check the original file for dates imported before this change.
- Shared notes (`1 NOTE @N1@`) are resolved into the person's notes.
- Photos are never copied in on their own. Name each one with `--approve-media` (its path inside the folder or ZIP). Approved photos are copied unchanged to `documents/` and stay off the website until you set `"private": false` on their `documents.json` entry. Links to files that are missing, outside the folder, remote or not JPEG, PNG or WebP are reported, never opened. A plain `.ged` opens nothing next to it: pass the folder or ZIP to include photos.
- People, events and families under a privacy `RESN` contribute no citations or photos.
- Of sources, records and documents, importing again without `--merge` replaces only what an earlier import wrote (ids starting `ged_`).
- Importing a masked GEDCOM export (one whose individuals carry a living or protected placeholder label) is refused on an existing populated workspace, whether replacing or merging, so real names and events are never overwritten or duplicated.

`--merge` adds the file's people, relationships and events and leaves everything already in the workspace as it is.

- It refuses the import, and names the IDs, when a person or relationship ID in the file is already in use. A person's slug or legacy ID counts too, and so does an ID that existing relationships, events or record links use for a missing person. A new workspace already holds its root person, usually `I1`, so import the first file without `--merge`.
- Volume, record and document IDs come from the file name. To merge a second file with the same name, rename it first.
- `project.json` stays as it is, root person and lineages included, so `--merge` refuses `--root-person`. Only a project without a root person gets one from the file.
- An existing place is used when its name or one of its aliases is exactly the file's place text. Any other text gets a new place, such as `pl_millbrook-2`. Join duplicates afterwards with `registry merge places <keep_id> <drop_id>`.

A refused import writes nothing. If any import fails partway, with or without `--merge`, the engine puts the workspace's files back.

The output's `fidelity` key, also saved to `data/gedcom-import.json`, counts what was read, mapped, skipped and flagged for sources, citations, notes, media and other tags, and lists every tag the importer does not keep. The publishing command reads the same report. After `--merge`, the saved file also holds the reports of the earlier imports under `earlier`, newest first.

## Exporting a tree to GEDCOM

`export gedcom` supports three privacy profiles: `web` (the default when `living_policy.gedcom_redact_living` is true), `private`, and `full`.

- `web` masks every living person using the project locale (`Žijící osoba`, `Personne vivante`, or `Living person`), replaces their xref with an opaque sequential ID, omits their sex, dates, notes, FamilySearch ID, sources, and media, and leaves out records linked to any living person. Family links (`FAMC`, `FAMS`, `FAM`) stay so deceased relatives remain connected. The website GEDCOM download follows the same masking rules. It holds names, vital events, places and FamilySearch IDs, and no notes, records or files, so the check below does not run there.
- `private` masks living people and anyone deceased within 30 years (`Chráněná osoba`, `Personne protégée`, or `Protected person`). It checks each accepted death of that person separately. A death between 1995 and 2000 keeps the person masked through 2029, even if another record gives 1995. "About 1995" allows ten years either way, so this mask ends in 2035. "After 1995" gives no latest year. For open or undated deaths, the mask stays unless the person's own accepted events rule out a recent death. A relative's dates or a mere mention cannot do that. Conflicting birth or death bounds keep the mask in place. The maximum lifespan includes a spare year for a late birthday, so a birth in 1881 allows a death in 1997.
- `full` (or `--no-redact`) turns off the living and recent-death rules for the owner's archive. All three profiles respect explicit restrictions on people and events.

### Texts that name a withheld person

Masking a person does not change what others wrote about them. `web` and `private` therefore check every text they write: person notes, the part of a name in parentheses, event details and roles, dates that could not be read, places, addresses, organisations, volumes, and the title, date text, scan, summary, translation and link of each record. When a text names someone the profile withholds, the command writes no file, lists the entries and exits with status 2. In Python, `export_gedcom` raises `SharedEditionBlocked`, as the [shared book](book-export.md#proof-and-shared-renditions) does. A file from an earlier export stays as it is, so check or delete it.

The answer starts with counts and shows the ten people with the most findings:

```json
{
  "clearance": "blocked",
  "summary": {"findings": 41, "texts": 12, "withheld_people": 3, "only_given_name_and_birth_year": 2,
              "older_than_the_person": 310, "about_a_published_namesake": 95, "reviewed": 0},
  "fields": {"person notes": 33, "record summary": 8},
  "kept": {"the date of the record is not understood": 5, "the entry does not have the name as often": 3},
  "people": [{"id": "I9", "findings": 30, "texts": 4, "same_name_as": ["I2"], "for_example": "person I4, notes"}]
}
```

`kept` says why the date of a record did not settle its findings, so a missing date or birth year can be worth adding. `for_example` names an entry to edit, and `people` the withheld person. Up to 20 findings are also listed one by one under `problems`. Remove or reword the texts and export again.

#### Reviewing the findings

`same_name_as` lists published people with the same full name. A text about them is not a leak, but only a reader can tell. Get every finding in a file:

```bash
python -I -X utf8 -m engine export gedcom -o tree.ged --findings work/findings.json
```

The file groups the findings by withheld person and shows each text once with all the entries that contain it. It holds names of living people, so keep it private and out of version control. The command does not replace an existing file without `--overwrite`, because the file may hold your marks.

Set `"reviewed": true` on a text that means somebody else, or on a person when that is true for all the texts listed there. Then store the marks:

```bash
python -I -X utf8 -m engine export gedcom --mark-reviewed work/findings.json
```

They go to `data/gedcom-review.json` as codes without names or texts. A code covers one text in one place and one withheld person. A mark on a person is stored as the codes of the texts it showed. After an edit the export asks about that text again, and it asks about new texts and about the same words in another entry. It also asks again when another field written beside the text, such as the date after a title, says more about the person. To take all decisions back, delete the file. Codes under `gedcom_reviewed_texts` in `project.json` still count.

#### What the check finds

The check ignores case, accents and punctuation. It finds:

- the given name with the surname or maiden name, in either order, also with one word between them. With the surname first that needs a comma, as in "Novák, Ing. Pavel". Another given name directly in front makes it somebody else ("Pierre Louis Dupont" is not Louis Dupont), and so does a comma or another surname between two people ("Jean Petit, Claude and ...");
- a given name of several parts, such as Jean-Claude or Jean Claude, with all its parts or their initials in capitals: "Jean Claude Moss", "J.-C. Moss", "Jean-C. Moss";
- the full name and the recorded `name_variants`;
- the first given name within 40 characters of the birth year. It skips a given name inside the full name of a published person when the number is said to be something else, as in "scan 1938" or "a tree of the year 1938", and no word or sign nearby speaks of a birth;
- in a workspace with the `cs` locale, common Czech case endings, such as "Pavla Nováka". A surname has to agree with the person's sex: "Jana Nováka" is Jan, not Jana Nováková.

A register entry from before a person's earliest possible birth cannot mean them, so the export does not ask about it. `older_than_the_person` counts these cases. This needs all of the following:

- The record is an official entry such as a baptism, a marriage or a census. It is not a photo, a letter, an interview, an index or a source cited from an import, and its volume is not a family document or tree.
- Its date gives a latest year. "1849-57", "an X" and "about 1850" do. "After 1850" does not. When the engine does not understand the wording, as in "mil huit cent vingt", it trusts the ISO date of the record: a full day as it is, a month or year with ten spare years. The same goes for an ISO date without a date text. Wording that leaves the end open, such as "et suivants", gives no year.
- The person has an earliest birth year, and no event or record names them before it. Without a recorded birth the engine's estimate counts, less one year. It rests only on hard limits: a highest age of 115, and the ages at which the recorded parents and children can have been parents or born.
- The text has no year from that birth on. A marginal note can be a century younger than the entry.
- A title or summary is written today, so the transcription must contain the name as often. A title also passes when it has only words for an act and a family relation, names, places and numbers, as in "Baptism of Ann Moss, daughter of Jan Moss". One other word, as in "copied by Ann Moss", keeps the finding.

The date of an event or a person does not count for notes and event details, because those are written later.

A published person with the same name explains it too, whatever the date and kind of the record. `about_a_published_namesake` counts these cases. The published person must be linked to the record, or be the one whose note it is, and each of them explains one mention. The finding stays when something fits only the withheld person:

- within 120 characters of the name, a year that is later than the record and the published person's death and that the withheld person can have lived in, or the withheld person's own birth year;
- within four words of the name, a word that speaks of a descendant, a copy or today, such as "grandson", "copied" or "now". In a note, also "son", "father" and the like in front of the name;
- anywhere in the text, a recorded place or relative of the withheld person that the published one does not have.

Three things get through: a marginal note without a year in figures, a title or summary that repeats the name of an old namesake but means the living person, and a remark about the living person that none of these signs gives away. The name itself is then already in the file as the published person's.

For "Jean-Claude Moss" the check does not report "Jean Moss" when a published person has that first name and surname, unless the birth year stands nearby. If people call him Jean Moss, record that in `name_variants`. A middle name on its own ("Claude Moss") needs a variant too.

Two given names side by side read as one person. In "Viděl Pavel Karla Nováka" (Pavel saw Karel Novák) the check therefore misses a living Karel Novák.

It cannot find a given name on its own, a nickname that is not in `name_variants`, a description such as "his eldest grandson", a misspelling, or a name inside a picture. It does not check a published person's own name outside parentheses. Read the notes yourself before you give a file away.

IDs of records and documents become source IDs and file names. When one holds a withheld name, the export uses a neutral ID instead and does not stop. The `full` profile runs no check, so its notes can name people with a restriction.

If anyone has a restriction, even a full GEDCOM export leaves out data. Back up the workspace's own data files to keep a complete copy. The private key for page addresses needs a separate backup.

## Large-print sheets

Each profile of someone who is not living has a link "Print a large sheet". It opens a page made for paper: photo, family, life, and three lines for what a relative remembers. The browser prints it or saves it as a PDF, always on one A4 page.

- The text is 16 pt, the notes are 12 pt, and neither ever shrinks. When there is too much, the page leaves out other events first, then sets the children in two columns, makes the photo smaller, shortens the list of children, and last drops later facts.
- Living relatives are left out, also on a site that shows them, and the sheet says so. A photo that is linked to a living person is not used. Read its caption before you print, because the site can't judge what you write.
- The photo is the first one linked to the person in `documents.json`.
- With a contact address in `project.json` (`site.contact.email`), the sheet asks to write there. Otherwise it asks to give the sheet back to the family.

## Living-person policy (`living_policy`)

`living_policy` in `project.json` sets who counts as living and what the website, its search, GEDCOM exports and books show of them:

```json
"living_policy": {
  "presumed_dead_after_years": 100,
  "show_on_web": false,
  "gedcom_redact_living": true,
  "sensitive_organizations": {
    "health": "hide",
    "religion": "hide",
    "union": "hide",
    "party": "hide"
  }
}
```

- `presumed_dead_after_years` decides who counts as living when nobody has recorded a death or set `person living` by hand. A person with a birth year is living until that many years have passed. A rough birth date counts by its latest possible year: "between 1920 and 1930" by 1930, "before 1930" by 1930 and "about 1920" by 1930, ten years on. "After 1920" has no latest year. For a person without a birth year, or with only an "after", the engine works out the latest possible birth year from their records, parents and children, and counts them as living if it falls inside the period. When that gives no limit, they count as living if a record from the period names them, or if a parent or partner could have been born inside it. A person with none of this evidence counts as not living, so mark them with `engine person living <id> true` if you know better.
- `show_on_web` decides whether the website shows living people, live and in a static build. Only `true` shows them. With `false`, any other value or no setting they are hidden, as [described below](#hiding-living-people-on-the-website). A new workspace starts with `false`. It also decides whether the [personal edition](book-export.md#website-downloads) of the books exists. Both editions leave living people out of their registers either way.
- `gedcom_redact_living` masks living people in the GEDCOM file, also in the one visitors download. With `show_on_web` off the download masks them whatever this says.
- `sensitive_organizations` sets per-category visibility (`"show"` or `"hide"`) for roles of living people in organisations whose category is `health`, `religion`, `union`, or `party`. When missing or unset, every category defaults to `"hide"`.
- Under `"hide"`, the role and any organisation or record tied only to living participants are omitted from person pages, source pages, organisation pages, place and house pages, lists, search, news, and GEDCOM (including `--no-redact` exports). Deceased people are unaffected.
- Under `"show"`, the organisation, event role, source title, and direct register link (when one exists) display normally. All four categories (`health`, `religion`, `union`, `party`) follow the same rule and default to `"hide"` unless changed explicitly.
- Existing workspace-specific approval keys (such as `citlive_schvaleno`) are left untouched.

### Hiding living people on the website

With `show_on_web` off, everyone who counts as living keeps their place in the ancestor list, trees, fans and family pages as "Living person" (`Žijící osoba`, `Personne vivante`). The placeholder has no name, dates, photo or link, and the person's own address gives no page. Relatives' pages, lists, maps, the calendar, posters, the GEDCOM download and the search leave them out or show the placeholder. The rest of the site changes with them:

- A record that names a living person disappears with its scan, also for the deceased people in it. In a tree with many recent records that can be a large part. The same goes for documents, research questions and log lines about them.
- Their own events disappear. An event they share with someone deceased stays on that person's page with its date and place, without the living person and without its free text.
- An organisation, house or place known only through living people has no page. Neither does a town or region when that is true of every place in it.
- If the start person is living, the fan and the family tree open on "Living person". The home page has no profile of its own and stays, with the site's name and texts.
- A finished fan poster in the workspace (`plakat-vejir.png`) is not used, because nobody can check who is on it. The site draws its own.
- Books and posters stay online after the next print. The general edition does not name living people in its registers. It can still print the date and the scan of a record about one, so read it before you offer it for download.

The site can't judge what you write. Stories, news, notes, transcriptions, captions, titles of volumes, place and house histories, and the site's name, introduction and contact in `project.json` appear as they are, so take names of living people out by hand. A link to a living person's page becomes plain text. To find the texts that name one person, run `person privacy <id> restricted --dry-run`, which changes nothing, and read `mentions`. A picture that belongs to no record or document is not checked either.

Three kinds of text are checked for names: research log entries, side cards on profiles, and finished maps and trees of older branches. An entry, card or map that has the full name of a hidden person is left out, and a node of an old tree becomes the placeholder. Capitals, accents and spacing don't matter: `PETRA  MOSS`, a name broken over two lines and `Zofia Sverakova` for Žofia Švéráková all count. An ID or page name counts only as it is written, because an ID can be an ordinary word.

The check has limits:

- It finds whole names only. It misses a reversed name (`Moss Petra`), another case ending in Czech (`Petry Mossové`), a nickname, a first name or surname alone, and another kind of apostrophe or hyphen.
- It can't tell namesakes apart. A log entry, card or map about someone deceased goes when a hidden person has the same full name, also when only accents differ, such as Jana Hora and Jana Hořá. The deceased person's own page stays.

A visitor can still see that there is a living person at that place in the tree, and what relatives' own pages say about themselves. The [page addresses](#page-addresses-of-hidden-people) of families with a living parent change, and a server that cannot write needs one build with write access first. While someone is hidden, the first page after each change of the data can take a few seconds.

To see what visitors see, set `show_on_web`, run `sync` and open the site. A static site changes with the next deploy, and an earlier deploy keeps the pages it had. To hide a single person on a site that shows living people, use the mark below.

### Hiding one person

`living_policy` decides about groups. When one person must not appear, whatever it says, mark them:

```bash
python -I -X utf8 -m engine person privacy <id> restricted --reason "..." --dry-run
python -I -X utf8 -m engine person privacy <id> restricted --reason "..."
python -I -X utf8 -m engine person privacy <id> default      # lift it
```

In a batch the step is `{"op": "person privacy", "person_id": "...", "privacy": "restricted", "reason": "..."}`.

- The mark wins over every setting, for living and deceased people. The website, its search and the static build leave the person out, and so do books and GEDCOM. In a tree a neutral "Private person" keeps their place, without name, dates, link or real id.
- Records that name them disappear from the site too, with their scans, also for the other people in them. So do their own events, and organisations known only through them.
- Books that hold them go offline until the next build.
- The answer lists the texts that contain the name (`sure`) or parts of it (`unsure`): stories, news, notes, records that are not linked to them. No rule can judge those, so edit them by hand.
- A visitor can still see that there is a parent, partner or child at that place in the tree, and what other people's pages say about themselves.
- Images can stay in a visitor's browser for an hour. A published static site changes only with the next deploy.
- While someone is marked, the first page after each change of the data takes a few seconds, because the site then makes its filtered copy.
- A merge keeps the mark when either person has it. `merge undo` gives both people back as they were.
- The reason stands in the research log, which never shows that line on the site.

`restricted_events` on a person, for example `["birth"]` from a GEDCOM import, hides only that kind of event with its date, place and record.

### Page addresses of hidden people

If an ID contains a restricted year, the site gives the page a new address. So it does when a relative's ID or page name contains the ID or page name of a hidden living person, such as `eva_brook-son` or `eva-brook-son`. A deceased namesake keeps an address made of their own name. A family page with a hidden parent also gets a new address, separate from the placeholder in the tree. If every parent is hidden, the page stays only when a child is visible. A branch page named after a hidden founder gets a new address as well. Old addresses that name a hidden person stop working.

The first build or server that needs one of these addresses creates `.person-url-key` in the workspace's private work folder. When you set `GENEALOGY_ENGINE_DB`, the key sits beside that database. Invite-only deployments always reuse the workspace key even though each build starts with a fresh database. For a read-only server, build once with write access first. Without the key the site refuses to generate the person and family addresses. A build stops as well when it needs the address of such a branch page. A read-only live server logs a warning instead and uses a temporary branch address, which differs between workers and after every restart. A hidden parent's relatives can still open their own profiles unless they also need a replacement ID.

Keep the key away from site visitors. With the key and a guessable ID pattern, someone could try each year and identify the one that produces the published address. Store the key separately from the data-file backup and restore it on every server that builds or serves the site. Restoring only the data files changes these addresses on the next build and breaks existing bookmarks.

## Family branches

The engine works out every lineage's branches from the relationships each time it builds the database. The website section, the branch pages, the [branch tree chart](couple-chart.md#branch-tree) and the [book page](book-export.md#family-branches-page) all use the result, so adding a child to a side branch updates them without an edit to `data/branches.json`.

On a screen wider than 820 px the website always shows the names of the direct line and of everyone with two or more children, where there is room. The other names appear on hover. A phone shows no names on the drawing.

- A person belongs to a lineage when their birth surname is one of its spellings. The spellings come from the lineage's entry in `surnames.json` and its `forms` in `project.json`. When both are empty, the anchor person's birth surname is used. Case and accents are ignored. Nothing else is guessed, so list every variant, feminine forms included.
- The direct line runs through the anchor person's ancestors of that name. A child of someone on the line who is not on it themselves starts a side branch with all descendants of that name. A child without descendants is drawn but does not count as a branch.
- Any other connected group of two or more people of the name is an unlinked family.
- Only `accepted` relationships count. A link with confidence `prob` makes its branch probable, and so does a probable link lower on the line.

`data/branches.json` keeps what only a person can write: the name, slug, texts, stories and the open question. An entry belongs to the branch that contains one of its `founder_ids`. If several entries match, the one whose founder is nearest the start of the branch names it, and the others keep their own pages as parts of it. The counts, years, tree and `relation_type` stored in a matched entry are ignored. An entry without founders keeps its page with the stored data and stays out of the drawing. A branch without an entry gets a name from its founder.

```sh
python -I -X utf8 -m engine --root ./my-family-tree report branches
python -I -X utf8 -m engine --root ./my-family-tree report branches volek --json
```

`report branches` lists each branch with its size, link and entry. It also names what needs a look: entries without founders, entries whose stored status contradicts the tree, two entries for one branch, branches of 12 or more people without an entry, and relationships left out because of their type or status. `audit` shows the number of these as one warning.

## French research from the CLI

Run `genealogy-engine fr coverage Goncelin --kind census` to check the Isère inventory or `genealogy-engine fr sources --holder municipal` to find local collections. For Savoie and Rhône, try `genealogy-engine fr coverage Hauteluce --dept 73` or `genealogy-engine fr succession --place Haute-Rivoire --dept 69 --surname Vallombre --from 1850 --to 1850`. The [catalogue notes](../engine/adapters/fr/coverage.md) describe which years and registration offices have local evidence. The directory distinguishes scanned images from name indexes.

The [French guide](../engine/skills/archives-fr/SKILL.md) shows how to follow succession, property, and emigration records, expand citation shorthand, and compare heirs. To search official death files locally, run `genealogy-engine fr insee import work/deces-2001.txt` with a downloaded INSEE file. Then run `genealogy-engine sync` and `genealogy-engine fr insee match --tree`. Results are private research leads. Neither comparison edits the tree.

For Czech, Italian, and Austrian offline archive catalogs and queues, see [Central European archives](central-europe-archives.md).

## Offline place index and geocoding

`spatial geocode` fills missing coordinates and official municipality codes in `data/places.json`. When a country has a built local place index, the command queries that SQLite index offline before falling back to OpenStreetMap Nominatim.

Build or refresh the Czech index once from official ČÚZK RÚIAN open data (`RUIAN-S-ZA-U`, ~4.7 MB download, ~4.3 MB SQLite index covering all municipalities, municipality parts, city districts, and basic settlement units):

```bash
python -I -X utf8 -m engine spatial index update --country CZ
python -I -X utf8 -m engine spatial index status --country CZ
python -I -X utf8 -m engine spatial index clear --country CZ
```

The index is cached per machine in `~/.cache/genealogy-engine/places/cz-ruian.sqlite` (`%LOCALAPPDATA%\genealogy-engine\places\cz-ruian.sqlite` on Windows; override with `GENEALOGY_PLACE_INDEX_DIR` or `--index-dir`), with its data validity date, source URL, and CC BY 4.0 attribution (`ČÚZK RÚIAN, CC BY 4.0`) stored inside its `meta` table. It is not committed to Git. To build offline from a local ČÚZK VFR `.xml.zip` file, pass `--source <path>`.

Preview matches in a table before writing:

```bash
python -I -X utf8 -m engine --root ./my-family-tree spatial geocode --country CZ --dry-run --offline-only
python -I -X utf8 -m engine --root ./my-family-tree spatial geocode --country CZ --offline-only
```

- Existing `lat`, `lon`, and `admin_code` values are never overwritten. A place with existing coordinates can still receive a missing `admin_code` when the matched RÚIAN entry lies within 15 km.
- Same-name villages are never guessed. The matcher disambiguates only by existing code, parent place, explicit district or proximity qualifier, parish jurisdiction, or neighbouring geocoded places of the same people. Any remaining ambiguity is reported with its candidates and left untouched, without falling back to Nominatim.
- Historical or German names are matched through `aliases` and `historical_names` when the primary name is absent from RÚIAN. Unmatched places fall back to Nominatim unless `--offline-only` is set.
- Other country indexes (such as French INSEE COG) plug into the same `PlaceIndexProvider` interface in `engine/core/place_index.py`.
