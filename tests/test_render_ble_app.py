import json
import subprocess
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from einkboard import app, ble_epd
from einkboard.calendar_src import DayCalendar, Event
from einkboard.config import ROOT, Config
from einkboard.quota import Quota, Window
from einkboard.render import EMPTY_MSG, Fonts, Status, render, to_planes, preview_from_planes

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
NOW = datetime(2026, 11, 23, 10, 0, tzinfo=TZ)
FONTS = Fonts("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf")


def q_ok():
    return Quota(True, [Window("five_hour", 27, NOW + timedelta(hours=2)), Window("seven_day", 61)], NOW, "x")


def draw(quota, cal):
    return render(quota, cal, Status(NOW, NOW + timedelta(hours=2, minutes=30)), NOW, TZ, FONTS)


def test_render_size_and_only_three_colors():
    evs = [Event(str(i), "Tiêu đề rất dài tiếng Việt có dấu: Hội nghị tổng kết công tác pháp chế năm 2026 " * 2,
                 NOW + timedelta(hours=i), NOW + timedelta(hours=i, minutes=30), False, "Tầng 12, toà nhà ABC") for i in range(1, 12)]
    img = draw(q_ok(), DayCalendar(evs, NOW, ["a"]))
    assert img.size == (296, 128)
    assert set(c for _, c in img.getcolors(1 << 16)) <= {(255, 255, 255), (0, 0, 0), (220, 0, 0)}


def test_overflow_count_and_empty_message(monkeypatch):
    import einkboard.render as r
    texts = []
    orig = r.ImageDraw.ImageDraw.text

    def spy(self, xy, text, *a, **k):
        texts.append(text)
        return orig(self, xy, text, *a, **k)
    monkeypatch.setattr(r.ImageDraw.ImageDraw, "text", spy)
    evs = [Event(str(i), f"Việc {i}", NOW + timedelta(hours=i), NOW + timedelta(hours=i, minutes=30), False) for i in range(1, 10)]
    draw(q_ok(), DayCalendar(evs, NOW, ["a"]))
    assert any(t.startswith("+5 mục nữa") for t in texts)
    texts.clear()
    draw(q_ok(), DayCalendar([], NOW, ["a"]))
    assert " ".join(texts).count("rảnh rỗi") == 1 and "vọc vạch gì đi!" in " ".join(texts)
    texts.clear()
    # hôm nay hết việc nhưng 2 ngày tới có việc: hiện "SẮP TỚI" kèm thứ, không hiện câu rảnh rỗi
    tmr = (NOW + timedelta(days=1)).replace(hour=9)
    draw(q_ok(), DayCalendar([Event("t", "Họp đối tác", tmr, tmr + timedelta(hours=1), False),
                              Event("q", "Đã qua", NOW - timedelta(hours=2), NOW - timedelta(hours=1), False)],
                             NOW, ["a"]))
    joined = " ".join(texts)
    assert "SẮP TỚI" in texts and "T3 09:00" in texts and "rảnh rỗi" not in joined
    texts.clear()
    draw(Quota(False, error="x"), DayCalendar(error="y"))
    joined = " ".join(texts)
    assert "Chưa lấy được quota" in joined and "Chưa lấy được lịch" in joined
    assert not any(t.endswith(" 0%") or t == "0%" for t in texts)


def test_icon_styles_are_one_bit_and_not_blank():
    from einkboard.render import spark_mask
    for style in ("spark", "thin", "badge", "circle"):
        m = spark_mask(16, style)
        assert m.mode == "1" and m.size == (16, 16)
        on = m.convert("L").histogram()[255]
        assert 20 < on < 256, style
    # mẫu ô vuông: góc tô kín, tâm khoét trắng (ngôi sao), viền đỏ
    b = spark_mask(16, "badge")
    assert b.getpixel((8, 1)) and not b.getpixel((8, 8))


def test_text_never_overflows_right_edge():
    from PIL import ImageDraw
    from einkboard.render import fit
    d = ImageDraw.Draw(draw(q_ok(), DayCalendar([], NOW, ["a"])))
    s = fit(d, "Gọi lại chị Ngọc về hợp đồng thuê văn phòng quận 1 " * 3, FONTS.get(12), 150)
    assert d.textlength(s, font=FONTS.get(12)) <= 150 and s.endswith("…")


def test_planes_size_rotation_roundtrip():
    img = draw(q_ok(), DayCalendar([], NOW, ["a"]))
    for rot in (0, 90, 270):
        bw, red, size = to_planes(img, rot, "bwr")
        assert len(bw) == len(red) == 4736
        back = preview_from_planes(bw, red, size, rot)
        assert back.size == (296, 128)
        assert back.tobytes() == img.tobytes()


def test_rle_roundtrip_and_packets():
    data = bytes([0xFF] * 500 + [1, 2, 3, 3, 3, 3, 4] + [0x00] * 200 + list(range(256)) * 2)
    codes = ble_epd.rle_encode(data)
    assert ble_epd.rle_decode(b"".join(codes)) == data
    pk = ble_epd.build_packets(data, red=True, payload_max=18, allow_rle=True)
    assert all(len(p) <= 20 for p in pk)
    assert pk[0][1] == 0x01 | 0x02 | 0x04 and pk[1][1] == 0x01 | 0x04
    # mỗi gói là một luồng RLE hoàn chỉnh
    assert b"".join(ble_epd.rle_decode(p[2:]) for p in pk) == data
    raw = ble_epd.build_packets(data, red=False, payload_max=18, allow_rle=False)
    assert raw[0][:2] == bytes([0x30, 0x02]) and raw[1][:2] == bytes([0x30, 0x00])
    assert b"".join(p[2:] for p in raw) == data


@pytest.fixture
def cfg(tmp_path):
    c = Config(tz=TZ)
    c.data_dir = tmp_path
    c.statusline_cache = tmp_path / "none.json"
    c.desktop_history = None
    c.use_usage_api = False  # test không gọi mạng, không đọc token thật
    c.calendar_sources = []
    return c


def at(h, m=0):
    return NOW.replace(hour=h, minute=m)


def ok(t):
    return {"last_success": t.isoformat()}


def test_slots_8_to_18_every_2h(cfg):
    assert [s.strftime("%H:%M") for s in app.slots(cfg, NOW.date())] == [
        "08:00", "10:00", "12:00", "14:00", "16:00", "18:00"]


def test_due_logic(cfg):
    assert not app.is_due(cfg, at(7, 30), {})          # trước 8:00: không gửi
    assert app.is_due(cfg, at(8), {})                  # đúng mốc đầu
    assert not app.is_due(cfg, at(8, 30), ok(at(8)))   # đã gửi mốc 8:00
    assert not app.is_due(cfg, at(9, 30), ok(at(8)))
    assert app.is_due(cfg, at(10), ok(at(8)))          # mốc 10:00
    # máy ngủ 9:00 -> 13:20: chỉ gửi bù 1 lần cho mốc 12:00, không dồn 10:00 + 12:00
    assert app.is_due(cfg, at(13, 20), ok(at(8)))
    assert not app.is_due(cfg, at(13, 50), ok(at(13, 20)))
    assert app.is_due(cfg, at(14), ok(at(13, 20)))     # mốc kế tiếp vẫn đúng giờ, không trôi
    # mốc cuối 18:00: gửi bù tối đa 30 phút, sau đó dừng hẳn
    assert app.is_due(cfg, at(18), ok(at(16)))
    assert app.is_due(cfg, at(18, 20), ok(at(16)))
    assert not app.is_due(cfg, at(18, 30), ok(at(16)))
    assert not app.is_due(cfg, at(22), {})
    # giờ cập nhật kế tiếp in trên màn
    assert app.next_update(cfg, at(13, 20)) == at(14)
    assert app.next_update(cfg, at(8)) == at(10)
    assert app.next_update(cfg, at(18)) is None        # -> "Lần tới: ngày mai"


def test_ble_failure_keeps_state_and_no_success(cfg):
    def bad_sender(*a, **k):
        return ble_epd.SendResult(False, False, "TimeoutError: không tìm thấy thiết bị")
    res = app.run(cfg, force=True, now=NOW, sender=bad_sender)
    st = app.load_state(cfg)
    assert res["sent"].transferred is False and "last_success" not in st
    assert st["last_send"]["transferred"] is False
    assert (cfg.out_dir / "latest.png").exists() and not (cfg.out_dir / "last_sent.png").exists()

    def ok_sender(bw, red, **k):
        assert k["width"] == 250 and len(bw) == len(red) == 250 * 16  # mặc định: màn 2.13"
        return ble_epd.SendResult(True, True, "ok", "NRF EPD 1234")
    app.run(cfg, force=True, now=NOW, sender=ok_sender)
    assert app.load_state(cfg)["last_success"] == NOW.isoformat()
    assert app.run(cfg, now=NOW + timedelta(minutes=30), sender=ok_sender) == {"skipped": "chưa đến hạn"}
    assert app.run(cfg, now=at(19), sender=ok_sender) == {"skipped": "ngoài khung giờ"}


def test_single_instance_blocks_second_process(cfg):
    lock = cfg.cache_dir / "run.lock"
    with app.single_instance(lock):
        code = (
            "import sys; from pathlib import Path; from einkboard import app\n"
            f"try:\n with app.single_instance(Path(r'{lock}')): sys.exit(0)\n"
            "except app.AlreadyRunning: sys.exit(7)\n")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT)
        assert r.returncode == 7
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT)
    assert r.returncode == 0


def test_statusline_hook_writes_cache(tmp_path, monkeypatch):
    payload = {"model": {"display_name": "Opus"}, "version": "2.1.330",
               "rate_limits": {"five_hour": {"used_percentage": 12, "resets_at": 1795000000}}}
    cfgfile = tmp_path / "config.toml"
    cfgfile.write_text(f'[quota]\nstatusline_cache = "{(tmp_path / "sl.json").as_posix()}"\n', encoding="utf-8")
    code = ("import einkboard.config as c, einkboard.statusline as s, pathlib, sys;"
            f"c.ROOT=pathlib.Path(r'{tmp_path}'); s.load=lambda: c.load(pathlib.Path(r'{cfgfile}')); sys.exit(s.main())")
    r = subprocess.run([sys.executable, "-c", code], input=json.dumps(payload).encode(), cwd=ROOT, capture_output=True)
    assert r.returncode == 0 and "5h 12%" in r.stdout.decode("utf-8")
    saved = json.loads((tmp_path / "sl.json").read_text(encoding="utf-8"))
    assert saved["rate_limits"]["five_hour"]["used_percentage"] == 12 and "model" not in saved
