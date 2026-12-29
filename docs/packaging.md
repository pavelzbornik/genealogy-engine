# Check both Python wheels

The checkout and the [standalone extraction](../engine/extract.py) both build
`genealogy-engine`. The wheels include the CLI, Desk, skill guides, ontology,
coverage rules and regional adapter data. The optional Astro website needs a
source tree and Node.js. Both source trees include `engine/web/`. Neither
wheel installs the website.

Run the [wheel check](../tests/check_wheels.py) from the root of a clean Git
checkout with `uv`. It builds from the Git index, so stage any changes you
want to test first.

```sh
uv run --no-project --python 3.14 tests/check_wheels.py
```

The check exports the index to a temporary directory, runs
`export engine-package` there and builds each wheel. It compares packaged
data with the checkout and installs each wheel without dependencies in
separate Python 3.9 and 3.14 environments. Each run works outside both source
trees. It checks metadata and both version commands, requests the Desk files
over loopback, creates a fictional workspace, syncs all skills and verifies
the managed files and Claude pointers. It then exports a GEDCOM file and an
HTML fan chart. The temporary directory is removed when the check exits.

## Adding a runtime file

List the file under `[tool.setuptools.package-data]` in
[pyproject.toml](../pyproject.toml) and in the `PYPROJECT_TOML` template in
[the extractor](../engine/extract.py). The extractor writes its own build
configuration so a workspace's project settings stay private. The
[packaging test](../tests/test_engine_packaging.py) checks both lists
against the runtime directories during the regular Python gate.
