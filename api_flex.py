"""内部工单 — 通用化配置 API：族 / 模板 / 批量编号 / 药剂 / 套模板。

厂方 定调「不确定的没关系，你做成可以选的」：§8 那七个待确认项全部落到这里，
界面上能改完就不许回头改代码。因此本模块没有一处 `if code == "..."` 的机器硬编码。

拆独立模块的原因同 api_master：app.py 有「≤300 行」约束。

要动哪里：
  · 校验规则 ................. _check_family() / _check_template()
  · 批量编号规则 ............. families.next_code()（prefix + 位数 + 台数）
  · 套模板的冲突策略 ......... apply_templates()：同名项跳过，不覆盖厂务改过的范围
"""
from fastapi import APIRouter, Header, HTTPException
import datetime as _dt

from pydantic import BaseModel

import auth
import db
import families
import logic

router = APIRouter()

FREQS = families.FREQS
CHEMICAL_MARKER = "@chemicals"


def _today_iso():
    return _dt.date.today().isoformat()
MODES = families.CHECKED_BY_MODES


def _mgr(x_role: str | None):
    auth.require_manager(x_role)


class FamilyIn(BaseModel):
    name: str
    name_en: str | None = None
    family_key: str | None = None
    code_prefix: str | None = None
    code_digits: int | None = 2
    checked_by_mode: str | None = "optional"
    default_frequency: str | None = "daily"
    copy_templates_from: int | None = None      # 从现有族复制模板（§8 要求 2）


class TemplateIn(BaseModel):
    item_name: str
    item_name_en: str | None = None
    unit: str | None = None
    min_safe: float | None = None
    max_safe: float | None = None
    input_type: str = "number"
    options: str | None = None
    frequency: str | None = None
    is_cumulative: int = 0
    out_of_range_action: str | None = None
    out_of_range_action_en: str | None = None


class BatchIn(BaseModel):
    family_id: int
    count: int = 1
    name_zh: str | None = None
    name_en: str | None = None
    location: str | None = None
    apply_templates: int = 1
    codes: list[str] | None = None              # 也可自带编号清单（① 编号规则可配的另一种用法）


class RangeIn(BaseModel):
    min_safe: float | None = None
    max_safe: float | None = None
    item_ids: list[int] | None = None
    family_id: int | None = None                # 按族批量：该族所有机器的同名项一起改
    item_name: str | None = None


class ChemicalIn(BaseModel):
    code: str
    name: str | None = None
    name_en: str | None = None
    is_active: int | None = None


def _check_family(body: dict, conn, pk: int | None = None):
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(422, "族名 name 不能为空")
    if body.get("checked_by_mode") is not None and body["checked_by_mode"] not in MODES:
        raise HTTPException(422, f"checked_by_mode 只能是 {MODES}，收到 {body['checked_by_mode']!r}")
    if body.get("default_frequency") is not None and body["default_frequency"] not in FREQS:
        raise HTTPException(422, f"default_frequency 只能是 {FREQS}，收到 {body['default_frequency']!r}")
    digits = int(body.get("code_digits") or 2)
    if not 1 <= digits <= 6:
        raise HTTPException(422, "code_digits（编号位数）要在 1–6 之间")
    key = (body.get("family_key") or "").strip().lower() or None
    if key and conn.execute("SELECT 1 FROM families WHERE family_key=? AND id<>?", (key, pk or -1)).fetchone():
        raise HTTPException(409, f"family_key {key} 已存在")
    return name, key


@router.get("/api/families")
def list_families(all: int = 0):
    conn = db.connect()
    try:
        sql = ["SELECT f.*, "
               "(SELECT COUNT(*) FROM item_templates t WHERE t.family_id=f.id AND t.is_active=1) AS n_templates, "
               "(SELECT COUNT(DISTINCT e.id) FROM equipment_family x JOIN equipment e ON e.id=x.equipment_id "
               "  WHERE x.family_id=f.id AND e.is_active=1) AS n_equipment "
               "FROM families f"]
        if not all:
            sql.append("WHERE f.is_active=1")
        sql.append("ORDER BY f.sort_order, f.id")
        return [dict(r) for r in conn.execute(" ".join(sql)).fetchall()]
    finally:
        conn.close()


@router.post("/api/families")
def add_family(body: FamilyIn, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        name, key = _check_family(body.model_dump(), conn)
        cur = conn.execute(
            "INSERT INTO families (family_key, name, name_en, code_prefix, code_digits,"
            " checked_by_mode, default_frequency, sort_order) VALUES (?,?,?,?,?,?,?,?)",
            (key or ("custom_%d" % (conn.execute("SELECT COUNT(*) FROM families").fetchone()[0] + 1)),
             name, body.name_en, (body.code_prefix or "").strip().upper() or None,
             int(body.code_digits or 2), body.checked_by_mode or "optional",
             body.default_frequency or "daily",
             conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM families").fetchone()[0]))
        fid = cur.lastrowid
        copied = 0
        if body.copy_templates_from:
            src = conn.execute("SELECT * FROM item_templates WHERE family_id=? AND is_active=1",
                               (body.copy_templates_from,)).fetchall()
            if not src:
                raise HTTPException(404, "要复制的源族没有可用模板项")
            for j, t in enumerate(src):
                conn.execute(
                    "INSERT INTO item_templates (family_id, item_name, item_name_en, unit, min_safe, max_safe,"
                    " input_type, options, is_cumulative, frequency, out_of_range_action,"
                    " out_of_range_action_en, sort_order) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (fid, t["item_name"], t["item_name_en"], t["unit"], t["min_safe"], t["max_safe"],
                     t["input_type"], t["options"], t["is_cumulative"], t["frequency"],
                     t["out_of_range_action"], t["out_of_range_action_en"], j))
                copied += 1
        conn.commit()
        return {"id": fid, "templates_copied": copied}
    finally:
        conn.close()


@router.patch("/api/families/{fid}")
def patch_family(fid: int, body: dict, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        cur = conn.execute("SELECT * FROM families WHERE id=?", (fid,)).fetchone()
        if not cur:
            raise HTTPException(404, "族不存在")
        name, key = _check_family({**dict(cur), **body}, conn, pk=fid)
        allowed = ("name", "name_en", "code_prefix", "code_digits", "checked_by_mode",
                   "default_frequency", "is_active")
        sets, args = [], []
        for k in allowed:
            if k in body:
                v = body[k]
                if k == "code_prefix":
                    v = (str(v or "")).strip().upper() or None
                if k == "is_active":
                    v = 0 if int(v or 0) == 0 else 1
                sets.append(k + "=?")
                args.append(v)
        if key and key != cur["family_key"]:
            sets.append("family_key=?")
            args.append(key)
        if not sets:
            raise HTTPException(422, "没有可更新的字段")
        args.append(fid)
        conn.execute("UPDATE families SET " + ", ".join(sets) + " WHERE id=?", args)
        # 族的频次默认值改动要落到没单独设过频次的项上，否则"改了族、网格没变"会让人以为没生效
        n = 0
        if "default_frequency" in body:
            n = conn.execute("UPDATE check_items SET frequency=? WHERE frequency IS NULL "
                             "AND equipment_id IN (SELECT equipment_id FROM equipment_family WHERE family_id=?)",
                             (body["default_frequency"], fid)).rowcount
        conn.commit()
        return {"updated": True, "items_frequency_backfilled": n}
    finally:
        conn.close()


@router.delete("/api/families/{fid}")
def disable_family(fid: int, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        n = conn.execute("UPDATE families SET is_active=0 WHERE id=?", (fid,)).rowcount
        if not n:
            raise HTTPException(404, "族不存在")
        conn.commit()
        return {"disabled": fid}
    finally:
        conn.close()


@router.get("/api/families/{fid}/templates")
def list_templates(fid: int, all: int = 0):
    conn = db.connect()
    try:
        sql = "SELECT * FROM item_templates WHERE family_id=?" + ("" if all else " AND is_active=1") + \
              " ORDER BY sort_order, id"
        return [dict(r) for r in conn.execute(sql, (fid,)).fetchall()]
    finally:
        conn.close()


@router.post("/api/families/{fid}/templates")
def add_template(fid: int, body: TemplateIn, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM families WHERE id=?", (fid,)).fetchone():
            raise HTTPException(404, "族不存在")
        d = body.model_dump()
        _check_template(d, conn)
        conn.execute(
            "INSERT INTO item_templates (family_id, item_name, item_name_en, unit, min_safe, max_safe,"
            " input_type, options, is_cumulative, frequency, out_of_range_action, out_of_range_action_en,"
            " sort_order) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (fid, d["item_name"].strip(), d["item_name_en"], d["unit"], d["min_safe"], d["max_safe"],
             d["input_type"], d["options"], 1 if d["is_cumulative"] else 0, d["frequency"],
             d["out_of_range_action"], d["out_of_range_action_en"],
             conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM item_templates WHERE family_id=?",
                          (fid,)).fetchone()[0]))
        conn.commit()
        return {"id": conn.execute("SELECT last_insert_rowid()").fetchone()[0]}
    finally:
        conn.close()


def _check_template(d: dict, conn, fid=None, pk=None):
    name = (d.get("item_name") or "").strip()
    if not name:
        raise HTTPException(422, "模板项名 item_name 不能为空")
    if d.get("input_type") not in ("number", "select"):
        raise HTTPException(422, "input_type 只能是 number 或 select")
    lo, hi = d.get("min_safe"), d.get("max_safe")
    if lo is not None and hi is not None and float(lo) >= float(hi):
        raise HTTPException(422, f"下限必须小于上限（收到 {lo} / {hi}）")
    if d.get("frequency") is not None and d["frequency"] not in FREQS:
        raise HTTPException(422, f"frequency 只能是 {FREQS}")
    if fid is not None and conn.execute(
            "SELECT 1 FROM item_templates WHERE family_id=? AND item_name=? AND is_active=1 AND id<>?",
            (fid, name, pk or -1)).fetchone():
        raise HTTPException(409, f"该族已有同名模板项 {name}")


@router.patch("/api/templates/{tid}")
def patch_template(tid: int, body: dict, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        cur = conn.execute("SELECT * FROM item_templates WHERE id=?", (tid,)).fetchone()
        if not cur:
            raise HTTPException(404, "模板项不存在")
        merged = {**dict(cur), **body}
        _check_template(merged, conn, fid=cur["family_id"], pk=tid)
        sets, args = [], []
        for k in ("item_name", "item_name_en", "unit", "min_safe", "max_safe", "input_type",
                  "options", "frequency", "is_cumulative", "out_of_range_action",
                  "out_of_range_action_en", "is_active", "sort_order"):
            if k in body:
                sets.append(k + "=?")
                args.append(1 if (k == "is_cumulative" and body[k]) else body[k])
        if not sets:
            raise HTTPException(422, "没有可更新的字段")
        args.append(tid)
        conn.execute("UPDATE item_templates SET " + ", ".join(sets) + " WHERE id=?", args)
        conn.commit()
        return {"updated": tid}
    finally:
        conn.close()


@router.post("/api/equipment/batch")
def batch_equipment(body: BatchIn, x_role: str | None = Header(None)):
    """② ③ 台数可配：给族批量生成机器（编号 = prefix + 序号 + 位数），可顺手套模板。"""
    _mgr(x_role)
    conn = db.connect()
    try:
        fam = conn.execute("SELECT * FROM families WHERE id=?", (body.family_id,)).fetchone()
        if not fam:
            raise HTTPException(404, "族不存在")
        if int(body.count or 1) < 1 or int(body.count) > 200:
            raise HTTPException(422, "台数要在 1–200 之间")
        if body.codes:
            codes = [str(c).strip().upper() for c in body.codes if str(c).strip()]
            for c in codes:
                if conn.execute("SELECT 1 FROM equipment WHERE code=?", (c,)).fetchone():
                    raise HTTPException(409, f"编号 {c} 已存在")
        else:
            codes = families.next_code(conn, fam["code_prefix"], fam["code_digits"], int(body.count))
        made = []
        with conn:
            for code in codes:
                cur = conn.execute(
                    "INSERT INTO equipment (name, code, category, location, is_active, family_id) "
                    "VALUES (?,?,?,?,1,?)",
                    (body.name_zh or fam["name"], code, fam["family_key"], body.location, fam["id"]))
                conn.execute("INSERT OR IGNORE INTO equipment_family (equipment_id, family_id, is_primary) "
                             "VALUES (?,?,1)", (cur.lastrowid, fam["id"]))
                made.append({"id": cur.lastrowid, "code": code})
        applied = 0
        if int(body.apply_templates or 0):
            for m in made:
                applied += apply_templates_to(m["id"], fam["id"], conn)["items_created"]
        conn.commit()
        return {"created": made, "templates_applied_items": applied,
                "note": None if fam["code_prefix"] else "该族没设编号前缀，已用族名拼音位；请在管理页改成贵厂编号规则"}
    finally:
        conn.close()


@router.post("/api/equipment/{eq_id}/apply-templates")
def apply_templates_endpoint(eq_id: int, family_id: int | None = None,
                             x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        return apply_templates_to(eq_id, family_id, conn, overwrite=0)
    finally:
        conn.close()


def apply_templates_to(eq_id: int, family_id, conn, overwrite: int = 0) -> dict:
    """把族模板复制成该机器的检查项。

    同名项默认**跳过**而不是覆盖：厂务手工调过的范围比模板重要，
    套模板把红线打回默认值会静默改变越界判定结果（这是钱线级错误）。
    """
    eq = conn.execute("SELECT * FROM equipment WHERE id=?", (eq_id,)).fetchone()
    if not eq:
        raise HTTPException(404, "设备不存在")
    fid = family_id or eq["family_id"]
    if not fid:
        rows = conn.execute("SELECT family_id FROM equipment_family WHERE equipment_id=? "
                            "ORDER BY is_primary DESC LIMIT 1", (eq_id,)).fetchone()
        fid = rows["family_id"] if rows else None
    if not fid:
        raise HTTPException(422, "该机器没有可用的族，先在管理页挂一个族")
    fam = conn.execute("SELECT * FROM families WHERE id=?", (fid,)).fetchone()
    created = skipped = 0
    with conn:
        for t in conn.execute("SELECT * FROM item_templates WHERE family_id=? AND is_active=1 "
                              "ORDER BY sort_order, id", (fid,)):
            exists = conn.execute("SELECT id FROM check_items WHERE equipment_id=? AND item_name=?",
                                  (eq_id, t["item_name"])).fetchone()
            if exists:
                if int(overwrite or 0):
                    conn.execute("UPDATE check_items SET unit=?, min_safe=?, max_safe=?, input_type=?,"
                                 " options=?, frequency=?, is_cumulative=? WHERE id=?",
                                 (t["unit"], t["min_safe"], t["max_safe"], t["input_type"], t["options"],
                                  t["frequency"] or fam["default_frequency"], t["is_cumulative"], exists["id"]))
                skipped += 1
                continue
            conn.execute(
                "INSERT INTO check_items (equipment_id, item_name, item_name_en, unit, min_safe, max_safe,"
                " input_type, options, out_of_range_action, out_of_range_action_en, is_cumulative,"
                " frequency, template_id, sort_order, is_active) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
                (eq_id, t["item_name"], t["item_name_en"], t["unit"], t["min_safe"], t["max_safe"],
                 t["input_type"], t["options"], t["out_of_range_action"], t["out_of_range_action_en"],
                 t["is_cumulative"], t["frequency"] or fam["default_frequency"], t["id"], t["sort_order"]))
            created += 1
    return {"equipment_id": eq_id, "family_id": fid, "items_created": created, "items_skipped": skipped}


@router.post("/api/check-items/batch-range")
def batch_range(body: RangeIn, x_role: str | None = Header(None)):
    """批量改范围：同族所有机器的同名项一起改（验收 j 的"批量改一处范围"）。"""
    _mgr(x_role)
    conn = db.connect()
    try:
        if body.min_safe is None and body.max_safe is None:
            raise HTTPException(422, "min_safe / max_safe 至少给一个")
        if body.min_safe is not None and body.max_safe is not None and float(body.min_safe) >= float(body.max_safe):
            raise HTTPException(422, "下限必须小于上限")
        if body.item_ids:
            ph = ",".join("?" * len(body.item_ids))
            rows = conn.execute(f"SELECT id, equipment_id, item_name, min_safe, max_safe FROM check_items "
                                f"WHERE id IN ({ph})", tuple(body.item_ids)).fetchall()
        elif body.family_id is not None and body.item_name:
            rows = conn.execute(
                "SELECT c.id, c.equipment_id, c.item_name, c.min_safe, c.max_safe FROM check_items c "
                "WHERE c.item_name=? AND c.equipment_id IN "
                "(SELECT equipment_id FROM equipment_family WHERE family_id=?)",
                (body.item_name, body.family_id)).fetchall()
        else:
            raise HTTPException(422, "要么给 item_ids，要么给 family_id + item_name")
        if not rows:
            raise HTTPException(404, "没有匹配到检查项")
        before = [dict(r) for r in rows]
        changed = recalc = 0
        with conn:
            for r in rows:
                lo = float(body.min_safe) if body.min_safe is not None else r["min_safe"]
                hi = float(body.max_safe) if body.max_safe is not None else r["max_safe"]
                if lo is not None and hi is not None and float(lo) >= float(hi):
                    raise HTTPException(422, f"第 {r['id']} 项改完会出现下限≥上限，整批已回滚")
                conn.execute("UPDATE check_items SET min_safe=?, max_safe=? WHERE id=?", (lo, hi, r["id"]))
                changed += 1
                # 判定必须跟着范围重算（用现成的 logic.recalc_out_of_range），
                # 否则历史点会在图上“静默变红/变绿”，而读数本身没变 —— 比错判更难查。
                recalc += logic.recalc_out_of_range(conn, r["id"])
        conn.commit()
        return {"changed": changed, "recalculated_rows": recalc,
                "before": [{"id": b["id"], "min": b["min_safe"], "max": b["max_safe"]} for b in before[:12]],
                "after": [{"id": b["id"],
                           "min": float(body.min_safe) if body.min_safe is not None else b["min_safe"],
                           "max": float(body.max_safe) if body.max_safe is not None else b["max_safe"]}
                          for b in before[:12]]}
    finally:
        conn.close()


@router.get("/api/chemicals")
def list_chemicals(all: int = 0):
    conn = db.connect()
    try:
        sql = "SELECT * FROM chemicals" + ("" if all else " WHERE is_active=1") + " ORDER BY sort_order, id"
        return [dict(r) for r in conn.execute(sql).fetchall()]
    finally:
        conn.close()


@router.post("/api/chemicals")
def add_chemical(body: ChemicalIn, x_role: str | None = Header(None)):
    _mgr(x_role)
    code = (body.code or "").strip()
    if not code:
        raise HTTPException(422, "药剂代号 code 不能为空")
    conn = db.connect()
    try:
        if conn.execute("SELECT 1 FROM chemicals WHERE code=?", (code,)).fetchone():
            raise HTTPException(409, f"药剂代号 {code} 已存在")
        cur = conn.execute("INSERT INTO chemicals (code, name, name_en, sort_order) VALUES (?,?,?,?)",
                           (code, body.name, body.name_en,
                            conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM chemicals").fetchone()[0]))
        conn.commit()
        return {"id": cur.lastrowid}
    finally:
        conn.close()


@router.patch("/api/chemicals/{cid}")
def patch_chemical(cid: int, body: dict, x_role: str | None = Header(None)):
    _mgr(x_role)
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM chemicals WHERE id=?", (cid,)).fetchone():
            raise HTTPException(404, "药剂不存在")
        sets, args = [], []
        for k in ("code", "name", "name_en", "sort_order"):
            if k in body:
                sets.append(k + "=?")
                args.append(str(body[k]).strip() if k == "code" else body[k])
        if "is_active" in body:
            sets.append("is_active=?")
            args.append(0 if int(body["is_active"] or 0) == 0 else 1)
        if not sets:
            raise HTTPException(422, "没有可更新的字段")
        args.append(cid)
        conn.execute("UPDATE chemicals SET " + ", ".join(sets) + " WHERE id=?", args)
        conn.commit()
        return {"updated": cid}
    finally:
        conn.close()


def _norm_who(x):
    return " ".join(str(x or "").split()).casefold()


def set_signoff(conn, eq_id: int, edate: str, recorded_by=None, checked_by=None, stage="submit"):
    """签核写入，**填报与复核是两次动作**（内部工单 R2）。

    · `stage="submit"`（录入页提交）：只写 `recorded_by`。带了 `checked_by` 一律 422 ——
      现场出现过"填表的人自己把复核也勾了"，那样这一行就再没有第二双眼睛看过。
    · `stage="review"`（复核端点）：只写 `checked_by`，并且**拒绝与填报人同名**
      （忽略大小写与多余空格），否则等于没复核。
    · 族 `checked_by_mode=off` 时复核直接忽略（不报错，前端一套代码走三种模式）。
    · **历史行不回填、不改**：旧数据里两栏同值的就留着，只在导出里标当时的规则。
    """
    fam = conn.execute("""SELECT f.checked_by_mode FROM equipment e
                          LEFT JOIN (SELECT equipment_id, MIN(family_id) fid FROM equipment_family
                                     WHERE is_primary=1 GROUP BY equipment_id) m ON m.equipment_id=e.id
                          LEFT JOIN families f ON f.id=COALESCE(m.fid, e.family_id)
                          WHERE e.id=?""", (eq_id,)).fetchone()
    mode = (fam["checked_by_mode"] if fam else "optional") or "optional"
    who = (checked_by or "").strip()
    if stage == "submit":
        if who:
            raise HTTPException(422, "填报提交不接受复核人（checked_by）；请填报后由复核人单独签核 "
                                     "/ entry submit does not accept checked_by")
        if mode == "off":
            rec = (recorded_by or "").strip() or None
            conn.execute("""INSERT INTO entry_signoffs (equipment_id, entry_date, recorded_by)
                            VALUES (?,?,?)
                            ON CONFLICT(equipment_id, entry_date) DO UPDATE SET
                              recorded_by=COALESCE(excluded.recorded_by, entry_signoffs.recorded_by)""",
                         (eq_id, edate, rec))
            return False, mode
        conn.execute("""INSERT INTO entry_signoffs (equipment_id, entry_date, recorded_by)
                        VALUES (?,?,?)
                        ON CONFLICT(equipment_id, entry_date) DO UPDATE SET
                          recorded_by=COALESCE(excluded.recorded_by, entry_signoffs.recorded_by)""",
                     (eq_id, edate, (recorded_by or "").strip() or None))
        return True, mode
    # ---- stage == "review"
    if mode == "off":
        return False, mode
    if not who:
        raise HTTPException(422, "复核必须签名（复核人不能为空）/ reviewer name is required")
    prev = conn.execute("SELECT recorded_by FROM entry_signoffs WHERE equipment_id=? AND entry_date=?",
                        (eq_id, edate)).fetchone()
    rec = (prev["recorded_by"] if prev and prev["recorded_by"] else None)
    if not rec:
        # 填报人也可能只存在于读数行（旧数据、或签核行没写上的情况）。
        # 只看 entry_signoffs 会漏判同人 ⇒ 复核人等于填报人却过了闸（12-07 实测撞到）。
        r2 = conn.execute("SELECT recorded_by FROM readings WHERE equipment_id=? AND reading_date=?"
                          " AND recorded_by IS NOT NULL AND recorded_by<>'' ORDER BY created_at DESC LIMIT 1",
                          (eq_id, edate)).fetchone()
        rec = (r2["recorded_by"] if r2 else None)
    rec = rec or (recorded_by or "")
    if _norm_who(rec) == _norm_who(who):
        raise HTTPException(422, "复核人不能与填报人同名（当前填报人：%s）/ reviewer must differ from recorder"
                           % (rec or "未填"))
    conn.execute("""INSERT INTO entry_signoffs (equipment_id, entry_date, recorded_by, checked_by, checked_at)
                    VALUES (?,?,?,?,strftime('%Y-%m-%dT%H:%M:%SZ','now'))
                    ON CONFLICT(equipment_id, entry_date) DO UPDATE SET
                      recorded_by=COALESCE(entry_signoffs.recorded_by, excluded.recorded_by),
                      checked_by=COALESCE(NULLIF(excluded.checked_by,''), entry_signoffs.checked_by),
                      checked_at=strftime('%Y-%m-%dT%H:%M:%SZ','now')""",
                 (eq_id, edate, (rec or "").strip() or None, who))
    return True, mode


@router.post("/api/signoff")
@router.post("/api/flex/signoff")
def save_signoff(body: dict, x_role: str | None = Header(None)):
    """复核签核（R2）：**必须是管理者角色**，且只写 `checked_by`。

    填报那一栏由录入提交写，这里带了 `recorded_by` 也只用于同人比对，不覆盖已有值。
    """
    _mgr(x_role)
    eq_id, edate = int(body.get("equipment_id") or 0), str(body.get("reading_date") or "")
    if not eq_id or not edate:
        raise HTTPException(422, "equipment_id 与 reading_date 必填")
    conn = db.connect()
    try:
        wrote, mode = set_signoff(conn, eq_id, edate, body.get("recorded_by"),
                                  body.get("checked_by"), stage="review")
        conn.commit()
        return {"ok": True, "written": wrote, "checked_by_mode": mode}
    finally:
        conn.close()



@router.get("/api/entry-config")
def entry_config(eq: str | None = None, lang: str = "zh"):
    """录入页要的两件事：这台机器的复核人模式 + 每项的频次（网格视图自适应用）。

    为什么单独一个端点而不是塞进 /api/equipment：录入页在离线时也要能决定
    "复核人框显不显示"，字段越少越不容易因为一次大响应失败而卡住填报。
    """
    conn = db.connect()
    try:
        out = {"equipment": [], "chemicals": [r["code"] for r in
                                             conn.execute("SELECT code FROM chemicals WHERE is_active=1 "
                                                          "ORDER BY sort_order, id")]}
        # 约定：select 项的 options 写 @chemicals 就从药剂清单取（⑦ 药剂代号可增可停用），
        # 这样"哪些项是药剂下拉"是数据，不是代码里的机器或项名判断。
        out["chemical_options_marker"] = CHEMICAL_MARKER
        rows = db.equipment_with_family(conn)
        for r in rows:
            if eq and r["code"] != eq:
                continue
            items = conn.execute("SELECT id, item_name, frequency FROM check_items "
                                 "WHERE equipment_id=? AND is_active=1 ORDER BY sort_order, id",
                                 (r["id"],)).fetchall()
            out["equipment"].append({
                "id": r["id"], "code": r["code"], "name": r["name"],
                "checked_by_mode": r["checked_by_mode"],
                "family": r["family_name"], "family_key": r["family_key"],
                "frequencies": sorted({(i["frequency"] or r["default_frequency"]) for i in items}),
                "n_items": len(items),
                "signoff": (dict(conn.execute("SELECT recorded_by, checked_by, checked_at FROM entry_signoffs "
                                              "WHERE equipment_id=? AND entry_date=?",
                                              (r["id"], _today_iso())).fetchone() or {}))})
        return out
    finally:
        conn.close()
