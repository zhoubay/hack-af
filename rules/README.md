# Rule catalog

Review the [catalog](catalog.json) alongside the [predictor explanation](../submission/RULES.md).
The catalog lives outside the submitted program. It lets reviewers follow a decision
through refactors, check the source of a table and see which rules may interact.

## Making a change

1. Keep the rule ID when changing parameters, moving code or renaming functions.
   For a new idea, check open PRs and history, then choose an unused ID.
   A contributor may already be testing a rule that has not reached `dev`.
   Preserve the old ID for a surviving rule when splitting a rule into pieces.
   Remove retired records and update their dependents. Never recycle a retired ID.
2. Update `submission/RULES.md` and the affected catalog entries. List the PRs
   and authors whose work you adapted in the change description. Include the
   expected effect, the situations where the rule may fail and a way to test it.
3. Run the checks below from a trusted checkout on Linux. Review the Git diff
   as well as the rule diff. Keep the catalog with the commit that was scored.

```sh
python3 -B tools/rules.py
python3 -B tools/rules.py --base ../previous-version --root ../candidate
python3 -B -m unittest discover -s tests -p test_rules.py
```

The first command validates the current tree. For the second, each directory
must contain its own `rules/catalog.json` and `submission/`. The tool compares
the two snapshots without importing candidate modules.

### Test R009 in the runner

The [R009 experiment](r009.md) compares two public panels and describes
the cost of choosing among five chains.

The distance consensus checks exercise the submitted code, so keep them out
of host test discovery. With the trusted runner image built, run from the
repository root. Only the predictor and the test file are mounted.

```sh
docker run --rm --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --pids-limit 64 --cpus 1 --memory 512m \
  -v "$PWD/submission:/submission:ro" \
  -v "$PWD/tests/runner_consensus.py:/check_consensus.py:ro" \
  --entrypoint python hack-af-runner:rc1 -IB /check_consensus.py
```

## Version 1 format

Use UTF-8 JSON with a top-level `version` of 1 and a nonempty `rules` list.
The catalog is limited to 256 KiB. Each record has the following fields.

| Field | Meaning |
| --- | --- |
| `id` | Unique string starting with R followed by 3–6 decimal digits. Use at least three digits and keep the spelling stable. |
| `name`, `when` | Short name and the conditions that activate this decision. |
| `basis`, `limits` | Evidence or heuristic behind the decision and known failure modes. Cite the source of parameters here or in the linked section of `RULES.md`. |
| `code` | Paths relative to `submission/`, mapped to lists of top-level function, class or assignment names. List any shared helper under each rule that uses it. Anchor the entry point in `predict.py` at least once. |
| `depends_on` | Distinct prerequisite rule IDs, or `[]`. Use a directed acyclic graph of conceptual prerequisites. Describe any iterative control flow in the prose. |
| `tables` | Optional list of JSON inputs. For each, supply `path`, lowercase `sha256` of the file bytes, `source` and `method`. Give every submitted JSON file one owner. Other consumers can depend on that owner. |

For example, `R007` decides how to proceed after ranking (`R005`) and
clearance (`R006`). Both decisions use the same `distances` helper, so a
change to that function flags both rules. The report lists added and removed
IDs and marks an existing ID modified if its metadata or the Python syntax of
a named symbol changed. Moving lines or editing ordinary comments does not
affect the syntax digest. The digest is specific to a Python parser version.

This static check leaves some questions to review. A change in a dependency
can affect an unchanged rule. An unlisted helper or import can change behavior.
Inspect the full diff, check the evidence and run paired tests before merging.

## V0 data provenance

V0 came from the AF-Contest Phase 2 Codex pilot. Its statistics use a development
subset of the [AlphaFold Protein Structure Database](https://alphafold.ebi.ac.uk/download)
v6 by EMBL-EBI and Google DeepMind, distributed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The organizer filtered
and standardized predicted backbones. The pilot pooled local observations into
counts as documented in `submission/RULES.md`.

The pilot's development index contained 980 of the 1,000 examples in the original
development sample. Its query selected 420 rows without an explicit sort.
Replaying the query on a reordered index or on a smaller PR sample need not
select the same examples. For this reason `R001` records the original index
digest, the selection-order digest and the final table digest. In the pilot
the organizer independently recomputed all 780 entries and found them identical.
Here the checker verifies the submitted table bytes against the declared digest.
Review the supporting evidence separately for any new or changed table.

### How to review R001 in V0

`R001` uses the pooled counts in [counts.json](../submission/counts.json)
to score local labels. The author chose the smoothing weights, segment length
limits and penalties by hand. See the [segment selection rules](../submission/RULES.md#secondary-structure)
for those choices and the [table provenance](provenance.md) for the counts.

To check the distinction, run `make verify-v0` from the repository root in a
clean `v0` checkout. It rebuilds all 780 counts and checks the submission
fingerprint. A change to a penalty can leave every count intact while changing
the selected segments.
