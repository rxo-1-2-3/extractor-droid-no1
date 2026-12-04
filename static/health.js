/**
 * データの健康診断の画面。
 * 止まっている銘柄・抜けの多い銘柄を出し、その場で取り直す。
 */
(function () {
  "use strict";

  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? "" : s)
    .replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  if (!$("hl-form")) return;

  const say = (el, msg, bad) => {
    const n = $(el);
    n.textContent = msg || "";
    n.style.color = bad ? "#ff8b8b" : "";
  };

  /** 件数を大きく出す小さなカード */
  function card(label, value, color) {
    return `<div style="flex:1 1 9rem;padding:12px 14px;border:1px solid #2c415a;
      border-radius:.6rem;background:#101c2b">
      <div style="font-size:12px;color:#b5c6d7">${esc(label)}</div>
      <div style="font-size:26px;font-weight:700;color:${color}">${value.toLocaleString()}</div>
    </div>`;
  }

  async function diagnose() {
    say("hl-status", "調べています…");
    try {
      const d = await (await fetch("/api/health/overview?stale_days=" + $("hl-days").value)).json();
      say("hl-status", "");

      $("hl-summary").innerHTML =
        `<p>いま入っているはずの最新営業日は <b>${esc(d.expected_date)}</b>。` +
        ` <b>${esc(d.cutoff)}</b> より前で止まっていれば「止まっている」とみなします。</p>` +
        `<div style="display:flex;gap:10px;flex-wrap:wrap;margin:10px 0">` +
        card("登録銘柄", d.total, "#e4edf7") +
        card("最新まである", d.fresh, "#6ee7a8") +
        card("止まっている", d.stale, d.stale ? "#f0c674" : "#6ee7a8") +
        card("データが無い", d.missing, d.missing ? "#ff8b8b" : "#6ee7a8") +
        `</div>`;

      const box = $("hl-stopped-box");
      if (d.stopped_on && d.stopped_on.length) {
        box.hidden = false;
        $("hl-stopped").innerHTML =
          '<div class="table-wrap"><table><thead><tr><th>最後に取れた日</th><th>銘柄数</th></tr></thead><tbody>' +
          d.stopped_on.map(s => `<tr><td>${esc(s.date)}</td><td>${s.count.toLocaleString()}</td></tr>`).join("") +
          "</tbody></table></div>";
      } else { box.hidden = true; }

      $("hl-refill-box").hidden = !(d.stale || d.missing);
    } catch (e) {
      say("hl-status", "調べられませんでした", true);
    }
  }

  async function gaps() {
    const out = $("hl-gaps");
    out.innerHTML = "<p>調べています…</p>";
    try {
      const d = await (await fetch("/api/health/gaps?table=" + $("hl-table").value)).json();
      if (d.error) { out.innerHTML = `<p>${esc(d.error)}</p>`; return; }
      if (!d.rows.length) { out.innerHTML = "<p>目立つ抜けはありませんでした。</p>"; return; }
      out.innerHTML = `<p>抜けのある銘柄 <b>${d.total}</b> 件（多い順に ${d.rows.length} 件を表示）</p>` +
        '<div class="table-wrap"><table><thead><tr><th>コード</th><th>期間</th>' +
        "<th>件数</th><th>営業日</th><th>抜け</th><th>充足率</th></tr></thead><tbody>" +
        d.rows.map(r => `<tr><td>${esc(r.code)}</td>` +
          `<td>${esc(r.first)} 〜 ${esc(r.last)}</td>` +
          `<td>${r.rows.toLocaleString()}</td><td>${r.weekdays.toLocaleString()}</td>` +
          `<td>${r.missing.toLocaleString()}</td>` +
          `<td>${r.rate == null ? "—" : r.rate + "%"}</td></tr>`).join("") +
        "</tbody></table></div>";
    } catch (e) { out.innerHTML = "<p>調べられませんでした</p>"; }
  }

  $("hl-form").onsubmit = e => { e.preventDefault(); diagnose(); };
  $("hl-gap-form").onsubmit = e => { e.preventDefault(); gaps(); };

  $("hl-refill").onclick = async () => {
    if (!confirm("止まっている銘柄を取り直します。\n通信が発生します。続けますか？")) return;
    say("hl-refill-status", "始めています…");
    try {
      const r = await fetch("/api/health/refill", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          stale_days: Number($("hl-days").value) || 3,
          include_missing: $("hl-include-missing").checked
        })
      });
      const d = await r.json();
      if (d.error) { say("hl-refill-status", d.error, true); return; }
      say("hl-refill-status",
          `取り直しを始めました（ジョブ ${d.job_id || ""}）。進みぐあいは統合ポータルで見られます。`);
    } catch (e) { say("hl-refill-status", "始められませんでした", true); }
  };

  diagnose();
})();
