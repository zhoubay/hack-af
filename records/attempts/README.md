# Reviewed research attempts

Each file is one canonical browser review or session report with its GitHub attribution.
For a [browser review](../../docs/browser.md), verify the cited lines at the
recorded commit. The review may be cited by a later trial after approval.
Review the exact source, scope, claims and privacy before pinning it in
`tools/attempts.py`. Only a maintainer-reviewed change to `dev` integrates
it. Never commit a private draft, raw log or test fixture here.

Follow the [review procedure](../../docs/attempts.md#maintainers) and run
`bin/hack-af attempts check --branch origin/dev` with a full trusted clone.
Reports have no effect on scores, PR eligibility or leaderboard rank.
