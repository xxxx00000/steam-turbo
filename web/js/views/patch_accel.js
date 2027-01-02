/* View: Multi-thread Patch Accelerator (Built-in Range Engine + Universal Downloader Adapters) */

import { apiGet, apiPost, esc, fmtBytes, runTask, toast } from "../api.js";
import { icon } from "../icons.js";
import { getState, patch, subscribe } from "../store.js";

export function mountPatchAccelView(root) {
  root.innerHTML = `
    <div class="scope-strip">
      <strong>适用范围说明：</strong>静态直链类更新（网易《永劫无间》、米哈游 HoYoPlay、库洛《鸣潮》及任意手动直链）可直接绕开启动器单连接限速；Steam / Epic / WeGame / 战网等专有分块加密平台请使用「全游戏诊断 &amp; CDN」或「Steam 专项」。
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
          <div class="field">
            <label class="field-label" for="paGame">选择游戏规则</label>
            <select id="paGame" name="game_id" class="select"></select>
          </div>
          <div class="field" id="paRegionWrap">
            <label class="field-label" for="paRegion">服务器区服</label>
            <select id="paRegion" name="region" class="select">
              <option value="cn">国服 (CN)</option>
              <option value="global">国际服 (Global)</option>
            </select>
          </div>
        </div>

        <div class="field" style="margin-bottom:12px">
          <label class="field-label" for="paDir">保存 / 游戏安装目录（可选，留空自动探测或保存到「下载」）</label>
          <input id="paDir" name="install_dir" type="text" class="input" autocomplete="off" spellcheck="false" placeholder="E:\\Naraka 或 D:\\Games\\Genshin…" />
        </div>

        <div id="paManualWrap" class="hidden" style="margin-bottom:12px">
          <div class="field" style="margin-bottom:10px">
            <label class="field-label" for="paManualUrl">HTTP / HTTPS 补丁直链</label>
            <input id="paManualUrl" name="manual_url" type="url" class="input" autocomplete="off" spellcheck="false" placeholder="https://example.com/patch.zip…" />
          </div>
          <div class="form-grid" style="margin-bottom:0">
            <div class="field">
              <label class="field-label" for="paManualMd5">可选 MD5 校验值</label>
              <input id="paManualMd5" name="manual_md5" type="text" class="input" autocomplete="off" spellcheck="false" placeholder="32 位十六进制…" />
            </div>
            <div class="field">
              <label class="field-label" for="paManualSha">可选 SHA256 校验值</label>
              <input id="paManualSha" name="manual_sha256" type="text" class="input" autocomplete="off" spellcheck="false" placeholder="64 位十六进制…" />
            </div>
          </div>
        </div>

        <p class="surface-desc" id="paGameNote" style="margin-bottom:12px"></p>
        <button type="button" class="btn btn-primary" id="paResolveBtn">获取最新直链列表</button>
      </section>

      <section class="surface">
        <div class="surface-head">
          <div>
            <h2 class="surface-title">2. 下载器与并发配置</h2>
            <p class="surface-desc">内置零依赖分块引擎或自动唤起本机已安装的外部下载器</p>
          </div>
          <button type="button" class="btn btn-xs has-ico-start" id="paRefreshDlBtn">${icon("refresh")}<span>重新扫描</span></button>
        </div>

        <div class="field" style="margin-bottom:8px">
          <label class="field-label" for="paDownloader">选择下载器</label>
          <select id="paDownloader" name="downloader_id" class="select"></select>
        </div>
        <p class="surface-desc" id="paDownloaderNote" style="margin-bottom:12px"></p>

        <div class="form-grid">
          <div class="field">
            <label class="field-label" for="paThreads">并发线程数 (1–32)</label>
            <input id="paThreads" name="threads" type="number" inputmode="numeric" class="input tabular" min="1" max="32" value="16" />
          </div>
          <div class="field">
            <label class="field-label" for="paPinnedIp">直连指定 CDN IP（内置引擎可选）</label>
            <input id="paPinnedIp" name="pinned_ip" type="text" class="input tabular" autocomplete="off" spellcheck="false" placeholder="112.95.12.97…" />
          </div>
        </div>

        <details class="disclosure">
          <summary>自定义外部下载器命令行模板</summary>
          <div class="disclosure-body">
            <div class="field" style="margin-bottom:8px">
              <label class="field-label" for="paCustomName">显示名称</label>
              <input id="paCustomName" name="custom_name" type="text" class="input" autocomplete="off" placeholder="MyAria2…" />
            </div>
            <div class="field" style="margin-bottom:8px">
              <label class="field-label" for="paCustomExe">可执行文件路径</label>
              <input id="paCustomExe" name="custom_exe" type="text" class="input" autocomplete="off" spellcheck="false" placeholder="C:\\Tools\\aria2c.exe…" />
            </div>
            <div class="field" style="margin-bottom:10px">
              <label class="field-label" for="paCustomTpl">参数模板（占位符：{url} {dir} {filename} {threads}）</label>
              <input id="paCustomTpl" name="custom_tpl" type="text" class="input" autocomplete="off" spellcheck="false" placeholder='-x {threads} -d "{dir}" -o "{filename}" "{url}"' />
            </div>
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
      <div class="table-wrap">
        <table class="data-table">
          <colgroup>
            <col style="width:28%" /><col style="width:10%" /><col style="width:11%" />
            <col style="width:26%" /><col style="width:25%" />
          </colgroup>
          <thead>
            <tr><th>资源名称</th><th>类型</th><th>大小</th><th>官方校验值 (MD5)</th><th>操作</th></tr>
          </thead>
          <tbody id="paPackagesBody">
            <tr><td colspan="5" class="empty-cell">暂无解析结果。</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">内置多线程下载队列</h2>
          <p class="surface-desc">独立句柄分块落盘、滑动窗口实时测速，校验通过后原子重命名</p>
        </div>
        <button type="button" class="btn btn-xs" id="paRefreshQueueBtn">刷新队列</button>
      </div>
      <div id="paQueue" class="item-list"><div class="empty-box">当前没有内置下载任务。</div></div>
    </section>
  `;

  const el = (id) => root.querySelector(`#${id}`);

  function syncGameUI() {
    const cat = getState().catalog;
    if (!cat) return;
    const gid = el("paGame").value || getState().selectedGameId;
    const meta = (cat.games || []).find((g) => g.id === gid);
    el("paManualWrap").classList.toggle("hidden", gid !== "manual");
    el("paRegionWrap").classList.toggle("hidden", !meta || (meta.regions || []).length <= 1);
    el("paGameNote").textContent = meta ? meta.notes : "";
  }

  function syncDownloaderNote() {
    const cat = getState().catalog;
    if (!cat) return;
    const meta = (cat.downloaders || []).find((d) => d.id === el("paDownloader").value);
    el("paDownloaderNote").textContent = meta ? `${meta.notes}${meta.exe_path ? `（${meta.exe_path}）` : ""}` : "";
  }

  function renderDownloaders(list) {
    const sel = el("paDownloader");
    const prev = sel.value;
    sel.innerHTML = list.map((d) => {
      const label = d.available ? (d.recommended ? "推荐 · 就绪" : "已检测到") : "未安装 / 未启动";
      return `<option value="${esc(d.id)}" ${d.available ? "" : "disabled"}>${esc(d.name)}（${label}）</option>`;
    }).join("");
    sel.value = prev && list.some((d) => d.id === prev && d.available) ? prev : "builtin";
    syncDownloaderNote();
  }

  function renderQueue(items) {
    if (!items || !items.length) {
      el("paQueue").innerHTML = `<div class="empty-box">当前没有内置下载任务。</div>`;
      return;
    }
    const labels = { probing: "探测分块…", downloading: "多线程下载中", verifying: "校验哈希…", done: "已完成", cancelled: "已取消", error: "失败" };
    el("paQueue").innerHTML = items.map((d) => {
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
            ${d.error ? `<span style="color:var(--bad)">${esc(d.error)}</span>` : ""}
          </div>
        </div>
      `;
    }).join("");

    el("paQueue").querySelectorAll("[data-cancel]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await apiPost("/api/builtin-download/cancel", { id: btn.dataset.cancel });
        refreshQueue();
      });
    });
    el("paQueue").querySelectorAll("[data-open]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const r = await apiPost("/api/downloaders/dispatch", { downloader_id: "open_dir", url: "http://localhost/", save_dir: btn.dataset.open });
        toast(r.message, !r.ok);
      });
    });
  }

  function renderPackages(res) {
    if (!res) return;
    const parts = [res.game_name];
    if (res.latest_version) parts.push(`最新：${res.latest_version}`);
    if (res.local_version) parts.push(`本地：${res.local_version}`);
    if (res.patch_dir) parts.push(`建议目录：${res.patch_dir}`);
    el("paMeta").textContent = parts.join(" · ");

    const pkgs = res.packages || [];
    if (!pkgs.length) {
      el("paPackagesBody").innerHTML = `<tr><td colspan="5" class="empty-cell">未找到可用补丁或整包直链。</td></tr>`;
      return;
    }
    el("paPackagesBody").innerHTML = pkgs.map((p, idx) => `
      <tr>
        <td><strong>${esc(p.name)}</strong>${p.recommended ? ' <span class="pill pill-ok">推荐</span>' : ""}<div class="muted">${esc(p.target_filename || "")}</div></td>
        <td><span class="pill">${esc(p.kind)}</span></td>
        <td class="tabular">${fmtBytes(p.size_bytes)}</td>
        <td><code>${esc(p.md5 || "无")}</code></td>
        <td>
          <div class="row-actions">
            <button type="button" class="btn btn-primary btn-xs" data-dl="${idx}">加速下载</button>
            <button type="button" class="btn btn-xs" data-copy="${idx}">复制直链</button>
          </div>
        </td>
      </tr>
    `).join("");

    el("paPackagesBody").querySelectorAll("[data-dl]").forEach((btn) => {
      btn.addEventListener("click", () => startDownload(pkgs[Number(btn.dataset.dl)]));
    });
    el("paPackagesBody").querySelectorAll("[data-copy]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const p = pkgs[Number(btn.dataset.copy)];
        const r = await apiPost("/api/downloaders/dispatch", { downloader_id: "copy", url: p.url });
        toast(r.message, !r.ok);
      });
    });
  }

  async function startDownload(pkg) {
    const did = el("paDownloader").value || "builtin";
    const threads = Math.max(1, Math.min(32, Number(el("paThreads").value) || 16));
    const saveDir = el("paDir").value.trim() || pkg.save_dir || "";
    const pinnedIp = el("paPinnedIp").value.trim();
    try {
      if (did === "builtin") {
        await apiPost("/api/builtin-download/start", {
          url: pkg.url, save_dir: saveDir, filename: pkg.target_filename,
          threads, md5: pkg.md5 || "", sha256: pkg.sha256 || "", pinned_ip: pinnedIp,
        });
        toast(`已加入内置多线程队列：${pkg.target_filename}`);
        refreshQueue();
      } else {
        const r = await apiPost("/api/downloaders/dispatch", { downloader_id: did, url: pkg.url, save_dir: saveDir, filename: pkg.target_filename, threads });
        toast(r.message, !r.ok);
      }
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function refreshQueue() {
    try {
      const r = await apiGet("/api/builtin-download/list");
      renderQueue(r.downloads || []);
    } catch (_) {}
  }

  el("paGame").addEventListener("change", () => {
    patch({ selectedGameId: el("paGame").value }, "game-select");
    syncGameUI();
  });
  el("paDownloader").addEventListener("change", syncDownloaderNote);
  el("paPinnedIp").addEventListener("input", () => patch({ pinnedIp: el("paPinnedIp").value }, "pinned-ip"));

  el("paResolveBtn").addEventListener("click", async () => {
    const btn = el("paResolveBtn");
    btn.disabled = true;
    try {
      const res = await runTask("/api/games/resolve", {
        game_id: el("paGame").value,
        region: el("paRegion").value,
        install_dir: el("paDir").value.trim(),
        manual_url: el("paManualUrl").value.trim(),
        manual_md5: el("paManualMd5").value.trim(),
        manual_sha256: el("paManualSha").value.trim(),
      });
      const updates = { lastResolvedGame: res };
      if (res.cdn_domains?.length && res.packages?.[0]) {
        updates.selectedCdnGroup = "custom";
        updates.cdnDomainsInput = res.cdn_domains.join(", ");
        updates.cdnTestUrlInput = res.packages[0].url || "";
      }
      patch(updates, "resolved-game");
      toast(`已获取 ${res.packages.length} 个直链资源`);
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  el("paRefreshDlBtn").addEventListener("click", async () => {
    try {
      const r = await apiGet("/api/downloaders");
      const cat = getState().catalog;
      if (cat) patch({ catalog: { ...cat, downloaders: r.downloaders } }, "downloaders");
      renderDownloaders(r.downloaders || []);
      toast("已重新扫描本机下载器");
    } catch (e) {
      toast(e.message, true);
    }
  });

  el("paSaveCustomBtn").addEventListener("click", async () => {
    try {
      const r = await apiPost("/api/downloaders/custom", {
        name: el("paCustomName").value.trim(),
        exe_path: el("paCustomExe").value.trim(),
        args_template: el("paCustomTpl").value.trim(),
      });
      const cat = getState().catalog;
      if (cat) patch({ catalog: { ...cat, custom_downloader: r.custom_downloader, downloaders: r.downloaders } }, "downloaders");
      renderDownloaders(r.downloaders || []);
      toast("已保存自定义下载器模板");
    } catch (e) {
      toast(e.message, true);
    }
  });

  el("paRefreshQueueBtn").addEventListener("click", refreshQueue);

  setInterval(() => {
    if (getState().route === "patch-dl") refreshQueue();
  }, 1000);

  subscribe((state, topic) => {
    if (topic === "catalog" || topic === "*") {
      const cat = state.catalog;
      if (!cat) return;
      el("paGame").innerHTML = (cat.games || []).map((g) => `<option value="${esc(g.id)}">${esc(g.name)}</option>`).join("");
      el("paGame").value = state.selectedGameId || "naraka_cn";
      syncGameUI();
      renderDownloaders(cat.downloaders || []);
      const cd = cat.custom_downloader || {};
      if (document.activeElement !== el("paCustomName")) el("paCustomName").value = cd.name || "";
      if (document.activeElement !== el("paCustomExe")) el("paCustomExe").value = cd.exe_path || "";
      if (document.activeElement !== el("paCustomTpl")) el("paCustomTpl").value = cd.args_template || '-x {threads} -d "{dir}" -o "{filename}" "{url}"';
      renderQueue(cat.builtin_downloads || []);
    }
    if (topic === "game-select") {
      el("paGame").value = state.selectedGameId;
      syncGameUI();
    }
    if (topic === "pinned-ip" && document.activeElement !== el("paPinnedIp")) {
      el("paPinnedIp").value = state.pinnedIp || "";
    }
    if (topic === "downloaders" && state.catalog) renderDownloaders(state.catalog.downloaders || []);
    if (topic === "resolved-game" || topic === "*") renderPackages(state.lastResolvedGame);
    if (topic === "route" && state.route === "patch-dl") refreshQueue();
  });
}
