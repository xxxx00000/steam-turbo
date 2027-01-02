/* View: Steam Live Socket Monitor & Maintenance Toolbox */

import { apiGet, apiPost, copyText, esc, fmtBytes, toast } from "../api.js";
import { refreshBootstrap } from "../main.js";
import { getState, subscribe } from "../store.js";

export function mountSteamMonView(root) {
  root.innerHTML = `
    <section class="surface" style="padding:12px 14px">
      <div class="kpi-bar" style="margin-bottom:0">
        <div class="kpi-cell"><span class="kpi-label">当前日志速率</span><strong class="kpi-val tabular" id="smRate">—</strong></div>
        <div class="kpi-cell"><span class="kpi-label">近期峰值速率</span><strong class="kpi-val tabular" id="smPeak">—</strong></div>
        <div class="kpi-cell"><span class="kpi-label">最近 CellID</span><strong class="kpi-val tabular" id="smCell">—</strong></div>
        <div class="kpi-cell"><span class="kpi-label">下载协议栈</span><strong class="kpi-val" id="smProto">—</strong></div>
      </div>
    </section>

    <div class="split-main-side">
      <div class="col-stack">
        <section class="surface">
          <div class="surface-head">
            <div>
              <h2 class="surface-title">Steam 活跃外部 TCP 连接</h2>
              <p class="surface-desc">停留于此页时每 3 秒自动刷新连接分布与协议类型</p>
            </div>
            <button type="button" class="btn btn-xs" id="smRefreshBtn">立即刷新</button>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <colgroup><col style="width:42%" /><col style="width:18%" /><col style="width:20%" /><col style="width:20%" /></colgroup>
              <thead><tr><th>远端 IP</th><th>端口</th><th>协议</th><th>并发数</th></tr></thead>
              <tbody id="smSocketsBody">
                <tr><td colspan="4" class="empty-cell">暂无活跃外部 Steam 连接。</td></tr>
              </tbody>
            </table>
          </div>
        </section>

        <section class="surface">
          <div class="surface-head">
            <div>
              <h2 class="surface-title">最近 <code>content_log.txt</code> 节点吞吐统计</h2>
              <p class="surface-desc">Steam 客户端记录的各 CDN / 缓存传输记录</p>
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>类型</th><th>服务器主机</th><th>耗时</th><th>大小</th><th>平均速率</th></tr></thead>
              <tbody id="smStatsBody">
                <tr><td colspan="5" class="empty-cell">暂无近期传输记录。</td></tr>
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <div class="col-stack">
        <section class="surface">
          <div class="surface-head">
            <div>
              <h2 class="surface-title">维护工具箱</h2>
              <p class="surface-desc">常用网络与 Steam 快捷操作</p>
            </div>
          </div>
          <div class="tools-grid">
            <button type="button" class="btn btn-sm" data-tool="flush_dns">刷新系统 DNS</button>
            <button type="button" class="btn btn-sm" data-tool="clear_http_cache">清理 HTTP 缓存</button>
            <button type="button" class="btn btn-sm" data-tool="launch_steam">启动 Steam</button>
            <button type="button" class="btn btn-sm" data-tool="shutdown_steam">安全关闭 Steam</button>
            <button type="button" class="btn btn-sm" data-tool="open_steam_settings">Steam 下载设置</button>
            <button type="button" class="btn btn-sm" data-tool="open_steam_console">Steam 控制台</button>
            <button type="button" class="btn btn-sm" data-tool="open_logs_dir">打开日志目录</button>
            <button type="button" class="btn btn-sm" data-tool="open_steam_dir">打开 Steam 目录</button>
          </div>
        </section>

        <section class="surface">
          <div class="surface-head">
            <div>
              <h2 class="surface-title">物理层与管理员进阶修复</h2>
              <p class="surface-desc">按本机游戏库自动生成 Windows 修复命令</p>
            </div>
            <button type="button" class="btn btn-xs" id="smCopyAdminBtn">复制命令</button>
          </div>
          <ul class="guide-list">
            <li><strong>速率换算</strong>：宽带兆数 ÷ 8 ≈ 理论峰值 MB/s（100M≈12.5、1000M≈125 MB/s）。</li>
            <li><strong>有线与无线</strong>：有线协商 <code>100 Mbps</code> 请更换超五类及以上网线；无线优先 5GHz/160MHz。</li>
            <li><strong>IPv6 治本</strong>：二级路由建议将 IPv6 设为穿透/中继而非软件 NAT66。</li>
          </ul>
          <pre class="code-view" id="smAdminCmds"></pre>
        </section>
      </div>
    </div>
  `;

  const el = (id) => root.querySelector(`#${id}`);

  function renderMonitor(data) {
    if (!data) return;
    el("smRate").textContent = data.latest_rate_mbps != null ? `${data.latest_rate_mbps} Mbps` : "—";
    el("smPeak").textContent = data.peak_rate_mbps ? `${data.peak_rate_mbps} Mbps` : "—";
    el("smCell").textContent = data.last_cell_id != null ? String(data.last_cell_id) : "—";
    el("smProto").textContent = data.used_ipv6 && data.used_ipv4 ? "双栈混合" : data.used_ipv6 ? "仅 IPv6" : data.used_ipv4 ? "仅 IPv4" : "—";

    const socks = data.sockets || [];
    el("smSocketsBody").innerHTML = socks.length
      ? socks.map((s) => `<tr><td><code>${esc(s.ip)}</code></td><td class="tabular">${esc(s.port)}</td><td>${esc(s.proto)}</td><td class="tabular">${esc(s.count)}</td></tr>`).join("")
      : `<tr><td colspan="4" class="empty-cell">暂无活跃外部 Steam 连接。</td></tr>`;

    const stats = data.server_stats || [];
    el("smStatsBody").innerHTML = stats.length
      ? stats.map((st) => `<tr><td>${esc(st.type)}</td><td><code>${esc(st.host)}</code></td><td class="tabular">${st.seconds}s</td><td class="tabular">${fmtBytes(st.bytes)}</td><td class="tabular">${st.mbps} Mbps</td></tr>`).join("")
      : `<tr><td colspan="5" class="empty-cell">暂无近期传输记录。</td></tr>`;
  }

  async function refresh() {
    try {
      renderMonitor(await apiGet("/api/monitor"));
    } catch (_) {}
  }

  el("smRefreshBtn").addEventListener("click", refresh);

  el("smCopyAdminBtn").addEventListener("click", async () => {
    const ok = await copyText(el("smAdminCmds").textContent || "");
    toast(ok ? "已复制管理员修复命令" : "复制失败，请手动复制", !ok);
  });

  root.querySelectorAll("[data-tool]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        const res = await apiPost("/api/tool", { action: btn.dataset.tool });
        toast(res.message, !res.ok);
        await refreshBootstrap();
      } catch (e) {
        toast(e.message, true);
      } finally {
        btn.disabled = false;
      }
    });
  });

  setInterval(() => {
    if (getState().route === "steam-mon") refresh();
  }, 3000);

  subscribe((state, topic) => {
    if (topic === "bootstrap" || topic === "*") {
      const cmds = state.bootstrap?.admin_commands || {};
      el("smAdminCmds").textContent = [cmds.tcp, cmds.defender].filter(Boolean).join("\n\n");
    }
    if (topic === "route" && state.route === "steam-mon") refresh();
  });
}
