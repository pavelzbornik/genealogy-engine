# GEDCOM import fidelity: plan

Spec: `docs/superpowers/specs/2026-12-19-gedcom-source-media-fidelity-design.md` (approved at 16d0b97 for the fictional prototype, with the conservative version 1 defaults recorded in its "Decisions for version 1" section).

## Global constraints

- Write the failing test first, watch it fail, then make it pass. Commit after each task (Conventional Commits).
- Python 3.9, no new mandatory dependency. Pillow is optional and injected: `check_image(..., decoder=None)` picks Pillow when importable. The default gate runs without it; decode tests that need it use `pytest.importorskip("PIL")` and run under `uvx --from pytest --with pillow pytest`.
- No network anywhere. Tests install a socket guard that fails on any connection attempt.
- Synthetic data only, built in the test or in `tests/fixtures/gedcom/`.
- Gate: `uvx --from pytest pytest -q` (with `TMPDIR=~/.cache/<dir>` and `--basetemp` when /tmp runs out).

## Tasks

| # | Task | Files | Depends on | PR |
|---|---|---|---|---|
| 1 | Package reader: `open_package`, content sniffing, 50 MB input limit, archive rules, single tree, `Package` | `engine/core/gedcom_package.py`, `tests/test_gedcom_package.py` | none | A |
| 2 | `check_image` with injectable decoder, pixel caps, header sniffing | `engine/core/gedcom_package.py`, `tests/test_gedcom_package.py` | 1 | A |
| 3 | `account(package, profile)`: decoding, structure, version, line accounting, shared notes and sources counted, media links and path resolver, inventory roles, verdict, redacted view | `engine/core/gedcom_fidelity.py`, `tests/test_gedcom_fidelity.py` | 1, 2 | A |
| 4 | Importer mapping: volumes, cited records, evidence, notes, unsupported report, approved media to documents, privacy refusals, re-import cleanup, `extraction_state: "cited"` in audits, private-until-reviewed volumes | `engine/core/gedcom_fidelity.py`, small hooks in `engine/core/import_gedcom.py`, `tests/test_gedcom_import_fidelity.py` | 3, privacy branch (#176) | B |

PR A branches from `main`. PR B stacks on `fix/gedcom-publication-privacy` until #176 merges, then rebases onto `main`.

## Interfaces other work depends on

```python
open_package(path, tmp_dir, gedcom=None) -> Package
account(package, profile="publication") -> dict      # read-only, JSON-serialisable, "schema": 1
check_image(path, profile="publication", decoder=None) -> dict   # {"status", "format", "width", "height"}
resolve_path(package, value, base="root") -> dict     # {"outcome", "file"}; base "root" or "gedcom"
redact(report) -> dict
```

## Execution

Native, in this session (4 tasks, two PRs in sequence). Each PR gets a cross-family review through `cross-review` before it opens.
