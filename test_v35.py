# -*- coding: utf-8 -*-
"""v3.5 回归测试：空间可视化 / 快照对比 / 条目解读 / 只读扫描。"""

import os
import sys
import json
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from treemap import squarify
from snapshots import (
    build_snapshot, save_snapshot, load_snapshot, compare_snapshots,
    list_snapshots,
)
from config import get_default_categories
from explain import explain_category


class TestTreemap(unittest.TestCase):
    def test_layout_covers_area_and_keeps_index(self):
        items = [("Windows", 50), ("Users", 30), ("Program Files", 15), ("Temp", 5)]
        rects = squarify(items, 0, 0, 800, 400)
        self.assertEqual(len(rects), 4)
        area = sum(r["w"] * r["h"] for r in rects)
        self.assertAlmostEqual(area, 800 * 400, delta=1)
        self.assertEqual({r["index"] for r in rects}, {0, 1, 2, 3})
        self.assertTrue(all(r["w"] > 0 and r["h"] > 0 for r in rects))

    def test_empty_input(self):
        self.assertEqual(squarify([]), [])
        self.assertEqual(squarify([("x", 0)]), [])


class TestSnapshots(unittest.TestCase):
    def test_build_save_compare(self):
        old = SimpleNamespace(
            dir_tree=[SimpleNamespace(path="C:\\Users", name="Users",
                                      size_bytes=100, file_count=10, sub_dirs=[])],
            large_files=[SimpleNamespace(path="C:\\Users\\a.zip", size_bytes=50)],
            total_size=100, total_files=10, wasted_total=0,
        )
        new = SimpleNamespace(
            dir_tree=[SimpleNamespace(path="C:\\Users", name="Users",
                                      size_bytes=180, file_count=12, sub_dirs=[]),
                      SimpleNamespace(path="C:\\Temp", name="Temp",
                                      size_bytes=20, file_count=4, sub_dirs=[])],
            large_files=[SimpleNamespace(path="C:\\Users\\a.zip", size_bytes=90)],
            total_size=200, total_files=16, wasted_total=0,
        )
        with tempfile.TemporaryDirectory() as td:
            p1 = save_snapshot(build_snapshot("C:\\", old, "old"), td)
            p2 = save_snapshot(build_snapshot("C:\\", new, "new"), td)
            self.assertEqual(len(list_snapshots("C:", td)), 2)
            diff = compare_snapshots(load_snapshot(p1), load_snapshot(p2))
            self.assertEqual(diff["total_delta"], 100)
            self.assertEqual(diff["grown"][0]["name"], "Users")
            self.assertEqual(diff["grown"][0]["delta"], 80)
            self.assertEqual(diff["new_files"][0]["delta"], 40)
            self.assertEqual(diff["grown"][0]["delta"], 80)


class TestConfigAndExplain(unittest.TestCase):
    def test_new_categories_exist_and_safe_defaults(self):
        cats = get_default_categories()
        self.assertIn("AI 工具缓存 (Claude/Codex/ChatGPT)", cats)
        self.assertIn("JetBrains IDE 缓存", cats)
        self.assertIn("AI 模型缓存 (手动选择)", cats)
        self.assertTrue(cats["AI 工具缓存 (Claude/Codex/ChatGPT)"]["default_enabled"])
        # 模型属于用户资产，默认必须关闭，且绝不能被 CLI 安全扫描自动选中
        model = cats["AI 模型缓存 (手动选择)"]
        self.assertFalse(model["default_enabled"])
        self.assertEqual(model["risk_level"], "high")
        self.assertTrue(model["ai_note"])

    def test_explain_is_offline_and_includes_safety(self):
        cats = get_default_categories()
        text = explain_category("AI 模型缓存 (手动选择)",
                                cats["AI 模型缓存 (手动选择)"])
        self.assertIn("风险等级：高", text)
        self.assertIn("隔离区", text)
        self.assertIn("解读：", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
