/* View: Steam 10-Point Diagnostics & Dual-Stack Memory Benchmark */

import { esc, runTask, toast } from "../api.js";
import { icon } from "../icons.js";
import { getState, patch, setRoute, subscribe } from "../store.js";

export function mountSteamScanView(root) {
  root.innerHTML = `
    <div class="split-main-side">
      <section class="surface">
        <div class="surface-head">
          <div>
            <h2 class="surface-title" id="ssHeadline">运行 10 项体检定位 Steam 下载瓶颈</h2>
            <p class="surface-desc" id="ssSubline">检查下载地区调度、隐藏限速、IPv6/NAT66、并发与 HTTP/2、物理协商速率、TCP 协议栈、代理/TUN、缓存错误、磁盘杀毒与 Hosts。</p>
          </div>
          <div class="score-wrap">
            <span class="score-num tabular" id="ssScore">—</span>
            <span class="score-den">/ 100</span>
          </div>
        </div>
        <div class="meter-track" style="margin-bottom:14px"><div class="meter-fill" id="ssMeter"></div></div>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
          <div class="secondary" id="ssCounts" style="font-size:12px">等待体检结果</div>
          <div class="row-actions">
            <button type="button" class="btn btn-primary has-ico-start" id="ssRunBtn">${icon("bolt")}<span>开始全面体检</span></button>
            <button type="button" class="btn" id="ssApplyRecBtn">按建议预填优化</button>
          </div>
        </div>
      </section>

      <section class="surface">
        <div class="surface-head">
          <div>
            <h2 class="surface-title">IPv4 vs IPv6 并发测速对比</h2>
            <p class="surface-desc">纯内存拉取双栈高速镜像（不写盘）</p>
          </div>
          <button type="button" class="btn btn-sm" id="ssBenchBtn">运行对比测速</button>
        </div>
        <div class="bench-stack">
          <div>
            <div class="bench-meta"><span>IPv4 并发吞吐</span><strong class="tabular" id="ssV4Val">—</strong></div>
            <div class="meter-track"><div class="meter-fill" id="ssV4Bar"></div></div>
          </div>
          <div>
            <div class="bench-meta"><span>IPv6 并发吞吐</span><strong class="tabular" id="ssV6Val">—</strong></div>
            <div class="meter-track"><div class="meter-fill secondary" id="ssV6Bar"></div></div>
          </div>
        </div>
        <p class="surface-desc" id="ssBenchVerdict">点击「运行对比测速」执行 4 秒 6 线程对比测试。</p>
      </section>
    </div>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">诊断明细</h2>
          <p class="surface-desc">覆盖 Steam 配置、网络协议栈与本地硬件的 10 项只读检查</p>
        </div>
      </div>
      <div id="ssFindings" class="callout-list"><div class="empty-box">尚未运行体检。</div></div>
    </section>
  `;

  const el = (id) => root.querySelector(`#${id}`);

  function renderScan(res) {
    if (!res) return;
    const score = res.score ?? 0;
    const num = el("ssScore");
    num.textContent = String(score);
    num.className = `score-num tabular ${score >= 85 ? "ok" : score >= 60 ? "warn" : "bad"}`;
    el("ssMeter").style.width = `${score}%`;

    const findings = res.findings || [];
    const nErr = findings.filter((f) => f.level === "error").length;
    const nWarn = findings.filter((f) => f.level === "warn").length;
    const nOk = findings.filter((f) => f.level === "ok").length;
    el("ssCounts").textContent = `阻塞 ${nErr} · 警告 ${nWarn} · 正常 ${nOk}`;
    el("ssHeadline").textContent = nErr > 0 ? `发现 ${nErr} 项关键下载瓶颈` : nWarn > 0 ? `发现 ${nWarn} 项可优化项` : "Steam 下载环境状态健康";

    el("ssFindings").innerHTML = findings.map((f) => {
      const pill = f.level === "ok" ? "pill-ok" : f.level === "warn" ? "pill-warn" : "pill-bad";
      const label = f.level === "ok" ? "正常" : f.level === "warn" ? "警告" : "阻塞";
      return `
        <div class="callout ${esc(f.level)}">
          <div class="callout-head">
            <span class="callout-title">${esc(f.title)}</span>
            <span class="pill ${pill}">${label}</span>
          </div>
          <div class="callout-body">${esc(f.summary)}</div>
          <div class="callout-detail">${esc(f.detail)}</div>
        </div>
      `;
    }).join("");
  }

  function renderBench(res) {
    if (!res) return;
    const v4 = res.ipv4?.mbps ?? 0;
    const v6 = res.ipv6?.mbps ?? 0;
    const max = Math.max(v4, v6, 100);
    el("ssV4Val").textContent = `${v4} Mbps (${res.ipv4?.mb_s ?? 0} MB/s)`;
    el("ssV6Val").textContent = `${v6} Mbps (${res.ipv6?.mb_s ?? 0} MB/s)`;
    el("ssV4Bar").style.width = `${Math.min(100, (v4 / max) * 100)}%`;
    el("ssV6Bar").style.width = `${Math.min(100, (v6 / max) * 100)}%`;
    el("ssBenchVerdict").textContent = res.verdict || "";
  }

  el("ssRunBtn").addEventListener("click", async () => {
    const btn = el("ssRunBtn");
    btn.disabled = true;
    try {
      const res = await runTask("/api/scan", { include_cdn_probe: true });
      patch({ lastScan: res, lastCdnProbe: res.cdn_probe || [] }, "scan");
      toast(`体检完成，综合健康分 ${res.score}`);
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  el("ssBenchBtn").addEventListener("click", async () => {
    const btn = el("ssBenchBtn");
    btn.disabled = true;
    try {
      const res = await runTask("/api/benchmark", { streams: 6, duration_sec: 4 });
      patch({ lastBenchmark: res }, "bench");
      toast("IPv4 / IPv6 并发测速完成");
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  el("ssApplyRecBtn").addEventListener("click", () => {
    const scan = getState().lastScan;
    const bs = getState().bootstrap;
    if (!scan || !bs) {
      setRoute("steam-opt");
      return;
    }
    const rec = scan.recommend || {};
    const preset = bs.presets?.[rec.preset] || bs.presets?.high_speed || {};
    patch({
      optPreset: rec.preset || "high_speed",
      optDraft: { ...getState().optDraft, ...preset, ...rec, use_dev_cfg: true },
    }, "opt-draft");
    setRoute("steam-opt");
    toast("已按体检建议预填优化参数");
  });

  subscribe((state, topic) => {
    if (topic === "scan" || topic === "*") renderScan(state.lastScan);
    if (topic === "bench" || topic === "*") renderBench(state.lastBenchmark);
  });
}
