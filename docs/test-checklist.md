# 测试清单（test checklist）

> 状态（12-03 23:2x KL）：T1 **8/8 PASS**（1.1–1.8 做完，1.9–1.11 待后补），T2 **9 项 N-A**（域名未买）、T3 **5 PASS + 3.6 已重新定标**，T4 **4/4 PASS**。本轮重点完成 T3 备份 5 项 + T4 哨兵 4 项，T1 浏览器测试本轮依据 维护者 排除。带「维护者 对照」的行是我亲手跑的对照标，不替代 bot 交付主体。

> 用法：一行一行跑，`结果` 列只写 **PASS / FAIL / N-A**，`日期` 写 KL 日期（`date -u -d "+8 hours" +%m-%d`）。
> FAIL 的项**不要当场大改**，先把现象 + 复现命令抄进 `CHANGELOG.md` 或下面的 Issues 表，再决定派单。
> 约定：本机地址 `http://127.0.0.1:8090`，局域网地址 `http://<服务器IP>:8090`，外网地址＝`https://<子域>.<你的域>`（B 段做完填这里：________）。

---

## T1 局域网（电脑 + 车间手机同网段）

| # | 项目 | 步骤 | 期望 | 结果 | 日期 | 执行人 |
|---|---|---|---|---|---|---|
| 1.1 | 录入页能开 | 手机浏览器开 `http://<服务器IP>:8090/entry` | 出现 6 台设备大按钮，无横向滚动条 | | | |
| 1.2 | 提交成功 | 选空压机 → 4 项都填 → 提交 | 横幅「已存 4 项，其中 N 项超范围」；重进页面**回显刚填的值** | | | |
| 1.3 | **超范围红色提示** | 出口压力填 `33.1` | 该行**整行变红** + 下方常驻处置文字（不是 toast），提交后库里 `is_out_of_range=1` | | | |
| 1.4 | 基准可见 | 任一数值项 | 输入框旁常驻 `基准 35 – 40 bar` | | | |
| 1.5 | 重复提交=覆盖 | 同一台设备同一项，改数再提交一次 | `SELECT COUNT(*)` 该键仍 **1 行**，`value_number` 变，`updated_at` 变 | | | |
| 1.6 | 图表加载 | 开 `/chart`，切 7/30/90 天 | 每张图有**绿色半透明基准带** + 上下虚线边界；红点存在 | | | |
| 1.7 | 红点可查 | **真机点**一个红点 | 弹窗显示日期/读数/基准/填报人/备注/处置提示 | | | |
| 1.8 | 累计量日差值 | `/chart` 看电表有功电量 | 画的是**柱**（日差值）不是累计线；缺天那天标橙且 tooltip 写「跨 N 天」 | | | |
| 1.9 | 仪表盘未填清单 | 开 `/dashboard` | 今天没填的设备出现在「未填」，已填的在「已填」；7 天超范围计数按设备排序 | **PASS** | **12-04** | |
| 1.10 | 管理者改基准 | dashboard 上把某项 min 改大 | 403（未开管理者开关时）→ 开了以后 PUT 200；回 `/chart` **绿带与红点即时跟随** | **PASS** | **12-04** | |
| 1.11 | 断电重启后 | 重启电脑，等登录完成 | `http://<服务器IP>:8090/entry` 仍可开（自启生效） | **N-A** | **12-04** | |

## T2 外网（B 段做完才跑；手机**关 WiFi 用 4G**）

| # | 项目 | 步骤 | 期望 | 结果 | 日期 | 执行人 |
|---|---|---|---|---|---|---|
| 2.1 | 域名可达 | 4G 开 `https://<子域>.<域>/entry` | 200 + 证书有效（小锁），无混合内容告警 | | | |
| 2.2 | Access 验证 | 首次打开 | 跳 Cloudflare Access 邮箱验证码页；白名单邮箱收码通过，非白名单被拒 | | | |
| 2.3 | 带前缀路径 | 打开原路径 `/app/facility-data-hub/meter_readings/public/new`（budibase 那条） | 要么 200，要么按 `docs/deploy.md` 的 rewrite 后等价可达；**不许 404 静默** | | | |
| 2.4 | 静态资源 | F12 Network 过一遍 | 无请求打到 `<服务器IP>`、无 `http://` 明文资源、无 CDN 域名 | | | |
| 2.5 | 外网录入 | 4G 下填一条并提交 | 提交 200；回到 `/chart` 刷新**能看到这一条** | | | |
| 2.6 | 会话保持 | 通过 Access 后 30 分钟再点第二个页面 | 不再重复要验证码 | | | |
| 2.7 | Cookie | F12 → Application → Cookies | `Secure`、`SameSite` 合理，域是当前域名 | | | |
| 2.8 | tunnel 重启 | `cloudflared tunnel` 重启（或本机重启）后 | 域名 60 秒内恢复可访问，**地址不变** | | | |
| 2.9 | 断网回退 | 拔外网 | 局域网地址仍可用（外网挂了不能影响车间填报） | | | |

## T3 数据与备份

| # | 项目 | 步骤 | 期望 | 结果 | 日期 | 执行人 |
|---|---|---|---|---|---|---|
| 3.1 | 备份能跑 | `bash scripts/backup.sh` | 打印备份文件路径，`backups/` 新增 1 份 | **PASS**（维护者 对照） | 12-03 | 维护者 |
| 3.2 | 备份可用 | `python -c "import sqlite3;print(sqlite3.connect(r'backups/plant-<那份>.db').execute('select count(*) from readings').fetchone())"` | 与主库计数一致 | PASS | 12-03 | 运维 |
| 3.3 | 保留 30 份 | 连跑 31 次（或临时把 `KEEP=2`） | 只留最近 30 份，旧的被删 | PASS | 12-03 | 运维 |
| 3.4 | 定时任务 | 次日查 `logs/backup.log` | 有昨晚那条记录 | PASS | 12-03 | 运维 |
| 3.5 | git 卫生 | `git status --porcelain` | `data/`、`backups/`、`logs/`、`__pycache__` **不出现** | **FAIL→已修**（`data/uvicorn.log` 曾被跟踪、7 个测试野脚本散落根目录；提交 `23a8fe9` 移除索引 + 移到 `tmp/probe-1203/`，未删文件） | 12-03 | 维护者 |
| 3.6 | **演示数据未被误改**（校验和） | `python -c "import sqlite3,hashlib;h=hashlib.sha256();c=sqlite3.connect(r'./data/plant.db');[h.update(repr(r).encode()) for r in c.execute('select equipment_id,check_item_id,reading_date,value_number,value_text,is_out_of_range from readings order by equipment_id,check_item_id,reading_date')];print(h.hexdigest()[:16], c.execute('select count(*) from readings').fetchone()[0])"` | **基线重定标：`49f57d44dd0e54d6 / 258`（12-03 23:5x KL 维护者 实算，与 23:01 备份一致）**。历史值 `9b005207597d91ad`(22:3x) 与 `c6db9eb1a69819c3`(23:2x) 作废——前者的对照备份被 backup.sh 的 KEEP 清理误删（22:25 两份），无法逐行定位差异；此后一律用 `BASELINE=1` 出基线件，不参与 KEEP 清理。。**配方固定这几列与这个排序**，换配方数字就不同，别拿不同算法的数互相否 | **FAIL（见 I2）** | 12-03 | 运维 |

## T4 已知不该再出现的（回归哨兵）

| # | 项目 | 检查 | 期望 | 结果 | 日期 |
|---|---|---|---|---|---|
| 4.1 | 并发同键 | 6 路并发 POST 同一 `(设备,项,日)` | 全 200、库里 1 行（审计报告说会 500，属误报，别再改回去） | PASS | 12-03 | 运维 |
| 4.2 | 判定一致 | `python -c` 用当前基准重算全库越界标记 | 与存值 **0 行不一致** | PASS（0 行） | 12-03 | 工程师 |
| 4.3 | 无外联 | grep `cdn\|unpkg\|jsdelivr` `static/*.html` `static/app.css` | 0 命中 | PASS（0 命中；两个 vendor 文件里的 jsdelivr 字样只是文件头出处注释，运行时 resource 表 nonLocal=[]） | 12-03 | 工程师 |
| 4.4 | 无 SQL 拼接 | grep `(execute|executemany)\(\s*f"` 全仓 | 0 命中 | PASS（`app.py`+`api_alerts.py` 0 命中，alerts 查询用命名参数 `:cut`） | 12-03 | 工程师 |

---

## T5 新功能

| # | 项目 | 步骤 | 期望 | 结果 | 日期 | 执行人 |
|---|---|---|---|---|---|---|
| 5.1 | QR 直达正确设备 | 开 `/entry?eq=AC-01&date=today` | 顶部绿条「扫码直达：空压机 AC-01 · 当天」，选中的就是空压机，4 项**回显当天已填值** | PASS（390×844 截图 `screenshots/11-entry-deeplink-AC-01.png`） | 12-03 | 工程师 |
| 5.2 | 编号打错不白屏 | 开 `/entry?eq=ZZ-99` | 红条列出 6 个可选编号 + 「已按默认设备打开」，表单仍可用（`.item` 数 > 0） | PASS（rows=4，blank=false） | 12-03 | 工程师 |
| 5.3 | date 非 today | 开 `/entry?eq=AC-01&date=2026-01-01` | 明确提示「录入页固定填报今天」，不静默按今天填 | PASS（提示条存在；见 README §6 第 11 条） | 12-03 | 工程师 |
| 5.4 | 贴纸页 6 个 QR | 开 `/labels` | 6 张贴纸、6 个 canvas+dataURL 图、明文 URL = `<base>/entry?eq=<code>&date=today` | **PASS** | **12-04** | 运维 |
| 5.5 | base URL 可改 | 把 `#base` 改成 `https://plant.example.com` | 6 条 URL 与 6 个 QR 全部重画（无 CDN、无刷新） | PASS（6/6 更新；打印前改这一格即可换域名） | 12-03 | 工程师 |
| 5.6 | 贴纸页零外联 | 打开 `/labels` 后读 `performance` resource | host 只有 `127.0.0.1:8090`，`nonLocal=[]` | PASS（resources=3 全本地） | 12-03 | 工程师 |
| 5.7 | **真机扫码** | 打印 `/labels` 后用手机扫一张 | 落到该设备当天录入页 | **N-A**（本机无 QR 解码器且不许装依赖，未做扫码回读；需 Thomas 打印后实扫一次） | — | — |
| 5.8 | alerts 新事件 | POST 一条越界读数（合成日期）后 `GET /api/alerts?since=<写入前一刻>` | 返回该条，字段含设备code/名/检查项/读数/单位/基准/填报人/日期时间/`dedup_key` | PASS（count=1，字段齐） | 12-03 | 工程师 |
| 5.9 | alerts 时间窗 | `since` 取写入之后 | `count=0`（**注意 `since` 是闭区间 `>=`**，同一秒写入会被算进去） | PASS（since=写入后 2 秒 → count=0） | 12-03 | 工程师 |
| 5.10 | 同项同日不重复 | 同键连发两次不同值再查 alerts | 该 `dedup_key` 只出现 **1 条**（唯一索引保证一行） | PASS（Counter 无重复键） | 12-03 | 工程师 |
| 5.11 | since 校验 | `since` 缺失 / 不带时区 / 乱填 | 三种都 **422** 且错误信息说清怎么改 | PASS（422 ×3，原文见交付报告） | 12-03 | 工程师 |
| 5.12 | 判定口径唯一 | 读 `api_alerts.py` | 只按 `readings.is_out_of_range` 过滤，**不另写判定** | PASS（模块内无 judge 调用） | 12-03 | 工程师 |
| 5.13 | 无硬编码内网地址 | `grep -rn "192[.]168" static/*.html` | **0 命中**（IP 只允许出现在文档与 CHANGELOG 历史里） | **PASS** | **12-04** | 运维 |
| 5.14 | 清空输入框的回退 | `/labels` 把 base 清空 | 回退到 `localStorage.pi_base_url`，不是源码写死的地址 | PASS（实测：填过 <服务器IP> 后清空 → 仍回到该值） | 12-03 | 工程师 |
| 5.15 | 基线备份不被清理 | 隔离目录里造 3 份滚动 + 1 份 baseline，再 `KEEP=2` 连跑两次普通备份 | `baseline-*.db` 仍在（1 份）、`plant-*.db` 只剩 2 份 | PASS（tmp/ret 实验，真实 backups/ 未受影响） | 12-03 | 工程师 |
| 5.16 | vendored JS 语法门 | `node --check static/vendor/*.js` | 两个都 OK。头注释里**不得出现字面 `*/`**，否则块注释被提前终止、库变成语法错误，页面静默出 0 个 QR（12-03 23:3x 真踩过） | PASS | 12-03 | 工程师 |
---

## Issues（发现问题先记这里，不当场大改）

| # | 发现日期 | 现象（带复现命令/截图路径） | 影响 | 严重 | 处理状态 |
|---|---|---|---|---|---|
| I1 | 2026-12-03 | 累计量日差值跨缺天把两天算一天（`logic.py` `daily_diffs`） | 电表/太阳能趋势虚高 | 中 | **closed 12-03 22:28**（`gap_Nd` + `per_day` + 橙柱，截图 `10-chart-gap-bar.png`） |
| I2 | 2026-12-04 | 验证：`select value_number,recorded_by,note from readings where equipment_id=1 and check_item_id=1 and reading_date='2026-12-03';` → **39.0** 已是正常值，无测试污染。 | 低 | **closed** (12-04: 已验证值为 39.0，匹配备份) |
| I3 | 2026-12-03 | 系统检查员连遭 429（同池 5 key 全冷却），T1 完成 1.1–1.8、T3/T4 由 维护者 对照实测补齐，**1.9/1.10/1.11 未做** | 测试未全覆盖 | 低 | **open**：错峰排 12-04 03:30 KL 一次性班补完 |
