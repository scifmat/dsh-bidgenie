---
name: bg-write
description: BidGenie 技术方案正文撰写（F5-2）。当项目处于 draft 阶段，需要按 4–6 章一批派发子智能体写作、合并章节结果（chapter-result）、生成图表资源并完成 T5 迁移进入审查时使用；写正文、开始撰写章节、继续写方案、批量生成章节内容时触发。
---

# bg-write（F5-2 正文）

- 进入：`currentStage = draft`，大纲已落盘（`chapters/_outline/outline.json` + 文件树）。
- 退出：全部 leaf 为 done/skipped，`--verify-all` 通过，T5 迁移到 `review`。
- 产出：`chapters/**/*.md`、`chapters/_results/<chapterId>.chapter-result.json`、`resources/mermaid/*.mmd`、`resources/terminal/*.txt`、渲染后的 png。

## 1. 范围

- 只写技术正文；不创建 `resources/network`、`resources/tables`；商务/报价不进正文。
- 执行大纲：按章写、按批合并、按规则自检；不重新设计结构、不改 `outline.json`、不改 completion。
- 图表前加载 `bg-figures`：按大纲 `type` / `subtype` / `purpose` 写 `.mmd` / `.txt`，不重新选图型、不新增未规划的图。
- 特殊章节加载 `bg-special-chapters`：节点带 `handling` 时按「要求 + 处理方式 + 请用户补充」写 150–250 字，不写图/表、不代填材料、不承诺已具备。
- 文风加载 `bg-writing-style`，不复制其规则。

## 2. 批次（4–6 章一批）

1. 建图：节点 = leaf，边 = `dependsOn`；拓扑分层；层内按 priority → scoreWeight → seq 排序。
2. 每批 4–6 个末级章节（约 6000–9000 字），批内不跨硬依赖；一个批次交给一个子智能体，不每章一个。
3. 优先用生成器：`bg_write_brief.py --batch <k>` 输出 `chapters/_batches/batch-<k>.md/.json`（含本批章节、`criterionRefs`、`contentRequirements`、`figurePlan`、`projectFacts`、`dependencySummaries`、`maxBodyHeadingLevel`），把 md 直接交子智能体；`--all` 一次生成全部批次（默认 `--brief` 只回摘要与路径，`--full` 回完整 chapters），`--no-write` 只预览。批次按大纲 `seq` 连续切分并按 `--batch-size`（默认 ≤6）均分（15 末级 → 5/5/5，不产生尾批 1 章），生成器维护 `_batch-state.json` 台账（含实际 batchSize）。
4. 批间并发受 `maxParallelWriters` 与 DSH 并发上限限制；每批结束调 `bg_chapter_merge.py` 合并后再下一批。
5. 中断恢复：先 `bg_state.py doctor` 看 `staleResults` 与待做章节，读 `_batches/_batch-state.json` 与 pending；优先 `send_message` 唤醒原批次子代理（保留已读原文，省重读），原会话不可用再重派；`writing` 超 30 分钟无更新视为失败，重置 pending。
6. 批次复用（可选）：同一包第 1 批完成后可 `send_message` 唤醒同一写作子智能体承接第 2/3 批（保留提取稿、前批章节与文风口径）；连续复用建议 2–3 批，换包/换阶段或上下文过长时新派。不当作跨天/跨会话持久记忆。

## 3. 子智能体交付（逐章）

1. 正文：写 `filePath`；首行 = `#` × `leaf.level`，第二行逐字复制任务书 `heading.metaLine`（`<!-- BG:CHAPTER id=… level=… wordTarget=… seq=… -->`）；正文标题只允许 level+1 及以内。表格用真实 Markdown，题注在表上方 `▼表<表名>`，table 不写 `BG:FIGURE`；图/终端写 `<!-- BG:FIGURE:<anchorId> -->` + 下一行 `▲图<caption>`，不嵌图片。带 `handling` 的特殊章节按模板写，不写图/表/标记。任务书每章都带可复制的 `heading.firstLine` / `heading.metaLine`，不改层级、不省 meta。
2. 章节结果：每章写 `chapters/_results/<chapterId>.chapter-result.json`（`status` / `wordCount` / `summary` / `criterionRefs` / `figures` / `tables` / `issues`）；特殊章节 `figures=[]`、`tables=[]`；`figures[].status` 只能是 `produced` / `failed` / `skipped`（不写 `generated` / `done`）。
3. 图表源码：mermaid `.mmd`、terminal `.txt` 写到 `resources/<type>/<anchorId>.*`；**不运行 `bg_render.py`**——渲染统一由主 Agent 在整批合并后执行（避免并发写 `render-manifest.json`、避免包内 png 与临时目录残留）。需本地预览只能生成临时文件，交付前删除。mermaid 交付前按 `bg-figures` §3 自查参与者/节点/标签宽度，不把渲染预检当第一道关。特殊章节不产资源。
4. 沙箱：写入因 workspace-write 失败（EPERM）→ 停止并提示用户切 `danger-full-access` 或授权工作区后重试；不静默降级、不伪造 png。
5. 只写本批各章文件；不改 `outline.json`、不写其他批次、不删资源、不渲染 png。

## 4. 口径（字数 / 表格 / summary）

- 字数 = 审查口径：汉字逐个计数 + ASCII 连续词（`2026-11-21`、`PLC_01` 各记 1 个词），标点与空白不计，去掉 Markdown 标题行与 `<!-- … -->` 注释。`chapter-result.wordCount` 用此口径；`bg_chapter_merge.py` 按章节 md 复核并写 `outline.stats.writtenWordTotal`。
- 单章目标区间 90%–120%（低于 90% 扩写、高于 120% 精简，审查 A 层会拦）；**全包合计以 ±10% 为验收**，单章按 95%–110% 写，不要系统性顶到 118%–120%。特殊章节按模板 150–250 字，审查免字数检查，不为凑数灌水。
- 合并后先看 `wordCountDiagnostics`（`expectedTotal` / `actualTotal` / `deviationPct` / `chaptersOverTarget` / `chaptersUnderTarget` / `specialSkipped`）：全包超 ±10% 或超目标章节多时，按清单定点精简/扩写再进 T5。
- `summary` 的 200–400 是字符长度 `len(str)`（含标点），不是字数，两者不混用。
- 表格注册：`chapter-result.tables[]` 登记本章所有 Markdown 表；属于 figurePlan 的计划表必须带 `anchorId`（或 `caption` 与 figurePlan 完全一致）；合并脚本只在 `outline.supplementTables` 登记真正的补充表，不把计划表登记成 `sup-*`。计划表不写 `BG:FIGURE`，误加会被 A 层审查拦截、导出跳过并给 warning。

## 5. 数据与术语来源

- 事实、数值、名称只取 `extraction/**`（唯一事实源）与 `package-meta`（人员/设备/工期/字数/配额）；不引用外部资料、不补造数据。
- 不编造来源与页码：正文不写「见招标文件第 X 页/第 X 章」，需要引用时把要求本身写清楚。
- 术语与单位按提取稿原样；同一对象全篇同一名称，不换同义词（与 `bg-writing-style` §5 同口径）。
- 跨章节/跨图表引用一律禁止（`bg-writing-style` §6）。

## 6. 合并与 T5

- 每批结束调 `bg_chapter_merge.py`；检查各章 completion：done 继续，blocked 重试该章 ≤2 次，仍 blocked 交主 Agent。
- 章节头自动归一：合并前按 outline 重写首行 `#`×level 与第二行 BG:CHAPTER meta（只动前两行），输出 `headingFixes` / `headingFixCount`；`headingFixCount>0` 说明写作侧层级/meta 写错已自动修复，继续流程，不再用临时脚本改标题（排查可用 `--no-fix-headings` 关闭）。
- 合并重算 `outline.stats`：`writtenWordTotal` 按章节 md 复核（另记 `reportedWordTotal` 对照）、清理 `supplementTables` 里的计划表重复登记；`wordCountWarnings` 提示上报与实测偏差 >20% 的章节；`wordCountDiagnostics` 给全包偏差与逐章超/欠清单；`staleResults` 列出 md 已改但 chapter-result 未同步的章节（优化阶段重点查）。
- 全包偏差 >±10% 先按清单定点调整再进 T5，避免被审查 A 层记 major 后返工。
- 全部 leaf 为 done/skipped 且无 blocked → `bg_chapter_merge.py --verify-all` → `bg_state.py check --to review` → `transition --to review`（T5）。
- post-check 断言 `currentStage == "review"`；不成立即 `E_STATE_CORRUPT`。

## 7. 硬约束

1. 只写技术正文；商务/资格/报价/计费规则/折扣/免费或限时承诺不进正文（质保、响应时限按提取稿要求写，不自行加计费条件）。
2. 不手写 `outline.json` / completion；章节结果只经合并脚本落盘。
3. 不编造事实；不承诺 `package-meta` 之外的人/设备/日期/品牌。
4. 不自引用、不写敏感信息。
5. 层级不越级；题注表上/图下、不带编号、不以「数字+量词」开头（「3 条路段…」会读成「表3」，改「各条路段…」）；table 不写 BG:FIGURE，mermaid/terminal 才写标记。
6. 图表按大纲规划生成（mermaid 按 `subtype`；terminal 可一章多张）；table/mermaid 配额是下限，terminal 是参考值，不为凑数新增图；渲染统一由主 Agent 执行，子智能体只交源文件并清理临时预览产物；特殊章节不产图。
7. 状态只由脚本写；T5 前置 `--verify-all` + check 通过。
8. 单批 60 分钟（单章约 20 分钟）上限；超出分批/次日继续，状态可恢复。

## 8. 汇报

批次进度、完成/blocked 章节、特殊章节完成情况、字数与图表现状、T5 结果、未完成项与建议。

## 9. 参考

路径相对 `pluginRoot/skills/`：

- 特殊章节模板与禁用表述：加载 `bg-special-chapters`
- chapter-result schema、批次结构、命令、异常：`bg-write/references/schema.md`
- 去 AI 味规则：加载 `bg-writing-style`
- 术语：`bidgenie/references/terms.md`
