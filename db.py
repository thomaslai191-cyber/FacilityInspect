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

TABLES = ("equipment", "check_items", "readings")

SCHEMA = """
CREATE TABLE IF NOT EXISTS equipment (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL,
  code TEXT UNIQUE NOT NULL, category TEXT, location TEXT,
  is_active INTEGER NOT NULL DEFAULT 1,
  name_en TEXT                      -- 内部工单：英文名（Thomas 原始需求里的官方叫法）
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
"""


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
]


def migrate(conn: sqlite3.Connection) -> list:
    """幂等迁移：补 is_active（软停用）与双语列。

    为什么用 is_active 而不是 DELETE：读数表按 check_item_id 外键引用主数据，
    真删会让历史读数断链（Thomas 明确"历史不能断"）。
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
    conn.executescript(SCHEMA)      # staff 表靠 CREATE TABLE IF NOT EXISTS 兜住
    conn.commit()
    return added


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
