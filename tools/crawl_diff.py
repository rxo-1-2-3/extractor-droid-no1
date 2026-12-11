# -*- coding: utf-8 -*-
"""サイトのクロール結果と、今の取得先を突き合わせる。

何をするか
  クローラーが出した CSV / sitemap.xml を読んで、配布されているデータファイル
  （xlsx/xls/csv/pdf/zip/json）を並べ、**今のコードが知らないかたち**を挙げる。

なぜ要るか
  取得先はサイト側の都合で増える。掲載ページを人が見て回ると漏れるし、
  ページを総当たりすると相手に迷惑。クローラーの出力があるなら、それと
  コードを突き合わせるのが一番速くて確実。

使い方
  python3 tools/crawl_diff.py クロール結果.csv [別のファイル ...]
  python3 tools/crawl_diff.py /mnt/user-data/uploads/*webex*

  CSV は「URL」列（または「ページ」列）があれば何でもよい。
  sitemap.xml は <loc> を読む。

出てきたものを足す前に、**必ず中身を1本開いて確かめる。**
名前から中身を推測して入れると外す。実際にあった例：
  ・日証協の psj は「ＰＳＪ予測統計値」で、債券・証券化商品の統計。株ではない
  ・taishaku を株の貸借だと思って入れたが、債券貸借だった
  ・名証の REIT*.xlsx は相場表ではなく「投資主調査」
"""
from __future__ import annotations

import argparse
import collections
import csv
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DATA_EXT = re.compile(r"\.(xlsx?|csv|pdf|zip|json)(\?|$)", re.I)

# 個別銘柄の開示・規則改正・案内など、定期的なデータではないもの。
# ここを広げすぎると本物を見落とすので、入れる前に中身を見ること。
NOISE = re.compile(
    r"(ichi\d|kaisya\d|kakunin\d|press_hakkou|new0\d|/listed/files/|/listing/files/|"
    r"nseletter|riyou_|kabucommunity|chukei|teishi-irai|sakujyo|kaiji-tsuuchi|"
    r"boothmap|minisession|_jimu|sorui|syorui|otherlist|delisting_detail|"
    r"/houdou/|/kaiken/|jnx_policy|PressRelease|/ir_expo/|/inquiry/)", re.I)

# コードが取得先を書いているファイル
SOURCE_FILES = ("core/bulk.py", "core/jpxsources.py", "core/kabutaiw.py",
                "core/jaxquote.py", "core/jscc.py", "core/jpxdetail.py",
                "core/tdnet.py", "core/dow.py")


def code_text():
    out = []
    for f in SOURCE_FILES:
        try:
            with open(f, encoding="utf-8") as fh:
                out.append(fh.read())
        except OSError:
            pass
    return "\n".join(out)


def read_urls(paths):
    """クロール結果からURLを集める。{ホスト: set(URL)}。"""
    found = collections.defaultdict(set)
    for path in paths:
        if path.lower().endswith(".xml"):
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                continue
            for m in re.finditer(r"<loc>\s*([^<\s]+)\s*</loc>", text):
                _put(found, m.group(1))
            continue
        try:
            with open(path, encoding="utf-8-sig", newline="") as fh:
                for row in csv.DictReader(fh):
                    u = (row.get("URL") or row.get("ページ") or "").strip()
                    code = (row.get("HTTPコード") or "").strip()
                    if code and code != "200":
                        continue          # 404等は足す意味がない
                    _put(found, u)
        except (OSError, csv.Error):
            continue
    return found


def _put(found, url):
    if not url.startswith("http") or not DATA_EXT.search(url):
        return
    m = re.match(r"https?://([^/]+)", url)
    if m:
        found[m.group(1)].add(url)


def shape(url):
    """URLを「かたち」にする。日付と年を伏せて同じ系列をまとめる。"""
    p = re.sub(r"https?://[^/]+", "", url)
    p = re.sub(r"20\d\d-\d\d-\d\d", "<日付>", p)        # JAX は 2026-12-10 の形
    p = re.sub(r"/20\d\d/", "/<年>/", p)
    p = re.sub(r"\d{6,8}", "<日付>", p)
    return p


def known(url, src):
    """今のコードがこのファイルを知っているか。

    ファイル名の変わらない部分（日付を抜いた断片）がコードにあるかで見る。
    """
    name = shape(url).rsplit("/", 1)[-1]
    frag = [x for x in re.split(r"<日付>|<年>", name) if len(x) >= 4]
    if not frag:
        frag = [name]
    return any(f in src for f in frag)


def main(argv=None):
    ap = argparse.ArgumentParser(description="クロール結果と取得先を突き合わせる")
    ap.add_argument("paths", nargs="+", help="クロールのCSVかsitemap.xml")
    ap.add_argument("--all", action="store_true",
                    help="個別開示・規則改正なども含めて出す")
    ap.add_argument("--top", type=int, default=12, help="ホストごとに出す件数")
    a = ap.parse_args(argv)

    paths = []
    for p in a.paths:
        paths.extend(glob.glob(p) if any(c in p for c in "*?[") else [p])
    found = read_urls(paths)
    if not found:
        print("データファイルが1本も見つかりませんでした。"
              "URL列のあるCSVか sitemap.xml を渡してください。")
        return 1
    src = code_text()
    total = miss = 0
    for host, urls in sorted(found.items(), key=lambda x: -len(x[1])):
        keep = [u for u in urls if a.all or not NOISE.search(u)]
        if not keep:
            continue
        shapes = collections.Counter(shape(u) for u in keep)
        new = [(s, n) for s, n in shapes.most_common()
               if not known(next(u for u in keep if shape(u) == s), src)]
        total += len(shapes)
        miss += len(new)
        print(f"\n=== {host}  データ {len(keep)}本 / かたち {len(shapes)}種 / "
              f"未取得らしい {len(new)}種")
        for s, n in new[:a.top]:
            ex = next(u for u in keep if shape(u) == s)
            print(f"  {n:>4}本 {s[:70]}")
            print(f"       例: {ex}")
    print(f"\nかたち {total}種のうち、未取得らしいもの {miss}種。")
    print("足す前に必ず1本開いて中身を確かめること（名前から推測すると外す）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
