# CCleaner — Windows System Cleaner & C-Drive Toolkit

A safe, reliable Windows C-drive junk-file cleaner and disk toolkit, built with **Python + CustomTkinter**.

> ⚠️ This is an independent open-source utility, **not** affiliated with Piriform/Avast's CCleaner product.

## Features

- **Thorough scanning (v3.1 highlight)** — 58+ built-in junk-cleaning rules covering temp files, browser caches, system caches, dev-environment caches (npm/pip/NuGet/Go/Cargo/Node), and app caches (NVIDIA/Teams/Spotify/Adobe/Zoom/game platforms). Plus a **full-disk leftover sweep** that recursively scans user directories by extension (`.tmp/.bak/.old/.cache/.log/.etl` …) and automatically skips system and personal-document folders.
- **Deep system-level cleanup (requires admin)** — WinSxS component store cleanup (Dism, equivalent to "Windows Update Cleanup", often frees several GB), system restore points, hibernation file (`hiberfil.sys`), and `Windows.old` upgrade leftovers.
- **Safety protection** — multi-layer safeguards that prevent accidental deletion of critical system files.
- **Quarantine mode (on by default)** — files are moved to a quarantine area instead of being permanently deleted; one-click restore (undo) is supported, so nothing is ever irreversibly removed by mistake.
- **Pre-clean confirmation checklist** — before any real deletion, a dialog lists the categories, file counts, and sizes to be cleaned; nothing is silently deleted.
- **Large-file migration (v3.3, dedicated submenu)** — the "Analyze" section is split into two parallel submenus: 📊 **C-Drive Analysis** (folder usage / large files / duplicates / empty folders) and 📦 **File Migration** (pick files → move to another drive, with results shown in-page). Migration of system/protected files is forbidden to prevent data loss.
- **Admin-elevation prompt** — when not running as admin, a banner offers a one-click "Restart as Administrator".
- **Recovery vault** — a dedicated tab lists every quarantined item; restore or permanently purge with one click.
- **One-click clean** — select categories and clean with a single click; operations can be cancelled.
- **Scheduled cleanup** — daily / weekly / monthly automatic cleanup (also routed through quarantine mode).
- **Modern UI (v3.3 rebuild)** — new branded icon (window/taskbar/sidebar unified); a left **grouped navigation sidebar** — brand area + main menu + analysis tools (📊 C-Drive Analysis / 📦 File Migration as two parallel submenus) + bottom permission status, with larger fonts, looser spacing, highlighted active item, and an overall cleaner, more spacious look; card-based function zones; a global bottom status bar that shows the latest operation across pages.
- **Overview dashboard (v3.2)** — C-drive space ring chart, four stats (total / used / free / estimated cleanable), a dynamic system-health score (color shifts with usage), and quick actions (quick scan / smart clean / space analysis).
- **Smart clean (v3.2)** — after a one-click scan, only safe categories (non-system, non-high-risk) are auto-checked and sent to confirmation; restorable in quarantine mode.
- **Live logging** — every operation is logged and mirrored to the bottom status bar.

### v3.4 highlights (inspired by GrClean / optimizerDuck)
- **11-factor health score (0–100)** — weighted by free system-disk space (28), junk size (12),
  disk health (11), social caches (8), duplicates (8), startup items (7), filesystem/4K (7),
  drive capacity (5), update/temp backlog (5), releasable system files (5), registry junk (4);
  five grades (Excellent / Good / Fair / Poor / Critical) with targeted advice.
- **Social-cache 4-tier cleanup** — ① safe temp caches (on by default) ② advice images/videos
  (off) ③ caution transferred files (off) ④ **locked chat databases (`Msg*.db`) — never
  deletable**. Cross-drive auto-discovery via `%DRIVES%` finds WeChat/QQ/WeCom/Lark data even
  after the app was installed on another drive.
- **C-Drive Slim Wizard** — aggregates all releasable items into one estimate and links it to
  the health score; real cleanup still goes through the confirmation list + quarantine.
- **Three-stage duplicate detection** — size grouping → 4 KB head/tail blake2b bucketing →
  full SHA-256 verification (fast and zero false positives).
- **App-data migration with `mklink /J`** — verifies target free space > 1.2× source,
  moves the directory cross-volume, backfills the original path with a directory junction so
  the app keeps working, verifies the link, and rolls back automatically on any failure.
- **Safety trinity** — append-only `audit.jsonl` audit log, session path reverse-lookup that
  rejects forged paths, and mandatory `.reg` export before registry cleanup (aborts if backup
  fails). The quarantine now defaults to a **non-system drive** and uses Win32
  `MoveFileExW` cross-volume moves, so cleaning actually frees C-drive space instead of just
  relocating files within the same drive.
- **New headless commands** — `health`, `duplicates`, `migrate-app` (all support `--json`).

### v3.5 highlights (inspired by MangoDisk)
- **Read-only space analysis** — scanning never deletes anything. Empty folders are reported,
  not silently removed. Every analysis auto-saves a tiny JSON snapshot.
- **Squarified treemap** — the C-Drive Analysis page draws folder usage as proportional
  rectangles; click a rectangle to drill into its subfolders, click "Back" to return.
- **Space-change comparison** — pick any two snapshots (CLI: `ccleaner snapshot` / `compare`)
  to see which directories and large files grew or shrank between scans, so you can find
  exactly what ate the space instead of guessing in Explorer.
- **Offline "Explain this item"** — every cleanup rule now has a plain-language explanation
  of its purpose, clean target, risk tier, protected patterns and recoverability. No paths or
  scan results are uploaded (CLI: `ccleaner explain "<category>"`).
- **AI / dev-cache coverage** — new rules for Claude/Codex/ChatGPT caches, JetBrains IDE
  caches, winget/Chocolatey download leftovers, and an **opt-in, high-risk** AI-model category
  for Ollama / LM Studio / Hugging Face / ComfyUI (off by default; never auto-cleaned by the
  headless "safe scan").

### v3.6 highlights (inspired by C盘清理精灵)
- **Read-only system inventory** — a new **System Inventory** page and `inventory` CLI command
  list startup entries (registry + Startup folders), installed programs with install locations,
  scheduled tasks, auto-start services, kernel drivers, page-file and user-folder locations,
  large installers (>20 MB), uninstall leftovers and drive media types. Everything is **read-only**:
  no startup item is disabled, no service stopped, no file deleted. Export to JSON or Markdown.
- **Before/after free-space comparison** — both GUI and CLI now report free space before and
  after cleaning, plus the actual net gain, so you can tell whether space was really reclaimed.
- **Low-space warning** — when C-drive free space drops below 10%, an obvious red banner offers
  an immediate scan and links to the inventory view to find what is eating the disk.
- **Inventory-driven migration** — pick a user folder from the inventory results in the
  File Migration page and reuse the existing junction-based, auto-rollback move. Protected
  system/program directories are never offered.
- **New CLI subcommand**: `python ccleaner_cli.py inventory --json` (also `--sections`,
  `--sizes`, `--out report.md`).

## Installation

```bash
pip install -r requirements.txt
```

## Usage

### 1. Run directly
```bash
python main.py
```

### 2. Run as administrator (recommended)
Right-click the terminal / Command Prompt → **Run as administrator** → run the command above.

> Administrator privileges yield more complete scan results, especially for system temp files and the Recycle Bin.

### 3. Workflow
1. **Scan** — click **Scan**; the tool auto-detects junk across C-drive categories.
2. **Select** — tick the categories to clean in the list (all selected by default).
3. **Clean** — click **One-click Clean** to execute.
4. **Review** — the bottom log area shows the cleaning results.

### 4. Headless CLI (used by the WorkBuddy skill)
All commands are read-only except `clean`, which requires explicit `--yes` and still uses
the quarantine by default.

```bash
python ccleaner_cli.py status                    # disk usage
python ccleaner_cli.py scan                      # safe cleanable items (read-only)
python ccleaner_cli.py clean --yes               # clean into quarantine (restorable)
python ccleaner_cli.py analyze                   # top-level folder usage (read-only)
python ccleaner_cli.py snapshot                  # save a space snapshot (read-only)
python ccleaner_cli.py compare                   # diff the two latest snapshots
python ccleaner_cli.py explain "AI 模型"          # offline explanation of a rule
python ccleaner_cli.py health                    # 11-factor health score
python ccleaner_cli.py duplicates                # duplicate files (read-only)
python ccleaner_cli.py migrate-app <src> --drive D:
python ccleaner_cli.py inventory                # read-only system inventory (startup/programs/drivers/paths)
python ccleaner_cli.py inventory --sections drives,paths,startup --json --out report.md
```

Add `--json` to any command for structured output. Snapshots live in
`%LOCALAPPDATA%\CCleaner\snapshots` (override with `CCLEANER_SNAPSHOT_DIR`).

## Supported cleanup categories

> 58+ categories in total, grouped below (quick / deep / system-command cleanup).

**Quick cleanup (common, safe):** Windows temp files, Recycle Bin, Chrome/Edge/Firefox browser caches, Windows Update cache, prefetch files, thumbnail cache, Windows Error Reporting, DirectX shader cache, Delivery Optimization files.

**Deep cleanup (app / dev caches):** Windows logs & debug leftovers, memory dumps, Windows upgrade leftovers, Store cache, notification cache, WeChat/QQ caches (off by default to avoid accidental deletion), Office cache, OneDrive cache, Steam/Discord/Jianying/Thunder/WPS/PotPlayer/DingTalk caches, and dev caches for pip/npm/yarn/Maven/Gradle/conda/VS Code/Docker, as well as Brave/Opera/Vivaldi/Yandex browsers, Node/.NET NuGet/Go/Cargo/Python compile caches, NVIDIA/AMD shaders, Teams/Spotify/Adobe/Zoom/Baidu Netdisk/game-platform caches, and more.

**Full-disk leftover sweep (v3.1):** recursively scans user and system-log directories by extension (`.tmp/.bak/.old/.cache/.log/.etl` …), automatically skipping system-critical and personal-document folders, safely capturing stray temp/backup files scattered everywhere.

**System-level command cleanup (requires admin; high-risk items off by default):**

| Category | Description | Risk |
|----------|-------------|------|
| WinSxS component store | Dism removes superseded versions — often frees several GB (safe) | Low |
| System restore points | Deletes all volume shadow copies (large, but loses restore ability) | High (off) |
| Hibernation file | Disables hibernation and deletes `hiberfil.sys` (≈ RAM size) | High (off) |
| Windows.old leftover | Deletes the upgrade leftover folder | High (off) |

> System-level cleanup can only be scanned/executed when **running as administrator**; in non-admin mode it only prompts and never deletes.

## Safety mechanisms

**Three layers of protection — no accidental deletion:**

1. **Quarantine mode (default on)** — cleaned files are first moved to a quarantine area on a **non-system drive** (`X:\CCleaner_Quarantine`) rather than permanently deleted. Restore to the original path with one click from the **Recovery Vault** tab; manually **Purge permanently** only after you're sure. Real deletion happens only when quarantine mode is turned off.
2. **Pre-clean confirmation checklist** — before any real deletion, a dialog lists each category's file count and size, and indicates whether you're in quarantine or permanent-delete mode; you must confirm to continue.
3. **Hard-protection blacklist** — the following are **never** cleaned:
   - `C:\Windows\System32` and all subfolders
   - `C:\Windows\SysWOW64`
   - `C:\Program Files`, `C:\Program Files (x86)`
   - Windows core files (`.dll`, `.sys`, `.exe`, …)
   - Boot files (`bootmgr`, BCD, …)
   - Registry hives
   - Any file currently locked by a running process
   - Large files (>4 GB skipped by default, to avoid deleting VMs/ISOs/backups)

## Project structure

```
c-cleaner/
├── main.py            # Application entry point
├── gui.py             # CustomTkinter GUI
├── scanner.py         # Scan engine
├── cleaner.py         # Safe-cleanup engine
├── config.py          # Category / config management (58+ rules)
├── analyzer.py        # C-drive analysis (usage / large / dup / empty)
├── systemtools.py     # File migration & system helpers
├── quarantine.py      # Recovery vault / quarantine logic
├── report.py          # Report export
├── utils.py           # Utility functions
├── make_assets.py     # Brand icon generation (PNG → multi-size ICO)
├── build_exe.py       # PyInstaller build wrapper
├── requirements.txt   # Dependencies
├── app_icon.ico       # Bundled brand icon (multi-size)
├── app_icon.png       # Bundled brand icon (source)
└── README.md          # This file
```

## Building a standalone executable

```bash
python build_exe.py
# output: dist/CCleaner.exe
```

## Requirements

- Windows 10 / 11
- Python 3.8+
- Dependencies: see `requirements.txt` (`customtkinter`, `psutil`, `Pillow`, `darkdetect`, …)

## License

This project is provided as-is for personal/system maintenance use. Use at your own risk; review the pre-clean checklist before confirming any deletion.
