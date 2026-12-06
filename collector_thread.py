"""内部工单 — 采集器后台线程（跑在 FacilityInspect 进程内，不是独立脚本）。

厂方 12-07 定了目标形态：**厂内一台电脑常跑**。所以采集器必须：
  · 随主程序启动（`config.ini [collect] autostart = 1` 决定），可在界面上启停；
  · **线程崩了不能带垮 Web 服务** —— 主循环整体 try/except，异常只记状态；
  · 界面顶部有状态徽标（running / stopped / error），一眼看得出有没有在采；
  · 断线重连用**指数退避** 1/2/5/15/60 秒封顶，失败只写 `last_error/consec_fails`，**不写 0 值**。

这台开发机不在厂网（厂方 原话），所以真实设备连通性在这里永远测不到 ——
验收里必须写「现场可用性未验证，需在厂内常开机上跑 内部工单」。
"""
import threading

import collector
import db

BACKOFF = (1, 2, 5, 15, 60)          # 秒；封顶 60
STATE = {"running": False, "last_round_at": None, "last_error": None,
         "rounds": 0, "stored": 0, "fails": 0, "thread": None, "started_at": None}
_stop = threading.Event()


def _loop(interval_default=300):
    """主循环。任何一轮出错都不许把线程带死（Web 服务必须照常活着）。"""
    fail_streak = 0
    while not _stop.is_set():
        try:
            conn = db.connect()
            try:
                st = collector.poll_once(conn, verbose=False)
            finally:
                conn.close()
            STATE["last_round_at"] = collector.utc_ts()
            STATE["rounds"] += 1
            STATE["stored"] += st.get("stored", 0)
            STATE["fails"] += st.get("fail", 0)
            if st.get("fail"):
                fail_streak += 1
            else:
                fail_streak = 0
                STATE["last_error"] = None
        except Exception as e:                      # ★ 兜住一切：线程不能带垮服务
            STATE["last_error"] = "%s: %s" % (type(e).__name__, str(e)[:160])
            fail_streak += 1
            try:
                collector.say("COLLECTOR|error|" + STATE["last_error"][:120])
            except Exception:
                pass
        # 退避：连续失败就 1/2/5/15/60 秒；一切正常就按设备周期（取最小值）
        if fail_streak:
            wait = BACKOFF[min(fail_streak - 1, len(BACKOFF) - 1)]
        else:
            try:
                conn = db.connect()
                try:
                    r = conn.execute("SELECT MIN(poll_seconds) m FROM device_connect "
                                     "WHERE enabled=1 AND conn_kind IN ('modbus_tcp','modbus_rtu_over_tcp','rtu_serial','daikin_local')").fetchone()
                    wait = max(5, int(r["m"] or interval_default))
                finally:
                    conn.close()
            except Exception:
                wait = interval_default
        STATE["backoff"] = wait if fail_streak else 0
        if _stop.wait(wait):
            break
    STATE["running"] = False


def start():
    if STATE["running"]:
        return {"already": True}
    _stop.clear()
    t = threading.Thread(target=_loop, name="collector", daemon=True)
    t.start()
    STATE.update({"running": True, "thread": t, "started_at": collector.utc_ts(),
                  "last_error": None})
    return {"started": True, "at": STATE["started_at"]}


def stop():
    _stop.set()
    STATE["running"] = False
    return {"stopped": True}


def status():
    return {"running": STATE["running"], "last_round_at": STATE["last_round_at"],
            "rounds": STATE["rounds"], "stored": STATE["stored"], "fails": STATE["fails"],
            "backoff_seconds": STATE.get("backoff", 0), "last_error": STATE["last_error"],
            "started_at": STATE["started_at"],
            "note": "采集器跑在主程序进程内的后台线程；线程出错不影响网页服务"}


def autostart_from_config():
    """config.ini [collect] autostart = 1 就随服务起来（默认 0：没接设备前不空转）。"""
    import configparser
    import os
    import netconfig
    cp = configparser.ConfigParser()
    try:
        cp.read(os.path.join(netconfig.base_dir(), netconfig.CFG_NAME), encoding="utf-8")
        v = cp.get("collect", "autostart", fallback="0").strip().lower()
    except Exception:
        return False
    if v in ("1", "true", "yes", "on"):
        start()
        return True
    return False
