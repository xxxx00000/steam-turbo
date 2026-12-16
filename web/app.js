const TOKEN = window.__STEAM_TURBO_TOKEN__ || "";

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

function toast(msg, isError = false) {
  const el = document.createElement("div");
  el.className = "toast" + (isError ? " error" : "");
  el.textContent = msg;
  document.getElementById("toastContainer").appendChild(el);
  setTimeout(() => el.remove(), 3800);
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
    await new Promise((r) => setTimeout(r, 450));
    const task = await apiGet(`/api/task/${task_id}`);
    msgEl.textContent = task.message || "处理中...";
    if (task.progress_total > 0) {
      const pct = Math.min(100, Math.round((task.progress_done / task.progress_total) * 100));
      progText.textContent = `${task.progress_done}/${task.progress_total} (${pct}%)`;
      progBar.style.width = `${pct}%`;
    }
    if (task.status === "done") {
      progBar.style.width = "100%";
      setTimeout(() => banner.classList.add("hidden"), 700);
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
  if (tabName === "monitor") {
    refreshMonitor();
  }
}

function renderBootstrap(data) {
  state.bootstrap = data;
  document.getElementById("steamPathDisplay").textContent = data.ok
    ? `Steam 目录：${data.steam_root}`
    : "未检测到 Steam 目录，请点击「更改目录」指定";

  const pill = document.getElementById("steamStatusPill");
  const stText = document.getElementById("steamStatusText");
  pill.classList.toggle("running", !!data.steam_running);
  pill.classList.toggle("stopped", !data.steam_running);
  stText.textContent = data.steam_running ? "Steam 运行中" : "Steam 未运行";

  // Sidebar current summary
  const cid = data.vdf_info?.cell_id_override ?? data.vdf_info?.current_cell_id;
  const region = (data.regions || []).find((r) => r.cell_id === cid);
  document.getElementById("sideRegion").textContent = region ? region.name : (cid != null ? `CellID ${cid}` : "自动");
  const dc = data.dev_cfg || {};
  document.getElementById("sideIpv4").textContent = dc.disable_dual_stack ? "已强制 IPv4" : "默认双栈";
  document.getElementById("sideHttp2").textContent = dc.disable_http2 ? "已关闭" : "默认开启";
  document.getElementById("sideSockets").textContent = dc.max_sockets_per_host ? String(dc.max_sockets_per_host) : "默认";

  // Populate regions dropdown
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

  // Populate tailored admin commands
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
    const wrap = document.createElement("div");
    wrap.className = "convar-item";
    const val = state.options[item.key];
    let controlHtml = "";
    if (item.type === "bool" || item.type === "inv_bool") {
      controlHtml = `<input type="checkbox" data-key="${item.key}" ${val ? "checked" : ""} ${enabled ? "" : "disabled"} />`;
    } else {
      controlHtml = `<input type="number" class="num-input" data-key="${item.key}" min="${item.min}" max="${item.max}" step="${item.step || 1}" value="${val ?? 0}" ${enabled ? "" : "disabled"} />`;
    }
    wrap.innerHTML = `
      <div class="convar-row">
        <div>
          <div class="convar-label">${item.label} <code>${item.convar}</code></div>
        </div>
        <div>${controlHtml}</div>
      </div>
      <div class="convar-desc">${item.desc}</div>
    `;
    const input = wrap.querySelector("input");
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
    box.appendChild(wrap);
  });
}

async function updatePreview() {
  try {
    const res = await apiPost("/api/preview-cfg", state.options);
    document.getElementById("devCfgPreview").textContent =
      res.content || "# （当前方案将移除 steam_dev.cfg，恢复 Steam 默认设置）";
  } catch (_) {}
}

function renderBackups(backups) {
  const list = document.getElementById("backupList");
  if (!backups.length) {
    list.innerHTML = `<div class="muted">暂无备份记录（首次应用优化时会自动生成）。</div>`;
    return;
  }
  list.innerHTML = "";
  backups.forEach((b) => {
    const row = document.createElement("div");
    row.className = "backup-item";
    row.innerHTML = `
      <div>
        <strong>${b.created_at}</strong> · <code>${b.label}</code>
        <div class="muted">CellID=${b.cell_id_override ?? b.current_cell_id ?? "自动"} | dev_cfg=${b.has_steam_dev_cfg ? "有" : "无"}</div>
      </div>
      <button class="btn btn-secondary btn-sm">回滚</button>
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
  const ring = document.getElementById("scoreRing");
  const num = document.getElementById("scoreNum");
  num.textContent = String(report.score);
  ring.className = "score-ring " + (report.score >= 85 ? "good" : report.score >= 60 ? "warn" : "bad");

  const errors = (report.findings || []).filter((f) => f.level === "error").length;
  const warns = (report.findings || []).filter((f) => f.level === "warn").length;
  document.getElementById("scanHeadline").textContent =
    errors === 0 && warns === 0
      ? "当前 Steam 下载环境状态极佳！"
      : `发现 ${errors} 项严重瓶颈、${warns} 项待优化项目`;
  document.getElementById("scanSubline").textContent =
    `近期日志峰值：${report.content_log?.peak_rate_mbps || 0} Mbps | 当前下载区域 CellID：${report.vdf_info?.cell_id_override ?? report.vdf_info?.current_cell_id ?? "自动"}`;

  const grid = document.getElementById("findingsGrid");
  grid.innerHTML = "";
  const levelMap = { ok: "正常", warn: "建议优化", error: "严重瓶颈" };
  (report.findings || []).forEach((f) => {
    const card = document.createElement("div");
    card.className = `finding-card ${f.level}`;
    card.innerHTML = `
      <div class="finding-top">
        <span class="finding-title">${f.title}</span>
        <span class="pill ${f.level}">${levelMap[f.level] || f.level}</span>
      </div>
      <div class="finding-summary">${f.summary}</div>
      <div class="finding-detail">${f.detail}</div>
    `;
    grid.appendChild(card);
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
    return `<div><code>${ep.ip}</code></div><div class="pill ${cls}" style="margin-top:4px;display:inline-block">${msText}</div>`;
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
      return `<tr><td>${r.name}</td><td><code>${r.server || "系统默认"}</code></td><td><code>${ips}</code></td></tr>`;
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
  vd.style.color = res.ipv6_bottleneck ? "#fbbf24" : "#34d399";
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
      sb.innerHTML = `<tr><td colspan="4" class="empty-cell">暂无活跃的外部 Steam 连接（开始下载游戏后会自动显示）。</td></tr>`;
    } else {
      sb.innerHTML = data.sockets
        .map(
          (s) => `<tr><td><code>${s.ip}</code></td><td>${s.port}</td><td><span class="pill ${s.proto === "IPv6" ? "warn" : "ok"}">${s.proto}</span></td><td>${s.count}</td></tr>`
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
          (x) => `<tr><td>${x.type}</td><td><code>${x.host}</code></td><td>${x.seconds}s</td><td>${(x.bytes / 1048576).toFixed(1)} MB</td><td><strong>${x.mbps} Mbps</strong></td></tr>`
        )
        .join("");
    }
  } catch (_) {}
}

async function init() {
  document.querySelectorAll(".nav-item").forEach((b) => {
    b.onclick = () => switchTab(b.dataset.tab);
  });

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

  const triggerScan = async () => {
    switchTab("scan");
    try {
      const report = await runAsyncTask("/api/scan", { include_cdn_probe: true });
      renderScanResult(report);
      toast("10 项全维度体检完成");
    } catch (e) {
      toast(e.message, true);
    }
  };
  document.getElementById("btnQuickScan").onclick = triggerScan;
  document.getElementById("btnRunScan").onclick = triggerScan;
  document.getElementById("btnJumpOptimize").onclick = () => {
    if (state.lastScan?.recommend) {
      applyRecommendationToForm(state.lastScan.recommend);
      toast("已按本次体检结果自动预填优化参数");
    }
    switchTab("optimize");
  };

  document.getElementById("btnRunBenchmark").onclick = async () => {
    try {
      const res = await runAsyncTask("/api/benchmark", { streams: 6, duration_sec: 4 });
      renderBenchmark(res);
      toast("IPv4 vs IPv6 并发测速完成");
    } catch (e) {
      toast(e.message, true);
    }
  };

  document.getElementById("btnRunCdnProbe").onclick = async () => {
    try {
      const rows = await runAsyncTask("/api/cdn-probe", {});
      renderCdnTable(rows);
      toast("全节点探测完成");
    } catch (e) {
      toast(e.message, true);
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
    try {
      const autoRestart = document.getElementById("chkAutoRestart").checked;
      await runAsyncTask("/api/apply", { ...state.options, auto_restart: autoRestart }, async (res) => {
        toast(`优化写入成功（备份 ${res.backup_id}）` + (res.restarted ? "，已重启 Steam" : ""));
        renderBootstrap(await apiGet("/api/bootstrap"));
      });
    } catch (e) {
      toast(e.message, true);
    }
  };

  document.getElementById("btnChangePath").onclick = async () => {
    const cur = state.bootstrap?.steam_root || "C:\\Program Files (x86)\\Steam";
    const val = window.prompt("请输入 Steam 安装根目录（包含 steam.exe 的文件夹）：", cur);
    if (!val) return;
    try {
      const data = await apiPost("/api/steam-path", { path: val });
      renderBootstrap(data);
      toast("已切换 Steam 目录");
    } catch (e) {
      toast(e.message, true);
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
      try {
        const res = await apiPost("/api/tool", { action: btn.dataset.tool });
        toast(res.message, !res.ok);
        renderBootstrap(await apiGet("/api/bootstrap"));
      } catch (e) {
        toast(e.message, true);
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
