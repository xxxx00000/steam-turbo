/* Zero-DOM HTTP API client with session token injection and task polling */

export function createApiClient({
  fetchFn = (...args) => globalThis.fetch(...args),
  getToken = () => "",
  sleepFn = (ms) => new Promise((r) => setTimeout(r, ms)),
  pollIntervalMs = 380,
} = {}) {
  async function get(url) {
    const resp = await fetchFn(url, { cache: "no-store" });
    const data = await resp.json();
    if (!resp.ok) {
      const err = new Error(data?.error || "请求失败，请重试");
      err.data = data;
      throw err;
    }
    return data;
  }

  async function post(url, body = {}) {
    const resp = await fetchFn(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Session-Token": getToken(),
      },
      body: JSON.stringify(body),
    });
    const data = await resp.json();
    if (!resp.ok) {
      const err = new Error(data?.error || "操作失败，请检查输入或权限");
      err.data = data;
      throw err;
    }
    return data;
  }

  async function runTask(url, body = {}, onProgress = null) {
    const { task_id } = await post(url, body);
    while (true) {
      await sleepFn(pollIntervalMs);
      const task = await get(`/api/task/${task_id}`);
      if (onProgress) onProgress(task);
      if (task.status === "done") return task.result;
      if (task.status === "error") {
        const err = new Error(task.error || "任务执行失败");
        err.task = task;
        throw err;
      }
    }
  }

  return { get, post, runTask };
}
