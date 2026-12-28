# War records across borders

Sources that serve several countries. Checked on the institutions' own pages in December 2026. The rules for each host are in `adapters/common/sources.py`, and `brake` enforces them.

| Source | Registry name | Covers | Who reads it |
| --- | --- | --- | --- |
| Austro-Hungarian casualty lists | `compgen-des` | Dead, wounded, missing and captured, 1914-1919 | Single-name searches |
| Austro-Hungarian service records | none | Birth years to about 1900 | The archive that holds them |
| Red Cross prisoner cards | `icrc-1914-1918` | Prisoners and civilian internees, mostly Western Front, Romania and Serbia | Single-name searches |
| Arolsen Archives inquiry | `arolsen-inquiry` | People persecuted under National Socialism, forced labourers, displaced persons | The user sends the form |

Two men with the same name and birth year are common in these files. Link a hit to a person only when the home place, the unit or a relative agrees too. Until then, log it as a lead (`research add`).

## Austro-Hungarian casualty lists, 1914-1919

- **Holds.** An index of the printed *Verlustlisten*, 709 lists and 11 supplements with nearly 37,000 pages, made by CompGen volunteers. In October 2021, 2.6 million entries were done and fewer than 87,000 were left. [CompGen report](https://www.compgen.de/2021/10/verlustlisten-oesterreich-ungarn-auf-der-zielgrade/)
- **Search.** By surname, given name, home place (*Heimatort*), district, birth year, unit and status. Leave the birth year out at first and try the German, Czech, Italian or Hungarian spelling of the name and the place. [Search form](https://des.genealogy.net/ou1wk/search)
- **Proves.** That the army printed this name with this unit and status. *Status* says dead, wounded, missing or captured, so a hit is not a death. *Heimatort* is the place of home right, which can differ from the birthplace. Use `prob` until the printed page is read, and find the death in a register.
- **Cite.** Verlustliste Österreich-Ungarn, issue number (*Ausgabe*), date and page as the entry gives them, with the address of the index.

## Service records of the Austro-Hungarian army

From 1868 the local recruiting districts kept the service sheets (*Grundbuchsblätter*), and the records of men born 1865-1900 stayed where the man had his home right. Most of what stayed outside Austria was destroyed later. To ask, the user needs the full name, the birth date, and the birthplace or home right.

| Home right in | Where to ask, by birth year |
| --- | --- |
| Lower Austria, Vienna, Carinthia, Styria, Burgenland | Kriegsarchiv, Vienna |
| Upper Austria | Kriegsarchiv; the sheets from 1865 on were closed for processing in December 2026 |
| Salzburg | Salzburger Landesarchiv for 1865-1900, online |
| Tyrol with South Tyrol | Tiroler Landesarchiv, Innsbruck, from about 1850 or 1865, online; later Italian sheets from 1876 in the Bolzano state archive |
| Vorarlberg | Vorarlberger Landesarchiv, Bregenz, from 1865 |
| Bohemia, Moravia, Austrian Silesia | Military Historical Archive, Prague, for 1865-1886; 1887-1898 mostly discarded. Some southern Bohemian and Moravian sheets are in Vienna |
| Galicia, Bukovina | Central State Historical Archives of Ukraine, Lviv (TsDIAL), from 1865 |
| Trieste, Istria, Gorizia | Trieste state archive for 1860-1900, more in Gorizia |
| Trentino | Trento state archive, from 1867 |
| Hungary | No sheets survive in Hungary itself; try the other successor states |

For birth years up to 1864, the Kriegsarchiv has the sheets for today's Austria. Officers who took another citizenship after 1918 usually had their files (*Qualifikationslisten*) handed over to that state. [Kriegsarchiv research guide](https://www.oesta.gv.at/benutzung/Recherche-zu-Hause/forschungshinweise/kriegsarchiv/Ich-suche-einen-Offizier-Unteroffizier-einfachen-Soldaten-im-Zeitraum-1868-1918-Allgemeine-Wehrpflicht.html)

When the sheet is lost, the Kriegsarchiv still has card indexes of war losses for the whole army: hospital admissions, prisoners of war (*Kriegsgefangenenkarteien*, with the place of capture and the camp) and deaths. The cards follow a phonetic order that takes practice, so ask the archive to search. [Guide to genealogy in the Kriegsarchiv, 2014, section 2.2.1.4](https://www.oesta.gv.at/dam/jcr%3A11904403-cdc8-4694-be82-c59c80ebf3cd/Genealogie%20im%20Kriegsarchiv%20%2805%2012%202014%29.pdf)

A service sheet can be `doc` for the service and is good evidence for the birth date and home right. Cite the archive, record group, birth year, box or number, and name.

## Red Cross prisoner cards, 1914-1918

- **Holds.** About five million index cards and 400,000 pages of lists on some two million of the more than seven million prisoners of the war. The archives of the International Committee of the Red Cross (ICRC) in Geneva keep them. Lists from the Eastern Front went to the Danish Red Cross in Copenhagen, from 1917 also those of Austro-Hungarian prisoners. A man captured by Russia is therefore usually missing here.
- **Search.** By name only, after choosing nationality at the time of capture and military or civilian. Cards are grouped by sound and by letters that look alike, so read the neighbouring names. Read every card for the name, because one man can have several. Then enter each reference number on the card to open the list it came from. A service number helps with common names. [Search](https://grandeguerre.icrc.org/en/File/Search) · [How to search (PDF)](https://grandeguerre.icrc.org/Content/help/FAQ_en.pdf)
- **Proves.** The list behind the card can be `doc` for capture, a transfer or a death in captivity. A request card shows only that the family asked about him. The ICRC does not answer requests about individual people at present.
- **Cite.** "ICRC Archives [ACICR C G1]", as the terms ask, with the catalogue, the card and the list reference. The terms allow downloads for personal use and forbid putting the content in any other database. Write your own summary and link to the card. Do not store its image with `record media` or publish it.

## Arolsen Archives

- **Holds.** Documents on people imprisoned in camps, ghettos and Gestapo prisons, Soviet prisoners of war and Italian military internees among them, on civilian forced labourers in the German Reich, and on displaced persons after 1945. For soldiers of the German army and for expellees, it refers to the Bundesarchiv.
- **Search first.** The user searches the [online archive](https://collections.arolsen-archives.org/en/search). In a workspace with the Czech tools, `arolsen.py` does it after the user's own consent.
- **Try other spellings.** The archive's cross-reference cards show what clerks did to names: double names switched round (Holdt-Aanensen for Aanensen-Holdt), letters that sound alike (Crouzet, Grouzet), missing letters (Kielszek for Kieliszek), "von" cut to "v.", and first names in another language (Adalbert, Vojteck). A matching birth date or prisoner number tied such files together, so compare those before you accept or reject a hit. [Cross-reference cards](https://eguide.arolsen-archives.org/en/archive/details/its-cross-reference-card)
- **Then ask.** When the search finds nothing, draft an inquiry with every spelling, the birth date and place, the last residence and what the family knows, and have the user send the [inquiry form](https://arolsen-archives.org/en/archive/inquiry/). An answer takes 6 months on average and up to 14. Track it with `genealogy-requests`.
- **Proves.** A camp or labour document can be `doc` for the imprisonment or the work. Birth dates and names on it may be wrong, so check them against the register.
- **Cite.** Arolsen Archives, the reference number and document ID, and the address of the document or the date of the reply.
