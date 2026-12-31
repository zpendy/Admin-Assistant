# -*- coding: utf-8 -*-
"""行政助手 - 本地 HTTP 服务与 API"""
import os
import json
import base64
import socket
import threading
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, quote

import db
import paths
from app_version import APP_NAME, APP_VERSION, APP_AUTHOR

BASE_DIR = paths.DATA_BASE
WEB_DIR = paths.res_path("web")

PORT = None
_httpd = None


def find_port(preferred=18321):
    """找一个可用端口"""
    for p in range(preferred, preferred + 50):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # 静默，不刷屏

    def finish(self):
        # 请求结束释放线程内复用的数据库连接，避免句柄累积
        try:
            db.release_thread_conn()
        except Exception:
            pass
        BaseHTTPRequestHandler.finish(self)

    def _send(self, status, body, content_type="application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, status=200):
        self._send(status, json.dumps(obj, ensure_ascii=False))

    def _body(self):
        length = int(self.headers.get("Content-Length", 0))
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        try:
            if path == "/":
                self._serve_file(os.path.join(WEB_DIR, "index.html"), "text/html; charset=utf-8")
            elif path == "/app.js":
                self._serve_file(os.path.join(WEB_DIR, "app.js"), "application/javascript; charset=utf-8")
            elif path == "/style.css":
                self._serve_file(os.path.join(WEB_DIR, "style.css"), "text/css; charset=utf-8")
            elif path == "/favicon.ico":
                self._serve_file(paths.res_path("assets", "ledger.ico"), "image/x-icon")
            elif path in ("/ledger.png", "/icon.png"):
                self._serve_file(paths.res_path("assets", "ledger.png"), "image/png")
            elif path == "/api/version":
                self._json({"name": APP_NAME, "version": APP_VERSION, "author": APP_AUTHOR})
            elif path == "/api/config":
                self._json({"auto_backup_on": db.get_config("auto_backup_on", "0") == "1",
                            "auto_backup_time": db.get_config("auto_backup_time", "09:00"),
                            "auto_backup_last": db.get_config("auto_backup_last", "")})
            elif path == "/api/meta":
                self._json(db.get_meta())
            elif path == "/api/calendar/popups":
                # v1.37：待在软件界面弹出的日历提醒（窗口打开时补弹，避免错过）
                self._json({"items": db.list_calendar_popups()})
            elif path == "/api/asset/rule":
                # v1.20：资产编码规则（卡片编号 + 资产编号各自的前缀/开始序号，含两个下一个编号）
                self._json(db.get_asset_rule())
            elif path == "/api/assets":
                # v1.16 资产管理：支持 status / keyword / deleted 过滤
                self._json({"assets": db.list_assets({k: v[0] for k, v in qs.items()})})
            elif path == "/api/asset":
                self._json({"asset": db.get_asset(int(qs.get("id", [0])[0]))})
            elif path == "/api/asset/next-no":
                # v1.20：按当前编码规则给出下一个卡片编号与资产编号，前端可手动更改
                rule = db.get_asset_rule()
                self._json({"card_no": rule["next_no"], "asset_no": rule["next_asset_no"]})
            elif path == "/api/records":
                filters = {k: v[0] for k, v in qs.items()}
                self._json({"records": db.list_records(filters)})
            elif path == "/api/trash":
                # 兼容旧前端的 records 字段；rules 为 v1.12 新增的周期付款/收款回收项
                self._json({"records": db.list_trash(), "rules": db.list_trash_rules()})
            elif path == "/api/batches":
                # v1.13：批量变更清单（名称 = 当时勾选记录的汇总金额）；v1.14 起只记录「已提交」
                self._json({"batches": db.list_status_batches()})
            elif path == "/api/saved-lists":
                # v1.14：已保存的筛选条件列表（页签）
                self._json({"lists": db.list_saved_lists()})
            elif path == "/api/stats":
                self._json({"db_size": db.db_size()})
            elif path == "/api/attachments":
                # v1.33：某条费用记录的附件列表
                self._json({"files": db.list_attachments(int(qs.get("record_id", [0])[0]))})
            elif path == "/api/attachments/download":
                # v1.33：下载附件（用原始文件名，中文名按 RFC 5987 编码）
                import attachments
                a = db.get_attachment(int(qs.get("id", [0])[0]))
                p = attachments.path_of(a["record_id"], a["stored"]) if a else None
                if not p:
                    self._json({"error": "附件不存在或文件已丢失"}, 404)
                    return
                with open(p, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(a["filename"]))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif path == "/api/op-logs":
                # v1.28：全模块操作日志（字段级），按筛选条件查询
                filters = {k: v[0] for k, v in qs.items()}
                self._json({"logs": db.list_op_logs(filters)})
            elif path == "/api/export":
                import exporter
                etype = qs.get("type", ["records"])[0]
                path_out = exporter.export(etype, {k: v[0] for k, v in qs.items()})
                with open(path_out, "rb") as f:
                    data = f.read()
                fname = quote(os.path.basename(path_out))  # v1.25：中文文件名需 URL 编码，否则 HTTP 头 latin-1 报错
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + fname)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif path == "/api/open-folder":
                import subprocess
                import backup
                # v1.24：备份目录跟随程序/数据所在目录，打包后不再指向临时解压目录
                folder = backup.BACKUP_DIR
                os.makedirs(folder, exist_ok=True)
                subprocess.Popen(["explorer", folder])
                self._json({"ok": True, "path": folder})
            else:
                self._json({"error": "not found"}, 404)
        except Exception as e:
            self._json({"error": str(e)}, 500)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            body = self._body()
            if path == "/api/config":
                # v1.24：保存通用配置（自动备份开关/时间），带输入校验
                on = bool(body.get("auto_backup_on"))
                t = str(body.get("auto_backup_time") or "09:00")
                try:
                    hh, mm = t.split(":")
                    if not (0 <= int(hh) <= 23 and 0 <= int(mm) <= 59):
                        raise ValueError
                    t = "%02d:%02d" % (int(hh), int(mm))
                except Exception:
                    self._json({"ok": False, "msg": "时间格式应为 HH:MM"}, 400)
                    return
                db.set_config("auto_backup_on", "1" if on else "0")
                db.set_config("auto_backup_time", t)
                self._json({"ok": True, "auto_backup_on": on, "auto_backup_time": t})
            elif path == "/api/asset/rule":
                # v1.20：保存资产编码规则（卡片编号与资产编号各自的前缀、开始序号），非法输入返回 400 + 具体原因
                try:
                    rule = db.save_asset_rule(body.get("prefix"), body.get("start_no"),
                                              body.get("asset_prefix"), body.get("asset_start_no"))
                    self._json({"ok": True, "rule": rule})
                except ValueError as e:
                    self._json({"ok": False, "error": str(e)}, 400)
            elif path == "/api/asset":
                # v1.16：新增/编辑资产。编号重复、状态非法等返回 400 + 具体原因
                try:
                    aid = db.save_asset(body, body.get("id"))
                    self._json({"id": aid, "ok": True})
                except ValueError as e:
                    self._json({"ok": False, "error": str(e)}, 400)
            elif path == "/api/asset/restore":
                ok, msg = db.restore_asset(int(body.get("id") or 0))
                self._json({"ok": ok, "msg": msg}, 200 if ok else 400)
            elif path == "/api/asset/purge":
                ok, msg = db.purge_asset(int(body.get("id") or 0))
                self._json({"ok": ok, "msg": msg}, 200 if ok else 400)
            elif path == "/api/records/pay-reminder":
                # v1.35：勾选记录批量设置/清除付款提醒日期（due_date 为空即清除）
                try:
                    changed, cleared = db.set_record_pay_reminder(
                        body.get("ids") or [], body.get("due_date") or "", body.get("ahead_days"))
                except ValueError as e:
                    self._json({"ok": False, "error": str(e)}, 400)
                    return
                self._json({"ok": True, "changed": changed, "cleared": cleared})
            elif path == "/api/records/pay-handled":
                # v1.35：看板点「处理」后不再提醒
                ok = db.mark_record_pay_handled(int(body.get("id") or 0), body.get("key") or "")
                self._json({"ok": ok})
            elif path == "/api/records":
                try:
                    rid = db.save_record(body, body.get("id"))
                except ValueError as e:
                    self._json({"ok": False, "error": str(e)}, 400)
                    return
                self._json({"id": rid, "ok": True})
            elif path == "/api/attachments/upload":
                # v1.33：上传单个附件（base64，服务端生成安全文件名）
                import attachments
                rid = int(body.get("record_id") or 0)
                if not db.get_record(rid):
                    self._json({"ok": False, "error": "记录不存在"}, 400)
                    return
                name = attachments.clean_filename(body.get("name"))
                try:
                    raw = base64.b64decode(body.get("data") or "")
                except Exception:
                    self._json({"ok": False, "error": "文件编码无效"}, 400)
                    return
                if not raw:
                    self._json({"ok": False, "error": "文件内容为空"}, 400)
                    return
                if len(raw) > attachments.MAX_FILE_SIZE:
                    self._json({"ok": False, "error": "单个附件不能超过 20MB"}, 400)
                    return
                stored, size = attachments.store(rid, name, raw)
                aid = db.add_attachment(rid, name, stored, size)
                self._json({"ok": True, "file": {"id": aid, "filename": name, "size": size}})
            elif path == "/api/attachments/open":
                # v1.33：用 Windows 系统默认程序打开附件（本地软件，服务端即本机）
                import attachments
                a = db.get_attachment(int(body.get("id") or 0))
                p = attachments.path_of(a["record_id"], a["stored"]) if a else None
                if not p:
                    self._json({"ok": False, "error": "附件不存在或文件已丢失"}, 400)
                    return
                try:
                    os.startfile(p)
                    self._json({"ok": True})
                except Exception as e:
                    self._json({"ok": False, "error": "打开失败：" + str(e)}, 500)
            elif path == "/api/attachments/locate":
                # v1.34：在资源管理器中打开附件所在目录并选中该文件（替代下载按钮）
                import attachments
                import subprocess
                a = db.get_attachment(int(body.get("id") or 0))
                if not a:
                    self._json({"ok": False, "error": "附件不存在"}, 400)
                    return
                p = attachments.path_of(a["record_id"], a["stored"])
                d = attachments.record_dir(a["record_id"])
                if not p and not os.path.isdir(d):
                    self._json({"ok": False, "error": "附件不存在或文件已丢失"}, 400)
                    return
                try:
                    if p:
                        subprocess.Popen(["explorer", "/select," + os.path.normpath(p)])
                        self._json({"ok": True, "path": os.path.normpath(d)})
                    else:
                        subprocess.Popen(["explorer", os.path.normpath(d)])
                        self._json({"ok": True, "path": os.path.normpath(d)})
                except Exception as e:
                    self._json({"ok": False, "error": "打开目录失败：" + str(e)}, 500)
            elif path == "/api/status":
                # make_list：仅「勾选批量变更」且目标为「已提交」时生成变更清单（后端二次校验）
                res = db.change_status_with_batch(body.get("ids", []), body.get("target"),
                                                  make_list=bool(body.get("make_list")))
                self._json({"changed": res["changed"], "batch": res["batch"],
                            "purged": res.get("purged", 0), "ok": True})
            elif path == "/api/saved-lists":
                # v1.14：保存当前筛选条件为命名列表 / 重命名列表
                if (body.get("action") or "add") == "rename":
                    n = db.rename_saved_list(int(body.get("id") or 0), body.get("name"))
                    self._json({"ok": True, "changed": n})
                else:
                    lid = db.add_saved_list(body.get("name"), body.get("filters") or {})
                    self._json({"ok": True, "id": lid})
            elif path == "/api/records/restore":
                ok, msg = db.restore_record(int(body.get("id") or 0))
                self._json({"ok": ok, "msg": msg})
            elif path == "/api/records/purge":
                ok, msg = db.purge_record(int(body.get("id") or 0))
                self._json({"ok": ok, "msg": msg})
            elif path in ("/api/trash/restore", "/api/trash/purge"):
                items = body.get("items")
                if not items and body.get("kind") and body.get("id"):
                    items = [body]              # 也兼容单条 {kind,id}
                n = (db.restore_trash_items(items) if path.endswith("/restore")
                     else db.purge_trash_items(items))
                self._json({"ok": True, "changed": n, "msg": "已处理 %d 项" % n})
            elif path == "/api/summary-word":
                db.save_summary_word(body.get("word", ""), int(body.get("category_id") or 0))
                self._json({"ok": True})
            elif path == "/api/summary-word/delete":
                n = db.delete_summary_words(body.get("ids") or [])
                self._json({"ok": True, "changed": n})
            elif path == "/api/reminder":
                rid = db.save_reminder(body, body.get("id"))
                self._json({"id": rid, "ok": True})
            elif path == "/api/receivable":
                rid = db.save_receivable(body, body.get("id"))
                self._json({"id": rid, "ok": True})
            elif path == "/api/calendar/reminder":
                # v1.37：新建/编辑日历提醒（日期时间严格校验，非法不保存）
                try:
                    res = db.save_calendar_reminder(body, body.get("id"))
                    self._json(res)
                except ValueError as e:
                    self._json({"ok": False, "error": str(e)}, 400)
            elif path == "/api/calendar/reminder/delete":
                ok = db.delete_calendar_reminder(int(body.get("id") or 0))
                self._json({"ok": ok})
            elif path == "/api/calendar/reminder/handle":
                ok = db.handle_calendar_reminder(int(body.get("id") or 0))
                self._json({"ok": ok})
            elif path == "/api/calendar/popup-shown":
                db.mark_calendar_popup_shown(int(body.get("id") or 0))
                self._json({"ok": True})
            elif path == "/api/receivable/receipt":
                # v1.36：收款处理窗口（实际收款日期+备注），保存后标记该期已收
                try:
                    res = db.save_receivable_receipt({
                        "rule_id": body.get("rule_id"),
                        "period_key": body.get("period_key"),
                        "received_date": body.get("received_date"),
                        "note": body.get("note"),
                        "due_date": body.get("due_date"),
                    })
                    self._json(res)
                except ValueError as e:
                    self._json({"ok": False, "error": str(e)}, 400)
            elif path in ("/api/reminder/handled", "/api/receivable/handled"):
                kind = "receivable" if "receivable" in path else "reminder"
                rid = int(body.get("id") or 0)
                key = (body.get("key") or "").strip()
                table = "reminders" if kind == "reminder" else "receivables"
                rem = db.query("SELECT * FROM %s WHERE id=? AND COALESCE(deleted_at,'')=''" % table, (rid,))
                if not rem:
                    self._json({"ok": False, "msg": "规则不存在"}, 404)
                else:
                    rem[0]["dates"] = (db.receivable_dates(rid) if kind == "receivable"
                                       else db.reminder_dates(rid))
                    if not key:
                        t = db.target_date(rem[0])
                        key = db.period_key(rem[0], t) if t else ""
                    if not key:
                        self._json({"ok": False, "msg": "无法确定周期"}, 400)
                    else:
                        if kind == "receivable":
                            db.set_receivable_notified(rid, key)
                        else:
                            db.set_reminder_notified(rid, key)
                        self._json({"ok": True, "key": key})
            elif path == "/api/backup":
                import backup
                path_out = backup.create_backup()
                self._json({"ok": True, "path": path_out})
            elif path == "/api/reset-data":
                # 数据初始化：先强制生成并校验完整备份，成功后才清空业务数据
                import backup
                import sqlite3
                if not body.get("confirm"):
                    self._json({"ok": False, "msg": "未确认，已取消初始化"}, 400)
                    return
                backup_path = backup.create_backup(tag="初始化前")
                if not os.path.exists(backup_path) or os.path.getsize(backup_path) < 1000:
                    self._json({"ok": False, "msg": "初始化前备份失败，已取消初始化"}, 500)
                    return
                try:
                    bc = sqlite3.connect(backup_path)
                    integrity = bc.execute("PRAGMA integrity_check").fetchone()[0]
                    bc.close()
                except Exception as e:
                    self._json({"ok": False, "msg": "备份校验失败，已取消初始化：" + str(e)}, 500)
                    return
                if integrity != "ok":
                    self._json({"ok": False, "msg": "备份完整性校验失败，已取消初始化"}, 500)
                    return
                try:
                    cleared = db.reset_business_data()
                except Exception as e:
                    self._json({"ok": False, "msg": "初始化失败：" + str(e) + "；备份仍在：" + backup_path}, 500)
                    return
                self._json({"ok": True, "backup": backup_path, "cleared": cleared})
            elif path == "/api/restore":
                import backup
                ok, msg = backup.restore(body.get("path", ""))
                self._json({"ok": ok, "msg": msg}, 200 if ok else 400)
            elif path == "/api/import-backup":
                # v1.24：导入备份文件（前端读文件转 base64 上传）
                import backup
                try:
                    raw = base64.b64decode(body.get("data", ""))
                except Exception:
                    self._json({"ok": False, "msg": "备份文件编码无效"}, 400)
                    return
                ok, msg = backup.import_backup_bytes(raw, body.get("filename", ""))
                self._json({"ok": ok, "msg": msg}, 200 if ok else 400)
            elif path == "/api/quit":
                self._json({"ok": True})
                threading.Thread(target=lambda: (db.connect().close(), os._exit(0)), daemon=True).start()
            else:
                self._json({"error": "not found"}, 404)
        except Exception as e:
            self._json({"error": str(e)}, 500)

    def do_DELETE(self):
        path = urlparse(self.path).path
        qs = parse_qs(urlparse(self.path).query)
        try:
            if path == "/api/asset":
                # v1.16：资产删除为软删除，可在资产页「显示已删除」里恢复或彻底删除
                ok, msg = db.trash_asset(int(qs.get("id", [0])[0]))
                self._json({"ok": ok, "msg": msg}, 200 if ok else 400)
            elif path == "/api/records":
                ok, msg = db.delete_record(int(qs.get("id", [0])[0]))
                self._json({"ok": ok, "msg": msg}, 200 if ok else 400)
            elif path == "/api/batches":
                # v1.13：删除清单本身（明细级联删除），不影响费用记录
                n = db.delete_status_batch(int(qs.get("id", [0])[0]))
                self._json({"ok": True, "changed": n})
            elif path == "/api/saved-lists":
                # v1.14：删除命名列表（只删保存的条件）
                n = db.delete_saved_list(int(qs.get("id", [0])[0]))
                self._json({"ok": True, "changed": n})
            elif path == "/api/summary-word":
                db.delete_summary_word(int(qs.get("id", [0])[0]))
                self._json({"ok": True})
            elif path == "/api/op-logs":
                # v1.28：清空全部操作日志
                db.clear_op_logs()
                self._json({"ok": True})
            elif path == "/api/attachments":
                # v1.34：删除附件（元数据 + 磁盘文件）；报销结束状态禁止删除
                import attachments
                try:
                    ok, rid, stored, name = db.delete_attachment(int(qs.get("id", [0])[0]))
                except ValueError as e:
                    self._json({"ok": False, "error": str(e)}, 400)
                    return
                if not ok:
                    self._json({"ok": False, "error": "附件不存在"}, 400)
                    return
                if stored:
                    attachments.remove_file(rid, stored)
                self._json({"ok": True, "filename": name})
            elif path == "/api/reminder":
                # v1.12：删除改为移入回收站（软删除），可在回收站恢复或彻底清除
                ok, msg = db.trash_rule("reminder", int(qs.get("id", [0])[0]))
                self._json({"ok": ok, "msg": msg}, 200 if ok else 400)
            elif path == "/api/receivable":
                ok, msg = db.trash_rule("receivable", int(qs.get("id", [0])[0]))
                self._json({"ok": ok, "msg": msg}, 200 if ok else 400)
            else:
                self._json({"error": "not found"}, 404)
        except Exception as e:
            self._json({"error": str(e)}, 500)

    def _serve_file(self, path, content_type):
        if not os.path.exists(path):
            self._send(404, "not found", "text/plain; charset=utf-8")
            return
        with open(path, "rb") as f:
            data = f.read()
        self._send(200, data, content_type)


def start():
    """启动服务，返回访问 URL"""
    global PORT, _httpd
    db.init_db()
    PORT = find_port()
    _httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    t = threading.Thread(target=_httpd.serve_forever, daemon=True)
    t.start()
    return "http://127.0.0.1:%d" % PORT


def stop():
    global _httpd
    if _httpd:
        try:
            _httpd.shutdown()
        except Exception:
            pass


if __name__ == "__main__":
    url = start()
    print("服务已启动:", url)
    webbrowser.open(url)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        stop()
