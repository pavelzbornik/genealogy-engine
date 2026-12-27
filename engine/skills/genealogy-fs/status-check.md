# Status check for FamilySearch pages

`fs-status-check.js`, beside this file, tells whether FamilySearch answered a page you loaded in the browser without a refusal. Use it after every page you load yourself, image pages and others. Don't write your own check: an empty error list proves nothing. The file reads what the browser already recorded and sends no request. You still need a ticket for the page (genealogy-core `tickets.md`).

## Use
Always open image addresses with `?view=explore`. Without it, FamilySearch rewrites the address and opens the older viewer, which skips the image orchestration request. The verdict is `unknown` with `page-changed` and `own-request-missing`.
1. Load the page with `preview_navigate` and readiness `none`. Right after that, evaluate the whole content of `fs-status-check.js` in the tab. Every new document needs this again, also after a sign-in, a redirect or a reload. The browser keeps 250 requests by default and one image page makes about 248, so a late start misses entries. On real pages the file found 36 and 5 entries this way, but 236 after `preview_open`.
2. Evaluate the check. It waits 10 seconds for the page to finish, then answers:
   ```js
   fsStatus.check({ request: '/records/images/orchestration/' })
   ```
3. On an image page, also look at a snapshot and confirm that the image is visible. Requests to other hosts always read status 0, so a refusal from the image host can't show in the list. `ok` without a visible image is not enough.

`request` is the path, or a list of paths, of the requests on `www.familysearch.org` that must be there with status 200. A path counts from its start and in whole parts: `/a/b` matches `/a/b/5` but not `/a/bc`. The path above is the one for an image page. For other pages, name a request you have seen that page make for the content you need. None is documented here, because only an image page was tested. Don't guess: without a name the verdict is `unknown`.

If `fsStatus` is not defined, the document is new. Its state is unknown: evaluate the file and check again.

## Verdicts
| `verdict` | Meaning | What to do |
|---|---|---|
| `ok` | Everything below was proven | Confirm the image is visible, then go on |
| `refused` | `refusals` lists each status of 400 or higher with its URL | Load nothing more. For 403, 429 or 503 run `engine access block <ticket> "<reason>"` |
| `unknown` | `reasons` says what could not be proven | Load nothing more until you know why |

| Reason | Meaning |
|---|---|
| `no-request-named` | `request` is missing or is not a path such as `/a/b/` |
| `own-request-missing` | the named request is not in the list, or belongs to the image before |
| `own-request-not-200` | it answered with another status below 400 |
| `status-0-on-site` | a request to `www.familysearch.org` has no readable status |
| `page-status-unknown` | the page itself shows no status 200 |
| `prepared-late` | 250 or more entries were there before the file ran, so some may be lost |
| `list-full` | the list ran full, so later entries are missing |
| `list-cleared` | something emptied the list after the file ran |
| `page-changed` | the tab went to another image or page without `prepare()` |
| `block-text` | the page text reads like a block or a CAPTCHA page. Look at the snapshot |
| `page-text-unreadable`, `sentry-unreadable` | the page text could not be read, or the page has a Sentry error log whose entries this file can't find |

URLs come back without query strings, and `*` replaces every path part except a few known words such as `records`, because it could be a person ID, a name or a token. The result holds no page text.

## From image to image inside a page
Load each image as a new page. The in-page way is not tested on the real site. For a test, evaluate `fsStatus.prepare()` right before you move to the next image, then check as above. Only requests after `prepare()` count as the next image's own. An earlier refusal in the same document stays `refused`.

## What it doesn't cover
- Not tested on the real site: a real 403, 429 or 503, moving from image to image inside a page, and any page other than an image page. On two real image pages the check answered `ok`, with 287 and 269 entries. The tests of this file use a fake window.
- A request that is still running is not in the list. If the page is slow, check again before you go on.
- `preview_snapshot` can shorten its lists. When it reports `omitted` entries, its empty console or network list proves nothing.
- The workspace's browser helper (`window.fs`) stops by itself at 403 and 429 for the requests it sends. This check doesn't replace that stop, and it doesn't replace the ticket.
