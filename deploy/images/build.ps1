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
    [switch]$SkipWeb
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
