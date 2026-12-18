@echo off
chcp 65001 >nul
cd /d %~dp0
echo === Revizor ===
echo.
echo [1/2] Запуск API на http://127.0.0.1:8010
echo [2/2] Запуск worker (фоновые сканирования)
echo.
start "lingua-api" cmd /k ".venv\Scripts\python.exe run.py"
timeout /t 2 >nul
start "lingua-worker" cmd /k ".venv\Scripts\python.exe -m app.worker"
echo.
echo Оба процесса запущены в отдельных окнах.
echo Фронтенд: открой http://127.0.0.1:8010 (после npm run build) 
echo или dev-режим: cd frontend ^&^& npm run dev
echo.
pause
