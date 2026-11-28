# -*- coding: utf-8 -*-
"""纯 Python 矩形树图布局（squarified treemap），供空间分析页使用。

不依赖 matplotlib，输出归一化坐标 (0~1)，由 tkinter Canvas 按比例绘制。
"""

from typing import Dict, List, Tuple


def _worst(row: List[float], side: float) -> float:
    """计算一行矩形的最差长宽比（越小越好）。"""
    if not row or side <= 0:
        return float("inf")
    total = sum(row)
    if total <= 0 or min(row) <= 0:
        return float("inf")
    return max(
        (side * side * max(row)) / (total * total),
        (total * total) / (side * side * min(row)),
    )


def squarify(items: List[Tuple[str, float]], x: float = 0.0, y: float = 0.0,
             w: float = 1.0, h: float = 1.0) -> List[Dict]:
    """将 (名称, 数值) 列表布局到矩形区域。

    Returns:
        [{"label", "value", "x", "y", "w", "h", "ratio"}...]，坐标为归一化比例。
    """
    valid = [(idx, label, float(value))
             for idx, (label, value) in enumerate(items) if value > 0]
    if not valid or w <= 0 or h <= 0:
        return []
    valid.sort(key=lambda t: t[2], reverse=True)
    total = sum(v for _, _, v in valid)
    # 将字节数映射为面积，使所有矩形面积之和 = 画布面积
    values = [v * w * h / total for _, _, v in valid]
    labels = [label for _, label, _ in valid]
    indices = [idx for idx, _, _ in valid]

    out: List[Dict] = []
    row: List[float] = []
    row_labels: List[str] = []
    row_indices: List[int] = []
    cx, cy, cw, ch = x, y, w, h

    def flush():
        nonlocal cx, cy, cw, ch, row, row_labels, row_indices
        if not row:
            return
        rsum = sum(row)
        if cw >= ch:
            # 短边为高：一行竖着排（列）
            thickness = rsum / ch if ch > 0 else 0
            acc = cy
            for value, label, idx in zip(row, row_labels, row_indices):
                hh = value / thickness if thickness > 0 else 0
                out.append({
                    "label": label, "index": idx, "value": value, "x": cx, "y": acc,
                    "w": thickness, "h": hh,
                    "ratio": max(thickness / hh, hh / thickness) if hh else 0,
                })
                acc += hh
            cx += thickness
            cw -= thickness
        else:
            # 短边为宽：一行横着排（行）
            thickness = rsum / cw if cw > 0 else 0
            acc = cx
            for value, label, idx in zip(row, row_labels, row_indices):
                ww = value / thickness if thickness > 0 else 0
                out.append({
                    "label": label, "index": idx, "value": value, "x": acc, "y": cy,
                    "w": ww, "h": thickness,
                    "ratio": max(thickness / ww, ww / thickness) if ww else 0,
                })
                acc += ww
            cy += thickness
            ch -= thickness
        row, row_labels, row_indices = [], [], []

    side = min(cw, ch)
    for label, value, idx in zip(labels, values, indices):
        if not row:
            row.append(value)
            row_labels.append(label)
            row_indices.append(idx)
            continue
        if _worst(row + [value], side) <= _worst(row, side):
            row.append(value)
            row_labels.append(label)
            row_indices.append(idx)
        else:
            flush()
            side = min(cw, ch)
            row.append(value)
            row_labels.append(label)
            row_indices.append(idx)
    flush()
    return out
