/* Single source of truth reactive store for Game & Steam Turbo */

export const ROUTES = [
  "game-cdn",
  "patch-dl",
  "steam-scan",
  "steam-opt",
  "steam-net",
  "steam-mon",
];

export const ROUTE_TITLES = {
  "game-cdn": "全游戏诊断 & CDN",
  "patch-dl": "多线程补丁加速",
  "steam-scan": "Steam 诊断体检",
  "steam-opt": "Steam 下载优化",
  "steam-net": "节点与 DNS",
  "steam-mon": "实时监控",
};

const THEME_KEY = "gt-theme-pref";
const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");

const initialState = {
  route: readInitialRoute(),
  themePref: readThemePref(),
  bootstrap: null,
  catalog: null,
  lastScan: null,
  lastBenchmark: null,
  lastCdnProbe: null,
  lastDnsCompare: null,
  lastMonitor: null,
  lastGameScan: null,
  lastCdnHostsProbe: null,
  lastResolvedGame: null,
  optPreset: "high_speed",
  optDraft: {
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
  selectedGameId: "naraka_cn",
  selectedRegion: "cn",
  selectedCdnGroup: "naraka_cn",
  cdnDomainsInput: "",
  cdnTestUrlInput: "",
  pinnedIp: "",
};

const listeners = new Set();

function readInitialRoute() {
  const hash = (window.location.hash || "").replace(/^#/, "");
  return ROUTES.includes(hash) ? hash : "game-cdn";
}

function readThemePref() {
  try {
    const val = localStorage.getItem(THEME_KEY);
    if (val === "light" || val === "dark" || val === "system") return val;
  } catch (_) {}
  return "system";
}

export function getState() {
  return initialState;
}

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function patch(partial, topic = "*") {
  Object.assign(initialState, partial);
  for (const fn of listeners) {
    fn(initialState, topic);
  }
}

export function setRoute(route) {
  const target = ROUTES.includes(route) ? route : "game-cdn";
  if (window.location.hash !== `#${target}`) {
    window.history.replaceState(null, "", `#${target}`);
  }
  patch({ route: target }, "route");
}

export function resolveTheme(pref) {
  return pref === "system" ? (mediaQuery.matches ? "dark" : "light") : pref;
}

export function applyTheme(pref) {
  const resolved = resolveTheme(pref);
  const root = document.documentElement;
  root.classList.add("theme-switching");
  root.dataset.theme = resolved;
  root.dataset.themePref = pref;
  root.style.colorScheme = resolved;
  const meta = document.getElementById("metaThemeColor");
  if (meta) meta.setAttribute("content", resolved === "dark" ? "#111110" : "#f4f2ee");
  try { localStorage.setItem(THEME_KEY, pref); } catch (_) {}
  patch({ themePref: pref }, "theme");
  requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove("theme-switching")));
}

mediaQuery.addEventListener("change", () => {
  if (initialState.themePref === "system") applyTheme("system");
});
