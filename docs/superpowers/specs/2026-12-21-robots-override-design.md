# User-confirmed robots.txt override for one site

The page reader obeys each site's `robots.txt`: it matches per RFC 9309 for `*`, the brake's tool name and `Claude-User`, and a disallowed address exits 2 with "do not read it". On 21 December 2026 that stopped a research item: a national library's `robots.txt` disallowed both its search page and its search API to these agents, and the research wanted only a handful of newspaper searches.

`robots.txt` states the site's wishes for automated clients. It's a convention, not access control. The owner wants the choice to go against it for one site, case by case, like the VPN override (`vpn_override`) and the gate click (`gate_click`). It is off by default and set only by the owner, and each use is an explicit user action in the question dialog. The engine supplies the setting and a record; the steering supplies the rule. The engine can't prove who answered the dialog. It makes the decision explicit, scoped and recorded.

## 1. The owner allows it per workspace

`project.json` gets `"robots_override": "ask"`. Without it, `engine page robots` refuses (exit 2) and reads ignore any override. No command sets the key.

## 2. `engine page robots`

- `engine page robots <site> --allow --hours N --reason "<the user's answer>"` records an override for one site: the source's brake key, as `page override` resolves it, so `gallica.bnf.fr` covers that host only. It lasts N hours (1 to 24, default 2), and only for the workspace that recorded it (its real path is stored with it).
- It refuses (exit 2):
  - without `robots_override: "ask"`;
  - for an unbraked host;
  - for sources whose own policy already keeps the page reader out: access tickets, sign-in, or `automated_browser` false (FamilySearch, Find a Grave and the like). Those policies come from the sources' terms, not from `robots.txt`.
- `--clear` ends the override. `--list` shows the live ones for this workspace, and `engine brake status` shows them too.
- Stored in the site's brake record next to the VPN override and gate allowances, under the same validation: finite times, at most 24 hours, a reason, set no later than now.

## 3. What it changes in `engine page read`

With a live override for the site, in a workspace that still has `robots_override: "ask"`, a read doesn't fetch `robots.txt`. It treats the address, and every redirect hop on the same host, as allowed, and the output carries `"robots": "overridden"` with the override's reason. Everything else stays as it is:

- the brake turn before every navigation;
- refusal detection, which records a stop and exits 3;
- view-limit redirects counting as refusals;
- bot checks and the solver hand-off;
- discarding a redirect to another host.

The override never applies to `trawl`, which is outside the engine. It never lifts a brake stop.

## 4. Steering (`genealogy-core/trawl.md`)

When `engine page read` exits 2 because of `robots.txt`, the workspace has `robots_override: "ask"`, and the user wants that site:

1. Tell the user which site and path `robots.txt` disallows, and that the site asks automated clients not to read it. Say that reading anyway goes against the site's stated wishes, and may break its terms of use.
2. Ask in the question dialog. Offer "Leave it, I'll look myself" first, then "Read <site> anyway for N hours in this workspace".
3. Only on that second answer, run `engine page robots <site> --allow --hours N --reason "<their answer, quoted>"`, then read the page again. Pages only, at the brake's pace, and only those the research needs.

Without the key, report the refusal and don't suggest the setting. Never record an override without the user's answer in this conversation, never reuse an answer from another one, and never in a night run. The setting belongs to the owner.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| `robots_override` setting | owner edits `project.json` | `project.json` | owner | owner deletes the key | no command sets it |
| robots override | `page robots <site> --allow`, after a dialog yes | `page robots --list`, `brake status` | run `--allow` again | `--clear`, or it expires | per site and workspace; malformed entries count as none |

## Done when

- Without the key, `--allow` exits 2, and a read of a disallowed page still exits 2 even with an override recorded by another workspace.
- With the key and an override, a read of a page that `robots.txt` disallows gets past robots.txt with `"robots": "overridden"`, still takes its brake turn, and still records a stop and exits 3 on a refusal.
- `--allow` is refused for FamilySearch and Find a Grave (their own policies), for unbraked hosts, with bad hours, and with no reason.
- An expired, cleared or malformed override is ignored. `--list` shows only live ones for this workspace.
- `trawl.md` and README describe the rule as in section 4.
- The gate (`TMPDIR=~/.cache/gpr uvx --from pytest pytest -q -p no:cacheprovider`) passes.

## Build

One task, test first: tests in `tests/test_page_reader.py`; the store in `brake.py`, modelled on the gate allowance (per site and workspace); `page_reader.robots_override(...)` and the `engine page robots` subcommand; the runner skips robots.txt when its config says so; then the docs.
