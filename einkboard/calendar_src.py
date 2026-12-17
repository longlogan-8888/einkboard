"""Lịch hôm nay từ Google Calendar qua "Địa chỉ bí mật ở định dạng iCal" (chỉ đọc).

URL bí mật nằm trong Windows Credential Manager (keyring), không nằm trong source/config.
Quy ước của project Trợ lý nhắc lịch:
- Việc đã xong: tiêu đề bắt đầu "[Xong]" hoặc mô tả có "(Đã xong toàn bộ)".
- Sự kiện bên ngoài: tiêu đề bắt đầu "[Event]".
Không suy luận "đã kết thúc" là "đã xong": việc đã qua giờ chỉ bị ẩn khỏi màn hình.
"""
from __future__ import annotations

import html
import json
import logging
import re
import time as _time
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)


@dataclass
class Event:
    uid: str
    title: str
    start: datetime
    end: datetime
    all_day: bool
    location: str = ""
    done: bool = False
    is_event: bool = False
    source: str = ""
    note: str = ""  # mô tả (ghi chú) đã làm sạch; nhiều dòng ngăn bằng "\n"


_TAG = re.compile(r"<[^>]+>")
_BR = re.compile(r"<\s*(br|/p|/div|/li)\s*/?>", re.I)


def clean_note(desc: str, done_markers: list[str], limit: int = 600) -> str:
    """Mô tả Google Calendar -> văn bản thường: bỏ thẻ HTML, bỏ dấu "đã xong", gộp khoảng trắng."""
    s = html.unescape(_TAG.sub("", _BR.sub("\n", desc or "")))
    for m in done_markers:
        s = s.replace(m, "")
    lines = [" ".join(ln.split()) for ln in s.replace("\r", "\n").split("\n")]
    return "\n".join(ln for ln in lines if ln)[:limit]


_LIST_MARK = re.compile(r"^\s*(?:\d+[.)]|[-*•–])\s*")


def _norm(s: str) -> str:
    return "".join(ch for ch in _LIST_MARK.sub("", s).casefold() if ch.isalnum())


def drop_title_repeats(note: str, title: str) -> str:
    """Bỏ các dòng ghi chú chỉ lặp lại tiêu đề (vd tiêu đề "1. A 2. B", ghi chú "1. A" / "2. B")."""
    t = _norm(title)
    if not t:
        return note
    keep = [ln for ln in note.split("\n") if (n := _norm(ln)) and n not in t]
    return "\n".join(keep)


@dataclass
class DayCalendar:
    events: list[Event] = field(default_factory=list)
    fetched_at: datetime | None = None
    ok_sources: list[str] = field(default_factory=list)
    failed_sources: list[str] = field(default_factory=list)
    stale: bool = False
    error: str = ""
    demo: bool = False

    @property
    def ok(self) -> bool:
        return bool(self.ok_sources) or self.fetched_at is not None


def day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    s = datetime.combine(day, time(0, 0), tz)
    return s, s + timedelta(days=1)


def _to_dt(v, tz: ZoneInfo) -> tuple[datetime, bool]:
    if isinstance(v, datetime):
        return (v.replace(tzinfo=tz) if v.tzinfo is None else v.astimezone(tz)), False
    return datetime.combine(v, time(0, 0), tz), True


def parse_ics(text: str, day: date, tz: ZoneInfo, source: str, done_prefixes: list[str],
              done_markers: list[str], event_prefix: str, days: int = 1) -> list[Event]:
    """Sự kiện chạm vào khoảng [đầu ngày `day`, đầu ngày `day` + `days`)."""
    import icalendar
    import recurring_ical_events
    import x_wr_timezone

    cal = x_wr_timezone.to_standard(icalendar.Calendar.from_ical(text))
    start, _ = day_bounds(day, tz)
    end = start + timedelta(days=days)
    out = []
    for comp in recurring_ical_events.of(cal).between(start, end):
        if str(comp.get("STATUS", "")).upper() == "CANCELLED":
            continue
        dtstart = comp.get("DTSTART")
        if dtstart is None:
            continue
        s, all_day = _to_dt(dtstart.dt, tz)
        if comp.get("DTEND") is not None:
            e, _ = _to_dt(comp.get("DTEND").dt, tz)
        elif comp.get("DURATION") is not None:
            e = s + comp.get("DURATION").dt
        else:
            e = s + (timedelta(days=1) if all_day else timedelta(0))
        if not (s < end and (e > start or (e == s and start <= s < end))):
            continue
        title = str(comp.get("SUMMARY", "")).strip() or "(Không tiêu đề)"
        desc = str(comp.get("DESCRIPTION", ""))
        done = any(title.startswith(p) for p in done_prefixes) or any(m in desc for m in done_markers)
        for p in done_prefixes:
            if title.startswith(p):
                title = title[len(p):].strip()
        is_event = title.startswith(event_prefix)
        if is_event:
            title = title[len(event_prefix):].strip()
        rid = comp.get("RECURRENCE-ID")
        uid = f"{comp.get('UID', '')}|{rid.dt.isoformat() if rid else s.isoformat()}"
        out.append(Event(uid, title, s, e, all_day, str(comp.get("LOCATION", "")).strip(),
                         done, is_event, source,
                         drop_title_repeats(clean_note(desc, done_markers), title)))
    return out


def dedupe(events: list[Event]) -> list[Event]:
    seen, out = set(), []
    for ev in events:
        keys = {ev.uid, (ev.title.casefold(), ev.start, ev.end)}
        if keys & seen:
            continue
        seen |= keys
        out.append(ev)
    return out


def _fetch(url: str, timeout: float, retries: int) -> str:
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "einkboard/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001 - mạng: thử lại hữu hạn
            last = e
            if i < retries - 1:
                _time.sleep(2 * (i + 1))
    raise RuntimeError(f"tải lịch lỗi: {type(last).__name__}")


def _ev_to_json(ev: Event) -> dict:
    d = asdict(ev)
    d["start"], d["end"] = ev.start.isoformat(), ev.end.isoformat()
    return d


def _ev_from_json(d: dict) -> Event:
    d = dict(d)
    d["start"], d["end"] = datetime.fromisoformat(d["start"]), datetime.fromisoformat(d["end"])
    return Event(**d)


def get_today(cfg, now: datetime, url_lookup=None, fetcher=None) -> DayCalendar:
    """Lấy lịch hôm nay; nguồn nào lỗi thì dùng cache trong ngày của nguồn đó."""
    from .config import KEYRING_SERVICE

    if url_lookup is None:
        import keyring
        url_lookup = lambda name: keyring.get_password(KEYRING_SERVICE, name)  # noqa: E731
    fetcher = fetcher or (lambda url: _fetch(url, cfg.fetch_timeout, cfg.fetch_retries))
    day = now.date()
    cache_path: Path = cfg.cache_dir / "calendar.json"
    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
        if cache.get("day") != day.isoformat():
            cache = {}
    except (OSError, ValueError):
        cache = {}
    cached_src = cache.get("sources", {})

    result = DayCalendar()
    new_cache = {"day": day.isoformat(), "sources": {}}
    all_events: list[Event] = []
    oldest_used: datetime | None = None
    for name in cfg.calendar_sources:
        try:
            url = url_lookup(name)
            if not url:
                raise RuntimeError(f"chưa lưu URL iCal cho nguồn '{name}'")
            evs = parse_ics(fetcher(url), day, cfg.tz, name, cfg.done_prefixes,
                            cfg.done_markers, cfg.event_prefix,
                            days=1 + getattr(cfg, "lookahead_days", 0))
            result.ok_sources.append(name)
            new_cache["sources"][name] = {"fetched_at": now.isoformat(),
                                          "events": [_ev_to_json(e) for e in evs]}
            fetched = now
        except Exception as e:  # noqa: BLE001
            log.warning("Nguồn lịch %s lỗi: %s", name, e)
            result.failed_sources.append(name)
            result.error = str(e)
            old = cached_src.get(name)
            if not old:
                continue
            new_cache["sources"][name] = old
            evs = [_ev_from_json(d) for d in old["events"]]
            fetched = datetime.fromisoformat(old["fetched_at"])
            result.stale = True
        all_events.extend(evs)
        oldest_used = fetched if oldest_used is None else min(oldest_used, fetched)
    result.events = dedupe(all_events)
    result.fetched_at = oldest_used
    if new_cache["sources"]:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(new_cache, ensure_ascii=False), encoding="utf-8")
    return result


@dataclass
class Agenda:
    shown: list[tuple[str, Event]]  # (trạng thái: "now" | "allday" | "next", sự kiện)
    hidden_count: int
    done_count: int
    pending_total: int
    # Việc chưa xong của các ngày tới (chỉ dùng khi hôm nay không còn việc).
    upcoming: list[Event] = field(default_factory=list)


def build_agenda(events: list[Event], now: datetime, max_items: int, lookahead_days: int = 2) -> Agenda:
    """Đang diễn ra trước, rồi cả ngày, rồi sắp tới theo giờ bắt đầu; ẩn mục đã kết thúc.
    Sự kiện các ngày sau (trong `lookahead_days` ngày) đưa vào `upcoming`."""
    _, today_end = day_bounds(now.date(), now.tzinfo)
    horizon = today_end + timedelta(days=lookahead_days)
    now_l, allday, nxt, done, later = [], [], [], 0, []
    for ev in events:
        if ev.start >= today_end:
            if not ev.done and ev.start < horizon:
                later.append(ev)
            continue
        if ev.done:
            done += 1
            continue
        if ev.all_day:
            if ev.start <= now < ev.end:
                allday.append(ev)
            continue
        if ev.end <= now and ev.end != ev.start:
            continue  # đã kết thúc: ẩn, KHÔNG coi là đã xong
        if ev.start <= now and (now < ev.end):
            now_l.append(ev)
        elif ev.start > now or (ev.start == ev.end and ev.start >= now):
            nxt.append(ev)
    now_l.sort(key=lambda e: (e.end, e.title))
    allday.sort(key=lambda e: e.title)
    nxt.sort(key=lambda e: (e.start, e.title))
    ordered = [("now", e) for e in now_l] + [("allday", e) for e in allday] + [("next", e) for e in nxt]
    later.sort(key=lambda e: (e.start, not e.all_day, e.title))
    return Agenda(ordered[:max_items], max(0, len(ordered) - max_items), done, len(ordered), later)
