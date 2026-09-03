@echo off
chcp 65001 >nul
title 养护管理平台 - 开发环境一键启动
setlocal

echo ============================================================
echo   养护管理平台 - 开发环境一键启动
echo   （dev 数据独立：PG 5433 + Qdrant 6335，不影响生产容器）
echo   生产交付版（maintain-ubuntu 容器）请单独用 docker start
echo ============================================================
echo.
call "%~dp0启动开发服务.bat"
