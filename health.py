# -*- coding: utf-8 -*-
"""系统健康度评分（100 分制，11 因素加权）。

借鉴 GrClean 的评分模型，并结合 CCleaner 自身可采集的数据做了本地化改造。
设计原则：
- 权重最高的是「系统盘剩余空间」（28 分），其次是垃圾体积（12）与磁盘健康（11）。
- 每个因素都有「满分条件 / 零分条件」，线性插值到 0~100，再乘以权重。
- 缺失数据一律按中性分 60 处理，不因为采集不到就误判为危险。
- 输出五档等级（优秀/良好/一般/较差/危险）+ 针对性建议（不是笼统一句"建议清理"）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# (key, 权重, 显示名, 满分条件, 零分条件, 单位)
FACTORS: List[Tuple[str, int, str, float, float, str]] = [
    ("system_free",      28, "系统盘剩余空间", 30.0, 10.0, "%"),
    ("junk",             12, "垃圾文件体积",    1.0, 15.0, "GB"),
    ("disk_health",      11, "磁盘健康",      100.0,  0.0, "分"),
    ("social_cache",      8, "社交缓存体积",    1.0, 15.0, "GB"),
    ("duplicate",         8, "重复文件体积",    0.5, 10.0, "GB"),
    ("startup",           7, "启动项数量",      5.0, 20.0, "项"),
    ("fs_align",          7, "文件系统与4K对齐", 100.0, 0.0, "分"),
    ("sys_capacity",      5, "系统盘总容量",  120.0, 64.0, "GB"),
    ("backlog",           5, "更新/临时积压",   2.0, 10.0, "GB"),
    ("releasable_sys",    5, "可释放系统文件", 100.0, 0.0, "分"),
    ("registry",          4, "注册表冗余项",   50.0, 500.0, "项"),
]

# 越大越好的因素（其余为越小越好）
HIGHER_IS_BETTER = {"system_free", "disk_health", "fs_align", "sys_capacity", "releasable_sys"}

GRADE_COLORS = {
    "优秀": "#4ade80",
    "良好": "#a3e635",
    "一般": "#fbbf24",
    "较差": "#fb923c",
    "危险": "#f87171",
}


@dataclass
class FactorScore:
    key: str
    name: str
    weight: int
    score: float          # 0~100 归一化后
    weighted: float       # score * weight / 100
    detail: str
    advice: str = ""


@dataclass
class HealthReport:
    score: int
    grade: str
    color: str
    factors: List[FactorScore] = field(default_factory=list)
    advices: List[str] = field(default_factory=list)

    def summary(self) -> str:
        return f"{self.score} 分 / {self.grade}"


def _linear(value: float, full: float, zero: float, higher_better: bool) -> float:
    """把实际值线性映射成 0~100 分。"""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 60.0
    if higher_better:
        if value >= full:
            return 100.0
        if value <= zero:
            return 0.0
        return (value - zero) / (full - zero) * 100.0
    # 越小越好
    if value <= full:
        return 100.0
    if value >= zero:
        return 0.0
    return (zero - value) / (zero - full) * 100.0


def _gb(n: Optional[int]) -> float:
    return (n or 0) / (1024 ** 3)


def compute_health(ctx: Optional[Dict] = None) -> HealthReport:
    """计算健康度。

    ctx 可包含的键（缺失时按中性处理）：
      free_percent, free_bytes, total_bytes, junk_bytes, social_bytes,
      duplicate_bytes, startup_count, fs_name, aligned_4k, trim_enabled,
      smart_ok, backlog_bytes, releasable_sys_bytes, registry_count
    """
    ctx = dict(ctx or {})

    free_pct = ctx.get("free_percent")
    if free_pct is None:
        free, total = ctx.get("free_bytes"), ctx.get("total_bytes")
        free_pct = (free / total * 100.0) if (free is not None and total) else 60.0

    # 磁盘健康：Trim + SMART 正常 + 4K 对齐，各占 1/3；无数据时中性 60
    disk_parts = []
    if "trim_enabled" in ctx:
        disk_parts.append(100.0 if ctx["trim_enabled"] else 30.0)
    if "smart_ok" in ctx:
        disk_parts.append(100.0 if ctx["smart_ok"] else 20.0)
    if "aligned_4k" in ctx:
        disk_parts.append(100.0 if ctx["aligned_4k"] else 40.0)
    disk_health = sum(disk_parts) / len(disk_parts) if disk_parts else 60.0

    # 文件系统与 4K 对齐
    fs_ok = str(ctx.get("fs_name", "NTFS")).upper() in ("NTFS", "REFS")
    align_ok = bool(ctx.get("aligned_4k", True))
    fs_align = 100.0 if (fs_ok and align_ok) else (55.0 if fs_ok or align_ok else 10.0)

    # 可释放系统文件（休眠/旧 Win/还原点）：已优化=100，未优化且占用大=0
    rel = ctx.get("releasable_sys_bytes")
    if rel is None:
        rel_score = 60.0
    else:
        rel_score = 100.0 if rel < 256 * 1024 ** 2 else max(0.0, 100.0 - _gb(rel) * 6.0)

    values: Dict[str, float] = {
        "system_free": free_pct,
        "junk": _gb(ctx.get("junk_bytes")),
        "disk_health": disk_health,
        "social_cache": _gb(ctx.get("social_bytes")),
        "duplicate": _gb(ctx.get("duplicate_bytes")),
        "startup": float(ctx.get("startup_count", 8) or 8),
        "fs_align": fs_align,
        "sys_capacity": _gb(ctx.get("total_bytes")) or 120.0,
        "backlog": _gb(ctx.get("backlog_bytes")),
        "releasable_sys": rel_score,
        "registry": float(ctx.get("registry_count", 60) or 60),
    }

    factors: List[FactorScore] = []
    advices: List[str] = []
    total = 0.0

    for key, weight, name, full, zero, unit in FACTORS:
        val = values.get(key, 60.0)
        sc = _linear(val, full, zero, key in HIGHER_IS_BETTER)
        weighted = sc * weight / 100.0
        total += weighted

        detail_map = {
            "system_free": f"系统盘可用 {val:.1f}%",
            "junk": f"垃圾文件 {val:.2f} GB",
            "disk_health": f"磁盘健康 {val:.0f} 分",
            "social_cache": f"社交缓存 {val:.2f} GB",
            "duplicate": f"重复文件 {val:.2f} GB",
            "startup": f"启动项 {int(val)} 项",
            "fs_align": f"{'已对齐' if align_ok else '未对齐'} / fs={ctx.get('fs_name', '未知')}",
            "sys_capacity": f"系统盘 {val:.0f} GB",
            "backlog": f"更新/临时积压 {val:.2f} GB",
            "releasable_sys": f"可释放系统文件 {val:.0f} 分",
            "registry": f"注册表冗余 {int(val)} 项",
        }
        advice_map = {
            "system_free": "C 盘空间吃紧：优先清理垃圾、社交缓存，并把软件数据迁移到其他盘。",
            "junk": "垃圾文件偏多：运行一次智能清理。",
            "disk_health": "磁盘健康异常：检查 SMART / 开启 Trim，异常时先备份数据。",
            "social_cache": "社交缓存过大：用「社交缓存专清」释放，聊天记录库永久锁定不会动。",
            "duplicate": "重复文件较多：用重复文件检测核对后清理。",
            "startup": "启动项过多：到「管理 → 启动项」禁用非必要项（只禁用不删除）。",
            "fs_align": "文件系统或 4K 对齐不理想：新盘建议 NTFS + 4K 对齐。",
            "sys_capacity": "系统盘容量偏小：建议把软件/数据迁移到第二块盘。",
            "backlog": "更新/临时文件积压：清理 Windows 更新缓存与传递优化。",
            "releasable_sys": "休眠文件/旧 Windows/还原点仍占用大量空间：用 C 盘瘦身向导处理。",
            "registry": "注册表冗余较多：清理前会先导出 .reg 备份，可一键恢复。",
        }
        factors.append(FactorScore(
            key=key, name=name, weight=weight, score=round(sc, 1),
            weighted=round(weighted, 2), detail=detail_map.get(key, ""),
            advice=advice_map.get(key, ""),
        ))
        if sc < 45 and advice_map.get(key):
            advices.append(advice_map[key])

    score = max(0, min(100, int(round(total))))

    if score >= 85:
        grade = "优秀"
    elif score >= 70:
        grade = "良好"
    elif score >= 50:
        grade = "一般"
    elif score >= 30:
        grade = "较差"
    else:
        grade = "危险"

    grade_advice = {
        "优秀": "空间充裕，无需特别操作，保持定期体检即可。",
        "良好": "整体健康，可顺手清理社交缓存与大文件。",
        "一般": "建议清理社交缓存、重复文件与大文件。",
        "较差": "C 盘吃紧，建议执行 C 盘瘦身向导并迁移软件数据。",
        "危险": "随时可能爆满，请立即清理并把非系统数据迁出 C 盘。",
    }
    if not advices:
        advices.append(grade_advice[grade])

    return HealthReport(
        score=score, grade=grade, color=GRADE_COLORS[grade],
        factors=factors, advices=advices,
    )
