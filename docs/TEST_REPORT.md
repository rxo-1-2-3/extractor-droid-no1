# テスト結果（TEST_REPORT）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

**結果の書き方**：PASS（実行して合格）／FAIL（実行して不合格）／NOT TESTED（実行していない）／BLOCKED（この環境では実行できない）。コードを読んだだけで PASS にしない。

## 2026-12-13（main `e2a0b50` ＋ SPEC_PROMPT.md の資料修正のみ）・Linux（調査用の環境）

| # | 内容 | 方法 | 結果 |
|---|---|---|---|
| 1 | 全テスト | `python -m pytest -q` | **FAIL→再実行で PASS**：1,789 合格・2 不合格・2 飛ばし。不合格は `tests/test_launcher_e2e.py` の「一巡」「同時2回」で、同じ機械で別の本体（`app.py`）を動かしていたため。それを止めて `tests/test_launcher_e2e.py` だけ再実行し 9 合格 |
| 1b | 全テスト（資料を足したあと・別の本体なし） | `python -m pytest -q` | PASS（1,791 合格・2 飛ばし） |
| 2 | 自己点検 | `python tools/selfcheck.py` | PASS（NG なし・注意 0件） |
| 3 | 仕様書とコードの照合 | `python tools/factcheck.py` | **FAIL**（ツールが `IndexError` で止まる。KNOWN_ISSUES KI-01）。正規表現だけ直した一時的な写しでは 220/220 一致（写しは消した） |
| 4 | 画面41個 | 隔離した写し（ポート5797・取得系の設定オフ）を Playwright で開く | PASS（すべて 200・JSエラー無し）。外への読み込み2件を記録（KI-07） |
| 5 | 起動 | `python tools/launcher.py start`（隔離した写し） | PASS（OK 25・注意 1：.venv の外で動かしたため） |
| 6 | 点検 | `python tools/launcher.py health --quick` | PASS（OK 29・注意 1・NG 0） |
| 7 | 終了 | `python tools/launcher.py stop` | PASS（OK 6・NG 0・ポートが空いた） |
| 8 | BAT・PowerShell | Windows 実機 | **BLOCKED**（調査環境は Linux。PowerShell を入れるのも止められた） |
| 9 | 取得先からの実取得（全モード） | — | **NOT TESTED**（この調査では取得先に出ていない） |
| 10 | T_N_E への写し（Windows・デスクトップ） | — | **NOT TESTED**（テストでは一時フォルダで確認） |
| 11 | JPX上場会社詳細（3498）の解析 | 利用者が送った保存ページで | PASS（各区分の件数がページと一致） |
| 12 | JPXクオート詳細（3498）の解析 | 利用者が送った保存ページで | **FAIL**（値がすべて「-」・時系列0行。ページ自体が空の枠。KI-03） |

## 2026-12-14（main `f9b8a62` ＋ 資料の点検のみ）・Linux

| # | 内容 | 方法 | 結果 |
|---|---|---|---|
| 1 | 全テスト | `python -m pytest -q` | **FAIL**：1,790 合格・1 不合格・2 飛ばし。不合格は `tests/test_tne.py::test_mirror_raw_to_original_and_export_to_processed`。テストが日付 2026-12-13 を決め打ちしていて、ほかの日に動かすと必ず落ちる（KNOWN_ISSUES KI-13）。プログラムの不具合ではない。前日（2026-12-13）は合格 |
| 2 | 自己点検 | `python tools/selfcheck.py` | PASS（NGなし・注意 0件） |
| 3 | 仕様書とコードの照合 | `python tools/factcheck.py` | **FAIL**（KI-01 のまま止まる）。正規表現だけ直した一時的な写しでは 220/220 一致（写しは消した） |
| 4 | 資料の中のリンク | docs/*.md の相対リンクが実在するファイルを指すか、一時的なスクリプトで確認 | PASS（70本・壊れ 0） |
| 6 | 遠隔トリガーとフロント（member_front v2）の取り決め | フロントの Code.gs と同じ式（`ts.action.dataset.email.nonce` の HMAC-SHA256）で依頼を作り、写しの `core/remote.py` と Flask（一時的な DB）に通した。外には出ていない | **FAIL**：`/api/trigger` は 403 `bad signature`、`/api/data` は 404。action を抜いた v1 の署名なら 200（KNOWN_ISSUES KI-14） |
| 5 | 取得一覧の列 | 実際の出力ファイル（2026-12-07・2026-12-08）と抽出先台帳（2026-12-11）にあるものはそれと一致させた。それ以外はコードから。取得先で動かしてはいない | NOT TESTED（取得先での確認） |

## 2026-12-15（PR #142）・Linux

| # | 内容 | 方法 | 結果 |
|---|---|---|---|
| 1 | JPX クオート一括 の項目選択（直す前） | 画面の表の名前「JPXクオート一括」で3項目を選び、`fields.apply_frames` に「JPXクオート」の表を通した | **FAIL**：14列のまま（選択が効かない） |
| 2 | 同（直した後） | `tests/test_fields.py`（新しい名前・前の名前・両方・未選択の4通り） | PASS（31件）。直す前のコードでは新しいテストが3件 FAIL |
| 3 | 全テスト | `python -m pytest -q` | 1,795 合格・1 不合格・2 飛ばし。不合格は前からの `tests/test_tne.py`（日付 2026-12-13 の決め打ち。KI-13）だけ |

## 2026-12-15（抽出先台帳の作り直し）

| # | 内容 | 方法 | 結果 |
|---|---|---|---|
| 1 | 全取得先の台帳 | 利用者が Windows で `tools/audit_sources.py --group all` → `--report`（結果のCSVを受け取って中身を確かめた） | 622シート：取得できた 605・該当なし 16・取れなかった 1（`Japannext_2026-12-15_信用残高_合計`）。株探（ランキング・株価注意報）は利用者のパソコンでは取れた |
| 2 | コードの項目と台帳の照合 | `MODE_ITEMS` と台帳・JPXマスター の結合元（ログ）を比べた | 個別のシートとして無いもの24個。すべて理由が分かった（KI-15） |
| 3 | JPXマスター の列名の衝突 | 頭12文字が同じ名前の2表で `core/bulk.py` `_merge_by_code` を動かした | **FAIL**：後の表の値が入らない（KI-16） |

## 2026-12-15（分かっていないことの片付け）・Linux

| # | 内容 | 方法 | 結果 |
|---|---|---|---|
| 1 | JPXマスターの列名の衝突（KI-16） | `tests/test_jpx_merge_tags.py` | PASS（直す前のコードでは3件 FAIL） |
| 2 | JPXクオート詳細（KI-03） | 保存した公式JSONの見本で `tests/test_jquote_detail.py` | PASS。実物の取得は NOT TESTED（こちらから quote.jpx.co.jp は試さない） |
| 3 | Japannext 信用残高_合計 | 実物の配布を確かめた：TOTAL_CREDIT_BALANCE_20261211 は 404、20261204 は 200（11日前）。21日さかのぼるようにして `tests/test_stop_pipeline.py` | PASS |
| 4 | 直したあとのコードで7グループを取り直し | `tools/audit_sources.py`（JPXブラウザ描画・関連指数CSV・jindex・jpxnews・jscc・exstats・regional）→ `docs/抽出先台帳_追加確認_2026-12-15.csv` | 252シート・取得できた244・該当なし8・取れなかった0・**直すもの0** |
| 5 | 株探 情報系・Yahoo・J-Quants・Massive・株探チャート | — | BLOCKED（株探はこの環境に HTTP 405。鍵・銘柄の指定が要る）。`--group extra` を利用者のパソコンで |
| 6 | Alpha Vantage | 公式の見本の鍵 demo で IBM 日足 | 応答は Information 1列（見本の鍵の制限）。列の決まりはコード |
| 7 | 全テスト | `python -m pytest -q` | 1,831 合格・2 飛ばし（前からの `tests/test_tne.py` の日付決め打ち1件は外して実行。KI-13） |
| 8 | 仕様書とコードの照合 | `python tools/factcheck.py` | 223/223 合格 |

## 2026-12-15（PDFの表の列名）・Linux

| # | 内容 | 方法 | 結果 |
|---|---|---|---|
| 1 | PDFの統計表を文字の位置から読む | `tests/test_pdflayout.py`（こちらで作った見本PDF） | PASS（9件） |
| 2 | 実物のPDFで取り直し | `tools/audit_sources.py`（jpx_PDF・regional・jpx_browser ほか）→ `docs/抽出先台帳_追加確認_2026-12-15.csv` | 473シート・取得できた466・該当なし7・取れなかった0。読み直した表95枚のうち84枚は列名が全部付いた。11枚に名前の無い列が1〜7列残る（KI-18） |
| 3 | 元のシートの名前と列 | 元のシートを作る処理（`core/pdfparse.py`）は変えていない。読み直した版は `JPXマスター` に結合しない（取り直した `JPXマスター` の列に 月報・指数F の列が無いことを確かめた）。仲良し君が読むシートのうち取り直しに入るのは 市場指数 だけで、列は前の台帳と同じ。ほかは `tests/test_nakayoshi_contract.py` ほかで確かめた（全テストに含む） | PASS |
| 4 | 全テスト | `python -m pytest -q` | 1,839 合格・2 飛ばし・1 不合格（`tests/test_launcher_e2e.py` の同時起動の1件。単独で再実行して合格）。前からの `tests/test_tne.py` の日付決め打ち1件は外して実行（KI-13） |
| 5 | 仕様書とコードの照合 | `python tools/factcheck.py` | 223/223 合格 |
| 6 | 利用者のパソコンでの取得 | — | NOT TESTED（T-16） |

## 2026-12-16（崩れた列名の組み直し）・Linux

| # | 内容 | 方法 | 結果 |
|---|---|---|---|
| 1 | 見出しの組み直し | `tests/test_headers.py`（JAX・日証協・株式分布・信用取引現在高の形を写した表） | PASS（11件） |
| 2 | PDFの上下2つの表・年の繰り上げ・項目の付け直し | `tests/test_pdflayout.py` と、月報03 の実物（3-6(1) の 2023年：輸送用機器 2,112.83・サービス業 2,124.32。前は「水産・農林業(円)」「列17」に入っていた） | PASS |
| 3 | 実物で取り直し | `tools/audit_sources.py`（こちらから取れる24グループ。株探・JPX銘柄詳細・TradingView は除く）→ `docs/抽出先台帳_追加確認_2026-12-16.csv` | 729シート・取得できた716・該当なし12・取れなかった1（JAX_株式相場表：こちらからはアクセス制限）・直すもの3（JAX_株式相場表・文書の表2つ） |
| 4 | 列名の数え直し | 各シートの元と整形版のうち良いほうで、名前の無い列と切れ端の名前を数えた（`core/headers.py` の `score`） | 名前の無い列 581 → 305。崩れた列のあるシート 150 → 103（罫線から読んだ元の表など、読み直した版があるものを含む）。読み直した版も無く残るもの 57枚（KI-21） |
| 5 | 元のシートの名前と列 | 仲良し君が読むシートのうち、前の台帳と今回の両方にある10枚の列を比べた。ほかは `tests/test_nakayoshi_contract.py` | 同じ（PASS） |
| 6 | 全テスト | `python -m pytest -q` | 1,853 合格・2 飛ばし（前からの `tests/test_tne.py` の日付決め打ち1件と、不安定な起動のテスト1件は外して実行） |
| 7 | 仕様書とコードの照合 | `python tools/factcheck.py` | 223/223 合格 |
| 8 | 利用者のパソコンでの取得 | — | NOT TESTED（T-16） |

## 利用者の報告（この調査では確かめていない）
- 2026-12-13：「JPX株価情報・JPXクオート一括・JPXクオート詳細が動いた」（Windows）。

## 次に確かめること
[TODO](TODO.md) T-02（Windows 実機）・SPEC 第16章。
