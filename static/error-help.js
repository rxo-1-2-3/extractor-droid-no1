/* 取れなかったファイルの詳しい中身と、代わりのファイル（/api/errors/detail）。
   一括抽出の画面（取得が終わったとき）と「取れなかった項目」の画面で使う。 */
const ErrorHelp = (() => {
  const css = `
.errhelp{margin:12px 0}
.errhelp .eh-item{margin:0 0 14px;padding:12px;border:1px solid rgba(245,158,11,.5);border-radius:10px}
.errhelp h3{margin:0 0 8px;font-size:15px}
.errhelp h4{margin:12px 0 4px;font-size:14px}
.errhelp dl{display:grid;grid-template-columns:max-content 1fr;gap:3px 12px;margin:0;font-size:13px}
.errhelp dt{opacity:.75}
.errhelp dd{margin:0;overflow-wrap:anywhere}
.errhelp .eh-wrap{overflow:auto;max-height:320px;margin-top:6px}
.errhelp table{width:100%;border-collapse:collapse;font-size:12.5px;text-align:left}
.errhelp th,.errhelp td{padding:4px 8px;border-bottom:1px solid rgba(255,255,255,.12);vertical-align:top}
.errhelp th{white-space:nowrap}
.errhelp td{min-width:6em;overflow-wrap:anywhere}
.errhelp summary{cursor:pointer;margin-top:8px}
.errhelp .eh-big{font-size:16px;font-weight:700;color:#10b981}
.errhelp .eh-none{opacity:.7}`;
  const el = (tag, text, cls) => {
    const n = document.createElement(tag);
    if(text !== undefined && text !== null) n.textContent = text;
    if(cls) n.className = cls;
    return n;
  };
  const link = url => {
    if(!/^https?:\/\/[^（]*$/i.test(url || "")) return document.createTextNode(url || "分かりません");
    const a = el("a", url); a.href = url; a.target = "_blank"; a.rel = "noopener";
    return a;
  };
  function facts(rows){
    const dl = el("dl");
    rows.forEach(([k, v]) => {
      const dd = el("dd");
      dd.append(v instanceof Node ? v : document.createTextNode(v));
      dl.append(el("dt", k), dd);
    });
    return dl;
  }
  function table(head, rows){
    const wrap = el("div", null, "eh-wrap"), t = el("table"), hr = el("tr"), tb = el("tbody");
    head.forEach(h => hr.append(el("th", h)));
    rows.forEach(r => { const tr = el("tr"); r.forEach(c => tr.append(el("td", c || "—"))); tb.append(tr); });
    const th = el("thead"); th.append(hr); t.append(th, tb); wrap.append(t);
    return wrap;
  }
  const OLD = "ファイル名とURLの日付は、前に確かめた日のものです。いまの日付のファイルは、サイトで開いてください";
  function alt(a, n){
    const box = document.createDocumentFragment();
    box.append(el("h4", `代わり${n}：${a.sheet}（${a.mode_label}）`));
    const col = el("span");
    col.append(el("span", `${a.percent}％`, "eh-big"), document.createTextNode(`（${a.total}列のうち${a.matched}列）`));
    const v = a.values, val = el("span");
    if(v) val.append(el("span", `${v.percent}％`, "eh-big"),
                     document.createTextNode(`（${v.day} に両方取れていた ${v.codes.toLocaleString()}銘柄で比べた）`));
    else val.append("まだ比べられません（同じ日に両方を取ったファイルが、手元にありません）");
    const rows = [["列がそろう割合", col], ["値が同じ割合", val],
                  ["ファイル名", a.file], ["サイト名", a.site], ["URL", link(a.url)]];
    if(a.missing.length) rows.push(["足りない列", a.missing.join("、")]);
    if(a.same_site) rows.push(["注意", "同じサイトのファイルです。サイトごと止まっているときは、これも取れません"]);
    if(a.old_date) rows.push(["注意", OLD]);
    if(a.note) rows.push(["注意", a.note]);
    box.append(facts(rows));
    const d = el("details");
    d.append(el("summary", "列ごとに見る"),
             table(["取れなかった列", "代わりの列", "代わりの中身の例", "値が同じ割合"],
                   a.columns.map(c => [c.name, c.alt || "ありません", c.alt_example,
                                       c.same === null || c.same === undefined ? "" : `${c.same}％`])));
    box.append(d);
    return box;
  }
  function item(x){
    const box = el("div", null, "eh-item");
    box.append(el("h3", `取れなかったもの：${x.sheet}`));
    const rows = [["ファイル名", x.file], ["サイト名", x.site], ["URL", link(x.url)],
                  ["エラー", x.reason || "理由は記録されていません"], ["日時", (x.at || "").replace("T", " ")]];
    if(x.old_date) rows.push(["注意", OLD]);
    if(x.codes_n) rows.push(["銘柄", `${x.codes.join("、")}${x.codes_n > x.codes.length ? " ほか" : ""}（${x.codes_n}銘柄）`]);
    box.append(facts(rows));
    if(x.columns.length){
      const d = el("details"); d.open = true;
      d.append(el("summary", `列と中身（${x.columns.length}列・${x.columns_from}）`),
               table(["列", "中身の例"], x.columns.map(c => [c.name, c.example])));
      box.append(d);
    }else box.append(el("p", "列の記録がありません。1回取れると、次から出ます。", "eh-none"));
    if(x.alternatives.length) x.alternatives.forEach((a, i) => box.append(alt(a, i + 1)));
    else box.append(el("p", "代わりになるファイルは見つかりませんでした。", "eh-none"));
    return box;
  }
  function paint(box, d, empty){
    if(!document.getElementById("errhelpCss")){
      const s = el("style", css); s.id = "errhelpCss"; document.head.append(s);
    }
    box.textContent = "";
    if(!d.items.length){ box.hidden = !empty; if(empty) box.append(el("p", empty)); return; }
    box.hidden = false;
    box.append(el("p", `取れなかったものが ${d.total}件あります。` +
                       (d.total > d.items.length ? `はじめの${d.items.length}件を出しています。` : "")));
    d.items.forEach(x => box.append(item(x)));
  }
  const get = async q => (await fetch("/api/errors/detail" + q)).json();
  let turn = 0;
  return {
    // 取得が終わった直後。記録のファイルが書き終わるまで、少し待って読み直す
    async job(box, id){
      const mine = ++turn;
      for(let i = 0; i < 8 && mine === turn; i++){
        try{
          const d = await get("?job=" + encodeURIComponent(id));
          if(mine !== turn) return;
          if(d.ready){ paint(box, d); return; }
        }catch(e){ console.warn("エラーの中身を読めません", e); }
        await new Promise(r => setTimeout(r, 1500));
      }
    },
    async recent(box){
      try{ paint(box, await get("?days=" + (box.dataset.days || 14)), "取れていないものはありません。"); }
      catch(e){ box.textContent = "読み込めませんでした。ページを開き直してください。"; }
    },
  };
})();
