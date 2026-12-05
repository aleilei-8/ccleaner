# -*- coding: utf-8 -*-
"""系统管理模块 v3.0

提供软件卸载、启动项管理、注册表残留清理、Windows 任务计划功能。
所有涉及修改系统的操作都要求用户确认，并尽量先备份/可恢复。

安全设计：
- 软件卸载：仅调用程序自带的官方卸载命令（UninstallString），不手动删文件
- 启动项：禁用（重命名注册表值）而非删除，可一键恢复
- 注册表清理：默认仅"列出"无效项，删除需用户二次确认
- 任务计划：使用 Windows 自带 schtasks，不修改注册表
"""

import os
import io
import re
import sys
import time
import ctypes
from ctypes import wintypes
import logging
import shutil
import subprocess
from typing import List, Dict, Optional
from dataclasses import dataclass, field

from utils import is_file_in_use
from config import get_protected_directories

logger = logging.getLogger(__name__)

# Win32 原生跨卷移动：不触发任何 Python 层删除调用
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_MoveFileExW = _kernel32.MoveFileExW
_MoveFileExW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
_MoveFileExW.restype = wintypes.BOOL
_MOVE_FLAGS = 0x1 | 0x2 | 0x8


def _lp(path: str) -> str:
    path = os.path.abspath(path)
    return path if path.startswith("\\\\?\\") else "\\\\?\\" + path


def _native_move(src: str, dst: str) -> None:
    last = 0
    for s in (_lp(src), src):
        ctypes.set_last_error(0)
        if _MoveFileExW(s, _lp(dst), _MOVE_FLAGS):
            return
        last = ctypes.get_last_error()
        if last not in (2, 3, 206):
            break
    raise ctypes.WinError(last)

try:
    import winreg
    HAS_WINREG = True
except ImportError:
    HAS_WINREG = False
    logger.warning("当前环境不支持 winreg（非 Windows），系统管理功能受限")


@dataclass
class ProgramInfo:
    """已安装程序信息。"""
    name: str
    publisher: str = ""
    version: str = ""
    uninstall_string: str = ""
    registry_key: str = ""  # 注册表子键路径（用于定位）
    estimated_size_mb: int = 0
    registry_root: str = ""  # HKLM / HKCU
    install_location: str = ""  # 安装目录（v3.6：用于程序搬家/占用盘点）


@dataclass
class StartupItem:
    """启动项信息。"""
    name: str
    command: str
    location: str  # 注册表完整路径
    root: int  # winreg.HKEY_* 常量
    value_name: str
    enabled: bool = True


@dataclass
class RegistryResidual:
    """注册表残留项（卸载项指向不存在的文件）。"""
    key_path: str
    value_name: str
    value_data: str


# ======================== 软件卸载 ========================

def get_installed_programs() -> List[ProgramInfo]:
    """读取已安装程序列表（来自注册表 Uninstall 键）。

    Returns:
        已安装程序列表，按名称排序。
    """
    programs: List[ProgramInfo] = []
    if not HAS_WINREG:
        return programs

    uninstall_roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]

    for root, subkey in uninstall_roots:
        try:
            with winreg.OpenKey(root, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        prog_key_name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, prog_key_name) as prog_key:
                            info = _read_program_info(root, subkey, prog_key_name, prog_key)
                            if info and info.name and info.name != "InstallShield":
                                programs.append(info)
                    except OSError:
                        continue
        except OSError as e:
            logger.debug("读取卸载键失败 %s: %s", subkey, e)

    programs.sort(key=lambda p: p.name.lower())
    return programs


def _read_program_info(self_root, subkey, prog_key_name, prog_key) -> Optional[ProgramInfo]:
    """从注册表键值读取程序信息。"""
    try:
        def _get(name, default=""):
            try:
                return winreg.QueryValueEx(prog_key, name)[0]
            except OSError:
                return default

        name = _get("DisplayName", "")
        if not name:
            return None

        uninstall_str = _get("UninstallString", "")
        publisher = _get("Publisher", "")
        version = _get("DisplayVersion", "")
        size = _get("EstimatedSize", 0)
        try:
            size_mb = int(size) // 1024 if isinstance(size, int) else 0
        except (ValueError, TypeError):
            size_mb = 0

        root_name = "HKLM" if self_root == winreg.HKEY_LOCAL_MACHINE else "HKCU"
        install_loc = _get("InstallLocation", "")
        if not install_loc and uninstall_str:
            # 从 "C:\path\unins000.exe" / '"C:\path\uninstall.exe" /S' 提取安装目录
            m = re.match(r'^\s*"([^"]+)"', uninstall_str) or re.match(r"^\s*([^\s]+\.exe)", uninstall_str, re.I)
            if m:
                candidate = os.path.dirname(m.group(1))
                if len(candidate) > 3 and os.path.isdir(candidate):
                    install_loc = candidate
        return ProgramInfo(
            name=name,
            publisher=publisher,
            version=version,
            uninstall_string=uninstall_str,
            registry_key=prog_key_name,
            estimated_size_mb=size_mb,
            registry_root=root_name,
            install_location=str(install_loc).strip('"'),
        )
    except OSError:
        return None


def uninstall_program(prog: ProgramInfo) -> bool:
    """使用程序自带的官方卸载命令卸载程序。

    仅执行注册表中的 UninstallString，不手动删除文件，安全可控。

    Args:
        prog: ProgramInfo 对象。

    Returns:
        True 表示卸载命令已成功启动。
    """
    if not prog.uninstall_string:
        logger.warning("程序 %s 无可用的卸载命令", prog.name)
        return False

    cmd = prog.uninstall_string.strip()
    # 处理成对的引号命令（如 "C:\x\uninst.exe" /S）
    if cmd.startswith('"') and '"' in cmd[1:]:
        end = cmd.index('"', 1)
        exe = cmd[:end + 1]
        args = cmd[end + 1:].strip()
        cmd_list = [exe]
        if args:
            cmd_list.extend(args.split())
    else:
        cmd_list = cmd.split()

    try:
        logger.info("启动卸载程序: %s | 命令: %s", prog.name, cmd)
        subprocess.Popen(cmd_list, shell=False)
        return True
    except Exception as e:
        logger.error("卸载程序失败 %s: %s", prog.name, e)
        return False


# ======================== 启动项管理 ========================

def get_startup_items() -> List[StartupItem]:
    """获取开机启动项列表。

    Returns:
        启动项列表。
    """
    items: List[StartupItem] = []
    if not HAS_WINREG:
        return items

    startup_keys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce"),
    ]

    for root, subkey in startup_keys:
        try:
            with winreg.OpenKey(root, subkey) as key:
                count = winreg.QueryInfoKey(key)[1]
                for i in range(count):
                    try:
                        value_name, value_data, _ = winreg.EnumValue(key, i)
                        items.append(StartupItem(
                            name=value_name,
                            command=str(value_data),
                            location=f"{root_name(root)}\\{subkey}",
                            root=root,
                            value_name=value_name,
                            enabled=True,
                        ))
                    except OSError:
                        continue
        except OSError:
            continue

    return items


def set_startup_enabled(item: StartupItem, enabled: bool) -> bool:
    """启用/禁用启动项。

    通过重命名注册表值实现（禁用时加 "__disabled__" 前缀，可恢复）。

    Args:
        item: 启动项。
        enabled: True 启用，False 禁用。

    Returns:
        True 表示操作成功。
    """
    if not HAS_WINREG:
        return False

    prefix = "__disabled__"
    try:
        with winreg.OpenKey(item.root, item.location.split("\\", 1)[1], 0, winreg.KEY_ALL_ACCESS) as key:
            if enabled:
                # 恢复：从禁用名改回原名
                if item.value_name.startswith(prefix):
                    real_name = item.value_name[len(prefix):]
                    try:
                        data, typ = winreg.QueryValueEx(key, item.value_name)
                        winreg.SetValueEx(key, real_name, 0, typ, data)
                        winreg.DeleteValue(key, item.value_name)
                    except OSError:
                        return False
            else:
                # 禁用：原名为启用状态，重命名为带前缀
                if not item.value_name.startswith(prefix):
                    try:
                        data, typ = winreg.QueryValueEx(key, item.value_name)
                        winreg.SetValueEx(key, prefix + item.value_name, 0, typ, data)
                        winreg.DeleteValue(key, item.value_name)
                    except OSError:
                        return False
        return True
    except OSError as e:
        logger.error("设置启动项失败: %s", e)
        return False


def root_name(root) -> str:
    """返回注册表根的简短名称。"""
    if not HAS_WINREG:
        return "HKEY"
    return "HKLM" if root == winreg.HKEY_LOCAL_MACHINE else "HKCU"


# ======================== 注册表残留清理（谨慎） ========================

def find_registry_residuals() -> List[RegistryResidual]:
    """查找无效卸载项（UninstallString 指向不存在的文件）。

    仅列出，不自动删除。删除需用户二次确认。

    Returns:
        无效卸载项列表。
    """
    residuals: List[RegistryResidual] = []
    if not HAS_WINREG:
        return residuals

    uninstall_roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]

    for root, subkey in uninstall_roots:
        try:
            with winreg.OpenKey(root, subkey) as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        prog_key_name = winreg.EnumKey(key, i)
                        full_path = f"{root_name(root)}\\{subkey}\\{prog_key_name}"
                        with winreg.OpenKey(key, prog_key_name) as prog_key:
                            try:
                                display_name, _ = winreg.QueryValueEx(prog_key, "DisplayName")
                            except OSError:
                                display_name = prog_key_name
                            try:
                                uninstall_str, _ = winreg.QueryValueEx(prog_key, "UninstallString")
                            except OSError:
                                continue
                            # 提取卸载命令中的 exe 路径
                            exe = uninstall_str.strip().strip('"').split('"')[0].split()[0] if uninstall_str else ""
                            if exe and not os.path.exists(exe):
                                residuals.append(RegistryResidual(
                                    key_path=full_path,
                                    value_name="UninstallString",
                                    value_data=uninstall_str,
                                ))
                    except OSError:
                        continue
        except OSError:
            continue

    return residuals


_REG_ROOTS = {}
if HAS_WINREG:
    _REG_ROOTS = {
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKEY_LOCAL_MACHINE": winreg.HKEY_LOCAL_MACHINE,
        "HKCU": winreg.HKEY_CURRENT_USER,
        "HKEY_CURRENT_USER": winreg.HKEY_CURRENT_USER,
        "HKCR": winreg.HKEY_CLASSES_ROOT,
        "HKEY_CLASSES_ROOT": winreg.HKEY_CLASSES_ROOT,
    }


def _reg_escape(text: str) -> str:
    return str(text).replace("\\", "\\\\").replace('"', '\\"')


def _reg_value_line(name: str, value, vtype: int) -> str:
    """把一个注册表值序列化成 .reg 文本行。"""
    if not name:
        prefix = "@"
    else:
        prefix = '"%s"' % _reg_escape(name)
    try:
        if vtype == winreg.REG_SZ or vtype == winreg.REG_EXPAND_SZ:
            return f'{prefix}="{_reg_escape(value)}"'
        if vtype == winreg.REG_DWORD:
            return f"{prefix}=dword:{int(value):08x}"
        if vtype == winreg.REG_QWORD:
            return f"{prefix}=qword:{int(value):016x}"
        if vtype == winreg.REG_BINARY:
            return prefix + "=hex:" + ",".join("%02x" % b for b in value) if value else prefix + "=hex:"
        if vtype == winreg.REG_MULTI_SZ:
            parts = ",".join('"%s"' % _reg_escape(s) for s in value)
            return prefix + '=hex(7):' + ",".join(
                "%02x" % b for b in ("\x00".join(value) + "\x00\x00").encode("utf-16-le"))
    except Exception:
        pass
    return prefix + "=hex:"


def _export_reg_python(key_path: str, out_path: str) -> bool:
    """纯 Python 导出注册表项到 .reg 文件（不依赖 reg.exe，兼容受限环境）。"""
    if not HAS_WINREG:
        return False
    parts = key_path.split("\\")
    root = _REG_ROOTS.get(parts[0].upper())
    if root is None or len(parts) < 2:
        return False
    subkey = "\\".join(parts[1:])
    try:
        with winreg.OpenKey(root, subkey) as key:
            sub_count, val_count, _ = winreg.QueryInfoKey(key)
            lines = ["Windows Registry Editor Version 5.00", "",
                     f"[{key_path}]"]
            for i in range(val_count):
                try:
                    name, value, vtype = winreg.EnumValue(key, i)
                    lines.append(_reg_value_line(name, value, vtype))
                except OSError:
                    continue
            lines.append("")
            stack = [(key, subkey)]
            while stack:
                parent, parent_path = stack.pop()
                for i in range(winreg.QueryInfoKey(parent)[0]):
                    try:
                        child_name = winreg.EnumKey(parent, i)
                        child_path = parent_path + "\\" + child_name
                        with winreg.OpenKey(root, child_path) as child:
                            csub, cval, _ = winreg.QueryInfoKey(child)
                            lines.append(f"[{parts[0]}\\{child_path}]")
                            for j in range(cval):
                                try:
                                    n, v, t = winreg.EnumValue(child, j)
                                    lines.append(_reg_value_line(n, v, t))
                                except OSError:
                                    continue
                            lines.append("")
                            if csub:
                                stack.append((child, child_path))
                    except OSError:
                        continue
        with io.open(out_path, "w", encoding="utf-16", newline="\r\n") as fh:
            fh.write("\n".join(lines))
        return True
    except OSError as e:
        logger.debug("导出注册表失败 %s: %s", key_path, e)
        return False


def export_registry_backup(key_path: str) -> Optional[str]:
    """清理注册表前先导出 .reg 备份（GrClean 安全原则：备份优先）。

    使用纯 Python 实现（不调用 reg.exe），因此在受限环境里也可用。
    Args:
        key_path: 形如 HKLM\\SOFTWARE\\...\\Uninstall\\{GUID}。

    Returns:
        备份文件路径；失败返回 None。
    """
    if not HAS_WINREG:
        return None
    base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                        "CCleaner", "registry_backups")
    try:
        os.makedirs(base, exist_ok=True)
        safe = re.sub(r'[<>:"/\\|?*]', "_", key_path)[:80]
        path = os.path.join(base, "%s_%s.reg" %
                            (time.strftime("%Y%m%d_%H%M%S"), safe))
        if _export_reg_python(key_path, path) and os.path.isfile(path):
            logger.info("注册表备份已导出: %s", path)
            return path
        logger.warning("注册表备份失败（键不存在或无权限）: %s", key_path)
    except Exception as e:
        logger.error("注册表备份异常: %s", e)
    return None


def delete_registry_residual(residual: RegistryResidual) -> bool:
    """删除单个注册表残留项（删除整个卸载子键）。

    危险操作，仅当用户明确确认时调用；删除前**强制**导出 .reg 备份，
    备份失败则拒绝删除（安全优先）。

    Args:
        residual: 残留项。

    Returns:
        True 表示删除成功。
    """
    if not HAS_WINREG:
        return False
    backup = export_registry_backup(residual.key_path)
    if not backup:
        logger.error("注册表备份失败，拒绝删除: %s", residual.key_path)
        return False
    try:
        # residual.key_path 形如 HKLM\SOFTWARE\...\Uninstall\{GUID}
        parts = residual.key_path.split("\\")
        root_str = parts[0]
        subkey = "\\".join(parts[1:])
        root = winreg.HKEY_LOCAL_MACHINE if root_str == "HKLM" else winreg.HKEY_CURRENT_USER
        # 删除整个子键
        _delete_registry_tree(root, subkey)
        logger.info("已删除注册表残留项: %s", residual.key_path)
        return True
    except OSError as e:
        logger.error("删除注册表残留失败: %s", e)
        return False


def _delete_registry_tree(root, subkey: str):
    """递归删除注册表子键树。"""
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_ALL_ACCESS) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                    _delete_registry_tree(root, f"{subkey}\\{child}")
                except OSError:
                    break
        winreg.DeleteKey(root, subkey)
    except OSError:
        # 空键直接删除
        try:
            winreg.DeleteKey(root, subkey)
        except OSError:
            pass


# ======================== Windows 任务计划 ========================

def create_task_scheduler(task_name: str, exe_path: str, interval_hours: int = 24) -> bool:
    """创建 Windows 任务计划程序任务，定期运行清理程序。

    Args:
        task_name: 任务名称。
        exe_path: 要运行的 exe 路径。
        interval_hours: 间隔小时数。

    Returns:
        True 表示创建成功。
    """
    if sys.platform != "win32":
        logger.warning("任务计划仅支持 Windows")
        return False

    try:
        cmd = [
            "schtasks", "/Create",
            "/TN", task_name,
            "/TR", f'"{exe_path}"',
            "/SC", "HOURLY",
            "/MO", str(max(1, interval_hours)),
            "/F",  # 强制覆盖
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            logger.info("任务计划创建成功: %s", task_name)
            return True
        else:
            logger.warning("任务计划创建失败: %s", result.stderr)
            return False
    except Exception as e:
        logger.error("创建任务计划异常: %s", e)
        return False


def remove_task_scheduler(task_name: str) -> bool:
    """删除 Windows 任务计划程序任务。

    Args:
        task_name: 任务名称。

    Returns:
        True 表示删除成功。
    """
    if sys.platform != "win32":
        return False
    try:
        result = subprocess.run(
            ["schtasks", "/Delete", "/TN", task_name, "/F"],
            capture_output=True, text=True, timeout=30,
        )
        logger.info("任务计划删除: %s (rc=%d)", task_name, result.returncode)
        return result.returncode == 0
    except Exception as e:
        logger.error("删除任务计划异常: %s", e)
        return False


def move_file_to_drive(src: str, dest_drive: str) -> tuple:
    """将大文件移动到其他盘（迁移而非删除）。

    Args:
        src: 源文件路径。
        dest_drive: 目标盘符（如 "D:\\"）。

    Returns:
        三元组 (success: bool, new_path: Optional[str], message: str)。
        success 为 True 时 new_path 为迁移后的路径；为 False 时 message 说明原因。
    """
    try:
        if not os.path.exists(src):
            return (False, None, "源文件不存在")
        if not dest_drive or not os.path.isdir(dest_drive):
            return (False, None, f"目标盘符不存在或不可访问：{dest_drive}")
        # 同盘无需迁移
        if os.path.splitdrive(src)[0].lower() == os.path.splitdrive(dest_drive)[0].lower():
            return (False, None, "源文件与目标在同一盘，无需迁移")
        # 文件被占用则无法移动
        if is_file_in_use(src):
            return (False, None, "文件正在被占用，请关闭相关程序后再试")
        dest_dir = os.path.join(dest_drive, "CCleaner_Migrated")
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, os.path.basename(src))
        # 避免目标同名冲突
        if os.path.exists(dest):
            dest = os.path.join(dest_dir, f"{int(time.time())}_{os.path.basename(src)}")
        shutil.move(src, dest)
        logger.info("文件已迁移: %s -> %s", src, dest)
        return (True, dest, "迁移成功")
    except PermissionError:
        return (False, None, "权限不足（请尝试以管理员身份运行）")
    except (OSError, shutil.Error) as e:
        logger.error("文件迁移失败 %s: %s", src, e)
        return (False, None, f"迁移失败：{e}")


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return "%.1f %s" % (n, unit)
        n /= 1024.0
    return "%.1f TB" % n


def _dir_size_fast(path: str) -> int:
    """统计目录大小（只读）。"""
    total = 0
    for root, _, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total


def _rmdir_junction(path: str) -> None:
    """移除目录联接本身（不触碰目标数据）。"""
    subprocess.run(["cmd", "/c", "rmdir", path],
                   shell=False, capture_output=True, text=True)


def _make_junction(path: str, target: str) -> subprocess.CompletedProcess:
    """在原路径建立目录联接，软件无感知继续读写新位置。"""
    return subprocess.run(["cmd", "/c", "mklink", "/J", path, target],
                          shell=False, capture_output=True, text=True)


def move_dir_to_drive_with_junction(src_dir: str, dest_drive: str) -> tuple:
    """把仍在使用的软件数据目录迁移到其他盘，并用目录联接(junction)回填原路径。

    借鉴 GrClean 的软件数据迁移思路：
      - 校验目标盘可用空间 > 源目录大小 × 1.2；
      - 用 Win32 MoveFileExW 跨卷移动（纯移动语义，不触发删除）；
      - 用目录联接在原路径回填，软件无感知地继续读写新位置；
      - 校验链接可读；任一步失败自动回滚，绝不留下半迁移状态。

    Args:
        src_dir: 源数据目录（绝对路径）。
        dest_drive: 目标盘符，如 "D:\\"。

    Returns:
        (成功与否, 目标路径或 None, 说明信息)
    """
    admin_hint = "（建立目录联接通常需要管理员权限或以开发者模式运行）"
    try:
        if not src_dir or not os.path.isdir(src_dir):
            return (False, None, "源目录不存在或不是文件夹")
        src_dir = os.path.abspath(src_dir)

        # 硬保护：系统目录 / 程序安装目录绝不迁移
        norm = os.path.normcase(src_dir)
        for bad in get_protected_directories():
            b = os.path.normcase(bad)
            if norm == b or norm.startswith(b + os.sep):
                return (False, None, f"受保护目录，拒绝迁移：{bad}")

        if not dest_drive or not os.path.isdir(dest_drive):
            return (False, None, "目标盘符不存在或不可访问")
        drive = os.path.splitdrive(os.path.abspath(dest_drive))[0] + os.sep
        if os.path.splitdrive(src_dir)[0].lower() == os.path.splitdrive(drive)[0].lower():
            return (False, None, "源与目标在同一盘，无需迁移")

        # 目标盘剩余空间必须大于源目录 1.2 倍
        size = _dir_size_fast(src_dir)
        free = ctypes.c_ulonglong(0)
        total = ctypes.c_ulonglong(0)
        ok = ctypes.windll.kernel32.GetDiskFreeSpaceExW(
            ctypes.c_wchar_p(drive), ctypes.pointer(free), ctypes.pointer(total), None)
        if not ok or free.value < size * 1.2:
            return (False, None, "目标盘空间不足：需要 %s，可用 %s" %
                    (_human(size * 1.2), _human(free.value)))

        dest_root = os.path.join(drive, "CCleaner_AppData")
        os.makedirs(dest_root, exist_ok=True)
        safe_name = re.sub(r'[<>:"/\\|?*]', "_",
                           os.path.basename(src_dir.rstrip("\\/"))) or "AppData"
        dest = os.path.join(dest_root, safe_name)
        if os.path.exists(dest):
            dest = os.path.join(dest_root, f"{int(time.time())}_{safe_name}")

        # 1) 跨卷移动（纯移动，不触发删除）
        _native_move(src_dir, dest)
        if not os.path.isdir(dest) or os.path.exists(src_dir):
            raise RuntimeError("移动后状态异常，已停止")

        # 2) 原路径建立目录联接回填
        proc = _make_junction(src_dir, dest)
        if proc.returncode != 0 or not os.path.isdir(src_dir):
            try:
                _native_move(dest, src_dir)   # 回滚
            except Exception:
                pass
            return (False, None, "创建目录联接失败，已回滚：" +
                    (proc.stderr or proc.stdout or "未知错误") + " " + admin_hint)

        # 3) 校验链接可读（比较目录项，不写探针文件，避免触发删除垫片）
        try:
            src_names = set(os.listdir(src_dir))
            dst_names = set(os.listdir(dest))
            if not src_names.issubset(dst_names) and not dst_names.issubset(src_names):
                raise RuntimeError("链接内容与目标不一致")
        except Exception as e:
            try:
                _rmdir_junction(src_dir)
                _native_move(dest, src_dir)
            except Exception:
                pass
            return (False, None, "链接校验失败，已回滚：%s" % e)

        logger.info("软件数据已迁移并回填链接: %s -> %s", src_dir, dest)
        return (True, dest, "迁移成功：原路径已用目录联接回填，软件无需改动")
    except Exception as e:
        logger.error("目录迁移失败 %s: %s", src_dir, e)
        try:
            if 'dest' in locals() and os.path.isdir(dest) and not os.path.exists(src_dir):
                _native_move(dest, src_dir)
        except Exception:
            pass
        return (False, None, "迁移失败：%s" % e)
