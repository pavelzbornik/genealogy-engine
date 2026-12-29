# Archive tools and access

The [country guides](../README.md#archive-research-skills) cover five countries. Three also have command-line tools. Run `python -m engine cz --help`, `python -m engine fr --help` or `python -m engine it --help` from the engine checkout. For a workspace, put `--root ../my-family-tree` before the country code.

## Regional tools

- [Czechia](central-europe-archives.md) has parish and archive rules, local catalogues and tools for searching and downloading records under each archive's access rules.
- [France](workspaces.md#french-research-from-the-cli) has IIIF 2.0 and 3.0 downloads, Arkothèque viewers, FamilySearch film lookup (`fr fsfilm`), ten-year indexes and census windows. Search the Centre Généalogique du Dauphiné index (`fr cgd`), check GeneaBank coverage (`fr geneabank`) or follow FranceArchives links. Use `fr classe` for French and Italian conscription classes. Compare local files from Mémoire des hommes (`fr mdh`), INSEE (`fr insee`) or a Geneanet GEDCOM. The [French guide](../engine/skills/archives-fr/SKILL.md) also covers civil registry requests and how to use the Arkothèque viewer in your own browser.
- [Italy](../engine/skills/archives-it/SKILL.md) has archive series and years (`it holdings`), Antenati manifests copied from the browser (`it iiif`) and cached PDF finding aids (`it inventory`). Render an Ivrea conscription index by letter with `it rubrica` or find likely birth years and Italian and Latin name forms with `it window`.

## Checking downloaded scans

Both IIIF commands use the shared brake for the manifest and each image.
`--delay` controls the extra wait between canvases. Even with `--delay 0`,
the archive's limits apply. A stop exits 3. Do not retry while the stop is active.

`fr iiif` and `it iiif` check each image before saving it and check existing
files before skipping them on resume. An error page or incomplete image stops
the download with exit 1. Earlier scans stay in place. If the error names a
saved canvas, inspect that file and move it aside before resuming.

`downloads list` recognizes scans by their file headers, including downloads
without an extension. `downloads ingest` checks the selected batch before
copying or moving any files. If the newest JPEG is an error page, ingest
refuses it instead of picking an older scan. Use `--pattern` to select the
files you want. `--all-files` also accepts documents such as text notes, but
files named as scans still need an image or PDF header.

## Living relatives

The [directory guide](../engine/skills/genealogy-places/directories.md#living-relatives) covers Webmii for web mentions, Hlídač státu for Czech public roles and North Data for company ties. The engine blocks scripts for all three. Check the browser policy with `engine access status webmii`, `engine access status hlidacstatu` or `engine access status northdata`.

## Shared access queue

`engine access` coordinates browser sessions. Sources on the same platform, such as the Arkothèque portals AD38, AD04 and AD83, share a queue, a view budget and stops. Check the source policy first. It says whether scripts are allowed, a browser or explicit permission is required, or only the user can visit.

Use `status` to see the queue and `take --use` to describe a ticket item. The other queue commands are `next`, `done` and `block`. See the [ticket rules](../engine/skills/genealogy-core/tickets.md).

`access check-env` checks the workspace's `.env` for `op://` references. Optional agent sign-in slots also accept plain values. Keep secrets out of Git.

## Optional sign-in

`engine signin` supports `status`, `start` and `report` for sources with a `SigninPolicy` in `sources.py`, including FamilySearch. The [sign-in guide](../engine/skills/genealogy-core/signin.md) explains how an agent can use a preview tab without seeing the credentials in its tool calls. One record per source and machine prevents simultaneous attempts, pauses retries after a failure and limits attempts per hour.

## Optional page reader

`engine page read` loads one public page in Camoufox when a plain fetch or `trawl` returns only part of it. Add `"camoufox"` to `optional_tools` in the workspace's `project.json` to enable it. `engine page setup` installs it into a separate virtual environment (about 700 MB, configurable with `GENEALOGY_CAMOUFOX_HOME`). The engine checks its rate limits and the site's `robots.txt` on each read. A refusal records a stop.

### Routes and consent

The workspace owner can set `GENEALOGY_PAGE_PROXY` in `.env` to add a `vpn` route through a proxy. The `--route` option takes `direct` or `vpn`. Set site defaults with `page_routes` in `project.json`. Both routes share one record of stops and rate limits per site unless the owner sets `"page_proxy_brake": "separate"`.

If the owner configured a FlareSolverr-compatible service with `GENEALOGY_PAGE_SOLVER`, Camoufox can hand it an unresolved bot check once on the same route. `GENEALOGY_PAGE_PROXY_SOLVER` holds the proxy address as seen by the solver's container.

`engine page layers <site>` shows the last result for each layer (`reader`, `robots`, `trawl`, `browser`, `user`) and which to try next. The engine prefers a layer that worked in the last 30 days, then the first open one. It skips failed or refused layers for 24 hours. It tracks direct browser visits separately from visits through a site's own search or links. A stop holds the refused layer and the layers below it.

The following settings in `project.json` let an agent ask for permission. Each requires the value `"ask"`. Explain the restriction and get the user's consent in the question dialog before recording an allowance. An allowance lasts at most 24 hours. Never click through a CAPTCHA or sign-in page.

| Setting | Command and limits |
| --- | --- |
| `vpn_override` | `engine page override <site> --hours N --reason ...` opens the VPN route for one stopped site. The direct route stays stopped. The VPN route keeps separate limits. `engine brake status` shows the override and reason. |
| `gate_click` | `engine page gate <url> --allow --hours N --reason ...` records permission to click a "click to continue" gate on one source, such as an Arkothèque portal. Check with `engine page gate <url>`. |
| `load_check` | `engine page load-check <url> --allow --hours N --reason ...` records separate permission to load one Arkothèque portal's JavaScript check once in the workspace browser with `fr arko fetch --load-check`. |
| `robots_override` | `engine page robots <site> --allow --hours N --reason ...` allows the reader to read one site despite its `robots.txt`, from this workspace only. Stops, view limits and source policies still apply. |
| `layer_consent` | `engine page layers <site> --allow <layer> --hours N --reason ...` records permission for one layer (`trawl` or `browser`) on one site. Here the user's own request in the current chat also counts (`--source chat`). Permission never lifts a stop or applies to a night run. |

See the agent instructions in [`trawl.md`](../engine/skills/genealogy-core/trawl.md) and the Arkothèque section of [`archives-fr`](../engine/skills/archives-fr/SKILL.md).

## Optional workspace browser

`engine browser status` checks the browser the workspace owner runs. The engine never starts, configures or disguises it. Add `"workspace-browser"` to `optional_tools` and choose a `workspace_browser` backend in `project.json`.

- `{"backend": "cdp", "endpoint": "http://127.0.0.1:9222"}` attaches to Chromium started with `--remote-debugging-port`. Only HTTP on 127.0.0.1, ::1 or localhost is accepted. The engine rebuilds the endpoint before use and fetches images only from the portal's own origin. `engine browser setup` installs Playwright in a separate virtual environment. Set `GENEALOGY_BROWSER_HOME` to change its location.
- `{"backend": "ardia"}` uses the [Ardia](https://ardia.dev/) CLI with the Command Line plugin enabled. Put `ardia` on `PATH` or set `ARDIA_BIN`.

`fr arko fetch` opens an Arkothèque viewer in this browser and saves full-size views in the scan folder under a ticket and the engine's rate limits. It clicks a "click to continue" gate only with `--click-gate` and a live `page gate` allowance, on the portal's own origin. It never clicks a CAPTCHA or sign-in page.

The agent sees every tab of that browser, so give it a profile used only for archive work. Here is one setup for a headless server.

```bash
Xvfb :51 -screen 0 1600x1000x24 -nolisten tcp &
DISPLAY=:51 openbox &
DISPLAY=:51 google-chrome --user-data-dir="$HOME/.local/share/genealogy-chrome/profile" \
  --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 &
x11vnc -display :51 -localhost -rfbport 5901 -passwdfile "$HOME/.local/share/genealogy-chrome/vncpw" -forever &
# from your desktop: ssh -L 5901:localhost:5901 <server>, then a VNC viewer on localhost:5901
```
