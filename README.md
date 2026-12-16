# Steam 极速下载助手 (Steam Turbo)

一款面向 Steam 玩家的轻量化 Windows 桌面诊断与加速工具，采用 **Neutral Studio 浅色 / 深色双主题桌面界面**（自动跟随 Windows 系统主题并支持一键切换），专门解决 **各类宽带（百兆 / 千兆 / 多千兆）下 Steam 下载跑不满带宽**、**速度被异常限高**、**节点调度缓慢** 与 **下载后半段掉速** 等问题。

> **AI 生成说明**：本项目的全部核心诊断/优化逻辑、本地服务、双主题现代桌面前端界面、软件图标、打包脚本与文档均**完全由 Google Gemini 生成**。

---

## 为什么 Steam 常常跑不满带宽？（常见瓶颈速查表）

| 常见原因 | 症状表现 | 本软件如何排查与解决 |
| :--- | :--- | :--- |
| **1. 下载地区锁在海外或跨区** | 下载总速度偏低，或尾包经常卡死在几百 KB/s，日志里大量出现海外 `SteamCache` | 解析 `config.vdf` 与 `content_log.txt`，一键切换至「自动检测 (`0`)」或北京/上海/成都/广州等低延迟节点 |
| **2. IPv6 跨网路由或路由器软件 NAT66 瓶颈** | 下载速度在某条明显偏低的上限处拉成水平直线，浏览器跑得快唯独 Steam 慢（Steam 内置双栈客户端会主动抢走 IPv6） | 自动检测内网 ULA IPv6（`fd...`）与多层路由拓扑，并提供 **IPv4 vs IPv6 并发测速对比**；一键写入 `@bDisableDualStackDownloads 1` 强制走 IPv4 |
| **3. HTTP/2 流控与单主机并发上限** | 跨省/跨网 CDN 延迟稍高时，带宽始终只能跑一半左右 | 生成 `steam_dev.cfg` 关闭 Windows HTTP/2（`@nClientDownloadEnableHTTP2PlatformWindows 0`），放宽 `@cCSClientMaxNumSocketsPerHost` 并缩短爬坡周期 |
| **4. 误触 Steam 客户端限速 / 单位误读** | 下载速度被死死锁在固定数值，或误以为 `MB/s` 等同于运营商宣传的 `Mbps` | 自动扫描 `config.vdf`、`localconfig.vdf` 与注册表中的 `DownloadThrottleKbps`，支持一键清除并标注单位换算 |
| **5. 节点 Ping 低但 TLS 握手拥塞** | 选择香港/日本等周边节点时 ICMP 延迟很低，实际下载却极慢或频繁超时 | 节点探测面板同时测量 **TCP 建连耗时** 与 **TLS 握手耗时**，直接标出“TLS 拥塞”节点 |
| **6. 物理网线降速百兆 / Wi-Fi 信号差** | 宽带在百兆以上，但所有软件下载最高都卡在 ~11 MB/s（`100 Mbps`）或大幅波动 | 自动读取物理网卡协商速率与 Wi-Fi RSSI 信号强度，及时预警百兆网线/端口或 2.4GHz 瓶颈 |
| **7. Windows TCP 协议栈异常** | `Auto-Tuning` 被第三方优化工具关闭或限制，导致高延迟下吞吐骤降 | 读取 `Get-NetTCPSetting` 与 `RSS` 状态，提供一键复制的管理员修复命令 |
| **8. 代理 / 加速器 / TUN 虚拟网卡劫持** | 下载流量误走了全局代理或虚拟网卡，速度受限于代理节点出口 | 检测运行中的代理/加速器进程、系统代理、WinHTTP 代理与虚拟 TUN 网卡 |
| **9. 磁盘写入（HDD / SSD 满盘）与杀毒扫描** | 下载曲线呈锯齿状频繁掉 0，任务管理器磁盘或 CPU 占满 | 检查游戏库所在硬盘介质（NVMe/SSD/HDD）、剩余空间比例、CPU 线程数与 Windows Defender 实时扫描，并生成排除目录命令 |
| **10. 陈旧 Hosts 劫持或本地 DNS 调度不佳** | 无法连接下载服务器，或本地 DNS 将 CDN 解析到跨网/远距离 IP | 扫描系统 `hosts` 残留 Steam 条目，并提供本地 DNS 与阿里/腾讯/114 公共 DNS 的解析结果对比 |

---

## 核心功能

### 1. 一键 10 项全维度体检
- 自动定位本机 Steam 安装目录（支持手动更改），读取 `config.vdf`、`localconfig.vdf`、`steam_dev.cfg`、`libraryfolders.vdf` 与最新会话的 `content_log.txt`。
- 自动输出健康评分与 10 项诊断明细，点击「按体检建议去优化」可将推荐配置直接预填到优化页。
- 内置 **IPv4 vs IPv6 多线程并发测速对比**（纯内存拉取双栈高速镜像不写盘），直观验证哪条协议链路更快。

### 2. 4 套通用预设 + 自定义微调 + 无损回滚
- **高速宽带满速（推荐，500M~2500M+）**：强制走 IPv4、关闭 HTTP/2、单主机 Socket 放宽至 `24`、缩短爬坡评估周期并清除隐藏限速。
- **标准宽带稳健（100M~500M / 常规路由）**：关闭 HTTP/2 与适度放宽并发至 `12`，保留双栈支持，兼容老旧光猫与常规路由器。
- **仅修复地区与双栈（最小改动）**：仅调整地区、强制走 IPv4 与清除限速，不改并发连接数。
- **还原 Steam 原厂默认**：移除 `CellIDServerOverride` 与 `steam_dev.cfg`。
- **安全防覆写机制**：写入前自动在 `backups/` 生成带时间戳的配置快照，并先优雅关闭 Steam（避免客户端退出时从内存覆写 `config.vdf`），支持一键无损回滚。

### 3. 节点 TCP/TLS 探测与 DNS 对比
- 并发测试国内 CDN、蒸汽平台 CDN 与周边 SteamCache 的 IPv4/IPv6 TCP 与 TLS 握手耗时。
- 内置 **DNS 智能解析对比**，一键核对系统默认 DNS 与 `223.5.5.5` / `119.29.29.29` / `114.114.114.114` 的 CDN 调度差异。

### 4. 实时监控 & 系统工具箱
- 每 3 秒自动刷新 `steam.exe` 当前活跃的外部 TCP 连接（区分 IPv4 / IPv6 与 Socket 数量）与 `content_log.txt` 节点吞吐。
- 内置一键刷新 DNS 缓存、清理 Steam HTTP 缓存、启停 Steam、直达 Steam 下载设置/控制台，以及按本机游戏库自动生成的 Windows Defender 排除目录与 TCP 恢复命令。

---

## 快速开始

### 方式一：直接运行独立 EXE（推荐）
从本仓库 **[Releases](https://github.com/xxxx00000/steam-turbo/releases)** 下载最新版 `SteamTurbo-v*-win64.exe`（或自行打包），放入任意独立文件夹后双击运行。首次运行会在同级目录自动生成 `backups/` 与 `data/`。

### 方式二：从源码运行（Windows + Python 3.10+）

```powershell
pip install -r requirements.txt
python run.py
```

或直接双击 `启动.bat`。也支持以下命令行参数：

```powershell
# 在默认浏览器中打开界面（不启动独立 WebView2 窗口）
python run.py --browser

# 只读运行 10 项全维度下载体检并输出 JSON 报告后退出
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
│   ├── steam_env.py        # Steam 目录定位、config.vdf/localconfig/steam_dev.cfg/日志解析与进程管理
│   ├── diagnostics.py      # 10 项全维度诊断引擎、IPv4/IPv6 并发测速、CDN TCP/TLS 探测与 DNS 对比
│   └── optimizer.py        # 4 套通用预设、时间戳备份快照、安全写入与无损回滚、工具箱
├── app/
│   ├── server.py           # 本地回环 REST API（含会话 Token 鉴权与异步任务队列）
│   └── desktop.py          # pywebview (Edge WebView2) 独立桌面窗口与浏览器回退
├── web/                    # Neutral Studio 浅色/深色双主题桌面前端（原生 HTML/CSS/JS + 单色矢量 SVG）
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
