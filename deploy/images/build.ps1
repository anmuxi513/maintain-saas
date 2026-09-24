# 养护管理 SaaS · 镜像构建与导出（一键脚本）
#
# 作用：在本机构建"后端 + 前端"两个镜像并导出为 tar，供上传到服务器 docker load。
# 用法（在工作区根目录执行）：
#   pwsh deploy/images/build.ps1                    # 用当天日期做 tag
#   pwsh deploy/images/build.ps1 -Tag 20260916      # 指定 tag
#   pwsh deploy/images/build.ps1 -SkipWeb           # 只做后端镜像
#
# 产物：local/images/maintain-backend-py312-<tag>.tar
#       local/images/maintain-web-<tag>.tar
#       （local/ 已 git 忽略，tar 不入库）

param(
    [string]$Tag = (Get-Date -Format 'yyyyMMdd'),
    [switch]$SkipWeb,
    # 前端 base（子路径部署必须给，如 /maintain/）。
    # 指定后会**先自动构建前端**（用 Node 20+ + 正确的 VITE_* 变量），再打镜像。
    # 不指定则沿用现有 frontend/dist（注意：若该 dist 未按子路径构建，线上会 404 白屏）
    [string]$WebBase = '',
    # Node 目录（可选）。不填则自动探测：PATH 里的 node 若 >=20 用它，否则用 C:\nvm\v22.22.2
    [string]$NodeDir = ''
)

$ErrorActionPreference = 'Continue'   # docker 把进度写 stderr，不能当致命错误；失败与否用 $LASTEXITCODE 判定
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)   # 工作区根
Set-Location $root

$imgDir = Join-Path $root 'local/images'
New-Item -ItemType Directory -Force -Path $imgDir | Out-Null
$backendTag = "maintain/backend:py312-$Tag"
$webTag = "maintain/web:$Tag"

Write-Host "=== 1/4 构建后端镜像 $backendTag ===" -ForegroundColor Cyan
docker build --provenance=false --sbom=false `
    -f deploy/images/Dockerfile.backend `
    -t $backendTag services
if ($LASTEXITCODE -ne 0) { throw "后端镜像构建失败" }

Write-Host "=== 2/4 后端镜像冒烟验证（依赖可导入） ===" -ForegroundColor Cyan
docker run --rm --entrypoint /opt/py312/bin/python $backendTag -c "import fastapi, uvicorn, qdrant_client, ollama, pandas, openpyxl, numpy, psycopg2, multipart; print('deps ok')"
if ($LASTEXITCODE -ne 0) { throw "后端镜像依赖校验失败" }

if (-not $SkipWeb) {
    # ---- 3a) 若指定 WebBase，先用正确的 VITE_* 变量构建前端 ----
    if ($WebBase) {
        Write-Host "=== 3a/4 构建前端 dist（base=$WebBase）===" -ForegroundColor Cyan
        # 找 Node 20+（Vite 8/rolldown 需要；本机 nvm 默认可能是 v16）
        $nodeExe = $null
        if ($NodeDir) {
            $cand = Join-Path $NodeDir 'node.exe'
            if (Test-Path $cand) { $nodeExe = $cand; $env:PATH = "$NodeDir;$env:PATH" }
        }
        if (-not $nodeExe) {
            $cur = (Get-Command node -ErrorAction SilentlyContinue)
            if ($cur) {
                $v = (& node --version) -replace '^v', ''
                if ([int]($v.Split('.')[0]) -ge 20) { $nodeExe = $cur.Source }
            }
        }
        if (-not $nodeExe) {
            foreach ($d in @('C:\nvm\v22.22.2', 'C:\nvm\v20.19.0', "$env:ProgramFiles\nodejs")) {
                if (Test-Path (Join-Path $d 'node.exe')) { $nodeExe = Join-Path $d 'node.exe'; $env:PATH = "$d;$env:PATH"; break }
            }
        }
        if (-not $nodeExe) { throw "找不到 Node 20+（Vite 8 需要）。请用 -NodeDir 指定，或安装 Node 22" }
        Write-Host ("    使用 Node: {0} ({1})" -f $nodeExe, (& $nodeExe --version))
        $env:VITE_BASE     = $WebBase
        $env:VITE_API_BASE = "${WebBase}api/v1"
        $env:VITE_API_ROOT = "${WebBase}api"
        Push-Location (Join-Path $root 'frontend')
        & npm run build
        $buildOk = ($LASTEXITCODE -eq 0)
        Pop-Location
        if (-not $buildOk) { throw "前端构建失败" }
        # 校验前缀（防再次出现"线上 404 白屏"）
        $idx = Join-Path $root 'frontend/dist/index.html'
        if (-not (Select-String -Path $idx -Pattern ([regex]::Escape("${WebBase}assets/")) -Quiet)) {
            throw "前端构建产物资源前缀不是 ${WebBase}assets/ —— 会造成线上 404，已中止"
        }
        Write-Host "    [OK] dist 资源前缀校验通过（${WebBase}assets/...）" -ForegroundColor Green
    } else {
        Write-Host "=== 3a/4 跳过前端构建（未指定 -WebBase，沿用现有 frontend/dist）===" -ForegroundColor Yellow
    }

    Write-Host "=== 3/4 构建前端镜像 $webTag ===" -ForegroundColor Cyan
    $ctx = Join-Path $root 'local/tmp/webctx'
    Remove-Item $ctx -Recurse -Force -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $ctx | Out-Null
    Copy-Item (Join-Path $root 'frontend/dist') (Join-Path $ctx 'dist') -Recurse -Force
    Copy-Item (Join-Path $PSScriptRoot 'nginx.conf') (Join-Path $ctx 'nginx.conf') -Force
    docker build --provenance=false --sbom=false -f deploy/images/Dockerfile.web -t $webTag $ctx
    if ($LASTEXITCODE -ne 0) { throw "前端镜像构建失败" }
}

Write-Host "=== 4/4 导出 tar ===" -ForegroundColor Cyan
docker save -o (Join-Path $imgDir "maintain-backend-py312-$Tag.tar") $backendTag
if (-not $SkipWeb) {
    docker save -o (Join-Path $imgDir "maintain-web-$Tag.tar") $webTag
}

Get-ChildItem $imgDir -File | Select-Object Name, @{n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } } |
    Format-Table -AutoSize

Write-Host "完成。上传命令（需服务器授权）：" -ForegroundColor Green
Write-Host "  python `"local/脚本/tools/ssh_run.py`" --put local/images/<文件>.tar `"~/maintain/images`""
