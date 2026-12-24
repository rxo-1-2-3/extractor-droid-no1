"""「ストップ高ストップ安予想 一覧」のボタンを実ブラウザで確かめる（2026-12-24）。

画面のJSは単体テストでは動かないので、Chromiumで実際に開いて
  ・「ストップ高ストップ安予想 一覧（取る時間ごと）」の欄にボタンが7つ出る
  ・選ぶと一括の項目一覧がその構成に入れ替わる（一括は15件）
  ・証券コードが要る項目（JPX株価情報・クオート詳細・銘柄詳細）があるときだけ証券コード欄が出る
  ・コードを入れずに始めると止める。コードの要る項目を外せば、コードなしで始められる
  ・実行時に送られるJSONの mode・tickers・batch_include が合っている
  ・所要時間の目安が、コードの要るモードの秒数の合計で出る
  ・前からある「ストップ高安予想 専用」の一括は変わらない
を見る。送信は /api/start を差し替えて受け取るだけで、外部へは何も飛ばさない。
設定は書きかえない（画面の設定はブラウザの localStorage だけ。使い捨てのブラウザで開く）。

使い方: python tools/check_yoso_ui.py
        Chromium が無い環境では CHROME=/usr/bin/google-chrome のように場所を渡す。
"""

import json
import os
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

YOSO = ["batch_yoso_all", "batch_yoso_morning", "batch_yoso_open", "batch_yoso_am_end",
        "batch_yoso_pm", "batch_yoso_close", "batch_yoso_evening"]
TICKER_STEPS = ["jpxquote", "jquote_detail", "jpxdetail"]


def main() -> int:
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    from app import app
    from core.settings import MODES

    server = make_server("127.0.0.1", 0, app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    problems: list[str] = []

    def labels(page):
        return page.eval_on_selector_all(".bchk", "els => els.map(e => e.value)")

    def set_codes(page, text):
        # 欄が隠れていても中身は残るので、隠れているときも入れられるように JS で入れる
        page.evaluate("t => { const el = document.getElementById('tickers'); el.value = t;"
                      " el.dispatchEvent(new Event('input', {bubbles: true})); }", text)

    def ticker_shown(page):
        return page.evaluate("!document.getElementById('tickerPanel').hidden")

    try:
        with sync_playwright() as pw:
            exe = os.environ.get("CHROME") or None
            browser = pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch()
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            sent: list[dict] = []
            page.route(f"{base}/api/start", lambda route: (
                sent.append(json.loads(route.request.post_data or "{}")),
                route.fulfill(status=200, content_type="application/json",
                              body='{"job_id":"dummy","count":1}')))

            page.goto(f"{base}/extract")
            page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")

            # 1. 欄とボタン
            groups = page.eval_on_selector_all(".modegroup", "els => els.map(e => e.textContent)")
            if "ストップ高ストップ安予想 一覧（取る時間ごと）" not in groups:
                problems.append(f"一覧の欄が無い（欄: {groups}）")
            for k in YOSO:
                if page.locator(f'.mode[data-mode="{k}"]').count() != 1:
                    problems.append(f"{k} のボタンが無い")
            if problems:
                raise SystemExit(_report(problems))

            # 2. 一括：15件・証券コード欄が出る・コードなしでは始めない
            page.click('.mode[data-mode="batch_yoso_all"]')
            if labels(page) != MODES["batch_yoso_all"]["batch_modes"]:
                problems.append(f"一括の項目一覧が {labels(page)}")
            if not ticker_shown(page):
                problems.append("一括で証券コード欄が出ない")
            set_codes(page, "")
            page.click("#start", force=True)
            page.wait_for_timeout(300)
            if sent:
                problems.append("コードが空なのに /api/start が呼ばれた")

            # 3. コードを入れて始める → mode・tickers が送られ、batch_include は送らない（全部）
            set_codes(page, "7203\n6758")
            hint = page.text_content("#planHint") or ""
            if "対象2件" not in hint:
                problems.append(f"目安の表示が {hint!r}")
            page.click("#start")
            page.wait_for_timeout(400)
            if not sent:
                problems.append("/api/start が呼ばれなかった")
            else:
                body = sent[-1]
                if body.get("mode") != "batch_yoso_all":
                    problems.append(f"送信された mode が {body.get('mode')!r}")
                if not {"7203", "6758"} <= {str(t).split(".")[0] for t in body.get("tickers") or []}:
                    problems.append(f"送信された tickers が {body.get('tickers')}")
                if "batch_include" in (body.get("options") or {}):
                    problems.append("全部チェックなのに batch_include が送られた")

            # 4. コードの要る項目を外す → 欄が消え、コードなしで始められる
            for k in TICKER_STEPS:
                page.uncheck(f'.bchk[value="{k}"]')
            if ticker_shown(page):
                problems.append("コードの要る項目を外しても証券コード欄が消えない")
            set_codes(page, "")
            n0 = len(sent)
            # 3. の実行で開始ボタンは押せない状態（ダミーのジョブ）なので、押せる状態に戻す
            page.evaluate("document.getElementById('start').disabled = false")
            page.click("#start")
            page.wait_for_timeout(400)
            if len(sent) == n0:
                problems.append("コードの要る項目を外したのに始められない")
            else:
                inc = (sent[-1].get("options") or {}).get("batch_include")
                want = [k for k in MODES["batch_yoso_all"]["batch_modes"] if k not in TICKER_STEPS]
                if inc != want:
                    problems.append(f"batch_include が {inc}")

            # 5. 全部に戻す → 大引け後は欄が出て、目安は 2銘柄×（2＋3秒）
            page.click("#batchAll")
            page.click('.mode[data-mode="batch_yoso_close"]')
            if labels(page) != MODES["batch_yoso_close"]["batch_modes"]:
                problems.append(f"大引け後の項目一覧が {labels(page)}")
            if not ticker_shown(page):
                problems.append("大引け後で証券コード欄が出ない")
            set_codes(page, "7203\n6758")
            hint = page.text_content("#planHint") or ""
            if "約1分" not in hint:
                problems.append(f"大引け後の目安が {hint!r}（2銘柄×5秒＝10秒→約1分のはず）")

            # 6. 夕方はコードの要るモードが無い
            page.click('.mode[data-mode="batch_yoso_evening"]')
            if labels(page) != MODES["batch_yoso_evening"]["batch_modes"]:
                problems.append(f"夕方の項目一覧が {labels(page)}")
            if ticker_shown(page):
                problems.append("夕方で証券コード欄が出ている")

            # 7. 前からある一括は変わらない
            page.click('.mode[data-mode="batch_stop"]')
            if labels(page) != MODES["batch_stop"]["batch_modes"]:
                problems.append(f"ストップ予想の一括の項目一覧が {labels(page)}")
            if ticker_shown(page):
                problems.append("ストップ予想の一括で証券コード欄が出ている")

            if errors:
                problems.append("JSエラー: " + " / ".join(errors[:3]))
            browser.close()
    finally:
        server.shutdown()

    return _report(problems)


def _report(problems: list[str]) -> int:
    if problems:
        print("NG")
        for p in problems:
            print("  -", p)
        return 1
    print("OK  欄とボタン7つ・項目一覧・証券コード欄の出し入れ・送信内容・目安、いずれも想定どおり")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
