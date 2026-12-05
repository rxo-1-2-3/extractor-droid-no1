/**
 * RSS見張りの状態と記録。
 * 「動いているのか分からない」を解くのが目的なので、新着が無い回も出す。
 */
(function () {
  "use strict";

  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? "" : s)
    .replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  /** "2026-12-06T22:10:03" → "12-06 22:10" */
  function when(value) {
    const t = String(value || "").replace("T", " ");
    return t.length >= 16 ? t.slice(5, 16) : (t || "—");
  }

  function minutesSince(value) {
    const t = Date.parse(String(value || "").replace(" ", "T"));
    if (!Number.isFinite(t)) return null;
    return Math.max(0, Math.round((Date.now() - t) / 60000));
  }

  function renderState(d) {
    const box = $("wl-state");
    const last = d.last;
    const ago = last ? minutesSince(last.at) : null;
    const lines = [];

    if (!d.enabled) {
      lines.push('<p class="hint warn"><strong>見張りは止まっています。</strong>'
        + ' <a href="/settings">設定</a>の「通知・見張り」で'
        + '「JPXの更新を見張る」を入れると動き出します。</p>');
    } else if (!last) {
      lines.push('<p class="hint">見張りは<strong>有効</strong>ですが、まだ一度も見に行っていません。'
        + `最大 ${d.interval_min} 分で最初の確認が走ります。</p>`);
    } else {
      const fresh = ago !== null && ago <= d.interval_min * 2;
      lines.push(`<p class="hint${fresh ? "" : " warn"}">見張りは<strong>有効</strong>です。`
        + `最後に見たのは <strong>${esc(when(last.at))}</strong>`
        + (ago === null ? "" : `（${ago}分前）`)
        + `。${d.interval_min}分ごとに見ます。`
        + (fresh ? "" : " 予定より間があいています。アプリを起動したままか確認してください。")
        + "</p>");
    }
    lines.push(`<p>自動で取り直す: <strong>${d.autorun ? "する" : "しない（記録だけ）"}</strong>`
      + ` ／ 見ているRSS: ${d.feeds.length} 本`
      + ` ／ 間隔の下限: ${d.min_interval}分</p>`);
    lines.push('<p><button type="button" id="wl-now">いますぐ1回見る</button>'
      + ' <span id="wl-now-status"></span></p>');
    box.innerHTML = lines.join("");
    $("wl-now").onclick = checkNow;
  }

  function renderPending(rows) {
    const body = $("wl-pending");
    if (!rows.length) {
      body.innerHTML = '<tr><td colspan="4">取れていない更新はありません。</td></tr>';
      return;
    }
    body.innerHTML = rows.map(r => {
      const title = r.url
        ? `<a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.title)}</a>`
        : esc(r.title);
      const action = r.retryable
        ? `<button type="button" data-retry="${esc(r.key)}">取り直す</button>`
        : "—";
      return `<tr><td>${esc(when(r.seen_at))}</td>`
        + `<td>${title}<br><small>${esc(r.label || r.rule || "")}</small></td>`
        + `<td>${esc(r.why)}</td><td>${action}</td></tr>`;
    }).join("");
    body.querySelectorAll("[data-retry]").forEach(btn => {
      btn.onclick = () => retry(btn.dataset.retry, btn);
    });
  }

  async function retry(key, btn) {
    btn.disabled = true;
    const cell = btn.parentElement;
    try {
      const r = await fetch("/api/watch/retry", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key })
      });
      const d = await r.json();
      cell.textContent = d.error ? d.error : `開始しました（${d.mode}）`;
    } catch (err) {
      cell.textContent = "通信できませんでした";
    }
    setTimeout(load, 2500);
  }

  function renderRuns(runs) {
    const body = $("wl-runs");
    if (!runs.length) {
      body.innerHTML = '<tr><td colspan="6">まだ記録がありません。</td></tr>';
      return;
    }
    body.innerHTML = runs.map(r => {
      const result = r.error
        ? `<span style="color:#ff9b9b">失敗: ${esc(r.error)}</span>`
        : (r.new > 0 ? "新着あり" : "新着なし");
      return `<tr><td>${esc(when(r.at))}</td><td>${r.total ?? 0}</td>`
        + `<td>${r.hits ?? 0}</td><td>${r.new ?? 0}</td>`
        + `<td>${esc(r.fired || "—")}</td><td>${result}</td></tr>`;
    }).join("");
  }

  function renderHits(hits) {
    const body = $("wl-hits");
    if (!hits.length) {
      body.innerHTML = '<tr><td colspan="5">ルールに当たった更新はまだありません。</td></tr>';
      return;
    }
    body.innerHTML = hits.map(h => {
      const title = h.url
        ? `<a href="${esc(h.url)}" target="_blank" rel="noopener">${esc(h.title)}</a>`
        : esc(h.title);
      return `<tr><td>${esc(when(h.seen_at))}</td><td>${esc(h.date || "—")}</td>`
        + `<td>${title}</td><td>${esc(h.label || h.rule || "—")}</td>`
        + `<td>${esc(h.fired || "—")}</td></tr>`;
    }).join("");
  }

  async function load() {
    try {
      const d = await (await fetch("/api/watch/status")).json();
      renderState(d);
      const pend = await (await fetch("/api/watch/pending")).json();
      renderPending(pend.rows || []);
      renderRuns(d.runs || []);
      renderHits(d.hits || []);
    } catch (err) {
      $("wl-state").innerHTML = '<p class="hint warn">状態を読めませんでした。</p>';
    }
  }

  async function checkNow() {
    const btn = $("wl-now"), status = $("wl-now-status");
    btn.disabled = true;
    status.textContent = "見に行っています…（RSSごとに間隔をあけます）";
    try {
      const r = await fetch("/api/watch/check", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({})
      });
      const d = await r.json();
      status.textContent = d.error
        ? `失敗: ${d.error}`
        : `見ました。新着 ${(d.new || []).length} 件`;
    } catch (err) {
      status.textContent = "通信できませんでした";
    } finally {
      btn.disabled = false;
      load();
    }
  }

  load();
  setInterval(load, 60 * 1000);       // 開いたままでも状態が古くならないように
})();
