# 変更の影響（CHANGE_IMPACT）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

変更のたびに1件書く。書き方は [PROJECT_RULES](PROJECT_RULES.md)。

## 2027-01-01 テストを本物のデータから切り離す（KI-52）
| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`tests/test_isolation.py`。変更：`core/settings.py`（`_test_home`・`HOME_DIR`）・`core/jscc.py`・`core/fetchlock.py`・`core/tne.py`・`tests/conftest.py`・資料 |
| ふだんの起動 | 変わらない（`HOME_DIR` はこのツールのフォルダと同じ。`tests/` から読み込まれたときだけ一時フォルダになる） |
| JSCC の原本 | 別のフォルダから起動したときも、このツールの `data/raw/jscc` に入る |
| 設定・API・DB・出力・画面・仲良し君・erume | 変えていない |
| 戻し方 | この PR を戻す |

## 2026-12-31 当日の4本値を TradingView で先に取る

| 項目 | 内容 |
|---|---|
| 変えたもの | `core/tvquote.py`（新規）・`core/jpxquote.py`・`core/settings.py`・`core/preferences.py`。設定 `jpxquote_tv_first` |
| 効く所 | 一括「ストップ予想 大引け後」（`batch_stop`）の JPX株価情報だけ。単体・ほかの一括は変わらない |
| 出力のファイル名・シート名・列 | いまある名前と順番は変わらない。足したもの：原本 `tvquote_日本株_<相場日>.json`・`.csv`、`JPX株価_現在値` の右端の `取得元` |
| 減るもの | 週の最後の営業日のほかは、`JPX株価_<コード>.json`・`JPX株価_日足`・`JPX株価_投資指標` が数十銘柄ぶんだけになる |
| 仲良し君 | 新しい `tvquote_日本株_*.csv` を読む版が要る（同じ日の PR）。**仲良し君を先に新しくする**。古い仲良し君は数十銘柄の JSON だけを見て、当日の4本値が足りないと判断し、代わりのデータを使う |
| erume | 影響なし |
| 貯めて溜めて肥し | 取得記録に原本が2本増える。取り込めるかは未確認 |
| 戻し方 | 設定「ストップ予想の株価を TradingView で先に取る」をオフ |

## 2026-12-31 シートの多い Excel で一時ファイルをすぐ閉じる（KI-50）
| 項目 | 内容 |
|---|---|
| 変えたもの | `core/exporter.py` の `_write_many_sheets`・テスト1本・資料 |
| 出力 | ファイル名・シート名・列・値・見た目は同じ |
| 影響する書き出し | シートが100枚を超えるか、200万マスを超える表だけ。小さい表の書き方は変えていない |
| 設定・API・DB・取得・画面・仲良し君・erume | 変えていない |
| 戻し方 | この PR を戻す |

## 2026-12-30 書いた銘柄だけ取る（tvall）
| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`core/tvfind.py`。変更：`core/tvall.py`・`templates/tradingview.html`・`static/tradingview.js`・`static/tradingview.css`・テスト・資料 |
| 設定 | `tvall_select` の中に `symbols`（初めは空＝全部の銘柄）を足した。古い設定はそのまま使える |
| 出力 | 銘柄を書いたときだけ行が減る。見つからない言葉は `まとめ` に1行ずつ出る。ファイル名・シート名・列は同じ |
| 一括 | `tvall_enabled` をオンにして一括抽出の画面から取るときも、書いた銘柄だけになる |
| API・DB・ほかのモード・仲良し君・erume | 変えていない |
| 取得先への負荷 | 1ジャンルにつき、一覧1回と値の分だけ。全部を取るより少ない |
| 戻し方 | この PR を戻す |

## 2026-12-30 銘柄の数を画面に出す・日本の銘柄の抜けを直す（tvall）
| 項目 | 内容 |
|---|---|
| 変えたもの | `core/tvall.py`・`core/data/tv_fields.json`（行数の目安）・`static/tradingview.js`・`static/tradingview.css`・テスト2本・資料 |
| 出力 | 株価とファンドで、日本を含む国を選んだときの行が増える（表の下に足す）。列は同じ |
| 設定・API・DB・ほかのモード・仲良し君・erume | 変えていない（銘柄一覧は読むだけ） |
| 取得先への負荷 | 株・ファンドの1ジャンルにつき、通信が2〜3回増える |
| 戻し方 | この PR を戻す |

## 2026-12-30 TradingView の項目の抜けを足す（tvall）
| 項目 | 内容 |
|---|---|
| 変えたもの | `core/data/tv_fields.json`・`core/tvall.py`（日付と見ない名前を1つ）・テスト1本・資料 |
| 出力 | `tvall` の表の列が増える（ジャンルにより5〜26列）。いまある列の名前は同じ。為替の「名前」に値が入る |
| 画面 | 「TradingView」の項目の数が増える。保存した「カスタム」の選び方はそのまま |
| 設定・API・DB・ほかのモード・仲良し君・erume | 変えていない |
| 取得先への負荷 | 通信の回数はほぼ同じ |
| 戻し方 | この PR を戻す |

## 2026-12-28 TradingView の取得内容を選ぶ画面（tvall）
| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`core/tvall.py`・`core/data/tv_fields.json`・`templates/tradingview.html`・`static/tradingview.js`・`static/tradingview.css`・`tests/test_tvall.py`。変更：`core/tvscan.py`（POST の部分を `post_scan` に分けた。`tvscan`・`tvfx` の動きは同じ）・`core/runner.py`（モードが自分でファイルを書いたときは、もう一度書かない）・`app.py`・`core/bulk.py`・`core/settings.py`・`core/preferences.py`・`core/pageguide.py`・`templates/_header.html`・`templates/index.html`・`tools/audit_sources.py`・資料 |
| 画面・API | `/tradingview`・`POST /api/tradingview` を足した。メニューの「集める」に1つ増える |
| 設定 | `tvall_enabled`（既定オフ）・`tvall_select` を足した |
| DB | 変えていない。取った値は貯めない |
| 出力 | 新しいファイル `抽出roid君1号_tvall_<日時>`（.xlsx か .zip）だけ。いまあるファイルは同じ |
| 原本 | JSON は残さない。CSV と同じ中身で、全部だと数GBになるため |
| 取得先への負荷 | 押したときだけ。1.5秒の間隔と、403・429 で止まる動きは今までと同じ |
| 仲良し君・erume・肥し | 今読んでいるファイルは変わらない。新しいファイルを読むかは未確認 |
| 一括 | 決まった一括には入れていない |
| 戻し方 | この PR を戻す |

## 2026-12-28 大きい表のExcelを1行ずつ書く（KI-49）
| 項目 | 内容 |
|---|---|
| 変えたもの | `core/exporter.py`・テスト1本・資料 |
| 使っている所 | 行×列の合計が200万を超えるExcel（`merge_ts`・`db_prices`・`features`、列の多い `merge` など）。それより小さい表は今までの書き方のまま |
| 画面・API・DB・設定・BAT | 変えていない |
| 出力のファイル名・シート名・列・値・書式 | 変わらない（全部のマスを比べた）。ファイルは小さくなる（空のマスを書かないため。21.7MB→6.6MB） |
| 取得先への負荷 | 変わらない |
| 仲良し君・erume | 読み方は変わらない |
| 残っていること | 表を作る所では、株価の全履歴を一度に読む（157万行で最大3.9GB）。書き出しの途中では止められない（157万行で約2分） |
| 確かめたこと | TEST_REPORT（2026-12-28 大きい表の書き出し） |
| 戻し方 | この PR を戻す |

## 2026-12-28 夕方の取得を 20:00 まで追いかける（KI-48）
| 項目 | 内容 |
|---|---|
| 変えたもの | `core/scheduler.py`・`templates/index.html`（説明の1文）・テスト2本・資料 |
| 使っている所 | 時刻の自動取得の `batch_stop` だけ |
| 画面・API・DB・設定・BAT | 変えていない（画面は説明の文だけ） |
| 出力のファイル名・シート名・列 | 変わらない |
| 取得先への負荷 | 増えない（1度に1つのまま。同じ日の大引け後の原本は使い回す） |
| 仲良し君・erume | 夕方の取得が遅れても、答え合わせが待つ 22:20 までに終わる |
| 確かめたこと | TEST_REPORT（2026-12-28 夕方の追いかけ） |
| 戻し方 | この PR を戻す |

## 2026-12-28 取得一覧の書き足し（資料だけ）

- 直したもの：docs/取得一覧.md（「一覧」の8つ・値幅制限のシート）、docs/PROJECT_STATUS.md（main と開いている PR の行）、docs/CHANGELOG.md
- プログラム・設定・出力のファイル名・シート名・列は変えていない。仲良し君・erume・T_N_E への影響なし

## 2026-12-28 TradingView の始値・高値・安値と相場日、為替（tvfx）

| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`core/tvfx.py`・`tests/test_tradingview.py`。変更：`core/tvscan.py`・`core/bulk.py`（振り分け表と `_save_raw` の引数1つ）・`core/settings.py`・`core/preferences.py`・`templates/index.html`・`tools/audit_sources.py`・資料 |
| DB | 構造は変えない。`tv_screener` の `date` が、取った日から銘柄ごとの相場日になる。前に貯めた行は直さない・消さない。為替はDBに入れない |
| 設定 | `tvfx_enabled`（既定オフ）・`tvfx_pairs` を足した |
| 仲良し君・erume | TradingView のシートは読んでいない（2026-12-28 にコードで確認） |
| 肥し | シート `TradingView` の右に4列増える。列は名前で読むので、今の列の読み方は同じ |
| 取得先 | 株は1回のまま。為替は押したときに1回だけ |
| 一括 | 為替は決まった一括に入れていない。「カスタム一括」で選べるだけ |

## 2026-12-28 仲良し君用の自動取得のボタンと、朝の追いかけ（KI-47）
| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`tests/test_stop_plan_button.py`。変更：`core/scheduler.py`・`core/settings.py`（`batch_stop_pre` の項目）・`app.py`・`templates/index.html`・資料 |
| 使っている所 | 時刻の自動取得だけ。週次・月次・更新されたら自動で抽出は変わらない |
| 画面・API・DB・設定・BAT | 画面：「自動トリガー」にボタンを1つ。API：`POST /api/stop-plan`。設定：項目は増えない。DB・BAT：変えていない |
| 出力のファイル名・シート名・列 | いまある名前は変わらない。`batch_stop_pre` で `pts_相場情報_夜.csv` と `pts_Japannext_<取った日>_相場情報_夜.csv` が増える |
| 取得先への負荷 | 朝の Japannext が2リクエスト増える（1.5秒以上あける） |
| 仲良し君・erume | 仲良し君の `collect` は、いまは `相場情報_夜` を集めない（`config/sources.toml` に無い）。代わりに使うには仲良し君側の対応が要る。増えても、そのほかの動きは変わらない |
| 確かめたこと | TEST_REPORT（2026-12-28） |
| 戻し方 | 予定は「自動トリガー」をオフにするか、設定の「時刻ごとのモード」を空にする。コードはこの PR を戻す |

## 2026-12-28 断られたときの止まり方の説明（資料だけ）

| 項目 | 内容 |
|---|---|
| 変えたもの | SECURITY・SPECIFICATION。プログラムは変えていない |
| 理由 | 「405 でも止まる」「robots.txt を見る」が、全部の取得に効くように読めた（監査 P-027・P-028） |
| 影響 | なし（動きは同じ） |
| 戻し方 | この PR を戻す |

## 2026-12-28 株探に断られたら止める

| 項目 | 内容 |
|---|---|
| 変えたもの | `core/bulk.py`（`fetch_page_recorded`・株探の3つの取得）、テスト2本、資料 |
| 使っている所 | `kabutan_night`・`kabutan_info`・`kabutan_warn` と、それを含む一括。`fetch_page_recorded` を使うのは株探だけで、ほかの取得先の動きは変わらない |
| 画面・API・DB・設定・BAT | 変えていない |
| 出力のファイル名・シート名・列 | 同じ。株価注意報は、断られたあとの残りの種類にも、理由1行だけのシートができる（前は 403・429 ならシートごと無かった） |
| 取得記録 | 断られた1件は「失敗」、取りに行かなかった残りは「見送り」。状態は、取れたものがあれば「一部だけ」、無ければ「失敗」（前と同じ決まり） |
| 取得先への負荷 | 減る |
| 仲良し君・erume | 読むものは同じ。断られた日は、前なら次の表が取れたかもしれない場合も取らない |
| 確かめたこと | TEST_REPORT（2026-12-28 株探） |
| 戻し方 | この PR を戻す |

## 2026-12-28 多いシートの書き出し・続く「該当なし」・貸借の見出しの空欄

| 項目 | 内容 |
|---|---|
| 変えたもの | `core/exporter.py`・`core/jpxquote.py`・`core/kabutaiw.py`、テスト2本、資料 |
| 使っている所 | 書き出し：シートが100枚を超える Excel だけ（ほかは前と同じ道を通る）。該当なし：JPX株価情報と、それを含む一括（`batch_stop` など） |
| 画面・API・DB・設定・BAT | 変えていない |
| 出力のファイル名・シート名・列 | 変わらない。多いシートの書き出しは、シート名・値・見出しの固定・列幅がふつうの書き出しと同じことをテストで比べた。違いは、Excel に書けない制御文字を落とすこと（前はその表が「書き出しエラー」になった）と、空文字が空のセルになること |
| 取得記録 | 続く「該当なし」で止めたとき、失敗に `JPX株価_連続該当なし` が1件増える。状態は「一部だけ」か「失敗」になる |
| 取得先への負荷 | 減る（断られたあとに送り続けない） |
| 20銘柄の根拠 | 2026-12-24 の実物では、該当なしは36銘柄で、銘柄一覧の順に並べると2つ続いた所が無かった |
| 仲良し君・erume | 読むものは同じ |
| 確かめたこと | TEST_REPORT（2026-12-28） |
| 戻し方 | この PR を戻す |

## 2026-12-27 指定した銘柄の1分足（yminute・cli.py minute）

| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`core/yminute.py`・`tests/test_yminute.py`。変更：`core/bulk.py`（振り分け表）・`core/settings.py`（モード1つ）・`cli.py`（minute）・`templates/index.html`（モードの並び）・資料 |
| DB | 構造は変えない。1分足は `prices` に書かない（原本の登録 `bulk_files` と実行の記録だけ、ほかのモードと同じ） |
| 設定 | 足していない（スイッチは `ychart_enabled` と共用） |
| 仲良し君 | 新しい原本 `Yahoo1分足_<日付>_<コード>` と `cli.py minute --result-json` を読む。いまあるファイル・列は同じ |
| 取得先 | Yahoo に、頼まれた銘柄の数だけ（1銘柄1回・1.5秒以上あける・403/429 で全部止める） |
| 一括 | 決まった一括には入れていない。「カスタム一括」で選べるだけ |

## 2026-12-27 結果の1行・取得記録の版と sha256（X-01・X-03・X-04）
| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`tests/test_result_json.py`。変更：`core/manifest.py`・`version.py`・`settings.py`・`preferences.py`・`cli.py`・資料 |
| 使っている所 | 全モードの取得記録。`cli.py run`（引数を付けたときだけ） |
| 画面・API・DB・設定・BAT | CLI：`--result-json` を足した。設定：`manifest_hash_enabled` を足した。画面・API・DB・BAT：変えていない |
| 出力のファイル名・シート名・列 | 変わらない。取得記録は `app_version`・`app_commit` が増え、空だった `sha256` が入る。形の版は `extractor-manifest/1` のまま |
| 時間 | 1,000ファイル・合計1GBで約1秒（Linux・速いディスク）。遅いディスク（毎秒100MB）なら約10秒の計算。原本の sha256 は前から保存のときに計算している |
| 仲良し君・erume | 仲良し君の `collect` は知らない項目を読まないので、そのまま動く（コードで確認）。古い取得記録もそのまま読める |
| 確かめたこと | TEST_REPORT（2026-12-27） |
| 戻し方 | この PR を戻す。sha256 だけなら設定をオフにする |

## 2026-12-27 統合運転の札がある間は、予約の取得を見送る（X-06）
| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`core/runticket.py`・`tests/test_runticket.py`。変更：`app.py`（予約のくり返し・見張り・自動抽出）・`cli.py`（`schedule`）・`core/settings.py`・`preferences.py`・資料 |
| 使っている所 | 予約で動くものだけ。画面と `cli.py run` は変わらない |
| 画面・API・DB・設定・BAT | 設定：`run_ticket_enabled` を足した。`/fetch-results` の「自動取得」に見送りの理由が出る。API・DB・BAT：変えていない |
| 出力のファイル名・シート名・列 | 変わらない |
| 取得先への負荷 | 増えない（統合運転の日に2回取らない） |
| 仲良し君・erume | 札の場所と形は4つのツールで同じ（`core/runticket.py` の先頭）。このツールは読むだけで、書かない |
| 確かめたこと | TEST_REPORT（2026-12-27） |
| 戻し方 | 札を消す。または設定 `run_ticket_enabled` をオフにする |

## 2026-12-27 取得を、画面とコマンドを合わせて1度に1つにする（X-02）
| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`core/fetchlock.py`・`tests/test_fetchlock.py`。変更：`core/runner.py`・`jobs.py`・`runfile.py`・`settings.py`・`preferences.py`・`app.py`・`cli.py`・`tests/conftest.py`・資料 |
| 使っている所 | 取得を始める所すべて（画面・コマンド・自動）。一括の子は親の鍵の中で動くので変わらない |
| 画面・API・DB・設定・BAT | 画面・API：ほかのプロセスが取得中のときも 409（`job_id` は null）。`/api/market/fetch` も、ほかの取得中は 409。CLI：始めなかったら終了コード3。設定：`fetch_lock_enabled` を足した。DB・BAT：変えていない。`run/fetch.lock`・`run/fetch.json` ができる（Git に入らない） |
| 出力のファイル名・シート名・列 | 変わらない。始めなかったときは取得記録も作らない |
| 取得先への負荷 | 減る（2つ同時につながらない） |
| 仲良し君・erume | 影響なし（読むものは同じ）。タスク スケジューラから `cli.py run` を呼んでいる場合、画面の取得と重なった回は動かずに3で終わる |
| 確かめたこと | TEST_REPORT（2026-12-27） |
| 戻し方 | 設定 `fetch_lock_enabled` をオフにする。または、この PR を戻す |

## 2026-12-26 仲良し君からの5つの指摘（相場日・完了の判定・全銘柄・朝の自動取得）
| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`core/marketdate.py`・`core/outcome.py`・`core/triggerlog.py`・`tests/test_marketday_and_outcome.py`。変更：`core/runner.py`・`bulk.py`・`jpxquote.py`・`tdnet.py`・`manifest.py`・`tne.py`・`jobs.py`・`scheduler.py`・`fetchresults.py`・`autoget.py`・`operations.py`・`operations_history.py`・`store.py`・`app.py`・`cli.py`・`templates/`（index・suite・fetch_results・tools の3つ）・`tests/conftest.py`・`.gitignore`・資料 |
| 使っている所 | 全モード（`run_job` の終わり方）。一括の判定。時刻で動く自動取得 |
| 画面・API・DB・設定・BAT | 画面：「一部だけ」の表示、`/fetch-results` に2つの表。API：`state` に `partial` が増える。CLI：`partial` は終了コード0。DB・設定・BAT：変えていない。`data/trigger_log.json` ができる |
| 出力のファイル名・シート名・列 | **いまあるものは変わらない**。足したもの：`相場日一覧.csv`（原本と T_N_E のフォルダごと）、一括抽出サマリーの最後の列「理由」、取得記録の `market_date`・`market_date_from`・`coverage`・`pid`、`state` の `partial`・`running` |
| 取得先への負荷 | JAX は 403・429 で残りを叩かなくなる（減る）。大引け後に、大引け前の原本があった銘柄は取り直す（最大で全銘柄1回ぶん）。日報の取り直しは一括の最後に1回だけ |
| 仲良し君・erume | 仲良し君の `collect` は `started_at` と `finished_at` の両方がある記録だけを読むので、取得中・途中で終わった記録は数えない。`done` でない記録は注意を出して読む（main `f1ce98d` のコードで確認。動かしてはいない）。前は「完了」だった日が「一部だけ」になり、注意が増えることがある |
| 確かめたこと | TEST_REPORT（2026-12-26） |
| 戻し方 | この PR を戻す。`相場日一覧.csv`・`data/trigger_log.json` は残っても害はない |

## 2026-12-25 いつもと違う中身を見つけて取り直す・エラーの表をログの下に移す
| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`core/oddshape.py`・`tests/test_oddshape.py`。変更：`core/freshness.py`（`check`・`status`）・`templates/index.html`・`.gitignore`・`tools/check_errorhelp_ui.py`・資料 |
| 使っている所 | 一覧の8つのボタンと自動抽出だけ。ほかのモードは変わらない |
| 画面・API・DB・設定・BAT | 画面：エラーの表の場所と、更新待ちの表の見出し。API：形は同じ（pending に「いつもと違う」が入る）。DB・設定・BAT：変えていない。`data/shape_state.json` ができる |
| 出力のファイル名・シート名・列 | 変わらない |
| 取得先への負荷 | 1つの表につき、1日4回まで取り直しが増えることがある。間かくは同じ15分（下限10分）。項目を絞れる取得先はそのファイルだけ、絞れない取得先はその取得先を取り直す |
| 仲良し君・erume | 読む名前と列は同じ |
| 確かめたこと | TEST_REPORT（2026-12-25） |
| 戻し方 | この PR を戻す。`data/shape_state.json` は残っても害はない |

## 2026-12-24 KI-37（更新待ちが、その日のうちに出ない分を待っていた）を直す
| 項目 | 内容 |
|---|---|
| 変えたもの | `core/freshness.py`（`PUBLISH`・`published_at`・`reachable`。`check` が出る見込みの時刻を `fresh_ready` に残し、`register`・`tick`・`status` がその時刻まで待つ）、`core/runner.py`（一括の子の `fresh_ready` を親に集める）、`tests/test_freshness.py`、資料 |
| 使っている所 | `core/runner.py`（`run_job`・`run_batch`）、`app.py` の `_autoget_tick`（20秒ごと）、自動抽出（`core/autoget.py`） |
| 画面・API・DB・設定・BAT | 形は変わらない（`data/stale_state.json` に、項目ごとの「この時刻まで待つ」が増える。古い状態ファイルもそのまま読める） |
| 出力のファイル名・シート名・列 | 変わらない |
| 取得先への負荷 | 減る。きょう出ない分は取り直さない。出る見込みの時刻より前は取らない |
| 仲良し君・erume | 読む名前と列は同じ |
| 確かめたこと | TEST_REPORT（2026-12-24 KI-37） |
| 戻し方 | この PR を戻す |

## 2026-12-24 更新待ちの取り直しと、エラーの中身・代わりのファイルの表示を足す
| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`core/freshness.py`・`core/errorhelp.py`・`static/error-help.js`・テスト2本・`tools/check_errorhelp_ui.py`。変更：`core/runner.py`・`core/autoget.py`・`core/settings.py`・`core/preferences.py`・`app.py`・`templates/index.html`・`templates/fetch_results.html`・`.gitignore`・`tests/conftest.py`・`tests/test_autoget.py`・`tests/test_xls_and_lending.py`・資料 |
| 使っている所 | `run_job` は全モードが通る。更新の確認は一覧の8つのボタンと自動抽出だけ。失敗の記録は全モード。どちらも、中で失敗してもログに出すだけで取得は続ける |
| 画面・API・DB・設定・BAT | 画面：一括抽出と「取れなかった項目」に足した。API：1本足し、自動抽出の2本に項目を足した（今までの項目は同じ）。DB：変えていない。設定：2つ足し、`autoget_interval_min` の初期値を20→15（保存済みの値はそのまま）。BAT：変えていない |
| 出力のファイル名・シート名・列 | 変わらない。取り直しのときは、古かったファイルだけの出力が、新しい時刻の名前で増える |
| 取得記録（manifest） | 形は同じ。`results` の「失敗」が今までより多く残る（前は残っていなかった失敗も書くため）。取れなかった項目の画面の件数も増えることがある |
| 取得先への負荷 | 1ホスト1.5秒・並列なしは同じ。取り直しは古かったファイルだけ・15分に1回（下限10分）・1日40回まで。403・429 を受けたら取り直さない |
| 仲良し君・erume | 読む名前と列は同じ |
| 確かめたこと | TEST_REPORT（2026-12-24 更新待ち・エラーの中身） |
| 戻し方 | この PR を戻す。`data/stale_state.json` は残っても害はない |

## 2026-12-24 KI-34・KI-35・KI-36（原本の版・原本を読んだだけの銘柄の待ち・確かめる道具）を直す
| 項目 | 内容 |
|---|---|
| 変えたもの | `core/cache.py`（`find`：その日のいちばん新しい版）、`core/bulk.py`（`_save_raw`・`_same_raw`：同じ中身の版を増やさない）、`core/jpxquote.py`・`core/jquote.py`（原本を読んだだけの銘柄では待たない）、`tools/check_batch_stop_ui.py`（構成を設定から読む）、`tests/test_raw_reuse_newest.py`（新規）、資料 |
| 使っている所 | `cache.find`・`cache.load`：`core/bulk.py`（TOPIX区分）・`core/jaxquote.py`・`core/jpxdetail.py`・`core/jpxquote.py`・`core/jquote.py`・`core/kabutaiw.py`。`_save_raw`：原本を保存する全モード。一覧のボタン（`core/listbatch.py`）の JPX株価情報 |
| 画面・API・DB・設定・BAT | 変わらない |
| 出力のファイル名・シート名・列 | 変わらない |
| 原本 | 同じ日に中身が違えば、今までどおり時刻つきの版で両方残す。読むのはその日のいちばん新しい版（前は最初の版）。同じ中身を保存し直すと、その原本の更新時刻が今になる（新しいファイルは作らない）。版が1つの日は今までと同じ |
| 取得先への負荷 | 増えない。通信した銘柄のあとは今までどおり1.5秒以上待つ。待たなくなったのは通信しなかった銘柄のあとだけ。`_throttle` は触っていない |
| 仲良し君・erume | 読む名前と列は同じ。一覧の場中のボタンのあとに取った JPX株価情報が、その時点の値になる |
| 確かめたこと | TEST_REPORT（2026-12-24 KI-34〜36） |
| 戻し方 | この PR を戻す |

## 2026-12-24 一覧の8つのボタンと「更新されたら自動で抽出」を足す
| 項目 | 内容 |
|---|---|
| 変えたもの | 新規：`core/listbatch.py`・`core/autoget.py`・テスト2本・`tools/check_listbatch_ui.py`。変更：`core/settings.py`・`core/preferences.py`・`core/runner.py`・`core/bulk.py`・`core/jpxquote.py`・`core/jquote.py`・`app.py`・`templates/index.html`・資料 |
| 使っている所 | 一括の実行は今までの `run_batch`。`core/jquote.py` の日足の組み立ては `core/jpxquote.py` の `price_rows` に移した（JPXクオート詳細の結果は同じ） |
| 画面・API・DB・設定・BAT | 画面：一括抽出に枠を1つ足した。API：2本足した。DB：表と列は同じ。一覧のボタンで取ったときだけ、JPX株価情報の日足も株価の表に入る。設定：3つ足した（古い `settings.json` のままで動く）。BAT：変えていない |
| 出力のファイル名・シート名・列 | 変わらない |
| 取得先への負荷 | 1ホスト1.5秒・並列なし・403/429 で止まるのは同じ。自動抽出は初めはオフで、オンでも1つの取得先を見るのは20分に1回（下限10分） |
| 仲良し君・erume | 読む名前と列は同じ |
| 確かめたこと | TEST_REPORT（2026-12-24） |
| 戻し方 | この PR を戻す。`data/autoget_state.json` は残っても害はない |

## 2026-12-23 KI-33（取得済みの銘柄でも待っていた）を直す
| 項目 | 内容 |
|---|---|
| 変えたもの | `core/browser.py`（`BrowserSession.visits`：ページを開いた回数）、`core/runner.py`（`_run_browser`：ページを開いた銘柄だけで待ち・休止・作り直しを数える）、`tests/test_skip_no_wait.py`（新規）、資料 |
| 使っている所 | `core/scrapers.py`（最新データ・株価時系列・信用残高履歴。ここは変えていない）、`run_job`（画面・`cli.py`・一括の子） |
| 画面・API・DB・設定・BAT | 形は変わらない（設定 `sleep_min`・`bulk_every`・`recycle_every` の数え方だけが「ページを開いた銘柄」になる） |
| 出力のファイル名・シート名・列 | 変わらない |
| 取得先への負荷 | 変わらない。ページを開いた銘柄のあとは今までどおり2〜4秒待つ。飛ばした銘柄はもともとアクセスしていない |
| 仲良し君・erume | 読む名前と列は同じ。取得済みの銘柄が多い日ほど早く出そろう |
| 確かめたこと | TEST_REPORT（2026-12-23 KI-33） |
| 戻し方 | この PR を戻す |

## 2026-12-22 KI-32（内国株の選び方）を直す
| 項目 | 内容 |
|---|---|
| 変えたもの | `core/store.py`（`market_key` を足す・`filter_stocks`）、`tests/test_domestic_filter.py`（新規）、資料 |
| 使っている所 | `core/runner.py`（一括の対象銘柄）、`app.py`（画面の絞り込み・内国株式のみ）、`cli.py`（`--market`・`--domestic`・`stocks`） |
| 画面・API・DB・設定・BAT | 形は変わらない（DB は読むだけ。件数だけが正しい数に戻る） |
| 出力のファイル名・シート名・列 | 変わらない（行数が増える。行数が多いので分割保存になることがある＝前からの動き） |
| 取得先への負荷 | JPX株価情報が 45 → 約3,700 銘柄（設計どおりの数に戻る）。1.5秒の間隔・403/429 で止まるのは同じ |
| 仲良し君・erume | 読む名前と列は同じ。当日の4本値がほぼ全銘柄そろう |
| 確かめたこと | TEST_REPORT（2026-12-22 KI-32） |
| 戻し方 | この PR を戻す |

## 2026-12-20 KI-28（失敗の数え方）・KI-30（取説の目次）を直す
| 項目 | 内容 |
|---|---|
| 変えたもの | `core/chunk.py`（`retry_transient`・`record_failures`・`is_access_limit` を足す）、`core/jquants.py`（`fetch_jquants`）、`core/jquote.py`（`fetch_jquote`・`fetch_jquote_detail`・`_detail_from_html`）、`tools/build_manual.py`（見出しの飛び先・ページの中のリンク）、取説（`docs/manual.html`・`templates/_manual_body.html`）、テスト（`tests/test_build_manual.py` 新規・`tests/test_code_failures.py`）、資料 |
| 画面 | 取説のページ：本文の目次で見出しに飛ぶ。取得の終わりの一言：J-Quants・JPXクオート詳細・JPXクオート一括でも「失敗 N 件」が出る |
| API・DB・設定・BAT | 変わらない（DB は失敗の行が増えるだけで、表の形は同じ） |
| 出力のファイル名・シート名・列 | 変わらない（失敗は取得記録と画面にだけ出し、Excel にシートは足さない） |
| 取得先への負荷 | 減る方向：JPXクオート一括のページと JPXクオート詳細の詳細ページで、403・429 のあとは取りに行かない。取り直しは一時的なエラーの分だけ1回 |
| 仲良し君・erume | 影響なし（読むファイルは変わらない） |
| 確かめたこと | TEST_REPORT（2026-12-20 KI-28・KI-30 の修正） |
| 戻し方 | この PR を戻す |

## 2026-12-20 未確認だった2つの確認
| 項目 | 内容 |
|---|---|
| 変えたもの | docs/ の KNOWN_ISSUES（KI-28 の出どころ・KI-30 を足す）・TODO（T-24）・TEST_REPORT・CHANGELOG・CHANGE_IMPACT |
| プログラム | 変えていない |
| 画面・API・DB・設定・BAT・出力 | 変わらない |
| 仲良し君・erume | 影響なし |
| 確かめたこと | TEST_REPORT（2026-12-20 未確認だった2つ） |
| 戻し方 | この PR を戻す |

## 2026-12-20 資料の同期（改修指示書06）
| 項目 | 内容 |
|---|---|
| 変えたもの | README.md と docs/ の資料（USER_MANUAL・FEATURES・SPECIFICATION・ARCHITECTURE・TECHNICAL_REFERENCE・FILE_REFERENCE・KNOWN_ISSUES・CHANGELOG・RELEASE_NOTES・PROJECT_STATUS・TODO・ROADMAP・PROJECT_RULES・DECISIONS・TEST_REPORT）、取説（`docs/manual.html`・`templates/_manual_body.html` を README から作り直し）、`tests/test_docs_consistency.py`（新規）、SPEC_PROMPT.md のツリー（4-1）と数 |
| プログラム | 変えていない（`core/`・`app.py`・`cli.py`・BAT は触っていない） |
| 画面・API・DB・設定・BAT | 変わらない（取説のページの文だけ変わる） |
| 出力のファイル名・シート名・列 | 変わらない |
| 仲良し君・erume | 影響なし |
| 確かめたこと | TEST_REPORT（2026-12-20 資料の同期） |
| 戻し方 | この PR を戻す |

## 2026-12-20 改修指示書03を変更管理に組み込む
| 項目 | 内容 |
|---|---|
| 変えたもの | `docs/PROJECT_RULES.md`（6章・7章・8章と、5章に版の判定）、PR の雛形 `.github/pull_request_template.md`（新規）、`tests/test_change_rules.py`（新規）。DECISIONS（D-12）・DEVELOPMENT・CHANGELOG・FILE_REFERENCE・TEST_REPORT・PROJECT_STATUS・SPEC_PROMPT.md のツリー（4-1）と数 |
| プログラム | 変えていない（`core/`・`app.py`・`cli.py`・`templates/`・`static/`・BAT は触っていない） |
| 画面・API・DB・設定・BAT | 変わらない |
| 出力のファイル名・シート名・列 | 変わらない |
| 仲良し君・erume | 影響なし（出力を変えていない） |
| 確かめたこと | TEST_REPORT（2026-12-20） |
| 戻し方 | この PR を戻す |

## 2026-12-14 資料の点検と取得一覧の追加
| 項目 | 内容 |
|---|---|
| 変えたもの | docs/ の資料（取得一覧.md を追加。USER_MANUAL・TECHNICAL_REFERENCE・SECURITY・FEATURES・README・PROJECT_RULES・KNOWN_ISSUES・FILE_REFERENCE ほか）。SPEC_PROMPT.md のツリーに1行 |
| プログラム | 変えていない |
| 画面・API・DB・設定・BAT | 変わらない |
| 仲良し君・erume | 影響なし |
| 確かめたこと | TEST_REPORT（2026-12-14） |
| 戻し方 | この PR を戻す |

## 2026-12-13 管理資料の整備
| 項目 | 内容 |
|---|---|
| 変えたもの | `docs/` に資料を追加。`SPEC_PROMPT.md` を PR #137 に合わせて直した（ツリー・数・API・コマンド・設定の行） |
| プログラム | 変えていない |
| 画面・API・DB・設定・BAT | 変わらない |
| 仲良し君・erume | 影響なし |
| 確かめたこと | TEST_REPORT（2026-12-13） |
| 戻し方 | この PR を戻す |

## 前の変更（参考・Git の履歴から）
| PR | 影響したところ |
|---|---|
| #137 T_N_E | 設定2個・API 2本・コマンド1個・`core/tne.py`。出力の名前は変えていない |
| #136 IPO_1社1行 | シート・CSV を1つ足した。元の `jpx_新規上場銘柄一覧` は変えていない（テストで固定） |
| #135 一括起動 | BAT 4個・`tools/launcher.py`・`app.py`（終了の口・ロック・記録）・依存に psutil |
