---
name: bg-review
description: BidGenie 技术方案审查（F6）。当项目处于 review 阶段，需要跑脚本审查（结构/字数/图表）、子智能体语义审查（评分覆盖/图文契合）、合并问题清单并判定通过或进入优化时使用；审查正文、检查章节覆盖度、判定是否可以定稿时加载。
---

# bg-review（F6 审查）

- 进入：`currentStage = review`（T5 已迁移）；outline / chapters / resources / extraction 01/06/07/09 / `package-meta` 就绪。
- 退出：通过 → T7 定稿；不通过且 open>0 → T6 优化；达轮次上限 → 未收敛报告并停。
- 产出：`reviews/issues.json`（单一台账）、`reviews/rounds/round-<k>.issues.json`、`reviews/review-report.md`、`reviews/rounds/round-<k>.optimization.json`。

## 1. 原则

- 审查产出可计算的问题清单：以 `issues.summary` 与通过判据为准，不口头宣布通过。
- 三层顺序固定：A 脚本 → B 覆盖度语义 → C 图文语义，按短路规则；每轮重跑，不复用上轮结论。
- `issues.json` 是单一台账，不整体重写成空表；跨轮 carry-forward 保留原 `issueId`（规则见 `references/cli.md`）。
- 只审技术正文与大纲一致性；不改正文/资源（问题交优化）；商务/报价不审。

## 2. 口径（与写作/导出统一）

- 字数唯一实现 `_lib/text.py` 的 `count_body_words`（CJK 字符 + ASCII 词，剥离 HTML 注释与标题行）；审查/合并/导出/概览同口径，禁止各自实现。
- 章节字数：90%–120% pass；60%–90% 或 120%–140% major；<60% 或 >140% blocker。
- 全包字数：`expectedWordCount` ±10% pass；±10%–20% major；>±20% blocker。
- `summary` 的 200–400 是字符长度（`len(str)`，含标点），不是字数。
- 未完成章节：`completion.status` 为 pending/writing 的单列 `pendingChapters`，不按空文档或字数报问题、全包不判偏差；写作中途 `--dry-run` 看到 `pendingChapters` 是正常中间态，不等于通过。
- 题注：以「数字+量词」开头（「3 条路段…」）记 minor `caption_format`；真正编号（`表1` / `1、` / `第1章`）记 major。

## 3. 问题分级与证据

| 级别 | 典型判定 | 例 |
|---|---|---|
| blocker | 缺章/多章/空章、标题越级、字数 <60% 或 >140%、全包 >±20%、覆盖率缺口、渲染降级 | `missing_chapter`、`heading_depth_exceeded`、`figure_render_fallback` |
| major | 字数 60%–90% / 120%–140%、全包 ±10%–20%、table 出现 `BG:FIGURE`、mermaid 字号 <6.5pt 或固有宽 >2000px、覆盖 weak/missing | `marker_format`、`figure_quality`、`weak_response` |
| minor | 题注格式、mermaid 字号 <8pt、审查超时、占位符残留 | `caption_format`、`review_timeout`、`placeholder_left` |

每个问题必须带可复现证据：`type`（`ISSUE_TYPES` 枚举）、`layer`、`severity`、`chapterId` / `filePath` / `anchorId`、`evidence`（原文摘录或指标值）、`suggestion`。缺任一项不得合并；无法复现的不报。

枚举与示例：`references/cli.md` §ISSUE_TYPES。

## 4. 三层与短路

1. A 脚本：结构、完整性、标题越级、字数、图表标记与产物、题注、引用、JSON、禁用内容、手工修改；`verify` 失败返回 `remediation` 可执行命令清单。机检项与阈值见 `references/cli.md` §分层与短路。A 层 0 问题只代表机检通过，不等于审查通过；`pendingLayers` 为空才算三层完成。
2. A 有仍未关闭的 blocker → 短路 B/C；带入且已 verified 的 blocker 不短路。
3. B 覆盖度：逐章 `summary` + `criterionRefs` 判 pass/weak/missing；weak/missing 才读该章全文（引用 ≤200 字）。B 层除覆盖度外，发现商务计费/报价/免费承诺混入技术正文、数据与提取稿不符等内容类问题时，同样按 §3 登记（`forbidden_content` / `source_mismatch` 等，`merge --layer coverage`），不因「不属于四类覆盖度问题」而丢弃。
4. C 图文：先加载 `bg-figures`；脚本机检（png 尺寸/方差、`.mmd` 可解析、`.txt` 非空、manifest 布局）+ Agent 审图（图型是否选对、图文是否契合、终端是否真实、有无过小/遮挡/空泛）；无视觉能力时读源文件并标注未做视觉核验；无图表直接通过。A 层机检不替代 C 层审图。
5. 配额：table/mermaid 是下限、上不封顶；terminal 是参考值（0 = 不生成，少于参考不报问题）。
6. 特殊章节：审前读 `handling`，只审四项（要求摘录准确、处理方式合理、请用户补充明确、没有编造）；不因字数少/无材料/无图判问题；A 层 `wordCheck=skipped`。

## 5. 轮次与收敛

- 轮次由 `reviewLoop.round` / `reviewLoop.maxRounds`（默认 5）控制：T7 要求 `0 < round ≤ maxRounds`，T8 要求 `round < maxRounds`。
- 收敛判据：本轮通过（见 §6）→ T7；未通过且 open>0 → T6；`round ≥ maxRounds` 仍未通过 → 输出未收敛报告（每轮问题/修复/残留 blocker、major），停 review，不自动通过、不改判据。
- 质量回退：本轮 open 数高于上轮 → 报告标注「质量回退」，并列出上轮 verified 本轮复开的条目。
- 连续两轮同一条目复开（`recheck.result=recurred` 两次）→ 停止单点修复，报告用户按 R1 处理结构原因。
- 带入条目字段与 `recheck.result` 枚举：`references/cli.md` §轮次台账。
- 复审复用（可选）：同一包多轮复审优先 `send_message` 唤醒同一审查子智能体（保留上轮问题与判断依据）；换包或主题变化大时新派。

## 6. 合并、判定与迁移

- B/C 子智能体只交临时 JSON；`bg_review_issues.py merge --round <k> --layer coverage|graphic` 合并（脚本分配 `issueId`/去重/校验/快照）。**该层无新问题也要 `merge` 一次（`issues: []`）**，否则该层不算已执行，`verify` 报「本轮三层审查未全部执行」。
- B 层无新问题：`merge` 传 `issues: []` 不会写 `outline.reviewState.coverage`；见 `coverageHint` 后跑 `bg_review_issues.py coverage --round <k> --default pass`（默认只补 unreviewed，保留 weak/missing）。
- 复审 B/C 语义修复项：`bg_review_issues.py close --issue <RV-…> --status verified --review --note "<复检依据>"`；优化方不得自证。
- `status.summary` 是含 verified 的全量累计计数；未关闭数看 `openBySeverity` / `summary.openCount`。
- 通过判据：`blocker==0 ∧ major==0 ∧ (minor==0 ∨ 剩余 minor 全 wontfix 且 userConfirmed)`；覆盖率全 pass/notApplicable；三层本轮已执行；major 必须 verified 或 wontfix+userConfirmed（fixed 不算）。
- 通过 → `bg_review_issues.py verify` 确认 → `bg_state.py check --to finalize` → `bg_state.py transition --to finalize`（T7）。
- 不通过且 open>0 → `check --to optimize` → `transition --to optimize`（T6），加载 `bg-optimize`。

## 7. 硬约束

1. 不口头通过；通过以 `summary` + guard 为准。
2. `verified` 只能由下一轮审查写：A 层由 `bg_review_script.py` 复检自动写；B/C 由复审 `bg_review_issues.py close --status verified --review` 写。
3. issues 只由脚本写；Agent 只提交合并输入；不手工改/清空台账。
4. 审查阶段不改正文/资源。
5. 不评价商务/报价；文风判断引用 `bg-writing-style`。
6. 每轮重跑三层；语义判断允许人工抽检，不苛求机械一致。
7. 用户要求关闭 blocker → 不允许。

## 8. 汇报

轮次与三层执行（短路/未做视觉核验）、carry-forward 复检（上轮 N 项 → verified/复开/待复审）、问题统计与轮次对比（质量回退）、覆盖率摘要、图表对账、下一动作（T6/T7/未收敛）、产物绝对路径。

## 9. 参考

路径相对 `pluginRoot/skills/`：

- 命令、ISSUE_TYPES、台账与 carry-forward、异常：`bg-review/references/cli.md`
- 特殊章节四项口径：加载 `bg-special-chapters`
- 图表选型与布局：加载 `bg-figures`
- 去 AI 味规则：加载 `bg-writing-style`
- 术语：`bidgenie/references/terms.md`
