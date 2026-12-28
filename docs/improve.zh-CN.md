# 用 Harbor 接力改进 hack-af

一轮实验从社区 `dev` 分支的固定提交开始。Agent 交出一条可以解释、撤销和复测的规则改动。维护者通过 GitHub PR 决定是否保留它。下次拉取 `dev` 时，所有人都能从已合并的结果继续。

## 1. 确定从哪个版本开始

在可信的 Linux amd64 完整克隆中使用 Git、GNU coreutils 和 Python 3.11 或更新版本。Python 的 SQLite 需要支持 `deserialize`。有仓库权限时，可以直接克隆项目。

```bash
git clone --branch dev git@github.com:zhoubay/hack-af.git
cd hack-af
branch=origin/dev
```

**如果已克隆自己的 fork**，在该副本中执行下面的命令。已经配置过 `upstream` 时跳过第一行。

```bash
git remote add upstream git@github.com:zhoubay/hack-af.git
git fetch upstream
branch=upstream/dev
```

使用 fork 时，请确认本机工具来自受信任的上游版本。可以从 `upstream/dev` 新建一个干净的工作分支，再执行下方命令。

选好分支后，检查本地缓存的提交号和开发套件，再生成任务快照。这一步可以离线执行，无需 Docker、Harbor 或 API 密钥。

```bash
export PATH="$PWD/bin:$PATH"
hack-af doctor --branch "$branch"
hack-af improve --branch "$branch" --no-fetch --prepare-only --out build/start
cat build/start/hack-af-improve/environment/base.json
```

核对 `base_commit` 与自检输出的提交号是否相同。每次运行使用新的输出目录。后续命令默认刷新远端分支。离线复现时加 `--no-fetch`，要求分支保持在指定版本时加 `--base <完整提交号>`。本地分支可用 `--branch dev`。`--main` 仍可作为 `--branch` 的别名。自检和本地实验可以指定 `main` 复现历史版本，投稿预检和自动 PR 只接受 `dev` 基线。

[Harbor Hub 社区任务](https://hub.harborframework.com/tasks/zhoubay/hack-af-improve)的修订版 `@1` 固定在 `7e23f76`，不会随 GitHub 分支更新。`dev` 前移后，按上方命令生成新快照再投稿。

可信的工具仓库提供任务代码和校验过的开发套件。指定提交提供预测程序、规则目录、部分说明及预留测试文件名。未提交的规则修改和 Git 历史不会进入快照。

## 2. 检查运行环境

准备本机 Linux Docker 服务、Compose v2 或更新版本、GNU Make 和 tar。已安装 Harbor 时跳过虚拟环境和安装步骤。本项目验收使用的 Harbor 0.31.0 安装包要求 Python 3.12 或更新版本。可把下方的 `python3.12` 换成已安装的更新版本。首次构建需联网下载依赖和镜像。

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install 'harbor==0.31.0'
make setup
hack-af doctor --branch "$branch" --trial
hack-af improve --branch "$branch" --agent oracle --out build/control
cat build/control/review/review.md
```

`--trial` 会检查 Harbor CLI、当前 Docker 服务和默认的本地镜像，不验证模型或 GitHub 凭据。对照 Agent 原样提交，预期 12 对样本全部有效、全部持平、奖励为零。若结果不同，先检查试验日志再调用付费模型。

自检不测试目录挂载。远程 Docker 必须能用相同的绝对路径访问仓库、输出和临时目录。

## 3. 选择 Agent

自动模式使用宿主机上的 Terminus 2。先在宿主机配置模型服务凭据，将 `MODEL` 设为“提供方/模型名”。例如，`openai/…` 对应的凭据变量为 `OPENAI_API_KEY`。不要把密钥写进模型名。模型服务能够看到任务说明、代码和工具输出，请先确认共享权限和使用费用。可加 `--dry-run` 检查配置，这一步不会调用模型或验证凭据。

```bash
unset trial proposal
hack-af improve --branch "$branch" --agent terminus-2 --model "$MODEL" --budget 2h --out build/try1 && trial=build/try1
```

也可以把下列操作交给当前的 Codex 会话。宿主机在一个终端中启动监督模式，另一个终端里的本地控制器只通过专用客户端操作容器。等到 `session/agent.sock` 出现后再连接。客户端与会话须使用同一 Linux 用户。

```bash
unset trial proposal
hack-af improve --branch "$branch" --agent session --budget 2h --out build/live && trial=build/live
```

```bash
python3 -IB tools/session_client.py build/live/session task
printf '%s\n' 'cd /app/repo && cat submission/RULES.md' | python3 -IB tools/session_client.py build/live/session exec
```

继续用 `exec` 从标准输入发送容器命令。每条调用最多 240 秒。按任务说明完成实验、消融和说明后，在容器中执行 `python /opt/af/finish.py`。看到打包成功后，再在宿主机执行 `python3 -IB tools/session_client.py build/live/session finish`。这会关闭本轮提交并启动独立验证。会话只接受任务读取、容器命令和结束三个操作。请勿把令牌写入交互内容。

### 查看结果

- `hack-af-improve/environment/base.json` 记录起始提交、预测程序和数据指纹。Agent 在 `/app/repo` 修改副本，保留 `/opt/base` 作对照。可用 `python /opt/af/feedback.py --limit 3` 做初筛。
- `jobs/*/*/artifacts/app/proposal/` 是 Agent 的原始提交，含规则说明、实验、消融及基线编号。报告由 Agent 自述。请核查数据来源、解释和回归样本。
- `jobs/*/*/verifier/improvement.json` 来自独立容器。以公开 AFDB v6 开发集按 ID 排序的前 12 条样本、种子 42，分别重跑基线和候选。双方全部有效时，奖励为平均固定残基 TM-score 增量的正值部分。其余情况奖励为零。运行故障须排查，不能算作持平。
- `review/review.md` 和 `review/comparison/comparison.json` 是宿主机在原有隔离 Runner 和 Scorer 中独立复测的结果。查看正负分差、胜平负、有效率、运行时间和代码规模。奖励为零也可能有明显退步。
- `review/changes.patch` 与 `review/candidate.bundle` 保存可复现的修改及相对基线的 Git 提交。宿主机只允许预测程序、规则目录文件和全新测试进入补丁。Agent 的报告留在本地。不要在可信宿主机直接执行候选代码或测试。

## 4. 扩大同一提交的复测范围

在第 3 步启动试验的同一个 Bash 终端继续。成功结束后，`trial` 指向本次输出目录。先审阅补丁和 Agent 的解释。仅当目录里有一份提案且复测成功时，才会设置第 5 步投稿用的 `proposal`。若找到多份提案，请先核对来源并选择只含一份提案的试验目录。

```bash
unset proposal
matches=("${trial:?Select a successful run from step 3}"/jobs/*/*/artifacts/app/proposal)
if [[ ${#matches[@]} == 1 && -d "${matches[0]}" ]]; then
    printf '%s\n' "${matches[0]}"
    hack-af improve --branch "$branch" --proposal "${matches[0]}" --tier extended --out "$trial/check100" &&
        cat "$trial/check100/review/review.md" && proposal=${matches[0]}
else
    echo 'Expected exactly one proposal in this run.' >&2
fi
```

复测全部 1,000 条时改用 `--tier full --out "$trial/check1000"`。如果 `dev` 已更新，请基于新版本重新发起实验。不要改写旧产物的 `base_commit.txt`。

想做连续两轮本地实验时，执行 `hack-af improve --branch "$branch" --model "$MODEL" --rounds 2 --budget 1h --out build/relay`。

多轮实验中的 `--budget` 只计每个 Agent 的工作时间。镜像构建和独立评分另计。每一轮都用新的环境。仅在宿主机测得正增量且两侧完全有效时，后继任务才采用候选作为临时基线。否则保留原基线。每轮目录保留相对上轮的增量包，`run.json` 串起提交链。多轮实验仅用于本地探索。社区接力按独立 PR 逐次审查，每合并一次，下一次工作从最新的 `dev` 开始。

## 5. 审阅后再投稿

显式开启 `--auto-pr` 后，命令会在启动付费 Agent 前检查是否提供了凭据。凭据是否有权写入仍取决于 GitHub。读取 `run.json` 里这一轮的 `publication` 字段确认结果。`not_eligible` 表示未达投稿门槛，`created` 和 `reused` 表示已确认对应 PR，`unconfirmed` 表示尚未收到确认。若命令中断，请用 `candidate_commit` 检查远端分支和 PR，再决定是否重试。

只在可信的投稿主机上配置 `GH_TOKEN` 或 `GITHUB_TOKEN`。需要查看登录用户、读取上游、写入自己的分支和创建 PR 的权限。其他贡献者使用同名、同可见性的直接 fork。不要把令牌放进容器、仓库、命令历史或会话记录。

可先检查 GitHub 读取权限和本地已抓取的 `dev` 版本。这一步不会推送、创建 fork 或验证写权限。

```bash
bin/hack-af preflight --branch "$branch"
```

使用 fork 时，先抓取上游，再执行 `bin/hack-af preflight --branch upstream/dev`。返回 `read_checks_passed` 表示读取成功、`dev` 提交号相符且账号在目标仓库有推送角色。`unverified` 说明没有尝试写入，`null` 说明尚无结论，均不能证明令牌能否写入。若返回 `blocked`，先查看 `reason`。

下方命令会在宿主机重新复测第 4 步的提案。**满足条件时可能创建 fork、推送分支并向 `zhoubay/hack-af` 的 `dev` 提交真实 PR**。

```bash
hack-af improve --branch "$branch" --proposal "${proposal:?Recheck one proposal in step 4}" --auto-pr --out "$trial/submit"
```

要让一次自主试验在满足条件后直接投稿，也可以在第 3 步 Terminus 2 的命令中加 `--auto-pr`。

自动 PR 默认用 100 条公开样本重测，也可选 `--tier full` 使用全部 1,000 条。12 条初筛、静态检查、持平、退步和有效性失败均不能单独触发投稿。命令核对补丁、父提交、上游 `dev` 和投稿分支。`dev` 已更新时重新发起实验。重复提交相同候选会复用已有开放 PR。遇到网络中断请先检查远端分支和 PR。若在推送后 `dev` 更新，远端可能已留下分支或 PR。

GitHub Actions 对拟合并结果再做成对比较。合并由维护者决定。只有本仓库的 `dev` 可以通过[发布 PR](branch-policy.md)合入 `main`。练习数据来自 AFDB，公开增量不能说明盲测表现。该工作流与现有 Harbor Hub 练习版本、私有测试集和正式榜相互独立。
