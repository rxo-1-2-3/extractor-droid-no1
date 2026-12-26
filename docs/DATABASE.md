# データベース仕様（DATABASE）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

SQLite。本体のDBは `data/quantsniper.db`（`core/store.py`）。ほかに日証協の貸借（`data/jsda_lending.sqlite`）、空売り残高（`data/short_positions.sqlite`）、取得先別のDB（`data/by_source/`、`cli.py bysite` が本体DBから作る）。

- 書き込みは1ページ取るたびにすぐ（理念3）。同じ (銘柄, 日付) は上書き（UPSERT）。
- 同期フォルダ（OneDrive など）で WAL が使えないときは自動で切り替える（SPEC 第15章 #8）。
- 関係（外部キー）は張っていない。銘柄コード（`code`）でつなぐ。
- 作り方の正は `core/store.py` の `SCHEMA`。各表の意味は SPEC_PROMPT.md 第8章。

## 表と列（空のDBを作って PRAGMA table_info で数えたもの。★は主キー）


### data/quantsniper.db（`core/store.py`）、20表

| 表 | 列 |
|---|---|
| `acquisition_presets` | id（INTEGER）★、name（TEXT）、configuration（TEXT）、updated_at（TEXT） |
| `audit` | id（INTEGER）★、ts（TEXT）、email（TEXT）、dataset（TEXT）、mode（TEXT）、ip（TEXT）、ua（TEXT）、platform（TEXT）、lang（TEXT）、tz（TEXT）、screen（TEXT）、fp（TEXT）、nonce（TEXT）、job_id（TEXT）、verdict（TEXT）、flags（TEXT） |
| `bulk_files` | id（INTEGER）★、source（TEXT）、sheet（TEXT）、path（TEXT）、rows（INTEGER）、fetched_on（TEXT）、fetched_at（TEXT）、sha256（TEXT）、source_url（TEXT） |
| `failures` | job_id（TEXT）、code（TEXT）、reason（TEXT）、at（TEXT） |
| `fetch_errors` | id（INTEGER）★、job_id（TEXT）、mode（TEXT）、url（TEXT）、source（TEXT）、reason（TEXT）、at（TEXT） |
| `indicators` | code（TEXT）★、date（TEXT）★、name（TEXT）、payload（TEXT）、source（TEXT）、updated_at（TEXT） |
| `job_logs` | job_id（TEXT）★、mode（TEXT）、state（TEXT）、total（INTEGER）、done（INTEGER）、rows（INTEGER）、started_at（TEXT）、finished_at（TEXT）、logs（TEXT）、note（TEXT） |
| `jobs` | id（TEXT）★、mode（TEXT）、state（TEXT）、total（INTEGER）、done（INTEGER）、rows（INTEGER）、started_at（TEXT）、finished_at（TEXT）、file（TEXT）、note（TEXT） |
| `margin_detail` | code（TEXT）★、date（TEXT）★、payload（TEXT）、updated_at（TEXT） |
| `margins` | code（TEXT）★、date（TEXT）★、sell（REAL）、buy（REAL）、sell_wow（REAL）、buy_wow（REAL）、ratio（REAL）、updated_at（TEXT） |
| `market_fetch` | fetch_id（INTEGER）★、source_id（TEXT）、region（TEXT）、request_url（TEXT）、http_status（INTEGER）、content_type（TEXT）、fetched_at（TEXT）、content_sha256（TEXT）、byte_len（INTEGER）、parse_status（TEXT）、rows（INTEGER）、error（TEXT） |
| `market_raw` | fetch_id（INTEGER）★、source_id（TEXT）、raw（TEXT）、recorded_at（TEXT） |
| `market_record` | id（INTEGER）★、fetch_id（INTEGER）、source_id（TEXT）、region（TEXT）、session（TEXT）、trade_date（TEXT）、code（TEXT）、idx（INTEGER）、payload（TEXT）、recorded_at（TEXT） |
| `market_source` | source_id（TEXT）★、region（TEXT）、url（TEXT）、parser（TEXT）、url_status（TEXT）、enabled（INTEGER）、note（TEXT）、updated_at（TEXT） |
| `prices` | code（TEXT）★、date（TEXT）★、open（REAL）、high（REAL）、low（REAL）、close（REAL）、volume（REAL）、adj_close（REAL）、updated_at（TEXT）、source（TEXT） |
| `stocks` | code（TEXT）★、name（TEXT）、market（TEXT）、sector33（TEXT）、sector17（TEXT）、scale（TEXT）、listed_on（TEXT）、updated_at（TEXT） |
| `tv_screener` | code（TEXT）★、date（TEXT）★、payload（TEXT）、updated_at（TEXT） |
| `watch` | key（TEXT）★、seen_at（TEXT）、date（TEXT）、category（TEXT）、title（TEXT）、url（TEXT）、rule（TEXT）、label（TEXT）、mode（TEXT）、fired（TEXT）、job_id（TEXT）、note（TEXT） |
| `watch_runs` | id（INTEGER）★、at（TEXT）、feeds（INTEGER）、total（INTEGER）、hits（INTEGER）、new（INTEGER）、fired（TEXT）、error（TEXT） |
| `watchlist` | code（TEXT）★、note（TEXT）、added_at（TEXT） |

### data/jsda_lending.sqlite（`core/lendstore.py`）、4表

| 表 | 列 |
|---|---|
| `files` | name（TEXT）★、date（TEXT）、kind（TEXT）、rows（INTEGER）、src（TEXT）、loaded_at（TEXT） |
| `names` | code（TEXT）★、name（TEXT）、date（INTEGER） |
| `status` | date（INTEGER）★、rownum（INTEGER）★、cells（TEXT） |
| `weekly` | code（TEXT）★、kind（TEXT）★、market（TEXT）★、date（INTEGER）★、collateral（TEXT）★、m0（NUMERIC）、m1（NUMERIC）、m2（NUMERIC）、m3（NUMERIC）、m4（NUMERIC）、m5（NUMERIC）、m6（NUMERIC）、m7（NUMERIC）、m8（NUMERIC）、m9（NUMERIC）、m10（NUMERIC）、m11（NUMERIC） |

### data/short_positions.sqlite（`core/shortpos.py`）、2表

| 表 | 列 |
|---|---|
| `files` | name（TEXT）★、pub_date（TEXT）、rows（INTEGER）、loaded_at（TEXT） |
| `reports` | code（TEXT）★、name（TEXT）、seller（TEXT）★、seller_addr（TEXT）、trustee（TEXT）★、fund（TEXT）★、calc_date（TEXT）★、pub_date（TEXT）、ratio（REAL）、qty（INTEGER）、units（INTEGER）、prev_date（TEXT）、prev_ratio（REAL）、note（TEXT）、src（TEXT） |

## データの流れ
取得 → `output/raw/<日付>/` に原本 → 解析 → DB に保存 → 表（`output/`）→（T_N_E が有効なら）`T_N_E/抽出ロイド君out/Raw/<日付>原本`・`<日付>加工` に写す。詳しくは [ARCHITECTURE](ARCHITECTURE.md)。

## 変えるとき
[MIGRATIONS](MIGRATIONS.md) を見る。行を消す・列を消す・型を変える変更はしない。列を足すときは `init_db()` に `ALTER TABLE … ADD COLUMN` を足す（今までのやり方）。

## DB ではない状態のファイル（2026-12-24）
`data/autoget_state.json`：「更新されたら自動で抽出」が、取得先ごとの前回の見え方・最後に見た時刻・最後に取った時刻を覚えるファイル。DB の表と列は変えていない。消しても取ったデータは無くならない。

`data/stale_state.json`：更新待ち（どのファイルを・何回・次はいつ取り直すか）と、日付の無い表の前の営業日の指紋を覚えるファイル。消すと更新待ちが無くなるだけで、取ったデータは無くならない。

`data/shape_state.json`：表ごとの前の日々の行数と列名（いつもと違うかを見分けるため）。消すと、また3日分たまるまで見分けない。

`data/trigger_log.json`：時刻で動く自動取得が、動いた・見送った・動かなかったの記録（新しい400件）。消すと、これまでの記録が無くなるだけ。
