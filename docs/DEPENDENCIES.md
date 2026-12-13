# 依存関係（DEPENDENCIES）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

## Python
3.10〜3.14（`setup/launch.ps1` が探す範囲）。3.14 で全ライブラリが動くかは一部未確認（SPEC 第16章 #8）。

## 起動に要るもの（`requirements-core.txt`。setup.bat が入れる）

| ライブラリ | 版の指定 | 用途 |
|---|---|---|
| flask | >=3.0,<4 | 画面とAPI |
| pandas | >=2.0,<3 | 表の処理 |
| numpy | >=1.26,<3 | 数値 |
| openpyxl | >=3.1 | Excel の書き出し |
| beautifulsoup4 | >=4.12 | HTML の解析 |
| lxml | >=5,<6 | HTML 表の解析 |
| schedule | >=1.2 | 予約実行 |
| xlrd | ==1.2.0 | 古い .xls を読む（pandas を通さず直接） |
| pdfplumber | >=0.11 | JPX の PDF |
| pypdf | >=4.0 | 壊れた PDF の修復 |
| scikit-learn | >=1.3 | 機械学習 |
| joblib | >=1.3 | 学習済みモデルの保存 |
| playwright | >=1.40 | ブラウザが要るページ（Chromium は setup で入れる） |
| pyarrow | >=14 | Parquet |
| psutil | >=5.9 | 起動・終了・点検で本体のプロセスを確かめる（PR #135 で追加） |

## 任意（`requirements.txt` の残り）
camelot-py・pdf2image・pytesseract・PyMuPDF・paddleocr・paddlepaddle・lightgbm など。無くても本体は動く（その機能だけ使えない）。

## Python 以外
- Chromium（Playwright が入れる）
- Windows：PowerShell 5.1（BAT が呼ぶ）。winget（Python が無いときに入れるのに使う）
- 任意：poppler・tesseract（OCR）

## 外のサービス（初期値はオフ）
J-Quants・Alpha Vantage・Massive（APIキー）、アラートの Webhook、Google Apps Script の受け皿。

## 更新するとき
ライブラリを上げるときは、全テスト（`python -m pytest -q`）を回し、[CHANGE_IMPACT](CHANGE_IMPACT.md) と CHANGELOG に書く。上限（`<3` など）は「新しすぎて壊れる」事故を防ぐためなので、外すときは理由を DECISIONS に書く。
