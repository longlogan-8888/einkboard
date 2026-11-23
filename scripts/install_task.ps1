# Đăng ký tác vụ Windows Task Scheduler "EinkBoard" cho tài khoản hiện tại.
# - Chạy khi đăng nhập Windows (trễ 1 phút) và mỗi 30 phút một lần.
# - Mỗi lượt, script tự kiểm tra: còn trong khung giờ (mặc định trước 19:00) và đã đủ 2,5 giờ
#   kể từ lần gửi thành công gần nhất chưa. Chưa đến hạn thì thoát ngay.
# - Máy ngủ/tắt: lượt bị lỡ không chạy dồn; khi máy chạy lại chỉ cập nhật 1 lần nếu đã quá hạn.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$pyw = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pyw)) { throw "Không thấy $pyw. Hãy cài đặt trước (xem README)." }

$action = New-ScheduledTaskAction -Execute $pyw -Argument '-m einkboard run' -WorkingDirectory $root
$user = "$env:USERDOMAIN\$env:USERNAME"
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$logon.Delay = 'PT1M'
$tick = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 30)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName 'EinkBoard' -Description 'Gửi quota Claude Pro + lịch hôm nay lên màn e-ink qua Bluetooth' `
    -Action $action -Trigger @($logon, $tick) -Settings $settings -Principal $principal -Force | Out-Null
Write-Host 'Đã đăng ký tác vụ EinkBoard (khi đăng nhập + mỗi 30 phút kiểm tra hạn 2,5 giờ, dừng sau 19:00).'
