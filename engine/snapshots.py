# -*- coding: utf-8 -*-
"""磁盘空间快照与变化对比（v3.5）。

借鉴 MangoDisk 的「空间变化」思路：保存两次只读扫描结果，对比同一磁盘
在不同时间的目录/文件占用，找出到底是哪些内容吃掉了空间。

设计原则：
- 快照只是小型 JSON 元数据，默认写到 %LOCALAPPDATA%\\CCleaner\\snapshots；
- 保存与对比全程只读，不删除、不移动任何文件；
- 路径大小写不敏感，兼容 Windows 盘符差异。
"""

import os
import json
import time
import logging
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

SNAPSHOT_VERSION = 1


def snapshot_dir() -> str:
    """快照存放目录（可被 CCLEANER_SNAPSHOT_DIR 覆盖）。"""
    custom = os.environ.get("CCLEANER_SNAPSHOT_DIR")
    if custom:
        return custom
    base = os.environ.get("LOCALAPPDATA") or os.path.join(
        os.environ.get("USERPROFILE", os.path.expanduser("~")), "AppData", "Local")
    return os.path.join(base, "CCleaner", "snapshots")


def _key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path)) if path else ""


def _flatten_dirs(dirs: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}

    def walk(items):
        for d in items or []:
            path = d.get("path", "")
            if not path:
                continue
            out[_key(path)] = {
                "path": path,
                "name": d.get("name") or os.path.basename(path.rstrip("\\/")) or path,
                "size": int(d.get("size", 0) or 0),
                "files": int(d.get("files", 0) or 0),
            }
            walk(d.get("children", []))

    walk(dirs)
    return out


def build_snapshot(drive: str, analysis: Any, label: str = "") -> Dict[str, Any]:
    """从 SpaceAnalysis 构建可序列化快照。"""
    dir_tree = []
    for d in getattr(analysis, "dir_tree", []) or []:
        dir_tree.append(_dir_to_dict(d))

    large_files = [
        {"path": f.path, "size": int(f.size_bytes)}
        for f in (getattr(analysis, "large_files", []) or [])
    ]
    return {
        "version": SNAPSHOT_VERSION,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "epoch": time.time(),
        "drive": drive,
        "label": label,
        "total_size": int(getattr(analysis, "total_size", 0) or 0),
        "total_files": int(getattr(analysis, "total_files", 0) or 0),
        "wasted_total": int(getattr(analysis, "wasted_total", 0) or 0),
        "dirs": dir_tree,
        "large_files": large_files,
    }


def _dir_to_dict(d: Any) -> Dict[str, Any]:
    return {
        "path": getattr(d, "path", ""),
        "name": getattr(d, "name", ""),
        "size": int(getattr(d, "size_bytes", 0) or 0),
        "files": int(getattr(d, "file_count", 0) or 0),
        "children": [_dir_to_dict(c) for c in (getattr(d, "sub_dirs", []) or [])],
    }


def save_snapshot(data: Dict[str, Any], directory: Optional[str] = None) -> str:
    """保存快照，返回文件路径。"""
    dest_dir = directory or snapshot_dir()
    os.makedirs(dest_dir, exist_ok=True)
    drive = (data.get("drive") or "C").rstrip(":\\/").replace(":", "") or "C"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = os.path.join(dest_dir, "%s_%s.json" % (drive, stamp))
    if os.path.exists(path):
        path = os.path.join(dest_dir, "%s_%s_%d.json" % (drive, stamp, int(time.time() * 1000) % 10000))
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    logger.info("空间快照已保存: %s", path)
    return path


def load_snapshot(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def list_snapshots(drive: Optional[str] = None, directory: Optional[str] = None) -> List[str]:
    """列出已有快照，最新在前。"""
    dest_dir = directory or snapshot_dir()
    if not os.path.isdir(dest_dir):
        return []
    prefix = ""
    if drive:
        prefix = drive.rstrip(":\\/").replace(":", "") + "_"
    files = [os.path.join(dest_dir, f) for f in os.listdir(dest_dir)
             if f.lower().endswith(".json") and f.lower().startswith(prefix.lower())]
    return sorted(files, key=os.path.getmtime, reverse=True)


def compare_snapshots(old: Dict[str, Any], new: Dict[str, Any], top_n: int = 20) -> Dict[str, Any]:
    """对比两次快照，返回增长/ shrink 最多的目录与文件。

    只比较两次快照都覆盖到的分析粒度（目录树 + 大文件），不会读取真实磁盘，
    因此绝对安全。
    """
    old_dirs = _flatten_dirs(old.get("dirs", []))
    new_dirs = _flatten_dirs(new.get("dirs", []))

    changes = []
    for k in set(old_dirs) | set(new_dirs):
        o = old_dirs.get(k, {"path": new_dirs.get(k, {}).get("path", k),
                             "name": new_dirs.get(k, {}).get("name", k), "size": 0, "files": 0})
        n = new_dirs.get(k, {"path": o.get("path", k), "name": o.get("name", k), "size": 0, "files": 0})
        delta = n["size"] - o["size"]
        changes.append({
            "path": n.get("path") or o.get("path", k),
            "name": n.get("name") or o.get("name", ""),
            "old": o["size"], "new": n["size"], "delta": delta,
            "old_files": o.get("files", 0), "new_files": n.get("files", 0),
        })
    changes.sort(key=lambda x: x["delta"], reverse=True)

    old_files = {_key(f["path"]): f for f in old.get("large_files", []) if f.get("path")}
    new_files = {_key(f["path"]): f for f in new.get("large_files", []) if f.get("path")}
    file_changes = []
    for k in set(old_files) | set(new_files):
        o = old_files.get(k, {"path": k, "size": 0})
        n = new_files.get(k, {"path": o.get("path", k), "size": 0})
        delta = int(n.get("size", 0)) - int(o.get("size", 0))
        if delta:
            file_changes.append({
                "path": n.get("path") or o.get("path", k),
                "old": int(o.get("size", 0)), "new": int(n.get("size", 0)),
                "delta": delta,
            })
    file_changes.sort(key=lambda x: x["delta"], reverse=True)

    return {
        "old_time": old.get("created_at", ""),
        "new_time": new.get("created_at", ""),
        "old_total": int(old.get("total_size", 0) or 0),
        "new_total": int(new.get("total_size", 0) or 0),
        "total_delta": int(new.get("total_size", 0) or 0) - int(old.get("total_size", 0) or 0),
        "grown": [c for c in changes if c["delta"] > 0][:top_n],
        "shrunk": sorted([c for c in changes if c["delta"] < 0],
                         key=lambda x: x["delta"])[:top_n],
        "new_files": [f for f in file_changes if f["delta"] > 0][:top_n],
        "removed_files": [f for f in file_changes if f["delta"] < 0][:top_n],
    }
