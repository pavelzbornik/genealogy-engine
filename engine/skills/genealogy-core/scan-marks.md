# Marks: lines on a scan and faces on a photo

For faces, go to "Faces on a family photo" below. On a scan, a mark is a box around one line or word of an entry, with its reading and, if known, the person it means. `boxes` outline the whole entry. The website lets visitors read a marked scan line by line. The engine does not read the image, so you place every mark.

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

## Living people on a scan

Readings and notes are public text, and nothing searches them for living people. The page leaves out the note, the years and the link only when that mark's own person is living. It always shows the reading.

- Before you mark an entry, check who in it may be living, also people without a profile. Doubt counts as living.
- In a `--note`, never write anything that identifies a living person or tells something about them, with or without a name. This holds for every mark, whoever its person is.
- When the reading itself names or identifies a living person, set `--person` to them. With `living_policy.show_on_web` not `true`, the site then hides the whole record, because it is linked to someone living.
- When you cannot link them, for example because they have no profile, leave those words unmarked. The record's own transcription would still show them, so ask the user before the record is published.
- That the words stand in the record is no permission to publish them. When `show_on_web` is `true`, sensitive matters still need the user's consent (`genealogy-web`, Privacy).
- Never add a name to a reading that the record does not have.

## Faces on a family photo

Mark a photo when the family has told you who is on it, or to ask visitors about someone nobody knows. The photo needs an entry in `documents.json` and its picture in `crops/`.

**Never name anyone from their looks.** Do not compare faces, and do not infer a name from age, dress or likeness to another photo. A name comes from a caption, writing on the back, or a person who knew them. Say in `--note` where it comes from, without naming or describing anyone living.

```bash
python -I -X utf8 -m engine mark add photo <id> --box 0.12,0.2,0.2,0.41 --person <person_id>
python -I -X utf8 -m engine mark add photo <id> --box 0.4,0.18,0.47,0.38 --name "Miss Orris, teacher" --deceased
python -I -X utf8 -m engine mark add photo <id> --box 0.7,0.2,0.78,0.4 --unknown
python -I -X utf8 -m engine mark preview photo <id> -o work/faces.html
```

1. Give each face exactly one of `--person` (in the tree), `--name` (outside the tree) and `--unknown`. Use `--name` only for someone who does not belong in the tree.
2. When a source gives a name but doubt remains, add `--uncertain`. Without a source for a name, use `--unknown`. When the answer comes, run `mark edit`, with `--certain` once the doubt is gone.
3. The preview shows saved marks only, and `--dry-run` draws nothing. So add the faces, open the preview, and correct each box with `mark edit photo <id> <mark> --box ...`. Commit and deploy only when every box holds the right face. Faces are numbered from left to right.
4. `--person` also links the photo to that person's profile. Removing the mark keeps the link, so correct a wrong person's link with `registry upsert documents`.

**Living people.**

- Someone living from the tree appears only as a number and "Living person", without name or note. Their face stays visible while `show_on_web` is `true`. When it is not, the photo has no page.
- Give `--deceased` only when you know that the person has died. Without it the website withholds the name.
- A face that is unknown, or named without `--deceased`, does not hide the photo, even if that person is living. When someone on it may be living and is not in the tree, ask the user before the photo is published.
- The website shows captions as they are, and notes on unknown faces and on people who have died. In all of them, never write anything that identifies a living person or tells something about them, with or without a name. That includes a birth date, an address, a school or job, and a reference such as "number 2" or "the girl on the left".
- `mark add` warns when a caption names a living person who is linked to the photo, and `audit` when that person is marked on it. They do not notice other facts about someone living, anyone outside the tree, or what a note says. No warning does not mean that the text is safe, so read every caption and note yourself.
