# Branch policy

Contributors open [PRs against dev](https://github.com/zhoubay/hack-af/compare/dev...).
The repository owner `@zhoubay` is the initial maintainer for both branches.
A code owner is a reviewer. Merge access is controlled separately in GitHub.

| Destination | Source | Required GitHub Actions check |
| --- | --- | --- |
| `dev` | A contribution branch in this repository or a fork | Public paired evaluation |
| `main` | The current `dev` branch in this repository | Require dev promotion |

Use a merge commit in both cases. Preserve both permanent branches.
Open a [release PR](https://github.com/zhoubay/hack-af/compare/main...dev)
only after reviewing the integrated changes on `dev`. Check the source
repository and both branch tips in the PR. A fork branch named `dev` fails
the promotion check. Community history follows the first parent of `dev`.
Freeze official milestones from `main`.

## Repository owner setup

PR templates and workflows alone do not block direct pushes or enforce
required checks. GitHub needs active [repository rulesets](https://github.com/zhoubay/hack-af/settings/rules).
Private personal repositories require a plan that supports
[private repository rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets).
GitHub may still allow users to open a PR with a different base.
The policy controls what can be merged.

Run these commands in a trusted checkout after the promotion workflow is on
`main` and the comparison workflow is on `dev`. Review the script first.
Use the owner's GitHub CLI login or a short-lived fine-grained token scoped
to this repository with **Administration** read and write and **Contents**
read. The script uses `GH_TOKEN`, `GITHUB_TOKEN`, or GitHub CLI in order.
If these are absent it prompts without echoing the token. Keep the token
out of command arguments, build logs, agent workspaces and chat.

```bash
python3 -IB tools/branch_policy.py --apply
python3 -IB tools/branch_policy.py --check
```

The installer verifies the owner and the two deployed workflow files. It
creates three [branch rulesets](https://docs.github.com/en/rest/repos/rules)
and selects `dev` as the default branch after checking the rules.

- **hack-af / owner merges** restricts updates to both branches. Only the
  repository owner receives an exception, limited to pull requests.
- **hack-af / dev reviews** requires a merge PR and the current quick check,
  with a current base. It blocks deletions and force pushes.
- **hack-af / main reviews** requires a merge PR and the promotion check,
  and blocks deletions and force pushes. The release branch has its own
  merge commits, so it does not require merging `main` back into `dev`.

The two review rulesets have no bypasses. Requiring a second reviewer would
prevent the sole maintainer from promoting their own changes, so the policy
does not add a separate approval count. Review any change to workflows or
permissions carefully before merging. GitHub administrators retain the
ability to change repository settings.

Existing unrelated rules are preserved. A conflicting ruleset of the same
name stops the installer for review. On a partial failure, check the result
and rerun after addressing the reported issue. Only missing rules are created.
A successful `--check` confirms the live settings. A passing local test suite
or a successful Actions run alone cannot confirm them.
