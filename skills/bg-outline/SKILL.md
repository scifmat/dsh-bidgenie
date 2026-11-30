---
name: bg-outline
description: BidGenie 技术方案大纲编写（F5-1）。当项目处于 outline 阶段，需要按技术评审因素生成大纲草稿、校验结构/覆盖率/字数/图表配额、落盘章节树并完成 T4 迁移进入正文撰写时使用；写大纲、生成目录、规划章节结构、调整章节时触发。
---

# bg-outline（F5-1 大纲）

- 进入：`currentStage = outline`，F4 已完成（`package-meta` 有字数/配额/人员设备/工期）。
- 退出：`outline_validate --strict --check-tree` 通过、`--materialize` 落盘、T4 迁移到 `draft`。
- 产出：`<packageDir>/chapters/_outline/outline.draft.json`（agent 写，唯一默认路径）→ 同目录 `outline.json` + `chapters/**` 文件树（脚本写）。

## 1. 输入与范围

- 输入：`extraction` 01/06/07/09（只读技术与评分）、`package-meta`（字数/配额/人员设备/工期）、`reviewLoop` 返工点。
- 排除：商务/报价/合同分包不写；证书/检测报告/偏离表/承诺函/样品等证明材料按特殊章节处理（加载 `bg-special-chapters`），不写成普通章节。

## 2. 评审因素 → 章节映射

| 输入 | 映射到 | 说明 |
|---|---|---|
| 07「一、评审内容」的 ①②③ | 一级章节 + 末级子项 | 每条一个 `criterionIndex[]` 项与稳定 `criterionId` |
| 07「二、评审标准」的 符合度/完整性/合理性/针对性/科学性 | 末级 `contentRequirements` 的验收点 | 不单独成章（`--init-draft` 自动跳过） |
| 06 采购清单 / 09 技术要求 | 末级章节的事实来源 | 数量/单位逐项核对，不自己算合计 |
| 招标文件明确要求的章节 | 一级章节 | `score=0`，`writingNotes` 记依据（唯一例外） |
| 证书/检测报告/偏离表/承诺函/样品 | 特殊章节末级 | `handling` + `figurePlan=[]` |
| 商务/报价/合同分包 | 不写 | 技术方案范围外 |

## 3. 每末级必含要素

| 要素 | 判定 |
|---|---|
| `criterionRefs` | ≥1；`criterionId` 来自 `criterionIndex`，`score` 非负 |
| `contentRequirements` | 字符串数组，≥1 条，逐条可验收；数量/单位与 06/09 逐项核对。不接受 `{text,sourceRef}` 对象（那是 `handling.requirements[]` 的写法） |
| `wordTarget` | 普通章节按 §5 分配；特殊章节 100–300（默认 200） |
| `figurePlan` | 特殊章节必须 `[]`；普通章节按 §5 |
| `handling` | 仅特殊章节：`mode/materialType/requirements/userAction`；普通章节不得有 |

## 4. 覆盖率口径

- `coverage = 被末级 criterionRefs 覆盖的 criterionId 数 ÷ criterionIndex 总数`，必须 100%。
- 未覆盖 → blocker `coverage_gap`（报未覆盖 id 与百分比）；不靠加无评分章节凑数。
- `criterionIndex[].coveredBy` 必须与实际引用它的末级一致。
- 无商务/报价章节；无模板化无关章节。

## 5. 硬约束

1. 标题 1–6 级；父级 ≤4、末级 ≤5；不越级。
2. 父级 = 文件夹、末级 = `.md`；文件树与 JSON 严格一致（`--check-tree`）。
3. 每个一级标题来自技术评审因素（唯一例外见 §2 第 4 行）。
4. 字数 Σ = `expectedWordCount`（±1%）：特殊章节固定 100–300，普通章节分摊剩余字数（公式见 `references/rules.md`）。
5. 图表：table/mermaid ≥ `figureQuota`（下限，多出不返工）；terminal 为参考值（0 = 不生成，>0 可少规划，不强制凑数）；`figureQuota=0` 的类型规划数必须为 0；T4 guard 与 `bg_outline_validate` 同口径。
6. 图表 `type=table/mermaid/terminal`；mermaid 必带 `subtype`（flowchart/sequence/gantt/state/er/timeline/mindmap/block/architecture/quadrant/pie/xychart）；每末级 table ≤2、mermaid ≤2、terminal ≤4；`anchorId=fig-<chapterId>-<seq2>`；`caption` 纯题名（不带 ▼/▲，不以「数字+量词」开头，避免与 `▼表` 连读成「表3」，否则 validate 报 `figure_caption_number_like`）。
7. table 只规划为 Markdown 表格（不写 `BG:FIGURE`、不建 resources/tables）；补充表登记 `outline.supplementTables`；不创建 resources/network。

## 6. 流程

1. 读输入、确认字数/配额；抽技术评审因素 → `criterionIndex[]`（稳定 `criterionId`）。
2. 可先 `bg_outline_apply.py --init-draft --preview` 看「将生成 N 个末级、M 个评审标准维度已跳过」再落盘；已有草稿用 `--force-draft` 覆盖。骨架图表是占位建议，第 6 步按内容重定（参数响应/承诺类删流程图，只留对照表）；骨架标记与 `rewriteHints` 定点改写规则见 `references/rules.md` §init-draft。
3. 拆章节树（按语义拆子项、分值拆分）；计算 `scoreWeight` / `priority` / `dependsOn` / `relatedChapters`。
4. 识别特殊章节（加载 `bg-special-chapters`）：末级写 `handling`、`wordTarget=200`、`figurePlan=[]`。
5. 字数分配：普通章节按 share → floor → 取整百分摊剩余，Σ = `expectedWordCount`；写 `wordTarget` 与 basis。
6. 图表规划（先加载 `bg-figures`）：按内容意图选 `type` / `subtype`；特殊章节不规划；terminal 只在适合章节规划，不按配额平均分布、不硬塞；登记补充表。
7. 写 `chapters/_outline/outline.draft.json`（不写 `outline.json`、不建 `chapters/**`）。
8. 校验 `bg_outline_validate.py --strict`，最多修 3 轮；通过后 `bg_outline_apply.py --materialize` → `bg_outline_apply.py --check-tree`。
9. T4：`check --to draft` → `transition --to draft`；post-check 后加载 `bg-write`。

## 7. 汇报

章节数/一级/末级、字数分配摘要、评分覆盖率、特殊章节数（材料类型/待用户补充）、图表规划（table/mermaid/terminal 各多少；terminal 参考值与实际；quota=0 类型为 0）、T4 结果、需用户确认项、产物绝对路径。

## 8. 参考

路径相对 `pluginRoot/skills/`：

- 特殊章节判定与字段：加载 `bg-special-chapters`
- 图表选型与布局：加载 `bg-figures`
- 字段、字数算法、命令、异常：`bg-outline/references/rules.md`
- 术语：`bidgenie/references/terms.md`
