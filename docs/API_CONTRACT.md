# API 契約 v2 ── フロント(A) ⇄ 抽出ロイド君(B)

両プロジェクトが守る唯一の取り決め。ここを変えるときは両側同時に直す。
（A = member_front：Googleサイト＋Apps Script。B = このリポジトリの `core/remote.py`）

- v2 変更点：`action` を追加（署名対象）、受取用 `POST /api/data` を追加。
- v2.1（2026-12-11）：B側の実装に合わせて追記。`too_large` を追加、`busy` の意味を実態に合わせた、
  短命URLの経路 `GET /api/data/file/<token>`・B側の環境変数・トンネルの関所を明記。署名・リクエストの形は v2 のまま。

## エンドポイント
| action | メソッド・パス | 用途 |
|---|---|---|
| `run` | `POST {API_BASE}/api/trigger` | 抽出ロイド君を動かして取得（バックグラウンド起動・即応答） |
| `get` | `POST {API_BASE}/api/data` | 抽出済みデータを受け取る（最新の成果物を返す） |
| （get の続き） | `GET {API_BASE}/api/data/file/<token>` | 大きい成果物の短命ダウンロード。`/api/data` が `url` で返したときだけ使う |

Content-Type: `application/json; charset=utf-8`
`API_BASE` はフロントの ScriptProperty（例 `https://xxxx.example.com`、Cloudflare Tunnel）。

## リクエスト（Apps Script サーバ側 → B）共通
```json
{
  "ts": 1730000000,             // UNIX秒。±300秒以内のみ受理
  "action": "run",              // "run" | "get"。パスと一致しなければ拒否
  "dataset": "A",               // 汎用ID（実モード対応表はB側のみ）
  "email": "member@example.com",// Session.getActiveUser().getEmail()（改ざん不可）
  "nonce": "uuid-v4",           // 1回限り
  "device": { "ua": "...", "platform": "...", "lang": "ja", "tz": "Asia/Tokyo",
              "screen": "1920x1080", "fp": "sha256-hex", "devtools_suspect": false },
  "sig": "base64(HMAC_SHA256(secret, base))"
}
```

### 署名ベース文字列（厳守・両側一致）
```
base = ts + "." + action + "." + dataset + "." + email + "." + nonce
sig  = base64( HMAC_SHA256(SHARED_SECRET, base) )     // UTF-8
```
- `SHARED_SECRET` は Apps Script の ScriptProperty と B の環境変数で同一値。
  B側の変数名は `TRIGGER_SECRET`（`SHARED_SECRET` という名前でも読む）。
- `device` は署名対象外（監査用・改ざんされ得る前提でログのみ）。

## 権限の分担
- **ボタン単位の権限（誰がどのボタンを押せるか）はフロントが管理・判定**（管理者UI→ScriptProperty `MEMBERS`）。
  署名はApps Scriptサーバ側でしか作れないため、フロントを通らないリクエストは届かない。
- B は多層防御として **email 許可リスト**とレート制限を必ず持つ（フロント側の誤設定・漏洩時の保険）。
  許可リスト（`REMOTE_ALLOW_EMAILS`）が**空なら全員拒否**。

## レスポンス
### run（即時。完了は待たない）
```json
{ "ok": true, "job_id": "xxxxxxxx", "accepted": true, "dataset": "A" }
```
### get
```json
{ "ok": true, "dataset": "A", "filename": "dataset_A_20261030_1200.xlsx",
  "mime": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "updated_at": "2026-10-30 12:00", "content_b64": "..." }
```
- 「最新の成果物」＝その dataset の実モードで、最後に終わった（done／一部失敗の blocked）ジョブのファイル。
  一括系のモードは要約1枚では中身が無いので、**その回の各ステップのファイルと要約を zip に束ねて**返す。フォルダ出力も zip。
- `filename` は `dataset_<ID>_<終了日時>.<拡張子>`。実モード名・Bの実ファイルパスは返さない。
- `content_b64` は **10MB程度まで**（B側 `REMOTE_DATA_MAX_MB`）。超える場合は代わりに `"url": "https://..."`
  （短命の署名付きダウンロードURL。既定5分）を返す。B側に公開ベース（`REMOTE_PUBLIC_BASE`）が無ければ `too_large`。
- フロントはファイル名をサニタイズし、ブラウザでダウンロードさせる。

### エラー（共通）
```json
{ "ok": false, "error": "forbidden|bad signature|expired|replay|rate_limited|unknown_dataset|bad_action|not_ready|busy|too_large|bad request|internal" }
```
| error | HTTP | 意味 |
|---|---|---|
| `expired` | 400 | `ts` が ±300秒の外 |
| `bad request` | 400 | `ts` が数字でない等 |
| `bad signature` | 403 | 署名不一致（v1 の署名＝`action` なしもここ） |
| `bad_action` | 400 | `action` とパスが不一致 |
| `replay` | 409 | `nonce` の再使用 |
| `forbidden` | 403 | 許可リストに無い（空なら全員） |
| `rate_limited` | 429 | 同一email の回数超過（run と get の合計） |
| `unknown_dataset` | 400 | 対応表に無い／遠隔では動かせないモードに対応付けられている |
| `busy` | 409 | run：抽出ロイド君が別のジョブを実行中（1度に1つしか動かさない） |
| `not_ready` | 404 | get：まだ成果物が無い |
| `too_large` | 413 | get：上限を超え、短命URLも出せない |
| `internal` | 500 | B側の想定外の失敗（中身は返さず監査にだけ残す） |

## B側の必須動作（両エンドポイント共通）
1. `ts` ±300秒 → 外なら `expired`
2. `sig` 検証（上記 base）→ `bad signature`
3. `action` とパスの一致 → `bad_action`
4. `nonce` 重複拒否（10分キャッシュ）→ `replay`
5. `email` 許可リスト → `forbidden`（記録はする）
6. レート制限（既定：同一email 60秒で5回。run と get の合計）→ `rate_limited`
7. `dataset` → 内部モード対応付け → `unknown_dataset`
8. 監査ログ記録（全経路）
9. run：ジョブをバックグラウンド起動して即 `ok`（完了時の結果は既存 gsink でスプレッドシートへ＋成果物を保存）
   get：対応 dataset の最新成果物を返す（無ければ `not_ready`）

## B側の環境変数
| 変数 | 既定 | 内容 |
|---|---|---|
| `TRIGGER_SECRET` | なし（必須） | フロントの `SHARED_SECRET` と同じ値。`SHARED_SECRET` という名前でも読む |
| `REMOTE_ALLOW_EMAILS` | なし（必須） | 許可メール（カンマ区切り）。空なら全員拒否 |
| `REMOTE_DATASET_MAP` | `{"A":"batch_jpx","B":"taisyaku","C":"merge"}` | dataset → 実モード（JSON） |
| `REMOTE_RATE_MAX` / `REMOTE_RATE_WIN` | 5 / 60 | レート制限 |
| `REMOTE_DATA_MAX_MB` | 10 | get で本体を直接返す上限 |
| `REMOTE_PUBLIC_BASE` | なし | 上限超えで返す短命URLの頭（`https://` のみ） |
| `REMOTE_URL_TTL` | 300 | 短命URLの有効秒 |

## トンネルの関所
B本体の画面と `/api/*` は認証なしのローカル専用。Cloudflare 経由（`CF-Connecting-IP` 付き）の依頼は
`/api/trigger`・`/api/data`・`/api/data/file/<token>` 以外を 403 で止める（`app.py` の `_tunnel_guard`）。
トンネル側の ingress でも同じ3つに絞ること（二重に止める）。

## 監査ログ（B側 SQLite `audit`）
| 列 | 内容 |
|---|---|
| id / ts | 受信時刻 |
| email | 誰が |
| action | run / get（パス側） |
| dataset / mode | 何を（汎用ID / 実モード） |
| ip | `CF-Connecting-IP` |
| ua / platform / lang / tz / screen / fp | デバイス情報 |
| nonce / job_id | 突合キー（get は渡した成果物のジョブ） |
| verdict | accepted / forbidden / replay / rate_limited / bad_sig / expired / bad_request / bad_action / unknown_dataset / not_ready / busy / too_large / error |
| flags | devtools_suspect・allowlist_empty・size=… 等 |

※ フロント側にも直近60件の簡易操作ログ（ログイン・押下・拒否・管理操作）があるが、正本はB側。

## データセットID 対応表（B側のみ保持。フロントには置かない）
既定は `core/remote.py` の `_DEFAULT_MAP`。環境変数 `REMOTE_DATASET_MAP` で差し替える。
証券コード入力の要らないモードだけを対応付けること（要るモードは `unknown_dataset`）。
