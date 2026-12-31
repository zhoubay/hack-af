# Follow research contributions

[中文](#中文) · [Role review](credit-review.md) · [Research handoffs](attempts.md)

Open `contributors.html` in the development history artifact, or run
`make history` on the latest trusted dev checkout and open
`build/history/contributors.html`. The page works offline. Search by GitHub
login, choose a person, then follow a work in either direction. The source
links open GitHub only when clicked. The same public fields are in
`contributors.json`. There is no combined score.

```sh
bin/hack-af history --contributors
bin/hack-af history --contributor LOGIN
bin/hack-af history --task T001
bin/hack-af history --attempt ID
```

Replace LOGIN or ID with a value returned by the directory or task.
Use `id:NUMBER` to select a specific numeric GitHub account. These queries
default to the locally fetched `origin/dev`. In a fork add `--branch upstream/dev`.
Inside the improvement task, use `python -IB /opt/af/history.py` with the
same query flags. The task contains the reviewed history eligible at its
pinned baseline. For T003, record your independent reading before consulting
the profiles or earlier reports.

## How recognition works

For an adopted [#32 Quick request](collaboration.md#quick-attribution),
the original author can receive method credit without opening a PR or filing
a separate report. Anyone can [request a correction](https://github.com/zhoubay/hack-af/issues/new?template=attribution.md).

* An [archived observation or experiment](attempts.md) gives its author a
  work page. A separate [maintainer decision](credit-review.md) recognizes
  an original rule proposal, an independent replication, an informative
  negative result or a confirmed audit finding. Unreviewed comments and
  private drafts stay out of the directory.
* One other study using two of your reports counts as one citing work, with
  both reasons visible. A study can reuse a control, replicate, explain or
  challenge a result. Each distinct citing GitHub account counts once.
  Your own follow-ups have their own count. A shared agent or different
  account does not prove independence.
* Earlier reports without a reviewed explanation appear as context. The
  original task query still shows raw parent links under `contributors`.
  Use `reviewed_works` and the directory for reviewed uses. Each link stays
  within one task. A profile spans all tasks.
* Follow reviewed links through any number of studies to find downstream PRs.
  A PR reachable by two routes counts once for a given contributor. Your own
  linked PRs are listed separately. A link alone establishes neither a merge
  nor a score gain. The [performance leaderboard](../records/README.md)
  retains its existing rules.

## Cite earlier work in an automatic PR

For a new guided `contribute start --task T001 --auto-pr` session, prepare a small UTF-8
JSON file on the trusted host outside the proposal. Use real IDs from reviewed
history. Use `[]` to explicitly report independent work with no direct
references. Omitting the file preserves the existing submission flow.
For an open experiment, use [archived commit inputs](experiment-archive.md)
and credit authors in the explanation. `--reference-commit` supplies source
code for inspection. The `--references` option below cites reviewed
attempt IDs within a guided task.

```json
[
  {
    "attempt_id": "A0123456789abcdef0123",
    "kind": "explains",
    "reason": "The earlier comparison motivated a separate check of panel size."
  }
]
```

Use up to eight different earlier records from the same task. Choose
`uses`, `replicates`, `explains` or `challenges`. Write one public-safe line
of up to 400 characters per source. Keep private data, credentials, paths
and links out. The host derives the author and source links from the archive.

```sh
bin/hack-af contribute finish RUN --references refs.json
bin/hack-af contribute finish RUN --references refs.json --confirm-references SHA256
```

The first command previews the references without closing the session.
Check the destination, task, sources and text against what the participant
authorized. Replace SHA256 with the preview's `confirm` value. The second
command finishes the run. The PR still requires an independent qualifying
host comparison. For a direct new `bin/hack-af improve` run, add
`--research-task T001 --auto-pr --references refs.json` to the selected agent
options. Preview first, then repeat with the digest to start it. Imported
trials and already exported proposals keep their original task attribution.

On lost responses, check session and PR state first. Repeating a submission
never rewrites existing references. Keep the same file and confirmation for
a retry. A PR can carry references without any separate issue post. When
sharing an experiment instead, use `parent_attempts` and describe each use in
the report. Publication still requires authorization.

## Review a PR without a separate report

From a trusted checkout with read access to the upstream GitHub repository,
replace NUMBER with the PR number. For an automatic round submission fetch
the current PR head first, including the original archive in its history.
The verifier rebuilds the candidate and patch from the archive in a disposable
Git repository. It checks the complete experiment tree after a dev sync and
pins both the original archive and current head. No command writes to GitHub.

```sh
git fetch origin dev
git fetch origin refs/pull/NUMBER/head
bin/hack-af attempts stage-pr --pr NUMBER
bin/hack-af attempts stage-pr --pr NUMBER --accept-sha256 SHA256
```

For a verified original rule proposal, add `--proposal Q001 --reason "…"` to
**both** commands with a reviewed ID and a concrete reason. This is required
for crediting a PR with an explicit empty reference list. Before accepting,
check the author, consent, exact candidate and patch, assessment evidence,
and actual use of each source. Confirm that a PR claiming an original proposal
is supported by the diff. A PR with a moved head requires fresh review and a
matching candidate. The preview digest covers the selected credit record.

The second command saves `records/credits/prs/NUMBER.json` locally. Add the
returned digest under the **integer** key NUMBER in `tools/pr_credit.py`'s
`REVIEWED` mapping. Submit both changes together for maintainer review on dev.
Run `bin/hack-af attempts check --branch origin/dev`, `make test` and
`make history` first. Check the person's page in the generated directory.

A later report matching the same account, task, base, candidate and patch
shares the PR's attribution. Reuse the proposal ID across revisions. Conflicts
require a review of both records. For a correction, update the decision and
its digest together in a reviewed change. To withdraw an attribution, remove
the decision and its pin together and verify affected follow-ups. Keep the
original source intact. Rebuild to recalculate counts.

## 中文

对未限定课题的开放 PR 和已归档实验，使用[跨实验署名审核](collaboration.md#review-credit)。
阅读材料本身不会获得署名。采用、改写、复现、比较和替代的依据各自保留，贡献历史与成绩分开。

在可信完整克隆的 dev 分支运行 `make history`，打开
`build/history/contributors.html`。按 GitHub 用户名搜索后，可以从贡献者主页
查看某份研究的上游依据和后续用途。用 `bin/hack-af history --contributors`
查询全体贡献者，加 `--contributor 用户名` 时请省略 `--contributors`。
T003 先写下独立解读，再查历史。

开放实验用[提交归档](experiment-archive.md#中文说明)记录起点和参考版本，并在说明中保留署名。
关联课题的自动 PR 可在宿主机准备上方格式的 `refs.json`，写明本任务内已审核的
研究编号、用途和理由。用途分别为沿用、复现、解释、反驳。明确没有直接
引用时填 `[]`。在支持引用的新自动投稿会话中，按上方两步命令先预览，
核对授权范围和公开内容后再用摘要确认。用户未授权时保留本地草稿。
通过独立评测后，PR 即可携带研究来源，无需额外发 Issue 评论。

自动投稿先按上例获取完整 PR 历史，核对原归档、当前提交和重建的候选与补丁。
维护者可通过 `attempts stage-pr` 预览和存档 PR 引用。只有维护者审核、
固定摘要并合入 dev 的来源进入正式目录。报告角色需按[审核说明](credit-review.md)
单独认定。一个后续研究引用同一作者多份材料，按人计一次。自引、未核实用途的
上下文及间接关联分开展示。后续 PR 只表示存在研究联系，合并与分数需独立核实。
