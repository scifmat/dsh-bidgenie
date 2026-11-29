---
name: bg-export-style
description: BidGenie 导出样式配置辅助。指导用户在 dsh/styles/{tech,keyinfo,overview}/ 下自建或修改导出样式 JSON；用户说「自定义导出样式/改导出字体/改页边距/改表格样式/新建样式」时加载。只给方法与规格，不写业务状态。
---

# bg-export-style（导出样式配置）

- 用于：用户要新建或修改导出样式（字体、字号、行距、页边距、标题编号、表格、题注），或排查「样式没生效」。
- 不做：不写项目状态、不改正文、不调用导出脚本、不修改插件自带官方样式。
- 产出：`<workspace>/dsh/styles/<类型>/<文件名>.json`（`id` 才是样式标识，文件名任意）。

## 1. 三类 docType

| docType | 目录 | 用途 |
|---|---|---|
| `tech` | `dsh/styles/tech/` | 技术方案正文导出 |
| `keyInfo` | `dsh/styles/keyinfo/` | 关键信息文档（无封面/目录/页眉页脚） |
| `overview` | `dsh/styles/overview/` | 工作概览导出 |

## 2. 操作步骤

1. 选类型（上表），读 `{{TEMPLATES}}/styles/<目录>/official-*.json` 复制到 `dsh/styles/<目录>/<自定义名>.json`。
2. 改标识：`id`（全小写字母/数字/连字符，不与 `official-tech` / `official-keyinfo` / `official-overview` 冲突）、`name`、`label`；`docType` 与目录一致；`schemaVersion` 固定 `"1.0"`；`basedOn` 可保留官方 id（仅说明，不继承）。
3. 改参数：按 §3 映射表改 `params`。
4. 校验：`GET /bidgenie/styles?kind=<类型>&workspace=<工作区>` 看 `custom` 与 `warnings`；脚本就绪后跑 `bg_style_merge.py --validate --profile "<id>"`。
5. 选用：`PUT /bidgenie/settings` 提交 `{"settings":{"styleProfiles":{"<类型>":"<id>"}}}`，或面板设置页选择并保存；面板看不到新文件时点刷新。

## 3. 参数映射表（用户想改什么 → 改哪个字段）

| 想改 | 字段 | 取值 |
|---|---|---|
| 正文字体/西文字体 | `params.fontFamily` / `params.fontLatin` | 白名单（见 §4） |
| 正文字号/行距/缩进/对齐 | `params.fontSizePt` / `lineSpacing` / `firstLineIndentChars` / `bodyAlignment` | 9–16 pt / 1.0–2.0 / 0–4 字符 / `left`·`center`·`right`·`justify` |
| 标题字体/各级字号 | `params.headingFontFamily` / `headingSizesPt.h1–h6` | 白名单 / h1 14–26，其余 12–22，逐级不增大 |
| 页边距 | `params.pageMarginMm{top,bottom,left,right}` | 10–40（mm） |
| 标题编号 | `params.headingNumbering` / `headingNumberingScheme` | 布尔 / `%1`–`%6` 占位（h1 可「第%1章」） |
| 文档大标题 | `params.title` | `fontFamily` / `fontSizePt` 12–30 / `bold` / `align` / `spaceAfterPt` / `color:"auto"` |
| 表格 | `params.table.*` | `fontSizePt` 8–14 / `headerShading` 六位十六进制 / `cellAlign`·`cellVerticalAlign` / `autoFit` / `style` / `minColumnWidthCm` 0.5–5 / `maxColumnWeight` 10–80 |
| 题注 | `params.captions.*` | `tablePrefix` / `figurePrefix`（tech、overview 用 `▼表`/`▲图`；keyInfo 用 `表`/`图`）/ `fontSizePt` 8–14 / `align` / `spaceBeforePt`·`spaceAfterPt` |
| 颜色 | `textColor` / `headingColor` / `captionColor` / `tableColor`、`title.color`、`table.color`、`captions.color` | 全部 `"auto"`（唯一例外 `headerShading`） |

完整字段与骨架：`references/style-spec.md`；最小示例：`references/example-custom-style.json`。

## 4. 硬规则

1. 颜色一律 `"auto"`，不写 `#RRGGBB` 或颜色名；表头底纹 `headerShading` 例外（六位十六进制）。
2. 字体白名单：中文 `宋体`/`黑体`/`仿宋`/`楷体`/`微软雅黑`；西文 `Times New Roman`/`Arial`/`Calibri`；不写第三方字体。
3. 单位固定：字号 pt、行距倍数、页边距 mm、缩进字符数（整数）。
4. 不配置封面/目录/水印：样式文件不写这些内容。
5. 文件放在 `dsh/styles/<类型>/`；放根目录会按旧版扁平样式给迁移 warning。
6. JSON 合法：无注释、无尾逗号、UTF-8；`schemaVersion` / `id` / `name` / `docType` 必填。

## 5. 导出自检口径

样式不改口径；导出后 `bg_export_verify.py` 对账不符时先查内容与登记，再调样式。

- 字数：`wordCount` 用审查口径（汉字逐个 + ASCII 连续词，去标题行/HTML 注释）；`docxTextWords` 仅作导出完整性参考；`summary` 的 200–400 是字符长度，不是字数。
- 表格：`tableRegistration.expected = figurePlan.table 计划表数 + 去重后的 outline.supplementTables 补充表数`；计划表重复登记会被去重并给 warning，不误报失败。
- table 不写 `BG:FIGURE`（导出跳过并给 `tableMarkers` warning，按 `▼表` 题注识别）；只有 mermaid/terminal 需要该标记。

## 6. 常见错误

| 现象 | 处理 |
|---|---|
| custom 里没有新样式 | 检查目录、`.json` 扩展名、JSON 是否可解析（看 `warnings`） |
| 提示「id 与官方样式冲突」 | 换自定义 `id` |
| 提示「docType 与目录不一致」 | 改 `docType` 或移动文件 |
| 旧版扁平样式 warning | 移到 `tech/`、`keyinfo/`、`overview/` |
| 保存 400「样式不可用」 | 先确认 `GET /bidgenie/styles?kind=...` 的 custom 列表与类型 |
| 导出后字体/颜色不对 | 用了非白名单字体或非 `"auto"` 颜色，按 §4 修 |
| 面板看不到变化 | 未刷新；重开设置页或重新调接口 |

## 7. 参考

路径相对 `pluginRoot/skills/`：

- 字段规格与三类骨架：`bg-export-style/references/style-spec.md`
- 最小示例：`bg-export-style/references/example-custom-style.json`
- 官方样式：`{{TEMPLATES}}/styles/{tech,keyinfo,overview}/official-*.json`
- 术语：`bidgenie/references/terms.md`
