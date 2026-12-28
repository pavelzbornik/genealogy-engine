# genealogy-engine

Canonical Git-friendly genealogy data engine with an ontological reasoner, regional archive adapters, portable agent skills, and an Astro family web app.

## What it includes

- **Sharded JSON/JSONL canonical data model** (`persons`, `relationships`, `events`, `records`, `volumes`, `places`, `addresses`, `research`, `log`) safe for concurrent edits and Git history.
- **Incremental SQLite + FTS5 projection** (`work/engine.sqlite`) with zero external Python runtime dependencies (Python 3.9–3.14). Person summaries use accepted events for life milestones, while disputed events keep their status and date in event details. Profiles list a person's own events (principal, groom, bride, household member) apart from other people's records that name them as a parent, spouse, witness, godparent, or mention. When several sources record the same own event (same kind and status, an exact date on the same day, no conflicting place or address), the profile shows it once with each source's wording and link under it. The profile's life line and map use the same own events. Family and lineage maps also count events the person attended alive as a witness or godparent. A son's marriage that names his late father never places the father there.
- **Declarative 3-layer ontological reasoner** (`engine/ontology/core.json` + regional adapter rules) with CSP lifespan interval propagation, biological and role validation, and `exceptions.json`.
- **Dual-mode Astro web (`engine/web/`)** backed by built-in `node:sqlite` (`Node >= 22.12`):
  - **SSR mode (`npm run build:ssr`)** for local preview (< 1 s sync after edits).
  - **Static SSG mode (`npm run build:static`)** with Pagefind search and a Netlify Edge gate for personal invite links (`invites add|list|rename|renew|revoke`).
  - **`deploy netlify`** rebuilds invite-only sites and their [PDF books](docs/book-export.md#netlify-deployments) on each draft or production deployment. Open sites use the existing static build. The command authenticates with `NETLIFY_AUTH_TOKEN` and `NETLIFY_SITE_ID` from the workspace `.env` (run under `op run --env-file .env -- ...` when `.env` holds `op://` references), so each family site on one machine deploys to its own Netlify account.
  - Multi-locale i18n (`cs`, `fr`, `en`) and the French Republican calendar (1792–1805).
- **Shared browser-access queue (`engine access`)** (`status`, `take`, `next`, `done`, `block`, `check-env`) coordinates browser-based archive sources through one FIFO ticket queue (`sources.py` / `access.py`; sources on one platform, such as the Arkothèque portals AD38, AD04 and AD83, share one queue, budget and stop), says what one ticket item is (`take --use`), shows each source's access policy (scripts allowed, browser only, browser with the user's yes, manual only) and checks that workspace `.env` files hold only `op://` references (the optional agent sign-in slots may hold plain values).
- **Optional agent sign-in (`engine signin`)** (`status`, `start`, `report`) lets an agent sign in to a browser-only source in a preview tab, using the credentials in the workspace `.env` (an `op://` reference or a plain value), without the credentials appearing in the agent's tool calls. A source allows it with a `SigninPolicy` in `sources.py`; FamilySearch is the first. One shared record per source and machine keeps parallel agents from signing in at the same time, holds everyone off after a failure, and caps attempts per hour. Steps: [`signin.md`](engine/skills/genealogy-core/signin.md).
- **Optional page reader (`engine page`)** (`setup`, `read`, `override`, `gate`, `load-check`, `robots`, `layers`) loads one public page in Camoufox, a Firefox build that bot checks rarely stop, for pages a plain fetch or `trawl` returns only in part. It is off until the workspace lists `"camoufox"` in `project.json` `optional_tools`; `engine page setup` then installs it into its own virtualenv (about 700 MB, `$GENEALOGY_CAMOUFOX_HOME` to move it). Every read goes through the brake and the site's `robots.txt`, and a refusal records a brake stop. The workspace owner may set `GENEALOGY_PAGE_PROXY` in `.env` to add a `vpn` route through a proxy such as a VPN container; each read picks `direct` or `vpn` (`--route`, defaults per site in `project.json` `page_routes`). `"page_proxy_brake": "separate"` gives the VPN route its own brake records; the default keeps one record per site for both routes. With `GENEALOGY_PAGE_SOLVER` set to a FlareSolverr-compatible service, a bot check Camoufox cannot clear is handed to that service once, on the same route (`GENEALOGY_PAGE_PROXY_SOLVER` is the proxy address as the solver's container reaches it, for example after joining it to the VPN container's Docker network). With `"vpn_override": "ask"` in `project.json`, `engine page override <site> --hours N --reason ...` opens the `vpn` route for one stopped site for up to 24 hours, after the agent has warned the user and the user confirmed; the direct route stays stopped, the VPN route keeps its own brake record, and `engine brake status` shows the override with its reason. With `"gate_click": "ask"` in `project.json`, an agent may click a "click to continue" gate (such as the Arkothèque anti-scraping gate) in the browser tab, once the user said yes in the question dialog: `engine page gate <url> --allow --hours N --reason ...` records that yes for one source for up to 24 hours, and `engine page gate <url>` checks it. CAPTCHAs and sign-in pages are never clicked through. With `"load_check": "ask"`, `engine page load-check <url> --allow --hours N --reason ...` records a separate yes, for one Arkothèque portal, to loading its JavaScript check once in the workspace browser (`fr arko fetch --load-check`). With `"robots_override": "ask"` in `project.json`, `engine page robots <site> --allow --hours N --reason ...` lets the page reader read one site despite its `robots.txt` for up to 24 hours, from this workspace only, after the agent has warned the user and the user said yes in the question dialog; the brake, refusal stops and view limits still apply, and sources with their own policy (access tickets, sign-in, no automated browsers) stay closed. `engine page layers <site>` shows a site's access layers (`reader`, `robots`, `trawl`, `browser`, `user`), each layer's last result (a failed or refused layer is skipped for 24 hours; for `browser`, per way: the address opened directly or reached through the site's own search box and links), the stops and the layer to try next: the one that worked there in the last 30 days, else the first open one. A stop holds the refused layer and the layers ranked below it. With `"layer_consent": "ask"` in `project.json`, `engine page layers <site> --allow trawl|browser --hours N --reason ...` records the user's yes to that layer for up to 24 hours, from this workspace only, given in the question dialog or in the user's own words in the chat (`--source chat`). It never lifts a stop, and CAPTCHAs, sign-in pages and night runs stay closed. Rules for agents: [`trawl.md`](engine/skills/genealogy-core/trawl.md) and the Arkothèque section of [`archives-fr`](engine/skills/archives-fr/SKILL.md).
- **Optional workspace browser (`engine browser`)** (`setup`, `status`) lets agents drive a real browser the workspace owner runs, for portals that refuse automated and preview browsers (the Arkothèque portals since December 2026). It is off until `project.json` lists `"workspace-browser"` in `optional_tools` and names a backend in `workspace_browser`: `{"backend": "cdp", "endpoint": "http://127.0.0.1:9222"}` attaches to any Chromium started with `--remote-debugging-port` (`http://` on 127.0.0.1, ::1 or localhost only, rebuilt by the engine before use; images are fetched only from the portal's own origin; `engine browser setup` installs Playwright into its own virtualenv, `$GENEALOGY_BROWSER_HOME` to move it), and `{"backend": "ardia"}` drives [Ardia](https://ardia.dev/) through its CLI (`ardia` on `PATH` or `$ARDIA_BIN`, with its Command Line plugin on). The engine never starts, configures or disguises the browser. `fr arko fetch` opens an Arkothèque viewer there, clicks a "click to continue" gate (never a CAPTCHA or sign-in) only with `--click-gate` and under a `page gate` allowance, on the portal's own origin, and fetches full-size views inside the page into the scan folder under an access ticket and the brake. The agent sees every tab of that browser, so give it a profile used only for archive work. On a headless server, one way to run it:
  ```bash
  Xvfb :51 -screen 0 1600x1000x24 -nolisten tcp &
  DISPLAY=:51 openbox &
  DISPLAY=:51 google-chrome --user-data-dir="$HOME/.local/share/genealogy-chrome/profile" \
    --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 &
  x11vnc -display :51 -localhost -rfbport 5901 -passwdfile "$HOME/.local/share/genealogy-chrome/vncpw" -forever &
  # from your desktop: ssh -L 5901:localhost:5901 <server>, then a VNC viewer on localhost:5901
  ```
- **Pluggable regional adapters (`engine/adapters/{cz,fr,it}/`)**:
  - **Czech (`cz`)**: parish and archive ontology, polite-access guards, and archive download/search tools.
  - **French (`fr`)**: IIIF Presentation 2.0/3.0 downloader (*Archives départementales*), ticket-queued Arkothèque viewer downloads (AD38 Isère; `fr arko fetch` through the workspace browser, or `fr arko js` in the user's own browser), FamilySearch microfilm frame lookup and filing under a view-only lease (`fr fsfilm`), *tables décennales* and 5-year census windows, Centre Généalogique du Dauphiné index search (`fr cgd`), local cached GeneaBank coverage catalog (`fr geneabank`), *FranceArchives* links, French and Italian conscription classes with the series to search (`fr classe`), offline search of the *Mémoire des hommes* name databases after a one-time CSV download (`fr mdh`), *mairie* civil registry letter generator (*Code du patrimoine* art. L213-2), offline INSEE death-file matching (`fr insee`), and safe offline Geneanet GEDCOM diff (zero scraping).
  - **Italian (`it`)**: *Portale Archivi Nazionali* series and year coverage (`it holdings`), Antenati IIIF manifests copied from the browser (`it iiif`), cached search of PDF finding aids (`it inventory`), the pages of a scanned Ivrea rubrica (*ruoli matricolari* name index) for one letter, rendered as PNG (`it rubrica`), and birth windows with Italian and Latin given-name search forms (`it window`).

## Quick start

```bash
# Scaffold a new family content repository (fr / cs / en) and install matching agent skills
python -I -X utf8 -m engine init ./my-family-tree --id famille-dupont --name "Famille Dupont" --locale fr --root-name "Jean Dupont" --root-sex M --root-birth-year 1890

# Sync or refresh portable agent skills (.agents/skills/ + .claude/skills/) from project.json -> adapters
python -I -X utf8 -m engine --root ./my-family-tree skills sync

# Sync canonical files to local SQLite
python -I -X utf8 -m engine --root ./my-family-tree sync

# Run ontological reasoner and link/content audit
python -I -X utf8 -m engine --root ./my-family-tree check --main-only
python -I -X utf8 -m engine --root ./my-family-tree audit --section links --section content

# Export GEDCOM 5.5.1 (with living-person redaction)
python -I -X utf8 -m engine --root ./my-family-tree export gedcom -o tree.ged

# Make a private book proof from any GEDCOM, without touching your research
python -I -X utf8 -m engine publish family.ged

# Import another program's GEDCOM, a folder or a ZIP with its photos (replaces people and relationships; --merge adds instead)
python -I -X utf8 -m engine --root ./my-family-tree import gedcom export.zip --approve-media media/mill.jpg

# Assemble a family book from the same stories, records and media as the website
python -I -X utf8 -m engine --root ./my-family-tree export book --scope family -o family.pdf

# Print both partners' ancestors around one marriage as a 70 x 50 cm poster or a two-page A4 spread
python -I -X utf8 -m engine --root ./my-family-tree export chart couple <person-id> --layout poster -o couple.pdf
```

The [book exporter](docs/book-export.md) uses WeasyPrint. The general edition is the default. Use `--edition personal` to retain reader-specific wording. Use `--scope lineage --target <slug>` for one lineage or `--profile mobile` for narrow pages. Print editions put dates and house numbers in the margin. Link people and records in story Markdown to let the exporter illustrate documented parent-child relationships and place selected scans beside their citations. Other selected scans appear in a chapter gallery. Check the prose and images for private information before sharing a PDF.

Run `sync` to refresh an existing SQLite database after upgrading the engine.

## Documentation

| Guide | What it covers |
| --- | --- |
| [Publishing a family book](docs/publishing.md) | A private book proof from a GEDCOM, ZIP or workspace without changing it: what it covers, privacy, chapters and pictures |
| [Charts](docs/couple-chart.md) | Couple charts, the extended couple and descendant trees as posters, A4 pages and book spreads, depth and legibility limits, private drafts and shared renditions |
| [Records, events, and canonical data CLI](docs/cli-records-and-events.md) | Editing records, events, participants, relationships, registries, and exceptions; age backfill; cross-record consistency; batch rehearsal; vital-date projection |
| [Research tracking, logs, and cases](docs/research-tracking.md) | Session handoffs, weak parent links, line ends, outbound requests, research items and sources, visitor privacy testing, search log corrections, and homonymous-couple cases |
| [Surname origins and distribution](docs/surnames.md) | Lineage surname commands, French INSEE coverage, offline Italian lookup, and Czech lookup via Kotík (1897) |
| [Workspaces, merge drivers, and regional CLI](docs/workspaces.md) | Concurrent Git merge drivers, English/Czech workspace layout migration, and French CLI research commands |
| [Central European archives](docs/central-europe-archives.md) | Offline Czech, Italian, and Austrian archive catalogs, residence and military queues, and Aosta conscription lookups |

## Archive research skills

Each country guide links to archive websites and explains how to locate a register, verify an index entry, and cite the source in a family workspace.

- `cz` for regional parish registers and the Prague City Archives. [Czech guide](engine/skills/archives-cz/SKILL.md)
- `at` for Austrian parish books on Matricula, civil registration, and military archives. [Austrian guide](engine/skills/archives-at/SKILL.md)
- `de` for civil registers, Archion, and Matricula. [German guide](engine/skills/archives-de/SKILL.md)
- `it` for Antenati, municipal and parish records, conscription lists, and the Trentino birth index. [Italian guide](engine/skills/archives-it/SKILL.md)
- `fr` for departmental archives, civil registration, and ten-year indexes. [French guide](engine/skills/archives-fr/SKILL.md)

Add the country codes your family needs to the `adapters` list in the family workspace's `project.json`, then run `skills sync` from the engine checkout:

```bash
python -m engine --root ./my-family-tree skills sync
```

The full guides appear under `.agents/skills/` with pointers under `.claude/skills/`. Austria and Germany use these guides with the shared engine workflow; automated archive tools are available for the Czech, French, and Italian adapters listed above.

Run `skills sync` again after every engine update and commit the result with the new engine version. When the workspace has the pre-commit hook (`engine hook install`), a commit that bumps the engine or stages skills while they differ from the engine's is rejected; other commits get a warning.

## Acknowledgments

`genealogy-engine` started from and builds on [rodokmen-skill](https://github.com/sarsonj/rodokmen-skill) by [Jindřich Šaršon](https://github.com/sarsonj), released under the MIT License.

Parts of this repository were adapted or ported from `rodokmen-skill`, including:

- Czech and Austrian archive tools, polite-access guards, and image caching in `engine/adapters/common/` and `engine/adapters/cz/`.
- Research helpers for direct-line highlights (`engine/core/ideas.py`) and homonymous-couple disambiguation (`engine/core/cases.py`).
- Family web views, including the metro-map lineage timeline (`engine/web/src/lib/metroTimeline.ts`) and tree insights (`engine/web/src/lib/insights.ts`).

The engine was also compared with the projects below. They gave ideas for features that are built or in progress. We wrote those features from scratch and copied no code or text.

- [genealogy-research](https://gist.github.com/steveruizok/9741dbc3726334adbc037f7316aa1914), a gist by [Steve Ruiz](https://github.com/steveruizok) with no stated license: a line-end report that names the evidence that would reopen each line, briefs for helper agents, and leads on Prussian and Poznań records.
- [autoresearch-genealogy](https://github.com/mattprusak/autoresearch-genealogy) by [Matt Prusak](https://github.com/mattprusak) (MIT): a weak-link report that ranks doubtful parent links by the ancestors behind them, a guide for stalled lines, and leads on Austrian and German archives.
- [genealogy-research](https://github.com/sliday/genealogy-research) by Stas Kulesh and [sliday](https://github.com/sliday) (MIT): limits for long scans of unindexed books, evidence rules for the stalled-line guide, and leads on Austrian and German archives.
- [ex-ussr-kinship-research](https://github.com/DenisSergeevitch/ex-ussr-kinship-research) by [Denis Shiryaev](https://github.com/DenisSergeevitch) (MIT): search-quality fields in the page log, substitute records for the stalled-line guide, and leads on war records.
- [A post by Alex Volkov](https://x.com/altryne/status/2135834412248174857): agent briefs with one question and one budget per helper, and checks of adjacent pages.
- [A prompt by Atticus White](https://x.com/atticoos/article/2135785481103090090): a page log that lists every page checked, and widening a stalled search to godparents and witnesses.

You can check for new upstream archive tools and reference updates with `python -I -X utf8 -m engine upstream check` (tracked in `.upstream_archive_ref`).

## License

MIT License. See [LICENSE](LICENSE).
