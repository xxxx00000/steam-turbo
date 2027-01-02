/* Pure view: Multi-thread Patch Accelerator (Built-in Range Engine + Universal Downloader Adapters) */

import { esc, fmtBytes } from "../fmt.js";
import { icon } from "../icons.js";

export function mountPatchAccelView(root, { store, actions }) {
  root.innerHTML = `
    <div class="scope-strip">
      <strong>适用范围说明：</strong>静态直链类更新（网易《永劫无间》、米哈游 HoYoPlay、库洛《鸣潮》及手动直链）可直接绕开启动器单连接限速；Steam / Epic / WeGame / 战网等专有分块平台请使用「全游戏诊断 &amp; CDN」或「Steam 专项」。
    </div>
    <div class="split-2">
      <section class="surface">
        <div class="surface-head">
          <div>
            <h2 class="surface-title">1. 获取官方补丁 / 整包直链</h2>
            <p class="surface-desc">调用官方公开更新接口，提取直链、体积与校验值</p>
          </div>
        </div>
        <div class="form-grid">
          <div class="field"><label class="field-label" for="paGame">选择游戏规则</label><select id="paGame" class="select"><option value="">加载中…</option></select></div>
          <div class="field" id="paRegionWrap">
            <label class="field-label" for="paRegion">服务器区服</label>
            <select id="paRegion" class="select"><option value="cn">国服 (CN)</option><option value="global">国际服 (Global)</option></select>
          </div>
        </div>
        <div class="field" style="margin-bottom:12px">
          <label class="field-label" for="paDir">保存 / 游戏安装目录（可选）</label>
          <input id="paDir" type="text" class="input" autocomplete="off" spellcheck="false" placeholder="E:\\Naraka 或 D:\\Games\\Genshin…" />
        </div>
        <div id="paManualWrap" class="hidden" style="margin-bottom:12px">
          <div class="field" style="margin-bottom:10px">
            <label class="field-label" for="paManualUrl">HTTP / HTTPS 补丁直链</label>
            <input id="paManualUrl" type="url" class="input" autocomplete="off" spellcheck="false" placeholder="https://example.com/patch.zip…" />
          </div>
          <div class="form-grid" style="margin-bottom:0">
            <div class="field"><label class="field-label" for="paManualMd5">可选 MD5</label><input id="paManualMd5" type="text" class="input" autocomplete="off" spellcheck="false" placeholder="32 位十六进制…" /></div>
            <div class="field"><label class="field-label" for="paManualSha">可选 SHA256</label><input id="paManualSha" type="text" class="input" autocomplete="off" spellcheck="false" placeholder="64 位十六进制…" /></div>
          </div>
        </div>
        <p class="surface-desc" id="paGameNote" style="margin-bottom:12px"></p>
        <button type="button" class="btn btn-primary" id="paResolveBtn">获取最新直链列表</button>
      </section>

      <section class="surface">
        <div class="surface-head">
          <div>
            <h2 class="surface-title">2. 下载器与并发配置</h2>
            <p class="surface-desc">内置零依赖分块引擎或自动唤起本机外部下载器</p>
          </div>
          <button type="button" class="btn btn-xs has-ico-start" id="paRefreshDlBtn">${icon("refresh")}<span>重新扫描</span></button>
        </div>
        <div class="field" style="margin-bottom:8px"><label class="field-label" for="paDownloader">选择下载器</label><select id="paDownloader" class="select"><option value="">检测下载器…</option></select></div>
        <p class="surface-desc" id="paDownloaderNote" style="margin-bottom:12px"></p>
        <div class="form-grid">
          <div class="field"><label class="field-label" for="paThreads">并发线程数 (1–32)</label><input id="paThreads" type="number" inputmode="numeric" class="input tabular" min="1" max="32" value="16" /></div>
          <div class="field"><label class="field-label" for="paPinnedIp">直连指定 CDN IP（内置引擎可选）</label><input id="paPinnedIp" type="text" class="input tabular" autocomplete="off" spellcheck="false" placeholder="112.95.12.97…" /></div>
        </div>
        <details class="disclosure">
          <summary>自定义外部下载器命令行模板</summary>
          <div class="disclosure-body">
            <div class="field" style="margin-bottom:8px"><label class="field-label" for="paCustomName">显示名称</label><input id="paCustomName" type="text" class="input" autocomplete="off" placeholder="MyAria2…" /></div>
            <div class="field" style="margin-bottom:8px"><label class="field-label" for="paCustomExe">可执行文件路径</label><input id="paCustomExe" type="text" class="input" autocomplete="off" spellcheck="false" placeholder="C:\\Tools\\aria2c.exe…" /></div>
            <div class="field" style="margin-bottom:10px"><label class="field-label" for="paCustomTpl">参数模板（{url} {dir} {filename} {threads}）</label><input id="paCustomTpl" type="text" class="input" autocomplete="off" spellcheck="false" placeholder='-x {threads} -d "{dir}" -o "{filename}" "{url}"' /></div>
            <button type="button" class="btn btn-sm" id="paSaveCustomBtn">保存自定义配置</button>
          </div>
        </details>
      </section>
    </div>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">解析结果（直链与官方校验值）</h2>
          <p class="surface-desc" id="paMeta">选择游戏并点击「获取最新直链列表」后展示</p>
        </div>
      </div>
      <div class="table-wrap" tabindex="0" role="region" aria-label="解析直链结果">
        <table class="data-table">
          <colgroup><col style="width:28%" /><col style="width:10%" /><col style="width:11%" /><col style="width:26%" /><col style="width:25%" /></colgroup>
          <thead><tr><th>资源名称</th><th>类型</th><th>大小</th><th>官方校验值 (MD5)</th><th>操作</th></tr></thead>
          <tbody id="paPackagesBody"><tr><td colspan="5" class="empty-cell">暂无解析结果。</td></tr></tbody>
        </table>
      </div>
    </section>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">内置多线程下载队列</h2>
          <p class="surface-desc">独立句柄分块落盘、滑动窗口测速，校验通过后原子重命名</p>
        </div>
        <button type="button" class="btn btn-xs" id="paRefreshQueueBtn">刷新队列</button>
      </div>
      <div id="paQueue" class="item-list"><div class="empty-box">当前没有内置下载任务。</div></div>
    </section>
  `;

  const el = (id) => root.querySelector(`#${id}`);

  function render(state) {
    el("paResolveBtn").disabled = Boolean(state.busy?.resolveGame);
    if (document.activeElement !== el("paPinnedIp")) el("paPinnedIp").value = state.pinnedIp || "";

    const cat = state.catalog;
    if (cat) {
      const gSel = el("paGame");
      const gHtml = (cat.games || []).map((g) => `<option value="${esc(g.id)}">${esc(g.name)}</option>`).join("");
      if (gSel.innerHTML !== gHtml) gSel.innerHTML = gHtml;
      gSel.value = state.selectedGameId || "naraka_cn";
      const meta = (cat.games || []).find((g) => g.id === gSel.value);
      el("paManualWrap").classList.toggle("hidden", gSel.value !== "manual");
      el("paRegionWrap").classList.toggle("hidden", !meta || (meta.regions || []).length <= 1);
      el("paGameNote").textContent = meta ? meta.notes : "";

      const dSel = el("paDownloader");
      const prevD = dSel.value;
      const dList = cat.downloaders || [];
      dSel.innerHTML = dList.map((d) => `<option value="${esc(d.id)}" ${d.available ? "" : "disabled"}>${esc(d.name)}（${d.available ? (d.recommended ? "推荐 · 就绪" : "已检测到") : "未安装 / 未启动"}）</option>`).join("");
      dSel.value = prevD && dList.some((d) => d.id === prevD && d.available) ? prevD : "builtin";
      const dMeta = dList.find((d) => d.id === dSel.value);
      el("paDownloaderNote").textContent = dMeta ? `${dMeta.notes}${dMeta.exe_path ? `（${dMeta.exe_path}）` : ""}` : "";

      const cd = cat.custom_downloader || {};
      if (document.activeElement !== el("paCustomName")) el("paCustomName").value = cd.name || "";
      if (document.activeElement !== el("paCustomExe")) el("paCustomExe").value = cd.exe_path || "";
      if (document.activeElement !== el("paCustomTpl")) el("paCustomTpl").value = cd.args_template || '-x {threads} -d "{dir}" -o "{filename}" "{url}"';

      const items = cat.builtin_downloads || [];
      const labels = { probing: "探测分块…", downloading: "多线程下载中", verifying: "校验哈希…", done: "已完成", cancelled: "已取消", error: "失败" };
      el("paQueue").innerHTML = items.length ? items.map((d) => {
        const pill = d.status === "done" ? "pill-ok" : d.status === "error" ? "pill-bad" : d.status === "downloading" ? "pill-accent" : "";
        const canCancel = d.status === "probing" || d.status === "downloading";
        return `
          <div class="dl-card">
            <div class="dl-card-head">
              <span class="dl-name">${esc(d.filename)}</span>
              <div class="row-actions">
                <span class="pill ${pill}">${esc(labels[d.status] || d.status)}</span>
                ${canCancel ? `<button type="button" class="btn btn-xs" data-cancel="${esc(d.id)}">取消</button>` : ""}
                <button type="button" class="btn btn-xs" data-open="${esc(d.save_dir)}">打开目录</button>
              </div>
            </div>
            <div class="meter-track"><div class="meter-fill" style="width:${d.percent || 0}%"></div></div>
            <div class="dl-meta tabular">
              <span>${fmtBytes(d.downloaded_bytes)} / ${fmtBytes(d.total_bytes)} (${d.percent || 0}%)</span>
              <span>${d.speed_mbs || 0} MB/s (${d.speed_mbps || 0} Mbps)</span>
              <span>${d.supports_range ? `${d.threads} 线程分块` : "单流"}</span>
              ${d.pinned_ip ? `<span>直连 ${esc(d.pinned_ip)}</span>` : ""}
              ${d.verify_result ? `<span>${esc(d.verify_result)}</span>` : ""}
              ${d.error ? `<span style="color:var(--bad-fg)">${esc(d.error)}</span>` : ""}
            </div>
          </div>
        `;
      }).join("") : `<div class="empty-box">当前没有内置下载任务。</div>`;

      el("paQueue").querySelectorAll("[data-cancel]").forEach((btn) => btn.addEventListener("click", () => actions.cancelBuiltinDownload(btn.dataset.cancel)));
      el("paQueue").querySelectorAll("[data-open]").forEach((btn) => btn.addEventListener("click", () => actions.dispatchExternal({ downloader_id: "open_dir", url: "http://localhost/", save_dir: btn.dataset.open }).catch(() => {})));
    }

    const res = state.lastResolvedGame;
    if (res) {
      const parts = [res.game_name];
      if (res.latest_version) parts.push(`最新：${res.latest_version}`);
      if (res.local_version) parts.push(`本地：${res.local_version}`);
      if (res.patch_dir) parts.push(`建议目录：${res.patch_dir}`);
      el("paMeta").textContent = parts.join(" · ");
      const pkgs = res.packages || [];
      el("paPackagesBody").innerHTML = pkgs.length ? pkgs.map((p, idx) => `
        <tr>
          <td><strong>${esc(p.name)}</strong>${p.recommended ? ' <span class="pill pill-ok">推荐</span>' : ""}<div class="muted">${esc(p.target_filename || "")}</div></td>
          <td><span class="pill">${esc(p.kind)}</span></td>
          <td class="tabular">${fmtBytes(p.size_bytes)}</td>
          <td><code>${esc(p.md5 || "无")}</code></td>
          <td><div class="row-actions"><button type="button" class="btn btn-primary btn-xs" data-dl="${idx}">加速下载</button><button type="button" class="btn btn-xs" data-copy="${idx}">复制直链</button></div></td>
        </tr>
      `).join("") : `<tr><td colspan="5" class="empty-cell">未找到可用补丁或整包直链。</td></tr>`;

      el("paPackagesBody").querySelectorAll("[data-dl]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const pkg = pkgs[Number(btn.dataset.dl)];
          const did = el("paDownloader").value || "builtin";
          const threads = Math.max(1, Math.min(32, Number(el("paThreads").value) || 16));
          const saveDir = el("paDir").value.trim() || pkg.save_dir || "";
          if (did === "builtin") {
            actions.startBuiltinDownload({ url: pkg.url, save_dir: saveDir, filename: pkg.target_filename, threads, md5: pkg.md5 || "", sha256: pkg.sha256 || "", pinned_ip: el("paPinnedIp").value.trim() }).catch(() => {});
          } else {
            actions.dispatchExternal({ downloader_id: did, url: pkg.url, save_dir: saveDir, filename: pkg.target_filename, threads }).catch(() => {});
          }
        });
      });
      el("paPackagesBody").querySelectorAll("[data-copy]").forEach((btn) => {
        btn.addEventListener("click", () => actions.dispatchExternal({ downloader_id: "copy", url: pkgs[Number(btn.dataset.copy)].url }).catch(() => {}));
      });
    }
  }

  el("paGame").addEventListener("change", () => store.patch({ selectedGameId: el("paGame").value }, "game-select"));
  el("paDownloader").addEventListener("change", () => {
    const dMeta = (store.getState().catalog?.downloaders || []).find((d) => d.id === el("paDownloader").value);
    el("paDownloaderNote").textContent = dMeta ? `${dMeta.notes}${dMeta.exe_path ? `（${dMeta.exe_path}）` : ""}` : "";
  });
  el("paPinnedIp").addEventListener("input", () => store.patch({ pinnedIp: el("paPinnedIp").value }, "pinned-ip"));
  el("paResolveBtn").addEventListener("click", () => actions.resolveGame({
    game_id: el("paGame").value, region: el("paRegion").value, install_dir: el("paDir").value.trim(),
    manual_url: el("paManualUrl").value.trim(), manual_md5: el("paManualMd5").value.trim(), manual_sha256: el("paManualSha").value.trim(),
  }).catch(() => {}));
  el("paRefreshDlBtn").addEventListener("click", () => actions.refreshDownloaders());
  el("paSaveCustomBtn").addEventListener("click", () => actions.saveCustomDownloader({
    name: el("paCustomName").value.trim(), exe_path: el("paCustomExe").value.trim(), args_template: el("paCustomTpl").value.trim(),
  }).catch(() => {}));
  el("paRefreshQueueBtn").addEventListener("click", () => actions.refreshBuiltinDownloads());

  store.subscribe(render);
  render(store.getState());
}
