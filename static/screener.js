/**
 * 銘柄スクリーナーの画面。
 * 条件の行を足す／消す／プリセットを入れる／絞り込んで表に出す。
 * 判定はサーバ側（core/screener.py）が行う。
 */
(function () {
  "use strict";

  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? "" : s)
    .replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

  const cfgEl = $("screenerFields");
  const table = $("cond-table");
  if (!cfgEl || !table) return;

  let FIELDS;
  try { FIELDS = JSON.parse(cfgEl.textContent); } catch (e) { return; }

  const body = table.querySelector("tbody");
  const tpl = $("cond-row");
  const status = $("screener-status");
  const say = (msg, bad) => {
    status.textContent = msg || "";
    status.style.color = bad ? "#ff8b8b" : "";
  };

  // 項目の一覧（数値・文字列・クロスをまとめて1つのプルダウンに）
  const ALL = [
    ...FIELDS.numeric.map(f => ({ ...f, kind: "numeric" })),
    ...FIELDS.text.map(f => ({ ...f, kind: "text" })),
    ...FIELDS.cross.map(f => ({ ...f, kind: "cross" })),
  ];
  const byKey = Object.fromEntries(ALL.map(f => [f.key, f]));

  /** 項目の種類に合う演算子だけ出す */
  function opsFor(kind) {
    if (kind === "text") return ["contains", "==", "!="];
    if (kind === "cross") return ["==", "!="];
    return [">", ">=", "<", "<=", "==", "!="];
  }

  function addRow(cond) {
    const row = tpl.content.firstElementChild.cloneNode(true);
    const fieldSel = row.querySelector('[data-c="field"]');
    const opSel = row.querySelector('[data-c="op"]');
    const valInput = row.querySelector('[data-c="value"]');

    ALL.forEach(f => {
      const o = document.createElement("option");
      o.value = f.key; o.textContent = f.label;
      o.title = f.help || "";
      fieldSel.appendChild(o);
    });

    const syncOps = () => {
      const f = byKey[fieldSel.value] || { kind: "numeric" };
      const keep = opSel.value;
      opSel.innerHTML = "";
      opsFor(f.kind).forEach(op => {
        const o = document.createElement("option");
        o.value = op; o.textContent = FIELDS.ops[op] || op;
        opSel.appendChild(o);
      });
      if ([...opSel.options].some(o => o.value === keep)) opSel.value = keep;
      valInput.placeholder = f.kind === "cross" ? "golden または dead"
                           : f.kind === "text" ? "例 プライム" : "例 30";
      valInput.title = f.help || "";
    };
    fieldSel.onchange = syncOps;
    syncOps();

    if (cond) {
      fieldSel.value = cond.field; syncOps();
      opSel.value = cond.op;
      valInput.value = cond.value;
    }
    row.querySelector('[data-act="remove"]').onclick = () => row.remove();
    body.appendChild(row);
  }

  function collect() {
    return [...body.querySelectorAll("tr")].map(row => ({
      field: row.querySelector('[data-c="field"]').value,
      op: row.querySelector('[data-c="op"]').value,
      value: row.querySelector('[data-c="value"]').value.trim(),
    })).filter(c => c.value !== "");
  }

  // 結果の表に出す列（左から）
  const COLS = [
    ["code", "コード"], ["name", "銘柄名"], ["market", "市場"], ["sector33", "業種"],
    ["close", "終値"], ["ret_1", "前日比%"], ["vol_ratio", "出来高倍率"],
    ["rsi", "RSI"], ["bb_pct_b", "%B"], ["macd_hist", "MACD"],
    ["margin_ratio", "信用倍率"], ["per", "PER"], ["pbr", "PBR"],
  ];

  function render(data) {
    const out = $("screener-result");
    if (!data.rows.length) {
      out.innerHTML = `<p>条件に合う銘柄はありませんでした（${data.scanned}銘柄を調べました）。</p>`;
      return;
    }
    const head = COLS.map(([, label]) => `<th>${esc(label)}</th>`).join("");
    const rows = data.rows.map(r => "<tr>" + COLS.map(([key]) => {
      let v = r[key];
      if (typeof v === "number") v = Number.isInteger(v) ? v.toLocaleString() : v.toFixed(2);
      return `<td>${esc(v == null ? "—" : v)}</td>`;
    }).join("") + "</tr>").join("");
    out.innerHTML =
      `<p><b>${data.total}</b> 銘柄が一致（${data.scanned}銘柄を判定${
        data.total > data.rows.length ? `／先頭${data.rows.length}件を表示` : ""}）</p>` +
      `<div class="table-wrap"><table><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  async function run() {
    const conditions = collect();
    if (!conditions.length) { say("条件を1つ以上入れてください", true); return; }
    say("絞り込んでいます…");
    try {
      const r = await fetch("/api/screener/run", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conditions })
      });
      const d = await r.json();
      if (d.error) { say(d.error, true); return; }
      say("");
      render(d);
    } catch (e) {
      say("通信できませんでした", true);
    }
  }

  $("cond-add").onclick = () => addRow();
  $("cond-clear").onclick = () => { body.innerHTML = ""; say(""); };
  $("cond-run").onclick = run;

  // プリセットのボタン
  fetch("/api/screener/fields").then(r => r.json()).then(d => {
    const box = $("presets");
    Object.entries(d.presets || {}).forEach(([name, conds]) => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = name;
      b.onclick = () => { body.innerHTML = ""; conds.forEach(addRow); run(); };
      box.appendChild(b);
    });
  }).catch(() => {});

  addRow();   // 最初の1行
})();
