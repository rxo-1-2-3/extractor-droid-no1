# 抽出ロイド君1号 最新版に更新（Windows / PowerShell）
# やること: いまの版を見せる → 手元の編集を確かめる → mainを最新にする
#           → 何が変わったか見せる → 起動するか聞く
# 手元の編集は捨てない。残っていたら中止して、先に保存するよう促す。
$ErrorActionPreference = "Stop"
# data\raw と output は収集物なので、編集の有無を見るときは外す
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
if ($LASTEXITCODE -ne 0) {
  Die "ここはGitのフォルダではありません。clone した方のフォルダで実行してください。"
}

Say ""; Say "  抽出ロイド君1号 最新版に更新"; Say "  --------------------------"
Say ""
Say "  いまの版: $(git log -1 --format='%h %ad %s' --date=short)"

# ---- 手元の編集を確かめる（捨てない） ----
$dirty = git status --porcelain -- $EXCLUDE
if ($dirty) {
  Say ""
  Warn "手元に編集が残っています:"
  $dirty | ForEach-Object { Say "    $_" }
  Say ""
  Say "  先に Git保存.bat で保存してください。"
  Say "  捨てていい編集なら: git restore ファイル名"
  Die "編集を残したまま更新すると、ぶつかって面倒になります。"
}
$branch = git branch --show-current
if ($branch -ne "main") {
  Warn "いま枝 '$branch' にいます。main に移ります"
}

# ---- 最新にする ----
Say ""; Say "  取り込んでいます…"
$before = (git rev-parse HEAD)
git switch main
if ($LASTEXITCODE -ne 0) { Die "main に移れませんでした。" }
git pull --rebase
if ($LASTEXITCODE -ne 0) {
  Say  "    やめるなら: git rebase --abort"
  Die  "pull で止まりました。手で確認してください。"
}
$after = (git rev-parse HEAD)

# ---- 何が変わったか ----
Say ""
if ($before -eq $after) {
  OK "すでに最新でした"
} else {
  OK "新しい版: $(git log -1 --format='%h %ad %s' --date=short)"
  Say ""
  Say "  入った変更:"
  git log --oneline "$before..$after" | ForEach-Object { Say "    $_" }
  $req = git diff --name-only "$before" "$after" -- requirements-core.txt
  if ($req) { Say ""; Warn "ライブラリの一覧が変わりました。起動時に自動で入れ直します" }
}

Say ""
Say "  起動すると、ライブラリとDBのテーブルは自動で追従します。"
$bat = Join-Path (Get-Location) "起動.bat"
if ((Test-Path $bat) -and ((Read-Host "  いま起動しますか (y/n)") -eq "y")) {
  Start-Process -FilePath $bat
  Say "  起動しました。"
  exit 0
}
Say ""
Bye
