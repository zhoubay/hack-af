# Improve a community rule with Harbor

[中文指南](improve.zh-CN.md)

Each trial starts from a fixed `dev` commit. An agent tries one interpretable change,
records its experiments and hands back a candidate. A separate verifier and
the community evaluator each rerun both versions. Maintainers decide what
to merge. The next contributor starts from the integrated result.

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

The [Harbor Hub task](https://hub.harborframework.com/tasks/zhoubay/hack-af-improve)
at revision `@1` captures commit `7e23f76`. It stays fixed when GitHub changes.
After `dev` advances, generate a new snapshot as above for current proposals.

The trusted CLI checkout supplies task code and the checksum-verified kit.
The selected commit supplies the predictor, catalog, selected documentation
and reserved test names. Uncommitted rule edits and Git history stay out of
the snapshot.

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
submits the unchanged program. Expect 12 valid pairs, all tied and zero
reward. If results differ, inspect the trial logs before spending model
credits.

The check does not test bind mounts. A remote Docker daemon must see the
checkout, output and temporary directories at identical absolute paths.

## 3. Choose an agent

For autonomous experiments, configure the provider on the host and set
`MODEL` to its provider/model identifier. For example, `openai/…` models
use `OPENAI_API_KEY`. Keep credentials out of the model name. The default
agent is Terminus 2. Model usage is billed by your provider. Check permission
to share private code and tool output with that service before starting.
Use `--dry-run` to inspect the Harbor configuration without model calls or
credential validation.

```bash
unset trial proposal
hack-af improve --branch "$branch" --agent terminus-2 --model "$MODEL" --budget 2h --out build/try1 && trial=build/try1
```

For supervised Codex or another local controller, launch a session in the
first terminal. Wait for `build/live/session/agent.sock`.

```bash
unset trial proposal
hack-af improve --branch "$branch" --agent session --budget 2h --out build/live && trial=build/live
```

In a second terminal under the same Linux user, read the instructions and
pass shell commands on stdin. Only the task, container commands and the
finish operation are available. Use a trusted controller. Never type
credentials into the session. Each command has a 240-second timeout.

```bash
python3 -IB tools/session_client.py build/live/session task
printf '%s\n' 'cd /app/repo && cat submission/RULES.md' | python3 -IB tools/session_client.py build/live/session exec
```

Keep using `exec` to edit and test the rule inside the container. After
`python /opt/af/finish.py` succeeds there, close the session on the host
with `python3 -IB tools/session_client.py build/live/session finish`.
Closing triggers verification.

### Inspect the outcome

The agent edits `/app/repo`, with the frozen baseline at `/opt/base`.
Use `python /opt/af/feedback.py --limit 3` inside the agent for fast feedback.
The agent and verifier use disconnected runtime environments. Only public
AFDB v6 development examples enter the task.

| File under the run directory | What to check |
| --- | --- |
| `hack-af-improve/environment/base.json` | Commit, predictor and data fingerprints |
| `jobs/*/*/artifacts/app/proposal/` | Proposed predictor, rule catalog, optional new tests, rationale, experiment log, ablation and base ID |
| `jobs/*/*/verifier/improvement.json` | Separate Harbor rerun on the first 12 IDs with seed 42 |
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

Continue in the same Bash terminal as the launcher in step 3. A successful
run sets `trial` to its output directory. Inspect the patch and rationale.
Only a single matching proposal and a successful recheck set `proposal`
for step 5. If several match, check their origins and select a run directory
containing only the intended proposal.

```bash
unset proposal
matches=("${trial:?Select a successful run from step 3}"/jobs/*/*/artifacts/app/proposal)
if [[ ${#matches[@]} == 1 && -d "${matches[0]}" ]]; then
    printf '%s\n' "${matches[0]}"
    hack-af improve --branch "$branch" --proposal "${matches[0]}" --tier extended --out "$trial/check100" &&
        cat "$trial/check100/review/review.md" && proposal=${matches[0]}
else
    echo 'Expected exactly one proposal in this run.' >&2
fi
```

For all 1,000 public cases, use `--tier full --out "$trial/check1000"`. If the
upstream `dev` branch moved, start a new trial against it. Never edit `base_commit.txt`
to relabel an older result.

To explore a local sequence of changes, run
`hack-af improve --branch "$branch" --model "$MODEL" --rounds 2 --budget 1h --out build/relay`.

Each local round gets its own agent budget and a fresh environment. Build and
evaluation time are extra. A positive host result with full validity advances
the temporary baseline. Otherwise the next round keeps its parent. Keep all
round directories together because each bundle depends on its parent.
Multi-round exploration stays local. To propose a sequence of changes, submit
each as its own PR against the latest `dev` after the preceding PR merges.

## 5. Submit only after review

With `--auto-pr`, the CLI checks that a credential is present before
starting a paid trial. GitHub still decides whether writes are permitted.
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
and a reported push role on the target repository. `unverified` means the
write was never attempted. `null` means no answer was obtained. A
`blocked` result includes a reason to check before proceeding.

The next command performs a fresh host evaluation. **It may create a fork,
push a branch and open a real PR against `zhoubay/hack-af:dev`** if the
proposal qualifies.

```bash
hack-af improve --branch "$branch" --proposal "${proposal:?Recheck one proposal in step 4}" --auto-pr --out "$trial/submit"
```

To request submission as part of an autonomous single trial, add
`--auto-pr` to the Terminus 2 run in step 3.

Publication requires a positive host delta with perfect validity on the
100-case extended panel or the 1,000-case full panel. It uses only a fresh
review in the current process. A quick run or a static `--check-only` review
cannot publish. Only the submission tree, catalog and new tests enter the
commit. GitHub receives the commit and a host-generated summary. The raw
experiment notes and transcripts stay local.

The publisher checks the patch digest, parent, live upstream `dev` and topic
branch. It can reuse the same open PR. Inspect remote state after a network
failure or an update to `dev`. A branch or PR may already exist.
Actions evaluates the proposed merge again. A maintainer reviews white-box
compliance, sources and regressions. Only the official `dev` branch can be
proposed for [release to `main`](branch-policy.md).

This local task is separate from the versioned Harbor Hub practice release.
Public gains do not establish performance on the private split. The workflow
never enrolls a candidate in the blind contest or writes to the leaderboard.
