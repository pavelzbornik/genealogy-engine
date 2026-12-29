# Research accuracy on invented records

Run the [evaluator](../tests/accuracy/evaluate.py) from the root of the engine checkout you want to measure.
It uses Python's standard library, in-memory databases and a temporary, empty store.
It reads the [version 1 cases](../tests/accuracy/v1.json) beside the script.
It needs no workspace, archive access or installed package.

```sh
python3 -I -S tests/accuracy/evaluate.py
uvx --from pytest pytest -q tests/test_research_accuracy.py
```

The first command prints a JSON report. The [tests](../tests/test_research_accuracy.py)
check the answers and deliberately inject errors. They fail if the comparison
accepts a new false link or loses a Latin parent while gaining more French answers.

## Compare two revisions

Keep the evaluator fixed. For example, compare the current checkout with a local
snapshot from before the Czech marriage and index citation fixes. The commands
save both reports in a new temporary directory and leave the checkout alone.

```sh
tool="$PWD/tests/accuracy/evaluate.py"
out=$(mktemp -d)
base=b6694b79d513bcfbf095c1d0aa502bd3d4bd6d49
git archive "$base" engine | tar -x -C "$out"
(cd "$out" && python3 -I -S "$tool" --save "$base.json")
python3 -I -S "$tool" --baseline "$out/$base.json" --save "$out/$(git rev-parse HEAD).json"
```

Use a clean checkout when naming the result after a commit. The script runs the
engine in the working directory, including local edits. It refuses to overwrite a file.
Compare only revisions that support the same engine calls. The suite ID covers the
evaluator and parsed cases. After changing either, rerun both revisions with the
same script. Give new cases unique IDs and keep expected answers independent of
engine output. Use a new version for a different set of questions or scoring rules.

Without a baseline, a completed run exits 0 even if the engine made mistakes.
With a baseline, exit 1 with a JSON report means at least one case regressed.
Exit 1 with a traceback and no report means the evaluation crashed.
Check `regressions` and `improvements` by ID. Correcting a case or removing
errors without adding any counts as an improvement. Other changed answers
count as regressions.
Identical answers have no effect. A gain elsewhere cannot cancel a regression.
An incompatible suite, missing case, inconsistent result row or file error exits 2.
The comparison recomputes each baseline row and ignores saved summary totals.

## What counts

Each case asks for a set of answers. An empty list means nothing was reported.
For text, that can mean the engine missed a clause. Coverage counts this as
an answer even when the expected parent is missing. A null means the engine
explicitly abstained. It counts as correct only when the case calls for
abstention. For example, the French namesakes warrant
no single parent choice. A positive answer withheld still counts as a miss.

| Task | Answer checked |
| --- | --- |
| Parent | Connections gaps must return the right child and parent IDs. A pointer, competing candidates or an uncertain reading counts as abstention. These are leads for review, never changes to a tree. |
| Identity | The French open-data matcher compares each candidate with Léa Brume of Orivelle, born 1841-02-04. The fixture supplies the matcher with a firm death date of 1899-01-03, or just 1899 in the year-only case. This bypasses workspace loading. A tentative match counts as abstention. |
| Contradiction | Check parent clauses against accepted links, compare lifespans, flag two conflicting birth years and distinguish namesakes through their fathers' names in the duplicate audit. The first birth is in 1820. |
| Calendar | Check the original calendar, Gregorian value, precision and range end. The sixth complementary day of Republican year III immediately precedes 1 Vendémiaire IV. |
| Name | Check the extraction coverage spelling keys and token matcher. Similar spellings alone cannot identify a person. |
| Recommendation | Check the proposed record kind, reason and specific record to inspect, or a new search. The useful fraction is the number of exact actions divided by recommendation cases. These cases do not judge search windows. |
| Confidence | Check the citation label assigned to a mother link by the bundle writer. Two index entries deserve the same source grade even though one misidentifies the mother. |

`results` lists the expected and actual answers for every ID. A wrong replacement
adds one false positive and one false negative. `serious_false_link_ids` identifies
every case with an extra parent suggestion or definite identity match. The
`serious_false_links` count measures individual false links within those cases.
Withdrawing a wrong parent removes the false link while the missed parent remains.

`metrics` groups results by task, `languages` by source language and `overall`
pools them. Accuracy divides fully correct cases by cases. Coverage divides
non-abstentions by cases. Precision divides true positives by predicted answers.
Recall divides them by expected answers. An undefined ratio is null. A two-parent
record contributes two expected answers and one case. The macro averages give
each task or language equal weight. Structured inputs without a language and
the unreadable date appear under `und`, outside the language average.

`claim_truth` counts how often the invented claim is true within each assigned
confidence label. It separates label policy from factual correctness. These
handpicked cases can expose regressions. Their proportions cannot estimate
real archive accuracy or calibrate probabilities.

## Version 1 comparison

The same 38 cases produced these results. Each revision had 26 expected
positive answers. The serious links are a subset of the false positives.

| Engine revision | Correct cases | False positives | Missed answers | Abstentions | Serious false links |
| --- | ---: | ---: | ---: | ---: | ---: |
| `b6694b79` | 33/38 | 4 | 3 | 5 | 2 |
| `3a1be6ee` | 36/38 | 2 | 0 | 4 | 2 |
| `eaf00542` | 38/38 | 0 | 0 | 4 | 0 |

Coverage rose from 33/38 to 34/38 when the engine flagged the conflict in
`contradiction-cs-marriage` instead of abstaining. The two index labels
also changed in `confidence-index` and `confidence-copy-error`.
The last revision kept that coverage and stopped matching namesakes
in `identity-death-conflict` and `identity-death-year-conflict`. Running the
oldest snapshot against the newest report returned exit 1 with all five IDs.
