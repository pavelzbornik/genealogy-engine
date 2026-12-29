# Check both Python wheels

The checkout and the [standalone extraction](../engine/extract.py) both build
`genealogy-engine`. The optional Astro website needs a source tree and Node.js.
The wheels include only two files from `engine/web/`, the Czech and French
boundaries that [surname books](book-export.md) use to draw maps.

Run the [wheel check](../tests/check_wheels.py) at the repository root.
It builds from the Git index, so stage any changes you want to test first.

```sh
uv run --no-project --python 3.14 tests/check_wheels.py
```

The check builds both wheels in a temporary directory and compares their
contents with the tracked engine files. It installs each without dependencies
on Python 3.9 and 3.14. Outside both source trees, it checks metadata, both
version commands, Desk over loopback and skill sync in a fictional workspace.
It exports GEDCOM, an HTML fan chart and surname books with both maps.

## Adding a runtime file

List the file under `[tool.setuptools.package-data]` in
[pyproject.toml](../pyproject.toml) and in the `PYPROJECT_TOML` template in
[the extractor](../engine/extract.py). This keeps workspace settings private.
The [packaging test](../tests/test_engine_packaging.py) checks both lists
against the skill manifest, guides, Desk files, rules and adapter data.
