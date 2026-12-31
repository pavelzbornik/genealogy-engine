# Privacy across outputs

The [Ashwell fixture](../tests/privacy_family.py) imports an invented GEDCOM into a temporary workspace. Ned's birth is restricted. A baptism cites the birth record and supplies the only proof of an address and occupation. Mary is living and Jane has a source restriction. The fixture links people to records, photographs, a face annotation, research questions and a search log. A second sync withdraws a public question and permission to print a portrait.

## What readers can see

| Output | Expected result for this family |
| --- | --- |
| Private CLI and Desk | The owner can find the note, search log and internal question after withdrawal. Desk retains dates and family links while omitting links to hidden web profiles. |
| Visitor search and website | Tom and the mill photograph remain available. Mary and Jane have anonymous positions in the tree. Neither has a profile. No restricted birth, certificate, mixed photograph, private note or private search appears in pages, media or indexes. The question disappears after sync on the live site and after a rebuild on the static site. |
| GEDCOM | All profiles respect source restrictions. `full` includes living people. `web` masks them. `private` also masks people with a death, burial or supported stillbirth in the last 30 years, including Ned. It checks each accepted principal death separately, allowing ten extra years for "about". For "after" or an undated death, only the person's own accepted events can rule out a recent death. The lifespan limit includes a spare year. Missing upper bounds or conflicting birth or death intervals keep the mask in place. Shared records stay hidden even when that person falls outside the exported subtree. A cited, accepted stillbirth claim still protects the child when conflicting evidence withholds the label. The mask uses the latest year of any accepted birth, baptism, death or burial for that child. Death, burial and stillbirth date ranges use the latest possible year. The two masked bundles retain the mill photograph and family links. |
| Shared charts and books | Charts retain the public family and omit hidden names, dates and person anchors. Books omit the baptism evidence and facts it alone supports. An independently documented occupation and address can appear. Only authorized public wording can reach the closing or the full question list. |
| [Saved downloads](book-export.md#website-downloads) | A change of permission hides the set, including previews, poster lists and previous links. Python and the website check the same version 2 guard. The publisher cannot reuse a disallowed set. |
| [Approved editions](publishing.md) | The book-only portrait requires permission. Rebuilding the proof after withdrawal invalidates the old approval. The next approved edition omits the portrait. The reader tree links only to people in the edition. |

Permission to print a portrait does not include its camera notes. The print and reader PDFs use the same approved interior. Before layout, the exporter removes JPEG comments and private camera fields. If ImageMagick is unavailable or conversion fails, the exporter keeps the original JPEG scans and the information needed to display them upright and in color. It leaves the source file untouched.

## Where the rules differ

The website shows living people only with an explicit `living_policy.show_on_web` setting of `true`. That switch does not open shared book registers or change GEDCOM profiles. The [book rules](book-export.md#records-that-involve-living-people) distinguish a source about a living person from one that only mentions them.

The [event decoder](../engine/core/event_restrictions.py) reads source marks. An unreadable restriction withholds the person. A canonical list, even an empty one, takes precedence over synchronized JSON for publications. Visitor search and book evidence also check related kinds that can give away the same date. A baptism can disclose a birth. Being a witness at another person's baptism does not make it the witness's own event.

Keep the workspace, proof reports, catalog and approval files private. A sync cannot recall a saved PDF, a printed copy or a deployed static index. Withdraw affected copies, rebuild and review them before sharing again. Check stories, scans, captions and faces by hand. Automated checks cannot identify an unmarked person in a picture or decide whom a nickname means.

## How to verify

The [image checks](../tests/test_book_image_metadata.py) exercise the fallback without a working converter. With the optional renderers installed, the portrait permission test checks both PDFs, their embedded image streams and the extracted images before and after withdrawal.

Run the [reader checks](reader-compatibility.md#running-the-checks) with the optional renderers and a supported Node version. The [cross-output checks](../tests/test_privacy_contracts.py) inspect the synchronized visitor index, GEDCOM archive, chart and book markup, reader files, PDF text, links and metadata. The [permission checks](../tests/test_book_permissions.py) exercise both implementations against the same database. The [browser checks](../engine/web/scripts/crossOutputPrivacy.mjs) build the site from the same fixture and query Pagefind in Chromium before and after withdrawal.
