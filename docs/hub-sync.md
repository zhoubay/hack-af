# Maintain the private Hub task

The [sync workflow](../.github/workflows/sync-hub.yml) runs in the official
repository on a push to `dev` or a manual run on `dev`. Every merge changes
the commit required by the PR publisher, even for documentation changes.
The Hub tag is `0.1.0-g<full dev commit>`. Historical revisions stay pinned.
The practice dataset, practice task and private evaluation data are out of scope.
Publishing a tag in the [experiment archive](experiment-archive.md) leaves
this snapshot unchanged. To combine selected commits, use
[the local host workflow](improve.md#choose-archived-inputs-on-the-trusted-host).
The published task cannot read live GitHub tags or open a PR. A trusted host
must import its output and compare the candidate against current `dev` for promotion.

## One-time setup for the repository owner

1. In GitHub Settings → Environments, configure `harbor-private` to allow
   deployments from the **dev branch only**. Keep the branch protections
   and owner review for changes to the workflow, tools and task inputs.
2. Add an environment secret named `HARBOR_API_KEY` for an account authorized
   to publish the existing private `zhoubay/hack-af-improve` task. Use a
   dedicated credential with the least available access. Keep it out of
   repository-wide secrets, PRs, containers and task artifacts.
3. After the workflow lands, choose **Actions → Sync private Harbor improvement
   task → Run workflow → dev** if a run is needed. Without a key, a push runs
   validation and warns that publication was skipped. A manual sync then
   reports a configuration error so the owner can see the missing key.
   Confirm a publication by reading the final step's revision, commit
   and digest. A green validation job alone does not confirm publication.

## Checks and recovery

The first runner tests the kit and tools, lints the generated task and runs
the Oracle control in Docker without a publishing key. The control must show
12 valid identical pairs and zero reward. A fresh runner rebuilds from the
same commit. Both content hashes must match. The workflow checks the live
`dev` tip immediately before invoking the private publisher. A later push
queues a separate run. No PR event or fork can publish through this workflow.

The publisher checks the existing package ID, owner and private access.
It verifies the stored files and resolves the commit tag, revision, digest
and `latest` to one version. A repeated run for the same content only reads
Hub. If the upload response is lost, inspect the remote state before
retrying from the current `dev`. Investigate tag conflicts and public grants
manually. Never move an old tag or change visibility to recover a failed run.

To reproduce validation locally, use a clean, full checkout at `origin/dev`,
Linux amd64 Docker with Compose v2, Python 3.12+ and an environment with
`harbor==0.31.0` and `harbor-framework-client==0.11.0` installed.

```bash
set -eu
base=$(git rev-parse origin/dev)
work=$(mktemp -d)
make kit check test
python -IB tools/hub_sync.py build --base "$base" --out "$work/hack-af-improve"
harbor run --path "$work/hack-af-improve" --agent oracle --env docker --force-build --n-concurrent 1 --jobs-dir "$work/oracle"
python -IB tools/hub_sync.py oracle --base "$base" --jobs "$work/oracle"
```

Use the [contributor instructions](improve.md) to select a tag or build a
local snapshot when a release is pending.
