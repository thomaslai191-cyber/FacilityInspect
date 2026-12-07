"""内部工单（维护者 12-04 追加口径）—— 监听地址与端口不许写死。

解析优先级（高 → 低）：
  1) 命令行 --host/--port
  2) 环境变量 PLANT_HOST / PLANT_PORT
  3) 运行位置同级的 config.ini（[server] host / port）—— 首启没有就自动生成一份
  4) 默认 0.0.0.0:8090

端口被占时自动顺延：port, port+1 … 最多试 PORT_TRIES(=5) 个，并把最终地址同时打到
控制台与 logs/startup.txt —— 别让下属对着黑框猜自己连哪个端口。
"""
import configparser
import os
import socket
import sys

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8090
PORT_TRIES = 5
CFG_NAME = "config.ini"


def base_dir() -> str:
    """exe（或源码）所在目录：config.ini 与 data/ 都放这里。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def ensure_config(dirpath: str) -> tuple[str, bool]:
    """返回 (config.ini 路径, 是否本次新建)。首启生成默认配置，厂务改文件就能换端口。"""
    p = os.path.join(dirpath, CFG_NAME)
    if os.path.exists(p):
        return p, False
    cp = configparser.ConfigParser()
    cp["server"] = {"host": DEFAULT_HOST, "port": str(DEFAULT_PORT)}
    cp["comment"] = {
        "说明": "改这里就能换监听地址与端口；优先级 命令行 > 环境变量 PLANT_HOST/PLANT_PORT > 本文件 > 默认 0.0.0.0:8090",
        "端口被占": "程序会自动往后试 5 个端口（8090→8091…），实际生效值看启动横幅与 logs/startup.txt",
    }
    try:
        with open(p, "w", encoding="utf-8") as f:
            cp.write(f)
        return p, True
    except OSError:                            # 只读介质/权限不足：不阻塞启动，走环境变量或默认值
        return p, False


def _from_file(p: str) -> dict:
    if not os.path.exists(p):
        return {}
    cp = configparser.ConfigParser()
    try:
        cp.read(p, encoding="utf-8")
    except Exception:
        return {}
    out = {}
    if cp.has_section("server"):
        for k in ("host", "port"):
            v = cp.get("server", k, fallback="").strip()
            if v:
                out[k] = v
    return out


def resolve(argv_port=None, argv_host=None) -> dict:
    """按四级优先级取值；返回 {host, port, source, config_path, config_created}。"""
    cfg_path, created = ensure_config(base_dir())
    file_v = _from_file(cfg_path)

    def pick(field, argv, env, default):
        if argv not in (None, ""):
            return argv, "命令行 --" + field
        if os.environ.get(env):
            return os.environ[env], "环境变量 " + env
        if file_v.get(field):
            return file_v[field], CFG_NAME + " [server] " + field
        return default, "内置默认值"

    host, hs = pick("host", argv_host, "PLANT_HOST", DEFAULT_HOST)
    port, ps = pick("port", argv_port, "PLANT_PORT", DEFAULT_PORT)
    try:
        port = int(str(port))
    except ValueError:
        print(f"[配置] {ps} 给的端口 {port!r} 不是数字，改用默认 {DEFAULT_PORT}")
        port, ps = DEFAULT_PORT, f"内置默认值（{CFG_NAME} 里的值无效）"
    return {"host": str(host), "port": port, "source": {"host": hs, "port": ps},
            "config_path": cfg_path, "config_created": created}


def port_busy(host: str, port: int) -> bool:
    """端口是否已被占。**Windows 上 bind 探测不可靠**（12-04 实测：uvicorn 已占 0.0.0.0:8090，
    再 bind 127.0.0.1:8090 仍然成功 → 会误判空闲、顺延逻辑形同虚设）。
    改成两步：connect 成功 = 一定有人在听；connect 不通再 bind 一次，绑不上才算占用。
    """
    probe_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.6)
        try:
            s.connect((probe_host, port))
            return True                       # 连得上 = 有监听
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s2:
        s2.settimeout(0.6)
        try:
            s2.bind((probe_host, port))
            return False
        except OSError:
            return True


def pick_free_port(host: str, port: int, tries: int = PORT_TRIES) -> tuple[int, list]:
    """从 port 起顺延试 tries 个；返回 (最终端口, 尝试记录)。全被占则返回最后一个尝试值让上层报错。"""
    log = []
    for i in range(tries):
        cand = port + i
        busy = port_busy(host, cand)
        log.append(f"{cand}:{'占用' if busy else '空闲'}")
        if not busy:
            return cand, log
    return port + tries - 1, log


def lan_ip() -> str:
    """本机在局域网里的 IPv4（不真发包，靠路由表推断）。取不到就返回 127.0.0.1。"""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            try:
                return socket.gethostbyname(socket.gethostname())
            except OSError:
                return "127.0.0.1"


def banner(host: str, port: int, data_dir: str, cfg: dict, tries_log: list,
           backup=None, backup_warn=None) -> str:
    shown = "127.0.0.1" if host in ("0.0.0.0", "") else host
    lines = [
        "=" * 62,
        f"[监听] {host}:{port}    本机 http://{shown}:{port}/entry",
        f"[手机] 车间同网段打开  http://{lan_ip()}:{port}/entry   （IP 是启动时实测的，换网络会打印新值）",
        f"[数据] {data_dir}   ← 资料自动存这里，整个文件夹拷走就是备份",
        f"[配置] {cfg['config_path']}" + ("   （本次首启自动生成）" if cfg.get("config_created") else ""),
        f"[来源] host={cfg['source']['host']} | port={cfg['source']['port']}",
    ]
    # R9.2：让厂里 IT 在启动窗口就看到"今天有没有备份"，而不是出事以后才发现没有
    # "已有" 也是真值，必须先分出来，否则横幅会说"今日已自动备份：已有"这种半截话（12-07 实测）
    if backup == "已有":
        lines.append("[备份] 今日已有备份（daily-*），本次未重复创建")
    elif backup:
        lines.append(f"[备份] 今日已自动备份：{backup}（滚动保留最近 30 份 daily-*）")
    if backup_warn:
        lines.append(f"[备份] ⚠ 自动备份失败（不影响使用，但请尽快手工备份）：{backup_warn}")
    if tries_log and not tries_log[-1].endswith("空闲"):
        lines.append(f"[端口] 顺延记录：{', '.join(tries_log)}")
    elif len(tries_log) > 1:
        lines.append(f"[端口] 默认端口被占，已顺延 → {', '.join(tries_log)}")
    lines.append("=" * 62)
    return "\n".join(lines)


def write_startup_log(logs_dir: str, text: str) -> str:
    os.makedirs(logs_dir, exist_ok=True)
    p = os.path.join(logs_dir, "startup.txt")
    with open(p, "a", encoding="utf-8") as f:
        f.write(text + "\n")
    return p
