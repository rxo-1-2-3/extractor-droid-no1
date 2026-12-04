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

  document.getElementById("feed-save").onclick = async () => {
    say("保存しています…");
    try {
      const r = await fetch("/api/settings", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ custom_feeds: collect() })
      });
      const d = await r.json();
      if (d.error) { say(d.error, true); return; }
      say("保存しました。ページを開き直すと表示に反映されます。");
    } catch (err) {
      say("保存できませんでした", true);
    }
  };

  // 保存済みの設定を読み込んで並べる
  fetch("/api/settings").then(r => r.json()).then(d => {
    const feeds = (d.settings && d.settings.custom_feeds) || [];
    feeds.forEach(addRow);
    if (!feeds.length) addRow();        // 空なら入力しやすいよう1行出しておく
  }).catch(() => { addRow(); });
})();
