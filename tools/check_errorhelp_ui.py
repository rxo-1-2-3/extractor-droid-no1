"""取れなかったファイルの表示・代わりのファイル・更新待ちの表を、実ブラウザで確かめる。

作業用フォルダに、前の日に両方取れた表と、きょう失敗した記録を作って読ませる。
  ・「取れなかった項目」の画面に、ファイル名・サイト名・URL・列の中身・代わり・合う割合が出る
  ・一括抽出の画面で取得が終わると、その取得で失敗したものが自動で出る
  ・更新待ちがあると表が出て、「取り直しをやめる」で送信される
外部へは何も飛ばさず、設定も書き換えない。

使い方: python tools/check_errorhelp_ui.py [画面の写真を保存するフォルダ]
"""

import json
import sys
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

URL = "https://www.japannext.co.jp/jnx_daily_stock_quotation_DAY_2026-12-24.csv"


def sample(folder):
    """試験用の取得記録と出力ファイル（中身は作り物）。"""
    import pandas as pd

    from core import errorhelp
    fsa = pd.DataFrame({"seccode": ["1301", "1302", "1303"], "fullname": ["会社A", "会社B", "会社C"],
                        "open": ["100", "200", "300"], "high": ["120", "220", "320"],
                        "low": ["90", "190", "290"], "close": ["110", "210", "310"]}
                       ).reindex(columns=errorhelp._ledger_cols("jpts", "FSA四本値_昼"))
    odx = pd.DataFrame({"コード": ["1301", "1302"], "銘柄名": ["会社A", "会社B"], "始値(円)": ["100", "200"],
                        "高値(円)": ["120", "221"], "安値(円)": ["90", "190"], "終値(円)": ["110", "210"]})
    old = (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds")
    now = datetime.now().isoformat(timespec="seconds")
    files = []
    for mode, sheet, df in (("jpts", "FSA四本値_昼", fsa), ("odx", "ODX日報_株券", odx)):
        path = Path(folder) / f"{mode}.xlsx"
        df.to_excel(path, sheet_name=sheet, index=False)
        files.append({"kind": "export", "mode": mode, "sheet": sheet, "path": str(path), "saved_at": old})
    for name, at, fs, res in (
            ("old", old, files, []),
            ("now", now, [], [{"outcome": "失敗", "mode": "jpts", "sheet": "FSA四本値_昼", "url": URL,
                               "reason": "HTTP Error 503: <b>Service Unavailable</b>", "at": now},
                              {"outcome": "失敗", "mode": "taisyaku", "sheet": "銘柄別残高一覧",
                               "reason": "接続が切れました", "at": now}])):
        rec = {"job_id": name, "mode": "batch_list_evening", "started_at": at, "out_dir": str(folder),
               "files": fs, "results": res}
        (Path(folder) / f"{name}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")


def main() -> int:
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    from app import app
    from core import autoget, fetchresults, freshness
    from core.settings import DEFAULT_SETTINGS

    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    problems, sent = [], []
    tmp = tempfile.TemporaryDirectory()
    sample(tmp.name)
    fetchresults._manifest_dir = lambda: tmp.name
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    wait = [{"button": "夕方", "site": "日証金", "sheet": "銘柄別残高一覧", "tries": 2, "last_at": "18:45",
             "next_at": "19:00", "why": "2026-12-23 の分でした（2026-12-24 の分を待っています）"}]

    def status(route):
        if route.request.method == "POST":
            sent.append(json.loads(route.request.post_data or "{}"))
            wait.clear()
        body = {**autoget.status(dict(DEFAULT_SETTINGS)), **freshness.status(dict(DEFAULT_SETTINGS)), "pending": wait}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    def expect(where, text, words):
        problems.extend(f"{where}: 「{w}」が出ていない" for w in words if w not in text)

    try:
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page(viewport={"width": 1280, "height": 1000}, device_scale_factor=2)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route(f"{base}/api/autoget", status)
            page.route(f"{base}/api/autoget/status", status)

            page.goto(f"{base}/fetch-results")
            page.wait_for_selector("#errorHelp .eh-item")
            text = page.inner_text("#errorHelp")
            expect("取れなかった項目", text, [
                "ファイル名", "jnx_daily_stock_quotation_DAY_2026-12-24.csv", "サイト名", "Japannext", URL,
                "<b>Service Unavailable</b>", "中身の例", "100、200、300", "代わり1", "ODX日報_株券",
                "列がそろう割合", "値が同じ割合", "88％", "2銘柄で比べた", "足りない列",
                "代わりになるファイルは見つかりませんでした"])
            if shots:
                page.locator("#errorHelp").screenshot(path=str(shots / "errors.png"))

            page.goto(f"{base}/extract")
            page.wait_for_selector("#staleRows tr")
            expect("更新待ち", page.inner_text("#staleBox"), ["15分ごと", "銘柄別残高一覧", "2026-12-23 の分でした", "19:00"])
            page.evaluate("() => ErrorHelp.job(document.getElementById('errorHelp'), 'now')")
            page.wait_for_selector("#errorHelp .eh-item")
            if page.evaluate("() => { const y = s => document.querySelector(s).getBoundingClientRect();"
                             " return y('#errorHelp').top < y('#log').bottom; }"):
                problems.append("エラーの表が、ログの下に無い")
            if page.locator("#errorHelp .eh-item").count() != 2:
                problems.append("取得が終わった画面の、失敗の件数が違う")
            if shots:
                page.locator("#listBox").screenshot(path=str(shots / "stale.png"))
            page.click("#staleCancel")
            page.wait_for_function("() => document.getElementById('staleBox').hidden")
            if sent != [{"cancel_pending": True}]:
                problems.append(f"「取り直しをやめる」の送信が {sent}")
            page.set_viewport_size({"width": 390, "height": 800})
            page.goto(f"{base}/fetch-results")
            page.wait_for_selector("#errorHelp .eh-item")
            if page.evaluate("() => document.getElementById('errorHelp').scrollWidth > window.innerWidth"):
                problems.append("スマホの幅で、横にはみ出す")
            if errors:
                problems.append("JSエラー: " + " / ".join(errors[:3]))
    finally:
        server.shutdown()
        tmp.cleanup()
    for p in problems:
        print("NG", p)
    if not problems:
        print("OK  エラーの中身・代わりのファイル・更新待ちの表、いずれも想定どおり")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
