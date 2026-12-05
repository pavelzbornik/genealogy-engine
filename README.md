# genealogy-engine

Canonical Git-friendly genealogy data engine with:
- **Sharded JSON/JSONL canonical data model** (`persons`, `relationships`, `events`, `records`, `volumes`, `places`, `addresses`, `research`, `log`) safe for concurrent edits and Git history.
- **Incremental SQLite + FTS5 projection** (`pracovni/engine.sqlite`) with zero external Python runtime dependencies (Python 3.9–3.14).
  Person summaries use accepted events for life milestones. Disputed events keep their status and date in the profile's event details.
- **Declarative 3-layer ontological reasoner** (`engine/ontology/core.json` + regional adapter rules) with CSP lifespan interval propagation, biological/role validation, and `exceptions.json`.
- **Dual-mode Astro web (`engine/web/`)** backed by built-in `node:sqlite` (`Node >= 22.12`):
  - **SSR mode (`npm run build:ssr`)** for instant local preview (< 1 s sync after edits).
  - **Static SSG mode (`npm run build:static`)** with Pagefind search and Netlify Edge gate support.
  - Multi-locale i18n (`cs`, `fr`, `en`) + French Republican calendar (1792–1805).
- **Pluggable regional adapters (`engine/adapters/{cz,fr,it}/`)**:
  - Czech archives ontology & tools.
  - French adapters: IIIF Presentation 2.0/3.0 downloader (*Archives départementales*), browser-side downloads from Arkothèque viewers (AD38 Isère), *tables décennales* & 5-year census windows, *FranceArchives* / *Mémoire des hommes* + military conscription classes, *mairie* civil registry letter generator (*Code du patrimoine* art. L213-2), and safe offline Geneanet GEDCOM diff (zero scraping).
  - Italian adapters: series and year coverage from the *Portale Archivi Nazionali* catalog (`it holdings`), Antenati IIIF manifests copied from the browser (`it iiif`), cached search of PDF finding aids (`it inventory`), and birth windows with Italian and Latin given-name search forms (`it window`).

## Quick start

```bash
# Scaffold a new family content repository (fr / cs / en) — automatically installs matching agent skills
python -I -X utf8 -m engine init ./my-family-tree --id famille-dupont --name "Famille Dupont" --locale fr --root-name "Jean Dupont" --root-sex M --root-birth-year 1890

# Sync or refresh portable agent skills (.agents/skills/ + .claude/skills/) according to project.json -> adapters
python -I -X utf8 -m engine --root ./my-family-tree skills sync

# Sync canonical files to local SQLite
python -I -X utf8 -m engine --root ./my-family-tree sync

# Run ontological reasoner & link audit
python -I -X utf8 -m engine --root ./my-family-tree check --main-only
python -I -X utf8 -m engine --root ./my-family-tree audit --section links

# Export GEDCOM 5.5.1 (with living-person redaction)
python -I -X utf8 -m engine --root ./my-family-tree export gedcom -o tree.ged
```

The SQLite `birth_date`, `death_date`, and corresponding place fields come from birth and death events. The `birth_year` and `death_year` fields prefer a year recorded for the vital event and can fall back to a baptism or burial year for chronology. Both GEDCOM exports keep baptisms (`CHR`) and burials (`BURI`) as separate events when privacy settings permit. Run `sync` to refresh an existing SQLite database after upgrading the engine.

## Archive research skills

Each country guide links to archive websites and explains how to locate a register, verify an index entry, and cite the source in a family workspace.

- `cz` for regional parish registers and the Prague City Archives. [Czech guide](engine/skills/archives-cz/SKILL.md)
- `at` for Austrian parish books on Matricula, civil registration, and military archives. [Austrian guide](engine/skills/archives-at/SKILL.md)
- `de` for civil registers, Archion, and Matricula. [German guide](engine/skills/archives-de/SKILL.md)
- `it` for Antenati, municipal and parish records, conscription lists, and the Trentino birth index. [Italian guide](engine/skills/archives-it/SKILL.md)
- `fr` for departmental archives, civil registration, and ten-year indexes. [French guide](engine/skills/archives-fr/SKILL.md)

Add the country codes your family needs to the existing `adapters` list in the family workspace's `project.json`. From the engine checkout, run:

```bash
python -m engine --root ./my-family-tree skills sync
```

The full guides appear under `.agents/skills/` with pointers under `.claude/skills/`. Austria and Germany use these guides with the shared engine workflow. Archive-specific automated tools are available for the sources listed under the Czech, French and Italian adapters above.
