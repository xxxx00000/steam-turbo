import assert from "node:assert/strict";
import test from "node:test";

import { createActions } from "../web/js/core/actions.js";
import { createApiClient } from "../web/js/core/api_client.js";
import { STYLE_STORAGE_KEY, THEME_STORAGE_KEY, createStore } from "../web/js/core/state_store.js";

function createMemoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    dump: () => Object.fromEntries(map),
  };
}

function mockResp(data, ok = true, status = 200) {
  return {
    ok,
    status,
    json: async () => data,
  };
}

test("store initializes defaults and persists uiStyle & themePref", () => {
  const storage = createMemoryStorage();
  const store = createStore({ storage, isSystemDark: true });
  assert.equal(store.getState().uiStyle, "apple");
  assert.equal(store.getState().themePref, "system");
  assert.equal(store.getState().resolvedTheme, "dark");

  const api = createApiClient({ fetchFn: async () => mockResp({}), getToken: () => "tok" });
  const actions = createActions({ store, api, isSystemDarkFn: () => true });

  assert.equal(actions.setUiStyle("nothing"), true);
  assert.equal(actions.setUiStyle("invalid-style"), false);
  assert.equal(actions.setThemePref("light"), true);
  assert.equal(store.getState().uiStyle, "nothing");
  assert.equal(store.getState().resolvedTheme, "light");
  assert.equal(storage.getItem(STYLE_STORAGE_KEY), "nothing");
  assert.equal(storage.getItem(THEME_STORAGE_KEY), "light");

  // Reloading store restores persisted values
  const reloaded = createStore({ storage, isSystemDark: false });
  assert.equal(reloaded.getState().uiStyle, "nothing");
  assert.equal(reloaded.getState().themePref, "light");
  assert.equal(reloaded.getState().resolvedTheme, "light");
});

test("actions run async scanSteam task and apply recommendation", async () => {
  let polls = 0;
  const fetchFn = async (url, opts) => {
    if (url === "/api/scan") {
      assert.equal(opts.headers["X-Session-Token"], "secret");
      return mockResp({ task_id: "t1" });
    }
    if (url === "/api/task/t1") {
      polls += 1;
      if (polls === 1) return mockResp({ status: "running", progress_done: 1, progress_total: 2, message: "检测中…" });
      return mockResp({
        status: "done",
        result: { score: 66, findings: [], cdn_probe: [{ host: "a" }], recommend: { preset: "balanced", disable_dual_stack: true } },
      });
    }
    if (url === "/api/preview-cfg") return mockResp({ content: "@bDisableDualStackDownloads 1\n" });
    return mockResp({});
  };

  const store = createStore();
  store.patch({
    bootstrap: {
      presets: {
        high_speed: { id: "high_speed", max_sockets_per_host: 24 },
        balanced: { id: "balanced", max_sockets_per_host: 12 },
      },
    },
  });
  const api = createApiClient({ fetchFn, getToken: () => "secret", sleepFn: async () => {} });
  const actions = createActions({ store, api, setTimeoutFn: () => 0 });

  await actions.scanSteam(true);
  assert.equal(store.getState().lastScan.score, 66);
  assert.equal(store.getState().task.active, false);

  actions.applyScanRecommendation();
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(store.getState().route, "steam-opt");
  assert.equal(store.getState().optPreset, "balanced");
  assert.equal(store.getState().optDraft.max_sockets_per_host, 12);
  assert.equal(store.getState().optDraft.disable_dual_stack, true);
});

test("bindHosts preserves manualHostsBlock on UAC cancellation", async () => {
  const fetchFn = async () =>
    mockResp({ ok: false, error: "UAC cancelled", manual_block: "112.95.12.97 d90.gdl.netease.com" }, false, 400);
  const store = createStore();
  store.patch({ catalog: { hosts_status: { entries: [] } } });
  const api = createApiClient({ fetchFn, getToken: () => "t" });
  const actions = createActions({ store, api, setTimeoutFn: () => 0 });

  const res = await actions.bindHosts("112.95.12.97", ["d90.gdl.netease.com"]);
  assert.equal(res.ok, false);
  assert.equal(store.getState().manualHostsBlock.block, "112.95.12.97 d90.gdl.netease.com");
  assert.equal(store.getState().notices.at(-1).kind, "error");
});

test("selectPreset updates optDraft and triggers preview refresh", async () => {
  const fetchFn = async (url, opts) => {
    if (url === "/api/preview-cfg") {
      const body = JSON.parse(opts.body);
      return mockResp({ content: `@cCSClientMaxNumSocketsPerHost ${body.max_sockets_per_host}\n` });
    }
    return mockResp({});
  };
  const store = createStore();
  store.patch({ bootstrap: { presets: { balanced: { id: "balanced", max_sockets_per_host: 12, use_dev_cfg: true } } } });
  const api = createApiClient({ fetchFn, getToken: () => "t" });
  const actions = createActions({ store, api });

  actions.selectPreset("balanced");
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(store.getState().optPreset, "balanced");
  assert.equal(store.getState().optPreview, "@cCSClientMaxNumSocketsPerHost 12\n");
});

test("settings route, toggleMonitorPause polling, and persistent error notices", () => {
  const timeouts = [];
  const intervals = new Map();
  let nextIntervalId = 1;
  const store = createStore();
  const api = createApiClient({ fetchFn: async () => mockResp({}), getToken: () => "t" });
  const actions = createActions({
    store,
    api,
    setTimeoutFn: (fn, ms) => {
      timeouts.push(ms);
      return timeouts.length;
    },
    setIntervalFn: (fn, ms) => {
      const id = nextIntervalId++;
      intervals.set(id, ms);
      return id;
    },
    clearIntervalFn: (id) => intervals.delete(id),
  });

  // Settings route is supported
  actions.setRoute("settings");
  assert.equal(store.getState().route, "settings");

  // Error notices do not auto-dismiss (ttlMs === 0)
  actions.notify("err msg", "error");
  assert.equal(timeouts.length, 0);
  actions.notify("ok msg", "ok");
  assert.deepEqual(timeouts, [3800]);

  // toggleMonitorPause pauses & resumes steam-mon polling
  actions.setRoute("steam-mon");
  assert.equal(intervals.size, 1);
  assert.equal(actions.toggleMonitorPause(), true);
  assert.equal(store.getState().monitorPaused, true);
  assert.equal(intervals.size, 0);
  assert.equal(actions.toggleMonitorPause(), false);
  assert.equal(store.getState().monitorPaused, false);
  assert.equal(intervals.size, 1);

  actions.destroy();
  assert.equal(intervals.size, 0);
});
