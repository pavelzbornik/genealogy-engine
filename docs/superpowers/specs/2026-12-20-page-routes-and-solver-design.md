# Page reader routes and the challenge solver

Follow-up to `2026-12-20-page-reader-and-brake-groups-design.md`. That work gave the page reader one optional proxy, set in `.env`, which then carried every read. The live test showed the cost: through a VPN exit, Geneanet's Cloudflare check never cleared in Camoufox, while the direct route got no check at all. A VPN protects against IP blocks, and a challenge solver deals with bot checks. These are different jobs, and the owner and the agent need to pick per read which route and which tool to use.

A test on 20 Dec 2026 showed the combination works. A FlareSolverr-compatible solver (`/v1`, `request.get` with a `proxy`) fetched the Victor Hugo GeneWeb page through the same VPN exit with HTTP 200 and the full profile, parents included. The solver's Docker container was joined to the VPN container's network for the test.

## 1. Routes, chosen per read

- A route is `direct` or `vpn`. `vpn` exists when the workspace `.env` sets `GENEALOGY_PAGE_PROXY` (unchanged from the first PR). Agents and the owner refer to it as `vpn`.
- `engine page read <url> --route direct|vpn` picks the route for one read. Without `--route`, the owner's defaults in `project.json` apply:

  ```json
  "page_routes": {"default": "direct", "sites": {"archives-isere.fr": "vpn"}}
  ```

  A `sites` key matches a host or any host under it, and the longest match wins. With no `page_routes`, the default is `vpn` when `GENEALOGY_PAGE_PROXY` is set, as in the first PR, and `direct` otherwise.
- `--route vpn` without `GENEALOGY_PAGE_PROXY` exits 2 and says what is missing.
- The agent may choose the route. `trawl.md` gives it these rules:
  - start with the default;
  - use `direct` for sites behind Cloudflare checks (Geneanet), since VPN exits get harder checks;
  - use `vpn` where the owner set it, or where a site rate-limits by IP and the owner gave the VPN route its own brake records;
  - never switch routes to get past a stop. A stop ends the work on that site, and the agent tells the user.
- The brake decides what a route switch can reach, not the agent. With `page_proxy_brake` `shared` (the default), a site stopped on one route is stopped on both. Only the owner's `separate` setting gives the VPN route its own records. Agents still never edit `project.json` or `.env`.
- The output says `route` (`direct` or `vpn`) and keeps `via_proxy` and `brake_route`.

## 2. Challenge solver hand-off

- Optional, turned on by the owner: `.env` sets `GENEALOGY_PAGE_SOLVER` to the base URL of a FlareSolverr-compatible service (an `op://` reference or a plain value; `check-env` accepts plain). `GENEALOGY_PAGE_PROXY_SOLVER` gives the VPN proxy's address as the solver container sees it, for example `http://genealogy-vpn:8888`. It falls back to `GENEALOGY_PAGE_PROXY`.
- When Camoufox ends on a bot check it could not clear (today's exit 1) and a solver is set, the reader hands the same URL to the solver once:
  - it takes a third brake turn for that request and checks for a stop first;
  - it sends `{"cmd": "request.get", "url": ..., "maxTimeout": ...}`, plus `"proxy": {"url": ...}` on the VPN route, so the solver uses the same route, since Cloudflare ties its pass to the IP;
  - it judges the solver's page like Camoufox's: refusal patterns and HTTP 403/429/503 record a stop (exit 3), a final URL on another host or on a path robots.txt disallows is discarded (exit 2), and a check that is still showing exits 1 without a stop;
  - it turns the HTML into text with the standard library (scripts and styles dropped) and adds `"solver": true` to the output.
- Without a solver, or with `--no-solver`, a lingering check exits 1 as today.
- The solver never handles robots.txt: the reader has already checked it in Camoufox on the chosen route.
- The solver's own browser is not the brake's concern beyond the turn. Views it spends count in the brake like any page read, and Geneanet's limits in `trawl.md` cover both.

## 3. Machine setup (outside the repository)

For the VPN route, the solver container must reach the VPN proxy. Join the solver to the VPN container's Docker network (`docker network connect genealogy-vpn_default trawl`, or the same in the solver's compose file). The homelab repository owns that compose file, so making it permanent is a homelab change. This PR documents the requirement in `trawl.md` and the README without naming machines.

## Scope decisions

- Only the page reader and its solver hand-off use routes. Scripted requests through `brake.py`, the agent's preview tab under `engine access` tickets, and the `trawl` MCP tools keep the direct route. Scripts carry every adapter's traffic and rely on the brake's per-site stops, and the IP blocks seen so far (AD38, AD04) happened in the preview tab, which this engine does not route. Routing scripts is a separate decision once the page reader's routes have been used for a while.
- No automatic route switching, retries or rotation. The agent picks a route per read, and the brake still decides.

## Out of scope

- Routing the preview tab or `brake.py` scripts.
- Making the solver container's network change permanent (homelab).
- Using the solver for robots.txt, for sources with access tickets, sign-in or a ban on automated browsers, or for scans.

## Lifecycle

No user-owned records. `page_routes` is edited in `project.json` by hand, and the `.env` slots by the owner.

## Done when

- `uvx --from pytest pytest -q` passes.
- Tests with fake runners and a fake solver show:
  - `--route` overrides the `page_routes` default, and the longest `sites` match wins;
  - `--route vpn` without the proxy exits 2;
  - a shared brake stop holds on both routes;
  - a lingering check hands off to the solver once, with the same route's proxy, under a third brake turn;
  - a refusal from the solver records a stop (exit 3);
  - a solver redirect to another host is discarded (exit 2);
  - without a solver, or with `--no-solver`, exit 1 as before.
- Live on the agent machine with the solver joined to the VPN network:
  - `engine page read --route vpn "https://gw.geneanet.org/garric?lang=en&n=hugo&oc=0&p=victor"` prints `solver: true`, `route: vpn`, and text that names Victor Hugo's parents;
  - the same with `--route direct` reads it in Camoufox without the solver.
- `trawl.md` gives the agent the route rules in section 1. The budgeted `SKILL.md` files are not larger.

## Build

1. **Routes.** `engine/adapters/common/page_reader.py` (route choice from `--route`, `page_routes`, `GENEALOGY_PAGE_PROXY`), the `--route` flag in `engine/__main__.py`, tests in `tests/test_page_reader.py`. Depends on: none.
2. **Solver hand-off.** `page_reader.py` (the hand-off, HTML to text, judging the solver's page), `credentials.SETTINGS` (`GENEALOGY_PAGE_SOLVER`, `GENEALOGY_PAGE_PROXY_SOLVER`), the `--no-solver` flag, tests with a fake solver. Depends on: 1.
3. **Docs.** `engine/skills/genealogy-core/trawl.md` (route rules, solver), README. Depends on: 2.
