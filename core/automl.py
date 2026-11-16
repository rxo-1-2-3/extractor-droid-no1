# -*- coding: utf-8 -*-
"""ホワイトボックス自動機械学習（規格書2.4）。

scikit-learn の Pipeline と GridSearchCV で、回帰/分類タスクの最適モデルを自動探索する。
推論はすべてコードで定義（ブラックボックスの外部AIに投げない）。最良モデルと、各特徴量の
重要度（Feature Importance）を保存する。

対象モデル: ロジスティック/線形回帰・ランダムフォレスト・勾配ブースティング
（LightGBM があれば採用、無ければ sklearn の GradientBoosting）。
評価指標: 分類=ROC-AUC(2値)/F1(多クラス)、回帰=RMSE。
"""

import os
import time

import numpy as np
import pandas as pd

from .settings import OUT_DIR


def _num(s):
    return pd.to_numeric(s.astype(str).str.replace(",", "", regex=False), errors="coerce")


def _infer_task(y):
    """目的変数から分類/回帰を推定する。"""
    yn = _num(y)
    if yn.notna().mean() >= 0.95:
        u = yn.dropna().nunique()
        if u <= 10 and (yn.dropna() % 1 == 0).all():
            return "classification"
        return "regression"
    return "classification"


def _split_features(df, target):
    feats = [c for c in df.columns if c != target]
    num, cat = [], []
    for c in feats:
        s = df[c]
        if _num(s).notna().mean() >= 0.8:
            num.append(c)
        elif 1 < s.nunique(dropna=True) <= 50:      # 高カーディナリティ列はOneHot爆発回避で除外
            cat.append(c)
    return num, cat


def _candidates(task):
    from sklearn.ensemble import (GradientBoostingClassifier, GradientBoostingRegressor,
                                  RandomForestClassifier, RandomForestRegressor)
    from sklearn.linear_model import LogisticRegression, Ridge
    try:
        from lightgbm import LGBMClassifier, LGBMRegressor
        has_lgbm = True
    except Exception:
        has_lgbm = False

    if task == "classification":
        c = {
            "ロジスティック回帰": (LogisticRegression(max_iter=1000),
                             {"model__C": [0.1, 1.0, 10.0]}),
            "ランダムフォレスト": (RandomForestClassifier(random_state=0),
                             {"model__n_estimators": [100, 300],
                              "model__max_depth": [None, 10]}),
        }
        if has_lgbm:
            c["LightGBM"] = (LGBMClassifier(random_state=0, verbose=-1),
                             {"model__n_estimators": [200, 400]})
        else:
            c["勾配ブースティング"] = (GradientBoostingClassifier(random_state=0),
                                 {"model__n_estimators": [100, 200]})
        return c
    c = {
        "線形回帰(Ridge)": (Ridge(), {"model__alpha": [0.1, 1.0, 10.0]}),
        "ランダムフォレスト": (RandomForestRegressor(random_state=0),
                         {"model__n_estimators": [100, 300],
                          "model__max_depth": [None, 10]}),
    }
    if has_lgbm:
        c["LightGBM"] = (LGBMRegressor(random_state=0, verbose=-1),
                         {"model__n_estimators": [200, 400]})
    else:
        c["勾配ブースティング"] = (GradientBoostingRegressor(random_state=0),
                             {"model__n_estimators": [100, 200]})
    return c


def _preprocessor(num, cat):
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler
    tx = []
    if num:
        tx.append(("num", Pipeline([("imp", SimpleImputer(strategy="median")),
                                    ("sc", StandardScaler())]), num))
    if cat:
        try:
            ohe = OneHotEncoder(handle_unknown="ignore", sparse_output=False)
        except TypeError:
            ohe = OneHotEncoder(handle_unknown="ignore", sparse=False)
        tx.append(("cat", Pipeline([("imp", SimpleImputer(strategy="most_frequent")),
                                    ("oh", ohe)]), cat))
    return ColumnTransformer(tx)


_DATE_COL_NAMES = ("date", "日付", "対象日", "取引日", "発生日", "basedate")


def _date_col(df, target):
    """日付らしき列を1つ検出する（時系列分割に使う。目的変数自体は対象外）。

    core/features.py が作る表は列名 `date` で日付を持つ（target_fwd1=翌日リターンのような
    未来方向の目的変数と一緒に使われる）。この列が見つかれば時系列分割に使う。"""
    for c in df.columns:
        if c == target:
            continue
        if str(c).strip().lower() in _DATE_COL_NAMES:
            parsed = pd.to_datetime(df[c], errors="coerce")
            if parsed.notna().mean() >= 0.95:
                return c
    return None


def run(df, target, task="auto", max_rows=20000):
    """最適モデルを探索し、指標・特徴量重要度を返す。モデルと重要度はファイル保存する。

    date/日付/対象日/取引日/発生日のいずれかの列があれば、古い日付75%で学習→新しい日付25%で
    検証する時系列分割を使う。目的変数が「翌日リターン」のような未来方向の予測（例: core/features.py
    の target_fwd1）の場合、ランダム分割だと同じ日付の別銘柄が学習と検証の両方に混ざり、
    実際の予測力より良く見える＝未来データが学習側に漏れるのと同じ結果になるため。
    date列が無い（＝銘柄横断の時系列構造が分からない）場合のみ、従来のランダム分割にフォールバックする。
    """
    from sklearn.model_selection import GridSearchCV, train_test_split
    from sklearn.pipeline import Pipeline

    if target not in df.columns:
        return {"error": f"目的変数「{target}」が見つかりません"}
    data = df.copy()

    date_col = _date_col(data, target)
    dates = pd.to_datetime(data[date_col], errors="coerce") if date_col else None

    if len(data) > max_rows:
        if dates is not None:
            # 日付がある場合は直近側を優先して残す（古い方から間引く）。
            keep = dates.sort_values(na_position="first").index[-max_rows:]
            data = data.loc[keep]
            dates = dates.loc[keep]
        else:
            data = data.sample(max_rows, random_state=0)

    if task == "auto":
        task = _infer_task(data[target])
    y = data[target]
    if task == "classification":
        y = y.astype(str)
        if y.nunique() < 2:
            return {"error": "分類には2クラス以上必要です"}
    else:
        y = _num(y)
    ok = y.notna()
    data, y = data[ok.values], y[ok.values]
    if dates is not None:
        dates = dates[ok.values]

    num, cat = _split_features(data, target)
    if date_col in num:
        num.remove(date_col)
    if date_col in cat:
        cat.remove(date_col)
    if not num and not cat:
        return {"error": "説明変数に使える列がありません"}
    X = data[num + cat]

    if dates is not None and dates.notna().mean() >= 0.95 and dates.nunique() >= 4:
        order = dates.sort_values().index
        cut = int(len(order) * 0.75)
        train_idx, test_idx = order[:cut], order[cut:]
        Xtr, Xte, ytr, yte = X.loc[train_idx], X.loc[test_idx], y.loc[train_idx], y.loc[test_idx]
        split_method = (f"時系列分割（{date_col}の古い側75%で学習→新しい側25%で検証。"
                         f"未来の日付データが学習側に混ざらない）")
    else:
        strat = y if task == "classification" and y.value_counts().min() >= 2 else None
        Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.25, random_state=0, stratify=strat)
        split_method = ("ランダム分割（date列が無い/不十分なため時系列分割不可。"
                         "翌日リターンのような未来方向の目的変数では、同じ日付の別銘柄が学習/検証"
                         "両方に入りうるため、この場合の精度は実運用より楽観的な値になりうる）")

    multiclass = task == "classification" and y.nunique() > 2
    scoring = "f1_weighted" if multiclass else ("roc_auc" if task == "classification" else
                                                "neg_root_mean_squared_error")
    pre = _preprocessor(num, cat)
    best = None
    leaderboard = []
    for mname, (est, grid) in _candidates(task).items():
        pipe = Pipeline([("pre", pre), ("model", est)])
        try:
            gs = GridSearchCV(pipe, grid, scoring=scoring, cv=3, n_jobs=-1, error_score="raise")
            gs.fit(Xtr, ytr)
        except Exception as e:
            leaderboard.append({"model": mname, "cv_score": None, "error": str(e)[:60]})
            continue
        leaderboard.append({"model": mname, "cv_score": round(float(gs.best_score_), 4)})
        if best is None or gs.best_score_ > best["cv_score_raw"]:
            best = {"name": mname, "est": gs.best_estimator_,
                    "cv_score_raw": gs.best_score_, "params": gs.best_params_}
    if best is None:
        return {"error": "モデル探索に失敗しました", "leaderboard": leaderboard}

    metrics = _metrics(best["est"], Xte, yte, task, multiclass)
    importances = _importances(best["est"], num, cat, Xte, yte)

    ts = time.strftime("%Y%m%d_%H%M%S")
    stem = f"automl_{task}_{ts}"
    model_path = os.path.join(OUT_DIR, stem + ".pkl")
    imp_path = os.path.join(OUT_DIR, stem + "_importance.csv")
    try:
        import joblib
        joblib.dump(best["est"], model_path)
    except Exception:
        model_path = None
    if importances:
        pd.DataFrame(importances).to_csv(imp_path, index=False, encoding="utf-8-sig")
    else:
        imp_path = None

    return {"task": task, "target": target, "best_model": best["name"],
            "best_params": {k.replace("model__", ""): v for k, v in best["params"].items()},
            "scoring": scoring, "cv_score": round(float(best["cv_score_raw"]), 4),
            "metrics": metrics, "leaderboard": leaderboard,
            "importances": importances[:30], "n_rows": int(len(data)),
            "features": {"numeric": num, "categorical": cat},
            "split_method": split_method, "date_col": date_col,
            "model_file": os.path.basename(model_path) if model_path else None,
            "importance_file": os.path.basename(imp_path) if imp_path else None}


def _metrics(est, Xte, yte, task, multiclass):
    from sklearn import metrics as M
    out = {}
    pred = est.predict(Xte)
    if task == "classification":
        out["accuracy"] = round(float(M.accuracy_score(yte, pred)), 4)
        out["f1"] = round(float(M.f1_score(yte, pred, average="weighted")), 4)
        if not multiclass:
            try:
                proba = est.predict_proba(Xte)[:, 1]
                out["roc_auc"] = round(float(M.roc_auc_score(yte.astype(str) == str(sorted(set(yte.astype(str)))[-1]), proba)), 4)
            except Exception:
                pass
    else:
        yt = pd.to_numeric(yte, errors="coerce")
        out["rmse"] = round(float(np.sqrt(M.mean_squared_error(yt, pred))), 4)
        out["mae"] = round(float(M.mean_absolute_error(yt, pred)), 4)
        out["r2"] = round(float(M.r2_score(yt, pred)), 4)
    return out


def _importances(est, num, cat, Xte, yte):
    """最良モデルの特徴量重要度。木系は feature_importances_、線形は係数、無ければ順列重要度。"""
    try:
        pre = est.named_steps["pre"]
        names = list(pre.get_feature_names_out())
    except Exception:
        names = (num or []) + (cat or [])
    model = est.named_steps.get("model")
    vals = None
    if hasattr(model, "feature_importances_"):
        vals = np.asarray(model.feature_importances_, dtype=float)
    elif hasattr(model, "coef_"):
        coef = np.asarray(model.coef_, dtype=float)
        vals = np.abs(coef).ravel() if coef.ndim == 1 else np.abs(coef).mean(axis=0)
    if vals is None or len(vals) != len(names):
        try:
            from sklearn.inspection import permutation_importance
            r = permutation_importance(est, Xte, yte, n_repeats=5, random_state=0, n_jobs=-1)
            vals, names = r.importances_mean, (num or []) + (cat or [])
        except Exception:
            return []
    order = np.argsort(vals)[::-1]
    tot = float(np.sum(np.abs(vals))) or 1.0
    return [{"feature": str(names[i]), "importance": round(float(vals[i]), 5),
             "ratio": round(float(abs(vals[i]) / tot), 4)} for i in order]
