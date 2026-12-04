/**
 * バックテストの画面。条件を組んで検証し、結果を読みやすく出す。
 * 計算はすべてサーバ側（core/backtest.py）。
 */
(function () {
  "use strict";

  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? "" : s)
    .replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

  const table = $("bt-table"), tpl = $("bt-row"), cfgEl = $("btFields");
  if (!table || !tpl || !cfgEl) return;

  let FIELDS = [];
  try { FIELDS = JSON.parse(cfgEl.textContent) || []; } catch (e) { return; }

  const body = table.querySelector("tbody");
  const say = (msg, bad) => {
    const n = $("bt-status");
    n.textContent = msg || "";
    n.style.color = bad ? "#ff8b8b" : "";
  };

  function addRow(cond) {
    const row = tpl.content.firstElementChild.cloneNode(true);
    const sel = row.querySelector('[data-b="field"]');
    FIELDS.forEach(f => {
      const o = document.createElement("option");
      o.value = f.key; o.textContent = f.label; o.title = f.help || "";
      sel.appendChild(o);
    });
    if (cond) {
      sel.value = cond.field;
      row.querySelector('[data-b="op"]').value = cond.op;
      row.querySelector('[data-b="value"]').value = cond.value;
    }
    row.querySelector('[data-act="remove"]').onclick = () => row.remove();
    body.appendChild(row);
  }

  function collect() {
    return [...body.querySelectorAll("tr")].map(r => ({
      field: r.querySelector('[data-b="field"]').value,
      op: r.querySelector('[data-b="op"]').value,
      value: r.querySelector('[data-b="value"]').value.trim(),
    })).filter(c => c.value !== "");
  }

  /** 数字を色付きで。プラスは緑、マイナスは赤 */
  function signed(v, suffix) {
    if (v == null) return "—";
    const color = v > 0 ? "#6ee7a8" : v < 0 ? "#ff8b8b" : "#e4edf7";
    return `<span style="color:${color}">${v > 0 ? "+" : ""}${v}${suffix || ""}</span>`;
  }

  function card(label, value, note) {
    return `<div style="flex:1 1 10rem;padding:12px 14px;border:1px solid #2c415a;
      border-radius:.6rem;background:#101c2b">
      <div style="font-size:12px;color:#b5c6d7">${esc(label)}</div>
      <div style="font-size:22px;font-weight:700">${value}</div>
      ${note ? `<div style="font-size:11px;color:#8b99ab">${esc(note)}</div>` : ""}
    </div>`;
  }

  function render(d) {
    const out = $("bt-result");
    if (d.message) {
      out.innerHTML = `<p>${esc(d.message)}（${d.scanned} 銘柄を調べました）</p>`;
      return;
    }
    const edge = d.edge;
    const verdict = edge == null ? ""
      : Math.abs(edge) < 0.2
        ? "全銘柄平均とほとんど差がありません。この条件には優位性が見当たりません。"
        : edge > 0
          ? "全銘柄平均を上回っています。ただし手数料は入っていません。"
          : "全銘柄平均を下回っています。";

    out.innerHTML =
      `<section class="box"><h2>結果</h2>` +
      `<div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px">` +
      card("取引回数", d.trades.toLocaleString(), `${d.scanned}銘柄・${d.hold}営業日保有`) +
      card("勝率", d.win_rate + "%") +
      card("平均損益", signed(d.avg_return, "%"), "1回あたり") +
      card("全銘柄平均", signed(d.baseline, "%"), "手当たりしだいに買った場合") +
      card("差（条件の価値）", signed(d.edge, "%")) +
      card("最大ドローダウン", signed(d.max_drawdown, "%"), "損益を積んだときの谷") +
      `</div>` +
      (verdict ? `<p><b>${esc(verdict)}</b></p>` : "") +
      `<p>中央値 ${signed(d.median_return, "%")} ／ 最良 ${signed(d.best, "%")}` +
      ` ／ 最悪 ${signed(d.worst, "%")} ／ 合計 ${signed(d.total_return, "%")}</p>` +
      `<p style="color:#b5c6d7;font-size:12px">${esc(d.note || "")}</p></section>` +

      (d.by_year && d.by_year.length ? `<section class="box"><h2>年別</h2>
        <p>どの年も同じように効いているかを見ます。1年だけ突出していれば、まぐれの可能性があります。</p>
        <div class="table-wrap"><table><thead><tr><th>年</th><th>取引</th><th>平均損益</th></tr></thead><tbody>` +
        d.by_year.map(y => `<tr><td>${esc(y.year)}</td><td>${y.trades}</td>` +
          `<td>${signed(y.avg, "%")}</td></tr>`).join("") +
        `</tbody></table></div></section>` : "") +

      (d.sample && d.sample.length ? `<section class="box"><h2>直近の取引（最大50件）</h2>
        <div class="table-wrap"><table><thead><tr><th>コード</th><th>シグナル日</th>
        <th>買い</th><th>手じまい</th><th>損益</th></tr></thead><tbody>` +
        d.sample.map(t => `<tr><td>${esc(t.code)}</td><td>${esc(t.signal_date)}</td>` +
          `<td>${esc(t.entry_date)} ${t.entry.toFixed(1)}</td>` +
          `<td>${esc(t.exit_date)} ${t.exit.toFixed(1)}</td>` +
          `<td>${signed(Number(t.ret.toFixed(2)), "%")}</td></tr>`).join("") +
        `</tbody></table></div></section>` : "");
  }

  $("bt-add").onclick = () => addRow();

  $("bt-form").onsubmit = async (e) => {
    e.preventDefault();
    const conditions = collect();
    if (!conditions.length) { say("条件を1つ以上入れてください", true); return; }
    say("検証しています…（銘柄数によっては少し待ちます）");
    $("bt-result").innerHTML = "";
    try {
      const r = await fetch("/api/backtest/run", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          conditions, hold: Number($("bt-hold").value) || 5,
          start: $("bt-start").value || null, end: $("bt-end").value || null,
          max_codes: Number($("bt-max").value) || 300,
        })
      });
      const d = await r.json();
      if (d.error) { say(d.error, true); return; }
      say("");
      render(d);
    } catch (err) { say("通信できませんでした", true); }
  };

  addRow({ field: "vol_ratio", op: ">=", value: "3" });
})();
