# -*- coding: utf-8 -*-
"""
コマンドライン実行とスケジューラ。UIを開かずに同じエンジンを回す。

  python cli.py run --mode taisyaku
  python cli.py run --mode daily --file codes.csv --format csv
  python cli.py schedule            # 設定の時刻に自動実行（営業日のみ）
  python cli.py export --what prices --format parquet
  python cli.py bysite                      # 取得先別のDB(data/by_source/)へ差分を追記
  python cli.py refill --dry-run            # 株価が止まっている銘柄と見込み時間（外すと取り直す）
"""

import argparse
import json
import os
import sys
import time
from datetime import date

import pandas as pd

from core import jobs as jobmod
from core import store
from core.exporter import export
from core.runner import run_job
from core.scrapers import MARGIN_JP, PRICE_JP, to_jp
from core.settings import MODES, load_settings
from core.stocklist import read_stock_file
from core.utils import is_business_day, normalize_list


def _tickers_from(path):
    if not path:
        return []
    if path.lower().endswith((".xlsx", ".xlsm", ".xls")):
        df = pd.read_excel(path, header=None, dtype=str)
    else:
        try:
            df = pd.read_csv(path, header=None, dtype=str, encoding="utf-8-sig")
        except UnicodeDecodeError:
            df = pd.read_csv(path, header=None, dtype=str, encoding="cp932")
    return normalize_list(df.iloc[:, 0].dropna().tolist())


def cmd_stocks(args):
    """銘柄マスターの取込・確認。"""
    if args.file:
        recs, kind = read_stock_file(args.file)
        n = store.upsert_stocks(recs)
        print(f"{kind}: {len(recs):,} 行 → {n:,} 銘柄を登録")
    f = store.stock_facets()
    print(f"銘柄マスター合計: {f['total']:,} 銘柄"
          + (f"（{f['listed_on']} 時点）" if f.get("listed_on") else ""))
    print(f"内国株式: {f['domestic']:,} 銘柄")
    for key, label in (("market", "市場区分"), ("scale", "規模区分")):
        if f[key]:
            print(f"\n{label}:")
            for o in f[key]:
                print(f"  {o['value']:<40} {o['count']:>5,}")
    if args.sectors and f["sector33"]:
        print("\n33業種:")
        for o in f["sector33"]:
            print(f"  {o['value']:<20} {o['count']:>5,}")
    return 0


def cmd_run(args):
    if args.mode not in MODES:
        sys.exit(f"未知のモード: {args.mode}")
    meta = MODES[args.mode]
    filt = any(getattr(args, k, None) for k in ("market", "sector", "sector17", "scale", "domestic"))
    if not meta["tickers"]:
        if filt or getattr(args, "all", False):
            print(f"注意: モード「{meta['label']}」は銘柄指定を使いません。絞り込みは無視されます")
        tickers = ["BULK"]
    elif getattr(args, "all", False) or filt:
        codes = store.filter_stocks(
            market=args.market, sector33=args.sector, sector17=args.sector17,
            scale=args.scale, domestic=bool(args.domestic)) if filt else store.all_stock_codes()
        tickers = normalize_list(codes)
        if not tickers:
            sys.exit("該当する銘柄がありません（cli.py stocks で内訳を確認してください）")
        print(f"銘柄マスターから {len(tickers):,} 銘柄を対象にします")
    else:
        tickers = _tickers_from(args.file) or normalize_list(args.tickers or "")
    if meta["tickers"] and not tickers:
        sys.exit("証券コードが必要です（--file / --tickers / --all / --market 等）")

    opts = load_settings()
    if args.format:
        opts["export_format"] = args.format
    if args.start:
        opts["start_date"] = args.start
    if args.end:
        opts["end_date"] = args.end
    if args.mode == "jpxquote":
        # 日足の日付。--jpx-latest が最優先。--start/--end を渡されたら絞る意図とみなす
        if getattr(args, "jpx_latest", False):
            opts["jpxquote_range"] = "latest"
        elif (args.start or args.end) and str(opts.get("jpxquote_range") or "all") == "all":
            opts["jpxquote_range"] = "range"
    if args.mode == "merge" and getattr(args, "as_of", None):
        opts["as_of"] = args.as_of
    if meta["period"]:
        from core.utils import parse_jp_date
        opts["_start_date"] = parse_jp_date(opts.get("start_date") or "")
        opts["_end_date"] = parse_jp_date(opts.get("end_date") or "")

    return _run_and_print(args.mode, tickers, opts, result_json=getattr(args, "result_json", False))


def _print_result(body):
    """最後の1行。文字化けしないよう、日本語は \\uXXXX にして出す（Windows では出力の文字コードが環境で変わる）。"""
    import json
    print(json.dumps(body, ensure_ascii=True, separators=(",", ":")), flush=True)


def _run_and_print(mode, tickers, opts, result_json=False):
    from core import fetchlock
    try:
        lock = fetchlock.acquire(mode, "コマンド")
        why = "" if lock else fetchlock.describe(fetchlock.other())
        code = fetchlock.BUSY_EXIT
    except OSError as e:
        lock, code = None, 1
        why = f"取得を始められません（run/{fetchlock.LOCK_NAME} を作れません: {e}）"
    if lock is None:                    # 画面か別のコマンドが取得中。何も取らず、履歴にも残さない
        print(why + (f"。終わってからもう一度実行してください（終了コード {code}）" if code == fetchlock.BUSY_EXIT else ""))
        if result_json:
            from core.manifest import RESULT_SCHEMA
            _print_result({"schema": RESULT_SCHEMA, "mode": mode, "state": "not_started", "manifest": None,
                           "started_at": None, "finished_at": None, "files": 0, "market_date": None,
                           "market_dates": [], "missing": 0, "note": why})
        return code
    try:
        return _run_with_lock(mode, tickers, opts, result_json)
    finally:
        lock.release()


def _run_with_lock(mode, tickers, opts, result_json=False):
    job = jobmod.create(mode, tickers, opts)
    job.lock_held = True                # 鍵はこのコマンドが持っている
    seen = 0
    import threading
    t = threading.Thread(target=run_job, args=(job,))
    t.start()
    while t.is_alive() or seen < len(job.logs):
        while seen < len(job.logs):
            e = job.logs[seen]; seen += 1
            print(f"[{e['t']}] {e['msg']}")
        time.sleep(0.3)
    t.join()
    print(f"\n状態: {job.state} / {job.rows} 行 / 出力: {job.file}")
    if job.note:
        print(f"理由: {job.note}")
    if result_json:
        from core import manifest
        _print_result(manifest.result(job))
    # 一部だけのときも 0。仲良し君は 0 のときだけ、取れた分を集め直す（足りない分は取得記録の state・note で分かる）
    return 0 if job.state in ("done", "partial") else 1


def cmd_export(args):
    codes = normalize_list(args.tickers or "") or None
    codes = [c.split(".")[0] for c in codes] if codes else None
    if args.what == "prices":
        payload = {"株価": to_jp(store.fetch_prices(codes, args.start, args.end), PRICE_JP)}
    elif args.what == "margins":
        payload = {"信用残高": to_jp(store.fetch_margins(codes, args.start, args.end), MARGIN_JP)}
    else:
        payload = {"指標": store.fetch_indicators(codes)}
    path = export(f"db_{args.what}", payload, args.format or "xlsx")
    print(f"出力: {path}")


def cmd_import(args):
    from core.importer import import_file
    import json as _json
    ok = True
    for path in args.files:
        print(f"== {path}")
        try:
            rep = import_file(path, policy=args.policy)
            print(_json.dumps(rep, ensure_ascii=False, indent=2))
        except Exception as e:
            ok = False
            print(f"  取り込めません: {e}")
    return 0 if ok else 1


def _pick_range(days):
    """抜けている日数 → Yahooの取得期間（1銘柄1リクエストで済む最小の期間）。"""
    for lim, r in ((28, "1mo"), (88, "3mo"), (180, "6mo"), (360, "1y")):
        if days <= lim:
            return r
    return "2y"


def cmd_refill(args):
    """株価が止まっている銘柄を探して、Yahoo日足(ychart)で取り直す。"""
    from datetime import date, timedelta
    from core.utils import expected_price_date
    opts = load_settings()
    expect = expected_price_date(holidays=opts.get("holidays"))
    cutoff = (date.fromisoformat(expect) - timedelta(days=max(0, args.days))).isoformat()
    latest = store.latest_price_dates()
    master = set(store.all_stock_codes() or [])
    universe = master or set(latest)
    stale = sorted(c for c in universe if c in latest and latest[c] < cutoff)
    missing = sorted(c for c in universe if c not in latest) if args.include_missing else []
    targets = stale + missing
    print(f"今あるはずの最新日: {expect}（{args.days}日より古い＝{cutoff}より前で止まっている銘柄を対象）")
    print(f"止まっている銘柄: {len(stale):,}" + (f" ／ 株価が1日も無い銘柄: {len(missing):,}" if args.include_missing else ""))
    if not targets:
        print("取り直す銘柄はありません。")
        return 0
    if stale:
        from collections import Counter
        top = Counter(latest[c] for c in stale).most_common(5)
        print("  止まっている日（多い順）: " + "、".join(f"{d} {n}銘柄" for d, n in top))
    oldest = min([latest[c] for c in stale] or [cutoff])
    gap = (date.fromisoformat(expect) - date.fromisoformat(oldest)).days
    rng = args.range or (_pick_range(gap) if not missing else "1y")
    per = max(float(opts.get("sleep_min", 2.0) or 2.0), 1.5)
    reqs = {"1mo": 1, "3mo": 1, "6mo": 1, "1y": 1}.get(rng)
    reqs = reqs or (28 if rng == "max" else int(rng[:-1]) + 1 if rng.endswith("y") and rng[:-1].isdigit() else 1)
    secs = len(targets) * reqs * per
    print(f"取得期間: {rng}（最も古い止まりから{gap}日。--range で変えられます）")
    print(f"見込み: {len(targets):,}銘柄 × {reqs}リクエスト × {per}秒 ≒ {secs / 3600:.1f}時間"
          "（403/429が出たらその場で止まります。取れた分はその都度保存）")
    if args.dry_run:
        print("【確認のみ】取得していません。実行するなら --dry-run を外してください。")
        print("対象（先頭20）: " + ", ".join(targets[:20]))
        return 0
    opts["ychart_enabled"] = True
    opts["ychart_range"] = rng
    return _run_and_print("ychart", targets, opts)


def cmd_minute(args):
    """指定した銘柄の、1日分の1分足を取る（Yahoo。仲良し君が☆の解除時刻に使う）。"""
    from datetime import date
    tickers = normalize_list(args.tickers or "")
    if not tickers:
        sys.exit("証券コードが必要です（--tickers 7203,6758）")
    opts = load_settings()
    if args.date:
        try:
            opts["yminute_date"] = date.fromisoformat(args.date).isoformat()
        except ValueError:
            sys.exit(f"日付は YYYY-MM-DD で指定してください: {args.date}")
    opts["ychart_enabled"] = True
    return _run_and_print("yminute", tickers, opts, result_json=args.result_json)


def cmd_backup(args):
    """蓄積DBの控えを取る／一覧／戻す。"""
    def _show():
        rows = store.list_backups()
        if not rows:
            print("控えはまだありません")
            return
        print(f"置き場所: {store.backup_dir()}")
        for b in rows:
            print(f"  {b['at']}  {b['bytes'] / 1_048_576:7.1f} MB  {b['name']}")

    if args.list:
        _show()
        return 0
    if args.restore:
        try:
            store.restore_db(args.restore)
        except ValueError as e:
            print(f"戻せません: {e}")
            return 1
        print(f"戻しました: {args.restore}（戻す前の状態も控えてあります）")
        return 0
    path, check = store.backup_db(store.backup_dir())
    if check != "ok":
        print(f"整合性の検査に通りませんでした: {check}")
        return 1
    removed = store.prune_backups(args.keep)
    print(f"控えを取りました: {path}")
    if removed:
        print(f"古い控えを {len(removed)} 件消しました（{args.keep}世代を残す）")
    return 0


def cmd_bysite(args):
    """取得先（サイト）別のDBを data/by_source/ に作る（本番DBは読み取りのみ）。"""
    from core import bysite
    if not args.rebuild:
        added = bysite.append_new()
        print(f"追記先: {bysite.OUT_DIR}")
        if not added:
            print("追記する新しい行はありません（前回の続きから差分のみ。過去の版は消しません）")
        for k, v in sorted(added.items()):
            print(f"  {k:<10} prices +{v['prices']} / indicators +{v['indicators']} / bulk_files +{v['bulk_files']}")
        return 0
    sources = normalize_list(args.sources or "") or None
    sources = [s.lower() for s in sources] if sources else None
    report = bysite.build(sources=sources)
    if not report:
        print("対象データがありません（DBが空の可能性があります）")
        return 1
    print(f"出力先（今の姿のスナップショット）: {bysite.SNAPSHOT_DIR}")
    for r in report:
        extra = f"（うち表に変換できない原本 {r['raw_only']}件）" if r["raw_only"] else ""
        print(f"  {r['source']:<10} {r['label']:<28} {r['tables']}テーブル / {r['rows']:,}行 "
              f"→ {r['path']}{extra}")
    return 0


def cmd_market(args):
    """nikkei225jp.com の市場データ（独立ソース）を取得・取り込み・一覧する。既存DBは触らない。"""
    from core import store, market225 as mk
    store.market_register_sources(mk.SOURCES)
    if args.list:
        print(f"{'ソース':<22}{'地域':<5}{'URL状態':<8}{'自動':<5}{'取得回数':<8}{'最終件数':<8} 最終取得")
        for d in store.market_datasets():
            print(f"{d['source_id']:<22}{d['region']:<5}{d['url_status'] or '':<8}"
                  f"{'o' if d['enabled'] else '-':<5}{d['fetches'] or 0:<8}{d['last_rows'] if d['last_rows'] is not None else '-':<8} {d['last_fetch'] or ''}")
        return 0
    if args.ingest:
        path = args.ingest
        results = []
        if os.path.isfile(path) and path.lower().endswith(".json"):
            try:
                obj = json.load(open(path, encoding="utf-8"))
            except Exception as e:
                print(f"JSONを読めません: {e}"); return 1
            if isinstance(obj, dict) and "results" in obj:
                results = mk.ingest_inspection_bundle(obj, store=store)   # 点検バンドル
            else:
                print("点検JSON（results配列）ではありません。"); return 1
        elif os.path.isdir(path):
            for fn in sorted(os.listdir(path)):                          # <ソース名>.js/.json を個別取り込み
                name = mk.resolve_source({"name": fn, "url": fn})
                if name:
                    raw = open(os.path.join(path, fn), encoding="utf-8", errors="replace").read()
                    results.append(mk.ingest_raw(name, raw, store=store))
        else:
            print("--ingest には 点検JSON か、原本を入れたフォルダを指定してください。"); return 1
        ok = sum(1 for r in results if not r.get("skipped") and r.get("rows"))
        print(f"取り込み: {ok}ソース / 省略(同一内容) {sum(1 for r in results if r.get('skipped'))}")
        for r in results:
            tag = "skip" if r.get("skipped") else (r.get("parse_status") or "")
            print(f"  {str(r.get('name')):<22} {r.get('rows', 0):>6}件  {tag}"
                  + (f"  {r.get('error')}" if r.get("error") else ""))
        return 0
    if args.fetch is not None:
        names = normalize_list(args.fetch) or None
        from core import fetchlock
        lock = fetchlock.acquire("market", "コマンド")
        if lock is None:
            print(f"{fetchlock.describe(fetchlock.other())}。終わってからもう一度実行してください（終了コード {fetchlock.BUSY_EXIT}）")
            return fetchlock.BUSY_EXIT
        print("ライブ取得（直列・1.5秒以上の間隔・403/429で全停止）…")
        try:
            results = mk.fetch_live(names, logger=lambda lv, m: print(f"  [{lv}] {m}"), store=store)
        finally:
            lock.release()
        print(f"完了: {sum(1 for r in results if r.get('rows'))}ソース取得")
        return 0
    if args.export:
        from core import exporter
        sources = {sid: store.market_records(sid, latest_only=not args.all)
                   for sid in store.market_record_sources()}
        if not sources:
            print("取り込み済みの市場データがありません。先に --ingest か --fetch をしてください。"); return 1
        path = exporter.export_market(store.market_datasets(), sources)
        print(f"書き出しました: {path}（{len(sources)}ソース）")
        return 0
    print("使い方: cli.py market --list / --ingest <点検JSON|フォルダ> / --fetch [ソース名,...] / --export")
    return 1


def cmd_schedule(args):
    import schedule
    cfg = load_settings()
    modes = args.modes.split(",") if args.modes else cfg.get("schedule_modes", ["taisyaku"])
    times = args.at.split(",") if args.at else cfg.get("schedule", ["15:20"])

    def job_fn():
        if not is_business_day(date.today()):
            print("営業日ではないためスキップします")
            return
        from core import runticket
        held = runticket.check(load_settings())[1]
        if held:                                   # 統合運転の日は、コントローラーが取得を頼む
            print(f"見送ります：{held}")
            return
        for m in modes:
            print(f"--- 自動実行: {m} ---")
            ns = argparse.Namespace(mode=m, file=None, tickers=None, all=False,
                                    as_of=None,
                                    market=None, sector=None, sector17=None,
                                    scale=None, domestic=False,
                                    format=None, start=None, end=None)
            cmd_run(ns)

    for t in times:
        schedule.every().day.at(t.strip()).do(job_fn)
    print(f"スケジューラ起動: {', '.join(times)} / モード {', '.join(modes)}")
    print("Ctrl+C で終了")
    while True:
        schedule.run_pending()
        time.sleep(20)


def cmd_tne_setup(args):
    """セット：T_N_E と抽出ロイド君in・抽出ロイド君out/Raw を作る（あるものはそのまま）。"""
    from core import tne
    from core.settings import load_settings
    cfg = load_settings()
    if args.root:
        cfg = dict(cfg, tne_root=args.root)
    res = tne.setup(cfg)
    print(f"T_N_E: {res['root']}（{'もともとあった' if res['root_existed'] else '新しく作った'}）")
    for d in res["made"]:
        print(f"  作った: {d}")
    if not res["made"]:
        print("  作るフォルダはありませんでした（全部そろっています）")
    if not res["enabled"]:
        print("  ※ 設定「T_N_E に保存する」がオフなので、まだ保存はしません")
    return 0


def main():
    from core.version import APP_VERSION, build_info
    p = argparse.ArgumentParser(prog="extractor-droid",
                                description=f"抽出ロイド君1号 {build_info()['label']}")
    p.add_argument("--version", action="version",
                   version=f"抽出ロイド君1号 {APP_VERSION}")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="1回だけ実行")
    r.add_argument("--mode", required=True, choices=list(MODES))
    r.add_argument("--file", help="証券コードのCSV/Excel（A列）")
    r.add_argument("--result-json", action="store_true",
                   help="最後の1行に結果を JSON で出す（ほかのツールから呼ぶとき用）")
    r.add_argument("--tickers", help="カンマ区切りの証券コード")
    r.add_argument("--all", action="store_true", help="銘柄マスターの全銘柄を対象にする")
    r.add_argument("--market", action="append", help="市場区分で絞る（複数可）")
    r.add_argument("--sector", action="append", help="33業種で絞る（複数可）")
    r.add_argument("--sector17", action="append", help="17業種で絞る（複数可）")
    r.add_argument("--scale", action="append", help="規模区分で絞る（複数可）")
    r.add_argument("--domestic", action="store_true", help="内国株式のみ")
    r.add_argument("--format", choices=["xlsx", "csv", "parquet"])
    r.add_argument("--start"); r.add_argument("--end")
    r.add_argument("--as-of", dest="as_of", help="merge の基準日 (YYYY-MM-DD)")
    r.add_argument("--jpx-latest", dest="jpx_latest", action="store_true",
                   help="jpxquote: 日足は現在の最新1日だけにする（既定は取得できる日付のすべて）")
    r.set_defaults(func=cmd_run)

    e = sub.add_parser("export", help="DBから書き出す")
    e.add_argument("--what", default="prices", choices=["prices", "margins", "indicators"])
    e.add_argument("--tickers"); e.add_argument("--start"); e.add_argument("--end")
    e.add_argument("--format", choices=["xlsx", "csv", "parquet"])
    e.set_defaults(func=cmd_export)

    m = sub.add_parser("stocks", help="銘柄マスターの取込・確認")
    m.add_argument("--file", help="JPX上場銘柄一覧(data_j.xls) または コード+銘柄名のCSV/Excel")
    m.add_argument("--sectors", action="store_true", help="33業種の内訳も表示")
    m.set_defaults(func=cmd_stocks)

    im = sub.add_parser("import", help="手持ちデータを蓄積DBへ注入")
    im.add_argument("files", nargs="+", help="CSV / Excel / quantsniper.db（複数可）")
    im.add_argument("--policy", default="skip", choices=["skip", "overwrite"],
                    help="skip=既存の日付を守る（既定） / overwrite=上書き")
    im.set_defaults(func=cmd_import)

    rf = sub.add_parser("refill", help="株価が止まっている銘柄を探してYahoo日足で取り直す（--dry-runで確認だけ）")
    rf.add_argument("--days", type=int, default=3, help="今あるはずの最新日より何日古ければ「止まっている」とみなすか（既定3）")
    rf.add_argument("--range", help="取得期間（1mo/3mo/6mo/1y/2y/5y/10y/max）。省略時は抜けている日数から自動")
    rf.add_argument("--include-missing", action="store_true", help="銘柄マスターにあって株価が1日も無い銘柄も対象にする")
    rf.add_argument("--dry-run", action="store_true", help="対象と見込み時間を出すだけで取得しない")
    rf.set_defaults(func=cmd_refill)

    mi = sub.add_parser("minute", help="指定した銘柄の、1日分の1分足をYahooから取る（直近30日ほど）")
    mi.add_argument("--tickers", required=True, help="証券コード（カンマ区切り）")
    mi.add_argument("--date", help="取る日 YYYY-MM-DD（省略時は今日）")
    mi.add_argument("--result-json", action="store_true", help="最後の1行に結果を JSON で出す")
    mi.set_defaults(func=cmd_minute)

    mk = sub.add_parser("market", help="nikkei225jp.com の市場データ（独立ソース）取得・取り込み・一覧。既存DBは触らない")
    mk.add_argument("--list", action="store_true", help="登録ソースと取り込み状況を一覧")
    mk.add_argument("--ingest", help="保存済み原本を取り込む（点検JSON か、<ソース名>.js/.json を入れたフォルダ）")
    mk.add_argument("--fetch", nargs="?", const="", help="ライブ取得（直列1.5秒・403/429で全停止）。カンマ区切りでソース指定可。省略で確定URL全部")
    mk.add_argument("--export", action="store_true", help="取り込み済みの市場データを xlsx で書き出す（ソース別シート）")
    mk.add_argument("--all", action="store_true", help="--export で全取得ぶんを対象にする（既定は最新ぶんのみ）")
    mk.set_defaults(func=cmd_market)

    bs = sub.add_parser("bysite", help="取得先（サイト）別のDBへ追記（既定）／--rebuildで今の姿を作り直す。本番DBは読み取りのみ")
    bs.add_argument("--rebuild", action="store_true", help="追記ではなく、今の姿を data/by_source/snapshot/ に作り直す")
    bs.add_argument("--sources", help="--rebuild時のみ。カンマ区切りで対象を絞る（例: jpx,yahoo,taisyaku）")
    bs.set_defaults(func=cmd_bysite)

    bk = sub.add_parser("backup", help="蓄積DBの控えを取る／一覧／戻す（理念3）")
    bk.add_argument("--list", action="store_true", help="取ってある控えを一覧する")
    bk.add_argument("--restore", metavar="名前", help="指定した控えからDBを戻す（戻す前に今のDBも控える）")
    bk.add_argument("--keep", type=int, default=10, help="残す世代数（既定10）")
    bk.set_defaults(func=cmd_backup)

    s = sub.add_parser("schedule", help="自動実行を常駐させる")
    s.add_argument("--at", help="HH:MM,HH:MM")
    s.add_argument("--modes", help="taisyaku,jpx")
    s.set_defaults(func=cmd_schedule)

    tn = sub.add_parser("tne-setup", help="セット：デスクトップ（または設定 tne_root）に T_N_E と抽出ロイド君in/out を作る")
    tn.add_argument("--root", help="T_N_E の場所（この回だけ。保存するなら設定 tne_root）")
    tn.set_defaults(func=cmd_tne_setup, no_db=True)

    args = p.parse_args()          # --help のときはここで終わる（DBを作らない）
    if getattr(args, "no_db", False):
        sys.exit(args.func(args) or 0)
    store.init_db()
    store.seed_stocks_if_empty()
    sys.exit(args.func(args) or 0)


if __name__ == "__main__":
    main()
