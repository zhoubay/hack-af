# 第一次提交

[English](first-pr.md) · [项目首页](../README.zh-CN.md) · [贡献规范](../CONTRIBUTING.md)

先做一次结果可预期的练习。只补充 R006 的适用限制，预期**规则目录有一项变化，程序包完全相同**。练习可以保留在本地。准备好有实际价值的改动后，再向上游提交 PR。

## 1. 从可信版本开始

使用 Linux、Git 完整克隆、GNU Make、coreutils、tar 和 Python 3.11 或更新版本。SQLite 要支持 `deserialize`。私有预览期间需要仓库访问权。如果有获准使用的 fork，把下面的 `YOUR-NAME` 替换为 fork 所有者。

```sh
git clone git@github.com:YOUR-NAME/hack-af.git
cd hack-af
git remote add upstream git@github.com:zhoubay/hack-af.git
git fetch upstream
git switch --no-track -c docs/r006-scope upstream/dev
git rev-parse HEAD
make start
```

若受邀直接在同一仓库开分支，克隆上游，跳过 `git remote add`，把各命令中的 `upstream` 换成 `origin`。示例中的两个远端都使用 SSH。若提示历史不完整，运行 `git fetch --unshallow`。

打开 `build/history/history.html` 搜索 `R006`。对照[规则目录](../rules/catalog.json)看它如何检查非相邻原子的间距。通过这项检查，只能说明局部间距符合要求，整条链与参考结构的一致性仍需单独衡量。

## 2. 完成第一次对照

在 `rules/catalog.json` 中找到 R006，只在 `limits` 字符串末尾加一个空格和下面这句话。保留 JSON 引号及其他字段。

> Review validity and fixed TM-score separately.

```sh
make check
git diff -- rules/catalog.json
git add rules/catalog.json
git diff --cached --check
git commit -m "Clarify how to review the limits of R006"
make review BASE=upstream/dev CANDIDATE=HEAD OUT=build/review-01
make package ZIP=build/r006.zip
```

打开 `build/review-01/comparison.md`，检查修改列表是否只有 `R006`、双方 `Submission SHA-256` 是否完全一致。目录独立于 `submission/`，因此目录指纹可以单独变化。静态对比不会生成分数。ZIP 只收录程序、程序说明和统计表，白盒资格仍需人工审核。

**如果没看到变化**，用 `git status --short` 和 `git log -1` 检查是否已经提交。`check` 和 `package` 读取当前文件，`review` 和 `compare` 读取 Git 提交。每次重跑需要新的输出路径。

## 3. 换成你的想法

从希望改进的提交创建新分支，记录提交号和原作者。同步修改实现、[规则说明](../submission/RULES.md)、目录和回归测试。写明新增统计量的推导方式、预期收益和可能失败的条件。

例如，要沿用他人已经合入的贡献，先确认工作区干净，再将下方的 `COMMIT` 换成时间线中的提交号。

```sh
git fetch upstream
git show --stat COMMIT
git merge-base --is-ancestor COMMIT upstream/dev &&
    git switch --no-track -c work/next-rule COMMIT
```

如果对方的 PR 还未合入，先与作者协调，审查分支后再运行其中的代码。提交前分别与起点、最新的 `upstream/dev` 做对照。

若要本地评分，使用装有 tar 的专用 Linux amd64 Docker 主机，首次构建需要联网。只从可信版本运行构建与评测命令。

```sh
make setup
make compare BASE=upstream/dev CANDIDATE=HEAD TIER=quick OUT=build/quick-01
cat build/quick-01/comparison.md
```

上面的 R006 练习预期是 12 条全部持平，双方全部有效。若改了预测逻辑，先排查新增的无效输出，再读均分。快测样本少，可在 PR 中请求维护者扩大评测。上游前移后，GitHub 的拟合并版本可能和本地分支不同。

## 4. 提交与接力

```sh
git fetch upstream
git diff --stat upstream/dev...HEAD
git push -u origin HEAD
```

发起 PR 时，请确认目标仓库为 `zhoubay/hack-af`，目标分支为 **`dev`**。按[模板](../.github/pull_request_template.md)写明起点、引用的工作、人工决策、AI 参与范围、验证方法和代价。不要提交密钥、私有数据、ZIP 或构建产物。检查失败时，在 **Public paired evaluation** 中展开第一个失败步骤。若合并预览已过期，和维护者协调同步来源分支，再检查一次差异。

合并后用 `git fetch upstream` 获取新版本。[开发榜](../records/README.md)依据已合入版本的审核凭证排名。正式比赛报名和盲评由主办方另行组织。
