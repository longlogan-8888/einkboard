"""Gửi ảnh tới thẻ e-ink chạy firmware EPD-nRF5 (tsl0922) qua Bluetooth LE GATT.

Giao thức lấy từ mã nguồn web uploader chính thức (html/js/main.js, rle.js) và firmware
(EPD/EPD_service.c/.h) của https://github.com/tsl0922/EPD-nRF5 :
- Service 62750001-d828-918d-fb46-b6c11c675aec, characteristic lệnh ...0002 (write + notify).
- 0x01 INIT (không payload: dùng driver đã lưu trên thẻ), thẻ báo "mtu=N rle=1".
- 0x30 WRITE_IMG: [0x30, flag, data...]; flag bit0 = mặt phẳng đỏ, bit1 = gói đầu, bit2 = RLE.
- 0x05 REFRESH.
Firmware KHÔNG gửi xác nhận đã vẽ xong màn hình, nên kết quả tối đa là
"đã truyền ảnh + thẻ nhận lệnh refresh", không phải "đã hiển thị".
"""
from __future__ import annotations

import asyncio
import logging
import re
import sys
from dataclasses import dataclass

log = logging.getLogger(__name__)

SERVICE = "62750001-d828-918d-fb46-b6c11c675aec"
CHAR_CMD = "62750002-d828-918d-fb46-b6c11c675aec"
CMD_INIT, CMD_REFRESH, CMD_WRITE_IMG = 0x01, 0x05, 0x30
DEFAULT_MTU_DATA = 20  # firmware: GATT_MTU_SIZE_DEFAULT - 3
WITH_RESPONSE_EVERY = 50


class SendError(Exception):
    pass


@dataclass
class SendResult:
    transferred: bool
    refresh_acked: bool
    detail: str
    device: str = ""
    battery_mv: int | None = None  # nếu thẻ gửi "v=<mV>" trong lúc kết nối


# ------------------------------------------------------------------ RLE (rle.js)

def rle_encode(data: bytes, max_code: int = 129) -> list[bytes]:
    """Trả danh sách 'mã' RLE hoàn chỉnh (để cắt gói đúng ranh giới mã).

    Lặp: [0x80 | (n-3), v] với n = 3..130. Literal: [n-1, b1..bn] với n = 1..128.
    max_code: độ dài tối đa của một mã (để mỗi mã lọt trong một gói BLE).
    """
    codes, i, n = [], 0, len(data)
    lit = bytearray()
    lit_max = max(1, min(128, max_code - 1))

    def flush():
        while lit:
            part = lit[:lit_max]
            codes.append(bytes([len(part) - 1]) + bytes(part))
            del lit[:lit_max]

    while i < n:
        j = i
        while j < n and data[j] == data[i] and j - i < 130:
            j += 1
        run = j - i
        if run >= 3:
            flush()
            codes.append(bytes([0x80 | (run - 3), data[i]]))
            i = j
        else:
            lit.append(data[i])
            i += 1
    flush()
    return codes


def rle_decode(stream: bytes) -> bytes:
    out, i = bytearray(), 0
    while i < len(stream):
        c = stream[i]
        if c & 0x80:
            out += bytes([stream[i + 1]]) * ((c & 0x7F) + 3)
            i += 2
        else:
            out += stream[i + 1:i + 2 + c]
            i += c + 2
    return bytes(out)


def build_packets(plane: bytes, red: bool, payload_max: int, allow_rle: bool) -> list[bytes]:
    """Đóng gói WRITE_IMG cho một mặt phẳng. payload_max = số byte dữ liệu tối đa mỗi gói
    (sau 2 byte header), theo web: chunkSize = mtu - 2."""
    packets = []
    base = 0x01 if red else 0x00
    codes = rle_encode(plane, payload_max) if allow_rle else None
    if codes is not None and sum(map(len, codes)) < len(plane):
        cur = bytearray()
        chunks = []
        for c in codes:
            if len(cur) + len(c) > payload_max and cur:
                chunks.append(bytes(cur))
                cur = bytearray()
            cur += c
        if cur:
            chunks.append(bytes(cur))
        flag_rle = 0x04
    else:
        chunks = [plane[i:i + payload_max] for i in range(0, len(plane), payload_max)]
        flag_rle = 0x00
    for i, ch in enumerate(chunks):
        flag = base | (0x02 if i == 0 else 0x00) | flag_rle
        packets.append(bytes([CMD_WRITE_IMG, flag]) + ch)
    return packets


# ------------------------------------------------------------------ BLE

async def scan(timeout: float = 10.0) -> list[tuple[str, str, int]]:
    from bleak import BleakScanner
    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    return sorted(((a, (dev.name or adv.local_name or ""), adv.rssi)
                   for a, (dev, adv) in found.items()), key=lambda t: -t[2])


async def _find(address: str, prefix: str, timeout: float):
    from bleak import BleakScanner
    if address:
        dev = await BleakScanner.find_device_by_address(address, timeout=timeout)
    else:
        dev = await BleakScanner.find_device_by_filter(
            lambda d, adv: (d.name or adv.local_name or "").startswith(prefix), timeout=timeout)
    if dev is None:
        raise SendError(f"không tìm thấy thiết bị ({address or prefix + '*'}) trong {timeout:.0f}s")
    return dev


async def _send_once(bw: bytes, red: bytes | None, address: str, prefix: str,
                     scan_timeout: float, use_rle: bool) -> SendResult:
    from bleak import BleakClient

    dev = await _find(address, prefix, scan_timeout)
    notes: asyncio.Queue[bytes] = asyncio.Queue()
    async with BleakClient(dev, timeout=20.0, **_NO_GATT_CACHE) as client:
        await client.start_notify(CHAR_CMD, lambda _c, data: notes.put_nowait(bytes(data)))
        await client.write_gatt_char(CHAR_CMD, bytes([CMD_INIT]), response=True)
        mtu_data, rle_ok = DEFAULT_MTU_DATA, False
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 3.0
        while loop.time() < deadline:
            try:
                msg = await asyncio.wait_for(notes.get(), deadline - loop.time())
            except asyncio.TimeoutError:
                break
            m = re.match(rb"mtu=(\d+)", msg)
            if m:
                mtu_data = int(m.group(1))
                rle_ok = b"rle=1" in msg
                break
        # không vượt quá MTU thực tế mà Windows thương lượng được
        mtu_data = max(20, min(mtu_data, client.mtu_size - 3))
        payload_max = mtu_data - 2
        planes = [(bw, False)] + ([(red, True)] if red is not None else [])
        count = 0
        for plane, is_red in planes:
            for pkt in build_packets(plane, is_red, payload_max, use_rle and rle_ok):
                count += 1
                await client.write_gatt_char(CHAR_CMD, pkt, response=(count % WITH_RESPONSE_EVERY == 0))
        await client.write_gatt_char(CHAR_CMD, bytes([CMD_REFRESH]), response=True)
        try:
            await client.stop_notify(CHAR_CMD)
        except Exception:  # noqa: BLE001 - thẻ có thể đang bận refresh
            pass
    return SendResult(True, True, f"{count} gói, MTU dữ liệu {mtu_data}, RLE {'bật' if use_rle and rle_ok else 'tắt'}",
                      f"{dev.name or ''} {dev.address}".strip())


# ------------------------------------------------- bản fork VN của shop (2.13" / 2.9")
# Theo index.html của https://tanhoangphuc842002-rgb.github.io/ (uploadNrf52Image):
#   2.9"  (panel 0x29, 296x128): SET_TIME mode 0 -> INIT, chờ "t=..." -> lớp đen -> lớp đỏ
#                                -> SET_TIME mode 3 -> REFRESH -> giữ kết nối ~32 s.
#   2.13" (panel 0x21, 250x128): SET_TIME mode 0 -> INIT (nghỉ 100 ms) -> lớp đen -> lớp đỏ
#                                -> REFRESH -> giữ kết nối ~32 s. Cờ WRITE_IMG kiểu cũ: gói đầu 0x00, gói sau 0xF0;
#   lớp đen | 0x0F, lớp đỏ | 0x00. Mỗi gói ghi có phản hồi, nghỉ 8 ms.
CMD_SET_TIME = 0x20
VN_CHUNK_DEFAULT = 128
VN_INIT_TIMEOUT = 45.0  # web của shop chờ "t=..." tối đa 45 s


def build_packets_vn(plane: bytes, black: bool, chunk: int) -> list[bytes]:
    out = []
    for off in range(0, len(plane), chunk):
        flag = (0x00 if off == 0 else 0xF0) | (0x0F if black else 0x00)
        out.append(bytes([CMD_WRITE_IMG, flag]) + plane[off:off + chunk])
    return out


def set_time_packet(mode: int, tz_hours: int, now_ts: int | None = None) -> bytes:
    import time
    t = int(now_ts if now_ts is not None else time.time())
    return bytes([CMD_SET_TIME, (t >> 24) & 0xFF, (t >> 16) & 0xFF, (t >> 8) & 0xFF, t & 0xFF,
                  tz_hours & 0xFF, mode & 0xFF])


PANEL_WIDTH = {0x29: 296, 0x21: 250}  # byte 13 của gói cấu hình -> bề rộng màn (cao 128)
PANEL_NAME = {0x29: '2.9"', 0x21: '2.13"'}


# Windows giữ cache GATT; sau một lần kết nối hỏng cache có thể thiếu dịch vụ của thẻ
# (BleakCharacteristicNotFoundError). Luôn đọc lại dịch vụ từ thẻ.
_NO_GATT_CACHE = {"winrt": {"use_cached_services": False}} if sys.platform == "win32" else {}


class FatalSendError(SendError):
    """Lỗi không nên thử lại (sai loại màn, thẻ bị khoá)."""


async def _send_once_vn(black: bytes, red: bytes, width: int, address: str, prefix: str,
                        scan_timeout: float, tz_hours: int, refresh_wait: float) -> SendResult:
    from bleak import BleakClient

    dev = await _find(address, prefix, scan_timeout)
    notes: asyncio.Queue[bytes] = asyncio.Queue()
    info: dict = {}

    def on_note(_c, data: bytearray):
        b = bytes(data)
        mv = re.match(rb"^v=(\d{3,5})\s*$", b) if 5 <= len(b) <= 12 else None
        if mv and 500 <= int(mv.group(1)) <= 10000:  # giống shared-battery.js của shop
            info["battery_mv"] = int(mv.group(1))
            return
        if 8 <= len(b) <= 64 and b[7] in (1, 2, 3, 4, 5, 7) and "model" not in info:
            info["model"] = b[7]
            info["panel"] = b[13] if len(b) > 13 else None
        notes.put_nowait(b)

    async def wait_for(pattern: bytes, timeout: float) -> bytes | None:
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while loop.time() < end:
            try:
                msg = await asyncio.wait_for(notes.get(), end - loop.time())
            except asyncio.TimeoutError:
                return None
            if re.match(pattern, msg):
                return msg
            m = re.match(rb"mtu=(\d+)", msg)
            if m:
                info["mtu"] = int(m.group(1))
            if msg.startswith(b"activation=locked"):
                raise FatalSendError("thẻ báo activation=locked (bị khoá bởi shop)")
        return None

    async def write(pkt: bytes):
        await client.write_gatt_char(CHAR_CMD, pkt, response=True)

    async with BleakClient(dev, timeout=20.0, **_NO_GATT_CACHE) as client:
        await client.start_notify(CHAR_CMD, on_note)
        await asyncio.sleep(0.3)
        if info.get("model") not in (None, 2):
            raise FatalSendError(f"thẻ báo model {info['model']}, không phải màn nhỏ 2.13\"/2.9\" (model 2)")
        panel = info.get("panel")
        if panel not in PANEL_WIDTH:
            raise FatalSendError(f"không nhận diện được panel (byte 13 = {panel!r}); không gửi để tránh ghi sai")
        if PANEL_WIDTH[panel] != width:
            raise FatalSendError(f"thẻ là màn {PANEL_NAME[panel]} ({PANEL_WIDTH[panel]}x128) nhưng ảnh rộng {width}. "
                                 f"Đặt device.width = {PANEL_WIDTH[panel]} trong config.toml")
        is290 = panel == 0x29
        await write(set_time_packet(0, tz_hours))           # dừng đồng hồ trước INIT
        await asyncio.sleep(0.15)
        await write(bytes([CMD_INIT]))
        if is290:
            if await wait_for(rb"t=\d+", VN_INIT_TIMEOUT) is None:
                raise SendError("thẻ không trả lời INIT (không thấy 't=...') trong 45 s")
        else:
            await asyncio.sleep(0.1)                         # web shop: 2.13" chỉ nghỉ 100 ms
            await wait_for(rb"t=\d+", 0.5)                   # nhận mtu=/t= nếu có, không bắt buộc
        chunk = VN_CHUNK_DEFAULT
        if "mtu" in info:
            chunk = max(18, min(244, info["mtu"] - 2))
        chunk = max(18, min(chunk, client.mtu_size - 3 - 2))  # vừa MTU Windows đã thương lượng
        count = 0
        for plane, is_black in ((black, True), (red, False)):
            for pkt in build_packets_vn(plane, is_black, chunk):
                await write(pkt)
                count += 1
                await asyncio.sleep(0.008)
        if is290:
            await write(set_time_packet(3, tz_hours))        # chỉ màn 2.9" (theo web shop)
        await write(bytes([CMD_REFRESH]))
        await asyncio.sleep(refresh_wait)                   # web của shop chờ 32 s
    detail = f"{count} gói x {chunk} byte; màn {PANEL_NAME[panel]} (panel {hex(panel)})"
    if info.get("battery_mv"):
        detail += f"; pin {info['battery_mv']} mV"
    return SendResult(True, True, detail, f"{dev.name or ''} {dev.address}".strip(), info.get("battery_mv"))


HUNG = False   # True khi một lần gửi bị treo trong lời gọi native (Windows BLE) -> nên thoát cứng


def _run_with_watchdog(make_coro, timeout: float, grace: float | None = None):
    """Chạy coroutine trong thread riêng. asyncio.wait_for không cắt được lời gọi WinRT
    bị kẹt (vòng lặp sự kiện bị chặn), nên luồng chính tự canh giờ và bỏ cuộc."""
    import sys
    import threading
    import traceback
    box: dict = {}
    grace = min(15.0, timeout) if grace is None else grace

    def work():
        try:
            box["ok"] = asyncio.run(asyncio.wait_for(make_coro(), timeout))
        except BaseException as e:  # noqa: BLE001 - chuyển lỗi về luồng chính
            box["err"] = e

    t = threading.Thread(target=work, name="ble-send", daemon=True)
    t.start()
    t.join(timeout + grace)
    if t.is_alive():
        frame = sys._current_frames().get(t.ident)
        stack = "".join(traceback.format_stack(frame)[-6:]) if frame else "(không lấy được)"
        log.error("BLE treo quá %.0fs, chỗ đang kẹt:\n%s", timeout + grace, stack)
        raise HungSendError(f"Bluetooth của Windows bị treo quá {timeout + grace:.0f}s")
    if "err" in box:
        raise box["err"]
    return box["ok"]


class HungSendError(FatalSendError):
    pass


def send_image(bw: bytes, red: bytes | None, *, address: str, prefix: str, scan_timeout: float,
               retries: int, use_rle: bool, protocol: str = "vn", width: int = 250, tz_hours: int = 7,
               refresh_wait: float = 32.0, attempt_timeout: float = 150.0) -> SendResult:
    global HUNG
    last = None
    for i in range(max(1, retries)):
        try:
            if protocol in ("vn", "vn290"):
                if red is None:
                    raise FatalSendError("giao thức vn cần ảnh 3 màu (color_mode = 'bwr')")
                make = lambda: _send_once_vn(bw, red, width, address, prefix, scan_timeout, tz_hours, refresh_wait)  # noqa: E731
            else:
                make = lambda: _send_once(bw, red, address, prefix, scan_timeout, use_rle)  # noqa: E731
            return _run_with_watchdog(make, attempt_timeout)
        except Exception as e:  # noqa: BLE001 - BLE: thử lại hữu hạn
            if isinstance(e, HungSendError):
                HUNG = True
            last = e
            log.warning("Gửi BLE lần %d/%d lỗi: %s: %s", i + 1, retries, type(e).__name__, e)
            if isinstance(e, FatalSendError):
                break
            if i < retries - 1:
                import time
                time.sleep(5 * (i + 1))
    return SendResult(False, False, f"{type(last).__name__}: {last}")
