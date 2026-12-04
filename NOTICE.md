# Third-party notices

本产品在源码或打包产物中包含以下第三方组件。逐条列许可与上游，方便合规复查。

| 组件 | 用途 | 许可 | 上游 | 本机/包内落地形态 |
|---|---|---|---|---|
| FastAPI | Web 框架（接口层） | MIT | https://github.com/fastapi/fastapi | pip 依赖，随运行环境安装 |
| Uvicorn | ASGI 服务器 | MIT | https://github.com/encode/uvicorn | pip 依赖；exe 内打包进单文件 |
| Pydantic | 请求体校验（FastAPI 依赖） | MIT | https://github.com/pydantic/pydantic | pip 依赖 |
| Chart.js | 趋势图与基准带绘制 | MIT | https://github.com/chartjs/Chart.js | **本地文件** `static/vendor/chart.umd.min.js`，205,889 B，sha256 `206b6e8bb00fc7bb…`（v4.4.7 UMD） |
| qrcodejs | 设备贴纸上的二维码生成 | MIT（Copyright (c) 2012 davidshimjs） | https://github.com/davidshimjs/qrcodejs | **本地文件** `static/vendor/qrcode.min.js`，**上游库体 19,927 B**，sha256 `c541ef06327885a8415bca8df6071e14189b4855336def4f36db54bde8484f36`；文件内另加 1,323 B 来源注释（注释不参与库体哈希） |
| starlette / anyio / click / h11 等 | FastAPI/Uvicorn 的传递依赖 | 各自 MIT/BSD/ISC | 见各包 `METADATA` | pip 依赖 |
| Python 运行时 | exe 内嵌的解释器 | PSF License（Python 3.x） | https://www.python.org/ | PyInstaller `--onefile` 打包进 exe，不单独分发源码 |
| SQLite (stdlib `sqlite3`) | 数据存储 | Public Domain | https://www.sqlite.org/ | Python 标准库模块 |

**离线暂存**：`static/offline.js` 为手写实现，未引入任何第三方包；其中"把 IndexedDB 请求包成 Promise"
的做法参考了 https://github.com/jakearchibald/idb （ISC License）的公开思路，**未复制其代码、未引入其发行物**。

**没有使用的东西（免得误查）**：不含 jQuery、不含 npm 依赖目录、不含任何 CDN 引用；
所有前端资源都是随包的本地文件，断网可用。
