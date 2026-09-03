@echo off
chcp 65001 >nul
title 养护管理平台 - 停止开发环境
setlocal

echo ============================================================
echo   养护管理平台 - 停止开发环境（dev 容器 + 本地服务）
echo   说明：生产交付容器 maintain-ubuntu 不受影响
echo ============================================================
echo.

REM ---------- 停止前端 (5174) ----------
echo [1/5] 停止前端 (Vite :5174)...
for /f "tokens=5" %%p in ('netstat -ano ^| findstr "LISTENING" ^| findstr ":5174 "') do (
    taskkill /PID %%p /F >nul 2>&1 && echo       已停止 PID %%p
)

REM ---------- 停止本地后端 (8000) ----------
echo [2/5] 停止本地后端 (FastAPI :8000)...
for /f "tokens=5" %%p in ('netstat -ano ^| findstr "LISTENING" ^| findstr ":8000 "') do (
    taskkill /PID %%p /F >nul 2>&1 && echo       已停止 PID %%p
)

REM ---------- 停止 dev 容器（PG 5433 + Qdrant 6335） ----------
echo [3/5] 停止 dev 环境容器（maintain-dev-pg / maintain-dev-qdrant）...
docker stop maintain-dev-pg maintain-dev-qdrant 2>nul && echo       已停止 dev 容器

REM ---------- 停止 Ollama ----------
echo [4/5] 停止 Ollama（本地大模型）...
taskkill /IM ollama.exe /F >nul 2>&1 && echo       已停止 ollama.exe

echo.
echo ============================================================
echo   开发环境已停止。
echo   生产交付容器 maintain-ubuntu 仍在运行：
echo     docker stop maintain-ubuntu   （如需停止）
echo     docker start maintain-ubuntu  （重新启动，自动拉起全部服务）
echo ============================================================
pause
