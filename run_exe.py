"""内部工单 需求 A —— exe 入口（PyInstaller --onefile 打这个文件）。

为什么单独一个入口而不是直接 `uvicorn app:app`：
  · 双击场景没有命令行，但端口/地址**不许写死**：解析顺序 命令行 → 环境变量 → config.ini → 默认
  · 端口被占要自动顺延（8090→8091→…，最多 5 个），并把最终地址同时打到控制台和 logs/startup.txt
  · 要打印「给别人用的地址」（S 方案：一台服务器 + 其他设备用浏览器访问它的 IP）与数据文件夹实际路径
  · 出错不能让窗口一闪而过

可选开关：
  --host / --port        覆盖监听地址（优先级最高）
  --data-dir             覆盖数据目录（等价于环境变量 PLANT_DATA_DIR）
  --autostart            在 Windows「启动」文件夹放一个 .vbs，开机自动起服务器（免提权；不建计划任务）
  --no-autostart         撤销上面那个 .vbs
  --print-autostart      只打印会写什么、不真写（给验收和不想动系统的机器用）
"""
import argparse
import os
import sys


def _startup_folder() -> str:
    appdata = os.environ.get("APPDATA") or ""
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup")


def autostart_script(exe_path: str, write: bool = True) -> dict:
    """生成/写入开机自启 .vbs。用启动文件夹而不是计划任务：后者在这台机上 Access denied（12-03 实测）。"""
    target = os.path.join(_startup_folder(), "FacilityInspect.vbs")
    body = (
        "' FacilityInspect autostart (内部工单)\r\n"
        "' To undo: delete this file, or run  FacilityInspect.exe --no-autostart\r\n"
        "Set sh = CreateObject(\"WScript.Shell\")\r\n"
        "sh.CurrentDirectory = \"" + os.path.dirname(exe_path) + "\"\r\n"
        "sh.Exec \"\"" + exe_path + "\"\"\r\n"
    )
    # 注：路径里的反斜杠**不能**再转义——VBScript 字符串不处理 \ 转义，
    # 写成 D:\\FacilityInspect 反而变成一个不存在的双斜杠路径（12-04 自测发现）。
    out = {"path": target, "body": body, "written": False, "removed": False}
    if not write:
        return out
    if os.path.isdir(_startup_folder()):
        # VBS 用 ASCII 写：Script Host 按本机 ANSI 代码页读文件，中文注释在 cp1252 机器上会乱码
        with open(target, "w", encoding="ascii", errors="replace") as f:
            f.write(body)
        out["written"] = True
    else:
        out["error"] = "找不到启动文件夹，请手工把下面内容存成 .vbs 放进 shell:startup"
    return out


def remove_autostart() -> dict:
    target = os.path.join(_startup_folder(), "FacilityInspect.vbs")
    if os.path.exists(target):
        os.remove(target)
        return {"path": target, "removed": True}
    return {"path": target, "removed": False, "note": "本来就没有"}


def main() -> int:
    ap = argparse.ArgumentParser(description="FacilityInspect 厂务点检服务器")
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--autostart", action="store_true")
    ap.add_argument("--no-autostart", action="store_true")
    ap.add_argument("--print-autostart", action="store_true")
    a = ap.parse_args()

    import boot
    import netconfig as nc

    if a.data_dir:
        os.environ["PLANT_DATA_DIR"] = a.data_dir

    if a.no_autostart:
        r = remove_autostart()
        boot.safe_print("[自启] 已撤销：" + r["path"] if r.get("removed") else "[自启] 无需撤销：" + r["path"])
        return 0
    if a.print_autostart or a.autostart:
        exe = getattr(sys, "executable", None) or ("python " + " ".join(sys.argv))
        r = autostart_script(exe, write=bool(a.autostart))
        boot.safe_print("[自启] 目标文件 = " + r["path"] + ("   已写入" if r["written"] else "   （本次未写入）"))
        boot.safe_print(r["body"])
        if a.print_autostart or not r["written"]:
            boot.safe_print("[自启] 说明：写的是 Windows 启动文件夹（免提权）。"
                            "本机是开发机，已有一个演示实例在跑，所以默认不装；要装就跑 --autostart。")
            return 0

    import uvicorn
    from app import app
    import db

    cfg = nc.resolve(a.port, a.host)
    port, tries = nc.pick_free_port(cfg["host"], cfg["port"])
    # 读 boot.startup() 留下的结果（app.py 导入时已经跑过一次，绝不能在这里再调）
    _st = getattr(boot, "LAST", {}) or {}
    text = nc.banner(cfg["host"], port, db.DATA_DIR, cfg, tries,
                     backup=_st.get("backup"), backup_warn=_st.get("backup_warn"))
    for line in text.split("\n"):
        boot.safe_print(line)
    log_path = nc.write_startup_log(os.path.join(db.DATA_DIR, "logs"), text)
    boot.safe_print("[日志] 本次启动记录追加到 " + log_path)
    if cfg["config_created"]:
        boot.safe_print(f"[配置] 首启已生成 {cfg['config_path']}（改里面 host/port 即可，不用记命令行）")

    try:
        uvicorn.run(app, host=cfg["host"], port=port, log_level="info")
    except Exception as exc:
        boot.safe_print("[启动失败] " + type(exc).__name__ + ": " + str(exc))
        input("按回车关闭本窗口…")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
