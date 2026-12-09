# 抽出ロイド君1号 Git保存（Windows / PowerShell）
# やること: 枝を作る → 変更を載せる → コミット → mainの最新を取り込む → push → PR
# コミットしてから最新を取り込む順にしてある（stashを使わないので事故が少ない）。
# 収集した原本（data\raw）と出力（output）は載せない。設定（settings.json）も載らない。
$ErrorActionPreference = "Stop"
# data\raw と output は収集物なので、うっかり載せないよう常に外す。
# （data\raw\jscc の2本は元からGitにあるので、変更があればそのまま載る）
$EXCLUDE = @(".", ":(exclude)data/raw", ":(exclude)output")

function Say($m)  { Write-Host $m }
function OK($m)   { Write-Host "  OK   $m" -ForegroundColor Green }
function Warn($m) { Write-Host "  注意 $m" -ForegroundColor Yellow }
function Bye      { Read-Host "Enterで閉じる" | Out-Null; exit 0 }
function Die($m)  { Write-Host "  中止 $m" -ForegroundColor Red; Read-Host "Enterで閉じる"; exit 1 }

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  Die "git がありません。Git導入.bat を先に実行してください。"
}
git rev-parse --is-inside-work-tree 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { Die "ここはGitのフォルダではありません。clone した方で実行してください。" }

Say ""; Say "  抽出ロイド君1号 Git保存"; Say "  ----------------------"

# ---- 何が変わったか見せる ----
$changed = git status --short -- $EXCLUDE
if (-not $changed) { Say ""; OK "変更はありません"; Bye }
Say ""; Say "  載せるもの:"
$changed | ForEach-Object { Say "    $_" }
$skipped = git status --short -- "data/raw" "output" 2>$null
if ($skipped) {
  Say ""; Say "  載せないもの（収集物。手元には残ります）: $(($skipped | Measure-Object -Line).Lines) 件"
}
Say ""
if ((Read-Host "  これで進めますか (y/n)") -ne "y") { exit 0 }

# ---- 1. 枝 ----
Say ""; Say "[1/5] 枝"
if ((git branch --show-current) -eq "main") {
  $slug = Read-Host "  何をしたか（英数字。空なら日付で作る）"
  if (-not $slug) { $slug = "edit-" + (Get-Date -Format "yyyyMMdd-HHmm") }
  $slug = ($slug -replace '[^A-Za-z0-9._-]', '-')
  git switch -c $slug          # 編集はそのまま新しい枝に付いてくる
  if ($LASTEXITCODE -ne 0) { Die "枝を作れませんでした。" }
}
$branch = git branch --show-current
OK "枝: $branch"

# ---- 2. 載せる ----
Say ""; Say "[2/5] 変更を載せる"
git add -A -- $EXCLUDE
if ($LASTEXITCODE -ne 0) { Die "add で失敗しました。" }
$staged = (git diff --cached --name-only | Measure-Object -Line).Lines
if ($staged -eq 0) { Say ""; OK "載せるものがありません"; Bye }
OK "$staged 件"

# ---- 3. コミット ----
Say ""; Say "[3/5] コミット"
$msg = Read-Host "  何を直したか（1行）"
if (-not $msg) { $msg = "$branch の変更" }
git commit -m $msg
if ($LASTEXITCODE -ne 0) { Die "コミットできませんでした。" }
OK (git log --oneline -1)

# ---- 4. mainの最新を取り込む（コミット済みなので安全） ----
Say ""; Say "[4/5] mainの最新を取り込む"
git fetch origin
if ($LASTEXITCODE -ne 0) { Warn "fetch できませんでした。ネットワークを確認してください" }
$behind = (git rev-list --count "HEAD..origin/main" 2>$null)
if ($behind -and [int]$behind -gt 0) {
  Say "  mainが $behind コミット進んでいます。取り込みます"
  git rebase origin/main
  if ($LASTEXITCODE -ne 0) {
    Warn "同じ場所を直していてぶつかりました。"
    Say  "    直すなら   : ファイルを開いて <<<<<<< の印を消し、git add して git rebase --continue"
    Say  "    やめるなら : git rebase --abort （コミットは残ります）"
    Die  "手で片付けてから、もう一度この .bat を実行してください。"
  }
  OK "取り込みました"
} else {
  OK "すでに最新です"
}

# ---- 5. push と PR ----
Say ""; Say "[5/5] push と PR"
git push -u origin $branch --force-with-lease
if ($LASTEXITCODE -ne 0) { Die "push できませんでした。" }
OK "push しました"
if (Get-Command gh -ErrorAction SilentlyContinue) {
  if ((Read-Host "  PR を作りますか (y/n)") -eq "y") {
    gh pr create --fill
    if ($LASTEXITCODE -eq 0) { OK "PR を作りました" }
    else { Warn "PRは作れませんでした（GitHubの画面からでも作れます）" }
  }
} else {
  Warn "gh がないので PR は手で作ってください"
}

Say ""
Say "  できました。PR を自分でマージすると main に入ります。"
Say "  マージしたあと、次の作業に移るとき:"
Say "    git switch main"
Say "    git pull"
Say ""
Say "  やり直したいとき:"
Say "    git restore ファイル名     … 編集を捨てる（コミット前）"
Say "    git commit --amend        … 直前のコミットを言い直す（push前）"
Say "    git switch main           … 枝を置いてmainに戻る"
Say ""
Bye
