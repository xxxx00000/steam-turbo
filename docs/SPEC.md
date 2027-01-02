# Game & Steam Turbo · 冻结规格基线 (v2.1.0)

本文档固化项目重构前的全部业务功能、边界条件、配置格式、REST API 契约与 4 个预确认 TDD 测试 Seam，作为架构重构与全新 UI 重写的**零功能回退**基准。

---

## 1. 功能域与零回退清单

### 1.1 Steam 专项 (`SteamEngine`)
- **目录探测与覆盖**：按手动覆盖 → Windows 注册表（HKCU/HKLM）→ 常见盘符 `C:..G:` 自动定位 `steam.exe` / `config/config.vdf`；无 Steam 目录时只读诊断与通用游戏模块仍可用。
- **10 项全维度只读体检与健康分（0–100）**：
  1. `region`：下载地区与海外 SteamCache 节点调度
  2. `steam_throttle`：`config.vdf`、`userdata/*/config/localconfig.vdf`、注册表 `DownloadThrottleKbps` 限速与 `displayratesasbits` 单位提示
  3. `ipv6_dualstack`：IPv6 ULA/NAT66 检测与 `@bDisableDualStackDownloads` 状态
  4. `dev_cfg`：`steam_dev.cfg` HTTP/2 与并发上限状态
  5. `link_speed`：物理网卡协商速率与 Wi-Fi 信号/RSSI
  6. `tcp_stack`：Windows TCP `Auto-Tuning`、拥塞控制与 `RSS`
  7. `proxy`：代理/加速器进程、系统代理、WinHTTP 代理与 TUN 虚拟网卡
  8. `download_cache`：`content_log.txt` 分块失败次数与 `downloading/` 未完成目录
  9. `disk_defender`：游戏库磁盘介质（NVMe/SSD/HDD）、剩余 GB 与比例、CPU 线程数与 Defender 实时扫描
  10. `dns_hosts`：系统 `hosts` 中残留 Steam 覆盖条目与当前系统 DNS
- **IPv4 vs IPv6 双栈并发测速对比**：使用 `curl.exe -4/-6` 纯内存拉取双栈高速镜像（2–12 线程、2–8 秒），给出是否建议强制 IPv4 的结论。
- **10 个下载地区（CellID）**：`0`(自动)、`47`(上海)、`48`(北京)、`49`(成都)、`202`(广州)、`177`(深圳/华南)、`58`(香港)、`33`(东京)、`31`(新加坡)、`41`(阿姆斯特丹)。
- **4 套通用优化预设**：`high_speed`、`balanced`、`fix_routing_only`、`auto_clean`。
- **8 个 `steam_dev.cfg` Convar（UTF-8 无 BOM）**：
  `@bDisableDualStackDownloads`、`@nClientDownloadEnableHTTP2PlatformWindows`、`@cCSClientMaxNumSocketsPerHost`、`@cDefaultInitialDownloadSources`、`@cMaxInitialDownloadSources`、`@cMaxContentServersToRequest`、`@fDownloadRateImprovementToAddAnotherConnection`、`@csecUpdateTargetNumConnectionsEpoch`。
- **安全写入与无损回滚**：写入前自动在 `backups/<ts>_<label>/` 创建快照（含 `manifest.json`）；若 Steam 运行则先优雅退出（`-shutdown`，超时兜底 `taskkill`）；写入/修改不破坏其他 VDF 键值；支持按历史快照恢复（恢复前同样创建 `before_restore` 保护备份）。
- **节点探测与 DNS 对比**：并发探测 9 个目标（3 国内 CDN + 3 蒸汽平台 CDN + 3 海外 SteamCache）IPv4/IPv6 的 TCP 与 TLS 握手耗时；对比系统默认 DNS、`223.5.5.5`、`119.29.29.29`、`114.114.114.114`。
- **实时监控与 8 项工具箱**：`steam.exe` 外部 Established TCP 连接分布与 `content_log.txt` 吞吐统计；工具箱支持 `flush_dns`、`clear_http_cache`（Steam 运行中拒绝）、`compare_dns`、`launch_steam`、`shutdown_steam`、`open_steam_settings`、`open_steam_console`、`open_backups_dir`、`open_logs_dir`、`open_steam_dir`；生成按本机游戏库定制的 Defender 排除与 TCP 修复管理员命令。

### 1.2 全游戏诊断 & CDN Hosts (`NetworkLab`)
- **活跃进程诊断**：内置 28 项常见游戏进程特征（网易永劫无间/逆水寒/燕云、米哈游 HoYoPlay/原神/崩铁/绝区零、库洛鸣潮、Steam、WeGame、Epic、暴雪战网、EA App、Riot、Ubisoft Connect）并自动发现任意写盘 ≥ 1 MB/s 的非排除进程；采集公网 TCP 连接数、UDP 端点数、CPU 核数、内存与写盘速率，结合 `ip-api.com`（带 TTL 缓存，失败降级）判定：
  - `wifi_80mhz`、`single_conn`、`cross_region`、`cross_isp`、`p2p_overhead`、`healthy`。
- **多 DNS CDN 节点优选**：内置 5 组预设（`naraka_cn`、`hoyo_cn`、`kuro_cn`、`steam_cn`、`global_launchers`）及自定义域名；并发解析本机 DNS + `223.5.5.5` + `119.29.29.29`，测 TCP 443 RTT 与可选 2.5 秒单流真实吞吐（pinned IP + TLS SNI）。
- **安全临时 Hosts 托管**：
  - 严格正则校验域名与 IPv4（拒绝空地址/组播/非法字符）；
  - 仅操作 `# game-turbo-cdn start` ~ `# game-turbo-cdn end` 区块，读取与清理同时兼容旧 `# naraka-cdn-temp`；
  - 首次修改强制备份 `hosts.bak`；非管理员 Windows 走 UAC 提权，用户取消时返回 `ok: false` 及可复制 `manual_block`，不崩溃、不强杀任何游戏更新器。

### 1.3 多线程补丁加速 (`PatchHub`)
- **首批直链规则库**：
  - `naraka_cn`：网易《永劫无间》官服（探测本地目录/版本 + `version.txt` / `patch_list`）
  - `genshin_cn` / `hsr_cn` / `zzz_cn`：米哈游 HoYoPlay（CN & Global `getGamePackages`）
  - `wuwa_cn`：库洛《鸣潮》（CN `G152` & Global `G153` `index.json`，自动解压 gzip）
  - `manual`：通用手动 HTTP/HTTPS 直链（`HEAD`/`Range` 探测大小、断点与文件名）
- **外部多线程下载器适配器**（`shell=False` 参数列表，防命令注入与文件名穿越）：
  - `builtin`、`aria2c`、`idm`、`motrix_rpc`（`127.0.0.1:16800`）、`ghost`、`fdm`、`ndm`、`abdm`、`custom`（支持 `{url}` `{dir}` `{filename}` `{threads}`）、`copy`、`open_dir`。
- **内置零依赖多线程 Range 引擎**：
  - 1–32 线程，支持 `pinned_ip` TLS SNI 直连（免改 `hosts`）；重定向跨主机自动取消 `pinned_ip`；
  - 预分配 `.gtpart`，每线程独立句柄 `seek()` 写入互不重叠分块；
  - 1.5s 滑动窗口实时速率与 ETA；支持取消；完成后校验 MD5/SHA256，校验失败保留 `.gtpart` 拒绝落盘，通过后原子 `os.replace`。

### 1.4 入口、安全与持久化
- CLI 参数：`--browser`、`--port <int>`、`--check-scan`、`--check-out <file>`。
- 桌面端：`pywebview`（Edge WebView2）独立窗口 + 自动浏览器回退；窗口背景色随系统浅/深主题同步防闪屏。
- 安全：`X-Session-Token` 守卫全部 POST 接口（缺失/错误返回 `403`）；静态文件防路径穿越。
- 持久化：`data/settings.json` 线程安全**合并更新**（`steam_root`、`custom_downloader` 互不覆盖）。
- 零新增第三方 Python 依赖（核心引擎纯标准库，桌面壳仅 `pywebview>=5.0`）。

---

## 2. REST API 契约

- `GET /`、`/index.html`、`/web/*`、`/assets/*`（支持 `.css`、`.js`/`.mjs`、`.png`、`.ico` 等）
- `GET /api/bootstrap`、`GET /api/monitor`、`GET /api/task/<id>`
- `GET /api/games/catalog`、`GET /api/downloaders`、`GET /api/builtin-download/list`、`GET /api/builtin-download/<id>`
- `POST /api/scan`、`POST /api/benchmark`、`POST /api/cdn-probe`、`POST /api/apply`、`POST /api/restore`
- `POST /api/preview-cfg`、`POST /api/steam-path`、`POST /api/dns-compare`、`POST /api/tool`
- `POST /api/games/monitor`、`POST /api/games/resolve`
- `POST /api/cdn-hosts/probe`、`POST /api/cdn-hosts/apply`、`POST /api/cdn-hosts/clear`
- `POST /api/downloaders/custom`、`POST /api/downloaders/dispatch`
- `POST /api/builtin-download/start`、`POST /api/builtin-download/cancel`

---

## 3. 预确认的 TDD 测试 Seam

| Seam | 被测模块接口 | 覆盖重点 | 未覆盖范围（需实机/人工） |
| :--- | :--- | :--- | :--- |
| **Seam 1** | `SteamEngine` (`core/steam/`) | VDF 解析/更新/限速清除、8 convar 渲染、4 套预设、10 项体检评分、NAT66 评估、备份与无损回滚 | 真实 `steam.exe` 启停与真实 PowerShell/netsh 环境 |
| **Seam 2** | `NetworkLab` (`core/network_lab.py`) | 域名/IPv4 校验与防注入、Hosts 幂等增删与旧 `# naraka-cdn-temp` 兼容、5 类瓶颈判定、CDN 排序 | 真实 UAC 弹窗提权与公网实时延迟 |
| **Seam 3** | `PatchHub` (`core/patch_hub.py`) | 永劫无间/HoYoPlay/鸣潮(含 gzip)解析、外部下载器 `argv` 构建与注入拦截、本地环回 Range Server 8 线程下载 + MD5 通过/失败 + 取消中断 | 真实第三方下载器 GUI 唤起 |
| **Seam 4** | HTTP Server (`app/server.py`) | `X-Session-Token` 403 守卫、全部 GET/POST 路由契约、`settings.json` 合并防丢字段、静态资源与 ES Module 200 | WebView2 桌面外壳渲染 |
