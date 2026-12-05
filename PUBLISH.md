# CCleaner 技能 · 上架指引

本目录即为可直接提交到 WorkBuddy 开放平台的技能包（**已含图形界面 + headless 引擎**，深度清理确认弹窗 bug 已修复）。

## 目录结构
```
ccleaner/
├── SKILL.md            # 技能清单（frontmatter）+ 使用与安全说明
├── ccleaner_cli.py     # headless 入口，所有命令支持 --json
├── engine/             # 无 GUI 依赖核心引擎（scanner/cleaner/config/utils/quarantine/
│                       #   analyzer/systemtools/health/audit/snapshots/treemap/explain）
├── gui.py / main.py    # 图形界面（含 v3.5 矩形树图/快照对比/条目解读）
├── scanner/cleaner/config/utils/quarantine/analyzer/systemtools/report/health/audit.py
├── snapshots.py / treemap.py / explain.py  # v3.5 空间快照 / 矩形树图 / 离线解读
├── inventory.py                       # v3.6 只读系统盘点（启动项/程序/服务/驱动/路径）
├── app_icon.ico/png    # 应用图标
├── requirements.txt    # GUI 侧依赖：customtkinter / psutil / Pillow（headless 纯标准库）
├── README.md           # 项目说明
└── Professional_marketplace_cover_2026-11-08T17-48-36.png  # 市场封面 1280×640
```

## 上架步骤（以 open.workbuddy.cn 官方流程为准）
1. 开放平台创建技能 → 上传本目录（必须含 SKILL.md）。
2. 名称/简介标注「**仅支持 Windows**」，避免跨平台误装。
3. 用上面的封面图作市场展示图。
4. 形态选「**技能**」（确定性省时流程）而非专家；定价建议「**一次性买断**」。
5. 提交审核，通过后他人说「C 盘满了 / 清理 C 盘」即会被自动调用。

## 安全红线（上架后也生效）
- headless 默认只读 + 隔离 + 需确认；绝不静默删除。
- 隔离目录：默认非系统盘 `X:\CCleaner_Quarantine`（可用 `CCLEANER_QUARANTINE` 覆盖），
  用 Win32 MoveFileExW 跨卷移动，真正释放 C 盘空间；全部可一键恢复。
- 聊天记录库（Msg*.db/MM.sqlite）永久锁定，四级风险中「谨慎」「锁定」默认不勾。
- 会话反查拒绝伪造路径 + audit.jsonl 审计日志；注册表清理前强制导出 .reg 备份。
- 系统级清理（WinSxS/还原点/休眠/Windows.old）仅 GUI 管理员手动开启，
  不进 headless 无人值守流程。
- GUI 深度清理确认弹窗已修复：长清单可滚动、确定/取消按钮固定底部常驻，
  窗口最大高度为屏幕 82%，按钮永不落出可视区。

## 验证命令（发布前自测）
```bat
python ccleaner_cli.py scan --json    :: 只读扫描，看可回收空间（headless，纯标准库）
python ccleaner_cli.py analyze --json :: 分析 C 盘占用
python ccleaner_cli.py health --json  :: 11 因素健康度评分（只读）
python ccleaner_cli.py duplicates --json :: 三级哈希重复文件报告（只读）
python ccleaner_cli.py snapshot --json  :: 空间快照（只读）
python ccleaner_cli.py compare --json   :: 对比最近两份快照（只读）
python ccleaner_cli.py explain "AI 模型" :: 离线解读清理规则
python ccleaner_cli.py inventory --json :: v3.6 只读系统盘点（不修改任何设置）
python -m unittest test_v3 test_v34 test_v35 test_v36 -v :: 63 项回归测试
python main.py                       :: 启动图形界面（需先 pip install -r requirements.txt）
```
