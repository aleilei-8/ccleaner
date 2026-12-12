# -*- coding: utf-8 -*-
"""GUI 界面模块 v3.7.8

v3.7.8：新增 华为日志/USOShared/360沙箱 真实缓存规则（约1.05GB）；概览页新增「本次可清约 X」汇总横幅，
        把散落小项合并成一个醒目口径，勾选实时联动，清理页摘要同步该口径，杜绝"扫描很多、实清很少"的数字落差。
v3.7.6：恢复站分页渲染（修复上千项撑爆画布导致操作卡片空白），新增一键全部恢复/按大小排序；深度清理默认勾选全部可恢复大项；v3.7.5 区分「本次可清 / 总扫描」。

v3.7：扫描/清理改为双进度条面板，支持全局连续清理进度、百分比、ETA 与取消。

v3.6（借鉴 C盘清理精灵）：
- 新增「系统盘点」只读页：启动项 / 已安装程序 / 计划任务 / 自动服务 / 内核驱动 /
  页面文件与用户目录位置 / 大安装包与卸载残留 / 磁盘类型，可导出 JSON 与 Markdown；
- 迁移页支持从盘点结果挑选用户目录，复用 junction 无损迁移；
- 清理前后可用空间对比，以及 C 盘告急时的明显提醒。

v3.5（借鉴 MangoDisk）：
- 空间分析改为严格只读（不再在扫描阶段偷偷删空文件夹）；
- C盘分析新增 squarified 矩形树图，可逐级下钻查看目录占用；
- 新增空间快照与「空间变化」对比，找出增长最快的目录/文件；
- 清理类别支持离线「解读」，说明安全边界与可恢复性。

v3.3 重构：
- 全新品牌图标：窗口 / 任务栏 / 侧栏 Logo 统一使用生成的精致 App 图标；
- 左侧导航重构为「分组 + 专区切割」：更大的字号、更宽松的间距、当前项高亮，
  并将「分析」拆为两个并列子菜单：📊 C盘分析 与 📦 文件迁移；
- 整体视觉更大气、层次更清晰（品牌区 / 主菜单 / 分析工具 / 底部权限状态）。
"""

import os
import re
import sys
import json
import logging
import threading
import datetime
import tkinter as tk
import tkinter.filedialog as filedialog
import customtkinter as ctk
from typing import Dict, Optional, List

from scanner import Scanner, ScanCategory
from cleaner import Cleaner, CleanResult, AutoCleaner
from quarantine import Quarantine
from config import Config, get_default_categories
from utils import get_disk_usage, format_size, get_disk_usage_percent, is_process_elevated
from analyzer import SpaceAnalyzer, SpaceAnalysis
from systemtools import (
    get_installed_programs, get_startup_items, set_startup_enabled,
    uninstall_program, find_registry_residuals, delete_registry_residual,
    create_task_scheduler, remove_task_scheduler, move_file_to_drive,
    move_dir_to_drive_with_junction,
)
from report import generate_clean_report
from health import compute_health
from utils import get_all_drives
from snapshots import (
    build_snapshot, save_snapshot, list_snapshots, load_snapshot, compare_snapshots,
)
from treemap import squarify
from explain import explain_category
from inventory import collect_inventory, format_inventory_md

logger = logging.getLogger(__name__)


class ConfirmDialog(ctk.CTkToplevel):
    """自定义确认弹窗。

    修复点：原生 ``tkinter.messagebox.askyesno`` 在内容过长（如深度清理的 41
    类清单）时会把弹窗撑到超出屏幕高度，导致底部的「确定」按钮被挤出可视区、
    无法点击。本弹窗将长内容放进**可滚动主体**，把「确定 / 取消」按钮**固定
    在底部页脚**（永远可见），并限制窗口最大高度为屏幕 82%，彻底解决点不到的问题。
    注意：footer 必须先于 body 打包，否则 body 的 expand 会把页脚挤成 1×1。
    """

    def __init__(self, master, title: str = "确认操作", message: str = "",
                 confirm_text: str = "确定", cancel_text: str = "取消",
                 accent: str = "#1E88E5", info_only: bool = False):
        super().__init__(master)
        self.result = False
        self.title(title)
        self.resizable(True, True)
        self.configure(fg_color="#0f1422")
        self.transient(master)
        self.grab_set()
        self.attributes("-topmost", True)

        # 头部
        header = ctk.CTkFrame(self, fg_color="#161d33", corner_radius=0, height=54)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)
        ctk.CTkLabel(
            header, text=f"🛡 {title}",
            font=ctk.CTkFont(size=15, weight="bold"), text_color="#eaf2ff",
        ).pack(side="left", padx=18, pady=12)

        # 底部固定按钮栏：必须先于 body 打包，否则 body 的 expand=True
        # 会吃光剩余空间，把 footer 挤成 1×1，导致确定/取消按钮点不到。
        footer = ctk.CTkFrame(self, fg_color="#161d33", corner_radius=0, height=62)
        footer.pack(fill="x", side="bottom")
        footer.pack_propagate(False)

        # 主体（可滚动，承载长文本，溢出时内部滚动而非撑大窗口）
        body = ctk.CTkScrollableFrame(self, fg_color="#0f1422")
        body.pack(fill="both", expand=True, padx=18, pady=14)
        ctk.CTkLabel(
            body, text=message, font=ctk.CTkFont(size=12),
            text_color="#cdd9f0", justify="left", anchor="nw",
            wraplength=540,
        ).pack(anchor="nw", fill="x", padx=4, pady=4)
        if not info_only:
            ctk.CTkButton(
                footer, text=cancel_text, width=120, height=38,
                fg_color="#2b3566", hover_color="#37447a", command=self._cancel,
            ).pack(side="right", padx=(8, 18), pady=12)
        ctk.CTkButton(
            footer, text=confirm_text if not info_only else (cancel_text or "知道了"),
            width=120, height=38,
            fg_color=accent, hover_color="#1565c0", command=self._ok,
        ).pack(side="right", padx=(8, 18) if info_only else 8, pady=12)

        # 尺寸：按内容估算，但限制最大高度为屏幕 82%，保证按钮永不可见区域外
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w = 600
        line_count = message.count("\n") + 1
        desired_h = 54 + 62 + max(28 * line_count, 60) + 36  # 头部+页脚+正文+留白
        max_h = int(sh * 0.82)
        h = min(max(desired_h, 240), max_h)
        self.minsize(460, 220)
        self.maxsize(sw, sh)
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")

        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Return>", lambda _e: self._ok())
        self.bind("<Escape>", lambda _e: self._cancel())
        self.focus_set()

    def _ok(self):
        self.result = True
        self.grab_release()
        self.destroy()

    def _cancel(self):
        self.result = False
        self.grab_release()
        self.destroy()


class CleanerGUI(ctk.CTk):
    """C盘清理大师主界面 v3.7。"""

    COLOR_ACCENT = "#1E88E5"
    COLOR_ACCENT_DK = "#0B3DA0"
    COLOR_SUCCESS = "#43A047"
    COLOR_WARNING = "#FB8C00"
    COLOR_DANGER = "#E53935"
    COLOR_BG_DARK = "#0f1422"
    COLOR_BG_CARD = "#161d33"
    COLOR_BG_FRAME = "#1d2742"
    BORDER = "#2b3566"
    TEXT = "#cdd9f0"
    SUBTEXT = "#8aa0c4"
    MUTED = "#5f7196"

    # 生成的图标文件（build 后会优先使用 app_icon.png / app_icon.ico）
    _GENERATED_ICON = "Modern_flat_app_icon_for_a_Win_2026-11-08T15-26-22.png"

    def __init__(self):
        super().__init__()

        self.title("C盘清理大师 v3.7.8")
        self.geometry("1100x780")
        self.minsize(900, 660)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        self.configure(fg_color=self.COLOR_BG_DARK)

        # 核心组件
        self._config = Config()
        self._scanner = Scanner()
        self._cleaner = Cleaner()
        self._quarantine = Quarantine()
        self._auto_cleaner = AutoCleaner(self._cleaner, self._scanner)
        self._scan_results: Dict[str, ScanCategory] = {}
        self._category_vars: Dict[str, ctk.BooleanVar] = {}
        self._scan_thread: Optional[threading.Thread] = None
        self._clean_thread: Optional[threading.Thread] = None
        self._scan_start_time = None
        self._clean_start_time = None
        self._clean_cancel_requested = False
        self._analyze_thread: Optional[threading.Thread] = None
        self._nav_buttons: Dict[str, ctk.CTkButton] = {}
        self._migrate_rows: Dict[str, tuple] = {}        # 迁移页：path -> (row, btn, label)
        self._analyze_large_rows: Dict[str, tuple] = {}   # 分析页大文件：path -> (row, btn, label)
        self._treemap_items: List[tuple] = []             # (label, size, path)
        self._treemap_rects: List[tuple] = []             # (x1,y1,x2,y2,path,label)
        self._treemap_stack: List[List[tuple]] = []
        self._snapshot_paths: List[str] = []
        self._migrate_selected_path: Optional[str] = None
        self._current_view: str = "概览"
        self._smart_clean_pending: bool = False
        self._current_clean_group: str = "quick"
        self._dry_run_mode: bool = self._config.dry_run_default
        self._brand_img = None
        self._brand_img_lg = None
        self._tk_icon = None

        self._load_icon()
        self._build_layout()
        self._refresh_dashboard()
        self._log("欢迎使用 C盘清理大师 v3.7.8（扫描/清理双进度条 / 系统盘点 / 空间可视化 / 快照对比）")

    # ======================== 图标 ========================

    def _resource_path(self, name: str) -> str:
        """解析打包后 / 开发时的资源路径。"""
        if getattr(sys, "frozen", False):
            base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
        else:
            base = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(base, name)

    def _find_icon(self) -> Optional[str]:
        for cand in ("app_icon.png", self._GENERATED_ICON, "app_icon.ico"):
            p = self._resource_path(cand)
            if os.path.exists(p):
                return p
        return None

    def _load_icon(self):
        """加载品牌图标：窗口图标（tk.PhotoImage，无需 PIL）+ 侧栏 Logo（CTkImage，需 PIL）。"""
        path = self._find_icon()
        if not path:
            return
        try:
            self._tk_icon = tk.PhotoImage(file=path)
            self.iconphoto(True, self._tk_icon)
        except Exception as e:
            logger.warning("窗口图标加载失败: %s", e)
        try:
            from PIL import Image
            img = Image.open(path).convert("RGBA")
            self._brand_img = ctk.CTkImage(light_image=img, dark_image=img, size=(30, 30))
            self._brand_img_lg = ctk.CTkImage(light_image=img, dark_image=img, size=(54, 54))
        except Exception:
            self._brand_img = None
            self._brand_img_lg = None

    # ======================== 顶层布局 ========================

    def _build_layout(self):
        # 顶部标题栏
        self._header = ctk.CTkFrame(self, fg_color=self.COLOR_BG_CARD, corner_radius=0, height=60)
        self._header.pack(fill="x", side="top")
        self._header.pack_propagate(False)

        if self._brand_img:
            ctk.CTkLabel(self._header, image=self._brand_img, text="").pack(side="left", padx=(16, 6))
        ctk.CTkLabel(
            self._header, text="C盘清理大师",
            font=ctk.CTkFont(size=18, weight="bold"), text_color="#eaf2ff",
        ).pack(side="left")
        ctk.CTkLabel(
            self._header, text="v3.7.8", font=ctk.CTkFont(size=10),
            text_color="#9fd8ff", fg_color="#16335f", corner_radius=6,
        ).pack(side="left", padx=(8, 0))

        self._disk_label = ctk.CTkLabel(
            self._header, text="C 盘信息加载中...",
            font=ctk.CTkFont(size=12), text_color="#9fd8ff",
        )
        self._disk_label.pack(side="left", padx=24)

        self._perm_label = ctk.CTkLabel(
            self._header, text="", font=ctk.CTkFont(size=11), text_color="#ffc878",
        )
        self._perm_label.pack(side="right", padx=14)

        # 主体：左侧栏 + 内容
        self._body = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self._body.pack(fill="both", expand=True, side="top")

        # 左侧导航栏
        self._sidebar = ctk.CTkFrame(self._body, fg_color=self.COLOR_BG_CARD, width=252, corner_radius=0)
        self._sidebar.pack(side="left", fill="y")
        self._sidebar.pack_propagate(False)

        self._build_sidebar()

        # 内容区
        self._content = ctk.CTkFrame(self._body, fg_color=self.COLOR_BG_DARK, corner_radius=0)
        self._content.pack(side="left", fill="both", expand=True)

        # 管理员权限提示横幅（未提权时显示）
        if not is_process_elevated():
            self._admin_banner = ctk.CTkFrame(self._content, fg_color="#3a2a14", corner_radius=10)
            self._admin_banner.pack(fill="x", padx=18, pady=(16, 0))
            ctk.CTkLabel(
                self._admin_banner,
                text="⚠ 当前未以管理员身份运行：WinSxS / 系统还原点 / 休眠文件等系统级清理需要管理员权限",
                font=ctk.CTkFont(size=11), text_color="#ffcf8f",
            ).pack(side="left", padx=14, pady=10)
            ctk.CTkButton(
                self._admin_banner, text="以管理员重启", width=120, height=30,
                fg_color=self.COLOR_WARNING, command=self._relaunch_admin,
            ).pack(side="right", padx=14, pady=10)

        # C 盘空间告急横幅（v3.6：可用率低于 10% 时自动显示）
        self._low_space_banner = ctk.CTkFrame(self._content, fg_color="#4a1e1e", corner_radius=10)
        self._low_space_label = ctk.CTkLabel(
            self._low_space_banner, text="", font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#ffb4b4", justify="left")
        self._low_space_label.pack(side="left", padx=14, pady=10)
        ctk.CTkButton(
            self._low_space_banner, text="立即扫描", width=100, height=30,
            fg_color="#c62828", hover_color="#8e0000",
            command=lambda: (self._show_view("清理"), self._on_scan()),
        ).pack(side="right", padx=14, pady=10)
        self._low_space_banner.pack_forget()

        # 视图容器
        self._view_container = ctk.CTkFrame(self._content, fg_color="transparent", corner_radius=0)
        self._view_container.pack(fill="both", expand=True, padx=18, pady=16)

        # 底部全局状态栏
        self._status_bar = ctk.CTkFrame(self._content, fg_color=self.COLOR_BG_CARD, corner_radius=10, height=34)
        self._status_bar.pack(fill="x", padx=18, pady=(0, 16))
        self._status_bar.pack_propagate(False)
        self._status_label = ctk.CTkLabel(
            self._status_bar, text="就绪", text_color=self.SUBTEXT, font=ctk.CTkFont(size=11))
        self._status_label.pack(side="left", padx=14, pady=4)

        # 构建各视图
        self._views: Dict[str, ctk.CTkFrame] = {}
        self._build_dashboard_view()
        self._build_clean_view()
        self._build_cdisk_view()
        self._build_inventory_view()
        self._build_migrate_view()
        self._build_manage_view()
        self._build_restore_view()
        self._build_settings_view()

        self._show_view("概览")

    def _build_sidebar(self):
        """构建品牌区 + 分组导航（主菜单 / 分析工具）+ 底部权限状态。"""
        # 品牌区
        brand = ctk.CTkFrame(self._sidebar, fg_color="transparent")
        brand.pack(fill="x", padx=20, pady=(22, 6))
        if self._brand_img_lg:
            ctk.CTkLabel(brand, image=self._brand_img_lg, text="").pack(side="left", padx=(0, 12))
        title = ctk.CTkFrame(brand, fg_color="transparent")
        title.pack(side="left", fill="x")
        ctk.CTkLabel(
            title, text="C盘清理大师", font=ctk.CTkFont(size=18, weight="bold"),
            text_color="#eaf2ff",
        ).pack(anchor="w")
        ctk.CTkLabel(
            title, text="智能 · 安全 · 彻底清理", font=ctk.CTkFont(size=11),
            text_color=self.SUBTEXT,
        ).pack(anchor="w", pady=(2, 0))

        # 分隔线
        sep = ctk.CTkFrame(self._sidebar, height=1, fg_color=self.BORDER)
        sep.pack(fill="x", padx=20, pady=(10, 4))

        nav = ctk.CTkFrame(self._sidebar, fg_color="transparent")
        nav.pack(fill="both", expand=True, padx=14)

        # 主菜单
        self._section_label(nav, "主 菜 单")
        for key, icon in [("概览", "🏠"), ("清理", "🧹"), ("系统盘点", "🔎"),
                          ("管理", "🛠"), ("恢复站", "♻️"), ("设置", "⚙️")]:
            self._make_nav_button(nav, key, icon, sub=False)

        # 分析工具（两个并列子菜单）
        self._section_label(nav, "分 析 工 具")
        sub = ctk.CTkFrame(nav, fg_color="transparent")
        sub.pack(fill="x", padx=8, pady=(2, 6))
        sub.grid_columnconfigure(0, weight=1)
        sub.grid_columnconfigure(1, weight=1)
        self._make_nav_button(sub, "C盘分析", "📊", sub=True, col=0)
        self._make_nav_button(sub, "文件迁移", "📦", sub=True, col=1)

        # 底部权限状态
        foot = ctk.CTkFrame(self._sidebar, fg_color="transparent")
        foot.pack(fill="x", side="bottom", padx=20, pady=(0, 16))
        ctk.CTkFrame(foot, height=1, fg_color=self.BORDER).pack(fill="x", pady=(0, 10))
        self._sidebar_status = ctk.CTkLabel(
            foot, text="", font=ctk.CTkFont(size=11), text_color=self.SUBTEXT,
        )
        self._sidebar_status.pack(anchor="w")
        if is_process_elevated():
            self._sidebar_status.configure(text="● 已以管理员运行", text_color=self.COLOR_SUCCESS)
        else:
            self._sidebar_status.configure(
                text="● 普通权限（系统级清理需管理员）", text_color=self.COLOR_WARNING)

    def _section_label(self, parent, text: str):
        ctk.CTkLabel(
            parent, text=text, font=ctk.CTkFont(size=11, weight="bold"),
            text_color=self.MUTED,
        ).pack(anchor="w", padx=10, pady=(14, 6))

    def _make_nav_button(self, parent, key, icon, sub=False, col=None):
        if sub:
            btn = ctk.CTkButton(
                parent, text=f"{icon} {key}", anchor="center",
                height=42, corner_radius=9, border_width=1, border_color=self.BORDER,
                fg_color="transparent", text_color=self.SUBTEXT, hover_color="#222b47",
                font=ctk.CTkFont(size=13),
                command=lambda k=key: self._show_view(k),
            )
            btn.grid(row=0, column=col, padx=4, pady=4, sticky="ew")
        else:
            btn = ctk.CTkButton(
                parent, text=f"  {icon}   {key}", anchor="w",
                height=48, corner_radius=10, fg_color="transparent",
                text_color=self.SUBTEXT, hover_color="#222b47",
                font=ctk.CTkFont(size=14),
                command=lambda k=key: self._show_view(k),
            )
            btn.pack(fill="x", padx=6, pady=7)
        self._nav_buttons[key] = btn
        return btn

    # ---------- 通用 UI 构件 ----------

    def _card(self, parent, title=None, **kw):
        """创建一个带标题的卡片（功能分区）。"""
        f = ctk.CTkFrame(
            parent, fg_color=self.COLOR_BG_CARD, border_color=self.BORDER,
            border_width=1, corner_radius=12, **kw)
        if title:
            ctk.CTkLabel(
                f, text=title, font=ctk.CTkFont(size=13, weight="bold"), text_color="#9fd8ff",
            ).pack(anchor="w", padx=16, pady=(14, 8))
        return f

    def _compact_card(self, parent, title=None, **kw):
        """概览页专用紧凑卡片：标题内边距更小，保证首屏容纳更多控件。"""
        f = ctk.CTkFrame(
            parent, fg_color=self.COLOR_BG_CARD, border_color=self.BORDER,
            border_width=1, corner_radius=12, **kw)
        if title:
            ctk.CTkLabel(
                f, text=title, font=ctk.CTkFont(size=12, weight="bold"),
                text_color="#9fd8ff",
            ).pack(anchor="w", padx=14, pady=(8, 4))
        return f

    def _stat_card(self, parent, title, value):
        """创建一个统计数字卡片，返回带 _value_label 属性的框架。"""
        f = ctk.CTkFrame(
            parent, fg_color=self.COLOR_BG_CARD, border_color=self.BORDER, border_width=1, corner_radius=12)
        ctk.CTkLabel(f, text=title, font=ctk.CTkFont(size=11), text_color=self.SUBTEXT).pack(
            anchor="w", padx=16, pady=(14, 2))
        val = ctk.CTkLabel(f, text=value, font=ctk.CTkFont(size=18, weight="bold"), text_color="#e6f0ff")
        val.pack(anchor="w", padx=16, pady=(0, 14))
        f._value_label = val
        return f

    def _show_view(self, name: str):
        """切换显示指定视图。"""
        for f in self._views.values():
            if f is not None:
                f.pack_forget()
        view = self._views.get(name)
        if view:
            view.pack(fill="both", expand=True)
        for k, btn in self._nav_buttons.items():
            active = (k == name)
            if k in ("C盘分析", "文件迁移"):
                btn.configure(
                    fg_color=self.COLOR_ACCENT if active else "transparent",
                    text_color="#ffffff" if active else self.SUBTEXT,
                    border_color=self.COLOR_ACCENT if active else self.BORDER,
                    hover_color=self.COLOR_ACCENT if active else "#222b47",
                )
            else:
                btn.configure(
                    fg_color=self.COLOR_ACCENT if active else "transparent",
                    text_color="#ffffff" if active else self.SUBTEXT,
                    hover_color=self.COLOR_ACCENT if active else "#222b47",
                )
        self._current_view = name
        if name == "概览":
            self._refresh_dashboard()
        elif name == "系统盘点":
            if getattr(self, "_inventory_report", None) is None:
                self._on_inventory_scan()
        elif name == "恢复站":
            self._refresh_restore_tab()
        elif name == "清理":
            self._refresh_category_list()

    # ======================== 概览（仪表盘）视图 ========================

    def _build_dashboard_view(self):
        # v3.7.8：概览页可滚动；快捷操作置顶常驻，进度/空间卡片压缩避免按钮被挤出视口
        v = ctk.CTkScrollableFrame(self._view_container, fg_color="transparent")
        self._views["概览"] = v

        # 顶部快捷操作条：快速扫描等高频按钮始终可见
        qa = ctk.CTkFrame(
            v, fg_color=self.COLOR_BG_CARD, border_color=self.BORDER,
            border_width=1, corner_radius=12)
        qa.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(
            qa, text="快捷操作", font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#9fd8ff").pack(side="left", padx=(14, 10), pady=8)
        self._dash_scan_btn = ctk.CTkButton(
            qa, text="🔍 快速扫描", command=self._on_scan,
            fg_color=self.COLOR_ACCENT, width=132, height=32)
        self._dash_scan_btn.pack(side="left", padx=(0, 8), pady=8)
        ctk.CTkButton(
            qa, text="🚀 智能清理", command=self._on_smart_clean,
            fg_color=self.COLOR_SUCCESS, width=132, height=32,
        ).pack(side="left", padx=(0, 8), pady=8)
        ctk.CTkButton(
            qa, text="📊 空间分析", command=lambda: self._show_view("C盘分析"),
            fg_color=self.COLOR_BG_FRAME, width=132, height=32,
        ).pack(side="left", padx=(0, 8), pady=8)
        ctk.CTkButton(
            qa, text="🪄 C盘瘦身向导", command=self._on_slim_wizard,
            fg_color="#3f51b5", width=132, height=32,
        ).pack(side="left", padx=(0, 8), pady=8)

        # 紧凑任务进度：标题与 ETA 同行，扫描 / 清理各一行
        prog = self._compact_card(v)
        prog.pack(fill="x", pady=(0, 10))
        head = ctk.CTkFrame(prog, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(8, 0))
        ctk.CTkLabel(
            head, text="任务进度", font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#9fd8ff").pack(side="left")
        self._dash_eta = ctk.CTkLabel(
            head, text="就绪", font=ctk.CTkFont(size=10), text_color=self.MUTED)
        self._dash_eta.pack(side="right")

        pg = ctk.CTkFrame(prog, fg_color="transparent")
        pg.pack(fill="x", padx=12, pady=(4, 8))
        pg.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(pg, text="扫描", width=34, anchor="w",
                     font=ctk.CTkFont(size=11), text_color=self.SUBTEXT
                     ).grid(row=0, column=0, pady=2)
        self._dash_scan_progress = ctk.CTkProgressBar(
            pg, height=8, progress_color=self.COLOR_ACCENT, fg_color="#1b2440")
        self._dash_scan_progress.grid(row=0, column=1, sticky="ew", padx=(4, 6), pady=2)
        self._dash_scan_progress.set(0)
        self._dash_scan_pct = ctk.CTkLabel(
            pg, text="0%", width=38, font=ctk.CTkFont(size=10), text_color=self.MUTED)
        self._dash_scan_pct.grid(row=0, column=2, pady=2)
        self._dash_scan_status = ctk.CTkLabel(
            pg, text="等待扫描", width=88, anchor="w", font=ctk.CTkFont(size=10),
            text_color=self.MUTED)
        self._dash_scan_status.grid(row=0, column=3, sticky="w", padx=(6, 4), pady=2)

        ctk.CTkLabel(pg, text="清理", width=34, anchor="w",
                     font=ctk.CTkFont(size=11), text_color=self.SUBTEXT
                     ).grid(row=1, column=0, pady=2)
        self._dash_clean_progress = ctk.CTkProgressBar(
            pg, height=8, progress_color=self.COLOR_SUCCESS, fg_color="#1b2440")
        self._dash_clean_progress.grid(row=1, column=1, sticky="ew", padx=(4, 6), pady=2)
        self._dash_clean_progress.set(0)
        self._dash_clean_pct = ctk.CTkLabel(
            pg, text="0%", width=38, font=ctk.CTkFont(size=10), text_color=self.MUTED)
        self._dash_clean_pct.grid(row=1, column=2, pady=2)
        self._dash_clean_status = ctk.CTkLabel(
            pg, text="等待清理", width=88, anchor="w", font=ctk.CTkFont(size=10),
            text_color=self.MUTED)
        self._dash_clean_status.grid(row=1, column=3, sticky="w", padx=(6, 4), pady=2)

        # v3.7.8：汇总口径横幅——把散落的缓存/日志小项合并成一个醒目的"本次可清约 X"大数字
        rollup = self._compact_card(v)
        rollup.pack(fill="x", pady=(0, 10))
        self._rollup_value = ctk.CTkLabel(
            rollup, text="扫描后显示本次可清总量",
            font=ctk.CTkFont(size=19, weight="bold"), text_color="#7ee0b8")
        self._rollup_value.pack(side="left", padx=(14, 10), pady=(9, 9))
        self._rollup_detail = ctk.CTkLabel(
            rollup, text="总扫描 — · 当前页已勾选 —",
            font=ctk.CTkFont(size=11), text_color=self.MUTED, anchor="w")
        self._rollup_detail.pack(side="left", fill="x", expand=True, pady=(9, 9))

        top = ctk.CTkFrame(v, fg_color="transparent")
        top.pack(fill="x", pady=(0, 10))

        donut_card = self._compact_card(top, "C 盘空间", width=208)
        donut_card.pack(side="left", padx=(0, 10), fill="y")
        self._donut = tk.Canvas(
            donut_card, width=104, height=104, bg=self.COLOR_BG_CARD, highlightthickness=0)
        self._donut.pack(padx=12, pady=(2, 0))
        self._donut_text = ctk.CTkLabel(
            donut_card, text="", font=ctk.CTkFont(size=10), text_color=self.SUBTEXT)
        self._donut_text.pack(pady=(0, 6))

        stats = ctk.CTkFrame(top, fg_color="transparent")
        stats.pack(side="left", fill="both", expand=True)
        stats.grid_columnconfigure(0, weight=1)
        stats.grid_columnconfigure(1, weight=1)
        stats.grid_rowconfigure(0, weight=1)
        stats.grid_rowconfigure(1, weight=1)
        self._stat_total = self._stat_card(stats, "总容量", "-")
        self._stat_used = self._stat_card(stats, "已用", "-")
        self._stat_free = self._stat_card(stats, "可用", "-")
        self._stat_recover = self._stat_card(stats, "本次可清 / 总扫描", "扫描后显示")
        self._stat_recover._value_label.configure(font=ctk.CTkFont(size=13, weight="bold"))
        self._stat_total.grid(row=0, column=0, padx=6, pady=6, sticky="nsew")
        self._stat_used.grid(row=0, column=1, padx=6, pady=6, sticky="nsew")
        self._stat_free.grid(row=1, column=0, padx=6, pady=6, sticky="nsew")
        self._stat_recover.grid(row=1, column=1, padx=6, pady=6, sticky="nsew")

        mid = ctk.CTkFrame(v, fg_color="transparent")
        mid.pack(fill="x", pady=(0, 10))

        health = self._compact_card(mid, "系统健康评分")
        health.pack(side="left", padx=(0, 10), fill="both", expand=True)
        self._health_label = ctk.CTkLabel(
            health, text="--", font=ctk.CTkFont(size=22, weight="bold"), text_color="#e6f0ff")
        self._health_label.pack(padx=12, pady=(0, 0))
        self._health_desc = ctk.CTkLabel(
            health, text="扫描后评估", text_color=self.SUBTEXT, font=ctk.CTkFont(size=11),
            wraplength=340, justify="left")
        self._health_desc.pack(padx=12, pady=(2, 8))

        tip = self._compact_card(mid, "使用建议")
        tip.pack(side="left", fill="both", expand=True)
        ctk.CTkLabel(
            tip,
            text="• 「本次可清约 X」= 当前清理页已勾选类别的合计；未勾的深度/需管理员/社交大项不计入，勾选后实时更新。\n"
                 "• 「总扫描」是全部命中的缓存/日志总量；两者有差距属正常，不是清理漏项。\n"
                 "• 隔离模式默认开启：清理文件先进入恢复站，可一键还原。\n"
                 "• 大文件可在「文件迁移」中移动；系统级清理请右键「以管理员身份运行」。",
            font=ctk.CTkFont(size=11), text_color=self.SUBTEXT, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 8))

    def _update_rollup(self):
        """v3.7.8 统一口径：计算「本次可清 / 总扫描」并同步概览横幅、统计卡。

        「本次可清」= 当前清理页已勾选类别的命中体积之和；未勾选的深度、
        需管理员、社交大项一律不计入。「总扫描」= 全部命中体积。
        返回 (total_scan, selected_size, selected_count, group_count)。
        """
        rollup_value = getattr(self, "_rollup_value", None)
        if rollup_value is None:
            return 0, 0, 0, 0
        if not getattr(self, "_scan_results", None):
            rollup_value.configure(text="扫描后显示本次可清总量")
            detail = getattr(self, "_rollup_detail", None)
            if detail is not None:
                detail.configure(text="总扫描 — · 当前页已勾选 — · 点击「快速扫描」开始")
            recover = getattr(self, "_stat_recover", None)
            if recover is not None:
                recover._value_label.configure(text="扫描后显示")
            return 0, 0, 0, 0

        cats = get_default_categories()
        group = getattr(self, "_current_clean_group", "quick")
        total_scan = sum(r.total_size for r in self._scan_results.values())
        selected_size = 0
        selected_count = 0
        group_count = 0
        for name, sc in self._scan_results.items():
            cfg = cats.get(name, {})
            if cfg.get("tab", "quick") != group:
                continue
            group_count += 1
            var = self._category_vars.get(name)
            selected = var.get() if var is not None else self._is_smart_safe(cfg)
            if selected:
                selected_count += 1
                selected_size += sc.total_size

        rollup_value.configure(text=f"本次可清约 {format_size(selected_size)}")
        detail = getattr(self, "_rollup_detail", None)
        if detail is not None:
            group_name = "快速" if group == "quick" else "深度"
            detail.configure(
                text=f"总扫描 {format_size(total_scan)} · {group_name}页已勾选 {selected_count}/{group_count} 类 · 隔离可恢复")
        recover = getattr(self, "_stat_recover", None)
        if recover is not None:
            recover._value_label.configure(
                text=f"{format_size(selected_size)} / {format_size(total_scan)}")
        return total_scan, selected_size, selected_count, group_count

    def _on_category_toggle(self):
        """勾选变化后立即刷新汇总口径，避免界面数字滞后。"""
        total_scan, selected_size, selected_count, _ = self._update_rollup()
        summary = getattr(self, "_summary_label", None)
        if summary is not None and getattr(self, "_scan_results", None):
            summary.configure(
                text=f"本次可清约 {format_size(selected_size)}（已勾选 {selected_count} 类）"
                     f" · 总扫描 {format_size(total_scan)}")

    def _refresh_dashboard(self):
        try:
            total, used, free = get_disk_usage("C:\\")
            pct = get_disk_usage_percent("C:\\")
            self._draw_donut(self._donut, pct)
            self._donut_text.configure(text=f"已用 {format_size(used)} / 共 {format_size(total)}")
            self._stat_total._value_label.configure(text=format_size(total))
            self._stat_used._value_label.configure(text=format_size(used))
            self._stat_free._value_label.configure(text=format_size(free))
            self._update_rollup()
            score, desc, color = self._compute_health(pct, free)
            self._health_label.configure(text=str(score), text_color=color)
            self._health_desc.configure(text=desc)
            # v3.6：C 盘空间告急提醒（可用率 < 10%）
            free_pct = 100.0 - pct
            if free_pct < 10:
                self._low_space_label.configure(
                    text=f"⚠ C 盘空间告急：仅剩 {format_size(free)}（可用 {free_pct:.1f}%）。"
                         "建议立即扫描清理，或在「系统盘点」查看是谁在占空间。")
                self._low_space_banner.pack(
                    fill="x", padx=18, pady=(8, 0), before=self._view_container)
            else:
                self._low_space_banner.pack_forget()
        except Exception as e:
            logger.error("刷新仪表盘失败: %s", e)

    def _compute_health(self, pct, free_bytes):
        """11 因素健康度评分（借鉴 GrClean 模型，本地化为 CCleaner 可采集数据）。"""
        total, used, free = get_disk_usage("C:\\")
        ctx = {
            # pct 是"已用率"，health 模型要的是"可用率"
            "free_percent": 100.0 - pct,
            "free_bytes": free_bytes,
            "total_bytes": total,
            "startup_count": getattr(self, "_startup_count", 8),
            "registry_count": getattr(self, "_registry_count", 60),
        }
        if self._scan_results:
            cats = self._scan_results

            def total_of(*keywords):
                return sum(r.total_size for n, r in cats.items()
                           if any(k in n for k in keywords))

            ctx["junk_bytes"] = total_of("缓存", "临时", "垃圾", "残留", "日志", "转储", "清扫")
            ctx["social_bytes"] = total_of("微信", "QQ", "钉钉", "企业微信", "飞书",
                                            "微博", "抖音", "陌陌", "Soul", "社交")
            ctx["backlog_bytes"] = total_of("更新", "升级", "传递优化")
            ctx["releasable_sys_bytes"] = total_of("休眠", "还原点", "Windows.old")

        report = compute_health(ctx)
        self._health_report = report
        advice = report.advices[0] if report.advices else report.grade
        return (report.score, f"{report.grade} · {advice}", report.color)

    def _on_slim_wizard(self):
        """C 盘瘦身向导：聚合所有可释放项，给出一键可释放总量预估。"""
        if not self._scan_results:
            dlg = ConfirmDialog(
                self, "C盘瘦身向导",
                "尚未扫描，无法估算可释放空间。\n是否先执行一次快速扫描？",
                confirm_text="开始扫描", cancel_text="稍后")
            if dlg.result:
                self._wizard_pending = True
                self._show_view("清理")
                self._on_scan()
            return

        report = getattr(self, "_health_report", None) or compute_health({})
        lines = [
            f"健康评分：{report.score} / 100（{report.grade}）",
            "",
            "【一键可释放空间预估】",
        ]
        total = 0
        for name, cat in sorted(self._scan_results.items(),
                                key=lambda kv: kv[1].total_size, reverse=True):
            if cat.total_size <= 0:
                continue
            tier = get_default_categories().get(name, {}).get("social_tier", "")
            mark = {"safe": "①安全", "advice": "②建议",
                    "caution": "③谨慎", "locked": "④锁定"}.get(tier, "")
            lines.append(f"  • {name}{('（' + mark + '）') if mark else ''}: {format_size(cat.total_size)}")
            if tier not in ("locked", "caution"):
                total += cat.total_size
        lines += [
            "",
            f"合计可安全释放：约 {format_size(total)}",
            "",
            "【重点建议】",
        ]
        for a in report.advices[:4]:
            lines.append(f"  • {a}")
        lines += [
            "",
            "说明：向导只做预估与勾选建议；实际清理继续走「确认清单 → 隔离区 → 可一键还原」流程，",
            "不会永久删除任何文件；聊天记录数据库永久锁定，不参与任何清理。",
        ]
        dlg = ConfirmDialog(
            self, "C盘瘦身向导", "\n".join(lines),
            confirm_text="按建议清理", cancel_text="稍后处理")
        if dlg.result:
            self._select_safe_only()
            self._show_view("清理")
            self._on_clean()

    def _draw_donut(self, canvas, percent):
        canvas.delete("all")
        w = canvas.winfo_width() or 104
        h = canvas.winfo_height() or 104
        cx, cy = w // 2, h // 2
        r = min(w, h) // 2 - 12
        canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline=self.BORDER, width=12)
        extent = 359.999 * max(0.0, min(1.0, percent / 100.0))
        color = self.COLOR_ACCENT
        if percent >= 90:
            color = self.COLOR_DANGER
        elif percent >= 75:
            color = self.COLOR_WARNING
        canvas.create_arc(
            cx - r, cy - r, cx + r, cy + r, start=90, extent=-extent,
            outline=color, width=12, style="arc")
        canvas.create_text(cx, cy - 5, text=f"{percent:.0f}%", fill="#eaf2ff",
                           font=("Segoe UI", 16, "bold"))
        canvas.create_text(cx, cy + 12, text="已使用", fill=self.SUBTEXT, font=("Segoe UI", 9))

    def _on_smart_clean(self):
        self._smart_clean_pending = True
        self._log("智能清理：开始扫描安全类别…")
        self._on_scan()

    # ======================== 清理视图 ========================

    def _build_clean_view(self):
        v = ctk.CTkFrame(self._view_container, fg_color="transparent")
        self._views["清理"] = v

        action = self._card(v, "扫描与清理")
        action.pack(fill="x", pady=(0, 12))
        row = ctk.CTkFrame(action, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(0, 10))
        self._scan_btn = ctk.CTkButton(
            row, text="🔍 扫描垃圾文件", command=self._on_scan,
            fg_color=self.COLOR_ACCENT, width=160, height=36,
        )
        self._scan_btn.pack(side="left", padx=(0, 8))
        self._clean_btn = ctk.CTkButton(
            row, text="🧹 一键清理", command=self._on_clean_button,
            fg_color=self.COLOR_SUCCESS, width=140, height=36,
        )
        self._clean_btn.pack(side="left", padx=8)
        self._dry_run_var = ctk.BooleanVar(value=self._dry_run_mode)
        self._dry_run_chk = ctk.CTkSwitch(
            row, text="模拟清理（只预览不删除）", variable=self._dry_run_var,
            command=self._on_dry_run_toggle,
        )
        self._dry_run_chk.pack(side="left", padx=16)

        # 双任务进度面板：扫描 / 清理各自独立显示，百分比 + 状态 + 预计剩余时间
        pf = ctk.CTkFrame(action, fg_color="#101830", corner_radius=8)
        pf.pack(fill="x", padx=16, pady=(0, 12))
        pf.grid_columnconfigure(1, weight=1)

        head = ctk.CTkFrame(pf, fg_color="transparent")
        head.grid(row=0, column=0, columnspan=3, sticky="ew", padx=10, pady=(8, 2))
        ctk.CTkLabel(head, text="任务进度", font=ctk.CTkFont(size=12, weight="bold"),
                     text_color=self.TEXT).pack(side="left")
        self._progress_eta = ctk.CTkLabel(
            head, text="就绪", font=ctk.CTkFont(size=10), text_color=self.MUTED)
        self._progress_eta.pack(side="right")

        ctk.CTkLabel(pf, text="扫描", width=34, anchor="w",
                     font=ctk.CTkFont(size=11), text_color=self.SUBTEXT
                     ).grid(row=1, column=0, padx=(10, 4), pady=(6, 0))
        self._scan_progress = ctk.CTkProgressBar(
            pf, height=10, progress_color=self.COLOR_ACCENT, fg_color="#1b2440")
        self._scan_progress.grid(row=1, column=1, sticky="ew", pady=(6, 0))
        self._scan_progress.set(0)
        self._scan_pct = ctk.CTkLabel(
            pf, text="0%", width=42, font=ctk.CTkFont(size=10), text_color=self.MUTED)
        self._scan_pct.grid(row=1, column=2, padx=(6, 10), pady=(6, 0))
        self._scan_status_label = ctk.CTkLabel(
            pf, text="等待扫描", anchor="w", font=ctk.CTkFont(size=10),
            text_color=self.MUTED)
        self._scan_status_label.grid(row=2, column=0, columnspan=3,
                                     sticky="ew", padx=10, pady=(2, 6))

        ctk.CTkLabel(pf, text="清理", width=34, anchor="w",
                     font=ctk.CTkFont(size=11), text_color=self.SUBTEXT
                     ).grid(row=3, column=0, padx=(10, 4), pady=(0, 0))
        self._clean_progress = ctk.CTkProgressBar(
            pf, height=10, progress_color=self.COLOR_SUCCESS, fg_color="#1b2440")
        self._clean_progress.grid(row=3, column=1, sticky="ew")
        self._clean_progress.set(0)
        self._clean_pct = ctk.CTkLabel(
            pf, text="0%", width=42, font=ctk.CTkFont(size=10), text_color=self.MUTED)
        self._clean_pct.grid(row=3, column=2, padx=(6, 10))
        self._clean_status_label = ctk.CTkLabel(
            pf, text="等待清理", anchor="w", font=ctk.CTkFont(size=10),
            text_color=self.MUTED)
        self._clean_status_label.grid(row=4, column=0, columnspan=3,
                                      sticky="ew", padx=10, pady=(2, 8))

        cat = self._card(v, "清理类别（快速 / 深度）")
        cat.pack(fill="both", expand=True, pady=(0, 12))
        seg = ctk.CTkFrame(cat, fg_color="transparent")
        seg.pack(fill="x", padx=16, pady=(0, 6))
        self._clean_segment = ctk.CTkSegmentedButton(
            seg, values=["快速清理", "深度清理"], command=self._on_clean_group_switch)
        self._clean_segment.set("快速清理")
        self._clean_segment.pack(anchor="w")
        self._select_all_var = ctk.BooleanVar(value=True)
        self._select_all_chk = ctk.CTkCheckBox(
            cat, text="全选 / 取消全选", variable=self._select_all_var,
            command=self._on_select_all, font=ctk.CTkFont(size=12, weight="bold"))
        self._select_all_chk.pack(anchor="w", padx=16, pady=(8, 4))
        self._list_frame = ctk.CTkScrollableFrame(cat, fg_color="transparent")
        self._list_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        sumc = self._card(v, "清理摘要 / 日志")
        sumc.pack(fill="x")
        self._summary_label = ctk.CTkLabel(
            sumc, text="扫描后显示可清理内容", font=ctk.CTkFont(size=12), text_color="#a8c4e8")
        self._summary_label.pack(anchor="w", padx=16, pady=(0, 6))
        self._log_box = ctk.CTkTextbox(
            sumc, height=120, fg_color="#0b1120", text_color="#bcd6f5",
            font=ctk.CTkFont(size=11))
        self._log_box.pack(fill="x", padx=16, pady=(0, 14))

    def _on_clean_group_switch(self, value):
        self._current_clean_group = "quick" if value == "快速清理" else "deep"
        self._refresh_category_list()
        if self._current_clean_group == "deep":
            # v3.7.8：切到深度清理即默认勾选所有"可安全恢复"的项：
            # 排除 locked 永久锁定项与 high 高危项（系统还原点/休眠文件/Windows.old），
            # 但包含 advice/caution 的社交传输文件等大项（隔离可恢复）。
            cats = get_default_categories()
            for name, var in self._category_vars.items():
                cfg = cats.get(name, {})
                if cfg.get("social_tier") != "locked" and cfg.get("risk_level") != "high":
                    var.set(True)
            self._select_all_var.set(True)
            self._log("深度清理：已勾选全部可恢复项（含社交大文件），高危系统项与锁定项未勾选，可按需调整")
        self._on_category_toggle()

    def _refresh_category_list(self):
        for widget in list(self._list_frame.winfo_children()):
            if widget is not self._select_all_chk:
                widget.destroy()
        self._category_vars.clear()

        cats = get_default_categories()
        group = getattr(self, "_current_clean_group", "quick")

        any_item = False
        for name, cfg in cats.items():
            if cfg.get("tab", "quick") != group:
                continue
            any_item = True
            enabled_default = cfg.get("default_enabled", True)
            var = ctk.BooleanVar(value=enabled_default)
            self._category_vars[name] = var

            desc = cfg.get("description", "")
            target = cfg.get("clean_target", "files")
            target_str = {"dir": "整目录", "files": "按文件", "shell": "系统API", "command": "系统命令"}.get(target, "")
            if cfg.get("requires_admin"):
                target_str = (target_str + " | ⚠需管理员") if target_str else "⚠需管理员"
            if cfg.get("risk_level") == "high":
                target_str = (target_str + " | 高危") if target_str else "高危"
            tier = cfg.get("social_tier")
            tier_map = {"safe": "①放心清", "advice": "②建议清",
                        "caution": "③看清再清", "locked": "④🔒永久锁定"}
            if tier in tier_map:
                target_str = (target_str + " | " + tier_map[tier]) if target_str else tier_map[tier]

            row = ctk.CTkFrame(self._list_frame, fg_color="transparent")
            row.pack(fill="x", padx=6, pady=2)

            chk = ctk.CTkCheckBox(
                row, text=f"{name}", variable=var, font=ctk.CTkFont(size=12),
                command=self._on_category_toggle,
            )
            chk.pack(side="left", padx=8, pady=4)

            info = ctk.CTkLabel(
                row, text=f"{desc}  [{target_str}]",
                font=ctk.CTkFont(size=10), text_color="#7b97bb",
            )
            info.pack(side="left", padx=8, pady=4)

            ctk.CTkButton(
                row, text="ⓘ 解读", width=64, height=24,
                fg_color="#24345c", hover_color="#2f467c",
                font=ctk.CTkFont(size=10),
                command=lambda n=name, c=cfg: self._explain_category(n, c),
            ).pack(side="right", padx=6, pady=3)

        if not any_item:
            ctk.CTkLabel(
                self._list_frame, text="该分组暂无类别",
                text_color="#7b97bb", font=ctk.CTkFont(size=11),
            ).pack(padx=10, pady=8)

    def _explain_category(self, name: str, cfg: dict):
        """离线解读某条清理规则（不上传任何路径与扫描结果）。"""
        sc = self._scan_results.get(name)
        text = explain_category(
            name, cfg,
            scanned_size=getattr(sc, "total_size", 0) if sc else 0,
            scanned_count=getattr(sc, "file_count", 0) if sc else 0,
        )
        ConfirmDialog(
            self, title="条目解读", message=text,
            confirm_text="知道了", cancel_text="知道了", info_only=True,
            accent="#1E88E5",
        )

    def _on_select_all(self):
        val = self._select_all_var.get()
        for var in self._category_vars.values():
            var.set(val)
        self._on_category_toggle()

    def _on_dry_run_toggle(self):
        self._dry_run_mode = self._dry_run_var.get()
        self._config.dry_run_default = self._dry_run_mode
        self._log(f"模拟清理模式：{'开启' if self._dry_run_mode else '关闭'}")

    @staticmethod
    def _short(text: str, limit: int = 46) -> str:
        text = str(text or "").replace("\n", " ")
        return text if len(text) <= limit else text[:limit - 1] + "…"

    @staticmethod
    def _eta_text(start, ratio: float) -> str:
        if not start or ratio <= 0:
            return "计算中…"
        elapsed = (datetime.datetime.now() - start).total_seconds()
        if ratio >= 1:
            return "已完成"
        remain = max(0, elapsed / ratio - elapsed)
        if remain < 1:
            return "即将完成"
        if remain < 60:
            return f"剩余 {int(remain)} 秒"
        return f"剩余 {int(remain // 60)} 分 {int(remain % 60)} 秒"

    def _sync_progress(self, which: str, ratio: float, status: str, eta: str):
        """同步概览页与清理页的两套进度控件，保证任意页面都能看到进度。"""
        ratio = min(1.0, max(0.0, ratio))
        pct = f"{int(ratio * 100)}%"
        pairs = []
        if which == "scan":
            pairs = [
                (getattr(self, "_scan_progress", None), getattr(self, "_scan_pct", None),
                 getattr(self, "_scan_status_label", None)),
                (getattr(self, "_dash_scan_progress", None), getattr(self, "_dash_scan_pct", None),
                 getattr(self, "_dash_scan_status", None)),
            ]
        else:
            pairs = [
                (getattr(self, "_clean_progress", None), getattr(self, "_clean_pct", None),
                 getattr(self, "_clean_status_label", None)),
                (getattr(self, "_dash_clean_progress", None), getattr(self, "_dash_clean_pct", None),
                 getattr(self, "_dash_clean_status", None)),
            ]
        for bar, pct_label, status_label in pairs:
            if bar is not None:
                bar.set(ratio)
            if pct_label is not None:
                pct_label.configure(text=pct)
            if status_label is not None:
                status_label.configure(text=status)
        for name in ("_progress_eta", "_dash_eta"):
            label = getattr(self, name, None)
            if label is not None:
                label.configure(text=eta)

    def _on_scan(self):
        if self._scan_thread and self._scan_thread.is_alive():
            self._scanner.cancel()
            self._log("已在请求取消扫描...")
            return

        self._scan_start_time = datetime.datetime.now()
        self._scan_btn.configure(text="⏹ 取消扫描")
        dash_btn = getattr(self, "_dash_scan_btn", None)
        if dash_btn is not None:
            dash_btn.configure(text="⏹ 取消扫描")
        self._sync_progress("scan", 0, "准备扫描…", "扫描启动中…")
        self._scanner.set_progress_callback(self._on_scan_progress)
        self._scan_thread = threading.Thread(target=self._scan_worker, daemon=True)
        self._scan_thread.start()

    def _scan_worker(self):
        try:
            self._log("开始扫描垃圾文件...")
            results = self._scanner.scan_all()
            self._scan_results = results

            total_files = sum(r.file_count for r in results.values())
            total_size = sum(r.total_size for r in results.values())
            self.after(0, lambda: self._on_scan_done(total_files, total_size))

            perms = self._scanner.get_permission_errors()
            if perms:
                self.after(0, lambda: self._perm_label.configure(
                    text=f"⚠ {len(perms)} 个目录需管理员权限"))
        except Exception as e:
            self._log(f"扫描异常: {e}")
            self.after(0, lambda e2=e: (
                self._scan_btn.configure(text="🔍 扫描垃圾文件"),
                getattr(self, "_dash_scan_btn", self._scan_btn).configure(text="🔍 快速扫描"),
                self._sync_progress("scan", 0, f"扫描失败：{self._short(e2)}", "扫描失败"),
            ))

    def _on_scan_progress(self, current, total, name):
        total = max(1, total)
        ratio = min(1.0, max(0.0, current / total))
        eta = self._eta_text(self._scan_start_time, ratio)
        status = f"扫描中 {current}/{total}：{self._short(name)}"
        self.after(0, lambda: self._sync_progress("scan", ratio, status, f"扫描 · {eta}"))

    def _on_scan_done(self, total_files, total_size):
        self._scan_btn.configure(text="🔍 扫描垃圾文件")
        dash_btn = getattr(self, "_dash_scan_btn", None)
        if dash_btn is not None:
            dash_btn.configure(text="🔍 快速扫描")
        status = f"扫描完成：{total_files} 项 / {format_size(total_size)}"
        self._sync_progress("scan", 1, status, "扫描已完成")
        self._refresh_category_list()
        total_scan, selected_size, selected_count, _ = self._update_rollup()
        self._summary_label.configure(
            text=f"扫描完成：发现 {total_files} 项 · 本次可清约 {format_size(selected_size)}"
                 f"（已勾选 {selected_count} 类）· 总扫描 {format_size(total_scan)}"
        )
        self._log(f"扫描完成：{total_files} 项，{format_size(total_size)}")
        if self._current_view == "概览":
            self._refresh_dashboard()

        if getattr(self, "_wizard_pending", False):
            self._wizard_pending = False
            self._on_slim_wizard()
        elif self._smart_clean_pending:
            self._smart_clean_pending = False
            self._select_safe_only()
            self._show_view("清理")
            self._on_clean()

    @staticmethod
    def _is_smart_safe(cfg: dict) -> bool:
        """智能清理是否会自动选中该类：非管理员、非高危、非建议/谨慎/锁定。"""
        return (not cfg.get("requires_admin")
                and cfg.get("risk_level") != "high"
                and cfg.get("social_tier") not in ("advice", "caution", "locked"))

    def _select_safe_only(self):
        cats = get_default_categories()
        for name, var in self._category_vars.items():
            var.set(self._is_smart_safe(cats.get(name, {})))
        self._on_category_toggle()

    def _on_clean_button(self):
        if self._clean_thread and self._clean_thread.is_alive():
            self._clean_cancel_requested = True
            self._cleaner.cancel()
            self._log("已在请求取消清理...")
            return
        self._on_clean()

    def _on_clean(self):
        group = getattr(self, "_current_clean_group", "quick")
        selected = {
            name: cat for name, cat in self._scan_results.items()
            if cat.tab == group and self._category_vars.get(name, ctk.BooleanVar()).get()
        }
        if not selected:
            self._log("请先扫描并选择要清理的类别")
            return

        if not self._dry_run_mode:
            total_size = sum(c.total_size for c in selected.values())
            lines = ["即将清理以下类别（删除前请确认）：\n"]
            for name, cat in selected.items():
                lines.append(f"  • {name}：{cat.file_count} 项 / {format_size(cat.total_size)}")
            lines.append(f"\n合计：{len(selected)} 类，约 {format_size(total_size)}")
            if self._config.use_quarantine:
                lines.append("✔ 隔离模式已开启：文件将先移入隔离区（可一键恢复），不会直接永久删除。")
            else:
                lines.append("⚠ 隔离模式已关闭：文件将被永久删除，不可恢复！")
            if not self._confirm("\n".join(lines)):
                self._log("已取消清理")
                return

        self._clean_free_before = get_disk_usage("C:\\")[2]
        self._clean_cancel_requested = False
        self._clean_start_time = datetime.datetime.now()
        self._clean_btn.configure(text="⏹ 取消清理")
        self._sync_progress("clean", 0, "准备清理…", "清理启动中…")
        self._cleaner.set_progress_callback(self._on_clean_progress)
        self._log(f"开始清理 {len(selected)} 个类别（{'模拟' if self._dry_run_mode else '实际'}）...")
        self._clean_thread = threading.Thread(
            target=self._clean_worker, args=(selected,), daemon=True)
        self._clean_thread.start()

    def _on_clean_progress(self, current, total, info):
        total = max(1, total)
        ratio = min(1.0, max(0.0, current / total))
        eta = self._eta_text(self._clean_start_time, ratio)
        status = f"清理中 {current}/{total}：{self._short(info)}"
        self.after(0, lambda: self._sync_progress("clean", ratio, status, f"清理 · {eta}"))

    def _clean_worker(self, selected):
        try:
            result = self._cleaner.clean_categories(
                selected, dry_run=self._dry_run_mode,
                use_quarantine=self._config.use_quarantine,
            )
            perms = self._scanner.get_permission_errors()
            report_path = generate_clean_report(result, self._scan_results, perms)
            free_before = getattr(self, "_clean_free_before", 0)
            free_after = get_disk_usage("C:\\")[2]
            self._last_space = (free_before, free_after, free_after - free_before)
            self.after(0, lambda: self._on_clean_done(result, report_path))
        except Exception as e:
            self._log(f"清理异常: {e}")
            self.after(0, lambda e2=e: (
                self._clean_btn.configure(text="🧹 一键清理"),
                self._sync_progress("clean", 0, f"清理失败：{self._short(e2)}", "清理失败"),
            ))

    def _on_clean_done(self, result: CleanResult, report_path: str):
        self._clean_btn.configure(text="🧹 一键清理")
        done_text = "清理已取消" if self._clean_cancel_requested else (
            f"清理完成：{result.files_deleted + result.files_quarantined} 项处理 / "
            f"跳过 {result.files_skipped} 项")
        self._sync_progress("clean", 1, done_text,
                            "清理已取消" if self._clean_cancel_requested else "清理已完成")
        msg = result.summary().replace("\n", " | ")
        self._summary_label.configure(text=msg)
        self._log(msg)
        space = getattr(self, "_last_space", None)
        if space:
            before, after, gain = space
            self._log("空间变化：清理前可用 %s → 清理后可用 %s（净释放 %s%s）" % (
                format_size(before), format_size(after),
                "+" if gain >= 0 else "", format_size(gain)))
        self._log(f"HTML 报告已生成：{report_path}")
        if result.files_quarantined:
            self._log(f"⚠ {result.files_quarantined} 项已移入隔离区，可在「恢复站」一键恢复")
            try:
                self._refresh_restore_tab()
                self._show_view("恢复站")
            except Exception:
                pass
        self._refresh_disk_info()
        if self._current_view == "概览":
            self._refresh_dashboard()

    # ======================== C盘分析视图 ========================

    def _build_cdisk_view(self):
        v = ctk.CTkFrame(self._view_container, fg_color="transparent")
        self._views["C盘分析"] = v

        ctrl = self._card(v, "空间分析")
        ctrl.pack(fill="x", pady=(0, 12))
        btn_row = ctk.CTkFrame(ctrl, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(0, 10))
        ctk.CTkButton(
            btn_row, text="📊 开始空间分析", command=self._on_analyze,
            fg_color=self.COLOR_ACCENT, width=160, height=36,
        ).pack(side="left", padx=(0, 8))
        ctk.CTkLabel(
            btn_row, text="分析 C 盘目录占用 / 大文件 / 重复文件 / 空文件夹",
            font=ctk.CTkFont(size=11), text_color=self.SUBTEXT,
        ).pack(side="left", padx=12)

        self._analyze_progress = ctk.CTkProgressBar(ctrl, height=9)
        self._analyze_progress.pack(fill="x", padx=16, pady=(0, 12))
        self._analyze_progress.set(0)

        # v3.5：目录占用矩形树图（点击矩形可下钻，直观看到是谁在吃掉空间）
        map_card = self._card(v, "目录占用分布（点击矩形下钻）")
        map_card.pack(fill="x", pady=(0, 12))
        map_bar = ctk.CTkFrame(map_card, fg_color="transparent")
        map_bar.pack(fill="x", padx=16, pady=(6, 2))
        self._treemap_back_btn = ctk.CTkButton(
            map_bar, text="← 返回上级", width=96, height=28,
            fg_color="#24345c", hover_color="#2f467c",
            command=self._treemap_back, state="disabled",
        )
        self._treemap_back_btn.pack(side="left", padx=(0, 10))
        ctk.CTkLabel(
            map_bar,
            text="矩形面积 = 占用空间；颜色仅用于区分目录，点击可查看下级",
            font=ctk.CTkFont(size=10), text_color=self.SUBTEXT,
        ).pack(side="left")
        self._treemap_canvas = tk.Canvas(
            map_card, height=210, bg="#0b1120", highlightthickness=0)
        self._treemap_canvas.pack(fill="x", padx=16, pady=(4, 12))
        self._treemap_canvas.bind("<Configure>", self._draw_treemap)
        self._treemap_canvas.bind("<Button-1>", self._on_treemap_click)

        # v3.5：空间快照对比（找出两次扫描之间增长最快的目录/文件）
        snap = self._card(v, "空间变化（快照对比，只读）")
        snap.pack(fill="x", pady=(0, 12))
        snap_row = ctk.CTkFrame(snap, fg_color="transparent")
        snap_row.pack(fill="x", padx=16, pady=(8, 4))
        ctk.CTkLabel(snap_row, text="旧快照", font=ctk.CTkFont(size=11)).pack(side="left", padx=(0, 4))
        self._snap_old_combo = ctk.CTkComboBox(snap_row, values=[], width=210)
        self._snap_old_combo.pack(side="left", padx=4)
        ctk.CTkLabel(snap_row, text="新快照", font=ctk.CTkFont(size=11)).pack(side="left", padx=(12, 4))
        self._snap_new_combo = ctk.CTkComboBox(snap_row, values=[], width=210)
        self._snap_new_combo.pack(side="left", padx=4)
        ctk.CTkButton(
            snap_row, text="对比变化", width=90, height=28,
            fg_color=self.COLOR_ACCENT, command=self._on_compare_snapshots,
        ).pack(side="left", padx=12)
        ctk.CTkButton(
            snap_row, text="刷新列表", width=80, height=28,
            fg_color="#24345c", hover_color="#2f467c",
            command=self._refresh_snapshot_choices,
        ).pack(side="left")
        self._snapshot_result = ctk.CTkScrollableFrame(
            snap, fg_color="transparent", height=110)
        self._snapshot_result.pack(fill="x", padx=12, pady=(0, 10))
        ctk.CTkLabel(
            self._snapshot_result, text="每次空间分析会自动保存一份快照，选择两份即可对比。",
            font=ctk.CTkFont(size=10), text_color="#7b97bb",
        ).pack(anchor="w", padx=8, pady=6)
        self._refresh_snapshot_choices()

        res = self._card(v, "分析结果")
        res.pack(fill="both", expand=True)
        self._analyze_frame = ctk.CTkScrollableFrame(res, fg_color="transparent")
        self._analyze_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        ctk.CTkLabel(
            self._analyze_frame,
            text="点击「开始空间分析」查看 C 盘空间占用、大文件、重复文件",
            text_color="#7b97bb", font=ctk.CTkFont(size=11),
        ).pack(padx=10, pady=20)

    def _on_analyze(self):
        if self._analyze_thread and self._analyze_thread.is_alive():
            self._log("空间分析正在进行中...")
            return
        self._analyze_progress.set(0)
        for w in list(self._analyze_frame.winfo_children()):
            w.destroy()
        self._treemap_items, self._treemap_stack = [], []
        self._treemap_back_btn.configure(state="disabled")
        self._draw_treemap()
        self._analyze_thread = threading.Thread(target=self._analyze_worker, daemon=True)
        self._analyze_thread.start()

    def _analyze_worker(self):
        try:
            self._log("开始空间分析（可能需要几分钟）...")
            analyzer = SpaceAnalyzer("C:\\")
            analyzer.set_progress_callback(self._on_analyze_progress)
            analysis = analyzer.run_full_analysis(large_file_threshold_mb=1024)
            # 自动保存一份快照，供「空间变化」对比；快照写入失败不影响分析本身
            try:
                path = save_snapshot(build_snapshot("C:\\", analysis, label="GUI 空间分析"))
                self.after(0, lambda p=path: self._log(
                    "空间快照已保存：" + os.path.basename(p)))
            except Exception as snap_err:
                self.after(0, lambda e2=snap_err: self._log(f"快照保存失败（不影响分析）: {e2}"))
            self.after(0, lambda: (self._show_analysis(analysis),
                                   self._refresh_snapshot_choices()))
        except Exception as e:
            self._log(f"空间分析异常: {e}")

    def _on_analyze_progress(self, stage, percent, detail):
        self.after(0, lambda: self._analyze_progress.set(min(percent, 100) / 100.0))

    def _show_analysis(self, analysis: SpaceAnalysis):
        frame = self._analyze_frame
        for w in list(frame.winfo_children()):
            w.destroy()
        self._analyze_large_rows.clear()

        self._treemap_items = [
            (d.name or os.path.basename(d.path), d.size_bytes, d.path)
            for d in analysis.dir_tree
        ]
        self._treemap_stack = []
        self._treemap_back_btn.configure(state="disabled")
        self._draw_treemap()

        ctk.CTkLabel(
            frame, text=f"📦 大文件（>1GB，共 {len(analysis.large_files)} 个）",
            font=ctk.CTkFont(size=13, weight="bold"), text_color="#9fd8ff").pack(anchor="w", padx=10, pady=(8, 4))
        for lf in analysis.large_files[:30]:
            row = ctk.CTkFrame(frame, fg_color="transparent")
            row.pack(fill="x", padx=10, pady=1)
            label = ctk.CTkLabel(
                row, text=f"{lf.size_str}  {lf.path}",
                font=ctk.CTkFont(size=10), text_color="#bcd6f5")
            label.pack(side="left", padx=4)
            system_file = self._is_system_or_protected(lf.path)
            btn = ctk.CTkButton(
                row, text="迁移" if not system_file else "系统文件",
                width=60, height=26,
                state="normal" if not system_file else "disabled",
                fg_color=self.COLOR_ACCENT if not system_file else "#444",
                command=lambda p=lf.path: self._migrate_file(p),
            )
            btn.pack(side="right", padx=4)
            self._analyze_large_rows[lf.path] = (row, btn, label)

        ctk.CTkLabel(
            frame, text=f"👯 重复文件（{len(analysis.duplicate_groups)} 组，可节省 {format_size(analysis.wasted_total)}）",
            font=ctk.CTkFont(size=13, weight="bold"), text_color="#9fd8ff").pack(anchor="w", padx=10, pady=(10, 4))
        for grp in analysis.duplicate_groups[:15]:
            txt = f"{grp.file_size_str} ×{len(grp.files)} → {grp.files[0]}"
            ctk.CTkLabel(frame, text=txt, font=ctk.CTkFont(size=10),
                         text_color="#bcd6f5", wraplength=760).pack(anchor="w", padx=14, pady=1)

        ctk.CTkLabel(
            frame, text=f"📁 空文件夹（只读发现 {len(analysis.empty_dirs)} 个，未删除）",
            font=ctk.CTkFont(size=13, weight="bold"), text_color="#9fd8ff").pack(anchor="w", padx=10, pady=(10, 4))
        if not analysis.empty_dirs:
            ctk.CTkLabel(frame, text="未发现空文件夹", text_color="#7b97bb",
                         font=ctk.CTkFont(size=10)).pack(anchor="w", padx=14)

        self._log("空间分析完成（只读扫描，未删除任何文件）")
        self._analyze_progress.set(1)

    # ======================== v3.5：矩形树图 / 快照对比 ========================

    def _draw_treemap(self, _event=None):
        """把当前目录列表画成 squarified treemap。"""
        canvas = getattr(self, "_treemap_canvas", None)
        if canvas is None or not canvas.winfo_exists():
            return
        canvas.delete("all")
        w, h = max(canvas.winfo_width(), 20), max(canvas.winfo_height(), 20)
        items = getattr(self, "_treemap_items", []) or []
        if not items:
            canvas.create_text(
                w // 2, h // 2,
                text="点击「开始空间分析」后显示目录占用矩形图",
                fill="#7b97bb", font=("Segoe UI", 10))
            self._treemap_rects = []
            return

        palette = ["#1E88E5", "#00897B", "#7E57C2", "#EF6C00", "#C2185B",
                   "#5E35B1", "#2E7D32", "#0277BD", "#AD1457", "#6D4C41",
                   "#4527A0", "#00695C"]
        rects = squarify([(label, size) for label, size, _ in items], 0, 0, w, h)
        drawn = []
        for i, r in enumerate(rects):
            x1, y1 = int(r["x"]), int(r["y"])
            x2 = int(r["x"] + r["w"])
            y2 = int(r["y"] + r["h"])
            if x2 - x1 < 2 or y2 - y1 < 2:
                continue
            src = r.get("index", i)
            path = items[src][2] if src < len(items) else ""
            canvas.create_rectangle(
                x1, y1, x2, y2,
                fill=palette[src % len(palette)], outline="#0b1120", width=2)
            if x2 - x1 > 72 and y2 - y1 > 34:
                label = items[src][0]
                txt = f"{label}\n{format_size(items[src][1])}"
                canvas.create_text(
                    (x1 + x2) // 2, (y1 + y2) // 2, text=txt,
                    fill="#ffffff", font=("Segoe UI", 9, "bold"),
                    justify="center")
            drawn.append((x1, y1, x2, y2, path, items[src][0]))
        self._treemap_rects = drawn

    def _on_treemap_click(self, event):
        """点击矩形：下钻到该目录的子目录占用。"""
        hit = None
        for x1, y1, x2, y2, path, label in self._treemap_rects:
            if x1 <= event.x <= x2 and y1 <= event.y <= y2:
                hit = (path, label)
                break
        if not hit or not hit[0] or not os.path.isdir(hit[0]):
            return
        self._treemap_stack.append(list(self._treemap_items))
        self._treemap_back_btn.configure(state="normal")
        self._log(f"下钻目录：{hit[0]}")
        threading.Thread(
            target=self._treemap_drill_worker, args=(hit[0],), daemon=True).start()

    def _treemap_drill_worker(self, path: str):
        try:
            sub = SpaceAnalyzer(path).analyze_directory(path, max_depth=2)
            items = [(d.name or os.path.basename(d.path), d.size_bytes, d.path)
                     for d in sub[:40]]
            self.after(0, lambda: self._set_treemap_items(items, path))
        except Exception as e:
            self.after(0, lambda: self._log(f"目录下钻失败: {e}"))

    def _set_treemap_items(self, items: list, path: str = ""):
        self._treemap_items = items
        if not items:
            self._log(f"{path or '该目录'}下未发现可展示的子目录")
        self._draw_treemap()

    def _treemap_back(self):
        if not self._treemap_stack:
            return
        self._treemap_items = self._treemap_stack.pop()
        self._treemap_back_btn.configure(
            state="normal" if self._treemap_stack else "disabled")
        self._draw_treemap()

    def _refresh_snapshot_choices(self):
        """刷新快照下拉列表（最新在前）。"""
        try:
            paths = list_snapshots("C:")[:20]
        except Exception as e:
            self._log(f"读取快照列表失败: {e}")
            return
        self._snapshot_paths = paths
        names = [os.path.basename(p) for p in paths]
        self._snap_old_combo.configure(values=names or [""])
        self._snap_new_combo.configure(values=names or [""])
        if names:
            self._snap_old_combo.set(names[1] if len(names) > 1 else names[0])
            self._snap_new_combo.set(names[0])

    def _on_compare_snapshots(self):
        """对比两份快照，列出增长/缩小最多的目录与大文件。"""
        frame = self._snapshot_result
        for w in list(frame.winfo_children()):
            w.destroy()
        paths = self._snapshot_paths
        if len(paths) < 2:
            ctk.CTkLabel(frame, text="至少需要两份快照，请先运行两次空间分析。",
                         font=ctk.CTkFont(size=10), text_color="#7b97bb").pack(
                anchor="w", padx=8, pady=6)
            return
        name_to_path = {os.path.basename(p): p for p in paths}
        old_name = self._snap_old_combo.get()
        new_name = self._snap_new_combo.get()
        try:
            old = load_snapshot(name_to_path[old_name])
            new = load_snapshot(name_to_path[new_name])
            diff = compare_snapshots(old, new, top_n=12)
        except Exception as e:
            ctk.CTkLabel(frame, text=f"对比失败：{e}", text_color="#e53935",
                         font=ctk.CTkFont(size=10)).pack(anchor="w", padx=8, pady=6)
            return

        delta = diff["total_delta"]
        color = "#ff6b6b" if delta > 0 else ("#69c47a" if delta < 0 else "#9fd8ff")
        sign = "+" if delta > 0 else ""
        ctk.CTkLabel(
            frame,
            text=f"{diff['old_time']} → {diff['new_time']}　总变化：{sign}{format_size(delta)}",
            font=ctk.CTkFont(size=11, weight="bold"), text_color=color,
        ).pack(anchor="w", padx=8, pady=(6, 2))

        for title, rows, key_color in (
            ("↑ 增长最快的目录", diff["grown"], "#ff8a80"),
            ("↓ 释放最多的目录", diff["shrunk"], "#7fd8a0"),
        ):
            ctk.CTkLabel(frame, text=title, font=ctk.CTkFont(size=10, weight="bold"),
                         text_color="#9fd8ff").pack(anchor="w", padx=8, pady=(4, 0))
            if not rows:
                ctk.CTkLabel(frame, text="  （无明显变化）", font=ctk.CTkFont(size=10),
                             text_color="#7b97bb").pack(anchor="w", padx=12)
            for c in rows[:8]:
                sign = "+" if c["delta"] > 0 else ""
                ctk.CTkLabel(
                    frame,
                    text=f"  {sign}{format_size(c['delta'])}　{c['name']}　{c['path']}",
                    font=ctk.CTkFont(size=10), text_color=key_color,
                    wraplength=880, anchor="w",
                ).pack(anchor="w", padx=12, pady=1)
        self._log("空间快照对比完成（只读）")

    # ======================== 系统盘点视图（只读） ========================

    def _build_inventory_view(self):
        """v3.6：只读系统盘点，展示启动项/程序/服务/驱动/路径/安装包/磁盘。"""
        v = ctk.CTkFrame(self._view_container, fg_color="transparent")
        self._views["系统盘点"] = v
        self._inventory_report = None
        self._inv_texts: Dict[str, ctk.CTkTextbox] = {}

        head = self._card(v, "系统盘点 · 只读")
        head.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            head,
            text="借鉴 C盘清理精灵的启动项 / 程序搬家 / 驱动 / 页面文件能力，但只做清单与导出："
                 "不会禁用启动项、不会停止服务、不会删除任何文件。",
            font=ctk.CTkFont(size=11), text_color="#9fd8ff", wraplength=860, justify="left",
        ).pack(anchor="w", padx=16, pady=(2, 8))
        bar = ctk.CTkFrame(head, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=(0, 6))
        ctk.CTkButton(
            bar, text="🔄 开始盘点", command=self._on_inventory_scan,
            fg_color=self.COLOR_ACCENT, width=130, height=34,
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            bar, text="💾 导出 JSON", command=lambda: self._export_inventory("json"),
            fg_color=self.COLOR_BG_FRAME, width=120, height=34,
        ).pack(side="left", padx=4)
        ctk.CTkButton(
            bar, text="📄 导出 Markdown", command=lambda: self._export_inventory("md"),
            fg_color=self.COLOR_BG_FRAME, width=140, height=34,
        ).pack(side="left", padx=4)
        ctk.CTkButton(
            bar, text="📂 打开选中位置", command=self._open_inventory_selected,
            fg_color="#3f51b5", width=130, height=34,
        ).pack(side="left", padx=4)
        self._inv_status = ctk.CTkLabel(
            bar, text="尚未盘点", font=ctk.CTkFont(size=11), text_color=self.SUBTEXT)
        self._inv_status.pack(side="left", padx=12)
        self._inv_progress = ctk.CTkProgressBar(head, height=8)
        self._inv_progress.pack(fill="x", padx=16, pady=(0, 10))
        self._inv_progress.set(0)

        tabs = ctk.CTkTabview(v, fg_color=self.COLOR_BG_CARD, corner_radius=12)
        tabs.pack(fill="both", expand=True)
        self._inv_tabview = tabs
        for name in ("概览", "启动项", "已安装程序", "自动服务", "内核驱动",
                     "路径与页面文件", "安装包与残留", "磁盘"):
            pane = tabs.add(name)
            box = ctk.CTkTextbox(
                pane, font=ctk.CTkFont(family="Consolas", size=11),
                fg_color=self.COLOR_BG_DARK, text_color="#dbe7f5",
                activate_scrollbars=True, wrap="none")
            box.pack(fill="both", expand=True, padx=8, pady=8)
            box.configure(state="disabled")
            self._inv_texts[name] = box
        self._inv_render(None)

    def _inv_text_for(self, tab: str, r) -> str:
        if r is None:
            return "尚未执行盘点。点击上方「开始盘点」读取本机只读清单。\n"
        if tab == "概览":
            s = r.get("summary", {})
            lines = ["系统盘点（只读）  生成时间: %s" % r.get("generated_at", ""), "",
                     "已安装程序       %d" % s.get("programs", 0),
                     "启动项           %d" % s.get("startup", 0),
                     "计划任务         %d" % s.get("tasks", 0),
                     "自动启动服务     %d" % s.get("services", 0),
                     "驱动项           %d" % s.get("drivers", 0),
                     "C 盘用户目录     %d" % s.get("shell_folders_on_c", 0),
                     "C 盘页面文件     %d" % s.get("paging_on_c", 0),
                     "大安装包(>20MB)  %d" % s.get("large_installers", 0),
                     "卸载残留         %d" % s.get("uninstall_residuals", 0), "",
                     "说明：以上项目仅列出，不会自动禁用/卸载/迁移。"]
            for w in r.get("warnings", []):
                lines.append("! " + w)
            return "\n".join(lines)
        if tab == "启动项":
            rows = r.get("startup", [])
            lines = ["%-32s %-18s %-24s %s" % ("名称", "类型", "位置", "命令")]
            lines.append("-" * 120)
            for x in rows:
                lines.append("%-32s %-18s %-24s %s" % (
                    x["name"][:31], x.get("kind", ""), x.get("location", "")[:23],
                    x.get("command", "")[:60]))
            lines += ["", "提示：注册表启动项禁用需先导出 .reg 备份，请在「管理」页操作。"]
            return "\n".join(lines)
        if tab == "已安装程序":
            rows = r.get("programs", [])
            lines = ["%-46s %-10s %-12s %s" % ("名称", "大小MB", "版本", "安装目录")]
            lines.append("-" * 130)
            for x in rows:
                lines.append("%-46s %-10s %-12s %s" % (
                    x["name"][:45], x.get("estimated_size_mb", ""),
                    x.get("version", "")[:11], x.get("location", "")[:58]))
            return "\n".join(lines)
        if tab == "自动服务":
            rows = r.get("services", [])
            lines = ["%-36s %-38s %-6s %s" % ("服务名", "显示名", "启动", "映像路径")]
            lines.append("-" * 130)
            for x in rows:
                lines.append("%-36s %-38s %-6s %s" % (
                    x["name"][:35], x["display_name"][:37], x["start"],
                    x.get("image_path", "")[:52]))
            lines += ["", "警告：关键系统服务请勿手动禁用；本工具不会修改服务状态。"]
            return "\n".join(lines)
        if tab == "内核驱动":
            rows = r.get("drivers", [])
            lines = ["%-44s %-10s %-14s %s" % ("名称/驱动包", "大小MB", "来源", "路径")]
            lines.append("-" * 130)
            for x in rows[:300]:
                lines.append("%-44s %-10s %-14s %s" % (
                    x["name"][:43], x.get("size_mb", ""), x.get("source", ""),
                    x.get("image_path", x.get("path", ""))[:52]))
            return "\n".join(lines)
        if tab == "路径与页面文件":
            paths = r.get("paths", {})
            lines = ["页面文件："]
            for p in paths.get("paging_files", []):
                lines.append("  %s  初始=%s 最大=%s  在C盘=%s" % (
                    p["path"], p.get("initial_mb", ""), p.get("max_mb", ""),
                    "是" if p.get("on_c") else "否"))
            lines += ["", "用户目录（%d 项，其中 C 盘 %d 项）：" % (
                len(paths.get("shell_folders", [])),
                len(paths.get("shell_folders_on_c", [])))]
            for p in paths.get("shell_folders", []):
                lines.append("  %-26s %-7s %s" % (
                    p["name"][:25], "C盘" if p.get("on_c") else "其他", p["path"]))
            lines += ["", "提示：页面文件/用户目录迁移需重启且须显式确认，本工具只报告位置。"]
            return "\n".join(lines)
        if tab == "安装包与残留":
            ins = r.get("installers", {})
            lines = ["大安装包（>20MB，只读报告）："]
            for x in ins.get("large_installers", []):
                lines.append("  %10.1f MB  %s" % (x["size_mb"], x["path"]))
            lines += ["", "卸载残留（注册表项还在、安装目录已消失）："]
            for x in ins.get("uninstall_residuals", []):
                lines.append("  %-42s %s" % (x["name"][:41], x["location"]))
            return "\n".join(lines)
        if tab == "磁盘":
            lines = ["%-6s %-10s %12s %12s %9s  %s" % (
                "盘符", "类型", "总容量GB", "可用GB", "可用率%", "提示")]
            lines.append("-" * 100)
            for x in r.get("drives", []):
                lines.append("%-6s %-10s %12s %12s %9s  %s" % (
                    x["drive"], x["type"], x["total_gb"], x["free_gb"],
                    x["free_percent"], x.get("note", "")))
            return "\n".join(lines)
        return ""

    def _inv_render(self, report):
        for tab, box in getattr(self, "_inv_texts", {}).items():
            try:
                box.configure(state="normal")
                box.delete("1.0", "end")
                box.insert("1.0", self._inv_text_for(tab, report))
                box.configure(state="disabled")
            except Exception as e:
                logger.debug("渲染盘点页失败 %s: %s", tab, e)

    def _on_inventory_scan(self):
        """后台执行只读盘点，UI 实时更新进度。"""
        if getattr(self, "_inventory_running", False):
            return
        self._inventory_running = True
        self._inv_status.configure(text="正在盘点…")
        self._inv_progress.set(0)

        def worker():
            def progress(name, pct):
                self.after(0, lambda: (
                    self._inv_progress.set(pct / 100.0),
                    self._inv_status.configure(text="读取 %s (%d%%)" % (name, pct))))
            try:
                report = collect_inventory(progress=progress)
            except Exception as e:
                self.after(0, lambda: self._inv_status.configure(text="盘点失败: %s" % e))
                return
            self.after(0, lambda: self._inv_finished(report))

        threading.Thread(target=worker, daemon=True).start()

    def _inv_finished(self, report):
        self._inventory_running = False
        self._inventory_report = report
        self._inv_progress.set(1)
        s = report.get("summary", {})
        self._inv_status.configure(
            text="完成：程序 %d / 启动项 %d / 服务 %d / 驱动 %d" % (
                s.get("programs", 0), s.get("startup", 0),
                s.get("services", 0), s.get("drivers", 0)))
        self._inv_render(report)
        self._log("系统盘点完成（只读，未修改任何设置）")

    def _export_inventory(self, kind: str):
        report = getattr(self, "_inventory_report", None)
        if report is None:
            self._inv_status.configure(text="请先执行盘点")
            return
        if kind == "json":
            path = filedialog.asksaveasfilename(
                title="导出盘点 JSON", defaultextension=".json",
                filetypes=[("JSON", "*.json")], initialfile="ccleaner_inventory.json")
            if not path:
                return
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(report, fh, ensure_ascii=False, indent=2)
        else:
            path = filedialog.asksaveasfilename(
                title="导出盘点报告", defaultextension=".md",
                filetypes=[("Markdown", "*.md")], initialfile="ccleaner_inventory.md")
            if not path:
                return
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(format_inventory_md(report))
        self._inv_status.configure(text="已导出: " + path)

    def _open_inventory_selected(self):
        """从当前选中行里提取路径并打开其所在目录（只读）。"""
        try:
            tab = self._inv_tabview.get()
            box = self._inv_texts.get(tab)
            if box is None:
                return
            idx = box.index("insert")
            line = box.get(f"{idx} linestart", f"{idx} lineend")
            m = re.search(r"[A-Za-z]:\\[^\s|]+", line)
            if not m:
                self._inv_status.configure(text="当前行未找到路径，请把光标移到含路径的行")
                return
            path = m.group().rstrip(".,;:")
            target = os.path.dirname(path) if os.path.isfile(path) else path
            if os.path.isdir(target):
                os.startfile(target)
            else:
                self._inv_status.configure(text="路径不存在: " + target)
        except Exception as e:
            self._inv_status.configure(text="打开失败: %s" % e)

    # ======================== 文件迁移视图 ========================

    def _build_migrate_view(self):
        v = ctk.CTkFrame(self._view_container, fg_color="transparent")
        self._views["文件迁移"] = v

        ctrl = self._card(v, "迁移设置")
        ctrl.pack(fill="x", pady=(0, 12))
        row1 = ctk.CTkFrame(ctrl, fg_color="transparent")
        row1.pack(fill="x", padx=16, pady=(0, 8))
        self._migrate_drive_var = ctk.StringVar(value="D:\\")
        ctk.CTkLabel(row1, text="目标盘符：", font=ctk.CTkFont(size=12)).pack(side="left", padx=(0, 4))
        ctk.CTkEntry(row1, textvariable=self._migrate_drive_var, width=90, height=32).pack(side="left", padx=4)
        ctk.CTkButton(
            row1, text="📂 选择文件", command=self._choose_migrate_file,
            fg_color=self.COLOR_BG_FRAME, width=120, height=32,
        ).pack(side="left", padx=12)
        self._migrate_selected_label = ctk.CTkLabel(
            row1, text="未选择文件", font=ctk.CTkFont(size=11), text_color=self.SUBTEXT)
        self._migrate_selected_label.pack(side="left", padx=8)

        row2 = ctk.CTkFrame(ctrl, fg_color="transparent")
        row2.pack(fill="x", padx=16, pady=(0, 10))
        ctk.CTkButton(
            row2, text="🚀 开始迁移", command=self._migrate_selected,
            fg_color=self.COLOR_ACCENT, width=140, height=34,
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            row2, text="🔗 软件数据迁移", command=self._choose_app_dir,
            fg_color="#3f51b5", width=150, height=34,
        ).pack(side="left", padx=8)
        ctk.CTkButton(
            row2, text="📋 从盘点选择", command=self._choose_from_inventory,
            fg_color="#00695c", width=130, height=34,
        ).pack(side="left", padx=8)
        self._migrate_status = ctk.CTkLabel(
            row2, text="", font=ctk.CTkFont(size=11), text_color="#9be7a0")
        self._migrate_status.pack(side="left", padx=8)

        listc = self._card(v, "迁移记录")
        listc.pack(fill="both", expand=True)
        self._migrate_list_frame = ctk.CTkScrollableFrame(listc, fg_color="transparent")
        self._migrate_list_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        ctk.CTkLabel(
            self._migrate_list_frame,
            text="选择大文件后点击「开始迁移」，文件将移动到目标盘（迁移非删除，可安全释放 C 盘空间）",
            text_color="#7b97bb", font=ctk.CTkFont(size=11),
        ).pack(padx=10, pady=20)

    def _choose_migrate_file(self):
        path = filedialog.askopenfilename(title="选择要迁移的文件")
        if not path:
            return
        self._migrate_selected_path = path
        self._migrate_selected_label.configure(
            text=os.path.basename(path), text_color="#e6f0ff")
        self._log(f"已选择迁移文件：{path}")

    def _migrate_selected(self):
        if not self._migrate_selected_path:
            self._set_migrate_status("请先点击「选择文件」选取要迁移的文件", error=True)
            return
        self._migrate_file(self._migrate_selected_path)

    def _migrate_file(self, path: str):
        dest = self._migrate_drive_var.get().strip()
        if not dest:
            self._set_migrate_status("请先填写目标盘符（如 D:\\）", error=True)
            return
        if self._is_system_or_protected(path):
            self._set_migrate_status(
                f"⚠ 该文件受系统保护，禁止迁移：{os.path.basename(path)}", error=True)
            return
        self._set_migrate_status(
            f"迁移中：{os.path.basename(path)} → {dest} …", error=False)
        threading.Thread(target=lambda: self._do_migrate(path, dest), daemon=True).start()

    def _do_migrate(self, path, dest):
        try:
            ok, new_path, msg = move_file_to_drive(path, dest)
        except Exception as e:
            ok, new_path, msg = False, None, f"迁移异常：{e}"

        if ok:
            self.after(0, lambda: self._set_migrate_status(
                f"✓ {msg}：{os.path.basename(path)} → {new_path}", error=False))
            self._log(f"迁移成功：{path} → {new_path}")
            self.after(0, lambda: self._add_migrate_row(path, new_path))
            self.after(300, lambda: self._mark_migrated(path, new_path))
        else:
            self.after(0, lambda: self._set_migrate_status(
                f"迁移失败：{msg}", error=True))
            self._log(f"迁移失败：{path}（{msg}）")

    def _choose_from_inventory(self):
        """v3.6：从只读盘点结果里挑选 C 盘用户目录，复用 junction 无损迁移。

        只列出存在、位于 C 盘且不在系统保护名单内的目录；不会自动执行迁移，
        仍需用户点「开始迁移」并走既有确认流程。
        """
        report = getattr(self, "_inventory_report", None)
        if report is None:
            self._set_migrate_status("请先到「系统盘点」执行盘点，再从结果中选择目录", error=True)
            self._show_view("系统盘点")
            return
        candidates = []
        for p in report.get("programs", []):
            loc = p.get("location", "")
            if (loc.lower().startswith("c:\\") and os.path.isdir(loc)
                    and not self._is_system_or_protected(loc)):
                candidates.append((p.get("name", ""), loc, "程序目录"))
        for f in report.get("paths", {}).get("shell_folders_on_c", []):
            loc = f.get("path", "")
            if (loc.lower().startswith("c:\\") and os.path.isdir(loc)
                    and not self._is_system_or_protected(loc)):
                candidates.append((f.get("name", ""), loc, "用户目录"))
        if not candidates:
            self._set_migrate_status("盘点结果里没有可安全迁移的 C 盘目录", error=True)
            return

        dlg = ctk.CTkToplevel(self)
        dlg.title("从盘点结果选择迁移目录（只读清单）")
        dlg.geometry("780x540")
        dlg.transient(self)
        dlg.lift()
        ctk.CTkLabel(
            dlg, text="仅列出位于 C 盘、且不在系统保护名单内的目录。选择后仍需确认才会迁移。",
            font=ctk.CTkFont(size=11), text_color="#9fd8ff",
        ).pack(anchor="w", padx=16, pady=(14, 6))
        frame = ctk.CTkScrollableFrame(dlg, fg_color=self.COLOR_BG_CARD)
        frame.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        for name, loc, kind in candidates[:150]:
            row = ctk.CTkFrame(frame, fg_color=self.COLOR_BG_FRAME, corner_radius=8)
            row.pack(fill="x", padx=6, pady=3)
            ctk.CTkLabel(
                row, text=f"{name}  [{kind}]\n{loc}", font=ctk.CTkFont(size=11),
                text_color="#dbe7f5", justify="left", wraplength=600,
            ).pack(side="left", padx=10, pady=6)
            ctk.CTkButton(
                row, text="选择", width=64, height=28,
                fg_color=self.COLOR_ACCENT,
                command=lambda p=loc, w=dlg: self._pick_inventory_path(w, p),
            ).pack(side="right", padx=10, pady=6)

    def _pick_inventory_path(self, dialog, path: str):
        self._migrate_selected_path = path
        self._migrate_selected_label.configure(
            text=os.path.basename(path) or path, text_color="#e6f0ff")
        self._set_migrate_status("已从盘点选择：" + path)
        self._log(f"从盘点选择迁移目录：{path}")
        dialog.destroy()

    def _choose_app_dir(self):
        """软件数据整目录迁移：移动到其他盘 + 目录联接回填，软件无感知。"""
        src = filedialog.askdirectory(title="选择要迁移的软件数据目录（如微信/QQ 文件目录）")
        if not src:
            return
        dest = self._migrate_drive_var.get().strip() or "D:\\"
        dlg = ConfirmDialog(
            self, "软件数据迁移",
            f"源目录：{src}\n目标盘：{dest}\n\n"
            "将把整个目录移动到目标盘，并在原路径建立目录联接（mklink /J）回填，\n"
            "软件仍按原路径读写、无需重新配置。\n\n"
            "• 目标盘空间需大于源目录 1.2 倍；\n"
            "• 建立链接通常需要管理员权限；\n"
            "• 任一步失败会自动回滚，不会留下半迁移状态；\n"
            "• 全程为移动语义，不永久删除文件。",
            confirm_text="开始迁移", cancel_text="取消")
        if not dlg.result:
            return
        self._set_migrate_status(f"软件数据迁移中：{os.path.basename(src)} → {dest} …", error=False)
        threading.Thread(target=lambda: self._do_app_migrate(src, dest), daemon=True).start()

    def _do_app_migrate(self, src, dest):
        try:
            ok, new_path, msg = move_dir_to_drive_with_junction(src, dest)
        except Exception as e:
            ok, new_path, msg = False, None, f"迁移异常：{e}"
        if ok:
            self.after(0, lambda: self._set_migrate_status(
                f"✓ {msg}：{new_path}", error=False))
            self._log(f"软件数据迁移成功：{src} → {new_path}")
        else:
            self.after(0, lambda: self._set_migrate_status(f"迁移失败：{msg}", error=True))
            self._log(f"软件数据迁移失败：{src}（{msg}）")

    def _set_migrate_status(self, text: str, error: bool = False):
        try:
            color = "#ff9a9a" if error else "#9be7a0"
            self._migrate_status.configure(text=text, text_color=color)
        except Exception:
            pass

    def _add_migrate_row(self, path: str, new_path: str):
        """在迁移记录列表中追加一行（避免重复）。"""
        if path in self._migrate_rows:
            return
        row = ctk.CTkFrame(self._migrate_list_frame, fg_color=self.COLOR_BG_FRAME, corner_radius=8)
        row.pack(fill="x", padx=8, pady=3)
        label = ctk.CTkLabel(
            row, text=f"✓ 已迁移 → {new_path}", font=ctk.CTkFont(size=10),
            text_color="#9be7a0", wraplength=720, justify="left")
        label.pack(side="left", padx=10, pady=6)
        btn = ctk.CTkButton(row, text="已迁移", width=70, height=26,
                            state="disabled", fg_color="#2e7d32")
        btn.pack(side="right", padx=8, pady=6)
        self._migrate_rows[path] = (row, btn, label)

    def _mark_migrated(self, path: str, new_path: str):
        """迁移成功后同步更新 C盘分析 页对应大文件行（若存在）。"""
        ref = self._analyze_large_rows.get(path)
        if not ref:
            return
        row, btn, label = ref
        try:
            label.configure(text=f"✓ 已迁移 → {new_path}", text_color="#9be7a0")
            btn.configure(state="disabled", text="已迁移", fg_color="#2e7d32")
        except Exception:
            pass

    def _is_system_or_protected(self, path: str) -> bool:
        norm = os.path.normpath(path).lower()
        prefixes = (r"c:\windows", r"c:\program files", r"c:\program files (x86)",
                    r"c:\programdata", r"c:\system volume information", r"c:\$recycle.bin")
        if any(norm.startswith(p) for p in prefixes):
            return True
        base = os.path.basename(norm)
        if base in ("pagefile.sys", "hiberfil.sys", "swapfile.sys", "dumpstack.log"):
            return True
        return False

    def _relaunch_admin(self):
        try:
            import ctypes
            exe = sys.executable
            ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, "", None, 1)
            if ret > 32:
                self._log("已请求管理员权限，正在重启…")
                self.destroy()
                sys.exit(0)
            else:
                self._log("管理员提权重被取消")
        except Exception as e:
            self._log(f"提权失败: {e}")

    # ======================== 管理视图 ========================

    def _build_manage_view(self):
        v = ctk.CTkFrame(self._view_container, fg_color="transparent")
        self._views["管理"] = v

        ctrl = self._card(v, "系统管理功能")
        ctrl.pack(fill="x", pady=(0, 12))
        btn_row = ctk.CTkFrame(ctrl, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=12)
        ctk.CTkButton(btn_row, text="🔄 启动项", command=self._on_load_startup,
                      fg_color=self.COLOR_ACCENT, width=130, height=34).pack(side="left", padx=6)
        ctk.CTkButton(btn_row, text="📦 已装程序", command=self._on_load_programs,
                      fg_color=self.COLOR_ACCENT, width=130, height=34).pack(side="left", padx=6)
        ctk.CTkButton(btn_row, text="🔧 注册表残留", command=self._on_load_registry,
                      fg_color=self.COLOR_WARNING, width=140, height=34).pack(side="left", padx=6)

        listc = self._card(v, "列表")
        listc.pack(fill="both", expand=True)
        self._manage_frame = ctk.CTkScrollableFrame(listc, fg_color="transparent")
        self._manage_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        ctk.CTkLabel(self._manage_frame, text="选择上方功能加载列表",
                     text_color="#7b97bb", font=ctk.CTkFont(size=11)).pack(padx=10, pady=20)

    def _on_load_startup(self):
        self._clear_manage()
        items = get_startup_items()
        self._startup_count = len(items)
        self._refresh_dashboard()
        ctk.CTkLabel(self._manage_frame, text=f"启动项（{len(items)} 个）— 禁用可加快开机（可恢复）",
                     font=ctk.CTkFont(size=13, weight="bold"), text_color="#9fd8ff").pack(anchor="w", padx=10, pady=6)
        for item in items:
            row = ctk.CTkFrame(self._manage_frame, fg_color="transparent")
            row.pack(fill="x", padx=8, pady=1)
            ctk.CTkLabel(row, text=f"{item.name}\n{item.command}",
                         font=ctk.CTkFont(size=10), text_color="#bcd6f5", wraplength=620).pack(side="left", padx=6)
            ctk.CTkButton(row, text="禁用" if item.enabled else "启用", width=64, height=28,
                          command=lambda it=item: self._toggle_startup(it)).pack(side="right", padx=4)

    def _toggle_startup(self, item):
        new_state = not item.enabled
        if set_startup_enabled(item, new_state):
            item.enabled = new_state
            self._log(f"启动项 {item.name} 已{'禁用' if not new_state else '启用'}")
            self._on_load_startup()
        else:
            self._log(f"操作失败：{item.name}（可能需要管理员权限）")

    def _on_load_programs(self):
        self._clear_manage()
        programs = get_installed_programs()
        ctk.CTkLabel(self._manage_frame, text=f"已安装程序（{len(programs)} 个）— 点击卸载将调用官方卸载程序",
                     font=ctk.CTkFont(size=13, weight="bold"), text_color="#9fd8ff").pack(anchor="w", padx=10, pady=6)
        for prog in programs:
            row = ctk.CTkFrame(self._manage_frame, fg_color="transparent")
            row.pack(fill="x", padx=8, pady=1)
            label = f"{prog.name}"
            if prog.publisher:
                label += f"  ·  {prog.publisher}"
            if prog.estimated_size_mb:
                label += f"  ·  {prog.estimated_size_mb} MB"
            ctk.CTkLabel(row, text=label, font=ctk.CTkFont(size=10),
                         text_color="#bcd6f5", wraplength=620).pack(side="left", padx=6)
            ctk.CTkButton(row, text="卸载", width=64, height=28,
                          fg_color=self.COLOR_DANGER,
                          command=lambda p=prog: self._uninstall(p)).pack(side="right", padx=4)

    def _uninstall(self, prog):
        if not self._confirm(f"确认卸载「{prog.name}」？\n将调用该程序自带的官方卸载程序。"):
            return
        if uninstall_program(prog):
            self._log(f"已启动卸载：{prog.name}")
        else:
            self._log(f"卸载启动失败：{prog.name}")

    def _on_load_registry(self):
        self._clear_manage()
        residuals = find_registry_residuals()
        self._registry_count = len(residuals)
        self._refresh_dashboard()
        ctk.CTkLabel(self._manage_frame, text=f"注册表残留（{len(residuals)} 个）— 指向不存在的卸载程序，删除需确认",
                     font=ctk.CTkFont(size=13, weight="bold"), text_color="#9fd8ff").pack(anchor="w", padx=10, pady=6)
        if not residuals:
            ctk.CTkLabel(self._manage_frame, text="未发现注册表残留", text_color="#7b97bb",
                         font=ctk.CTkFont(size=11)).pack(anchor="w", padx=14, pady=6)
        for res in residuals:
            row = ctk.CTkFrame(self._manage_frame, fg_color="transparent")
            row.pack(fill="x", padx=8, pady=1)
            ctk.CTkLabel(row, text=f"{res.key_path}\n{res.value_data}",
                         font=ctk.CTkFont(size=10), text_color="#bcd6f5", wraplength=620).pack(side="left", padx=6)
            ctk.CTkButton(row, text="删除", width=64, height=28, fg_color=self.COLOR_DANGER,
                          command=lambda r=res: self._del_registry(r)).pack(side="right", padx=4)

    def _del_registry(self, res):
        if not self._confirm(
                f"确认删除注册表项？\n{res.key_path}\n\n"
                "删除前会自动导出 .reg 备份到 %LOCALAPPDATA%\\CCleaner\\registry_backups，"
                "备份失败则不会删除。"):
            return
        if delete_registry_residual(res):
            self._log(f"已删除注册表残留（已先导出 .reg 备份）：{res.key_path}")
            self._on_load_registry()
        else:
            self._log("删除失败（备份失败或权限不足）")

    def _clear_manage(self):
        for w in list(self._manage_frame.winfo_children()):
            w.destroy()

    # ======================== 恢复站视图 ========================

    RESTORE_PAGE_SIZE = 40  # v3.7.8：分页渲染，避免上千项撑爆 CTkScrollableFrame 画布

    def _build_restore_view(self):
        v = ctk.CTkFrame(self._view_container, fg_color="transparent")
        self._views["恢复站"] = v

        ctrl = self._card(v, "恢复站操作")
        ctrl.pack(fill="x", pady=(0, 8))
        ctrl_row = ctk.CTkFrame(ctrl, fg_color="transparent")
        ctrl_row.pack(fill="x", padx=16, pady=(0, 8))
        ctk.CTkButton(ctrl_row, text="🔄 刷新列表", command=self._refresh_restore_tab,
                      fg_color=self.COLOR_ACCENT, width=120, height=30).pack(side="left", padx=(0, 8))
        ctk.CTkButton(ctrl_row, text="🗑 清空隔离区", command=self._purge_all,
                      fg_color=self.COLOR_DANGER, width=120, height=30).pack(side="left", padx=8)
        ctk.CTkButton(ctrl_row, text="💾 一键全部恢复", command=self._restore_all,
                      fg_color=self.COLOR_SUCCESS, width=130, height=30).pack(side="left", padx=8)
        self._restore_count_label = ctk.CTkLabel(
            ctrl_row, text="", font=ctk.CTkFont(size=11), text_color="#a8c4e8")
        self._restore_count_label.pack(side="left", padx=10)

        infoc = self._card(v, "说明")
        infoc.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(
            infoc,
            text="隔离文件已移出 C 盘（保存在其他盘），C 盘空间已释放；「永久清除」只是删除隔离副本、腾出隔离盘空间。\n"
                 "恢复 = 还原到原路径；永久清除 = 真正删除（不可撤销）。列表按大小降序，仅渲染当前页以保证流畅。",
            text_color="#7b97bb", font=ctk.CTkFont(size=10), justify="left", wraplength=900,
        ).pack(anchor="w", padx=16, pady=(0, 8))

        listc = self._card(v, "隔离项列表（按大小降序）")
        listc.pack(fill="both", expand=True)
        nav = ctk.CTkFrame(listc, fg_color="transparent")
        nav.pack(fill="x", padx=12, pady=(0, 4))
        self._restore_page_label = ctk.CTkLabel(
            nav, text="", font=ctk.CTkFont(size=11), text_color=self.SUBTEXT)
        self._restore_page_label.pack(side="left")
        self._restore_prev_btn = ctk.CTkButton(
            nav, text="◀ 上一页", width=90, height=26, command=self._restore_prev_page)
        self._restore_prev_btn.pack(side="right", padx=4)
        self._restore_next_btn = ctk.CTkButton(
            nav, text="下一页 ▶", width=90, height=26, command=self._restore_next_page)
        self._restore_next_btn.pack(side="right", padx=4)
        self._restore_frame = ctk.CTkScrollableFrame(listc, fg_color="transparent")
        self._restore_frame.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self._restore_page = 0
        self._restore_items = []

    def _refresh_restore_tab(self):
        for w in list(self._restore_frame.winfo_children()):
            w.destroy()
        items = self._quarantine.list_items()
        # 按大小降序，让用户先看到最占空间的项
        items.sort(key=lambda x: x.get("size", 0), reverse=True)
        self._restore_items = items
        total_size = sum(i.get("size", 0) for i in items)
        self._restore_count_label.configure(
            text=f"共 {len(items)} 项 / {format_size(total_size)}")
        if not items:
            self._restore_page_label.configure(text="第 0 / 0 页")
            ctk.CTkLabel(self._restore_frame, text="隔离区为空（清理文件会先进入这里，可一键恢复）",
                         text_color="#7b97bb", font=ctk.CTkFont(size=12)).pack(padx=10, pady=20)
            return
        pages = max(1, (len(items) + self.RESTORE_PAGE_SIZE - 1) // self.RESTORE_PAGE_SIZE)
        self._restore_page = min(self._restore_page, pages - 1)
        start = self._restore_page * self.RESTORE_PAGE_SIZE
        page_items = items[start:start + self.RESTORE_PAGE_SIZE]
        self._restore_page_label.configure(
            text=f"第 {self._restore_page + 1} / {pages} 页 · 显示 {start + 1}-{start + len(page_items)} 项")
        for it in page_items:
            row = ctk.CTkFrame(self._restore_frame, fg_color=self.COLOR_BG_FRAME, corner_radius=8)
            row.pack(fill="x", padx=8, pady=3)
            info = (f"{it.get('category', '')} · {os.path.basename(it.get('original_path', ''))}\n"
                    f"原路径: {it.get('original_path', '')}  |  {format_size(it.get('size', 0))}  |  {it.get('time', '')}")
            ctk.CTkLabel(row, text=info, font=ctk.CTkFont(size=10),
                         text_color="#bcd6f5", wraplength=620, justify="left").pack(side="left", padx=8, pady=4)
            ctk.CTkButton(row, text="恢复", width=64, height=28, fg_color=self.COLOR_SUCCESS,
                          command=lambda q=it["id"]: self._restore_item(q)).pack(side="right", padx=4)
            ctk.CTkButton(row, text="永久清除", width=80, height=28, fg_color=self.COLOR_DANGER,
                          command=lambda q=it["id"]: self._purge_item(q)).pack(side="right", padx=4)

    def _restore_prev_page(self):
        if self._restore_page > 0:
            self._restore_page -= 1
            self._refresh_restore_tab()

    def _restore_next_page(self):
        pages = max(1, (len(self._restore_items) + self.RESTORE_PAGE_SIZE - 1) // self.RESTORE_PAGE_SIZE)
        if self._restore_page < pages - 1:
            self._restore_page += 1
            self._refresh_restore_tab()

    def _restore_all(self):
        items = self._quarantine.list_items()
        if not items:
            self._log("隔离区已为空")
            return
        if not self._confirm(f"确认一键恢复全部 {len(items)} 项到原路径？"):
            return
        done = fail = 0
        for it in items:
            if self._quarantine.restore(it["id"]):
                done += 1
            else:
                fail += 1
        self._log(f"一键恢复完成：成功 {done} 项，失败 {fail} 项")
        self._refresh_restore_tab()

    def _restore_item(self, qid: str):
        if self._quarantine.restore(qid):
            self._log(f"已恢复隔离项 {qid}")
        else:
            self._log(f"恢复失败 {qid}（原文件可能已不存在或不可写）")
        self._refresh_restore_tab()

    def _purge_item(self, qid: str):
        if not self._confirm("确认永久清除该项？\n此操作不可撤销！"):
            return
        self._quarantine.purge(qid)
        self._log(f"已永久清除隔离项 {qid}")
        self._refresh_restore_tab()

    def _purge_all(self):
        n = self._quarantine.count()
        if n == 0:
            self._log("隔离区已为空")
            return
        if not self._confirm(f"确认永久清空隔离区（{n} 项）？\n此操作不可撤销！"):
            return
        removed = self._quarantine.purge_all()
        self._log(f"已永久清空隔离区：{removed} 项")
        self._refresh_restore_tab()

    # ======================== 设置视图 ========================

    def _build_settings_view(self):
        v = ctk.CTkScrollableFrame(self._view_container, fg_color="transparent")
        self._views["设置"] = v

        auto = self._card(v, "⚙️ 自动清理设置")
        auto.pack(fill="x", pady=(0, 14))
        self._auto_var = ctk.BooleanVar(value=self._config.auto_clean)
        ctk.CTkSwitch(auto, text="启用自动清理", variable=self._auto_var,
                      command=self._on_auto_toggle).pack(anchor="w", padx=16, pady=8)
        ctk.CTkLabel(auto, text="清理间隔：", font=ctk.CTkFont(size=11)).pack(anchor="w", padx=16, pady=(6, 0))
        self._interval_var = ctk.StringVar(value="每天")
        ctk.CTkSegmentedButton(
            auto, values=list(AutoCleaner.INTERVAL_PRESETS.keys()),
            variable=self._interval_var, command=self._on_interval_change,
        ).pack(anchor="w", padx=16, pady=6)
        self._task_var = ctk.BooleanVar(value=self._config.use_task_scheduler)
        ctk.CTkSwitch(auto, text="使用 Windows 任务计划（后台静默，无需常驻）",
                      variable=self._task_var, command=self._on_task_toggle).pack(anchor="w", padx=16, pady=(6, 12))

        sec = self._card(v, "🛡️ 安全设置")
        sec.pack(fill="x", pady=(0, 14))
        self._protect_large_var = ctk.BooleanVar(value=self._config.protect_large_files)
        ctk.CTkSwitch(sec, text="保护大文件（>4GB 不清理，防误删虚拟机/ISO）",
                      variable=self._protect_large_var, command=self._on_protect_large_toggle).pack(anchor="w", padx=16, pady=8)
        ctk.CTkLabel(sec, text="大文件阈值（MB，用于空间分析）：", font=ctk.CTkFont(size=11)).pack(anchor="w", padx=16, pady=(6, 0))
        self._threshold_entry = ctk.CTkEntry(sec, width=120, height=32)
        self._threshold_entry.insert(0, str(self._config.large_file_threshold_mb))
        self._threshold_entry.pack(anchor="w", padx=16, pady=4)
        ctk.CTkButton(sec, text="保存阈值", width=110, height=30,
                      command=self._on_save_threshold).pack(anchor="w", padx=16, pady=6)
        self._quarantine_var = ctk.BooleanVar(value=self._config.use_quarantine)
        ctk.CTkSwitch(sec, text="隔离模式（删除前移入隔离区，可一键恢复）",
                      variable=self._quarantine_var, command=self._on_quarantine_toggle).pack(anchor="w", padx=16, pady=(6, 12))

        about = self._card(v, "ℹ️ 关于")
        about.pack(fill="x")
        ctk.CTkLabel(
            about,
            text="C盘清理大师 v3.7.8\n安全清理，三层保护绝不误删系统文件\n"
                 "扫描机制：深度递归 + 环境变量展开 + 权限提示\n"
                 "界面：左侧分组导航 + 卡片分区 + 概览仪表盘",
            font=ctk.CTkFont(size=11), text_color="#a8c4e8", justify="left",
        ).pack(anchor="w", padx=16, pady=(0, 14))

    def _on_auto_toggle(self):
        val = self._auto_var.get()
        self._config.auto_clean = val
        if val:
            self._auto_cleaner.set_dry_run(self._dry_run_mode)
            self._auto_cleaner.start()
            self._log("自动清理已启动")
        else:
            self._auto_cleaner.stop()
            self._log("自动清理已停止")

    def _on_interval_change(self, value):
        hours = AutoCleaner.INTERVAL_PRESETS.get(value, 24)
        self._auto_cleaner.set_interval_hours(hours)
        self._config.auto_clean_interval_hours = hours
        self._log(f"清理间隔设置为：{value}")

    def _on_task_toggle(self):
        use = self._task_var.get()
        self._config.use_task_scheduler = use
        if use:
            exe = sys.executable if getattr(sys, 'frozen', False) else os.path.abspath("main.py")
            if create_task_scheduler("CCleanerAutoClean", exe, self._config.auto_clean_interval_hours):
                self._log("已创建 Windows 任务计划")
            else:
                self._log("任务计划创建失败（需管理员权限）")
                self._task_var.set(False)
        else:
            remove_task_scheduler("CCleanerAutoClean")
            self._log("已移除 Windows 任务计划")

    def _on_protect_large_toggle(self):
        self._config.protect_large_files = self._protect_large_var.get()
        self._log(f"大文件保护：{'开启' if self._protect_large_var.get() else '关闭'}")

    def _on_save_threshold(self):
        try:
            val = int(self._threshold_entry.get())
            self._config.large_file_threshold_mb = max(100, val)
            self._log(f"大文件阈值已保存：{self._config.large_file_threshold_mb} MB")
        except ValueError:
            self._log("阈值输入无效，请输入数字")

    def _on_quarantine_toggle(self):
        val = self._quarantine_var.get()
        self._config.use_quarantine = val
        if val:
            self._log("隔离模式：开启（清理移入隔离区，可一键恢复）")
        else:
            self._log("隔离模式：关闭（清理将永久删除，不可恢复）")

    # ======================== 通用辅助 ========================

    def _refresh_disk_info(self):
        try:
            total, used, free = get_disk_usage("C:\\")
            percent = get_disk_usage_percent("C:\\")
            self._disk_label.configure(
                text=f"C 盘：总 {format_size(total)} | 已用 {format_size(used)} "
                      f"({percent:.1f}%) | 可用 {format_size(free)}"
            )
        except Exception as e:
            self._disk_label.configure(text=f"C 盘信息获取失败: {e}")

    def _log(self, message: str):
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{timestamp}] {message}\n"
        try:
            self._log_box.insert("end", line)
            self._log_box.see("end")
        except Exception:
            pass
        try:
            self._status_label.configure(text=message)
        except Exception:
            pass
        logger.info(message)

    def _confirm(self, message: str, title: str = "确认操作") -> bool:
        """弹出自定义确认对话框（长内容可滚动、按钮常驻底部），阻塞返回 bool。

        取代了会撑爆屏幕的原生 messagebox，修复「深度清理时确定按钮点不到」的问题。
        """
        dialog = ConfirmDialog(self, title=title, message=message)
        self.wait_window(dialog)
        return getattr(dialog, "result", False)
