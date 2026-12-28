# More German sources

Checked on the institutions' own pages in December 2026. The rules for each host are in `adapters/common/sources.py`, and `brake` enforces them. Indexes and compiled books are leads: record a hit with confidence `prob` at most, and read the register entry before you use `doc`.

| Source | Registry name | Covers | Who reads it |
| --- | --- | --- | --- |
| Online-Ortsfamilienbücher | `online-ofb` | Compiled families, village by village | Single lookups |
| CompGen meta-search | `compgen-meta` | One search over many volunteer databases | Single-name searches |
| Bremen passenger lists | `bremen-passenger-lists` | Departures, mainly 1920-1939 | Single-name searches |
| Poznan Project | `poznan-project` | Marriages 1800-1899, province of Posen and neighbours | The user only |
| BaSIA | `basia` | Indexed records of Greater Poland | The user's browser; an agent's browser only with the user's yes |

## Start of civil registration

| Area | From | Source |
| --- | --- | --- |
| Left bank of the Rhine, today's Rhineland-Palatinate | 1798, in a few places 1793-1797 | [Landesarchivverwaltung Rheinland-Pfalz](https://lav.rlp.de/geschichte-entdecken/familienforschung/personenstandsarchiv) |
| Kingdom of Westphalia | 1808 | [Landesarchiv NRW](https://www.archive.nrw.de/landesarchiv-nrw/geschichte-erfahren/familienforschung/zum-einstieg/hat-die-person-vor-1874-gelebt) |
| Grand Duchy of Berg | 1810 | Landesarchiv NRW, same page |
| French departments right of the Rhine | 1811 | Landesarchiv NRW, same page |
| Baden | 1870 | [Landesarchiv Baden-Württemberg](https://www.landesarchiv-bw.de/de/recherche/rechercheratgeber/57481) |
| Prussia | 1 October 1874 | [Hessisches Landesarchiv](https://landesarchiv.hessen.de/ueber-uns/personenstandsarchiv-hessen/allgemeine-informationen) |
| German Empire, Württemberg included | 1 January 1876 | Hessisches Landesarchiv, same page |

- On the left bank the municipalities kept the registers going after French rule ended. In Westphalia the French-era registers stop: the archive for Westphalia-Lippe has them only for 1808-1814, and duplicates of the church books fill the years up to 1874.
- The Baden *Standesbücher* of 1810-1870 are second copies of church books, not civil registers. The state archive holds them. [Landesarchiv Baden-Württemberg](https://www.landesarchiv-bw.de/de/recherche/rechercheratgeber/59009)
- The *Standesamt* keeps births for 110 years, marriages for 80 and deaths for 30. After that the registers go to an archive, which can be the town's or the state's. Ask which one holds the first copy and which the duplicate.
- Cite the archive, *Standesamt*, register type, year and entry number.

## Online-Ortsfamilienbücher (`online-ofb`)

- **Holds.** Family books for villages and towns, made from GEDCOM files that volunteers send to the Verein für Computergenealogie (CompGen). Many cover places in today's Poland and other countries. [Online-OFB](https://www.online-ofb.de/)
- **Search.** Pick the place, then the surname. Read the book's introduction for its sources, its years and its author.
- **Proves.** Nothing by itself. It shows how the author joined the entries into families, and that work can be wrong. Take the dates it gives to the parish or civil register.
- **Cite.** Online-Ortsfamilienbuch, place, author, person, address and date of access. Keep it in a volume of its own, apart from the registers.

## CompGen meta-search (`compgen-meta`)

- **Holds.** No records of its own. It sends a surname, with or without a place, to GEDBAS, the address book database, the Ortsfamilienbücher, gravestones, the German casualty lists of the First World War, the Bremen passenger lists and others. [Metasuche](https://meta.genealogy.net/)
- **Search.** It waits 10 seconds for answers and switches off a database that fails too often, so a miss is not complete. The data entry system (DES) answers only when the place is empty. Search once with the place and once without.
- **Proves.** Nothing by itself. Open the database behind the hit and judge that source.
- **Cite.** The database behind the hit, never the meta-search. Log the search with the databases that answered.

## Bremen passenger lists (`bremen-passenger-lists`)

- **Holds.** Passengers who left through Bremen and Bremerhaven. Complete runs survive only for 1907/08, 1913/14 and 1920-1939, about 3,000 lists for the last period. Almost all the older lists were destroyed. The database also has a few earlier ships and the Bremen passport registers. The archive of the Handelskammer Bremen holds the originals of 1920-1939. [State Archives' guide, 2026](https://www.staatsarchiv.bremen.de/sixcms/media.php/13/Leitfaden%20Auswanderungsquellen%202026-02-27.pdf) · [Handelskammer Bremen](https://www.ihk.de/bremen-bremerhaven/Ueber_uns/medienzentrum/Archiv_channel/Archiv_der_Handelskammer_Bremen/)
- **Search.** By surname, ship, departure day, destination or home town, with a Soundex option. [Database](https://www.public-juling.de/passagierlisten/)
- **Proves.** That a person of that name was listed for that sailing. The home town on the list is the best lead back to a parish. A miss before 1920 means little: try the arrival lists of the destination country and other ports, such as Hamburg (lists from 1850 to 1934).
- **Cite.** Handelskammer Bremen, passenger list, ship, departure date, with the database and its address. Request a copy of the original from the Handelskammer before you use `doc`.

## Former eastern territories

The registers are mostly in Polish state and diocesan archives. "Posen" in an emigrant's papers nearly always means the whole Prussian province, not the city.

### Poznan Project (`poznan-project`)

- **Holds.** An index of over 2 million marriages from 1800 to 1899 in the former province of Posen and neighbouring districts. The project estimates that it has about 75 percent of the region's marriages. [About the project](https://poznan-project.psnc.pl/page.php?lang=en&page=about)
- **Search.** The user searches by the surnames of the couple, and the spouses' mothers if wanted. Similar spellings are matched, and wildcards do not work. Narrow by years, region or register type (Catholic, Lutheran, civil). The site prohibits automated extraction and sharing exports. [Search help](https://poznan-project.psnc.pl/page.php?lang=en&page=help_search)
- **Proves.** Where to look. *Original record* names the archive that holds the entry.
- **Cite.** Poznan Project, parish or office, year and entry number. Cite the register once it is read.

### BaSIA (`basia`)

- **Holds.** Over 7 million index entries from more than 800 places in western Poland, made by volunteers from state and church archives, mostly for the 18th to 20th centuries. Many link to a scan. [BaSIA](https://www.basia.famula.pl/en/)
- **Search.** The user searches by name, place and distance, years, and document type. Adding a second person finds records that name both, such as a child and a parent. `robots.txt` closes the search to tools, and the [terms](https://www.basia.famula.pl/en/regulamin) forbid mass automated download.
- **Proves.** Where to look. The terms themselves say that the original document decides.
- **Cite.** As the terms ask: "BaSIA – Baza Systemu Indeksacji Archiwalnej" and the archival reference. Open the scan and cite the register.
