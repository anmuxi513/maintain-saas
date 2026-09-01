@echo off
chcp 65001 >nul
title 养护管理平台 - 一键启动
setlocal

echo ============================================================
echo   养护管理平台 - 一键启动脚本
echo   包含：Ollama(本地大模型) + 后端API(8000) + 前端(5174)
echo ============================================================
echo.

REM ---------- 路径配置 ----------
set "BASE=C:\Users\cc\Desktop\CC\养护管理模型"
set "OLLAMA_EXE=%BASE%\_research\ollama_portable\ollama.exe"
set "BACKEND_DIR=%BASE%\maintain-saas"
set "FRONTEND_DIR=%BASE%\frontend"

REM ---------- 1. 启动 Ollama ----------
echo [1/3] 检查 Ollama（本地大模型服务）...
tasklist /FI "IMAGENAME eq ollama.exe" 2>nul | find /I "ollama.exe" >nul
if %errorlevel%==0 (
    echo       Ollama 已在运行
) else (
    echo       正在启动 Ollama...
    start "OllamaServe" /min "%OLLAMA_EXE%" serve
    timeout /t 3 /nobreak >nul
    echo       Ollama 已启动
)

REM ---------- 2. 启动后端 ----------
echo [2/3] 检查后端 API（FastAPI :8000）...
netstat -ano | findstr "LISTENING" | findstr ":8000 " >nul
if %errorlevel%==0 (
    echo       后端已在运行 (http://127.0.0.1:8000)
) else (
    echo       正在启动后端...
    pushd "%BACKEND_DIR%"
    start "MaintainBackend" /min cmd /c "python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"
    popd
    timeout /t 5 /nobreak >nul
    echo       后端已启动
)

REM ---------- 3. 启动前端 ----------
echo [3/3] 检查前端（Vite :5174）...
netstat -ano | findstr "LISTENING" | findstr ":5174 " >nul
if %errorlevel%==0 (
    echo       前端已在运行 (http://127.0.0.1:5174)
) else (
    echo       正在启动前端...
    pushd "%FRONTEND_DIR%"
    start "MaintainFrontend" /min cmd /c "npm run dev"
    popd
    timeout /t 6 /nobreak >nul
    echo       前端已启动
)

REM ---------- 输出访问地址 ----------
echo.
echo ============================================================
echo   启动完成！访问地址：
echo.
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do (
    set "IP=%%a"
)
set "IP=%IP: =%"
echo   本机访问:   http://127.0.0.1:5174
if not "%IP%"=="" (
    echo   局域网访问: http://%IP%:5174   ^(同事可用此地址^)
)
echo.
echo   后端 API 文档: http://127.0.0.1:8000/docs
echo ============================================================
echo.
echo 提示：关闭本窗口不会停止服务。如需停止，请运行「停止服务.bat」
pause
