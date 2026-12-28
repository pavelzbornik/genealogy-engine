# Marks: the reading of each line on a scan

A mark is a box around one line or word of an entry, with its reading and, if known, the person it means. `boxes` outline the whole entry. The website lets visitors read a marked scan line by line. The engine does not read the image, so you place every mark.

1. Store the act and its full transcription first (`record apply`), and publish the scan (`record media`). Place marks on the published scan. When you replace the scan later, check the marks again, because the boxes may no longer fit.
2. Add the lines in reading order, as fractions of the scan from left, top, right and bottom. The coordinates of a crop are not those of the scan, so convert them first.

   ```bash
   python -I -X utf8 -m engine mark add record <id> --box 0.389,0.484,0.477,0.522 --text "late Thorne" --person <person_id> --note "Late means her name before marriage."
   python -I -X utf8 -m engine mark add record <id> --file work/marks.json --dry-run
   ```

   The file is a JSON list with the fields `box`, `text`, `person_id`, `note` and `uncertain`. Run it again without `--dry-run` to write it.
3. Write the reading as it stands in the record, in the record's own language. Cover the whole entry, and keep `[…]` for a gap and `(?)` for a doubtful word. The page replaces the transcription with the readings only when they hold everything it says.
4. Set `--uncertain` where the reading or the person is in doubt. Name a person with `--person` only when you are as sure as you would be for a participant of the event.
5. Use `--note` for a short explanation to visitors, such as an old word or an abbreviation.
6. Run `mark preview record <id> -o work/marks.html` and open the page. Check that each box is on its line and that the order is right. Correct with `mark edit`, or `mark remove` with a reason.
7. `audit` names damaged marks and marks with words that the transcription lacks. When a reading changes, change the mark and the transcription.

## Living people

Readings and notes are public text, and nothing searches them for living people. The page leaves out the note, the years and the link only when that mark's own person is living. It always shows the reading.

- Before you mark an entry, check who in it may be living, also people without a profile. Doubt counts as living.
- In a `--note`, never write anything that identifies a living person or tells something about them, with or without a name. This holds for every mark, whoever its person is.
- When the reading itself names or identifies a living person, set `--person` to them. With `living_policy.show_on_web` not `true`, the site then hides the whole record, because it is linked to someone living.
- When you cannot link them, for example because they have no profile, leave those words unmarked. The record's own transcription would still show them, so ask the user before the record is published.
- That the words stand in the record is no permission to publish them. When `show_on_web` is `true`, sensitive matters still need the user's consent (`genealogy-web`, Privacy).
- Never add a name to a reading that the record does not have.
