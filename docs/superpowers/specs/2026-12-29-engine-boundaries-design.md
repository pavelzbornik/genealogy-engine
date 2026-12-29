# Engine boundaries and the chart command

Keep one release. A researcher can work with Python 3.9 or later and SQLite
without installing the website or PDF tools. A chart option should require
changes only to chart code and its tests. Keep existing import paths unless
moving code removes a dependency.

## Who decides what

| Area | Responsibility |
| --- | --- |
| Workspace edits | CLI, batch and Desk use the same validated operations on canonical files. The writer owns locks, history and atomic writes. |
| Research | Queries interpret relationships and return evidence and uncertainty. Following a lead gives it no extra evidential weight. |
| Sync | Build the SQLite tables consumers read. Preserve schema versioning and fallback behavior for older databases. |
| Charts | The catalogue decides which combinations work. Renderers fit the drawing, apply the audience rules and check shared output before writing. |
| Books and publishing | Books build pages. Publishing checks approval against the exact shared files. The surname poster needs a separate list and preloaded branch data. |
| Website and Desk | Visitor pages read filtered data. Desk can use private queries and explicit edits. Keep private search results out of visitor pages. |
| CLI and skills | The entry point selects a command. Each command family translates arguments and results. The skill manifest selects instructions for a workspace. Archive adapters retain their access and consent checks. |

These boundaries allow different answers for different readers. A private
line report can explain a search. A visitor may see an allowed reason a line
ends. A shared pedigree omits those reasons. Before extracting common ancestry
queries, test the actual `parent_steps` and `line_ends` rows produced by sync
and read them in the website tests. Cover repeated ancestors, restricted births,
private searches, unpublished questions, translations and older databases.
Keep storage in sync and presentation decisions in each output.

## Pilot

Follow the explicit registration pattern in `connections_cli` for
`export chart`. Keep `main(argv)` and `build_parser()` available. The entry
point resolves the workspace and database. The adapter registers the existing
subcommands and calls `render_chart` with the same options. A branch tree
takes a lineage in the person argument. Private output remains the default.

Keep variants as free text. An unsupported combination must reach the
catalogue and return its reason in report version 1 with exit code 2.
Argument errors still go through argparse. A successful export returns 0.
Clearance must still block a planted withheld name before any file appears.
The adapter cannot approve a publication.

The [implementation plan](../plans/2026-12-29-engine-boundaries.md) keeps
this move reversible without a migration. Measure fixture setup and chart
layout separately. Preserve independent databases, full layout coverage and
the four-worker gate.
