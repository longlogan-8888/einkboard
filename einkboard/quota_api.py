"""Quota gói Claude qua endpoint KHÔNG CHÍNH THỨC GET https://api.anthropic.com/api/oauth/usage.

- Anthropic không công bố endpoint này; cộng đồng (cship, clauth, claude-usage) đang dùng.
  Có thể đổi hoặc bị chặn bất cứ lúc nào: khi đó script quay về các nguồn khác và báo "cũ".
- Token: đọc claudeAiOauth.accessToken từ %USERPROFILE%\\.claude\\.credentials.json do Claude Code
  CLI tạo khi bạn `claude auth login`. Token chỉ nằm trong bộ nhớ cho 1 request, không ghi log,
  không ghi ra file nào.
- Token hết hạn: script KHÔNG tự viết lại file đăng nhập. Nó chạy `claude.exe auth status`
  (CLI tự làm mới token như bình thường) rồi đọc lại và thử thêm 1 lần.
- Chỉ lưu kết quả quota (%, giờ reset, thời điểm lấy) vào data/cache/quota_api.json.
"""
from __future__ import annotations

import glob
import json
import logging
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

URL = "https://api.anthropic.com/api/oauth/usage"
BETA = "oauth-2025-04-20"
WINDOW_KEYS = ("five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet")


class UsageApiError(Exception):
    pass


def credentials_path() -> Path:
    home = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(home) / ".credentials.json" if home else Path.home() / ".claude" / ".credentials.json"


def find_claude_exe() -> str | None:
    """claude.exe kèm app Claude Desktop (bản mới nhất), hoặc bản CLI trên PATH."""
    pattern = os.path.expandvars(r"%APPDATA%\Claude\claude-code\*\*\claude.exe")
    found = sorted(glob.glob(pattern), key=os.path.getmtime)
    if found:
        return found[-1]
    for name in ("claude.exe", "claude"):
        for d in os.environ.get("PATH", "").split(os.pathsep):
            p = Path(d) / name
            if p.is_file():
                return str(p)
    return None


def _read_token(path: Path) -> tuple[str, float | None]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))["claudeAiOauth"]
        tok = d["accessToken"]
    except (OSError, ValueError, KeyError, TypeError):
        raise UsageApiError("chưa đăng nhập Claude Code CLI (không có .credentials.json)") from None
    exp = d.get("expiresAt")
    return tok, (exp / 1000 if isinstance(exp, (int, float)) and exp > 1e12 else exp)


def _refresh_via_cli(claude_exe: str | None, timeout: float = 60) -> None:
    if not claude_exe:
        raise UsageApiError("token hết hạn và không tìm thấy claude.exe để làm mới")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.run([claude_exe, "auth", "status"], capture_output=True, timeout=timeout,
                   creationflags=flags, check=False)


def _get(token: str, timeout: float) -> dict:
    req = urllib.request.Request(URL, headers={
        "Authorization": f"Bearer {token}", "anthropic-beta": BETA,
        "User-Agent": "einkboard/0.1", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_usage(cred_path: Path | None = None, claude_exe: str | None = None, timeout: float = 15,
                getter=None, refresher=None) -> dict:
    """Trả JSON gốc của endpoint. Thử lại 1 lần sau khi nhờ CLI làm mới token."""
    cred_path = cred_path or credentials_path()
    getter = getter or (lambda tok: _get(tok, timeout))
    refresher = refresher or (lambda: _refresh_via_cli(claude_exe or find_claude_exe()))
    token, exp = _read_token(cred_path)
    if exp is not None and exp < time.time() + 120:
        refresher()
        token, exp = _read_token(cred_path)
    for attempt in range(2):
        try:
            return getter(token)
        except urllib.error.HTTPError as e:
            if e.code == 401 and attempt == 0:
                refresher()
                token, _ = _read_token(cred_path)
                continue
            if e.code == 401:
                raise UsageApiError("token không còn hợp lệ; chạy lại `claude auth login`") from None
            raise UsageApiError(f"endpoint trả HTTP {e.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if attempt == 0:
                time.sleep(3)
                continue
            raise UsageApiError(f"lỗi mạng: {type(e).__name__}") from None
    raise UsageApiError("không lấy được quota")


def to_cache(raw: dict, now_ts: float) -> dict:
    """Chuẩn hoá về cùng dạng với cache statusline: rate_limits.<cửa sổ>.{used_percentage, resets_at}."""
    rl = {}
    for k in WINDOW_KEYS:
        w = raw.get(k)
        if isinstance(w, dict) and isinstance(w.get("utilization"), (int, float)):
            rl[k] = {"used_percentage": float(w["utilization"]), "resets_at": w.get("resets_at")}
    if not rl:
        raise UsageApiError("phản hồi không có cửa sổ quota nào")
    return {"captured_at": int(now_ts), "source": "oauth_usage_api", "rate_limits": rl}


def refresh_cache(cache_path: Path, **kw) -> dict:
    data = to_cache(fetch_usage(**kw), time.time())
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=cache_path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, cache_path)
    return data
