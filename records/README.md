# Development records and leaderboards

A contribution is an integrated Git revision. A performance record is a reviewed
measurement that improves on every earlier eligible score in its own panel.
Documentation, tests and maintenance stay visible even without measurements.

[Research attempts](../docs/attempts.md) have their own review and citation
history. Use `bin/hack-af history --task T001` to trace credit for negative
results, replications and follow-up work. Browser reviews have their own
`static_reviews` count and can be cited by experiments. These reports never change ranks.

## Build the reports

In a full Linux clone, check out the latest `dev` and run `make history`.
This verifies the public kit, reads committed Git objects from `HEAD` and
writes seven files in `build/history/`. The development timeline follows
`dev` through its first parents. A release merge on `main` has a different
first-parent history.

| File | Use |
| --- | --- |
| `contributors.html` | Search [research profiles](../docs/credits.md) and follow a finding to earlier sources or later PRs. |
| `contributors.json` | Reuse the reviewed role decisions, citation reasons and distinct counts across tasks. |
| `leaderboard.md` | Read standings by tier and configuration. Follow a revision link to its contribution in the timeline. |
| `leaderboard.json` | Reuse ranks, validity counts, full revision IDs, receipt digests and exact panel settings. |
| `history.html` | Open offline. Search for a contributor, PR, rule ID or commit, and switch between performance panels. |
| `history.md` | Review milestones and every integrated change in a text diff. |
| `history.json` | Inspect full commit IDs, parents, contributor credits, source and catalog hashes, changes to rules, measurements and panel settings. |

The output is regenerated. Keep your own notes elsewhere. No Docker, online
account or hidden targets are needed. A shallow clone cannot prove ancestry.
Use `git fetch --unshallow` from your configured source if necessary.

## Read the standings

Each table ranks revisions on one public development panel. Even within a
tier, different runner or scorer image IDs create separate tables. Each row
credits the contributors to the integrated revision. Only measurements with
committed, validated receipts appear. An open PR's comparison stays in its
own review until integration and publication of a receipt.

- A revision needs valid predictions on every case to rank. Other measurements
  appear below the ranked entries with their valid counts. An empty tier has
  no measurements yet.
- Higher mean fixed TM-score wins. Scores within `1e-12` of the highest score
  at a rank share the rank, so two leaders are followed by rank 3. Equal
  scores keep integration order. The table displays six decimals and ranks
  using full precision.
- The case count and per-prediction timeout describe the evaluation budget.
  For measured runtime, check the original paired comparison. Receipts omit
  timing data.

In `leaderboard.json`, `measured_count` counts integrated revisions with at
least one measurement. Read `tiers[].panels[].rows` for the rankings. A
`null` rank marks a partially or wholly invalid run. A panel without a ranked
revision has a `null` best score. Use `commit` and the tier to locate the
receipt below and compare its `receipt_sha256` field with the row. The
`measured_commit` may be a temporary merge tested before integration.

## Trace a contribution

Follow the first parent from the branch tip. A merge counts once and includes
authors from newly integrated commits and Git co-author trailers. Squashed
changes need explicit credits in their final commit. Use a merge subject,
a squash subject ending in `(#42)`, or a trailer such as `PR: #42, #43`.
Display names are taken from Git metadata. Email fields are omitted.
Write public-safe commit subjects and names.

Use `submission_changed` to identify edits to any file inside the packaged
submission. Review the complete patch. The optional `catalog_status` is
`indexed`, `stale` for inherited annotations that no longer match, or `absent`
when no catalog was supplied. The SHA-256 field is `null` only for absence.
Rule changes compare entries and registered symbols across indexed revisions.
Missing or outdated annotations give an empty rule diff.

## Choose a development tier

Each tier uses a prefix of the same public cases ordered by ID. The prefixes
overlap. Check the results on the additional cases when reviewing a gain.

| Tier | Public cases | When to use it | Receipt in `records/evidence/` |
| --- | ---: | --- | --- |
| `quick` | 12 | Get early feedback on a PR | `<revision>.json` |
| `extended` | 100 | Check whether a change holds on the next 88 cases | `<revision>.100.json` |
| `full` | 1,000 | Verify a predictor change against the current development baseline before promotion | `<revision>.1000.json` |

One commit can have all three receipts. Each report contributes only its
complete panel. For example, a full report can show the first 12 cases in
its summary, but only a separate quick comparison can produce a quick receipt.
The timeline shows the contribution once, with a separate chart for each
panel. In `history.json`, read `versions[].evaluations` for all measurements.
Legacy score fields on each version mirror the smallest available panel.

## Record an integrated version

Maintainers first review the code, attribution and provenance of the result.
Use a trusted comparison artifact, or rerun the comparison in a trusted checkout
with a fixed pair of local Docker images. Create a topic branch at the
reviewed `dev` tip. The following commands assume that commit is the current
`HEAD` and its first parent is the comparison base.
Choose one tier at a time. Use a fresh output directory for each run.

```bash
revision=$(git rev-parse HEAD)
tier=quick
out="build/$revision-$tier"
make compare BASE="$revision^1" CANDIDATE="$revision" TIER="$tier" OUT="$out"
cat "$out/comparison.md"
```

After review, import the report using the same shell variables. To add
another tier for the same revision, keep `revision` fixed and repeat from
the `tier` assignment with `tier=extended` or `tier=full`.

```bash
make record REVISION="$revision" REPORT="$out/comparison.json"
case "$tier" in
  quick)    git add "records/evidence/$revision.json" ;;
  extended) git add "records/evidence/$revision.100.json" ;;
  full)     git add "records/evidence/$revision.1000.json" ;;
esac
git diff --cached -- records/evidence
```

Check the selected version and report before committing. Open a separate
PR from the topic branch to `dev` for this receipt.

```bash
git commit -m "Record the reviewed public comparison for $revision"
make history
```

The record command writes one proposed receipt and never commits it.
The history command reads committed receipts only. Importing the same file
twice is harmless. Each revision can have only one receipt per tier. Only earlier
first-parent commits are eligible. Changes or deletions to earlier evidence
cause validation to fail. Use a new revision for a fresh measurement.

### Reusing the PR artifact

Use the `comparison.json` from a verified run and the **integrated** commit ID
as `REVISION`. Only the selected side of the comparison is retained. The
candidate must be compared against its integrated first parent. The final
commit and a CI-generated merge may have different hashes. Their submission,
ZIP and catalog digests must all match. A two-parent integration must also
match the exact PR parents. A squash can reuse the merge result if its parent
matches the tested base. If the base changed, rerun the comparison.
For an initial baseline, `SIDE=base` accepts only the exact measured base commit.

The importer verifies the full ordered list of IDs and lengths for the declared
case count. Older reports without a tier name still work at standard sizes.
An explicit tier must agree with the count. The receipt stores the SHA-256 of
the original report, the source hashes, the measurement settings and the
selected public scores. Its case rows are ordered tuples of ID, length,
status and score. Keep the original run for audit.
Hashes establish consistency. They do not authenticate a submitter or prove
that the reported run occurred. Review changes to `records/evidence/`, the
workflows and the tooling as trusted maintainer operations.

## What counts as a record

- Use a 12-, 100- or 1,000-case panel with the pinned development snapshot,
  seed 42 and 120-second timeout. Other sample sizes, the old 20-case
  pilot and private results are excluded.
- Compare only identical panel sizes and settings, including both Docker image IDs.
  Rebuilding the images on unrelated runners can start a separate panel.
  Use the same retained images for continuous comparisons. Each panel has its
  own baseline and record sequence.
- The first fully valid result in a panel is baseline #0. A fully valid mean
  exceeding the previous best by more than 1e-12 sets a record. A tie,
  a recovery below the best, or a run with failed predictions stays visible
  as an evaluation. Scores use all cases, with failed cases worth zero.
  These development labels have no effect on the official contest ranking.
- The delta is measured against the prior best. Unscored commits never inherit
  a parent's score. Backfilling a past measurement can renumber later records.
  Cite the full Git commit as the permanent identifier.

The [first measured submission](evidence/75430feeb922d4b673bf653c09be604d13a58257.json)
is the original import behind V0. Its independent 12-case comparison on the
development set scored 0.180917. The later V0 tooling commit preserved the
same predictor. The [historical pilot](v0.json) used a different sample.
