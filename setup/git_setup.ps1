# 抽出ロイド君1号 Git初期セットアップ（Windows / PowerShell）
# やること: Git と GitHub CLI を入れる → 名前とメールを設定 → GitHubにログイン
#           → リポジトリを clone → 今のフォルダから設定とデータを運ぶ → 動作確認
# 今のフォルダは消さない。clone 先が既にあれば何もしない。
$ErrorActionPreference = "Stop"
$REPO = "rxo-1-2-3/extractor-droid-no1"
$NAME = "extractor-droid-no1"

function Say($m)  { Write-Host $m }
function OK($m)   { Write-Host "  OK   $m" -ForegroundColor Green }
function Warn($m) { Write-Host "  注意 $m" -ForegroundColor Yellow }
function Die($m)  { Write-Host "  中止 $m" -ForegroundColor Red; Read-Host "Enterで閉じる"; exit 1 }

# 入れた直後は PATH が古いので、標準の場所を足しておく
function Refresh-Path {
  $add = @("$env:ProgramFiles\Git\cmd", "$env:ProgramFiles\GitHub CLI",
           "$env:LOCALAPPDATA\Programs\Git\cmd")
  foreach ($p in $add) { if ((Test-Path $p) -and ($env:PATH -notlike "*$p*")) { $env:PATH += ";$p" } }
  $env:PATH = [Environment]::GetEnvironmentVariable("PATH","Machine") + ";" +
              [Environment]::GetEnvironmentVariable("PATH","User")   + ";" + $env:PATH
}
function Have($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

Say ""
Say "  抽出ロイド君1号 Git初期セットアップ"
Say "  -----------------------------------"
Say "  1. Git と GitHub CLI を入れる"
Say "  2. 名前とメールを設定する"
Say "  3. GitHubにログインする"
Say "  4. $REPO を clone する"
Say "  5. 今のフォルダから settings.json ・ data ・ output を運ぶ"
Say ""
Say "  今のフォルダは消しません。あとで見比べられるよう残します。"
Say ""
if ((Read-Host "  続けますか (y/n)") -ne "y") { exit 0 }

# ---- 1. Git と GitHub CLI ----
Say ""; Say "[1/5] Git と GitHub CLI"
Refresh-Path
if (-not (Have winget)) {
  Die "winget がありません。Microsoft Store の「アプリ インストーラー」を入れてください。"
}
foreach ($pkg in @(@{id="Git.Git"; cmd="git"}, @{id="GitHub.cli"; cmd="gh"})) {
  if (Have $pkg.cmd) { OK "$($pkg.cmd) は既にあります" ; continue }
  Say "  入れています: $($pkg.id)"
  winget install --id $pkg.id -e --source winget `
         --accept-package-agreements --accept-source-agreements | Out-Null
  Refresh-Path
  if (Have $pkg.cmd) { OK "$($pkg.cmd) を入れました" }
  else { Die "$($pkg.cmd) が使えません。ターミナルを開き直してもう一度実行してください。" }
}
OK (git --version); OK (gh --version | Select-Object -First 1)

# ---- 2. 名前とメール ----
Say ""; Say "[2/5] 名前とメール"
$u = (git config --global user.name)  2>$null
$e = (git config --global user.email) 2>$null
if (-not $u) { $u = Read-Host "  GitHubのユーザー名 (例 rxo-1-2-3)"; git config --global user.name  $u }
if (-not $e) { $e = Read-Host "  GitHubのメールアドレス";              git config --global user.email $e }
git config --global core.autocrlf false      # 改行の違いで全行が差分になるのを防ぐ
git config --global pull.rebase true         # pull のたびに merge コミットを作らない
git config --global init.defaultBranch main
OK "$u <$e>"

# ---- 3. GitHubにログイン ----
Say ""; Say "[3/5] GitHubにログイン"
gh auth status 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { Say "  ブラウザが開きます"; gh auth login }
gh auth status 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { Die "ログインできていません。" }
OK "ログイン済み"

# ---- 4. clone ----
Say ""; Say "[4/5] clone"
$OLD = (Get-Location).Path
if (-not (Test-Path (Join-Path $OLD "app.py"))) {
  $OLD = Read-Host "  今の抽出ロイド君フォルダ (app.py がある場所)"
}
if (-not (Test-Path (Join-Path $OLD "app.py"))) { Die "app.py が見つかりません: $OLD" }
OK "今のフォルダ: $OLD"

$parent = Read-Host "  clone先の親フォルダ (例 C:\dev。空ならデスクトップ)"
if (-not $parent) { $parent = [Environment]::GetFolderPath("Desktop") }
if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent | Out-Null }
$NEW = Join-Path $parent $NAME
if (Test-Path $NEW) { Die "もうあります: $NEW（別の親フォルダを指定してください）" }
if ($NEW -eq $OLD)  { Die "今のフォルダと同じ場所です。別の場所にしてください。" }

Push-Location $parent
gh repo clone $REPO
Pop-Location
if (-not (Test-Path (Join-Path $NEW "app.py"))) { Die "clone できませんでした。" }
OK "clone しました: $NEW"

# ---- 5. 設定とデータを運ぶ ----
Say ""; Say "[5/5] 設定とデータを運ぶ（clone には入らないもの）"
$one = @("settings.json")
$dir = @("data", "output")
foreach ($f in $one) {
  $src = Join-Path $OLD $f
  if (Test-Path $src) { Copy-Item $src (Join-Path $NEW $f) -Force; OK "$f" }
  else { Warn "$f が今のフォルダにありません（初回なら正常）" }
}
foreach ($d in $dir) {
  $src = Join-Path $OLD $d
  if (-not (Test-Path $src)) { Warn "$d が今のフォルダにありません"; continue }
  robocopy $src (Join-Path $NEW $d) /E /NFL /NDL /NJH /NJS /NP | Out-Null
  if ($LASTEXITCODE -ge 8) { Warn "$d のコピーで問題（コード $LASTEXITCODE）" }
  else { OK "$d" }
}

# ---- 確認 ----
Say ""; Say "確認"
Push-Location $NEW
Say "  今のコミット:"; git log --oneline -1
$dirty = (git status --short | Measure-Object -Line).Lines
if ($dirty -gt 0) { Warn "$dirty 件の差分があります（運んだデータの分なら正常）" } else { OK "差分なし" }
if (Test-Path (Join-Path $NEW "settings.json")) { OK "settings.json あり（Gitには載りません）" }
$db = Join-Path $NEW "data\quantsniper.db"
if (Test-Path $db) { OK ("DB あり {0:N1} MB" -f ((Get-Item $db).Length/1MB)) } else { Warn "DB がありません" }
Pop-Location

Say ""
Say "  できました。"
Say "    新しいフォルダ : $NEW"
Say "    今のフォルダ   : $OLD  （消していません）"
Say ""
Say "  次にやること:"
Say "    1. 新しいフォルダの 起動.bat をダブルクリックして動くか見る"
Say "    2. 動いたら、今後はそちらを使う"
Say "    3. 毎日の保存は 保存.bat（Git保存）を使う"
Say ""
Read-Host "Enterで閉じる" | Out-Null
