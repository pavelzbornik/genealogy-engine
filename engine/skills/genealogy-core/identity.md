# Identity, weak links and age windows

A clear reading of an entry does not show that the entry is about your ancestor. These rules decide when a person is `doc` and where the next search goes.

## When a person is `doc`

- Mark a person `doc` only when you read the entry on the scan and two independent details confirm it is the same person: parents, house, spouse or an exact date.
- A clearly read baptism of another Jan Novák stays `prob`.
- An original, its duplicate register, its index, a transcription and a tree that copied any of them count as one source.

## A register omits the name

- Leave an unresearched parent slot open. If a source omits a parent and there is nobody to link, use `person unnamed-parent` on the child.
- If the evidence identifies a particular relative who connects people, give them a person ID and `"name_status":{"kind":"unknown"}`. Cite each link separately. Use `person set-name` on that ID when you find the name.
- Keep the surname only when the act supports it. Leave descriptions in the transcription. Use `"name_status":{"kind":"never_named","record_id":"rec_1"}` only if that record explicitly says no name was given.
- A stillborn child can have a name. Record `"birth_outcome":{"kind":"stillborn","record_id":"rec_1"}` on the cited birth, baptism, death or burial. A child who lived two hours has `live_birth` and the stated age on the death's principal. Equal dates or a missing baptism settle neither question.
- Give twins separate IDs and separate events with one principal each. Never merge them on the strength of the same year, parents or label. Use `audit --section content` to find old descriptions for inspection.

## Namesakes

- When several people share the name, list each candidate in the person's `note`: baptism, parents, house, spouse, death, and what excludes them.
- The best fit stays `prob` until a record excludes the others.
- Cousins of the same name often lived in one village, sometimes in one house. A house alone does not tell them apart. Ask for the parents and the spouse.
- `engine search` hits marked `"match": "any_word"` lack some of your words, so the person or fact may still be absent. Without `--type`, if only stories contain every word, search lists them first and fills spare places with partial matches from other types. Among the first 20 partial matches, it shows up to two per type before the rest. Use `--type record` or `--type log` to see one type in rank order.

## Weakest link first

- A line is no stronger than its weakest link.
- Before going up a generation, strengthen the weakest link that has the most ancestors above it: a `prob`, an `mh`, or a `fam` not yet checked in a record.
- Run `report weak-links` to find that link, and `report line-ends` to see where each line stops and whether a research item covers it.
- Never search above an unresolved namesake. Ancestors found above it may belong to another family.
- When searches for the link come back empty, follow `stalled-lines.md`.

## Age windows

- Stated ages are estimates, often off by 2–5 years.
- Old people's age at death tends to run high, often by 5–10 years and sometimes by 15–20. Widen the baptism window mostly toward later years, and never exclude a candidate on age at death alone.
- Trust a baptism date over age at marriage, age at marriage over a census age, and a census age over age at death. Start the window from age at marriage when you have it.
- When you know the baptisms of other household members, measure how far their stated ages are off and shift the window by that amount.
