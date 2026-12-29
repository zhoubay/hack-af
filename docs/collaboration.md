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
An already fetched historical pair remains reviewable after the PRs close.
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
per-case baseline. The table also counts matching candidate scores and
different validity statuses. Empty entries mean unmeasured. The tool runs
no prediction and cannot authorize a promotion. Use `--json` for automation.

## Decide what to merge

When A lands first, refresh B and measure only the remaining change against
the new dev. If C incorporates both open proposals, reviewers can evaluate C
directly. Do not require A and B to land first. For ties between overlapping
proposals, review behavior, clarity, cost and tests. Keep the evidence for
both. Once one lands, an exact tie against dev fails the promotion gate.

The owner reviews one final merge at a time. Require the current paired
full check, both sides fully valid, strictly increased mean fixed TM-score
and a white-box review. Recheck any moved base or head. Integrate through
`dev`. [Register the receipt](../records/README.md#record-an-integrated-version)
separately after integration. Never add two gains against the same base.
The organizer handles blind evaluation separately.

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
- Roles are `idea`, `implementation`, `integration`, `replication` and
  `counterexample`. Describe a direct use with `uses`, `rewrites`, `replicates`,
  `challenges`, `compares` or `replaces`. Omit read-only context. Supply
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

## 中文

在完整克隆中先用 `bin/hack-af brief` 区分本地开发分支、已登记的全量基线与最佳纪录。
离线候选只代表固定快照。运行 `brief --online` 查看开放 PR、作者、版本、共同文件和可用的只读参数。
工具最多展开前 30 项，未查到的条目见 `not_inspected`。如果 `local_matches_upstream` 为假，先取回最新官方分支。
在 fork 中指定 `--branch upstream/dev`。Windows 可以用 `.\bin\hack-af.cmd` 读取简报、审查已取回的版本。
完整任务仍需 Linux。只把 GitHub 凭据留在宿主机。

[上方示例](#inspect-without-applying)用 `--reference-pr 编号@完整提交号` 固定两份开放 PR，
只读查看，不把任一份覆盖到工作区。与归档参数合计最多八个不同来源。只给编号会选择当时的最新版本。
在当前 Agent 会话中，规划和启动都要传相同的固定版本。不能把普通 PR 号填进归档的父记录。

执行 `combination-review` 后，先看双方改了什么、文本是否冲突，再找能区分行为的输入。
#8 和 #28 的 Python 文本可以合并，说明文件却有冲突。跟踪 `rank()` 中的 `radius2` 就会发现，
合成代码的末端惩罚仍然使用质心。两者应当作为替代方案比较。单份候选有收益，不代表组合也有收益。
需要比较组合时，单独提交 C，传入 `--combined`，每份已有报告用一个 `--comparison`。
未测就留空，旧基线的收益不能相加。评审者可以直接选择整合后的版本，保留其他作者的贡献。

[署名示例](#review-credit)说明如何对跨 PR 和跨实验的实际采用进行审核。
自动记录的输入列表只表示曾经可以查阅。作者说明沿用、重新实现、检验或替代的具体行为，维护者再核对版本、
身份、授权与证据。预览、确认写入本地、固定摘要并提交维护 PR 是三个独立步骤。
后续代码被替换时，保留历史贡献。同一作者的引用单列，只有实际合入且已登记凭证的版本才能进入开发榜。
