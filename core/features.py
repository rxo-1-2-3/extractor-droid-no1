"""特徴量生成（調整後終値・多期間リターン・ボラ・出来高・特殊フラグ）と Sharpe 評価。

JPX Tokyo Stock Exchange Prediction（Kaggleコンペ）のEDAで定番の特徴量設計を、
外部データ源に依存せず、すでに収集している株価/出来高（DBの prices）から自前計算する。
理念5：ローカル完結・外部送信なし。すべて純粋なpandas計算。

入力フレームは縦持ち（1行=1銘柄1日）で、少なくとも code, date, close を持つこと。
open/high/low/volume/adj_close/AdjustmentFactor/SupervisionFlag/ExpectedDividend は
あれば使い、無ければその特徴量を飛ばす。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

RET_HORIZONS = (1, 5, 20, 60)          # リターンの期間（営業日）
VOL_WINDOWS = (20, 60)                 # ボラティリティの窓
MA_WINDOWS = (5, 25, 75)               # 移動平均の窓
TRADING_DAYS = 252                     # 年率換算


def _num(s):
    return pd.to_numeric(pd.Series(s).astype(str).str.replace(",", "", regex=False),
                         errors="coerce")


def adjusted_close(g):
    """1銘柄の時系列 g（date昇順）から調整後終値を返す。
    AdjustmentFactor があれば累積（将来→過去に遡って掛ける）で調整、
    無ければ adj_close、それも無ければ close をそのまま使う。"""
    close = _num(g["close"]).to_numpy(dtype=float)
    if "AdjustmentFactor" in g.columns:
        af = _num(g["AdjustmentFactor"]).fillna(1.0).to_numpy(dtype=float)
        # 当日以降の係数を累積して過去の株価に遡及適用（Kaggle方式）
        cum = np.flip(np.cumprod(np.flip(af)))
        cum = cum / cum[-1] if len(cum) and cum[-1] else cum
        return close * cum
    if "adj_close" in g.columns:
        adj = _num(g["adj_close"]).to_numpy(dtype=float)
        if np.isfinite(adj).sum() >= max(1, int(len(adj) * 0.5)):
            return adj
    return close


def build_features(df):
    """縦持ちの株価フレームから銘柄別に特徴量を付けて返す。

    付与する列：adj_close、ret_{h}・logret_1、vol_{w}、ma_{w}・pxma_{w}（終値/移動平均）、
    volma_20（出来高/20日平均）、turnover（売買代金）・tovma_20、hl_range、gap、
    sv_flag（監理/整理）、ex_div（権利落ち予定）、target_fwd1（翌日リターン）。"""
    if df is None or len(df) == 0:
        return pd.DataFrame()
    df = df.copy()
    df.columns = [str(c) for c in df.columns]
    if "code" not in df.columns or "close" not in df.columns:
        raise ValueError("code と close の列が必要です")
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values(["code", "date"])

    out = []
    for code, g in df.groupby("code", sort=False):
        g = g.copy()
        ac = pd.Series(adjusted_close(g), index=g.index)
        g["adj_close"] = ac
        if "AdjustmentFactor" in g.columns:                # 分割/併合/配当落ち等の調整イベント
            af = _num(g["AdjustmentFactor"]).fillna(1.0)
            g["adj_event"] = af.round(6).ne(1.0).astype(int)
        for h in RET_HORIZONS:
            g[f"ret_{h}"] = ac.pct_change(h)
        g["logret_1"] = np.log(ac / ac.shift(1))
        for w in VOL_WINDOWS:
            g[f"vol_{w}"] = g["logret_1"].rolling(w).std() * np.sqrt(TRADING_DAYS)
        for w in MA_WINDOWS:
            ma = ac.rolling(w).mean()
            g[f"ma_{w}"] = ma
            g[f"pxma_{w}"] = ac / ma
        if "volume" in g.columns:
            v = _num(g["volume"])
            g["volma_20"] = v / v.rolling(20).mean()
            g["turnover"] = v * ac
            g["tovma_20"] = g["turnover"] / g["turnover"].rolling(20).mean()
        if {"high", "low"}.issubset(g.columns):
            g["hl_range"] = (_num(g["high"]) - _num(g["low"])) / ac
        if "open" in g.columns:
            g["gap"] = _num(g["open"]) / ac.shift(1) - 1
        if "SupervisionFlag" in g.columns:
            g["sv_flag"] = g["SupervisionFlag"].astype(str).str.lower().isin(
                ("true", "1", "1.0", "yes")).astype(int)
        if "ExpectedDividend" in g.columns:
            g["ex_div"] = _num(g["ExpectedDividend"]).notna().astype(int)
        g["target_fwd1"] = ac.shift(-1) / ac - 1          # 翌日リターン（目的変数）
        out.append(g)

    res = pd.concat(out, ignore_index=True) if out else pd.DataFrame()
    # 日付内で将来リターンをランク化（コンペ流の順位ターゲット）
    if "target_fwd1" in res.columns and len(res):
        res["target_rank"] = res.groupby("date")["target_fwd1"].rank(pct=True)
    return res


def feature_legend():
    """特徴量の意味を1枚の表で返す（出力に同梱する説明シート用）。"""
    rows = [
        ("adj_close", "調整後終値（分割調整。AdjustmentFactorがあれば累積適用）"),
        ("ret_1/5/20/60", "各期間の価格リターン（調整後終値ベース）"),
        ("logret_1", "1日対数リターン"),
        ("vol_20/60", "対数リターンのローリング標準偏差×√252（年率ボラティリティ）"),
        ("ma_5/25/75", "調整後終値の移動平均"),
        ("pxma_5/25/75", "終値 ÷ 移動平均（トレンド乖離）"),
        ("volma_20", "出来高 ÷ 20日平均出来高（出来高急増の指標）"),
        ("turnover / tovma_20", "売買代金（終値×出来高）／その20日平均比"),
        ("hl_range", "(高値−安値)÷終値（日中値幅）"),
        ("gap", "(始値 ÷ 前日終値)−1（寄付きギャップ）"),
        ("adj_event", "調整イベント（分割・併合・配当落ち等でAdjustmentFactor≠1の日＝1。AdjustmentFactorがある時のみ）"),
        ("sv_flag", "監理・整理等フラグ（元データにSupervisionFlag列がある時のみ出力。無ければ列ごと省略）"),
        ("ex_div", "権利落ち予定（元データにExpectedDividend列がある時のみ出力。無ければ列ごと省略）"),
        ("target_fwd1", "翌日リターン＝目的変数（予測対象）。各銘柄の最新日は定義上必ず欠損＝学習時に除外する"),
        ("target_rank", "日付内での将来リターン順位（0〜1、コンペ流ランクターゲット）"),
    ]
    note = pd.DataFrame([
        ("※履歴不足で全欠損になる列", "ma_75/pxma_75・vol_60・ret_60 等の長期指標は、その窓日数ぶんの履歴が無い銘柄では計算不能。"
                              "本ツールは全欠損の列を出力から自動的に除外し、別シート『充足率』に各列の有効件数を出す。"),
        ("推奨履歴", "長期指標まで埋めるなら1銘柄あたり75営業日以上（できれば1年＝約250日）。"
                 "日次実行の蓄積で自動的に増える。即座に増やすなら手持ち株価の『データを注入』が最短。"),
    ], columns=["特徴量", "意味"])
    return pd.concat([pd.DataFrame(rows, columns=["特徴量", "意味"]), note], ignore_index=True)


# ── 出力整形：全欠損列の除外・充足率レポート・履歴日数 ───────────────────────────
IDENTITY = ("code", "date", "open", "high", "low", "close", "volume", "adj_close",
            "AdjustmentFactor", "SupervisionFlag", "ExpectedDividend")


def feature_columns(res):
    """build_features が付与しうる特徴量列のうち、res に実在するものを順序付きで返す。"""
    gen = [f"ret_{h}" for h in RET_HORIZONS] + ["logret_1"]
    gen += [f"vol_{w}" for w in VOL_WINDOWS]
    for w in MA_WINDOWS:
        gen += [f"ma_{w}", f"pxma_{w}"]
    gen += ["volma_20", "turnover", "tovma_20", "hl_range", "gap", "adj_event",
            "sv_flag", "ex_div", "target_fwd1", "target_rank"]
    return [c for c in gen if c in res.columns]


def coverage(res):
    """各特徴量の有効件数と充足率（%）を返す。履歴不足の可視化用（出力シート）。"""
    cols = feature_columns(res)
    n = len(res) or 1
    rows = [(c, int(res[c].notna().sum()), round(res[c].notna().sum() / n * 100, 2)) for c in cols]
    return pd.DataFrame(rows, columns=["特徴量", "有効件数", "充足率%"])


def prune_sparse(res, min_rate=0.0):
    """特徴量列のうち有効率が min_rate 以下（既定=全欠損）の列を落とす。(残したdf, 落とした列名) を返す。
    code/date/生の株価列は常に残す。"""
    if res is None or len(res) == 0:
        return res, []
    n = len(res)
    drop = [c for c in feature_columns(res) if res[c].notna().sum() / n <= min_rate]
    return (res.drop(columns=drop) if drop else res), drop


def code_history(df):
    """銘柄ごとの保有日数・期間を返す（履歴不足の点検用）。"""
    d = df.copy()
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    d = d.dropna(subset=["date"])
    if not len(d):
        return pd.DataFrame(columns=["code", "日数", "開始", "終了"])
    h = d.groupby("code")["date"].agg(日数="count", 開始="min", 終了="max").reset_index()
    h["開始"] = h["開始"].dt.strftime("%Y-%m-%d")
    h["終了"] = h["終了"].dt.strftime("%Y-%m-%d")
    return h.sort_values("日数").reset_index(drop=True)


def sharpe_eval(df, pred_col, ret_col="target_fwd1", date_col="date", k=200):
    """予測スコアで日次ロング・ショート（上位k 買い／下位k 売り）を組んだときの
    スプレッド平均リターンとそのSharpe（年率）を返す。コンペの採点方式の簡易版。

    返り値: {"日数", "平均日次スプレッド", "日次std", "Sharpe(年率)"}。"""
    if df is None or pred_col not in df.columns or ret_col not in df.columns:
        return {"error": "予測列または実リターン列がありません"}
    # pred_col と ret_col が同じ場合も壊れないよう、明示的に別名の列を作る
    d = pd.DataFrame({
        "_date": df[date_col].to_numpy(),
        "_pred": pd.to_numeric(df[pred_col], errors="coerce").to_numpy(),
        "_ret": pd.to_numeric(df[ret_col], errors="coerce").to_numpy(),
    }).dropna()
    daily = []
    for _, g in d.groupby("_date"):
        if len(g) < 2:
            continue
        kk = min(k, len(g) // 2)
        if kk < 1:
            continue
        g = g.sort_values("_pred", ascending=False)
        long_r = g["_ret"].head(kk).mean()
        short_r = g["_ret"].tail(kk).mean()
        daily.append(long_r - short_r)
    if not daily:
        return {"error": "評価できる日がありません"}
    s = pd.Series(daily, dtype=float)
    sd = s.std(ddof=1)
    sharpe = (s.mean() / sd * np.sqrt(TRADING_DAYS)) if sd and np.isfinite(sd) else 0.0
    return {
        "日数": int(len(s)),
        "平均日次スプレッド": float(s.mean()),
        "日次std": float(sd) if np.isfinite(sd) else 0.0,
        "Sharpe(年率)": float(sharpe),
    }
