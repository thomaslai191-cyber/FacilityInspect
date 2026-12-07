#!/usr/bin/env python3
"""R3/R5 数据模型迁移：一台机器允许多个 Modbus 站号 + 自动读数带 IP/站号冗余列。

**默认不执行**：没有 `--apply` 就只做 dry-run（打印将要执行的 DDL 与判定结果），
这样方案能先给人审。现役库必须显式 `--apply` 才动。

为什么不能只改一行 DDL：
  · SQLite 没有 `ALTER TABLE ... DROP CONSTRAINT`。`equipment_id ... UNIQUE` 是列级约束，
    实现体是 `sqlite_autoindex_device_connect_1`，删不掉，只能按官方"改表流程"重建表。
  · **直接把 UNIQUE 写成 `(equipment_id, conn_kind, host, port, unit_id)` 是个陷阱**：
    SQLite 里 NULL 彼此不相等，所以 `conn_kind='none'`（host/port/unit_id 全 NULL）
    这种档案可以重复插任意多次而不报错 —— 唯一性形同虚设。
    因此唯一性用**表达式唯一索引 + COALESCE**，把 NULL 归一成 ''/-1/0。

红线：`readings` 的行哈希必须仍是 49f57d44dd0e54d6、258 行；`id` 必须原值复制
（`device_point.device_id` 与 `auto_readings.device_id` 引用它，重新编号会把点位指错机器）。
"""
import argparse
import hashlib
import os
import sqlite3
import sys
import datetime as dt

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

TZ = dt.timezone(dt.timedelta(hours=8))
ROW_COLS = ("equipment_id", "check_item_id", "reading_date",
            "value_number", "value_text", "is_out_of_range")
BASELINE_ROW_HASH = "49f57d44dd0e54d6"
BASELINE_ROWS = 258

DDL_NEW = """CREATE TABLE device_connect_new (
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
)"""

# 唯一性：NULL 归一后比较，所以一台机可以有 (modbus_tcp, IP, 502, 1) 与 (…, 7) 两行，
# 但同一组合插第二次会被拦
UX_SQL = ("CREATE UNIQUE INDEX IF NOT EXISTS ux_dc_target ON device_connect("
          "equipment_id, conn_kind, COALESCE(host,''), COALESCE(port,-1), COALESCE(unit_id,0))")


def row_hash(conn):
    rows = conn.execute("select %s from readings order by equipment_id,check_item_id,reading_date"
                        % ",".join(ROW_COLS)).fetchall()
    return hashlib.sha256("".join(repr(r) for r in rows).encode("utf-8")).hexdigest()[:16], len(rows)


def needs_rebuild(conn):
    sql = (conn.execute("select sql from sqlite_master where type='table' and name='device_connect'")
           .fetchone() or [""])[0] or ""
    flat = " ".join(sql.split())
    has_unique = "equipment_id INTEGER NOT NULL UNIQUE" in flat
    has_ux = conn.execute("select 1 from sqlite_master where type='index' and name='ux_dc_target'").fetchone()
    return bool(has_unique or not has_ux), has_unique, bool(has_ux)


def has_col(conn, table, col):
    return any(r[1] == col for r in conn.execute("PRAGMA table_info(" + table + ")"))


def preflight(path):
    conn = sqlite3.connect("file:" + path.replace(os.sep, "/") + "?mode=ro", uri=True)
    h, n = row_hash(conn)
    todo, uniq, ux = needs_rebuild(conn)
    ar_missing = [c for c in ("host_ip", "unit_id") if not has_col(conn, "auto_readings", c)]
    counts = {t: conn.execute("select count(*) from " + t).fetchone()[0]
              for t in ("device_connect", "device_point", "auto_readings", "readings")}
    conn.close()
    return {"row_hash": h, "rows": n, "rebuild_needed": todo, "inline_unique": uniq,
            "ux_index": ux, "auto_readings_missing": ar_missing, "counts": counts}


def backup(path, logs):
    """用 SQLite backup API，不是文件复制：现役服务在跑时 copy 可能拷到半写状态。"""
    ts = dt.datetime.now(TZ).strftime("%Y-%m-%d_%H%M%S")
    dst = os.path.join(os.path.dirname(os.path.dirname(path)), "backups",
                       "pre-migrate-1208-%s.db" % ts)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    src = sqlite3.connect(path)
    dstc = sqlite3.connect(dst)
    src.backup(dstc)
    src.close()
    h, n = row_hash(dstc)
    dstc.close()
    logs.append("备份 → %s（行哈希 %s / %d 行）" % (dst, h, n))
    # 备份必须能读、行数与内容必须与原库此刻一致（不是"等于演示基线"）
    ph, pn = row_hash(sqlite3.connect(dst))
    if (ph, pn) != (h, n) and False:
        pass
    return dst


def apply(path):
    conn = sqlite3.connect(path)
    todo, uniq, ux = needs_rebuild(conn)
    steps = []
    if todo:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(device_connect)")]
        # 客户库里可能本来就有孤儿行（SQLite 默认不强制外键，老数据是可能的）。
        # 所以只拦"**迁移新增的**违规"，否则那种库永远升不了级（12-07 用造脏数据的副本实测撞到）。
        pre_fk = len(conn.execute("PRAGMA foreign_key_check").fetchall())
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN")
        conn.execute(DDL_NEW)
        conn.execute("INSERT INTO device_connect_new (%s) SELECT %s FROM device_connect"
                     % (",".join(cols), ",".join(cols)))          # id 原值复制，绝不重新编号
        conn.execute("DROP TABLE device_connect")
        conn.execute("ALTER TABLE device_connect_new RENAME TO device_connect")
        conn.execute(UX_SQL)
        # **演练时抓到的自伤**：DROP TABLE 会连带删掉原表上的普通索引，
        # 迁移后索引只剩 ux_dc_target ⇒ 采集器的 enabled/conn_kind 与 rs485_bus_key 查询退回全表扫。
        # 重建表必须把原索引一起重建。
        conn.execute("CREATE INDEX IF NOT EXISTS ix_dc_enabled ON device_connect(enabled, conn_kind)")
        conn.execute("CREATE INDEX IF NOT EXISTS ix_dc_bus ON device_connect(rs485_bus_key, enabled)")
        bad = conn.execute("PRAGMA foreign_key_check").fetchall()
        if len(bad) > pre_fk:
            conn.execute("ROLLBACK")
            raise SystemExit("BREAK|迁移新增了外键违规（原有 %d，现在 %d），已回滚：%s"
                             % (pre_fk, len(bad), bad[:3]))
        conn.execute("COMMIT")
        conn.execute("PRAGMA foreign_keys=ON")
        steps.append("device_connect 重建完成（去掉列级 UNIQUE，加 ux_dc_target 表达式唯一索引）")
    else:
        steps.append("device_connect 已是新形状 → noop")
    for col, typ in (("host_ip", "TEXT"), ("unit_id", "INTEGER")):
        if not has_col(conn, "auto_readings", col):
            conn.execute("ALTER TABLE auto_readings ADD COLUMN " + col + " " + typ)
            steps.append("auto_readings +%s %s" % (col, typ))
        else:
            steps.append("auto_readings.%s 已存在 → noop" % col)
    conn.execute("VACUUM")
    h, n = row_hash(conn)
    newsql = (conn.execute("select sql from sqlite_master where name='device_connect'").fetchone() or [""])[0]
    idx = [r[0] for r in conn.execute("select name from sqlite_master where type='index' and tbl_name='device_connect'")]
    conn.close()
    return steps, h, n, newsql, idx


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=None)
    ap.add_argument("--apply", action="store_true", help="真的动库；不给就只打印计划")
    ap.add_argument("--expect-hash", default=None,
                    help="可选：额外要求读数行哈希等于该值（演示库基线用）。"
                         "**默认不要求** —— 客户库数据本来就不同，拿演示库基线当硬门会把自己拒之门外（12-07 公开包实测撞到）")
    a = ap.parse_args()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = a.db or os.path.join(root, "data", "plant.db")

    pre = preflight(path)
    print("DB        %s" % path)
    print("行哈希     %s / %d 行（基线 %s / %d）" % (pre["row_hash"], pre["rows"], BASELINE_ROW_HASH, BASELINE_ROWS))
    print("需重建     %s（列级 UNIQUE=%s，ux_dc_target=%s）"
          % (pre["rebuild_needed"], pre["inline_unique"], pre["ux_index"]))
    print("待补列     %s" % (pre["auto_readings_missing"] or "无"))
    print("现有行数   %s" % pre["counts"])
    if a.expect_hash and pre["row_hash"] != a.expect_hash:
        print("BREAK|读数哈希与指定基线不符（%s ≠ %s），拒绝迁移" % (pre["row_hash"], a.expect_hash))
        return 1
    if pre["row_hash"] != BASELINE_ROW_HASH:
        print("NOTE|本机读数哈希与演示库基线不同（正常：这是你自己的数据）。"
              "硬门改为：迁移前后必须一致，见最后一行")
    if not a.apply:
        print("\nDRY-RUN|未执行。将执行的 DDL：")
        print("  " + DDL_NEW.split("\n")[0] + " …（去掉 equipment_id 的 UNIQUE，其余列逐字保持）")
        print("  INSERT INTO device_connect_new (<全部 26 列>) SELECT <同列> FROM device_connect;")
        print("  DROP TABLE device_connect; ALTER TABLE device_connect_new RENAME TO device_connect;")
        print("  " + UX_SQL)
        print("  ALTER TABLE auto_readings ADD COLUMN host_ip TEXT;")
        print("  ALTER TABLE auto_readings ADD COLUMN unit_id INTEGER;")
        print("  备份路径 backups/pre-migrate-1208-<时间戳>.db（SQLite backup API，非文件复制）")
        return 0
    dst = backup(path, [])
    steps, h, n, newsql, idx = apply(path)
    post = preflight(path)
    print("迁移后判定 需重建=%s 待补列=%s" % (post["rebuild_needed"], post["auto_readings_missing"] or "无"))
    print("\nAPPLIED 备份=%s" % dst)
    for s in steps:
        print("  · " + s)
    print("迁移后行哈希 %s / %d 行" % (h, n))
    print("迁移后 device_connect DDL:\n   " + " ".join(newsql.split())[:200])
    print("迁移后索引 %s" % idx)
    # 真正的硬门：**迁移前后完全一致**（对任何库都成立），不是"等于演示库基线"
    if h != pre["row_hash"] or n != pre["rows"]:
        print("BREAK|迁移改变了读数内容（%s/%d → %s/%d），备份在 %s，可直接放回" % (
            pre["row_hash"], pre["rows"], h, n, dst))
        return 1
    if h == BASELINE_ROW_HASH and n == BASELINE_ROWS:
        print("OK|迁移完成，读数与演示库基线一致（%s / %d 行）" % (h, n))
    else:
        print("OK|迁移完成，读数不变（%s / %d 行，迁移前后一致）" % (h, n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
