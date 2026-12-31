# Branch policy

Contributors open [PRs against dev](https://github.com/zhoubay/hack-af/compare/dev...).
The repository owner `@zhoubay` is the initial maintainer for both branches.
A code owner is a reviewer. Merge access is controlled separately in GitHub.

| Destination | Source | Required GitHub Actions check |
| --- | --- | --- |
| `dev` | A contribution branch in this repository or a fork | Public paired evaluation and Trusted promotion workflow |
| `main` | The current `dev` branch in this repository | Require dev promotion |

Use a merge commit in both cases. Preserve both permanent branches.
Open a [release PR](https://github.com/zhoubay/hack-af/compare/main...dev)
only after reviewing the integrated changes on `dev`. Check the source
repository and both branch tips in the PR. A fork branch named `dev` fails
the promotion check. Community history follows the first parent of `dev`.
Freeze official milestones from `main`.

## Promote an experiment

Use the [round guide](rounds.md) for opening, submission and manual selection.
Both sides of every measured PR must have 1,000/1,000 valid public predictions.

| PR into `dev` | Required comparison | Passing score |
| --- | --- | --- |
| One new experiment directory | Frozen official version vs. archived program | Any fully valid result |
| Selected `submission/` and its promotion record | Latest `dev` vs. exact proposed merge | Strictly higher unrounded mean fixed TM-score |
| Round opening or engineering | Static checks and isolated tests | No prediction run |

Manual comparisons and author-reported scores are advisory. A maintainer
reviews every merge. The required check rejects incomplete measurements,
stale PRs and mixed submissions. It never merges a PR.

The read-only [comparison workflow](../.github/workflows/compare.yml)
checks the latest `dev`, PR head and test merge before and after evaluation.
It checks the two merge parents, builds the evaluator from the base and
runs the candidate in the isolated runner. A timeout, missing score or stale
ref blocks promotion. Update the PR against current `dev` and rerun.

Every PR must first pass [isolated merge tests](../.github/workflows/merge-tests.yml),
including maintenance PRs. A separate read-only job checks the merge parents
and mounts the proposed checkout read-only in two containers without network
access. One runs `make kit check test` on Python 3.12 without NumPy, matching
the checks before Harbor sync. The other runs [predictor regressions](../CONTRIBUTING.md#test-a-predictor)
with the NumPy runner built from the base. The required comparison fails
if these tests fail or the prerequisite is skipped. Manual evaluations
remain advisory and use only the trusted comparison path.

Git tree identity includes all program-readable files, file modes and
`RULES.md`. After a branch update, only an experiment with [matching trusted
evidence](rounds.md#review-the-score) can reuse a measurement. A promotion
must restore exactly the selected `submission/` from the current round and run again.
It preserves the latest shared tests, rules and provenance. Test adoption
and changes to shared credits require separate review in a maintenance PR.
Engineering changes still skip the old base's unit tests so a PR can repair them.

### Confirm a tie

The former `/confirm-tie` procedure has no effect on round decisions.
Ties are eligible for archival and cannot promote the official predictor.

### Protect the evaluator

Keep workflow and evaluator changes separate from predictor changes. The independent
[integrity workflow](../.github/workflows/promotion-integrity.yml) uses
[pull_request_target](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request_target)
on the trusted default branch. It reads GitHub metadata, verifies the
test merge and compares Git entries for `submission/`, `records/experiments/`,
`records/rounds/`, `.github/workflows/`, `tools/`, `benchmark/`, `benchmark.sha256` and `Makefile`.
Its only write is the `Trusted promotion workflow` commit status on the PR head.
Never add a checkout, artifact download, cache or candidate execution to this job.
The separate comparison workflow remains on `pull_request` with read permissions.

## Repository owner setup

PR templates and workflows alone do not block direct pushes or enforce
required checks. GitHub needs active [repository rulesets](https://github.com/zhoubay/hack-af/settings/rules).
Private personal repositories require a plan that supports
[private repository rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets).
GitHub may still allow users to open a PR with a different base.
The policy controls what can be merged.

Run these commands in a trusted checkout after the promotion workflow is on
`main` and both the comparison and integrity workflows are on `dev`. Review the
script first. Before enabling the new rules, use a maintenance PR to verify
that both named checks actually report success for the PR and its test merge.
Refresh older open PRs so both checks run on the new base.
Use the owner's GitHub CLI login or a short-lived fine-grained token scoped
to this repository with **Administration** read and write and **Contents**
read. The script uses `GH_TOKEN`, `GITHUB_TOKEN`, or GitHub CLI in order.
If these are absent it prompts without echoing the token. Keep the token
out of command arguments, build logs, agent workspaces and chat.

```bash
python3 -IB tools/branch_policy.py --apply
python3 -IB tools/branch_policy.py --check
```

The installer verifies the owner and the three deployed workflow files. It
creates six [rulesets](https://docs.github.com/en/rest/repos/rules)
and selects `dev` as the default branch after checking the rules.

- **hack-af / owner merges** restricts updates to both branches. Only the
  repository owner receives an exception, limited to pull requests.
- **hack-af / dev reviews** requires a merge PR and Public paired evaluation,
  with a current base. It blocks deletions and force pushes.
- **hack-af / main reviews** requires a merge PR and the promotion check,
  and blocks deletions and force pushes. The release branch has its own
  merge commits, so it does not require merging `main` back into `dev`.
- **hack-af / dev workflow integrity** requires the additional trusted
  status with a current base. Installing this separately preserves the
  existing required check during upgrades.
- **hack-af / immutable experiments** blocks updates and deletion under
  `refs/tags/exp/`, including nested names. There are no bypass actors.
- **hack-af / publish experiments** limits creation of those official tags
  to the owner. A contributor can publish a proposal on their own fork
  for review. Check existing tags before enabling the policy. These rules
  protect future writes and do not verify earlier tags.

The three required-check rulesets have no bypasses. Requiring a second reviewer would
prevent the sole maintainer from promoting their own changes, so the policy
does not add a separate approval count. Review any change to workflows or
permissions carefully before merging. GitHub administrators retain the
ability to change repository settings. Keep untrusted contributors on
forks with read-only PR tokens. GitHub [required status checks](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging)
identify the Actions app and check name. They cannot distinguish workflows
that share the same app identity. Treat upstream write access as trusted
and inspect changes to the evaluator and workflows before they become a base.

Existing unrelated rules are preserved. A conflicting ruleset of the same
name stops the installer for review. On a partial failure, check the result
and rerun after addressing the reported issue. Only missing rules are created.
A successful `--check` confirms the live settings. A passing local test suite
or a successful Actions run alone cannot confirm them.
