from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from einkboard import calendar_src as cs
from einkboard.config import Config

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
DAY = datetime(2026, 11, 23, tzinfo=TZ).date()


def ics(*events: str) -> str:
    body = "\n".join(events)
    return f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
X-WR-TIMEZONE:Asia/Ho_Chi_Minh
{body}
END:VCALENDAR
""".replace("\n", "\r\n")


def ev(uid, summary, start, end, extra=""):
    return f"""BEGIN:VEVENT
UID:{uid}
SUMMARY:{summary}
DTSTART{start}
DTEND{end}
{extra}END:VEVENT"""


def parse(text):
    return cs.parse_ics(text, DAY, TZ, "t", ["[Xong]"], ["(Đã xong toàn bộ)"], "[Event]")


def at(h, m=0, dd=0):
    return datetime(2026, 11, 23 + dd, h, m, tzinfo=TZ)


def test_all_day_recurring_midnight_cancelled():
    text = ics(
        ev("a", "Nộp hồ sơ BHXH", ";VALUE=DATE:20261123", ";VALUE=DATE:20261124"),
        # lặp hằng ngày từ 20/11, có ngoại lệ đổi giờ cho 23/11
        ev("r", "Đứng lên vận động", ";TZID=Asia/Ho_Chi_Minh:20261120T100000",
           ";TZID=Asia/Ho_Chi_Minh:20261120T101500", "RRULE:FREQ=DAILY\n"),
        ev("r", "Đứng lên vận động (dời)", ";TZID=Asia/Ho_Chi_Minh:20261123T110000",
           ";TZID=Asia/Ho_Chi_Minh:20261123T111500", "RECURRENCE-ID;TZID=Asia/Ho_Chi_Minh:20261123T100000\n"),
        # qua nửa đêm từ hôm qua sang hôm nay và từ hôm nay sang mai
        ev("m1", "Trực đêm", ":20261122T160000Z", ":20261122T190000Z"),  # 23:00 -> 02:00 VN
        ev("m2", "Chuyến bay đêm", ";TZID=Asia/Ho_Chi_Minh:20261123T230000",
           ";TZID=Asia/Ho_Chi_Minh:20261124T013000"),
        ev("c", "Họp đã huỷ", ";TZID=Asia/Ho_Chi_Minh:20261123T150000",
           ";TZID=Asia/Ho_Chi_Minh:20261123T160000", "STATUS:CANCELLED\n"),
        ev("y", "Hôm qua", ";TZID=Asia/Ho_Chi_Minh:20261122T090000", ";TZID=Asia/Ho_Chi_Minh:20261122T100000"),
        ev("t", "Ngày mai", ";VALUE=DATE:20261124", ";VALUE=DATE:20261125"),
    )
    got = {e.title: e for e in parse(text)}
    assert set(got) == {"Nộp hồ sơ BHXH", "Đứng lên vận động (dời)", "Trực đêm", "Chuyến bay đêm"}
    assert got["Nộp hồ sơ BHXH"].all_day
    assert got["Đứng lên vận động (dời)"].start == at(11)
    assert got["Trực đêm"].end == at(2)


def test_done_and_event_prefix_and_location():
    text = ics(
        ev("d1", "[Xong] Gửi báo cáo", ";TZID=Asia/Ho_Chi_Minh:20261123T080000", ";TZID=Asia/Ho_Chi_Minh:20261123T083000"),
        ev("d2", "Gọi khách", ";TZID=Asia/Ho_Chi_Minh:20261123T090000", ";TZID=Asia/Ho_Chi_Minh:20261123T093000",
           "DESCRIPTION:1. gọi\\n(Đã xong toàn bộ)\n"),
        ev("e", "[Event] Food fest", ";TZID=Asia/Ho_Chi_Minh:20261123T170000", ";TZID=Asia/Ho_Chi_Minh:20261123T210000",
           "LOCATION:Phố đi bộ Nguyễn Huệ\n"),
    )
    got = {e.uid.split("|")[0]: e for e in parse(text)}
    assert got["d1"].done and got["d1"].title == "Gửi báo cáo"
    assert got["d2"].done
    assert got["e"].is_event and got["e"].title == "Food fest" and got["e"].location.startswith("Phố")


def mk(uid, title, s, e, all_day=False, done=False):
    return cs.Event(uid, title, s, e, all_day, done=done)


def test_agenda_order_hide_ended_not_done():
    now = at(10)
    evs = [
        mk("1", "Sắp tới 2", at(14), at(15)),
        mk("2", "Đã qua", at(8), at(9)),  # ẩn, KHÔNG tính là xong
        mk("3", "Đang họp", at(9, 30), at(11)),
        mk("4", "Cả ngày", at(0), at(0, dd=1), all_day=True),
        mk("5", "Sắp tới 1", at(11), at(12)),
        mk("6", "Xong rồi", at(7), at(8), done=True),
    ]
    ag = cs.build_agenda(evs, now, 10)
    assert [(k, e.title) for k, e in ag.shown] == [
        ("now", "Đang họp"), ("allday", "Cả ngày"), ("next", "Sắp tới 1"), ("next", "Sắp tới 2")]
    assert ag.done_count == 1  # chỉ mục có trạng thái xong thật
    ag2 = cs.build_agenda(evs, now, 2)
    assert ag2.hidden_count == 2


def test_lookahead_two_days():
    text = ics(
        ev("t1", "Mai làm", ";TZID=Asia/Ho_Chi_Minh:20261124T090000", ";TZID=Asia/Ho_Chi_Minh:20261124T100000"),
        ev("t2", "Mốt cả ngày", ";VALUE=DATE:20261125", ";VALUE=DATE:20261126"),
        ev("t3", "Quá xa", ";TZID=Asia/Ho_Chi_Minh:20261126T090000", ";TZID=Asia/Ho_Chi_Minh:20261126T100000"),
    )
    evs = cs.parse_ics(text, DAY, TZ, "t", ["[Xong]"], [], "[Event]", days=3)
    assert {e.title for e in evs} == {"Mai làm", "Mốt cả ngày"}
    evs.append(mk("d", "Mai xong rồi", at(8, dd=1), at(9, dd=1), done=True))
    evs.append(mk("x", "Đã qua hôm nay", at(8), at(9)))
    ag = cs.build_agenda(evs, at(10), 10)
    assert ag.shown == [] and ag.done_count == 0  # việc ngày mai không lẫn vào hôm nay
    assert [e.title for e in ag.upcoming] == ["Mai làm", "Mốt cả ngày"]
    assert cs.build_agenda(evs, at(10), 10, lookahead_days=1).upcoming[0].title == "Mai làm"
    assert len(cs.build_agenda(evs, at(10), 10, lookahead_days=1).upcoming) == 1


def test_note_cleaned_from_description():
    text = ics(ev("n", "Gọi khách", ";TZID=Asia/Ho_Chi_Minh:20261123T090000", ";TZID=Asia/Ho_Chi_Minh:20261123T093000",
                  "DESCRIPTION:<b>1. Hỏi</b> giá&amp;hạn<br>2. Chốt   lịch\\n\\n(Đã xong toàn bộ)\n"))
    (e,) = parse(text)
    assert e.note == "1. Hỏi giá&hạn\n2. Chốt lịch" and e.done
    assert cs.clean_note("", ["x"]) == ""


def test_dedupe_across_calendars():
    a = mk("x|1", "Họp", at(9), at(10))
    b = mk("y|2", "họp", at(9), at(10))  # cùng tiêu đề/giờ ở lịch khác
    c = mk("x|1", "Họp (bản sao)", at(9), at(10))
    assert len(cs.dedupe([a, b, c])) == 1


@pytest.fixture
def cfg(tmp_path):
    c = Config(tz=TZ)
    c.data_dir = tmp_path
    c.calendar_sources = ["a", "b"]
    c.fetch_retries = 1
    return c


def test_one_source_fails_uses_cache_and_keeps_other(cfg):
    good = ics(ev("1", "Việc A", ";TZID=Asia/Ho_Chi_Minh:20261123T150000", ";TZID=Asia/Ho_Chi_Minh:20261123T160000"))
    other = ics(ev("2", "Việc B", ";TZID=Asia/Ho_Chi_Minh:20261123T170000", ";TZID=Asia/Ho_Chi_Minh:20261123T180000"))
    urls = {"a": "A", "b": "B"}
    first = cs.get_today(cfg, at(9), urls.get, {"A": good, "B": other}.__getitem__)
    assert {e.title for e in first.events} == {"Việc A", "Việc B"} and not first.stale

    def flaky(u):
        if u == "B":
            raise RuntimeError("mất mạng")
        return good
    second = cs.get_today(cfg, at(11), urls.get, flaky)
    assert {e.title for e in second.events} == {"Việc A", "Việc B"}
    assert second.stale and second.failed_sources == ["b"]
    assert second.fetched_at == at(9)  # thời điểm dữ liệu cũ nhất đang dùng


def test_cache_from_yesterday_not_used(cfg):
    good = ics(ev("1", "Việc A", ";TZID=Asia/Ho_Chi_Minh:20261123T150000", ";TZID=Asia/Ho_Chi_Minh:20261123T160000"))
    cs.get_today(cfg, at(9), lambda n: "U", lambda u: good)
    nxt = cs.get_today(cfg, at(9, dd=1), lambda n: "U", lambda u: (_ for _ in ()).throw(RuntimeError("x")))
    assert nxt.events == [] and not nxt.ok


def test_note_lines_repeating_title_are_dropped():
    from einkboard.calendar_src import drop_title_repeats
    title = "1. Gửi hồ sơ phòng A 2. Mang tài liệu phòng B"
    assert drop_title_repeats("1. Gửi hồ sơ phòng A\n2. Mang tài liệu phòng B", title) == ""
    assert drop_title_repeats("- gửi hồ sơ phòng a\nNhớ mang bản gốc", title) == "Nhớ mang bản gốc"
    assert drop_title_repeats("Họp lúc 9h", "Họp đối tác") == "Họp lúc 9h"
