# F7 定稿与导出命令（按需读）

记 `<py>` = `pythonExe`，`<ws>` = `workspaceRoot`，`<project>` = `projectDir`；每条命令都加 `--json`。

## 定稿（T9）

```text
<py> -X utf8 "{{SCRIPTS}}/bg_finalize.py" --lock --package "package-<N>" --workspace "<ws>" --project "<project>"
<py> -X utf8 "{{SCRIPTS}}/bg_finalize.py" --verify --package "package-<N>" --workspace "<ws>" --project "<project>"
<py> -X utf8 "{{SCRIPTS}}/bg_state.py" check --to export --workspace "<ws>" --project "<project>"
<py> -X utf8 "{{SCRIPTS}}/bg_state.py" transition --to export --package "package-<N>" --workspace "<ws>" --project "<project>"
```

- 解锁（R4）：`bg_finalize.py --unlock --force --reason "<原因>"`；锁定后禁写正文。

## 导出与自检（顺序固定）

```text
<py> -X utf8 "{{SCRIPTS}}/bg_export_docx.py" --mode tech --package "package-<N>" --workspace "<ws>" --project "<project>"
<py> -X utf8 "{{SCRIPTS}}/bg_export_verify.py" --mode tech --package "package-<N>" --workspace "<ws>" --project "<project>" --report
<py> -X utf8 "{{SCRIPTS}}/bg_export_overview.py" --package "package-<N>" --workspace "<ws>" --project "<project>"
<py> -X utf8 "{{SCRIPTS}}/bg_export_verify.py" --mode overview --package "package-<N>" --workspace "<ws>" --project "<project>" --report
```

- overview 基于最新 tech 导出报告；任一 verify 失败即停（不导 overview、不进 T10）。
- overview 自动统计特殊章节，在「数据缺口」下生成「需用户提供的材料（特殊章节）」表；技术 docx 按大纲含短章节，不额外处理。
- keyinfo 按需：`bg_export_docx.py --mode keyinfo ...`；自检 `bg_export_verify.py --mode keyinfo [--docx <path>] --report`，缺省读导出报告里的 `docxPath` 与对应报告。
- verify 失败保留产物与报告，修复后重试一次。
- tech 导出默认插 Word TOC 域，目录后自动分页；verify 返回 `tocFieldPresent=true`、`checks.pageBreakAfterToc=true`。招标文件不要目录时用 `--mode tech --no-toc`；用户未更新域时目录页显示占位，按 F9 更新。
- 多包：某包 T10 后不 `--finalize`；每包导出后只做普通记录（不带 `--start` / `--finalize`），等 `writingPackages` 全部完成、最后一个包 T10 后再 finalize。

## run-manifest 生命周期

```text
# T1 后
<py> -X utf8 "{{SCRIPTS}}/bg_run_manifest.py" --start --workspace "<ws>" --project "<project>"
# 每包导出后（记录 docx 路径与 SHA256，写回 start 记录）
<py> -X utf8 "{{SCRIPTS}}/bg_run_manifest.py" --workspace "<ws>" --project "<project>"
# T10 后
<py> -X utf8 "{{SCRIPTS}}/bg_run_manifest.py" --finalize --workspace "<ws>" --project "<project>"
```

- `--start` 写 `<runId>.start.json`；`--finalize` 写 `dsh/run-manifests/<runId>.json` + `.md`；验收报告统一引用 start 的 `runId`。
- 中间记录复用同一 `runId`，产物写 `<runId>.snapshot-<ts>.json/.md`；无 start 记录时降级为新 `runId` 并返回 warning。大输出加 `--brief`。
- `dsh/run-manifests/_latest.json` 是实体指针（`runId` / `kind` / `updatedAt`），随 start / 记录 / finalize 原子更新；无实体的 `_latest.json.lock` 会被清理。
- `--finalize` 返回 `versionDrift` / `envSnapshotAfterStart` / `envRefreshedAfterStart` / `exitCode`；验收引用 `runId`、`rootHash` 与这些结论。
- 运行中刷新过 env-check → start 记录带 `envRefreshedAfterStart`，finalize 判 `envHash` 漂移，不算零漂移。
- start 与 finalize 的 `pluginHash` / `scriptsHash` 不同（中途升级过插件）→ `versionDrift=true`，finalize 退出码 4 属预期；验收以「start 后未升级」的运行为准。

## T10 与 cleanup

```text
<py> -X utf8 "{{SCRIPTS}}/bg_state.py" check --to completed --workspace "<ws>" --project "<project>"
<py> -X utf8 "{{SCRIPTS}}/bg_state.py" transition --to completed --package "package-<N>" --workspace "<ws>" --project "<project>"
<py> -X utf8 "{{SCRIPTS}}/bg_finalize.py" --cleanup --keep 5 --package "package-<N>" --workspace "<ws>" --project "<project>"
<py> -X utf8 "{{SCRIPTS}}/bg_outline_apply.py" --cleanup --keep 5 --package "package-<N>" --workspace "<ws>" --project "<project>"
```

- cleanup 覆盖 `export/.tmp`、旧 docx、`_frozen` 归档（保留最新 N）；outline cleanup 覆盖 `.bak` / `.lock`。
- 换样式重导不改阶段（completed 可重导），产物按时间戳，份数由 cleanup 管理。
