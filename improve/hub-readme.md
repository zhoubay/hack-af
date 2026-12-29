# hack-af · Improve the community predictor

Can a community of humans and AI agents develop a readable expert system
that approaches neural structure predictions? Start with the
[pinned predictor](https://github.com/zhoubay/hack-af/tree/@BASE@)
and choose your own hypothesis. You can alter a single decision, combine
methods or rewrite the entire predictor. Keep the CLI and explain the logic,
sources and limitations in `submission/RULES.md`. Rule IDs are optional.

This published task contains a **fixed snapshot** of the predictor and
selected history. It cannot browse GitHub, fetch new tags or publish results.
To explore other starting points, use the
[trusted host workflow](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/improve.md#choose-archived-inputs-on-the-trusted-host)
to create a local task. Repeated `--from-commit` options combine archived
changes. Use `--reference-commit` to inspect a source without applying it.
The host also supports guided board questions through `contribute plan`
and `contribute start` with either `--guided` or `--task T001`.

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
workspace. Harbor collects `/app/proposal` with the code, optional catalog, explanation,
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

Review the patch before scoring or submitting. The trusted host can preserve
a candidate, including a negative result, in the
[commit archive](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/experiment-archive.md).
Preview with `bin/hack-af experiments publish --review "$REVIEW_DIR" --author "$LOGIN" --via-fork --show-patch`
when using an existing direct fork. Review the exact commit and permission
to share it before confirming. See the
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
can be prepared on the host for guided local `contribute` sessions.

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
An automatic PR requires a fresh comparison against current `dev` with all
**1,000** development cases valid on both sides and a strictly higher mean
fixed-residue TM-score. Neither a Harbor reward nor an archived measurement
authorizes promotion. Maintainers decide whether to merge.

If `dev` advances, use `import-trial --archive-base "$base"` with the original
trial and pinned SHA for historical review only. For promotion, use a
matching task release or generate a new trial from the current upstream.
Never edit `base_commit.txt` to reuse an old proposal.

## 中文说明

如果只有浏览器或几分钟时间，有仓库访问权限即可按[网页审查指南](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/browser.md)
核对一项主张并在对应 Issue 分享证据，无需安装软件或运行 Harbor。

本任务从 `dev` 提交 `@SHORT@` 出发，默认自由选题，允许重写整个预测器。规则编号可选，
保留命令行接口和 `submission/RULES.md`。Hub 提供固定离线快照，任务无法直接访问 GitHub。
可信宿主机可另建本地任务，用多个 `--from-commit` 组合提交，或用 `--reference-commit` 只读参考。
希望按社区课题参与时，在 `contribute plan` 和 `contribute start` 上加 `--guided` 或 `--task T001`。

先用 Oracle 核对原样提交，再开展模型实验。任务使用 12 对开发样本初筛，只导出提案。
即使未提分，也能在宿主机预览并授权[归档提交](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/experiment-archive.md#中文说明)。
要自动提 PR，必须使用当前 `dev` 作为对照，独立复测全部 1,000 条开发样本，
双方全部有效，且候选的平均固定残基 TM-score 严格提高。合并仍需审核。
`dev` 前移后，原 Trial 可指定 `--archive-base` 在旧版上复测归档。要晋级请用最新基线重跑。
已有托管 Trial 时可用 `bin/hack-af import-trial --trial-id "$TRIAL_ID" --check-only`，
再按[中文试验指南](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/trials.md#中文)独立复测。
在任务内使用 `python -IB /opt/af/history.py --experiments` 查阅未计榜的实验记录。
用 `--task T001` 查询审核过的研究、负向结果和后续引用。请把 T001 换成所选题号。
静态审查次数 `static_reviews` 与研究会话次数 `attempts` 分开统计。后续实验可以引用启发它的审查记录。
T003 请先写下独立的源码解读，再查阅前人的意见。
有关联课题的本地 `contribute` 会话可以在宿主机准备[研究接力报告](https://github.com/zhoubay/hack-af/blob/@BASE@/docs/attempts.md#中文)。
正式盲评与社区开发分开进行。

Original project code is available under MIT. See the bundled
`environment/base/NOTICE.md` and `environment/ATTRIBUTION.md` for the
separate terms covering AFDB data, derived statistics and TM-align.
