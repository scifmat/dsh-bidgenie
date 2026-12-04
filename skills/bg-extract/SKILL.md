---
name: bg-extract
description: BidGenie 招标文件关键信息提取（F3，人读模板版 v4）。当项目处于 info_extract 阶段，需要把已转换的招标文件按九大类模板提取为「可直接导出阅读」的提取稿（转换不可辨/矛盾照录）、回填项目字段、结构校验、按需导出关键信息时使用；用户说「提取关键信息/提取招标要求/识别评分标准/分包情况」时触发。
---

# bg-extract（F3 关键信息提取）

- 进入：`state.currentStage = info_extract`，主招标文件已转换。
- 退出：9 类提取稿校验通过并回填 `project.json`；或用户只要关键信息（`extractOnly`，停在 `info_extract`）。
- 产出：`extraction/common/01–05` + `extraction/packages/package-<N>/06–09`、`project.json` 字段、按需 keyinfo docx。

## 1. 输出形态

标准：原样贴进 Word 就能读，看不到机器字段名、证据列、编号。

- 每个文件 = `# <manifest.title>` + `## <expectedSections 人读标题>` + 人读表格/段落。
- 模板读法：每个模板读「提取指引」「提取清单」「输出示例」；输出格式只以「输出示例」为准，清单只用于字段覆盖自检。

禁止（任一出现即不合格）：frontmatter 字段表、机器表头（`字段键 / 字段值 / 字段名`）、独立「证据」列、英文机器键当展示名（`projectNo`、`budgetAmount`）、标题硬编码「一、二、」「1.」「2.1」。

正误对照与判断标准：`references/format.md` §1。

## 2. 输入与源文件

- `sources/conversion-manifest.json` 存在且主招标文件已转换；原件在 `sources/raw/`（`files[].rawCopyPath`，`--no-copy-raw` 可关闭复制）。
- 语义分类后复制为固定名（不确定问用户）：`sources/01-bidding-documents.md`（主招标文件）、`02-technical-requirements.md`、`03-procurement-list.md`、`04-evaluation-criteria.md`、`05-construction-instructions.md`、`06-proposed-plan.md`、`07-<内容描述>.md`（其他）。
- 分类后改图片层级：`](../assets/` → `](assets/`；看图用绝对路径 `<projectDir>/sources/assets/pdf-<源文件名>/pNNN-kk.<ext>`；涉及图纸/截图/证书的内容用 `read_image` 看图，不要只看文字。
- 页标与版式：正文按页带 `<!-- page: N -->`；warnings 的 `pdf_tables_rebuilt` / `pdf_tables_header_fixed` / `pdf_tables_header_blanked` / `pdf_tables_flattened` / `pdf_furniture_removed` / `pdf_images_extracted` 是已知信息，不改提取规则；`reviewHints`（docx 合并单元格展平/未提取形状、Wingdings 勾选已映射、评审表已重建为单表、PDF 表格估计可能漏识别）非空 → 汇报里列「需人工复核」项并按提示回看原文，quality 不因此改判。
- 回退页：条目带 `fallbackPageCount` / `fallbackPages` / `keyDataFromFallbackOnly` / `fallbackNote`，或 warnings 含 `key_data_from_fallback_only:<n>` / `pdf_pages_fallback:<n>`，或 `tableRecheck.mode=sampled` + `pdf_table_recheck_large_pdf:` → 按 `references/uncertainty.md` §2。
- 模板：`{{TEMPLATES}}/extraction/_template-manifest.json`（`templateVersion` 以 manifest 实际值为准，当前 3.x）+ 9 个模板；缺失即停并告知「提取模板尚未随包提供」，不伪造。
- 05 实质性应标资料是公共文件（`extraction/common/`，不按包拆文件）：多包时条目注明适用包（「两包相同」或「第1包 / 第2包」），单包 1500–4000 字；包类差异放 06–09，不为字数丢信息。

## 3. 模板与输出路径

- manifest `templates[]` 提供 `id / docClass / fileName / title / expectedSections / path`。
- 输出（文件名取 manifest `fileName`，不改名、不硬编码旧名）：

```text
<projectDir>/extraction/common/<fileName>                 # 01–05 公共类
<projectDir>/extraction/packages/package-<N>/<fileName>   # 06–09 包类，每包各生成
```

- 首行 `# ` 必须等于 manifest `title`；`##` 用 `expectedSections`（为空时按输出示例自然分节，不造章节）。

## 4. 流程

1. **分包裁决**：从主招标文件与方案建议书判定「是否分包 / 包数 / 各包名称」；不确定或矛盾 → `ask_user_question`（阻塞、不超时、不猜）；结论写入提取稿并在汇报说明。
2. **公共 5 类**：主招标文件为主、其他来源为辅，按模板输出示例产出 `01–05`。
3. **包类 4 类**：每包各自产出 `06–09`，不跨包混写。招标文件声明共用时 `bg_extract_validate` 返回 `sharedExtractionFiles`，命中后复制已有文件到其他包并注明「与 package-1 共用（同一招标原文）」，不让子智能体重读转换稿；校验器只提示不阻断。
4. **回填 `project.json`**：`bg_project.py fields --data <临时字段.json>`。
   - 白名单：`projectNo / projectName / isSubcontracted / packageCount / packagesToWrite / sourceFiles`；`sourceFiles` 条目含 `originalName` / `rawPath` / `convertedPath`，路径为项目目录相对 POSIX 路径（如 `sources/raw/x.pdf`）。
   - 报错按 `hint` 修数据重跑，成功后删临时 JSON；禁止手写 `project.json` / `state.json`。
   - `packagesToWrite`：①不传 → 按 `packageCount` 生成 `package-1..N`；②传 `[]` 或子集 → 「撰写包待 F4 确认」，脚本返回 warning / `packagesToWriteNote`，最终由 F4 `bg_project.py select-packages` 覆盖；包类 `06–09` 仍按 `packageCount` 每包生成，校验与 T2 都不看此字段。
5. **结构校验**：`bg_extract_validate.py`；维度 = 9 文件存在、首 `#` 与 manifest title 一致、`##` expectedSections 齐全、无机器表头/无 frontmatter、07 三列（评审因素/分值/评分标准）+ 合计、表格与正文非空。
   - `coverage.criteriaCount`：`criteriaCountScope=all_packages_total` 时为全包合计（`criteriaCountNote` 已写明、`criteriaByPackage` 给分包明细）；单包 `outline` 与审查按单包个数取。
   - `extractionCaveats`（写回 `project.extensions`）：按包合并展示、纯标题行已丢弃、同包相似重复项已合并（`duplicateCount` / `sources` 可见合并来源）；汇报按 `caveatsByPackage` 分片说明。
   - blocker → 保持人读格式修复后重跑，≤3 轮；仍失败 → 缺口清单 + 需用户补充项，停在 `info_extract`。
   - `fallback_review_required` → 按 `references/uncertainty.md` §3 阻塞确认，用户确认后 `--confirm-fallback --note`（≥8 字符，写清页码/字段）重跑；未确认时 T2 guard 因 `extractionFallbackReview.required=true` 失败。
6. **keyinfo 导出（用户要求时）**：`bg_export_docx.py --mode keyinfo --out <abs.docx>`；自查无封面/目录、标题由 Word 自动编号、九章齐全、表格与题注保留、公开联系信息未脱敏。
7. **语义抽检**：至少 `01`、`07` 各一节 + 1 个要求类（`05` 或 `08`），清单见 `references/format.md` §2；不合格 → 重写 → 重跑第 5、6 步。
8. **汇报**：9 类文件绝对路径、分包结论、校验结果、抽检结论、缺口/待用户补充、导出路径；做过识图核对的附「已核对页面图：第 N、M 页」。
   - `extractOnly`（用户只要解析/导出关键信息）：只登记，不自动 T2；用户明确说「继续/准备写方案」才走 T2。
   - 用户要进入准备包：先 `bg_state.py check --to package_prepare` 预检并汇报 guard。

## 5. 内容规则

1. 章节标题用输出示例的中文标题；表头人读化（`项目属性 / 属性值 / 备注`、`证书名称 / 是否必需 / 具体要求 / 备注`、`评审因素 / 分值 / 评分标准`）。
2. 来源写备注列或值后括注：`（来源：第二章 投标人须知 · 2.1）`；关键数值/时间/分值必须可回查；无页码写「章节」，禁止编造页码，不新增证据列。
3. 缺失值只用「未提及」（文件确实没有）或「不适用」（项目情形不涉及，备注写理由）；不得留空，不得写 `无 / 待定 / TBD / - / 略`。
4. 多来源或章节/前附表/附件冲突：分别摘录、标位置、列需用户确认，不裁决（`references/uncertainty.md` §4）。
5. 公开联系信息（采购单位/代理机构/联系人/公开电话/邮箱/地址/开标地点）原文保留、不脱敏。
6. 只记录事实：不写符合性判断、建议、风险、得分预测、方案语言；05/08 只写「要求什么」。
7. 07 评审标准：三列固定（评审因素 / 分值 / 评分标准）；每行一个因素；分值可解析为阿拉伯数字（`15` 或 `15分`）；保留原文 ①②③ 子项；必须含 `## 分值合计`（技术/商务/报价/总分）；技术分合计与招标文件声明满分差 ≤0.5，差额写明细并入用户补充；评审因素 <3 条提示可能缺页，不补造。
8. 包类 `06–09` 独立成文；共用内容仍分别生成并注明（内容完全相同可直接复制，见 §4.3）。

## 6. 转换不确定性（摘要）

三类必须先识图再决定记不记：① 复选框/特殊符号/合并单元格/文本框/页眉页脚批注/删除线/上下标在转换稿中不可辨；② warnings 含 `pdf_symbols_unmapped:<n>`；③ 回退文本页。

- 识图：`bg_convert.py --file "<pdf>" --pages "12,49"` → `images[].path` → `read_image` 绝对路径。
- 看得清 → 按图写值 + 标「已核对页面图（第 N 页）」；看不清 → 照录可见内容 + 标「转换不可辨/疑似丢失」+ 列需用户确认。
- 禁止猜选、禁止静默丢弃；关键字段（是否分包/包数/投标截止/评分分值/资格门槛）受影响时阻塞提问。

判定表、标注写法、回退页细则、冲突示例：`references/uncertainty.md`。

## 7. 失败处理

| 场景 | 处理 |
|---|---|
| manifest/模板缺失或不可读 | 停止并如实告知，不凭经验自造模板 |
| 主文件未转换 / 转换质量差 | 先转换或请用户换文件；质量差在汇报标「可能不完整」 |
| 分包矛盾/无法判定 | 必须问用户，不猜不默认 |
| 校验 blocker | 保持人读格式修复，≤3 轮；仍失败 → 缺口清单 + 用户补充，停 `info_extract` |
| 无法识图（模型不支持图像 / 图片打不开） | 跳过识图，照录 + 标注，并说明本轮未做识图核对 |
| 脚本缺失/超时 | 报错 + 恢复建议；不静默重试超过 2 次 |
| 沙箱权限失败（`WinError 5` / `sandbox_permission`） | 请用户切完全权限后重跑；不重装依赖、不改临时脚本绕过 |

其余（校验脚本版本、抽检不合格、回退页、矛盾）见 `references/uncertainty.md` §5 与 `references/format.md` §3。

## 8. 参考

路径相对 `pluginRoot/skills/`：

- 格式正误对照、抽检清单、常见错误：`bg-extract/references/format.md`
- 不确定性、回退页、冲突、失败细则：`bg-extract/references/uncertainty.md`
- 命令、资源与边界：`bg-extract/references/cli.md`
- 通用 CLI、退出码、沙箱权限：`bidgenie/references/cli.md`
- 术语：`bidgenie/references/terms.md`
