"""Dựng ảnh 3 màu (trắng/đen/đỏ) cho màn e-ink và tách thành các mặt phẳng bit để gửi."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

from .calendar_src import Agenda, DayCalendar, build_agenda
from .market import Market, direction, fmt_amount, fmt_change
from .quota import Quota

WHITE, BLACK, RED = (255, 255, 255), (0, 0, 0), (220, 0, 0)
WEEKDAY = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]
WD_SHORT = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
EMPTY_MSG = "Hôm nay rất là rảnh rỗi, kiếm gì nghiên cứu/vọc vạch gì đi!"
OWNER_LABEL = "Claude Pro"  # mặc định; đổi bằng render.owner_label trong config.toml
BOTTOM_MARGIN = 14  # dải dưới cùng bị viền vỏ thẻ che: để trống


@dataclass
class Status:
    created_at: datetime
    next_update: datetime | None
    demo: bool = False
    battery_mv: int | None = None  # điện áp pin thẻ báo lần gần nhất (tin "v=<mV>"), nếu có
    owner_label: str = OWNER_LABEL  # chữ đỏ cạnh biểu tượng Claude


def battery_fraction(mv: int) -> float:
    """Ước lượng mức pin CR2450 theo điện áp: 3.0 V ≈ đầy, 2.4 V ≈ cạn (tuyến tính, gần đúng)."""
    return max(0.0, min(1.0, (mv - 2400) / 600))


def draw_battery(d, x_right: int, y: int, mv: int, font) -> None:
    """Biểu tượng pin + số volt, canh phải tại x_right."""
    label = f"{mv / 1000:.2f}V"
    tw = text_w(d, label, font)
    bx1 = x_right - tw - 4
    bx0 = bx1 - 20
    frac = battery_fraction(mv)
    color = RED if frac < 0.2 else BLACK
    d.rectangle((bx0, y + 3, bx1, y + 11), outline=color)
    d.rectangle((bx1 + 1, y + 5, bx1 + 2, y + 9), fill=color)
    fill_w = int((bx1 - bx0 - 3) * frac)
    if fill_w > 0:
        d.rectangle((bx0 + 2, y + 5, bx0 + 2 + fill_w, y + 9), fill=color)
    d.text((x_right - tw, y + 1), label, font=font, fill=color)


class Fonts:
    def __init__(self, regular: str, bold: str):
        self._r, self._b, self._cache = regular, bold, {}

    def get(self, size: int, bold: bool = False):
        k = (size, bold)
        if k not in self._cache:
            try:
                self._cache[k] = ImageFont.truetype(self._b if bold else self._r, size)
            except OSError:
                self._cache[k] = ImageFont.load_default(size)
        return self._cache[k]


def text_w(draw, s: str, font) -> int:
    return int(draw.textlength(s, font=font))


def fit(draw, s: str, font, max_w: int) -> str:
    """Cắt chuỗi theo bề rộng pixel, thêm '…' (không bao giờ tràn ra ngoài)."""
    if text_w(draw, s, font) <= max_w:
        return s
    while s and text_w(draw, s + "…", font) > max_w:
        s = s[:-1]
    return s.rstrip() + "…"


def wrap(draw, s: str, font, max_w: int, max_lines: int) -> list[str]:
    words, lines, cur = s.split(), [], ""
    for w in words:
        t = f"{cur} {w}".strip()
        if text_w(draw, t, font) <= max_w:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = fit(draw, lines[-1] + " …", font, max_w)
    return [fit(draw, ln, font, max_w) for ln in lines]


def fmt_reset(dt: datetime | None, now: datetime, tz) -> str:
    if dt is None:
        return ""
    d = dt.astimezone(tz)
    if d.date() == now.date():
        return d.strftime("%H:%M")
    return f"{WD_SHORT[d.weekday()]} {d.strftime('%H:%M')}"


def render(quota: Quota, cal: DayCalendar, status: Status, now: datetime, tz,
           fonts: Fonts, width: int = 296, height: int = 128, market: Market | None = None) -> Image.Image:
    """market khác None: khối trái hiện giá BTC/USD/vàng thay cho quota Claude."""
    img = Image.new("RGB", (width, height), WHITE)
    d = ImageDraw.Draw(img)
    d.fontmode = "1"  # không khử răng cưa: nét chữ sắc trên e-ink
    f9, f10, f11 = fonts.get(10), fonts.get(11), fonts.get(12)
    b11, b12, b15 = fonts.get(12, True), fonts.get(13, True), fonts.get(16, True)

    # ---- Đầu trang: ngày | giờ lấy quota | lần cập nhật tới (+ pin nếu thẻ báo)
    # Dải dưới cùng (BOTTOM_MARGIN) bị viền vỏ thẻ che nên không vẽ gì ở đó.
    date_s = f"{WD_SHORT[now.weekday()]} {now.strftime('%d/%m')}"
    d.text((3, 0), date_s, font=b12, fill=BLACK)
    x_left = 3 + text_w(d, date_s, b12) + 6
    if status.demo or quota.demo or cal.demo or (market is not None and market.demo):
        d.rectangle((x_left, 1, x_left + text_w(d, "DEMO", b11) + 6, 15), fill=RED)
        d.text((x_left + 3, 0), "DEMO", font=b11, fill=WHITE)
        x_left += text_w(d, "DEMO", b11) + 10
    xr = width - 3
    if status.battery_mv:
        draw_battery(d, xr, 1, status.battery_mv, f9)
        xr -= text_w(d, f"{status.battery_mv / 1000:.2f}V", f9) + 30
    nu = status.next_update.astimezone(tz) if status.next_update else None
    parts = [(f"Tới {nu.strftime('%H:%M')}" if nu and nu.date() == now.date() else "Tới: mai", BLACK)]
    if market is not None:
        if market.ok and market.fetched_at:
            parts.append((f"Giá {_hm(market.fetched_at, now, tz)}" + (" cũ" if market.stale else ""),
                          RED if market.stale else BLACK))
        else:
            parts.append(("Giá lỗi", RED))
    elif quota.ok and quota.fetched_at:
        parts.append((f"Quota {_hm(quota.fetched_at, now, tz)}" + (" cũ" if quota.stale else ""),
                      RED if quota.stale else BLACK))
    else:
        parts.append(("Quota lỗi", RED))
    if not cal.ok:
        parts.append(("Lịch lỗi", RED))
    elif cal.stale:
        parts.append(("Lịch cũ", RED))
    for i, (s, c) in enumerate(parts):  # vẽ từ phải sang trái, hết chỗ thì dừng
        sep = " · " if i else ""
        need = text_w(d, s + sep, f9)
        if xr - need < x_left:
            break
        if sep:
            xr -= text_w(d, sep, f9)
            d.text((xr, 2), sep, font=f9, fill=BLACK)
        xr -= text_w(d, s, f9)
        d.text((xr, 2), s, font=f9, fill=c)
    d.line((0, 16, width, 16), fill=BLACK)

    col = 132 if market is not None else 108  # bảng giá có 2 cột số nên cần rộng hơn
    bottom = height - BOTTOM_MARGIN
    if market is not None:
        _market_block(d, market, fonts, 0, 18, col - 4, bottom)
    else:
        _quota_block(d, quota, now, tz, fonts, 0, 18, col - 4, status.owner_label)
    d.line((col - 2, 18, col - 2, bottom), fill=BLACK)
    _calendar_block(d, cal, now, fonts, col + 2, 18, width - col - 4, bottom - 18)
    return img


def _quota_block(d, q: Quota, now, tz, fonts: Fonts, x, y, w, label: str = OWNER_LABEL):
    f10, b11, b15 = fonts.get(11), fonts.get(12, True), fonts.get(16, True)
    y += 1
    claude_icon(d._image, x + 3, y, 16)
    d.text((x + 23, y), fit(d, label, b11, w - 23), font=b11, fill=RED)
    y += 16
    if not q.ok:
        for ln in wrap(d, "Chưa lấy được quota", b11, w - 6, 2):
            d.text((x + 3, y), ln, font=b11, fill=RED)
            y += 14
        return
    wins = q.windows[:3]
    compact = len(wins) > 2
    for win in wins:
        pct = "—" if win.used_percentage is None else f"{win.used_percentage:.0f}%"
        d.text((x + 3, y + 3), fit(d, win.short, f10, w - 50), font=f10, fill=BLACK)
        d.text((x + w - 2 - text_w(d, pct, b15), y), pct, font=b15, fill=BLACK)
        y += 18
        bx0, bx1 = x + 3, x + w - 2
        d.rectangle((bx0, y, bx1, y + 5), outline=BLACK)
        if win.used_percentage is not None:
            fill_w = int((bx1 - bx0 - 2) * min(100, max(0, win.used_percentage)) / 100)
            if fill_w > 0:
                d.rectangle((bx0 + 1, y + 1, bx0 + 1 + fill_w, y + 4),
                            fill=RED if win.used_percentage >= 80 else BLACK)
        y += 7
        if not compact:
            rs = fmt_reset(win.resets_at, now, tz)
            left = "đã reset" if win.used_percentage is None else f"còn {win.remaining:.0f}%"
            d.text((x + 3, y), left, font=f10, fill=BLACK)
            if rs:  # biểu tượng đồng hồ = giờ reset
                rx = x + w - 2 - text_w(d, rs, f10)
                _clock(d, rx - 10, y + 3)
                d.text((rx, y), rs, font=f10, fill=BLACK)
            y += 15


def _arrow(d, x, y, dirn, color):
    """Tam giác 6px: lên = tăng, xuống = giảm; 0 thì không vẽ."""
    if dirn > 0:
        d.polygon([(x, y + 6), (x + 6, y + 6), (x + 3, y)], fill=color)
    elif dirn < 0:
        d.polygon([(x, y), (x + 6, y), (x + 3, y + 6)], fill=color)


def _market_block(d, m: Market, fonts: Fonts, x, y, w, bottom):
    """Bảng giá: Tên ▲/▼ | Mua | Bán. ▲ đen = tăng, ▼ đỏ = giảm, tên đỏ = giá cũ.
    BTC và xăng chỉ có một giá (ô Bán); ô Mua của BTC hiện % 24 giờ."""
    f9, f10, b11 = fonts.get(10), fonts.get(12), fonts.get(12, True)
    if not m.ok:
        for ln in wrap(d, "Chưa lấy được giá", b11, w - 6, 2):
            d.text((x + 3, y + 2), ln, font=b11, fill=RED)
            y += 14
        return
    x_sell = x + w - 2           # mép phải cột Bán
    x_buy = x_sell - 44          # mép phải cột Mua
    hb = fonts.get(11, True)  # tiêu đề cột: chữ đỏ đậm
    for xr, h in ((x_buy, "Mua vô"), (x_sell, "Bán ra")):
        d.text((xr - text_w(d, h, hb), y - 1), h, font=hb, fill=RED)
    y0 = y + 13
    row_h = max(15, min(18, (bottom - y0) // max(1, len(m.prices))))
    for i, p in enumerate(m.prices):
        if i:
            for dx in range(x + 3, x + w - 1, 3):  # chấm ngăn dòng
                d.point((dx, y0 + i * row_h - 1), fill=BLACK)
        yy = y0 + i * row_h - (2 if row_h < 16 else 0)  # dòng hẹp: đẩy chữ lên, chừa chân chữ
        d.text((x + 3, yy), p.label, font=b11, fill=RED if p.stale else BLACK)
        dirn = direction(p)
        _arrow(d, x + 5 + text_w(d, p.label, b11), yy + 5, dirn, RED if dirn < 0 else BLACK)
        if p.value is None:
            s = "chưa lấy được"
            d.text((x_sell - text_w(d, s, f9), yy + 2), s, font=f9, fill=RED)
            continue
        sell = fmt_amount(p.key, p.value)
        d.text((x_sell - text_w(d, sell, f10), yy), sell, font=f10, fill=BLACK)
        if p.key == "btc":
            chg = fmt_change(p, signed=True)
            if chg:
                d.text((x_buy - text_w(d, chg, f10), yy), chg, font=f10, fill=RED if dirn < 0 else BLACK)
        elif p.buy is not None:
            buy = fmt_amount(p.key, p.buy)
            d.text((x_buy - text_w(d, buy, f10), yy), buy, font=f10, fill=BLACK)


_RAY_LEN = [1.0, 0.80, 0.94, 0.76, 0.98, 0.84, 0.92, 0.78, 1.0, 0.82, 0.90]


def spark_mask(size: int, style: str = "spark") -> Image.Image:
    """Mặt nạ 1-bit (255 = tô màu) của biểu tượng Claude, vẽ ở 8x rồi thu nhỏ cho mịn.

    style: "spark"  - ngôi sao tia bo tròn, độ dài so le
           "thin"   - tia mảnh hơn, nhiều tia hơn
           "badge"  - ô vuông bo góc tô kín, ngôi sao khoét trắng bên trong (kiểu ảnh đại diện app)
           "circle" - hình tròn tô kín, ngôi sao khoét trắng bên trong
    """
    import math
    S = 8
    big = size * S
    m = Image.new("L", (big, big), 0)
    d = ImageDraw.Draw(m)
    c = big / 2

    def star(draw, cx, cy, R, fill, rays=8, base=0.11, tip=0.075, lens=(1.0, 0.8), core=0.16):
        for i in range(rays):
            a = 2 * math.pi * i / rays - math.pi / 2 + 0.12
            L = R * lens[i % len(lens)]
            ca, sa = math.cos(a), math.sin(a)
            px, py = -sa, ca
            wb, wt = R * base, R * tip
            r0 = R * 0.08
            pts = [(cx + r0 * ca + wb * px, cy + r0 * sa + wb * py),
                   (cx + (L - wt) * ca + wt * px, cy + (L - wt) * sa + wt * py),
                   (cx + (L - wt) * ca - wt * px, cy + (L - wt) * sa - wt * py),
                   (cx + r0 * ca - wb * px, cy + r0 * sa - wb * py)]
            draw.polygon(pts, fill=fill)
            tx, ty = cx + (L - wt) * ca, cy + (L - wt) * sa
            draw.ellipse((tx - wt, ty - wt, tx + wt, ty + wt), fill=fill)
        draw.ellipse((cx - R * core, cy - R * core, cx + R * core, cy + R * core), fill=fill)

    if style == "spark":
        star(d, c, c, big * 0.5, 255)
    elif style == "thin":
        star(d, c, c, big * 0.5, 255, rays=12, base=0.09, tip=0.06, lens=_RAY_LEN)
    elif style == "badge":
        d.rounded_rectangle((0, 0, big - 1, big - 1), radius=big * 0.22, fill=255)
        star(d, c, c, big * 0.42, 0, base=0.13, tip=0.09)
    elif style == "circle":
        d.ellipse((0, 0, big - 1, big - 1), fill=255)
        star(d, c, c, big * 0.40, 0, base=0.13, tip=0.09)
    small = m.resize((size, size), Image.LANCZOS)
    return small.point(lambda v: 255 if v >= 110 else 0).convert("1")


ICON_STYLE = "circle"


def claude_icon(img: Image.Image, x: int, y: int, size: int, style: str | None = None, color=RED):
    img.paste(color, (x, y), spark_mask(size, style or ICON_STYLE))


def _clock(d, x, y):
    d.ellipse((x, y, x + 8, y + 8), outline=BLACK)
    d.line((x + 4, y + 2, x + 4, y + 4), fill=BLACK)
    d.line((x + 4, y + 4, x + 6, y + 4), fill=BLACK)


def _hm(t: datetime, now: datetime, tz) -> str:
    t = t.astimezone(tz)
    return t.strftime("%H:%M") if t.date() == now.date() else t.strftime("%d/%m %H:%M")


def _calendar_block(d, cal: DayCalendar, now, fonts: Fonts, x, y, w, h):
    f11, b11 = fonts.get(12), fonts.get(12, True)
    line_h = 13  # chữ 12px; dòng sát hơn để hiện đủ nội dung nhiều việc hơn
    if not cal.ok:
        d.text((x, y), "HÔM NAY", font=b11, fill=RED)
        d.text((x, y + 16), fit(d, "Chưa lấy được lịch", f11, w), font=f11, fill=RED)
        return
    # Khoảng ngày tới đã được giới hạn lúc tải lịch (calendar.lookahead_days).
    agenda_all: Agenda = build_agenda(cal.events, now, 10_000, lookahead_days=366)
    later = not agenda_all.shown and bool(agenda_all.upcoming)
    if later:
        # Hôm nay hết việc: hiện việc tiếp theo của các ngày tới, kèm thứ.
        agenda_all.shown = [("later", e) for e in agenda_all.upcoming]
    d.text((x, y), "SẮP TỚI" if later else "HÔM NAY", font=b11, fill=RED)
    if agenda_all.done_count:
        s = f"đã xong {agenda_all.done_count}"
        d.text((x + w - text_w(d, s, fonts.get(11)), y + 1), s, font=fonts.get(11), fill=BLACK)
    y0 = y + 15
    rows = (h - 15) // line_h
    if not agenda_all.shown:
        for i, ln in enumerate(wrap(d, EMPTY_MSG, b11, w, rows)):
            d.text((x, y0 + i * line_h), ln, font=b11, fill=BLACK)
        return
    # Mỗi mục hiện ĐẦY ĐỦ tiêu đề (dòng sau tràn hết bề ngang) và ghi chú (chữ nhỏ, thụt vào).
    # Hết chỗ thì các mục còn lại gộp vào "+N mục nữa"; chỉ cắt chữ khi mục đầu tiên
    # một mình đã dài hơn cả khối.
    n7, note_h, indent = fonts.get(11), 12, 6
    shown = agenda_all.shown
    bottom = y + h
    yy, drawn = y0, 0
    for i, (kind, ev) in enumerate(shown):
        cx = x
        if kind == "now":
            cx += 8
            lead = f"→{ev.end.astimezone(now.tzinfo).strftime('%H:%M')}"
        elif kind == "allday":
            lead = "Cả ngày"
        elif kind == "later":
            st = ev.start.astimezone(now.tzinfo)
            wd = WD_SHORT[st.weekday()]
            lead = f"{wd} cả ngày" if ev.all_day else f"{wd} {st.strftime('%H:%M')}"
        else:
            lead = ev.start.astimezone(now.tzinfo).strftime("%H:%M")
        cx += text_w(d, lead, b11) + 4 + (9 if ev.is_event else 0)
        first_w, rest_w = x + w - cx, w
        reserve = line_h if i < len(shown) - 1 else 0  # chỗ cho dòng "+N mục nữa"
        room = bottom - yy - reserve
        notes = [ln2 for ln in ev.note.split("\n") if ln
                 for ln2 in wrap_all(d, ln, n7, w - indent, w - indent)]
        title_ll = wrap_title(d, f"{ev.title} · {ev.location}" if ev.location else ev.title,
                              f11, first_w, rest_w)
        if ev.location and len(title_ll) * line_h + len(notes) * note_h > room:
            title_ll = wrap_title(d, ev.title, f11, first_w, rest_w)  # thiếu chỗ: bỏ địa điểm
        need_title = len(title_ll) * line_h
        if need_title > room:
            if drawn:
                break  # không cắt dở: dồn vào "+N mục nữa"
            keep = max(1, (bottom - yy) // line_h)  # mục đầu dài hơn cả khối: cắt có "…"
            title_ll = title_ll[:keep - 1] + [fit(d, " ".join(title_ll[keep - 1:]), f11,
                                                  first_w if keep == 1 else rest_w)]
            notes, reserve = [], 0
        n_notes = min(len(notes), max(0, (room - len(title_ll) * line_h) // note_h))
        if n_notes < len(notes) and n_notes:
            notes = notes[:n_notes - 1] + [fit(d, " ".join(notes[n_notes - 1:]), n7, w - indent)]
        else:
            notes = notes[:n_notes]
        # vẽ
        if kind == "now":
            d.polygon([(x, yy + 3), (x, yy + 11), (x + 5, yy + 7)], fill=RED)
        lx = x + (8 if kind == "now" else 0)
        d.text((lx, yy), lead, font=b11, fill=RED if kind == "now" else BLACK)
        if ev.is_event:
            ex = lx + text_w(d, lead, b11) + 4
            d.polygon([(ex + 3, yy + 3), (ex + 6, yy + 7), (ex + 3, yy + 11), (ex, yy + 7)], fill=RED)
        for j, ln in enumerate(title_ll):
            d.text((cx if j == 0 else x, yy + j * line_h), ln, font=f11, fill=BLACK)
        yy += len(title_ll) * line_h
        for ln in notes:
            d.text((x + indent, yy), ln, font=n7, fill=BLACK)
            yy += note_h
        drawn += 1
        if yy >= bottom:
            break
    n, cap = len(shown), drawn
    if n > cap:
        more = f"+{n - cap} mục nữa" + (" chưa hiển thị" if w >= 170 else "")
        d.text((x, min(yy, bottom - line_h)), fit(d, more, f11, w), font=f11, fill=RED)


_NUMBERED = re.compile(r"(?:(?<=\s)|^)(?=\d{1,2}[.)]\s)")


def split_numbered(s: str) -> list[str]:
    """"1. A 2. B" -> ["1. A", "2. B"]; chỉ tách khi có từ 2 mục đánh số trở lên."""
    parts = [p.strip() for p in _NUMBERED.split(s) if p.strip()]
    return parts if sum(1 for p in parts if re.match(r"\d{1,2}[.)]\s", p)) >= 2 else [s]


def wrap_title(draw, s: str, font, first_w: int, rest_w: int) -> list[str]:
    """Như wrap_all, nhưng mỗi việc đánh số (1. … 2. …) nằm trên dòng riêng, bắt đầu
    từ dòng dưới giờ (dòng đầu để trống) cho thẳng hàng."""
    parts = split_numbered(s)
    if len(parts) == 1:
        return wrap_all(draw, s, font, first_w, rest_w)
    out = [""]
    for part in parts:
        out += wrap_all(draw, part, font, rest_w, rest_w)
    return out


def wrap_all(draw, s: str, font, first_w: int, rest_w: int) -> list[str]:
    """Xuống dòng không giới hạn số dòng: dòng đầu rộng first_w, các dòng sau rest_w.
    Từ dài hơn cả dòng thì bẻ theo ký tự, không bỏ chữ nào."""
    lines, cur = [], ""

    def width():
        return first_w if not lines else rest_w

    for word in s.split():
        t = f"{cur} {word}".strip()
        if text_w(draw, t, font) <= width():
            cur = t
            continue
        if cur:
            lines.append(cur)
            cur = ""
        while text_w(draw, word, font) > width():  # bẻ từ quá dài
            k = len(word)
            while k > 1 and text_w(draw, word[:k], font) > width():
                k -= 1
            lines.append(word[:k])
            word = word[k:]
        cur = word
    if cur:
        lines.append(cur)
    return lines or [""]

# ---------------------------------------------------------------- planes

def is_red(r: int, g: int, b: int) -> bool:
    # cùng ngưỡng với web EPD-nRF5 (dithering.js)
    return r > 160 and r > g and r > b


def to_planes(img: Image.Image, rotate: int, color_mode: str) -> tuple[bytes, bytes | None, tuple[int, int]]:
    """Trả (mặt phẳng đen/trắng, mặt phẳng đỏ hoặc None, (rộng, cao) sau xoay).

    1 bit/điểm ảnh, MSB trước, mỗi hàng đệm đủ byte. Đen/trắng: 1 = trắng, 0 = đen.
    Đỏ: 0 = đỏ, 1 = không đỏ (giống web EPD-nRF5).
    """
    rot = {0: None, 90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180,
           270: Image.Transpose.ROTATE_270}[rotate]
    im = img.convert("RGB")
    if rot is not None:
        im = im.transpose(rot)
    w, h = im.size
    bw = Image.new("1", (w, h), 1)
    red = Image.new("1", (w, h), 1)
    px, pb, pr = im.load(), bw.load(), red.load()
    for yy in range(h):
        for xx in range(w):
            r, g, b = px[xx, yy]
            gray = round(0.299 * r + 0.587 * g + 0.114 * b)
            pb[xx, yy] = 255 if gray >= 140 else 0
            if is_red(r, g, b):
                pr[xx, yy] = 0
    return bw.tobytes(), (red.tobytes() if color_mode == "bwr" else None), (w, h)


def to_planes_vn290(img: Image.Image) -> tuple[bytes, bytes, tuple[int, int]]:
    """Đóng gói theo web của shop (canvas2bytes_bw) cho màn 2.9" 296x128:
    duyệt cột từ x = rộng-1 về 0, mỗi cột y = 0..127 (16 byte), MSB trước.
    Lớp đen: 1 = trắng hoặc đỏ, 0 = đen. Lớp đỏ: 0 = đỏ, 1 = không đỏ."""
    im = img.convert("RGB")
    w, h = im.size
    px = im.load()
    black, red = bytearray(), bytearray()
    for x in range(w - 1, -1, -1):
        bb = rb = 0
        for y in range(h):
            r, g, b = px[x, y]
            red_px = r > 0 and g == 0 and b == 0
            white_or_red = is_red(r, g, b) or (r > 0 and g > 0 and b > 0)
            bb = (bb << 1) | (1 if white_or_red else 0)
            rb = (rb << 1) | (0 if red_px else 1)
            if y % 8 == 7:
                black.append(bb)
                red.append(rb)
                bb = rb = 0
    return bytes(black), bytes(red), (w, h)


def preview_from_planes_vn290(black: bytes, red: bytes, size: tuple[int, int]) -> Image.Image:
    w, h = size
    out = Image.new("RGB", (w, h), WHITE)
    px = out.load()
    per_col = h // 8
    for ci, x in enumerate(range(w - 1, -1, -1)):
        for y in range(h):
            i, bit = ci * per_col + y // 8, 7 - (y % 8)
            if not (red[i] >> bit) & 1:
                px[x, y] = RED
            elif not (black[i] >> bit) & 1:
                px[x, y] = BLACK
    return out


def preview_from_planes(bw: bytes, red: bytes | None, size: tuple[int, int], rotate: int) -> Image.Image:
    """Dựng lại ảnh từ đúng dữ liệu sẽ gửi để kiểm tra (xoay ngược về hướng nhìn)."""
    w, h = size
    out = Image.new("RGB", (w, h), WHITE)
    b = Image.frombytes("1", (w, h), bw)
    out.paste(BLACK, mask=b.point(lambda v: 255 - v).convert("1"))
    if red is not None:
        r = Image.frombytes("1", (w, h), red)
        out.paste(RED, mask=r.point(lambda v: 255 - v).convert("1"))
    back = {0: None, 90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
            270: Image.Transpose.ROTATE_90}[rotate]
    return out.transpose(back) if back else out
