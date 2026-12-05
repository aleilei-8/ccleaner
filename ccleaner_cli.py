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
  snapshot          保存一份磁盘空间快照（只读，供 compare 使用）
  compare           对比两份空间快照，找出增长/释放最多的目录与文件
  explain           离线解读一条清理规则的安全边界（不上传任何数据）
  health            11 因素健康度评分（100 分制 + 五档 + 针对性建议，只读）
  duplicates        三级哈希查找重复文件（只读，仅报告不删除）
  migrate-app       软件数据目录迁移：移到其他盘 + 目录联接回填（需管理员）
  inventory         只读系统盘点：启动项/程序/计划任务/服务/驱动/页面文件/用户目录/大安装包
  open-gui          启动 CCleaner 图形界面（交互式，需 CCLEANER_HOME 或项目路径）

所有命令支持 --json 输出结构化结果，方便 Agent 解析。
"""
import os
import sys
import json
import time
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
    get_default_categories, Scanner, Cleaner, format_size = _modules()
    names = safe_category_names()
    # v3.6：清理前后可用空间对比（借鉴 C盘清理精灵的"清理前/清理后可用"提示）
    _total, _used, free_before = disk_usage(args.drive)
    scanner = Scanner()
    results = scanner.scan_categories(names)
    safe = {
        n: sc for n, sc in results.items()
        if sc.enabled and sc.files and not sc.requires_admin and sc.clean_target != "command"
    }
    dry = not args.yes
    cleaner = Cleaner()
    result = cleaner.clean_categories(safe, dry_run=dry, use_quarantine=not args.purge)
    _total2, _used2, free_after = disk_usage(args.drive)
    space = {
        "before_free": free_before,
        "after_free": free_after,
        "actual_gain": free_after - free_before,
    }
    if args.json:
        print(json.dumps({
            "dry_run": dry, "deleted": result.files_deleted,
            "freed": result.size_freed, "skipped": result.files_skipped,
            "quarantined": not args.purge,
            "space": {
                "before_free": space["before_free"], "after_free": space["after_free"],
                "actual_gain": space["actual_gain"],
            },
        }, ensure_ascii=False))
    else:
        print(result.summary())
        print("清理前可用: %s → 清理后可用: %s（实际变化: %s%s）" % (
            format_size(free_before), format_size(free_after),
            "+" if space["actual_gain"] >= 0 else "", format_size(space["actual_gain"])))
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


def cmd_snapshot(args):
    """保存一份只读空间快照：只记录顶级目录大小，不做任何删除。"""
    require_windows()
    from snapshots import build_snapshot, save_snapshot, snapshot_dir
    _, _, _, format_size = _modules()
    drive = args.drive.rstrip(":\\/") + ":"
    root = drive + "\\"
    dirs = []
    try:
        with os.scandir(root) as it:
            for e in it:
                if not e.is_dir(follow_symlinks=False):
                    continue
                try:
                    size = _dir_size(e.path, max_depth=3)
                    count = sum(1 for _ in os.scandir(e.path))
                except (PermissionError, OSError):
                    continue
                dirs.append({"path": e.path, "name": e.name, "size": size,
                             "files": count, "children": []})
    except (PermissionError, OSError) as exc:
        print("无法枚举 %s: %s" % (root, exc))
        return 1
    dirs.sort(key=lambda d: d["size"], reverse=True)
    data = {
        "version": 1, "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "epoch": time.time(), "drive": drive, "label": args.label or "CLI 快照",
        "total_size": sum(d["size"] for d in dirs),
        "total_files": sum(d["files"] for d in dirs),
        "wasted_total": 0, "dirs": dirs, "large_files": [],
    }
    path = save_snapshot(data)
    print(json.dumps({"path": path, "total_size": data["total_size"],
                      "snapshot_dir": snapshot_dir()}, ensure_ascii=False)
          if args.json else "空间快照已保存：%s（总占用 %s）" % (
              path, format_size(data["total_size"])))
    return 0


def cmd_compare(args):
    """对比两份快照（默认最近两次），只读。"""
    from snapshots import list_snapshots, load_snapshot, compare_snapshots
    _, _, _, format_size = _modules()
    paths = list_snapshots(args.drive)
    if args.old and args.new:
        old_path, new_path = args.old, args.new
    elif len(paths) >= 2:
        old_path, new_path = paths[1], paths[0]
    else:
        print("至少需要两份快照。请先运行两次 'ccleaner snapshot'。")
        return 1
    try:
        diff = compare_snapshots(load_snapshot(old_path), load_snapshot(new_path),
                                 top_n=args.top)
    except Exception as exc:
        print("快照对比失败：%s" % exc)
        return 1
    if args.json:
        print(json.dumps({"old": old_path, "new": new_path, **diff}, ensure_ascii=False))
    else:
        delta = diff["total_delta"]
        print("快照：%s → %s" % (diff["old_time"], diff["new_time"]))
        print("总占用变化：%s%s（只读对比）" % (
            "+" if delta > 0 else "", format_size(delta)))
        print("增长最快的目录：")
        for c in diff["grown"][:10]:
            print("  +%s  %s  %s" % (format_size(c["delta"]), c["name"], c["path"]))
        print("释放最多的目录：")
        for c in diff["shrunk"][:10]:
            print("  %s  %s  %s" % (format_size(c["delta"]), c["name"], c["path"]))
        if diff["new_files"]:
            print("新增大文件：")
            for f in diff["new_files"][:10]:
                print("  +%s  %s" % (format_size(f["delta"]), f["path"]))
    return 0


def cmd_explain(args):
    """离线解读清理规则（不上传路径/数据）。"""
    from explain import explain_category
    get_default_categories, _, _, _ = _modules()
    cats = get_default_categories()
    if args.category in cats:
        text = explain_category(args.category, cats[args.category])
    else:
        matches = [n for n in cats if args.category.lower() in n.lower()]
        if not matches:
            print("未找到类别：%s（可用 'ccleaner scan' 查看类别名）" % args.category)
            return 1
        if len(matches) > 1 and not args.json:
            print("匹配到多个类别，取第一个：%s" % "、".join(matches))
        text = explain_category(matches[0], cats[matches[0]])
    print(text)
    return 0


def cmd_health(args):
    """只读健康度评分：11 因素加权 + 五档等级 + 针对性建议。"""
    require_windows()
    from health import compute_health
    _, Scanner, _, _ = _modules()
    total, used, free = disk_usage(args.drive)
    used_pct = used / total * 100 if total else 0
    # health 模型要的是"可用率"，disk_usage 得到的是"已用率"
    ctx = {"free_percent": 100.0 - used_pct, "free_bytes": free, "total_bytes": total}
    if not args.no_scan:
        results = Scanner().scan_categories(safe_category_names())

        def sum_of(*keys):
            return sum(sc.total_size for n, sc in results.items() if any(k in n for k in keys))

        ctx["junk_bytes"] = sum_of("缓存", "临时", "垃圾", "残留", "日志", "转储", "清扫")
        ctx["social_bytes"] = sum_of("微信", "QQ", "钉钉", "企业微信", "飞书", "社交")
        ctx["backlog_bytes"] = sum_of("更新", "升级", "传递优化")
        ctx["releasable_sys_bytes"] = sum_of("休眠", "还原点", "Windows.old")
        ctx["_scanned_categories"] = len(results)
    rep = compute_health(ctx)
    if args.json:
        print(json.dumps({
            "score": rep.score, "grade": rep.grade, "color": rep.color,
            "advices": rep.advices,
            "factors": [{"name": f.name, "weight": f.weight, "score": f.score,
                         "weighted": f.weighted, "detail": f.detail} for f in rep.factors],
        }, ensure_ascii=False, indent=1))
    else:
        print(f"健康度：{rep.score}/100（{rep.grade}）")
        for f in rep.factors:
            print(f"  {f.name:<16} 权重{f.weight:>2}  得分 {f.score:>5.1f}  {f.detail}")
        print("建议：")
        for a in rep.advices:
            print(f"  • {a}")
    return 0


def cmd_duplicates(args):
    """三级哈希重复文件检测（只读，仅报告，绝不删除）。"""
    require_windows()
    from utils import find_duplicate_files, format_size
    paths = args.paths or [
        os.path.join(os.environ.get("USERPROFILE", "C:\\"), "Documents"),
        os.path.join(os.environ.get("USERPROFILE", "C:\\"), "Downloads"),
        os.path.join(os.environ.get("USERPROFILE", "C:\\"), "Desktop"),
    ]
    paths = [p for p in paths if os.path.isdir(p)]
    groups = find_duplicate_files(paths, min_size_mb=args.min_size_mb)
    rows = []
    for digest, files in sorted(groups.items(),
                                key=lambda kv: os.path.getsize(kv[1][0]) * (len(kv[1]) - 1),
                                reverse=True):
        size = os.path.getsize(files[0]) if os.path.exists(files[0]) else 0
        rows.append({"sha256": digest[:16], "size": size, "count": len(files),
                     "wasted": size * (len(files) - 1), "files": files})
    if args.json:
        print(json.dumps({"groups": rows,
                          "total_wasted": sum(r["wasted"] for r in rows)}, ensure_ascii=False))
    else:
        print(f"找到 {len(rows)} 组重复文件，可省约 "
              f"{format_size(sum(r['wasted'] for r in rows))}（只读报告，未删除任何文件）：")
        for r in rows[:20]:
            print(f"  {format_size(r['size'])} × {r['count']}  {r['files'][0]}")
        if len(rows) > 20:
            print(f"  ... 另有 {len(rows) - 20} 组，使用 --json 获取完整清单")
    return 0


def cmd_migrate_app(args):
    """软件数据目录迁移（移动到其他盘 + 目录联接回填，失败自动回滚）。"""
    require_windows()
    from systemtools import move_dir_to_drive_with_junction
    ok, new_path, msg = move_dir_to_drive_with_junction(args.src, args.drive)
    result = {"ok": ok, "source": args.src, "dest": new_path, "message": msg}
    print(json.dumps(result, ensure_ascii=False) if args.json else
          ("✓ " if ok else "✗ ") + msg + ((" → " + new_path) if new_path else ""))
    return 0 if ok else 1


def cmd_inventory(args):
    """只读系统盘点：启动项 / 程序 / 任务 / 服务 / 驱动 / 页面文件 / 用户目录 / 大安装包。"""
    require_windows()
    from inventory import collect_inventory, format_inventory_md, SECTIONS

    sections = None
    if args.sections:
        sections = [s.strip() for s in args.sections.split(",") if s.strip()]
        bad = [s for s in sections if s not in SECTIONS]
        if bad:
            print("未知 section: %s（可选: %s）" % (", ".join(bad), ", ".join(SECTIONS)))
            return 2
    progress = None if args.json else (
        lambda name, pct: print("盘点中: %s (%d%%)" % (name, pct)))
    report = collect_inventory(sections=sections, with_sizes=args.sizes,
                               progress=progress)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(format_inventory_md(report))
        print("已导出 Markdown 报告: %s" % args.out)

    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        s = report["summary"]
        print("\n=== 系统盘点（只读，未修改任何设置）===")
        print("已安装程序 %d | 启动项 %d | 计划任务 %d | 自动服务 %d | 驱动 %d" % (
            s["programs"], s["startup"], s["tasks"], s["services"], s["drivers"]))
        print("C 盘用户目录 %d 个 | C 盘页面文件 %d 个 | 大安装包 %d 个 | 卸载残留 %d 个" % (
            s["shell_folders_on_c"], s["paging_on_c"],
            s["large_installers"], s["uninstall_residuals"]))
        for d in report.get("drives", []):
            print("  %s %-8s 可用 %s/%s GB (%s%%)%s" % (
                d["drive"], d["type"], d["free_gb"], d["total_gb"],
                d["free_percent"], " — " + d["note"] if d.get("note") else ""))
        if report.get("warnings"):
            for w in report["warnings"]:
                print("  ! " + w)
        print("提示：禁用启动项/迁移页面文件/改用户目录均需单独确认并备份，本命令不会自动执行。")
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
    for name in ("status", "scan", "clean", "analyze", "health", "open-gui"):
        sp = sub.add_parser(name)
        sp.add_argument("--drive", default="C:")
        sp.add_argument("--json", action="store_true", help="输出 JSON（便于 Agent 解析）")
        if name == "clean":
            sp.add_argument("--yes", action="store_true", help="实际执行清理（否则仅模拟）")
            sp.add_argument("--purge", action="store_true",
                            help="永久删除而非隔离（不推荐无人值守使用）")
        if name == "health":
            sp.add_argument("--no-scan", action="store_true",
                            help="跳过垃圾扫描，仅按盘符数据评分（更快）")
    sp = sub.add_parser("snapshot")
    sp.add_argument("--drive", default="C:")
    sp.add_argument("--label", default="", help="快照标签（可选）")
    sp.add_argument("--json", action="store_true", help="输出 JSON")
    sp = sub.add_parser("compare")
    sp.add_argument("--drive", default="C:")
    sp.add_argument("--old", help="旧快照 JSON 路径（默认自动取倒数第二份）")
    sp.add_argument("--new", help="新快照 JSON 路径（默认自动取最新一份）")
    sp.add_argument("--top", type=int, default=20, help="返回前 N 条变化")
    sp.add_argument("--json", action="store_true", help="输出 JSON")
    sp = sub.add_parser("explain")
    sp.add_argument("category", help="清理类别名称（支持部分匹配）")
    sp.add_argument("--json", action="store_true", help="输出 JSON（当前仍为文本）")
    sp = sub.add_parser("duplicates")
    sp.add_argument("paths", nargs="*", help="要扫描的目录（默认 文档/下载/桌面）")
    sp.add_argument("--min-size-mb", type=int, default=10, help="最小文件大小 MB（默认 10）")
    sp.add_argument("--json", action="store_true", help="输出 JSON")
    sp = sub.add_parser("migrate-app")
    sp.add_argument("src", help="要迁移的软件数据目录（绝对路径）")
    sp.add_argument("--drive", default="D:\\", help="目标盘符（默认 D:\\）")
    sp.add_argument("--json", action="store_true", help="输出 JSON")
    sp = sub.add_parser("inventory")
    sp.add_argument("--json", action="store_true", help="输出 JSON（便于 Agent 解析）")
    sp.add_argument("--out", help="导出 Markdown 报告到指定路径")
    sp.add_argument("--sections", help="只盘点指定章节，逗号分隔（如 programs,startup,paths）")
    sp.add_argument("--sizes", action="store_true", help="估算程序/驱动目录大小（较慢）")
    args = p.parse_args()
    dispatch = {
        "status": cmd_status, "scan": cmd_scan, "clean": cmd_clean,
        "analyze": cmd_analyze, "snapshot": cmd_snapshot, "compare": cmd_compare,
        "explain": cmd_explain, "health": cmd_health, "duplicates": cmd_duplicates,
        "migrate-app": cmd_migrate_app, "inventory": cmd_inventory,
        "open-gui": cmd_open_gui,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
