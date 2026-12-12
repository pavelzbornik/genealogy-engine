# genealogy-engine

Write code, docs, tests, commit messages and PRs in English. This repository is public. Keep names, paths, hosts, URLs and data from private family workspaces out of everything you commit or post here, PR bodies and review replies included. Tests use made-up people and places.

## Gate

Run `uvx --from pytest pytest -q` before you push. There is no CI. If `/tmp` runs out of quota, set `TMPDIR=~/.cache/<dir>` and add `--basetemp ~/.cache/<dir>/bt -p no:cacheprovider`.

## Merging a PR

Every PR gets a cross-family review through the `cross-review` skill, with a merge-risk verdict on its final head. The agent merges by squash, titled "<title> (#N)", once the review loop ends approved, the branch is rebased on `main` and the gate passes. What happens next depends on the verdict:

- Low or medium, with no ⚠️ on rollback cost: merge, then run `git pull --ff-only` in a local checkout on `main`. The maintainer's local post-merge hook rolls every new `main` out to the workspaces that use the engine, as their private agent notes describe. Check the rollout log before you report the merge as done.
- High, or ⚠️ on rollback cost: do not merge. Report the verdict to the maintainer.

After each merge, rebase the remaining open PR branches onto `main` and run the gate on them again.
