"use strict";

const get = id => document.getElementById(id);
const labels = {
  ok: "取得済み", empty: "0件", duplicate: "同一内容", failed: "失敗",
  pending: "未実行", earlier: "過去の取得のみ", unavailable: "直接取得対象外",
  done: "完了", partial: "一部失敗", queued: "待機中", running: "実行中",
  stopping: "停止処理中", unknown: "当日時点の結果不明", blocked: "アクセス制限", error: "失敗",
  new: "追加", update: "更新", same: "同一", held: "保留",
};
const tableNames = {prices: "株価", margins: "信用残", margin_detail: "信用残内訳"};
const activeStates = new Set(["queued", "running", "stopping"]);
const formatTime = value => value ? value.slice(0, 19).replace("T", " ") : "—";
const number = value => value == null ? "—" : value.toLocaleString("ja-JP");
let snapshot;
let refreshId = 0;
let poll;
let jobRetrying = false;
let sourceRetrying = false;
let preview;
let importing = false;

function element(tag, value, cls) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (value != null) el.textContent = value;
  return el;
}

function badge(status) {
  return element("span", labels[status] || status, "badge " + status);
}

function row(tbody, cells) {
  const tr = element("tr");
  cells.forEach((content, index) => {
    const cell = element("td", null, trClasses[tbody.id]?.[index]);
    if (content instanceof Node) cell.append(content);
    else cell.textContent = content ?? "—";
    tr.append(cell);
  });
  tbody.append(tr);
}

const trClasses = {sources: {4: "number"}, jobs: {3: "number", 4: "number"}};

function empty(tbody, columns, message) {
  const tr = element("tr");
  const td = element("td", message);
  td.colSpan = columns;
  tr.append(td);
  tbody.append(tr);
}

function metric(target, name, value) {
  const el = element("span", name);
  el.append(element("b", number(value)));
  target.append(el);
}

function button(text, action) {
  const el = element("button", text);
  el.type = "button";
  el.addEventListener("click", action);
  return el;
}

async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "処理に失敗しました");
  return data;
}

function renderSources() {
  if (!snapshot) return;
  const {sources} = snapshot;
  const counts = {
    "取得済み": sources.filter(s => ["ok", "duplicate"].includes(s.status)).length,
    "0件": sources.filter(s => s.status === "empty").length,
    "失敗": sources.filter(s => s.status === "failed").length,
    "確認日未取得": sources.filter(s => ["pending", "earlier", "unavailable"].includes(s.status)).length,
  };
  const summary = get("summary");
  summary.replaceChildren();
  Object.entries(counts).forEach(([name, value]) => metric(summary, name, value));
  const tbody = get("sources");
  tbody.replaceChildren();
  const filter = get("filter").value;
  const matches = sources.filter(s => filter === "all" || filter === s.status ||
    (filter === "ok" && s.status === "duplicate") ||
    (filter === "waiting" && ["pending", "earlier", "unavailable"].includes(s.status)));
  matches.sort((a, b) => Number(b.status === "failed") - Number(a.status === "failed"));
  for (const source of matches) {
    const name = element("div", source.name);
    name.append(element("small", source.region));
    const status = element("div");
    status.append(badge(source.status));
    if (source.note) status.append(element("small", source.note));
    const actions = element("div", null, "controls");
    actions.append(button("来歴", () => openHistory("market", source.name)));
    const retry = source.retry && button("このソースを再取得", () => retrySource(source.name));
    if (retry) {
      retry.disabled = sourceRetrying || jobRetrying;
      actions.append(retry);
    }
    row(tbody, [name, status, formatTime(source.at), source.data_date, number(source.rows), actions]);
  }
  if (!matches.length) empty(tbody, 6, "該当するソースはありません。");
}

function renderJobs() {
  const tbody = get("jobs");
  tbody.replaceChildren();
  for (const job of snapshot.jobs) {
    const name = element("div", job.label);
    name.append(element("small", job.id));
    const status = element("div");
    status.append(badge(job.state === "done" && job.failed ? "partial" : job.state));
    if (job.note) status.append(element("small", job.note));
    const actions = element("div");
    actions.append(button("来歴", () => openHistory("jobs", job.id)));
    if (job.retry_job_id) {
      actions.append(element("small", "再取得ジョブ " + job.retry_job_id));
    } else if (job.retry_count) {
      const list = element("details");
      const more = job.retry_count - job.failed_codes.length;
      list.append(element("summary", "対象銘柄"), element("small", job.failed_codes.join("、") +
        (more > 0 ? " ほか " + number(more) + " 件" : "")));
      actions.append(list);
      const retry = button("失敗 " + number(job.retry_count) + " 件を再取得", () => retryJob(job.id));
      retry.disabled = jobRetrying || sourceRetrying || snapshot.jobs.some(j => activeStates.has(j.state));
      actions.append(retry);
    }
    row(tbody, [name, status, formatTime(job.started_at), number(job.rows), number(job.failed), actions]);
  }
  if (!snapshot.jobs.length) empty(tbody, 6, "確認日までのジョブはありません。");
}

async function refresh({silent = false} = {}) {
  clearTimeout(poll);
  const id = ++refreshId;
  const day = get("day").value;
  if (!silent) get("activity").textContent = "取得状況を読み込み中…";
  try {
    const data = await request("/api/operations" + (day ? "?day=" + encodeURIComponent(day) : ""));
    if (id !== refreshId) return;
    snapshot = data;
    get("day").value = data.day;
    get("day").max = data.today;
    get("operations-report").href = "/api/operations/report.xlsx?day=" + encodeURIComponent(data.day);
    get("calendar").textContent = data.day + " ／ 東証 " + (data.jpx_open ? "営業日" : "休業日");
    renderSources();
    renderJobs();
    if (!silent) get("activity").textContent = "";
    if (data.day === data.today && data.jobs.some(j => activeStates.has(j.state))) {
      poll = setTimeout(() => refresh({silent: true}), 2500);
    }
  } catch (error) {
    if (id !== refreshId) return;
    snapshot = null;
    ["sources", "jobs", "summary", "calendar"].forEach(name => get(name).replaceChildren());
    get("activity").textContent = error.message;
  }
}

async function retryJob(id) {
  jobRetrying = true;
  renderJobs();
  renderSources();
  try {
    const data = await request("/api/retry-failed/" + encodeURIComponent(id) + "?failed_only=1", {method: "POST"});
    get("activity").textContent = number(data.count) + " 件の再取得を開始しました。ジョブ " + data.job_id;
  } catch (error) {
    get("activity").textContent = error.message;
  } finally {
    jobRetrying = false;
    await refresh({silent: true});
  }
}

async function retrySource(source) {
  sourceRetrying = true;
  renderJobs();
  renderSources();
  get("activity").textContent = source + " を再取得中…";
  try {
    const data = await request("/api/operations/retry-source", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({source}),
    });
    const result = data.results[0] || {};
    get("activity").textContent = source + (result.error ? " の再取得に失敗しました。 " + result.error :
      result.skipped ? " は保存済みと同一です。" : " を " + number(result.rows) + " 件取得しました。");
  } catch (error) {
    get("activity").textContent = error.message;
  } finally {
    sourceRetrying = false;
    await refresh({silent: true});
  }
}

function resetPreview() {
  preview = null;
  get("preview-result").hidden = true;
  get("confirm").checked = false;
  get("apply").disabled = true;
  get("import-message").textContent = "";
  const json = get("file").files[0]?.name.toLowerCase().endsWith(".json");
  get("policy").disabled = Boolean(json) || importing;
  get("policy-note").hidden = Boolean(json);
}

function renderPreview(data) {
  preview = data;
  const summary = get("preview-summary");
  summary.replaceChildren();
  Object.entries(data.counts).forEach(([key, value]) => metric(summary, labels[key], value));
  const body = get("details");
  body.replaceChildren();
  for (const change of data.details) {
    const detail = element("div", change.reason || "");
    for (const [field, values] of Object.entries(change.changes || {})) {
      detail.append(element("small", field + "　" + (values[0] ?? "—") + " → " + (values[1] ?? "—")));
    }
    if (data.kind === "market" && change.status === "new") detail.textContent = number(change.rows) + " 件";
    row(body, [change.name || [tableNames[change.table], change.code].filter(Boolean).join("・"),
      change.date, badge(change.status), detail]);
  }
  if (!data.details.length) empty(body, 4, "表示できる明細はありません。");
  get("sheet-group").hidden = data.kind !== "table";
  get("sheets").replaceChildren();
  for (const sheet of data.report?.sheets || []) {
    get("sheets").append(element("li", sheet.sheet + " ／ " + (tableNames[sheet.kind] || sheet.kind) +
      " ／ " + number(sheet.rows) + " 行"));
  }
  const omitted = data.total - data.details.length - (data.unmapped || 0);
  const unit = data.kind === "market" ? " 原本" : " 行";
  const messages = ["検品結果 " + number(data.total) + unit];
  if (omitted > 0) messages.push("明細の表示は先頭 " + number(data.details.length) + unit);
  if (data.unmapped) messages.push("対象外・日付不明・無効な行 " + number(data.unmapped) + " 行は保留");
  get("import-message").textContent = messages.join(" ／ ");
  get("preview-result").hidden = false;
  get("confirm").disabled = !(data.counts.new || data.counts.update);
}

async function submitImport(apply = false) {
  if (importing) return;
  const file = get("file").files[0];
  if (!file || (apply && (!preview || !get("confirm").checked))) return;
  const form = new FormData();
  form.append("file", file);
  form.append("policy", get("policy").value);
  if (apply) form.append("preview_token", preview.preview_token);
  resetPreview();
  importing = true;
  ["file", "policy", "preview"].forEach(id => { get(id).disabled = true; });
  get("import-message").textContent = apply ? "取り込み中…" : "検品中…";
  try {
    const data = await request("/api/operations/import", {method: "POST", body: form});
    if (apply) {
      const amount = data.kind === "market" ? data.rows :
        data.report.prices + data.report.margins + data.report.margin_detail;
      const extra = data.kind === "market" && data.counts.held ? " ／ 保留 " + number(data.counts.held) + " 原本" : "";
      get("import-message").textContent = "保存処理 " + number(amount) + " 件" + extra;
      await refresh({silent: true});
    } else {
      renderPreview(data);
      get("confirm").checked = false;
    }
  } catch (error) {
    get("import-message").textContent = error.message;
  } finally {
    importing = false;
    ["file", "preview"].forEach(id => { get(id).disabled = false; });
    get("policy").disabled = file.name.toLowerCase().endsWith(".json");
  }
}

get("refresh").addEventListener("click", () => refresh());
get("day").addEventListener("change", () => refresh());
get("filter").addEventListener("change", renderSources);
get("file").addEventListener("change", resetPreview);
get("policy").addEventListener("change", resetPreview);
get("preview-form").addEventListener("submit", e => { e.preventDefault(); submitImport(); });
get("confirm").addEventListener("change", () => { get("apply").disabled = !get("confirm").checked; });
get("apply").addEventListener("click", () => submitImport(true));
refresh();
