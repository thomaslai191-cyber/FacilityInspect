"""内部工单 — 族模板与预置包（「不同的公司会不同的机器」）。

设计要点（规格 §8）：
  · 族 / 检查项模板 / 编号规则 / 复核人开关 / 频次 / 药剂 全是**数据**，界面可改，代码里
    不许出现"按某个机器代号写死判断"这类硬编码。
  · empty 包 = 7 个族 + 通用模板，范围一律留空（NULL），让厂务自己填 —— 比给一堆
    假数字安全，因为假数字会被当成"已确认的基准"。
  · demo 包 = 现有 6 台演示设备（不动它，readings 基线还挂在上面）。
  · 自备包（presets/<厂名>.json）= 某一家厂的真实清单解析出的机器实例与范围。
    **不进公开仓**（含公司名与机器代号），见 scripts/make_public.py 白名单与 LEAK_CHECK。
"""
import json
import os
import re

FREQS = ("daily", "per_shift", "weekly", "monthly", "yearly")
CHECKED_BY_MODES = ("off", "optional", "required")

# ── 通用族（empty 包用）────────────────────────────────────────────────────
# (family_key, name, name_en, code_prefix, code_digits, checked_by_mode, default_frequency)
FAMILIES = [
    ("air_compressor", "空压机", "Air Compressor", "AC", 2, "optional", "daily"),
    ("air_dryer", "干燥机", "Air Dryer", "AD", 2, "optional", "daily"),
    ("boiler", "锅炉", "Boiler", "BL", 2, "optional", "daily"),
    ("chiller", "冷冻机", "Chiller", "CH", 2, "optional", "daily"),
    ("cooling_tower", "冷却塔", "Cooling Tower", "CT", 2, "optional", "daily"),
    ("generator", "发电机组", "Generator Set", "GN", 2, "required", "daily"),
    ("chemical_dosing", "加药记录", "Chemical Dosing", None, 2, "required", "monthly"),
]

# family_key -> [(item_name, item_name_en, unit, input_type, is_cumulative, action_zh, options)]
# options 用 '@chemicals' 这个约定值表示"从药剂清单取下拉"（⑦）：是数据不是项名判断。
GENERIC_TEMPLATES = {
    "air_compressor": [
        ("出口压力", "Discharge Pressure", "bar", "number", 0, "通知值班；先查用气量与是否漏气"),
        ("排气温度", "Discharge Temperature", "°C", "number", 0, "检查冷却油位、油滤、机房通风"),
        ("油压", "Oil Pressure", "bar", "number", 0, "停机检查油路，禁止带压运行"),
        ("运行小时数", "Running Hours", "h", "number", 1, "核对表计读数"),
        ("异音/振动", "Abnormal Noise or Vibration", None, "select", 0, "停机检查轴承与地脚",
         '["正常","异常"]'),
    ],
    "air_dryer": [
        ("露点", "Dew Point", "°C", "number", 0, "检查再生是否失效、滤芯是否积水"),
        ("进出口压差", "Differential Pressure", "bar", "number", 0, "压差偏大→安排更换滤芯"),
    ],
    "boiler": [
        ("蒸汽压力", "Steam Pressure", "bar", "number", 0, "检查安全阀与燃烧控制"),
        ("水位", "Water Level", "%", "number", 0, "立即停用并联系维保"),
        ("给水 pH", "Feed Water pH", None, "number", 0, "调整加药量"),
        ("排烟温度", "Flue Gas Temperature", "°C", "number", 0, "检查受热面结垢"),
    ],
    "chiller": [
        ("冷冻水出水温度", "CHW Supply Temperature", "°C", "number", 0, "检查负荷与冷媒"),
        ("冷凝压力", "Condensing Pressure", "bar", "number", 0, "检查冷却水量与风侧"),
        ("压缩机电流", "Compressor Current", "A", "number", 0, "核对负荷与电机"),
    ],
    "cooling_tower": [
        ("集水盘水位", "Basin Water Level", "%", "number", 0, "补水和浮球阀"),
        ("风扇运行", "Fan Operation", None, "select", 0, "检查皮带与轴承", '["运行","停机","故障"]'),
        ("补水流量", "Make-up Water Flow", "m3/h", "number", 1, "检查管路泄漏"),
    ],
    "generator": [
        ("启动电池电压", "Starting Battery Voltage", "V", "number", 0, "检查充电器与电瓶"),
        ("机油压力", "Lube Oil Pressure", "bar", "number", 0, "停机检查油位油路"),
        ("燃油量", "Fuel Level", "%", "number", 0, "补油并记录"),
        ("空载试机", "No-load Test Run", None, "select", 0, "查启动失败原因", '["成功","失败"]'),
    ],
    "chemical_dosing": [
        ("药剂代号", "Chemical Code", None, "select", 0, "核对加药清单", "@chemicals"),
        ("加药量", "Dosing Quantity", "kg", "number", 1, "核对泵行程与桶位"),
        ("加药系统", "Dosing System", None, "select", 0, "确认加药回路",
         '["锅炉回路","冷却回路","冷冻回路"]'),
    ],
}

# ── 预置包数据（公司专属内容一律放 presets/<name>.json，不进代码、不进公开仓）────────
# 找不到文件时退回这套**中性默认**（只有族和频次口径，没有别人公司的机器代号），
# 所以公开仓（只带 empty/demo）导入本模块不会炸。
DOC_MAP_DEFAULT = {
    "001": ("air_compressor", "daily", "AC", 2), "002": ("air_compressor", "daily", "AC", 2),
    "003": ("boiler", "daily", "BL", 2), "004": ("chiller", "daily", "CH", 2),
    "005": ("cooling_tower", "daily", "CT", 2), "006": ("boiler", "weekly", "BL", 2),
    "007": ("chemical_dosing", "monthly", None, 2), "008": ("generator", "daily", "GN", 2),
}
_MINE = os.path.dirname(os.path.abspath(__file__))


def load_preset(name: str, dir_path: str = None):
    """读 presets/<name>.json；不存在返回 None（调用方决定怎么兜）。"""
    p = os.path.join(dir_path or os.path.join(_MINE, "presets"), name + ".json")
    return json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else None


_RANGE_NUM = r"[-+]?\d+(?:[.,]\d+)?"
_DASH = r"\s*(?:[–—~至]|(?<=\d)\s-\s)\s*"
_UNIT_RE = re.compile(r"(m3/h|m³/h|°C|℃|kWh|kW|kPa|MPa|psi|bar|rpm|kg|mm|%|V|A|h)(?![A-Za-z])")
_MIN_WORDS = re.compile(r"(?i)[≥>]|>=|not less than|at least|no less than|不低于|最少|大于等于")
_MAX_WORDS = re.compile(r"(?i)[≤<]|<=|no more than|not more than|at most|maximum|不超过|不大于|最高|以内|最多")


def parse_range(text: str):
    """把清单里的范围写法解析成 (min, max, unit)。解析不出来就 (None, None, 单位)。

    为什么要保守：拿不准时返回 None 而不是猜一个数 —— 猜出来的基准会直接变成
    越界判定的红线（误报），而 None 只是"未设基准"，界面上会提示厂务补。

    两个踩过的坑（都有实现在内）：
      · 单位要先从字符串里剔掉再抽数字，否则 `10 – 15 m3/h` 会把 m3/h 里的 **3**
        当成边界，得出 min=3.0 这种坑人的红线。
      · 方向判定要包含 `>` `<` 与 "no more than"；只认 `≥/≤` 会把 `>2.5 bar`
        当单值→写成 min=max=2.5，把单边下限伪装成双边范围。
    """
    if not text:
        return None, None, None
    s = str(text).strip()
    unit = None
    m = _UNIT_RE.search(s)
    if m:
        unit = m.group(1).replace("℃", "°C").replace("m³/h", "m3/h")
        # 只剔第一个单出现的单位 token（前面不能是字母/数字/斜杠，避开 N/A）
        s = (s[:m.start()] + " " + s[m.end():]) if not re.search(r"(?i)\bn/a\b", str(text)) else s
    if re.search(r"(?i)\bn/?a\b", s):
        return None, None, None
    has_min, has_max = bool(_MIN_WORDS.search(s)), bool(_MAX_WORDS.search(s))
    # 先把 "220-240" 这种连字符区间抢下来：通用抽数会把减号读成负号，得 -240。
    mr = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:-|–|—|~|至)\s*(\d+(?:[.,]\d+)?)", s)
    if mr and not has_min and not has_max:
        a, b = float(mr.group(1).replace(",", ".")), float(mr.group(2).replace(",", "."))
        return min(a, b), max(a, b), unit
    nums = [float(x.replace(",", ".")) for x in re.findall(_RANGE_NUM, s)]
    nums = [v for v in nums if abs(v) <= 1e15]

    if len(nums) >= 2 and (re.search(_DASH, s) or (not has_min and not has_max)):
        return min(nums), max(nums), unit
    if has_min and not has_max:
        return (nums[0], None, unit) if nums else (None, None, unit)
    if has_max and not has_min:
        return (None, nums[0], unit) if nums else (None, None, unit)
    if has_min and has_max and len(nums) >= 2:
        return min(nums), max(nums), unit
    if len(nums) == 1:
        return nums[0], nums[0], unit
    return None, None, unit


def doc_family(doc_key: str, doc_map=None):
    """清单文件名（如 'DOC 003 (REV 00) - ...'）→ (family_key, frequency, prefix, digits)。"""
    m = re.search(r"(\d{3})", doc_key)
    dm = doc_map or DOC_MAP_DEFAULT
    return dm.get(m.group(1) if m else "", ["boiler", "daily", None, 2])


def load_doc_items(dir_path: str):
    """读自备包目录里的 co-items.json（清单解析结果）。返回 (items_by_doc, checks_by_doc)。"""
    p = os.path.join(dir_path, "co-items.json")
    d = json.load(open(p, encoding="utf-8"))
    return d.get("items", {}), d.get("checks", {})


def ensure_families(conn):
    """把 7 个通用族写库（幂等，只按 family_key 补，不覆盖用户改过的字段）。

    为什么 ON CONFLICT 只更新 id 不动其它列：用户可能已经把 checked_by_mode 改成
    required、把前缀改成自己厂的编号；重跑 seed 绝不能把这些设置打回默认值。
    """
    for i, (key, name, name_en, prefix, digits, cbm, freq) in enumerate(FAMILIES):
        conn.execute(
            """INSERT INTO families (family_key, name, name_en, code_prefix, code_digits,
                                     checked_by_mode, default_frequency, sort_order)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(family_key) DO NOTHING""",
            (key, name, name_en, prefix, digits, cbm, freq, i))
    conn.commit()   # 不提交的话调用方退出即回滚（实测踩过：打印显示 7 个族，重开库是 0）
    return {r["family_key"]: r["id"] for r in conn.execute("SELECT id, family_key FROM families")}


def ensure_generic_templates(conn, fids):
    """empty 包：给每个族建通用模板，**范围留 NULL**（等厂务填）。"""
    n = 0
    for key, items in GENERIC_TEMPLATES.items():
        fid = fids.get(key)
        if fid is None:
            continue
        for j, row in enumerate(items):
            zh, en, unit, itype, cum, action = row[:6]
            opts = row[6] if len(row) > 6 else None
            exists = conn.execute(
                "SELECT id FROM item_templates WHERE family_id=? AND item_name=? AND source_ref IS NULL",
                (fid, zh)).fetchone()
            if exists:
                continue
            conn.execute(
                """INSERT INTO item_templates (family_id, item_name, item_name_en, unit,
                        min_safe, max_safe, input_type, options, is_cumulative,
                        out_of_range_action, sort_order, source_ref)
                   VALUES (?,?,?,?,NULL,NULL,?,?,?,?,?,NULL)""",
                (fid, zh, en, unit, itype, opts, cum, action, j))
            n += 1
    conn.commit()
    return n


def seed_templates_from_docx(conn, fids, items_by_doc, doc_map=None):
    """自备包：把该厂真实范围灌进模板（source_ref 记出处，方便日后核对来源）。"""
    n = 0
    for doc_key, rows in items_by_doc.items():
        fam, freq, _pfx, _dg = doc_family(doc_key, doc_map)[:4]
        fid = fids.get(fam)
        if fid is None or not rows:
            continue
        mnum = re.search(r"(\d{3})", doc_key)
        ref = "custom:" + (mnum.group(1) if mnum else doc_key[:12])
        for j, row in enumerate(rows):
            if not isinstance(row, list) or len(row) < 2:
                continue
            name, rng = str(row[0]).strip(), str(row[1]).strip()
            if not name or name.lower() in ("date & time", "machine id"):
                continue
            if conn.execute("SELECT id FROM item_templates WHERE family_id=? AND item_name=? AND source_ref=?",
                            (fid, name, ref)).fetchone():
                continue
            lo, hi, unit = parse_range(rng)
            is_sel = bool(re.search(r"(?i)\bok\b|yes|no|on/off", rng)) and lo is None and hi is None
            itype = "select" if is_sel else "number"
            # select 项一定要带 options（第一个是正常态），否则录入页下拉是空的
            opts = '["OK","NOT OK"]' if is_sel else None
            conn.execute(
                """INSERT INTO item_templates (family_id, item_name, item_name_en, unit, min_safe, max_safe,
                        input_type, options, frequency, sort_order, source_ref)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (fid, name, name, unit, lo, hi, itype, opts, freq, j, ref))
            n += 1
    conn.commit()
    return n


def ensure_chemicals(conn, rows):
    n = 0
    for i, (code, zh, en) in enumerate(rows):
        if not conn.execute("SELECT id FROM chemicals WHERE code=?", (code,)).fetchone():
            conn.execute("INSERT INTO chemicals (code, name, name_en, sort_order) VALUES (?,?,?,?)",
                         (code, zh, en, i))
            n += 1
    conn.commit()
    return n


def next_code(conn, prefix, digits, count):
    """按 prefix + 序号 + 位数生成机器编号（① 编号规则可配，批量生成）。

    序号起点 = 该前缀在库里已有的最大序号 + 1，所以删除一台再补不会撞号；
    撞 UNIQUE 时直接抛，交给上层回滚 —— 静默改号会让人以为建了两台。
    """
    prefix = (prefix or "").strip().upper()
    digits = max(1, int(digits or 2))
    used = set()
    for r in conn.execute("SELECT code FROM equipment WHERE code GLOB ?", (prefix + "[0-9]" * digits,)):
        tail = str(r["code"])[len(prefix):]
        if tail.isdigit():
            used.add(int(tail))
    out, nxt = [], (max(used) + 1 if used else 1)
    while len(out) < count:
        if nxt >= 10 ** digits:                      # 位数不够就自动加一位，而不是撞号
            digits += 1
        code = "%s%0*d" % (prefix, digits, nxt)
        if code not in used:
            out.append(code)
            used.add(code)
        nxt += 1
    return out

# 表头/说明行的中性跳过词。自备包可以在 json 里写 "skip_words" 追加自己厂的抬头，
# 这样代码里不需要出现任何具体公司名（公开仓复查会抓到）。
SKIP_WORDS = [r"#{2,}", r"no\.", "date", "year", "month", "recorded", "checked by", "section",
              "total", "document", "###", "items to check", r"\(\) =", "legend", "page",
              "bfufm"]


def _skip_re(extra=None):
    words = SKIP_WORDS + [re.escape(w) for w in (extra or [])]
    return re.compile("(?i)^(?:" + "|".join(words) + ")")
_FREQ_WORDS = {"daily": "daily", "weekly": "weekly", "monthly": "monthly", "yearly": "yearly",
               "annual": "yearly", "per shift": "per_shift", "each shift": "per_shift"}


def extract_doc_items(rows, extra_words=None):
    """从原始表格行里抽检查项：[(item_name, range_text, frequency)]。

    为什么要这个函数：上游给的 co-items.json 对 003/006/007/008 只有 0–1 行，
    而原始表其实有 23/34/31/26 行 —— 直接照 co-items.json 建包，锅炉与发电机
    几乎没有任何检查项，厂务第一天就会看到空表并以为系统坏了。

    三种版式（实测）：
      · 003：单格一行就是项名，范围写在括号里，如 "Tank Water Level (>50%)"
      · 008：[序号, 项名, ...]，项名在第 2 格
      · 006：[序号, 项名, Interval, ...]，Interval 直接给频次（Weekly → weekly）
    """
    out, seen = [], set()
    skip = _skip_re(extra_words)
    for r in rows:
        if not isinstance(r, list):
            continue
        cells = [str(c).strip() for c in r if str(c).strip()]
        if not cells or skip.match(cells[0]):
            continue
        name = rng = interval = None
        if len(cells) == 1:
            name = cells[0]
            m = re.search(r"\(([^)]*)\)", name)
            if m:
                rng = m.group(1)
        elif re.fullmatch(r"\d{1,2}", cells[0]) and len(cells) >= 2:
            name = cells[1]
            if len(cells) >= 3:
                interval = cells[2].lower()
        if not name or len(name) < 3:
            continue
        # 表头/标签行不是检查项：以冒号结尾（"Electircal Boiler:"）、或就是 Time/Date/Signature 这类
        if name.rstrip().endswith(":") or re.match(r"(?i)^(time|date|day|month|year|no|item|remarks?|"
                                                   r"signature|checked by|recorded by|n/?a|total)\b", name):
            continue
        if rng is None:                      # 范围常写在项名括号里，多格行也要重取一次
            m = re.search(r"\(([^)]{1,40})\)", name)
            if m:
                rng = m.group(1)
        freq = None
        for k, v in _FREQ_WORDS.items():
            if k in (interval or ""):
                freq = v
                break
        key = name.lower()
        if key in seen:                      # 月表会把同一项重复 12 次
            continue
        seen.add(key)
        out.append((name, rng, freq))
    return out


def seed_templates_from_preset(conn, fids, items_by_doc, doc_map=None):
    """从预置包固化格式 (doc_num → [[name, range, freq], ...]) 建族模板。

    与 seed_templates_from_docx 的区别：这里读的是我们自己抽好并落盘的数据，
    不依赖原始 docx 目录，因此自备包可以单独发给客户而不带上游解析脚本。
    """
    n = 0
    dm = doc_map or DOC_MAP_DEFAULT
    for doc_num, rows in (items_by_doc or {}).items():
        fam, freq, _p, _d = (dm.get(doc_num) or dm.get(str(doc_num)) or ["boiler", "daily", None, 2])[:4]
        fid = fids.get(fam)
        if fid is None:
            continue
        ref = "custom:" + str(doc_num)
        for j, row in enumerate(rows):
            name = str(row[0]).strip()
            rng = row[1] if len(row) > 1 else None
            itfreq = (row[2] if len(row) > 2 and row[2] else freq)
            if not name:
                continue
            if conn.execute("SELECT id FROM item_templates WHERE family_id=? AND item_name=? AND source_ref=?",
                            (fid, name, ref)).fetchone():
                continue
            lo, hi, unit = parse_range(rng or name)
            is_sel = bool(re.search(r"(?i)\bok\b|yes|no|on/off|functioning", name + " " + (rng or ""))) and lo is None and hi is None
            itype = "select" if is_sel else "number"
            opts = '["OK","NOT OK"]' if is_sel else None
            conn.execute(
                """INSERT INTO item_templates (family_id, item_name, item_name_en, unit, min_safe, max_safe,
                        input_type, options, frequency, sort_order, source_ref)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (fid, name, name, unit, lo, hi, itype, opts, itfreq, j, ref))
            n += 1
    conn.commit()
    return n
