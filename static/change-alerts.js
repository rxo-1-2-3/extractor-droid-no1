/**
 * 設定ページの「値の変化で知らせる」。
 * 条件の行を足す／消す／いま確かめる／保存する。判定はサーバ側。
 */
(function () {
  "use strict";

  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? "" : s)
    .replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

  const table = $("ca-table"), tpl = $("ca-row");
  if (!table || !tpl) return;

  const body = table.querySelector("tbody");
  const say = (msg, bad) => {
    const n = $("ca-status");
    n.textContent = msg || "";
    n.style.color = bad ? "#ff8b8b" : "";
  };

  let AVAILABLE = [];

  function addRow(saved) {
    const row = tpl.content.firstElementChild.cloneNode(true);
    const sel = row.querySelector('[data-a="rule"]');
    const val = row.querySelector('[data-a="value"]');

    AVAILABLE.forEach(r => {
      const o = document.createElement("option");
      o.value = r.key; o.textContent = r.label; o.title = r.help || "";
      sel.appendChild(o);
    });

    const sync = () => {
      const r = AVAILABLE.find(x => x.key === sel.value);
      if (!r) return;
      val.title = r.help || "";
      if (r.default === null) {           // クロス判定はしきい値を使わない
        val.value = ""; val.disabled = true; val.placeholder = "—";
      } else {
        val.disabled = false;
        if (val.value === "") val.value = r.default;
      }
    };
    sel.onchange = () => { val.value = ""; sync(); };
    sync();

    if (saved) {
      sel.value = saved.rule;
      sync();
      if (saved.value !== null && saved.value !== undefined) val.value = saved.value;
      row.querySelector('[data-a="enabled"]').checked = saved.enabled !== false;
    }
    row.querySelector('[data-act="remove"]').onclick = () => row.remove();
    body.appendChild(row);
  }

  function collect() {
    return [...body.querySelectorAll("tr")].map(row => {
      const val = row.querySelector('[data-a="value"]');
      return {
        rule: row.querySelector('[data-a="rule"]').value,
        value: val.disabled || val.value === "" ? null : Number(val.value),
        enabled: row.querySelector('[data-a="enabled"]').checked,
      };
    });
  }

  $("ca-add").onclick = () => addRow();

  $("ca-save").onclick = async () => {
    say("保存しています…");
    try {
      const r = await fetch("/api/settings", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ change_alert_rules: collect() })
      });
      const d = await r.json();
      if (d.error) { say(d.error, true); return; }
      say("保存しました。");
    } catch (e) { say("保存できませんでした", true); }
  };

  $("ca-check").onclick = async () => {
    say("調べています…");
    $("ca-result").innerHTML = "";
    try {
      const r = await fetch("/api/change-alerts/check", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rules: collect() })
      });
      const d = await r.json();
      if (d.error) { say(d.error, true); return; }
      say("");
      if (!d.results.length) {
        $("ca-result").innerHTML = "<p>いま該当する銘柄はありません。</p>";
        return;
      }
      $("ca-result").innerHTML = `<p>合計 <b>${d.total}</b> 件が該当しました。</p>` +
        d.results.map(res => {
          const rows = res.hits.map(h => `<tr><td>${esc(h.code)}</td>` +
            `<td>${esc(h.name || "—")}</td>` +
            `<td>${typeof h.value === "number" ? h.value.toFixed(2) : esc(h.value)}</td></tr>`).join("");
          return `<h3>${esc(res.label)}（${res.n}件${res.n > res.hits.length
            ? `／上位${res.hits.length}件を表示` : ""}）</h3>` +
            `<div class="table-wrap"><table><thead><tr><th>コード</th><th>銘柄名</th>` +
            `<th>値</th></tr></thead><tbody>${rows}</tbody></table></div>`;
        }).join("");
    } catch (e) { say("通信できませんでした", true); }
  };

  // 使える条件と保存済みの設定を読み込む
  fetch("/api/change-alerts/rules").then(r => r.json()).then(d => {
    AVAILABLE = d.rules || [];
    (d.saved || []).forEach(addRow);
    if (!(d.saved || []).length) addRow();
  }).catch(() => {});
})();
