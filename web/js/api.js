/* Unified REST API client, task poller, toast feedback, and formatting helpers */

const TOKEN = window.__STEAM_TURBO_TOKEN__ || "";

export function esc(val) {
  return String(val == null ? "" : val)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function fmtBytes(bytes) {
  if (bytes == null || Number.isNaN(Number(bytes))) return "—";
  const n = Number(bytes);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function toast(message, isError = false) {
  const stack = document.getElementById("toastStack");
  if (!stack) return;
  const el = document.createElement("div");
  el.className = isError ? "toast error" : "toast";
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 3800);
}

export async function apiGet(url) {
  const resp = await fetch(url, { cache: "no-store" });
  const data = await resp.json();
  if (!resp.ok) throw new Error(data.error || "请求失败，请重试");
  return data;
}

export async function apiPost(url, body = {}) {
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Session-Token": TOKEN,
    },
    body: JSON.stringify(body),
  });
  const data = await resp.json();
  if (!resp.ok) {
    const err = new Error(data.error || "操作失败，请检查输入或权限");
    err.data = data;
    throw err;
  }
  return data;
}

export async function runTask(url, body = {}) {
  const strip = document.getElementById("taskStrip");
  const msgEl = document.getElementById("taskMsg");
  const pctEl = document.getElementById("taskPct");
  const fillEl = document.getElementById("taskFill");

  strip.classList.remove("hidden");
  msgEl.textContent = "正在启动任务…";
  pctEl.textContent = "";
  fillEl.style.width = "8%";

  const { task_id } = await apiPost(url, body);

  while (true) {
    await new Promise((r) => setTimeout(r, 380));
    const task = await apiGet(`/api/task/${task_id}`);
    msgEl.textContent = task.message || "处理中…";
    if (task.progress_total > 0) {
      const pct = Math.min(100, Math.round((task.progress_done / task.progress_total) * 100));
      pctEl.textContent = `${task.progress_done}/${task.progress_total} (${pct}%)`;
      fillEl.style.width = `${pct}%`;
    }
    if (task.status === "done") {
      fillEl.style.width = "100%";
      setTimeout(() => strip.classList.add("hidden"), 550);
      return task.result;
    }
    if (task.status === "error") {
      strip.classList.add("hidden");
      throw new Error(task.error || "任务执行失败");
    }
  }
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (_) {
    return false;
  }
}
