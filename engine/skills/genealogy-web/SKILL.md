---
name: genealogy-web
description: "Family website management (engine/web). Use after every research round to write highlights (engine ideas), when a lineage reaches a great-great-great-grandparent and its story is due, when writing family news, refreshing SSR preview, building static SSG bundles, or running live web-check link audits."
---

# Family Website (`engine/web`)

Astro reads `work/engine.sqlite` (`pracovni/engine.sqlite` before migration) directly via `node:sqlite` (`Node >= 22.12`) and adapts language/URLs from `project.json`.

## 1. Preview, Static Build & Deploy
- **Data-only changes:** `python -I -X utf8 -m engine sync` (< 1 s; SSR updates immediately).
- **Web code changes (`engine/web/src/`):** `cd engine/web && npm run build:ssr`, restart SSR, then `npm test && npm run smoke:ssr`.
- **Static build & Netlify deploy:** Never deploy publicly unless explicitly asked; batch deploys at most weekly (free-plan credits). Run `engine audit --section content --section links`. For open sites only, run `npm ci && npm run build:static` in the engine web directory. For invite-only sites the deploy command builds the website, books and previews together on every run, including drafts. It requires uv, npm and WeasyPrint system libraries. From the workspace run `python -I -X utf8 vendor/engine/cli.py deploy netlify` (requires workspace `.env` with `NETLIFY_AUTH_TOKEN` and `NETLIFY_SITE_ID`, gitignored).
- **Invite links:** `invites add|list|rename|renew|revoke`. Only rename and revoke support batch. Save each new key once. Deploy again to update the live invite list. For leaks, revoke and delete older Netlify deploys in the UI.

## 2. News, Highlights & Stories
Write for non-technical family readers in `project.json` → `locale` (no internal file paths, IDs, or CLI jargon).
- **News (`data/news.md` or `data/novinky.md`):** newest `## <Date>` on top; the site auto-classifies items into close/broad/general via SQLite links (optional override `<!-- scope:close|broad|general -->`).
- **Highlights (`data/curiosities.md` / `data/zajimavosti.md`):** run `engine ideas` after each round, verify every candidate in its record first, and write 2–5 sentence entries (`## Short heading` + exact dates, places, house numbers, and `[Name](<ancestor_prefix><slug>/)`). Surface the best 2–4 in `project.json` → `site.curiosities_cards`.
- ### Lineage stories
  Write a lineage story once an ancestor reaches 5 generations back (`deep_lineage_without_story` in `engine audit --section content`). No prior user approval needed (respect Privacy below).
  - Main lineage: `data/story.md` (or legacy `data/pribeh.md`); other lineages: `data/stories/<lineage-slug>.md`; branch stories: `data/stories/<lineage-slug>/<name>.md` (or `data/pribehy/...`). Start with YAML frontmatter (`title`, `lead`) and link via `project.json` → `lineages[].story` (and `site.story` for the main lineage).
  - Thematic stories (a flood, an emigration, a house) go in the lineage folder, `data/stories/<lineage-slug>/<topic>.md`, and need no config. A file there whose name matches no branch and that no branch lists in `extra.stories` is a thematic story: the lineage page lists it, the stories index groups it under the lineage, and the home card links it under "Also:". Name a branch story after its branch slug so it stays on the branch page.
  - ~800–1500 words in chronological generation chapters (1–3 short paragraphs each: home, work, family, one human archival detail). Mark uncertainty honestly; never invent detail; keep the final chapter on living people to names and relationships, or to relationships alone when the site hides living people (see Privacy). Tell the user what came from records vs family testimony vs imported trees and what was omitted.
- **Surname section (`data/surnames.json`):** figures come only from `engine surname import fr-insee|cz-mvcr` (audit flags hand edits). Check `engine surname show`, fix lookups with `engine surname names <line> NAME …` (Czech: add the feminine form). Write a 2–4 sentence origin with `engine surname origin <line> --text … --source …` from onomastic dictionaries, citing each; never copy Geneanet or surname sites.
- **Privacy:** When `living_policy.show_on_web` is not `true`, leave living people's names out of stories, news, captions, lineage descriptions and record notes. The site hides their pages but cannot filter what you write. Sensitive matters from the last 100 years (suicide, illness, divorce, illegitimacy, prison; `sensitive_text` audit warning) require explicit user consent before publication.

## 3. Verification
- Static audit: `python -I -X utf8 -m engine audit --no-sync --section links --section content` (0 errors).
- Live crawl: `python -I -X utf8 -m engine web-check <base_url> --max-pages 6000 --concurrency 16` (0 broken).
