# Thematic stories grouped by lineage

Each lineage in `project.json` links one story (`lineages[].story`). A workspace can also hold thematic stories inside a lineage's folder, such as `data/stories/<lineage>/<topic>.md`, served at `<stories route><lineage>/<topic>/`. The site never ties them to their lineage. The stories index lists every story in one flat grid sorted by path, the home page card shows only the one story per lineage, and the lineage page links only that one. Branch pages already list several stories through `extra.stories` in the branches table, but lineages have no equivalent.

This change derives a lineage's thematic stories from its story folder and shows them on the lineage page, on the stories index grouped by lineage, and as secondary links on the home page story card.

## Decisions

- **Derived from the folder, no config.** A story at `data/stories/<L>/<topic>.md` or `data/pribehy/<L>/<topic>.md`, where `<L>` is a configured lineage slug, belongs to lineage `<L>`. The folder is already the convention for nested stories (the `genealogy-web` skill and the audit both use it), it needs no new `project.json` key, and a new story shows up as soon as the file is synced. A `lineages[].stories` list would duplicate what the path already says and could drift from it. The cost is that order and inclusion cannot be tuned per story. Stories sort by title, and a writer who wants a story out of the lineage group moves it out of the folder.
- **Three kinds of story in a lineage folder.** A nested story is a *branch story* when its stem `<L>/<name>` matches a branch (`line_slug/slug` in the branches table, as the audit computes `branch_keys`) or when any branch links it in `extra.stories`. Every other nested story is a *thematic story*. A flat story `data/stories/<L>.md` whose slug equals a lineage slug, but which is not that lineage's linked story, is also thematic for `<L>`.
- **The lineage's main story** is the story `lineages[].story` resolves to, resolved the way the audit's `_resolve_story_link` does: the bare stories route means `data/story.md` (or `data/pribeh.md`), any other URL under the stories route means the matching story file.
- **The audit stops warning about thematic stories.** `story_unknown_branch` fires today on every nested story that matches no branch, which is exactly a thematic story. The check goes away. A branch story whose file name has a typo now shows up as a thematic story on the lineage page instead of raising a warning; it is visible, so the loss is small. `story_unknown_lineage` stays: a folder that is no lineage still warns.
- **The printable book is unchanged.** It prints only top-level stories today, and thematic stories stay out of it. That is a separate decision.

## Data

One new view function in `engine/web/src/lib/views.ts`:

```ts
getLineageStoryGroups(dbPath?: string): {
  groups: Array<{
    lineage: { slug: string; name: string; color: string; url: string };
    main: StoryItem | null;        // the story lineages[].story resolves to
    thematic: StoryItem[];          // sorted by title, localeCompare in cfg.locale
    branch: Array<StoryItem & { branchName: string }>;  // sorted by title
  }>;                               // project.json lineage order, every lineage, even with no stories
  other: StoryItem[];               // stories of no lineage, sorted by title; never the site's main story
  mainStoryLineage: string | null;  // slug of the lineage whose main story is the site's main story
}
```

`StoryItem` is the item `listStories()` returns (`path`, `slug`, `title`, `lead`, `url`). It reads the same rows as `listStories()`, so news, curiosities and a shadowed `data/pribeh.md` stay out. Each story appears in exactly one place: one lineage's `main`, `thematic` or `branch`, or `other`. When two lineages link the same story, the first in `project.json` order gets it as `main`.

`getLineagesAndBranches()` and `getLineagePageData()` do not change shape. The pages call `getLineageStoryGroups()` themselves.

## UI

Mock approved, see "Intended UI".

### Lineage page (`pages/lineage/[slug].astro`)

After the "Read story of <name> →" button, when the lineage has thematic stories: a `line-block` section with an `h2` "More stories of this lineage" (`id="stories"`), styled like the page's other section headings, then a plain list. Each row is the story title as a serif link and its lead as a small muted line under it, rows split by a thin rule. The list shows even when the lineage has no main story. Branch stories are not listed here: they stay on their branch pages.

### Stories index (`pages/stories/index.astro`)

The main story, the lineage chips and the documents section stay as they are. The "More Lineage & Branch Stories (N)" grid becomes "Stories by lineage":

- One group per lineage that has any story, in `project.json` order. The group heading is the lineage colour dot and the lineage name, linking to the lineage page.
- The group's cards, in the existing `card card-link line-card` style with the lineage colour: the main story first, labelled "Lineage story" in a small muted line above the title; then the thematic stories, unlabelled; then the branch stories, labelled "Branch: <branch name>".
- The lineage whose main story is the site's main story shows no card for it, because that story is the page itself. When the group still has cards, a muted line under the heading says "The main story of this lineage is above." A group left with no cards is omitted.
- A last group, "Other stories", holds stories of no lineage, in plain cards with no colour.

### Home page (`pages/index.astro`)

Lineage story cards keep their look and still open the main story when clicked anywhere. The title becomes a stretched link so the card can hold more links. When the lineage has thematic stories, a line under the lead, set off by a dashed rule, reads "Also: <story> · <story>", with at most two titles. With three or more, the line ends in "N more", which links to the lineage page at `#stories`. A lineage with no main story still gets no card; its thematic stories are reachable from the lineage page and the stories index.

### Strings

New keys, in `types.ts`, `en.ts`, `cs.ts` and `fr.ts`:

| Key | en | cs | fr |
|---|---|---|---|
| `lineages.moreStoriesHeading` | More stories of this lineage | Další příběhy tohoto rodu | Autres récits de cette lignée |
| `stories.byLineageHeading` | Stories by lineage | Příběhy podle rodů | Récits par lignée |
| `stories.lineageStoryLabel` | Lineage story | Příběh rodu | Récit de la lignée |
| `stories.branchLabelPrefix` | Branch: | Větev: | Branche : |
| `stories.mainStoryAbove` | The main story of this lineage is above. | Hlavní příběh tohoto rodu je výše. | Le récit principal de cette lignée est ci-dessus. |
| `stories.otherStoriesHeading` | Other stories | Další příběhy | Autres récits |
| `home.alsoLabel` | Also: | Také: | Aussi : |
| `home.moreCount` | {count} more | další {count} | {count} de plus |

`stories.moreStoriesHeading` becomes unused and is removed from all four files.

## Intended UI

Tier: low. The change extends the existing stories index, lineage page and home cards and keeps their tokens, cards and type.

![mock](2026-12-14-lineage-story-groups/mock.png)

The mock is [mock.html](2026-12-14-lineage-story-groups/mock.html), with an invented family in the English locale.

Shape brief:

- Job: a family reader on the site wants the stories about one branch of the family. Today a thematic story is a loose card on the stories index and nowhere else.
- Outcome: from a lineage (its page, its home card, its group on the stories index) the reader sees every story about it, main story first.
- Direction: reuse the existing cards, chips, colour dot and muted lead text. No new colours, icons or components beyond a plain story list.
- Boundaries: the story page itself, the book, the branch pages and navigation do not change.
- States: a lineage with no thematic stories looks as today on every page; a lineage with only thematic stories gets a group and a lineage page list but no home card; a workspace with no lineages shows everything under "Other stories".

## Lifecycle

Thematic stories are Markdown files the workspace's writer (a person or an agent) creates, edits and deletes in `data/stories/<lineage>/`. The site only reads them; this change adds no create, edit or remove path. Removing a file removes the story from every list after the next `sync`.

## Done when

- `cd engine/web && npm test` passes, with a new test on a made-up database that checks `getLineageStoryGroups()`: main, thematic and branch stories land in the right lineage, a story linked by a branch's `extra.stories` is a branch story, a flat story named after a lineage is thematic, an unrelated story lands in `other`, titles sort per group, and the site's main story is in `main` of the lineage `mainStoryLineage` names.
- `uvx --from pytest pytest -q` passes, and `tests/test_stories.py` shows that a thematic story in a lineage folder raises no audit finding while a folder that is no lineage still raises `story_unknown_lineage`.
- On a made-up workspace built with `npm run build:ssr`, the lineage page shows the "More stories of this lineage" list, the stories index shows the lineage groups and "Other stories", and the home card shows the "Also:" line; `built.png` shows all three.
- `engine/skills/genealogy-web/SKILL.md` describes thematic stories in a lineage folder.

## Build

Global constraints: write the failing test first for each item, then make it pass, and commit per task (Conventional Commits). Use made-up people and places only.

1. **Groups and audit.** Add `getLineageStoryGroups()` to `engine/web/src/lib/views.ts`, tested in `engine/web/scripts/db.test.mjs`. Drop `story_unknown_branch` from `engine/core/audit.py` and update `tests/test_stories.py`. Depends on: none.
2. **Pages and strings.** Change `pages/lineage/[slug].astro`, `pages/stories/index.astro`, `pages/index.astro` and `i18n/{types,en,cs,fr}.ts` as in "UI". Update `engine/skills/genealogy-web/SKILL.md`. Depends on: 1.
3. **Built screenshot.** Build a made-up workspace, save `built.png` of the three pages next to `mock.png`. Depends on: 2.
