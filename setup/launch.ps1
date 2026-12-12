# 抽出ロイド君1号 ワンクリック起動（Windows / PowerShell）
# やること: 使えるPythonを探す（無ければ入れる）→ .venv を用意（壊れていたら作り直す）
#           → 必要なライブラリを入れる（前回成功なら省略）→ ブラウザ用意 → app.py 起動 → ブラウザを開く
# 本体のコードやDB・設定は一切変更しない。ネットに出るのは「ライブラリの取得」だけ。
#
# -SetupOnly を付けると（setup.bat・start_all.bat から）、起動はせずに準備だけして、
# 最後に tools\launcher.py check で全部そろっているか確かめる。記録は logs\setup_日時.log。
# 入っているライブラリの版は上げない（pip は足りないものだけ入れる）。

param([switch]$SetupOnly)

$ErrorActionPreference = "Stop"
$OutputEncoding = [Console]::OutputEncoding = [Text.Encoding]::UTF8
$Root = Split-Path -Parent $PSScriptRoot        # setup/ の1つ上＝app.py のあるフォルダ
Set-Location $Root
$Venv   = Join-Path $Root ".venv"
$VenvPy = Join-Path $Venv "Scripts\python.exe"
$Req    = Join-Path $Root "requirements-core.txt"
$Marker = Join-Path $Venv ".deps_ok"            # ライブラリ導入が済んだ印（中身は requirements のハッシュ）
# 新しすぎて主要ライブラリの対応が追いつかない版は避ける。上から順に探す。
$Prefer = @("3.13", "3.12", "3.11", "3.14")
$MinOK  = [version]"3.10"
$MaxOK  = [version]"3.14"                        # 3.15 以上は numpy/pandas が未対応で過去に起動不能になった

function Say($m, $c = "White") { Write-Host $m -ForegroundColor $c }
function Fail($m) { Say ""; Say "× $m" "Red"; Say ""; Say "このウィンドウの内容をそのまま貼って相談してください。" "Yellow"; if ($SetupOnly) { try { Stop-Transcript | Out-Null } catch {} }; Read-Host "Enter で閉じます"; exit 1 }

# 作業用のフォルダ（無ければ作る。中身には触らない）
foreach ($d in @("data", "output", "logs", "run")) {
  $p = Join-Path $Root $d
  if (-not (Test-Path $p)) { New-Item -ItemType Directory -Path $p -Force | Out-Null }
}
if ($SetupOnly) {
  $SetupLog = Join-Path $Root ("logs\setup_" + (Get-Date -Format "yyyyMMdd_HHmmss") + ".log")
  try { Start-Transcript -Path $SetupLog -Append | Out-Null } catch {}
}

# 指定の python.exe が「中身まで」使えるか（バージョンが範囲内か）を確かめる
function Test-Py($exe) {
  if (-not $exe) { return $null }
  try { $v = & $exe -c "import sys;print('%d.%d'%sys.version_info[:2])" 2>$null } catch { return $null }
  if ($LASTEXITCODE -ne 0 -or -not $v) { return $null }
  $ver = [version]$v
  if ($ver -ge $MinOK -and $ver -le $MaxOK) { return $v }
  return $null
}

Say "== 抽出ロイド君1号 起動準備 ==" "Cyan"
Say "フォルダ: $Root"

# 1) 使えるPythonを探す（py ランチャーの各版 → パスの python/py）
$BasePy = $null; $BaseVer = $null
# py -X.Y の形で各版を確認する
function Test-PyLauncher($v) {
  try { $out = & py "-$v" -c "import sys;print('%d.%d'%sys.version_info[:2])" 2>$null } catch { return $null }
  if ($LASTEXITCODE -eq 0 -and $out) { $ver=[version]$out; if ($ver -ge $MinOK -and $ver -le $MaxOK) { return $out } }
  return $null
}
if (Get-Command py -ErrorAction SilentlyContinue) {
  foreach ($v in $Prefer) {
    $got = Test-PyLauncher $v
    if ($got) { $BasePy = @("py", "-$v"); $BaseVer = $got; break }
  }
}
if (-not $BasePy) {
  foreach ($name in @("python", "python3")) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd) { $got = Test-Py $cmd.Source; if ($got) { $BasePy = @($cmd.Source); $BaseVer = $got; break } }
  }
}

# 2) 無ければ winget で入れる（あれば）。無理なら案内して終了
if (-not $BasePy) {
  Say "使えるPython（$($MinOK)〜$($MaxOK)）が見つかりません。" "Yellow"
  if (Get-Command winget -ErrorAction SilentlyContinue) {
    Say "winget で Python 3.13 を入れます（数分）…" "Yellow"
    try { winget install -e --id Python.Python.3.13 --silent --accept-source-agreements --accept-package-agreements } catch {}
    $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
    if (Get-Command py -ErrorAction SilentlyContinue) { $got = Test-PyLauncher "3.13"; if ($got) { $BasePy=@("py","-3.13"); $BaseVer=$got } }
  }
  if (-not $BasePy) {
    Start-Process "https://www.python.org/downloads/windows/"
    Fail "Python を自動で入れられませんでした。開いたページから『Windows installer (64-bit)』の 3.13 を入れ、インストール時に『Add python.exe to PATH』にチェックしてから、もう一度このファイルを実行してください。"
  }
}
Say "使うPython: $($BasePy -join ' ')  （$BaseVer）" "Green"

# 3) .venv の健康診断。壊れていたら作り直す（部品だけなので消しても設定・DBは無事）
$needCreate = $false
if (-not (Test-Path $VenvPy)) { $needCreate = $true }
else {
  & $VenvPy -c "import numpy, pandas" 2>$null
  if ($LASTEXITCODE -ne 0) {
    Say ".venv が壊れています（Pythonのバージョン変更などが原因）。作り直します。" "Yellow"
    $needCreate = $true
  }
}
if ($needCreate) {
  if (Test-Path $Venv) { Say "古い .venv を削除中…"; Remove-Item -Recurse -Force $Venv }
  Say ".venv を作成中…"
  if ($BasePy.Count -gt 1) {
    & $BasePy[0] $BasePy[1] -m venv $Venv
  } else {
    & $BasePy[0] -m venv $Venv
  }
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path $VenvPy)) { Fail ".venv を作れませんでした。" }
}

# 4) ライブラリ導入（requirements-core.txt が前回から変わっていなければ省略）
$reqHash = (Get-FileHash $Req -Algorithm SHA256).Hash
$have = (Test-Path $Marker) -and ((Get-Content $Marker -Raw).Trim() -eq $reqHash)
$same = $have
if ($SetupOnly) { $have = $false }   # 準備のときは毎回確かめる（足りないもの・版違いだけ入れ直す）
if (-not $have) {
  Say "必要なライブラリを確かめて、足りないものを入れます（初回・更新時は数分かかります）…" "Yellow"
  if (-not $same) { & $VenvPy -m pip install --upgrade pip --quiet }   # pip 自体の更新は一覧が変わったときだけ
  & $VenvPy -m pip install -r $Req
  if ($LASTEXITCODE -ne 0) { Fail "ライブラリの導入に失敗しました（赤い行が原因）。ネット接続を確認して、もう一度実行してください。" }
  Set-Content -Path $Marker -Value $reqHash -NoNewline
  Say "ライブラリOK" "Green"
} else {
  Say "ライブラリは導入済み（前回と同じ）。" "Green"
}

# 5) ブラウザ部品(Chromium + headless shell)。playwright install 自身に確認させる。
#    （フォルダ有無だけの判定だと、headless shell 欠けや Playwright 更新による
#     ビルド不一致を見逃し、実行時に chrome-headless-shell.exe が無くて落ちるため）
#    導入済みで最新なら数秒で確認だけしてスキップ、欠け/不一致のときだけ取得する。
Say "ブラウザ部品(Chromium)を確認します（未導入・不一致のときだけ取得。初回は数分）…" "Yellow"
& $VenvPy -m playwright install chromium
if ($LASTEXITCODE -ne 0) { Say "Chromium の取得に失敗しましたが、本体は起動します（ブラウザ取得モードだけ使えません）。" "Yellow" }

# 準備だけのとき（setup.bat・start_all.bat から）は、ここで全部そろっているか確かめて終わる
if ($SetupOnly) {
  Say ""
  Say "準備ができているか確かめます…" "Cyan"
  & $VenvPy -X utf8 (Join-Path $Root "tools\launcher.py") check | Out-Host
  $rc = $LASTEXITCODE
  try { Stop-Transcript | Out-Null } catch {}
  if ($rc -ne 0) {
    Say ""
    Say "足りないところがあります（上の NG の行と、その下の → を読んでください）。" "Yellow"
    Say "記録: $SetupLog" "DarkGray"
    Read-Host "Enter で閉じます" | Out-Null
    exit 1
  }
  Say ""
  Say "準備ができました。start_all.bat で起動できます。" "Green"
  exit 0
}

# 6) 起動。ポート5000が開いたらブラウザを開く（サーバはこのウィンドウで動き続ける）
$Url = "http://127.0.0.1:5000"
Say ""
Say "起動します。準備ができるとブラウザが自動で開きます。" "Cyan"
Say "終了するには、このウィンドウを閉じるか Ctrl+C を押してください。" "DarkGray"
Say ""
Start-Job -ScriptBlock {
  param($url)
  for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Milliseconds 700
    try { $c = New-Object Net.Sockets.TcpClient; $c.Connect("127.0.0.1", 5000); $c.Close(); Start-Process $url; break } catch {}
  }
} -ArgumentList $Url | Out-Null

& $VenvPy (Join-Path $Root "app.py")

# 本体が起動できなかったとき（二重起動・ポート使用中など）は、説明を読む間だけ窓を残す
if ($LASTEXITCODE -ne 0) {
  Say ""
  Say "本体を起動できませんでした。上の説明をお読みください。" "Yellow"
  Read-Host "Enter で閉じます"
  exit 1
}
