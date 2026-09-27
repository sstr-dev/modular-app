"use strict";

const element = (id) => document.getElementById(id);
const pageSize = 20;
let offset = 0;
let stopped = false;
let socket = null;
let reconnectDelay = 1000;
let pollTimer = null;
let reconnectTimer = null;
let requestSequence = 0;
let inFlight = null;
const pendingActions = new Set();
let workers = new Map();
let registryAvailable = false;

async function request(path, options = {}) {
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok) {
    const detail = body.detail;
    const message = typeof detail === "string" ? detail : detail?.message;
    throw new Error(message || `Request failed (${response.status}).`);
  }
  return body;
}

function textNode(tag, text, className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

function renderWorker(worker, historical = false) {
  const card = textNode("article", "", "rounded-lg border border-slate-800 bg-slate-950 p-4");
  card.append(textNode("h3", worker.name, "break-all font-medium text-white"));
  const state = historical ? `Last observed state: ${worker.state}` : `${worker.state} · ${worker.active_tasks} active / ${worker.concurrency} slots`;
  card.append(textNode("p", state, "mt-2 text-xs text-teal-300"));
  card.append(textNode("p", `Last seen: ${new Date(worker.last_seen).toLocaleString()}`, "mt-2 text-xs text-slate-500"));
  card.append(textNode("p", `Instance: ${worker.id}`, "mt-1 break-all font-mono text-xs text-slate-500"));
  card.append(textNode("p", `Tasks: ${worker.task_types.join(", ") || "No task handlers"}`, "mt-2 break-all text-xs text-slate-400"));
  card.append(textNode("p", `Queues: ${(worker.queues || []).join(", ")} · Context: ${worker.execution_context || "worker"}`, "mt-2 break-all text-xs text-slate-400"));
  card.append(textNode("p", `Modules: ${(worker.modules || []).join(", ")}`, "mt-2 break-all text-xs text-slate-400"));
  card.append(textNode("p", `Heartbeat: ${worker.heartbeat_seconds ?? "unknown"}s · Lease TTL: ${worker.lease_ttl_seconds ?? "unknown"}s`, "mt-2 text-xs text-slate-400"));
  for (const [key, value] of Object.entries(worker.metadata || {})) {
    card.append(textNode("p", `${key}: ${value}`, "mt-2 break-all text-xs text-slate-400"));
  }
  return card;
}

let historyLoading = false;
async function refreshWorkerHistory() {
  if (historyLoading) return;
  historyLoading = true;
  try {
    const page = await request("/api/v1/workers/history?limit=100");
    element("worker-history-feedback").textContent = page.enabled
      ? `${page.snapshots.length} saved instances (up to 100 most recent).`
      : "Worker metadata persistence is disabled.";
    element("worker-history-list").replaceChildren(...page.snapshots.map((worker) => renderWorker(worker, true)));
  } catch (error) {
    element("worker-history-feedback").textContent = error.message;
    element("worker-history-list").replaceChildren();
  } finally {
    historyLoading = false;
  }
}
element("worker-history")?.addEventListener("toggle", () => {
  if (element("worker-history").open) refreshWorkerHistory();
});
element("worker-history-refresh")?.addEventListener("click", refreshWorkerHistory);

async function refreshWorkers(signal) {
  try {
    const page = await request("/api/v1/workers", {signal});
    if (signal.aborted) return;
    workers = new Map(page.items.map((worker) => [worker.id, worker]));
    registryAvailable = true;
    if (!element("worker-list")) return;
    element("worker-feedback").textContent = page.items.length
      ? `${page.items.length} active workers · heartbeat presence`
      : "No active workers.";
    element("worker-list").replaceChildren(...page.items.map((worker) => renderWorker(worker)));
  } catch (error) {
    if (error.name === "AbortError") return;
    registryAvailable = false;
    workers = new Map();
    if (!element("worker-list")) return;
    element("worker-list").replaceChildren();
    element("worker-feedback").textContent = "Worker registry unavailable · presence unknown";
  }
}

function renderTask(task) {
  const row = document.createElement("tr");
  row.className = "border-b border-slate-800 align-top";
  row.dataset.taskId = task.id;
  const identity = textNode("td", "", "p-4");
  const link = textNode("a", task.id.slice(0, 8), "font-mono text-teal-300 hover:underline");
  link.href = `/api/v1/tasks/${encodeURIComponent(task.id)}`;
  link.title = task.id;
  identity.append(link, textNode("p", new Date(task.created_at).toLocaleString(), "mt-1 whitespace-nowrap text-xs text-slate-500"));
  identity.append(textNode("p", task.task_type, "mt-1 text-xs text-slate-500"));
  const status = textNode("td", task.status, "p-4 font-mono text-xs");
  if (task.progress != null) {
    const bar = document.createElement("progress");
    bar.max = 100; bar.value = task.progress;
    bar.setAttribute("aria-label", `Task progress: ${task.progress}%`);
    status.append(textNode("p", `${task.progress}%`), bar);
  }
  const workerCell = textNode("td", "", "max-w-xs break-words p-4");
  if (task.worker_id) {
    workerCell.append(textNode("p", task.worker_name, "text-sm text-slate-200"));
    workerCell.append(textNode("p", task.worker_id.slice(0, 8), "mt-1 font-mono text-xs text-slate-500"));
    const state = registryAvailable ? workers.get(task.worker_id)?.state || "Not in active list" : "Unknown";
    workerCell.append(textNode("p", state, "mt-1 text-xs text-slate-400"));
  } else {
    workerCell.textContent = task.status === "PENDING" ? "Unassigned" : "Not recorded";
  }
  const content = textNode("td", "", "max-w-md break-words p-4");
  content.append(textNode("p", (task.task_type === "app.tasks.add" && task.payload ? `${task.payload.a} + ${task.payload.b}` : task.task_type === "app.tasks.progress" && task.payload ? `Sum of squares: 1 to ${task.payload.steps}` : task.payload?.text ?? task.payload?.message) || "Input not retained", "text-slate-400"));
  content.append(textNode("p", task.result?.sum_squares ?? task.result?.sum ?? task.result?.message ?? task.error ?? "—", "mt-1 text-white"));
  const controls = textNode("td", "", "p-4 text-right");
  for (const [action, allowed] of [["cancel", task.can_cancel], ["retry", task.can_retry]]) {
    if (!allowed) continue;
    const button = textNode("button", action === "cancel" ? "Cancel" : "Retry", "ml-2 rounded-lg border border-slate-700 px-3 py-2 text-xs hover:border-teal-400 disabled:opacity-40");
    button.type = "button";
    button.disabled = pendingActions.has(task.id);
    button.setAttribute("aria-label", `${button.textContent} task ${task.id.slice(0, 8)}`);
    button.addEventListener("click", () => controlTask(task.id, action));
    controls.append(button);
  }
  if (!controls.childNodes.length) controls.textContent = "—";
  row.append(identity, status, workerCell, content, controls);
  return row;
}

async function refreshTasks() {
  if (stopped || (!element("task-list") && !element("worker-list"))) return;
  clearTimeout(pollTimer);
  inFlight?.abort();
  const controller = new AbortController();
  inFlight = controller;
  const sequence = ++requestSequence;
  const query = new URLSearchParams({limit: pageSize, offset});
  const status = element("status-filter")?.value;
  if (status) query.set("status", status);
  try {
    if (!element("task-list")) {
      await refreshWorkers(controller.signal);
      return;
    }
    const [page] = await Promise.all([
      request(`/api/v1/tasks?${query}`, {signal: controller.signal}),
      refreshWorkers(controller.signal),
    ]);
    if (sequence !== requestSequence) return;
    element("task-list").replaceChildren(...page.items.map(renderTask));
    element("task-count").textContent = `(${page.total})`;
    element("empty-state").hidden = page.items.length !== 0;
    element("empty-state").textContent = "No tasks match this filter.";
    element("page-info").textContent = `Page ${Math.floor(offset / pageSize) + 1} · ${page.total} tasks`;
    element("previous").disabled = offset === 0;
    element("next").disabled = offset + pageSize >= page.total;
  } catch (error) {
    if (error.name !== "AbortError") {
      element("feedback").textContent = `Could not refresh tasks: ${error.message}`;
      element("empty-state").textContent = "Task history is unavailable. Retrying automatically…";
    }
  } finally {
    if (sequence === requestSequence && !stopped) pollTimer = setTimeout(refreshTasks, 3000);
  }
}

async function controlTask(taskId, action) {
  if (pendingActions.has(taskId)) return;
  pendingActions.add(taskId);
  for (const button of document.querySelectorAll(`[data-task-id="${taskId}"] button`)) button.disabled = true;
  try {
    const task = await request(`/api/v1/tasks/${encodeURIComponent(taskId)}/${action}`, {method: "POST"});
    element("feedback").textContent = action === "cancel"
      ? `Task ${taskId.slice(0, 8)} cancelled.`
      : `New attempt ${task.id.slice(0, 8)} created.`;
    if (action === "retry") { offset = 0; if (element("status-filter")) element("status-filter").value = ""; }
  } catch (error) {
    element("feedback").textContent = error.message;
  } finally {
    pendingActions.delete(taskId);
    await refreshTasks();
  }
}

function connect() {
  if (stopped) return;
  socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  socket.onopen = () => {
    reconnectDelay = 1000;
    socket.send(JSON.stringify({version: 1, type: "hello"}));
    element("ws-status").textContent = "Live updates connected";
    refreshTasks();
  };
  socket.onmessage = (event) => {
    try {
      if (JSON.parse(event.data).type === "event") refreshTasks();
    } catch {
      element("ws-status").textContent = "Invalid event received · using status refresh";
    }
  };
  socket.onclose = () => {
    element("ws-status").textContent = "Live updates disconnected · reconnecting";
    if (!stopped) reconnectTimer = setTimeout(connect, reconnectDelay);
    reconnectDelay = Math.min(reconnectDelay * 2, 30000);
  };
}

element("task-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  element("submit").disabled = true;
  try {
    const task = await request("/api/v1/tasks/example", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({message: element("message").value, duration_seconds: Number(element("duration").value)}),
    });
    element("feedback").textContent = `Task ${task.id.slice(0, 8)} accepted.`;
    offset = 0;
    if (element("status-filter")) element("status-filter").value = "";
  } catch (error) {
    element("feedback").textContent = error.message;
  } finally {
    element("submit").disabled = false;
    await refreshTasks();
  }
});
element("add-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  element("add-submit").disabled = true;
  try {
    const task = await request("/api/v1/tasks/add", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({a: Number(element("add-a").value), b: Number(element("add-b").value)}),
    });
    element("feedback").textContent = `Addition task ${task.id.slice(0, 8)} accepted.`;
    offset = 0;
    if (element("status-filter")) element("status-filter").value = "";
  } catch (error) {
    element("feedback").textContent = error.message;
  } finally {
    element("add-submit").disabled = false;
    await refreshTasks();
  }
});
element("progress-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  element("progress-submit").disabled = true;
  try {
    const task = await request("/api/v1/tasks/progress", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({steps: Number(element("progress-steps").value),
        delay_seconds: Number(element("progress-delay").value),
        report_progress: element("progress-report").checked}),
    });
    element("feedback").textContent = `Progress task ${task.id.slice(0, 8)} accepted.`;
    offset = 0; if (element("status-filter")) element("status-filter").value = "";
  } catch (error) {
    element("feedback").textContent = error.message;
  } finally {
    element("progress-submit").disabled = false;
    await refreshTasks();
  }
});
element("reverse-form")?.addEventListener("submit", async (event) => {
  event.preventDefault(); element("reverse-submit").disabled = true;
  try {
    const task = await request("/api/v1/tasks/reverse", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({text: element("reverse-text").value}),
    });
    element("feedback").textContent = `Routing task ${task.id.slice(0, 8)} accepted.`;
    offset = 0; if (element("status-filter")) element("status-filter").value = "";
  } catch (error) {
    element("feedback").textContent = error.message;
  } finally {
    element("reverse-submit").disabled = false; await refreshTasks();
  }
});
element("refresh")?.addEventListener("click", refreshTasks);
element("status-filter")?.addEventListener("change", () => { offset = 0; refreshTasks(); });
element("previous")?.addEventListener("click", () => { offset = Math.max(0, offset - pageSize); refreshTasks(); });
element("next")?.addEventListener("click", () => { offset += pageSize; refreshTasks(); });
request("/api/v1/status").then((status) => {
  element("api-status").textContent = `API available · ${status.environment}`;
}).catch(() => { element("api-status").textContent = "API unavailable"; });
window.addEventListener("pagehide", () => {
  stopped = true; clearTimeout(pollTimer); clearTimeout(reconnectTimer); inFlight?.abort(); socket?.close();
});
window.addEventListener("pageshow", (event) => {
  if (!event.persisted) return;
  stopped = false;
  refreshTasks();
  if (element("task-list")) connect();
});
refreshTasks();
if (element("task-list")) connect();
