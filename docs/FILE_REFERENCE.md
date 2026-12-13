# 全ファイルの役割（FILE_REFERENCE）

> 基準: main `e2a0b50`（2026-12-13 時点）。この資料は、コードと SPEC_PROMPT.md から機械的に作った一覧です。


配布される（Git で管理している）ファイルは **330個**。使っているうちにできるもの（DB・設定・取得した原本・記録）は最後の章。


- 役割は SPEC_PROMPT.md 4-1 の説明を写したもの。関係は import・テンプレート・`url_for` から数えたもの（動的な import は数えていない）。

- 「変更時の注意」が空のものは、下の「分類ごとの注意」を見る。


## 直下（21個）

| パス | 役割 | 関係 | 変更時の注意 | 状態 |
|---|---|---|---|---|
| `.gitignore` | Git に入れないものの一覧（settings.json・data の DB・output・logs・run など） | — |  | 使用中 |
| `BUILD_PROMPT.md` | ゼロから作り直すための構築プロンプト | — |  | 使用中 |
| `Git保存.bat` | 手元の変更をGitHubに保存（setup/git_save.ps1 を呼ぶ） | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `Git導入.bat` | Gitを入れて、このフォルダをGitHubとつなぐ（setup/git_setup.ps1 を呼ぶ） | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `Git更新.bat` | GitHubの最新版に更新（setup/git_update.ps1 を呼ぶ） | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `README.md` | 使い方の要約 | — | 直したら `python tools/build_manual.py` で取説（docs/manual.html ほか）を作り直す | 使用中 |
| `REMOTE_DESIGN.md` | 遠隔運用化（仲間内・ログイン・Google保存）の設計書 | — |  | 使用中 |
| `SPEC_PROMPT.md` | この仕様書（保守・改修用） | — | 直したら `python tools/factcheck.py` | 使用中 |
| `Script` | ブラウザのコンソールに貼るページ調査スクリプト（PageDataExtractor PRO。19種の情報を集める） | — |  | 使用中 |
| `app.py` | Flask本体。画面とAPIの入口。業務処理は書かない | 使う: `core/acquisition_presets.py`、`core/alerts.py`、`core/assoc.py`、`core/automl.py`、`core/autoviz.py`、`core/backtest.py`、`core/bulk.py`、`core/candidates.py` ほか<br>使われる: `tests/test_custom_batch.py`、`tests/test_feeds_recommended.py`、`tests/test_fetchresults.py`、`tests/test_fields_api.py`、`tests/test_formats.py`、`tests/test_launcher.py`、`tests/test_operations.py`、`tests/test_operations_browser.py` ほか14 | 画面とAPIの入口。API を変えたら API_REFERENCE と SPEC 第10章 | 使用中 |
| `apps_script_gsink.gs` | Google側の受け皿（Apps Script Web App/doPost）。Driveに抽出_<グループ>を自動作成し同名タブへ書込 | — |  | 使用中 |
| `cli.py` | コマンドで操作する入口。自動実行もここ | 使う: `core/bysite.py`、`core/exporter.py`、`core/importer.py`、`core/jobs.py`、`core/market225.py`、`core/runner.py`、`core/scrapers.py`、`core/settings.py` ほか | コマンドを変えたら SPEC 第11章（factcheck が照合） | 使用中 |
| `health_check.bat` | ダブルクリックで点検（tools/launcher.py health）。Python・ライブラリ・Chromium・フォルダ・設定・DB・本体・ポート・競合・空き容量。何も変えない・取得先には出ない | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `launch.ps1` | setup/launch.ps1 の複製（ルート）。起動.bat は setup/ 版を呼ぶため未使用の重複＝整理推奨 | — |  | 使われていない古い写し（本体は setup/launch.ps1） |
| `requirements-core.txt` | 起動に最低限のライブラリ（起動.bat が使う。新しすぎる版での事故を避けるため上限付き） | — |  | 使用中 |
| `requirements.txt` | 必要なライブラリ一覧（任意のPDF-OCR等も含む全部） | — |  | 使用中 |
| `settings.sample.json` | settings.json の見本（このファイル自体は読み込まれない。コピーして settings.json にする） | — |  | 使用中 |
| `setup.bat` | ダブルクリックで準備（setup/launch.ps1 -SetupOnly）。Python探し→.venv→足りないライブラリだけ導入→Chromium→tools/launcher.py check | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `start_all.bat` | ダブルクリックで起動（tools/launcher.py start）。二重起動しない・応答を確かめてからブラウザを開く・準備が足りなければ先に setup | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `stop_all.bat` | ダブルクリックで終了（tools/launcher.py stop）。このフォルダの本体だけを、取得中なら保存を待ってから止める | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `起動.bat` | ダブルクリックで起動（Python探し→.venv用意→ライブラリ導入→ブラウザ起動まで一括。setup/launch.ps1 を呼ぶだけ） | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |

## core/（88個）

| パス | 役割 | 関係 | 変更時の注意 | 状態 |
|---|---|---|---|---|
| `core/__init__.py` | パッケージの入口。openpyxl の印刷範囲などの不要な警告を出さない設定だけ | — | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/acquisition_presets.py` | 取得設定の保存用検証。資格情報は保存対象の項目に含めない。 | 使う: `core/bulk.py`、`core/settings.py`、`core/utils.py`<br>使われる: `app.py`、`tests/test_custom_batch.py`、`tests/test_operations_tools.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/alerts.py` | イベント駆動アラート（規制・売買停止等をSlack等へ通知） | 使う: `core/settings.py`<br>使われる: `app.py`、`core/change_alerts.py`、`core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/alphav.py` | Alpha Vantage API（alphav）。統一クエリAPIをfunction名で叩き9系統レスポンスを自動DataFrame化。Note/Information/Error検知で停止。要APIキー | 使う: `core/bulk.py`<br>使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/assoc.py` | 3色アソシエーション・エンジン（選択/関連/非関連） | 使う: `core/settings.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/automl.py` | ホワイトボックスAutoML（sklearn Pipeline＋重要度） | 使う: `core/settings.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/autoviz.py` | ルールベース自動グラフ生成（Plotlyダッシュボード） | 使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/backtest.py` | バックテスト（スクリーナーの条件を過去に当てはめて検証する・通信なし）。 | 使う: `core/screener.py`、`core/store.py`、`core/techind.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/browser.py` | ブラウザ管理。待ち方の自動切替・定期作り直し・通信の横取り | 使う: `core/jobs.py`、`core/settings.py`、`core/utils.py`<br>使われる: `core/runner.py`、`tools/factcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/bulk.py` | 日証金・JPX・PTS・JapanAlternativeXの一括ダウンロード | 使う: `core/alphav.py`、`core/cache.py`、`core/catalog.py`、`core/clean.py`、`core/dow.py`、`core/features.py`、`core/feedfinder.py`、`core/fibo.py` ほか<br>使われる: `app.py`、`core/acquisition_presets.py`、`core/alphav.py`、`core/dow.py`、`core/explore.py`、`core/feedfinder.py`、`core/fibo.py`、`core/formats.py` ほか58 | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/bysite.py` | 取得先（サイト）別のDBを作る（本番quantsniper.dbは読み取りのみ。data/by_source/<取得先>.dbを新規作成。prices/indicatorsはsource列で振り分け＝不明はunknownへ、margins等は分けられずその旨を明記） | 使う: `core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `cli.py`、`core/explore.py`、`core/runner.py` | DB を変えたら DATABASE と MIGRATIONS。既存の行は消さない（理念3） | 使用中 |
| `core/cache.py` | 原本キャッシュ。理念4（同じものを二度取らない）を全モードで効かせる。 | 使う: `core/manifest.py`、`core/settings.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`core/jaxquote.py`、`core/jpxdetail.py`、`core/jpxquote.py`、`core/jquote.py`、`core/kabutaiw.py`、`tests/conftest.py`、`tests/test_audit_fixes.py` ほか5 | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/candidates.py` | 翌営業日のS高/S安候補（pick_up / pick_down）。v3ルールの①②④のみ機械判定（③材料・配分・手動追加は人の判断）。しきい値は台帳306件から逆算（①:sr≥0.90、②④:逆行の許容0.05）。JAX夜間の銘柄リストがあれば基準値段・ストップ値段を公式値で判定（権利落ち・値幅拡大に対応）。別日のリストは一致率で検出して使わない | 使う: `core/pricerange.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/catalog.py` | JPX配布ファイル目録を索引にした日付指定ダウンロード | 使う: `core/settings.py`、`core/utils.py`<br>使われる: `app.py`、`core/bulk.py`、`core/runner.py`、`tests/test_catalog_merge.py`、`tools/catalog_merge.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/change_alerts.py` | 値の変化で知らせる（出来高急増・信用残の急増など）。 | 使う: `core/alerts.py`、`core/screener.py`、`core/settings.py`、`core/store.py`<br>使われる: `app.py`、`core/preferences.py`、`core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/chunk.py` | 大量抽出の分割保存と「続きから」。 | 使う: `core/exporter.py`、`core/settings.py`<br>使われる: `app.py`、`core/jpxdetail.py`、`core/jpxquote.py`、`tests/conftest.py`、`tests/test_chunk.py`、`tests/test_fields_api.py`、`tests/test_reuse_resume.py`、`tools/check_fields_ui.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/clean.py` | HTML統計表の整形（空疎行・セル結合・指数表記の正規化） | 使われる: `core/bulk.py`、`core/merge.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/consolelog.py` | start_all.bat で起動した本体の画面出力を logs/server_日付.log にも残す（時刻付き・秘密の値は***・14日分） | 使う: `core/preferences.py`、`core/settings.py`<br>使われる: `app.py`、`tests/test_launcher.py`、`tools/launcher.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/data/jpx_catalog.csv` | JPX配布ファイルの目録（日付指定DLの索引。公式URL・更新日時・内容説明） | — | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/dow.py` | ダウ平均ほかS&P Global指数API(get-performance-data...dot)。ホルダー別にシート化＋657項目スキャン。既存テーブルに書かず出力のみ。保存JSON取込(dow_json_path)推奨/Cookie(dow_cookie)でライブ可/指数切替(dow_index) | 使う: `core/bulk.py`、`core/manifest.py`<br>使われる: `core/bulk.py`、`tests/test_market_regressions.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/elliott.py` | エリオット波動の日足候補。終値の反転率でピボットを確定する。 | 使われる: `app.py`、`tests/test_ewave.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/ewave.py` | エリオット波動＋マーケットストラクチャの判定エンジン（Pine版 EW-MSS v2 の移植）。 | 使う: `core/store.py`<br>使われる: `app.py`、`core/runner.py`、`tests/test_ewave.py`、`tools/ewave_vs_pine.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/explore.py` | データ目録と銘柄別ステータス（読み取りのみ。bulk_filesの原本＋DB4表を「ファイル×シート」に並べ、見出しは原本の先頭25行から判定。選択（AND）と期間で抽出しoutputへxlsx。見出し・本文はoutput/.explore_cacheにキャッシュ） | 使う: `core/bulk.py`、`core/bysite.py`、`core/exporter.py`、`core/merge.py`、`core/settings.py`、`core/store.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/exporter.py` | Excel / CSV / Parquet(zstd)・型最適化への書き出し | 使う: `core/manifest.py`、`core/settings.py`、`core/utils.py`<br>使われる: `app.py`、`cli.py`、`core/chunk.py`、`core/explore.py`、`core/runner.py`、`tests/test_chunk.py`、`tests/test_exporter_limits.py`、`tests/test_nakayoshi_contract.py` ほか4 | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/extract.py` | 表の読み取り。表→JSON→画面 の自動切替と、列の取り違え検出 | 使う: `core/utils.py`<br>使われる: `core/runner.py`、`core/scrapers.py`、`tools/factcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/features.py` | 特徴量生成（調整後終値・多期間リターン・ボラ・フラグ・Sharpe評価） | 使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/feedfinder.py` | 組織のサイトからRSSを探す。 | 使う: `core/bulk.py`、`core/settings.py`、`core/utils.py`、`core/watch.py`<br>使われる: `app.py`、`core/bulk.py`、`tests/test_feedfinder.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/fetchresults.py` | 取れなかった・該当なし・見送りの記録を、取得記録（manifest）から集めて見せる。 | 使う: `core/settings.py`<br>使われる: `app.py`、`tests/test_fetchresults.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/fibo.py` | フィボナッチ・リトレースメント抽出。Investing.com保存JSONから各銘柄の水準(既定 23.6/38.2/50/61.8/78.6%、fibo_ratiosで変更可)を計算し、現在値が±許容幅(fibo_tolerance)に乗る銘柄を抽出。スイング範囲は intraday/month/year(fibo_timeframe)。市場区分別に複数JSONを fibo_sources で一括取り込み(JP株/米株/FX/先物/ETF/仮想通貨)。外部通信なし | 使う: `core/bulk.py`<br>使われる: `app.py`、`core/bulk.py`、`tests/test_market_regressions.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/fields.py` | 抽出する項目（列）を選ぶ。 | 使う: `core/jpxquote.py`、`core/jquote.py`、`core/settings.py`<br>使われる: `app.py`、`core/jpxdetail.py`、`core/jpxquote.py`、`core/jquote.py`、`tests/conftest.py`、`tests/test_fields.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/formats.py` | 原本の形式（PDF・xlsx・xls・CSV・JSON・HTML）で取得対象を絞る。 | 使う: `core/bulk.py`、`core/jpxsources.py`、`core/settings.py`<br>使われる: `app.py`、`core/bulk.py`、`core/preferences.py`、`core/runner.py`、`tests/test_formats.py`、`tests/test_jaxquote.py`、`tests/test_kabutaiw.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/gsink.py` | Google送信シンク（S1）。抽出結果をApps Script経由で抽出_<グループ>の同名タブへHMAC署名POST | 使われる: `core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/health.py` | データの健康診断（DBを読むだけ・通信なし）。 | 使う: `core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `app.py`、`tests/test_launcher.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/importer.py` | 手持ちデータの取り込み | 使う: `core/bulk.py`、`core/store.py`、`core/utils.py`<br>使われる: `app.py`、`cli.py`、`core/operations.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jaxquote.py` | JAX（Japan Alternative Market）の株式相場表。銘柄別の四本値。 | 使う: `core/bulk.py`、`core/cache.py`、`core/manifest.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_jax_api.py`、`tests/test_jaxquote.py`、`tests/test_manifest_results.py`、`tests/test_nakayoshi_contract.py`、`tests/test_pdf_progress.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jobs.py` | 実行中の仕事（ジョブ）の管理 | 使う: `core/preferences.py`、`core/settings.py`、`core/store.py`<br>使われる: `app.py`、`cli.py`、`core/browser.py`、`core/bulk.py`、`core/operations.py`、`core/runner.py`、`tests/test_batch_clock.py`、`tests/test_custom_batch.py` ほか7 | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpcal.py` | 東証の休場日カレンダー（土日・祝日〔振替・国民の休日・2019/2020/2021の特例込み〕・年末年始。外部ライブラリなし。2000〜2030年を祝日一覧と照合済み） | 使われる: `core/ychart.py`、`tools/db_quarantine.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpx_limit_news.py` | JPXのお知らせから制限値幅の拡大を読む（値段は推測しない） | 使う: `core/utils.py`、`core/watch.py`<br>使われる: `core/bulk.py`、`tests/test_market_regressions.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpxdetail.py` | JPX 上場会社詳細（JJK010030Action.do）自動取得モジュール。 | 使う: `core/bulk.py`、`core/cache.py`、`core/chunk.py`、`core/fields.py`、`core/manifest.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_jpxdetail.py`、`tools/simulate_jpx.py` | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/jpxpairrows.py` | 1社が上下2行に分かれたJPXの表（新規上場銘柄一覧）を1社1行にそろえた版「IPO_1社1行」を作る。元のシート・整形CSVは変えない | 使う: `core/twolevel.py`<br>使われる: `core/bulk.py`、`tests/test_jpx_pair_rows.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpxquote.py` | JPX株価情報（quote.jpx.co.jp）の公式JSONから株価・日足・投資指標を取得する。 | 使う: `core/bulk.py`、`core/cache.py`、`core/chunk.py`、`core/fields.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`core/fields.py`、`tests/test_jpxquote.py`、`tests/test_reuse_resume.py` | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/jpxreference.py` | 公開ページの一覧・資料リンクを取得し、既存のJPX一括とは別に保存する。 | 使う: `core/bulk.py`、`core/jpxsources.py`、`core/manifest.py`<br>使われる: `core/bulk.py`、`tests/test_log_fixes_20261212.py`、`tests/test_preferences.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpxregs.py` | lexis-asone JPX 定款等諸規則 自動取得モジュール。 | 使う: `core/bulk.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_jpxregs.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpxrules.py` | JPX 規則改正 新旧対照表 自動取得モジュール。 | 使う: `core/bulk.py`、`core/manifest.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_jpxrules.py`、`tests/test_log_fixes_20261212.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpxsources.py` | JPXの取得先一覧（1行足すと取得先が増える） | 使われる: `core/bulk.py`、`core/formats.py`、`core/jpxreference.py`、`core/settings.py`、`tests/test_jpx_pair_rows.py`、`tests/test_kabutaiw.py`、`tests/test_log_fixes_20261212.py`、`tests/test_nakayoshi_contract.py` ほか3 | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/jquants.py` | J-Quants(JPX公式API)日足取得（認証キー要。prices J印） | 使う: `core/bulk.py`、`core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jquote.py` | JPXクオートAPI（全上場銘柄の当日スナップ） | 使う: `core/bulk.py`、`core/cache.py`、`core/fields.py`、`core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`core/fields.py` | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/jscc.py` | JSCC（日本証券クリアリング機構）統計データ自動取得モジュール。 | 使う: `core/bulk.py`、`core/manifest.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_jscc.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/kabutaiw.py` | 日本証券業協会「株券等貸借取引状況（週間）」を取る。 | 使う: `core/bulk.py`、`core/cache.py`、`core/lendstore.py`、`core/manifest.py`、`core/normalize.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_crawl_additions.py`、`tests/test_kabutaiw.py`、`tests/test_xls_and_lending.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/ledger.py` | 予想台帳の取り込み・集計（的中率＝〇の数÷判定済み件数、損益＝前日終値×騰落率×100株、sr別の的中率）、予想を立てる時点の自動補完（前日終値だけをDBの日足から埋める。PTS等はDBに無いため対象外）、取引後の自動判定（4本値で的中・騰落率・結果。空欄のみ記入・記入済みは検算・15:45前の値は不使用。前場後場別の高安があればストップに触った立会も注記） | 使う: `core/pricerange.py`<br>使われる: `app.py`、`tools/factcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/lendstore.py` | 日証協「株券等貸借取引状況（週間）」の銘柄別明細を積んでおく場所。 | 使う: `core/settings.py`<br>使われる: `core/kabutaiw.py`、`core/merge.py`、`tests/conftest.py`、`tests/test_merge_review_20261212.py`、`tests/test_xls_and_lending.py` | DB を変えたら DATABASE と MIGRATIONS。既存の行は消さない（理念3） | 使用中 |
| `core/limitexpand.py` | 制限値幅の拡大（2営業日連続で該当した銘柄の、翌営業日の値幅）。 | 使う: `core/normalize.py`、`core/pricerange.py`、`core/settings.py`、`core/ticksize.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_formats.py`、`tests/test_limitexpand.py`、`tests/test_nakayoshi_contract.py`、`tests/test_ticksize.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/manifest.py` | 取得記録（manifest）。1回の実行で保存したファイルの一覧を JSON で残す。 | 使う: `core/settings.py`、`core/tne.py`<br>使われる: `core/bulk.py`、`core/cache.py`、`core/dow.py`、`core/exporter.py`、`core/jaxquote.py`、`core/jpxdetail.py`、`core/jpxreference.py`、`core/jpxrules.py` ほか10 | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/market225.py` | nikkei225jp.com（日本・米国市場＝独立ソース）の取得・解析・保存。5形式のJS文字列をevalせず括弧深度走査で読む＋f=1差分圧縮の復元。確定URL10本＋URL要検証（2026-11時点、404分を含む）を登録。既存のprices/margins/indicatorsには一切書かず market_* テーブルへ。意味未確定の列は c00.. / payload(JSON) で保持 | 使う: `core/bulk.py`、`core/store.py`<br>使われる: `app.py`、`cli.py`、`core/operations.py`、`tests/test_market_regressions.py`、`tests/test_operations.py`、`tests/test_operations_browser.py`、`tests/test_operations_tools.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/massive.py` | Massive API（massive）。api.massive.comのREST（158+）。header/query認証・next_urlページ送り・results表化とmetaシート分離。要APIキー | 使う: `core/bulk.py`<br>使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/merge.py` | 証券コードで横につなぐ（マスター作成） | 使う: `core/clean.py`、`core/lendstore.py`、`core/normalize.py`、`core/store.py`、`core/twolevel.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`core/explore.py`、`core/runner.py`、`tests/test_audit_fixes.py`、`tests/test_merge_review_20261212.py`、`tools/audit_sources.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/nextstep.py` | いまのDBの中身から「次にやること」を決める。 | 使う: `core/store.py`、`core/utils.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/normalize.py` | 表記ゆれを1か所で吸収する。 | 使う: `core/pricerange.py`<br>使われる: `app.py`、`core/bulk.py`、`core/kabutaiw.py`、`core/limitexpand.py`、`core/merge.py`、`tests/test_normalize.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/operations.py` | 日次の取得状況と取り込み前の確認。 | 使う: `core/importer.py`、`core/jobs.py`、`core/market225.py`、`core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `app.py`、`core/operations_history.py`、`tests/test_operations.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/operations_history.py` | DBに記録された原本・失敗の来歴と、日次運用レポート。 | 使う: `core/operations.py`、`core/utils.py`<br>使われる: `app.py`、`tests/test_operations_tools.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/pageguide.py` | 各ページの使い方説明。共通ヘッダーが page キーで引いて画面上部に出す。 | 使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/pdfconvert.py` | PDFを自動解析してスプレッドシート(xlsx)に変換する | 使う: `core/pdfparse.py`、`core/utils.py`<br>使われる: `app.py`、`core/bulk.py`、`core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/pdfparse.py` | JPXの相場表PDFを表にする。相場表はコードの後ろの注記記号（D/#/N/C/V/T。意味は未確認）も「注記」列に残す | 使われる: `core/bulk.py`、`core/pdfconvert.py`、`core/stqbar.py`、`tests/test_pdf_progress.py`、`tests/test_short_selling_pdf.py`、`tools/factcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/preferences.py` | 設定画面の項目・検証・画面に渡してよい値 | 使う: `core/change_alerts.py`、`core/formats.py`、`core/scheduler.py`、`core/settings.py`<br>使われる: `app.py`、`core/consolelog.py`、`core/jobs.py`、`tests/test_feedfinder.py`、`tests/test_feeds_recommended.py`、`tests/test_fields_api.py`、`tests/test_formats.py`、`tests/test_kabutaiw.py` ほか6 | 設定を変えたら CONFIGURATION と SPEC 第12章 | 使用中 |
| `core/pricerange.py` | 値幅制限（東証公式ルール表・制限値幅/ストップ高安の純計算。低位株のストップ安は0.1円が下限） | 使われる: `core/bulk.py`、`core/candidates.py`、`core/ledger.py`、`core/limitexpand.py`、`core/normalize.py`、`tests/test_formats.py`、`tests/test_limitexpand.py`、`tests/test_ticksize.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/remote.py` | 遠隔トリガー(B層)。/api/trigger のHMAC検証・許可リスト・レート・監査・dataset→実モード対応（手法は持たない） | 使う: `core/store.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/runfile.py` | 動いている本体の管理情報 run/server.json（PID・ポート・フォルダ・起動時刻・終了の合言葉）と、フォルダごとに本体を1つにする鍵 run/server.lock | 使われる: `app.py`、`tests/test_launcher.py`、`tools/launcher.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/runner.py` | ジョブを動かす。休憩・制限検知・連続失敗の打ち切り・異常からの復旧 | 使う: `core/alerts.py`、`core/browser.py`、`core/bulk.py`、`core/bysite.py`、`core/catalog.py`、`core/change_alerts.py`、`core/ewave.py`、`core/exporter.py` ほか<br>使われる: `app.py`、`cli.py`、`tests/test_batch_clock.py`、`tests/test_batch_stop.py`、`tests/test_custom_batch.py`、`tests/test_progress_display.py`、`tests/test_stop_pipeline.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/scheduler.py` | 自動トリガーと銘柄マスター月次更新の「いま動かすべきか」だけを決める。 | 使う: `core/settings.py`<br>使われる: `app.py`、`core/preferences.py`、`tests/test_scheduler.py`、`tests/test_stop_pipeline.py`、`tests/test_weekly_trigger.py`、`tools/simulate_trigger.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/scrapers.py` | Yahoo!ファイナンスの3モード。アクセス前スキップ | 使う: `core/extract.py`、`core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `app.py`、`cli.py`、`core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/screener.py` | 銘柄スクリーナー（自前DBに数値条件をかけて絞る・通信なし）。 | 使う: `core/store.py`、`core/techind.py`<br>使われる: `app.py`、`core/backtest.py`、`core/change_alerts.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/settings.py` | 理念の数値・モード定義・列定義・設定ファイルの読み書き | 使う: `core/jpxsources.py`<br>使われる: `app.py`、`cli.py`、`core/acquisition_presets.py`、`core/alerts.py`、`core/assoc.py`、`core/automl.py`、`core/browser.py`、`core/bulk.py` ほか69 | 設定を変えたら CONFIGURATION と SPEC 第12章 | 使用中 |
| `core/shortpos.py` | 空売り残高（JPX 公衆縦覧・0.5%以上の報告）を積み上げて、銘柄ごとの総量を出す。 | 使う: `core/settings.py`<br>使われる: `core/bulk.py`、`tests/conftest.py`、`tests/test_shortpos.py`、`tools/shortpos_backfill.py` | DB を変えたら DATABASE と MIGRATIONS。既存の行は消さない（理念3） | 使用中 |
| `core/srcledger.py` | 抽出先台帳の読み込み。 | 使われる: `app.py`、`tests/test_srcledger.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/stocklist.py` | 銘柄一覧ファイル（JPX形式・2列形式）の読み取り | 使う: `core/utils.py`<br>使われる: `app.py`、`cli.py`、`core/store.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/store.py` | SQLiteのすべての読み書き | 使う: `core/settings.py`、`core/stocklist.py`<br>使われる: `app.py`、`cli.py`、`core/backtest.py`、`core/bulk.py`、`core/bysite.py`、`core/change_alerts.py`、`core/ewave.py`、`core/explore.py` ほか26 | DB を変えたら DATABASE と MIGRATIONS。既存の行は消さない（理念3） | 使用中 |
| `core/stqbar.py` | JPX日報「株式相場表」(stq_YYYYMMDD.pdf)を判定機能の公式株価元にする（前場後場別の四本値→日足に畳む・日付が合う行だけに使う） | 使う: `core/pdfparse.py`<br>使われる: `app.py`、`tools/factcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/tdnet.py` | TDnet（適時開示情報閲覧サービス）自動取得モジュール。 | 使う: `core/bulk.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_log_fixes_20261212.py`、`tests/test_stop_pipeline.py`、`tests/test_tdnet.py` | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/techind.py` | テクニカル指標の計算（DBの株価から・通信なし）。 | 使われる: `core/backtest.py`、`core/screener.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/ticksize.py` | 呼値の単位（ティックサイズ）と、ストップ値段の丸め。 | 使う: `core/bulk.py`<br>使われる: `core/bulk.py`、`core/limitexpand.py`、`tests/test_ticksize.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/tne.py` | 受け渡しフォルダ T_N_E（3つのツール共通）への保存。原本を T_N_E/抽出ロイド君out/Raw/<日付>原本、表を <日付>加工 に写す（output/ は残す。同じドライブならハードリンク）。セット（フォルダ作成） | 使う: `core/settings.py`<br>使われる: `app.py`、`cli.py`、`core/manifest.py`、`tests/conftest.py`、`tests/test_tne.py` | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/tvscan.py` | TradingViewスクリーナー（tvscan）。scanner.tradingview.com/<市場>/scan にJSON POSTし全銘柄×任意指標を取得。TSE:コードを分解し列を日本語化。SSRF検証・1.5秒ゲート・429/403停止。キー不要 | 使う: `core/bulk.py`、`core/store.py`<br>使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/twolevel.py` | 2段見出しの配布Excelを、1行の列名にほどく。 | 使う: `core/utils.py`<br>使われる: `core/bulk.py`、`core/jpxpairrows.py`、`core/merge.py`、`core/runner.py`、`tests/test_jpx_pair_rows.py`、`tests/test_kabutan_layout.py`、`tests/test_log_fixes_20261212.py`、`tests/test_nakayoshi_contract.py` ほか2 | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/unified.py` | 統合マスター。全ソースを正準スキーマ(約74列・同義語統合)1枚に突き合わせ。固定信用度優先表で機械裁定しJPX由来は上書き保護・JPX印セル着色。Excel年別シート出力。DB読取のみ・既存DB不変 | 使う: `core/settings.py`、`core/store.py`<br>使われる: `core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/utils.py` | コード整形・数値変換・日付・営業日・待ち時間・シート名 | 使う: `core/settings.py`<br>使われる: `app.py`、`cli.py`、`core/acquisition_presets.py`、`core/browser.py`、`core/bulk.py`、`core/bysite.py`、`core/cache.py`、`core/catalog.py` ほか36 | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/version.py` | いま動いているコードがいつのものかを示す。 | 使われる: `app.py`、`cli.py`、`tests/test_version.py`、`tools/selfcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/watch.py` | JPXの更新見張り（サイト更新情報HTML／RSSを読み、更新された項目のモードだけ取り直す。同じ更新では二度実行しない・下限10分） | 使う: `core/settings.py`<br>使われる: `app.py`、`core/feedfinder.py`、`core/jpx_limit_news.py`、`tests/test_feeds_recommended.py`、`tests/test_jscc.py`、`tests/test_market_regressions.py`、`tests/test_watch_rules.py`、`tools/check_feeds_ui.py` ほか2 | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/ychart.py` | Yahooチャート直JSONの軽量日足取得（Playwright不要。prices Y印。2y以上・maxは約1年ずつ分割取得、maxの起点は2000-01-01以降。JST基準。返却周期が1d以外／約1か月間隔の連続は保存拒否。東証の休場日の行（Yahooの埋め草）は保存しない） | 使う: `core/bulk.py`、`core/jpcal.py`、`core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |

## tools/（25個）

| パス | 役割 | 関係 | 変更時の注意 | 状態 |
|---|---|---|---|---|
| `tools/__init__.py` | 空ファイル（tools をパッケージにする） | — |  | 使用中 |
| `tools/audit_docs.py` | コードと README・画面の突き合わせ。記載漏れと「画面に出ていない機能」を探す。 | 使う: `app.py`、`core/preferences.py`、`core/settings.py` |  | 使用中 |
| `tools/audit_sources.py` | 全抽出先を実際に取得して、中身まで確認する棚卸し。 | 使う: `core/bulk.py`、`core/jobs.py`、`core/merge.py`、`core/settings.py`、`core/twolevel.py`、`core/utils.py`<br>使われる: `tests/test_audit_sources.py` |  | 使用中 |
| `tools/build_manual.py` | README.md から HTML版取説（docs/manual.html）を生成する（外部ライブラリ不要） | — |  | 使用中 |
| `tools/catalog_merge.py` | クロール結果から、JPX配布目録（core/data/jpx_catalog.csv）に新しいファイルを足す。 | 使う: `core/catalog.py` |  | 使用中 |
| `tools/check_batch_clock_ui.py` | 一括抽出の全体時計を実ブラウザで確かめる。 | 使う: `app.py` |  | 使用中 |
| `tools/check_batch_stop_ui.py` | ストップ予想の一括を実ブラウザで確かめる。 | 使う: `app.py` |  | 使用中 |
| `tools/check_ewave_ui.py` | テクニカル分析ページの「詳しい判定」を実ブラウザで確かめる。 | 使う: `app.py`、`core/settings.py`、`core/store.py` |  | 使用中 |
| `tools/check_feeds_ui.py` | 設定ページの「おすすめのRSS」を実ブラウザで確かめる。 | 使う: `app.py`、`core/settings.py`、`core/watch.py` |  | 使用中 |
| `tools/check_fields_ui.py` | 「抽出する項目を選ぶ」と「途中から再開」を実ブラウザで確かめる。 | 使う: `app.py`、`core/chunk.py`、`core/settings.py` |  | 使用中 |
| `tools/check_gate_ui.py` | 設定でオンにしたモードが、一括抽出の画面にちゃんと出るかを実ブラウザで見る。 | 使う: `app.py`、`core/bulk.py`、`core/settings.py` |  | 使用中 |
| `tools/check_jpxquote_ui.py` | JPX株価情報の「日足の日付」パネルを実ブラウザで動かして確かめる。 | 使う: `app.py` |  | 使用中 |
| `tools/check_weekly_ui.py` | 週次トリガーの画面を実ブラウザで確かめる。 | 使う: `app.py`、`core/settings.py` |  | 使用中 |
| `tools/crawl_diff.py` | サイトのクロール結果と、今の取得先を突き合わせる。 | 使われる: `tests/test_crawl_additions.py` |  | 使用中 |
| `tools/db_quarantine.py` | pricesの不正な行（休場日の埋め草・壊れた行・取引日の欠損日）を「scan→判定列で承認→check→--applyでバックアップ後に隔離→restoreで戻す」で片付ける保守ツール（隔離した行は _prices_quarantine 表に全列JSONで残す） | 使う: `core/jpcal.py`、`core/settings.py` |  | 使用中 |
| `tools/ewave_vs_pine.py` | TradingViewのPine版と core/ewave.py の判定を突き合わせる。 | 使う: `core/ewave.py`<br>使われる: `tests/test_ewave_vs_pine.py` |  | 使用中 |
| `tools/factcheck.py` | 仕様書とコードの食い違いを機械的に探す（第18章） | 使う: `core/browser.py`、`core/extract.py`、`core/jpxsources.py`、`core/ledger.py`、`core/pdfparse.py`、`core/settings.py`、`core/store.py`、`core/stqbar.py` ほか |  | 使用中 |
| `tools/launcher.py` | 起動・終了・点検の本体（start / stop / health / check）。start_all.bat・stop_all.bat・health_check.bat・setup.bat から呼ばれる。標準ライブラリだけで動く（psutil があればプロセスも確かめる） | 使う: `core/consolelog.py`、`core/preferences.py`、`core/runfile.py` | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `tools/lei_import.py` | JPX-LEI の全件ファイル（XML）を表に変換する。2本渡すと差分も出す。 | 使う: `core/exporter.py`<br>使われる: `tests/test_lei.py` |  | 使用中 |
| `tools/selfcheck.py` | 配る前の最終確認。おかしいところだけ並べる。 | 使う: `app.py`、`core/bulk.py`、`core/preferences.py`、`core/settings.py`、`core/version.py` |  | 使用中 |
| `tools/shortpos_backfill.py` | 空売り残高（JPX 公衆縦覧）を過去にさかのぼって読み、積み上げに入れる。 | 使う: `core/bulk.py`、`core/shortpos.py` |  | 使用中 |
| `tools/simulate_jpx.py` | 東証(tseHpFront)の挙動を模したローカルサーバで JPX の取得を通しで試す。 | 使う: `core/bulk.py`、`core/jpxdetail.py` |  | 使用中 |
| `tools/simulate_trigger.py` | 自動トリガーと月次更新を、時刻を動かして試す。 | 使う: `core/scheduler.py` |  | 使用中 |
| `tools/simulate_watch.py` | RSS見張りを、作ったフィードを食わせて試す。 | 使う: `core/watch.py` |  | 使用中 |
| `tools/site_crawl.py` | サイトを巡回して、ページ・配布ファイル・API の一覧をCSVに出す（手元のPCで動かす道具）。 | 使う: `core/settings.py` |  | 使用中 |

## templates/（35個）

| パス | 役割 | 関係 | 変更時の注意 | 状態 |
|---|---|---|---|---|
| `templates/_data_subnav.html` | 「データの状態」の中のタブ（部品） | 使われる: `templates/errors.html`、`templates/fetch_results.html`、`templates/health.html`、`templates/operations.html`、`templates/source_ledger.html`、`templates/watch_log.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/_feeds_bottom.html` | ページ下のRSSの帯（部品） | 使われる: `templates/analysis_base.html`、`templates/index.html`、`templates/manual.html`、`templates/operations.html`、`templates/suite.html`、`templates/tools/assoc.html`、`templates/tools/catalog.html`、`templates/tools/combine.html` ほか9 | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/_header.html` | 全ページ共通のヘッダー（部品） | 使われる: `templates/analysis_base.html`、`templates/index.html`、`templates/manual.html`、`templates/operations.html`、`templates/suite.html`、`templates/tools/assoc.html`、`templates/tools/catalog.html`、`templates/tools/combine.html` ほか9 | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/_manual_body.html` | 取扱説明書の本文（README.md から tools/build_manual.py が作る） | 使われる: `templates/manual.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 生成物 |
| `templates/_next_steps.html` | 「次にやること」の案内（部品） | 使われる: `templates/suite.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/analysis_base.html` | 分析ページの共通の枠 | 使われる: `templates/backtest.html`、`templates/errors.html`、`templates/fetch_results.html`、`templates/health.html`、`templates/scrape_test.html`、`templates/screener.html`、`templates/source_ledger.html`、`templates/technical.html` ほか2 | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/appearance.html` | 外観設定のページ | 使われる: `templates/_header.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/backtest.html` | バックテスト（/backtest） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/errors.html` | 旧エラーページ（後方互換） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/fetch_results.html` | 取れなかった項目（/fetch-results） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/fibonacci.html` | フィボナッチ（/fibonacci） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/health.html` | データの健康診断（/health） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/index.html` | 画面（HTML・CSS・JavaScriptを1ファイルに全部入れている） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/manual.html` | 取扱説明書（/manual） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/operations.html` | 運用（/operations。取得状況・取得プリセット・履歴） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/scrape_test.html` | スクレイプの下調べ（/scrape-test） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/screener.html` | スクリーナー（/screener） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/settings.html` | 設定（/settings） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/source_ledger.html` | 抽出先台帳（/source-ledger） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/suite.html` | 11機能統合ポータル（各機能をタブで切替。中央枠の幅は右端の取っ手をドラッグで可変＝localStorage保存。クライアントサイドで各APIを呼ぶ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/technical.html` | 旧テクニカル分析（後方互換） | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/assoc.html` | 3色アソシエーション（ポータルのタブ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/catalog.html` | 日付指定ダウンロード（ポータルのタブ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/combine.html` | シート結合（ポータルのタブ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/convert.html` | PDF解析投入（ポータルのタブ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/explore.html` | データ目録（ポータルのタブ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/ledger.html` | 予想台帳（ポータルのタブ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/market.html` | 市場データ225（ポータルのタブ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/ml.html` | ホワイトボックスAutoML（ポータルのタブ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/sources.html` | データソース一覧（ポータルのタブ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/stock.html` | 銘柄別ステータス（ポータルのタブ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/viz.html` | 自動グラフ（ポータルのタブ） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/watch_log.html` | RSS見張りの記録（/watch-log） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/watchlist.html` | ウォッチリスト（/watchlist） | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/workspace_page.html` | 作業ページの共通の枠 | 使われる: `templates/fibonacci.html`、`templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |

## static/（32個）

| パス | 役割 | 関係 | 変更時の注意 | 状態 |
|---|---|---|---|---|
| `static/anim.css` | アニメ各ページ用にローカルビルドしたTailwind（CDN非依存＝オフラインでも確実に表示。/static/anim.css で配信） | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/appearance.css` | 外観設定（色・文字・幅）を全ページに当てるCSS | 使われる: `templates/appearance.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/backtest.js` | バックテスト画面の動き | 使われる: `templates/backtest.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/backups.js` | DBの控え（バックアップ・戻す）画面の動き | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/change-alerts.js` | 変化アラートの設定画面の動き | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/feeds-editor.js` | RSSの登録・試す画面の動き | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/fibonacci.js` | フィボナッチ画面の動き | 使われる: `templates/fibonacci.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/fields-editor.js` | 抽出する項目の選択画面の動き | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/gen-art.js` | 見出しの背景の模様（自動生成） | 使われる: `templates/_header.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/health.js` | データの健康診断画面の動き | 使われる: `templates/health.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/job-view.js` | 実行中ジョブの進み具合・ログの表示（各ページ共通） | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/compact.svg` | 外観設定の配置の見本図（詰める） | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/dashboard.svg` | 外観設定の配置の見本図（ダッシュボード） | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/focus.svg` | 外観設定の配置の見本図（集中） | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/left.svg` | 外観設定の配置の見本図（左） | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/right.svg` | 外観設定の配置の見本図（右） | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/top.svg` | 外観設定の配置の見本図（上） | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/manual-page.css` | 取扱説明書ページの見た目 | 使われる: `templates/manual.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/manual-page.js` | 取扱説明書ページの目次・文字の大きさ | 使われる: `templates/manual.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/news-ticker.css` | ニュースの流れる帯の見た目 | 使われる: `templates/_header.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/news-ticker.js` | ニュースの流れる帯（RSSを読んで流す） | 使われる: `templates/_header.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/operations-tools.js` | 運用ページの道具（取得プリセット・履歴・台帳） | 使われる: `templates/operations.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/operations.css` | 運用ページの見た目 | 使われる: `templates/operations.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/operations.js` | 運用ページの動き（取得状況・取り直し） | 使われる: `templates/operations.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/portal-tool.css` | 統合ポータルの各ツールの見た目 | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/preferences.js` | 設定画面の動き（入力・検証・保存） | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/screener.js` | スクリーナー画面の動き | 使われる: `templates/screener.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/settings-legacy.js` | 旧設定画面の動き（後方互換） | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/site-header.css` | 全ページ共通のヘッダーの見た目 | 使われる: `templates/_header.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/watch-log.js` | RSS見張りの記録画面の動き | 使われる: `templates/watch_log.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/watchlist.js` | ウォッチリスト画面の動き | 使われる: `templates/watchlist.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/workspace-page.css` | 作業ページの見た目 | 使われる: `templates/workspace_page.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |

## setup/（7個）

| パス | 役割 | 関係 | 変更時の注意 | 状態 |
|---|---|---|---|---|
| `setup/git_bootstrap.ps1` | Gitの初回準備（Git導入.bat から） | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/git_save.ps1` | 変更をコミットしてGitHubへ送る（Git保存.bat から） | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/git_setup.ps1` | Gitの導入とリポジトリの用意（Git導入.bat から） | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/git_update.ps1` | GitHubの最新版を取り込む（Git更新.bat から） | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/launch.ps1` | 起動.bat の実体（PowerShell）。使えるPython(3.10〜3.14)を探し、無ければwinget導入を試み、.venvが壊れていれば作り直し、requirements-core.txt を入れて app.py を起動。-SetupOnly（setup.bat・start_all.bat から）は起動せず、足りないライブラリだけ入れて tools/launcher.py check で確かめる（記録 logs/setup_日時.log） | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/msg_no_python.txt` | Python が見つからないときに stop_all.bat・health_check.bat が出す案内（BATに日本語を書かないため別ファイル） | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/zip_update.ps1` | GitHubのZIPで最新版に更新する（Gitを使わない人向け。output・DB・settings.json は上書きしない） | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |

## docs/（33個）

| パス | 役割 | 関係 | 変更時の注意 | 状態 |
|---|---|---|---|---|
| `docs/API_REFERENCE.md` | API仕様書（第10章の写しと、ほかのツールとの約束） | — |  | 使用中 |
| `docs/ARCHITECTURE.md` | 全体構成（起動・終了・取得の流れ） | — |  | 使用中 |
| `docs/BACKUP_RESTORE.md` | DB・原本・設定の控えと戻し方 | — |  | 使用中 |
| `docs/CHANGELOG.md` | 変更履歴（Git の履歴から） | — |  | 使用中 |
| `docs/CHANGE_IMPACT.md` | 変更ごとの影響の記録 | — |  | 使用中 |
| `docs/CONFIGURATION.md` | 設定の一覧（core/settings.py・core/preferences.py から） | — |  | 使用中 |
| `docs/DATABASE.md` | DBの表と列（空のDBから数えたもの） | — |  | 使用中 |
| `docs/DECISIONS.md` | 設計判断の記録 | — |  | 使用中 |
| `docs/DEPENDENCIES.md` | 依存ライブラリと外のサービス | — |  | 使用中 |
| `docs/DEVELOPMENT.md` | 開発者向けの手順 | — |  | 使用中 |
| `docs/FAQ.md` | よくある質問 | — |  | 使用中 |
| `docs/FEATURES.md` | 実装済み機能とモードの一覧 | — |  | 使用中 |
| `docs/FILE_REFERENCE.md` | 全ファイルの役割と関係 | — |  | 使用中 |
| `docs/KNOWN_ISSUES.md` | 見つけたが直していない問題 | — |  | 使用中 |
| `docs/MIGRATIONS.md` | DBの列の足し方と今までの追加 | — |  | 使用中 |
| `docs/PROJECT_RULES.md` | 変更管理のルール（変えたら直す資料の表） | — |  | 使用中 |
| `docs/PROJECT_STATUS.md` | 現在の状況 | — |  | 使用中 |
| `docs/README.md` | 管理資料の入口 | — |  | 使用中 |
| `docs/RELEASE_CHECKLIST.md` | main に入れる前の確認 | — |  | 使用中 |
| `docs/RELEASE_NOTES.md` | リリース情報 | — |  | 使用中 |
| `docs/ROADMAP.md` | 今後の計画（確認できた構想と課題） | — |  | 使用中 |
| `docs/SCREEN_REFERENCE.md` | 画面の一覧とボタン | — |  | 使用中 |
| `docs/SECURITY.md` | 安全管理（秘密の値・合言葉・取得先への配慮） | — |  | 使用中 |
| `docs/SPECIFICATION.md` | 仕様の要約と索引（正はこの仕様書） | — |  | 使用中 |
| `docs/TECHNICAL_REFERENCE.md` | 技術資料（決まり・仕組み・環境変数） | — |  | 使用中 |
| `docs/TEST_REPORT.md` | テスト結果（PASS／FAIL／NOT TESTED／BLOCKED） | — |  | 使用中 |
| `docs/TODO.md` | 未完了事項 | — |  | 使用中 |
| `docs/TROUBLESHOOTING.md` | トラブル対応 | — |  | 使用中 |
| `docs/USER_MANUAL.md` | 利用者向けの要点（くわしくは README） | — |  | 使用中 |
| `docs/VERSION` | 版（core/version.py と同じ） | — |  | 使用中 |
| `docs/manual.html` | HTML版の取扱説明書。README.md から tools/build_manual.py で生成（手では編集しない） | — | 手で直さない（README.md から作る） | 生成物 |
| `docs/抽出先台帳_2026-12-11.csv` | 抽出先台帳（どこから何を取っているか）のCSV版 | — |  | 使用中 |
| `docs/抽出先台帳_2026-12-11.md` | 抽出先台帳の読み物版 | — |  | 使用中 |

## tests/（69個）

| パス | 役割 | 関係 | 変更時の注意 | 状態 |
|---|---|---|---|---|
| `tests/conftest.py` | テスト全体の下敷き。 | 使う: `core/cache.py`、`core/chunk.py`、`core/fields.py`、`core/lendstore.py`、`core/settings.py`、`core/shortpos.py`、`core/tne.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_audit_fixes.py` | 監査で挙がった事故を、実際の処理に通して起きないようにする。 | 使う: `core/bulk.py`、`core/cache.py`、`core/merge.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_audit_sources.py` | 全抽出先の棚卸しツール。 | 使う: `core/bulk.py`、`core/settings.py`、`tools/audit_sources.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_batch_clock.py` | 一括抽出の合計経過時間（サイトが切り替わってもリセットしない）。 | 使う: `core/jobs.py`、`core/runner.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_batch_stop.py` | ストップ高・ストップ安予想専用の一括（batch_stop / batch_stop_pre）。 | 使う: `core/bulk.py`、`core/runner.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_cache.py` | 原本キャッシュ（core/cache.py）。理念4を1.5秒ルールを触らずに効かせる部分。 | 使う: `core/cache.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_catalog_merge.py` | クロール結果からJPX配布目録に足す道具（tools/catalog_merge.py）。 | 使う: `core/catalog.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_chunk.py` | 大量抽出の分割保存と「続きから」（core/chunk.py）。 | 使う: `core/chunk.py`、`core/exporter.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_crawl_additions.py` | サイトのクロール結果（2026-12-11）で見つけた配布を取り込む。 | 使う: `core/bulk.py`、`core/kabutaiw.py`、`core/manifest.py`、`tools/crawl_diff.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_custom_batch.py` | カスタム一括と、一括の見直し（2026-12-12）。 | 使う: `app.py`、`core/acquisition_presets.py`、`core/jobs.py`、`core/runner.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_ewave.py` | エリオット波動＋マーケットストラクチャの判定（core/ewave.py）。 | 使う: `core/elliott.py`、`core/ewave.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_ewave_vs_pine.py` | Pine版との突き合わせ道具。 | 使う: `tools/ewave_vs_pine.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_exporter_limits.py` | Excelの行上限を超えたときに行を落とさないこと。 | 使う: `core/exporter.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_exstats_pdf.py` | 表が無いページは、中身をPDFで配っている。 | 使う: `core/bulk.py`、`core/manifest.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_feedfinder.py` | RSSの自動探索（core/feedfinder.py）。通信はすべて差し替える。 | 使う: `core/bulk.py`、`core/feedfinder.py`、`core/preferences.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_feeds_recommended.py` | おすすめRSSと、JPX公式6本すべてを見ているかの確認。 | 使う: `app.py`、`core/preferences.py`、`core/watch.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_fetchresults.py` | 取れなかった項目の画面（core/fetchresults.py・/fetch-results）。 | 使う: `app.py`、`core/fetchresults.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_fields.py` | 抽出する項目の選択（core/fields.py）。 | 使う: `core/fields.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_fields_api.py` | 抽出する項目と途中から再開のAPI（/api/fields・/api/resume）。 | 使う: `app.py`、`core/chunk.py`、`core/preferences.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_formats.py` | 原本の形式（PDF・xlsx・xls・CSV・JSON・HTML）での絞り込み。 | 使う: `app.py`、`core/bulk.py`、`core/formats.py`、`core/limitexpand.py`、`core/preferences.py`、`core/pricerange.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_git_scripts.py` | ダブルクリック用のGitスクリプトが壊れていないか。 | — | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jax_api.py` | JAXのサイトの裏で使われているAPI（銘柄一覧 デイ・ナイト／相場表一覧）。 | 使う: `core/bulk.py`、`core/cache.py`、`core/jaxquote.py`、`core/jobs.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jax_recent_file.py` | JAXの日付入り配布ファイルのさかのぼり（bulk._jax_recent_file）。 | 使う: `core/bulk.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jaxquote.py` | JAXの株式相場表（銘柄別の四本値）。 | 使う: `core/bulk.py`、`core/formats.py`、`core/jaxquote.py`、`core/settings.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jlist_search.py` | JPX上場銘柄一覧（jlist）の検索。 | 使う: `core/bulk.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpx_pair_rows.py` | JPX「新規上場銘柄一覧」の1社2行を1社1行にそろえた版（IPO_1社1行）。元のシートと jpx_新規上場銘柄一覧 の列が変わらないことも固定する。 | 使う: `core/bulk.py`、`core/jpxpairrows.py`、`core/jpxsources.py`、`core/twolevel.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpxdetail.py` | JPX 上場会社詳細モジュールのユニットテスト。 | 使う: `core/bulk.py`、`core/jpxdetail.py`、`core/settings.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpxquote.py` | JPX株価情報（quote.jpx.co.jp の公式JSON）の取得・解析を固定する。 | 使う: `core/bulk.py`、`core/jpxquote.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpxregs.py` | lexis-asone JPX 諸規則モジュールのユニットテスト。 | 使う: `core/bulk.py`、`core/jpxregs.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpxrules.py` | JPX 規則改正モジュールのユニットテスト。 | 使う: `core/bulk.py`、`core/jpxrules.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jscc.py` | JSCC モジュールのユニットテスト。 | 使う: `core/bulk.py`、`core/jscc.py`、`core/settings.py`、`core/watch.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_kabutaiw.py` | 株券等貸借取引状況（週間）の取得（core/kabutaiw.py）。通信は差し替える。 | 使う: `core/bulk.py`、`core/cache.py`、`core/formats.py`、`core/jpxsources.py`、`core/kabutaiw.py`、`core/preferences.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_kabutan_layout.py` | 株探の表で列がずれないこと（2026-12-12 利用者のPCでの実行結果から）。 | 使う: `core/bulk.py`、`core/twolevel.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_kabutan_warn.py` | 株探の株価注意報（/warning/?mode=X・kabutan_warn モード）。 | 使う: `core/bulk.py`、`core/jobs.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_launcher.py` | 起動・終了・点検の部品（ライブラリの判定・ログの回し方・管理情報・/api/shutdown・BATの形）。 | 使う: `app.py`、`core/consolelog.py`、`core/health.py`、`core/jobs.py`、`core/runfile.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_launcher_e2e.py` | 本体を一時フォルダで本当に起動して、起動・二重起動・点検・終了・取得中の終了・ポート使用中・起動失敗・子プロセスの片付け・同時2回・別フォルダを確かめる。 | — | テストを変えたら TEST_REPORT | テスト |
| `tests/test_lei.py` | JPX-LEI 全件ファイルの読み取りと差分（tools/lei_import.py）。 | 使う: `tools/lei_import.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_limitexpand.py` | 制限値幅の拡大（2営業日連続の判定）。 | 使う: `core/limitexpand.py`、`core/pricerange.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_log_fixes_20261212.py` | 2026-12-12 の実行ログで見つかった個別の失敗。 | 使う: `core/bulk.py`、`core/jpxreference.py`、`core/jpxrules.py`、`core/jpxsources.py`、`core/tdnet.py`、`core/twolevel.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_manifest_results.py` | 取れなかったものを記録に残す。 | 使う: `core/bulk.py`、`core/jaxquote.py`、`core/manifest.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_market_regressions.py` | 市場データの取り込みとJPXの日付のテスト（通信しない） | 使う: `core/dow.py`、`core/fibo.py`、`core/jpx_limit_news.py`、`core/market225.py`、`core/store.py`、`core/utils.py`、`core/watch.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_merge_review_20261212.py` | まとめ（横結合・時系列・信用残・PTS）の見直し（2026-12-12）。 | 使う: `core/bulk.py`、`core/lendstore.py`、`core/merge.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_nakayoshi_contract.py` | 仲良し君（ストップ高安予想ツール）との約束を固定する。 | 使う: `core/bulk.py`、`core/exporter.py`、`core/jaxquote.py`、`core/jpxsources.py`、`core/limitexpand.py`、`core/manifest.py`、`core/settings.py`、`core/twolevel.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_normalize.py` | 表記ゆれの吸収（core/normalize.py）と、それを使った直しの固定。 | 使う: `core/exporter.py`、`core/normalize.py`、`core/settings.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_odx_report.py` | ODX日報を全シート読む。 | 使う: `core/bulk.py`、`core/settings.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_operations.py` | 運用ページの流れのテスト（一時DB） | 使う: `app.py`、`core/market225.py`、`core/operations.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_operations_browser.py` | 運用ページをブラウザで動かすテスト | 使う: `app.py`、`core/market225.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_operations_tools.py` | 取得プリセット・履歴・台帳・Excel出力のテスト | 使う: `app.py`、`core/acquisition_presets.py`、`core/market225.py`、`core/operations_history.py`、`core/settings.py`、`core/store.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_pdf_progress.py` | PDF解析中の進捗表示。 | 使う: `core/bulk.py`、`core/jaxquote.py`、`core/pdfparse.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_preferences.py` | 設定画面（単独・ポータル・旧データ・フィボナッチ）のテスト | 使う: `app.py`、`core/jobs.py`、`core/jpxreference.py`、`core/preferences.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_progress_display.py` | PowerShell と画面の「進み具合」がずれないこと（2026-12-12 の実行ログ）。 | 使う: `core/bulk.py`、`core/jobs.py`、`core/runner.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_reuse_resume.py` | 原本の再利用・分割保存・続きからを、実際の抽出ループの中で確かめる。 | 使う: `core/bulk.py`、`core/cache.py`、`core/chunk.py`、`core/exporter.py`、`core/jpxquote.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_scheduler.py` | 自動トリガーと銘柄マスター月次更新の判断（core/scheduler.py）。 | 使う: `core/scheduler.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_short_positions.py` | 空売り残高（JPX 公衆縦覧・日次 YYYYMMDD_Short_Positions.xls）の読み方。 | 使う: `core/bulk.py`、`core/jpxsources.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_short_selling_pdf.py` | JPX 空売り集計（日次）のPDF（実物 2026/12/11 分）。 | 使う: `core/jpxsources.py`、`core/pdfparse.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_shortpos.py` | 空売り残高の積み上げ（core/shortpos.py）と、さかのぼり取得（tools/shortpos_backfill.py）。 | 使う: `core/shortpos.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_site_crawl.py` | サイト巡回の道具（tools/site_crawl.py）。通信の代わりに作り物のサイトを渡して確かめる。 | — | テストを変えたら TEST_REPORT | テスト |
| `tests/test_srcledger.py` | 抽出先台帳の画面（/source-ledger）。 | 使う: `app.py`、`core/srcledger.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_ssrf_guard.py` | 任意URL取得のSSRF対策（_is_public_ip）を固定する。 | 使う: `core/bulk.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_stop_pipeline.py` | ストップ高安予想へのつなぎ（取得記録・時刻ごとのモード・Japannext の待ち・TDnet の期間）。 | 使う: `core/bulk.py`、`core/exporter.py`、`core/jobs.py`、`core/manifest.py`、`core/preferences.py`、`core/runner.py`、`core/scheduler.py`、`core/settings.py` ほか | テストを変えたら TEST_REPORT | テスト |
| `tests/test_taisyaku_crawl.py` | 日証金（taisyaku.jp）のクロール結果で分かったこと。 | 使う: `core/bulk.py`、`core/manifest.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_tdnet.py` | TDnet モジュールのユニットテスト。 | 使う: `core/bulk.py`、`core/settings.py`、`core/tdnet.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_ticksize.py` | 呼値の単位と、ストップ値段の丸め。 | 使う: `core/limitexpand.py`、`core/pricerange.py`、`core/ticksize.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_tne.py` | 受け渡しフォルダ T_N_E（場所・セット・原本と加工への写し）。 | 使う: `core/manifest.py`、`core/tne.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_twolevel.py` | 2段見出しをほどく。 | 使う: `core/bulk.py`、`core/twolevel.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_version.py` | 版の表示（core/version.py）。 | 使う: `app.py`、`core/version.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_watch_rules.py` | RSS見張り（core/watch.py）の回帰防止。 | 使う: `core/watch.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_weekly_trigger.py` | 週次トリガー（曜日を決めて週1回）の判定。 | 使う: `core/preferences.py`、`core/scheduler.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_xls_and_lending.py` | 旧Excel（.xls）の読み込みと、日証協の貸借アーカイブの積み方。 | 使う: `core/bulk.py`、`core/cache.py`、`core/kabutaiw.py`、`core/lendstore.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |

## tests/fixtures/（14個）

| パス | 役割 | 関係 | 変更時の注意 | 状態 |
|---|---|---|---|---|
| `tests/fixtures/jpx_arbitrage_261209.xls` | テスト用の実物：JPX裁定取引（日次）の .xls | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_detail_1301.html` | テスト用の実物：JPX銘柄詳細ページ（1301） | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_jlist_no_criteria_error.html` | テスト用の実物：上場銘柄検索の「条件なし」エラー | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_new_listing_20261213.html` | テスト用の実物：JPX新規上場銘柄一覧の表（2026-12-13 保存。先頭6社） | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_quote_1301.json` | テスト用の実物：JPX株価情報のJSON（1301） | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_result_list.html` | テスト用の実物：上場銘柄検索の結果一覧 | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_search_form.html` | テスト用の実物：上場銘柄検索のフォーム | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_short_selling_261211-g.pdf` | テスト用の実物：空売り集計（業種別）PDF | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_short_selling_261211-m.pdf` | テスト用の実物：空売り集計（日次）PDF | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_simple_search_form.html` | テスト用の実物：上場銘柄の簡易検索フォーム | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jscc_fmi_pdf2.html` | テスト用の実物：JSCC定量開示のページ | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jsda_kabutaiw_index.html` | テスト用の実物：日証協 株券等貸借（週間）の一覧ページ | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/tdnet_list_001_20261208.html` | テスト用の実物：TDnetの一覧ページ | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/tdnet_main_00.html` | テスト用の実物：TDnetの入口ページ | — | テストを変えたら TEST_REPORT | テスト用の実物 |

## そのほか（data/・output/・logs/ の置き場など）（6個）

| パス | 役割 | 関係 | 変更時の注意 | 状態 |
|---|---|---|---|---|
| `data/.gitkeep` | 空フォルダを残すための空ファイル | — |  | 空フォルダを残すための空ファイル |
| `data/raw/jscc/2026Q3_j.xlsx` | JSCC統計の見本（テストで使う実物） | — |  | テスト用の実物 |
| `data/raw/jscc/irs_toukei_getuji_202611.xlsx` | JSCC統計の見本（テストで使う実物） | — |  | テスト用の実物 |
| `data/stocks_seed.xlsx` | JPXの上場銘柄一覧。初めて起動したとき自動で取り込む | — |  | 使用中 |
| `logs/.gitkeep` | start_all.bat などの記録の置き場（中身は Git に載らない。4-2） | — |  | 空フォルダを残すための空ファイル |
| `output/.gitkeep` | 空フォルダを残すための空ファイル | — |  | 空フォルダを残すための空ファイル |

## 分類ごとの注意

| 分類 | 注意 |
|---|---|
| `core/` の取得モジュール | 取得先の形が変わると壊れやすい（SPEC 第9章）。ホスト別1.5秒の下限・403/429で止まる決まりは外さない（理念1） |
| 出力の名前 | 仲良し君が読むファイル名・シート名・列名は変えない。整えた版は別名で足す（SPEC 第0章・README「ストップ高安予想」） |
| 取得記録 | `output/manifest/` は毎回出す。失敗した項目も「失敗」として残す |
| DB | 行を消す・上書きする変更はしない（理念3）。控えは `data/backups/` |
| BAT | 日本語を書かない（cmd が化かす）。CRLF。日本語の案内は PowerShell か Python 側で出す |
| 生成物 | `docs/manual.html`・`templates/_manual_body.html` は `tools/build_manual.py` が README.md から作る |

## 使っているうちにできるもの（Git には入らない）

| 場所 | 中身 | 消してよいか |
|---|---|---|
| `settings.json` | 設定（APIキーなどの秘密も入る。中身は資料に載せない） | 消すと初期設定に戻る |
| `data/quantsniper.db` | 本体DB（SPEC 第8章・DATABASE.md） | **消さない** |
| `data/jsda_lending.sqlite` | 日証協の貸借アーカイブ | 消さない（取り直しに時間がかかる） |
| `data/short_positions.sqlite` | 空売り残高の積み上げ | 消さない |
| `data/backups/` | DBの控え（新しい10世代） | 古いものは自動で消える |
| `data/by_source/` | 取得先別のDB（`cli.py bysite`） | 作り直せる |
| `data/field_catalog.json` | 応答に出てきた項目の覚え | 消してよい |
| `output/` | 表（Excel など）・`raw/<日付>/` の原本・`manifest/` の取得記録・`resume/` の続きから | 原本と取得記録は消さない |
| `logs/` | 起動・終了・点検の記録（launcher.log・server_日付.log・setup_日時.log） | 古いものは自動で消える |
| `run/` | 動いている本体の管理情報（server.json・server.lock） | 本体が止まっていれば消してよい |
| `.venv/` | Python の仮想環境 | 消すと setup.bat で作り直す |
| デスクトップの `T_N_E/抽出ロイド君out/` | 受け渡し用の写し（原本・加工） | output/ に元があるので消してもよい |

