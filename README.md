# 通用游戏极速下载助手 · Game & Steam Turbo (v2.2)

一款面向 PC 玩家的轻量化 Windows 桌面诊断与下载加速工具。v2.2 将前端全部状态与 API 编排抽离为**零 DOM 依赖的无 UI 核心层**（`web/js/core/`，可通过 Node 原生单测直接验证），并在其上构建了 **4 套可实时切换的完整 UI 风格 × 浅色/深色双主题（共 8 种视觉模式）**，自动跟随系统 `prefers-color-scheme`，持久化到 `localStorage` 且首屏同步写入零闪屏（FOUC）。

v2.2 完整保留 v2.1 的深模块（Deep Module）后端架构与零回退功能规格（详见 [docs/SPEC.md](./docs/SPEC.md)），覆盖 **「Steam 专项协议调优」「全游戏下载诊断 & CDN 优选」「多线程补丁加速（内置引擎 + 泛用外部下载器适配）」** 三大核心能力。

## 4 套可实时切换 UI 风格（均含浅/深双主题）

4 套风格切换统一收口至侧栏「**设置**」视图；其余主界面右上角（或 Spatial 模式底部悬浮切换舱）仅保留 **浅色 / 深色 / 系统** 快捷切换。

| 风格 | 设计规范与视觉特征 | 壳层与控件形态 |
| :--- | :--- | :--- |
| **Apple** | 遵循 Apple HIG / macOS 桌面规范；克制双层 Liquid Glass（仅侧栏/顶栏），实心高对比卡片与 `#0071ec` / `#0974df` 焦点色 | macOS 统合工具栏、分段控制器（Segmented Control）、圆角开关与微影环 |
| **Material 3** | 遵循 MD3 Q4 2026；5 级翡翠青（Emerald Cyan）Tonal Surface 容器层级，卡片零阴影 | `240px` 展开式导航栏（Expanded Rail）、全胶囊按钮、Connected Button Group 与宽轨 MD3 开关 |
| **Nothing** | 遵循 Nothing 工业极客风；OLED 纯黑 / 纸白单色、点阵画布背景、零阴影/零模糊/零渐变与克制 `#D71921` 信号红 | `Space Mono` 大写标签、`Doto` 点阵大字评分、等线机械进度条与内联状态栏（替代悬浮 Toast） |
| **Spatial** | 遵循 visionOS 空间玻璃规范；环境光场背景、悬浮主玻璃窗与镜面高光薄玻璃内卡 | 独立悬浮 **Leading Left Ornament** 胶囊侧栏 + 底部悬浮 **Bottom Ornament** 风格/主题切换舱 + Gaze Hover |

> 所有风格均通过 `better-ui` 与 `web-design-guidelines` 交互校验：零 Emoji 图标、统一单色矢量图标、`tabular-nums` 等宽数字、完整 `:focus-visible` 与 `prefers-reduced-motion` 支持。

> **AI 生成说明**：本项目的全部核心诊断/优化逻辑、内置多线程分块引擎、本地服务、无 UI 前端核心层、4 套双主题桌面界面、软件图标、打包脚本与文档均**完全由 Google Gemini 生成**。

---

## 技术边界与适用范围（诚实说明）

不同游戏平台的下载协议机制不同，本软件按实际可行性分层加速：

| 能力层 | 适用范围 | 实际提速原理 |
| :--- | :--- | :--- |
| **1. 全游戏下载诊断 & CDN 优选** | **所有游戏/平台通用**（Steam、网易官服、米哈游 HoYoPlay、库洛鸣潮、WeGame、Epic、战网、EA、Riot、Ubisoft 及未知高写盘进程） | 实时采样活跃进程、写入速率、公网 TCP/UDP 连接数、远端 IP 归属地与 Wi-Fi 协商速率；对 CDN 域名多 DNS 并发解析测 RTT/真实吞吐，一键临时绑定本省同网最优节点到系统 `hosts`（自动备份、一键还原） |
| **2. 多线程补丁直链加速** | **明文静态直链类更新器**（内置网易《永劫无间》官服、米哈游《原神》《崩坏：星穹铁道》《绝区零》、库洛《鸣潮》CN/Global + **任意手动 HTTP/HTTPS 直链**） | 绕开启动器单连接/慢 P2P 瓶颈，自动提取官方补丁直链与 MD5，交给**内置原生多线程 Range 分块引擎**（4–32 线程 + 可选直连指定 CDN IP + 自动 MD5/SHA256 校验）或**泛用外部下载器**满速拉取 |
| **3. Steam 专项协议调优** | **Steam**（专有加密 Depot 分块协议，不支持外部下载器接管） | 保留全部 Steam 专项能力：`config.vdf` 下载地区与限速清理、`steam_dev.cfg` 强制 IPv4 / 关 HTTP/2 / 放宽单源 Socket、10 项体检、IPv4 vs IPv6 并发测速与无损回滚 |

> 注：Epic / 战网 / WeGame / EA / Riot 这类专有加密分块平台无法直接把补丁包丢给外部下载器，但依然可以使用第 1 层的 **进程瓶颈诊断 + CDN 节点优选 + 临时 Hosts 绑定 + 网卡/Wi-Fi 体检**。

---

## 核心功能一览

### 1. 全游戏诊断 & CDN 节点优选（v2.0 新增）
- **活跃下载进程实时嗅探**：自动识别常见游戏启动器/更新器及任意高写盘（≥ 1 MB/s）进程，展示公网 TCP 连接数、UDP 端点数、CPU/内存开销、远端 IP 归属地与运营商。
- **自动瓶颈判定**：
  - 单连接限速预警（公网 TCP 仅 1 条且速率偏低）
  - 跨省 / 跨运营商 CDN 调度识别
  - P2P / UDP 单核与内存高开销提醒
  - Wi-Fi 80MHz（`1.2 Gbps`）物理上限提示
- **通用 CDN 多 IP 测速 & 安全临时 Hosts**：
  - 并发向系统 DNS、`223.5.5.5`、`119.29.29.29` 解析收集候选节点，测 TCP 443 握手 RTT 并支持填入测试直链进行 2.5 秒真实单连吞吐对比。
  - 通过独立 `# game-turbo-cdn start/end` 区块安全写入系统 `hosts`（首次自动备份 `hosts.bak`，不破坏用户原有条目，兼容识别并清理旧版临时区块），支持 **一键还原清理** 与 **UAC 提权提示**。

### 2. 多线程补丁加速（v2.0 新增）
- **首批内置官方直链规则库**（全部使用官方免鉴权公开 API）：
  - **网易《永劫无间》官服**（自动探测本地目录与版本，解析最新增量 `.yjwjp` 与官方 MD5）
  - **米哈游 HoYoPlay**（《原神》《崩坏：星穹铁道》《绝区零》，支持国服 / 国际服整包分卷与增量补丁）
  - **库洛《鸣潮》**（支持国服 `G152` / 国际服 `G153`，展示多 CDN 源与最新资源/补丁索引）
  - **通用手动直链模式**（自动 `HEAD` / `Range` 探测大小、断点支持与文件名，支持可选 MD5/SHA256）
- **内置零依赖多线程引擎**：
  - 纯 Python 标准库 `http.client` + `ssl` + `ThreadPoolExecutor` 实现 HTTP `Range` 并发分块（4–32 线程）。
  - **支持直连指定最优 CDN IP**（TLS SNI 透传，免改系统 `hosts`）。
  - Windows 下每线程独立句柄写入互不重叠字节区间，零拷贝落盘并在完成后自动执行 MD5/SHA256 校验，通过后原子重命名。
- **泛用外部多线程下载器适配器**（自动检测本机已安装客户端）：
  - `aria2c`（CLI 参数自动派发）
  - `Internet Download Manager (IDM)`（自动传入 URL / 目录 / 文件名）
  - `Motrix`（自动检测 `127.0.0.1:16800` JSON-RPC 静默添加任务）
  - `Ghost-Downloader-3` / `Neat Download Manager (NDM)` / `AB Download Manager`（自动唤起 GUI、复制直链到剪贴板并打开目标目录）
  - `Free Download Manager (FDM)`
  - **自定义命令行模板**（支持 `{url}` `{dir}` `{filename}` `{threads}` 占位符，安全参数列表 `shell=False` 调用，杜绝命令注入）

### 3. Steam 专项诊断与优化（完整保留）
- **一键 10 项全维度体检**：检测下载地区调度、隐藏限速、IPv6/NAT66、并发与 HTTP/2、物理协商速率、TCP Auto-Tuning/RSS、代理/TUN 冲突、日志错误、磁盘介质/杀毒扫描与 Hosts 残留。
- **IPv4 vs IPv6 双栈并发测速对比**（纯内存测速不写盘）。
- **4 套通用预设 + 参数微调 + 自动备份与无损回滚**。
- **Steam CDN TCP/TLS 握手探测、DNS 对比与实时 Socket 监控工具箱**。

---

## 快速开始

### 方式一：直接运行独立 EXE（推荐）
从本仓库 **[Releases](https://github.com/xxxx00000/steam-turbo/releases)** 下载最新版 `GameSteamTurbo-v2.2.1-win64.exe`，放入任意独立文件夹后双击运行。首次运行会在同级目录自动生成 `backups/` 与 `data/`。

### 方式二：从源码运行（Windows + Python 3.10+）

```powershell
pip install -r requirements.txt
python run.py
```

或直接双击 `启动.bat`。也支持命令行参数：

```powershell
# 在默认浏览器中打开界面（不启动独立 WebView2 窗口）
python run.py --browser

# 只读运行 10 项 Steam 下载体检并输出 JSON 报告后退出
python run.py --check-scan
```

### 运行单元测试

```powershell
# 后端 4 个 Seam 测试集
pip install pytest
python -m pytest -v

# 前端零 DOM 核心层（api_client / state_store / actions）单测
node --test tests/test_frontend_core.mjs
```

### 自行打包单文件 EXE

```powershell
pip install pyinstaller
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

产物位于 `dist\Steam极速下载助手.exe`。

---

## 项目结构

```text
steam-turbo/
├── docs/
│   └── SPEC.md             # 冻结的功能、API 契约与 TDD 测试 Seam 规格基线
├── core/
│   ├── paths.py            # 运行目录与 PyInstaller 打包资源路径定位
│   ├── platform_io.py      # 统一基础设施深模块 + PlatformPort Seam（TTL 缓存 Geo、pinned TLS、合并 SettingsStore）
│   ├── steam/              # SteamEngine 深模块（config_store + analyzer + __init__ 统一接口）
│   ├── network_lab.py      # NetworkLab 深模块（全游戏进程诊断、多 DNS CDN 优选与安全临时 hosts）
│   └── patch_hub.py        # PatchHub 深模块（直链规则库、外部下载器适配与内置 Range 多线程引擎）
├── app/
│   ├── service.py          # TurboService 应用编排层与异步任务队列
│   ├── server.py           # 薄壳本地回环 REST API 与 ES Module 静态分发
│   └── desktop.py          # pywebview (Edge WebView2) 独立桌面窗口（浅/深主题防闪屏）
├── web/                    # 无 UI 核心层 + 4 套双主题前端（原生 ES Modules，零构建链）
│   ├── index.html          # 语义化骨架、Skip Link、单 DOM Ornament 与首屏防闪屏脚本
│   ├── css/                # core-reset.css + theme-{apple,material3,nothing,spatial}.css
│   └── js/
│       ├── core/           # 零 DOM 核心状态/API 层：api_client.js / state_store.js / actions.js
│       └── ui/             # 纯渲染层：shell.js / main.js / icons.js / fmt.js / views/*.js
├── assets/                 # 软件图标（icon.png / icon.ico）
├── tests/                  # 后端 Seam pytest 测试集 + test_frontend_core.mjs 前端核心单测
├── run.py / run.pyw        # 主程序与无控制台启动入口
├── build_exe.ps1           # PyInstaller 单文件打包脚本
├── requirements.txt        # Python 依赖（仅 pywebview>=5.0，核心引擎零新增依赖）
├── LICENSE                 # MIT 开源许可协议
└── README.md               # 项目说明文档
```

---

## 安全与隐私说明

- 所有核心引擎均基于 **Python 标准库** 实现，除桌面壳 `pywebview` 外零新增第三方依赖。
- 外部下载器全部采用 **参数列表 `shell=False` 调用**，并对域名、IPv4 与文件名做严格校验，防止命令注入与路径穿越。
- 不读取、不保存、不上传任何游戏或 Steam 账号密码与登录令牌。
- 写入 `hosts` 或 Steam 配置前均自动备份，且**绝不强制终止正在下载中的第三方游戏更新器**（避免损坏进行中的断点 `.tmp` 文件）。

---

## 基于以下开源组件开发

- **[pywebview](https://github.com/r0x0r/pywebview)**（BSD-3-Clause）：调用 Windows 系统自带 Edge WebView2 呈现轻量化独立桌面窗口。

## 许可协议

本项目采用 **MIT License** 开源，详见 [LICENSE](./LICENSE)。
