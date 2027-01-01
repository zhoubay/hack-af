# hack-af 中文指南

**借助 AI，社区能否共同维护一个足够大的专家系统，让每一步推理都能被人读懂，同时逐渐接近神经网络的预测表现？**

[English](README.md) · [第一次提交](docs/first-pr.zh-CN.md) · [规则目录](rules/catalog.json) · [开发榜](https://zhoubay.github.io/hack-af/) · [贡献规范](CONTRIBUTING.md)

## 从社区纪录出发

| 入口 | 下一步 |
| --- | --- |
| **[完整开发榜](https://zhoubay.github.io/hack-af/)** | 页首展示最新登记的版本和它在同一轮 1,000 条评测中相对基线的提升。各配置独立排名。最初的基准 [`d85b106`](https://github.com/zhoubay/hack-af/commit/d85b1065d9dfb53b1c4c43c8c7380ede51db0224) 为 **0.1908349**。 |
| **[开放实验](https://github.com/zhoubay/hack-af/pulls?q=is%3Apr+is%3Aopen+base%3Adev)** | 试着比较 [#8](https://github.com/zhoubay/hack-af/pull/8) 和 [#28](https://github.com/zhoubay/hack-af/pull/28)。两者修改了同一个排序函数，应该保留哪一种行为？ |
| **[研究归档](docs/experiment-archive.md#中文说明)** | 复现前人的观察，解释退步，或从一次未合入的实验继续。可以[追踪署名与后续采用](docs/credits.md#中文)。 |

从最新 `dev` 出发，可以直接参考尚未合并的 PR。允许沿用、改写、组合或替代已有方法。整合者解释保留了哪些行为，留下能区分不同方案的测试，再测量整套程序相对最新基线的增益。历史署名独立保留。详见[协作指南与真实案例](docs/collaboration.md#中文)，借鉴了 [modded-nanogpt 的开放 PR 协作规则](https://github.com/KellerJordan/modded-nanogpt#rules)。

```sh
bin/hack-af brief                # 本地完整开发榜和固定版本的候选证据
bin/hack-af brief --online       # 查看开放 PR、版本号与共同改动的文件
make history                     # Linux 完整克隆，打开 build/history/history.html
```

项目自编的预测器、评测套件、工具和文档采用 [MIT 许可证](LICENSE.md)。数据、派生表、TM-align 等第三方材料见[授权与署名说明](NOTICE.md)。发现凭据或私有数据时，按[安全报告指南](SECURITY.md)私下反馈。

## 分支与投稿

在官方仓库从 `origin/dev` 新建工作分支，在 fork 中从 `upstream/dev` 新建工作分支。**所有社区 PR 都以 `zhoubay/hack-af` 的 `dev` 为目标。** 只有本仓库的 `dev` 可以通过发布 PR 合入 `main`。详见[分支管理说明](docs/branch-policy.md)。

## 一句话让当前 Agent 参与

在有仓库访问权限的 Codex 等编程助手中发送一句即可。可从空目录开始，也可使用已有的可信完整克隆。无需全局安装技能。

**推荐 · 一句话开始研究**

> 请按 zhoubay/hack-af 的 SKILL.md，从最新 dev 出发，用 30 分钟研究一类反复出现的预测失败。先查相关 PR 和历史实验，再找条件相近但预测成功的样本作对照。提出五种可能的原因，挑一项最能区分它们的改动来测试。时间允许时再撤掉改动，看效果是否消失。每次对比都用 Full，注明借鉴的工作和退步的样本，所有结果只留在本地。

开放式实验会自动加载[研究提示词](improve/prompt.md)和[探索技能](improve/explore-policy/SKILL.md)。
通过 `contribute` 和 `improve` 新建实验时，默认使用 **Full**（1,000 条公开开发样本，种子 42）。
复现和只读审查仍按原任务目标执行。

**让 Agent 自动选择实验方式**

> 请按 zhoubay/hack-af 的 SKILL.md，从 dev 出发用 30 分钟尝试一个改进，优先在本地隔离环境跑 Full。缺少本地工具时，先确认可以分享、#32 明确开放 Full 且我有项目资助名额。任何一项不满足或不确定，就保留本地提交并停止。三项都通过后，必要时创建我的直接 fork，推送候选分支并通过 Run on Harbor 申请一次由项目付费的 Full 评测。不改跑 Quick。告诉我结果，先不开 PR。

只有浏览器时，可以[核对一项研究结论](docs/browser.md#中文)并提出验证方法。
在完整克隆里运行 `bin/hack-af contribute plan --level auto` 可预览实验方式，
加 `--online` 后，Run on Harbor 与 `bin/hack-af harbor quota` 使用相同的[只读估算](docs/cloud.md#中文)。
请核对额度来源和更新时间。个人和项目的每日名额在 UTC 零点重置，新人累计额度跨天保留。
预约数只表示已用次数，不能从预约数或旧公告推断上限。

**Run on Harbor**

费用由项目承担，你无需安装 Docker 或注册 Harbor 账号。写代码仍用你自己的 Agent 和订阅。
**[#32](https://github.com/zhoubay/hack-af/issues/32) 目前只接收 Quick。**
自动规划返回 `cloud_full` 时，在 #32 明确宣布开放 Full 前，只用 `bin/hack-af harbor plan --tier full` 在本地预览。
有名额不代表 Full 已开放。

> 从最新 dev 出发改进预测器。检查改动和提交信息是否包含私有数据，运行 `bin/hack-af harbor quota`，再用 `bin/hack-af harbor plan --tier full` 预览。只有确认可以分享、#32 明确开放 Full 且我有项目资助名额时，才推送工作分支并在 #32 申请一次由项目付费的 Full 评测。否则保留本地提交并停止。告诉我全部 1,000 条的分数变化和胜平负，先不重复运行，也不开 PR。

仓库读者可以看到你的分支、提交和结果。详见[操作步骤和名额](docs/cloud.md#中文)。

如需用 12 条样本做诊断，在 `contribute` 中显式指定 `--tier quick`。
单独使用 `harbor plan` 和 `harbor submit` 时仍默认 Quick，申请 Full 时两步都要指定 `--tier full`。
Full 无需先跑快评或开 PR。两档共用同一份额度，每次预约占一个名额，结果均仅供参考。

**Windows 用户** 可以直接在 PowerShell 运行 `.\bin\hack-af.cmd contribute plan --level auto`。
原生 Windows 支持 Run on Harbor、选题、用 `.\bin\hack-af.cmd experiments list` 查询归档、取回历史提交和校验中文审查草稿。本地隔离实验仍需 Linux amd64。
见 [Windows 快速开始](docs/windows.md#中文)。

**分享完整实验**

> 请按 zhoubay/hack-af 的 SKILL.md，用当前会话在 30 分钟内自选一个或多个已归档提交开展可解释预测实验，没有历史就从 dev 开始，检查隐私后把候选代码、署名和测量结果一起提交归档，负结果也保留，不开 PR。

这句话授权分享完整提交及其 Git 作者信息。只想试跑时，把“提交归档”改成“只在本地预览归档”，不要授权发布。普通贡献者可通过自己的 fork 交给维护者核验，官方归档完成后其他人才可直接接力。需要 Linux、Docker 和 Harbor，当前会话无需另开付费模型。

每次贡献是一份完整的候选 Git 提交，可以改多个文件或重写算法，保留白盒说明和数据来源即可，无需申请规则编号。每次测量单独记一条，提交相同也可复测。不同人的实验分支互不覆盖。经授权归档的版本由独立的 `exp/` 标签保存，删掉临时分支仍可取回。详见[归档与接力](docs/experiment-archive.md#中文说明)。

```sh
bin/hack-af experiments list
bin/hack-af improve --from-commit "$A" --from-commit "$B" --reference-commit "$C" --prepare-only
```

这里 A 是起点，B 只叠加它自己的改动，C 仅供阅读。使用列表中的完整 SHA 或测量 ID，单独接力时只保留 A。冲突会停止组合，可把 B 改为参考，在沙箱里人工整合。历史版本决定从哪里探索，最新 `dev` 决定能否合入。归档本身不会发起 PR。

在本地改好 `submission/`，运行 `bin/hack-af submit` [预览实验投稿](docs/rounds.md#中文)。每份方案独占一个目录，与本轮固定的官方版比较 1,000 条公开开发样本。双方全部有效时，持平或退步也能审核收录。维护者另开晋级 PR，核对原实验并与最新 `dev` 全量复测。只有严格涨分且审核通过的版本才能替换官方预测器。

**另一种方式 · 按课题投稿或网页审查**

> 请按 zhoubay/hack-af 的 dev 分支上的 SKILL.md，用当前会话从引导课题中选一个投稿一轮，Agent 限时 30 分钟。

**投稿一轮**由 Agent 选择一种提交方式。独立复测达标就向 `dev` 提 PR，需要时会创建 fork 并推送工作分支。未达标就在对应 Issue 评论，分享有依据的实验结果。使用项目经费需另行授权。只有浏览器时，改做[网页审查](docs/browser.md#中文)，核对原始材料后评论，注明未做新实验。投稿会显示你的 GitHub 身份，认领任务和合并 PR 另行处理。

想从空目录开始，在句首加上「在当前目录新建工作副本，完整克隆 https://github.com/zhoubay/hack-af 的 dev 分支」。如果 Agent 已有你的长期投稿指令，直接说「做一轮」即可。只想预览就把「投稿一轮」换成「做一轮，只给我本地报告」。没有写入权限时，Agent 会返回草稿和投稿位置。

| 等级 | 预计投入 | 交付 |
| --- | --- | --- |
| 1 · 阅读审查 | 5–15 分钟 | 一条可核查的观察或问题，带永久行链接 |
| 2 · 实验 | 15–60 分钟 | 本地隔离实验，或选择 [Run on Harbor](docs/cloud.md#中文)，需要可信完整克隆、Git 和 Python 3.11 以上版本 |
| 3 · 预测器投稿 | 1 小时以上 | 在实验环境上增加独立复测与投稿预检，向 dev 提交达标 PR |

以上是计划时间，首次准备和复测耗时另计。只有浏览器、限时不超过 15 分钟或缺少可信完整克隆时，Agent 优先安排 Level 1。若指定必须实验或只接受 PR，缺少条件时会说明阻碍，不改发评论。

**本地预览 · 接续前人的研究**

> 按 SKILL.md 在当前会话做一轮 30 分钟的 T001，先读已审核的研究记录，说明这次要验证什么。无论是否提分，生成本地报告并注明继承的记录。先给我看分享预览，暂不发布。

读完 `brief` 后，可以用 `history --task T001` 查看引用关系。

想看自己的研究被谁用过，可以运行 `bin/hack-af history --contributors` 查找账号，
再运行 `bin/hack-af history --contributor 用户名` 查看引用理由和后续 PR。
运行 `make history` 后打开 `build/history/contributors.html` 可离线浏览[研究贡献与署名](docs/credits.md#中文)。
提案、复现、有价值的负结果和审计发现分别呈现。即使没有提交 PR，也能通过审核后的研究记录获得署名。

[首次环境准备](docs/improve.zh-CN.md) · [社区任务与认领](docs/community.md#中文) · [研究接力](docs/attempts.md#中文) · [Agent 操作说明](SKILL.md)

已审核记录带有 `replay_available` 时，可用 `bin/hack-af replay inspect ID` 离线核验原始补丁。
负结果也可以经作者授权后归档，再由其他参与者独立复测。详见[实验重放指南](docs/replay.md#中文)。

也可以先查看课题和环境，不启动实验。

```sh
bin/hack-af brief
bin/hack-af contribute plan --level auto --budget 10m
```

自动选级时先不加 `--auto-pr`。显式 `--level 1` 只给网页任务，`--level 2` 要求本地实验，`--level 3` 需配合 `--auto-pr`。省略等级沿用原实验预检。本地实验规划会获取官方 `dev`，只预览缓存时用 `plan --no-fetch`。分级独立于 12、100、1,000 条评测档位。

### 使用剩余订阅额度

> 按 SKILL.md 用本机已登录的 Codex 参与 Hack-AF，最多 30 分钟，尽量给每个适用窗口保留 20%。额度或额外扣费设置不明就停，结果只留在本地。

默认只限时。启用[额度检查和断点恢复](docs/quota.md#中文)后，运行中的请求仍可能越过停止线。若要求严格保留，工具会拒绝自动开始。

## 从哪里开始

| 目标 | 入口 | 结果 |
| --- | --- | --- |
| 接着他人的工作改规则 | [提交第一个 PR](docs/first-pr.zh-CN.md) | 对照 12、100 或 1,000 条开发样本 |
| 让 Agent 在 `dev` 上接力 | [运行改进任务](docs/improve.zh-CN.md) | 可复测的补丁，也可以自动提 PR |
| 查阅历史和导入 Hub 实验 | [历史记录、Trial 导入和投稿反查](docs/trials.md#中文) | 离线查询规则演变、复测实验并追踪对应 PR |
| 用 Harbor 练习 | [数据集](https://hub.harborframework.com/datasets/zhoubay/hack-af) · [任务](https://hub.harborframework.com/tasks/zhoubay/hack-af-backbone) | 同一开发集前 3 条的练习分 |
| 冻结社区里程碑 | [移交指南](docs/milestones.md#中文摘要) | 生成 ZIP 和含 `main` 发布提交号的回执 |

Harbor 数据集版本为 `zhoubay/hack-af@1.0.0-rc.2`。代码仓库、练习任务和正式榜分别管理访问权限。参加社区开发无需 Harbor 账号。PR、练习和打包均不会自动报名或写入私有榜 `blind-v1`。主办方另行组织盲评并人工审核。

## 怎样让他人复用一次实验

1. **先读一个决定。** 找到它在程序中的位置、依赖、参数来源和已知局限。比如 [R001 统计表](rules/provenance.md)可以从公开样本重新计算。
2. **在已有提交上改一件事。** 说明想改善什么、可能损失什么，保留原作者署名。可用 AI 帮助提出和测试规则，写清工具的作用和人工判断。复现失败、补充测试和纠正文档同样有价值。
3. **在同一批输入上对照。** 评测比较 `dev` 和拟合并版本。除均分外，一起看有效率、耗时和新增样本的表现。

例如 [PR #2](https://github.com/zhoubay/hack-af/pull/2) 在前 12 条上平均提高 0.002342，扩大到 100 条后下降 0.003834，在全部 1,000 条上提高 0.000466。这组开放实验说明了为什么要保留每一档的结果。它尚未进入开发榜。

## 从序列到得分

容器调用 `predict.py --input FILE --output FILE --seed INT`。输入是一条 FASTA 序列，输出为单链 PDB。链名为 A，残基从 1 开始按输入顺序编号，每个残基都要有 N、Cα、C、O。评测器检查序列和几何，再用 TM-align 计算固定残基对应的 Cα TM-score。无效输出按零分计入均值。

可以使用可读 Python、NumPy、显式公式、来源可复核的汇总统计表和有限搜索。禁止神经网络、模型权重、逐序列答案、模板检索和联网查询。请在 [RULES.md](submission/RULES.md) 中解释规则。自动检查后仍需人工复核。

这里的参考结构来自 AFDB v6 的 AF2 预测。部分开发样本参与了 V0 的统计表构建。分数衡量与参考结构的一致性，不能单独证明实验准确性、盲评泛化能力或对神经网络内部机制的解释。

## 查看演化历史

[在线开发榜](https://zhoubay.github.io/hack-af/)随 `dev` 的每次推送自动更新。算法 PR 合并后，GitHub Actions 自动核对原始 1,000 条 Full 评测报告，将双方凭证存入独立的 `leaderboard-data` 分支并发布新成绩。只需合并一次，无需本机定时任务、额外的成绩登记 PR 或重新评测。

查看与线上一致的历史时，从[榜单工作流](https://github.com/zhoubay/hack-af/actions/workflows/history.yml)下载对应的历史报告，打开 `history.html`。点击提交号可查看贡献者和规则变动，也可以按贡献者、规则编号、PR 或提交搜索。各档按评测配置分别排名，只有已集成、有已验证凭证且全部有效的版本可以排名。未评分的贡献同样保留在时间线中。Markdown 和 JSON 在同一目录。

V0 原始导入提交在 12 条开发样例上均有效，均分 **0.180917**。同一镜像和评测配置下，首次全有效结果记为基线，后续全有效结果严格超过历史最佳才产生新纪录。不同配置分开统计。该规则只影响开发纪录，正式比赛计分不变。

在完整克隆的 `dev` 分支上运行 `make leaderboard` 可离线查看该分支中已提交的凭证。自动归档的新成绩另存于 `leaderboard-data`。核查来源和恢复发布的步骤见[维护者指南](records/README.md#register-a-full-promotion)。

## 第一次接手

在可信的 Linux amd64 完整工作副本中使用 Git、GNU Make、GNU coreutils、tar、Python 3.11 或更新版本。Python 的 SQLite 需要支持 `deserialize`。用一条命令核对评测包、静态检查工作树、运行测试并构建榜单和历史。

```bash
make start
```

这一步无需 GPU、Docker 或 Harbor 账号。原版预测器可另用 `make verify-v0` 核对 780 个统计值。接下来按[中文参赛教程](docs/first-pr.zh-CN.md)跑通基线对照和候选提交，练习从他人的版本分支、验证和提交 PR。

## 运行公开对比

首次构建需要本机 Docker、tar 和联网下载构建依赖。之后预测和评分在断网容器中进行。比较前先获取上游最新提交。在 fork 里运行 `git fetch upstream`，并将下方的 `BASE=origin/dev` 换成 `BASE=upstream/dev`。

```bash
make setup
make compare BASE=origin/dev CANDIDATE=HEAD TIER=full
cat build/comparison-full/comparison.md
make package ZIP=build/my-rule.zip
```

每次指定新目录或新 ZIP 文件。对比读取 Git 对象，打包读取工作区中的 `submission/`。核对打包回执的源码指纹与报告一致。首次打包前可用 `git status --short` 检查未提交改动。

| 档位 | 每个版本的样本数 | 建议用途 | GitHub 触发方式 |
| --- | ---: | --- | --- |
| `quick` | 12 | 快速反馈，检查基本有效性 | 本机或手动 |
| `extended` | 100 | 合并前检查后续 88 条能否复现提分 | 手动 |
| `full` | 1,000 | 预测器 PR 的晋级门槛 | 自动，也可手动参考 |

重跑时用 `OUT` 指定新的目录。手动运行 `make compare` 时，`TIER` 和 `LIMIT`（1 至 1,000 条）只能选一个。两者都不传时仍按 12 条评测，写到 `build/comparison`。只有三个标准规模可登记成绩，各档独立计算纪录。单独运行 `import-trial` 时也默认 Quick，[完整复评](docs/trials.md#中文)需指定 `--tier full`。

三档使用同一公开索引，按样本 ID 升序取前 N 条，种子固定为 42。完整评测只需在两个版本上各跑 1,000 次。报告同时列出前 12、前 100、全部 1,000 条的累计结果，以及第 13–100、101–1,000 条的单独表现。累计结果包含前档样本，不能相加。不同区段的分差方向相反时，报告会提示复核。打开 PR 的 **Checks → Public paired evaluation** 查看全量结论、评测版本和运行链接。评测未完成或任一侧出现无效样本都会阻止合并。首次演练中的 0.1878 来自另一批 20 条开发留出样本，不能直接比较。

维护者可在 GitHub 的 **Actions → hack-af · Compare public predictions → Run workflow** 选择 `dev`，填写开放中的 PR 编号，选择 `extended` 或 `full`。评审时核对报告中的提交号，若目标分支或 PR 已更新，按新版本重跑。详见[运行和复核步骤](CONTRIBUTING.md#request-a-larger-comparison)。

仅对正式冻结的里程碑另行盲评。社区 PR 不接触正式题、不自动报名、不写入 Harbor。提交原创代码或文档时，请确认有权按 MIT 授权，并按[贡献指南](CONTRIBUTING.md)和[署名说明](NOTICE.md)标注第三方材料。
