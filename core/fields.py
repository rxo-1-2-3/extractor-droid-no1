# -*- coding: utf-8 -*-
"""抽出する項目（列）を選ぶ。

やること
  ・モードごと・表ごとに「選べる項目」を出す（実際の実装から取るので定義が二重にならない）
  ・設定で選ばれた項目だけに表を絞る（未設定＝全部。後方互換）
  ・キー列（証券コード・日付など）は選ばれていなくても必ず残す
  ・応答に入っていたのに表に出していない項目を拾って記録する（次に選べるようにするため）

やらないこと
  ・リクエスト数は変わらない。1回の応答に全項目が入っているので、項目を減らしても
    通信は減らない。減るのはファイルの大きさとメモリ。
    （速くする話は cache.py と chunk.py の担当）

設定の形（settings.json）:
  "fields": {"jpxquote": {"JPX株価_日足": ["日付", "高値", "安値"]}}
  空の辞書・空のリスト・キーなし = その表は全項目。
"""

from __future__ import annotations

import json
import os
import threading

from .settings import DATA_DIR

# 選ばれていなくても落とさない列（これが無いと表の意味が消える）
KEY_COLS = ("証券コード", "コード", "銘柄コード", "日付", "決算期", "銘柄名")

# 一度でも出力した表の列を覚えておく置き場。
# 列が実行時に決まるモード（jpxdetail など）でも、1回動かせば選べるようにするため。
SEEN_PATH = os.path.join(DATA_DIR, "field_catalog.json")
_LOCK = threading.Lock()


def _load_seen() -> dict:
    try:
        with open(SEEN_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def remember(mode, sheets) -> None:
    """出力した表の列を覚える。失敗しても抽出は止めない。"""
    if not mode or not sheets:
        return
    try:
        with _LOCK:
            seen = _load_seen()
            per = seen.setdefault(str(mode), {})
            for name, df in sheets.items():
                if str(name).endswith("応答項目一覧"):
                    continue          # 項目の調査用の表。選ぶ対象ではない
                cols = [str(c) for c in getattr(df, "columns", [])]
                if cols:
                    per[str(name)] = cols
            tmp = SEEN_PATH + ".tmp"
            os.makedirs(os.path.dirname(SEEN_PATH), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(seen, f, ensure_ascii=False, indent=1)
            os.replace(tmp, SEEN_PATH)
    except Exception:
        pass


def catalog() -> dict[str, dict[str, list[str]]]:
    """{モード: {表の名前: [選べる項目...]}}。実装側の定義と、前回出力した列を合わせる。"""
    out: dict[str, dict[str, list[str]]] = {}

    try:
        from .jpxquote import _HIST_COLUMNS, _INDEX_FIELDS, _QUOTE_FIELDS
        out["jpxquote"] = {
            "JPX株価_現在値": ["証券コード"] + [n for n, _ in _QUOTE_FIELDS],
            "JPX株価_日足": ["証券コード"] + list(_HIST_COLUMNS),
            "JPX株価_投資指標": ["証券コード"] + [n for n, _ in _INDEX_FIELDS],
        }
    except Exception:
        pass

    try:
        from .jquote import JQUOTE_COLS
        # 表の名前は出力のシート名に合わせる（core/jquote.py は「JPXクオート」で出す）。
        # 以前は「JPXクオート一括」と書いていて、選んだ項目が効かなかった（_OLD_NAMES で読み替える）。
        out["jquote"] = {"JPXクオート": list(JQUOTE_COLS)}
    except Exception:
        pass

    # 前回までに実際に出力した列を足す（実装に定義が無いモードはこれで選べるようになる）
    for mode, per in _load_seen().items():
        if not isinstance(per, dict):
            continue
        dest = out.setdefault(str(mode), {})
        for sheet, cols in per.items():
            if not isinstance(cols, list):
                continue
            have = dest.get(str(sheet)) or []
            dest[str(sheet)] = have + [str(c) for c in cols if str(c) not in have]

    return out


# 以前の表の名前で保存された選択を、今のシート名で読むための対応（新しい名前が無いときだけ使う）。
# 設定ファイルは書き換えない（利用者の settings.json はそのまま読めるようにする）。
_OLD_NAMES = {
    ("jquote", "JPXクオート"): ("JPXクオート一括",),
}


def _wanted(opts, mode, sheet) -> list[str]:
    """設定から、この表で選ばれている項目を取り出す。未設定なら空リスト（＝全部）。"""
    conf = (opts or {}).get("fields")
    if not isinstance(conf, dict):
        return []
    per_mode = conf.get(mode)
    if not isinstance(per_mode, dict):
        return []
    want = per_mode.get(sheet)
    if want is None:
        for old in _OLD_NAMES.get((mode, sheet), ()):
            if per_mode.get(old) is not None:
                want = per_mode.get(old)
                break
    if not isinstance(want, (list, tuple)):
        return []
    return [str(x) for x in want if str(x).strip()]


def pick(opts, mode, sheet, columns) -> list[str]:
    """表の列を、設定で選ばれた順に絞る。

    ・未設定 → 元の列をそのまま（後方互換）
    ・キー列は選ばれていなくても先頭に残す
    ・設定にあるが実際には無い列は無視する（仕様変更で列が消えても落ちない）
    """
    columns = [str(c) for c in columns]
    want = _wanted(opts, mode, sheet)
    if not want:
        return columns
    have = set(columns)
    keys = [c for c in columns if c in KEY_COLS]
    chosen = [c for c in want if c in have and c not in keys]
    if not chosen:
        # 選んだ項目がどれも実際には無い（列名が変わった等）。
        # キー列だけの中身の無い表を作るより、全部出す方が安全（理念3）。
        return columns
    return keys + chosen


def apply_frames(opts, mode, sheets):
    """{表の名前: DataFrame} の各表を pick() で絞る。列の無い表はそのまま返す。"""
    out = {}
    for name, df in (sheets or {}).items():
        try:
            cols = pick(opts, mode, name, list(df.columns))
            out[name] = df[cols] if list(df.columns) != cols else df
        except Exception:
            out[name] = df
    return out


def dropped(opts, mode, sheet, columns) -> list[str]:
    """絞り込みで出力から外れる列。ログに出して気づけるようにするため。"""
    kept = set(pick(opts, mode, sheet, columns))
    return [str(c) for c in columns if str(c) not in kept]


# ── 応答に入っていた項目を拾う ───────────────────────────────────────────
#  stock_list が高値・安値を返すのかは実機の応答でしか分からない。
#  取るたびに「応答に入っていたキー」を集めて表に出し、次はそれを選べるようにする。

def collect_keys(seen: dict, record, mapped_keys=()) -> dict:
    """record（1件ぶんの dict）のキーを seen に積む。mapped_keys は既に表に出している分。"""
    if not isinstance(record, dict):
        return seen
    mapped = set(mapped_keys)
    for k, v in record.items():
        if isinstance(v, (dict, list)):
            continue
        key = str(k)
        hit = seen.setdefault(key, {"キー": key, "表に出している": "はい" if key in mapped else "いいえ",
                                    "件数": 0, "値の例": ""})
        hit["件数"] += 1
        if not hit["値の例"] and v not in (None, ""):
            hit["値の例"] = str(v)[:40]
    return seen


def keys_frame(seen: dict):
    """collect_keys で集めたものを、未マップを上に並べた表にする。"""
    import pandas as pd
    rows = sorted(seen.values(), key=lambda r: (r["表に出している"] == "はい", r["キー"]))
    if not rows:
        return None
    return pd.DataFrame(rows)
