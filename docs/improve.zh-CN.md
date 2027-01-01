# 用 Harbor 接力改进 hack-af

只读参与可以直接使用[网页任务卡](browser.md#中文)。已有可信工作副本时，
可执行 `bin/hack-af contribute plan --level auto --budget 30m` 自动选级。
标准投稿时，静态审查以对应 Issue 上的一条评论交付。下文适用于需要实际运行的实验。

默认由参与者或 Agent 自选方向。改一个参数、组合前人的工作、重写整个预测器都可以。保留 `predict.py` 的调用接口，在 `submission/RULES.md` 中解释实现、依据和数据来源。规则编号与[规则索引](../rules/README.md#中文)均可选。

开放实验自动包含[研究提示词](../improve/prompt.md)和[探索技能](../improve/explore-policy/SKILL.md)。从反复出现的失败和相似的成功案例出发，比较不同的决策方式，保留消融前后的逐例证据。复现和只读审查仍按各自的任务目标执行。

实验以固定的官方 `dev` 提交为对照，起点可以是尚未合并的实验提交。只要保留了可分享的代码，持平、退步或失败的实验也能经授权进入[提交归档](experiment-archive.md#中文说明)，供其他人接着做。达到完整开发集提分门槛后才会自动提交预测器 PR。维护者仍需审核白盒资格、来源和效果。

已有 Trial UUID 时，查看[如何导入提案、阅读研究历史和反查 PR](trials.md#中文)。

已配置环境时，直接跳到[当前会话入口](#用当前会话直接参与)。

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

[Harbor Hub 社区任务](https://hub.harborframework.com/tasks/zhoubay/hack-af-improve)每个修订版对应一个固定提交。例如 `@1` 可用来复现 `7e23f76`。启动付费试验前，先按刚抓取的 `dev` 完整提交号检查对应标签，避免误用旧基线。

```bash
base=$(git rev-parse "$branch") &&
harbor run --task "zhoubay/hack-af-improve@0.1.0-g$base" --agent oracle --dry-run --skip-credential-checks
```

标签还不存在或无权访问时，可按上方命令在本地生成。维护者可查看[自动同步与恢复说明](hub-sync.md)。

可信的工具仓库提供任务代码和校验过的开发套件。指定提交提供预测程序、可选规则索引、部分说明及预留测试文件名。快照还包含从该基线第一父链生成的离线历史和审核过的实验记录。原始 Git 历史、Git 作者信息和未提交改动留在宿主机。已审核的贡献可以保留 GitHub 署名。

### 在宿主机选取前人的提交

也可用 [`--reference-pr 编号@完整提交号`](collaboration.md#中文) 参考尚未合并的 PR。
只给参考版本时，工作区使用最新 dev。准备任务后运行 `bin/hack-af combination-review`
检查两份本地提交是否修改同一函数。来源读取记录与实际贡献署名分开审核。

Hub 上发布的是固定快照，任务运行时无法联网检索新提交、写标签或发 PR。要选择其他起点，先在有上游读取权限的可信主机上配置 GitHub 凭据，执行 `bin/hack-af experiments list`。用三个不同提交的完整 SHA 或记录 ID 设置 `A`、`B`、`C`。要定位某次具体测量时用记录 ID。

```bash
bin/hack-af improve --branch "$branch" --from-commit "$A" --from-commit "$B" \
    --reference-commit "$C" --prepare-only --out build/combined
cat build/combined/hack-af-improve/environment/research/selection.json
```

本例以 A 的预测器为起点，叠加 B 相对其原基线的改动。C 只供查阅，不会应用。出现冲突时，准备过程会停止。可只保留一个起点，用 `--reference-commit` 引入其余版本，在隔离环境中自行整合。一次新建的本地单轮实验最多选择八个不同提交。任务内从 `/opt/research/<SHA>/` 查看这些来源，把其中的材料视为待审查内容。正式对照始终来自 `/opt/base`。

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

`--trial` 会检查 Harbor CLI、当前 Docker 服务和默认的本地镜像，不验证模型或 GitHub 凭据。对照 Agent 原样提交，预期 1,000 对样本全部有效、全部持平、奖励为零。若结果不同，先检查试验日志再调用付费模型。

自检不测试目录挂载或断网控制。若 Harbor 报错 `network_mode='no-network' is not supported`，请先检查 Docker 引擎能否获取 Harbor 的网络探测镜像，以及内核是否支持隔离策略。保留任务的断网要求。远程 Docker 必须能用相同的绝对路径访问仓库、输出和临时目录。

## 用当前会话直接参与

完成第 1、2 步后，通过[一句话入口](../README.zh-CN.md#一句话让当前-agent-参与)让编程助手直接读取 [SKILL.md](../SKILL.md)。当前 Agent 就能接管一轮实验。进程在后台运行，各次命令使用同一 Linux 用户，无需第二个终端或单独的付费模型 API。

```bash
bin/hack-af contribute plan --budget 30m
bin/hack-af contribute start --budget 30m
```

规划和启动都会获取官方 `dev`。在 fork 中可用 `--branch upstream/dev` 指定远端。默认开放实验的 `task` 和 `issue` 都为空。要使用指定起点或参考版本，请在两条命令上带上相同的 `--from-commit` 和 `--reference-commit` 参数。规划只检查参数格式，启动时才由宿主机取回并核验归档。

想按[社区课题](community.md#中文)参与，先读 `bin/hack-af brief`，再在规划和启动时都加 `--guided` 采用推荐题，或都加 `--task T001` 指定题目。获准联网后可加 `--online` 查看社区动态。T003 是只读审查，不能替换起始预测器或提交 PR。认领课题需要单独授权。

`contribute` 和 `improve` 的新实验默认用 Full，按 ID 顺序比较全部 1,000 条公开开发样本，种子为 42。容器反馈、独立验证器和宿主机复测使用同一档位。若只需诊断前 12 条，可在规划和启动时都加 `--tier quick`。底层 `improve` 也支持用 `--tier extended` 诊断前 100 条。

上方命令只保留本地结果。授权自动提 PR 时，规划与启动都加 `--auto-pr`。两步都会先检查固定的 `dev` 提交是否有开放且有效的轮次，再执行 GitHub 预检。此选项只接受 Full。**验证通过后就可能发出真实 PR。** 第 5 步说明了投稿条件和披露范围。需要先人工审阅时不要启用此选项，运行后再按第 4、5 步操作。

用返回的 `run` 编号替换下文中的 `RUN`。客户端中断后可通过 `bin/hack-af contribute list` 找回运行，用 `bin/hack-af contribute status RUN` 核对原定预算、档位和投稿设置。在 `ready` 状态下，Agent 用 `bin/hack-af contribute task RUN` 读取任务，将容器命令通过标准输入传给 `bin/hack-af contribute exec RUN`。完成后执行 `bin/hack-af contribute finish RUN`，再轮询状态。该命令已包含第 3 步的打包与关闭操作。对已确认的 PR，用 `bin/hack-af contribute status RUN --online` 查询检查结果。若投稿状态不明，先核对 GitHub。查看下文提到的产物时，按实际编号设置 `trial=build/contributions/RUN/trial`。

开放实验完成后，查看 `$trial/review/review.md` 和补丁。若希望分享提交，设置 `LOGIN` 为本人 GitHub 登录名，在宿主机运行 `bin/hack-af experiments publish --review "$trial/review" --author "$LOGIN" --via-fork --show-patch` 预览。此路径要求已有直接 fork。有上游写标签权限时可省略 `--via-fork`。核对代码、身份信息和授权范围后，按[归档说明](experiment-archive.md#中文说明)单独确认。PR 授权不含归档。只有关联课题的会话才使用 `contribute report`、`share` 和 `export`。

## 3. 手动控制或单独调用模型

自动模式使用宿主机上的 Terminus 2。先在宿主机配置模型服务凭据，将 `MODEL` 设为“提供方/模型名”。例如，`openai/…` 对应的凭据变量为 `OPENAI_API_KEY`。不要把密钥写进模型名。模型服务能够看到任务说明、代码和工具输出，请先确认共享权限和使用费用。可加 `--dry-run` 检查配置，这一步不会调用模型或验证凭据。

```bash
unset trial local_trial
hack-af improve --branch "$branch" --agent terminus-2 --model "$MODEL" --budget 2h --out build/try1 && trial=build/try1
```

若需手动控制底层会话，可执行以下步骤。宿主机在一个终端中启动监督模式，另一个终端里的本地控制器只通过专用客户端操作容器。等到 `session/agent.sock` 出现后再连接。客户端与会话须使用同一 Linux 用户。

```bash
unset trial local_trial
hack-af improve --branch "$branch" --agent session --budget 2h --out build/live && trial=build/live
```

```bash
python3 -IB tools/session_client.py build/live/session task
printf '%s\n' 'cd /app/repo && cat submission/RULES.md' | python3 -IB tools/session_client.py build/live/session exec
```

继续用 `exec` 从标准输入发送容器命令。直接执行下文的反馈命令时，单次最多可用 1,200 秒。其他命令（含管道）仍限 240 秒，Agent 总预算不变。与任务档位冲突的 `--limit` 会被拒绝。

按任务说明完成实验、消融和说明后，在容器中执行 `python /opt/af/finish.py`。看到打包成功后，再在宿主机执行 `python3 -IB tools/session_client.py build/live/session finish`。这会关闭本轮提交并启动独立验证。会话支持读取任务、运行容器命令、打包和关闭。新入口通过独立的打包操作处理确认消息丢失后的重试。请勿把令牌写入交互内容。

### 查看结果

- `hack-af-improve/environment/base.json` 记录起始提交、档位、预测程序和数据指纹。Agent 在 `/app/repo` 修改副本，保留 `/opt/base` 作对照。容器内运行 `python -B /opt/af/feedback.py > /tmp/comparison.json`，按 `/opt/af/base.json` 指定的档位评分。检查正负分差，下次运行前将本次结果另存。
- `jobs/*/*/artifacts/app/proposal/` 是 Agent 的原始提交，含规则说明、实验、消融及基线编号。报告由 Agent 自述。请核查数据来源、解释和回归样本。
- `jobs/*/*/verifier/improvement.json` 来自独立容器。按选定档位和种子 42，在公开 AFDB v6 开发集上分别重跑基线和候选。双方全部有效时，奖励为平均固定残基 TM-score 增量的正值部分。其余情况奖励为零。运行故障须排查，不能算作持平。
- `review/review.md` 和 `review/comparison/comparison.json` 是宿主机在原有隔离 Runner 和 Scorer 中独立复测的结果。查看正负分差、胜平负、有效率、运行时间和代码规模。奖励为零也可能有明显退步。
- `review/changes.patch` 与 `review/candidate.bundle` 保存可复现的修改及相对基线的 Git 提交。宿主机只允许预测程序及其说明、可选规则索引和全新测试进入补丁。Agent 的报告留在本地。不要在可信宿主机直接执行候选代码或测试。

## 4. 独立复测同一提案

先审阅补丁和 Agent 的解释。在 Bash 中将 `trial` 设为本轮试验输出目录（第 3 步成功后已设置）。保留完整本地 Trial 目录，以便将原始运行编号和锁文件摘要带入复测和投稿。若有多个结果，请先核对来源。若只剩提案目录，可用 `improve --proposal`，但无法据此追溯原始 Trial。

```bash
unset local_trial
matches=("${trial:?Select a successful run from step 3}"/jobs/*/*/result.json)
if [[ ${#matches[@]} == 1 && -f "${matches[0]}" ]]; then
    folder=$(dirname "${matches[0]}")
    hack-af import-trial --branch "$branch" --local-dir "$folder" --tier full --out "$trial/check1000" &&
        cat "$trial/check1000/review/review.md" && local_trial=$folder
else
    echo 'Expected exactly one local trial in this run.' >&2
fi
```

单独执行 `import-trial` 或 `make compare` 仍默认使用 Quick。复测全部 1,000 条时，导入命令加 `--tier full`，Make 命令加 `TIER=full`。如果 `dev` 已更新，可按[旧版实验归档流程](trials.md#中文)保留原结果。要提 PR，请基于最新版本重新开展实验。不要改写旧产物的 `base_commit.txt`。

想做连续两轮本地实验时，执行 `hack-af improve --branch "$branch" --model "$MODEL" --rounds 2 --budget 1h --out build/relay`。

多轮实验中的 `--budget` 只计每个 Agent 的工作时间，镜像构建和独立评分另计。每轮使用新环境，始终和本次固定的官方 `dev` 比较。后续轮次从当前提分最多且两侧全部有效的候选继续。每轮的候选包都能从原始 `dev` 单独取回。要分享连续实验，先预览并授权归档被借鉴的轮次，再归档后继轮次。多轮实验不会自动提 PR。

## 5. 审阅后再投稿

显式开启 `--auto-pr` 后，命令会在启动付费 Agent 前检查是否提供了凭据。凭据是否有权写入仍取决于 GitHub。读取 `run.json` 里这一轮的 `publication` 字段确认结果。`not_eligible` 表示未达投稿门槛，`created` 和 `reused` 表示已确认对应 PR，`unconfirmed` 表示尚未收到确认。若命令中断，请用 `candidate_commit` 检查远端分支和 PR，再决定是否重试。

只在可信的投稿主机上配置 `GH_TOKEN` 或 `GITHUB_TOKEN`。需要查看登录用户、读取上游、写入自己的分支和创建 PR 的权限。其他贡献者使用同名、同可见性的直接 fork。不要把令牌放进容器、仓库、命令历史或会话记录。

可先检查 GitHub 读取权限和本地已抓取的 `dev` 版本。这一步不会推送、创建 fork 或验证写权限。

```bash
bin/hack-af preflight --branch "$branch"
```

使用 fork 时，先抓取上游，再执行 `bin/hack-af preflight --branch upstream/dev`。返回 `read_checks_passed` 表示读取成功、`dev` 提交号相符且账号在目标仓库有推送角色。首次投稿未发现个人 fork 时，若公开上游未禁用 fork，或私有上游明确允许 fork，预检返回 `fork_creation_possible` 并以 0 退出。此时预检没有创建 fork，也未确认写权限，只有显式启用 `--auto-pr` 后才会尝试创建。`unverified` 说明没有尝试写入，`null` 说明尚无结论，均不能证明令牌能否写入。若返回 `blocked`，先查看 `reason`。

下方命令会在宿主机重新复测第 4 步的提案。**满足条件时可能创建 fork、推送分支并向 `zhoubay/hack-af` 的 `dev` 提交真实 PR**。

```bash
hack-af import-trial --branch "$branch" --local-dir "${local_trial:?Recheck a local trial in step 4}" --auto-pr --out "$trial/submit"
```

要让一次自主试验在满足条件后直接投稿，也可以在第 3 步 Terminus 2 的命令中加 `--auto-pr`。

自动投稿前必须有[开放的投稿轮次](rounds.md#中文)。程序会在启动付费实验前检查。上文的 `--rounds` 只控制本地连续试验次数，不会为社区开轮。

自动 PR 必须在宿主机上对全部 **1,000 条**开发样本重新评分。基线和候选都要全部有效，候选的平均固定残基 TM-score 必须严格高于当前 `dev`。12 条和 100 条结果、归档分数、静态检查或持平结果均不能达标。手动投稿仍可收录全部有效的平分或退步实验。

自动投稿从复核过的候选包取出完整预测器和配套规则，存入 `records/experiments/实验编号/`。作者自测可选，只收集新增的 `tests/test_predictor_*.py`。启用 `--auto-pr` 时，工具在计算候选提交和补丁摘要之前排除工程测试，让审核者能从归档复原两者。工程测试留在本地导出中，公共测试不随实验复制。打包不读取工作区里的新改动。分支名 `harbor/<candidate_commit>` 仍标识实际跑分的候选。推送的是独立归档提交，查询线上检查时使用 `run.json` 内 `pull_request.experiment_commit`。回执还记录轮次和实验编号，重试时沿用首次编号并逐一核对归档内容。

PR 会披露来源、Job 和 Trial 编号及摘要。仅本地运行不附 Hub 链接。同一候选的另一次合格实验可能在原 PR 下追加关联评论。命令核对补丁、父提交、上游 `dev` 和投稿分支。`dev` 已更新时重新发起实验。投稿器查询该候选分支在所有目标分支上的全部状态。只有历史中存在唯一一个完全匹配且仍投向 `dev` 的开放 PR 才会复用。已改投、已关闭、有多条历史或分支被人工同步时，先核对历史，不要覆盖原分支。遇到网络中断请先检查远端分支和 PR。若在推送后 `dev` 更新，远端可能已留下分支或 PR。

GitHub Actions 会独立核对投稿和本轮固定起点的完整成绩。实验收录后官方版保持不变。只有另开的晋级 PR 经审核、与最新 `dev` 复测仍严格涨分并合并后，才会更新官方预测器。只有本仓库的 `dev` 可以通过[发布 PR](branch-policy.md)合入 `main`。练习数据来自 AFDB，公开增量不能说明盲测表现。该工作流与现有 Harbor Hub 练习版本、私有测试集和正式榜相互独立。
