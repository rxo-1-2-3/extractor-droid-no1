# -*- coding: utf-8 -*-
"""TradingView 全ジャンル（tvall）で、書かれた言葉（ドル円・ビットコイン・7203）から銘柄を選ぶ。通信はしない。

探し方（1語ずつ）：
  1. ぴったり同じもの … 記号（OANDA:USDJPY）・コード（USDJPY、7203）・銘柄名・暗号通貨のもとのコイン（BTC）
  2. 1 が1つも無いときだけ、銘柄名の一部に入っているもの
日本語の呼び名は、ALIASES で TradingView のコードに直す（TradingView 側の名前が英語のため）。
"""
import re
import unicodedata

from . import tvfx

MAX_WORDS = 50
_COIN = ("coin", "crypto")                 # もとの通貨の番号は XTVCBTC の形。記号が同じだけの別のコインを混ぜない
# 呼び名 → {ジャンル: コード}。コードは 2026-12-30 に本物の一覧で確かめた
ALIASES = {
    **{jp: {"forex": code} for code, jp in tvfx.JP_NAMES.items()},
    **{jp: dict.fromkeys(_COIN, code) for jp, code in {
        "ビットコイン": "BTC", "イーサリアム": "ETH", "リップル": "XRP", "ソラナ": "SOL", "ドージコイン": "DOGE",
        "ライトコイン": "LTC", "ビットコインキャッシュ": "BCH", "カルダノ": "ADA", "ポルカドット": "DOT",
        "ステラルーメン": "XLM", "バイナンスコイン": "BNB", "トロン": "TRX", "チェーンリンク": "LINK",
        "アバランチ": "AVAX", "シバイヌ": "SHIB"}.items()},
    "日経平均": {"index": "NI225"}, "日経平均株価": {"index": "NI225"}, "日経225": {"index": "NI225", "futures": "NK2251!"},
    "ダウ": {"index": "DJI"}, "ダウ平均": {"index": "DJI"}, "ナスダック": {"index": "IXIC"},
    "ナスダック100": {"index": "NDX"}, "S&P500": {"index": "SPX"}, "恐怖指数": {"index": "VIX"}, "ドル指数": {"index": "DXY"},
    "日経先物": {"futures": "NK2251!"}, "日経平均先物": {"futures": "NK2251!"}, "日経225先物": {"futures": "NK2251!"},
    "日経225ミニ": {"futures": "NK225M1!"},
    "金": {"futures": "GC1!"}, "ゴールド": {"futures": "GC1!"}, "銀": {"futures": "SI1!"}, "銅": {"futures": "HG1!"},
    "原油": {"futures": "CL1!"}, "天然ガス": {"futures": "NG1!"},
    "日本国債": {"bond": "JP10"}, "米国債": {"bond": "US10"},
}


def split(text):
    """書かれた文字 → 言葉のリスト。区切りは読点・コンマ・改行。書いた順・重複なし。"""
    words = (w.strip() for w in re.split(r"[,、，;；\n\t]+", str(text or "")))
    return list(dict.fromkeys(w for w in words if w))[:MAX_WORDS]


def key(text):
    """比べるための形。全角・半角、大文字・小文字、空白、/ の違いを無くす。"""
    return re.sub(r"[\s/・]+", "", unicodedata.normalize("NFKC", str(text or ""))).upper()


_ALIASES = {key(k): v for k, v in ALIASES.items()}


def match(genre, words, rows):
    """rows（(記号, コード, 銘柄名のリスト, もとの通貨の番号)）から選ぶ → (記号のリスト, 見つかった言葉の集合)。"""
    rows = [(s, key(s), key(code), {key(n) for n in names if n}, key(base).removeprefix("XTVC")) for s, code, names, base in rows]
    out, hit = {}, set()
    for word in words:
        want = {key(word)}
        code = _ALIASES.get(key(word), {}).get(genre)
        if code:
            want.add(key(code))
        got = [s for s, sym, c, names, base in rows
               if want & ({sym, c} | names) or (genre in _COIN and base in want)]
        if not got and len(key(word)) >= 2:
            got = [s for s, _, _, names, _ in rows if any(key(word) in n for n in names)]
        if got:
            hit.add(word)
            out.update(dict.fromkeys(got))
    return list(out), hit


def homes():
    """画面に渡す：呼び名 → あるジャンル。選んでいないジャンルの言葉を書いたときに知らせるため。"""
    return {k: list(v) for k, v in _ALIASES.items()}
