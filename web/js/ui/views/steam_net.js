/* Pure view: Steam CDN TCP/TLS Probe & DNS Resolver Comparison */

import { esc } from "../fmt.js";

export function mountSteamNetView(root, { store, actions }) {
  root.innerHTML = `
    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">国内 CDN 与周边 SteamCache 延迟 / TLS 探测</h2>
          <p class="surface-desc">同时测量 IPv4 与 IPv6 的 TCP 建连与 TLS 握手耗时，识破“Ping 低但 TLS 拥塞”节点</p>
        </div>
        <button type="button" class="btn btn-primary btn-sm" id="snProbeBtn">开始全节点探测</button>
      </div>
      <div class="table-wrap" tabindex="0" role="region" aria-label="Steam CDN 延迟探测结果">
        <table class="data-table">
          <colgroup><col style="width:24%" /><col style="width:18%" /><col style="width:22%" /><col style="width:22%" /><col style="width:14%" /></colgroup>
          <thead><tr><th>节点域名</th><th>说明</th><th>IPv4 地址 / 延迟</th><th>IPv6 地址 / 延迟</th><th>结论</th></tr></thead>
          <tbody id="snCdnBody"><tr><td colspan="5" class="empty-cell">点击「开始全节点探测」或运行一次体检后在此查看实时结果。</td></tr></tbody>
        </table>
      </div>
    </section>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">DNS 智能解析对比</h2>
          <p class="surface-desc">对比系统默认 DNS 与主流公共 DNS 对 Steam CDN 的解析结果差异</p>
        </div>
        <button type="button" class="btn btn-sm" id="snDnsBtn">对比 DNS 解析</button>
      </div>
      <div class="table-wrap" tabindex="0" role="region" aria-label="DNS 解析对比结果">
        <table class="data-table">
          <colgroup><col style="width:28%" /><col style="width:20%" /><col style="width:52%" /></colgroup>
          <thead><tr><th>DNS 解析器</th><th>服务器 IP</th><th>返回 IP 列表</th></tr></thead>
          <tbody id="snDnsBody"><tr><td colspan="3" class="empty-cell">点击「对比 DNS 解析」查看差异。</td></tr></tbody>
        </table>
      </div>
    </section>
  `;

  const el = (id) => root.querySelector(`#${id}`);

  const fmtEp = (ep) => {
    if (!ep || !ep.ip) return `<span class="muted">不可达</span>`;
    const ms = ep.tls_ms != null ? `TCP ${ep.tcp_ms} / TLS ${ep.tls_ms} ms` : ep.tcp_ms != null ? `${ep.tcp_ms} ms` : "超时";
    return `<div><code>${esc(ep.ip)}</code></div><div class="muted tabular">${esc(ms)}</div>`;
  };

  function render(state) {
    el("snProbeBtn").disabled = Boolean(state.busy?.steamCdn);
    el("snDnsBtn").disabled = Boolean(state.busy?.dnsCompare);

    const rows = state.lastCdnProbe;
    if (rows && rows.length) {
      el("snCdnBody").innerHTML = rows.map((r) => {
        const s4 = r.ipv4?.status;
        const s6 = r.ipv6?.status;
        const pill = s4 === "congested" || s6 === "congested"
          ? '<span class="pill pill-bad">TLS 拥塞</span>'
          : s4 === "ok" || s6 === "ok" ? '<span class="pill pill-ok">正常</span>' : '<span class="pill pill-warn">偏慢/异常</span>';
        return `<tr><td><code>${esc(r.host)}</code></td><td>${esc(r.label)}</td><td>${fmtEp(r.ipv4)}</td><td>${fmtEp(r.ipv6)}</td><td>${pill}</td></tr>`;
      }).join("");
    }

    const dns = state.lastDnsCompare;
    if (dns && dns.rows) {
      el("snDnsBody").innerHTML = dns.rows.map((row) => `
        <tr>
          <td>${esc(row.name)}</td>
          <td><code>${esc(row.server || "系统默认")}</code></td>
          <td>${(row.ips || []).map((ip) => `<code>${esc(ip)}</code>`).join(" ") || '<span class="muted">无返回</span>'}</td>
        </tr>
      `).join("");
    }
  }

  el("snProbeBtn").addEventListener("click", () => actions.probeSteamCdns().catch(() => {}));
  el("snDnsBtn").addEventListener("click", () => actions.compareDns("dl.steam.clngaa.com").catch(() => {}));

  store.subscribe(render);
  render(store.getState());
}
