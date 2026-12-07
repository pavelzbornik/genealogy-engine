---
name: genealogy-web
description: "Family website management (engine/web). Use after every research round to write highlights (engine ideas), when a lineage reaches a great-great-great-grandparent and its story is due, when writing family news, refreshing SSR preview, building static SSG bundles, or running live web-check link audits."
---

# Family Website (`engine/web`)

The unified Astro web reads directly from `work/engine.sqlite` (`pracovni/engine.sqlite` in a workspace not yet migrated) via built-in `node:sqlite` (`Node >= 22.12`) and adapts language/URLs from `project.json` (`locale`: `cs` | `fr` | `en`, `url_policy`).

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
  This generates all static HTML routes, syncs `crops/` and `sources/` (or the older `vyrezy/` and `zdroje/`), builds the Pagefind search index, and writes the Netlify Edge invite gate when `project.json` → `site.auth_mode` is `"netlify-invites"`.
- Pagefind is a devDependency of `engine/web`, so run `npm ci` there first. The build stops before Astro starts when Pagefind is missing, and fails when indexing fails, so it never ships a `/search` page without its index.

### Invite links
- A gated site opens only through a personal link `https://<site>/?k=<key>`. The gate swaps the key for an HttpOnly cookie (name from `site.invite_cookie`, default `family`) and serves `/login.html` with status 401 to everyone else.
- Manage links with `python -I -X utf8 vendor/engine/cli.py invites add "Name"` (prints the link once; the user sends it), `list`, `rename p1 "Name"`, `renew p1` (lost link, the old one stops working) and `revoke p1`. `data/invites.json` keeps only SHA-256 hashes (Czech workspaces: `data/pozvanky.json`).
- Every `build:static` regenerates the gate from that list, and refuses to build a gated site with no invite. Changes reach the site with the next build and deploy.
- Netlify keeps older deploys on their own URLs (`https://<deploy-id>--<site>.netlify.app`) with the old list. When revoking a misused link, delete the older deploys in the Netlify UI too.

### Deploy to Netlify
- Each workspace deploys with its own Netlify account, so several sites on one machine never mix: put `NETLIFY_AUTH_TOKEN` (a personal access token of that account) and `NETLIFY_SITE_ID` in the workspace's `.env`, which `.gitignore` must list. When `.env` exists both keys must be in it, and no `NETLIFY_*` variable from the shell reaches the Netlify CLI. Never print or commit the token.
- After the user asks for a deploy: `engine audit --section content --section links`, `npm run build:static`, then `python -I -X utf8 vendor/engine/cli.py deploy netlify` (`--draft` for a preview URL, `--message` for the deploy log). The command refuses a missing build, a build of another workspace, a gate older than the invite list (rebuild after every `invites` change), a gated site without its gate, missing credentials, or a `.env` git would commit.
- Each deploy costs Netlify credits on the free plan, failed ones too. Deploy at most weekly, batching changes.
- The command always uploads a draft first. For a gated site it requests the draft without a link and publishes it only when it answers 401; otherwise it stops and leaves the live site as it was. `--draft` stops after the upload.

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
- Write the story of a lineage once it has a documented ancestor five generations back from the root person (a great-great-great-grandparent). Don't wait until the research feels finished, because a story can grow later. `engine audit --section content` warns with `deep_lineage_without_story` for each lineage that is ready. Write it even if the user said earlier "when there is more data".
- Gather the material first: facts and notes of the lineage's people (`engine report line <slug>`, `engine report person`), the highlights, family testimony, documents and clippings.
- You don't need the user's approval to write and save the story. The Privacy rule below still applies: leave out sensitive matters that the user hasn't agreed to publish.
- Save the story of the main lineage (the root person's birth surname) as `data/story.md`, and every other lineage as `data/stories/<lineage-slug>.md`. Older Czech workspaces keep the main story in `data/pribeh.md`, which still works. If both files exist, the web shows `data/story.md` and the content audit warns with `duplicate_main_story`: merge them into `data/story.md`. The file starts with frontmatter:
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
- Then tell the user in chat what you wrote: the title, the chapters and the link. Say which parts come from records, which from the family, which from an imported tree, and what you left out as sensitive. The user can ask for changes afterwards.
- Shape, about 800 to 1500 words: chapters by generation from the oldest ancestor to today. A chapter heading names a person or role and years ("The miller of Theys (about 1756–1812)"). Each chapter has 1 to 3 short paragraphs on where they lived, their work, marriage, children and one human detail from a record (a witness, an accident, a move). Quote the record where it helps.
- Be honest. Write what you don't know as a question or as "probably" or "according to the family". Never invent detail to make the text flow. Use the spelling of place names that the family uses in the workspace, or else the one in the records, and keep it throughout. List the spellings you weren't sure of in your report.
- The last chapter is about today: only names and relationships of living people, no details.

### Privacy
Sensitive matters from the last hundred years (suicide, illness, divorce, illegitimacy, prison) go on the site only with the user's consent. `engine audit --section content` reports them as `sensitive_text`. Living people get names and relationships only.

## 4. Link & Quality Verification
- Static link audit: `python -I -X utf8 -m engine audit --no-sync --section links` (must be 0 errors).
  It also checks every house page: an address without a stored `slug` gets the URL `<house_prefix><id without addr_, last _ as ->/` (`addr_le_touvet_la_frette` → `/maison/le_touvet_la-frette/`). `address_page_unreachable` means that URL opens another address, usually because a stored `slug` repeats it. Give one of them a distinct `slug` with `registry upsert addresses`.
- Live HTTP crawl: `python -I -X utf8 -m engine web-check <base_url> --max-pages 6000 --concurrency 16` (must be 0 broken).
