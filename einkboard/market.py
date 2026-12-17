"""Giá BTC, USDT, USD, vàng SJC và xăng E10 RON 95 mức 3 và mức 5 (RON 95-III, RON 95-V) cho khối bên trái.

Nguồn (miễn phí, không cần key; chỉ đọc giá công khai, không đăng nhập):
- BTC: CoinGecko /simple/price (giá USD + % thay đổi 24 giờ); lỗi thì Binance.
- USDT: Binance P2P (USDT/VND), trung vị 5 quảng cáo đầu mỗi chiều.
- USD: API tỷ giá trên web Vietcombank: mua tiền mặt / bán.
- Vàng: bảng giá trên web SJC, "Vàng SJC 1L, 10L, 1KG" tại TP.HCM: mua / bán (đồng/lượng).
- Xăng: giá bán lẻ Petrolimex vùng 1 "Xăng E10 RON 95 mức 3" và "mức 5" từ webgia.com; lỗi thì giaxanghomnay.com.
Các API/trang này đều không phải API công bố chính thức: có thể đổi bất kỳ lúc nào.

"Mua" / "Bán" theo phía nơi giao dịch (giống bảng giá ngân hàng): mua = giá họ mua vào
của bạn, bán = giá họ bán ra cho bạn. Với USDT: mua = giá người bán USDT nhận được trên
P2P, bán = giá người mua USDT phải trả.

% thay đổi: BTC lấy % 24 giờ của CoinGecko/Binance; USDT, USD, vàng so với giá bán đã lưu
cách ~24 giờ; xăng so với mức giá trước lần điều chỉnh gần nhất.
Nguồn nào lỗi thì dùng giá đã lưu và đánh dấu "cũ"; không bao giờ đoán giá.
"""
from __future__ import annotations

import json
import logging
import os
import re
import statistics
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger(__name__)

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) einkboard"}
COINGECKO = "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd&include_24hr_change=true"
BINANCE = "https://api.binance.com/api/v3/ticker/24hr?symbol=BTCUSDT"
BINANCE_P2P = "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"
VCB = "https://www.vietcombank.com.vn/api/exchangerates?date={date}"
SJC = "https://sjc.com.vn/GoldPrice/Services/PriceService.ashx"
SJC_TYPE = "Vàng SJC 1L, 10L, 1KG"
FUEL_SOURCES = ["https://webgia.com/gia-xang-dau/petrolimex/", "https://giaxanghomnay.com/"]

ORDER = ["btc", "usdt", "usd", "sjc", "ron95_3", "ron95"]
LABELS = {"btc": "BTC", "usdt": "USDT", "usd": "USD", "sjc": "SJC", "ron95_3": "95-III", "ron95": "95-V"}
# % thay đổi so với mức giá trước lần điều chỉnh (giá xăng đổi theo kỳ, không theo ngày)
LAST_CHANGE_KEYS = {"ron95_3", "ron95"}


@dataclass
class Price:
    key: str
    value: float | None  # giá chính (giá bán) — dùng để tính % thay đổi
    change_pct: float | None = None
    fetched_at: datetime | None = None
    stale: bool = False
    buy: float | None = None  # giá mua vào (nếu nguồn có)

    @property
    def label(self) -> str:
        return LABELS.get(self.key, self.key.upper())


@dataclass
class Market:
    prices: list[Price] = field(default_factory=list)
    demo: bool = False

    @property
    def ok(self) -> bool:
        return any(p.value is not None for p in self.prices)

    @property
    def fetched_at(self) -> datetime | None:
        ts = [p.fetched_at for p in self.prices if p.value is not None and p.fetched_at]
        return min(ts) if ts else None

    @property
    def stale(self) -> bool:
        return any(p.stale for p in self.prices if p.value is not None)


# ---------------------------------------------------------------- HTTP + nguồn

def _http(url: str, data: bytes | None = None, headers: dict | None = None, timeout: float = 15) -> bytes:
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _num(s) -> float:
    return float(str(s).replace(",", "").strip())


def _vn_num(s: str) -> float:
    """'18.390' hoặc '18,390' -> 18390."""
    return float(re.sub(r"[.,\s]", "", s))


# Mỗi hàm trả (bán/giá chính, mua hoặc None, % 24h hoặc None)

def fetch_btc(http=_http):
    try:
        d = json.loads(http(COINGECKO))["bitcoin"]
        chg = d.get("usd_24h_change")
        return float(d["usd"]), None, (float(chg) if chg is not None else None)
    except Exception as e:  # noqa: BLE001 - thử nguồn dự phòng
        log.info("CoinGecko lỗi (%s), thử Binance", type(e).__name__)
        d = json.loads(http(BINANCE))
        return float(d["lastPrice"]), None, float(d["priceChangePercent"])


def _p2p_side(trade: str, http) -> float:
    body = json.dumps({"asset": "USDT", "fiat": "VND", "tradeType": trade, "page": 1, "rows": 10,
                       "payTypes": [], "publisherType": None, "merchantCheck": False}).encode()
    d = json.loads(http(BINANCE_P2P, body, {"Content-Type": "application/json"}))
    prices = [float(x["adv"]["price"]) for x in (d.get("data") or [])[:5]]
    if not prices:
        raise ValueError(f"Binance P2P {trade}: không có quảng cáo")
    return statistics.median(prices)


def fetch_usdt(http=_http):
    ask = _p2p_side("BUY", http)    # quảng cáo bán USDT: bạn mua với giá này
    bid = _p2p_side("SELL", http)   # quảng cáo mua USDT: bạn bán với giá này
    return ask, bid, None


def fetch_usd(now: datetime, http=_http):
    d = json.loads(http(VCB.format(date=now.date().isoformat())))
    for row in d.get("Data") or []:
        if row.get("currencyCode") == "USD":
            buy = row.get("cash") or row.get("transfer")
            return _num(row["sell"]), (_num(buy) if buy and buy != "-" else None), None
    raise ValueError("Vietcombank: không thấy USD")


def fetch_sjc(http=_http):
    body = urllib.parse.urlencode({"method": "GetCurrentGoldPricesByBranch", "BranchId": "1"}).encode()
    d = json.loads(http(SJC, body, {"Content-Type": "application/x-www-form-urlencoded"}))
    for row in d.get("data") or []:
        if row.get("TypeName") == SJC_TYPE:
            def vnd(v, s):
                x = float(v) if v else _num(s)
                return x * 1000 if x < 1e6 else x  # bảng giá theo nghìn đồng
            return vnd(row.get("SellValue"), row["Sell"]), vnd(row.get("BuyValue"), row["Buy"]), None
    raise ValueError("SJC: không thấy giá vàng miếng")


_FUEL_ROW = r"Xăng E10 RON 95 m[ứỨ]c {level}[^<]*</a>\s*</t[hd]>(.*?)</tr>"
_CELL = re.compile(r"<td[^>]*>\s*([\d.,]{5,7})\s*</td>")


def fetch_ron95(http=_http, level: int = 5):
    """Giá bán lẻ vùng 1 "Xăng E10 RON 95 mức {level}" (3 = RON 95-III, 5 = RON 95-V)."""
    row = re.compile(_FUEL_ROW.format(level=level), re.S | re.I)
    last = None
    for url in FUEL_SOURCES:
        try:
            html = http(url).decode("utf-8", "replace")
            for m in row.finditer(html):
                for cell in _CELL.findall(m.group(1)):
                    v = _vn_num(cell)
                    if 10_000 <= v <= 60_000:  # đồng/lít, chặn số lạ
                        return v, None, None
            raise ValueError(f"không thấy giá E10 RON 95 mức {level}")
        except Exception as e:  # noqa: BLE001 - thử trang dự phòng
            last = e
            log.info("Giá xăng %s lỗi: %s", url.split("/")[2], type(e).__name__)
    raise last or ValueError("giá xăng")


# ---------------------------------------------------------------- cache + % thay đổi

def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(path: Path, d: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.replace(tmp, path)


def change_from_history(hist: list, now_ts: float, value: float) -> float | None:
    """% so với giá cách ~24 giờ (chấp nhận mẫu cũ 18-48 giờ, lấy mẫu gần mốc 24 giờ nhất)."""
    cands = [(abs(now_ts - t - 86400), v) for t, v in hist if 18 * 3600 <= now_ts - t <= 48 * 3600 and v]
    if not cands:
        return None
    ref = min(cands)[1]
    return (value - ref) / ref * 100


def change_from_last_adjust(hist: list, value: float) -> float | None:
    """% so với mức giá khác gần nhất trước đó (lần điều chỉnh trước); chưa từng đổi thì None."""
    for _, v in reversed(hist):
        if v and v != value:
            return (value - v) / v * 100
    return None


def get_market(cache_path: Path, now: datetime, stale_hours: float = 6, http=_http) -> Market:
    cache = _load(cache_path)
    latest, history = cache.get("latest", {}), cache.get("history", {})
    now_ts = now.timestamp()
    pages: dict = {}

    def http_once(url, data=None, headers=None):  # trang giá xăng chỉ tải 1 lần cho cả 2 loại
        if data is not None:
            return http(url, data, headers) if headers is not None else http(url, data)
        if url not in pages:
            try:
                pages[url] = (True, http(url))
            except Exception as e:  # noqa: BLE001
                pages[url] = (False, e)
        ok, v = pages[url]
        if not ok:
            raise v
        return v

    fetchers = {"btc": lambda: fetch_btc(http), "usdt": lambda: fetch_usdt(http),
                "usd": lambda: fetch_usd(now, http), "sjc": lambda: fetch_sjc(http),
                "ron95_3": lambda: fetch_ron95(http_once, 3),
                "ron95": lambda: fetch_ron95(http_once, 5)}
    out = []
    for key in ORDER:
        try:
            value, buy, chg = fetchers[key]()
            hist = history.setdefault(key, [])
            if chg is None:
                chg = (change_from_last_adjust(hist, value) if key in LAST_CHANGE_KEYS
                       else change_from_history(hist, now_ts, value))
            hist.append([now_ts, value])
            keep = 60 if key in LAST_CHANGE_KEYS else 3
            history[key] = [h for h in hist if now_ts - h[0] <= keep * 86400][-200:]
            latest[key] = {"value": value, "buy": buy, "change": chg, "at": now_ts}
            out.append(Price(key, value, chg, now, buy=buy))
        except Exception as e:  # noqa: BLE001 - một nguồn lỗi không ảnh hưởng nguồn khác
            log.warning("Giá %s lỗi: %s", key, type(e).__name__)
            old = latest.get(key)
            if old:
                at = datetime.fromtimestamp(old["at"], timezone.utc)
                out.append(Price(key, old["value"], old.get("change"), at, stale=True, buy=old.get("buy")))
            else:
                out.append(Price(key, None))
    for p in out:  # giá lưu quá lâu thì vẫn hiện nhưng đánh dấu cũ
        if p.value is not None and p.fetched_at and now - p.fetched_at > timedelta(hours=stale_hours):
            p.stale = True
    _save(cache_path, {"latest": latest, "history": history})
    return Market(out)


# ---------------------------------------------------------------- định dạng

def _dots(n: float) -> str:
    return f"{n:,.0f}".replace(",", ".")


def fmt_amount(key: str, v: float | None) -> str:
    """Số gọn cho ô bảng: BTC '60.477' (USD), vàng '134,9' (triệu), còn lại '26.100' (VND)."""
    if v is None:
        return "—"
    if key == "sjc":
        return f"{v / 1e6:.1f}".replace(".", ",")
    return _dots(v)


def fmt_value(p: Price) -> str:
    if p.value is None:
        return "—"
    return {"btc": "$", "sjc": ""}.get(p.key, "") + fmt_amount(p.key, p.value) + (" tr" if p.key == "sjc" else "")


def direction(p: Price) -> int:
    """1 tăng, -1 giảm, 0 đứng yên (làm tròn tới 0,1%) hoặc chưa đủ dữ liệu."""
    if p.change_pct is None or abs(p.change_pct) < 0.05:
        return 0
    return 1 if p.change_pct > 0 else -1


def fmt_change(p: Price, signed: bool = False) -> str:
    """'0,3%' (mũi tên do render vẽ) hoặc '+0,3%' khi signed; '' khi chưa có dữ liệu để so."""
    if p.change_pct is None:
        return ""
    s = f"{abs(p.change_pct):.1f}%".replace(".", ",")
    if signed and direction(p):
        s = ("+" if p.change_pct > 0 else "-") + s
    return s
