/* Pure view: Steam Optimization Presets, Convars Preview, Apply & Lossless Restore */

import { esc } from "../fmt.js";
import { icon } from "../icons.js";

export function mountSteamOptView(root, { store, actions }) {
  let pendingRestoreId = "";
  let confirmDefault = false;

  root.innerHTML = `
    <section class="surface">
      <div class="surface-head">
        <div><h2 class="surface-title">选择 Steam 优化预设</h2><p class="surface-desc">适配百兆、千兆与多千兆宽带环境，点击后可在下方微调细节参数</p></div>
      </div>
      <div class="preset-grid" id="soPresets"></div>
    </section>

    <div class="split-main-side">
      <section class="surface">
        <div class="surface-head">
          <div><h2 class="surface-title">地区与并发参数配置</h2><p class="surface-desc">写入 <code>config.vdf</code> 与 <code>steam_dev.cfg</code>（UTF-8 无 BOM）</p></div>
        </div>
        <div class="field" style="margin-bottom:10px">
          <label class="field-label" for="soRegion">Steam 下载地区（CellIDServerOverride）</label>
          <select id="soRegion" class="select"><option value="">加载地区列表…</option></select>
        </div>
        <div class="setting-list">
          <div class="setting-row">
            <div class="setting-copy"><div class="setting-title">清除隐藏下载限速 <code>DownloadThrottleKbps</code></div><div class="setting-desc">同时归零 config.vdf 与注册表中的限速项。</div></div>
            <label class="switch"><input type="checkbox" id="soClearThrottle" /><span class="switch-track"></span></label>
          </div>
          <div class="setting-row">
            <div class="setting-copy"><div class="setting-title">启用 <code>steam_dev.cfg</code> 并发与双栈调优</div><div class="setting-desc">关闭后应用时会移除 <code>steam_dev.cfg</code>。</div></div>
            <label class="switch"><input type="checkbox" id="soUseDevCfg" /><span class="switch-track"></span></label>
          </div>
        </div>
        <div id="soConvars" class="setting-list"></div>
      </section>

      <div class="col-stack">
        <section class="surface">
          <div class="surface-head">
            <div><h2 class="surface-title"><code>steam_dev.cfg</code> 写入预览</h2><p class="surface-desc">写入前自动备份并优雅退出 Steam，避免内存覆写</p></div>
          </div>
          <pre class="code-view" id="soPreview" tabindex="0" role="region" aria-label="steam_dev.cfg 写入预览" style="margin-bottom:12px"></pre>
          <div class="setting-row" style="border-bottom:none;padding:4px 0 12px 0">
            <span class="setting-title">应用后自动重启 Steam</span>
            <label class="switch"><input type="checkbox" id="soAutoRestart" checked /><span class="switch-track"></span></label>
          </div>
          <div id="soConfirmDefault" class="confirm-bar hidden" role="alert">
            <span>确认还原为原厂默认并移除 <code>steam_dev.cfg</code>？</span>
            <div class="row-actions"><button type="button" class="btn btn-danger btn-xs" id="soDefYes">确认还原</button><button type="button" class="btn btn-xs" id="soDefNo">取消</button></div>
          </div>
          <button type="button" class="btn btn-primary btn-full has-ico-start" id="soApplyBtn">${icon("save")}<span>备份、写入并应用优化</span></button>
        </section>

        <section class="surface">
          <div class="surface-head">
            <div><h2 class="surface-title">历史备份与无损回滚</h2><p class="surface-desc">随时恢复任意快照（恢复前自动保护备份）</p></div>
            <button type="button" class="btn btn-xs has-ico-start" id="soOpenBakBtn">${icon("folder")}<span>打开目录</span></button>
          </div>
          <div id="soConfirmRestore" class="confirm-bar hidden" role="alert">
            <span id="soRestoreText">确认回滚到此快照？</span>
            <div class="row-actions"><button type="button" class="btn btn-danger btn-xs" id="soResYes">确认回滚</button><button type="button" class="btn btn-xs" id="soResNo">取消</button></div>
          </div>
          <div id="soBackups" class="item-list"><div class="empty-box">暂无历史备份。</div></div>
        </section>
      </div>
    </div>
  `;

  const el = (id) => root.querySelector(`#${id}`);

  function render(state, topic = "*") {
    el("soApplyBtn").disabled = Boolean(state.busy?.steamApply);
    el("soPreview").textContent = state.optPreview || "// 未启用 steam_dev.cfg（或未选中任何变量）";
    if (topic === "opt-preview") return;

    const bs = state.bootstrap;
    if (!bs) return;

    const presets = Object.values(bs.presets || {});
    el("soPresets").innerHTML = presets.map((p) => `
      <button type="button" class="preset-card ${state.optPreset === p.id ? "active" : ""}" data-preset="${esc(p.id)}">
        <strong>${esc(p.name)}</strong>
        <span>${esc(p.desc)}</span>
      </button>
    `).join("");
    el("soPresets").querySelectorAll("[data-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        confirmDefault = false;
        el("soConfirmDefault").classList.add("hidden");
        actions.selectPreset(btn.dataset.preset);
      });
    });

    el("soRegion").innerHTML = (bs.regions || []).map((r) => `<option value="${r.cell_id}">${esc(r.name)}</option>`).join("");
    el("soRegion").value = String(state.optDraft.cell_id ?? 0);
    el("soClearThrottle").checked = Boolean(state.optDraft.clear_throttle);
    el("soUseDevCfg").checked = Boolean(state.optDraft.use_dev_cfg);

    const enabled = Boolean(state.optDraft.use_dev_cfg);
    el("soConvars").innerHTML = (bs.convars_meta || []).map((m) => {
      if (m.type === "bool" || m.type === "inv_bool") {
        return `
          <div class="setting-row">
            <div class="setting-copy"><div class="setting-title">${esc(m.label)}</div><div class="setting-desc"><code>${esc(m.convar)}</code> · ${esc(m.desc)}</div></div>
            <label class="switch"><input type="checkbox" data-cv="${esc(m.key)}" ${state.optDraft[m.key] ? "checked" : ""} ${enabled ? "" : "disabled"} /><span class="switch-track"></span></label>
          </div>
        `;
      }
      return `
        <div class="setting-row">
          <div class="setting-copy"><div class="setting-title">${esc(m.label)}</div><div class="setting-desc"><code>${esc(m.convar)}</code> · ${esc(m.desc)}</div></div>
          <input type="number" class="input input-xs tabular setting-num" data-cv-num="${esc(m.key)}" min="${m.min}" max="${m.max}" step="${m.step || 1}" value="${state.optDraft[m.key] ?? 0}" ${enabled ? "" : "disabled"} aria-label="${esc(m.label)}" />
        </div>
      `;
    }).join("");
    el("soConvars").querySelectorAll("[data-cv]").forEach((inp) => inp.addEventListener("change", () => actions.updateOptDraft({ [inp.dataset.cv]: inp.checked })));
    el("soConvars").querySelectorAll("[data-cv-num]").forEach((inp) => inp.addEventListener("input", () => actions.updateOptDraft({ [inp.dataset.cvNum]: Number(inp.value) || 0 })));

    const baks = bs.backups || [];
    el("soBackups").innerHTML = baks.length ? baks.slice(0, 8).map((b) => `
      <div class="item-row">
        <div style="min-width:0"><div><strong>${esc(b.label)}</strong></div><div class="muted tabular" style="font-size:11px">${esc(b.created_at)}</div></div>
        <button type="button" class="btn btn-xs" data-restore="${esc(b.id)}">恢复</button>
      </div>
    `).join("") : `<div class="empty-box">暂无历史备份。</div>`;
    el("soBackups").querySelectorAll("[data-restore]").forEach((btn) => {
      btn.addEventListener("click", () => {
        pendingRestoreId = btn.dataset.restore;
        el("soRestoreText").textContent = `确认回滚至快照 ${pendingRestoreId}？`;
        el("soConfirmRestore").classList.remove("hidden");
      });
    });
  }

  el("soRegion").addEventListener("change", () => actions.updateOptDraft({ cell_id: Number(el("soRegion").value) || 0 }));
  el("soClearThrottle").addEventListener("change", () => actions.updateOptDraft({ clear_throttle: el("soClearThrottle").checked }));
  el("soUseDevCfg").addEventListener("change", () => {
    store.patch({ optDraft: { ...store.getState().optDraft, use_dev_cfg: el("soUseDevCfg").checked } }, "opt-draft");
    actions.refreshOptPreview();
  });

  el("soApplyBtn").addEventListener("click", () => {
    if (store.getState().optPreset === "auto_clean" && !confirmDefault) {
      confirmDefault = true;
      el("soConfirmDefault").classList.remove("hidden");
      return;
    }
    confirmDefault = false;
    el("soConfirmDefault").classList.add("hidden");
    actions.applySteamOpt(el("soAutoRestart").checked).catch(() => {});
  });
  el("soDefYes").addEventListener("click", () => {
    confirmDefault = false;
    el("soConfirmDefault").classList.add("hidden");
    actions.applySteamOpt(el("soAutoRestart").checked).catch(() => {});
  });
  el("soDefNo").addEventListener("click", () => { confirmDefault = false; el("soConfirmDefault").classList.add("hidden"); });
  el("soResNo").addEventListener("click", () => { pendingRestoreId = ""; el("soConfirmRestore").classList.add("hidden"); });
  el("soResYes").addEventListener("click", () => {
    const id = pendingRestoreId;
    pendingRestoreId = "";
    el("soConfirmRestore").classList.add("hidden");
    if (id) actions.restoreBackup(id, el("soAutoRestart").checked).catch(() => {});
  });
  el("soOpenBakBtn").addEventListener("click", () => actions.runSteamTool("open_backups_dir").catch(() => {}));

  store.subscribe((state, topic) => render(state, topic));
  render(store.getState(), "*");
}
