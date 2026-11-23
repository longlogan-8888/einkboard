import json
from datetime import datetime, timedelta, timezone

from einkboard.quota import get_quota

NOW = datetime(2026, 11, 23, 5, 0, tzinfo=timezone.utc)


def write(p, obj):
    p.write_text(json.dumps(obj), encoding="utf-8")
    return p


def sl(tmp_path, captured, rl):
    return write(tmp_path / "sl.json", {"captured_at": int(captured.timestamp()), "rate_limits": rl})


def dk(tmp_path, t, u):
    return write(tmp_path / "dk.json", {"version": 2, "samples": [
        {"t": int((t - timedelta(hours=5)).timestamp() * 1000), "org": "o", "u": {"fh": 1, "sd": 1}},
        {"t": int(t.timestamp() * 1000), "org": "o", "u": u}]})


def test_no_source_is_error_not_zero(tmp_path):
    q = get_quota(tmp_path / "none.json", tmp_path / "none2.json", NOW, 3)
    assert not q.ok and q.error == "Chưa lấy được quota" and q.windows == []


def test_statusline_official_with_resets_and_model_window(tmp_path):
    reset = int((NOW + timedelta(hours=2)).timestamp())
    p = sl(tmp_path, NOW - timedelta(minutes=5), {
        "five_hour": {"used_percentage": 23.5, "resets_at": reset},
        "seven_day": {"used_percentage": 41.2, "resets_at": reset + 86400},
        "seven_day_opus": {"used_percentage": 10, "resets_at": reset + 86400},
        "spend_limit": {"used_percentage": 99, "resets_at": reset},  # không phải quota Pro
    })
    q = get_quota(p, None, NOW, 3)
    assert q.ok and q.official and not q.stale
    assert [w.key for w in q.windows] == ["five_hour", "seven_day", "seven_day_opus"]
    assert q.windows[0].remaining == 76.5
    assert q.windows[2].label == "Tuần · Opus"


def test_desktop_newer_borrows_reset_from_statusline(tmp_path):
    reset = int((NOW + timedelta(hours=1)).timestamp())
    p = sl(tmp_path, NOW - timedelta(hours=2), {"five_hour": {"used_percentage": 10, "resets_at": reset}})
    d = dk(tmp_path, NOW - timedelta(minutes=10), {"fh": 30, "sd": 50})
    q = get_quota(p, d, NOW, 3)
    assert not q.official and q.windows[0].used_percentage == 30
    assert q.windows[0].resets_at is not None and q.windows[1].resets_at is None


def test_stale_and_reset_passed(tmp_path):
    past_reset = int((NOW - timedelta(hours=1)).timestamp())
    p = sl(tmp_path, NOW - timedelta(hours=6), {
        "five_hour": {"used_percentage": 90, "resets_at": past_reset},
        "seven_day": {"used_percentage": 40, "resets_at": past_reset + 5 * 86400}})
    q = get_quota(p, None, NOW, 3)
    assert q.ok and q.stale
    assert q.windows[0].used_percentage is None  # đã reset: không hiện số cũ, không hiện 0%
    assert q.windows[1].used_percentage == 40


def test_corrupt_files(tmp_path):
    (tmp_path / "a.json").write_text("{oops", encoding="utf-8")
    write(tmp_path / "b.json", {"samples": [{"t": 1}]})
    q = get_quota(tmp_path / "a.json", tmp_path / "b.json", NOW, 3)
    assert not q.ok
