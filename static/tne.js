/**
 * 設定ページの「受け渡しフォルダ（T_N_E）」。
 * 場所とフォルダの有無を見せ、「フォルダを作る」で T_N_E と 抽出ロイド君in・抽出ロイド君out を作る。
 */
(function () {
  "use strict";

  const $ = id => document.getElementById(id);
  const status = $("tne-status");
  if (!status) return;
  const list = $("tne-folders");
  const esc = s => String(s == null ? "" : s)
    .replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  const say = (msg, bad) => {
    status.textContent = msg || "";
    status.style.color = bad ? "#ff8b8b" : "";
  };

  async function load() {
    try {
      const r = await fetch("/api/tne/status");
      const s = await r.json();
      const onoff = s.enabled ? "取得のたびにコピーします" : "コピーはオフです（設定でオンにできます）";
      say(`場所：${s.root}（${s.exists ? "あります" : "まだありません"}）／${onoff}`);
      const rows = Object.entries(s.folders || {}).map(([name, ok]) =>
        `<li><code>${esc(name)}</code>：${ok ? "あります" : "まだありません"}</li>`);
      if ((s.recent || []).length) {
        rows.push(`<li>最近の日付フォルダ：${s.recent.map(d => `<code>${esc(d)}</code>`).join("、")}</li>`);
      }
      list.innerHTML = rows.join("");
    } catch (e) {
      say("T_N_E の状態を読めませんでした：" + e, true);
    }
  }

  $("tne-setup").onclick = async () => {
    say("作っています…");
    try {
      const r = await fetch("/api/tne/setup", { method: "POST" });
      const s = await r.json();
      if (!r.ok || !s.ok) throw new Error(s.error || r.status);
      const made = (s.created || []).length;
      await load();
      say(made ? `${made}個のフォルダを作りました（${s.root}）` : `フォルダはそろっています（${s.root}）`);
    } catch (e) {
      say("フォルダを作れませんでした：" + e.message, true);
    }
  };

  load();
})();
