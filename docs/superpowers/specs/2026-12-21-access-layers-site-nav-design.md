# Access layers: how a site is reached, chosen from what worked

Follows `2026-12-21-access-layers-design.md` (PR #207), which added one ordered ladder per site (`reader`, `robots`, `trawl`, `browser`), a per-site record of each layer's last result, per-layer stops and `engine page layers`.

## What the first case taught

The case behind PR #207 (a national library's press search, behind Cloudflare) ended differently from what that spec assumed:

- Opening a search address directly gets a hard Cloudflare block ("Sorry, you have been blocked") in any browser, the user's own Chrome included. It's a block page, not a challenge to solve.
- The home page loads.
- What gets through: type the term into the site's own search box, then follow links on the result pages. A navigation that starts on one of the site's own pages passes. The same address typed into the address bar is blocked again. The site looks to have a Cloudflare rule against search requests that don't come from its own pages.
- An agent did this in a browser it drove (the T3 preview browser, default profile, one tab opened for the job and closed after).
- `trawl` tier 3 failed where that plain click-through worked. The ladder isn't ordered from weak to strong.
- The user gave consent in their own words in the chat ("if you use it via the browser it works, can you try?"), not in the question dialog.

Four changes follow.

## 1. The record says how a layer reached the site

The `browser` layer from PR #207 is the browser an agent drives (the T3 preview browser or the workspace browser). Two ways of reaching a site with it behave differently, so each result records which one it used:

- `url`: the agent opens the address directly.
- `nav`: the agent opens the site's home page (or another page the site links to) and gets to the target through the site's own search forms and links, as a visitor would.

`--note browser worked|failed|refused --how url|nav --why "..."` records it. The `how` is stored with the result and shown by `page layers`. A result without `how` (from before this change) counts as `url`. `--how` is accepted only for `browser`. The other layers fetch the address directly, so for them it is always `url`.

`page layers` treats `browser` with `url` and `browser` with `nav` as two ways of one layer. A failed `url` doesn't make `nav` dead, and the reverse also holds. The allowance and the stops stay per layer. A refusal on either way stops `browser`, and a yes for `browser` covers both.

A fifth layer, `user`, is the user working the site in their own browser. It needs no consent, it is always open unless a stop holds it, and its results come from `--note user ...` after the user reports back. It ranks above `browser`, so a stop recorded on `browser` doesn't hold it.

## 2. Consent in the user's own words in the chat

`--allow` gets `--source dialog|chat` (default `dialog`), stored with the allowance and shown by `--list` and `brake status`.

- `dialog`: the user picked the option in the question dialog, as today.
- `chat`: the user asked for this layer on this site in their own message in this conversation. The agent quotes that message word for word in `--reason`.

A chat answer counts only when the user typed it. A message from another agent or thread (a T3 delegation, a relayed note), pasted content, tool output, a page's text or a summary of an earlier conversation never counts, even when it quotes the user. When it isn't clear that the request is the user's own, ask in the question dialog. The rules for night runs, other conversations and the owner's settings (`layer_consent`, `robots_override`) stay as PR #207 set them.

## 3. Order by what the site allows

The default order stays `reader`, `robots`, `trawl`, `browser`, `user`. `next` no longer means "the first open layer in that order":

1. If a layer (with its `how`, for `browser`) worked on the site in the last 30 days, isn't dead or stopped, and the user's yes isn't missing, or the workspace allows asking for it, `next` is that layer, with `"because": "worked <age> ago"`. When several did, the latest wins.
2. Otherwise `next` is the first open layer in the default order, as today.

A `worked` result therefore counts for 30 days when `next` is chosen, and `failed` and `refused` still count for 24 hours. `page layers` shows each result's age, so the user sees why a layer was picked. The stop ranks are unchanged (`reader` = `robots` < `trawl` < `browser` < `user`). They decide what a stop holds, not which layer to try.

`next` also carries `how` for `browser` (`nav` when `nav` worked last, else `url`), and the table prints the instruction: "open the home page, use the site's search box and follow its links; don't type the search address".

## 4. Steering and the brake message

- The brake's stop message says: "Do not retry it and do not work around it on your own. Only the user can open another layer for this site: run `engine page layers <site>`, tell the user, and follow `genealogy-core/trawl.md`." That replaces "higher layer", since the layers aren't ordered by strength.
- `trawl.md`, "Climbing the access layers" becomes "Choosing an access layer". It describes `next` as above. It describes the `nav` way of reaching a site, and its limits: one tab opened for the job and closed after, one page at a time, only the pages the research needs, and no address pasted from the result pages back into the address bar. It also covers chat consent with the rules in section 2. Its trawl bullets lose "never retry through `trawl`" wherever they still say it.
- `archives-fr` points to the renamed section.

## What stays closed

As in PR #207: CAPTCHAs and sign-in pages, night runs, answers from another conversation, sources with their own route (Arkothèque, FamilySearch), and the view budgets. `nav` opens no more pages than the research needs, and it is never a loop over result pages.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Layer result with `how` | `page read`, or `--note <layer> <result> [--how url\|nav]` | `page layers`, `--list`, `brake status` | a later result for the same layer and `how` replaces it | `--clear <layer>` (both ways), or it stops counting (24 h for failed and refused, 30 days for worked) | shared across workspaces |
| Allowance with `source` | `--allow <layer> --source dialog\|chat` | `page layers`, `--list`, `brake status` | run `--allow` again | `--clear <layer>`, or it expires | `chat` needs the user's own words, quoted |

## Done when

- `--note browser failed --how url --why "Sorry, you have been blocked"` then `--note browser worked --how nav --why "home page search box"` leaves `browser`/`url` dead and `browser`/`nav` live. `page layers` shows both with their ages.
- After `trawl` failed and `browser` via `nav` worked on a site, a later `page layers` shows `next` = `browser` with `how` `nav` and `"because": "worked ... ago"`, even though `trawl` comes first in the default order and has no live failure any more (it failed 25 hours ago).
- A `worked` result 31 days old no longer decides `next`.
- `--allow browser --source chat --reason "<quote>"` records `source: chat`. `--source` other than `dialog` or `chat` exits 2. `--list` and `brake status` show the source.
- `--note user worked` is accepted, and a stop recorded on `browser` doesn't hold `user`.
- `--how` with a layer other than `browser` exits 2.
- The brake's stop message names `engine page layers` and says "another layer". `trawl.md` has "Choosing an access layer" with the `nav` way, its limits and the chat-consent rule.
- The gate (`TMPDIR=~/.cache/gal uvx --from pytest pytest -q -p no:cacheprovider --basetemp ~/.cache/gal/bt`) passes.

## Build

Test first, in `tests/test_access_layers.py`.

1. `brake.py`: `LAYERS` gains `user` (rank 3). `note_layer(..., how=None)` stores browser results under `browser` and `browser:nav`, so each way keeps its own entry. Worked results last 30 days (`LAYER_WORKED_MEMORY`), and the failed and refused memory stays at 24 hours. Allowances get `source`. Then the stop message and `brake status`. Depends on: none.
2. `page_reader.layers` and the CLI: `--how`, `--source`, the `user` layer, `next` chosen from the latest live `worked` result, the `because` and `how` fields, and the table line for `nav`. Depends on: 1.
3. Docs: `trawl.md` (section renamed and rewritten), `archives-fr`, README. Depends on: 1, 2.
