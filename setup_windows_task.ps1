# 一鍵建立 Windows 工作排程器任務：每週一至週五 15:00 自動執行收盤模擬與 LINE 推播
$ErrorActionPreference = "Stop"
$TaskName = "TW_Paper_Trader_Daily_LINE"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BatPath = Join-Path $ScriptDir "run_paper_daily.bat"

if (-not (Test-Path $BatPath)) {
    throw "找不到 $BatPath，請確認本腳本放在專案根目錄內。"
}

$Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$BatPath`"" -WorkingDirectory $ScriptDir
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "15:00"
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
Write-Host "✅ 已建立排程任務：$TaskName（每週一至五 15:00 自動執行，紀錄會寫入 logs\daily_paper.log）"
Write-Host "若日後要移除排程，可執行：Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
