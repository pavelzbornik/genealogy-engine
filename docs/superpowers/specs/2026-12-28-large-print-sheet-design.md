# Large-print sheet, one A4 page per person

Printing a profile takes four pages, with a map and a fan that say little on paper. Older relatives want one page they can read and write on.

A "Print a large sheet" link on the profile opens a page made for paper: photo, family, life, and lines to write on.

## Intended UI

The user approved this mock on 2026-12-28. The left part is today's print.

![Large-print sheet](2026-12-28-large-print-sheet/mock.png)

The built sheet, printed from Chrome with the same family, a very full one, and the same in Czech:

![Built sheets](2026-12-28-large-print-sheet/built.png)

Source: [mock.html](2026-12-28-large-print-sheet/mock.html). Tier: low, one page in the site's own type and colours.

Brief: someone who reads with difficulty holds one sheet, recognises the person and writes down what they remember.

### What differs from the mock

1. **The whole photo.** The mock crops the picture around the face. That needs face marks, which come with "Faces on photos". Until then the sheet prints the whole photo.
2. **Life events in plain nouns in Czech and French:** "Narození, Thornwick", "Naissance, Thornwick". Czech would have to decline names and places, and French would need articles. English reads as in the mock.
3. **Event text comes from fields.** "Baptised by the vicar, E. Lisle" becomes "Baptised in Thornwick".
4. **The Czech and French questions do not name the person:** "Na co si vzpomínáte?", "Quels souvenirs avez-vous de cette personne ?" The name would need another form or an elision.
5. **One more sentence at the foot:** "Living relatives are not listed on this sheet."

## Content

- **Head:** name, years, and occupation with place if both are recorded.
- **Photo:** the first family photo linked to the person, with its caption. A photo that is also linked to a living or restricted person is not used. Without a photo, the family takes the full width.
- **Family:** father, mother, each partner with the marriage year, and children, all with years.
- **Life:** birth, baptism, marriages, death and burial, then up to three other dated events. Dates are in words, such as "19 March 1897". "About" and "before" stay.
- **Memories:** the question, three lines, and "Who told you, and when?" With a contact address in the site's settings, the foot asks to send the sheet back there. Otherwise it asks to give it back to the family.

Headings follow the recorded sex, "His family" or "Her family", and read "Family" and "Life" without one.

## One page, always

Body text is 16 pt and notes are 12 pt. The type never shrinks. When the content is too long, the sheet leaves out other events first, then sets children in two columns, then makes the photo smaller, and last shortens the list of children with "and 4 more". For someone with many marriages, later facts go after that.

The page shows the sheet as it will print, with a "Print" button and a link back. Neither is printed. On a phone the sheet reads as one column.

## Privacy

- A living or restricted person has no link and no sheet, and the address answers "not found".
- Living relatives are left out. The sentence at the foot stands on every sheet, so it says nothing about this family.
- Restricted relatives and events stay out through the site's own filter.

## Not included

A sheet for a whole family, a PDF from the command line, and a choice of photo. The browser prints or saves the PDF.

Nobody stores anything here, so there is no lifecycle table.

## Done when

- The sheet of an invented person prints on exactly one A4 page in Chrome, in Czech, French and English. So does one with 14 children, three marriages, long names and no photo.
- No text on it is smaller than 12 pt.
- Tests show that a living child, a living partner, a restricted parent and a photo with a living person are absent, and that a living person has no sheet.
- The static site contains the sheets.
- The link and the button work by keyboard with visible focus.
- `built.png` stands beside the mock, and the docs describe the sheet.
- `uvx --from pytest pytest -q` and the web tests pass.

Work starts after the living-people fix is on `main`.
