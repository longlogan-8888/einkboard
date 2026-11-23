# Gỡ tác vụ tự động EinkBoard (không xoá code, cấu hình hay URL iCal đã lưu).
if (Get-ScheduledTask -TaskName 'EinkBoard' -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName 'EinkBoard' -Confirm:$false
    Write-Host 'Đã gỡ tác vụ EinkBoard.'
} else {
    Write-Host 'Không có tác vụ EinkBoard.'
}
