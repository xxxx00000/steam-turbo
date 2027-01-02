/* Workbench bootstrap, route synchronization, chrome state, and theme wiring */

import { apiGet, apiPost, toast } from "./api.js";
import { icon, navIcon } from "./icons.js";
import { ROUTE_TITLES, applyTheme, getState, patch, resolveTheme, setRoute, subscribe } from "./store.js";
import { mountGameCdnView } from "./views/game_cdn.js";
import { mountPatchAccelView } from "./views/patch_accel.js";
import { mountSteamScanView } from "./views/steam_scan.js";
import { mountSteamOptView } from "./views/steam_opt.js";
import { mountSteamNetView } from "./views/steam_net.js";
import { mountSteamMonView } from "./views/steam_mon.js";

function renderChrome(state) {
  document.getElementById("pageTitle").textContent = ROUTE_TITLES[state.route] || "Game Turbo";

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    const active = btn.dataset.route === state.route;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-current", active ? "page" : "false");
    const icoWrap = btn.querySelector("[data-nav-icon]");
    if (icoWrap) icoWrap.innerHTML = navIcon(icoWrap.dataset.navIcon, active);
  });

  document.querySelectorAll(".view-pane").forEach((pane) => {
    pane.classList.toggle("active", pane.id === `view-${state.route}`);
  });

  const resolved = resolveTheme(state.themePref);
  document.querySelectorAll("[data-theme-pref]").forEach((btn) => {
    const on = btn.dataset.themePref === state.themePref;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-pressed", on ? "true" : "false");
  });
  const quickBtn = document.getElementById("btnQuickTheme");
  quickBtn.innerHTML = icon(resolved === "dark" ? "sun" : "moon", "ico", 1.75);
  quickBtn.setAttribute("aria-label", resolved === "dark" ? "切换至浅色主题" : "切换至深色主题");
  quickBtn.title = resolved === "dark" ? "切换至浅色主题" : "切换至深色主题";

  const bs = state.bootstrap;
  if (bs) {
    document.getElementById("steamPathLabel").textContent = bs.ok ? bs.steam_root : "未检测到 Steam";
    const steamChip = document.getElementById("steamChip");
    steamChip.classList.toggle("on", !!bs.steam_running);
    document.getElementById("steamChipText").textContent = bs.steam_running ? "Steam 运行中" : "Steam 未运行";

    const cid = bs.vdf_info?.cell_id_override ?? bs.vdf_info?.current_cell_id;
    const region = (bs.regions || []).find((r) => r.cell_id === cid);
    document.getElementById("railRegion").textContent = region ? region.name.replace("中国 - ", "") : (cid != null ? `ID ${cid}` : "自动");
    const dc = bs.dev_cfg || {};
    document.getElementById("railIpv4").textContent = dc.disable_dual_stack ? "仅 IPv4" : "默认双栈";
    document.getElementById("railHttp2").textContent = dc.disable_http2 ? "已关闭" : "默认开启";
    document.getElementById("railSockets").textContent = dc.max_sockets_per_host ? `${dc.max_sockets_per_host}` : "默认";
  }

  const hostsEntries = (state.catalog?.hosts_status?.entries) || (state.bootstrap?.hosts_status?.entries) || [];
  const hostsChip = document.getElementById("hostsChip");
  hostsChip.classList.toggle("accent", hostsEntries.length > 0);
  document.getElementById("hostsChipText").textContent = `Hosts ${hostsEntries.length}`;
}

export async function refreshBootstrap() {
  const bs = await apiGet("/api/bootstrap");
  patch({ bootstrap: bs }, "bootstrap");
  return bs;
}

export async function refreshCatalog() {
  const cat = await apiGet("/api/games/catalog");
  const updates = { catalog: cat };
  const s = getState();
  if (!s.cdnDomainsInput && cat.cdn_groups && cat.cdn_groups.length) {
    updates.selectedCdnGroup = cat.cdn_groups[0].id;
    updates.cdnDomainsInput = cat.cdn_groups[0].domains.join(", ");
  }
  patch(updates, "catalog");
  return cat;
}

async function init() {
  document.querySelectorAll("[data-icon]").forEach((el) => {
    el.innerHTML = icon(el.dataset.icon, "ico-sm", 1.75);
  });

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => setRoute(btn.dataset.route));
  });

  document.querySelectorAll("[data-theme-pref]").forEach((btn) => {
    btn.addEventListener("click", () => applyTheme(btn.dataset.themePref));
  });

  document.getElementById("btnQuickTheme").addEventListener("click", () => {
    const resolved = resolveTheme(getState().themePref);
    applyTheme(resolved === "dark" ? "light" : "dark");
  });

  // Steam path inline editor
  const readRow = document.getElementById("steamLocRead");
  const form = document.getElementById("steamLocForm");
  const input = document.getElementById("inputSteamDir");
  document.getElementById("btnOpenPathEdit").addEventListener("click", () => {
    input.value = getState().bootstrap?.steam_root || "";
    readRow.classList.add("hidden");
    form.classList.remove("hidden");
    input.focus();
  });
  document.getElementById("btnCancelPathEdit").addEventListener("click", () => {
    form.classList.add("hidden");
    readRow.classList.remove("hidden");
  });
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const bs = await apiPost("/api/steam-path", { path: input.value.trim() });
      patch({ bootstrap: bs }, "bootstrap");
      form.classList.add("hidden");
      readRow.classList.remove("hidden");
      toast("已更新 Steam 安装目录");
    } catch (e) {
      toast(e.message, true);
    }
  });

  window.addEventListener("hashchange", () => {
    const hash = (window.location.hash || "").replace(/^#/, "");
    if (ROUTE_TITLES[hash]) patch({ route: hash }, "route");
  });

  subscribe((state) => renderChrome(state));

  // Mount all six view modules
  mountGameCdnView(document.getElementById("view-game-cdn"));
  mountPatchAccelView(document.getElementById("view-patch-dl"));
  mountSteamScanView(document.getElementById("view-steam-scan"));
  mountSteamOptView(document.getElementById("view-steam-opt"));
  mountSteamNetView(document.getElementById("view-steam-net"));
  mountSteamMonView(document.getElementById("view-steam-mon"));

  renderChrome(getState());

  try {
    await Promise.all([refreshBootstrap(), refreshCatalog()]);
  } catch (e) {
    toast(e.message, true);
  }
}

document.addEventListener("DOMContentLoaded", init);
