# -*- coding: utf-8 -*-
"""Yahoo Finance chart API 日本株日足取得（長期履歴は1年ごとに分割）。

A列=証券コード / B列=銘柄名 / C列=日付 / D～I列=OHLCV・調整後終値。
タブ名=(証券コード)(銘柄名)日足。

安全方針: ホスト別の既存 _throttle、1.5秒未満にしない、403/429で全体停止、
生JSONを解析/DB書込より先に保存、逐次処理、異常周期データをDBに書かない。

設定: job.opts['ychart_range'] = '1y'（既定）/ '2y' / '5y' / '10y' / 'max' など。
     2y/5y/10y/max では日足を約1年ごとに区切って取得する。
     max は Yahoo が返す firstTradeDate（最初の取引日）を起点にする。
     追加設定: ychart_start_date='YYYY-MM-DD', ychart_end_date='YYYY-MM-DD'
     の両方を指定するとこの区間を日足で取得する（終了日を含む）。

理念: 標準UA・ホスト別1.5秒ゲート(_throttle)・429/403で停止・生JSON保存・並列化しない。
注意: データセンタIP(クラウドCI)だと429になりやすい。自宅/自サーバIP前提。既定オフ（gate: ychart_enabled）。
日付はJST基準（東証はサマータイムなし）。サーバーのローカル時刻に依存しないよう明示的にJSTへ変換する。
東証の休場日（土日・祝日・年末年始。core/jpcal と設定の holidays）の行は保存しない
（Yahooは古い期間で休場日に「出来高0・前日と同値」の埋め草を返すことがあり、値動き0%の日が混ざるため）。
max の起点は 2000-01-01 より前にしない（それ以前はYahooに日足が無く、空のリクエストが増えるだけ）。
"""

import datetime as _dt
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd

from . import jpcal, store
from .settings import UA
from .utils import safe_sheet_name, to_num

YCHART = 'https://query1.finance.yahoo.com/v8/finance/chart/'
_H = {'User-Agent': UA, 'Accept': 'application/json'}
_JST = _dt.timezone(_dt.timedelta(hours=9))
_MAX_FLOOR = _dt.date(2000, 1, 1)
_EXPORT_COLUMNS = [
    '証券コード', '銘柄名', '日付', '始値', '高値', '安値', '終値', '出来高', '調整後終値'
]


class _AccessBlocked(RuntimeError):
    """403/429。以後のリクエストを一切行わない。"""


def _bare(code):
    return str(code).split('.')[0].strip().upper()


def _fetch(code, rng=None, interval='1d', timeout=20, period1=None, period2=None):
    """日足intervalを明示し、既存ゲートを利用する。"""
    from .bulk import _throttle, _GET_MAX_BYTES

    symbol = f'{_bare(code)}.T'
    params = {'interval': interval}
    if period1 is not None and period2 is not None:
        params.update(period1=int(period1), period2=int(period2))
    else:
        params['range'] = rng or '1y'
    url = f'{YCHART}{urllib.parse.quote(symbol)}?{urllib.parse.urlencode(params)}'
    from .bulk import _note_error_url, _retry_transient_get
    request = urllib.request.Request(url, headers=_H)

    def read():
        _throttle(url)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read(_GET_MAX_BYTES + 1)

    try:
        raw = _retry_transient_get(read)
    except urllib.error.HTTPError as exc:
        _note_error_url(url, f'HTTP {exc.code}', 'yahoo')
        if exc.code in (403, 429):
            raise _AccessBlocked(f'アクセス制限({exc.code})を検知。全取得を停止します') from exc
        raise
    except Exception as exc:
        _note_error_url(url, f'{type(exc).__name__}: {str(exc)[:80]}', 'yahoo')
        raise
    if len(raw) > _GET_MAX_BYTES:
        raise ValueError('取得データがサイズ上限を超えました。サイズ上限は変更せず、この区間を中止します')
    return raw


def _extract_result(raw):
    data = json.loads(raw.decode('utf-8', 'replace'))
    chart = data.get('chart') or {}
    results = chart.get('result') or []
    if not results or not results[0]:
        err = chart.get('error') or {}
        raise ValueError(err.get('description') or 'チャートデータがありません')
    return results[0]


def _monthly_like(dates):
    """少なくとも3つの約月間隔が続く場合は、日足ではないと判定。"""
    dates = sorted({_dt.date.fromisoformat(date) for date in dates})
    streak = 0
    for prev, curr in zip(dates, dates[1:]):
        gap = (curr - prev).days
        streak = streak + 1 if 20 <= gap <= 40 else 0
        if streak >= 3:
            return True
    return False


def _read_rows(result, begin=None, end_exclusive=None, extra_closed=None, skipped=None):
    meta = result.get('meta') or {}
    granularity = str(meta.get('dataGranularity') or '').lower()
    if granularity and granularity != '1d':
        raise ValueError(f'日足ではない返却周期: {granularity}')

    timestamps = result.get('timestamp') or []
    indicators = result.get('indicators') or {}
    quote_list = indicators.get('quote') or []
    q = (quote_list[0] or {}) if quote_list else {}
    adj_list = indicators.get('adjclose') or []
    adj = (adj_list[0] or {}).get('adjclose') if adj_list else []
    adj = adj or []

    def value(key, i):
        items = q.get(key) or []
        return items[i] if i < len(items) else None

    records = []
    for i, stamp in enumerate(timestamps):
        day = _dt.datetime.fromtimestamp(int(stamp), tz=_JST).date()
        if begin is not None and day < begin:
            continue
        if end_exclusive is not None and day >= end_exclusive:
            continue
        if jpcal.closed_reason(day, extra_closed):
            if skipped is not None:
                skipped.append(day.isoformat())         # 休場日の埋め草は保存しない
            continue
        close = to_num(value('close', i))
        if close is None:
            continue
        records.append({
            'date': day.isoformat(),
            'open': to_num(value('open', i)),
            'high': to_num(value('high', i)),
            'low': to_num(value('low', i)),
            'close': close,
            'volume': to_num(value('volume', i)),
            'adj_close': to_num(adj[i] if i < len(adj) else None),
        })
    if _monthly_like([row['date'] for row in records]):
        raise ValueError('約1か月間隔の日付が連続しています。月足混入の可能性があるため保存しません')
    return records


def _start_date_for_range(rng, today):
    """既知の固定期間をカレンダー日数に変換（範囲の境界には余裕を持たせる）。"""
    match = re.fullmatch(r'([1-9][0-9]*)(y|mo)', rng)
    if match:
        qty, unit = int(match.group(1)), match.group(2)
        if unit == 'y':
            return today - _dt.timedelta(days=qty * 366)
        return today - _dt.timedelta(days=qty * 31)
    if rng == 'ytd':
        return _dt.date(today.year, 1, 1)
    return None


def _iter_year_chunks(start, end_exclusive):
    """[start, end) を最長365日で分割。"""
    begin = start
    while begin < end_exclusive:
        end = min(begin + _dt.timedelta(days=365), end_exclusive)
        yield begin, end
        begin = end


def _unix_jst(day):
    return int(_dt.datetime.combine(day, _dt.time.min, tzinfo=_JST).timestamp())


def _resolve_period(job, code, rng, opts, save_raw):
    """期間を決める。maxでも全期間のOHLCを一括取得しない。"""
    today = _dt.datetime.now(_JST).date()
    custom_start, custom_end = opts.get('ychart_start_date'), opts.get('ychart_end_date')
    if custom_start or custom_end:
        if not custom_start or not custom_end:
            raise ValueError('ychart_start_date/ychart_end_date は両方指定してください')
        start = _dt.date.fromisoformat(str(custom_start))
        end_exclusive = _dt.date.fromisoformat(str(custom_end)) + _dt.timedelta(days=1)
        if start >= end_exclusive:
            raise ValueError('指定開始日が終了日より後です')
        return start, end_exclusive

    if rng == 'max':
        # 軽量な1か月レスポンスのメタ情報から上場開始時点を取得。
        raw = _fetch(code, '1mo')
        save_raw('ychart', f'{code}_metadata_1mo', '.json', raw, 0)
        result = _extract_result(raw)
        meta = result.get('meta') or {}
        stamp = meta.get('firstTradeDate')
        if stamp is None:
            raise ValueError('max: firstTradeDateが取得できません。開始日を指定してください')
        start = max(_dt.datetime.fromtimestamp(int(stamp), tz=_JST).date(), _MAX_FLOOR)
        return start, today + _dt.timedelta(days=1)

    # 1y以下は元コードどおり1回だけ取得する（負荷を増やさない）。
    match = re.fullmatch(r'([1-9][0-9]*)y', rng)
    if not match or int(match.group(1)) < 2:
        return None
    start = _start_date_for_range(rng, today)
    return start, today + _dt.timedelta(days=1)


def _to_sheet(code, name, rows):
    df = pd.DataFrame(rows).rename(columns={
        'date': '日付', 'open': '始値', 'high': '高値', 'low': '安値',
        'close': '終値', 'volume': '出来高', 'adj_close': '調整後終値',
    })
    df.insert(0, '銘柄名', name)
    df.insert(0, '証券コード', code)
    return df[_EXPORT_COLUMNS]


def fetch_ychart(job):
    """既存の呼出し形式を維持。返値: {シート名: DataFrame}。"""
    from .bulk import _save_raw
    opts = getattr(job, 'opts', {}) or {}
    codes = [
        _bare(t) for t in (getattr(job, 'tickers', None) or [])
        if str(t).strip() and str(t).strip().upper() != 'BULK'
    ]
    codes = [c for c in codes if c]
    if not codes:
        return {'エラー': pd.DataFrame([{'メッセージ': '証券コードを指定してください'}])}

    rng = str(opts.get('ychart_range') or '1y').strip()
    sleep = max(float(opts.get('sleep_min', 2.0) or 2.0), 1.5)
    payload, price_n = {}, 0
    job.total, job.done = len(codes), 0
    blocked = False
    extra_closed = set(opts.get('holidays') or [])

    for index, code in enumerate(codes):
        if job.stop_flag.is_set():
            job.log('warn', '停止要求を受けました。保存済みデータは維持します')
            break
        job.current = code
        collected = {}
        name = ''
        incomplete = False
        skipped = []
        try:
            period = _resolve_period(job, code, rng, opts, _save_raw)
            chunks = [None] if period is None else _iter_year_chunks(*period)
            for chunk in chunks:
                if job.stop_flag.is_set():
                    job.log('warn', f'{code}: 停止要求。取得済み分だけ保存します')
                    incomplete = True
                    break
                if chunk is None:
                    raw = _fetch(code, rng)
                    raw_id = f'{code}_{rng}_1d'
                    begin = end = None
                else:
                    begin, end = chunk
                    raw = _fetch(code, period1=_unix_jst(begin), period2=_unix_jst(end))
                    raw_id = f'{code}_{begin:%Y%m%d}_{end:%Y%m%d}_1d'
                # 別区間を別ファイル名で保存。検証やDB書込より先に保存。
                _save_raw('ychart', raw_id, '.json', raw, 0)
                result = _extract_result(raw)
                meta = result.get('meta') or {}
                name = name or meta.get('longName') or meta.get('shortName') or meta.get('displayName') or ''
                rows = _read_rows(result, begin, end, extra_closed, skipped)
                # 異常データは取得済み正常分と混在させない
                for row in rows:
                    collected[row['date']] = row
                job.log('info', f'{code}: {raw_id} / API間隔={meta.get("dataGranularity", "不明")} / ' 
                                f'有効={len(rows)}件 / 合計={len(collected)}件')
                if chunk is not None:
                    time.sleep(sleep)  # 1銘柄内でもリクエストごとに待つ
        except _AccessBlocked as exc:
            job.log('error', f'{code}: {exc}')
            incomplete = blocked = True
        except Exception as exc:
            job.log('warn', f'{code}: 取得・検証失敗 ({str(exc)[:180]})')
            incomplete = True

        if collected:
            ordered = [collected[day] for day in sorted(collected)]
            # 既存DBの月足混入分は勝手に削除せず、正しい日足をupsertする。
            try:
                price_n += store.upsert_prices(code, ordered, source='Y')
                sheet_name = f'({code})({name or "銘柄名不明"})日足'
                payload[safe_sheet_name(sheet_name)] = _to_sheet(code, name, ordered)
                job.log('warn' if incomplete else 'success',
                        f'{code} {name}: {len(ordered)}日分を保存' + ('（一部期間のみ）' if incomplete else '')
                        + (f'／休場日の行 {len(skipped)}件は保存せず' if skipped else ''))
            except Exception as exc:
                job.log('error', f'{code}: DB/シート保存失敗 ({str(exc)[:180]})')
        elif not blocked:
            job.log('warn', f'{code}: 有効な日足データがありません（保存なし）')
        job.done = index + 1
        job.rows = price_n
        if blocked:
            break
        if index < len(codes) - 1 and not job.stop_flag.is_set():
            time.sleep(sleep)

    if not payload:
        return {'Yahoo日足': pd.DataFrame([{'結果': '取得なし'}])}
    job.log('info', f'Yahoo日足: {len(codes)}銘柄対象 / pricesに{price_n}行')
    return payload
