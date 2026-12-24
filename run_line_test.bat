@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在發送 LINE 連線測試訊息...
python main.py --mode line-test
echo.
pause
