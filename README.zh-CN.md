# hack-af 中文指南

这份私有仓库用于试验社区共同维护的白盒专家系统。贡献者可以从任一版本分支，复用他人的规则，提交改进或修复，也能单独贡献复现记录、测试和文档。代码和署名由 Git 保存，公开样例评测帮助维护者判断是否合并。

## 查看演化历史

在完整克隆中运行 `make history`，打开 `build/history/history.html`。可以按贡献者、规则编号、PR 或提交搜索。每个版本标注新增、修改和删除的规则，未评分的贡献也会保留。Markdown 和 JSON 在同一目录。

V0 原始导入提交在 12 条开发样例上均有效，均分 **0.180917**。同一镜像和评测配置下，首次全有效结果记为基线，后续全有效结果严格超过历史最佳才产生新纪录。不同配置分开统计。该规则只影响开发纪录，正式比赛计分不变。

维护者复核 PR 报告和来源后，运行 `make record REVISION=<合并后的提交号> REPORT=<comparison.json路径>`，检查并提交新增的 `records/evidence/` 文件。重建历史只读取已经提交的证据。详见[维护者指南](records/README.md)。

## 第一次接手

在可信的 Linux amd64 工作副本中使用 Git、GNU Make、Python 3.11 或更新版本。核验 V0 时，Python 的 SQLite 需要支持 `deserialize`。

```bash
make check test
git switch -c my-rule main
```

查看[规则目录](rules/catalog.json)和[算法说明](submission/RULES.md)。修改规则时，保留原编号，更新实现、说明、适用条件、来源和测试。只改文档时也可以保留一次独立提交。

```bash
make check test
git add submission rules tests
git commit -m "说明改动依据及预期影响"
make review BASE=main CANDIDATE=HEAD OUT=build/review-01
```

以上步骤无需 Docker。`make review` 只比较已提交的版本。基于他人的分支修改时，可以用已获取的上游提交号替换 `main`，在 PR 中链接上游并保留原作者。

如需核验原始提交的指纹并重建 V0 统计表，请选择一个尚不存在的目录，单独检出 `v0` 标签。

```bash
git worktree add --detach ../hack-af-v0 refs/tags/v0
make -C ../hack-af-v0 verify-v0
git worktree remove ../hack-af-v0
```

## 运行公开对比

首次构建需要本机 Docker 和联网下载构建依赖。之后预测和评分在断网容器中进行。

```bash
make setup
make compare BASE=main CANDIDATE=HEAD LIMIT=12 OUT=build/run-01
cat build/run-01/comparison.md
make package ZIP=build/my-rule.zip
```

每次指定新目录或新 ZIP 文件。对比读取 Git 对象，打包读取工作区中的 `submission/`。核对打包回执的源码指纹与报告一致。首次打包前可用 `git status --short` 检查未提交改动。

PR 默认用同一批 12 条公开开发样例对比主分支与拟合并结果，按样例 ID 配对，固定种子 42。查看分差、有效率、耗时和逐题变化。已有效的样例变为无效，或任一版本全无有效输出时，对比检查失败。分数下降由维护者结合改动目的复核。首次演练中的 0.1878 来自另一批 20 条开发留出样本，不能直接和这里的均分比较。

仅对正式冻结的里程碑另行盲评。社区 PR 不接触正式题、不自动报名、不写入 Harbor。请在对外发布前核对[授权范围](LICENSE.md)和[贡献指南](CONTRIBUTING.md)。
