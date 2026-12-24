# 変更の影響（CHANGE_IMPACT）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

変更のたびに1件書く。書き方は [PROJECT_RULES](PROJECT_RULES.md)。

## 2026-12-24 「ストップ高ストップ安予想 一覧」の一括7つ（KI-34・KI-35・KI-36 も直す）
| 項目 | 内容 |
|---|---|
| 変えたもの | `core/settings.py`（モード `batch_yoso_*` を7つ。`batch_screen_tickers`）、`core/runner.py`（飛ばすときの理由）、`app.py`・`cli.py`（一覧の一括に証券コードを渡す）、`templates/index.html`（欄・証券コード欄の出し入れ・目安）、`core/cache.py`（`find`：その日のいちばん新しい版）、`core/bulk.py`（`_save_raw`・`_same_raw`：同じ中身の版を増やさない。`fetch_kabutan_night`：`_included` で絞る）、`core/jpxquote.py`・`core/jquote.py`（原本を読んだだけの銘柄では待たない）、`tools/check_batch_stop_ui.py`（構成を設定から読む）、`tests/test_yoso_buttons.py`・`tools/check_yoso_ui.py`（新規）、資料 |
| 使っている所 | `cache.find`・`cache.load`：`core/bulk.py`（TOPIX区分）・`core/jaxquote.py`・`core/jpxdetail.py`・`core/jpxquote.py`・`core/jquote.py`・`core/kabutaiw.py`。`_save_raw`：原本を保存する全モード。`fetch_kabutan_night`：`kabutan_night` と一括（`batch`・カスタム一括） |
| 画面・API・DB・設定・BAT | 画面：モードの欄が1つ増える（ボタン7つ）。API：`/api/start` は `batch_yoso_*` のとき `tickers` を使う（ほかのモードは変わらない）。`cli.py run --mode batch_yoso_* --tickers` を使える。DB・設定のキー・BAT は変わらない |
| 出力のファイル名・シート名・列 | 変わらない（各モードがそれぞれのファイルを出す。一括のまとめは `抽出roid君1号_batch_<日時>.xlsx`） |
| 原本 | 同じ日に中身が違えば、今までどおり時刻つきの版で両方残す。読むのはその日のいちばん新しい版（前は最初の版）。同じ中身を保存し直すと、その原本の更新時刻が今になる（新しいファイルは作らない） |
| 取得先への負荷 | 増えない。通信した銘柄のあとは今までどおり1.5秒以上待つ（JPX株価情報・クオート詳細で待たなくなったのは、通信しなかった銘柄のあとだけ）。株探ランキングは一覧の一括では12種でなく8種だけ見る |
| 仲良し君・erume | 読む名前と列は同じ。`batch_stop`・`batch_stop_pre` は変えていない |
| 確かめたこと | TEST_REPORT（2026-12-24） |
| 戻し方 | この PR を戻す |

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
