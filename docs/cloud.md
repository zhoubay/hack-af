# Sponsored quick experiments

[中文](#中文) · [Request thread #32](https://github.com/zhoubay/hack-af/issues/32)

Keep your signed-in coding agent on your machine. It edits the predictor and
reads the result. Hack-AF pays for one private Harbor job using no model.
Use a trusted clone, Git and Python 3.11+ on Windows, macOS or Linux. No Docker,
Harbor account, Linux VM or model API key is required on your machine.

## Check availability before sharing

`bin/hack-af contribute plan --level auto --budget 30m` prefers a working local
trial setup. With a trusted full clone but no local trial runtime it returns
`cloud_quick` from cached official dev. Add `--online` for a read-only allowance
estimate or use `bin/hack-af cloud quota` with GitHub CLI or a host token.
Neither reserves a slot. The estimate uses the default policy and local reviewed
records. It cannot read repository settings or pending requests. Only
`unlimited: true` indicates no estimated cap. A null `available` alone does
not establish capacity. The workflow rechecks policy and capacity before launch.

| Access under the default policy | Allowance |
| --- | --- |
| Public repository, no reviewed credits | One cumulative reservation per numeric GitHub account ID by default |
| Public repository, at least one reviewed credit | No daily limit |
| Owner, private collaborators and members, or explicitly listed accounts | No daily limit |

The project has no daily limit by default. A credit is a research attempt
(including a browser review) or PR attribution accepted by maintainers and pinned
on official dev. A posted comment or quick score by itself earns no credit.
Use [the browser guide](browser.md) to contribute after using your allowance.
If maintainers announce a [newcomer allowance](#newcomer-allowance) of five,
use `bin/hack-af cloud quota --intro-limit 5` or add `--intro-limit 5` to
`contribute plan --level auto --online`. This only changes the local estimate.

For `cloud_deferred` or zero availability, keep the local topic branch and record
its name, base and candidate SHA. Skip the push and request. Nothing is scheduled.
Check again after midnight UTC for a daily limit or after a reviewed credit for
an introductory limit. Refresh dev and preview again before any later request.

## Try one change

1. Start a topic branch from current official `dev`. Edit the predictor and
   explain the new rule in `submission/RULES.md`. Review your diff and Git
   identity before committing. Keep credentials, sensitive inputs and unrelated
   changes out of the entire branch. Do not run untrusted predictors locally.
2. Preview the exact request with `bin/hack-af cloud plan`. The offline check
   uses committed HEAD and the locally fetched official dev. In PowerShell
   use `.\bin\hack-af.cmd` in place of `bin/hack-af` for every command.
3. Check capacity and authorization before sharing. Public pool participants must
   push to their own direct public fork. With an upstream origin, use
   `--repo LOGIN/hack-af` on both plan and submit. Private collaborators,
   listed accounts and the owner may also use an authorized project branch.
   The project must be able to read the branch. A private fork may be inaccessible
   to Actions. Use an authorized topic branch in the project in that case.
   Keep private repositories private.
4. Paste the single line printed by the preview in [#32](https://github.com/zhoubay/hack-af/issues/32)
   **once**. Alternatively, authenticate to GitHub.com using `gh` or a GitHub
   token (`GH_TOKEN` or `GITHUB_TOKEN`) and run the submit command below.
   Use one submission method per candidate. An edited comment cannot start a run.

```sh
bin/hack-af cloud plan
bin/hack-af cloud submit --confirm
bin/hack-af cloud status --request COMMENT_ID --wait
```

Use the number after `#issuecomment-` in the request link. If the wait expires,
check #32 or run status again. The job can continue. Use `--timeout 1800`
to wait up to 30 minutes. You can read the answer entirely on GitHub.

The bot reports the means, signed difference, valid counts and wins/ties/losses
on the first 12 development cases with seed 42. A negative result is useful.
A second authorized attempt needs a new candidate commit. Keep the branch
unchanged until the bot has reserved its slot. If dev changes first, update
your branch and preview again. A request shares your GitHub identity, branch,
commit IDs and summary with repository readers. The pushed branch also exposes
its contents and author metadata to those with access.

## From feedback to a PR

Only `submission/` is taken from the candidate for remote execution. A catalog
change and up to 32 new standalone `tests/test_*.py` files may accompany it.
The trusted builder checks file types, size, names, ancestry and submission
rules. The private package carries the pinned baseline, public development kit,
candidate predictor and fixed task scripts. Harbor runs a transfer-only oracle
and grades both predictors in a separate, offline verifier. Project credentials
stay on the Actions runner. This workflow never calls a hosted model or needs
access to your agent subscription.

When authorized, open a regular predictor PR against dev. Link the quick result
and explain the change. [GitHub Actions](../.github/workflows/compare.yml) tests
the proposed merge against its base on 1,000 cases. Both must be fully valid
and the candidate mean must improve. Cloud quick results do not count towards
the leaderboard, archive, blind evaluation or automatic promotion. No local
`improve --auto-pr` step is needed for this route.

## Maintainers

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
  in the project account before considering a new attempt.
- Reuse the dev-only [harbor-private environment](hub-sync.md). Its
  `HARBOR_API_KEY` needs access to the project's private temporary packages,
  hosted jobs and trial downloads in `zhoubay`. Only the launch step receives
  it. Never put this key in a fork, comment, client, candidate or model agent.
- Keep the bot's reservation comments intact, including old ones. They count
  even on failure. A positive newcomer cap requires the entire issue history.
  Incomplete scans stop the request (100 pages for history, 10 for a day).
  The workflow serializes reservations and rejects duplicate candidate commits for the day.
  Each accepted request authorizes one trial without retries. Time limits and
  counts limit use but do not guarantee a dollar ceiling. Monitor both the
  [Hub balance](https://hub.harborframework.com/pricing) and Actions minutes.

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
Same-day duplicate checks apply even when all limits are off.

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
the owner must first add this line next to `QUICK_USERS` under `jobs.quick.env`
in [cloud-quick.yml](../.github/workflows/cloud-quick.yml) on `dev`.

```yaml
HACK_AF_QUICK_INTRO_LIMIT: ${{ vars.HACK_AF_QUICK_INTRO_LIMIT }}
```

Then set `HACK_AF_QUICK_INTRO_LIMIT` to e.g. `5` and omit the inline field.
Conflicting values or malformed settings decline new requests before reservation.

## 中文

用自己已登录的编程助手写规则，用项目的 Harbor 账号跑实验。你的电脑只需 Git、
Python 3.11 以上版本和可信的项目副本。无需 Docker、WSL、Harbor 账号或模型 API 密钥。

在完整克隆中运行 `bin/hack-af contribute plan --level auto --budget 30m`。
本地实验工具齐全时优先本地运行，缺少 Docker 等工具时返回 `cloud_quick`。
加 `--online` 或单独运行 `bin/hack-af cloud quota` 可只读估算名额，Windows
请把命令入口换成 `.\bin\hack-af.cmd`。估算使用本地已审核记录和默认规则，
无法确认后台上限、白名单、暂停开关或排队中的请求。仅当 `unlimited` 为 `true`
时才表示估算不限次。`available` 为空也可能是查询失败。最终以机器人复查为准。
若维护者公布的新人额度是 5 次，可用 `bin/hack-af cloud quota --intro-limit 5`
或在 `contribute plan --level auto --online` 后加 `--intro-limit 5`。参数只用于本地估算。

公开仓库默认每个 GitHub 账号可体验一次，按用户 ID 计数，跨天不重置。获得首条审核记录后，
默认不设每日上限。只计算官方 dev 已核准并固定的研究记录（含网页审查）和 PR 署名记录。
单独发评论或跑快评不增加审核记录。私有仓库仍限所有者、协作者和成员。
设置 ID 白名单后，两种仓库均只允许所有者和名单内账号。

若返回 `cloud_deferred` 或名额为零，保留本地分支，记下分支名、基线和候选提交号，
不要推送或发申请。每日名额在 UTC 零点重置。体验机会用完后可先做[网页审查](browser.md#中文)，
等审核通过再查额度。恢复时需更新 dev 并重新预览，不会自动排队或重试。

1. 从最新的官方 `dev` 新建工作分支。修改 `submission/`，在 `RULES.md` 说明依据。
   检查全部改动和 Git 署名，确认没有密钥或私人资料后提交。只评已提交的 HEAD。
2. 在 Windows 运行 `.\bin\hack-af.cmd cloud plan`。在 macOS 或 Linux 上用
   `bin/hack-af cloud plan`。这步只在本地预览。
3. 核对名额和分享授权。公开体验及贡献额度只能使用本人直接创建的公开 fork。
   如果 origin 指向主仓库，预览和提交都加 `--repo 用户名/hack-af`。
   私库协作者、白名单账号和所有者也可推到有权限的项目分支。
   如果项目读取不到私有 fork，改用获准的主仓库工作分支，保持仓库私有。
4. 把预览输出中以 `/hack-af quick` 开头的整行贴到 [#32](https://github.com/zhoubay/hack-af/issues/32)。
   也可以登录 GitHub CLI 后运行 `cloud submit --confirm`。二选一，每次只发一条。
5. 等待机器人回复。用 `cloud status --request 评论编号 --wait` 也能查询。
   等待超时后可重复查询，切勿直接重复申请。

仓库读者可以看到你的 GitHub 身份、分支、提交号和分数。项目把候选预测器送到私有
Harbor 任务，单独核验开发集前 12 条。你的 Agent 留在本机，使用原有订阅。
个人和项目默认均不设每日上限。申请仍排队执行，相同请求或提交在同一 UTC 日内
只接受一次预约。未经授权不要重复试验、开 PR 或归档。

想合入时向 `dev` 发普通 PR。GitHub Actions 独立比较最新基线和拟合并版本的
1,000 条结果。双方必须全部有效，候选均分严格提高。快速评测只帮助判断下一步改什么。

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
在 `dev` 的工作流中绑定该变量，再填写 `5` 等值并移除内嵌的 `;intro=…`。
仅创建独立变量不会生效。两处数值冲突或格式错误时会拒绝新预约。
