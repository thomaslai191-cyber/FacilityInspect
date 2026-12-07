# CHANGELOG

格式：**日期（当地时间） / 改了什么 / 为什么**。newest 在上。

---

## v1.2.2 — 2026-12-08（计划发布；本段为发布汇总）
- **改了什么**：趋势图的自动序列按**站号**拆成多条线（R8）。新端点 `GET /api/auto/series-units` 返回"检查项 × 站号"的当日序列；图例写 `项目名 · u7 · 控制器型号`，**不含真实 IP**；实线仍是人工值、虚线是自动值，**两者不做平均合并**；线数超过 6 条默认折叠并给出"全部展开"。x 轴日期改成"人工 + 各站号自动"的并集。
- **为什么**：厂方 确认「我觉得需要」——一台机 2–3 个从站挤在一条线上，看不出是哪一路报的。x 轴并集这条是演练时发现的：只用人工日期会让自动线整条消失，看起来像"设备没数据"。
- **改了什么**：`auto_readings` 的去重唯一键从 `(设备, 检查项, 秒)` 改成 `(设备, 检查项, 秒, 站号)`（老库启动时自动重建索引）。
- **为什么**：这是升级演练撞出来的真缺陷——一台机两个站号报同一个检查项时，第二个站号的值会被当成"重放"**静默丢弃**：档案建了多行，数据还是丢，而且不报错。反证：把索引退回旧写法，站号 7 的行存不进去（`u7=False 行数=1`）。
- **改了什么**：升级安全加固（R9）。① `seed --reset` 现在**必须再加 `--yes`**，否则只报告"将删除 N 行读数"并以退出码 2 结束；真执行前强制做一次 `backups/pre-reset-*.db`（SQLite backup API），备份失败就拒绝删除。② **每日首次启动自动滚动备份** `backups/daily-YYYYMMDD.db`（保留最近 30 份；`baseline-*`/`plant-*`/`pre-migrate-*`/`pre-reset-*` 不参与清理），启动窗口打印 `[备份] …` 一行；备份失败只警告、不阻塞启动。③ 新增 `docs/upgrade.md`《升级与回滚》（中英双语，给厂里 IT）：数据在哪、怎么换 exe、怎么从 `backups/` 回滚（含"回滚前先把当前库另存一份"这条保护）、`--reset` 的危险说明。
- **为什么**：厂方 问「改天 update 之前的资料会不会跑掉」。换 exe 本来就不动数据（库在 exe 同级 `data\`，建表全是 `IF NOT EXISTS`，只在设备表为空时才灌示例），但**唯一能删记录的命令此前没有二次确认**，而且"只是换 exe"不触发任何备份。
- **改了什么**：升级演练用**客户样库**做（122 行读数、2 个填报人、1 台机 1 个站号档案、旧表形状）：迁移前后 `readings` 行哈希 `4925686df9d32c45` 不变、`device_connect`/`device_point`/`staff` 行与内容不变；升级后成功加入第二个站号；再从 `pre-migrate-*.db` 回滚，回滚后哈希仍一致（档案数回到 1）。演示库（0 份档案）不能证明任何事，所以没用它。
- **为什么**：把"升级不丢数据"从口头保证变成一组可对练的数字。

## v1.2.1 — 2026-12-08（计划发布；本段为发布汇总）
- **改了什么**：一台设备可以有多个 Modbus 站号（R3）。`device_connect` 去掉"一台机只能一份档案"的列级 UNIQUE，改成按（设备 + 连接方式 + host + port + 站号）的唯一表达式索引；采集档案页每台多一个「＋ 再加一个站号」按钮；每日点检表与 CSV 新增"按站号"列（超过 2 个站号折叠成 `+N`，不把 A4 撑爆）。
- **为什么**：厂里一台机器常挂 2–3 个从站，旧库结构让第二路根本没地方存 —— 这不是少个按钮，是数据模型限制。
- **改了什么**：扫描一次做完三件事（R4）：找在线主机 → 对开了 Modbus 口的主机逐台只读探站号 1..247 → 勾选"主机 + 站号"直接建档案（一台机可建多行）。界面把三种状态分开写：未探、端口开但不答站号、探到 N 个；**"无响应"绝不显示成站号 1**。
- **为什么**：厂方 原话「collection 只能知道哪个机器在网络 缺读不到 unit」——只知道 IP 现场还是得拿说明书逐台试。
- **改了什么**：自动读数每行都带 `host_ip` 与 `unit_id` 两个冗余列（R5），来源串细化成 `auto:<方式>:<host>:u<站号>`；打印页只显示"自动(方式·站N)"，**真实 IP 只留在现役库与内部 CSV，不进打印页、不进公开包**；档案页每台显示"最后成功 / 值"与"连续失败次数"。
- **为什么**：不 join 也要能看懂这行是谁报的；掉线要一眼看出来，而不是等一周才发现某台一直没读到。
- **改了什么**：填报与复核拆成两个动作（R2）。填报提交带了 `checked_by` 直接 422；复核走 `POST /api/flex/signoff`，需管理者角色，且**拒绝与填报人同名**（忽略大小写与多余空格，比对同时看签核表与当日读数的填报人）。入口移到管理页"今日已填报"清单，每台一个「复核」按钮。历史行不回填。
- **为什么**：厂方 原话「Record by 和 Check by 不能同时进行」——同一个人签两遍等于没有第二双眼睛。
- **改了什么**：录入页顶部新增"填报人"选择（来自 `staff`），**没选名字不许提交**，并可当场「＋ 新名字」（重名忽略大小写与空格地拒绝）（R7）。
- **为什么**：名单永远滞后于人员变动；缺一个名字不该逼技术员签别人的名字。
- **改了什么**：贴纸二维码的地址改成**服务端探测到的局域网 IP**（R1）。新增 `GET /api/labels/base` 给 `recommended_base`；算出来是 127.0.0.1/localhost/0.0.0.0 时**禁止生成二维码并出红字**，不是提示；每张二维码下方明文写出完整 URL；页面说明文字同步改掉（原来写"默认=location.origin"已是假话）。
- **为什么**：厂方 原话「label 不能使用 127.0.0.1」——用本机浏览器打开页面就打出来的贴纸，手机扫了必然打不开。
- **改了什么**：管理页"切换为管理者"按钮从页面下部移到**顶部工具条**（与语言开关同一行）（R6）；顺带修掉一个回归：抽 `paintLabels()` 时误删了采集页角色按钮的事件绑定，导致点"切换为管理者"没反应、扫描接口全部 403。
- **为什么**：厂方 原话「switch to manager 要放在上面」；车间手机屏幕小，要滚很久才找到的开关等于没有。
- **改了什么**：数据库基线口径固化进 `scripts/db_baseline.py`（读数行哈希 / 整库 dump 哈希 / 文件哈希 + 三项计数，定义写在代码里），迁移脚本 `scripts/migrate_multiunit.py` 默认 dry-run、`--apply` 才动，备份先行且备份哈希不符即中止。
- **为什么**：12-07 出现过"同一个校验和两个人算出两个值"的争论；口径必须写进代码而不是写在文档里。

## v1.2.0 — 2026-12-10（计划发布；本段为发布汇总）
- **改了什么**：本版把工具从「一家厂的点检脚本」变成通用厂务点检工具 —— 设备族/检查项模板/药剂与批量建档全部界面可配；新增每日点检表打印页与 CSV 导出；新增自动采集（RS485/Modbus TCP、设备主动推送、Daikin 空调接口）与同网段设备自动发现（活着的主机、开放端口、设备自己广播的服务名）和 Modbus 站号只读初表。
- **为什么**：现场要的是「换一家厂也能用」和「少抄表」，所以配置进库不写死代码；自动采集一律只读（写功能码在数据库层拒绝），人工签核值与自动值物理分表，避免轮询覆盖已签核的记录。

## 2026-12-07 07:15 KL — 内部工单 RS485 自动采集（工程师）
- **改了什么**：新增采集器（只读功能码白名单 0x01/0x02/0x03/0x04、自实现 float32/int32 与四种字序解码、同一条 RS485 线一把串行锁、失败不写 0 值、断线指数退避 1/2/5/15/60 秒封顶）、采集线程跑在主程序进程内并可在界面启停（线程异常不带垮网页服务）、接入档案与点位全部界面可配、设备推送令牌加盐哈希存储且可撤销（无效令牌 401 且不落库）、自动值单独存表并在点检表里与人工值并列显示。
- **为什么**：现场总线设备型号杂，任何写死寄存器地址或波特率的做法都只能服务一家厂；自动值与人工签核值分表是因为签核过的记录是法律性留痕，不能被轮询覆盖。

## 2026-12-06 23:33 KL — 内部工单 通用化（工程师）
- **改了什么**：新增设备族与检查项模板（含范围解析与批量编号）、药剂台账，支持按族批量建机器、套模板生成检查项、批量改范围；预置包分空包/演示包/自备包三种，空包零机器零项，供新厂从零自建。
- **为什么**：不同厂设备种类与点检项差别大，把清单做成数据而不是代码，换厂时不需要改程序。

## 2026-12-04 18:3x（内部工单 · 发布通道发现与导出改同步模式）
- **改了什么**：`scripts/make_public.py` 从"清空重导"改成**同步**：不再 `rmtree(OUT)`，只写白名单文件、只删自己上一轮写过且本轮不在白名单里的文件（靠 `OUT/.published-manifest.txt` 记账），扫描时跳过 `.git`；`scripts/i18n_check.py` 的禁词表改成拼接构造（它随公开包发布，字面量写出来等于把要藏的东西再印一遍）；重打双语版 exe/zip 并出旁证 `dist/*.sha.txt`、`release/*.sha.txt`、`release/SHA256SUMS.txt`；`docs/release-checklist.md` 数字同步为 v1.1.0。

## 2026-12-04 18:2x（内部工单 · 前端语言层 + 六条易用性）
- **改了什么**：新增 `static/i18n.js`（zh/en 两份字典共 **186 键**、`piPickLang()` 优先级 `?lang=` > `localStorage.pi_lang` > `navigator.language` > 中、`t(key,vars)`、`applyI18n()`、右上角 `中/EN` 开关 ≥44px）；四页所有静态文案改 `data-i18n`，动态文案一律 `t()`；新增 `scripts/i18n_check.py` 覆盖率硬门（键集合必须一致、页面引用的键必须存在、剥掉注释后残留中文即失败、字典内不许出现内部路径/内网地址/公司站点名）。易用性六条：数值框 `inputmode="decimal"`；设备卡 56px / 提交键 52px；超范围除红底外加 **⚠** 图标（色盲友好）；`recorded_by` 从手输改成 `/api/staff` 下拉；顶部"本机当天已填 X/Y 项"常驻；每行加**复制异常**按钮（`navigator.clipboard.writeText`，失败回落 `execCommand`）；贴纸双语（中文名 + English + 编号 + QR）+ 页脚"换服务器/换端口需重新打印"。
- **为什么**：厂方「我要让我的人方便」——车间手机最费时的就是打字与切语言；⚠ 与颜色并用是因为不能只靠颜色传达异常。

## 2026-12-04 18:2x（内部工单 · 数据层双语）
- **改了什么**：`db.py` SCHEMA 加 `equipment.name_en`、`check_items.item_name_en`、`check_items.out_of_range_action_en`，并新增 `staff(id,name,name_en,pin?,is_active,sort_order)` 表；`migrate()` 扩成"补 is_active + 补三个双语列 + CREATE staff"，全部先 `PRAGMA table_info` 查重，**幂等**（第二次跑返回 `[]`）。`seed.py` 加 `EQUIP_NAME_EN / ITEM_NAME_EN / ACTION_EN / STAFF_SEED` 与 `apply_bilingual()`：只写语言列，**一个基准数值都不碰**；`seed()` 末尾自动调用，新装库直接带双语。英文名逐条用 厂方 原始需求里的官方叫法（Air Compressor / Air Dryer / Boiler / Cooling Tower / Energy Meter / Solar），22 个检查项按标准工程术语，英文处置文案 ≤120 字符（实测最长 90）。

## 2026-12-04 09:0x（PUB 收尾：发布目录剔除编译产物 + 截图换公开版）
- **改了什么**：`scripts/make_public.py` 加排除表（`__pycache__/`、`*.pyc/*.pyo/*.log/*.db*`）并在导出后二次清扫，白名单里若混进这类文件会显式标注"已排除"而不算缺文件；发布截图从 `04/10/11` 换成重拍的公开版 `17/18/19`（另 `docs/publish-manifest.md` §3/§4 同步）。

## 2026-12-04 08:2x（内部工单 · 发布准备与脱敏，**未 push**）
- **改了什么**：部署形态改为**每台电脑各自一份服务与自己的数据库**（一机一库）：README 开头重写，`docs/release-checklist.md` §0.5 与贴纸页提示同步。新增 `LICENSE`（MIT）与 `NOTICE.md`（第三方组件逐条许可）。
- **为什么**：产品定位是公布给大家各自部署，不是单点服务器。**此前版本写的"单服务器 + 禁止多台各装"口径作废**，以本节为准。

## 2026-12-04 08:0x（内部工单 · F2 离线暂存与自动补交）
- **改了什么**：新增 `static/offline.js`（手写 IndexedDB 封装：库 `facility-inspect-offline`、store `pending`、主键 `设备code|检查项id|日期`；`enqueueBatch` / `offlineAll` / `offlineDel` / `offlineCount` / `replayOffline` / `renderOfflineBadge` / `startOfflineAutoloop`）；`static/entry.html` 提交改为**分三类处理**：网络失败或 5xx → 入队并显示「待补交 N 条」角标，4xx 校验错 → 明确拒绝且不入队，2xx → 原逻辑；顶部 header 加角标（N=0 自动隐藏，点一下立刻试一次）；`app.py` 的 `/api/readings` 加 `methods=["GET","HEAD"]`（探测用，原来 HEAD 会 405），`/api/dashboard` 每条设备补 `last_reading_at` / `last_reading_date`，`/dashboard` 新增「各设备最后一次提交」表；README 加 §6.5 离线段（含"IndexedDB 按 origin 隔离，换端口前先把队列补完"）。
- **为什么**：厂方 12-04 定「车间只有 Android」⇒ 12-03 挂起的 F2 解除缓做。车间信号死角要先能记下，回网自动补，所以用 IndexedDB 而不是内存数组（刷新/杀进程不丢）。**不引 idb 包也不引任何外部脚本源**：只抄它"把 request 包成 Promise"这一件事，文件头注明来源与 ISC。服务端已有唯一索引 + ON CONFLICT 覆盖，所以**不新增接口**、不改 upsert。

## 2026-12-04 07:0x（内部工单 · 收尾：flush 修正 + 重打 exe + S 方案文档 + 截图）
- **改了什么**：`boot.safe_print()` 全部加 `flush=True`；重打 `dist/FacilityInspect.exe` → **17,223,896B / sha256 `dff7335e…`**；重建 `release/FacilityInspect-win64.zip` → **17,001,393B / sha256 `e7677d69…`**（旧包内是 06:40 那版 exe，已过期，必须一起重算）；`release/SHA256SUMS.txt` 与 `docs/release-checklist.md` 的数字同步更新，checklist 新增「0.5 部署形态（S 方案）」一节；`.gitignore` 追加 `release/*.zip`、`config.ini`；新增截图 `screenshots/13-dashboard-master-data.png`（390×844，两张主数据表 + 停用态）。

## 2026-12-04 06:5x（内部工单 · 追加口径：端口不写死 + 占用顺延 + S 方案部署形态）
- **改了什么**：新增 `netconfig.py` —— 监听地址四级解析（命令行 `--host/--port` → 环境变量 `PLANT_HOST/PLANT_PORT` → **运行位置同级 `config.ini`** → 默认 `0.0.0.0:8090`），首启自动生成 config.ini（含中文说明段），端口被占按 `8090→8091→…` 顺延最多 5 个；`run_exe.py` 重写入口：打印横幅（监听地址、**给别人用的实际 IP**、数据文件夹真实路径、配置来源、顺延记录）并同步追加到 `logs/startup.txt`；新增 `--autostart / --no-autostart / --print-autostart`（写 Windows 启动文件夹的 `.vbs`，免提权，**不在本机执行安装**）；`README.md` 开头加「部署形态（S 方案，勿改）」；`static/labels.html` 贴纸加一行「若换服务器 / 换端口，需重新打印」并在提示里写明贴纸从服务器那台机打开。
- **为什么**：厂方 定案走单服务器 —— 一台常开机装 exe，其他设备只开浏览器；那端口与地址就不能写死（8090 可能被人占、以后可能上反代）。S 方案下"多台各装一份 exe = 数据分裂"必须写在 README 最前面，这是 厂方 点名要显眼的一句话。

## 2026-12-04 06:4x（内部工单 · 需求 B：分发包与发布检查单，**只准备不发布**）
- **为什么**：厂方 要"放 GitHub 可以 download"。但**仓库名与可见性要他先定**——公开不可逆，且包内只有角色头没有真登录，所以我把资产与步骤备齐、**一个 push 都不做**。

## 2026-12-04 06:4x（内部工单 · 需求 A：打包 exe + 数据目录自动落位）
- **改了什么**：新增 `paths.py`（数据目录解析：`PLANT_DATA_DIR` → exe 同级 `data/` → `%LOCALAPPDATA%\FacilityInspect\data`，并带"能不能真写"的探测）、`boot.py`（建表→幂等迁移→建 data/backups/logs→无设备时灌一次示例→打印落位；`safe_print` 兜住非 UTF-8 控制台）、`run_exe.py`（exe 入口，`uvicorn.run(host, port)`，默认 `0.0.0.0:8090`，`PLANT_HOST/PLANT_PORT` 只作逃生口）；`db.py` 的 `DATA_DIR/DB_PATH/DATA_REASON` 改走 paths；`.gitignore` 追加 `dist/`、`build/`、`.venv-build/`、`tmp/`。

## 2026-12-04 06:4x（内部工单 · 需求 C：机器资料自编辑）
- **改了什么**：新增 `api_master.py`（246 行，独立 router）——`POST/PATCH/DELETE /api/equipment`、`POST/PATCH/DELETE /api/check-items`、只读 `GET /api/check-items/list`；`DELETE` 一律翻译成 `is_active=0` 软停用，**全模块没有任何 DELETE FROM**；`db.py` 加 `has_column()` + 幂等 `migrate()`（给老库 `ALTER TABLE check_items ADD COLUMN is_active`，重复跑返回 `[]`），SCHEMA 同步带上该列；`/api/equipment` 回传 `is_active` 并支持 `?all=1`；`auth.py` 把 `require_manager` 抽成公共模块（app.py 与 api_master.py 共用同一把闸，不再复制两份）；前端新增 `static/master.js` + `/dashboard` 的「机器资料」两张可编辑表（＋加一台 / ＋加一项 / 改 / 停用·启用 / 显示已停用）。
- **为什么**：厂方 要"可以自己 edit 想要的机器 data"。不改 `is_active` 而做真删会断读数链（`readings` 外键引用主数据），且 厂方 明确历史不能断。校验：数值项 min/max 必填且 min<max；code 唯一（冲突 409 带可读文案）；select 的 options 至少 1 项且首项=正常态；改 min/max/options/input_type 后自动 `logic.recalc_out_of_range()` 重算历史标记（判定口径仍只有 `logic.judge()` 一处）。

## 2026-12-03 23:5x（内部工单 · 补正 ④：基线备份不再被 KEEP 吃掉）
- **改了什么**：`scripts/backup.sh` 加 `BASELINE=1` 开关 → 生成 `backups/baseline-<时间戳>.db`；KEEP 清理段套上 `if [ "$PREFIX" = "plant-" ]`，**baseline- 前缀永不淘汰**；日志行同时输出「滚动份数 / 基线份数」；文件头注释与 README §2 同步（含"为什么要这个前缀"那句）。清单加 5.15。

## 2026-12-03 23:3x（内部工单 · 补正 ①：qrcodejs provenance 写清楚）
- **改了什么**：重写 `static/vendor/qrcode.min.js` 头部注释，把**两个不同的数**分列写死：上游库体 19,927B / sha256 `c541ef06327885a8415bca8df6071e14189b4855336def4f36db54bde8484f36`；盘上整文件 21,250B / sha256 `37d385ac…`（= 头注释 1,323B + 库体 19,927B）；并列出三个取回 URL（jsdelivr gh @master、raw.githubusercontent master、npm 镜像 qrcodejs2@0.0.2）——现拉现比，三者字节数与 sha 完全相同，且与盘上"去掉头注释后的库体"逐字节相同（`_android` 段偏移 16,663 处内容一致）。库代码一行未改、未打补丁。

## 2026-12-03 23:2x（内部工单 · 行尾修正）
- **改了什么**：`README.md` 全量转 LF；`.gitattributes` 增 `*.md/*.py/*.html/*.css/*.sh text eol=lf`（vendored JS 仍 `-text`、png/db 仍 `binary`）。
- **为什么**：上一笔提交 README 显示 **248 行改动**，忽略行尾后真实内容差异只有 **21 行** —— 因为我用 `newline=""` 写回时把 CRLF 插进了一个 LF 文件，形成**混合行尾**，git 对混合行尾不做归一化，于是整文件被判为改动。这种假 diff 会把 code review 的水淹掉。

## 2026-12-03 23:1x（内部工单 · F3 + 一处我自己踩的 404）
- **改了什么**：新增 `api_alerts.py`（`GET /api/alerts?since=<ISO8601 带时区>`，只读，按 `readings.is_out_of_range` 过滤 + 展开设备/基准/填报人/`dedup_key`）；`app.py` 挂 router 并把**页面路由改为由 `PAGES` 单点生成**；`.gitattributes`（`static/vendor/* -text`、`*.png/*.db binary`）；README 新增 §5.1 告警口径（去重放调用侧：`alerts_sent(dedup_key PRIMARY KEY)` + `INSERT OR IGNORE` + 5 分钟轮询，app 内不自建 SMTP/机器人）、§1 补 `/labels` 与 QR 链接说明、§6 补第 11/12 条；`docs/test-checklist.md` 新增 T5 共 12 行（含 1 行 N-A：真机扫码未做）并回填 T4 的 4.2/4.3/4.4 结果。
- **为什么**：F3 要求只读告警接口且判定口径唯一（`logic.judge()` 写库，alerts 不再判一遍）。拆成独立模块是因为把端点直接写进 `app.py` 后它涨到 **346 行**，破了规格「app.py ≤300 行，超了就拆」。`/labels` 一开始 **404**：`PAGES` 加了条目但路由是 4 个写死的装饰器 —— 两处维护必然漏，故改成单点生成并留注释。`.gitattributes` 是因为本机 `core.autocrlf=true`，vendored 库检出时会被改成 CRLF，破坏「字节数 + sha」的 provenance。

## 2026-12-03 23:1x（内部工单 · F1 第 2 步）
- **改了什么**：新增 `static/labels.html`（A4 贴纸打印页：6 台设备中文名+编号+QR+「扫码=直接打开本机当天填报表」，顶部一个 base URL 输入框，默认 `location.origin`、本机回落到 `http://<服务器IP>:8090`，改一下就重画全部 QR；`@media print` 隐藏操作区、`break-inside:avoid` 保证一张贴纸不跨页）；本地化 `static/vendor/qrcode.min.js`（19,927B 库体，sha256 `c541ef06…`，文件头写明「抄自 https://github.com/davidshimjs/qrcodejs （MIT, Copyright (c) 2012 davidshimjs）」与取回路径，并与 npm 镜像 `qrcodejs2@0.0.2` 逐字节相同时才落地）；`app.py` 的 `PAGES` 加 `/labels`。
- **为什么**：厂方 要「打印贴车间、扫码就填」；引 CDN 在断外网的车间会白屏，故必须本地化并留 provenance。FEATA 调研 F1 推荐 qrcodejs（★14311、MIT、单文件无依赖）。

## 2026-12-03 23:0x（内部工单 · F1 第 1 步）
- **改了什么**：`static/entry.html` 支持 QR 链接直达 —— 解析 `?eq=<设备code 或 id>&date=today`，命中即选中该设备并加载当天表单，顶部给「扫码直达：<设备名> · <日期>」绿条；编号找不到时列出全部可选编号并回落默认设备（不白屏）；`date` 非 `today` 时明确提示"录入页固定填报今天"。
- **为什么**：车间手机扫码就该落到那台机当天的表单，不该让人在 6 个大按钮里找；FEATA 调研 F1 判定「做」（约 20 行解析）。

## 2026-12-03 22:3x（B 段准备）
- **改了什么**：新增 `docs/deploy.md`（Cloudflare Named Tunnel + Access 全手册，含「你还没有域名」的第 0 步）；`D:	ina-tools\cloudflared.exe` 下载到位（2026.11.2，55,470,800B，sha 前缀 `555b46c85582461d`）；应用侧外网适配**实测审计**（相对路径 0 硬编码、无 cookie、无重定向、无 3xx）。
- **为什么**：厂方 选「只要 8090 新 app」上外网、且答「还没有域名」；手册里的服务命令按本机实为 Windows 11（无 systemd）写，并实测了 `--config` 参数位置与 cert.pem 查找路径两个真坑。

## 2026-12-04 —— （待填）内部工单
- **改了什么**：`logic.py` `daily_diffs()` 增加跨缺天识别（`gap_Nd` + `per_day`），`static/chart.html` 累计柱跨天窗标橙色 `#f59e0b`；README §6 补第 10 条。
- **为什么**：原实现 `prev` 取列表中前一个点而非日历前一天，缺天填报会把两天的用电量算进一天，电表/太阳能日差值柱与「当月 vs 上月同期」虚高。来源＝审计复核 8 条中唯一成立的一条。

## 2026-12-03 22:2x
- **改了什么**：项目结构补 `docs/`、`scripts/`、`backups/`；新增 `README.md` 的备份与「加设备/加检查项」两节、`CHANGELOG.md`、`docs/decisions.md`、`docs/test-checklist.md`、`scripts/backup.sh`、`.gitignore`；**本目录单独 `git init`**（父目录 `<工作目录>` 是钱线大仓，已核实它跟踪本目录 0 个文件）。
- **为什么**：厂方 要「以后好改」——决定与改动原因不能只留在聊天记录里；且必须避免把 Web app 的提交混进交易代码仓。

## 2026-12-03 22:11
- **改了什么**：`run.ps1` `$Bind` 默认 `127.0.0.1` → **`0.0.0.0`**；README §1/§3 同步（原来 §3 与 §1 自相矛盾）。

## 2026-12-03 22:1x
- **改了什么**：开机自启改用**启动文件夹脚本** `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\PlantInspectWeb.vbs`（455B）。
- **为什么**：`Register-ScheduledTask`（SYSTEM 主体）与 `schtasks /SC ONLOGON` 两条路均 Access denied（未提权）；启动文件夹免提权可达。

## 2026-12-03 21:47
- **改了什么**：首版交付。`app.py`(284 行) / `db.py`(73) / `logic.py`(262) / `seed.py`(234) / `static/` 三页 + 本地化 `chart.umd.min.js`(205,889B) / `data/plant.db`（6 台设备、22 检查项、258 条演示读数覆盖 11-01→12-03）。
- **为什么**：厂方 下令做 self-hosted 厂务点检记录与图表网页应用。

## 2026-12-03 21:35
- **改了什么**：立项，工单 `内部工单` 入板（kind=business、P2）。
- **为什么**：需求来自 厂方 直接下令；技术路径（FastAPI + SQLite + 零构建）依据实机核查（fastapi 0.139.0 已装、8090 空闲、C 盘 88% 满故放 D 盘）。

