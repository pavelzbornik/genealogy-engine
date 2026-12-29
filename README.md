# Genealogy Engine

**Trace your family tree back to the records that support it.**

Genealogy Engine is a command-line toolkit for family historians working on their own or with AI agents. It shows which branches depend on an uncertain parent, flags conflicting dates and remembers which register pages you've checked. Keep the research in a local Git repository and use it to make a family website, a book or a wall chart.

Run `python -m engine --version` from the checkout. See [versioning and the 1.0 checklist](docs/versioning.md) for compatibility and upgrade guidance.

[Try the sample tree](#try-the-sample-tree) · [Research dashboard](#private-research-dashboard) · [Make a book](#make-a-book) · [Archive guides](#archive-research-skills) · [Browse the charts](docs/couple-chart.md#catalogue)

<p align="center">
  <a href="docs/genealogy-engine-collage.png">
    <img src="docs/genealogy-engine-collage.png" alt="An ancestor fan and pedigree page beside a couple's canopy chart and a green family book with a gold cover design">
  </a>
  <br>
  <em>Made with fictional families. <a href="docs/superpowers/specs/2026-12-25-couple-canopy/built.png">View the full canopy chart</a> or <a href="#make-a-book">make a family book</a>.</em>
</p>

## Try the sample tree

Which record would you look for first if you inherited a tree with no proof of parentage? Try it with the [fictional Ashwell family](tests/fixtures/publication/ashwell/family.ged).

You'll need Git and Python 3.9 or later with SQLite FTS5. No Python packages are required for this example. Start in a directory where `genealogy-engine` and `ashwell-demo` don't already exist. **Import replaces the people, relationships and events in the target workspace.**

```sh
git clone https://github.com/pavelzbornik/genealogy-engine.git
cd genealogy-engine
git init ../ashwell-demo
python -m engine init ../ashwell-demo --id ashwell --name "Ashwell family" --locale en
python -m engine --root ../ashwell-demo import gedcom tests/fixtures/publication/ashwell/family.ged --root-person "Ned Ashwell"
python -m engine --root ../ashwell-demo report weak-links --limit 2
```

The import flags a date worth checking. Ada Corran would have been 57 when Mary was born. The [weak links report](docs/research-tracking.md#weak-parent-links) ranks the uncertain parent links by how many ancestors depend on each one.

```text
Ancestors reached through documented links only: 0 of 6

Doubtful links, most dependent ancestors first (6)
  3 ancestors  mh    Ned Ashwell (K1, I3) -> father Tom Ashwell (K2, I1)
  3 ancestors  mh    Ned Ashwell (K1, I3) -> mother Ada Corran (K3, I2)
  ... and 4 more
```

Here `mh` means the link comes from an unverified tree. Start with Ned's birth record. It could confirm both parents at once. If it names a different father, check whether Tom and his parents belong on this branch.

## Private research dashboard

What can an agent investigate next? Which questions need your help, and which are waiting on an archive reply?

[Start the dashboard locally](docs/research-tracking.md#private-research-dashboard) to see everyone in your workspace, including witnesses and families you haven't connected to your tree. In this example, only 511 of the 10,000 fictional people are direct ancestors.

![Research overview comparing direct ancestors, other connected people and people outside the main tree. Of 244 open questions, one is ready for an agent, one needs the researcher and 242 still need assessment.](docs/research-overview.png)

In this example, 49.9% of direct ancestors have both parents recorded. Select that percentage to find the rest, or open a flag count to inspect conflicting evidence. You can also compare surnames and individual branches.

Open a question to review earlier searches and queue a specific instruction for the next session. Adding a task never starts an agent or sends a letter.

The FamilySearch view shows linked and duplicate IDs, saved snapshots and the last recorded sync for the project. It uses local evidence, so it can't tell you whether a record has changed online since then.

## Make a book

You can skip the workspace and make a private proof directly from a GEDCOM 5.5.1 file. From the checkout, run this with [uv](https://docs.astral.sh/uv/getting-started/installation/) and [WeasyPrint's system libraries](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#installation).

```sh
uv run --no-project --with weasyprint python -m engine publish tests/fixtures/publication/ashwell/family.ged ../ashwell-book --focus @F1@ --no-browser
```

Open `../ashwell-book/proof/book-interior.pdf` and find the ancestor register. An asterisk marks each unverified name. Ada's mother is marked private in the sample file, so her name stays out of the book.

![The Ashwell book's ancestor register shows Ned, his parents Tom and Ada, and three of his four grandparents.](docs/ashwell-register.png)

The folder also holds a separate cover, a poster and a report. The report counts one living person and one person marked private. The command leaves the original file alone and uploads nothing.

For your own tree, replace the sample path, choose a fresh output folder and drop `--focus @F1@` and `--no-browser` to review the proof in your browser. Check the stories and pictures yourself before sharing. The [publishing guide](docs/publishing.md) explains how to add photos and approve an edition.

## Research your own family

Keep your family data in a separate, private Git repository. From the engine checkout, start with one person and ask where the line stops. Substitute your ancestor's name and birth year.

```sh
git init ../my-family-tree
python -m engine init ../my-family-tree --id my-tree --name "My family" --locale en --root-name "John Ashwell" --root-birth-year 1890
python -m engine --root ../my-family-tree report line-ends
```

Already have a tree? [Import a GEDCOM, folder or ZIP](docs/workspaces.md#importing-a-tree-from-another-program) into a fresh workspace. Read the guide before using `--merge` to add another tree.

| Research question | Where to look |
| --- | --- |
| Where does each branch stop? | The [line ends report](docs/research-tracking.md#line-ends) lists missing parents, earlier searches and open questions. |
| Did I already check this register? | The [search log](docs/research-tracking.md#saying-what-a-search-read) records the pages you read and which ones you couldn't read. |
| Is this the same couple? | [Compare couples with the same names](docs/research-tracking.md#cases-for-couples-with-the-same-names) and keep competing explanations on file. |
| Who was actually at the wedding? | [Record each person's role](docs/cli-records-and-events.md#events-and-participants). A witness appears on the family map. A late father named in the marriage entry stays off it for that event. |
| What can I share with relatives? | Review [website privacy](docs/workspaces.md#hiding-living-people-on-the-website), [book editions](docs/book-export.md#proof-and-shared-renditions) and [GEDCOM exports](docs/workspaces.md#exporting-a-tree-to-gedcom). |

<details>
<summary>Guides and command references</summary>

| Guide | What it covers |
| --- | --- |
| [Publishing a family book](docs/publishing.md) | Proofs, privacy, chapters and pictures |
| [Charts](docs/couple-chart.md) | Posters, A4 pages and book spreads |
| [Records, events, and canonical data CLI](docs/cli-records-and-events.md) | Editing records, events, participants, relationships, registries, and exceptions; age backfill; cross-record consistency; batch rehearsal; vital-date projection |
| [Research tracking, logs, and cases](docs/research-tracking.md) | Private research dashboard and person profiles (`desk serve`), FamilySearch snapshot coverage, session handoffs, weak parent links, line ends, outbound requests, research items and sources, visitor privacy testing, search log corrections, and homonymous-couple cases |
| [Surname origins and distribution](docs/surnames.md) | Lineage surname commands, French INSEE coverage, offline Italian lookup, and Czech lookup via Kotík (1897) |
| [Workspaces, merge drivers, and regional CLI](docs/workspaces.md) | Git collaboration, the family website, GEDCOM and privacy settings |
| [Central European archives](docs/central-europe-archives.md) | Offline catalogues, residence records and military searches |
| [Archive tools and access](docs/archive-access.md) | Regional commands, browser access, consent and sign-in |

</details>

## Archive research skills

The guides work on their own or with an AI agent. Each explains how to find a register, check an index entry against the scan and cite it.

[Czechia](engine/skills/archives-cz/SKILL.md) · [Austria](engine/skills/archives-at/SKILL.md) · [Germany](engine/skills/archives-de/SKILL.md) · [Italy](engine/skills/archives-it/SKILL.md) · [France](engine/skills/archives-fr/SKILL.md)

All five link a shared guide to [war records](engine/skills/genealogy-core/war-records.md): Austro-Hungarian casualty lists, Red Cross prisoner cards from 1914 to 1918, and the Arolsen Archives.

The engine also has [archive tools](docs/archive-access.md) for Czech, French and Italian records. See the [Central European archive catalogues](docs/central-europe-archives.md) and [surname research guide](docs/surnames.md) for local searches.

Add the country codes you need (`cz`, `at`, `de`, `it`, `fr`) to `adapters` in your workspace's `project.json`, then run `python -m engine --root ../my-family-tree skills sync`. This installs the guides in `.agents/skills/` and pointers in `.claude/skills/`.

To try the [core research skill](engine/skills/genealogy-core/SKILL.md), open `ashwell-demo` in your agent and ask it to work from the sample alone.

> Which of Ned Ashwell's ancestors depend on Tom being his father? Use the local records and suggest one source to check next. Don't change the tree or search online.

Research reports can name living people. Before opening a real workspace in an agent, check what it sends to its provider.

## How it works

The [workspace](docs/workspaces.md) keeps your records in JSON, your logs in JSONL and your stories in Markdown. Git tracks each change. The engine builds a local SQLite search index from those files and [checks dates and relationships](engine/ontology/core.json) against rules you can inspect. After an upgrade, run `sync` and `skills sync` and commit the updated skills with the engine version.

The [Astro website](engine/skills/genealogy-web/SKILL.md) reads the same database as the [book exporter](docs/book-export.md). Preview it locally or build a static site with search and optional invitation links. The site supports English, Czech and French.

## Acknowledgments

`genealogy-engine` started from and builds on [rodokmen-skill](https://github.com/sarsonj/rodokmen-skill) by [Jindřich Šaršon](https://github.com/sarsonj), released under the MIT License.

We adapted these parts of `rodokmen-skill` for the engine.

- Czech and Austrian archive tools, polite-access guards, and image caching in `engine/adapters/common/` and `engine/adapters/cz/`.
- Research helpers for direct-line highlights (`engine/core/ideas.py`) and homonymous-couple disambiguation (`engine/core/cases.py`).
- Family web views, including the metro-map lineage timeline (`engine/web/src/lib/metroTimeline.ts`) and tree insights (`engine/web/src/lib/insights.ts`).

The following projects and posts inspired work here, some still in progress. We wrote those features from scratch and copied no code or text.

- [genealogy-research](https://gist.github.com/steveruizok/9741dbc3726334adbc037f7316aa1914), a gist by [Steve Ruiz](https://github.com/steveruizok) with no stated license: a line-end report that names the evidence that would reopen each line, briefs for helper agents, and leads on Prussian and Poznań records.
- [autoresearch-genealogy](https://github.com/mattprusak/autoresearch-genealogy) by [Matt Prusak](https://github.com/mattprusak) (MIT): a weak-link report that ranks doubtful parent links by the ancestors behind them, a guide for stalled lines, and leads on Austrian and German archives.
- [genealogy-research](https://github.com/sliday/genealogy-research) by Stas Kulesh and [sliday](https://github.com/sliday) (MIT): limits for long scans of unindexed books, evidence rules for the stalled-line guide, and leads on Austrian and German archives.
- [ex-ussr-kinship-research](https://github.com/DenisSergeevitch/ex-ussr-kinship-research) by [Denis Shiryaev](https://github.com/DenisSergeevitch) (MIT): search-quality fields in the page log, substitute records for the stalled-line guide, and leads on war records.
- [A post by Alex Volkov](https://x.com/altryne/status/2135834412248174857): agent briefs with one question and one budget per helper, and checks of adjacent pages.
- [A prompt by Atticus White](https://x.com/atticoos/article/2135785481103090090): a page log that lists every page checked, and widening a stalled search to godparents and witnesses.

You can check for new upstream archive tools and reference updates with `python -m engine upstream check` (tracked in `.upstream_archive_ref`).

## License

MIT License. See [LICENSE](LICENSE).
