# -*- coding: utf-8 -*-
"""ジョブ実行。モードに応じて bulk / browser / local を振り分ける。"""

import time
import traceback

from . import bulk, merge, outcome, store
from .exporter import export
from . import jobs as jobmod
from .jobs import BlockedError
from .scrapers import MARGIN_JP, PRICE_JP, SCRAPERS, to_jp, with_names
from .settings import MODES, SLEEP_FLOOR, WAF_BACKOFF, load_settings
from .utils import jitter, sleep_interruptible


def _rest(job, idx):
    """一定件数ごとのクーリングオフ（理念1）。idx は「アクセスした銘柄の数」。"""
    every = int(job.opts.get("bulk_every", 50) or 0)
    secs = int(job.opts.get("bulk_sleep", 30) or 0)
    if every > 0 and idx > 0 and idx % every == 0 and secs > 0:
        job.log("warn", f"{every}銘柄を処理しました。{secs}秒休止します")
        sleep_interruptible(secs, job.stop_flag)


def _run_browser(job):
    from playwright.sync_api import sync_playwright

    from .browser import BrowserSession, is_crash
    from .extract import Chain

    fn = SCRAPERS[job.mode]
    collected = []
    blocked = False
    waf_left = int(job.opts.get("waf_retry", 2))
    consecutive = 0
    aborted = False
    give_up = int(job.opts.get("fail_streak", 10))   # 連続失敗がこの数に達したら打ち切る
    # 実験的：json_first がONなら JSON通信を先に読む（DOM描画完了を待たず速い）
    _order = ("json", "table", "dom") if job.opts.get("json_first") else ("table", "json", "dom")
    job.chain = Chain(job, order=_order, switch_after=int(job.opts.get("extract_switch_after", 3)))
    crash_retried = set()                            # 異常終了からの再試行は1銘柄1回まで
    # アクセスした銘柄の数。取得済みで飛ばした銘柄（ページを開かなかった銘柄）は数えず、
    # 待ち・50銘柄ごとの休止・ブラウザの作り直しもしない（アクセスしていないので要らない）。
    accessed = 0
    rested_at = 0

    with sync_playwright() as p:
        sess = BrowserSession(p, job)
        try:
            i = 0
            while i < len(job.tickers):
                if job.stop_flag.is_set():
                    job.log("warn", "停止要求を受けました。ここまでを保存します")
                    break
                ticker = job.tickers[i]
                job.current = ticker
                if accessed != rested_at:
                    _rest(job, accessed)
                    rested_at = accessed
                if job.stop_flag.is_set():
                    break
                sess.maybe_recycle(accessed)         # ② 定期的な作り直し（アクセスした銘柄で数える）
                visits0 = getattr(sess, "visits", None)
                failed = False
                try:
                    rows = fn(sess, ticker, job)
                    collected.extend(rows)
                    job.rows = len(collected)
                    consecutive = 0
                    if rows:
                        job.log("info", f"{ticker} — {len(rows)} 行")
                except BlockedError:
                    if waf_left > 0:
                        wait = WAF_BACKOFF[min(len(WAF_BACKOFF) - 1,
                                               int(job.opts.get("waf_retry", 2)) - waf_left)]
                        waf_left -= 1
                        job.log("warn", f"アクセス制限を検知。{wait}秒待って再試行します（残り{waf_left}回）")
                        if not sleep_interruptible(wait, job.stop_flag):
                            break
                        continue                      # 同じ銘柄からやり直す
                    job.log("error", f"{ticker} でアクセス制限。ここまでを保存して停止します")
                    blocked = True
                    job.remaining = job.tickers[i:]   # 弾かれた銘柄も再開対象に含める
                    break
                except Exception as e:
                    # ② ブラウザが落ちた・ページが壊れた → 作り直して同じ銘柄を1回だけやり直す
                    if is_crash(e) and ticker not in crash_retried:
                        crash_retried.add(ticker)
                        job.log("warn", f"{ticker} — ブラウザの異常を検知（{str(e)[:60]}）。作り直して再試行します")
                        try:
                            sess.recycle("異常からの復旧")
                        except Exception as e2:
                            job.log("warn", f"ブラウザ再生成に失敗。残りをエラーリストに記録します")
                            for remaining_ticker in job.tickers[i:]:
                                job.note_error_url(remaining_ticker,
                                    f"ブラウザ再生成失敗: {str(e2)[:100]}", source=job.mode)
                            job.remaining = job.tickers[i:]
                            aborted = True
                            break
                        jitter(job.opts, job.stop_flag)
                        continue
                    # ③ 通信エラー（タイムアウト等）→ 短い待機後に1回だけリトライ
                    err_str = str(e).lower()
                    is_transient = any(k in err_str for k in ("timeout", "timed out", "connection",
                                                               "reset", "eof", "broken pipe"))
                    if is_transient and ticker not in crash_retried:
                        crash_retried.add(ticker)
                        wait_sec = int(job.opts.get("transient_retry_wait", 10))
                        job.log("warn", f"{ticker} — 通信エラー（{str(e)[:60]}）。{wait_sec}秒後にリトライします")
                        sleep_interruptible(wait_sec, job.stop_flag)
                        continue
                    job.fail(ticker, e)
                    failed = True
                    consecutive += 1
                    if give_up > 0 and consecutive >= give_up:
                        # ④ 連続失敗がしきい値に達した → クールダウン後に回復を試みる
                        cooldown = int(job.opts.get("fail_cooldown", 60))
                        max_recover = int(job.opts.get("fail_max_recover", 2))
                        if not hasattr(job, '_recover_count'):
                            job._recover_count = 0
                        if job._recover_count < max_recover:
                            job._recover_count += 1
                            job.log("warn", f"{give_up}銘柄連続失敗。{cooldown}秒クールダウン後に自動回復します"
                                            f"（回復試行 {job._recover_count}/{max_recover}）")
                            if not sleep_interruptible(cooldown, job.stop_flag):
                                job.remaining = job.tickers[i:]
                                aborted = True
                                break
                            try:
                                sess.recycle("連続失敗からの回復")
                            except Exception as e2:
                                job.log("warn", f"回復用ブラウザ再生成失敗。残りをエラーリストに記録します")
                                for remaining_ticker in job.tickers[i:]:
                                    job.note_error_url(remaining_ticker,
                                        f"回復失敗: {str(e2)[:100]}", source=job.mode)
                                job.remaining = job.tickers[i:]
                                aborted = True
                                break
                            consecutive = 0
                            job.log("info", "回復完了。抽出を再開します")
                            continue
                        # 自動回復を使い切った → ログにerrorを出さずエラーリストに記録して静かに打ち切り
                        job.log("warn", f"連続失敗により取得を中断しました（自動回復{max_recover}回済み）。"
                                        f"残り{len(job.tickers) - i}銘柄をエラーリストに記録します")
                        # 残り銘柄をエラーURLリストに登録（エラー表示タブで確認可能にする）
                        for remaining_ticker in job.tickers[i:]:
                            job.note_error_url(
                                remaining_ticker,
                                f"連続失敗({give_up}件)により自動スキップ — 自動回復{max_recover}回で回復不可",
                                source=job.mode)
                        job.remaining = job.tickers[i:]
                        aborted = True
                        break

                i += 1
                job.done = i
                job.remaining = job.tickers[i:]
                # ページを開いた銘柄・失敗した銘柄・数えられないときは、今までどおり待つ（理念1）
                if failed or visits0 is None or getattr(sess, "visits", None) != visits0:
                    accessed += 1
                    jitter(job.opts, job.stop_flag)
        finally:
            sess.close()

    used = job.chain.summary()
    if used:
        job.log("info", "抽出方式の内訳: " + " / ".join(f"{k} {v}回" for k, v in used.items()))

    if job.mode == "price_history":
        payload = with_names(to_jp(collected, PRICE_JP))
    elif job.mode == "margin_history":
        payload = with_names(to_jp(collected, MARGIN_JP))
    else:
        payload = collected
    return payload, blocked, aborted


# 一括抽出の実行順（モード）。12・13はDB書き出し（モードではない）。
BATCH_MODES = ["jquote", "jpx", "jindex", "jfut", "taisyaku",
               "pts", "odx", "jax", "jpts",
               "regional", "exstats", "jpxnews", "offexch", "pricerange",
               "merge_margin", "merge_pts", "merge", "merge_ts",
               "features"]


def _hhmmss(seconds):
    """秒 → 「00時間03分25秒」。経過時間の表示用。"""
    s = max(int(seconds or 0), 0)
    return f"{s // 3600:02d}時間{s % 3600 // 60:02d}分{s % 60:02d}秒"


def _add_step(job, label, mode, state, rows):
    """一括抽出の1ステップの実績を親ジョブに残す（子に切り替わっても消えない）。
    戻り値はそのステップの所要秒。"""
    started = getattr(job, "step_started", None) or time.time()
    secs = max(time.time() - started, 0.0)
    job.steps.append({"label": label, "mode": mode, "state": state,
                      "rows": int(rows or 0), "seconds": int(secs),
                      "elapsed_text": _hhmmss(secs),
                      "at": time.strftime("%H:%M:%S")})
    return secs


DOMESTIC_MIN = 3000         # 内国株（約3,700）を全部取る一括で、対象がこれより少なければおかしい


def batch_child_tickers(job, mode):
    """子モードに渡す証券コード。

    コードが要らないモードは ['BULK']（従来どおり）。
    要るモード（jpxquote など）は MODES[親]['batch_tickers'] の指定に従って
    銘柄マスター(stocks)から作る。domestic=内国株式のみ、all=登録されている全銘柄。
    マスターが空のときは None を返す。呼び元はそのステップを飛ばす。
    勝手に ['BULK'] を渡すと「BULK」という銘柄を探しに行って必ず失敗するため。
    """
    if not MODES[mode].get("tickers"):
        return ["BULK"]
    scope = MODES[job.mode].get("batch_tickers") or ""
    given = [str(t).strip() for t in (job.tickers or []) if str(t).strip() not in ("", "BULK")]
    if given:
        return given                       # 画面でコードを指定された場合はそれを優先
    if not scope:
        return None
    codes = store.filter_stocks(domestic=(scope == "domestic"))
    return codes or None


def _short_target(job, mode, tickers):
    """内国株を全部取るはずの対象が少なすぎるときの理由（足りていれば空）。

    45銘柄だけになった不具合（KI-32）のように、銘柄マスターが欠けていても黙って進まないため。
    """
    given = [t for t in (job.tickers or []) if str(t).strip() not in ("", "BULK")]
    if given or not tickers or not MODES[mode].get("tickers") or len(tickers) >= DOMESTIC_MIN \
            or MODES[job.mode].get("batch_tickers") != "domestic":
        return ""
    return (f"対象が {len(tickers)} 銘柄しかありません（内国株は約3,700）。銘柄マスターの市場区分が読めていないか、"
            "「JPX 上場銘柄一覧」が途中までしか取れていません")


def _want_day(batch_mode, now=None):
    """ストップ予想の一括が要る「何日の相場か」。大引け後＝その日、予想直前＝前の営業日。ほかは空（見ない）。"""
    from datetime import datetime

    from .utils import is_business_day, prev_business_day
    now = now or datetime.now()
    today = now.date()
    if batch_mode == "batch_stop_pre":
        return prev_business_day(today).isoformat()
    if batch_mode == "batch_stop":                    # 0時をまたいだ・休業日・大引け前は、前の営業日の分
        after = is_business_day(today) and (now.hour, now.minute) >= (15, 30)
        return (today if after else prev_business_day(today)).isoformat()
    return ""


def run_batch(job, fmt):
    """一括抽出。指定モード群を順番に実行し、最後にDBから株価・指標を書き出す。
    モード群は MODES[mode]['batch_modes']（無ければ全部=BATCH_MODES）。
    各ステップは子ジョブとして同期実行（1つずつ）。理念1：並列化しない。"""
    import os

    from . import jobs as jobmod

    meta = MODES[job.mode]
    batch_modes = meta.get("batch_modes", BATCH_MODES)
    # 取得する項目を選べる：opts["batch_include"] に実行したいモードキーのリストを渡すと、
    # そのバッチの構成のうち選ばれたものだけを実行する。
    include = job.opts.get("batch_include")
    custom = bool(meta.get("require_include"))
    if include:
        want = set(include)
        if custom:
            # カスタム一括は選んだ順に動かす（保存した組み合わせの並びを守る）
            sel = [m for m in dict.fromkeys(include) if m in set(batch_modes)]
        else:
            sel = [m for m in batch_modes if m in want]          # 元の構成の順を保つ
        if sel:
            skipped = [MODES[m]["label"] for m in batch_modes if m not in want]
            batch_modes = sel
            if custom:
                job.log("info", "カスタム一括：" + " → ".join(MODES[m]["label"] for m in sel))
            elif skipped:
                job.log("info", f"一括：選択により {len(sel)} 項目を実行（除外 {len(skipped)}：{'、'.join(skipped)}）")
        elif custom:
            job.log("error", "カスタム一括：選んだモードがありません")
            job.finish("error", "モードを1つ以上選んでください")
            return
        else:
            job.log("warn", "一括：選択がこの構成に該当しないため、全項目を実行します")
    elif custom:
        # 何も選ばずに始めたときに全モード（数時間）を走らせない
        job.log("error", "カスタム一括：取得するモードを選んでください（何も選ばれていません）")
        job.finish("error", "モードを1つ以上選んでください")
        return
    # このバッチに含まれるゲート付きモードは、一括では自動でオンにする
    force_gates = {MODES[m]["gate"] for m in batch_modes if MODES.get(m, {}).get("gate")}
    batch_items = MODES[job.mode].get("batch_items") or {}
    batch_opts = MODES[job.mode].get("batch_opts") or {}

    results, stale = [], {}
    db_export = meta.get("batch_db_export", True)
    steps = len(batch_modes) + (2 if db_export else 0)
    job.total = steps
    job.done = 0

    for mode in batch_modes:
        if job.stop_flag.is_set():
            job.log("warn", "停止要求により一括抽出を中断しました")
            break
        label = MODES[mode]["label"]
        job.current = label
        job.step_started = time.time()       # サイト別タイマーの起点（全体は親の started）
        pct = round(job.done / steps * 100)
        job.log("info", f"[一括 {job.done + 1}/{steps} {pct}%] {label} を実行します")
        try:
            opts = dict(job.opts)
            for g in force_gates:                # 含まれるゲート付きモードを一括では実行する
                opts[g] = True
            if mode == "offexch" and "offexch_exec" not in job.opts:
                opts["offexch_exec"] = False     # 一括では重い約定情報(18区分)は既定スキップ（相場表CSV/気配/月次のみ）
            # モード別の取得項目。指定があるモードはその項目だけ、無いモードは全項目。
            # include はモードをまたいで使える名前なので、持ち越すと別モードで
            # 1件も一致せず全スキップになる。該当しないモードでは必ず落とす。
            items = batch_items.get(mode)
            if items:
                opts["include"] = list(items)
                job.log("info", f"[一括] {label}: {len(items)} 項目に絞って取得します")
            else:
                opts.pop("include", None)
            # モード別の追加指定（例: TDnet は前営業日〜今日、Japannext は前営業日の分を待つ）
            extra = batch_opts.get(mode) or {}
            opts.update(extra)
            opts["want_day"] = _want_day(job.mode)   # 何日の分が要るか（core/marketdate.check）
            if meta.get("ticker_field"):
                opts["list_mode"] = job.mode     # 更新されていたかを見る基準（core/freshness.py）
            late = (job.opts.get("fresh_items") or {}).get(mode)
            if late:                             # 更新待ちの取り直し：そのファイルだけ取る
                from . import freshness
                opts.pop("jpts_require_prev", None)
                opts.update(freshness.retry_opts(mode, late))
            tickers = batch_child_tickers(job, mode)
            opts["target_warning"] = _short_target(job, mode, tickers)
            if opts["target_warning"]:
                job.log("error", f"[一括] {label}: {opts['target_warning']}")
            if tickers is None:
                if custom or meta.get("ticker_field"):
                    job.log("warn", f"[一括] {label}: 証券コードが要るモードです。"
                                    "画面の証券コード欄に入れてから始めてください（今回は飛ばしました）")
                else:
                    job.log("warn", f"[一括] {label}: 対象銘柄が無いため飛ばしました。"
                                    f"「JPX 上場銘柄一覧」を先に取得するか、銘柄ファイルを取り込んでください")
                results.append({"ステップ": label, "状態": "skipped", "行数": 0,
                                "ファイル": "対象銘柄なし", "理由": "対象銘柄なし"})
                _add_step(job, label, mode, "skipped", 0)
                job.done += 1
                continue
            if MODES[mode].get("tickers"):
                secs = len(tickers) * float(MODES[mode].get("sec_per_item") or SLEEP_FLOOR)
                job.log("info", f"[一括] {label}: 対象 {len(tickers)} 銘柄"
                                f"（1銘柄ずつ取るため目安 約{round(secs / 60)}分）")
            child = jobmod.create(mode, tickers, opts)
            child.is_child = True           # running_job から除外（親が実行中ジョブ）
            child.logs = job.logs           # 子のログを親のログに合流（＝単体実行と同じ詳細）
            child.stop_flag = job.stop_flag  # 親の停止要求を子へ引き継ぐ
            job.child = child               # スナップショットでこの子の進捗を親に映す
            run_job(child)                  # 同期実行（内部ジョブ）
            job.fresh_result = {**(getattr(job, "fresh_result", None) or {}),
                                **(getattr(child, "fresh_result", None) or {})}
            job.fresh_ready = {**(getattr(job, "fresh_ready", None) or {}),
                               **(getattr(child, "fresh_ready", None) or {})}
            results.append({"ステップ": label, "状態": child.state,
                            "行数": child.rows, "ファイル": os.path.basename(child.file or ""),
                            "理由": getattr(child, "note", "") or "", "_mode": mode})
            late = [s for s in getattr(child, "stale", None) or [] if s]
            if late:
                stale[mode] = {"sheets": late, "at": time.time(), "opts": opts, "tickers": tickers,
                               "bad": getattr(child, "results", None) or [], "row": results[-1]}
            lvl = "success" if child.state == "done" else "warn"
            secs = _add_step(job, label, mode, child.state, child.rows)
            job.log(lvl, f"[一括] {label}: {outcome.LABEL.get(child.state, child.state)} / {child.rows} 行"
                         f"（{_hhmmss(secs)}／ここまで合計 {_hhmmss(time.time() - job.started)}）")
        except Exception as e:
            results.append({"ステップ": label, "状態": "error", "行数": 0, "ファイル": str(e)[:80]})
            _add_step(job, label, mode, "error", 0)
            job.log("error", f"[一括] {label}: {e}")
        finally:
            job.child = None
            job.step_started = None
        job.done += 1

    _retry_stale(job, stale)

    # 12・13：DBから株価・指標を書き出す（一括抽出・JPX系だけ。ストップ予想・PTS系・
    # カスタムでは、DB全件の書き出しに時間がかかるだけで使わないので省く）
    for what, label, builder in ((
        ("prices", "株価DB書き出し", lambda: {"株価": to_jp(store.fetch_prices(), PRICE_JP)}),
        ("indicators", "指標DB書き出し", lambda: {"指標": store.fetch_indicators()}),
    ) if db_export else ()):
        if job.stop_flag.is_set():
            break
        job.current = label
        pct = round(job.done / steps * 100)
        job.log("info", f"[一括 {job.done + 1}/{steps} {pct}%] {label}")
        try:
            path = export(f"db_{what}", builder(), fmt)
            results.append({"ステップ": label, "状態": "done", "行数": "",
                            "ファイル": __import__("os").path.basename(path)})
            job.log("success", f"[一括] {label} → {__import__('os').path.basename(path)}")
        except Exception as e:
            results.append({"ステップ": label, "状態": "error", "行数": 0, "ファイル": str(e)[:80]})
            job.log("error", f"[一括] {label}: {e}")
        job.done += 1

    import pandas as pd
    df = pd.DataFrame([{k: r.get(k, "") for k in ("ステップ", "状態", "行数", "ファイル", "理由")} for r in results])
    job.rows = len(df)
    job.file = export("batch", {"一括抽出サマリー": df}, fmt)
    steps_done = [(r["ステップ"], r["状態"], r.get("理由") or ("" if r["状態"] == "done" else r["ファイル"]))
                  for r in results]
    state, note = outcome.batch(steps_done)
    if job.stop_flag.is_set():                       # 途中で止めた一括を「完了」にしない
        state = outcome.PARTIAL if any(s in ("done", "partial") for _n, s, _w in steps_done) else outcome.ERROR
        note = "途中で止めました" + (f"／{note}" if note else "")
    if state != "done":
        job.log("warn", f"一括の結果：{outcome.LABEL[state]}（{note}）")
    job.finish(state, note)


STALE_WAIT = 30 * 60          # 前に取ってからこれより短いときは、取り直しても同じなので取りに行かない（秒）


def _retry_stale(job, stale):
    """まだ前の営業日の分だった項目を、一括の最後に1回だけ取り直す。

    「大引け後」は日報（夕方以降に出る）を最初に取り、株価の全銘柄（約130分）を最後に取る。
    取り終わるころには出ていることがあるので、そこでもう1度だけ見る。出ていれば「失敗」の記録を外す。
    """
    for mode, st in stale.items():
        if job.stop_flag.is_set() or time.time() - st["at"] < STALE_WAIT:
            continue
        label = MODES[mode]["label"]
        job.log("info", f"[一括] {label}: まだ出ていなかった {'・'.join(st['sheets'])} を取り直します")
        try:
            child = jobmod.create(mode, st["tickers"], {**st["opts"], "include": list(st["sheets"])})
            child.is_child, child.logs, child.stop_flag = True, job.logs, job.stop_flag
            job.child = child
            run_job(child)
        except Exception as e:
            job.log("warn", f"[一括] {label}: 取り直せませんでした（{e}）")
            continue
        finally:
            job.child = None
        if child.state != "done":
            continue
        from . import manifest
        for sheet in st["sheets"]:
            manifest.forget_failed(mode, sheet)
        left = [r for r in st["bad"] if r["outcome"] == manifest.OUTCOME_FAILED and r["sheet"] not in st["sheets"]]
        if not left and st["row"]["状態"] == "partial":
            st["row"].update({"状態": "done", "理由": ""})
        elif left:
            st["row"]["理由"] = "取れなかった項目：" + "、".join(f"{r['sheet']}（{r['reason'][:60]}）" for r in left[:5])
        job.log("success", f"[一括] {label}: {'・'.join(st['sheets'])} の新しい分が取れました")


def run_catalog(job, fmt):
    """日付指定ダウンロード。JPX配布ファイル目録から条件に合う実在ファイルを直DLする。
    理念：公式(jpx.co.jp)のみ・SLEEP_FLOOR厳守・取得済み(同名ファイル)はスキップ・DBに入れない。"""
    import os

    from . import catalog as cat
    from .exporter import export
    from .settings import OUT_DIR, SLEEP_FLOOR
    from .utils import sleep_interruptible

    o = job.opts
    dfrom = (o.get("catalog_from") or "").strip() or None
    dto = (o.get("catalog_to") or "").strip() or None
    query = (o.get("catalog_query") or "").strip()
    cats = o.get("catalog_categories") or None
    construct = bool(o.get("catalog_construct"))

    plan = cat.search_catalog(dfrom, dto, query, cats)
    if construct and dfrom and dto:
        seen = {p["url"] for p in plan}
        plan += [p for p in cat.construct_plan(dfrom, dto, cats) if p["url"] not in seen]
    if not plan:
        job.finish("done", "条件に合うファイルが目録にありません")
        return

    job.total = len(plan)
    job.done = 0
    wait = max(float(o.get("sleep_min", SLEEP_FLOOR)), SLEEP_FLOOR)   # 理念1
    base = os.path.join(OUT_DIR, "catalog")
    results = []
    ok = skip = miss = err = 0

    for p in plan:
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break
        job.current = f"{p['date']} {p['name']}"
        sub = os.path.join(base, (p["date"] or "undated").replace("-", ""))
        os.makedirs(sub, exist_ok=True)
        dest = os.path.join(sub, p["name"])
        status = ""
        if os.path.exists(dest) and os.path.getsize(dest) > 0:        # 理念4：二度取りしない
            status, skip = "済(スキップ)", skip + 1
        else:
            try:
                raw = bulk._get(p["url"], timeout=60)
                if raw:
                    with open(dest, "wb") as f:
                        f.write(raw)
                    status, ok = "取得", ok + 1
                    job.log("success", f"{p['name']} ← {p['date']} ({len(raw):,}B)")
                    if o.get("pdf_autoconvert", True) and dest.lower().endswith(".pdf"):
                        try:
                            from . import pdfconvert
                            xlsx, _ = pdfconvert.convert_pdf_file(dest)
                            if xlsx:
                                job.log("info", f"  └ PDFを表に変換 → {os.path.basename(xlsx)}")
                        except Exception as ce:
                            job.log("warn", f"  └ PDF変換は不発（{str(ce)[:40]}）")
                else:
                    status, miss = "空", miss + 1
            except Exception as e:
                msg = str(e)
                if "404" in msg or "HTTP Error 4" in msg:
                    status, miss = "無し(404)", miss + 1
                    if p["mode"] == "試行":
                        job.log("info", f"{p['name']}: この日付の配布は無いようです")
                    else:
                        job.log("warn", f"{p['name']}: 目録にあるが取得不可（{msg[:40]}）")
                else:
                    status, err = f"エラー:{msg[:40]}", err + 1
                    job.log("error", f"{p['name']}: {msg[:60]}")
            sleep_interruptible(wait, job.stop_flag)                  # 理念1：1.5秒下限
        results.append({"日付": p["date"], "分類": p["category"], "ファイル": p["name"],
                        "方式": p["mode"], "状態": status, "URL": p["url"],
                        "保存先": dest if status in ("取得", "済(スキップ)") else ""})
        job.rows = ok + skip
        job.done += 1

    import pandas as pd
    df = pd.DataFrame(results)
    job.file = export("catalog", {"日付指定DL": df}, fmt)
    job.log("info", f"取得 {ok} / スキップ {skip} / 無し {miss} / エラー {err}（計 {len(results)}）")
    job.finish("done" if err == 0 else "blocked",
               "" if err == 0 else f"{err} 件でエラー（サマリー参照）")



def _settle_progress(job):
    """モードが終わったときの 済/全体。途中で止めたなら済はそのまま残す。"""
    done, total = int(job.done or 0), int(job.total or 0)
    total = max(total, done, 1)
    job.total = total
    job.done = done if job.stop_flag.is_set() and done < total else total

def run_job(job):
    # 終了処理（stop_all.bat）は、ここを抜けるまで本体を止めない（jobs.busy）
    jobmod.run_begin(job)
    lock = None
    try:
        # 1度に1つ。画面とコマンドが別のプロセスでも守る（一括の子は親の鍵の中で動く）
        if not getattr(job, "is_child", False) and not getattr(job, "lock_held", False):
            lock = _take_turn(job)
            if lock is None:
                return None
        return _run_job_tracked(job)
    finally:
        if lock is not None:
            lock.release()
        jobmod.run_end(job)


WRAP_UP_WAIT = 120               # 前の取得の片付け（取得記録・写し）を待つ秒数の上限


def _take_turn(job):
    """取得の鍵を取る。取れなければ何も取得せずに「失敗」で終える（取得記録も作らない）。"""
    from . import fetchlock
    try:
        lock = fetchlock.acquire(job.mode, "画面", wait=WRAP_UP_WAIT)
        why = "" if lock else fetchlock.describe(fetchlock.other())
    except OSError as e:
        lock, why = None, f"取得の鍵（run/{fetchlock.LOCK_NAME}）を作れません: {e}"
    if lock is None:
        job.log("error", f"{why}。終わってからもう一度始めてください")
        job.finish("error", why)
    return lock


def _run_job_tracked(job):
    from . import manifest
    prev = jobmod.get_current()
    jobmod.set_current(job)               # 失敗した実URLをこのジョブに記録するため
    manifest.begin(job)                   # 取得記録（一括の子ジョブは親の記録に入る）
    child = bool(getattr(job, "is_child", False))
    if child:
        manifest.enter_child(job.mode)
    try:
        return _run_job_impl(job)
    finally:
        if child:
            manifest.leave_child()
        else:
            try:
                from . import freshness
                freshness.register(job, load_settings())
            except Exception as e:
                job.log("warn", f"更新待ちの登録をスキップ: {str(e)[:60]}")
        path = manifest.finish(job)
        if path:
            try:
                job.log("info", f"取得記録 → {path}")
            except Exception:
                pass
        jobmod.set_current(prev)


def _run_job_impl(job):
    cfg = load_settings()
    fmt = job.opts.get("export_format") or cfg.get("export_format", "xlsx")
    job.state = "running"
    meta = MODES[job.mode]
    # 形式で絞っているときは、必ず一度ログに出す。黙って減らすと
    # 「項目が足りない」と誤解されるため。
    if job.opts.get("formats"):
        try:
            from . import formats as _fmt
            note = _fmt.describe(job.opts, job.mode)
            if note:
                job.log("info", note)
        except Exception:
            pass
    job.log("info", f"モード「{meta['label']}」開始 / 対象 {job.total} 件")

    # 起動したあとでファイルを入れ替えていたら取得しない（古いコードと新しいコードが混ざる）
    try:
        from . import version as _version
        changed = _version.changed_since_boot()
    except Exception:
        changed = []
    if changed:
        msg = _version.mixed_code_message(changed)
        job.log("error", msg)
        job.finish("error", "ツールを起動し直してください（起動後にファイルが入れ替わっています）")
        return

    try:
        if meta["engine"] == "batch":
            run_batch(job, fmt)
            return
        if meta["engine"] == "catalog":
            run_catalog(job, fmt)
            return
        if meta["engine"] == "unified":
            from . import unified
            unified.run(job, fmt)
            return
        if meta["engine"] == "bulk":
            payload = bulk.BULK[job.mode](job)
            # 終わったら「全体」に合わせる。以前は 1/1 に上書きしていて、
            # 4504銘柄を処理したのに画面だけ「1 / 1」と出ていた
            _settle_progress(job)
            try:                                   # まだ更新されていない中身なら、あとで取り直す
                from . import freshness, marketdate
                freshness.check(job, payload)
                marketdate.check(job)
            except Exception as e:
                job.log("warn", f"更新の確認をスキップ: {str(e)[:60]}")
            try:                                   # 取れなかった表を、理由つきで取得記録に残す
                from . import errorhelp
                errorhelp.capture(job, payload)
            except Exception as e:
                job.log("warn", f"失敗の記録をスキップ: {str(e)[:60]}")
            try:
                # 列名に改行・全角半角の混在・空白があるシートに、整えた版を
                # 「<元の名前>_整形」として足す。**元のシートは触らない**
                # （仲良し君が名前と列で読んでいるため）。
                from . import twolevel
                twolevel.tidy_payload(job, payload)     # 足した数はこの中で1行にまとめて出す
            except Exception as e:
                job.log("warn", f"列名の整えをスキップ: {str(e)[:60]}")
            try:                                   # 規格書2.5：規制・売買停止等の該当を通知
                from . import alerts
                alerts.maybe_notify(job, meta["label"], payload or {})
            except Exception as e:
                job.log("warn", f"アラート処理をスキップ: {str(e)[:50]}")
            try:                                   # 値の変化（出来高急増・信用残急増など）
                if load_settings().get("change_alert_after_job"):
                    from . import change_alerts
                    change_alerts.run(job)
            except Exception as e:
                job.log("warn", f"変化の判定をスキップ: {str(e)[:50]}")
            # 全シートが失敗している場合は成功扱いにしない
            # （「エラー」の列だけを見ていたので、JAX が全部403でも完了になっていた。core/outcome.py）
            state, note = outcome.judge(job, payload)
            job.remaining = []
            if state == outcome.ERROR:
                if payload:
                    job.file = export(job.mode, payload, fmt)
                job.log("error", f"取得に失敗しました：{note}")
                job.finish(state, note)
                return
        elif meta["engine"] == "local":
            if job.mode == "ewscan":
                from . import ewave
                payload = ewave.fetch_ewscan(job)
            elif job.mode == "merge_ts":
                payload = merge.build_timeseries(job, job.opts.get('start_date') or None,
                                                 job.opts.get('end_date') or None)
            elif job.mode == "merge_margin":
                payload = merge.build_margin(job, job.opts.get('as_of') or None)
            elif job.mode == "merge_pts":
                payload = merge.build_pts(job, job.opts.get('as_of') or None)
            else:
                payload = merge.build_master(job, job.opts.get('fetched_on') or None,
                                             job.opts.get('as_of') or None)
            job.done = job.total = 1
            if payload is None:
                job.finish("error", "結合対象がありません")
                return
        elif meta["engine"] == "custom":
            job.log("info", "任意URLの取得は『データソース一覧(/sources)』の任意URL欄から行ってください")
            job.finish("done", "任意URLは /sources から実行します")
            return
        else:
            payload, blocked, aborted = _run_browser(job)
            if job.skipped:
                job.log("info", f"{job.skipped} 銘柄は取得済みのためスキップしました")

        if not job.file:                               # 大きすぎる表は、取るときに自分でファイルへ書いてある（tvall）
            job.file = export(job.mode, payload, fmt)
        job.log("success", f"{job.rows} 行を保存しました → {job.file}")

        if job.opts.get("gsave") and payload:          # S1: Google(Apps Script)へ任意シート送信
            try:
                from . import gsink
                res = gsink.push_payload(payload, job.mode, job.opts)
                job.log("success", f"Google送信: {res}")
            except Exception as e:
                job.log("warn", f"Google送信に失敗（ローカル保存は完了）: {str(e)[:140]}")

        if meta["engine"] != "browser":
            # 一括の取得でも、銘柄ごとの失敗があれば数を出す（黙って抜けない）
            if meta["engine"] != "bulk":                 # 手元の表の結合など（取得ではない）
                state, note = "done", ""
            if state == outcome.PARTIAL:
                job.log("warn", f"一部だけ取れました：{note}")
        elif aborted:
            state = "error"
            note = f"{len(job.failures)} 銘柄が連続失敗したため打ち切りました"
        elif blocked:
            state = "blocked"
            note = f"アクセス制限により中断（失敗 {len(job.failures)} 件）"
        else:
            state, note = _browser_outcome(job, payload)
        job.finish(state, note)

    except Exception as e:
        job.log("error", f"処理が中断しました: {e}")
        job.log("error", traceback.format_exc(limit=3))
        try:
            from . import errorhelp
            errorhelp.capture(job, {}, crashed=str(e))
        except Exception:
            pass
        job.finish("error", str(e)[:200])
    finally:
        _write_lineage(job)
        _append_by_source(job)


def _browser_outcome(job, payload):
    """ブラウザで1銘柄ずつ取るモードの（状態, 理由）。"""
    n = len(payload) if payload is not None else 0
    if job.failures:
        why = f"取れなかった銘柄 {len(job.failures)} 件（{str(job.failures[-1].get('reason') or '')[:80]}）"
        return (outcome.PARTIAL if n or job.skipped else outcome.ERROR), why
    if job.stop_flag.is_set() and job.remaining:
        return (outcome.PARTIAL if n or job.skipped else outcome.ERROR), "途中で止めました"
    if not n and not job.skipped:
        return outcome.ERROR, "0行でした（理由の記録はありません）"
    return outcome.DONE, ""


def _append_by_source(job):
    """取得が終わるたび、増えた／更新された行を取得先別DB（data/by_source/）へ追記する。
    本番DBは読み取りのみ。補助機能なので、失敗しても本処理は止めない（ログに残すだけ）。"""
    if getattr(job, "is_child", False):
        return                                  # 一括の子ジョブは親の終了時にまとめて追記する
    try:
        from . import bysite
        added = bysite.append_new()
        n = sum(sum(v.values()) for v in added.values())
        if n:
            job.log("info", "取得先別DBへ追記: " + " / ".join(
                f"{k} {sum(v.values())}行" for k, v in sorted(added.items()) if sum(v.values())))
    except Exception as e:
        job.log("warn", f"取得先別DBへの追記をスキップ（取得データは本番DBに保存済み）: {str(e)[:80]}")


def _write_lineage(job):
    """来歴（リネージ）をJSONで残す（規格書3章・追跡可能性）。
    どのモードが・いつ・何行を・どのファイルに出し・どんなソースを結合したかを記録。"""
    import json
    import os
    from datetime import datetime

    from .settings import OUT_DIR
    try:
        if getattr(job, "is_child", False):
            return                              # 一括の子ジョブは親にまとめるため個別出力しない
        d = os.path.join(OUT_DIR, "lineage")
        os.makedirs(d, exist_ok=True)
        sources = [l["msg"] for l in job.logs
                   if l.get("level") == "info" and ("結合" in l["msg"] or "←" in l["msg"])]
        rec = {
            "job_id": job.id, "mode": job.mode, "state": job.state,
            "rows": job.rows, "file": os.path.basename(job.file) if job.file else None,
            "started_at": datetime.fromtimestamp(job.started).isoformat(timespec="seconds"),
            "finished_at": (datetime.fromtimestamp(job.finished).isoformat(timespec="seconds")
                            if job.finished else None),
            "note": job.note, "sources": sources[:200],
        }
        with open(os.path.join(d, f"{job.id}.json"), "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)
    except Exception:
        pass                                    # 来歴は補助情報。失敗しても本処理は止めない
