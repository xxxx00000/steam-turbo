# Steam 极速下载助手 (Steam Turbo)

一款面向中文 Steam 玩家的轻量化 Windows 桌面诊断与加速工具，专治 **千兆宽带下载只能跑到 500M / 卡在 60 MB/s**、**误锁海外慢速节点**、**晚高峰 TLS 握手拥塞** 以及 **单主机并发连接受限** 等疑难慢速问题。

> **AI 生成说明**：本项目的全部核心诊断/优化逻辑、本地服务、现代深色前端界面、软件图标、打包脚本与文档均**完全由 Google Gemini 生成**。

---

## 为什么 Steam 常常跑不满千兆宽带？（常见元凶速查）

| 症状表现 | 真实根因 | 本软件应对方案 |
| :--- | :--- | :--- |
| 下载速度拉成一条死平的 **~60–62.4 MB/s (500 Mbps)** 直线 | 处于二级路由下且电脑分配了 `fd...` 内网 ULA IPv6；家用路由器通常仅对 IPv4 有硬件 NAT 加速，而 **软件 NAT66** 转发吃满路由器 CPU 卡死在 ~500M，Steam 内置双栈客户端却会强行优先走 IPv6 | 自动检测 ULA + NAT66 拓扑并提供 **IPv4 vs IPv6 并发实测对比**；一键写入 `@bDisableDualStackDownloads 1` 强制 Steam 下载走 IPv4 硬件加速链路 |
| 下载总速度只有几十 Mbps，或最后几 MB 卡住半天 | `config.vdf` 的 `CellIDServerOverride` 被锁在海外冷门区（如荷兰 `41`、东京 `33`），大部分连接槽被海外 `SteamCache` 占满 | 解析 `config.vdf` 与 `content_log.txt`，一键切回纯国内高带宽节点（如广州 `202` / 上海 `47` / 北京 `48`） |
| 选香港/日本节点时 ICMP Ping 只有十几 ms，下载却很卡 | 晚高峰运营商国际出口在 **TLS 握手阶段严重拥塞**（TCP 建连快但 TLS 耗时 450–1800 ms），单节点只有几 Mbps | 节点测速面板同时测量 **TCP 建连耗时** 与 **TLS 握手耗时**，自动标出“TLS 拥塞”节点 |
| 切回国内 3 个 CDN 后仍停在 400–550 Mbps | Steam 默认在 Windows 启用 HTTP/2 且单主机最大并发 Socket 较保守（`@cCSClientMaxNumSocketsPerHost` 仅 4–8），在 40–120 ms 跨网延迟下吞吐触顶 | 生成 `steam_dev.cfg` 关闭 Windows HTTP/2（`@nClientDownloadEnableHTTP2PlatformWindows 0`）、放宽单主机 Socket 至 `24` 并缩短连接爬坡评估周期 |
| 下载曲线锯齿状波动，硬盘占用 100% | 游戏库位于机械硬盘（HDD）或残存失效 `hosts` 劫持 / 代理软件全局分流 | 自动体检游戏库磁盘介质（NVMe/SSD/HDD）、CPU 线程数、系统 `hosts`、代理进程与 Windows TCP Auto-Tuning |

---

## 核心功能

### 1. 一键全维度体检（7 大诊断项）
- 自动定位本机 Steam 目录，读取 `config/config.vdf`、`steam_dev.cfg`、`steamapps/libraryfolders.vdf` 与 `logs/content_log.txt`。
- 自动检测 **海外锁区 / 慢速 SteamCache**、**IPv6 软件 NAT66 500M 瓶颈风险**、**Steam 限速与代理/加速器进程**、**网卡速率 / Wi-Fi 信号强度 / TCP Auto-Tuning**、**游戏库磁盘介质与剩余空间** 以及 **系统 Hosts 劫持**。
- 内置 **IPv4 vs IPv6 多线程并发测速对比**（纯内存拉取国内双栈镜像不写盘），直接用实测数据验证是否存在 NAT66 限速。

### 2. 一键极速优化与安全无损回滚
- 提供三大场景预设：**国内千兆/多千兆满速（推荐）**、**国内稳健兼容模式**、**还原 Steam 默认直连**。
- 支持下拉选择下载区域（`CellIDServerOverride`）及所有 `steam_dev.cfg` 参数的实时微调与预览。
- **防覆写闭环**：写入前自动在 `backups/` 生成带时间戳的 `config.vdf` 与 `steam_dev.cfg` 快照，先优雅关闭 Steam（防止 Steam 退出时从内存覆写 `config.vdf`），写入后自动拉起 Steam，随时可一键无损回滚。

### 3. 全节点 TCP + TLS 实时探测
- 并发探测国内三大 CDN（`dl.steam.clngaa.com`、`st.dl.eccdnx.com`、`xz.pphimalayanrt.com`）、蒸汽平台 CDN 与周边海外 SteamCache（香港 `hkg1`、东京 `tyo3`、新加坡 `sgp1`）的 IPv4/IPv6 解析、TCP 延迟与 TLS 握手耗时。

### 4. 实时监控与工具箱
- 实时列出 `steam.exe` 当前活跃的外部 TCP 连接（区分 IPv4 / IPv6 与并发 Socket 数）及 `content_log.txt` 最新节点吞吐统计。
- 内置一键刷新 DNS（`ipconfig /flushdns`）、启动/安全关闭 Steam、直达 Steam 下载设置与控制台等快捷工具，并附带路由器关闭 NAT66 的治本指引。

---

## 快速开始

### 方式一：直接运行独立 EXE（推荐）
从本仓库 **Releases** 下载 `Steam极速下载助手.exe`，放入任意独立文件夹后双击运行。首次运行会在同级目录自动创建 `backups/` 与 `data/`。

### 方式二：从源码运行（Windows + Python 3.10+）

```powershell
pip install -r requirements.txt
python run.py
```

或直接双击 `启动.bat`。也支持以下命令行参数：

```powershell
# 在默认浏览器中打开界面（不启动独立 WebView2 窗口）
python run.py --browser

# 只读运行全维度下载体检并输出 JSON 报告后退出
python run.py --check-scan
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
├── core/
│   ├── paths.py            # 运行目录与 PyInstaller 打包资源路径定位
│   ├── steam_env.py        # Steam 目录定位、config.vdf/steam_dev.cfg/日志解析与进程管理
│   ├── diagnostics.py      # 7 项诊断引擎、IPv4/IPv6 并发对比测速、CDN TCP/TLS 探测、实时监控
│   └── optimizer.py        # 优化预设、时间戳备份快照、安全写入与无损回滚、工具箱
├── app/
│   ├── server.py           # 本地回环 REST API（含会话 Token 鉴权与异步任务队列）
│   └── desktop.py          # pywebview (Edge WebView2) 独立桌面窗口与浏览器回退
├── web/                    # 现代深色仪表盘前端（原生 HTML/CSS/JS）
├── assets/                 # 软件图标（icon.png / icon.ico）
├── tests/                  # pytest 单元测试与本地 API 集成测试
├── run.py                  # 主程序入口（支持 --browser / --check-scan）
├── run.pyw                 # 无控制台启动入口
├── build_exe.ps1           # PyInstaller 单文件打包脚本
├── requirements.txt        # Python 依赖列表
├── LICENSE                 # MIT 开源许可协议
└── README.md               # 项目说明文档
```

---

## 基于以下开源组件开发

- **[pywebview](https://github.com/r0x0r/pywebview)**（BSD-3-Clause）：调用 Windows 系统自带 Edge WebView2 呈现轻量化独立桌面窗口。

---

## 免责声明与许可协议

- 本项目完全由 **Google Gemini** 生成。
- 本项目采用 **MIT License** 开源，详见 [LICENSE](./LICENSE)。
- 所有配置均只读或写入本机 Steam 配置文件（`config/config.vdf` 与 `steam_dev.cfg`），**不读取、不保存、不上传任何 Steam 账号密码或登录令牌**；每次写入前都会自动备份至 `backups/`，支持随时还原。
