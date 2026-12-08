// 抽出する項目を選ぶ画面と、途中から再開の一覧。
// 設定本体（/api/settings）とは別の口（/api/fields・/api/resume）を使う。
(() => {
"use strict";

const $ = id => document.getElementById(id);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g,
  c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

// ── 抽出する項目 ──────────────────────────────────────────────
let CAT = {};        // {モード: {表名: [列...]}}
let SEL = {};        // {モード: {表名: [選んだ列...]}}
let LABELS = {};     // {モード: 画面に出す名前}

function paintFields() {
  const box = $("fields-list");
  if (!box) return;
  const modes = Object.keys(CAT).sort();
  if (!modes.length) {
    box.innerHTML = "<p>まだ選べる項目がありません。一度抽出すると、そのとき出した列がここに出ます。</p>";
    return;
  }
  let html = "";
  for (const mode of modes) {
    const sheets = CAT[mode] || {};
    const names = Object.keys(sheets);
    if (!names.length) continue;
    const label = LABELS[mode] || mode;
    const picked = Object.values(SEL[mode] || {}).reduce((n, a) => n + (a || []).length, 0);
    html += `<details class="fieldsMode" data-mode="${esc(mode)}"${picked ? " open" : ""}>`;
    html += `<summary>${esc(label)}<span class="muted"> （${esc(mode)}）`
          + `${picked ? ` — ${picked}項目を選択中` : " — 全項目"}</span></summary>`;
    for (const sheet of names) {
      const cols = sheets[sheet] || [];
      const chosen = new Set(((SEL[mode] || {})[sheet]) || []);
      html += `<div class="fieldsSheet"><h4>${esc(sheet)}</h4><div class="fieldsCols">`;
      for (const col of cols) {
        html += `<label><input type="checkbox" data-mode="${esc(mode)}"`
              + ` data-sheet="${esc(sheet)}" data-col="${esc(col)}"`
              + `${chosen.has(col) ? " checked" : ""}> ${esc(col)}</label>`;
      }
      html += "</div></div>";
    }
    html += "</details>";
  }
  box.innerHTML = html || "<p>選べる項目がありません。</p>";
}

function gather() {
  const out = {};
  document.querySelectorAll('#fields-list input[type="checkbox"]').forEach(cb => {
    if (!cb.checked) return;
    const {mode, sheet, col} = cb.dataset;
    if (!mode || !sheet || !col) return;
    ((out[mode] = out[mode] || {})[sheet] = out[mode][sheet] || []).push(col);
  });
  return out;
}

function openMode() {
  const open = document.querySelector("#fields-list details[open]");
  return open ? open.dataset.mode : null;
}

async function loadFields() {
  try {
    const d = await (await fetch("/api/fields")).json();
    CAT = d.catalog || {}; SEL = d.selected || {}; LABELS = d.labels || {};
    paintFields();
  } catch (e) {
    const box = $("fields-list");
    if (box) box.textContent = "項目の一覧を読み込めませんでした。";
  }
}

async function saveFields() {
  const btn = $("fields-save"); const st = $("fields-status");
  btn.disabled = true;
  try {
    const body = JSON.stringify({fields: gather()});
    const res = await fetch("/api/fields", {
      method: "POST", headers: {"Content-Type": "application/json"}, body});
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || "保存できませんでした");
    SEL = d.selected || {};
    const n = Object.values(SEL).reduce((a, m) =>
      a + Object.values(m).reduce((b, c) => b + (c || []).length, 0), 0);
    st.textContent = n ? `保存しました（${n}項目を選択）。次の抽出から反映されます。`
                       : "保存しました。すべて全項目に戻しました。";
    paintFields();
  } catch (e) {
    st.textContent = `保存できませんでした：${e.message}`;
  } finally {
    btn.disabled = false;
  }
}

function setAll(on) {
  const mode = openMode();
  const sel = mode ? `#fields-list details[data-mode="${CSS.escape(mode)}"] input` : "#fields-list input";
  document.querySelectorAll(sel).forEach(cb => { cb.checked = on; });
  $("fields-status").textContent = on
    ? "全選択しました。保存すると反映されます。"
    : "解除しました。保存するとそのモードは全項目に戻ります。";
}

// ── 途中から再開 ──────────────────────────────────────────────
async function loadResume() {
  const body = document.querySelector("#resume-table tbody");
  if (!body) return;
  try {
    const d = await (await fetch("/api/resume")).json();
    const items = d.items || [];
    if (!items.length) {
      body.innerHTML = '<tr><td colspan="5">途中で止まった抽出はありません。</td></tr>';
      return;
    }
    body.innerHTML = items.map(it => `<tr>
      <td>${esc(it.label || it.mode)}</td>
      <td>${Number(it.done || 0).toLocaleString()}銘柄</td>
      <td>${it.parts ? `${it.parts}本（${Number(it.rows || 0).toLocaleString()}行）` : "—"}</td>
      <td>${esc(it.updated || "")}</td>
      <td><button type="button" data-clear="${esc(it.mode)}">記録を消して最初から</button></td>
    </tr>`).join("");
  } catch (e) {
    body.innerHTML = '<tr><td colspan="5">読み込めませんでした。</td></tr>';
  }
}

async function clearResume(mode) {
  const st = $("resume-status");
  try {
    const res = await fetch(`/api/resume/clear/${encodeURIComponent(mode)}`, {method: "POST"});
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || "消せませんでした");
    st.textContent = `${mode} の記録を消しました。次は最初から取ります`
                   + "（保存済みのファイルはそのまま残ります）。";
    loadResume();
  } catch (e) {
    st.textContent = `消せませんでした：${e.message}`;
  }
}

document.addEventListener("DOMContentLoaded", () => {
  if ($("fields-list")) {
    loadFields();
    $("fields-save").addEventListener("click", saveFields);
    $("fields-all").addEventListener("click", () => setAll(true));
    $("fields-none").addEventListener("click", () => setAll(false));
  }
  if (document.querySelector("#resume-table")) {
    loadResume();
    document.querySelector("#resume-table").addEventListener("click", ev => {
      const mode = ev.target && ev.target.dataset ? ev.target.dataset.clear : null;
      if (mode) clearResume(mode);
    });
  }
});
})();
