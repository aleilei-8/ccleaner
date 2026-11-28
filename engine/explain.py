# -*- coding: utf-8 -*-
"""清理条目「解读」：用统一模板把规则元数据翻译成人话（v3.5）。

借鉴 MangoDisk 的 AI 解读入口，但完全离线：不上传任何路径或扫描结果，
只用规则自身的 description / clean_target / risk_level / ai_note 生成说明。
"""

from typing import Dict, Any, Optional

try:
    from utils import format_size
except ImportError:  # 独立运行时的兜底
    def format_size(n):
        return f"{n} bytes"

TARGET_TEXT = {
    "dir": "整目录清理：删除该缓存目录中的内容，并在原位置重建空目录。",
    "files": "按文件清理：只删除匹配指定扩展名/模式的文件，目录结构保留。",
    "shell": "调用 Windows 系统 API 清理（例如清空回收站）。",
    "command": "执行一条经过内置验证的系统命令（通常需要管理员权限）。",
}

RISK_TEXT = {
    "low": "风险等级：低。属于可重建的缓存或临时数据。",
    "high": "风险等级：高。可能包含用户主动保存的数据，删除后不可恢复，请逐项确认。",
}

TIER_TEXT = {
    "safe": "社交缓存分级：①放心清 — 可自动重建，不影响聊天记录。",
    "advice": "社交缓存分级：②建议清 — 清理前确认没有正在传输的文件。",
    "caution": "社交缓存分级：③看清再清 — 可能含收藏/文件缓存。",
    "locked": "社交缓存分级：④永久锁定 — 系统永远不会删除此类文件。",
}


def explain_category(name: str, cfg: Optional[Dict[str, Any]] = None,
                     scanned_size: int = 0, scanned_count: int = 0) -> str:
    """生成单条规则的解读文本。"""
    cfg = cfg or {}
    lines = [f"【{name}】", ""]
    desc = cfg.get("description")
    if desc:
        lines.append("用途：" + desc)
    lines.append("")

    target = cfg.get("clean_target", "files")
    lines.append("清理方式：" + TARGET_TEXT.get(target, "按文件清理。"))
    paths = cfg.get("paths") or []
    if paths:
        lines.append("涉及路径：" + "、".join(paths[:6]))
        if len(paths) > 6:
            lines.append(f"（另有 {len(paths) - 6} 条同类路径）")
    if cfg.get("extensions"):
        lines.append("匹配文件：" + "、".join(cfg["extensions"][:12]))

    lines.append("")
    risk = cfg.get("risk_level")
    if risk in RISK_TEXT:
        lines.append(RISK_TEXT[risk])
    tier = cfg.get("social_tier")
    if tier in TIER_TEXT:
        lines.append(TIER_TEXT[tier])
    if cfg.get("requires_admin"):
        lines.append("需要管理员权限。")
    if cfg.get("locked_patterns"):
        lines.append("受保护文件模式：" + "、".join(cfg["locked_patterns"]) + "（永不删除）")

    note = cfg.get("ai_note")
    if note:
        lines.append("")
        lines.append("解读：" + note)

    if scanned_count:
        lines.append("")
        lines.append(f"本次扫描：{scanned_count} 项，预计可释放 {format_size(scanned_size)}。")
    lines.append("")
    lines.append("安全承诺：所有清理默认进入隔离区，可在「恢复站」一键还原；")
    lines.append("本工具不会永久删除文件，除非你在恢复站中手动确认永久清除。")
    return "\n".join(lines)
