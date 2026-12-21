# Owner-allowed click on "click to continue" gates

Follow-up to `2026-12-20-vpn-override-design.md` and PR #198. The Arkothèque portals (AD38, AD04, AD83) now show an interstitial gate before any page, robots.txt included: "Anti-scraping protection. Move the mouse … or click to continue", titled "Checking your browser". The page reader treats it as a bot check (exit 1). The archive skill sends Arkothèque work to the browser tab (in T3, the preview browser) and tells the agent not to get past the cookie check, so today the gate needs the user to click it every time it shows.

The owner wants to be able to let the agent click it, with each use an explicit user action. Two layers, both needed, neither one the agent can supply alone:

1. The owner turns the feature on per workspace, by hand, as with `vpn_override`.
2. Each time, the user says yes in the agent's question dialog, and the agent records that answer as a time-limited allowance for one source.

The engine cannot prove who answered the dialog; both type into the same session. It makes the decision explicit and recorded: no live allowance, no click.

The click happens in the browser tab the agent already uses for Arkothèque downloads. The engine gains no browser automation: no mouse simulation in the page reader, and the page reader keeps refusing sources with access tickets.

## 1. The owner allows it per workspace

`project.json` gets `"gate_click": "ask"`. Without it, `engine page gate` never allows a click and the steering tells the agent not to offer one. No other value exists for now. There is no command that sets the key.

## 2. `engine page gate`

- `engine page gate <url>` checks. It prints JSON and exits with:
  - 0 when `gate_click` is `"ask"`, the URL's source has a live allowance, and the source is not stopped in `brake`: `{"click": true, "source": "ad38", "until": ..., "reason": ...}`.
  - 2 when the workspace has no `gate_click: "ask"`, the URL belongs to no known source, or there is no live allowance: `{"click": false, "reason": ...}`.
  - 3 when the source is stopped: `{"click": false, "stopped_until": ...}`.
  It takes no brake turn and needs no Camoufox, so it works without `optional_tools`.
- `engine page gate <url> --allow --hours N --reason "<text>"` records an allowance for the URL's source (for example `ad38`) for `N` hours (1 to 24, default 2). `--reason` is required and quotes the user's answer from the dialog. It refuses (exit 2) without `gate_click: "ask"` or for an unknown source, and exits 3 while the source is stopped. Running it again replaces the allowance.
- `engine page gate <url> --clear` ends it early, and `engine page gate --list` prints the live allowances.
- The allowance lives in the source's brake record in the brake's state folder, next to the VPN override, and holds only for the workspace that recorded it (its real path is stored with it), and only while that workspace has `gate_click: "ask"`. It is per source: a yes for AD38 doesn't cover AD04, though both share one brake group. `engine brake status` shows a live allowance with its workspace. An entry that isn't well formed (non-numeric or infinite times, longer than 24 hours, no reason) counts as no allowance.

## 3. Steering (`archives-fr/SKILL.md`, `genealogy-core/trawl.md`)

In the Arkothèque section, which already covers tickets, pacing and blocks:

- Take the access ticket before opening the viewer, since the gate shows on the first page load.
- When the tab shows the "click to continue" gate, run `engine page gate <url>`.
  - Exit 0, and the user's yes was given in this conversation (the agent ran `--allow` after it): click the gate once in the tab (`preview_act`). If the viewer loads, carry on under the same ticket. Exit 0 from an allowance recorded in another conversation is not a yes: ask as below. A night run never clicks.
  - Exit 2 in a workspace with `gate_click: "ask"`: ask the user in the question dialog (`AskUserQuestion` in Claude Code, `request_user_input` in Codex). Name the portal and say the gate is the site's anti-scraping check. Offer "I'll click it myself" first, then "Let the agent click it for N hours in this workspace". Record only that second answer with `--allow`, quoting it in `--reason`, then check again and click. Any other answer, or no dialog available (a night run), means the user clicks or the work waits.
  - Exit 2 without the key: ask the user to click it in the tab, as today, and don't mention the setting as something to turn on.
  - Exit 3: the portal is stopped; release the ticket and tell the user.
- Never run `--allow` without that dialog answer in this session, never reuse an answer from another conversation, and never edit `gate_click` in `project.json`.
- If the gate shows again right after the click, don't click again: ask the user. A block page ("Attack detected", "Your request has been blocked") after the click is a refusal: `fr arko stop` as the skill already says.
- The rule covers only interstitials that ask for a click or mouse movement. A CAPTCHA (image puzzle, Turnstile, hCaptcha) or a sign-in page is never clicked through; ask the user.

`trawl.md` gets one line saying the page reader still exits 1 on this gate and pointing to the archive skill's rule.

The tickets and the brake still set the pace; the click opens no extra views.

## 4. Docs

README's optional-settings list gets `gate_click`. The archives-fr sentence "don't try to get past the check" changes to say the check stays off limits for scripts and the shell, and that the tab gate follows the rule above.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| `gate_click` setting | owner edits `project.json` | `project.json` | owner edits `project.json` | owner deletes the key | no command sets it, so an agent has no way to turn it on |
| Gate allowance | `page gate <url> --allow`, after a dialog yes | `page gate --list`, `brake status` | run `--allow` again (new hours and reason) | `page gate <url> --clear`, or it expires | a stop on the source blocks the click but keeps the allowance; no archive, since it expires within 24 h |

## Done when

- With `"gate_click": "ask"` and no allowance, `engine page gate <AD38 viewer URL>` exits 2. After `--allow --hours 2 --reason "..."`, it exits 0 with `"click": true`, `until` and `reason`.
- Without the key, `--allow` exits 2 and the check exits 2, even when another workspace recorded an allowance in the shared folder.
- An allowance for `ad38` doesn't make the check pass for `archives04.fr`.
- An allowance recorded in one workspace doesn't make the check pass in another workspace that also has `gate_click: "ask"`.
- Malformed allowance entries (null, string or infinite times, longer than 24 hours, no reason) count as none and crash neither the check, `--list`, `--clear` nor `brake status`.
- `--allow` without `--reason`, with hours outside 1 to 24, or for an unknown host exits 2. `--clear` ends the allowance, and `--list` shows only live allowances.
- A stop recorded on the Arkothèque group makes the check exit 3 and takes no brake turn.
- `archives-fr/SKILL.md`, `trawl.md` and README describe the rule as in sections 3 and 4.
- The gate (`TMPDIR=~/.cache/gpr uvx --from pytest pytest -q -p no:cacheprovider`) passes.

## Build

One task, test first: tests in `tests/test_page_reader.py` for the Done-when cases, then the allowance store in `brake.py` (beside the override functions), `page_reader.gate(...)` and the `engine page gate` subcommand in `engine/__main__.py`, then the docs.
