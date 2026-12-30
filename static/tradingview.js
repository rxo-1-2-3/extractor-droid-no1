/**
 * TradingView の取得内容を選ぶ画面（/tradingview）。
 * 選んだ内容は、変えるたびに /api/tradingview へ保存する。取るのは /api/start の tvall。
 */
(() => {
"use strict";

const $ = id => document.getElementById(id);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g,
  c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const num = n => Math.round(n).toLocaleString();

const D = JSON.parse($("tv-data").textContent);
const GENRES = D.genres, G = Object.fromEntries(GENRES.map(g => [g.id, g]));
const label = k => D.names[k][1], cat = k => D.cats[D.names[k][0]];
let S = {symbols: "", ...D.selected};                 // core/tvall.py の clean が返す形
let tab = GENRES[0].id, word = "";
let jobId = null, timer = null, logs = 0;

// ── 選んだ内容 ────────────────────────────────────────────────
const slot = () => S.custom[S.slot];
const picked = g => slot()[g] === "*" ? G[g].fields : slot()[g] || [];
function setPicked(g, set) {
  const keys = G[g].fields.filter(k => set.has(k));
  if (!keys.length) delete slot()[g];
  else slot()[g] = keys.length === G[g].fields.length ? "*" : keys;
}
const preset = () => D.presets.find(p => p.id === S.preset);
const everything = () => Object.fromEntries(GENRES.map(g => [g.id, g.fields]));
function plan() {
  if (S.view === "preset") return preset().fields;
  if (S.view === "genre") return Object.fromEntries(S.genres.map(g => [g, G[g].fields]));
  return Object.fromEntries(GENRES.filter(g => picked(g.id).length).map(g => [g.id, picked(g.id)]));
}
// 銘柄の数。株とファンドは、選んだ国で変わる
const rowsOf = (g, scope) => typeof G[g].rows === "number" ? G[g].rows : G[g].rows[scope];
const byCountry = g => typeof G[g].rows !== "number";
const count = g => num(rowsOf(g, S.scope)) + G[g].unit;
const place = g => byCountry(g) ? D.scopes[S.scope] : g === "option" ? "S&P500とナスダック100のとき" : "";
const total = () => GENRES.reduce((n, g) => n + rowsOf(g.id, S.scope), 0);
const counted = () => { const [y, m, d] = D.counted.split("-").map(Number); return `${y}年${m}月${d}日に数えた数`; };
const countNote = () => S.view === "custom"
  ? `${G[tab].label}：${count(tab)}${place(tab) ? `（${place(tab)}）` : ""}・全${num(G[tab].fields.length)}項目。${counted()}です。`
  : `10ジャンルの合計は ${num(total())}件です（株とファンドは${D.scopes[S.scope]}）。${counted()}で、上場や廃止で少しずつ変わります。`;
function estimate(p, scope) {
  let rows = 0, cells = 0, calls = 0;
  for (const [g, keys] of Object.entries(p)) {
    const n = rowsOf(g, scope);
    rows += n; cells += n * (keys.length + 5);
    calls += 1 + Math.ceil(n / D.rows_per_call) * Math.ceil((keys.length + 2) / D.fields_per_call);
  }
  return {rows, cells, sec: calls * D.seconds_per_call, zip: cells > D.xlsx_cells};
}
// 書いた銘柄。区切りと比べ方は core/tvfind.py の split・key と同じ
const words = () => [...new Set(S.symbols.split(/[,、，;；\n\t]+/).map(w => w.trim()).filter(Boolean))];
const key = w => w.normalize("NFKC").replace(/[\s/・]+/g, "").toUpperCase();
function describeWords(p, list) {
  const away = list.map(w => [w, D.aliases[key(w)]]).filter(([, home]) => home && !home.some(g => p[g]))
    .map(([w, home]) => `「${w}」は${home.map(g => G[g].label).join("か")}にあります。上でそのジャンルをオンにしてください。`);
  return `${Object.keys(p).map(g => G[g].label).join("・")}の中から、書いた${num(list.length)}銘柄（${list.join("、")}）だけを取ります。` + away.join("");
}
function describe(p, scope, list = []) {
  const e = estimate(p, scope), items = Object.values(p).reduce((n, k) => n + k.length, 0);
  if (!items) return "まだ何も選んでいません。";
  if (list.length) return describeWords(p, list);
  const time = e.sec < 60 ? "1分以内" : `約${num(e.sec / 60)}分`;
  return `${Object.keys(p).length}ジャンル・${num(items)}項目、約${num(e.rows)}行。${time}で、`
       + (e.zip ? `ジャンルごとのCSVをまとめたzipになります${e.cells > 2e7 ? "（とても大きく、Excelでは開けないものがあります）" : ""}。`
                : "エクセル1つになります。");
}

// ── 保存 ──────────────────────────────────────────────────────
let saving = null;
function save() {
  clearTimeout(saving);
  saving = setTimeout(push, 400);
}
async function push() {
  clearTimeout(saving); saving = null;
  try {
    const r = await fetch("/api/tradingview", {method: "POST", headers: {"Content-Type": "application/json"},
                                               body: JSON.stringify({selected: S})});
    if (!r.ok) throw new Error((await r.json()).error);
    say("");
  } catch (e) { say("選んだ内容を保存できませんでした。" + (e.message || "")); }
}
const say = t => { $("tv-msg").textContent = t; };
function changed() { paint(); save(); }

// ── 描く ──────────────────────────────────────────────────────
function paint() {
  document.querySelectorAll("[data-view]").forEach(b => b.setAttribute("aria-pressed", b.dataset.view === S.view));
  $("tv-panel").innerHTML = {preset: paintPreset, genre: paintGenre, custom: paintCustom}[S.view]();
  if (S.view === "custom") bindCustom();
  paintSum();
}
function paintSum() {
  const p = plan();
  $("tv-sum").textContent = describe(p, S.scope, words());
  $("tv-start").disabled = !!jobId || !Object.keys(p).length;
  $("tv-start-all").disabled = !!jobId;
  $("tv-option-box").hidden = !p.option;
}
const paintPreset = () => `<div class="tv-cards">` + D.presets.map(p =>
  `<button type="button" class="tv-card" data-preset="${p.id}" aria-pressed="${p.id === S.preset}">
     <strong>${esc(p.label)}</strong><span>${esc(p.note)}</span>
     <small>${GENRES.filter(g => p.fields[g.id]).map(g => esc(g.label)).join("・")}</small></button>`).join("") + `</div>`;
const paintGenre = () => `<div class="tv-cards">` + GENRES.map(g => {
  const on = S.genres.includes(g.id);
  return `<button type="button" class="tv-card" data-genre="${g.id}" aria-pressed="${on}">
     <strong>${esc(g.label)}</strong><span>${on ? "オン" : "オフ"}</span>
     <b>${count(g.id)}</b><small>${place(g.id) ? esc(place(g.id)) + "・" : ""}${num(g.fields.length)}項目</small></button>`;
}).join("") + `</div><p class="tv-count">${esc(countNote())}</p>`;

function paintCustom() {
  const have = new Set(picked(tab));
  const hit = k => !word || (label(k) + " " + k).toLowerCase().includes(word.toLowerCase());
  const groups = new Map();
  for (const k of G[tab].fields) if (hit(k)) (groups.get(cat(k)) || groups.set(cat(k), []).get(cat(k))).push(k);
  return `<div class="tv-slots" role="group" aria-label="カスタムの切換え">` + D.slots.map(s =>
      `<button type="button" data-slot="${s}" aria-pressed="${s === S.slot}">カスタム${s}</button>`).join("")
    + `<select id="tv-copy" aria-label="おすすめを写す"><option value="">おすすめを写す…</option>`
    + D.presets.map(p => `<option value="${p.id}">${esc(p.label)}</option>`).join("") + `</select></div>`
    + `<div class="tv-tabs" role="group" aria-label="ジャンル">` + GENRES.map(g =>
      `<button type="button" data-tab="${g.id}" aria-pressed="${g.id === tab}">${esc(g.label)} ${num(picked(g.id).length)}</button>`).join("") + `</div>`
    + `<p class="tv-count">${esc(countNote())}</p>`
    + `<div class="tv-tools"><input type="search" id="tv-word" placeholder="項目を探す（例 目標株価、RSI）" value="${esc(word)}">`
    + `<button type="button" data-some="on">${esc(G[tab].label)}を全部オン</button><button type="button" data-some="off">全部オフ</button></div>`
    + ([...groups].map(([name, keys]) => {
        const n = keys.filter(k => have.has(k)).length;
        return `<details class="tv-cat" data-cat="${esc(name)}"${word ? " open" : ""}><summary>
          <input type="checkbox" data-catbox aria-label="${esc(name)}を全部"${n === keys.length ? " checked" : ""}>${esc(name)}
          <span>${n} / ${keys.length}</span></summary><div class="tv-items"></div></details>`;
      }).join("") || `<p>当てはまる項目がありません。</p>`);
}
// 項目は1ジャンルで1,000を超えるので、開いた分類だけ描く
function fill(box) {
  const area = box.querySelector(".tv-items");
  if (area.childElementCount) return;
  const have = new Set(picked(tab));
  area.innerHTML = keysOf(box).map(k => `<label class="tv-item"><input type="checkbox" value="${esc(k)}"${have.has(k) ? " checked" : ""}>
    <span>${esc(label(k))}<small>${esc(k)}</small></span></label>`).join("");
}
const keysOf = box => G[tab].fields.filter(k => cat(k) === box.dataset.cat
  && (!word || (label(k) + " " + k).toLowerCase().includes(word.toLowerCase())));
function refresh(box) {
  const have = new Set(picked(tab)), keys = keysOf(box), n = keys.filter(k => have.has(k)).length;
  const c = box.querySelector("[data-catbox]");
  c.checked = n === keys.length; c.indeterminate = n > 0 && n < keys.length;
  box.querySelector("summary span").textContent = `${n} / ${keys.length}`;
  const t = document.querySelector(`[data-tab="${tab}"]`);
  t.textContent = `${G[tab].label} ${num(picked(tab).length)}`;
}
function toggle(keys, on) {
  const have = new Set(picked(tab));
  keys.forEach(k => on ? have.add(k) : have.delete(k));
  setPicked(tab, have); paintSum(); save();
}
function bindCustom() {
  document.querySelectorAll(".tv-cat").forEach(box => {
    refresh(box);
    if (box.open) fill(box);
    box.addEventListener("toggle", () => { if (box.open) fill(box); });
    const all = box.querySelector("[data-catbox]");
    all.addEventListener("click", e => e.stopPropagation());
    all.addEventListener("change", () => {
      toggle(keysOf(box), all.checked);
      box.querySelectorAll(".tv-items input").forEach(i => { i.checked = all.checked; });
      refresh(box);
    });
    box.querySelector(".tv-items").addEventListener("change", e => { toggle([e.target.value], e.target.checked); refresh(box); });
  });
  $("tv-word").addEventListener("input", e => {
    if (e.isComposing) return;
    search(e.target);
  });
  $("tv-word").addEventListener("compositionend", e => search(e.target));
  $("tv-copy").addEventListener("change", e => {
    const p = D.presets.find(x => x.id === e.target.value);
    if (!p) return;
    S.custom[S.slot] = {};
    for (const [g, keys] of Object.entries(p.fields)) setPicked(g, new Set(keys));
    tab = GENRES.find(g => p.fields[g.id]).id; changed();
  });
}
function search(input) {
  word = input.value.trim(); const at = input.selectionStart;
  paint(); $("tv-word").focus(); $("tv-word").setSelectionRange(at, at);
}

$("tv-panel").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  const d = b.dataset;
  if (d.preset) S.preset = d.preset;
  else if (d.genre) S.genres = S.genres.includes(d.genre) ? S.genres.filter(g => g !== d.genre) : [...S.genres, d.genre];
  else if (d.slot) S.slot = d.slot;
  else if (d.tab) { tab = d.tab; paint(); return; }
  else if (d.some) setPicked(tab, new Set(d.some === "on" ? G[tab].fields : []));
  else return;
  changed();
});
document.querySelectorAll("[data-view]").forEach(b => { b.onclick = () => { S.view = b.dataset.view; changed(); }; });
// 一括オン・オフ：カスタムなら今のカスタムの全項目、それ以外はジャンル全部
function all(on) {
  if (S.view === "custom") S.custom[S.slot] = on ? Object.fromEntries(GENRES.map(g => [g.id, "*"])) : {};
  else { S.view = "genre"; S.genres = on ? GENRES.map(g => g.id) : []; }
  changed();
}
$("tv-all-on").onclick = () => all(true);
$("tv-all-off").onclick = () => all(false);
$("tv-scope").innerHTML = Object.entries(D.scopes).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
$("tv-scope").value = S.scope;
$("tv-scope").onchange = e => { S.scope = e.target.value; changed(); };
$("tv-symbols").value = S.symbols;
$("tv-symbols").oninput = e => { S.symbols = e.target.value; paintSum(); save(); };
$("tv-options").value = S.options;
$("tv-options").onchange = e => { S.options = e.target.value; save(); };

// ── 抽出 ──────────────────────────────────────────────────────
async function start(sel) {
  $("tv-confirm").hidden = true; say("");
  if (saving) await push();
  try {
    const r = await fetch("/api/start", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({mode: "tvall", options: {tvall_enabled: true, tvall_select: sel}})});
    const d = await r.json();
    if (d.error) { say(d.error); return; }
    watch(d.job_id);
  } catch { say("始められませんでした。ツールが動いているか確かめてください。"); }
}
$("tv-start").onclick = () => start(S);
$("tv-start-all").onclick = () => {
  const box = $("tv-confirm"), p = everything();
  box.innerHTML = [["japan", "株とファンドは日本だけ"], ["world", "全ての国"]].map(([k, t]) =>
    `<p><button type="button" data-go="${k}">${t}で始める</button><br>${esc(describe(p, k))}</p>`).join("")
    + (words().length ? `<p>書いた銘柄だけに絞らず、全部の銘柄を取ります。</p>` : "")
    + `<p><button type="button" data-go="">やめる</button></p>`;
  box.hidden = false;
};
$("tv-confirm").addEventListener("click", e => {
  const go = e.target.dataset.go;
  if (go) start({...S, view: "all", scope: go, symbols: ""});
  else if (go === "") $("tv-confirm").hidden = true;
});
$("tv-stop").onclick = () => { if (jobId) fetch(`/api/stop/${jobId}`, {method: "POST"}); $("tv-stop").disabled = true; };

function watch(id) {
  jobId = id; logs = 0; $("tv-log").textContent = "";
  $("tv-progress").hidden = false; $("tv-file").hidden = true;
  $("tv-stop").hidden = false; $("tv-stop").disabled = false;
  paintSum(); clearInterval(timer); timer = setInterval(poll, 1000); poll();
}
let busy = false;
async function poll() {
  if (busy) return;
  busy = true;
  let s;
  try { s = await (await fetch(`/api/status/${jobId}?log_offset=${logs}`)).json(); } catch { return; } finally { busy = false; }
  if (s.logs && s.logs.length) {
    $("tv-log").append(s.logs.map(l => `[${l.t}] ${l.msg}\n`).join(""));
    logs += s.logs.length; $("tv-log").scrollTop = $("tv-log").scrollHeight;
  }
  const live = ["queued", "running", "stopping"].includes(s.state);
  $("tv-bar").max = s.total || 1; $("tv-bar").value = live ? s.done || 0 : s.total || 1;
  $("tv-now").textContent = live
    ? `${s.done >= s.total ? "ファイルを書いています" : "取得中 " + (s.current || "")}　${num(s.rows || 0)}行`
    : ({done: "完了", partial: "一部だけ取れました", error: "取れませんでした", blocked: "アクセス制限で止めました"}[s.state] || "終わりました")
      + `　${num(s.rows || 0)}行`;
  if (live) return;
  clearInterval(timer); $("tv-stop").hidden = true;
  if (s.file) { $("tv-file").href = `/api/download/${jobId}`; $("tv-file").hidden = false; }
  jobId = null; paintSum();
}

paint();
fetch("/api/jobs/active", {cache: "no-store"}).then(r => r.json()).then(async d => {
  if (!d.job_id) return;
  const s = await (await fetch(`/api/status/${d.job_id}`)).json();
  if (s.mode === "tvall") watch(d.job_id);
}).catch(() => {});
})();
