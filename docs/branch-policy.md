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

An experiment can be archived with any outcome. You can open a predictor
PR with a Quick result. In **Checks → Public paired evaluation**, review
the first 12, first 100 and all 1,000 public development cases from the
same run. Only the automatic Full result can pass the required score check.
Both sides must produce **1,000/1,000 valid predictions**.

| Proposed merge vs. current `dev`, by unrounded mean fixed-residue TM-score | Score check |
| --- | --- |
| Higher | Passes |
| Exactly equal | Blocked until the [owner confirms this result](#confirm-a-tie) |
| Lower | Fails, even if the first 12 or 100 improved |

Manual comparisons and author-reported scores are advisory. Merging stays
blocked while the check is queued or running, and for failed, missing,
invalid or stale results. A maintainer must review the PR even after the
score check passes. No check automatically merges a PR.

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

Git tree identity determines whether the PR changes the predictor. Any
change inside `submission/`, including data, file modes and `RULES.md`,
requires the full comparison because the program can read those files.
An unchanged tree takes the maintenance path. After the isolated tests,
the trusted job performs static review and skips the full evaluation and
the old base's unit tests. This lets a maintenance PR repair broken base tests.

### Confirm a tie

1. Review the Full result and the tested `dev`, PR head and merge commits in
   **Public paired evaluation**. Equal rounded scores alone do not qualify.
2. To accept this exact tie, the repository owner `@zhoubay` must copy the
   entire `/confirm-tie` command from the check summary into a **new comment
   on that PR**. Post it alone from the owner's personal account. Edits,
   bot comments and other contributors' comments cannot confirm the result.
3. In that Actions run, select **Re-run failed jobs**. This rechecks the
   decision against the live revisions without repeating the successful
   measurement. Check the summary for the confirmer and measured revision.

Re-running the measurement, including **Re-run all jobs**, requires a new
confirmation if it ties again. If the PR head or `dev` changes, update the PR
against current `dev` and wait for a new comparison. Neither an old result nor
its confirmation carries forward. Automatic PR publication and
[Full score registration](../records/README.md#register-a-full-promotion)
still require a strict gain.

### Protect the evaluator

Keep workflow and evaluator changes separate from predictor changes. The independent
[integrity workflow](../.github/workflows/promotion-integrity.yml) uses
[pull_request_target](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request_target)
on the trusted default branch. It reads GitHub metadata, verifies the
test merge and compares Git entries for `submission/`, `.github/workflows/`,
`tools/`, `benchmark/`, `benchmark.sha256` and `Makefile`.
Its only write is the `Trusted promotion workflow` commit status on the PR head.
Never add a checkout, artifact download, cache or candidate execution to this job.
The separate comparison workflow remains on `pull_request` with read permissions.

#### Validate the new trigger ([#71](https://github.com/zhoubay/hack-af/issues/71))

The [read-only probe](../.github/workflows/promotion-integrity-probe.yml)
listens for [`workflow_run.requested`](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)
from **hack-af · Compare public predictions**. It starts on protected `dev`
as soon as GitHub requests the comparison. It verifies the run through the
Actions API, finds one open `dev` PR for its exact head across all pages,
and checks the source repository, branch and test merge parents. It compares
Git trees against live `dev` and lists protected paths for mixed changes.
The probe has read permissions only. The existing integrity workflow
remains the sole writer of `Trusted promotion workflow`.

To find the probe for a PR, open its automatic comparison and copy the
number after `/actions/runs/` in the URL. In the
[probe runs](https://github.com/zhoubay/hack-af/actions/workflows/promotion-integrity-probe.yml),
look for `Integrity for compare run <number>`. The probe runs on `dev`,
so filtering runs by the PR head SHA alone can miss it.
Manual probes can have the same title. To verify automatic execution,
check that the event is `workflow_run` and the first attempt succeeded
without a manual retry.

The notification and the Actions API may omit PR numbers for a fork.
An empty list still requires a unique live match. Each nonempty list must
identify that same PR unambiguously. The comparison must have been created
at or after the PR, even if a branch and its commit were reused. If both
lists are empty, the probe checks the PR's event history for a subsequent
closure, reopening or base change. It labels the match as inferred. Do
not count such a match as evidence that this PR triggered the comparison.

Initial discovery shares three retries, waiting 2, 4 and 8 seconds. This
covers a missing list match, pending merge, stale parents, recognized
timeouts, HTTP 408, 500, 502, 503 or 504, and a 404 for a new run or
test merge commit. Every retry starts with the comparison and preserves
the source and any PR number already found. Conflicting identities,
permission errors, merge conflicts and a moved base stop the check.
Unclassified CLI failures, including generic connectivity errors, stop
immediately. Tree reads and the final verification have no retries. The
final check must confirm the same comparison source, PR, live `dev`,
test merge and tree.

The probe also checks the experiment and round records covered by
[#77](https://github.com/zhoubay/hack-af/pull/77). Changes to `submission/`,
`records/experiments/` or `records/rounds/` must stay separate from workflow
and evaluator changes. Adding or removing either record directory counts.
Other records, including `records/credits/`, do not trigger this rule.
The comparison workflow still determines which evaluations run.

1. Once the probe is on the default branch, use the project App to open a
   maintenance PR against `dev`. Let the checks finish. Save both run links
   and match the comparison ID, PR number, head, live base and test merge
   in the probe summary. A new push can replace the test merge and cancel
   a comparison still in progress.

   Use the App to push a second commit to the same branch and repeat these
   checks for the new head. During the test, leave the PR title and body
   unchanged and do not rerun either comparison.
2. To retry only the probe, use **Actions → hack-af · Probe promotion workflow
   integrity → Run workflow** on `dev`. Enter the numeric run ID from the
   automatic comparison URL for the current head. Manual comparisons cannot
   supply evidence. A rerun of the comparison emits no new `requested` event.
3. Keep the old writer until both automatic runs are verified. In a separate
   reviewed change replace the old workflow with the verified one, enable
   its status write, and remove the probe in the same commit. Repeat the App
   test and check the status on each PR head. Keep both required checks and
   owner-only merging in place throughout.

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
