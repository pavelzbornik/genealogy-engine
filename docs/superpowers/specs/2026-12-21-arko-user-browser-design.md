# Workspace browser: Arkothèque downloads in a real browser the agent drives

## Why

On 21 December 2026 AD38's firewall refused the T3 preview browser on its first page load ("Attack detected", HTTP 403). The machine had sent only a few requests that day. Later the same day, from the same address, the same viewer page loaded in:

- an ordinary Chrome on the user's desktop;
- Google Chrome on the workspace machine, driven by the user over VNC;
- that same Chrome driven by an agent over the DevTools protocol (CDP) on localhost. The portal showed its "click to continue" gate, the agent clicked it under the user's `page gate` allowance (PR #199), and it then fetched full-size views with no block;
- Ardia, a Chromium-based browser with its own agent CLI, driven by an agent. It also fetched a full-size view with no block.

The preview browser reports no plugins and runs the portal's new check by itself, and it is refused. Real browsers are let through, and get the gate to click when the portal wants it.

AD38 also moved to a new viewer, but nothing the downloader relies on changed:

- the info endpoint `/_recherche-api/visionneuse-infos/<moteur>/<fiche>/<field>/image/<id>`;
- `medias[0].sources[n].src`;
- the IIIF level-2 image service, where `src + /full/full/0/default.jpg` is the full-size view.

The `url` values in `data/volumes.json` still parse.

Browser downloads were the weak point in the test. Playwright points them into its own temporary folder and drops them when it disconnects, and the T3 preview keeps only 20 downloads. Fetching the image inside the page (same origin, with the gate's cookie) and handing the bytes to the engine avoids downloads altogether.

## 1. The workspace browser (optional tool)

A **workspace browser** is a real browser the owner runs on the workspace machine. Agents may drive it for sources that refuse automated or preview browsers.

- It is off unless `project.json` lists `"workspace-browser"` in `optional_tools` and says which backend to use:
  - `"workspace_browser": {"backend": "cdp", "endpoint": "http://127.0.0.1:9222"}` attaches to any Chromium (Google Chrome, Ardia, Chromium) started with `--remote-debugging-port`;
  - `"workspace_browser": {"backend": "ardia"}` drives Ardia through its own CLI (`ardia browse script`), found on `PATH` or through `$ARDIA_BIN`.
- The engine never starts, installs, configures or disguises the browser. It doesn't change fingerprints, simulate a person's input, or patch anything. The owner starts the browser. The README shows a generic way to run one on a headless server: Xvfb, a window manager, Chrome with its own profile, and x11vnc on localhost reached through `ssh -L`.
- The `cdp` backend refuses an endpoint that isn't loopback (`127.0.0.1`, `::1`, `localhost`). That port gives full control of the browser.
- The `cdp` backend needs Playwright. `engine browser setup` installs it into its own virtualenv (`~/.local/share/genealogy-engine/browser`, or `$GENEALOGY_BROWSER_HOME`), as `engine page setup` does for Camoufox. The engine runs a small runner there and talks to it with one JSON line per message, as the page reader does. The `ardia` backend needs nothing extra.
- `engine browser status` prints the backend, whether it is reachable, the user agent (cdp) or the CLI version (ardia, whose script context has no browser user agent without opening a tab), and the number of open tabs. It never prints tab URLs or titles.
- The agent sees and can act on every tab in that browser. The README and skill say to give it a profile used only for archive work, with no personal logins.

Both backends implement one small interface (`engine/adapters/common/workspace_browser.py`):

- `open(url) -> {title, url, gate, blocked}` opens a new tab and reports what it shows. `gate` is the "click to continue" interstitial (the page reader's `CHALLENGE` patterns), and `blocked` is a block page.
- `click_gate(tab)` clicks the interstitial's continue button once and reports the state again. Ardia sends mouse input only to a shown tab, so its backend first runs `ardia browse tab <id> --show` (the id checked against a strict pattern), and its locators take only literal text, anchors, `|` and `/i`.
- `fetch_image(tab, path) -> bytes` fetches a same-origin path inside the tab and returns the body, with the HTTP status and content type.
- `close(tab)` closes only tabs the engine opened.

## 2. `fr arko fetch`

`fr arko fetch <viewer_url> --views 97-116 --dest <scan folder> --ticket <ticket> [--delay 6] [--click-gate]` replaces `fr arko js` + `collect` on the workspace-browser route. It:

1. refuses without the workspace browser (exit 2, with the next step: "the owner turns on workspace-browser, or the user downloads by hand");
2. checks the brake and the ticket, as `fr arko js` does;
3. opens the viewer URL in a new tab. On a block page it runs `fr arko stop` and exits 3. On a gate it runs the `page gate` check:
   - it clicks only with `--click-gate` (passed only in the conversation where the agent recorded the user's yes), a live allowance, the Arkothèque "click to continue" text (never a CAPTCHA or sign-in), and the tab still on the portal's origin; then once. If the gate is still there, it exits 4 ("ask the user"), and a block page after the click exits 3 with a stop;
   - without one, it exits 4 and prints what the agent should ask the user (the PR #199 dialog);
4. reads the info JSON in the tab and fetches each view's full image, at least `--delay` seconds apart (default 6, minimum 3), taking a brake turn for each. It writes `dest/vue-N.jpg` only when the body is a JPEG, and treats a 403 or 654-byte answer, or "Attack detected" / "request has been blocked", as a block (stop, exit 3);
5. prints `{"copied": [...], "missing": [...]}` and releases the ticket with the views it fetched, then closes its tab.

Batches stay at 20 views or fewer, and the existing ticket queue, the 30-per-hour budget and the 10-minute pause apply unchanged. `fr arko js`, `status-js` and `collect` stay for the manual route: a person runs the script in their own browser.

## 3. Steering

- `archives-fr/SKILL.md`, Arkothèque section:
  - The T3 preview browser is refused by these portals' firewall (since 21 Dec 2026), so agents don't open them in the preview.
  - With the workspace browser on, they use `fr arko fetch`.
  - On exit 4 they follow the PR #199 dialog: offer "I'll click it in the workspace browser" first, then "Let the agent click it for N hours in this workspace". They record only that second answer with `page gate --allow`, then run `fetch` again.
  - Exit 3 is a block: tell the user, no retry, by no route.
  - Without the workspace browser, the agent tells the user AD38 needs it, or a manual download with `fr arko js`, or FamilySearch microfilm where it covers the register.
- `trawl.md`: one line saying sources that refuse the preview browser go through the workspace browser where the owner turned it on.
- An agent never edits `optional_tools` or `workspace_browser`, and never starts or restarts the owner's browser.

## 4. Docs

The README covers the workspace-browser tool: its settings, both backends, `engine browser setup|status`, the VNC recipe, and the dedicated profile. The `fr arko` help text lists `fetch`.

## Lifecycle

No user-created things. The owner's settings live in `project.json`, edited by hand. Fetched views go to the scan folder, and nothing is deleted.

## Done when

- **Without the tool:** `engine browser status` and `fr arko fetch` exit 2 with the next step when `workspace-browser` isn't in `optional_tools`.
- **Endpoint check:** the `cdp` backend refuses a non-loopback endpoint (exit 2).
- **Fake backend tests** (no real browser) for `fr arko fetch`:
  - **Ticket and spacing:** it checks the ticket, takes a brake turn per view, and keeps the delay.
  - **Files:** it writes only JPEG bodies, and releases the ticket with the count it fetched.
  - **Gate, no allowance:** exit 4 with the dialog text, no click.
  - **Gate, live allowance:** exactly one click.
  - **Gate after the click:** exit 4.
  - **Block page:** on open, after the click, or as an image answer (403, 654 bytes, block text), it records a stop and exits 3.
- **Backend tests:**
  - the `ardia` backend builds its `ardia browse script` call without shell interpolation of the URL, using `--out` for image bytes;
  - the `cdp` runner's line protocol is tested with a fake browser.
- **Docs:** `archives-fr/SKILL.md`, `trawl.md` and README describe the route as in sections 1 to 4.
- **Gate:** `TMPDIR=~/.cache/gpr uvx --from pytest pytest -q -p no:cacheprovider` passes.
- **Live, after merge, each under its own ticket:** a 3-view AD38 batch with `fr arko fetch` through each backend (the VNC Chrome over CDP, and Ardia) lands in a scan folder.

## Build

Test-first throughout; one commit per task.

1. `workspace_browser.py`: the settings, the interface, the loopback check, the `ardia` backend, the `cdp` backend with its runner and `engine browser setup|status`.
2. `fr arko fetch` in `engine/adapters/fr/arko.py` and the CLI, on a fake backend.
3. Docs: README, `archives-fr/SKILL.md`, `trawl.md`, and the `fr arko` help.
