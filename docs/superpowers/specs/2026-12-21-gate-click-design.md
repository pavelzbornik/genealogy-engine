# Owner-allowed click on "click to continue" gates

Follow-up to `2026-12-20-vpn-override-design.md` and PR #198. The Arkothèque portals (AD38, AD04, AD83) now show an interstitial gate before any page, robots.txt included: "Anti-scraping protection. Move the mouse … or click to continue", titled "Checking your browser". The page reader treats it as a bot check (exit 1). The archive skill sends Arkothèque work to the browser tab (in T3, the preview browser) and tells the agent not to get past the cookie check, so today the gate needs the user to click it every time it shows.

The owner wants to be able to let the agent click it. Whether to do so is the owner's choice, as with `vpn_override`: off by default, set only by the owner, never by an agent. The engine supplies the setting and a check, and the steering supplies the rule.

The click happens in the browser tab the agent already uses for Arkothèque downloads. The engine gains no browser automation: no mouse simulation in the page reader, and the page reader keeps refusing sources with access tickets.

## 1. The owner allows it per workspace

`project.json` gets `"gate_click": [<name>, ...]`, a list of brake groups or source names from `sources.py`, for example `["arkotheque"]` or `["ad38"]`. A name that is neither is an error. Without the key, or with an empty list, no gate is clicked anywhere. The owner edits or removes the key by hand, as with `vpn_override` and `page_routes`; there is no command to set it, so an agent has no command that turns it on.

## 2. `engine page gate <url>`

Prints JSON and exits with:

- 0 when the URL's source, or its brake group, is listed in `gate_click` and the source is not stopped in `brake`: `{"click": true, "source": "ad38", "group": "arkotheque"}`.
- 2 when it is not listed, or the URL belongs to no known source: `{"click": false, ...}` with a `reason`.
- 3 when the source is stopped: `{"click": false, "stopped_until": ...}`.

It reads `project.json` and the brake without taking a turn, and needs no Camoufox, so it works without `optional_tools`. A bad `gate_click` value exits 2 with the expected shape.

## 3. Steering (`archives-fr/SKILL.md`, `genealogy-core/trawl.md`)

In the Arkothèque section, which already covers tickets, pacing and blocks:

- Take the access ticket before opening the viewer, since the gate shows on the first page load.
- When the tab shows the "click to continue" gate, run `engine page gate <url>`.
  - Exit 0: click the gate once in the tab (`preview_act`). If the viewer loads, carry on under the same ticket.
  - Exit 2: ask the user to click it in the tab, as today.
  - Exit 3: the portal is stopped; release the ticket and tell the user.
- If the gate shows again right after the click, don't click again: ask the user. A block page ("Attack detected", "Your request has been blocked") after the click is a refusal: `fr arko stop` as the skill already says.
- The rule covers only interstitials that ask for a click or mouse movement. A CAPTCHA (image puzzle, Turnstile, hCaptcha) or a sign-in page is never clicked through; ask the user.

`trawl.md` gets one line saying the page reader still exits 1 on this gate and pointing to the archive skill's rule.

The engine can't tell whether the agent or the user clicked. As with `vpn_override`, the owner's setting decides whether the rule applies, and the tickets and the brake still set the pace.

## 4. Docs

README's optional-settings list gets `gate_click`. The archives-fr sentence "don't try to get past the check" changes to say the check stays off limits for scripts and the shell, and that the tab gate follows the rule above.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| `gate_click` setting | owner edits `project.json` | `project.json`; `engine page gate <url>` shows its effect | owner edits `project.json` | owner deletes the key | no command sets it, so an agent cannot turn it on |

## Done when

- `engine page gate https://archivesenligne1.archives-isere.fr/...` exits 0 with `"click": true` in a workspace with `"gate_click": ["arkotheque"]`, and exits 2 with `"click": false` without the key.
- `["ad04"]` allows `archives04.fr` and refuses the AD38 host. An unknown name in the list exits 2 with the expected shape.
- A stop recorded on the Arkothèque group makes `engine page gate` exit 3 and takes no brake turn.
- `archives-fr/SKILL.md`, `trawl.md` and README describe the rule as in sections 3 and 4.
- The gate (`TMPDIR=~/.cache/gpr uvx --from pytest pytest -q -p no:cacheprovider`) passes.

## Build

One task, test first: tests in `tests/test_page_reader.py` for the Done-when cases, then `page_reader.gate(root, url)` and the `engine page gate` subcommand in `engine/__main__.py`, then the docs.
