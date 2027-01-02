/* Zero-DOM business actions orchestrating api_client and state_store */

import { ROUTES, THEME_PREFS, UI_STYLE_IDS, resolveThemeMode } from "./state_store.js";

export function createActions({
  store,
  api,
  copyTextFn = async () => false,
  isSystemDarkFn = () => false,
  onRouteSync = () => {},
  setTimeoutFn = (fn, ms) => setTimeout(fn, ms),
  setIntervalFn = (fn, ms) => setInterval(fn, ms),
  clearIntervalFn = (id) => clearInterval(id),
} = {}) {
  let noticeSeq = 1;
  let queueTimer = null;
  let monTimer = null;

  function notify(message, kind = "info", ttlMs = null) {
    const id = noticeSeq++;
    const item = { id, message: String(message), kind };
    const next = [...store.getState().notices.slice(-4), item];
    store.patch({ notices: next }, "notices");
    const effectiveTtl = ttlMs ?? (kind === "error" ? 0 : 3800);
    if (effectiveTtl > 0) {
      setTimeoutFn(() => dismissNotice(id), effectiveTtl);
    }
    return id;
  }

  function dismissNotice(id) {
    const cur = store.getState().notices;
    const filtered = cur.filter((n) => n.id !== id);
    if (filtered.length !== cur.length) {
      store.patch({ notices: filtered }, "notices");
    }
  }

  function setBusy(key, value) {
    store.patch({ busy: { ...store.getState().busy, [key]: Boolean(value) } }, "busy");
  }

  async function withTask(busyKey, url, body) {
    setBusy(busyKey, true);
    store.patch(
      { task: { active: true, message: "正在启动任务…", done: 0, total: 0, percent: 8 } },
      "task",
    );
    try {
      const result = await api.runTask(url, body, (t) => {
        const done = Number(t.progress_done || 0);
        const total = Number(t.progress_total || 0);
        const percent = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 20;
        store.patch(
          { task: { active: true, message: t.message || "处理中…", done, total, percent } },
          "task",
        );
      });
      store.patch(
        { task: { active: false, message: "完成", done: 1, total: 1, percent: 100 } },
        "task",
      );
      return result;
    } catch (err) {
      store.patch(
        { task: { active: false, message: "", done: 0, total: 0, percent: 0 } },
        "task",
      );
      notify(err.message, "error");
      throw err;
    } finally {
      setBusy(busyKey, false);
    }
  }

  function syncPolling(route) {
    if (queueTimer) {
      clearIntervalFn(queueTimer);
      queueTimer = null;
    }
    if (monTimer) {
      clearIntervalFn(monTimer);
      monTimer = null;
    }
    if (route === "patch-dl") {
      queueTimer = setIntervalFn(() => refreshBuiltinDownloads(), 1000);
    } else if (route === "steam-mon" && !store.getState().monitorPaused) {
      monTimer = setIntervalFn(() => refreshSteamMonitor(), 3000);
    }
  }

  function toggleMonitorPause() {
    const next = !store.getState().monitorPaused;
    store.patch({ monitorPaused: next }, "monitor-pause");
    syncPolling(store.getState().route);
    return next;
  }

  function setRoute(route) {
    const target = ROUTES.includes(route) ? route : "game-cdn";
    onRouteSync(target);
    store.patch({ route: target }, "route");
    syncPolling(target);
    if (target === "patch-dl") refreshBuiltinDownloads();
    if (target === "steam-mon") refreshSteamMonitor();
  }

  function setUiStyle(styleId) {
    if (!UI_STYLE_IDS.includes(styleId)) return false;
    store.patch({ uiStyle: styleId }, "style");
    return true;
  }

  function setThemePref(pref) {
    if (!THEME_PREFS.includes(pref)) return false;
    const resolvedTheme = resolveThemeMode(pref, isSystemDarkFn());
    store.patch({ themePref: pref, resolvedTheme }, "theme");
    return true;
  }

  function toggleLightDark() {
    const next = store.getState().resolvedTheme === "dark" ? "light" : "dark";
    return setThemePref(next);
  }

  function handleSystemThemeChange() {
    const { themePref } = store.getState();
    if (themePref === "system") {
      store.patch({ resolvedTheme: resolveThemeMode("system", isSystemDarkFn()) }, "theme");
    }
  }

  async function refreshBootstrap() {
    const bs = await api.get("/api/bootstrap");
    store.patch({ bootstrap: bs }, "bootstrap");
    await refreshOptPreview();
    return bs;
  }

  async function refreshCatalog() {
    const cat = await api.get("/api/games/catalog");
    const s = store.getState();
    const updates = { catalog: cat };
    if (!s.cdnDomainsInput && cat.cdn_groups && cat.cdn_groups.length) {
      updates.selectedCdnGroup = cat.cdn_groups[0].id;
      updates.cdnDomainsInput = cat.cdn_groups[0].domains.join(", ");
    }
    store.patch(updates, "catalog");
    return cat;
  }

  async function initApp() {
    syncPolling(store.getState().route);
    try {
      await Promise.all([refreshBootstrap(), refreshCatalog()]);
    } catch (err) {
      notify(err.message, "error");
    }
  }

  async function setSteamRoot(path) {
    try {
      const bs = await api.post("/api/steam-path", { path });
      store.patch({ bootstrap: bs }, "bootstrap");
      notify("已更新 Steam 安装目录", "ok");
      return bs;
    } catch (err) {
      notify(err.message, "error");
      throw err;
    }
  }

  /* ---- NetworkLab (Game Monitor & CDN Hosts) ---- */
  async function scanGames(sampleSec = 1.5) {
    const res = await withTask("gameScan", "/api/games/monitor", { sample_sec: sampleSec });
    store.patch({ lastGameScan: res }, "game-scan");
    notify("全游戏下载进程诊断完成", "ok");
    return res;
  }

  async function probeCdnHosts(domains, testUrl = "") {
    const res = await withTask("cdnHostsProbe", "/api/cdn-hosts/probe", {
      domains,
      test_url: testUrl,
    });
    store.patch({ lastCdnHostsProbe: res }, "cdn-hosts-probe");
    if (res.hosts_status && store.getState().catalog) {
      store.patch({ catalog: { ...store.getState().catalog, hosts_status: res.hosts_status } }, "hosts");
    }
    notify(res.recommended_ip ? `测速完成，推荐节点 ${res.recommended_ip}` : "测速完成", "ok");
    return res;
  }

  async function bindHosts(ip, domains) {
    setBusy("bindHosts", true);
    try {
      const r = await api.post("/api/cdn-hosts/apply", {
        entries: domains.map((host) => ({ ip, host })),
      });
      const cat = store.getState().catalog;
      store.patch(
        {
          manualHostsBlock: null,
          catalog: cat ? { ...cat, hosts_status: r.status } : cat,
        },
        "hosts",
      );
      notify(`已将 ${domains.length} 个域名临时绑定至 ${ip}`, "ok");
      return r;
    } catch (err) {
      if (err.data?.manual_block) {
        store.patch({ manualHostsBlock: { error: err.message, block: err.data.manual_block } }, "hosts");
      }
      notify(err.message, "error");
      return { ok: false, error: err.message };
    } finally {
      setBusy("bindHosts", false);
    }
  }

  async function clearHosts() {
    setBusy("clearHosts", true);
    try {
      const r = await api.post("/api/cdn-hosts/clear", {});
      const cat = store.getState().catalog;
      store.patch(
        {
          manualHostsBlock: null,
          catalog: cat ? { ...cat, hosts_status: r.status } : cat,
        },
        "hosts",
      );
      notify("已清理全部临时 Hosts 规则并刷新 DNS", "ok");
      return r;
    } catch (err) {
      notify(err.message, "error");
      return { ok: false, error: err.message };
    } finally {
      setBusy("clearHosts", false);
    }
  }

  /* ---- PatchHub (Game Catalog & Multi-thread Downloaders) ---- */
  async function resolveGame(params) {
    const res = await withTask("resolveGame", "/api/games/resolve", params);
    const updates = { lastResolvedGame: res };
    if (res.cdn_domains?.length && res.packages?.[0]) {
      updates.selectedCdnGroup = "custom";
      updates.cdnDomainsInput = res.cdn_domains.join(", ");
      updates.cdnTestUrlInput = res.packages[0].url || "";
    }
    store.patch(updates, "resolved-game");
    notify(`已获取 ${res.packages?.length || 0} 个直链资源`, "ok");
    return res;
  }

  async function refreshDownloaders() {
    try {
      const r = await api.get("/api/downloaders");
      const cat = store.getState().catalog;
      if (cat) store.patch({ catalog: { ...cat, downloaders: r.downloaders } }, "downloaders");
      notify("已重新扫描本机下载器", "ok");
      return r.downloaders;
    } catch (err) {
      notify(err.message, "error");
      return [];
    }
  }

  async function saveCustomDownloader(cfg) {
    try {
      const r = await api.post("/api/downloaders/custom", cfg);
      const cat = store.getState().catalog;
      if (cat) {
        store.patch(
          { catalog: { ...cat, custom_downloader: r.custom_downloader, downloaders: r.downloaders } },
          "downloaders",
        );
      }
      notify("已保存自定义下载器模板", "ok");
      return r;
    } catch (err) {
      notify(err.message, "error");
      throw err;
    }
  }

  async function refreshBuiltinDownloads() {
    try {
      const r = await api.get("/api/builtin-download/list");
      const cat = store.getState().catalog;
      if (cat) {
        store.patch({ catalog: { ...cat, builtin_downloads: r.downloads || [] } }, "downloads");
      }
      return r.downloads || [];
    } catch {
      return [];
    }
  }

  async function startBuiltinDownload(payload) {
    try {
      const r = await api.post("/api/builtin-download/start", payload);
      notify(`已加入内置多线程队列：${payload.filename}`, "ok");
      await refreshBuiltinDownloads();
      return r;
    } catch (err) {
      notify(err.message, "error");
      throw err;
    }
  }

  async function cancelBuiltinDownload(id) {
    await api.post("/api/builtin-download/cancel", { id });
    return refreshBuiltinDownloads();
  }

  async function dispatchExternal(payload) {
    try {
      const r = await api.post("/api/downloaders/dispatch", payload);
      notify(r.message, r.ok ? "ok" : "error");
      return r;
    } catch (err) {
      notify(err.message, "error");
      throw err;
    }
  }

  /* ---- SteamEngine ---- */
  async function scanSteam(includeCdnProbe = true) {
    const res = await withTask("steamScan", "/api/scan", { include_cdn_probe: includeCdnProbe });
    store.patch({ lastScan: res, lastCdnProbe: res.cdn_probe || [] }, "scan");
    notify(`体检完成，综合健康分 ${res.score}`, "ok");
    return res;
  }

  async function benchmarkSteam(streams = 6, durationSec = 4) {
    const res = await withTask("steamBench", "/api/benchmark", { streams, duration_sec: durationSec });
    store.patch({ lastBenchmark: res }, "bench");
    notify("IPv4 / IPv6 并发测速完成", "ok");
    return res;
  }

  async function probeSteamCdns() {
    const rows = await withTask("steamCdn", "/api/cdn-probe", {});
    store.patch({ lastCdnProbe: rows }, "cdn-probe");
    notify("Steam 全节点探测完成", "ok");
    return rows;
  }

  async function compareDns(host = "dl.steam.clngaa.com") {
    setBusy("dnsCompare", true);
    try {
      const data = await api.post("/api/dns-compare", { host });
      store.patch({ lastDnsCompare: data }, "dns-compare");
      notify("DNS 解析对比完成", "ok");
      return data;
    } catch (err) {
      notify(err.message, "error");
      throw err;
    } finally {
      setBusy("dnsCompare", false);
    }
  }

  async function refreshSteamMonitor() {
    try {
      const data = await api.get("/api/monitor");
      store.patch({ lastMonitor: data }, "monitor");
      return data;
    } catch {
      return null;
    }
  }

  async function refreshOptPreview() {
    try {
      const r = await api.post("/api/preview-cfg", store.getState().optDraft);
      store.patch({ optPreview: r.content || "" }, "opt-preview");
      return r.content || "";
    } catch {
      return "";
    }
  }

  function selectPreset(presetId) {
    const preset = store.getState().bootstrap?.presets?.[presetId];
    if (!preset) return;
    store.patch(
      { optPreset: presetId, optDraft: { ...store.getState().optDraft, ...preset } },
      "opt-draft",
    );
    refreshOptPreview();
  }

  function updateOptDraft(partial) {
    store.patch({ optDraft: { ...store.getState().optDraft, ...partial } }, "opt-preview");
    refreshOptPreview();
  }

  function applyScanRecommendation() {
    const scan = store.getState().lastScan;
    const bs = store.getState().bootstrap;
    if (!scan || !bs) {
      setRoute("steam-opt");
      return;
    }
    const rec = scan.recommend || {};
    const preset = bs.presets?.[rec.preset] || bs.presets?.high_speed || {};
    store.patch(
      {
        optPreset: rec.preset || "high_speed",
        optDraft: { ...store.getState().optDraft, ...preset, ...rec, use_dev_cfg: true },
      },
      "opt-draft",
    );
    refreshOptPreview();
    setRoute("steam-opt");
    notify("已按体检建议预填优化参数", "ok");
  }

  async function applySteamOpt(autoRestart = true) {
    const res = await withTask("steamApply", "/api/apply", {
      ...store.getState().optDraft,
      auto_restart: autoRestart,
    });
    notify(`优化已写入（备份 ${res.backup_id}）${res.restarted ? "，已重启 Steam" : ""}`, "ok");
    await refreshBootstrap();
    return res;
  }

  async function restoreBackup(backupId, autoRestart = true) {
    const res = await withTask("steamRestore", "/api/restore", {
      backup_id: backupId,
      auto_restart: autoRestart,
    });
    notify(`已无损回滚至 ${res.restored_id}`, "ok");
    await refreshBootstrap();
    return res;
  }

  async function runSteamTool(action) {
    setBusy(`tool:${action}`, true);
    try {
      const res = await api.post("/api/tool", { action });
      notify(res.message, res.ok ? "ok" : "error");
      await refreshBootstrap();
      return res;
    } catch (err) {
      notify(err.message, "error");
      throw err;
    } finally {
      setBusy(`tool:${action}`, false);
    }
  }

  async function copy(text, okMsg = "已复制到剪贴板") {
    const ok = await copyTextFn(text);
    notify(ok ? okMsg : "复制失败，请手动选中复制", ok ? "ok" : "error");
    return ok;
  }

  function destroy() {
    if (queueTimer) clearIntervalFn(queueTimer);
    if (monTimer) clearIntervalFn(monTimer);
    queueTimer = null;
    monTimer = null;
  }

  return {
    notify,
    dismissNotice,
    setRoute,
    setUiStyle,
    setThemePref,
    toggleLightDark,
    handleSystemThemeChange,
    initApp,
    refreshBootstrap,
    refreshCatalog,
    setSteamRoot,
    scanGames,
    probeCdnHosts,
    bindHosts,
    clearHosts,
    resolveGame,
    refreshDownloaders,
    saveCustomDownloader,
    refreshBuiltinDownloads,
    startBuiltinDownload,
    cancelBuiltinDownload,
    dispatchExternal,
    scanSteam,
    benchmarkSteam,
    probeSteamCdns,
    compareDns,
    refreshSteamMonitor,
    toggleMonitorPause,
    refreshOptPreview,
    selectPreset,
    updateOptDraft,
    applyScanRecommendation,
    applySteamOpt,
    restoreBackup,
    runSteamTool,
    copy,
    destroy,
  };
}
