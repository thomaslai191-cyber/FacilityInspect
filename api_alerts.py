"""内部工单 F3 — 越界告警只读接口（独立模块，保住 app.py ≤300 行的规格约束）。

口径写在这里而不是 app.py 里：判定一律沿用 readings.is_out_of_range（由 logic.judge() 按当前基准写入），
本模块**不另写一套判定**，只做时间窗过滤与字段展开。
"""
import datetime as dt

from fastapi import APIRouter, HTTPException, Query, Request

import db
import i18n_data as I

router = APIRouter()


def _norm_since(raw: str) -> str:
    """F3：把调用方给的 ISO8601 归一成 UTC 'YYYY-MM-DD HH:MM:SS'（库内时间戳一律 UTC）。

    必须带时区（Z 或 +08:00）——不带就没法判断"一分钟前"到底是哪个瞬间，宁可报错也不猜。
    """
    t = (raw or "").strip()
    if not t:
        raise HTTPException(422, "since 必填，ISO8601 且带时区，例 2026-12-03T14:00:00Z")
    if t.endswith("Z") or t.endswith("z"):
        t = t[:-1] + "+00:00"
    try:
        d = dt.datetime.fromisoformat(t)
    except ValueError as e:
        raise HTTPException(422, f"since 不是合法 ISO8601：{e}")
    if d.tzinfo is None:
        raise HTTPException(422, "since 必须带时区（UTC 用 …Z，或 +08:00）；库内 created_at/updated_at 存的是 UTC")
    return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@router.get("/api/alerts")
def api_alerts(request: Request, since: str = Query(..., description="ISO8601 带时区，例 2026-12-03T14:00:00Z"),
               lang: str | None = Query(None)):
    L = I.lang_of(request, lang)
    """F3（内部工单）：只读「新产生的越界事件」，给外部班轮询用。

    口径（唯一，别处不再判）：
      · 越界与否一律读 `readings.is_out_of_range`，该值由 logic.judge() 按当前基准写入；
        本接口**不另写一套判定**。
      · "新产生" = created_at 或 updated_at 晚于 since（填报/改写都算一次新事件）。
      · 改基准导致的历史重算**不会**把 updated_at 推到当下（recalc 用 COALESCE 保留原值），
        所以调阈值不会把旧读数当新告警重推一遍。
      · 去重不在 app 内做：调用方按 `dedup_key`（设备编号|检查项id|日期）INSERT OR IGNORE。
    """
    cut = _norm_since(since)
    c = db.connect()
    rows = c.execute(
        "SELECT r.id, r.reading_date, r.reading_time, r.value_number, r.value_text, r.recorded_by,"
        "       r.note, r.created_at, r.updated_at, r.check_item_id, r.equipment_id,"
        "       e.name, e.name_en, e.code, ci.item_name, ci.item_name_en, ci.unit, ci.min_safe, ci.max_safe,"
        "       ci.out_of_range_action, ci.out_of_range_action_en, ci.is_cumulative "
        "FROM readings r JOIN equipment e ON e.id = r.equipment_id "
        "JOIN check_items ci ON ci.id = r.check_item_id "
        "WHERE r.is_out_of_range = 1 "
        "  AND (datetime(r.updated_at) >= datetime(:cut) OR datetime(r.created_at) >= datetime(:cut)) "
        "ORDER BY COALESCE(r.updated_at, r.created_at) DESC, r.id DESC", {"cut": cut}).fetchall()
    out = []
    for r in rows:
        val = r["value_number"] if r["value_number"] is not None else r["value_text"]
        out.append({"equipment_code": r["code"],
                    "equipment_name_zh": r["name"], "equipment_name_en": r["name_en"],
                    "equipment_name": I.pick(L, r["name"], r["name_en"]),
                    "check_item_zh": r["item_name"], "check_item_en": r["item_name_en"],
                    "check_item": I.pick(L, r["item_name"], r["item_name_en"]),
                    "action_zh": r["out_of_range_action"], "action_en": r["out_of_range_action_en"],
                    "action": I.pick(L, r["out_of_range_action"], r["out_of_range_action_en"]),
                    "check_item_id": r["check_item_id"],
                    "reading": val, "unit": r["unit"] or "",
                    "baseline_min": r["min_safe"], "baseline_max": r["max_safe"],
                    "reading_date": r["reading_date"], "reading_time": r["reading_time"],
                    "recorded_by": r["recorded_by"], "note": r["note"],
                    "is_cumulative": r["is_cumulative"],
                    "reading_id": r["id"], "created_at": r["created_at"], "updated_at": r["updated_at"],
                    "dedup_key": f"{r['code']}|{r['check_item_id']}|{r['reading_date']}"})
    c.close()
    return {"since_utc": cut, "lang": L, "count": len(out), "alerts": out,
            "dedup_hint": "调用侧：CREATE TABLE IF NOT EXISTS alerts_sent(dedup_key TEXT PRIMARY KEY); "
                          "INSERT OR IGNORE INTO alerts_sent(dedup_key) VALUES (?); 5 分钟轮询一次"}


