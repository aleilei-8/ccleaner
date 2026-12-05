# -*- coding: utf-8 -*-
"""v3.6 回归测试：只读系统盘点、CLI inventory、清理前后空间对比。"""

import os
import sys
import json
import subprocess
import unittest

from inventory import collect_inventory, format_inventory_md, SECTIONS

HERE = os.path.dirname(os.path.abspath(__file__))


class InventoryTests(unittest.TestCase):
    def test_sections_constant(self):
        for name in ("programs", "startup", "tasks", "services", "drivers",
                     "paths", "drives", "installers"):
            self.assertIn(name, SECTIONS)

    def test_read_only_flag_and_keys(self):
        r = collect_inventory(sections=["drives", "paths", "startup"])
        self.assertTrue(r["read_only"])
        self.assertIn("generated_at", r)
        self.assertIn("summary", r)
        for key in ("drives", "paths", "startup"):
            self.assertIn(key, r)
        self.assertIsInstance(r["warnings"], list)

    def test_summary_counts_match(self):
        r = collect_inventory(sections=["programs", "startup", "services", "drivers"])
        s = r["summary"]
        self.assertEqual(s["programs"], len(r["programs"]))
        self.assertEqual(s["startup"], len(r["startup"]))
        self.assertEqual(s["services"], len(r["services"]))
        self.assertEqual(s["drivers"], len(r["drivers"]))

    def test_startup_is_not_modified(self):
        """盘点前后注册表 Run 键值必须完全一致（严格只读）。"""
        try:
            import winreg
        except ImportError:
            self.skipTest("非 Windows")
        paths = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
        ]
        def snapshot():
            data = {}
            for root, sub in paths:
                try:
                    with winreg.OpenKey(root, sub) as k:
                        data[(root, sub)] = [winreg.EnumValue(k, i)[:2]
                                             for i in range(winreg.QueryInfoKey(k)[1])]
                except OSError:
                    data[(root, sub)] = []
            return data
        before = snapshot()
        collect_inventory(sections=["startup"])
        self.assertEqual(before, snapshot())

    def test_service_filter_bits(self):
        r = collect_inventory(sections=["services"])
        for item in r["services"]:
            self.assertIn(item["start"], ("自动", "系统"))
            self.assertIn("image_path", item)

    def test_program_has_install_location(self):
        r = collect_inventory(sections=["programs"])
        for item in r["programs"]:
            self.assertIn("location", item)
            self.assertIn("is_system", item)

    def test_drives_fields(self):
        r = collect_inventory(sections=["drives"])
        for d in r["drives"]:
            self.assertIn(d["type"], ("未知", "可移动", "本地磁盘", "网络磁盘",
                                      "光驱", "RAM 磁盘"))
            self.assertGreaterEqual(d["free_percent"], 0)
            self.assertLessEqual(d["free_percent"], 100)

    def test_markdown_export(self):
        r = collect_inventory(sections=["drives", "paths", "startup"])
        md = format_inventory_md(r)
        self.assertIn("# 系统盘点报告", md)
        self.assertIn("## 启动项", md)
        self.assertIn("## 概览", md)
        self.assertIn("只读", md)


class CLITests(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, os.path.join(HERE, "ccleaner_cli.py"), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120, cwd=HERE,
        )

    def test_inventory_json(self):
        p = self._run("inventory", "--sections", "drives,paths", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        data = json.loads(p.stdout)
        self.assertTrue(data["read_only"])
        self.assertIn("drives", data)

    def test_inventory_bad_section(self):
        p = self._run("inventory", "--sections", "not_a_section")
        self.assertEqual(p.returncode, 2)
        self.assertIn("未知 section", p.stdout)

    def test_clean_has_space_comparison(self):
        p = self._run("clean", "--json")  # 不加 --yes，纯模拟
        self.assertEqual(p.returncode, 0, p.stderr)
        data = json.loads(p.stdout)
        self.assertTrue(data["dry_run"])
        space = data["space"]
        for key in ("before_free", "after_free", "actual_gain"):
            self.assertIn(key, space)
            self.assertIsInstance(space[key], int)


class GUITests(unittest.TestCase):
    def test_methods_exist(self):
        try:
            import gui
        except ImportError as e:
            self.skipTest("GUI 依赖不可用: %s" % e)
        for method in ("_build_inventory_view", "_on_inventory_scan",
                       "_inv_render", "_export_inventory", "_choose_from_inventory"):
            self.assertTrue(hasattr(gui.CleanerGUI, method), method)
        for method in ("_on_clean_progress", "_on_clean_button",
                       "_eta_text", "_short", "_sync_progress"):
            self.assertTrue(hasattr(gui.CleanerGUI, method), method)

    def test_dashboard_and_clean_progress_stay_in_sync(self):
        try:
            import gui
            app = gui.CleanerGUI()
        except Exception as e:
            self.skipTest("GUI 环境不可用: %s" % e)
        try:
            app.withdraw()
            app._sync_progress("scan", 0.5, "扫描中", "扫描 · 剩余 5 秒")
            app._sync_progress("clean", 0.75, "清理中", "清理 · 剩余 2 秒")
            app.update_idletasks()
            self.assertEqual(app._dash_scan_pct.cget("text"), "50%")
            self.assertEqual(app._scan_pct.cget("text"), "50%")
            self.assertEqual(app._dash_clean_pct.cget("text"), "75%")
            self.assertEqual(app._clean_pct.cget("text"), "75%")
            self.assertEqual(app._dash_eta.cget("text"), "清理 · 剩余 2 秒")
        finally:
            app.destroy()


class ProgressTests(unittest.TestCase):
    def test_clean_progress_is_global_and_monotonic(self):
        import tempfile
        from scanner import ScanCategory
        from cleaner import Cleaner

        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i in range(6):
                p = os.path.join(d, "p%d.tmp" % i)
                with open(p, "w", encoding="utf-8") as f:
                    f.write("x")
                paths.append(p)
            cat_a = ScanCategory(name="A", description="", files=paths[:3],
                                 total_size=3, file_count=3, tab="quick")
            cat_b = ScanCategory(name="B", description="", files=paths[3:],
                                 total_size=3, file_count=3, tab="quick")
            seen = []
            cleaner = Cleaner()
            cleaner.set_progress_callback(lambda c, t, i: seen.append((c, t, i)))
            result = cleaner.clean_categories(
                {"A": cat_a, "B": cat_b}, dry_run=True, use_quarantine=True)
            self.assertTrue(result.dry_run)
            self.assertEqual(seen[-1][0], seen[-1][1])
            currents = [x[0] for x in seen]
            self.assertEqual(currents, sorted(currents))
            self.assertGreaterEqual(seen[-1][1], 6)
            self.assertIn("清理完成", seen[-1][2])

    def test_eta_text(self):
        import datetime
        import gui
        self.assertEqual(gui.CleanerGUI._eta_text(None, 0.5), "计算中…")
        self.assertEqual(gui.CleanerGUI._eta_text(
            datetime.datetime.now(), 1), "已完成")


if __name__ == "__main__":
    unittest.main(verbosity=2)
