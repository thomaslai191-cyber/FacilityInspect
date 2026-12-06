"""内部工单 需求 A —— 数据目录自动落位（Thomas 说的「Folder 资料自动存」）。

解析顺序（第一个命中的就用，并在启动时打印出来）：
  1) 环境变量 PLANT_DATA_DIR          —— 高级用法/多实例，显式指定优先
  2) 可执行文件同级的 data/ 文件夹     —— 双击 exe 的场景：整个文件夹拷走 = 备份/搬家
     （源码运行时 = 项目目录下的 data/，与 12-03 交付版行为一致，不动现有演示库）
  3) %LOCALAPPDATA%\\FacilityInspect\\data —— 前两条都不可写时的兜底（例如 exe 被放进 Program Files）

首启自动建 data/ backups/ logs/ 三个子目录；库不存在时 seed 一次（seed 是幂等的 upsert）。
"""
import os
import sys

APP_NAME = "FacilityInspect"


def _frozen_dir() -> str | None:
    """PyInstaller/zipapp 打包后取 exe 所在目录；源码运行返回 None。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return None


def project_dir() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def local_appdata() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
    return os.path.join(base, APP_NAME, "data")


def resolve_data_dir() -> tuple[str, str]:
    """返回 (数据目录, 命中理由)。"""
    env = (os.environ.get("PLANT_DATA_DIR") or "").strip()
    if env:
        return os.path.abspath(env), "环境变量 PLANT_DATA_DIR"
    exedir = _frozen_dir()
    if exedir:
        cand = os.path.join(exedir, "data")
        if _usable(os.path.dirname(cand)):
            return cand, "exe 同级 data/（拷走整个文件夹即完成备份）"
        return local_appdata(), "exe 同级目录不可写 → 回落 %LOCALAPPDATA%"
    return os.path.join(project_dir(), "data"), "源码运行：项目目录 data/"


def _usable(path: str) -> bool:
    """能建目录才算可用（只读介质/权限不足时不要硬试）。"""
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".write-probe")
        with open(probe, "w") as f:
            f.write("1")
        os.remove(probe)
        return True
    except OSError:
        return False


def ensure_layout(root: str) -> dict:
    """建 data/ backups/ logs/ 三个子目录，返回绝对路径。"""
    out = {}
    for sub in ("", "backups", "logs"):
        p = os.path.join(root, sub) if sub else root
        os.makedirs(p, exist_ok=True)
        out[sub or "data"] = p
    return out


def db_path(root: str) -> str:
    return os.path.join(root, "plant.db")


def startup_lines(root: str, reason: str, created: dict, seeded: bool, db_file: str | None = None) -> list:
    lines = [
        f"[数据目录] {root}   （依据：{reason}）",
        f"[子目录] data={created['data']} | backups={created['backups']} | logs={created['logs']}",
        f"[数据库] {db_file or db_path(root)}" + ("   ← 首次启动，已自动灌入示例数据" if seeded else "   （已存在，未改动）"),
        "[搬家] 停服务后把上面这个数据目录整个拷走即可；换机器放同样位置就能接着用",
    ]
    return lines
