# 抽出ロイド君1号 zipで更新（Windows / PowerShell）
#
# gitを使わずに最新版にする。zipを自分で落としてくるか、ブラウザで落とした
# zipを渡す。settings.json・data・output は触らない。
#
# **ブラウザとスクリプトでURLの通り方が違う。**
#   ブラウザ（GitHubにログイン済み）
#     https://github.com/rxo-1-2-3/extractor-droid-no1/archive/refs/heads/main.zip
#     → セッションで通る。クリックすれば落ちる
#   スクリプト
#     同じURLに Authorization ヘッダを付けても 404。API経路を使う
#     gh api repos/rxo-1-2-3/extractor-droid-no1/zipball/main
#
# **zip更新の弱いところ。消えたファイルが残る。**
# zipには「増えた・変わった」しか入っていないので、リポジトリから消えた
# ファイルは手元に残り続ける。実際それで、存在しないテンプレを仕様書が
# 18本ぶん参照していた。残り物は最後に一覧で出すので、目で見て消すこと。
# 続けて更新していくなら Git更新.bat の方が安全。
$ErrorActionPreference = "Stop"
$REPO = "rxo-1-2-3/extractor-droid-no1"
$BROWSER_URL = "https://github.com/$REPO/archive/refs/heads/main.zip"
# 触らないもの（手元のものを残す。logs と run は start_all.bat などが作る記録と管理情報）
$KEEP = @("settings.json", "data", "output", ".venv", ".git", ".pytest_cache", "logs", "run")
# 残り物の一覧から外すもの（自動で作られるので、zipに無くて当たり前）
$IGNORE_DIRS = @("__pycache__", ".venv", ".git", ".pytest_cache", "node_modules")
$IGNORE_EXT = @(".pyc", ".pyo", ".log", ".tmp")

function Say($m)  { Write-Host $m }
function OK($m)   { Write-Host "  OK   $m" -ForegroundColor Green }
function Warn($m) { Write-Host "  注意 $m" -ForegroundColor Yellow }
function Die($m)  { Write-Host "  中止 $m" -ForegroundColor Red; Read-Host "Enterで閉じる"; exit 1 }

Say ""; Say "  抽出ロイド君1号 zipで更新"; Say "  ------------------------"

# ---- 1. 更新するフォルダ ----
$dst = (Get-Location).Path
if (-not (Test-Path (Join-Path $dst "app.py"))) {
  $guess = Join-Path ([Environment]::GetFolderPath("Desktop")) "extractor-droid-no1"
  if (Test-Path (Join-Path $guess "app.py")) { $dst = $guess }
  else { $dst = Read-Host "  更新するフォルダ (app.py がある場所)" }
}
if (-not (Test-Path (Join-Path $dst "app.py"))) { Die "app.py が見つかりません: $dst" }
OK "更新先: $dst"

if (Test-Path (Join-Path $dst ".git")) {
  Say ""
  Warn "このフォルダはgitで管理されています。"
  Say  "  zipで上書きすると、gitから見て「手元の編集」が大量に出て面倒になります。"
  Say  "  Git更新.bat の方が安全です（消えたファイルもちゃんと消えます）。"
  if ((Read-Host "  それでもzipで続けますか (y/n)") -ne "y") { exit 0 }
}

# ---- 2. zipを用意する ----
Say ""; Say "  zipを用意します"
$tmp = Join-Path $env:TEMP ("edn1_zip_" + (Get-Date -Format "yyyyMMddHHmmss"))
New-Item -ItemType Directory -Path $tmp -Force | Out-Null
$zip = Join-Path $tmp "main.zip"

if (Get-Command gh -ErrorAction SilentlyContinue) {
  gh auth status 2>$null | Out-Null
  if ($LASTEXITCODE -eq 0) {
    Say "  ghで落としています…"
    # github.com の archive URL はヘッダ認証では404。API経路を使う
    gh api "repos/$REPO/zipball/main" > $zip
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $zip)) { Remove-Item $zip -ErrorAction SilentlyContinue }
  }
}
if (-not (Test-Path $zip) -or (Get-Item $zip).Length -lt 10000) {
  Say ""
  Say "  自動で落とせませんでした。ブラウザで落としてください（ログイン済みなら通ります）:"
  Say "    $BROWSER_URL"
  Say ""
  # 名前はブラウザによって変わる。実際に落ちてくるのは
  #   extractor-droid-no1-main.zip   （github.com の archive URL）
  #   main.zip                        （名前を変えて保存した場合）
  #   rxo-1-2-3-extractor-droid-no1-<SHA>.zip （API経路）
  # なので決め打ちせず、新しい順に探す。
  $look = @((Join-Path $env:USERPROFILE "Downloads"),
            ([Environment]::GetFolderPath("Desktop")),
            $PSScriptRoot, (Get-Location).Path) | Where-Object { $_ -and (Test-Path $_) }
  $found = @()
  foreach ($dir in ($look | Select-Object -Unique)) {
    $found += Get-ChildItem $dir -Filter *.zip -File -ErrorAction SilentlyContinue |
              Where-Object { $_.Name -match 'extractor-droid-no1|^main[^a-z]' }
  }
  $found = $found | Sort-Object LastWriteTime -Descending
  $given = ""
  if ($found.Count -ge 1) {
    Say ""
    Say "  見つけました:"
    for ($i = 0; $i -lt [Math]::Min($found.Count, 5); $i++) {
      Say ("    [{0}] {1}  ({2:yyyy-MM-dd HH:mm}, {3:N1} MB)" -f ($i + 1),
           $found[$i].Name, $found[$i].LastWriteTime, ($found[$i].Length / 1MB))
    }
    $pick = Read-Host "  番号を選ぶ（[1] なら空のままEnter。別の場所なら場所を貼る）"
    if (-not $pick) { $given = $found[0].FullName }
    elseif ($pick -match '^\d+$' -and [int]$pick -ge 1 -and [int]$pick -le $found.Count) {
      $given = $found[[int]$pick - 1].FullName
    } else { $given = $pick.Trim('"') }
  } else {
    $given = (Read-Host "  落としたzipの場所を貼ってください").Trim('"')
  }
  if (-not $given -or -not (Test-Path $given)) { Die "zipが見つかりません: $given" }
  Say "  使うzip: $(Split-Path $given -Leaf)"
  Copy-Item $given $zip -Force
}
OK ("zip {0:N1} MB" -f ((Get-Item $zip).Length / 1MB))

# ---- 3. 展開 ----
$ex = Join-Path $tmp "x"
Expand-Archive -Path $zip -DestinationPath $ex -Force
# 先頭フォルダ名にSHAが付くので、1つだけあるフォルダを拾う
$src = (Get-ChildItem $ex -Directory | Select-Object -First 1).FullName
if (-not $src -or -not (Test-Path (Join-Path $src "app.py"))) {
  Die "zipの中身が想定と違います（app.py が見つかりません）"
}

# ---- 4. 上書き ----
Say ""; Say "  入れ替えています（settings.json・data・output は触りません）"
$xd = @(); $xf = @()
foreach ($k in $KEEP) {
  if ($k -eq "settings.json") { $xf += (Join-Path $src $k) } else { $xd += (Join-Path $src $k) }
}
$log = Join-Path $tmp "robocopy.log"
robocopy $src $dst /E /XD @xd /XF @xf /NFL /NDL /NJH /NP /LOG:$log | Out-Null
if ($LASTEXITCODE -ge 8) { Die "コピーで問題が出ました（コード $LASTEXITCODE）。$log を見てください" }
OK "入れ替えました"

# ---- 5. 残り物を知らせる（消さない） ----
Say ""; Say "  zipに無いファイル（リポジトリから消えた可能性）"
$zipRel = @{}
Get-ChildItem $src -Recurse -File | ForEach-Object {
  $zipRel[$_.FullName.Substring($src.Length + 1)] = $true
}
$extra = @()
Get-ChildItem $dst -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object {
  $rel = $_.FullName.Substring($dst.Length + 1)
  $parts = $rel.Split([IO.Path]::DirectorySeparatorChar)
  if ($KEEP -contains $parts[0] -or $rel -eq "settings.json") { return }
  # 自動で作られるものは数えない（__pycache__ の .pyc が百件単位で出る）
  foreach ($p in $parts) { if ($IGNORE_DIRS -contains $p) { return } }
  if ($IGNORE_EXT -contains $_.Extension.ToLower()) { return }
  if (-not $zipRel.ContainsKey($rel)) { $extra += $rel }
}
if ($extra.Count -eq 0) {
  OK "残り物はありません"
} else {
  Warn "$($extra.Count) 件あります。古いファイルなら消してください（自動では消しません）:"
  $extra | Select-Object -First 20 | ForEach-Object { Say "    $_" }
  if ($extra.Count -gt 20) { Say "    …ほか $($extra.Count - 20) 件" }
}

Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
Say ""
Say "  できました。start_all.bat（または 起動.bat）を実行してください"
Say "  （ライブラリとDBのテーブルは起動時に自動で追従します）。"
Say ""
Read-Host "Enterで閉じる" | Out-Null
