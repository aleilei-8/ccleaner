#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CCleaner headless CLI — 安全的 C 盘清理与磁盘分析（供 WorkBuddy 技能调用）。

仅支持 Windows。引擎位于 ./engine（从 CCleaner 项目复制的 scanner/cleaner/
config/utils/quarantine/analyzer，无 GUI 依赖，可无界面运行）。

安全模型（三层防护，绝不误删）：
  1. 只处理"安全类别"：default_enabled 且 clean_target != "command" 且
     requires_admin 为假。这会自动排除 WinSxS/系统还原点/休眠文件/Windows.old
     等需管理员的高危命令类，以及微信/QQ 等默认关闭的高危缓存。
  2. 隔离模式默认开启：被清理的文件先移入恢复站（隔离区），而非永久删除；
     除非显式传 --purge（不建议无人值守时使用）。
  3. 不传 --yes 绝不删除：默认只做 dry-run（模拟），仅汇报可释放空间。

子命令：
  status            查看磁盘用量（总/已用/可用/使用率）
  scan              扫描安全类别可清理项，汇报数量与大小
  clean             实际清理（需 --yes）；默认隔离模式，可恢复
  analyze           只读分析 C 盘顶级目录占用（不删任何东西）
  open-gui          启动 CCleaner 图形界面（交互式，需 CCLEANER_HOME 或项目路径）

所有命令支持 --json 输出结构化结果，方便 Agent 解析。
"""
import os
import sys
import json
import argparse
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(HERE, "engine")
if os.path.isdir(ENGINE) and ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)

WINDOWS = sys.platform.startswith("win32") or sys.platform.startswith("win")


def require_windows():
    if not WINDOWS:
        sys.stderr.write("Error: CCleaner CLI 仅支持 Windows。\n")
        sys.exit(2)


def _modules():
    from config import get_default_categories
    from scanner import Scanner
    from cleaner import Cleaner
    from utils import format_size
    return get_default_categories, Scanner, Cleaner, format_size


def safe_category_names():
    get_default_categories, _, _, _ = _modules()
    cats = get_default_categories()
    names = []
    for name, c in cats.items():
        if c.get("default_enabled") is not True:
            continue
        if c.get("clean_target") == "command":
            continue
        if c.get("requires_admin"):
            continue
        names.append(name)
    return names


def disk_usage(drive="C:"):
    import ctypes
    folder = drive + "\\"
    if WINDOWS:
        free_b = ctypes.c_ulonglong(0)
        total_b = ctypes.c_ulonglong(0)
        ctypes.windll.kernel32.GetDiskFreeSpaceExW(
            ctypes.c_wchar_p(folder),
            ctypes.pointer(free_b),
            ctypes.pointer(total_b),
            None,
        )
        free, total = free_b.value, total_b.value
    else:
        st = shutil.disk_usage(folder)
        free, total = st.free, st.total
    used = total - free
    return total, used, free


def _dir_size(path, max_depth=2, _depth=0):
    total = 0
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    if e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
                    elif _depth < max_depth and e.is_dir(follow_symlinks=False):
                        total += _dir_size(e.path, max_depth, _depth + 1)
                except (PermissionError, OSError):
                    continue
    except (PermissionError, OSError):
        pass
    return total


# ----------------------------- 子命令实现 -----------------------------

def cmd_status(args):
    require_windows()
    _, _, _, format_size = _modules()
    total, used, free = disk_usage(args.drive)
    pct = (used / total * 100) if total else 0
    if args.json:
        print(json.dumps({
            "drive": args.drive, "total": total, "used": used,
            "free": free, "used_percent": round(pct, 1),
        }, ensure_ascii=False))
    else:
        print("磁盘 %s: 总 %s / 已用 %s (%.1f%%) / 可用 %s" % (
            args.drive, format_size(total), format_size(used), pct, format_size(free)))
        if pct >= 90:
            print("⚠️ 空间紧张（≥90%），建议清理。")
        elif pct >= 75:
            print("ℹ️ 空间偏满（≥75%），可考虑清理。")
    return 0


def cmd_scan(args):
    require_windows()
    get_default_categories, Scanner, _, format_size = _modules()
    names = safe_category_names()
    scanner = Scanner()
    results = scanner.scan_categories(names)
    rows, total_count, total_size = [], 0, 0
    for name, sc in results.items():
        if sc.enabled and sc.files:
            rows.append((name, sc.file_count, sc.total_size))
            total_count += sc.file_count
            total_size += sc.total_size
    if args.json:
        print(json.dumps({
            "categories": [{"name": n, "count": c, "size": s} for n, c, s in rows],
            "total_count": total_count, "total_size": total_size,
        }, ensure_ascii=False))
    else:
        for n, c, s in rows:
            print("- %s: %d 项, %s" % (n, c, format_size(s)))
        print("可安全清理合计: %d 项, %s（隔离模式，可一键恢复）" % (
            total_count, format_size(total_size)))
    return 0


def cmd_clean(args):
    require_windows()
    get_default_categories, Scanner, Cleaner, _ = _modules()
    names = safe_category_names()
    scanner = Scanner()
    results = scanner.scan_categories(names)
    safe = {
        n: sc for n, sc in results.items()
        if sc.enabled and sc.files and not sc.requires_admin and sc.clean_target != "command"
    }
    dry = not args.yes
    cleaner = Cleaner()
    result = cleaner.clean_categories(safe, dry_run=dry, use_quarantine=not args.purge)
    if args.json:
        print(json.dumps({
            "dry_run": dry, "deleted": result.files_deleted,
            "freed": result.size_freed, "skipped": result.files_skipped,
            "quarantined": not args.purge,
        }, ensure_ascii=False))
    else:
        print(result.summary())
        if dry:
            print("（以上为模拟结果，未实际删除。加 --yes 才真正清理；默认进入隔离区，可在恢复站还原。）")
        elif not args.purge:
            print("已移入隔离区（非永久删除）。确认无误后可在恢复站永久清除；如需还原也可一键恢复。")
    return 0


def cmd_analyze(args):
    require_windows()
    _, _, _, format_size = _modules()
    drive = args.drive + "\\"
    total, used, free = disk_usage(args.drive)
    print("磁盘 %s: 总 %s / 已用 %s / 可用 %s" % (
        args.drive, format_size(total), format_size(used), format_size(free)))
    print("C 盘顶级目录占用（只读，不删除）：")
    rows = []
    try:
        with os.scandir(drive) as it:
            for e in it:
                if e.is_dir(follow_symlinks=False):
                    try:
                        rows.append((e.name, _dir_size(e.path, max_depth=2)))
                    except (PermissionError, OSError):
                        continue
    except (PermissionError, OSError) as e:
        print("  (无法枚举 %s: %s)" % (drive, e))
    rows.sort(key=lambda x: x[1], reverse=True)
    for n, s in rows[:15]:
        print("  %s: %s" % (n, format_size(s)))
    return 0


def cmd_open_gui(args):
    require_windows()
    # 优先使用技能包内自带的 GUI（已随技能合并，最可靠）
    local_main = os.path.join(HERE, "main.py")
    if os.path.isfile(local_main):
        import subprocess
        subprocess.Popen([sys.executable, local_main])
        print("已启动 CCleaner 图形界面: %s" % local_main)
        return 0
    # 回退：环境变量或原项目路径
    home = os.environ.get("CCLEANER_HOME")
    if not home:
        cand = os.path.normpath(os.path.join(HERE, "..", "..", "..", "WorkBuddy",
                                            "2026-05-24-task-23", "c-cleaner"))
        if os.path.isfile(os.path.join(cand, "main.py")):
            home = cand
    main_py = os.path.join(home, "main.py") if home else ""
    if home and os.path.isfile(main_py):
        import subprocess
        subprocess.Popen([sys.executable, main_py])
        print("已启动 CCleaner 图形界面: %s" % main_py)
        return 0
    print("未找到 CCleaner 图形界面（main.py）。请设置环境变量 CCLEANER_HOME 指向 CCleaner 项目目录，"
          "或自行运行 'python main.py'。")
    return 1


def main():
    p = argparse.ArgumentParser(
        prog="ccleaner", description="CCleaner headless CLI — 安全 C 盘清理与磁盘分析")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("status", "scan", "clean", "analyze", "open-gui"):
        sp = sub.add_parser(name)
        sp.add_argument("--drive", default="C:")
        sp.add_argument("--json", action="store_true", help="输出 JSON（便于 Agent 解析）")
        if name == "clean":
            sp.add_argument("--yes", action="store_true", help="实际执行清理（否则仅模拟）")
            sp.add_argument("--purge", action="store_true",
                            help="永久删除而非隔离（不推荐无人值守使用）")
    args = p.parse_args()
    dispatch = {
        "status": cmd_status, "scan": cmd_scan, "clean": cmd_clean,
        "analyze": cmd_analyze, "open-gui": cmd_open_gui,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
