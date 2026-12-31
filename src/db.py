# -*- coding: utf-8 -*-
"""行政助手 - 数据层（SQLite）"""
import os
import json
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta
import paths

BASE_DIR = paths.DATA_BASE
DATA_DIR = paths.data_path("data")
DB_PATH = paths.data_path("data", "ledger.db")

CATEGORIES = [
    "房租", "物业费", "水费", "电费",
    "办公费", "桶装水", "快递费", "通讯费", "交通费",
    "福利费", "误餐费", "劳动保护费", "劳务费",
    "业务招待费", "汽油费", "修理费", "装修费", "保险费", "低值易耗品",
    "其他",
]

STATUS = {
    "pending": "待报销",
    "submitted": "已提交",
    "awaiting_invoice": "待回票",
    "done": "报销结束",
}

# v1.16 资产管理：状态与固定资产明细表一致，数据库直接存中文，便于导入/导出
ASSET_STATUS = ["未申领", "待发放", "已发放", "已报废"]
ASSET_TEXT_FIELDS = [
    "status", "card_no", "asset_no", "name", "spec", "unit",
    "purchase_date", "location", "device_no", "note",
    "scrap_date", "owner", "rated_text", "running_text",
]
ASSET_NUM_FIELDS = ["price", "power_rated", "power_running"]
ASSET_FIELDS = ASSET_TEXT_FIELDS + ASSET_NUM_FIELDS

# v1.17 资产编码规则：前缀 + 4 位序号，前缀与开始序号可在设置中修改
ASSET_NO_DIGITS = 4
DEFAULT_ASSET_PREFIX = "BY"
DEFAULT_ASSET_START_NO = 1
# v1.18 资产编号规则：前缀 + 当年年份 + 4 位序号（如 BY20260001）
DEFAULT_ASSET_NO_PREFIX = "BY"
DEFAULT_ASSET_NO_START_NO = 1
# 固定资产明细表（.xls 导出表）17 列与 asset_items 字段的顺序映射，供导入工具使用
ASSET_IMPORT_COLUMNS = [
    "status", "card_no", "asset_no", "name", "spec", "unit", "price", "purchase_date",
    "location", "device_no", "power_rated", "power_running", "note", "scrap_date",
    "owner", "rated_text", "running_text",
]


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    conn = connect()
    c = conn.cursor()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS categories (
        id INTEGER PRIMARY KEY,
        name TEXT UNIQUE NOT NULL,
        sort_order INTEGER NOT NULL,
        enabled INTEGER DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS summary_words (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        word TEXT UNIQUE NOT NULL,
        category_id INTEGER,
        use_count INTEGER DEFAULT 1,
        updated_at TEXT
    );
    CREATE TABLE IF NOT EXISTS records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        summary TEXT NOT NULL,
        category_id INTEGER NOT NULL,
        payee TEXT DEFAULT '',
        note TEXT DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        deleted_at TEXT DEFAULT '',
        created_at TEXT,
        updated_at TEXT
    );
    CREATE TABLE IF NOT EXISTS details (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        record_id INTEGER NOT NULL,
        description TEXT NOT NULL,
        amount REAL NOT NULL,
        sort_order INTEGER DEFAULT 0,
        FOREIGN KEY(record_id) REFERENCES records(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS reminders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        category_id INTEGER,
        summary TEXT DEFAULT '',
        note TEXT DEFAULT '',
        cycle_type TEXT NOT NULL DEFAULT 'monthly',
        specific_date TEXT DEFAULT '',
        day INTEGER NOT NULL DEFAULT 1,
        month INTEGER DEFAULT 1,
        ahead_days INTEGER DEFAULT 3,
        enabled INTEGER DEFAULT 1,
        amount REAL DEFAULT 0,
        contract_start TEXT DEFAULT '',
        contract_end TEXT DEFAULT '',
        contract_ahead_days INTEGER DEFAULT 30,
        contract_notified TEXT DEFAULT '',
        last_bubbled TEXT DEFAULT '',
        last_notified TEXT DEFAULT '',
        deleted_at TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS reminder_dates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        reminder_id INTEGER NOT NULL,
        pay_date TEXT NOT NULL,
        amount REAL DEFAULT 0,
        sort_order INTEGER DEFAULT 0,
        FOREIGN KEY(reminder_id) REFERENCES reminders(id) ON DELETE CASCADE
    );
    -- 收款合同（房租等应收项目）：结构与周期付款一致，但不涉及费用类别
    CREATE TABLE IF NOT EXISTS receivables (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        payer TEXT DEFAULT '',
        summary TEXT DEFAULT '',
        note TEXT DEFAULT '',
        cycle_type TEXT NOT NULL DEFAULT 'monthly',
        specific_date TEXT DEFAULT '',
        day INTEGER NOT NULL DEFAULT 1,
        month INTEGER DEFAULT 1,
        ahead_days INTEGER DEFAULT 3,
        enabled INTEGER DEFAULT 1,
        amount REAL DEFAULT 0,
        contract_start TEXT DEFAULT '',
        contract_end TEXT DEFAULT '',
        contract_ahead_days INTEGER DEFAULT 30,
        contract_notified TEXT DEFAULT '',
        last_bubbled TEXT DEFAULT '',
        last_notified TEXT DEFAULT '',
        deleted_at TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS receivable_dates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        reminder_id INTEGER NOT NULL,
        pay_date TEXT NOT NULL,
        amount REAL DEFAULT 0,
        sort_order INTEGER DEFAULT 0,
        FOREIGN KEY(reminder_id) REFERENCES receivables(id) ON DELETE CASCADE
    );
    -- v1.36：收款处理记录（每期实际收款日期与备注），按合同+期次唯一
    CREATE TABLE IF NOT EXISTS receivable_receipts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rule_id INTEGER NOT NULL,
        period_key TEXT NOT NULL,
        due_date TEXT DEFAULT '',
        amount REAL DEFAULT 0,
        received_date TEXT NOT NULL,
        note TEXT DEFAULT '',
        created_at TEXT DEFAULT '',
        updated_at TEXT DEFAULT '',
        UNIQUE(rule_id, period_key)
    );
    -- v1.37：日历提醒（点击日历某天设置的一次性弹窗提醒）
    CREATE TABLE IF NOT EXISTS calendar_reminders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        remind_date TEXT NOT NULL,
        remind_time TEXT DEFAULT '09:00',
        note TEXT DEFAULT '',
        done_at TEXT DEFAULT '',
        notified_at TEXT DEFAULT '',
        popup_pending INTEGER DEFAULT 0,
        created_at TEXT DEFAULT '',
        updated_at TEXT DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_cal_rem_date ON calendar_reminders(remind_date);
    CREATE TABLE IF NOT EXISTS status_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        record_id INTEGER NOT NULL,
        from_status TEXT,
        to_status TEXT,
        changed_at TEXT
    );
    -- v1.13：批量勾选变更状态生成的「变更清单」，名称 = 当时勾选记录的汇总金额
    CREATE TABLE IF NOT EXISTS status_batches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        amount REAL NOT NULL DEFAULT 0,
        target_status TEXT DEFAULT '',
        item_count INTEGER DEFAULT 0,
        created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS status_batch_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        batch_id INTEGER NOT NULL,
        record_id INTEGER NOT NULL,
        date TEXT DEFAULT '',
        summary TEXT DEFAULT '',
        category_name TEXT DEFAULT '',
        payee TEXT DEFAULT '',
        amount REAL DEFAULT 0,
        from_status TEXT DEFAULT '',
        to_status TEXT DEFAULT '',
        FOREIGN KEY(batch_id) REFERENCES status_batches(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_batch_items_batch ON status_batch_items(batch_id);
    -- v1.14：保存的筛选条件列表（页签）。保存的是条件而非记录，后续同条件数据自动进入
    CREATE TABLE IF NOT EXISTS saved_lists (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        filters TEXT NOT NULL DEFAULT '{}',
        sort_order INTEGER DEFAULT 0,
        created_at TEXT
    );
    -- v1.16：资产管理，字段参照「导出表 所有固定资产明细.xls」的 17 列
    CREATE TABLE IF NOT EXISTS asset_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        status TEXT NOT NULL DEFAULT '未申领',
        card_no TEXT NOT NULL,
        asset_no TEXT NOT NULL,
        name TEXT DEFAULT '',
        spec TEXT DEFAULT '',
        unit TEXT DEFAULT '',
        price REAL DEFAULT 0,
        purchase_date TEXT DEFAULT '',
        location TEXT DEFAULT '',
        device_no TEXT DEFAULT '',
        power_rated REAL DEFAULT 0,
        power_running REAL DEFAULT 0,
        note TEXT DEFAULT '',
        scrap_date TEXT DEFAULT '',
        owner TEXT DEFAULT '',
        rated_text TEXT DEFAULT '',
        running_text TEXT DEFAULT '',
        deleted_at TEXT DEFAULT '',
        created_at TEXT,
        updated_at TEXT
    );
    -- 卡片编号 / 资产编号在未删除范围内唯一；软删除（回收站）后编号可复用
    CREATE UNIQUE INDEX IF NOT EXISTS idx_asset_card_unique
        ON asset_items(card_no) WHERE deleted_at='';
    CREATE UNIQUE INDEX IF NOT EXISTS idx_asset_no_unique
        ON asset_items(asset_no) WHERE deleted_at='';
    CREATE INDEX IF NOT EXISTS idx_asset_status ON asset_items(status);
    -- v1.17 资产编码规则（单行表）；旧库启动时自动补建并写入默认值
    CREATE TABLE IF NOT EXISTS asset_rule (
        id INTEGER PRIMARY KEY CHECK (id=1),
        prefix TEXT NOT NULL DEFAULT 'BY',
        start_no INTEGER NOT NULL DEFAULT 1,
        asset_prefix TEXT NOT NULL DEFAULT 'BY',
        asset_start_no INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT DEFAULT ''
    );
    -- v1.24：通用配置表（自动备份开关/时间等），key-value 存储
    CREATE TABLE IF NOT EXISTS app_config (
        key TEXT PRIMARY KEY,
        value TEXT DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_records_date ON records(date);
    CREATE INDEX IF NOT EXISTS idx_records_status ON records(status);
    CREATE INDEX IF NOT EXISTS idx_records_cat ON records(category_id);
    CREATE INDEX IF NOT EXISTS idx_details_record ON details(record_id);
    -- v1.28：全模块操作日志（字段级：记录每一次人工改动由什么值改成什么值）
    CREATE TABLE IF NOT EXISTS op_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        op_id TEXT NOT NULL DEFAULT '',
        ts TEXT NOT NULL,
        module TEXT NOT NULL,
        action TEXT NOT NULL,
        target TEXT NOT NULL DEFAULT '',
        target_id TEXT NOT NULL DEFAULT '',
        field TEXT NOT NULL DEFAULT '',
        old_value TEXT DEFAULT '',
        new_value TEXT DEFAULT '',
        detail TEXT DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_oplog_ts ON op_log(ts DESC);
    CREATE INDEX IF NOT EXISTS idx_oplog_module ON op_log(module);
    -- v1.33：费用记录附件（真实文件在 data/attachments/<记录ID>/，此处只存元数据）
    CREATE TABLE IF NOT EXISTS attachments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        record_id INTEGER NOT NULL,
        filename TEXT NOT NULL,
        stored TEXT NOT NULL,
        size INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_attach_record ON attachments(record_id);
    """)
    # 版本迁移：给旧库补列（幂等，兼容 v1.7 及更早数据库）
    def add_col(table, name, decl):
        cols = [row[1] for row in c.execute("PRAGMA table_info(%s)" % table).fetchall()]
        if name not in cols:
            c.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, decl))

    # v1.29：操作日志关联到具体记录，供编辑弹窗内嵌展示
    add_col("op_log", "target_id", "TEXT NOT NULL DEFAULT ''")
    c.execute("CREATE INDEX IF NOT EXISTS idx_oplog_target ON op_log(module,target_id,ts DESC)")
    # 一次性回填 v1.28 已有日志的记录 ID（从 target 文本解析），让旧变更也能在记录内看到
    if not c.execute("SELECT 1 FROM app_config WHERE key='oplog_tid_backfill_done'").fetchone():
        for lid, module, target in c.execute(
                "SELECT id,module,target FROM op_log WHERE target_id=''").fetchall():
            tid = ""
            m = re.search(r"#(\d+)", target or "")
            if m:
                tid = m.group(1)
            elif module == "资产":
                m = re.search(r"^资产\s+(\S+?)「", target or "")
                if m:
                    r0 = c.execute("SELECT id FROM asset_items WHERE card_no=? LIMIT 1",
                                   (m.group(1),)).fetchone()
                    if r0:
                        tid = str(r0[0])
            elif module == "常用摘要词":
                m = re.search(r"摘要词「(.+?)」", target or "")
                if m:
                    r0 = c.execute("SELECT id FROM summary_words WHERE word=? LIMIT 1",
                                   (m.group(1),)).fetchone()
                    if r0:
                        tid = str(r0[0])
            if tid:
                c.execute("UPDATE op_log SET target_id=? WHERE id=?", (tid, lid))
        c.execute("INSERT OR REPLACE INTO app_config(key,value) VALUES('oplog_tid_backfill_done','1')")

    # v1.24：彻底移除资产序号（seq）字段——旧库直接 DROP COLUMN
    if "seq" in [row[1] for row in c.execute("PRAGMA table_info(asset_items)").fetchall()]:
        try:
            c.execute("ALTER TABLE asset_items DROP COLUMN seq")
        except Exception:
            pass
    # 资产编号规则（前缀/年份/起始序号），旧库自动补列
    add_col("asset_rule", "asset_prefix", "TEXT NOT NULL DEFAULT 'BY'")
    add_col("asset_rule", "asset_start_no", "INTEGER NOT NULL DEFAULT 1")
    c.execute("INSERT OR IGNORE INTO asset_rule(id,prefix,start_no,asset_prefix,asset_start_no,updated_at) "
              "VALUES(1,'BY',1,'BY',1,'')")
    add_col("records", "deleted_at", "TEXT DEFAULT ''")
    c.execute("CREATE INDEX IF NOT EXISTS idx_records_deleted ON records(deleted_at)")
    # v1.35：费用记录级付款提醒（勾选记录批量设置应付日期 + 提前天数）
    add_col("records", "pay_due_date", "TEXT DEFAULT ''")       # 应付/付款提醒日期 YYYY-MM-DD，空=未设
    add_col("records", "pay_due_ahead", "INTEGER DEFAULT 3")    # 提前提醒天数 0-365
    add_col("records", "pay_due_notified", "TEXT DEFAULT ''")   # 已弹托盘气泡的 key（date-ahead）
    add_col("records", "pay_due_handled", "TEXT DEFAULT ''")    # 已在看板点「处理」的 key
    c.execute("CREATE INDEX IF NOT EXISTS idx_records_paydue ON records(pay_due_date)")
    # v1.36：收款处理记录索引（旧库 init_db 已自动建表）
    c.execute("CREATE INDEX IF NOT EXISTS idx_rcv_receipts_rule ON receivable_receipts(rule_id)")
    # v1.12：周期付款 / 收款删除后也进回收站，旧库补列（必须先补列再建索引）
    add_col("reminders", "deleted_at", "TEXT DEFAULT ''")
    add_col("receivables", "deleted_at", "TEXT DEFAULT ''")
    for col, decl in [
        ("note", "TEXT DEFAULT ''"),
        ("specific_date", "TEXT DEFAULT ''"),
        ("amount", "REAL DEFAULT 0"),
        ("contract_start", "TEXT DEFAULT ''"),
        ("contract_end", "TEXT DEFAULT ''"),
        ("contract_ahead_days", "INTEGER DEFAULT 30"),
        ("contract_notified", "TEXT DEFAULT ''"),
        ("last_bubbled", "TEXT DEFAULT ''"),
    ]:
        add_col("reminders", col, decl)
    for i, name in enumerate(CATEGORIES, 1):
        c.execute("INSERT OR IGNORE INTO categories(id,name,sort_order,enabled) VALUES(?,?,?,1)",
                  (i, name, i))
    # v1.14：批量变更清单只保留「已提交」批次，清理旧版遗留的其它状态清单（明细级联删除）
    c.execute("DELETE FROM status_batches WHERE COALESCE(target_status,'')<>'' AND target_status<>'submitted'")
    conn.commit()
    conn.close()


# 数据初始化：清空全部业务数据，保留系统设置（app_config / asset_rule）。
# 调用方必须先成功创建并校验备份；本函数本身不负责备份。
def reset_business_data():
    tables = [
        "details", "status_log", "status_batch_items", "status_batches",
        "saved_lists", "reminder_dates", "reminders", "receivable_dates",
        "receivable_receipts", "receivables", "calendar_reminders",
        "asset_items", "summary_words", "categories", "records", "attachments",
    ]
    conn = connect()
    try:
        conn.execute("BEGIN")
        counts = {}
        for t in tables:                      # 子表在前，避免外键残留
            counts[t] = conn.execute("DELETE FROM %s" % t).rowcount
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN (%s)" %
                     ",".join("?" for _ in tables), tuple(tables))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    # 恢复全新台账的默认基线：默认费用类别 + 资产编码规则（系统设置不删）
    init_db()
    # v1.33：附件文件随业务数据一并清空，避免初始化后残留孤儿文件
    try:
        import attachments as _att
        _att.clear_all()
    except Exception:
        pass
    # 初始化本身记入操作日志（op_log 不在清空列表内，历史日志保留可追溯）
    cleared = {
        "费用记录": counts.get("records", 0),
        "资产": counts.get("asset_items", 0),
        "周期付款": counts.get("reminders", 0),
        "收款": counts.get("receivables", 0),
        "日历提醒": counts.get("calendar_reminders", 0),
        "变更清单": counts.get("status_batches", 0),
        "常用摘要词": counts.get("summary_words", 0),
    }
    conn = connect()
    try:
        log_event(conn, "系统设置", "数据初始化", "全部业务数据",
                  "清空：" + "、".join("%s %d 条" % (k, v) for k, v in cleared.items()))
        conn.commit()
    finally:
        conn.close()
    return {
        "费用记录": counts.get("records", 0),
        "资产": counts.get("asset_items", 0),
        "周期付款": counts.get("reminders", 0),
        "收款": counts.get("receivables", 0),
        "日历提醒": counts.get("calendar_reminders", 0),
        "变更清单": counts.get("status_batches", 0),
        "常用摘要词": counts.get("summary_words", 0),
    }


# 线程内复用只读连接：Windows 上每次 sqlite3.connect()/close() 约 18ms，
# /api/meta 一次要跑十几次查询，逐次新建连接会让界面打开明显卡顿。
# ThreadingHTTPServer 每个请求一个线程，连接在请求结束时由 server 层释放。
_local = threading.local()


def thread_conn():
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = connect()
        _local.conn = conn
    return conn


def release_thread_conn():
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
        _local.conn = None


def query(sql, params=()):
    conn = thread_conn()
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def execute(sql, params=()):
    conn = connect()
    try:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


# ===== v1.28：全模块操作日志（字段级，记录由什么值改成什么值） =====
OP_LOG_LIMIT = 50000            # 上限保护：超过后自动删除最旧记录
_op_log_writes = [0]            # 写入计数，达到阈值触发一次裁剪

# 字段中文标签（各业务表字段名 -> 界面显示名）
FIELD_LABELS = {
    "date": "费用发生日期", "summary": "费用摘要", "category_id": "费用类别",
    "payee": "收款公司", "note": "备注", "status": "状态", "deleted_at": "删除标记",
    "description": "明细说明", "amount": "金额", "sort_order": "明细顺序",
    "details": "费用明细", "dates": "设定日期",
    "name": "名称", "payer": "付款方", "cycle_type": "周期类型",
    "specific_date": "指定日期", "day": "每月第几天", "month": "每年第几月",
    "ahead_days": "提前提醒天数", "enabled": "是否启用",
    "contract_start": "合同开始日", "contract_end": "合同结束日",
    "contract_ahead_days": "合同提前天数",
    "card_no": "卡片编号", "asset_no": "资产编号", "spec": "规格型号", "unit": "单位",
    "price": "单价", "purchase_date": "购置日期", "location": "存放位置",
    "device_no": "设备编号", "power_rated": "额定功率", "power_running": "运行功率",
    "scrap_date": "报废日期", "owner": "使用人", "rated_text": "额定参数",
    "running_text": "运行参数",
    "word": "摘要词", "use_count": "使用次数", "filters": "筛选条件",
    "prefix": "卡片编号前缀", "start_no": "卡片编号起始序号",
    "asset_prefix": "资产编号前缀", "asset_start_no": "资产编号起始序号",
    "value": "配置值", "last_notified": "上次提醒", "last_bubbled": "上次角标",
    "pay_due_date": "付款提醒日期", "pay_due_ahead": "提前提醒天数",
    "title": "提醒标题", "remind_date": "提醒日期", "remind_time": "提醒时间",
    "done_at": "处理时间",
}


def _log_fmt(v):
    """把日志值转成可读文本；None/空串统一显示为（空）。"""
    if v is None:
        return "（空）"
    if isinstance(v, bool):
        return "是" if v else "否"
    s = str(v)
    return s if s else "（空）"


def _diff_fields(old, new, fields, formatters=None):
    """生成 [(字段, 旧值, 新值), ...]，字段用英文 key，显示时再转中文。"""
    fmt = formatters or {}
    out = []
    for f in fields:
        fn = fmt.get(f)
        ov = fn(old.get(f)) if fn else old.get(f)
        nv = fn(new.get(f)) if fn else new.get(f)
        out.append((f, ov, nv))
    return out


def _trim_op_logs(conn):
    _op_log_writes[0] += 1
    if _op_log_writes[0] >= 20:
        _op_log_writes[0] = 0
        try:
            conn.execute(
                "DELETE FROM op_log WHERE id <= (SELECT COALESCE(MAX(id),0)-? FROM op_log)",
                (OP_LOG_LIMIT,))
        except Exception:
            pass


def log_changes(conn, module, action, target, changes, detail="", target_id=""):
    """写入字段级变更日志。changes: [(字段英文名, 旧值, 新值), ...]。
    仅记录真正变化的字段；同一操作共享 op_id；detail 用于无字段级变更的整体事件；
    target_id 为业务记录的 ID，供「打开记录看变更记录」精准关联。"""
    oid = uuid.uuid4().hex[:12]
    ts = now()
    tid = str(target_id or "")
    rows = []
    for field, old, new in changes:
        old_s, new_s = _log_fmt(old), _log_fmt(new)
        if old_s == new_s:
            continue
        rows.append((oid, ts, module, action, str(target), tid,
                     FIELD_LABELS.get(field, field), old_s, new_s, ""))
    if not rows and detail:
        rows.append((oid, ts, module, action, str(target), tid, "", "", "", str(detail)))
    if rows:
        conn.executemany(
            "INSERT INTO op_log(op_id,ts,module,action,target,target_id,field,old_value,new_value,detail) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
        _trim_op_logs(conn)
    return oid


def log_event(conn, module, action, target, detail, target_id=""):
    """记录无字段级 diff 的整体事件（新建 / 删除 / 恢复 / 初始化等）。"""
    return log_changes(conn, module, action, target, [], detail, target_id)


def _row_of(conn, table, rid):
    r = conn.execute("SELECT * FROM %s WHERE id=?" % table, (rid,)).fetchone()
    return dict(r) if r else None


def _cat_name(conn, cid):
    if not cid:
        return ""
    r = conn.execute("SELECT name FROM categories WHERE id=?", (cid,)).fetchone()
    return r[0] if r else str(cid)


def _status_cn(s):
    return STATUS.get(s, s) if s else ""


def list_op_logs(filters=None):
    """查询操作日志，按时间倒序。filters: date_from/date_to/module/action/keyword/limit。"""
    f = filters or {}
    sql = "SELECT * FROM op_log WHERE 1=1"
    params = []
    if f.get("date_from"):
        sql += " AND ts>=?"; params.append(str(f["date_from"]) + " 00:00:00")
    if f.get("date_to"):
        sql += " AND ts<=?"; params.append(str(f["date_to"]) + " 23:59:59")
    if f.get("module"):
        sql += " AND module=?"; params.append(f["module"])
    if f.get("action"):
        sql += " AND action=?"; params.append(f["action"])
    if f.get("target_id"):
        sql += " AND target_id=?"; params.append(str(f["target_id"]))
    if f.get("keyword"):
        kw = "%" + str(f["keyword"]) + "%"
        sql += (" AND (target LIKE ? OR field LIKE ? OR old_value LIKE ? "
                "OR new_value LIKE ? OR detail LIKE ? OR action LIKE ?)")
        params.extend([kw] * 6)
    sql += " ORDER BY ts DESC, id DESC LIMIT ?"
    params.append(int(f.get("limit", 500)))
    return query(sql, params)


def clear_op_logs():
    execute("DELETE FROM op_log")


def period_key(rem, target):
    """周期唯一标识，防止同一周期重复提醒"""
    ct = rem["cycle_type"]
    if ct == "dates":
        return "dates-" + (target.strftime("%Y-%m-%d") if hasattr(target, "strftime") else str(target))
    if ct == "specific":
        return "specific-" + str(rem.get("specific_date") or target.strftime("%Y-%m-%d"))
    if ct == "monthly":
        return "%s-%s" % (target.year, target.month)
    if ct == "quarterly":
        return "%s-Q%s" % (target.year, (target.month - 1) // 3 + 1)
    return str(target.year)


def _rule_dates(table, rid):
    """多次设定日期：返回该规则的所有日期与金额（周期付款与收款共用）"""
    return query("SELECT id,pay_date,amount,sort_order FROM %s WHERE reminder_id=? ORDER BY pay_date,id" % table,
                 (rid,))


def reminder_dates(rid):
    return _rule_dates("reminder_dates", rid)


def receivable_dates(rid):
    return _rule_dates("receivable_dates", rid)


def target_date(rem, today=None):
    """计算规则的下一个目标付款日期。specific 一次性；dates 为最近一个未过期设定日期。"""
    today = today or datetime.now()
    ct = rem["cycle_type"]
    try:
        if ct == "dates":
            ds = rem.get("dates")
            if ds is None:
                ds = reminder_dates(rem["id"])
            best = None
            for d in ds:
                dt = datetime.strptime((d.get("pay_date") or "").strip(), "%Y-%m-%d")
                if dt.date() >= today.date() and (best is None or dt < best):
                    best = dt
            return best
        if ct == "specific":
            sd = (rem.get("specific_date") or "").strip()
            if not sd:
                return None
            return datetime.strptime(sd, "%Y-%m-%d")
        day = int(rem["day"]) or 1
        if ct == "yearly":
            mm = int(rem["month"]) or 1
            y = today.year
            d = datetime(y, mm, day)
            if d.date() < today.date():
                d = datetime(y + 1, mm, day)
            return d
        if ct == "quarterly":
            cur_q = (today.month - 1) // 3
            for q in [cur_q, cur_q + 1, cur_q + 2, cur_q + 3]:
                qy = today.year + q // 4
                qm = (q % 4) * 3 + 1
                try:
                    d = datetime(qy, qm, day)
                except ValueError:
                    continue
                if d.date() >= today.date():
                    return d
            return datetime(today.year + 1, 1, day)
        # monthly：逐月向后找第一个有效日期（自动跳过没有该号的月份）
        for i in range(0, 14):
            y = today.year + (today.month - 1 + i) // 12
            m = (today.month - 1 + i) % 12 + 1
            try:
                d = datetime(y, m, day)
            except ValueError:
                continue
            if d.date() >= today.date():
                return d
        return None
    except Exception:
        return None


def _notified_set(value):
    """兼容旧的单值标记与新的多日期 JSON 数组"""
    v = (value or "").strip()
    if not v:
        return set()
    if v.startswith("["):
        try:
            data = json.loads(v)
            if isinstance(data, list):
                return set(str(x) for x in data)
        except Exception:
            pass
    return {v}


def notified_keys(rem, column="last_notified"):
    return _notified_set(rem.get(column))


def _save_flag(table, rid, column, pk):
    """把某个周期标记写入规则（周期付款与收款共用）。"""
    conn = connect()
    try:
        row = conn.execute("SELECT %s FROM %s WHERE id=?" % (column, table), (rid,)).fetchone()
        if not row:
            return
        s = _notified_set(row[column])
        if pk:
            s.add(pk)
        if len(s) == 1:
            val = next(iter(s))
        elif s:
            val = json.dumps(sorted(s), ensure_ascii=False)
        else:
            val = ""
        conn.execute("UPDATE %s SET %s=? WHERE id=?" % (table, column), (val, rid))
        conn.commit()
    finally:
        conn.close()


def set_reminder_notified(rid, pk):
    """看板「去记账」：标记该期已处理"""
    _save_flag("reminders", rid, "last_notified", pk)


def set_reminder_bubbled(rid, pk):
    """托盘气泡已弹（仅防重复弹泡，不影响看板待办）"""
    _save_flag("reminders", rid, "last_bubbled", pk)


def set_receivable_notified(rid, pk):
    """看板「确认收款」：标记该期已收"""
    _save_flag("receivables", rid, "last_notified", pk)


def set_receivable_bubbled(rid, pk):
    _save_flag("receivables", rid, "last_bubbled", pk)


def list_receivable_receipts(rule_id=None):
    """v1.36：收款处理记录（含合同名），按实际收款日期倒序。"""
    sql = ("SELECT rr.*, r.name AS rule_name FROM receivable_receipts rr "
           "LEFT JOIN receivables r ON r.id=rr.rule_id WHERE 1=1")
    params = []
    if rule_id:
        sql += " AND rr.rule_id=?"
        params.append(rule_id)
    sql += " ORDER BY rr.received_date DESC, rr.id DESC"
    return query(sql, params)


def save_receivable_receipt(data):
    """v1.36：保存收款处理（实际收款日期+备注），并标记该期已收不再提醒。
    received_date 必填且必须是合法 YYYY-MM-DD，否则抛 ValueError。
    """
    try:
        rid = int(data.get("rule_id") or 0)
    except (TypeError, ValueError):
        raise ValueError("收款合同无效")
    if rid <= 0:
        raise ValueError("收款合同无效")
    pk = str(data.get("period_key") or "").strip()
    if not pk:
        raise ValueError("收款期次无效")
    rdate = str(data.get("received_date") or "").strip()
    if not rdate:
        raise ValueError("请填写实际收款日期")
    try:
        datetime.strptime(rdate, "%Y-%m-%d")
    except ValueError:
        raise ValueError("收款日期不是有效日期：" + rdate)
    note = str(data.get("note") or "").strip()[:500]

    conn = connect()
    try:
        rem = _row_of(conn, "receivables", rid)
        if not rem or rem.get("deleted_at"):
            raise ValueError("收款合同不存在")
        rem["dates"] = _rule_dates("receivable_dates", rid)
        items = due_items(rem)
        item = next((it for it in items if it["key"] == pk), None)
        due_date = str(data.get("due_date") or (item["date"] if item else "")).strip()
        amount = float(item["amount"]) if item else 0.0
        old = conn.execute("SELECT id FROM receivable_receipts WHERE rule_id=? AND period_key=?",
                           (rid, pk)).fetchone()
        ts = now()
        if old:
            conn.execute(
                "UPDATE receivable_receipts SET due_date=?,amount=?,received_date=?,note=?,updated_at=? WHERE id=?",
                (due_date, amount, rdate, note, ts, old["id"]))
            action = "修改收款"
        else:
            conn.execute(
                "INSERT INTO receivable_receipts"
                "(rule_id,period_key,due_date,amount,received_date,note,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (rid, pk, due_date, amount, rdate, note, ts, ts))
            action = "收款处理"
        s = _notified_set(rem.get("last_notified"))
        s.add(pk)
        val = next(iter(s)) if len(s) == 1 else json.dumps(sorted(s), ensure_ascii=False)
        conn.execute("UPDATE receivables SET last_notified=? WHERE id=?", (val, rid))
        detail = "期次 %s · 实际收款日期：%s%s" % (
            due_date or pk, rdate, (" · 备注：" + note) if note else "")
        log_event(conn, "收款", action, "收款合同「%s」" % rem.get("name", ""), detail,
                  target_id=str(rid))
        conn.commit()
        return {"ok": True, "rule_id": rid, "period_key": pk, "received_date": rdate}
    finally:
        conn.close()


# ---------- v1.37：日历提醒（点击日历某天设置一次性弹窗提醒） ----------
def _valid_cal_date(s):
    s = str(s or "").strip()
    if not s:
        raise ValueError("请填写提醒日期")
    try:
        datetime.strptime(s, "%Y-%m-%d")
    except ValueError:
        raise ValueError("提醒日期不是有效日期：" + s)
    return s


def _valid_cal_time(s):
    s = str(s or "").strip()
    if not s:
        return ""
    parts = s.split(":")
    if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
        raise ValueError("提醒时间格式应为 HH:MM：" + s)
    hh, mm = int(parts[0]), int(parts[1])
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError("提醒时间不在有效范围内：" + s)
    return "%02d:%02d" % (hh, mm)


def list_calendar_reminders():
    return query("SELECT * FROM calendar_reminders "
                 "ORDER BY remind_date, COALESCE(remind_time,'99:99'), id")


def save_calendar_reminder(data, rid=None):
    """新建/编辑日历提醒。日期必须为合法 YYYY-MM-DD，时间可空或合法 HH:MM。
    日期或时间变更时重置提醒/弹窗标记并重新启用；备注等改动不影响已提醒状态。"""
    title = str(data.get("title") or "").strip()[:200]
    if not title:
        raise ValueError("请填写提醒内容")
    rdate = _valid_cal_date(data.get("remind_date"))
    rtime = _valid_cal_time(data.get("remind_time"))
    note = str(data.get("note") or "").strip()[:500]
    try:
        rid = int(rid or data.get("id") or 0)
    except (TypeError, ValueError):
        rid = 0
    conn = connect()
    try:
        old = _row_of(conn, "calendar_reminders", rid) if rid > 0 else None
        ts = now()
        if old:
            changes = _diff_fields(old, {"title": title, "remind_date": rdate,
                                         "remind_time": rtime, "note": note},
                                   ["title", "remind_date", "remind_time", "note"])
            reschedule = (old.get("remind_date") != rdate or old.get("remind_time") != rtime)
            if reschedule:
                conn.execute(
                    "UPDATE calendar_reminders SET title=?,remind_date=?,remind_time=?,note=?,"
                    "done_at='',notified_at='',popup_pending=0,updated_at=? WHERE id=?",
                    (title, rdate, rtime, note, ts, old["id"]))
                detail = "日期或时间已变更，重新启用提醒"
            else:
                conn.execute(
                    "UPDATE calendar_reminders SET title=?,remind_date=?,remind_time=?,note=?,"
                    "updated_at=? WHERE id=?",
                    (title, rdate, rtime, note, ts, old["id"]))
                detail = ""
            log_changes(conn, "日历提醒", "修改提醒",
                        "日历提醒「%s」#%d" % (title, old["id"]), changes,
                        detail=detail or None, target_id=str(old["id"]))
            rid = old["id"]
        else:
            cur = conn.execute(
                "INSERT INTO calendar_reminders"
                "(title,remind_date,remind_time,note,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (title, rdate, rtime, note, ts, ts))
            rid = cur.lastrowid
            log_event(conn, "日历提醒", "新建提醒", "日历提醒「%s」#%d" % (title, rid),
                      "%s %s%s" % (rdate, rtime or "按天", (" · 备注：" + note) if note else ""),
                      target_id=str(rid))
        conn.commit()
        return {"ok": True, "id": rid}
    finally:
        conn.close()


def delete_calendar_reminder(rid):
    conn = connect()
    try:
        old = _row_of(conn, "calendar_reminders", int(rid or 0))
        if not old:
            return False
        conn.execute("DELETE FROM calendar_reminders WHERE id=?", (old["id"],))
        log_event(conn, "日历提醒", "删除提醒", "日历提醒「%s」#%d" % (old["title"], old["id"]),
                  "%s %s" % (old["remind_date"], old["remind_time"] or "按天"),
                  target_id=str(old["id"]))
        conn.commit()
        return True
    finally:
        conn.close()


def handle_calendar_reminder(rid):
    """标记已处理，不再弹气泡/弹窗"""
    conn = connect()
    try:
        old = _row_of(conn, "calendar_reminders", int(rid or 0))
        if not old:
            return False
        if old.get("done_at"):
            return True
        ts = now()
        conn.execute("UPDATE calendar_reminders SET done_at=?,popup_pending=0 WHERE id=?",
                     (ts, old["id"]))
        log_event(conn, "日历提醒", "处理提醒", "日历提醒「%s」#%d" % (old["title"], old["id"]),
                  "%s %s" % (old["remind_date"], old["remind_time"] or "按天"),
                  target_id=str(old["id"]))
        conn.commit()
        return True
    finally:
        conn.close()


def due_calendar_reminders(at=None):
    """已到提醒时刻、未处理且未弹过气泡的自定义提醒。
    过去日期未处理的（如关机错过）启动后补提醒，标 overdue=True。"""
    now_dt = at or datetime.now()
    today = now_dt.strftime("%Y-%m-%d")
    hm = now_dt.strftime("%H:%M")
    rows = query("SELECT * FROM calendar_reminders WHERE done_at='' AND notified_at='' "
                 "ORDER BY remind_date, COALESCE(remind_time,'99:99'), id")
    out = []
    for r in rows:
        d = (r.get("remind_date") or "").strip()
        try:
            datetime.strptime(d, "%Y-%m-%d")
        except ValueError:
            continue
        t = (r.get("remind_time") or "").strip()
        overdue = d < today
        due = overdue or (d == today and (not t or t <= hm))
        if due:
            item = dict(r)
            item["overdue"] = overdue
            out.append(item)
    return out


def mark_calendar_notified(rid):
    """已弹托盘气泡，并标记待在界面弹窗展示"""
    execute("UPDATE calendar_reminders SET notified_at=?,popup_pending=1 "
            "WHERE id=? AND done_at=''", (now(), int(rid or 0)))


def list_calendar_popups():
    return query("SELECT * FROM calendar_reminders "
                 "WHERE done_at='' AND popup_pending=1 "
                 "ORDER BY remind_date, remind_time, id")


def mark_calendar_popup_shown(rid):
    execute("UPDATE calendar_reminders SET popup_pending=0 WHERE id=?", (int(rid or 0),))


def calendar_agenda(meta):
    """按日期汇总日历上的全部提醒：自定义提醒 + 周期付款/收款/合同到期/记录付款。
    前端月历格子按来源着色，点击某天弹窗可一并查看。"""
    out = {}
    def add(d, item):
        try:
            datetime.strptime(d or "", "%Y-%m-%d")
        except (ValueError, TypeError):
            return
        out.setdefault(d, []).append(item)

    for r in meta.get("calendarReminders") or []:
        add(r["remind_date"], {
            "source": "custom", "sourceLabel": "日历提醒", "page": "calendar",
            "title": r["title"], "date": r["remind_date"], "time": r["remind_time"] or "",
            "note": r["note"] or "", "done": bool(r["done_at"]), "id": r["id"],
        })
    for kind, key, label, page in (
        ("reminder", "reminders", "周期付款", "cycle"),
        ("receivable", "receivables", "收款", "receivable"),
    ):
        for r in meta.get(key) or []:
            if not r.get("enabled"):
                continue
            for it in r.get("due_items") or []:
                if it.get("expired"):
                    continue
                add(it["date"], {
                    "source": kind, "sourceLabel": label, "page": page,
                    "title": r["name"], "date": it["date"], "time": "",
                    "amount": it.get("amount", 0), "done": bool(it.get("notified")),
                    "key": it.get("key", ""), "rule_id": r["id"],
                })
            ce = (r.get("contract_end") or "").strip()
            if ce and r.get("contract_warn"):
                add(ce, {
                    "source": "contract", "sourceLabel": "合同到期", "page": page,
                    "title": r["name"], "date": ce, "time": "", "done": False,
                    "rule_id": r["id"],
                })
    for it in meta.get("recordPayDue") or []:
        ds = it.get("pay_due_date") or ""
        add(ds, {
            "source": "recordpay", "sourceLabel": "记录付款", "page": "records",
            "title": it.get("summary") or "", "date": ds, "time": "",
            "amount": it.get("amount", 0), "done": bool(it.get("handled")),
            "rule_id": it.get("id"),
        })
    return out


def set_contract_notified(kind, rid, key):
    """合同到期提醒只弹一次；合同到期日变化后会重新提醒。"""
    table = "reminders" if kind == "reminder" else "receivables"
    execute("UPDATE %s SET contract_notified=? WHERE id=?" % table, (key, rid))


def due_items(rem, today=None, date_rows=None):
    """返回提醒条目 [{date, amount, key, notified, bubbled, in_window, expired}]。
    普通周期只有一条；多次设定日期每个日期一条。
    in_window 表示是否进入「提前天数」定义的提醒窗口——看板与托盘共用此判定。"""
    today = today or datetime.now()
    ct = rem.get("cycle_type")
    keys = notified_keys(rem)
    bubbled = notified_keys(rem, "last_bubbled")
    ahead = int(rem.get("ahead_days") or 0)
    tday = today.date()

    def make(ds, amount, key, dt, expired):
        trigger = dt.date() - timedelta(days=ahead)
        return {
            "date": ds,
            "amount": float(amount or 0),
            "key": key,
            "notified": key in keys,
            "bubbled": key in bubbled,
            "in_window": trigger <= tday <= dt.date(),
            "expired": expired,
        }

    if ct == "dates":
        ds = rem.get("dates")
        if ds is None:
            ds = date_rows if date_rows is not None else reminder_dates(rem["id"])
        items = []
        for d in ds:
            ds_str = (d.get("pay_date") or "").strip()
            if not ds_str:
                continue
            try:
                dt = datetime.strptime(ds_str, "%Y-%m-%d")
            except ValueError:
                continue
            items.append(make(ds_str, d.get("amount"), "dates-" + ds_str, dt,
                              dt.date() < tday))
        items.sort(key=lambda x: x["date"])
        return items
    t = target_date(rem, today)
    if not t:
        return []
    return [make(t.strftime("%Y-%m-%d"), rem.get("amount"), period_key(rem, t), t,
                 bool(ct == "specific" and t.date() < tday))]


def _contract_info(r):
    """合同有效期：剩余天数、是否进入到期提醒窗口"""
    info = {"contract_days_left": None, "contract_warn": False, "contract_expired": False}
    ce = (r.get("contract_end") or "").strip()
    if not ce:
        return info
    try:
        dt = datetime.strptime(ce, "%Y-%m-%d").date()
        left = (dt - datetime.now().date()).days
        ahead = int(r.get("contract_ahead_days") or 0)
        info["contract_days_left"] = left
        info["contract_expired"] = left < 0
        info["contract_warn"] = left <= ahead
    except ValueError:
        pass
    return info


def _load_rules(table, dates_table, today):
    """装载规则列表并计算看板所需的派生字段（周期付款与收款共用）"""
    rows = query("SELECT * FROM %s WHERE COALESCE(deleted_at,'')='' ORDER BY id" % table)
    for r in rows:
        r["dates"] = _rule_dates(dates_table, r["id"]) if r["cycle_type"] == "dates" else []
        items = due_items(r, today, date_rows=r["dates"])
        r["due_items"] = items
        pending = [it for it in items if not it["expired"] and not it["notified"]]
        if r["cycle_type"] == "dates":
            nxt = pending[0] if pending else None
            r["next_due"] = nxt["date"] if nxt else ""
            r["next_amount"] = nxt["amount"] if nxt else 0.0
        else:
            t = target_date(r, today)
            r["next_due"] = t.strftime("%Y-%m-%d") if t else ""
            r["next_amount"] = float(r.get("amount") or 0)
        r["expired"] = bool(items and all(it["expired"] for it in items))
        r["handled"] = bool(items and all(it["expired"] or it["notified"] for it in items))
        r["in_window"] = any(it["in_window"] and not it["expired"] and not it["notified"]
                             for it in items)
        r.update(_contract_info(r))
    return rows


def get_meta():
    """前端初始化所需的基础数据"""
    today = datetime.now()
    meta = {
        "categories": query("SELECT id,name,sort_order,enabled FROM categories ORDER BY sort_order"),
        "summaryWords": query("SELECT id,word,category_id,use_count FROM summary_words ORDER BY use_count DESC, word"),
        "reminders": _load_rules("reminders", "reminder_dates", today),
        "receivables": _load_rules("receivables", "receivable_dates", today),
        "receivableReceipts": list_receivable_receipts(),  # v1.36：收款处理记录
        "recordPayDue": record_pay_due_items(today),  # v1.35：记录级付款提醒
        "calendarReminders": list_calendar_reminders(),  # v1.37：自定义日历提醒
        "trashCount": len(list_trash()) + len(list_trash_rules()),
        "status": STATUS,
        "assetStatus": ASSET_STATUS,
    }
    meta["calendarAgenda"] = calendar_agenda(meta)
    return meta


def list_records(filters=None):
    """查询记录，带明细汇总金额；filters 为 dict"""
    filters = filters or {}
    sql = """SELECT r.*, COALESCE(SUM(d.amount),0) AS amount,
             c.name AS category_name,
             COUNT(d.id) AS detail_count
             FROM records r
             LEFT JOIN details d ON d.record_id = r.id
             LEFT JOIN categories c ON c.id = r.category_id
             WHERE 1=1"""
    params = []
    # 默认排除已删除记录；deleted=1 时只查回收站
    if filters.get("deleted"):
        sql += " AND COALESCE(r.deleted_at,'')<>''"
    else:
        sql += " AND COALESCE(r.deleted_at,'')=''"
    if filters.get("date_from"):
        sql += " AND r.date >= ?"; params.append(filters["date_from"])
    if filters.get("date_to"):
        sql += " AND r.date <= ?"; params.append(filters["date_to"])
    if filters.get("category_id"):
        sql += " AND r.category_id = ?"; params.append(int(filters["category_id"]))
    if filters.get("status"):
        sql += " AND r.status = ?"; params.append(filters["status"])
    # v1.25：报表按「费用摘要」文字筛选（只匹配摘要字段，不牵连备注/收款公司/明细）
    if filters.get("summary"):
        sql += " AND r.summary LIKE ?"; params.append("%" + filters["summary"] + "%")
    if filters.get("payee"):
        sql += " AND r.payee LIKE ?"; params.append("%" + filters["payee"] + "%")
    if filters.get("keyword"):
        kw = "%" + filters["keyword"] + "%"
        sql += " AND (r.summary LIKE ? OR r.note LIKE ? OR r.payee LIKE ? OR EXISTS(SELECT 1 FROM details d2 WHERE d2.record_id=r.id AND d2.description LIKE ?))"
        params.extend([kw, kw, kw, kw])
    sql += " GROUP BY r.id ORDER BY r.date DESC, r.id DESC"
    rows = query(sql, params)
    _attach_details(rows)
    return rows


def get_record(record_id):
    rows = list_records_for_ids([record_id])
    return rows[0] if rows else None


def list_records_for_ids(ids):
    if not ids:
        return []
    ph = ",".join("?" for _ in ids)
    sql = """SELECT r.*, COALESCE(SUM(d.amount),0) AS amount, c.name AS category_name
             FROM records r
             LEFT JOIN details d ON d.record_id=r.id
             LEFT JOIN categories c ON c.id=r.category_id
             WHERE r.id IN (%s) AND COALESCE(r.deleted_at,'')=''
             GROUP BY r.id ORDER BY r.date DESC, r.id DESC""" % ph
    rows = query(sql, ids)
    for row in rows:
        row["details"] = query(
            "SELECT id,description,amount,sort_order FROM details WHERE record_id=? ORDER BY sort_order,id",
            (row["id"],))
    return rows


def save_record(data, record_id=None):
    """新增或更新记录（含明细）。data: {date,summary,category_id,payee,note,status,details:[{description,amount}]}"""
    conn = connect()
    try:
        c = conn.cursor()
        now_s = now()
        # 编辑前读取旧值与旧明细，用于字段级变更日志与状态锁定
        old_row = _row_of(conn, "records", record_id) if record_id else None
        old_details = ([dict(x) for x in c.execute(
            "SELECT description,amount,sort_order FROM details WHERE record_id=? ORDER BY sort_order,id",
            (record_id,)).fetchall()] if record_id else [])
        # v1.32：状态为「待报销 / 待回票」时可编辑全部字段；其它状态仅允许变更「状态」与「备注」。
        # 锁定以原状态为准；若本次把状态改回待报销/待回票，则一并解除锁定。
        EDITABLE_STATUS = ("pending", "awaiting_invoice")
        new_status = data.get("status", "pending")
        locked = bool(old_row) and old_row.get("status") not in EDITABLE_STATUS \
                 and new_status not in EDITABLE_STATUS
        if locked:
            fields = (old_row.get("date"), old_row.get("summary", ""),
                      old_row.get("category_id") or 0, old_row.get("payee", ""),
                      data.get("note", "").strip(), new_status)
            details_in = [{"description": d["description"], "amount": d["amount"]} for d in old_details]
        else:
            fields = (data.get("date") or now()[:10], data.get("summary", "").strip(),
                      int(data.get("category_id") or 0), data.get("payee", "").strip(),
                      data.get("note", "").strip(), new_status)
            details_in = data.get("details", [])
        # v1.35：付款提醒日期/提前天数属操作属性，不受 v1.32 状态锁限制；报销结束自动清除
        pay_due_date = (data.get("pay_due_date") or "").strip()
        try:
            _a = data.get("pay_due_ahead")
            pay_due_ahead = int(3 if _a in (None, "") else _a)
        except (TypeError, ValueError):
            pay_due_ahead = 3
        pay_due_ahead = max(0, min(365, pay_due_ahead))
        if pay_due_date:
            try:
                datetime.strptime(pay_due_date, "%Y-%m-%d")
            except ValueError:
                raise ValueError("付款提醒日期不是有效日期：" + pay_due_date)
        if new_status == "done":
            pay_due_date = ""
        # 日期/提前天数未变时保留已通知、已处理标记；变化后允许重新提醒
        _same = bool(old_row) and (old_row.get("pay_due_date") or "") == pay_due_date \
                and int(old_row.get("pay_due_ahead") or 3) == pay_due_ahead
        pay_notified = (old_row.get("pay_due_notified") or "") if _same else ""
        pay_handled = (old_row.get("pay_due_handled") or "") if _same else ""
        old_map = {
            "date": old_row.get("date") if old_row else "",
            "summary": old_row.get("summary") if old_row else "",
            "category_id": old_row.get("category_id") if old_row else "",
            "payee": old_row.get("payee") if old_row else "",
            "note": old_row.get("note") if old_row else "",
            "status": old_row.get("status") if old_row else "",
            "details": "；".join("%s ¥%.2f" % (d["description"], d["amount"] or 0) for d in old_details),
            "pay_due_date": (old_row.get("pay_due_date") or "") if old_row else "",
            "pay_due_ahead": int(old_row.get("pay_due_ahead") or 3) if old_row else 3,
        }
        if record_id:
            c.execute("""UPDATE records SET date=?,summary=?,category_id=?,payee=?,note=?,status=?,
                         pay_due_date=?,pay_due_ahead=?,pay_due_notified=?,pay_due_handled=?,updated_at=?
                         WHERE id=?""",
                      fields + (pay_due_date, pay_due_ahead, pay_notified, pay_handled, now_s, record_id))
            c.execute("DELETE FROM details WHERE record_id=?", (record_id,))
            rid = record_id
        else:
            c.execute("""INSERT INTO records(date,summary,category_id,payee,note,status,
                         pay_due_date,pay_due_ahead,pay_due_notified,pay_due_handled,created_at,updated_at)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                      fields + (pay_due_date, pay_due_ahead, "", "", now_s, now_s))
            rid = c.lastrowid
        for i, d in enumerate(details_in):
            desc = (d.get("description") or "").strip()
            amt = float(d.get("amount") or 0)
            if not desc and amt == 0:
                continue
            c.execute("INSERT INTO details(record_id,description,amount,sort_order) VALUES(?,?,?,?)",
                      (rid, desc, amt, i))
        # 摘要词库沉淀
        word = fields[1]
        if word:
            c.execute("""INSERT INTO summary_words(word,category_id,use_count,updated_at)
                         VALUES(?,?,1,?)
                         ON CONFLICT(word) DO UPDATE SET
                           use_count=use_count+1, category_id=excluded.category_id, updated_at=excluded.updated_at""",
                      (word, fields[2], now_s))
        # 操作日志：费用记录新增/编辑（字段级）
        new_details = []
        for i, d in enumerate(details_in):
            desc = (d.get("description") or "").strip()
            amt = float(d.get("amount") or 0)
            if desc or amt:
                new_details.append("%s ¥%.2f" % (desc, amt))
        new_map = {
            "date": fields[0], "summary": fields[1], "category_id": fields[2],
            "payee": fields[3], "note": fields[4], "status": fields[5],
            "details": "；".join(new_details),
            "pay_due_date": pay_due_date, "pay_due_ahead": pay_due_ahead,
        }
        fmt = {"category_id": lambda v: _cat_name(conn, v) if v else "",
               "status": lambda v: _status_cn(v) if v else ""}
        changes = _diff_fields(old_map, new_map,
                               ["date", "summary", "category_id", "payee", "note", "status", "details",
                                "pay_due_date", "pay_due_ahead"], fmt)
        label = "费用记录 #%s「%s」" % (rid, fields[1])
        if old_row:
            log_changes(conn, "费用记录", "修改", label, changes, target_id=rid)
        else:
            log_event(conn, "费用记录", "新增", label,
                      "%s %s · %s · ¥%.2f" % (fields[0], fields[1], _cat_name(conn, fields[2]),
                                             sum(float(d.get("amount") or 0) for d in details_in)),
                      target_id=rid)
        conn.commit()
        return rid
    finally:
        conn.close()


def _attach_details(rows):
    """批量补齐记录明细，避免每条记录单独查一次库（N+1）。"""
    if not rows:
        return rows
    ids = [r["id"] for r in rows]
    buckets = {}
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        marks = ",".join("?" for _ in chunk)
        sql = ("SELECT id,record_id,description,amount,sort_order FROM details "
               "WHERE record_id IN (%s) ORDER BY record_id,sort_order,id" % marks)
        for d in query(sql, chunk):
            buckets.setdefault(d["record_id"], []).append({
                "id": d["id"], "description": d["description"],
                "amount": d["amount"], "sort_order": d["sort_order"]})
    for row in rows:
        row["details"] = buckets.get(row["id"], [])
    return rows


def list_trash():
    """回收站：已删除记录（含明细与金额），按删除时间倒序。"""
    rows = query("""SELECT r.*, COALESCE(SUM(d.amount),0) AS amount, c.name AS category_name
                    FROM records r
                    LEFT JOIN details d ON d.record_id=r.id
                    LEFT JOIN categories c ON c.id=r.category_id
                    WHERE COALESCE(r.deleted_at,'')<>''
                    GROUP BY r.id ORDER BY r.deleted_at DESC, r.id DESC""")
    return _attach_details(rows)


def delete_record(record_id):
    """仅待报销(pending)状态的记录可删除：软删除，移入回收站可恢复。

    v1.14：记录被移入回收站时，同步清除它所属的批量变更清单。
    """
    row = query("SELECT status FROM records WHERE id=? AND COALESCE(deleted_at,'')=''", (record_id,))
    if not row:
        return False, "记录不存在"
    if row[0]["status"] != "pending":
        return False, "只有「待报销」状态的记录可以删除，请先回退状态"
    t = now()
    conn = connect()
    try:
        c = conn.cursor()
        old_row = _row_of(conn, "records", record_id)
        c.execute("UPDATE records SET deleted_at=?,updated_at=? WHERE id=?", (t, t, record_id))
        _purge_batches_for_records(c, [record_id])
        label = "费用记录 #%s「%s」" % (record_id, (old_row or {}).get("summary", ""))
        log_changes(conn, "费用记录", "删除（回收站）", label,
                    [("deleted_at", "", "已删除")], target_id=record_id)
        conn.commit()
    finally:
        conn.close()
    return True, "已移入回收站，可在回收站恢复"


def restore_record(record_id):
    """从回收站恢复记录。"""
    row = query("SELECT id,summary FROM records WHERE id=? AND COALESCE(deleted_at,'')<>''", (record_id,))
    if not row:
        return False, "回收站中找不到该记录"
    conn = connect()
    try:
        conn.execute("UPDATE records SET deleted_at='',updated_at=? WHERE id=?", (now(), record_id))
        log_changes(conn, "费用记录", "恢复",
                    "费用记录 #%s「%s」" % (record_id, row[0]["summary"]),
                    [("deleted_at", "已删除", "")], target_id=record_id)
        conn.commit()
    finally:
        conn.close()
    return True, "已恢复"


def purge_record(record_id):
    """彻底删除回收站中的记录（不可恢复）。"""
    row = query("SELECT id,summary FROM records WHERE id=? AND COALESCE(deleted_at,'')<>''", (record_id,))
    if not row:
        return False, "回收站中找不到该记录"
    conn = connect()
    try:
        c = conn.cursor()
        c.execute("DELETE FROM details WHERE record_id=?", (record_id,))
        c.execute("DELETE FROM status_log WHERE record_id=?", (record_id,))
        c.execute("DELETE FROM attachments WHERE record_id=?", (record_id,))
        c.execute("DELETE FROM records WHERE id=?", (record_id,))
        log_event(conn, "费用记录", "彻底删除",
                  "费用记录 #%s「%s」" % (record_id, row[0]["summary"]),
                  "从回收站彻底删除，不可恢复", target_id=record_id)
        conn.commit()
    finally:
        conn.close()
    # v1.33：记录彻底删除时，同步删掉它的附件文件
    try:
        import attachments as _att
        _att.remove_record_dir(record_id)
    except Exception:
        pass
    return True, "已彻底删除"


def _purge_batches_for_records(c, ids):
    """v1.14：这些记录后期变更状态（或被删除）时，自动清除其所属的整份变更清单。

    清单代表「本次一起提交、当前仍在途的一批记录」，批次内任意记录状态再变动，
    整份清单即视为处理完毕、自动清除；明细靠外键级联删除。
    返回被清除的清单数量。
    """
    clean = []
    for i in (ids or []):
        try:
            rid = int(i)
        except (TypeError, ValueError):
            continue
        if rid not in clean:
            clean.append(rid)
    if not clean:
        return 0
    ph = ",".join("?" for _ in clean)
    bids = [r[0] for r in c.execute(
        "SELECT DISTINCT batch_id FROM status_batch_items WHERE record_id IN (%s)" % ph,
        clean).fetchall()]
    if not bids:
        return 0
    bph = ",".join("?" for _ in bids)
    c.execute("DELETE FROM status_batches WHERE id IN (%s)" % bph, bids)
    log_event(c.connection, "变更清单", "自动清除",
              "变更清单（关联记录状态变更/删除）",
              "关联记录状态变更，自动清除 %d 份清单" % len(bids))
    return len(bids)


def _money_text(v):
    """与前端 money() 一致的金额文本：¥1,234.00"""
    try:
        return "¥{:,.2f}".format(float(v or 0))
    except (TypeError, ValueError):
        return "¥0.00"


def set_record_pay_reminder(ids, due_date, ahead_days=3):
    """v1.35：给勾选的费用记录批量设置/清除付款提醒日期。
    due_date 为空表示清除；非法日期抛 ValueError（前端分段日期已校验，后端兜底）。
    报销结束状态的记录不会被设置提醒。返回 (changed, cleared)。"""
    due = (due_date or "").strip()
    if due:
        try:
            datetime.strptime(due, "%Y-%m-%d")
        except ValueError:
            raise ValueError("付款提醒日期不是有效日期：" + due)
    try:
        _a = ahead_days
        ahead = int(3 if _a in (None, "") else _a)
    except (TypeError, ValueError):
        ahead = 3
    ahead = max(0, min(365, ahead))
    clean_ids = []
    for i in (ids or []):
        try:
            rid = int(i)
        except (TypeError, ValueError):
            continue
        if rid not in clean_ids:
            clean_ids.append(rid)
    if not clean_ids:
        return 0, 0
    conn = connect()
    try:
        c = conn.cursor()
        changed = cleared = 0
        for rid in clean_ids:
            row = c.execute("""SELECT id,summary,status,pay_due_date,pay_due_ahead,pay_due_notified,pay_due_handled
                               FROM records WHERE id=? AND COALESCE(deleted_at,'')=''""", (rid,)).fetchone()
            if not row:
                continue
            old = dict(row)
            old_date = old["pay_due_date"] or ""
            old_ahead = int(old["pay_due_ahead"] or 3)
            new_date = due if (due and old["status"] != "done") else ""
            new_ahead = ahead if due else old_ahead
            same = new_date and old_date == new_date and old_ahead == new_ahead
            notified = (old["pay_due_notified"] or "") if same else ""
            handled = (old["pay_due_handled"] or "") if same else ""
            c.execute("""UPDATE records SET pay_due_date=?,pay_due_ahead=?,pay_due_notified=?,
                         pay_due_handled=?,updated_at=? WHERE id=?""",
                      (new_date, new_ahead, notified, handled, now(), rid))
            if old_date != new_date or old_ahead != new_ahead:
                log_changes(conn, "费用记录", "付款提醒",
                            "费用记录 #%s「%s」" % (rid, old["summary"]),
                            [("pay_due_date", old_date, new_date),
                             ("pay_due_ahead", old_ahead, new_ahead)],
                            detail="" if due else "清除付款提醒", target_id=rid)
            if due:
                changed += 1
            else:
                cleared += 1
        conn.commit()
        return changed, cleared
    finally:
        conn.close()


def set_record_pay_notified(rid, key):
    """v1.35：记录已弹托盘气泡，避免同一提醒重复通知。"""
    conn = connect()
    try:
        conn.execute("UPDATE records SET pay_due_notified=? WHERE id=?", (key or "", rid))
        conn.commit()
    finally:
        conn.close()


def mark_record_pay_handled(rid, key):
    """v1.35：看板点「处理」后不再提醒（保留日期，日期变更可重新触发）。"""
    conn = connect()
    try:
        cur = conn.execute("UPDATE records SET pay_due_handled=? WHERE id=?", (key or "", rid))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def record_pay_due_items(today=None):
    """v1.35：记录级付款提醒条目，看板与托盘共用同一口径。
    进入窗口 = 今天在 [应付日-提前天数, 应付日] 内且未过期、未处理。"""
    t = (today or datetime.now()).date()
    rows = query("""SELECT r.id,r.summary,r.pay_due_date,r.pay_due_ahead,r.pay_due_notified,r.pay_due_handled,
                    COALESCE(SUM(d.amount),0) AS amount
                    FROM records r LEFT JOIN details d ON d.record_id=r.id
                    WHERE COALESCE(r.deleted_at,'')='' AND COALESCE(r.pay_due_date,'')<>'' AND r.status<>'done'
                    GROUP BY r.id ORDER BY r.pay_due_date,r.id""")
    out = []
    for r in rows:
        ds = (r["pay_due_date"] or "").strip()
        try:
            dt = datetime.strptime(ds, "%Y-%m-%d").date()
        except ValueError:
            continue
        ahead = int(r["pay_due_ahead"] or 0)
        left = (dt - t).days
        key = "%s-%d" % (ds, ahead)
        out.append({
            "id": r["id"], "summary": r["summary"], "pay_due_date": ds,
            "pay_due_ahead": ahead, "amount": float(r["amount"] or 0),
            "key": key, "left": left,
            "in_window": 0 <= left <= ahead,
            "notified": (r["pay_due_notified"] or "") == key,
            "handled": (r["pay_due_handled"] or "") == key,
        })
    return out


def change_status_with_batch(ids, target_status, make_list=False):
    """批量变更状态并写变更日志。

    make_list=True 且目标状态为「已提交」时，把「本次同时勾选」的记录做成一个变更清单：
      - 清单名称 = 勾选时这些记录的汇总金额（后端按记录金额重算，权威）；
      - 清单明细 = 勾选时每条记录的快照（费用发生日期、摘要、类别、
        收款公司、金额、变更前后状态），记录日后被修改或删除也不影响回看；
      - 只收录勾选且有效（未软删除）的记录，重复 id 自动去重。
    任何记录后期再次变更状态（含单条回退、批量变更）或被删除时，
    其所属清单自动清除（v1.14）。
    返回 {"changed": 变更条数, "batch": 清单或 None, "purged": 自动清除的清单数}。
    """
    if target_status not in STATUS:
        raise ValueError("未知状态: " + str(target_status))
    clean_ids = []
    for i in (ids or []):
        try:
            rid = int(i)
        except (TypeError, ValueError):
            continue
        if rid not in clean_ids:
            clean_ids.append(rid)
    if not clean_ids:
        return {"changed": 0, "batch": None}
    conn = connect()
    try:
        c = conn.cursor()
        t = now()
        rows = []
        for rid in clean_ids:
            row = c.execute("""SELECT r.id, r.date, r.summary, r.payee, r.status,
                               COALESCE(r.pay_due_date,'') AS pay_due_date,
                               COALESCE(c2.name,'') AS category_name,
                               COALESCE(SUM(d.amount),0) AS amount
                               FROM records r
                               LEFT JOIN categories c2 ON c2.id=r.category_id
                               LEFT JOIN details d ON d.record_id=r.id
                               WHERE r.id=? AND COALESCE(r.deleted_at,'')=''
                               GROUP BY r.id""", (rid,)).fetchone()
            if row:
                rows.append(dict(row))
        changed = 0
        changed_ids = []
        for r in rows:
            old = r["status"]
            if old == target_status:
                continue
            c.execute("UPDATE records SET status=?,updated_at=? WHERE id=?", (target_status, t, r["id"]))
            # v1.35：报销结束视为流程完成，自动清除该记录的付款提醒，并留字段级日志
            if target_status == "done" and (r.get("pay_due_date") or ""):
                c.execute("UPDATE records SET pay_due_date='',pay_due_notified='',pay_due_handled='' WHERE id=?",
                          (r["id"],))
                log_changes(conn, "费用记录", "付款提醒",
                            "费用记录 #%s「%s」" % (r["id"], r["summary"]),
                            [("pay_due_date", r["pay_due_date"], "")],
                            detail="报销结束自动清除付款提醒", target_id=r["id"])
            c.execute("INSERT INTO status_log(record_id,from_status,to_status,changed_at) VALUES(?,?,?,?)",
                      (r["id"], old, target_status, t))
            log_changes(conn, "费用记录", "状态变更",
                        "费用记录 #%s「%s」" % (r["id"], r["summary"]),
                        [("status", _status_cn(old), _status_cn(target_status))],
                        target_id=r["id"])
            changed += 1
            changed_ids.append(r["id"])
        # v1.14：后期变更状态后，自动清除这些记录所属的旧清单（先清后建，不影响本次新清单）
        purged = _purge_batches_for_records(c, changed_ids)
        batch = None
        # 只有批量变更为「已提交」才生成清单；其它目标状态一律不生成
        if make_list and target_status == "submitted" and rows:
            amount = round(sum(float(r["amount"] or 0) for r in rows), 2)
            name = _money_text(amount)
            cur = c.execute(
                "INSERT INTO status_batches(name,amount,target_status,item_count,created_at) VALUES(?,?,?,?,?)",
                (name, amount, target_status, len(rows), t))
            bid = cur.lastrowid
            for r in rows:
                c.execute("""INSERT INTO status_batch_items
                             (batch_id,record_id,date,summary,category_name,payee,amount,from_status,to_status)
                             VALUES(?,?,?,?,?,?,?,?,?)""",
                          (bid, r["id"], r["date"], r["summary"], r["category_name"], r["payee"],
                           float(r["amount"] or 0), r["status"], target_status))
            log_event(conn, "变更清单", "生成",
                      "变更清单 #%s「%s」" % (bid, name),
                      "批量提交 %d 条记录，目标状态「%s」，合计 ¥%.2f" %
                      (len(rows), _status_cn(target_status), amount), target_id=bid)
            batch = {"id": bid, "name": name, "amount": amount,
                     "target_status": target_status, "item_count": len(rows), "created_at": t}
        conn.commit()
        return {"changed": changed, "batch": batch, "purged": purged}
    finally:
        conn.close()


def change_status(ids, target_status):
    """兼容旧调用：批量变更状态，只返回变更条数（不生成清单）。"""
    return change_status_with_batch(ids, target_status, False)["changed"]


def list_status_batches():
    """变更清单（最新在前），含每条清单的记录快照明细。"""
    batches = query("SELECT * FROM status_batches ORDER BY id DESC")
    for b in batches:
        b["items"] = query("SELECT * FROM status_batch_items WHERE batch_id=? ORDER BY id", (b["id"],))
    return batches


def delete_status_batch(batch_id):
    """删除清单本身（明细级联删除），不影响任何费用记录。"""
    conn = connect()
    try:
        old = _row_of(conn, "status_batches", batch_id)
        cur = conn.execute("DELETE FROM status_batches WHERE id=?", (batch_id,))
        if cur.rowcount:
            log_event(conn, "变更清单", "删除",
                      "变更清单 #%s「%s」" % (batch_id, (old or {}).get("name", "")),
                      "删除清单本身（不影响费用记录）", target_id=batch_id)
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


SAVED_LIST_FILTER_KEYS = ("date_from", "date_to", "category_id", "status", "payee", "keyword")


def _clean_filters(filters):
    """只保留允许的筛选条件键，统一为去空白的字符串，避免存入无关/危险内容。"""
    f = filters if isinstance(filters, dict) else {}
    return {k: str(f.get(k) if f.get(k) is not None else "").strip()
            for k in SAVED_LIST_FILTER_KEYS}


def list_saved_lists():
    """v1.14：已保存的筛选条件列表（页签），按保存顺序。"""
    rows = query("SELECT * FROM saved_lists ORDER BY sort_order,id")
    out = []
    for r in rows:
        d = dict(r)
        try:
            raw = json.loads(d.get("filters") or "{}")
        except (ValueError, TypeError):
            raw = {}
        d["filters"] = _clean_filters(raw)
        out.append(d)
    return out


def add_saved_list(name, filters):
    name = (name or "").strip()
    if not name:
        raise ValueError("列表名称不能为空")
    if len(name) > 40:
        raise ValueError("列表名称不能超过 40 个字")
    f = _clean_filters(filters)
    conn = connect()
    try:
        c = conn.cursor()
        sort_order = c.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM saved_lists").fetchone()[0]
        cur = c.execute("INSERT INTO saved_lists(name,filters,sort_order,created_at) VALUES(?,?,?,?)",
                        (name, json.dumps(f, ensure_ascii=False), sort_order, now()))
        log_event(conn, "命名列表", "新增", "命名列表「%s」" % name,
                  "保存筛选条件：%s" % (f or "全部记录"), target_id=cur.lastrowid)
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def rename_saved_list(list_id, name):
    name = (name or "").strip()
    if not name:
        raise ValueError("列表名称不能为空")
    if len(name) > 40:
        raise ValueError("列表名称不能超过 40 个字")
    conn = connect()
    try:
        old = _row_of(conn, "saved_lists", int(list_id))
        cur = conn.execute("UPDATE saved_lists SET name=? WHERE id=?", (name, int(list_id)))
        if cur.rowcount:
            log_changes(conn, "命名列表", "重命名",
                        "命名列表 #%s" % list_id,
                        [("name", (old or {}).get("name", ""), name)], target_id=list_id)
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def delete_saved_list(list_id):
    """只删除这个命名列表（保存的条件），不影响任何费用记录或清单。"""
    conn = connect()
    try:
        old = _row_of(conn, "saved_lists", int(list_id))
        cur = conn.execute("DELETE FROM saved_lists WHERE id=?", (int(list_id),))
        if cur.rowcount:
            log_event(conn, "命名列表", "删除",
                      "命名列表「%s」" % (old or {}).get("name", ""),
                      "删除保存的筛选条件", target_id=list_id)
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def save_summary_word(word, category_id):
    conn = connect()
    try:
        existing = query("SELECT id,category_id,use_count FROM summary_words WHERE word=?", (word,))
        conn.execute("""INSERT INTO summary_words(word,category_id,use_count,updated_at) VALUES(?,?,1,?)
                   ON CONFLICT(word) DO UPDATE SET category_id=excluded.category_id, updated_at=excluded.updated_at""",
                     (word, category_id, now()))
        wid = (existing[0]["id"] if existing else
               (conn.execute("SELECT id FROM summary_words WHERE word=?", (word,)).fetchone() or [0])[0])
        if existing:
            log_changes(conn, "常用摘要词", "修改", "摘要词「%s」" % word,
                        [("category_id", _cat_name(conn, existing[0]["category_id"]),
                          _cat_name(conn, category_id))], target_id=wid)
        else:
            log_event(conn, "常用摘要词", "新增", "摘要词「%s」" % word,
                      "归类「%s」" % _cat_name(conn, category_id), target_id=wid)
        conn.commit()
    finally:
        conn.close()


def delete_summary_word(word_id):
    conn = connect()
    try:
        row = query("SELECT word FROM summary_words WHERE id=?", (word_id,))
        conn.execute("DELETE FROM summary_words WHERE id=?", (word_id,))
        if row:
            log_event(conn, "常用摘要词", "删除", "摘要词「%s」" % row[0]["word"],
                      "从词库删除", target_id=word_id)
        conn.commit()
    finally:
        conn.close()


def delete_summary_words(ids):
    """v1.12：词库批量删除（勾选 / 全选），返回删除条数。"""
    clean = []
    for wid in ids or []:
        try:
            clean.append(int(wid))
        except (TypeError, ValueError):
            continue
    if not clean:
        return 0
    conn = connect()
    try:
        ph = ",".join("?" for _ in clean)
        words = [r[0] for r in conn.execute("SELECT word FROM summary_words WHERE id IN (%s)" % ph, clean).fetchall()]
        cur = conn.execute("DELETE FROM summary_words WHERE id IN (%s)" % ph, clean)
        if cur.rowcount:
            log_event(conn, "常用摘要词", "批量删除", "常用摘要词（%d 条）" % cur.rowcount,
                      "删除：%s" % "、".join("「%s」" % w for w in words))
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


# ===== v1.12：回收站扩展到「周期付款 / 收款」规则 =====
# kind 与规则表的对应关系；record 类型沿用 records 表的旧函数。
_RULE_TABLES = {
    "reminder":   ("reminders",   "reminder_dates",   "周期付款"),
    "receivable": ("receivables", "receivable_dates", "收款合同"),
}


def _rule_table(kind):
    return _RULE_TABLES.get(kind, _RULE_TABLES["reminder"])


def list_trash_rules():
    """回收站中已删除的周期付款 / 收款规则（统一条目结构，供前端合并展示）。"""
    items = []
    for kind, (table, _dates_table, label) in _RULE_TABLES.items():
        rows = query("SELECT * FROM %s WHERE COALESCE(deleted_at,'')<>'' "
                     "ORDER BY deleted_at DESC, id DESC" % table)
        for r in rows:
            bits = []
            if (r.get("payer") or "").strip():
                bits.append("付款方：" + r["payer"].strip())
            if (r.get("contract_end") or "").strip():
                bits.append("合同至 " + r["contract_end"].strip())
            amt = float(r.get("amount") or 0)
            if amt:
                bits.append("金额 ¥%.2f" % amt)
            if (r.get("summary") or "").strip():
                bits.append("摘要：" + r["summary"].strip())
            if (r.get("note") or "").strip():
                bits.append("备注：" + r["note"].strip())
            items.append({
                "kind": kind, "id": r["id"], "label": label,
                "name": r.get("name") or "", "desc": " · ".join(bits),
                "deleted_at": r.get("deleted_at") or "",
                "cycle_type": r.get("cycle_type") or "",
            })
    return items


def _rule_module(kind):
    return "收款" if kind == "receivable" else "周期付款"


def trash_rule(kind, rid):
    """把规则移入回收站：软删除，保留「设定日期（多次）」等数据以便恢复。"""
    table = _rule_table(kind)[0]
    row = query("SELECT id,name FROM %s WHERE id=? AND COALESCE(deleted_at,'')=''" % table, (rid,))
    if not row:
        return False, "规则不存在或已在回收站"
    conn = connect()
    try:
        conn.execute("UPDATE %s SET deleted_at=? WHERE id=?" % table, (now(), rid))
        log_changes(conn, _rule_module(kind), "删除（回收站）",
                    "%s「%s」" % (_rule_module(kind), row[0]["name"]),
                    [("deleted_at", "", "已删除")], target_id=rid)
        conn.commit()
    finally:
        conn.close()
    return True, "已移入回收站，可在回收站恢复"


def restore_trash_item(kind, rid):
    """恢复回收站中的一项：记录或规则。"""
    if kind == "record":
        return restore_record(rid)
    table = _rule_table(kind)[0]
    row = query("SELECT id,name FROM %s WHERE id=? AND COALESCE(deleted_at,'')<>''" % table, (rid,))
    if not row:
        return False, "回收站中找不到该项"
    conn = connect()
    try:
        conn.execute("UPDATE %s SET deleted_at='' WHERE id=?" % table, (rid,))
        log_changes(conn, _rule_module(kind), "恢复",
                    "%s「%s」" % (_rule_module(kind), row[0]["name"]),
                    [("deleted_at", "已删除", "")], target_id=rid)
        conn.commit()
    finally:
        conn.close()
    return True, "已恢复"


def purge_trash_item(kind, rid):
    """彻底删除回收站中的一项（不可恢复），规则连带清理多次日期。"""
    if kind == "record":
        return purge_record(rid)
    table, dates_table, _label = _rule_table(kind)
    row = query("SELECT id,name FROM %s WHERE id=? AND COALESCE(deleted_at,'')<>''" % table, (rid,))
    if not row:
        return False, "回收站中找不到该项"
    conn = connect()
    try:
        c = conn.cursor()
        c.execute("DELETE FROM %s WHERE reminder_id=?" % dates_table, (rid,))
        c.execute("DELETE FROM %s WHERE id=?" % table, (rid,))
        log_event(conn, _rule_module(kind), "彻底删除",
                  "%s「%s」" % (_rule_module(kind), row[0]["name"]),
                  "从回收站彻底删除，不可恢复", target_id=rid)
        conn.commit()
    finally:
        conn.close()
    return True, "已彻底删除"


def _trash_batch(items, fn):
    changed = 0
    for it in items or []:
        kind = (it.get("kind") or "record")
        try:
            rid = int(it.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if not rid:
            continue
        ok, _msg = fn(kind, rid)
        if ok:
            changed += 1
    return changed


def restore_trash_items(items):
    """批量恢复（勾选 / 全选后一次提交）。"""
    return _trash_batch(items, restore_trash_item)


def purge_trash_items(items):
    """批量彻底清除（勾选 / 全选 / 清空回收站）。"""
    return _trash_batch(items, purge_trash_item)


def _save_rule(table, dates_table, data, rid=None, extra=None):
    """保存周期付款 / 收款规则，含金额、多次设定日期、合同有效期。"""
    ct = data.get("cycle_type", "monthly")
    rid = rid or data.get("id") or None
    vals = {
        "name": data.get("name", "").strip(),
        "summary": data.get("summary", "").strip(),
        "note": data.get("note", "").strip(),
        "cycle_type": ct,
        "specific_date": (data.get("specific_date") or "").strip(),
        "amount": float(data.get("amount") or 0),
        "day": int(data.get("day") or 1),
        "month": int(data.get("month") or 1),
        "ahead_days": int(data.get("ahead_days") or 0),
        "enabled": int(bool(data.get("enabled", True))),
        "contract_start": (data.get("contract_start") or "").strip(),
        "contract_end": (data.get("contract_end") or "").strip(),
        "contract_ahead_days": int(data.get("contract_ahead_days") or 0),
    }
    vals.update(extra or {})
    cols = list(vals.keys())
    module = "收款" if table == "receivables" else "周期付款"
    conn = connect()
    try:
        c = conn.cursor()
        old_row = _row_of(conn, table, rid) if rid else None
        old_dates = ([dict(x) for x in c.execute(
            "SELECT pay_date,amount FROM %s WHERE reminder_id=? ORDER BY sort_order,id" % dates_table,
            (rid,)).fetchall()] if rid else [])
        if rid:
            c.execute("UPDATE %s SET %s WHERE id=?" % (table, ",".join("%s=?" % k for k in cols)),
                      tuple(vals[k] for k in cols) + (rid,))
            new_id = rid
        else:
            cur = c.execute("INSERT INTO %s(%s) VALUES(%s)" %
                            (table, ",".join(cols), ",".join("?" for _ in cols)),
                            tuple(vals[k] for k in cols))
            new_id = cur.lastrowid
        # 切换周期类型时清理旧的多次日期，避免残留
        c.execute("DELETE FROM %s WHERE reminder_id=?" % dates_table, (new_id,))
        if ct == "dates":
            for i, d in enumerate(data.get("dates") or []):
                pd = (d.get("date") or "").strip()
                if not pd:
                    continue
                c.execute("INSERT INTO %s(reminder_id,pay_date,amount,sort_order) VALUES(?,?,?,?)" % dates_table,
                          (new_id, pd, float(d.get("amount") or 0), i))
        # 操作日志（字段级）
        track = ["name", "summary", "note", "cycle_type", "specific_date", "amount", "day", "month",
                 "ahead_days", "enabled", "contract_start", "contract_end", "contract_ahead_days"]
        if "category_id" in cols:
            track.append("category_id")
        if "payer" in cols:
            track.append("payer")
        fmt = {"category_id": lambda v: _cat_name(conn, v) if v else "",
               "enabled": lambda v: "是" if int(v or 0) else "否",
               "cycle_type": lambda v: {"monthly": "每月", "yearly": "每年", "dates": "指定日期"}.get(v, v or "")}
        old_map = old_row or {}
        old_map = dict(old_map)
        old_map["dates"] = "；".join("%s ¥%.2f" % (d["pay_date"], d["amount"] or 0) for d in old_dates)
        new_map = dict(vals)
        new_dates = data.get("dates") or [] if ct == "dates" else []
        new_map["dates"] = "；".join("%s ¥%.2f" % ((d.get("date") or "").strip(), float(d.get("amount") or 0))
                                   for d in new_dates if (d.get("date") or "").strip())
        label = "%s #%s「%s」" % (module, new_id, vals.get("name", ""))
        if old_row:
            log_changes(conn, module, "修改", label,
                        _diff_fields(old_map, new_map, track + ["dates"], fmt), target_id=new_id)
        else:
            log_event(conn, module, "新增", label,
                      "新增%s，金额 ¥%.2f" % (module, vals.get("amount", 0)), target_id=new_id)
        conn.commit()
        return new_id
    finally:
        conn.close()


def save_reminder(data, rid=None):
    return _save_rule("reminders", "reminder_dates", data, rid,
                      {"category_id": int(data.get("category_id") or 0)})


def save_receivable(data, rid=None):
    return _save_rule("receivables", "receivable_dates", data, rid,
                      {"payer": (data.get("payer") or "").strip()})


def _delete_rule(table, dates_table, rid):
    module = "收款" if table == "receivables" else "周期付款"
    conn = connect()
    try:
        old = _row_of(conn, table, rid)
        conn.execute("DELETE FROM %s WHERE reminder_id=?" % dates_table, (rid,))
        if table == "receivables":
            conn.execute("DELETE FROM receivable_receipts WHERE rule_id=?", (rid,))
        conn.execute("DELETE FROM %s WHERE id=?" % table, (rid,))
        if old:
            log_event(conn, module, "彻底删除",
                      "%s「%s」" % (module, old.get("name", "")), "删除规则及其设定日期",
                      target_id=rid)
        conn.commit()
    finally:
        conn.close()


def delete_reminder(rid):
    _delete_rule("reminders", "reminder_dates", rid)


def delete_receivable(rid):
    _delete_rule("receivables", "receivable_dates", rid)


# ---------- v1.16 资产管理 ----------
def _compute_next_card_no(prefix, start_no):
    """按前缀与开始序号算出下一个未被占用的卡片编号。
    扫描含软删除的全部行：编号一旦用过（即使资产已删除）也不重复分配，避免恢复时撞车。
    开始序号是编号起点；若小于库内同前缀最大序号、或该号已被占用，则自动顺延到不冲突的号。"""
    pat = re.compile(r"^%s(\d+)$" % re.escape(prefix), re.IGNORECASE)
    used = set()
    mx = 0
    for r in query("SELECT card_no FROM asset_items"):
        m = pat.match((r.get("card_no") or "").strip())
        if m:
            n = int(m.group(1))
            used.add(n)
            if n > mx:
                mx = n
    n = max(int(start_no or 1), mx + 1)
    while n in used:
        n += 1
    return "%s%0*d" % (prefix, ASSET_NO_DIGITS, n)


def _compute_next_asset_no(prefix, start_no, year=None):
    """资产编号：前缀 + 当年年份 + 4 位序号（如 BY20260001）。
    只与「同前缀 + 同年份」的现有编号比较，取最大序号 +1 且避开已用号；
    扫描含软删除的全部行，编号用过即不再分配（避免恢复时撞车）。"""
    y = str(year or datetime.now().year)
    pat = re.compile(r"^%s%s(\d+)$" % (re.escape(prefix), re.escape(y)), re.IGNORECASE)
    used = set()
    mx = 0
    for r in query("SELECT asset_no FROM asset_items"):
        m = pat.match((r.get("asset_no") or "").strip())
        if m:
            n = int(m.group(1))
            used.add(n)
            if n > mx:
                mx = n
    n = max(int(start_no or 1), mx + 1)
    while n in used:
        n += 1
    return "%s%s%0*d" % (prefix, y, ASSET_NO_DIGITS, n)


def _check_prefix(p, label="前缀"):
    p = str(p if p is not None else "").strip()
    if not p:
        raise ValueError(label + "不能为空")
    if len(p) > 8:
        raise ValueError(label + "最多 8 个字符")
    if not re.match(r"^[A-Za-z0-9\u4e00-\u9fa5_-]+$", p):
        raise ValueError(label + "只能使用字母、数字、汉字、下划线或短横线")
    return p


def _check_start_no(n, label="开始序号"):
    try:
        v = int(str(n).strip())
    except (TypeError, ValueError):
        raise ValueError(label + "必须是正整数")
    if v < 1 or v > 999999:
        raise ValueError(label + "须在 1～999999 之间")
    return v


def get_asset_rule():
    """读取资产编码规则（卡片编号前缀/起始序号 + 资产编号前缀/起始序号），
    并附带按当前规则算出的下一个卡片编号与资产编号。"""
    row = (query("SELECT prefix,start_no,asset_prefix,asset_start_no,updated_at "
                 "FROM asset_rule WHERE id=1") or [{}])[0]
    prefix = _check_prefix_default(row.get("prefix"), DEFAULT_ASSET_PREFIX)
    start_no = _check_start_default(row.get("start_no"), DEFAULT_ASSET_START_NO)
    aprefix = _check_prefix_default(row.get("asset_prefix"), DEFAULT_ASSET_NO_PREFIX)
    astart = _check_start_default(row.get("asset_start_no"), DEFAULT_ASSET_NO_START_NO)
    year = datetime.now().year
    return {
        "prefix": prefix,
        "start_no": start_no,
        "asset_prefix": aprefix,
        "asset_start_no": astart,
        "asset_year": year,
        "digits": ASSET_NO_DIGITS,
        "next_no": _compute_next_card_no(prefix, start_no),
        "next_asset_no": _compute_next_asset_no(aprefix, astart, year),
        "updated_at": row.get("updated_at") or "",
    }


def _check_prefix_default(v, default):
    p = str(v if v is not None else "").strip()
    return p or default


def _check_start_default(v, default):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return default


def save_asset_rule(prefix, start_no, asset_prefix=None, asset_start_no=None):
    """更新资产编码规则；校验前缀与开始序号，返回最新规则（含两个下一个编号）。
    兼容旧调用：只传卡片编号前缀/起始序号时，资产编号规则保持不变。"""
    p = _check_prefix(prefix, "卡片编号前缀")
    n = _check_start_no(start_no, "开始序号")
    old = get_asset_rule()
    ap = _check_prefix(asset_prefix if asset_prefix is not None else old["asset_prefix"], "资产编号前缀")
    an = _check_start_no(asset_start_no if asset_start_no is not None else old["asset_start_no"], "资产编号开始序号")
    conn = connect()
    try:
        exists = conn.execute("SELECT id FROM asset_rule WHERE id=1").fetchone()
        if not exists:
            conn.execute("INSERT INTO asset_rule(id,prefix,start_no,asset_prefix,asset_start_no,updated_at) "
                         "VALUES(1,?,?,?,?,?)", (p, n, ap, an, now()))
            log_event(conn, "资产编码规则", "新增", "资产编码规则",
                      "卡片前缀 %s 起 %d；资产前缀 %s 起 %d" % (p, n, ap, an), target_id=1)
        else:
            conn.execute("UPDATE asset_rule SET prefix=?,start_no=?,asset_prefix=?,asset_start_no=?,updated_at=? WHERE id=1",
                         (p, n, ap, an, now()))
            log_changes(conn, "资产编码规则", "修改", "资产编码规则",
                        [("prefix", old["prefix"], p), ("start_no", old["start_no"], n),
                         ("asset_prefix", old["asset_prefix"], ap),
                         ("asset_start_no", old["asset_start_no"], an)], target_id=1)
        conn.commit()
    finally:
        conn.close()
    return get_asset_rule()


def next_card_no():
    """新建资产时取号：按当前卡片编号规则（前缀 + 开始序号）生成下一个编号。"""
    rule = get_asset_rule()
    return _compute_next_card_no(rule["prefix"], rule["start_no"])


def next_asset_no():
    """新建资产时取号：按当前资产编号规则（前缀 + 年份 + 开始序号）生成下一个编号。"""
    rule = get_asset_rule()
    return _compute_next_asset_no(rule["asset_prefix"], rule["asset_start_no"], rule["asset_year"])


def import_assets(rows, start_seq=1):
    """批量导入资产（单事务）。rows 为按 ASSET_IMPORT_COLUMNS 组装好的 dict 列表。
    start_seq 为兼容旧调用保留的占位参数，v1.24 起不再使用（序号字段已移除）。
    严格校验：状态、编号非空、批次内重复、与库中已有编号冲突；任一错误整体回滚不导入。"""
    if not rows:
        return {"inserted": 0}
    existing = {}
    for r in query("SELECT card_no,asset_no,name FROM asset_items"):
        existing[("card_no", (r.get("card_no") or "").strip())] = r.get("name") or ""
        existing[("asset_no", (r.get("asset_no") or "").strip())] = r.get("name") or ""
    prepared = []
    seen = {}
    for idx, raw in enumerate(rows, 1):
        data = dict(raw or {})
        vals = {}
        for k in ASSET_TEXT_FIELDS:
            v = data.get(k)
            vals[k] = "" if v is None else str(v).strip()
        for k in ASSET_NUM_FIELDS:
            try:
                vals[k] = float(data.get(k) or 0)
            except (TypeError, ValueError):
                raise ValueError("第 %d 行「%s」不是数字" % (idx, k))
        if not vals["card_no"]:
            raise ValueError("第 %d 行卡片编号为空" % idx)
        if not vals["asset_no"]:
            raise ValueError("第 %d 行资产编号为空" % idx)
        if not vals["status"]:
            vals["status"] = ASSET_STATUS[0]
        if vals["status"] not in ASSET_STATUS:
            raise ValueError("第 %d 行状态「%s」不在四状态内" % (idx, vals["status"]))
        for field, label in (("card_no", "卡片编号"), ("asset_no", "资产编号")):
            key = (field, vals[field])
            if key in seen:
                raise ValueError("第 %d 行与第 %d 行%s重复：%s" %
                                 (idx, seen[key], label, vals[field]))
            if key in existing:
                raise ValueError("第 %d 行%s「%s」已存在（%s），不能导入" %
                                 (idx, label, vals[field], existing[key] or "已有资产"))
            seen[key] = idx
        prepared.append(vals)
    cols = ASSET_FIELDS
    placeholders = ",".join("?" for _ in cols)
    conn = connect()
    try:
        c = conn.cursor()
        t = now()
        c.executemany(
            "INSERT INTO asset_items(%s,deleted_at,created_at,updated_at) VALUES(%s,'',?,?)" %
            (",".join(cols), placeholders),
            [[v[k] for k in cols] + [t, t] for v in prepared])
        log_event(conn, "资产", "批量导入", "资产（导入 %d 条）" % len(prepared),
                  "导入资产：%s" % "、".join(v["card_no"] for v in prepared[:20]) +
                  ("…" if len(prepared) > 20 else ""))
        conn.commit()
        return {"inserted": len(prepared)}
    finally:
        conn.close()


def list_assets(filters=None):
    """资产列表；filters 支持 status / keyword / deleted。"""
    f = filters or {}
    sql = "SELECT * FROM asset_items WHERE 1=1"
    params = []
    if str(f.get("deleted") or "").lower() in ("1", "true", "yes"):
        sql += " AND COALESCE(deleted_at,'')<>''"
    else:
        sql += " AND COALESCE(deleted_at,'')=''"
    status = str(f.get("status") or "").strip()
    if status:
        sql += " AND status=?"
        params.append(status)
    kw = str(f.get("keyword") or "").strip()
    if kw:
        like = "%" + kw + "%"
        sql += (" AND (card_no LIKE ? OR asset_no LIKE ? OR name LIKE ? OR spec LIKE ?"
                " OR device_no LIKE ? OR location LIKE ? OR owner LIKE ? OR note LIKE ?)")
        params.extend([like] * 8)
    sql += " ORDER BY card_no ASC, id ASC"
    return query(sql, params)


def get_asset(asset_id):
    rows = query("SELECT * FROM asset_items WHERE id=?", (int(asset_id or 0),))
    return rows[0] if rows else None


def _asset_values(data):
    vals = {}
    for k in ASSET_TEXT_FIELDS:
        vals[k] = str(data.get(k) if data.get(k) is not None else "").strip()
    for k in ASSET_NUM_FIELDS:
        try:
            vals[k] = float(data.get(k) or 0)
        except (TypeError, ValueError):
            raise ValueError("%s 必须是数字" % k)
    return vals


def _asset_dup(field, value, exclude_id):
    return query("SELECT id,name,card_no FROM asset_items "
                 "WHERE %s=? AND COALESCE(deleted_at,'')='' AND id<>?" % field,
                 (value, exclude_id))


def save_asset(data, asset_id=None):
    """新增/编辑资产。卡片编号与资产编号均不允许重复（软删除记录不占用编号）。
    业务层给出具体冲突对象，数据库部分唯一索引做二次兜底。"""
    vals = _asset_values(data)
    if not vals["card_no"]:
        raise ValueError("卡片编号不能为空")
    if not vals["asset_no"]:
        raise ValueError("资产编号不能为空")
    if not vals["status"]:
        vals["status"] = ASSET_STATUS[0]
    if vals["status"] not in ASSET_STATUS:
        raise ValueError("状态只能是：" + "、".join(ASSET_STATUS))
    rid = int(asset_id or 0)
    for field, label in (("card_no", "卡片编号"), ("asset_no", "资产编号")):
        dup = _asset_dup(field, vals[field], rid)
        if dup:
            raise ValueError("%s「%s」已存在（%s / %s），不能重复" %
                             (label, vals[field], dup[0]["name"] or "未命名资产",
                              dup[0]["card_no"] or ""))
    cols = ASSET_FIELDS
    placeholders = ",".join("?" for _ in cols)
    conn = connect()
    try:
        c = conn.cursor()
        t = now()
        old_row = _row_of(conn, "asset_items", rid) if rid else None
        if rid:
            sets = ",".join("%s=?" % k for k in cols)
            c.execute("UPDATE asset_items SET %s,updated_at=? WHERE id=?" % sets,
                      [vals[k] for k in cols] + [t, rid])
            if c.rowcount == 0:
                raise ValueError("资产不存在或已被删除")
        else:
            c.execute("INSERT INTO asset_items(%s,deleted_at,created_at,updated_at) "
                      "VALUES(%s,'',?,?)" % (",".join(cols), placeholders),
                      [vals[k] for k in cols] + [t, t])
            rid = c.lastrowid
        label = "资产 %s「%s」" % (vals["card_no"], vals["name"] or "未命名")
        if old_row:
            log_changes(conn, "资产", "修改", label,
                        _diff_fields(old_row, vals, ASSET_FIELDS), target_id=rid)
        else:
            log_event(conn, "资产", "新增", label,
                      "新增资产：%s / %s" % (vals["card_no"], vals["asset_no"]), target_id=rid)
        conn.commit()
        return rid
    except sqlite3.IntegrityError as e:
        raise ValueError("编号重复，保存失败：卡片编号或资产编号已被占用（%s）" % str(e))
    finally:
        conn.close()


def trash_asset(asset_id):
    rid = int(asset_id or 0)
    row = get_asset(rid)
    if not row:
        return False, "资产不存在"
    if (row.get("deleted_at") or ""):
        return False, "该资产已在回收站"
    if row.get("status") != "未申领":
        return False, "只有「未申领」状态的资产可以删除，当前状态为「%s」" % (row.get("status") or "未知")
    conn = connect()
    try:
        conn.execute("UPDATE asset_items SET deleted_at=?,updated_at=? WHERE id=?", (now(), now(), rid))
        log_changes(conn, "资产", "删除（回收站）",
                    "资产 %s「%s」" % (row["card_no"], row["name"] or "未命名"),
                    [("deleted_at", "", "已删除")], target_id=rid)
        conn.commit()
    finally:
        conn.close()
    return True, "已移入回收站，可在资产页勾选「显示已删除」恢复"


def restore_asset(asset_id):
    rid = int(asset_id or 0)
    row = get_asset(rid)
    if not row:
        return False, "资产不存在"
    if not (row.get("deleted_at") or ""):
        return False, "该资产未被删除"
    for field, label in (("card_no", "卡片编号"), ("asset_no", "资产编号")):
        dup = _asset_dup(field, row[field], rid)
        if dup:
            return False, "无法恢复：%s「%s」已被其它资产占用，请先修改编号" % (label, row[field])
    conn = connect()
    try:
        conn.execute("UPDATE asset_items SET deleted_at='',updated_at=? WHERE id=?", (now(), rid))
        log_changes(conn, "资产", "恢复",
                    "资产 %s「%s」" % (row["card_no"], row["name"] or "未命名"),
                    [("deleted_at", "已删除", "")], target_id=rid)
        conn.commit()
    finally:
        conn.close()
    return True, "已恢复"


def purge_asset(asset_id):
    rid = int(asset_id or 0)
    row = get_asset(rid)
    if not row:
        return False, "资产不存在"
    conn = connect()
    try:
        conn.execute("DELETE FROM asset_items WHERE id=?", (rid,))
        log_event(conn, "资产", "彻底删除",
                  "资产 %s「%s」" % (row["card_no"], row["name"] or "未命名"),
                  "从回收站彻底删除，不可恢复", target_id=rid)
        conn.commit()
    finally:
        conn.close()
    return True, "已彻底删除"


def db_size():
    try:
        total = os.path.getsize(DB_PATH)
        for suffix in ("-wal", "-shm"):
            p = DB_PATH + suffix
            if os.path.exists(p):
                total += os.path.getsize(p)
        return total
    except OSError:
        return 0


# ---------- v1.24 通用配置（自动备份等） ----------
def get_config(key, default=""):
    try:
        row = query("SELECT value FROM app_config WHERE key=?", (key,))
        return row[0]["value"] if row else default
    except Exception:
        return default


def set_config(key, value):
    value = str(value)
    conn = connect()
    try:
        old = conn.execute("SELECT value FROM app_config WHERE key=?", (key,)).fetchone()
        conn.execute("INSERT INTO app_config(key,value) VALUES(?,?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        # 仅记录用户可设定的项；auto_backup_last 等系统自动状态不记
        if key in ("auto_backup_on", "auto_backup_time"):
            ov = old[0] if old else ""
            if key == "auto_backup_on":
                ov, nv = ("开启" if ov == "1" else "关闭"), ("开启" if value == "1" else "关闭")
            else:
                nv = value
            log_changes(conn, "系统设置", "修改", "自动备份设置",
                        [("自动备份开关" if key == "auto_backup_on" else "备份时间", ov, nv)],
                        target_id=key)
        conn.commit()
    finally:
        conn.close()


# ---------- v1.33 费用记录附件 ----------
def list_attachments(record_id):
    return query("""SELECT id,record_id,filename,size,created_at
                    FROM attachments WHERE record_id=? ORDER BY id""", (record_id,))


def get_attachment(att_id):
    rows = query("SELECT * FROM attachments WHERE id=?", (att_id,))
    return dict(rows[0]) if rows else None


def add_attachment(record_id, filename, stored, size):
    """登记一个附件并写入操作日志（关联到费用记录，供记录内变更历史展示）。"""
    conn = connect()
    try:
        c = conn.cursor()
        cur = c.execute("""INSERT INTO attachments(record_id,filename,stored,size,created_at)
                           VALUES(?,?,?,?,?)""", (record_id, filename, stored, size, now()))
        aid = cur.lastrowid
        row = c.execute("SELECT summary FROM records WHERE id=?", (record_id,)).fetchone()
        label = "费用记录 #%s「%s」" % (record_id, row[0] if row else "")
        log_event(conn, "费用记录", "附件上传", label,
                  "上传附件：%s（%s）" % (filename, _fmt_size(size)), target_id=record_id)
        conn.commit()
        return aid
    finally:
        conn.close()


def delete_attachment(att_id):
    """删除附件元数据 + 磁盘文件，并记操作日志。返回 (ok, record_id, stored, filename)。

    v1.34：所属费用记录为「报销结束」(done) 时禁止删除（抛 ValueError，由服务端转成 400）。
    """
    a = get_attachment(att_id)
    if not a:
        return False, None, None, None
    conn = connect()
    try:
        c = conn.cursor()
        row = c.execute("SELECT status FROM records WHERE id=?", (a["record_id"],)).fetchone()
        if row and row[0] == "done":
            raise ValueError("报销结束状态的附件不能删除")
        c.execute("DELETE FROM attachments WHERE id=?", (att_id,))
        row = c.execute("SELECT summary FROM records WHERE id=?", (a["record_id"],)).fetchone()
        label = "费用记录 #%s「%s」" % (a["record_id"], row[0] if row else "")
        log_event(conn, "费用记录", "附件删除", label,
                  "删除附件：%s（%s）" % (a["filename"], _fmt_size(a["size"])),
                  target_id=a["record_id"])
        conn.commit()
    finally:
        conn.close()
    return True, a["record_id"], a["stored"], a["filename"]


def _fmt_size(n):
    n = int(n or 0)
    if n < 1024:
        return "%d B" % n
    if n < 1024 * 1024:
        return "%.1f KB" % (n / 1024.0)
    return "%.1f MB" % (n / 1024.0 / 1024.0)


if __name__ == "__main__":
    init_db()
    print("DB initialized:", DB_PATH)
    print("categories:", len(query("SELECT id FROM categories")))
