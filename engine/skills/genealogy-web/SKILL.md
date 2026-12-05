---
name: genealogy-web
description: "Family website management (engine/web). Use after every research round to write highlights (engine ideas), when a lineage reaches a great-great-great-grandparent and its story is due, when writing family news, refreshing SSR preview, building static SSG bundles, or running live web-check link audits."
---

# Family Website (`engine/web`)

The unified Astro web reads directly from `pracovni/engine.sqlite` via built-in `node:sqlite` (`Node >= 22.12`) and adapts language/URLs from `project.json` (`locale`: `cs` | `fr` | `en`, `url_policy`).

## 1. Local Live Preview (SSR)
- After data edits (`data/`), refresh SQLite only (< 1 second, no Astro rebuild needed):
  ```bash
  python -I -X utf8 -m engine sync
  ```
- After template/CSS/JS edits in `engine/web/src/`:
  ```bash
  cd engine/web && npm run build:ssr
  ```
  Then restart the SSR preview service and run:
  ```bash
  npm test
  npm run smoke:ssr
  ```

## 2. Static Build for Public Hosting (SSG / Netlify)
- Never deploy publicly unless the user explicitly asks.
- Build isolated static output (`dist-static/`, never overwriting running SSR `dist/`):
  ```bash
  cd engine/web && npm run build:static
  ```
  This generates all static HTML routes, syncs `vyrezy/` and `zdroje/`, builds the Pagefind search index (if installed), and mirrors the Netlify Edge invites gate (if present).

## 3. News, Highlights & Stories
Family readers come to the site for highlights and stories more than for tables of names and dates. Write them during the research, not at the end. Write them in the workspace language (`project.json` → `locale`).

### News
- Editorial news live in `data/news.md` (or `data/novinky.md`), newest date (`## <Date>`) at the top.
- The `/novinky/` page automatically classifies each item into **Close family** (direct ancestors + kin within 4 graph hops), **Broad family**, and **Site/General** using SQLite links — no manual tagging needed (optional override: `<!-- scope:close|broad|general -->`).

### Highlights (fun facts)
- When a record shows something unusual, write it up in `data/curiosities.md` (`data/zajimavosti.md` in Czech workspaces) straight away, and tell the user about it as a short story.
- After every research round, run `python -I -X utf8 -m engine ideas`. It lists suggestions from the data: weddings shortly before a birth, children born before the wedding, very young or late marriages, large age gaps, remarriages, long lives, mothers who died after a birth, deaths in epidemic or war years, legitimations, a family in one house over three or more generations, ancestors who appear more than once, the earliest documented ancestors, and trades by lineage. Check each suggestion in the record before you write it, because dates and links can be wrong.
- Other things worth a paragraph, found while reading: notable witnesses or godparents (mayor, notary, priest, lord's steward), dispensations, unusual given names and how they were misspelled, women widowed twice, orphans and who raised them, family lore that the records confirm or contradict, where a line ends and why (burned registers, a father not named), and newspaper clippings (add the image to `documents.json`).
- Format: one `## Short, curious heading` per item, 2 to 5 sentences with exact dates, places and house numbers, and person links `[Name](<ancestor_prefix><slug>/)` using `project.json` → `url_policy.ancestor_prefix` and the slug from `engine report person`.
- Put the best 2 to 4 on the home page through `project.json` → `site.curiosities_cards`: `[{"nadpis": "...", "text": "..."}]`.

### Lineage stories
- Offer the story of a lineage once it has a documented ancestor five generations back from the root person (a great-great-great-grandparent). Don't wait until the research feels finished, because a story can grow later. `engine audit --section content` warns with `deep_lineage_without_story` for each lineage that is ready. Offer it even if the user said earlier "when there is more data".
- Gather the material first: facts and notes of the lineage's people (`engine report line <slug>`, `engine report person`), the highlights, family testimony, documents and clippings.
- Write the draft in chat and get the user's approval on length, tone and what to include. Under the draft, say which parts come from records and which from the family, and what you left out as sensitive. Save it only after approval.
- Save the story of the main lineage (the root person's birth surname) as `data/pribeh.md`, and every other lineage as `data/stories/<lineage-slug>.md`. The file starts with frontmatter:
  ```markdown
  ---
  title: Histoire des Bataillon
  lead: One sentence that hooks the reader, from whom to whom the story runs.
  ---

  ## Weavers of the Croix-Rousse (1780–1850)
  ...
  ```
- Link it in `project.json` → `lineages[]`: set `story` to the story URL. That is the stories route plus the slug (`/recits/<slug>/` in `fr`, `/pribehy/<slug>/` in `cs`, `/stories/<slug>/` in `en`), or the bare route for the main story. Without `story` the lineage page and the home page show no link. For the main story also set `site.story`: `{"menu": "...", "rod": <legacy_k>, "tlacitko": "..."}`. `engine audit --section content` warns with `lineage_story_link_broken` when the URL matches no story file.
- A story about a branch, house or person of a lineage goes in `data/pribehy/<lineage-slug>/<name>.md` (or under `data/stories/`). Name the file after the branch, or list its URL in that branch's `extra.stories` in `data/branches.json` so the branch page links it. Otherwise the audit warns with `story_unknown_branch`. A folder that is no lineage slug gives `story_unknown_lineage`, as does a flat story file whose name is no lineage slug.
- Shape, about 800 to 1500 words: chapters by generation from the oldest ancestor to today. A chapter heading names a person or role and years ("The miller of Theys (about 1756–1812)"). Each chapter has 1 to 3 short paragraphs on where they lived, their work, marriage, children and one human detail from a record (a witness, an accident, a move). Quote the record where it helps.
- Be honest. Write what you don't know as a question or as "probably" or "according to the family". Never invent detail to make the text flow. Ask the user which spelling of place names the family uses and keep it throughout.
- The last chapter is about today: only names and relationships of living people, no details.

### Privacy
Sensitive matters from the last hundred years (suicide, illness, divorce, illegitimacy, prison) go on the site only with the user's consent. `engine audit --section content` reports them as `sensitive_text`. Living people get names and relationships only.

## 4. Link & Quality Verification
- Static link audit: `python -I -X utf8 -m engine audit --no-sync --section links` (must be 0 errors).
- Live HTTP crawl: `python -I -X utf8 -m engine web-check <base_url> --max-pages 6000 --concurrency 16` (must be 0 broken).
