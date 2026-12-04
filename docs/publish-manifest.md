# 发布清单（publish manifest）—— 公开仓要放什么、不放什么、为什么

**目标仓**：`Tmas/FacilityInspect`，**public**（Thomas 12-04 指定，公开不可逆）。
**发布动作**：由维护者亲手做（建仓 / push / 建 Release）；本文件只保证"发出去的东西是干净的"。

## 1. 为什么不能直接把现有仓 push 出去（关键一条）
现有工作仓的历史里带着内部信息：实测 **32 个历史对象含内网网段字样**（192 点 168 开头的四段地址），另有内部工单文档的绝对路径、
内部工具名与 bot 标识。public 之后**删不掉**（fork/镜像会永久留存）。

⇒ 发布物必须是**一个全新的单提交**，内容 = 下面白名单，且经过脱敏与自检。

## 2. 生成方式（工程侧已做，维护者只需 push）
```bat
cd /d <工作目录>\plant-inspect
python scripts/make_public.py        :: 产出 <工作目录>\<发布目录>（脱敏 + 白名单 + 自检 0 命中）
```
脚本做三件事：① 按白名单复制；② 文本文件跑替换表（内网四段地址→`<服务器IP>`、个人路径→`%USERPROFILE%`/
`%LOCALAPPDATA%`、内部文档绝对路径→"（内部工单文档，不随包发布）"、内部人名/工具名→中性称呼）；
③ 对输出目录跑禁止词扫描，**有任何命中就 exit 1**（不产出可用目录）。
脚本自身**不随包发布**——它的规则表里必然写着要藏的东西。

## 3. 发布内容白名单（40 项）
源码：`app.py` `api_alerts.py` `api_master.py` `auth.py` `boot.py` `db.py` `logic.py`
`netconfig.py` `paths.py` `seed.py` `run_exe.py` `requirements.txt` `run.ps1` `verify.sh`
前端：`static/{app.css,entry.html,chart.html,dashboard.html,labels.html,master.js,offline.js}`、
`static/vendor/chart.umd.min.js`、`static/vendor/qrcode.min.js`
文档：`README.md` `CHANGELOG.md` `LICENSE` `NOTICE.md` `.gitattributes` `.gitignore`
`docs/{release-checklist.md,test-checklist.md,decisions.md,publish-manifest.md}`
脚本：`scripts/backup.sh`
截图（只发公开版；编号即文件名前缀）：`screenshots/01,06,14,15,16,17,18,19`
其中 **15/16/17/18/19 是专门重拍的公开版**：base URL 用 `http://SERVER-IP:8090` 占位、
机器资料表用干净种子数据、跨天柱用真实日期（12-02 缺报）、趋势红点用种子自带的 33.1 异常。
原 `04/10/11` 里含测试脏数据（120 测试值、1999 合成日期、999 并发测试值），**留在内部仓作证据，不进公开包**。

## 4. 明确不发
| 不发 | 原因 |
|---|---|
| `data/`、`*.db`、`logs/`、`backups/`、`tmp/`、`__pycache__/`、`.venv-build/`、`build/` | 数据与本机构建环境；库里有演示/测试读数 |
| `dist/`、`release/*.zip` | 17MB 二进制走 Release 资产，不进 git 对象 |
| `pb-plant-verify.txt`、`data/demo-checksum.txt` | 内部验收转储，含内部路径 |
| `docs/deploy.md` | Cloudflare 隧道内部运维笔记（该路线已降级为可选，且含本机路径与操作细节） |
| `screenshots/00,02,03,04,05,07,08,09,10,11,12,13` | 00/05 是缺陷现场对照；04/10/11 含测试脏数据（120 测试值、1999 合成日期、999 并发值）；12/13 含内网地址与测试行 —— 全部由 15–19 公开版取代 |
| `scripts/make_public.py` | 规则表本身含内部路径与网段 |

## 5. 维护者发布步骤（等脱敏自检 0 命中后执行）
```bat
cd /d <工作目录>\<发布目录>
git init -b main
:: 作者身份必须是对外身份，不要用本机内部账号名（提交元数据也是公开内容）
git -c user.name="Tmas" -c user.email="<Thomas 的公开邮箱>" add -A
git -c user.name="Tmas" -c user.email="<Thomas 的公开邮箱>" commit -m "FacilityInspect v1.0.0 - 厂务设备日常点检（self-hosted exe + FastAPI）"
git remote add origin https://github.com/Tmas/FacilityInspect.git
git push -u origin main
gh release create v1.0.0 <工作目录>\plant-inspect\release\FacilityInspect-win64.zip <工作目录>\plant-inspect\release\SHA256SUMS.txt ^
  --title "FacilityInspect v1.0.0" ^
  --notes "下载后三步：解压 → 双击 FacilityInspect.exe → 用手机开启动横幅上打印的地址"
```
发布后请回读并留档：仓库 URL、`git log --oneline`（应只有 1 条）、`gh release view v1.0.0 --json assets`
的资产名与字节数、`git ls-files` 与本文件 §3 白名单逐条对照。

## 6. 公开前仍需 Thomas 知情的两件事
1. **没有真登录、没有 TLS**：公开的是源码与安装包，**数据不上传**（只在各台电脑自己的 `data/`）。
   但代码里 `X-Role: manager` 这个"管理者"判定是可伪造的 —— 文档已写明，正式用要换认证。
2. **占位基准**：预置的 min/max（如空压机 35–40 bar）是示例占位值，不是厂务确认值；README/CHANGELOG 都写了。
