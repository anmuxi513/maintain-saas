# =====================================================================
# apply.ps1 - one-shot re-apply of the production runtime config
#
#   Use it after a container rebuild, or after editing env.prod / *.sh,
#   or to inject the secret key (CODER_API_KEY) from an external file.
#
#   Steps: backup -> stage (LF) -> docker cp -> chmod -> restart --force
#          -> env self-check -> verify_prod.py
#
#   Key resolution order (first hit wins):
#     1) -Key 'sk-...'
#     2) -KeyFile <path>
#     3) $env:CODER_API_KEY
#     4) <repo>\local\secrets\prod_secret.env    (git-ignored, plain text, KEY=VALUE)
#
#   Examples:
#     powershell -ExecutionPolicy Bypass -File deploy\prod\apply.ps1
#     powershell -ExecutionPolicy Bypass -File deploy\prod\apply.ps1 -SkipVerify
#     powershell -ExecutionPolicy Bypass -File deploy\prod\apply.ps1 -ConfigOnly
#
#   NOTE: this file must stay ASCII-only (Windows PowerShell 5.1 reads .ps1 as ANSI).
# =====================================================================
param(
    [string]$Container = "maintain-ubuntu",
    [string]$Key = "",
    [string]$KeyFile = "",
    [switch]$ConfigOnly,   # only stage files + chmod, do not restart the backend
    [switch]$SkipVerify,   # skip deploy\prod\verify_prod.py
    [switch]$NoBackup
)

$ErrorActionPreference = "Stop"
$prodDir = $PSScriptRoot                      # <repo>\deploy\prod
$repoDir = Split-Path -Parent (Split-Path -Parent $prodDir)

function Info($m) { Write-Host "  $m" }
function Step($m) { Write-Host "[apply] $m" -ForegroundColor Cyan }
function Fail($m) { Write-Host "[apply][ERROR] $m" -ForegroundColor Red; exit 1 }

# ---------- 0. preflight ----------
Step "preflight"
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Fail "docker not found in PATH" }
$running = (docker inspect -f "{{.State.Running}}" $Container 2>$null)
if ($running -ne "true") { Fail "container '$Container' is not running (State.Running=$running)" }
Info "container '$Container' is running"

# ---------- 1. resolve the secret key ----------
Step "resolve CODER_API_KEY"
$secretValue = ""
if ($Key) {
    $secretValue = $Key.Trim()
    Info "source: -Key parameter"
} else {
    $candidates = @()
    if ($KeyFile) { $candidates += $KeyFile }
    if ($env:CODER_API_KEY) { $secretValue = $env:CODER_API_KEY.Trim(); Info "source: `$env:CODER_API_KEY" }
    $candidates += (Join-Path $repoDir "local\secrets\prod_secret.env")
    $candidates += (Join-Path $prodDir "secret.env")
    if (-not $secretValue) {
        foreach ($c in $candidates) {
            if (Test-Path $c) {
                $line = (Get-Content -LiteralPath $c -Encoding UTF8 |
                         Where-Object { $_ -match '^\s*CODER_API_KEY\s*=' } | Select-Object -First 1)
                if ($line) {
                    $secretValue = ($line -split '=', 2)[1].Trim().Trim('"').Trim("'")
                    Info ("source: {0}" -f $c)
                    break
                }
            }
        }
    }
}
if (-not $secretValue -or $secretValue -notlike "sk-*") {
    Info "[WARN] no usable CODER_API_KEY found."
    Info "       DeepSeek requests will DEGRADE to the local model (api stays up)."
    Info "       Provide one via -Key / -KeyFile / local\secrets\prod_secret.env"
} else {
    Info ("key loaded: {0}...{1} (len={2})" -f $secretValue.Substring(0, 7), $secretValue.Substring($secretValue.Length - 4), $secretValue.Length)
}

# ---------- 2. backup current container config ----------
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupDir = Join-Path $repoDir ("local\backup\prod_cfg_" + $stamp)
if (-not $NoBackup) {
    Step "backup current config -> $backupDir"
    New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
    $pairs = @(
        @("/opt/start.sh", "start.sh"),
        @("/opt/restart-backend.sh", "restart-backend.sh"),
        @("/opt/maintain/env.prod", "env.prod"),
        @("/opt/maintain/secret.env", "secret.env")
    )
    foreach ($p in $pairs) {
        # test first: docker cp on a missing path writes to stderr and (with Stop) kills the script
        docker exec $Container test -f $p[0] 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) { Info ("skip {0} (absent in container)" -f $p[0]); continue }
        $dst = Join-Path $backupDir $p[1]
        docker cp ("{0}:{1}" -f $Container, $p[0]) $dst | Out-Null
        if (Test-Path $dst) { Info ("saved {0}" -f $p[1]) } else { Info ("copy failed: {0}" -f $p[0]) }
    }
}

# ---------- 3. stage files with LF endings ----------
Step "stage files (LF, UTF-8 no BOM)"
$stage = Join-Path $env:TEMP ("maintain_prod_cfg_" + $stamp)
New-Item -ItemType Directory -Force -Path $stage | Out-Null
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Stage-File($src, $name) {
    if (-not (Test-Path $src)) { Fail ("missing source file: {0}" -f $src) }
    $text = [System.IO.File]::ReadAllText($src)
    $text = $text -replace "`r`n", "`n" -replace "`r", "`n"
    $out = Join-Path $stage $name
    [System.IO.File]::WriteAllText($out, $text, $utf8)
    return $out
}

$fStart = Stage-File (Join-Path $prodDir "start.sh") "start.sh"
$fRestart = Stage-File (Join-Path $prodDir "restart-backend.sh") "restart-backend.sh"
$fEnv = Stage-File (Join-Path $prodDir "env.prod") "env.prod"

$fSecret = Join-Path $stage "secret.env"
if ($secretValue) {
    $body = "# generated by deploy/prod/apply.ps1 at $stamp (do not commit)`nCODER_API_KEY=$secretValue`n"
    [System.IO.File]::WriteAllText($fSecret, $body, $utf8)
} else {
    $body = "# generated by deploy/prod/apply.ps1 at $stamp - NO KEY AVAILABLE`n#CODER_API_KEY=`n"
    [System.IO.File]::WriteAllText($fSecret, $body, $utf8)
}
Info "staged in $stage"

# ---------- 4. copy into the container ----------
Step "docker cp -> container"
docker cp $fStart    "${Container}:/opt/start.sh"
docker cp $fRestart  "${Container}:/opt/restart-backend.sh"
docker cp $fEnv      "${Container}:/opt/maintain/env.prod"
docker cp $fSecret   "${Container}:/opt/maintain/secret.env"
if ($LASTEXITCODE -ne 0) { Fail "docker cp failed" }

# ---------- 5. permissions ----------
Step "chmod"
docker exec $Container bash -lc "chmod 755 /opt/start.sh /opt/restart-backend.sh; chmod 600 /opt/maintain/env.prod /opt/maintain/secret.env; ls -l /opt/start.sh /opt/restart-backend.sh /opt/maintain/env.prod /opt/maintain/secret.env"
if ($LASTEXITCODE -ne 0) { Fail "chmod failed" }

if ($ConfigOnly) {
    Step "ConfigOnly -> skip restart. Run: docker exec $Container bash /opt/restart-backend.sh --force"
    exit 0
}

# ---------- 6. restart backend (force: reload env) ----------
Step "restart backend (--force)"
$out = docker exec $Container bash /opt/restart-backend.sh --force 2>&1
$out | ForEach-Object { Info $_ }
if (($out -join "`n") -notmatch "\[ENV\]") { Info "[WARN] restart output carried no [ENV] marker" }
if (($out -join "`n") -match "injected=no") {
    Info "[WARN] container reports CODER_API_KEY injected=no -> DeepSeek calls will degrade to local"
} elseif (($out -join "`n") -match "injected=yes") {
    Info "confirmed: CODER_API_KEY injected=yes"
}

# ---------- 7. host-side health check ----------
if (-not $SkipVerify) {
    Step "verify_prod.py"
    $verify = Join-Path $prodDir "verify_prod.py"
    python $verify
    if ($LASTEXITCODE -ne 0) { Fail "verify_prod.py reported failures (see output above)" }
} else {
    Info "verification skipped (-SkipVerify)"
}

Step "done. container=$Container backup=$backupDir"
