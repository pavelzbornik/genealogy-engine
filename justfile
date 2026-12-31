# Quick checks while editing. The gate in AGENTS.md still decides what may be pushed. See docs/testing.md.

select := "uv run --no-project tests/select_tests.py"
release := "python3 -I -S tests/verify_release.py"

# List the recipes
default:
    @just --list

# Test what this branch changes. Add --explain to see the selection without running it, --base for another base
test-changed *args:
    @{{ select }} changed {{ args }}

# Test charts and their layouts
test-charts *args:
    @{{ select }} charts {{ args }}

# Test books, publication packages and shared-edition privacy
test-publishing *args:
    @{{ select }} publishing {{ args }}

# Run both website suites (needs npm ci in engine/web)
test-web *args:
    @{{ select }} web {{ args }}

# Run the repository gate
test-full *args:
    @{{ select }} full {{ args }}

# Record again which tests run each engine file (about 17 minutes)
record-test-map *args:
    @uv run --no-project --with pytest,coverage,weasyprint,pymupdf,pillow,duckdb,pyarrow tests/select_tests.py record {{ args }}

# Verify a clean commit against the release matrix (see docs/release-verification.md)
verify-release *args:
    @{{ release }} {{ args }}

# Verify a clean commit against the release matrix (same as verify-release)
test-release *args:
    @{{ release }} {{ args }}
