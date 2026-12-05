# -*- coding: utf-8 -*-
"""系统盘点模块 v3.6 —— 只读，绝不修改系统。

借鉴 C盘清理精灵的"启动项 / 程序搬家 / 驱动 / 还原点 / 页面文件"等能力，
但只做**可读清单 + 风险标注 + 导出报告**：
  - 启动项：复用 systemtools.get_startup_items，再补启动文件夹
  - 已安装程序：复用 systemtools.get_installed_programs，可估算安装目录大小
  - 计划任务：schtasks /query（只读查询）
  - 系统服务 / 内核驱动：注册表 CurrentControlSet\\Services（只读枚举）
  - 驱动包：DriverStore\\FileRepository 目录（只读枚举）
  - 页面文件 / 用户目录位置：注册表读取，标注是否位于 C 盘
  - 磁盘类型：GetDriveTypeW（本地/可移动/网络/光驱/RAM）
  - 安装器残留 / 大安装包：下载目录、Temp、ProgramData 只读扫描

设计原则：
  1. 所有 section 独立 try/except，一项失败不影响整体报告
  2. 不调用任何写注册表 / 删文件 / 禁用服务的 API
  3. 系统自带组件标注 is_system=True，提示"关键系统项勿手动改动"
  4. 大小估算默认关闭，避免扫描过慢；需要时显式 with_sizes=True
"""

import os
import re
import ctypes
from datetime import datetime
from typing import Dict, List, Optional, Callable

try:
    import winreg
    HAS_WINREG = True
except ImportError:  # pragma: no cover - 非 Windows
    winreg = None
    HAS_WINREG = False

try:
    from systemtools import get_installed_programs, get_startup_items, _dir_size_fast
except ImportError:  # 引擎目录里可能没有 systemtools，降级为空
    get_installed_programs = lambda: []
    get_startup_items = lambda: []
    _dir_size_fast = lambda p: 0

SECTIONS = ("programs", "startup", "tasks", "services", "drivers",
            "paths", "drives", "installers")


def _expand(path: str) -> str:
    try:
        return os.path.expandvars(str(path).rstrip('"'))
    except Exception:
        return str(path)


def _is_system_path(path: str) -> bool:
    p = (path or "").lower()
    return ("\\windows\\" in p or p.startswith("c:\\windows") or
            "\\system32\\" in p or "\\winsxs\\" in p or p.startswith("hk") or
            "\\program files" in p or "\\programdata\\" in p)


def _safe_call(fn, warnings: List[str], section: str, default):
    try:
        return fn()
    except Exception as exc:  # 单项失败不影响整体
        warnings.append(f"{section}: {type(exc).__name__}: {exc}")
        return default


# ------------------------------- 各 section -------------------------------

def _collect_programs(with_sizes: bool) -> List[dict]:
    out = []
    for p in get_installed_programs() or []:
        loc = _expand(getattr(p, "install_location", "") or "")
        size_mb = 0
        if with_sizes and loc and os.path.isdir(loc):
            size_mb = round(_dir_size_fast(loc) / (1024 * 1024), 1)
        out.append({
            "name": getattr(p, "name", ""),
            "publisher": getattr(p, "publisher", ""),
            "version": getattr(p, "version", ""),
            "location": loc,
            "estimated_size_mb": getattr(p, "estimated_size_mb", 0) or size_mb,
            "uninstall_string": getattr(p, "uninstall_string", ""),
            "registry_key": getattr(p, "registry_key", ""),
            "root": getattr(p, "registry_root", ""),
            "is_system": _is_system_path(loc),
        })
    out.sort(key=lambda x: (-(x.get("estimated_size_mb") or 0), x["name"].lower()))
    return out


def _collect_startup() -> List[dict]:
    out = []
    for s in get_startup_items() or []:
        out.append({
            "name": getattr(s, "name", ""),
            "command": getattr(s, "command", ""),
            "location": getattr(s, "location", ""),
            "kind": "registry",
            "enabled": not getattr(s, "name", "").startswith("__disabled__"),
            "is_system": _is_system_path(getattr(s, "command", "")),
        })
    # 启动文件夹（只读列出快捷方式）
    folders = []
    try:
        folders.append(("用户启动文件夹", os.path.join(
            os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")))
        folders.append(("所有用户启动文件夹", os.path.join(
            os.environ.get("PROGRAMDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")))
    except Exception:
        pass
    for label, folder in folders:
        if not folder or not os.path.isdir(folder):
            continue
        try:
            with os.scandir(folder) as it:
                for e in it:
                    if e.name.lower().endswith((".lnk", ".url", ".bat", ".cmd")):
                        out.append({
                            "name": e.name.rsplit(".", 1)[0],
                            "command": e.path,
                            "location": label,
                            "kind": "startup_folder",
                            "enabled": True,
                            "is_system": False,
                        })
        except OSError:
            continue
    return out


def _collect_tasks() -> List[dict]:
    """只读枚举计划任务：直接读 %SystemRoot%\\System32\\Tasks 下的 XML 定义。

    不调用 schtasks.exe（避免依赖外部程序/管理员权限，也不会修改任务）。
    """
    out: List[dict] = []
    root = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                        "System32", "Tasks")
    if not os.path.isdir(root):
        return out
    try:
        for dirpath, _dirnames, filenames in os.walk(root):
            for fn in filenames:
                if fn.startswith("~$") or "." in fn:
                    continue
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, root)
                name = "\\" + rel.replace("\\", "\\")
                command = ""
                try:
                    # 只读前 8KB，提取 <Command> 作为定位线索
                    with open(full, "r", encoding="utf-8", errors="ignore") as fh:
                        head = fh.read(8192)
                    m = re.search(r"<Command>(.*?)</Command>", head, re.I | re.S)
                    if m:
                        command = m.group(1).strip()
                except OSError:
                    pass
                out.append({
                    "name": name,
                    "next_run": "",
                    "status": "已定义",
                    "command": command,
                    "definition": full,
                    "kind": "scheduled_task",
                    "is_system": rel.lower().startswith("microsoft\\"),
                })
    except OSError:
        pass
    out.sort(key=lambda x: x["name"].lower())
    return out


def _collect_services() -> List[dict]:
    out: List[dict] = []
    if not HAS_WINREG:
        return out
    path = r"SYSTEM\CurrentControlSet\Services"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                try:
                    name = winreg.EnumKey(key, i)
                    with winreg.OpenKey(key, name) as sk:
                        def val(key_name, default=""):
                            try:
                                v, _ = winreg.QueryValueEx(sk, key_name)
                                return v if isinstance(v, str) else str(v)
                            except OSError:
                                return default
                        start = val("Start")
                        typ = val("Type")
                        try:
                            start_i, type_i = int(start), int(typ)
                        except (TypeError, ValueError):
                            continue
                        # Start: 2=自动, 1=系统
                        # Type: 0x10=OWN_PROCESS, 0x20=SHARE_PROCESS；
                        # 0x110/0x120 只是多了 INTERACTIVE 位，须用 0x30 掩码判断
                        if start_i not in (1, 2) or (type_i & 0x30) not in (0x10, 0x20):
                            continue
                        image = _expand(val("ImagePath"))
                        out.append({
                            "name": name,
                            "display_name": val("DisplayName") or name,
                            "start": "自动" if start_i == 2 else "系统",
                            "image_path": image,
                            "description": val("Description")[:160],
                            "is_system": _is_system_path(image),
                        })
                except OSError:
                    continue
    except OSError:
        pass
    out.sort(key=lambda x: (not x["is_system"], x["name"].lower()))
    return out


def _collect_drivers(with_sizes: bool) -> List[dict]:
    out: List[dict] = []
    if HAS_WINREG:
        path = r"SYSTEM\CurrentControlSet\Services"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, name) as sk:
                            def val(key_name, default=""):
                                try:
                                    v, _ = winreg.QueryValueEx(sk, key_name)
                                    return v if isinstance(v, str) else str(v)
                                except OSError:
                                    return default
                            try:
                                typ, start = int(val("Type")), int(val("Start"))
                            except (TypeError, ValueError):
                                continue
                            if (typ & 0x0F) != 1 or start > 3:  # 内核驱动，已加载/手动/禁用
                                continue
                            out.append({
                                "name": name,
                                "display_name": val("DisplayName") or name,
                                "image_path": _expand(val("ImagePath")),
                                "start": {0: "引导", 1: "系统", 2: "自动", 3: "手动"}.get(start, str(start)),
                                "source": "service_registry",
                                "is_system": _is_system_path(val("ImagePath")),
                            })
                    except OSError:
                        continue
        except OSError:
            pass
    # DriverStore 目录占用（真正吃 C 盘的部分）
    store = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                         "System32", "DriverStore", "FileRepository")
    if os.path.isdir(store):
        packages = []
        try:
            with os.scandir(store) as it:
                for e in it:
                    if not e.is_dir(follow_symlinks=False):
                        continue
                    mb = 0.0
                    if with_sizes:
                        try:
                            mb = round(_dir_size_fast(e.path) / (1024 * 1024), 1)
                        except Exception:
                            pass
                    packages.append({"name": e.name, "size_mb": mb,
                                     "path": e.path, "source": "driverstore"})
        except OSError:
            pass
        packages.sort(key=lambda x: -x["size_mb"])
        out.extend(packages[:300])
    return out


def _collect_paths() -> dict:
    data: dict = {"paging_files": [], "shell_folders": [], "shell_folders_on_c": []}
    if not HAS_WINREG:
        return data
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management") as key:
            v, _ = winreg.QueryValueEx(key, "PagingFiles")
            values = v if isinstance(v, (list, tuple)) else [v]
            for item in values:
                parts = str(item).split()
                data["paging_files"].append({
                    "path": _expand(parts[0]) if parts else str(item),
                    "initial_mb": parts[1] if len(parts) > 1 else "",
                    "max_mb": parts[2] if len(parts) > 2 else "",
                    "on_c": bool(parts and parts[0].lower().startswith("c:")),
                })
    except OSError:
        pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                try:
                    name, value, _ = winreg.EnumValue(key, i)
                    path = _expand(value)
                    rec = {"name": name, "path": path,
                           "on_c": path.lower().startswith("c:\\")}
                    data["shell_folders"].append(rec)
                    if rec["on_c"]:
                        data["shell_folders_on_c"].append(rec)
                except OSError:
                    continue
    except OSError:
        pass
    data["shell_folders"].sort(key=lambda x: x["name"])
    data["shell_folders_on_c"].sort(key=lambda x: x["name"])
    return data


def _collect_drives() -> List[dict]:
    types = {0: "未知", 1: "无此盘", 2: "可移动", 3: "本地磁盘",
             4: "网络磁盘", 5: "光驱", 6: "RAM 磁盘"}
    out = []
    kernel = getattr(ctypes, "windll", None)
    if kernel is None:
        return out
    try:
        bitmask = kernel.kernel32.GetLogicalDrives()
    except Exception:
        return out
    for i in range(26):
        if not bitmask & (1 << i):
            continue
        letter = f"{chr(ord('A') + i)}:"
        try:
            dtype = kernel.kernel32.GetDriveTypeW(ctypes.c_wchar_p(letter + "\\"))
        except Exception:
            dtype = 0
        total = free = 0
        try:
            f = ctypes.c_ulonglong(0)
            t = ctypes.c_ulonglong(0)
            ok = kernel.kernel32.GetDiskFreeSpaceExW(
                ctypes.c_wchar_p(letter + "\\"), ctypes.pointer(f),
                ctypes.pointer(t), None)
            if ok:
                free, total = f.value, t.value
        except Exception:
            pass
        label = types.get(dtype, "未知")
        out.append({
            "drive": letter,
            "type": label,
            "total_gb": round(total / 1024**3, 1) if total else 0,
            "free_gb": round(free / 1024**3, 1) if total else 0,
            "free_percent": round(free / total * 100, 1) if total else 0,
            # 参考软件提示：SSD 不需要碎片整理。是否 SSD 由用户/任务管理器确认。
            "note": "固态硬盘无需碎片整理" if label == "本地磁盘" else "",
        })
    return out


def _collect_installers() -> dict:
    result: dict = {"large_installers": [], "uninstall_residuals": []}
    roots = []
    for env in ("USERPROFILE", "TEMP", "TMP", "PROGRAMDATA"):
        p = os.environ.get(env, "")
        if p and os.path.isdir(p):
            roots.append((env, p, 2 if env == "PROGRAMDATA" else 1))
    seen = set()
    for label, root, depth in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            rel_depth = dirpath[len(root):].count(os.sep)
            if rel_depth >= depth:
                dirnames[:] = []
            dirnames[:] = [d for d in dirnames if d.lower() not in
                           ("node_modules", "__pycache__", ".git", "windowsapps")]
            for fn in filenames:
                if not fn.lower().endswith((".msi", ".exe", ".zip", ".7z", ".iso")):
                    continue
                if not re.search(r"setup|install|msi|安装包|安装程序|update|driver", fn, re.I):
                    continue
                full = os.path.join(dirpath, fn)
                if full in seen:
                    continue
                seen.add(full)
                try:
                    size = os.path.getsize(full)
                except OSError:
                    continue
                if size < 20 * 1024 * 1024:  # 只报 >20MB 的安装包
                    continue
                result["large_installers"].append({
                    "name": fn, "path": full,
                    "size_mb": round(size / 1024**2, 1), "found_in": label,
                })
            if len(result["large_installers"]) >= 100:
                break
        if len(result["large_installers"]) >= 100:
            break
    result["large_installers"].sort(key=lambda x: -x["size_mb"])

    # 卸载注册表里 InstallLocation 已消失的程序 = 可能的卸载残留
    for p in get_installed_programs() or []:
        loc = _expand(getattr(p, "install_location", "") or "")
        if loc and len(loc) > 6 and not os.path.exists(loc):
            result["uninstall_residuals"].append({
                "name": getattr(p, "name", ""),
                "location": loc,
                "registry_key": getattr(p, "registry_key", ""),
                "note": "卸载项仍存在但安装目录已消失（仅报告，未删除）",
            })
    return result


# ------------------------------- 对外 API -------------------------------

def collect_inventory(sections=None, with_sizes: bool = False,
                      progress: Optional[Callable[[str, int], None]] = None) -> dict:
    """执行只读系统盘点。

    Args:
        sections: 需要的 section 名列表；None 表示全部。
        with_sizes: 是否估算程序/驱动目录大小（较慢）。
        progress: 可选回调 (章节名, 完成百分比)。

    Returns:
        JSON 可序列化的报告字典。
    """
    wanted = list(sections) if sections else list(SECTIONS)
    wanted = [s for s in wanted if s in SECTIONS]
    warnings: List[str] = []
    report: dict = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "read_only": True,
        "with_sizes": bool(with_sizes),
        "warnings": warnings,
    }
    builders = {
        "programs": lambda: _collect_programs(with_sizes),
        "startup": _collect_startup,
        "tasks": _collect_tasks,
        "services": _collect_services,
        "drivers": lambda: _collect_drivers(with_sizes),
        "paths": _collect_paths,
        "drives": _collect_drives,
        "installers": _collect_installers,
    }
    for idx, sec in enumerate(wanted):
        if progress:
            progress(sec, int((idx + 1) / len(wanted) * 100))
        report[sec] = _safe_call(builders[sec], warnings, sec,
                                 [] if sec != "paths" else {})
    if "tasks" in wanted and not report.get("tasks"):
        warnings.append("计划任务：当前权限未读到定义（Tasks 目录为空且 TaskCache 拒绝访问），"
                        "如需完整清单请以管理员身份运行")
    report["summary"] = {
        "programs": len(report.get("programs", [])),
        "startup": len(report.get("startup", [])),
        "tasks": len(report.get("tasks", [])),
        "services": len(report.get("services", [])),
        "drivers": len(report.get("drivers", [])),
        "shell_folders_on_c": len(report.get("paths", {}).get("shell_folders_on_c", [])),
        "paging_on_c": sum(1 for p in report.get("paths", {}).get("paging_files", [])
                           if p.get("on_c")),
        "large_installers": len(report.get("installers", {}).get("large_installers", [])),
        "uninstall_residuals": len(report.get("installers", {}).get("uninstall_residuals", [])),
    }
    return report


def format_inventory_md(report: dict) -> str:
    """把盘点报告转成 Markdown（供导出/查看）。"""
    s = report.get("summary", {})
    lines = [
        "# 系统盘点报告", "",
        f"- 生成时间：{report.get('generated_at', '')}",
        "- 扫描模式：**只读**（未修改启动项、服务、驱动或任何文件）", "",
        "## 概览", "",
        "| 项目 | 数量 |", "| --- | ---: |",
        f"| 已安装程序 | {s.get('programs', 0)} |",
        f"| 启动项 | {s.get('startup', 0)} |",
        f"| 计划任务 | {s.get('tasks', 0)} |",
        f"| 自动启动服务 | {s.get('services', 0)} |",
        f"| 驱动项 | {s.get('drivers', 0)} |",
        f"| 位于 C 盘的用户目录 | {s.get('shell_folders_on_c', 0)} |",
        f"| 位于 C 盘的页面文件 | {s.get('paging_on_c', 0)} |",
        f"| 大安装包（>20MB） | {s.get('large_installers', 0)} |",
        f"| 卸载残留 | {s.get('uninstall_residuals', 0)} |", "",
    ]
    if report.get("warnings"):
        lines += ["## 扫描警告", ""] + [f"- {w}" for w in report["warnings"]] + [""]

    def table(title, rows, columns, limit=40):
        lines.append(f"## {title}")
        lines.append("")
        if not rows:
            lines.append("_无_")
            lines.append("")
            return
        lines.append("| " + " | ".join(c[0] for c in columns) + " |")
        lines.append("| " + " | ".join("---" for _ in columns) + " |")
        for row in rows[:limit]:
            cells = []
            for _, key in columns:
                v = row.get(key, "")
                v = str(v).replace("|", "\\|").replace("\n", " ")
                if len(v) > 80:
                    v = v[:77] + "..."
                cells.append(v)
            lines.append("| " + " | ".join(cells) + " |")
        if len(rows) > limit:
            lines.append(f"_仅显示前 {limit} 项，完整数据请导出 JSON_")
        lines.append("")

    table("启动项", report.get("startup", []),
          [("名称", "name"), ("类型", "kind"), ("位置", "location"),
           ("命令", "command"), ("系统项", "is_system")])
    table("已安装程序", report.get("programs", []),
          [("名称", "name"), ("发布者", "publisher"), ("版本", "version"),
           ("大小(MB)", "estimated_size_mb"), ("安装位置", "location")])
    table("计划任务", report.get("tasks", []),
          [("名称", "name"), ("状态", "status"), ("下次运行", "next_run")])
    table("自动启动服务", report.get("services", []),
          [("名称", "name"), ("显示名", "display_name"), ("启动", "start"),
           ("映像路径", "image_path")])
    table("驱动 / 驱动包", report.get("drivers", []),
          [("名称", "name"), ("显示名", "display_name"), ("来源", "source"),
           ("大小(MB)", "size_mb")])
    paths = report.get("paths", {})
    lines += ["## 页面文件与用户目录位置", ""]
    lines.append("| 类型 | 名称 | 路径 | 在 C 盘 |")
    lines.append("| --- | --- | --- | --- |")
    for p in paths.get("paging_files", []):
        lines.append(f"| 页面文件 | - | {p.get('path','')} | {'是' if p.get('on_c') else '否'} |")
    for p in paths.get("shell_folders", [])[:40]:
        lines.append(f"| 用户目录 | {p.get('name','')} | {p.get('path','')} | "
                     f"{'是' if p.get('on_c') else '否'} |")
    lines.append("")
    ins = report.get("installers", {})
    table("大安装包（>20MB，仅报告）", ins.get("large_installers", []),
          [("文件", "name"), ("大小(MB)", "size_mb"), ("路径", "path")], 30)
    table("卸载残留（仅报告）", ins.get("uninstall_residuals", []),
          [("程序", "name"), ("残留目录", "location")], 30)
    table("磁盘", report.get("drives", []),
          [("盘符", "drive"), ("类型", "type"), ("总容量(GB)", "total_gb"),
           ("可用(GB)", "free_gb"), ("可用率%", "free_percent"), ("提示", "note")])
    lines += [
        "---", "",
        "> 安全提示：以上均为只读盘点。禁用启动项 / 卸载程序 / 迁移页面文件 / "
        "修改用户目录均需单独显式确认并先备份；本工具不会自动执行这些高风险操作。",
    ]
    return "\n".join(lines)
