# Savoie and Rhône catalogue evidence

The offline snapshot of 15 December 2026 uses the [AD73 census form](https://archives.savoie.fr/search/form/262dc5f5-3872-4313-bb85-edc4281ebb1b) and [AD69 census form](https://archives.rhone.fr/search/form/e47668b4-15f2-4292-9287-9741bdf15f04). The first column of [ad69-73.tsv](ad69-73.tsv) identifies the archive. The second keeps the form's exact geographic label, including historical names. The snapshot contains 331 Savoie labels and 288 Rhône names after combining the two spellings of Vaise. A form entry supplies a search link. It says nothing about which years survive.

## Reading the results

- The engine reports a year as online when the commune search shows images of a nominative list. A summary alone is insufficient. We checked the scans listed for Hauteluce, Beaufort, Chambéry and Haute-Rivoire. A year need only have one surviving section.
- The [Savoie guide](https://archives.savoie.fr/page/les-recensements-de-population-1866-1975-) dates French lists from 1876 with a Chambéry exception in 1866. It restricts 1954 to 1975 lists to the reading room. The engine only marks those years offline for confirmed local entries. Check the guide for earlier Sardinian collections.
- The [Rhône inventory after 1936](https://archives.rhone.fr/document/aide-a-la-recherche-recensement) marks surviving years by commune. We kept each affirmative column for matching names. A blank cell never proves loss. The Rhône form explains the SOCFACE name index and the separate scan search. Consult Isère for communes transferred from there in 1967.
- The last column records years listed without verified scan access. They remain in `unknown`, including Haute-Rivoire in 1851 and Hauteluce in 1946. A dash in the file means we have no entry for that field.

## Registration offices and original records

The third column transcribes 85 unambiguous single offices from the 1790 to 1969 column of the [Rhône office directory](https://archives.rhone.fr/document/nouvelle-version-liste-des-bureaux-de-l-enregistrement). For boundary changes and later periods consult the dated rows in that directory. The [Saint-Laurent-de-Chamousset table](https://archives.rhone.fr/ark:/28729/lr3840zb76cx) covers May 1849 to September 1857. The [Beaufort table](https://archives.savoie.fr/ark:/77293/ql9hsr3b56md) covers October 1872 to December 1884. Its office name identifies the volume. Confirm the historical jurisdiction separately for Hauteluce. For a boundary year check the month before ruling out a neighbouring volume.

For each update compare the form labels, the dated results and the access notes. Record only years supported by the catalogue. Keep a direct ARK for individual volumes and a departmental source for general guidance. Run `uvx --from pytest pytest -q tests/test_fr_research.py` and check a wheel outside the source tree.
