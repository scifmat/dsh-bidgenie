# F3 命令与资源（按需读）

记 `<py>` = `pythonExe`，`<ws>` = `workspaceRoot`，`<projectDir>` = 项目目录；每条命令都加 `--json`。

## 命令

```text
# 转换（批量 / 指定文件）
<py> -X utf8 "{{SCRIPTS}}/bg_convert.py" --workspace "<ws>" --project "<projectDir>" --files "<abs1,abs2>"
# 指定页渲图（识图兜底）
<py> -X utf8 "{{SCRIPTS}}/bg_convert.py" --workspace "<ws>" --project "<projectDir>" --file "<pdf 绝对路径或 sources/raw 文件名>" --pages "12,49"
# 回填 project.json
<py> -X utf8 "{{SCRIPTS}}/bg_project.py" fields --workspace "<ws>" --project "<projectDir>" --data "<fields.json>"
# 结构校验
<py> -X utf8 "{{SCRIPTS}}/bg_extract_validate.py" --workspace "<ws>" --project "<projectDir>"
<py> -X utf8 "{{SCRIPTS}}/bg_extract_validate.py" --workspace "<ws>" --project "<projectDir>" --confirm-fallback --note "<用户确认结论>"
# 关键信息导出
<py> -X utf8 "{{SCRIPTS}}/bg_export_docx.py" --workspace "<ws>" --project "<projectDir>" --mode keyinfo --out "<abs.docx>"
# 状态
<py> -X utf8 "{{SCRIPTS}}/bg_state.py" status --workspace "<ws>" --project "<projectDir>"
<py> -X utf8 "{{SCRIPTS}}/bg_state.py" check --to package_prepare --workspace "<ws>" --project "<projectDir>"
```

- Python 用 `bidgenie_paths.pythonExe`，脚本用绝对 `scriptsDir`；stdout 只解析单个 JSON；`ok:false` 原样汇报 `error` / `message` / `hint`。
- 退出码与沙箱权限：`bidgenie/references/cli.md`。
- 脚本未随包提供 → 如实告知，不伪造输出。

## 资源与边界

- 模板：`{{TEMPLATES}}/extraction/`（`_template-manifest.json` + 9 个模板；输出格式只认「输出示例」）。
- 脚本：`{{SCRIPTS}}/`（bg_convert / bg_project / bg_extract_validate / bg_export_docx / bg_state）。
- 输入：`<projectDir>/sources/`（`raw/` 原件、`assets/` 内嵌图、`pages/` 页面图、`conversion-manifest.json`）。
- 输出：`<projectDir>/extraction/`、`<projectDir>/exports/`。
- 分类命名与 manifest 规则详见插件根 `CONTRACT.md §10.1`（随包发布）。
- `<projectDir>/extraction/**` 是业务/技术要求的唯一事实源：F4/F5 直接读取，不在 package-meta 复制内容或生成材料清单。
