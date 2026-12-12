---
name: ccleaner
version: 3.7.8
display_name: "C盘清理大师"
display_name_en: "CCleaner - Windows C Drive Cleaner"
description: >-
  Windows C 盘垃圾清理与磁盘分析工具（CCleaner）。当用户说"清理C盘""C盘满了""磁盘空间不足""磁盘清理""释放C盘空间""C盘爆红"，或需要分析 C 盘占用/大文件/重复文件/空文件夹，或要只读盘点启动项/已安装程序/驱动/页面文件/用户目录位置时，加载此技能。提供安全的扫描与安全清理：默认仅处理安全类别（排除需管理员的高危系统命令类与默认关闭的高危缓存），默认隔离模式（先移入恢复站、可一键还原，绝不静默永久删除），不确认不删除。只读盘点不会禁用启动项或停止服务。也可启动图形界面交互清理。仅支持 Windows。
description_zh: "Windows C 盘安全清理与磁盘分析工具。支持安全扫描、确认清单、隔离恢复、批量清理、大文件与目录盘点、启动项及页面文件只读分析；默认不永久删除、不确认不执行。"
description_en: "Safe Windows C-drive cleanup and disk analysis. Scans junk files, requires confirmation before cleaning, quarantines files for one-click restore, and provides read-only inventory of large files, directories, startup items and pagefile settings."
---

# CCleaner 技能（Windows C 盘清理与磁盘分析）

一个把"C 盘满了 → 安全清理"这套固定动作封装成可一句话调用的技能。基于独立的
CCleaner 桌面项目（Python + CustomTkinter）。本技能包**同时内置**：

- **无界面(headless)引擎** `engine/`（scanner/cleaner/config/utils/quarantine/analyzer/
  systemtools/health/audit/snapshots/treemap/explain/inventory），可直接在 WorkBuddy 任务环境里运行，无需打开 GUI；
- **完整图形界面** `gui.py` / `main.py`（及其依赖模块 scanner/cleaner/config/utils/
  quarantine/analyzer/systemtools/report/health/audit/snapshots/treemap/explain/inventory），
  支持交互式深度清理、恢复站、分析迁移、健康度评分、社交缓存专清、C盘瘦身向导、目录矩形树图、
  空间快照对比与只读系统盘点。

GUI 已修复「深度清理确认弹窗过长导致确定按钮点不到」的问题（长清单可滚动、按钮固定底部）。

## 什么时候用
- 用户抱怨或使用电脑时 C 盘空间紧张 / 爆满。
- 用户要求"清理一下C盘""释放空间""磁盘清理"。
- 用户想了解 C 盘被什么占满（目录占用、大文件）。
- 想快速安全地腾出空间，又不希望误删系统/个人文件。

## 为什么是技能而不是专家
清理是一套"按流程做、结果稳定"的执行动作，正好是技能（执行能力/工具层）的定位；
专家适合"这事该怎么做、得问我"的判断型咨询。这里要的是**实际执行清理**，做技能。

## 安全边界（务必遵守）
1. **只动安全类别**：`default_enabled` 且 `clean_target != "command"` 且
   `requires_admin` 为假。自动排除 WinSxS 组件存储、系统还原点、休眠文件(hiberfil.sys)、
   Windows.old 等需管理员的高危命令类，以及微信/QQ 等默认关闭的高危缓存。
2. **隔离模式默认开启**：被清理文件先移入恢复站（隔离区），可一键还原；
   除非用户明确要求 `--purge`，否则绝不永久删除。
3. **不确认不删除**：`clean` 必须显式 `--yes` 才真正执行；否则只做 dry-run 汇报。
4. **硬保护黑名单**（引擎内置，不可绕过）：System32/SysWOW64、Program Files、
   Windows 核心文件(.dll/.sys/.exe)、引导文件、注册表、被进程占用的文件、>4GB 大文件。
5. **聊天记录永久锁定**（v3.4）：`Msg*.db` / `MM.sqlite` 等社交聊天记录库在扫描与清理
   两条管线中都被写死为不可选、不可删，用户没有任何删除入口。
6. **会话反查 + 审计日志**（v3.4）：删除入口只接受经校验的绝对路径（伪造路径直接拒绝），
   每次动作写 `%LOCALAPPDATA%/CCleaner/audit.jsonl`（时间/动作/路径/结果）；注册表清理
   前强制导出 .reg 备份，备份失败则拒绝删除。
7. **隔离区跨盘**（v3.4）：默认隔离区优先放在非系统盘（`X:\CCleaner_Quarantine`），
   用 Win32 `MoveFileExW` 跨卷移动，**真正释放 C 盘空间**（同盘隔离只是搬家，不释放）。

## 怎么调用（headless CLI）
技能目录下的 `ccleaner_cli.py` 是入口，所有命令支持 `--json`（便于 Agent 解析）：

```bash
# 1) 先看磁盘空间（总/已用/可用/使用率），判断是否真的满
python ccleaner_cli.py status --drive C:

# 2) 扫描安全类别，汇报可清理的项数与大小（只读，不删）
python ccleaner_cli.py scan

# 3) 实际清理（隔离模式）。务必先让用户确认，再带 --yes
python ccleaner_cli.py clean --yes

# 4) 只读分析 C 盘顶级目录占用（不删任何东西）
python ccleaner_cli.py analyze

# 5) 11 因素健康度评分 + 五档等级 + 针对性建议（只读）
python ccleaner_cli.py health --json

# 6) 三级哈希查找重复文件（只读，仅报告不删除）
python ccleaner_cli.py duplicates --min-size-mb 100

# 7) 空间快照 / 变化对比：定位两次扫描之间到底是哪些目录长大了（只读）
python ccleaner_cli.py snapshot --json
python ccleaner_cli.py compare --json

# 8) 离线解读某条清理规则（不上传路径或扫描结果）
python ccleaner_cli.py explain "AI 模型"

# 9) 软件数据目录迁移：移到其他盘 + 目录联接回填（需管理员，失败自动回滚）
python ccleaner_cli.py migrate-app "C:\Users\<user>\Documents\WeChat Files" --drive D:

# 10) 只读系统盘点：启动项/程序/任务/服务/驱动/页面文件/用户目录/大安装包（不修改任何设置）
python ccleaner_cli.py inventory --json
python ccleaner_cli.py inventory --sections drives,paths,startup --out report.md

# 11) 启动图形界面交互清理（技能包已内置 GUI，直接运行即可）
python main.py
#    也可经 CLI 启动（会优先使用技能包内自带的 GUI）：python ccleaner_cli.py open-gui
```

### 推荐 Agent 工作流
1. 用 `status` 确认磁盘使用率（≥75% 提示、≥90% 告警）。
2. 用 `scan` 给出"可安全清理合计 X 项 / Y 大小"，**把数字告诉用户并请求确认**。
3. 用户确认后，用 `clean --yes`（隔离模式）执行；汇报释放空间与隔离项数量。
4. 若用户想要更彻底（含系统级 WinSxS 等），提示需以管理员运行图形界面
   （`open-gui` 或 `python main.py`），并在 GUI 中手动开启高危项——**不要**在 headless
   里自动跑 `command` 类（不可逆、需管理员）。

### 空间排查工作流（用户问「谁把 C 盘吃满了」）
1. `snapshot` 保存当前只读快照；`analyze` 给出顶级目录占用。
2. `compare` 对比历史快照，优先汇报增长最快的目录/大文件（只报事实，不删）。
3. 需要条目含义时用 `explain "<类别名>"`，不要凭猜测解释规则。
4. 用户明确要求清理时，回到上面的 `scan → 确认 → clean --yes` 流程。

## 依赖
- 仅 Windows；Python 3.8+。
- **headless 引擎**（`engine/` 与 `ccleaner_cli.py`）只用标准库（ctypes/subprocess 等），
  **无需额外 pip 依赖**即可运行 `status/scan/clean/analyze`。
- **图形界面**（`gui.py` / `main.py`）需要：`customtkinter>=5.2.0`、`psutil>=5.9.0`、
  `Pillow>=9.0.0`（已写入 `requirements.txt`），安装后运行 `python main.py` 启动。

## 发布到 WorkBuddy 开放平台
本技能目录即为可直接上架的技能包：
```
ccleaner/
├── SKILL.md            # 技能清单（frontmatter name/description）+ 使用与安全说明
├── ccleaner_cli.py     # headless 入口，所有命令支持 --json（只读+隔离+需确认）
├── engine/             # 无 GUI 依赖的核心引擎（scanner/cleaner/config/utils/quarantine/
│                       #   analyzer/systemtools/health/audit）
├── gui.py / main.py    # 图形界面（已修复深度清理确认弹窗过长 bug）
├── scanner/cleaner/config/utils/quarantine/analyzer/systemtools/report.py  # GUI 依赖模块
├── app_icon.ico/png    # 应用图标
├── requirements.txt    # GUI 侧依赖：customtkinter / psutil / Pillow
├── README.md           # 项目说明
└── Professional_marketplace_cover_2026-11-08T17-48-36.png  # 市场封面（1280×640）
```
上架步骤（具体以 [open.workbuddy.cn](https://open.workbuddy.cn) 官方流程为准）：
1. 在开放平台完成开发者认证并创建技能，上传本目录（含 SKILL.md）。
2. 填写名称/简介时标注"**仅支持 Windows**"，避免跨平台用户误装。
3. 用上面的封面图作为市场展示图。
4. 形态选择：清理是"省时间"的确定性流程 → 选**技能**而非专家；定价适合**一次性买断**
   （功能稳定、很少改）。
5. 提交审核，通过后即可上架，他人安装后遇到"C 盘满/清理C盘"等诉求会被自动调用。

> 提示：本技能默认只读 + 隔离 + 需确认，已在开放平台场景里保持安全；如需更彻底的
> 系统级清理（WinSxS/还原点/休眠文件/Windows.old），请在 GUI 中以管理员手动开启，
> 不要在无人值守的 headless 流程里自动跑。

## v3.7.8 对标清理精灵 + 汇总口径

- 新增 3 条实测真缓存规则：华为电脑管家日志（612 个 `.txt`，约 971MB）、USOShared 更新日志（`.etl`，82MB）、360 浏览器沙箱日志（13MB），合计约 1.05GB；默认不勾，深度页确认后清理。
- 明确排除 USOPrivate 更新数据库、WPS 程序 `.dll`、系统壁纸 / 摄像头视频 / Downloads 个人文件；不学清理精灵按版本号删 Edge"旧版本"的高危做法。
- 概览页新增「本次可清约 X」汇总横幅：散落的缓存 / 日志小项合并为一个醒目数字，勾选类别实时联动；清理页摘要统一同一口径，消除「扫描很多、实清很少」的误解。

## v3.7.7 补齐主流应用缓存规则

- 新增 360安全浏览器 / QQ浏览器 / Windows小组件 / 腾讯视频 / QQ音乐 内核缓存规则，实测约 60MB。
- 严格排除 Extensions 扩展、Application 程序目录、小程序包与聊天数据库。

## v3.7.6 恢复站分页与深度清理增强

- 恢复站改为分页渲染（每页 40 项）：修复隔离项过多时画布撑爆、顶部操作卡片空白的问题。
- 新增「一键全部恢复」；列表按大小降序，顶部显示总项数/总大小。
- 深度清理默认勾选全部可恢复大项（含社交传输文件），排除锁定与高危系统项。

## v3.7.5 扫描估算口径修复

- 概览显示「本次可清 / 总扫描」两个数字；智能清理默认只覆盖快速页安全项，
  深度类别（社交传输文件、用户残留临时文件、升级残留等）需手动勾选。
- 清理报告新增「隔离」列，处理项 = 隔离 + 删除。

## v3.7.4 确认弹窗修复

- 修复「确认操作」弹窗底部「确定 / 取消」按钮被正文挤成 1×1 而不能点击的问题；
  页脚现在先于正文打包，按钮始终固定在弹窗底部。

## v3.7.3 概览布局修复

- 「快速扫描 / 智能清理 / 空间分析 / C盘瘦身向导」改为概览页顶部一行常驻，默认窗口下始终可见。
- 任务进度卡片压缩，概览页可滚动；低分辨率窗口也不会把核心按钮挤出视口。

## v3.7 新能力（双进度面板）

- 「扫描与清理」卡片改为双进度条：扫描（蓝）/ 清理（绿）分别显示百分比、状态与 ETA。
- 清理进度跨类别连续累计，回收站与系统命令也计入进度。
- 运行中的清理按钮可点击取消。

## v3.6 新能力（借鉴 C盘清理精灵的干货）
- **只读系统盘点**：`inventory` 命令 / GUI「系统盘点」页列出启动项（注册表+启动文件夹）、
  已安装程序与安装目录、计划任务、自动启动服务、内核驱动与 DriverStore 驱动包、
  页面文件和用户目录位置、>20MB 安装包与卸载残留、磁盘介质类型。
  **全程只读**：不禁用启动项、不停服务、不删文件；可导出 JSON / Markdown。
  计划任务在普通权限下可能读不到（TaskCache 拒绝访问），会给出警告，不伪造数据。
- **清理前后空间对比**：CLI `clean` 的 JSON 增加 `space.before_free / after_free / actual_gain`，
  GUI 完成清理后也在日志里显示净释放量——区分"扫描估算"与"真正释放"。
- **C 盘告急横幅**：可用率低于 10% 时 GUI 顶部红色提醒，可直接跳到扫描或盘点页。
- **盘点联动迁移**：迁移页「📋 从盘点选择」只列出位于 C 盘、且不在系统保护名单内的用户目录，
  复用既有的 junction 无损迁移与失败回滚；不会移动 Program Files / Windows 目录。
- **程序安装位置**：`systemtools.ProgramInfo` 新增 `install_location`，从注册表 InstallLocation
  或卸载命令路径提取，供盘点与迁移判断使用。

## v3.5 新能力（借鉴 MangoDisk 的干货）
- **只读分析**：空间分析阶段不再偷偷删除空文件夹，只报告；任何删除都必须走确认清单。
- **矩形树图（treemap）**：C盘分析页按目录占用面积画图，点击矩形可下钻到子目录，
  直观回答「到底是谁在吃 C 盘」；CLI 对应 `analyze`。
- **空间快照 / 变化对比**：每次 GUI 分析自动存一份快照；CLI 用 `snapshot` / `compare`
  对比任意两次扫描，列出增长与释放最多的目录和大文件。快照目录可用
  `CCLEANER_SNAPSHOT_DIR` 覆盖，默认 `%LOCALAPPDATA%\CCleaner\snapshots`。
- **离线条目解读**：GUI 清理列表每条规则右侧有「ⓘ 解读」，CLI 用 `explain`；
  说明用途、清理方式、风险等级、保护模式与可恢复性，**完全离线不上传数据**。
- **AI / 开发缓存规则**：新增 Claude/Codex/ChatGPT 缓存、JetBrains IDE 缓存、
  winget/Chocolatey 安装残留；AI 模型目录（Ollama/LM Studio/Hugging Face/ComfyUI）
  标为高风险且**默认关闭**，headless 安全扫描永远不会自动选中。

## v3.4 新能力（借鉴 GrClean / optimizerDuck 的干货）
- **11 因素健康度评分**：100 分制 + 优秀/良好/一般/较差/危险五档 + 针对性建议；
  权重最高是系统盘剩余空间（28 分），其次是垃圾体积（12）与磁盘健康（11）。
  GUI 概览卡片与 `health` 命令均可查看。
- **社交缓存四级风险专清**：①安全临时缓存（默认勾）②建议图片/视频（默认不勾）
  ③谨慎传输文件（默认不勾）④聊天记录库（**永久锁定**）；支持 `%DRIVES%` 跨盘自动搜寻，
  微信/QQ/企业微信/飞书/钉钉等改盘安装也能找到。
- **C盘瘦身向导**：聚合所有可释放项给出总量预估，并联动健康评分给出建议；
  实际清理仍走确认清单 + 隔离区，零永久删除。
- **重复文件三级哈希**：大小分组 → 首尾 4KB 快分桶 → SHA-256 全量校验，速度快且零误判。
- **软件数据迁移 mklink /J**：目标盘空间校验（>源 1.2 倍）→ 跨卷移动 → 原路径目录联接回填
  → 链接校验 → 失败自动回滚；软件无需改配置。
- **安全三件套**：审计日志 audit.jsonl、会话反查（伪造路径拒绝）、注册表清理前 .reg 备份。

## 最近修复（v3.3.1）
- 深度清理 / 系统清理的确认弹窗（`gui.py` 的 `ConfirmDialog`）原本用原生
  `messagebox.askyesno`，类别过多（如 41 类）时弹窗被撑到超出屏幕、底部「确定」按钮
  点不到。已替换为自定义弹窗：**长清单放进可滚动主体、确定/取消按钮固定底部常驻、
  窗口最大高度限制为屏幕 82%**，彻底解决。该修复同时覆盖卸载 / 注册表残留 /
  清空隔离区等所有确认场景。

## 可选增强（未内置，按需）
- **主动巡检自动化**：在 WorkBuddy 建一个每日/每周一次的自动化，运行
  `ccleaner_cli.py status --json`，当使用率 ≥ 阈值时通知用户并建议调用本技能；
  **不要**让自动化自动删除，只做监测+提醒。
- **恢复站管理**：隔离文件默认在非系统盘 `X:\CCleaner_Quarantine`（可用环境变量
  `CCLEANER_QUARANTINE` 覆盖），用 GUI 的"恢复站"Tab 还原或永久清除。
