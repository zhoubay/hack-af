# Explore a predictor commit with Harbor

[中文指南](improve.zh-CN.md)

For a read-only contribution, follow the [browser guide](browser.md). A
trusted local checkout can also suggest a level with
`bin/hack-af contribute plan --level auto --budget 30m`. Submit a static
review as a comment on the matching Issue for a standard submission round.
Use the steps below for an actual trial.

By default, choose your own question. A candidate can adjust one decision,
combine earlier work or replace the complete predictor. Keep the CLI and
explain the logic and data sources in `submission/RULES.md`. Rule IDs and the
[catalog](../rules/README.md) are optional. The trusted host pins `dev` as
the comparison baseline. You can start from an archived commit even when
it never reached `dev`.

Open experiments include the [research prompt](../improve/prompt.md) and
[exploration skill](../improve/explore-policy/SKILL.md). Pair recurring
failures with similar successes, test competing decisions and keep per-case
evidence through ablation. Replications and read-only audits retain their
assigned goals.

Use the [experiment archive](experiment-archive.md) to share reusable commits,
including ties, negative results and failures with recoverable code. Automatic
PRs require a gain on the full development panel. A reviewer still checks
the evidence, white-box design and provenance before merging.

Already have a trial UUID? [Import the trial, inspect earlier experiments and find its PR](trials.md).

Already set up? [Use the current session shortcut](#current-session-shortcut).

## 1. Choose a baseline

Use a trusted full clone on Linux amd64. The local tools use Git, GNU
coreutils and Python 3.11+ with SQLite `deserialize`. With repository access
you can start directly from the project.

```bash
git clone --branch dev git@github.com:zhoubay/hack-af.git
cd hack-af
branch=origin/dev
```

**Using your own fork?** In your existing clone, run this instead. Skip
`remote add` if you already configured the project as `upstream`.

```bash
git remote add upstream git@github.com:zhoubay/hack-af.git
git fetch upstream
branch=upstream/dev
```

In a fork, check that your tools match the trusted upstream checkout. You can
run the commands below from a clean topic branch based on `upstream/dev`.

From either clone, check the cached branch and the public kit, then prepare
a snapshot. This works offline, without Docker, Harbor or any API key.

```bash
export PATH="$PWD/bin:$PATH"
hack-af doctor --branch "$branch"
hack-af improve --branch "$branch" --no-fetch --prepare-only --out build/start
cat build/start/hack-af-improve/environment/base.json
```

Check that `base_commit` matches the SHA printed by `doctor`. Use a new
output directory for each run. Subsequent commands refresh the remote branch
unless you specify `--no-fetch`. Add `--base <full-commit-id>` to stop if
the selected branch has moved. Use `--branch dev` for a local branch.
`--main` remains an alias for `--branch`. The doctor and local trial tools can
read `main` for historical reproduction. PR preflight and publication require
a `dev` baseline.

Each [Harbor Hub task](https://hub.harborframework.com/tasks/zhoubay/hack-af-improve)
revision is fixed. For example, `@1` replays `7e23f76`. Use the tag for your
fetched `dev` commit to avoid starting a paid trial from a stale baseline.

```bash
base=$(git rev-parse "$branch") &&
harbor run --task "zhoubay/hack-af-improve@0.1.0-g$base" --agent oracle --dry-run --skip-credential-checks
```

If that tag is missing or inaccessible, build locally as above.
[Maintainer instructions](hub-sync.md) describe automatic publication and recovery.

The trusted CLI checkout supplies task code and the checksum-verified kit.
The selected commit supplies the predictor, optional catalog, selected documentation
and reserved test names. The snapshot includes filtered first-parent history
and reviewed experiments. It excludes uncommitted edits, raw Git history
and Git author details. Reviewed summaries can carry GitHub attribution.
The published Hub package is a fixed snapshot. It cannot read fresh tags,
select new archive entries over the network or publish to GitHub.

### Choose archived inputs on the trusted host

With upstream read access and a GitHub token on the host, use
`bin/hack-af experiments list`. Set `A`, `B` and `C` to distinct archived
commit SHAs or record IDs. A record ID identifies one specific measurement.

```bash
bin/hack-af improve --branch "$branch" --from-commit "$A" --from-commit "$B" \
    --reference-commit "$C" --prepare-only --out build/combined
cat build/combined/hack-af-improve/environment/research/selection.json
```

The first `--from-commit` supplies the working predictor. Each later `--from-commit`
applies its changes relative to its own parent, in order. A conflict stops
preparation. To resolve it yourself, use one starting commit and pass the
others as `--reference-commit`. These inputs are available for inspection
under `/opt/research/<SHA>/` without changing the working predictor. Select
up to eight distinct commits across both flags for one new local trial.
Treat their contents as untrusted. Only `/opt/base` supplies the official
comparison side. These selections apply to a locally built task.

## 2. Check the trial environment

Use a local Linux Docker daemon with Compose v2 or later, GNU Make and tar.
Skip the virtual environment steps if you already have Harbor. The tested
Harbor 0.31.0 package requires Python 3.12+ to install. Substitute your
installed version for `python3.12` below. The first build downloads packages
and images.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install 'harbor==0.31.0'
make setup
hack-af doctor --branch "$branch" --trial
hack-af improve --branch "$branch" --agent oracle --out build/control
cat build/control/review/review.md
```

`--trial` checks the Harbor CLI, configured Docker service and default
local images. It does not authenticate to a model or GitHub. The oracle
submits the unchanged program. Expect 1,000 valid pairs, all tied and zero
reward. If results differ, inspect the trial logs before spending model
credits.

The check does not test bind mounts or network isolation. If Harbor reports
`network_mode='no-network' is not supported`, check access to Harbor's network
probe image and kernel support on the Docker engine. Keep the isolation
policy in place. A remote Docker daemon must see the
checkout, output and temporary directories at identical absolute paths.

## Current session shortcut

Once steps 1 and 2 are complete, give your agent a [single prompt](../README.md#ask-your-current-agent-to-contribute).
It can read [SKILL.md](../SKILL.md) directly. The controller uses the
same Linux user for the whole round and keeps the local process running
between commands. No second terminal or paid model API is needed.

```bash
bin/hack-af contribute plan --budget 30m
bin/hack-af contribute start --budget 30m
```

Planning and starting each fetch the official `dev`. In a fork you can
pin the remote name with `--branch upstream/dev`. Open experiments have
`task: null` and no assigned Issue. Carry any selected `--from-commit` and
`--reference-commit` options through both commands. The plan checks the
option format. The host retrieves and verifies archived inputs at startup.

For [guided work](community.md), read `bin/hack-af brief`. Add either
`--guided` for the board suggestion or `--task T001` for a specific topic to
both commands. Add `--online` to consult live board activity with authorized
GitHub read access. T003 is a read-only audit. It cannot replace the starting
predictor or submit a PR. A claim is always separate.

New `contribute` and `improve` experiments default to Full, with 1,000 public
cases in ID order and seed 42. Feedback, the separate verifier and the
independent host review use the selected tier. For a 12-case diagnostic,
pass `--tier quick` to both plan and start. The lower-level `improve`
command also supports `--tier extended` for 100 cases.

The commands above keep results local. Only with publication permission,
include `--auto-pr` in both plan and start. Both commands verify the open
round on the pinned `dev` before GitHub preflight. This option requires Full.
**A qualifying change
may be published as soon as verification finishes.** Step 5 describes what
GitHub receives and the conditions for publication. For manual review first,
leave off `--auto-pr` and use steps 4 and 5 later.

Use the returned `run` ID in place of `RUN`. To reconnect after a client
interruption, use `bin/hack-af contribute list` and check the original
budget, tier and publication setting with `bin/hack-af contribute status RUN`.
While `ready`, the agent calls `bin/hack-af contribute task RUN` and works
through `bin/hack-af contribute exec RUN` on stdin. The agent then runs
`bin/hack-af contribute finish RUN` to pack and close the submission, and
polls status during review. This command handles both finish operations
described in step 3. Use `bin/hack-af contribute status RUN --online` to
check a confirmed PR. If publication is uncertain, check GitHub before
retrying. For the file paths below, set `trial=build/contributions/RUN/trial`
with the actual run ID.

After an open experiment, read `$trial/review/review.md` and inspect the
patch. If you have permission to share the code, preview the
[archive record](experiment-archive.md#preview-a-contribution) with
`bin/hack-af experiments publish --review "$trial/review" --author "$LOGIN" --via-fork --show-patch`.
Use an existing direct fork, or omit `--via-fork` if authorized to write
upstream tags. Publication requires a separate confirmation of the exact
preview. A PR request alone does not authorize archival. The Issue-based
`contribute report`, `share` and `export` commands require a guided task.

## 3. Control a session manually or use another model

For autonomous experiments, configure the provider on the host and set
`MODEL` to its provider/model identifier. For example, `openai/…` models
use `OPENAI_API_KEY`. Keep credentials out of the model name. The default
agent is Terminus 2. Model usage is billed by your provider. Check permission
to share private code and tool output with that service before starting.
Use `--dry-run` to inspect the Harbor configuration without model calls or
credential validation.

```bash
unset trial local_trial
hack-af improve --branch "$branch" --agent terminus-2 --model "$MODEL" --budget 2h --out build/try1 && trial=build/try1
```

For manual control of a supervised session, use the lower-level tools in the
first terminal. Wait for `build/live/session/agent.sock`.

```bash
unset trial local_trial
hack-af improve --branch "$branch" --agent session --budget 2h --out build/live && trial=build/live
```

In a second terminal under the same Linux user, read the instructions and
pass shell commands on stdin. Only the task, container commands and the
finish operation are available in the manual flow. The supervised controller also uses an idempotent pack operation so it can retry on a lost acknowledgment. Use a trusted controller. Never type
credentials into the session. The direct feedback command below can run for
up to 1,200 seconds within the agent budget. Other commands, including shell
pipelines, keep the 240-second limit. A conflicting `--limit` is rejected.

```bash
python3 -IB tools/session_client.py build/live/session task
printf '%s\n' 'cd /app/repo && cat submission/RULES.md' | python3 -IB tools/session_client.py build/live/session exec
```

Keep using `exec` to edit and test the predictor inside the container. After
`python /opt/af/finish.py` succeeds there, close the session on the host
with `python3 -IB tools/session_client.py build/live/session finish`.
Closing triggers verification.

### Inspect the outcome

The agent edits `/app/repo`, with the frozen baseline at `/opt/base`.
Run `python -B /opt/af/feedback.py > /tmp/comparison.json` inside the
container to use the panel in `/opt/af/base.json`. Inspect the signed changes
and keep each comparison under a separate filename before the next run.
The agent and verifier use disconnected runtime environments. Only public
AFDB v6 development examples enter the task.

| File under the run directory | What to check |
| --- | --- |
| `hack-af-improve/environment/base.json` | Commit, tier, predictor and data fingerprints |
| `jobs/*/*/artifacts/app/proposal/` | Proposed predictor, rationale, experiment log, ablation and base ID, plus any catalog or new tests |
| `jobs/*/*/verifier/improvement.json` | Separate Harbor rerun on the selected panel, seed 42 |
| `review/review.md` | Host score change, validity, regressions, runtime, size and publication decision |
| `review/comparison/comparison.json` | Host Docker settings, submission fingerprints and paired evidence |
| `review/changes.patch` and `review/candidate.bundle` | Exact patch and incremental Git bundle relative to the recorded parent |
| `run.json` | Per-round lineage, outcome and any PR link |

Harbor rewards the positive part of the mean fixed-residue TM-score change
only when both versions are fully valid. Ties, regressions and invalid
proposals earn zero. An infrastructure failure is an incomplete trial.
The host reruns the original Runner and Scorer on the chosen public panel.
A zero reward can hide a regression. Inspect the signed delta and individual
cases. The agent's notes and tests require review. Never run untrusted tests
or predictor code directly on the host.

## 4. Recheck the same proposal

Inspect the patch and rationale. In Bash, set `trial` to the output
directory of a single successful run, as in step 3. Use the whole local
trial directory to keep the original job and trial IDs and lock digest
through review and submission. Resolve ambiguous matches before proceeding.
If only the proposal survives, `improve --proposal` cannot establish the
original trial identity.

```bash
unset local_trial
matches=("${trial:?Select a successful run from step 3}"/jobs/*/*/result.json)
if [[ ${#matches[@]} == 1 && -f "${matches[0]}" ]]; then
    folder=$(dirname "${matches[0]}")
    hack-af import-trial --branch "$branch" --local-dir "$folder" --tier full --out "$trial/check1000" &&
        cat "$trial/check1000/review/review.md" && local_trial=$folder
else
    echo 'Expected exactly one local trial in this run.' >&2
fi
```

Standalone `import-trial` and `make compare` still default to Quick.
For 1,000 cases specify `--tier full` on import or `TIER=full` on Make.
If `dev` moved, preserve the old
result with [an archive-only import](trials.md#preserve-a-historical-trial)
and start a fresh experiment against current `dev` for promotion. Never edit
`base_commit.txt` to relabel an older result.

To explore a local sequence of changes, run
`hack-af improve --branch "$branch" --model "$MODEL" --rounds 2 --budget 1h --out build/relay`.

Each local round gets its own agent budget and a fresh environment. Build and
evaluation time are extra. Every round is measured against the same pinned
`dev`. The best fully valid improvement supplies the next editable predictor.
Each review bundle can be recovered directly from that original dev commit.
To share a chain, preview and authorize each selected parent first, then
the dependent round. Multi-round jobs never submit a PR automatically.

## 5. Submit only after review

With `--auto-pr`, the CLI checks for a credential and an [open submission round](rounds.md)
before starting a paid trial. Local `--rounds` are iterations of one research
run. They do not open a community submission round. GitHub still decides whether writes are permitted.
Inspect `publication` in the round entry in `run.json`. A failed score gate
gives `not_eligible`. A confirmed PR gives `created` or `reused`. If the run
stops with `unconfirmed`, look up the branch and PR by `candidate_commit`
before retrying.

To submit the proposal above, use a trusted publishing host. Its GitHub
token needs access to your user, upstream project, topic branch and PRs.
Contributors use a same-name direct fork with matching visibility.
Configure `GH_TOKEN` or `GITHUB_TOKEN` there. Keep it out of containers,
the repository, command history and session transcripts.

First check GitHub reads and the locally fetched `dev` commit. This optional
probe does not push, create a fork or confirm write permissions.

```bash
bin/hack-af preflight --branch "$branch"
```

In a fork use `bin/hack-af preflight --branch upstream/dev` after fetching
upstream. `read_checks_passed` confirms GitHub reads, a matching `dev` commit
and a reported push role on the target repository. First-time contributors may
see `fork_creation_possible` and exit code 0. No personal fork was visible.
A public upstream must allow forks and a private upstream must explicitly
report `allow_forking: true`. Only `--auto-pr` can attempt creation.
`unverified` means no write was attempted. `null` means no answer was obtained.
A `blocked` result includes a reason to check before proceeding.

The next command performs a fresh host evaluation. **It may create a fork,
push a branch and open a real PR against `zhoubay/hack-af:dev`** if the
proposal qualifies.

```bash
hack-af import-trial --branch "$branch" --local-dir "${local_trial:?Recheck a local trial in step 4}" --auto-pr --out "$trial/submit"
```

To request submission as part of an autonomous single trial, add
`--auto-pr` to the Terminus 2 run in step 3.

Publication requires a fresh host comparison on **all 1,000 public cases**.
Both predictors must produce 1,000 valid outputs and the candidate must
strictly increase mean fixed-residue TM-score over current `dev`. A tie,
quick or extended result, archived score or static check cannot qualify.
The host packages the verified candidate bundle under `records/experiments/ID/`.
It includes the complete predictor, accompanying rules and any new
`tests/test_predictor_*.py` files. Author tests are optional.
With `--auto-pr`, engineering tests stay in the local export and are excluded
before computing the candidate commit and patch digest. This lets reviewers
rebuild both from the archive. Inherited tests stay on dev. The working tree
and the official predictor are untouched. The `harbor/<candidate_commit>`
branch still identifies the measured candidate, but the pushed commit is
the archive. The `pull_request` receipt records `round`, `experiment` and
`experiment_commit`. Use that last SHA to look up CI. A retry must rebuild
the exact same archive using its original ID.

GitHub also receives a host summary with the source, job and
trial IDs and task digest. Local runs have no Hub link. A qualifying
repeat can add a reference comment on the same PR. Raw experiment notes
and transcripts stay local.

The publisher checks the patch digest, parent, live upstream `dev` and topic
branch. It searches all PR targets and states for that branch. Only a single
matching open PR targeting `dev` can be reused. If a maintainer retargeted,
closed or updated it, or the branch has multiple PRs, inspect the history
before retrying. Never overwrite a manually synchronized branch.
Actions checks the experiment against the frozen round baseline. The Full
gain above applies to automatic publication. Manual submissions can also
archive fully valid ties and losses. Only a separate promotion PR changes
the official predictor after review and a fresh gain. Only the official `dev` branch can be
proposed for [release to `main`](branch-policy.md).

This local task is separate from the versioned Harbor Hub practice release.
Public gains do not establish performance on the private split. The workflow
never enrolls a candidate in the blind contest or writes to the leaderboard.
