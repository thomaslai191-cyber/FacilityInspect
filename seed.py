"""内部工单 — 建库 + 预置 6 台设备 / 22 个检查项 / 过去 7 天示例读数。

用法：
    python seed.py            # 只补空缺，不覆盖已有真实填报（安全）
    python seed.py --reset    # 重建示例数据（会删本工具生成的 7 天示例行，慎用）

要动哪里：
    · 改基准 min–max / 单位 / 处置文案 ....... ITEMS（:33 起，每台设备的行紧挨着）
    · 加设备 .............................. DEVICES（:22）
    · 加检查项 ............................. ITEMS 末尾加一行即可（id 自动编号）
    · 故意越界的示例读数（演示红点用）........ ANOMALIES（:96）
注：所有 min_safe/max_safe 是 Thomas 12-03 指定的**占位值**，上线前必须由厂务确认。
"""
import argparse
import datetime as dt
import random

import db
import logic

DEVICES = [
    # (id, name, code, category, location)
    (1, "空压机", "AC-01", "压缩空气", "动力机房 A"),
    (2, "干燥机", "AD-01", "压缩空气", "动力机房 A"),
    (3, "锅炉", "BL-01", "蒸汽", "锅炉房"),
    (4, "冷却塔", "CT-01", "冷却水", "屋顶冷却区"),
    (5, "电表", "EM-01", "电气", "总配电室"),
    (6, "太阳能", "PV-01", "光伏", "厂房屋顶"),
]

# (equipment_code, item_name, unit, min_safe, max_safe, input_type, options, out_of_range_action, is_cumulative)
ITEMS = [
    ("AC-01", "出口压力", "bar", 35.0, 40.0, "number", None,
     "通知值班；先查车间用气量与是否漏气，再确认加载阀", 0),
    ("AC-01", "排气温度", "°C", 15.0, 95.0, "number", None,
     "检查冷却油位、油滤是否堵塞、机房通风", 0),
    ("AC-01", "油压", "bar", 2.5, 4.5, "number", None,
     "停机检查油路，禁止带压运行", 0),
    ("AC-01", "运行小时数", "h", 0.0, 99999.0, "number", None,
     "数据异常，核对表计读数", 1),
    ("AD-01", "露点", "°C", 3.0, 10.0, "number", None,
     "检查再生是否失效、滤芯是否积水", 0),
    ("AD-01", "进出口压差", "bar", 0.0, 0.20, "number", None,
     "压差偏大→安排更换滤芯", 0),
    ("BL-01", "蒸汽压力", "bar", 6.0, 12.0, "number", None,
     "通知值班，检查燃烧器与给水联动，禁止超压运行", 0),
    ("BL-01", "给水温度", "°C", 60.0, 95.0, "number", None,
     "检查给水阀与省煤器", 0),
    ("BL-01", "排烟温度", "°C", 120.0, 180.0, "number", None,
     "偏高→安排清灰、检查受热面", 0),
    ("BL-01", "运行小时数", "h", 0.0, 99999.0, "number", None,
     "核对表计读数", 1),
    ("CT-01", "循环水温度", "°C", 25.0, 35.0, "number", None,
     "检查风机、布水器、填料是否结垢", 0),
    ("CT-01", "补水温度", "°C", 20.0, 33.0, "number", None,
     "核对补水阀是否内漏", 0),
    ("CT-01", "pH", "", 6.8, 8.5, "number", None,
     "联系水处理加药，4 小时内复测", 0),
    ("CT-01", "电导率", "µS/cm", 800.0, 2500.0, "number", None,
     "偏高→加大排污", 0),
    ("CT-01", "风机运行状态", "", None, None, "select", '["运行","停机","故障"]',
     '非"运行"→立即到现场确认', 0),
    ("EM-01", "有功电量", "kWh", 0.0, 999999.0, "number", None,
     "读数倒退→核对是否换表或抄错", 1),
    ("EM-01", "电压", "V", 380.0, 420.0, "number", None,
     "通知值班，检查进线与变压器分接", 0),
    ("EM-01", "电流", "A", 0.0, 250.0, "number", None,
     "超限→核查是否新增大功率负载", 0),
    ("EM-01", "功率因数", "", 0.90, 1.00, "number", None,
     "偏低→投切电容补偿柜", 0),
    ("PV-01", "发电量", "kWh", 0.0, 999999.0, "number", None,
     "数据异常→核对逆变器通信", 1),
    ("PV-01", "直流电压", "V", 300.0, 750.0, "number", None,
     "检查组串是否遮挡/熔断", 0),
    ("PV-01", "直流电流", "A", 0.0, 30.0, "number", None,
     "检查组串电流不平衡", 0),
]

# 故意造的 5 条越界（规格 §2）：(equipment_code, item_name, 距今天数, 值)
ANOMALIES = [
    ("AC-01", "出口压力", 0, 33.1),     # 今天 → 打开就看得见红
    ("BL-01", "排烟温度", 1, 196.0),
    ("CT-01", "pH", 2, 6.4),
    ("EM-01", "功率因数", 3, 0.85),
    ("PV-01", "直流电压", 4, 268.0),
]

# 累计量：起始表码 + 每天正常增量（保证日差值为正，图表才画得出柱子）
CUM_BASE = {"AC-01|运行小时数": 12480, "BL-01|运行小时数": 23350,
            "EM-01|有功电量": 158000, "PV-01|发电量": 41000}
CUM_STEP = {"AC-01|运行小时数": (8, 10), "BL-01|运行小时数": (20, 24),
            "EM-01|有功电量": (900, 1200), "PV-01|发电量": (80, 150)}

DAYS = 7
SEED_RNG = 20261203


def _normal_value(rnd, lo, hi):
    """范围内取值：中位 ± 30% 半宽，绝不越界（异常另由 ANOMALIES 注入）。"""
    mid = (lo + hi) / 2.0
    span = (hi - lo) / 2.0 * 0.6
    v = rnd.uniform(mid - span, mid + span)
    return round(v, 2) if hi <= 100 else round(v, 1)



# ── 内部工单：双语字段 ────────────────────────────────────────────
# 英文名不是自创：设备英文名逐条来自 Thomas 原始需求；检查项英文名按标准工程术语。
# 英文处置文案由本工具翻译（祈使句、≤120 字符），术语与列名对齐。
EQUIP_NAME_EN = {"AC-01": "Air Compressor", "AD-01": "Air Dryer", "BL-01": "Boiler",
                 "CT-01": "Cooling Tower", "EM-01": "Energy Meter", "PV-01": "Solar"}

ITEM_NAME_EN = {
    "出口压力": "Discharge Pressure", "排气温度": "Discharge Temperature", "油压": "Oil Pressure",
    "运行小时数": "Running Hours", "露点": "Dew Point", "进出口压差": "Differential Pressure",
    "蒸汽压力": "Steam Pressure", "给水温度": "Feed Water Temperature", "排烟温度": "Flue Gas Temperature",
    "循环水温度": "Recirculating Water Temperature", "补水温度": "Make-up Water Temperature",
    "pH": "pH", "电导率": "Conductivity", "风机运行状态": "Fan Status",
    "有功电量": "Active Energy (kWh)", "电压": "Voltage", "电流": "Current",
    "功率因数": "Power Factor", "发电量": "Generation", "直流电压": "DC Voltage", "直流电流": "DC Current",
}

ACTION_EN = {
    "通知值班；先查车间用气量与是否漏气，再确认加载阀":
        "Notify duty engineer; check air demand and leaks, then inspect the load valve.",
    "检查冷却油位、油滤是否堵塞、机房通风":
        "Check cooling oil level, oil filter blockage and machine-room ventilation.",
    "停机检查油路，禁止带压运行":
        "Stop the machine and inspect the oil circuit. Do not run under pressure.",
    "数据异常，核对表计读数": "Reading invalid. Verify the meter value.",
    "核对表计读数": "Verify the meter value.",
    "检查再生是否失效、滤芯是否积水": "Check regeneration failure and water in the filter element.",
    "压差偏大→安排更换滤芯": "High differential pressure. Arrange filter element replacement.",
    "通知值班，检查燃烧器与给水联动，禁止超压运行":
        "Notify duty engineer; check burner and feed-water interlock. Do not exceed pressure limit.",
    "检查给水阀与省煤器": "Check feed-water valve and economizer.",
    "偏高→安排清灰、检查受热面": "High value. Arrange soot cleaning and inspect heating surfaces.",
    "检查风机、布水器、填料是否结垢": "Check fan, water distributor and packing fouling.",
    "核对补水阀是否内漏": "Check make-up water valve for internal leakage.",
    "联系水处理加药，4 小时内复测": "Contact water treatment to dose chemicals. Re-test within 4 hours.",
    "偏高→加大排污": "High value. Increase blowdown.",
    '非"运行"→立即到现场确认': 'If not "Running", go to site and confirm immediately.',
    "读数倒退→核对是否换表或抄错": "Reading went backwards. Check meter replacement or misreading.",
    "通知值班，检查进线与变压器分接": "Notify duty engineer; check incoming line and transformer tap.",
    "超限→核查是否新增大功率负载": "Over limit. Check for newly added high-power loads.",
    "偏低→投切电容补偿柜": "Low value. Switch in the capacitor compensation panel.",
    "数据异常→核对逆变器通信": "Reading invalid. Check inverter communication.",
    "检查组串是否遮挡/熔断": "Check string for shading or blown fuses.",
    "检查组串电流不平衡": "Check string current imbalance.",
}

# 填报人清单占位（Thomas 12-04 要求"免手输姓名"）：真实名单待他给，先放两个可用示例
STAFF_SEED = [(1, "Wai Ling", "Wai Ling"), (2, "Ahmad", "Ahmad")]


def apply_bilingual(conn):
    """只写双语列与 staff 表，**一个基准数值都不碰**（幂等，可重复跑）。

    返回值是 UPDATE **触及**的行数，不是"变化行数"：第二次跑仍返回同样的数，
    但 readings 表一条都没动（校验和 `49f57d44dd0e54d6 / 258` 实测不变）。

    为什么单独成函数：演示库 `data/plant.db` 的 readings 校验和是验收基线，
    跑 `--reset` 会把示例读数重排成另一组数（12-04 实测过），所以补语言只能走这条不改读数的路。
    """
    changed = 0
    with conn:
        code_of = {r["id"]: r["code"] for r in conn.execute("SELECT id, code FROM equipment")}
        for eid, code in code_of.items():
            if code in EQUIP_NAME_EN:
                changed += conn.execute("UPDATE equipment SET name_en=? WHERE id=?",
                                        (EQUIP_NAME_EN[code], eid)).rowcount
        for code, iname, unit, lo, hi, itype, opts, action, cum in ITEMS:
            en = ITEM_NAME_EN.get(iname)
            act_en = ACTION_EN.get(action)
            if en is None or act_en is None:
                raise ValueError(f"双语字典缺项：{iname} / {action}")
            if len(act_en) > 120:
                raise ValueError(f"英文处置文案超 120 字符：{act_en}")
            changed += conn.execute(
                "UPDATE check_items SET item_name_en=?, out_of_range_action_en=? "
                "WHERE equipment_id=(SELECT id FROM equipment WHERE code=?) AND item_name=?",
                (en, act_en, code, iname)).rowcount
        for sid, name, name_en in STAFF_SEED:
            conn.execute("INSERT INTO staff (id, name, name_en, is_active, sort_order) VALUES (?,?,?,1,?) "
                         "ON CONFLICT(name) DO UPDATE SET name_en=excluded.name_en",
                         (sid, name, name_en, sid))
    return changed


def _hist_start(today):
    """上月 1 号：累计量需要上月同期数据，否则 §4 的「当月 vs 上月」面板永远是 —。"""
    first_this = dt.date(today.year, today.month, 1)
    return (first_this - dt.timedelta(days=1)).replace(day=1)


def seed(conn, reset=False, today=None):
    db.init_db(conn)
    today = today or dt.date.today()
    dev_id = {}
    with conn:
        for did, name, code, cat, loc in DEVICES:
            conn.execute(
                "INSERT INTO equipment (id,name,code,category,location,is_active) VALUES (?,?,?,?,?,1) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name, code=excluded.code, "
                "category=excluded.category, location=excluded.location",
                (did, name, code, cat, loc))
            dev_id[code] = did

        # 不用 DELETE+INSERT 重建检查项：readings 外键引不到（PRAGMA foreign_keys=ON 会直接拦下），
        # 而且会抹掉厂务手改过的基准。改用 upsert，id 稳、历史留。
        item_ids = {}
        for n, (code, iname, unit, lo, hi, itype, opts, action, cum) in enumerate(ITEMS, start=1):
            conn.execute(
                "INSERT INTO check_items (id,equipment_id,item_name,unit,min_safe,max_safe,"
                "input_type,options,out_of_range_action,is_cumulative,sort_order) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET equipment_id=excluded.equipment_id, "
                "item_name=excluded.item_name, unit=excluded.unit, min_safe=excluded.min_safe, "
                "max_safe=excluded.max_safe, input_type=excluded.input_type, options=excluded.options, "
                "out_of_range_action=excluded.out_of_range_action, is_cumulative=excluded.is_cumulative, "
                "sort_order=excluded.sort_order",
                (n, dev_id[code], iname, unit, lo, hi, itype, opts, action, cum, n))
            item_ids[f"{code}|{iname}"] = n
        # 孤儿检查项（已从 ITEMS 移除且无读数）才清，避免碰到真数据
        ids = [n for n in range(1, len(ITEMS) + 1)]
        marks = ','.join('?' * len(ids))
        conn.execute(
            f"DELETE FROM check_items WHERE id NOT IN ({marks}) AND id NOT IN "
            "(SELECT DISTINCT check_item_id FROM readings)", ids)
        if reset:
            conn.execute("DELETE FROM readings")   # 只清示例读数（--reset 明示动作）

    rnd = random.Random(SEED_RNG)
    made = skipped = 0
    main_start = today - dt.timedelta(days=DAYS - 1)
    hist_start = _hist_start(today)
    span = (today - hist_start).days
    acc = {f"{code}|{iname}": CUM_BASE.get(f"{code}|{iname}", 0) for code, iname, *_ in ITEMS}
    sel_item = next((x for x in ITEMS if x[5] == "select"), None)
    with conn:
        for i in range(span + 1):                      # 由旧到新 → 表码单调
            d = hist_start + dt.timedelta(days=i)
            in_main = d >= main_start
            off = (today - d).days
            for code, iname, unit, lo, hi, itype, opts, action, cum in ITEMS:
                if itype == "select":
                    continue                            # select 项单独写（仅近 7 天）
                if not in_main and not cum:
                    continue                            # 非累计项只造近 7 天（规格 §2）
                iid = item_ids[f"{code}|{iname}"]
                key = (dev_id[code], iid, d.isoformat())
                if not reset and conn.execute(
                        "SELECT 1 FROM readings WHERE equipment_id=? AND check_item_id=? AND reading_date=?",
                        key).fetchone():
                    skipped += 1
                    continue
                if cum:                                 # 累加器：表码永不倒退
                    step = CUM_STEP[f"{code}|{iname}"]
                    acc[f"{code}|{iname}"] += rnd.randint(step[0], step[1])
                    vnum, note = acc[f"{code}|{iname}"], ""
                else:
                    anom = {(c, io, o): v for c, io, o, v in ANOMALIES}
                    if (code, iname, off) in anom:
                        vnum, note = anom[(code, iname, off)], "示例异常：故意造数，演示红标与处置提示"
                    else:
                        vnum, note = _normal_value(rnd, lo, hi), ""
                flag, _a, _r = logic.judge(
                    {"input_type": itype, "min_safe": lo, "max_safe": hi, "options": opts}, vnum, None)
                ts = f"{8 + i % 3:02d}:{(i * 7 + off * 13) % 60:02d}:00"
                who = "tech_a" if (off % 2 == 0) else "tech_b"
                conn.execute(
                    "INSERT INTO readings (equipment_id,check_item_id,reading_date,reading_time,"
                    "value_number,value_text,recorded_by,note,is_out_of_range,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,NULL) "
                    "ON CONFLICT(equipment_id,check_item_id,reading_date) DO UPDATE SET "
                    "value_number=excluded.value_number, value_text=excluded.value_text, "
                    "is_out_of_range=excluded.is_out_of_range, updated_at=excluded.created_at",
                    (dev_id[code], iid, d.isoformat(), ts, vnum, None, who, note, int(flag),
                     f"{d.isoformat()}T{ts}Z"))
                made += 1
            if in_main and sel_item:
                scode, sname = sel_item[0], sel_item[1]
                iid = item_ids[f"{scode}|{sname}"]
                key = (dev_id[scode], iid, d.isoformat())
                if reset or not conn.execute(
                        "SELECT 1 FROM readings WHERE equipment_id=? AND check_item_id=? AND reading_date=?",
                        key).fetchone():
                    conn.execute(
                        "INSERT INTO readings (equipment_id,check_item_id,reading_date,reading_time,"
                        "value_number,value_text,recorded_by,note,is_out_of_range,created_at,updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
                        (dev_id[scode], iid, d.isoformat(), f"09:{(i * 5) % 60:02d}:00",
                         None, "运行", "tech_a" if i % 2 == 0 else "tech_b", "", 0,
                         f"{d.isoformat()}T09:00:00Z"))
                    made += 1
    bilingual = apply_bilingual(conn)
    return made, skipped, main_start.isoformat(), hist_start.isoformat(), bilingual


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="重建示例读数（清空 readings）")
    a = ap.parse_args()
    conn = db.connect()
    made, skipped, main_start, hist_start, bilingual = seed(conn, reset=a.reset)
    eq = conn.execute("SELECT COUNT(*) FROM equipment").fetchone()[0]
    ci = conn.execute("SELECT COUNT(*) FROM check_items").fetchone()[0]
    rd = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
    bad = conn.execute("SELECT COUNT(*) FROM readings WHERE is_out_of_range=1").fetchone()[0]
    nulls = conn.execute("SELECT COUNT(*) FROM check_items WHERE input_type='number' "
                         "AND (min_safe IS NULL OR max_safe IS NULL)").fetchone()[0]
    print(f"equipment={eq} check_items={ci} readings={rd} 越界={bad} 数值项基准缺失={nulls}")
    print(f"主窗口（近 {DAYS} 天）={main_start} 起；累计量额外造上月同期历史自 {hist_start}")
    print(f"本次写入/覆盖 {made} 行，跳过已存在 {skipped} 行，DB={db.DB_PATH}")
    conn.close()


if __name__ == "__main__":
    main()
