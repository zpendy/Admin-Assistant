# -*- coding: utf-8 -*-
"""行政助手 - 主程序（托盘 + 窗口 + 提醒 + 自启 + 资源监控）"""
import os
import sys
import time
import threading
import subprocess
import traceback
from datetime import datetime, timedelta

import db
import server
import paths
from paths import FROZEN

from app_version import APP_NAME, APP_VERSION, APP_AUTHOR
BASE_DIR = paths.DATA_BASE

# 资源阈值
MEM_LIMIT_MB = 150
DB_LIMIT_MB = 50
CHECK_INTERVAL = 60          # 付款检查间隔（秒）
STARTUP_DELAY = 30           # 开机延迟启动（秒）
ALERT_COOLDOWN = 3600        # 同类提醒冷却（秒）

_last_alert = {}
_window = None                 # WebView2 原生窗口（pywebview.Window）
_icon = None
_url = None
_instance_mutex = None
_shutting_down = False         # 退出中：closing 事件据此允许真正销毁
_silent = "--silent" in sys.argv
_no_autostart = "--no-autostart" in sys.argv


def acquire_single_instance():
    """Windows 命名互斥锁：同一台机器只允许一个台账实例。
    返回 False 表示已有实例在运行，新实例应直接退出。"""
    global _instance_mutex
    if not FROZEN:
        return True
    try:
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.SetLastError(0)
        handle = kernel32.CreateMutexW(None, True, "LedgerAdmin_SingleInstance_v1")
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            if handle:
                kernel32.CloseHandle(handle)
            return False
        _instance_mutex = handle
        return True
    except Exception:
        return True


def runtime_log(msg):
    """v1.27：写运行日志到 data/runtime.log（追加，限 200KB 防膨胀）。
    全程吞异常，日志写失败绝不影响主流程。"""
    try:
        import os as _os
        folder = paths.data_path("data")
        _os.makedirs(folder, exist_ok=True)
        path = _os.path.join(folder, "runtime.log")
        try:
            if _os.path.getsize(path) > 200 * 1024:
                with open(path, "w", encoding="utf-8") as _f:
                    _f.write("(日志已截断)\n")
        except Exception:
            pass
        line = "[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
        with open(path, "a", encoding="utf-8") as _f:
            _f.write(line)
    except Exception:
        pass


def process_mem_mb():
    """当前进程内存占用（MB），Windows 用 ctypes 读working set"""
    try:
        import ctypes
        from ctypes import wintypes
        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(pmc)
        h = ctypes.windll.kernel32.GetCurrentProcess()
        if ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
            return pmc.WorkingSetSize / 1024.0 / 1024.0
    except Exception:
        pass
    return 0.0


def notify(title, message):
    """托盘气泡通知，带同类冷却"""
    key = title
    now = time.time()
    if now - _last_alert.get(key, 0) < ALERT_COOLDOWN:
        return
    _last_alert[key] = now
    try:
        if _icon and _icon.visible:
            _icon.notify(message, title)
        else:
            subprocess.Popen(["powershell", "-NoProfile", "-Command",
                              'Add-Type -AssemblyName System.Windows.Forms;'
                              '$n=New-Object System.Windows.Forms.NotifyIcon;'
                              '$n.Icon=[System.Drawing.SystemIcons]::Information;'
                              '$n.Visible=$true;'
                              '$n.ShowBalloonTip(5000,%s,%s,[System.Windows.Forms.ToolTipIcon]::Info);'
                              'Start-Sleep -Seconds 6;$n.Dispose()' %
                              (_psq(title), _psq(message))],
                             creationflags=0x08000000)
    except Exception:
        pass


def _psq(s):
    return '"' + str(s).replace('"', '`"').replace("'", "''") + '"'


# ---------- 开机自启 ----------
def _exe_command():
    """生成开机自启命令"""
    if getattr(sys, "frozen", False):
        exe = sys.executable
        return '"%s" --silent' % exe, exe
    python = sys.executable
    script = os.path.join(BASE_DIR, "main.py")
    return '"%s" "%s" --silent' % (python, script), python


def install_autostart():
    """写注册表 Run 项"""
    try:
        import winreg
        cmd, _ = _exe_command()
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run",
                             0, winreg.KEY_SET_VALUE)
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
        winreg.CloseKey(key)
        return True
    except Exception:
        return False


def uninstall_autostart():
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run",
                             0, winreg.KEY_SET_VALUE)
        winreg.DeleteValue(key, APP_NAME)
        winreg.CloseKey(key)
        return True
    except Exception:
        return False


def is_autostart():
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run")
        winreg.QueryValueEx(key, APP_NAME)
        winreg.CloseKey(key)
        return True
    except Exception:
        return False


def autostart_command():
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run")
        v, _ = winreg.QueryValueEx(key, APP_NAME)
        winreg.CloseKey(key)
        return str(v or "")
    except Exception:
        return ""


def ensure_autostart_current():
    """开机自启若仍指向旧版本 exe，自动更新为当前版本。"""
    if not getattr(sys, "frozen", False):
        return False
    old = autostart_command()
    # 安装目录仍沿用旧名 D:\行政费用台账\，兼容新旧两种命令字符串
    if not old or (APP_NAME not in old and "行政费用台账" not in old):
        return False
    cmd, exe = _exe_command()
    if exe.lower() in old.lower():
        return False
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run",
                             0, winreg.KEY_SET_VALUE)
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
        winreg.CloseKey(key)
        return True
    except Exception:
        return False


# ---------- 提醒检查 ----------
def period_key(rem, target):
    """周期唯一标识（委托 db 层，支持 specific 设定日期）"""
    return db.period_key(rem, target)


def target_date(rem, today):
    """计算下一个目标付款日期（委托 db 层，支持 specific 设定日期）"""
    return db.target_date(rem, today)


def _check_rule_bubbles(today):
    """周期付款 / 收款气泡：只在「提前天数」提醒窗口内、且尚未处理时弹一次。
    弹泡标记与「已处理」标记分开，避免托盘弹泡把看板待办提前吃掉。"""
    rules = (
        ("reminder", "reminders", db.reminder_dates, db.set_reminder_bubbled),
        ("receivable", "receivables", db.receivable_dates, db.set_receivable_bubbled),
    )
    for kind, table, dates_fn, bubble_fn in rules:
        for rem in db.query("SELECT * FROM %s WHERE enabled=1 AND COALESCE(deleted_at,'')=''" % table):
            if rem["cycle_type"] == "dates":
                rem["dates"] = dates_fn(rem["id"])
            for item in db.due_items(rem, today, date_rows=rem.get("dates")):
                if item["expired"] or item["notified"] or item["bubbled"] or not item["in_window"]:
                    continue
                dt = datetime.strptime(item["date"], "%Y-%m-%d").date()
                bubble_fn(rem["id"], item["key"])
                amt = " · ¥%.2f" % item["amount"] if item["amount"] else ""
                if kind == "receivable":
                    who = (" · 付款方：" + rem["payer"]) if rem.get("payer") else ""
                    notify("收款提醒 · " + rem["name"],
                           "%s 该收款了（%s%s）%s" % (rem["name"], dt.strftime("%m月%d日"), amt, who))
                else:
                    notify("付款提醒 · " + rem["name"],
                           "%s %s该付款了（%s%s）" % (rem["name"], dt.strftime("%Y年%m月"),
                                                   dt.strftime("%m月%d日"), amt))


def _check_contract_bubbles(today):
    """合同到期提醒：进入「到期提前天数」窗口后弹一次，到期日变化后可再提醒。"""
    for kind, table in (("reminder", "reminders"), ("receivable", "receivables")):
        for r in db.query("SELECT * FROM %s WHERE enabled=1 AND COALESCE(deleted_at,'')=''" % table):
            ce = (r.get("contract_end") or "").strip()
            if not ce:
                continue
            try:
                dt = datetime.strptime(ce, "%Y-%m-%d").date()
            except ValueError:
                continue
            ahead = int(r.get("contract_ahead_days") or 0)
            left = (dt - today.date()).days
            if left < 0 or left > ahead:
                continue
            key = "contract-" + ce
            if (r.get("contract_notified") or "") == key:
                continue
            db.set_contract_notified(kind, r["id"], key)
            tail = "今天到期" if left == 0 else ("还有 %d 天到期" % left)
            notify("合同到期提醒 · " + r["name"],
                   "%s 合同有效期至 %s，%s，请确认续签或收尾" % (r["name"], ce, tail))


def _check_record_pay_bubbles(today):
    """v1.35：费用记录的付款提醒日期进入提前窗口后弹一次托盘气泡。
    日期或提前天数改动会生成新 key，可重新提醒；点看板「处理」后不再提醒。"""
    for it in db.record_pay_due_items(today):
        if not it["in_window"] or it["notified"] or it["handled"]:
            continue
        db.set_record_pay_notified(it["id"], it["key"])
        amt = " · ¥%.2f" % it["amount"] if it["amount"] else ""
        tail = "今天到期" if it["left"] == 0 else ("还有 %d 天到期" % it["left"])
        notify("付款提醒 · " + it["summary"],
               "%s 应在 %s 付款（%s%s）" % (it["summary"], it["pay_due_date"], tail, amt))


def _check_calendar_bubbles(now_dt):
    """v1.37：日历提醒到点弹托盘气泡；窗口可见时同步在界面弹窗，
    否则保留 popup_pending，等窗口打开时前端补弹，避免错过。"""
    import json
    for it in db.due_calendar_reminders(now_dt):
        db.mark_calendar_notified(it["id"])
        tail = "（已逾期）" if it.get("overdue") else ""
        notify("日历提醒 · %s（%s）" % (it["title"], it["remind_date"]),
               "%s %s%s%s" % (it["remind_date"], it.get("remind_time") or "按天提醒",
                              tail, (" · " + it["note"]) if it.get("note") else ""))
        try:
            import ctypes
            hwnd = ctypes.windll.user32.FindWindowW(None, APP_NAME)
            if _window is not None and hwnd and ctypes.windll.user32.IsWindowVisible(hwnd):
                payload = json.dumps([dict(it)], ensure_ascii=False, default=str)
                _window.evaluate_js(
                    "window.CalendarReminder && CalendarReminder.onServerPopup(%s)" % payload)
                db.mark_calendar_popup_shown(it["id"])
        except Exception:
            pass


def check_reminders():
    """每 60 秒检查一次到期的付款 / 收款 / 合同到期 / 记录级付款 / 日历提醒"""
    while True:
        try:
            today = datetime.now()
            _check_rule_bubbles(today)
            _check_contract_bubbles(today)
            _check_record_pay_bubbles(today)
            _check_calendar_bubbles(today)
        except Exception:
            traceback.print_exc()
        time.sleep(CHECK_INTERVAL)


def check_resources():
    """资源阈值监控"""
    while True:
        try:
            mem = process_mem_mb()
            if mem > MEM_LIMIT_MB:
                notify("资源预警", "内存占用 %.0fMB 超过 %dMB 上限，建议重启程序" % (mem, MEM_LIMIT_MB))
            size_mb = db.db_size() / 1024.0 / 1024.0
            if size_mb > DB_LIMIT_MB:
                notify("资源预警", "数据库 %.1fMB 超过 %dMB，建议归档旧记录" % (size_mb, DB_LIMIT_MB))
        except Exception:
            pass
        time.sleep(CHECK_INTERVAL * 5)


def auto_backup_loop():
    """v1.24 每天定时自动备份：到设定时间且当天未备份过则执行一次。
    每 30 秒检查一次；软件未运行时不补做（在界面显示上次备份日期）。"""
    while True:
        try:
            if db.get_config("auto_backup_on", "0") == "1":
                now = datetime.now()
                target = str(db.get_config("auto_backup_time", "09:00"))
                today = now.strftime("%Y-%m-%d")
                last = str(db.get_config("auto_backup_last", ""))
                if now.strftime("%H:%M") >= target and last != today:
                    import backup
                    path_out = backup.create_backup()
                    db.set_config("auto_backup_last", today)
                    notify(APP_NAME, "已自动备份：" + os.path.basename(path_out))
        except Exception:
            pass
        time.sleep(30)


# ---------- 窗口（WebView2 原生窗口，pywebview） ----------
def create_window():
    """创建 WebView2 原生窗口：无地址栏、非 Edge 浏览器进程，属于本程序自身窗口。
    点「×」时由 closing 事件拦截为隐藏，窗口对象常驻，托盘可瞬时显示。"""
    global _window
    import webview
    _window = webview.create_window(APP_NAME, _url, width=1180, height=800,
                                    resizable=True, min_size=(900, 600))

    def on_closing():
        # 退出时允许真正销毁；否则一律隐藏到托盘（不关闭窗口对象）
        if _shutting_down:
            return True
        try:
            _window.hide()
        except Exception:
            pass
        return False  # 阻止销毁

    _window.events.closing += on_closing
    return _window


def open_window(force_show=False):
    """显示台账窗口（托盘点击 / 启动）。WebView2 窗口常驻，直接 show 即可。"""
    if _window is None:
        return
    try:
        if force_show:
            _window.show()
        else:
            # 托盘单击：可见则隐藏，隐藏则显示
            import ctypes
            hwnd = ctypes.windll.user32.FindWindowW(None, APP_NAME)
            if hwnd and ctypes.windll.user32.IsWindowVisible(hwnd):
                _window.hide()
            else:
                _window.show()
    except Exception:
        pass


def close_all_windows():
    """退出时销毁 WebView2 窗口，触发 webview.start() 返回。"""
    if _window is not None:
        try:
            _window.destroy()
        except Exception:
            pass


# ---------- 托盘 ----------
def make_icon_image():
    """蓝金正式图标（assets/ledger.png）；资源缺失时回退到简易画法，保证托盘永远能起来。"""
    from PIL import Image, ImageDraw
    try:
        p = paths.res_path("assets", "ledger.png")
        if os.path.isfile(p):
            img = Image.open(p).convert("RGBA")
            return img.resize((64, 64), Image.LANCZOS)
    except Exception:
        pass
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 4, 60, 60), radius=12, fill=(37, 99, 235, 255))
    d.rectangle((16, 18, 48, 24), fill=(255, 255, 255, 255))
    d.rectangle((16, 30, 48, 36), fill=(255, 255, 255, 255))
    d.rectangle((16, 42, 38, 48), fill=(255, 255, 255, 255))
    return img


def show_about():
    """托盘「关于」：不受提醒冷却限制，直接弹气泡显示版本与作者。"""
    try:
        if _icon and _icon.visible:
            _icon.notify(
                "行政助手 %s\n作者：%s\n本地存储 · 数据不联网" % (APP_VERSION, APP_AUTHOR),
                "关于 行政助手")
    except Exception:
        pass


def build_menu():
    import pystray
    return pystray.Menu(
        pystray.MenuItem("打开行政助手", lambda icon, item: threading.Thread(target=open_window, daemon=True).start(), default=True),
        pystray.MenuItem("立即备份", lambda icon, item: backup_now()),
        pystray.MenuItem("打开备份目录", lambda icon, item: open_backups()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("开机自启", lambda icon, item: toggle_autostart(), checked=lambda item: is_autostart()),
        pystray.MenuItem("关于 %s" % APP_NAME, lambda icon, item: show_about()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出", lambda icon, item: quit_app(icon)),
    )


def quit_app(icon):
    """退出：先标记关闭中（允许 closing 事件销毁窗口），停托盘，销毁窗口结束主循环。"""
    global _shutting_down
    runtime_log("退出：用户通过托盘主动退出")
    _shutting_down = True
    try:
        icon.stop()
    except Exception:
        pass
    close_all_windows()


def backup_now():
    try:
        import backup
        backup.create_backup()
        notify(APP_NAME, "备份已完成")
    except Exception as e:
        notify(APP_NAME, "备份失败：" + str(e))


def open_backups():
    folder = os.path.join(BASE_DIR, "backups")
    os.makedirs(folder, exist_ok=True)
    subprocess.Popen(["explorer", folder])


def toggle_autostart():
    if is_autostart():
        uninstall_autostart()
        notify(APP_NAME, "已关闭开机自启")
    else:
        install_autostart()
        notify(APP_NAME, "已开启开机自启")


def create_icon():
    import pystray
    tip = "%s %s · %s" % (APP_NAME, APP_VERSION, APP_AUTHOR)
    return pystray.Icon(APP_NAME, make_icon_image(), tip, menu=build_menu())


# ---------- 入口 ----------
def main():
    global _icon, _url, _shutting_down
    runtime_log("=== 启动 %s（frozen=%s, silent=%s, pid=%s）===" %
                (APP_VERSION, FROZEN, _silent, os.getpid()))
    if not acquire_single_instance():
        # 已有实例在运行：唤起已有窗口后退出，避免双托盘、双提醒和并发写库
        runtime_log("已有实例在运行，唤起其窗口后退出本次启动")
        try:
            import ctypes
            u = ctypes.windll.user32
            hwnd = u.FindWindowW(None, APP_NAME)
            if hwnd:
                u.ShowWindow(hwnd, 9)   # SW_RESTORE
                u.SetForegroundWindow(hwnd)
        except Exception:
            pass
        return
    if _silent:
        time.sleep(STARTUP_DELAY)  # 开机延迟，避开开机高峰

    try:
        db.init_db()
        _url = server.start()
        runtime_log("服务已启动：%s" % _url)

        if FROZEN and not _no_autostart:
            if not is_autostart():
                install_autostart()
            else:
                ensure_autostart_current()

        # 创建 WebView2 原生窗口（含 closing 拦截），silent 开机场景已延迟 30 秒
        create_window()

        threading.Thread(target=check_reminders, daemon=True).start()
        threading.Thread(target=check_resources, daemon=True).start()
        threading.Thread(target=auto_backup_loop, daemon=True).start()

        _icon = create_icon()
        threading.Thread(target=_icon.run, daemon=True).start()  # 托盘在线程运行

        import webview
        # v1.27：webview.start() 返回即代表窗口消息循环结束。正常仅用户点托盘退出；
        # 若非主动退出（窗口意外销毁/WebView2 异常关闭），尝试重建窗口恢复，避免软件"自动退出"。
        recover = 0
        while True:
            runtime_log("进入窗口消息循环（第 %d 次）" % (recover + 1))
            try:
                webview.start()  # 阻塞主线程：WebView2 窗口消息循环
            except Exception as e:
                runtime_log("窗口消息循环异常：%r" % (e,))

            if _shutting_down:
                runtime_log("消息循环结束：用户主动退出")
                break

            # 非主动退出：窗口意外关闭。尝试重建，最多 3 次，避免死循环空转。
            runtime_log("警告：窗口意外结束（非主动退出），尝试恢复 %d/3" % (recover + 1))
            recover += 1
            if recover > 3:
                runtime_log("恢复次数用尽，程序将退出。请查看 data/runtime.log 排查。")
                break
            try:
                time.sleep(1.5)
                create_window()  # 重建窗口对象后重新进入消息循环
                runtime_log("窗口已重建，重新进入消息循环")
            except Exception as e:
                runtime_log("重建窗口失败：%r" % (e,))
                break

        try:
            server.stop()
        except Exception:
            pass
        runtime_log("=== 进程结束 ===")
    except Exception as e:
        runtime_log("严重异常：%r" % (e,))
        try:
            traceback.print_exc()
        except Exception:
            pass


if __name__ == "__main__":
    main()
