# Changes

## Optional experiment replay

- Added consent-bound export and separate maintainer review of an exact patch.
- Added offline inspection and local Harbor replay at the original public tier.
  See the [replay guide](docs/replay.md) for the independent credit requirements.

## Optional contribution budgets

- Added live Codex quota checks and a private host feed for ACP, Claude Code,
  Copilot, Antigravity, OpenCode Go and manual observations.
- Added opt-in planning, pause and resume checks for supervised contributions.
  See [quota policy and limitations](docs/quota.md).

## Contributor setup and publication checks

- Added `bin/hack-af doctor` for offline setup checks and `--trial` for Harbor and Docker checks.
- Added the read-only `bin/hack-af preflight` check for GitHub access, fork identity and the live main commit.
- Check for a GitHub credential before starting an automatic submission run and preserve review receipts through interrupted API calls.
- Updated both contributor guides and assigned the launcher and Harbor task templates to the maintainer in CODEOWNERS.

## Harbor improvement trials

- Added `bin/hack-af improve` to build a task from a fixed mainline snapshot, run a host-driven or supervised agent and review its proposal in Docker.
- Added local multi-round experiments with verified parent commits, public ablation evidence and reproducible Git bundles.
- Added opt-in GitHub PR submission after an independent positive result on 100 or 1,000 fully valid development cases. Maintainers retain merge control.

## Harbor practice and milestone handoff

- Connected the project guides to the `zhoubay/hack-af@1.0.0-rc.2` Harbor practice task.
- Added `make milestone` to export a reviewed mainline revision and its receipt without running the submission.
- Confirmed MIT coverage for the project's own evaluation kit. Preserved the separate notices for data and third-party software.

## Community review candidate

- Adopted MIT for original code and documentation, including new original contributions. Listed the practice kit and data separately in [NOTICE.md](NOTICE.md).
- Added a first contribution walkthrough in English and Chinese, `make start`, proposal forms and a PR checklist for attribution and review.
- Added `make leaderboard` and an offline development leaderboard to the history page. Each tier and configuration has its own rankings.
- Documented distribution and security review, restricted the runner build context and limited the history artifact workflow to the main branch.

## Tiered public evaluation

- Keep automatic PR checks at 12 cases. Maintainers can request 100 or 1,000 cases for an open PR.
- Show the change on added cases alongside cumulative scores. Flag gains that reverse across groups.
- Keep a separate history for each tier and evaluation configuration. Existing 12-case receipts retain their names and scores.

## hack-af

- Adopted `hack-af` for the project, local image tags, workflows and report titles.
- Retained the original V0 files, public practice snapshot, source attribution and measurement receipts.

## Development history · Phase 6.5

- Added a local, searchable timeline, Markdown and JSON export, and a manual import of reviewed development evidence.
- Linked the original V0 submission to its 12-case public baseline. The earlier pilot remains separate.
- Added PR checks for history integrity and a read-only history artifact workflow for the main branch.

## v0 · Local bootstrap

- Imported the frozen Phase 2 submission byte for byte. Its original source and archive fingerprints are in [the V0 record](records/v0.json).
- Indexed eight rules and documented the original development statistics.
- Added tests, Git snapshot comparison and public PR evaluation using the AF-Contest 1.0.0-rc.1 practice kit.
- No official blind result or public release has been claimed.
