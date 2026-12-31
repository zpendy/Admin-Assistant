# Admin Assistant（行政助手）

> Windows 本地桌面工具 · 行政费用台账 / 报销与资产管理
> 作者：zpendy制作 · 当前版本：v1.37

## 简介

「行政助手」是一款**完全离线**的 Windows 本地桌面软件，面向行政人员记录日常费用、跟踪报销进度、管理固定资产。所有数据保存在软件同目录下的 `data\` 文件夹中，不联网、不上传云端；以托盘常驻 + 开机自启方式运行，界面基于 WebView2。

技术栈：Python 3.13 + SQLite(WAL) + 本地 HTTP API + 原生 JS/HTML/CSS 前端 + pywebview(WebView2) + pystray + PyInstaller 单文件打包。

## 主要功能

- **费用记录**：费用发生日期、费用类别、费用摘要、金额、收款公司、明细、备注；报销状态机（待报销 / 已提交 / 待回票 / 报销结束），支持状态回退与批量变更清单。
- **编辑权限**：仅「待报销」「待回票」可编辑全部字段；其它状态只允许变更状态，备注随时可编辑；后端同样校验。
- **附件**：上传（支持中文名，单个 ≤20MB）、点击文件名用系统默认程序打开、打开所在目录；「报销结束」状态禁止删除附件。
- **付款提醒（v1.35）**：勾选多条费用记录批量设置应付日期与提前天数，列表新增「付款提醒」列；看板独立折叠块 + 托盘气泡 + 角标计数，点「处理」后不再提醒；报销结束自动清除。
- **收款处理（v1.36）**：看板收款待办点「收款处理」，填写实际收款日期与备注后再标记已收；「收款」页签展示已收款记录，可对历史已收期次补录或修改。
- **日历提醒（v1.37）**：月历视图，点击任意日期弹出「当天提醒」窗口并设置提醒（内容、日期、可选时间与备注）；到点弹托盘气泡与软件界面弹窗，可处理或稍后。日历同时汇总周期付款、收款、合同到期与记录付款提醒，看板角标与折叠块同步展示。
- **操作日志**：全模块字段级变更记录（由什么改成什么 + 时间），并内嵌在每条记录的「变更记录」里，默认折叠、可点开。
- **看板**：周期付款 / 收款为重要提醒常显；其余待办按状态独立折叠；合同到期提醒独立折叠。
- **资产管理**：固定资产台账、编码规则设置、批量导入、筛选与删除限制。
- **报表与导出**：饼图 / 柱状图 / 趋势图，按状态、日期、类别、摘要、金额聚合；Excel 导入导出、全部记录与状态筛选。
- **数据安全**：回收站（软删除）、数据初始化、手动/自动备份与导入备份（`.db` + 同名 `_附件.zip`）。

## 本仓库内容

| 文件 | 说明 |
| --- | --- |
| `README.md` | 项目介绍（本文件） |
| `使用说明.txt` | 完整使用说明与版本更新记录 |
| `启动台账.bat` | Windows 启动脚本（带 `--no-autostart`） |
| `行政助手_v1.37.exe` | Windows 可执行文件（v1.37，约 22MB） |
| `src/` | 完整源码（19 个文件），供协作改进 |

**不含** `data\` 及任何业务数据（费用记录、资产、附件、操作日志）；exe 为纯软件本体，下载后首次启动会自动创建全新的空库；`src/` 同样不含任何真实数据。

## 快速开始（Windows）

1. 下载/克隆本仓库，`行政助手_v1.37.exe`、`启动台账.bat`、`使用说明.txt` 已在同一目录。
2. 双击 `启动台账.bat`（已带 `--no-autostart`，不会改写开机自启），或直接双击 exe。
3. 首次启动会自动在同级 `data\` 下创建全新的空库 `ledger.db`，可直接录入数据。
4. 托盘图标可打开界面 / 退出；`--silent` 为开机自启静默启动参数。

## 数据说明

- 数据目录：`data\ledger.db`、`data\attachments\<记录编号>\`、`data\runtime.log`。
- **附件不在 .db 内**：软件内备份会同时生成同名 `ledger_xxx_附件.zip`，两者需一起保存；手动迁移数据时请把 `attachments` 目录一并复制。
- 执行「数据初始化」会清空全部业务数据与附件文件，请先备份。
- 程序带全局单实例锁，同一时间只能运行一个副本；主版与副本不能同时运行。

## 协作改进（从源码构建）

`src/` 是完整源码，欢迎 fork / 提 PR：

| 路径 | 作用 |
| --- | --- |
| `src/main.py` | 入口：单实例锁、托盘、开机自启、提醒调度 |
| `src/server.py` | 本地 HTTP API 路由（`/api/...`） |
| `src/db.py` | SQLite 建表、业务读写、操作日志、按状态的编辑校验 |
| `src/attachments.py` · `backup.py` · `exporter.py` · `import_assets_xls.py` | 附件、备份恢复、Excel 导出、资产导入 |
| `src/web/` | 前端 `index.html` / `app.js` / `style.css`（原生 JS，无构建步骤） |
| `src/assets/` | 图标与图标生成脚本 `gen_icon.py` |
| `src/build.spec` · `version_info.txt` | PyInstaller 打包配置与 exe 版本资源 |
| `src/app_version.py` | 版本号唯一来源，改版本时同步 `version_info.txt` |

**环境**：Python 3.13，并安装 `pip install pyinstaller pywebview pystray pillow openpyxl pythonnet`；本机需已装 WebView2 Runtime。

**直接跑源码**：`cd src && python main.py`。源码模式下数据与 `web/` 都从 `src/` 读取，会在 `src/data/` 自动建空库。启动参数：`--silent`（静默/开机自启）、`--no-autostart`（不改写开机自启）。

**打包 exe**：`cd src && python -m PyInstaller build.spec --noconfirm --clean`，产物为 `src/dist/行政助手.exe`。

`src/.gitignore` 已排除 `data/`、`backups/`、`dist/`、`build/`、`__pycache__/`、`*.db`、`*.exe`；**请勿把真实业务数据或备份提交进仓库**。

## 分支与改代码流程

| 分支 | 用途 |
| --- | --- |
| `main` | 稳定可发布版，始终对应当前发布的 exe；不直接在上面改代码 |
| `dev` | 日常开发集成分支，改动先合并到这里 |
| `feature/xxx`、`fix/xxx` | 从 `dev` 切出的功能/修复分支，改完提 PR 回 `dev` |

**改代码步骤**

1. `git clone https://github.com/zpendy/Admin-Assistant.git && cd Admin-Assistant`
2. `git checkout dev`，再切自己的分支：`git checkout -b feature/简短描述`
3. 改 `src/` 下的代码；前端 `src/web/` 是原生 JS 无需构建，后端可 `cd src && python main.py` 直接自测
4. `git add -A && git commit -m "改动说明"`，然后 `git push -u origin feature/简短描述`
5. 在 GitHub 提 PR 合回 `dev`；验证通过后再由 `dev` 合并到 `main`
6. 发版：同步 `src/app_version.py` 与 `src/version_info.txt` 的版本号 → 用 `build.spec` 打新 exe → 更新根目录 exe 与 `使用说明.txt` → 在 `main` 上打 tag（如 `v1.37`）

**约定**

- 版本号唯一来源是 `src/app_version.py`（`/api/version` 从这里读）；`src/version_info.txt` 只影响 exe 资源版本，两者必须同步。
- 根目录 `.gitignore` 与 `src/.gitignore` 已排除数据、备份与构建产物，**不要提交 `data\`、`backups\` 或任何 .db / .zip**；本地 `dev` 工作区已含该忽略规则，clone 后直接可用。
- 根目录 exe 对应 `main` 当前版本；`dev` 上的源码可能领先于 exe，属正常状态。
- 软件本身有全局单实例锁、开机自启自检逻辑（见 `src/main.py`），调试时可用 `--no-autostart` 避免改写注册表。

## 备注

软件为本地单机工具，不提供云同步与多用户协作；换电脑使用时只需拷贝 exe 与 `data\` 目录（需已安装 WebView2 Runtime）。
