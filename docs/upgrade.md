# 升级与回滚 / Upgrade & Rollback

面向对象：厂里管这台电脑的人（IT）。**先看第 0 节，再动手。**

---

## 0. 三句话结论 / Three things to know

1. **换 exe 不会丢数据。** 数据存在 exe 旁边的 `data\plant.db`，新版程序只是读写同一个文件。
   Replacing the exe does **not** touch your data — the database lives in `data\plant.db` next to the exe.
2. **程序每天第一次启动会自动备份一次**，放在 `backups\daily-YYYYMMDD.db`，只留最近 30 天。
   On the first start of each day the app backs itself up into `backups\daily-YYYYMMDD.db` (30 kept).
3. **只有一条命令会删你的记录**：`seed.py --reset`（现在必须再加 `--yes`，而且会先备份）。
   The only command that deletes records is `seed.py --reset` — it now also requires `--yes` and takes a backup first.

---

## 1. 数据到底存在哪 / Where the data lives

优先级（`paths.py`）：

| 顺序 | 位置 | 说明 |
|---|---|---|
| 1 | 环境变量 `PLANT_DATA_DIR` | 只在测试/特殊部署用 |
| 2 | **exe 同级 `data\`** | 正常安装就是这里 ← 你的资料在这 |
| 3 | `%LOCALAPPDATA%\FacilityInspect\data` | 前两者不可写时的兜底 |

启动窗口会打印 `[数据] <实际路径>`，**以那一行为准**。
The startup window prints `[数据] <path>` — that line is the truth.

**整台机器换新**：停程序 → 把整个 `data\` 文件夹拷到新机器同样位置 → 启动。读数、基准、设备、签核全在里面。
To move machines: stop the app, copy the whole `data\` folder, place it in the same relative spot, start.

---

## 2. 升级步骤 / How to upgrade

```bat
:: 1) 停服务（一定要按程序名杀，别只杀端口对应的 PID）
taskkill /F /IM FacilityInspect.exe

:: 2) 手动留一份"升级前"备份（程序也会自动留，但多一份不亏）
copy data\plant.db backups\before-upgrade-%date:~0,4%%date:~5,2%%date:~8,2%.db

:: 3) 用新版 exe 覆盖旧 exe（data\ 与 config.ini 不要动）
copy /Y FacilityInspect.exe d:\FacilityInspect\FacilityInspect.exe

:: 4) 双击启动，看窗口里 [数据] 与 [备份] 两行
```

- 新版启动时会自动做结构升级（例如"一台机器可以有多个采集站号"）。
  升级是**建新表 → 原样搬数据（连 id 一起）→ 换名**，不是删表重建。
  Migrations copy rows verbatim, including `id`, so point lists keep pointing at the right machine.
- 升级前程序会自动写 `backups\pre-migrate-*.db`；**备份失败就不动结构**。
  A `pre-migrate-*.db` is taken before any structural change; if the backup fails, nothing is changed.
- 老版本升级上来后，如果窗口里出现 `[迁移]` 或 `device_connect 重建` 字样，属正常。

---

## 3. 回滚 / How to roll back

**回滚前先把当前库另存一份** —— 否则回滚会覆盖掉"出问题时"的证据，事后查不清是哪一步坏的。

```bat
taskkill /F /IM FacilityInspect.exe
copy data\plant.db backups\suspect-<日期时间>.db        :: 先留证据
copy /Y backups\pre-migrate-20261208_1430.db data\plant.db   :: 再回到升级前
```

选哪份备份：
- 升级后发现问题 → 用 `pre-migrate-*.db`（升级前那一刻）
- 某天误操作 → 用 `daily-YYYYMMDD.db`（那天第一次启动时）
- 跑过 `--reset` → 用 `pre-reset-*.db`

**回滚会连带丢掉"升级之后新加的东西"**（例如升级后才建的第二个站号档案）——
备份点是升级那一刻，不是"现在"。所以回滚前先把当前库另存一份（上面第 1 行命令就是干这个的），
需要的话可以从那份里把新档案手工重建。
Rolling back also reverts anything created **after** that backup point (e.g. unit profiles added post-upgrade) —
that is why you save the current DB first.

想退回旧版程序：把旧 `FacilityInspect.exe` 放回去即可，数据文件不用动。
**但注意**：新结构（多站号）在旧版程序里读得到、写不进第二行 —— 需要回退程序版本时，同时告诉开发者。

To roll back: stop the app, save the current DB as evidence, copy a backup over `data\plant.db`.
Which backup: `pre-migrate-*` (before an upgrade), `daily-*` (start of that day), `pre-reset-*` (before a reset).

---

## 4. 唯一危险命令 / The one dangerous command

```bat
python seed.py --reset            :: 会被拒绝，只报告将删多少行（exit 2）
python seed.py --reset --yes      :: 真删；删前自动写 backups\pre-reset-*.db，备份失败则拒绝执行
```

`--reset` 会 `DELETE FROM readings` 然后重灌示例数据 —— **厂里真实点检记录会一起没了**。
日常运维**不需要**它：补翻译、改基准、加设备都在界面里做。
`--reset` deletes readings and re-seeds demo data. Routine operations never need it.

---

## 5. 备份文件命名 / Backup file names

| 前缀 | 谁写的 | 会被自动清理吗 |
|---|---|---|
| `daily-*.db` | 每日首次启动（本版新增） | **会**，只留最近 30 份 |
| `plant-*.db` | 手动 `scripts/backup.sh` | 会，留 30 份 |
| `pre-migrate-*.db` | 结构升级前自动 | **不会** |
| `pre-reset-*.db` | `--reset --yes` 前自动 | **不会** |
| `baseline-*.db` | 人工定的凭据基线 | **永不删除** |

`baseline-` 不参与清理是硬规定（12-03 曾因清理策略误删过基线）。

---

## 6. 检查备份是好是坏 / Verify a backup

```bat
python scripts\db_baseline.py backups\daily-20261208.db
```
输出三种哈希与行数；`OK|` 开头表示可读且行数正常。三种哈希的**定义写在脚本里**，
不要凭记忆自算一套（12-07 就因为口径不同吵过一轮）。
`scripts/db_baseline.py` prints row/dump/file hashes with the definitions pinned in code.
