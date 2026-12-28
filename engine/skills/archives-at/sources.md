# More Austrian sources

Checked on the institutions' own pages in December 2026. The rules for each host are in `adapters/common/sources.py`, and `brake` enforces them. An index hit or a burial entry is a lead: record it with confidence `prob` at most, and read the register entry before you use `doc`.

| Source | Registry name | Covers | Who reads it |
| --- | --- | --- | --- |
| Matriken Tirol Online | `matriken-tirol` | Tyrolean parish registers, baptisms to 1925, marriages and deaths to 1938 | The user's browser; an agent's browser only with the user's yes |
| GenTeam | `genteam` | Name indexes, over 23 million entries | The user only |
| Friedhöfe Wien | `friedhoefe-wien` | Burials in the city's cemeteries | Single-name searches |
| IKG Wien | `ikg-wien` | Jewish registers of Vienna, 1784-1938 | The user sends an enquiry |

## Which office kept the register

- **Most of Austria.** The recognised churches and religious communities kept the registers for the state until 31 July 1938 for marriages and 31 December 1938 for births and deaths. They still hold those books (*Altmatriken*) and issue certificates from them. The *Standesamt* starts after that. [PStG 2013, § 62](https://www.ris.bka.gv.at/NormDokument.wxe?Abfrage=Bundesnormen&Gesetzesnummer=20008228&Paragraf=62)
- **Burgenland.** The area belonged to Hungary, where the state took over on 1 October 1895. From that date, ask the municipality, *Standesamt* or *Bezirkshauptmannschaft*; the church books after it have no legal force. [Diocese of Eisenstadt](https://matriken.at/de/gesetzliche_bestimmungen)
- **Closed years.** Births open 100 years after the entry, marriages after 75 and deaths after 30. Births and marriages stay closed while the person is alive. [Tyrolean State Archives, citing PStG 2013 § 52](https://www.tirol.gv.at/kunst-kultur/landesarchiv/matriken-tirol-online/)
- **State registers begin** on 1 August 1938 for marriages and on 1 January 1939 for births and deaths, but on 1 October 1895 in Burgenland.
- **Military registers** from before August 1938 are at the Austrian State Archives (PStG 2013, § 62).
- **Service records** of men whose home right lay outside today's Austria stayed in the successor states. See `genealogy-core/war-records.md`.

## Matriken Tirol Online (`matriken-tirol`)

- **Holds.** Scans of the registers of the Catholic parishes in the state of Tyrol (Diocese of Innsbruck and the Tyrolean part of the Archdiocese of Salzburg) and of the Protestant parish Innsbruck-Christuskirche. The Tyrolean State Archives run it. It covers today's state of Tyrol, so look for South Tyrol elsewhere.
- **Search.** Start from the [terms page](https://www.tirol.gv.at/kunst-kultur/landesarchiv/matriken-tirol-online/), which the user reads and accepts, then choose the parish and the book. `robots.txt` closes the rest of the site to tools.
- **Proves.** The scan is the register entry itself, so a full reading can be `doc`.
- **Cite.** Tiroler Landesarchiv, Matriken Tirol Online, parish, book and years, page or image number. The terms allow private and scholarly use. Publishing an image or passing it on needs written consent from the diocese, so link to it and keep it out of the public site.

## GenTeam (`genteam`)

- **Holds.** Volunteer-made databases by Felix Gundacker and others: Catholic, Protestant and Jewish registers in Vienna, Catholic, Protestant and Jewish indexes elsewhere, civil marriages, death notices, gravestones, and a gazetteer. The Jewish index covers Vienna, Baden, Mödling and Sankt Pölten from 1826 to 1938, with births only to 1916. Each database lists its parishes and years under *Hilfe/Info*. [GenTeam](https://www.genteam.at/)
- **Search.** The user registers for free, and approval can take a day. *Gesamtsuche* gives a first overview by surname and given name. Then search the single database, which has more filters. Choose *Enthält* to catch forms such as "Hoferin". The wildcards `*` and `?` do not work.
- **Limits.** The [terms](https://www.genteam.at/de/datenschutz-deutsch) forbid automated reading of the databases and passing records or access codes to others. Never ask for the user's password. Ask for the parish, date and record number of a hit, then open the register.
- **Proves.** Which register to open. The index can contain reading errors.
- **Cite.** As the terms ask: GenTeam, www.GenTeam.at, the database (for example *Trauungsindex von Wien*) and the record number. Cite the register as the source once it is read.

## Friedhöfe Wien (`friedhoefe-wien`)

- **Holds.** Everyone buried in the cemeteries run by Friedhöfe Wien GmbH. Denominational cemeteries are not included, so a miss says nothing about a Jewish or Protestant one. [Verstorbenensuche](https://www.friedhoefewien.at/verstorbenensuche)
- **Search.** By name, one person at a time. For more than the search shows, the company's archive answers written requests at 35 euros per half hour begun, up to 140 euros per person. That request is the user's to send (`genealogy-requests`). [Archive requests](https://www.friedhoefewien.at/archivauskuenfte-und-forschungsarbeiten)
- **Proves.** That a person of that name lies in that cemetery. Compare the dates and the others in the grave before you link it to anyone, as `genealogy-core/graves-and-notices.md` says.
- **Cite.** Friedhöfe Wien GmbH, Verstorbenensuche, cemetery, the grave details shown, and the date of the search.

## IKG Wien (`ikg-wien`)

- **Holds.** Birth, marriage and death registers of Vienna's Jewish community from 1784 to 1938. The *Matrikenamt*, part of the community's archive, keeps them and issues certificates. [Archive](https://www.ikg-wien.at/service-archiv)
- **Search.** Look for the entry in the GenTeam index first. Then the user sends the signed *Benutzerbogen* by email with the full details they have. The office gives no information by phone, does no family research, and charges its fees even when it finds nothing. Visits need an appointment. [Using the archive](https://www.ikg-wien.at/benutzung-des-archivs)
- **Proves.** A certificate or a copy of the entry can be `doc`.
- **Cite.** Archiv der IKG Wien, Matrikenamt, register type, year, entry number, and the date of the reply.

## Geneanet indexes for Austria

This section is older than the check of December 2026 and was not part of it. The access rules are in `SKILL.md`. Geneanet is a lead only.

Even on a free account, its indexes cover Vienna parish registers (1600 to 1960) and Lower Austria / Diocese of St. Pölten registers (1628 to 1955), alongside user trees for border areas such as Waldviertel and northern Bohemia.

Archival index hits hide exact dates from free accounts, but show the spouse, collection, region and a 25-year window, and in some collections (Vienna) the parish name and place of origin. Where the parish is shown, that is enough to open the matching parish book on Matricula Online and read the original scan; in others (the St. Pölten index) parish and parents are Premium-only.
