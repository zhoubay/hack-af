# Reporting a security or data issue

Keep sensitive details out of issues, PRs, commit messages and Actions logs.
This includes credentials, unexpected access to files, private case IDs and
reference structures. Stop the run if you encounter material outside the
public development split.

- During private review, contact the maintainer through the private channel
  used to arrange access. If GitHub shows **Security → Report a vulnerability**,
  you can use that private form.
- If neither channel is available, ask the maintainer for a private contact
  route without describing the issue. Send only a commit ID, the affected
  component, a short impact statement and a minimal example using public or
  synthetic inputs. Redact account details and paths.
- Maintainers should acknowledge privately, determine the affected revisions,
  restrict access to affected artifacts, rotate any exposed credentials, and
  verify a fix on a clean runner before resuming affected evaluations.

## Reviewing a contribution

Run host commands only from a trusted checkout. A fork can change its
Makefile, workflow, tests and evaluator. Review those changes before approving
a run. A successful static audit leaves human white-box review pending.
Keep runner hosts disposable, repository permissions read-only and organizer
data, private tokens and shared Docker daemons out of contributor jobs.

The public review covers the `dev` branch and its frozen
benchmark. Send scoring discrepancies that involve only public data through
the [evaluation issue template](.github/ISSUE_TEMPLATE/evaluation.md).
Report a potential disclosure privately even when it also changes a score.

## Agent and publication boundaries

Review changes to `bin/`, `tools/` and `improve/` before running a contribution.
The launcher runs on a trusted host. Task templates control what gets copied
into the build and which programs run during verification. Inspect generated
proposals and their tests as untrusted input. Keep job directories and local
session transcripts out of commits.

Use `bin/hack-af preflight` from a trusted checkout to diagnose GitHub reads.
A successful read cannot establish permission to write a branch or open a PR.
For separate development and publication machines, move only the exported
proposal to the publication host and run a fresh review against the current
upstream `dev` commit. If the base changed, re-evaluate the proposed code against
the new snapshot. Editing a commit ID alone loses the experiment's context.
