"""Bảng e-ink: quota Claude Pro + lịch hôm nay, gửi qua BLE (EPD-nRF5)."""

import sys as _sys

__version__ = "0.1.0"

if _sys.platform == "win32":
    # Python 3.12+ hỏi WMI trong platform.uname()/system() (keyring, jaraco gọi lúc import).
    # Khi dịch vụ WMI của Windows bị kẹt, lời gọi này treo vô hạn và cả lượt chạy đứng theo.
    # Báo lỗi để platform dùng đường dự phòng (biến môi trường / registry), không cần WMI.
    import platform as _platform

    if hasattr(_platform, "_wmi_query"):
        def _no_wmi(*_a, **_k):
            raise OSError("einkboard: bỏ qua truy vấn WMI")

        _platform._wmi_query = _no_wmi
