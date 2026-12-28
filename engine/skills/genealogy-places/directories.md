# Telephone and address directories

After searching a country below, follow the [shared directory workflow](#shared-directory-workflow).

## Czechia

- For recent subscriber listings, enter the name in *Co* and the town in *Kde*. Leave *Firma* unchecked for a residential search. [1188](https://www.1188.cz/)
- For dated editions, search the Czech Digital Library for *telefonní seznam* or *seznam telefonních účastníků* plus the town. The 1946 Šternberk directory opens online and links to individual pages. The 1950 and 1952 Prague editions have restricted access. Check the edition's access label before planning a lookup. [Czech Digital Library](https://ceskadigitalniknihovna.cz/) · [Šternberk 1946](https://ceskadigitalniknihovna.cz/uuid/uuid:079ad320-3f66-11e6-a5c5-005056827e51)

### Czech surname counts and offline research

2017 surname counts (`četnost-příjmení-obec.xls`, `četnost-příjmení-dnar.xls`). Import with `uv run --no-project --with xlrd python -I -X utf8 vendor/engine/cli.py surname import cz-mvcr --obec <obec.xls> --dnar <dnar.xls>`. [Archived MV ČR tables](https://web.archive.org/web/20180210214901/https://www.mvcr.cz/clanek/cetnost-jmen-a-prijmeni.aspx)

Run `cz residence --place Praha --tree` after sync. Look at uncorroborated events and distinguish searches from mentions. Try `cz coverage Brno --kind census`, then `cz succession --place Praha --district Josefov --from 1897 --to 1897` for a dated court lookup. Use `cz sources`, `property`, `emigration`, `explain` and `index match` for related leads. Confirm each candidate against the cited record.

## Austria

- For recent subscriber listings, use *Personensuche* with a name and town or postcode. [Herold Telefonbuch](https://www.herold.at/telefonbuch/)
- For Vienna, try *Lehmanns Wohnungsanzeiger*, the city's historical address directory, published from 1859 through 1942 with some early years missing. The City Archives' guide describes the series. Edition scans are in the Wienbibliothek viewer, which may require browser verification. For a dated telephone book, search the Austrian National Library catalog for *Telefonbuch* or *Fernsprechbuch* with the locality and year. [Vienna City Archives guide](https://www.geschichtewiki.wien.gv.at/Special:URIResolver/?curid=6380) · [Lehmann editions](https://www.digital.wienbibliothek.at/nav/classification/2609) · [Austrian National Library catalog](https://search.onb.ac.at/)

### Austrian offline research

Use `at residence --place Wien --tree` and `at index match edition.txt --lehmann 1912` with public-domain plain text. Separate pages and columns with blank lines. Verify each dash entry in the printed directory. Follow a last address with `at succession --place Wien`. Use sources, coverage, property, emigration and explain to check other holdings and references.

## Germany

- For recent subscriber listings, enter the name in *Wer/Was* and the town in *Wo*. [Das Telefonbuch](https://www.dastelefonbuch.de/)
- For dated editions, search the Deutsche Digitale Bibliothek for *Fernsprechbuch* with the town, postal district or year. The 1989 Potsdam district edition has browsable scans. Berlin's city library also has historical address directories from 1799 to 1970, with gaps. [Deutsche Digitale Bibliothek](https://www.deutsche-digitale-bibliothek.de/searchresults?query=Fernsprechbuch) · [Potsdam 1989](https://archive.org/details/fernsprechbuch-ddr-bezirk-potsdam-ausgabe-1989) · [Berlin address directories](https://digital.zlb.de/viewer/berliner-adressbuecher/)

## Italy

- For recent subscriber listings, select *Privati*. Enter the name in *Nome, Cognome* and check the town in *Località, indirizzo*, which can already contain a city. [PagineBianche](https://www.paginebianche.it/)
- For dated editions, search for *elenco ufficiale degli abbonati al telefono* or *elenco telefonico* with the town or province. The 1957/58 directory for Umbria and the province of Rieti opens in the Internet Archive reader. Check each edition's territory before searching it. [Italian national library catalog](https://opac.sbn.it/) · [Umbria and Rieti 1957/58](https://archive.org/details/elencoufficialed1957unse)

## France

- For recent subscriber listings, enter the name in *Qui* and select the commune or arrondissement from the *Où* suggestions before submitting. [PagesBlanches](https://www.pagesjaunes.fr/pagesblanches)
- For dated editions, search the BnF catalog for *Annuaire officiel des abonnés au téléphone* and the département. Choose an *alphabétique* or *Pages blanches* volume for residential entries. The Bouches-du-Rhône catalog record runs through 2018/19, but its residential volumes end with 2014/15. Check holdings and viewing arrangements for the exact edition before logging an entry. [BnF catalog](https://catalogue.bnf.fr/) · [Bouches-du-Rhône holdings](https://catalogue.bnf.fr/ark:/12148/cb344341908)

## Living relatives

Use these public search pages for one person at a time when the user asks. Check `engine page layers <site>` and follow the [browser access rules](../genealogy-core/trawl.md) for each site, including any page you follow from a result. An agent driving a browser needs a live allowance. Use only the rendered pages, without scripts, APIs, MCP data feeds or sign-in.

| Source | When to use it | What to check |
| --- | --- | --- |
| [Webmii](https://webmii.com/) (`webmii`) | Start here for mentions across websites. Search the full name in quotes and try the spelling without accents. | Wait for the results to load. Open the original page and check who it describes. Several links may repeat one source. |
| [Hlídač státu](https://www.hlidacstatu.cz/Osoby/Hledat) (`hlidacstatu`) | For Czech public roles and company ties, search *Osoby* by full name. | Check the exact surname, birth year when shown and dated role. Keep namesakes separate. A surname search also returns similar spellings. |
| [North Data](https://www.northdata.com/) (`northdata`) | When a company or town is known, use *Quick Search* with the full name and a comma before the town. | Even quoted searches can return unrelated surnames. Check the role and dates against the original register. A company seat does not establish residence. |

Keep leads in private research notes. Confirm identity against an independent record before linking a result to a person. A shared name or company cannot establish kinship. Keep living people's details and search links out of public output. Do not contact anyone without the user's approval.

Log a partial search, a page stuck loading or an unresolved match with `--outcome limited`. Record the site and how far you got. A miss says nothing about whether someone is alive.

## Shared directory workflow

- Search by name and known locality. A hit identifies a listing, and a miss tells you only what that search returned. Check another record for a matching address, occupation, or other identifying detail before linking the listing to a profile. For an unresolved match, use `log add --outcome limited` and note what still needs corroboration.
- For a verified match in a dated edition, cite the directory title, publisher or archive, locality, edition year, page and stable URL. Use `record apply` to cite the entry on a `residence` event when the listed address is corroborated as a residence for that period. Use the edition year or year range unless the entry gives a more precise date. An undated web listing, a shared surname, or a shared number does not establish a life date or a family relationship.
- Keep telephone numbers, living people's current street addresses, and links or scans that expose those details out of published tree data. Use `log add --outcome limited` when you reached only the catalog or access was blocked. Include a `coverage` item with the repository, locality, editions sought, access method, and the furthest stage you checked (`catalog`, `index`, or `register`). Use `access: "blocked"` if the site refused access.
