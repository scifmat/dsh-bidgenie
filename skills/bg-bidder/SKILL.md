---
name: bg-bidder
description: BidGenie 投标人资料管理（F1 Agent 侧）。当需要创建/选择/补全投标人，或用户提到「投标人/公司资料/资质证书/业绩/奖惩/当前公司」，以及 F2 创建项目前需要校验当前投标人时使用。
---

# bg-bidder（F1 投标人资料）

- 进入：工作区没有投标人、没有当前投标人，或用户要新建/修改公司（自然人）资料、证书、业绩、奖惩。
- 全新工作区（还没有 `dsh/`）：先执行 `bg_workspace.py init --workspace "<ws>" --json`，再建投标人；直接 `create` 会返回 `E_NOT_FOUND`。
- 退出：当前投标人可用（`currentBidderId` 有效且 `bidder.json` 可解析），或资料已更新。
- 产出：更新后的 `bidder.json` / `certificates.json` / `performance.json` / `awards-penalties.json` / `meta.json`。

## 1. 数据位置（只读理解；写法见 §2）

```text
<workspaceRoot>/dsh/config/user-settings.json          # currentBidderId
<workspaceRoot>/dsh/registry.json                      # bidders[] 索引
<workspaceRoot>/dsh/bidders/<dirName>/
  bidder.json / certificates.json / performance.json / awards-penalties.json / profile.md / meta.json
```

## 2. 操作通道（优先级从高到低）

1. 面板：DSH 左栏「标代精灵 → 投标人」新建/编辑/设为当前/软删除；Agent 只做引导与结果说明。
2. 模型工具 `bidgenie_bidder`：`workspace` 必填，`action` = `list` / `create` / `update` / `delete` / `set-current`；写操作由 Host 调 `bg_bidder.py` 落盘。
3. 脚本直调（批量/排障）：记 `<py>` = `pythonExe`，`<ws>` = `workspaceRoot`；每条命令都加 `--json`。

```text
<py> -X utf8 "{{SCRIPTS}}/bg_bidder.py" list --workspace "<ws>"
<py> -X utf8 "{{SCRIPTS}}/bg_bidder.py" create --workspace "<ws>" --data <json-file>
<py> -X utf8 "{{SCRIPTS}}/bg_bidder.py" update --workspace "<ws>" --bidder <id> --data <json-file>
<py> -X utf8 "{{SCRIPTS}}/bg_bidder.py" set-current --workspace "<ws>" --bidder <id>
<py> -X utf8 "{{SCRIPTS}}/bg_bidder.py" delete --workspace "<ws>" --bidder <id> --confirm
<py> -X utf8 "{{SCRIPTS}}/bg_bidder.py" validate --workspace "<ws>" [--bidder <id>]
```

- `--data` 结构：`{bidder:{...}, certificates?:{items:[]}, performance?:{items:[]}, awardsPenalties?:{awards:[],penalties:[]}}`。
- `--from-json` 是 `--data` 的别名；`create` / `update` / `delete` 可加 `--dry-run` 只出计划不落盘。

## 3. 字段判定

| 项 | 判定 |
|---|---|
| `displayName` | 必填、非空 |
| `bidderType` | `legal_entity`（公司）/ `natural_person`（自然人） |
| 证书 `validTo` | 早于投标截止时间、状态 `expired` / `unknown` → 不得当有效资质引用，回避并提示用户 |
| 证书 `status` | 由脚本按 `validTo` 计算：`valid` / `expiring`（90 天内到期）/ `expired` / `unknown` |
| `writable` | `false` 的资料禁止在正文引用（用户隐私设置） |

## 4. 硬约束

1. 只用已有事实：证书名称/等级/有效期、业绩、奖惩只能取自四个数据文件的既有条目，禁止编造。
2. 敏感信息：证件号、银行账号、证书编号、联系电话不写入正文、对话摘要、日志；面板默认脱敏。
3. 当前投标人只在用户明确选择后变更；多个候选用 `ask_user_question` 让用户选，不猜、不超时。
4. 删除为软删除到 `dsh/bidders/.trash/`，必须二次确认；被项目引用时提示「已有项目保留快照」。
5. 完整度低（缺证书/业绩/简介）不阻塞项目创建，只提示可在撰写前补。

## 5. 交接

- 出口（→F2）：`user-settings.currentBidderId` 存在且对应 `bidder.json` 可解析；否则不得创建项目目录。
- 用户中途切换投标人：已建项目不变（`bidderRef` 为创建时快照），记录提示即可。

## 参考

路径相对 `pluginRoot/skills/`：

- 脚本：`{{SCRIPTS}}/bg_bidder.py`；面板：DSH 左栏「标代精灵」
- 术语：`bidgenie/references/terms.md`
