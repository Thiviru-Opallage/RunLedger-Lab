const byId = (id) => document.getElementById(id);
const svgNS = "http://www.w3.org/2000/svg";
const states = ["queued", "running", "completed", "failed"];
const label = { queued: "Queued", running: "Running", completed: "Completed", failed: "Failed" };
const views = {
  overview: ["Overview", "Queue overview", "Follow inventory jobs from submission to stored report.", "Recent jobs"],
  queue: ["Job queue", "Job queue", "Track attempts, retry schedules, and failures across your jobs.", "All jobs"],
  reports: ["Reports", "Completed reports", "Review stored inventory summaries and download their results.", "Report library"],
};
const settings = { view: "overview", filter: "", search: "", cursors: [null], next: null };
const shortDate = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const shortTime = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const fullDate = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "medium" });
const formatNumber = new Intl.NumberFormat();
const enqueueDialog = byId("enqueue-dialog");
const detailDialog = byId("detail-dialog");
const form = byId("enqueue-form");
let requestVersion = 0;
let pendingList = null;
let lastRender = "";
let detailRender = "";
let activeJob = null;
let searchTimer;
let toastTimer;
let submission = null;
let submitting = false;
let detailReturn = null;

function node(tag, className = "", text = "") {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = text;
  return element;
}

function icon(name) {
  const image = document.createElementNS(svgNS, "svg");
  const use = document.createElementNS(svgNS, "use");
  use.setAttribute("href", "#i-" + name);
  image.setAttribute("aria-hidden", "true");
  image.append(use);
  return image;
}

async function api(path, options = {}) {
  const response = await fetch("/api/" + path, {
    signal: AbortSignal.timeout(8000),
    ...options,
  });
  if (response.ok) return response.json();
  const result = await response.json().catch(() => ({}));
  throw new Error(result.error || "The dashboard could not complete that request.");
}

function connection(online) {
  byId("connection").dataset.status = online ? "online" : "offline";
  byId("connection-label").textContent = online ? "Live data" : "Connection lost";
}

function showToast(message) {
  const toast = byId("toast");
  clearTimeout(toastTimer);
  toast.hidden = false;
  toast.textContent = message;
  toastTimer = setTimeout(() => { toast.hidden = true; }, 4500);
}

function statusLabel(job) {
  if (job.state === "queued" && job.available_at) {
    return Date.parse(job.available_at) > Date.now() ? "Retry scheduled" : "Retry due";
  }
  if (job.state === "running" && Date.parse(job.claim_expires_at) <= Date.now()) {
    return "Lease expired";
  }
  return label[job.state];
}

function statusBadge(job) {
  return node("span", "state " + job.state, statusLabel(job));
}

function renderStats(stats) {
  const total = states.reduce((sum, state) => sum + stats[state], 0);
  byId("dial-total").textContent = formatNumber.format(total);
  byId("queued-note").textContent = stats.delayed
    ? formatNumber.format(stats.delayed) + " waiting to retry" : "Awaiting a worker";
  byId("running-note").textContent = stats.expired_claims
    ? formatNumber.format(stats.expired_claims) + " expired leases" : "Claimed by a worker";
  let offset = 0;
  for (const state of states) {
    const value = formatNumber.format(stats[state]);
    byId("count-" + state).textContent = value;
    document.querySelector('[data-total="' + state + '"]').textContent = value;
    const portion = total ? stats[state] / total * 100 : 0;
    const visible = portion === 100 ? 100 : Math.max(0, portion - 1.4);
    const arc = document.querySelector('[data-arc="' + state + '"]');
    arc.setAttribute("stroke-dasharray", visible + " " + (100 - visible));
    arc.setAttribute("stroke-dashoffset", -offset);
    offset += portion;
  }
}

function showTableMessage(title, message, withSample = false) {
  byId("empty-title").textContent = title;
  byId("empty-note").textContent = message;
  byId("sample-start").hidden = !withSample;
  byId("table-message").hidden = false;
}

function jobRow(job) {
  const row = node("tr");
  const name = job.warehouse || "Untitled inventory";
  const title = node("button", "job-title");
  title.type = "button";
  title.dataset.job = job.id;
  title.append(node("strong", "", name), node("small", "", "#" + job.id));
  const first = node("td");
  first.append(title);
  const status = node("td");
  status.append(statusBadge(job));
  const attempts = node("td", "", job.attempts + " / " + job.max_attempts);
  const date = new Date(job.created_at);
  const submitted = node("td", "submitted", shortDate.format(date));
  submitted.append(node("small", "", shortTime.format(date)));
  const last = node("td");
  const arrow = node("button", "row-arrow");
  arrow.type = "button";
  arrow.dataset.job = job.id;
  arrow.setAttribute("aria-label", "Open job #" + job.id);
  arrow.append(icon("chevron"));
  last.append(arrow);
  row.append(first, status, attempts, submitted, last);
  return row;
}

function renderJobs(jobs) {
  const signature = JSON.stringify(jobs.map((job) => [job, statusLabel(job)]));
  if (lastRender !== signature) {
    const target = document.activeElement;
    const restoreJob = target?.dataset?.job;
    const restoreClass = target?.className;
    byId("job-rows").replaceChildren(...jobs.map(jobRow));
    lastRender = signature;
    if (restoreJob) {
      const replacement = [...byId("job-rows").querySelectorAll("button")].find(
        (button) => button.dataset.job === restoreJob && button.className === restoreClass,
      );
      (replacement || byId("search")).focus({ preventScroll: true });
    }
  }
  if (jobs.length) {
    byId("table-message").hidden = true;
  } else if (settings.search || settings.filter || settings.view === "reports") {
    const title = settings.view === "reports" && !settings.search
      ? "No completed reports yet" : "No matching jobs";
    const note = settings.view === "reports" && !settings.search
      ? "Completed inventory summaries appear here." : "Try a different warehouse, job ID, or state.";
    showTableMessage(title, note);
  } else {
    showTableMessage("No jobs in the queue", "Submit an inventory snapshot to generate your first report.", true);
  }
  const first = (settings.cursors.length - 1) * 10 + 1;
  byId("page-count").textContent = jobs.length
    ? "Showing " + first + "–" + (first + jobs.length - 1) + (settings.next ? "" : " jobs")
    : "0 jobs";
  byId("previous").disabled = settings.cursors.length === 1;
  byId("next").disabled = settings.next === null;
}

async function refresh({ changed = false, announce = false } = {}) {
  if (pendingList && !changed && !announce) return;
  const version = ++requestVersion;
  if (changed) {
    pendingList?.abort();
    byId("job-rows").replaceChildren();
    lastRender = "";
    showTableMessage("Loading jobs", "Reading the queue…");
    byId("page-count").textContent = "Loading…";
    byId("previous").disabled = true;
    byId("next").disabled = true;
  }
  const controller = new AbortController();
  pendingList = controller;
  const params = new URLSearchParams();
  const selected = settings.view === "reports" ? "completed" : settings.filter;
  const cursor = settings.cursors.at(-1);
  if (selected) params.set("state", selected);
  if (settings.search) params.set("q", settings.search);
  if (cursor) params.set("before", cursor);
  try {
    const data = await api("jobs?" + params, {
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]),
    });
    if (version !== requestVersion) return;
    settings.next = data.next_cursor;
    renderStats(data.stats);
    renderJobs(data.jobs);
    connection(true);
    byId("updated").textContent = "Updated " + shortTime.format(new Date());
    if (announce) showToast("Queue refreshed");
  } catch (error) {
    if (version !== requestVersion) return;
    connection(false);
    if (!byId("job-rows").children.length) {
      showTableMessage("Queue unavailable", "Check the database connection, then refresh.");
      byId("page-count").textContent = "Waiting for the queue";
    }
    if (announce) showToast("Could not refresh the queue. Try again shortly.");
  } finally {
    if (version === requestVersion) pendingList = null;
  }
}

function navigate() {
  const [hash, query] = location.hash.slice(1).split("?");
  if (hash && !Object.hasOwn(views, hash)) return;
  const view = hash || "overview";
  const filter = new URLSearchParams(query).get("state");
  clearTimeout(searchTimer);
  settings.view = view;
  settings.filter = states.includes(filter) ? filter : "";
  settings.search = "";
  settings.cursors = [null];
  byId("search").value = "";
  const [crumb, title, subtitle, table] = views[view];
  byId("crumb").textContent = crumb;
  byId("page-title").textContent = title;
  byId("page-subtitle").textContent = subtitle;
  byId("table-title").textContent = table;
  byId("table-caption").textContent = view === "reports"
    ? "Open a report to view totals and low-stock SKUs." : "Open a job to see its attempts and result.";
  byId("metrics").hidden = view !== "overview";
  byId("distribution").hidden = view !== "overview";
  byId("workbench").classList.toggle("single", view !== "overview");
  byId("filters").hidden = view === "reports";
  for (const link of document.querySelectorAll("[data-view]")) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  updateFilters();
}

function updateFilters() {
  for (const button of byId("filters").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.state === settings.filter));
  }
  refresh({ changed: true });
}

function pointerAction(event) {
  return event instanceof MouseEvent && event.detail > 0;
}

function showDialog(dialog, event) {
  dialog.classList.toggle("motion", pointerAction(event));
  dialog.showModal();
}

function field(labelText, kind, value, options) {
  const wrapper = node("label", "", labelText);
  const input = node("input");
  input.type = kind;
  input.value = value;
  Object.assign(input, options);
  wrapper.append(input);
  return [wrapper, input];
}

function addItem(item = { sku: "", quantity: 0 }, focus = false) {
  const row = node("div", "item-row");
  const [skuWrap, sku] = field("SKU", "text", item.sku, { required: true, maxLength: 120, placeholder: "e.g. LANTERN" });
  const [qtyWrap] = field("Quantity", "number", item.quantity, { min: 0, max: 2147483647, required: true });
  const remove = node("button", "button icon-button");
  remove.type = "button";
  remove.setAttribute("aria-label", "Remove item");
  remove.append(icon("trash"));
  remove.addEventListener("click", () => {
    const next = row.nextElementSibling || row.previousElementSibling;
    row.remove();
    (next?.querySelector("input") || byId("add-item")).focus();
  });
  row.append(skuWrap, qtyWrap, remove);
  byId("item-fields").append(row);
  if (focus) sku.focus();
}

async function loadSample() {
  const trigger = byId("load-sample");
  const error = byId("form-error");
  trigger.disabled = true;
  error.textContent = "";
  try {
    const inventory = await api("sample");
    if (!enqueueDialog.open) return;
    byId("warehouse").value = inventory.warehouse;
    byId("threshold").value = inventory.low_stock_threshold;
    byId("item-fields").replaceChildren();
    for (const item of inventory.items) addItem(item);
    byId("warehouse").focus();
  } catch {
    error.textContent = "Could not load the sample. Enter an inventory snapshot or try again.";
  } finally {
    trigger.disabled = false;
  }
}

function openEnqueue(event, sample = false) {
  form.reset();
  submission = null;
  byId("form-error").textContent = "";
  byId("item-fields").replaceChildren();
  addItem();
  showDialog(enqueueDialog, event);
  if (sample) loadSample();
}

async function submit(event) {
  event.preventDefault();
  if (submitting) return;
  const error = byId("form-error");
  error.textContent = "";
  const warehouse = byId("warehouse").value.trim();
  if (!warehouse) {
    error.textContent = "Enter a warehouse name.";
    byId("warehouse").focus();
    return;
  }
  if (!form.reportValidity()) return;
  const items = [...byId("item-fields").children].map((row) => {
    const [sku, quantity] = row.querySelectorAll("input");
    return { sku: sku.value.trim(), quantity: quantity.valueAsNumber };
  });
  if (items.some((item) => !item.sku)) {
    error.textContent = "Enter a SKU for each item, or remove the empty row.";
    return;
  }
  const payload = {
    inventory: { warehouse, low_stock_threshold: byId("threshold").valueAsNumber, items },
    max_attempts: byId("max-attempts").valueAsNumber,
  };
  const fingerprint = JSON.stringify(payload);
  if (submission?.fingerprint !== fingerprint) {
    submission = { fingerprint, key: crypto.randomUUID() };
  }
  const button = byId("submit-job");
  submitting = true;
  button.disabled = true;
  button.querySelector("span").textContent = "Enqueuing…";
  try {
    const result = await api("jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, idempotency_key: submission.key }),
    });
    enqueueDialog.close();
    showToast("Job #" + result.job_id + " submitted");
    refresh({ changed: true });
    openDetail(result.job_id, undefined, byId("new-job"));
  } catch (problem) {
    error.textContent = problem.name === "TimeoutError" || problem.name === "TypeError"
      ? "Could not confirm submission. Try again to reuse the same request." : problem.message;
  } finally {
    submitting = false;
    button.disabled = false;
    button.querySelector("span").textContent = "Enqueue job";
  }
}

const errorMessages = {
  invalid_inventory: "The stored inventory could not be validated.",
  lease_expired: "The last worker's claim expired.",
  report_generation_failed: "Report generation stopped before it could save a result.",
};

function addFact(list, name, value) {
  const group = node("div");
  group.append(node("dt", "", name), node("dd", "", value));
  list.append(group);
}

function when(value) {
  return fullDate.format(new Date(value));
}

function reportSection(job) {
  const report = job.report;
  const section = node("section", "report");
  section.append(node("h3", "", "Inventory summary"));
  const numbers = node("dl", "report-values");
  addFact(numbers, "Distinct SKUs", formatNumber.format(report.sku_count));
  addFact(numbers, "Total units", formatNumber.format(report.total_units));
  section.append(numbers, node("strong", "", "Low-stock SKUs"));
  if (report.low_stock_skus.length) {
    const skus = node("ul", "sku-list");
    skus.append(...report.low_stock_skus.map((sku) => node("li", "", sku)));
    section.append(skus);
  } else {
    section.append(node("p", "", "No SKUs are at or below the threshold."));
  }
  const download = node("button", "button secondary");
  download.type = "button";
  download.append(icon("download"), document.createTextNode("Download JSON"));
  download.addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = node("a");
    link.href = url;
    link.download = "runledger-job-" + job.id + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  section.append(download);
  return section;
}

function renderDetail(job) {
  const signature = JSON.stringify([job, statusLabel(job)]);
  if (signature === detailRender) return;
  detailRender = signature;
  byId("detail-title").textContent = job.warehouse || "Inventory job";
  byId("detail-subtitle").textContent = "Job #" + job.id;
  const summary = node("div", "detail-status");
  summary.append(statusBadge(job));
  const details = node("dl", "detail-facts");
  addFact(details, "Attempts used", job.attempts + " of " + job.max_attempts);
  addFact(details, "Submitted", when(job.created_at));
  if (job.available_at) addFact(details, "Retry available", when(job.available_at));
  if (job.claim_expires_at) addFact(details, "Claim expiry", when(job.claim_expires_at));
  if (job.completed_at) addFact(details, "Completed", when(job.completed_at));
  if (job.failed_at) addFact(details, "Failed at", when(job.failed_at));
  if (job.last_error) {
    addFact(details, "Last error", errorMessages[job.last_error] || job.last_error);
  }
  const body = byId("detail-body");
  const focusWasInside = body.contains(document.activeElement);
  body.replaceChildren(summary, details);
  if (job.report) body.append(reportSection(job));
  else body.append(node("p", "detail-note", job.state === "failed"
    ? "This job ended without a stored report." : "The report appears here when the job completes."));
  if (focusWasInside) (body.querySelector("button") || detailDialog.querySelector("[data-close]")).focus();
}

async function refreshDetail() {
  const id = activeJob;
  if (!id) return;
  try {
    const result = await api("jobs/" + encodeURIComponent(id));
    if (activeJob === id) renderDetail(result);
  } catch (error) {
    if (activeJob === id && !detailRender) {
      byId("detail-body").replaceChildren(node("p", "detail-note", error.message));
    }
  }
}

function openDetail(id, event, returnTo = null) {
  activeJob = id;
  detailReturn = returnTo;
  detailRender = "";
  byId("detail-title").textContent = "Job #" + id;
  byId("detail-subtitle").textContent = "Inventory report";
  byId("detail-body").replaceChildren(node("p", "detail-note", "Loading job…"));
  showDialog(detailDialog, event);
  refreshDetail();
}

byId("new-job").addEventListener("click", openEnqueue);
byId("sample-start").addEventListener("click", (event) => openEnqueue(event, true));
byId("load-sample").addEventListener("click", loadSample);
byId("add-item").addEventListener("click", () => addItem(undefined, true));
form.addEventListener("submit", submit);
enqueueDialog.addEventListener("cancel", (event) => { if (submitting) event.preventDefault(); });
detailDialog.addEventListener("close", () => {
  activeJob = null;
  detailReturn?.focus();
  detailReturn = null;
});
for (const close of document.querySelectorAll("[data-close]")) {
  close.addEventListener("click", () => {
    const dialog = close.closest("dialog");
    if (dialog !== enqueueDialog || !submitting) dialog.close();
  });
}
byId("job-rows").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-job]");
  if (button) openDetail(button.dataset.job, event);
});
byId("filters").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button || settings.filter === button.dataset.state) return;
  settings.filter = button.dataset.state;
  settings.cursors = [null];
  updateFilters();
});
for (const metric of document.querySelectorAll("[data-filter]")) {
  metric.addEventListener("click", () => {
    location.hash = "queue?state=" + metric.dataset.filter;
  });
}
byId("search").addEventListener("input", (event) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    settings.search = event.target.value.trim();
    settings.cursors = [null];
    refresh({ changed: true });
  }, 220);
});
byId("previous").addEventListener("click", () => {
  if (settings.cursors.length > 1) {
    settings.cursors.pop();
    refresh({ changed: true });
  }
});
byId("next").addEventListener("click", () => {
  if (settings.next !== null) {
    settings.cursors.push(settings.next);
    refresh({ changed: true });
  }
});
byId("refresh").addEventListener("click", () => {
  refresh({ announce: true });
  refreshDetail();
});
window.addEventListener("hashchange", navigate);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    refresh();
    refreshDetail();
  }
});
setInterval(() => {
  if (!document.hidden) {
    refresh();
    refreshDetail();
  }
}, 5000);
if (!location.hash || Object.hasOwn(views, location.hash.slice(1).split("?")[0])) {
  navigate();
} else {
  refresh();
}
