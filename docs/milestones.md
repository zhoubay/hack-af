# Hand off an integrated milestone

[中文摘要](#中文摘要) · [Contributing](../CONTRIBUTING.md) · [Development records](../records/README.md)

Use this workflow when a team has chosen an integrated version for a
contest round. Agree on the revision with the other contributors and
preserve their credits in Git. A handoff contains only the program, its
explanation, supporting tables and an identity receipt. The organizer
handles intake, scoring and review separately.

## Freeze the selected revision

After the maintainer merges the official `dev` branch into `main`, use the
release merge commit on `main` to freeze the milestone. See the
[branch policy](branch-policy.md).

For the current tip, a maintainer can select **Actions → Freeze community
milestone → Run workflow** on `main`. Download the artifact named
`hack-af-milestone-<commit>` and extract its outer archive once. Pass the
unchanged inner ZIP and its receipt to the organizer. The workflow reads
only community files and uses no contest credentials. It never sends a
submission to Harbor or to the official ranking service. A workflow artifact
can be accessible to repository readers. Use only distributable source.

Start with a trusted, full clone of the official repository. Check that
`origin` points to the official project. If working in a fork, use a
trusted checkout of the official tools and fetch the official branch
through `upstream`. Use a fresh output directory for each export.

```sh
git fetch --no-tags origin refs/heads/main:refs/remotes/origin/main
revision=$(git rev-parse --verify refs/remotes/origin/main)
git show --stat "$revision"
make milestone MAIN=origin/main REVISION="$revision" MILESTONE_OUT=build/round-one
cat build/round-one/receipt.json
```

The example selects the current main tip. For an earlier release, use the
full release commit ID from `git log --first-parent origin/main` or an
existing local tag for `REVISION`. Both annotated and lightweight tags work.
Keep the full commit ID from the receipt even if a tag was used. The team
can continue developing on another branch while the organizer evaluates
that exact version.

`MAIN` defaults to the local `main` branch. A remote-tracking name such as
`upstream/main` uses its last fetched value. The selected commit must be
on the branch's first-parent path. For a merged PR, choose its integration
commit. A PR head reached through the second parent is ineligible. The
exporter reads committed Git objects, inspects optional annotations and applies
the static submission checks without running the selected code. Local
edits are excluded.

## Verify and transfer

The new directory contains two files.

| File | Contents |
| --- | --- |
| `submission.zip` | Canonical contest ZIP containing the selected `submission/` files at its root. |
| `receipt.json` | Format 1 with `commit`, `catalog_sha256`, `submission_sha256`, `archive_sha256` and `whitebox_review` set to `pending`. |

Provide both files through the organizer's designated private intake
channel when a round opens. Retain a copy and the organizer's acceptance
receipt. Keep contact details and private results out of the repository.
No upload, registration, score or leaderboard entry occurs during export.
Harbor practice scores have no effect on this handoff.

The receipt is unsigned. Before accepting a milestone, the organizer
should independently fetch the official main branch, check the selected
commit against the round's permitted revisions and reproduce both files.
Run the trusted tool with the **full commit ID**. The following example
uses the same shell variable as above and assumes the two received files
are in `incoming/`.

```sh
python3 -IB tools/milestone.py --repo . --main origin/main \
  --revision "$revision" --out build/rebuilt
cmp incoming/receipt.json build/rebuilt/receipt.json
cmp incoming/submission.zip build/rebuilt/submission.zip
```

Stop if either file differs. The catalog digest is `null` when absent and
binds the exact index bytes when present, including stale inherited annotations.
Check the predictor and `RULES.md` in the ZIP. Two revisions can legitimately have
identical predictions and ZIP bytes while documenting different limits.
Honor the [license and third-party notices](../NOTICE.md) for any separate
distribution of material.

## 中文摘要

维护者也可以在 GitHub 的 **Actions → Freeze community milestone → Run workflow**
选择 `main`。下载 `hack-af-milestone-<提交号>`，解开外层归档一次，保留内层 ZIP 原样。
这个流程只导出社区仓库内允许分发的材料，不访问主办方凭据或正式题。

团队先选定正式参赛的发布版本。使用可信的完整克隆，获取上游最新的 `main`，
按上方命令指定完整提交号或本地标签。请使用本仓库 `dev` 合入 `main` 后的发布合并提交。
导出只读取 Git 中的文件，不会执行选手程序。输出目录必须是新目录。
规则索引可选。未附索引时 `catalog_sha256` 为 `null`。白盒审查仍需核对代码和 `RULES.md`。

把 `submission.zip` 和 `receipt.json` 通过主办方指定的私有渠道一并提交。
回执用于核对版本和内容，主办方仍要从可信上游独立重建、验收并登记。
开发榜、Harbor 练习分和导出操作均不会自动报名。团队可继续在其他分支接力开发。
