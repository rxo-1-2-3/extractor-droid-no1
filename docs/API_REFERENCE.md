# API仕様書（API_REFERENCE）

> 基準: main `f9b8a62`（2026-12-13 時点）。この資料は、コードと SPEC_PROMPT.md から機械的に作った一覧です。


本体（`app.py`、Flask）の口は **150本**。すべて `http://127.0.0.1:5000`（この端末だけ）で受ける。認証は無い（理念：ローカル専用）。


- 返事は JSON（画面は HTML）。失敗は `{"error": "…"}` と 4xx。

- 取得を始める口（`/api/start` など）は、別の取得が動いていれば 409。

- `/api/shutdown` だけは合言葉（`run/server.json` の token を `X-EDN1-Token` に入れる）が要る。stop_all.bat が使う。

- 一覧の正は SPEC_PROMPT.md 第10章（`tools/factcheck.py` がコードと照合する）。下はその写し。


| パス | 方法 | 送るもの | 返るもの |
|---|---|---|---|
| `/` | GET | なし | 画面（10機能統合ポータル suite.html） |
| `/manual` | GET | なし | 取扱説明書（docs/manual.html を表示。ヘッダの📖取説ボタンから開く。未生成なら404で生成方法を案内） |
| `/extract` | GET | なし | フル一括抽出UI（モード選択＋項目チェック＋実行。旧メイン index.html。`?embed=1`でポータル埋め込み時に重複ヘッダ/JPXバーを隠す） |
| `/catalog-dl` | GET | なし | 日付指定DLの動的アニメ版（catalog_dl.html。ポータルのカタログタブに埋め込み） |
| `/sources-dl` | GET | なし | データソース一覧の動的アニメ版（sources_dl.html。ポータルのSourcesタブに埋め込み） |
| `/convert-dl` | GET | なし | PDF解析投入の動的アニメ版（convert_dl.html。ポータルのConvertタブに埋め込み） |
| `/combine-dl` | GET | なし | シート結合の動的アニメ版（combine_dl.html。ポータルのCombineタブに埋め込み） |
| `/viz-dl` | GET | なし | 自動グラフの動的アニメ版（viz_dl.html。ポータルのVizタブに埋め込み） |
| `/ml-dl` | GET | なし | ホワイトボックスAutoMLの動的アニメ版（ml_dl.html。ポータルのMLタブに埋め込み） |
| `/assoc-dl` | GET | なし | 3色アソシエーションの動的アニメ版（assoc_dl.html。ポータルのAssocタブに埋め込み） |
| `/ledger-dl` | GET | なし | 予想台帳の動的アニメ版（ledger_dl.html。ポータルの台帳タブに埋め込み） |
| `/sources` | GET | なし | データソース一覧ページ（サイト名・取得できる情報・その場で取得） |
| `/catalog` | GET | なし | 日付指定ダウンロードのページ（日付・種類を選んで実在ファイルを直DL） |
| `/convert` | GET | なし | PDF解析投入のページ（PDFを入れると自動で表→xlsxに変換） |
| `/viz` | GET | なし | 自動グラフ（ダッシュボード生成）のページ |
| `/assoc` | GET | なし | 3色アソシエーションのページ |
| `/ml` | GET | なし | ホワイトボックスAutoMLのページ |
| `/combine` | GET | なし | シート結合のページ（複数ファイルを1冊にまとめる） |
| `/ledger` | GET | なし | 予想台帳のページ（ストップ高/安予想の的中率・損益・理由・使った関数/シートを見返す） |
| `/api/parse-file` | POST | ファイル（A列に証券コード） | `{tickers, count}` |
| `/api/start` | POST | `{mode, tickers, options}` | `{job_id, count}`。実行中なら 409（コマンドなど、ほかのプロセスが取得中のときも。そのとき `job_id` は null） |
| `/api/trigger` | POST | `{ts, dataset, email, nonce, device, sig}`（member_front/Apps Scriptから。HMAC署名） | `{ok, job_id, accepted, dataset}`。検証失敗は 400/403/409/429。データセット→実モード対応は `core/remote.py` のみが保持・結果はGoogle保存(gsave)でバックグラウンド起動・全経路を`audit`へ記録 |
| `/api/audit` | GET | `?limit=`（既定200・最大1000） | `{rows:[...]}` 遠隔トリガーの実行履歴（誰・端末・IP・時刻・結果）。S2導入後は管理者限定 |
| `/api/autoget` | POST | `{"enabled": true/false, "codes": ["7203", ...], "cancel_pending": true}`（どれも省略できる） | 「更新されたら自動で抽出」の入り切りと、使う銘柄を保存する。`cancel_pending` で更新待ちの取り直しを全部やめる。返るのは status と同じ形。コードの形をしていないものは捨てる。`enabled` が true・false でなければ 400 |
| `/api/autoget/status` | GET | なし | 「更新されたら自動で抽出」の今の状態。`{enabled, codes(件数), heavy_codes, watches:[{label, windows, checked_at, ran_at, result}], times:[{time, label, ran_at, result}], retry_enabled, retry_min, pending:[{button, site, sheet, why, tries, last_at, next_at}]}`（pending は更新待ち）。通信しない |
| `/api/status/<job_id>` | GET | なし | 進み具合 |
| `/api/stop/<job_id>` | POST | なし | `{ok: true}` |
| `/api/shutdown` | POST | ヘッダ `X-EDN1-Token`（run/server.json の合言葉）、`{stop_jobs}` | 本体を安全に止める（stop_all.bat から）。合言葉が違えば 403。取得中で stop_jobs が無ければ 409 と `jobs`。受け付けたら 202。以後は新しい取得を始めず（POSTは503）、取得の保存と取得記録の書き出しが済んでから本体が自分で終わる |
| `/api/retry-failed/<job_id>` | POST | なし | 失敗分だけの新しいジョブ |
| `/api/download/<job_id>` | GET | なし | 出力ファイル |
| `/api/jobs` | GET | なし | 直近20件の履歴 |
| `/api/db/summary` | GET | なし | データベースの件数など |
| `/api/db/export` | POST | `{what, format, tickers, start_date, end_date}` | DBから書き出し（ネット不要） |
| `/api/db/import` | POST | ファイル（csv/xlsx/db）、`policy`＝skip か overwrite | 取り込んだ件数・期間 |
| `/api/db/coverage` | GET | `?table=margins&tickers=` | 銘柄ごとに何日から何日まで持っているか |
| `/api/stocks/import` | POST | 銘柄一覧ファイル | 取り込んだ件数 |
| `/api/stocks/search` | GET | `?q=トヨタ` | 名前・コードで検索（最大50件） |
| `/api/stocks/facets` | GET | なし | 絞り込みの選択肢と件数 |
| `/api/stocks/all` | GET | `?market=&sector33=&sector17=&scale=&domestic=1` | 条件に合う銘柄 |
| `/api/settings` | GET | なし | 現在の設定 |
| `/api/settings` | POST | 設定 | 保存後の設定（`sleep_min` は1.5未満にならない） |
| `/api/fetch-url` | POST | `{url}` | 任意URLを1回GETし表に整形（JSON/CSV/HTML自動判別）。プレビュー＋CSV保存 |
| `/api/out/<path:name>` | GET | なし | `/api/fetch-url` が保存したCSVをダウンロード |
| `/api/out-zip` | POST | `{names:[...]}` | output内の複数ファイルを1つのZIPにまとめてダウンロード（PDF一括変換用） |
| `/api/catalog/categories` | GET | なし | JPX配布ファイルの分類（なんのデータか）一覧と件数 |
| `/api/catalog/search` | GET | `?from=&to=&q=&cats=&construct=` | 条件に合う実在ファイルの件数・分類別内訳・先頭プレビュー（通信なしの下見） |
| `/api/convert-pdf` | POST | PDFファイル | 自動解析してxlsx化。シート一覧・先頭100行プレビュー・組み立てログ・保存名 |
| `/api/alert/test` | POST | なし | 設定したWebhookへテスト通知を送る（疎通確認） |
| `/api/outputs` | GET | なし | output内の表ファイル(xlsx/csv/parquet)一覧（viz/mlの選択用） |
| `/api/viz` | POST | `{name}` か ファイル | 表からルールベースで自動ダッシュボードHTMLを生成 |
| `/api/assoc/dims` | GET | なし | 3色連想の各フィールド値と件数 |
| `/api/assoc/eval` | POST | `{selections}` | 選択に対する各値のGreen/White/Grey状態と非関連銘柄 |
| `/api/columns` | GET | `?name=` | 出力ファイルの列名一覧（目的変数選択用） |
| `/api/ml/run` | POST | `{name,target,task}` | 最適モデル探索。指標・特徴量重要度・モデル保存名 |
| `/api/combine-sheets` | POST | ファイル複数＋`names`（output選択） | 各ファイルを別シートタブにした1つのxlsxを生成。複数シートのファイルは「名前_シート名」で分割 |
| `/api/ledger/load` | POST | 予想台帳xlsx（file）か `{name}`（output選択） | 1銘柄＝1行のレコードと、日次の的中率・損益（前日終値×騰落率×100株）を返す。ネット通信なし |
| `/api/ledger/prefill` | POST | 予想台帳xlsx（file）か `{name}`（output選択） | 予想を立てる時点の自動補完。**前日終値**（空欄の行だけ）をローカルDBの日足（`prices`）から埋め、空欄だけ埋めた「_自動入力済」xlsxを output に保存（元ファイルは不変）。PTS・PTS騰落率・PTS区分はDBに持たないため埋められない（抽出直後の値のみ。候補抽出 `/api/candidates/pick` ならPTSも含めて自動で埋まる）。予想ストップ値段は空欄のままでよい（判定時に標準の値幅制限で自動計算）。`{file, summary, items, items_total}`。ネット通信なし |
| `/api/ledger/judge` | POST | 予想台帳xlsx（file）か `{name}`（output選択）＋**stq**（JPX日報の相場表PDF。複数可・任意） | 4本値で的中・騰落率・結果を判定し、空欄だけ埋めた「_判定済」xlsxを output に保存（元ファイルは不変・記入済みは検算）。`{file, summary, items, stq}`。**stqを渡すとそちらを優先**し、日付の合う行だけに使う（別の日の値は使わない）。stqに無い銘柄・日付はDBの日足に回る。15:45前に取得した日足は使わない。ネット通信なし |
| `/api/candidates/pick` | POST | 抽出xlsx（file）か `{name}`、JAX夜間リスト（night／`night_name`・任意）＋`{near, value_min, back_tol, top_n, target_date}` | 翌営業日のS高/S安候補（`pick_up`/`pick_down`）。v3の①②④のみ判定し、ssr・PTS売買代金・条件番号・確度素案・使用シート/関数を付けて返す。台帳に貼れるxlsxを output に保存。③材料・配分・手動追加は出さない。ネット通信なし |
| `/api/watch/check` | POST | `{autorun}`（省略時は設定の watch_autorun） | JPXのサイト更新情報を1回読み、新しくルールに当たった更新を `watch` に記録。autorun時は該当モードを実行（同じモードは1回・実行中/休業日は見送り）。`{hits, new, fired}` |
| `/api/watch/log` | GET | `?limit=`（既定200・最大1000） | 見張りが見つけた更新の履歴とルール一覧・既定の監視先・間隔の下限 |
| `/api/watch/latest` | GET | （なし） | ヘッダー直下ティッカー表示用。複数のJPX RSS（site-updates/markets_news/equities-suspended/jpx-news）の新着をまとめて新しい順で返す。サーバ側で5分キャッシュ（相手を叩かない）。`{items:[{date,title,url,feed}], cached_at}` |
| `/api/fibo/preview` | GET | `?tf=&tol=&min=&ratios=&sources=`（全て省略可、未指定は設定値） | フィボナッチ抽出の対話プレビュー。保存JSONを読み、パラメータに応じたヒット一覧（頭200件）を返す。外部通信しない。`{hits:[{市場,コード,名前,現在値,水準,水準の価格,距離(%),向き}], summary:[{市場区分,全銘柄数,効いている銘柄数,的中率(%)}], total_all, total_hit, ratios, timeframe, tolerance, min_range, errors}` |
| `/explore-dl` | GET | なし | データ目録（explore_dl.html。ポータルのデータ目録タブに埋め込み） |
| `/stock-dl` | GET | `?code=`（任意。あれば開いた時点で表示） | 銘柄別ステータス（stock_dl.html。ポータルの銘柄ステータスタブに埋め込み） |
| `/api/explore/catalog` | GET | `?budget=`（秒。既定15・1〜60） | 取得済みの全**ファイル名**（`header_groups`＝同じ意味の項目をまとめた一覧、`aliases`＝今のまとめ方も返す）（一括DL原本は同じ配布物の別日・別版を1つにまとめる＋`quantsniper.db`）・**シートタブ名**（bulk_files.sheet＋DB4表）・**ヘッダー項目**（原本の見出し行／DB列とpayloadの項目名）の一覧と、取得日の範囲・状態（原本なし／表なし／読込中）。見出しの読み込みは1回budget秒まで、残りは`pending`件として返し画面が再度呼ぶ。読み取りのみ |
| `/api/explore/extract` | POST | `{files, sheets, headers, period:{mode:all/range/day, from, to, day}, preview, merge_alias(既定true), wide, date_basis(trade/fetch。既定trade)}` | 選んだファイル名・シートタブ名・ヘッダー項目（選択どうしはAND）のデータを抽出。原本は取得日、DBは日付列で期間を絞る。ヘッダーを選ぶとその列＋証券コード・取得日だけ。`merge_alias`＝同じ意味の項目名（まとめ方の組＋全角半角・空白の違い）を同じ項目として拾い、列名を選んだ名前にそろえる。`wide`＝シートごとの表に加え「証券コード×日付」で横に並べた1表（同名の列は「列名｜シート名」。コード列の無いシートは入れない）。`date_basis`＝横並びの日付：`trade`＝取引日（原本は①「日付」の組に当たる列（年月日・基準日等。Excelシリアル値も可）→②見出しより上の表題の日付（西暦・和暦・YYYYMMDD）→③ファイル名の日付→④無ければ取得日で代用。DBは日付列）／`fetch`＝取得日（原本は取得日、DBは`updated_at`の日付＝入れた／最後に更新した日）。原本の各シートには「取得日・取引日・ファイル」列、DBの表には「取得日」列が付き、シートごとに取引日の根拠の件数（`trade_basis`）を返す。`{datasets(シートごとの先頭行), wide, skipped(除外理由), file(outputに保存したxlsx。目次→横並び→各シート), total_rows}`。元データは不変 |
| `/api/explore/aliases` | POST | `{text}`（1行1組「正式名 = 別名, 別名」。空で既定に戻す） | 同じ意味の項目名のまとめ方を `data/explore_aliases.json` に保存（同じ別名を2組に入れたらエラー）。既定は 証券コード（コード・銘柄コード等）／銘柄名（銘柄名称・会社名等）／日付（年月日・基準日等）。一覧の`header_groups`と抽出の`merge_alias`に使う |
| `/api/explore/stock` | GET | `?code=&mode=&from=&to=&day=&scope=latest/period&offset=`（`save=1`でxlsx保存） | 銘柄別ステータス。銘柄マスター・DB4表（株価/信用残高/指標/内訳）・取得先別履歴で同じ日付の値が変わった記録・取得失敗の記録と、一括DL原本のその銘柄の行（5桁コードも一致）。原本は20秒ごとに区切り`next_offset`で続きを返す（画面が自動で続ける）。読み取りのみ |
| `/market-dl` | GET | なし | 市場データ225（market_dl.html。ポータルの市場データタブに埋め込み。別枠） |
| `/api/errors/urls` | GET | `?job=&limit=` | 抽出中に失敗した**実URL**の一覧（新しい順。クリックで開いて調査する用）。`_get`/`fetch_public_url`/ychart/market の失敗時に記録。読み取りのみ |
| `/api/errors/detail` | GET | `?job=&days=`（どちらも省略できる。日数は1〜90・既定14） | 取れなかったファイルの詳しい中身と、代わりのファイル。`{items:[{sheet, file, site, url, reason, at, codes, columns:[{name, example}], alternatives:[{sheet, file, site, url, percent, matched, total, missing, columns, values:{percent, codes, day}\|null}]}], total, days, ready}`。通信しない |
| `/api/errors/clear` | POST | `?job=` | 失敗URL一覧を消す（job指定でそのジョブ分、無指定で全部） |
| `/api/market/status` | GET | なし | nikkei225jp.com 市場データの登録ソースと取り込み状況（market_datasets）。読み取りのみ |
| `/api/market/ingest` | POST | `file`（点検JSON） | アップロードした点検JSONを取り込む（ingest_inspection_bundle）。ローカル完結・ネットに出ない。既存DBには書かない |
| `/api/market/fetch` | POST | `{sources?}` | 確定URLのソースをサイトから直接取得（fetch_live。直列1.5秒・403/429で全停止）。ローカルから実行 |
| `/api/market/records` | GET | `?source=<ソース名>&all=` | そのソースの取り込み済みレコード（既定は最新取得ぶん。payloadはJSONで展開）。未知ソースは400。読み取りのみ |
| `/api/market/export` | GET | `?all=` | 取り込み済み市場データを xlsx で書き出してダウンロード（exporter.export_market。先頭に _sources サマリー＋ソース別シート、payloadは列展開）。既定は最新取得ぶん、`all=`で全取得ぶん。データが無ければ400。読み取りのみ |
| `/api/backtest/run` | POST | JSON（本文） | 条件を過去に当てはめて勝率・平均損益・最大ドローダウンを出す。 |
| `/api/change-alerts/check` | POST | JSON（本文） | いま該当する銘柄を調べる。`send=true` を付けると通知も送る。 |
| `/api/change-alerts/rules` | GET | なし | 使える条件の一覧（設定画面のプルダウン用）。 |
| `/api/db/backup` | POST | JSON（本文） | いますぐ控えを取る。SQLiteのバックアップAPIで整合性を保ち、検査もする。 |
| `/api/db/backups` | GET | なし | 取ってあるバックアップの一覧（新しい順）。 |
| `/api/db/restore` | POST | JSON（本文） | バックアップからDBを戻す。戻す前に「今のDB」も自動で控える。 |
| `/api/feeds/fetch` | GET | なし | 設定に登録したRSSを1本読む。`?url=`（設定済みのものに限る）と `?limit=`。 |
| `/api/feeds/found` | GET | なし | モード「RSSを探す」が見つけたRSSの一覧（最後の結果のファイルから読む）。 |
| `/api/feeds/recommended` | GET | なし | おすすめRSSの一覧。すでに足しているものには added を付けて返す。 |
| `/api/feeds/test` | POST | JSON（本文） | 設定画面の「試す」ボタン用。未保存のURLでも1回だけ読んで中身を見せる。 |
| `/api/fetch-results` | GET | なし | 取れなかった・該当なし・見送りの記録（`?days=` 1〜90日） |
| `/api/fields` | GET | なし | 抽出する項目の選択（モード→表→列）と、前回出力した列の記録 |
| `/api/fields` | POST | JSON（本文） | 抽出する項目の選択を保存する |
| `/api/health/gaps` | GET | なし | 銘柄ごとの抜けの多い順。`?table=prices／margins`。 |
| `/api/health/overview` | GET | なし | 全体の健康状態。`?stale_days=` で「止まっている」の判定日数を変えられる。 |
| `/api/health/refill` | POST | JSON（本文） | 止まっている銘柄を Yahoo日足(ychart) で取り直す。実際の取得はジョブで走る。 |
| `/api/jobs/active` | GET | なし | いま動いているジョブ（無ければ空） |
| `/api/logs` | GET | なし | 保存されたジョブログの一覧（新しい順）。 |
| `/api/logs/<job_id>` | GET | パスの値 | 指定ジョブのログ詳細。 |
| `/api/operations` | GET | なし | その日の取得状況（モードごと・取得先ごと） |
| `/api/operations/history/bulk` | GET | なし | 一括ダウンロードの原本の履歴（`bulk_files`） |
| `/api/operations/history/jobs/<job_id>` | GET | パスの値 | 1つのジョブの記録とログ |
| `/api/operations/history/market/<source>` | GET | パスの値 | 市場データ225の取得先ごとの履歴 |
| `/api/operations/import` | POST | JSON（本文） | 手持ちのファイルを蓄積DBへ取り込む |
| `/api/operations/presets` | GET | なし | 取得プリセットの一覧（カスタム一括の組み合わせも含む）と選べるモード |
| `/api/operations/presets` | POST | JSON（本文） | 取得プリセットを保存する（`{name, mode, tickers?, options}`。同じ名前は409） |
| `/api/operations/presets/<int:preset_id>/run` | POST | JSON（本文） | 保存した取得プリセットを実行する。 |
| `/api/operations/report.xlsx` | GET | なし | その日の取得状況をExcelで持ち出す。中身はDBに残っているものだけ。 |
| `/api/operations/retry-source` | POST | JSON（本文） | 取得先を1つ選んで取り直す |
| `/api/resume` | GET | なし | 途中で止まったジョブの続きの情報 |
| `/api/resume/clear/<mode>` | POST | JSON（本文） | そのモードの「続きから」の記録を消す |
| `/api/scrape/test` | POST | JSON（本文） | 自作コードでテストスクレイプ。URL＋CSSセレクタ＋属性でテーブルやテキストを抜き出す。 |
| `/api/screener/fields` | GET | なし | 条件に使える項目と演算子の一覧。 |
| `/api/screener/run` | POST | JSON（本文） | 条件をすべて満たす銘柄を返す（AND）。 |
| `/api/settings/backup` | GET | なし | 設定（settings.json）をファイルで持ち出す |
| `/api/stop-plan` | POST | なし | 「仲良し君用の自動取得を入れる」。朝5:30の `batch_stop_pre` と夕方17:30の `batch_stop` を `trigger_plan` に入れ、自動トリガーをオンにし、`batch`（一括抽出）の時刻を外す。ほかの予定は残す |
| `/api/tne` | GET | なし | 受け渡しフォルダ T_N_E の場所（`root`）・あるか（`exists`）・保存するか（`enabled`）・抽出ロイド君out の場所（`out`） |
| `/api/tne/setup` | POST | なし | 「セット」。T_N_E と 抽出ロイド君in・抽出ロイド君out/Raw を作る（あるものは触らない）。作れなければ 400 |
| `/api/settings/migrate` | POST | JSON（本文） | 古い設定を今の形に移す |
| `/api/settings/reset` | POST | JSON（本文） | 設定を初期値に戻す |
| `/api/settings/restore` | POST | JSON（本文） | 持ち出した設定を戻す |
| `/api/source-ledger` | GET | なし | 抽出先台帳をJSONで返す。画面の絞り込みはブラウザ側でやる。 |
| `/api/source-ledger.csv` | GET | なし | 台帳をCSVで落とす。Excelで開けるようBOM付きにする。 |
| `/api/technical/elliott` | GET | なし | エリオット波動分析API。証券コードと反転率を受け取りJSON結果を返す。 |
| `/api/technical/ewave` | GET | なし | 詳しいエリオット波動API。ダイアゴナル・フラット・トライアングル・複合波まで見る。 |
| `/api/tradingview` | POST | JSON（本文） | TradingView の取得内容の選択を保存する（設定 tvall_select）。 |
| `/api/version` | GET | なし | いま動いているコードがいつのものか。`pid`・`port`・`closing`（終了処理中か）も返す（stop_all.bat・health_check.bat が本体を確かめるのに使う） |
| `/api/watch/pending` | GET | なし | RSSで見つけたのに取れていない更新の一覧。 |
| `/api/watch/retry` | POST | JSON（本文） | 取れていない更新を取り直す。body: {"key": "<更新のキー>"} |
| `/api/watch/status` | GET | なし | 見張りがいま動いているか、最後に見たのはいつかを返す。 |
| `/api/watchlist` | GET | なし | 登録銘柄と、その最新の数値をまとめて返す。 |
| `/api/watchlist` | POST | JSON（本文） | 銘柄を足す。`codes` でまとめて足せる（カンマ区切りも可）。 |
| `/backtest` | GET | なし | スクリーナーの条件を過去に当てはめて検証する。通信しない。 |
| `/errors` | GET | なし | 旧エラーページ（後方互換）。 |
| `/explore` | GET | なし | データ目録のページ |
| `/fetch-results` | GET | なし | 取れなかった・該当なし・見送りの記録（取得記録 manifest の results）。 |
| `/fibonacci` | GET | なし | フィボナッチのページ |
| `/health` | GET | なし | どのデータが抜けているか・止まっているかを見る。通信しない。 |
| `/index.html` | GET | なし | 画面（`/` と同じ） |
| `/market` | GET | なし | 市場データ225ページ。 |
| `/operations` | GET | なし | 運用のページ（取得状況・取得プリセット・履歴） |
| `/scrape-test` | GET | なし | 自作コードを書く前の下調べ用。URLを叩いてセレクタと表の当たりを見る。 |
| `/screener` | GET | なし | 自前DBに数値条件をかけて銘柄を絞る。通信しない。 |
| `/settings` | GET | なし | 設定のページ |
| `/source-ledger` | GET | なし | 抽出先台帳。どこから何を取っているかを1行1シートで見る。 |
| `/stock` | GET | なし | 銘柄別ステータスのページ |
| `/suite` | GET | なし | 画面（`/` と同じ。統合ポータル） |
| `/suite.html` | GET | なし | 画面（`/` と同じ。統合ポータル） |
| `/tradingview` | GET | なし | TradingView の10ジャンルから、取る項目を選んで抽出する。 |
| `/technical` | GET | なし | 旧テクニカル分析ページ（後方互換）。suite.html 内のタブから使う。 |
| `/watch-log` | GET | なし | RSS見張りの状態と記録。「データの状態」の見方のひとつ。 |
| `/watchlist` | GET | なし | 登録した銘柄の株価・信用残・指標を1画面に並べる。通信しない。 |

## コマンド（cli.py）

SPEC_PROMPT.md 第11章を参照（サブコマンド11個：run・export・stocks・import・refill・minute・market・bysite・backup・schedule・tne-setup）。


## ほかのツールとの約束（ファイル）

| 相手 | 渡すもの | 場所 |
|---|---|---|
| 仲良し君 | 出力の表・原本（名前と列名は変えない） | `output/`・`output/raw/<日付>/`、写しは `T_N_E/抽出ロイド君out/Raw/<日付>原本`・`<日付>加工` |
| 仲良し君 | 取得記録 `extractor-manifest/1` | `output/manifest/<開始日時>_<モード>.json`（T_N_E 側は `T_N_E/抽出ロイド君out/manifest/`） |

