# Contribution attribution

## Three-stage review

The workflow reads the protected dev revision, the proposed merge as bare Git
objects and reviewed Quick records. It never runs a proposed predictor.
Existing declarations, self-match exclusions and human decisions still apply.

For a round promotion, the gate fetches the opening commit pinned by the
protected base. It checks the round, archived program, promotion record and
entire merge diff before comparing the `submission/` patch alone. The
original Quick digest still covers every file in that Quick proposal.
For a match or citation, the gate checks the reviewed Quick baseline on
upstream. A baseline already containing the experiment rules it out as a
source. Registration checks the same ordering on the first-parent history.

1. Python resolves exact cited reuse or a substantial distinctive match to a
   cited source. A lone removal of the standard build call is incidental only
   if another cited source explains the indexed change. Removing a constraint
   can be substantive. A similar score cannot establish reuse.
2. For ambiguous matches that can meet the local evidence checks, ask
   `deepseek-flash`. Only counts and Boolean indicators leave GitHub. No code,
   paths, identities, PR prose, receipt URLs, sequences or credentials enter
   the model input. A fixed prompt requests a reason code and confidence.
3. A valid uncertain answer goes to `deepseek-v4-pro`. A decision requires
   confidence of at least 95/100 and local corroboration. This threshold is
   a guard, not a calibrated probability. A model cannot clear an uncited
   reuse or overrule a human. Both models can choose only supported reuse,
   incidental dispatch removal or uncertainty. Rewrites and conflicts that
   lack sufficient evidence go to the owner without paying for an impossible
   verdict. An author can fix a missing declaration in the PR description.

Every automatic decision has an unedited Actions comment with its method,
reason, source and binding. Registration rechecks the comment identity, PR,
frozen source, base, head, tree, declaration and evidence without calling a
provider. The separate summary can be updated. An appeal using the command
on the receipt suspends the decision until a later valid [owner comment](collaboration.md#quick-attribution).
Do not edit or delete receipts. A post-merge appeal holds a pending
registration for review. Already registered records use the correction process.
An automated review never grants publication consent or merges a PR.

### Enable and verify

After the workflow is merged, add a dedicated DeepSeek key to
[Settings → Secrets and variables → Actions](https://github.com/zhoubay/hack-af/settings/secrets/actions)
as a **New repository secret** named `DEEPSEEK_API_KEY`. Use the
[official API key console](https://platform.deepseek.com/api_keys).
Keep the value out of issues, variables, source files and logs.
Select **Actions → Review contribution sources → Run workflow**, choose
`dev` and an open predictor PR number. A rule-only result should show
`rules` without using the key. A genuinely ambiguous eligible match exercises
the API. Check the receipt and the ledger before repeating a review.
An absent key, provider error or unverified budget blocks paid decisions,
even in advisory mode. Configure or repair the service and refresh the review.
No paid call is needed to run the offline regression suite.

```sh
python3 -B -m unittest discover -s tests -p 'test_attribution*.py'
```

### Shared monthly budget

The project allows **CNY 20 per Beijing calendar month** for this workflow,
combined across PRs and both models. The only Git write is a fast-forward
to a separate orphan branch `automation/attribution-budget`, created at the
first reservation. Protect it from deletion, force pushes and other writers.
Never reset the branch to recover from a failed call. The workflow uses a
[shared Actions queue](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)
and verifies each push. A racing writer cannot spend until its own
reservation is committed. Review jobs use the standard hosted runner.

In `budget.json`, sum the first number of each entry and divide by 1,000,000
to see the reserved plus settled CNY amount. A single number denotes an open
reservation. The key is a digest of the binding and exact model request.
The ledger holds no raw inputs or model prose. Reservations use input bytes
plus a 1,024-token allowance, 160 maximum output tokens and the
[peak uncached CNY prices](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)
per million tokens (Flash 2 input / 8 output, Pro 9 input / 27 output).
Only validated usage releases unused funds. Charges round up to 0.0001 CNY.
The ledger pauses in the last 15 minutes of each billing month. An interrupted
request retains its full reservation. An owner dispatch may reserve one
additional retry that month. Ordinary reruns reuse settled decisions and
cannot repeat a lost call. Completed PR receipts persist across month changes.

The limit assumes the documented rates and an intact ledger. Review prices
before enabling the key and whenever pricing changes. Remove the secret to
pause paid reviews. Other uses of the key and GitHub runner charges are
outside this ledger.

## Rollout on dev

1. Review the workflow changes and merge the infrastructure PR. Verify
   [the registration process](../records/quick-experiments/README.md)
   with the dedicated App. It polls #32 and integrated predictor PRs hourly
   on the maintainer's host. It opens at most one registration PR at a time.
   Review the evidence files, permissions and proposed pins before merging.
   The App never merges or executes a proposed predictor. If the registration
   host pins a trusted importer, review and pin this version after integration
   before registering automatic receipts. Keep the original history scan start.
2. Observe the [review workflow](../.github/workflows/contribution-attribution.yml)
   on open PRs. Until the owner requires the status, its result is informational.
   The default mode reports unresolved cases as failed. During the pilot,
   `HACK_AF_ATTRIBUTION_MODE=advisory` allows unresolved reviews to pass
   with a comment. Verification errors still fail. Inspect missed matches
   and false positives against the actual diffs and [author declarations](collaboration.md#quick-attribution).
3. For enforcement, remove the advisory variable or set it to `strict`.
   Refresh open PRs by running **Review contribution sources** on dev with
   each PR number. Verify the status on the exact head. In the
   [dev review ruleset](https://github.com/zhoubay/hack-af/rules/30679320),
   add **Contribution attribution** as a required status check from GitHub
   Actions. Keep the existing promotion and workflow integrity checks.
   Only the owner can make this change. Keep strict mode while required.
4. The check refreshes on PR updates, discussion changes and dev pushes.
   Re-run from current dev if a run was interrupted or a duplicate PR head
   was closed. Resolve conflicts first. Only PRs that change the predictor
   need a declaration. A new base or head requires a fresh decision.
5. After a two-parent merge, the App replays pre-merge decisions, checks the
   actual tree and latest permission and proposes a credit record. Missing
   consent delays public display. Reviewed corrections take priority. The
   [Full registration](../records/README.md#register-a-full-promotion) remains
   separate. A result still needs 1,000 valid cases per side and a strictly
   higher mean. Credit only annotates that registered row.

## Replaying the #43 example

The two [original](https://github.com/zhoubay/hack-af/issues/32#issuecomment-8184537485)
and [subsequent](https://github.com/zhoubay/hack-af/issues/32#issuecomment-8184754718)
requests share a baseline. Both [first](https://github.com/zhoubay/hack-af/issues/32#issuecomment-8184614102)
and [second](https://github.com/zhoubay/hack-af/issues/32#issuecomment-8184824819)
official receipts report 12 valid pairs. Neither includes individual scores.
The two legacy records store edit fingerprints and receipt digests. Neither
contains a code snapshot or grants public credit.

With both Git objects available locally, run this from the trusted checkout.

```sh
python3 -IB tools/attribution_review.py \
  --base a897363379dd0e47a2a99fcce0692045318a0fe4 \
  --candidate c99a59332c5c649a0e49d4bd4130101adb8fef14
```

The raw scanner finds both records. The PR check excludes a submitter's own
exact request only after verifying the account and either the head or the
complete patch digest. In an offline PR
replay with no citation it requested review of **Q8184537485** alone.
Both changes removed the same [line in secondary()](https://github.com/zhoubay/hack-af/blob/a897363379dd0e47a2a99fcce0692045318a0fe4/submission/predict.py#L35)
in rule R001. Check the cap of 25 and penalty after 15 residues. Matching
scores alone cannot establish this relationship.

The live [PR #42](https://github.com/zhoubay/hack-af/pull/42) already cited
the earlier work. To simulate an omission, the read-only replay hid the PR
description. The proposed merge `df0d88a9a3942f7dc9a4050f848bfa2b44e4b33f`
had a different head after the author synced dev, with the same complete
patch as Q8184754718. That self-match should drop out. The unrelated
[PR #53](https://github.com/zhoubay/hack-af/pull/53) at proposed merge
`c325e7b2cdc76b0d9ebd504cdd7cd065c4b44a86` had no hits against these two
records. Test merge SHAs can change when a PR is updated.

The remainder of the replay used temporary PRs, owner comments, permission
and a fictional Full registration. Public credit stayed pending without a
grant. A simulated later opt-in and verified rewrite added the method source
and the linear decoder implementation with tests to one existing Full row.
An independent decision on an equal-scoring control added no adoption.
No real score, authorization, decision or leaderboard entry was created.
The offline regression tests use disposable fixtures and need no GitHub access.

```sh
python3 -B -m unittest discover -s tests -p 'test_attribution*.py'
python3 -B -m unittest discover -s tests -p 'test_quick*.py'
```
