# Aosta conscription inventory

Extend the offline Italian military reports to cover the seven mandamenti in the [AS Torino inventory](https://archiviodistatotorino.beniculturali.it/inventari/?id=509020). The class is the year of birth. Page 1 gives the communes and office transfers. Pages 2–10 describe the units. Keep all overlapping entries and give the original descriptions. An inventory entry cannot establish identity or service.

Keep the Ivrea service index independent. Leave downloads, archive requests, family edits and changes to other countries outside this work.

## Done when

- All 249 numbers match the inventory by page, class range and description. Each of the seven districts resolves from a listed commune.
- A tree-free class search agrees with sources and coverage. Unknown places, unlisted decisions and classes outside 1792–1904 carry no inferred units. The office changes to Ivrea in 1905 and Torino in 1918.
- The read-only queue includes earlier classes, marks estimates and offers the separate Ivrea lookup only for 1846–1926. Tests cover both series in an overlapping class.

## Build

1. Transcribe the inventory in `engine/adapters/it/aosta.py` and compare every row against the finding aid. Depends on the public inventory.
2. Connect `europe.py`, `europe_cli.py` and `europe_tree.py`. Exercise all three reports in `tests/test_europe.py` with synthetic people and without a tree. Depends on 1.
3. Update the Italian skill and Central European guide. Verify the wheel and run the repository gate. Depends on 2.
