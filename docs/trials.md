# From a Harbor trial to a reviewed change

[中文](#中文) · [Contributor workflow](improve.md) · [Task on Hub](https://hub.harborframework.com/tasks/zhoubay/hack-af-improve)

## Read past experiments first

Open experiments use whole predictor commits. On the trusted host, use
`bin/hack-af experiments list` to discover [archived candidates](experiment-archive.md)
and `bin/hack-af experiments fetch "$ID"` to retrieve one. Repeated
`--from-commit` options on a new local `improve` or `contribute` run can combine
predictors. Use `--reference-commit` to inspect other inputs without applying
them. The published Hub task carries a fixed history and cannot query this
live archive. It returns a proposal for independent host review.

Use a full trusted clone and fetch the upstream `dev` branch. The offline history
command defaults to `origin/dev`. In a fork, add `--branch upstream/dev`.

```bash
git fetch origin dev
bin/hack-af history --rule R005
bin/hack-af history --experiments 8
bin/hack-af history --task T001
bin/hack-af history --commit 75430fe
bin/hack-af history --diff 75430fe 8d5d105
```

Inside a task that contains history, use `python -IB /opt/af/history.py` with
the same query flags. The task reads a fixed snapshot without a GitHub
credential or network access. A diff reports the two submission fingerprints
and whether they differ. If both revisions have valid optional indexes, it
also compares rule fingerprints, implementation identity and dependencies.
An empty rule diff cannot establish that the predictor stayed the same.
The snapshot excludes arbitrary historical files, raw Git
objects, commit messages and Git author details. [Reviewed handoffs](attempts.md)
carry GitHub attribution and issue references. The Harbor projection omits
local Trial IDs.

Integrated history follows the first parent of the selected baseline. Only
committed evidence counts for the development leaderboard. Experiment records
are separate. For example, the R005 and R009 proposals each lost ground on
100 examples after improving on the first 12. Inspect the exact base, candidate,
panel and runtime source before comparing results. Do not add deltas across
runs. The records include reviewed patch excerpts, not all PR discussions.
To add a record, check the source and attribution, remove private text, commit
the JSON as `records/studies/pr-N.json` and review its SHA-256 entry in
`tools/research_history.py`. Only records from the trusted generator whose
experiment baselines are on the selected first-parent line can enter the task.

## Retrieve a trial

Start in the trusted clone. Use a Python 3.12+ environment with
`harbor==0.31.0` and `harbor-framework-client==0.11.0` installed. The CLI uses
`python3` or the interpreter specified by `PYTHON`. Sign in with your own
Harbor account authorized to read both the trial and the private package.
Copy the trial UUID from the job page. The job UUID identifies the whole run.

```bash
harbor auth login
branch=origin/dev  # use upstream/dev in a fork
read -r -p 'Trial UUID> ' trial
bin/hack-af import-trial --branch "$branch" --trial-id "$trial" --check-only
```

A static check does not run the predictor or submit a PR. Inspect the generated
`review/review.md` and `review/changes.patch` under the printed run directory.
For an independent 12-case comparison, prepare the standard Linux Docker
images and run the command again without `--check-only`.

```bash
make setup
bin/hack-af import-trial --branch "$branch" --trial-id "$trial"
```

The importer checks the requested UUID, job, exact task identity, package
digest, revision tag, current dev SHA and independent verifier result. A
hosted job can unpack the pinned package under a temporary name. The remote
job must bind that local copy to the official package digest. Uploaded
results are labeled separately. All trials still require a fresh host review.

The host retrieves a signed single-trial archive and keeps the proposal,
verification report and a reduced result record. Limits are 64 MiB compressed,
128 MiB expanded and 4,096 members. A missing archive, mismatched baseline,
invalid path, link, regrade or installation-only run stops import. Keep output
directories private. Never commit signed URLs, credentials or raw traces.

## Preserve a historical trial

If `dev` has moved, set `OLD_BASE` to the full 40-character original SHA.
The selected commit must lie on the trusted development first-parent line.

```bash
bin/hack-af import-trial --branch "$branch" --trial-id "$trial" \
    --archive-base "$OLD_BASE" --out build/historical
```

Use `--local-dir "$trial_dir"` in place of `--trial-id "$trial"` for a local
trial. The host checks the original identity and remeasures on the requested
baseline. To share the candidate, preview the
[archive record](experiment-archive.md#preview-a-contribution) using
`--review build/historical/review`. The same preview works for a current
review including a tie or regression. Confirming an archive is a separate
action. An archive-only import cannot submit a PR. To promote an earlier
idea, start a new local trial against current `dev` with the archived commit
as an input. Never edit `base_commit.txt` to relabel a trial.

## Publish and look up a reference

Read the [submission conditions](improve.md) first. The next command may
create a fork, push a branch and open a PR. Use a GitHub credential only
on the trusted host. Both sides must be fully valid on all **1,000** public
development examples. The candidate must strictly increase mean fixed-residue
TM-score over current `dev`. Each attempt imports and evaluates again.
Quick and extended results, archived measurements and ties cannot qualify.

```bash
bin/hack-af import-trial --branch "$branch" --trial-id "$trial" --tier full --auto-pr
```

With `--auto-pr`, an [open round](rounds.md) is required. A qualifying Full gain
creates an experiment archive PR. The measured candidate and the pushed archive
have separate commit IDs in the receipt. Promotion is a separate review.
The PR discloses the source, task digest, revision, job and
trial UUIDs and the normal job URL to repository readers. A link does not
grant Harbor access. A qualifying second trial for the exact same open PR
can add one reference comment by the PR author. Retargeted, closed, changed
or ambiguous submissions still stop. Repeating a known link adds no comment.
The local `run.json` and `round.json` also retain the confirmed PR URL.

Use a GitHub token with read access to PRs and comments for reverse lookup.
The following commands query GitHub without changing a PR or a Hub job.
Replace the sample PR number with the number returned by submission.

```bash
bin/hack-af find-trial --trial-id "$trial"
bin/hack-af find-trial --pr 123
```

Lookup uses versioned PR records and follow-up comments by the PR author.
Search indexing can lag. Try the PR number directly if necessary. These
records are editable discovery hints. Use `import-trial` for verification.
Existing PRs without a recorded trial cannot be linked retroactively by guessing.

For a local Harbor run, `bin/hack-af import-trial --local-dir "$trial_dir"`
accepts the directory containing `result.json`, `lock.json`, `artifacts/`
and `verifier/`. Local records carry the original UUIDs and lock digest but
do not claim a Hub revision or URL. When only the proposal directory survives,
use `bin/hack-af improve --proposal "$proposal"` without a trial attribution.
An uploaded trial can be linked through its Hub UUID if it references the
official registry package. Uploading an unrelated local task is insufficient.

## 中文

### 先了解已有实验

开放实验按完整预测器提交接力。可信宿主机可以用 `bin/hack-af experiments list`
查询[实验归档](experiment-archive.md#中文说明)，用 `experiments fetch ID` 取回指定提交。
本地新实验支持多个 `--from-commit` 组合起点，也可用 `--reference-commit` 只读参考。
Hub 上的任务只有固定快照，运行时不能上网获取归档或提 PR。

在完整可信克隆中更新 `origin/dev`，fork 用户使用 `upstream/dev`。执行
`bin/hack-af history --rule R005` 查看规则演变，或执行
`bin/hack-af history --experiments 8` 查看 #8 的假设、审核过的补丁和各档成绩。
`--commit` 查询某个集成版本，`--diff A B` 对比完整程序包指纹。两个版本的可选规则索引都有效时，
还会对比规则指纹、实现和依赖。规则差异为空不能证明程序相同。
任务内用 `python -IB /opt/af/history.py` 加相同查询参数。历史固定在基线提交，
不包含原始 Git 仓库、Git 作者信息和任意历史文件，无需网络或 GitHub 令牌。
用 `--task T001` 或 `--attempt ID` 查[审核过的接力记录](attempts.md#中文)，
其中保留 GitHub 署名与来源，Harbor 历史里省略本地 Trial 编号。

第一父链和已提交的评测回执用于追踪已合入版本。#2 与 #8 的实验记录单列，
不计入排行榜。比较时应核对基线、候选、样本数和运行环境。
补充人工研究记录时，在可信生成器中添加经审核的 `records/studies/pr-N.json`。
#2 和 #8 的旧记录继续保留在 `records/experiments/` 原位置。
同步核对 `tools/research_history.py` 中的摘要。只有实验基线都出现在该版本的
第一父链上，相关记录才会进入任务。

### 导入与复测

使用 Python 3.12+、Harbor 0.31.0 和 harbor-framework-client 0.11.0。
在可信主机上用自己的 Harbor 账号登录，确保有权读取任务包和该次 Trial。
复制 Job 页面中的 Trial UUID。先按上方示例加 `--check-only` 静态检查，
审核输出目录的 `review/review.md` 和 `review/changes.patch`，再执行
`make setup` 并去掉 `--check-only` 做 12 条 Docker 复测。

导入会核对任务、版本、摘要、基线、Job、Trial 和独立验证记录。
临时归档上限为压缩后 64 MiB、解压后 128 MiB、4,096 个条目。
仅保留提案、验证报告和精简结果。托管运行标为 `hosted`，用户上传的运行
标为 `uploaded`。运行失败、重评分、缺少产物或基线与所选版本不符时停止。
若 `dev` 前移，要在原始版本上复测并归档，可指定 `--archive-base "$OLD_BASE"`，
其中 `OLD_BASE` 必须是官方开发第一父链上的完整原始提交号。再用
`experiments publish --review` 预览和核对，确认后才会写入标签。
旧版导入不能与 `--auto-pr` 联用。要提 PR 请从当前 `dev` 重新实验。

已有本地 Trial 目录时用 `import-trial --local-dir`，来源为 `local`，
只记录本地锁文件摘要和运行编号。只剩提案时仍可用 `improve --proposal`，
不会推断缺失的实验身份。

### 投稿与反查

显式加 `--auto-pr` 后，程序先检查[本轮投稿](rounds.md#中文)是否开放，再导入、复测。满足条件时可能创建 fork、
推送分支和提交 PR。必须在全部 1,000 条开发样本上独立复测，双方全部有效，
且候选的平均固定残基 TM-score 严格高于当前 `dev`。12 条、100 条和归档成绩只作参考。
自动投稿只新增实验目录。回执分别记录实测候选和提交给 GitHub 的归档版本。晋级需另行审核。
提交会向仓库读者披露实验来源、编号、任务版本和摘要。Hub 链接沿用原访问权限。
同一候选的另一次合格实验可在原 PR 追加一条关联评论。已改投、已关闭、
匹配不唯一或分支已变更时停止。

在可信主机配置可读取 PR 和评论的 GitHub 凭据，用 `find-trial --trial-id`
反查 PR，用 `find-trial --pr` 列出该 PR 的实验。索引由 GitHub 上的 PR 正文和
作者的关联评论组成，不会回写 Hub。搜索索引可能有延迟。关联记录可被编辑，
不能作为成绩或来源证明，仍需通过 `import-trial` 核验。
