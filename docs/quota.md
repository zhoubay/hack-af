# Contribute with a quota target

[中文](#中文)

The default workflow only sets a time limit. Quota checks run on the
trusted host when a source is explicitly selected. They cannot read the
model behind an arbitrary chat, infer subscription units from tokens or
guarantee a minimum remaining balance. They never buy credits, switch
accounts or grant permission to share findings or open a PR.

## Try it offline

Run from a trusted checkout. The first command lists capabilities without
querying a profile. The remaining commands use synthetic data in a separate
local channel. They make no network requests and start no trial.

```sh
bin/hack-af contribute quota
bin/hack-af contribute quota-update manual --quota-channel demo \
  --remaining-percent 64 --remaining-percent 27
bin/hack-af contribute plan --level auto --budget 30m --no-fetch \
  --quota-source manual --quota-channel demo --reserve-percent 20 \
  --confirm-no-overage
```

The tighter window has 27% left, so the plan suggests a short Level 1
review. Replace the sample inputs with **all** current applicable readings
for real use. Use a different channel per account and model group. Never
use a demonstration channel for an actual contribution.

## Live Codex profile

Use this only when the user permits a profile check and this machine's
Codex CLI represents the account doing the work.

```sh
bin/hack-af contribute quota --quota-source codex --reserve-percent 20
```

This starts a short-lived local [Codex App Server](https://learn.chatgpt.com/docs/app-server),
initializes it and requests `account/rateLimits/read`. It creates no model
thread and requests no activity history. It checks all reported subscription
windows conservatively. The profile may differ from a hosted chat. If so,
use a matching host feed or stop. Live reads cannot use `--no-fetch`.

The response may show a remaining percentage **and** a blocked decision.
Codex does not reliably tell us whether paid fallback is off. Only after
verifying it is disabled for this account, use `--confirm-no-overage`.
That flag records a local confirmation. It cannot override an explicit
report of enabled overage. It never changes billing settings.

```sh
bin/hack-af contribute plan --level auto --budget 30m --quota-source codex \
  --reserve-percent 20 --confirm-no-overage
```

Only after a successful trial plan, carry the same inputs and any selected task
into `contribute start`, omitting `--level`. For a static review, follow
[the browser guide](browser.md) without starting a trial. A review that
uses a model also consumes quota. Recheck with `contribute quota` and the
same policy before each block of work. Stop on blocked or missing data.

## How decisions work

- The lowest remaining percentage across reported windows governs. The
  stop line is `--reserve-percent` (default 20) plus `--margin-percent`
  (default 5 percentage points). Both accept integers from 0 to 100.
- At or below the line, stop. With less than 10 additional points of
  headroom, `plan --level auto` recommends a review. Explicit trials and
  PR requests block instead of changing scope. With 10 or more points,
  normal time, environment and permission checks apply. These are initial
  planning heuristics, not measured task costs. Active trials may continue
  down to the stop line.
- A reading expires after 120 seconds or at the first reported reset,
  whichever comes first. Refresh after a reset. No refill is inferred.
  An account change detected by Codex or a change in the number or durations
  of measured windows stops the run. Some providers omit account identity.
  The host must verify the account, selected model and completeness of the
  original observation. Use separate channels if several clients contribute.
- `--strict-reserve` always blocks with current adapters. An in-flight
  request, another session or delayed reporting can consume more than the
  margin. Only the host that controls model requests can decline the next
  one. For an absolute floor, stop unless the provider can enforce it.

## Refresh from a client

For clients other than Codex, the host supplies fresh JSON. Hack-AF does
not log into the client, attach to an existing session or install hooks.
A trusted integration can pipe **one** complete observation into
`bin/hack-af contribute quota-update SOURCE --quota-channel desk`. Use
`--quota-source SOURCE --quota-channel desk` throughout the round.

| SOURCE | Input on stdin |
| --- | --- |
| `acp` | [ACP quota](https://agentclientprotocol.com/rfds/quotas-and-limits) full `quota/status` result or `quota/status_update` params, optionally wrapped in JSON-RPC. Request only on an existing connection advertising `quota`. Supply usage percentages. |
| `claude` | [Claude Code status line](https://code.claude.com/docs/en/statusline) JSON with both `rate_limits.five_hour` and `seven_day`. Initial responses may lack a window. Context percentages cannot substitute for subscription data. |
| `copilot` | [Copilot SDK](https://docs.github.com/en/copilot/how-tos/copilot-sdk/features/usage-and-billing) TypeScript `account.getQuota()` result with finite percentage meters or `quotaSnapshots`. |
| `antigravity` | [Antigravity status line](https://antigravity.google/docs/cli/statusline/) JSON containing `quota` buckets with `remaining_fraction` and `reset_time`. Counts alone are insufficient. |
| `opencode` | [OpenCode Go](https://opencode.ai/docs/console/go/#usage) usage result with rolling, weekly and monthly percentage windows. |
| `manual` | Supply repeated `--remaining-percent` flags, without stdin. Each value is remaining on a 0–100 scale. |

For example, a host with an established ACP connection can forward a
fresh result in this format. The example uses a synthetic observation.

```sh
printf '%s\n' '{"pools":[{"poolId":"plan","meters":[{"meterId":"week","window":"P7D","usedPercent":73}]}]}' \
  | bin/hack-af contribute quota-update acp --quota-channel example
```

For live integrations, send `--observed-at` with the original Unix time in
seconds, especially for queued events. Without it, the command assumes
the reading is fresh at invocation. Never replay cached data as fresh.
Updates replace the complete snapshot. Older timestamps are rejected.
A malformed refresh invalidates that channel's prior reading. A failed
refresh must also stop the calling host. Do not attach model transcripts,
tokens or client configs. The command discards unrecognized fields and
stores only normalized metrics in private `build/quota/` files.

## Pause, preserve progress and resume

The CLI checks again immediately before launching and before forwarding
each `task` and `exec`. The host should also run the following check **before**
requesting more model work and proceed only on exit code 0 with `ready`.

```sh
bin/hack-af contribute checkpoint RUN
printf '%s\n' 'Preserve this observation for my next session.' \
  | bin/hack-af contribute checkpoint RUN --save-note
bin/hack-af contribute status RUN
bin/hack-af contribute resume RUN
```

A failed admission check latches `paused`. An ordinary status query never
contacts a provider. Refresh the original source, then explicitly resume
the same live worker. A checkpoint can replace the local UTF-8 note up to
16 KiB even while paused. It lives at `build/contributions/RUN/progress.md`.
Notes, balances and account bindings stay outside Harbor and public reports.
Do not put secrets in the notes.

A pause blocks new research commands. It does not suspend the container,
extend the Harbor timeout or interrupt a model already running elsewhere.
If the proposal is complete, `finish RUN` remains available for packaging
and independent verification, including any previously authorized PR.
It does not need another model request. A terminal worker cannot resume.
Preserve the note and use `report RUN` for the existing research handoff.

## 中文

默认仅限制 Agent 时间。只有显式指定额度来源时才启用检查。上面的离线示例
用两个模拟窗口演示选题。正式参与时，先确认本机客户端与研究使用同一个
账户、模型及计费方式。Codex 可以主动查询。其他客户端需要可信宿主持续
将最新完整读数交给 `quota-update`，或手动填写各窗口的剩余百分比。
工具不会读取当前聊天的隐藏用量，也不会安装钩子或修改订阅设置。

- 默认尽量保留 20%，另留 5 个百分点缓冲。按所有已知窗口中剩余最少的判断。
  剩余不超过 25% 时暂停。高于 25% 且低于 35% 时，自动选题只推荐阅读审查。
  这两条线是初始策略，尚未用真实成本校准。剩余达到 35% 仍要检查时间和环境。
- 读数满 120 秒、任何窗口已重置、数据异常或额外付费情况未知时停止。
  仅在确认已关闭额外付费后才能使用 `--confirm-no-overage`。
  如果要求保证保留额度，使用 `--strict-reserve`，目前会拒绝启动。
- 在下一段推理前执行 `contribute checkpoint RUN`。检查失败后不再请求模型。
  可将已有笔记通过标准输入交给 `checkpoint RUN --save-note`。刷新后用
  `resume RUN` 恢复同一条仍存活的会话。暂停期间 Harbor 计时继续。
  工具无法取消外层客户端已经发出的模型请求。
- 已完成的提案仍可用 `finish RUN` 收尾，沿用原有投稿授权。分享报告和提交 PR
  各自需要授权。不要把额度、账户信息或私人笔记写入社区记录。
