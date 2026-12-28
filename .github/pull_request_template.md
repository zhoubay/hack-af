<!-- Send all contributions to zhoubay/hack-af:dev. A release PR targeting main
     must come from the dev branch of this same repository. -->

## Starting point

Base commit and related work (issues, PRs, authors and co-authors)

AI assistance (tool, known version, role, and decisions reviewed by a human)

## What changed and why

- List added, changed and retired rule IDs and affected dependencies.
- State the hypothesis or the behavior that must stay the same.
- Explain parameter choices, source terms and how to reproduce any table.

## Evidence

Give a test command, known failure modes, expected runtime impact and rollback.
Link the development run and identify its tested merge. Leave results pending
until the comparison completes. Mark inapplicable rows as such.

| Tier | Base → candidate | Valid on each side | Wins / ties / losses | Median runtime |
| --- | --- | --- | --- | --- |
| Quick · 12 | pending | | | |
| Extended · 100 | | | | |
| Full · 1,000 | | | | |

Explain newly invalid cases and any reversal on the additional examples.
Do not paste private targets, logs containing credentials or blind scores.

- [ ] I reviewed the diff against the current target branch.
- [ ] I updated the rule catalog, source explanations and tests where applicable.
- [ ] The predictor contains no per-input answers, learned weights, database retrieval or outside services.
- [ ] I can license my original code and documentation under MIT and have identified any third-party terms.
- [ ] All evidence is from development data. No private targets or credentials are included.
