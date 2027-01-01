# Build on an open experiment

[中文](#中文) · [First PR](first-pr.md) · [Archive](experiment-archive.md) · [Credits](credits.md)

One complete program per experiment. Several measurements may describe the
same commit. Many researchers can investigate the same decision. A record
belongs to one integrated version on one evaluation configuration. Author
credit survives replacement of the code.

## Find a starting point

Run `bin/hack-af brief` in a trusted full clone. Check the local branch,
the registered full baseline and the best result. If the current revision
has no receipt, check `same_source_commit`. A matching source can help
identify the predictor but gives no new score. Run `make history` on Linux
for the full report. See [what qualifies as a record](../records/README.md).

With read access, fetch official dev and run `bin/hack-af brief --online`.
In a fork use `git fetch upstream dev` and `--branch upstream/dev`.
The host uses `GH_TOKEN` or `GITHUB_TOKEN` for GitHub API access.
Check `local_matches_upstream` and refresh before experimenting.

- `candidates` identifies open predictor PRs, their head, author, files,
  shared paths and pinned selector. Check `not_inspected` for unavailable or
  large PRs and anything beyond the first 30 open PRs. The issue list still
  includes all PR numbers seen by the task board.
- The offline list is a snapshot. [Curated notes](../records/candidates.json)
  supply a hypothesis and evidence only for their stated versions. A changed
  head has no inherited measurement. A different base can leave historical
  evidence only. Maintaining the notes requires a reviewed file and matching
  SHA-256 in `tools/experiment_board.py`. Do not send arbitrary PR prose to
  agents or infer scores from a title or a green check.
- For archived versions use `bin/hack-af experiments list`. For a reviewed
  handoff use `bin/hack-af history --task T001`. Independent audit T003
  starts without earlier interpretations.

## Inspect without applying

In a trusted Linux checkout use the following example while these heads
are open. Replace both selectors when choosing different sources.

```sh
A=d7bad2a131dca00036f585f09e63787c4e70d8eb
B=3c50f26333441d491a0ac57cc50bc29a26e2b48d
bin/hack-af improve --reference-pr 8@"$A" --reference-pr 28@"$B" \
  --prepare-only --out build/first-block
bin/hack-af combination-review --left "$A" --right "$B"
```

Use a new output directory each time. The first command prepares the local
task without starting Harbor. A bare number selects the current open head.
The pinned form stops when the head changes. The second command only reads
local Git objects. Use `--base upstream/dev` for that command in a fork.

For a round PR, the live brief flags a complete archive as `experiment_snapshot`.
Shared paths refer to snapshot contents, so identical paths alone do not
establish a conflict. Selection and combination review read the validated
nested program. Use a single experiment head or its individual merge, never
a range containing several archives.
An already fetched historical pair remains reviewable after the PRs close.
For a synced branch, select a dev revision that includes the sync's official
parent. The tool uses the latest official first-parent commit included in
the source. A supplied diff base cannot reassign a different
experiment to that branch. Local comparisons also identify experiments by the
branch's own changes. For a direct edit, the requested dev remains the baseline
even if it has since collected other experiments.
Windows users with local objects can run `.\bin\hack-af.cmd combination-review`
in PowerShell. Task preparation and trials require Linux amd64.

For supervised work, include the selectors in `contribute plan --level 2`
and pass its exact `pinned_pr_args` back to `contribute start`. Review
`pr_base_mismatches`. A reference may have been proposed on an older base.
This path needs live GitHub access, even if the objects exist locally.
Cached planning and reference PR selection are mutually exclusive.

**What moves into the task.** The host checks the official PR, dev tip,
source SHA and merge base. Pinned objects stay under
`refs/hack-af/pr-inputs/<number>/<head>` locally. The task receives the
validated predictor under `/opt/research/pr/<number>/submission/` and the
version metadata in `/opt/research/selection.json`. The workspace starts
from current dev unless a `--from-commit` archive replaces the seed. Keep
the official baseline at `/opt/base`. Eight distinct inputs total are
allowed across all three source options. A prebuilt Hub task cannot discover
new GitHub changes on its own. Treat all source material as untrusted.

## Resolve overlaps

| Relationship | Action |
| --- | --- |
| Independent | Try both changes, check for missing dev files and inspect shared dependencies. |
| Complementary | Design C explicitly. Measure dev, A, B and C if claiming an advantage over both. |
| Alternatives | Compare directly and keep one behavior. Record the retained and rejected assumptions. |
| Replacement | Explain which earlier behavior is removed and why. Preserve prior attribution. |
| Replication | Recheck the exact version and configuration. Document disagreements and negative evidence. |

The command checks both merge orders, including deletion and edit conflicts.
It highlights shared functions using names and syntax. Moved functions, shared
state and changed call sites still need human review. Use `--left-base` and
`--right-base` for explicitly known history. A clean text result cannot
establish that two ideas are compatible. A conflict leaves both inputs intact.

For the pinned [#8](https://github.com/zhoubay/hack-af/pull/8) and
[#28](https://github.com/zhoubay/hack-af/pull/28) example, set
`--base d85b1065d9dfb53b1c4c43c8c7380ede51db0224` to reproduce the original
comparison context. Both orders merge the Python text but conflict in
`RULES.md`. Trace `radius2` in `rank()`. The combined code measures the tip
from the centroid despite a comment suggesting the origin. Check compactness,
tip placement and later blocks separately. The [tip test](https://github.com/zhoubay/hack-af/blob/3c50f26333441d491a0ac57cc50bc29a26e2b48d/tests/test_r005_first_block_compactness.py#L35-L48)
illustrates a discriminating input. Run unfamiliar tests only in isolation.
The PR author reported a 1,000-case tie between alternatives. Matching scores
alone cannot demonstrate equivalent behavior.

Add `--combined FULL_SHA` to identify a separately authored C. Repeat
`--comparison path/to/comparison.json` for any available A, B and C reports.
Local objects must include each measured commit, including temporary GitHub
merge commits. Reports must share the same dev revision, panel, settings and
per-case baseline. For a local experiment report, `comparison_base` pins
the requested dev while `sources.base.commit` pins the frozen scoring baseline.
The table also counts matching candidate scores and
different validity statuses. Empty entries mean unmeasured. The tool runs
no prediction and cannot authorize a promotion. Use `--json` for automation.

## Decide what to merge

A and B can be [archived in the same round](rounds.md), in either order.
If C combines them, submit C independently, credit both sources and measure
it against the same baseline. Never add gains against the same base.

The maintainer selects the highest qualifying strict gain. Review behavior,
clarity, cost and any regression tests. The promotion must match the archived
`submission/` and improve on live `dev` in a fresh Full run. Preserve the
latest shared tests and source records. Review additions separately. Recheck any
moved base or head. [Register the receipt](../records/README.md#record-an-integrated-version)
after integration. The organizer handles blind evaluation separately.

## Review credit

An input listed in a report only establishes availability. Explain actual use
in the PR template and name the authors even if the code was rewritten.
Automatic publication includes verified read-only inputs. Authorized archives
retain their existing format. Reading a PR grants no permission to archive it.
Guided task references continue to use [the existing process](credits.md).

For an open collaboration, a maintainer can prepare a separate decision file.
This example illustrates the schema only. It has no effect on either PR.
Use a new positive decision ID. Replace the descriptions with your own
reviewed evidence and verify author identities and consent.

```json
{
  "id": 1,
  "target": {
    "pr": 28,
    "base": "d85b1065d9dfb53b1c4c43c8c7380ede51db0224",
    "head": "3c50f26333441d491a0ac57cc50bc29a26e2b48d"
  },
  "roles": ["implementation"],
  "reason": "Separated the two terms and added a distinguishing test.",
  "sources": [
    {
      "source": {
        "pr": 8,
        "base": "d85b1065d9dfb53b1c4c43c8c7380ede51db0224",
        "head": "d7bad2a131dca00036f585f09e63787c4e70d8eb"
      },
      "kind": "compares",
      "reason": "Compared the two variants on the same baseline."
    }
  ]
}
```

- Each target or source can instead be `{"experiment":"<64-character measurement ID>"}`.
  Fetch the exact PR commits locally first. Use their original unique merge
  base with dev. For an integrated PR this is determined against the first
  parent of the actual merge commit. The tool requires the current GitHub
  head to match. If it moved, use an authorized archived version or re-review.
  A PR adding one validated round experiment with a changed `submission/`
  tree can be a target or source. Author tests alone do not qualify.
  For a merged archive the entire experiment directory must match the PR head.
  Quick adoption still requires an integrated change to the official predictor.
- Roles are `idea`, `implementation`, `integration`, `replication` and
  `counterexample`. Describe a direct use with `uses`, `rewrites`, `replicates`,
  `improves`, `challenges`, `compares` or `replaces`. Omit read-only context. Supply
  `sources: []` for an original contribution.
- Preview with `bin/hack-af attempts stage-links --file decision.json`.
  Verify the account, full diff, digest, specific use and permission. Replay
  with `--accept-sha256 DIGEST` only after review. This saves one local file
  under `records/credits/links/`. Add its integer ID and digest to
  `tools/open_credit.py` in the same maintenance PR. Run
  `bin/hack-af attempts check --branch origin/dev`, `make test` and `make history`.
  Corrections require a reviewed file and matching pin change together.
- Inspect `build/history/contributors.html` or run
  `bin/hack-af history --contributor LOGIN`. Self-citations are separate,
  repeated uses in one study count once per author, and open research roles
  do not confer a record or certify independent replication.

## Quick attribution

In a predictor PR, write one standalone line per [#32](https://github.com/zhoubay/hack-af/issues/32)
source in the description. For example, `Attribution: Q8184537485 Reimplemented the uncapped decoder.`
Use `Attribution: independent` when you used no Quick source. Cite any other
references separately. A matching score confers no method credit.

The Full comparison summary checks the proposed merge against [reviewed Quick
experiments](../records/quick-experiments/README.md) even without a citation.
Each side is compared to its own base. Shared additions or deletions in Python
can flag a rewrite. Function names, rule IDs and case agreement add context.
The bounded index can miss moved code or rewrites, and unrelated edits can
overlap. To repeat the scan
locally with trusted tools and the exact Git objects, run
`python3 -IB tools/attribution_review.py --base BASE_SHA --candidate MERGE_SHA`.

The dedicated App [imports completed requests](../records/quick-experiments/README.md)
in batches. The original author needs no PR, experiment tag or additional report.
The **Contribution attribution** check uses trusted dev code to inspect the test
merge as Git objects. A complete declaration with no unresolved sources passes.
For a match or citation, check the linked lines and explain any omission.
[Automatic review](attribution.md#three-stage-review) resolves well-supported
cases and posts a separate receipt per source. To contest a decision, post
`/hack-af appeal QID DIGEST` on the PR using the exact line on that receipt.
For a dispute or an override, the repository owner, distinct from the submitter,
posts a new unedited comment using the exact ID and digest from the bot.

```text
/hack-af attribution Q8184537485 DIGEST rewrites Removed the length cap and penalty for long helices.
Implementation: Implemented a linear decoder and regression tests.
```

Use `uses`, `rewrites` or `improves` for adoption, with the same implementation
description on each adopted source. The author must explicitly cite it.
For `independent` or `unrelated`, give a reason on the first line and omit the
second. Post a new decision to supersede one. Changes to the declaration,
base, head, merge tree or source evidence invalidate earlier approval.
Only confirmed sources with current public credit permission can appear on
the board. A later opt-in can unlock an otherwise complete review.

After integration the App checks the decision comments against the actual merge
parents and tree and proposes the decision in a registration PR. See
[deployment and acceptance](attribution.md). For a manual correction or
backfill, use [the maintainer decision process](#review-credit). Replace the
illustrative PR number and placeholders with the original unique merge base,
final PR tip and actual two-parent integration on dev.

```json
{
  "id": 1,
  "target": {"pr": 42, "base": "BASE_SHA", "head": "HEAD_SHA", "merge": "MERGE_SHA"},
  "roles": ["implementation"],
  "reason": "Implemented the linear decoder and regression tests.",
  "sources": [{
    "source": {"quick": "Q8184537485"},
    "kind": "rewrites",
    "reason": "Removed the length cap and penalty for long helices."
  }]
}
```

The source reason describes the original method. The target reason describes
the implementation. Only `uses`, `rewrites` and `improves` qualify
as adoption. Cite one Quick ID per exact candidate. Matching PR and archive
aliases collapse into that source. Resolve conflicting identities or uses
before approval. Staging checks the latest consent and requires the original
Git objects when no patch was retained. The reviewed decision pins the
source evidence and integration independently of the score.

For a round promotion, keep the final PR as the review target. Registration
traces the copied program back to the exact experiment merge and credits
the promotion PR author for integration. The public board names the original
experiment PR author when verified, otherwise it links to the experiment.
The Quick baseline must precede that experiment on the official branch.

Only a [registered Full promotion](../records/README.md#register-a-full-promotion)
shows the roles on its existing row. This never creates Git co-authors,
adds scores or changes the promotion rule. Anyone can [request a correction](https://github.com/zhoubay/hack-af/issues/new?template=attribution.md)
with the Quick ID, PR and supporting evidence. Keep the reason in the
correction PR, update affected decisions and pins, then rebuild history.
Do not rerun evaluation or edit historical score receipts.

## 中文

引用 [#32 快评](https://github.com/zhoubay/hack-af/issues/32)时，在 PR 正文中为每个来源单独写一行，
例如 `Attribution: Q8184537485 重新实现取消螺旋长度限制的规则。`。没有采用快评来源时写
`Attribution: independent`。机器人会在 PR 中列出疑似来源和审核命令。即使漏填，
Full 评测摘要也会检索已审核的快评记录。相同分数、同一函数或相近改动都只供复核。
维护者核对原作者、请求、基线、候选提交、官方回执和公开署名授权，检查最终合入代码，
按[示例](#quick-attribution)记录采用关系。快评作者无需另开 PR 或重复归档。
实际登记的 Full 成绩只记一次。轮次晋级时，审核仍绑定最终 PR，榜单分别展示方法来源、
原实验实现者和晋级提交者。无法核实原实验 PR 作者时，展示实验链接。任何人均可凭原始编号、
后续 PR 和代码证据[申请纠错](https://github.com/zhoubay/hack-af/issues/new?template=attribution.md)。
作为方法来源的快评，其基线须早于原实验在 `dev` 上的收录提交。

在完整克隆中先用 `bin/hack-af brief` 区分本地开发分支、已登记的全量基线与最佳纪录。
离线候选只代表固定快照。运行 `brief --online` 查看开放 PR、作者、版本、共同文件和可用的只读参数。
工具最多展开前 30 项，未查到的条目见 `not_inspected`。如果 `local_matches_upstream` 为假，先取回最新官方分支。
在 fork 中指定 `--branch upstream/dev`。Windows 可以用 `.\bin\hack-af.cmd` 读取简报、审查已取回的版本。
完整任务仍需 Linux。只把 GitHub 凭据留在宿主机。

[上方示例](#inspect-without-applying)用 `--reference-pr 编号@完整提交号` 固定两份开放 PR，
只读查看，不把任一份覆盖到工作区。与归档参数合计最多八个不同来源。只给编号会选择当时的最新版本。
在当前 Agent 会话中，规划和启动都要传相同的固定版本。不能把普通 PR 号填进归档的父记录。
轮次投稿在实时简报里标为 `experiment_snapshot`。列出的路径属于完整快照，同名不代表冲突。
固定引用和组合审查读取归档里的程序。请分别提供单份实验的头提交或单次合入提交。

执行 `combination-review` 后，先看双方改了什么、文本是否冲突，再找能区分行为的输入。
#8 和 #28 的 Python 文本可以合并，说明文件却有冲突。跟踪 `rank()` 中的 `radius2` 就会发现，
合成代码的末端惩罚仍然使用质心。两者应当作为替代方案比较。单份候选有收益，不代表组合也有收益。
需要比较组合时，单独提交 C，传入 `--combined`，每份已有报告用一个 `--comparison`。
未测就留空，旧基线的收益不能相加。评审者可以直接选择整合后的版本，保留其他作者的贡献。

[署名示例](#review-credit)说明如何对跨 PR 和跨实验的实际采用进行审核。
自动记录的输入列表只表示曾经可以查阅。作者说明沿用、重新实现、检验或替代的具体行为，维护者再核对版本、
身份、授权与证据。预览、确认写入本地、固定摘要并提交维护 PR 是三个独立步骤。
后续代码被替换时，保留历史贡献。同一作者的引用单列，只有实际合入且已登记凭证的版本才能进入开发榜。
