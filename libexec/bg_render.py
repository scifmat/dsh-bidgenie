#!/usr/bin/env python3
"""BidGenie F5-2 图表资源渲染（PRD F5.1.6 / F5.2.3–F5.2.5、决策 9.8/9.9）。

- 读取 `<packageDir>/chapters/_outline/outline.json` 的 figurePlan 与章节 md 插入标记
  （`<!-- BG:FIGURE:<anchorId> -->`）；**table 类型按 bg-write 硬规则不写 BG:FIGURE
  （用 `▼表` 题注定位），因此不做缺失标记检查**（P1-4；误加的标记由导出自检
  `tableMarkers` 记 warning / A 层审查约束，渲染侧不再提示“补标记”）；
- mermaid：源码 `<anchorId>.mmd`（缺失时从章节 md 的 ```mermaid 代码块提取）→ Node 脚本
  `libexec/node/render_mermaid.js`（系统 Chrome/Edge headless + 内置 `assets/mermaid/mermaid.min.js`）
  → `<anchorId>.png`；浏览器/库失败时降级 Pillow 简化占位图（warning，不中断正文）；
- terminal：文本 `<anchorId>.txt`（缺失时从 ```text/bash/console 代码块提取）→ Pillow 终端窗口 PNG；
- network：quota=0 时全部跳过（`networkDisabled`），保留接口；>0 时仅校验既有 `<anchorId>.png` + `sources.json`，缺素材记 warning；
- 资源命名 `<anchorId>.png/.mmd/.txt`；正文 md 只保留插入标记（本脚本不改 md、不内嵌 base64）；
- 幂等：`resources/render-manifest.json` 记录 source/png hash，已存在且 hash 一致跳过（`--force` 重渲染）；
- 临时目录：每次 node/浏览器渲染使用私有 TEMP 根目录，结束后整体删除（含浏览器自身
  的 `scoped_dir*`/`HeadlessChrome*` 兄弟目录），避免在系统 TEMP 或会话 TEMP
  （如 `<workspace>/dsh/tmp`）留下残留；浏览器子进程仍占用导致删不掉时记
  `render_temp_residue` warning 与 `tempResidue` 字段（跨进程无法强杀，系统会自行清理）；
- `--anchor` 单图重渲染、`--selftest` 离线自检。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tempfile
import unicodedata
from pathlib import Path
from typing import Any, Mapping, Sequence

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from _lib import errors, jsonio, paths, runtime as runtime_env, schema, state as state_lib, tempdir
import bg_outline_validate as outline_validate

SCHEMA_VERSION = "1.0"
PLUGIN_ROOT = Path(__file__).resolve().parent.parent
MERMAID_LIB = PLUGIN_ROOT / "assets" / "mermaid" / "mermaid.min.js"
NODE_SCRIPT = Path(__file__).resolve().parent / "node" / "render_mermaid.js"
MANIFEST_FILE = "resources/render-manifest.json"
CROP_PADDING = 28
# R1 审计：写 DPI 120，并保证物理尺寸 ≤ A4 可用区 15.9×24.7cm（120dpi 对应 751×1166px）
TARGET_DPI = 120
MAX_PHYSICAL_WIDTH_CM = 15.9
MAX_PHYSICAL_HEIGHT_CM = 23.0
CROP_MAX_WIDTH = int(MAX_PHYSICAL_WIDTH_CM / 2.54 * TARGET_DPI)  # 751px
CROP_MAX_HEIGHT = int(MAX_PHYSICAL_HEIGHT_CM / 2.54 * TARGET_DPI)  # 1166px
CROP_WHITE_THRESHOLD = 245
# R3：渲染/裁切参数版本；变更时必须使 manifest 缓存失效重渲染
RENDER_PROFILE_VERSION = "m7.1-intrinsic-metrics-1"
FIGURE_MARKER_RE = r"<!--\s*BG:FIGURE:{anchor}\s*-->"
FENCE_RE = re.compile(r"```(?P<lang>[A-Za-z0-9_-]*)\s*\n(?P<code>.*?)\n```", re.DOTALL)
MERMAID_LANGS = ("mermaid", "")
TERMINAL_LANGS = ("text", "txt", "bash", "shell", "sh", "console", "powershell", "ps1", "cmd")
FONT_CANDIDATES_ASCII = (
    "C:/Windows/Fonts/consola.ttf",
    "C:/Windows/Fonts/cour.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
)
FONT_CANDIDATES_CJK = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simsun.ttc",
    "C:/Windows/Fonts/nsimsun.ttf",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
)

# 字号/布局机检阈值（plan v2.0）
MERMAID_FONT_MIN_PT = 8.0
MERMAID_FONT_MAJOR_PT = 6.5
MERMAID_MAX_WIDTH_PX = 2000
MERMAID_ASPECT_TALL = 3.0
MERMAID_ASPECT_WIDE = 0.25
# 终端图：16px 字号、42 列上限、22 行提示
TERMINAL_FONT_PX = 16
TERMINAL_LINE_HEIGHT = 24
TERMINAL_COLUMNS = 42
TERMINAL_MAX_LINES = 22
TERMINAL_CHAR_WIDTH = 16
TERMINAL_TITLE_HEIGHT = 44
TERMINAL_PADDING_X = 28
TERMINAL_PADDING_Y = 32
PAGE_WIDTH_CM = 21.0
PAGE_HEIGHT_CM = 29.7
DEFAULT_PAGE_MARGIN_MM = {"top": 25.4, "bottom": 25.4, "left": 31.8, "right": 31.8}
CAPTION_RESERVED_CM = 1.0


class RenderFallback(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# 通用
# ---------------------------------------------------------------------------
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rel(project_dir: Path, path: Path) -> str:
    return paths.rel_posix(project_dir, path)


def find_node() -> str | None:
    """按 `_lib.runtime` 的统一顺序找 node（BG_NODE → PATH → DSH 运行时）。"""
    path, _source = runtime_env.find_node()
    return str(path) if path is not None else None


#: 单次 node/浏览器渲染的私有临时根目录前缀（P1-4：渲染不留 dsh/tmp / 系统 TEMP 残留）。
RENDER_SCRATCH_PREFIX = "bidgenie-render-scratch-"


def make_render_scratch() -> Path:
    """为一次 node+浏览器渲染创建私有临时根目录。

    把 `TEMP`/`TMP`/`TMPDIR` 指向该目录后：node 自己的 `bidgenie-mermaid-*` 目录，
    以及 Chrome/Edge headless 自己创建的 `scoped_dir*` / `HeadlessChrome*` 兄弟目录
    都会落在本目录内，渲染结束可整体删除，不会污染系统 TEMP 或会话 TEMP
    （例如 `<workspace>/dsh/tmp`）。
    """
    return tempdir.mkdtemp(prefix=RENDER_SCRATCH_PREFIX)


def cleanup_render_scratch(scratch: Path, *, attempts: int = 10) -> list[dict[str, str]]:
    """删除渲染私有临时根目录；返回未能删除的残留项（path/error）。

    Windows 下浏览器的 crashpad/GPU 子进程可能在截图后短暂占用文件，这里做短重试；
    仍失败说明是浏览器自身进程持有句柄，跨进程无法可靠删除（本脚本不 kill 用户浏览器），
    交由系统临时目录清理，同时以 warning + `tempResidue` 字段暴露。
    """
    if not scratch.is_dir():
        return []
    last_error = ""
    for attempt in range(max(1, attempts)):
        try:
            shutil.rmtree(scratch)
            return []
        except OSError as exc:  # pragma: no cover - 依赖浏览器进程时序，回归只断言成功路径
            last_error = f"{type(exc).__name__}: {exc}"
            time.sleep(0.05 * (attempt + 1))
    if scratch.exists():
        return [{"path": str(scratch), "error": last_error}]
    return []



def _font(size: int, *, cjk: bool = False) -> Any:
    from PIL import ImageFont

    candidates = FONT_CANDIDATES_CJK if cjk else FONT_CANDIDATES_ASCII
    for candidate in candidates:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _read_chapter_md(package_dir: Path, node: Mapping[str, Any]) -> tuple[Path | None, str]:
    file_path = node.get("filePath")
    if not isinstance(file_path, str) or not file_path:
        return None, ""
    path = package_dir / file_path
    if not path.is_file():
        return path, ""
    try:
        return path, path.read_text(encoding="utf-8")
    except OSError:
        return path, ""


def extract_code_block(
    markdown: str, anchor_id: str, *, kind: str
) -> tuple[str, bool, bool]:
    """从章节 md 提取锚点附近代码块；返回 (code, markerFound, extracted)。"""
    anchor = re.escape(anchor_id)
    marker_match = re.search(FIGURE_MARKER_RE.format(anchor=anchor), markdown)
    marker_found = marker_match is not None
    search_text = markdown[marker_match.start() : marker_match.start() + 6000] if marker_match else markdown
    langs = MERMAID_LANGS if kind == "mermaid" else TERMINAL_LANGS
    candidates: list[re.Match[str]] = list(FENCE_RE.finditer(search_text))
    for match in candidates:
        lang = (match.group("lang") or "").strip().lower()
        if lang in langs:
            return match.group("code").strip("\n"), marker_found, True
    return "", marker_found, False


# ---------------------------------------------------------------------------
# Pillow 渲染/降级
# ---------------------------------------------------------------------------
def terminal_display_width(text: str) -> int:
    """终端显示宽度：CJK/全角按 2 列，ASCII 按 1 列；tab 按 4 空格。"""
    width = 0
    for char in str(text):
        if char == "\t":
            width += 4
            continue
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F", "A") else 1
    return width


def wrap_terminal_lines(lines: Sequence[str]) -> tuple[list[str], dict[str, int]]:
    """按 42 列上限折行；长输出不缩字号。返回 (折行后行, 指标)。"""
    normalized: list[str] = []
    tab_count = 0
    for raw in lines:
        text = str(raw).rstrip("\n")
        tab_count += text.count("\t")
        normalized.append(text.replace("\t", "    "))
    wrapped: list[str] = []
    wrapped_lines = 0
    max_columns = 0
    for text in normalized:
        remaining = text
        if not remaining:
            wrapped.append("")
            continue
        while terminal_display_width(remaining) > TERMINAL_COLUMNS:
            cut = 0
            width = 0
            for index, char in enumerate(remaining):
                char_width = 4 if char == "\t" else (2 if unicodedata.east_asian_width(char) in ("W", "F", "A") else 1)
                if width + char_width > TERMINAL_COLUMNS:
                    break
                width += char_width
                cut = index + 1
            cut = max(1, cut)
            piece = remaining[:cut].rstrip()
            wrapped.append(piece)
            wrapped_lines += 1
            max_columns = max(max_columns, terminal_display_width(piece))
            remaining = remaining[cut:].lstrip()
        wrapped.append(remaining)
        max_columns = max(max_columns, terminal_display_width(remaining))
    return wrapped, {
        "tabCount": tab_count,
        "wrappedLines": wrapped_lines,
        "maxColumns": max_columns,
    }


def render_terminal_png(lines: Sequence[str], caption: str, output: Path) -> dict[str, Any]:
    from PIL import Image, ImageDraw

    text_lines, wrap_meta = wrap_terminal_lines(lines)
    if not text_lines:
        text_lines = ["(空终端输出)"]
    width = TERMINAL_PADDING_X * 2 + TERMINAL_COLUMNS * TERMINAL_CHAR_WIDTH
    height = TERMINAL_TITLE_HEIGHT + TERMINAL_PADDING_Y + len(text_lines) * TERMINAL_LINE_HEIGHT
    image = Image.new("RGB", (width, height), (30, 30, 30))
    draw = ImageDraw.Draw(image)
    font_ascii = _font(TERMINAL_FONT_PX, cjk=False)
    font_cjk = _font(TERMINAL_FONT_PX, cjk=True)
    title_font = _font(18, cjk=True)
    draw.rectangle([0, 0, width, TERMINAL_TITLE_HEIGHT], fill=(58, 58, 58))
    for index, color in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        draw.ellipse([16 + index * 28, 14, 32 + index * 28, 30], fill=color)
    draw.text(
        (110, 11),
        f"终端 — {str(caption)[:30]}",
        font=title_font,
        fill=(230, 230, 230),
    )
    y = 64
    for line in text_lines:
        cjk = any(ord(char) > 127 for char in line)
        draw.text((TERMINAL_PADDING_X, y), line, font=font_cjk if cjk else font_ascii, fill=(220, 220, 220))
        y += TERMINAL_LINE_HEIGHT
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, "PNG", dpi=(TARGET_DPI, TARGET_DPI))
    return {
        "width": width,
        "height": height,
        "engine": "pillow",
        "lines": len(text_lines),
        "lineCount": len(text_lines),
        "fontPx": TERMINAL_FONT_PX,
        "lineHeightPx": TERMINAL_LINE_HEIGHT,
        "columns": TERMINAL_COLUMNS,
        "maxColumns": wrap_meta["maxColumns"],
        "wrappedLines": wrap_meta["wrappedLines"],
        "tabCount": wrap_meta["tabCount"],
        "dpi": TARGET_DPI,
        "physicalWidthCm": round(width / TARGET_DPI * 2.54, 2),
        "physicalHeightCm": round(height / TARGET_DPI * 2.54, 2),
    }


def render_placeholder_png(caption: str, source: str, output: Path, reason: str) -> dict[str, Any]:
    """mermaid 渲染降级：Pillow 简化占位图（保留源文件，warning 不中断）。"""
    from PIL import Image, ImageDraw

    width, height = 1200, 800
    image = Image.new("RGB", (width, height), (250, 250, 250))
    draw = ImageDraw.Draw(image)
    title_font = _font(30, cjk=True)
    body_font = _font(18, cjk=True)
    small_font = _font(15, cjk=True)
    draw.rectangle([0, 0, width, height], outline=(180, 180, 180), width=3)
    draw.rectangle([0, 0, width, 70], fill=(240, 240, 240))
    draw.text((30, 20), f"▲图 {caption}", font=title_font, fill=(30, 30, 30))
    draw.text((30, 100), "mermaid 图（占位：渲染环境不可用，需在审查阶段重试）", font=body_font, fill=(120, 60, 0))
    draw.text((30, 140), f"降级原因：{reason}", font=small_font, fill=(130, 130, 130))
    lines = [line for line in source.splitlines() if line.strip()][:22]
    y = 200
    for line in lines:
        draw.text((40, y), line[:100], font=body_font, fill=(80, 80, 80))
        y += 26
    if image.width > CROP_MAX_WIDTH or image.height > CROP_MAX_HEIGHT:
        image.thumbnail((CROP_MAX_WIDTH, CROP_MAX_HEIGHT), Image.LANCZOS)
    width, height = image.size
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, "PNG", dpi=(TARGET_DPI, TARGET_DPI))
    return {
        "width": width,
        "height": height,
        "engine": "pillow-fallback",
        "reason": reason,
        "dpi": TARGET_DPI,
        "physicalWidthCm": round(width / TARGET_DPI * 2.54, 2),
        "physicalHeightCm": round(height / TARGET_DPI * 2.54, 2),
    }


def validate_png(path: Path) -> dict[str, Any]:
    """PNG 基本校验：可解析、尺寸 ≥200×150、非纯色。"""
    from PIL import Image, ImageStat

    with Image.open(path) as image:
        image.verify()
    with Image.open(path) as image:
        width, height = image.size
        raw_dpi = image.info.get("dpi")
        rgb = image.convert("RGB")
        stat = ImageStat.Stat(rgb)
        variance = max(stat.var)
    dpi = TARGET_DPI
    if isinstance(raw_dpi, tuple) and raw_dpi and isinstance(raw_dpi[0], (int, float)):
        dpi = int(round(raw_dpi[0]))
    elif isinstance(raw_dpi, (int, float)):
        dpi = int(round(raw_dpi))
    physical_width_cm = round(width / dpi * 2.54, 2) if dpi else None
    physical_height_cm = round(height / dpi * 2.54, 2) if dpi else None
    return {
        "width": width,
        "height": height,
        "variance": round(float(variance), 3),
        "dpi": dpi,
        "physicalWidthCm": physical_width_cm,
        "physicalHeightCm": physical_height_cm,
        "ok": width >= 200 and height >= 150 and variance > 1.0,
    }


def write_png_dpi(path: Path, dpi: int = TARGET_DPI) -> None:
    """确保 PNG 带 DPI 元数据（--no-crop 时也保留 DPI 处理）。"""
    from PIL import Image

    with Image.open(path) as image:
        image.save(path, "PNG", dpi=(dpi, dpi))


def image_content_bbox(path: Path, *, white_threshold: int = CROP_WHITE_THRESHOLD) -> tuple[int, int, int, int] | None:
    """非白内容 bbox（RGBA 先按 alpha 过滤；白底截图用于裁切）。"""
    from PIL import Image, ImageChops

    with Image.open(path) as source:
        image = source.convert("RGB")
        white = Image.new("RGB", image.size, (255, 255, 255))
        diff = ImageChops.difference(image, white).convert("L")
        # 接近白色的像素视为空白：diff <= 255-threshold 丢弃
        cutoff = max(1, 255 - white_threshold)
        mask = diff.point(lambda value: 255 if value >= cutoff else 0)
        return mask.getbbox()


def crop_mermaid_png(
    path: Path,
    *,
    padding: int = CROP_PADDING,
    max_width: int = CROP_MAX_WIDTH,
    max_height: int = CROP_MAX_HEIGHT,
    white_threshold: int = CROP_WHITE_THRESHOLD,
) -> dict[str, Any]:
    """mermaid PNG 按内容 bbox 裁切 + padding + 最大宽高限制；返回裁剪信息（含原图尺寸）。"""
    from PIL import Image

    with Image.open(path) as source:
        original_width, original_height = source.size
    bbox = image_content_bbox(path, white_threshold=white_threshold)
    if bbox is None:
        return {
            "cropped": False,
            "originalWidth": original_width,
            "originalHeight": original_height,
            "width": original_width,
            "height": original_height,
            "padding": padding,
            "bbox": None,
            "maxWidth": max_width,
            "maxHeight": max_height,
            "dpi": TARGET_DPI,
            "physicalWidthCm": round(original_width / TARGET_DPI * 2.54, 2),
            "physicalHeightCm": round(original_height / TARGET_DPI * 2.54, 2),
            "reason": "no_content_bbox",
        }
    with Image.open(path) as source:
        image = source.convert("RGB")
        left = max(0, bbox[0] - padding)
        top = max(0, bbox[1] - padding)
        right = min(original_width, bbox[2] + padding)
        bottom = min(original_height, bbox[3] + padding)
        cropped = image.crop((left, top, right, bottom))
        resized = False
        # R1：按 A4 可用区物理尺寸限制像素（120dpi 下 751×1166），保持清晰度等比缩放
        limit_width = min(max_width, int(MAX_PHYSICAL_WIDTH_CM / 2.54 * TARGET_DPI))
        limit_height = min(max_height, int(MAX_PHYSICAL_HEIGHT_CM / 2.54 * TARGET_DPI))
        if cropped.width > limit_width or cropped.height > limit_height:
            cropped.thumbnail((limit_width, limit_height), Image.LANCZOS)
            resized = True
        cropped.save(path, "PNG", optimize=True, dpi=(TARGET_DPI, TARGET_DPI))
        width, height = cropped.size
    return {
        "cropped": True,
        "originalWidth": original_width,
        "originalHeight": original_height,
        "width": width,
        "height": height,
        "padding": padding,
        "bbox": list(bbox),
        "cropBox": [left, top, right, bottom],
        "maxWidth": limit_width,
        "maxHeight": limit_height,
        "dpi": TARGET_DPI,
        "physicalWidthCm": round(width / TARGET_DPI * 2.54, 2),
        "physicalHeightCm": round(height / TARGET_DPI * 2.54, 2),
        "resizedToMax": resized,
    }


# ---------------------------------------------------------------------------
# 字号/布局机检
# ---------------------------------------------------------------------------
def resolve_page_content_cm(
    workspace: Path,
    project_dir: Path,
    package_id: str,
    package_meta: Mapping[str, Any],
) -> tuple[float, float]:
    """按项目/包导出样式解析 A4 正文可用区（cm）；失败时用保守默认值。"""
    profile_id = str(package_meta.get("exportStyleProfile") or "official-tech")
    margins = dict(DEFAULT_PAGE_MARGIN_MM)
    try:
        import bg_style_merge  # 局部导入，避免无样式环境时影响渲染主流程

        merged = bg_style_merge.merge_profile(
            profile_id,
            workspace=workspace,
            project_dir=project_dir,
            package_id=package_id,
        )
        document = merged.get("document") if isinstance(merged, Mapping) and isinstance(merged.get("document"), Mapping) else merged
        params = document.get("params") if isinstance(document, Mapping) else {}
        configured = params.get("pageMarginMm") if isinstance(params, Mapping) else None
        if isinstance(configured, Mapping):
            for key in ("top", "bottom", "left", "right"):
                value = configured.get(key)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    margins[key] = float(value)
    except Exception:  # noqa: BLE001 - 样式缺失时回退默认页边距
        pass
    content_width = PAGE_WIDTH_CM - (margins["left"] + margins["right"]) / 10.0
    content_height = PAGE_HEIGHT_CM - (margins["top"] + margins["bottom"]) / 10.0
    return max(2.0, content_width), max(2.0, content_height)


def display_size_cm(
    png_width: int,
    png_height: int,
    content_width_cm: float,
    content_height_cm: float,
) -> tuple[float, float]:
    """按 bg_export_docx.add_tech_figure 的规则估算图片最终显示尺寸（cm）。"""
    aspect = (float(png_width) / float(png_height)) if png_height else 1.0
    max_width = max(2.0, content_width_cm - 0.3)
    max_height = max(1.2, content_height_cm - CAPTION_RESERVED_CM - 0.5)
    height = max_height
    width = height * aspect
    if width > max_width:
        width = max_width
        height = width / aspect
    if height < 1.2:
        height = 1.2
        width = min(max_width, height * aspect)
    return width, height


def mermaid_layout_check(
    metrics: Mapping[str, Any],
    *,
    png_width: int,
    png_height: int,
    content_width_cm: float,
    content_height_cm: float,
) -> dict[str, Any]:
    """根据 mermaid 渲染指标计算有效字号/宽高比，返回 manifest.layout 与 warnings。"""
    warnings: list[dict[str, Any]] = []
    view_width = float(metrics.get("intrinsicWidth") or 0)
    view_height = float(metrics.get("intrinsicHeight") or 0)
    if view_width <= 0 or view_height <= 0:
        return {
            "metricsMissing": True,
            "warnings": [
                {
                    "code": "layout_metrics_missing",
                    "severity": "minor",
                    "message": "缺少 mermaid 布局指标，无法机检字号；请重渲染或由 C 层审图兜底",
                }
            ],
        }
    display_width, display_height = display_size_cm(png_width, png_height, content_width_cm, content_height_cm)
    aspect_tall = view_height / view_width
    aspect_wide = view_width / view_height
    min_font = metrics.get("minFontPx")
    font_pt: float | None = None
    if isinstance(min_font, (int, float)) and not isinstance(min_font, bool) and min_font > 0:
        font_pt = float(min_font) / view_width * display_width / 0.0352778
        if font_pt < MERMAID_FONT_MAJOR_PT:
            warnings.append(
                {
                    "code": "figure_font_too_small",
                    "severity": "major",
                    "message": f"按 A4 正文宽 {display_width:.2f}cm 换算有效字号约 {font_pt:.1f}pt（<{MERMAID_FONT_MAJOR_PT}pt），建议拆图/改 TB/精简节点",
                }
            )
        elif font_pt < MERMAID_FONT_MIN_PT:
            warnings.append(
                {
                    "code": "figure_font_small",
                    "severity": "minor",
                    "message": f"按 A4 正文宽 {display_width:.2f}cm 换算有效字号约 {font_pt:.1f}pt（<{MERMAID_FONT_MIN_PT}pt），建议改 TB/精简节点或拆图",
                }
            )
    else:
        warnings.append(
            {
                "code": "layout_font_unknown",
                "severity": "minor",
                "message": "未能读取 mermaid 最小字号，字号需由 C 层审图兜底",
            }
        )
    if view_width > MERMAID_MAX_WIDTH_PX:
        warnings.append(
            {
                "code": "figure_too_wide",
                "severity": "major",
                "message": f"图固有宽度 {view_width:.0f}px > {MERMAID_MAX_WIDTH_PX}px，按 A4 缩放后字会过小，必须拆图或改纵向",
            }
        )
    if aspect_tall > MERMAID_ASPECT_TALL:
        warnings.append(
            {
                "code": "figure_too_tall",
                "severity": "minor",
                "message": (
                    f"图高/宽={aspect_tall:.2f}（>{MERMAID_ASPECT_TALL:g}）：建议合并节点到 ≤6 个或拆成 2 张图；"
                    "长链改 LR 常会被自动回退 TB（尺寸不变），不要只靠改方向"
                ),
            }
        )
    if aspect_wide > 4.0:
        warnings.append(
            {
                "code": "figure_too_flat",
                "severity": "minor",
                "message": (
                    f"图宽/高={aspect_wide:.2f}（>4）：建议合并节点到 ≤6 个、拆成 2 张图，或改用 flowchart TB；"
                    "若改 LR 后字号 <8pt，应改回 TB 并拆图，不要靠横向拉长硬塞"
                ),
            }
        )
    recommendation = ""
    if aspect_tall > MERMAID_ASPECT_TALL:
        recommendation = "合并节点到 ≤6 个或拆成 2 张图；长链改 LR 会被自动回退，不要只改方向"
    elif aspect_wide > 4.0:
        recommendation = "合并节点到 ≤6 个或拆成 2 张图；改 flowchart TB，避免横向拉长导致字小"
    return {
        "diagramType": metrics.get("type") or "",
        "viewBoxWidth": round(view_width, 2),
        "viewBoxHeight": round(view_height, 2),
        "minFontPx": round(float(min_font), 2) if isinstance(min_font, (int, float)) and not isinstance(min_font, bool) else None,
        "fontPtAtDisplay": round(font_pt, 2) if font_pt is not None else None,
        "displayWidthCm": round(display_width, 2),
        "displayHeightCm": round(display_height, 2),
        "aspectTall": round(aspect_tall, 3),
        "aspectWide": round(aspect_wide, 3),
        "nodeCount": metrics.get("nodeCount"),
        "labelCount": metrics.get("labelCount"),
        "maxLabelChars": metrics.get("maxLabelChars"),
        "captureScale": metrics.get("captureScale"),
        "layoutRecommendation": recommendation,
        "warnings": warnings,
    }


def mermaid_rank_layout(node_ids: set[str], edge_pairs: Sequence[tuple[str, str]]) -> tuple[int, int]:
    """返回 (最长链节点数, 单层最多节点数)；回边忽略，用于 TB 高宽比预估（R-12）。

    真实布局由浏览器完成；这里只做“链长/层宽”近似，避免把 7 节点近线性 TB 链
    误判为安全（真实案例：7 节点/1 判定/0 回边 → 高宽比 3.94、字号 13.7pt）。
    """
    adjacency: dict[str, list[str]] = {node: [] for node in node_ids}
    for left, right in edge_pairs:
        adjacency.setdefault(left, [])
        adjacency.setdefault(right, [])
        if right not in adjacency[left]:
            adjacency[left].append(right)
    state: dict[str, int] = {}
    back_edges: set[tuple[str, str]] = set()
    order: list[str] = []

    def visit(node: str) -> None:
        state[node] = 1
        for nxt in adjacency.get(node, ()):
            mark = state.get(nxt)
            if mark == 1:
                back_edges.add((node, nxt))
                continue
            if mark is None:
                visit(nxt)
        state[node] = 2
        order.append(node)

    for node in sorted(node_ids):
        if state.get(node) is None:
            visit(node)
    rank = {node: 1 for node in node_ids}
    for node in reversed(order):
        for nxt in adjacency.get(node, ()):
            if (node, nxt) in back_edges:
                continue
            rank[nxt] = max(rank[nxt], rank[node] + 1)
    depth = max(rank.values(), default=0)
    level_counts: dict[int, int] = {}
    for value in rank.values():
        level_counts[value] = level_counts.get(value, 0) + 1
    return depth, max(level_counts.values(), default=0)


def mermaid_static_preflight(text: str) -> dict[str, Any]:
    """N-02：渲染前按 mermaid 源静态预判节点/判定/回边/标签，先给可执行改写建议。

    不替代浏览器真实布局；目的是在渲染前拦住明显会超宽/超高/字太小的图，
    避免 Agent 每轮 20–40 秒试错。
    """
    source = str(text or "")
    first = next((line.strip() for line in source.splitlines() if line.strip() and not line.strip().startswith("%%")), "")
    direction_match = re.match(r"^(?:flowchart|graph)\s+(LR|RL|TB|BT|TD)\b", first, re.IGNORECASE)
    direction = direction_match.group(1).upper() if direction_match else ""
    ids = set(re.findall(r"\b([A-Za-z_][\w-]*)\s*(?=[\[\(\{])", source))
    for left, right in re.findall(r"\b([A-Za-z_][\w-]*)\s*(?:-->|---|==>|-\.->)\s*(?:\|[^|\n]*\|\s*)?([A-Za-z_][\w-]*)", source):
        ids.add(left)
        ids.add(right)
    labels = re.findall(r"[\[\(\{]([^\]\)\}\n]+)[\]\)\}]", source)
    max_label = max((len(label.strip().strip('"\'')) for label in labels), default=0)
    # 边解析前先剥掉节点内联标签（`A[文本] --> B{判定}` 两端都带标签），否则会漏掉大多数边。
    normalized_source = re.sub(r"([A-Za-z_][\w-]*)\s*(?:\[[^\]\n]*\]|\{[^}\n]*\}|\([^)\n]*\))", r"\1", source)
    edge_pairs = re.findall(
        r"\b([A-Za-z_][\w-]*)\s*(?:-->|---|==>|-\.->)\s*(?:\|[^|\n]*\|\s*)?([A-Za-z_][\w-]*)",
        normalized_source,
    )
    first_seen: dict[str, int] = {}
    for index, (left, right) in enumerate(edge_pairs):
        first_seen.setdefault(left, index * 2)
        first_seen.setdefault(right, index * 2 + 1)
    return_edges = sum(1 for left, right in edge_pairs if first_seen.get(right, 0) < first_seen.get(left, 0))
    node_count = len(ids)
    decision_count = source.count("{")
    warnings: list[dict[str, str]] = []
    fixes: list[str] = []
    if node_count > 10:
        warnings.append({"code": "preflight_too_many_nodes", "severity": "info", "message": f"源含 {node_count} 个节点（建议 6–7；>10 易超高/超宽）"})
        fixes.append("节点 ≤7 或拆 2 张")
    if decision_count > 4:
        warnings.append({"code": "preflight_too_many_decisions", "severity": "info", "message": f"判定节点 {decision_count} 个（建议 ≤3）"})
        fixes.append("判定 ≤3")
    if return_edges >= 3:
        warnings.append({"code": "preflight_return_edges", "severity": "info", "message": f"回边 {return_edges} 条（建议 ≤1，回边多会迫使布局拉宽/拉高）"})
        fixes.append("回边 ≤1")
    if max_label > 24:
        warnings.append({"code": "preflight_long_label", "severity": "info", "message": f"最长标签 {max_label} 字（建议 ≤12 字，长标签用 <br/> 折行）"})
        fixes.append("标签 ≤12 字")
    if direction in ("LR", "RL") and node_count >= 12:
        warnings.append({"code": "preflight_long_lr_chain", "severity": "info", "message": f"{direction} 长链 {node_count} 节点，自动布局可能改 TB 后产出过扁图；先拆图或减节点"})
        fixes.append("LR 长链先拆图")
    estimated_aspect_tall: float | None = None
    lr_auto_revert = False
    if direction in ("TB", "TD", "BT") and node_count >= 4:
        depth, max_level = mermaid_rank_layout(ids, edge_pairs)
        node_width = max(120.0, max_label * 16.0 + 60.0)
        level_width = max_level * node_width + max(0, max_level - 1) * 60.0
        if level_width > 0:
            estimated_aspect_tall = round(depth * 120.0 / level_width, 2)
        # D9：LR 版宽度/高度也会触发 should_try_auto_layout 的「过宽/过扁」→ 自动回退 TB，
        # 此时提示「改 LR」没有意义（实测尺寸逐像素不变）。
        lr_width = depth * node_width + max(0, depth - 1) * 40.0
        lr_height = max(1.0, max_level * 120.0)
        lr_auto_revert = lr_width > 1200 or (lr_width / lr_height) > 4.0
        if estimated_aspect_tall is not None and estimated_aspect_tall > 3.0:
            if lr_auto_revert:
                suggestion_text = "改 LR 也会因过宽/过扁被渲染器自动回退 TB（实测尺寸不变），请直接合并到 ≤6 节点或拆 2 张"
                fix_text = "TB 长链合并到 ≤6/拆图（LR 会自动回退）"
            else:
                suggestion_text = "可尝试 flowchart LR（7–11 节点）或合并到 ≤6 节点/拆 2 张"
                fix_text = "TB 长链改 LR/合并到 ≤6"
            warnings.append(
                {
                    "code": "preflight_tall_tb_chain",
                    "severity": "info",
                    "message": f"{direction} 近线性链：预计高宽比≈{estimated_aspect_tall:.1f}（>3），渲染后有效字号可能 <15pt；{suggestion_text}",
                }
            )
            fixes.append(fix_text)
    suggestion = ""
    if warnings:
        suggestion = (
            f"渲染前建议：{'；'.join(fixes)}（当前 {node_count} 节点/{decision_count} 判定/{return_edges} 回边/最长标签 {max_label} 字）"
        )
    return {
        "direction": direction,
        "nodeCount": node_count,
        "decisionCount": decision_count,
        "returnEdges": return_edges,
        "maxLabelChars": max_label,
        "estimatedAspectTall": estimated_aspect_tall,
        "lrAutoRevert": lr_auto_revert,
        "warnings": warnings,
        "rewriteSuggestion": suggestion,
    }


def terminal_layout_check(metrics: Mapping[str, Any]) -> dict[str, Any]:
    """终端图机检：行数/列宽/折行；折行本身可接受，但行数过多要提示拆图。"""
    warnings: list[dict[str, Any]] = []
    line_count = int(metrics.get("lineCount") or 0)
    max_columns = int(metrics.get("maxColumns") or 0)
    wrapped_lines = int(metrics.get("wrappedLines") or 0)
    tab_count = int(metrics.get("tabCount") or 0)
    if line_count > TERMINAL_MAX_LINES:
        warnings.append(
            {
                "code": "terminal_too_many_lines",
                "severity": "minor",
                "message": f"终端图 {line_count} 行 > {TERMINAL_MAX_LINES} 行，建议删减输出或拆成两张图",
            }
        )
    if wrapped_lines > 0:
        warnings.append(
            {
                "code": "terminal_wrapped",
                "severity": "info",
                "message": f"{wrapped_lines} 行超过 {TERMINAL_COLUMNS} 列已自动折行；建议精简输出",
            }
        )
    if tab_count > 0:
        warnings.append(
            {
                "code": "terminal_tab",
                "severity": "minor",
                "message": "终端源码含 tab，已按 4 空格展开；建议直接用空格对齐",
            }
        )
    return {
        "lineCount": line_count,
        "maxColumns": max_columns,
        "wrappedLines": wrapped_lines,
        "tabCount": tab_count,
        "fontPx": metrics.get("fontPx"),
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------
def render_mermaid_via_node(
    source: Path,
    output: Path,
    *,
    browser: str,
    scale: int = 2,
    timeout: int = 120,
) -> dict[str, Any]:
    node = find_node()
    if not node:
        raise RenderFallback("node 不可用")
    if not NODE_SCRIPT.is_file():
        raise RenderFallback(f"缺少 node/render_mermaid.js：{NODE_SCRIPT}")
    if not MERMAID_LIB.is_file():
        raise RenderFallback(f"缺少内置 mermaid 库：{MERMAID_LIB}")
    command = [
        node,
        str(NODE_SCRIPT),
        str(source),
        str(output),
        "--browser",
        browser,
        "--lib",
        str(MERMAID_LIB),
        "--scale",
        str(scale),
    ]
    # P1-4：node 的 os.tmpdir() 与浏览器临时目录都跟随 TEMP/TMP，指向本次私有根目录，
    # 渲染结束（成功/失败/超时）后整体删除，避免残留。
    scratch = make_render_scratch()
    env = {**os.environ, "TEMP": str(scratch), "TMP": str(scratch), "TMPDIR": str(scratch)}
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    finally:
        residue = cleanup_render_scratch(scratch)
    payload: dict[str, Any] | None = None
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        payload = None
    if completed.returncode != 0 or not isinstance(payload, Mapping) or not payload.get("ok"):
        detail = payload or {"stdout": completed.stdout[-500:], "stderr": completed.stderr[-500:]}
        raise RenderFallback(f"Node 渲染失败：{detail}")
    result = dict(payload)
    result["tempResidue"] = residue
    return result


def collect_figures(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    figures: list[dict[str, Any]] = []
    for node in outline_validate.iter_preorder(document.get("chapters") or []):
        if isinstance(node.get("children"), list) and node.get("children"):
            continue
        for plan in node.get("figurePlan") or []:
            if isinstance(plan, Mapping):
                figures.append({"node": node, "plan": dict(plan)})
    return figures


FLOWCHART_LR_RE = re.compile(r"(?m)^(\s*(?:flowchart|graph)\s+)(LR|RL)\b")


def flowchart_source_to_tb(text: str) -> str:
    """把 flowchart/graph 的 LR/RL 首行改为 TB；非流程图返回空串。"""
    match = FLOWCHART_LR_RE.search(text)
    if not match:
        return ""
    return text[: match.start()] + match.group(1) + "TB" + text[match.end() :]


def metrics_font_ratio(metrics: Mapping[str, Any]) -> float:
    try:
        width = float(metrics.get("intrinsicWidth") or 0)
        font = float(metrics.get("minFontPx") or 0)
    except (TypeError, ValueError):
        return 0.0
    return font / width if width > 0 else 0.0


def should_try_auto_layout(metrics: Mapping[str, Any]) -> bool:
    """宽流程图先尝试改 TB；只对 flowchart 生效，不改源文件。"""
    if not isinstance(metrics, Mapping):
        return False
    diagram_type = str(metrics.get("type") or "")
    if "flowchart" not in diagram_type:
        return False
    try:
        width = float(metrics.get("intrinsicWidth") or 0)
        height = float(metrics.get("intrinsicHeight") or 0)
    except (TypeError, ValueError):
        return False
    return width > 1200 or (height > 0 and width / height > 4.0)


MERMAID_TYPE_ALIASES = {
    "flowchart": "flowchart",
    "graph": "flowchart",
    "sequenceDiagram": "sequence",
    "gantt": "gantt",
    "stateDiagram": "state",
    "stateDiagram-v2": "state",
    "erDiagram": "er",
    "timeline": "timeline",
    "mindmap": "mindmap",
    "block": "block",
    "block-beta": "block",
    "architecture": "architecture",
    "architecture-beta": "architecture",
    "quadrantChart": "quadrant",
    "pie": "pie",
    "xychart": "xychart",
    "xychart-beta": "xychart",
}


def mermaid_source_type(text: str) -> str:
    """读取 mermaid 源文件首个有效行的图类型（跳过 frontmatter/%% 注释）。"""
    # P2-9：PowerShell/记事本可能写 UTF-8 BOM；BOM 会让首行 token 变成 "\ufeffflowchart"
    # 从而误报 figure_subtype_mismatch，这里先去掉首行 BOM。
    lines = [line.lstrip("\ufeff").rstrip("\n") for line in str(text).splitlines()]
    index = 0
    if lines and lines[0].strip() == "---":
        index = 1
        while index < len(lines) and lines[index].strip() != "---":
            index += 1
        index += 1
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped and not stripped.startswith("%%"):
            token = stripped.split()[0]
            return MERMAID_TYPE_ALIASES.get(token, token)
        index += 1
    return ""


def subtype_mismatch_message(source_text: str, expected_subtype: str) -> str:
    actual = mermaid_source_type(source_text)
    expected = str(expected_subtype or "").strip()
    if not actual or not expected or actual == expected:
        return ""
    return f"大纲 subtype={expected}，但 .mmd 首行类型为 {actual}；请改图源或回大纲修正 subtype"


def sync_outline_figure_index(package_dir: Path, project_dir: Path) -> tuple[bool, bool]:
    """N6：渲染完成后把 outline.figureIndex/ figurePlan.status 同步为 done。

    merge 阶段可能早于 render（F5-2 常见顺序：写→merge→render），当时资源还没生成，
    figureIndex 会一直是 planned；doctor 按 status=="done" 统计就永远 0。这里在 render
    结束后按实际资源/正文重新同步一次。锁定后（T9）不写，避免破坏冻结清单。

    返回 ``(synced, changed)``：``synced`` = 本次同步已执行（大纲可读且未锁定），
    与 outline 内容是否变化无关；``changed`` = 本次确实改写了 outline.json。
    重渲染全部 skipped 时 synced 仍为 True、changed 为 False，不能据此判同步失败。
    """
    if (package_dir / "chapters" / ".locked").exists():
        return False, False
    outline_path = outline_validate.outline_path(package_dir)
    if not outline_path.is_file():
        return False, False
    try:
        import bg_chapter_merge
    except Exception:  # noqa: BLE001 - 同步失败不应让渲染失败
        return False, False
    changed = False
    with jsonio.FileLock(outline_path, timeout=jsonio.LOCK_TIMEOUT_SEC):
        latest = jsonio.read_json(outline_path)
        before = json.dumps(
            [latest.get("figureIndex") or [], [plan for node in outline_validate.iter_preorder(latest.get("chapters") or []) for plan in node.get("figurePlan") or []]],
            ensure_ascii=False,
            sort_keys=True,
        )
        bg_chapter_merge.sync_figure_index(latest, package_dir, project_dir)
        after = json.dumps(
            [latest.get("figureIndex") or [], [plan for node in outline_validate.iter_preorder(latest.get("chapters") or []) for plan in node.get("figurePlan") or []]],
            ensure_ascii=False,
            sort_keys=True,
        )
        if before != after:
            jsonio.write_json_atomic(outline_path, latest, lock=False)
            changed = True
    return True, changed


def render_resources(
    *,
    workspace: Path,
    project_dir: Path,
    package_id: str | None = None,
    anchor: str | None = None,
    force: bool = False,
    browser: str = "auto",
    fallback: str = "pillow",
    kind_filter: str | None = None,
    crop: bool = True,
) -> dict[str, Any]:
    workspace_path, project_dir_path, target, package_dir, package_meta, state, project_doc = outline_validate.resolve_package_context(
        workspace, project_dir, package_id
    )
    content_width_cm, content_height_cm = resolve_page_content_cm(
        workspace_path, project_dir_path, target, package_meta
    )
    outline_path = outline_validate.outline_path(package_dir)
    if not outline_path.is_file():
        raise errors.BgError(errors.E_NOT_FOUND, "缺少 chapters/_outline/outline.json", hint="先完成 M5 大纲落盘")
    document = jsonio.read_json(outline_path)
    figures = collect_figures(document)
    if anchor:
        figures = [item for item in figures if str(item["plan"].get("anchorId")) == anchor]
        if not figures:
            raise errors.BgError(errors.E_NOT_FOUND, f"outline 中不存在图表锚点：{anchor}", detail={"anchor": anchor})
    if kind_filter:
        figures = [item for item in figures if item["plan"].get("type") == kind_filter]
    quota = package_meta.get("figureQuota") if isinstance(package_meta.get("figureQuota"), Mapping) else {}
    network_quota = int(quota.get("network") or 0)
    manifest_path = package_dir / MANIFEST_FILE
    manifest: dict[str, Any] = {"schemaVersion": SCHEMA_VERSION, "packageId": target, "anchors": {}}
    if manifest_path.is_file():
        try:
            # 读侧也加锁，避免读到另一个进程的中间状态（写为原子替换）
            with jsonio.FileLock(manifest_path, timeout=jsonio.LOCK_TIMEOUT_SEC):
                old = jsonio.read_json(manifest_path)
            if isinstance(old, Mapping):
                manifest.update({key: old[key] for key in ("schemaVersion", "packageId") if key in old})
                manifest["anchors"] = dict(old.get("anchors") or {})
        except errors.BgError:
            pass
    manifest_updates: dict[str, dict[str, Any]] = {}
    rendered: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    preflight_warnings: list[dict[str, Any]] = []
    temp_residues: list[dict[str, str]] = []
    marker_checks = {"required": 0, "found": 0, "missing": 0, "tableSkipped": 0}
    changed = False

    def item_result(plan: Mapping[str, Any], node: Mapping[str, Any], status: str, **extra: Any) -> dict[str, Any]:
        item = {
            "anchorId": plan.get("anchorId"),
            "type": plan.get("type"),
            "subtype": plan.get("subtype"),
            "chapterId": node.get("id"),
            "caption": plan.get("caption"),
            "status": status,
        }
        item.update(extra)
        return item

    for item in figures:
        node = item["node"]
        plan = item["plan"]
        figure_type = str(plan.get("type") or "")
        anchor_id = str(plan.get("anchorId") or "")
        chapter_path, markdown = _read_chapter_md(package_dir, node)
        marker_found = bool(
            search_marker := re.search(FIGURE_MARKER_RE.format(anchor=re.escape(anchor_id)), markdown)
        ) if markdown else False
        if chapter_path is None or not markdown:
            warnings.append({"anchorId": anchor_id, "code": "chapter_file_missing", "message": f"章节文件不存在：{node.get('filePath')}"})
        elif figure_type == "table":
            # P1-4：table 按 bg-write 硬规则不写 BG:FIGURE（用 ▼表 题注定位），
            # 不参与“缺插入标记”检查；误加的标记由 A 层审查（bg_review_script）拦截。
            marker_checks["tableSkipped"] += 1
        else:
            marker_checks["required"] += 1
            if marker_found:
                marker_checks["found"] += 1
            else:
                marker_checks["missing"] += 1
                warnings.append({"anchorId": anchor_id, "code": "figure_marker_missing", "message": "章节 md 缺少 BG:FIGURE 插入标记"})
        if figure_type == "table":
            skipped.append(
                item_result(
                    plan,
                    node,
                    "skipped",
                    reason="table 无需 png（table 无需 BG:FIGURE 插入标记，按 ▼表 题注定位）",
                    markerExpected=False,
                )
            )
            continue
        if figure_type == "network":
            if network_quota == 0:
                skipped.append(item_result(plan, node, "network_disabled", reason="network quota=0（决策 9.9 默认关闭）"))
                continue
            png_path = package_dir / "resources" / "network" / f"{anchor_id}.png"
            sources_path = package_dir / "resources" / "network" / "sources.json"
            if png_path.is_file() and sources_path.is_file():
                rendered.append(item_result(plan, node, "produced", resourcePath=rel(project_dir_path, png_path), engine="existing"))
            else:
                skipped.append(
                    item_result(plan, node, "skipped", reason="网络图素材缺失（需素材脚本下载/用户同意联网，M6-P3 不生成）")
                )
                warnings.append({"anchorId": anchor_id, "code": "network_source_missing", "message": "网络图缺少 png/sources.json"})
            continue
        if figure_type not in ("mermaid", "terminal"):
            skipped.append(item_result(plan, node, "skipped", reason=f"未知图表类型：{figure_type}"))
            continue
        resource_dir = package_dir / "resources" / figure_type
        resource_dir.mkdir(parents=True, exist_ok=True)
        suffix = ".mmd" if figure_type == "mermaid" else ".txt"
        source_path = resource_dir / f"{anchor_id}{suffix}"
        png_path = resource_dir / f"{anchor_id}.png"
        if not source_path.is_file():
            code, extracted_marker, extracted = extract_code_block(markdown, anchor_id, kind=figure_type)
            if not extracted:
                failed.append(
                    item_result(plan, node, "failed", reason=f"缺少 {suffix} 源码且章节 md 无对应代码块")
                )
                warnings.append({"anchorId": anchor_id, "code": "source_missing", "message": "缺少图表源码/代码块"})
                continue
            candidate = code
            if figure_type == "mermaid" and not re.search(r"^\s*\w+", candidate):
                candidate = f"flowchart TD\n  A[\"{plan.get('caption')}\"]\n"
            source_path.write_text(candidate.rstrip() + "\n", encoding="utf-8", newline="\n")
            if not extracted_marker:
                warnings.append({"anchorId": anchor_id, "code": "figure_marker_missing", "message": "源码从 md 代码块提取，但缺少插入标记"})
        source_sha = sha256_file(source_path)
        static_preflight: dict[str, Any] | None = None
        if figure_type == "mermaid":
            try:
                static_preflight = mermaid_static_preflight(source_path.read_text(encoding="utf-8"))
            except OSError:
                static_preflight = None
            for preflight_warning in (static_preflight or {}).get("warnings") or []:
                # 只进 preflightWarnings，不混入 review 读取的 warnings（避免已知可渲染的图被记 minor）
                preflight_warnings.append({"anchorId": anchor_id, **preflight_warning})
        cached = manifest["anchors"].get(anchor_id) if isinstance(manifest["anchors"], Mapping) else None
        current_profile = {
            "version": RENDER_PROFILE_VERSION,
            "crop": bool(crop),
            "padding": CROP_PADDING,
            "dpi": TARGET_DPI,
            "maxPhysicalWidthCm": MAX_PHYSICAL_WIDTH_CM,
            "maxPhysicalHeightCm": MAX_PHYSICAL_HEIGHT_CM,
        }
        if (
            not force
            and isinstance(cached, Mapping)
            and cached.get("sourceSha256") == source_sha
            and cached.get("status") != "fallback"
            and cached.get("renderProfile") == current_profile
            and png_path.is_file()
            and cached.get("pngSha256") == sha256_file(png_path)
        ):
            skipped.append(
                item_result(
                    plan,
                    node,
                    "skipped",
                    reason="hash 一致",
                    resourcePath=rel(project_dir_path, png_path),
                    sourcePath=rel(project_dir_path, source_path),
                )
            )
            continue
        render_meta: dict[str, Any] = {}
        auto_layout: dict[str, Any] | None = None
        status = "produced"
        engine = ""
        fallback_reason = ""
        if figure_type == "mermaid":
            try:
                if browser == "none":
                    raise RenderFallback("--browser none（强制降级）")
                render_meta = render_mermaid_via_node(source_path, png_path, browser=browser)
                temp_residues.extend(render_meta.pop("tempResidue", []) or [])
                engine = str(render_meta.get("engine") or "chrome")
                status = "produced"
                if not crop:
                    write_png_dpi(png_path)
                first_metrics = render_meta.get("metrics") if isinstance(render_meta.get("metrics"), Mapping) else {}
                if first_metrics and should_try_auto_layout(first_metrics):
                    auto_source = resource_dir / f".{anchor_id}.auto-layout.mmd"
                    auto_png = resource_dir / f".{anchor_id}.auto-layout.png"
                    try:
                        candidate_text = flowchart_source_to_tb(source_path.read_text(encoding="utf-8"))
                        if candidate_text:
                            auto_source.write_text(candidate_text, encoding="utf-8", newline="\n")
                            second_meta = render_mermaid_via_node(auto_source, auto_png, browser=browser)
                            temp_residues.extend(second_meta.pop("tempResidue", []) or [])
                            second_metrics = second_meta.get("metrics") if isinstance(second_meta.get("metrics"), Mapping) else {}
                            auto_valid = False
                            if crop:
                                crop_mermaid_png(auto_png)
                            if auto_png.is_file():
                                auto_valid = bool(validate_png(auto_png).get("ok"))
                            if (
                                auto_valid
                                and second_metrics
                                and metrics_font_ratio(second_metrics) > metrics_font_ratio(first_metrics) * 1.05
                            ):
                                os.replace(auto_png, png_path)
                                render_meta = second_meta
                                first_metrics = second_metrics
                                auto_layout = {
                                    "from": "LR/RL",
                                    "to": "TB",
                                    "applied": True,
                                    "reason": "宽流程图自动改纵向，提升有效字号",
                                }
                            else:
                                auto_layout = {
                                    "from": "LR/RL",
                                    "to": "TB",
                                    "applied": False,
                                    "reason": "改 TB 后未通过尺寸校验或字号未改善，保留原布局",
                                }
                    except (RenderFallback, subprocess.TimeoutExpired, OSError) as exc:
                        auto_layout = {"from": "LR/RL", "to": "TB", "applied": False, "reason": f"自动布局失败：{str(exc)[:160]}"}
                    finally:
                        for temp_path in (auto_source, auto_png):
                            try:
                                temp_path.unlink()
                            except OSError:
                                pass
            except (RenderFallback, subprocess.TimeoutExpired, OSError) as exc:
                fallback_reason = str(exc)[:300]
                if fallback != "pillow":
                    preflight_suggestion = str((static_preflight or {}).get("rewriteSuggestion") or "")
                    fail_reason = fallback_reason + (f"；{preflight_suggestion}" if preflight_suggestion else "")
                    failed.append(
                        item_result(
                            plan,
                            node,
                            "failed",
                            reason=fail_reason,
                            layoutPreflight=static_preflight,
                            rewriteSuggestion=preflight_suggestion,
                        )
                    )
                    warnings.append({"anchorId": anchor_id, "code": "render_failed", "message": fail_reason})
                    continue
                render_meta = render_placeholder_png(
                    str(plan.get("caption") or anchor_id),
                    source_path.read_text(encoding="utf-8"),
                    png_path,
                    fallback_reason,
                )
                engine = "pillow-fallback"
                status = "fallback"
                warnings.append(
                    {
                        "anchorId": anchor_id,
                        "code": "mermaid_fallback",
                        "message": f"mermaid 渲染降级 Pillow 占位图：{fallback_reason}",
                    }
                )
        else:
            text = source_path.read_text(encoding="utf-8")
            lines = text.splitlines()
            render_meta = render_terminal_png(lines, str(plan.get("caption") or anchor_id), png_path)
            engine = "pillow"
            status = "produced"
            for pattern in (r"\bTODO\b", r"\bxxx\b", r"待补充", r"示例命令"):
                if re.search(pattern, text, re.IGNORECASE):
                    warnings.append(
                        {
                            "anchorId": anchor_id,
                            "code": "terminal_placeholder",
                            "severity": "minor",
                            "message": f"终端源码含占位词（{pattern}），请替换为真实命令/输出",
                        }
                    )
                    break
        crop_info: dict[str, Any] | None = None
        # R2：Pillow fallback 占位图不做 bbox 裁切（不标记 cropped），仅浏览器 produced 图裁切
        if figure_type == "mermaid" and crop and status == "produced":
            crop_info = crop_mermaid_png(png_path)
        validation = validate_png(png_path)
        if not validation["ok"]:
            invalid_reason = f"PNG 校验失败：{validation}"
            if figure_type == "mermaid":
                metrics = render_meta.get("metrics") if isinstance(render_meta.get("metrics"), Mapping) else {}
                if metrics:
                    invalid_layout = mermaid_layout_check(
                        metrics,
                        png_width=validation["width"],
                        png_height=validation["height"],
                        content_width_cm=content_width_cm,
                        content_height_cm=content_height_cm,
                    )
                    for layout_warning in invalid_layout.get("warnings") or []:
                        if layout_warning.get("severity") in ("major", "minor"):
                            warnings.append(
                                {
                                    "anchorId": anchor_id,
                                    "code": layout_warning.get("code"),
                                    "severity": layout_warning.get("severity"),
                                    "message": layout_warning.get("message"),
                                }
                            )
                    if invalid_layout.get("warnings"):
                        invalid_reason += "；" + str(invalid_layout["warnings"][0].get("message") or "")
            preflight_suggestion = str((static_preflight or {}).get("rewriteSuggestion") or "")
            if preflight_suggestion:
                invalid_reason += "；" + preflight_suggestion
            failed.append(
                item_result(
                    plan,
                    node,
                    "failed",
                    reason=invalid_reason,
                    layoutPreflight=static_preflight,
                    rewriteSuggestion=preflight_suggestion,
                )
            )
            warnings.append({"anchorId": anchor_id, "code": "png_invalid", "message": invalid_reason})
            continue
        layout: dict[str, Any] | None = None
        if figure_type == "mermaid" and status == "produced":
            metrics = render_meta.get("metrics") if isinstance(render_meta.get("metrics"), Mapping) else {}
            layout = mermaid_layout_check(
                metrics,
                png_width=validation["width"],
                png_height=validation["height"],
                content_width_cm=content_width_cm,
                content_height_cm=content_height_cm,
            )
        elif figure_type == "terminal":
            layout = terminal_layout_check(render_meta)
            try:
                terminal_text = source_path.read_text(encoding="utf-8")
            except OSError:
                terminal_text = ""
            for pattern in (r"\bTODO\b", r"\bxxx\b", r"待补充", r"示例命令"):
                if terminal_text and re.search(pattern, terminal_text, re.IGNORECASE):
                    layout.setdefault("warnings", []).append(
                        {
                            "code": "terminal_placeholder",
                            "severity": "minor",
                            "message": f"终端源码含占位词（{pattern}），请替换为真实命令/输出",
                        }
                    )
                    break
        if auto_layout:
            if layout is None:
                layout = {}
            layout["autoLayout"] = auto_layout
        if figure_type == "mermaid" and status == "produced":
            try:
                mismatch = subtype_mismatch_message(
                    source_path.read_text(encoding="utf-8"),
                    str(plan.get("subtype") or ""),
                )
            except OSError:
                mismatch = ""
            if mismatch:
                if layout is None:
                    layout = {}
                layout.setdefault("warnings", []).append(
                    {"code": "figure_subtype_mismatch", "severity": "major", "message": mismatch}
                )
        if layout is not None and static_preflight:
            layout["staticPreflight"] = static_preflight
        if layout:
            for layout_warning in layout.get("warnings") or []:
                warnings.append(
                    {
                        "anchorId": anchor_id,
                        "code": layout_warning.get("code"),
                        "severity": layout_warning.get("severity"),
                        "message": layout_warning.get("message"),
                    }
                )
        png_sha = sha256_file(png_path)
        original_width = (crop_info or {}).get("originalWidth", validation["width"])
        original_height = (crop_info or {}).get("originalHeight", validation["height"])
        manifest_updates[anchor_id] = {
            "type": figure_type,
            "subtype": plan.get("subtype"),
            "chapterId": node.get("id"),
            "sourcePath": rel(project_dir_path, source_path),
            "sourceSha256": source_sha,
            "pngPath": rel(project_dir_path, png_path),
            "pngSha256": png_sha,
            "status": status,
            "engine": engine,
            "fallbackReason": fallback_reason,
            "renderedAt": paths.iso_now(),
            "width": validation["width"],
            "height": validation["height"],
            "originalWidth": original_width,
            "originalHeight": original_height,
            "cropped": bool((crop_info or {}).get("cropped")),
            "crop": crop_info or {},
            "dpi": validation.get("dpi"),
            "physicalWidthCm": validation.get("physicalWidthCm"),
            "physicalHeightCm": validation.get("physicalHeightCm"),
            "layout": layout or {},
            "layoutPreflight": static_preflight or {},
            "renderProfile": current_profile,
        }
        changed = True
        result = item_result(
            plan,
            node,
            status,
            resourcePath=rel(project_dir_path, png_path),
            sourcePath=rel(project_dir_path, source_path),
            engine=engine,
            width=validation["width"],
            height=validation["height"],
            originalWidth=original_width,
            originalHeight=original_height,
            cropped=bool((crop_info or {}).get("cropped")),
            dpi=validation.get("dpi"),
            physicalWidthCm=validation.get("physicalWidthCm"),
            physicalHeightCm=validation.get("physicalHeightCm"),
            layout=layout or {},
            layoutPreflight=static_preflight or {},
        )
        if fallback_reason:
            result["fallbackReason"] = fallback_reason
        rendered.append(result)
    if manifest_updates:
        # GAP：read-modify-write 加锁 + 合并最新 manifest，避免并行 writer 丢 anchor
        with jsonio.FileLock(manifest_path, timeout=jsonio.LOCK_TIMEOUT_SEC):
            latest: dict[str, Any] = {}
            if manifest_path.is_file():
                try:
                    loaded = jsonio.read_json(manifest_path)
                    if isinstance(loaded, Mapping):
                        latest = dict(loaded)
                except errors.BgError:
                    latest = {}
            anchors = dict(latest.get("anchors") or {}) if isinstance(latest.get("anchors"), Mapping) else {}
            anchors.update(manifest_updates)
            merged = {
                "schemaVersion": SCHEMA_VERSION,
                "packageId": target,
                "anchors": anchors,
                "generatedAt": paths.iso_now(),
            }
            # 测试钩子：在锁内放大临界区，验证并发写不丢 anchor
            delay_ms = os.environ.get("BG_RENDER_MANIFEST_DELAY_MS")
            if delay_ms:
                try:
                    time.sleep(min(float(delay_ms), 5000) / 1000.0)
                except (TypeError, ValueError):
                    pass
            jsonio.write_json_atomic(manifest_path, merged, lock=False)
            manifest = merged
        changed = True
    fallback_items = [item for item in rendered if isinstance(item, Mapping) and item.get("status") == "fallback"]
    render_fallback = bool(fallback_items)
    if render_fallback:
        warnings.append({"code": "render_fallback_summary", "message": f"渲染降级：{len(fallback_items)} 个图使用 Pillow 占位（属于降级产物，不是真实渲染）"})
    for residue in temp_residues:
        warnings.append(
            {
                "code": "render_temp_residue",
                "message": f"渲染临时目录未能删除（多为浏览器子进程仍占用文件，退出后由系统清理）：{residue.get('path')}",
                "path": residue.get("path"),
                "error": residue.get("error"),
            }
        )
    figure_index_synced = False
    figure_index_changed = False
    try:
        figure_index_synced, figure_index_changed = sync_outline_figure_index(package_dir, project_dir_path)
    except Exception:  # noqa: BLE001 - 同步失败不应让渲染失败
        figure_index_synced = False
        figure_index_changed = False
    return {
        "ok": True,
        "command": "render_resources",
        "projectId": project_doc.get("projectId"),
        "packageId": target,
        "packageDir": rel(project_dir_path, package_dir),
        "network": {"quota": network_quota, "disabled": network_quota == 0},
        "renderFallback": render_fallback,
        "fallbackCount": len(fallback_items),
        "figureIndexSynced": figure_index_synced,
        "figureIndexChanged": figure_index_changed,
        "markerChecks": marker_checks,
        "tempResidue": temp_residues,
        "rendered": rendered,
        "skipped": skipped,
        "failed": failed,
        "preflightWarnings": preflight_warnings,
        "warnings": warnings,
        "manifestPath": rel(project_dir_path, manifest_path),
        "manifestUpdated": changed,
        "crop": {
            "enabled": crop,
            "padding": CROP_PADDING,
            "dpi": TARGET_DPI,
            "maxWidth": CROP_MAX_WIDTH,
            "maxHeight": CROP_MAX_HEIGHT,
            "maxPhysicalWidthCm": MAX_PHYSICAL_WIDTH_CM,
            "maxPhysicalHeightCm": MAX_PHYSICAL_HEIGHT_CM,
            "whiteThreshold": CROP_WHITE_THRESHOLD,
            "renderProfileVersion": RENDER_PROFILE_VERSION,
        },
        "engine": {"node": find_node() or "", "mermaidLib": str(MERMAID_LIB) if MERMAID_LIB.is_file() else ""},
        "currentStage": state.get("currentStage"),
        "revision": state.get("revision"),
        "note": "正文 md 插入标记保持原样（不改 md/不内嵌 base64）；资源文件在 resources/<类型>/<anchorId>.*",
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = errors.CliParser(
        prog="bg_render.py",
        description="BidGenie F5-2 图表资源渲染：mermaid（Chrome/Edge headless+Pillow 降级）、terminal（Pillow）、network=0 跳过",
    )
    errors.add_common_args(parser)
    parser.add_argument("--workspace", help="工作区根绝对路径")
    parser.add_argument("--project", help="项目目录（绝对/相对）或 projectId（配合 --workspace）")
    parser.add_argument("--package", help="目标包 package-<N>")
    parser.add_argument("--anchor", help="只渲染指定 anchorId")
    parser.add_argument("--kind", choices=("mermaid", "terminal", "network", "table"), help="只渲染指定图表类型")
    parser.add_argument("--browser", default="auto", choices=("auto", "chrome", "edge", "none"), help="浏览器选择；none 强制 Pillow 降级")
    parser.add_argument("--fallback", default="pillow", choices=("pillow", "none"), help="mermaid 渲染失败降级策略")
    parser.add_argument("--force", action="store_true", help="忽略 manifest hash 重新渲染")
    parser.add_argument("--no-crop", action="store_true", help="关闭 mermaid PNG 自动裁切（默认裁切）")
    parser.add_argument("--selftest", action="store_true", help="运行脚本自检")
    return parser


def handle(args: argparse.Namespace) -> dict[str, Any]:
    if getattr(args, "selftest", False):
        return run_selftest()
    if not args.project:
        raise errors.BgError(errors.E_USAGE, "缺少 --project", hint="传入项目目录或 projectId")
    workspace, project_dir = state_lib.resolve_project_context(args.project, args.workspace)
    return render_resources(
        workspace=workspace,
        project_dir=project_dir,
        package_id=args.package,
        anchor=args.anchor,
        force=bool(args.force),
        browser=str(args.browser),
        fallback=str(args.fallback),
        kind_filter=args.kind,
        crop=not bool(getattr(args, "no_crop", False)),
    )


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------
def _build_selftest_project(base: Path) -> tuple[Path, Path, Path, dict[str, Any]]:
    workspace = base / "ws"
    for rel_dir in ("dsh/logs", "dsh/config", "dsh/bidders"):
        (workspace / rel_dir).mkdir(parents=True, exist_ok=True)
    jsonio.write_json_atomic(
        workspace / "dsh" / "registry.json",
        {
            "schemaVersion": "1.0",
            "workspaceRootFingerprint": paths.workspace_fingerprint(workspace),
            "currentBidderId": "",
            "bidders": [],
            "projects": [],
            "updatedAt": paths.iso_now(),
        },
    )
    project_dir = workspace / f"渲染自检项目-{paths.timestamp14()}-m6rr"
    project_dir.mkdir()
    now = paths.iso_now()
    project_id = "prj-20261111100000-m6rr"
    project = schema.initialize_project_document(
        project_id=project_id,
        bidder_ref={"bidderId": "bdr-20261111100000-m6rr", "dirName": "示例", "displayName": "示例", "snapshotAt": now},
        workspace_fingerprint=paths.workspace_fingerprint(workspace),
        now_iso=now,
        project_name="M6 渲染自检项目",
    )
    project["projectNo"] = "M6-RENDER-001"
    project["isSubcontracted"] = False
    project["packageCount"] = 1
    project["packagesToWrite"] = ["package-1"]
    jsonio.write_json_atomic(project_dir / "project.json", project)
    state = schema.initialize_state_document(project_id=project_id, now_iso=now)
    state["currentStage"] = "draft"
    state["currentScope"] = "package-1"
    state["currentPackage"] = "package-1"
    state["revision"] = 6
    state["completedStages"] = [{"stage": "draft", "scope": "package-1", "completedAt": now, "note": ""}]
    state_lib.write_state(project_dir, state)
    package_dir = project_dir / "packages" / f"package-1-{paths.timestamp14()}"
    package_dir.mkdir(parents=True)
    for rel_dir in (
        "chapters",
        "chapters/_results",
        "chapters/_outline",
        "reviews",
        "reviews/rounds",
        "resources/mermaid",
        "resources/terminal",
        "export",
    ):
        (package_dir / rel_dir).mkdir(parents=True, exist_ok=True)
    package_meta = {
        "schemaVersion": "1.0",
        "packageId": "package-1",
        "packageNo": 1,
        "packageName": "M6 渲染自检项目",
        "expectedWordCount": 50000,
        "figureQuota": {"table": 1, "mermaid": 1, "network": 0, "terminal": 1},
    }
    jsonio.write_json_atomic(package_dir / "package-meta.json", package_meta)
    import bg_outline_apply as outline_apply

    outline = outline_apply.normalize_outline(
        copy.deepcopy(outline_validate._golden_document()),  # noqa: SLF001 - 自检复用 golden 夹具
        package_meta={"expectedWordCount": 50000, "packageId": "package-1"},
        project_name="M6 渲染自检项目",
        package_id="package-1",
    )
    # 覆盖为三种图表 + 一张 table 的小规模图
    leaves = [node for node in outline_validate.iter_preorder(outline["chapters"]) if not node.get("children")]
    leaf = leaves[0]
    leaf["figurePlan"] = [
        {"anchorId": "fig-1-1-01", "type": "mermaid", "subtype": "flowchart", "purpose": "流程", "caption": "渲染流程", "status": "planned"},
        {"anchorId": "fig-1-1-02", "type": "terminal", "purpose": "命令", "caption": "巡检命令", "status": "planned"},
        {"anchorId": "fig-1-1-03", "type": "network", "purpose": "实景", "caption": "现场示意", "status": "planned"},
        {"anchorId": "fig-1-1-04", "type": "table", "purpose": "清单", "caption": "清单表", "status": "planned"},
        {"anchorId": "fig-1-1-05", "type": "mermaid", "subtype": "flowchart", "purpose": "并发测试", "caption": "并发渲染流程", "status": "planned"},
    ]
    leaf["insertAnchors"] = [
        {"anchorId": "fig-1-1-01", "positionHint": "章节末尾", "type": "mermaid"},
        {"anchorId": "fig-1-1-02", "positionHint": "章节末尾", "type": "terminal"},
        {"anchorId": "fig-1-1-05", "positionHint": "章节末尾", "type": "mermaid"},
    ]
    for node in leaves:
        if node is not leaf:
            node["figurePlan"] = []
            node["insertAnchors"] = []
    outline["stats"]["figurePlanned"] = {"table": 1, "mermaid": 1, "network": 1, "terminal": 1}
    outline["stats"]["figureQuota"] = {"table": 1, "mermaid": 1, "network": 0, "terminal": 1}
    outline["figureIndex"] = outline_validate.build_figure_index(outline)
    outline_apply.materialize_tree(outline, package_dir)
    jsonio.write_json_atomic(outline_validate.outline_path(package_dir), outline)
    chapter_path = package_dir / leaf["filePath"]
    chapter_path.write_text(
        chapter_path.read_text(encoding="utf-8")
        + "\n<!-- BG:FIGURE:fig-1-1-01 -->\n\n```mermaid\nflowchart TD\n  A[开始] --> B{检查}\n  B -->|通过| C[结束]\n  B -->|失败| D[处理]\n  D --> C\n```\n\n"
        + "<!-- BG:FIGURE:fig-1-1-02 -->\n\n```text\n$ systemctl status nginx\n● nginx.service - A high performance web server\n     Active: active (running)\n$ df -h\n/dev/sda1  100G  42G  58G  42% /\n```\n\n"
        + "<!-- BG:FIGURE:fig-1-1-05 -->\n\n```mermaid\nflowchart LR\n  A[并发A] --> B[并发B]\n  B --> C[完成]\n```\n\n"
        + "▼表清单表\n\n| 列 | 值 |\n|---|---|\n| a | b |\n",
        encoding="utf-8",
        newline="\n",
    )
    return workspace, project_dir, package_dir, outline


def run_selftest() -> dict[str, Any]:
    from PIL import Image

    checks: list[str] = []
    # P2-9：.mmd 首行 BOM 不应导致 subtype 误报
    if mermaid_source_type("\ufeffflowchart TB\nA-->B") != "flowchart":
        raise AssertionError("mermaid 首行 BOM 未剥离")
    if subtype_mismatch_message("\ufeffflowchart TB\nA-->B", "flowchart"):
        raise AssertionError("BOM 触发 figure_subtype_mismatch 误报")
    checks.append("bom_subtype")
    # N-02：渲染前静态预判（节点/判定/回边/长标签）要能给出可执行建议
    preflight_source = (
        "flowchart LR\n"
        "  A[开始节点] --> B{判定一}\n  B -->|通过| C[处理步骤一]\n  C --> D{判定二}\n"
        "  D -->|通过| E[处理步骤二]\n  E --> F{判定三}\n  F -->|通过| G[处理步骤三]\n"
        "  G --> H{判定四}\n  H -->|通过| I[处理步骤四]\n  I --> J[处理步骤五]\n  J --> K[处理步骤六]\n  K --> L[结束节点]\n"
        "  L --> A\n  L --> C\n"
    )
    preflight = mermaid_static_preflight(preflight_source)
    preflight_codes = {item["code"] for item in preflight.get("warnings") or []}
    if (
        preflight.get("nodeCount") != 12
        or preflight.get("decisionCount") != 4
        or preflight.get("returnEdges") < 1
        or "preflight_too_many_nodes" not in preflight_codes
        or "preflight_long_lr_chain" not in preflight_codes
        or not preflight.get("rewriteSuggestion")
    ):
        raise AssertionError(f"mermaid 静态预判不正确：{preflight}")
    checks.append("mermaid_static_preflight")
    # R-12：TB 近线性链（7 节点/1 判定/0 回边）真实渲染高宽比 3.94，预判必须提前拦；
    # 有并列分支（单层 2 节点）或 5 节点长标签时不应误报。
    tb_linear = (
        "flowchart TB\n"
        "  A[放样与基础处理] --> B[立柱安装校正]\n  B --> C[护栏拼装与线形调整]\n"
        "  C --> D{自检是否合格}\n  D -->|合格| E[报验移交]\n  E --> F[资料归档]\n  F --> G[交付确认]\n"
    )
    tb_preflight = mermaid_static_preflight(tb_linear)
    tb_codes = {item["code"] for item in tb_preflight.get("warnings") or []}
    if "preflight_tall_tb_chain" not in tb_codes or (tb_preflight.get("estimatedAspectTall") or 0) <= 3.0:
        raise AssertionError(f"TB 近线性链未预判超高：{tb_preflight}")
    tb_branched = (
        "flowchart TB\n  A[开始] --> B[步骤一]\n  B --> C[步骤二]\n  C --> D{判定}\n"
        "  D -->|合格| E[入库标识]\n  D -->|不合格| F[隔离退换]\n  F --> B\n  E --> G[放行移交]\n"
    )
    if any(item["code"] == "preflight_tall_tb_chain" for item in mermaid_static_preflight(tb_branched).get("warnings") or []):
        raise AssertionError("有并列分支的 TB 链被误报超高")
    tb_five = (
        "flowchart TB\n  A[放样与基础处理] --> B[立柱安装校正]\n  B --> C[护栏拼装与线形调整]\n"
        "  C --> D{自检是否合格}\n  D -->|不合格| C\n  D -->|合格| E[报验移交]\n"
    )
    if any(item["code"] == "preflight_tall_tb_chain" for item in mermaid_static_preflight(tb_five).get("warnings") or []):
        raise AssertionError("5 节点 TB 图被误报超高")
    checks.append("mermaid_preflight_tb_chain")
    tmp = tempdir.mkdtemp(prefix="bidgenie-render-selftest-")
    try:
        workspace, project_dir, package_dir, outline = _build_selftest_project(tmp)
        first = render_resources(workspace=workspace, project_dir=project_dir, browser="auto")
        rendered = {item["anchorId"]: item for item in first["rendered"]}
        skipped = {item["anchorId"]: item for item in first["skipped"]}
        # P1-4：table 不写 BG:FIGURE，渲染不得因缺标记报 warning；table 应被跳过（无需 png）。
        table_warnings = [item for item in first["warnings"] if item.get("anchorId") == "fig-1-1-04"]
        if table_warnings:
            raise AssertionError(f"table 不应产生渲染 warning：{table_warnings}")
        if first.get("markerChecks", {}).get("tableSkipped") != 1:
            raise AssertionError(f"markerChecks 未统计 table 跳过：{first.get('markerChecks')}")
        if skipped.get("fig-1-1-04", {}).get("markerExpected") is not False:
            raise AssertionError(f"table 跳过原因未标注 markerExpected=false：{skipped.get('fig-1-1-04')}")
        # P1-4：本次渲染的私有临时目录（含浏览器 scoped_dir*/HeadlessChrome*）必须清理干净。
        if first.get("tempResidue"):
            raise AssertionError(f"渲染留下临时目录残留：{first['tempResidue']}")
        checks.append("table_no_marker_warning")
        checks.append("temp_cleanup")
        # N6：render 结束后 figureIndex 应同步为 done（mermaid/terminal 看资源、table 看 ▼表）
        synced_outline = jsonio.read_json(outline_validate.outline_path(package_dir))
        synced_status = {str(item.get("anchorId")): str(item.get("status")) for item in synced_outline.get("figureIndex") or []}
        if any(synced_status.get(anchor) != "done" for anchor in ("fig-1-1-01", "fig-1-1-02", "fig-1-1-04")):
            raise AssertionError(f"figureIndex 未同步 done：{synced_status}")
        if not first.get("figureIndexSynced"):
            raise AssertionError("render 结果未标记 figureIndexSynced")
        checks.append("figure_index_synced")
        if "fig-1-1-01" not in rendered or rendered["fig-1-1-01"]["status"] not in ("produced", "fallback"):
            raise AssertionError(f"mermaid 未生成：{first['rendered']} {first['warnings']}")
        mermaid_png = project_dir / rendered["fig-1-1-01"]["resourcePath"]
        if not mermaid_png.is_file() or not validate_png(mermaid_png)["ok"]:
            raise AssertionError("mermaid png 无效")
        mermaid_mmd = project_dir / rendered["fig-1-1-01"]["sourcePath"]
        if not mermaid_mmd.is_file():
            raise AssertionError("mermaid .mmd 未落盘")
        if "fig-1-1-02" not in rendered or not (project_dir / rendered["fig-1-1-02"]["resourcePath"]).is_file():
            raise AssertionError("terminal 未生成")
        mermaid_info = rendered["fig-1-1-01"]
        mermaid_fallback = mermaid_info.get("status") == "fallback"
        if mermaid_fallback:
            # 浏览器属于可选组件：没有 Chrome/Edge，或 headless 截图不可用时，
            # mermaid 会降级为 Pillow 占位图（由 env-check 的 browser_renderer 单独报告）。
            # 必过项 scripts_integrity 不应因此失败。
            if mermaid_info.get("cropped") is not False:
                raise AssertionError(f"fallback 不应标记 cropped：{mermaid_info}")
            if not any(item.get("code") == "mermaid_fallback" for item in first["warnings"]):
                raise AssertionError(f"fallback 未产生 warning：{first['warnings']}")
        else:
            if not mermaid_info.get("cropped") or mermaid_info.get("originalWidth", 0) <= mermaid_info.get("width", 0):
                raise AssertionError(f"mermaid 未按内容裁切：{mermaid_info}")
            if mermaid_info.get("width", 0) > CROP_MAX_WIDTH or mermaid_info.get("height", 0) > CROP_MAX_HEIGHT:
                raise AssertionError(f"mermaid 裁切后超出最大宽高：{mermaid_info}")
            with Image.open(mermaid_png) as final_image:
                content_bbox = image_content_bbox(mermaid_png)
                if content_bbox is None:
                    raise AssertionError("裁切后无内容 bbox")
                left_margin, top_margin = content_bbox[0], content_bbox[1]
                right_margin = final_image.size[0] - content_bbox[2]
                bottom_margin = final_image.size[1] - content_bbox[3]
                if min(left_margin, top_margin, right_margin, bottom_margin) > CROP_PADDING + 2:
                    raise AssertionError(f"裁切 padding 过大：{left_margin}/{top_margin}/{right_margin}/{bottom_margin}")
        manifest = jsonio.read_json(package_dir / MANIFEST_FILE)
        anchor_meta = (manifest.get("anchors") or {}).get("fig-1-1-01") or {}
        if anchor_meta.get("originalWidth") != mermaid_info.get("originalWidth") or anchor_meta.get("width") != mermaid_info.get("width"):
            raise AssertionError(f"manifest 未记录原/裁尺寸：{anchor_meta}")
        if anchor_meta.get("dpi") != TARGET_DPI or anchor_meta.get("physicalWidthCm", 999) > MAX_PHYSICAL_WIDTH_CM or anchor_meta.get("physicalHeightCm", 999) > MAX_PHYSICAL_HEIGHT_CM:
            raise AssertionError(f"manifest DPI/物理尺寸不正确：{anchor_meta}")
        if anchor_meta.get("renderProfile", {}).get("version") != RENDER_PROFILE_VERSION:
            raise AssertionError(f"manifest 缺少 renderProfile 缓存版本：{anchor_meta.get('renderProfile')}")
        checks.append("mermaid_fallback" if mermaid_fallback else "crop")
        # R1：超高图按 A4 物理高度限高（120dpi 下 1166px），并写 DPI 120
        tall_path = tmp / "tall-mermaid.png"
        from PIL import ImageDraw as _ImageDraw

        tall = Image.new("RGB", (2400, 5000), (255, 255, 255))
        tall_draw = _ImageDraw.Draw(tall)
        tall_draw.rectangle([100, 100, 900, 4900], outline=(0, 0, 0), width=4)
        tall.save(tall_path)
        tall_info = crop_mermaid_png(tall_path)
        if tall_info["height"] > CROP_MAX_HEIGHT or tall_info["physicalHeightCm"] > MAX_PHYSICAL_HEIGHT_CM or not tall_info["resizedToMax"]:
            raise AssertionError(f"超高图未按物理高度限高：{tall_info}")
        with Image.open(tall_path) as tall_image:
            dpi = tall_image.info.get("dpi")
            if not isinstance(dpi, tuple) or round(float(dpi[0])) != TARGET_DPI:
                raise AssertionError(f"裁切后 PNG 未写 DPI {TARGET_DPI}：{dpi}")
        checks.append("dpi_physical_limit")
        terminal_meta = (jsonio.read_json(package_dir / MANIFEST_FILE).get("anchors") or {}).get("fig-1-1-02") or {}
        if terminal_meta.get("cropped") or terminal_meta.get("width") != rendered["fig-1-1-02"]["width"]:
            raise AssertionError(f"terminal 不应裁切：{terminal_meta}")
        terminal_txt = project_dir / rendered["fig-1-1-02"]["sourcePath"]
        if not terminal_txt.is_file() or "systemctl" not in terminal_txt.read_text(encoding="utf-8"):
            raise AssertionError("terminal .txt 未提取")
        if "fig-1-1-03" in rendered or skipped.get("fig-1-1-03", {}).get("status") != "network_disabled":
            raise AssertionError(f"network=0 应跳过：{first['skipped']}")
        checks.append("render")
        manifest_path = package_dir / MANIFEST_FILE
        if not manifest_path.is_file():
            raise AssertionError("render-manifest.json 未写")
        chapter_before = (package_dir / outline["chapters"][0]["children"][0]["filePath"]).read_text(encoding="utf-8")
        if "data:image" in chapter_before or "![" in chapter_before:
            raise AssertionError("正文 md 不应内嵌 base64/图片链接")
        checks.append("markers_preserved")
        second = render_resources(workspace=workspace, project_dir=project_dir, browser="auto")
        second_skipped = {item["anchorId"] for item in second["skipped"]}
        second_rendered = {item["anchorId"] for item in second["rendered"]}
        if mermaid_fallback:
            # fallback 图不做缓存命中（每次都重新降级），terminal 图仍按 hash 跳过
            if "fig-1-1-02" not in second_skipped or "fig-1-1-01" not in second_rendered:
                raise AssertionError(f"fallback 二次渲染不正确：{second['skipped']} {second['rendered']}")
        elif not {"fig-1-1-01", "fig-1-1-02"} <= second_skipped:
            raise AssertionError(f"二次渲染未按 hash 跳过：{second['skipped']} {second['rendered']}")
        checks.append("idempotent")
        fallback = render_resources(
            workspace=workspace, project_dir=project_dir, browser="none", fallback="pillow", force=True
        )
        fallback_item = next((item for item in fallback["rendered"] if item["anchorId"] == "fig-1-1-01"), None)
        if not fallback_item or fallback_item["status"] != "fallback" or not (project_dir / fallback_item["resourcePath"]).is_file():
            raise AssertionError(f"缺浏览器未降级 Pillow：{fallback}")
        if not any(item.get("code") == "mermaid_fallback" for item in fallback["warnings"]):
            raise AssertionError("降级未产生 warning")
        # R2：fallback 占位图不标记 cropped
        if fallback_item.get("cropped") is not False:
            raise AssertionError(f"fallback 不应标记 cropped：{fallback_item}")
        fallback_manifest = jsonio.read_json(package_dir / MANIFEST_FILE)
        fallback_meta = (fallback_manifest.get("anchors") or {}).get("fig-1-1-01") or {}
        if fallback_meta.get("cropped") is not False:
            raise AssertionError(f"fallback manifest 不应标记 cropped：{fallback_meta}")
        checks.append("fallback")
        single = render_resources(
            workspace=workspace, project_dir=project_dir, anchor="fig-1-1-02", force=True, browser="auto"
        )
        if [item["anchorId"] for item in single["rendered"]] != ["fig-1-1-02"]:
            raise AssertionError(f"--anchor 过滤不正确：{single['rendered']}")
        checks.append("anchor_filter")
        # 反向检查：P1-4 只对 table 豁免；mermaid 缺 BG:FIGURE 仍必须报 warning。
        marker_leaf = next(
            node
            for node in outline_validate.iter_preorder(outline.get("chapters") or [])
            if any(
                isinstance(plan, Mapping) and plan.get("anchorId") == "fig-1-1-01"
                for plan in node.get("figurePlan") or []
            )
        )
        marker_chapter = package_dir / str(marker_leaf.get("filePath"))
        original_markdown = marker_chapter.read_text(encoding="utf-8")
        marker_chapter.write_text(
            original_markdown.replace("<!-- BG:FIGURE:fig-1-1-01 -->", ""),
            encoding="utf-8",
            newline="\n",
        )
        try:
            missing_marker = render_resources(
                workspace=workspace, project_dir=project_dir, anchor="fig-1-1-01", force=True, browser="auto"
            )
        finally:
            marker_chapter.write_text(original_markdown, encoding="utf-8", newline="\n")
        if not any(
            item.get("code") == "figure_marker_missing" and item.get("anchorId") == "fig-1-1-01"
            for item in missing_marker["warnings"]
        ):
            raise AssertionError(f"mermaid 缺标记未报 warning：{missing_marker['warnings']}")
        checks.append("non_table_marker_required")
        return {"ok": True, "selftest": {"script": "bg_render.py", "checks": checks}}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# copy 在函数内导入，避免顶部污染
import copy  # noqa: E402

def main(argv: Sequence[str] | None = None) -> int:
    return errors.run_cli(
        argv,
        parser=build_parser(),
        handler=handle,
        script_name="bg_render.py",
    )


if __name__ == "__main__":
    sys.exit(main())
