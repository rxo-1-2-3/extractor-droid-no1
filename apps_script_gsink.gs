/**
 * 抽出ロイド君1号 ── Google 受け皿（Apps Script Web App / doPost）
 *
 * 役割：Flask(core/gsink.py) から HMAC 署名付きで送られた CSV を、
 *   Drive フォルダ内の「抽出_<グループ>」スプレッドシートの指定タブへ書き込む。
 *   ファイルが無ければ自動作成（グループ分け）、タブが無ければ自動作成（複数タブ）。
 *   append（既定・履歴を縦に積む）／ replace（置換）に対応。
 *
 * セットアップ：
 *   1) このコードを Apps Script プロジェクトに貼る。
 *   2) プロジェクトの設定 > スクリプトプロパティ に次を登録：
 *        SHARED_SECRET … Flask の GSCRIPT_SECRET と同じ任意の長い文字列
 *        FOLDER_ID     … 保存先 Drive フォルダのID（URLの /folders/●●● 部分）
 *   3) デプロイ > 新しいデプロイ > 種類「ウェブアプリ」
 *        実行ユーザー：自分 ／ アクセスできるユーザー：全員（検証はHMACで行う）
 *      → 発行された /exec URL を Flask の GSCRIPT_URL に設定。
 */

function doPost(e) {
  try {
    var SECRET = PropertiesService.getScriptProperties().getProperty('SHARED_SECRET');
    var FOLDER_ID = PropertiesService.getScriptProperties().getProperty('FOLDER_ID');
    if (!SECRET || !FOLDER_ID) return _ng('SHARED_SECRET / FOLDER_ID 未設定');

    var b = JSON.parse(e.postData.contents);

    // --- HMAC 署名検証（ts が5分以内 & sig 一致。リプレイ防止） ---
    var now = Math.floor(Date.now() / 1000);
    if (Math.abs(now - b.ts) > 300) return _ng('expired');
    var base = b.ts + '.' + b.group + '.' + b.tab + '.' + b.csv.length;
    var raw = Utilities.computeHmacSha256Signature(base, SECRET);
    var sig = Utilities.base64Encode(raw);
    if (sig !== b.sig) return _ng('bad signature');

    // --- ファイル（グループ）find-or-create ---
    // 送信元の設定で宛先を決めている場合はそちらを使う（1冊にまとめたい人向け）。
    // key（スプレッドシートのキー）が最優先、次に name（ファイル名）、
    // どちらも空なら今までどおりグループごとに「抽出_<グループ>」を作る。
    var ss = b.key ? SpreadsheetApp.openById(b.key)
                   : _openGroupSS(b.name || ('抽出_' + b.group), FOLDER_ID);
    // --- タブ find-or-create ---
    var sh = ss.getSheetByName(b.tab) || ss.insertSheet(b.tab);

    var rows = Utilities.parseCsv(b.csv);              // 先頭行＝ヘッダ
    if (!rows.length) return _ok({ written: 0, tab: b.tab, file: ss.getName() });

    var toWrite, startRow;
    if (b.mode === 'replace') {
      sh.clear();
      toWrite = rows; startRow = 1;
    } else {                                           // append
      var empty = (sh.getLastRow() === 0);
      toWrite = empty ? rows : rows.slice(1);          // 既存があればヘッダ行を除いて追記
      startRow = empty ? 1 : sh.getLastRow() + 1;
    }
    if (toWrite.length) {
      var w = 1;
      for (var i = 0; i < toWrite.length; i++) w = Math.max(w, toWrite[i].length);
      var norm = toWrite.map(function (r) {
        return r.concat(new Array(w - r.length).fill(''));
      });
      sh.getRange(startRow, 1, norm.length, w).setValues(norm);
    }
    return _ok({ written: toWrite.length, tab: b.tab, file: ss.getName() });
  } catch (err) {
    return _ng(String(err));
  }
}

function _openGroupSS(name, folderId) {
  var folder = DriveApp.getFolderById(folderId);
  var it = folder.getFilesByName(name);
  if (it.hasNext()) return SpreadsheetApp.open(it.next());
  var ss = SpreadsheetApp.create(name);               // 新規作成（マイドライブ直下）
  var file = DriveApp.getFileById(ss.getId());
  folder.addFile(file);                               // 指定フォルダへ移動
  DriveApp.getRootFolder().removeFile(file);
  return ss;
}

function _ok(o) {
  o.ok = true;
  return ContentService.createTextOutput(JSON.stringify(o))
    .setMimeType(ContentService.MimeType.JSON);
}
function _ng(m) {
  return ContentService.createTextOutput(JSON.stringify({ ok: false, error: m }))
    .setMimeType(ContentService.MimeType.JSON);
}
