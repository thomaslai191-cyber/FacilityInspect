"""内部工单 — 采集档案 API + 设备 token + 入站推送 + 自动序列查询。

安全边界（维护者 12-07 裁死，四条都在代码里指认得出）：
  · token **只存加盐哈希**（PBKDF2-HMAC-SHA256），明文仅在创建/轮换时返回一次；
  · 每档案一个 token，可单独撤销（`token_revoked_at` 非空即失效）；
  · 推送路由**只允许写 `auto_readings`**，绝不碰 `readings`；
  · 每 token 每分钟限流，超限 429；未授权 401 **且不落库**；
  · 日志与错误信息**不打印 token、不打印 IP 之外的敏感值**（host 只出现在档案字段里）。

要动哪里：
  · 连接方式与字段联动 .... CONN_KINDS / DEV_FIELDS
  · token 算法 ............. _issue_token()
  · 限流窗口 ............... _RATE（内存层，进程重启即清零 —— 与车道网关那层同病，已记档）
"""
import datetime as _dt
import hashlib
import hmac
import os
import ipaddress
import json
import secrets
import time

from fastapi import APIRouter, Header, HTTPException, Query, Request

import auth
import collector
import db

router = APIRouter()

CONN_KINDS = ("none", "modbus_tcp", "modbus_rtu_over_tcp", "rtu_serial", "esp32_push", "daikin_local")
DEV_FIELDS = ("equipment_id", "conn_kind", "host", "port", "serial_port", "baudrate", "parity",
              "stopbits", "unit_id", "rs485_bus_key", "timeout_ms", "poll_seconds",
              "controller_model", "iface", "pointlist_available", "notes",
              "rate_limit_per_minute", "enabled")
PT_FIELDS = ("device_id", "check_item_id", "item_template_id", "name", "fc", "register", "count",
             "dtype", "word_order", "bit_index", "scale", "offset", "unit", "enum_map",
             "poll_seconds", "enabled")
DTYPES = ("int16", "uint16", "int32", "uint32", "float32", "bits")
WORDS = ("ABCD", "CDAB", "BADC", "DCBA")

_RATE = {}          # token_hint → [epoch_minute, count]；内存层，重启清零（已知弱点，记在 README）


def _mgr(x_role):
    auth.require_manager(x_role)


def _now_iso():
    return collector.utc_ts()


def _issue_token(conn, dev_id):
    """生成设备 token：库里只存 加盐哈希 + 前 4 位提示；明文只返回这一次。"""
    raw = secrets.token_urlsafe(24)
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", raw.encode("utf-8"), salt.encode("utf-8"), 120000)
    conn.execute("UPDATE device_connect SET token_hash=?, token_salt=?, token_hint=?,"
                 " token_created_at=?, token_revoked_at=NULL, updated_at=? WHERE id=?",
                 (h.hex(), salt, raw[:4], _now_iso(), _now_iso(), dev_id))
    conn.commit()
    return raw


def _check_token(conn, token):
    """返回该 token 对应的档案行；不匹配一律 None（调用方给 401，且不落库）。"""
    if not token:
        return None
    hint = token[:4]
    for r in conn.execute("SELECT * FROM device_connect WHERE token_hint=? AND token_hash IS NOT NULL",
                          (hint,)).fetchall():
        if r["token_revoked_at"]:
            return None
        want = bytes.fromhex(r["token_hash"])
        got = hashlib.pbkdf2_hmac("sha256", token.encode("utf-8"), r["token_salt"].encode("utf-8"), 120000)
        if hmac.compare_digest(want, got):
            return dict(r)
    return None


def _rate_ok(dev, token):
    limit = int(dev.get("rate_limit_per_minute") or 60)
    minute = int(time.time() // 60)
    key = "%s:%s" % (dev["id"], token[:4])
    slot = _RATE.get(key)
    if slot is None or slot[0] != minute:
        _RATE[key] = [minute, 1]
        return True
    if slot[1] >= limit:
        return False
    slot[1] += 1
    return True


def _validate_device(body: dict, conn, pk=None):
    kind = body.get("conn_kind")
    if kind not in CONN_KINDS:
        raise HTTPException(422, "conn_kind 只能是 %s" % (CONN_KINDS,))
    eq = body.get("equipment_id")
    if not eq or not conn.execute("SELECT 1 FROM equipment WHERE id=?", (eq,)).fetchone():
        raise HTTPException(422, "equipment_id 必须指向已存在的设备")
    # R3（内部工单）：一台机常有 2–3 个 Modbus 站号，所以"这台机已有档案"不再是拒绝理由。
    # 真正该拦的是**同一目标组合重复**（设备 + 连接方式 + host + port + 站号），
    # 与库里的表达式唯一索引 ux_dc_target 同一口径 —— 两处不一致就会出现"界面能建、库插不进"。
    unit = body.get("unit_id")
    unit = int(unit) if unit not in (None, "") else None
    dup = conn.execute(
        "SELECT id FROM device_connect WHERE equipment_id=? AND conn_kind=?"
        " AND COALESCE(host,'')=COALESCE(?, '') AND COALESCE(port,-1)=COALESCE(?,-1)"
        " AND COALESCE(unit_id,0)=COALESCE(?,0) AND id<>?",
        (eq, kind, (body.get("host") or "").strip() or None, body.get("port"), unit, pk or -1)).fetchone()
    if dup:
        raise HTTPException(409, "同样的目标已建过（设备 %s / %s / 站号 %s，档案 id=%d）；"
                                 "要加另一个站号请改站号后再新建" % (eq, kind, unit if unit is not None else "无", dup["id"]))
    if kind in ("modbus_tcp", "modbus_rtu_over_tcp", "daikin_local") and not (body.get("host") or "").strip():
        raise HTTPException(422, "%s 需要填 host" % kind)
    if kind == "rtu_serial" and not (body.get("serial_port") or "").strip():
        raise HTTPException(422, "rtu_serial 需要填 COM 口（serial_port）")
    if body.get("unit_id") not in (None, "") and not 1 <= int(body["unit_id"]) <= 247:
        raise HTTPException(422, "站号要在 1–247")
    if body.get("iface") not in (None, "", "RS485", "Ethernet", "WiFi", "none"):
        raise HTTPException(422, "iface 取值不对")
    if body.get("pointlist_available") not in (None, "", "yes", "no", "unknown"):
        raise HTTPException(422, "pointlist_available 只能是 yes/no/unknown")


def _validate_point(body: dict, conn):
    fc = int(body.get("fc") or 0)
    if fc not in collector.READ_ONLY_FC:
        # 双保险：库层 CHECK 也会拒；这里先给人类可读的 422
        raise HTTPException(422, "功能码只许 0x01/0x02/0x03/0x04（读），0x%02X 是写或非法，拒绝" % fc)
    if not conn.execute("SELECT 1 FROM device_connect WHERE id=?", (body.get("device_id"),)).fetchone():
        raise HTTPException(404, "device_id 不存在，先建接入档案")
    ci = body.get("check_item_id")
    if not conn.execute("SELECT 1 FROM check_items WHERE id=?", (ci,)).fetchone():
        raise HTTPException(422, "check_item_id 必须指向已存在的点检项（取数一律以它为准）")
    if body.get("dtype") not in DTYPES:
        raise HTTPException(422, "dtype 只能是 %s" % (DTYPES,))
    if body.get("word_order") not in WORDS:
        raise HTTPException(422, "word_order 只能是 %s" % (WORDS,))
    # 注意 register 可以是 0：`body.get("register") or -1` 会把 0 当成没填（上一版实测炸在 422）
    if body.get("register") is None:
        raise HTTPException(422, "寄存器地址必填（0 是合法地址）")
    reg = int(body["register"])
    if not 0 <= reg <= 65535:
        raise HTTPException(422, "寄存器地址要在 0–65535")
    cnt = int(body.get("count") if body.get("count") is not None else 1)
    if not 1 <= cnt <= 8:
        raise HTTPException(422, "寄存器数量要在 1–8")
    if body.get("enum_map"):
        try:
            m = json.loads(body["enum_map"])
            assert isinstance(m, dict)
        except (ValueError, AssertionError):
            raise HTTPException(422, "enum_map 要是 JSON 对象，例如 0=停机, 1=运行 那种键值")


# ── 接入档案 CRUD ──────────────────────────────────────────────────────────
@router.get("/api/collect/devices")
def list_devices(all: int = 0):
    conn = db.connect()
    try:
        sql = ("SELECT d.*, e.code AS equipment_code, e.name AS equipment_name, "
               "(SELECT COUNT(*) FROM device_point p WHERE p.device_id=d.id AND p.enabled=1) AS n_points, "
               "(SELECT COUNT(*) FROM auto_readings a WHERE a.device_id=d.id) AS n_rows, "
               "(SELECT MAX(ts) FROM auto_readings a WHERE a.device_id=d.id) AS last_row_ts, "
               # R5③：现场要一眼看出哪台在掉线 —— 最后成功时间、最后值、连续失败次数
               "(SELECT MAX(last_ok_at) FROM device_point p WHERE p.device_id=d.id) AS last_ok_at, "
               "(SELECT MAX(consec_fails) FROM device_point p WHERE p.device_id=d.id) AS max_consec_fails, "
               "(SELECT COALESCE(CAST(value_number AS TEXT), value_text) FROM auto_readings a "
               "  WHERE a.device_id=d.id ORDER BY a.ts DESC LIMIT 1) AS last_value "
               "FROM device_connect d JOIN equipment e ON e.id=d.equipment_id")
        if not all:
            sql += " WHERE d.enabled=1"
        out = []
        for r in conn.execute(sql + " ORDER BY e.code").fetchall():
            d = dict(r)
            d["has_token"] = bool(d.pop("token_hash", None))
            d.pop("token_salt", None)            # 绝不外发盐与哈希
            out.append(d)
        return out
    finally:
        conn.close()


@router.post("/api/collect/devices")
def add_device(body: dict, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        _validate_device(body, conn)
        now = _now_iso()
        cur = conn.execute(
            "INSERT INTO device_connect (equipment_id, conn_kind, host, port, serial_port, baudrate,"
            " parity, stopbits, unit_id, rs485_bus_key, timeout_ms, poll_seconds, controller_model,"
            " iface, pointlist_available, notes, rate_limit_per_minute, enabled, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (body["equipment_id"], body["conn_kind"], body.get("host"), body.get("port"),
             body.get("serial_port"), int(body.get("baudrate") or 9600), body.get("parity") or "E",
             int(body.get("stopbits") or 1), body.get("unit_id"), body.get("rs485_bus_key"),
             int(body.get("timeout_ms") or 1500), int(body.get("poll_seconds") or 300),
             body.get("controller_model"), body.get("iface"), body.get("pointlist_available") or "unknown",
             body.get("notes"), int(body.get("rate_limit_per_minute") or 60),
             1 if body.get("enabled") else 0, now, now))
        conn.commit()
        return {"id": cur.lastrowid}
    finally:
        conn.close()


@router.patch("/api/collect/devices/{did}")
def patch_device(did: int, body: dict, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        cur = conn.execute("SELECT * FROM device_connect WHERE id=?", (did,)).fetchone()
        if not cur:
            raise HTTPException(404, "档案不存在")
        merged = {**dict(cur), **body}
        _validate_device(merged, conn, pk=did)
        sets, args = [], []
        for k in DEV_FIELDS:
            if k in body:
                sets.append(k + "=?")
                args.append(body[k])
        if not sets:
            raise HTTPException(422, "没有可更新的字段")
        sets += ["updated_at=?", "updated_by=?"]
        args += [_now_iso(), body.get("updated_by") or "manager"]
        args.append(did)
        conn.execute("UPDATE device_connect SET " + ", ".join(sets) + " WHERE id=?", args)
        conn.commit()
        return {"updated": did}
    finally:
        conn.close()


@router.post("/api/collect/devices/{did}/token")
def rotate_token(did: int, x_role: str | None = Header(None)):
    """生成/轮换 token。★ 明文只在这里返回一次，之后谁也取不回来。"""
    _mgr(x_role)
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM device_connect WHERE id=?", (did,)).fetchone():
            raise HTTPException(404, "档案不存在")
        raw = _issue_token(conn, did)
        return {"token": raw, "hint": raw[:4], "note": "只此一次，请当场存进设备侧；库里只存加盐哈希"}
    finally:
        conn.close()


@router.post("/api/collect/devices/{did}/token/revoke")
def revoke_token(did: int, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        n = conn.execute("UPDATE device_connect SET token_revoked_at=?, updated_at=? WHERE id=?",
                         (_now_iso(), _now_iso(), did)).rowcount
        conn.commit()
        if not n:
            raise HTTPException(404, "档案不存在")
        return {"revoked": did}
    finally:
        conn.close()


# ── 点位 CRUD ──────────────────────────────────────────────────────────────
@router.get("/api/collect/devices/{did}/points")
def list_points(did: int):
    conn = db.connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT p.*, c.item_name, c.unit AS item_unit, c.min_safe, c.max_safe FROM device_point p "
            "LEFT JOIN check_items c ON c.id=p.check_item_id WHERE p.device_id=? ORDER BY p.id", (did,)).fetchall()]
    finally:
        conn.close()


@router.post("/api/collect/devices/{did}/points")
def add_point(did: int, body: dict, x_role: str | None = Header(None)):
    _mgr(x_role)
    body = {**body, "device_id": did}
    conn = db.connect()
    try:
        _validate_point(body, conn)
        dev = conn.execute("SELECT equipment_id FROM device_connect WHERE id=?", (did,)).fetchone()
        now = _now_iso()
        cur = conn.execute(
            "INSERT INTO device_point (device_id, equipment_id, check_item_id, item_template_id, name,"
            " fc, register, count, dtype, word_order, bit_index, scale, offset, unit, enum_map,"
            " poll_seconds, enabled, created_at, updated_at, updated_by)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (did, dev["equipment_id"], body["check_item_id"], body.get("item_template_id"),
             body.get("name") or "", body["fc"], body["register"], int(body.get("count") or 1),
             body["dtype"], body["word_order"], body.get("bit_index"),
             float(body.get("scale") if body.get("scale") is not None else 1.0),
             float(body.get("offset") if body.get("offset") is not None else 0.0),
             body.get("unit"), body.get("enum_map"), body.get("poll_seconds"),
             1 if body.get("enabled", 1) else 0, now, now, body.get("updated_by") or "manager"))
        conn.commit()
        return {"id": cur.lastrowid}
    finally:
        conn.close()


@router.patch("/api/collect/points/{pid}")
def patch_point(pid: int, body: dict, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        cur = conn.execute("SELECT * FROM device_point WHERE id=?", (pid,)).fetchone()
        if not cur:
            raise HTTPException(404, "点位不存在")
        merged = {**dict(cur), **body}
        _validate_point(merged, conn)
        sets, args = [], []
        for k in PT_FIELDS:
            if k in body:
                sets.append(k + "=?")
                args.append(body[k])
        if not sets:
            raise HTTPException(422, "没有可更新的字段")
        # 审计：谁、什么时候改的 —— scale/offset/word_order 写错会静默错下去，必须可追
        sets += ["updated_at=?", "updated_by=?"]
        args += [_now_iso(), body.get("updated_by") or "manager", pid]
        conn.execute("UPDATE device_point SET " + ", ".join(sets) + " WHERE id=?", args)
        conn.commit()
        return {"updated": pid}
    finally:
        conn.close()


@router.delete("/api/collect/points/{pid}")
def disable_point(pid: int, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        n = conn.execute("UPDATE device_point SET enabled=0, updated_at=?, updated_by=? WHERE id=?",
                         (_now_iso(), "manager", pid)).rowcount
        conn.commit()
        if not n:
            raise HTTPException(404, "点位不存在")
        return {"disabled": pid}
    finally:
        conn.close()


# ── 入站推送（ESP32 / 任何主动上报设备）─────────────────────────────────────
@router.post("/api/collect/push")
def push(request: Request, body: dict, x_device_token: str | None = Header(None)):
    """设备主动推。只写 auto_readings；未授权 401 且不落库；超限 429。"""
    conn = db.connect()
    dev = _check_token(conn, x_device_token) if x_device_token else None
    if dev is None:
        conn.close()
        # 不打印 token，也不区分"没这个 token"与"已撤销"，避免给探测者信息
        raise HTTPException(401, "设备凭据无效")
    try:
        if not _rate_ok(dev, x_device_token):
            raise HTTPException(429, "超过每分钟上限（rate_limit_per_minute=%d）"
                               % int(dev.get("rate_limit_per_minute") or 60))
        pts = {r["name"]: dict(r) for r in conn.execute(
            "SELECT * FROM device_point WHERE device_id=? AND enabled=1", (dev["id"],)).fetchall()}
        if not pts:
            raise HTTPException(422, "该档案还没有启用的点位")
        values = body.get("values") or {}
        if not isinstance(values, dict) or not values:
            raise HTTPException(422, "values 要是一个非空对象")
        ts = body.get("ts") or _now_iso()
        # 光查长度与结尾 Z 不够：上一版实测 2026-12-07T01:69:00Z 也收下了（分钟 69 根本不存在），
        # 这种值进了 ux_auto_pt 会占住一个"永远不会有真实数据"的键位，聚合出来还是 last_ts。
        try:
            _dt.datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            raise HTTPException(422, "ts 必须是定宽秒级 ISO：YYYY-MM-DDTHH:MM:SSZ（各段要合法）")
        stored = replay = unknown = 0
        src = "%s:%s" % (collector.SOURCE_PREFIX.get(dev["conn_kind"], "auto:push"),
                         dev.get("host") or dev["equipment_id"])
        for name, val in values.items():
            p = pts.get(name)
            if p is None:
                unknown += 1
                continue
            num = None
            txt = None
            try:
                num = float(val)
            except (TypeError, ValueError):
                txt = str(val)
            if collector.store_auto(conn, p["equipment_id"], p["check_item_id"],
                                    p.get("item_template_id"), dev["id"], p["id"],
                                    num, txt, src, ts=ts, raw=str(val)):
                stored += 1
                collector._mark_ok(conn, p["id"])
            else:
                replay += 1
        return {"stored": stored, "replay_dropped": replay, "unknown_points": unknown, "ts": ts}
    finally:
        conn.close()


# ── 采集配置与手动跑一轮 ────────────────────────────────────────────────────
@router.get("/api/collect/config")
def get_config():
    conn = db.connect()
    try:
        r = conn.execute("SELECT * FROM collect_config WHERE id=1").fetchone()
        return dict(r or {})
    finally:
        conn.close()


@router.patch("/api/collect/config")
def patch_config(body: dict, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        if "retention_days" in body and not 30 <= int(body["retention_days"]) <= 3650:
            raise HTTPException(422, "保留期要在 30–3650 天")
        sets, args = [], []
        for k in ("retention_days", "prune_enabled"):
            if k in body:
                sets.append(k + "=?")
                args.append(int(body[k]))
        if not sets:
            raise HTTPException(422, "只许改 retention_days / prune_enabled")
        sets.append("updated_at=?")
        args += [_now_iso()]
        args.append(1)
        conn.execute("UPDATE collect_config SET " + ", ".join(sets) + " WHERE id=?", args)
        conn.commit()
        return dict(conn.execute("SELECT * FROM collect_config WHERE id=1").fetchone())
    finally:
        conn.close()


@router.post("/api/collect/run-once")
def run_once(x_role: str | None = Header(None)):
    """手动跑一轮采集（烟测与现场排障用）。"""
    _mgr(x_role)
    conn = db.connect()
    try:
        return collector.poll_once(conn)
    finally:
        conn.close()


@router.post("/api/collect/prune")
def run_prune(dry_run: int = 1, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        return {"affected": collector.prune(conn, dry_run=bool(dry_run))}
    finally:
        conn.close()


# ── 自动序列查询（趋势图开关 / 日表聚合 / 网格）──────────────────────────────
@router.get("/api/auto/summary")
def auto_summary(date: str | None = Query(None), equipment_id: int | None = Query(None)):
    """按 (设备, 项) 聚合当日自动值：末值 / 最小 / 最大 / 越界次数 / 行数 / 来源。

    取数以 check_item_id 为准（现役 22 项没有模板谱系，拿 item_template_id 当主键
    会让老库数据在图上凭空消失 —— 那是最难查的错）。
    """
    import datetime as dt
    day = date or dt.date.today().isoformat()
    conn = db.connect()
    try:
        lo_ts, hi_ts = collector.local_day_utc_range(day)
        sql = ["SELECT a.equipment_id, a.check_item_id, COUNT(*) AS n, MIN(a.ts) AS first_ts,"
               " MAX(a.ts) AS last_ts, MIN(COALESCE(a.value_number, a.value_text)) AS lo,"
               " MAX(COALESCE(a.value_number, a.value_text)) AS hi,"
               " SUM(a.is_out_of_range) AS out_count, GROUP_CONCAT(DISTINCT a.source) AS sources"
               " FROM auto_readings a WHERE a.ts >= ? AND a.ts < ?"]
        args = [lo_ts, hi_ts]
        if equipment_id:
            sql.append("AND a.equipment_id=?")
            args.append(equipment_id)
        sql.append("GROUP BY a.equipment_id, a.check_item_id")
        rows = [dict(r) for r in conn.execute(" ".join(sql), args).fetchall()]
        for r in rows:
            last = conn.execute(
                "SELECT value_number, value_text, is_out_of_range, quality FROM auto_readings "
                "WHERE equipment_id=? AND check_item_id=? AND ts>=? AND ts<? ORDER BY ts DESC LIMIT 1",
                (r["equipment_id"], r["check_item_id"], lo_ts, hi_ts)).fetchone()
            r["last_value"] = (last["value_number"] if last["value_number"] is not None
                               else last["value_text"]) if last else None
            r["last_out"] = last["is_out_of_range"] if last else 0
            r["last_quality"] = last["quality"] if last else None
            e = conn.execute("SELECT code, name FROM equipment WHERE id=?", (r["equipment_id"],)).fetchone()
            c = conn.execute("SELECT item_name, unit FROM check_items WHERE id=?", (r["check_item_id"],)).fetchone()
            r["equipment_code"] = e["code"] if e else ""
            r["equipment_name"] = e["name"] if e else ""
            r["item_name"] = c["item_name"] if c else ""
            r["unit"] = c["unit"] if c else ""
        return {"date": day, "count": len(rows), "items": rows,
                "utc_window": [lo_ts, hi_ts], "tz_offset_hours": collector.LOCAL_OFFSET_HOURS}
    finally:
        conn.close()


@router.get("/api/auto/series")
def auto_series(equipment_id: int, check_item_id: int, days: int = 7):
    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT ts, value_number, value_text, is_out_of_range, quality, source FROM auto_readings "
            "WHERE equipment_id=? AND check_item_id=? ORDER BY ts", (equipment_id, check_item_id)).fetchall()]
        return {"equipment_id": equipment_id, "check_item_id": check_item_id, "count": len(rows),
                "points": rows}
    finally:
        conn.close()

@router.get("/api/auto/series-units")
def auto_series_units(equipment_id: int, check_item_id: int, days: int = 7,
                      date: str | None = Query(None)):
    """R8：趋势图按**站号**拆线 —— 一台机挂 2–3 个从站时，混在一条线上看不出是谁报的。

    每条线 = (检查项 × 站号)。图例只给 `u<站号>` 与档案名/控制器型号，
    **绝不给真实 IP**：IP 只在现役库里（公开包与页面图例都不该带它，12-07 定的边界）。
    人工值不在这条路径里 —— 前端把人工序列画实线、自动序列画虚线，**不做平均合并**。
    """
    import datetime as dt
    day = date or dt.date.today().isoformat()
    span = max(1, min(int(days), 366))
    start = (dt.date.fromisoformat(day) - dt.timedelta(days=span - 1)).isoformat()
    conn = db.connect()
    try:
        prof = [dict(r) for r in conn.execute(
            "SELECT id, unit_id, controller_model, conn_kind, host, port, notes"
            " FROM device_connect WHERE equipment_id=?", (equipment_id,)).fetchall()]
        by_id = {p["id"]: p for p in prof}
        rows = [dict(r) for r in conn.execute(
            "SELECT device_id, ts, value_number, value_text, is_out_of_range, quality"
            " FROM auto_readings WHERE equipment_id=? AND check_item_id=? ORDER BY ts",
            (equipment_id, check_item_id)).fetchall()]
        units = {}
        for r in rows:
            p = by_id.get(r["device_id"]) or {}
            u = p.get("unit_id")
            key = u if u is not None else 0
            d = str(r["ts"])[:10]
            bucket = units.setdefault(key, {"unit": u, "profile_id": r["device_id"],
                                            "label": _unit_label(p), "points": {}})
            v = r["value_number"] if r["value_number"] is not None else r["value_text"]
            # 同一站号同一天多次采样：图线取当日**末值**，不是平均 ——
            # 平均会把"早上正常、下午超标"抹平成看起来正常，那是最危险的画法
            bucket["points"][d] = {"value": v, "out": int(r["is_out_of_range"] or 0),
                                   "quality": r["quality"], "ts": r["ts"]}
        out = []
        for key in sorted(units):
            b = units[key]
            pts = [{"date": k, **v} for k, v in sorted(b["points"].items())
                   if k >= start]
            if not pts:
                continue
            out.append({"unit": b["unit"], "profile_id": b["profile_id"], "label": b["label"],
                        "count": len(pts), "points": pts,
                        "out_count": sum(1 for x in pts if x["out"])})
        return {"equipment_id": equipment_id, "check_item_id": check_item_id,
                "days": span, "start": start, "end": day, "units": out,
                "note": "每条线 = 检查项 × 站号；取当日末值（不平均）；图例不含真实 IP"}
    finally:
        conn.close()


def _unit_label(p: dict) -> str:
    """图例文字：优先控制器型号，其次档案备注；**永远不含 host/IP**。"""
    model = str(p.get("controller_model") or "").strip()
    kind = str(p.get("conn_kind") or "").strip()
    u = p.get("unit_id")
    tail = "u%s" % (u if u is not None else "-")
    name = model or kind
    return ("%s · %s" % (tail, name)) if name else tail


# ── 采集器运行控制（厂方 12-07 定：跑在厂内常开机的 exe 进程内，界面上可启停）──
@router.get("/api/collect/status")
def collect_status():
    import collector_thread
    return collector_thread.status()


@router.post("/api/collect/start")
def collect_start(x_role: str | None = Header(None)):
    _mgr(x_role)
    import collector_thread
    return collector_thread.start()


@router.post("/api/collect/stop")
def collect_stop(x_role: str | None = Header(None)):
    _mgr(x_role)
    import collector_thread
    return collector_thread.stop()


@router.post("/api/collect/scan")
def scan_subnet(subnet: str | None = Query(None), limit: int = Query(60),
                mdns: int = Query(1), mdns_seconds: float = Query(3.0),
                probe_units: int = Query(1), unit_timeout_ms: int = Query(300),
                x_role: str | None = Header(None)):
    """扫本机网段找候选设备。

    诚实边界（必须写清，否则会被当成"自动识别设备"）：扫描只能给出**活着的 IP/MAC + 开着的端口**，
    认不出 Modbus 站号、寄存器、点表 —— 那三样仍然要厂务逐台填，或由设备点表初表回填。
    另外这台开发机不在厂网（厂方 12-07 确认），所以这里扫出来的永远是办公室设备；
    真正的扫描要在厂内那台常开机上跑。
    """
    _mgr(x_role)
    mdns_on = bool(mdns)
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
    import lan_discovery as LD
    net = subnet or None
    if not net:
        try:
            ip = LD.get_local_ip()
        except Exception:
            ip = ""
        if not ip:
            return {"hosts": [], "note": "取不到本机 IP（无网络或沙箱环境）"}
        net = ip.rsplit(".", 1)[0] + ".0/24"
    try:
        _n, _b, hosts = LD.parse_subnet(net)
    except ValueError:
        raise HTTPException(422, "网段写法不对，例如 <服务器IP>/24")
    hosts = hosts[:max(1, min(int(limit), 254))]
    found = []
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=32) as pool:
        for info in pool.map(lambda h: LD.discover_host(str(h), timeout=1), hosts):
            if not info:
                continue
            if not (info.get("alive") or info.get("open_ports")):
                continue
            found.append({"ip": info.get("ip"), "mac": info.get("mac"),
                          "hostname": info.get("hostname") or "",
                          "open_ports": info.get("open_ports") or [],
                          "guess": info.get("device_type") or "",
                          "oui": info.get("oui") or ""})
    # mDNS 合并：设备只要广播了 DNS-SD（比如带 zeroconf 的 ESP32），即使 TCP 没横幅也应进候选，
    # 而且要把现场认得出的服务名带回来 —— 这才是"同 WiFi 自动找设备"真正的落点。
    mdns = {"backend": "skipped", "types": [], "instances": []}
    if mdns_on:
        try:
            mdns = LD.mdns_enumerate(mdns_seconds)
        except Exception as e:
            mdns = {"backend": "error", "types": [], "instances": [], "note": str(e)[:120]}
    by_ip = {}
    for inst in mdns.get("instances", []):
        ip = inst.get("address") or ""
        if ip:
            by_ip.setdefault(ip, []).append(inst)
    for h in found:
        insts = by_ip.pop(h["ip"], [])
        if insts:
            h["mdns_names"] = [i["name"].split(".", 1)[0] for i in insts]
            h["mdns_types"] = sorted({i["type"] for i in insts})
    for ip, insts in by_ip.items():          # 只广播、TCP 没扫到的设备
        found.append({"ip": ip, "mac": "", "hostname": insts[0].get("server", ""),
                      "open_ports": sorted({i["port"] for i in insts if i.get("port")}),
                      "guess": "mDNS 广播", "oui": "",
                      "mdns_names": [i["name"].split(".", 1)[0] for i in insts],
                      "mdns_types": sorted({i["type"] for i in insts})})
    # R4：光知道"哪台在线"不够，厂方 要的是 unit。对开了 Modbus 口的主机逐台只读探站号。
    # 诚实分类：端口不开 / 端口开但一个站号都不答 / 探到了几个 —— 这三种在界面上必须分开写，
    # **绝不把"无响应"写成站号 1**（那会让人以为配好了）。
    if probe_units:
        import collector
        for h in found:
            ports = [int(x) for x in (h.get("open_ports") or []) if str(x).isdigit()]
            cand = [x for x in ports if x in (502, 503, 5020, 5021)] or ([502] if ports else [])
            h["unit_probe"] = {"attempted": False, "port": None, "units": [],
                               # 原因只在"状态本身说不清"时给；"端口开但不答站号"由前端标签表达，
                               # 两处都写就会在界面上印成同一句话两遍（12-07 实测）
                               "reason": "没有可试的 Modbus 端口" if not ports else ""}
            for pt in cand:
                try:
                    r = collector.discover_units(h["ip"], pt, 1, 247, timeout_ms=int(unit_timeout_ms))
                except Exception as e:
                    h["unit_probe"]["reason"] = "探测失败：%s" % type(e).__name__
                    continue
                h["unit_probe"].update({"attempted": True, "port": pt,
                                        "units": [{"unit": u["unit"], "fc": u["fc"],
                                                   "address": u["address"],
                                                   "registers": u["registers"]} for u in r["units"]],
                                        "scanned": r["scanned"], "timeout_ms": r["timeout_ms"]})
                if r["units"]:
                    break
            if h["unit_probe"]["units"]:
                h["unit_probe"]["reason"] = ""
    return {"subnet": net, "scanned": len(hosts), "hosts": found,
            "mdns_backend": mdns.get("backend"), "mdns_types": mdns.get("types", []),
            "note": "扫描只给候选（活着的主机、开放端口、以及广播出来的服务名），"
                    "站号/寄存器/点表仍需逐台确认；IP 与 MAC 只存现役库，不进导出与公开仓"}


@router.post("/api/collect/scan-units")
def scan_units(host: str = Query(...), port: int = Query(502),
               unit_min: int = Query(1), unit_max: int = Query(247),
               x_role: str | None = Header(None)):
    """扫一台 Modbus TCP 端点，列出哪些站号真的应答（只读功能码 0x03/0x04）。

    安全与正确性都在 `collector.discover_units` 里：写码整批拒绝、每站 ≤300ms、
    并发 ≤8、连不上立刻返回。这里只做入参收敛（IPv4 字面量、端口与站号范围钳制），
    不接受任意主机名/命令，避免把接口变成跳板。
    """
    _mgr(x_role)
    h = (host or "").strip()
    try:
        ipaddress.ip_address(h)
    except ValueError:
        raise HTTPException(422, "host 只接受 IPv4 字面量，例如 <服务器IP>")
    port = int(port)
    if not (1 <= port <= 65535):
        raise HTTPException(422, "端口范围 1..65535")
    lo = max(1, int(unit_min))
    hi = min(247, int(unit_max))
    if lo > hi:
        raise HTTPException(422, "站号范围不对（1..247）")
    import collector
    r = collector.discover_units(h, port, lo, hi)
    return {"host": h, "port": port, "scanned": r["scanned"], "found": r["found"],
            "units": r["units"], "timeout_ms": r["timeout_ms"], "concurrency": r["concurrency"],
            "note": "只读探测（0x03/0x04），不写任何寄存器；应答站号仍需与设备点表逐条核对，"
                    "站号存在不代表你知道它对应哪个测点"}


@router.post("/api/collect/scan/import")
def scan_import(body: dict, x_role: str | None = Header(None)):
    """把扫描结果里勾选的几台建成接入档案（IP 只进现役库）。"""
    _mgr(x_role)
    rows = body.get("hosts") or []
    kind = body.get("conn_kind") or "modbus_tcp"
    if kind not in CONN_KINDS:
        raise HTTPException(422, "conn_kind 不对")
    made = []
    skipped = []   # R4：同一目标已存在的组合，逐条报出去而不是整批失败
    conn = db.connect()
    try:
        eqs = [dict(r) for r in conn.execute(
            "SELECT id, code FROM equipment WHERE is_active=1 ORDER BY code").fetchall()]
        for i, h in enumerate(rows):
            ip = str(h.get("ip") or "").strip()
            if not ip:
                continue
            units = [int(u) for u in (h.get("units") or []) if str(u).isdigit()] or [None]
            eq = eqs[i % len(eqs)] if eqs else None
            if eq is None:
                raise HTTPException(422, "库里还没有设备，先在管理页建机器再导入")
            for u in units:
                try:
                    _validate_device({"equipment_id": eq["id"], "conn_kind": kind, "host": ip,
                                      "port": int(h.get("port") or 502), "unit_id": u}, conn)
                except HTTPException:
                    skipped.append({"ip": ip, "unit": u, "why": "同一目标已存在或参数不对"})
                    continue          # 单个组合不行不拖垮整批
                conn.execute(
                    "INSERT INTO device_connect (equipment_id, conn_kind, host, port, unit_id, iface,"
                    " controller_model, pointlist_available, notes, enabled, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (eq["id"], kind, ip, int(h.get("port") or 502), u, "Ethernet",
                     h.get("guess") or "扫描所得，型号未查证", "unknown",
                     "扫描导入 " + str(h.get("mac") or ""), 0, _now_iso(), _now_iso()))
                made.append({"ip": ip, "unit": u, "equipment": eq["code"]})
        conn.commit()
        return {"created": made, "skipped": skipped,
                "note": "默认 enabled=0，请逐台核对站号与点位后再启用；"
                        "一台机的多个站号会建成多行档案（R3）"}
    finally:
        conn.close()

