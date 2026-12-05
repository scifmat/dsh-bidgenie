---
name: bg-optimize
description: BidGenie 技术方案优化（F6.4/F6.5）。当项目处于 optimize 阶段，需要按 issues 分级修复章节、记录修改、关闭问题并完成 T8 回到下一轮审查时使用；优化正文、修复审查问题、补充章节内容、统一跨章口径时加载。
---

# bg-optimize（F6 优化）

- 进入：`currentStage = optimize`（T6 已迁移）；`issues.json` 合法；`draftLocked` 不为 true。
- 退出：`openCount == 0` 且 `verify` 通过 → T8 回 `review`；发现结构性问题 → 停，报告走 R1。
- 产出：修改后的章节 md / 图表源文件、每个 issue 的 `resolutionNote`、`reviews/rounds/round-<k>.optimization.json`。

## 1. 原则

- 只处理 `status ∈ {open, fixing}` 的问题；只改问题涉及的章节/资源，不顺手重写无关内容。
- 修复后只写 `fixed` + `resolutionNote`；`verified` 由下一轮审查写，不自证。
- 结构化问题（缺章、大纲或配额本身错误）不在优化内改，停走 R1。

## 2. 范围

- 只改技术正文与图表资源；不改 `outline`、不新增章节、不改配额、不改 `package-meta`。
- 图表类：加载 `bg-figures`，只改布局/拆图/精简标签/删减终端行，不新增未规划的图、不编造数据。
- 特殊章节（节点带 `handling`）：加载 `bg-special-chapters`，只改文字表达；不扩写、不补材料、不新增图、不改 `handling`。
- 文风类修改按 `bg-writing-style`；商务/报价不修改。

## 3. 分组与修复

1. 按 severity：blocker → major → minor；同章或相邻主题合并给一个优化子智能体（每批约 5–10 个 issue 或 3–5 章），不每 issue 一个。
2. 每问题：`fixing` → 修改 → `fixed` + `resolutionNote`（做了什么/涉及文件/前后字数）。
3. blocker 必修复；现有大纲内无法修复 → 停走 R1；major 补内容或换图；minor 微调。
4. 统一口径（响应时限、自设指标、模板化开头）必须记录统一前后与涉及章节，不静默、不扩范围。
5. 字数类按诊断定点修：先看 `wordCountDiagnostics.chaptersOverTarget` / `chaptersUnderTarget` 或审查逐章字数，只改超出目标最多的章节，不整包重写。
6. 不渲染 png：只改章节 md、`.mmd`、`.txt`；不运行 `bg_render.py`，不在包内或临时目录留预览 png；需要预览由主 Agent 在全部修复后统一渲染一次并清理。
7. 改完 md 必须同步 `chapter-result.wordCount`：否则 merge 的 `staleResults` 会列出「md 已改但 result 字数未回写」；先 `bg_state.py doctor` 看 stale 清单，逐章补写后合并。字数以 `bg_chapter_merge` 回写/审查口径为准，不要用临时脚本另算。
8. 中断恢复：优先 `send_message` 唤醒原优化子代理（保留已读章节/问题上下文），不可用再按 `_batch-state.json` / issues 重派。同一包相邻轮次优先复用同一子智能体；换包或主题变化大时新派。

## 4. 问题类型 → 修改动作

| 问题类型 | 动作 | 不允许 |
|---|---|---|
| `word_count_low` / `word_count_high` / `total_word_low` / `total_word_high` | 按诊断定点扩写或精简 | 整包重写、灌水凑字 |
| `coverage_gap` / `weak_response` / `missing_criterion` / `criterion_mismatch` | 补写或改写对应评审因素的段落与证据 | 新增章节、改大纲、改 `criterionIndex` |
| `figure_missing` / `figure_quality` / `figure_mismatch` / `table_missing` / `table_mismatch` | 改布局、拆图、补题注与行列、修源文件 | 新增未规划图、编造数据 |
| `caption_format` / `marker_format` / `placeholder_left` / `forbidden_content` | 改题注格式、删占位符、去禁用内容 | 改结构或字数目标 |
| `citation_missing` / `source_mismatch` | 按提取稿补数据或改口径表述 | 编造来源与页码 |
| `missing_chapter` / `extra_chapter` / `heading_depth_exceeded` / `heading_level_mismatch` | 停：报告用户走 R1 | 自行增删章节或改层级 |

## 5. 回归确认清单（T8 前逐项过）

1. 本批 issue 全部 `fixed` 且 `resolutionNote` 写明文件与前后字数。
2. 改动章 `chapter-result.wordCount` 已同步，`doctor` 的 `staleResults` 为空。
3. `bg_chapter_merge.py` 重跑后 `wordCountDiagnostics` 全包偏差在 ±10% 内。
4. 无新增图、无新增章节、未改 `outline` / `package-meta` / 配额。
5. 图表源文件齐全；渲染只在全部修复后由主 Agent 执行一次。
6. 统一口径项已写进 issue note 与 `optimization.json`。
7. `bg_review_issues.py status` 显示 `openCount == 0`，`verify` 通过。
8. 删除/改写承诺或数据的 issue：同步 `chapter-result.summary` 与 `outline.completion.summary`（含旧承诺的摘要会让下一轮复审复开），并 grep 被删关键词确认 0 命中。

## 6. T8

- `bg_review_issues.py status` 确认 `openCount == 0`、`verify` 通过 → `bg_state.py check --to review` → `transition --to review`；下一轮加载 `bg-review`。
- 发现新结构性问题 → 停止，报告用户走 R1。
- 迁移后断言 `currentStage == "review"`；不成立即 `E_STATE_CORRUPT`。

## 7. 硬约束

1. 只改问题涉及文件；不自证 verified；不改 `outline` / 配额 / `package-meta`。
2. 统一口径要留记录（issue note + 轮次快照）。
3. 锁定态禁止写正文（`E_LOCKED`）。
4. 状态只由脚本写；T8 前置 open 清零 + check 通过。
5. 文风引用 `bg-writing-style`；不承诺 `package-meta` 之外的人/设备/日期；特殊章节不扩写、不补材料、不新增图。
6. 渲染只由主 Agent 执行；子智能体不产 png、不留临时文件。

## 8. 汇报

本轮修复数/剩余 open、统一项清单、涉及文件与 `optimization.json` 路径、回归确认结果、下一动作（T8 或 R1）。

## 9. 参考

路径相对 `pluginRoot/skills/`：

- 命令、批量交付、口径统一项、异常：`bg-optimize/references/cli.md`
- 特殊章节模板：加载 `bg-special-chapters`
- 图表选型：加载 `bg-figures`
- 术语：`bidgenie/references/terms.md`
