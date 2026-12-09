"""週次トリガーの画面を実ブラウザで確かめる。

画面のJSは単体テストでは動かないので、Chromiumでトップページを開いて
  ・予定を足す→一覧に出る→保存すると /api/settings に残る
  ・読み込み直しても残っている
  ・消せる
  ・おかしい予定はエラーが画面に出る（黙って消えない）
  ・日次トリガーの欄を壊していない
を見る。設定ファイルは作業用に逃がすので、実機の設定は触らない。

使い方: python tools/check_weekly_ui.py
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

    import app as appmod
    # threaded=True：画面は同時に何本も叩くので、1本ずつだと待たされて固まる
    server = make_server("127.0.0.1", 0, appmod.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    problems: list[str] = []

    def saved():
        with open(settings_mod.CFG_PATH, encoding="utf-8") as fh:
            return json.load(fh)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/extract", wait_until="load")   # 自動トリガーの欄は一括抽出ページ
        page.wait_for_timeout(900)

        # ① 欄がある
        for el in ("wkEnabled", "wkDay", "wkTime", "wkMode", "wkAdd", "wkSave", "wkHoliday"):
            if page.locator(f"#{el}").count() == 0:
                problems.append(f"① #{el} が画面に無い")
        if problems:
            browser.close()
            server.shutdown()
            print("見つかった問題:")
            for p in problems:
                print("  -", p)
            return 1

        # ② 曜日が7つ、既定は木曜
        days = page.locator("#wkDay option").all_text_contents()
        if [d[0] for d in days] != list("月火水木金土日"):
            problems.append(f"② 曜日の並びがおかしい（{days}）")
        if page.input_value("#wkDay") != "木":
            problems.append("② 既定が木曜になっていない")
        if "まだ予定がありません" not in page.inner_text("#wkList"):
            problems.append("② 予定が空のときの案内が出ていない")

        # ③ 銘柄指定が要るモードは選べない（自動実行できないため）
        modes = page.locator("#wkMode option").evaluate_all(
            "els => els.map(e => e.value)")
        from core.settings import MODES
        bad = [m for m in modes if MODES.get(m, {}).get("tickers")]
        if bad:
            problems.append(f"③ 銘柄指定が要るモードが選べてしまう（{bad}）")
        if "kabutaiw" not in modes:
            problems.append("③ 株券等貸借（週間）が選べない")

        # ④ 足して保存すると残る
        page.select_option("#wkDay", "木")
        page.fill("#wkTime", "09:00")
        page.select_option("#wkMode", "kabutaiw")
        page.click("#wkAdd")
        page.wait_for_timeout(200)
        if "木曜 09:00" not in page.inner_text("#wkList"):
            problems.append("④ 足した予定が一覧に出ない")
        page.check("#wkEnabled")
        page.select_option("#wkHoliday", "shift")
        page.click("#wkSave")
        page.wait_for_timeout(700)
        cfg = saved()
        if cfg.get("weekly_rules") != [["木", "09:00", "kabutaiw"]]:
            problems.append(f"④ 設定に残っていない（{cfg.get('weekly_rules')}）")
        if cfg.get("weekly_enabled") is not True:
            problems.append("④ 有効が保存されていない")
        if "木曜 09:00" not in page.inner_text("#wkStatus"):
            problems.append("④ 保存後の案内に予定が出ていない")

        # ⑤ 読み込み直しても残っている
        page.reload(wait_until="load")
        page.wait_for_timeout(900)
        if "木曜 09:00" not in page.inner_text("#wkList"):
            problems.append("⑤ 読み込み直すと予定が消える")
        if not page.is_checked("#wkEnabled"):
            problems.append("⑤ 読み込み直すと有効が外れる")

        # ⑥ 2件目を足せる／消せる
        page.select_option("#wkDay", "金")
        page.fill("#wkTime", "16:00")
        page.select_option("#wkMode", "kabutaiw")      # 読み込み直すと先頭に戻る
        page.click("#wkAdd")
        page.wait_for_timeout(200)
        if page.locator("#wkList .wk-row").count() != 2:
            problems.append("⑥ 2件目が足せない")
        page.locator("#wkList button[data-wk]").first.click()
        page.wait_for_timeout(200)
        if page.locator("#wkList .wk-row").count() != 1:
            problems.append("⑥ 消せていない")
        page.click("#wkSave")
        page.wait_for_timeout(700)
        if saved().get("weekly_rules") != [["金", "16:00", "kabutaiw"]]:
            problems.append(f"⑥ 消した結果が保存されない（{saved().get('weekly_rules')}）")

        # ⑦ 同じ予定は二重に足せない
        page.select_option("#wkDay", "金")
        page.fill("#wkTime", "16:00")
        page.select_option("#wkMode", "kabutaiw")
        page.click("#wkAdd")
        page.wait_for_timeout(200)
        if "すでにあります" not in page.inner_text("#wkStatus"):
            problems.append("⑦ 同じ予定が二重に足せてしまう")

        # ⑧ サーバーが弾いた理由が画面に出る（黙って消えない）
        bad_save = page.evaluate("""async () => {
          const r = await fetch("/api/settings", {method:"POST",
            headers:{"Content-Type":"application/json"},
            body: JSON.stringify({weekly_rules: [["ほ","09:00","kabutaiw"]]})});
          return {status: r.status, body: await r.text()};
        }""")
        if bad_save["status"] == 200:
            problems.append("⑧ おかしい曜日が保存できてしまう")
        else:
            # 生のJSONは \u エスケープなので、読んでから日本語を見る
            reason = json.loads(bad_save["body"]).get("error", "")
            if "週次トリガー" not in reason or "曜日" not in reason:
                problems.append(f"⑧ 断る理由が分かりにくい（{reason[:80]}）")

        # ⑨ 日次トリガーの欄を壊していない
        for el in ("trigEnabled", "trigMode", "trigTimes", "trigSave"):
            if page.locator(f"#{el}").count() == 0:
                problems.append(f"⑨ 日次トリガーの #{el} が消えている")
        page.check("#trigEnabled")
        page.fill("#trigTimes", "08:45")
        page.click("#trigSave")
        page.wait_for_timeout(700)
        if saved().get("trigger_times") != ["08:45"]:
            problems.append("⑨ 日次トリガーが保存できなくなっている")
        if saved().get("weekly_rules") != [["金", "16:00", "kabutaiw"]]:
            problems.append("⑨ 日次を保存すると週次が消える")

        if errors:
            problems.append(f"JSエラー: {errors[:3]}")
        browser.close()

    server.shutdown()
    if problems:
        print("見つかった問題:")
        for p in problems:
            print("  -", p)
        return 1
    print("週次トリガーの画面：確認した項目はすべて通りました")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
