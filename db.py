"""内部工单 — SQLite 连接与 schema 定义。

要动哪里：
  · 改表结构 / 加字段 ................. SCHEMA（本文件 :14-:66）
  · 改基准 min–max / 处置文案 ......... seed.py 的 ITEMS（:41 起）
  · 加设备 .......................... seed.py 的 DEVICES（:24 起）
  · 加检查项 ......................... seed.py 的 ITEMS
  · 换真认证 .......................... app.py 的 require_manager()（:58 起）
  · 加列 / 软停用迁移 ................... migrate()（本文件末尾，幂等）
"""
import os
import sqlite3

import paths as _paths

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# 数据目录解析顺序见 paths.py（PLANT_DATA_DIR → exe 同级 data/ → %LOCALAPPDATA%）。
# PLANT_INSPECT_DB 是**整条路径**级覆盖，只给测试/隔离跑用（verify.sh 就靠它不碰演示库），
# 优先级高于 PLANT_DATA_DIR，因为它的语义更具体。
_OVERRIDE = os.environ.get("PLANT_INSPECT_DB")
if _OVERRIDE:
    DATA_DIR, DB_PATH = os.path.dirname(os.path.abspath(_OVERRIDE)), _OVERRIDE
    DATA_REASON = "环境变量 PLANT_INSPECT_DB（测试隔离，整条路径覆盖）"
else:
    DATA_DIR, DATA_REASON = _paths.resolve_data_dir()
    DB_PATH = _paths.db_path(DATA_DIR)

TABLES = ("equipment", "check_items", "readings", "staff", "entry_signoffs",
          "device_connect", "device_point", "auto_readings", "collect_config",
          "families", "item_templates", "chemicals", "equipment_family")

SCHEMA = """
CREATE TABLE IF NOT EXISTS equipment (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL,
  code TEXT UNIQUE NOT NULL, category TEXT, location TEXT,
  is_active INTEGER NOT NULL DEFAULT 1,
  name_en TEXT                      -- 内部工单：英文名（厂方 原始需求里的官方叫法）
);
CREATE TABLE IF NOT EXISTS check_items (
  id INTEGER PRIMARY KEY, equipment_id INTEGER NOT NULL REFERENCES equipment(id),
  item_name TEXT NOT NULL, unit TEXT,
  min_safe REAL, max_safe REAL,
  input_type TEXT NOT NULL CHECK (input_type IN ('number','select')),
  options TEXT,
  out_of_range_action TEXT,
  is_cumulative INTEGER NOT NULL DEFAULT 0,
  sort_order INTEGER NOT NULL DEFAULT 0,
  is_active INTEGER NOT NULL DEFAULT 1,
  item_name_en TEXT,                -- 内部工单
  out_of_range_action_en TEXT       -- 内部工单（英文处置文案，祈使句 ≤120 字符）
);
CREATE TABLE IF NOT EXISTS staff (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, name_en TEXT,
  pin TEXT,                         -- 预留：将来可选 PIN 代替手输姓名（本版不用）
  is_active INTEGER NOT NULL DEFAULT 1, sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS readings (
  id INTEGER PRIMARY KEY,
  equipment_id INTEGER NOT NULL REFERENCES equipment(id),
  check_item_id INTEGER NOT NULL REFERENCES check_items(id),
  reading_date TEXT NOT NULL,
  reading_time TEXT,
  value_number REAL, value_text TEXT,
  recorded_by TEXT, note TEXT,
  is_out_of_range INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_reading ON readings(equipment_id, check_item_id, reading_date);

-- 内部工单：通用化。机器清单与检查项模板都是**数据**，不是代码。
-- 「不同的公司会不同的机器」⇒ 族/编号规则/签核方式/频次/药剂全部界面可配（规格 §8）。
CREATE TABLE IF NOT EXISTS families (
  id INTEGER PRIMARY KEY,
  family_key TEXT UNIQUE NOT NULL,          -- 'air_compressor' 等；界面不展示，供复制模板用
  name TEXT NOT NULL, name_en TEXT,
  code_prefix TEXT,                          -- 编号前缀，如 EQP；留空表示"请自定编号"
  code_digits INTEGER NOT NULL DEFAULT 2,    -- 序号位数：01 / 001
  checked_by_mode TEXT NOT NULL DEFAULT 'optional'
      CHECK (checked_by_mode IN ('off','optional','required')),   -- ⑤ 复核人开关
  default_frequency TEXT NOT NULL DEFAULT 'daily'
      CHECK (default_frequency IN ('daily','per_shift','weekly','monthly','yearly')),  -- ⑥
  is_active INTEGER NOT NULL DEFAULT 1,
  sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS item_templates (
  id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id),
  item_name TEXT NOT NULL, item_name_en TEXT, unit TEXT,
  min_safe REAL, max_safe REAL,
  input_type TEXT NOT NULL DEFAULT 'number' CHECK (input_type IN ('number','select')),
  options TEXT, out_of_range_action TEXT, out_of_range_action_en TEXT,
  is_cumulative INTEGER NOT NULL DEFAULT 0,
  frequency TEXT CHECK (frequency IN ('daily','per_shift','weekly','monthly','yearly')),
  source_ref TEXT,                           -- 预置包出处，如 'custom:DOC-001'；空=自定
  sort_order INTEGER NOT NULL DEFAULT 0, is_active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS chemicals (
  id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL,
  name TEXT, name_en TEXT,
  is_active INTEGER NOT NULL DEFAULT 1, sort_order INTEGER NOT NULL DEFAULT 0
);

-- 内部工单：自动采集三表 + 清理配置。全部增量，readings 一字不动。
-- 只读铁律在库层就拦住：fc 只许 1/2/3/4，写功能码（5/6/15/16）插都插不进去。
CREATE TABLE IF NOT EXISTS device_connect (
  id INTEGER PRIMARY KEY,
  equipment_id INTEGER NOT NULL REFERENCES equipment(id),   -- R3：一台机允许多个站号，
                                                            -- 唯一性交给下面的 ux_dc_target
  conn_kind TEXT NOT NULL CHECK (conn_kind IN
      ('none','modbus_tcp','modbus_rtu_over_tcp','rtu_serial','esp32_push','daikin_local')),
  host TEXT, port INTEGER,
  serial_port TEXT,
  baudrate INTEGER NOT NULL DEFAULT 9600,
  parity TEXT NOT NULL DEFAULT 'E' CHECK (parity IN ('N','E','O')),
  stopbits INTEGER NOT NULL DEFAULT 1,
  unit_id INTEGER CHECK (unit_id BETWEEN 1 AND 247),
  rs485_bus_key TEXT,
  timeout_ms INTEGER NOT NULL DEFAULT 1500,
  poll_seconds INTEGER NOT NULL DEFAULT 300,
  controller_model TEXT,
  iface TEXT CHECK (iface IS NULL OR iface IN ('RS485','Ethernet','WiFi','none','')),
  pointlist_available TEXT CHECK (pointlist_available IS NULL OR pointlist_available IN ('yes','no','unknown')),
  notes TEXT,
  token_hash TEXT, token_salt TEXT, token_hint TEXT,
  token_created_at TEXT, token_revoked_at TEXT,
  rate_limit_per_minute INTEGER NOT NULL DEFAULT 60,
  enabled INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_dc_enabled ON device_connect(enabled, conn_kind);
CREATE INDEX IF NOT EXISTS ix_dc_bus     ON device_connect(rs485_bus_key, enabled);
-- 唯一性必须用表达式索引 + COALESCE：SQLite 里 NULL 彼此不相等，
-- 裸写 UNIQUE(equipment_id,conn_kind,host,port,unit_id) 时 conn_kind='none'
-- （host/port/unit_id 全 NULL）可以无限重复插，唯一性形同虚设（12-07 副本实测拦住）。
CREATE UNIQUE INDEX IF NOT EXISTS ux_dc_target ON device_connect(
  equipment_id, conn_kind, COALESCE(host,''), COALESCE(port,-1), COALESCE(unit_id,0));
CREATE TABLE IF NOT EXISTS device_point (
  id INTEGER PRIMARY KEY,
  device_id INTEGER NOT NULL REFERENCES device_connect(id),
  equipment_id INTEGER NOT NULL REFERENCES equipment(id),
  check_item_id INTEGER NOT NULL REFERENCES check_items(id),
  item_template_id INTEGER REFERENCES item_templates(id),
  name TEXT NOT NULL,
  fc INTEGER NOT NULL CHECK (fc IN (1,2,3,4)),
  register INTEGER NOT NULL CHECK (register BETWEEN 0 AND 65535),
  count INTEGER NOT NULL DEFAULT 1 CHECK (count BETWEEN 1 AND 8),
  dtype TEXT NOT NULL DEFAULT 'uint16'
      CHECK (dtype IN ('int16','uint16','int32','uint32','float32','bits')),
  word_order TEXT NOT NULL DEFAULT 'ABCD'
      CHECK (word_order IN ('ABCD','CDAB','BADC','DCBA')),
  bit_index INTEGER, scale REAL NOT NULL DEFAULT 1.0, offset REAL NOT NULL DEFAULT 0.0,
  unit TEXT, enum_map TEXT, poll_seconds INTEGER,
  enabled INTEGER NOT NULL DEFAULT 1,
  last_ok_at TEXT, last_error TEXT, consec_fails INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT, updated_by TEXT,
  UNIQUE (device_id, fc, register, count, name)
);
CREATE INDEX IF NOT EXISTS ix_dp_dev ON device_point(device_id, enabled);
CREATE TABLE IF NOT EXISTS auto_readings (
  id INTEGER PRIMARY KEY,
  equipment_id INTEGER NOT NULL REFERENCES equipment(id),
  check_item_id INTEGER NOT NULL REFERENCES check_items(id),
  item_template_id INTEGER,
  device_id INTEGER REFERENCES device_connect(id),
  device_point_id INTEGER REFERENCES device_point(id),
  ts TEXT NOT NULL,                 -- 定宽秒级 ISO：YYYY-MM-DDTHH:MM:SSZ（UTC）
                                    -- ux_auto_pt 的粒度就是秒 ⇒ 同一秒内重复推送视为重放丢弃。
                                    -- 轮询调到 1 秒以内不会多存行，别以为在丢数据。
  value_number REAL, value_text TEXT,
  is_out_of_range INTEGER NOT NULL DEFAULT 0,
  quality TEXT NOT NULL DEFAULT 'ok'
      CHECK (quality IN ('ok','timeout','crc','decode','stale','offline')),
  source TEXT NOT NULL, raw_value TEXT,
  host_ip TEXT, unit_id INTEGER      -- R5 冗余列：写入时从 device_connect 带过来
);
-- R3/R8 修正（12-07 演练撞出来）：去重键必须带站号。
-- 旧键 (equipment_id, check_item_id, ts) 在"一台机两个站号报同一个检查项"时，
-- 第二个站号的行会被当成重放 **静默丢弃** —— 等于多站号支持只建了档案、数据仍然丢。
-- COALESCE(unit_id,0)：设备主动推送等没有站号的行照旧按秒去重。
CREATE UNIQUE INDEX IF NOT EXISTS ux_auto_pt ON auto_readings(equipment_id, check_item_id, ts, COALESCE(unit_id,0));
CREATE INDEX IF NOT EXISTS ix_auto_tpl_ts    ON auto_readings(equipment_id, item_template_id, ts);
CREATE INDEX IF NOT EXISTS ix_auto_ts        ON auto_readings(ts);
CREATE INDEX IF NOT EXISTS ix_auto_dev       ON auto_readings(device_id, ts);
CREATE TABLE IF NOT EXISTS collect_config (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  retention_days INTEGER NOT NULL DEFAULT 400,
  prune_enabled INTEGER NOT NULL DEFAULT 0,
  last_prune_at TEXT, last_prune_rows INTEGER NOT NULL DEFAULT 0, last_prune_oldest_ts TEXT,
  backup_prefix TEXT NOT NULL DEFAULT 'prune-', updated_at TEXT
);
CREATE TABLE IF NOT EXISTS entry_signoffs (
  equipment_id INTEGER NOT NULL REFERENCES equipment(id),
  entry_date TEXT NOT NULL,
  recorded_by TEXT, checked_by TEXT,
  checked_at TEXT,
  PRIMARY KEY (equipment_id, entry_date)
);   -- ⑤ Checked By：按族开关决定要不要签；单独一张表就不动 readings 的结构与校验和
CREATE TABLE IF NOT EXISTS equipment_family (
  equipment_id INTEGER NOT NULL REFERENCES equipment(id),
  family_id INTEGER NOT NULL REFERENCES families(id),
  is_primary INTEGER NOT NULL DEFAULT 1,     -- ④ 一台机器可挂多族
  PRIMARY KEY (equipment_id, family_id)
);
"""


def _utc_iso():
    import datetime as _d
    return _d.datetime.now(_d.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path: str | None = None) -> sqlite3.Connection:
    """新建连接；每个连接都要开外键（SQLite 默认是关的）。"""
    path = db_path or DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def items_with_baseline(conn: sqlite3.Connection, equipment_id: int | None = None,
                        include_inactive: bool = False):
    """取检查项（含当前基准）。判定一律以此为唯一真相源。

    include_inactive=False（默认）：软停用的项**不出现在录入/图表列表**里，
    但它们的历史读数照旧可查（/api/readings 不按这里过滤，见 app.py）。
    """
    sql, args = ["SELECT * FROM check_items"], []
    conds = []
    if equipment_id is not None:
        conds.append("equipment_id=?")
        args.append(equipment_id)
    if not include_inactive:
        conds.append("is_active=1")
    if conds:
        sql.append("WHERE " + " AND ".join(conds))
    sql.append("ORDER BY equipment_id, sort_order, id")
    return [dict(r) for r in conn.execute(" ".join(sql), args).fetchall()]


def has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    """列存在性检查（PRAGMA 不走参数绑定，表名一律来自本模块白名单）。"""
    if table not in TABLES:                      # 白名单：表名不可能来自用户输入
        raise ValueError("未知表名: " + str(table))
    # PRAGMA 不支持参数绑定，故用拼接；表名来源已被上面的白名单锁死（清单 4.4 哨兵：SQL 里禁止把外部输入拼进去）
    return any(r["name"] == column for r in conn.execute("PRAGMA table_info(" + table + ")"))


NEW_COLUMNS = [
    ("equipment", "name_en", "TEXT"),
    ("check_items", "item_name_en", "TEXT"),
    ("check_items", "out_of_range_action_en", "TEXT"),
    # 内部工单
    ("equipment", "family_id", "INTEGER"),
    ("check_items", "frequency", "TEXT"),
    ("check_items", "template_id", "INTEGER"),
]


def _dc_needs_rebuild(conn: sqlite3.Connection) -> bool:
    """旧形状 = device_connect 里还带列级 UNIQUE。新库（SCHEMA 已改）不会命中。"""
    row = conn.execute("select sql from sqlite_master where type='table' and name='device_connect'").fetchone()
    if not row or not row[0]:
        return False          # 表还不存在：executescript 会按新 DDL 建，无需重建
    return "equipment_id INTEGER NOT NULL UNIQUE" in " ".join(row[0].split())


def _backup_first(prefix: str):
    """用 SQLite backup API，不用文件复制：服务在跑时 copy 可能拷到半写状态。"""
    try:
        root = os.path.dirname(os.path.abspath(DB_PATH))
        bdir = os.path.join(os.path.dirname(root), "backups")
        os.makedirs(bdir, exist_ok=True)
        bkp = os.path.join(bdir, "pre-migrate-%s-%s.db" % (prefix, _utc_iso().replace(":", "").replace("-", "")))
        src = sqlite3.connect(DB_PATH)
        dst = sqlite3.connect(bkp)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        return bkp
    except Exception:
        return None


def _rebuild_device_connect(conn: sqlite3.Connection) -> str:
    cols = [r[1] for r in conn.execute("PRAGMA table_info(device_connect)")]
    # 只拦"迁移新增的"外键违规：SQLite 默认不强制外键，客户老库里可能有孤儿行，
    # 一律拦会让那种库开机就抛错、永远升不了级（12-07 用造脏数据副本实测）
    pre_fk = len(conn.execute("PRAGMA foreign_key_check").fetchall())
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute(
        """CREATE TABLE device_connect_new (
  id INTEGER PRIMARY KEY,
  equipment_id INTEGER NOT NULL REFERENCES equipment(id),
  conn_kind TEXT NOT NULL CHECK (conn_kind IN
      ('none','modbus_tcp','modbus_rtu_over_tcp','rtu_serial','esp32_push','daikin_local')),
  host TEXT, port INTEGER,
  serial_port TEXT,
  baudrate INTEGER NOT NULL DEFAULT 9600,
  parity TEXT NOT NULL DEFAULT 'E' CHECK (parity IN ('N','E','O')),
  stopbits INTEGER NOT NULL DEFAULT 1,
  unit_id INTEGER CHECK (unit_id BETWEEN 1 AND 247),
  rs485_bus_key TEXT,
  timeout_ms INTEGER NOT NULL DEFAULT 1500,
  poll_seconds INTEGER NOT NULL DEFAULT 300,
  controller_model TEXT,
  iface TEXT CHECK (iface IS NULL OR iface IN ('RS485','Ethernet','WiFi','none','')),
  pointlist_available TEXT CHECK (pointlist_available IS NULL OR pointlist_available IN ('yes','no','unknown')),
  notes TEXT,
  token_hash TEXT, token_salt TEXT, token_hint TEXT,
  token_created_at TEXT, token_revoked_at TEXT,
  rate_limit_per_minute INTEGER NOT NULL DEFAULT 60,
  enabled INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT
)""")
    conn.execute("INSERT INTO device_connect_new (%s) SELECT %s FROM device_connect"
                 % (",".join(cols), ",".join(cols)))
    conn.execute("DROP TABLE device_connect")
    conn.execute("ALTER TABLE device_connect_new RENAME TO device_connect")
    # **DROP TABLE 会连带删掉原表所有索引**，而 executescript(SCHEMA) 在本函数之前就跑完了，
    # 不会补回来 —— 开机自愈实测到索引变成空列表（12-07），采集器按 enabled/conn_kind
    # 与 rs485_bus_key 的查询会退回全表扫。重建表必须把索引一起重建。
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_dc_target ON device_connect("
                 "equipment_id, conn_kind, COALESCE(host,''), COALESCE(port,-1), COALESCE(unit_id,0))")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_dc_enabled ON device_connect(enabled, conn_kind)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_dc_bus ON device_connect(rs485_bus_key, enabled)")
    if len(conn.execute("PRAGMA foreign_key_check").fetchall()) > pre_fk:
        raise RuntimeError("device_connect 重建新增了外键违规")
    conn.commit()
    return "device_connect 重建（多站号）"



def migrate(conn: sqlite3.Connection) -> list:
    """幂等迁移：补 is_active（软停用）与双语列（内部工单）。

    为什么用 is_active 而不是 DELETE：读数表按 check_item_id 外键引用主数据，
    真删会让历史读数断链（厂方 明确"历史不能断"）。
    重复执行安全：先 PRAGMA 查列，已有就跳过；返回本次新增的列名列表。
    """
    added = []
    for table in ("equipment", "check_items"):
        if not has_column(conn, table, "is_active"):
            # ALTER TABLE 的表名同样不能参数绑定；table 只可能是上面元组里的两个字面量
            conn.execute("ALTER TABLE " + table + " ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")
            added.append(table + ".is_active")
    for table, col, typ in NEW_COLUMNS:
        if not has_column(conn, table, col):
            conn.execute("ALTER TABLE " + table + " ADD COLUMN " + col + " " + typ)
            added.append(table + "." + col)
    conn.executescript(SCHEMA)      # staff / families / item_templates / chemicals 靠 IF NOT EXISTS 兜住
    # 内部工单：ALTER 加的 frequency 列对新旧库都是 NULL，补一个安全默认。
    # 为什么默认 daily：现有演示设备全是日常点检项，改成别的会让"今日未填"统计凭空变化。
    n = conn.execute("UPDATE check_items SET frequency='daily' WHERE frequency IS NULL").rowcount
    if n:
        added.append("check_items.frequency<-daily x%d" % n)
    # device_point 的审计列：表已存在时 CREATE TABLE IF NOT EXISTS 不会补列，必须显式 ALTER。
    # 为什么值得单独管：scale/offset/word_order/register 写错会让自动值一路静默错下去，
    # 没有 created_at/updated_at/updated_by 就查不出是谁、什么时候改的（维护者 12-07 点名要）。
    for col, typ in (("created_at", "TEXT"), ("updated_at", "TEXT"), ("updated_by", "TEXT")):
        if not has_column(conn, "device_point", col):
            conn.execute("ALTER TABLE device_point ADD COLUMN " + col + " " + typ)
            added.append("device_point." + col)
    # ── 内部工单 R3：一台机允许多个 Modbus 站号 ──────────────────────
    # 旧库的 device_connect 有 `equipment_id … UNIQUE`（一台机只能一行 ⇒ "记录只有一个"）。
    # SQLite 没有 ALTER … DROP CONSTRAINT，列级 UNIQUE 的实现体是 sqlite_autoindex_…，
    # 只能按官方流程重建表。两条硬规矩：
    #  · **备份先行**：备份失败就不动结构（沿用 prune 的口径）；
    #  · **id 原值复制**：device_point.device_id 与 auto_readings.device_id 引用它，
    #    重新编号会把点位静默指到别的机器 —— 这种错不会报错，只会一直错到底。
    if _dc_needs_rebuild(conn):
        bkp = _backup_first("r3")
        if bkp:
            added.append(_rebuild_device_connect(conn) + "（备份 " + os.path.basename(bkp) + "）")
        else:
            added.append("device_connect 重建被跳过（备份失败，结构不动）")
    # R5：自动读数加冗余列，不 join 也能看懂这行是哪台机哪个站号报的
    for col, typ in (("host_ip", "TEXT"), ("unit_id", "INTEGER")):
        if not has_column(conn, "auto_readings", col):
            conn.execute("ALTER TABLE auto_readings ADD COLUMN " + col + " " + typ)
            added.append("auto_readings." + col)
    # R3/R8 修正（12-07 演练撞出来）：去重键必须带站号，否则"一台机两个站号报同一个检查项"时
    # 第二个站号的行会被当成重放**静默丢弃** —— 多站号支持就只剩档案、数据照丢。
    # 放在补列之后：新键要用 unit_id，列还没加就重建会失败。
    ix = conn.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name='ux_auto_pt'").fetchone()
    if ix and ix[0] and "COALESCE(unit_id" not in ix[0]:
        conn.execute("DROP INDEX ux_auto_pt")
        conn.executescript(SCHEMA)      # 用新 DDL 重建同名索引（IF NOT EXISTS 语义安全）
        added.append("ux_auto_pt 唯一键加入站号")
    # collect_config 是单行表：建表后必须插出那一行，否则读不到默认值（12-07 副本库实测撞到）
    if not conn.execute("SELECT 1 FROM collect_config WHERE id=1").fetchone():
        conn.execute("INSERT INTO collect_config (id, updated_at) VALUES (1, ?)", (_utc_iso(),))
        added.append("collect_config 单行")
    conn.commit()
    return added


def equipment_with_family(conn: sqlite3.Connection, include_inactive: bool = False):
    """机器清单（带主族名与 checked_by_mode / frequency 默认值）。

    为什么在这里 join 而不是前端再拉一次 /api/families：录入页要按机器的族决定
    "复核人输入框显示不显示"，多一次往返就多一次离线失败面（F2 队列只在提交失败时兜）。
    主族 = equipment_family.is_primary=1；没有映射行时回退 equipment.family_id，
    保证老库（只有 category 字符串）升级后不会出现"机器没有族"的空页面。
    """
    sql = ["""SELECT e.id, e.name, e.code, e.category, e.location, e.is_active, e.name_en,
                     e.family_id,
                     COALESCE(m.family_id, e.family_id) AS family_id_eff,
                     f.family_key, f.name AS family_name, f.name_en AS family_name_en,
                     f.code_prefix, f.code_digits,
                     COALESCE(f.checked_by_mode,'optional') AS checked_by_mode,
                     COALESCE(f.default_frequency,'daily')  AS default_frequency
              FROM equipment e
              LEFT JOIN (SELECT equipment_id, MIN(family_id) AS family_id
                         FROM equipment_family WHERE is_primary=1
                         GROUP BY equipment_id) m ON m.equipment_id = e.id
              LEFT JOIN families f ON f.id = COALESCE(m.family_id, e.family_id)"""]
    args = []
    if not include_inactive:
        sql.append("WHERE e.is_active=1")
    # 老库可能没有 equipment.sort_order（本仓没加过这列），先 PRAGMA 再拼 ORDER BY，
    # 不靠 try/except 把真正的 SQL 错误掩掉
    order = "e.sort_order, e.code" if has_column(conn, "equipment", "sort_order") else "e.code"
    sql.append("ORDER BY " + order)
    return [dict(r) for r in conn.execute(" ".join(sql), args).fetchall()]


def readings_checksum(conn: sqlite3.Connection) -> tuple:
    """演示库基线校验和（配方固定：这几列、这个排序、**普通元组**）。

    踩过的坑：`conn.row_factory = sqlite3.Row` 时 `repr(r)` 打的是对象内存地址，
    同一份数据每次算出不同哈希，会让人误判"数据被改了"。所以这里显式转 tuple。
    """
    import hashlib
    sql = ("SELECT equipment_id, check_item_id, reading_date, value_number, value_text, "
           "is_out_of_range FROM readings ORDER BY equipment_id, check_item_id, reading_date")
    h = hashlib.sha256()
    for r in conn.execute(sql):
        h.update(repr(tuple(r)).encode())
    return h.hexdigest()[:16], conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
