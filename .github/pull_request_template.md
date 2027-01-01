<!-- Send all contributions to zhoubay/hack-af:dev. A release PR targeting main
     must come from the dev branch of this same repository. -->

## Starting point

Latest dev base, exploration start, archived inputs (commit SHAs or experiment IDs),
related issues and PRs, authors and co-authors

AI assistance (tool, known version, role, and decisions reviewed by a human)

## Integration and credit

- For predictor changes, add a standalone line `Attribution: independent` if no Quick source was used. Otherwise add one line per source, e.g. `Attribution: Q123 Reimplemented the decoding rule and added a regression test.` Replace the example with your own declaration.
- For a [#32 Quick experiment](https://github.com/zhoubay/hack-af/issues/32), give the request link or `Q<request comment ID>` and explain what you kept or rewrote. For other sources give the PR and exact head, or measurement ID.
- Which behavior was reused, rewritten, replicated, replaced or rejected? Which test distinguishes alternatives?
- Separate the gain over current dev from comparisons with other candidates. Mark untested combinations explicitly. Skip this section for unrelated maintenance.

## What changed and why

- Describe the candidate program and affected dependencies. Legacy IDs are optional.
- State the hypothesis or the behavior that must stay the same.
- Explain parameter choices, source terms and how to reproduce any table.

## Evidence

Round submissions may omit author tests. Mention any tests included with the
experiment. For a promotion, link the archived experiment and verify its
authors and sources. Use a separate maintenance PR to adopt a test or update
shared provenance.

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
