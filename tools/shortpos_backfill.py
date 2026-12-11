# -*- coding: utf-8 -*-
"""空売り残高（JPX 公衆縦覧）を過去にさかのぼって読み、積み上げに入れる。

使い方
  python tools/shortpos_backfill.py              # 今月＋過去12か月（JPXが出しているぶん全部）
  python tools/shortpos_backfill.py --months 2   # 今月＋過去2か月だけ
  python tools/shortpos_backfill.py --dry-run    # 何本あるかだけ見る

やっていること
  ・/markets/public/short-selling/ の今月ページと、バックナンバー（00-archives-NN.html）を読む
    （バックナンバーの一覧は今月ページの選択肢から取る。決め打ちしない）
  ・各日の YYYYMMDD_Short_Positions.xls を古い順に取り、bulk.parse_short_positions で読み、
    core/shortpos.py の積み上げ（data/short_positions.sqlite）に入れる
  ・もう読んだファイルは飛ばす。途中で止めても、次はその続きから
  ・1本ごとに1.5秒以上あける。403/429 が出たらそこで止める（bulk._get がそうする）
  ・原本は output/raw/<日付>/ に残す（理念3）

1年分で約260本・約7分。JPXが出しているのは今月と過去12か月だけなので、
それより前から動いていない残高は、これでも入らない。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import bulk, shortpos  # noqa: E402

INDEX = "https://www.jpx.co.jp/markets/public/short-selling/index.html"
FILE_RE = re.compile(r"""href\s*=\s*["']([^"']*?(\d{8})_Short_Positions\.xlsx?)["']""", re.I)
ARCH_RE = re.compile(r"""value\s*=\s*["']([^"']*/short-selling/00-archives-\d+\.html)["']""", re.I)


def month_pages(html, months):
    """今月ページの選択肢からバックナンバーのページを集める（新しい順）。"""
    pages = [INDEX]
    for m in ARCH_RE.finditer(html):
        u = urllib.parse.urljoin(INDEX, m.group(1))
        if u not in pages:
            pages.append(u)
    return pages[:months + 1]


def files_on(html, page):
    """ページにある日々のファイル [(YYYYMMDD, URL)]。"""
    out = {}
    for m in FILE_RE.finditer(html):
        out[m.group(2)] = urllib.parse.urljoin(page, m.group(1))
    return sorted(out.items())


def main(argv=None):
    ap = argparse.ArgumentParser(description="空売り残高を過去にさかのぼって積み上げる")
    ap.add_argument("--months", type=int, default=12, help="過去何か月ぶん読むか（既定12＝出ているぶん全部）")
    ap.add_argument("--db", default=None, help="積み上げのファイル（既定 data/short_positions.sqlite）")
    ap.add_argument("--dry-run", action="store_true", help="本数を数えるだけ")
    a = ap.parse_args(argv)

    index_html = bulk._get_text(INDEX)
    pages = month_pages(index_html, a.months)
    todo = []
    for i, page in enumerate(pages):
        html = index_html if i == 0 else bulk._get_text(page)
        found = [(d, u, page) for d, u in files_on(html, page)]
        print(f"{page.rsplit('/', 1)[-1]}: {len(found)} 本", flush=True)
        todo += found
    todo.sort()
    con = shortpos.connect(a.db)
    try:
        todo = [t for t in todo if not shortpos.loaded(con, t[1].rsplit("/", 1)[-1])]
        print(f"まだ読んでいないもの {len(todo)} 本（1.5秒ずつ・約{len(todo) * 1.6 / 60:.0f}分）", flush=True)
        if a.dry_run:
            return 0
        for n, (d, url, page) in enumerate(todo, 1):
            name = url.rsplit("/", 1)[-1]
            try:
                raw = bulk._get(url, timeout=60, referer=page)
            except RuntimeError as e:
                if "アクセス制限" in str(e):
                    print(f"  {name}: 断られたので止めます（{e}）。次はここから続きを読みます", flush=True)
                    return 1
                print(f"  {name}: 取れませんでした（{e}）", flush=True)
                continue
            except Exception as e:
                print(f"  {name}: 取れませんでした（{e}）", flush=True)
                continue
            df = bulk.parse_short_positions(raw)
            if df is None:
                print(f"  {name}: 形が違うので読めませんでした（原本は残します）", flush=True)
                bulk._save_raw("jpx", f"空売り残高_{d}", "." + name.rsplit(".", 1)[-1], raw, 0, source_url=url)
                continue
            bulk._save_raw("jpx", f"空売り残高_{d}", "." + name.rsplit(".", 1)[-1], raw, len(df), source_url=url)
            k = shortpos.ingest(con, df, name)
            print(f"  [{n}/{len(todo)}] {d} {k} 件", flush=True)
        start, last, nfiles = shortpos.span(con)
        summ = shortpos.summary(con)
        print(f"積み上げ: {start}〜{last}・{nfiles} ファイル／今も残っている空売りがある銘柄 {len(summ)}", flush=True)
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
