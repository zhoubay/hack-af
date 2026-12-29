# hack-af

**Can a community use AI to write and maintain an expert system that matches
a neural predictor?** Start with one protein sequence. Apply rules you can
read, test and revise. Produce a single backbone in PDB format.

[中文指南](README.zh-CN.md) · [Your first PR](docs/first-pr.md) · [Rules](rules/README.md) · [Leaderboard](records/README.md) · [Contribution guide](CONTRIBUTING.md)

Original hack-af code and documentation, including the project's own
evaluation kit, use the [MIT License](LICENSE.md). See [NOTICE.md](NOTICE.md)
for data, derived tables and third-party terms. Keep private data out of Git.

## Where to send changes

Start a topic branch from `origin/dev` in the official repository or
`upstream/dev` in a fork. **Open every contribution PR against
`zhoubay/hack-af:dev`.** The release PR to `main` must come from this
repository's own `dev` branch. See the [branch policy](docs/branch-policy.md).

## Ask your current agent to contribute

Use a coding agent with repository access. No global skill installation is required.

On Windows, run `.\bin\hack-af.cmd contribute plan --level auto` in PowerShell.
Native Windows supports Level 1 reviews and `.\bin\hack-af.cmd experiments list`.
See the [Windows guide](docs/windows.md)
for draft validation, research history and the Linux experiment requirements.

**Recommended · Continue an experiment**

> Follow SKILL.md in zhoubay/hack-af. Use this session for up to 30 minutes to explore one or more archived commits, starting from dev if none exist. After a privacy check, submit the complete candidate, attribution and measurement for archival even if it loses. Do not open a PR.

This authorizes disclosure of the commit including Git author metadata. For a private run ask for a local preview only. Use Linux, Docker and Harbor with the current agent. A contributor can use a fork for maintainer import. See [archive and reuse](docs/experiment-archive.md).

A contribution is one complete candidate commit. Rewrite the algorithm or edit several files together. Keep an explanation and reproducible sources. Rule IDs are optional. Each measurement has its own record. Official `exp/` tags retain unmerged versions after their branches disappear.

```sh
bin/hack-af experiments list
bin/hack-af improve --from-commit "$A" --from-commit "$B" --reference-commit "$C" --prepare-only
```

Choose full SHAs or measurement IDs. Keep only A to resume one program. B adds its own changes and C is for reading. If changes conflict, pass B as a reference and reconcile them explicitly in the sandbox. For promotion the trusted evaluator compares the proposed merge against current `dev` on all 1,000 public cases. Both versions must be fully valid and the candidate mean TM-score strictly higher. A new base or head requires a fresh check. Archiving alone opens no PR.

**Alternative · Guided task or browser review**

> Follow SKILL.md on the dev branch of zhoubay/hack-af. Choose a guided task and submit one contribution in this session with a 30-minute agent budget.

The agent chooses one way to submit. A qualifying result goes to `dev` as
a PR, including a fork and topic push if needed. Otherwise the agent shares
the findings in a comment on the matching Issue. With
only a browser or no Docker, [review a claim](docs/browser.md) and post
the evidence, stating that no new experiment ran. Your GitHub identity
will be visible. Claims and merges are separate.

For an empty directory, prepend “Make a new full clone of the dev branch of
https://github.com/zhoubay/hack-af here.” An agent with standing submission
instructions can reuse them. For a private round replace “submit one contribution”
with “keep the report local.” Without write access you get a draft and
destination. Setup and independent scoring can take additional time.

| Level | Estimate | Outcome |
| --- | --- | --- |
| 1 · Review | 5–15 min | An evidence-backed observation or question with permanent line links |
| 2 · Experiment | 15–60 min | A local experiment or replication in a full clone with Linux amd64, Python, Docker Compose and Harbor |
| 3 · Submit | 1 hour or more | Independent review and submission preflight, followed by a qualifying PR with permission |

For general requests the agent chooses Level 1 with browser-only access, a
budget of 15 minutes or less, or missing trial tools. If you require an
experiment or only accept a PR, the agent reports any blocker without
substituting a comment. These levels are independent
of the 12, 100 and 1,000 case evaluation panels.

**Private preview · Continue an earlier investigation**

> Follow SKILL.md and spend up to 30 minutes on T001 in this session. Read prior reviewed attempts first, explain what remains to test and credit the attempts you build on. Even if scores fall, prepare a private report and show me the sharing preview. Do not post it.

[First-time setup](docs/improve.md) · [Research tasks](docs/community.md) · [Research handoffs](docs/attempts.md) · [Agent instructions](SKILL.md)

When a reviewed attempt has `replay_available`, use `bin/hack-af replay inspect ID`
to verify the original patch offline. See [experiment replay](docs/replay.md)
for opt-in export and a fresh, isolated measurement, including negative results.

To inspect the queue and check readiness without starting a trial, run

```sh
bin/hack-af brief
bin/hack-af contribute plan --level auto --budget 10m
```

Use `--level 1` for a browser review or `--level 2` for experiment checks.
`--level 3` requires `--auto-pr` after the initial capability check.
The recommended prompt already covers qualifying PRs. Omitting the level keeps
the original trial checks. Experiment plans fetch the project's `dev` by
default. For a cached preview use `plan --no-fetch`. For offline kit checks use
`bin/hack-af doctor` with `--branch upstream/dev` in a fork.

### Use spare subscription quota

> Use the signed-in Codex profile on this host. Spend up to 30 minutes on
> hack-af, aiming to leave 20% of every applicable window. Stop if the quota
> or paid fallback setting is unknown. Keep the result local.

[Quota checks and recovery](docs/quota.md) are opt-in. An active request
can cross a threshold. A guaranteed reserve cannot be enforced here.

## Choose a starting point

| Goal | Start here | Result |
| --- | --- | --- |
| Improve a rule with others | [Fork and open a PR](docs/first-pr.md) | Paired feedback on 12, 100 or 1,000 development examples |
| Ask an agent to build on `dev` | [Run an improvement trial](docs/improve.md) | A tested patch and optional GitHub PR |
| Trace a rule or import a Hub trial | [Experiment history and trial import](docs/trials.md) | Offline rule changes, host review and PR links |
| See who built on your work | [Research contributions](docs/credits.md) | Contributor profiles, reviewed uses and links to downstream PRs |
| Try the task in Harbor | [Dataset](https://hub.harborframework.com/datasets/zhoubay/hack-af) · [Task](https://hub.harborframework.com/tasks/zhoubay/hack-af-backbone) | A practice reward on the first 3 of the same 1,000 examples |
| Freeze a community version | [Milestone handoff](docs/milestones.md) | A reproducible ZIP and a receipt for a `main` release |

The companion dataset is `zhoubay/hack-af@1.0.0-rc.2`. Access to the
repository, dataset and results is managed separately. You can contribute
without a Harbor account. The organizer handles blind evaluation and manual
review separately. A PR, practice run or ZIP export never registers a team
or posts a score to the private `blind-v1` board.

## How to take part

1. **Read a decision.** Read the program or use [legacy annotations](rules/README.md).
   Find its code, dependencies, source and limitations. See how the
   [V0 statistics](rules/provenance.md) were computed.
2. **Change one thing.** Build on another contributor's commit, give credit
   and explain what could get worse. AI can help write and test the rule.
   Document its role. A clear negative result helps others avoid repeating the experiment.
3. **Compare on the same inputs.** A PR tests the proposed merge against
   its parent. Review score, validity and runtime together. Contributions to
   tests, documentation and reproducibility count too.

For example, [PR #2](https://github.com/zhoubay/hack-af/pull/2) improved
mean TM-score by 0.002342 on 12 cases, lost 0.003834 on 100 and gained
0.000466 on 1,000. A small positive result can depend on which cases you try.
These are development comparisons from an open experiment.

### What a rule may use

Use readable Python and NumPy, explicit formulas, documented aggregate
statistics and bounded search. Do not include neural networks, learned weight
files, per-sequence answers, template retrieval or network calls. Explain each
table and decision in [RULES.md](submission/RULES.md). Reviewers check the
source as well as the score.

The runner calls `predict.py --input FILE --output FILE --seed INT`. Return chain
A with N, Cα, C and O for every residue in order, numbered from 1. The evaluator
checks identity and geometry, then scores fixed residue correspondence with
TM-align against AFDB v6 predictions. The references here are AF2 models.
Agreement on these examples does not establish experimental accuracy or
explain how the neural model arrived at its answer.

## Follow the project

Run `make leaderboard` from `dev` in a full clone. Open `build/history/history.html`
to follow a ranked revision to its authors and rule changes. Search by
contributor, rule, PR or commit. Each tier and execution configuration has
its own standings. Only integrated revisions with verified receipts and
all cases valid rank. Unscored contributions stay in the timeline.
[V0](records/v0.json) starts at **0.180917** with 12 of 12 valid outputs.
The [record guide](records/README.md) explains how maintainers attach results
to an integrated commit. History can be rebuilt offline without Docker.

## First five minutes

Use Linux amd64, Git, GNU Make, GNU coreutils, tar and Python 3.11+ with SQLite
`deserialize`. From a full trusted clone, one command checks the kit,
audits your working tree, runs tests and builds the offline history.

```sh
make start
```

No GPU, Docker or Harbor login is needed for this step. To verify all
780 original counts on the unchanged V0 predictor, run `make verify-v0`.
Then try [the first commit walkthrough](docs/first-pr.md). It includes a fork, a
small auditable change and a comparison with a known expected result.

## Compare predictions locally

After committing a change, use a local Linux Docker Engine and tar. The first
build needs registry, Debian and PyPI access. Fetch the latest upstream
branch before comparing. In a fork use `git fetch upstream` and set
`BASE=upstream/dev`. Build only from a trusted checkout.

```sh
make setup
make compare BASE=origin/dev CANDIDATE=HEAD TIER=quick
cat build/comparison-quick/comparison.md
make package ZIP=build/my-rule.zip
```

| Tier | Cases per version | Suggested use | GitHub trigger |
| --- | ---: | --- | --- |
| `quick` | 12 | Catch failures and get early feedback | Local or manual |
| `extended` | 100 | Check an apparent gain on the next 88 cases | Manual |
| `full` | 1,000 | Required for any `submission/` change | Automatic on predictor PRs, optional manual preview |

Change `TIER` to select another row. Set `OUT` to a fresh directory for repeat
runs. Omitting both selectors still runs 12 cases in `build/comparison`.
For local experiments, use `LIMIT=3` or any count from 1 to 1,000 instead of
`TIER`. Only the three standard sizes qualify for [records](records/README.md).

Each tier takes the first N public AFDB examples in ID order, with seed 42.
Both revisions use the same immutable image IDs. Each prediction gets a fresh offline CPU
container with 2 CPUs, 4 GiB and 120 seconds. The scorer runs separately.
Only the frozen contents of [submission/](submission/) enter the ZIP.

The final development score is the mean fixed-residue Cα TM-score, including
zeros for invalid outputs. Some examples contributed to the V0 table. The
20-case historical pilot used a different split and is excluded. Contest
entry and blind scoring are separate organizer operations.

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
prompt review. An incomplete panel, any invalid output, a tie or a loss blocks promotion.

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
| [rules/catalog.json](rules/catalog.json) | Optional legacy annotations and evidence |
| [rules/provenance.md](rules/provenance.md) | Rebuild the original statistics from public data |
| [benchmark.sha256](benchmark.sha256) | File digests for the practice kit from AF-Contest 1.0.0-rc.1 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Forks, experiments, review, attribution and rollback |
| [LICENSE.md](LICENSE.md) | MIT License for original code and documentation |
| [NOTICE.md](NOTICE.md) | License scope, data attribution and third-party notices |
| [SECURITY.md](SECURITY.md) | How to report a private issue and review untrusted changes |
