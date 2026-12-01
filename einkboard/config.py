"""Đọc cấu hình từ config.toml (không chứa secret)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
KEYRING_SERVICE = "einkboard-ical"


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def _path(s: str) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(s)))
    return p if p.is_absolute() else ROOT / p


@dataclass
class Config:
    tz: ZoneInfo
    interval_minutes: int = 120
    tick_minutes: int = 30
    active_start: time = time(8, 0)
    active_end: time = time(18, 0)
    # device
    name_prefix: str = "NRF_EPD"
    address: str = ""
    protocol: str = "vn"  # "vn" (web của shop, 2.13"/2.9") | "upstream" (tsl0922/EPD-nRF5 gốc)
    refresh_wait: float = 32.0
    color_mode: str = "bwr"  # "bwr" | "bw"
    width: int = 250
    height: int = 128
    rotate: int = 0
    scan_timeout: float = 15.0
    connect_retries: int = 3
    use_rle: bool = True
    # calendar
    calendar_sources: list[str] = field(default_factory=lambda: ["chinh"])
    done_prefixes: list[str] = field(default_factory=lambda: ["[Xong]"])
    done_markers: list[str] = field(default_factory=lambda: ["(Đã xong toàn bộ)"])
    event_prefix: str = "[Event]"
    lookahead_days: int = 2  # hôm nay hết việc: hiện việc của 2 ngày tới
    fetch_timeout: float = 20.0
    fetch_retries: int = 3
    # quota
    quota_stale_hours: float = 3.0
    statusline_cache: Path = ROOT / "data/cache/quota_statusline.json"
    desktop_history: Path | None = None
    use_usage_api: bool = True  # endpoint không chính thức /api/oauth/usage
    api_cache: Path = ROOT / "data/cache/quota_api.json"
    # output
    data_dir: Path = ROOT / "data"
    font_regular: str = "C:/Windows/Fonts/segoeui.ttf"
    font_bold: str = "C:/Windows/Fonts/segoeuib.ttf"
    owner_label: str = "Claude Pro"  # chữ đỏ cạnh biểu tượng Claude, vd tên của bạn
    left_panel: str = "quota"  # khối trái: "quota" (Claude) | "market" (BTC, USD, vàng SJC)
    market_cache: Path = ROOT / "data/cache/market.json"
    market_stale_hours: float = 6.0

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def out_dir(self) -> Path:
        return self.data_dir / "out"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"


def load(path: Path | None = None) -> Config:
    path = path or ROOT / "config.toml"
    if not path.exists():
        path = ROOT / "config.example.toml"
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    sch, dev = raw.get("schedule", {}), raw.get("device", {})
    cal, q = raw.get("calendar", {}), raw.get("quota", {})
    out, rd = raw.get("output", {}), raw.get("render", {})
    cfg = Config(tz=ZoneInfo(raw.get("timezone", "Asia/Ho_Chi_Minh")))
    cfg.interval_minutes = int(sch.get("interval_minutes", cfg.interval_minutes))
    cfg.tick_minutes = int(sch.get("tick_minutes", cfg.tick_minutes))
    cfg.active_start = _hhmm(sch.get("active_start", "08:00"))
    cfg.active_end = _hhmm(sch.get("active_end", "18:00"))
    for k in ("name_prefix", "address", "color_mode", "protocol"):
        setattr(cfg, k, str(dev.get(k, getattr(cfg, k))))
    for k in ("width", "height", "rotate", "connect_retries"):
        setattr(cfg, k, int(dev.get(k, getattr(cfg, k))))
    cfg.scan_timeout = float(dev.get("scan_timeout", cfg.scan_timeout))
    cfg.refresh_wait = float(dev.get("refresh_wait", cfg.refresh_wait))
    if cfg.protocol == "vn290":
        cfg.protocol = "vn"
    if cfg.protocol not in ("vn", "upstream"):
        raise ValueError("device.protocol phải là 'vn' hoặc 'upstream'")
    if cfg.protocol == "vn" and (cfg.width not in (250, 296) or (cfg.height, cfg.rotate, cfg.color_mode) != (128, 0, "bwr")):
        raise ValueError("protocol vn yêu cầu width=250 (2.13\") hoặc 296 (2.9\"), height=128, rotate=0, color_mode='bwr'")
    cfg.use_rle = bool(dev.get("use_rle", cfg.use_rle))
    cfg.calendar_sources = list(cal.get("sources", cfg.calendar_sources))
    cfg.done_prefixes = list(cal.get("done_prefixes", cfg.done_prefixes))
    cfg.done_markers = list(cal.get("done_markers", cfg.done_markers))
    cfg.event_prefix = cal.get("event_prefix", cfg.event_prefix)
    cfg.lookahead_days = int(cal.get("lookahead_days", cfg.lookahead_days))
    cfg.fetch_timeout = float(cal.get("fetch_timeout", cfg.fetch_timeout))
    cfg.fetch_retries = int(cal.get("fetch_retries", cfg.fetch_retries))
    cfg.quota_stale_hours = float(q.get("stale_hours", cfg.quota_stale_hours))
    cfg.statusline_cache = _path(q.get("statusline_cache", "data/cache/quota_statusline.json"))
    dh = q.get("desktop_history", "%APPDATA%/Claude/plan-usage-history.json")
    cfg.desktop_history = _path(dh) if q.get("use_desktop_history", True) and dh else None
    cfg.use_usage_api = bool(q.get("use_usage_api", cfg.use_usage_api))
    cfg.api_cache = _path(q.get("api_cache", "data/cache/quota_api.json"))
    cfg.data_dir = _path(out.get("dir", "data"))
    cfg.font_regular = rd.get("font_regular", cfg.font_regular)
    cfg.font_bold = rd.get("font_bold", cfg.font_bold)
    cfg.owner_label = str(rd.get("owner_label", cfg.owner_label))
    cfg.left_panel = str(rd.get("left_panel", cfg.left_panel))
    if cfg.left_panel not in ("quota", "market"):
        raise ValueError("render.left_panel phải là 'quota' hoặc 'market'")
    mk = raw.get("market", {})
    cfg.market_cache = _path(mk.get("cache", "data/cache/market.json"))
    cfg.market_stale_hours = float(mk.get("stale_hours", cfg.market_stale_hours))
    if cfg.color_mode not in ("bwr", "bw"):
        raise ValueError("device.color_mode phải là 'bwr' hoặc 'bw'")
    if cfg.rotate not in (0, 90, 180, 270):
        raise ValueError("device.rotate phải là 0/90/180/270")
    return cfg
