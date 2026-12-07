"""内部工单 —— 看板/月度/填报人清单三个接口（从 app.py 拆出来守 ≤300 行）。

字段口径：所有名称类字段都同时给 `_zh` / `_en`，主字段按当前语言填（见 i18n_data.py）。
"""
import datetime as dt

from fastapi import APIRouter, Header, HTTPException, Query, Request

import db
import i18n_data as I
import logic

router = APIRouter()


def _today():
    return dt.date.today().isoformat()


def _dt_days(delta):
    return (dt.date.today() + dt.timedelta(days=delta)).isoformat()


@router.get("/api/dashboard")
def api_dashboard(request: Request, lang: str | None = Query(None)):
    L = I.lang_of(request, lang)
    c = db.connect()
    t = _today()
    lo = _dt_days(-6)
    unfilled, filled, over7, snapshots = [], [], [], []
    for e in c.execute("SELECT * FROM equipment WHERE is_active=1 ORDER BY id"):
        total = c.execute("SELECT COUNT(*) FROM check_items WHERE equipment_id=? AND is_active=1",
                          (e["id"],)).fetchone()[0]
        got = c.execute("SELECT COUNT(*) FROM readings WHERE equipment_id=? AND reading_date=?",
                        (e["id"], t)).fetchone()[0]
        last = c.execute("SELECT MAX(COALESCE(updated_at, created_at)) FROM readings WHERE equipment_id=?",
                         (e["id"],)).fetchone()[0]
        last_day = c.execute("SELECT MAX(reading_date) FROM readings WHERE equipment_id=?",
                             (e["id"],)).fetchone()[0]
        sg = c.execute("SELECT recorded_by, checked_by FROM entry_signoffs "
                       "WHERE equipment_id=? AND entry_date=?", (e["id"], t)).fetchone()
        row = {"id": e["id"], "code": e["code"], "name_zh": e["name"], "name_en": e["name_en"],
               "name": I.pick(L, e["name"], e["name_en"]),
               "items_total": total, "items_today": got, "items_missing": max(total - got, 0),
               "last_reading_at": last, "last_reading_date": last_day,
               "recorded_by": (sg["recorded_by"] if sg else None),
               "checked_by": (sg["checked_by"] if sg else None)}
        (filled if got >= total else unfilled).append(row)
        ov = c.execute("SELECT COUNT(*) FROM readings WHERE equipment_id=? AND is_out_of_range=1 "
                       "AND reading_date BETWEEN ? AND ?", (e["id"], lo, t)).fetchone()[0]
        over7.append({"id": e["id"], "code": e["code"], "name_zh": e["name"], "name_en": e["name_en"],
                      "name": I.pick(L, e["name"], e["name_en"]), "out_of_range_7d": ov})
        key = c.execute("SELECT * FROM check_items WHERE equipment_id=? AND is_active=1 "
                        "ORDER BY sort_order LIMIT 1", (e["id"],)).fetchone()
        if key:
            r = c.execute("SELECT * FROM readings WHERE check_item_id=? ORDER BY reading_date DESC LIMIT 1",
                          (key["id"],)).fetchone()
            snapshots.append({"equipment_id": e["id"], "code": e["code"],
                              "equipment_zh": e["name"], "equipment_en": e["name_en"],
                              "equipment": I.pick(L, e["name"], e["name_en"]),
                              "check_item_id": key["id"],
                              "item_name_zh": key["item_name"], "item_name_en": key["item_name_en"],
                              "item_name": I.pick(L, key["item_name"], key["item_name_en"]),
                              "unit": key["unit"], "min_safe": key["min_safe"], "max_safe": key["max_safe"],
                              "reading_date": r["reading_date"] if r else None,
                              "value_number": r["value_number"] if r else None,
                              "value_text": r["value_text"] if r else None,
                              "ok": (int(r["is_out_of_range"]) == 0) if r else None,
                              "is_out_of_range": int(r["is_out_of_range"]) if r else None})
    over7.sort(key=lambda x: -x["out_of_range_7d"])
    c.close()
    return {"date": t, "lang": L, "unfilled_today": unfilled, "filled_today": filled,
            "out_of_range_by_equipment_7d": over7, "latest_snapshot": snapshots}


@router.get("/api/summary/month")
def api_summary_month(request: Request, equipment_id: int | None = Query(None),
                      lang: str | None = Query(None)):
    L = I.lang_of(request, lang)
    c = db.connect()
    out = []
    for it in db.items_with_baseline(c, equipment_id):
        if not it["is_cumulative"]:
            continue
        rows = c.execute("SELECT reading_date, value_number FROM readings WHERE check_item_id=? "
                         "ORDER BY reading_date", (it["id"],)).fetchall()
        pts = [{"date": r["reading_date"], "value_number": r["value_number"]} for r in rows]
        cmp_ = logic.month_vs_last_month(pts)
        eq = c.execute("SELECT name, code, name_en FROM equipment WHERE id=?",
                       (it["equipment_id"],)).fetchone()
        out.append({"equipment_id": it["equipment_id"], "code": eq["code"],
                    "equipment_zh": eq["name"], "equipment_en": eq["name_en"],
                    "equipment": I.pick(L, eq["name"], eq["name_en"]),
                    "check_item_id": it["id"],
                    "item_name_zh": it["item_name"], "item_name_en": it["item_name_en"],
                    "item_name": I.pick(L, it["item_name"], it["item_name_en"]),
                    "unit": it["unit"], **cmp_})
    c.close()
    return {"today": _today(), "lang": L, "items": out}


@router.get("/api/staff")
def api_staff(request: Request, all: int = 0, lang: str | None = Query(None)):
    """填报人清单（内部工单 §3-3：免手输姓名）。名单是占位，待 厂方 给真人。"""
    L = I.lang_of(request, lang)
    c = db.connect()
    where = "1=1" if all else "is_active=1"
    rows = c.execute("SELECT * FROM staff WHERE " + where + " ORDER BY sort_order, id").fetchall()
    out = []
    for r in rows:
        out.append({"id": r["id"], "name_zh": r["name"], "name_en": r["name_en"],
                    "name": I.pick(L, r["name"], r["name_en"]), "is_active": r["is_active"]})
    c.close()
    return {"count": len(out), "staff": out,
            "note": "名单为占位示例，待厂务给真人；pin 字段本版未启用"}

@router.get("/api/labels/base")
def labels_base(request: Request):
    """R1：贴纸页的 base URL 由服务端给，不用浏览器 origin。

    病根：`labels.html` 原来用 `location.origin` ⇒ **在电脑上用 127.0.0.1 打开，
    生成的二维码就写死 127.0.0.1，手机扫了打不开**（厂方 原话「label 不能使用 127.0.0.1」）。
    局域网 IP 只有服务端知道自己那张网卡是什么，所以这里给 `recommended_base`；
    取不到局域网 IP（离线/多网卡歧义）时明确返回 `is_loopback=true`，前端**禁止生成**。
    """
    import netconfig
    port = request.url.port or (request.url.port if request.url.port else None)
    if not port:
        try:
            port = int(netconfig.resolve().get("port") or 8090)
        except Exception:
            port = 8090
    ip = ""
    try:
        ip = netconfig.lan_ip() or ""
    except Exception:
        ip = ""
    loop = (not ip) or ip.startswith("127.") or ip == "0.0.0.0"
    return {"recommended_base": ("" if loop else "http://%s:%s" % (ip, port)),
            "lan_ip": ip, "port": int(port), "is_loopback": bool(loop),
            "note": ("取不到局域网 IP：可能离线或多网卡歧义，请手动填车间能访问的地址"
                     if loop else "车间手机与本机需在同一网段")}


@router.post("/api/staff")
def add_staff(body: dict, x_role: str | None = Header(None)):
    """R7：技术员自己加名字（厂方「Technician 需要加名字」）。

    为什么允许现场自助加人：名单由厂务预先录好永远滞后，缺一个名字就等于
    那一班没人能签自己 —— 宁可让填表的人自己补，也别逼他签别人的名字。
    重名（忽略大小写与空格）拒绝，否则 recorded_by 分成两个写法、追溯会断。
    """
    if (x_role or "").strip().lower() not in ("manager", "tech", "technician"):
        raise HTTPException(403, "需要管理者或技术员角色")
    name = str(body.get("name") or "").strip()
    if len(name) < 2:
        raise HTTPException(422, "名字至少两个字符")
    if len(name) > 40:
        raise HTTPException(422, "名字太长（≤40 字符）")
    c = db.connect()
    try:
        dup = [r["name"] for r in c.execute("SELECT name FROM staff").fetchall()
               if " ".join(str(r["name"]).split()).casefold() == " ".join(name.split()).casefold()]
        if dup:
            raise HTTPException(409, "已有同名填报人：%s" % dup[0])
        mx = c.execute("SELECT COALESCE(MAX(sort_order), 0) m FROM staff").fetchone()["m"]
        c.execute("INSERT INTO staff (name, name_en, sort_order, is_active) VALUES (?,?,?,1)",
                  (name, body.get("name_en") or name, mx + 1))
        c.commit()
        return {"ok": True, "name": name}
    finally:
        c.close()


@router.get("/api/grid")
def grid(equipment_id: int, year: int | None = None, month: int | None = None,
         lang: str | None = Query(None)):
    """内部工单：网格视图按 frequency 自适应列（§8 硬性要求 3）。

    daily → 当月 1–月末 日列；per_shift → 早/晚/夜三班列（当月）；weekly → 周次列；monthly → 1–12 月列。
    为什么列数由频次决定而不是固定 31 天：006 表本身就是 Calender week 口径，
    给它画 1–31 会把"一周填一次"显示成"一个月没填 30 天"，看上去全是漏检。
    """
    import datetime as _d
    conn = db.connect()
    try:
        eq = conn.execute("SELECT id, name, code FROM equipment WHERE id=?", (equipment_id,)).fetchone()
        if not eq:
            raise HTTPException(404, "设备不存在")
        _t = _d.date.today()
        year = year or _t.year
        # 日格必须限定到"某月"：按年取日会把 11-30 与 12-30 叠在同一列，读数会显示在错误的日期上
        month = month if (month and 1 <= int(month) <= 12) else _t.month if year == _t.year else 1
        fam = conn.execute("""SELECT COALESCE(f.default_frequency,'daily') f FROM equipment e
                              LEFT JOIN families f ON f.id=e.family_id WHERE e.id=?""", (equipment_id,)).fetchone()
        dflt = (fam["f"] if fam else "daily") or "daily"
        items = [dict(r) for r in conn.execute(
            "SELECT id, item_name, item_name_en, unit, frequency, input_type FROM check_items "
            "WHERE equipment_id=? AND is_active=1 ORDER BY sort_order, id", (equipment_id,)).fetchall()]
        rd = [dict(r) for r in conn.execute(
            "SELECT check_item_id, reading_date, reading_time, value_number, value_text, is_out_of_range "
            "FROM readings WHERE equipment_id=? AND substr(reading_date,1,4)=? "
            "AND (substr(reading_date,1,4)<>? OR substr(reading_date,6,2)=? OR ? BETWEEN 1 AND 0)",
            (equipment_id, str(year), "%04d" % year, "%02d" % month, 1)).fetchall()]
        by_item = {}
        for r in rd:
            by_item.setdefault(r["check_item_id"], []).append(r)
        en = (lang or "zh").lower().startswith("en")
        out = []
        for it in items:
            freq = it["frequency"] or dflt
            rows = by_item.get(it["id"], [])
            cells, cols = [], _columns(freq, year, rows, month)
            for label, pick in cols:
                hit = [r for r in rows if pick(r)]
                if hit:
                    hit.sort(key=lambda r: (r["reading_date"], r["reading_time"] or ""))
                    last = hit[-1]
                    v = last["value_number"] if last["value_number"] is not None else last["value_text"]
                    cells.append({"label": label, "value": v, "out": last["is_out_of_range"], "filled": True})
                else:
                    cells.append({"label": label, "value": None, "out": 0, "filled": False})
            out.append({"item_id": it["id"],
                        "item_name": (it["item_name_en"] if en and it["item_name_en"] else it["item_name"]),
                        "frequency": freq, "unit": it["unit"], "cells": cells})
        return {"equipment": eq["name"], "code": eq["code"], "year": year, "month": month,
                "default_frequency": dflt,
                "shift_labels": ["M", "E", "N"],
                "items": out}
    finally:
        conn.close()


def _columns(freq, year, rows, month=None):
    """生成列定义 [(列标签, 命中函数)]。"""
    import datetime as _d
    if freq == "weekly":
        # 手机上一行 52 列没法看，也没意义：只画"有数据的周" + 最近 8 周
        wk = {_iso_week(r["reading_date"]) for r in rows if r["reading_date"]}
        now_wk = _d.date.today().isocalendar()[1]
        wk |= {w for w in range(max(1, now_wk - 7), now_wk + 1)}
        wk = sorted(w for w in wk if 1 <= w <= 53)
        return [("W%02d" % w, (lambda t: lambda r: _iso_week(r["reading_date"]) == t)(w)) for w in wk]
    if freq == "monthly":
        return [("%02d" % m, (lambda t: lambda r: r["reading_date"][5:7] == t)(("%02d" % m))) for m in range(1, 13)]
    if freq == "per_shift":
        def bucket(r):
            try:
                hh = int((r["reading_time"] or "12:00")[0:2])
            except (TypeError, ValueError):
                hh = 12
            return 0 if hh < 14 else (1 if hh < 20 else 2)
        return [("M", lambda r: r["reading_time"] and bucket(r) == 0),
                ("E", lambda r: r["reading_time"] and bucket(r) == 1),
                ("N", lambda r: r["reading_time"] and bucket(r) == 2)]
    # daily：列 = 当月 1 号到月末（不是固定 31，也不是"只画有数据的天"——
    # 只画有数据的天会让漏检日凭空消失，而漏检恰恰是要看出来的东西）
    import calendar as _cal
    last = _cal.monthrange(year, month or 12)[1]
    ymd = "%04d-%02d" % (year, month or 12)
    return [("%02d" % dd, (lambda t: lambda r: r["reading_date"] == t)(ymd + "-%02d" % dd))
            for dd in range(1, last + 1)]


def _iso_week(ds):
    import datetime as _d
    try:
        return _d.date.fromisoformat(ds[:10]).isocalendar()[1]
    except ValueError:
        return 0
