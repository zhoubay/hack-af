# Contributing a rule or a maintenance change

## Start from another contributor's work

1. Fetch the upstream project or a collaborator's branch. Record the commit you used.
2. Create a topic branch from that commit. When incorporating an open PR, preserve
   the original commits where possible. Link the source PRs and credit each author
   for patches you adapted, including cherry-picks and squashed changes.
3. Explain the expected benefit and what could regress. If AI contributed,
   record the tool, known model version, its role and human decisions. Omit
   credentials, raw private conversations and personal details.
4. Commit the implementation and evidence. Open a PR against `main`. Use the
   [template](.github/pull_request_template.md) even for tests or documentation.

Parallel ideas can live on separate branches. A rule that works alone can
interact badly with another rule. Refresh the proposed merge and rerun the
comparison when the base changes. Review the combined diff and give credit
to the earlier work. Use a follow-up revert commit to roll back a bad change
without rewriting shared history.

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
For each rule follow the [catalog guide](rules/README.md). A static pass does
not establish white-box eligibility. Maintainers review code and evidence.

## Review a change

Use a trusted checkout of the evaluator. Compare Git commits with
`make compare BASE=<base> CANDIDATE=<tip> OUT=build/run-02`. Supply the proposed
merge commit as the tip to reproduce the integrated change. Each comparison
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

Every PR targeting `main` gets the quick comparison. For a rule change, we
recommend checking the extended panel before accepting a performance claim.
Use the full development set for milestones. A quick gain can disappear on
the next 88 or 900 examples. Each dispatch runs both versions from scratch.

1. Open **Actions → hack-af · Compare public predictions → Run workflow**.
   Select `main`, enter the open PR number under `pr_number`, then choose
   `extended` or `full` under `tier`. GitHub enables [manual runs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)
   once the workflow is on the default branch.
2. Check the base and proposed merge commits in the summary. The manual job
   checks the live `main` branch against the dispatched commit. An older PR
   can report an earlier base. The actual merge must still have the dispatched
   commit and the PR head as its two parents, in that order. If `main` advances,
   start a new **Run workflow** on `main`. If GitHub is still calculating the
   merge after the automatic retries, wait for the PR page to finish updating.
3. Download the artifact for this PR, tier and merge SHA. Review the aggregate
   and added cases in `comparison.md`, then use `comparison.json` for the
   individual pairs. Keep the JSON with the review before artifacts expire.
   A later push can supersede a manual result even if that run passed.
4. After integration, follow the [record guide](records/README.md). A larger
   run provides context for its smaller prefixes. Register only the tier
   actually requested, using its own score and configuration.

Allow for 200 predictions at the extended tier and 2,000 at the full tier.
Job budgets are 80, 150 and 350 minutes respectively for quick, extended and
full. An unusually slow program can exceed a job budget even when individual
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
`benchmark.sha256`, `tests/` and `tools/`. Require an up-to-date branch, review
and the **Public paired evaluation** check on `main`. Configure approval for
external workflows and check workflow changes before allowing a run. No such
remote policies are installed by this local repository.

Use only the public development scores in a PR. Do not request a hidden score
for every patch. The organizer separately selects frozen milestones and manages
official results. No Harbor credentials or provider API keys belong in CI.
