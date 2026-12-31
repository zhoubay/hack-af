# Experiment rounds

[中文](#中文) · [First PR](first-pr.md) · [Branch policy](branch-policy.md)

Two authors can change the same line in `submission/predict.py`. Each experiment
PR adds one directory to `dev`. Only a separate promotion PR changes the official
predictor. The owner reviews and merges each PR. Releases still go from this
repository's `dev` to `main`.

A round is a group of submissions compared against one official starting
version under the same evaluation conditions. For example, twenty experiments
can all belong to round `000001`. Archiving any of them leaves the baseline
unchanged. The number counts community rounds, independently of PR numbers
and the local iterations requested by `improve --rounds`.

## Open a round

On a trusted checkout, a maintainer fetches `origin/dev` and runs

```sh
git fetch origin dev
bin/hack-af round open
```

Review the printed diff, push the **printed branch** and open a PR to `dev`.
Merge that PR before accepting submissions. The next numbered
`records/rounds/000001/round.json` pins the exact opening commit, predictor tree,
public index, seed, timeout, panel size and Git objects for the evaluator and
Linux amd64 build. The benchmark tree includes both Dockerfiles, the base image
pins, compiler, dependency hashes and data. Each measured report records the
actual runner and scorer image IDs. Changes to the pinned inputs require a new
round. Opening another round ends the previous one even if nobody was promoted.

## Submit from your working tree

Fetch the latest official `dev`. Work on your own research branch. Include the
method and data provenance in `submission/RULES.md` and add standalone
`tests/test_predictor_*.py` regressions. With an existing direct fork, use
`--base upstream/dev` and add `--fork YOUR_LOGIN` only when publishing.
On Windows use `bin\hack-af.cmd`.

```sh
bin/hack-af submit --method "Explain what changed" --source "Credit the input and its version"
```

This is a local preview. Plain `bin/hack-af submit` uses the rules document
as the method and identifies the official baseline as a source. Repeat
`--source` for additional references. The tool captures the working files,
including uncommitted edits and new non-ignored sources. It keeps your branch,
index and working tree in place. Check the entire printed diff and the commit
author before sharing. Keep private files and credentials out of these paths.

For example, `experiment/20261231-a8f3c291` contains one directory under
`records/experiments/20261231-a8f3c291/` with the following files.

- `experiment.json` holds the round number, method and sources. GitHub assigns the PR number.
- `submission/` contains the entire program, data and `RULES.md`.
- `rules/` contains the optional catalog, provenance and readme when present.
- `tests/` contains the predictor regressions. Existing tests count towards the
  package requirement. The tool collects them even if you wrote no new tests.
  Engineering tests stay outside the package.

After authorization, push the printed branch and open a PR to `zhoubay/hack-af:dev`
using the [template](../.github/pull_request_template.md). On a trusted publishing
host with the project's existing GitHub client configured, the printed
`bin/hack-af submit --confirm FULL_PREVIEW_SHA` command can push and open or
update the experiment PR. No PR number or score is supplied. To revise a local
proposal, run `bin/hack-af submit --update 20261231-a8f3c291` and review the
new commit. This keeps the date of the first submission in local time. After
archival, start a new ID. Existing `experiments` tag commands remain separate.

The [automatic publisher](improve.md#5-submit-only-after-review) uses the
same archive layout for an eligible Full gain. It takes the program from
the reviewed candidate bundle and keeps the original `harbor/<candidate_commit>`
branch name for trial lookup. The PR head is the separate archive commit.

## Review the score

The required **Public paired evaluation** checks both live merge parents and
inspects Git objects with trusted tools. Experiment PRs may add only one new
package. Isolated tests run against the proposed merge and the packaged code.
Both the frozen baseline and the nested predictor must give **1,000 valid
predictions** in the same public ID order. The score in Checks includes both
means and the signed difference. Ties and losses qualify for archival after
source, licensing and white-box review. Manual runs and contributor-supplied
scores cannot qualify a version.

If another PR lands, update the proposal branch as required by branch protection.
An unchanged prediction tree and round can reuse the same PR's verified Full
comparison. The read-only job checks the Actions run, PR, trusted workflow
trees, artifact digest, source hashes, public cases and both means. It still
rechecks the merge, tests and live revisions. Changed program files, including
`RULES.md`, get a new comparison. A missing, expired (30 days) or unverifiable
artifact also causes a fresh measurement. A superseded round cannot be reused.

## Select a promotion

Compare the **unrounded** Full means in the PR checks for eligible, already
merged experiments in the current round. Choose the highest strict improvement.
If none qualifies, keep the official predictor and open the next round.
Selection and source review are manual. To inspect an archived file and
prepare a promotion PR from the latest official dev, run

```sh
git fetch origin dev
git show origin/dev:records/experiments/20261231-a8f3c291/submission/predict.py
bin/hack-af round promote 20261231-a8f3c291
```

Review the printed branch, link the original experiment PR and credit its
authors. Include the applicable attribution declaration in the PR body.
The proposed `promotion.json` binds the chosen ID and archived tree. The
predictor, rules and predictor tests must match it exactly. The job runs
a **fresh Full comparison against current dev**. Both sides must be fully
valid and the new mean must be higher. A tie cannot be waived. A merged
promotion closes the round. The next round can then use the new predictor.

## 中文

一轮是共用同一份官方起点和评测条件的一批投稿。比如有 20 份实验参加第一轮，
它们都写 `000001`，各自有独立的实验编号。任何一份先收录，其他投稿的比较起点
都不变。晋级 PR 合入，或维护者直接开启下一轮，这一轮就结束。这里的轮次与
PR 号、个人在 `improve --rounds` 中指定的本地试验次数分别计数。

1. **开轮**　维护者先获取最新的 `origin/dev`，运行 `bin/hack-af round open`。
   审核输出的差异，推送工具打印的分支并向 `dev` 开 PR。合入后，
   `records/rounds/000001/round.json` 固定这一轮的官方提交、评测程序、数据和环境。
2. **投稿**　在自己的研究分支上修改 `submission/`、规则和回归测试。
   运行 `bin/hack-af submit --method "方法说明" --source "来源与版本"`。
   直接运行 `bin/hack-af submit` 时，方法指向 `submission/RULES.md`，来源默认记录本轮基线。
   首次投稿使用本地年月日和随机的八位十六进制编号，预览会包含工作区未提交的代码。
   原分支、暂存区和工作区不变。Windows 使用 `bin\hack-af.cmd`。
   当前工具也会收集已有的预测器测试，检查的是整份实验包是否带测试，不要求每人新写一份。
3. **确认**　核对预览和作者信息后，推送打印的实验分支，向 `dev` 开 PR。
   也可在已配置发布权限的可信主机上使用打印的 `--confirm` 命令。使用 fork 时指定
   `--base upstream/dev`，发布时加 `--fork 自己的登录名`。合入前可用
   `bin/hack-af submit --update 20261231-a8f3c291` 保留原编号并更新预览。
   [自动投稿](improve.zh-CN.md#5-审阅后再投稿)沿用相同的实验目录结构，从复核过的候选包取文件。
   保留 `harbor/<candidate_commit>` 分支名用于反查，提交给 GitHub 的是独立归档版本。
4. **收录**　在 PR 的 Checks 中查看同一批 1,000 条公开开发样本的双方均分和差值。
   双方预测全部有效时，持平和退步也可审核收录。另一份实验先合入后，按分支保护要求更新
   投稿分支即可。相同轮次和预测器可复用本 PR 的可信成绩。投稿代码或评测条件变化、
   凭证过期或无法核验时，需重新评测。评测条件改变时先重新开轮。
5. **晋级**　维护者按未舍入均分，手动选择已收录、合规且严格涨分的最高分方案。
   运行 `bin/hack-af round promote 20261231-a8f3c291`，核对后另开晋级 PR，
   注明原 PR、作者和来源。系统逐文件核对并与最新 `dev` 全量复测。仍然涨分且审核通过后，
   由所有者合并。无人涨分就沿用原版开启下一轮。正式发布仍走 `dev → main`。
