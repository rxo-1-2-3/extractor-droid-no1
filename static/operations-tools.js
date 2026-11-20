"use strict";

const historyDialog = get("history-dialog");
const historyContent = get("history-content");
const historyMessage = get("history-message");
const historyStates = {ok: "解析済み", duplicate: "同一内容", fetch_error: "取得失敗",
  error: "解析失敗", store_error: "保存失敗"};
let historyRequest = 0;

function historyCard(title, values) {
  const card = element("div", null, "history-card");
  card.append(element("strong", title));
  for (const [label, value] of values) {
    if (value != null && value !== "") card.append(element("p", label + "　" + value));
  }
  historyContent.append(card);
  return card;
}

function renderMarketHistory(source, data) {
  for (const record of data.rows) {
    const card = historyCard(formatTime(record.fetched_at) + " ／ " + (historyStates[record.parse_status] || record.parse_status || "状態不明"), [
      ["取得元", record.request_url], ["HTTP", record.http_status], ["形式", record.content_type],
      ["基準日", record.data_date], ["件数", record.rows], ["原本サイズ（バイト）", record.byte_len],
      ["SHA-256", record.content_sha256], ["原本保存（JST）", record.recorded_at && formatTime(record.recorded_at)],
      ["備考", record.error],
    ]);
    if (record.has_raw) {
      const link = element("a", "保存原本をダウンロード");
      link.href = "/api/operations/history/market/" + encodeURIComponent(source) + "/" + record.fetch_id + "/original";
      card.append(link);
    }
  }
  return data.rows.length ? "確認日までの直近20件" : "このソースの取得履歴はありません。";
}

function renderBulkHistory(data) {
  for (const record of data.rows) {
    historyCard([record.source, record.sheet].filter(Boolean).join(" ／ "), [
      ["取得（JST）", formatTime(record.fetched_at)], ["対象日", record.fetched_on], ["件数", record.rows],
      ["原本ファイル", record.file], ["取得元", record.source_url], ["SHA-256", record.sha256],
    ]);
  }
  if (!data.rows.length) return "確認日の原本履歴はありません。";
  return data.truncated ? "直近1,000件を表示しています。" : number(data.rows.length) + " 件の原本";
}

function renderJobHistory(data) {
  if (data.file) historyCard("出力ファイル", [["ファイル名", data.file]]);
  if (data.failures.length) historyContent.append(element("h3", "失敗した銘柄"));
  for (const item of data.failures) {
    historyCard(item.code, [["記録（JST）", formatTime(item.at)], ["理由", item.reason]]);
  }
  if (data.errors.length) historyContent.append(element("h3", "失敗した取得先"));
  for (const item of data.errors) {
    historyCard(item.source || "取得先", [["記録（JST）", formatTime(item.at)], ["取得元", item.url], ["理由", item.reason]]);
  }
  if (!historyContent.childElementCount) return "確認日までの出力ファイルや失敗の記録はありません。";
  return data.truncated ? "失敗銘柄と失敗した取得先を各250件まで表示しています。" : "";
}

async function openHistory(type, key) {
  const id = ++historyRequest;
  const heading = {market: "取得の来歴", jobs: "ジョブの来歴", bulk: "一括取得の原本履歴"};
  get("history-title").textContent = heading[type] + (key ? " ／ " + key : "");
  historyContent.replaceChildren();
  historyMessage.textContent = "読み込み中…";
  if (!historyDialog.open) historyDialog.showModal();
  const day = snapshot?.day || get("day").value;
  try {
    const data = await request("/api/operations/history/" + type + (key ? "/" + encodeURIComponent(key) : "") +
      "?day=" + encodeURIComponent(day));
    if (id !== historyRequest || !historyDialog.open) return;
    historyMessage.textContent = type === "market" ? renderMarketHistory(key, data) :
      type === "bulk" ? renderBulkHistory(data) : renderJobHistory(data);
  } catch (error) {
    if (id === historyRequest) historyMessage.textContent = error.message;
  }
}

const presetMode = get("preset-mode");
const presetItems = get("preset-items");
const presetMessage = get("preset-message");
const presetEditor = get("preset-editor");
let presetModes = {};
let editingPreset = null;
let presetBusy = false;

function presetItemBoxes() {
  return [...presetItems.querySelectorAll("input")];
}

function renderPresetFields(selected) {
  const mode = presetModes[presetMode.value];
  get("preset-tickers-field").hidden = !mode?.tickers;
  get("preset-tickers").required = Boolean(mode?.tickers);
  get("preset-period").hidden = !mode?.period;
  const items = Object.entries(mode?.items || {});
  get("preset-items-field").hidden = !items.length;
  presetItems.replaceChildren();
  for (const [key, label] of items) {
    const box = element("input");
    box.type = "checkbox";
    box.value = key;
    box.checked = !selected || selected.includes(key);
    const wrapper = element("label");
    wrapper.append(box, label);
    presetItems.append(wrapper);
  }
}

function fillPreset(preset) {
  editingPreset = preset?.id ?? null;
  get("preset-editor-title").textContent = preset ? "プリセットを編集 ／ " + preset.name : "新規プリセット";
  get("preset-name").value = preset?.name || "";
  presetMode.value = preset?.mode ?? Object.keys(presetModes)[0];
  get("preset-format").value = preset?.options.export_format || "xlsx";
  get("preset-tickers").value = preset?.tickers.join("\n") || "";
  get("preset-from").value = preset?.options.start_date || "";
  get("preset-to").value = preset?.options.end_date || "";
  get("preset-freshness").checked = preset?.options.freshness_skip ?? true;
  get("preset-incremental").checked = preset?.options.incremental ?? true;
  const field = presetModes[presetMode.value]?.item_field;
  renderPresetFields(preset?.options[field]);
}

function describePreset(preset, mode) {
  const bits = [mode?.label || preset.mode, preset.options.export_format.toUpperCase()];
  if (mode?.tickers) bits.push(number(preset.tickers.length) + " 銘柄");
  if (Object.keys(mode?.items || {}).length) {
    const selected = preset.options[mode.item_field];
    bits.push(selected ? number(selected.length) + " 項目" : "全項目");
  }
  if (preset.options.start_date || preset.options.end_date) {
    bits.push((preset.options.start_date || "指定なし") + " ～ " + (preset.options.end_date || "指定なし"));
  }
  return bits.join(" ／ ");
}

async function loadPresets() {
  const data = await request("/api/operations/presets");
  presetModes = data.modes;
  if (!presetMode.options.length) {
    for (const [key, mode] of Object.entries(presetModes)) {
      const option = element("option", mode.label);
      option.value = key;
      presetMode.append(option);
    }
    fillPreset(null);
  }
  const list = get("preset-list");
  list.replaceChildren();
  for (const preset of data.presets) {
    const item = element("li");
    const title = element("div");
    title.append(element("strong", preset.name), element("small", describePreset(preset, presetModes[preset.mode])));
    const actions = element("div", null, "controls");
    actions.append(button("実行", () => runPreset(preset)), button("編集", () => {
      if (presetBusy) return;
      fillPreset(preset);
      presetEditor.open = true;
      get("preset-name").focus();
    }), button("削除", () => removePreset(preset)));
    item.append(title, actions);
    list.append(item);
  }
  if (!data.presets.length) list.append(element("li", "保存したプリセットはありません。"));
}

function jsonOptions(method, data) {
  return {method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)};
}

async function presetAction(callback) {
  if (presetBusy) return;
  presetBusy = true;
  get("preset-save").disabled = true;
  try {
    await callback();
  } catch (error) {
    presetMessage.textContent = error.message;
  } finally {
    presetBusy = false;
    get("preset-save").disabled = false;
  }
}

function savePreset(event) {
  event.preventDefault();
  const mode = presetModes[presetMode.value];
  if (!mode) return;
  const options = {
    export_format: get("preset-format").value, freshness_skip: get("preset-freshness").checked,
    incremental: get("preset-incremental").checked,
  };
  if (mode.period) {
    options.start_date = get("preset-from").value;
    options.end_date = get("preset-to").value;
  }
  const boxes = presetItemBoxes();
  const selected = boxes.filter(box => box.checked).map(box => box.value);
  if (boxes.length && !selected.length) {
    presetMessage.textContent = "取得項目を1件以上選択してください。";
    return;
  }
  if (selected.length) options[mode.item_field] = selected;
  const payload = {name: get("preset-name").value, mode: presetMode.value,
    tickers: get("preset-tickers").value, options};
  const endpoint = "/api/operations/presets" + (editingPreset ? "/" + editingPreset : "");
  presetAction(async () => {
    const result = await request(endpoint, jsonOptions(editingPreset ? "PUT" : "POST", payload));
    await loadPresets();
    fillPreset(null);
    presetEditor.open = false;
    presetMessage.textContent = result.name + " を保存しました。";
  });
}

function runPreset(preset) {
  if (!window.confirm(preset.name + " を実行しますか？\n" + describePreset(preset, presetModes[preset.mode]))) return;
  presetAction(async () => {
    const result = await request("/api/operations/presets/" + preset.id + "/run", {method: "POST"});
    presetMessage.textContent = "実行を開始しました。ジョブ " + result.job_id;
    get("day").value = snapshot?.today || "";
    await refresh({silent: true});
  });
}

function removePreset(preset) {
  if (!window.confirm(preset.name + " を削除しますか？")) return;
  presetAction(async () => {
    await request("/api/operations/presets/" + preset.id, {method: "DELETE"});
    if (editingPreset === preset.id) fillPreset(null);
    await loadPresets();
    presetMessage.textContent = preset.name + " を削除しました。";
  });
}

get("bulk-lineage").addEventListener("click", () => openHistory("bulk"));
get("preset-form").addEventListener("submit", savePreset);
get("preset-reset").addEventListener("click", () => fillPreset(null));
presetMode.addEventListener("change", () => renderPresetFields());
get("preset-select-all").addEventListener("click", () => { for (const box of presetItemBoxes()) box.checked = true; });
get("preset-select-none").addEventListener("click", () => { for (const box of presetItemBoxes()) box.checked = false; });
loadPresets().catch(error => { presetMessage.textContent = error.message; });
