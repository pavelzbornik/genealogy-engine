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

**Living people.** When the person of a mark is living, the page leaves out the note, the years and the link, and still shows the reading. It checks only that mark's own person. Do not name a living person in the note of another mark, and never add a name to a reading that the record does not have.
