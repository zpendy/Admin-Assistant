# -*- coding: utf-8 -*-
"""行政助手 - Excel 导出"""
import os
import calendar
from datetime import datetime
from collections import defaultdict
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
import db
import paths

BASE_DIR = paths.DATA_BASE
BACKUP_DIR = paths.data_path("backups")

HEAD_FILL = PatternFill("solid", fgColor="D9E1F2")
HEAD_FONT = Font(bold=True, size=11)
TOTAL_FILL = PatternFill("solid", fgColor="FFF2CC")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
MONEY_FMT = '#,##0.00'


def _style_header(ws, row=1):
    for cell in ws[row]:
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BORDER


def _autofit(ws):
    for col in ws.columns:
        max_len = 0
        letter = col[0].column_letter
        for c in col:
            if c.value is not None:
                l = sum(2 if ord(ch) > 127 else 1 for ch in str(c.value))
                max_len = max(max_len, l)
        ws.column_dimensions[letter].width = min(max(max_len + 2, 10), 40)


def _status_text(s):
    return db.STATUS.get(s, s)


def _records_sheet(wb, records, title="明细", with_payee=True):
    """with_payee=False 用于报表筛选汇总（v1.25 起报表不含收款公司维度）。"""
    ws = wb.create_sheet(title)
    if with_payee:
        headers = ["费用发生日期", "费用摘要", "费用类别", "收款公司", "明细说明", "明细金额", "记录金额", "报销状态", "备注"]
    else:
        headers = ["费用发生日期", "费用摘要", "费用类别", "明细说明", "明细金额", "记录金额", "报销状态", "备注"]
    ws.append(headers)
    _style_header(ws)
    def payee_cell(rec):
        return [rec["payee"]] if with_payee else []
    for r in records:
        details = r.get("details", [])
        if not details:
            ws.append([r["date"], r["summary"], r["category_name"]] + payee_cell(r) +
                      ["", 0, r["amount"], _status_text(r["status"]), r["note"]])
        else:
            for d in details:
                ws.append([r["date"], r["summary"], r["category_name"]] + payee_cell(r) +
                          [d["description"], d["amount"], r["amount"], _status_text(r["status"]), r["note"]])
    ws.append([])
    total_row = ws.max_row + 1
    label_col = 5 if with_payee else 4
    amount_col = 7 if with_payee else 6
    detail_amt_col = 6 if with_payee else 5
    ws.cell(total_row, label_col, "合计")
    ws.cell(total_row, amount_col, sum(r["amount"] for r in records))
    for c in ws[total_row]:
        c.fill = TOTAL_FILL
        c.font = Font(bold=True)
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.border = BORDER
            if c.column in (detail_amt_col, amount_col) and isinstance(c.value, (int, float)):
                c.number_format = MONEY_FMT
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = "A1:%s1" % _col_letter(len(headers))
    _autofit(ws)


def _col_letter(n):
    from openpyxl.utils import get_column_letter
    return get_column_letter(n)


def export(etype, params=None):
    params = params or {}
    os.makedirs(BACKUP_DIR, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)

    if etype == "records":
        records = db.list_records(params)
        _records_sheet(wb, records, "查询明细")
        fname = "费用明细_%s.xlsx" % datetime.now().strftime("%Y%m%d_%H%M%S")

    elif etype == "filter":
        # v1.25 报表筛选汇总：起始日/结束日 + 状态 + 费用类别 + 费用摘要关键词；不含收款公司
        filters = {}
        if (params.get("date_from") or "").strip():
            filters["date_from"] = params["date_from"].strip()
        if (params.get("date_to") or "").strip():
            filters["date_to"] = params["date_to"].strip()
        if params.get("status"):
            filters["status"] = params["status"]
        if params.get("category_id"):
            filters["category_id"] = params["category_id"]
        if params.get("summary"):
            filters["summary"] = params["summary"]
        records = db.list_records(filters)
        _records_sheet(wb, records, "筛选汇总", with_payee=False)
        fname = "筛选汇总_%s.xlsx" % datetime.now().strftime("%Y%m%d_%H%M%S")

    elif etype == "annual":
        year = int(params.get("year") or datetime.now().year)
        records = db.list_records({"date_from": "%d-01-01" % year, "date_to": "%d-12-31" % year})
        months = defaultdict(lambda: {"amount": 0.0, "count": 0})
        for r in records:
            m = int(r["date"][5:7])
            months[m]["amount"] += r["amount"]
            months[m]["count"] += 1
        ws = wb.create_sheet("年度汇总")
        ws.append(["月份", "笔数", "金额"])
        _style_header(ws)
        for m in range(1, 13):
            ws.append(["%d月" % m, months[m]["count"], months[m]["amount"]])
        ws.append(["合计", sum(v["count"] for v in months.values()), sum(v["amount"] for v in months.values())])
        for c in ws[ws.max_row]:
            c.fill = TOTAL_FILL
            c.font = Font(bold=True)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.border = BORDER
                if c.column == 3:
                    c.number_format = MONEY_FMT
        _autofit(ws)
        fname = "%d年度汇总.xlsx" % year

    elif etype == "category":
        year = params.get("year")
        filters = {}
        if year and year != "all":
            filters = {"date_from": "%s-01-01" % year, "date_to": "%s-12-31" % year}
        records = db.list_records(filters)
        total = sum(r["amount"] for r in records)
        by_cat = defaultdict(lambda: [0, 0.0])
        for r in records:
            by_cat[r["category_name"]][0] += 1
            by_cat[r["category_name"]][1] += r["amount"]
        ws = wb.create_sheet("费用类别报表")
        ws.append(["费用类别", "笔数", "金额", "占比"])
        _style_header(ws)
        for name, (cnt, amt) in sorted(by_cat.items(), key=lambda x: -x[1][1]):
            ws.append([name, cnt, amt, (amt / total if total else 0)])
        ws.append(["合计", sum(v[0] for v in by_cat.values()), total, 1 if total else 0])
        for c in ws[ws.max_row]:
            c.fill = TOTAL_FILL
            c.font = Font(bold=True)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.border = BORDER
                if c.column == 3:
                    c.number_format = MONEY_FMT
                if c.column == 4:
                    c.number_format = "0.0%"
        _autofit(ws)
        fname = "费用类别报表_%s.xlsx" % (year or "全部")

    elif etype == "summary":
        # v1.25 费用摘要分析：按摘要文字聚合（同名摘要跨类别合并），支持起止日期
        filters = {}
        if (params.get("date_from") or "").strip():
            filters["date_from"] = params["date_from"].strip()
        if (params.get("date_to") or "").strip():
            filters["date_to"] = params["date_to"].strip()
        if params.get("status"):
            filters["status"] = params["status"]
        if params.get("category_id"):
            filters["category_id"] = params["category_id"]
        records = db.list_records(filters)
        by_sum = defaultdict(lambda: [0, 0.0, ""])
        for r in records:
            key = r["summary"] or "(空白摘要)"
            by_sum[key][0] += 1
            by_sum[key][1] += r["amount"]
            d = r["date"] or ""
            if d > by_sum[key][2]:
                by_sum[key][2] = d
        total = sum(v[1] for v in by_sum.values())
        ws = wb.create_sheet("费用摘要分析")
        ws.append(["费用摘要", "笔数", "金额", "占比", "最近发生日期"])
        _style_header(ws)
        for name, (cnt, amt, last) in sorted(by_sum.items(), key=lambda x: -x[1][1]):
            ws.append([name, cnt, amt, (amt / total if total else 0), last])
        ws.append(["合计", sum(v[0] for v in by_sum.values()), total, 1 if total else 0, ""])
        for c in ws[ws.max_row]:
            c.fill = TOTAL_FILL
            c.font = Font(bold=True)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.border = BORDER
                if c.column == 3:
                    c.number_format = MONEY_FMT
                if c.column == 4:
                    c.number_format = "0.0%"
        _autofit(ws)
        fname = "费用摘要分析_%s.xlsx" % datetime.now().strftime("%Y%m%d_%H%M%S")

    else:
        fname = "导出.xlsx"

    path = os.path.join(BACKUP_DIR, fname)
    wb.save(path)
    return path


if __name__ == "__main__":
    db.init_db()
    print(export("annual", {"year": "2026"}))
