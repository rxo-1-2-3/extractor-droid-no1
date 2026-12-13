# 技術資料（TECHNICAL_REFERENCE）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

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
| 原本の再利用 | `core/cache.py` | 同じ日の同じ原本があれば取りに行かない |
| 続きから | `core/chunk.py`・`output/resume/` | 止まったところから再開。失敗した銘柄は「済み」にしない |
| 画面出力の記録 | `core/consolelog.py` | `logs/server_YYYYMMDD.log`。時刻付き・秘密の値は `***`・14個まで |
| 起動の管理 | `core/runfile.py` | `run/server.json`（pid・合言葉・開始時刻）、`run/server.lock` |
| 起動・終了・点検 | `tools/launcher.py` | 標準ライブラリだけで動く。`logs/launcher.log`（1MB・5世代） |
| T_N_E | `core/tne.py` | 同じドライブならハードリンク、違えば写し。`T_N_E` フォルダがある時だけ |

## 環境変数
| 名前 | 用途 |
|---|---|
| `EDN1_PORT` | 待ち受けポート（既定5000。試験用） |
| `EDN1_LOG_DIR` | 画面出力を残すフォルダ（start_all.bat が渡す） |
| `EDN1_LAUNCHED_BY` | 誰が起動したか（start_all.bat が渡す） |

## 裏で動くもの
- 取得のスレッド（1つ）、終了の見張り（`_shutdown_worker`）、予約実行（`_scheduler_loop`。二重起動の時は動かさない）。
