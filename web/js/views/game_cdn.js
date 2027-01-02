/* View: Universal Game Process Diagnostics & Multi-DNS CDN Hosts Manager */

import { apiPost, copyText, esc, runTask, toast } from "../api.js";
import { icon } from "../icons.js";
import { getState, patch, setRoute, subscribe } from "../store.js";

export function mountGameCdnView(root) {
  let confirmClearHosts = false;

  root.innerHTML = `
    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">活跃游戏下载进程诊断</h2>
          <p class="surface-desc">采样网易、米哈游 HoYoPlay、库洛、Steam、WeGame、Epic、战网、EA、Riot 等及未知高写盘进程，自动识别单连接限速、跨省/跨网与 Wi-Fi 瓶颈。</p>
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

      <div class="table-wrap">
        <table class="data-table">
          <colgroup>
            <col style="width:22%" /><col style="width:15%" /><col style="width:11%" />
            <col style="width:8%" /><col style="width:28%" /><col style="width:16%" />
          </colgroup>
          <thead>
            <tr>
              <th>进程 / 平台</th><th>写入 / 开销</th><th>公网 TCP</th>
              <th>UDP</th><th>远端节点与归属地</th><th>建议操作</th>
            </tr>
          </thead>
          <tbody id="gcProcsBody">
            <tr><td colspan="6" class="empty-cell">点击「扫描当前下载进程」检测正在更新的游戏与网络瓶颈。</td></tr>
          </tbody>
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
        <span>确认移除所有托管临时 Hosts 规则并刷新系统 DNS？此操作不会影响你的其他 Hosts 条目。</span>
        <div class="row-actions">
          <button type="button" class="btn btn-danger btn-xs" id="gcConfirmClearYes">确认清理</button>
          <button type="button" class="btn btn-xs" id="gcConfirmClearNo">取消</button>
        </div>
      </div>

      <div id="gcHostsBar" class="active-hosts-bar hidden">
        <div class="secondary"><strong style="color:var(--text-primary)">当前生效临时 Hosts：</strong><span id="gcHostsText"></span></div>
        <button type="button" class="btn btn-xs" id="gcHostsBarClear">一键还原</button>
      </div>

      <div class="form-grid">
        <div class="field">
          <label class="field-label" for="gcCdnGroup">预设平台 CDN 域名组</label>
          <select id="gcCdnGroup" name="cdn_group" class="select"></select>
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

      <div id="gcManualHostsBox" class="hidden" style="margin-bottom:12px">
        <div class="callout warn">
          <div class="callout-head">
            <span class="callout-title">未能自动提权写入 Hosts</span>
            <button type="button" class="btn btn-xs" id="gcCopyManualHosts">复制区块</button>
          </div>
          <p class="callout-body" id="gcManualHostsErr"></p>
          <pre class="code-view" id="gcManualHostsPre" style="margin-top:8px"></pre>
        </div>
      </div>

      <div class="table-wrap">
        <table class="data-table">
          <colgroup>
            <col style="width:20%" /><col style="width:24%" /><col style="width:11%" />
            <col style="width:14%" /><col style="width:13%" /><col style="width:18%" />
          </colgroup>
          <thead>
            <tr>
              <th>候选 IP</th><th>归属地 / 运营商</th><th>RTT 延迟</th>
              <th>单连吞吐</th><th>匹配度</th><th>操作</th>
            </tr>
          </thead>
          <tbody id="gcNodesBody">
            <tr><td colspan="6" class="empty-cell">选择预设域名组或输入任意 CDN 域名后点击「测速并优选节点」。</td></tr>
          </tbody>
        </table>
      </div>
    </section>
  `;

  const el = (id) => root.querySelector(`#${id}`);

  function syncHostsUI(hostsStatus) {
    const entries = (hostsStatus && hostsStatus.entries) || [];
    el("gcHostsCnt").textContent = `${entries.length} 条`;
    el("gcHostsBar").classList.toggle("hidden", entries.length === 0);
    el("gcHostsText").textContent = entries.map((e) => `${e.host} → ${e.ip}`).join(" · ");
    el("gcConfirmClear").classList.toggle("hidden", !confirmClearHosts);
  }

  function renderCatalog(state) {
    const cat = state.catalog;
    if (!cat) return;
    syncHostsUI(cat.hosts_status);
    const sel = el("gcCdnGroup");
    const groups = cat.cdn_groups || [];
    sel.innerHTML = groups.map((g) => `<option value="${esc(g.id)}">${esc(g.name)}</option>`).join("") + `<option value="custom">自定义域名</option>`;
    if (state.selectedCdnGroup) sel.value = state.selectedCdnGroup;
    if (document.activeElement !== el("gcCdnDomains")) el("gcCdnDomains").value = state.cdnDomainsInput || "";
    if (document.activeElement !== el("gcTestUrl")) el("gcTestUrl").value = state.cdnTestUrlInput || "";
  }

  function renderGameScan(res) {
    if (!res) return;
    const net = res.net || {};
    el("gcNetRx").textContent = net.rx_mbs != null ? `${net.rx_mbs} MB/s (${net.rx_mbps} Mbps)` : "—";
    const linkParts = [];
    if (net.wifi_rx_mbps) {
      linkParts.push(`Wi-Fi ${Math.round(net.wifi_rx_mbps)} Mbps`);
      if (net.wifi_channel) linkParts.push(`信道 ${net.wifi_channel}`);
    } else if (net.link_speed) {
      linkParts.push(net.link_speed);
    }
    el("gcLink").textContent = linkParts.join(" · ") || "—";
    const my = res.my_ip;
    el("gcMyIp").textContent = my ? `${my.regionName || ""}${my.city || ""}` : "未知";

    const bns = res.bottlenecks || [];
    el("gcBottlenecks").innerHTML = bns.map((b) => `
      <div class="callout ${esc(b.severity)}">
        <div class="callout-head"><span class="callout-title">${esc(b.title)}</span></div>
        <div class="callout-body">${esc(b.detail)}</div>
      </div>
    `).join("");

    const procs = res.processes || [];
    if (!procs.length) {
      el("gcProcsBody").innerHTML = `<tr><td colspan="6" class="empty-cell">未检测到活跃的游戏下载或高写盘进程。</td></tr>`;
      return;
    }
    el("gcProcsBody").innerHTML = procs.map((p) => {
      const remotes = (p.remote_endpoints || []).slice(0, 2).map((r) => {
        const g = r.geo || {};
        const loc = g.regionName ? `${g.regionName}${g.city || ""}` : "";
        return `<div><code>${esc(r.ip)}:${esc(r.port)}</code> ${esc(loc)} (${r.count})</div>`;
      }).join("") || `<span class="muted">无外网 TCP</span>`;
      const actions = [];
      if (p.cdn_domains?.length) {
        actions.push(`<button type="button" class="btn btn-xs" data-probe-doms="${esc(p.cdn_domains.join(","))}">测速 CDN</button>`);
      }
      if (p.recommended_game_id) {
        actions.push(`<button type="button" class="btn btn-primary btn-xs" data-jump-game="${esc(p.recommended_game_id)}">多线程加速</button>`);
      }
      return `
        <tr>
          <td><strong>${esc(p.display_name)}</strong><div class="muted">${esc(p.platform)} · PID ${esc(p.pid)}</div></td>
          <td class="tabular">${p.write_mbs.toFixed(1)} MB/s<div class="muted">${Math.round(p.mem_mb)} MB / ${p.cpu_cores.toFixed(2)} 核</div></td>
          <td class="tabular">${p.public_tcp_count}</td>
          <td class="tabular">${p.udp_count}</td>
          <td>${remotes}</td>
          <td><div class="row-actions">${actions.join("") || '<span class="muted">—</span>'}</div></td>
        </tr>
      `;
    }).join("");

    el("gcProcsBody").querySelectorAll("[data-probe-doms]").forEach((btn) => {
      btn.addEventListener("click", () => {
        patch({ selectedCdnGroup: "custom", cdnDomainsInput: btn.dataset.probeDoms }, "cdn-input");
        el("gcCdnGroup").value = "custom";
        el("gcCdnDomains").value = btn.dataset.probeDoms;
        el("gcProbeBtn").click();
      });
    });
    el("gcProcsBody").querySelectorAll("[data-jump-game]").forEach((btn) => {
      btn.addEventListener("click", () => {
        patch({ selectedGameId: btn.dataset.jumpGame }, "game-select");
        setRoute("patch-dl");
      });
    });
  }

  function renderNodes(res) {
    if (!res) return;
    if (res.hosts_status) syncHostsUI(res.hosts_status);
    const nodes = res.nodes || [];
    if (!nodes.length) {
      el("gcNodesBody").innerHTML = `<tr><td colspan="6" class="empty-cell">${esc(res.error || "未找到可用节点")}</td></tr>`;
      return;
    }
    const domains = res.domains || [];
    el("gcNodesBody").innerHTML = nodes.map((n, idx) => {
      const pill = n.same_region && n.same_isp
        ? '<span class="pill pill-ok">同省同网</span>'
        : n.same_isp
        ? '<span class="pill pill-accent">同运营商</span>'
        : n.same_region
        ? '<span class="pill pill-warn">同省跨网</span>'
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
              <button type="button" class="btn btn-primary btn-xs" data-bind="${esc(n.ip)}" data-doms="${esc(domains.join(","))}">绑定 Hosts</button>
              <button type="button" class="btn btn-xs" data-pin="${esc(n.ip)}">仅直连</button>
            </div>
          </td>
        </tr>
      `;
    }).join("");

    el("gcNodesBody").querySelectorAll("[data-bind]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const ip = btn.dataset.bind;
        const doms = btn.dataset.doms.split(",").filter(Boolean);
        btn.disabled = true;
        try {
          const r = await apiPost("/api/cdn-hosts/apply", { entries: doms.map((host) => ({ ip, host })) });
          el("gcManualHostsBox").classList.add("hidden");
          const cat = getState().catalog;
          if (cat) patch({ catalog: { ...cat, hosts_status: r.status } }, "hosts");
          syncHostsUI(r.status);
          toast(`已将 ${doms.length} 个域名临时绑定至 ${ip}，请暂停并继续游戏更新以重连`);
        } catch (e) {
          if (e.data && e.data.manual_block) {
            el("gcManualHostsErr").textContent = e.message;
            el("gcManualHostsPre").textContent = e.data.manual_block;
            el("gcManualHostsBox").classList.remove("hidden");
          }
          toast(e.message, true);
        } finally {
          btn.disabled = false;
        }
      });
    });

    el("gcNodesBody").querySelectorAll("[data-pin]").forEach((btn) => {
      btn.addEventListener("click", () => {
        patch({ pinnedIp: btn.dataset.pin }, "pinned-ip");
        toast(`已填入直连 IP ${btn.dataset.pin}（免改 Hosts）`);
        setRoute("patch-dl");
      });
    });
  }

  async function doClearHosts() {
    confirmClearHosts = false;
    el("gcConfirmClear").classList.add("hidden");
    try {
      const r = await apiPost("/api/cdn-hosts/clear", {});
      const cat = getState().catalog;
      if (cat) patch({ catalog: { ...cat, hosts_status: r.status } }, "hosts");
      syncHostsUI(r.status);
      toast("已清理全部临时 Hosts 规则并刷新 DNS");
    } catch (e) {
      toast(e.message, true);
    }
  }

  el("gcCdnGroup").addEventListener("change", () => {
    const gid = el("gcCdnGroup").value;
    const grp = (getState().catalog?.cdn_groups || []).find((g) => g.id === gid);
    const domText = grp ? grp.domains.join(", ") : el("gcCdnDomains").value;
    el("gcCdnDomains").value = domText;
    patch({ selectedCdnGroup: gid, cdnDomainsInput: domText }, "cdn-input");
    if (gid === "custom") el("gcCdnDomains").focus();
  });

  el("gcCdnDomains").addEventListener("input", () => patch({ cdnDomainsInput: el("gcCdnDomains").value }, "cdn-input"));
  el("gcTestUrl").addEventListener("input", () => patch({ cdnTestUrlInput: el("gcTestUrl").value }, "cdn-input"));

  el("gcScanBtn").addEventListener("click", async () => {
    const btn = el("gcScanBtn");
    btn.disabled = true;
    try {
      const res = await runTask("/api/games/monitor", { sample_sec: 1.5 });
      patch({ lastGameScan: res }, "game-scan");
      toast("全游戏下载进程诊断完成");
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  el("gcProbeBtn").addEventListener("click", async () => {
    const btn = el("gcProbeBtn");
    btn.disabled = true;
    try {
      const res = await runTask("/api/cdn-hosts/probe", {
        domains: el("gcCdnDomains").value,
        test_url: el("gcTestUrl").value.trim(),
      });
      patch({ lastCdnHostsProbe: res }, "cdn-hosts-probe");
      toast(res.recommended_ip ? `测速完成，推荐节点 ${res.recommended_ip}` : "测速完成");
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  el("gcClearTrigger").addEventListener("click", () => {
    confirmClearHosts = true;
    el("gcConfirmClear").classList.remove("hidden");
  });
  el("gcHostsBarClear").addEventListener("click", () => {
    confirmClearHosts = true;
    el("gcConfirmClear").classList.remove("hidden");
  });
  el("gcConfirmClearNo").addEventListener("click", () => {
    confirmClearHosts = false;
    el("gcConfirmClear").classList.add("hidden");
  });
  el("gcConfirmClearYes").addEventListener("click", doClearHosts);

  el("gcCopyManualHosts").addEventListener("click", async () => {
    const ok = await copyText(el("gcManualHostsPre").textContent || "");
    toast(ok ? "已复制 Hosts 区块" : "复制失败，请手动选中", !ok);
  });

  subscribe((state, topic) => {
    if (topic === "catalog" || topic === "hosts" || topic === "*") renderCatalog(state);
    if (topic === "game-scan" || topic === "*") renderGameScan(state.lastGameScan);
    if (topic === "cdn-hosts-probe" || topic === "*") renderNodes(state.lastCdnHostsProbe);
    if (topic === "cdn-input") {
      if (document.activeElement !== el("gcCdnDomains")) el("gcCdnDomains").value = state.cdnDomainsInput || "";
      if (document.activeElement !== el("gcTestUrl")) el("gcTestUrl").value = state.cdnTestUrlInput || "";
    }
  });
}
