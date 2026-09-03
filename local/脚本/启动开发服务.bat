@echo off
chcp 65001 >nul
title 养护管理平台 - 启动开发环境（dev/prod 数据分离）
setlocal

echo ============================================================
echo   本地开发环境启动（dev/prod 数据隔离）
echo   dev 环境: 独立 PG(5433) + Qdrant(6335)，数据随便造
echo   生产环境: maintain-ubuntu 容器(PG 5432 + Qdrant 6333) 不受影响
echo   模型: Ollama(宿主) qwen3:1.7b + bge-m3（与部署一致）
echo ============================================================
echo.

set "BASE=C:\Users\cc\Desktop\CC\养护管理模型"

REM ---------- 0. 启动 dev 容器（PG+Qdrant 独立数据） ----------
echo [0/4] 检查 dev 环境容器（maintain-dev-pg/qdrant）...
docker ps --filter "name=maintain-dev" --format "{{.Status}}" 2>nul | find /I "Up" >nul
if %errorlevel%==0 (
    echo       dev 容器已在运行
) else (
    echo       正在启动 dev 容器（docker compose）...
    pushd "%BASE%\local"
    docker compose -f docker-compose.dev.yml up -d
    popd
    timeout /t 10 /nobreak >nul
    echo       dev 容器已启动
)

REM ---------- 1. Ollama ----------
echo [1/4] 检查 Ollama（:11434）...
tasklist /FI "IMAGENAME eq ollama.exe" 2>nul | find /I "ollama.exe" >nul
if %errorlevel%==0 (
    echo       Ollama 已在运行
) else (
    echo       正在启动 Ollama...
    start "OllamaServe" /min "%BASE%\local\ollama\ollama.exe" serve
    timeout /t 3 /nobreak >nul
)

REM ---------- 2. 本地后端（连 dev 环境） ----------
echo [2/4] 启动本地后端（:8000，连 dev PG 5433 + dev Qdrant 6335）...
netstat -ano | findstr "LISTENING" | findstr ":8000 " >nul
if %errorlevel%==0 (
    echo       本地后端已在运行
) else (
    pushd "%BASE%\services\maintain-saas"
    start "MaintainBackend" /min cmd /c "set OLLAMA_HOST=http://127.0.0.1:11434&& set LLM_MODEL=qwen3:1.7b&& set QDRANT_MODE=server&& set QDRANT_URL=http://127.0.0.1:6335&& set DB_URL=postgresql://maintain:maintain123@127.0.0.1:5433/maintain&& python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"
    popd
    timeout /t 8 /nobreak >nul
    echo       本地后端已启动（dev 环境）
)

REM ---------- 3. 前端 ----------
echo [3/4] 启动前端（:5174）...
netstat -ano | findstr "LISTENING" | findstr ":5174 " >nul
if %errorlevel%==0 (
    echo       前端已在运行
) else (
    pushd "%BASE%\frontend"
    start "MaintainFrontend" /min cmd /c "npm run dev"
    popd
    timeout /t 6 /nobreak >nul
    echo       前端已启动
)

echo.
echo ============================================================
echo   开发环境就绪：
echo   本地开发:  http://127.0.0.1:5174  (前端) / 8000 (后端)
echo   dev 数据:  PG 5433 + Qdrant 6335（docker-data-dev/，随便造）
echo   ※ 生产交付版 maintain-ubuntu（8090/8001/5432/6333）不受影响
echo   交付数据重置: 运行 local\脚本\research\init_dev_env.py
echo ============================================================
pause
