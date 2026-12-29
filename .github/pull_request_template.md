<!-- Send all contributions to zhoubay/hack-af:dev. A release PR targeting main
     must come from the dev branch of this same repository. -->

## Starting point

Latest dev base, exploration start, archived inputs (commit SHAs or experiment IDs),
related issues and PRs, authors and co-authors

AI assistance (tool, known version, role, and decisions reviewed by a human)

## Integration and credit

- Name each source and author using a PR number with its exact head or a measurement ID. For an original change say so.
- Which behavior was reused, rewritten, replicated, replaced or rejected? Which test distinguishes alternatives?
- Separate the gain over current dev from comparisons with other candidates. Mark untested combinations explicitly. Skip this section for unrelated maintenance.

## What changed and why

- Describe the candidate program and affected dependencies. Legacy IDs are optional.
- State the hypothesis or the behavior that must stay the same.
- Explain parameter choices, source terms and how to reproduce any table.

## Evidence

Give a test command, known failure modes, expected runtime impact and rollback.
Link the development run and identify its tested merge. Leave results pending
until the comparison completes. Mark inapplicable rows as such.

| Tier | Base → candidate | Valid on each side | Wins / ties / losses | Median runtime |
| --- | --- | --- | --- | --- |
| Quick · 12 | | | | |
| Extended · 100 | | | | |
| Full · 1,000 | pending for predictor changes | | | |

Explain newly invalid cases and any reversal on the additional examples.
Do not paste private targets, logs containing credentials or blind scores.

- [ ] I reviewed the diff against the current target branch.
- [ ] I updated the source explanations, provenance and tests where applicable.
- [ ] The predictor contains no per-input answers, learned weights, database retrieval or outside services.
- [ ] I can license my original code and documentation under MIT and have identified any third-party terms.
- [ ] All evidence is from development data. No private targets or credentials are included.
