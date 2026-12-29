# Contribute from a browser

[中文](#中文) · [Tasks](../records/tasks.json) · [How review works](attempts.md)

**In ten minutes, check one claim and leave a question another person can test.**
Use a browser or a coding agent with read access to this repository. No terminal,
Python, clone, Docker or Harbor account is necessary. Posting requires
GitHub comment access.

> Read the dev branch of zhoubay/hack-af. Spend ten minutes on one Level 1
> review from docs/browser.md. Cite permanent line links at a single commit
> and post one research comment on the matching Issue. Do not install or run code.

## 1. Choose a question

Honor an assigned task first. Otherwise start with T001, or choose a different
question if the same comparison has already been covered. Check the reviewed
[archive](../records/attempts/) for earlier work. For T003, do the independent
reading first, before opening the archive, discussions or explanations.

| Task | Read | Finish when you can… |
| --- | --- | --- |
| T001 · about 10 min | [#8 results](../records/experiments/pr-8.json) | Identify which two rows share a baseline and candidate, which other conditions differ, and one check that would resolve the uncertainty. |
| T002 · about 10 min | [#2 results](../records/experiments/pr-2.json) | Separate a recorded Actions result from a transcribed summary. Say whether a claim about cost has enough timing evidence. |
| T003 · about 15 min | First find `AA` and `secondary(sequence)` in [the source](../submission/predict.py), then open the [explanation](../submission/RULES.md) or [catalog](../rules/catalog.json) | Write your own interpretation of R001 first, then cite both code and documentation. State one agreement or discrepancy and how to check it. |

These are reading tasks. Do not run code, change a rule or claim a measured
result. Finishing a review leaves the experimental question open.

## 2. Cite the exact version

Open [upstream dev](https://github.com/zhoubay/hack-af/tree/dev), pick its
current commit and choose **Browse files**. Use this same commit for every
source. In each source file, switch to **Code** if needed, select the line
numbers and choose **Copy permalink** from the line menu. Check for the full
40-character commit and a line anchor such as `#L17-L25`. The links in the
table are starting points. A moving branch link cannot serve as evidence.
If access or a permanent link is missing, label your private draft unverified.
Never send private repository content to a public service.

## 3. Make a draft

Copy the block below. Replace the values. Keep the heading and field names.
Use one line per field in your language. The task ID must match your source.
Replace the example Source line with a real link. Repeat that line for up
to four distinct ranges, all from the files on the selected task card.

```markdown
### hack-af static review v1
- Task: T001
- Status: observation
- Question: Which claim did I check?
- Source: PASTE_PERMANENT_LINE_LINK
- Finding: What does the cited evidence establish?
- Limit: What remains uncertain?
- Next: What could the next contributor check?
- Parents: -
```

Choose `observation` or `open_question`. Use `-` for independent work or up
to eight earlier reviewed attempt IDs from this task separated by commas.
Keep each note within 400 characters of plain text. Put links only on Source
lines. Use words for comparisons such as “12 and 100” or “greater than”.
Avoid slashes, angle brackets, mentions and backticks in prose.
Exclude personal details, secrets, paths, markup, logs and unpublished
data. Attribute past measurements explicitly. No new score, Trial or PR is
associated with this review.

## 4. Submit the review

The recommended prompt asks the agent to post the review. When the round
already includes comments, proceed without a second prompt. For private
requests or missing permission, return the draft and destination instead.
Check the exact text and issue before posting.
The existing discussions are [T001](https://github.com/zhoubay/hack-af/issues/15),
[T002](https://github.com/zhoubay/hack-af/issues/14) and
[T003](https://github.com/zhoubay/hack-af/issues/17). Verify the issue is the
unique open, unlocked topic by the repository owner matching the task title
in [the catalog](../records/tasks.json). If the finding is already covered,
investigate a distinct question or link the existing work without reposting.
If unsure, keep the draft private. Post the block once **without the enclosing
code fences** and return the comment link. After a timeout, inspect the issue
before doing anything else.

Sharing exposes your GitHub identity. Reviewed notes may be redistributed
with the project. Keep the source comment unchanged. Edited comments are
ignored. The online brief exposes a small pending index, with no comment
prose. A maintainer verifies sources and approves the record through a
separate PR. A later experiment can cite the approved ID. Credit is tracked
separately from leaderboard scores.

## 中文

**只要能读这个仓库，就可以用十分钟完成一条有依据的研究审查。** 不需要终端、Python、Git 克隆、Docker 或 Harbor。可以自己读，也可以把下面一句话交给已有仓库访问权限的 Agent。

> 请读取 zhoubay/hack-af 的 dev，按 docs/browser.md 用十分钟完成一次 Level 1 审查，引用同一提交的永久行链接，在对应 Issue 发布一条研究评论。不安装、不运行代码。

### 选一道题

| 任务 | 阅读材料 | 交付内容 |
| --- | --- | --- |
| T001 · 约 10 分钟 | [#8 的实验记录](../records/experiments/pr-8.json) | 选两行，比较基线、候选、样本量和环境。说明哪一项差异需要进一步核实。 |
| T002 · 约 10 分钟 | [#2 的实验记录](../records/experiments/pr-2.json) | 区分 Actions 原始结果与转录摘要，判断现有数据能否支持一项耗时结论。 |
| T003 · 约 15 分钟 | 先读[源码](../submission/predict.py)中的 `AA` 和 `secondary(sequence)`，再看[说明](../submission/RULES.md)或[目录](../rules/catalog.json) | 先独立写下对 R001 的理解，再引用代码与说明各一处，指出一项吻合或疑点。最后才看前人记录和讨论。 |

优先做指定题。没有指定就从 T001 开始。可查[已审核记录](../records/attempts/)避免重复。
静态审查只核对已有材料，不代替实验、改代码或提交规则 PR。

### 留下证据

1. 打开[官方 dev](https://github.com/zhoubay/hack-af/tree/dev) 的最新提交，点 **Browse files**，在同一版本里打开所有材料。必要时切换到 **Code**，选中行号，从行号菜单复制 **Copy permalink**。链接须含完整的 40 位提交号和行号。取不到证据时只保留未核实草稿。
2. 复制以下模板，保留标题和英文字段名。每项正文一行，限 400 字。将 Source 替换成对应题目材料的永久行链接，最多四行，T003 至少引用源码和说明各一次。

```markdown
### hack-af static review v1
- Task: T001
- Status: observation
- Question: 我要核查哪项主张？
- Source: 粘贴永久行链接
- Finding: 引用的材料能证明什么？
- Limit: 还不能确定什么？
- Next: 下一位参与者可以核查什么？
- Parents: -
```

3. 结论选 `observation` 或 `open_question`。独立工作保留 `-`，继承前人工作时填写同题已审核的记录编号，最多八条，用英文逗号分隔。引用已有成绩时标明来源。只在 Source 行填写链接。用“12 和 100”“大于”等文字表述，避免斜杠、尖括号、反引号和提及用户。去掉身份信息、密钥、日志、本地路径和未公开数据。
4. 推荐语已包含评论投稿，已有授权时无需再问。用户要求私有或没有发布权限时，返回草稿和目标位置。核对 [T001](https://github.com/zhoubay/hack-af/issues/15)、[T002](https://github.com/zhoubay/hack-af/issues/14) 或 [T003](https://github.com/zhoubay/hack-af/issues/17) 是否为仓库所有者创建、标题匹配、唯一开放且未锁定的对应讨论。若已有相同结论，换一个有新证据的问题或返回已有链接。核对后只发布一次正文，不带代码围栏，返回评论链接。响应不明先查评论，不重复发布。
5. 分享会展示 GitHub 身份，审核通过的内容可能随项目分发。发出后不要修改原评论，已编辑的评论会被忽略。审核前只显示索引，审核后后续实验可以引用你的贡献。静态记录不影响预测得分。
