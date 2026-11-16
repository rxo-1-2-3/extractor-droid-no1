@echo off
rem 抽出ロイド君1号 ワンクリック起動（このファイルをダブルクリック）
rem 実体は setup\launch.ps1。PowerShell の実行制限を一時的に外して起動する。
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\launch.ps1"
if errorlevel 1 pause
