"""設定でオンにしたモードが、一括抽出の画面にちゃんと出るかを実ブラウザで見る。

ここが壊れると「設定ではオンなのにボタンが無い」状態になり、
機能があるのに誰も使えない。単体テストでは画面のJSが動かないので見つからない。

見るもの:
  ・設定でゲートをオンにしたモードのボタンが、画面を開いた直後に出る
  ・項目を絞れるモードでは「抽出する項目を選ぶ」が出て、中身が並ぶ
  ・オフに戻すとボタンが消える

使い方: python tools/check_gate_ui.py
"""

import os
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# 画面にチェック欄があり、既定オフのゲート付きモードから選んだ見本。
# （全部試すと遅いので、取得先の種類がばらけるように選んである）
SAMPLES = [
    ("jax", "jax_enabled", "JAX_全銘柄_ナイト"),
    ("jpts", "jpts_enabled", "FSA四本値_夜"),
    ("tdnet", "tdnet_enabled", None),
    ("jscc", "jscc_enabled", None),
    ("regional", "regional_enabled", None),
    ("exstats", "exstats_enabled", None),
]


def main() -> int:
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    tmp = tempfile.mkdtemp()
    from core import settings as settings_mod
    settings_mod.CFG_PATH = os.path.join(tmp, "settings.json")

    import app as appmod
    from core.bulk import MODE_ITEMS

    server = make_server("127.0.0.1", 0, appmod.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    problems: list[str] = []

    # 設定ページと同じ道筋でゲートを開ける
    appmod.app.test_client().post(
        "/api/settings", json={g: True for _m, g, _i in SAMPLES})

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        # ① 開いた直後にボタンが出る（localStorage は空のまま）
        page.goto(f"{base}/extract", wait_until="load")
        page.wait_for_timeout(1500)
        for mode, gate, item in SAMPLES:
            if page.locator(f'#modes button[data-mode="{mode}"]').count() == 0:
                problems.append(f"① {gate} をオンにしたのに {mode} のボタンが出ない")

        # ② 項目を絞れるモードは「抽出する項目を選ぶ」が出て、中身が並ぶ
        for mode, _gate, item in SAMPLES:
            if mode not in MODE_ITEMS:
                continue
            btn = page.locator(f'#modes button[data-mode="{mode}"]')
            if btn.count() == 0:
                continue
            btn.first.click()
            page.wait_for_timeout(400)
            count = page.locator("#itemPickBox input[type=checkbox]").count()
            if count != len(MODE_ITEMS[mode]):
                problems.append(f"② {mode} の項目数が合わない"
                                f"（画面 {count} / 定義 {len(MODE_ITEMS[mode])}）")
            if item and page.locator(
                    f'#itemPickBox label:has-text("{item}")').count() == 0:
                problems.append(f"② {mode} に「{item}」が出ていない")

        # ③ オフに戻すと消える
        appmod.app.test_client().post("/api/settings", json={"jax_enabled": False})
        page.goto(f"{base}/extract", wait_until="load")
        page.wait_for_timeout(1500)
        if page.locator('#modes button[data-mode="jax"]').count():
            problems.append("③ ゲートをオフに戻してもボタンが残っている")

        if errors:
            problems.append(f"JSエラー: {errors[:3]}")
        browser.close()

    server.shutdown()
    if problems:
        print("見つかった問題:")
        for p in problems:
            print("  -", p)
        return 1
    print("設定でオンにしたモードが画面に出ること：確認した項目はすべて通りました")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
