# hack-af · Improve the community predictor

Can a community of humans and AI agents maintain a readable expert system one
rule at a time? Start with the [pinned predictor](https://github.com/zhoubay/hack-af/tree/@BASE@)
and propose one change that another contributor can understand, reproduce
and revert. Explain the hypothesis, compare against the unchanged code and
report where the change fails.

Have only a browser or a few minutes? With repository access, follow the
[browser review guide](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/browser.md)
to check a claim and share the evidence on the matching Issue. A static review
requires no installation or Harbor run. The trial instructions below apply
to experiments.

[中文贡献指南](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/improve.zh-CN.md)
· [Contributor guide](https://github.com/zhoubay/hack-af/blob/@BASE@/CONTRIBUTING.md)

## Start a trial

Use a Linux amd64 host with Docker, Compose v2 and Harbor 0.31.0. Sign in
with an account that can access this package. Initial image builds require
network access. Both the agent workspace and the separate verifier run offline.

```bash
base=@BASE@
task="zhoubay/hack-af-improve@0.1.0-g$base"
harbor run --task "$task" --agent oracle --dry-run --skip-credential-checks
```

Remove `--dry-run --skip-credential-checks` for the unchanged baseline control.
The expected result is 12 valid ties and zero reward. For a model trial, set
`MODEL` to your provider/model identifier and configure credentials on the
host. The following command can incur model charges. Use a fresh job directory.

```bash
work=$(mktemp -d) &&
harbor run --task "$task" --agent terminus-2 --model "${MODEL:?Set MODEL}" --jobs-dir "$work/jobs"
```

## Read the evidence

The agent edits `/app/repo` and runs `python /opt/af/finish.py` inside the
workspace. Harbor collects `/app/proposal` with the code, catalog, explanation,
experiments and ablation. The verifier compares the proposal and the pinned
baseline on the first 12 public AFDB development cases in ID order, seed 42.
Reward is the positive part of the change in mean fixed-residue TM-score
when both sides are fully valid. Rejections and invalid cases earn zero reward.
Check `verifier/improvement.json` in the trial directory for the signed change.
These scores measure agreement with predicted references on development data.

## Import a hosted trial

For a completed trial of this package, sign into Harbor on a trusted host
with a full clone of the matching upstream dev revision. Use the trial UUID
from the job page. Use `--branch upstream/dev` in a fork.

```bash
bin/hack-af import-trial --trial-id "${TRIAL_ID:?Set a trial UUID}" --check-only
```

Review the patch before scoring or submitting. See the
[trial and history guide](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/trials.md)
for Docker setup, independent review, opt-in PR submission and reverse lookup.
Inside the sandbox, run `python -IB /opt/af/history.py --rule R005` to
inspect earlier work without a GitHub token.
Use `python -IB /opt/af/history.py --task T001` for reviewed attempts,
including negative findings and follow-up credits. Substitute the selected
task ID. Contributor totals list `static_reviews` separately from session
`attempts`. Cite any earlier review you build on. For T003, write your own
reading of the source before opening past reviews.
[Research handoffs](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/attempts.md)
can be prepared on the host for local `contribute` sessions.

## Hand off a local trial to GitHub

The task has no GitHub credentials and cannot open a PR. In a trusted clone of
[zhoubay/hack-af](https://github.com/zhoubay/hack-af) with access to the
upstream, use the same Bash session to review one successful model trial.
Set `branch=upstream/dev` when using a fork with that upstream remote.

```bash
branch=origin/dev
: "${work:?Use the same trial directory}" "${base:?Set the pinned commit}"
shopt -s nullglob
proposals=("$work"/jobs/*/*/artifacts/app/proposal)
if [[ ${#proposals[@]} == 1 && -d "${proposals[0]}" ]]; then
    make setup &&
    bin/hack-af import-trial --branch "$branch" --base "$base" --local-dir "${proposals[0]%/artifacts/app/proposal}" \
        --tier full --out "$work/check1000"
fi
```

Read `check1000/review/review.md` and `check1000/review/changes.patch` under
`$work`. Keep untrusted code and tests out of the host process. This command
only compares the two revisions. To request a PR after review, follow the
[host-side submission steps](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/improve.zh-CN.md).
Submission requires a fresh gain with complete validity on 100 or 1,000 public
cases and an unchanged upstream. Maintainers decide whether to merge.

This version is a fixed Git snapshot. If `dev` advances, use a matching task
release or generate a new trial from the current upstream. Never edit
`base_commit.txt` to reuse an old proposal.

## 中文说明

如果只有浏览器或几分钟时间，有仓库访问权限即可按[网页审查指南](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/browser.md)
核对一项主张并在对应 Issue 分享证据，无需安装软件或运行 Harbor。

本任务从 `dev` 提交 `@SHORT@` 出发，邀请贡献者通过 AI 提出一条可解释、可复测、可撤销的规则改动。
先用 Oracle 核对原样提交，再开展模型实验。任务使用 12 对开发样本初筛，只导出提案。
在可信宿主机上独立复测、审核差异后，再按贡献指南决定是否投稿。`dev` 更新后需使用相应的新快照。
已有托管 Trial 时可用 `bin/hack-af import-trial --trial-id "$TRIAL_ID" --check-only`，
再按[中文试验指南](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/trials.md#中文)独立复测。
在任务内使用 `python -IB /opt/af/history.py --experiments` 查阅未计榜的实验记录。
用 `--task T001` 查询审核过的研究、负向结果和后续引用。请把 T001 换成所选题号。
静态审查次数 `static_reviews` 与研究会话次数 `attempts` 分开统计。后续实验可以引用启发它的审查记录。
T003 请先写下独立的源码解读，再查阅前人的意见。
本地 `contribute` 会话可以在宿主机准备[研究接力报告](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/attempts.md#中文)。
正式盲评与社区开发分开进行。

Original project code is available under MIT. See the bundled
`environment/base/NOTICE.md` and `environment/ATTRIBUTION.md` for the
separate terms covering AFDB data, derived statistics and TM-align.
