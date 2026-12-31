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
method and data provenance in `submission/RULES.md`. Author tests are optional.
With an existing direct fork, use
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
- `tests/` is optional. The preview collects new or edited standalone
  `tests/test_predictor_*.py` files. Unchanged shared tests and engineering
  tests stay out. Two experiments can use the same test filename.
  Add `--no-tests` to a preview or update to keep your tests local.

After authorization, push the printed branch and open a PR to `zhoubay/hack-af:dev`
using the [template](../.github/pull_request_template.md). On a trusted publishing
host with the project's existing GitHub client configured, the printed
`bin/hack-af submit --confirm FULL_PREVIEW_SHA` command can push and open or
update the experiment PR. No PR number or score is supplied. To revise a local
proposal, run `bin/hack-af submit --update 20261231-a8f3c291` and review the
new commit. This keeps the date of the first submission in local time. Each
update takes a new snapshot. Earlier previews remain in the branch history,
so omitting a file later does not remove it from earlier commits. After
archival, start a new ID. Existing `experiments` tag commands remain separate.

The [automatic publisher](improve.md#5-submit-only-after-review) uses the
same archive layout for an eligible Full gain. It takes the program from
the reviewed candidate bundle and keeps the original `harbor/<candidate_commit>`
branch name for trial lookup. The PR head is the separate archive commit.

## Review the score

The required **Public paired evaluation** checks both live merge parents and
inspects Git objects with trusted tools. Experiment PRs may add only one new
package. The project runs its shared tests on the proposed merge. If you
include tests, they run in a separate isolated container against your archived
program. They must run at least one test with no skips or failures. The report
distinguishes absent tests from passing ones. A reused score never skips this
step. Static checks and the Full validity requirement apply to every experiment.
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
The proposed `promotion.json` binds the chosen ID and the whole archive.
Only that record and `submission/` may change. The new `submission/` must
match the archived program exactly, including `submission/RULES.md`, data
files and deletions. The job runs a **fresh Full comparison against current
dev**. Both sides must be fully
valid and the new mean must be higher. A tie cannot be waived. A merged
promotion closes the round. The next round can then use the new predictor.

### Review tests and sources separately

The latest `dev` keeps its own `tests/` and `rules/` unchanged. The experiment
retains its tests, source list and optional catalog. The preview prints commands
to inspect them. Before merging, check `experiment.json`, `submission/RULES.md`
and any archived provenance against the authors and sources in the PR.

Use a separate maintenance PR to adopt a useful test or add credits to
`rules/provenance.md`. Preserve previous credits and link the experiment.
The shared suite still runs on the promoted program. If an existing test
depends on an implementation detail that changed, review the test separately
and keep the behavior it was meant to protect covered before promoting.

## 中文

一轮是共用同一份官方起点和评测条件的一批投稿。比如有 20 份实验参加第一轮，
它们都写 `000001`，各自有独立的实验编号。任何一份先收录，其他投稿的比较起点
都不变。晋级 PR 合入，或维护者直接开启下一轮，这一轮就结束。这里的轮次与
PR 号、个人在 `improve --rounds` 中指定的本地试验次数分别计数。

1. **开轮**　维护者先获取最新的 `origin/dev`，运行 `bin/hack-af round open`。
   审核输出的差异，推送工具打印的分支并向 `dev` 开 PR。合入后，
   `records/rounds/000001/round.json` 固定这一轮的官方提交、评测程序、数据和环境。
2. **投稿**　在自己的研究分支上修改 `submission/`，在 `submission/RULES.md` 说明方法和来源。
   运行 `bin/hack-af submit --method "方法说明" --source "来源与版本"`。
   直接运行 `bin/hack-af submit` 时，方法指向 `submission/RULES.md`，来源默认记录本轮基线。
   首次投稿使用本地年月日和随机的八位十六进制编号，预览会包含工作区未提交的代码。
   原分支、暂存区和工作区不变。Windows 使用 `bin\hack-af.cmd`。
   作者可以不写测试。默认只收集新增或改过的 `tests/test_predictor_*.py`，
   保存到这份实验的目录里。预览和更新时可加 `--no-tests` 把自测留在本地。
   更新不会改写早期预览的提交历史。
3. **确认**　核对预览和作者信息后，推送打印的实验分支，向 `dev` 开 PR。
   也可在已配置发布权限的可信主机上使用打印的 `--confirm` 命令。使用 fork 时指定
   `--base upstream/dev`，发布时加 `--fork 自己的登录名`。合入前可用
   `bin/hack-af submit --update 20261231-a8f3c291` 保留原编号并更新预览。
   [自动投稿](improve.zh-CN.md#5-审阅后再投稿)沿用相同的实验目录结构，从复核过的候选包取文件。
   保留 `harbor/<candidate_commit>` 分支名用于反查，提交给 GitHub 的是独立归档版本。
4. **收录**　在 PR 的 Checks 中查看同一批 1,000 条公开开发样本的双方均分和差值。
   项目会对拟合并版本运行公共测试。作者自测若有提交，就在隔离环境中用该实验的程序执行，
   至少运行一条且不能跳过或失败。复用分数时也要重跑。没交自测会显示未提供。
   双方预测全部有效时，持平和退步也可审核收录。另一份实验先合入后，按分支保护要求更新
   投稿分支即可。相同轮次和预测器可复用本 PR 的可信成绩。投稿代码或评测条件变化、
   凭证过期或无法核验时，需重新评测。评测条件改变时先重新开轮。
5. **晋级**　维护者按未舍入均分，手动选择已收录、合规且严格涨分的最高分方案。
   运行 `bin/hack-af round promote 20261231-a8f3c291`，核对后另开晋级 PR，
   注明原 PR、作者和来源。只允许更新官方 `submission/` 和本轮的 `promotion.json`。
   系统逐文件核对完整的 `submission/`，包括 `RULES.md`，并与最新 `dev` 全量复测。
   仍然涨分且审核通过后，由所有者合并。无人涨分就沿用原版开启下一轮。
6. **单独审核测试和来源**　官方 `tests/` 和 `rules/` 保留最新内容。即使文件同名，
   作者自测也只保存在原实验里。晋级前先核对实验的 `experiment.json`、方法说明和来源。
   值得长期保留的测试、需要补充的署名或规则索引，由维护者另开维护 PR，链接原实验并保留已有贡献。
   如有旧测试依赖已替换的内部函数，先单独审核和调整，保留对原有行为的验证，再晋级。
   正式发布仍走 `dev → main`。
