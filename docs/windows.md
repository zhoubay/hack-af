# Windows quick start

[中文](#中文)

Use a full trusted clone, Git for Windows and Python 3.11+ with SQLite
deserialize. In PowerShell, run the commands from the repository root.
The launcher uses the executable in `PYTHON`, the Python launcher, a local
Codex Python runtime if present, then `python.exe`. To choose an interpreter
for this shell, set `$env:PYTHON` to its full executable path.

```powershell
.\bin\hack-af.cmd doctor
.\bin\hack-af.cmd brief
.\bin\hack-af.cmd contribute plan --level auto --budget 30m
.\bin\hack-af.cmd history --task T001
.\bin\hack-af.cmd history --experiments 8
```

Pin one trusted commit, use the [browser template](browser.md) and save
the draft as UTF-8. Validate it locally with the following command.

```powershell
.\bin\hack-af.cmd attempts preview T001 --file ".\draft.md"
```

Preview checks the format, earlier reviewed parents and actual line ranges.
It does not contact GitHub or publish. Use an authorized GitHub client to
check for duplicates and submit a single comment if the user requested it.
In a fork add `--branch upstream/dev` to doctor, history and preview.
Use `brief --online` only with authorized GitHub read access.

Windows supports reviewed tasks, attempts, historical experiment notes, contributors and
an optional read-only quota check with a signed-in native `codex.exe`.
The `history --experiments` command reads curated notes. For complete commits,
use the [commit archive](experiment-archive.md) with a trusted host token
(`GH_TOKEN` or `GITHUB_TOKEN`) and a full clone with official dev up to date.
Run `.\bin\hack-af.cmd experiments list` and then
`.\bin\hack-af.cmd experiments fetch $ID` with a returned ID. The verified
objects stay in Git without changing the working tree. Treat the sources as
untrusted. Pass the same ID on the Linux host when starting a trial.
Host quota feeds, rule and commit audits, Docker trials, session control
and automatic PRs use [Linux amd64](improve.md), including WSL2.
Run those commands inside Linux with its own complete checkout and tools.
The Windows launcher never installs a distribution or starts a trial.

## 中文

在可信的完整克隆中使用 Git for Windows 和支持 SQLite deserialize 的 Python 3.11 以上版本。
在仓库根目录打开 PowerShell，依次运行上方命令。需要指定解释器时，可以在当前窗口设置
`$env:PYTHON = 'C:\路径\python.exe'`。如使用自己的 fork，自检、历史查询和草稿预览需加
`--branch upstream/dev`。

原生 Windows 可以直接做一级审查。按照[网页任务卡](browser.md#中文)选择题目，使用同一
dev 提交的永久链接。用 UTF-8 保存草稿后，以 `attempts preview T001 --file ".\草稿.md"`
检查格式、行号和已审核的父记录。请把 T001 换为所选任务。预览只读，不会发表评论。
需要查看实时任务时，可在已有 GitHub 读取授权的环境中使用 `brief --online`。得到投稿授权
后，先检查是否已有重复结论，再通过 GitHub 提交一次。

支持查询已审核的任务、研究记录、实验摘要和贡献者。`history --experiments` 读取已审核的历史摘要。
要查阅[完整的归档提交](experiment-archive.md#中文说明)，请在可信主机使用已配置的
`GH_TOKEN` 或 `GITHUB_TOKEN`，先获取官方最新 `dev`。用
`.\bin\hack-af.cmd experiments list` 查询，再用
`.\bin\hack-af.cmd experiments fetch $ID` 取回选中的实验。此操作不改变工作树。
在 Linux 主机发起实验时可以直接指定同一个 ID。
可选的 Codex 额度检查需要已登录的原生
`codex.exe`。宿主额度文件、规则和提交审计、本地实验、会话管理及自动 PR 需要
[Linux amd64 环境](improve.zh-CN.md)，可以在已配置的 WSL2 中使用独立的完整克隆。
如果明确要求实验而当前只有 Windows，命令会停止并说明原因。
