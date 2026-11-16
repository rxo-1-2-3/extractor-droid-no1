# -*- coding: utf-8 -*-
"""ルールベース可視化自動生成（規格書2.3）。

データフレームのメタデータ（カラム型・カーディナリティ）を解析し、決定論的に最適な
グラフ種別を割り当てて、Plotly.js で描く自己完結HTMLダッシュボードを生成する。
生成AIの推論には一切依存しない（ルールはコードで明示）。

割り当てルール:
  Datetime × 数値（連続）          → 折れ線
  カテゴリ × 数値（C<=15）         → 棒
  カテゴリ × 数値（C<=7・構成比）   → ドーナツ
  数値 × 数値（連続）              → 散布図
  カテゴリ × カテゴリ（交差）        → ヒートマップ
"""

import html
import json

import pandas as pd

PLOTLY_CDN = "https://cdn.plot.ly/plotly-2.35.2.min.js"


def _num(s):
    return pd.to_numeric(
        s.astype(str).str.replace(",", "", regex=False), errors="coerce")


def profile(df):
    """各列を datetime / numeric / categorical に分類し、カーディナリティを付ける。"""
    out = {}
    n = max(1, len(df))
    for c in df.columns:
        s = df[c]
        name = str(c)
        kind = "categorical"
        if "日付" in name or "date" in name.lower() or str(s.dtype).startswith("datetime"):
            d = pd.to_datetime(s.astype(str), errors="coerce")
            if d.notna().mean() >= 0.6:
                kind = "datetime"
        if kind == "categorical":
            v = _num(s)
            if v.notna().mean() >= 0.8:
                kind = "numeric"
        out[c] = {"kind": kind, "card": int(s.nunique(dropna=True))}
    return out


def _fig(title, data, layout=None):
    lay = {"title": {"text": title}, "margin": {"t": 40, "r": 16, "b": 40, "l": 48},
           "height": 320, "template": "plotly_white"}
    lay.update(layout or {})
    return {"title": title, "data": data, "layout": lay}


def auto_charts(df, max_charts=8):
    """ルールに従って決定論的にグラフ仕様（Plotlyのdata/layout）を組み立てる。"""
    prof = profile(df)
    dts = [c for c, p in prof.items() if p["kind"] == "datetime"]
    nums = [c for c, p in prof.items() if p["kind"] == "numeric"]
    cats = [c for c, p in prof.items() if p["kind"] == "categorical"]
    charts = []

    # 1) Datetime × 数値 → 折れ線（日付で集計）
    if dts and nums:
        x = dts[0]
        d = df[[x] + nums[:3]].copy()
        d[x] = pd.to_datetime(d[x].astype(str), errors="coerce")
        d = d.dropna(subset=[x]).sort_values(x)
        for y in nums[:3]:
            g = d.groupby(d[x].dt.strftime("%Y-%m-%d"))[y].apply(lambda s: _num(s).mean())
            charts.append(_fig(f"{y}の推移（{x}）", [{
                "type": "scatter", "mode": "lines", "x": list(g.index),
                "y": [None if pd.isna(v) else float(v) for v in g.values], "name": str(y)}]))
            if len(charts) >= max_charts:
                return charts

    # 2) カテゴリ × 数値 → 棒（C<=15）/ ドーナツ（C<=7）
    for cat in cats:
        if prof[cat]["card"] > 15 or not nums:
            continue
        y = nums[0]
        g = df.groupby(cat)[y].apply(lambda s: _num(s).sum()).sort_values(ascending=False).head(15)
        if prof[cat]["card"] <= 7:
            charts.append(_fig(f"{cat}別 {y}（構成比）", [{
                "type": "pie", "hole": 0.5, "labels": [str(i) for i in g.index],
                "values": [float(v) for v in g.values]}]))
        else:
            charts.append(_fig(f"{cat}別 {y}", [{
                "type": "bar", "x": [str(i) for i in g.index],
                "y": [float(v) for v in g.values]}]))
        if len(charts) >= max_charts:
            return charts

    # 3) 数値 × 数値 → 散布図（先頭ペア。多すぎる点は間引く）
    if len(nums) >= 2:
        xs, ys = _num(df[nums[0]]), _num(df[nums[1]])
        m = xs.notna() & ys.notna()
        xs, ys = xs[m], ys[m]
        if len(xs) > 3000:
            xs, ys = xs.iloc[::len(xs) // 3000 + 1], ys.iloc[::len(ys) // 3000 + 1]
        charts.append(_fig(f"{nums[0]} × {nums[1]}", [{
            "type": "scattergl", "mode": "markers",
            "x": [float(v) for v in xs], "y": [float(v) for v in ys],
            "marker": {"size": 5, "opacity": 0.5}}],
            {"xaxis": {"title": str(nums[0])}, "yaxis": {"title": str(nums[1])}}))
        if len(charts) >= max_charts:
            return charts

    # 4) カテゴリ × カテゴリ → ヒートマップ（件数のクロス集計）
    small = [c for c in cats if 2 <= prof[c]["card"] <= 20]
    if len(small) >= 2:
        a, b = small[0], small[1]
        ct = pd.crosstab(df[a], df[b])
        charts.append(_fig(f"{a} × {b}（件数）", [{
            "type": "heatmap", "z": ct.values.tolist(),
            "x": [str(c) for c in ct.columns], "y": [str(i) for i in ct.index],
            "colorscale": "Blues"}], {"height": 360}))

    return charts[:max_charts]


def build_dashboard(df, title="データダッシュボード", max_charts=8):
    """自己完結HTML（Plotly.js CDN）を文字列で返す。グラフ＋先頭100行の表。"""
    charts = auto_charts(df, max_charts)
    prof = profile(df)
    cells = "".join(
        f'<div class="card"><div id="c{i}" class="plot"></div></div>'
        for i in range(len(charts)))
    specs = json.dumps(charts, ensure_ascii=False)
    # 先頭100行の表
    head = df.head(100).astype(str)
    thead = "".join(f"<th>{html.escape(str(c))}</th>" for c in head.columns)
    trows = "".join("<tr>" + "".join(f"<td>{html.escape(v)}</td>" for v in row) + "</tr>"
                    for row in head.values.tolist())
    kinds = "　".join(f"{html.escape(str(c))}:{p['kind']}({p['card']})"
                     for c, p in list(prof.items())[:30])
    return f"""<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<script src="{PLOTLY_CDN}" charset="utf-8"></script>
<style>
 body{{margin:0;background:#0f141a;color:#e7edf4;font-family:-apple-system,"Segoe UI",Meiryo,sans-serif}}
 .wrap{{max-width:1200px;margin:0 auto;padding:18px 16px 60px}}
 h1{{font-size:20px;margin:4px 0}}
 .meta{{color:#9aa7b4;font-size:12px;margin-bottom:12px;word-break:break-all}}
 .grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:12px}}
 .card{{background:#161d26;border:1px solid #273140;border-radius:12px;padding:6px}}
 .plot{{width:100%}}
 .tblwrap{{overflow:auto;max-height:420px;border:1px solid #273140;border-radius:10px;margin-top:14px}}
 table{{border-collapse:collapse;font-size:12px;width:100%}}
 th,td{{border:1px solid #273140;padding:3px 7px;white-space:nowrap;text-align:left}}
 th{{position:sticky;top:0;background:#1c2530}}
</style></head><body><div class="wrap">
<h1>{html.escape(title)}</h1>
<div class="meta">{len(df):,} 行 × {len(df.columns)} 列　/　列型: {kinds}</div>
<div class="grid">{cells}</div>
<div class="tblwrap"><table><thead><tr>{thead}</tr></thead><tbody>{trows}</tbody></table></div>
</div>
<script>
const SPECS = {specs};
SPECS.forEach((s,i)=>{{
  Plotly.newPlot('c'+i, s.data, s.layout, {{displayModeBar:false, responsive:true}});
}});
</script></body></html>"""
