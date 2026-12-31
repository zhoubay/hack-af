# Run on Harbor

[中文](#中文) · [Request thread #32](https://github.com/zhoubay/hack-af/issues/32)

Compare your change against the baseline. Hack-AF pays for a private
Harbor job that runs without a model. Your signed-in coding agent stays on
your machine to edit the predictor and read the result.
Use a trusted clone, Git and Python 3.11+ on Windows, macOS or Linux. No Docker,
Harbor account, Linux VM or model API key is required on your machine.

## Choose a panel

**The workflow in this revision accepts Quick only.** For a Full plan, stop
at `bin/hack-af harbor plan --tier full`. Keep the branch local. Do not push,
submit or automatically switch to Quick. Wait for the owner to
[enable Full](cloud-rollout.md) and announce it in
[#32](https://github.com/zhoubay/hack-af/issues/32). An `open` quota response alone cannot confirm
that Full is enabled. Both tiers share access rules, a queue and quotas.
Neither requires a PR, a previous run or a positive score.

| Choice | Preview | Cases reported from one paired run |
| --- | --- | --- |
| Full (automatic research plan) | `bin/hack-af harbor plan --tier full` | First 12, first 100, all 1,000 |
| Quick (standalone CLI default) | `bin/hack-af harbor plan --tier quick` | First 12 |

For full, the exact single-line form is `/hack-af full OWNER/hack-af BRANCH BASE40 HEAD40`.
Use the preview to fill in both 40-character commit IDs. Choose `quick` in
place of `full` for a short run. The two predictors use the same public
development cases in ID order and seed 42. The three full rows overlap.
Each reports mean fixed TM-scores, candidate minus dev, valid counts and
wins/ties/losses. The sign can change as more cases are included.

For Quick, the project may keep the request metadata, code change fingerprints
and verified case scores to help reviewers find earlier work. Two choices are
off by default. Add `--public-credit` to permit public attribution or
`--archive-code` to permit permanent storage of the full patch. Use the same
flags on `harbor plan` and `harbor submit`. You can [record or change either
choice for an earlier request](../records/quick-experiments/README.md).

## Check availability before sharing

`bin/hack-af contribute plan --level auto --budget 30m` prefers a working local
trial setup. With a trusted full clone but no local trial runtime it returns
`cloud_full` from cached official dev. Choose `--tier quick` explicitly on
`contribute plan` for a 12-case diagnostic (`cloud_quick`). Standalone
`harbor plan` and `harbor submit` still default to Quick when the tier is
omitted. Add `--online` to the contribution plan for a read-only allowance
estimate or use `bin/hack-af harbor quota` with GitHub CLI or a host token.
Both read the same policy and reservations in #32. Neither pushes, posts or
reserves a slot. **Reservations measure usage.** Six reservations leave 994
slots under a 1,000 cap and zero under a six-slot cap. Never infer a limit
from a count, an announcement or a configuration example. The old
`--intro-limit` option is accepted but ignored.

| Field | How to read it |
| --- | --- |
| `status`, `source`, `as_of`, `age_seconds` | Check the policy link and age. `open` describes the pool. Personal access still needs verification. |
| `checked_at` | UTC time of this check, even when the policy is unknown. Only `as_of` dates the public signal. |
| `user_daily_remaining`, `project_remaining` | Separate balances since midnight UTC. Only `project_unlimited: true` confirms the project cap is off. |
| `lifetime_remaining` | Public newcomers under default access share one allowance per account across all days. Reviewed credit ends this tier. |
| `available` | Smallest applicable balance. A null value implies capacity only with `unlimited: true`. |

Use a fresh trusted checkout for the local reviewed credits. A credit is a
research attempt (including a [browser review](browser.md)) or PR attribution
accepted and pinned on official dev. Pending requests are excluded. Actions
rechecks access and limits before reservation.

For `cloud_deferred`, a paused pool, zero or unknown capacity, keep the branch,
base and candidate SHA locally. Do not push or apply. Missing, expired, edited
or unverified policy yields `unknown` and a nonzero `harbor quota` exit code.
Use current dev to read automatic announcements. For `unknown`, check the
[refresh job](#refresh-the-public-policy) and GitHub access. For a daily
limit, recheck after midnight UTC. Refresh dev and preview again before sharing.

## Try one change

1. Start a topic branch from current official `dev`. Edit the predictor and
   explain the new rule in `submission/RULES.md`. Review your diff and Git
   identity before committing. Keep credentials, sensitive inputs and unrelated
   changes out of the entire branch. Do not run untrusted predictors locally.
2. Preview the exact request with `bin/hack-af harbor plan --tier full` or,
   for an explicit diagnostic, `bin/hack-af harbor plan --tier quick`. The offline check
   uses committed HEAD and the locally fetched official dev. In PowerShell
   use `.\bin\hack-af.cmd` in place of `bin/hack-af` for every command.
3. Proceed only if #32 accepts your selected tier. Check capacity and
   authorization before sharing. Public pool participants must
   push to their own direct public fork. With an upstream origin, use
   `--repo LOGIN/hack-af` on both plan and submit. Private collaborators,
   listed accounts and the owner may also use an authorized project branch.
   The project must be able to read the branch. A private fork may be inaccessible
   to Actions. Use an authorized topic branch in the project in that case.
   Keep private repositories private.
4. Paste the preview line starting with `/hack-af quick` or `/hack-af full` in [#32](https://github.com/zhoubay/hack-af/issues/32)
   **once**. Alternatively, authenticate to GitHub.com using `gh` or a GitHub
   token (`GH_TOKEN` or `GITHUB_TOKEN`) and run the matching submit command.
   Use one submission method per candidate and tier. An edit cannot start a run.
   Once Full is available, use `--tier full` on both plan and submit.

Use these commands only for an explicitly authorized Quick diagnostic.

```sh
bin/hack-af harbor plan --tier quick
bin/hack-af harbor submit --tier quick --confirm
bin/hack-af harbor status --request COMMENT_ID --wait --timeout 3000
```

Use the number after `#issuecomment-` in the request link. With
[fair scheduling](cloud-scheduling.md), `queued` covers validation and waiting
for capacity. `running` covers launch, execution and checks on an interrupted
job. Keep your branch unchanged until launch. `--wait` continues until
`completed`, `incomplete`, `declined`, `failed` or `cancelled`. If the wait expires,
check #32 or run status again. The job can continue.

A Full result marked `incomplete` has invalid predictions (scored zero) or
lacks a verified report. Missing or unverified cases prevent publication
of any scores. Check with a maintainer before resubmitting. A negative
delta with all cases valid is a completed result.

During a [pause](#verify-pause-replies), each valid new request for an enabled
tier gets one `declined` reply. The wait exits with code 1. Nothing was queued
or charged. Keep the commit. After reopening, check the quota, refresh dev and
submit a fresh request. Declined requests never restart automatically.

Once Full is available, you may upgrade the same candidate on the same UTC day
with a **new request** if authorized and within quota. Quick and full share
personal and project daily limits and the cumulative newcomer allowance.
Each reservation uses one slot, even if the run fails. Quick followed by full
uses two slots. With only one slot left, you can choose full directly.
The bot rejects duplicate candidate/tier pairs for that day. If dev changes
before launch, update your branch and preview again. A request shares your
GitHub identity, branch, commit IDs and summary with repository readers.
The pushed branch also exposes its contents and author metadata to those
with access.

## From feedback to a PR

Only `submission/` is taken from the candidate for remote execution. A catalog
change and up to 32 new standalone `tests/test_*.py` files may accompany it.
The trusted builder checks file types, size, names, ancestry and submission
rules. The private package carries the pinned baseline, public development kit,
candidate predictor and fixed task scripts. Harbor runs a transfer-only oracle
and grades both predictors in a separate, offline verifier. Project credentials
stay on the Actions runner. This workflow never calls a hosted model or needs
access to your agent subscription.

When authorized, [submit a round experiment](rounds.md) and link the Harbor
result. GitHub Actions independently compares both programs on 1,000 public
cases. Both must be fully valid. Only a promotion needs a strict gain.
Harbor results are advisory. They supply no leaderboard score, blind result,
automatic promotion or experiment tag.
A [reviewed Quick source](collaboration.md#quick-attribution) can receive
method credit on a later Full promotion without its own PR. No local
`improve --auto-pr` step is needed for this route.

## Maintainers

See [fair scheduling](cloud-scheduling.md) for both required concurrency
variables, the queue and timeout recovery. Set both variables before reopening.

- [The workflow](../.github/workflows/cloud-quick.yml) accepts new requests
  only in #32 on protected default branch dev in zhoubay/hack-af. By default,
  the owner and GitHub-classified collaborators or members of this private
  repository can participate. Public visibility enables the introductory and
  reviewed tiers above. A list of comma-separated numeric GitHub IDs without
  spaces in `HACK_AF_QUICK_USERS` replaces **both** defaults. The owner retains
  access. Keep this list for a limited pilot.
- Set `HACK_AF_QUICK_PAUSED=true` to pause new requests. Close #32 to block
  pending requests at the live check. Check Hub separately before cancelling
  any previously submitted job. On a timeout, look up `hack-af-quick-COMMENT_ID`
  or `hack-af-full-COMMENT_ID` in the project account before considering a new attempt.
- Reuse the dev-only [harbor-private environment](hub-sync.md). Its
  `HARBOR_API_KEY` needs access to the project's private temporary packages,
  hosted jobs and trial downloads in `zhoubay`. Only the worker evaluation step receives
  it. Never put this key in a fork, comment, client, candidate or model agent.
- Keep the bot's reservation comments intact, including old ones. They count
  even on failure. The scheduler requires the entire issue history and stops
  on an incomplete scan. It serializes admissions and reservations across
  both tiers. Workers run in parallel within the shared concurrency limits.
  Legacy reservations count as Quick.
  Each accepted request authorizes one trial without retries. Time limits and
  counts limit use but do not guarantee a dollar ceiling. Monitor both the
  [Hub balance](https://hub.harborframework.com/pricing) and Actions minutes.

### Refresh the public policy

The [refresh workflow](../.github/workflows/cloud-policy.yml) checks the shared
Quick and Full policy on every push to `dev` and at 00:17, 06:17, 12:17 and
18:17 UTC. It publishes changes in #32 on the next check and renews unchanged
announcements after 11 hours, usually twice a day. Use current `dev` to check
the source with `bin/hack-af harbor quota`. Older clients only read manual replies.

- For an immediate check, choose **Actions → hack-af · Refresh sponsor policy →
  Run workflow → dev**. This job never fetches a candidate, reserves a slot or
  uses the Harbor key. Running the [scheduler](cloud-scheduling.md) manually
  can start queued work.
- The bot publishes the pool state, access mode and limits. It keeps the
  allowlist private. Clients defer when they cannot verify access. The
  scheduler also requires two valid [concurrency limits](cloud-scheduling.md#owner-rollout).
  Automatic checks do not validate those limits. A pool can show `open`
  while the scheduler cannot grant requests. Configure both before reopening.
- Set `HACK_AF_QUICK_PAUSED=true` to pause new grants. To invalidate an
  estimate immediately, the owner can post `/hack-af policy paused` in #32.
  This blocks automatic reopening for 24 hours or until the owner posts
  `/hack-af quick policy`. A verified pause reply also invalidates an older
  open estimate. Late replies to older requests cannot undo a newer refresh.
- Keep the comments intact. A manual refresh invalidates older estimates
  until the admission job replies or a newer automatic check publishes.
  [Scheduled runs can be delayed](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
  The 24-hour validity period starts when GitHub creates the automatic run
  or the owner's request, including queue time. Expired policies yield `unknown`.

### Verify pause replies

The [workflow](../.github/workflows/cloud-quick.yml) includes a separate
`paused` job for Quick. The [Full rollout](cloud-rollout.md) extends both
the admission and pause checks to Full.

To verify without a trial, post `/hack-af quick policy` as owner in #32.
While paused, check for a `paused` response. After reopening, post that line
again and check for a fresh `open` response with limits. Neither check fetches
a candidate or spends a Harbor slot.

### Optional daily limits

In **Settings → Secrets and variables → Actions → Variables**, edit the
[repository variable](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-variables)
`HACK_AF_QUICK_USERS`. Keep the existing ID list if access is restricted.
Use the literal `default` prefix only to select the default access policy.

| Value | Access | Daily limits (user / project) |
| --- | --- | --- |
| Unset | Default | None / none |
| `27,41` | Owner and IDs 27 and 41 | None / none |
| `27,41;user=0;project=50` | Same list and owner | None / 50 |
| `default;user=5;project=0` | Default | 5 / none |
| `default;user=5;project=50` | Default | 5 / 50 |

Include both fields in this order, without spaces. Use `0` to disable either
cap or a positive decimal integer without leading zeros to enable it. Invalid
settings decline requests before reservation. New runs count all reservations
since 00:00 UTC, including failures and reservations made while limits were off.
The user cap includes the owner. When enabled, reviewed public contributors
receive the smaller of that cap and one plus their reviewed credit count.
Same-day duplicate checks apply even when both shared limits are off.

### Newcomer allowance

In [Actions → Variables](https://github.com/zhoubay/hack-af/settings/variables/actions),
edit the repository variable `HACK_AF_QUICK_USERS`. This only affects public
participants without reviewed credit under default access. It grants no access
to a private repository and cannot override an ID list. Keep any existing
list and daily settings. Add or change `;intro=…` **last**, without spaces.

| Value | Effect on newcomers |
| --- | --- |
| `default;intro=0` | Disable introductory runs |
| `default;intro=5` | Five reservations total across all days |
| `default;intro=unlimited` | Remove the cumulative cap |
| `default;user=2;project=50;intro=5` | Five total, at most two per day, sharing 50 daily slots |

Omitting `intro` restores one reservation. Use a nonnegative integer without
leading zeros or lowercase `unlimited`. Daily limits apply independently.
Changes affect new workflow runs. Earlier reservations count, even during an
unlimited period. Raising the cap from one to five leaves four after one use.
After the first reviewed credit, only the reviewed policy applies.

**Optional separate variable.** The existing workflow forwards only
`HACK_AF_QUICK_USERS` for these limits. To use a standalone repository variable,
the owner must add this line to the top-level `env` in
[cloud-quick.yml](../.github/workflows/cloud-quick.yml) and next to
`QUICK_USERS` in the refresh step of
[cloud-policy.yml](../.github/workflows/cloud-policy.yml) on `dev`.

```yaml
HACK_AF_QUICK_INTRO_LIMIT: ${{ vars.HACK_AF_QUICK_INTRO_LIMIT }}
```

Then set `HACK_AF_QUICK_INTRO_LIMIT` to e.g. `5` and omit the inline field.
Conflicting values or malformed settings decline new requests before reservation.

## 中文

用 **Run on Harbor** 对比你的改动和基线，费用由项目承担。
用自己已登录的编程助手写规则。你的电脑只需 Git、
Python 3.11 以上版本和可信的项目副本。无需 Docker、WSL、Harbor 账号或模型 API 密钥。

**本版工作流只接受快评（Quick）申请**。完整评测（Full）目前仅可用
`bin/hack-af harbor plan --tier full` 在本地预览。所有者另行[启用完整评测](cloud-rollout.md#中文)
并在 [#32](https://github.com/zhoubay/hack-af/issues/32) 公布开放前，保留本地分支，
不推送、不提交、不自动降到 Quick。
`harbor quota` 返回 `open` 只能说明共享池开放。两档共用参与资格、队列和额度，
均无需先开 PR、跑快评或取得正向结果。
完整请求格式为 `/hack-af full OWNER/hack-af BRANCH BASE40 HEAD40`，用预览生成两个
40 位提交号。两版预测器按相同 ID 顺序、随机种子 42 各跑 1,000 条公开开发样本。
机器人从这一次运行中分别汇总前 12 条、前 100 条和全部 1,000 条。每行给出双方
固定对应 TM-score 均值、候选减基线的差值、有效数和胜平负。三行样本重叠，不能相加。

在完整克隆中运行 `bin/hack-af contribute plan --level auto --budget 30m`。
本地实验工具齐全时优先本地运行，缺少 Docker 等工具时默认返回 `cloud_full`。
若明确需要诊断前 12 条，在 `contribute plan` 上加 `--tier quick` 选择 `cloud_quick`。
单独运行 `harbor plan` 和 `harbor submit` 而未指定档位时仍默认 Quick。
加 `--online` 或单独运行 `bin/hack-af harbor quota` 可只读估算名额，Windows
请把命令入口换成 `.\bin\hack-af.cmd`。两者都读取 #32 的可信策略和预约记录，
不会推送、发评论或预约。**预约数只表示用量。** 同样是 6 次预约，上限为 1,000 时
还剩 994 次，上限为 6 时才用完。不要从用量、旧公告或配置示例推断上限。
旧参数 `--intro-limit` 仍可传入，已不参与计算。

- 核对 `source`、`as_of` 和 `age_seconds`。`status` 为 `open` 时仍需确认个人准入。
  `checked_at` 是本次查询的 UTC 时间，即使状态未知也会返回。公开状态的时间以 `as_of` 为准。
- `user_daily_remaining` 和 `project_remaining` 分别表示个人、项目在本 UTC 日的余额。
  仅当 `project_unlimited` 为 `true` 时，才可确认没有项目上限。
- 公开仓库默认准入下，新人按账号累计计算 `lifetime_remaining`，跨天不重置。
  本地只统计官方 dev 固定的已审核研究记录（含[网页审查](browser.md#中文)）和 PR 署名。
  获得首条审核记录后结束新人阶段。
- `available` 取所有适用余额的最小值。值为空时，只有 `unlimited` 为 `true` 才表示不限次。
  排队请求不计入估算，机器人会在预约前复查。

策略缺失、过期、被编辑或无法验证时，`harbor quota` 返回 `unknown` 和非零退出码。
若计划为 `cloud_deferred`、评测暂停、名额未知或为零，请保留本地分支，记录基线和候选提交号，
不要推送或发申请。请用最新 dev 读取自动公告，并检查 GitHub 访问权限和[刷新任务](#维护者刷新公开额度)。
每日额度在 UTC 零点重置。恢复时需更新 dev 并重新预览。

快评可保留请求信息、代码改动指纹及经核验的逐例分数，用于追溯方法来源。
公开署名与永久保存完整代码补丁分别授权，默认均关闭。可在 `harbor plan` 和
`harbor submit` 中使用相同的 `--public-credit` 或 `--archive-code` 选项，也可同时使用。
已有请求可在 [#32 补充或变更授权](../records/quick-experiments/README.md#choose-permissions)，无需重新评测。

1. 从最新的官方 `dev` 新建工作分支。修改 `submission/`，在 `RULES.md` 说明依据。
   检查全部改动和 Git 署名，确认没有密钥或私人资料后提交。只评已提交的 HEAD。
2. 在 Windows 运行 `.\bin\hack-af.cmd harbor plan --tier full`。在 macOS 或 Linux 上用
   `bin/hack-af harbor plan --tier full`。这步只在本地预览。明确需要快评时改用 `--tier quick`。
3. 确认 #32 已接受所选档位后，核对名额和分享授权。公开体验及贡献额度只能使用本人直接创建的公开 fork。
   如果 origin 指向主仓库，预览和提交都加 `--repo 用户名/hack-af`。
   私库协作者、白名单账号和所有者也可推到有权限的项目分支。
   如果项目读取不到私有 fork，改用获准的主仓库工作分支，保持仓库私有。
4. 把预览输出中以 `/hack-af quick` 或 `/hack-af full` 开头的整行贴到 [#32](https://github.com/zhoubay/hack-af/issues/32)。
   也可以登录 GitHub CLI 后运行 `bin/hack-af harbor submit --tier quick --confirm`，完整评测开放后用
   `bin/hack-af harbor submit --tier full --confirm`。二选一，每次只发一条。
5. 等待机器人回复。用 `bin/hack-af harbor status --request 评论编号 --wait` 也能查询。
   评论编号是申请链接中 `#issuecomment-` 后的数字。
   完整评测可加 `--timeout 3000` 等待 50 分钟。超时后可重复查询，切勿直接重复申请。

[公平调度](cloud-scheduling.md#中文)下，`queued` 表示正在排队或校验，
`running` 表示已开始执行或正在核实 Harbor 状态。启动前不要修改分支。
`--wait` 会等到完成、结果不完整、拒绝、失败或取消。维护者须设置两项并发变量。

暂停期间，已启用档位的每条有效新申请会收到一次 `declined` 回复，
等待命令以退出码 1 结束。申请未排队、未扣费。请保留提交，恢复开放后重新查名额、
更新 dev、预览并发起新申请。已拒绝的申请不会自动执行。

仓库读者可以看到你的 GitHub 身份、分支、提交号和分数。项目把候选预测器送到私有
Harbor 任务中，由独立验证器评测。你的 Agent 留在本机，使用原有订阅。
有无效预测时按零分计，并在完整评测中标记 `incomplete`。报告缺失或核验失败时不发布分数。
双方全部有效且差值为负，仍是一次完成的评测。

两档共用个人和项目的每日额度及新人累计额度。每次预约占一个名额，预约后失败也计数。
同一 UTC 日内，同一个候选提交每档只能预约一次。获得授权且名额充足时，可以先跑快评，
再用同一提交发一条新的完整评测申请，合计占两个名额。只剩一个名额时也可直接选完整评测。
旧版预约按快评计入。

获准后可向 `dev` [提交本轮实验](rounds.md#中文)。GitHub Actions 独立评测本轮基线和投稿。
公开开发集的 1,000 条预测必须全部有效。只有晋级时要求均分严格提升。
两档 Harbor 结果只供参考，均不产生榜单成绩、实验标签、盲评分数或自动晋级。
若后续版本采用了快评方法，
原作者经[审核](collaboration.md#中文)后可在该版本的 Full 成绩下署名，无需另提 PR。

### 维护者刷新公开额度

[刷新工作流](../.github/workflows/cloud-policy.yml)在每次推送到 `dev` 时，以及每天
北京时间 02:17、08:17、14:17、20:17 检查快评和完整评测共用的额度策略。配置变化后
在下次检查时公布，未变化的公告满 11 小时才续发，通常每天两条。请用最新 `dev` 的
`harbor quota` 核对 #32 中的公告链接。旧版客户端只识别手动刷新回复。

- 需要立即检查时，选择 **Actions → hack-af · Refresh sponsor policy → Run workflow → dev**。
  该任务不拉取候选代码、不占名额，也不使用 Harbor 密钥。手动运行[调度工作流](cloud-scheduling.md#中文)
  则可能启动排队中的评测。
- 机器人只公布开关、准入模式和上限，不公开白名单。客户端无法确认准入资格时会暂缓提交。
  自动刷新不校验调度器的[两项并发上限](cloud-scheduling.md#中文)。请在恢复开放前设置好这两项。
  若缺失或格式有误，即使公告显示 `open`，调度器也无法发放新名额。
- 设置 `HACK_AF_QUICK_PAUSED=true` 可暂停发放新名额。若要立即撤销旧估算，所有者可在 #32
  单独发 `/hack-af policy paused`。该指令在 24 小时内阻止自动恢复。重新开放后，所有者可发
  `/hack-af quick policy` 提前解除。可信的暂停回执也会使较早的开放估算失效，旧申请的迟到回执
  不会覆盖更新的公告。
- 请保留原评论。手动刷新后旧估算立即失效，等待受理任务回复或更新的自动公告。
  24 小时有效期从 GitHub 创建自动任务或所有者发出指令时算起，包含排队时间。过期后返回 `unknown`。

### 验证暂停回复

[工作流](../.github/workflows/cloud-quick.yml)已包含独立的快评暂停回复任务。
[启用完整评测](cloud-rollout.md#中文)时，受理和暂停回复两处都会增加对完整评测的支持。

所有者可在 #32 发 `/hack-af quick policy` 验证。暂停时应收到 `paused`，
恢复后重新发一条，应收到带最新上限的 `open`。两次验证都不会获取候选代码或消耗
Harbor 评测名额。

### 维护者设置每日上限

在仓库 **Settings → Secrets and variables → Actions → Variables** 中编辑
`HACK_AF_QUICK_USERS`。已有白名单时保留原数字 ID 列表，在末尾追加
`;user=5;project=50`。例如 `27,41;user=5;project=50` 仍只允许所有者和列出的两个账号，
每个账号每天最多 5 次，全项目最多 50 次。采用默认访问规则时写 `default;user=5;project=50`。
**不要用 `default` 替换需要保留的白名单。**

两项按顺序填写，不加空格。填 `0` 关闭对应上限，或填不带前导零的正整数启用。
只保留原 ID 列表也可关闭两项上限。格式错误时拒绝预约。设置对新触发的工作流生效，
统计从当天 UTC 00:00（北京时间 08:00）起的全部预约，包括不限次期间和预约后失败的任务。
个人上限也适用于所有者。启用个人上限时，公开参与者在首次贡献审核通过后，
每日可用次数取个人上限和「1 加已审核贡献数」中的较小值。暂停新申请仍使用
`HACK_AF_QUICK_PAUSED=true`。

### 调整新人累计体验次数

打开 [Actions → Variables](https://github.com/zhoubay/hack-af/settings/variables/actions)，
新建或编辑仓库变量 `HACK_AF_QUICK_USERS`。只对公开仓库默认准入下尚无审核贡献的账号生效。
私库、所有者、白名单账号和已有审核贡献者的规则不变。保留原有白名单和每日上限，
将 `;intro=…` 放在最后，不加空格。**不要用 `default` 覆盖已有白名单。**

| 变量值 | 新人可用次数 |
| --- | --- |
| `default;intro=0` | 关闭新人体验 |
| `default;intro=5` | 跨天累计 5 次 |
| `default;intro=unlimited` | 取消累计上限 |
| `default;user=2;project=50;intro=5` | 累计 5 次，个人每天最多 2 次，全项目每天共用 50 次 |

可填不带前导零的非负整数或小写 `unlimited`。恢复默认可写 `intro=1`。
保存后对新触发的工作流生效，个人和项目日限仍有效。历史预约不会清零，
包括不限次期间和预约后失败的任务。例如已用 1 次，调到 5 次后还剩 4 次。
首条贡献通过审核后，按已有审核记录的规则计算。

若想单独设置 `HACK_AF_QUICK_INTRO_LIMIT`，需由所有者先按[上方示例](#newcomer-allowance)
在 `dev` 的快评和自动刷新两个工作流中同时绑定该变量，再填写 `5` 等值并移除内嵌的 `;intro=…`。
仅创建独立变量不会生效。两处数值冲突或格式错误时会拒绝新预约。
