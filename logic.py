"""内部工单 — 判定与统计纯函数（不依赖 FastAPI，便于单测）。

要动哪里：
  · 改判定规则（数值越界 / select 非正常态）...... judge()（:22 起）
  · 改 select 项「哪个值算正常」的约定 ............ _select_ok()（:16 起）
  · 改重复提交行为（覆盖 + updated_at）........... batch_upsert()（:60 起）
  · 改累计量日差值口径 ........................... daily_diffs()（:104 起）
  · 改「当月 vs 上月同期」算法 ................... month_vs_last_month()（:126 起）
"""
import datetime as dt
import json

# ---- 判定 ------------------------------------------------------------------


def _select_ok(item, value_text):
    """select 项：约定 options 数组第一个值 = 正常态（如风机「运行」）。
    规格 §2 的处置文案「非"运行"→立即到现场确认」就是这个意思；
    若某项允许多个正常值，改这里（或给 check_items 加列并同步 seed.py）。
    """
    opts = _options(item)
    if not opts:
        return value_text is not None
    return value_text == opts[0]


def _options(item):
    raw = item.get("options")
    if not raw:
        return []
    try:
        val = json.loads(raw)
        return [str(v) for v in val] if isinstance(val, list) else []
    except (ValueError, TypeError):
        return []


def judge(item, value_number=None, value_text=None):
    """返回 (is_out_of_range: 0|1, action_text, reason)。

    后端是唯一判定方（前端说的不算，规格 §2）。
    空值不判定为越界，交给调用方按「未填」处理。
    """
    action = item.get("out_of_range_action") or ""
    if item.get("input_type") == "select":
        if value_text is None or str(value_text).strip() == "":
            return 0, action, "empty"
        ok = _select_ok(item, str(value_text).strip())
        return (0 if ok else 1), action, ("in_range" if ok else "not_normal_state")

    # number 型：基准缺失视为配置错误（seed 保证不会发生），保守判为不越界并标 reason
    if value_number is None:
        return 0, action, "empty"
    lo, hi = item.get("min_safe"), item.get("max_safe")
    try:
        v = float(value_number)
    except (TypeError, ValueError):
        return 1, action, "not_a_number"
    if lo is None or hi is None:
        return 0, action, "no_baseline"
    if v < float(lo):
        return 1, action, "below_min"
    if v > float(hi):
        return 1, action, "above_max"
    return 0, action, "in_range"


# ---- 批量 upsert -----------------------------------------------------------

UPSERT_SQL = """
INSERT INTO readings (equipment_id, check_item_id, reading_date, reading_time,
                      value_number, value_text, recorded_by, note,
                      is_out_of_range, created_at, updated_at)
VALUES (:equipment_id, :check_item_id, :reading_date, :reading_time,
        :value_number, :value_text, :recorded_by, :note,
        :is_out_of_range, :created_at, NULL)
ON CONFLICT(equipment_id, check_item_id, reading_date) DO UPDATE
  SET reading_time   = excluded.reading_time,
      value_number   = excluded.value_number,
      value_text     = excluded.value_text,
      recorded_by    = excluded.recorded_by,
      note           = excluded.note,
      is_out_of_range= excluded.is_out_of_range,
      updated_at     = excluded.created_at
"""


def batch_upsert(conn, equipment_id, readings, reading_date=None, recorded_by=None, now_iso=None):
    """一个事务写入整台设备当天读数；重复提交=覆盖同一天同检查项那一行，不新增行。

    返回 {"saved": n, "out_of_range": m, "items": [{check_item_id, is_out_of_range,
    action, reason, value_number|value_text, overwrote: 0|1}]}
    """
    reading_date = reading_date or dt.date.today().isoformat()
    now_iso = now_iso or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = {it["id"]: dict(it) for it in conn.execute(
        "SELECT * FROM check_items WHERE equipment_id=?", (equipment_id,)).fetchall()}
    saved = out = 0
    results = []
    with conn:  # 单事务：要么全成功要么全回滚
        for r in readings:
            cid = r.get("check_item_id")
            item = items.get(int(cid)) if cid is not None else None
            if item is None:
                results.append({"check_item_id": cid, "is_out_of_range": 0,
                                "action": "", "reason": "unknown_check_item", "saved": 0})
                continue
            vn, vt = r.get("value_number"), r.get("value_text")
            if item["input_type"] == "number":
                vt = None
            else:
                vn = None
            flag, action, reason = judge(item, vn, vt)
            overwrote = conn.execute(
                "SELECT 1 FROM readings WHERE equipment_id=? AND check_item_id=? AND reading_date=?",
                (equipment_id, item["id"], reading_date)).fetchone() is not None
            conn.execute(UPSERT_SQL, {
                "equipment_id": equipment_id, "check_item_id": item["id"],
                "reading_date": reading_date,
                "reading_time": r.get("reading_time") or now_iso[11:19],
                "value_number": vn, "value_text": vt,
                "recorded_by": r.get("recorded_by") or recorded_by or "",
                "note": r.get("note") or "", "is_out_of_range": flag, "created_at": now_iso,
            })
            saved += 1
            out += 1 if flag else 0
            results.append({"check_item_id": item["id"], "item_name": item["item_name"],
                            "is_out_of_range": flag, "action": action, "reason": reason,
                            "value_number": vn, "value_text": vt, "overwrote": 1 if overwrote else 0})
    return {"saved": saved, "out_of_range": out, "items": results,
            "reading_date": reading_date, "transaction": "single"}


def recalc_out_of_range(conn, check_item_id):
    """基准被改后重算该检查项已存读数的 is_out_of_range（保持库内标记与当前基准一致）。
    返回改动行数。规格 §5 第 6 条要求「改基准后旧点的标记会翻」。
    """
    item = conn.execute("SELECT * FROM check_items WHERE id=?", (check_item_id,)).fetchone()
    if item is None:
        return 0
    item = dict(item)
    changed = 0
    with conn:
        for row in conn.execute("SELECT * FROM readings WHERE check_item_id=?", (check_item_id,)).fetchall():
            flag, _a, _r = judge(item, row["value_number"], row["value_text"])
            if int(flag) != int(row["is_out_of_range"]):
                conn.execute("UPDATE readings SET is_out_of_range=?, updated_at=COALESCE(updated_at, created_at) WHERE id=?",
                             (flag, row["id"]))
                changed += 1
    return changed


# ---- 累计量与同期对比 -------------------------------------------------------


def daily_diffs(points):
    """累计型（电表/小时数/发电量）画日差值：今日读数 − 上一有效读数。

    内部工单：差值必须按**日历天**算，不能拿列表里的前一个点当前一天。
    中间缺填报时（gap>1）这一柱代的是 N 天的总量，直接当日用量会虚高：
      gap == 1 → why=""（正常绿柱）
      gap >  1 → why="gap_Nd" + per_day=diff/N（前端标橙色并提示“缺填报”）
    负值或 None → 跳过并给出原因，不画进柱子。
    points: [{"date","value_number"}, ...]（本函数自己排序，不依赖传入序）。
    返回 [{"date","diff","skipped":0|1,"why","gap_days","per_day"}]
    """
    out, prev = [], None          # prev = (日期, 读数)
    for p in sorted(points, key=lambda x: str(x["date"])):
        v = p.get("value_number")
        try:
            d = dt.date.fromisoformat(str(p["date"]))
        except ValueError:
            out.append({"date": p["date"], "diff": None, "skipped": 1, "why": "bad_date",
                        "gap_days": None, "per_day": None})
            continue
        row = {"date": p["date"], "diff": None, "skipped": 1, "why": "",
               "gap_days": None, "per_day": None}
        if prev is None:
            row["why"] = "first_reading"
        elif v is None:
            row["why"] = "no_value"
        else:
            gap = (d - prev[0]).days
            if v < prev[1]:
                row["why"] = "negative_rollover"
                row["gap_days"] = gap
            else:
                diff = round(v - prev[1], 4)
                row.update({"diff": diff, "skipped": 0, "gap_days": gap})
                if gap > 1:                       # 跳天：总量保留，另给日均
                    row["why"] = f"gap_{gap}d"
                    row["per_day"] = round(diff / gap, 4)
        out.append(row)
        if v is not None:
            prev = (d, float(v))
    return out


def month_vs_last_month(points, today=None):
    """累计量「当月 vs 上月同期」：同期 = 相同的 day-of-month，且都取到今日为止。

    口径：只累加**相邻两天**的差值（差值归后一天）。
    跳天空档（例如缺一个周末、或跨月不连续）不计入任何月，
    否则会把多天的用量塞进一天，月度对比直接失真。
    返回 {this_month, last_month_same_period, last_month_full, pct_vs_same_period, days_this, days_last, note, period_label}
    """
    today = today or dt.date.today()
    seq = []
    for p in sorted(points, key=lambda x: str(x["date"])):
        v = p.get("value_number")
        if v is None:
            continue
        try:
            d = dt.date.fromisoformat(str(p["date"]))
        except ValueError:
            continue
        seq.append((d, float(v)))

    def _attributed():
        """[(日期, 当日增量)]，仅相邻天且不倒退"""
        out = []
        for (d0, v0), (d1, v1) in zip(seq, seq[1:]):
            if (d1 - d0).days == 1 and v1 >= v0:
                out.append((d1, v1 - v0))
        return out

    pairs = _attributed()

    def _sum(year, month, max_day):
        vals = [(d, dv) for d, dv in pairs if d.year == year and d.month == month and d.day <= max_day]
        return round(sum(dv for _d, dv in vals), 2), len(vals)

    y, m = today.year, today.month
    ly, lm = (y - 1, 12) if m == 1 else (y, m - 1)
    this_month, n_this = _sum(y, m, today.day)
    last_same, n_last = _sum(ly, lm, today.day)
    full_last, _ = _sum(ly, lm, 31)
    pct = None if not last_same else round(100.0 * (this_month - last_same) / last_same, 1)
    note = ""
    if n_this == 0:
        note = "当月无相邻两天的增量（数据不足或跳天空档多）"
    elif n_last == 0:
        note = "上月同期无数据，百分比不可算"
    return {"this_month": this_month, "last_month_same_period": last_same,
            "last_month_full": full_last, "pct_vs_same_period": pct,
            "days_this": n_this, "days_last": n_last, "note": note,
            "period_label": f"{y}-{m:02d} 1..{today.day} vs {ly}-{lm:02d} 1..{today.day}"}


# ---- 自检（规格 §5 第 8 条：6 条 assert） -----------------------------------


def _selftest():
    num = {"input_type": "number", "min_safe": 35.0, "max_safe": 40.0,
           "out_of_range_action": "通知值班；先查车间用气量与是否漏气，再确认加载阀", "options": None}
    sel = {"input_type": "select", "min_safe": None, "max_safe": None,
           "out_of_range_action": '非"运行"→立即到现场确认', "options": '["运行","停机","故障"]'}

    # 1 范围内
    assert judge(num, 38.2)[0] == 0, "范围内应判 0"
    # 2 上/下越界（合并为一条断言，保持「6 条 assert」的口径）
    assert (judge(num, 33.1)[0] == 1 and judge(num, 33.1)[2] == "below_min"
            and judge(num, 41.0)[0] == 1 and judge(num, 41.0)[2] == "above_max"), "上下越界标记不对"
    # 3 文本项：正常态与非常态
    assert judge(sel, None, "运行")[0] == 0 and judge(sel, None, "故障")[0] == 1, "select 非首个值算越界"
    # 4 累计量日差值：倒退要跳过（保持 6 条 assert 口径，跳天判据并进本条）
    d = daily_diffs([{"date": "2026-12-01", "value_number": 100}, {"date": "2026-12-02", "value_number": 130},
                     {"date": "2026-12-03", "value_number": 120}])
    g = daily_diffs([{"date": "2026-12-01", "value_number": 100}, {"date": "2026-12-04", "value_number": 160}])
    assert ([x["diff"] for x in d] == [None, 30, None] and d[2]["why"] == "negative_rollover"
            and g[1]["why"] == "gap_3d" and g[1]["diff"] == 60.0
            and g[1]["per_day"] == 20.0 and g[1]["skipped"] == 0), \
        f"倒退要跳过、跳天要保留总量并给日均: d={d} g={g[1]}"
    # 5 同期对比：当月 1..3 与上月 1..3
    pts = [{"date": f"2026-11-0{i}", "value_number": 100 * i} for i in range(1, 4)] + \
          [{"date": f"2026-12-0{i}", "value_number": 500 + 200 * i} for i in range(1, 4)]
    cmp_ = month_vs_last_month(pts, today=dt.date(2026, 12, 3))
    assert cmp_["this_month"] == 400.0 and cmp_["last_month_same_period"] == 200.0 and cmp_["pct_vs_same_period"] == 100.0, \
        f"同期对比口径不符: {cmp_}"
    # 6 None 值不判越界（未填 ≠ 异常）
    assert judge(num, None)[2] == "empty" and judge(sel, None, "")[2] == "empty", "空值不能算越界"
    print("OK 6/6")
    return True


if __name__ == "__main__":
    _selftest()
