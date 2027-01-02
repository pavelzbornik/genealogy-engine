# Engine command reference

See [CLI contracts](cli-contracts.md) for notation, refusals and how to update this table.

Put global options before the command. `--db str` `--root str="."` `--version`

| Command | Arguments and defaults | Output and exit codes |
| --- | --- | --- |
| `access block` | `<target>` `<reason>` | 3 stopped, 1 invalid host |
| `access check-env` | `<path>?` | 0 ok, 2 missing explicit file or invalid slots |
| `access done` | `<ticket>` `--used int` | 0 silent, 1 invalid used count, 2 invalid ticket |
| `access next` | `<ticket>` | 0 item number, 2 invalid or spent ticket, 3 stopped |
| `access status` | `<source>?` `--json` | 0 --json [source, policy, queue, uses, stopped], 1 unknown source |
| `access take` | `<source>` `!--count int` `--json` `--owner str` `--ticket str` `--use str` `--wait float=0.0` | 0 --json go ticket with expiry and gaps, 2 wait ticket with position and estimate, 1 invalid, 3 stopped |
| `at coverage` | `<place>` `--district str` `--from int` `--kind str` `--to int` | 0 JSON place, canonical, sources[], gaps[]. 1 invalid period |
| `at emigration` | `--destination str` `--district str` `--from int` `--place str` `--port str` `--surname str` `--to int` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `at explain` | `<text>` | 0 JSON original, terms[] |
| `at index match` | `<path>` `--lehmann int` `--limit int=100` `--person str…=[]` `--surname str` | 0 JSON records[] with candidates[], truncated, path. 1 bad data or limit |
| `at index search` | `<path>` `--lehmann int` `--limit int=100` `--surname str` | 0 JSON records[], truncated, path. 1 invalid file or limit |
| `at property` | `!--place str` `--district str` `--from int` `--owner str` `--parcel str` `--surname str` `--to int` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `at residence` | `!--place str` `--district str` `--from int` `--household str` `--to int` `--tree` | 0 JSON place, canonical, sources[], gaps[]. 1 invalid period |
| `at sources` | `--district str` `--from int` `--kind str` `--place str` `--to int` | 0 JSON place, canonical, sources[], gaps[]. 1 invalid period |
| `at succession` | `!--place str` `--district str` `--from int` `--person str` `--surname str` `--to int` `--transcription str` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `audit` | `--accepted` `--json` `--main-only` `--no-sync` `--section str…{all,consistency,content,duplicates,extraction,godparents,graph,links,media,references,research}` `--strict` | 0 --json summary and findings, 1 errors or strict warnings, 2 database error |
| `backfill` | `--apply` `--kind str…` `--limit int` `--no-reasoner` | 0 JSON dry_run, ready_count, queued_count, applied_count, rolled_back_reasoner |
| `backfill-ages` | `--apply` `--kind str…{burial,death,marriage}` | 0 JSON dry_run, counts, filled, skipped, optional sync or sync_error |
| `backfill-page-text` | `!--summary-prefix str` `--apply` `--review str` | 0 JSON dry_run, counts, converted, skipped, optional sync or sync_error, 2 invalid |
| `batch` | `<manifest>` `--allow-soft` `--dry-run` | 0 success or 2 failed step, JSON ok dry_run steps message. 2 for invalid input. |
| `book migrate` | `<plan>` `--dry-run` | 0 JSON stories, project, dry_run and sync on write. 2 invalid plan |
| `brake` | `<brake_args>...=[]` | 0 status, book or unblock text, curl output and status, 1 invalid arguments, 2 unknown verb or budget, 3 stopped |
| `browser setup` |  | 0 text, 1 installation failed, 2 disabled or invalid |
| `browser status` |  | 0 JSON backend, reachable, tabs, 1 unreachable, 2 disabled or invalid |
| `case archive` | `<id>` `--dry-run` | 0 JSON id action file blockers dry_run. 2 on refusal. |
| `case candidate` | `<id>` `<candidate_id>` `--label str` `--reason str` `--status str{confirmed,excluded,open}` | 0 JSON id label status records. 2 on refusal. |
| `case detach` | `<id>` `<target>` `<record_id>` `--dry-run` `--occurrence int` | 0 JSON id action file blockers dry_run target record_id. 2 on refusal. |
| `case done` | `<id>` `<task_id>` `--outcome str` | 0 JSON id done outcome. 2 on refusal. |
| `case list` |  | 0 JSON cases. 2 on refusal. |
| `case new` | `<id>` `!--subject str` `--notes str=""` | 0 JSON id subject anchors candidates tasks. 2 on refusal. |
| `case overlap` | `<id>` | 0 JSON id subject candidates. 2 on refusal. |
| `case record` | `<id>` `<target>` `<record_id>` `--house str…=[]` `--people str` `--summary str=""` | 0 JSON record_id summary houses people. 2 on refusal. |
| `case remove` | `<id>` `--dry-run` | 0 JSON id action file blockers dry_run. 2 on refusal. |
| `case remove-candidate` | `<id>` `<candidate_id>` `--dry-run` | 0 JSON id action candidate_id blockers dry_run. 2 on refusal. |
| `case remove-task` | `<id>` `<task_id>` `--dry-run` | 0 JSON id action file blockers dry_run task_id. 2 on refusal. |
| `case reopen` | `<id>` `--dry-run` | 0 JSON id action file blockers dry_run. 2 on refusal. |
| `case reopen-task` | `<id>` `<task_id>` `--dry-run` | 0 JSON id action file blockers dry_run task_id. 2 on refusal. |
| `case show` | `<id>` | 0 JSON id subject anchors candidates tasks. 2 on refusal. |
| `case status` | `<id>` | 0 JSON id candidates current_layer next_tasks done_tasks total_tasks. 2 on refusal. |
| `case task` | `<id>` `<candidate_id>` `!--desc str` `!--layer int{1,2,3}` | 0 JSON id layer candidate_id description done. 2 on refusal. |
| `case update` | `<id>` `<patch>` `--dry-run` | 0 JSON id action file blockers dry_run. 2 on refusal. |
| `case update-record` | `<id>` `<target>` `<record_id>` `<patch>` `--dry-run` `--occurrence int` | 0 JSON id action file blockers dry_run target record_id. 2 on refusal. |
| `case update-task` | `<id>` `<task_id>` `<patch>` `--dry-run` | 0 JSON id action file blockers dry_run task_id. 2 on refusal. |
| `check` | `--audit` `--fix-event-copies` `--json` `--main-only` `--staged` | 0 --json hard, soft, info and counts, optional audit or fixed_event_copies. With --staged, ok, errors, checked_files, elapsed_s. 1 findings, 2 staged check failed |
| `connections between` | `<PERSON_A>` `<PERSON_B>` `--evidence str=unset` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `connections branch` | `<LINEAGE>` `<BRANCH>` `--evidence str=unset` `--expand str…=unset` `--frequent-only sets true (default unset)` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `connections compare` | `<PERSON>` `!--candidate str…` `--evidence str=unset` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` `--role str{father,identity,mother}=unset` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `connections explain` | `<PERSON_A>` `<PERSON_B>` `--evidence str=unset` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `connections gaps` | `--evidence str=unset` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` `--person str=unset` `--record str=unset` `at most one of --person, --record` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `connections house` | `<ADDRESS>` `--evidence str=unset` `--from-year int=unset` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` `--to-year int=unset` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `connections organization` | `<ORGANIZATION>` `--evidence str=unset` `--from-year int=unset` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` `--to-year int=unset` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `connections person` | `<PERSON>` `--evidence str=unset` `--expand str…=unset` `--frequent-only sets true (default unset)` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `connections place` | `<PLACE>` `--evidence str=unset` `--from-year int=unset` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` `--to-year int=unset` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `connections record` | `<RECORD>` `--evidence str=unset` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `connections scan` | `--evidence str=unset` `--expand str…=unset` `--frequent-only sets true (default unset)` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `connections witness` | `<PERSON>` `--evidence str=unset` `--json` `--limit int=unset` `--no-sync` `--offset int=unset` | 0 --json schema_version 1, mode, status, scope, groups, frequent, page, warnings. 2 invalid or unavailable |
| `consistency export` | `<out>` `--persons str{all,kekule}="kekule"` | 0 JSON out, records plus JSONL with record_id and participants. 2 I/O or database error |
| `consistency import` | `<input>` `--dry-run` | 0 JSON dry_run, participants_filled, values_written, refused. 2 unreadable or malformed file |
| `coverage` | `<operation>?{rozdil}` `<snapshot>?` `--by str{archive}` `--diff str` `--json` `--krok/--step int{1,2,3,4,5}` `--limit/-n int` `--markdown/--md` `--obec/--place str…` `--out str` `--prijmeni/--surname str` `--snapshots str` | 0 JSON summary, snapshots, queue_total, queue. --json returns the full queue or, with --by, archives. Diff gives nove_zapisy, nove_fs, splnene_kroky, souhrn_pred, souhrn_po. 2 invalid options |
| `cz coverage` | `<place>` `--district str` `--from int` `--kind str` `--to int` | 0 JSON place, canonical, sources[], gaps[]. 1 invalid period |
| `cz emigration` | `--destination str` `--district str` `--from int` `--place str` `--port str` `--surname str` `--to int` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `cz explain` | `<text>` | 0 JSON original, terms[] |
| `cz index match` | `<path>` `--limit int=100` `--person str…=[]` `--surname str` | 0 JSON records[] with candidates[], truncated, path. 1 bad data or limit |
| `cz index search` | `<path>` `--limit int=100` `--surname str` | 0 JSON records[], truncated, path. 1 invalid file or limit |
| `cz property` | `!--place str` `--district str` `--from int` `--owner str` `--parcel str` `--surname str` `--to int` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `cz residence` | `!--place str` `--district str` `--from int` `--household str` `--to int` `--tree` | 0 JSON place, canonical, sources[], gaps[]. 1 invalid period |
| `cz sources` | `--district str` `--from int` `--kind str` `--place str` `--to int` | 0 JSON place, canonical, sources[], gaps[]. 1 invalid period |
| `cz succession` | `!--place str` `--district str` `--from int` `--person str` `--surname str` `--to int` `--transcription str` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `date` | `<text>` | 0 JSON iso, year, month, day, precision, orig_text, orig_calendar. Unknown words warn on stderr |
| `deploy netlify` | `--draft` `--message str` | 0 text, 1 deploy error or delegated exit code |
| `desk assess` | `<payload>` | 0 JSON revision, tasks, can_undo, 2 invalid or stale |
| `desk claim` | `<payload>` | 0 JSON revision, tasks, can_undo, claimed (task or null), 2 invalid |
| `desk correct` | `<payload>` | 0 JSON revision, tasks, can_undo, 2 invalid or stale |
| `desk release` | `<payload>` | 0 JSON revision, tasks, can_undo, 2 invalid or stale |
| `desk result` | `<payload>` | 0 JSON revision, tasks, can_undo, 2 invalid or stale |
| `desk serve` | `--port int=0` | 0 loopback URL, 2 unavailable |
| `desk state` |  | 0 JSON revision, tasks, history, can_undo, 2 unavailable |
| `desk withdraw` | `<payload>` | 0 JSON revision, tasks, can_undo, 2 invalid or stale |
| `downloads ingest` | `<dest>` `--all-files` `--count int` `--dir str` `--dry-run` `--move` `--overwrite` `--pattern str` `--prefix str` `--since float` | 0 JSON mode, dry_run, count, ingested, 2 invalid plan |
| `downloads list` | `--all-files` `--dir str` `--json` `--limit/-n int=20` `--pattern str` `--since float` | 0 --json [path, name, size, mtime, mtime_iso, ext], 2 missing directory |
| `event merge` | `<keep_event_id>` `<drop_event_id>` `--allow-soft` `--dry-run` `--reason str` | 0 JSON id merged added_participants warnings, also event dry_run for previews. 2 on refusal. |
| `event remove` | `<id>` `!--reason str` `--allow-soft` `--dry-run` | 0 JSON id action files person_ids record_ids. 2 on refusal. |
| `event show` | `<id>` `--json` | 0 JSON id kind status participants evidence. 2 on refusal. |
| `event supersede` | `<id>` `!--reason str` `--allow-soft` `--dry-run` | 0 JSON id action files status person_ids record_ids. 2 on refusal. |
| `event update` | `<id>` `<entry>` `--allow-soft` `--dry-run` | 0 JSON id changed file dry_run. 2 on refusal. |
| `exception list` |  | 0 JSON [id rule_id entity_ids]. 2 on refusal. |
| `exception remove` | `<id>` `!--reason str` `--allow-soft` `--dry-run` | 0 JSON id rule_id removed files dry_run. 2 on refusal. |
| `exception show` | `<id>` | 0 JSON id rule_id entity_ids. 2 on refusal. |
| `exception update` | `<id>` `<patch>` `--dry-run` | 0 JSON id rule_id changed files dry_run. 2 on refusal. |
| `export book` | `!--out/-o str` `--basemap` `--cover str{include,omit,only}="include"` `--duplex` `--edition str{general,personal}="general"` `--editorial str` `--html-out str` `--no-sync` `--profile str{mobile,print}="print"` `--rendition str{proof,shared}="proof"` `--scope str{branch,family,lineage,surname}="family"` `--target str` `--theme str="heirloom"` | 0 JSON scope, persons, chapters, html_path, pdf_path, privacy. 2 blocked JSON or invalid options |
| `export chart bowtie` | `<person>` `!--out/-o str` `--continue` `--descendants int` `--generations int` `--layout str{a0,a1,a2,a3,page,poster,spread}="poster"` `--locale str{cs,en,fr}` `--name-living` `--no-link-panel sets false (default true)` `--no-sync` `--preview` `--scope str{ancestors,descendants}` `--shared` `--theme str="heirloom"` `--variant str` `--with str` | 0 JSON report_version 1, kind, layout, path, print, warnings. 2 unsupported report or error, no file |
| `export chart branch-tree` | `<lineage>` `!--out/-o str` `--continue` `--descendants int` `--generations int` `--layout str{a0,a1,a2,a3,page,poster,spread}="poster"` `--locale str{cs,en,fr}` `--name-living` `--no-link-panel sets false (default true)` `--no-sync` `--preview` `--scope str{ancestors,descendants}` `--shared` `--theme str="heirloom"` `--variant str` `--with str` | 0 JSON report_version 1, kind, layout, path, print, warnings. 2 unsupported report or error, no file |
| `export chart couple` | `<person>` `!--out/-o str` `--continue` `--descendants int` `--generations int` `--layout str{a0,a1,a2,a3,page,poster,spread}="poster"` `--locale str{cs,en,fr}` `--name-living` `--no-link-panel sets false (default true)` `--no-sync` `--preview` `--scope str{ancestors,descendants}` `--shared` `--theme str="heirloom"` `--variant str` `--with str` | 0 JSON report_version 1, kind, layout, path, print, warnings. 2 unsupported report or error, no file |
| `export chart descendant-fan` | `<person>` `!--out/-o str` `--continue` `--descendants int` `--generations int` `--layout str{a0,a1,a2,a3,page,poster,spread}="poster"` `--locale str{cs,en,fr}` `--name-living` `--no-link-panel sets false (default true)` `--no-sync` `--preview` `--scope str{ancestors,descendants}` `--shared` `--theme str="heirloom"` `--variant str` `--with str` | 0 JSON report_version 1, kind, layout, path, print, warnings. 2 unsupported report or error, no file |
| `export chart descendants` | `<person>` `!--out/-o str` `--continue` `--descendants int` `--generations int` `--layout str{a0,a1,a2,a3,page,poster,spread}="poster"` `--locale str{cs,en,fr}` `--name-living` `--no-link-panel sets false (default true)` `--no-sync` `--preview` `--scope str{ancestors,descendants}` `--shared` `--theme str="heirloom"` `--variant str` `--with str` | 0 JSON report_version 1, kind, layout, path, print, warnings. 2 unsupported report or error, no file |
| `export chart family-bowtie` | `<person>` `!--out/-o str` `--continue` `--descendants int` `--generations int` `--layout str{a0,a1,a2,a3,page,poster,spread}="poster"` `--locale str{cs,en,fr}` `--name-living` `--no-link-panel sets false (default true)` `--no-sync` `--preview` `--scope str{ancestors,descendants}` `--shared` `--theme str="heirloom"` `--variant str` `--with str` | 0 JSON report_version 1, kind, layout, path, print, warnings. 2 unsupported report or error, no file |
| `export chart fan` | `<person>` `!--out/-o str` `--continue` `--descendants int` `--generations int` `--layout str{a0,a1,a2,a3,page,poster,spread}="poster"` `--locale str{cs,en,fr}` `--name-living` `--no-link-panel sets false (default true)` `--no-sync` `--preview` `--scope str{ancestors,descendants}` `--shared` `--theme str="heirloom"` `--variant str` `--with str` | 0 JSON report_version 1, kind, layout, path, print, warnings. 2 unsupported report or error, no file |
| `export chart hourglass` | `<person>` `!--out/-o str` `--continue` `--descendants int` `--generations int` `--layout str{a0,a1,a2,a3,page,poster,spread}="poster"` `--locale str{cs,en,fr}` `--name-living` `--no-link-panel sets false (default true)` `--no-sync` `--preview` `--scope str{ancestors,descendants}` `--shared` `--theme str="heirloom"` `--variant str` `--with str` | 0 JSON report_version 1, kind, layout, path, print, warnings. 2 unsupported report or error, no file |
| `export chart lifelines` | `<person>` `!--out/-o str` `--continue` `--descendants int` `--generations int` `--layout str{a0,a1,a2,a3,page,poster,spread}="poster"` `--locale str{cs,en,fr}` `--name-living` `--no-link-panel sets false (default true)` `--no-sync` `--preview` `--scope str{ancestors,descendants}` `--shared` `--theme str="heirloom"` `--variant str` `--with str` | 0 JSON report_version 1, kind, layout, path, print, warnings. 2 unsupported report or error, no file |
| `export chart pedigree` | `<person>` `!--out/-o str` `--continue` `--descendants int` `--generations int` `--layout str{a0,a1,a2,a3,page,poster,spread}="poster"` `--locale str{cs,en,fr}` `--name-living` `--no-link-panel sets false (default true)` `--no-sync` `--preview` `--scope str{ancestors,descendants}` `--shared` `--theme str="heirloom"` `--variant str` `--with str` | 0 JSON report_version 1, kind, layout, path, print, warnings. 2 unsupported report or error, no file |
| `export engine-package` | `<target_dir>` `--overwrite` | 0 JSON target_dir, copied_engine_files, copied_test_files, privacy_leaks. 2 target exists without --overwrite |
| `export gedcom` | `--all` `--bundle str{dir,zip}` `--findings str` `--full-res` `--house-in-place` `--mark-reviewed str` `--no-redact` `--out/-o str` `--overwrite` `--profile str{full,private,web}` `--root str` | 0 GEDCOM or file message. 2 blocked JSON clearance, summary, people, next on stderr (stdout with --out) |
| `extraction eval` | `--json` `--list` | 0 --json verified_records and checks, --list [id, kind, verified]. 2 no verified records |
| `fr arko collect` | `<downloads_json>` `<dest>` `!--prefix str` `!--views str` `--status str` `--ticket str` | 0 JSON copied[], missing[], optional size_mismatch[]. 1 incomplete, 2 invalid |
| `fr arko fetch` | `<viewer_url>` `!--dest str` `!--ticket str` `!--views str` `--click-gate` `--delay float=6.0` `--load-check` | 0 JSON copied[], missing[]. 1 incomplete, 2 invalid, 3 stopped, 4 gate |
| `fr arko js` | `<viewer_url>` `!--prefix str` `!--views str` `--delay float=6.0` `--ticket str` | 0 JavaScript. 2 invalid or waiting, 3 stopped |
| `fr arko status-js` |  | 0 JavaScript |
| `fr arko stop` | `<viewer_url>` `<reason>?="block page in the browser"` | 3 stopped, no JSON |
| `fr cgd` | `<kind>{bap,dec,mar,sep}` `!--from int` `!--to int` `--commune str…` `--given str=""` `--husband str=""` `--husband-given str=""` `--json` `--mother str=""` `--surname str=""` `--wife str=""` `--wife-given str=""` | 0 text or --json ok, exit_code, results[], warnings[]. 1 request failed, 2 invalid, 3 refused |
| `fr classe` | `--age int` `--born int` `--country str{fr,it}` `--on str` `--place str` | 0 JSON country, birth_years[], classes[]. 2 invalid inputs |
| `fr coverage` | `<place>` `--dept str` `--from int` `--kind str{census}="census"` `--to int` | 0 JSON place, online[], offline[], unknown[]. 1 invalid period |
| `fr emigration` | `!--surname str` `--dept str` `--destination str` `--from int` `--port str` `--to int` `--variant str…=[]` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `fr explain` | `<text>` | 0 JSON original, terms[] |
| `fr fsfilm collect` | `<downloads>` `<dest>` `--film str` `--frames str` `--ticket str` | 0 JSON copied[], missing[], truncated[]. 1 incomplete or empty, 2 invalid |
| `fr fsfilm list-js` | `<dgs>` `!--frames str` | 0 JavaScript. 2 invalid, 3 stopped |
| `fr fsfilm stop` | `<reason>?="refusal in the browser"` | 3 stopped, no JSON |
| `fr geneabank refresh` | `--file str` | 0 JSON row_count, departments, associations. 1 bad data, 3 refused |
| `fr geneabank search` | `--association str` `--country str` `--dept str` `--from int` `--limit int=50` `--place str` `--to int` `--type str` `--year int` | 0 JSON results[], total, truncated, limit. 1 missing cache or bad query |
| `fr geneabank status` |  | 0 JSON exists, row_count, fetched_at, db_path. 1 bad cache |
| `fr geneanet-diff` | `<gedcom_path>` `--json` `--surname str` `--tolerance int=2` | 0 Markdown or --json gedcom_individuals, matched_count, new_candidates[] |
| `fr geocode` | `--dry-run` | 0 JSON dry_run, updated[], failed[], counts |
| `fr iiif` | `<manifest_url>` `--delay float=3.0` `--end int` `--out str` `--start int=1` `--volume-id str` | 0 JSON title, api_version, canvas_count, optional volume_entry and downloaded[]. 1 I/O failure or invalid image, 2 timeout, 3 stopped |
| `fr insee clear` | `--confirm` | 0 JSON cleared. 1 missing confirmation or invalid cache |
| `fr insee import` | `<files>+` `--period str` `--replace` | 0 JSON count, files[], skipped. 1 invalid data |
| `fr insee match` | `!--tree sets true` | 0 JSON array of people with candidates[]. 1 missing index or tree |
| `fr insee search` | `<surname>` `--birth int` | 0 JSON array of deaths. 1 missing index |
| `fr insee status` |  | 0 JSON exists and, if present, count, files[], skipped. 1 invalid cache |
| `fr ligeo record` | `<target>` `--host str` `--naan str` | 0 JSON host, ark, naan, title, cote, dates. 1 request failed, 2 invalid, 4 blocked |
| `fr ligeo search` | `<portal>` `<query>` `--fetch` | 0 JSON host, url, plus bytes and text on fetch. 1 request failed, 2 invalid, 4 blocked |
| `fr ligeo views` | `<target>` `--end int` `--group int=0` `--host str` `--kind str="cadastre"` `--out str` `--prefix str="vue"` `--start int=0` `--volume-id str` | 0 JSON host, ark, views[] or downloaded[], optional volume_entry. 1 request failed, 2 invalid, 4 blocked |
| `fr mairie` | `!--commune str` `!--date str` `!--name str` `--departement str=""` `--email str=""` `--json` `--kind str{birth,death,marriage}="birth"` `--parents str=""` `--requester str=""` `--spouse str=""` | 0 letter or --json subject, body, access, parsed_date |
| `fr mdh fetch` | `<bases>*=[]` `--cache str` | 0 JSON array of key, title, downloaded, folder. 1 fetch failed, 2 unknown base |
| `fr mdh list` | `--cache str` | 0 tab-separated base, cache state, file count, title |
| `fr mdh search` | `--base str…` `--born-from int` `--born-to int` `--cache str` `--json` `--place str=""` `--surname str…` | 0 TSV and coverage or --json searched[], hits[], coverage[]. 2 missing cache or bad query |
| `fr military` | `<surname>` `<birth_year>:int` `--dept str` `--given str=""` | 0 JSON classe, birth_year, notes[], search URLs |
| `fr property` | `!--place str` `--dept str` `--from int` `--owner str` `--parcel str` `--to int` `--variant str…=[]` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `fr sources` | `--dept str` `--from int` `--holder str` `--images str` `--indexed str` `--kind str` `--place str` `--to int` | 0 JSON array of sources. 1 invalid period |
| `fr succession` | `!--place str` `!--surname str` `--dept str` `--from int` `--person str` `--to int` `--transcription str` `--variant str…=[]` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `fr td` | `<year_min>:int` `<year_max>:int?` | 0 JSON tables_decennales[], census_years[] |
| `fs-local` | `--duplicates-only` | 0 JSON count and duplicates, --duplicates-only [fs_id, person_ids, count] |
| `hook check` | `--all` `--json` | 0 --json ok, errors, checked_files, elapsed_s, 1 findings, 2 refused |
| `hook install` | `--force` `--subfolder` | 0 JSON hook, command, installed, guards, 2 refused |
| `hook uninstall` |  | 0 JSON hook, removed, 2 refused |
| `ideas` | `--json` | 0 --json categories of suggestions |
| `import gedcom` | `<gedcom_path>` `--approve-media str…=[]` `--confidence str{fam,mh,prob}="mh"` `--merge` `--no-auto-lineages` `--root-person str` | 0 JSON workspace, root_person_id, counts, privacy_warnings, reasoner, fidelity. 2 missing or invalid input or uninitialized workspace |
| `init` | `<target_dir>` `!--id str` `!--name str` `--locale str{cs,en,fr}="fr"` `--overwrite` `--root-birth-year int` `--root-name str="Probant"` `--root-sex str{F,M,U}="U"` | 0 JSON root, project_id, locale, root_person_id, adapters, skills, merge_drivers, sync. 2 already initialized |
| `invites add` | `<name>` | 0 text, 1 invalid invite data |
| `invites list` |  | 0 text, 1 invalid invite data |
| `invites rename` | `<id>` `<name>` | 0 text, 1 invalid invite data |
| `invites renew` | `<id>` | 0 text, 1 invalid invite data |
| `invites revoke` | `<id>` | 0 text, 1 invalid invite data |
| `it coverage` | `<place>` `--district str` `--from int` `--kind str` `--to int` | 0 JSON place, canonical, sources[], gaps[]. 1 invalid period |
| `it emigration` | `--destination str` `--district str` `--from int` `--place str` `--port str` `--surname str` `--to int` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `it explain` | `<text>` | 0 JSON original, terms[] |
| `it holdings` | `<place>` `--depth int=2` `--json` `--match str` `--max-nodes int=60` | 0 text or --json matches[], fonds[], coverage[], truncated |
| `it iiif` | `<manifest_url>` `--archive str="Portale Antenati"` `--delay float=3.0` `--end int` `--out str` `--start int=1` `--volume-id str` | 0 JSON title, api_version, canvas_count, optional volume_entry and downloaded[]. 1 I/O failure or invalid image, 2 timeout, 3 stopped |
| `it index match` | `<path>` `--limit int=100` `--person str…=[]` `--surname str` | 0 JSON records[] with candidates[], truncated, path. 1 bad data or limit |
| `it index search` | `<path>` `--limit int=100` `--surname str` | 0 JSON records[], truncated, path. 1 invalid file or limit |
| `it inventory` | `<source>` `<terms>+` `--context int=1` `--json` | 0 text or --json source, file, hits[]. 1 I/O failure, 2 timeout |
| `it military` | `--class int` `--district str` `--from int` `--place str` `--to int` | 0 JSON sources[], gaps[], plus people[], uncertain[] for trees. 1 invalid class or period |
| `it property` | `!--place str` `--district str` `--from int` `--owner str` `--parcel str` `--surname str` `--to int` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `it residence` | `!--place str` `--district str` `--draft` `--from int` `--household str` `--to int` `--tree` | 0 JSON place, canonical, sources[], gaps[]. 1 invalid period |
| `it rubrica` | `<source>` `!--letter str` `--json` `--no-render` `--out str` `--zoom float=2.0` | 0 text or --json status, pages[], images[], warnings[]. 1 read failed, 2 invalid |
| `it sources` | `--district str` `--from int` `--kind str` `--place str` `--to int` | 0 JSON place, canonical, sources[], gaps[]. 1 invalid period |
| `it succession` | `!--place str` `--district str` `--from int` `--person str` `--surname str` `--to int` `--transcription str` | 0 JSON sources[], steps[], capture, gaps[]. 1 invalid query |
| `it window` | `--age int` `--given str=""` `--on str` | 0 JSON optional birth_window, given_name_variants. 2 missing or invalid date for age |
| `log add` | `<entry>` `--outcome str{found,found_elsewhere,limited,mixed,not_found,unspecified}` `--person str…=[]` `--same-attempt str` | 0 JSON id file sync. 2 on refusal. |
| `log cancel` | `<log_id>` `!--reason str` `--dry-run` | 0 JSON id action fields files dry_run. 2 on refusal. |
| `log coverage` | `--access str{blocked,browser,on_request,script}` `--json` `--person str` | 0, --json [log_id date repository outcome checked access]. |
| `log fix` | `<log_id>` `<patch>` `!--reason str` `--dry-run` | 0 JSON id action fields files dry_run. 2 on refusal. |
| `log show` | `<log_id>` | 0 JSON original current history. 2 on refusal. |
| `mark add` | `<kind>{photo,record}` `<id>` `--after str` `--box str` `--deceased sets true` `--dry-run` `--file str` `--name str` `--note str` `--person str` `--text str` `--uncertain sets true` `--unknown sets true` | 0 JSON id added file dry_run. 2 on refusal. |
| `mark edit` | `<kind>{photo,record}` `<id>` `<mark_id>` `--after str` `--box str` `--certain sets false` `--deceased sets true` `--dry-run` `--name str` `--not-deceased sets false` `--note str` `--person str` `--text str` `--uncertain sets true` `--unknown sets true` | 0 JSON id mark changed dry_run. 2 on refusal. |
| `mark list` | `<kind>{photo,record}` `<id>` | 0 JSON id marks. 2 on refusal. |
| `mark preview` | `<kind>{photo,record}` `<id>` `!--out/-o str` | 0 JSON id marks file. 2 on refusal. |
| `mark remove` | `<kind>{photo,record}` `<id>` `<mark_id>` `--dry-run` `--reason str` | 0 JSON id mark file dry_run. 2 on refusal. |
| `merge compact` | `--apply` | 0 JSON dry_run proven converted skipped records. 2 on refusal. |
| `merge list` | `<id>?` | 0 JSON [merge_id kind keep_id drop_id state]. 2 on refusal. |
| `merge undo` | `<merge_id>` `--allow-soft` `--dry-run` `--reason str=""` | 0 JSON merge_id kind keep_id drop_id files. 2 on refusal. |
| `merge-driver install` | `--subfolder` | 0 JSON gitattributes, gitattributes_added, git_config, 2 refused |
| `merge-driver json` | `<base>` `<ours>` `<theirs>` `<path>?=""` | 0 merged file, 3 conflict |
| `merge-driver jsonl` | `<base>` `<ours>` `<theirs>` `<path>?=""` | 0 merged file, 3 conflict |
| `merge-driver news` | `<base>` `<ours>` `<theirs>` `<path>?=""` | 0 merged file, 3 conflict |
| `migrate` | `--dry-run` `--force` | 0 JSON dry_run, already_migrated, steps, mentions_left, notes, 2 refused |
| `nearby-parishes` | `--denomination str="all"` `--include-searched` `--json` `--kind str` `--no-sync` `--person str` `--place str` `--profile str{auto,default,marriage_bride,mobile,settled}="auto"` `--radius-km float` `--with-gov` `--with-matriky-index` `--year int` `--years str` | 0 text or --json anchor, rings[]. 2 invalid year or anchor |
| `ontology describe` | `<event_kind>` | 0 JSON kind, roles, required_roles, structured_fields, enabled_adapters. 2 unknown event |
| `open-data search` | `!--country str{CZ,FR,cz,fr}` `!--data-dir str` `--bulk-threshold int=25` `--cog-index str` `--common-radius-km float=15.0` `--confirm-bulk` `--core-lineages` `--dataset str…{ares,justice,psp,res,udhpsh,volby}=[]` `--include-elus` `--include-sirene` `--json` `--max-national int=800` `--max-radius-km float=80.0` `--out-dir str` `--surname str…=[]` | 0 summary or --json dry_run, datasets_searched[], new_candidates[], counts, optional emitted_files for report, batch and org_refs. 2 blocked or failed |
| `open-data status` | `!--country str{CZ,FR,cz,fr}` `--data-dir str` | 0 JSON country, datasets, place_index. 2 adapter failure |
| `organization add` | `<id>` `<entry>` `--dry-run` | 0 JSON id file dry_run. 2 on refusal. |
| `organization edit` | `<id>` `<entry>` `--dry-run` `--unset str…=[]` | 0 JSON id changed file dry_run. 2 on refusal. |
| `organization link-open-data` | `<refs>` `--allow-soft` `--apply` `--siren-map str` | 0 JSON dry_run refs_total created skipped. 2 on refusal. |
| `organization list` | `--kind str` `--place str` | 0 JSON [id name kind]. 2 on refusal. |
| `organization merge` | `<keep_id>` `<drop_id>` `--dry-run` `--reason str` | 0 JSON keep_id drop_id merged files dry_run. 2 on refusal. |
| `organization remove` | `<id>` `--dry-run` `--force` `--reason str` | 0 JSON id files force dry_run. 2 on refusal. |
| `organization show` | `<id>` | 0 JSON id name kind. 2 on refusal. |
| `page gate` | `<url>?` `--allow` `--clear` `--hours float=2.0` `--list` `--reason str=""` | 0 JSON click, allowance, cleared or allowances list, 2 denied, 3 stopped |
| `page layers` | `<site>?` `--allow str` `--check str` `--clear str` `--hours float=2.0` `--how str{nav,url}` `--list` `--note str×2` `--reason str=""` `--source str="dialog"` `--why str=""` | 0 JSON site and layers, own_route, check, note, change or allowances list, 2 denied, 3 stopped |
| `page load-check` | `<url>?` `--allow` `--clear` `--hours float=2.0` `--list` `--reason str=""` | 0 JSON load, allowance, cleared or allowances list, 2 denied, 3 stopped |
| `page override` | `<site>?` `--clear` `--hours float=2.0` `--list` `--reason str=""` | 0 JSON site and route, cleared or overrides list, 2 denied |
| `page read` | `<url>` `--html` `--no-solver` `--route str{direct,vpn}` `--screenshot str` `--wait float=30.0` | 0 JSON url, final_url, status, title, text, challenge, route. 1 challenge or error, 2 denied, 3 stopped (no page content) |
| `page robots` | `<site>?` `--allow` `--clear` `--hours float=2.0` `--list` `--reason str=""` | 0 JSON site and until, cleared or overrides list, 2 denied |
| `page setup` |  | 0 text, 1 installation failed, 2 disabled |
| `person accept-conflict` | `<id>` `<kind>{birth_surname,birth_year,name,origin}` `--part str{given,surname}` `--reason str` `--remove` | 0 JSON person_id rule_id accepted removed. 2 on refusal. |
| `person add-evidence` | `<id>` `<event_id>` `<entry>` `--allow-soft` | 0 JSON id evidence. 2 on refusal. |
| `person add-participant` | `<event_id>` `<entry>` `--allow-soft` | 0 JSON id participant. 2 on refusal. |
| `person correct-event` | `<id>` `<event_id>` `<entry>` `--allow-soft` | 0 JSON id changed file. 2 on refusal. |
| `person fs-id` | `<items>*=[]` `--batch str` | 0 JSON id, or updated and count for assignments and --batch. 2 on refusal. |
| `person link-record` | `<id>` `<record_id>` | 0 JSON id record_id. 2 on refusal. |
| `person living` | `<id>` `<living>{auto,false,true}` | 0 JSON id living_override previous. 2 on refusal. |
| `person merge` | `<keep_id>` `<drop_id>` `--allow-soft` `--dry-run` `--reason str=""` | 0 JSON keep_id drop_id reason files, also merge_id after writing. 2 on refusal. |
| `person merge-events` | `<keep_event_id>` `<drop_event_id>` `--allow-soft` `--dry-run` `--reason str` | 0 JSON id merged added_participants warnings, also event dry_run for previews. 2 on refusal. |
| `person name-variant` | `<id>` `<name>` `--record str` `--remove` | 0 JSON id name record_id. 2 on refusal. |
| `person note` | `<id>` `<text>?` `--append` `--clear` | 0 JSON id notes previous. 2 on refusal. |
| `person privacy` | `<id>` `<privacy>{default,restricted}` `--dry-run` `--reason str=""` | 0 JSON id privacy previous. 2 on refusal. |
| `person remove` | `<id>` `!--reason str` `--allow-soft` `--dry-run` | 0 JSON id action files. 2 on refusal. |
| `person remove-evidence` | `<id>` `<event_id>` `<record_id>` `--allow-soft` | 0 JSON id removed. 2 on refusal. |
| `person remove-participant` | `<event_id>` `<id>` `--allow-soft` `--reason str` `--role str` | 0 JSON id removed warnings log_id. 2 on refusal. |
| `person rename-id` | `<old_id>` `<new_id>` `--dry-run` `--reason str=""` | 0 JSON keep_id drop_id reason files, also merge_id after writing. 2 on refusal. |
| `person set-age` | `<event_id>` `<id>` `<age_text>?` `--allow-soft` `--clear` `--role str` | 0 JSON id person_id role age_text. 2 on refusal. |
| `person set-name` | `<id>` `--full-name str` `--given str` `--keep-variant sets true` `--maiden-surname str` `--name-status str{clear,never_named,unknown}` `--no-keep-variant sets false` `--record str` `--refresh-slug` `--slug str` `--surname str` `at most one of --keep-variant, --no-keep-variant` `at most one of --refresh-slug, --slug` | 0 JSON id given_name surname full_name slug previous warnings. 2 on refusal. |
| `person set-occupation` | `<event_id>` `<id>` `<occupation>?` `--clear` `--dry-run` `--role str` | 0 JSON id person_id role dry_run. 2 on refusal. |
| `person set-recorded` | `<event_id>` `<id>` `<recorded>` | 0 JSON id person_id recorded. 2 on refusal. |
| `person set-role` | `<event_id>` `<id>` `<role>` `--allow-soft` `--from-role str` `--reason str` | 0 JSON id person_id role previous. 2 on refusal. |
| `person sex` | `<id>` `<sex>{F,M,U}` | 0 JSON id sex previous. 2 on refusal. |
| `person show` | `<query>` `--json` `--no-sync` | 0, --json [id full_name sex external_ids legacy_ids recorded_forms]. 2 on error. |
| `person side-note` | `<id>` `!--reason str` `--card str` `--dry-run` `--new str` `--old str` `--rename str` | 0 JSON anchor_id card persons old new dry_run. 2 on refusal. |
| `person unlink-record` | `<id>` `<record_id>` | 0 JSON id record_id removed. 2 on refusal. |
| `person unnamed-parent` | `<id>` `<role>{father,mother}` `--clear` `--note str` `--public` `--record str` | 0 JSON id role unnamed_parent previous. 2 on refusal. |
| `publish` | `<input>` `<folder>?` `--choice str` `--decision str` `--dest str` `--edition str{general,personal}="general"` `--focus str` `--generations int` `--host str` `--json` `--language str{cs,en,fr}` `--no-browser` `--profile str{local,publication}="publication"` `--title str` | 0 --json proof report (format, version, verdict, files, decisions, refusals), 1 refused. Answer, approve and package print text (0 success, 1 answer refused, 2 blocked). MCP uses JSON-RPC. |
| `record apply` | `<bundle>` `--allow-homonym` `--relocate-events` | 0 JSON record_id written_files sync affected_urls warnings. 2 on refusal. |
| `record boxes` | `<id>` `<entry>?` `--clear` `--dry-run` `--reason str` | 0 JSON id and sync result. --clear returns id file changed dry_run, plus log_id and sync result if written. 2 on refusal. |
| `record cause` | `<id>` `--clear` `--confidence str{doc,prob}` `--note str` `--original str` `--status str{blank,illegible,no_column,stated}` `--translation str` | 0 JSON id cause_of_death log_id. 2 on refusal. |
| `record coverage` | `<target>` `--json` | --json [check field text start end value]. 0 clean, 1 findings, 2 error. |
| `record media` | `<src>?` `<id>` `<crop>?` `--contrast/--kontrast` `--dry-run` `--reason str` `--remove` | 0 JSON id media blockers dry_run or on save record_id full preview contrast crop. 2 on refusal. |
| `record reading` | `<id>` `--clear` `--confidence str{clear,illegible,uncertain}` `--note str` `--read-by str` `--review str{council,needs_review,none,reviewed}` | 0 JSON id reading_confidence reading_review warnings log_id. 2 on refusal. |
| `record remove` | `<id>` `--cascade` `--dry-run` `--keep-media` `--reason str` | 0 JSON id volume_id removed_events detached_events log_id. 2 on refusal. |
| `record show` | `<id>` `--media` | 0 JSON record or --media id media blockers dry_run. 2 on refusal. |
| `record update` | `<id>` `<patch>` `--dry-run` | 0 JSON id file changed dry_run. 2 on refusal. |
| `record verify` | `<id>` `--clear` | 0 JSON id extraction_verified. 2 on refusal. |
| `registry list` | `<kind>{addresses,branches,documents,organizations,places,volumes}` | 0 JSON [id]. 2 on refusal. |
| `registry merge` | `<kind>{addresses,places}` `<keep_id>` `<drop_id>` `--allow-soft` `--dry-run` `--reason str=""` | 0 JSON keep_id drop_id reason files, also merge_id after writing. 2 on refusal. |
| `registry prefix-volumes` | `--allow-soft` `--dry-run` `--prefix str…=[]` | 0 JSON files prefixes changed left resolved_findings new_findings. 2 on refusal. |
| `registry remove` | `<kind>{addresses,branches,documents,organizations,places,volumes}` `<id>` `--dry-run` `--reason str` | 0 JSON id log_id, also files dry_run for previews. 2 on refusal. |
| `registry show` | `<kind>{addresses,branches,documents,organizations,places,volumes}` `<id>` | 0 JSON id. 2 on refusal. |
| `registry upsert` | `<kind>{addresses,branches,documents,organizations,places,volumes}` `<id>` `<entry>` `--dry-run` `--unset str…=[]` | 0 JSON id file changed. 2 on refusal. |
| `relationship add` | `<entry>` `--allow-soft` `--dry-run` | 0 JSON id person_ids record_ids files action changed. 2 on refusal. |
| `relationship add-evidence` | `<id>` `<entry>` `--allow-soft` `--dry-run` `--reason str` | 0 JSON id person_ids record_ids files action changed. 2 on refusal. |
| `relationship remove` | `<id>` `--allow-soft` `--dry-run` `--reason str` | 0 JSON id removed reopened log_id or preview id person_ids record_ids files dry_run. 2 on refusal. |
| `relationship remove-evidence` | `<id>` `<record_id>` `--allow-soft` `--dry-run` `--reason str` | 0 JSON id person_ids record_ids files action changed. 2 on refusal. |
| `relationship retarget` | `<id>` `--allow-soft` `--confidence str` `--dry-run` `--evidence str` `--from str` `--note str` `--reason str` `--to str` | 0 JSON id previous from_person_id to_person_id evidence warnings or preview id person_ids record_ids files dry_run. 2 on refusal. |
| `relationship show` | `<id>` | 0 JSON id from_person_id to_person_id kind evidence. 2 on refusal. |
| `relationship update` | `<id>` `<entry>` `--allow-soft` `--dry-run` `--reason str` | 0 JSON id person_ids record_ids files action changed. 2 on refusal. |
| `report backlog` | `--connections` `--diff str` `--json` `--kind str` `--limit/-n int=10` `--no-sync` `--out str` `--tier str{P0,P1,P2,P3,P4}` `--today str` | 0 --json generated_at summary items, 2 invalid query or database error. With --diff, tiers, resolved_keys, added_keys |
| `report branches` | `<lineage>?` `--connections` `--json` `--no-sync` | 0 --json [lineage people on_the_line branches problems], 2 invalid query or database error |
| `report conflicts` | `--json` `--no-sync` | 0 --json [person_id kind events], 2 invalid query or database error |
| `report handoff` | `--connections` `--json` `--no-sync` `--today str` | 0 --json desk in_progress overdue_requests ready_requests recent_log content_warnings, 2 invalid query or database error |
| `report line` | `<query>` `--json` `--no-sync` | 0 --json [slug ancestors branches hypotheses], 2 invalid query or database error |
| `report line-ends` | `--json` `--no-sync` | 0 --json summary ends, 2 invalid query or database error |
| `report log` | `<refs>*=[]` `--full` `--json` `--last int` `--no-sync` | 0 --json [id log_date text], 2 invalid query or database error |
| `report missing` | `--json` `--no-sync` | 0 --json without_transcription unlinked_records unlinked_logs documented_ancestors_without_records, 2 invalid query or database error |
| `report missing-parents` | `--json` `--no-sync` | 0 --json [id parent_count sources named_near_cue], 2 invalid query or database error |
| `report person` | `<query>` `--connections` `--json` `--no-sync` | 0 --json [id full_name events relationships history], 2 invalid query or database error |
| `report place` | `<query>` `--json` `--no-sync` | 0 --json [id name address_count events jurisdictions records], 2 invalid query or database error |
| `report record` | `<query>` `--connections` `--json` `--no-sync` | 0 --json [id persons history transcription_missing], 2 invalid query or database error |
| `report status` | `--json` `--no-sync` | 0 --json persons records living direct_ancestors, 2 invalid query or database error |
| `report uncertain` | `--confidence str{clear,illegible,uncertain}` `--detect` `--direct-only` `--json` `--no-sync` `--review str{council,needs_review,none,reviewed}` | 0 --json [id reading_confidence reading_review persons], 2 invalid query or database error |
| `report volume` | `<query>` `--json` `--no-sync` `--scan str` | 0 --json [id title records history scan_check], 2 invalid query or database error |
| `report weak-links` | `--json` `--limit/-n int` `--no-sync` | 0 --json summary links no_evidence, 2 invalid query or database error |
| `research add` | `<entry>` | 0 JSON id title. 2 on refusal. |
| `research event` | `<entry>` | 0 JSON id kind item_ids date recorded_at. 2 on refusal. |
| `research fix` | `<event_id>` `<entry>` | 0 JSON id corrects event. 2 on refusal. |
| `research item archive` | `<id>` `--dry-run` | 0 JSON id kind item_ids date recorded_at or preview kind item_ids dry_run files. 2 on refusal. |
| `research item list` |  | 0 JSON map by ID of id title events. 2 on refusal. |
| `research item remove` | `<id>` `--dry-run` | 0 JSON id files dry_run blockers. 2 on refusal. |
| `research item reopen` | `<id>` `--dry-run` | 0 JSON id kind item_ids date recorded_at or preview kind item_ids dry_run files. 2 on refusal. |
| `research item show` | `<id>` | 0 JSON id title events. 2 on refusal. |
| `research item update` | `<id>` `<PATCH>` `--dry-run` | 0 JSON id files dry_run changed. 2 on refusal. |
| `research mailto` | `<draft>` `--gmail` `--outlook` `--request str` | 0 JSON links. 2 on refusal. |
| `research request remove` | `<id>` | 0 JSON removed. 2 on refusal. |
| `research request set` | `<id>` `<entry>` | 0 JSON id source_id item_ids. 2 on refusal. |
| `research source list` |  | 0 JSON map by ID of id name. 2 on refusal. |
| `research source remove` | `<id>` `--dry-run` | 0 JSON id files dry_run blockers. 2 on refusal. |
| `research source set` | `<id>` `<PATCH>` `--dry-run` | 0 JSON id files dry_run changed. 2 on refusal. |
| `research source show` | `<id>` | 0 JSON id name. 2 on refusal. |
| `research stale` | `--all` | 0 JSON git items. 2 on refusal. |
| `research status` | `--today str` | 0 JSON items requests overdue_requests. 2 on refusal. |
| `search` | `<query>` `--limit/-n int=20` `--type str{log,person,private_record,record,research,story}` | 0 JSON hits with entity type, ID and snippet |
| `signin report` | `<source>` `<outcome>{abandoned,failed,ok}` `!--attempt str` | 0 JSON sign-in status, 2 invalid source, 3 stale attempt |
| `signin start` | `<source>` `--force` `--owner str` `--timeout float=120.0` | 0 two JSON lines (port, token, url, timeout, login_url, js, attempt then served, next), 1 unserved, 2 invalid, 3 busy |
| `signin status` | `<source>` | 0 JSON source, state, may_start, reason, attempts_last_hour, 2 invalid source |
| `skills check` | `--json` `--max-root-bytes int` `--max-skill-bytes int` `--max-total-bytes int` `--no-claude-parity` `--no-paths` | 0 --json ok, files_checked, total_bytes, sizes, issues, 1 findings |
| `skills list` | `--adapters str*` | 0 JSON [name, group, description] |
| `skills sync` | `--adapters str*` `--dry-run` `--no-claude-pointers` `--prune` | 0 JSON workspace, adapters, dry_run, selected, updated, unchanged, pruned |
| `spatial bootstrap` | `--apply` `--from-parishes` `--from-records` `--json` `--no-sync` | 0 JSON dry_run, proposals[], proposal_count, applied_count |
| `spatial geocode` | `--country str` `--dry-run` `--index-dir str` `--json` `--offline-only` | 0 text or --json dry_run, updated[], ambiguous[], unmatched[], failed[] |
| `spatial index clear` | `!--country str` `--index-dir str` `--json` | 0 text or --json country, provider, path, removed. 2 unknown country |
| `spatial index status` | `--country str` `--index-dir str` `--json` | 0 text or --json country map of provider, built, path. 2 unknown country |
| `spatial index update` | `!--country str` `--index-dir str` `--json` `--source str` | 0 text or --json country, provider, entry_count, source_name. 2 unknown country |
| `sql` | `<query>` `--json` `--no-sync` | 0 --json columns, rows. 2 invalid or disallowed query |
| `surname clear-book` | `<line>` `--dry-run` | 0 JSON lines file changed, plus dry_run on preview or sync or sync_error on write. 2 on refusal. |
| `surname clear-stats` | `<line>` `--dry-run` | 0 JSON lines file changed, plus dry_run on preview or sync or sync_error on write. 2 on refusal. |
| `surname import cz-mvcr` | `!--dnar str` `!--obec str` `--dry-run` `--line str…=[]` | 0 JSON lines file changed summary. 2 on refusal. |
| `surname import fr-insee` | `!--dep str` `!--nat str` `--dry-run` `--line str…=[]` | 0 JSON lines file changed summary. 2 on refusal. |
| `surname import kotik` | `!--line str…` `--book str` `--dry-run` | 0 JSON lines file changed evidence. 2 on refusal. |
| `surname index-kotik` | `<directory>` `--book str` | 0 JSON unparsed_index_lines. 2 on refusal. |
| `surname lookup` | `<name>` `--book str` `--directory str` `--source str{it,kotik}="kotik"` | 0 JSON [name page source status] or --source it name ganino antenati_italiani map. 2 on refusal. |
| `surname names` | `<line>` `<names>*=[]` `--clear` `--dry-run` | 0 JSON lines file changed. 2 on refusal. |
| `surname origin` | `<line>` `--category str` `--clear` `--dry-run` `--meaning str` `--source str…=[]` `--status str{possible,reviewed}` `--text str` | 0 JSON lines file changed. 2 on refusal. |
| `surname remove` | `<line>` `--dry-run` | 0 JSON lines file changed, plus dry_run on preview or sync or sync_error on write. 2 on refusal. |
| `surname show` | `<line>?` | 0 JSON [line names provider total origin] or one line's entry. 2 on refusal. |
| `sync` | `--force` | 0 JSON db_path, changed_files, deleted_files, total_files, full_rebuild |
| `upstream check` | `--since str` | 0 JSON repo, since, latest, up_to_date, watched_changes, ignored_changes_count, optional commits. 1 I/O failure, 2 timeout |
| `web-check` | `<base_url>` `--compare str` `--concurrency int=8` `--insecure` `--json` `--max-pages int=2000` `--seed str…` | 0 --json broken_count, broken, visited_paths or comparison counts and lists. 1 broken links |
