# Optional page reader and brake source groups

Two changes that came out of a review of the blocks agents hit in the family workspaces (December 2026).

## Why

- **Geneanet family trees.** On `gw.geneanet.org`, the T3 preview got Cloudflare's "Just a moment..." page with a 403 (7 Dec). `trawl` loads person pages, but its `read` returns only the tree owner's notes and drops the parents, spouses and children (`trawl.md`). On 20 Dec, Camoufox (a Firefox build that presents a normal browser fingerprint) loaded a public person page and a search page with no check, and its rendered text held the whole profile.
- **Arkothèque portals.** On 5 Dec, AD38's firewall blocked ser8 at 15:48 after about 290 views in 20 minutes from two threads. At 19:06 AD04, another Arkothèque portal, answered "Attack detected" on its homepage, the first request of that session. It reopened the next day and has worked under the brake's pacing since. The likely cause is a firewall shared across the platform's portals. The brake gives each portal its own queue, budget and stop, so it could not hold the other portals off.

## 1. Brake source groups

- `Source` gets an optional `group: Optional[str]`. AD38, AD04 and AD83, the three sources that use `_ARKOTHEQUE_BROWSER`, get `group="arkotheque"`.
- `brake._site_group(host)` returns the group name for a host of a grouped source. All brake state for those hosts then lives in one record (`arkotheque.json`):
  - a stop on one portal (`stop_site`, `access block`, a ban-text match) stops every portal in the group, with the usual escalating durations;
  - `wait_turn` spaces requests across the group;
  - `engine access take` uses the same key, so the group has one FIFO queue and one hourly view budget (30 views an hour in batches of 20 with a 10-minute pause, today's `_ARKOTHEQUE_BROWSER`, now shared instead of per portal).
- Sources in one group must share one `BrowserPolicy`; a registry test enforces it.
- Existing per-host records (`archives04.fr.json` and others) are no longer read for these hosts. A stop recorded there before the upgrade is lost; none is active today.

## 2. Optional page reader (`engine page`)

A fallback for reading one public page when `trawl` gets a bot check it cannot pass, or returns too little (Geneanet person pages). It follows the general rule that new external tools are optional and the workspace owner turns them on.

### Turning it on

- The workspace's `project.json` lists it: `"optional_tools": ["camoufox"]`. Tracked in git, so every machine and agent sees the same choice.
- The machine has it installed. `engine page setup` creates a virtualenv at `~/.local/share/genealogy-engine/camoufox` (or `$GENEALOGY_CAMOUFOX_HOME`), installs `camoufox` into it and downloads its browser (about 700 MB). The engine never installs it on its own.
- Otherwise `engine page read` exits 2 and says what is missing, and that the agent should use `trawl` or ask the user.

### `engine page read <url> [--wait S] [--screenshot PATH] [--html]`

Runs the bundled reader script in the Camoufox virtualenv under Xvfb (`xvfb-run`), with a visible (not headless) browser, and prints one JSON object: `url`, `final_url`, `title`, `challenge` (a bot check still showing), `text` (the rendered page text), and `html` with `--html`.

Before it opens the page:

1. Refuses a source with a browser policy in `sources.py` (FamilySearch, the Arkothèque portals and other ticketed portals): those are read in the preview tab under `engine access`. Exit 2.
2. Refuses a host the brake has stopped (exit 3), and waits for the host's turn (`brake.wait_turn` on the host, so the script ban in `check_banned` does not apply, as with `trawl`).
3. Loads `/robots.txt` in the same browser and refuses a path it disallows for `*` (exit 2). A robots.txt that does not load counts as allowing everything, as RFC 9309 says.

After it loads the page:

- A refusal, meaning a redirect to Geneanet's `view_limit_redirect`, or a title or body of "Attack detected" or "Your request has been blocked", records a brake stop for the host and exits 3.
- A bot check still showing after `--wait` seconds (default 30) exits 1 with `challenge: true` and records no stop. A check is not a refusal.

### Limits

The same as `trawl`: one page at a time, never search sweeps or scan downloads. Every tool on the machine shares one IP and so one per-site view budget. The Geneanet rule in `sources.py` and `trawl.md` names `trawl` and `engine page read` as the two allowed readers for single pages.

## Out of scope

- VPNs or other IP rotation to get past a per-IP view cap. That would evade Geneanet's limit and its terms.
- Using the page reader on ticketed portals, for sign-in, or for scan downloads.
- nodriver or other Chromium-based stealth browsers (they overlap with `trawl`).

## Lifecycle

No user-owned records are created. `optional_tools` is edited in `project.json` by hand, and `engine page setup` installs into a folder the user can delete.

## Done when

- `uvx --from pytest pytest -q` passes.
- A test shows a stop recorded on `archivesenligne1.archives-isere.fr` makes `wait_turn("archives04.fr")` raise `Stopped`, and `access take ad04` reads the budget AD38 used.
- `engine page read <url>` in a workspace without `optional_tools` exits 2 with "not enabled".
- `engine page read` on a FamilySearch URL exits 2, on a stopped host exits 3, on a robots-disallowed path exits 2 (tests with a fake reader).
- With Camoufox set up on ser8, `engine page read "https://gw.geneanet.org/garric?lang=en&n=hugo&oc=0&p=victor"` in a workspace with `optional_tools: ["camoufox"]` prints `challenge: false` and text that names Victor Hugo's parents.
- The budgeted `SKILL.md` files are not larger than before; the docs go to `trawl.md`.

## Build

1. **Brake groups.** `sources.py` (`group` field, Arkothèque sources), `brake.py` (`_site_group`), `access.py` (state key from `_site_group`), tests in `tests/test_sources_registry.py` and a new `tests/test_brake_groups.py`. Depends on: none.
2. **Page reader.** New `engine/adapters/common/page_reader.py` (gating, robots, brake, result handling) and `engine/adapters/common/page_reader_runner.py` (the script run inside the Camoufox virtualenv), CLI `engine page setup|read` in `engine/__main__.py`, `tests/test_page_reader.py` with an injected fake runner, `tests/test_cli_lifecycle.py` classification. Depends on: 1 (uses `_site_group` for the stop key).
3. **Docs.** `engine/skills/genealogy-core/trawl.md` (when to use the page reader, opt-in, limits), the Geneanet `ban_message` in `sources.py`, `engine/skills/archives-fr/SKILL.md` only if it stays within budget, README. Depends on: 2.
