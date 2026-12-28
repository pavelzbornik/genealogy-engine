# When a line stalls

A line stalls when the obvious searches for a parent, a baptism or a marriage came back empty. Work through these steps in order. The first ones cost the fewest views.

## 1. Check what the line rests on

- A line is no stronger than its weakest link. Before you look for the next generation, re-read the acts behind the link where the search stopped. A misread name or a wrong namesake one step below is a common cause of an empty search.
- An original, its duplicate register, its index, a transcription and a tree that copied any of them are one source. Three of them that agree confirm the act once. Look for a second act that was written for another reason.
- Rules for namesakes and age windows are in `identity.md`.

## 2. Read what is already attached

- Read the FamilySearch sources attached to the person, the spouse, the parents and the children before you scan a range of years. `coverage --step 2` lists the people still to read, as far as the FamilySearch snapshots show. When it says step 2 is unknown, nothing has been tracked, so look at the person's sources yourself.
- Run `report person <ID>` and `log coverage --person <ID>` to see which records are cited and which searches were logged.
- An attached source is a pointer. Open the image before you cite it as `doc`, and check that it concerns this person.
- When you read only another researcher's notes or tree, log it with `checked: "compiled"` and the outcome `limited`, or `found` when it gave a lead. It never proves that a record is missing, so the register still has to be read.

### Follow a witness through the local records

Start with `connections person PERSON --json`. Use exact IDs from the workspace. A lead can come from a single godparent whose own family is known. Follow a promising act with `connections record RECORD` and check a recurring participant with `connections witness PERSON`. Discovery sets aside witnesses who appear with more than three families. Read `--frequent-only` and repeat the original search with `--expand PERSON` if one matters.

Without a candidate, try `connections branch LINEAGE BRANCH` or `connections scan --limit 5`. Test a date window with `connections house ADDRESS`, `connections place PLACE` or `connections organization ORGANIZATION` and `--from-year` or `--to-year`. A witness at a house need never have lived there.

Run `connections between PERSON_A PERSON_B` before proposing a relationship. Read each cited act and the search log. A tree link may lack a citation, and two records can be copies of one act. Keep the suggested note private. Never publish or contact someone on the strength of a lead.

## 3. Look at the pages next to a match

- When you find one act of the family, read the entries on the same page, then the page before and after. Twins, a second marriage, a burial soon after a birth and relatives who came on the same day often stand there.
- These views count. Include them in the ticket's `--count` before you start (`tickets.md`), and stay inside the view budget of a site without tickets (`trawl.md`). When the budget is spent, log which pages are left.
- Before you open a page, run `report volume <volume> --scan <N>` to see whether someone has read it.

## 4. Widen to the people around the family

Search these people as you would the ancestor:

- **Siblings.** Another child's baptism, marriage or burial can name the mother's maiden name, the house or the home village that the ancestor's own act leaves out. A long gap between two births suggests a missing child or a move.
- **Godparents.** They were often relatives of a parent. A godparent from another village is a lead to a parent's home village, so search that village's registers for the parent's surname. It is a lead and no proof of kinship.
- **Marriage and death witnesses.** The same witness in several acts of the family may be a brother, an uncle or an in-law.
- **Neighbours.** Look at who lived in the same house and the houses beside it. Families who moved together appear side by side in both places.
- **Marriage banns.** Banns could be read in the parish of each partner. The entry in the other parish may name the home village, the parents or a former spouse. The marriage may also be recorded there.

Record these people as persons with their role in the act (`godparent`, `witness`, `resident`, `mentioned`), their residence and their occupation. In free text, nobody finds the godparent who turns up again in another family. Keep people whose kinship is unknown outside the main family, as the core skill says.

When the home village stays unknown, run `nearby-parishes --person <ID>`.

## 5. Use another record of the same event

`substitute-records.md` lists what else can record a birth, a marriage or a death, and what each one proves.

## 6. Read a long book without an index

1. Ask first whether an index exists: at the end of the volume, in a separate volume, or at the archive.
2. Set an image limit before you open the book, and write down what you will do when you reach it. The limit fits in the tickets or views you have.
3. Date a few images spread over the book and interpolate. If image 20 is from 1802 and image 120 from 1822, the book runs at about 5 images a year and 1811 starts near image 65. Open that image, read its date and correct the estimate.
4. Check that the book runs in one sequence. Some restart for each village, for each kind of act or for late entries. Then estimate within one section.
5. Read the target years in order and note each image you could not read.
6. Log the exact range: the volume in `volume_id` and the images in `scans`. In the `coverage` item, give the `years`, the images read in `pages`, the unreadable ones in `gaps`, and what you were looking for in `purpose`, such as `["birth"]`. Use `limited` when images in the target years are missing, unreadable or unread. "Searched the 1810s" tells the next session nothing.

## 7. Stop after two rounds that settle nothing

A round is one planned set of searches for one question. It settles something when it answers the question, excludes a candidate or finds a new act to follow. After two rounds in a row without any of these, stop searching for that question and do one of the following:

- **Write a request** to the archive, parish or office that holds the record, and hand it to the user to send (`genealogy-requests`).
- **Change the question.** Ask about a sibling, the spouse's family or the house, and take the new question through the steps above.

Record the choice: `research add` for a new question or an offline blocker, `research event` with `kind: "dalsi_krok"` for the next step. Name the sources that were searched, so that nobody repeats the two rounds.
