# Arkothèque downloads in a browser the user drives

On 21 December 2026 AD38's firewall refused the T3 preview browser on its first page load ("Attack detected", HTTP 403). It was one request from an address that had sent only a few during the day. The same address, on the same day, loaded the same viewer page without trouble in an ordinary Chrome driven by a person: once on the user's desktop, and once in Google Chrome on the workspace machine, opened over VNC. The preview browser runs the portal's new anti-scraping check by itself and is refused. Real Chrome gets the "click to continue" gate, and passes when the person clicks it. The preview browser reports no plugins, a common sign of automation, which is the likely reason.

AD38 also moved to a new viewer ("changement de visionneuse"). A network log taken in the new viewer shows that what the downloader relies on hasn't changed:

- the info endpoint `/_recherche-api/visionneuse-infos/<moteur>/<fiche>/<field>/image/<id>`;
- `medias[0].sources[n].src`;
- the IIIF level-2 image service under `/_recherche-images/show/...`.

So `fr arko js` still works, and the `url` values in `data/volumes.json` still parse.

What changes is who runs the browser. For the Arkothèque portals, the T3 preview tab is off limits. The downloader runs in a browser the user drives. The agent prepares the batch, takes and releases the ticket, and files the views, but never controls the browser.

## 1. The route

1. The agent takes the access ticket and prints the script, as now (`engine access take`, then `fr arko js ... --ticket`).
2. The agent shows the user the viewer URL and the script (in T3, with `send_to_user`). The user:
   - opens the viewer URL in their browser and clicks the gate if it shows;
   - opens DevTools (F12) → Console and pastes the script. Chrome asks once per profile to type "allow pasting" first. On the first batch, Chrome also asks whether the site may download multiple files; the user allows it once for the portal.
3. The script downloads the batch one view at a time, as now. At the end it also saves `<prefix>-status.txt`, holding the same line `fr arko status-js` prints ("done 97:1079897 …" or the `BLOCKED` / `ERROR` line). The user doesn't have to copy anything back.
4. The agent collects from the folder the browser saves into: `fr arko collect --from-dir <folder> <dest> --prefix ... --views ... --ticket <ticket>`. With `--from-dir`, collect:
   - builds the download list from the folder;
   - reads `<prefix>-status.txt` for the sizes the server sent, so `--status` isn't needed;
   - takes Chrome's renamed duplicates (`<prefix>-vue-N (1).jpg`) as later copies, the newest file winning.

   A `BLOCKED` or `ERROR` status makes `collect` exit 1, print the reason, and copy nothing. The agent then runs `fr arko stop` as the skill already says.

The folder is the user's browser download folder. On the same machine as the workspace, the agent reads it directly. Anywhere else, the user copies the files over, or `--from-dir` points at a synced folder. The engine knows no machine-specific paths.

## 2. A browser on the workspace machine (optional)

When the workspace lives on a headless server, the user can drive a real browser there over VNC, so downloads land where the agent can read them. The README gets a short, generic recipe:

- a virtual display (`Xvfb`), a window manager, Chrome with its own profile and download folder;
- `x11vnc` listening on localhost only, with a password file, reached through `ssh -L`.

The engine doesn't start or manage this session. The browser stays the user's: the agent doesn't automate it, and doesn't attach to it through the DevTools protocol.

## 3. Steering (`archives-fr/SKILL.md`)

- The Arkothèque section says the T3 preview browser is refused by these portals' firewall (since 21 Dec 2026). Agents don't open them in a preview tab, and `preview_evaluate` no longer runs the downloader there. Step 1's gate-click rule (PR #199) no longer applies to Arkothèque, because the user's browser shows the gate to the user. The rule stays in the engine for other portals.
- The steps become: take the ticket → print the script → hand the URL and script to the user → wait for the user's "done" → `collect --from-dir`. Batches stay at 20 views or fewer, with the same pacing and the same block handling.
- The agent never asks the user to reload after a block, or to try another browser or network to get past one.

`genealogy-core/trawl.md` gets one line: a portal that refuses the preview browser is worked in the user's browser, as above.

## 4. Docs

The README's Arkothèque line and the `fr arko` help text mention the user's browser and `--from-dir`.

## Lifecycle

No user-created things. Download files stay in the user's folder; `collect` copies and never deletes, as now.

## Done when

- At the end of a run, `fr arko js` output saves `<prefix>-status.txt` holding the status line (checked by running the script's text through the existing JS-string tests: the status download and its name).
- `fr arko collect --from-dir <dir>`:
  - copies `<prefix>-vue-N.jpg` for the wanted views;
  - takes `<prefix>-vue-N (k).jpg` as later copies, so the newest wins;
  - checks sizes against `<prefix>-status.txt` when present, and lists mismatches under `size_mismatch`;
  - exits 1 and copies nothing when the status says `BLOCKED` or `ERROR`;
  - releases the ticket with `--ticket` as now.
- `collect` with a JSON download list behaves as before.
- `archives-fr/SKILL.md`, `trawl.md` and README describe the route as in sections 1 to 4, and no longer tell agents to use the preview tab for Arkothèque.
- The gate (`TMPDIR=~/.cache/gpr uvx --from pytest pytest -q -p no:cacheprovider`) passes.
- One live batch of 3 to 5 AD38 views, run by the user in the VNC Chrome and collected with `--from-dir`, lands in a scan folder. This is checked after merge, under a ticket.

## Build

One task, test first: tests in the existing `fr arko` test file for the status file and `--from-dir`, then `arko_downloader_js`, `collect_arko_downloads` / the CLI, then the docs.
