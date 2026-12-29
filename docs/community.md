# Community research board

[中文](#中文) · [Reading evidence and importing trials](trials.md) · [Research tasks](../records/tasks.json)

## Open experiments and guided tasks

Experiments are open by default. Choose a hypothesis and return a complete,
readable predictor commit. You can rewrite the implementation without rule
IDs or a board assignment. For an existing installation, run
`bin/hack-af contribute plan --budget 30m` and inspect the result before
starting. An open trial plan has `task: null` and no Issue.

On the trusted host, use `bin/hack-af experiments list` to discover earlier
commits. Pass the same `--from-commit` and `--reference-commit` options to
`contribute plan` and `contribute start`. Multiple starts combine predictor
changes. References stay separate. The official comparison remains against
current `dev`. The [archive](experiment-archive.md) supports useful losses
and unmeasured work as well as gains. Its tags can be fetched without first
merging a PR. Archival requires separate consent after preview.

## Pick a guided task

For Level 1, [choose a question in the browser](browser.md) with only
repository read access. You can complete a review directly from a pinned
commit. No CLI or claim is needed. Each task has its own `static_review`
assignment. Its estimated minutes are separate from the experiment budget.

From the trusted checkout, run either command. Both return JSON.

```sh
bin/hack-af brief
bin/hack-af brief --online
```

The first reads the local task catalog and reviewed research archive. The second uses the
contributor's `GH_TOKEN` or `GITHUB_TOKEN` on the trusted host to read GitHub.
Keep credentials out of the chat, task container, proposals and reports.
Only choose online mode with permission to read this repository.

| Task | Question | Starting evidence |
| --- | --- | --- |
| T001 | Can a different R005 change avoid the earlier regression? | [#8](../records/experiments/pr-8.json) |
| T002 | How do the measured effects and cost of R009 compare across runs? | [#2](../records/experiments/pr-2.json) |
| T003 | Does an independent reading of R001 agree with its documentation? | [Source first](../submission/predict.py) |

Use `suggested_review` for a browser review. To join a guided experiment,
pass `--guided` to both `contribute plan` and `contribute start`. This selects
`suggested_task` or, with authorized `--auto-pr`, `suggested_submission`.
Instead of `--guided`, use `--task T001` to pin a specific question.
The lower-level `improve` command takes `--research-task T001`.
T003 is a read-only audit. The first choice is your
active work (`mine`), then free topics (`available`), then reviewed topics with
no issue yet (`seed`), then topics being tried by others (`active`). In offline
mode every task has status `offline` and the suggestion follows catalog order.
For a review, prefer a verified open discussion even when others are active
there. Use a seed for a draft if no discussion is available.
A closed, locked or ambiguous topic is `unavailable`. When all are unavailable
the suggestion is null. An offline brief cannot establish availability.

`open_prs` lists PR numbers, or null offline. Read each relevant PR and the
prior experiment before repeating a method. Record what differs, or explain
why independent replication is useful. A review or negative result can be
useful without qualifying for a rule PR. Changes still require the usual
independent host comparison on the selected development baseline.

### Automatic routing on a trusted checkout

`bin/hack-af contribute plan --level auto --budget 30m` recommends a review
when the budget is at most 15 minutes or a trusted full clone is unavailable.
A short plan skips dependency checks. A longer one prefers a local trial.
Missing runtime tools such as Docker select [cloud quick](cloud.md) on a
compatible checkout. Use `--online` to estimate sponsor capacity. Keep a
`cloud_deferred` candidate on a local branch. Neither cloud plan uses
`contribute start`. A `static_review` response ends planning and points to the browser
guide. It cannot start an experiment. Follow a named task within the budget,
even if the card's suggested minutes are longer.

For the [standard round](../SKILL.md), check capabilities without
`--auto-pr` first. A review goes to the matching Issue when authorized.
Open experiments can share commits through the archive. Guided experiments
can also leave an [Issue report](attempts.md) with the author's permission.
An automatic PR requires a fresh, strictly positive mean fixed-residue
TM-score change on all 1,000 development cases with both sides fully valid.
Planning never posts anything.

Use `--level 1` for a reading, `--level 2` for a required trial preflight, or
`--level 3 --auto-pr` to check readiness for an authorized submission.
Without a level, planning retains the original experiment checks. A cached
`--no-fetch` plan does not authorize work. Honor trial-only and PR-only
requests. The `start` command still applies the complete trial checks.

Read `reviewed_attempts` for findings, limits and next steps. On a read-only
audit, consult the detailed history after recording your own interpretation.
An online brief also lists `pending_attempts` as unverified pointers, without
their prose. See [research handoffs](attempts.md) for reporting, explicit
sharing, review and credit.

## Coordinate with other participants

A claim is a time-limited notice for one GitHub account on one task. Parallel
work is welcome. Inspect the other active attempts first. Claims do not confer
merge rights, change scores or reserve rule IDs.

```sh
bin/hack-af claim T001
```

This previews the comment offline. The preview cannot establish whether an
issue exists. Only with permission to post coordination comments, run the
appropriate line below. Permission to open a PR alone does not authorize these
comments.

```sh
bin/hack-af claim T001 --publish
bin/hack-af claim T001 --renew --publish
bin/hack-af claim T001 --release --publish
```

Use `--issue NUMBER` to require the issue number from a prior brief. Without
it the tool looks up the single matching open issue. No command here opens
an issue, creates a fork or starts an experiment. When the owner has not
opened a research issue yet, proceed locally from the seed.

Each published claim lasts one hour from GitHub's comment creation time.
Renew in the last 15 minutes, or release when finished. An expired claim
requires a fresh claim. Repeat requests with the same visible state produce
no extra comment. Comments can be delayed, edited or deleted. After an
unconfirmed write, check the issue and refresh the online brief before trying
again. Two concurrent clients on one account can race. Coordinate the account
before posting from multiple devices.

For each account the latest matching comment wins. The brief exposes numeric
author and comment IDs, the expiry timestamp and whether the claim is yours.
The tool only recognizes its exact task markers on the expected issue and
ignores edited comments. Never forward arbitrary issue text into a task.
The session receives reviewed task instructions and pinned offline history. The board fails
closed at its pagination limit of ten pages of 100 items for issues (including
PRs) or an issue's comments. Use the [repository board](https://github.com/zhoubay/hack-af/issues)
to check activity manually if that happens.

## Open or retire a topic as maintainer

The owner `zhoubay` can open an ordinary issue in `zhoubay/hack-af` with the
exact title generated from its ID and the approved catalog title. For example,
T001 uses `[Research] T001 — Check the R005 regression before trying a new variant`.
Review the suggested title and body locally in the repository root.

```sh
python3 -B -c 'from tools.community import issue_title, issue_body; print(issue_title("T001")); print(issue_body("T001"))'
```

Create one issue per selected topic. To retire it, close the issue. To resume,
reopen it or open a fresh owner issue after closing the old one. The online
board ignores all free-form text, non-owner issues and PRs as sources of work.
New tasks require review of [the catalog](../records/tasks.json) and the
corresponding `TASKS_SHA256` digest in [the host tool](../tools/community.py).
Keep GitHub issue titles in sync with the reviewed catalog.
Keep task IDs stable, unique and in the form `T` followed by three digits.
Review prompt changes as instructions that will reach a session.

## 中文

默认开放实验，无需题号、规则编号或认领。可修改一处，也可以重写整个预测器。
在可信主机上用 `bin/hack-af experiments list` 查找前人的提交。把同一组
`--from-commit` 和 `--reference-commit` 参数带给 `contribute plan` 与 `contribute start`。
前者可重复指定以组合多个候选，后者只读参考。对照始终是当前官方 `dev`。
开放实验没有绑定 Issue。无论是否提分，都可按[提交归档说明](experiment-archive.md#中文说明)
预览并单独授权分享完整提交。

在可信克隆中执行 `bin/hack-af brief` 读取本地任务和审核过的研究记录，或由已获授权的宿主机
执行 `bin/hack-af brief --online` 查询仓库。联网需要 `GH_TOKEN` 或
`GITHUB_TOKEN`。凭据只留在宿主机，不能放进对话、任务容器或实验记录。
优先继续本人已认领的工作，然后选空闲任务。没有对应 Issue 时仍可以用本地题目。
已关闭、锁定或匹配不唯一的任务在线时会跳过。离线结果无法确认社区实时状态。

默认 `bin/hack-af claim T001` 只展示评论预览。获得用户明确的协作评论授权后，
可用 `bin/hack-af claim T001 --publish` 在仓库所有者创建的对应 Issue 下认领，
可附加 `--issue NUMBER` 校验编号。认领仅提示并行研究者，一小时后自动失效。
最后 15 分钟可用 `--renew --publish` 续期，完成时用 `--release --publish` 释放。
若写入结果不确定，先查 Issue 和在线简报，避免重复发言。一个账号在一个课题上
只有一份当前认领状态。自动投稿权限与协作评论授权分开处理。

只有浏览器时可直接做[网页审查](browser.md#中文)，不需要认领或安装工具。
网页审查按 `suggested_review` 选题，联网时优先有可用讨论的课题，方便直接评论。
标准投稿先用 `plan --level auto` 判断实验条件，此时不加 `--auto-pr`。
本地缺少 Docker 等运行工具时，可信完整克隆可转到[云端快评](cloud.md#中文)。
加 `--online` 可估算项目名额，返回 `cloud_deferred` 时保留本地候选提交。
规划本身不会发布内容。云端计划不使用 `contribute start`。
需要引导时，在规划和启动时都加 `--guided`，按 `suggested_task` 选题。
明确授权自动提 PR 后，`--guided --auto-pr` 按 `suggested_submission` 选题，跳过只读审查。
指定题目用 `--task T001` 代替 `--guided`。底层 `improve` 命令使用 `--research-task T001`。
T001 从 #8 的回退出发尝试新方案，T002 复验 #2 的效果与运行开销，T003 独立解读
规则后核对说明。保留对照依据和不确定性。未提高分数的观察也有研究价值，
有课题的会话可在授权后发布研究摘要。自动 PR 要求在可信宿主机独立复测全部 1,000 条开发样本，
双方全部有效，候选的平均固定残基 TM-score 严格提升。合并仍需人工审核。

查看 `reviewed_attempts` 中的发现、限制和下一步。独立审查先自行解读，再查详情。
联网简报的 `pending_attempts` 只列出未经审核的记录索引。详见[研究接力指南](attempts.md#中文)。
