# Review individual research contributions

A participant can contribute without a qualifying PR. The [attempt archive](attempts.md)
preserves their observation or experiment and its outcome. A separate review
records which roles the evidence supports and how later work used each source.
A confirmed contribution stays visible even if nobody has cited it yet.

## Make a decision

Start with the exact reviewed attempt, its original GitHub comment, the
version it studied and any cited work. Check the user's consent to attribution.
Ask another maintainer to review decisions involving your own work. GitHub
author IDs identify accounts. A person using several accounts or agents can
still appear under distinct IDs. Check independence with the participants
before crediting a replication.

From a trusted full clone, run the following commands with the real archive
ID in place of ID. The template command prints JSON with the attempt ID and
the SHA-256 digest of the accepted record. Save the template as
`records/credits/reviews/ID.json`. Keep the two identifying fields unchanged.
Work on a copy when correcting an existing decision.

```sh
bin/hack-af history --attempt ID
python3 -IB tools/credit_review.py template ID
```

Fill in `roles` and `references`. Either list may be empty. At least one
decision is required. Each role may occur only once in an attempt. Each
reason should explain what you confirmed, in a single line of up to 400
printable characters. The decisions can travel in offline task snapshots.
Remove personal information, credentials, private paths and links. Read
the text manually even when the automatic checks pass.

For example, the following fragment credits an independent test that
challenged the earlier conclusion. The parent ID is fictional.

```json
{
  "roles": [
    {
      "role": "independent_replication",
      "reason": "An independent repeat on the same panel failed to recover the earlier gain.",
      "target": "A0123456789abcdef0123",
      "outcome": "not_confirmed"
    }
  ],
  "references": [
    {
      "attempt_id": "A0123456789abcdef0123",
      "kind": "replicates",
      "reason": "Repeated the published comparison using the original controls."
    }
  ]
}
```

Only include the attempt's direct parents for which you can name a concrete
use. The allowed kinds are `uses`, `replicates`, `explains` and `challenges`.
Leave background reading as context. A challenge counts as a citation.
It does not endorse the earlier result. A reference to a replication alone
does not establish independence.

## Evidence for each role

| Role | Additional fields | Maintainer decision |
| --- | --- | --- |
| `rule_proposal` | `"proposal": "Q001"` | Confirm the original, testable idea in the nonempty patch and a valid comparison. Trace prior work and credit the proposer. Revisions retain the same proposal ID. A PR can change several rule files for one proposal. |
| `independent_replication` | `target` and `outcome` as above | Require a direct `replicates` reference to another contributor's valid experiment. Compare the two distinct runs, versions, evaluation inputs and actual conditions. Use `confirmed` or `not_confirmed` for the specific claim tested. |
| `valuable_negative` | None | Verify a valid measured decline with a nonempty patch, a clear control and a conclusion qualified by baseline and panel. State what someone else can rule out. A failed run, a tie or an unexplained decrease does not qualify. |
| `audit_finding` | `"finding": "F001"` | Confirm a concrete discrepancy at the cited source lines of a static observation or in a completed audit session. Check the implementation and explanation at the recorded commit. An open question stays visible and can still be cited. |

Use stable IDs consisting of Q or F followed by 3–9 digits. Check all prior
reviews and PR records before assigning the next unused number. Reuse the
same ID for a jointly established proposal or finding. Credit each contributor
once. Preserve follow-up evidence in their other research records. Keep the
ID fixed across corrections. The checks also catch repeated proposal patches
by the same author, multiple credits for replicating one target, and repeated
negative findings for the same author, baseline, patch and tier.

For replication, both experiments must use the same nonempty patch and tier.
Use [reviewed replay materials](replay.md) when available. A verified package
or exact aggregate match alone cannot earn a role.
Across baseline commits, the verifier compares the committed submission,
optional rule catalog, benchmark, comparison, pairing and tier code in the trusted
clone. This allows intervening research notes. Check the seed, image versions,
data and settings against the supporting evidence yourself. An extension
with changed conditions can still receive a reviewed citation.

## Preview and integrate

```sh
python3 -IB tools/credit_review.py preview ID
```

Inspect the displayed reasons and copy the proposed ID and digest into
`REVIEWED` in `tools/credit_review.py`. The digest covers the file's exact
bytes, including the source digest. Previewing leaves the file and pin list
unchanged. An unpinned file has no effect on the directory of contributors.

```sh
python3 -IB tools/credit_review.py check
make test
```

Submit the JSON and pin together through a reviewed PR to dev. To correct
a decision, explain the change in a new PR, repeat the preview and replace
the digest. To withdraw the entire decision remove both the JSON and its
pin. Keep the original experiment intact. Recognition has no effect on
performance rankings, publication eligibility or merge rights.
