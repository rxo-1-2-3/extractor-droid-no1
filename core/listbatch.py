# -*- coding: utf-8 -*-
"""「ストップ高ストップ安予想 一覧」の抽出ボタン（batch_list 系の8モード）の定義。

利用者が決めた一覧（2026-12-24。147枚・J-Quants は無し）を取るための一括。
取得先ごとに更新の時間が違うので、押す時間帯ごとに中身を分けてある。
ここは表だけを持つ（通信も DB も触らない）。settings.py が MODES に足す。

  ・証券コードが要る JPX株価情報・JPX銘柄詳細は、画面の証券コード欄のコードだけを取る
    （ticker_field）。欄が空なら、その2つだけ飛ばす。
  ・「JPX クオート詳細」は入れない。JPX株価情報と同じ公式JSON（1銘柄1回）から作っていて、
    項目も日数も同じ（tests/test_listbatch.py で比べている）。クオート詳細だけがしていた
    「株価DBへの保存」（横結合マスターが読む）は、jpxquote_save_prices で JPX株価情報にさせる。
  ・場中は同じ日に何度も取り直すので、当日の原本は使い回さない（reuse_raw=False）。
"""

# ── Japannext 詳細の項目を、時間帯で分ける ──────────────────────────────────
_SESSIONS_DAY = ("昼", "昼X", "Uマーケット昼")
JPTS_DAY_LIVE = [f"{kind}_{s}" for kind in
                 ("相場情報", "歩み値", "トップランキング", "マーケットムーバー", "空売り規制CB")
                 for s in _SESSIONS_DAY]
JPTS_NIGHT_LIVE = [f"{kind}_夜" for kind in
                   ("相場情報", "歩み値", "トップランキング", "マーケットムーバー", "空売り規制CB")]
JPTS_DAY_BASE = (["Japannext銘柄マスター_昼"]
                 + [f"{kind}_{s}" for kind in ("銘柄ディレクトリ", "売買単位調整") for s in _SESSIONS_DAY])
JPTS_NIGHT_BASE = ["Japannext銘柄マスター_夜", "銘柄ディレクトリ_夜", "売買単位調整_夜"]
JPTS_CREDIT = ["信用情報_除外", "信用情報_選定", "信用情報_選定_貸借", "信用情報_除外_貸借",
               "信用規制_日次", "信用規制_委託保証金", "信用規制_貸株", "信用規制_特別",
               "信用規制_日次_解除", "信用規制_委託保証金_解除", "信用規制_貸株_解除",
               "Web信用情報", "信用残高_日次", "信用残高_全体", "信用残高_合計"]
JPTS_STATS = ["売買代金別", "市場シェア別", "ヒストリカル売買代金"]
JPTS_FSA_DAY = ["FSA日報_株式", "FSA日報_JGB", "FSA四本値_Uマーケット昼", "FSA四本値_昼X",
                "FSA四本値_昼", "FSA四本値_JGB"]
JPTS_FSA_NIGHT = ["FSA四本値_夜"]

JAX_DAY = ["JAX_全銘柄_デイ", "JAX_売買停止銘柄_デイ", "JAX_空売り規制トリガー抵触_デイ",
           "JAX_PTS信用取引禁止銘柄", "JAX_銘柄一覧API_デイ"]

KABUTAN_DAY = ["PTS昼_値上がり率", "PTS昼_値下がり率", "PTS昼_売買代金", "PTS昼_出来高"]
KABUTAN_NIGHT = ["PTS夜_値上がり率", "PTS夜_値下がり率", "PTS夜_売買代金", "PTS夜_出来高"]

MERGES = ["merge_pts", "merge"]          # 取り終わってから作る（いつも最後）
_LIVE = ["pts", "kabutan_night", "tvscan", "tdnet", "jax", "jpts", "jpxquote"]


def _mode(label, desc, modes, *, kabutan, jpts=None, jax=None, opts=None):
    fresh = {"jpxquote_range": "all", "jpxquote_save_prices": True, "reuse_raw": False}
    batch_opts = {"jpxquote": fresh,
                  "kabutan_night": {"kabutan_items": list(kabutan)},
                  "jpts": {"skip_fetched": False}}
    for child, extra in (opts or {}).items():
        batch_opts[child] = {**batch_opts.get(child, {}), **extra}
    items = {}
    if jpts:
        items["jpts"] = list(jpts)
    if jax:
        items["jax"] = list(jax)
    return {
        "label": label, "desc": desc, "tickers": False, "engine": "batch",
        "period": False, "sec_per_item": 0,
        "batch_modes": list(modes) + MERGES,
        "batch_items": items, "batch_opts": batch_opts,
        "ticker_field": True,              # 画面の証券コード欄を子モードに渡す（空なら飛ばす）
        "batch_db_export": False,
    }


def _live(label, desc):
    """場中〜大引けのボタン。中身は同じで、押した時点の値を取る。途中からの再開はしない
    （前に押したときの値と混ざるため）。"""
    return _mode(label, desc, _LIVE, kabutan=KABUTAN_DAY, jpts=JPTS_DAY_LIVE, jax=JAX_DAY,
                 opts={"jpxquote": {"resume_enabled": False}})


_LIVE_DESC = "PTS（Japannext・JAX・株探の昼）・TradingView・TDnet・JPX株価情報（証券コード欄の銘柄）→まとめ"

LIST_MODES = {
    "batch_list": _mode(
        "一覧 一括", "一覧の全部を、押した時点の内容でまとめて取得。最後にPTSまとめ・横結合マスターを作る",
        ["pts", "kabutan_night", "tvscan", "tdnet", "taisyaku", "karauri", "jpxnews",
         "odx", "jax", "jpts", "jpxquote", "jpxdetail"],
        kabutan=KABUTAN_DAY + KABUTAN_NIGHT),
    "batch_list_evening": _mode(
        "一覧 夕方", "18:30以降の目安。日証金・空売り機関・ODX・JAX・Japannextの昼の確定分・信用残・JPXニュース・TDnet→まとめ",
        ["pts", "kabutan_night", "tdnet", "taisyaku", "karauri", "jpxnews", "odx", "jax", "jpts", "jpxquote"],
        kabutan=KABUTAN_DAY,
        jpts=JPTS_DAY_LIVE + JPTS_DAY_BASE + JPTS_NIGHT_BASE + JPTS_FSA_DAY + JPTS_CREDIT + JPTS_STATS),
    "batch_list_morning": _mode(
        "一覧 翌朝", "6:00以降の目安。株探の夜・Japannextの夜の確定分・JAX・ODX・日証金・空売り機関・前営業日からのTDnet・JPX銘柄詳細→まとめ",
        ["kabutan_night", "tdnet", "taisyaku", "karauri", "jpxnews", "odx", "jax", "jpts",
         "jpxquote", "jpxdetail"],
        kabutan=KABUTAN_NIGHT,
        jpts=(JPTS_NIGHT_LIVE + JPTS_NIGHT_BASE + JPTS_DAY_BASE + JPTS_FSA_NIGHT + JPTS_FSA_DAY
              + JPTS_CREDIT + JPTS_STATS),
        opts={"tdnet": {"tdnet_span": "since_prev_business"},
              "jpts": {"jpts_require_prev": ["FSA四本値_夜", "FSA四本値_昼"]}}),
    "batch_list_am_open": _live("一覧 前場の始まり", "9:20以降の目安（JPXは15分・TradingViewは20分遅れ）。" + _LIVE_DESC),
    "batch_list_am_close": _live("一覧 前場の終わり", "11:50以降の目安。" + _LIVE_DESC),
    "batch_list_pm": _live("一覧 後場（始まり〜終わり）", "12:50〜15:30の間、押した時点の値。" + _LIVE_DESC),
    "batch_list_close": _live("一覧 大引け", "15:50以降の目安。" + _LIVE_DESC),
    "batch_list_after": _mode(
        "一覧 大引け後", "17:00以降の目安。PTS昼の最終値・TradingView・JPX株価情報・TDnet・空売り機関・JPXニュース→まとめ",
        ["pts", "kabutan_night", "tvscan", "tdnet", "karauri", "jpxnews", "jax", "jpts", "jpxquote"],
        kabutan=KABUTAN_DAY, jpts=JPTS_DAY_LIVE + JPTS_DAY_BASE, jax=JAX_DAY),
}
