# -*- coding: utf-8 -*-
"""クロール結果から、JPX配布目録（core/data/jpx_catalog.csv）に新しいファイルを足す。

何をするか
  クローラーが出したCSVの中から、www.jpx.co.jp の配布ファイル（xlsx/xls/csv/pdf/zip）で
  目録にまだ無いものを拾い、**目録に同じ種類が既にあるものだけ**を足す。
  同じ種類 ＝ 置き場所（-att の乱数フォルダは同一視）と、ファイル名から日付を抜いた形が同じ。
  内容説明はその種類の既存の説明をそのまま使う。

なぜ同じ種類だけか
  内容説明は人が書いたもの。種類が新しいファイルに説明を当て推量で付けると、
  日付指定DLの分類が嘘になる。新しい種類は一覧に出すだけにして、足すかは人が決める。

使い方
  python3 tools/catalog_merge.py クロール結果.csv [...]          # 足す件数を見るだけ
  python3 tools/catalog_merge.py クロール結果.csv [...] --write  # 目録に書き足す

目録の既存の行は1行も変えない（足すだけ）。
"""
from __future__ import annotations

import argparse
import collections
import csv
import os
import re
import sys
from urllib.parse import unquote, urlsplit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import catalog as cat  # noqa: E402

DATA = re.compile(r"\.(xlsx?|csv|pdf|zip)$", re.I)
# JPXは公開のたびに別の乱数フォルダ（t13vrt000002red8-att など）へ置く
ATT = re.compile(r"/[a-z0-9]{6}[0-9a-z]{10}-att(?=/|$)", re.I)


def kind_of(url):
    """(置き場所, 日付を抜いたファイル名) を返す。同じなら同じ種類。"""
    path = urlsplit(url).path
    folder, name = os.path.split(path)
    folder = ATT.sub("/<att>", folder)
    tmpl, _, _ = cat._tokenize(unquote(name))
    return folder, tmpl


def read_crawl(paths):
    """クロール結果CSVから (URL, 最終更新, サイズ, Content-Type) を返す。200の配布ファイルだけ。"""
    seen, out = set(), []
    for p in paths:
        with open(p, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                u = (r.get("URL") or "").strip()
                if not u or u in seen:
                    continue
                if urlsplit(u).netloc != "www.jpx.co.jp" or not DATA.search(urlsplit(u).path):
                    continue
                if str(r.get("HTTPコード", "")).strip() != "200":
                    continue
                seen.add(u)
                upd = (r.get("最終更新") or "").strip()
                out.append({"url": u, "updated": "" if upd in ("—", "-") else upd,
                            "size": (r.get("サイズ(bytes)") or "").strip(),
                            "ftype": (r.get("Content-Type") or "").split(";")[0].strip()})
    return out


def plan(crawl_rows, catalog_path=cat.CATALOG_CSV):
    """足す行と、種類が新しくて足さないものを返す。"""
    with open(catalog_path, encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    header, body = rows[0], rows[1:]
    known_urls = {r[1].strip() for r in body if len(r) > 1}
    desc = {}
    for r in body:
        if len(r) > 5 and r[1].startswith("http") and r[5].strip():
            desc.setdefault(kind_of(r[1].strip()),
                            (r[5].strip(), r[4].strip() if len(r) > 4 else "", r[0].strip()))
    add, unknown = [], collections.Counter()
    for c in crawl_rows:
        if c["url"] in known_urls:
            continue
        k = kind_of(c["url"])
        if k not in desc:
            unknown[k[0]] += 1
            continue
        d, ftype, sample = desc[k]
        name = unquote(os.path.basename(urlsplit(c["url"]).path))
        if sample and sample in d:
            d = d.replace(sample, name)          # 説明にファイル名が入っている種類は新しい名前に
        row = [name, c["url"], c["updated"], c["size"], c["ftype"] or ftype, d]
        row += [""] * (len(header) - len(row))
        add.append(row)
    return header, body, add, unknown


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--write", action="store_true", help="目録に書き足す")
    a = ap.parse_args(argv)
    header, body, add, unknown = plan(read_crawl(a.files))
    by = collections.Counter(r[5] for r in add)
    print(f"目録 {len(body)} 件 / 足せるもの {len(add)} 件")
    for d, n in by.most_common():
        print(f"  {n:4d}  {d}")
    if unknown:
        print(f"\n種類が目録に無いので足さないもの（置き場所ごと）: {sum(unknown.values())} 件")
        for k, n in unknown.most_common(15):
            print(f"  {n:4d}  {k}")
    if a.write and add:
        with open(cat.CATALOG_CSV, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(body)
            w.writerows(add)
        print(f"\n{cat.CATALOG_CSV} に {len(add)} 件を足しました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
