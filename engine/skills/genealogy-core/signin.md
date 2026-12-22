# Agent sign-in to browser-only sources (`engine signin`)
Some sources need an account and work only in the browser. An agent may sign in to one in a preview tab, but only when all of these hold:
- The source has a `SigninPolicy` in `sources.py`. `python -I -X utf8 -m engine signin status <source>` exits 2 for a source without one. Add a policy only after checking that the site's terms allow an automated sign-in.
- The shared record lives in the brake's state folder (`GENEALOGY_BRAKE_STATE`, default `~/.cache/genealogy_brake`). When an agent cannot write there, as in a sandbox, it does not sign in.
- The workspace `.env` sets the source's `GENEALOGY_<SOURCE>_USERNAME` and `GENEALOGY_<SOURCE>_PASSWORD`. Each value is either an `op://` reference, which the engine resolves with `op read`, or a plain value in the git-ignored `.env`. The workspace owner chooses. The private workspace's notes name the 1Password item; this public repository never names accounts, vaults or items.

Otherwise, check the tab as in step 1 below. Only if it is signed out does the user sign in (see the end of this file).

## Steps
1. Open a page of the site in a preview tab you own (T3 Code: `preview_open` with `reuseExistingTab: false`) and look at it. If it shows the account menu, you are signed in. Another thread may have signed in for the same browser profile.
2. Run `engine signin status <source>`. All threads and workspaces on the machine share one record per source. The state `expired` means the last reported success is too old to rely on; check your tab. If `may_start` is false, follow its `reason`: wait for the other agent, check your tab, or ask the user. Never retry in a loop.
3. Open the `login_url` from the status in your tab. Start `engine signin start <source>` as a background command. It prints one JSON line. Keep its `attempt` id. Pass its `js` value unchanged to `preview_evaluate` on that tab. The script opens a loopback popup, which hands the credentials to the page and fills the form. It returns only `{ok, filled}`. The credentials never pass through your tool calls, so never read them with `op` and never type them yourself.
4. Click the sign-in button with `preview_act`, wait for the page to load, and check it for the account menu.
5. Record the result with `engine signin report <source> ok --attempt <id>` or `report <source> failed --attempt <id>`. A report for an attempt that is no longer current exits 3. A failure holds every agent off for the source's cooldown, and the source caps attempts per hour (FamilySearch: 15 minutes, three attempts). On a failure, a CAPTCHA or a two-step prompt, stop and ask the user.
6. `start --force` signs in again although another agent reported a success. Use it only when your own tab shows you signed out.

## When the user signs in
Open a visible tab on the page you need (`preview_open` with `open: true`; check it with `preview_status`) and ask them to sign in there. A tab opened with `open: false` stays hidden and the user cannot find it in the panel. After the sign-in, open a fresh tab of your own in the same profile, since the user now drives the first one. The login carries over.

A sign-in belongs to one browser profile. A thread whose tab is still signed out signs in under the rules above, or hands its work on that site to a signed-in thread.
