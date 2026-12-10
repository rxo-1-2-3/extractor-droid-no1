# 抽出ロイド君1号 まるごと導入（Windows / PowerShell）
#
# これ1本で済む。リポジトリがまだ手元に無くても動く（単体で完結）。
#   1. Git と GitHub CLI を入れる（入っていれば飛ばす）
#   2. 名前とメールを設定する
#   3. GitHubにログインする
#   4. デスクトップにダウンロード（clone）する
#   5. 今までのフォルダを探して settings.json・data・output を運ぶ
#   6. ライブラリを入れて起動するか聞く
#
# **リポジトリは非公開なので、zipのURL直取りはできない。** ログインが要る。
# 今までのフォルダは消さない。clone先が既にあれば何もしない。
$ErrorActionPreference = "Stop"
$REPO = "rxo-1-2-3/extractor-droid-no1"
$NAME = "extractor-droid-no1"

function Say($m)  { Write-Host $m }
function OK($m)   { Write-Host "  OK   $m" -ForegroundColor Green }
function Warn($m) { Write-Host "  注意 $m" -ForegroundColor Yellow }
function Die($m)  { Write-Host "  中止 $m" -ForegroundColor Red; Read-Host "Enterで閉じる"; exit 1 }

# 入れた直後は PATH が古いので、標準の場所を足して読み直す
function Refresh-Path {
  $env:PATH = [Environment]::GetEnvironmentVariable("PATH", "Machine") + ";" +
              [Environment]::GetEnvironmentVariable("PATH", "User")
  foreach ($p in @("$env:ProgramFiles\Git\cmd", "$env:ProgramFiles\GitHub CLI",
                   "$env:LOCALAPPDATA\Programs\Git\cmd")) {
    if ((Test-Path $p) -and ($env:PATH -notlike "*$p*")) { $env:PATH += ";$p" }
  }
}
function Have($c) { [bool](Get-Command $c -ErrorAction SilentlyContinue) }

Say ""
Say "  抽出ロイド君1号 まるごと導入"
Say "  ----------------------------"
Say "  1. Git と GitHub CLI を入れる"
Say "  2. 名前とメールを設定する"
Say "  3. GitHubにログインする"
Say "  4. デスクトップにダウンロードする"
Say "  5. 今までのフォルダから settings.json・data・output を運ぶ"
Say "  6. 起動するか聞く"
Say ""
Say "  今までのフォルダは消しません。"
Say ""
if ((Read-Host "  続けますか (y/n)") -ne "y") { exit 0 }

# ---- 1. Git と GitHub CLI ----
Say ""; Say "[1/6] Git と GitHub CLI"
Refresh-Path
if (-not (Have winget)) {
  Die "winget がありません。Microsoft Store の「アプリ インストーラー」を入れてください。"
}
foreach ($pkg in @(@{id = "Git.Git"; cmd = "git"}, @{id = "GitHub.cli"; cmd = "gh"})) {
  if (Have $pkg.cmd) { OK "$($pkg.cmd) は既にあります"; continue }
  Say "  入れています: $($pkg.id)"
  winget install --id $pkg.id -e --source winget `
         --accept-package-agreements --accept-source-agreements | Out-Null
  Refresh-Path
  if (Have $pkg.cmd) { OK "$($pkg.cmd) を入れました" }
  else { Die "$($pkg.cmd) が使えません。PowerShellを開き直してもう一度実行してください。" }
}
OK (git --version)

# ---- 2. 名前とメール ----
Say ""; Say "[2/6] 名前とメール"
$u = (git config --global user.name)  2>$null
$e = (git config --global user.email) 2>$null
if (-not $u) { $u = Read-Host "  GitHubのユーザー名 (例 rxo-1-2-3)"; git config --global user.name  $u }
if (-not $e) { $e = Read-Host "  GitHubのメールアドレス";              git config --global user.email $e }
git config --global core.autocrlf false      # 改行の違いで全行が差分になるのを防ぐ
git config --global pull.rebase true         # pullのたびに merge コミットを作らない
git config --global init.defaultBranch main
OK "$u <$e>"

# ---- 3. ログイン ----
Say ""; Say "[3/6] GitHubにログイン"
gh auth status 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { Say "  ブラウザが開きます"; gh auth login }
gh auth status 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { Die "ログインできていません。" }
OK "ログイン済み"

# ---- 4. デスクトップにダウンロード ----
Say ""; Say "[4/6] デスクトップにダウンロード"
# OneDriveに移されていても正しい場所を返す
$desk = [Environment]::GetFolderPath("Desktop")
if (-not $desk -or -not (Test-Path $desk)) { $desk = Join-Path $env:USERPROFILE "Desktop" }
$NEW = Join-Path $desk $NAME
if (Test-Path $NEW) { Die "もうあります: $NEW（更新なら Git更新.bat を使ってください）" }
Push-Location $desk
gh repo clone $REPO
Pop-Location
if (-not (Test-Path (Join-Path $NEW "app.py"))) { Die "ダウンロードできませんでした。" }
OK "置きました: $NEW"
OK "版: $(git -C $NEW log -1 --format='%h %ad %s' --date=short)"

# ---- 5. 今までのフォルダから運ぶ ----
Say ""; Say "[5/6] 今までのフォルダから運ぶ"
$cands = @()
foreach ($root in @($desk, (Join-Path $env:USERPROFILE "Downloads"),
                    (Join-Path $env:USERPROFILE "Documents"), (Get-Location).Path)) {
  if (-not (Test-Path $root)) { continue }
  # 深く掘らない（2段まで）。app.py があるフォルダを候補にする
  $cands += Get-ChildItem $root -Directory -Depth 2 -ErrorAction SilentlyContinue |
            Where-Object { (Test-Path (Join-Path $_.FullName "app.py")) -and
                           $_.FullName -ne $NEW } |
            Select-Object -ExpandProperty FullName
}
$cands = $cands | Select-Object -Unique
$OLD = ""
if ($cands.Count -eq 1) {
  $OLD = $cands[0]
  Say "  見つけました: $OLD"
  if ((Read-Host "  ここから運びますか (y/n)") -ne "y") { $OLD = "" }
} elseif ($cands.Count -gt 1) {
  Say "  候補:"
  for ($i = 0; $i -lt $cands.Count; $i++) { Say "    [$($i+1)] $($cands[$i])" }
  $pick = Read-Host "  番号を選ぶ（運ばないなら空のままEnter）"
  if ($pick -match '^\d+$' -and [int]$pick -ge 1 -and [int]$pick -le $cands.Count) {
    $OLD = $cands[[int]$pick - 1]
  }
} else {
  $OLD = Read-Host "  今までのフォルダ (app.py がある場所。無ければ空のままEnter)"
}

if ($OLD -and (Test-Path (Join-Path $OLD "app.py"))) {
  foreach ($f in @("settings.json")) {
    $src = Join-Path $OLD $f
    if (Test-Path $src) { Copy-Item $src (Join-Path $NEW $f) -Force; OK $f }
    else { Warn "$f が今までのフォルダにありません（初回なら正常）" }
  }
  foreach ($d in @("data", "output")) {
    $src = Join-Path $OLD $d
    if (-not (Test-Path $src)) { Warn "$d がありません"; continue }
    robocopy $src (Join-Path $NEW $d) /E /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { Warn "$d のコピーで問題（コード $LASTEXITCODE）" } else { OK $d }
  }
  Say ""
  OK "今までのフォルダは残してあります: $OLD"
} else {
  Warn "運びませんでした（初回ならこれで正常。APIキーは設定画面で入れてください）"
}

# ---- 6. 起動 ----
Say ""; Say "[6/6] 起動"
$db = Join-Path $NEW "data\quantsniper.db"
if (Test-Path $db) { OK ("DB あり {0:N1} MB" -f ((Get-Item $db).Length / 1MB)) }
if (Test-Path (Join-Path $NEW "settings.json")) { OK "settings.json あり（Gitには載りません）" }
$bat = Join-Path $NEW "起動.bat"
Say ""
Say "  起動すると、必要なライブラリを入れてからブラウザが開きます（初回は数分）。"
if ((Test-Path $bat) -and ((Read-Host "  いま起動しますか (y/n)") -eq "y")) {
  Start-Process -FilePath $bat -WorkingDirectory $NEW
  Say ""
  Say "  起動しました。以降はこのフォルダを使ってください:"
  Say "    $NEW"
  exit 0
}
Say ""
Say "  できました。"
Say "    新しいフォルダ : $NEW"
Say "    起動           : そのフォルダの 起動.bat"
Say "    最新版にする   : Git更新.bat"
Say "    直したら保存   : Git保存.bat"
Say ""
Read-Host "Enterで閉じる" | Out-Null
