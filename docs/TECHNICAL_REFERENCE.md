# 技術資料（TECHNICAL_REFERENCE）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。
> 2026-12-20：main `b029dda` までの変更（PR #152〜#159）に合わせて直した（[CHANGELOG](CHANGELOG.md)）。

## 主な決まり（SPEC 第7章の要点）
- 証券コード：`\d{3}[0-9A-Z]`（新コード `130A` を含む）と5桁（優先株）。
- 待ち時間：`SLEEP_FLOOR = 1.5` 秒（ホストごと）。設定で下げられない。
- 原本：`output/raw/<YYYY-MM-DD>/` に取ったまま保存。同じ中身（SHA-256）は二度書かない。
- 表のファイル名：`抽出roid君1号_<モード>_<日時>.xlsx` など（モードにより違う。仲良し君が読む名前は SPEC 第0章の一覧どおりで固定）。
- 取得記録：`output/manifest/<開始日時>_<モード>.json`、形式 `extractor-manifest/1`。ファイルの種類は raw（原本）・parsed（解析結果）・export（表）。
- Excel のシート名：`/ \ ? * [ ]` を置き換え、31文字で切る。

## 主な仕組み
| 仕組み | 場所 | 中身 |
|---|---|---|
| 取得の実行 | `core/jobs.py`・`core/runner.py` | 1度に1つ。`busy()` で動いているか分かる。終了の合図 `CLOSING` で新しい取得を受けない |
| ホスト別の待ち | `core/bulk.py` の `_throttle` | 最後に同じホストへ行った時刻から1.5秒以上 |
| 取得済みの銘柄では待たない | `core/runner.py` の `_run_browser`・`core/browser.py` の `BrowserSession.visits` | 最新データ・株価時系列・信用残高履歴：ページを1回も開かなかった銘柄では、1銘柄ごとの待ち（`sleep_min`〜`sleep_max`）・`bulk_every` 銘柄ごとの休止・`recycle_every` 銘柄ごとの作り直しをしない。開いた銘柄・失敗した銘柄・数えられないときは今までどおり待つ（KI-33） |
| 原本の再利用 | `core/cache.py` | 同じ日の同じ原本があれば取りに行かない。同じ日に版が分かれていれば（`<名前>__HHMMSS_<ハッシュ>`）、その日のいちばん新しい版（更新時刻）を読む。時刻が同じなら素の名前（2026-12-24・KI-34） |
| 原本の保存 | `core/bulk.py` の `_save_raw`・`_same_raw` | 中身が同じなら新しく書かず、その原本の更新時刻を今にする。素の名前だけでなく、同じハッシュの版も見る（2026-12-24。前は読み直した版を保存し直すと同じ中身の版が増えた） |
| 原本を読んだだけの銘柄では待たない | `core/jpxquote.py` の `fetch_jpxquote`・`core/jquote.py` の `fetch_jquote_detail`（`cache.Counter` で数える） | 通信した銘柄のあとは今までどおり `sleep_min`（1.5秒以上）待つ。通信しなかった銘柄のあとは待たない（2026-12-24・KI-35） |
| 続きから | `core/chunk.py`・`output/resume/` | 止まったところから再開。失敗した銘柄は「済み」にしない |
| 取れなかった銘柄の記録と取り直し | `core/chunk.py` の `record_failure`・`is_transient`・`wait_before_retry`、まとめた形の `retry_transient`・`record_failures`・`is_access_limit`（2026-12-20） | 一時的なエラー（500・502・503・504・接続の切断・時間切れなど）の銘柄だけ、全銘柄のあとで30秒待って1回取り直す。だめなら `job.fail` と取得記録（`manifest.failed`）に残す。403/429・停止・止めた後は取り直さない（JPX銘柄詳細・JPX株価情報は KI-24。J-Quants・JPXクオート詳細・JPXクオート一括は KI-28 で `retry_transient`・`record_failures` を使う） |
| 取説の見出しの飛び先 | `tools/build_manual.py` の `gh_slug`・`_Slugger` | 見出しに GitHub と同じ名前の飛び先を付ける（同じ名前の2つ目からは「-1」）。ページの中のリンク（#…）は同じタブで開く（KI-30） |
| 入れ替えの検知 | `core/version.py` の `source_snapshot`・`changed_since_boot` | 起動したときに `app.py`・`core/*.py` の大きさと更新時刻を控え、取得を始めるたびに比べる。変わっていれば取得を始めない（KI-25） |
| 画面出力の記録 | `core/consolelog.py` | `logs/server_YYYYMMDD.log`。時刻付き・秘密の値は `***`・14個まで |
| 起動の管理 | `core/runfile.py` | `run/server.json`（pid・合言葉・開始時刻）、`run/server.lock` |
| 取得は1度に1つ | `core/fetchlock.py`・`core/runner.py` の `_take_turn` | 取得の間 `run/fetch.lock` に OS の鍵（Windows は `msvcrt`、ほかは `flock`）。中身（pid・モード・どこから・時刻）は `run/fetch.json`。取れなければ始めない（KI-42） |
| 統合運転の札 | `core/runticket.py`・`app.py` の `_run_ticket` | `T_N_E/連携/運転の札.json` の `target_date`（日本の日付）と `expires_at` を見る。有効・壊れているときは予約の取得を見送る。このツールは読むだけ |
| 起動・終了・点検 | `tools/launcher.py` | 標準ライブラリだけで動く。`logs/launcher.log`（1MB・5世代） |
| T_N_E | `core/tne.py` | 同じドライブならハードリンク、違えば写し。`T_N_E` フォルダがある時だけ |

## 環境変数
| 名前 | 用途 |
|---|---|
| `EDN1_PORT` | 待ち受けポート（既定5000。試験用） |
| `EDN1_LOG_DIR` | 画面出力を残すフォルダ（start_all.bat が渡す） |
| `EDN1_LAUNCHED_BY` | 誰が起動したか（start_all.bat が渡す） |
| `EDN1_TEST_HOME`・`EDN1_TEST_FOR` | テストだけが使う。テストが起動した別のプロセスにも、本物の代わりの一時フォルダを使わせる。`EDN1_TEST_FOR` がこのツールのフォルダと違えば効かない。手で入れない |

## 自動で動くもの（本体が動いている間だけ）

予約の見張りは `app.py` の `_scheduler_loop`（20秒ごとに時刻を見る）。本体を止めると何も動かない。別のソフト（Windows のタスクなど）は使っていない。

| 処理 | 既定 | 設定 | 中身 |
|---|---|---|---|
| 予約実行 | オフ | `trigger_enabled`・`trigger_times`（既定 08:45）・`trigger_mode`（既定 batch）・`trigger_plan` | 営業日の決めた時刻に、証券コードの要らないモードを1本動かす。1分に1回まで |
| 週ごとの予約 | オフ | `weekly_enabled`・`weekly_rules`・`weekly_holiday` | 曜日を決めて動かす |
| 上場銘柄一覧の月1回 | オフ | `jlist_monthly_enabled`・`jlist_monthly_day`（既定1日） | その月にまだなら JPX 上場銘柄一覧を取る |
| 見張り | オフ | `watch_enabled`・`watch_interval_min`（既定20分） | JPX の新しい公表を見つけて取りに行く |
| 更新されたら自動で抽出 | オフ | `autoget_enabled`・`autoget_interval_min`（既定15分）・`autoget_codes` | 一覧の取得先を見て、変わっていたらそこだけ取る。動き続ける値は決まった8つの時刻に取る（`core/autoget.py`。状態は `data/autoget_state.json`） |
| 更新待ちの取り直し | **オン** | `stale_retry_enabled`・`stale_retry_min`（既定15分） | 一覧のボタンか自動抽出で取ったものがまだ前の日の中身のときだけ、そのファイルを取り直す。その日のうち・40回まで・403/429 ならしない（`core/freshness.py`。状態は `data/stale_state.json`）。日付で見るファイルは、狙う日の分が出る見込み（`PUBLISH`：何営業日あとの何時）で決め、きょう出ない分は待たず、出る見込みの時刻から取り直す（`reachable`・`published_at`。2026-12-24・KI-37） |
| いつもと違う中身の取り直し | **オン** | `stale_retry_enabled` と同じ入り切り | 前の3日分と比べて、行が半分より少ない・いつもの列が無いとき、4回まで取り直す（`core/oddshape.py`。状態は `data/shape_state.json`） |
| ニュースのティッカー | **オン** | `ticker_enabled` | 画面を開いている間、JPX の RSS 7本（`core/watch.py` の `NEWS_FEEDS`）を読む。本体側で5分ためておくので、5分に1回まで |
| 取得後のアラート | オフ | `alert_enabled`・`alert_webhook`・`alert_rules` | 決めたシートに行があれば Webhook に送る |
| 変化のアラート | オフ | `change_alert_after_job`・`change_alert_rules` | 取得のあと、出来高急増などを判定する |
| Google 送信 | オフ | `gsave` | 取った表を Google の受け皿（`apps_script_gsink.gs`）へ送る |

## 裏で動くもの
- 取得のスレッド（1つ）、終了の見張り（`_shutdown_worker`）、予約実行（`_scheduler_loop`。二重起動の時は動かさない）。
