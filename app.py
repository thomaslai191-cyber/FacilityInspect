"""内部工单 — FastAPI 入口与路由（监听 127.0.0.1:8090）。

要动哪里：
  · 加/改接口 ..................... 本文件路由区（:70 起）
  · 换真认证 ..................... require_manager()（:47）——现在只认 X-Role: manager 头，
                                   Thomas 明确「先简单角色区分」，上线前必须换成会话凭据（cookie/session）校验
  · 改判定与同期算法 .............. logic.py（不在这里）
  · 改基准与预置数据 .............. seed.py
"""
import datetime as dt
import os

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

import boot as _boot
import db
import logic
from api_alerts import router as alerts_router
from api_master import router as master_router

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE_DIR, "static")

app = FastAPI(title="厂务设备日常点检", version="1.0.0")
app.include_router(alerts_router)   # F3 越界告警只读接口在 api_alerts.py
app.include_router(master_router)   # 需求 C 主数据自编辑在 api_master.py

_boot.startup()          # 建表 / 幂等迁移 / 建目录 / 首启灌示例 / 打印数据落位（见 boot.py）


def conn_of():
    return db.connect()


def _today():
    return dt.date.today().isoformat()


def _iso(d):
    return d.isoformat() if isinstance(d, (dt.date, dt.datetime)) else str(d)


# ---- 静态页 ----------------------------------------------------------------

PAGES = {"/": "entry.html", "/entry": "entry.html", "/chart": "chart.html", "/dashboard": "dashboard.html",
         "/labels": "labels.html"}


def page(request: Request):
    name = PAGES[request.url.path]
    fp = os.path.join(STATIC, name)
    if not os.path.exists(fp):
        raise HTTPException(404, f"页面文件缺失: {fp}")
    return FileResponse(fp, media_type="text/html; charset=utf-8")


# 路由由 PAGES 单点生成：以前这里同时写死 4 个装饰器，加页面只改 PAGES 会得到 404（F1 /labels 踩过）。
for _path in PAGES:
    app.add_api_route(_path, page, methods=["GET"], name="page_" + (_path.strip("/") or "home"))


@app.get("/static/{sub:path}")
def static_files(sub: str):
    p = os.path.normpath(os.path.join(STATIC, sub))
    if not p.startswith(STATIC) or not os.path.exists(p):
        raise HTTPException(404, "not found")
    media = "text/css; charset=utf-8" if p.endswith(".css") else (
        "application/javascript; charset=utf-8" if p.endswith(".js") else "text/html; charset=utf-8")
    return FileResponse(p, media_type=media)


# ---- 认证占位 -----------------------------------------------------------


# require_manager 移到 auth.py：app.py 与 api_master.py 必须共用同一把闸（12-04 需求 C）
from auth import require_manager  # noqa: E402


# ---- 数据模型（请求体） ----------------------------------------------------


class ReadingIn(BaseModel):
    check_item_id: int
    value_number: float | None = None
    value_text: str | None = None
    note: str | None = None
    reading_time: str | None = None
    recorded_by: str | None = None


class BatchIn(BaseModel):
    equipment_id: int
    reading_date: str | None = None
    recorded_by: str | None = None
    readings: list[ReadingIn]


class ItemPatch(BaseModel):
    min_safe: float | None = None
    max_safe: float | None = None
    out_of_range_action: str | None = None


# ---- API ----------------------------------------------------------------


@app.get("/api/equipment")
def api_equipment(all: int = 0):
    """设备清单。all=1 时把软停用的也带出来（/dashboard 机器资料表要用）。"""
    c = conn_of()
    t = _today()
    out = []
    where = "1=1" if all else "is_active=1"
    for e in c.execute("SELECT * FROM equipment WHERE " + where + " ORDER BY id").fetchall():
        # 项数只算在用的检查项，否则停用的项会把"未填 N 项"算大
        total = c.execute("SELECT COUNT(*) FROM check_items WHERE equipment_id=? AND is_active=1",
                          (e["id"],)).fetchone()[0]
        filled = c.execute("SELECT COUNT(*) FROM readings WHERE equipment_id=? AND reading_date=?",
                           (e["id"], t)).fetchone()[0]
        out.append({"id": e["id"], "name": e["name"], "code": e["code"], "category": e["category"],
                    "location": e["location"], "is_active": int(e["is_active"] or 0),
                    "items_total": total, "items_today": filled,
                    "items_missing": max(total - filled, 0), "done_today": filled >= total and total > 0})
    c.close()
    return {"date": t, "equipment": out}


@app.get("/api/equipment/{eq_id}/items")
def api_items(eq_id: int):
    c = conn_of()
    if not c.execute("SELECT 1 FROM equipment WHERE id=?", (eq_id,)).fetchone():
        c.close()
        raise HTTPException(404, "设备不存在")
    items = db.items_with_baseline(c, eq_id)
    t = _today()
    today_rows = {r["check_item_id"]: dict(r) for r in c.execute(
        "SELECT * FROM readings WHERE equipment_id=? AND reading_date=?", (eq_id, t)).fetchall()}
    for it in items:
        it["options_list"] = logic._options(it)
        r = today_rows.get(it["id"])
        it["today"] = None if r is None else {
            "value_number": r["value_number"], "value_text": r["value_text"], "note": r["note"],
            "is_out_of_range": r["is_out_of_range"], "recorded_by": r["recorded_by"],
            "reading_time": r["reading_time"], "updated_at": r["updated_at"]}
    c.close()
    return {"equipment_id": eq_id, "date": t, "items": items}


@app.api_route("/api/readings", methods=["GET", "HEAD"])   # HEAD 给离线探测用（F2），响应体不返回
def api_readings(equipment_id: int | None = Query(None), date_from: str | None = Query(None, alias="from"),
                 date_to: str | None = Query(None, alias="to")):
    """趋势数据：按检查项分组的点数组，点里带 is_out_of_range/note/recorded_by（规格 §3）。"""
    c = conn_of()
    if equipment_id is None:
        eq_ids = [r["id"] for r in c.execute("SELECT id FROM equipment WHERE is_active=1 ORDER BY id")]
    else:
        eq_ids = [equipment_id]
    lo = date_from or _dt_days(-89)
    hi = date_to or _today()
    payload = []
    for eid in eq_ids:
        eq = c.execute("SELECT * FROM equipment WHERE id=?", (eid,)).fetchone()
        if eq is None:
            continue
        groups = []
        for it in db.items_with_baseline(c, eid):
            rows = c.execute(
                "SELECT * FROM readings WHERE check_item_id=? AND reading_date BETWEEN ? AND ? "
                "ORDER BY reading_date", (it["id"], lo, hi)).fetchall()
            pts = [{"date": r["reading_date"], "time": r["reading_time"], "id": r["id"],
                    "value_number": r["value_number"], "value_text": r["value_text"],
                    "is_out_of_range": int(r["is_out_of_range"]), "note": r["note"],
                    "recorded_by": r["recorded_by"], "updated_at": r["updated_at"]} for r in rows]
            groups.append({"check_item_id": it["id"], "item_name": it["item_name"], "unit": it["unit"],
                           "min_safe": it["min_safe"], "max_safe": it["max_safe"],
                           "input_type": it["input_type"], "is_cumulative": it["is_cumulative"],
                           "out_of_range_action": it["out_of_range_action"], "points": pts,
                           "out_of_range": sum(1 for p in pts if p["is_out_of_range"]),
                           "daily_diffs": logic.daily_diffs(
                               [{"date": p["date"], "value_number": p["value_number"]} for p in pts])
                           if it["is_cumulative"] else None})
        payload.append({"equipment_id": eid, "name": eq["name"], "code": eq["code"], "items": groups})
    c.close()
    return {"from": lo, "to": hi, "equipment": payload}


def _dt_days(delta):
    """今日 + delta 天，返回 ISO 日期串（库内日期是 TEXT，比较一律用串）。"""
    return (dt.date.today() + dt.timedelta(days=delta)).isoformat()


@app.post("/api/readings/batch")
def api_batch(body: BatchIn):
    c = conn_of()
    if not c.execute("SELECT 1 FROM equipment WHERE id=?", (body.equipment_id,)).fetchone():
        c.close()
        raise HTTPException(404, "设备不存在")
    result = logic.batch_upsert(c, body.equipment_id,
                                [r.model_dump() for r in body.readings],
                                reading_date=body.reading_date or _today(),
                                recorded_by=body.recorded_by)
    c.close()
    return result


@app.put("/api/check-items/{item_id}")
def api_patch_item(item_id: int, body: ItemPatch, x_role: str | None = Header(None)):
    require_manager(x_role)
    c = conn_of()
    it = c.execute("SELECT * FROM check_items WHERE id=?", (item_id,)).fetchone()
    if it is None:
        c.close()
        raise HTTPException(404, "检查项不存在")
    lo = it["min_safe"] if body.min_safe is None else body.min_safe
    hi = it["max_safe"] if body.max_safe is None else body.max_safe
    act = it["out_of_range_action"] if body.out_of_range_action is None else body.out_of_range_action
    if body.min_safe is not None or body.max_safe is not None:
        if lo is None or hi is None:
            c.close()
            raise HTTPException(422, "数值项的 min_safe / max_safe 不得为空")
        if float(lo) > float(hi):
            c.close()
            raise HTTPException(422, "min_safe 不能大于 max_safe")
    with c:
        c.execute("UPDATE check_items SET min_safe=?, max_safe=?, out_of_range_action=? WHERE id=?",
                  (lo, hi, act, item_id))
    changed = logic.recalc_out_of_range(c, item_id)
    new = dict(c.execute("SELECT * FROM check_items WHERE id=?", (item_id,)).fetchone())
    c.close()
    return {"updated": new, "readings_recalculated": changed}


@app.get("/api/dashboard")
def api_dashboard():
    c = conn_of()
    t = _today()
    lo = _dt_days(-6)
    unfilled, filled, over7, snapshots = [], [], [], []
    for e in c.execute("SELECT * FROM equipment WHERE is_active=1 ORDER BY id"):
        total = c.execute("SELECT COUNT(*) FROM check_items WHERE equipment_id=? AND is_active=1",
                          (e["id"],)).fetchone()[0]
        got = c.execute("SELECT COUNT(*) FROM readings WHERE equipment_id=? AND reading_date=?",
                        (e["id"], t)).fetchone()[0]
        # F2 附带：这台机最后一次提交时间（取 created_at/updated_at 里较晚的那个，UTC）
        last = c.execute("SELECT MAX(COALESCE(updated_at, created_at)) FROM readings WHERE equipment_id=?",
                         (e["id"],)).fetchone()[0]
        last_day = c.execute("SELECT MAX(reading_date) FROM readings WHERE equipment_id=?",
                             (e["id"],)).fetchone()[0]
        (filled if got >= total else unfilled).append(
            {"id": e["id"], "name": e["name"], "code": e["code"],
             "items_total": total, "items_today": got, "items_missing": max(total - got, 0),
             "last_reading_at": last, "last_reading_date": last_day})
        ov = c.execute("SELECT COUNT(*) FROM readings WHERE equipment_id=? AND is_out_of_range=1 "
                       "AND reading_date BETWEEN ? AND ?", (e["id"], lo, t)).fetchone()[0]
        over7.append({"id": e["id"], "name": e["name"], "code": e["code"], "out_of_range_7d": ov})
        key = c.execute("SELECT * FROM check_items WHERE equipment_id=? ORDER BY sort_order LIMIT 1",
                        (e["id"],)).fetchone()
        if key:
            r = c.execute("SELECT * FROM readings WHERE check_item_id=? ORDER BY reading_date DESC LIMIT 1",
                          (key["id"],)).fetchone()
            snapshots.append({"equipment_id": e["id"], "equipment": e["name"], "code": e["code"],
                             "check_item_id": key["id"],
                             "item_name": key["item_name"], "unit": key["unit"],
                             "min_safe": key["min_safe"], "max_safe": key["max_safe"],
                             "reading_date": r["reading_date"] if r else None,
                             "value_number": r["value_number"] if r else None,
                             "value_text": r["value_text"] if r else None,
                             "ok": (int(r["is_out_of_range"]) == 0) if r else None,
                             "is_out_of_range": int(r["is_out_of_range"]) if r else None})
    over7.sort(key=lambda x: -x["out_of_range_7d"])
    c.close()
    return {"date": t, "unfilled_today": unfilled, "filled_today": filled,
            "out_of_range_by_equipment_7d": over7, "latest_snapshot": snapshots}


@app.get("/api/summary/month")
def api_summary_month(equipment_id: int | None = Query(None)):
    c = conn_of()
    out = []
    for it in db.items_with_baseline(c, equipment_id):
        if not it["is_cumulative"]:
            continue
        rows = c.execute("SELECT reading_date, value_number FROM readings WHERE check_item_id=? "
                         "ORDER BY reading_date", (it["id"],)).fetchall()
        pts = [{"date": r["reading_date"], "value_number": r["value_number"]} for r in rows]
        cmp_ = logic.month_vs_last_month(pts)
        eq = c.execute("SELECT name, code FROM equipment WHERE id=?", (it["equipment_id"],)).fetchone()
        out.append({"equipment_id": it["equipment_id"], "equipment": eq["name"], "code": eq["code"],
                    "check_item_id": it["id"], "item_name": it["item_name"], "unit": it["unit"], **cmp_})
    c.close()
    return {"today": _today(), "items": out}


@app.exception_handler(Exception)
async def _boom(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"error": type(exc).__name__, "detail": str(exc)})
