# データ移行（MIGRATIONS）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

## 今のやり方
移行用の番号付きファイルは無い。起動時の `core/store.py` `init_db()` が、表が無ければ作り、足りない列を `ALTER TABLE … ADD COLUMN` で足す。**消す・型を変える移行は無い**。

## 今までに足した列（コードから）
| 表 | 足した列 | 理由（コードの説明） |
|---|---|---|
| `stocks` | `STOCK_EXTRA_COLS` の列 | 旧版のDBに後から足す |
| `indicators` | `source` | 取得元（Y=Yahoo／J=JPXクオート） |
| `prices` | `source` | 取得元（Y／J）。同じ (code, date) は J を優先 |
| `bulk_files` | `sha256`・`source_url` | 原本の素性（来歴） |
いつ足したかは Git の履歴で追える（この資料では日付を確かめていない）。

## 旧型フォルダからの取り込み
`cli.py import` など。作者の環境では再実行していない（SPEC 第14章 #7）。

## これから変えるとき
1. 先に `python cli.py backup`。
2. 列は足すだけ。消さない・名前を変えない（仲良し君や画面が読む）。
3. `init_db()` に追加し、古いDBで起動するテストを足す。
4. [DATABASE](DATABASE.md)・SPEC 第8章・CHANGELOG を直す。
5. 戻し方を書く（列を足すだけなら、控えから戻せば元どおり）。
