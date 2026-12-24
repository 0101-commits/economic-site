"""브리핑 아침 · 점심 · 마감 넓은 그림(2:1)과 정확성 T1~T4 · D5(2026-12-11 명세 · 사용자 결정 D1~D5).

그림 글자 하한은 카톡 말풍선 폭(약 270칸) 기준으로 다시 셈한다 — 화면 글자 높이 = 원본 px × 270 ÷ 그림 폭 ≥ 9px,
그리고 시험 발송(P0) 뒤 정한 하한: 800 폭 기준 34px(띠 · 칸 이름 · 보조 줄), 큰 숫자 52px(칸이 좁으면 줄이되 하한 위).
"""
import copy
import datetime as dt
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import nyse_calendar  # noqa: E402
import send_kakao_digest as k  # noqa: E402
from alerts_v2.context import KST, Context  # noqa: E402


@pytest.fixture(scope="module")
def real_ctx():
    return Context.load(now=dt.datetime.now(KST))


# ---------- T2 미국 10년 = 발송 직전 값 + 날짜 ----------
def test_live_tnx_reaches_strip_with_its_date(real_ctx):
    """apply_live_quotes 가 심은 ^TNX 오버레이(값 · bp · 봉 날짜)가 띠로 옮겨져 브리핑이 읽는다. 날짜를 모르면 옮기지 않는다."""
    ctx = copy.copy(real_ctx)
    ctx._strip = dict(real_ctx._strip)
    ctx.data = dict(real_ctx.data)
    base = dict(ctx.strip("us10y") or {"asOf": "2026-12-08", "value": 5.01, "change": 0.0, "unit": "%"})
    ctx._strip[ctx.rid("us10y")] = dict(base, asOf="2026-12-08")
    ctx.data["_liveTiles"] = {"US10Y": {"value": 4.987, "change": -3, "asOf": None}}
    assert ctx.apply_live_tiles() == [] and ctx.strip("us10y")["asOf"] == "2026-12-08"
    ctx.data["_liveTiles"] = {"US10Y": {"value": 4.987, "change": -3, "asOf": "2026-12-09"}}
    assert ctx.apply_live_tiles() == ["us10y"]
    s = ctx.strip("us10y")
    assert s["asOf"] == "2026-12-09" and s["value"] == 4.987 and abs(s["change"] + 0.03) < 1e-9


def test_apply_live_quotes_records_tnx_bar_day(monkeypatch):
    monkeypatch.setattr(k, "_yahoo_live_quote", lambda sym: (5.0, -0.6) if sym == "^TNX" else None)
    monkeypatch.setitem(k._LIVE_DAY, "^TNX", "2026-12-09")
    d = {}
    k.apply_live_quotes(d)
    t = d["_liveTiles"]["US10Y"]
    assert t["asOf"] == "2026-12-09" and t["value"] == 5.0 and t["change"] == -3


# ---------- T3 미국 휴장 이름 ----------
def test_nyse_holiday_names():
    assert nyse_calendar.holiday_name(dt.date(2026, 11, 26)) == "추수감사절"
    assert nyse_calendar.holiday_name(dt.date(2026, 12, 25)) == "성탄절"
    assert nyse_calendar.holiday_name(dt.date(2026, 11, 27)) is None
    for y in (2025, 2026, 2027):                        # 이름 표와 휴장일 집합이 같은 규칙
        assert set(nyse_calendar.holiday_names(y)) == nyse_calendar.holidays(y)


# ---------- 넓은 그림: 크기 · 글자 하한 · 겹침 ----------
pytest.importorskip("matplotlib")
import discord_card as dc  # noqa: E402
from alerts_v2 import board, briefing, cards, compose  # noqa: E402
from alerts_v2.ledger import Ledger  # noqa: E402
from test_card_layout import problems  # noqa: E402

LINE20 = [100 + (i % 5) * 3 - i for i in range(20)]
BARS10 = [-9999, 5200, -320, 4100, -7800, -1200, 3000, -2500, -800, -9999]


def _worst_specs():
    """가장 긴 글자 — 두 자리 달 · 날(12/10 · 11/25), 휴장 칸, 큰 억 단위, 가장 긴 띠."""
    col = lambda lab, big, sub, kind="line", **kw: dict(label=lab, big=big, sub=sub,     # noqa: E731
                                                       chart={"kind": kind, "vals": BARS10 if kind == "bars" else LINE20}, **kw)
    return {
        "morning_holiday": {"strip": "아침 12/10(목) 07:30", "cols": [
            col("S&P 500", "새 값 없음", "마지막 거래 11/25", gray=True, sub_alt="11/25 마감"),
            col("외국인 12/10 확정", "−9,999억", "10일째 순매도", "bars", chg=-9999, label_alt="외국인 12/10"),
            col("원·달러 12/10", "1,333.18", "+0.41%")]},
        "morning": {"strip": "아침 12/10(목) 07:30", "cols": [
            col("S&P 500 12/10", "−12.91%", "17,046.57", chg=-12.91),
            col("외국인 12/10 확정", "−1.24조", "10일째 순매수", "bars", chg=-12400, label_alt="외국인 12/10"),
            col("원·달러 12/10", "1,333.18", "−10.41%")]},
        "close": {"strip": "마감 12/10(목) 15:30", "cols": [
            col("코스피", "+11.71%", "15,351.09", chg=11.71), col("외국인 확정", "+9,999억", "12일째 순매수", "bars", chg=1),
            col("원·달러", "1,320.53", "+0.21%")]},
        "noon_noflow": {"strip": "점심 12/10(목) 12:00", "cols": [
            col("코스피 오전", "+2.09%", "5,370.73", chg=2.09), col("코스닥", "−10.85%", "1,730.82", chg=-10.85),
            col("원·달러", "1,318.58", "+0.03%")]},
    }


def _px800(t) -> float:
    return t.get_fontsize() * cards.WIDE["dpi"] / 72 / cards.WIDE["scale"]


def test_wide_card_is_two_to_one():
    png = cards.wide_card_png(_worst_specs()["close"])
    import struct
    assert png[:4] == b"\x89PNG"
    w, h = struct.unpack(">II", png[16:24])
    assert (w, h) == (1600, 800) and cards.WIDE["dims"] == (800, 400) and w * cards.WIDE["dims"][1] == h * cards.WIDE["dims"][0]


@pytest.mark.parametrize("tag", list(_worst_specs()))
def test_wide_text_floor_overlap_and_columns(tag):
    """글자 하한(화면 높이 ≥ 9px · 800 기준 34px) · 글자 겹침 · 캔버스 이탈 0 · 칸 글자가 세로선을 넘지 않음 · 그래프가 글자 아래."""
    fig = cards.wide_fig(_worst_specs()[tag])
    try:
        assert problems(fig) == []
        texts = [t for t in fig.texts if t.get_text().strip()]
        w_img = fig.canvas.get_width_height()[0]
        for t in texts:
            src_px = t.get_fontsize() * fig.dpi / 72
            assert src_px * cards.WIDE["show"] / w_img >= 9, (t.get_text(), src_px)
            assert _px800(t) >= cards.WIDE["floor"] - 1e-6, (t.get_text(), _px800(t))
            assert "…" not in t.get_text()                     # 숫자 · 이름을 자르지 않는다
        r = fig.canvas.get_renderer()
        divs = sorted(p.get_window_extent(r).x0 for p in fig.patches)
        cols = [t for t in texts if t.get_position()[1] < 0.9]  # 띠 아래 칸 글자
        for t in cols:
            bb = t.get_window_extent(r)
            right = next((x for x in divs if x > bb.x0), w_img)
            assert bb.x1 <= right + 1, (t.get_text(), bb.x1, right)
        for ax in fig.axes:
            ab = ax.get_window_extent(r)
            above = [t.get_window_extent(r) for t in cols if ab.x0 - 1 <= t.get_window_extent(r).x0 <= ab.x1]
            assert above and all(b.y0 >= ab.y1 - 1 for b in above), tag
        big = [t for t in cols if t.get_fontweight() in ("bold", 700)]
        assert big and all(_px800(t) <= cards.WIDE["big"] + 1e-6 for t in big)
    finally:
        dc._STATE["plt"].close(fig)


def test_wide_big_number_shrinks_before_labels():
    """칸이 넘치면 큰 숫자만 줄이고(34px 위) 이름 · 보조 줄은 34px 그대로."""
    spec = {"strip": "마감 12/10(목) 15:30", "cols": [
        {"label": "코스피", "big": "+11.71% 15,351.09", "sub": "15,351.09", "chg": 1, "chart": {"kind": "line", "vals": LINE20}},
        {"label": "외국인 잠정", "big": "+1,234,567억", "sub": "12일째 순매수", "chg": 1, "chart": {"kind": "bars", "vals": BARS10}},
        {"label": "원·달러", "big": "1,333.18", "sub": "+0.21%", "chart": {"kind": "line", "vals": LINE20}}]}
    fig = cards.wide_fig(spec)
    try:
        sizes = {t.get_text(): _px800(t) for t in fig.texts}
        assert cards.WIDE["floor"] - 1e-6 <= sizes["+1,234,567억"] < cards.WIDE["big"]
        assert abs(sizes["외국인 잠정"] - cards.WIDE["label"]) < 1e-6 and abs(sizes["12일째 순매수"] - cards.WIDE["sub"]) < 1e-6
    finally:
        dc._STATE["plt"].close(fig)


# ---------- 브리핑 조립: 빈 칸 규칙 · T1 · T2 · T3 · T4 · D5 ----------
@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr(k, "_verified_investor", lambda market="KOSPI": None)
    monkeypatch.setattr(k, "kr_events", lambda day: [])


def _ev(iso, hm, name, stars=3, **kw):
    d = dt.date.fromisoformat(iso)
    return {"iso": iso, "dt": f"{d.month:02d}.{d.day:02d} {hm}", "name": name, "stars": stars, **kw}


def _ctx(real_ctx, now, events=(), strips=None, flows=None):
    c = copy.copy(real_ctx)
    c.now = now
    c.data = {**real_ctx.data, "economicCalendar": {"events": list(events)}}
    if flows is not None:
        c.data["investorTrading"] = {"daily": flows}
    c._strip = dict(real_ctx._strip)
    for t, s in (strips or {}).items():
        c._strip[c.rid(t)] = {**(c._strip.get(c.rid(t)) or {"id": c.rid(t)}), **s}
    return c


def _flows(end: dt.date, n=10, v=-4000.0):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append({"date": d.isoformat(), "foreign": v, "inst": 1500.0, "retail": -2500.0})
        d -= dt.timedelta(days=1)
    return out[::-1]


def _check_text(kak):
    assert len(kak["rows"]) <= 4 and all(board.row_ok(a, b) for a, b in kak["rows"]), kak["rows"]
    assert compose.width(kak["title"]) <= board.TITLE_W and compose.width(kak["desc"]) <= board.DESC_W, kak
    for s in [kak["title"], kak["desc"]] + [f"{a} {b}" for a, b in kak["rows"]]:
        assert not compose.has_relative_time(s) and "0건" not in s and "일정 없음" not in s, s


MORNING = dt.datetime(2026, 12, 10, 7, 30, tzinfo=KST)
KR_STRIPS = {"kospi": {"value": 5351.09, "changePct": 1.71, "asOf": "2026-12-10"},
             "kosdaq": {"value": 733.78, "changePct": 1.26, "asOf": "2026-12-10"},
             "usdkrw": {"value": 1320.53, "changePct": 0.21, "asOf": "2026-12-10"}}
US_STRIPS = {"sp500": {"value": 7258.07, "changePct": 0.02, "asOf": "2026-12-09"},
             "nasdaq": {"value": 24063.1, "changePct": 0.18, "asOf": "2026-12-09"},
             "us10y": {"value": 5.01, "change": 0.0, "asOf": "2026-12-08", "unit": "%"},
             "usdkrw": {"value": 1317.57, "changePct": -0.04, "asOf": "2026-12-10"}}


def test_morning_rows_tags_and_correction(real_ctx, tmp_path):
    """아침: 행 = 나스닥 · 미국 10년(12/8 값 — S&P 12/9 와 다름) · 기관 · 개인. T4 = 04:06 알림 4.00% vs 지금 칸 4.25% → 정정."""
    ev = _ev("2026-12-10", "04:00", "미국 FOMC 회의", act="4.25%", fore="4.25%", prev="4.25%")
    nxt = _ev("2026-12-10", "15:20", "선물·옵션 동시만기", stars=2)
    ctx = _ctx(real_ctx, MORNING, [ev, nxt], US_STRIPS, _flows(dt.date(2026, 12, 9)))
    led = Ledger(day=MORNING.date(), root=str(tmp_path))
    led.append({"key": "E2:calendar:new:2026-12-10:미국 FOMC 회의", "event": "E2", "target": "calendar", "dir": "new",
                "level": "alarm", "value": "4.00%", "asOf": "2026-12-10:미국 FOMC 회의", "title": "미국 FOMC 회의 4.00% · 예상 밑돎",
                "ts": "2026-12-10T04:06:37+09:00", "sent": {}})
    kak = briefing.build("morning", ctx, led, None)["kakao"]
    rows = dict(kak["rows"])
    assert rows["미국 10년"].endswith("(12/8 값)") and "(" not in rows["나스닥"], rows
    assert set(rows) == {"나스닥", "미국 10년", "기관", "개인"}
    assert kak["title"].startswith("정정: ") and "4.25%" in kak["title"] and "예상대로" in kak["title"]
    assert kak["desc"] == "04:06 알림 4.00%는 틀린 값"
    labels = [c["label"] for c in kak["spec"]["cols"]]
    assert labels == ["S&P 500 12/9", "외국인 12/9 확정", "원·달러"], labels
    _check_text(kak)
    ctx2 = _ctx(real_ctx, MORNING, [dict(ev, act="4.00%"), nxt], US_STRIPS, _flows(dt.date(2026, 12, 9)))
    kak2 = briefing.build("morning", ctx2, led, None)["kakao"]
    assert kak2["title"] == "04:06 미국 FOMC 회의 4.00% 알림" and kak2["desc"] == "오늘 15:20 선물·옵션 동시만기"
    ctx3 = _ctx(real_ctx, MORNING, [nxt], {**US_STRIPS, "us10y": dict(US_STRIPS["us10y"], asOf="2026-12-09")},
                _flows(dt.date(2026, 12, 9)))
    assert "(" not in dict(briefing.build("morning", ctx3, led, None)["kakao"]["rows"])["미국 10년"]   # 날짜 같으면 꼬리표 없음


def test_us_holiday_morning_is_gray_and_not_repeated(real_ctx, tmp_path):
    """T3: 11/27(금) 아침 — S&P 기준일 11/25 = 11/26 아침에 보낸 날짜. 「휴장」 회색 · 마지막 거래 11/25, 같은 숫자 행 없음."""
    now = dt.datetime(2026, 11, 27, 7, 30, tzinfo=KST)
    st = {"sp500": {"value": 6900.0, "changePct": -0.3, "asOf": "2026-11-25"},
          "nasdaq": {"value": 23000.0, "changePct": -0.5, "asOf": "2026-11-25"}}
    ctx = _ctx(real_ctx, now, [], st, _flows(dt.date(2026, 11, 26)))
    out = briefing.build("morning", ctx, Ledger(day=now.date(), root=str(tmp_path)), None)
    kak = out["kakao"]
    p_title, p_body = out["push"]                                  # 폰 알림 · 원장 제목도 휴장(2026-12-11 사용자 결정)
    assert p_title == "아침 브리핑 · 미국 휴장" and out["title"] == "아침 · 미국 휴장"
    assert "−0.3%" not in p_title + p_body and p_body.endswith("마지막 거래 11/25")
    hero = kak["spec"]["cols"][0]
    assert hero["gray"] and hero["big"] == "휴장" and hero["sub"] == "마지막 거래 11/25"
    assert kak["title"] == "미국 휴장(추수감사절)" and kak["us"]["name"] == "추수감사절"
    assert not any(lab in ("나스닥", "미국 10년") for lab, _ in kak["rows"])
    for d in (dt.date(2026, 11, 30), dt.date(2026, 12, 7)):        # 월요일 = 금요일 값이 새 값 → 휴장 아님
        assert board.us_closed(dt.datetime.combine(d, dt.time(7, 30), KST), d - dt.timedelta(days=3)) is None
    assert board.us_closed(now, dt.date(2026, 11, 26)) is None


def test_noon_close_flows_t1_and_missing(real_ctx, tmp_path, monkeypatch):
    """T1: 교차검증 실패(verified False)여도 값을 싣는다(「외국인 잠정」). 수급이 아예 없을 때만 가운데 칸 = 코스닥, 행 「수급 집계 중」."""
    now = dt.datetime(2026, 12, 10, 16, 30, tzinfo=KST)
    ctx = _ctx(real_ctx, now, [_ev("2026-12-10", "22:30", "미국 CPI (전월비)")], KR_STRIPS, _flows(dt.date(2026, 12, 9)))
    led = Ledger(day=now.date(), root=str(tmp_path))
    inv = {"date": "2026-12-10", "foreign": -4552.0, "inst": 2052.0, "retail": -6957.0, "confirmed": False,
           "verified": False, "note": "검증 안 됨", "reason": "잠정"}
    monkeypatch.setattr(k, "_verified_investor", lambda market="KOSPI": inv)
    kak = briefing.build("close", ctx, led, None)["kakao"]
    mid = kak["spec"]["cols"][1]
    assert mid["label"] == "외국인 잠정" and mid["big"] == "−4,552억" and mid["sub"].endswith("일째 순매도")
    assert dict(kak["rows"]) == {"코스닥": dict(kak["rows"])["코스닥"], "기관": "+2,052억", "개인": "−6,957억"}
    assert kak["title"] == "오늘 22:30 미국 CPI" and kak["desc"] == ""        # 알림 · 안내 0건 → 설명 빈칸(「0건」 안 씀)
    _check_text(kak)
    monkeypatch.setattr(k, "_verified_investor", lambda market="KOSPI": None)
    for slot, at in (("close", now), ("noon", now.replace(hour=12, minute=0))):
        c = copy.copy(ctx)
        c.now = at
        kak = briefing.build(slot, c, led, None)["kakao"]
        assert kak["spec"]["cols"][1]["label"] == "코스닥" and ("수급", "집계 중") in kak["rows"]
        assert not any(lab in ("기관", "개인", "코스닥") for lab, _ in kak["rows"]) and not kak["flow"]
        _check_text(kak)


def test_morning_without_flows_moves_nasdaq_into_picture(real_ctx, tmp_path):
    """아침 수급 없음(확정 행이 7일 안에 없음) → 가운데 칸 = 나스닥, 행 = 미국 10년 + 「수급 집계 중」(나스닥 행은 그림과 겹쳐 뺀다)."""
    ctx = _ctx(real_ctx, MORNING, [], US_STRIPS, [])
    kak = briefing.build("morning", ctx, Ledger(day=MORNING.date(), root=str(tmp_path)), None)["kakao"]
    assert [c["label"] for c in kak["spec"]["cols"]][:2] == ["S&P 500 12/9", "나스닥 12/9"] and not kak["flow"]
    labs = [lab for lab, _ in kak["rows"]]
    assert ("수급", "집계 중") in kak["rows"] and "나스닥" not in labs and "미국 10년" in labs
    assert not any(lab in ("기관", "개인") for lab in labs)
    assert kak["title"] == "" and kak["desc"] == ""                  # 알림 · 일정 · 안내 0 → 빈칸(「일정 없음」 · 「0건」 안 씀)
    _check_text(kak)


def test_noon_alert_title_and_notice_desc(real_ctx, tmp_path, monkeypatch):
    """제목 = 경보 · 주의 첫 건(경보 먼저), 설명 = 다음 일정. 마감 안내는 다음 일정 뒤 순서."""
    now = dt.datetime(2026, 12, 10, 12, 0, tzinfo=KST)
    ctx = _ctx(real_ctx, now, [_ev("2026-12-10", "15:20", "선물·옵션 동시만기", stars=2)], KR_STRIPS,
               _flows(dt.date(2026, 12, 9)))
    led = Ledger(day=now.date(), root=str(tmp_path))
    for key, lv, ts, title in (("A1:kosdaq:up:2026-12-10", "alert", "09:09", "코스닥 +3.0% · 1,730"),
                               ("A1:kospi:up:2026-12-10", "alarm", "09:04", "코스피 +3.1% · 5,400")):
        led.append({"key": key, "event": "A1", "target": key.split(":")[1], "dir": "up", "level": lv, "value": 1,
                    "asOf": "2026-12-10", "title": title, "ts": f"2026-12-10T{ts}:00+09:00", "sent": {}})
    kak = briefing.build("noon", ctx, led, None)["kakao"]
    assert kak["title"] == "09:04 코스피 +3.1% 알림" and kak["desc"] == "오늘 15:20 선물·옵션 동시만기"
    assert kak["spec"]["strip"] == "점심 12/10(목) 12:00" and kak["spec"]["cols"][0]["label"] == "코스피 오전"


def test_next_event_d5_window_and_stars(real_ctx):
    """D5: ★★ 이상 · 지금 뒤 · 7일 창 · 오늘 아니면 날짜(카톡 글은 「내일」도 날짜), 7일 안에 없으면 빈칸."""
    now = dt.datetime(2026, 11, 23, 16, 30, tzinfo=KST)
    evs = [_ev("2026-11-23", "15:00", "지난 일정"), _ev("2026-11-24", "08:00", "★ 하나", stars=1),
           _ev("2026-11-25", "22:30", "미국 GDP (속보치)", stars=2), _ev("2026-11-26", "21:30", "미국 CPI", stars=3)]
    ctx = _ctx(real_ctx, now, evs)
    assert briefing._next_event("close", ctx, absolute=True) == "11/25(수) 22:30 미국 GDP (속보치)"
    ctx = _ctx(real_ctx, now, [_ev("2026-11-24", "21:30", "미국 소매판매", stars=2)])
    assert briefing._next_event("close", ctx) == "내일 21:30 미국 소매판매"
    assert briefing._next_event("close", ctx, absolute=True) == "11/24(화) 21:30 미국 소매판매"
    assert briefing._next_event("close", _ctx(real_ctx, now, [_ev("2026-12-01", "22:00", "8일 뒤")])) == ""
    assert briefing._next_event("close", _ctx(real_ctx, now, [_ev("2026-11-30", "22:00", "7일 뒤")])).startswith("11/30(월)")
    assert briefing._next_event("evening", _ctx(real_ctx, now, evs)) == "11/26(목) 21:30 미국 CPI"   # 저녁 · 미국 · 주간은 종전(★★★)


def test_image_failure_falls_back_to_rows(real_ctx, tmp_path, monkeypatch):
    """그림 실패 → 주인공 + 행 다섯(기획서 A안 모양) — 그림 칸이 행으로 내려가 숫자를 잃지 않는다."""
    monkeypatch.setattr(cards, "wide_card_png", lambda spec: (_ for _ in ()).throw(RuntimeError("폰트 없음")))
    ctx = _ctx(real_ctx, MORNING, [_ev("2026-12-10", "15:20", "선물·옵션 동시만기", stars=2)], US_STRIPS,
               _flows(dt.date(2026, 12, 9)))
    kak = briefing.build("morning", ctx, Ledger(day=MORNING.date(), root=str(tmp_path)), None)["kakao"]
    assert kak["png"] is None and kak["title"].startswith("S&P 500") and "+0.02%" in kak["title"]
    labs = [a for a, _ in kak["rows"]]
    assert labs[:2] == ["외국인", "원·달러"] and len(kak["rows"]) == 5 and all(board.row_ok(a, b) for a, b in kak["rows"])
    assert kak["desc"] == "오늘 15:20 선물·옵션 동시만기"


def test_kakao_sends_wide_dims(real_ctx, tmp_path, monkeypatch):
    """카톡 = kakao 칸(제목 · 설명 · 행 · 넓은 그림 dims 800×400). 원장 title · 폰 알림은 종전 그대로."""
    from alerts_v2 import deliver
    sent = {}
    monkeypatch.setattr(deliver, "_kakao_session", lambda log: {"token": "t", "uuids": None})
    monkeypatch.setattr(k, "send_card", lambda tok, title, cap, **kw: sent.update(title=title, cap=cap, **kw) or True)
    ctx = _ctx(real_ctx, MORNING, [_ev("2026-12-10", "15:20", "선물·옵션 동시만기", stars=2)], US_STRIPS,
               _flows(dt.date(2026, 12, 9)))
    out = briefing.build("morning", ctx, Ledger(day=MORNING.date(), root=str(tmp_path)), None)
    assert briefing._kakao(out, "morning", log=lambda *a: None)
    assert sent["dims"] == (800, 400) and sent["png"] == out["kakao"]["png"] and sent["title"] == out["kakao"]["title"]
    assert len(sent["items"]) == len(out["kakao"]["rows"]) and out["title"].startswith("아침 · S&P 500")
    assert out["push"][0].startswith("아침 브리핑")
