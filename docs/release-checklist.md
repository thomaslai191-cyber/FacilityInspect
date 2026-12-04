# 发布检查单（GitHub 分发）—— 只做准备，**发布动作等 Thomas 点头**

## 0. 现状（12-04 06:56 KL 实测（含端口可配与顺延改造后重打））
| 项 | 值 |
|---|---|
| exe | `dist/FacilityInspect.exe` 17,223,896 B（PyInstaller 6.22.3 --onefile，Python 3.14.7 venv） |
| exe sha256 | `dff7335e72b0c65eb7134dbdf672501595a9e703e28636ee84ffa94ca071238e` |
| 发布包 | `release/FacilityInspect-win64.zip` 17,001,393 B |
| 包 sha256 | `e7677d693617a8696762844d6f801ed66596a31ea5a50a1217c42bb6713223d6` |
| 包内容 | `FacilityInspect.exe` + `README.txt`(1,382B) + 空 `data/` |
| 旁证 | `release/SHA256SUMS.txt`（**不入 zip**，否则自我哈希对不上） |

## 0.5 部署形态（Thomas 12-04 定案，取代此前"单服务器"口径）
- **一台电脑一份 exe = 这台电脑自己的服务器 + 自己的库**（`data/plant.db` 在 exe 旁边）。原话：
  「谁家的电脑下载安装，谁家的电脑就有自己的服务器」「这个不是我个人用的，我要公布大家的」。
- 同一台机器上的其他人 / 同网段的手机，用浏览器访问**启动横幅打印出来的实测地址**
  `http://<服务器IP>:<端口>/entry`（端口被占会自动顺延，横幅与 `data/logs/startup.txt` 都会写最终值）。
- **各实例数据暂不相通**（跨机汇总 = 后续 F4，等 Thomas 定）。不要写"禁止多台各装"——一机一份就是设计。
- 保留的有用能力：端口四级解析与占用顺延、`config.ini` 首启自动生成、数据目录三级解析、
  `--autostart` 可选开机自启、QR 贴纸「换机器/换端口需重新打印」。

## 1. 发布前必须有人定的三件事（我不替 Thomas 决定）
1. **仓库名**（建议 `facility-inspect`）。
2. **可见性**：**私有优先**。公开 = 不可逆，且包里没有真登录（只有 `X-Role` 头），公开仓 + 无认证 = 任何人都能拿到可写的内部点检系统。
3. **版本号**：建议首个 `v1.0.0`；命名规则 `v主.次.修`，exe 内不写版本字符串（PyInstaller 元数据可后补）。

## 2. 建库与传资产（等点头后照做）
```bat
cd /d D:	ina-tools\plant-inspect
git init -b main                :: 本目录已是独立仓，勿与父仓 D:	ina-tools 混
git remote add origin https://github.com/<org>/facility-inspect.git
git lfs install                 :: 17MB 资产建议走 Release 资产而非 git 对象
git push -u origin main         :: 只推源码；dist/ build/ release/ 已在 .gitignore
```
Release 资产用 `gh`（GitHub CLI）或网页上传：
```
gh release create v1.0.0 release/FacilityInspect-win64.zip release/SHA256SUMS.txt ^
  --title "FacilityInspect v1.0.0" --notes "双击即用，数据存 exe 同级 data/；车间手机按 IP 访问 8090"
```

## 3. 发布后自检（每条都要贴输出）
- `gh release view v1.0.0 --json assets` 里资产大小与本地一致；
- 换一台**没装 Python** 的机器下载 zip → 解压 → 双击 → `curl http://127.0.0.1:8090/entry` = 200；
- 该机的 `data/` 自动生成、`plant.db` 出现、重启后数据还在；
- 手机与电脑同网段时 `http://<电脑IP>:8090/entry` 能打开并提交一条。

## 4. 还没做的事（别当成已完成）
- **代码签名**（SmartScreen 会拦"未知发布者"）——需证书与钱，未批。
- **真认证/TLS**——exe 是 http 明文 + 角色头，跨网段或上公网前必须补。
- **自动更新**——没有；换版本靠重新下载。
- 系统检查员的 03:30 班已把 T1.9–1.11 跑过，但**没在真机双击过 exe**（本轮只在 D:	mp-exe-test 实测了三条数据目录路线）。
