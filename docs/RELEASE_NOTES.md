# リリース情報（RELEASE_NOTES）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

## 配り方
決まった「リリース」の手順やタグは無い（`git tag` は空）。利用者は main の ZIP を取り直して上書きする（`setup\zip_update.ps1` も使える。`settings.json`・`data`・`output`・`logs`・`run` は上書きしない）。そのため **main に入った時点が実質のリリース**。

## 1.0.0（ベースライン・2026-12-13 時点の main `e2a0b50`）
この資料を作った時点の中身。主なもの：
- 取得モード56個（公式配布・公式API・公開ページ・PTS・地方取引所・海外指数・DB内のまとめ）
- 統合ポータル（画面41）・設定173項目・API 144本・コマンド10個
- 一括起動・終了・点検（`setup.bat`・`start_all.bat`・`stop_all.bat`・`health_check.bat`、PR #135）
- 受け渡しフォルダ `T_N_E` への原本・加工の写し（PR #137）
- JPX新規上場銘柄一覧の1社1行版 `IPO_1社1行`（PR #136）
- 既知の問題は [KNOWN_ISSUES](KNOWN_ISSUES.md)

次からは、配るたびにここへ「版・日付・入った変更・利用者がすること（setup.bat を1回など）」を書く（[PROJECT_RULES](PROJECT_RULES.md)）。
