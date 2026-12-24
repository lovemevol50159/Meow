@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在啟動台股 100 萬模擬交易系統（離線測試＋預覽 LINE 推播排版）...
python main.py --mode demo --dry-run-line
echo.
pause
