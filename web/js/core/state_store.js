/* Zero-DOM single source of truth state store with storage persistence */

export const UI_STYLES = [
  { id: "apple", label: "Apple", fullName: "Apple 精致桌面风" },
  { id: "material3", label: "M3", fullName: "Material 3 现代动态风" },
  { id: "nothing", label: "Nothing", fullName: "Nothing 极客工业风" },
  { id: "spatial", label: "Spatial", fullName: "Spatial 空间玻璃风" },
];

export const UI_STYLE_IDS = UI_STYLES.map((s) => s.id);
export const THEME_PREFS = ["light", "dark", "system"];
export const ROUTES = [
  "game-cdn",
  "patch-dl",
  "steam-scan",
  "steam-opt",
  "steam-net",
  "steam-mon",
  "settings",
];

export const ROUTE_TITLES = {
  "game-cdn": "全游戏诊断 & CDN",
  "patch-dl": "多线程补丁加速",
  "steam-scan": "Steam 诊断体检",
  "steam-opt": "Steam 下载优化",
  "steam-net": "节点与 DNS",
  "steam-mon": "实时监控",
  settings: "设置",
};

export const STYLE_STORAGE_KEY = "gt-ui-style";
export const THEME_STORAGE_KEY = "gt-theme-pref";

export const DEFAULT_OPT_DRAFT = {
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
};

function safeRead(storage, key) {
  if (!storage || typeof storage.getItem !== "function") return null;
  try {
    return storage.getItem(key);
  } catch {
    return null;
  }
}

function safeWrite(storage, key, value) {
  if (!storage || typeof storage.setItem !== "function") return;
  try {
    storage.setItem(key, value);
  } catch {
    // Ignore storage quota/privacy mode failures
  }
}

export function resolveThemeMode(themePref, isSystemDark = false) {
  if (themePref === "light" || themePref === "dark") return themePref;
  return isSystemDark ? "dark" : "light";
}

export function createStore({
  storage = null,
  initialRoute = "game-cdn",
  isSystemDark = false,
} = {}) {
  const savedStyle = safeRead(storage, STYLE_STORAGE_KEY);
  const savedTheme = safeRead(storage, THEME_STORAGE_KEY);

  const uiStyle = UI_STYLE_IDS.includes(savedStyle) ? savedStyle : "apple";
  const themePref = THEME_PREFS.includes(savedTheme) ? savedTheme : "system";
  const route = ROUTES.includes(initialRoute) ? initialRoute : "game-cdn";

  const state = {
    route,
    uiStyle,
    themePref,
    resolvedTheme: resolveThemeMode(themePref, isSystemDark),
    task: { active: false, message: "", done: 0, total: 0, percent: 0 },
    notices: [],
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
    manualHostsBlock: null,
    optPreset: "high_speed",
    optDraft: { ...DEFAULT_OPT_DRAFT },
    optPreview: "",
    selectedGameId: "naraka_cn",
    selectedRegion: "cn",
    selectedCdnGroup: "naraka_cn",
    cdnDomainsInput: "",
    cdnTestUrlInput: "",
    pinnedIp: "",
    monitorPaused: false,
    busy: {},
  };

  const listeners = new Set();

  function emit(topic) {
    for (const fn of listeners) {
      fn(state, topic);
    }
  }

  function getState() {
    return state;
  }

  function subscribe(fn) {
    listeners.add(fn);
    return () => listeners.delete(fn);
  }

  function patch(partial, topic = "*") {
    Object.assign(state, partial);
    if (partial.uiStyle && UI_STYLE_IDS.includes(partial.uiStyle)) {
      safeWrite(storage, STYLE_STORAGE_KEY, partial.uiStyle);
    }
    if (partial.themePref && THEME_PREFS.includes(partial.themePref)) {
      safeWrite(storage, THEME_STORAGE_KEY, partial.themePref);
    }
    emit(topic);
  }

  return { getState, subscribe, patch };
}
