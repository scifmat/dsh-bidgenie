---
name: bidgenie
description: BidGenie（标代精灵）投标技术方案自动化总入口。当用户要写投标技术方案、分析招标文件、继续/恢复投标项目，或提到「标代精灵/技术方案/投标文件/标书」，或消息含 [BidGenie] 指令时使用；负责解析意图、定位工作区与项目、读状态机并路由到阶段技能。
---

# BidGenie 主技能

只做四件事：**定位 → 读状态 → 路由 → 交接校验**。业务产出由阶段技能与脚本完成，本技能不写业务文件。

## 1. 进入 / 退出 / 产出

- 进入：用户提到投标/标书/技术方案，消息含 `[BidGenie]`，或要「继续/恢复」投标项目。
- 退出：已路由到阶段技能并完成交接校验。
- 产出：一句「当前阶段 + 读到的状态 + 下一步」，或交接缺口清单 + 修复命令。

## 2. 意图 → 动作

合法指令 `[BidGenie] action=resume|new|export|extract`；其余按自然语言判定：

| 用户意图 | 动作 |
|---|---|
| 上传招标文件 + 开始 | F2：加载 `bg-init` |
| 继续 / 恢复 / 接着做 | 按 §4 恢复顺序定位，不重头开始 |
| 只解析 / 只提取关键信息 | F3：加载 `bg-extract`，停在 `info_extract`（`extractOnly`），不自动 T2 |
| 准备写 / 开始写 / 定字数与图表数 | F4：加载 `bg-prepare` |
| 写大纲 / 生成目录 / 规划章节 | F5-1：加载 `bg-outline` |
| 写正文 / 继续写章节 | F5-2：加载 `bg-write` |
| 审查 / 定稿判定 / 优化 | F6：加载 `bg-review`（优化转 `bg-optimize`） |
| 导出技术方案 | F7：默认 tech + overview，按 §8 |
| 导出关键信息 | F7：按需 `--mode keyinfo` |
| 两个以上阶段都说得通 | `ask_user_question` 问一次，不猜 |

## 3. 启动检查

1. `bidgenie_paths` 取 `workspace` / `pluginRoot` / `pythonExe` / `scriptsDir` / `templatesDir`；`workspace` 必须是 DSH 已注册工作区。
2. 读 `interactionMode`：已是 guided/auto → 一句确认后继续；缺失或读不到 → 问一次。
3. 找项目：未知项目先 `bg_state.py projects --workspace <ws>` 列给用户选；禁止编造路径。
4. 不等面板「开始」信号；面板不注入会话，用户没说的不代填。
5. 命令统一 `<pythonExe> -X utf8 <scriptsDir>/<脚本>.py ... --json`；`convert` / `prepare` / `status` / `render` 可加 `--brief` 折叠逐页/守卫/哈希明细。
6. Windows PowerShell 5.1：中文 JSON 先 `--json` 落临时文件再 read（不要 `ConvertFrom-Json`）；章节号参数加引号；编码细节见 `references/cli.md`。

## 4. 状态与恢复

- 唯一事实源：`bg_state.py status --project <project>` 的 `currentStage`（或 state.json）；不用聊天上下文代替。
- `status` 必须带 `--project`；仅 `projects` / `doctor` 免。
- 允许的下一步只看 `allowedNext`；不在集合里的迁移不执行。
- 「继续/恢复」按序判定，命中即停：

| 序 | 条件 | 动作 |
|---|---|---|
| 1 | `currentStage = aborted` | `bg_state.py resume`（T12） |
| 2 | `status` 正常 | 按 §5 路由 |
| 3 | `E_STATE_CORRUPT`，或阶段与产物不符 | `bg_state.py doctor --project <project>`，按 `recommendedCommands` 执行 |
| 4 | 诊断后仍不明确 | 列出 `currentStage`、缺口、建议动作，问用户一次 |

## 5. 阶段 → 技能

| currentStage | 技能 | 阶段任务与出口 |
|---|---|---|
| project_init | bg-init | 环境与项目初始化 → T1 |
| info_extract | bg-extract | 九类提取；`extractOnly` 时停在 info_extract → T2 |
| package_prepare | bg-prepare | 选包一次 + 逐包计划 + 全量 prepare → T3 |
| outline | bg-outline | 大纲 + 特殊章节 handling → 校验落盘 → T4 |
| draft | bg-write | 4–6 章一批（特殊章节按模板）→ T5 |
| review | bg-review | A/B/C 三层审查（特殊章节只审四项）→ T6 优化 / T7 定稿 |
| optimize | bg-optimize | 按章合并修复（特殊章节只改文字）→ T8 回 review |
| finalize / export | 本技能 §8 | 锁定 / 导出 / 自检 → T10 |
| aborted / 其它异常 | 本技能 §4 | 先 doctor 诊断，再路由 |

辅助技能：`bg-bidder`（投标人资料）、`bg-writing-style`（去 AI 味共享规则）、`bg-export-style`（自建导出样式）、`bg-figures`（图表规划/审图）、`bg-special-chapters`（证书/检测报告/偏离表等）。

- 多包：`writingPackages` 只在 F4 确认一次（选项每包一项、可多选、禁组合选项、禁二次问）；每包按 F4→F7 串行走完，前包 completed 后 T13 切下一包；`writingPackages` 里没有下一包时 T13 不出现，停在 `completed`。
- 选包结论必须 `bg_project.py select-packages` 落库（即使任务书/前文已给答案）；T13 后当前包 `draftLocked=false`、前包锁保留在 `locks.previousLock`，属正常。
- 合并提问：F3「回退风险确认」与 F4「选择撰写包」同源时（同一份招标文件、本轮本就要定包号），合并为一次 `ask_user_question`；结论分别用于 `bg_extract_validate --confirm-fallback --note` 与 `bg_project.py select-packages`。

## 6. 交接检查单

| 交接 | 必须满足 | 动作 |
|---|---|---|
| F1→F2 | currentBidderId 有效；`bidder.json` 可解析 | 加载 bg-init |
| F2→F3（T1） | 环境必需项通过/豁免；project/state 可解析；已登记；完整度已提示 | 迁移后 `bg_run_manifest.py --start`；加载 bg-extract |
| F3→F4（T2） | `extract_validate` 通过；分包确定；project 字段回填；`conversion-manifest` 完整；完整度已提示 | `check/transition package_prepare`；加载 bg-prepare |
| F4→F5（T3） | selected 全部 prepare/verify；逐包人员/设备/工期有答案或默认；package-meta 齐全 | 首包显式 `--package writingPackages[0]`，`check/transition outline`；加载 bg-outline |
| F5-1→F5-2（T4） | `outline_validate --strict --check-tree` 通过；配额 ≥；特殊章节 handling 完整且无图 | `check/transition draft`；加载 bg-write |
| F5-2→F6（T5） | `chapter_merge --verify-all`；leaf 全 done/skipped | `check/transition review`；加载 bg-review |
| F6→优化（T6） | openCount>0；issues 合法 | `check/transition optimize`；加载 bg-optimize |
| 优化→审查（T8） | openCount==0；blocker/major 无 open/复开（fixed 可，下一轮审查 carry-forward 写 verified）；`optimization.json` 已生成 | `check/transition review`；下一轮 bg-review |
| F6→定稿（T7） | blocker/major/minor 判据成立 | `check/transition finalize`；按 §8 执行 |
| F7 定稿（T9） | `bg_finalize --lock` 成功（manifest / draftLocked / `.locked`） | `check/transition export` |
| F7 导出（T10） | tech + overview 按序导出自检通过；run-manifest 与 cleanup 完成；keyinfo 若导出须通过 | `check/transition completed`；`run-manifest --finalize` 记录结论 |
| 多包切换（T13） | 前包 completed；下一包在 `writingPackages` 且已 prepare | 先 T13（自动切 currentPackage）→ `bg_prepare --verify` → 显式 T3；T13 前不 `set-package`；不重复问包 |

- T1 的 guard 自动 `--apply` 刷新过期 env-check，返回 `refreshed=true` 属正常，不是环境漂移。
- 交接失败：输出缺口清单 + 修复命令，停当前阶段，不写 `completedStages`。

## 7. 硬约束

1. 状态只由 `bg_state.py` 写；不改 `state.json`、不改 registry。
2. 文件里没有的信息写「未提及 / 不适用」，不编造。
3. 正文不自引来源、不写敏感信息；文风按 `bg-writing-style`。
4. 迁移前 `check --to <stage>` 必须 pass；不先迁移再补。
5. 阻塞式提问：分包、是否新建、关键字段必须问用户，不超时、不猜；选包只问一次；auto 除选包外取默认。
6. 投标人完整度只提示、不阻断：T1/T2/F4 各提示一次，auto 记 warning。
7. 面板只读：不要求用户「点面板开始撰写」。

## 8. F7 定稿与导出

1. T9：`bg_finalize.py --lock` → `bg_state.py check --to export` → `bg_state.py transition --to export`；锁后禁写，改正文走 R4 解锁。
2. 默认顺序：tech 导出 → tech verify → overview 导出（基于最新 tech 报告）→ overview verify → T10；任一 verify 失败即停，不进 T10。
3. keyinfo 只在用户明确要求时导出；未导出不设门禁，导出则 `--mode keyinfo` 自检通过。
4. 每模式只导出一次；旧版本交 `bg_finalize.py --cleanup --keep N`；F7 结束跑 `bg_outline_apply.py --cleanup` 清 `.bak` 与导出/大纲临时 `.lock`。`<json>.lock` 是 1 字节旁路锁（`_lib/jsonio.py` 设计），完成态仍存在属正常，不当残留清理。
5. run-manifest：T1 后 `--start`；每包导出后记到**同一 runId**（复用 `<runId>.start.json`，产物 `<runId>.snapshot-<ts>.json/.md`）；T10 后 `--finalize` 写 `<runId>.json/.md`；多包时中间包 T10 后不 finalize。
6. `dsh/run-manifests/_latest.json` 指向最新 run；验收报告引用 runId / rootHash 与 versionDrift / envRefreshedAfterStart / exitCode；运行中刷新 env-check 不算零漂移。
7. 多包每包独立走 F4–F7；本包 completed 后 T13 切下一包（下一包已 prepare，只 `verify` + T3）。

> 命令与 run-manifest 字段：`references/f7-export.md`。

## 9. 执行基线

| # | 规则 |
|---|---|
| 1 | 先读 `interactionMode`：已配置直接确认；未配置才问。 |
| 2 | 选包只问一次，选项按包、可多选；禁组合选项、禁二次追问。 |
| 3 | guided 逐包问人员/设备/工期，每包回答或「用默认」并写 meta；未收齐不进 T3。 |
| 4 | 正文 4–6 章一批一个子智能体；优化按章合并，一批一个。 |
| 5 | 图表配额：table/mermaid 为下限（超出不返工）；terminal 为参考值（不为凑数硬塞）。 |
| 6 | 沙箱权限失败（`sandbox_permission` / `WinError 5`）：请用户切「完全权限」后重跑一次；不重试、不装依赖、不改写临时脚本。 |
| 7 | 特殊章节不按普通方案写：证书/检测报告/偏离表写 handling + 模板，缺材料请用户补；不编造证书编号与检测结论。 |

## 10. 环境修复

用户消息含 `[BidGenie] action=repair-env` 或明确要求「修环境」时：

1. `{{SCRIPTS}}/bg_env_repair.py --plan --workspace <ws> --json`：看 `groups` 与 `candidates`（候选源顺序）。
2. 按 `auto` / `assisted` / `manual` / `pluginDefect` 四组汇报：可修项、预计下载量（MB）与写入路径、需确认项、只能手动项、需升级插件项。
3. 只问一次：「是否修复这 N 项？预计下载 XX MB，写入 <路径>，失败回滚。」
4. 用户确认后执行（`--item` 是**检查项 ID**，不是动作 ID；`--apply` 必须带 `--item` 与 `--yes`）：
   `{{SCRIPTS}}/bg_env_repair.py --apply --yes --item pdf_libraries --item word_com --workspace <ws> --json`。
5. 复验用 `{{SCRIPTS}}/bg_env_repair.py --verify --workspace <ws> --json`（`bg_env_check.py` 没有 `--verify`）；只以 env-check 结果判成功。
6. 源与预算：默认并发测速镜像（`--probe-mirrors` 可单看表格），慢源（<60KB/s）跳过；显式源优先（`--index-url` → `BIDGENIE_PIP_INDEX_URL` → `<DSH_HOME>/data/bidgenie/config.json` 的 `pipIndexUrls` → 本机 pip 配置），PyPI 官方最后；`--total-timeout` 默认 1140s，`--per-source-timeout` 默认按实测速度，`--timeout` 只是文件锁等待上限。env 变量需重启 DSH 面板才继承。
7. 汇报修复前后、剩余项、日志路径；失败看 `pip-failed` / `pip-attempt` 的 `diagnosis.kind`：`blocked`=镜像 403/401，`network`/`timeout`=链路，`version`=无可用 wheel；给出 `--probe-mirrors` 结果与配置文件路径。不提权、不装系统软件、不改项目数据。

## 11. 沟通

- 进入阶段：一句「当前阶段 + 读到什么 + 下一步」。
- 阶段完成：产出绝对路径 + 下一步 + 是否需用户确认。
- 异常：说人话 + 可执行修复 + 必要时提问；不泄露敏感值。

## 参考

- 通用 CLI、退出码、控制台编码、沙箱权限：`references/cli.md`
- F7 命令与 run-manifest：`references/f7-export.md`
- 术语定义：`references/terms.md`
- 命令占位 `{{SCRIPTS}}` 由 Host 注入为 scriptsDir 绝对路径；`scriptsDir` / `templatesDir` 的完整路径见文末「运行时路径」块。
