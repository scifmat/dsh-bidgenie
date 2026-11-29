# 通用 CLI 与失败参考（按需读）

## 调用形式

```text
"<pythonExe>" -X utf8 "<scriptsDir>/<script>.py" <子命令/参数> --workspace "<workspaceRoot>" --project "<projectDir>" --json
```

- Python 取 `bidgenie_paths.pythonExe`；stdout 只解析单个 JSON；`ok:false` 原样报 `error` / `message` / `hint` / `detail`。
- 退出码：2 用法 / 3 前置 / 4 校验 / 5 权限IO / 6 超时 / 7 锁 / 8 依赖 / 9 需用户决定（`E_USER_DECISION_REQUIRED`）。

## 控制台编码

stdout 已强制 UTF-8；PowerShell 5.1 的管道与 `ConvertFrom-Json` 仍可能按 ANSI 解码出乱码（落盘 JSON 正常）。二选一：

```powershell
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
```

或用 Python 读落盘 JSON：`json.loads(Path(...).read_text(encoding="utf-8"))`。不要靠猜编码反复重试。

## PDF 页面图

转换稿里勾选框、合并单元格、数字不可辨时，把该页渲染成 PNG 再 `read_image` 核对：

```text
"<pythonExe>" -X utf8 "<scriptsDir>/bg_convert.py" --workspace "<workspaceRoot>" --project "<projectDir>" --file "<pdf 绝对路径或 sources/raw 文件名>" --pages "12,49" --dpi 110 --json
```

- 返回 `images[].path` 为项目目录相对路径，如 `sources/pages/<源文件名>/p012.png`；`read_image` 用绝对路径打开。
- `--pages` 接受 `12,49` 与 `12-15`；只渲不确定的页，不全量。
- 仅 PDF 支持；`.docx` / `.doc` 直接看转换稿。

## 常用脚本

| 阶段 | 脚本 |
|---|---|
| F2 | `bg_workspace.py init|init-project`、`bg_env_check.py --report|--apply`、`bg_bidder.py list|create|update|delete|set-current` |
| F3 | `bg_convert.py`、`bg_extract_validate.py` |
| F4 | `bg_prepare.py`（`requirements` / `--auto` / `--all-selected` / `--verify` / `--compact` / `--update-answers` / `record-override`） |
| F5 | `bg_outline_validate.py`、`bg_outline_apply.py`（`--materialize` / `--check-tree` / `--cleanup`）、`bg_chapter_merge.py`、`bg_render.py` |
| F6 | `bg_review_script.py`、`bg_review_issues.py`（`merge` / `close` / `verify` / `status`） |
| F7 | `bg_finalize.py`、`bg_export_docx.py`、`bg_export_overview.py`、`bg_export_verify.py`、`bg_style_merge.py`、`bg_run_manifest.py` |
| 状态 | `bg_state.py status|check|transition|set-package|projects|doctor` |

## 常见失败

| 场景 | 处理 |
|---|---|
| 脚本缺失 / 未就绪 | 如实告知「该功能未开放」，不伪造输出 |
| `ok:false` | 原样汇报 error/message/hint；不吞错，重试不超过 2 次 |
| guard 失败 | 输出缺口清单与修复命令，停当前阶段，不强行迁移 |
| 状态不一致 | `bg_state.py status` 核对；`E_STATE_CORRUPT` 停止，不手写 state |
| 锁定态写正文 | `E_LOCKED` → 说明需 R4 解锁 |
| 沙箱权限失败 | 见下节 |

## 沙箱权限

`workspace-write` 会话下，插件依赖目录 `%USERPROFILE%\.dsh\data\bidgenie\pylibs`（fitz / pdfplumber / PIL / pywin32）会被 DSH 沙箱拒绝读取（`WinError 5` / 拒绝访问）。按环境限制处理，不重装依赖、不逐条提权。

识别（任一命中即判）：

- `bg_env_check.py` 返回 `rootCause.code == "sandbox_permission"`、`sandboxHint` 非空，或 item 的 `detail.cause == "sandbox_permission"`；
- 脚本报 `E_IO` 且 `hint` / `detail` 含 `WinError 5` / 拒绝访问 / `PermissionError`；
- traceback 指向 `_lib/deps.py` 或 `pylibs` 路径。

处理（只做一次）：

1. `ask_user_question` 请用户把会话文件策略切到「完全权限」（`danger-full-access`），理由一句话：「插件依赖目录被沙箱拒绝读取，需要切完全权限才能转换 PDF / 导出 Word。」
   选项：`我已切换，继续（推荐）` / `不切换，逐条命令授权（会明显变慢）`。
2. 用户确认后重跑 `bg_env_check.py --apply --workspace <ws> --json`；必需项通过再继续。
3. 用户拒绝：停在当前阶段并说明受限能力（PDF 转换 / 导出不可用）；不伪造结果、不改用临时脚本绕过。

- 不要用 `--sandbox_permissions` 逐条升级授权；请用户切一次会话策略即可。
