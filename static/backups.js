/**
 * 設定ページの「DBのバックアップと復元」。
 * 控えを取る／一覧する／戻す。戻すのは取り返しがつかないので2回確認する。
 */
(function () {
  "use strict";

  const $ = id => document.getElementById(id);
  const table = $("backup-table");
  if (!table) return;

  const body = table.querySelector("tbody");
  const status = $("backup-status");
  const say = (msg, bad) => {
    status.textContent = msg || "";
    status.style.color = bad ? "#ff8b8b" : "";
  };
  const esc = s => String(s == null ? "" : s)
    .replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  const mb = n => (n / 1048576).toFixed(1) + " MB";

  function render(list) {
    if (!list.length) {
      body.innerHTML = '<tr><td colspan="4">控えはまだありません</td></tr>';
      return;
    }
    body.innerHTML = list.map(b => `<tr>
      <td>${esc(b.at.replace("T", " "))}</td>
      <td>${mb(b.bytes)}</td>
      <td><code>${esc(b.name)}</code></td>
      <td><button type="button" data-restore="${esc(b.name)}">これに戻す</button></td>
    </tr>`).join("");
    body.querySelectorAll("[data-restore]").forEach(btn => {
      btn.onclick = () => restore(btn.dataset.restore);
    });
  }

  async function load() {
    try {
      const d = await (await fetch("/api/db/backups")).json();
      render(d.backups || []);
    } catch (e) {
      body.innerHTML = '<tr><td colspan="4">一覧を読めませんでした</td></tr>';
    }
  }

  async function restore(name) {
    // 今のDBが丸ごと入れ替わるので、必ず2回たずねる
    if (!confirm(`「${name}」の状態に戻します。\n` +
                 "いまのDBは入れ替わります（戻す直前の状態も自動で控えます）。\n続けますか？")) return;
    if (!confirm("もう一度確認します。本当に戻しますか？")) return;
    say("戻しています…");
    try {
      const r = await fetch("/api/db/restore", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, confirm: true })
      });
      const d = await r.json();
      if (d.error) { say(d.error, true); return; }
      say("戻しました。画面を開き直すと新しい中身になります。");
      render(d.backups || []);
    } catch (e) { say("通信できませんでした", true); }
  }

  $("backup-now").onclick = async () => {
    say("控えを取っています…");
    try {
      const d = await (await fetch("/api/db/backup", { method: "POST" })).json();
      if (d.error) { say(d.error, true); return; }
      say(`控えを取りました（${d.name}）`);
      render(d.backups || []);
    } catch (e) { say("通信できませんでした", true); }
  };
  $("backup-refresh").onclick = load;

  load();
})();
