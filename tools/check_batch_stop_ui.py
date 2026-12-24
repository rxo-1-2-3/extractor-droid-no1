"""ストップ予想の一括を実ブラウザで確かめる。

画面のJSは単体テストでは動かないので、Chromiumで実際に開いて
  ・「ストップ高安予想 専用」のボタンが2つ出る
  ・選ぶと一括の項目一覧がその構成（core/settings.py の batch_modes）だけに入れ替わる
    （2026-12-24：構成を書き写していたため、構成を変えたあと NG になっていた。設定から読むようにした）
  ・外したチェックが、モードを行き来しても外れたまま残る
  ・実行時に送られるJSONの mode と batch_include が合っている
を見る。送信は /api/start を差し替えて受け取るだけで、外部へは何も飛ばさない。

使い方: python tools/check_batch_stop_ui.py
"""

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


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

    try:
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))

            sent: list[dict] = []
            page.route(f"{base}/api/start", lambda route: (
                sent.append(json.loads(route.request.post_data or "{}")),
                route.fulfill(status=200, content_type="application/json",
                              body='{"job_id":"dummy","count":1}')))

            page.goto(f"{base}/extract")
            # 項目一覧は折りたたみ（details）の中にあるので開く
            page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
            for mode in ("batch_stop", "batch_stop_pre"):
                if page.locator(f'.mode[data-mode="{mode}"]').count() == 0:
                    problems.append(f"{mode} のボタンが無い")
            if problems:
                raise SystemExit(_report(problems))

            page.click('.mode[data-mode="batch_stop"]')
            got = labels(page)
            want = list(MODES["batch_stop"]["batch_modes"])
            if got != want:
                problems.append(f"大引け後の項目一覧が {got}（期待 {want}）")

            # 重い jpxquote を外して実行 → batch_include に残りが入る
            page.uncheck('.bchk[value="jpxquote"]')
            page.click("#start")
            page.wait_for_timeout(400)
            if not sent:
                problems.append("/api/start が呼ばれなかった")
            else:
                body = sent[-1]
                inc = (body.get("options") or {}).get("batch_include")
                if body.get("mode") != "batch_stop":
                    problems.append(f"送信された mode が {body.get('mode')!r}")
                if inc != [k for k in want if k != "jpxquote"]:
                    problems.append(f"batch_include が {inc}")

            page.click('.mode[data-mode="batch_stop_pre"]')
            if labels(page) != MODES["batch_stop_pre"]["batch_modes"]:
                problems.append(f"予想直前の項目一覧が {labels(page)}")

            page.click('.mode[data-mode="batch_stop"]')
            if page.locator('.bchk[value="jpxquote"]').is_checked():
                problems.append("外したチェックがモード切替で戻ってしまう")

            page.click('.mode[data-mode="batch"]')      # 既存の一括は19件のまま
            if len(labels(page)) < 15:
                problems.append(f"既存の一括の項目一覧が {len(labels(page))}件に減っている")

            if errors:
                problems.append("JSエラー: " + " / ".join(errors[:3]))
    finally:
        server.shutdown()

    return _report(problems)


def _report(problems: list[str]) -> int:
    if problems:
        print("NG")
        for p in problems:
            print("  -", p)
        return 1
    print("OK  ボタン・項目一覧の入れ替え・チェックの保持・送信内容、いずれも想定どおり")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
