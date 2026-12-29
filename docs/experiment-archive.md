# Share and reuse an experimental commit

[中文说明](#中文说明) · [Harbor trials](trials.md) · [Development records](../records/README.md)

Each experiment preserves the **exact Git commit**, including unsuccessful work, without merging
into `dev`. One commit can have several measurements. An archived score is a contributor's report.
Promotion requires a fresh full comparison against current `dev` and review.

Use a trusted full clone with the latest official `dev` fetched. Keep `GH_TOKEN` or `GITHUB_TOKEN`
on the host. Reading requires access to the upstream repository. Writing requires access to the
chosen destination. Keep credentials out of the Harbor task, logs, patches and agent reports.

## Choose a starting point

An open PR may be useful before it has an experiment tag. Use
[`--reference-pr N@HEAD`](collaboration.md#inspect-without-applying) to read
it on top of current dev. These references appear separately in the local
review and automated PR. They never become v1 archive parents without an
independent archived measurement. See [reviewed links](collaboration.md#review-credit)
for preserving how an input was used.

```sh
bin/hack-af experiments list
bin/hack-af experiments fetch "$ID"
git diff --no-ext-diff --no-textconv "$BASE" "$SHA" -- submission/
bin/hack-af improve --from-commit "$ID" --prepare-only --out build/explore
```

Use the returned `base_commit` for `BASE`, `candidate_commit` for `SHA` and `id` for `ID`.
The full 40-character commit SHA selects code. If several records share the SHA, the
lexicographically first ID is returned. Use the 64-character ID to select **one measurement**
reproducibly. Fetch checks the tag, digest, scope and parent, then stores the tag under
`refs/hack-af/experiments/<id>`. It leaves your branch, working files and index alone.

Repeat `--from-commit` to combine selected changes. Use `--reference-commit` for code to inspect
without applying its changes. Up to eight distinct input commits can be selected. The host
projects these sources into the offline task. Treat the code and accompanying text as untrusted.
Inspect conflicting changes explicitly before proceeding. The comparison baseline remains `dev`.
The offline `/opt/research/selection.json` pairs each input with its source ID, base
and reported measurement in selection order. It excludes contributor-supplied free text.

## Preview a contribution

Start with a single experimental commit whose only Git parent lies on the official `dev`
first-parent history. A complete rewrite in `submission/`, optional `rules/catalog.json` and new
standalone `tests/test_*.py` are supported. Move unrelated work out of that commit. For a failed
run with no recoverable code, use the [research handoff](attempts.md) instead.

```sh
SHA=$(git rev-parse HEAD)
bin/hack-af experiments publish --commit "$SHA" --author "$LOGIN" --via-fork \
  --comparison build/comparison-quick/comparison.json --show-patch
```

Use `--parent "$EARLIER_SHA"` for an archived input, repeating it for each source. Put the
starting commit first and also pass `--start-commit "$EARLIER_SHA"` if it supplied the starting
code. For a measured regression, keep the actual comparison. With no comparison, the code is
recorded as unmeasured. To explain an unscored failure, replace `--comparison FILE` with
`--failed --summary "The evaluation timed out before the comparison finished."`
An unchanged control can also be archived with a check, a score or a documented failure.

For a completed Harbor host review, point directly to the directory containing
`candidate.bundle`, `review.json` and `comparison/comparison.json`. This also works for a
historical trial independently rechecked with `import-trial --archive-base "$BASE"`.

```sh
bin/hack-af experiments publish --review "$REVIEW_DIR" --author "$LOGIN" \
  --via-fork --summary "The contact change reduced the score on the quick panel." --show-patch
```

Inspect the identities, email addresses, commit message, complete diff and proposed record.
The scanner catches some common secrets. It cannot establish permission or guarantee privacy.
Only if authorized, repeat the same command with `--confirm "$ID"` using the preview's
`confirm` value. Changing the contents or consent changes the digest. Decline by stopping at
preview. The preview reads remote references but publishes nothing.

## Fork handoff and direct publication

`--via-fork` uses your existing direct GitHub fork with matching visibility. Confirmation
authorizes both the tag in your fork and its subsequent import into the official archive.
Provide the owner with your login and exact ID. The owner must have read access to that fork.
Nothing is posted to an Issue or sent to the owner automatically.

```sh
bin/hack-af experiments import "$ID" --author "$LOGIN" --show-patch
# After verifying the author, permission, code and public summary
bin/hack-af experiments import "$ID" --author "$LOGIN" --confirm "$ID"
```

The owner checks the fork, author, consent, base, inputs and exact tag again before creating
the same tag upstream. A Git tag is an unsigned claim. Check the contributor's actual
authorization independently, especially if multiple accounts can write to the fork.
An authorized direct publisher can omit `--via-fork` in both preview and confirmation to
create the official tag directly. Neither path creates a PR, changes `dev` or awards credit.

## Storage and trust

The annotated tags `exp/<candidate SHA>/<record ID>` form the index. The ID is the SHA-256
of the canonical JSON metadata. Each tag points to its exact candidate. The record binds the
comparison base, starting point, selected parents and measurements, contributor, optional
short summary, source, patch digest and consent. Measured records retain signed score change,
validity, paired counts, runtimes, environment and a comparison hash. Raw Harbor reports,
credentials, session logs and trial identifiers are excluded. Keep the original comparison
separately for per-case analysis. The deterministic tag timestamp is not an experiment date.

The client never force-pushes. Concurrent repeats of identical content converge on one tag.
Protect `refs/tags/exp/**` on GitHub against updates and deletions, and restrict creation to
trusted publishers. Without remote protection, a writer can still remove tags outside this
tool. An ID lets a recipient detect substituted content. It does not guarantee availability
or authenticate scientific results. Verify code in isolation before reuse.

## 中文说明

一次实验对应一个可取回的 Git 提交。同一提交可以有多次测量，负结果和失败原因也能保留。
浏览时用 `experiments list`，用 `experiments fetch ID` 验证并取回。40 位 SHA 指定代码，
64 位 ID 指定某次记录。复现实验时优先使用 ID。可以用多个 `--from-commit` 组合候选，
也可以用 `--reference-commit` 只读参考。正式对照仍采用官方 `dev`。

投稿前先用上面的 `publish` 命令预览。普通提交用 `--commit`，Harbor 独立复测结果用
`--review`。只在审阅完整改动、作者姓名、邮箱、提交说明、来源和摘要后，才用
`--confirm` 确认对应的摘要值。没有官方标签写入权限时，`--via-fork` 会将标签写入本人
已有的直接 fork，并授权项目所有者将同一标签导入上游。作者须另行提供账号和 ID。
所有者用 `import` 预览并复核后再确认。归档不会发 PR、合并分支或授予正式成绩。
凭据仅放在可信宿主机。未公开的日志、私人信息和无权分享的材料均不应写入提交。
