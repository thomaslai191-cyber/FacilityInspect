"""内部工单 — 每日点检表导出（A4 横向打印页 + UTF-8 BOM CSV）。

对上 厂方 那句「还需要每天填的」：厂里要一张能打印、能签字、能归档的当日表。

三条硬约束（工单原文）：
  · **只读**：本模块一条 INSERT/UPDATE/DELETE 都没有，也不建表；校验和必须逐字符不变。
  · **零 CDN 零脚本**：打印页只有内联 CSS，浏览器自己的打印（Ctrl+P）就是打印动作。
  · **列里预留 source**：现在全是 manual，等 内部工单 的自动采集落地，
    一眼就能看出哪些数字是机器自己报的（这是 厂方 明确要的可追溯性）。

要动哪里：
  · 表头文案 .............. L（zh/en 必须成对，_selftest 会查）
  · 列顺序 ................ CSV_COLS / HTML_COLS
  · 判定文字 .............. _status()
"""
import csv
import datetime as dt
import io

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response

import collector
import db
import i18n_data as I

router = APIRouter()

L = {
    "title": ("厂务设备每日点检表", "Facility Daily Inspection Sheet"),
    "date": ("日期", "Date"),
    "machine": ("设备", "Equipment"),
    "code": ("编号", "Code"),
    "item": ("检查项", "Check item"),
    "unit": ("单位", "Unit"),
    "baseline": ("基准范围", "Acceptance range"),
    "value": ("读数", "Reading"),
    "status": ("判定", "Result"),
    "recorded_by": ("填报人", "Recorded by"),
    "checked_by": ("复核人", "Checked by"),
    "source": ("来源", "Source"),
    "note": ("备注", "Note"),
    "time": ("时间", "Time"),
    "ok": ("正常", "In range"),
    "bad": ("超范围", "Out of range"),
    "empty": ("未填", "Not filled"),
    "na": ("—", "—"),
    "manual": ("人工填报", "Manual"),
    "summary": ("当日汇总", "Day summary"),
    "filled": ("已填", "Filled"),
    "missing": ("未填项", "Missing"),
    "outcnt": ("超范围项", "Out of range"),
    "printtip": ("打印：浏览器菜单 → 打印（Ctrl+P / ⌘+P），纸张选 A4 横向。",
                 "Print: browser menu → Print (Ctrl+P / Cmd+P), choose A4 landscape."),
    "csvtip": ("要 Excel 版请点页面右上角「CSV」，或访问 /api/export/daily?fmt=csv。",
               "For Excel: use the CSV link at top right, or /api/export/daily?fmt=csv."),
    "sigline": ("值班主管签字：", "Duty supervisor sign-off:"),
    "generated": ("生成时间", "Generated"),
    "readonly": ("本页只读，不写入任何数据", "This page is read-only; nothing is written"),
    "auto_last": ("自动末值", "Auto last"),
    "auto_min": ("自动最小", "Auto min"),
    "auto_max": ("自动最大", "Auto max"),
    "auto_outs": ("自动越界次数", "Auto out-of-range"),
    "auto_units_text": ("按站号", "By unit"),
}

CSV_COLS = ["date", "equipment_code", "equipment", "item", "unit", "baseline_min", "baseline_max",
            "value", "status", "recorded_by", "checked_by", "source", "time", "note",
            "auto_last", "auto_min", "auto_max", "auto_out_count", "auto_units_text"]


def short_src(v, lang="zh"):
    """来源列缩写：`auto:modbus_tcp:10.0.0.9:u7+manual` → `自动(modbus_tcp·站7)+人工`。

    为什么页面缩写、CSV 留全值：一行十几列，完整串带 IP 会把行顶成两行，打印出来反而读错。
    **边界（内部工单 R5）**：打印页**永远不出现真实 IP 与站号以外的目标信息**，
    只写"连接方式 + 站号"；完整来源（含 host）只在 CSV 里，CSV 属内部核对件，
    不进公开仓、不进示例包。
    """
    v = str(v or "")
    if "auto:" not in v:
        return None
    tail = v.split("auto:", 1)[1]
    parts = tail.split("+")[0].split(":")
    kind = parts[0]
    unit = None
    for x in parts[1:]:
        if x.startswith("u") and x[1:].isdigit():
            unit = int(x[1:])
    has_manual = "manual" in v
    who = "%s·站%d" % (kind, unit) if unit is not None else kind
    if lang == "zh":
        return "自动(%s)%s" % (who, "+人工" if has_manual else "")
    return "auto:%s%s" % (who if unit is None else "modbus unit %d" % unit if kind.startswith("modbus") else who,
                          "+manual" if has_manual else "")


def _status(row):
    if row["value"] is None or str(row["value"]).strip() == "":
        return "empty"
    return "bad" if row["is_out_of_range"] else "ok"


def collect(conn, day: str):
    """当日全表（只读）。

    为什么按 equipment→check_items 顺序而不是按读数表：没填的项也必须出现在纸上，
    否则"漏检"在打印件上是隐形的 —— 而这张纸正是用来追漏检的。
    """
    rows = []
    eqs = [dict(r) for r in conn.execute(
        "SELECT id, code, name, name_en, location FROM equipment WHERE is_active=1 ORDER BY code").fetchall()]
    sign = {r["equipment_id"]: dict(r) for r in conn.execute(
        "SELECT * FROM entry_signoffs WHERE entry_date=?", (day,)).fetchall()}
    for e in eqs:
        items = [dict(r) for r in conn.execute(
            "SELECT id, item_name, item_name_en, unit, min_safe, max_safe, input_type, is_cumulative "
            "FROM check_items WHERE equipment_id=? AND is_active=1 ORDER BY sort_order, id", (e["id"],)).fetchall()]
        rd = {r["check_item_id"]: dict(r) for r in conn.execute(
            "SELECT check_item_id, value_number, value_text, recorded_by, note, is_out_of_range, reading_time "
            "FROM readings WHERE equipment_id=? AND reading_date=?", (e["id"], day)).fetchall()}
        auto = {}
        auto_units = {}
        try:
            lo_ts, hi_ts = collector.local_day_utc_range(day)
            for r in conn.execute(
                    "SELECT equipment_id, check_item_id, COUNT(*) n, MIN(value_number) lo, MAX(value_number) hi,"
                    " SUM(is_out_of_range) outs, GROUP_CONCAT(DISTINCT source) srcs,"
                    " MAX(ts) last_ts,"
                    " MAX(ts || char(31) || COALESCE(CAST(value_number AS TEXT), value_text, '')) last_blob"
                    " FROM auto_readings WHERE ts>=? AND ts<? GROUP BY equipment_id, check_item_id",
                    (lo_ts, hi_ts)).fetchall():
                d = dict(r)
                blob = d.pop("last_blob", "") or ""
                d["auto_last"] = blob.split(chr(31), 1)[1] if chr(31) in blob else None
                auto[(d["equipment_id"], d["check_item_id"])] = d
            # R3④：同一检查项可能来自多个站号，按 (项, 站号) 再聚一次，
            # 否则"自动末值"会把 3 个站号的值混成一个数，现场根本看不出是哪一路坏了。
            per_unit = {}
            for r in conn.execute(
                    "SELECT check_item_id, COALESCE(unit_id, 0) u, COUNT(*) n,"
                    " MAX(ts || char(31) || COALESCE(CAST(value_number AS TEXT), value_text, '')) blob"
                    " FROM auto_readings WHERE equipment_id=? AND ts>=? AND ts<?"
                    " GROUP BY check_item_id, u", (e["id"], lo_ts, hi_ts)).fetchall():
                d2 = dict(r)
                blob = d2.pop("blob", "") or ""
                per_unit.setdefault(d2["check_item_id"], []).append(
                    (d2["u"], blob.split(chr(31), 1)[1] if chr(31) in blob else None))
            auto_units[e["id"]] = per_unit
        except Exception:
            auto = {}        # 老库还没建 auto_readings 时，导出照旧出人工表，不整页 500
        for it in items:
            r = rd.get(it["id"], {})
            a = auto.get((e["id"], it["id"]), {})
            val = r.get("value_number")
            if val is None and r.get("value_text") not in (None, ""):
                val = r["value_text"]
            rows.append({
                "date": day, "equipment_id": e["id"], "equipment_code": e["code"],
                "equipment": e["name"], "equipment_en": e["name_en"], "location": e["location"],
                "item": it["item_name"], "item_en": it["item_name_en"], "unit": it["unit"] or "",
                "baseline_min": it["min_safe"], "baseline_max": it["max_safe"],
                "value": val, "is_out_of_range": 1 if r.get("is_out_of_range") else 0,
                "recorded_by": r.get("recorded_by") or "",
                "checked_by": (sign.get(e["id"], {}) or {}).get("checked_by") or "",
                "source": "manual",
                "auto_last_ts": a.get("last_ts"), "auto_last": a.get("auto_last"), "auto_n": a.get("n") or 0,
                "auto_min": a.get("lo"), "auto_max": a.get("hi"), "auto_outs": a.get("outs") or 0,
                "auto_src": a.get("srcs") or "",
                "auto_units_text": _fmt_units(auto_units.get(e["id"], {}).get(it["id"], [])),
                "time": r.get("reading_time") or "", "note": r.get("note") or "",
                "cumulative": it["is_cumulative"], "input_type": it["input_type"]})
    return rows


def _fmt_units(pairs, keep=2):
    """站号级自动值：`站1=37.5 / 站7=41.2`；超过 keep 个就折叠成 `+N`。

    为什么折叠：A4 横向一行放不下 5 个站号的全值，宁可少显示也不能把表挤成两行读错。
    """
    if not pairs:
        return ""
    parts = ["站%d=%s" % (u, v) for u, v in pairs[:keep]]
    if len(pairs) > keep:
        parts.append("+%d" % (len(pairs) - keep))
    return " / ".join(parts)


def to_csv(rows, lang: str) -> bytes:
    """UTF-8 BOM：Excel 双击打开中文不乱码（厂方 的厂里就是 Excel）。"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    head = {"zh": ["日期", "设备编号", "设备", "检查项", "单位", "下限", "上限", "读数", "判定",
                   "填报人", "复核人", "来源", "时间", "备注", "自动末值", "自动最小", "自动最大", "自动越界次数", "按站号"],
            "en": ["Date", "Equipment code", "Equipment", "Check item", "Unit", "Min", "Max", "Reading",
                   "Result", "Recorded by", "Checked by", "Source", "Time", "Note",
                   "Auto last", "Auto min", "Auto max", "Auto out-of-range", "By unit"]}[lang]
    w.writerow(head)
    for r in rows:
        st = _status(r)
        w.writerow([r["date"], r["equipment_code"], I.pick(lang, r["equipment"], r["equipment_en"]),
                    I.pick(lang, r["item"], r["item_en"]), r["unit"],
                    "" if r["baseline_min"] is None else r["baseline_min"],
                    "" if r["baseline_max"] is None else r["baseline_max"],
                    "" if r["value"] is None else r["value"],
                    {"ok": L["ok"][0 if lang == "zh" else 1],
                     "bad": L["bad"][0 if lang == "zh" else 1],
                     "empty": L["empty"][0 if lang == "zh" else 1]}[st],
                    r["recorded_by"], r["checked_by"],
                    (r.get("auto_src", "") + "+manual") if r.get("auto_src") else
                    (L["manual"][0 if lang == "zh" else 1] if r["source"] == "manual" else r["source"]),
                    r["time"], r["note"],
                    "" if not r.get("auto_n") else r.get("auto_last", ""),
                    "" if not r.get("auto_n") else r.get("auto_min", ""),
                    "" if not r.get("auto_n") else r.get("auto_max", ""),
                    "" if not r.get("auto_n") else r.get("auto_outs", ""),
                    r.get("auto_units_text", "")])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


CSS = """
*{box-sizing:border-box}body{margin:0;padding:14px;font-family:'Segoe UI','Microsoft JhengHei',
'PingFang TC',Arial,sans-serif;font-size:12px;color:#111;background:#fff}
h1{font-size:16px;margin:0 0 2px}.sub{color:#555;font-size:11px}
.bar{display:flex;justify-content:space-between;align-items:flex-end;gap:12px;margin-bottom:8px}
a{color:#0b57d0;text-decoration:none;border:1px solid #bbb;padding:3px 8px;border-radius:4px;font-size:11px}
table{border-collapse:collapse;width:100%;margin:0 0 10px;table-layout:fixed;font-size:10.5px}
th,td{border:1px solid #666;padding:2px 3px;text-align:left;vertical-align:top;overflow-wrap:anywhere}
td.num,th.num{white-space:nowrap;text-align:right}
th,td{vertical-align:middle}
th{background:#eef2f7;font-weight:600}
.grp{background:#f7f9fc;font-weight:600}
.bad{background:#ffe3e3;font-weight:700}.empty{background:#fff8dc}
.num{text-align:right;font-variant-numeric:tabular-nums}
.sum{display:flex;gap:14px;flex-wrap:wrap;margin:6px 0 12px;font-size:11px}
.sum div{border:1px solid #999;border-radius:4px;padding:4px 8px}
.sig{margin-top:14px;font-size:12px}.sig span{display:inline-block;min-width:220px;
border-bottom:1px solid #333;margin-left:6px}
.note{color:#666;font-size:10px;margin-top:10px}
@page{size:A4 landscape;margin:10mm}
@media print{body{padding:0}.noprint{display:none !important}
tr{break-inside:avoid}table{page-break-inside:auto}h2{break-after:avoid}}
"""


def to_html(rows, lang: str, day: str) -> str:
    z = 0 if lang == "zh" else 1
    def h(s):
        return (str(s if s is not None else "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    total = len(rows)
    filled = sum(1 for r in rows if _status(r) != "empty")
    bad = sum(1 for r in rows if _status(r) == "bad")
    out = ['<!doctype html><html lang="%s"><head><meta charset="utf-8">'
           '<title>%s · %s</title><style>%s</style></head><body>' % (
               lang, h(day), h(L["title"][z]), CSS)]
    out.append('<div class="bar"><div><h1>%s</h1><div class="sub">%s：<b>%s</b> · %s</div></div>'
               '<div class="noprint"><a href="/api/export/daily?date=%s&lang=%s&fmt=csv">CSV</a></div></div>' % (
                   h(L["title"][z]), h(L["date"][z]), h(day), h(L["readonly"][z]),
                   h(day), h(lang)))
    out.append('<div class="sum"><div>%s <b>%d</b>/%d</div><div>%s <b>%d</b></div>'
               '<div>%s <b>%d</b></div></div>' % (
                   h(L["filled"][z]), filled, total, h(L["missing"][z]), total - filled,
                   h(L["outcnt"][z]), bad))
    out.append('<div class="note">%s</div>' % h(L["printtip"][z]))
    cur = None
    for r in rows:
        key = (r["equipment_code"], r["equipment_id"])
        if key != cur:
            if cur is not None:
                out.append("</tbody></table>")
            cur = key
            out.append('<h2 style="font-size:13px;margin:12px 0 4px">%s %s%s</h2>'
                       '<table><thead><tr>' % (
                           h(r["equipment_code"]), h(I.pick(lang, r["equipment"], r["equipment_en"])),
                           (" · " + h(r["location"])) if r["location"] else ""))
            out.append("".join("<th>%s</th>" % h(L[k][z]) for k in
                       ("item", "unit", "baseline", "value", "status", "time", "recorded_by",
                        "checked_by", "source", "note",
                        "auto_last", "auto_min", "auto_max", "auto_outs", "auto_units_text")) + "</tr></thead><tbody>")
        st = _status(r)
        base = L["na"][z]
        if r["baseline_min"] is not None or r["baseline_max"] is not None:
            base = "%s – %s" % ("" if r["baseline_min"] is None else r["baseline_min"],
                                "" if r["baseline_max"] is None else r["baseline_max"])
        cls = {"ok": "", "bad": ' class="bad"', "empty": ' class="empty"'}[st]
        out.append("<tr><td>%s%s</td><td>%s</td><td>%s</td><td%s>%s</td><td%s>%s</td>"
                   "<td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                       h(I.pick(lang, r["item"], r["item_en"])),
                       (" ★" if r["cumulative"] else ""), h(r["unit"]), h(base),
                       cls, h("" if r["value"] is None else r["value"]),
                       cls, h(L[st][z]), h(r["time"]), h(r["recorded_by"]), h(r["checked_by"]),
                       h(short_src(r.get("auto_src", ""), lang)
                          or (L["manual"][z] if r["source"] == "manual" else r["source"])),
                       h(r["note"])) +
                       # 自动四列一律 .get()：老调用方（含自检的假行）没这几个键时不该炸
                       ("<td class='num'>%s</td><td class='num'>%s</td><td class='num'>%s</td><td class='num'>%s</td>"
                        "<td>%s</td>"
                        % tuple(h(r.get(k) if r.get("auto_n") else "") for k in
                                ("auto_last", "auto_min", "auto_max", "auto_outs", "auto_units_text"))))
    if cur is not None:
        out.append("</tbody></table>")
    out.append('<div class="sig">%s<span>&nbsp;</span><span style="margin-left:40px">%s：'
               '<span style="min-width:150px">%s</span></span></div>' % (
                   h(L["sigline"][z]), h(L["generated"][z]), dt.datetime.now().strftime("%Y-%m-%d %H:%M")))
    out.append('<div class="note">%s<br>★ = 累计读数（月对比用）</div></body></html>' % h(L["csvtip"][z]))
    return "".join(out)


@router.get("/api/export/daily")
def export_daily(request: Request, date: str | None = Query(None), lang: str | None = Query(None),
                 fmt: str = Query("html")):
    """只读导出。fmt=csv 下载 CSV（UTF-8 BOM），fmt=html 出 A4 横向打印页。"""
    L_ = I.lang_of(request, lang)
    day = (date or dt.date.today().isoformat()).strip()
    try:
        dt.date.fromisoformat(day)
    except ValueError:
        raise HTTPException(422, "date 必须是 YYYY-MM-DD，收到的是 %r" % date)
    if fmt not in ("csv", "html"):
        raise HTTPException(422, "fmt 只能是 csv 或 html")
    conn = db.connect()
    try:
        rows = collect(conn, day)
    finally:
        conn.close()
    if fmt == "csv":
        data = to_csv(rows, L_)
        return Response(content=data, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="daily-%s.csv"' % day})
    return HTMLResponse(to_html(rows, L_, day))


def _selftest() -> bool:
    """双语字典必须成对；导出必须只读（本模块不出现写语句）。"""
    for k, v in L.items():
        assert isinstance(v, tuple) and len(v) == 2 and v[0] and v[1], "文案缺双语：%s" % k
    src = io.open(__file__, encoding="utf-8").read()
    # 禁词用拼接写：否则这几行字面量会先把自己匹配上（上一版就这么自指炸掉过）
    for bad in ("INSERT " + "INTO", "UPDATE " + "check", "DELETE " + "FROM", "execute" + "script"):
        assert bad not in src, "导出模块不该出现写语句 " + bad
    # R3④ 之后 19 列（多一个"按站号"）。列数变了必须同步表头与 to_csv 的写出顺序，
    # 这条断言就是防止只改一处。
    assert len(CSV_COLS) == 19, "CSV 列数变了要同步表头（含自动四列 + 按站号）"
    assert "@page{size:A4 landscape" in CSS, "打印页必须是 A4 横向"
    # 零脚本/零 CDN 要查的是**渲染出来的页面**，不是本文件源码（上一版拿源码自查，
    # 被文档里"零 CDN"这几个字自己把自己判死了）
    demo = to_html([{"date": "2026-01-01", "equipment_id": 1, "equipment_code": "X-01", "equipment": "测试",
                     "equipment_en": "Test", "location": None, "item": "压力", "item_en": "Pressure",
                     "unit": "bar", "baseline_min": 1.0, "baseline_max": 2.0, "value": 1.5,
                     "is_out_of_range": 0, "recorded_by": "a", "checked_by": "b", "source": "manual",
                     "time": "10:00", "note": "", "cumulative": 0, "input_type": "number"}], "zh", "2026-01-01")
    assert ("on" + "click=") not in demo and ("<" + "script") not in demo, "打印页不许有脚本"
    for ext in ("http://", "https://", "//cdn", "unpkg", "jsdelivr"):
        assert ext not in demo, "打印页不许引外部资源：" + ext
    assert "@media print" in demo and "A4 landscape" in demo, "打印页要有 A4 横向规则"
    assert "CSV" in demo and "fmt=csv" in demo, "打印页要能跳到 CSV"
    return True
