# Access layers: one ladder per site, climbed with the user's consent

Follows `2026-12-21-robots-override-design.md` (PR #204) and `2026-12-21-gate-click-design.md`.

The owner's principle: the tools work as layers. The engine works out which layer is useful for a site and which is not, and going past a layer's rules is the user's explicit decision.

Today the layers exist, but each one has its own rules in its own place, and only some of them leave a record:

1. `engine page read` obeys `robots.txt` (exit 2) and the brake (exit 3 after a refusal).
2. `engine page robots <site> --allow` reads past `robots.txt`, gated by `robots_override: "ask"`. Its consent is recorded.
3. The Arkothèque gate click (`page gate --allow`, `fr arko fetch --click-gate`) has its own consent record.
4. `trawl`, an MCP server outside the engine, solves JavaScript and bot checks. Its rules exist only as prose in `trawl.md`.
5. The user's own browser, or the shared workspace browser, where an agent clicks a bot-check gate only after the user's yes. That rule exists only in the owner's private agent notes.

A case from 21 December 2026, described generically: a national library's press search was disallowed by `robots.txt`. The user allowed the override. The page reader then got HTTP 403, and the brake stopped the site for 30 minutes. The user said "use trawl", but the brake's message says "do not work around it (another tool, the browser, another method)", so the agent waited 30 minutes. When `trawl` ran, its tier 3 hit a Cloudflare wall that stayed up. Only the user's browser was left. Nothing recorded which layers had failed, so the next session would start again from layer 1.

This spec adds the record, one command that shows and unlocks the ladder, and a stop that holds per layer.

## 1. The ladder

Public pages on a braked site climb four rungs, in this order:

| Rung | What it is | Needs consent | Owner setting |
|---|---|---|---|
| `reader` | `engine page read`, obeying `robots.txt` | no | `optional_tools: ["camoufox"]` (today) |
| `robots` | `engine page read` past `robots.txt` | yes | `robots_override: "ask"` (today) |
| `trawl` | the `trawl` MCP server, tiers 1 to 4 | only when climbing past a stop or `robots.txt` | `layer_consent: "ask"` (new) |
| `browser` | the shared workspace browser or the user's own browser | for the agent to click a bot-check gate | `layer_consent: "ask"` (new) |

Sources with their own browser route or policy stay outside the ladder: access tickets (Arkothèque, FamilySearch viewing), sign-in, or `automated_browser` false (FamilySearch, Find a Grave). `page layers` shows them as "own route: follow the archive skill", and their skills keep their rules. The Arkothèque gate click is the consent step inside that ticketed route. `page layers` shows a live gate allowance for those sources, but the gate is not a rung, because the page reader and `trawl` never read those portals.

A rung that doesn't apply to a site shows as `n/a` with the reason. For example, `reader` is `n/a` without Camoufox, and `robots` is `n/a` without the setting or when the site's `robots.txt` allows the page.

The VPN override (`engine page override`) stays as it is. It opens a different route on the `reader` rung rather than a rung of its own, and `page layers` lists a live one.

## 2. What the engine remembers per site

Each site's brake record (the source's brake key, as `page robots` resolves it) gets a `layers` map with the last result per rung:

```json
"layers": {
  "reader":  {"result": "refused", "at": 1766300000, "why": "HTTP 403", "by": "page read"},
  "trawl":   {"result": "failed",  "at": 1766301000, "why": "Cloudflare wall at tier 3", "by": "noted"}
}
```

- `result` is `worked`, `failed` (a bot check stayed up, a robots refusal, a wall) or `refused` (HTTP 403/429, a block page, a view-limit redirect, which also records a brake stop).
- `engine page read` writes its own rung's result on every exit: 0 worked, 1 failed, 2 for `robots.txt` failed, 3 refused. The `robots` rung gets the result when an override was in force. Exit 2 for other reasons (no Camoufox, another host, own-route source) writes nothing.
- The agent records `trawl` and `browser` results with `--note` (section 3), because the engine doesn't run them.
- A `robots.txt` refusal is also kept apart from the result, as `robots_denied`, for 24 hours. A later `reader` result or `--clear reader` doesn't end it, so `trawl` keeps needing the owner's `robots_override` and the user's yes.
- An allowance counts only while the owner's setting for its rung (`layer_consent`, or `robots_override` for `robots`) is still in `project.json`.
- A `failed` or `refused` result counts for 24 hours. During that time the rung shows as dead, and `page layers` suggests the next one. A later `worked` replaces it, and `--clear` removes it.
- The results are facts about the site, so every workspace that shares the brake's state folder sees them, like stops. Consent stays per workspace (section 3).
- An entry that isn't well formed (non-numeric or future times, an unknown rung or result) counts as no entry and crashes nothing.

## 3. `engine page layers`

- `engine page layers <site|url>` prints JSON and a short table: each rung, its last result and age, whether it is stopped, whether it needs consent and has a live allowance, and `next`, the lowest rung that is applicable, not dead and not stopped. `next` comes with `"ask": true` when that rung needs a yes the workspace doesn't hold yet. Exit 0. It takes no brake turn and needs no Camoufox.
- `engine page layers <site|url> --check <rung>` exits 0 when the agent may use that rung now, 2 when it needs consent or is `n/a` (with the reason), and 3 when a stop holds that rung (with `stopped_until`). It takes no brake turn.
- `engine page layers <site|url> --allow <rung> --hours N --reason "<the user's answer, quoted>"` records a yes for one rung, one site and this workspace, for N hours (1 to 24, default 2). It is stored next to the robots override, under the same validation. `--allow robots` writes the same record that `page robots --allow` writes. `--allow trawl` and `--allow browser` need `layer_consent: "ask"`. `--allow trawl` for a page that `robots.txt` disallows also needs `robots_override: "ask"`, since that setting is the owner's permission to go against `robots.txt`. It refuses (exit 2) for an unbraked host, an own-route source, no reason, or bad hours.
- `engine page layers <site|url> --note <rung> worked|failed|refused --why "<what happened>"` records a result. `--note <rung> refused` also records a brake stop on that rung, as `engine brake stop --layer` does (section 4).
- `--clear <rung>` ends this workspace's allowance and the site's result for that rung. `--list` shows the live allowances for this workspace and every site with a dead rung. `engine brake status` shows both too.
- `engine page robots` and `engine page gate` keep working unchanged. `page robots` reads and writes the same record as `--allow robots`.

## 4. A stop holds for the refused rung and the rungs below it

- `brake.stop_site` takes the rung the refusal came from, and stores it as `layer` in the stop. Scripts, downloads and `engine page read` record `reader`. `engine brake stop <site> "<why>" --layer trawl|browser` records a higher one. A stop with no `layer` (older records) counts as `reader`.
- The stop holds for its rung and every rung below it, with today's durations (30 minutes, 2 hours, 8 hours within 24 hours). A rung above the stop may be used only with a live allowance for that rung. That allowance must be the user's yes in this conversation (section 5). A refusal on the higher rung records a new stop at that rung, which counts as the next refusal for the escalating durations.
- The consent never lifts a stop. Scripts and the page reader stay stopped for the full time, so the site's signal reaches every automated client.
- The brake's stop message changes from "do not work around it (another tool, the browser, another method)" to: "Do not retry it and do not work around it. Only the user can open a higher layer for this site: run `engine page layers <site>` and follow `genealogy-core/trawl.md`." The archive skills' "never retry it by any route, `trawl` included" changes to the same rule.

## 5. What stays closed whatever the user says

- **CAPTCHAs and sign-in pages.** An agent never clicks, solves or fills in a CAPTCHA (image puzzle, Turnstile or hCaptcha widget) or a sign-in page in any browser. `trawl`'s own solving of a challenge on a public page stays as `trawl.md` allows it today.
- **Night runs and other unattended runs.** They never run `--allow`, never use a rung that needs consent, and treat a live allowance they find as absent.
- **Answers from another conversation.** An allowance recorded in another conversation is not a yes. `--check` exit 0 for a consent rung is a go only when the agent ran `--allow` after the user's answer in this conversation. Otherwise it asks again. The engine can't tell conversations apart, so this rule lives in the steering, as for the gate click.
- **Own-route sources** (section 1), and the per-site view budgets (Geneanet's about 12 views per session). Climbing a rung opens no extra views: one page at a time, and only the pages the research needs.
- **The owner's settings.** No command sets `layer_consent`, `robots_override` or `gate_click`, and an agent never edits them or runs `engine brake unblock`.

## 6. How `trawl` fits

`trawl` stays outside the engine. The engine records what happened and checks consent, and the agent runs `trawl` as today:

1. Before calling `trawl` on a braked site, run `engine page layers <url> --check trawl`.
2. After it, record the result: `engine page layers <url> --note trawl worked|failed|refused --why "<tier and what showed>"`. A wall that stayed up is `failed`. A 403/429 or block page is `refused`, which records a stop on the `trawl` rung.

A wrapper (the engine calling `trawl`'s HTTP endpoint) was considered and left out: it adds a network dependency and a token, and the MCP tool would still be callable around it. Prose alone was left out because it records nothing, which is the gap in the case above.

## 7. Steering

`genealogy-core/trawl.md` gets a section "Climbing the access layers" that replaces the scattered rules:

1. When a rung fails, is refused or is stopped, run `engine page layers <site>`. Tell the user what failed and when, and which rung `next` suggests. Skip dead rungs.
2. If `next` has `"ask": true`, say what that rung does and what it goes against (the site's `robots.txt`, a stop the site just set, its terms of use). Ask in the question dialog with "Leave it, I'll look myself" first, then "Use <rung> on <site> for N hours". Without `layer_consent` (or `robots_override` for `robots`), report the state and offer nothing.
3. Only on that answer, run `--allow <rung>`, then use the rung for the pages the research needs, one at a time, and `--note` the result.
4. On a refusal at any rung, record it (the page reader does this itself) and run `page layers` again. Never try the same rung twice within its stop.
5. The `browser` rung: open the page in the workspace browser (or give the user the address). With a live `browser` allowance from this conversation, the agent may click a "click to continue" or bot-check gate once. Otherwise, and always for a CAPTCHA or sign-in page, the user acts.

The existing sections on the VPN override and the robots override move under this one, and their rules stay as they are. The `trawl` bullet "Never use it on a path the site's `robots.txt` disallows" becomes "only with a live `trawl` allowance, in a workspace with `robots_override`". The "Don't retry a 1 or a 3 through `trawl` or another tool" bullet becomes "climb only as this section says".

Also:

- `archives-fr/SKILL.md` line 179 ("never retry it by any route, `trawl` included") and the same sentence in the other archive skills point to the new section for public pages. The Arkothèque and FamilySearch rules (tickets, stop means wait) stay as they are.
- `genealogy-core/SKILL.md` step 3 ("never bypass blocks") adds "except as `trawl.md` lets the user open a higher layer".
- README: the `engine page` entry gets `layers` and the `layer_consent` setting.
- The owner's private agent notes carry the workspace-browser click rule. The PR doesn't touch them, and the final report reminds the owner to point that rule at the `browser` rung.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| `layer_consent` setting | owner edits `project.json` | `project.json` | owner | owner deletes the key | no command sets it |
| Rung allowance (`robots`, `trawl`, `browser`) | `page layers --allow <rung>` after a dialog yes (`page robots --allow` for `robots`) | `page layers`, `--list`, `brake status` | run `--allow` again | `--clear <rung>`, or it expires | per site, rung and workspace; never lifts a stop; malformed entries count as none |
| Rung result | `page read` on every exit, or `--note` | `page layers`, `--list`, `brake status` | a later result replaces it | `--clear <rung>`, or it stops counting after 24 h | shared across workspaces like stops |
| Stop rung (`layer` on a stop) | `stop_site` / `brake stop --layer` / `--note ... refused` | `page layers`, `brake status` | no, a new refusal records a new stop | expires as today | `engine brake unblock` stays the owner's |

## Done when

- After `engine page read` exits 3 on a site, `engine page layers <site>` shows `reader` refused and stopped, `robots` stopped, and `next` = `trawl` with `"ask": true` in a workspace with `layer_consent: "ask"`.
- In that state, `--check trawl` exits 2. After `--allow trawl --hours 2 --reason "..."`, it exits 0. `--check reader` still exits 3, and `engine page read` on the site still exits 3.
- `--note trawl failed --why "Cloudflare wall at tier 3"` makes `next` = `browser`. 24 hours later (with a fixed clock in tests), `trawl` is no longer dead.
- `--note trawl refused` records a stop on the `trawl` rung with the next escalated duration. `--check trawl` then exits 3, and `--check browser` still exits 0 with a live `browser` allowance.
- Without `layer_consent`, `--allow trawl` and `--allow browser` exit 2, and `page layers` never shows `"ask": true` for them. `--allow trawl` for a page that the site's `robots.txt` disallows also exits 2 without `robots_override`.
- `--allow` is refused for FamilySearch and Find a Grave, for unbraked hosts, with bad hours and with no reason. An allowance recorded in another workspace doesn't pass `--check` here.
- `page robots --allow` and `page layers --allow robots` write and read one record. The existing `page robots` and `page gate` tests pass unchanged.
- `engine page read` writes its rung result on exits 0, 1, 2 (`robots.txt`) and 3, and nothing on the other exit-2 cases.
- Malformed `layers` entries and stop `layer` values count as none, or as `reader`, and crash neither `page layers`, `--list`, `--check` nor `brake status`.
- The brake's stop message names `engine page layers` and no longer says "another tool, the browser". `trawl.md`, `archives-fr`, `genealogy-core/SKILL.md` and README describe the rules as in sections 4 to 7.
- The gate (`TMPDIR=~/.cache/gpr uvx --from pytest pytest -q -p no:cacheprovider`) passes.

## Build

Test first for every behaviour, one commit per task. Targeted tests during work; the gate once at the end.

Decisions the spec leaves to the build:

- `reader` and `robots` are one tool, so for stops they share a rank: a stop on either holds both. Ranks: `reader` = `robots` = 0, `trawl` = 1, `browser` = 2.
- `stop_site(host, reason, layer="reader")`. While a stop of lower rank is live, a refusal on a higher rung counts as a new refusal: it appends to `odmitnuti`, sets `stop` to the later of the old end and now plus the escalated duration, and sets `layer`. A refusal at the same or a lower rank keeps today's "reply to a concurrent request" behaviour. `_mirror_stop` copies `layer` with `stop`.
- `robots` applies only when the site's live `reader` result is a `robots.txt` failure (stored with `"robots": true`). `trawl` needs consent only while a stop holds `reader` or that robots failure is live. `browser --check` exits 0 only with a live allowance, since without one the user acts.
- `engine page read` writes `refused` only when this read recorded the stop. An exit 3 because the site was already stopped writes nothing.

1. **Brake: per-rung stops, results and allowances.** `engine/adapters/common/brake.py`, tests in `tests/test_access_layers.py`. `LAYERS`, `stop_site(..., layer=)`, `stop_layer(host)`, `note_layer(host, rung, result, why, by, robots=False)`, `layer_results(host, now=None)`, `clear_layer_result`, `set_layer_allow` / `layer_allow_for` / `clear_layer_allow` / `list_layer_allows` (the `robots` rung goes to the existing robots-override functions), `brake stop --layer`, the new stop message, and `brake status` lines. Depends on: none.
2. **`engine page layers` and result recording in `page read`.** `engine/adapters/common/page_reader.py` (`layers(...)`, `read`), `engine/__main__.py`, tests in `tests/test_access_layers.py`. Depends on: 1.
3. **Docs and steering.** `engine/skills/genealogy-core/trawl.md`, `genealogy-core/SKILL.md`, `archives-*/SKILL.md` where they say "never retry by any route", README, the `page_reader` and `brake` docstrings. Depends on: 1, 2.
