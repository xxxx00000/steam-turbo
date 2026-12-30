const TOKEN = window.__STEAM_TURBO_TOKEN__ || "";
const THEME_KEY = "app-theme";
const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");

const SVG_ICONS = {
  sun: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>',
  moon: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>',
  ok: '<svg class="ico-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>',
  warn: '<svg class="ico-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/></svg>',
  error: '<svg class="ico-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" x2="12" y1="8" y2="12"/><line x1="12" x2="12.01" y1="16" y2="16"/></svg>',
};

const TAB_TITLES = {
  "game-cdn": "全游戏诊断 & CDN 优选",
  "patch-dl": "多线程补丁加速",
  scan: "诊断体检",
  optimize: "下载优化",
  cdn: "节点与 DNS",
  monitor: "实时监控",
};

const state = {
  bootstrap: null,
  lastScan: null,
  activePreset: "high_speed",
  options: {
    preset: "high_speed",
    cell_id: 0,
    use_dev_cfg: true,
    clear_throttle: true,
    disable_dual_stack: true,
    disable_http2: true,
    max_sockets_per_host: 24,
    default_initial_sources: 10,
    max_initial_sources: 15,
    max_servers_to_request: 20,
    rate_improvement: 1.0,
    epoch_sec: 3,
  },
  monitorTimer: null,
};

function applyTheme(pref) {
  const resolved = pref === "system" ? (mediaQuery.matches ? "dark" : "light") : pref;
  document.documentElement.dataset.theme = resolved;
  document.documentElement.dataset.themePref = pref;
  localStorage.setItem(THEME_KEY, pref);
  syncThemeControls(pref, resolved);
}

function syncThemeControls(pref, resolved) {
  document.querySelectorAll("[data-theme-pref]").forEach((btn) => {
    const active = btn.dataset.themePref === pref;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  const quickBtn = document.getElementById("btnQuickTheme");
  if (quickBtn) {
    quickBtn.innerHTML = resolved === "dark" ? SVG_ICONS.sun : SVG_ICONS.moon;
    quickBtn.title = resolved === "dark" ? "切换至浅色主题" : "切换至深色主题";
  }
}

function toggleLightDark() {
  const current = document.documentElement.dataset.theme === "dark" ? "dark" : "light";
  applyTheme(current === "dark" ? "light" : "dark");
}

function toast(msg, isError = false) {
  const el = document.createElement("div");
  el.className = "toast" + (isError ? " error" : "");
  el.textContent = msg;
  document.getElementById("toastContainer").appendChild(el);
  setTimeout(() => el.remove(), 3600);
}

async function apiGet(url) {
  const resp = await fetch(url, { cache: "no-store" });
  const data = await resp.json();
  if (!resp.ok) throw new Error(data.error || "请求失败");
  return data;
}

async function apiPost(url, body = {}) {
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Session-Token": TOKEN,
    },
    body: JSON.stringify(body),
  });
  const data = await resp.json();
  if (!resp.ok) throw new Error(data.error || "操作失败");
  return data;
}

async function runAsyncTask(url, body, onDone) {
  const banner = document.getElementById("taskBanner");
  const msgEl = document.getElementById("taskMessage");
  const progText = document.getElementById("taskProgressText");
  const progBar = document.getElementById("taskProgressBar");

  banner.classList.remove("hidden");
  msgEl.textContent = "正在启动任务...";
  progText.textContent = "";
  progBar.style.width = "8%";

  const { task_id } = await apiPost(url, body);

  while (true) {
    await new Promise((r) => setTimeout(r, 400));
    const task = await apiGet(`/api/task/${task_id}`);
    msgEl.textContent = task.message || "处理中...";
    if (task.progress_total > 0) {
      const pct = Math.min(100, Math.round((task.progress_done / task.progress_total) * 100));
      progText.textContent = `${task.progress_done}/${task.progress_total} (${pct}%)`;
      progBar.style.width = `${pct}%`;
    }
    if (task.status === "done") {
      progBar.style.width = "100%";
      setTimeout(() => banner.classList.add("hidden"), 650);
      if (onDone) onDone(task.result);
      return task.result;
    }
    if (task.status === "error") {
      banner.classList.add("hidden");
      throw new Error(task.error || "任务执行失败");
    }
  }
}

function switchTab(tabName) {
  document.querySelectorAll(".nav-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });
  document.getElementById("viewTitle").textContent = TAB_TITLES[tabName] || "Steam Turbo";
  if (tabName === "monitor") {
    refreshMonitor();
  }
  if (tabName === "patch-dl" && window.refreshBuiltinDownloads) {
    window.refreshBuiltinDownloads();
  }
}

function renderBootstrap(data) {
  state.bootstrap = data;
  document.getElementById("steamPathDisplay").textContent = data.ok
    ? data.steam_root
    : "未检测到 Steam 目录";

  const pill = document.getElementById("steamStatusPill");
  const stText = document.getElementById("steamStatusText");
  pill.classList.toggle("running", !!data.steam_running);
  pill.classList.toggle("stopped", !data.steam_running);
  stText.textContent = data.steam_running ? "Steam 运行中" : "Steam 未运行";

  const cid = data.vdf_info?.cell_id_override ?? data.vdf_info?.current_cell_id;
  const region = (data.regions || []).find((r) => r.cell_id === cid);
  document.getElementById("sideRegion").textContent = region ? region.name : (cid != null ? `CellID ${cid}` : "自动");
  const dc = data.dev_cfg || {};
  document.getElementById("sideIpv4").textContent = dc.disable_dual_stack ? "已强制 IPv4" : "默认双栈";
  document.getElementById("sideHttp2").textContent = dc.disable_http2 ? "已关闭" : "默认开启";
  document.getElementById("sideSockets").textContent = dc.max_sockets_per_host ? String(dc.max_sockets_per_host) : "默认";

  const sel = document.getElementById("selRegion");
  sel.innerHTML = "";
  (data.regions || []).forEach((r) => {
    const opt = document.createElement("option");
    opt.value = String(r.cell_id);
    opt.textContent = `${r.name} (CellID ${r.cell_id}) — ${r.note}`;
    sel.appendChild(opt);
  });
  sel.value = String(state.options.cell_id);
  document.getElementById("chkClearThrottle").checked = !!state.options.clear_throttle;

  const ac = data.admin_commands || {};
  const cmdText = [ac.tcp, ac.defender].filter(Boolean).join("\n");
  document.getElementById("adminCmdsBox").textContent = cmdText || "netsh int tcp set global autotuninglevel=normal";

  renderPresets(data.presets || {});
  renderConvars(data.convars_meta || []);
  renderBackups(data.backups || []);
  updatePreview();
}

function renderPresets(presets) {
  const grid = document.getElementById("presetsGrid");
  grid.innerHTML = "";
  Object.values(presets).forEach((p) => {
    const card = document.createElement("button");
    card.type = "button";
    card.className = "preset-card" + (state.activePreset === p.id ? " active" : "");
    card.innerHTML = `<h4>${p.name}</h4><p>${p.desc}</p>`;
    card.onclick = () => {
      state.activePreset = p.id;
      Object.assign(state.options, p, { preset: p.id });
      document.getElementById("selRegion").value = String(p.cell_id);
      document.getElementById("chkUseDevCfg").checked = !!p.use_dev_cfg;
      document.getElementById("chkClearThrottle").checked = !!p.clear_throttle;
      renderPresets(presets);
      renderConvars(state.bootstrap.convars_meta || []);
      updatePreview();
    };
    grid.appendChild(card);
  });
}

function applyRecommendationToForm(rec) {
  if (!rec || !state.bootstrap) return;
  const presets = state.bootstrap.presets || {};
  const presetObj = presets[rec.preset] || presets.high_speed;
  if (presetObj) {
    state.activePreset = presetObj.id;
    Object.assign(state.options, presetObj, { preset: presetObj.id });
  }
  if (rec.cell_id !== undefined) state.options.cell_id = rec.cell_id;
  if (rec.disable_dual_stack !== undefined) state.options.disable_dual_stack = !!rec.disable_dual_stack;
  if (rec.disable_http2 !== undefined) state.options.disable_http2 = !!rec.disable_http2;
  if (rec.max_sockets_per_host !== undefined) state.options.max_sockets_per_host = rec.max_sockets_per_host;
  if (rec.clear_throttle !== undefined) state.options.clear_throttle = !!rec.clear_throttle;

  document.getElementById("selRegion").value = String(state.options.cell_id);
  document.getElementById("chkUseDevCfg").checked = !!state.options.use_dev_cfg;
  document.getElementById("chkClearThrottle").checked = !!state.options.clear_throttle;
  renderPresets(presets);
  renderConvars(state.bootstrap.convars_meta || []);
  updatePreview();
}

function renderConvars(meta) {
  const box = document.getElementById("convarsContainer");
  box.innerHTML = "";
  const enabled = state.options.use_dev_cfg;
  meta.forEach((item) => {
    const row = document.createElement("div");
    row.className = "setting-row";
    const val = state.options[item.key];
    let controlHtml = "";
    if (item.type === "bool" || item.type === "inv_bool") {
      controlHtml = `<label class="switch"><input type="checkbox" data-key="${item.key}" ${val ? "checked" : ""} ${enabled ? "" : "disabled"} /><span class="switch-track"></span></label>`;
    } else {
      controlHtml = `<input type="number" class="input num-input" data-key="${item.key}" min="${item.min}" max="${item.max}" step="${item.step || 1}" value="${val ?? 0}" ${enabled ? "" : "disabled"} />`;
    }
    row.innerHTML = `
      <div class="setting-info">
        <div class="setting-title">${item.label} <code>${item.convar}</code></div>
        <div class="setting-desc">${item.desc}</div>
      </div>
      <div>${controlHtml}</div>
    `;
    const input = row.querySelector("input");
    input.onchange = () => {
      state.activePreset = "custom";
      state.options.preset = "custom";
      if (input.type === "checkbox") {
        state.options[item.key] = input.checked;
      } else {
        state.options[item.key] = item.type === "float" ? parseFloat(input.value) : parseInt(input.value, 10);
      }
      updatePreview();
    };
    box.appendChild(row);
  });
}

async function updatePreview() {
  try {
    const res = await apiPost("/api/preview-cfg", state.options);
    document.getElementById("devCfgPreview").textContent =
      res.content || "# 当前方案将移除 steam_dev.cfg，恢复 Steam 默认设置";
  } catch (_) {}
}

function renderBackups(backups) {
  const list = document.getElementById("backupList");
  if (!backups.length) {
    list.innerHTML = `<div class="empty-state">暂无备份记录，首次应用优化时会自动创建。</div>`;
    return;
  }
  list.innerHTML = "";
  backups.forEach((b) => {
    const row = document.createElement("div");
    row.className = "backup-row";
    row.innerHTML = `
      <div>
        <strong class="tabular">${b.created_at}</strong> · <code>${b.label}</code>
        <div class="muted">CellID=${b.cell_id_override ?? b.current_cell_id ?? "自动"} | dev_cfg=${b.has_steam_dev_cfg ? "有" : "无"}</div>
      </div>
      <button class="btn btn-sm" type="button">回滚</button>
    `;
    row.querySelector("button").onclick = async () => {
      try {
        const autoRestart = document.getElementById("chkAutoRestart").checked;
        await runAsyncTask("/api/restore", { backup_id: b.id, auto_restart: autoRestart }, async () => {
          toast("已无损回滚到选定备份");
          renderBootstrap(await apiGet("/api/bootstrap"));
        });
      } catch (e) {
        toast(e.message, true);
      }
    };
    list.appendChild(row);
  });
}

function renderScanResult(report) {
  state.lastScan = report;
  const tier = report.score >= 85 ? "good" : report.score >= 60 ? "warn" : "bad";
  document.getElementById("scoreNum").textContent = String(report.score);
  document.getElementById("scoreBadge").className = `score-badge ${tier}`;
  const fill = document.getElementById("healthMeterFill");
  fill.style.width = `${Math.max(4, report.score)}%`;
  fill.className = `health-meter-fill ${tier}`;

  const findings = report.findings || [];
  const errors = findings.filter((f) => f.level === "error").length;
  const warns = findings.filter((f) => f.level === "warn").length;
  const oks = findings.filter((f) => f.level === "ok").length;

  document.getElementById("scanHeadline").textContent =
    errors === 0 && warns === 0
      ? "当前 Steam 下载环境状态极佳"
      : `发现 ${errors} 项异常、${warns} 项待优化`;
  document.getElementById("scanSubline").textContent =
    `近期日志峰值：${report.content_log?.peak_rate_mbps || 0} Mbps · 当前下载区域 CellID：${report.vdf_info?.cell_id_override ?? report.vdf_info?.current_cell_id ?? "自动"}`;

  const countsEl = document.getElementById("summaryCounts");
  countsEl.innerHTML = `
    ${errors ? `<span class="pill error tabular">${errors} 项异常</span>` : ""}
    ${warns ? `<span class="pill warn tabular">${warns} 项待优化</span>` : ""}
    <span class="pill ok tabular">${oks} 项正常</span>
  `;

  const grid = document.getElementById("findingsGrid");
  grid.innerHTML = "";
  const levelMap = { ok: "正常", warn: "建议优化", error: "严重瓶颈" };
  findings.forEach((f) => {
    const row = document.createElement("div");
    row.className = "audit-row";
    const iconSvg = SVG_ICONS[f.level] || SVG_ICONS.ok;
    row.innerHTML = `
      <span class="audit-icon ${f.level}" aria-hidden="true">${iconSvg}</span>
      <div class="audit-body">
        <div class="audit-top">
          <span class="audit-title">${f.title}</span>
          <span class="pill ${f.level}">${levelMap[f.level] || f.level}</span>
        </div>
        <div class="audit-summary">${f.summary}</div>
        <div class="audit-detail">${f.detail}</div>
      </div>
    `;
    grid.appendChild(row);
  });

  if (report.cdn_probe && report.cdn_probe.length) {
    renderCdnTable(report.cdn_probe);
  }
}

function renderCdnTable(rows) {
  const tbody = document.getElementById("cdnTableBody");
  tbody.innerHTML = "";
  const fmtEp = (ep) => {
    if (!ep || !ep.ip) return `<span class="muted">不可达/超时</span>`;
    const msText = ep.tls_ms != null ? `TCP ${ep.tcp_ms}ms / TLS ${ep.tls_ms}ms` : `TCP ${ep.tcp_ms}ms`;
    const cls = ep.status === "ok" ? "ok" : ep.status === "congested" || ep.status === "slow" ? "warn" : "error";
    return `<div class="ep-cell"><code>${ep.ip}</code><span class="pill ${cls} tabular">${msText}</span></div>`;
  };
  rows.forEach((r) => {
    const v4Bad = !r.ipv4 || r.ipv4.status !== "ok";
    const v6Bad = !r.ipv6 || r.ipv6.status !== "ok";
    let badge = `<span class="pill ok">畅通</span>`;
    if (r.group === "overseas" && v4Bad && v6Bad) {
      badge = `<span class="pill error">TLS 拥塞 / 慎选</span>`;
    } else if (v4Bad && v6Bad) {
      badge = `<span class="pill warn">延迟较高</span>`;
    }
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><code>${r.host}</code></td>
      <td>${r.label}</td>
      <td>${fmtEp(r.ipv4)}</td>
      <td>${fmtEp(r.ipv6)}</td>
      <td>${badge}</td>
    `;
    tbody.appendChild(tr);
  });
}

function renderDnsTable(data) {
  const tbody = document.getElementById("dnsTableBody");
  const rows = data.rows || [];
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="3" class="empty-cell">DNS 查询未返回结果。</td></tr>`;
    return;
  }
  tbody.innerHTML = rows
    .map((r) => {
      const ips = Array.isArray(r.ips) ? r.ips.join(", ") : (r.ips || "无结果");
      return `<tr><td>${r.name}</td><td><code>${r.server || "系统默认"}</code></td><td><code class="tabular">${ips}</code></td></tr>`;
    })
    .join("");
}

function renderBenchmark(res) {
  const v4 = res.ipv4?.mbps || 0;
  const v6 = res.ipv6?.mbps || 0;
  const maxRef = Math.max(100, v4, v6);
  document.getElementById("benchV4Val").textContent = `${res.ipv4.mb_s} MB/s (${v4} Mbps)`;
  document.getElementById("benchV6Val").textContent = `${res.ipv6.mb_s} MB/s (${v6} Mbps)`;
  document.getElementById("benchV4Bar").style.width = `${Math.min(100, Math.round((v4 / maxRef) * 100))}%`;
  document.getElementById("benchV6Bar").style.width = `${Math.min(100, Math.round((v6 / maxRef) * 100))}%`;
  const vd = document.getElementById("benchVerdict");
  vd.textContent = res.verdict;
  vd.className = "bench-verdict " + (res.ipv6_bottleneck ? "is-warn" : "is-ok");
}

async function refreshMonitor() {
  try {
    const data = await apiGet("/api/monitor");
    document.getElementById("monRate").textContent = data.latest_rate_mbps != null ? `${data.latest_rate_mbps} Mbps` : "--";
    document.getElementById("monPeak").textContent = data.peak_rate_mbps ? `${data.peak_rate_mbps} Mbps` : "--";
    document.getElementById("monCell").textContent = data.last_cell_id != null ? `CellID ${data.last_cell_id}` : "--";
    const protos = [];
    if (data.used_ipv4) protos.push("IPv4");
    if (data.used_ipv6) protos.push("IPv6");
    document.getElementById("monProto").textContent = protos.join(" + ") || "--";

    const sb = document.getElementById("monSocketsBody");
    if (!data.sockets || !data.sockets.length) {
      sb.innerHTML = `<tr><td colspan="4" class="empty-cell">暂无活跃外部 Steam 连接（下载游戏时会自动显示）。</td></tr>`;
    } else {
      sb.innerHTML = data.sockets
        .map(
          (s) => `<tr><td><code class="tabular">${s.ip}</code></td><td class="tabular">${s.port}</td><td><span class="pill ${s.proto === "IPv6" ? "warn" : "ok"}">${s.proto}</span></td><td class="tabular">${s.count}</td></tr>`
        )
        .join("");
    }

    const st = document.getElementById("monStatsBody");
    if (!data.server_stats || !data.server_stats.length) {
      st.innerHTML = `<tr><td colspan="5" class="empty-cell">暂无最近完成的节点统计记录。</td></tr>`;
    } else {
      st.innerHTML = data.server_stats
        .slice()
        .reverse()
        .map(
          (x) => `<tr><td>${x.type}</td><td><code>${x.host}</code></td><td class="tabular">${x.seconds}s</td><td class="tabular">${(x.bytes / 1048576).toFixed(1)} MB</td><td><strong class="tabular">${x.mbps} Mbps</strong></td></tr>`
        )
        .join("");
    }
  } catch (_) {}
}

async function init() {
  // Initialize theme controls and system listener
  const currentPref = document.documentElement.dataset.themePref || "system";
  const currentResolved = document.documentElement.dataset.theme || "light";
  syncThemeControls(currentPref, currentResolved);

  document.querySelectorAll("[data-theme-pref]").forEach((btn) => {
    btn.onclick = () => applyTheme(btn.dataset.themePref);
  });
  document.getElementById("btnQuickTheme").onclick = toggleLightDark;

  if (mediaQuery.addEventListener) {
    mediaQuery.addEventListener("change", () => {
      if ((localStorage.getItem(THEME_KEY) || "system") === "system") {
        applyTheme("system");
      }
    });
  }

  document.querySelectorAll(".nav-item").forEach((b) => {
    b.onclick = () => switchTab(b.dataset.tab);
  });

  // Inline Steam path editor (no window.prompt)
  const pathRead = document.getElementById("pathReadView");
  const pathForm = document.getElementById("pathEditForm");
  const pathInput = document.getElementById("inputSteamPath");

  document.getElementById("btnEditPath").onclick = () => {
    pathInput.value = state.bootstrap?.steam_root || "C:\\Program Files (x86)\\Steam";
    pathRead.classList.add("hidden");
    pathForm.classList.remove("hidden");
    pathInput.focus();
    pathInput.select();
  };

  document.getElementById("btnCancelPath").onclick = () => {
    pathForm.classList.add("hidden");
    pathRead.classList.remove("hidden");
  };

  pathForm.onsubmit = async (e) => {
    e.preventDefault();
    const val = pathInput.value.trim();
    if (!val) return;
    try {
      const data = await apiPost("/api/steam-path", { path: val });
      renderBootstrap(data);
      pathForm.classList.add("hidden");
      pathRead.classList.remove("hidden");
      toast("已切换 Steam 目录");
    } catch (err) {
      toast(err.message, true);
    }
  };

  document.getElementById("selRegion").onchange = (e) => {
    state.activePreset = "custom";
    state.options.preset = "custom";
    state.options.cell_id = parseInt(e.target.value, 10);
  };

  document.getElementById("chkClearThrottle").onchange = (e) => {
    state.options.clear_throttle = e.target.checked;
  };

  document.getElementById("chkUseDevCfg").onchange = (e) => {
    state.options.use_dev_cfg = e.target.checked;
    renderConvars(state.bootstrap?.convars_meta || []);
    updatePreview();
  };

  document.getElementById("btnRunScan").onclick = async () => {
    const btn = document.getElementById("btnRunScan");
    btn.disabled = true;
    try {
      const report = await runAsyncTask("/api/scan", { include_cdn_probe: true });
      renderScanResult(report);
      toast("10 项全维度体检完成");
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  };

  document.getElementById("btnJumpOptimize").onclick = () => {
    if (state.lastScan?.recommend) {
      applyRecommendationToForm(state.lastScan.recommend);
      toast("已按本次体检结果自动预填优化参数");
    }
    switchTab("optimize");
  };

  document.getElementById("btnRunBenchmark").onclick = async () => {
    const btn = document.getElementById("btnRunBenchmark");
    btn.disabled = true;
    try {
      const res = await runAsyncTask("/api/benchmark", { streams: 6, duration_sec: 4 });
      renderBenchmark(res);
      toast("IPv4 vs IPv6 并发测速完成");
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  };

  document.getElementById("btnRunCdnProbe").onclick = async () => {
    const btn = document.getElementById("btnRunCdnProbe");
    btn.disabled = true;
    try {
      const rows = await runAsyncTask("/api/cdn-probe", {});
      renderCdnTable(rows);
      toast("全节点探测完成");
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  };

  document.getElementById("btnDnsCompare").onclick = async () => {
    const btn = document.getElementById("btnDnsCompare");
    btn.disabled = true;
    try {
      const data = await apiPost("/api/dns-compare", { host: "dl.steam.clngaa.com" });
      renderDnsTable(data);
      toast("DNS 解析对比完成");
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  };

  document.getElementById("btnApplyOpt").onclick = async () => {
    const btn = document.getElementById("btnApplyOpt");
    btn.disabled = true;
    try {
      const autoRestart = document.getElementById("chkAutoRestart").checked;
      await runAsyncTask("/api/apply", { ...state.options, auto_restart: autoRestart }, async (res) => {
        toast(`优化写入成功（备份 ${res.backup_id}）` + (res.restarted ? "，已重启 Steam" : ""));
        renderBootstrap(await apiGet("/api/bootstrap"));
      });
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  };

  document.getElementById("btnOpenBackups").onclick = async () => {
    try {
      const r = await apiPost("/api/tool", { action: "open_backups_dir" });
      toast(r.message, !r.ok);
    } catch (e) { toast(e.message, true); }
  };

  document.getElementById("btnCopyAdminCmds").onclick = async () => {
    const text = document.getElementById("adminCmdsBox").textContent || "";
    try {
      await navigator.clipboard.writeText(text);
      toast("已复制管理员修复命令到剪贴板");
    } catch (_) {
      toast("请手动选中文本框中的命令复制", true);
    }
  };

  document.querySelectorAll("[data-tool]").forEach((btn) => {
    btn.onclick = async () => {
      btn.disabled = true;
      try {
        const res = await apiPost("/api/tool", { action: btn.dataset.tool });
        toast(res.message, !res.ok);
        renderBootstrap(await apiGet("/api/bootstrap"));
      } catch (e) {
        toast(e.message, true);
      } finally {
        btn.disabled = false;
      }
    };
  });

  document.getElementById("btnRefreshMonitor").onclick = refreshMonitor;
  state.monitorTimer = setInterval(() => {
    if (document.getElementById("tab-monitor").classList.contains("active")) {
      refreshMonitor();
    }
  }, 3000);

  try {
    const data = await apiGet("/api/bootstrap");
    renderBootstrap(data);
  } catch (e) {
    toast(e.message, true);
  }
}

document.addEventListener("DOMContentLoaded", init);
