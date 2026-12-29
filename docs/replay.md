# Replay an archived experiment

[中文](#中文) · [Attempts](attempts.md) · [Credit review](credit-review.md)

This guide covers exact patches attached to reviewed guided attempts.
For open experiments and multiple starting commits, see the
[commit archive](experiment-archive.md).

A measured loss can be useful even when the candidate has no branch. Materials
are optional. An old attempt without a package stays readable and citable.
Only the reviewed host tools in a trusted, full Linux clone can inspect or
run the patch. Use the current official `dev` checkout, with `origin/dev`
fetched, or pass `--branch upstream/dev` to replay commands in a fork.

## Author

Finish the usual [private report](attempts.md) and edit its research notes.
The report and its publication have their own consent procedure. Sharing an
Issue summary alone does not authorize distributing source code.

```sh
bin/hack-af contribute report RUN
bin/hack-af contribute export RUN
# Inspect the returned review_file, manifest and proposed disclosure.
bin/hack-af contribute export RUN --confirm SHA256
```

Use the preview's exact digest only with explicit author approval. Both steps
are local. The second creates a new private directory under the run containing
only `manifest.json` and the exact `changes.patch` (UTF-8, at most 8 MiB).
Only valid measured attempts with a nonempty patch qualify. The digest binds
the report fields before GitHub attribution, baseline, candidate, tier and
patch. Finalize the report before export. Different notes invalidate the
package. Keep the original private run until review finishes.

Read the diff itself for sensitive text, rights and unrelated changes. Stop
if the exact patch cannot be shared. Never redact it in place or send the run
directory, logs, Trial metadata, private notes or Git bundle. Transfer only
the two approved files through an agreed channel. A digest checks content,
it cannot authenticate an author.

## Maintainer

First [review and pin the attempt](attempts.md#maintainers). Verify that its
GitHub author consents to publishing this exact patch. Independently inspect
the sources and disclosure before accepting. Use trusted tools from your own
checkout, never scripts from the incoming directory.

```sh
bin/hack-af replay stage ID --from-dir /path/to/ID
bin/hack-af replay stage ID --from-dir /path/to/ID --accept-sha256 SHA256
# Add the returned ID and digest to REVIEWED in tools/replay.py.
bin/hack-af attempts check --branch origin/dev
make test
```

The first command previews without writing to the archive. The second rereads
the source and stages only the verified pair in `records/artifacts/ID/`.
Review both files and the pin in one PR to `dev`. Plain `attempts check`
checks the inventory, exact manifests and byte digests even in shallow CI.
With `--branch`, it also checks first-parent ancestry and reconstructs each
candidate. Historical summaries surface `replay_available` only for pinned
records. The patch is not embedded in the general Harbor history.

## Participant

```sh
bin/hack-af replay inspect ID
# Only when a fresh local measurement is authorized and Docker and Harbor are ready
bin/hack-af replay run ID
bin/hack-af contribute status RUN
bin/hack-af contribute report RUN
# Complete the local notes. Supply today's matching Issue for a preview.
bin/hack-af contribute share RUN --issue NUMBER
```

- **Materials verified.** Inspection applies the patch to a temporary bare Git
  index at the original dev baseline. It validates the proposal contract and
  optional rule annotations, recreates the deterministic candidate and checks the exact diff.
  Inspection performs no scoring. No candidate checkout, private author
  directory or remote candidate ref is needed.
- **Remeasured.** Run requires matching evaluator inputs. It builds a local
  no-network Harbor task with a fixed Oracle that transfers the verified
  proposal. The verifier runs separately. The host reruns the original
  public tier in Docker. No LLM, hosted job, PR or comment is started.
  Allow sufficient time for the full original tier. The new task digest can
  differ because this task includes the transfer materials.
- **Agreement.** `aggregate_match` compares exact scores, validity, signed
  difference, counts and result status. Timing and Trial IDs are excluded.
  Check per-case evidence and image IDs separately. A mismatch is reportable.
  An invalid run is marked `invalid_replay`. A failed launch or mismatched
  candidate cannot create a completed replay receipt.
- **Independent credit.** Use the new RUN for notes and retain the original
  parent. The ordinary preview and separate publication authorization apply.
  After archive review a maintainer can assess a direct `replicates`
  reference. Independent credit requires different GitHub authors, different
  Trials, matched experimental inputs and a reviewed outcome of `confirmed`
  or `not_confirmed`. A self-check is useful locally. It cannot claim this
  role. The same author cannot receive this credit twice for the same target.

## 中文

下文针对已审核课题记录附带的补丁。默认开放实验和多个起点的组合用[提交归档](experiment-archive.md#中文说明)。

未达投稿标准的有效实验也能交接。旧记录没有补丁时仍可阅读和引用。

1. **原作者**完成研究报告后，用 `contribute export RUN` 预览，检查原始补丁的隐私和授权范围。作者明确同意归档这份补丁后，才加 `--confirm SHA256`。仅在本地生成清单和原始补丁，另行授权转交这两个文件。不要发送整个运行目录。
2. **维护者**先审核原研究记录，核实作者授权，再按上面的两步 `replay stage` 审阅和暂存。把清单摘要固定在 `tools/replay.py`，连同材料一起审核。摘要只能校验内容，作者身份仍需核实。
3. **接手者**从含材料的完整可信克隆运行 `replay inspect ID`。材料校验通过后，经授权运行 `replay run ID`，由本地 Harbor 创建新 Trial，Docker 按原评测档复测。无需原作者机器或候选分支。工具不会自动发 PR 或评论。
4. **结果与署名**使用新 RUN 运行 `contribute report RUN`，保留原研究编号，注明一致或不一致的证据。汇总指标相同不能证明逐例相同。发布时指定当前有效 Issue 并单独确认。只有不同作者、不同 Trial、可比输入和经审核的直接复现引用才能获得独立复现署名。
