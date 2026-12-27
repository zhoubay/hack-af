# hack-af

Can people and AI assistants build a readable expert system that keeps improving
as new contributors take over? Start with an existing Git revision, change a
rule and compare it against its parent on the same public examples.

[中文指南](README.zh-CN.md) · [Contribute](CONTRIBUTING.md) · [Rule catalog](rules/README.md) · [Record history](records/README.md) · [V0 evidence](records/v0.json)

hack-af is a private community project for white-box protein backbone prediction.
The `v0` tag preserves the original predictor and its provenance. The repository
includes an independent copy of the public practice evaluator. A PR contributes
to the shared implementation. Organizers handle official contest entries and
blind scoring separately.

## Follow the project

In a full clone, run `make history` and open `build/history/history.html`.
Search by contributor, rule, PR or commit. Each panel shows only results from
the same public cases and execution settings. V0 starts at **0.180917** with
12 of 12 valid outputs. Unscored contributions remain visible.
The [record guide](records/README.md) explains how maintainers attach results
to an integrated commit. History can be rebuilt offline without Docker.

## First five minutes

Use Linux amd64, Git, GNU Make, Python 3.11+ with SQLite and GNU coreutils.
Run host commands only in your own trusted checkout. You can audit V0 and
review two commits without a model, GPU, Docker, network or Harbor login.

```sh
make check test
git switch -c my-rule main
# Edit submission/ and rules/catalog.json. Add a regression test.
make check test
git add submission rules tests
git commit -m "Explain the rule change and its expected effect"
make review BASE=main CANDIDATE=HEAD OUT=build/review-01
```

`check` and `package` read the working tree. `review` and `compare` read **commits**.
Commit your changes first. Use a new output directory for each run.
For a fork, use the fetched upstream branch as the base. To integrate someone
else's patch, start a branch from their commit or merge their branch and retain
their attribution.

To verify the original submission fingerprints and rebuild the V0 table,
use a separate worktree at the `v0` tag. Choose an unused directory.

```sh
git worktree add --detach ../hack-af-v0 refs/tags/v0
make -C ../hack-af-v0 verify-v0
git worktree remove ../hack-af-v0
```

## Compare predictions locally

The first build uses a local Linux Docker Engine with registry, Debian and PyPI
access. Keep the development archive and scorer unchanged. No account or
organizer service is used at inference time.

```sh
make setup
make compare BASE=main CANDIDATE=HEAD TIER=quick
cat build/comparison-quick/comparison.md
make package ZIP=build/my-rule.zip
```

| Tier | Cases per version | Suggested use | GitHub trigger |
| --- | ---: | --- | --- |
| `quick` | 12 | Catch failures and get early feedback | Automatic on PRs targeting main |
| `extended` | 100 | Check an apparent gain on the next 88 cases | Manual |
| `full` | 1,000 | Review a milestone on all public development cases | Manual |

Change `TIER` to select another row. Set `OUT` to a fresh directory for repeat
runs. Omitting both selectors still runs 12 cases in `build/comparison`.
For local experiments, use `LIMIT=3` or any count from 1 to 1,000 instead of
`TIER`. Only the three standard sizes qualify for [records](records/README.md).

Each tier takes the first N public AFDB examples in ID order, with seed 42.
Both revisions use the same immutable image IDs. Each prediction gets a fresh offline CPU
container with 2 CPUs, 4 GiB and 120 seconds. The scorer runs separately.
Only the frozen contents of [submission/](submission/) enter the ZIP.

The mean fixed-residue Cα TM-score measures agreement with AF2 references.
Invalid predictions score zero. Public examples may overlap the inputs to the
V0 table. Results are development feedback and cannot establish experimental
accuracy or generalization. The historical pilot used a different set of 20
examples. Its score is excluded from these comparisons.

## What reviewers see

The [PR workflow](.github/workflows/compare.yml) evaluates the proposed merge
against its exact base. The run summary includes both commit IDs, submission
digests, changed rule IDs, mean score, valid rate, median runtime, wins, ties,
losses and validity regressions. The JSON report adds per-case differences,
merge parents, archive and catalog digests and the execution settings.

Read **Where the change comes from** on larger runs. A full comparison runs
each side once on 1,000 inputs. It reports the first 12, first 100 and all
1,000 scores, plus the disjoint additions at ranks 13–100 and 101–1,000.
The three totals overlap. Look for gains that reverse on the added cases.
The JSON fields `tier` and `breakdown` describe the same views. Mixed directions
prompt review, and the original validity checks still determine the exit code.

To request a larger run, see the [maintainer steps](CONTRIBUTING.md#request-a-larger-comparison).

A failed comparison keeps its completed report when possible. Exit code 1
means a previously valid case failed or one run had no valid output. Exit code 2
means validation or infrastructure failed. Lower nonzero scores remain visible
for review. Tests and documentation can be valuable even with unchanged scores.
No job publishes a blind result, writes to a PR or merges code.

## Files worth reading

| Path | Purpose |
| --- | --- |
| [submission/RULES.md](submission/RULES.md) | Executable predictor's assumptions, formulas and limitations |
| [rules/catalog.json](rules/catalog.json) | Stable rule IDs, code symbols, dependencies and evidence |
| [rules/provenance.md](rules/provenance.md) | Rebuild the original statistics from public data |
| [benchmark.sha256](benchmark.sha256) | File digests for the practice kit from AF-Contest 1.0.0-rc.1 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Forks, experiments, review, attribution and rollback |
| [LICENSE.md](LICENSE.md) | Distribution status and third-party notices |
