# Faces on photos

A family photo is a thumbnail with a caption that opens the bare picture. Once the people who knew the faces are gone, the names are lost.

A photo with marked faces gets its own page: numbered faces, a list of who is who, how they belong together, and a way to say who an unknown face is. Faces are marked by hand. The engine has no recognition software and gets none.

It uses the marks from "Reading on the scan" and is built after it.

## Intended UI

The user approved these mocks on 2026-12-28. The left half of each image is today's page.

![Desktop](2026-12-28-photo-faces/mock-desktop.png)

![Phone](2026-12-28-photo-faces/mock-phone.png)

Source: [mock.html](2026-12-28-photo-faces/mock.html). Tier: low, one page in the site's own style.

Brief: a relative finds a face, reads the name, and can tell the family about a face nobody knows.

### As built

![Built, desktop](2026-12-28-photo-faces/built-desktop.png)

![Built, phone](2026-12-28-photo-faces/built-phone.png)

![Built, unknown, unnamed and living](2026-12-28-photo-faces/built-kinds.png)

![Built, large-print sheet](2026-12-28-photo-faces/built-sheet.png)

### What differs from the mocks

1. **Relation words only for close family.** The list says "father", "mother", "husband or wife", "child", "brother or sister" of the person whose profile the visitor came from. "Likely Thomas's uncle" is left out.
2. **The sentence "If number 1 is Frederick, he is John's brother" is left out.** An uncertain person appears in the list with "?" and not in the family diagram.
3. **Names stand as the tree stores them,** without "born Brightwell" unless that is the stored form.
4. **"Tell us who this is" opens the visitor's own mail program** with the photo and the number filled in. It appears only when the site's settings have a contact address.
5. **Small changes while building.** The caption is the title. A line above the list says to whom "wife" or "father" refers. "Open the picture" leads to the bare photo, which the thumbnail did before. The button to write to us stands in the row of its face. On a phone the chosen name also stands right under the photo. The sentences carry the numbers of the faces and replace the diagram wherever it would be too small to read. Its order follows the faces, so a wife can stand on the left.

## A mark on a photo

A photo mark has `id`, `box`, `note` and `uncertain` as on a record, and exactly one of:

- `person_id`: someone in the tree;
- `name`: someone who is not in the tree, with `"deceased": true` if that is known;
- `unknown: true`: nobody knows yet.

The commands are those of "Reading on the scan", with `photo` in place of `record`:

```
engine mark add photo <id> --box ... --person <id> | --name "Miss Orris, teacher" [--deceased] | --unknown [--uncertain] [--note "..."]
```

Marking someone from the tree also links the photo to them, so it appears on their profile and the privacy rules apply to it. Removing the mark keeps that link, and the command says so.

## Lifecycle

| Thing | Create | View | Edit | Remove | Notes |
|---|---|---|---|---|---|
| Face | `mark add photo`, `batch` | `mark list`, `mark preview`, photo page | `mark edit`, for example from unknown to a person | `mark remove`, `batch` | Merging people moves the faces. A person with a marked face can't be removed until the mark is changed. Removing a photo removes its marks. |
| Photo | today's `registry upsert documents` | profile | the same | `registry remove documents` | unchanged |

## The page

- The profile's thumbnail leads to the page when the photo has marks. Without marks it opens the picture, as today.
- Faces are numbered from left to right. An uncertain or unknown face has a dashed ring, and the list says "?" or "Not known yet".
- Pointing, clicking or focusing a face highlights its line in the list, and the other way round. The visitor's starting person is highlighted first.
- "How they belong together" shows parents, partners and children among the certain people. It appears when at least two of them are related that way. More than three generations, and every phone, get sentences instead of the diagram.
- The large-print sheet crops its photo around the person's face when it is marked.

## Privacy

- **Living people stay unnamed.** The face keeps its number, and the list shows the site's "Living person" label without years, relation, note, link or "Tell us who this is". They are not in the family diagram.
- **People outside the tree** are named only with `--deceased`. Otherwise the list says "Name not shown". The command prints this, so nobody is surprised.
- **Restricted people** hide the whole photo, as today.
- **Captions** are the author's own words and stay as they are. `mark add` and `audit` warn when a caption contains the name of a living person who is marked in the photo.
- Hidden names are also missing from the page source, the search index and the mail text.

## Not included

Photo plates in the book, voice notes, and any automatic finding or matching of faces.

## Done when

- On an invented photo with six faces, the desktop and phone pages match the mocks.
- Every command and `batch` step works on a photo, and each refuses a mark with no identity or with two.
- Tests show that a living person's name, years and ID are absent from the page source, and cover a person outside the tree with and without `--deceased`, a restricted person, a person merge and its undo.
- A photo without marks looks and opens as before.
- All of it works by keyboard alone, at 390 px width, and in Czech, French and English.
- The static site contains the photo pages.
- `built-*.png` stand beside the mocks, and the docs describe the marks.
- `uvx --from pytest pytest -q` and the web tests pass.
