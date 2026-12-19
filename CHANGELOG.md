# 变更日志

本文件记录 `dsh-bidgenie` 每个对外发布版本的变更。版本号规则见开发工作区 `docs/BidGenie-版本号与发布计划-20261128.md`；历史以 git tag + 本文件为准。

## [0.1.0-alpha.15] - 2026-12-19

环境修复网络层改造：按 VM 诊断报告修复「源选择 + 固定预算」导致的确定性失败（无 VPN / 慢速 / 403 镜像）。流程/状态机/面板主流程未改。

### Fixed

- **候选源可配置且显式优先**：新增 `<DSH_HOME>/data/bidgenie/config.json` 的 `pipIndexUrls`；`--index-url` → `BIDGENIE_PIP_INDEX_URL` → `PIP_INDEX_URL` → config → 本机 pip 配置 → 测速排序的镜像 → PyPI 官方（最后）。`--plan --json` 输出 `candidates`/`configPath`/`mirrors`/`timeouts`。
- **镜像测速与 `--probe-mirrors`**：新增完整镜像表（腾讯/中科大/阿里云/华为/清华/PyPI），并发测速（Range 1MB，约 3–6s）；`<60 KB/s`/403/不可达自动源标 `skipped` 并写 `pip-skip`，不占用预算；PyPI 永远最后；显式源不跳过。
- **两段式下载 + 离线复用**：`pip download --dest <wheels> --only-binary :all: -vv`（不清理目录，支持续传/复用）→ `pip install --no-index --find-links`；默认 wheel 目录 `<DSH_HOME>/data/bidgenie/wheels`，已有完整 wheel 时优先离线安装。
- **预算按实测速度**：单源 `预计MB×1024/实测KBps×1.5+15s`，钳 [60,900] 秒；新增 `--total-timeout`（默认 1140s）、`--per-source-timeout`；`--timeout` 只保留文件锁等待语义（≤15s）。脚本 19min / 宿主 20min / 客户端 21min 逐层留 1min 余量。
- **诊断精度**：`-vv` + 合并 stdout/stderr 识别 `403 Client Error` → `blocked`（带 `statusCode` 与源 URL）；`pip-attempt` 记录 `bytesDownloaded`/`kbPerSec`/`elapsedSeconds`/`timeoutSeconds`；失败 hint 列出各源实测速度、`--probe-mirrors`、config 路径与离线目录。
- **锁竞争**：`E_BUSY` + `detail.runningJob{jobId,startedAt,elapsedSeconds}`，不再裸抛 `E_LOCK_TIMEOUT`；宿主 E_BUSY 消息带进行中 jobId。
- **文档/数据**：`env-actions.json` 增 `mirrors`/`probe`/`timeouts`；`bidgenie` 技能 §10 修正 `--apply --item <检查项ID> --yes`、`bg_env_repair.py --verify`、源优先级/配置路径/403 归类说明。

### Tests

- `bg_env_repair.py --selftest` 17 项；`tests/m4/env_repair_selftest.py` 14 项（含两段式、离线复用、锁 E_BUSY+jobId、慢源跳过、403 经 stdout 归类）；全量 35/35 测试；compileall、node --check、13 技能 1054 行。
- 真实镜像 `--probe-mirrors` 6 源测速约 6s；真实 pip 两段式（idna==3.7）成功；fake-pip 端到端验证 config 优先与自动选最快健康源。

## [0.1.0-alpha.14] - 2026-12-05

多包验证（alpha.13）后的收尾修复：包名标签兼容、共用文件识别、前包锁定状态、优化字数口径。流程开发到此收尾。

### Fixed

- **多包 `packageName` 不再静默回退默认名**：`derive_package_name` 兼容 06 的「标段名称 / 包段名称 / 采购包名称 / 包名称 / 分包名称」，支持 `- 标签：值` 与 `| 标签 | 值 |` 两种写法；匹配不到时 `packageNameBasis.source=default`、`fallback=true`，prepare 返回 `packageNameWarning`，`--all-selected` 汇总 `packageNameWarnings`，提示补 06 标签或用 `answers.packageName` 覆盖。
- **共用提取文件识别**：`bg_extract_validate` 除逐字节相同外，也识别「首部加了『与 package-1 共用』说明、正文一致」的副本，`sharedExtractionFiles` 不再为空，并标 `match=exact|shared-note`。
- **前包锁定状态可查询**：T13 后 `state.locks.draftLocked=false`、package-1 锁定信息在 `previousLock`；`bg_finalize --status --package package-1` 现在返回 `locked=true / lockedBy=previousLock / previousLockMatches=true`，不再误报未锁定。
- **优化字数口径**：`bg-optimize` 技能明确「字数以 `bg_chapter_merge` 回写/审查口径为准，不要用临时脚本另算」，避免 resolutionNote 字数与实测不一致。

### 未改（已记录为已知/设计）

- PDF 表格估算 51 vs 识别 29 属估算噪声，关键表已识别；reviewHints 已提示重点核对采购清单/评分标准。
- F4 auto 人员/设备为通用描述：属 package-meta 的“不编造”口径，写作阶段按 08/09 具体化；如需更具体由用户/Agent 用 `record-override` 覆盖。
- 多轮 run-manifest 并存属正常设计，验收固定引用 `_latest.json` 或本轮 runId。

### Tests

- 开发 35/35 测试；`bg_prepare`（06 包名标签 4 组）、`bg_extract_validate`（共用说明副本）、`bg_finalize`（previousLock）自检新增断言；`compileall`、`node --check`、13 技能 1051 行全绿。
- 发布仓库与开发源逐文件哈希一致。

## [0.1.0-alpha.13] - 2026-12-05

单包全流程验收（alpha.12）后的低风险修复：冷启动顺序、写作任务书 summary 长度、stale 误报、提取章节顺序提示。

### Fixed

- **F1 冷启动顺序**：`bg-bidder` 技能明确「全新工作区先 `bg_workspace.py init`，再建投标人」，避免直接 `create` 报 `E_NOT_FOUND`；脚本行为不变（保留错误与可执行 hint，防止工作区路径写错被静默初始化）。
- **写作任务书补 summary 硬约束**：批次任务书「交付要求」新增 `summary` 必须 200–400 字符（`len(str)` 含标点）与写完自检提示，减少 `chapter_merge` 的 `summary_length` 返工。
- **staleResults 容差**：字数差 ≤2 字且 md/result mtime 差 ≤60s 不再误报 stale；字数差 >2 且偏差 >5%，或 mtime 晚于 60s 仍报。
- **提取稿章节顺序不再报 warning**：以原文顺序为准（模板 `expectedSections` 只是常见顺序），保留 `sectionOrderMismatch` 记录；章节缺失仍由 `section_missing` blocker 把关。
- **技能运行环境与锁口径**：补 Windows PowerShell 5.1 中文 JSON「落文件再读」提示；更正 cleanup 口径——`<json>.lock` 是 1 字节旁路锁（`_lib/jsonio.py` 设计），完成态仍存在属正常。

### Tests

- 开发 35/35 测试；`bg_write_brief` / `bg_chapter_merge` / `bg_extract_validate` 自检（新增 summary 规则与 stale 容差断言）；`compileall`、`node --check`、13 技能 1051 行全绿。
- 发布仓库与开发源逐文件哈希一致。

## [0.1.0-alpha.12] - 2026-12-04

alpha.11 验收观察项修复：字数分配回归守卫 + docx 评审表重建。

### Fixed

- **A4 字数分配回归守卫**：新增固定真实分布自检（6×3.0 + 14×2.0 + 3×1.0 + 4×1.5、总字数 30000），断言同权组极差 ≤100、第一章均值不低于同权组均值、高权重组不低于低权重组。此前 alpha.11 验收时极差恰好 100，余量为 0，后续调整公式易越界，现由测试锁定。
- **docx 评审版式表重建为单表**：Word 把一张评审表拆成 3 张连续表（表头重复）、每个评分因素拆到多个物理行时，转换结果现在合并为 1 张表、每个评分因素 1 行。
  - 识别表头含 `评审项目 / 评审分项 / 分值 / 子项目 / 因素` 的版式表；其他表保持原逻辑，结构不匹配时安全回退。
  - 按句末标点、`vMerge` 起始、新评分锚点合并物理行；无锚点尾行并入上一条；售后 5.1/5.2 这类同分项子项按来源前缀合并（3+5=8）。
  - 竖排分项标签还原（“项目需/求分析/及理解” → “项目需求分析及理解”）；评审项目按价格/商务/技术分段还原，续表沿用上一段；合计行归位。
  - manifest 新增 `evalTablesMerged` / `evalRowsCoalesced`、warning `eval_table_rebuilt`，reviewHints 提示“评审项目列可能为空，请按原文核对”。
- 真实 docx 回归：3 张拆表 → 1 张、54 物理行 → 13 逻辑行、表头 1 次；价格 1 行 / 商务 4 行 / 技术 8 行，合计 100；Wingdings 映射 13 个、PUA 残留 0 不受影响。

### Tests

- 开发 35/35 测试、`bg_convert` / `bg_outline_apply` 自检（新增 `eval_table_rebuilt`、`allocate_words_a4_regression`）、`compileall`、`node --check`、13 技能 1049 行全绿。
- 发布仓库与开发源逐文件哈希一致（2 个脚本 + 1 个技能文件）。

## [0.1.0-alpha.11] - 2026-12-03

新 VM 第三轮验收（单包 docx 全链路 + 多包 PDF 前半程）问题修复：转换保真、大纲骨架质量与字数分配。

### Fixed

- **docx 勾选状态不再不可见**：Wingdings 私有区字符（`w:t` 中的 `U+F0FE`/`U+F0A8`，此前只处理 `w:sym`）映射为 ☑/□；manifest 新增 `puaSymbolsMapped`、warning `pua_symbols_mapped`，`reviewHints` 提示核对勾选；顺带修 `_cell_text` 重复调用导致的符号/合并计数翻倍。
- **init-draft 同基名父级不再重复**：`项目需求分析及理解（运行维护方案）` 与 `…（服务实施计划和服务保障方案）` 合并为一个一级章节，子项与 `criterionRefs` 并入；`rewriteHints` 改为 `mergedParentTitles` / `duplicateLeafTitleIds`。
- **末级标题去掉评分尾串**：清除「每项得 N 分 / 符合项目要求 / 未提供不得分 / 等内容」等评分描述及「需提供/包括」前缀，标题与文件名更干净。
- **字数分配按比例且同权一致**：floor 抬升产生的超额不再整段从首章扣减；改为比例水位法调 Σ，再按 `scoreWeight` 组统一取整、按整组分配尾差（同权差 ≤100，高权不低于低权）。
- **合并单元格不再重复评分句**：docx 表格改为遍历 `w:tr`/`w:tc`（python-docx `row.cells` 会把纵向合并起始格文本重复给延续格）；`reviewHints` 列出受影响的表号。
- **PDF 缺表估计进入 F3 风险**：`tables_maybe_lost_estimated` 转为 `fallbackReview` 风险 `table_loss`，需用户确认采购清单/评分标准表格完整性后再 T2；转换 reviewHints 给出“估计 N 张/已识别 M 张”。
- **资格提示去噪**：过滤「未设置/无要求/不适用」否定句；「并提供…扫描件」合并进上一条；`missingTokens` 改为资格名词短语。
- **多包 `packageName` 取 06 标段名称**（如「…项目 1 包」），单包沿用项目名；支持 `answers.packageName` / `record-override --field packageName` 覆盖（来源记 `extensions.packageNameBasis`）。
- **单包不再要求确认包**：`packageConfirmationRequired` 仅多包为 true，并补 `packageCount`。
- **流程与体验**：`bg-init` 补 T1 后 `bg_run_manifest.py --start`；字数档口径改为以 user-settings 实际值为准（5/10/15 万只是参考档）；`bg_workspace init` 已初始化时只记 `repaired`；`doctor` 在 `project_init` 不再伪造 `currentPackage`；init-draft 图表均匀铺到全部末级；05 模板补「章节必须保留、无要求写未提及」。

### Tests

- 开发 35/35 测试、22/22 脚本自检、`compileall`、`node --check`、13 技能 1049 行、env-check 8/8+7/7 全绿。
- 用 VM 报告复制的真实数据回归：场景 A 一级 8→7、末级标题无评分尾串、3.0 组字数差 ≤100、Wingdings 13 个全映射；场景 B packageName 取「…项目 1 包」、资格提示 3→1、风险含 `table_loss`。

## [0.1.0-alpha.10] - 2026-12-01

环境修复在慢速/受限网络下仍可能失败：补超时处理、源顺序与预算，修 alpha.9 暴露的问题。

### Fixed

- **pip 安装超时不再让脚本崩溃**：每次尝试单独捕获 `subprocess.TimeoutExpired`，记为 `pip-attempt(status=timeout)` 并继续尝试下一个源；外层补 `except Exception`，任何未预期异常都会写 `failed` 事件并转成可读的 `E_REPAIR_FAILED`（此前日志可能只剩一行 `start`）。
- **源顺序与去重**：读取 `pip config list` / `PIP_INDEX_URL` 得到本机实际索引；候选顺序改为 环境变量 → 阿里云 → 本机 pip 配置 → 其余备用镜像，与实际索引相同的显式源自动去重（pip 无配置时默认 pypi.org，不再与显式 pypi.org 重复尝试）。
- **单源预算按下载体积**：按 `downloadMB × 6 秒` 估算（180–600 秒封顶），不再固定 180 秒；Python 总预算 1080 秒，小于面板 20 分钟超时，避免面板先杀进程。
- **瞬时网络失败重试**：`IncompleteRead` / SSL EOF / 连接重置等网络类失败，同一源自动重试一次。
- pip 尝试加 `-v`：403 等「Could not fetch URL … skipping」会进入日志，`blocked` / `unreachable` 归类更准。
- `bg_env_check` 的 `installHint` 使用真实 pylibs/requirements 路径（不再输出 `<DSH_HOME>` 占位符）；修复对话框显示离线 wheel 目录与是否已就绪。

## [0.1.0-alpha.9] - 2026-12-01

环境修复（`pdf_libraries` / `word_com` 等依赖安装）改为「尊重本机 pip 配置 + 多源回退」，修复新 VM 上安装失败。

### Fixed

- **不再强制使用清华源**：此前 `env-actions.json` 写死 `--index-url https://pypi.tuna.tsinghua.edu.cn/simple`，会覆盖本机可用的 `pip.ini`；清华源对该网络返回 HTTP 403 时 pip 只报 `(from versions: none)`，导致修复必失败。现在第一次尝试不传 `--index-url`（沿用本机 pip 配置），失败后依次回退 pypi.org → 阿里云 → 清华（两个域名）。
- 新增 `BIDGENIE_PIP_INDEX_URL`（逗号/分号分隔多个源）供内网/代理环境指定镜像；新增离线安装：`BIDGENIE_WHEELS_DIR` 或 `<DSH_HOME>/data/bidgenie/wheels` 里有 wheel 时优先 `--no-index --find-links`。
- 每次源尝试 `--retries 1 --timeout 30` 快速失败；尝试之间清空 staging，避免残留半装文件。
- pip 失败按原因归类（`network` / `blocked` 403 / `unreachable` / `version`），日志写 `pip-attempt`（含源、诊断、stderr 尾部）与 `pip-failed` 汇总（含 Python 版本、全部尝试）；面板/技能提示改为可执行处置（检查网络/代理、指定镜像、放置离线 wheel）。
- 固定版本在个别 Python/平台上无可用 wheel 时，自动用 `packagesLoose`（同主版本区间）再试一轮。

## [0.1.0-alpha.8] - 2026-11-30

第二次真机验收（alpha.7，多包 PDF，package-1 全流程）问题修复。

### Fixed

- **多包技术方案封面标题被来源括注污染**：`_tech_package_title` 直接取 `06` 提取稿「标段名称」整行，导致封面出现「（第1包：项目名1包（来源：第 X 章…））」。现清洗来源括注、重复项目名与包号，只保留真正的标段差异名（无差异时只写第 N 包）；新增脚本自检 `tech_package_title`。
- 大纲 `contentRequirements` 必须是**字符串数组**：技能与 `rules.md` 写明类型（`{text,sourceRef}` 只用于 `handling.requirements[]`），校验报错文案同步给出该提示（此前 dict 写法只报「空字符串」，误导致返工）。
- `--materialize` 会按公式**重算并回写** `wordTarget`/`wordTargetBasis`（可与草稿不同）：文档写明后续以落盘 `outline.json` 为准。
- 批次生成器「默认 batchSize=6」与实际均分（15 章 → 5/5/5）不一致：文档写明按 `--batch-size`（默认 ≤6）均分、不产生尾批 1 章。
- 内容类问题登记口径：B 层可登记 `forbidden_content`（商务计费/报价/免费或限时承诺混入技术正文）与 `source_mismatch`，`references/cli.md` 给正反例；`bg-write` 硬约束明列不计费规则/折扣/免费承诺。
- 优化回归清单新增：删除/改写承诺时同步 `chapter-result.summary` 与 `outline.completion.summary` 并 grep 关键词 0 命中（此前第 2 轮复审才发现摘要残留，多花一轮）。
- `05` 明确为公共文件（不按包拆文件），多包时条目注明适用包；包类差异放 06–09。
- `bg-prepare` guided 口径：字数/图表配额以推导值展示请用户确认，不答用推导值；F4 选包结论必须 `bg_project.py select-packages` 落库（任务书已给也要），只改 `packagesToWrite` 不算选包。
- `bidgenie` 补明 T13 切包后当前包 `draftLocked=false`、前包锁在 `locks.previousLock` 属正常；模板版本表述改为「以 `_template-manifest.json` 实际值为准（当前 3.x）」。
- `bg_review_script` JSON 输出新增 `nextHint`：A 层通过不代表审查通过，`pendingLayers` 为空才算三层完成。

## [0.1.0-alpha.7] - 2026-11-29

技能文本整体梳理（13 个技能 1104 → 1046 行）+ 真机验收问题的脚本与文案修正。

### Changed

- 13 个技能按阶段逐轮精修：入口与路由、项目与投标人、转换与提取、准备与大纲、写作与风格、审查与优化、专项三技能。删掉解释性/决策性文字与重复说明，补齐判定表与方法论（意图→阶段、环境自检分级、F4 推导公式、评审因素映射、问题分级与证据、材料判定矩阵、图表选型判定树、导出样式映射），把易漂移的数字交给脚本作为唯一口径。
- 技能拆分与新增参考：`bg-extract` 由 268 行拆为 108 行 + `references/format.md`、`uncertainty.md`、`cli.md`；`bg-special-chapters`、`bg-figures`、`bg-export-style` 同步压缩；新增 `bidgenie/references/terms.md`（术语、阶段枚举、占位符）。

### Fixed

- 只写部分包时，F3 提取校验与 T2 的「全包」口径不再与 `packagesToWrite` 混淆：技能写明包类 06–09 按 `packageCount` 每包生成，校验与 T2 不看该字段；单包复核用 `--scope packages --package package-1`。
- C 层审查无新问题时 `verify` 误报「三层未全部执行」：技能写明该层也必须 `merge --layer graphic`（`issues: []`）。
- `bg_prepare` 的 assumptions 与实际配额冲突：auto 的「terminal 默认 0」依据只在降级真正生效（且非用户指定）时写入，用户指定值优先。
- 逐包 prepare 会把 `currentPackage` 停在最后一包：技能写明 T3 预检/迁移一律以显式 `--package "<writingPackages[0]>"` 为准。
- `writingPackages` 没有下一包时 T13 不出现：技能补明，只选当前包时停在 `completed`。
- auto 模式下用户单次要求逐步确认：按 guided 收集并写 `valueSource=user`，不改工作区 `interactionMode`。
- `bg_render` 新增 `figureIndexChanged`，`figureIndexSynced` 改为「本次同步已执行」（全 skipped 重渲染不再为 false 造成误判）。
- `bg_convert` 新增 `reviewHints`（docx 合并单元格 >50 处、未提取形状、嵌入对象），`quality` 不因此改判，避免把「文本保真 good」误读为表格结构无损。
- `review-report.md` 在 B/C 层都完成后不再残留「需由语义审查子智能体执行」占位句（替换顺序修正）。
- 大纲 `--init-draft` 骨架图表为占位建议：参数响应/承诺类分项删流程图只留对照表；mermaid 交付前按 `bg-figures` 自查参与者/节点/标签宽度。

## [0.1.0-alpha.6] - 2026-11-29

修复 VM 终验反馈的转换与清单问题。

### Fixed

- 同一文件换路径重转（例如改用 `sources/raw/` 里的副本）不再新增重复 manifest 条目：按内容 hash 归并到原条目、复用原 `convertedPath`，并清理失联的旧转出稿。
- `checkboxesPreserved` 对 PDF 私有区符号映射同样计数（现在与 `symbolsMapped` 一致，不再是 0）。
- `|ColN|` 占位表头覆盖全部场景：ColN 可能出现在表头任意列或跨合并单元格的多列，按列解析 PDF 表头与子表头替换；解析不到时留空并记 `pdf_tables_header_blanked:<n>`，不再残留 `ColN`（采购清单、评分参照表等此前漏修的表已覆盖）。

## [0.1.0-alpha.5] - 2026-11-29

转换保真与「识图兜底」：PDF 复选框不再丢、不可辨内容可以先看图核对再记录。

### Added

- `bg_convert.py --pages "12,49" [--dpi 110]`：把 PDF 指定页渲染成 `sources/pages/<源文件名>/pNNN.png`，返回 `images[].path`，供 Agent 用图片核对转换不可辨之处（仅 PDF，只渲指定页，不写 md、不改 manifest）。
- PDF 符号映射：文本层 Wingdings/Symbol 私有区字符（`U+F0FE`=☑、`U+F0A8`=□ 等）按 docx `w:sym` 同一张表映射成可见符号；warnings 新增 `pdf_symbols_mapped:<n>` / `pdf_symbols_unmapped:<n>`，manifest 记 `symbolsMapped/symbolsUnmapped`。
- `bg-extract` 技能新增识图兜底规则（§5.1）：转换不可辨先渲图看图，看得清按图写值并标「已核对页面图（第 N 页）」；看不清或图文矛盾才照录 + 标注 + 需用户确认；回退页同样先看图。无硬校验、不阻断流程。
- PDF 页面级增强（转换时自动执行）：
  - 正文按页重排并插入 `<!-- page: N -->` 页标（替代 `-----` 分隔符），方便按页核对与识图；
  - 剔除跨页重复页眉页脚与纯页码行（`pdf_furniture_removed:<n>`）；
  - `|Col1|Col2|…` 占位表按 PDF 重建（`pdf_tables_rebuilt`）、只修表头（`pdf_tables_header_fixed`）、假表格还原为段落（`pdf_tables_flattened`），重建表带 `<!-- table pN -->` 溯源标；
  - PDF 内嵌图落盘到 `sources/assets/pdf-<源文件名>/`，md 以 `![第 N 页图 k](../assets/…)` 引用（`pdf_images_extracted:<n>`，manifest `images` 计数）；小于 4KB 的碎片与跨页高频 logo/水印跳过。

### Changed

- `CONTRACT.md §10.1`、`skills/bidgenie/references/cli.md` 同步 `--pages`、符号映射与页面级增强（页标、表格重建、图片落地、manifest 统计字段）说明。

## [0.1.0-alpha.4] - 2026-11-28

README / 发布资料更新（无功能变更）。

### Changed

- 插件 README 徽章改为同一行（修复 DSH 插件详情页里徽章竖排、间距不均的问题），并保留 npm 徽章。
- 安装说明以 npm 包名 `dsh-bidgenie` 为主，GitHub 地址作为备选；说明 npm 安装才会出现「更新」提示。
- 同步刷新 npm 页面 README（alpha.3 打包后 README 才更新，本次补上）。

## [0.1.0-alpha.3] - 2026-11-28

首个 npm 发布版本（staged publish）。功能与 `0.1.0-alpha.2` 一致，仅增加发布能力。

### Changed

- 移除 `package.json` 的 `private` 限制并声明 `publishConfig.access=public`，可按 `dsh-bidgenie` 从 npm 安装/更新。
- npm 包内容：135 个文件、约 2.4 MB（运行时代码、技能、模板、assets、tools、README/CHANGELOG/LICENSE；不含 tests/pylibs）。

## [0.1.0-alpha.2] - 2026-11-28

修复 VM 流程冒烟（0.1.0-alpha.1）发现的 2 个 P0 与若干体验问题。

### Added

- 环境检查识别「依赖目录被 DSH 沙箱拒绝」（`sandbox_permission`）：给出「切完全权限」的明确处置，不再抛 traceback、不再误判为依赖缺失。
- 提取校验新增 `fallbackReview.summary`（区分转换清单新发现 / 提取稿已标注风险，含 3 行摘要）与 `sharedExtractionFiles`（多包共用文件可复用提示）。
- `--init-draft` 返回 `rewriteHints`（需改写标题/图表题注数量、与父级同名清单）。
- `--all-selected` 返回 `autoPlan`（各包人员/设备推导粒度差异）。
- run-manifest 与 `_latest.json` 增加 `runStatus`（进行中 / 已收尾）。

### Changed

- 沙箱权限处理改为技能引导：识别到 `WinError 5/拒绝访问` 时请求用户把会话切「完全权限」后重跑；不重装依赖、不逐条升级授权。
- `--init-draft` 的叶子标题与父级同名时自动补「（分项响应）」；图表 purpose 改为按图类型的具体说明。
- auto 模式按项目类型给终端图参考值：施工/货物类默认 0，软件/系统类保持默认。

### Fixed

- 特殊章节 `coverage=notApplicable` 不再被 `bg_finalize --lock` 误挡（`REVIEW_COVERAGE` 已纳入）。
- `--brief` 截断数组时补 `<key>Count`，避免 `chapters: [4 项]` 被误读成只有 4 章。

## [0.1.0-alpha.1] - 2026-11-28

首个带 tag 的内测版本（Alpha），基线为 `0.1.0-alpha.0`。包含第三轮冒烟修复与发布资料整改。

### Added

- 转换时默认把原始招标文件复制到 `sources/raw/`，并在转换清单写入 `rawCopyPath`（可用 `--no-copy-raw` 关闭）。
- `bg_state.py check` 返回下一个包 `nextScope`，切换提示更明确。
- `bg_review_issues.py verify` 失败时返回 `remediation`，直接给出可执行的修复命令。
- 审查报告新增只读「跨章数量索引」，供跨章数量核对。
- `bg_render` 预判给出 `lrAutoRevert` 与 TB 近线性链高宽比估算，避免无效的布局调整建议。
- 插件面板补充应用图标与中英文标题、描述。

### Changed

- 定稿锁定默认原因改为「定稿锁定（Agent 执行）」。
- 写作批次、多轮审查、优化支持复用同一子智能体（技能中的可选建议）。
- 发布仓库 README 重写为面向用户的能力 / 安装 / 使用 / 边界说明。

### Fixed

- 修复沙箱环境下脚本自检临时目录 `[WinError 5] 拒绝访问`：统一改用 `_lib/tempdir`。
- 修复 auto 模式下人员 / 设备角色文案的错误拼接与引号不配平。
- 修复大纲 `--init-draft` 图题按标题语义生成后仍被误判为编号的问题提示链路。
