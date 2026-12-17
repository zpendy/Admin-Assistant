# -*- coding: utf-8 -*-
"""行政助手固定资产明细导入工具：把参考 .xls 写入资产库。

用法：
    python import_assets_xls.py                      # 导入桌面参考表到真实库（先自动备份）
    python import_assets_xls.py --dry-run            # 只解析与校验，不写库
    python import_assets_xls.py --xls 路径           # 指定其它 .xls（如南京固定资产明细）
    python import_assets_xls.py --db 临时库路径       # 指定数据库（测试用）
    python import_assets_xls.py --force              # 库中已有资产时仍追加导入（序号自动顺延）

兼容两种表结构：
  - 17 列（桌面《导出表 所有固定资产明细.xls》，表头在第 1 行）；
  - 15 列（《南京所有固定资产明细.xls》，第 1 行是标题、表头在第 2 行、末行是「合计」）。
  按表头名称映射列，不依赖固定列序；缺失的功率文本列留空。

数据清洗：
  - Excel 日期序列数转为 YYYY-MM-DD；只填年份的数字归一为该年 1 月 1 日并在备注说明。
  - 报废日期列带时间小数，只保留日期部分；空值转空串 / 0。
  - 严格校验：状态必须是四状态之一、卡片编号与资产编号非空且批次内/库内不重复；
    任何错误都整体回滚，不会导入半截数据。
"""
import argparse
import datetime
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402
import xlrd  # noqa: E402

DEFAULT_XLS = r"C:\Users\Administrator\Desktop\导出表 所有固定资产明细.xls"
HEADERS = [
    "状态", "卡片编号", "资产编号", "固定资产名称", "规格型号", "单位", "单价",
    "购置日期", "所在地点", "设备编号", "设备额定功率（W）", "设备运行功率（W）",
    "备注", "报废日期", "责任人", "额定功率", "运行功率",
]
# 表头名称 -> asset_items 字段。列名兼容有无「设备」前缀两种写法。
FIELD_HEADERS = {
    "状态": "status", "卡片编号": "card_no", "资产编号": "asset_no",
    "固定资产名称": "name", "规格型号": "spec", "单位": "unit", "单价": "price",
    "购置日期": "purchase_date", "所在地点": "location", "设备编号": "device_no",
    "设备额定功率（W）": "power_rated", "额定功率（W）": "power_rated",
    "设备运行功率（W）": "power_running", "运行功率（W）": "power_running",
    "备注": "note", "报废日期": "scrap_date", "责任人": "owner",
    "额定功率": "rated_text", "运行功率": "running_text",
}
REQUIRED_HEADERS = ("状态", "卡片编号", "资产编号", "固定资产名称", "单价", "购置日期")


def find_header_row(sh):
    """在前 5 行里找真正的表头行（兼容首行是大标题的表）。"""
    for i in range(min(5, sh.nrows)):
        vals = [cell_text(sh.cell_value(i, j)) for j in range(sh.ncols)]
        if "状态" in vals and "卡片编号" in vals and "资产编号" in vals:
            return i, vals
    raise ValueError("前 5 行未找到包含「状态/卡片编号/资产编号」的表头行")


def cell_text(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else str(v)
    if isinstance(v, int):
        return str(v)
    return str(v).strip()


def cell_num(v, row_no, label):
    if v is None or (isinstance(v, str) and not v.strip()):
        return 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ValueError("第 %d 行「%s」不是数字：%r" % (row_no, label, v))


def date_text(v, datemode, label, row_no):
    """返回 (ISO 日期, 需追加到备注的说明或 None)。"""
    if v is None or (isinstance(v, str) and not v.strip()):
        return "", None
    if isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) > 0:
        n = float(v)
        if n < 30000:
            # 源表有两条购置日期只填了年份（2015 / 2005），Excel 会把它当日期序列数
            y = int(n)
            if 1900 <= y <= 2100:
                return "%04d-01-01" % y, "（原表%s仅填年份 %d，按 1 月 1 日归一）" % (label, y)
            return "", "（原表%s数值 %s 无法识别，已留空）" % (label, cell_text(v))
        try:
            return xlrd.xldate_as_datetime(n, datemode).strftime("%Y-%m-%d"), None
        except Exception:
            return "", "（原表%s数值 %s 无法识别，已留空）" % (label, cell_text(v))
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.datetime.strptime(s, fmt).strftime("%Y-%m-%d"), None
        except ValueError:
            pass
    return s, None


def build_rows(sh, datemode, header_row, headers):
    """按表头名称映射列；自动跳过「合计」等汇总行与完全空行。"""
    idx = {}
    for j, h in enumerate(headers):
        field = FIELD_HEADERS.get(h)
        if field and field not in idx:
            idx[field] = j
    rows, notes = [], []
    for i in range(header_row + 1, sh.nrows):
        v = [sh.cell_value(i, j) for j in range(sh.ncols)]
        row_no = i + 1

        def get(field):
            j = idx.get(field)
            return v[j] if j is not None else None

        status = cell_text(get("status"))
        if status in ("合计", "总计", "小计") or not any(str(x).strip() for x in v):
            continue
        d = {
            "status": status,
            "card_no": cell_text(get("card_no")),
            "asset_no": cell_text(get("asset_no")),
            "name": cell_text(get("name")),
            "spec": cell_text(get("spec")),
            "unit": cell_text(get("unit")),
            "price": cell_num(get("price"), row_no, "单价"),
            "location": cell_text(get("location")),
            "device_no": cell_text(get("device_no")),
            "power_rated": cell_num(get("power_rated"), row_no, "设备额定功率（W）"),
            "power_running": cell_num(get("power_running"), row_no, "设备运行功率（W）"),
            "note": cell_text(get("note")),
            "owner": cell_text(get("owner")),
            "rated_text": cell_text(get("rated_text")),
            "running_text": cell_text(get("running_text")),
        }
        d["purchase_date"], n1 = date_text(get("purchase_date"), datemode, "购置日期", row_no)
        d["scrap_date"], n2 = date_text(get("scrap_date"), datemode, "报废日期", row_no)
        extra = " ".join(x for x in (n1, n2) if x)
        if extra:
            d["note"] = (d["note"] + " " + extra).strip()
            notes.append((row_no, d["card_no"], extra))
        rows.append(d)
    return rows, notes


def backup_db():
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    folder = db.paths.data_path("backups", "导入前备份_" + stamp)
    os.makedirs(folder, exist_ok=True)
    copied = []
    for suffix in ("", "-wal", "-shm"):
        src = db.DB_PATH + suffix
        if os.path.exists(src):
            dst = os.path.join(folder, os.path.basename(src))
            shutil.copy2(src, dst)
            copied.append(os.path.basename(dst))
    return folder, copied


def main():
    ap = argparse.ArgumentParser(description="导入固定资产明细表到行政助手资产库")
    ap.add_argument("--xls", default=DEFAULT_XLS, help="参考表 .xls 路径")
    ap.add_argument("--dry-run", action="store_true", help="只解析校验，不写库")
    ap.add_argument("--db", default="", help="指定数据库路径（测试用）")
    ap.add_argument("--force", action="store_true", help="库中已有资产时仍继续导入")
    args = ap.parse_args()

    if args.db:
        db.DATA_DIR = os.path.dirname(os.path.abspath(args.db))
        db.DB_PATH = os.path.abspath(args.db)
    if not os.path.exists(args.xls):
        print("找不到参考表：%s" % args.xls)
        return 2

    book = xlrd.open_workbook(args.xls)
    sh = book.sheet_by_index(0)
    try:
        header_row, headers = find_header_row(sh)
    except ValueError as e:
        print("表头识别失败：%s" % e)
        return 2
    missing = [h for h in REQUIRED_HEADERS if h not in headers]
    if missing:
        print("表头缺少必需列：%s；为防止列错位已中止导入。" % "、".join(missing))
        print("实际：", headers)
        return 2

    rows, notes = build_rows(sh, book.datemode, header_row, headers)
    from collections import Counter
    stat = Counter(r["status"] for r in rows)
    print("参考表：%s" % args.xls)
    print("表头行：第 %d 行（1 起）；列数：%d" % (header_row + 1, sh.ncols))
    print("解析数据行：%d 条；状态分布：%s" % (len(rows), dict(stat)))
    print("日期清洗说明 %d 条：" % len(notes))
    for n in notes:
        print("  第 %d 行 %s %s" % n)
    print("购置日期样例：%s" % [r["purchase_date"] for r in rows[:3]])
    print("报废日期样例：%s" % [r["scrap_date"] for r in rows[:3]])

    db.init_db()
    existing = len(db.list_assets())
    if existing and not args.force:
        print("资产库已有 %d 条数据，为避免重复导入已中止。确需继续请加 --force。" % existing)
        return 2
    if args.dry_run:
        print("--dry-run：未导入资产数据，未备份（仅确保表结构存在）。")
        return 0

    folder, copied = backup_db()
    print("导入前备份：%s（%s）" % (folder, ", ".join(copied) or "无文件"))
    conn = db.connect()
    try:
        max_seq = conn.execute("SELECT COALESCE(MAX(seq),0) FROM asset_items").fetchone()[0]
    finally:
        conn.close()
    start_seq = int(max_seq) + 1
    print("本批次序号：%d ～ %d（顺延库内最大序号 %d）" %
          (start_seq, start_seq + len(rows) - 1, max_seq))
    try:
        res = db.import_assets(rows, start_seq=start_seq)
    except ValueError as e:
        print("导入失败（已整体回滚）：%s" % e)
        return 1
    print("导入完成：%d 条" % res["inserted"])
    print("库中资产总数：%d 条" % len(db.list_assets()))
    print("当前编码规则：%s" % db.get_asset_rule())
    conn = db.connect()
    try:
        print("integrity_check：%s" % conn.execute("PRAGMA integrity_check").fetchone()[0])
        print("费用记录数（应保持不变）：%d" % conn.execute("SELECT COUNT(*) FROM records").fetchone()[0])
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
