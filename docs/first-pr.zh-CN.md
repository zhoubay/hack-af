# 第一次参与

[English](first-pr.md) · [项目首页](../README.zh-CN.md) · [贡献规范](../CONTRIBUTING.md)

先做一次能复现的实验，保留完整的 Git 提交。持平或退步的方案也能进入[实验归档](experiment-archive.md#中文说明)，供别人接着尝试。希望把预测器合入 `dev` 时，再走完整复测与 PR 审核。也可以交给[当前 Agent](improve.zh-CN.md#用当前会话直接参与)运行 Harbor，或直接在[网页上核对已有证据](browser.md#中文)。

## 1. 取得官方开发基线

使用 Linux amd64、Git 完整克隆、GNU Make、coreutils、tar 和 Python 3.11 或更高版本。SQLite 需要支持 `deserialize`。私有仓库需要访问权。已有直接 fork 时，将 `YOUR-NAME` 换成 fork 所有者。

```sh
git clone git@github.com:YOUR-NAME/hack-af.git
cd hack-af
git remote add upstream git@github.com:zhoubay/hack-af.git
git fetch upstream dev
git switch --no-track -c work/first-experiment upstream/dev
git rev-parse HEAD
make start
```

若直接在官方仓库工作，克隆上游，跳过 `git remote add`，把各命令中的 `upstream` 换成 `origin`。若历史不完整，先执行 `git fetch --unshallow`。确认工具来自可信上游。打开 `build/history/history.html` 查阅已有工作，记下基线提交号和引用的作者。

## 2. 先做一次原样对照

```sh
make review BASE=upstream/dev CANDIDATE=HEAD OUT=build/control-static
cat build/control-static/comparison.md
make package ZIP=build/control.zip
```

双方的提交号和程序包 SHA-256 应当一致。静态检查不产生分数。ZIP 包含预测程序、说明和配套数据，白盒资格仍需人工审核。`check` 和 `package` 读取工作区，`review` 和 `compare` 读取 Git 提交。重跑时换用新的输出路径。

有专用 Linux amd64 Docker 主机时，可以再测一次原样对照。首次构建需要联网。

```sh
make setup
make compare BASE=upstream/dev CANDIDATE=HEAD TIER=quick OUT=build/control-quick
```

如果预测器有效且运行确定，预期 12 对样本全部有效、全部持平。结果不同就先排查环境。

## 3. 做出一个完整的实验提交

在 `submission/` 里修改预测器。可以只调一个参数、拆成多个模块或重写整个程序。保留原有命令行接口，在 [`submission/RULES.md`](../submission/RULES.md) 中写明假设、方法、局限、引用和 AI 参与范围。使用汇总统计表时，提供可复核的来源和推导步骤。[规则编号](../rules/README.md#中文)可选。

也可以按[本地 Harbor 指南](improve.zh-CN.md#在宿主机选取前人的提交)用多个 `--from-commit` 组合前人的候选，或用 `--reference-commit` 只读参考。实验起点可以与官方对照不同。只在隔离环境里运行未经审核的代码与测试。

手工实验时先核对工作区，再暂存需要提交的文件。若新增独立测试，也要单独暂存。归档时将实验整理成一个以官方开发基线为直接父提交的 Git 提交。

```sh
git status --short
git add -- submission/
git diff --cached --check
git diff --cached --stat
git commit -m "说明这次预测器实验要检验的假设"
make review BASE=upstream/dev CANDIDATE=HEAD OUT=build/candidate-static
make compare BASE=upstream/dev CANDIDATE=HEAD TIER=quick OUT=build/candidate-quick
cat build/candidate-quick/comparison.md
```

查看均分差的正负、退步样本、有效率和运行时间。必要时用 `extended` 扩大到 100 条。12 条和 100 条都只用于探索。

## 4. 分享实验或申请合入

归档前核对提交、作者信息与对应测量。有直接 fork 时，将 `LOGIN` 设置为本人 GitHub 登录名，在可信宿主机上预览。

```sh
bin/hack-af experiments publish --commit "$(git rev-parse HEAD)" --author "$LOGIN" \
    --via-fork --comparison build/candidate-quick/comparison.json --show-patch
```

按[归档说明](experiment-archive.md#中文说明)确认共享范围，再由所有者导入。标签能保留完整候选，供下一位参与者取用，无需合并。负结果和未测量的失败实验也可以保留。

想合入预测器时，先获取最新的官方基线。如果 `dev` 已前移，在最新版上重新准备候选，再做完整复测。

```sh
git fetch upstream dev
git diff --stat upstream/dev...HEAD
make compare BASE=upstream/dev CANDIDATE=HEAD TIER=full OUT=build/candidate-full
cat build/candidate-full/comparison.md
```

只有**双方在全部 1,000 条开发样本上都有效，且候选的平均固定残基 TM-score 严格提高**，才申请合入预测器。获准发布后用 `git push -u origin HEAD` 推送工作分支，向 **`zhoubay/hack-af:dev`** 发起 PR，填写[模板](../.github/pull_request_template.md)。密钥、日志、私有数据、ZIP 和构建产物均留在本地。

**Public paired evaluation** 会对实际拟合并版本和对应基线重新比较。`submission/` 内任何文件变化，包括 `RULES.md`，都会触发全量评测。该目录完全不变时，走维护检查。维护者审核证据和来源后决定是否合并。合入后用 `git fetch upstream` 取得新版本。[开发榜](../records/README.md)依据单独审核的回执登记。正式盲评另行组织。
