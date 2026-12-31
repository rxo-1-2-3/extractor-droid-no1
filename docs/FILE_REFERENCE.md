# 全ファイルの役割（FILE_REFERENCE）

> 基準: main `f9b8a62`（2026-12-13 時点）。この資料は、コードと SPEC_PROMPT.md から機械的に作った一覧です。
> 2026-12-20：main `b029dda` までの変更（PR #152〜#159）と、この同期で足したテストに合わせて数を直した。


配布される（Git で管理している）ファイルは **403個**。使っているうちにできるもの（DB・設定・取得した原本・記録）は最後の章。


- 役割は SPEC_PROMPT.md 4-1 の説明を写したもの。主な処理は、そのファイルのトップレベルの関数・クラス名（`_` で始まる内部用は除く）。関係は import・テンプレート・`url_for` から数えたもの（動的な import は数えていない）。

- 「変更時の注意」が空のものは、下の「分類ごとの注意」を見る。


## 直下（21個）
| パス | 役割 | 主な処理（関数・クラス） | 関係（依存） | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `.gitignore` | Git に入れないものの一覧（settings.json・data の DB・output・logs・run など） | — | — |  | 使用中 |
| `BUILD_PROMPT.md` | ゼロから作り直すための構築プロンプト | — | — |  | 使用中 |
| `Git保存.bat` | 手元の変更をGitHubに保存（setup/git_save.ps1 を呼ぶ） | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `Git導入.bat` | Gitを入れて、このフォルダをGitHubとつなぐ（setup/git_setup.ps1 を呼ぶ） | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `Git更新.bat` | GitHubの最新版に更新（setup/git_update.ps1 を呼ぶ） | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `README.md` | 使い方の要約 | — | — | 直したら `python tools/build_manual.py` で取説（docs/manual.html ほか）を作り直す | 使用中 |
| `REMOTE_DESIGN.md` | 遠隔運用化（仲間内・ログイン・Google保存）の設計書 | — | — |  | 使用中 |
| `SPEC_PROMPT.md` | この仕様書（保守・改修用） | — | — | 直したら `python tools/factcheck.py` | 使用中 |
| `Script` | ブラウザのコンソールに貼るページ調査スクリプト（PageDataExtractor PRO。19種の情報を集める） | — | — |  | 使用中 |
| `app.py` | Flask本体。画面とAPIの入口。業務処理は書かない | `render_suite`、`index`、`home`、`manual_page`、`extract_page`、`fibonacci_page`、`settings_page`、`operations_page` ほか134 | 使う: `core/acquisition_presets.py`、`core/alerts.py`、`core/assoc.py`、`core/automl.py`、`core/autoviz.py`、`core/backtest.py`、`core/bulk.py`、`core/candidates.py` ほか<br>使われる: `tests/test_custom_batch.py`、`tests/test_feeds_recommended.py`、`tests/test_fetchresults.py`、`tests/test_fields_api.py`、`tests/test_formats.py`、`tests/test_launcher.py`、`tests/test_operations.py`、`tests/test_operations_browser.py` ほか14 | 画面とAPIの入口。API を変えたら API_REFERENCE と SPEC 第10章 | 使用中 |
| `apps_script_gsink.gs` | Google側の受け皿（Apps Script Web App/doPost）。Driveに抽出_<グループ>を自動作成し同名タブへ書込 | — | — |  | 使用中 |
| `cli.py` | コマンドで操作する入口。自動実行もここ | `cmd_stocks`、`cmd_run`、`cmd_export`、`cmd_import`、`cmd_refill`、`cmd_backup`、`cmd_bysite`、`cmd_market` ほか3 | 使う: `core/bysite.py`、`core/exporter.py`、`core/importer.py`、`core/jobs.py`、`core/market225.py`、`core/runner.py`、`core/scrapers.py`、`core/settings.py` ほか | コマンドを変えたら SPEC 第11章（factcheck が照合） | 使用中 |
| `health_check.bat` | ダブルクリックで点検（tools/launcher.py health）。Python・ライブラリ・Chromium・フォルダ・設定・DB・本体・ポート・競合・空き容量。何も変えない・取得先には出ない | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `launch.ps1` | setup/launch.ps1 の複製（ルート）。起動.bat は setup/ 版を呼ぶため未使用の重複＝整理推奨 | — | — |  | 使われていない古い写し（本体は setup/launch.ps1） |
| `requirements-core.txt` | 起動に最低限のライブラリ（起動.bat が使う。新しすぎる版での事故を避けるため上限付き） | — | — |  | 使用中 |
| `requirements.txt` | 必要なライブラリ一覧（任意のPDF-OCR等も含む全部） | — | — |  | 使用中 |
| `settings.sample.json` | settings.json の見本（このファイル自体は読み込まれない。コピーして settings.json にする） | — | — |  | 使用中 |
| `setup.bat` | ダブルクリックで準備（setup/launch.ps1 -SetupOnly）。Python探し→.venv→足りないライブラリだけ導入→Chromium→tools/launcher.py check | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `start_all.bat` | ダブルクリックで起動（tools/launcher.py start）。二重起動しない・応答を確かめてからブラウザを開く・準備が足りなければ先に setup | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `stop_all.bat` | ダブルクリックで終了（tools/launcher.py stop）。このフォルダの本体だけを、取得中なら保存を待ってから止める | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `起動.bat` | ダブルクリックで起動（Python探し→.venv用意→ライブラリ導入→ブラウザ起動まで一括。setup/launch.ps1 を呼ぶだけ） | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |

## .github/（1個）
| パス | 役割 | 主な処理（関数・クラス） | 関係（依存） | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `.github/pull_request_template.md` | PR の本文の雛形。GitHub の画面で PR を作ると本文に入る（docs/PROJECT_RULES.md 7章の報告の形：変更前・変更後・変更理由・変更ファイル・影響範囲・テスト結果・未確認のこと・版の判定・資料） | — | 使われる: `tests/test_change_rules.py` | 欄を変えたら PROJECT_RULES 6章・7章と `tests/test_change_rules.py` も直す | 使用中 |

## core/（108個）
| パス | 役割 | 主な処理（関数・クラス） | 関係（依存） | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `core/__init__.py` | パッケージの入口。openpyxl の印刷範囲などの不要な警告を出さない設定だけ | — | — | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/acquisition_presets.py` | 取得設定の保存用検証。資格情報は保存対象の項目に含めない。 | `choices`、`validate`、`public` | 使う: `core/bulk.py`、`core/settings.py`、`core/utils.py`<br>使われる: `app.py`、`tests/test_custom_batch.py`、`tests/test_operations_tools.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/alerts.py` | イベント駆動アラート（規制・売買停止等をSlack等へ通知） | `evaluate`、`format_message`、`post_webhook`、`maybe_notify` | 使う: `core/settings.py`<br>使われる: `app.py`、`core/change_alerts.py`、`core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/alphav.py` | Alpha Vantage API（alphav）。統一クエリAPIをfunction名で叩き9系統レスポンスを自動DataFrame化。Note/Information/Error検知で停止。要APIキー | `fetch_alphav` | 使う: `core/bulk.py`<br>使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/assoc.py` | 3色アソシエーション・エンジン（選択/関連/非関連） | `build_frame`、`dims`、`evaluate` | 使う: `core/settings.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/autoget.py` | 「更新されたら自動で抽出」。一覧の取得先を軽く見て、変わっていたらその取得先だけを頼む。動き続ける値は決まった時刻に取る | `load_state`、`include_for`、`due_time`、`due_watches`、`tick`、`status` | 使う: `core/bulk.py`、`core/listbatch.py`、`core/settings.py`、`core/tdnet.py`、`core/utils.py`<br>使われる: `app.py`、`tests/test_autoget.py`、`tools/check_listbatch_ui.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/errorhelp.py` | 取れなかったファイルの中身（ファイル名・サイト・URL・列と例）と、代わりのファイル・列と値の合う割合を答える。通信しない | `concept`、`pair_columns`、`capture`、`compare_values`、`alternatives`、`load` | 使う: `core/fetchresults.py`、`core/fields.py`、`core/freshness.py`、`core/jpxdetail.py`、`core/jpxquote.py`、`core/manifest.py`、`core/settings.py`、`core/srcledger.py`<br>使われる: `app.py`、`core/runner.py`、`tests/test_errorhelp.py`、`tools/check_errorhelp_ui.py` | シート名を変えたら `FAMILIES` も直す | 使用中 |
| `core/freshness.py` | 取ったものがまだ更新されていなければ、そのファイルだけを15分ごとに取り直す（更新待ち）。日付で見るファイルは、狙う日の分が出る見込み（`PUBLISH`）で決める（KI-37） | `canon`、`expected`、`published_at`、`reachable`、`check`、`retry_opts`、`register`、`tick`、`cancel`、`status` | 使う: `core/listbatch.py`、`core/settings.py`、`core/utils.py`<br>使われる: `app.py`、`core/errorhelp.py`、`core/runner.py`、`tests/test_freshness.py`、`tools/check_errorhelp_ui.py` | 取得先や表の形を変えたら `CHECKS` と SPEC 第9章 | 使用中 |
| `core/oddshape.py` | いつもと違う中身（行が急に減った・いつもの列が無い・空）を、前の3日分と比べて見つける。4回取り直しても同じならやめる | `again`、`check`、`given_up` | 使う: `core/bulk.py`、`core/errorhelp.py`、`core/freshness.py`、`core/settings.py`、`core/utils.py`<br>使われる: `core/freshness.py`、`tests/test_oddshape.py` | しきいを変えたら SPEC 9-5d と TEST_REPORT | 使用中 |
| `core/marketdate.py` | ファイルが何日の相場かを決めて `相場日一覧.csv` に書く。要る日より古い日報・株価を失敗に残す。通信しない | `find`、`write_index`、`write_all`、`check`、`note` | 使う: `core/freshness.py`、`core/manifest.py`<br>使われる: `core/bulk.py`、`core/manifest.py`、`core/runner.py`、`core/tne.py` | 仲良し君が日付を見る。分からない日を取った日で埋めない | 使用中 |
| `core/outcome.py` | 完了・一部だけ・失敗と、その理由を決める。通信しない | `judge`、`batch`、`LABEL` | 使う: `core/freshness.py`、`core/manifest.py`<br>使われる: `core/runner.py`、`core/fetchresults.py`、`core/triggerlog.py` | 取得記録の `state` が変わる | 使用中 |
| `core/triggerlog.py` | 時刻で動く自動取得が、動いた・見送った・動かなかったを `data/trigger_log.json` に残す | `add`、`note_missed`、`status` | 使う: `core/scheduler.py`、`core/manifest.py`、`core/outcome.py`<br>使われる: `app.py` |  | 使用中 |
| `core/automl.py` | ホワイトボックスAutoML（sklearn Pipeline＋重要度） | `run` | 使う: `core/settings.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/autoviz.py` | ルールベース自動グラフ生成（Plotlyダッシュボード） | `profile`、`auto_charts`、`build_dashboard` | 使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/backtest.py` | バックテスト（スクリーナーの条件を過去に当てはめて検証する・通信なし）。 | `run`、`usable_fields` | 使う: `core/screener.py`、`core/store.py`、`core/techind.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/browser.py` | ブラウザ管理。待ち方の自動切替・定期作り直し・通信の横取り。ページを開いた回数（`visits`）を数える | `is_crash`、`BrowserSession` | 使う: `core/jobs.py`、`core/settings.py`、`core/utils.py`<br>使われる: `core/runner.py`、`tools/factcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/bulk.py` | 日証金・JPX・PTS・JapanAlternativeXの一括ダウンロード | `fetch_public_url`、`parse_short_positions`、`summarize_short_positions`、`parse_arbitrage`、`parse_mtdaily`、`fetch_taisyaku_news`、`fetch_taisyaku`、`PdfStopped` ほか41 | 使う: `core/alphav.py`、`core/cache.py`、`core/catalog.py`、`core/clean.py`、`core/dow.py`、`core/features.py`、`core/feedfinder.py`、`core/fibo.py` ほか<br>使われる: `app.py`、`core/acquisition_presets.py`、`core/alphav.py`、`core/dow.py`、`core/explore.py`、`core/feedfinder.py`、`core/fibo.py`、`core/formats.py` ほか58 | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/bysite.py` | 取得先（サイト）別のDBを作る（本番quantsniper.dbは読み取りのみ。data/by_source/<取得先>.dbを新規作成。prices/indicatorsはsource列で振り分け＝不明はunknownへ、margins等は分けられずその旨を明記） | `build`、`append_new` | 使う: `core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `cli.py`、`core/explore.py`、`core/runner.py` | DB を変えたら DATABASE と MIGRATIONS。既存の行は消さない（理念3） | 使用中 |
| `core/cache.py` | 原本キャッシュ。理念4（同じものを二度取らない）を全モードで効かせる。同じ日に版が分かれていれば、いちばん新しい版を読む（2026-12-24・KI-34）。 | `enabled`、`max_age_days`、`find`、`load`、`find_any`、`load_any`、`Counter` | 使う: `core/manifest.py`、`core/settings.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`core/jaxquote.py`、`core/jpxdetail.py`、`core/jpxquote.py`、`core/jquote.py`、`core/kabutaiw.py`、`tests/conftest.py`、`tests/test_audit_fixes.py` ほか6 | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/candidates.py` | 翌営業日のS高/S安候補（pick_up / pick_down）。v3ルールの①②④のみ機械判定（③材料・配分・手動追加は人の判断）。しきい値は台帳306件から逆算（①:sr≥0.90、②④:逆行の許容0.05）。JAX夜間の銘柄リストがあれば基準値段・ストップ値段を公式値で判定（権利落ち・値幅拡大に対応）。別日のリストは一致率で検出して使わない | `next_business_day`、`load_night`、`load_sources`、`pick_up`、`pick_down`、`to_frame` | 使う: `core/pricerange.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/catalog.py` | JPX配布ファイル目録を索引にした日付指定ダウンロード | `load_catalog`、`list_categories`、`search_catalog`、`construct_plan` | 使う: `core/settings.py`、`core/utils.py`<br>使われる: `app.py`、`core/bulk.py`、`core/runner.py`、`tests/test_catalog_merge.py`、`tools/catalog_merge.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/change_alerts.py` | 値の変化で知らせる（出来高急増・信用残の急増など）。 | `evaluate`、`format_message`、`run`、`rules_for_ui` | 使う: `core/alerts.py`、`core/screener.py`、`core/settings.py`、`core/store.py`<br>使われる: `app.py`、`core/preferences.py`、`core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/chunk.py` | 大量抽出の分割保存と「続きから」。 | `chunk_rows`、`resume_enabled`、`fingerprint`、`load`、`save`、`clear`、`remaining`、`Splitter`、`is_transient`、`is_access_limit`、`retry_transient`、`record_failures`、`record_failure` ほか2 | 使う: `core/exporter.py`、`core/manifest.py`、`core/settings.py`<br>使われる: `app.py`、`core/jpxdetail.py`、`core/jpxquote.py`、`tests/conftest.py`、`tests/test_chunk.py`、`tests/test_code_failures.py`、`tests/test_fields_api.py`、`tests/test_reuse_resume.py`、`tools/check_fields_ui.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/clean.py` | HTML統計表の整形（空疎行・セル結合・指数表記の正規化） | `best_html_table`、`clean_table` | 使われる: `core/bulk.py`、`core/merge.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/consolelog.py` | start_all.bat で起動した本体の画面出力を logs/server_日付.log にも残す（時刻付き・秘密の値は***・14日分） | `secret_patterns`、`prune`、`DailyFile`、`Tee`、`install`、`close` | 使う: `core/preferences.py`、`core/settings.py`<br>使われる: `app.py`、`tests/test_launcher.py`、`tools/launcher.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/data/jpx_catalog.csv` | JPX配布ファイルの目録（日付指定DLの索引。公式URL・更新日時・内容説明） | — | — | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/data/tv_fields.json` | TradingView の項目の一覧（10ジャンル・1,298種類。日本語名・分類・行数の目安。2026-12-30 に調べ直したもの） | — | 使われる: `core/tvall.py` | 項目の日本語名は列名になる。変えると列名が変わる | 使用中 |
| `core/dow.py` | ダウ平均ほかS&P Global指数API(get-performance-data...dot)。ホルダー別にシート化＋657項目スキャン。既存テーブルに書かず出力のみ。保存JSON取込(dow_json_path)推奨/Cookie(dow_cookie)でライブ可/指数切替(dow_index) | `fetch_live`、`scan_fields`、`unwrap_response`、`build_sheets`、`fetch_dow` | 使う: `core/bulk.py`、`core/manifest.py`<br>使われる: `core/bulk.py`、`tests/test_market_regressions.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/edinet.py` | 金融庁 EDINET の書類一覧API v2 から、日付ごとの全書類と、大量保有・公開買付・自己株買付のシートを作る（edinet モード）。 | `fetch_edinet`、`parse_codelist`、`to_rows`、`target_days` | 使う: `core/bulk.py`、`core/manifest.py`<br>使われる: `core/bulk.py`、`tests/test_edinet.py` | 取得先や表の形を変えたら SPEC 第5章と FEATURES | 使用中 |
| `core/elliott.py` | エリオット波動の日足候補。終値の反転率でピボットを確定する。 | `pivots`、`analyze` | 使われる: `app.py`、`tests/test_ewave.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/estat.py` | e-Stat の統計データ取得API 3.0 から、指定した統計表を取る（estat モード）。 | `fetch_estat`、`parse_queries`、`class_maps`、`to_rows` | 使う: `core/bulk.py`、`core/chunk.py`、`core/manifest.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_estat.py` | 取得先や表の形を変えたら SPEC 第5章と FEATURES | 使用中 |
| `core/ewave.py` | エリオット波動＋マーケットストラクチャの判定エンジン（Pine版 EW-MSS v2 の移植）。 | `sub_jp`、`Config`、`Pivot`、`zigzag`、`dow_state`、`sub_count`、`nearest`、`band` ほか24 | 使う: `core/store.py`<br>使われる: `app.py`、`core/runner.py`、`tests/test_ewave.py`、`tools/ewave_vs_pine.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/explore.py` | データ目録と銘柄別ステータス（読み取りのみ。bulk_filesの原本＋DB4表を「ファイル×シート」に並べ、見出しは原本の先頭25行から判定。選択（AND）と期間で抽出しoutputへxlsx。見出し・本文はoutput/.explore_cacheにキャッシュ） | `parse_period`、`period_label`、`find_date`、`load_aliases`、`alias_text`、`save_aliases`、`headers_of`、`frame` ほか5 | 使う: `core/bulk.py`、`core/bysite.py`、`core/exporter.py`、`core/merge.py`、`core/settings.py`、`core/store.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/exdaily.py` | 福証・札証の「取引所日報」PDFと札証の「月間：株式相場表」PDFを文字の位置から読む（2026-12-16）。日報は売買高・売買代金の概算／精算（JPXの概算精算表と同じ13列）と相場表（1銘柄1行：午前・午後の四本値・最終気配・前日比・VWAP・売買高・売買代金）、月間は1銘柄・1取引区分1行（始値〜終値とその日・平均価格・売買高・売買代金・売買成立日数） | `read_quotes`、`read_volume`、`read_monthly_quotes` | 使う: `core/pdfparse.py`<br>使われる: `core/bulk.py`、`tests/test_exdaily.py` | 元の `<名前>_表N`・`札証_月間出来高` は残し、`_相場表`・`_売買高売買代金` を足すだけ。変えたら TEST_REPORT | 使用中 |
| `core/exporter.py` | Excel / CSV / Parquet(zstd)・型最適化への書き出し | `shrink_dtypes`、`export`、`export_market` | 使う: `core/manifest.py`、`core/settings.py`、`core/utils.py`<br>使われる: `app.py`、`cli.py`、`core/chunk.py`、`core/explore.py`、`core/runner.py`、`tests/test_chunk.py`、`tests/test_exporter_limits.py`、`tests/test_nakayoshi_contract.py` ほか4 | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/extract.py` | 表の読み取り。表→JSON→画面 の自動切替と、列の取り違え検出 | `ExtractError`、`map_headers`、`validate`、`from_table`、`embedded_json`、`from_json`、`from_dom`、`Chain` | 使う: `core/utils.py`<br>使われる: `core/runner.py`、`core/scrapers.py`、`tools/factcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/features.py` | 特徴量生成（調整後終値・多期間リターン・ボラ・フラグ・Sharpe評価） | `adjusted_close`、`build_features`、`feature_legend`、`feature_columns`、`coverage`、`prune_sparse`、`code_history`、`sharpe_eval` | 使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/feedfinder.py` | 組織のサイトからRSSを探す。 | `organizations`、`feed_candidates`、`verify`、`find_for_site`、`sweep`、`found_feeds`、`fetch_feedfind` | 使う: `core/bulk.py`、`core/settings.py`、`core/utils.py`、`core/watch.py`<br>使われる: `app.py`、`core/bulk.py`、`tests/test_feedfinder.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/fetchlock.py` | 取得は1度に1つ。画面とコマンドが別のプロセスでも守る（run/fetch.lock の OS の鍵と、表示用の run/fetch.json） | `acquire`、`other`、`describe`、`enabled`、`Lock`、`BUSY_EXIT` | 使う: `core/runfile.py`、`core/settings.py`<br>使われる: `app.py`、`cli.py`、`core/jobs.py`、`core/runner.py`、`tests/test_fetchlock.py` | 終了コード3は外から呼ぶ側が見る。変えない | 使用中 |
| `core/fetchresults.py` | 取れなかった・該当なし・見送りの記録を、取得記録（manifest）から集めて見せる。 | `load` | 使う: `core/settings.py`<br>使われる: `app.py`、`tests/test_fetchresults.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/fibo.py` | フィボナッチ・リトレースメント抽出。Investing.com保存JSONから各銘柄の水準(既定 23.6/38.2/50/61.8/78.6%、fibo_ratiosで変更可)を計算し、現在値が±許容幅(fibo_tolerance)に乗る銘柄を抽出。スイング範囲は intraday/month/year(fibo_timeframe)。市場区分別に複数JSONを fibo_sources で一括取り込み(JP株/米株/FX/先物/ETF/仮想通貨)。外部通信なし | `parse_ratios`、`extract_quotes`、`quote_inputs`、`fib_levels`、`nearest_level`、`analyze_quote`、`build_sheets`、`parse_sources_spec` ほか2 | 使う: `core/bulk.py`<br>使われる: `app.py`、`core/bulk.py`、`tests/test_market_regressions.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/fields.py` | 抽出する項目（列）を選ぶ。 | `remember`、`catalog`、`pick`、`apply_frames`、`dropped`、`collect_keys`、`keys_frame` | 使う: `core/jpxquote.py`、`core/jquote.py`、`core/settings.py`<br>使われる: `app.py`、`core/jpxdetail.py`、`core/jpxquote.py`、`core/jquote.py`、`tests/conftest.py`、`tests/test_fields.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/formats.py` | 原本の形式（PDF・xlsx・xls・CSV・JSON・HTML）で取得対象を絞る。 | `from_text`、`catalog`、`formats_of`、`available`、`counts`、`chosen`、`allows`、`describe` ほか1 | 使う: `core/bulk.py`、`core/jpxsources.py`、`core/settings.py`<br>使われる: `app.py`、`core/bulk.py`、`core/preferences.py`、`core/runner.py`、`tests/test_formats.py`、`tests/test_jaxquote.py`、`tests/test_kabutaiw.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/gsink.py` | Google送信シンク（S1）。抽出結果をApps Script経由で抽出_<グループ>の同名タブへHMAC署名POST | `group_of`、`ai_tab_name`、`configured`、`push_payload` | 使われる: `core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/headers.py` | 崩れた見出しを組み直す（整形版 `_整形` 用）。英訳の行・題・日付・単位の行を除き、2〜4段の見出しをつなぐ。名前の無い列は中身から推す（コード・銘柄名・日付・番号・値の右の％・株数/金額・左端の区分・配布ファイルの注記に意味が書いてある記号）。表の下の注記を落とし、1銘柄2行（株数・金額）を1行にする。前の作り方より列名が良いときだけ使う | `rebuild`、`build`、`infer`、`find_block`、`score`、`better`、`pair_rows`、`grid_from_frame` | 使われる: `core/twolevel.py`、`core/kabutaiw.py`、`core/bulk.py`、`core/pdflayout.py`、`tests/test_headers.py` | 元のシートには使わない（仲良し君が読む名前と列は変えない）。変えたら TEST_REPORT | 使用中 |
| `core/health.py` | データの健康診断（DBを読むだけ・通信なし）。 | `overview`、`gaps`、`stale_codes` | 使う: `core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `app.py`、`tests/test_launcher.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/hyperliquid.py` | Hyperliquid の公開 info API から、無期限先物の値と足を読む（hyperliquid モード・読むだけ）。 | `fetch_hyperliquid`、`post_info`、`snapshot_rows`、`candle_rows` | 使う: `core/bulk.py`、`core/chunk.py`、`core/manifest.py`<br>使われる: `core/bulk.py`、`tests/test_hyperliquid.py` | 取得先や表の形を変えたら SPEC 第5章と FEATURES | 使用中 |
| `core/importer.py` | 手持ちデータの取り込み | `import_bytes`、`import_file` | 使う: `core/bulk.py`、`core/store.py`、`core/utils.py`<br>使われる: `app.py`、`cli.py`、`core/operations.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jaxquote.py` | JAX（Japan Alternative Market）の株式相場表。銘柄別の四本値。 | `parse_report_list`、`latest_from_list`、`url_for`、`headers`、`parse_line`、`parse_pdf`、`report_date`、`to_frame` ほか1 | 使う: `core/bulk.py`、`core/cache.py`、`core/manifest.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_jax_api.py`、`tests/test_jaxquote.py`、`tests/test_manifest_results.py`、`tests/test_nakayoshi_contract.py`、`tests/test_pdf_progress.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jobs.py` | 実行中の仕事（ジョブ）の管理 | `set_current`、`get_current`、`BlockedError`、`Job`、`create`、`get`、`running_job`、`run_begin` ほか4 | 使う: `core/preferences.py`、`core/settings.py`、`core/store.py`<br>使われる: `app.py`、`cli.py`、`core/browser.py`、`core/bulk.py`、`core/operations.py`、`core/runner.py`、`tests/test_batch_clock.py`、`tests/test_custom_batch.py` ほか7 | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpcal.py` | 東証の休場日カレンダー（土日・祝日〔振替・国民の休日・2019/2020/2021の特例込み〕・年末年始。外部ライブラリなし。2000〜2030年を祝日一覧と照合済み） | `holidays`、`closed_reason`、`is_trading_day` | 使われる: `core/ychart.py`、`tools/db_quarantine.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpx_limit_news.py` | JPXのお知らせから制限値幅の拡大を読む（値段は推測しない） | `parse_notice`、`fetch_limits` | 使う: `core/utils.py`、`core/watch.py`<br>使われる: `core/bulk.py`、`tests/test_market_regressions.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpxdetail.py` | JPX 上場会社詳細（JJK010030Action.do）自動取得モジュール。 | `BASIC_COLUMNS`、`to_frame`、`SearchFormReturned`、`todays_targets`、`fetch_jpxdetail` | 使う: `core/bulk.py`、`core/cache.py`、`core/chunk.py`、`core/fields.py`、`core/manifest.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_jpxdetail.py`、`tools/simulate_jpx.py` | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/jpxpairrows.py` | 1社が上下2行に分かれたJPXの表（新規上場銘柄一覧）を1社1行にそろえた版「IPO_1社1行」を作る。元のシート・整形CSVは変えない | `new_listing_rows` | 使う: `core/twolevel.py`<br>使われる: `core/bulk.py`、`tests/test_jpx_pair_rows.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpxquote.py` | JPX株価情報（quote.jpx.co.jp）の公式JSONから株価・日足・投資指標を取得する。その日の原本を読んだだけの銘柄では待たない（2026-12-24・KI-35）。 | `fetch_jpxquote` | 使う: `core/bulk.py`、`core/cache.py`、`core/chunk.py`、`core/fields.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`core/fields.py`、`core/jquote.py`、`tests/test_code_failures.py`、`tests/test_jpxquote.py`、`tests/test_raw_reuse_newest.py`、`tests/test_reuse_resume.py` | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/jpxreference.py` | 公開ページの一覧・資料リンクを取得し、既存のJPX一括とは別に保存する。 | `parse`、`fetch` | 使う: `core/bulk.py`、`core/jpxsources.py`、`core/manifest.py`<br>使われる: `core/bulk.py`、`tests/test_log_fixes_20261212.py`、`tests/test_preferences.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpxregs.py` | lexis-asone JPX 定款等諸規則 自動取得モジュール。 | `fetch_jpx_regs` | 使う: `core/bulk.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_jpxregs.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpxrules.py` | JPX 規則改正 新旧対照表 自動取得モジュール。 | `discover_tabs`、`fetch_jpx_rules` | 使う: `core/bulk.py`、`core/manifest.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_jpxrules.py`、`tests/test_log_fixes_20261212.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jpxsources.py` | JPXの取得先一覧（1行足すと取得先が増える） | — | 使われる: `core/bulk.py`、`core/formats.py`、`core/jpxreference.py`、`core/settings.py`、`tests/test_jpx_pair_rows.py`、`tests/test_kabutaiw.py`、`tests/test_log_fixes_20261212.py`、`tests/test_nakayoshi_contract.py` ほか3 | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/jquants.py` | J-Quants(JPX公式API)日足取得（認証キー要。prices J印） | `fetch_jquants` | 使う: `core/bulk.py`、`core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/jquote.py` | JPXクオートAPI（全上場銘柄の当日スナップ）と JPX クオート詳細。クオート詳細は、その日に JPX株価情報が保存した原本を読み、読んだだけの銘柄では待たない（2026-12-24・KI-35） | `fetch_jquote`、`fetch_jquote_detail` | 使う: `core/bulk.py`、`core/cache.py`、`core/fields.py`、`core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`core/fields.py`、`tests/test_code_failures.py`、`tests/test_fields.py`、`tests/test_jquote_detail.py`、`tests/test_raw_reuse_newest.py` | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/jscc.py` | JSCC（日本証券クリアリング機構）統計データ自動取得モジュール。 | `fetch_jscc` | 使う: `core/bulk.py`、`core/manifest.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_jscc.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/kabutaiw.py` | 日本証券業協会「株券等貸借取引状況（週間）」を取る。 | `sheet_name`、`timeseries_on`、`archive_halves`、`archive_urls`、`read_timeseries`、`weeks_back`、`parse_index`、`tidy` ほか2 | 使う: `core/bulk.py`、`core/cache.py`、`core/lendstore.py`、`core/manifest.py`、`core/normalize.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_crawl_additions.py`、`tests/test_kabutaiw.py`、`tests/test_xls_and_lending.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/ledger.py` | 予想台帳の取り込み・集計（的中率＝〇の数÷判定済み件数、損益＝前日終値×騰落率×100株、sr別の的中率）、予想を立てる時点の自動補完（前日終値だけをDBの日足から埋める。PTS等はDBに無いため対象外）、取引後の自動判定（4本値で的中・騰落率・結果。空欄のみ記入・記入済みは検算・15:45前の値は不使用。前場後場別の高安があればストップに触った立会も注記） | `parse`、`aggregate`、`r_bands`、`judge_one`、`prefill`、`judge` | 使う: `core/pricerange.py`<br>使われる: `app.py`、`tools/factcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/lendstore.py` | 日証協「株券等貸借取引状況（週間）」の銘柄別明細を積んでおく場所。 | `connect`、`loaded`、`mark`、`market_of`、`ingest_frame`、`ingest_status`、`summary`、`span` ほか1 | 使う: `core/settings.py`<br>使われる: `core/kabutaiw.py`、`core/merge.py`、`tests/conftest.py`、`tests/test_merge_review_20261212.py`、`tests/test_xls_and_lending.py` | DB を変えたら DATABASE と MIGRATIONS。既存の行は消さない（理念3） | 使用中 |
| `core/limitexpand.py` | 制限値幅の拡大（2営業日連続で該当した銘柄の、翌営業日の値幅）。 | `side_of`、`read_day`、`history`、`streaks`、`expanded`、`traded_off_stop`、`release_date`、`judge` | 使う: `core/normalize.py`、`core/pricerange.py`、`core/settings.py`、`core/ticksize.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_formats.py`、`tests/test_limitexpand.py`、`tests/test_nakayoshi_contract.py`、`tests/test_ticksize.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/listbatch.py` | 「ストップ高ストップ安予想 一覧」の8つの一括モードの定義（データだけ） | `LIST_MODES` | 使われる: `core/settings.py`、`tests/test_listbatch.py`、`tools/check_listbatch_ui.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/manifest.py` | 取得記録（manifest）。1回の実行で保存したファイルの一覧を JSON で残す。 | `active`、`begin`、`enter_child`、`leave_child`、`record`、`note_reused`、`warn`、`record_result` ほか5 | 使う: `core/settings.py`、`core/tne.py`<br>使われる: `core/bulk.py`、`core/cache.py`、`core/dow.py`、`core/exporter.py`、`core/jaxquote.py`、`core/jpxdetail.py`、`core/jpxreference.py`、`core/jpxrules.py` ほか10 | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/market225.py` | nikkei225jp.com（日本・米国市場＝独立ソース）の取得・解析・保存。5形式のJS文字列をevalせず括弧深度走査で読む＋f=1差分圧縮の復元。確定URL10本＋URL要検証（2026-11時点、404分を含む）を登録。既存のprices/margins/indicatorsには一切書かず market_* テーブルへ。意味未確定の列は c00.. / payload(JSON) で保持 | `decode_series`、`parse`、`ingest_raw`、`resolve_source`、`ingest_inspection_bundle`、`fetch_live` | 使う: `core/bulk.py`、`core/store.py`<br>使われる: `app.py`、`cli.py`、`core/operations.py`、`tests/test_market_regressions.py`、`tests/test_operations.py`、`tests/test_operations_browser.py`、`tests/test_operations_tools.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/massive.py` | Massive API（massive）。api.massive.comのREST（158+）。header/query認証・next_urlページ送り・results表化とmetaシート分離。要APIキー | `fetch_massive` | 使う: `core/bulk.py`<br>使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/merge.py` | 証券コードで横につなぐ（マスター作成） | `twolevel_numeric`、`build_timeseries`、`build_margin`、`build_pts`、`build_master` | 使う: `core/clean.py`、`core/lendstore.py`、`core/normalize.py`、`core/store.py`、`core/twolevel.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`core/explore.py`、`core/runner.py`、`tests/test_audit_fixes.py`、`tests/test_merge_review_20261212.py`、`tools/audit_sources.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/nextstep.py` | いまのDBの中身から「次にやること」を決める。 | `suggestions` | 使う: `core/store.py`、`core/utils.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/normalize.py` | 表記ゆれを1か所で吸収する。 | `canon_session`、`session_label`、`same_session`、`sector_key`、`unify_sectors`、`unify_sector_column`、`split_prefix`、`ohlc_target` ほか7 | 使う: `core/pricerange.py`<br>使われる: `app.py`、`core/bulk.py`、`core/kabutaiw.py`、`core/limitexpand.py`、`core/merge.py`、`tests/test_normalize.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/operations.py` | 日次の取得状況と取り込み前の確認。 | `read_connection`、`retry_codes`、`dashboard`、`TablePreview`、`UnsupportedImport`、`process_import` | 使う: `core/importer.py`、`core/jobs.py`、`core/market225.py`、`core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `app.py`、`core/operations_history.py`、`tests/test_operations.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/operations_history.py` | DBに記録された原本・失敗の来歴と、日次運用レポート。 | `public_url`、`public_note`、`market_history`、`market_original`、`bulk_history`、`job_history`、`daily_workbook` | 使う: `core/operations.py`、`core/utils.py`<br>使われる: `app.py`、`tests/test_operations_tools.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/pageguide.py` | 各ページの使い方説明。共通ヘッダーが page キーで引いて画面上部に出す。 | `guide_for`、`pages_with_guide` | 使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/pdfconvert.py` | PDFを自動解析してスプレッドシート(xlsx)に変換する | `write_sheets_xlsx`、`convert_pdf_file`、`convert_pdf_bytes` | 使う: `core/pdfparse.py`、`core/utils.py`<br>使われる: `app.py`、`core/bulk.py`、`core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/pdflayout.py` | PDFの統計表を文字の位置から読む（罫線で読むと列名が細切れになる月報の表用）。数字の右端で列をそろえ、最初の行の上の見出しから列名を付ける。文書のPDFかどうかの見分けも | `read_pdf`、`read_page`、`read_event_list`、`read_rights_list`、`looks_like_document`、`unstack_code_groups`、`fix_old_new_columns`、`named_share` | 使われる: `core/bulk.py`、`tests/test_pdflayout.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES。元のシート（罫線で読んだ表）は残す | 使用中 |
| `core/pdfparse.py` | JPXの相場表PDFを表にする。相場表はコードの後ろの注記記号（D/#/N/C/V/T。意味は未確認）も「注記」列に残す | `extract_text_lines`、`parse_quotes`、`parse_tables`、`parse_raw`、`parse_nse_daily`、`parse_nse_monthly`、`parse_boq`、`parse_estset` ほか1 | 使われる: `core/bulk.py`、`core/pdfconvert.py`、`core/stqbar.py`、`tests/test_pdf_progress.py`、`tests/test_short_selling_pdf.py`、`tools/factcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/preferences.py` | 設定画面の項目・検証・画面に渡してよい値 | `public_settings`、`settings_fields`、`validate_preferences`、`appearance_settings`、`feeds_for`、`portal_tabs`、`nav_groups` | 使う: `core/change_alerts.py`、`core/formats.py`、`core/scheduler.py`、`core/settings.py`<br>使われる: `app.py`、`core/consolelog.py`、`core/jobs.py`、`tests/test_feedfinder.py`、`tests/test_feeds_recommended.py`、`tests/test_fields_api.py`、`tests/test_formats.py`、`tests/test_kabutaiw.py` ほか6 | 設定を変えたら CONFIGURATION と SPEC 第12章 | 使用中 |
| `core/pricerange.py` | 値幅制限（東証公式ルール表・制限値幅/ストップ高安の純計算。低位株のストップ安は0.1円が下限） | `limit_width`、`price_range`、`table_rows` | 使われる: `core/bulk.py`、`core/candidates.py`、`core/ledger.py`、`core/limitexpand.py`、`core/normalize.py`、`tests/test_formats.py`、`tests/test_limitexpand.py`、`tests/test_ticksize.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/remote.py` | 遠隔トリガー(B層)。/api/trigger のHMAC検証・許可リスト・レート・監査・dataset→実モード対応（手法は持たない） | `allow_emails`、`dataset_map`、`verify_and_enqueue` | 使う: `core/store.py`<br>使われる: `app.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/runfile.py` | 動いている本体の管理情報 run/server.json（PID・ポート・フォルダ・起動時刻・終了の合言葉）と、フォルダごとに本体を1つにする鍵 run/server.lock | `run_dir`、`path`、`new_token`、`write`、`read`、`remove`、`acquire_lock` | 使われる: `app.py`、`tests/test_launcher.py`、`tools/launcher.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/runticket.py` | 統合運転の札（T_N_E/連携/運転の札.json）を読み、予約の取得を見送るかを決める。書かない | `check`、`path`、`ACTIVE`、`BROKEN`、`OFF` | 使う: `core/tne.py`、`core/utils.py`<br>使われる: `app.py`、`cli.py`、`tests/test_runticket.py` | 札の形は4つのツールで同じ。1つだけ変えない | 使用中 |
| `core/runner.py` | ジョブを動かす。休憩・制限検知・連続失敗の打ち切り・異常からの復旧。Yahoo の3モードは、ページを開いた銘柄だけで待ち・休憩・作り直しを数える | `batch_child_tickers`、`run_batch`、`run_catalog`、`run_job` | 使う: `core/alerts.py`、`core/browser.py`、`core/bulk.py`、`core/bysite.py`、`core/catalog.py`、`core/change_alerts.py`、`core/ewave.py`、`core/exporter.py` ほか<br>使われる: `app.py`、`cli.py`、`tests/test_batch_clock.py`、`tests/test_batch_stop.py`、`tests/test_custom_batch.py`、`tests/test_progress_display.py`、`tests/test_stop_pipeline.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/scheduler.py` | 自動トリガーと銘柄マスター月次更新の「いま動かすべきか」だけを決める。 | `parse_hhmm`、`trigger_entries`、`due_triggers`、`parse_weekday`、`weekday_jp`、`parse_weekly_rule`、`due_weekly`、`weekly_summary` ほか5 | 使う: `core/settings.py`<br>使われる: `app.py`、`core/preferences.py`、`tests/test_scheduler.py`、`tests/test_stop_pipeline.py`、`tests/test_weekly_trigger.py`、`tools/simulate_trigger.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/scrapers.py` | Yahoo!ファイナンスの3モード。アクセス前スキップ | `scrape_daily`、`scrape_price_history`、`scrape_margin_history`、`to_jp`、`with_names` | 使う: `core/extract.py`、`core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `app.py`、`cli.py`、`core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/screener.py` | 銘柄スクリーナー（自前DBに数値条件をかけて絞る・通信なし）。 | `build_rows`、`screen`、`fields_for_ui` | 使う: `core/store.py`、`core/techind.py`<br>使われる: `app.py`、`core/backtest.py`、`core/change_alerts.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/settings.py` | 理念の数値・モード定義・列定義・設定ファイルの読み書き | `load_settings`、`save_settings` | 使う: `core/jpxsources.py`<br>使われる: `app.py`、`cli.py`、`core/acquisition_presets.py`、`core/alerts.py`、`core/assoc.py`、`core/automl.py`、`core/browser.py`、`core/bulk.py` ほか69 | 設定を変えたら CONFIGURATION と SPEC 第12章 | 使用中 |
| `core/shortpos.py` | 空売り残高（JPX 公衆縦覧・0.5%以上の報告）を積み上げて、銘柄ごとの総量を出す。 | `connect`、`loaded`、`ingest`、`span`、`holders`、`summary`、`ingest_and_summarize` | 使う: `core/settings.py`<br>使われる: `core/bulk.py`、`tests/conftest.py`、`tests/test_shortpos.py`、`tools/shortpos_backfill.py` | DB を変えたら DATABASE と MIGRATIONS。既存の行は消さない（理念3） | 使用中 |
| `core/srcledger.py` | 抽出先台帳の読み込み。 | `latest_path`、`load`、`embed`、`to_csv` | 使われる: `app.py`、`tests/test_srcledger.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/stocklist.py` | 銘柄一覧ファイル（JPX形式・2列形式）の読み取り | `looks_like_code`、`parse_frame`、`read_stock_file`、`read_stock_bytes` | 使う: `core/utils.py`<br>使われる: `app.py`、`cli.py`、`core/store.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/store.py` | SQLiteのすべての読み書き | `init_db`、`upsert_prices`、`upsert_margins`、`upsert_indicator`、`upsert_margin_detail`、`upsert_tv`、`fetch_tv`、`fetch_margin_detail` ほか74 | 使う: `core/settings.py`、`core/stocklist.py`<br>使われる: `app.py`、`cli.py`、`core/backtest.py`、`core/bulk.py`、`core/bysite.py`、`core/change_alerts.py`、`core/ewave.py`、`core/explore.py` ほか26 | DB を変えたら DATABASE と MIGRATIONS。既存の行は消さない（理念3） | 使用中 |
| `core/stqbar.py` | JPX日報「株式相場表」(stq_YYYYMMDD.pdf)を判定機能の公式株価元にする（前場後場別の四本値→日足に畳む・日付が合う行だけに使う） | `trade_date`、`bars_from_frame`、`load`、`make_get_bar`、`coverage`、`today_iso` | 使う: `core/pdfparse.py`<br>使われる: `app.py`、`tools/factcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/tdnet.py` | TDnet（適時開示情報閲覧サービス）自動取得モジュール。 | `available_dates`、`target_dates`、`fetch_tdnet` | 使う: `core/bulk.py`、`core/utils.py`<br>使われる: `core/bulk.py`、`tests/test_log_fixes_20261212.py`、`tests/test_stop_pipeline.py`、`tests/test_tdnet.py` | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/techind.py` | テクニカル指標の計算（DBの株価から・通信なし）。 | `rsi`、`macd`、`bollinger`、`volume_surge`、`compute`、`latest` | 使われる: `core/backtest.py`、`core/screener.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/ticksize.py` | 呼値の単位（ティックサイズ）と、ストップ値段の丸め。 | `tick`、`round_up`、`round_down`、`is_on_tick`、`parse_topix_weight`、`kind_of`、`fetch_segments` | 使う: `core/bulk.py`<br>使われる: `core/bulk.py`、`core/limitexpand.py`、`tests/test_ticksize.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/tne.py` | 受け渡しフォルダ T_N_E（3つのツール共通）への保存。原本を T_N_E/抽出ロイド君out/Raw/<日付>原本、表を <日付>加工 に写す（output/ は残す。同じドライブならハードリンク）。セット（フォルダ作成） | `desktop`、`root`、`enabled`、`active`、`out_root`、`day_dir`、`setup`、`place` ほか1 | 使う: `core/settings.py`<br>使われる: `app.py`、`cli.py`、`core/manifest.py`、`tests/conftest.py`、`tests/test_tne.py` | 出力のファイル名・シート名・列名は仲良し君が読む。変えない（足すときは別名で） | 使用中 |
| `core/tvscan.py` | TradingViewスクリーナー（tvscan）。scanner.tradingview.com/<市場>/scan にJSON POSTし全銘柄×任意指標を取得。TSE:コードを分解し列を日本語化。SSRF検証・1.5秒ゲート・429/403停止。キー不要 | `fetch_tvscan` | 使う: `core/bulk.py`、`core/store.py`<br>使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/tvfx.py` | TradingView の為替（tvfx）。選んだ通貨ペアの今の値を1ペア1行で。配信元は項目がいちばんそろうものを選ぶ。DBには書かない | `fetch_tvfx`、`parse_pairs`、`choose` | 使う: `core/bulk.py`、`core/manifest.py`、`core/tvscan.py`<br>使われる: `core/bulk.py`、`tests/test_tradingview.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/tvall.py` | TradingView の10ジャンルから、選んだ項目を取る（tvall）。DBには書かない | `fetch_tvall`、`resolve`、`clean`、`for_ui` | 使う: `core/data/tv_fields.json`、`core/exporter.py`、`core/manifest.py`、`core/tvfx.py`、`core/tvscan.py`<br>使われる: `app.py`、`core/bulk.py`、`core/preferences.py`、`tests/test_tvall.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES を直す | 使用中 |
| `core/tvfind.py` | 書かれた言葉（ドル円・ビットコイン・7203）から TradingView の銘柄を選ぶ。通信はしない | `match`、`split`、`homes` | 使う: `core/tvfx.py`<br>使われる: `core/tvall.py`、`tests/test_tvall.py` |
| `core/tvquote.py` | 一括「ストップ予想 大引け後」の当日の4本値を TradingView でまとめて取る。JPX と突き合わせ、使えない日は使わない。週1回の全銘柄の日も決める | `fetch`、`rows`、`full_due`、`note_full` | 使われる：`core/jpxquote.py` |
| `core/twolevel.py` | 2段見出しの配布Excelを、1行の列名にほどく。 | `clean_label`、`find_header_rows`、`build_names`、`unfold`、`is_code_column`、`tidy_name`、`to_number`、`numeric_columns` ほか5 | 使う: `core/utils.py`<br>使われる: `core/bulk.py`、`core/jpxpairrows.py`、`core/merge.py`、`core/runner.py`、`tests/test_jpx_pair_rows.py`、`tests/test_kabutan_layout.py`、`tests/test_log_fixes_20261212.py`、`tests/test_nakayoshi_contract.py` ほか2 | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/unified.py` | 統合マスター。全ソースを正準スキーマ(約74列・同義語統合)1枚に突き合わせ。固定信用度優先表で機械裁定しJPX由来は上書き保護・JPX印セル着色。Excel年別シート出力。DB読取のみ・既存DB不変 | `build_rows`、`run` | 使う: `core/settings.py`、`core/store.py`<br>使われる: `core/runner.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/utils.py` | コード整形・数値変換・日付・営業日・待ち時間・シート名 | `excel_kind`、`read_excel_frames`、`read_excel_bytes`、`normalize_ticker`、`normalize_list`、`bare_code`、`to_num`、`parse_jp_date` ほか17 | 使う: `core/settings.py`<br>使われる: `app.py`、`cli.py`、`core/acquisition_presets.py`、`core/browser.py`、`core/bulk.py`、`core/bysite.py`、`core/cache.py`、`core/catalog.py` ほか36 | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/version.py` | いま動いているコードがいつのものかを示す。 | `build_info`、`stale_hint`、`source_snapshot`、`changed_since_boot`、`mixed_code_message`、`running_instance` ほか2 | 使われる: `app.py`、`cli.py`、`core/runner.py`、`tests/test_version.py`、`tools/selfcheck.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/watch.py` | JPXの更新見張り（サイト更新情報HTML／RSSを読み、更新された項目のモードだけ取り直す。同じ更新では二度実行しない・下限10分） | `moved`、`recommended_feeds`、`parse_updates`、`entry_key`、`match_rule`、`fetch`、`job_options`、`check` ほか2 | 使う: `core/settings.py`<br>使われる: `app.py`、`core/feedfinder.py`、`core/jpx_limit_news.py`、`tests/test_feeds_recommended.py`、`tests/test_jscc.py`、`tests/test_market_regressions.py`、`tests/test_watch_rules.py`、`tools/check_feeds_ui.py` ほか2 | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/ychart.py` | Yahooチャート直JSONの軽量日足取得（Playwright不要。prices Y印。2y以上・maxは約1年ずつ分割取得、maxの起点は2000-01-01以降。JST基準。返却周期が1d以外／約1か月間隔の連続は保存拒否。東証の休場日の行（Yahooの埋め草）は保存しない） | `fetch_ychart` | 使う: `core/bulk.py`、`core/jpcal.py`、`core/settings.py`、`core/store.py`、`core/utils.py`<br>使われる: `core/bulk.py` | 取得先や表の形を変えたら SPEC 第9章と FEATURES | 使用中 |
| `core/yminute.py` | Yahooチャート直JSONの1分足（指定した銘柄・指定した1日だけ。1銘柄1リクエスト。DBには書かない） | `fetch_yminute`、`read_bars`、`raw_name` | 使う: `core/ychart.py`（_fetch）、`core/bulk.py`（_save_raw）、`core/utils.py` ／ 使われる: `core/bulk.py`、仲良し君の stoppred/release_times.py（`cli.py minute` と原本の名前） | 原本の名前 `Yahoo1分足_<日付>_<コード>` を変えるときは、先に仲良し君へ知らせる | 使用中 |

## tools/（27個）
| パス | 役割 | 主な処理（関数・クラス） | 関係（依存） | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `tools/__init__.py` | 空ファイル（tools をパッケージにする） | — | — |  | 使用中 |
| `tools/audit_docs.py` | コードと README・画面の突き合わせ。記載漏れと「画面に出ていない機能」を探す。 | `in_readme`、`in_manual`、`in_screen`、`audit_readme_ghosts`、`audit_modules`、`audit_modes`、`audit_settings`、`audit_pages` ほか4 | 使う: `app.py`、`core/preferences.py`、`core/settings.py` |  | 使用中 |
| `tools/audit_sources.py` | 全抽出先を実際に取得して、中身まで確認する棚卸し。 | `check_notation`、`code_column`、`build_meta`、`Recorder`、`audit_group`、`recheck`、`append`、`load` ほか6 | 使う: `core/bulk.py`、`core/jobs.py`、`core/merge.py`、`core/settings.py`、`core/twolevel.py`、`core/utils.py`<br>使われる: `tests/test_audit_sources.py` |  | 使用中 |
| `tools/build_manual.py` | README.md から HTML版取説（docs/manual.html）を生成する（外部ライブラリ不要） | `md_to_sections`、`build`、`gh_slug`（見出しの飛び先を GitHub と同じ名前にする） | — |  | 使用中 |
| `tools/catalog_merge.py` | クロール結果から、JPX配布目録（core/data/jpx_catalog.csv）に新しいファイルを足す。 | `kind_of`、`read_crawl`、`plan`、`main` | 使う: `core/catalog.py` |  | 使用中 |
| `tools/check_batch_clock_ui.py` | 一括抽出の全体時計を実ブラウザで確かめる。 | `main` | 使う: `app.py` |  | 使用中 |
| `tools/check_batch_stop_ui.py` | ストップ予想の一括を実ブラウザで確かめる。構成は `core/settings.py` から読む（2026-12-24。前は書き写していて、構成を変えたあと NG になっていた。KI-36） | `main` | 使う: `app.py`、`core/settings.py` |  | 使用中 |
| `tools/check_ewave_ui.py` | テクニカル分析ページの「詳しい判定」を実ブラウザで確かめる。 | `main` | 使う: `app.py`、`core/settings.py`、`core/store.py` |  | 使用中 |
| `tools/check_feeds_ui.py` | 設定ページの「おすすめのRSS」を実ブラウザで確かめる。 | `main` | 使う: `app.py`、`core/settings.py`、`core/watch.py` |  | 使用中 |
| `tools/check_fields_ui.py` | 「抽出する項目を選ぶ」と「途中から再開」を実ブラウザで確かめる。 | `main` | 使う: `app.py`、`core/chunk.py`、`core/settings.py` |  | 使用中 |
| `tools/check_gate_ui.py` | 設定でオンにしたモードが、一括抽出の画面にちゃんと出るかを実ブラウザで見る。 | `main` | 使う: `app.py`、`core/bulk.py`、`core/settings.py` |  | 使用中 |
| `tools/check_jpxquote_ui.py` | JPX株価情報の「日足の日付」パネルを実ブラウザで動かして確かめる。 | `main` | 使う: `app.py` |  | 使用中 |
| `tools/check_errorhelp_ui.py` | エラーの中身・代わりのファイル・更新待ちの表を実ブラウザで動かして確かめる。 | `main` | 使う: `app.py`、`core/autoget.py`、`core/errorhelp.py`、`core/fetchresults.py`、`core/freshness.py`、`core/settings.py` |  | 使用中 |
| `tools/check_listbatch_ui.py` | 一覧の8つのボタンと、自動抽出の入り切りを実ブラウザで動かして確かめる。 | `main` | 使う: `app.py`、`core/autoget.py`、`core/listbatch.py`、`core/settings.py` |  | 使用中 |
| `tools/check_weekly_ui.py` | 週次トリガーの画面を実ブラウザで確かめる。 | `main` | 使う: `app.py`、`core/settings.py` |  | 使用中 |
| `tools/crawl_diff.py` | サイトのクロール結果と、今の取得先を突き合わせる。 | `code_text`、`read_urls`、`shape`、`known`、`main` | 使われる: `tests/test_crawl_additions.py` |  | 使用中 |
| `tools/db_quarantine.py` | pricesの不正な行（休場日の埋め草・壊れた行・取引日の欠損日）を「scan→判定列で承認→check→--applyでバックアップ後に隔離→restoreで戻す」で片付ける保守ツール（隔離した行は _prices_quarantine 表に全列JSONで残す） | `scan`、`check`、`restore`、`runs`、`main` | 使う: `core/jpcal.py`、`core/settings.py` |  | 使用中 |
| `tools/ewave_vs_pine.py` | TradingViewのPine版と core/ewave.py の判定を突き合わせる。 | `load`、`mine_at`、`config`、`compare`、`sweep`、`main` | 使う: `core/ewave.py`<br>使われる: `tests/test_ewave_vs_pine.py` |  | 使用中 |
| `tools/factcheck.py` | 仕様書とコードの食い違いを機械的に探す（第18章） | `ck`、`section`、`table_rows`、`parse`、`doc_has` | 使う: `core/browser.py`、`core/extract.py`、`core/jpxsources.py`、`core/ledger.py`、`core/pdfparse.py`、`core/settings.py`、`core/store.py`、`core/stqbar.py` ほか |  | 使用中 |
| `tools/launcher.py` | 起動・終了・点検の本体（start / stop / health / check）。start_all.bat・stop_all.bat・health_check.bat・setup.bat から呼ばれる。標準ライブラリだけで動く（psutil があればプロセスも確かめる） | `Reporter`、`rotate`、`prune_logs`、`tail`、`http`、`port_open`、`same_folder`、`probe` ほか38 | 使う: `core/consolelog.py`、`core/preferences.py`、`core/runfile.py` | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `tools/lei_import.py` | JPX-LEI の全件ファイル（XML）を表に変換する。2本渡すと差分も出す。 | `parse`、`diff`、`main` | 使う: `core/exporter.py`<br>使われる: `tests/test_lei.py` |  | 使用中 |
| `tools/selfcheck.py` | 配る前の最終確認。おかしいところだけ並べる。 | `ng`、`warn`、`head`、`ok`、`check_python`、`check_modules`、`check_modes`、`check_settings` ほか4 | 使う: `app.py`、`core/bulk.py`、`core/preferences.py`、`core/settings.py`、`core/version.py` |  | 使用中 |
| `tools/shortpos_backfill.py` | 空売り残高（JPX 公衆縦覧）を過去にさかのぼって読み、積み上げに入れる。 | `month_pages`、`files_on`、`main` | 使う: `core/bulk.py`、`core/shortpos.py` |  | 使用中 |
| `tools/simulate_jpx.py` | 東証(tseHpFront)の挙動を模したローカルサーバで JPX の取得を通しで試す。 | `Handler`、`Server`、`make_job`、`run_detail_case`、`run_jlist_case`、`main` | 使う: `core/bulk.py`、`core/jpxdetail.py` |  | 使用中 |
| `tools/simulate_trigger.py` | 自動トリガーと月次更新を、時刻を動かして試す。 | `check`、`biz`、`case_normal`、`case_loop_delay`、`case_skips`、`case_times`、`case_monthly`、`case_prune` ほか4 | 使う: `core/scheduler.py` |  | 使用中 |
| `tools/simulate_watch.py` | RSS見張りを、作ったフィードを食わせて試す。 | `check`、`feed`、`case_parse`、`case_rules`、`case_feed_rules`、`case_multi_feed`、`case_stop`、`case_dedupe` ほか2 | 使う: `core/watch.py` |  | 使用中 |
| `tools/site_crawl.py` | サイトを巡回して、ページ・配布ファイル・API の一覧をCSVに出す（手元のPCで動かす道具）。 | `say`、`base_domain`、`is_internal`、`normalize`、`path_of`、`to_ascii_url`、`keep_response`、`looks_data` ほか5 | 使う: `core/settings.py` |  | 使用中 |

## templates/（36個）
| パス | 役割 | 主な処理（関数・クラス） | 関係（依存） | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `templates/_data_subnav.html` | 「データの状態」の中のタブ（部品） | — | 使われる: `templates/errors.html`、`templates/fetch_results.html`、`templates/health.html`、`templates/operations.html`、`templates/source_ledger.html`、`templates/watch_log.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/_feeds_bottom.html` | ページ下のRSSの帯（部品） | — | 使われる: `templates/analysis_base.html`、`templates/index.html`、`templates/manual.html`、`templates/operations.html`、`templates/suite.html`、`templates/tools/assoc.html`、`templates/tools/catalog.html`、`templates/tools/combine.html` ほか9 | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/_header.html` | 全ページ共通のヘッダー（部品） | — | 使われる: `templates/analysis_base.html`、`templates/index.html`、`templates/manual.html`、`templates/operations.html`、`templates/suite.html`、`templates/tools/assoc.html`、`templates/tools/catalog.html`、`templates/tools/combine.html` ほか9 | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/_manual_body.html` | 取扱説明書の本文（README.md から tools/build_manual.py が作る） | — | 使われる: `templates/manual.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 生成物 |
| `templates/_next_steps.html` | 「次にやること」の案内（部品） | — | 使われる: `templates/suite.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/analysis_base.html` | 分析ページの共通の枠 | — | 使われる: `templates/backtest.html`、`templates/errors.html`、`templates/fetch_results.html`、`templates/health.html`、`templates/scrape_test.html`、`templates/screener.html`、`templates/source_ledger.html`、`templates/technical.html` ほか2 | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/appearance.html` | 外観設定のページ | — | 使われる: `templates/_header.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/backtest.html` | バックテスト（/backtest） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/errors.html` | 旧エラーページ（後方互換） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/fetch_results.html` | 取れなかった項目（/fetch-results） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/fibonacci.html` | フィボナッチ（/fibonacci） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/health.html` | データの健康診断（/health） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/index.html` | 画面（HTML・CSS・JavaScriptを1ファイルに全部入れている） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/manual.html` | 取扱説明書（/manual） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/operations.html` | 運用（/operations。取得状況・取得プリセット・履歴） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/scrape_test.html` | スクレイプの下調べ（/scrape-test） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/screener.html` | スクリーナー（/screener） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/settings.html` | 設定（/settings） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tradingview.html` | TradingView の取得内容を選ぶ（/tradingview） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/source_ledger.html` | 抽出先台帳（/source-ledger） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/suite.html` | 11機能統合ポータル（各機能をタブで切替。中央枠の幅は右端の取っ手をドラッグで可変＝localStorage保存。クライアントサイドで各APIを呼ぶ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/technical.html` | 旧テクニカル分析（後方互換） | — | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/assoc.html` | 3色アソシエーション（ポータルのタブ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/catalog.html` | 日付指定ダウンロード（ポータルのタブ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/combine.html` | シート結合（ポータルのタブ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/convert.html` | PDF解析投入（ポータルのタブ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/explore.html` | データ目録（ポータルのタブ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/ledger.html` | 予想台帳（ポータルのタブ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/market.html` | 市場データ225（ポータルのタブ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/ml.html` | ホワイトボックスAutoML（ポータルのタブ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/sources.html` | データソース一覧（ポータルのタブ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/stock.html` | 銘柄別ステータス（ポータルのタブ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/tools/viz.html` | 自動グラフ（ポータルのタブ） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/watch_log.html` | RSS見張りの記録（/watch-log） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/watchlist.html` | ウォッチリスト（/watchlist） | — | 使われる: `app.py` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `templates/workspace_page.html` | 作業ページの共通の枠 | — | 使われる: `templates/fibonacci.html`、`templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |

## static/（35個）
| パス | 役割 | 主な処理（関数・クラス） | 関係（依存） | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `static/anim.css` | アニメ各ページ用にローカルビルドしたTailwind（CDN非依存＝オフラインでも確実に表示。/static/anim.css で配信） | — | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/appearance.css` | 外観設定（色・文字・幅）を全ページに当てるCSS | — | 使われる: `templates/appearance.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/backtest.js` | バックテスト画面の動き | — | 使われる: `templates/backtest.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/backups.js` | DBの控え（バックアップ・戻す）画面の動き | — | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/change-alerts.js` | 変化アラートの設定画面の動き | — | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/feeds-editor.js` | RSSの登録・試す画面の動き | — | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/fibonacci.js` | フィボナッチ画面の動き | — | 使われる: `templates/fibonacci.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/fields-editor.js` | 抽出する項目の選択画面の動き | — | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/gen-art.js` | 見出しの背景の模様（自動生成） | — | 使われる: `templates/_header.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/health.js` | データの健康診断画面の動き | — | 使われる: `templates/health.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/error-help.js` | 取れなかったファイルの中身と代わりのファイルの表示（一括抽出・取れなかった項目で共通） | — | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/job-view.js` | 実行中ジョブの進み具合・ログの表示（各ページ共通） | — | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/compact.svg` | 外観設定の配置の見本図（詰める） | — | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/dashboard.svg` | 外観設定の配置の見本図（ダッシュボード） | — | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/focus.svg` | 外観設定の配置の見本図（集中） | — | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/left.svg` | 外観設定の配置の見本図（左） | — | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/right.svg` | 外観設定の配置の見本図（右） | — | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/layouts/top.svg` | 外観設定の配置の見本図（上） | — | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/manual-page.css` | 取扱説明書ページの見た目 | — | 使われる: `templates/manual.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/manual-page.js` | 取扱説明書ページの目次・文字の大きさ | — | 使われる: `templates/manual.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/news-ticker.css` | ニュースの流れる帯の見た目 | — | 使われる: `templates/_header.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/news-ticker.js` | ニュースの流れる帯（RSSを読んで流す） | — | 使われる: `templates/_header.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/operations-tools.js` | 運用ページの道具（取得プリセット・履歴・台帳） | — | 使われる: `templates/operations.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/operations.css` | 運用ページの見た目 | — | 使われる: `templates/operations.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/operations.js` | 運用ページの動き（取得状況・取り直し） | — | 使われる: `templates/operations.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/portal-tool.css` | 統合ポータルの各ツールの見た目 | — | — | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/preferences.js` | 設定画面の動き（入力・検証・保存） | — | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/screener.js` | スクリーナー画面の動き | — | 使われる: `templates/screener.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/settings-legacy.js` | 旧設定画面の動き（後方互換） | — | 使われる: `templates/settings.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/site-header.css` | 全ページ共通のヘッダーの見た目 | — | 使われる: `templates/_header.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/tradingview.css` | TradingView の取得内容の画面の見た目 | — | 使われる: `templates/tradingview.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/tradingview.js` | TradingView の取得内容の画面の動き | — | 使われる: `templates/tradingview.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/watch-log.js` | RSS見張りの記録画面の動き | — | 使われる: `templates/watch_log.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/watchlist.js` | ウォッチリスト画面の動き | — | 使われる: `templates/watchlist.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |
| `static/workspace-page.css` | 作業ページの見た目 | — | 使われる: `templates/workspace_page.html` | 画面が変わる。SCREEN_REFERENCE と USER_MANUAL も直す | 使用中 |

## setup/（7個）
| パス | 役割 | 主な処理（関数・クラス） | 関係（依存） | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `setup/git_bootstrap.ps1` | Gitの初回準備（Git導入.bat から） | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/git_save.ps1` | 変更をコミットしてGitHubへ送る（Git保存.bat から） | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/git_setup.ps1` | Gitの導入とリポジトリの用意（Git導入.bat から） | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/git_update.ps1` | GitHubの最新版を取り込む（Git更新.bat から） | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/launch.ps1` | 起動.bat の実体（PowerShell）。使えるPython(3.10〜3.14)を探し、無ければwinget導入を試み、.venvが壊れていれば作り直し、requirements-core.txt を入れて app.py を起動。-SetupOnly（setup.bat・start_all.bat から）は起動せず、足りないライブラリだけ入れて tools/launcher.py check で確かめる（記録 logs/setup_日時.log） | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/msg_no_python.txt` | Python が見つからないときに stop_all.bat・health_check.bat が出す案内（BATに日本語を書かないため別ファイル） | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |
| `setup/zip_update.ps1` | GitHubのZIPで最新版に更新する（Gitを使わない人向け。output・DB・settings.json は上書きしない） | — | — | 起動・終了の手順が変わる。USER_MANUAL と TROUBLESHOOTING も直す。BAT は英数字だけ・CRLF | 使用中 |

## docs/（40個）
| パス | 役割 | 主な処理（関数・クラス） | 関係（依存） | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `docs/API_REFERENCE.md` | API仕様書（第10章の写しと、ほかのツールとの約束） | — | — |  | 使用中 |
| `docs/ARCHITECTURE.md` | 全体構成（起動・終了・取得の流れ） | — | — |  | 使用中 |
| `docs/BACKUP_RESTORE.md` | DB・原本・設定の控えと戻し方 | — | — |  | 使用中 |
| `docs/CHANGELOG.md` | 変更履歴（Git の履歴から） | — | — |  | 使用中 |
| `docs/CHANGE_IMPACT.md` | 変更ごとの影響の記録 | — | — |  | 使用中 |
| `docs/CONFIGURATION.md` | 設定の一覧（core/settings.py・core/preferences.py から） | — | — |  | 使用中 |
| `docs/DATABASE.md` | DBの表と列（空のDBから数えたもの） | — | — |  | 使用中 |
| `docs/DECISIONS.md` | 設計判断の記録 | — | — |  | 使用中 |
| `docs/DEPENDENCIES.md` | 依存ライブラリと外のサービス | — | — |  | 使用中 |
| `docs/DEVELOPMENT.md` | 開発者向けの手順 | — | — |  | 使用中 |
| `docs/FAQ.md` | よくある質問 | — | — |  | 使用中 |
| `docs/FEATURES.md` | 実装済み機能とモードの一覧 | — | — |  | 使用中 |
| `docs/FILE_REFERENCE.md` | 全ファイルの役割と関係 | — | — |  | 使用中 |
| `docs/KNOWN_ISSUES.md` | 見つけたが直していない問題 | — | — |  | 使用中 |
| `docs/MIGRATIONS.md` | DBの列の足し方と今までの追加 | — | — |  | 使用中 |
| `docs/PROJECT_RULES.md` | 変更管理のルール（変えたら直す資料の表） | — | — |  | 使用中 |
| `docs/PROJECT_STATUS.md` | 現在の状況 | — | — |  | 使用中 |
| `docs/README.md` | 管理資料の入口 | — | — |  | 使用中 |
| `docs/RELEASE_CHECKLIST.md` | main に入れる前の確認 | — | — |  | 使用中 |
| `docs/RELEASE_NOTES.md` | リリース情報 | — | — |  | 使用中 |
| `docs/ROADMAP.md` | 今後の計画（確認できた構想と課題） | — | — |  | 使用中 |
| `docs/SCREEN_REFERENCE.md` | 画面の一覧とボタン | — | — |  | 使用中 |
| `docs/SECURITY.md` | 安全管理（秘密の値・合言葉・取得先への配慮） | — | — |  | 使用中 |
| `docs/SPECIFICATION.md` | 仕様の要約と索引（正はこの仕様書） | — | — |  | 使用中 |
| `docs/TECHNICAL_REFERENCE.md` | 技術資料（決まり・仕組み・環境変数） | — | — |  | 使用中 |
| `docs/TEST_REPORT.md` | テスト結果（PASS／FAIL／NOT TESTED／BLOCKED） | — | — |  | 使用中 |
| `docs/TODO.md` | 未完了事項 | — | — |  | 使用中 |
| `docs/TROUBLESHOOTING.md` | トラブル対応 | — | — |  | 使用中 |
| `docs/USER_MANUAL.md` | 利用者向けの要点（くわしくは README） | — | — |  | 使用中 |
| `docs/VERSION` | 版（core/version.py と同じ） | — | — |  | 使用中 |
| `docs/manual.html` | HTML版の取扱説明書。README.md から tools/build_manual.py で生成（手では編集しない） | — | — | 手で直さない（README.md から作る） | 生成物 |
| `docs/取得一覧.md` | モードごとの出力ファイル名・シート名・列と、日付の見分け方（抽出先台帳・コード・実際の出力から作成） | — | — |  | 使用中 |
| `docs/抽出先台帳_2026-12-11.csv` | 抽出先台帳（どこから何を取っているか）のCSV版。前の版（2026-12-11 に取った結果） | — | — | 画面の「抽出先台帳」は日付がいちばん新しい台帳を読む | 前の版 |
| `docs/抽出先台帳_2026-12-11.md` | 抽出先台帳の読み物版。前の版 | — | — |  | 前の版 |
| `docs/抽出先台帳_2026-12-15.csv` | 抽出先台帳のCSV版（2026-12-15 に利用者のパソコンで取った結果・622シート） | — | — | 画面の「抽出先台帳」（`core/srcledger.py`）が読む | 使用中 |
| `docs/抽出先台帳_2026-12-15.md` | 抽出先台帳の読み物版（2026-12-15） | — | — |  | 使用中 |
| `docs/抽出先台帳_追加確認_2026-12-15.csv` | 2026-12-15 に直したあとのコードで、7グループ（JPXのブラウザで描くページ・関連指数CSV・JPX指数値・JPXニュース・JSCC・取引所統計・地方取引所）を取り直した記録（252シート） | — | — | 画面の「抽出先台帳」は読まない（名前の形が違う） | 使用中 |
| `docs/抽出先台帳_追加確認_2026-12-15.md` | 上の読み物版（直すもの 0・整形版で解決・取得先のデータの形・異常ではない の内訳） | — | — |  | 使用中 |
| `docs/抽出先台帳_追加確認_2026-12-16.csv` | 2026-12-16 に列名を直したあとのコードで、こちら（開発の環境）から取れる24グループを取り直した記録（729シート）。株探・JPX銘柄詳細・TradingView は入っていない（取得一覧では 2026-12-15・2026-12-11 の台帳を使う） | — | `docs/取得一覧.md` を作るときに読む | 作り直したら取得一覧も作り直す | 使用中 |
| `docs/抽出先台帳_追加確認_2026-12-16.md` | 上の読み物版（直すもの・整形版で解決・取得先のデータの形・異常ではない の内訳） | — | — |  | 使用中 |

## tests/（104個）
| パス | 役割 | 主な処理（関数・クラス） | 関係（依存） | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `tests/conftest.py` | テスト全体の下敷き。本物の data/・output/ に書こうとしたら落とす。 | — | 使う: `core/cache.py`、`core/chunk.py`、`core/fields.py`、`core/jobs.py`、`core/store.py`、`core/lendstore.py`、`core/settings.py`、`core/shortpos.py`、`core/tne.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_audit_fixes.py` | 監査で挙がった事故を、実際の処理に通して起きないようにする。 | `FakeJob`、`TestMergeSuffix`、`TestPriceLimitAudit`、`TestTidyMaster`、`TestJptsSession`、`TestRenamedSheets`、`TestSameContent`、`TestInternalDate` ほか1 | 使う: `core/bulk.py`、`core/cache.py`、`core/merge.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_audit_kinds.py` | 抽出先台帳の「気になる点」の分け方（直すもの・整形版で解決・取得先のデータの形・異常ではない）。 | `test_取れなかったものは直すもの` ほか6 | 使う: `tools/audit_sources.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_audit_sources.py` | 全抽出先の棚卸しツール。 | `TestCheckNotation`、`TestCodeColumn`、`TestRefine`、`TestMeta`、`TestGroups`、`TestFillBlanks`、`TestRecorder`、`TestSiteAndFormat` ほか3 | 使う: `core/bulk.py`、`core/settings.py`、`tools/audit_sources.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_autoget.py` | 「更新されたら自動で抽出」の判断・状態・API（通信しない）。 | `test_更新されたときだけ取る`、`test_間隔と時間帯と休業日を守る`、`test_ほかの取得が動いていたら次の回に取る` ほか14 | 使う: `app.py`、`core/autoget.py`、`core/bulk.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_errorhelp.py` | 取れなかったファイルの中身・代わりのファイル・列と値の合う割合・記録のしかた・API（通信しない）。 | `test_error_shows_file_site_url_columns_and_alternative` ほか9 | 使う: `app.py`、`core/errorhelp.py`、`core/fetchresults.py`、`core/manifest.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_freshness.py` | 更新待ちの判断・15分ごとの取り直し・やめる条件（通信しない）。 | `test_retry_every_15_minutes_until_it_arrives_then_rebuild_merges`、`test_whole_flow_from_button_to_retry` ほか11 | 使う: `core/bulk.py`、`core/errorhelp.py`、`core/exporter.py`、`core/freshness.py`、`core/jobs.py`、`core/listbatch.py`、`core/runner.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_oddshape.py` | いつもと違う中身の見分け・取り直しを4回でやめること・見ないもの（通信しない）。 | `test_sudden_drop_and_recovery`、`test_gives_up_after_four_retries_and_accepts_the_new_shape` ほか10 | 使う: `core/bulk.py`、`core/freshness.py`、`core/listbatch.py`、`core/oddshape.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_marketday_and_outcome.py` | 何日の相場か・完了の判定・全銘柄の数・自動取得の記録（通信しない）。 | `TestMarketDate`、`TestJudge`、`TestJax403`、`TestBatch`、`TestCoverage`、`TestTriggerLog` ほか | 使う: `core/marketdate.py`、`core/outcome.py`、`core/triggerlog.py`、`core/runner.py` | テストを変えたら TEST_REPORT | 使用中 |
| `tests/test_batch_clock.py` | 一括抽出の合計経過時間（サイトが切り替わってもリセットしない）。 | `job`、`TestHhmmss`、`TestAddStep`、`TestBatchProgress`、`TestSnapshotAfterFinish`、`TestRunnerRecordsSteps` | 使う: `core/jobs.py`、`core/runner.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_batch_stop.py` | ストップ高・ストップ安予想専用の一括（batch_stop / batch_stop_pre）。 | `FakeJob`、`run_batch_capture`、`TestComposition`、`TestChildTickers`、`TestRun` | 使う: `core/bulk.py`、`core/runner.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_build_manual.py` | 取説の見出しの飛び先とページの中のリンク（KI-30）。GitHub と同じ名前か、飛び先の無いリンクが無いか、同じタブで開くか。読むだけ | `test_slug_is_the_same_as_github`、`test_every_in_page_link_has_a_target`、`test_readme_toc_links_are_in_the_manual` ほか5 | 使う: `tools/build_manual.py`、`app.py` | README を直して取説を作り直し忘れると落ちる | テスト |
| `tests/test_cache.py` | 原本キャッシュ（core/cache.py）。理念4を1.5秒ルールを触らずに効かせる部分。 | `raw`、`TestEnabled`、`TestMaxAge`、`TestFind`、`TestLoad`、`TestCounter` | 使う: `core/cache.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_catalog_merge.py` | クロール結果からJPX配布目録に足す道具（tools/catalog_merge.py）。 | `test_乱数フォルダと日付を同一視する`、`test_同じ種類だけ足し既存の説明を使う`、`test_既に目録にあるURLは足さない`、`test_説明にファイル名が入っている種類は新しい名前に置き換える`、`test_6桁の年月日を証券コードと取り違えない`、`test_目録に先の年の日付が無い` | 使う: `core/catalog.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_change_rules.py` | 改修の決まり（docs/PROJECT_RULES.md 6章・7章）と PR の雛形の欄がそろっていること（利用者の改修指示書03）。読むだけ | `test_pr_template_has_report_sections`、`test_pr_template_names_this_tools_promises`、`test_rules_cover_instruction_03` ほか2 | — | テストを変えたら TEST_REPORT | テスト |
| `tests/test_chunk.py` | 大量抽出の分割保存と「続きから」（core/chunk.py）。 | `FakeJob`、`place`、`TestSettings`、`TestFingerprint`、`TestResumeFile`、`TestSplitterResume`、`TestSplitterFlush` | 使う: `core/chunk.py`、`core/exporter.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_code_failures.py` | 銘柄ごとの取得失敗を失敗一覧と取得記録に残す・一時的なエラーを最後に1回だけ取り直す（KI-24）。 | `test_失敗はジョブと取得記録の両方に残る`、`test_JPX詳細は502の銘柄を最後に取り直す`、`test_アクセス制限で止めたら取り直さない` ほか13 | 使う: `core/bulk.py`、`core/chunk.py`、`core/jobs.py`、`core/jpxdetail.py`、`core/jpxquote.py`、`core/manifest.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_crawl_additions.py` | サイトのクロール結果（2026-12-11）で見つけた配布を取り込む。 | `TestFilesOnPageQuotes`、`TestJptsNotices`、`TestRegionalAdditions`、`TestNotAdded`、`TestCrawlDiff`、`test_ハイフン区切りの日付もかたちにまとめる` | 使う: `core/bulk.py`、`core/kabutaiw.py`、`core/manifest.py`、`tools/crawl_diff.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_custom_batch.py` | カスタム一括と、一括の見直し（2026-12-12）。 | `env`、`TestDefinition`、`TestRun`、`TestReview`、`test_チェックした順番の番号を出す`、`test_カスタム一括は画面の証券コードを子モードに渡す` | 使う: `app.py`、`core/acquisition_presets.py`、`core/jobs.py`、`core/runner.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_domestic_filter.py` | 銘柄一覧（jlist）が市場区分の書き方を変えても、内国株の選び方が変わらないこと（KI-32）。 | `test_domestic_is_same_after_jlist` ほか2 | 使う: `core/bulk.py`、`core/runner.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_docs_consistency.py` | 資料とプログラムの食い違いを見張る（docs/PROJECT_RULES.md 9章・利用者の改修指示書06）。読むだけ。Git が無いときはファイルの数の確認だけ飛ばす | `test_relative_links_resolve`、`test_mode_counts_match_code`、`test_every_mode_is_in_features`、`test_setting_counts_match_code`、`test_version_matches` ほか3 | 使う: `core/settings.py`、`core/version.py` | 資料の数や名前を変えたら、このテストが落ちる。資料を直す | テスト |
| `tests/test_edinet.py` | EDINET の書類一覧とコードリスト。 | `test_書類を種類ごとのシートに分け証券コードを付ける`、`test_キーはログにも取得記録にも原本の来歴にも残さない` ほか9 | 使う: `core/bulk.py`、`core/edinet.py`、`core/jobs.py`、`core/manifest.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_estat.py` | e-Stat の統計データ取得。 | `test_ページを送って名前を付ける`、`test_ページ数の上限で打ち切って記録に残す` ほか5 | 使う: `core/bulk.py`、`core/estat.py`、`core/jobs.py`、`core/manifest.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_ewave.py` | エリオット波動＋マーケットストラクチャの判定（core/ewave.py）。 | `bars`、`textbook_impulse`、`TestZigzag`、`TestDow`、`TestRatios`、`TestImpulseRules`、`TestTruncation`、`TestCorrective` ほか10 | 使う: `core/elliott.py`、`core/ewave.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_ewave_vs_pine.py` | Pine版との突き合わせ道具。 | `TestLoad`、`TestColumns`、`TestConfig`、`TestCompare`、`TestMain` | 使う: `tools/ewave_vs_pine.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_exdaily.py` | 福証・札証の日報の相場表、札証の月間相場表、SQ履歴の詰まった見出し、大きく離した字の見出し、札証の日報の索引でいちばん新しい日を選ぶこと（見本のPDFはテストの中で作る）。 | `test_日報の相場表を1銘柄1行で読む` ほか5 | 使う: `core/exdaily.py`、`core/pdflayout.py`、`core/bulk.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_exporter_limits.py` | Excelの行上限を超えたときに行を落とさないこと。 | `TestSplitRows`、`TestExportWritesEverything`、`TestManySheets` | 使う: `core/exporter.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_exstats_pdf.py` | 表が無いページは、中身をPDFで配っている。 | `job`、`TestFilesOnPage`、`TestExstatsFiles`、`TestExstatsPdf`、`TestPageNothing` | 使う: `core/bulk.py`、`core/manifest.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_feedfinder.py` | RSSの自動探索（core/feedfinder.py）。通信はすべて差し替える。 | `fake`、`TestOrganizations`、`TestCandidates`、`TestVerify`、`TestFindForSite`、`FakeJob`、`TestSweep`、`TestMode` | 使う: `core/bulk.py`、`core/feedfinder.py`、`core/preferences.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_feeds_recommended.py` | おすすめRSSと、JPX公式6本すべてを見ているかの確認。 | `client`、`TestJpxFeeds`、`TestRecommended`、`TestRdfFeeds`、`TestApi`、`TestDateFormats`、`TestCdataTitles`、`TestHostHeaders` | 使う: `app.py`、`core/preferences.py`、`core/watch.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_fetchresults.py` | 取れなかった項目の画面（core/fetchresults.py・/fetch-results）。 | `test_いまの状態はいちばん新しい記録で決める`、`test_古い記録と壊れたファイルは読まない`、`test_画面が開ける` | 使う: `app.py`、`core/fetchresults.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_fetchlock.py` | 取得は1度に1つ（別のプロセスを本当に動かす・通信しない）。 | — | 使う: `app.py`、`cli.py`、`core/fetchlock.py`、`core/jobs.py`、`core/runner.py` | — | 使用中 |
| `tests/test_fields.py` | 抽出する項目の選択（core/fields.py）。 | `TestPick`、`TestApplyFrames`、`TestCollectKeys`、`TestCatalog` | 使う: `core/fields.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_fields_api.py` | 抽出する項目と途中から再開のAPI（/api/fields・/api/resume）。 | `client`、`TestCleanFields`、`TestFieldsApi`、`TestResumeApi`、`TestIsolation` | 使う: `app.py`、`core/chunk.py`、`core/preferences.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_formats.py` | 原本の形式（PDF・xlsx・xls・CSV・JSON・HTML）での絞り込み。 | `job`、`TestFromText`、`TestCatalog`、`TestChosen`、`TestAllows`、`TestIncluded`、`TestDescribe`、`TestValidate` ほか14 | 使う: `app.py`、`core/bulk.py`、`core/formats.py`、`core/limitexpand.py`、`core/preferences.py`、`core/pricerange.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_git_scripts.py` | ダブルクリック用のGitスクリプトが壊れていないか。 | `TestFilesExist`、`TestSafety`、`TestExclusions`、`TestDocumented`、`TestUpdate`、`TestBootstrap`、`TestZipUpdate` | — | テストを変えたら TEST_REPORT | テスト |
| `tests/test_headers.py` | 崩れた見出しの組み直し（英訳の行・題の行・注記、4段の見出し、年が横に並ぶ表、1銘柄2行、切れ端の名前の数え方、整形版で前より悪くしないこと）。 | `test_英訳の行と題の行と注記を除いて2段の見出しをつなぐ` ほか18 | 使う: `core/headers.py`、`core/twolevel.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_hyperliquid.py` | Hyperliquid の公開API（全銘柄・見る銘柄・足・止めどころ）。 | `test_全銘柄と見る銘柄と足`、`test_アクセス制限で止める` ほか3 | 使う: `core/bulk.py`、`core/chunk.py`、`core/hyperliquid.py`、`core/jobs.py`、`core/manifest.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_isolation.py` | テストが本物の data/・output/・settings.json に書かないこと（KI-52）。pytest・unittest・直接の実行のどれでも。 | `TestIsolation` | 使う: `core/settings.py`、`core/store.py`、`core/jobs.py`、`core/jscc.py`、`core/fetchlock.py`、`core/tne.py` ほか | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jax_api.py` | JAXのサイトの裏で使われているAPI（銘柄一覧 デイ・ナイト／相場表一覧）。 | `TestListFrame`、`TestFetchLists`、`TestReportList` | 使う: `core/bulk.py`、`core/cache.py`、`core/jaxquote.py`、`core/jobs.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jax_recent_file.py` | JAXの日付入り配布ファイルのさかのぼり（bulk._jax_recent_file）。 | `test_無い日付は前の日へ進み_getを通す`、`test_403ならそこで止める`、`test_見つからなければNone` | 使う: `core/bulk.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jaxquote.py` | JAXの株式相場表（銘柄別の四本値）。 | `TestUrl`、`TestParseLine`、`TestUndouble`、`TestFrame`、`TestWiring`、`TestRealPdf` | 使う: `core/bulk.py`、`core/formats.py`、`core/jaxquote.py`、`core/settings.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jlist_search.py` | JPX上場銘柄一覧（jlist）の検索。 | `TestErrorMessage`、`TestMarketValues`、`TestPayload` | 使う: `core/bulk.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpx_pair_rows.py` | JPX「新規上場銘柄一覧」の1社2行を1社1行にそろえた版（IPO_1社1行）。元のシートと jpx_新規上場銘柄一覧 の列が変わらないことも固定する。 | `html`、`TestParse`、`run_jpx`、`TestFetch` | 使う: `core/bulk.py`、`core/jpxpairrows.py`、`core/jpxsources.py`、`core/twolevel.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpx_merge_tags.py` | JPXマスターの列名の頭がぶつかって値が消える件（KI-16）。 | `test_頭12文字が同じ表も値が消えない` ほか3 | 使う: `core/bulk.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpxdetail.py` | JPX 上場会社詳細モジュールのユニットテスト。 | `TestDetailPageParser`、`TestSearchResultParser`、`TestCanonCode`、`TestClean`、`TestFetchJpxdetail`、`TestRegistration`、`TestSaveRawSignature`、`TestRealDetailPage` ほか1 | 使う: `core/bulk.py`、`core/jpxdetail.py`、`core/settings.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpxdetail_columns.py` | JPX銘柄詳細の表の列の並び（どの冊でも同じ並び・月の入った株式数の写し・知らない項目を捨てない・分割の冊）。 | `test_種類の違う冊でも列の並びが同じ`、`test_月の入った株式数は決めた列へ写して時点を書く`、`test_分割の冊にも同じ並びで書く` ほか9 | 使う: `core/chunk.py`、`core/jpxdetail.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpxquote.py` | JPX株価情報（quote.jpx.co.jp の公式JSON）の取得・解析を固定する。 | `make_job`、`run`、`TestNotice`、`TestThrottle`、`TestRequest`、`TestQuoteSheet`、`TestHistorySheet`、`TestIndexSheet` ほか4 | 使う: `core/bulk.py`、`core/jpxquote.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jquote_detail.py` | JPXクオート詳細を公式JSONから取る（KI-03）。 | `test_公式JSONから値が入る` ほか2 | 使う: `core/bulk.py`、`core/jquote.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpxregs.py` | lexis-asone JPX 諸規則モジュールのユニットテスト。 | `TestRuleLinkExtractor`、`TestSubpageLinkExtractor`、`TestClassifyRule`、`TestFetchJpxRegs`、`TestBulkRegistration` | 使う: `core/bulk.py`、`core/jpxregs.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jpxrules.py` | JPX 規則改正モジュールのユニットテスト。 | `TestPdfLinkExtractor`、`TestClassifyPdf`、`TestTabPages`、`TestFetchJpxRules`、`TestBulkRegistration` | 使う: `core/bulk.py`、`core/jpxrules.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jscc.py` | JSCC モジュールのユニットテスト。 | `TestLinkExtractor`、`TestSortLinks`、`TestPages`、`TestWatchJscc`、`TestFetchJscc`、`TestBulkRegistration` | 使う: `core/bulk.py`、`core/jscc.py`、`core/settings.py`、`core/watch.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_jscc_sections.py` | JSCCの統計Excel（区分ごとの2段見出し）をほどく・表紙の文書を表にしない。 | `test_区分ごとの2段見出しを1枚にする` ほか2 | 使う: `core/jscc.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_kabutaiw.py` | 株券等貸借取引状況（週間）の取得（core/kabutaiw.py）。通信は差し替える。 | `make_xlsx`、`TestParseIndex`、`TestSheetName`、`TestTidy`、`TestWeeks`、`FakeJob`、`net`、`TestFetch` ほか5 | 使う: `core/bulk.py`、`core/cache.py`、`core/formats.py`、`core/jpxsources.py`、`core/kabutaiw.py`、`core/preferences.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_kabutan_layout.py` | 株探の表で列がずれないこと（2026-12-12 利用者のPCでの実行結果から）。 | `TestPts`、`TestDynamic`、`TestTidyName` | 使う: `core/bulk.py`、`core/twolevel.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_kabutan_refused.py` | 株探に断られたら（403・405・429）、残りの表を取りに行かずに止まること。 | `run`、`test_最初に断られたら1回で止まる`、`test_取れた分は残し_一部だけになる`、`test_待ち直しで断られたら止まる` ほか | 使う: `core/bulk.py`、`core/manifest.py`、`core/outcome.py`、`core/jobs.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_kabutan_warn.py` | 株探の株価注意報（/warning/?mode=X・kabutan_warn モード）。 | `page`、`test_トップのリンクから名前を取る`、`test_題とシート名`、`test_トップにある種類を全部取る`、`test_設定で種類を絞る`、`test_断られたらそこで止める`、`test_モードとして登録されている` | 使う: `core/bulk.py`、`core/jobs.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_launcher.py` | 起動・終了・点検の部品（ライブラリの判定・ログの回し方・管理情報・/api/shutdown・BATの形）。 | `TestRequirements`、`TestLogs`、`TestRunfile`、`client`、`TestShutdownApi`、`TestBusy`、`TestFixedNameErrors`、`TestScripts` ほか1 | 使う: `app.py`、`core/consolelog.py`、`core/health.py`、`core/jobs.py`、`core/runfile.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_launcher_e2e.py` | 本体を一時フォルダで本当に起動して、起動・二重起動・点検・終了・取得中の終了・ポート使用中・起動失敗・子プロセスの片付け・同時2回・別フォルダを確かめる。 | `Site`、`make_site`、`test_一巡`、`test_取得中は聞いてから保存を待って止める`、`test_ポートを別のソフトが使っている`、`test_読み込みで落ちたら原因を見せる`、`test_起動直後に落ちたら知らせる`、`test_ウィンドウを閉じた後` ほか3 | — | テストを変えたら TEST_REPORT | テスト |
| `tests/test_lei.py` | JPX-LEI 全件ファイルの読み取りと差分（tools/lei_import.py）。 | `record`、`write`、`new_file`、`old_file`、`TestParse`、`TestDiff`、`TestDocumented` | 使う: `tools/lei_import.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_limitexpand.py` | 制限値幅の拡大（2営業日連続の判定）。 | `biz`、`frame`、`TestSide`、`TestExpandedAgainstOfficialNotices`、`TestReadDay`、`TestStreaks`、`TestJudge`、`TestRules` ほか1 | 使う: `core/limitexpand.py`、`core/pricerange.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_listbatch.py` | 一覧の8つの一括モードと、JPX株価情報だけで JPXクオート詳細 と同じ値がそろうこと。 | `test_ボタンは8つでどれもまとめを最後に作る`、`test_一括は一覧の取得先を全部含む`、`test_項目名は実在するものだけで夕方と翌朝を合わせると全部になる` ほか7 | 使う: `app.py`、`core/bulk.py`、`core/jobs.py`、`core/jpxquote.py`、`core/jquote.py`、`core/listbatch.py`、`core/runner.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_log_fixes_20261212.py` | 2026-12-12 の実行ログで見つかった個別の失敗。 | `test_JSCC定量開示は表のあるページを読む`、`test_JSCC定量開示が空でも例外で落ちない`、`test_規則改正のタブは東証ページのリンクから拾う`、`test_立会外の月次は複数引数のdoSubmitも読む`、`test_見出しだけのCSVは該当なしで同じ中身の警告も出さない`、`test_土日のTDnetは前営業日から見る`、`test_整形のログは1行にまとめる`、`test_openpyxlの印刷範囲の警告は出さない` | 使う: `core/bulk.py`、`core/jpxreference.py`、`core/jpxrules.py`、`core/jpxsources.py`、`core/tdnet.py`、`core/twolevel.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_manifest_results.py` | 取れなかったものを記録に残す。 | `job`、`rec`、`TestRecordResult`、`TestNoFileDetection`、`TestFetchPageRecorded`、`TestJaxQuoteFailure` | 使う: `core/bulk.py`、`core/jaxquote.py`、`core/manifest.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_market_regressions.py` | 市場データの取り込みとJPXの日付のテスト（通信しない） | `MarketRegressions` | 使う: `core/dow.py`、`core/fibo.py`、`core/jpx_limit_news.py`、`core/market225.py`、`core/store.py`、`core/utils.py`、`core/watch.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_merge_review_20261212.py` | まとめ（横結合・時系列・信用残・PTS）の見直し（2026-12-12）。 | `db`、`TestLatestFiles`、`TestFrames`、`TestSources` | 使う: `core/bulk.py`、`core/lendstore.py`、`core/merge.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_nakayoshi_contract.py` | 仲良し君（ストップ高安予想ツール）との約束を固定する。 | `TestSheetNames`、`TestFileShapes`、`TestColumns`、`TestManifest`、`TestTidySheetsAreAdditive` | 使う: `core/bulk.py`、`core/exporter.py`、`core/jaxquote.py`、`core/jpxsources.py`、`core/limitexpand.py`、`core/manifest.py`、`core/settings.py`、`core/twolevel.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_normalize.py` | 表記ゆれの吸収（core/normalize.py）と、それを使った直しの固定。 | `TestSession`、`TestSector`、`TestOhlc`、`TestCode`、`TestLimitClassify`、`TestToNum`、`TestFileStem`、`TestCodeColumns` ほか1 | 使う: `core/exporter.py`、`core/normalize.py`、`core/settings.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_odx_report.py` | ODX日報を全シート読む。 | `book`、`TestOdxSheets`、`TestFetchOdx`、`TestRealReport` | 使う: `core/bulk.py`、`core/settings.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_operations.py` | 運用ページの流れのテスト（一時DB） | `OperationsTest` | 使う: `app.py`、`core/market225.py`、`core/operations.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_operations_browser.py` | 運用ページをブラウザで動かすテスト | `OperationsBrowserTest` | 使う: `app.py`、`core/market225.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_operations_tools.py` | 取得プリセット・履歴・台帳・Excel出力のテスト | `OperationsToolsTest` | 使う: `app.py`、`core/acquisition_presets.py`、`core/market225.py`、`core/operations_history.py`、`core/settings.py`、`core/store.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_pdf_progress.py` | PDF解析中の進捗表示。 | `fake_job`、`info`、`TestPdfProgress`、`TestExtractTextLines`、`TestParsePdfBest`、`test_実物` | 使う: `core/bulk.py`、`core/jaxquote.py`、`core/pdfparse.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_pdflayout.py` | PDFの統計表を文字の位置から読む（見出し・まとめ見出し・単位・▲・日付の範囲・文書の見分け・構成銘柄の並べ直し・旧/新の列）。 | `test_見出しから列名を付ける` ほか8 | 使う: `core/pdflayout.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_preferences.py` | 設定画面（単独・ポータル・旧データ・フィボナッチ）のテスト | `PreferencesTest` | 使う: `app.py`、`core/jobs.py`、`core/jpxreference.py`、`core/preferences.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_progress_display.py` | PowerShell と画面の「進み具合」がずれないこと（2026-12-12 の実行ログ）。 | `TestProgress`、`TestActivity`、`TestSettle`、`TestJpxStops` | 使う: `core/bulk.py`、`core/jobs.py`、`core/runner.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_raw_reuse_newest.py` | 原本の再利用でその日のいちばん新しい版を読む・同じ中身の版を増やさない・JPX株価情報と JPX クオート詳細は原本を読んだだけの銘柄では待たない（KI-34・KI-35）。一覧 大引け（`batch_list_close`）のあとに動かす JPX株価情報も確かめる。 | `TestCacheNewest`、`TestSaveRawSameVersion`、`TestNoIdleWait` ほか2 | 使う: `core/bulk.py`、`core/cache.py`、`core/jobs.py`、`core/jpxquote.py`、`core/jquote.py`、`core/runner.py`、`core/settings.py`、`core/store.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_reuse_resume.py` | 原本の再利用・分割保存・続きからを、実際の抽出ループの中で確かめる。 | `make_job`、`run`、`text`、`rawdir`、`TestReuseRaw`、`TestResume`、`TestChunkInLoop`、`TestFieldsInLoop` | 使う: `core/bulk.py`、`core/cache.py`、`core/chunk.py`、`core/exporter.py`、`core/jpxquote.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_result_json.py` | 結果の1行（--result-json）と、取得記録の版・sha256（通信しない）。 | — | 使う: `cli.py`、`core/manifest.py`、`core/runner.py`、`core/version.py` | — | 使用中 |
| `tests/test_yminute.py` | Yahoo 1分足と cli.py minute（通信しない）。 | — | 使う: `cli.py`、`core/yminute.py`、`core/ychart.py` | — | 使用中 |
| `tests/test_tradingview.py` | TradingView の株（列の並び・相場日・貯める日付）と為替（ペアの読み方・配信元の選び方・失敗の記録）。通信しない。 | — | 使う: `core/tvscan.py`、`core/tvfx.py`、`core/bulk.py`、`core/jobs.py`、`core/manifest.py`、`core/store.py` | — | 使用中 |
| `tests/test_tvquote.py` | 当日の4本値を TradingView で先に取る（足りない銘柄だけ JPX・列の順番・使わない条件・週1回の全銘柄） |
| `tests/test_tvall.py` | TradingView 全ジャンル（選び方・取り方・zip・画面の保存）。通信しない。 | — | 使う: `core/tvall.py`、`core/tvscan.py`、`core/exporter.py`、`core/manifest.py`、`app.py` | — | 使用中 |
| `tests/test_runticket.py` | 統合運転の札がある間、予約の取得を見送る（通信しない）。 | — | 使う: `app.py`、`cli.py`、`core/runticket.py`、`core/triggerlog.py` | — | 使用中 |
| `tests/test_stop_plan_button.py` | 「仲良し君用の自動取得を入れる」と、朝の予定を 8:15 まで追いかける動き（通信しない）。 | — | 使う: `app.py`、`core/scheduler.py`、`core/settings.py`、`core/triggerlog.py` | — | 使用中 |
| `tests/test_scheduler.py` | 自動トリガーと銘柄マスター月次更新の判断（core/scheduler.py）。 | `biz`、`due`、`TestParseHhmm`、`TestDueTriggers`、`TestDueMonthly`、`TestPruneFired`、`TestNextRunAt` | 使う: `core/scheduler.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_short_positions.py` | 空売り残高（JPX 公衆縦覧・日次 YYYYMMDD_Short_Positions.xls）の読み方。 | `TestParse`、`TestTarget`、`TestMergeKeepsRows`、`TestSapporoPages`、`TestShortPosDaySummary`、`TestArbitrage` | 使う: `core/bulk.py`、`core/jpxsources.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_short_selling_pdf.py` | JPX 空売り集計（日次）のPDF（実物 2026/12/11 分）。 | `test_市場全体は1行`、`test_業種別は34行`、`test_取得先` | 使う: `core/jpxsources.py`、`core/pdfparse.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_shortpos.py` | 空売り残高の積み上げ（core/shortpos.py）と、さかのぼり取得（tools/shortpos_backfill.py）。 | `rep`、`con`、`test_機関ごとに最新の報告を使う`、`test_0点5割れの報告で数えなくなる`、`test_委託者や信託財産が違えば別の残高`、`test_同じファイルは二度読まない印が付く`、`test_ある日時点の総量`、`test_日々の取得から積み上げる` ほか1 | 使う: `core/shortpos.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_site_crawl.py` | サイト巡回の道具（tools/site_crawl.py）。通信の代わりに作り物のサイトを渡して確かめる。 | `site`、`crawl`、`by_url`、`test_ページとファイルと外部リンクを分けて記録する`、`test_同じホストには1点5秒以上あける`、`test_403で巡回を止める`、`test_robotsで禁止されたURLは開かない`、`test_robots自体が403ならサイトごと巡回しない` ほか8 | — | テストを変えたら TEST_REPORT | テスト |
| `tests/test_skip_no_wait.py` | 取得済みで飛ばした銘柄（ページを開かなかった銘柄）では待たない・休まない・作り直さない。アクセスした銘柄・失敗した銘柄は今までどおり待つ（KI-33）。 | `FakeSession`、`test_飛ばしただけの銘柄は待たない・休まない・作り直さない` ほか10 | 使う: `core/browser.py`、`core/jobs.py`、`core/runner.py`、`core/scrapers.py`、`core/store.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_srcledger.py` | 抽出先台帳の画面（/source-ledger）。 | `write`、`TestLoad`、`TestHeaderState`、`TestEmbed`、`TestCsv`、`TestPage` | 使う: `app.py`、`core/srcledger.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_ssrf_guard.py` | 任意URL取得のSSRF対策（_is_public_ip）を固定する。 | `TestAllowed`、`TestBlocked`、`TestEmbeddedIPv4` | 使う: `core/bulk.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_stop_pipeline.py` | ストップ高安予想へのつなぎ（取得記録・時刻ごとのモード・Japannext の待ち・TDnet の期間）。 | `biz`、`FakeJob`、`out_dir`、`test_manifest_lists_raw_parsed_and_export`、`test_child_job_does_not_open_its_own_record`、`test_nothing_is_recorded_without_a_job`、`test_manifest_can_be_turned_off`、`test_run_job_writes_manifest_for_batch` ほか9 | 使う: `core/bulk.py`、`core/exporter.py`、`core/jobs.py`、`core/manifest.py`、`core/preferences.py`、`core/runner.py`、`core/scheduler.py`、`core/settings.py` ほか | テストを変えたら TEST_REPORT | テスト |
| `tests/test_taisyaku_crawl.py` | 日証金（taisyaku.jp）のクロール結果で分かったこと。 | `TestHeaderNeedsWidth`、`TestTaisyakuNews`、`TestSplitTally` | 使う: `core/bulk.py`、`core/manifest.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_tdnet.py` | TDnet モジュールのユニットテスト。 | `TestTdnetParser`、`TestFetchTdnet`、`TestRealListPage`、`TestEndpoint`、`TestBulkRegistration` | 使う: `core/bulk.py`、`core/settings.py`、`core/tdnet.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_ticksize.py` | 呼値の単位と、ストップ値段の丸め。 | `TestTable`、`TestRounding`、`TestSegments`、`TestAgainstOfficialNotices`、`TestJudgeWiring` | 使う: `core/limitexpand.py`、`core/pricerange.py`、`core/ticksize.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_tne.py` | 受け渡しフォルダ T_N_E（場所・セット・原本と加工への写し）。 | `test_setup_makes_folders_and_keeps_existing`、`test_default_root_is_desktop`、`test_no_tne_folder_means_no_copy`、`test_mirror_raw_to_original_and_export_to_processed`、`test_same_name_different_content_is_kept_side_by_side` | 使う: `core/manifest.py`、`core/tne.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_twolevel.py` | 2段見出しをほどく。 | `TestCleanLabel`、`TestFindHeaderRows`、`TestBuildNames`、`TestUnfold`、`TestTidyName`、`TestAddTidySheet`、`TestToNumber`、`TestIsCodeColumn` ほか6 | 使う: `core/bulk.py`、`core/twolevel.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_usable_tables.py` | HTMLの表の選び方（1行の日・メニューの並び）、JPXお知らせの索引、名証月報の年月の行。 | `test_1行だけの日は見出しのある1行の表を使う` ほか7 | 使う: `core/bulk.py`、`core/pdfparse.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_version.py` | 版の表示（core/version.py）。 | `TestBuildInfo`、`TestStaleHint`、`TestBanner`、`TestRunningInstance`、`TestAlreadyRunningMessage`、`TestApi` | 使う: `app.py`、`core/version.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_watch_rules.py` | RSS見張り（core/watch.py）の回帰防止。 | `feed`、`TestFeedList`、`TestParse`、`TestRules`、`TestFeedRules`、`TestCheckFeeds`、`TestStop`、`TestEntryKey` ほか1 | 使う: `core/watch.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_weekly_trigger.py` | 週次トリガー（曜日を決めて週1回）の判定。 | `biz`、`ok`、`TestParse`、`TestFire`、`TestHoliday`、`TestSkipReasons`、`TestNextRun`、`TestSettings` ほか1 | 使う: `core/preferences.py`、`core/scheduler.py`、`core/settings.py` | テストを変えたら TEST_REPORT | テスト |
| `tests/test_xls_and_lending.py` | 旧Excel（.xls）の読み込みと、日証協の貸借アーカイブの積み方。 | `no_pandas_xls`、`TestReadExcel`、`TestLendStore`、`TestArchives`、`test_pdのread_excelを直接使うのは新形式だけの所に限る` | 使う: `core/bulk.py`、`core/cache.py`、`core/kabutaiw.py`、`core/lendstore.py`、`core/utils.py` | テストを変えたら TEST_REPORT | テスト |

## tests/fixtures/（16個）
| パス | 役割 | 主な処理（関数・クラス） | 関係（依存） | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `tests/fixtures/hyperliquid_meta_xyz.json` | Hyperliquid の xyz の全銘柄の応答（2026-12-17 に実際の API から取った4銘柄ぶん）。 | — | 使われる: `tests/test_hyperliquid.py` | 応答の形が変わったら取り直す | テスト |
| `tests/fixtures/jpx_arbitrage_261209.xls` | テスト用の実物：JPX裁定取引（日次）の .xls | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_detail_1301.html` | テスト用の実物：JPX銘柄詳細ページ（1301） | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_jlist_no_criteria_error.html` | テスト用の実物：上場銘柄検索の「条件なし」エラー | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_new_listing_20261213.html` | テスト用の実物：JPX新規上場銘柄一覧の表（2026-12-13 保存。先頭6社） | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_quote_1301.json` | テスト用の実物：JPX株価情報のJSON（1301） | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_result_list.html` | テスト用の実物：上場銘柄検索の結果一覧 | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_search_form.html` | テスト用の実物：上場銘柄検索のフォーム | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_short_selling_261211-g.pdf` | テスト用の実物：空売り集計（業種別）PDF | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_short_selling_261211-m.pdf` | テスト用の実物：空売り集計（日次）PDF | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jpx_simple_search_form.html` | テスト用の実物：上場銘柄の簡易検索フォーム | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jscc_fmi_pdf2.html` | テスト用の実物：JSCC定量開示のページ | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/jsda_kabutaiw_index.html` | テスト用の実物：日証協 株券等貸借（週間）の一覧ページ | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/stat_table_sample.pdf` | テスト用の見本：月報に似た統計表のPDF（こちらで作ったもの。実物ではない） | — | — | テストを変えたら TEST_REPORT | テスト用の見本 |
| `tests/fixtures/tdnet_list_001_20261208.html` | テスト用の実物：TDnetの一覧ページ | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |
| `tests/fixtures/tdnet_main_00.html` | テスト用の実物：TDnetの入口ページ | — | — | テストを変えたら TEST_REPORT | テスト用の実物 |

## そのほか（data/・output/・logs/ の置き場など）（6個）
| パス | 役割 | 主な処理（関数・クラス） | 関係（依存） | 変更時の注意 | 状態 |
|---|---|---|---|---|---|
| `data/.gitkeep` | 空フォルダを残すための空ファイル | — | — |  | 空フォルダを残すための空ファイル |
| `data/raw/jscc/2026Q3_j.xlsx` | JSCC統計の見本（テストで使う実物） | — | — |  | テスト用の実物 |
| `data/raw/jscc/irs_toukei_getuji_202611.xlsx` | JSCC統計の見本（テストで使う実物） | — | — |  | テスト用の実物 |
| `data/stocks_seed.xlsx` | JPXの上場銘柄一覧。初めて起動したとき自動で取り込む | — | — |  | 使用中 |
| `logs/.gitkeep` | start_all.bat などの記録の置き場（中身は Git に載らない。4-2） | — | — |  | 空フォルダを残すための空ファイル |
| `output/.gitkeep` | 空フォルダを残すための空ファイル | — | — |  | 空フォルダを残すための空ファイル |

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

