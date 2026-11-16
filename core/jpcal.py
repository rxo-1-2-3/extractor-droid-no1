# -*- coding: utf-8 -*-
"""東京証券取引所の休場日カレンダー（外部ライブラリなし・ネット通信なし）。

休場日 = 土日 ＋ 国民の祝日（振替休日・国民の休日を含む）＋ 年末年始（12/31・1/1〜1/3）。
2000年以降の祝日法の変更（ハッピーマンデー、山の日、天皇誕生日の移動、2019年の即位関連、
2020・2021年の東京五輪に伴う移動）を反映。春分・秋分は 1980〜2099年の近似式（国立天文台の公表値と一致）。
将来、祝日法が変わったら _FIXED / _special を直す。設定の holidays（臨時休場など）は呼び出し側で足す。
"""

import datetime as _dt
from functools import lru_cache


def _nth_monday(y, m, n):
    d = _dt.date(y, m, 1)
    d += _dt.timedelta(days=(7 - d.weekday()) % 7)        # 最初の月曜
    return d + _dt.timedelta(weeks=n - 1)


def _shunbun(y):
    return int(20.8431 + 0.242194 * (y - 1980) - int((y - 1980) / 4))


def _shubun(y):
    return int(23.2488 + 0.242194 * (y - 1980) - int((y - 1980) / 4))


def _base(y):
    """振替・国民の休日を入れる前の祝日 {date: 名前}。"""
    D = _dt.date
    h = {D(y, 1, 1): "元日", D(y, 2, 11): "建国記念の日", D(y, 5, 3): "憲法記念日",
         D(y, 5, 5): "こどもの日", D(y, 11, 3): "文化の日", D(y, 11, 23): "勤労感謝の日",
         D(y, 3, _shunbun(y)): "春分の日", D(y, 9, _shubun(y)): "秋分の日"}
    h[D(y, 4, 29)] = "昭和の日" if y >= 2007 else "みどりの日"
    if y >= 2007:
        h[D(y, 5, 4)] = "みどりの日"
    h[_nth_monday(y, 1, 2) if y >= 2000 else D(y, 1, 15)] = "成人の日"
    if y <= 2018:
        h[D(y, 12, 23)] = "天皇誕生日"
    elif y >= 2020:
        h[D(y, 2, 23)] = "天皇誕生日"
    # 海の日
    if y == 2020:
        h[D(y, 7, 23)] = "海の日"
    elif y == 2021:
        h[D(y, 7, 22)] = "海の日"
    elif y >= 2003:
        h[_nth_monday(y, 7, 3)] = "海の日"
    elif y >= 1996:
        h[D(y, 7, 20)] = "海の日"
    # 敬老の日
    h[_nth_monday(y, 9, 3) if y >= 2003 else D(y, 9, 15)] = "敬老の日"
    # 体育の日／スポーツの日
    if y == 2020:
        h[D(y, 7, 24)] = "スポーツの日"
    elif y == 2021:
        h[D(y, 7, 23)] = "スポーツの日"
    elif y >= 2000:
        h[_nth_monday(y, 10, 2)] = "スポーツの日" if y >= 2020 else "体育の日"
    else:
        h[D(y, 10, 10)] = "体育の日"
    # 山の日
    if y == 2020:
        h[D(y, 8, 10)] = "山の日"
    elif y == 2021:
        h[D(y, 8, 8)] = "山の日"
    elif y >= 2016:
        h[D(y, 8, 11)] = "山の日"
    # 2019年 即位関連
    if y == 2019:
        h[D(y, 5, 1)] = "天皇の即位の日"
        h[D(y, 10, 22)] = "即位礼正殿の儀の行われる日"
    return h


@lru_cache(maxsize=None)
def holidays(y):
    """その年の国民の祝日（振替休日・国民の休日を含む） {date: 名前}。"""
    h = dict(_base(y))
    # 振替休日：祝日が日曜なら、その後の最初の「祝日でない日」（2007年以降。それ以前は月曜＝同じ結果）
    for d in sorted(list(h)):
        if d.weekday() == 6:
            s = d + _dt.timedelta(days=1)
            while s in h:
                s += _dt.timedelta(days=1)
            h.setdefault(s, "振替休日")
    # 国民の休日：前後を祝日に挟まれた平日
    for d in sorted(list(h)):
        mid = d + _dt.timedelta(days=1)
        if mid not in h and (d + _dt.timedelta(days=2)) in h and mid.weekday() != 6:
            h[mid] = "国民の休日"
    return h


def _as_date(d):
    if isinstance(d, _dt.datetime):
        return d.date()
    if isinstance(d, _dt.date):
        return d
    return _dt.date.fromisoformat(str(d)[:10])


def closed_reason(d, extra=None):
    """東証の休場日なら理由（例「土曜日」「元日」「年末年始」）、取引日なら None。
    extra: 臨時休場など追加の休場日（"YYYY-MM-DD" の集まり）。"""
    d = _as_date(d)
    if extra and d.isoformat() in extra:
        return "設定の休業日"
    if d.weekday() == 5:
        return "土曜日"
    if d.weekday() == 6:
        return "日曜日"
    name = holidays(d.year).get(d)
    if name:
        return name
    if (d.month == 12 and d.day == 31) or (d.month == 1 and d.day in (2, 3)):
        return "年末年始"
    return None


def is_trading_day(d, extra=None):
    return closed_reason(d, extra) is None
