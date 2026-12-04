#!/usr/bin/env bash
# scripts/backup.sh —— 厂务点检 app 数据库备份
#
# 干什么：把 data/plant.db 按时间戳复制到 backups/，滚动备份只保留最近 KEEP 份（默认 30）。
#          BASELINE=1 时生成 baseline-*.db，**永不被 KEEP 清理**（出事后要回到哪一天的凭据）。
# 为什么用 SQLite 的 backup API 而不是 cp：库在服务运行中也拿得到一致快照，
#          cp 正在写的库有机会备份出损坏文件。
#
# 手动跑：  bash scripts/backup.sh
# 指定保留数：KEEP=60 bash scripts/backup.sh
# 定时每天跑一次，见本文件末尾「怎么挂 cron / Windows」三选一。

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DB="$ROOT/data/plant.db"
BK="$ROOT/backups"
LOG="$ROOT/logs/backup.log"
KEEP="${KEEP:-30}"

mkdir -p "$BK" "$ROOT/logs"
[ -f "$DB" ] || { echo "找不到数据库：$DB" >&2; exit 1; }

STAMP="$(date +%F_%H%M%S)"
# BASELINE=1 → 前缀 baseline-，**不参与下面的 KEEP 清理**（12-03 那次 KEEP 误删了 22:25 的两份基线）
if [ "${BASELINE:-0}" = "1" ]; then PREFIX="baseline-"; else PREFIX="plant-"; fi
OUT="$BK/${PREFIX}${STAMP}.db"

python - "$DB" "$OUT" <<'PY'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
s = sqlite3.connect(src)
d = sqlite3.connect(dst)
with s, d:
    s.backup(d)                       # 一致快照，无需停服务
bad = d.execute("PRAGMA integrity_check").fetchone()[0]
n = d.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
eq = d.execute("SELECT COUNT(*) FROM equipment").fetchone()[0]
ci = d.execute("SELECT COUNT(*) FROM check_items").fetchone()[0]
d.close(); s.close()
print("integrity=%s | readings=%d | equipment=%d | check_items=%d" % (bad, n, eq, ci))
if bad != "ok":
    sys.exit(2)
PY

# 只留最近 KEEP 份（按修改时间倒序，跳过前 KEEP 个，删其余）
# 清理范围严格限定 plant-*.db：baseline-*.db 永不淘汰
if [ "$PREFIX" = "plant-" ]; then
  ls -1t "$BK"/plant-*.db 2>/dev/null | tail -n "+$((KEEP + 1))" | while read -r old; do
    rm -f "$old" && echo "已删旧备份：$(basename "$old")"
  done
fi

NOW="$(date '+%F %T')"
echo "$NOW | backup=$OUT | 滚动份数=$(ls -1 "$BK"/plant-*.db 2>/dev/null | wc -l) | 基线份数=$(ls -1 "$BK"/baseline-*.db 2>/dev/null | wc -l)" | tee -a "$LOG"

# ---------------------------------------------------------------------------
# 怎么加进定时任务（三选一，任选其一即可）
#
# (1) cron / Git-Bash（若这台机装了 cron）：
#     crontab -e  加一行（每天 23:15 跑，日志进 logs/backup.log）：
#       15 23 * * * bash /d/tina-tools/plant-inspect/scripts/backup.sh >> /d/tina-tools/plant-inspect/logs/backup.log 2>&1
#     查是否装上：crontab -l
#
# (2) Windows 任务计划（这台机的主路；需管理员命令提示符，普通权限会 Access denied）：
#     schtasks /Create /SC DAILY /ST 23:15 /TN PlantInspectBackup ^
#       /TR "powershell.exe -NoProfile -ExecutionPolicy Bypass -Command \"bash D:\\tina-tools\\plant-inspect\\scripts\\backup.sh\"" /F
#     查：schtasks /Query /TN PlantInspectBackup /V /FO LIST
#     立刻试跑一次：schtasks /Run /TN PlantInspectBackup
#     删：schtasks /Delete /TN PlantInspectBackup /F
#
# (3) 内部工具 routine（不用管理员权限，我这边的常规做法）：
#     让 维护者 建一个每天 23:15 KL 的班，命令就是 `bash ./scripts/backup.sh`。
#
# 恢复方法（备份是完整库文件，直接盖回去）：
#     1) 先停服务：  netstat -ano | grep :8090 | grep LISTENING   →  taskkill //PID <那个数> //F
#     2) 盖回旧库：  cp backups/plant-2026-12-10_231500.db data/plant.db
#     3) 起服务：    powershell -File run.ps1        （或 python -m uvicorn app:app --host 0.0.0.0 --port 8090）
#     4) 核对：      python -c "import sqlite3;print(sqlite3.connect('data/plant.db').execute('select count(*) from readings').fetchone())"
#     注：改基准或加了设备后用 `python seed.py --reset` 是**整库重置**，会吃掉真实填报，恢复时别用它代替第 2 步。
# ---------------------------------------------------------------------------
