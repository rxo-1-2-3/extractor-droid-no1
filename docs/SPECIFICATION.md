# 仕様書（SPECIFICATION）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。
> 2026-12-20：main `b029dda` までの変更（PR #152〜#159）に合わせて直した（[CHANGELOG](CHANGELOG.md)）。

**正は `../SPEC_PROMPT.md`**（約1,700行。`tools/factcheck.py` がコードと照合する）。ここは要約と索引。重ねて書くと食い違うので、細かい表は SPEC を見る。

## 目的
日本株のデータを、相手のサイトに迷惑をかけずに集め、失わずにため、表で取り出す。ストップ高安予想（仲良し君）の材料を作る。

## 理念（SPEC 第1章。すべてに優先）
1. 相手のサーバーを壊さない（1回ごとに最低1.5秒待つ・並列化しない・制限を受けたら止まる）
2. 公式の配布ファイルがあればスクレイピングしない
3. 取ったデータは絶対に失わない（1ページごとに保存）
4. 同じものを二度取りに行かない
5. ローカル完結（127.0.0.1 だけ・外に送らない・ログインを作らない）

## 守る約束（利用者との約束。2026-12-13 の会話で確認）
- 仲良し君が読むファイル名・シート名・列名を変えない。見出しを直すときは新しい列・新しいシート・別のファイルとして足す。
- `output/manifest/` の取得記録（`extractor-manifest/1`）を毎回出す。失敗も「失敗」として残す。（JPX銘柄詳細・JPX株価情報は 2026-12-16 から、J-Quants・JPXクオート一括・JPXクオート詳細は 2026-12-20 から守れている：KI-24・KI-28）
- 403・405・429 を受けたら、ヘッダーを変えるなどして回り込まない。サイト巡回の道具（`tools/site_crawl.py`）は、robots.txt が 403/429/5xx ならそのサイトに入らない（robots.txt を見るのはこの道具だけ）。止まり方の詳しいことは [SECURITY](SECURITY.md)。

## 索引

| 知りたいこと | SPEC | docs |
|---|---|---|
| 必要なもの | 第3章 | [DEPENDENCIES](DEPENDENCIES.md) |
| 全ファイル | 第4章 | [FILE_REFERENCE](FILE_REFERENCE.md) |
| モード | 第5章 | [FEATURES](FEATURES.md) |
| データの流れ | 第6章 | [ARCHITECTURE](ARCHITECTURE.md) |
| 規格（コード・日付・ファイル名） | 第7章 | [TECHNICAL_REFERENCE](TECHNICAL_REFERENCE.md) |
| DB | 第8章 | [DATABASE](DATABASE.md) |
| 取得先ごとの仕様 | 第9章 | — |
| API | 第10章 | [API_REFERENCE](API_REFERENCE.md) |
| コマンド | 第11章 | [API_REFERENCE](API_REFERENCE.md) |
| 設定 | 第12章 | [CONFIGURATION](CONFIGURATION.md) |
| 作成途中 | 第14章 | [TODO](TODO.md)・[ROADMAP](ROADMAP.md) |
| 起きた問題と対策 | 第15章 | [TROUBLESHOOTING](TROUBLESHOOTING.md) |
| 未確認 | 第16章 | [TEST_REPORT](TEST_REPORT.md) |
| あえて採用しないもの | 第19章 | [DECISIONS](DECISIONS.md) |

## 入力と出力
- 入力：証券コード（4桁＋英字の新コード `130A` など・5桁の優先株）、または「全銘柄」「内国株式のみ」「業種」などの絞り込み。手持ちの CSV・Excel の取り込み。
- 出力：`output/` の Excel・CSV・JSON・Parquet、`output/raw/<日付>/` の原本、`output/manifest/` の取得記録、T_N_E への写し。
