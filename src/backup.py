# -*- coding: utf-8 -*-
"""行政助手 - 备份与恢复（自动轮换，最多保留10份）"""
import os
import shutil
import tempfile
from datetime import datetime
import db
import paths

BASE_DIR = paths.DATA_BASE
BACKUP_DIR = paths.data_path("backups")
MAX_BACKUPS = 10


def _list_backups():
    if not os.path.exists(BACKUP_DIR):
        return []
    files = [f for f in os.listdir(BACKUP_DIR) if f.startswith("ledger_") and f.endswith(".db")]
    files.sort(reverse=True)
    return files


def create_backup(tag=""):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    # WAL 模式下先 checkpoint，保证备份数据完整
    try:
        conn = db.connect()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.close()
    except Exception:
        pass
    suffix = ("_" + str(tag).replace("/", "").replace("\\", "")) if tag else ""
    name = "ledger_%s%s.db" % (datetime.now().strftime("%Y%m%d_%H%M%S"), suffix)
    dest = os.path.join(BACKUP_DIR, name)
    shutil.copy2(db.DB_PATH, dest)
    # v1.33：附件目录随 .db 一起打包成同名 _附件.zip（无附件时不生成）
    try:
        import attachments
        attachments.zip_all(_attach_zip(name))
    except Exception:
        pass
    files = _list_backups()
    while len(files) > MAX_BACKUPS:
        old = files.pop()
        os.remove(os.path.join(BACKUP_DIR, old))
        zp = _attach_zip(old)
        if os.path.exists(zp):
            os.remove(zp)
    return dest


def _attach_zip(dbname):
    return os.path.join(BACKUP_DIR, dbname[:-3] + "_附件.zip")


def restore(src):
    try:
        import sqlite3
        conn = sqlite3.connect(src)
        ok = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='records'").fetchone()
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        conn.close()
        if not ok:
            return False, "不是有效的台账数据库文件"
        if integrity != "ok":
            return False, "备份文件完整性校验失败：" + str(integrity)
        # 恢复前先自动备份当前数据，避免误导入不可回退
        create_backup()
        # 关闭本进程可能持有的数据库连接，避免旧 WAL 覆盖新库
        try:
            db.release_thread_conn()
        except Exception:
            pass
        shutil.copy2(src, db.DB_PATH)
        # v1.33：若存在同名附件包，一并恢复附件文件
        zp = os.path.splitext(src)[0] + "_附件.zip"
        if os.path.exists(zp):
            try:
                import attachments
                attachments.unzip_all(zp)
            except Exception:
                pass
        # 清掉残留的 WAL/SHM，防止与恢复后的库不一致
        for ext in ("-wal", "-shm"):
            p = db.DB_PATH + ext
            if os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass
        return True, "数据已恢复（恢复前已自动备份当前数据）"
    except Exception as e:
        return False, str(e)


def import_backup_bytes(data, filename="backup.db"):
    """从上传的字节内容导入备份：先存临时文件校验，再走标准恢复流程。"""
    if not data:
        return False, "备份文件为空"
    if len(data) > 200 * 1024 * 1024:
        return False, "备份文件超过 200MB，拒绝导入"
    fd, tmp = tempfile.mkstemp(prefix="ledger_import_", suffix=".db")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        # 文件名仅用于提示，不参与路径拼接
        return restore(tmp)
    except Exception as e:
        return False, str(e)
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


if __name__ == "__main__":
    print(create_backup())
