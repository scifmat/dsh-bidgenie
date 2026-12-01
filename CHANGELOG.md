# 变更日志

本文件记录 `dsh-bidgenie` 每个对外发布版本的变更。版本号规则见开发工作区 `docs/BidGenie-版本号与发布计划-20261128.md`；历史以 git tag + 本文件为准。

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
