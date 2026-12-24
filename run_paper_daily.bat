@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "logs" mkdir "logs"
echo [%date% %time%] 開始執行每日模擬盤後運算與 LINE 推播...>> "logs\daily_paper.log"
python main.py --mode paper >> "logs\daily_paper.log" 2>&1
echo [%date% %time%] 執行結束（ExitCode=%errorlevel%）>> "logs\daily_paper.log"
