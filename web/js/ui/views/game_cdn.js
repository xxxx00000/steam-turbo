/* Pure view: Universal Game Diagnostics & Multi-DNS CDN Hosts */

import { esc } from "../fmt.js";
import { icon } from "../icons.js";

export function mountGameCdnView(root, { store, actions }) {
  let confirmClear = false;

  root.innerHTML = `
    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">活跃游戏下载进程诊断</h2>
          <p class="surface-desc">采样网易、米哈游 HoYoPlay、库洛、Steam、WeGame、Epic、战网、EA、Riot 及未知高写盘进程，定位单连接限速、跨省/跨网与 Wi-Fi 瓶颈。</p>
        </div>
        <button type="button" class="btn btn-primary btn-sm has-ico-start" id="gcScanBtn">${icon("bolt")}<span>扫描当前下载进程</span></button>
      </div>
      <div class="kpi-bar">
        <div class="kpi-cell"><span class="kpi-label">网卡实时下行</span><strong class="kpi-val tabular" id="gcNetRx">—</strong></div>
        <div class="kpi-cell"><span class="kpi-label">链路 / Wi-Fi 速率</span><strong class="kpi-val tabular" id="gcLink">—</strong></div>
        <div class="kpi-cell"><span class="kpi-label">本机公网归属</span><strong class="kpi-val" id="gcMyIp">—</strong></div>
        <div class="kpi-cell"><span class="kpi-label">托管临时 Hosts</span><strong class="kpi-val tabular" id="gcHostsCnt">0 条</strong></div>
      </div>
      <div id="gcBottlenecks" class="callout-list"></div>
      <div class="table-wrap" tabindex="0" role="region" aria-label="活跃游戏下载进程列表">
        <table class="data-table">
          <colgroup><col style="width:22%" /><col style="width:15%" /><col style="width:11%" /><col style="width:8%" /><col style="width:28%" /><col style="width:16%" /></colgroup>
          <thead><tr><th>进程 / 平台</th><th>写入 / 开销</th><th>公网 TCP</th><th>UDP</th><th>远端节点与归属地</th><th>建议操作</th></tr></thead>
          <tbody id="gcProcsBody"><tr><td colspan="6" class="empty-cell">点击「扫描当前下载进程」检测正在更新的游戏与网络瓶颈。</td></tr></tbody>
        </table>
      </div>
    </section>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">CDN 节点多 IP 测速与临时 Hosts 绑定</h2>
          <p class="surface-desc">并发解析多 DNS 候选 IP 并测试 TCP 443 握手延迟与可选吞吐，一键绑定本省同网最优节点（自动备份 <code>hosts.bak</code>）。</p>
        </div>
        <button type="button" class="btn btn-sm has-ico-start" id="gcClearTrigger">${icon("trash")}<span>清理临时 Hosts</span></button>
      </div>

      <div id="gcConfirmClear" class="confirm-bar hidden" role="alert">
        <span>确认移除所有托管临时 Hosts 规则并刷新系统 DNS？不会影响你的其他条目。</span>
        <div class="row-actions">
          <button type="button" class="btn btn-danger btn-xs" id="gcConfirmYes">确认清理</button>
          <button type="button" class="btn btn-xs" id="gcConfirmNo">取消</button>
        </div>
      </div>

      <div id="gcHostsBar" class="active-hosts-bar hidden">
        <div class="secondary"><strong style="color:var(--fg-1)">当前生效临时 Hosts：</strong><span id="gcHostsText"></span></div>
        <button type="button" class="btn btn-xs" id="gcHostsBarClear">一键还原</button>
      </div>

      <div class="form-grid">
        <div class="field">
          <label class="field-label" for="gcCdnGroup">预设平台 CDN 域名组</label>
          <select id="gcCdnGroup" name="cdn_group" class="select"><option value="">加载预设组…</option></select>
        </div>
        <div class="field">
          <label class="field-label" for="gcCdnDomains">待测域名（逗号或换行分隔，支持自定义）</label>
          <input id="gcCdnDomains" name="cdn_domains" type="text" class="input" autocomplete="off" spellcheck="false" placeholder="d90.gdl.netease.com, d90-06.gdl.netease.com…" />
        </div>
      </div>
      <div class="form-grid form-grid-action">
        <div class="field">
          <label class="field-label" for="gcTestUrl">可选：真实单连吞吐测速直链（对前 5 个低延迟节点实测 2.5 秒）</label>
          <input id="gcTestUrl" name="test_url" type="url" class="input" autocomplete="off" spellcheck="false" placeholder="https://example.com/patch.yjwjp…" />
        </div>
        <button type="button" class="btn btn-primary" id="gcProbeBtn">测速并优选节点</button>
      </div>

      <div id="gcManualBox" class="hidden" style="margin-bottom:12px">
        <div class="callout warn">
          <div class="callout-head">
            <span class="callout-title">未能自动提权写入 Hosts</span>
            <button type="button" class="btn btn-xs" id="gcCopyManual">复制区块</button>
          </div>
          <p class="callout-body" id="gcManualErr"></p>
          <pre class="code-view" id="gcManualPre" style="margin-top:8px"></pre>
        </div>
      </div>

      <div class="table-wrap" tabindex="0" role="region" aria-label="CDN 节点测速结果">
        <table class="data-table">
          <colgroup><col style="width:20%" /><col style="width:24%" /><col style="width:11%" /><col style="width:14%" /><col style="width:13%" /><col style="width:18%" /></colgroup>
          <thead><tr><th>候选 IP</th><th>归属地 / 运营商</th><th>RTT 延迟</th><th>单连吞吐</th><th>匹配度</th><th>操作</th></tr></thead>
          <tbody id="gcNodesBody"><tr><td colspan="6" class="empty-cell">选择预设域名组或输入任意 CDN 域名后点击「测速并优选节点」。</td></tr></tbody>
        </table>
      </div>
    </section>
  `;

  const el = (id) => root.querySelector(`#${id}`);

  function render(state) {
    const busy = state.busy || {};
    el("gcScanBtn").disabled = Boolean(busy.gameScan);
    el("gcProbeBtn").disabled = Boolean(busy.cdnHostsProbe);

    const cat = state.catalog;
    if (cat) {
      const entries = cat.hosts_status?.entries || [];
      el("gcHostsCnt").textContent = `${entries.length} 条`;
      el("gcHostsBar").classList.toggle("hidden", entries.length === 0);
      el("gcHostsText").textContent = entries.map((e) => `${e.host} → ${e.ip}`).join(" · ");
      el("gcConfirmClear").classList.toggle("hidden", !confirmClear);

      const sel = el("gcCdnGroup");
      const opts = (cat.cdn_groups || []).map((g) => `<option value="${esc(g.id)}">${esc(g.name)}</option>`).join("") + `<option value="custom">自定义域名</option>`;
      if (sel.innerHTML !== opts) sel.innerHTML = opts;
      sel.value = state.selectedCdnGroup || "naraka_cn";
      if (document.activeElement !== el("gcCdnDomains")) el("gcCdnDomains").value = state.cdnDomainsInput || "";
      if (document.activeElement !== el("gcTestUrl")) el("gcTestUrl").value = state.cdnTestUrlInput || "";
    }

    const mb = state.manualHostsBlock;
    el("gcManualBox").classList.toggle("hidden", !mb);
    if (mb) {
      el("gcManualErr").textContent = mb.error || "";
      el("gcManualPre").textContent = mb.block || "";
    }

    const scan = state.lastGameScan;
    if (scan) {
      const net = scan.net || {};
      el("gcNetRx").textContent = net.rx_mbs != null ? `${net.rx_mbs} MB/s (${net.rx_mbps} Mbps)` : "—";
      const lp = [];
      if (net.wifi_rx_mbps) {
        lp.push(`Wi-Fi ${Math.round(net.wifi_rx_mbps)} Mbps`);
        if (net.wifi_channel) lp.push(`信道 ${net.wifi_channel}`);
      } else if (net.link_speed) lp.push(net.link_speed);
      el("gcLink").textContent = lp.join(" · ") || "—";
      el("gcLink").title = lp.join(" · ") || "";
      const myIpText = scan.my_ip ? `${scan.my_ip.regionName || ""}${scan.my_ip.city || ""}` : "未知";
      el("gcMyIp").textContent = myIpText;
      el("gcMyIp").title = myIpText;
      el("gcBottlenecks").innerHTML = (scan.bottlenecks || []).map((b) => `
        <div class="callout ${esc(b.severity)}">
          <div class="callout-head"><span class="callout-title">${esc(b.title)}</span></div>
          <div class="callout-body">${esc(b.detail)}</div>
        </div>
      `).join("");

      const procs = scan.processes || [];
      el("gcProcsBody").innerHTML = procs.length ? procs.map((p) => {
        const rem = (p.remote_endpoints || []).slice(0, 2).map((r) => {
          const g = r.geo || {};
          return `<div><code>${esc(r.ip)}:${esc(r.port)}</code> ${esc((g.regionName || "") + (g.city || ""))} (${r.count})</div>`;
        }).join("") || `<span class="muted">无外网 TCP</span>`;
        const acts = [];
        if (p.cdn_domains?.length) acts.push(`<button type="button" class="btn btn-xs" data-probe-doms="${esc(p.cdn_domains.join(","))}">测速 CDN</button>`);
        if (p.recommended_game_id) acts.push(`<button type="button" class="btn btn-primary btn-xs" data-jump="${esc(p.recommended_game_id)}">多线程加速</button>`);
        return `
          <tr>
            <td><strong>${esc(p.display_name)}</strong><div class="muted">${esc(p.platform)} · PID ${esc(p.pid)}</div></td>
            <td class="tabular">${p.write_mbs.toFixed(1)} MB/s<div class="muted">${Math.round(p.mem_mb)} MB / ${p.cpu_cores.toFixed(2)} 核</div></td>
            <td class="tabular">${p.public_tcp_count}</td>
            <td class="tabular">${p.udp_count}</td>
            <td>${rem}</td>
            <td><div class="row-actions">${acts.join("") || '<span class="muted">—</span>'}</div></td>
          </tr>
        `;
      }).join("") : `<tr><td colspan="6" class="empty-cell">未检测到活跃的游戏下载或高写盘进程。</td></tr>`;

      el("gcProcsBody").querySelectorAll("[data-probe-doms]").forEach((btn) => {
        btn.addEventListener("click", () => {
          store.patch({ selectedCdnGroup: "custom", cdnDomainsInput: btn.dataset.probeDoms }, "cdn-input");
          actions.probeCdnHosts(btn.dataset.probeDoms, store.getState().cdnTestUrlInput);
        });
      });
      el("gcProcsBody").querySelectorAll("[data-jump]").forEach((btn) => {
        btn.addEventListener("click", () => {
          store.patch({ selectedGameId: btn.dataset.jump }, "game-select");
          actions.setRoute("patch-dl");
        });
      });
    }

    const probe = state.lastCdnHostsProbe;
    if (probe) {
      const nodes = probe.nodes || [];
      const doms = probe.domains || [];
      el("gcNodesBody").innerHTML = nodes.length ? nodes.map((n, idx) => {
        const pill = n.same_region && n.same_isp
          ? '<span class="pill pill-ok">同省同网</span>'
          : n.same_isp ? '<span class="pill pill-accent">同运营商</span>'
          : n.same_region ? '<span class="pill pill-warn">同省跨网</span>'
          : '<span class="pill">跨省节点</span>';
        return `
          <tr>
            <td><code>${esc(n.ip)}</code>${idx === 0 && n.rtt_ms != null ? ' <span class="pill pill-ok">推荐</span>' : ""}</td>
            <td>${esc((n.region || "") + (n.city || ""))}<div class="muted">${esc(n.isp || "未知运营商")}</div></td>
            <td class="tabular">${n.rtt_ms != null ? `${n.rtt_ms} ms` : "超时"}</td>
            <td class="tabular"><strong>${n.speed_mbs != null ? `${n.speed_mbs} MB/s` : "—"}</strong></td>
            <td>${pill}</td>
            <td>
              <div class="row-actions">
                <button type="button" class="btn btn-primary btn-xs" data-bind="${esc(n.ip)}" data-doms="${esc(doms.join(","))}">绑定 Hosts</button>
                <button type="button" class="btn btn-xs" data-pin="${esc(n.ip)}">仅直连</button>
              </div>
            </td>
          </tr>
        `;
      }).join("") : `<tr><td colspan="6" class="empty-cell">${esc(probe.error || "未找到可用节点")}</td></tr>`;

      el("gcNodesBody").querySelectorAll("[data-bind]").forEach((btn) => {
        btn.addEventListener("click", () => actions.bindHosts(btn.dataset.bind, btn.dataset.doms.split(",").filter(Boolean)));
      });
      el("gcNodesBody").querySelectorAll("[data-pin]").forEach((btn) => {
        btn.addEventListener("click", () => {
          store.patch({ pinnedIp: btn.dataset.pin }, "pinned-ip");
          actions.notify(`已填入直连 IP ${btn.dataset.pin}（免改 Hosts）`, "ok");
          actions.setRoute("patch-dl");
        });
      });
    }
  }

  el("gcScanBtn").addEventListener("click", () => actions.scanGames(1.5).catch(() => {}));
  el("gcProbeBtn").addEventListener("click", () => actions.probeCdnHosts(el("gcCdnDomains").value, el("gcTestUrl").value.trim()).catch(() => {}));
  el("gcCdnGroup").addEventListener("change", () => {
    const gid = el("gcCdnGroup").value;
    const grp = (store.getState().catalog?.cdn_groups || []).find((g) => g.id === gid);
    store.patch({ selectedCdnGroup: gid, cdnDomainsInput: grp ? grp.domains.join(", ") : el("gcCdnDomains").value }, "cdn-input");
    if (gid === "custom") el("gcCdnDomains").focus();
  });
  el("gcCdnDomains").addEventListener("input", () => store.patch({ cdnDomainsInput: el("gcCdnDomains").value }, "cdn-input"));
  el("gcTestUrl").addEventListener("input", () => store.patch({ cdnTestUrlInput: el("gcTestUrl").value }, "cdn-input"));

  const showConfirm = (show) => { confirmClear = show; el("gcConfirmClear").classList.toggle("hidden", !show); };
  el("gcClearTrigger").addEventListener("click", () => showConfirm(true));
  el("gcHostsBarClear").addEventListener("click", () => showConfirm(true));
  el("gcConfirmNo").addEventListener("click", () => showConfirm(false));
  el("gcConfirmYes").addEventListener("click", async () => { showConfirm(false); await actions.clearHosts(); });
  el("gcCopyManual").addEventListener("click", () => actions.copy(el("gcManualPre").textContent || "", "已复制 Hosts 区块"));

  store.subscribe(render);
  render(store.getState());
}
