# 全体構成（ARCHITECTURE）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。
> 2026-12-20：main `b029dda` までの変更（PR #152〜#159）に合わせて直した（[CHANGELOG](CHANGELOG.md)）。

```
ブラウザ（127.0.0.1:5000）
   │  画面（templates/・static/）
   ▼
app.py（Flask。画面とAPIの入口。業務処理は書かない）  ←→  cli.py（コマンド・予約実行）
   │
   ├─ core/runner.py ・ core/jobs.py   取得の実行（1度に1つ。止める・続きから）
   │      ├─ core/bulk.py              公式配布・HTML表・公開APIの一括（43モード）
   │      ├─ core/batch系・browser系    Yahoo などのページ（Playwright）
   │      ├─ core/jpxquote.py ほか      取得先ごとのモジュール（SPEC 第9章）
   │      └─ core/cache.py             原本の再利用（理念4）
   ├─ core/store.py ・ lendstore.py ・ shortpos.py   SQLite（理念3）
   ├─ core/exporter.py                表の書き出し（Excel・CSV・JSON・Parquet）
   ├─ core/manifest.py                取得記録 extractor-manifest/1
   └─ core/tne.py                     T_N_E への写し（原本・加工）
```

## 起動と終了（PR #135）
```
start_all.bat → tools/launcher.py start
   ├ 準備が足りなければ setup/launch.ps1 -SetupOnly（.venv・ライブラリ・Chromium）
   ├ app.py を起動（EDN1_LOG_DIR で画面出力を logs/server_日付.log にも残す）
   │     app.py は run/server.lock（OSのロック）で二重起動を防ぎ、run/server.json に pid・合言葉を書く
   └ /api/version が返るまで待ってからブラウザを開く
stop_all.bat → tools/launcher.py stop
   └ /api/shutdown（合言葉）→ 取得中なら区切りまで待つ → 終了。止まらなければ pid で止める
health_check.bat → tools/launcher.py health（何も変えない・取得先には出ない）
```

## 取得の流れ（1回分）
1. 画面かコマンドからモードと銘柄を受ける（`/api/start`）。別の取得が動いていれば断る（409）。起動したあとで `app.py`・`core/*.py` が入れ替わっていたら、取得を始めずに起動し直すよう知らせる（`core/version.py`・KI-25）。
2. 1件ごとに：最低1.5秒待つ（ホストごと）→ 取る → 原本を `output/raw/<日付>/` に保存 → 解析 → DB に保存。最新データ・株価時系列・信用残高履歴で取得済みの銘柄は、ページを開かずに飛ばし、待たずに次へ進む（KI-33）。その日の原本があれば通信せずに読む（同じ日に取り直して版が分かれていれば、いちばん新しい版。2026-12-24〜・KI-34）。JPX株価情報・JPX クオート詳細は、原本を読んだだけの銘柄では待たない（2026-12-24〜・KI-35）。
3. 403/429 や WAF の検知で止まる（理念1）。連続失敗でも打ち切る。JPX銘柄詳細・JPX株価情報・J-Quants・JPXクオート詳細・JPXクオート一括では、一時的なエラー（5xx・接続の切断など）で取れなかった銘柄（ページ）を最後に1回だけ取り直し、だめなら「失敗」として取得記録に残す（`core/chunk.py`・KI-24・KI-28）。
4. 終わったら表を書き出し、取得記録を出し、T_N_E が有効なら写す。

## 自動で抽出する流れ（2026-12-24）
`app.py` の `_scheduler_loop`（20秒ごと）→ `_autoget_tick` → `core/autoget.py` の `tick`（時刻と間かくを見る → 取得先を1回だけ見る → 前と違えば頼む）→ 画面と同じ入口で取得を1つ始める。ほかの取得が動いていれば待つ。一覧の8つのボタンの中身は `core/listbatch.py`、実行は今までの一括と同じ `core/runner.py` の `run_batch`。

更新待ち：`core/runner.py` が取得を1つ終えるたびに `core/freshness.py` の `check` で日付（狙う日の分が出る見込みの時刻 `PUBLISH` と比べる）か中身を見る → 全部終わったら `register` が `data/stale_state.json` に書く → `_autoget_tick` が `tick` を呼び、15分たっていれば同じ一括モードを、古かったファイルだけに絞って動かす。

いつもと違う中身：`check` の中から `core/oddshape.py` を呼び、`data/shape_state.json` にある前の3日分の行数と列に比べる。違っていれば更新待ちと同じ流れで取り直す（4回まで）。

完了の判定：モードが表を返す → `core/outcome.py` の `judge` が、表の中身と取得記録の「失敗」から done／partial／error と理由を決める → `core/manifest.py` の `finish` が取得記録と `相場日一覧.csv`（`core/marketdate.py`）を書く → T_N_E に写す。

エラーの中身：`core/runner.py` → `core/errorhelp.py` の `capture`（取得記録に失敗を足す）→ 画面が `/api/errors/detail` を読む → `load` が取得記録・抽出先台帳・保存済みの出力から答える（通信しない）。

## ほかのツールとの関係
| ツール | 関係 |
|---|---|
| 仲良し君（予想） | 抽出ロイド君の `output/`（または `T_N_E/抽出ロイド君out/`）を名前と列名で読む |
| erume（配信） | 仲良し君の `T_N_E/仲良し君out/提供画像/` を読む。抽出ロイド君とは直接つながらない |

## 外とのつながり
- 取得先（JPX・日証金・日証協・PTS・Yahoo など。一覧は `抽出先台帳_2026-12-15.md`）
- 任意：J-Quants・Alpha Vantage・Massive・EDINET・e-Stat（APIキー・ID）、Hyperliquid（キー不要・読むだけ）、アラートの Webhook、Google の受け皿（`apps_script_gsink.gs`）。初期値はすべてオフ。
