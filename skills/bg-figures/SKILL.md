---
name: bg-figures
description: BidGenie 图表规划与生成规则（F5-1 大纲必用，F5-2/F6/F6.4 共用）。当需要选择 mermaid 图类型、规划每章图表数量、写终端图、判断图表是否契合正文或需要修正布局时使用。
---

# bg-figures（图表规划/生成/审查）

- 用于：F5-1 规划 `figurePlan`、F5-2 按大纲写 `.mmd` / `.txt`、F6 的 C 层审图、F6.4 只改布局与内容。
- 不用于：F5-1 结构设计、大纲字段、正文文字；这些归 `bg-outline` / `bg-write`。

## 1. 规划规则（F5-1）

- `type` 只取 `table`、`mermaid`、`terminal`；`mermaid` 必须写 `subtype`（见 §2）。
- 每末级章节：`table ≤2`、`mermaid ≤2`、`terminal ≤4`。
- `table` / `mermaid` 规划数不低于 `figureQuota`（下限，多出不返工）；`terminal` 是参考值（0 = 不生成），按适合章节规划，不按章节平均分配、不为凑数硬塞。
- 政府采购技术方案评委未必熟悉终端截图：除非该章确实演示操作/命令或用户明确要求，优先不规划或少规划 terminal。
- 特殊章节不规划图。
- 每张图必有 `caption`（纯题名）与 `purpose`（这张图要证明/说明什么）；只规划「章、type/subtype、数量、题名、purpose」，不写节点文案与命令。
- 只有 `contentRequirements` 或评分因素能支撑时才规划；拿不准宁可不规划。写作阶段不重新设计图型，缺图回大纲调整。

## 2. 图型判定顺序（取第一个命中）

1. 数值占比或趋势，且有可靠来源 → `pie` / `xychart`
2. 工期、季度排期、培训/演练计划 → `gantt`（日期必须有来源，不虚构）
3. 设备/工单/告警状态流转 → `state`
4. 多角色/系统交互、接口时序、故障处置时序 → `sequence`
5. 数据表关系、数据字典 → `er`
6. 系统模块、平台分层、部署架构 → `block` / `architecture`
7. 风险分级、优先级矩阵 → `quadrant`
8. 需求/风险/知识结构拆分 → `mindmap`；里程碑、发展历程 → `timeline`
9. 其余流程、判定分支、作业步骤 → `flowchart`（默认 `TB`）

不列入：`gitGraph`、`classDiagram`、`journey`、`requirementDiagram`、`C4Context`。语法骨架：`references/mermaid-types.md`。

## 3. 生成与布局

### mermaid

- 节点 6–7 个，判定 ≤3，回边 ≤1，标签 ≤12 字，箭头文字 ≤6 字；超过 7 个节点先拆 2 张。`bg_render.py` 渲染前做静态预判，返回 `layoutPreflight` / `estimatedAspectTall` / `rewriteSuggestion`。
- `TB` 近线性链（节点 ≥7、判定 ≤1）容易超高：合并到 ≤6 节点或拆 2 张；只把方向改 `LR` 会被渲染器回退 `TB`（尺寸不变），不要只改方向。
- 节点文字 ≤10 个汉字，长标签用 `<br/>` 折行；固有宽度目标 ≤950px（A4 正文约 8pt），1000–1200px 精简、>1200px 优先拆图；不靠缩字号。
- 写 `.mmd` 到 `resources/mermaid/<anchorId>.mmd`；首行类型必须与大纲 `subtype` 一致；UTF-8 无 BOM（BOM 会误报 subtype 不匹配）；png 不嵌进 md。
- 渲染依赖 node + Chrome/Edge；`bg_render.py` 自动找 `BG_NODE` / PATH / DSH 运行时 node。`render-manifest.json` 出现 `status=fallback`（pillow-fallback）说明 node/浏览器不可用，按 env-check 修复后 `bg_render.py --force` 重渲染，不把占位图当成品。

### terminal

- 只用于真实工作中通过命令行/脚本/数据库/接口完成的场景；GUI/硬件面板/纸质验收不用。
- 一张图 1–2 条命令 + 关键输出，8–18 行；单行 ≤42 列（中文按 2 列），总行数 >22 行要删减或拆图。
- 命令、平台名、参数必须与正文一致；不出现真实密码、内外网 IP、人员信息。
- 每末级最多 4 张；同一场景多组命令可拆多张。场景与正反例：`references/terminal-scenarios.md`。

## 4. C 层审图 / 优化

- 图型是否与内容匹配（流程/时序/排期/状态/架构/数据关系）。
- 图是否放在对应正文之后，图旁有解释文字。
- 终端图是否真实、与正文对象一致，是否只是通用命令。
- 有无明显文字过小、遮挡、空泛、与正文重复。
- A 层已报的 <8pt、过宽、过细高等硬问题是否已修；C 层保留视觉兜底判断，A 层机检不替代审图。
- 优化只做「改 TB / 拆图 / 精简标签 / 删减终端行」，不编造数据、不新增未规划图。

## 5. 参考

路径相对 `pluginRoot/skills/`：

- 类型语法骨架：`bg-figures/references/mermaid-types.md`
- 终端场景与正反例：`bg-figures/references/terminal-scenarios.md`
- 字号/布局/机检口径：`bg-figures/references/layout-rules.md`
- 术语：`bidgenie/references/terms.md`
