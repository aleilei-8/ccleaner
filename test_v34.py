# -*- coding: utf-8 -*-
"""CCleaner v3.4 回归测试：文章干货落地的新能力。

运行：python -m unittest test_v34 -v
覆盖：健康度 11 因素、审计与路径反查、社交四级风险与聊天记录锁定、
      跨卷隔离、三级哈希重复检测、注册表备份、CLI 新命令。
"""
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from health import compute_health, FACTORS, GRADE_COLORS
from audit import AuditLog, PathRegistry
from config import (get_default_categories, get_protected_system_files_pattern,
                    get_protected_directories)
from scanner import Scanner
from cleaner import Cleaner
from quarantine import Quarantine, default_base_dir
from utils import find_duplicate_files
from systemtools import export_registry_backup, move_dir_to_drive_with_junction


class TestHealth(unittest.TestCase):
    def test_factors_and_weights(self):
        self.assertEqual(len(FACTORS), 11)
        self.assertEqual(sum(w for _, w, *_ in FACTORS), 100)

    def test_full_and_danger(self):
        good = compute_health({
            "free_percent": 45, "junk_bytes": 0, "social_bytes": 0,
            "duplicate_bytes": 0, "startup_count": 3, "total_bytes": 200 * 2**30,
            "backlog_bytes": 0, "registry_count": 10,
            "trim_enabled": True, "smart_ok": True, "aligned_4k": True,
            "fs_name": "NTFS", "releasable_sys_bytes": 0,
        })
        bad = compute_health({
            "free_percent": 1, "junk_bytes": 20 * 2**30, "social_bytes": 20 * 2**30,
            "duplicate_bytes": 12 * 2**30, "startup_count": 30, "total_bytes": 60 * 2**30,
            "backlog_bytes": 12 * 2**30, "registry_count": 600,
            "trim_enabled": False, "smart_ok": False, "aligned_4k": False,
            "fs_name": "FAT32", "releasable_sys_bytes": 10 * 2**30,
        })
        self.assertEqual(good.grade, "优秀")
        self.assertEqual(bad.grade, "危险")
        self.assertGreater(good.score, bad.score)
        self.assertEqual(len(good.factors), 11)
        self.assertTrue(bad.advices)
        self.assertEqual(good.color, GRADE_COLORS["优秀"])

    def test_missing_data_degrades_neutrally(self):
        rep = compute_health({})
        self.assertTrue(0 <= rep.score <= 100)
        self.assertIn(rep.grade, GRADE_COLORS)


class TestAudit(unittest.TestCase):
    def test_path_registry(self):
        reg = PathRegistry(validator=lambda p: os.path.splitdrive(p)[0].upper() == "C:")
        token = reg.register(os.path.join(os.environ.get("USERPROFILE", "C:\\"),
                                          "AppData", "Local", "Temp", "a.tmp"))
        self.assertTrue(token)
        self.assertEqual(reg.resolve(token),
                         os.path.normpath(os.path.join(
                             os.environ.get("USERPROFILE", "C:\\"),
                             "AppData", "Local", "Temp", "a.tmp")))
        self.assertIsNone(reg.resolve("forged-id"))
        self.assertIsNone(reg.register("relative\\path.exe"))

    def test_audit_log_append(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "audit.jsonl")
            log = AuditLog(p)
            log.record("delete_file", "C:\\tmp\\a.tmp", "quarantined", "test")
            log.record("delete_file", "C:\\tmp\\b.tmp", "deleted", "test")
            rows = log.tail(10)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["result"], "quarantined")
            self.assertIn("ts", rows[0])

    def test_cleaner_validates_paths(self):
        cleaner = Cleaner()
        temp = os.path.join(os.environ.get("USERPROFILE", "C:\\"),
                            "AppData", "Local", "Temp", "x.tmp")
        sysfile = os.path.join(os.environ.get("WINDIR", "C:\\Windows"),
                               "System32", "ntoskrnl.exe")
        self.assertTrue(cleaner._paths.validate(temp))
        self.assertFalse(cleaner._paths.validate(sysfile))


class TestSocialSafety(unittest.TestCase):
    def test_tiers(self):
        cats = get_default_categories()
        tiers = {n: c.get("social_tier") for n, c in cats.items() if c.get("social_tier")}
        self.assertIn("微信 PC 缓存", tiers)
        self.assertEqual(tiers["微信 PC 缓存"], "safe")
        self.assertEqual(tiers["聊天记录数据库（永久锁定）"], "locked")
        self.assertIn("caution", tiers.values())

    def test_chat_db_permanently_locked(self):
        patterns = [p.lower() for p in get_protected_system_files_pattern()]
        self.assertIn("msg*.db", patterns)
        scanner = Scanner()
        cleaner = Cleaner()
        sample = os.path.join(os.environ.get("USERPROFILE", "C:\\"),
                              "Documents", "WeChat Files", "Msg1.db")
        self.assertTrue(scanner._is_protected(sample))
        self.assertTrue(cleaner._is_protected(sample))

    def test_drives_expansion(self):
        paths = Scanner.expand_env_path("%DRIVES%\\WeChat Files")
        self.assertTrue(paths)
        self.assertTrue(all("WeChat Files" in p for p in paths))


class TestQuarantine(unittest.TestCase):
    def test_default_outside_system_drive(self):
        base = default_base_dir()
        system = (os.environ.get("SystemDrive") or "C:").upper()
        self.assertFalse(base.upper().startswith(system + os.sep),
                         "隔离区默认不应在系统盘")

    def test_cross_volume_move(self):
        with tempfile.TemporaryDirectory(dir="D:\\") as td:
            src = os.path.join(td, "sample.tmp")
            with open(src, "wb") as f:
                f.write(b"x" * 4096)
            q = Quarantine(base_dir=os.path.join(td, "quarantine"))
            qid = q.move_to_quarantine(src, category="test")
            self.assertTrue(qid)
            self.assertFalse(os.path.exists(src))
            rec = next(r for r in q.list_items() if r["id"] == qid)
            self.assertTrue(os.path.isfile(rec["quarantine_path"]))
            self.assertTrue(q.restore(qid))
            self.assertTrue(os.path.isfile(src))


class TestDuplicates(unittest.TestCase):
    def test_three_stage_hash(self):
        with tempfile.TemporaryDirectory(dir="D:\\") as td:
            a = os.path.join(td, "a.bin")
            b = os.path.join(td, "b.bin")
            c = os.path.join(td, "c.bin")
            blob = b"duplicate-content" * 4096
            for p in (a, b):
                with open(p, "wb") as f:
                    f.write(blob)
            with open(c, "wb") as f:
                f.write(b"different" * 4096)
            groups = find_duplicate_files([td], min_size_mb=0)
            self.assertEqual(len(groups), 1)
            self.assertEqual(len(next(iter(groups.values()))), 2)


class TestSystemtools(unittest.TestCase):
    def test_registry_backup_failure_returns_none(self):
        # 不存在的键不会创建备份，也不会抛异常
        self.assertIsNone(export_registry_backup("HKCU\\SOFTWARE\\__CCleaner_Test_NotExist__"))

    def test_junction_rejects_protected_dir(self):
        ok, path, msg = move_dir_to_drive_with_junction(
            os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "System32"), "D:\\")
        self.assertFalse(ok)
        self.assertIsNone(path)


class TestCLI(unittest.TestCase):
    def test_health_json(self):
        import subprocess
        cli = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ccleaner_cli.py")
        r = subprocess.run([sys.executable, cli, "health", "--no-scan", "--json"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        d = json.loads(r.stdout)
        self.assertIn("score", d)
        self.assertEqual(len(d["factors"]), 11)

    def test_duplicates_json(self):
        import subprocess
        cli = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ccleaner_cli.py")
        r = subprocess.run([sys.executable, cli, "duplicates", ".",
                            "--min-size-mb", "100", "--json"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           cwd=os.path.dirname(os.path.abspath(__file__)))
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        d = json.loads(r.stdout)
        self.assertIn("groups", d)


if __name__ == "__main__":
    unittest.main(verbosity=2)
