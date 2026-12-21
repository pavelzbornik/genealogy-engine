# Pages behind a bot check (`trawl`)
When the session has the `trawl` MCP server, its `read` and `extract` tools render a public page in a real browser and solve Cloudflare-style checks, Turnstile and similar CAPTCHAs. It sends no cookies and cannot sign in.
- Use it when a page shows such a challenge ("Just a moment...", "Making sure you're not a bot!", a CAPTCHA), on reference sites and on archive or genealogy portals alike, including hosts that `sources.py` script-bans (Geneanet, AD01, AD31, Antenati, BeWeb and others). Open one page at a time for reading. If `trawl` cannot get past the challenge, open the page visibly for the user and ask.
- Never use it on a path the site's `robots.txt` disallows (for example ZA Opava, SOA Praha eBadatelna, AHMP, Národní archiv Digitální badatelna). Those stay in the browser.
- A plain HTTP `403`, `429` or `503` without a challenge, a rate-limit notice, a "blocked" / "Attack detected" page, or a redirect to a sign-in page that cites a view limit (Geneanet's `from=view_limit_redirect`) is a refusal, not a challenge. Stop as the archive skill says and record it in `brake`; never retry through `trawl` and never sign in to get past it. A page that needs an account for every visitor is not a refusal: leave it to the user's browser as the archive skill says.
- Every session and thread reaches the web through the same `trawl` host and IP, so they share one per-site budget. Spacing requests out does not get around a cap on total views.
- Never download register scans or archive images through it, never run searches in bulk, and never use it to raise volume. `brake` stops and pacing, `engine access` tickets and each site's terms (Geneanet and FamilySearch forbid scraping) still apply.

## Camoufox page reader (`engine page read`, optional)
Some workspaces turn on a second reader: `"optional_tools": ["camoufox"]` in `project.json`, installed once with `engine page setup`. Without it, `engine page read` exits 2 with "not enabled"; use `trawl` or ask the user.
- `engine page read <url> [--route direct|vpn] [--no-solver] [--wait S] [--screenshot PATH] [--html]` loads one public page in Camoufox on this machine and prints JSON (`final_url`, `status`, `title`, `challenge`, `text`, `route`, `via_proxy`, `brake_route`, and `solver` when the solver ran). Use it where `trawl` returns only part of a page, such as Geneanet GeneWeb person pages.
- A "click to continue" gate ("Anti-scraping protection. Move the mouse … or click to continue", titled "Checking your browser") is a bot check for the page reader (exit 1), and the solver doesn't clear it. On the Arkothèque portals it belongs to the workspace browser: follow the Arkothèque section of `archives-fr`.
- A source whose firewall refuses the T3 preview browser (the Arkothèque portals since 21 Dec 2026) is worked in the **workspace browser**, a real browser the owner runs and turns on in `project.json` (`optional_tools` `"workspace-browser"`, `workspace_browser`), never in a preview tab. `engine browser status` tells whether it is on and reachable. Without it, tell the user. Never start, restart or reconfigure the owner's browser.
- It checks the brake and the site's `robots.txt` before it loads the page. Exit 2 means the address is off limits: robots.txt, a redirect to another host (read that address directly instead), or a source with access tickets, sign-in or a ban on automated browsers (FamilySearch, Find a Grave). Exit 3 means the site is stopped, or refused this page and is now stopped. Exit 1 means a bot check stayed up, or the reader failed. Don't retry a 1 or a 3 through `trawl` or another tool; tell the user.
- The limits above apply to it as to `trawl`: one page at a time, no scans, no searches in bulk, and the same per-site view budget (Geneanet: about 12 views per session, counting both readers).
- Routes: `direct`, or `vpn` when the owner set `GENEALOGY_PAGE_PROXY` in `.env`. Without `--route`, the owner's defaults in `project.json` `page_routes` apply (`{"default": ..., "sites": {"<host>": ...}}`). You may pick the route per read:
  - start with the default;
  - use `direct` for sites behind Cloudflare checks (Geneanet), since VPN exits often get harder checks;
  - use `vpn` where the owner set it, or for a site that limits views per IP when the owner gave the VPN route its own brake records (`"page_proxy_brake": "separate"`);
  - never switch routes to get past a stop. Exit 3 ends the work on that site; tell the user.
- When the owner set a challenge solver (`GENEALOGY_PAGE_SOLVER`), a bot check that Camoufox could not clear goes to the solver once, on the same route, under its own brake turn, and the output says `"solver": true`. It counts as a page view.
- `.env`, `project.json` (`optional_tools`, `page_routes`, `page_proxy_brake`, `vpn_override`, `gate_click`, `robots_override`, `workspace_browser`) and brake stops belong to the owner. Never edit them, and never run `engine brake unblock` yourself.

### When a site blocked the machine's IP and the user wants to go on
Only where `project.json` has `"vpn_override": "ask"`; otherwise report the stop and offer nothing. After `engine page read` exits 3:
1. Tell the user which site stopped, when and why (`engine brake status`).
2. Say plainly that reading it through the VPN goes around the site's own limit, may break its terms of use, and can lead to a wider ban.
3. Ask with the question tool whether to open the VPN route for that site, offering a duration (default 2 hours). Never decide yourself, and after a "no" don't ask again in the same session.
4. Only after an explicit yes, run `engine page override <site> --hours N --reason "user confirmed: <the user's words>"`, then read with `--route vpn`.
5. The VPN route keeps its own brake: one page at a time and the site's view budget. A refusal there stops the VPN route too (exit 3); the override does not lift it. Stop and report.
- The direct route stays stopped throughout. `engine page override --list` shows live overrides, `--clear` ends one. Never run `engine page override` without the user's yes in the same conversation.

### When robots.txt disallows a page and the user wants it
Only where `project.json` has `"robots_override": "ask"`; otherwise report that robots.txt disallows it and offer nothing. After `engine page read` exits 2 for robots.txt:
1. Tell the user which site and path robots.txt disallows, and that the site asks automated clients not to read it there. Say plainly that reading anyway goes against the site's stated wishes and may break its terms of use.
2. Ask with the question tool. Offer "Leave it, I'll look myself" first, then "Read <site> anyway for N hours in this workspace" (default 2 hours). Never decide yourself, and after a "no" don't ask again in the same session.
3. Only on that second answer, run `engine page robots <site> --allow --hours N --reason "<the user's words>"`, then read the page again. Read only the pages the research needs, one at a time; the brake, refusal stops and view limits still apply.
- Sources with their own policy (access tickets, sign-in, no automated browsers) stay closed: the override doesn't lift them, and `trawl` isn't covered. `engine page robots --list` shows live overrides, `--clear` ends one. Never run `--allow` without the user's answer in this conversation, never reuse an answer from another one, and never in a night run.
