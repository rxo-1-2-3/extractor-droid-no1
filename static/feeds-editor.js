/**
 * 設定ページの「RSSの追加と表示場所」。
 * 行を足す／消す／試す／まとめて保存する。保存先は設定の custom_feeds。
 */
(function () {
  "use strict";

  const table = document.getElementById("feeds-table");
  const tpl = document.getElementById("feed-row");
  if (!table || !tpl) return;

  const body = table.querySelector("tbody");
  const status = document.getElementById("feeds-status");
  const say = (msg, bad) => {
    if (!status) return;
    status.textContent = msg;
    status.style.color = bad ? "#ff8b8b" : "";
  };

  /** 1行つくる。値があれば入れておく。 */
  function addRow(feed) {
    const row = tpl.content.firstElementChild.cloneNode(true);
    const set = (name, value) => {
      const el = row.querySelector(`[data-f="${name}"]`);
      if (!el || value === undefined) return;
      if (el.type === "checkbox") el.checked = value !== false; else el.value = value;
    };
    if (feed) {
      set("name", feed.name); set("url", feed.url); set("page", feed.page);
      set("place", feed.place); set("limit", feed.limit); set("enabled", feed.enabled);
    }
    row.querySelector('[data-act="remove"]').onclick = () => { row.remove(); };
    row.querySelector('[data-act="test"]').onclick = async (e) => {
      const url = row.querySelector('[data-f="url"]').value.trim();
      if (!url) { say("先にURLを入れてください", true); return; }
      const btn = e.currentTarget;
      btn.disabled = true; say("読んでいます…");
      try {
        const r = await fetch("/api/feeds/test", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url })
        });
        const d = await r.json();
        if (d.error) { say(d.error, true); return; }
        const titles = (d.items || []).map(i => i.title).filter(Boolean).slice(0, 3);
        say(`読めました。最新: ${titles.join(" ／ ") || "（表題なし）"}`);
      } catch (err) {
        say("通信できませんでした", true);
      } finally { btn.disabled = false; }
    };
    body.appendChild(row);
    return row;
  }

  /** 画面の行を設定の形に直す。 */
  function collect() {
    return [...body.querySelectorAll("tr")].map(row => {
      const get = name => row.querySelector(`[data-f="${name}"]`);
      return {
        name: get("name").value.trim(),
        url: get("url").value.trim(),
        page: get("page").value,
        place: get("place").value,
        limit: Number(get("limit").value) || 10,
        enabled: get("enabled").checked
      };
    }).filter(f => f.url);
  }

  document.getElementById("feed-add").onclick = () => { addRow(); };

  /** URLが空のまま入力された行を拾う（黙って捨てると「追加できない」に見えるため） */
  function emptyUrlRows() {
    return [...body.querySelectorAll("tr")].filter(row => {
      const url = row.querySelector('[data-f="url"]').value.trim();
      const name = row.querySelector('[data-f="name"]').value.trim();
      return !url && name;
    }).length;
  }

  document.getElementById("feed-save").onclick = async (e) => {
    const btn = e.currentTarget;
    const feeds = collect();
    const blank = emptyUrlRows();
    if (blank) {
      say(`URLが空の行が ${blank} 件あります。RSSのURLを入れてください。`, true);
      return;
    }
    btn.disabled = true;
    say("保存しています…");
    try {
      const r = await fetch("/api/settings", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ custom_feeds: feeds })
      });
      const d = await r.json();
      if (d.error) { say(d.error, true); btn.disabled = false; return; }

      // 保存できても読めないURLだと画面に何も出ないので、ここで実際に読んで確かめる
      say("保存しました。読めるか確かめています…");
      const ng = [];
      for (const f of feeds.filter(f => f.enabled)) {
        try {
          const t = await fetch("/api/feeds/test", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url: f.url })
          });
          const td = await t.json();
          if (td.error || !(td.items || []).length) ng.push(f.name || f.url);
        } catch (err) { ng.push(f.name || f.url); }
      }
      if (ng.length) {
        say(`保存しましたが、次のRSSは読めませんでした: ${ng.join(" ／ ")}。`
            + "URLがRSS/Atomのものか確かめてください。", true);
        btn.disabled = false;
        return;
      }
      say("保存しました。表示に反映します…");
      setTimeout(() => location.reload(), 700);   // ヘッダーのRSS表示を作り直す
    } catch (err) {
      say("保存できませんでした", true);
      btn.disabled = false;
    }
  };

  // ── おすすめのRSS ────────────────────────────────────────────
  // 1クリックで行を足すだけ。保存は利用者が押す（勝手に増やさない）。
  const esc = v => String(v == null ? "" : v)
    .replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;",
                                 '"': "&quot;", "'": "&#39;" }[c]));

  function currentUrls() {
    return [...body.querySelectorAll('[data-f="url"]')]
      .map(el => el.value.trim().replace(/\/$/, "")).filter(Boolean);
  }

  function paintOsusume(items, boxId) {
    const box = document.getElementById(boxId || "feed-osusume-list");
    if (!box) return;
    if (!items.length) { box.textContent = "おすすめはありません。"; return; }
    const have = new Set(currentUrls());
    box.innerHTML = items.map((f, i) => {
      const added = f.added || have.has(String(f.url).replace(/\/$/, ""));
      return `<div class="osusume${added ? " is-added" : ""}">
        <div class="osusume__head">
          <b>${esc(f.osusume ? "★ " : "")}${esc(f.name)}</b>
          ${added ? '<span class="osusume__tag">追加済み</span>'
                  : `<button type="button" data-add="${i}">追加</button>`}
        </div>
        <div class="osusume__why">${esc(f.why)}</div>
        <div class="osusume__url">${esc(f.url)}</div>
      </div>`;
    }).join("");
    box.querySelectorAll("[data-add]").forEach(btn => {
      btn.onclick = () => {
        const f = items[Number(btn.dataset.add)];
        const blanks = emptyUrlRows();
        const row = blanks.length ? blanks[0] : addRow();
        const set = (n, v) => {
          const el = row.querySelector(`[data-f="${n}"]`);
          if (el) { if (el.type === "checkbox") el.checked = true; else el.value = v; }
        };
        set("name", f.name); set("url", f.url); set("page", f.page);
        set("place", f.place); set("limit", f.limit); set("enabled", true);
        say(`「${f.name}」を足しました。下の「RSSの設定を保存」を押すと反映されます。`);
        paintOsusume(items, box.id);
        row.scrollIntoView({ block: "center", behavior: "smooth" });
      };
    });
  }

  fetch("/api/feeds/recommended").then(r => r.json())
    .then(d => paintOsusume(d.items || []))
    .catch(() => {
      const box = document.getElementById("feed-osusume-list");
      if (box) box.textContent = "おすすめを読み込めませんでした。";
    });

  // 探索の結果（モード「RSSを探す」の出力ファイルから読む）
  fetch("/api/feeds/found").then(r => r.json()).then(d => {
    const box = document.getElementById("feed-found-list");
    if (!box) return;
    if (!d.ran) {
      box.innerHTML = '<p class="muted">まだ探していません。'
        + '抽出画面でモード「RSSを探す」を動かすと、ここに結果が出ます。</p>';
      return;
    }
    if (!(d.items || []).length) {
      box.innerHTML = `<p class="muted">${esc(d.at || "")} に ${Number(d.checked || 0)}組織を`
        + "調べましたが、読めるRSSは見つかりませんでした。</p>";
      return;
    }
    box.innerHTML = `<p class="muted">${esc(d.at || "")} の結果`
      + `（${Number(d.checked || 0)}組織を調べて ${d.items.length}件）</p>`
      + '<div id="feed-found-rows"></div>';
    paintOsusume(d.items, "feed-found-rows");
  }).catch(() => {
    const box = document.getElementById("feed-found-list");
    if (box) box.textContent = "探索の結果を読み込めませんでした。";
  });

  // 保存済みの設定を読み込んで並べる
  fetch("/api/settings").then(r => r.json()).then(d => {
    const feeds = (d.settings && d.settings.custom_feeds) || [];
    feeds.forEach(addRow);
    if (!feeds.length) addRow();        // 空なら入力しやすいよう1行出しておく
  }).catch(() => { addRow(); });
})();
