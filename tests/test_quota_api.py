import io
import json
import time
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

from einkboard import quota_api
from einkboard.quota import get_quota

NOW = datetime(2026, 11, 23, 7, 0, tzinfo=timezone.utc)
SAMPLE = {
    "five_hour": {"utilization": 34.0, "resets_at": "2026-11-23T09:00:00.121699+00:00"},
    "seven_day": {"utilization": 12.5, "resets_at": "2026-11-27T02:00:00+00:00"},
    "seven_day_opus": None,
    "seven_day_sonnet": {"utilization": 3.0, "resets_at": None},
    "extra_usage": {"is_enabled": False},
    "iguana_necktie": None,
}


def creds(tmp_path, token="tok-1", exp_ms=None):
    p = tmp_path / ".credentials.json"
    p.write_text(json.dumps({"claudeAiOauth": {"accessToken": token, "refreshToken": "r",
                                               "expiresAt": exp_ms or int((time.time() + 3600) * 1000)}}))
    return p


def http_401():
    return urllib.error.HTTPError(quota_api.URL, 401, "unauthorized", {}, io.BytesIO(b""))


def test_to_cache_maps_windows_and_skips_nulls():
    c = quota_api.to_cache(SAMPLE, NOW.timestamp())
    assert set(c["rate_limits"]) == {"five_hour", "seven_day", "seven_day_sonnet"}
    assert c["rate_limits"]["five_hour"]["used_percentage"] == 34.0
    with pytest.raises(quota_api.UsageApiError):
        quota_api.to_cache({"five_hour": None}, NOW.timestamp())


def test_expired_token_refreshed_via_cli_before_request(tmp_path):
    p = creds(tmp_path, "old", exp_ms=int((time.time() - 60) * 1000))
    calls = []

    def refresher():
        calls.append("refresh")
        creds(tmp_path, "new")  # CLI tự ghi token mới

    seen = []
    out = quota_api.fetch_usage(p, getter=lambda t: seen.append(t) or SAMPLE, refresher=refresher)
    assert out is SAMPLE and calls == ["refresh"] and seen == ["new"]


def test_401_refreshes_once_then_retries(tmp_path):
    p = creds(tmp_path, "stale")
    seen = []

    def getter(tok):
        seen.append(tok)
        if tok == "stale":
            raise http_401()
        return SAMPLE
    out = quota_api.fetch_usage(p, getter=getter, refresher=lambda: creds(tmp_path, "fresh"))
    assert out is SAMPLE and seen == ["stale", "fresh"]


def test_401_twice_gives_clear_error_and_no_token_in_message(tmp_path):
    p = creds(tmp_path, "secret-token-xyz")

    def getter(tok):
        raise http_401()
    with pytest.raises(quota_api.UsageApiError) as e:
        quota_api.fetch_usage(p, getter=getter, refresher=lambda: None)
    assert "auth login" in str(e.value) and "secret-token-xyz" not in str(e.value)


def test_not_logged_in(tmp_path):
    with pytest.raises(quota_api.UsageApiError, match="chưa đăng nhập"):
        quota_api.fetch_usage(tmp_path / "missing.json", getter=lambda t: SAMPLE, refresher=lambda: None)


def test_get_quota_prefers_fresh_api_and_parses_iso_resets(tmp_path):
    api = tmp_path / "api.json"
    api.write_text(json.dumps(quota_api.to_cache(SAMPLE, NOW.timestamp())))
    old_desktop = tmp_path / "dk.json"
    old_desktop.write_text(json.dumps({"samples": [
        {"t": int((NOW - timedelta(hours=4)).timestamp() * 1000), "u": {"fh": 27, "sd": 5}}]}))
    q = get_quota(tmp_path / "none.json", old_desktop, NOW + timedelta(minutes=1), 3, api)
    assert q.ok and q.source.startswith("API usage") and not q.stale
    w = {x.key: x for x in q.windows}
    assert w["five_hour"].used_percentage == 34.0
    assert w["five_hour"].resets_at == datetime(2026, 11, 23, 9, 0, 0, 121699, tzinfo=timezone.utc)
    assert w["seven_day_sonnet"].resets_at is None
    # API lỗi lâu (cache cũ) mà app desktop có số mới hơn: dùng số mới, mượn giờ reset từ API
    newer = tmp_path / "dk2.json"
    newer.write_text(json.dumps({"samples": [
        {"t": int((NOW + timedelta(minutes=30)).timestamp() * 1000), "u": {"fh": 40, "sd": 15}}]}))
    q2 = get_quota(tmp_path / "none.json", newer, NOW + timedelta(minutes=31), 3, api)
    w2 = {x.key: x for x in q2.windows}
    assert w2["five_hour"].used_percentage == 40 and w2["five_hour"].resets_at is not None
