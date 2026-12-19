#!/usr/bin/env python3
"""BidGenie 环境修复：--plan / --apply / --verify / --rollback / --selftest。

红线：
- 只执行 env-actions.json 中 mode=auto 的白名单动作；
- pip 以参数列表调用（不拼接 shell），先装到 ``<target>.new``，逐 import 验证，
  原子替换并把旧目录备份 ``.broken-<ts>``；
- 多个动作一起安装时按动作分别验证：只要有一个动作导入通过就提交 staging，
  失败动作写入 ``partial``/``failedActions``，避免某个可选组件（如 pywin32）
  把已装好的 PDF 组件一起丢掉；
- 写入仅 data pylibs、``dsh/logs``、``dsh/locks``、env-check.json（通过 bg_env_check）；
- 不修改 DSH bundled python site-packages。
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

_VENDOR = Path(__file__).resolve().parent
_PLUGIN_ROOT = _VENDOR.parent
for _entry in (str(_VENDOR), str(_PLUGIN_ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from _lib import deps, errors, jsonio, paths, tempdir  # noqa: E402

SCHEMA_VERSION = "1.0"
ACTIONS_FILE = _VENDOR / "env-actions.json"
ENV_CHECK_SCRIPT = _VENDOR / "bg_env_check.py"
LOCK_REL = "dsh/locks/env-repair.lock"
LOG_DIR_REL = "dsh/logs"
ENV_CHECK_REL = "dsh/config/env-check.json"


def load_actions() -> dict[str, Any]:
    document = jsonio.read_json(ACTIONS_FILE)
    if not isinstance(document, dict):
        raise errors.BgError(errors.E_SCHEMA_INVALID, "env-actions.json 必须是对象")
    return document


def repair_target() -> Path:
    raw = os.environ.get("BIDGENIE_PYLIBS")
    if isinstance(raw, str) and raw.strip():
        return Path(raw.strip()).expanduser().resolve()
    return deps.data_pylibs_dir()


def _current_report(workspace: Path) -> dict[str, Any]:
    env_path = workspace / ENV_CHECK_REL
    if not env_path.is_file():
        return {"items": [], "status": "not-run"}
    document = jsonio.read_json(env_path)
    import bg_env_check

    checklist = bg_env_check.load_checklist()
    return bg_env_check.build_report(workspace, checklist, document, command="env_repair_plan")


def _failed_items(report: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for item in report.get("items") or []:
        if isinstance(item, Mapping) and item.get("status") == "failed":
            result[str(item.get("id"))] = dict(item.get("detail") or {})
    return result


def plan_repair(
    workspace: str | Path,
    *,
    report: Mapping[str, Any] | None = None,
    pip: Sequence[str] | None = None,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    ws = paths.normalize_workspace(workspace)
    actions_doc = load_actions()
    if config is None:
        config_loaded, config_error = _load_repair_config()
    else:
        config_loaded, config_error = dict(config), ""
    candidates = _pip_index_candidates(actions_doc, pip=pip, config=config_loaded)
    current = dict(report) if report is not None else _current_report(ws)
    failed = _failed_items(current)
    groups: dict[str, list[dict[str, Any]]] = {"auto": [], "assisted": [], "manual": [], "pluginDefect": []}
    claimed: set[str] = set()
    for action in actions_doc.get("actions") or []:
        if not isinstance(action, Mapping) or str(action.get("mode") or "") != "auto":
            continue
        matched = [item for item in action.get("items") or [] if str(item) in failed]
        if not matched:
            continue
        claimed.update(str(item) for item in matched)
        groups["auto"].append(
            {
                "id": action.get("id"),
                "mode": "auto",
                "items": matched,
                "why": action.get("why"),
                "downloadMB": action.get("downloadMB", 0),
                "writes": action.get("writes") or [],
                "packages": action.get("packages") or [],
                "verifyImports": action.get("verifyImports") or [],
            }
        )
    for item_id, detail in failed.items():
        if item_id in claimed:
            continue
        remediable = str(detail.get("remediable") or "")
        entry = {"id": item_id, "cause": detail.get("cause"), "causeDetail": detail.get("causeDetail"), "why": detail.get("why") or "见 causeDetail"}
        if remediable == "assisted":
            groups["assisted"].append(entry)
        elif remediable == "plugin_defect":
            groups["pluginDefect"].append(entry)
        else:
            groups["manual"].append(entry)
    return {
        "ok": True,
        "command": "env_repair_plan",
        "workspace": str(ws),
        "target": str(repair_target()),
        "status": "ready" if failed else "nothing-to-repair",
        "failedItems": sorted(failed),
        "groups": groups,
        "counts": {key: len(value) for key, value in groups.items()},
        "actionsFile": paths.rel_posix(_PLUGIN_ROOT, ACTIONS_FILE),
        "rootCause": current.get("rootCause"),
        "installHint": current.get("installHint") or "",
        "candidates": candidates,
        "mirrors": [{"id": entry["id"], "label": entry["label"], "url": entry["url"]} for entry in _mirror_entries(actions_doc, config_loaded)],
        "probe": dict(actions_doc.get("probe") or {}) | (dict(config_loaded.get("probe") or {}) if isinstance(config_loaded.get("probe"), Mapping) else {}),
        "timeouts": {
            "totalSeconds": _configured_total_timeout(actions_doc, config_loaded),
            "perSourceMinSeconds": float((actions_doc.get("timeouts") or {}).get("perSourceMinSeconds") or 60),
            "perSourceMaxSeconds": float((actions_doc.get("timeouts") or {}).get("perSourceMaxSeconds") or 900),
        },
        "configPath": str(repair_config_path()),
        "configError": config_error,
        "wheelsDir": str(_wheels_download_dir()),
        "offlineWheelsDir": str(_wheels_download_dir()),
        "offlineWheelsReady": bool(_offline_wheels_dirs()),
    }


def _resolve_actions(actions_doc: Mapping[str, Any], item_ids: Sequence[str]) -> list[dict[str, Any]]:
    requested = {str(item) for item in item_ids}
    actions = [dict(action) for action in actions_doc.get("actions") or [] if isinstance(action, Mapping)]
    matched = [action for action in actions if requested.intersection(str(item) for item in action.get("items") or [])]
    if not matched:
        raise errors.BgError(errors.E_USAGE, f"没有可自动修复的动作覆盖：{', '.join(sorted(requested))}", hint="先运行 --plan 查看 auto/manual/pluginDefect 分组", detail={"items": sorted(requested)})
    non_auto = [action for action in matched if str(action.get("mode") or "") != "auto"]
    if non_auto:
        raise errors.BgError(errors.E_USAGE, "只允许白名单 auto 动作", detail={"actions": [action.get("id") for action in non_auto]})
    return matched


def _log_path(workspace: Path, job_id: str) -> Path:
    directory = workspace / LOG_DIR_REL
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"env-repair-{job_id}.jsonl"


def _append_log(log_path: Path, job_id: str, event: str, **detail: Any) -> None:
    payload = {"at": paths.iso_now(), "jobId": job_id, "event": event, **detail}
    with log_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


#: 自检子进程必须按运行时同一套规则挂载 pylibs：只设 ``PYTHONPATH`` 时
#: ``win32com`` 能找到包，但 ``pywintypes*.dll`` 不在 DLL 搜索路径，pywin32 会被
#: 误判为导入失败（见 env-repair 日志 2026-11-19）。
_PROBE_CODE = """\
import sys
sys.path.insert(0, sys.argv[1])
from _lib import deps
deps.ensure_dependency_path(base=sys.argv[2])
import importlib
for name in sys.argv[3:]:
    try:
        importlib.import_module(name)
        print(name + "=ok")
    except Exception as exc:
        print(name + "=" + type(exc).__name__ + ": " + str(exc).replace(chr(10), chr(32)))
"""


def _import_probe(imports: Sequence[str], staging: Path) -> dict[str, dict[str, str]]:
    env = {**os.environ, "BIDGENIE_PYLIBS": str(staging), "PYTHONPATH": str(staging)}
    completed = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", _PROBE_CODE, str(_VENDOR), str(staging), *imports],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        env=env,
        cwd=str(_PLUGIN_ROOT),
    )
    result: dict[str, dict[str, str]] = {}
    for line in (completed.stdout or "").splitlines():
        if "=" not in line:
            continue
        name, value = line.split("=", 1)
        result[name] = {"status": "ok" if value == "ok" else "failed", "detail": value}
    return result


def _run_env_check(workspace: Path, item_ids: Sequence[str]) -> dict[str, Any]:
    command = [sys.executable, "-X", "utf8", str(ENV_CHECK_SCRIPT), "--apply", "--workspace", str(workspace), "--json"]
    for item_id in item_ids:
        command.extend(["--item", item_id])
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, cwd=str(_PLUGIN_ROOT), env={**os.environ, "BIDGENIE_SKIP_ENV_REFRESH": "1"})
    payload = None
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        payload = None
    return {"exitCode": completed.returncode, "payload": payload, "stdoutTail": (completed.stdout or "")[-1000:], "stderrTail": (completed.stderr or "")[-1000:]}


#: 默认总预算（秒）：脚本 19min、宿主 20min、客户端 21min，逐层各留 1min 余量。
DEFAULT_TOTAL_TIMEOUT = 1140.0
DEFAULT_LOCK_TIMEOUT = 15.0
DEFAULT_MIN_KBPS = 60.0
DEFAULT_PROBE_BYTES = 1048576
DEFAULT_PROBE_TIMEOUT = 8.0
PYPI_INDEX = "https://pypi.org/simple"


#: pip 失败按原因归类：网络不可达 / 镜像拒绝（403/401）/ 未返回版本 / 版本不匹配 / 其它。
_PIP_NETWORK_RE = re.compile(
    r"NewConnectionError|Failed to establish a new connection|Name or service not known|getaddrinfo|"
    r"Temporary failure in name resolution|No route to host|Network is unreachable|"
    r"Connection (?:refused|reset|aborted|timed out)|ReadTimeout|ConnectTimeout|ProxyError|SSLError|"
    r"CERTIFICATE_VERIFY_FAILED|IncompleteRead|RemoteDisconnected|EOF occurred|"
    r"WinError 100(?:51|54|60|61|64|65)|WSAETIMEDOUT|The handshake operation timed out",
    re.IGNORECASE,
)
_PIP_VERSION_RE = re.compile(r"Could not find a version|No matching distribution|from versions:", re.IGNORECASE)
_PIP_BLOCKED_RE = re.compile(r"403 Client Error|401 Client Error|Forbidden|Could not fetch URL", re.IGNORECASE)


def _classify_pip_failure(stderr: str, index_url: str = "") -> dict[str, Any]:
    """pip 失败按原因归类：403/401（镜像拒绝）/ 网络 / 未返回版本 / 版本不匹配 / 其它。

    -vv 会输出 ``403 Client Error`` / ``Status code 403``，必须优先识别为 ``blocked``；
    否则会落到 ``from versions: none`` 兜底分支，被误报成 unreachable。
    """
    text = stderr or ""
    first = ""
    for line in text.splitlines():
        if line.strip().startswith("ERROR:"):
            first = line.strip()
            break
    if not first:
        for line in text.splitlines():
            if line.strip():
                first = line.strip()
                break
    status_match = re.search(r"(\d{3})\s+Client Error", text) or re.search(r"Status code\s+(\d{3})", text)
    if status_match:
        code = int(status_match.group(1))
        if code >= 400:
            source = index_url or "pip 源"
            return {
                "kind": "blocked",
                "statusCode": code,
                "message": f"镜像返回 {code}（可能限流/封 pip UA）：{source}",
            }
    if _PIP_NETWORK_RE.search(text):
        return {"kind": "network", "message": first or "无法连接 pip 源"}
    if _PIP_BLOCKED_RE.search(text):
        return {"kind": "blocked", "message": first or "镜像拒绝访问"}
    if re.search(r"from versions:\s*none", text, re.IGNORECASE):
        return {"kind": "unreachable", "message": first or "镜像未返回任何版本"}
    if _PIP_VERSION_RE.search(text):
        return {"kind": "version", "message": first or "没有可用版本"}
    return {"kind": "other", "message": first or "pip 安装失败"}


def _normalize_index_url(url: str) -> str:
    return str(url or "").strip().rstrip("/").lower()


def _effective_pip_index(pip: Sequence[str] | None, *, pip_config: str | None = None) -> str:
    """本机 pip 实际使用的索引（PIP_INDEX_URL → pip 配置 → pypi.org）。"""
    if pip_config is not None:
        return str(pip_config)
    env_url = os.environ.get("PIP_INDEX_URL")
    if env_url:
        return str(env_url)
    if pip:
        try:
            completed = subprocess.run(
                [*pip, "config", "list"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            match = re.search(r"global\.index-url\s*=\s*['\"]([^'\"]+)['\"]", completed.stdout or "")
            if match:
                return match.group(1)
        except Exception:  # noqa: BLE001 - 读不到配置就按官方源估算
            pass
    return PYPI_INDEX


def repair_config_path() -> Path:
    """用户配置文件：``<DSH_HOME>/data/bidgenie/config.json``（env 需重启 DSH，配置文件是给面板用户的）。"""
    override = os.environ.get("BIDGENIE_REPAIR_CONFIG") or ""
    if override.strip():
        return Path(override.strip()).expanduser().resolve()
    return deps.dsh_home() / "data" / "bidgenie" / "config.json"


def _load_repair_config() -> tuple[dict[str, Any], str]:
    path = repair_config_path()
    if not path.is_file():
        return {}, ""
    try:
        document = jsonio.read_json(path)
    except errors.BgError as exc:
        return {}, f"配置文件无法解析：{exc.message}"
    if not isinstance(document, Mapping):
        return {}, "config.json 必须是 JSON 对象"
    return dict(document), ""


def _configured_total_timeout(actions_doc: Mapping[str, Any], config: Mapping[str, Any] | None = None) -> float:
    raw = (config or {}).get("totalTimeoutSeconds")
    if raw is None:
        raw = (actions_doc.get("timeouts") or {}).get("totalSeconds")
    try:
        value = float(raw) if raw is not None else DEFAULT_TOTAL_TIMEOUT
    except (TypeError, ValueError):
        value = DEFAULT_TOTAL_TIMEOUT
    return value if value > 0 else DEFAULT_TOTAL_TIMEOUT


def _mirror_entries(actions_doc: Mapping[str, Any], config: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """镜像表：config.mirrors（可覆盖）→ env-actions.mirrors → fallbackIndexUrls。PyPI 永远排最后。"""
    raw = (config or {}).get("mirrors") or actions_doc.get("mirrors")
    if not raw:
        raw = [{"url": url} for url in actions_doc.get("fallbackIndexUrls") or []]
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw or []):
        label = ""
        mid = ""
        if isinstance(item, str):
            url = item
        elif isinstance(item, Mapping):
            url = str(item.get("url") or item.get("indexUrl") or "")
            mid = str(item.get("id") or "")
            label = str(item.get("label") or "")
        else:
            continue
        key = _normalize_index_url(url)
        if not key or key in seen:
            continue
        seen.add(key)
        entries.append(
            {
                "id": mid or f"mirror-{index + 1}",
                "label": label or mid or f"mirror-{index + 1}",
                "url": str(url).strip(),
                "pypi": key == _normalize_index_url(PYPI_INDEX),
            }
        )
    non_pypi = [entry for entry in entries if not entry["pypi"]]
    pypi = [entry for entry in entries if entry["pypi"]] or [
        {"id": "pypi", "label": "PyPI 官方", "url": PYPI_INDEX, "pypi": True}
    ]
    return non_pypi + pypi


def _pip_index_candidates(
    actions_doc: Mapping[str, Any],
    *,
    pip: Sequence[str] | None = None,
    config: Mapping[str, Any] | None = None,
    index_url: str | None = None,
    pip_config: str | None = None,
) -> list[dict[str, Any]]:
    """候选源顺序（P0-1）：显式配置优先，自动镜像随后，PyPI 官方永远最后。

    显式 = `--index-url` → `BIDGENIE_PIP_INDEX_URL` → `PIP_INDEX_URL` → config.json
    `pipIndexUrls` → 本机 pip 配置（非 pypi.org）。自动 = env-actions/config 的镜像表。
    """
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(source: str, url: Any, *, explicit: bool = False, label: str = "") -> None:
        text = str(url or "").strip()
        key = _normalize_index_url(text)
        if not key or key in seen:
            return
        seen.add(key)
        candidates.append({"source": source, "indexUrl": text, "explicit": bool(explicit), "label": label})

    for part in re.split(r"[,;\s]+", str(index_url or "")):
        if part.strip():
            add("arg:--index-url", part, explicit=True, label="--index-url")
    for part in re.split(r"[,;\s]+", os.environ.get("BIDGENIE_PIP_INDEX_URL") or ""):
        if part.strip():
            add("env:BIDGENIE_PIP_INDEX_URL", part, explicit=True, label="BIDGENIE_PIP_INDEX_URL")
    for part in re.split(r"[,;\s]+", os.environ.get("PIP_INDEX_URL") or ""):
        if part.strip() and _normalize_index_url(part) != _normalize_index_url(PYPI_INDEX):
            add("env:PIP_INDEX_URL", part, explicit=True, label="PIP_INDEX_URL")
    raw_config = (config or {}).get("pipIndexUrls") or (config or {}).get("pipIndexUrl") or []
    if isinstance(raw_config, str):
        raw_config = [raw_config]
    for item in raw_config:
        if isinstance(item, Mapping):
            add("config:pipIndexUrls", item.get("url") or item.get("indexUrl"), explicit=True, label=str(item.get("label") or "config.json"))
        else:
            add("config:pipIndexUrls", item, explicit=True, label="config.json")
    effective = _effective_pip_index(pip, pip_config=pip_config)
    if _normalize_index_url(effective) != _normalize_index_url(PYPI_INDEX):
        add("pip-config", effective, explicit=True, label="本机 pip 配置")
    for entry in _mirror_entries(actions_doc, config):
        if entry["pypi"]:
            continue
        add(f"mirror:{entry['id']}", entry["url"], explicit=False, label=entry["label"])
    add("mirror:pypi", PYPI_INDEX, explicit=False, label="PyPI 官方")
    return candidates


def _order_candidates_with_probe(
    candidates: Sequence[Mapping[str, Any]],
    probe_results: Sequence[Mapping[str, Any]],
    *,
    min_kbps: float = DEFAULT_MIN_KBPS,
) -> list[dict[str, Any]]:
    """按实测速度排序自动镜像（P0-2）；显式源保持原顺序；慢源/不可达源标 skipped。

    规则：显式源不跳过、顺序不变；自动镜像里 healthy 按速度降序（PyPI 最后），
    slow / blocked / unreachable 标 skipped，不再占用预算；未探测到的源放 healthy 之后。
    """
    by_url = {_normalize_index_url(str(item.get("indexUrl") or item.get("url") or "")): item for item in probe_results}
    explicit: list[dict[str, Any]] = []
    auto: list[dict[str, Any]] = []
    for candidate in candidates:
        entry = dict(candidate)
        result = by_url.get(_normalize_index_url(str(entry.get("indexUrl") or "")))
        if result:
            entry["kbPerSec"] = result.get("kbPerSec")
            entry["probeStatus"] = result.get("status")
            entry["probeError"] = result.get("error") or ""
            entry["probeStatusCode"] = result.get("statusCode")
        (explicit if entry.get("explicit") else auto).append(entry)

    healthy: list[dict[str, Any]] = []
    unknown: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for entry in auto:
        status = str(entry.get("probeStatus") or "")
        kb = entry.get("kbPerSec")
        if status == "healthy" and kb is not None and float(kb) >= float(min_kbps):
            healthy.append(entry)
        elif status == "slow" or (kb is not None and float(kb) < float(min_kbps)):
            entry["skipped"] = True
            entry["skipReason"] = f"too-slow (<{float(min_kbps):g} KB/s)"
            skipped.append(entry)
        elif status in ("blocked", "unreachable", "error"):
            entry["skipped"] = True
            code = entry.get("probeStatusCode")
            entry["skipReason"] = f"{status}{f' {code}' if code else ''}"
            skipped.append(entry)
        else:
            unknown.append(entry)

    def is_pypi(entry: Mapping[str, Any]) -> bool:
        return _normalize_index_url(str(entry.get("indexUrl") or "")) == _normalize_index_url(PYPI_INDEX)

    healthy.sort(key=lambda item: (is_pypi(item), -(float(item.get("kbPerSec") or 0))))
    unknown.sort(key=lambda item: (is_pypi(item), 0))
    skipped.sort(key=lambda item: (is_pypi(item), -(float(item.get("kbPerSec") or 0))))
    return explicit + healthy + unknown + skipped


def _pick_probe_wheel(html: str, base_url: str) -> str:
    """从 simple 索引 HTML 里挑一个适合测速的 wheel（优先本机平台/通用 wheel）。"""
    hrefs = re.findall(r"""href=["']([^"']+)["']""", html or "", re.IGNORECASE)
    wheels: list[str] = []
    for href in hrefs:
        clean = href.split("#", 1)[0]
        if ".whl" not in clean.lower():
            continue
        wheels.append(urllib.parse.urljoin(base_url, clean))
    if not wheels:
        return ""
    preferred = [
        url
        for url in wheels
        if any(tag in url.lower() for tag in ("win_amd64", "win32", "none-any", "manylinux"))
    ]
    return (preferred or wheels)[-1]


def _probe_one(
    entry: Mapping[str, Any],
    *,
    package: str,
    bytes_limit: int,
    timeout_seconds: float,
    min_kbps: float,
) -> dict[str, Any]:
    """单源轻量测速：取 simple 页面 → 取一个 wheel 的 Range 1MB → 计算 KB/s。

    不下载整包、不安装；任何失败都返回结构化结果，不抛出到调用方。
    """
    base_url = str(entry.get("url") or "").rstrip("/") + "/"
    page_url = base_url + urllib.parse.quote(package) + "/"
    started = time.monotonic()
    common = {"id": entry.get("id"), "label": entry.get("label"), "url": entry.get("url")}
    try:
        request = urllib.request.Request(page_url, headers={"User-Agent": "pip/26.2.1 bidgenie-probe"})
        with urllib.request.urlopen(request, timeout=max(1.0, float(timeout_seconds))) as response:
            html = response.read(2 * 1024 * 1024).decode("utf-8", "ignore")
        wheel = _pick_probe_wheel(html, page_url)
        if not wheel:
            return {**common, "ok": False, "status": "error", "kbPerSec": None, "bytes": 0, "statusCode": None, "error": "simple 页面没有 wheel 链接", "elapsedSeconds": round(time.monotonic() - started, 2)}
        request = urllib.request.Request(
            wheel,
            headers={"User-Agent": "pip/26.2.1 bidgenie-probe", "Range": f"bytes=0-{max(0, int(bytes_limit) - 1)}"},
        )
        with urllib.request.urlopen(request, timeout=max(1.0, float(timeout_seconds))) as response:
            data = response.read(int(bytes_limit))
            status_code = getattr(response, "status", 200)
        elapsed = max(0.001, time.monotonic() - started)
        kb = len(data) / 1024.0 / elapsed
        status = "healthy" if kb >= float(min_kbps) else "slow"
        return {
            **common,
            "ok": True,
            "status": status,
            "statusCode": status_code,
            "kbPerSec": round(kb, 1),
            "bytes": len(data),
            "elapsedSeconds": round(elapsed, 2),
            "error": "",
            "wheelUrl": wheel,
        }
    except urllib.error.HTTPError as exc:
        status = "blocked" if exc.code in (401, 403) else "unreachable"
        return {**common, "ok": False, "status": status, "statusCode": exc.code, "kbPerSec": None, "bytes": 0, "error": f"HTTP {exc.code}: {exc.url}", "elapsedSeconds": round(time.monotonic() - started, 2)}
    except Exception as exc:  # noqa: BLE001 - 探测失败不阻断修复
        message = f"{type(exc).__name__}: {exc}"[:200]
        return {**common, "ok": False, "status": "unreachable", "statusCode": None, "kbPerSec": None, "bytes": 0, "error": message, "elapsedSeconds": round(time.monotonic() - started, 2)}


def _probe_package_for_actions(actions: Sequence[Mapping[str, Any]]) -> str | None:
    """选下载量最大的目标动作里的第一个包作为测速样本（属于目标包，避免探测无关包）。"""
    if not actions:
        return None
    largest = max(actions, key=lambda action: int(action.get("downloadMB") or 0))
    for package in largest.get("packages") or []:
        name = re.split(r"[<>=!~\[\s;]", str(package))[0].strip()
        if name:
            return name
    return None


def probe_mirrors(
    actions_doc: Mapping[str, Any],
    *,
    config: Mapping[str, Any] | None = None,
    min_kbps: float | None = None,
    probe_bytes: int | None = None,
    timeout_seconds: float | None = None,
    parallel: int | None = None,
    package: str | None = None,
) -> dict[str, Any]:
    """对镜像表做并发轻量测速；供 `--probe-mirrors` 与 apply 前的源排序使用。"""
    probe_cfg = dict(actions_doc.get("probe") or {})
    if isinstance((config or {}).get("probe"), Mapping):
        probe_cfg.update((config or {})["probe"])
    effective_package = str(package or probe_cfg.get("package") or "pymupdf")
    effective_bytes = int(probe_bytes if probe_bytes is not None else probe_cfg.get("bytes") or DEFAULT_PROBE_BYTES)
    effective_timeout = float(timeout_seconds if timeout_seconds is not None else probe_cfg.get("timeoutSeconds") or DEFAULT_PROBE_TIMEOUT)
    effective_min = float(min_kbps if min_kbps is not None else probe_cfg.get("minKbPerSec") or DEFAULT_MIN_KBPS)
    workers = max(1, int(parallel if parallel is not None else probe_cfg.get("parallel") or 6))
    entries = _mirror_entries(actions_doc, config)
    started = time.monotonic()
    results_by_url: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(entries)))) as pool:
        futures = {
            pool.submit(_probe_one, entry, package=effective_package, bytes_limit=effective_bytes, timeout_seconds=effective_timeout, min_kbps=effective_min): entry
            for entry in entries
        }
        for future, entry in futures.items():
            try:
                result = future.result(timeout=effective_timeout * 2 + 5)
            except Exception as exc:  # noqa: BLE001
                result = {"id": entry.get("id"), "label": entry.get("label"), "url": entry.get("url"), "ok": False, "status": "unreachable", "kbPerSec": None, "bytes": 0, "statusCode": None, "error": f"{type(exc).__name__}: {exc}"[:200], "elapsedSeconds": None}
            results_by_url[_normalize_index_url(str(entry.get("url") or ""))] = result
    results = [results_by_url[_normalize_index_url(str(entry.get("url") or ""))] for entry in entries]
    healthy = [item for item in results if item.get("status") == "healthy"]
    healthy.sort(key=lambda item: (_normalize_index_url(str(item.get("url") or "")) == _normalize_index_url(PYPI_INDEX), -(float(item.get("kbPerSec") or 0))))
    order = [str(item.get("url") or "") for item in healthy]
    return {
        "ok": True,
        "command": "env_repair_probe",
        "probePackage": effective_package,
        "probeBytes": effective_bytes,
        "timeoutSeconds": effective_timeout,
        "minKbPerSec": effective_min,
        "parallel": workers,
        "results": results,
        "order": order,
        "elapsedSeconds": round(time.monotonic() - started, 2),
        "configPath": str(repair_config_path()),
    }


def _offline_wheels_dirs() -> list[Path]:
    """本地 wheel 目录（离线修复）：``BIDGENIE_WHEELS_DIR`` 或 ``<DSH_HOME>/data/bidgenie/wheels``。"""
    dirs: list[Path] = []
    override = os.environ.get("BIDGENIE_WHEELS_DIR") or ""
    for part in re.split(r"[;,]+", override):
        text = part.strip()
        if text:
            dirs.append(Path(text).expanduser().resolve())
    dirs.append(deps.dsh_home() / "data" / "bidgenie" / "wheels")
    result: list[Path] = []
    seen: set[str] = set()
    for directory in dirs:
        key = str(directory).lower()
        if key in seen or not directory.is_dir():
            continue
        seen.add(key)
        if any(directory.glob("*.whl")):
            result.append(directory)
    return result


def _wheels_download_dir() -> Path:
    """下载阶段的落盘目录（不清理，便于断点续传与离线复用）。"""
    override = os.environ.get("BIDGENIE_WHEELS_DIR") or ""
    for part in re.split(r"[;,]+", override):
        text = part.strip()
        if text:
            return Path(text).expanduser().resolve()
    return deps.dsh_home() / "data" / "bidgenie" / "wheels"


def _dir_size(directory: Path) -> int:
    total = 0
    if not directory.is_dir():
        return 0
    for path in directory.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            continue
    return total


def _clear_dir(directory: Path) -> None:
    """清空 staging：多次 pip 尝试之间不能残留上一次的部分安装。"""
    if not directory.is_dir():
        return
    for entry in directory.iterdir():
        try:
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink()
        except OSError:
            continue


def _pip_download_once(
    *,
    pip: Sequence[str],
    packages: Sequence[str],
    wheels_dir: Path,
    timeout_seconds: float,
    index_url: str | None = None,
) -> dict[str, Any]:
    """阶段一：只下载 wheel 到 wheels_dir（不清理，供续传/离线复用）；-vv 保留 403 细节。"""
    command = [
        *pip,
        "download",
        "--disable-pip-version-check",
        "--no-input",
        "--dest",
        str(wheels_dir),
        "--only-binary",
        ":all:",
        "--retries",
        "1",
        "--timeout",
        "30",
    ]
    if index_url:
        command.extend(["--index-url", index_url])
    command.append("-vv")
    command.extend(packages)
    wheels_dir.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        cwd=str(_PLUGIN_ROOT),
    )
    return {"command": command, "exitCode": completed.returncode, "stdout": completed.stdout or "", "stderr": completed.stderr or ""}


def _pip_install_from_wheels(
    *,
    pip: Sequence[str],
    packages: Sequence[str],
    wheels_dir: Path,
    staging: Path,
    timeout_seconds: float,
) -> dict[str, Any]:
    """阶段二：只用本地 wheel 安装到 staging（--no-index --find-links）。"""
    command = [
        *pip,
        "install",
        "--disable-pip-version-check",
        "--no-input",
        "--no-index",
        "--find-links",
        str(wheels_dir),
        "--target",
        str(staging),
        "--upgrade",
        *packages,
    ]
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        cwd=str(_PLUGIN_ROOT),
    )
    return {"command": command, "exitCode": completed.returncode, "stdout": completed.stdout or "", "stderr": completed.stderr or ""}


def _running_repair_job(workspace: Path) -> dict[str, Any]:
    """读取最近一个「有 start、无终态」的 env-repair 日志，用于 E_BUSY 归属（P2-1）。"""
    log_dir = workspace / LOG_DIR_REL
    if not log_dir.is_dir():
        return {}
    candidates: list[tuple[float, Path, dict[str, Any]]] = []
    for path in log_dir.glob("env-repair-*.jsonl"):
        try:
            events = [json.loads(line) for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
        except (OSError, json.JSONDecodeError):
            continue
        if not events:
            continue
        start = next((event for event in events if event.get("event") == "start"), None)
        if start is None:
            continue
        if any(event.get("event") in ("done", "failed", "partial", "rollback") for event in events):
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if time.time() - mtime > 1800:
            continue
        candidates.append((mtime, path, start))
    if not candidates:
        return {}
    _mtime, path, start = max(candidates, key=lambda item: item[0])
    started_at = str(start.get("at") or "")
    elapsed: float | None = None
    if started_at:
        try:
            elapsed = max(0.0, (datetime.now().astimezone() - datetime.fromisoformat(started_at)).total_seconds())
        except (ValueError, TypeError):
            elapsed = None
    return {
        "jobId": str(start.get("jobId") or path.stem.replace("env-repair-", "")),
        "startedAt": started_at,
        "elapsedSeconds": round(elapsed, 1) if elapsed is not None else None,
        "logPath": paths.rel_posix(workspace, path),
    }


def _budget_seconds(
    candidate: Mapping[str, Any],
    download_mb: float,
    remaining: float,
    per_source_override: float | None,
) -> float:
    """P1-2：单源预算按实测速度估算（预计下载时间 × 1.5 + 15s），钳在 [60, 900]。"""
    if remaining <= 0:
        return 0.0
    if per_source_override and float(per_source_override) > 0:
        return min(remaining, float(per_source_override))
    kb = candidate.get("kbPerSec")
    if kb is not None and float(kb) > 0:
        expected = (float(download_mb) * 1024.0) / float(kb)
        return min(remaining, max(60.0, min(900.0, expected * 1.5 + 15.0)))
    return min(remaining, max(180.0, min(600.0, float(download_mb) * 6.0)))


def apply_repair(
    workspace: str | Path,
    *,
    item_ids: Sequence[str],
    yes: bool = False,
    pip_command: Sequence[str] | None = None,
    timeout_seconds: float = DEFAULT_TOTAL_TIMEOUT,
    per_source_timeout: float | None = None,
    lock_timeout_seconds: float | None = None,
    index_url: str | None = None,
    probe: bool = True,
    min_kbps: float | None = None,
) -> dict[str, Any]:
    if not yes:
        raise errors.BgError(errors.E_USAGE, "环境修复会写入 data pylibs，必须加 --yes", hint="先 --plan 查看动作")
    ws = paths.normalize_workspace(workspace)
    actions_doc = load_actions()
    config, config_error = _load_repair_config()
    actions = _resolve_actions(actions_doc, item_ids)
    pip = list(pip_command or [sys.executable, "-m", "pip"])
    target = repair_target()
    staging = target.with_name(target.name + ".new")
    wheels_dir = _wheels_download_dir()
    job_id = f"{paths.timestamp14()}-{paths.rand4()}"
    log_path = _log_path(ws, job_id)
    lock_path = ws / LOCK_REL
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = jsonio.FileLock(lock_path, timeout=float(lock_timeout_seconds if lock_timeout_seconds is not None else DEFAULT_LOCK_TIMEOUT))
    try:
        lock.acquire()
    except errors.BgError as exc:
        if exc.code == errors.E_LOCK_TIMEOUT:
            running = _running_repair_job(ws)
            job_text = ""
            if running:
                elapsed = running.get("elapsedSeconds")
                job_text = f"（进行中 job {running.get('jobId')}，已运行 {elapsed if elapsed is not None else '?'} 秒）"
            raise errors.BgError(
                errors.E_BUSY,
                f"已有环境修复任务正在进行{job_text}",
                hint="请等待当前修复结束（最长 20 分钟）后重试，或查看 dsh/logs/env-repair-*.jsonl；不要并发重复点击。",
                detail={"runningJob": running, "lock": paths.rel_posix(ws, lock_path)},
                exit_code=errors.EXIT_LOCK,
            ) from exc
        raise
    backup: Path | None = None
    replaced = False
    result: dict[str, Any] = {
        "ok": False,
        "command": "env_repair_apply",
        "jobId": job_id,
        "logPath": paths.rel_posix(ws, log_path),
        "target": str(target),
        "itemIds": sorted(set(item_ids)),
        "configPath": str(repair_config_path()),
        "wheelsDir": str(wheels_dir),
    }
    try:
        try:
            candidates = _pip_index_candidates(actions_doc, pip=pip, config=config, index_url=index_url)
            _append_log(
                log_path,
                job_id,
                "start",
                items=sorted(set(item_ids)),
                actions=[action.get("id") for action in actions],
                target=str(target),
                pythonVersion=platform.python_version(),
                indexUrls=[str(candidate["indexUrl"]) for candidate in candidates],
                candidates=candidates,
                configPath=str(repair_config_path()),
                configError=config_error,
                wheelsDir=str(wheels_dir),
            )
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir(parents=True, exist_ok=True)
            packages: list[str] = []
            loose_packages: list[str] = []
            imports: list[str] = []
            for action in actions:
                packages.extend(str(package) for package in action.get("packages") or [])
                loose = [str(item) for item in action.get("packagesLoose") or []]
                loose_packages.extend(loose or [str(package) for package in action.get("packages") or []])
                imports.extend(str(module) for module in action.get("verifyImports") or [])
            attempts: list[dict[str, Any]] = []
            failure_kinds: list[str] = []
            failure_messages: list[str] = []
            deadline = time.monotonic() + float(timeout_seconds)
            download_mb = float(sum(int(action.get("downloadMB") or 0) for action in actions) or 60)
            succeeded = False
            probe_report: dict[str, Any] | None = None
            effective_min_kbps = float(
                min_kbps
                if min_kbps is not None
                else (
                    (config.get("probe") or {}).get("minKbPerSec")
                    if isinstance(config.get("probe"), Mapping)
                    else None
                )
                or (actions_doc.get("probe") or {}).get("minKbPerSec")
                or DEFAULT_MIN_KBPS
            )

            def _record_attempt(attempt: Mapping[str, Any], *, source: str, index_url_value: str, wheels_dir_value: str = "", stderr_tail: str = "", stdout_tail: str = "") -> None:
                payload = dict(attempt)
                payload["source"] = source
                payload.setdefault("indexUrl", index_url_value)
                if wheels_dir_value:
                    payload.setdefault("wheelsDir", wheels_dir_value)
                attempts.append(payload)
                _append_log(
                    log_path,
                    job_id,
                    "pip-attempt",
                    **payload,
                    stdoutTail=stdout_tail[-1000:],
                    stderrTail=stderr_tail[-4000:],
                )

            def try_install(
                *,
                source: str,
                packages_attempt: Sequence[str],
                index_url: str | None = None,
                wheels_dir_override: Path | None = None,
                retried: bool = False,
                kb_per_sec: float | None = None,
                phase: str = "network",
            ) -> None:
                nonlocal succeeded
                remaining = deadline - time.monotonic()
                if remaining <= 5:
                    attempts.append({"source": source, "status": "skipped", "reason": "time budget exhausted", "phase": phase})
                    _append_log(log_path, job_id, "pip-skip", source=source, reason="time budget exhausted", phase=phase)
                    return
                offline = wheels_dir_override is not None
                budget = (
                    min(remaining, 180.0)
                    if offline
                    else _budget_seconds({"kbPerSec": kb_per_sec}, download_mb, remaining, per_source_timeout)
                )
                base_attempt: dict[str, Any] = {
                    "source": source,
                    "indexUrl": index_url or "",
                    "wheelsDir": str(wheels_dir_override) if offline else str(wheels_dir),
                    "status": "failed",
                    "exitCode": None,
                    "phase": phase,
                    "timeoutSeconds": round(budget, 1),
                    "bytesDownloaded": 0,
                    "kbPerSec": None,
                    "elapsedSeconds": 0.0,
                }
                if offline:
                    _clear_dir(staging)
                    started = time.monotonic()
                    try:
                        outcome = _pip_install_from_wheels(
                            pip=pip,
                            packages=packages_attempt,
                            wheels_dir=wheels_dir_override,
                            staging=staging,
                            timeout_seconds=budget,
                        )
                    except subprocess.TimeoutExpired:
                        diagnosis = {"kind": "timeout", "message": f"离线安装超时：{budget:.0f} 秒内未完成"}
                        base_attempt.update({"status": "timeout", "diagnosis": diagnosis, "elapsedSeconds": round(time.monotonic() - started, 2)})
                        _record_attempt(base_attempt, source=source, index_url_value="", wheels_dir_value=str(wheels_dir_override))
                        failure_kinds.append("timeout")
                        failure_messages.append(str(diagnosis["message"]))
                        return
                    elapsed = time.monotonic() - started
                    diagnosis = None if outcome["exitCode"] == 0 else _classify_pip_failure((outcome["stderr"] or "") + "\n" + (outcome["stdout"] or ""), "")
                    base_attempt.update({"status": "ok" if outcome["exitCode"] == 0 else "failed", "exitCode": outcome["exitCode"], "diagnosis": diagnosis, "elapsedSeconds": round(elapsed, 2)})
                    _record_attempt(base_attempt, source=source, index_url_value="", wheels_dir_value=str(wheels_dir_override), stderr_tail=outcome["stderr"], stdout_tail=outcome["stdout"])
                    if outcome["exitCode"] == 0:
                        succeeded = True
                    elif diagnosis:
                        failure_kinds.append(str(diagnosis.get("kind") or "other"))
                        if diagnosis.get("message"):
                            failure_messages.append(str(diagnosis["message"]))
                    return

                wheels_dir.mkdir(parents=True, exist_ok=True)
                before = _dir_size(wheels_dir)
                started = time.monotonic()
                try:
                    download = _pip_download_once(
                        pip=pip,
                        packages=packages_attempt,
                        wheels_dir=wheels_dir,
                        timeout_seconds=budget,
                        index_url=index_url,
                    )
                except subprocess.TimeoutExpired:
                    elapsed = time.monotonic() - started
                    bytes_delta = max(0, _dir_size(wheels_dir) - before)
                    kb = round(bytes_delta / 1024.0 / max(0.001, elapsed), 1) if bytes_delta > 0 else 0.0
                    diagnosis = {"kind": "timeout", "message": f"下载超时：{budget:.0f} 秒内未完成（源可能很慢）", "kbPerSec": kb}
                    base_attempt.update(
                        {
                            "status": "timeout",
                            "diagnosis": diagnosis,
                            "bytesDownloaded": bytes_delta,
                            "kbPerSec": kb,
                            "elapsedSeconds": round(elapsed, 2),
                        }
                    )
                    _append_log(
                        log_path,
                        job_id,
                        "pip-download",
                        source=source,
                        indexUrl=index_url or "",
                        status="timeout",
                        timeoutSeconds=round(budget, 1),
                        bytesDownloaded=bytes_delta,
                        kbPerSec=kb,
                        elapsedSeconds=round(elapsed, 2),
                        diagnosis=diagnosis,
                    )
                    _record_attempt(base_attempt, source=source, index_url_value=index_url or "")
                    failure_kinds.append("timeout")
                    failure_messages.append(str(diagnosis["message"]))
                    return
                elapsed = time.monotonic() - started
                bytes_delta = max(0, _dir_size(wheels_dir) - before)
                kb = round(bytes_delta / 1024.0 / max(0.001, elapsed), 1) if bytes_delta > 0 else 0.0
                base_attempt.update(
                    {
                        "exitCode": download["exitCode"],
                        "bytesDownloaded": bytes_delta,
                        "kbPerSec": kb,
                        "elapsedSeconds": round(elapsed, 2),
                    }
                )
                if download["exitCode"] != 0:
                    diagnosis = _classify_pip_failure((download["stderr"] or "") + "\n" + (download["stdout"] or ""), index_url or "")
                    base_attempt.update({"status": "failed", "diagnosis": diagnosis})
                    _append_log(
                        log_path,
                        job_id,
                        "pip-download",
                        source=source,
                        indexUrl=index_url or "",
                        status="failed",
                        exitCode=download["exitCode"],
                        timeoutSeconds=round(budget, 1),
                        bytesDownloaded=bytes_delta,
                        kbPerSec=kb,
                        elapsedSeconds=round(elapsed, 2),
                        diagnosis=diagnosis,
                        stderrTail=download["stderr"][-2000:],
                        stdoutTail=download["stdout"][-2000:],
                    )
                    _record_attempt(base_attempt, source=source, index_url_value=index_url or "", stderr_tail=download["stderr"], stdout_tail=download["stdout"])
                    failure_kinds.append(str(diagnosis.get("kind") or "other"))
                    if diagnosis.get("message"):
                        failure_messages.append(str(diagnosis["message"]))
                    # 连接被重置 / IncompleteRead / SSL EOF 多为瞬时问题：同一个源再试一次（不清 wheels，便于复用）
                    if str(diagnosis.get("kind")) == "network" and not retried and deadline - time.monotonic() > 60:
                        try_install(
                            source=f"{source}#retry",
                            packages_attempt=packages_attempt,
                            index_url=index_url,
                            wheels_dir_override=None,
                            retried=True,
                            kb_per_sec=kb,
                            phase=phase,
                        )
                    return
                _append_log(
                    log_path,
                    job_id,
                    "pip-download",
                    source=source,
                    indexUrl=index_url or "",
                    status="ok",
                    exitCode=0,
                    timeoutSeconds=round(budget, 1),
                    bytesDownloaded=bytes_delta,
                    kbPerSec=kb,
                    elapsedSeconds=round(elapsed, 2),
                )
                _clear_dir(staging)
                install_started = time.monotonic()
                try:
                    install = _pip_install_from_wheels(
                        pip=pip,
                        packages=packages_attempt,
                        wheels_dir=wheels_dir,
                        staging=staging,
                        timeout_seconds=min(max(30.0, deadline - time.monotonic()), 240.0),
                    )
                except subprocess.TimeoutExpired:
                    diagnosis = {"kind": "timeout", "message": "wheel 本地安装超时"}
                    base_attempt.update({"status": "timeout", "phase": "install", "diagnosis": diagnosis, "installSeconds": round(time.monotonic() - install_started, 2)})
                    _append_log(log_path, job_id, "pip-install", source=source, exitCode=None, status="timeout", diagnosis=diagnosis)
                    _record_attempt(base_attempt, source=source, index_url_value=index_url or "")
                    failure_kinds.append("timeout")
                    failure_messages.append(str(diagnosis["message"]))
                    return
                install_elapsed = round(time.monotonic() - install_started, 2)
                if install["exitCode"] != 0:
                    diagnosis = _classify_pip_failure((install["stderr"] or "") + "\n" + (install["stdout"] or ""), index_url or "")
                    base_attempt.update({"status": "failed", "phase": "install", "exitCode": install["exitCode"], "diagnosis": diagnosis, "installSeconds": install_elapsed})
                    _append_log(log_path, job_id, "pip-install", source=source, status="failed", exitCode=install["exitCode"], installSeconds=install_elapsed, diagnosis=diagnosis, stderrTail=install["stderr"][-2000:])
                    _record_attempt(base_attempt, source=source, index_url_value=index_url or "", stderr_tail=install["stderr"], stdout_tail=install["stdout"])
                    failure_kinds.append(str(diagnosis.get("kind") or "other"))
                    if diagnosis.get("message"):
                        failure_messages.append(str(diagnosis["message"]))
                    return
                base_attempt.update({"status": "ok", "phase": "ok", "exitCode": 0, "diagnosis": None, "installSeconds": install_elapsed})
                _append_log(log_path, job_id, "pip-install", source=source, status="ok", exitCode=0, installSeconds=install_elapsed)
                _record_attempt(base_attempt, source=source, index_url_value=index_url or "", wheels_dir_value=str(wheels_dir), stderr_tail=install["stderr"], stdout_tail=install["stdout"])
                succeeded = True
                return

            # 1) 本地 wheel 目录（离线修复优先，不访问网络）
            for offline_dir in _offline_wheels_dirs():
                try_install(source=f"wheels:{offline_dir}", packages_attempt=packages, wheels_dir_override=offline_dir, phase="offline")
                if succeeded:
                    break
            # 2) 网络源：先测速排序（显式源优先且不跳过），再两段式下载/安装
            if not succeeded:
                if probe:
                    try:
                        probe_report = probe_mirrors(actions_doc, config=config, min_kbps=min_kbps, package=_probe_package_for_actions(actions))
                        _append_log(
                            log_path,
                            job_id,
                            "mirror-probe",
                            results=probe_report.get("results") or [],
                            order=probe_report.get("order") or [],
                            minKbPerSec=probe_report.get("minKbPerSec"),
                            elapsedSeconds=probe_report.get("elapsedSeconds"),
                        )
                        candidates = _order_candidates_with_probe(candidates, probe_report.get("results") or [], min_kbps=effective_min_kbps)
                    except Exception as exc:  # noqa: BLE001 - 探测失败不阻断修复，退回配置顺序
                        probe_report = None
                        _append_log(log_path, job_id, "mirror-probe", error=f"{type(exc).__name__}: {exc}"[:300])
                _append_log(log_path, job_id, "candidates", candidates=candidates)
                for candidate in candidates:
                    if candidate.get("skipped"):
                        _append_log(log_path, job_id, "pip-skip", source=candidate.get("source"), reason=candidate.get("skipReason") or "skipped", kbPerSec=candidate.get("kbPerSec"), indexUrl=candidate.get("indexUrl"))
                for candidate in candidates:
                    if candidate.get("skipped"):
                        continue
                    try_install(
                        source=str(candidate["source"]),
                        packages_attempt=packages,
                        index_url=str(candidate["indexUrl"]),
                        kb_per_sec=candidate.get("kbPerSec"),
                        phase="network",
                    )
                    if succeeded:
                        break
            # 3) 固定版本在个别 Python/平台上没有 wheel 时，用兼容区间再试一轮
            if not succeeded and "version" in failure_kinds and loose_packages and loose_packages != packages:
                for candidate in candidates:
                    if candidate.get("skipped"):
                        continue
                    try_install(
                        source=f"{candidate['source']}:loose",
                        packages_attempt=loose_packages,
                        index_url=str(candidate["indexUrl"]),
                        kb_per_sec=candidate.get("kbPerSec"),
                        phase="loose",
                    )
                    if succeeded:
                        break
            if not succeeded:
                if not failure_kinds and candidates and all(candidate.get("skipped") for candidate in candidates):
                    failure_kinds.append("timeout")
                    failure_messages.append("所有候选镜像测速低于阈值或不可达，已跳过（可用 --min-kbps 0 强制尝试）")
                python_version = platform.python_version()
                primary_kind = failure_kinds[0] if failure_kinds else "other"
                first_error = next((item for item in failure_messages if item), "pip 安装失败")
                connectivity_kinds = {"network", "blocked", "unreachable", "timeout"}
                if primary_kind in connectivity_kinds:
                    candidate_text = "；".join(
                        f"{item.get('source')} {item.get('kbPerSec') if item.get('kbPerSec') is not None else '?'}KB/s"
                        + ("(跳过)" if item.get("skipped") else "")
                        for item in candidates
                    )
                    hint = (
                        f"本机访问 pip 源失败或超时（网络/代理/镜像限流 403）。候选实测：{candidate_text}。"
                        f"先运行 --probe-mirrors 查看测速；可在 {repair_config_path()} 写 {{\"pipIndexUrls\":[\"https://...\"]}} 指定可用镜像，"
                        f"或设 BIDGENIE_PIP_INDEX_URL（面板需重启 DSH 后生效）、--index-url；"
                        f"离线可把 wheel 放到 {wheels_dir} 后重试。"
                    )
                elif primary_kind == "version":
                    hint = (
                        f"固定版本在 Python {python_version} 上没有可用 wheel，兼容区间与备用镜像均失败；"
                        f"查看 env-repair 日志的 pip-attempt 事件后反馈维护者。"
                    )
                else:
                    hint = "查看 env-repair 日志中的 pip-attempt 事件；已保留旧目录。"
                failed_detail = {
                    "jobId": job_id,
                    "pythonVersion": python_version,
                    "attempts": attempts,
                    "firstError": first_error,
                    "failureKinds": sorted(set(failure_kinds)),
                    "hint": hint,
                    "candidates": candidates,
                    "probe": (probe_report or {}).get("results") if probe_report else None,
                    "wheelsDir": str(wheels_dir),
                    "configPath": str(repair_config_path()),
                    "configError": config_error,
                }
                _append_log(log_path, job_id, "pip-failed", **failed_detail)
                raise errors.BgError(
                    "E_REPAIR_FAILED",
                    f"依赖下载失败（Python {python_version}）：{first_error}",
                    hint=hint,
                    detail=failed_detail,
                    exit_code=errors.EXIT_PRECONDITION,
                )
            probes = _import_probe(sorted(set(imports)), staging)
            _append_log(log_path, job_id, "probe", probes=probes)
            # 按动作分别判定：一个可选动作导入失败（例如 pywin32 的 DLL 目录问题）
            # 不应把同一批已经装好的其它组件一起回滚。
            actions_report: list[dict[str, Any]] = []
            for action in actions:
                action_imports = [str(module) for module in action.get("verifyImports") or []]
                failed_imports = {
                    name: probes.get(name, {"status": "failed", "detail": "probe missing"})
                    for name in action_imports
                    if probes.get(name, {}).get("status") != "ok"
                }
                actions_report.append(
                    {
                        "id": action.get("id"),
                        "items": [str(item) for item in action.get("items") or []],
                        "packages": [str(package) for package in action.get("packages") or []],
                        "status": "ok" if not failed_imports else "failed",
                        "failedImports": failed_imports,
                    }
                )
            ok_actions = [entry for entry in actions_report if entry["status"] == "ok"]
            failed_actions = [entry for entry in actions_report if entry["status"] != "ok"]
            _append_log(log_path, job_id, "probe-groups", actions=actions_report)
            if not ok_actions:
                raise errors.BgError(
                    "E_REPAIR_FAILED",
                    "新依赖导入验证失败",
                    hint="保留旧目录；检查 pylibs 二进制",
                    detail={
                        "jobId": job_id,
                        "actions": failed_actions,
                        "failedImports": {name: info for name, info in probes.items() if info.get("status") != "ok"},
                    },
                    exit_code=errors.EXIT_PRECONDITION,
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                backup = target.with_name(target.name + f".broken-{paths.timestamp14()}")
                target.rename(backup)
            staging.rename(target)
            replaced = True
            _append_log(log_path, job_id, "replaced", backup=str(backup) if backup else "", target=str(target))
            # 只复验“导入验证已通过”的动作；失败动作保留在 partial 里，等下次重试。
            verified_items = sorted({str(item) for entry in ok_actions for item in entry.get("items") or []})
            verification = _run_env_check(ws, verified_items)
            _append_log(log_path, job_id, "env-check", exitCode=verification.get("exitCode"), payload=verification.get("payload"))
            failed_after = [
                item
                for item in (verification.get("payload") or {}).get("items") or []
                if item.get("id") in set(verified_items) and item.get("status") == "failed"
            ]
            # 导入已验证通过，但 env-check 仍失败时要区分责任：例如 pywin32 已装好、
            # 只是本机没有 Word，属于人工处理项，不应把装好的 PDF 组件一起回滚。
            blocking_after = [item for item in failed_after if str((item.get("detail") or {}).get("remediable") or "") != "manual"]
            manual_after = [item for item in failed_after if item not in blocking_after]
            if blocking_after or (verification.get("exitCode") != 0 and not failed_after):
                raise errors.BgError(
                    "E_REPAIR_FAILED",
                    "修复后 env-check 复验仍失败",
                    hint="已回滚到旧 pylibs",
                    detail={"jobId": job_id, "items": [item.get("id") for item in blocking_after]},
                    exit_code=errors.EXIT_PRECONDITION,
                )
            warnings: list[str] = []
            if failed_actions:
                warnings.append("部分依赖已安装，但个别组件导入验证失败；其余组件可正常使用，失败项见修复日志。")
            if manual_after:
                warnings.append("以下检查项仍需手动处理：" + "、".join(str(item.get("id")) for item in manual_after))
            result.update(
                {
                    "ok": True,
                    "backup": str(backup) if backup else "",
                    "probes": probes,
                    "verification": verification,
                    "actions": [entry["id"] for entry in ok_actions],
                    "actionsReport": actions_report,
                    "attempts": attempts,
                    "candidates": candidates,
                    "probe": (probe_report or {}).get("results") if probe_report else None,
                }
            )
            if failed_actions:
                result.update({"partial": True, "failedActions": failed_actions})
            if manual_after:
                result["manualRemaining"] = [str(item.get("id")) for item in manual_after]
            if warnings:
                result["warnings"] = warnings
            if failed_actions:
                _append_log(log_path, job_id, "partial", result=result)
                return result
            _append_log(log_path, job_id, "done", result=result)
            return result
        except errors.BgError:
            if replaced and target.exists():
                shutil.rmtree(target, ignore_errors=True)
            if backup is not None and backup.exists() and not target.exists():
                backup.rename(target)
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            _append_log(log_path, job_id, "failed", target=str(target), backup=str(backup) if backup else "")
            raise
        except Exception as exc:  # noqa: BLE001 - 任何未预期异常都必须落日志，避免只剩 start
            if replaced and target.exists():
                shutil.rmtree(target, ignore_errors=True)
            if backup is not None and backup.exists() and not target.exists():
                backup.rename(target)
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            error_text = f"{type(exc).__name__}: {exc}"
            _append_log(log_path, job_id, "failed", target=str(target), backup=str(backup) if backup else "", error=error_text)
            raise errors.BgError(
                "E_REPAIR_FAILED",
                f"环境修复异常中止（{type(exc).__name__}）",
                hint=f"查看 env-repair 日志；已回滚未改动旧目录（{error_text}）",
                detail={"jobId": job_id, "exception": type(exc).__name__},
                exit_code=errors.EXIT_PRECONDITION,
            ) from exc
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
    finally:
        lock.release()


def verify_repair(workspace: str | Path) -> dict[str, Any]:
    ws = paths.normalize_workspace(workspace)
    log_dir = ws / LOG_DIR_REL
    logs = sorted(log_dir.glob("env-repair-*.jsonl"), key=lambda path: path.stat().st_mtime, reverse=True) if log_dir.is_dir() else []
    if not logs:
        return {"ok": False, "command": "env_repair_verify", "error": "E_NOT_FOUND", "message": "没有 env-repair 日志，先 --apply", "exitCode": 4}
    events = [json.loads(line) for line in logs[0].read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    report = _current_report(ws)
    failed = _failed_items(report)
    return {"ok": True, "command": "env_repair_verify", "jobLog": paths.rel_posix(ws, logs[0]), "events": events[-20:], "failedItems": sorted(failed), "status": "repaired" if not failed else "still-failing", "report": report}


def rollback_repair(workspace: str | Path) -> dict[str, Any]:
    ws = paths.normalize_workspace(workspace)
    target = repair_target()
    backups = sorted(target.parent.glob(target.name + ".broken-*"), key=lambda path: path.stat().st_mtime, reverse=True) if target.parent.is_dir() else []
    if not backups:
        raise errors.BgError("E_REPAIR_FAILED", "没有可回滚的备份", hint="--apply 成功时会保留 .broken-<ts>", exit_code=errors.EXIT_PRECONDITION)
    backup = backups[0]
    job_id = f"rollback-{paths.timestamp14()}-{paths.rand4()}"
    log_path = _log_path(ws, job_id)
    lock_path = ws / LOCK_REL
    with jsonio.FileLock(lock_path, timeout=jsonio.LOCK_TIMEOUT_SEC):
        rolled = target.with_name(target.name + f".rolledback-{paths.timestamp14()}")
        if target.exists():
            target.rename(rolled)
        backup.rename(target)
        _append_log(log_path, job_id, "rollback", backup=str(backup), target=str(target), previous=str(rolled))
    return {"ok": True, "command": "env_repair_rollback", "jobId": job_id, "restoredFrom": str(backup), "target": str(target), "logPath": paths.rel_posix(ws, log_path)}


def run_selftest() -> dict[str, Any]:
    tmp = tempdir.mkdtemp(prefix="bidgenie-env-repair-selftest-")
    checks: list[dict[str, Any]] = []
    env_keys = ("DSH_HOME", "BIDGENIE_PIP_INDEX_URL", "PIP_INDEX_URL", "BIDGENIE_WHEELS_DIR", "BIDGENIE_PYLIBS", "BIDGENIE_REPAIR_CONFIG")
    saved_env = {key: os.environ.get(key) for key in env_keys}
    try:
        workspace = Path(tmp) / "ws"
        workspace.mkdir(parents=True)
        dsh_home = Path(tmp) / "dshhome"
        dsh_home.mkdir(parents=True)
        os.environ["DSH_HOME"] = str(dsh_home)
        os.environ["BIDGENIE_PYLIBS"] = str(Path(tmp) / "pylibs")
        for key in ("BIDGENIE_PIP_INDEX_URL", "PIP_INDEX_URL", "BIDGENIE_WHEELS_DIR", "BIDGENIE_REPAIR_CONFIG"):
            os.environ.pop(key, None)
        fake_report = {
            "items": [
                {"id": "python_packages", "status": "failed", "detail": {"cause": "version_mismatch", "remediable": "auto", "mismatched": ["Pillow>=12.3"]}},
                {"id": "pdf_libraries", "status": "failed", "detail": {"cause": "import_error", "remediable": "auto", "errors": {"fitz": {"type": "ImportError"}}}},
                {"id": "scripts_integrity", "status": "failed", "detail": {"cause": "selftest_json_broken", "remediable": "plugin_defect"}},
            ]
        }
        plan = plan_repair(workspace, report=fake_report, pip=[], config={})
        checks.append({"id": "plan_groups", "ok": plan["counts"]["auto"] == 2 and plan["counts"]["pluginDefect"] == 1, "detail": plan["counts"]})
        actions = load_actions()
        checks.append({"id": "actions_whitelist", "ok": all(action.get("mode") == "auto" for action in actions.get("actions") or []), "detail": [action.get("id") for action in actions.get("actions") or []]})
        checks.append({"id": "target_data_default", "ok": ".new" not in str(repair_target()) and "pylibs" in str(repair_target()), "detail": str(repair_target())})
        plan_urls = [item["indexUrl"] for item in plan.get("candidates") or []]
        checks.append(
            {
                "id": "plan_candidates_default_order",
                "ok": plan_urls[:1] == ["https://mirrors.cloud.tencent.com/pypi/simple"]
                and plan_urls[-1] == "https://pypi.org/simple"
                and "https://mirrors.aliyun.com/pypi/simple" in plan_urls
                and plan.get("configPath", "").endswith("config.json"),
                "detail": plan_urls,
            }
        )

        # P0-1：显式配置优先（--index-url / env / config / pip 配置），自动镜像随后，pypi 最后
        probe_actions = {
            "fallbackIndexUrls": ["https://f1/simple", "https://f2/simple", "https://f1/simple"],
        }
        base = _pip_index_candidates(probe_actions, pip=[], config={}, pip_config="https://pypi.org/simple")
        checks.append({"id": "pip_index_default_order", "ok": [item["indexUrl"] for item in base] == ["https://f1/simple", "https://f2/simple", "https://pypi.org/simple"], "detail": base})
        config_candidates = _pip_index_candidates(probe_actions, pip=[], config={"pipIndexUrls": ["https://config/simple"]}, pip_config="https://pypi.org/simple")
        checks.append({"id": "pip_index_config_first", "ok": [item["indexUrl"] for item in config_candidates][:2] == ["https://config/simple", "https://f1/simple"], "detail": config_candidates})
        pipconf_candidates = _pip_index_candidates(probe_actions, pip=[], config={}, pip_config="https://pipconf/simple")
        checks.append({"id": "pip_index_pip_config_explicit", "ok": [item["indexUrl"] for item in pipconf_candidates][:2] == ["https://pipconf/simple", "https://f1/simple"], "detail": pipconf_candidates})
        arg_candidates = _pip_index_candidates(probe_actions, pip=[], config={"pipIndexUrls": ["https://config/simple"]}, index_url="https://arg/simple", pip_config="https://pypi.org/simple")
        checks.append({"id": "pip_index_arg_first", "ok": [item["indexUrl"] for item in arg_candidates][:2] == ["https://arg/simple", "https://config/simple"], "detail": arg_candidates})
        old_override = os.environ.get("BIDGENIE_PIP_INDEX_URL")
        os.environ["BIDGENIE_PIP_INDEX_URL"] = "https://my/simple,https://my2/simple"
        try:
            overridden = _pip_index_candidates(probe_actions, pip=[], config={}, pip_config="https://pypi.org/simple")
        finally:
            if old_override is None:
                os.environ.pop("BIDGENIE_PIP_INDEX_URL", None)
            else:
                os.environ["BIDGENIE_PIP_INDEX_URL"] = old_override
        checks.append({"id": "pip_index_env_override", "ok": [item["indexUrl"] for item in overridden][:2] == ["https://my/simple", "https://my2/simple"], "detail": overridden})

        # P0-2：按实测速度排序，慢源/不可达源跳过，PyPI 最后，显式源不跳过
        auto_candidates = [
            {"source": "mirror:aliyun", "indexUrl": "https://mirrors.aliyun.com/pypi/simple", "explicit": False},
            {"source": "mirror:tencent", "indexUrl": "https://mirrors.cloud.tencent.com/pypi/simple", "explicit": False},
            {"source": "mirror:pypi", "indexUrl": "https://pypi.org/simple", "explicit": False},
        ]
        probe_results = [
            {"url": "https://mirrors.aliyun.com/pypi/simple", "status": "slow", "kbPerSec": 50.0},
            {"url": "https://mirrors.cloud.tencent.com/pypi/simple", "status": "healthy", "kbPerSec": 13800.0},
            {"url": "https://pypi.org/simple", "status": "blocked", "kbPerSec": None, "statusCode": 403},
        ]
        ordered = _order_candidates_with_probe(auto_candidates, probe_results, min_kbps=60)
        checks.append(
            {
                "id": "probe_order_and_skip",
                "ok": [item["source"] for item in ordered] == ["mirror:tencent", "mirror:aliyun", "mirror:pypi"]
                and ordered[1].get("skipped") is True
                and ordered[0].get("skipped") is not True
                and ordered[2].get("skipped") is True
                and "too-slow" in str(ordered[1].get("skipReason")),
                "detail": ordered,
            }
        )
        explicit_slow = [{"source": "config:pipIndexUrls", "indexUrl": "https://slow-explicit/simple", "explicit": True}] + auto_candidates
        ordered_explicit = _order_candidates_with_probe(explicit_slow, probe_results + [{"url": "https://slow-explicit/simple", "status": "slow", "kbPerSec": 10.0}], min_kbps=60)
        checks.append({"id": "probe_explicit_not_skipped", "ok": ordered_explicit[0]["source"] == "config:pipIndexUrls" and not ordered_explicit[0].get("skipped"), "detail": ordered_explicit})
        pypi_healthy = _order_candidates_with_probe(
            auto_candidates,
            [
                {"url": "https://mirrors.aliyun.com/pypi/simple", "status": "healthy", "kbPerSec": 5000.0},
                {"url": "https://mirrors.cloud.tencent.com/pypi/simple", "status": "healthy", "kbPerSec": 8000.0},
                {"url": "https://pypi.org/simple", "status": "healthy", "kbPerSec": 9000.0},
            ],
            min_kbps=60,
        )
        checks.append({"id": "probe_pypi_last", "ok": [item["source"] for item in pypi_healthy] == ["mirror:tencent", "mirror:aliyun", "mirror:pypi"], "detail": pypi_healthy})

        network_case = _classify_pip_failure(
            "WARNING: Retrying ... NewConnectionError('HTTPSConnection: Failed to establish a new connection')\n"
            "ERROR: Could not find a version that satisfies the requirement PyMuPDF==1.24.14 (from versions: none)"
        )
        blocked_case = _classify_pip_failure(
            "ERROR: Could not fetch URL https://pypi.tuna.tsinghua.edu.cn/simple/idna/: 403 Client Error: Forbidden for url: https://pypi.tuna.tsinghua.edu.cn/simple/idna/\n"
            "ERROR: Could not find a version that satisfies the requirement idna (from versions: none)",
            "https://pypi.tuna.tsinghua.edu.cn/simple",
        )
        version_case = _classify_pip_failure(
            "ERROR: Could not find a version that satisfies the requirement x==1 (from versions: 2.0, 3.0)\n"
            "ERROR: No matching distribution found for x==1"
        )
        checks.append(
            {
                "id": "pip_failure_classify",
                "ok": network_case["kind"] == "network" and version_case["kind"] == "version" and blocked_case["kind"] == "blocked" and blocked_case.get("statusCode") == 403 and "403" in blocked_case["message"] and "tuna.tsinghua" in blocked_case["message"],
                "detail": [network_case, blocked_case, version_case],
            }
        )
        wheel = _pick_probe_wheel(
            '<a href="../../packages/pymupdf-1.24.14-cp39-abi3-win_amd64.whl#sha256=x">x</a>'
            '<a href="../../packages/pymupdf-1.24.14.tar.gz">s</a>',
            "https://mirror/simple/pymupdf/",
        )
        checks.append({"id": "probe_pick_wheel", "ok": wheel.endswith("pymupdf-1.24.14-cp39-abi3-win_amd64.whl"), "detail": wheel})

        wheels_probe = Path(tmp) / "wheels"
        wheels_probe.mkdir()
        (wheels_probe / "dummy-1.0-py3-none-any.whl").write_bytes(b"")
        old_wheels = os.environ.get("BIDGENIE_WHEELS_DIR")
        os.environ["BIDGENIE_WHEELS_DIR"] = str(wheels_probe)
        try:
            detected_wheels = _offline_wheels_dirs()
            download_dir = _wheels_download_dir()
        finally:
            if old_wheels is None:
                os.environ.pop("BIDGENIE_WHEELS_DIR", None)
            else:
                os.environ["BIDGENIE_WHEELS_DIR"] = old_wheels
        checks.append(
            {
                "id": "offline_wheels_detect",
                "ok": bool(detected_wheels) and detected_wheels[0] == wheels_probe.resolve() and download_dir == wheels_probe.resolve(),
                "detail": {"dirs": [str(item) for item in detected_wheels], "downloadDir": str(download_dir)},
            }
        )
        # P1-2：预算按实测速度估算
        budget = _budget_seconds({"kbPerSec": 1000.0}, 100.0, 5000.0, None)
        capped = _budget_seconds({"kbPerSec": 10.0}, 100.0, 5000.0, None)
        override_budget = _budget_seconds({"kbPerSec": 1000.0}, 100.0, 5000.0, 120.0)
        checks.append({"id": "budget_from_speed", "ok": 150.0 < budget < 200.0 and capped == 900.0 and override_budget == 120.0, "detail": [budget, capped, override_budget]})

        # P2-1：运行中任务归属（start 无终态）→ E_BUSY 可带 jobId
        ws2 = Path(tmp) / "ws2"
        log_dir = ws2 / "dsh" / "logs"
        log_dir.mkdir(parents=True)
        running_log = log_dir / "env-repair-20261214162932-dn2b.jsonl"
        running_log.write_text(
            json.dumps({"at": datetime.now().astimezone().isoformat(timespec="seconds"), "jobId": "job-running", "event": "start"}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        running = _running_repair_job(ws2)
        with running_log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"at": datetime.now().astimezone().isoformat(timespec="seconds"), "jobId": "job-running", "event": "done"}, ensure_ascii=False) + "\n")
        finished = _running_repair_job(ws2)
        checks.append({"id": "running_job_attribution", "ok": running.get("jobId") == "job-running" and finished == {}, "detail": {"running": running, "finished": finished}})

        # P0-1：config.json 的 pipIndexUrls 真的被读到并优先于自动镜像
        config_path = dsh_home / "data" / "bidgenie" / "config.json"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(json.dumps({"pipIndexUrls": ["https://config-file/simple"]}, ensure_ascii=False), encoding="utf-8")
        loaded_config, config_error = _load_repair_config()
        file_candidates = _pip_index_candidates(probe_actions, pip=[], config=loaded_config, pip_config="https://pypi.org/simple")
        checks.append(
            {
                "id": "config_file_override",
                "ok": not config_error
                and [item["indexUrl"] for item in file_candidates][:2] == ["https://config-file/simple", "https://f1/simple"]
                and config_path.exists(),
                "detail": file_candidates,
            }
        )
        config_path.unlink(missing_ok=True)

        failed = [item for item in checks if not item["ok"]]
        return {"ok": not failed, "command": "env_repair_selftest", "checks": checks, "failed": len(failed)}
    finally:
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(tmp, ignore_errors=True)


def build_parser() -> argparse.ArgumentParser:
    parser = errors.CliParser(prog="bg_env_repair.py", description="BidGenie 环境修复：plan/apply/verify/rollback/probe-mirrors/--selftest")
    errors.add_common_args(parser)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--plan", action="store_true", help="分组输出可修复动作（auto/assisted/manual/pluginDefect）")
    group.add_argument("--apply", action="store_true", help="执行白名单 auto 修复（必须 --yes）")
    group.add_argument("--verify", action="store_true", help="对比最近修复日志与当前 env-check")
    group.add_argument("--rollback", action="store_true", help="恢复最近 .broken-<ts> 备份")
    group.add_argument("--probe-mirrors", action="store_true", help="只对镜像表测速并打印结果（不安装）")
    group.add_argument("--selftest", action="store_true", help="不联网自检")
    parser.add_argument("--workspace", help="工作区根的绝对路径")
    parser.add_argument("--item", action="append", dest="items", metavar="ID", help="目标检查项（可重复）；--apply 必填，取检查项 ID（如 pdf_libraries/word_com）")
    parser.add_argument("--yes", action="store_true", help="确认执行修复（写 data pylibs）")
    parser.add_argument("--pip", help="pip 可执行路径（测试可注入 fake pip）")
    parser.add_argument("--index-url", help="本次修复的 pip 索引（最高优先级；逗号分隔可多个）")
    parser.add_argument("--total-timeout", type=float, default=None, help="总下载/安装预算秒（默认配置或 1140s；--timeout 仍是文件锁等待上限）")
    parser.add_argument("--per-source-timeout", type=float, default=0, help="单源预算秒（0=按实测速度自动估算）")
    parser.add_argument("--no-probe", action="store_true", help="跳过镜像测速，按配置顺序尝试")
    parser.add_argument("--min-kbps", type=float, default=None, help="测速低于该值视为慢源并跳过（默认 60）")
    return parser


def handle(args: argparse.Namespace) -> dict[str, Any]:
    if getattr(args, "selftest", False):
        return run_selftest()
    if getattr(args, "probe_mirrors", False):
        actions_doc = load_actions()
        config, config_error = _load_repair_config()
        result = probe_mirrors(actions_doc, config=config, min_kbps=getattr(args, "min_kbps", None))
        result["configPath"] = str(repair_config_path())
        result["configError"] = config_error
        return result
    if not args.workspace:
        raise errors.BgError(errors.E_USAGE, "缺少 --workspace", hint="传入工作区根的绝对路径")
    config, _config_error = _load_repair_config()
    if args.plan:
        pip_command = [getattr(args, "pip")] if getattr(args, "pip", None) else [sys.executable, "-m", "pip"]
        return plan_repair(args.workspace, pip=pip_command, config=config)
    if args.apply:
        item_ids = list(getattr(args, "items", None) or [])
        if not item_ids:
            raise errors.BgError(errors.E_USAGE, "--apply 需要 --item（可重复）", hint="先 --plan 看 auto 组；--item 取检查项 ID（如 pdf_libraries、word_com），不是动作 ID")
        pip_command = [getattr(args, "pip")] if getattr(args, "pip", None) else None
        total_timeout = getattr(args, "total_timeout", None)
        if total_timeout is None:
            total_timeout = _configured_total_timeout(load_actions(), config)
        return apply_repair(
            args.workspace,
            item_ids=item_ids,
            yes=bool(args.yes),
            pip_command=pip_command,
            timeout_seconds=float(total_timeout),
            per_source_timeout=(float(args.per_source_timeout) if getattr(args, "per_source_timeout", 0) else None),
            lock_timeout_seconds=errors.timeout_value(args),
            index_url=getattr(args, "index_url", None),
            probe=not bool(getattr(args, "no_probe", False)),
            min_kbps=getattr(args, "min_kbps", None),
        )
    if args.verify:
        return verify_repair(args.workspace)
    if args.rollback:
        return rollback_repair(args.workspace)
    raise errors.BgError(errors.E_USAGE, "缺少动作", hint="--plan / --apply / --verify / --rollback / --probe-mirrors / --selftest")


def main(argv: list[str] | None = None) -> int:
    deps.ensure_dependency_path()
    return errors.run_cli(argv, parser=build_parser(), handler=handle, script_name="bg_env_repair.py")


if __name__ == "__main__":
    sys.exit(main())
