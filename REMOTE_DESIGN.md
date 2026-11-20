# 抽出ロイド君1号 ── 遠隔運用化 設計書（Remote + ログイン + Google保存）

本書は「抽出ロイド君1号」を**ログイン付きの遠隔サイト**として動かし、抽出結果を
**Googleドライブ/スプレッドシートに Apps Script 経由で任意シートへ書き込む**ための設計である。
既存の理念（公式優先・取得間隔1.5秒厳守・429/403停止・原本保存・認証/Cookie/IP回避なし・データを捨てない）は**遠隔化後も全て維持**する。


> 現行コードにはApps Scriptへの送信と、`core/web_auth.py` によるオーナー1名用の任意認証があります。ブラウザはHTTP認証、機械からの遠隔トリガーはHMAC認証を使います。運用の設定方法は[READMEのHTTPS遠隔運用](README.md#https遠隔運用オーナー1名)に記載しています。外部HTTPSからGoogle保存までの実環境テストは未実施です。以下には当初の設計案も掲載しています。

---

## 0. 結論（できるか）

技術的にはすべて実現可能。難所は「作れるか」ではなく「**公開しても安全に保つか**」。
ポイントは3つ:

1. 公開APIを**必ず認証の後ろに隠す**（遠隔認証を設定したときに適用）。
2. 取得は**サーバIPから**になるため、取引所WAFに弾かれやすい＝1.5秒間隔＋429/403停止は死守。
3. Google保存は**Apps Script Web App(doPost)** を受け皿にすると、Python側にGoogle認証を持たずに済み、「任意シートに乗せる」が綺麗に実現できる。

---

## 1. 全体アーキテクチャ

```
[利用者ブラウザ]
   │  HTTPS + ログイン(セッション)
   ▼
[公開サーバ : Flask(抽出ロイド君1号) + gunicorn + nginx(TLS)]
   │  1) 認証済みユーザが「どのデータを抽出するか」を選ぶ（既存ポータルUI）
   │  2) 既存エンジンで取得（公式優先・1.5s・429/403停止・原本=raw保存）
   │  3) 結果(CSV/JSON) ＋ 宛先(スプレッドシートID・シート名) を
   ▼       HMAC署名付きで POST
[Google Apps Script Web App (doPost)]
   │  4) 署名検証 → 指定スプレッドシートの指定シートへ書き込み
   ▼       （無ければシート作成／Driveにファイル作成も可）
[Googleスプレッドシート / ドライブ]
```

役割分担:

| 層 | 技術 | 役割 |
|---|---|---|
| 認証・UI | Flask + Flask-Login | ログイン、抽出メニュー（既存ポータル流用） |
| 取得エンジン | 既存 core/* | 変更なし（理念そのまま） |
| 送信 | 既存 export ＋ 新 `gsink.py` | 結果を Apps Script へ HMAC 署名 POST |
| 保存 | Apps Script Web App | 任意スプレッドシート・任意シートへ書込 |
| 配信 | nginx + Let's Encrypt | HTTPS 終端・リバースプロキシ |
| 常駐 | gunicorn + systemd | プロセス常駐・自動再起動 |

---

## 2. セキュリティ設計（理念との整合）

遠隔化で増える露出面を、次で塞ぐ。

### 2.1 認証（必須）
- `Flask-Login` でセッションログイン。パスワードは `werkzeug.security.generate_password_hash`（bcrypt/scrypt）で保存。平文禁止。
- **全ての `/api/*` と抽出ページに `@login_required` を付ける**（現状は無認証なので最優先）。
- ログイン試行の**レート制限**（失敗5回/10分でロック）。
- セッションCookieは `Secure` + `HttpOnly` + `SameSite=Lax`、`SECRET_KEY` は環境変数。
- 可能なら**TOTP 2要素**（pyotp）を後で追加。

### 2.2 通信
- **HTTPS必須**（nginx + Let's Encrypt）。HTTPは301で叩き返す。
- Flask 自体は `127.0.0.1:5000` で待受け、外部公開は nginx 経由のみ（直叩き禁止）。

### 2.3 取得側（理念の維持）
- `_throttle` のホスト別1.5秒ゲート、`_get` の429/403→停止、受信サイズ上限、ZIP爆弾ガード、`fetch_public_url` のSSRF(IPピン止め)は**そのまま有効**。遠隔でも挙動は同じ。
- サーバIPブロック対策は「**回避しない**」が原則。弾かれたら止める。並列化しない。

### 2.4 Google送信
- Apps Script の URL は秘匿。リクエストに**HMAC-SHA256署名**（共有シークレット＋タイムスタンプ）を付け、Apps Script側で検証（リプレイ防止に5分の有効期限）。
- 書込先スプレッドシートは**利用者が所有するものだけ**。Apps Script は利用者自身の権限で動くので、第三者のシートには触れない。

### 2.5 秘密情報の管理
- すべて**環境変数**（`.env` は配布物に含めない）。`SECRET_KEY` / `GSCRIPT_URL` / `GSCRIPT_SECRET` / ログイン情報。

---

## 3. Google連携の詳細（受け皿＝Apps Script）

### 3.1 なぜ Apps Script Web App 方式か
- Python 側に Google OAuth / サービスアカウント鍵を**持たなくてよい**（鍵漏洩リスクを避けられる）。
- Apps Script は**利用者の権限**で動くので「自分のドライブ/スプレッドシートの任意シート」に自然に書ける＝要望そのもの。
- 代替案（Python から Sheets API 直叩き）は、サービスアカウント作成・API有効化・対象シート共有が必要で手数が多い。まずは Apps Script 方式を推奨。

### 3.2 Apps Script 側（doPost）の雛形

```javascript
// Apps Script（スプレッドシートに紐付け or スタンドアロン）→「デプロイ > ウェブアプリ」
// 実行するユーザー: 自分 / アクセス: 全員（検証はHMACで行う）
const SECRET = PropertiesService.getScriptProperties().getProperty('SHARED_SECRET');

function doPost(e) {
  try {
    const body = JSON.parse(e.postData.contents);
    // --- HMAC 署名検証（ts が5分以内 & sig 一致） ---
    const now = Math.floor(Date.now() / 1000);
    if (Math.abs(now - body.ts) > 300) return _ng('expired');
    const base = body.ts + '.' + body.spreadsheetId + '.' + body.sheet + '.' + body.csv.length;
    const sig = Utilities.base64Encode(
      Utilities.computeHmacSha256Signature(base, SECRET));
    if (sig !== body.sig) return _ng('bad signature');

    // --- 書き込み先 ---
    const ss = SpreadsheetApp.openById(body.spreadsheetId);
    let sh = ss.getSheetByName(body.sheet) || ss.insertSheet(body.sheet);
    if (body.mode === 'replace') sh.clear();           // replace / append

    // --- CSV を2次元配列にして一括書込（高速） ---
    const rows = Utilities.parseCsv(body.csv);
    if (rows.length) {
      const startRow = (body.mode === 'append') ? sh.getLastRow() + 1 : 1;
      sh.getRange(startRow, 1, rows.length, rows[0].length).setValues(rows);
    }
    return _ok({written: rows.length, sheet: body.sheet});
  } catch (err) {
    return _ng(String(err));
  }
}
function _ok(o){o.ok=true; return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);}
function _ng(m){return ContentService.createTextOutput(JSON.stringify({ok:false,error:m})).setMimeType(ContentService.MimeType.JSON);}
```

設定手順（Google側）:
1. 対象スプレッドシートを開く → 拡張機能 > Apps Script。
2. 上記を貼り、`プロジェクトの設定 > スクリプトプロパティ` に `SHARED_SECRET` を登録。
3. デプロイ > 新しいデプロイ > ウェブアプリ（実行:自分 / アクセス:全員）→ **URLを控える**。
4. そのURL(`GSCRIPT_URL`)とシークレット(`GSCRIPT_SECRET`)を Flask の環境変数へ。

### 3.3 Flask 側の送信（新規 `core/gsink.py` 雛形）

```python
import base64, hashlib, hmac, json, time, urllib.request
from .settings import GSCRIPT_URL, GSCRIPT_SECRET   # 環境変数から

def push_to_sheet(df, spreadsheet_id, sheet, mode="replace", timeout=30):
    """DataFrame を CSV 化し、Apps Script Web App へ HMAC 署名付きで送る。"""
    csv = df.to_csv(index=False)
    ts = int(time.time())
    base = f"{ts}.{spreadsheet_id}.{sheet}.{len(csv)}"
    sig = base64.b64encode(
        hmac.new(GSCRIPT_SECRET.encode(), base.encode(), hashlib.sha256).digest()).decode()
    body = json.dumps({"ts": ts, "spreadsheetId": spreadsheet_id, "sheet": sheet,
                       "mode": mode, "csv": csv, "sig": sig}).encode()
    req = urllib.request.Request(GSCRIPT_URL, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())
```

UI 側（抽出画面）に追加する入力:
- 「送信先」= ローカル保存 / **Google** のラジオ
- Google選択時: **スプレッドシートID**（URLの `/d/●●●/` 部分）、**シート名**、追記/置換（append/replace）
- 実行完了後、`export` の結果 DataFrame を `push_to_sheet()` で送信。

> ドライブに「ファイルとして」置きたい場合は、Apps Script に `DriveApp.createFile(...)`
> の分岐を足せば、xlsx/CSVをドライブ直下や指定フォルダに作成できる（同じdoPostに `target:"drive"` を追加）。

---

## 4. ホスティングの選択肢

| 方式 | 向き | Playwright(Yahoo) | 月コスト目安 | 備考 |
|---|---|---|---|---|
| **小型VPS**（さくら/ConoHa/Lightsail等 1–2GB） | ◎ 推奨 | ◯（Chrome常駐可・重い） | 約500–1,000円 | 自由度高。systemd+nginx+certbot |
| PaaS（Render/Railway等） | △ | ×〜△（制限多い） | 無料〜 | 常時起動・バックグラウンド取得に制約 |
| 自宅サーバ＋DDNS | ◯ | ◎ | 電気代のみ | 自宅IP維持＝ブロックされにくい利点。ルータ公開の手間 |

推奨: **小型VPS**（1GB以上）。Yahoo系を使わない（公式DL中心）なら最小構成でよい。
「自宅IPの方が弾かれにくい」ため、**自宅サーバ＋DDNS＋HTTPS**も有力（取得安定性は最良）。

常駐構成（VPS例）:
```
nginx(443 TLS) → gunicorn(127.0.0.1:5000, workers=2) → Flask(app.py)
systemd で gunicorn を常駐・自動再起動。certbot で証明書自動更新。
```

---

## 5. 実装手順（段階的・各段階で動作確認）

| 段階 | 成果物 | 内容 | 確認 |
|---|---|---|---|
| **S1 Google保存** | `core/gsink.py` ＋ Apps Script ＋ 抽出UIに送信先欄 | ホスティング前でも**ローカルから**Googleへ書けることを先に確認 | ローカルで実行→指定シートに行が入る |
| **S2 認証** | `core/auth.py`（Flask-Login）＋ 全API `@login_required` | ログイン必須化・パスワードハッシュ・失敗ロック | 未ログインで `/api/*` が401 |
| **S3 配信** | gunicorn + nginx(TLS) + systemd | HTTPS公開・常駐・自動再起動 | 外部からHTTPSでログイン→抽出→Google保存が通る |
| **S4 強化** | 2FA(pyotp)・監査ログ・IP許可リスト（任意） | さらに堅く | — |

S1 は**ホスティング非依存**で今すぐ着手でき、要望の核心（Google任意シート保存）を最短で動かせる。

---

## 6. リスクと対策（正直版）

| リスク | 内容 | 対策 |
|---|---|---|
| 公開API悪用 | 無認証のまま出すと誰でも取得を叩ける | S2で全API認証必須。これが済むまで公開しない |
| サーバIPブロック | DC-IPは取引所WAFに弾かれやすい | 1.5s厳守・429/403即停止・並列禁止。自宅IP運用も検討 |
| 秘密情報漏洩 | シークレット/ログインの流出 | 環境変数のみ・リポジトリに含めない・HMAC＋期限 |
| ToS/再配布 | 公開サービス化で規約の重みが増す | 個人の分析用途に限定・再配布しない・ログイン必須で私的範囲に留める |
| 運用 | 落ちる/証明書切れ/ディスク溢れ | systemd自動再起動・certbot自動更新・raw容量の定期掃除 |
| コスト | VPS/通信費 | 最小構成（1GB）＋Yahoo系オフで抑制 |

---

## 7. 確認したい決定事項（次に教えてほしい）

1. **ホスティング**: VPS / 自宅サーバ＋DDNS / PaaS のどれで行くか。
2. **利用者**: 自分だけ / 複数人（人数）。→ 認証の作り込み量が変わる。
3. **Yahoo系(Playwright)を遠隔でも使うか**: 使わないなら構成が軽くなる。
4. **保存既定**: 置換(replace) か 追記(append) か。シート名の付け方（モード名＋日付など）。
5. **Googleの対象**: 1つのスプレッドシートに複数タブ / 複数スプレッドシート。

---

## 8. まとめ

- 実現可能。カギは「**公開＝認証必須・HTTPS必須・取得は理念厳守**」。
- Google保存は **Apps Script Web App(doPost)＋HMAC** が最短で安全。Python側に鍵を持たない。
- **S1（Google保存）から着手**すれば、ホスティングを決める前に要望の中核を動かして確認できる。

> 次に必要な確認は、設定済みのプロキシとGoogle送信先を使った実環境の通しテストです。
