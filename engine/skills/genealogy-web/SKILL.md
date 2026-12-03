---
name: genealogy-web
description: "Family website management (engine/web). Use when writing family news/stories, refreshing SSR preview, building static SSG bundles, or running live web-check link audits."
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

## 3. News & Stories
- Editorial news live in `data/news.md` (or `data/novinky.md`), newest date (`## <Date>`) at the top.
- The `/novinky/` page automatically classifies each item into **Close family** (direct ancestors + kin within 4 graph hops), **Broad family**, and **Site/General** using SQLite links — no manual tagging needed (optional override: `<!-- scope:close|broad|general -->`).

## 4. Link & Quality Verification
- Static link audit: `python -I -X utf8 -m engine audit --no-sync --section links` (must be 0 errors).
- Live HTTP crawl: `python -I -X utf8 -m engine web-check <base_url> --max-pages 6000 --concurrency 16` (must be 0 broken).
