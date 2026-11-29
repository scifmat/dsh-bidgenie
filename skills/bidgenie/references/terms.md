# 术语表（全技能共用）

> 名词统一定义。定义与脚本或 `CONTRACT.md` 冲突时，以脚本为准。本表只定义名词，不复述流程。

## 1. 阶段与迁移

| 术语 | 定义 | 不用词 |
|---|---|---|
| 阶段 stage | `state.json` 的 `currentStage`；枚举 11 个，见 §1.1 | 环节、步骤、进度 |
| 迁移 transition | 写阶段的唯一方式，编号 `T1`–`T13`；结构返工用 `R1`–`R5` | 跳转、切换、推进 |
| 守卫 guard | `bg_state.py check --to <stage>` 返回的 `pass` 与 `checks[]` | 检查、闸门 |
| 允许下一步 | `status` 返回的 `allowedNext`，当前阶段可迁入的阶段集合 | 可选动作 |
| 中止 / 恢复 | `T11` 任意活动阶段 → `aborted`；`T12` `aborted` → 原阶段 | 暂停、终止 |

### 1.1 阶段枚举

| 阶段 | 作用域 | 含义 |
|---|---|---|
| project_init | 项目 | 环境与项目初始化（F2） |
| info_extract | 项目 | 招标文件关键信息提取（F3） |
| package_prepare | 包 | 撰写前准备（F4） |
| outline | 包 | 大纲（F5-1） |
| draft | 包 | 正文（F5-2） |
| review | 包 | 审查（F6） |
| optimize | 包 | 优化（F6.4 / F6.5） |
| finalize | 包 | 定稿锁定 |
| export | 包 | 导出与自检（F7） |
| completed | 包 | 本包完成；多包时经 `T13` 切下一包 |
| aborted | 项目 / 包 | 已中止，保留现场 |

## 2. 项目与包

| 术语 | 定义 | 不用词 |
|---|---|---|
| 项目 project | `prj-` 开头的项目目录，`--project` 指向它；登记在工作区 registry | 工程、任务 |
| 工作区 workspace | DSH 已注册的工作区根，`--workspace` 指向它；含 `dsh/` | 目录、文件夹 |
| 包 package | `package-<N>`，包级阶段的作用域单位 | 标段（招标分包称「招标分包」） |
| 撰写包 writingPackages | 用户确认要写的包集合，F4 只确认一次 | 写作包、选中包 |
| 当前包 currentPackage | 正在处理的包；`T13` 切换 | 活动包 |

## 3. 技能与功能编号

| 术语 | 定义 | 不用词 |
|---|---|---|
| 阶段技能 | `bg-*` 技能，负责一个阶段的方法与动作 | 子技能、分技能 |
| 功能编号 F* | 产品功能序号：F1 投标人、F2 初始化、F3 提取、F4 准备、F5-1 大纲、F5-2 正文、F6 审查（F6.4/F6.5 优化）、F7 导出 | 步骤号 |
| 交接检查单 | 主技能 §6 的检查表，判定能否进入下一阶段 | 清单、gate |
| 用户确认 | `ask_user_question` 的一次提问与用户回答 | 询问、确认框 |

## 4. 产物与字段

| 术语 | 定义 | 不用词 |
|---|---|---|
| 转换稿 | 招标文件转出的 Markdown，登记在 `conversion-manifest.json` | 解析稿、原文稿 |
| 提取稿 | 按九类模板产出的提取结果，校验后回填 `project.json` | 抽取稿、信息稿 |
| 大纲 | `outline.json` 与章节树；「目录」专指 Word 目录 | 提纲 |
| 章节结果 chapter-result | 子智能体返回的单章产物，供 `bg_chapter_merge.py` 合并 | 章节文件 |
| 问题单 issues | `issues.json`，单一条台账；严重级 blocker/major/minor，状态 open/fixing/fixed/verified/wontfix | 缺陷单、bug 列表 |
| 写入包计划 package-meta | 每包的 `package-meta.json`：字数、人员、设备、工期、图表配额 | 计划书 |
| 运行记录 run-manifest | `dsh/run-manifests/` 下的 `runId` 记录，含 `rootHash` 与漂移结论 | 日志、流水 |
| 渲染清单 render-manifest | `render-manifest.json`，图表产物与布局指标 | 图表清单 |

## 5. 命令占位

| 占位 | 实际值 |
|---|---|
| `<pythonExe>` / `<py>` | `bidgenie_paths` 返回的 `pythonExe` |
| `<scriptsDir>` | `bidgenie_paths` 返回的 `scriptsDir` |
| `<ws>` | `workspaceRoot` |
| `<project>` | `projectDir` |
| `{{SCRIPTS}}` / `{{TEMPLATES}}` | Host 注入的 `scriptsDir` / `templatesDir` 绝对路径 |
