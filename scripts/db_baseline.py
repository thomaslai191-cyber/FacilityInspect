#!/usr/bin/env python3
"""演示库/现役库基线：一次输出三种数，定义写死在这里，避免每个人自己算一套。

12-07 的教训：台账里只写了一个十六进制串，没写它是怎么算出来的。
于是出现两个结论互相打脸——
  · 工程师按"整个文件 sha256"复算，说基线"哈希不到"（错：文件哈希会随页布局变，本来就不该当基线）；
  · 维护者 按"读数行哈希"复算，说基线在现役库与全部备份上都重现（对）。
两种算法都对，只是没人写清是哪一种。所以现在把口径固化成代码。

用法：
  python scripts/db_baseline.py [db 路径 ...]     # 不给参数就用 data/plant.db
"""
import hashlib
import io
import os
import sqlite3
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# 读数行哈希口径（维护者 12-07 定义，已在现役库 + 5 份备份上重现 49f57d44dd0e54d6）
ROW_COLS = ("equipment_id", "check_item_id", "reading_date",
            "value_number", "value_text", "is_out_of_range")
ROW_ORDER = ("equipment_id", "check_item_id", "reading_date")
BASELINE_ROW_HASH = "49f57d44dd0e54d6"


def row_hash(conn):
    rows = conn.execute(
        "select %s from readings order by %s" % (",".join(ROW_COLS), ",".join(ROW_ORDER))).fetchall()
    return hashlib.sha256("".join(repr(r) for r in rows).encode("utf-8")).hexdigest()[:16], len(rows)


def dump_hash(conn):
    """整库逻辑内容的哈希：会随 schema 变（加表就变），所以它是"结构+内容"指纹，不是读数不变量。"""
    buf = io.StringIO()
    for line in conn.iterdump():
        buf.write(line + "\n")
    return hashlib.sha256(buf.getvalue().encode("utf-8")).hexdigest()[:16]


def counts(conn):
    out = {}
    for t in ("readings", "device_connect", "auto_readings"):
        try:
            out[t] = conn.execute("select count(*) from " + t).fetchone()[0]
        except sqlite3.Error:
            out[t] = None
    return out


def main():
    args = sys.argv[1:] or [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                         "data", "plant.db")]
    bad = 0
    for p in args:
        if not os.path.exists(p):
            print("MISSING|%s" % p)
            bad += 1
            continue
        conn = sqlite3.connect("file:" + p.replace(os.sep, "/") + "?mode=ro", uri=True)
        rh, n = row_hash(conn)
        dh = dump_hash(conn)
        c = counts(conn)
        conn.close()
        with open(p, "rb") as f:
            fh = hashlib.sha256(f.read()).hexdigest()[:16]
        flag = "OK" if rh == BASELINE_ROW_HASH and n == 258 else "DIFF"
        if flag == "DIFF":
            bad += 1
        print("%s|%s|rows=%d|row_hash=%s|dump_hash=%s|file_hash=%s"
              "|device_connect=%s|auto_readings=%s" % (
                  flag, os.path.basename(p), n, rh, dh, fh,
                  c["device_connect"], c["auto_readings"]))
    print("# 口径：row_hash = %s 三键排序 repr 拼接；dump_hash = iterdump 全文；file_hash = 原始字节"
          % ",".join(ROW_COLS))
    print("BREAK|无" if not bad else "BREAK|%d 个库与基线不符" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
