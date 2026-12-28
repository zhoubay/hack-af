# Improve the hack-af community predictor

Start from commit `@BASE@`. Make one small, explainable improvement that
raises the mean fixed-residue TM-score on public AFDB examples while keeping
all predictions valid. Do not memorize examples or tune against case IDs.

## Workspace

Work in `/app/repo`. It includes the current predictor, catalog and selected
documentation. The original snapshot at `/opt/base` and the manifest at
`/opt/af/base.json` are read-only. This is an offline task. Leave Git, GitHub,
credentials, publishing and private evaluation to the organizer.

1. Read `submission/RULES.md`, `rules/catalog.json` and the existing code.
   State a hypothesis and identify the affected rule IDs.
2. Edit `submission/` and `rules/catalog.json`. Preserve the interface
   `python predict.py --input FILE --output FILE --seed INT`. Given a single
   FASTA sequence, emit a deterministic chain A PDB with N, CA, C and O at
   every residue in order. Invalid geometry and program failures score zero.
3. Use readable Python 3.11 and NumPy. Explicit physical formulas, search and
   documented aggregate statistics are allowed. Do not use neural networks,
   opaque models, lookup of sequences or structures, hardcoded answers,
   hidden inputs, network access and evaluator changes. Document table
   sources, methods and hashes. Keep the submission under 1 MiB, 256 entries
   and eight levels. Include only Python, JSON and the root RULES.md file.
4. Run `python /opt/af/feedback.py --limit 3` for a quick check. Run
   `python /opt/af/feedback.py > /tmp/comparison.json` for the same @LIMIT@
   public cases used by the verifier. Both commands run the baseline and
   current code. The 1,000 public examples in `/data/dev` can support wider
   checks. Compare the change with a version that disables it. Report
   regressions and uncertainty honestly. Use `python -B` to avoid bytecode.

## Handoff

Create these UTF-8 reports in `/app/repo`. Keep each under 64 KiB.

- `proposal.md` explains the hypothesis, rule changes, tradeoffs, source
  credits and AI assistance. Exclude personal details and credentials.
- `experiments.json` records panel sizes, settings, measurements and failures.
- `ablation.json` explains what was disabled and the measured effect.

Each JSON report must be a nonempty object or an array of nonempty objects.
Optionally add up to 32 new standalone `tests/test_*.py` files up to 64 KiB
each, using letters, digits and underscores in names. Run those tests yourself.
Existing tests cannot be replaced. Their paths are listed under
`reserved_tests` in `/opt/af/base.json`.

Finally run `python /opt/af/finish.py` once to validate and copy the complete
submission, catalog, optional tests, reports and `base_commit.txt` to
`/app/proposal`. Harbor transfers only that directory. Do not include links,
archives, caches or other files.

The separate verifier rechecks the proposal and reruns both predictors on
the first @LIMIT@ public cases by ID, seed 42, timeout 120 seconds per case.
Positive gain in the mean fixed-residue TM-score is rewarded only when both
have 100% validity. A tie, regression or rejection earns zero. The host
independently checks candidates before any PR. Public results do not establish
blind performance or white-box eligibility.
