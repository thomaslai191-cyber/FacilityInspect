# 厂务设备日常点检记录与图表（self-hosted）

单机 FastAPI + SQLite + 纯 HTML/原生 JS + 本地 Chart.js，**零构建链**。下属在车间用手机填当天读数，
厂方 在 `/chart` 看趋势、`/dashboard` 看未填与异常。**判断前移到录入页**：数值填完立刻判定，
超范围整行变红并把处置文案常驻显示在行下方。

## 自动采集（RS485 / Modbus / 推送 / Daikin）

> **⚠️ 先读这句再开采集**
> 本项目的 RS485 / Modbus / Daikin 采集**只经过假设备烟测**（pymodbus 官方从站、模拟 ESP32 推送、
> 模拟 Daikin HTTP 接口）。它证明协议栈可用，**不证明现场总线可用**：站号冲突、终端电阻、
> A/B 极性、屏蔽接地、波特率、线长、跨网段都要在厂内实际逐台实测，并与人工抄表同时段对照 ≥5 点。
> **现场联调完成前，请勿把自动采集用于安全相关判定**（报警停机、联锁、合规记录）。
> 采集本身**只读**：功能码白名单 0x01/0x02/0x03/0x04，写功能码在数据库层就被拒。

详细字段与选法见 `docs/collectors.md`，装机步骤见 `docs/deploy.md`。

## 部署形态（每台电脑各自一份，一机一库）

**厂方 12-04 定案**：「谁家的电脑下载安装，谁家的电脑就有自己的服务器」。

1. **一台电脑一份 exe = 这台电脑自己的服务器 + 自己的数据库**（`data/plant.db` 就在 exe 旁边）。
   这是**设计如此**：各实例各自记账，互不干扰，也不需要中心服务器。
2. **同一台机器上的其他人**（同事手机、旁边那台电脑）用浏览器访问**这台机器启动横幅上打印的地址**：
   `http://<服务器IP>:<端口>/entry`。横幅里的 IP 是运行时探测出来的本机内网地址，不是写死的。
3. **各实例之间数据暂不相通**。要做跨机汇总（比如全厂一张表），那是后续功能 F4，等 厂方 定；
   当前版本请不要指望"两台电脑装完能看到同一份数据"。
4. **备份 = 拷那台机器上的 `data/` 文件夹**（含 plant.db / backups / logs），整包拷走即完成搬家。
5. 端口与地址四级解析（命令行 → 环境变量 → `config.ini` → 默认 `0.0.0.0:8090`），**被占自动顺延**并在横幅与
   `data/logs/startup.txt` 写明最终地址；`--autostart` 可选开机自启（写启动文件夹，免提权）。
6. 贴纸页 `/labels` 在**服务器那台机器**上打开打印；**换机器或换端口需要重新打印**（QR 里编的就是当时的访问地址）。

## 1. 启动（三条命令）

```bat
cd /d <工作目录>
python seed.py                     :: 建库 + 预置 6 台设备 / 22 检查项 / 近 7 天示例读数
python -m uvicorn app:app --host 0.0.0.0 --port 8090
```
局域网手机填报需要 `0.0.0.0`（`run.ps1` 的默认值）；只想本机看就传 `-Bind 127.0.0.1` 或 `--host 127.0.0.1`。
或 `powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1`（库不存在时自动 seed，默认绑 0.0.0.0）。
本机看 <http://127.0.0.1:8090/entry>，车间手机看 `http://<这台机内网IP>:8090/entry`。依赖见 `requirements.txt`（本机已装，正常无需 `pip install`）。
另有 **`/labels`**：6 台设备的 A4 贴纸页（中文名 + 编号 + QR），改一下顶部 base URL 就能重画，浏览器直接打印贴车间。
QR 内容固定为 `<base>/entry?eq=<设备编号>&date=today`，扫码即落到该机当天表单（`eq` 也接受数字 id；编号打错会给可选清单，不白屏）。

**打成 exe 给别人用**（内部工单）：`bash -c ".venv-build/Scripts/python.exe -m PyInstaller --noconfirm --onefile --name FacilityInspect --add-data <绝对路径>/static;static --distpath dist --workpath build --specpath build run_exe.py"`，产物 `dist/FacilityInspect.exe`（17.2MB）。数据目录解析顺序与兜底见 `paths.py`；发布动作由维护者执行，发布清单不随包分发。

## 1.5 中英双语（内部工单）

- 右上角 `中 / EN` 开关即时切换并记忆；优先级：**URL `?lang=` > `localStorage.pi_lang` > 浏览器语言
  （`navigator.language`，zh 开头→中，否则 EN）> 中文**。
- **界面语言决定接口语言**：前端每个取数请求都显式带 `lang=`，所以中文界面不会出现英文名字。
- 数据层自带双语列：`equipment.name_en`、`check_items.item_name_en`、`check_items.out_of_range_action_en`；
  `/api/alerts` 每条告警**同时给中、英、当前语言三个字段**，外部推送双语告警不需要二次翻译。
- 覆盖率由 `python scripts/i18n_check.py` 把门（zh/en 键集合必须一致、页面不许残留硬编中文、
  字典里不许出现内部路径/内网地址/站点名）。当前：**覆盖率 100% (186 键)**。
- 填报人来自 `staff` 表下拉（免手输）。**名单是占位示例**（Wai Ling / Ahmad），`pin` 字段本版未启用，等厂务给真人名单。

自检：
```bat
python -c "import logic; logic._selftest()"      :: 期望输出 OK 6/6
```

## 2. 备份 / 迁移

数据只有一个文件：**`data/plant.db`**（SQLite，就在项目目录里，方便备份）。

**日常备份用脚本**（不用停服务，走 SQLite backup API 取一致快照，自动只留最近 30 份）：

```bat
bash scripts\backup.sh                 :: 生成 backups\plant-YYYY-MM-DD_HHMMSS.db
KEEP=60 bash scripts\backup.sh          :: 临时改保留份数
BASELINE=1 bash scripts\backup.sh   :: 生成 backups\baseline-*.db —— **不参与 KEEP 清理**
```
> 为什么要 `baseline-` 前缀：12-03 23:02 那次滚动清理把 22:25 的两份基线备份删了（`logs/backup.log` 那行「现存份数=2」）。基线是"出事要回到哪一天"的唯一凭据，不能跟着滚动淘汰。

挂成每天一次（三选一，命令都写在 `scripts/backup.sh` 末尾）：cron 行 `15 23 * * * bash <工作目录>/scripts/backup.sh >> …/logs/backup.log 2>&1`；Windows 用 `schtasks /Create /SC DAILY /ST 23:15 /TN PlantInspectBackup …`（**要管理员**，普通权限会 Access denied）；或让 维护者 建一个 内部工具 routine 班（不需管理员）。

手工拷也行：停服务后整份复制 `data/plant.db`；恢复 = 换回该文件（**别用 `python seed.py --reset` 当恢复**，那是整库重置，会吃掉真实填报）。
校验：`python -c "import sqlite3;print(sqlite3.connect('data/plant.db').execute('PRAGMA integrity_check').fetchone())"` → `('ok',)`。

## 3. 局域网（车间手机）访问

默认已改绑 `0.0.0.0`（手机要连进来，绑 127.0.0.1 就永远连不上）。
**若只想本机用**，启动时传 `-Bind 127.0.0.1` / `--host 127.0.0.1`，并在 Windows 防火墙放行 8090（这条待 厂方 点头，见 §6）。
走现有 caddy 反代也可以（**本工程不改 caddy**）：

```
handle /plant/* { reverse_proxy 127.0.0.1:8090 }
```
注意：绑 0.0.0.0 等于把**没有真认证**的服务摊到内网（见 §6 第 8 条），正式认证上线前只开放给车间网段。

## 4. 改哪里（定位表）

行号是 12-03 交付时的值，改动后请重取：
`grep -n "^def \|^class \|^ITEMS\|^DEVICES\|^ANOMALIES\|^SCHEMA\|require_manager" *.py`

| 要做的事 | 动哪个文件哪一段 |
|---|---|
| **改基准 min / max / 处置文案**（日常最常见） | 网页：`/dashboard` → 管理者角色 → 快照行「改」→ PUT（即时生效并重算历史标记）。**批量改**：`seed.py:32-79` 的 `ITEMS` 第 4/5/8 个字段，改完跑 `python seed.py`（upsert，不会动已有读数） |
| **加设备** | `seed.py:21-31` 的 `DEVICES` 加一行（给新 id），然后 `python seed.py` |
| **加检查项** | `seed.py:32-79` 的 `ITEMS` 末尾加一行：`(设备code, 项目名, 单位, min, max, 'number'/'select', options, 处置文案, is_cumulative)`；`python seed.py`。想让它在 `/dashboard` 当"关键读数"，把它排在该设备第一项（`sort_order` 随 ITEMS 顺序） |
| 改示例数据 / 故意越界项 | `seed.py:80-87` `ANOMALIES`；累计量起点与日增量 `seed.py:89-96` |
| 改判定规则（含 select 的"正常态"定义） | `logic.py:16-25`（`_select_ok`）、`logic.py:38-66`（`judge`） |
| 改重复提交行为 | `logic.py:70-86`（`UPSERT_SQL`）、`logic.py:88-131`（`batch_upsert`） |
| 改累计量日差值 / 月度同期口径 | `logic.py:156-176`（`daily_diffs`）、`logic.py:178-230`（`month_vs_last_month`） |
| 加接口 / 改返回字段 | `app.py:108-283` 路由区（整文件保持 ≤300 行，超了拆 `api_*.py`） |
| **换真认证** | `app.py:73-79` `require_manager()` —— 现在只认请求头 `X-Role: manager`，前端角色开关在 `static/dashboard.html` 的 `localStorage('pi_role')`。上线前必须换成会话/令牌校验，并把 PUT 与（如需要）batch 都挂上 |
| 表结构 / 加字段 | `db.py` `SCHEMA` + `db.py` 的 `migrate()`（12-04 起有幂等自动迁移：新列写进 SCHEMA 并在 `migrate()` 里补 `ALTER TABLE`，启动时自动跑） |
| 加/改设备与检查项（界面） | `/dashboard`「机器资料」两张表；后端 `api_master.py`（校验在 `_check_equipment()` / `_check_item()`） |
| 打包 exe | `run_exe.py`（入口）+ `paths.py`（数据目录）+ `boot.py`（启动流程与 safe_print） |
| 端口/绑定 | 开发：命令行 `--host/--port`；exe：默认 `0.0.0.0:8090`，可用 `PLANT_HOST` / `PLANT_PORT` 覆盖（`run_exe.py`） |
| 样式（红底/绿带/触控尺寸） | `static/app.css`；图表配色常量 `static/chart.html` 里的 `const BAND = {...}` |

## 5. 口径说明（与代码一致，别处别再解释一遍）

- **改完 `.py` 必须重启服务**（启动命令无 `--reload`）：`netstat -ano | grep :8090` 取 PID → `taskkill //PID <那个> //F` → `powershell -File run.ps1`。不重启的话页面跑的还是内存里的旧代码，测试结论会失真（12-03 22:2x 实测踩过）。

- **谁判定**：只有后端。`POST /api/readings/batch` 逐条重算 `is_out_of_range`，前端传的标记一律忽略。
- **重复提交**：同 `设备+检查项+日期` 只有一行（唯一索引 `ux_reading`），第二次是覆盖并写 `updated_at`，`created_at` 保留。
- **select 项**：`options` 数组**第一个值 = 正常态**（风机即「运行」），其余值判超范围并显示处置文案。要允许多个正常值就改 `logic._select_ok()`。
- **改基准会重算历史**：`PUT /api/check-items/{id}` 之后，该检查项所有已存读数的标记按新基准重写（响应里 `readings_recalculated` 给了行数）。
- **累计量图表画日差值**，不是表码本身；表码倒退/缺值的日子跳过并在图上标注原因。
- **当月 vs 上月同期**：只累加**相邻两天**的差值（差值归后一天），跳天空档不计——否则会把多日用量塞进一天。同期 = 相同 day-of-month 且都取到今日。
- **日期**：一律 `YYYY-MM-DD` 文本，取本机日期（本机 `datetime.now()` 即 KL +08）。填报日期与"今日"以服务器时钟为准。


### 5.1 越界告警只读接口（F3，内部工单）

```
GET /api/alerts?since=2026-12-03T14:00:00Z     # since 必填、必须带时区（Z 或 +08:00）
```
返回该时刻之后**新产生**的越界读数（`created_at` 或 `updated_at` 晚于 since），每条含
`equipment_code / equipment_name / check_item / reading / unit / baseline_min / baseline_max / recorded_by / reading_date / reading_time / note / action / dedup_key`。

- **判定口径只有一处**：`logic.judge()` 读当前基准写 `readings.is_out_of_range`；alerts 只按这个列过滤，**不再判一遍**。
- **去重放在调用侧**（不在 app 内建表、不自建 SMTP/机器人——外部通道都要新 key 或花钱，厂方 未批）：
  内部工具 侧建 `alerts_sent(dedup_key TEXT PRIMARY KEY)`，轮询后逐条 `INSERT OR IGNORE`，插进去的才推送；**5 分钟轮一次**即可（`dedup_key = 设备编号|检查项id|日期`，同项同日只告一次）。
- **改基准不会把旧读数当新告警重推**：`recalc_out_of_range` 用 `COALESCE(updated_at, created_at)` 保留原时间，所以调阈值只是把历史标记改对，不产生新事件。
- 示例（外部班侧一次性建表）：`CREATE TABLE IF NOT EXISTS alerts_sent(dedup_key TEXT PRIMARY KEY, first_seen TEXT);`

## 6. 待定项（15 分钟内 维护者 未回，按最合理假设先做的）

1. **所有 `min_safe/max_safe` 是规格 §2 给的占位值**，上线前必须由厂务逐条确认（尤其空压机 35–40 bar）。
2. **规格 §5 第 7 条要 2 张截图，工单正文写「7 张手机端截图」** → 按多的做，交了 7 张（见 `内部工单.md` 证据）。
3. **累计量额外造了上月同期历史**（`readings` 共 258 行 = 近 7 天 154 行 + 4 个累计项自 11-01 起的 104 行）。规格只要求 ≥150 行；不多造就没法演示"当月 vs 上月同期"的百分比。
4. `is_out_of_range` 存的是**按当前基准重算后的值**，与"当时填报用的基准"可能不同（改基准后历史标记会跟着翻）。若要留"当时判定"，需加列，规格未定。
5. 填报人只有 `tech_a/tech_b` 两个假名，下拉框写死在 `static/entry.html`（约 :120 的 `#recBy`）。真人名单需加一张人员表，规格未定。
6. select 型检查项在 `/chart` **不画折线**，改为状态记录表（折线对文本无意义），规格只说"每个数值型检查项一张折线图"。
7. 备注折叠、单位显示格式、异常红点半径 6px 等细节按移动端可读性自定。
8. **管理者改基准现在只靠请求头 `X-Role: manager`** —— 同网段任何设备都能伪造这个头，正式认证（会话/令牌）做完之前这是**已知弱点**，不是遗漏。位置：`app.py:73-79`。
9. **开机自启与防火墙放行待 厂方 点头**：我没有自建计划任务、没有改防火墙规则、没有改 caddy。要常驻需要三选一并由你批准：计划任务 / Windows 服务 / caddy 反代 + 8090 放行。
10. **`reading_date` 取服务器本地日期是有意为之**（内部工单 复核时确认）：车间与 厂方 同在 UTC+8，"今天"就是本地那天，改成 UTC 反而会把 08:00 前的填报算到前一天。若以后有跨时区设备，由前端显式传 `reading_date`（`POST /api/readings/batch` 已支持该字段，`app.py` 的 `BatchIn.reading_date`）。

11. **`?eq=` 的 `date` 只认 `today`**：录入页固定填报"今天"，要支持补交历史日期得让 `GET /api/equipment/{id}/items` 接受 `date` 参数（目前只回今天）。规格未要求，先不做，链接里给别的 date 会明确提示而不是静默按今天填。
12. **贴纸默认 base URL**：`/labels` 默认取当前 origin；从本机打开时回落到 `http://<服务器IP>:8090`（维护者 12-03 实测的车间可达地址）。若以后走域名/反代，打印前改那一格即可，不改代码。

## 6.5 离线暂存与自动补交（F2，内部工单）

**结论只到 Android**：车间手机确认只有 Android（厂方 12-04），所以这条按 Android Chrome 实测；
**iOS 不保证** —— Safari 的 Service Worker 需要 App Bound Domains 或打包 entitlement，普通网页做不到
（依据 BCD/MDN 里 `mirror` 即 Safari 11.1 起那条事实；我们没用 SW，也不依赖它）。

- **什么时候入队**：`/entry` 点提交后 `fetch` 连不上（离线/超时）或服务器 **5xx** ⇒ 按项写进本机 IndexedDB
  （库 `facility-inspect-offline` / store `pending` / 主键 `设备code|检查项id|日期`），顶部角标显示「待补交 N 条」。
  **4xx 校验错误不入队**（改了再交，否则会把错值反复补上去）。
- **什么时候补交**：浏览器 `online` 事件立刻重放 + 每 60 秒探测一次 `HEAD /api/readings?equipment_id=1`；
  探测成功就按 (设备, 日期) 分组走**现有的** `POST /api/readings/batch`，成功一条删一条。
  服务端唯一索引 + `ON CONFLICT DO UPDATE` 保证同设备同项同一天只有一行 ⇒ **补交天然去重，不需要新接口**。
- **换端口/换地址要注意**：IndexedDB 按 origin 隔离。手机存在旧地址（如 `:8090`）下的待补交队列，
  换成 `:8091` 打开是看不到也补不了的 —— 换服务器或换端口前，请在旧地址把队列补完。
- 代码位置：`static/offline.js`（手写封装、无外部依赖；文件头注明逻辑参考 jakearchibald/idb 的 ISC 做法，未引其代码或包）。

## 7. 文档地图（先看这些再动代码）

| 文件 | 什么时候看 |
|---|---|
| `CHANGELOG.md` | 每次改动**先加一行**（日期 / 改了什么 / 为什么 / 谁改的），再 `git commit` |
| `docs/deploy.md` | 装机 5 步、数据在哪、怎么搬机器、端口被占怎么办 |
| `docs/collectors.md` | 采集怎么配：RS485/Modbus 站号与寄存器、设备推送、Daikin 接口、只读铁律 |
| `docs/upgrade.md` | **换新版会不会丢数据、怎么回滚**（给厂里 IT，中英双语） |
| `docs/deploy.md` | 外网访问（Cloudflare Named Tunnel + Access）的操作与排障手册（B 段做完补） |
| `scripts/backup.sh` | 备份与保留策略、恢复步骤、定时任务三种挂法 |

本目录是**独立 git 仓**（`<工作目录>` 那层是你交易代码的大仓，两者互不影响；已核实大仓跟踪本目录 0 个文件）。

## 8. 已知限制

- 无真认证（见 §4"换真认证"）；`X-Role: manager` 可被任何内网客户端伪造。
- 单机单进程 SQLite，够用但不做并发写优化；车间几十人同刻提交会排队。
- 图表按"每项一张图"渲染，设备全选手动范围拉到 90 天时 DOM 较多，低端手机首次渲染 1–2s。
- 未做国际化，界面固定中文。
- **exe 与本机开发环境版本不同**：exe 用 uv 自带 CPython 3.14.7 + fastapi 0.165.1 + uvicorn 0.55.0 打包；本机常驻服务跑 3.14.4 + 0.139.0 + 0.46.0（`requirements.txt` 记的是**本机**这套）。接口行为我按 Done-When 全量实测过，但两版本并存这件事不假装一致。
- **PyInstaller onefile 运行时会把自身解包到系统临时目录**（几十 MB、退出即删）。本机 C 盘只剩 3.4G，所以我测试时把 `TMPDIR/TEMP/TMP` 指到 D 盘；别人机器上若 C 盘紧张，可用 `PLANT_DATA_DIR` 与自定义 temp 缓解。
- 主数据"删除"一律软停用（`is_active=0`），界面上没有真删按钮——历史读数不能断链。

## 通用化配置（不同公司、不同机器）

机器与检查项**全部是数据**，代码里没有按机器代号写死的判断。管理页底部「通用化配置」卡片可做：

| 能改什么 | 怎么改 | 落库位置 |
|---|---|---|
| 设备族（名称、编号前缀、序号位数） | 新增族 / 改族；批量新增机器按 `前缀+序号+位数` 自动编号 | `families` |
| 每族检查项模板（名称、单位、范围、类型、频次、处置文案） | 模板表逐条增改；新机器「套模板」即生成检查项 | `item_templates` |
| 复核人签核 | 每族三挡：不需要 / 可填 / 必须（必须时未签直接提交会被服务端 422 拦下） | `families.checked_by_mode` + `entry_signoffs` |
| 频次 | 每项可设 daily / per_shift / weekly / monthly / yearly；网格视图按频次自动换列 | `check_items.frequency` |
| 药剂清单 | 增、停用；模板项 options 写 `@chemicals` 就自动变成药剂下拉 | `chemicals` |
| 批量改范围 | 选族 + 项名，一次改完该族所有机器的同名项，并即时重算越界 | `check_items` |

### 预置包

```
python seed.py --preset empty      # 新公司：7 个族 + 通用模板，零机器（范围留空，等厂务填）
python seed.py --preset demo       # 演示：6 台设备 + 22 项 + 近 7 天示例读数（默认）
python seed.py --preset <名字>     # 自备包：读 <工作目录>/presets/<名字>.json
```

首次启动（空库）灌哪一套由 `config.ini` 决定，默认 demo：

```ini
[app]
preset = empty
```

自备包数据文件里含具体公司的机器代号与清单，**不进公开仓**；公开包只带 empty 与 demo 两种口径。
