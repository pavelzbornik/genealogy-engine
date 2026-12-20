# User-confirmed VPN override for one stopped site

Follow-up to `2026-12-20-page-routes-and-solver-design.md`. Today, when a site blocks the machine's IP, the page reader records a brake stop. With the default `page_proxy_brake: shared`, that stop holds on the `vpn` route too, and the agent's rules forbid switching routes or lifting stops. The owner can only lift the stop by hand, or set `page_proxy_brake: separate`, which opens the VPN route for every site, permanently.

The owner wants a narrower path. Whether to go around a site's IP limit is the user's decision, case by case. The agent warns, asks, and complies only after the user confirms.

The engine cannot tell the user from the agent: both type into the same terminal. So this design makes the decision explicit and recorded, not proven. The agent's steering carries the "ask first" rule, the owner's setting decides whether it applies at all, and the brake keeps a record of each override.

## 1. The owner allows it per workspace

`project.json` gets `"vpn_override": "ask"`. Without it, `engine page override` exits 2 ("not allowed in this workspace"), and the steering tells the agent not to offer an override. No other value exists for now.

## 2. `engine page override`

- `engine page override <site> --hours N --reason "<text>"` opens the `vpn` route for one site, for `N` hours (1 to 24, default 2), and prints the override as JSON. `<site>` is a host or URL, resolved to the site's brake key as the page reader does (`geneanet.org` covers `gw.` and `en.geneanet.org`). `--reason` is required and should quote the user's confirmation.
- It refuses (exit 2):
  - without `vpn_override: "ask"`;
  - without `GENEALOGY_PAGE_PROXY`;
  - for sources the page reader refuses anyway (access tickets, sign-in, a ban on automated browsers);
  - for unbraked hosts.
- Running it again for the same site replaces the override, with the new end time and reason.
- `engine page override <site> --clear` ends it early. `engine page override --list` prints the live overrides.
- The override is stored in the site's brake record, in the state folder the brake uses (`override: {"route": "vpn", "until": ..., "reason": ..., "set": ...}`), so every workspace using that folder (normally all of them on the machine) sees it. Unlike stops, overrides are not copied into the legacy or fallback folders. `engine brake status` shows a live override next to the site's stop.

## 3. What the override changes, and what it does not

- A read applies an override only where its own workspace has `"vpn_override": "ask"`. The check happens again before each navigation (robots.txt, the page, a solver hand-off), so an override that ends or is cleared mid-read stops the read (exit 3).
- While an override is live and the read uses the `vpn` route, the page reader keeps that site's brake record under `<site>@proxy`, as `page_proxy_brake: separate` does, but for this site only:
  - the direct route's stop stays in place;
  - the VPN route has its own spacing and view budget;
  - a refusal through the VPN records a stop on `<site>@proxy`, exits 3, and the agent does not try again. An override does not lift a stop on the VPN route. Only the user does that, by hand.
- Reads on the `direct` route are unchanged. The override never opens the direct route.
- The output carries `"override": {"until": ..., "reason": ...}` when one applied.
- When the override ends, the site's VPN reads go back to the shared record and its stop.

## 4. Steering (`trawl.md`)

When `engine page read` exits 3 for a site, `vpn_override: "ask"` is set in `project.json`, and the user wants to keep working on that site, the agent:

1. tells the user which site stopped and when, and why (the stop's reason from `engine brake status`);
2. says plainly that reading it through the VPN goes around the site's own limit, may break its terms of use, and can lead to a wider ban;
3. asks with the question tool whether to open the VPN route for that site, offering a duration (default 2 hours). It never decides on its own, and never asks again in the same session after a "no";
4. only after an explicit yes, runs `engine page override <site> --hours N --reason "user confirmed: <the user's words>"`, then reads with `--route vpn`;
5. keeps to the usual limits on the VPN route: one page at a time, the site's view budget. On a new refusal it stops and reports.

Agents still never edit `project.json` or `.env`, never run `engine brake unblock`, and never run `engine page override` without the user's yes in the same conversation.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| VPN override | `engine page override <site> --hours N --reason ...` | `engine page override --list`, `engine brake status`, the page reader's output | run it again (replaces end time and reason) | `engine page override <site> --clear`, or it expires | Shared by all workspaces on the machine, like brake stops. No archive or undo: an expired or cleared override leaves the site's stops as they were. |

## Out of scope

- Opening the direct route, or lifting any stop.
- Overrides for the preview tab, `brake.py` scripts or the `trawl` MCP tools, which have no VPN route.
- Proving that the user, not the agent, confirmed. The question dialog and the recorded reason are the controls.

## Done when

- `uvx --from pytest pytest -q` passes.
- Tests show:
  - `engine page override` exits 2 without `vpn_override: "ask"`, without the proxy, and for FamilySearch;
  - with an override live, a `--route vpn` read of a site stopped on the direct route goes ahead under `<site>@proxy`, while a `--route direct` read still exits 3;
  - a refusal through the VPN during the override stops `<site>@proxy`, and the next VPN read exits 3;
  - the override ends at `until`, after which VPN reads exit 3 again on the shared stop;
  - `--clear` ends it, and re-running replaces it;
  - `engine brake status` and `--list` show it, with the reason.
- `trawl.md` carries the steps in section 4. The budgeted `SKILL.md` files are not larger.

## Build

1. **Override record and reader.** `engine/adapters/common/brake.py` (set, clear, read and list overrides in the site's record, and show them in `status`), `engine/adapters/common/page_reader.py` (use `<site>@proxy` while an override is live on the vpn route, `override` in the output). Tests in `tests/test_page_reader.py` and `tests/test_brake_groups.py`. Depends on: none.
2. **CLI.** `engine page override` in `engine/__main__.py` (owner gate, proxy check, source refusals, `--clear`, `--list`), `tests/test_cli_lifecycle.py` classification, tests. Depends on: 1.
3. **Docs.** `engine/skills/genealogy-core/trawl.md` (section 4), README. Depends on: 2.
