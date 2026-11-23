"""Điểm vào cho statusLine của Claude Code (chạy được từ bất kỳ thư mục nào)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from einkboard.statusline import main  # noqa: E402

sys.exit(main())
