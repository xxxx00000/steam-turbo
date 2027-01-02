/* Shell renderer: binds navigation, 4-style switcher, light/dark/system switcher, notices & task bar */

import { ROUTE_TITLES } from "../core/state_store.js";
import { icon, navIcon } from "./icons.js";

const META_THEME_COLORS = {
  apple: { light: "#f2f2f7", dark: "#000000" },
  material3: { light: "#f5fafb", dark: "#0e1415" },
  nothing: { light: "#f5f5f5", dark: "#000000" },
  spatial: { light: "#e5eaf2", dark: "#0b1019" },
};

function applyDocumentThemeAttrs(uiStyle, resolvedTheme, themePref) {
  const root = document.documentElement;
  const changed = root.dataset.uiStyle !== uiStyle || root.dataset.theme !== resolvedTheme;
  if (changed) root.classList.add("theme-switching");
  root.dataset.uiStyle = uiStyle;
  root.dataset.theme = resolvedTheme;
  root.dataset.themePref = themePref;
  root.style.colorScheme = resolvedTheme;
  const meta = document.getElementById("metaThemeColor");
  if (meta && META_THEME_COLORS[uiStyle]) {
    meta.setAttribute("content", META_THEME_COLORS[uiStyle][resolvedTheme]);
  }
  if (changed) {
    requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove("theme-switching")));
  }
}

export function mountShell({ store, actions }) {
  document.querySelectorAll("[data-icon]").forEach((el) => {
    el.innerHTML = icon(el.dataset.icon, "ico-sm", 1.65);
  });

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => actions.setRoute(btn.dataset.route));
  });
  document.querySelectorAll("[data-theme-pref]").forEach((btn) => {
    btn.addEventListener("click", () => actions.setThemePref(btn.dataset.themePref));
  });
  document.getElementById("toastStack").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-dismiss-notice]");
    if (btn) actions.dismissNotice(Number(btn.dataset.dismissNotice));
  });

  // Inline Steam path editor
  const readRow = document.getElementById("steamLocRead");
  const form = document.getElementById("steamLocForm");
  const input = document.getElementById("inputSteamDir");
  document.getElementById("btnOpenPathEdit").addEventListener("click", () => {
    input.value = store.getState().bootstrap?.steam_root || "";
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
      await actions.setSteamRoot(input.value.trim());
      form.classList.add("hidden");
      readRow.classList.remove("hidden");
    } catch {
      // Action already emitted error notice
    }
  });

  document.getElementById("btnDismissInline").addEventListener("click", () => {
    const last = store.getState().notices.at(-1);
    if (last) actions.dismissNotice(last.id);
  });

  function render(state) {
    applyDocumentThemeAttrs(state.uiStyle, state.resolvedTheme, state.themePref);

    const title = ROUTE_TITLES[state.route] || "Game Turbo";
    document.getElementById("pageTitle").textContent = title;
    document.title = `${title} · Game & Steam Turbo`;

    document.querySelectorAll(".nav-btn").forEach((btn) => {
      const active = btn.dataset.route === state.route;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-current", active ? "page" : "false");
      const ico = btn.querySelector("[data-nav-icon]");
      if (ico) ico.innerHTML = navIcon(ico.dataset.navIcon, active, state.uiStyle);
    });

    document.querySelectorAll(".view-pane").forEach((pane) => {
      pane.classList.toggle("active", pane.id === `view-${state.route}`);
    });

    document.querySelectorAll("[data-theme-pref]").forEach((btn) => {
      const on = btn.dataset.themePref === state.themePref;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    });

    const bs = state.bootstrap;
    if (bs) {
      const pathText = bs.ok ? bs.steam_root : "未检测到 Steam";
      const pathEl = document.getElementById("steamPathLabel");
      pathEl.textContent = pathText;
      pathEl.title = pathText;
      const chip = document.getElementById("steamChip");
      chip.classList.toggle("on", Boolean(bs.steam_running));
      document.getElementById("steamChipText").textContent = bs.steam_running ? "Steam 运行中" : "Steam 未运行";

      const cid = bs.vdf_info?.cell_id_override ?? bs.vdf_info?.current_cell_id;
      const region = (bs.regions || []).find((r) => r.cell_id === cid);
      document.getElementById("railRegion").textContent = region
        ? region.name.replace("中国 - ", "")
        : cid != null
        ? `ID ${cid}`
        : "自动";
      const dc = bs.dev_cfg || {};
      document.getElementById("railIpv4").textContent = dc.disable_dual_stack ? "仅 IPv4" : "默认双栈";
      document.getElementById("railHttp2").textContent = dc.disable_http2 ? "已关闭" : "默认开启";
      document.getElementById("railSockets").textContent = dc.max_sockets_per_host ? `${dc.max_sockets_per_host}` : "默认";
    }

    const hostsEntries = state.catalog?.hosts_status?.entries || state.bootstrap?.hosts_status?.entries || [];
    const hostsChip = document.getElementById("hostsChip");
    hostsChip.classList.toggle("accent", hostsEntries.length > 0);
    document.getElementById("hostsChipText").textContent = `Hosts ${hostsEntries.length}`;

    // Task progress strip
    const task = state.task;
    const strip = document.getElementById("taskStrip");
    strip.classList.toggle("hidden", !task.active);
    if (task.active) {
      document.getElementById("taskMsg").textContent = state.uiStyle === "nothing" ? `[RUNNING] ${task.message}` : task.message;
      document.getElementById("taskPct").textContent = task.total > 0 ? `${task.done}/${task.total} (${task.percent}%)` : "";
      document.getElementById("taskFill").style.width = `${task.percent}%`;
    }

    // Notices: Toast stack (Apple/M3/Spatial) vs Inline status strip (Nothing)
    const stack = document.getElementById("toastStack");
    stack.innerHTML = (state.notices || [])
      .map((n) => {
        const msg = n.message.replace(/</g, "&lt;");
        const closeBtn = n.kind === "error"
          ? `<button type="button" class="toast-close" data-dismiss-notice="${n.id}" aria-label="关闭通知">×</button>`
          : "";
        return `<div class="toast ${n.kind === "error" ? "error" : ""}"><span>${msg}</span>${closeBtn}</div>`;
      })
      .join("");

    const inline = document.getElementById("inlineStatus");
    const last = (state.notices || []).at(-1);
    inline.classList.toggle("hidden", !last);
    inline.classList.toggle("is-error", Boolean(last && last.kind === "error"));
    if (last) {
      const prefix = last.kind === "error" ? "[ERROR] " : last.kind === "ok" ? "[OK] " : "[INFO] ";
      document.getElementById("inlineStatusText").textContent = `${prefix}${last.message}`;
    }
  }

  store.subscribe((state) => render(state));
  render(store.getState());
}
