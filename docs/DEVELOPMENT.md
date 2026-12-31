# 開発者向け（DEVELOPMENT）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

## 用意
```
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows は .venv\Scripts\pip
python -m playwright install chromium
python app.py                                    # http://127.0.0.1:5000
```

## 決まり
1. SPEC_PROMPT.md 第0章・第1章を先に読む（理念が最優先）。
2. [PROJECT_RULES](PROJECT_RULES.md) に従い、変えたら資料も直す。機能の追加・改修・不具合の修正は、6章の手順（作業前・実装時・実装後）で進め、7章の形で報告する（2026-12-20〜）。
3. 仲良し君が読む名前と列は変えない。足すときは別名で。
4. 速くするための変更（並列・待ち時間を下げる・回り込み）はしない（SPEC 第19章）。
5. 取得先の解析を変えたら、実物の原本を `tests/fixtures/` に入れてテストする。
6. BAT は英数字だけ・CRLF。

## テスト
```
python -m pytest -q          # 約2,250件。python -m unittest discover -s tests でも一部（約420件）を流せる
python tools/selfcheck.py
python tools/factcheck.py    # 仕様書とコード（KI-01 に注意）
```
- テストの中では、`data/`・`output/`・`settings.json`・取得の鍵・デスクトップが一時フォルダに切り替わる（`core/settings.py` の `_test_home`。どの流し方でも効く）。pytest では、本物に書こうとしたテストは落ちる（`tests/conftest.py`）。新しく書く場所を作るときは `settings.DATA_DIR`・`OUT_DIR` から作り、`"data/…"` のような相対の場所を書かない（KI-52）。
- `tests/test_launcher_e2e.py` は本物の本体を起こすので、ほかの `app.py` を止めてから。
- 試験用のポートは `EDN1_PORT`。

## ブランチと PR
main に PR でまとめる（スカッシュ）。利用者は Git を使わず ZIP で取るので、**main に入った時点で配られる**と考える。

PR の本文は [.github/pull_request_template.md](../.github/pull_request_template.md) の欄（変更前・変更後・変更理由・変更ファイル・影響範囲・テスト結果・未確認のこと・版の判定・資料）で書く。GitHub の画面で作ると自動で入る。`gh api` で作るときは、雛形の欄を写して本文のファイルを作る。

## 取説
README.md を直したら `python tools/build_manual.py`（`docs/manual.html`・`templates/_manual_body.html` を作り直す）。
