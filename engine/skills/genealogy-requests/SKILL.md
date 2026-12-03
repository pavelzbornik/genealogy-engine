---
name: genealogy-requests
description: "Outbound genealogy inquiries. Use before drafting an archive/registry request, forum post, or email, and when recording sent requests, replies, and 30-day follow-ups."
---

# Outbound Genealogy Inquiries & Research Tracking

All open research questions, archive inquiries, registry office letters, and forum posts are tracked canonically in `data/research/` (`items.json`, `sources.json`, `requests.json`, append-only `events.jsonl`).

## Rules
1. **Always ask the user before sending anything external** (emails, postal letters, forum posts, paid archive orders, or account registrations).
2. **Track every step via CLI** (never hand-edit `data/research/`):
   - Check status & overdue (>30 days without reply) requests:
     ```bash
     python -I -X utf8 -m engine research status
     ```
   - Add a new research item:
     ```bash
     python -I -X utf8 -m engine research add pracovni/item.json
     ```
   - Record an event (drafted, sent, replied, resolved):
     ```bash
     python -I -X utf8 -m engine research event pracovni/event.json
     ```
   - Correct an existing event:
     ```bash
     python -I -X utf8 -m engine research fix <event_id> pracovni/patch.json
     ```
3. **French civil registry requests (`mairies`):** Generate legally compliant letters (citing *Code du patrimoine* art. L213-2) via:
   ```bash
   python -I -X utf8 -m engine fr mairie --commune "<Commune>" --departement "<Dept>" --kind birth|marriage|death --name "<Full Name>" --date "<Date>"
   ```
4. **30-day follow-up:** At session start, remind the user about any sent request waiting >30 days with no reply.
