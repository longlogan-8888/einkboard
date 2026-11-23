"""Lệnh statusline cho Claude Code: lưu `rate_limits` ra cache rồi in 1 dòng trạng thái.

Cấu hình trong ~/.claude/settings.json (xem README):
  "statusLine": {"type": "command", "command": "<venv>/Scripts/python.exe -m einkboard.statusline"}

Chỉ ghi phần rate_limits và thời điểm lấy. Không ghi prompt, token hay đường dẫn.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time

from .config import load


def main() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig").strip() or "{}")
    except ValueError:
        data = {}
    rl = data.get("rate_limits")
    parts = []
    if isinstance(rl, dict) and rl:
        payload = {"captured_at": int(time.time()), "claude_code_version": data.get("version"),
                   "rate_limits": rl}
        try:
            path = load().statusline_cache
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            os.replace(tmp, path)
        except Exception:  # statusline không được làm hỏng Claude Code
            pass
        for k, name in (("five_hour", "5h"), ("seven_day", "7d")):
            w = rl.get(k)
            if isinstance(w, dict) and isinstance(w.get("used_percentage"), (int, float)):
                parts.append(f"{name} {w['used_percentage']:.0f}%")
    model = (data.get("model") or {}).get("display_name")
    print(" · ".join([p for p in [model, *parts] if p]) or "Claude")
    return 0


if __name__ == "__main__":
    sys.exit(main())
