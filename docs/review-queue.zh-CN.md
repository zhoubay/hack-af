# Hack-AF 逐条审核队列

队列按 GitHub 评论编号追踪投稿，同一个 Issue 可以同时有待审、需要补充材料和已归档的评论。普通讨论和认领通知不进入队列。队列不评判结论是否正确，不自动合并，也不分配科研贡献角色。

## 维护者的操作

1. 在 GitHub Actions 打开 **hack-af · Review research comments** 的最新一次运行，读取 Summary。点击来源链接，核对正文、来源、署名、共享意愿和隐私。队列只显示固定状态和标识符，正文留在 GitHub。
2. 如果确定可以归档，在 `dev` 上手动运行同一工作流。勾选 `create_draft`，填写 `comment_id` 和刚审核的 `reviewed_sha256`。这两个值标识的是单条贡献。摘要涵盖规范化后的内容、来源和作者信息。评论被编辑、已入库、摘要改变、出现重复或基线不符时，流程停止。
3. 只有仓库所有者手动触发并勾选授权的首次运行才能创建草稿。它会重新读取评论，准备一个新 JSON 文件和 `tools/attempts.py` 的摘要更新。在临时 runner 里核对归档、跑测试，再检查评论及 dev 版本。通过后才会尝试推送独立分支和发起面向 dev 的 Draft PR。维护者仍需查看两份变更、检查 CI、决定合并。合并后沿用既有的历史构建和 Harbor 发布流程。
4. 若需更正，按原项目要求发一条新模板评论，保留旧来源。队列不会编辑旧评论。如提交后出现网络中断或创建 PR 失败，先查 `archive/research-评论编号` 分支和现有 PR，避免重复发起。相同编号的分支不会被强制覆盖。

## 状态

| 队列状态 | 处理方式 |
| --- | --- |
| `pending` | 已通过结构、来源及引用检查，仍要人工核对研究内容。 |
| `needs-format` | 模板错误、旧版题头或已编辑。用新评论补交。 |
| `needs-evidence` | 检查基线、父记录先后顺序、行号范围或关联 PR 凭证。查询所引用的 PR 返回 404 时，仅该条投稿需要补充证据，原因列显示 `reference`，其余投稿继续审核。 |
| `conflict` | 待审项中有重复 ID、同一人同内容静态投稿或同一 Trial。整组转人工处理，不依据先后顺序选赢家。 |
| `duplicate` | 与已固定记录重复。打开原记录核对。 |
| `archived` | 当前评论匹配已固定的研究记录。 |
| `source-changed` | 已归档评论仍在，但与当前内容不一致。复核原记录，避免覆盖。 |

每次只扫描任务目录中唯一匹配、开放、未锁定的所有者 Issue。缺失或歧义任务列为 unavailable。已删除评论不会保留在本轮队列中。普通讨论不自动猜测为投稿。历史旧格式只识别以 `## T编号 ` 开头的标题。队列按现有 GitHub 客户端每个列表最多读取 1,000 条，达到限制会中止。识别精确重复，不做语义查重。

## 合并前的只读演练

仓库所有者从本仓库向 `dev` 提交涉及队列代码、测试或工作流的 PR 时，Actions 会读取真实任务板并选择排序后的第一条 `pending` 记录。预览补丁仅应用到一次性 Linux runner。工作流会检查归档、离线历史和作者归因，运行测试，再次核对评论与摘要。没有待审记录时只运行队列测试。PR 演练仅使用读取权限，不建分支、不发布、不改变审核状态。

## 本地使用

在可信的完整 Linux 克隆中更新 `origin/dev` 后运行。

```sh
python3 -B -m unittest discover -s tests -p 'test_review_queue.py'
python3 -IB tools/review_queue.py
python3 -IB tools/review_queue.py --json
```

扫描要求可信的 `origin/dev` 完整历史，使用已有的 `GH_TOKEN` 或 `GITHUB_TOKEN`，只读访问仓库、Issues 和 PR。不要在聊天或日志中粘贴令牌。已有工具依赖 Linux 的文件系统保护机制。

人工审核后也可只输出补丁，留在本地复核。以下命令不直接修改克隆，也不会调用 GitHub 写接口。请先设置 `PATCH_PATH` 指向新文件，并将输出视作待审材料。

```sh
python3 -IB tools/review_queue.py --prepare "$COMMENT_ID" "$REVIEWED_SHA256" > "$PATCH_PATH"
git apply --check "$PATCH_PATH"
```

## 权限和范围

若 GitHub 明确拒绝访问、触发限流、服务异常或网络超时，整轮扫描会停止。请先检查访问权限或稍后重试，避免将系统故障归因于投稿者。

工作流文件进入官方 dev 后，任务评论增删改和相关归档文件更新会触发只读扫描。手动运行时默认不开草稿。草稿功能需要仓库已允许 Actions 创建 PR，且令牌能写入分支和 PR。若未开启，请保留只读模式，使用本地补丁走原有人工流程。由机器人创建的 PR 可能需维护者另行允许运行 CI。参考 [GitHub 工作流权限](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository#allowing-github-actions-to-create-or-approve-pull-requests)和 [GitHub 触发规则](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow)。

工作流把状态放在每次运行的 Summary 中。尚未做跨运行的认领、持久化驳回或请求复现。草稿尚未合入时，对应评论在再次扫描中仍可能显示为待审。它不设置整个 Issue 的 Label，也不直接操作 Harbor。手动归档仍会拒绝缺少有效 PR 凭证的引用。
