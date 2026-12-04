/**
 * ニュースの表示。
 *   ・ヘッダー下のティッカー（JPXの新着＋ティッカー指定のRSS）
 *   ・本文の上／下に出す一覧
 *   ・画面右下に小さく出す枠
 * 出す場所は設定ページの「RSSの追加と表示場所」で決める。
 * 設定は #newsConfig（JSON）から読む。
 */
(function () {
  "use strict";

  const cfgEl = document.getElementById("newsConfig");
  if (!cfgEl) return;
  let cfg;
  try { cfg = JSON.parse(cfgEl.textContent || "{}"); } catch (e) { return; }

  const esc = s => String(s == null ? "" : s)
    .replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  /** RSSを1本取ってくる。失敗しても画面は止めない。 */
  async function fetchFeed(url, limit) {
    const q = new URLSearchParams({ url, limit: String(limit || 10) });
    const r = await fetch("/api/feeds/fetch?" + q);
    const j = await r.json();
    if (j.error) throw new Error(j.error);
    return j.items || [];
  }

  /* ── ヘッダー下のティッカー ─────────────────────────────── */
  const track = document.getElementById("newsTickerTrack");
  if (track) {
    const render = items => {
      if (!items.length) { track.textContent = "（新着はありません）"; return; }
      const html = items.map(it => {
        const d = it.date ? `<span class="sep">${esc(it.date)}</span> ` : "";
        const src = it.source ? `<span class="sep">[${esc(it.source)}]</span> ` : "";
        const t = esc(it.title);
        return it.url
          ? `${d}${src}<a href="${esc(it.url)}" target="_blank" rel="noopener">${t}</a>`
          : `${d}${src}<span>${t}</span>`;
      }).join(' <span class="sep">｜</span> ');
      // 同じ内容を2つ並べて、端まで流れたら途切れずに繋がるようにする
      track.innerHTML = `<span>${html}</span><span style="padding-left:3em">${html}</span>`;
    };

    const load = async () => {
      const items = [];
      if (cfg.jpx !== false) {
        try {
          const r = await fetch("/api/watch/latest");
          const j = await r.json();
          (j.items || []).forEach(it => items.push({ ...it, source: "JPX" }));
        } catch (e) { /* JPXが取れなくても追加RSSは出す */ }
      }
      for (const feed of cfg.tickerFeeds || []) {
        try {
          const got = await fetchFeed(feed.url, feed.limit);
          got.forEach(it => items.push({ ...it, source: feed.name }));
        } catch (e) { /* 1本こけても他は続ける */ }
      }
      render(items);
    };
    load();
    setInterval(load, 5 * 60 * 1000);
  }

  /* ── 本文の上／下に出す一覧 ─────────────────────────────── */
  document.querySelectorAll("[data-feed-list]").forEach(box => {
    let feed;
    try { feed = JSON.parse(box.dataset.feedList); } catch (e) { return; }
    fetchFeed(feed.url, feed.limit).then(items => {
      if (!items.length) { box.querySelector("ul").innerHTML = "<li>新着はありません</li>"; return; }
      box.querySelector("ul").innerHTML = items.map(it =>
        `<li>${it.date ? `<time>${esc(it.date)}</time>` : ""}` +
        (it.url ? `<a href="${esc(it.url)}" target="_blank" rel="noopener">${esc(it.title)}</a>`
                : esc(it.title)) + "</li>").join("");
    }).catch(err => {
      box.querySelector("ul").innerHTML = `<li>取得できませんでした（${esc(err.message)}）</li>`;
    });
  });

  /* ── 画面右下の枠 ───────────────────────────────────── */
  const corner = document.getElementById("feedCorner");
  if (corner) {
    const close = corner.querySelector(".feed-corner__close");
    if (close) close.onclick = () => { corner.remove(); };
    corner.querySelectorAll("[data-feed-corner]").forEach(box => {
      let feed;
      try { feed = JSON.parse(box.dataset.feedCorner); } catch (e) { return; }
      fetchFeed(feed.url, feed.limit).then(items => {
        box.querySelector("ul").innerHTML = items.length
          ? items.map(it => `<li>${it.url
              ? `<a href="${esc(it.url)}" target="_blank" rel="noopener">${esc(it.title)}</a>`
              : esc(it.title)}</li>`).join("")
          : "<li>新着はありません</li>";
      }).catch(() => { box.querySelector("ul").innerHTML = "<li>取得できませんでした</li>"; });
    });
  }
})();
