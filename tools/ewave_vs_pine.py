"""TradingViewのPine版と core/ewave.py の判定を突き合わせる。

使い方:
    python tools/ewave_vs_pine.py <TradingViewのCSV> [--mult 6] [--method atr]
    python tools/ewave_vs_pine.py <CSV> --sweep        # 設定を振って最良点を探す

TradingViewのCSVは、チャート右上「…」→ Export chart data で出す。
**指標の列が空だと比較できない。** 値が出るのは `plot()` した系列だけで、
label や line で描いたものはエクスポートに乗らない。空だったときは、
Pine側で判定値を plot（display=display.data_window でも可）にしてから
出し直す必要がある。

列の対応（Pineの符号 → ewave の属性）:
    Wave(1-5,A-E=11-15,W-Z=21-24)  → best.active_code
    Status(1進行,2直近確定,3確定)    → best.status
    Pattern(1imp,2dia,3zz,4flat,5tri,6wxy) → best.pt
    Direction(+1/-1)                → best.dir
    Dow(1,-1,0,±2)                  → analyze()["dow"]

ある足での判定を比べるので、その足までの範囲（bars[:i+1]）を渡す。
Pineも同じ範囲しか見ていないため。
"""
from __future__ import annotations

import argparse
import collections
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import ewave as E  # noqa: E402

# Pineの列の位置（エクスポートの並びは固定）
COL = {"wave": 6, "status": 7, "pat": 8, "dir": 9, "dow": 11}
KEYS = ("wave", "status", "pat", "dir", "dow")
LABEL = {"wave": "Wave", "status": "Status", "pat": "Pattern",
         "dir": "方向", "dow": "ダウ"}


def load(path):
    """(足, {行番号: Pineの判定}) を返す。"""
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        rows = list(csv.reader(f))
    if not rows:
        return [], {}
    body = [r for r in rows[1:] if r and r[0].strip()]
    bars, pine = [], {}
    for i, r in enumerate(body):
        try:
            bars.append({"date": r[0], "open": float(r[1]), "high": float(r[2]),
                         "low": float(r[3]), "close": float(r[4])})
        except (IndexError, ValueError):
            continue
        if len(r) > COL["dow"] and r[COL["wave"]].strip():
            pine[i] = {k: r[v].strip() for k, v in COL.items()}
    return bars, pine


def mine_at(bars, upto, cfg):
    """その足までを見たときの、こちらの判定。"""
    got = E.analyze(bars[:upto + 1], cfg)
    b = got.get("best")
    if not b:
        return None
    return {"wave": str(b.active_code), "status": str(b.status), "pat": str(b.pt),
            "dir": str(b.dir), "dow": str(got.get("dow"))}


def config(method="atr", mult=6.0, pct=None):
    cfg = E.config_from_opts({})
    cfg.method = method
    if method == "atr":
        cfg.atr_mult = float(mult)
    elif pct is not None:
        cfg.threshold_pct = float(pct)
    return cfg


def compare(bars, pine, cfg, step=10, skip=200):
    """等間隔に抜き取って比べる。(点数, 一致数, 食い違いの表)"""
    idx = [i for i in sorted(pine) if i >= skip][::step]
    hit = collections.Counter()
    conf = {k: collections.Counter() for k in KEYS}
    n = 0
    for i in idx:
        got = mine_at(bars, i, cfg)
        if not got:
            continue
        n += 1
        for k in KEYS:
            conf[k][(pine[i][k], got[k])] += 1
            if pine[i][k] == got[k]:
                hit[k] += 1
    return n, hit, conf


def sweep(bars, pine, step=40):
    """設定を振って、合計の一致率が一番高いものを探す。"""
    trials = [("atr", m, None) for m in (2, 4, 6, 8, 10, 12)] + \
             [("zigzag", None, p) for p in (0.1, 0.2, 0.5, 1.0, 2.0, 3.0)]
    out = []
    for method, mult, pct in trials:
        cfg = config(method, mult or 6.0, pct)
        n, hit, _c = compare(bars, pine, cfg, step=step)
        if not n:
            continue
        avg = sum(hit[k] for k in KEYS) / (len(KEYS) * n)
        name = f"{method} {'×' + str(mult) if mult else str(pct) + '%'}"
        out.append((avg, name, method, mult, pct, n, dict(hit)))
    out.sort(reverse=True)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pine版とewaveの判定を突き合わせる")
    ap.add_argument("csv", help="TradingViewのエクスポートCSV")
    ap.add_argument("--method", default="atr", choices=("atr", "zigzag"))
    ap.add_argument("--mult", type=float, default=6.0, help="ATRの倍率")
    ap.add_argument("--pct", type=float, default=None, help="zigzagのしきい値(%%)")
    ap.add_argument("--step", type=int, default=10, help="何本おきに比べるか")
    ap.add_argument("--sweep", action="store_true", help="設定を振って最良点を探す")
    a = ap.parse_args(argv)

    bars, pine = load(a.csv)
    print(f"足 {len(bars)}本 / Pineの判定がある行 {len(pine)}")
    if not bars:
        print("  足が読めません。TradingViewのエクスポートCSVを渡してください。")
        return 1
    if not pine:
        print("  指標の列が空です。比較できません。")
        print("  値が出るのは plot() した系列だけで、label や line は乗りません。")
        print("  Pine側で判定値を plot にしてから出し直してください。")
        return 1

    if a.sweep:
        print("\n設定を振って探します")
        print(f"{'設定':<16}" + "".join(f"{LABEL[k]:>8}" for k in KEYS) + f"{'合計':>8}")
        for avg, name, _m, _mu, _p, n, hit in sweep(bars, pine, step=max(a.step, 40)):
            cells = "".join(f"{hit.get(k, 0) / n * 100:>7.0f}%" for k in KEYS)
            print(f"{name:<16}{cells}{avg * 100:>7.0f}%")
        return 0

    cfg = config(a.method, a.mult, a.pct)
    n, hit, conf = compare(bars, pine, cfg, step=a.step)
    name = f"{a.method} " + (f"×{a.mult}" if a.method == "atr" else f"{a.pct}%")
    print(f"\n{name} で {n}点を比較（{a.step}本おき）")
    for k in KEYS:
        print(f"  {LABEL[k]:<8} 一致 {hit[k] / n * 100:>5.1f}%  ({hit[k]}/{n})")

    for k in ("wave", "dir", "dow"):
        print(f"\n■ {LABEL[k]} の食い違い（Pine → こちら）")
        for (p, m), v in conf[k].most_common(8):
            mark = "一致" if p == m else ""
            print(f"   {p:>4} → {m:<4} {v:>4}件 {mark}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
