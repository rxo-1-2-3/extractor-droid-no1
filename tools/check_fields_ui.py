"""「抽出する項目を選ぶ」と「途中から再開」を実ブラウザで確かめる。

画面のJSは単体テストでは動かないので、Chromiumで設定ページを開いて
  ・jpxquote の項目に 高値・安値・信用買残 が並ぶ
  ・チェックして保存すると /api/fields に残る
  ・途中から再開の記録が一覧に出て、消せる
を見る。設定ファイルと記録は作業用フォルダに逃がすので、実機の設定は触らない。

使い方: python tools/check_fields_ui.py
"""

import json
import os
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    tmp = tempfile.mkdtemp()
    from core import settings as settings_mod
    settings_mod.CFG_PATH = os.path.join(tmp, "settings.json")
    from core import chunk
    chunk.RESUME_DIR = os.path.join(tmp, "resume")

    import app as appmod
    appmod.chunkmod.RESUME_DIR = chunk.RESUME_DIR
    chunk.save("jpxquote", "fp", ["1301", "1332", "1333"], ["out1.xlsx"], 12345)

    # threaded=True：画面は同時に何本も叩くので、1本ずつだと待たされて固まる
    server = make_server("127.0.0.1", 0, appmod.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    problems: list[str] = []

    try:
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"{base}/settings")
            page.wait_for_selector("#fields-list details", timeout=15000)

            # 既定では折りたたみ。利用者が開くのと同じ状態にしてから見る
            page.evaluate("() => document.querySelectorAll('#fields-list details')"
                          ".forEach(d => { d.open = true; })")
            cols = page.locator('#fields-list details[data-mode="jpxquote"] .fieldsCols label')
            if cols.count() < 30:
                problems.append(f"jpxquote の選べる項目が {cols.count()}件")
            for want in ("高値", "安値", "信用買残", "終値"):
                if page.locator(f'#fields-list label:has-text("{want}")').count() == 0:
                    problems.append(f"{want} が項目に出ていない")

            # 日足の 高値・安値 だけチェックして保存
            checked = []
            for col in ("高値", "安値"):
                box = page.locator('#fields-list input[data-mode="jpxquote"]'
                                   '[data-sheet="JPX株価_日足"]'
                                   f'[data-col="{col}"]')
                if box.count() != 1:
                    problems.append(f"日足の {col} のチェック欄が {box.count()}個")
                    continue
                box.check()
                checked.append(col)
            if sorted(checked) != ["安値", "高値"]:
                problems.append(f"日足の高値・安値が見つからない（{checked}）")
            page.locator("#fields-save").click()
            page.wait_for_timeout(1200)
            status = page.locator("#fields-status").inner_text()
            if "保存しました" not in status:
                problems.append(f"保存できていない（{status}）")
            saved = json.loads(page.evaluate(
                "async () => JSON.stringify(await (await fetch('/api/fields')).json())"))
            got = (saved.get("selected") or {}).get("jpxquote", {}).get("JPX株価_日足")
            if sorted(got or []) != ["安値", "高値"]:
                problems.append(f"保存された選択が違う（{got}）")

            # 途中から再開
            row = page.locator("#resume-table tbody tr").first.inner_text()
            for want in ("3", "12,345"):
                if want not in row:
                    problems.append(f"再開の行に {want} が無い（{row!r}）")
            page.locator('#resume-table button[data-clear="jpxquote"]').click()
            page.wait_for_timeout(1000)
            if "途中で止まった抽出はありません" not in page.locator("#resume-table tbody").inner_text():
                problems.append("記録を消しても一覧に残っている")
            if "記録を消しました" not in page.locator("#resume-status").inner_text():
                problems.append("消したことが画面に出ない")
            if errors:
                problems.append("JSエラー: " + " / ".join(errors[:3]))
    finally:
        server.shutdown()

    if problems:
        print("NG")
        for p in problems:
            print("  -", p)
        return 1
    print("OK  項目の選択（保存・読み直し）と途中から再開（一覧・消去）が動いている")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
