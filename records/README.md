# Development records and leaderboards

The [public leaderboard](https://zhoubay.github.io/hack-af/) shows the full,
extended and quick panels. Each push to `dev` runs the
[history workflow](https://github.com/zhoubay/hack-af/actions/workflows/history.yml).
It verifies the committed measurements and publishes a standalone page from
`leaderboard.json`. The seven detailed reports stay in the Actions artifact.
The record card and each row link contributors to their GitHub profiles and
PR numbers to the corresponding pull requests. A PR link requires repository
access. These credits identify the evaluated revision. They do not imply
that a particular change improved the score. A new push refreshes the
snapshot without running new predictions or registering scores.

Pages resolves public GitHub accounts for authors and co-authors of the
commits introduced by a merge, excluding the merge itself. For a direct
commit it uses that commit's authors. Each account appears once per revision.
The public profile name falls back to the login. Unmatched Git names, email
addresses and commit messages stay off the page. If a lookup fails, existing
credits and PR links remain available. A dash means no public credit or PR.

For a correction or a historical import, use [leaderboard-profiles.json](leaderboard-profiles.json).
Key the complete list of public names and logins by the full integrated
revision ID. Verify the accounts against the original work before merging.
A null login gives a plain label such as the original bootstrap credit.
These entries replace automatic lookup only for the specified revision.

To preview locally with the checked-in credits, run `make history` and then
`python3 -IB tools/leaderboard_page.py build/history/leaderboard.json > build/index.html`.
For automatic lookups, add `--github` before the redirection in a trusted
checkout with a read-only `GH_TOKEN`. The page itself makes no API calls.
To republish, run the history workflow on the current protected `dev` branch.
Keep GitHub Pages set to GitHub Actions with the `github-pages` environment
restricted to `dev`.

The initial reference panel uses [pinned settings](full-panel.json) for all 1,000 cases,
ID `dev1000-c11379833b6d`. Its [baseline receipt](evidence/d85b1065d9dfb53b1c4c43c8c7380ede51db0224.1000.json)
comes from the **base** side of [Actions run 52442875702](https://github.com/zhoubay/hack-af/actions/runs/52442875702).
The score is 0.1908349. This registers only the integrated base. Candidate
measurements are available for research even before a promotion decision.

`leaderboard.json.record_board` distinguishes the tip, a prior matching source,
the baseline, the best score and later records. `delta_vs_parent` compares two
registered scores when both exist. Only `paired_parent` confirms a shared
report. `delta_vs_prior_best` is relative to the earlier record on this panel.
The CLI reads a fetched local dev ref. Rebuild the Linux history for a full audit.
If the exact runner or scorer images cannot be reused, keep the old series,
register a fresh baseline on a new configuration and change the settings and
their reviewed fingerprint in `tools/record_board.py` together. Never pool series.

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

## Register a Full promotion

The headline shows the latest registered predictor promotion in the first-parent
history of `dev`. Each row compares the two sides of a single Full run. Rebuilt
runner and scorer images can have different IDs even on consecutive promotions.
Keep each configuration's rankings separate. The original reference panel
remains available under `record_board.best`. Read `record_board.latest_promotion`
for the latest pair, or `promotions` in the leaderboard JSON for the whole sequence.

After a predictor merge, the maintainer's scheduled client checks for missing
receipts and opens a separate PR using the repository's dedicated GitHub App.
It runs outside GitHub Actions and requires the maintainer's machine to be online.
It never merges. The owner reviews the registration PR and its source run.
The usual push to `dev` publishes the updated standings. Maintenance changes
and existing registrations require no new measurements.

For a manual import, verify the merged PR, the successful `pull_request`
run of `compare.yml` and its promotion-full artifact. Use the most recent
successful check before integration that matches both Git parents. Verify the
artifact digest and the test merge named in the artifact. Download the original
`comparison.json` within the 30-day retention period. A missing or mismatched
report needs maintainer review. Never substitute a manual run or a rounded
score from a PR description.

From a trusted Linux checkout and a new topic branch based on current `dev`,
run the importer with the integrated merge ID, PR number and verified run
metadata. For example, the source for [#35](https://github.com/zhoubay/hack-af/pull/35)
was [run 52479377128](https://github.com/zhoubay/hack-af/actions/runs/52479377128).

```bash
python3 -IB tools/promotions.py --revision 3a00dcc8b84d1a58895b96132cf5a8aaf2d9c195 \
  --pr 35 --run 52479377128 --attempt 1 --report /path/to/comparison.json
```

The importer verifies both submissions, all 1,000 cases on each side,
the promotion gate and a strict paired gain. It writes the candidate to
`records/evidence/<merge>.1000.json` and the paired base and run metadata
to `records/promotions/<merge>.json`. The latter preserves the exact base
in this run even when the base already has a receipt on another configuration.
The base is used only for the paired comparison. Both receipts must have
the same report digest and identical settings. Rebuild with `make history`
after committing the files and inspect the score and attribution before review.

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
