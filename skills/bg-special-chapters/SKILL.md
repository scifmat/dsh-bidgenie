---
name: bg-special-chapters
description: BidGenie 特殊章节处理（技术标中的证书/检测报告/偏离表/承诺函/样品等）。当 F5-1 识别到技术文件或技术评分要求投标人提供证明材料、参数响应表、第三方报告、承诺/声明、样品/演示时加载；用于判定特殊章节、写 handling、按模板写正文、审查只审四项、优化只改文字。
---

# bg-special-chapters（特殊章节）

- 进入：F5-1 识别到技术文件/技术评分要求提供证明材料、参数响应、第三方报告、承诺/声明、样品演示；或 F5-2 / F6 / F6.4 遇到带 `handling` 的末级章节。
- 退出：大纲末级已写 `handling`；正文按模板写完；审查四项通过；优化只改文字。
- 产出：`handling`（大纲）、正文三段（约 150–250 字）、章节结果（`figures=[]`、`tables=[]`）。

## 1. 判定矩阵

只在技术文件/技术评分里识别；商务/报价/资格要求不写成技术章节（资格要求走 F4 提示）。普通技术方案、管理措施、人员组织、进度计划、培训方案不标记。

| 招标要求特征 | materialType | handling 要点 | 审查重点 |
|---|---|---|---|
| 资质、认证、营业执照、许可证 | `certificate` | 列要求原文 + 请用户提供 | 要求准确、不代填 |
| 第三方检测/检验、3C、入网许可 | `test_report` | 要求原文 + 结论与编号待用户 | 不编造检测结论 |
| 技术参数响应表、偏离表 | `deviation_table` | 格式要求 + 逐项确认 | 不代承诺、不写偏离结果 |
| 彩页、软著、专利、原厂授权 | `product_literature` | 列材料清单 | 不写已具备 |
| 业绩合同、验收报告、用户证明 | `performance` | 列材料清单 | 不编造金额 |
| 人员证书、身份证、劳动合同、社保 | `personnel` | 列材料清单 | 不写姓名 |
| 承诺函、声明函（技术标要求时） | `commitment` | 列承诺事项 | 不代写承诺内容 |
| 样品、演示、现场考察 | `sample` | 写配合流程，不代做 | 不写已完成 |

判定顺序与正反例：`references/outline-handling.md`。

## 2. F5-1 写 `handling`

- 末级五要素齐全：`mode="user_material"`、`materialType`（上表枚举）、`requirements[]`（每条 `{text, sourceRef}`，`text` 用原文）、`userAction`（请用户补什么/确认什么）、来源（`sourceRef` 指到 `extraction/...`）。
- `criterionRefs` 仍必填：有技术评分引对应 factor；只有格式要求时引最相关技术因素。条目形如 `[{"criterionId": "CR-02", "factor": "…"}]`。
- `wordTarget` 默认 200（允许 100–300，脚本按 100 取整）；普通章节分摊剩余字数。
- 特殊章节不规划图：`figurePlan=[]`、`insertAnchors=[]`。
- 字段示例：`references/outline-handling.md`。

## 3. F5-2 写正文

- 固定三段：`### 特殊处理说明`（要求 + 来源）→ **招标要求** → **处理方式** → **请用户补充**；约 150–250 字。模板与分类型示例：`references/writing-template.md`。
- 不写「我方已具备/已提供/已通过」，不写证书编号、检测结论、业绩金额、人员姓名；不用「不响应」，写「不在方案中代填，请用户补充」。
- 章节结果照常 `status=done`、`wordCount` 实际字数、`summary` 200–400 字符；`figures=[]`、`tables=[]`；不写图/表/`BG:FIGURE`，不建资源文件。

## 4. F6 审查（只审四项）

- A 层：跳过 90%–120% 字数检查与图表检查，只要求文件存在、正文 ≥50 字符、章节 done；报告标「特殊章节（免字数检查）」。
- B/C 层：先读 `handling`，只审：① 要求摘录准确、来源对得上；② 处理方式合理（不代填、不承诺、不编造）；③ 请用户补充明确；④ 无编造或绝对化承诺。
- 不因字数少、无证明材料、无图判问题。

## 5. F6.4 优化

只改文字表达；不扩写、不补材料、不新增图、不改 `handling`。

## 6. 检查清单

- [ ] 只出现在技术文件/技术评分要求处。
- [ ] `handling` 五要素齐全，`requirements` 每条带原文与 `sourceRef`。
- [ ] `wordTarget` 200（或 100–300），`figurePlan=[]`、`insertAnchors=[]`。
- [ ] 正文三段齐全、含「请用户补充」、无编造承诺。
- [ ] 审查只审四项，不按普通章节判字数/图表。

## 7. 参考

路径相对 `pluginRoot/skills/`：

- handling 字段、判定顺序、正反例、校验错误名：`bg-special-chapters/references/outline-handling.md`
- 正文模板、分类型示例、禁用表述：`bg-special-chapters/references/writing-template.md`
- 术语：`bidgenie/references/terms.md`
