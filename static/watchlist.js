/**
 * ウォッチリストの画面。登録銘柄の最新の数値を1枚の表にまとめて出す。
 * 値はサーバ側（core/screener.build_rows）が組み立てたものをそのまま並べる。
 */
(function () {
  "use strict";

  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? "" : s)
    .replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  if (!$("wl-result")) return;

  const status = $("wl-status");
  const say = (msg, bad) => {
    status.textContent = msg || "";
    status.style.color = bad ? "#ff8b8b" : "";
  };

  const COLS = [
    ["code", "コード"], ["name", "銘柄名"], ["close", "終値"], ["ret_1", "前日比%"],
    ["ret_5", "5日%"], ["vol_ratio", "出来高倍率"], ["rsi", "RSI"],
    ["bb_pct_b", "%B"], ["macd_hist", "MACD"], ["margin_ratio", "信用倍率"],
    ["per", "PER"], ["pbr", "PBR"], ["note", "覚書"],
  ];

  /** 前日比はプラスとマイナスで色を変えると、ひと目で分かる */
  function cell(key, value) {
    if (value == null) return "—";
    if (typeof value === "number") {
      const text = Number.isInteger(value) ? value.toLocaleString() : value.toFixed(2);
      if ((key === "ret_1" || key === "ret_5") && value !== 0) {
        return `<span style="color:${value > 0 ? "#6ee7a8" : "#ff8b8b"}">${
          value > 0 ? "+" : ""}${text}</span>`;
      }
      return text;
    }
    return esc(value);
  }

  function render(rows) {
    const out = $("wl-result");
    if (!rows.length) {
      out.innerHTML = "<p>まだ登録がありません。上の欄に証券コードを入れて追加してください。</p>";
      return;
    }
    const head = COLS.map(([, l]) => `<th>${esc(l)}</th>`).join("") + "<th>操作</th>";
    const trs = rows.map(r =>
      "<tr>" + COLS.map(([k]) => `<td>${cell(k, r[k])}</td>`).join("") +
      `<td><button type="button" data-del="${esc(r.code)}">外す</button></td></tr>`).join("");
    out.innerHTML = `<p>${rows.length} 銘柄</p>` +
      `<div class="table-wrap"><table><thead><tr>${head}</tr></thead><tbody>${trs}</tbody></table></div>`;
    out.querySelectorAll("[data-del]").forEach(b => {
      b.onclick = async () => {
        if (!confirm(`${b.dataset.del} をウォッチリストから外しますか？`)) return;
        await fetch("/api/watchlist/" + encodeURIComponent(b.dataset.del), { method: "DELETE" });
        load();
      };
    });
  }

  async function load() {
    try {
      const d = await (await fetch("/api/watchlist")).json();
      render(d.rows || []);
    } catch (e) {
      $("wl-result").innerHTML = "<p>読み込めませんでした</p>";
    }
  }

  $("wl-form").onsubmit = async (e) => {
    e.preventDefault();
    const codes = $("wl-codes").value.trim();
    if (!codes) return;
    say("追加しています…");
    try {
      const r = await fetch("/api/watchlist", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ codes, note: $("wl-note").value.trim() })
      });
      const d = await r.json();
      if (d.error) { say(d.error, true); return; }
      say(`${d.added.length} 銘柄を追加しました`);
      $("wl-codes").value = ""; $("wl-note").value = "";
      load();
    } catch (err) { say("通信できませんでした", true); }
  };

  load();
})();
