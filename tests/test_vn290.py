"""Giao thức bản fork VN (web của shop) cho màn 2.9" 296x128."""
import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from einkboard import ble_epd
from einkboard.render import BLACK, RED, WHITE, preview_from_planes_vn290, to_planes_vn290


def js_canvas2bytes_bw(img, typ):
    """Chép nguyên logic canvas2bytes_bw của web shop để đối chiếu."""
    w, h = img.size
    px = img.load()
    arr, buf = [], []
    for x in range(w - 1, -1, -1):
        for y in range(h):
            r, g, b = px[x, y]
            if typ != "bwr":
                is_red = r > 160 and r > g and r > b
                buf.append(1 if (typ == "bwr-black" and is_red) or (r > 0 and g > 0 and b > 0) else 0)
            else:
                buf.append(1 if r > 0 and g == 0 and b == 0 else 0)
            if len(buf) == 8:
                arr.append(int("".join(map(str, buf)), 2))
                buf = []
    return bytes(arr)


def sample():
    img = Image.new("RGB", (296, 128), WHITE)
    img.putpixel((295, 0), BLACK)
    img.putpixel((0, 127), RED)
    for x in range(40, 120):
        img.putpixel((x, 60), RED if x % 3 else BLACK)
    return img


def test_packing_matches_shop_js():
    img = sample()
    black, red, size = to_planes_vn290(img)
    assert size == (296, 128) and len(black) == len(red) == 296 * 16
    assert black == js_canvas2bytes_bw(img, "bwr-black")
    assert red == bytes(b ^ 0xFF for b in js_canvas2bytes_bw(img, "bwr"))
    assert black[0] == 0b01111111  # điểm đen ở (295, 0): cột đầu tiên, bit cao nhất
    assert red[-1] == 0b11111110   # điểm đỏ ở (0, 127): cột cuối, bit thấp nhất
    assert preview_from_planes_vn290(black, red, size).tobytes() == img.tobytes()


def test_packets_and_set_time():
    pk = ble_epd.build_packets_vn(bytes(300), black=True, chunk=128)
    assert [p[1] for p in pk] == [0x0F, 0xFF, 0xFF] and [len(p) for p in pk] == [130, 130, 46]
    pr = ble_epd.build_packets_vn(bytes(130), black=False, chunk=128)
    assert [p[1] for p in pr] == [0x00, 0xF0]
    assert ble_epd.set_time_packet(3, 7, 0x01020304) == bytes([0x20, 1, 2, 3, 4, 7, 3])


class FakeClient:
    def __init__(self, dev, timeout=0, model=2, panel=0x29, answer_init=True, battery=None):
        self.mtu_size = 247
        self.writes = []
        self.model, self.panel, self.answer_init, self.battery = model, panel, answer_init, battery

    async def __aenter__(self):
        FakeClient.last = self
        return self

    async def __aexit__(self, *a):
        return False

    async def start_notify(self, char, cb):
        self.cb = cb
        cfg = bytearray(22)
        cfg[7], cfg[13] = self.model, self.panel
        cb(char, cfg)

    async def write_gatt_char(self, char, data, response=False):
        assert response is True  # web shop luôn ghi có phản hồi
        self.writes.append(bytes(data))
        if data == bytes([0x01]) and self.answer_init:
            self.cb(char, bytearray(b"mtu=244"))
            if getattr(self, "battery", None):
                self.cb(char, bytearray(self.battery))
            self.cb(char, bytearray(b"t=1795000000"))


@pytest.fixture
def fake(monkeypatch):
    import bleak

    class Dev:
        name, address = "NRF_EPD_A1B2", "AA:BB:CC:DD:EE:FF"

    async def find(*a, **k):
        return Dev()
    monkeypatch.setattr(ble_epd, "_find", find)
    opts = {}
    monkeypatch.setattr(bleak, "BleakClient", lambda dev, timeout=0, **kw: FakeClient(dev, timeout, **opts))
    return opts


def send(black, red, width):
    return ble_epd.send_image(black, red, address="", prefix="NRF_EPD", scan_timeout=1, retries=3,
                              use_rle=False, protocol="vn", width=width, tz_hours=7, refresh_wait=0)


def test_full_sequence_213(fake):
    fake.update(panel=0x21, answer_init=False)  # 2.13": web shop không chờ 't='
    img = Image.new("RGB", (250, 128), WHITE)
    img.putpixel((249, 0), BLACK)
    black, red, size = to_planes_vn290(img)
    assert size == (250, 128) and len(black) == len(red) == 250 * 16 and black[0] == 0b01111111
    res = send(black, red, 250)
    assert res.transferred and '2.13"' in res.detail
    w = FakeClient.last.writes
    assert w[0][0] == 0x20 and w[0][6] == 0 and w[1] == bytes([0x01])
    assert w[-1] == bytes([0x05]) and w[-2][0] == 0x30  # 2.13": không có SET_TIME mode 3
    assert b"".join(p[2:] for p in w if p[0] == 0x30 and p[1] & 0x0F) == black


def test_battery_reported_only_when_device_sends_it(fake):
    black, red, _ = to_planes_vn290(sample())
    r = send(black, red, 296)
    assert r.transferred and r.battery_mv is None  # thẻ không báo: không có số, không đoán
    fake.update(battery=b"v=2875")
    r = send(black, red, 296)
    assert r.battery_mv == 2875 and "2875 mV" in r.detail
    fake.update(battery=b"v=99")  # ngoài khoảng hợp lệ của web shop: bỏ qua
    assert send(black, red, 296).battery_mv is None


def test_full_sequence(fake):
    black, red, _ = to_planes_vn290(sample())
    res = ble_epd.send_image(black, red, address="", prefix="NRF_EPD", scan_timeout=1, retries=1,
                             use_rle=False, protocol="vn290", width=296, tz_hours=7, refresh_wait=0)
    assert res.transferred and '2.9"' in res.detail and "0x29" in res.detail
    w = FakeClient.last.writes
    assert w[0][0] == 0x20 and w[0][5] == 7 and w[0][6] == 0      # SET_TIME mode 0
    assert w[1] == bytes([0x01])                                    # INIT
    imgs = [p for p in w if p[0] == 0x30]
    assert b"".join(p[2:] for p in imgs if p[1] & 0x0F) == black
    assert b"".join(p[2:] for p in imgs if not p[1] & 0x0F) == red
    assert imgs[0][1] == 0x0F and all(len(p) <= 244 for p in imgs)  # mtu=244 -> 242 byte dữ liệu
    assert w[-2][0] == 0x20 and w[-2][6] == 3                       # SET_TIME mode 3
    assert w[-1] == bytes([0x05])                                   # REFRESH cuối cùng


def test_wrong_panel_and_no_init_answer(fake):
    black, red, _ = to_planes_vn290(sample())
    fake.update(panel=0x21)
    r = send(black, red, 296)  # ảnh 296 nhưng thẻ là 2.13"
    assert not r.transferred and "2.13" in r.detail and "width = 250" in r.detail
    assert FakeClient.last.writes == []  # không ghi bất cứ lệnh nào; lỗi này không thử lại
    fake.update(panel=0x55)
    r = send(black, red, 296)
    assert not r.transferred and "không nhận diện được panel" in r.detail


def test_no_init_answer_fails_without_image(fake, monkeypatch):
    black, red, _ = to_planes_vn290(sample())
    fake.update(answer_init=False)
    monkeypatch.setattr(ble_epd, "VN_INIT_TIMEOUT", 0.2)  # rút ngắn 45 s chờ 't='
    r = ble_epd.send_image(black, red, address="", prefix="NRF_EPD", scan_timeout=1, retries=1,
                           use_rle=False, protocol="vn", width=296, tz_hours=7, refresh_wait=0)
    assert not r.transferred and "INIT" in r.detail
    assert not any(p[0] == 0x30 for p in FakeClient.last.writes)
