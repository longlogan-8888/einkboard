"""Điều phối: kiểm tra khung giờ, lấy dữ liệu, dựng ảnh, gửi BLE, lưu trạng thái."""
from __future__ import annotations

import json
import logging
import msvcrt
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import ble_epd
from .calendar_src import DayCalendar, Event, get_today
from .config import Config
from .market import Market, Price, get_market
from .quota import Quota, Window, get_quota
from .render import (Fonts, Status, preview_from_planes, preview_from_planes_vn290, render, to_planes,
                     to_planes_vn290)

log = logging.getLogger("einkboard")


class AlreadyRunning(Exception):
    pass


def setup_logging(cfg: Config, verbose: bool = False) -> None:
    cfg.log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    fh = RotatingFileHandler(cfg.log_dir / "einkboard.log", maxBytes=512_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(fh)
    if verbose:
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
        root.addHandler(sh)


@contextmanager
def single_instance(lock_path: Path):
    """Khóa file độc quyền (tự nhả khi tiến trình chết)."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    f = open(lock_path, "a+")
    try:
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise AlreadyRunning("đang có một tiến trình einkboard khác chạy")
        f.seek(0)
        f.truncate()
        f.write(str(os.getpid()))
        f.flush()
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        f.close()


# ---------------------------------------------------------------- state

def _state_path(cfg: Config) -> Path:
    return cfg.cache_dir / "state.json"


def load_state(cfg: Config) -> dict:
    try:
        return json.loads(_state_path(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(cfg: Config, st: dict) -> None:
    p = _state_path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def slots(cfg: Config, day) -> list[datetime]:
    """Các mốc gửi cố định trong ngày: active_start, +interval, ... cho tới active_end (tính cả mốc cuối)."""
    cur = datetime.combine(day, cfg.active_start, cfg.tz)
    end = datetime.combine(day, cfg.active_end, cfg.tz)
    out = []
    while cur <= end:
        out.append(cur)
        cur += timedelta(minutes=cfg.interval_minutes)
    return out


def current_slot(cfg: Config, now: datetime) -> datetime | None:
    """Mốc gần nhất đã tới mà vẫn còn được gửi. Mốc cuối chỉ được gửi bù trong
    tick_minutes sau đó; ngoài khung giờ thì không có mốc nào."""
    past = [s for s in slots(cfg, now.date()) if s <= now]
    if not past:
        return None
    last_slot = slots(cfg, now.date())[-1]
    if past[-1] == last_slot and now >= last_slot + timedelta(minutes=cfg.tick_minutes):
        return None
    return past[-1]


def in_window(cfg: Config, now: datetime) -> bool:
    return current_slot(cfg, now) is not None


def is_due(cfg: Config, now: datetime, st: dict) -> bool:
    """Đến hạn khi mốc hiện tại chưa có lần gửi thành công nào. Máy ngủ dậy chỉ gửi
    bù cho mốc gần nhất (1 lần), không chạy dồn các mốc bị lỡ."""
    slot = current_slot(cfg, now)
    if slot is None:
        return False
    last = st.get("last_success")
    return not last or datetime.fromisoformat(last).astimezone(cfg.tz) < slot


def next_update(cfg: Config, base: datetime) -> datetime | None:
    """Mốc gửi kế tiếp trong hôm nay; None nếu đã hết mốc."""
    nxt = [s for s in slots(cfg, base.date()) if s > base]
    return nxt[0] if nxt else None


# ---------------------------------------------------------------- demo

def demo_data(cfg: Config, now: datetime) -> tuple[Quota, DayCalendar]:
    tz = cfg.tz
    q = Quota(True, [Window("five_hour", 27, now + timedelta(hours=3, minutes=12)),
                     Window("seven_day", 61, now + timedelta(days=2, hours=5))],
              now - timedelta(minutes=8), "DEMO", official=True, demo=True)
    day = now.date()

    def at(h, m, dd=0):
        return datetime.combine(day + timedelta(days=dd), datetime.min.time(), tz).replace(hour=h, minute=m)

    evs = [
        Event("1", "Họp giao ban phòng pháp chế", now - timedelta(minutes=20), now + timedelta(minutes=40), False, "P.302"),
        Event("2", "Nộp hồ sơ BHXH", at(0, 0), at(0, 0, 1), True),
        Event("3", "Gọi lại chị Ngọc về hợp đồng thuê văn phòng quận 1 và phụ lục điều chỉnh giá", now + timedelta(hours=1, minutes=30), now + timedelta(hours=2), False),
        Event("4", "Hội thảo AI & Luật", now + timedelta(hours=3), now + timedelta(hours=5), False, "GEM Center", is_event=True),
        Event("5", "Rà soát NDA đối tác", now + timedelta(hours=5), now + timedelta(hours=6), False),
        Event("6", "Gửi báo cáo tuần", now - timedelta(hours=3), now - timedelta(hours=2), False, done=True),
        Event("7", "Tập gym", now + timedelta(hours=6), now + timedelta(hours=7), False),
        Event("8", "Đọc sách 30 phút", now + timedelta(hours=7), now + timedelta(hours=8), False),
    ]
    return q, DayCalendar(evs, now - timedelta(minutes=5), ["DEMO"], demo=True)


# ---------------------------------------------------------------- main flow

def last_battery(cfg: Config, st: dict, now: datetime) -> int | None:
    """Số pin thẻ báo ở lần kết nối trước (ảnh được dựng trước khi kết nối); bỏ nếu cũ hơn 2 ngày."""
    b = st.get("battery")
    if not b:
        return None
    try:
        if now - datetime.fromisoformat(b["at"]) > timedelta(days=2):
            return None
        return int(b["mv"])
    except (KeyError, ValueError, TypeError):
        return None


def demo_market(now: datetime) -> Market:
    t = now - timedelta(minutes=8)
    return Market([Price("btc", 60461, 2.35, t),
                   Price("usdt", 26280, 0.12, t, buy=26249),
                   Price("usd", 26100, -0.11, t, buy=25690),
                   Price("sjc", 134_900_000, None, t, buy=130_400_000),
                   Price("ron95_3", 18730, 0.81, t), Price("ron95", 21030, 0.72, t)], demo=True)


def build_image(cfg: Config, now: datetime, demo: bool = False, quota=None, cal=None,
                battery_mv: int | None = None, market=None):
    if demo:
        quota, cal = demo_data(cfg, now)
        if cfg.left_panel == "market":
            market = demo_market(now)
    if cfg.left_panel == "market":
        if market is None:
            try:
                market = get_market(cfg.market_cache, now, cfg.market_stale_hours)
            except Exception:  # noqa: BLE001
                log.exception("giá lỗi")
                market = Market([])
        quota = quota or Quota(False)  # không dùng tới: khối trái hiện giá
    if quota is None:
        if cfg.use_usage_api:
            try:
                from .quota_api import refresh_cache
                refresh_cache(cfg.api_cache)
                log.info("Quota: đã lấy từ API usage")
            except Exception as e:  # noqa: BLE001 - lỗi thì dùng nguồn khác / số cũ
                log.warning("Quota API lỗi: %s", e)
        try:
            quota = get_quota(cfg.statusline_cache, cfg.desktop_history, now, cfg.quota_stale_hours,
                              cfg.api_cache if cfg.use_usage_api else None)
        except Exception as e:  # noqa: BLE001 - một nguồn lỗi không làm hỏng nguồn kia
            log.exception("quota lỗi")
            quota = Quota(False, error=str(e))
    if cal is None:
        try:
            cal = get_today(cfg, now)
        except Exception as e:  # noqa: BLE001
            log.exception("lịch lỗi")
            cal = DayCalendar(error=str(e))
    status = Status(created_at=now, next_update=next_update(cfg, now), demo=demo,
                    battery_mv=None if demo else battery_mv, owner_label=cfg.owner_label)
    fonts = Fonts(cfg.font_regular, cfg.font_bold)
    img = render(quota, cal, status, now, cfg.tz, fonts, cfg.width, cfg.height, market=market)
    build_image.last_market = market  # để run() báo trạng thái khối giá
    return img, quota, cal


def pack(cfg: Config, img):
    if cfg.protocol == "vn":
        return to_planes_vn290(img)
    return to_planes(img, cfg.rotate, cfg.color_mode)


def tz_hours(cfg: Config, now: datetime) -> int:
    off = now.astimezone(cfg.tz).utcoffset()
    return round(off.total_seconds() / 3600) if off else 0


def write_outputs(cfg: Config, img, name: str) -> dict[str, Path]:
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    bw, red, size = pack(cfg, img)
    p1 = cfg.out_dir / f"{name}.png"
    img.save(p1)
    p2 = cfg.out_dir / f"{name}_x3.png"
    if cfg.protocol == "vn":
        check = preview_from_planes_vn290(bw, red, size)
    else:
        check = preview_from_planes(bw, red, size, cfg.rotate)
    check.resize((check.width * 3, check.height * 3), 0).save(p2)
    return {"png": p1, "png_x3": p2}


def run(cfg: Config, *, force: bool = False, send: bool = True, demo: bool = False,
        now: datetime | None = None, sender=None) -> dict:
    now = now or datetime.now(timezone.utc).astimezone(cfg.tz)
    with single_instance(cfg.cache_dir / "run.lock"):
        st = load_state(cfg)
        if not force and not is_due(cfg, now, st):
            reason = "ngoài khung giờ" if not in_window(cfg, now) else "chưa đến hạn"
            log.info("Bỏ qua: %s", reason)
            return {"skipped": reason}
        st["last_attempt"] = now.isoformat()
        img, quota, cal = build_image(cfg, now, demo=demo, battery_mv=last_battery(cfg, st, now))
        name = "demo" if demo else "latest"
        outs = write_outputs(cfg, img, name)
        log.info("Ảnh %s; quota ok=%s stale=%s nguồn=%s; lịch nguồn ok=%s lỗi=%s stale=%s",
                 outs["png"].name, quota.ok, quota.stale, quota.source, cal.ok_sources,
                 cal.failed_sources, cal.stale)
        result = {"image": str(outs["png"]), "preview_x3": str(outs["png_x3"]),
                  "quota_ok": quota.ok, "calendar_ok": cal.ok}
        mkt = getattr(build_image, "last_market", None)
        if cfg.left_panel == "market" and mkt is not None:
            result["market_ok"] = mkt.ok
            log.info("Giá: %s", ", ".join(f"{p.key}={'ok' if p.value is not None else 'lỗi'}"
                                          + (" (cũ)" if p.stale else "") for p in mkt.prices))
        if not send:
            save_state(cfg, st)
            result["sent"] = "không gửi (chế độ xem trước)"
            return result
        bw, red, _ = pack(cfg, img)
        sender = sender or ble_epd.send_image
        res = sender(bw, red, address=cfg.address, prefix=cfg.name_prefix, scan_timeout=cfg.scan_timeout,
                     retries=cfg.connect_retries, use_rle=cfg.use_rle, protocol=cfg.protocol,
                     width=cfg.width, tz_hours=tz_hours(cfg, now), refresh_wait=cfg.refresh_wait)
        st["last_send"] = {"at": now.isoformat(), "transferred": res.transferred,
                           "refresh_acked": res.refresh_acked, "detail": res.detail, "device": res.device}
        if getattr(res, "battery_mv", None):
            st["battery"] = {"mv": res.battery_mv, "at": now.isoformat()}
        if res.transferred:
            st["last_success"] = now.isoformat()
            img.save(cfg.out_dir / "last_sent.png")
            log.info("Đã truyền ảnh tới %s và thẻ nhận lệnh refresh (%s). "
                     "Firmware không xác nhận đã hiển thị.", res.device, res.detail)
        else:
            log.error("Gửi BLE thất bại: %s", res.detail)
        save_state(cfg, st)
        result["sent"] = res
        return result
