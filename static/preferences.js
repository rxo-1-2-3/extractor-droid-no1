const form = document.querySelector("#preferences");
const status = document.querySelector("#settings-status");
const restore = document.querySelector("#restore-file");
const menu = document.querySelector("#menu-order");
const menuRows = new Map([...menu.children].map(row => [row.dataset.page, row]));

function syncMenuFields() {
  const rows = [...menu.children];
  form.elements.ui_tab_order.value = rows.map(row => row.dataset.page).join(",");
  form.elements.ui_hidden_tabs.value = rows.filter(row => !row.querySelector("input").checked)
    .map(row => row.dataset.page).join(",");
  rows.forEach((row, index) => {
    row.querySelector('[data-move="-1"]').disabled = index === 0;
    row.querySelector('[data-move="1"]').disabled = index === rows.length - 1;
  });
}

menu.addEventListener("change", syncMenuFields);
menu.addEventListener("click", event => {
  const button = event.target.closest("[data-move]");
  if (!button) return;
  const row = button.closest("li");
  const sibling = button.dataset.move === "-1" ? row.previousElementSibling : row.nextElementSibling;
  if (!sibling) return;
  if (button.dataset.move === "-1") sibling.before(row);
  else sibling.after(row);
  syncMenuFields();
  (button.disabled ? row.querySelector("input") : button).focus();
});

async function settingsRequest(url, data) {
  const response = await fetch(url, data === undefined ? {} : {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "設定を処理できませんでした");
  return result;
}

function fill(result) {
  const hidden = new Set(result.settings.ui_hidden_tabs);
  const order = new Set([...(Array.isArray(result.settings.ui_tab_order) ? result.settings.ui_tab_order : []), ...menuRows.keys()]);
  for (const key of order) {
    const row = menuRows.get(key);
    if (!row) continue;
    row.querySelector("input").checked = !hidden.has(key);
    menu.append(row);
  }
  for (const [key, value] of Object.entries(result.settings)) {
    const field = form.elements.namedItem(key);
    if (!field) continue;
    switch (field.dataset?.kind) {
      case "toggle": field.checked = value === true; break;
      case "secret":
        field.value = "";
        field.placeholder = result.configured.includes(key) ? "設定済み" : "未設定";
        document.querySelector(`[data-clear-secret="${key}"]`).checked = false;
        break;
      case "json": field.value = JSON.stringify(value, null, 2); break;
      case "list": field.value = value.join(", "); break;
      default: field.value = value;
    }
  }
  syncMenuFields();
}

function collect() {
  const patch = {};
  for (const field of form.elements) {
    if (!field.name || (field.type === "radio" && !field.checked)) continue;
    const {name, value} = field;
    switch (field.dataset.kind) {
      case "toggle": patch[name] = field.checked; break;
      case "secret":
        if (document.querySelector(`[data-clear-secret="${name}"]`).checked) patch[name] = "";
        else if (value) patch[name] = value;
        break;
      case "json":
        try { patch[name] = JSON.parse(value); }
        catch { throw new Error(`${name}: JSONを確認してください。`); }
        break;
      case "list": patch[name] = value.split(/[\s,、]+/).filter(Boolean); break;
      case "number":
        if (!Number.isFinite(field.valueAsNumber)) throw new Error(`${name}: 数値を入力してください。`);
        patch[name] = field.valueAsNumber;
        break;
      default: patch[name] = value;
    }
  }
  return patch;
}

async function change(task, done) {
  try {
    const result = await task();
    fill(result);
    status.textContent = done;
  } catch (error) {
    status.textContent = error.message;
  }
}

form.addEventListener("submit", event => {
  event.preventDefault();
  change(() => settingsRequest("/api/settings", collect()), "設定を保存しました。画面を再読み込みすると外観が変わります。");
});
document.querySelector("#restore-button").onclick = () => restore.click();
restore.onchange = async () => {
  const file = restore.files[0];
  if (!file) return;
  await change(async () => settingsRequest("/api/settings/restore", JSON.parse(await file.text())), "設定を復元しました。");
  restore.value = "";
};
document.querySelector("#reset-button").onclick = () => {
  if (!confirm("認証情報を含む設定をすべて初期化します。取得済みデータは保持されます。実行しますか？")) return;
  change(() => settingsRequest("/api/settings/reset", {confirm:true}), "設定を初期化しました。");
};
document.querySelector("#test-alert").onclick = async () => {
  try {
    await settingsRequest("/api/alert/test", {});
    status.textContent = "テスト通知を送信しました。";
  } catch (error) { status.textContent = error.message; }
};
const tneButton = document.querySelector("#tne-setup");
if (tneButton) tneButton.onclick = async () => {
  const note = document.querySelector("#tne-status");
  try {
    const r = await settingsRequest("/api/tne/setup", {});
    const made = r.made.length ? `作ったフォルダ: ${r.made.join("、")}` : "作るフォルダはありませんでした（全部そろっています）";
    note.textContent = `T_N_E: ${r.root}（${r.root_existed ? "もともとあった" : "新しく作った"}）。${made}`
      + (r.enabled ? "" : "　※「T_N_E に保存する」がオフなので、まだ保存はしません。");
  } catch (error) { note.textContent = error.message; }
};
document.querySelectorAll("[data-mode-toggle]").forEach(button => {
  button.onclick = () => button.closest("details").querySelectorAll('input[type="checkbox"]').forEach(input => {
    input.checked = button.dataset.modeToggle === "on";
  });
});

(async () => {
  const result = await settingsRequest("/api/settings");
  try {
    fill(await migrateLegacySettings(result.settings) || result);
  } catch (error) {
    fill(result);
    status.textContent = error.message;
  }
  form.inert = false;
  if (location.hash) {
    const target = document.getElementById(location.hash.slice(1));
    const group = target?.closest("details");
    if (group) group.open = true;
    target?.scrollIntoView({block:"center"});
  }
})().catch(error => { status.textContent = error.message; });

const databaseResult = document.querySelector("#database-result");

async function databaseSummary() {
  const output = document.querySelector("#database-status");
  try {
    const result = await settingsRequest("/api/db/summary");
    output.textContent = [["stocks","銘柄"],["prices_rows","株価"],["indicator_codes","指標の銘柄数"],["margins_rows","信用残"]]
      .filter(([key]) => Number.isFinite(result[key]))
      .map(([key, label]) => `${label} ${result[key].toLocaleString("ja-JP")}件`).join(" ／ ");
  } catch { output.textContent = "保存状況を取得できませんでした。"; }
}

document.querySelector("#database-export").onclick = async () => {
  const download = document.querySelector("#database-download");
  download.hidden = true;
  try {
    const result = await settingsRequest("/api/db/export", {what:document.querySelector("#database-kind").value});
    download.href = "/api/out/" + encodeURIComponent(result.name);
    download.hidden = false;
    databaseResult.textContent = "書き出しました。";
  } catch (error) { databaseResult.textContent = error.message; }
};

document.querySelector("#database-import").onclick = async event => {
  const input = document.querySelector("#database-files");
  const policy = document.querySelector("#database-policy").value;
  if (!input.files.length) { databaseResult.textContent = "ファイルを選択してください。"; return; }
  if (policy === "overwrite" && !confirm("一致する既存データを上書きします。続けますか？")) return;
  const button = event.currentTarget;
  button.disabled = true;
  const results = [];
  for (const file of input.files) {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("policy", policy);
    try {
      const response = await fetch("/api/db/import", {method:"POST", body:fd});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "取込に失敗しました。");
      const counts = result.db || {"株価":result.prices || 0, "信用残":result.margins || 0, "信用内訳":result.margin_detail || 0};
      results.push(`${file.name} — ${Object.entries(counts).map(([key,value]) => `${key} ${value}件`).join(" ／ ")}`);
    } catch (error) { results.push(`${file.name} — ${error.message}`); }
    databaseResult.textContent = results.join("\n");
  }
  input.value = "";
  button.disabled = false;
  databaseSummary();
};
databaseSummary();
