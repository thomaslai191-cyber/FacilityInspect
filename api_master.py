"""内部工单 需求 C — 机器主数据自编辑（设备 / 检查项的增、改、软停用）。

拆成独立模块的原因：`app.py` 有「≤300 行，超了就拆」的规格约束（12-03 已因 alerts 拆过一次）。

要动哪里：
  · 校验规则（min<max、code 唯一、options 至少 1 项）.... _check_equipment() / _check_item()
  · 加字段 ............................................. EQUIP_FIELDS / ITEM_FIELDS
  · 软停用 vs 真删 ...................................... 一律 is_active=0，本模块没有任何 DELETE FROM
"""
import json

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

import db
import logic
import auth

router = APIRouter()

EQUIP_FIELDS = ("name", "code", "category", "location", "is_active")
ITEM_FIELDS = ("equipment_id", "item_name", "unit", "min_safe", "max_safe",
               "input_type", "options", "out_of_range_action", "is_cumulative",
               "sort_order", "is_active")


def _mgr(x_role: str | None):
    """沿用同一把闸（auth.require_manager）：写主数据必须是 manager。
    正式认证做完前，同网段任何设备都能伪造这个头 —— 已知弱点，见 README §6-8。"""
    auth.require_manager(x_role)


def _num(v, field):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        raise HTTPException(422, f"{field} 必须是数字，收到的是 {v!r}")


def _check_equipment(body: dict, conn, pk: int | None = None):
    name = (body.get("name") or "").strip()
    code = (body.get("code") or "").strip()
    if not name:
        raise HTTPException(422, "设备名 name 不能为空")
    if not code:
        raise HTTPException(422, "设备编号 code 不能为空（QR 链接与告警都靠它）")
    if "is_active" in body and int(body["is_active"] or 0) not in (0, 1):
        raise HTTPException(422, "is_active 只能是 0 或 1")
    sql = "SELECT 1 FROM equipment WHERE code=? AND id<>?"
    args = (code, pk or -1)
    if conn.execute(sql, args).fetchone():
        raise HTTPException(409, f"编号 {code} 已被别的设备占用（code 必须唯一）")
    return {"name": name, "code": code}


def _check_item(body: dict, conn, cur_item: dict | None = None):
    """合并"改后生效值"再校验：PATCH 只传部分字段时，min/max/input_type 以现存值补齐。"""
    eff = dict(cur_item or {})
    for k in ITEM_FIELDS:
        if k in body:
            eff[k] = body[k]

    itype = (eff.get("input_type") or "number").strip()
    if itype not in ("number", "select"):
        raise HTTPException(422, "input_type 只能是 number 或 select")
    if not (eff.get("item_name") or "").strip():
        raise HTTPException(422, "检查项名 item_name 不能为空")
    eq_id = eff.get("equipment_id")
    if eq_id is None or not conn.execute("SELECT 1 FROM equipment WHERE id=?", (eq_id,)).fetchone():
        raise HTTPException(422, f"equipment_id={eq_id} 不存在，先把设备加出来")

    if itype == "number":
        lo, hi = _num(eff.get("min_safe"), "min_safe"), _num(eff.get("max_safe"), "max_safe")
        if lo is None or hi is None:
            raise HTTPException(422, "数值项的 min_safe / max_safe 都必填（判定口径靠它，不能为空）")
        if lo >= hi:
            raise HTTPException(422, f"min_safe({lo}) 必须小于 max_safe({hi})")
        eff["min_safe"], eff["max_safe"] = lo, hi
        eff["options"] = None
    else:
        raw = eff.get("options")
        try:
            opts = json.loads(raw) if isinstance(raw, str) else raw
        except (ValueError, TypeError):
            raise HTTPException(422, f"select 项的 options 必须是 JSON 数组字符串，收到 {raw!r}")
        if not isinstance(opts, list) or len([o for o in opts if str(o).strip()]) < 1:
            raise HTTPException(422, "select 项的 options 至少要有 1 个值（第一个 = 正常态）")
        eff["options"] = json.dumps([str(o).strip() for o in opts if str(o).strip()], ensure_ascii=False)
        eff["min_safe"] = eff["max_safe"] = None

    eff["is_cumulative"] = 1 if int(eff.get("is_cumulative") or 0) else 0
    eff["is_active"] = 1 if int(eff.get("is_active") if eff.get("is_active") is not None else 1) else 0
    eff["sort_order"] = int(eff.get("sort_order") or 0)
    return eff


class EquipmentIn(BaseModel):
    name: str
    code: str
    category: str | None = None
    location: str | None = None


class EquipmentPatch(BaseModel):
    name: str | None = None
    code: str | None = None
    category: str | None = None
    location: str | None = None
    is_active: int | None = None


class ItemIn(BaseModel):
    equipment_id: int
    item_name: str
    unit: str | None = None
    min_safe: float | None = None
    max_safe: float | None = None
    input_type: str = "number"
    options: str | None = None
    out_of_range_action: str | None = None
    is_cumulative: int = 0
    sort_order: int = 0


class ItemPatch(BaseModel):
    item_name: str | None = None
    unit: str | None = None
    min_safe: float | None = None
    max_safe: float | None = None
    options: str | None = None
    out_of_range_action: str | None = None
    is_cumulative: int | None = None
    sort_order: int | None = None
    is_active: int | None = None


def _dump(row, cols):
    return {c: row[c] for c in cols}


@router.post("/api/equipment")
def add_equipment(body: EquipmentIn, x_role: str | None = Header(None)):
    _mgr(x_role)
    c = db.connect()
    d = body.model_dump()
    _check_equipment(d, c)
    with c:
        cur = c.execute("INSERT INTO equipment (name,code,category,location,is_active) VALUES (?,?,?,?,1)",
                        (d["name"].strip(), d["code"].strip(), d.get("category"), d.get("location")))
        row = c.execute("SELECT * FROM equipment WHERE id=?", (cur.lastrowid,)).fetchone()
    c.close()
    return {"created": dict(row)}


@router.patch("/api/equipment/{eq_id}")
def patch_equipment(eq_id: int, body: EquipmentPatch, x_role: str | None = Header(None)):
    _mgr(x_role)
    c = db.connect()
    cur_row = c.execute("SELECT * FROM equipment WHERE id=?", (eq_id,)).fetchone()
    if cur_row is None:
        c.close()
        raise HTTPException(404, "设备不存在")
    body_d = {k: v for k, v in body.model_dump().items() if v is not None}
    if not body_d:
        c.close()
        raise HTTPException(422, "没有要改的字段")
    merged = {**dict(cur_row), **body_d}
    _check_equipment(merged, c, pk=eq_id)
    # 列名只可能来自 EquipmentPatch 的固定字段（不是用户自由文本），值一律参数绑定
    sets = ", ".join(k + "=?" for k in body_d)
    with c:
        c.execute("UPDATE equipment SET " + sets + " WHERE id=?", (*body_d.values(), eq_id))
        row = c.execute("SELECT * FROM equipment WHERE id=?", (eq_id,)).fetchone()
    c.close()
    return {"updated": dict(row),
            "note": "停用是软停用（is_active=0）：列表与录入页不再出现，历史读数照旧可查"}


@router.delete("/api/equipment/{eq_id}")
def disable_equipment(eq_id: int, x_role: str | None = Header(None)):
    """DELETE 语义 = 软停用，绝不真删（历史读数不能断链）。"""
    return patch_equipment(eq_id, EquipmentPatch(is_active=0), x_role)


@router.post("/api/check-items")
def add_item(body: ItemIn, x_role: str | None = Header(None)):
    _mgr(x_role)
    c = db.connect()
    d = body.model_dump()
    eff = _check_item(d, c)
    with c:
        cols = ("equipment_id", "item_name", "unit", "min_safe", "max_safe", "input_type",
                "options", "out_of_range_action", "is_cumulative", "sort_order", "is_active")
        cur = c.execute(
            "INSERT INTO check_items (" + ",".join(cols) + ") VALUES (" + ",".join("?" * len(cols)) + ")",
            tuple(eff[k] for k in cols))
        row = c.execute("SELECT * FROM check_items WHERE id=?", (cur.lastrowid,)).fetchone()
    c.close()
    return {"created": dict(row)}


@router.patch("/api/check-items/{item_id}")
def patch_item_full(item_id: int, body: ItemPatch, x_role: str | None = Header(None)):
    _mgr(x_role)
    c = db.connect()
    cur_row = c.execute("SELECT * FROM check_items WHERE id=?", (item_id,)).fetchone()
    if cur_row is None:
        c.close()
        raise HTTPException(404, "检查项不存在")
    body_d = {k: v for k, v in body.model_dump().items() if v is not None}
    if not body_d:
        c.close()
        raise HTTPException(422, "没有要改的字段")
    eff = _check_item(body_d, c, cur_item=dict(cur_row))
    upd = {k: eff[k] for k in body_d}
    # 同上：列名来自 ItemPatch 固定字段，值参数绑定
    sets = ", ".join(k + "=?" for k in upd)
    with c:
        c.execute("UPDATE check_items SET " + sets + " WHERE id=?", (*upd.values(), item_id))
        row = dict(c.execute("SELECT * FROM check_items WHERE id=?", (item_id,)).fetchone())
    # 基准或选项变了 → 该检查项的历史标记按新口径重算（沿用唯一判定函数，不另写一套）
    touched = {"min_safe", "max_safe", "options", "input_type"} & set(upd)
    changed = logic.recalc_out_of_range(c, item_id) if touched else 0
    c.close()
    return {"updated": row, "recalculated_fields": sorted(touched), "readings_recalculated": changed}


@router.delete("/api/check-items/{item_id}")
def disable_item(item_id: int, x_role: str | None = Header(None)):
    return patch_item_full(item_id, ItemPatch(is_active=0), x_role)


@router.get("/api/check-items/list")
def list_items(all: int = 0):
    """主数据表用：全部检查项（带所属设备名/编号）。all=1 含软停用项。只读，不需要 manager。"""
    c = db.connect()
    where = "1=1" if all else "ci.is_active=1"
    rows = c.execute(
        "SELECT ci.*, e.name AS equipment, e.code AS equipment_code "
        "FROM check_items ci JOIN equipment e ON e.id = ci.equipment_id "
        "WHERE " + where + " ORDER BY e.id, ci.sort_order, ci.id").fetchall()
    out = [dict(r) for r in rows]
    c.close()
    return {"count": len(out), "items": out}
