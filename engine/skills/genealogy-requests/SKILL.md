---
name: genealogy-requests
description: "Outbound genealogy inquiries. Use before drafting an archive/registry request, forum post, or email, and when recording sent requests, replies, and 30-day follow-ups."
---

# Outbound Genealogy Inquiries & Research Tracking

All open research questions, archive inquiries, registry office letters, and forum posts are tracked canonically in `data/research/` (`items.json`, `sources.json`, `requests.json`, append-only `events.jsonl`).

## Rules
1. **Register every offline blocker & open question immediately:** Whenever a search hits a missing/post-1902 civil register, a required *mairie*/parish letter, an unresolved GEDCOM/tree conflict, or an unlinked namesake, register it via `research add` (not just in ad-hoc markdown notes) so the web's research page tracks every open lead. A source that is not online (a register available only on request, a parish office, a military or state archive) is a research item with that source, not a line in a notes file such as the `archivni_dotazy.md` or `zadosti.md` of older workspaces.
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
   - Record an event (drafted, sent, replied, resolved):
     ```bash
     python -I -X utf8 -m engine research event work/event.json
     ```
   - Correct an existing event:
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
   The Gmail and Outlook links work only in a desktop browser; on a phone give the `mailto:` link.
7. **French civil registry requests (`mairies`):** Generate legally compliant letters (citing *Code du patrimoine* art. L213-2) via:
   ```bash
   python -I -X utf8 -m engine fr mairie --commune "<Commune>" --departement "<Dept>" --kind birth|marriage|death --name "<Full Name>" --date "<Date>"
   ```
8. **30-day follow-up:** At session start, `engine report handoff` lists every sent request waiting >30 days with no reply. Remind the user about each one. It also lists the requests ready to send and the request warnings.
