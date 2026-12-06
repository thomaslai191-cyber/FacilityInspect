"""内部工单 —— 启动流程单独成模块（app.py 要守住规格「≤300 行，超了就拆」）。

顺序：建库连接 → 建表 → 幂等迁移 → 建 data/backups/logs → 无数据时灌一次示例 → 打印数据落位。
"""
import sys


def safe_print(text: str) -> None:
    """控制台编码不是 UTF-8 时也不能因为打印中文把服务打死。

    12-04 实测：stdout 被重定向且 locale 是 cp1252 时，print(中文) 直接抛
    UnicodeEncodeError，uvicorn 在 import app 阶段就崩 —— 双击 exe 的场景一模一样会中。
    先试着把 stdout 改成 UTF-8，不行就退到写 buffer，再不行退到 unicode_escape。
    一律 flush=True：stdout 被重定向到文件时是块缓冲的，12-04 实测横幅会整段不出现，
    看起来像"没打印"，其实是留在缓冲区里 —— 双击场景是控制台所以看不出来。
    """
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            print(text, flush=True)
        except Exception:
            try:
                sys.stdout.buffer.write(text.encode("utf-8", "replace") + bytes([10]))
                sys.stdout.buffer.flush()
            except Exception:
                print(text.encode("unicode_escape").decode("ascii"))


def startup():
    import db
    import paths

    conn = db.connect()
    db.init_db(conn)
    added = db.migrate(conn)          # 幂等：老库补 check_items.is_active（需求 C 软停用）
    created = paths.ensure_layout(db.DATA_DIR)
    seeded = False
    if conn.execute("SELECT COUNT(*) FROM equipment").fetchone()[0] == 0:
        import seed
        # 内部工单：新公司首次启动应该拿到"零机器 + 族模板"，而不是别人的 6 台演示机。
        # 默认仍是 demo（双击 exe 就有东西看，现有文档与校验和按它写），
        # 要空库就在 config.ini 写 [app] preset = empty。已有数据一律不动。
        import configparser
        import netconfig
        _cp = configparser.ConfigParser()
        try:
            import os as _os
            _cp.read(_os.path.join(netconfig.base_dir(), netconfig.CFG_NAME), encoding="utf-8")
        except Exception:
            pass
        preset = (_cp.get("app", "preset", fallback="demo") or "demo").strip().lower()
        if preset not in ("demo", "empty"):
            preset = "demo"
        seed.seed(conn, preset=preset)
        seeded = True
    conn.close()
    for line in paths.startup_lines(db.DATA_DIR, db.DATA_REASON, created, seeded, db.DB_PATH):
        safe_print(line)
    if added:
        safe_print("[迁移] 本次补列：" + ", ".join(added))
    return {"data_dir": db.DATA_DIR, "seeded": seeded, "migrated": added}
