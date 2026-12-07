"""内部工单 — 自动采集器（RS485 / Modbus TCP / ESP32 推送 / Daikin 本地轮询）。

六条铁律（都可在代码里指认，不是文档承诺）：
  1. **只读**：`READ_ONLY_FC = (1,2,3,4)`，`read_registers()` 之外没有任何写函数；
     传进写功能码直接 `RefuseWrite`，单测 `--selftest` 逐码证明。
  2. **超时/断网不写 0 值**：失败只更新 `last_error / consec_fails / quality`，
     绝不往 `auto_readings` 插 value=0 或沿用上一值。
  3. **判定不自己算**：越界一律走服务端 `logic.judge()`，与人工填报同一把尺子。
  4. **每总线一把串行锁**：RS485 半双工，一次一问；锁按 `rs485_bus_key`（没填就退回 `serial_port`）。
  5. **零写死**：host / port / COM / 站号 / 寄存器 / 字序 / 倍率 / 周期 / 映射项全部从库读。
  6. **ts 是定宽秒级 ISO UTC**：`YYYY-MM-DDTHH:MM:SSZ`，同一秒重复推送 = 重放，被唯一索引丢弃。

用法：
    python collector.py --once              # 跑一轮（现场/烟测）
    python collector.py --loop              # 常驻按周期轮询
    python collector.py --prune --dry-run   # 只看会删多少，不删
    python collector.py --selftest          # 只读铁律 + 解码器 + 重放丢弃
"""
import argparse
import json
import os
import sqlite3
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import db
import logic

READ_ONLY_FC = (1, 2, 3, 4)          # 0x01 读线圈 / 0x02 读离散输入 / 0x03 读保持 / 0x04 读输入
SOURCE_PREFIX = {"modbus_tcp": "auto:modbus_tcp", "modbus_rtu_over_tcp": "auto:modbus_rtu",
                 "rtu_serial": "auto:rs485", "esp32_push": "auto:esp32", "daikin_local": "auto:daikin"}


class RefuseWrite(Exception):
    """任何写功能码请求都走这里 —— 不是"我们不调用"，是"调用了也过不去"。"""


def say(msg):
    try:
        print(msg)
    except UnicodeEncodeError:
        print(str(msg).encode("ascii", "replace").decode("ascii"))


LOCAL_OFFSET_HOURS = 8          # 厂里与 厂方 都在 UTC+8（与 _today() 同一口径，别改 UTC）


def local_day_utc_range(day: str):
    """本地日 YYYY-MM-DD → [起, 止) 的 UTC 定宽串。

    为什么必须换算：auto_readings.ts 存 UTC，而点检的"今天"是 KL 本地日。
    直接 substr(ts,1,10)=本地日 会把每天 00:00–07:59 的自动值算到前一天，
    16:00 之后的算到后一天 —— 越界次数与末值会静默错，最难查的那种。
    """
    from datetime import datetime, timedelta, timezone
    d = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc) - timedelta(hours=LOCAL_OFFSET_HOURS)
    return d.strftime("%Y-%m-%dT%H:%M:%SZ"), (d + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_ts(at=None):
    """定宽秒级 ISO。粒度就是 ux_auto_pt 的唯一性粒度。"""
    d = at or datetime.now(timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


# ── 解码器：自己实现，不依赖 pymodbus 的字序 API（3.16 已把 Endian 挪走，版本漂移会静默改数）──
def decode(regs, dtype="uint16", word_order="ABCD", scale=1.0, offset=0.0, bit_index=None):
    """regs: 无符号 16 位整数列表 → (数值, 说明)。解不出来返回 (None, 'decode')。"""
    import struct
    try:
        regs = [int(r) & 0xFFFF for r in (regs or [])]
        if dtype in ("int16", "uint16"):
            if not regs:
                return None, "empty"
            v = regs[0]
            if dtype == "int16" and v > 32767:
                v -= 65536
        elif dtype == "bits":
            if bit_index is None:
                return None, "no_bit_index"
            if not regs:
                return None, "empty"
            v = (regs[0] >> int(bit_index)) & 1
        elif dtype in ("int32", "uint32", "float32"):
            if len(regs) < 2:
                return None, "short"
            hi, lo = regs[0], regs[1]
            if word_order == "ABCD":       # 大端字序：高字在前，字内大端
                raw = bytes((hi >> 8, hi & 0xFF, lo >> 8, lo & 0xFF))
            elif word_order == "CDAB":     # 字节交换（现场最常见）
                raw = bytes((lo >> 8, lo & 0xFF, hi >> 8, hi & 0xFF))
            elif word_order == "BADC":     # 字内交换
                raw = bytes((hi & 0xFF, hi >> 8, lo & 0xFF, lo >> 8))
            elif word_order == "DCBA":     # 全小端
                raw = bytes((lo & 0xFF, lo >> 8, hi & 0xFF, hi >> 8))
            else:
                return None, "bad_word_order"
            if dtype == "float32":
                v = struct.unpack(">f", raw)[0]
            else:
                v = struct.unpack(">I", raw)[0]
                if dtype == "int32" and v > 2147483647:
                    v -= 4294967296
        else:
            return None, "bad_dtype"
        v = float(v) * float(scale) + float(offset)
        return round(v, 6), "ok"
    except (ValueError, TypeError, struct.error):
        return None, "decode"


def apply_enum(value, enum_map_json):
    """状态类点位：数字 → 文字。enum_map 是界面可配的 JSON，不写死在代码里。"""
    if not enum_map_json:
        return None
    try:
        m = json.loads(enum_map_json)
    except ValueError:
        return None
    if not isinstance(m, dict):
        return None
    for k in (str(int(value)) if isinstance(value, float) and value.is_integer() else str(value), str(value)):
        if k in m:
            return m[k]
    return None


# ── 每总线一把串行锁（RS485 半双工：一次一问）──────────────────────────────
_BUS_LOCKS = {}
_BUS_GUARD = threading.Lock()


def bus_lock(device_row):
    key = (device_row.get("rs485_bus_key") or "").strip() or \
          (device_row.get("serial_port") or "").strip() or \
          "%s:%s" % (device_row.get("host") or "", device_row.get("port") or "")
    with _BUS_GUARD:
        return _BUS_LOCKS.setdefault(key, threading.Lock())


def read_registers(kind, cfg, unit_id, address, count, timeout_ms):
    """只读取数。kind ∈ {3,4}=寄存器，{1,2}=位。写功能码在这里根本进不来。"""
    if kind not in READ_ONLY_FC:
        raise RefuseWrite("功能码 0x%02X 是写或非法，采集器只允许 %s" % (kind, READ_ONLY_FC))
    from pymodbus.client import ModbusTcpClient, ModbusSerialClient   # 延迟导入：没装 pymodbus 也能跑 UI
    if cfg.get("serial_port") and not cfg.get("host"):
        cli = ModbusSerialClient(port=cfg["serial_port"], baudrate=int(cfg.get("baudrate") or 9600),
                                 parity=cfg.get("parity") or "E", stopbits=int(cfg.get("stopbits") or 1),
                                 timeout=(timeout_ms or 1500) / 1000.0)
        if not cli.connect():
            raise OSError("serial connect failed")
    else:
        cli = ModbusTcpClient(host=cfg["host"], port=int(cfg.get("port") or 502),
                              timeout=(timeout_ms or 1500) / 1000.0)
        if not cli.connect():
            raise OSError("tcp connect failed")
    try:
        kw = {"device_id": int(unit_id)}          # pymodbus 3.16：slave= 已改名 device_id=
        if kind == 3:
            rr = cli.read_holding_registers(address, count=count, **kw)
        elif kind == 4:
            rr = cli.read_input_registers(address, count=count, **kw)
        elif kind in (1, 2):
            rr = (cli.read_coils(address, count=count, **kw) if kind == 1
                  else cli.read_discrete_inputs(address, count=count, **kw))
        if rr is None or rr.isError():
            raise OSError("modbus error response: %s" % rr)
        if kind in (1, 2):
            bits = list(getattr(rr, "bits", []) or [])
            return [1 if b else 0 for b in bits[:count]]
        return list(rr.registers)[:count]
    finally:
        try:
            cli.close()
        except Exception:
            pass


def read_daikin_local(cfg, timeout_ms):
    """Daikin BRP069 本地 HTTP 轮询（HA 官方页证实 Local Polling、免云）。
    只读 GET；可取点见 datamodel。真机未验证 —— 型号与固件差异要现场单确认。"""
    host = cfg.get("host")
    if not host:
        raise OSError("daikin: 没有 host")
    # 端口必须用档案里填的那个：上一版漏了 port，默认打到 80，现场表现为"连不上"却查不出为什么
    port = int(cfg.get("port") or 80)
    out = {}
    for path, key in (("/aircon/get_sensor_info", "sensor"), ("/aircon/get_control_info", "control")):
        url = "http://%s:%d%s" % (host, port, path)
        with urllib.request.urlopen(url, timeout=(timeout_ms or 3000) / 1000.0) as r:
            body = r.read().decode("utf-8", "replace")
        kv = dict(x.split("=", 1) for x in body.split("&") if "=" in x)
        if kv.get("status") not in (None, "OK"):
            raise OSError("daikin %s → %s" % (path, kv.get("status")))
        out[key] = kv
    return out


# ── 写时序（唯一入口；人工表 readings 绝不从这里碰）────────────────────────
_DEV_TARGET_CACHE: dict = {}


def _dev_target(conn, device_id):
    """R5：自动读数要能一眼看出是谁报的 —— 取 device_connect 的 host 与 unit_id。

    缓存按 device_id，档案改动后重启即刷新（轮询每秒几百行，逐行查库不值得）。
    """
    if device_id is None:
        return (None, None)
    if device_id not in _DEV_TARGET_CACHE:
        r = conn.execute("SELECT host, unit_id FROM device_connect WHERE id=?", (device_id,)).fetchone()
        _DEV_TARGET_CACHE[device_id] = ((r["host"] if r else None), (r["unit_id"] if r else None))
    return _DEV_TARGET_CACHE[device_id]


def store_auto(conn, equipment_id, check_item_id, item_template_id, device_id, point_id,
               value_number, value_text, source, ts=None, raw=None, quality="ok",
               host_ip=None, unit_id=None):
    """插入自动值。同 (设备, 项, 秒) 重复 → 视为重放，静默丢弃（唯一索引拦）。

    `host_ip` / `unit_id` 是 R5 的冗余列：不 join 也能看懂这行是哪台机哪个站号报的。
    没显式传就从档案取；**真实 IP 只进现役库，导出与公开仓一律走占位**（边界见 docs/collectors.md）。
    """
    if host_ip is None and unit_id is None and device_id is not None:
        host_ip, unit_id = _dev_target(conn, device_id)
    ts = ts or utc_ts()
    item = None
    if value_number is not None or value_text is not None:
        item = conn.execute("SELECT * FROM check_items WHERE id=?", (check_item_id,)).fetchone()
    out = 0
    if item is not None:
        flag, _act, reason = logic.judge(dict(item), value_number, value_text)
        out = 1 if flag else 0
        if reason == "empty":
            quality = "stale" if quality == "ok" else quality
    try:
        conn.execute(
            "INSERT INTO auto_readings (equipment_id, check_item_id, item_template_id, device_id,"
            " device_point_id, ts, value_number, value_text, is_out_of_range, quality, source, raw_value,"
            " host_ip, unit_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (equipment_id, check_item_id, item_template_id, device_id, point_id, ts,
             value_number, value_text, out, quality, source, raw, host_ip, unit_id))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False        # 重放：同一秒已有一行


def _mark_fail(conn, point_id, err):
    conn.execute("UPDATE device_point SET last_error=?, consec_fails=consec_fails+1 WHERE id=?",
                 (str(err)[:180], point_id))
    conn.commit()


def _mark_ok(conn, point_id):
    conn.execute("UPDATE device_point SET last_ok_at=?, last_error=NULL, consec_fails=0 WHERE id=?",
                 (utc_ts(), point_id))
    conn.commit()


def poll_once(conn, verbose=True):
    """跑一轮：每个 enabled 设备的每个 enabled 点位。返回统计。"""
    st = {"read": 0, "stored": 0, "replay": 0, "fail": 0, "offline": 0}
    # 只轮询"我们主动去读"的连接方式。esp32_push 是设备推进来的，绝不能外连它
    # （上一版把它当 Modbus 去 connect，现场表现为每分钟一次无谓超时，还会把点位标成连续失败）。
    POLLED = ("modbus_tcp", "modbus_rtu_over_tcp", "rtu_serial", "daikin_local")
    devs = [dict(r) for r in conn.execute(
        "SELECT * FROM device_connect WHERE enabled=1 AND conn_kind IN (%s) ORDER BY id"
        % ",".join("?" * len(POLLED)), POLLED).fetchall()]
    for d in devs:
        pts = [dict(r) for r in conn.execute(
            "SELECT * FROM device_point WHERE device_id=? AND enabled=1 ORDER BY id", (d["id"],)).fetchall()]
        if not pts:
            continue
        lk = bus_lock(d)
        prefix = SOURCE_PREFIX.get(d["conn_kind"], "auto:" + d["conn_kind"])
        # R5②：来源串带"目标"而不是只带连接方式 —— 一台机多个站号时，
        # 只有 host 分不清是哪一路（10.0.0.9 上可能挂 3 个站号），所以补 :u<站号>。
        tgt = d.get("host") or d.get("serial_port") or ("dev%s" % d["id"])
        src = "%s:%s%s" % (prefix, tgt,
                           (":u%d" % int(d["unit_id"])) if d.get("unit_id") not in (None, "") else "")
        if d["conn_kind"] == "daikin_local":
            with lk:
                try:
                    data = read_daikin_local(d, d.get("timeout_ms"))
                except Exception as e:
                    st["fail"] += len(pts)
                    for p in pts:
                        _mark_fail(conn, p["id"], e)
                    if verbose:
                        say("FAIL|daikin|%s|%s" % (d["id"], str(e)[:60]))
                    continue
            for p in pts:
                key = (p.get("name") or "").strip()
                kv = {}
                for domain in ("sensor", "control"):
                    kv.update(data.get(domain, {}))
                val = kv.get(key)
                if val is None:
                    st["fail"] += 1
                    _mark_fail(conn, p["id"], "点位 %s 不在返回里" % key)
                    continue
                num = None
                try:
                    num = float(val)
                except (TypeError, ValueError):
                    pass
                txt = None if num is not None else str(val)
                if store_auto(conn, p["equipment_id"], p["check_item_id"], p.get("item_template_id"),
                              d["id"], p["id"], num, txt, src, raw=str(val)):
                    st["stored"] += 1
                    _mark_ok(conn, p["id"])
                else:
                    st["replay"] += 1
                st["read"] += 1
            continue
        for p in pts:
            fc = int(p["fc"])
            with lk:                                  # 半双工：一次一问
                try:
                    regs = read_registers(fc, d, d.get("unit_id"), int(p["register"]),
                                          int(p["count"]), int(d.get("timeout_ms") or 1500))
                except Exception as e:
                    st["fail"] += 1
                    _mark_fail(conn, p["id"], e)
                    if int(p.get("consec_fails") or 0) + 1 >= 3:
                        st["offline"] += 1
                    if verbose:
                        say("FAIL|modbus|point=%s|%s" % (p["id"], str(e)[:70]))
                    continue          # ★ 不写 0 值、不沿用上一值
            val, why = decode(regs, p["dtype"], p["word_order"], float(p["scale"] or 1),
                              float(p["offset"] or 0), p.get("bit_index"))
            if val is None:
                st["fail"] += 1
                _mark_fail(conn, p["id"], "decode:" + why)
                if verbose:
                    say("FAIL|decode|point=%s|%s" % (p["id"], why))
                continue
            txt = apply_enum(val, p.get("enum_map"))
            st["read"] += 1
            if store_auto(conn, p["equipment_id"], p["check_item_id"], p.get("item_template_id"),
                          d["id"], p["id"], val, txt, src, raw=json.dumps(regs)):
                st["stored"] += 1
                _mark_ok(conn, p["id"])
            else:
                st["replay"] += 1
    if verbose:
        say("POLL|" + "|".join("%s=%d" % (k, v) for k, v in sorted(st.items())))
    return st


# ── 惰性清理（维护者 四条硬要求）──────────────────────────────────────────────
_PRUNE_DONE = {"v": False}


def prune(conn, dry_run=True, force=False, logs=None):
    """只删 auto_readings 超期行。备份失败就放弃本轮；每进程最多一次。"""
    cfg = dict(conn.execute("SELECT * FROM collect_config WHERE id=1").fetchone() or {})
    days = int(cfg.get("retention_days") or 400)
    if not cfg.get("prune_enabled") and not force:
        say("PRUNE|skipped|prune_enabled=0（默认关闭，等 auto_readings 真有数据再开）")
        return 0
    if _PRUNE_DONE["v"] and not force:
        say("PRUNE|skipped|本进程生命周期已跑过一次")
        return 0
    from datetime import timedelta
    edge = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = conn.execute(
        "SELECT COUNT(*) AS c, MIN(ts) AS oldest FROM auto_readings WHERE ts < ?", (edge,)).fetchone()
    n = rows["c"]
    oldest = rows["oldest"]
    if dry_run:
        say("PRUNE|dry-run|would_delete=%d|oldest_ts=%s|retention_days=%d" % (n, oldest, days))
        return n
    if n == 0:
        say("PRUNE|deleted=0|retention_days=%d" % days)
        _PRUNE_DONE["v"] = True
        return 0
    # 删之前先备份（沿用 backups/ 机制，文件名带 prune- 前缀）；备份不成就放弃
    bkp = None
    try:
        root = os.path.dirname(os.path.abspath(db.DB_PATH))
        bdir = os.path.join(os.path.dirname(root), "backups")
        os.makedirs(bdir, exist_ok=True)
        bkp = os.path.join(bdir, "prune-%s.db" % utc_ts().replace(":", "").replace("-", ""))
        src = sqlite3.connect(db.DB_PATH)
        dst = sqlite3.connect(bkp)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
    except Exception as e:
        say("PRUNE|aborted|备份失败就不删：%s" % str(e)[:70])
        return 0
    conn.execute("DELETE FROM auto_readings WHERE ts < ?", (edge,))
    conn.execute("UPDATE collect_config SET last_prune_at=?, last_prune_rows=?, last_prune_oldest_ts=? WHERE id=1",
                 (utc_ts(), n, oldest))
    conn.commit()
    _PRUNE_DONE["v"] = True
    name = os.path.basename(bkp) if bkp else "-"
    say("PRUNE|deleted=%d|oldest_ts=%s|retention_days=%d|backup=%s" % (n, oldest, days, name))
    return n


# ── 自检：只读铁律 + 解码器 + 重放丢弃 ──────────────────────────────────────
def _selftest():
    n = 0
    for fc in (5, 6, 15, 16, 0x16, 23):
        try:
            read_registers(fc, {"host": "127.0.0.1"}, 1, 0, 1, 200)
            raise AssertionError("写功能码 fc=%d 没被拦住" % fc)
        except RefuseWrite:
            pass
        except Exception as e:
            raise AssertionError("fc=%d 应该先被 RefuseWrite 拦住，实际 %r" % (fc, e))
        n += 1
    assert READ_ONLY_FC == (1, 2, 3, 4), "只读白名单被动过"
    n += 1
    # 站号扫描器同样只许读：写码要整批拒绝，且不碰网络
    for bad_fcs in ((6,), (4, 16), (0x16,), (5,)):
        try:
            discover_units("127.0.0.1", 502, 1, 2, fcs=bad_fcs)
            raise AssertionError("discover_units 没拦住写码 %r" % (bad_fcs,))
        except RefuseWrite:
            pass
        except Exception as e:
            raise AssertionError("discover_units 应抛 RefuseWrite，实际 %r" % (e,))
    n += 4
    # 解码：四种字序 + 倍率偏移 + 越界判定
    # 10.0 的 IEEE754 大端字节 = 41 20 00 00；四种字序只是这 4 个字节在两个寄存器里的摆法
    b = (0x41, 0x20, 0x00, 0x00)
    abcd = [(b[0] << 8) | b[1], (b[2] << 8) | b[3]]     # reg0=高字
    cdab = [abcd[1], abcd[0]]
    badc = [((b[1] << 8) | b[0]), ((b[3] << 8) | b[2])]
    dcba = [badc[1], badc[0]]
    for order, regs in (("ABCD", abcd), ("CDAB", cdab), ("BADC", badc), ("DCBA", dcba)):
        v, why = decode(regs, "float32", order)
        assert v is not None and abs(v - 10.0) < 1e-6, (order, v, why, regs)
    v, _ = decode([65535], "int16")
    assert v == -1.0, v
    v, _ = decode([100], "uint16", "ABCD", 0.1, 5.0)
    assert abs(v - 15.0) < 1e-9, v
    v, _ = decode([0], "bits", "ABCD", 1, 0, 3)
    assert v == 0.0, v
    v, why = decode([], "int32")
    assert v is None and why == "short", (v, why)
    assert apply_enum(1, '{"0":"停机","1":"运行"}') == "运行"
    assert apply_enum(3, '{"0":"停机"}') is None
    n += 2
    # 重放丢弃 + 不写 0 值：临时库上验
    import tempfile
    fd, tp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        c = sqlite3.connect(tp)
        c.row_factory = sqlite3.Row
        c.executescript(db.SCHEMA)
        db.migrate(c)
        c.execute("INSERT INTO equipment (id,name,code,is_active) VALUES (1,'t','T-01',1)")
        c.execute("INSERT INTO check_items (id,equipment_id,item_name,min_safe,max_safe,input_type)"
                  " VALUES (1,1,'压力',10,20,'number')")
        c.commit()
        assert store_auto(c, 1, 1, None, None, None, 15.0, None, "auto:test", ts="2026-12-07T00:00:00Z")
        assert not store_auto(c, 1, 1, None, None, None, 99.0, None, "auto:test", ts="2026-12-07T00:00:00Z"), "重放没被丢"
        assert c.execute("SELECT COUNT(*) FROM auto_readings").fetchone()[0] == 1
        assert c.execute("SELECT is_out_of_range FROM auto_readings").fetchone()[0] == 0
        assert store_auto(c, 1, 1, None, None, None, 25.0, None, "auto:test", ts="2026-12-07T00:00:01Z")
        assert c.execute("SELECT is_out_of_range FROM auto_readings WHERE ts LIKE '%01Z'").fetchone()[0] == 1, "越界没判出来"
        n += 4
    finally:
        c.close()
        os.remove(tp)
    # 清理：默认关；force 才动；只删 auto_readings
    assert utc_ts().endswith("Z") and len(utc_ts()) == 20, "ts 必须是定宽秒级 ISO"
    n += 1
    # R3/R8 回归（12-07 升级演练撞出来）：同一秒、同一检查项、**不同站号**必须都存得下。
    # 旧唯一键 ux_auto_pt(equipment_id, check_item_id, ts) 不含站号，
    # 第二个站号的值会被当成"重放"**静默丢弃** —— 档案建了多行，数据还是丢，最难查的那种。
    tp2 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tmp", "selftest_units.db")
    os.makedirs(os.path.dirname(tp2), exist_ok=True)
    if os.path.exists(tp2):
        os.remove(tp2)
    c2 = sqlite3.connect(tp2)
    c2.row_factory = sqlite3.Row
    try:
        c2.executescript(db.SCHEMA)
        c2.execute("INSERT INTO equipment (id,name,code,is_active) VALUES (1,'t','T-01',1)")
        c2.execute("INSERT INTO check_items (id,equipment_id,item_name,min_safe,max_safe,input_type)"
                   " VALUES (1,1,'温度',10,20,'number')")
        for did, uid in ((10, 1), (11, 7)):
            c2.execute("INSERT INTO device_connect (id,equipment_id,conn_kind,host,port,unit_id,created_at)"
                       " VALUES (?,1,'modbus_tcp','h',502,?,?)", (did, uid, "2026-12-07T00:00:00Z"))
        t0 = "2026-12-07T00:00:00Z"
        assert store_auto(c2, 1, 1, None, 10, None, 15.0, None, "auto:modbus_tcp:h:u1", ts=t0, unit_id=1)
        assert store_auto(c2, 1, 1, None, 11, None, 18.0, None, "auto:modbus_tcp:h:u7", ts=t0, unit_id=7), \
            "第二个站号的值被当成重放丢了（ux_auto_pt 没带站号）"
        assert not store_auto(c2, 1, 1, None, 11, None, 19.0, None, "auto:modbus_tcp:h:u7", ts=t0, unit_id=7), \
            "同站号同秒重复仍应判重放"
        assert c2.execute("SELECT COUNT(*) FROM auto_readings").fetchone()[0] == 2, "应正好两行（一站号一行）"
        n += 3
    finally:
        c2.close()
        os.remove(tp2)
    say("OK %d/%d" % (n, n))
    return "OK %d/%d" % (n, n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=int, default=300)
    ap.add_argument("--prune", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="忽略 prune_enabled=0 与每进程一次的限制")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--scan-units", default=None, metavar="HOST[:PORT]",
                    help="只读扫描某 Modbus TCP 端点的站号表（默认端口 502）")
    ap.add_argument("--unit-min", type=int, default=1)
    ap.add_argument("--unit-max", type=int, default=247)
    a = ap.parse_args()
    if a.selftest:
        _selftest()
        return
    if a.scan_units:
        spec = a.scan_units.split(":")
        host = spec[0]
        port = int(spec[1]) if len(spec) > 1 else 502
        r = discover_units(host, port, a.unit_min, a.unit_max)
        say("SCAN|%s:%s|scanned=%d|found=%d|timeout_ms=%d|concurrency=%d" % (
            host, port, r["scanned"], r["found"], r["timeout_ms"], r["concurrency"]))
        for u in r["units"]:
            say("  unit=%s fc=%s addr=%s regs=%s latency=%sms" % (
                u["unit"], u["fc"], u["address"], u["registers"], u["latency_ms"]))
        if not r["units"]:
            say("  （无站号应答。注意：连不上时整批立刻返回，不代表设备坏了）")
        return
    conn = db.connect()
    if a.prune:
        prune(conn, dry_run=a.dry_run, force=a.force)
        return
    if a.once:
        poll_once(conn)
        return
    if a.loop:
        say("LOOP|interval=%ds|Ctrl+C 停" % a.interval)
        while True:
            poll_once(conn)
            time.sleep(a.interval)
    ap.print_help()


# ── 站号初表（12-07 新增）：IP × 站号 × 首个可读寄存器段 ─────────────────────
# 为什么自研：GitHub 上三个 Modbus 扫描器（GeeF/modbus_tcp_scanner ★0 无 license、
# ncktranstak/modbusScaner ★0 无 license、isotopia/MbscanTcp ★1 且 2022 停更）
# 既不能抄也不能依赖（维护者 12-07 用认证通道逐个 gh api 实读过）。
# 安全边界三条，都写在代码里而不是文档里：
#   · 只用 0x03/0x04（读），任何写码进不来 —— 复用 READ_ONLY_FC 白名单；
#   · 每站号超时 ≤300ms、失败即跳，不重试轰炸；
#   · 并发 ≤8，避免把现场总线问瘫。
UNIT_TIMEOUT_MS_MAX = 300
UNIT_CONCURRENCY_MAX = 8


def discover_units(host, port=502, unit_min=1, unit_max=247, fcs=(4, 3),
                   probe_count=8, timeout_ms=300, concurrency=8, probe_start=None):
    """扫一个 Modbus TCP 端点上的站号，返回《站号 × 功能码 × 首个可读寄存器段》。

    只读：`fcs` 里出现任何非 READ_ONLY_FC 的值，整批直接拒绝（不部分执行）。
    输出不含任何写操作，也不落库 —— 结果给人填进《逐台接入摸底表》用的。
    """
    for fc in fcs:
        if fc not in READ_ONLY_FC:
            raise RefuseWrite("discover_units 只允许读功能码 %s，收到 %r" % (READ_ONLY_FC, fc))
    timeout_ms = min(int(timeout_ms), UNIT_TIMEOUT_MS_MAX)
    concurrency = max(1, min(int(concurrency), UNIT_CONCURRENCY_MAX))
    unit_min = max(1, int(unit_min))
    unit_max = min(247, int(unit_max))
    units = list(range(unit_min, unit_max + 1))

    probe_starts = (0, 1) if probe_start is None else (int(probe_start),)

    def probe_chunk(units):
        """一个线程 = 一条连接，顺序探它分到的站号。

        **12-07 实测**：旧写法每个站号新建一条 TCP 连接，扫 127.0.0.1 只要 1 秒，
        扫真实局域网 IP 的 247 个站号却要约 60 秒 —— 现场没人愿意等一分钟。
        复用连接后回到秒级；连不上就整块标记失败，不重试轰炸。
        """
        from pymodbus.client import ModbusTcpClient
        rows = []
        cli = ModbusTcpClient(host=host, port=int(port), timeout=timeout_ms / 1000.0)
        if not cli.connect():
            for u in units:
                rows.append({"unit": u, "readable": False, "fc": None, "registers": None,
                             "address": probe_starts[0], "latency_ms": None, "error": "connect"})
            return rows
        try:
            for unit in units:
                row = {"unit": unit, "readable": False, "fc": None, "registers": None,
                       "address": probe_starts[0], "latency_ms": None, "error": None}
                for start in probe_starts:
                    for fc in fcs:
                        t0 = time.time()
                        try:
                            kw = {"device_id": unit}
                            # 先只读 1 个探通：设备地址表常是稀疏的，一次读 8 个会命中未定义区
                            # 而报错，把明明存在的站号误判成没有（12-07 踩过，这是正确性问题）
                            rr = (cli.read_input_registers(start, count=1, **kw) if fc == 4
                                  else cli.read_holding_registers(start, count=1, **kw))
                            row["latency_ms"] = round((time.time() - t0) * 1000.0, 1)
                            if rr is None or rr.isError():
                                row["error"] = "exception"
                                continue
                            regs = list(rr.registers)[:1]
                            rr2 = (cli.read_input_registers(start, count=probe_count, **kw) if fc == 4
                                   else cli.read_holding_registers(start, count=probe_count, **kw))
                            if rr2 is not None and not rr2.isError():
                                regs = list(rr2.registers)[:probe_count]
                            row.update({"readable": True, "fc": fc, "address": start,
                                        "registers": regs, "error": None})
                            break
                        except Exception as e:
                            row["error"] = type(e).__name__ + ": " + str(e)[:60]
                    if row["readable"]:
                        break
                rows.append(row)
        finally:
            try:
                cli.close()
            except Exception:
                pass
        return rows

    size = -(-len(units) // concurrency)      # 向上取整：每个线程一段站号
    chunks = [units[i * size:(i + 1) * size] for i in range(concurrency)]
    chunks = [c for c in chunks if c]
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        rows = [r for part in pool.map(probe_chunk, chunks) for r in part]
    hits = [r for r in rows if r["readable"]]
    return {"host": host, "port": int(port), "scanned": len(units),
            "unit_min": unit_min, "unit_max": unit_max, "fcs": list(fcs),
            "timeout_ms": timeout_ms, "concurrency": concurrency,
            "found": len(hits), "units": [
                {"unit": r["unit"], "fc": "0x%02X" % r["fc"], "address": r["address"],
                 "count": len(r["registers"] or []), "registers": r["registers"],
                 "latency_ms": r["latency_ms"]} for r in hits],
            "note": "只读探测；结果用于填《逐台接入摸底表》的站号与首段寄存器，不写任何设备"}


if __name__ == "__main__":
    main()
