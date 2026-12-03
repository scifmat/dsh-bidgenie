---
name: bg-init
description: BidGenie 项目初始化（F2）。当用户上传招标文件后要开始写技术方案、说「初始化项目/开始投标/新建投标项目」，或工作区尚未初始化需要创建 dsh/ 目录与项目元数据时使用；包含环境自检与 T1 迁移。
---

# bg-init（F2 项目初始化）

- 进入：用户上传招标文件后说「初始化 / 开始投标 / 新建项目」，或工作区还没有 `dsh/`。
- 退出：T1 迁移成功并加载 `bg-extract`。
- 产出：项目骨架（项目目录、`project.json`、`state.json`、registry 登记）+ 环境结论。

## 1. 执行顺序

1. 读 `dsh/config/user-settings.json.interactionMode`：已是 guided/auto → 一句确认后继续，不问「自动还是逐步」；缺失才问一次。
2. 环境自检：`bg_env_check.py --report --workspace <ws> --json`，按 §2 分级处置。
3. 初始化工作区：`bg_workspace.py init --workspace <ws> --json`（幂等，只补缺失，不重建）。
4. 创建项目：`bg_workspace.py init-project --workspace <ws> [--bidder <bidderId>] [--project-name "<名称>"] --json`。
   - 用户说继续已有项目：不加 `--new`；脚本复用未完成项目时返回 warning，提示用户「继续 / 换名 / 新建」。
   - 用户明确「重新跑一次 / 新建一个」：加 `--new` 强制新建，旧项目保留，可 T11 abort 或 T12 resume。
5. 一致性自检：`bg_state.py doctor --workspace <ws> --project <projectDir> --json`（只读）；不可用则标注跳过。
6. 投标人完整度：按 §3 判定并提示，guided 等用户确认，auto 记 warning；不阻断迁移。
7. T1：`bg_state.py check --to info_extract` 通过后 `bg_state.py transition --to info_extract`；包号从 T3 起才需要 `--package`。成功后立即 `bg_run_manifest.py --start --workspace <ws> --project <projectDir>`（幂等；失败记 warning 不阻断），再加载 `bg-extract`；`bg-extract` 未注册时如实停在 `info_extract`。

## 2. 环境自检分级

| 结果 | 判定 | 处置 |
|---|---|---|
| `required` 项 `failed` / `timeout` | 阻断 | 给修复命令，停 F2，不迁移 T1 |
| `required` 项 `skipped` 且带 `deferredUntil`（列在 `deferred`） | 降级 | 记录后继续；T1 guard 仍失败时回处理 |
| `optional` 项失败 | 降级 | 记录降级说明后继续 |
| 项 `waived` | 忽略 | 记录豁免理由后继续 |
| `rootCause.code = sandbox_permission` | 环境限制 | 按 `bidgenie/references/cli.md`「沙箱权限」处理；不重试、不装依赖 |

- 需要装依赖：只给命令与影响，等用户确认，不自动安装。
- 单项修复：`bg_env_check.py --apply --item <id>`。
- env-check 过期（`scriptsHash` / `checkedAt` 与当前插件不一致）由 T1 guard 自动 `--apply` 刷新，返回 `refreshed=true` 属正常。

## 3. 投标人前置

- 当前投标人 = `user-settings.json.currentBidderId`，且 `dsh/bidders/<dirName>/bidder.json` 可解析；不满足先走 `bg-bidder` 创建/选择，不创建项目目录。
- 完整度 = basic × 0.5 + certificates × 0.3 + awards × 0.2；缺证书/业绩/简介只提示，可在撰写前补。
- 必填字段、证书有效期判定见 `bg-bidder` §3。

## 4. 硬约束

1. 目录/JSON/状态/注册表只由脚本写；不手写 `project.json`、`state.json`、`registry.json`。
2. 不覆盖已有项目、不删用户数据；取消时保留半成品可重试。
3. 必要提问阻塞、不超时、不猜；只对非必需环境项降级。
4. 不向用户展示技术词与敏感值；修复建议必须可执行。

## 参考

路径相对 `pluginRoot/skills/`：

- 命令与异常：`bg-init/references/cli.md`
- 沙箱权限、退出码：`bidgenie/references/cli.md`
- 术语：`bidgenie/references/terms.md`
