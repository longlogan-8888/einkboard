"""CLI: python -m einkboard <lệnh>

  preview [--demo]     Dựng ảnh vào data/out/ mà không cần thiết bị
  run [--force]        Lượt chạy theo lịch (kiểm tra khung giờ/hạn); --force: chạy ngay
  scan                 Liệt kê thiết bị Bluetooth LE xung quanh
  set-ical NAME        Lưu URL iCal bí mật của nguồn NAME vào Windows Credential Manager
  del-ical NAME        Xoá URL iCal đã lưu
  status               Xem trạng thái lần chạy gần nhất
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import sys

from . import app, ble_epd
from .config import KEYRING_SERVICE, load


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        if s is not None and hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="einkboard")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("preview")
    p.add_argument("--demo", action="store_true", help="dùng dữ liệu mẫu (ảnh gắn nhãn DEMO)")
    r = sub.add_parser("run")
    r.add_argument("--force", action="store_true", help="bỏ qua kiểm tra khung giờ/hạn")
    r.add_argument("--no-send", action="store_true", help="chỉ dựng ảnh, không gửi BLE")
    r.add_argument("-v", "--verbose", action="store_true")
    sc = sub.add_parser("scan")
    sc.add_argument("--timeout", type=float, default=10.0)
    si = sub.add_parser("set-ical")
    si.add_argument("name")
    di = sub.add_parser("del-ical")
    di.add_argument("name")
    sub.add_parser("status")
    a = ap.parse_args(argv)
    cfg = load()

    if a.cmd == "preview":
        app.setup_logging(cfg, verbose=True)
        res = app.run(cfg, force=True, send=False, demo=a.demo)
        print(f"Ảnh: {res['image']}\nXem trước (x3, đúng dữ liệu sẽ gửi): {res['preview_x3']}")
        left = (f"Giá: {'OK' if res['market_ok'] else 'chưa lấy được'}" if "market_ok" in res
                else f"Quota: {'OK' if res['quota_ok'] else 'chưa lấy được'}")
        print(f"{left} · Lịch: {'OK' if res['calendar_ok'] else 'chưa lấy được'}")
        return 0
    if a.cmd == "run":
        app.setup_logging(cfg, verbose=a.verbose or sys.stdout is not None and sys.stdout.isatty())
        try:
            res = app.run(cfg, force=a.force, send=not a.no_send)
        except app.AlreadyRunning as e:
            print(f"Bỏ qua: {e}")
            return 3
        if "skipped" in res:
            print(f"Bỏ qua: {res['skipped']}")
            return 0
        sent = res.get("sent")
        print(f"Ảnh: {res['image']}")
        if isinstance(sent, ble_epd.SendResult):
            if sent.transferred:
                print(f"Đã truyền ảnh tới {sent.device}; thẻ nhận lệnh refresh ({sent.detail}).")
                print("Lưu ý: firmware không báo đã vẽ xong. Hãy nhìn màn hình để xác nhận.")
                return 0
            print(f"GỬI THẤT BẠI: {sent.detail}")
            return 2
        print(sent)
        return 0
    if a.cmd == "scan":
        for addr, name, rssi in asyncio.run(ble_epd.scan(a.timeout)):
            if name:
                mark = "  <== có thể là thẻ e-ink" if name.startswith(cfg.name_prefix) else ""
                print(f"{addr}  {rssi:>4} dBm  {name}{mark}")
        return 0
    if a.cmd == "set-ical":
        import keyring
        url = getpass.getpass(f"Dán URL iCal bí mật cho '{a.name}' (không hiện khi gõ): ").strip()
        if not url.startswith("https://"):
            print("URL không hợp lệ (phải bắt đầu bằng https://)")
            return 1
        keyring.set_password(KEYRING_SERVICE, a.name, url)
        print(f"Đã lưu vào Windows Credential Manager (mục '{KEYRING_SERVICE}', tên '{a.name}').")
        return 0
    if a.cmd == "del-ical":
        import keyring
        keyring.delete_password(KEYRING_SERVICE, a.name)
        print("Đã xoá.")
        return 0
    if a.cmd == "status":
        print(json.dumps(app.load_state(cfg), ensure_ascii=False, indent=1))
        return 0
    return 1


if __name__ == "__main__":
    code = main()
    from . import ble_epd
    if ble_epd.HUNG:
        # Luồng Bluetooth còn kẹt trong lời gọi native: thoát cứng để lượt sau chạy được.
        import logging
        import os
        logging.shutdown()
        sys.stdout.flush()
        os._exit(code if code else 2)
    sys.exit(code)
