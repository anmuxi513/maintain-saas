@echo off
chcp 65001 >nul
title 养护管理平台 - 停止服务
echo ============================================================
echo   养护管理平台 - 停止所有服务
echo ============================================================
echo.

REM ---------- 停止前端 (5174) ----------
echo [1/3] 停止前端 (Vite :5174)...
for /f "tokens=5" %%p in ('netstat -ano ^| findstr "LISTENING" ^| findstr ":5174 "') do (
    taskkill /PID %%p /F >nul 2>&1 && echo       已停止 PID %%p
)

REM ---------- 停止后端 (8000) ----------
echo [2/3] 停止后端 (FastAPI :8000)...
for /f "tokens=5" %%p in ('netstat -ano ^| findstr "LISTENING" ^| findstr ":8000 "') do (
    taskkill /PID %%p /F >nul 2>&1 && echo       已停止 PID %%p
)

REM ---------- 停止 Ollama ----------
echo [3/3] 停止 Ollama（本地大模型）...
taskkill /IM ollama.exe /F >nul 2>&1 && echo       已停止 ollama.exe

echo.
echo ============================================================
echo   所有服务已停止。
echo ============================================================
pause
