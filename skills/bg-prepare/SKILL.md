---
name: bg-prepare
description: BidGenie 撰写前准备（F4）。当项目处于 package_prepare 阶段，需要确认要撰写的包（只问一次）、按每个需撰写包各 7 项问题收集字数/人员设备/工期/图表配额（guided 逐包提问或 auto 静默填）、生成包目录与 package-meta、核对必存文件并完成 T3 迁移进入大纲阶段时使用；用户说「准备写方案/开始撰写/确认字数和图表数量」时触发。
---

# bg-prepare（F4 撰写前准备）

- 进入：`currentStage = package_prepare`，F3 已完成（分包结论与 `packagesToWrite` 可用）。
- 退出：全部 `writingPackages` 已 prepare/verify，T3 迁移到 `outline`。
- 产出：每包目录、`package-meta.json`（7 项答案 + `valueSource` + `exportStyleProfile`）、T3 结果。

## 1. 范围与口径

- 只关注技术范围与技术评分；商务问题（合同分包/中小企业/报价）不提问、不写入 `package-meta`。
- `package-meta.json` 只存包级配置（7 项答案 + `valueSource` + 样式 + 时间戳），不复制提取内容。
- 7 项 = 字数、人员、设备、工期、表格、示意图（Mermaid）、终端图参考值；导出样式不是提问项：`styleProfiles.tech` → 兼容 `styleProfile` → `official-tech`，写入 `exportStyleProfile`。
- 工期语义分开：`schedulePlan.servicePeriod` = 合同履行期限/服务期；`schedulePlan.constructionPlan` = 施工/供货/交付工期；`startDate` / `deliveryDate` = 具体日期（`YYYY-MM-DD`，不编造）。auto 只在期限明确时填对应字段，映射来源记在 `autoFill.autoBasis.schedulePlan`；写作任务书不得把 `constructionPlan` 当服务期。
- `qualificationGaps` / `qualificationGapsInfo` = 资格/证书要求提示（商务部分，供用户核对），`blocking=false`：按 02/08/09 资格硬项比对投标人资料，按「第N包 / 第1—3包 / 第4、5包」过滤当前包，跳过「不适用于本包 / 本包未要求」及否定句（未设置/无要求/不适用）；补充片段合并进上一条，`missingTokens` 为资格名词短语；不阻断 F4/T3，不据此判定技术方案、不要求补材料。

## 2. 推导公式（包级）

| 项 | 公式 / 默认 | 记录 |
|---|---|---|
| 字数下限 | 从提取稿匹配「不少于 X 万字」「X 字（≥10000）」等，取最大值 `required` | — |
| `expectedWordCount` | `required` 存在 → `max(required, defaultWordCountTier)`（来源 `extracted`）；不存在 → `defaultWordCountTier`（来源 `settings`）；用户指定 → `user` | `valueSource.expectedWordCount` |
| 字数档 | `defaultWordCountTier` 以 user-settings 实际值为准（缺省 50000，工作区可能设 30000）；50000/100000/150000 只是面板参考档，非枚举限制；提问卡显示实际字数 | — |
| 非档位字数 | `knownTier=false`、`custom=true`：汇报必须提示「自定义字数档，请确认篇幅预期」，不静默改写 | `extensions.assumptions` |
| 图表配额 | 默认 `table 5 / mermaid 5 / terminal 5`，`network` 固定 0（联网配图已移除） | `figureQuota` |
| 图表口径 | table/mermaid 是下限、上不封顶；terminal 是参考值（0 = 不生成，少规划不报错） | — |
| terminal 自动降 0 | 施工/货物类项目（未识别到软件/系统/平台需求）→ 0，原因写 `autoFill.autoBasis.terminal`；仅 auto 且用户未指定时生效，用户指定值优先、不写「默认 0」依据 | `assumptions` |

- 项目级口径（`project.json` 的 `isSubcontracted` / `packageCount` / `packagesToWrite`）由 F3 写入；F4 只读，不改。
- 包级口径以 `package-meta.json` 为唯一来源；跨包不复制人员/设备/数量，避免串包。
- `packageName`：多包时优先取 06「标段名称/包段名称/采购包名称/包名称」（冒号或表格写法均可，extracted），单包沿用项目名；匹配不到时 `packageNameBasis.source=default` 且返回 `packageNameWarning`，需在 06 补标签或用 `answers.packageName` 覆盖。可用 `answers.packageName` 或 `record-override --field packageName` 覆盖（来源记 `extensions.packageNameBasis`）。

## 3. 偏好与选包（只问一次）

1. 读 `interactionMode`：已是 guided/auto → 一句确认后继续，不问「自动还是逐步」；缺失才问一次。
2. 单包：`writingPackages=["package-1"]`，不提问（脚本 `packageConfirmationRequired=false`）。
3. 多包：只问「本项目分 {N} 包，您需要撰写哪些包的技术方案？」；选项每包一项（第1包/第2包…，可多选）；不支持多选就让用户输入「2、4」；禁止组合选项与二次询问。结论必须用 `bg_project.py select-packages --packages <…>` 落库（写 `writingPackages` / `packageSelection`）；即使答案已由任务书或前文给出也要落库，只改 `packagesToWrite` 不算选包。T3/T13 以 `writingPackages` 为准。

## 4. guided 逐包提问

- 按包展示该包人员/设备/工期要求，请用户回答或明确「用默认」；答案/默认写入该包 `personnelPlan` / `equipmentPlan` / `schedulePlan`（含 `servicePeriod` / `constructionPlan`）+ `valueSource`。字数与图表配额属于 7 项：以推导值展示并请用户确认，用户不答则用推导值（不改 `valueSource` 的用户来源）。
- 人员/设备用单文本输入框，原样记录：不脱敏、不裁剪、不结构化、不编造。
- 每包 7 项收齐后展示该包摘要（字数/人员/设备/工期/三类图/未用默认项/留空项），确认后再执行该包 prepare；不合并多包摘要。
- 任一包人员/设备/工期缺失且无默认记录 → 不得 T3，停 `package_prepare` 补齐。

## 5. auto 模式

- 只有「需撰写包确认」阻塞（仍只问一次）；其余 7 项不提问，`bg_prepare.py --auto` 静默填（`autoValue` / `autoBasis`）。
- 用户在本次任务明确要求逐步确认（如验收/演示）→ 按 §4 逐包提问并写 `valueSource=user`，不改工作区 `interactionMode`。
- 人员描述：岗位表逐行镜像数量；「合计」行不作岗位，但以「，合计N人」追加为总量口径（招标文件声明多少就镜像多少）。
- 汇报列出静默默认项与 `autoFill` 来源。

## 6. 执行顺序（多包）

1. 对全部 `writingPackages` 执行 `bg_prepare.py --all-selected`（或循环 `--package`），再逐包 `--verify`。
   - `--all-selected` 中间包顺序态（`pendingReason` / `t3State` / `t3Pending`）与顶层 `sequenceInProgress` 判定见 `references/cli.md`；批量只在首包切换一次 currentPackage（`summary.historyNote`），中间包不写 set-package 事件。
   - `autoPlan.granularityMismatch=true`：各包推导粒度不同（原文差异，不是遗漏）；用户要求统一时用 `record-override` 覆盖个别包，不跨包复制数量。
   - `--verify` 与 prepare 同契约：`{ok, packageId, verified, readyForT3, packageTree, t3Check}`；单包 `packageId` 为 `package-<N>`。
2. 全部通过且 guided 有答案或默认后，对 `writingPackages[0]` 显式 `transition --to outline --package "<writingPackages[0]>"`；循环 `--package` 会把 currentPackage 停在最后一包（正常），T3 预检/迁移一律以显式包号为准。
3. T13 会自动把 currentPackage 切到下一包：顺序固定「`transition --to package_prepare`（T13）→ `--verify` → 显式 T3」；T13 前不 `set-package`。误先切包时新版 T13 按上一已完成包自动识别并在 guard 提示。
4. T3 失败：全部 selected `--verify` 出缺包清单，补齐 prepare 后重试，不强行迁移。
5. post-check 断言 `currentStage == "outline"` 且 `currentScope == "<writingPackages[0]>"`；不成立即 `E_STATE_CORRUPT`。

## 7. 校验与汇报

- 必存清单：`project.json`、`state.json`、`package-meta.json`（7 项含逐包人员/设备/工期）、包目录 `resources/{mermaid,terminal}` 与 `export/`；不要求 network / tables。
- 汇报：要写的包、当前包字数/配额/日期（`servicePeriod` / `constructionPlan` 分开写）、人员/设备（用户原话或 auto 合规描述）、`valueSource`、非档位字数提示、T3 结果、资格证书提示（商务部分，info 不阻断）。
- 下一步加载 `bg-outline`。

## 8. 硬约束

1. 不编造；无法推导留空或写模糊表述，`servicePeriod` / `constructionPlan` 不互相顶替。
2. 状态与元数据只由脚本写；不手写 `package-meta` 与包目录。`set-package` / `lock` 在 history 记为 `kind=event`，不是阶段迁移。
3. 字数/配额/人员/设备/日期以 `package-meta` 为唯一口径，后续阶段不另立口径。
4. 技术范围与评分点之外不提问；商务问题说明不在技术方案范围。
5. 包确认只问一次；guided 逐包必问人员/设备/工期；auto 除包确认外静默默认。

## 9. 参考

路径相对 `pluginRoot/skills/`：

- 命令、answers 示例、异常：`bg-prepare/references/cli.md`
- 术语：`bidgenie/references/terms.md`
