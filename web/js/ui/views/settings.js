/* Pure view: Settings (UI Style Switcher, Appearance Mode & Steam Directory) */

import { UI_STYLES } from "../../core/state_store.js";
import { esc } from "../fmt.js";
import { icon } from "../icons.js";

const STYLE_DESCS = {
  apple: "Apple HIG / macOS 桌面规范：克制双层 Liquid Glass（侧栏/顶栏）、实心高对比卡片与分段控制器。",
  material3: "MD3 Q4 2026 动态 tonal 层级：5 级翡翠青容器面（卡片零阴影）、展开式导航栏与全胶囊按钮。",
  nothing: "Nothing 工业极客风：OLED 纯黑 / 纸白单色、点阵画布、Space Mono 标签、克制信号红与内联状态栏。",
  spatial: "visionOS 空间玻璃风：环境光场背景、悬浮主玻璃窗、独立胶囊侧栏与底部深浅切换舱。",
};

export function mountSettingsView(root, { store, actions }) {
  root.innerHTML = `
    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">界面风格（4 套完整 UI）</h2>
          <p class="surface-desc">切换字体栈、圆角曲率、材质层次、控件形态与壳层布局；自动保存至本机浏览器</p>
        </div>
      </div>
      <div class="style-grid" id="stStyleGrid"></div>
    </section>

    <div class="split-2">
      <section class="surface">
        <div class="surface-head">
          <div>
            <h2 class="surface-title">外观明暗模式</h2>
            <p class="surface-desc">可随时在右上角（或 Spatial 底部切换舱）快速切换深浅主题</p>
          </div>
          <span class="pill" id="stResolvedPill">当前：—</span>
        </div>
        <div class="row-actions" role="group" aria-label="外观明暗模式">
          <button type="button" class="btn has-ico-start" data-settings-theme="light" aria-pressed="false">${icon("sun")}<span>浅色主题</span></button>
          <button type="button" class="btn has-ico-start" data-settings-theme="dark" aria-pressed="false">${icon("moon")}<span>深色主题</span></button>
          <button type="button" class="btn has-ico-start" data-settings-theme="system" aria-pressed="false">${icon("monitor")}<span>跟随系统</span></button>
        </div>
      </section>

      <section class="surface">
        <div class="surface-head">
          <div>
            <h2 class="surface-title">Steam 目录与快捷入口</h2>
            <p class="surface-desc" id="stSteamPath">正在检测 Steam…</p>
          </div>
        </div>
        <form id="stSteamForm" class="form-grid form-grid-action" style="margin-bottom:12px">
          <div class="field">
            <label class="field-label" for="stSteamInput">Steam 安装目录</label>
            <input id="stSteamInput" name="steam_dir" type="text" class="input" autocomplete="off" spellcheck="false" placeholder="C:\\Program Files (x86)\\Steam…" />
          </div>
          <button type="submit" class="btn btn-primary">保存目录</button>
        </form>
        <div class="row-actions">
          <button type="button" class="btn btn-sm has-ico-start" id="stOpenBakBtn">${icon("folder")}<span>打开备份目录</span></button>
          <button type="button" class="btn btn-sm has-ico-start" id="stOpenSteamBtn">${icon("folder")}<span>打开 Steam 目录</span></button>
        </div>
      </section>
    </div>
  `;

  const el = (id) => root.querySelector(`#${id}`);

  function render(state) {
    const grid = el("stStyleGrid");
    grid.innerHTML = UI_STYLES.map((s) => {
      const active = state.uiStyle === s.id;
      return `
        <button type="button" class="style-card ${active ? "active" : ""}" data-settings-style="${esc(s.id)}" aria-pressed="${active ? "true" : "false"}">
          <div class="style-card-head">
            <strong>${esc(s.fullName)}</strong>
            ${active ? `<span class="pill pill-accent has-ico-inline">${icon("check", "ico-sm", 2)}<span>当前启用</span></span>` : `<span class="pill">${esc(s.label)}</span>`}
          </div>
          <span class="style-card-desc">${esc(STYLE_DESCS[s.id] || "")}</span>
        </button>
      `;
    }).join("");
    grid.querySelectorAll("[data-settings-style]").forEach((btn) => {
      btn.addEventListener("click", () => actions.setUiStyle(btn.dataset.settingsStyle));
    });

    root.querySelectorAll("[data-settings-theme]").forEach((btn) => {
      const on = btn.dataset.settingsTheme === state.themePref;
      btn.classList.toggle("btn-primary", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    });
    el("stResolvedPill").textContent = `当前生效：${state.resolvedTheme === "dark" ? "深色" : "浅色"}`;

    const bs = state.bootstrap;
    if (bs) {
      el("stSteamPath").textContent = bs.ok ? `当前路径：${bs.steam_root}` : "未检测到 Steam 安装目录，请手动填写";
      if (document.activeElement !== el("stSteamInput")) {
        el("stSteamInput").value = bs.steam_root || "";
      }
    }
  }

  root.querySelectorAll("[data-settings-theme]").forEach((btn) => {
    btn.addEventListener("click", () => actions.setThemePref(btn.dataset.settingsTheme));
  });
  el("stSteamForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const val = el("stSteamInput").value.trim();
    if (!val) return;
    await actions.setSteamRoot(val).catch(() => {});
  });
  el("stOpenBakBtn").addEventListener("click", () => actions.runSteamTool("open_backups_dir").catch(() => {}));
  el("stOpenSteamBtn").addEventListener("click", () => actions.runSteamTool("open_steam_dir").catch(() => {}));

  store.subscribe(render);
  render(store.getState());
}
