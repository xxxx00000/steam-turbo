/* Game Turbo v2.0 UI controller: Universal Game Monitor, CDN Hosts & Multi-thread Downloaders */
(function () {
  const gt = {
    catalog: null,
    selectedDomains: [],
    lastProbe: null,
    resolvedGame: null,
    dlPollTimer: null,
  };

  function fmtBytes(n) {
    if (n == null || isNaN(n)) return "--";
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
    return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
  }

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderHostsStatus(hs) {
    const entries = (hs && hs.entries) || [];
    const cntEl = document.getElementById("gtHostsCount");
    const banner = document.getElementById("gtHostsBanner");
    const sumEl = document.getElementById("gtHostsSummary");
    if (cntEl) cntEl.textContent = `${entries.length} 条`;
    if (!banner || !sumEl) return;
    if (entries.length === 0) {
      banner.classList.add("hidden");
      return;
    }
    banner.classList.remove("hidden");
    sumEl.textContent = entries.map((e) => `${e.host} → ${e.ip}`).join(" · ");
  }

  function renderCatalog(cat) {
    gt.catalog = cat;
    renderHostsStatus(cat.hosts_status);

    // CDN Groups
    const selCdn = document.getElementById("selCdnGroup");
    if (selCdn) {
      selCdn.innerHTML =
        (cat.cdn_groups || [])
          .map((g) => `<option value="${esc(g.id)}">${esc(g.name)}</option>`)
          .join("") + `<option value="custom">自定义域名</option>`;
      applyCdnGroupSelection(selCdn.value);
    }

    // Games
    const selGame = document.getElementById("selGameRule");
    if (selGame) {
      selGame.innerHTML = (cat.games || [])
        .map((g) => `<option value="${esc(g.id)}">${esc(g.name)}</option>`)
        .join("");
      syncGameRuleUI();
    }

    renderDownloaders(cat.downloaders || []);

    const cd = cat.custom_downloader || {};
    if (document.getElementById("inputCustomName")) {
      document.getElementById("inputCustomName").value = cd.name || "";
      document.getElementById("inputCustomExe").value = cd.exe_path || "";
      document.getElementById("inputCustomTpl").value =
        cd.args_template || '-x {threads} -d "{dir}" -o "{filename}" "{url}"';
    }

    renderBuiltinQueue(cat.builtin_downloads || []);
  }

  function renderDownloaders(list) {
    const sel = document.getElementById("selDownloader");
    if (!sel) return;
    const prev = sel.value;
    sel.innerHTML = list
      .map((d) => {
        const stateTxt = d.available ? (d.recommended ? "推荐 · 就绪" : "已检测到") : "未安装/未启动";
        return `<option value="${esc(d.id)}" ${d.available ? "" : "disabled"}>${esc(d.name)}（${stateTxt}）</option>`;
      })
      .join("");
    if (prev && list.some((d) => d.id === prev && d.available)) {
      sel.value = prev;
    } else {
      sel.value = "builtin";
    }
    syncDownloaderNotes();
  }

  function syncDownloaderNotes() {
    const sel = document.getElementById("selDownloader");
    const note = document.getElementById("gtDownloaderNotes");
    if (!sel || !note || !gt.catalog) return;
    const meta = (gt.catalog.downloaders || []).find((d) => d.id === sel.value);
    note.textContent = meta ? meta.notes + (meta.exe_path ? `（${meta.exe_path}）` : "") : "";
  }

  function applyCdnGroupSelection(groupId) {
    if (!gt.catalog) return;
    const inp = document.getElementById("inputCdnDomains");
    if (!inp) return;
    if (groupId === "custom") {
      inp.focus();
      return;
    }
    const grp = (gt.catalog.cdn_groups || []).find((g) => g.id === groupId);
    if (grp) inp.value = (grp.domains || []).join(", ");
  }

  function syncGameRuleUI() {
    if (!gt.catalog) return;
    const gid = document.getElementById("selGameRule").value;
    const meta = (gt.catalog.games || []).find((g) => g.id === gid);
    const isManual = gid === "manual";
    document.getElementById("wrapManualFields").classList.toggle("hidden", !isManual);
    document.getElementById("wrapGameRegion").classList.toggle(
      "hidden",
      !meta || (meta.regions || []).length <= 1
    );
    document.getElementById("gtRuleNotes").textContent = meta ? meta.notes : "";
  }

  function renderGameMonitor(res) {
    const net = res.net || {};
    document.getElementById("gtNetRx").textContent =
      net.rx_mbs != null ? `${net.rx_mbs} MB/s (${net.rx_mbps} Mbps)` : "--";
    const linkParts = [];
    if (net.wifi_rx_mbps) {
      linkParts.push(`Wi-Fi ${Math.round(net.wifi_rx_mbps)} Mbps`);
      if (net.wifi_channel) linkParts.push(`信道 ${net.wifi_channel}`);
    } else if (net.link_speed) {
      linkParts.push(net.link_speed);
    }
    document.getElementById("gtLinkSpeed").textContent = linkParts.join(" · ") || "--";
    const my = res.my_ip;
    document.getElementById("gtMyIp").textContent = my
      ? `${my.regionName || ""}${my.city || ""} ${my.isp ? "(" + my.isp.split(" ")[0] + ")" : ""}`
      : "未知";

    const bnWrap = document.getElementById("gtBottlenecks");
    const bns = res.bottlenecks || [];
    bnWrap.innerHTML = bns
      .map(
        (b) => `
      <div class="gt-bottleneck ${esc(b.severity)}">
        <strong>${esc(b.title)}</strong>
        <span>${esc(b.detail)}</span>
      </div>`
      )
      .join("");

    const tbody = document.getElementById("gtProcsBody");
    const procs = res.processes || [];
    if (!procs.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">未检测到活跃的游戏下载或高写盘进程。</td></tr>`;
      return;
    }
    tbody.innerHTML = procs
      .map((p) => {
        const remotes = (p.remote_endpoints || [])
          .slice(0, 2)
          .map((r) => {
            const g = r.geo || {};
            const loc = g.regionName ? `${g.regionName}${g.city || ""}` : "";
            return `<div><code>${esc(r.ip)}:${esc(r.port)}</code> ${esc(loc)} (${r.count})</div>`;
          })
          .join("") || `<span class="muted">无外网 TCP</span>`;

        const actions = [];
        if (p.cdn_domains && p.cdn_domains.length) {
          actions.push(
            `<button class="btn btn-xs" data-gt-probe-domains="${esc(p.cdn_domains.join(","))}">测速 CDN</button>`
          );
        }
        if (p.recommended_game_id) {
          actions.push(
            `<button class="btn btn-primary btn-xs" data-gt-jump-game="${esc(p.recommended_game_id)}">多线程加速</button>`
          );
        }
        return `
        <tr>
          <td>
            <div><strong>${esc(p.display_name)}</strong></div>
            <div class="muted">${esc(p.platform)} · PID ${esc(p.pid)}</div>
          </td>
          <td class="tabular">${p.write_mbs.toFixed(1)} MB/s<br/><span class="muted">${Math.round(p.mem_mb)} MB / ${p.cpu_cores.toFixed(2)}核</span></td>
          <td class="tabular">${p.public_tcp_count}</td>
          <td class="tabular">${p.udp_count}</td>
          <td>${remotes}</td>
          <td><div class="btn-row">${actions.join("") || '<span class="muted">--</span>'}</div></td>
        </tr>`;
      })
      .join("");

    tbody.querySelectorAll("[data-gt-probe-domains]").forEach((btn) => {
      btn.onclick = () => {
        document.getElementById("selCdnGroup").value = "custom";
        document.getElementById("inputCdnDomains").value = btn.dataset.gtProbeDomains;
        document.getElementById("btnProbeCdnHosts").click();
      };
    });
    tbody.querySelectorAll("[data-gt-jump-game]").forEach((btn) => {
      btn.onclick = () => {
        document.getElementById("selGameRule").value = btn.dataset.gtJumpGame;
        syncGameRuleUI();
        switchTab("patch-dl");
      };
    });
  }

  function renderCdnNodes(res) {
    gt.lastProbe = res;
    if (res.hosts_status) renderHostsStatus(res.hosts_status);
    const tbody = document.getElementById("gtCdnNodesBody");
    const nodes = res.nodes || [];
    if (!nodes.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">${esc(res.error || "未找到可用节点")}</td></tr>`;
      return;
    }
    const domains = res.domains || [];
    tbody.innerHTML = nodes
      .map((n, idx) => {
        const badge =
          n.same_region && n.same_isp
            ? '<span class="tag tag-ok">同省同网</span>'
            : n.same_isp
            ? '<span class="tag tag-accent">同运营商</span>'
            : n.same_region
            ? '<span class="tag tag-warn">同省跨网</span>'
            : '<span class="tag">跨省节点</span>';
        const rttTxt = n.rtt_ms != null ? `${n.rtt_ms} ms` : "超时";
        const spdTxt = n.speed_mbs != null ? `${n.speed_mbs} MB/s` : "--";
        return `
        <tr>
          <td><code>${esc(n.ip)}</code>${idx === 0 && n.rtt_ms != null ? ' <span class="tag tag-ok">推荐</span>' : ""}</td>
          <td>${esc((n.region || "") + (n.city || ""))}<br/><span class="muted">${esc(n.isp || "未知运营商")}</span></td>
          <td class="tabular">${esc(rttTxt)}</td>
          <td class="tabular"><strong>${esc(spdTxt)}</strong></td>
          <td>${badge}</td>
          <td>
            <div class="btn-row">
              <button class="btn btn-primary btn-xs" data-bind-ip="${esc(n.ip)}" data-bind-domains="${esc(domains.join(","))}">绑定 Hosts</button>
              <button class="btn btn-xs" data-pin-ip="${esc(n.ip)}">仅直连</button>
            </div>
          </td>
        </tr>`;
      })
      .join("");

    tbody.querySelectorAll("[data-bind-ip]").forEach((btn) => {
      btn.onclick = async () => {
        const ip = btn.dataset.bindIp;
        const doms = btn.dataset.bindDomains.split(",").filter(Boolean);
        const entries = doms.map((host) => ({ ip, host }));
        btn.disabled = true;
        try {
          const r = await apiPost("/api/cdn-hosts/apply", { entries });
          renderHostsStatus(r.status);
          toast(`已将 ${doms.length} 个域名临时绑定到 ${ip}，请暂停并继续游戏更新以重连`);
        } catch (e) {
          toast(e.message, true);
        } finally {
          btn.disabled = false;
        }
      };
    });
    tbody.querySelectorAll("[data-pin-ip]").forEach((btn) => {
      btn.onclick = () => {
        document.getElementById("inputPinnedIp").value = btn.dataset.pinIp;
        toast(`已填入内置引擎直连 IP: ${btn.dataset.pinIp}（免改 Hosts）`);
        switchTab("patch-dl");
      };
    });
  }

  function renderPackages(res) {
    gt.resolvedGame = res;
    const metaEl = document.getElementById("gtResolvedMeta");
    const parts = [res.game_name];
    if (res.latest_version) parts.push(`最新: ${res.latest_version}`);
    if (res.local_version) parts.push(`本地: ${res.local_version}`);
    if (res.patch_dir) parts.push(`建议目录: ${res.patch_dir}`);
    metaEl.textContent = parts.join(" · ");

    if (res.cdn_domains && res.cdn_domains.length && res.packages && res.packages[0]) {
      document.getElementById("inputCdnDomains").value = res.cdn_domains.join(", ");
      document.getElementById("inputCdnTestUrl").value = res.packages[0].url || "";
    }

    const tbody = document.getElementById("gtPackagesBody");
    const pkgs = res.packages || [];
    if (!pkgs.length) {
      tbody.innerHTML = `<tr><td colspan="5" class="empty-cell">未找到可用补丁或整包直链。</td></tr>`;
      return;
    }
    tbody.innerHTML = pkgs
      .map(
        (p, idx) => `
      <tr>
        <td>
          <strong>${esc(p.name)}</strong>${p.recommended ? ' <span class="tag tag-ok">推荐</span>' : ""}
          <div class="muted">${esc(p.target_filename || "")}</div>
        </td>
        <td><span class="tag">${esc(p.kind)}</span></td>
        <td class="tabular">${fmtBytes(p.size_bytes)}</td>
        <td><code>${esc(p.md5 || "无")}</code></td>
        <td>
          <div class="btn-row">
            <button class="btn btn-primary btn-xs" data-pkg-dl="${idx}">加速下载</button>
            <button class="btn btn-xs" data-pkg-copy="${idx}">复制直链</button>
          </div>
        </td>
      </tr>`
      )
      .join("");

    tbody.querySelectorAll("[data-pkg-dl]").forEach((btn) => {
      btn.onclick = () => startPackageDownload(pkgs[Number(btn.dataset.pkgDl)]);
    });
    tbody.querySelectorAll("[data-pkg-copy]").forEach((btn) => {
      btn.onclick = async () => {
        const p = pkgs[Number(btn.dataset.pkgCopy)];
        try {
          const r = await apiPost("/api/downloaders/dispatch", { downloader_id: "copy", url: p.url });
          toast(r.message, !r.ok);
        } catch (e) {
          toast(e.message, true);
        }
      };
    });
  }

  async function startPackageDownload(pkg) {
    const did = document.getElementById("selDownloader").value || "builtin";
    const threads = Number(document.getElementById("inputDlThreads").value) || 16;
    const pinnedIp = (document.getElementById("inputPinnedIp").value || "").trim();
    const saveDir = (document.getElementById("inputGameInstallDir").value || "").trim() || pkg.save_dir || "";

    try {
      if (did === "builtin") {
        await apiPost("/api/builtin-download/start", {
          url: pkg.url,
          save_dir: saveDir,
          filename: pkg.target_filename,
          threads,
          md5: pkg.md5 || "",
          sha256: pkg.sha256 || "",
          pinned_ip: pinnedIp,
        });
        toast(`已加入内置多线程下载队列：${pkg.target_filename}`);
        refreshBuiltinDownloads();
      } else {
        const r = await apiPost("/api/downloaders/dispatch", {
          downloader_id: did,
          url: pkg.url,
          save_dir: saveDir,
          filename: pkg.target_filename,
          threads,
        });
        toast(r.message, !r.ok);
      }
    } catch (e) {
      toast(e.message, true);
    }
  }

  function renderBuiltinQueue(items) {
    const wrap = document.getElementById("gtDlQueue");
    if (!wrap) return;
    if (!items.length) {
      wrap.innerHTML = `<div class="empty-state">当前没有内置下载任务。</div>`;
      return;
    }
    const statusLabel = {
      probing: "探测分块中",
      downloading: "多线程下载中",
      verifying: "校验哈希中",
      done: "已完成",
      cancelled: "已取消",
      error: "失败",
    };
    wrap.innerHTML = items
      .map((d) => {
        const stTag =
          d.status === "done"
            ? "tag-ok"
            : d.status === "error"
            ? "tag-warn"
            : d.status === "downloading"
            ? "tag-accent"
            : "";
        const canCancel = d.status === "probing" || d.status === "downloading";
        return `
        <div class="gt-dl-item">
          <div class="gt-dl-top">
            <span class="gt-dl-name">${esc(d.filename)}</span>
            <div class="btn-row">
              <span class="tag ${stTag}">${esc(statusLabel[d.status] || d.status)}</span>
              ${canCancel ? `<button class="btn btn-xs" data-dl-cancel="${esc(d.id)}">取消</button>` : ""}
              <button class="btn btn-xs" data-dl-open="${esc(d.save_dir)}">打开目录</button>
            </div>
          </div>
          <div class="progress-track"><div class="progress-fill" style="width:${d.percent || 0}%"></div></div>
          <div class="gt-dl-meta tabular">
            <span>${fmtBytes(d.downloaded_bytes)} / ${fmtBytes(d.total_bytes)} (${d.percent || 0}%)</span>
            <span>速度: ${d.speed_mbs || 0} MB/s (${d.speed_mbps || 0} Mbps)</span>
            <span>${d.supports_range ? `${d.threads} 线程分块` : "单流"}</span>
            ${d.pinned_ip ? `<span>直连 ${esc(d.pinned_ip)}</span>` : ""}
            ${d.verify_result ? `<span>${esc(d.verify_result)}</span>` : ""}
            ${d.error ? `<span style="color:var(--danger)">${esc(d.error)}</span>` : ""}
          </div>
        </div>`;
      })
      .join("");

    wrap.querySelectorAll("[data-dl-cancel]").forEach((btn) => {
      btn.onclick = async () => {
        await apiPost("/api/builtin-download/cancel", { id: btn.dataset.dlCancel });
        refreshBuiltinDownloads();
      };
    });
    wrap.querySelectorAll("[data-dl-open]").forEach((btn) => {
      btn.onclick = async () => {
        const r = await apiPost("/api/downloaders/dispatch", {
          downloader_id: "open_dir",
          url: "http://localhost/",
          save_dir: btn.dataset.dlOpen,
        });
        toast(r.message, !r.ok);
      };
    });
  }

  async function refreshBuiltinDownloads() {
    try {
      const r = await apiGet("/api/builtin-download/list");
      renderBuiltinQueue(r.downloads || []);
    } catch (_) {}
  }

  window.refreshBuiltinDownloads = refreshBuiltinDownloads;

  async function clearHostsFlow() {
    try {
      const r = await apiPost("/api/cdn-hosts/clear", {});
      renderHostsStatus(r.status);
      toast("已清理全部临时 Hosts 绑定并刷新 DNS");
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function initGameTurbo() {
    const selCdn = document.getElementById("selCdnGroup");
    if (!selCdn) return;

    selCdn.onchange = () => applyCdnGroupSelection(selCdn.value);
    document.getElementById("selGameRule").onchange = syncGameRuleUI;
    document.getElementById("selDownloader").onchange = syncDownloaderNotes;

    document.getElementById("btnClearHosts").onclick = clearHostsFlow;
    document.getElementById("btnClearHostsInline").onclick = clearHostsFlow;

    document.getElementById("btnScanGames").onclick = async () => {
      const btn = document.getElementById("btnScanGames");
      btn.disabled = true;
      try {
        const res = await runAsyncTask("/api/games/monitor", { sample_sec: 1.5 });
        renderGameMonitor(res);
        toast("全游戏下载进程诊断完成");
      } catch (e) {
        toast(e.message, true);
      } finally {
        btn.disabled = false;
      }
    };

    document.getElementById("btnProbeCdnHosts").onclick = async () => {
      const btn = document.getElementById("btnProbeCdnHosts");
      const rawDom = document.getElementById("inputCdnDomains").value;
      const testUrl = document.getElementById("inputCdnTestUrl").value.trim();
      btn.disabled = true;
      try {
        const res = await runAsyncTask("/api/cdn-hosts/probe", { domains: rawDom, test_url: testUrl });
        renderCdnNodes(res);
        toast(res.recommended_ip ? `测速完成，推荐节点 ${res.recommended_ip}` : "测速完成");
      } catch (e) {
        toast(e.message, true);
      } finally {
        btn.disabled = false;
      }
    };

    document.getElementById("btnResolveGame").onclick = async () => {
      const btn = document.getElementById("btnResolveGame");
      btn.disabled = true;
      try {
        const res = await runAsyncTask("/api/games/resolve", {
          game_id: document.getElementById("selGameRule").value,
          region: document.getElementById("selGameRegion").value,
          install_dir: document.getElementById("inputGameInstallDir").value.trim(),
          manual_url: document.getElementById("inputManualUrl").value.trim(),
          manual_md5: document.getElementById("inputManualMd5").value.trim(),
          manual_sha256: document.getElementById("inputManualSha256").value.trim(),
        });
        renderPackages(res);
        toast(`已获取 ${res.packages.length} 个直链资源`);
      } catch (e) {
        toast(e.message, true);
      } finally {
        btn.disabled = false;
      }
    };

    document.getElementById("btnRefreshDownloaders").onclick = async () => {
      try {
        const r = await apiGet("/api/downloaders");
        if (gt.catalog) gt.catalog.downloaders = r.downloaders;
        renderDownloaders(r.downloaders || []);
        toast("已重新扫描本机下载器");
      } catch (e) {
        toast(e.message, true);
      }
    };

    document.getElementById("btnSaveCustomDl").onclick = async () => {
      try {
        const r = await apiPost("/api/downloaders/custom", {
          name: document.getElementById("inputCustomName").value.trim(),
          exe_path: document.getElementById("inputCustomExe").value.trim(),
          args_template: document.getElementById("inputCustomTpl").value.trim(),
        });
        if (gt.catalog) {
          gt.catalog.custom_downloader = r.custom_downloader;
          gt.catalog.downloaders = r.downloaders;
        }
        renderDownloaders(r.downloaders || []);
        toast("自定义下载器模板已保存");
      } catch (e) {
        toast(e.message, true);
      }
    };

    document.getElementById("btnRefreshBuiltinDl").onclick = refreshBuiltinDownloads;

    gt.dlPollTimer = setInterval(() => {
      if (document.getElementById("tab-patch-dl").classList.contains("active")) {
        refreshBuiltinDownloads();
      }
    }, 1000);

    try {
      const cat = await apiGet("/api/games/catalog");
      renderCatalog(cat);
    } catch (e) {
      toast("加载通用游戏配置失败: " + e.message, true);
    }
  }

  document.addEventListener("DOMContentLoaded", initGameTurbo);
})();
