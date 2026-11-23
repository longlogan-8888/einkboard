"""Quota gói Claude Pro (giới hạn phiên 5 giờ, giới hạn tuần, giới hạn riêng theo model nếu có).

Nguồn, theo thứ tự ưu tiên:
1. Cache do statusline của Claude Code ghi ra (`rate_limits` trong JSON statusline:
   cơ chế được tài liệu chính thức mô tả, có `used_percentage` và `resets_at`).
2. File `plan-usage-history.json` mà app Claude Desktop tự lưu trên máy (KHÔNG chính
   thức, không có giờ reset; chỉ đọc file cục bộ, không dùng token hay cookie).

Không dùng API billing hay đếm token cục bộ để thay cho quota thuê bao.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

LABELS = {
    "five_hour": "Phiên 5 giờ",
    "seven_day": "Tuần (7 ngày)",
    "seven_day_opus": "Tuần · Opus",
    "seven_day_sonnet": "Tuần · Sonnet",
}
SHORT = {"five_hour": "5 giờ", "seven_day": "Tuần"}
ORDER = ["five_hour", "seven_day"]
# spend_limit là hạn mức chi tiêu qua gateway, không phải quota gói Pro.
EXCLUDED = {"spend_limit"}
DESKTOP_KEYS = {"fh": "five_hour", "sd": "seven_day"}


@dataclass
class Window:
    key: str
    used_percentage: float | None
    resets_at: datetime | None = None

    @property
    def label(self) -> str:
        return LABELS.get(self.key, self.key.replace("_", " "))

    @property
    def short(self) -> str:
        if self.key in SHORT:
            return SHORT[self.key]
        return self.key.replace("seven_day_", "Tuần·").replace("_", " ").title()

    @property
    def remaining(self) -> float | None:
        if self.used_percentage is None:
            return None
        return max(0.0, 100.0 - self.used_percentage)


@dataclass
class Quota:
    ok: bool
    windows: list[Window] = field(default_factory=list)
    fetched_at: datetime | None = None
    source: str = ""
    official: bool = False
    stale: bool = False
    error: str = ""
    demo: bool = False


def _ts(v) -> datetime | None:
    if v is None:
        return None
    try:
        if isinstance(v, (int, float)):
            # epoch giây theo tài liệu; phòng trường hợp mili giây
            return datetime.fromtimestamp(v / 1000 if v > 1e12 else v, tz=timezone.utc)
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (ValueError, OSError, OverflowError):
        return None


def _sorted(ws: list[Window]) -> list[Window]:
    return sorted(ws, key=lambda w: (ORDER.index(w.key) if w.key in ORDER else 99, w.key))


def read_statusline_cache(path: Path, source: str = "Claude Code statusline",
                          official: bool = True) -> Quota | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    wins = []
    for k, v in (d.get("rate_limits") or {}).items():
        if k in EXCLUDED or not isinstance(v, dict):
            continue
        p = v.get("used_percentage")
        wins.append(Window(k, float(p) if isinstance(p, (int, float)) else None, _ts(v.get("resets_at"))))
    fetched = _ts(d.get("captured_at"))
    if not wins or fetched is None:
        return None
    return Quota(True, _sorted(wins), fetched, source, official=official)


def read_desktop_history(path: Path | None) -> Quota | None:
    if path is None:
        return None
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        samples = d.get("samples") or []
    except (OSError, ValueError, AttributeError):
        return None
    samples = [s for s in samples if isinstance(s, dict) and isinstance(s.get("u"), dict) and "t" in s]
    if not samples:
        return None
    last = max(samples, key=lambda s: s["t"])
    wins = []
    for k, v in last["u"].items():
        if isinstance(v, (int, float)):
            wins.append(Window(DESKTOP_KEYS.get(k, k), float(v)))
    if not wins:
        return None
    return Quota(True, _sorted(wins), _ts(last["t"]), "app Claude Desktop (không chính thức)")


def get_quota(statusline_cache: Path, desktop_history: Path | None, now: datetime,
              stale_hours: float, api_cache: Path | None = None) -> Quota:
    sl = read_statusline_cache(statusline_cache)
    api = read_statusline_cache(api_cache, "API usage (không chính thức)", official=False) if api_cache else None
    dk = read_desktop_history(desktop_history)
    cands = [q for q in (sl, api, dk) if q]
    if not cands:
        return Quota(False, error="Chưa lấy được quota")
    best = max(cands, key=lambda q: (q.fetched_at, q.official, q is api))
    # Mượn giờ reset từ nguồn có giờ reset nếu cửa sổ đó vẫn là cùng một chu kỳ.
    with_resets = max([q for q in (sl, api) if q], key=lambda q: q.fetched_at, default=None)
    if best is dk and with_resets:
        resets = {w.key: w.resets_at for w in with_resets.windows}
        for w in best.windows:
            r = resets.get(w.key)
            if r and r > best.fetched_at:
                w.resets_at = r
    for w in best.windows:
        # Đã qua giờ reset: số % cũ không còn đúng, không đoán 0%.
        if w.resets_at and w.resets_at <= now:
            w.used_percentage = None
    best.stale = (now - best.fetched_at).total_seconds() > stale_hours * 3600
    return best
