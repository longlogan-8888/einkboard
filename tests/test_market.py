import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from einkboard import market as mk
from einkboard.calendar_src import DayCalendar
from einkboard.quota import Quota
from einkboard.render import Fonts, Status, render

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=TZ)
FONTS = Fonts("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf")

CG = json.dumps({"bitcoin": {"usd": 60461, "usd_24h_change": -1.234}}).encode()
VCB = json.dumps({"Data": [{"currencyCode": "EUR", "sell": "28951.69"},
                           {"currencyCode": "USD", "cash": "25690.00", "transfer": "25720.00",
                            "sell": "26100.00"}]}).encode()
SJC = json.dumps({"success": True, "data": [
    {"TypeName": "Vàng nhẫn SJC 99,99", "SellValue": 133000000.0, "Buy": "1", "Sell": "1"},
    {"TypeName": "Vàng SJC 1L, 10L, 1KG", "Buy": "130,400,000", "BuyValue": 130400000.0,
     "Sell": "134,900,000", "SellValue": 134900000.0}]}).encode()
P2P = {"BUY": ["26290", "26272", "26273", "26280", "26283", "26999"],   # trung vị 5 đầu = 26280
       "SELL": ["26250", "26249", "26248", "26247", "26200", "1"]}       # trung vị 5 đầu = 26248
WEBGIA = ('<tr><th><a href="x" title="Giá bán lẻ Xăng E10 RON 95 mức 3 hôm nay">Xăng E10 RON 95 mức 3</a>'
          '</th><td class="text-right">17.000</td><td class="text-right">17.500</td></tr>'
          '<tr><th><a href="x" title="Giá bán lẻ Xăng E10 RON 95 mức 5 hôm nay">Xăng E10 RON 95 mức 5</a>'
          '</th><td class="text-right">18.390</td><td class="text-right">18.750</td></tr>'
          '<tr><th><a href="x" title="Giá bán lẻ Xăng E5 RON 92 mức 2 hôm nay">Xăng E5 RON 92 mức 2</a>'
          '</th><td class="text-right">16.000</td><td class="text-right">16.300</td></tr>').encode()
GXHN = ('<tr><td> <a href="#RON95III">Xăng E10 RON 95 Mức 3</a> </td><td> 0 </td><td> -180 </td>'
        '<td class="text-right">17,000</td><td>17,500</td></tr>'
        '<tr><td> <a href="#RON95V">Xăng E10 RON 95 Mức 5</a> </td><td> 0 </td><td> -180 </td>'
        '<td class="text-right">18,390</td><td>18,750</td></tr>').encode()


def http_ok(url, data=None, headers=None):
    if "coingecko" in url:
        return CG
    if "p2p.binance" in url:
        side = json.loads(data)["tradeType"]
        return json.dumps({"data": [{"adv": {"price": p}} for p in P2P[side]]}).encode()
    if "vietcombank" in url:
        return VCB
    if "sjc" in url:
        return SJC
    if "webgia" in url:
        return WEBGIA
    raise AssertionError(url)


def test_parse_all_sources_with_buy_sell(tmp_path):
    m = mk.get_market(tmp_path / "m.json", NOW, http=http_ok)
    v = {p.key: p for p in m.prices}
    assert [p.key for p in m.prices] == ["btc", "usdt", "usd", "sjc", "ron95_3", "ron95"]
    assert v["btc"].value == 60461 and v["btc"].buy is None and round(v["btc"].change_pct, 3) == -1.234
    assert (v["usdt"].buy, v["usdt"].value) == (26248, 26280)  # mua < bán, trung vị 5 quảng cáo đầu
    assert (v["usd"].buy, v["usd"].value) == (25690, 26100)    # mua tiền mặt / bán
    assert (v["sjc"].buy, v["sjc"].value) == (130_400_000, 134_900_000)
    assert v["ron95"].value == 18390 and v["ron95"].buy is None          # mức 5 (RON 95-V)
    assert v["ron95_3"].value == 17000 and v["ron95_3"].buy is None      # mức 3 (RON 95-III)
    assert m.ok and not m.stale
    assert [mk.fmt_amount(k, v[k].value) for k in ("btc", "usdt", "sjc", "ron95")] == \
        ["60.461", "26.280", "134,9", "18.390"]
    assert mk.fmt_value(v["btc"]) == "$60.461" and mk.fmt_value(v["sjc"]) == "134,9 tr"
    assert mk.fmt_change(v["btc"], signed=True) == "-1,2%" and mk.direction(v["btc"]) == -1


def test_fuel_fallback_site_and_change_since_last_adjust(tmp_path):
    p = tmp_path / "m.json"
    mk.get_market(p, NOW - timedelta(days=9), http=http_ok)
    mk.get_market(p, NOW - timedelta(days=1), http=http_ok)  # giá chưa đổi

    def webgia_down(url, data=None, headers=None):
        if "webgia" in url:
            raise OSError("down")
        if "giaxanghomnay" in url:
            return GXHN.replace(b"18,390", b"18,210")  # kỳ mới: giảm 180 đ
        return http_ok(url, data, headers)
    v = {x.key: x for x in mk.get_market(p, NOW, http=webgia_down).prices}
    assert v["ron95"].value == 18210 and not v["ron95"].stale
    assert round(v["ron95"].change_pct, 2) == round((18210 - 18390) / 18390 * 100, 2)


def test_change_vs_yesterday_and_btc_fallback(tmp_path):
    p = tmp_path / "m.json"
    mk.get_market(p, NOW - timedelta(hours=24), http=http_ok)
    vcb2 = VCB.replace(b"26100.00", b"26361.00")  # +1%

    def http2(url, data=None, headers=None):
        if "coingecko" in url:
            raise OSError("429")
        if "api.binance" in url:
            return json.dumps({"lastPrice": "61000.5", "priceChangePercent": "0.9"}).encode()
        return vcb2 if "vietcombank" in url else http_ok(url, data, headers)
    v = {x.key: x for x in mk.get_market(p, NOW, http=http2).prices}
    assert round(v["usd"].change_pct, 2) == 1.0 and mk.direction(v["usd"]) == 1
    assert v["sjc"].change_pct == 0 and mk.direction(v["sjc"]) == 0
    assert v["btc"].value == 61000.5


def test_source_down_uses_cache_marked_stale_never_guesses(tmp_path):
    p = tmp_path / "m.json"
    mk.get_market(p, NOW - timedelta(hours=2), http=http_ok)

    def sjc_down(url, data=None, headers=None):
        if "sjc" in url:
            raise TimeoutError()
        return http_ok(url, data, headers)
    v = {x.key: x for x in mk.get_market(p, NOW, http=sjc_down).prices}
    assert v["sjc"].value == 134_900_000 and v["sjc"].buy == 130_400_000 and v["sjc"].stale
    assert not v["usd"].stale

    def all_down(url, data=None, headers=None):
        raise OSError()
    fresh = mk.get_market(tmp_path / "empty.json", NOW, http=all_down)
    assert not fresh.ok and all(x.value is None for x in fresh.prices)


def test_render_market_table(monkeypatch):
    import einkboard.render as r
    texts = []
    orig = r.ImageDraw.ImageDraw.text

    def spy(self, xy, text, *a, **k):
        texts.append(text)
        return orig(self, xy, text, *a, **k)
    monkeypatch.setattr(r.ImageDraw.ImageDraw, "text", spy)
    m = mk.Market([mk.Price("btc", 60461, -1.2, NOW), mk.Price("usdt", 26280, 0.3, NOW, buy=26248),
                   mk.Price("usd", 26100, None, NOW, buy=25690),
                   mk.Price("sjc", 134_900_000, None, NOW, buy=130_400_000), mk.Price("ron95", None)])
    img = render(Quota(False), DayCalendar([], NOW, ["a"]), Status(NOW, NOW + timedelta(hours=2)),
                 NOW, TZ, FONTS, 250, 128, market=m)
    assert img.size == (250, 128)
    assert set(c for _, c in img.getcolors(1 << 16)) <= {(255, 255, 255), (0, 0, 0), (220, 0, 0)}
    assert {"Mua vô", "Bán ra", "60.461", "-1,2%", "26.248", "26.280", "25.690", "26.100",
            "130,4", "134,9", "chưa lấy được", "Giá 10:00"} <= set(texts)
    assert not any("quota" in t.lower() for t in texts)
