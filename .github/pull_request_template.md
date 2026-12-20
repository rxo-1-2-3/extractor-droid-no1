<!--
この雛形は docs/PROJECT_RULES.md 6章・7章（利用者の「03｜既存機能保護・機能追加・改修指示書」）の報告の形です。
欄は消さずに埋めてください。当てはまらない欄は「なし（理由）」と書きます。
試していないことを PASS と書かない。確かめられないことは「未確認のこと」に書き、完了扱いにしない。
-->

## 変更前

<!-- 変える前のふるまい（どの画面・モード・コマンド・出力ファイルで、どうなっていたか） -->

## 変更後

<!-- 変えた後のふるまい -->

## 変更理由

<!-- 利用者の依頼・不具合・既知の問題（KI-xx）・やり残し（T-xx）の番号 -->

## 変更ファイル

<!-- git diff origin/main --stat の結果、または一覧 -->

## 影響範囲

<!-- 調べた結果を書く。影響が無いと判断したものはその根拠も（docs/PROJECT_RULES.md 6.1・docs/CHANGE_IMPACT.md） -->

- [ ] 作業前に main を取り込み、触るファイルと、それを使っている所のコードを読んだ
- データベース（data/quantsniper.db・data/jsda_lending.sqlite・data/short_positions.sqlite・settings.json）:
- API（Flask の /api/*・cli.py のコマンド・取得記録 output/manifest の extractor-manifest/1）:
- 出力のファイル名・シート名・列（仲良し君が読むもの。docs/取得一覧.md）:
- 他機能（一括から呼ばれるか・FILE_REFERENCE の「使われる」）:
- 起動・終了処理（起動.bat・setup.bat・start_all.bat・stop_all.bat・health_check.bat・setup/launch.ps1・tools/launcher.py・app.py）:
- 外のアプリ（仲良し君・erume・T_N_E）:
- 取得先への負荷（1ホスト1.5秒の間隔・403/429 で止める・robots.txt）:
- 既存データ・古い settings.json との互換:

## テスト結果

<!-- 流したコマンド・環境・件数。PASS / FAIL / NOT TESTED / BLOCKED -->

- [ ] 追加・変更した機能のテスト:
- [ ] 関連する既存機能の再テスト:
- [ ] 回帰テスト（全テスト `python -m pytest -q`）:
- [ ] 仕様書とコードの照合（`python tools/factcheck.py`）:

## 未確認のこと

<!-- 既存機能への影響を確かめられなかったこと（例: Windows の実機・本物のキー）。無ければ「なし」 -->

## 版の判定

<!-- PATCH（不具合の修正・資料）／MINOR（機能を足した。名前と列は変えない）／MAJOR（仲良し君などとの約束を変えた。先に利用者の承認） -->

- 判定:

## 資料

<!-- docs/PROJECT_RULES.md 2章の表どおり。直さなかった資料は理由を書く -->

- [ ] CHANGELOG.md（未リリースに1行）
- [ ] FEATURES.md（機能に変わりが無ければ理由を書く）
- [ ] TEST_REPORT.md（流したテストを1行）
- [ ] CHANGE_IMPACT.md（変更を1件）
- [ ] 取得一覧.md（出力のファイル名・シート名・列が変わったとき）
- [ ] README.md・USER_MANUAL.md（操作が変わったとき。README を直したら `python tools/build_manual.py`）
- [ ] SPEC_PROMPT.md（仕様・ファイル構成が変わったとき）
- 直した:
- 直さなかった（理由）:
