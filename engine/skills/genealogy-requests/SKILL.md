---
name: genealogy-requests
description: "Outbound genealogy inquiries. Use before drafting an archive/registry request, forum post, or email, and when recording sent requests, replies, and 30-day follow-ups."
---

# Outbound Genealogy Inquiries & Research Tracking

Use `data/research/` (`items.json`, `sources.json`, `requests.json`, append-only `events.jsonl`).
An item's status comes from its events. The `status` in `items.json` is only the default before the first event, so read it from `research status` or `research item show`, never from the file. Run `research stale` at the end of a session to find open items that newly read acts may answer.

## Rules
1. Run `research add` immediately for offline blockers, open questions, tree conflicts and unlinked namesakes. Keep them out of notes. Include sources for post-1902 civil registers, mairie and parish letters and archive inquiries.
   - Use `research item list|show|update|archive|reopen|remove` and `research source list|show|set|remove`. Remove only unused entries.
   - See `case --help` and `case show`. Rehearse cases and requests with `batch FILE --dry-run`.
2. **Always ask the user before sending anything external** (emails, postal letters, forum posts, paid archive orders, or account registrations).
3. **Track every step via CLI** (never hand-edit `data/research/`):
   - Check status & overdue (>30 days without reply) requests:
     ```bash
     python -I -X utf8 -m engine research status
     ```
   - Add a new research item:
     ```bash
     python -I -X utf8 -m engine research add work/item.json
     ```
     Each id in `extra.sources` or `source_ids` must be a research source, a record or a volume. Register a new
     archive with `research source set` first.
   - Record an event (drafted, sent, replied, resolved):
     ```bash
     python -I -X utf8 -m engine research event work/event.json
     ```
   - Correct an event or cancel with `{"cancel":true}`:
     ```bash
     python -I -X utf8 -m engine research fix <event_id> work/patch.json
     ```
   - Create a request, or change some of its fields (`null` removes a field):
     ```bash
     python -I -X utf8 -m engine research request set <request_id> work/request.json
     ```
     The JSON holds `source_id`, `item_ids`, an optional `title` and `note`, a `channel`, and `waits_on`.
     `channel` is `{"kind": "email|data_box|post|web_form|in_person", "address": "..."}`. The address is the
     institution's (its email, or its data box ID), never the user's. `waits_on` lists the requests whose reply
     this one needs, such as an entry number or a date. A request's status comes only from its events.
   - Remove a request entered by mistake with `research request remove <request_id>`. It refuses once the request
     has events or another request waits on it. End a request already in use with a `konec_zadosti` event
     (result `zruseno`).
4. **One open request per source.** Before you plan a request, check `research status`. If the source already has
   an open request, add the new question to it while it is unsent. If it is already sent, give the new request
   `waits_on` with the first request's ID. `research status` lists each pair of open requests to one source with
   no `waits_on` link under `request_warnings`, and `report handoff` repeats them.
5. **What to send next.** `research status` sorts requests in `request_plan`: `send_now` (drafted or planned, and
   every request in `waits_on` has a reply or has ended), `blocked` (still waiting on another request, named in
   that request's `blocked_by`), `sent`, `replied` (a reply with a next step), `closed` and `unclear` (a free-text
   status from an older workspace; fix it by recording the matching event). Do not send a blocked request.
6. **Email drafts.** Write the draft to `work/requests/<request_id>.md` (`work/` is not in Git). It starts with
   `To:`, `Cc:` and `Subject:` lines, then a blank line, then the letter. Put the user's own address and phone only
   in the draft. Then run:
   ```bash
   python -I -X utf8 -m engine research mailto work/requests/<request_id>.md [--request <request_id>] [--gmail] [--outlook]
   ```
   `--request` takes the recipient from the request's email channel, so leave `To:` out of the draft. The command
   prints a `mailto:` link, plus Gmail and Outlook on the web compose links when asked, and warns when the `mailto:`
   link is longer than 1800 characters, because some mail programs cut it. Give the user the link and the text to
   check. The user sends it. For a data box or a letter, give the user the draft text to paste or print.
   Use the Gmail and Outlook links in a desktop browser; on a phone give the `mailto:` link.
7. **French civil registry requests (`mairies`):** Generate legally compliant letters (citing *Code du patrimoine* art. L213-2) via:
   ```bash
   python -I -X utf8 -m engine fr mairie --commune "<Commune>" --departement "<Dept>" --kind birth|marriage|death --name "<Full Name>" --date "<Date>"
   ```
8. **30-day follow-up:** At session start, `engine report handoff` lists every sent request waiting >30 days with no reply. Remind the user about each one. It also lists the requests ready to send and the request warnings.
