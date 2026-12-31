# Contributing a candidate commit or a maintenance change

[First PR walkthrough](docs/first-pr.md) · [中文教程](docs/first-pr.zh-CN.md) ·
[Security reports](SECURITY.md) · [MIT License](LICENSE.md) · [Third-party notices](NOTICE.md)

You can [review one claim in a browser](docs/browser.md) with repository read
access, without installing tools or creating a fork. The instructions below
cover changes submitted as PRs. To keep code without requesting a merge, use
[the experiment archive](docs/experiment-archive.md). A complete candidate can
span many files or replace the algorithm. Each measurement has its own ID.
Only share after reviewing the full commit, its Git metadata and the proposed
record. Permission to share an Issue summary is separate.

For feedback before opening a PR, use [Run on Harbor](docs/cloud.md).
Check availability in #32 and run `bin/hack-af harbor quota`. Preview the
request with `bin/hack-af harbor plan`. Quick and full each use one slot
from the same allowance. With authorization and capacity, push to a readable
topic branch and request a project-funded comparison in #32.

For the [current round](docs/rounds.md), edit `submission/` locally. Run
`bin/hack-af submit` and review its separate branch. Each experiment PR
adds one package. Only the maintainer's separate promotion PR updates
the shared predictor. Ordinary engineering PRs keep their existing route.

Use an authorized branch or fork. The [milestone guide](docs/milestones.md)
explains how to freeze a reviewed version for a contest round.
By contributing original code or documentation, you agree to license it
under the [MIT License](LICENSE.md) and confirm that you have the right to
do so. Retain existing copyright and permission notices.

For third-party material, identify its owner, source, version, changes and
redistribution terms. Document separate terms in [NOTICE.md](NOTICE.md).
Keep material with unresolved rights out of the PR.

## Choose the PR target

| Change | Source | Target | Check |
| --- | --- | --- | --- |
| Code, docs, tests, evidence and agent proposals | A topic branch in this repository or a fork | `zhoubay/hack-af:dev` | **Public paired evaluation** and **Trusted promotion workflow** |
| Release | `zhoubay/hack-af:dev` | `zhoubay/hack-af:main` | **Require dev promotion** |

Only the owner, `zhoubay`, should merge PRs into either branch.
Use a merge commit for the release so both branch histories are preserved.
A fork's branch named `dev` cannot serve as the release source. See the
[branch policy](docs/branch-policy.md) for the required repository settings.

## Coordinate before writing code

Start with `bin/hack-af brief --online` for the full record and open dev PRs.
Use `--branch upstream/dev` in a fork. Reuse of open work is encouraged.
You can submit an integrated solution while its inputs are still under review.
Preserve author and version links even when replacing an implementation.
For overlapping decisions, state whether changes are independent, complementary,
alternatives, replacements or replications. Show one test that can distinguish
the behaviors. A clean text merge cannot establish compatibility.

See [collaboration and credit](docs/collaboration.md) for selecting read-only
sources, checking earlier work and reviewing competing proposals.

- Search open PRs and `bin/hack-af experiments list`. The optional
  [proposal form](.github/ISSUE_TEMPLATE/rule.md) records your starting
  commit, other inputs, hypothesis and a way to disprove the idea.
  No rule ID allocation or particular decomposition is required.
- Small fixes can go directly to a PR. Reproductions and negative results
  are useful. For a public evaluation issue, use the
  [reproduction form](.github/ISSUE_TEMPLATE/evaluation.md).
- Keep one reviewable change per PR. A maintainer checks the white-box
  explanation, evidence, provenance and regressions. A successful workflow
  supplies evidence. It does not confer eligibility or publish a record.

## Start from another contributor's work

1. Fetch `origin/dev` from the project or `upstream/dev` in your fork.
   Record your starting commit and the source of any work you build on.
2. Create a topic branch from that commit. When incorporating an open PR, preserve
   the original commits where possible. Link the source PRs and credit each author
   for patches you adapted, including cherry-picks and squashed changes.
3. Explain the expected benefit and what could regress. If AI contributed,
   record the tool, known model version, its role and human decisions. Omit
   credentials, raw private conversations and personal details.
4. Commit the implementation and evidence. Open a PR against `dev`. Use the
   [template](.github/pull_request_template.md) even for tests or documentation.

Use your public display name and an email you are willing to publish.
Keep any `Co-authored-by` trailers with consent. The history builder reads
commit authors, co-authors and PR references. Git retains the original author
metadata even when the report omits email addresses.

Parallel ideas can change the same lines. Review the complete snapshots
and give credit to earlier work. When combining ideas, submit the combination
as a separate experiment. Never edit or remove an archived experiment.

## Keep the predictor inspectable

The entry point is `predict.py --input FILE --output FILE --seed INT` in
`submission/`. Preserve its FASTA to single-chain PDB interface and seeded
determinism. Emit chain A with N, CA, C and O for every residue in order.
The runner uses Python 3.11 and NumPy 2.2.6. The
[static checks](benchmark/evaluator/submission.py) define the import and file
allowlists. The submission budget is 1 MiB, 256 entries and eight nested directories.

Explicit formulas, interpretable aggregate statistics and search are welcome.
Do not include neural networks, trained weights, sequence-specific answers,
template lookup, embedded databases, opaque encodings, dynamic code execution
or external service calls. Keep raw training material and tests outside the ZIP.
Document the program and data sources in `submission/RULES.md`.
The [legacy catalog](rules/README.md) is optional. Maintainers review
white-box eligibility, provenance and evidence after static checks.

## Test a predictor

Author tests are optional for round submissions. The preview collects only
new or edited predictor tests. Add `--no-tests` to keep them local. If you
include tests, the project runs them against your archived program in
isolation. The shared suite still runs on the proposed merge. Promotions
keep shared tests and provenance intact. Propose a useful test or a credit
update in a [separate maintenance PR](docs/rounds.md#review-tests-and-sources-separately).

Keep `make test` offline and independent of NumPy and Docker. For tests
that import the predictor, use a standalone `tests/test_predictor_*.py`
file. Follow the [R005 example](tests/test_predictor_r005_first_block_compactness.py)
and put its discovery guard before importing NumPy or submission code.
The isolated suite requires at least one test and rejects skips.

For a trusted checkout, build the runner with `make images` and run

```sh
docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --user 65534:65534 \
  --mount "type=bind,src=$PWD,dst=/repo,readonly" --workdir /repo \
  --entrypoint python hack-af-runner:rc1 -IB tools/predictor_tests.py
```

For a PR, use the [isolated merge tests](.github/workflows/merge-tests.yml).
Never build an image from an unreviewed contribution or run its tests on the host.

## Review a change

Use a trusted checkout of the evaluator. Compare Git commits with
`make compare BASE=<base> CANDIDATE=<tip> OUT=build/run-02`. Supply the proposed
merge commit as the tip to reproduce the integrated change. For an experiment,
use its first parent as the base of a test merge. Both `make review` and
`make compare` select the nested program and frozen baseline automatically.
Check the experiment ID before reading the score. Compare one new archive at a time.
See [migration of old PRs](docs/rounds.md#migrate-a-direct-predictor-pr).
Each comparison
records both content digests and commit IDs. Changes to the catalog, tests or
project documentation can keep the same submission hash. Changing
`submission/RULES.md` changes the hash even if predictions remain identical.

Preserve co-author trailers and PR numbers in the final Git history. The
[development timeline](records/README.md) follows the first parent and also
credits newly integrated side-branch authors. Maintainers review evidence
separately after a merge. Do not edit or delete an earlier receipt.

Review the full Git diff in addition to the rule diff. Inspect assumptions,
table provenance, individual regressions, timing variability and tests. Accept
maintenance changes on their own merits. A higher mean by itself does not
qualify a record. A lower mean is a reason to investigate trade-offs.

## Request a larger comparison

Before opening a PR, check [#32 and the sponsored guide](docs/cloud.md#choose-a-panel)
for full availability. Use `bin/hack-af harbor plan --tier full` to preview a direct
candidate comparison. It does not require an earlier score or an open PR.

**Public paired evaluation** measures the experimental program against
the opening baseline on 1,000 public cases. Both sides must be entirely
valid. Any score change qualifies for archival after review. The selected
experiment needs a new Full comparison against current `dev` for promotion.
It must be strictly better by unrounded mean fixed TM-score.

All files in `submission/` count, including `RULES.md`. An engineering PR
outside the predictor and experiment directories skips paired predictions.
Keep evaluator and workflow changes separate from experiments, rounds and
promotions. For an additional advisory comparison, follow these steps.

1. Open **Actions → hack-af · Compare public predictions → Run workflow**.
   Select `dev`, enter the open PR number under `pr_number`, then choose
   `quick`, `extended` or `full` under `tier`. GitHub enables [manual runs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)
   once the workflow is on the default branch.
2. Check the base and proposed merge commits in the summary. The manual job
   checks the live `dev` branch against the dispatched commit. An older PR
   can report an earlier base. The actual merge must still have the dispatched
   commit and the PR head as its two parents, in that order. If `dev` advances,
   start a new **Run workflow** on `dev`. If GitHub is still calculating the
   merge after the automatic retries, wait for the PR page to finish updating.
   If the preview still has stale parents, ask the author to merge the latest
   `upstream/dev` into the topic branch. Check the new diff and both parents
   before launching a fresh run. Keep the parent validation enabled.
3. Download the artifact for this PR, tier and merge SHA. Review the aggregate
   and added cases in `comparison.md`, then use `comparison.json` for the
   individual pairs. Keep the JSON with the review before artifacts expire.
   A later push can supersede a manual result even if that run passed.
4. After integration, follow the [record guide](records/README.md). A larger
   run provides context for its smaller prefixes. Register only the tier
   actually requested, using its own score and configuration.

Allow for 200 predictions at the extended tier and 2,000 at the full tier.
The comparison job has a 350-minute limit. An unusually slow program can exceed a job budget even when individual
predictions finish within 120 seconds. An interrupted run has no complete
score. Retain the failure log and rerun on a suitable host.

## Operating the PR workflow

Use ephemeral GitHub-hosted Linux runners with read-only repository permission.
Keep organizer secrets, private databases and the Docker socket of the evaluation
server away from PR jobs. The supplied workflow uses `pull_request`, checks out
the trusted base and proposed merge separately, and executes the base branch's
tests, tools and image builds. Candidate predictor code runs inside Docker.
Candidate test files and changes to the evaluator require separate maintainer
review in isolation. Avoid running a contributor's Makefile on the organizer host.

Before opening the repository, appoint reviewers for `records/`, `.github/`, `benchmark/`,
`benchmark.sha256`, `bin/`, `improve/`, `tests/` and `tools/`. Check the live repository
settings against the [branch policy](docs/branch-policy.md). Configure approval
for external workflows and check workflow changes before allowing a run.

Use only the public development scores in a PR. Do not request a hidden score
for every patch. The organizer separately selects frozen milestones and manages
official results. No Harbor credentials or provider API keys belong in CI.
