# -*- coding: utf-8 -*-
"""README.md から HTML版の取扱説明書を生成する（外部ライブラリ不要）。

使い方:  python tools/build_manual.py
出力:    docs/manual.html（README.md と常に同じ内容。手書き維持でズレない）

本体UIと同じ濃紺×金のデスクトップ風シェルに、## 見出しごとのサイドバー目次と
テーマ切替を付ける。Markdownは見出し/表/箇条書き/番号付き/コード/強調/水平線に対応した
最小パーサで変換する（jpcal.py 同様、依存を増やさない方針）。
"""
import html
import os
import re
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "README.md")
OUT = os.path.join(ROOT, "docs", "manual.html")
# サイト内ページ用の断片（共通ヘッダーの中に差し込む）
FRAGMENT = os.path.join(ROOT, "templates", "_manual_body.html")


def _inline(s):
    """行内装飾: `code` → <code>, **bold** → <b>, [t](u) → <a>。先にエスケープ。"""
    s = html.escape(s)
    s = re.sub(r"`([^`]+)`", lambda m: "<code>" + m.group(1) + "</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link, s)
    return s


def _link(m):
    """[t](u) → <a>。ページの中の見出しへのリンク（#…）は同じタブで飛ぶ。ほかは新しいタブで開く（KI-30）。"""
    text, url = m.group(1), m.group(2)
    if url.startswith("#"):
        return '<a href="%s">%s</a>' % (url, text)
    return '<a href="%s" target="_blank" rel="noopener">%s</a>' % (url, text)


def gh_slug(text):
    """GitHub が README の見出しに付ける飛び先の名前と同じものを作る。
    行内の飾り（`…`・[…](…)・<…>）を外し、小文字にし、文字・数字・結合文字・「_」「-」「空白」だけを残して、
    空白を「-」にする（GitHub の \\p{Word} と同じ考え方）。README の目次のリンクはこの名前を使う。"""
    t = re.sub(r"`([^`]*)`", r"\1", text)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"<[^>]+>", "", t)
    out = []
    for ch in t.strip().lower():
        cat = unicodedata.category(ch)
        if ch == " ":
            out.append("-")
        elif ch == "-" or cat[0] in ("L", "M", "N") or cat == "Pc":
            out.append(ch)
    return "".join(out)


class _Slugger:
    """同じ名前の見出しが2つ目以降なら「-1」「-2」を付ける（GitHub と同じ）。"""

    def __init__(self):
        self.seen = {}

    def __call__(self, text):
        base = gh_slug(text)
        n = self.seen.get(base, 0)
        self.seen[base] = n + 1
        return base if n == 0 else "%s-%d" % (base, n)


def _slug(n):
    return "sec-" + str(n)


def md_to_sections(md):
    """Markdownを (title, id, html) のセクション列に変換。## ごとに1セクション。"""
    lines = md.split("\n")
    sections = []          # [(title, id, [html...])]
    cur = ["（はじめに）", _slug(0), []]
    buf = cur[2]
    i, n = 0, len(lines)
    list_stack = []        # ("ul"|"ol")
    slug = _Slugger()      # 見出しの飛び先（GitHub と同じ名前）。# のタイトルも数に入れる

    def close_lists():
        while list_stack:
            buf.append("</%s>" % list_stack.pop())

    while i < n:
        ln = lines[i]

        # コードフェンス
        if ln.startswith("```"):
            close_lists()
            code = []
            i += 1
            while i < n and not lines[i].startswith("```"):
                code.append(html.escape(lines[i]))
                i += 1
            buf.append('<pre><code>' + "\n".join(code) + "</code></pre>")
            i += 1
            continue

        # 見出し
        m = re.match(r"^(#{1,4})\s+(.*)$", ln)
        if m:
            close_lists()
            level = len(m.group(1))
            text = m.group(2).strip()
            anchor = slug(text)
            if level == 1:
                # タイトルは別扱い（シェルのタイトルへ）。本文には出さない
                i += 1
                continue
            if level == 2:
                sections.append(cur)
                cur = [text, _slug(len(sections)), []]
                buf = cur[2]
                # sec-N はサイドバー用。README の目次のリンク用に GitHub と同じ名前の飛び先も置く
                buf.append('<a class="anc" id="%s"></a>' % html.escape(anchor, quote=True))
                buf.append('<h2 id="%s">%s</h2>' % (cur[1], _inline(text)))
            else:
                buf.append('<h%d id="%s">%s</h%d>' % (level, html.escape(anchor, quote=True), _inline(text), level))
            i += 1
            continue

        # 水平線
        if re.match(r"^---+\s*$", ln):
            close_lists()
            buf.append("<hr>")
            i += 1
            continue

        # 表（|...| が連続する塊）
        if ln.lstrip().startswith("|") and "|" in ln:
            close_lists()
            tbl = []
            while i < n and lines[i].lstrip().startswith("|"):
                tbl.append(lines[i])
                i += 1
            buf.append(_table(tbl))
            continue

        # 箇条書き / 番号付き（1段ネスト対応：先頭スペース2以上で入れ子）
        m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", ln)
        if m:
            indent = len(m.group(1))
            kind = "ol" if m.group(2)[0].isdigit() else "ul"
            depth = 1 if indent >= 2 else 0
            # スタックを目標の深さ・種類にそろえる
            while len(list_stack) > depth + 1:
                buf.append("</%s>" % list_stack.pop())
            if len(list_stack) == depth + 1 and list_stack[-1] != kind:
                buf.append("</%s>" % list_stack.pop())
            while len(list_stack) < depth + 1:
                buf.append("<%s>" % kind)
                list_stack.append(kind)
            buf.append("<li>" + _inline(m.group(3)) + "</li>")
            i += 1
            continue

        # 空行
        if not ln.strip():
            close_lists()
            i += 1
            continue

        # 段落
        close_lists()
        buf.append("<p>" + _inline(ln.strip()) + "</p>")
        i += 1

    close_lists()
    sections.append(cur)
    # 先頭の空セクションは本文があれば残す
    kept = [s for s in sections if s[2]]
    # 見出しの無いセクション（先頭の「はじめに」）にも、サイドバーの飛び先を置く（KI-30）
    for sec in kept:
        if not any(('id="%s"' % sec[1]) in h for h in sec[2]):
            sec[2].insert(0, '<span class="anc" id="%s"></span>' % sec[1])
    return kept


def _table(rows):
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    # 2行目が --- 区切りならヘッダ
    body_start = 1
    has_head = len(cells) >= 2 and all(re.match(r"^:?-{2,}:?$", c or "-") for c in cells[1])
    out = ["<div class='tablewrap'><table>"]
    if has_head:
        out.append("<thead><tr>" + "".join("<th>%s</th>" % _inline(c) for c in cells[0]) + "</tr></thead>")
        body_start = 2
    out.append("<tbody>")
    for r in cells[body_start:]:
        out.append("<tr>" + "".join("<td>%s</td>" % _inline(c) for c in r) + "</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


SHELL_HEAD = """<meta name="claude:viewport-fit-sides" content="cover">
<title>抽出ロイド君1号 取扱説明書</title>
<style>
  :root{
    --page:#d9d2c2;--win:#f6f3ec;--panel:#ffffff;--rail:#1a2740;--railhi:#223354;
    --ink:#1b2130;--muted:#5d6678;--line:#e3ddcc;--line2:#d3ccba;
    --gold:#9a7b16;--gold2:#c9a227;--navy:#1a2740;--accent:#1366d6;
    --disp:"Zen Kaku Gothic New",-apple-system,"Hiragino Kaku Gothic ProN",Meiryo,sans-serif;
    --mono:"SFMono-Regular",Consolas,"Courier New",monospace;
    --sh:0 1px 2px rgba(20,25,40,.06),0 8px 28px rgba(20,25,40,.10);
  }
  @media (prefers-color-scheme:dark){:root:not([data-theme="light"]){
    --page:#070b12;--win:#121926;--panel:#161d2b;--rail:#0b1220;--railhi:#16213a;
    --ink:#e7edf7;--muted:#9aa6bb;--line:#273247;--line2:#1e2838;
    --gold:#e4c468;--gold2:#f0d384;--navy:#0b1220;--accent:#5a9bff;
    --sh:0 1px 2px rgba(0,0,0,.4),0 14px 40px rgba(0,0,0,.5);color-scheme:dark;
  }}
  :root[data-theme="dark"]{
    --page:#070b12;--win:#121926;--panel:#161d2b;--rail:#0b1220;--railhi:#16213a;
    --ink:#e7edf7;--muted:#9aa6bb;--line:#273247;--line2:#1e2838;
    --gold:#e4c468;--gold2:#f0d384;--navy:#0b1220;--accent:#5a9bff;
    --sh:0 1px 2px rgba(0,0,0,.4),0 14px 40px rgba(0,0,0,.5);color-scheme:dark;
  }
  *{box-sizing:border-box}
  body{margin:0;background:
      radial-gradient(1200px 600px at 70% -10%,color-mix(in srgb,var(--gold2) 10%,transparent),transparent 60%),var(--page);
    color:var(--ink);font-family:var(--disp);line-height:1.75;font-size:14.5px;-webkit-font-smoothing:antialiased}
  .shell{max-width:1040px;margin:0 auto;
    padding-left:max(14px,env(safe-area-inset-left,0px));
    padding-right:max(14px,env(safe-area-inset-right,0px));padding-block:22px 40px}
  .win{background:var(--win);border:1px solid var(--line2);border-radius:14px;box-shadow:var(--sh);overflow:hidden}
  .titlebar{display:flex;align-items:center;gap:10px;padding:10px 14px;
    background:linear-gradient(var(--rail),var(--railhi));color:#eadfbd;border-bottom:1px solid rgba(201,162,39,.25)}
  .lights{display:flex;gap:7px;margin-right:4px}
  .lights i{width:12px;height:12px;border-radius:50%;display:block}
  .lights i:nth-child(1){background:#ff5f57}.lights i:nth-child(2){background:#febc2e}.lights i:nth-child(3){background:#28c840}
  .tb-badge{width:22px;height:22px;border-radius:6px;background:linear-gradient(145deg,var(--gold2),var(--gold));
    display:grid;place-items:center;font-weight:800;color:var(--navy);font-size:13px}
  .tb-title{font-weight:700;font-size:13.5px}
  .tb-title small{color:#b9c4d8;font-weight:500;margin-left:6px}
  .tb-right{margin-left:auto;display:flex;gap:8px;align-items:center}
  .tb-chip{font-family:var(--mono);font-size:10.5px;color:#cbd6ea;border:1px solid rgba(201,162,39,.35);
    border-radius:999px;padding:3px 9px;background:none;cursor:pointer}
  .body{display:grid;grid-template-columns:230px 1fr;min-height:420px}
  .rail{background:linear-gradient(180deg,var(--rail),var(--railhi));padding:12px 10px;
    border-right:1px solid rgba(201,162,39,.2);max-height:82vh;overflow:auto;position:sticky;top:0}
  .rail a{display:flex;gap:9px;align-items:center;color:#d7deea;text-decoration:none;font-size:12.5px;font-weight:600;
    padding:7px 10px;border-radius:8px;cursor:pointer}
  .rail a .dot{width:7px;height:7px;border-radius:50%;background:var(--gold2);opacity:.45;flex:none}
  .rail a:hover{background:rgba(255,255,255,.06);color:#fff}
  .rail a.on{background:rgba(201,162,39,.16);color:#fff}
  .rail a.on .dot{opacity:1;box-shadow:0 0 8px var(--gold2)}
  .content{padding:22px 26px;min-width:0;background:var(--win)}
  .content h2{font-size:19px;margin:30px 0 8px;line-height:1.3;text-wrap:balance;scroll-margin-top:14px;
    padding-top:14px;border-top:1px solid var(--line)}
  .content h2:first-child{margin-top:4px;border-top:0;padding-top:0}
  .content h3{font-size:14.5px;margin:16px 0 4px}
  .content h4{font-size:13px;margin:12px 0 2px;color:var(--muted)}
  .content p{margin:7px 0}
  .content ul,.content ol{margin:6px 0;padding-left:20px}
  .content li{color:var(--ink);font-size:13px;margin:3px 0}
  code{font-family:var(--mono);font-size:.85em;background:color-mix(in srgb,var(--gold2) 16%,transparent);
    padding:.1em .4em;border-radius:5px;border:1px solid var(--line)}
  pre{background:var(--navy);color:#e8eefc;border-radius:10px;padding:13px 15px;overflow-x:auto;margin:10px 0}
  pre code{background:none;border:0;color:inherit;font-size:12px;padding:0}
  a{color:var(--accent)}
  hr{border:0;border-top:1px dashed var(--line);margin:16px 0}
  .tablewrap{overflow-x:auto;margin:10px 0}
  table{border-collapse:collapse;width:100%;font-size:12.5px;min-width:0}
  th,td{border:1px solid var(--line);padding:6px 9px;text-align:left;vertical-align:top}
  thead th{background:color-mix(in srgb,var(--navy) 10%,var(--panel));color:var(--ink);font-weight:700}
  .statusbar{display:flex;align-items:center;gap:14px;padding:7px 14px;background:var(--panel);
    border-top:1px solid var(--line);font-family:var(--mono);font-size:11px;color:var(--muted);flex-wrap:wrap}
  .statusbar .led{width:8px;height:8px;border-radius:50%;background:#0a7d3f;box-shadow:0 0 7px #0a7d3f}
  .statusbar .sp{margin-left:auto}
  @media(max-width:720px){.body{grid-template-columns:1fr}.rail{position:static;max-height:none;display:flex;flex-wrap:wrap}
    .rail a{flex:1 1 auto}.content{padding:18px 16px}}
</style>
"""


def build():
    md = open(SRC, encoding="utf-8").read()
    m = re.search(r"^#\s+(.*)$", md, re.M)
    title = m.group(1).strip() if m else "抽出ロイド君1号"
    sections = md_to_sections(md)

    nav = "\n".join(
        '<a href="#%s" data-t="%s"><span class="dot"></span>%s</a>' % (sid, sid, html.escape(ttl))
        for ttl, sid, _ in sections
    )
    content = "\n".join("".join(body) for _, _, body in sections)

    doc = SHELL_HEAD + """
<div class="shell"><div class="win">
  <div class="titlebar">
    <span class="lights" aria-hidden="true"><i></i><i></i><i></i></span>
    <span class="tb-badge" aria-hidden="true">抽</span>
    <span class="tb-title">%s <small>取扱説明書</small></span>
    <span class="tb-right"><button class="tb-chip" id="themeBtn">◐ テーマ</button></span>
  </div>
  <div class="body">
    <nav class="rail">%s</nav>
    <main class="content">%s</main>
  </div>
  <div class="statusbar"><span class="led"></span><span>README.md から自動生成（tools/build_manual.py）</span>
    <span class="sp">ローカル専用 127.0.0.1:5000</span></div>
</div></div>
<script>
  var b=document.getElementById("themeBtn");
  b.onclick=function(){var r=document.documentElement,d=r.getAttribute("data-theme")==="dark";
    r.setAttribute("data-theme",d?"light":"dark");try{localStorage.setItem("manualTheme",d?"light":"dark")}catch(e){}};
  try{var t=localStorage.getItem("manualTheme");if(t)document.documentElement.setAttribute("data-theme",t)}catch(e){}
  var links=[].slice.call(document.querySelectorAll('.rail a'));
  var secs=links.map(function(a){return document.getElementById(a.dataset.t)});
  function spy(){var y=window.scrollY+90,idx=0;
    for(var i=0;i<secs.length;i++){if(secs[i]&&secs[i].offsetTop<=y)idx=i}
    links.forEach(function(a,i){a.classList.toggle("on",i===idx)});}
  window.addEventListener("scroll",spy,{passive:true});spy();
</script>
""" % (html.escape(title), nav, content)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "w", encoding="utf-8").write(doc)
    print("wrote", OUT, "(%d sections, %d bytes)" % (len(sections), len(doc)))

    # サイト内の取説ページ用に、目次と本文だけの断片も書き出す。
    # こちらは共通ヘッダーの中に入るので、見た目は設定ページから変えられる。
    os.makedirs(os.path.dirname(FRAGMENT), exist_ok=True)
    # README に {{ }} や {% %} が混ざってもテンプレートとして解釈されないよう raw で囲む
    fragment = (
        "{# tools/build_manual.py が README.md から自動生成。直接編集しないこと #}\n"
        "{%% raw %%}\n"
        '<nav class="manual-toc" aria-label="取説の目次">%s</nav>\n'
        '<article class="manual-body">%s</article>\n'
        "{%% endraw %%}\n" % (nav, content)
    )
    open(FRAGMENT, "w", encoding="utf-8").write(fragment)
    print("wrote", FRAGMENT, "(%d bytes)" % len(fragment))


if __name__ == "__main__":
    build()
