# Optional page reader and brake source groups

Two changes that came out of a review of the blocks agents hit in the family workspaces (December 2026).

## Why

- **Geneanet family trees.** On `gw.geneanet.org`, the T3 preview got Cloudflare's "Just a moment..." page with a 403 (7 Dec). `trawl` loads person pages, but its `read` returns only the tree owner's notes and drops the parents, spouses and children (`trawl.md`). On 20 Dec, Camoufox (a Firefox build that presents a normal browser fingerprint) loaded a public person page and a search page with no check, and its rendered text held the whole profile.
- **Arkothèque portals.** On 5 Dec, AD38's firewall blocked the agent machine at 15:48 after about 290 views in 20 minutes from two threads. At 19:06 AD04, another Arkothèque portal, answered "Attack detected" on its homepage, the first request of that session. It reopened the next day and has worked under the brake's pacing since. The likely cause is a firewall shared across the platform's portals. The brake gives each portal its own queue, budget and stop, so it could not hold the other portals off.

## 1. Brake source groups

- `Source` gets an optional `group: Optional[str]`. AD38, AD04 and AD83, the three sources that use `_ARKOTHEQUE_BROWSER`, get `group="arkotheque"`.
- `brake._site_group(host)` returns the group name for a host of a grouped source. All brake state for those hosts then lives in one record (`arkotheque.json`):
  - a stop on one portal (`stop_site`, `access block`, a ban-text match) stops every portal in the group, with the usual escalating durations;
  - `wait_turn` spaces requests across the group;
  - `engine access take` uses the same key, so the group has one FIFO queue and one hourly view budget (30 views an hour in batches of 20 with a 10-minute pause, today's `_ARKOTHEQUE_BROWSER`, now shared instead of per portal).
- Sources in one group must share one `BrowserPolicy`, request spacing and block text; a test enforces it. AD04 and AD83 take AD38's block text ("Attack detected", "Your request has been blocked").
- Existing per-host records (`archives04.fr.json` and others) are still read: a live stop there stops the group, and views booked there count towards the group's budget, so the upgrade loses nothing. A new stop is also copied into every member's per-host record, so an older engine copy still running during the rollout stops too. New bookings and tickets go to `arkotheque.json` only: every `engine` command is a new process and the rollout updates both workspaces at once, so only a command already running sees the old records, and a ticket granted before the upgrade expires within its 15-minute lease.

## 2. Optional page reader (`engine page`)

A fallback for reading one public page when `trawl` gets a bot check it cannot pass, or returns too little (Geneanet person pages). It follows the general rule that new external tools are optional and the workspace owner turns them on.

### Turning it on

- The workspace's `project.json` lists it: `"optional_tools": ["camoufox"]`. Tracked in git, so every machine and agent sees the same choice.
- The machine has it installed. `engine page setup` creates a virtualenv at `~/.local/share/genealogy-engine/camoufox` (or `$GENEALOGY_CAMOUFOX_HOME`), installs `camoufox` into it and downloads its browser (about 700 MB). The engine never installs it on its own.
- Otherwise `engine page read` exits 2 and says what is missing, and that the agent should use `trawl` or ask the user.

### `engine page read <url> [--wait S] [--screenshot PATH] [--html]`

Runs the bundled reader script in the Camoufox virtualenv under Xvfb (`xvfb-run`), with a visible (not headless) browser, and prints one JSON object: `url`, `final_url`, `title`, `challenge` (a bot check still showing), `text` (the rendered page text), and `html` with `--html`.

Before it opens the page:

1. Refuses a source with a browser policy, a sign-in policy or `automated_browser=False` (Libra Memoria, BillionGraves, Find a Grave) in `sources.py` (FamilySearch, the Arkothèque portals and other ticketed portals): those are read in the preview tab under `engine access`. Exit 2.
2. Refuses a site the brake has stopped (exit 3) before it starts the browser. The runner then asks the engine for a brake turn right before each navigation, robots.txt and then the page, so a stop recorded in between still prevents the page (`brake.wait_turn` on the site, so the script ban in `check_banned` does not apply, as with `trawl`). The site is the source's brake key when `sources.py` knows it (`geneanet.org` covers `gw.` and `en.geneanet.org`), else the host.
3. Loads `/robots.txt` in the same browser and refuses a path it disallows for `*`, the brake's tool name `rodokmen` or `Claude-User` (exit 2), with RFC 9309 matching (`*` and `$` patterns, longest match, Allow wins a tie, paths and rules compared after percent-encoding normalization). A bot check in front of robots.txt is waited out; if it stays, robots.txt counts as unreachable. As RFC 9309 says, a 4xx answer means no rules, and a 5xx answer or no answer means the site is closed for now (exit 2).

After it loads the page:

- A refusal, meaning a redirect to Geneanet's `view_limit_redirect`, a title or body of "Attack detected", "Your request has been blocked" or the source's block text, or HTTP 403, 429 or 503 without a bot check, records a brake stop for the site and exits 3.
- Camoufox follows redirects without letting the engine stop them first (`page.route` does not see redirect hops). Only the requested host's robots.txt is known, so a page whose redirects left that host (even for another host of the same source), or passed a path robots.txt disallows, is discarded with exit 2 instead of returned; the agent may read the destination directly, which checks its own robots.txt. A refusal is still recorded first (Geneanet's view-limit redirect goes to another host), but the refusal page's content is not returned. A requested screenshot is kept only for a page that is returned.
- A bot check still showing after `--wait` seconds (default 30) exits 1 with `challenge: true` and records no stop. A check is not a refusal.

### Limits

The same as `trawl`: one page at a time, never search sweeps or scan downloads. Every tool on the machine shares one IP and so one per-site view budget. The Geneanet rule in `sources.py` and `trawl.md` names `trawl` and `engine page read` as the two allowed readers for single pages.

### Optional proxy (for example a VPN)

- The workspace owner may route the page reader through a proxy by setting `GENEALOGY_PAGE_PROXY` in the workspace `.env`: a proxy URL such as `socks5://127.0.0.1:1080` or `http://user:pass@host:port`, as an `op://` reference or a plain value (it may hold credentials). Unset means a direct connection.
- A typical setup is a VPN client in a container (such as gluetun with a commercial VPN's WireGuard key) that exposes a local proxy, so only the page reader's traffic uses the VPN and the rest of the machine keeps its own route. Setting that container up is machine configuration, outside this repository.
- Whether a proxy may be used to get past a block is the workspace owner's call, set in `project.json`:
  - `"page_proxy_brake": "shared"` (the default): stops, spacing and budgets are keyed by site, so a stop recorded on the direct route also holds through the proxy, and the other way round;
  - `"page_proxy_brake": "separate"`: while `GENEALOGY_PAGE_PROXY` is set, the page reader keeps its brake records under `<site group>@proxy`, so a stop on the direct route does not hold through the proxy and a stop through the proxy does not hold on the direct route. Within each route the brake works as usual.
- Agents follow the brake on whichever route is active. They never edit `page_proxy_brake` or `GENEALOGY_PAGE_PROXY`, never run `engine brake unblock` on their own, and when stopped they report the stop to the user, who decides. The steering text says so.
- The engine never picks, switches or rotates a proxy by itself, and never retries a refused request through one.
- `engine page read` prints `"via_proxy": true` when it used one, and `"brake_route": "proxy"` when the separate records applied, so a reader of the output knows the route.
- `check-env` accepts a plain value for `GENEALOGY_PAGE_PROXY`, as it does for the sign-in slots.

## Out of scope

- Automatic IP rotation, proxy pools, or the engine switching to a proxy after a block.
- The VPN container's configuration in this repository. It is machine configuration; this work sets up one gluetun container on the agent machine for the live test (WireGuard, key from 1Password through `op run`, proxy bound to `127.0.0.1:8888`), documented outside the engine repo.
- Using the page reader on ticketed portals, for sign-in, or for scan downloads.
- nodriver or other Chromium-based stealth browsers (they overlap with `trawl`).

## Rollout and rollback

New code waits for a ticket granted in an older per-host record (the group's budget reads those queues), but an older engine command still running cannot see a grant in `arkotheque.json`. So the switch happens drained: merge and roll out only when `engine access status ad38`, `ad04` and `ad83` show no granted or waiting ticket on the machine, and no `fr arko` download is running. A rollback to the old code needs the same check, since the old code does not read `arkotheque.json`.

## Lifecycle

No user-owned records are created. `optional_tools` is edited in `project.json` by hand, and `engine page setup` installs into a folder the user can delete.

## Done when

- `uvx --from pytest pytest -q` passes.
- A test shows a stop recorded on `archivesenligne1.archives-isere.fr` makes `wait_turn("archives04.fr")` raise `Stopped`, and `access take ad04` reads the budget AD38 used.
- `engine page read <url>` in a workspace without `optional_tools` exits 2 with "not enabled".
- `engine page read` on a FamilySearch URL exits 2, on a stopped host exits 3, on a robots-disallowed path exits 2 (tests with a fake reader).
- With Camoufox set up on the agent machine, `engine page read "https://gw.geneanet.org/garric?lang=en&n=hugo&oc=0&p=victor"` in a workspace with `optional_tools: ["camoufox"]` prints `challenge: false` and text that names Victor Hugo's parents.
- The budgeted `SKILL.md` files are not larger than before; the docs go to `trawl.md`.
- With `GENEALOGY_PAGE_PROXY` set, the runner starts Camoufox with that proxy and the output has `via_proxy: true`; with `page_proxy_brake` unset, a host stopped before the proxy was set still exits 3; with `"separate"`, it is read through the proxy and a stop recorded there leaves the direct route open (tests with a fake runner).
- Live: with the gluetun container up, `engine page read` through `GENEALOGY_PAGE_PROXY=http://127.0.0.1:8888` loads the Victor Hugo page, and a check page shows the VPN's exit IP rather than the machine's own. Result (20 Dec 2026): the check page showed the VPN's exit network instead of the machine's own provider, but Geneanet kept its Cloudflare check up through that exit even with `--wait 60`. The reader exited 1 and recorded no stop, as specified. This item is not met: the proxy route works, and Geneanet does not accept this VPN exit.

## Build

1. **Brake groups.** `sources.py` (`group` field, Arkothèque sources), `brake.py` (`_site_group`), `access.py` (state key from `_site_group`), tests in `tests/test_sources_registry.py` and a new `tests/test_brake_groups.py`. Depends on: none.
2. **Page reader.** New `engine/adapters/common/page_reader.py` (gating, robots, brake, proxy setting, result handling) and `engine/adapters/common/page_reader_runner.py` (the script run inside the Camoufox virtualenv), CLI `engine page setup|read` in `engine/__main__.py`, `tests/test_page_reader.py` with an injected fake runner, `tests/test_cli_lifecycle.py` classification. Depends on: 1 (uses `_site_group` for the stop key).
3. **Docs.** `engine/skills/genealogy-core/trawl.md` (when to use the page reader, opt-in, limits), the Geneanet `ban_message` in `sources.py`, `engine/skills/archives-fr/SKILL.md` only if it stays within budget, README. Depends on: 2.
