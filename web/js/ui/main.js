/* UI entry point: wires zero-DOM core layer to shell and 6 pure presentation views */

import { createActions } from "../core/actions.js";
import { createApiClient } from "../core/api_client.js";
import { ROUTE_TITLES, createStore } from "../core/state_store.js";
import { mountShell } from "./shell.js";
import { mountGameCdnView } from "./views/game_cdn.js";
import { mountPatchAccelView } from "./views/patch_accel.js";
import { mountSettingsView } from "./views/settings.js";
import { mountSteamMonView } from "./views/steam_mon.js";
import { mountSteamNetView } from "./views/steam_net.js";
import { mountSteamOptView } from "./views/steam_opt.js";
import { mountSteamScanView } from "./views/steam_scan.js";

function readInitialRoute() {
  const hash = (window.location.hash || "").replace(/^#/, "");
  return ROUTE_TITLES[hash] ? hash : "game-cdn";
}

function bootstrap() {
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  const store = createStore({
    storage: window.localStorage,
    initialRoute: readInitialRoute(),
    isSystemDark: mq.matches,
  });
  const api = createApiClient({
    fetchFn: (...args) => window.fetch(...args),
    getToken: () => window.__STEAM_TURBO_TOKEN__ || "",
  });
  const actions = createActions({
    store,
    api,
    copyTextFn: async (text) => {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        return false;
      }
    },
    isSystemDarkFn: () => mq.matches,
    onRouteSync: (route) => {
      if (window.location.hash !== `#${route}`) {
        window.history.replaceState(null, "", `#${route}`);
      }
    },
  });

  mq.addEventListener("change", () => actions.handleSystemThemeChange());
  window.addEventListener("hashchange", () => {
    const hash = (window.location.hash || "").replace(/^#/, "");
    if (ROUTE_TITLES[hash]) actions.setRoute(hash);
  });

  const ctx = { store, actions };
  mountShell(ctx);
  mountGameCdnView(document.getElementById("view-game-cdn"), ctx);
  mountPatchAccelView(document.getElementById("view-patch-dl"), ctx);
  mountSteamScanView(document.getElementById("view-steam-scan"), ctx);
  mountSteamOptView(document.getElementById("view-steam-opt"), ctx);
  mountSteamNetView(document.getElementById("view-steam-net"), ctx);
  mountSteamMonView(document.getElementById("view-steam-mon"), ctx);
  mountSettingsView(document.getElementById("view-settings"), ctx);

  actions.initApp();
}

document.addEventListener("DOMContentLoaded", bootstrap);
