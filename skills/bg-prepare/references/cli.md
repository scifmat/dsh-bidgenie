# F4 命令与异常（按需读）

记 `<py>` = `pythonExe`，`<ws>` = `workspaceRoot`，`<projectDir>` = 项目目录；每条命令都加 `--json`。

## 基础命令

```text
# 提取要求（人员/设备/工期/字数来源）
<py> -X utf8 "{{SCRIPTS}}/bg_prepare.py" requirements --workspace "<ws>" --project "<projectDir>" [--package "package-1"]
# 逐包 prepare（answers）／全部选中包 prepare
<py> -X utf8 "{{SCRIPTS}}/bg_prepare.py" --workspace "<ws>" --project "<projectDir>" [--package "package-1"] --answers "<answers.json>"
<py> -X utf8 "{{SCRIPTS}}/bg_prepare.py" --workspace "<ws>" --project "<projectDir>" --all-selected
# auto（不提问；也可由 interactionMode=auto 触发）
<py> -X utf8 "{{SCRIPTS}}/bg_prepare.py" --workspace "<ws>" --project "<projectDir>" --auto
# 校验
<py> -X utf8 "{{SCRIPTS}}/bg_prepare.py" --workspace "<ws>" --project "<projectDir>" --verify
# 旧 meta 瘦身 / 答案更正
<py> -X utf8 "{{SCRIPTS}}/bg_prepare.py" --workspace "<ws>" --project "<projectDir>" --compact
<py> -X utf8 "{{SCRIPTS}}/bg_prepare.py" --workspace "<ws>" --project "<projectDir>" --update-answers "<answers.json>"
# 单字段人工改写（留痕）
<py> -X utf8 "{{SCRIPTS}}/bg_prepare.py" record-override --field personnelPlan --value "<新值>" --note "<原因>" --workspace "<ws>" --project "<projectDir>" --package "package-1"
```

## answers JSON（guided 每包一份）

```json
{
  "expectedWordCount": 50000,
  "personnelPlan": "项目经理1名、驻场运维约8人（具体以进场安排为准）",
  "equipmentPlan": "高空作业车1台、运维检测终端2台",
  "schedulePlan": { "startDate": "", "deliveryDate": "", "servicePeriod": "1 年", "constructionPlan": "合同签订后30日内开工" },
  "figureQuota": { "table": 5, "mermaid": 5, "terminal": 5 },
  "valueSource": { "expectedWordCount": "agent-default", "personnelPlan": "user", "equipmentPlan": "user", "schedulePlan": "agent-default", "table": "user", "mermaid": "user", "terminal": "user" },
  "exportStyleProfile": "official-tech"
}
```

- 字段语义、7 项范围、字数与配额公式：见 `bg-prepare/SKILL.md` §1–§2。
- 别名：`quota` / `figure_quota` / `figures` 等价于 `figureQuota`；`tableQuota` / `mermaidQuota` / `terminalQuota` / `networkQuota` 会归并进 `figureQuota`。

## T3 前置与迁移

```text
<py> -X utf8 "{{SCRIPTS}}/bg_state.py" set-package --package "<package-N>" --workspace "<ws>" --project "<projectDir>"
<py> -X utf8 "{{SCRIPTS}}/bg_state.py" check --to outline --workspace "<ws>" --project "<projectDir>"
<py> -X utf8 "{{SCRIPTS}}/bg_state.py" transition --to outline --package "<writingPackages[0]>" --workspace "<ws>" --project "<projectDir>"
```

- T3 必须显式 `--package "<writingPackages[0]>"`；失败先 `--verify` 出缺包清单补齐。
- 多包 T13（completed → package_prepare）自动切 currentPackage：先 T13，再 `--verify`，再显式 T3；T13 前不 `set-package` 到下一包（误切时脚本按上一已完成包自动识别并提示）。
- `set-package` / `lock` 在 `state.history` 记为 `kind=event`（`action=set_package` / `lock`），不是阶段迁移；读事件用 `state_lib.history_transitions` / `history_events`（旧记录 `from==to` 也按事件兼容）。

## `--all-selected` 输出

- `results[]`：逐包结果；中间包 `readyForT3=false` 带 `pendingReason="sequence-in-progress"`、`t3State="pending-sequence"`、`t3Pending=true`；最终包 `t3State="ready"`，自身失败项为 `blocked`。
- 顶层 `readyForT3` = 最后一包结果；`sequenceInProgress=true` 表示仍有中间包顺序态，`pendingPackages` 列出这些包，`summary.note` 给判定口径。汇报以顶层为准。

## 异常

| 场景 | 处理 |
|---|---|
| 脚本未就绪 | 停止并告知；禁止手建包目录/package-meta |
| requirements 未就绪 | 从 05/06/07/08/09 摘要求片段（只取要求、标注来源）；auto 仍静默 |
| 多包/关键问题未答 | 阻塞；`pendingInput` 记录，恢复后重问 |
| 非法值 | 脚本拒绝 → 重问；`table=0` 允许但要确认 |
| 目录/meta 已存在 | 幂等复用；重建先备份 |
| 旧字段（`mustSaveMaterials` 等） | `--compact` 迁移后重跑 `--verify` |
| T3 guard 失败 | 全部 selected `--verify` 补 prepare 后重试，不强行迁移 |
| T3 post-check 失败 | `E_STATE_CORRUPT` 停止，不手写 state |
| 用户问商务问题 | 说明不在技术方案范围 |
| 磁盘不足/超时 | 终止并提示；不静默重试超过 2 次 |
