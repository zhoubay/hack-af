# Your first contribution

[中文](first-pr.zh-CN.md) · [Project](../README.md) · [Review checklist](../CONTRIBUTING.md)

This exercise clarifies the limits of an existing rule. You should see
**one modified rule and identical submissions**. That distinction is useful
when you later change the predictor. Keep the exercise local unless you
have a substantive change to propose.

## 1. Start with a trusted base

Use Linux, a full Git clone, GNU Make, coreutils, tar and Python 3.11+ with
SQLite `deserialize`. During private review you need repository access.
If you have an authorized fork, replace `YOUR-NAME` with its owner.

```sh
git clone git@github.com:YOUR-NAME/hack-af.git
cd hack-af
git remote add upstream git@github.com:zhoubay/hack-af.git
git fetch upstream
git switch --no-track -c docs/r006-scope upstream/dev
git rev-parse HEAD
make start
```

If you use an invited branch in the same repository, clone the upstream
directly, skip `git remote add` and use `origin` in place of `upstream`
throughout. The examples use SSH for both remotes.
If Git reports shallow history, run `git fetch --unshallow`.

Open `build/history/history.html` and search for `R006`. In
[the catalog](../rules/catalog.json), R006 rejects close non-neighbor
contacts. Its clearance check alone cannot tell whether the whole fold
agrees with the reference.

## 2. Try a change with a predictable outcome

Append this sentence to the `limits` string of R006 in `rules/catalog.json`.
Keep the JSON valid and leave the other fields untouched.

> Review validity and fixed TM-score separately.

```sh
make check
git diff -- rules/catalog.json
git add rules/catalog.json
git diff --cached --check
git commit -m "Clarify how to review the limits of R006"
make review BASE=upstream/dev CANDIDATE=HEAD OUT=build/review-01
make package ZIP=build/r006.zip
```

Read `build/review-01/comparison.md`. The modified list should contain
`R006` and the two submission digests should match. The catalog lives
outside `submission/`, so its digest changes independently. A static
review does not produce a score. The ZIP includes the program, its
explanation and its tables. White-box review stays pending.

**If nothing changed**, check `git status --short` and `git log -1`.
`check` and `package` read your files. `review` and `compare` read commits.
Choose fresh output paths when repeating a command.

## 3. Test your own idea

Start a fresh branch from the commit you want to improve. Keep its ID and
the original authors in your PR. Update the implementation, [rule
explanation](../submission/RULES.md), catalog and a regression test together.
Document the derivation of any new statistic and a case where it could fail.

To build on an earlier contribution, copy the integrated commit from
the timeline. Start from a clean working tree and replace `COMMIT` below.

```sh
git fetch upstream
git show --stat COMMIT
git merge-base --is-ancestor COMMIT upstream/dev &&
    git switch --no-track -c work/next-rule COMMIT
```

If the commit is still in an open PR, coordinate with its author and
review the branch before running any of its code. Compare your work with
both its starting point and the latest `upstream/dev` before requesting review.

For a local comparison, use a dedicated Linux amd64 Docker host with tar.
The first build needs network access. Use only trusted tools and images.

```sh
make setup
make compare BASE=upstream/dev CANDIDATE=HEAD TIER=quick OUT=build/quick-01
cat build/quick-01/comparison.md
```

For the catalog-only exercise, expect 12 ties and 12 valid outputs per side.
For a prediction change, inspect each newly invalid case before interpreting
the mean. The quick panel is small. Request a larger comparison in the PR
when the change looks useful. A PR compares the actual proposed merge, which
can differ from a local branch when upstream moves.

## 4. Submit and follow up

```sh
git fetch upstream
git diff --stat upstream/dev...HEAD
git push -u origin HEAD
```

Select `zhoubay/hack-af` as the base repository and **`dev`** as the base
branch. Check the target even if GitHub preselected a branch. Fill in the
[template](../.github/pull_request_template.md). Include your parent revision,
linked work, human decisions, AI assistance, tests and trade-offs. Keep
credentials, unreleased datasets, ZIPs and build outputs out of Git.
For a failed evaluation, open the first failed step in **Public paired
evaluation**. If the merge preview is stale, coordinate a branch refresh
with the maintainer and review the new diff before resubmitting.

After integration, run `git fetch upstream` to pick up the shared work.
The [development board](../records/README.md) ranks reviewed receipts for
integrated revisions. A PR alone does not register a contest entry.
