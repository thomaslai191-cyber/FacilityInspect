#!/usr/bin/env bash
# 内部工单 — Done-When 10 条一次性验收脚本（原文留档，数字只从交付物抓）
# 用法：bash verify.sh > pb-plant-verify.txt 2>&1
cd "$(dirname "$0")" || exit 1
# ⚠ 12-03 23:3x 事故后改造：本脚本会 seed --reset、写测试读数、并停掉自己起的服务。
#    以前它直接打在**演示库 + 8090 常驻服务**上，我随手跑一次就把 维护者 要求保留的服务停了、
#    演示库也被重排。现在一律在**临时副本 + 8091** 上跑，绝不碰 data/plant.db 与 8090。
PORT="${PORT:-8091}"
BASE="http://127.0.0.1:$PORT"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/plant-verify.XXXXXX")"
export PLANT_INSPECT_DB="$WORK/plant.db"
cp data/plant.db "$PLANT_INSPECT_DB" || { echo "复制演示库失败"; exit 1; }
echo "隔离运行：DB=$PLANT_INSPECT_DB  端口=$PORT（演示库 data/plant.db 与 8090 服务不受影响）"
cleanup(){ if [ -n "${KEEP_TMP:-}" ]; then echo "临时件保留在 $WORK"; else rm -rf "$WORK"; fi; }
trap cleanup EXIT

say(){ printf '\n===== %s =====\n' "$1"; }

say "0. 环境事实（本机现测）"
python --version
python -c "import fastapi,uvicorn,sqlite3;print('fastapi',fastapi.__version__,'uvicorn',uvicorn.__version__,'sqlite',sqlite3.sqlite_version)"
node -v

say "DW1  python -m py_compile app.py db.py logic.py seed.py"
python -m py_compile app.py db.py logic.py seed.py && echo "（无输出 = 通过）exit=$?"

say "DW8  logic 自检"
PYTHONIOENCODING=utf-8 python -c "import logic; logic._selftest()"

say "DW2  python seed.py --reset 后表计数"
PYTHONIOENCODING=utf-8 python seed.py --reset   # 写的是 $PLANT_INSPECT_DB 副本
PYTHONIOENCODING=utf-8 python - <<'PY'
import sqlite3
c = sqlite3.connect(__import__('os').environ['PLANT_INSPECT_DB'])
q = lambda s: c.execute(s).fetchone()[0]
print('equipment      =', q('SELECT COUNT(*) FROM equipment'))
print('check_items    =', q('SELECT COUNT(*) FROM check_items'))
print('readings       =', q('SELECT COUNT(*) FROM readings'))
print('近7天readings  =', q("SELECT COUNT(*) FROM readings WHERE reading_date>='2026-11-27'"))
print('数值项基准缺失 =', q("SELECT COUNT(*) FROM check_items WHERE input_type='number' AND (min_safe IS NULL OR max_safe IS NULL)"))
print('故意越界行数   =', q('SELECT COUNT(*) FROM readings WHERE is_out_of_range=1'))
print('唯一索引       =', [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='readings'")])
print('integrity      =', c.execute('PRAGMA integrity_check').fetchone()[0])
PY

say "起服务（测完关掉）"
nohup python -m uvicorn app:app --host 127.0.0.1 --port $PORT > "$WORK/uvicorn.log" 2>&1 &
SRV=$!
for i in $(seq 1 25); do
  netstat -ano | grep -q ":$PORT .*LISTENING" && break
  sleep 1
done
echo "uvicorn PID=$SRV  监听行：$(netstat -ano | grep ":$PORT " | grep LISTENING | head -1)"

say "DW3  四个页面 HTTP 状态码"
for p in / /entry /chart /dashboard; do
  printf '%-12s ' "$p"; curl -s -o /dev/null -w "%{http_code}\n" "$BASE$p"
done

say "DW3b CDN 检查：三个页面里不得有外链脚本/样式（vendor 文件自身的注释不算）"
grep -rn "src=\"http\|href=\"http\|@import" static/*.html static/app.css || echo "  页面与样式：0 命中"
echo "  页面引用的资源清单（应为 /static/... 本地路径）："
grep -rho "/static/[a-z./]*" static/*.html | sort -u | sed 's/^/    /'
echo "  vendor 文件：$(wc -c < static/vendor/chart.umd.min.js) 字节，sha256 $(sha256sum static/vendor/chart.umd.min.js | cut -c1-16)"

say "DW3c vendored JS 语法门（12-03 23:3x 事故：头注释里写了字面 */ 把库注释提前终止，QRCode 变 undefined，页面静默出 0 个 QR）"
for v in static/vendor/chart.umd.min.js static/vendor/qrcode.min.js; do
  printf '  node --check %-34s ' "$v"
  node --check "$v" && echo "OK" || echo "语法错误!"
done
echo "  两个 vendor 文件字节与 sha（整文件 / 去掉本文件头注释后的库体，别混着报）："
for v in static/vendor/chart.umd.min.js static/vendor/qrcode.min.js; do
  printf "    %-38s %7s B  sha %s
" "$v" "$(wc -c < "$v")" "$(sha256sum "$v" | cut -c1-16)"
done

say "DW4  判定前移：范围内 38.2 / 超范围 33.1 各一次（响应原文）"
echo '$ curl -X POST /api/readings/batch … value_number:38.2'
curl -s -X POST "$BASE/api/readings/batch" -H "Content-Type: application/json" \
  --data-binary '{"equipment_id":1,"reading_date":"2026-12-03","recorded_by":"tech_a","readings":[{"check_item_id":1,"value_number":38.2,"note":"正常值"}]}'
echo
echo '$ curl -X POST /api/readings/batch … value_number:33.1'
curl -s -X POST "$BASE/api/readings/batch" -H "Content-Type: application/json" \
  --data-binary '{"equipment_id":1,"reading_date":"2026-12-03","recorded_by":"tech_b","readings":[{"check_item_id":1,"value_number":33.1,"note":"用气量突增，已通知值班"}]}'
echo

say "DW5  唯一约束：同设备同项同日期连发两次不同值（前后对比）"
Q(){ PYTHONIOENCODING=utf-8 python -c "
import sqlite3,sys
c=sqlite3.connect(__import__('os').environ['PLANT_INSPECT_DB'])
for r in c.execute(sys.argv[1]): print(' ',tuple(r))
print('  行数=',len(c.execute(sys.argv[1]).fetchall()))
" "$1"; }
echo "--- 改前"; Q "SELECT id,value_number,recorded_by,created_at,updated_at FROM readings WHERE check_item_id=1 AND reading_date='2026-12-03'"
echo '$ curl … value_number:39.9'
curl -s -X POST "$BASE/api/readings/batch" -H "Content-Type: application/json" \
  --data-binary '{"equipment_id":1,"reading_date":"2026-12-03","recorded_by":"tech_a","readings":[{"check_item_id":1,"value_number":39.9,"note":"第二次提交"}]}' | head -c 260
echo; echo "--- 改后"; Q "SELECT id,value_number,recorded_by,created_at,updated_at FROM readings WHERE check_item_id=1 AND reading_date='2026-12-03'"

say "DW6  基准可改：PUT min_safe 35→37（无头应 403），回读确认标记翻转"
echo -n '$ curl PUT 无 X-Role → '; curl -s -o /dev/null -w "HTTP %{http_code}\n" -X PUT "$BASE/api/check-items/1" \
  -H "Content-Type: application/json" --data-binary '{"min_safe":37.0}'
echo '$ curl PUT 带 X-Role: manager'; curl -s -X PUT "$BASE/api/check-items/1" -H "Content-Type: application/json" \
  -H "X-Role: manager" --data-binary '{"min_safe":37.0}'
echo
echo "--- /api/readings 回读该检查项各点标记"
curl -s "$BASE/api/readings?equipment_id=1" | PYTHONIOENCODING=utf-8 python -c "
import json,sys
it=json.load(sys.stdin)['equipment'][0]['items'][0]
print('  基准',it['min_safe'],'-',it['max_safe'],' 超范围点数',it['out_of_range'])
for p in it['points']: print('   ',p['date'],p['value_number'],'is_out_of_range=',p['is_out_of_range'])
"
echo '$ curl PUT 恢复 35.0'; curl -s -X PUT "$BASE/api/check-items/1" -H "Content-Type: application/json" \
  -H "X-Role: manager" --data-binary '{"min_safe":35.0}' | head -c 200
echo

say "DW9  README 四类改动定位（grep 行号区间）"
grep -n "^DEVICES\|^ITEMS\|^ANOMALIES\|def require_manager\|^SCHEMA" db.py seed.py app.py
echo "README 待定项条数：$(grep -c '^[0-9]\+\.' README.md) 条"

say "DW10 requirements.txt 与本机实测对账"
cat requirements.txt
python -c "import fastapi,uvicorn;print('实测 fastapi',fastapi.__version__,'uvicorn',uvicorn.__version__)"
echo "pip install 依赖核对（应全部已装、无需安装）："
PYTHONIOENCODING=utf-8 python - <<'PY'
import importlib.metadata as md
ok = True
for line in open('requirements.txt', encoding='utf-8'):
    line = line.strip()
    if not line or line.startswith('#') or '==' not in line:
        continue
    name, want = line.split('==')
    try:
        got = md.version(name)
    except Exception as e:
        got, ok = f'缺失（{e}）', False
    print(f'  {name}: 要求 {want} 实装 {got} {"✓" if got == want else "✗"}')
    ok = ok and got == want
print('  结论：', '全部已装，无需 pip install' if ok else '有版本不符')
PY

say "代码规模（app.py ≤300 行约束）"
wc -l app.py db.py logic.py seed.py static/*.html static/app.css

say "停服务"
powershell -NoProfile -Command 'Get-NetTCPConnection -LocalPort '"$PORT"' -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force; "stopped PID " + $_.OwningProcess }'
echo "（只停 $PORT；8090 常驻服务不碰）"
sleep 2
echo "剩余 $PORT 监听行数=$(netstat -ano | grep -c ":$PORT .*LISTENING")"
echo "verify 完成"
