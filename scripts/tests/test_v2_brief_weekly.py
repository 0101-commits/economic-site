"""주간 브리핑(토 09:00) 개편 — 2026-12-12 기획 판 2 「ecom 주간 브리핑 개편 기획」 권고안(D1 3안 · D2~D5 · D7).

W1 중복 발송 방지 마커(메모 모드 주간도 마커) · W2 날짜 기준 주간 등락 · W3 이번 주 정정 · W4 건수 · AI 문장 없음,
3안 그림(무광 3D 요일 블록, 800 기준 34px 하한 · 겹침 0 · 「…」 없음), 앱 색 = tokens.css, 카톡 행 = 다음 주 ★★ 이상 ≤4.
"""
import copy
import datetime as dt
import os
import re
import struct
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

pytest.importorskip("matplotlib")
import discord_card as dc  # noqa: E402
import send_kakao_digest as k  # noqa: E402
from alerts_v2 import board, briefing, cards, compose, run, weekly  # noqa: E402
from alerts_v2.context import KST, Context  # noqa: E402
from alerts_v2.ledger import Ledger  # noqa: E402
from test_card_layout import problems  # noqa: E402

D = dt.date
SAT = dt.datetime(2026, 12, 12, 9, 0, tzinfo=KST)       # 12/7(월)~12/11(금) 주
THX = dt.datetime(2026, 11, 28, 9, 0, tzinfo=KST)       # 11/23(월)~11/27(금) 주 — 11/26 미국 추수감사절


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr(k, "kr_events", lambda day: [])


@pytest.fixture(scope="module")
def real_ctx():
    return Context.load(now=SAT)


# ---------- W2 날짜 기준 주간 등락 ----------
class _Fake:
    def __init__(self, series=None, strips=None):
        self._s, self._t = series or {}, strips or {}

    def series(self, target, n=400):
        return list(self._s.get(target, []))[-n:]

    def strip(self, target):
        return self._t.get(target)


def _rows(*pairs):
    return [{"date": d, "close": c} for d, c in pairs]


def test_week_span_is_monday_to_last_friday():
    for now in (SAT, SAT.replace(day=11, hour=21), SAT.replace(day=13), SAT.replace(day=14, hour=8)):
        assert weekly.week_span(now) == (D(2026, 12, 7), D(2026, 12, 11)), now


def test_week_change_uses_last_week_close_through_holiday():
    """11/28 S&P 500: 지난주 금요일(11/21) 종가 → 이번 주 금요일(11/27) 종가 = +5.60%.
    종전(마지막 종가 6개의 처음 → 끝)은 휴장 하나 때문에 지난주 목요일(11/20)을 기준으로 잡았다."""
    s = _rows(("2026-11-20", 6650.0), ("2026-11-21", 6600.0), ("2026-11-24", 6700.0), ("2026-11-25", 6800.0),
              ("2026-11-27", 6969.6))
    wk = weekly.week_change(_Fake({"sp500": s}), "sp500", D(2026, 11, 23), D(2026, 11, 27))
    assert wk["base"] == D(2026, 11, 21) and wk["last"] == D(2026, 11, 27)
    assert abs(wk["chg"] - 5.6) < 1e-9
    assert set(wk["days"]) == {D(2026, 11, 24), D(2026, 11, 25), D(2026, 11, 27)}      # 11/26 은 휴장 — 칸 없음
    assert abs(wk["days"][D(2026, 11, 27)] - (6969.6 / 6800 - 1) * 100) < 1e-9          # 휴장 다음 날 = 직전 거래일 대비
    old = (s[-1]["close"] / s[-6 if len(s) >= 6 else 0]["close"] - 1) * 100
    assert abs(old - wk["chg"]) > 0.5                                                   # 옛 계산과 다르다는 것 자체가 W2


def test_week_change_appends_or_replaces_with_strip():
    """토 09:00 에 일봉이 금요일 종가를 아직 못 받았으면 띠 값(asOf = 금요일)을 붙이고, 같은 날이면 띠 값으로 바꾼다."""
    s = _rows(("2026-12-04", 100.0), ("2026-12-07", 101.0), ("2026-12-10", 102.0))
    wk = weekly.week_change(_Fake({"x": s}, {"x": {"value": 99.0, "asOf": "2026-12-11"}}), "x", D(2026, 12, 7), D(2026, 12, 11))
    assert wk["last"] == D(2026, 12, 11) and abs(wk["chg"] + 1.0) < 1e-9
    wk = weekly.week_change(_Fake({"x": s}, {"x": {"value": 103.0, "asOf": "2026-12-10"}}), "x", D(2026, 12, 7), D(2026, 12, 11))
    assert wk["last"] == D(2026, 12, 10) and abs(wk["chg"] - 3.0) < 1e-9
    wk = weekly.week_change(_Fake({"x": s}, {"x": {"value": 50.0, "asOf": "2026-12-12"}}), "x", D(2026, 12, 7), D(2026, 12, 11))
    assert wk["last"] == D(2026, 12, 10)                                                 # 주 밖 띠 값은 안 쓴다
    assert weekly.week_change(_Fake({"x": s[1:]}), "x", D(2026, 12, 7), D(2026, 12, 11)) is None   # 지난주 값 없음
    assert weekly.week_change(_Fake({"x": s[:1]}), "x", D(2026, 12, 7), D(2026, 12, 11)) is None   # 이번 주 값 없음


# ---------- 3안 그림 ----------
def _days(vals, closed=()):
    out = []
    for i, v in enumerate(vals):
        if v is None:
            out.append({"wd": "월화수목금"[i], "v": None, "txt": "휴장" if i in closed else "—"})
        else:
            out.append({"wd": "월화수목금"[i], "v": v, "txt": weekly._sg(v, 1, "")})
    return out


def _row(name, chg, vals, closed=()):
    return {"name": name, "big": weekly._sg(chg), "chg": chg, "days": _days(vals, closed)}


def _specs():
    bar = lambda title, vals, closed=(): {"title": title, "days": _days(vals, closed)}   # noqa: E731
    tbl = lambda *chg: [{"name": n, "close": "" if c is None else "24,888.18", "big": "휴장" if c is None else weekly._sg(c), "chg": c}   # noqa: E731
                        for (_t, n), c in zip(weekly.TABLE, chg)]
    dec = [("목 17일", ["ECB 2.75%, 0.25%p 인상"]), ("금 18일", ["일본은행 1.50%, 0.25%p 인상"])]
    nxt = [("수 23일", ["22:30 미국 GDP, PCE"]), ("금 25일", ["한국, 미국 휴장"])]
    full = [{"title": "지난주 발표", "rows": dec}, {"title": "다음 주", "rows": nxt * 2}]
    head = "주간 12/14(월)~12/18(금)"
    return {
        "normal": {"head": head, "tails": [], "table": tbl(1.7, 5.52, 3.33, 5.51, 11.2, 1.37, -4.99), "sections": full,
                   "bars": [bar("코스피 요일별", [1.3, -2.4, 0.0, 2.3, -0.1]), bar("외국인 5일 −5.39조", [-9626, -28033, -9316, -4259, -2675])]},
        "holiday": {"head": head, "tails": ["한국 3거래일, 미국 4거래일", "한국 3일, 미국 4일", "휴장 포함"], "table": tbl(0.94, 9.81, 5.6, 6.68, 9.25, -0.13, -1.07),
                    "bars": [bar("코스피 요일별", [1.5, None, None, 0.3, -0.5], (1, 2)), bar("외국인 3일 +12.34조", [5, None, None, 6, 7], (1, 2))],
                    "sections": full},
        "kr_closed_no_events": {"head": head, "tails": ["한국 0거래일"], "table": tbl(None, 0.0, -0.42, 1.0, 2.0, 0.1, 0.2), "bars": [], "sections": []},
        "long_line": {"head": head, "tails": [], "table": tbl(1, 1, 1, 1, 1, 1, 1), "bars": [],
                      "sections": [{"title": "다음 주", "rows": [("월 30일", ["22:30 미국 비농업 고용, 실업률, 시간당 임금, 무역수지", "22:30 미국 비농업 고용"])]}]},
    }


def _px800(t) -> float:
    return t.get_fontsize() * cards.WIDE["dpi"] / 72 / cards.WIDE["scale"]


def _all_texts(fig):
    return [t for t in list(fig.texts) + [t for ax in fig.axes for t in ax.texts] if t.get_text().strip()]


def _pret_dir():
    fp = os.path.expanduser(os.environ.get("PRET_FONT_PATH", "").strip())
    return fp if fp and os.path.isdir(fp) and any(n.lower().startswith("pretendard") for n in os.listdir(fp)) else ""


@pytest.fixture(params=["noto", "pretendard"])
def font(request, monkeypatch):
    """두 글꼴 모두 — CI 에서 Pretendard 를 못 받으면 Noto 로 그린다(cards.pret_font). 글자 폭이 달라도 하한 · 겹침은 같아야 한다."""
    if request.param == "noto":
        monkeypatch.setitem(cards._PRET, "name", None)
    else:
        if not _pret_dir():
            pytest.skip("PRET_FONT_PATH 없음 — Pretendard 경우는 CI(briefing.yml 캐시)에서 돈다")
        monkeypatch.delitem(cards._PRET, "name", raising=False)
        assert cards.pret_font()
    return request.param


@pytest.mark.parametrize("tag", list(_specs()))
def test_weekly_card_floor_overlap_no_ellipsis(tag, font):
    spec = _specs()[tag]
    fig = cards.weekly_fig(spec)
    try:
        assert problems(fig) == []
        texts = _all_texts(fig)
        r = fig.canvas.get_renderer()
        for t in texts:
            assert _px800(t) >= cards.WEEK["floor"] - 1e-6, (t.get_text(), _px800(t))
            assert "…" not in t.get_text(), t.get_text()
            box = t.get_window_extent(r)                          # 칸 밖으로 나가는 글자 0(11/28 한국은행 줄)
            assert box.x0 >= 0 and box.x1 <= fig.bbox.width and box.y0 >= 0 and box.y1 <= fig.bbox.height, t.get_text()
        shown = {t.get_text() for t in texts}
        assert all(x["name"] in shown and x["big"] in shown for x in spec["table"])
        for sec in spec["sections"]:
            assert sec["title"] in shown and all(d in shown and any(c in shown for c in cs) for d, cs in sec["rows"])
        if spec["tails"]:                                         # 휴장이 낀 시장은 머리 오른쪽에 거래일 수
            assert any(x in shown for x in spec["tails"]), shown
    finally:
        dc._STATE["plt"].close(fig)


def test_weekly_card_three_to_four_png():
    png = cards.weekly_card_png(_specs()["normal"])
    w, h = struct.unpack(">II", png[16:24])
    assert png[:4] == b"\x89PNG" and (w, h) == (1600, 2134) and cards.WEEK["dims"] == (800, 1067)


def test_weekly_card_colors_and_closed_days():
    assert cards.week_fill_color(0.0) == cards.APP["flat"] and cards.week_text_color(0.0) == cards.APP["ink-1"]
    assert cards.week_fill_color(1.2) == cards.APP["up-fill"] and cards.week_text_color(-1.2) == cards.APP["down"]
    fig = cards.weekly_fig(_specs()["holiday"])
    try:
        assert sum(t.get_text() == "휴장" for t in _all_texts(fig)) == 4
    finally:
        dc._STATE["plt"].close(fig)


def test_release_lines_decision_needs_official_value(real_ctx):
    """금리 결정은 공식 원천(actSrc)이 채운 값만 — 2026-12-18 일본은행 1.23%(결정 전 값)이 다시 실리지 않는다."""
    ev = lambda name, iso, act, prev, **kw: {"name": name, "iso": iso, "act": act, "prev": prev, "stars": 3, **kw}   # noqa: E731
    from check_releases import DECISION_NAMES
    ecb = next(n for n in DECISION_NAMES if "ECB" in n)
    boj = next(n for n in DECISION_NAMES if "일본은행" in n)
    ctx = _ctx(real_ctx, SAT, [ev(ecb, "2026-12-10", "2.75%", "2.50%", actSrc="공식"), ev(boj, "2026-12-11", "1.23%", "1.23%"),
                               ev("미국 CPI", "2026-12-08", "-0.1%", "+0.4%", fore="-0.1%")])
    got = weekly.release_lines(ctx, D(2026, 12, 7), D(2026, 12, 11))
    assert [c[0] for _d, c in got] == ["ECB 2.75%, 0.25%p 인상", "미국 CPI −0.1%, 예상 −0.1%"], got


def test_next_lines_merge_same_time_and_holidays():
    nxt = [(D(2026, 12, 23), "22:30", "미국 GDP", 3), (D(2026, 12, 23), "22:30", "미국 PCE", 3)]
    assert weekly.next_lines(nxt, D(2026, 12, 18)) == [(D(2026, 12, 23), ["22:30 미국 GDP, PCE"]), (D(2026, 12, 25), ["한국, 미국 휴장"])]


def test_app_colors_equal_tokens_css():
    """D7 — 그림 색 = 앱 밝은 화면 토큰(app/src/styles/tokens.css 첫 블록). 한쪽만 바꾸면 여기서 걸린다."""
    css = open(os.path.join(ROOT, "app", "src", "styles", "tokens.css"), encoding="utf-8").read()
    light = css[:css.index("}")]
    tok = {m[1]: m[2].upper() for m in re.finditer(r"--c-([\w-]+):\s*(#[0-9A-Fa-f]{6})\s*;", light)}
    for key, hexc in cards.APP.items():
        assert tok.get(key) == hexc.upper(), (key, hexc, tok.get(key))


# ---------- 이번 주 사건 · 정정 · 다음 주 일정 ----------
def _r(event, target, title, ts, level="alarm", sent=None, asOf=None, chg=None, **kw):
    return {"event": event, "target": target, "title": title, "ts": ts, "level": level, "asOf": asOf or ts[:10],
            "sent": {"push": 1} if sent is None else sent, "chg": chg, **kw}


def test_events_group_multi_day_sidecar_and_drop_undelivered():
    rows = [
        _r("A5", "kospi", "코스피 매도 사이드카 발동", "2026-11-23T10:01:00+09:00", sent={"push": 1, "story": "s1"}),
        _r("A1", "kospi", "코스피 −3.4% · 3,900.12", "2026-11-23T10:00:00+09:00", sent={"push": 1, "story": "s1"}, chg=-3.4),
        _r("A5", "kospi", "코스피 매도 사이드카 발동", "2026-11-24T09:20:00+09:00", sent={"folded": 1, "story": "s2"}),
        _r("A5", "kospi", "코스피 매수 사이드카 발동", "2026-11-25T09:05:00+09:00", sent={"push": 1, "story": "s3"}),
        _r("A5", "kospi", "코스피 사이드카 해제", "2026-11-25T09:10:00+09:00"),
        _r("A5", "kosdaq", "코스닥 매도 사이드카 발동", "2026-11-23T10:02:00+09:00"),       # 코스닥 = 경보 아님(11/20 결정)
        _r("A1", "sox", "필라 반도체 −4.1%", "2026-11-25T06:00:00+09:00", sent={}, chg=-4.1),   # 아무에게도 안 감
        _r("A1", "nasdaq", "나스닥 −3.0% · 21,000.10", "2026-11-26T06:00:00+09:00", asOf="2026-11-25", chg=-3.0),
        _r("A1", "sp500", "S&P 500 −2.1% · 6,600.00", "2026-11-26T06:00:00+09:00", level="alert", asOf="2026-11-25",
           chg=-2.1, sent={"folded": 1, "story": "us1"}),
        _r("E1", "calendar", "미국 GDP 예고", "2026-11-25T08:00:00+09:00"),
        _r("E2", "calendar", "미국 GDP +3.4% · 예상대로", "2026-11-25T22:31:00+09:00", asOf="2026-11-25:미국 GDP (속보치)"),
        _r("U1", "005930", "삼성전자 60,000원 넘음", "2026-11-24T10:00:00+09:00", level="alert", cond="c1"),
    ]
    evs = weekly.events(rows, set())
    assert evs[0] == "코스피 사이드카 3번, 11/23~25", evs
    joined = " / ".join(evs)
    assert "코스닥" not in joined and "필라" not in joined and "삼성" not in joined and "예고" not in joined
    assert "−3.4%" not in joined                                      # 사이드카 이야기의 급변은 사이드카 줄에 든다
    assert evs[1] == "11/25 나스닥 −3.0%" and evs[2] == "11/25 미국 GDP +3.4%, 예상대로", evs
    assert evs[3] == "11/25 S&P 500 −2.1%"                            # 주의는 경보 뒤
    fixed = {("2026-11-25", "미국 GDP (속보치)")}
    assert all("GDP" not in e for e in weekly.events(rows, fixed))   # 정정된 발표 알림은 굵은 줄에서 뺀다


def test_events_single_day_and_circuit_first():
    rows = [_r("A5", "kospi", "코스피 매도 사이드카 발동", "2026-12-11T13:44:00+09:00", sent={"push": 1, "story": "a"}),
            _r("A1", "nasdaq", "나스닥 −3.0% · 23,337.88", "2026-12-11T06:00:00+09:00", asOf="2026-12-10", chg=-3.0)]
    assert weekly.events(rows, set()) == ["12/11 코스피 매도 사이드카", "12/10 나스닥 −3.0%"]
    rows.append(_r("A5", "kospi", "코스피 서킷브레이커 1단계 발동", "2026-12-09T14:00:00+09:00", sent={"push": 1, "story": "b"}))
    assert weekly.events(rows, set())[0] == "12/9 코스피 서킷브레이커 1단계"


def test_next_lines_keep_big_event_over_small():
    """넘칠 때 ★★★ 가 잘리지 않는다(설 연휴 주: 휴장 둘 + ★★ 둘 + 금요일 ★★★)."""
    nxt = [(D(2027, 2, 10), "22:30", "가", 2), (D(2027, 2, 11), "22:30", "나", 2), (D(2027, 2, 12), "22:30", "미국 CPI", 3)]
    rows = weekly.next_lines(nxt, D(2027, 2, 5), 4)
    assert len(rows) <= 4 and rows[-1] == (D(2027, 2, 12), ["22:30 미국 CPI"]) and rows == sorted(rows)


def test_correction_lines_and_kakao_text_no_counts():
    fixes = [{"key": ("2026-12-10", "미국 FOMC 회의"), "name": "미국 FOMC 회의", "old": "4.00%", "new": "4.25%"}]
    lines = weekly.correction_lines(fixes)
    assert lines[0] == "정정: 미국 FOMC 4.25%, 4.00% 아님" and lines[-1] == "정정: FOMC 4.25%"
    evs = ["12/11 코스피 매도 사이드카", "12/10 나스닥 −3.0%"]
    nxt = [(D(2026, 12, 16), "04:00", "미국 FOMC", 3)]
    title, desc = weekly.kakao_text(evs, lines, nxt)
    assert title == "12/16(수) 04:00 미국 FOMC" and desc == "정정: 미국 FOMC 4.25%, 4.00% 아님"
    assert compose.width(title) <= board.TITLE_W and compose.width(desc) <= board.DESC_W
    assert weekly.kakao_text(evs, [], nxt)[1] == evs[0]
    assert weekly.kakao_text(evs, [], []) == (evs[0], evs[1])                 # 다음 주 ★★★ 없음 → 가장 큰 사건
    assert weekly.kakao_text([], [], []) == ("", "")
    for s in (title, desc):
        assert "건" not in s and not compose.has_relative_time(s)


def _ev(iso, hm, name, stars):
    d = dt.date.fromisoformat(iso)
    return {"iso": iso, "dt": f"{d.month:02d}.{d.day:02d} {hm}", "name": name, "stars": stars}


NEXT = [_ev("2026-12-14", "08:00", "한국 수출입 (확정)", 2), _ev("2026-12-15", "22:30", "미국 PPI (전월비)", 2),
        _ev("2026-12-16", "08:00", "한국 고용", 2), _ev("2026-12-16", "22:30", "미국 소매판매 (전월비)", 3),
        _ev("2026-12-17", "04:00", "미국 FOMC 회의", 3), _ev("2026-12-18", "12:00", "일본은행 금리 결정", 2),
        _ev("2026-12-15", "09:00", "★ 하나", 1), _ev("2026-12-21", "22:30", "다다음 주", 3),
        _ev("2026-12-11", "22:30", "이번 주", 3)]


def _ctx(real_ctx, now, events=(), flows=None, series=None, strips=None):
    c = copy.copy(real_ctx)
    c.now = now
    c.data = {**real_ctx.data, "economicCalendar": {"events": list(events)}}
    if flows is not None:
        c.data["investorTrading"] = {"daily": flows}
    c._strip = dict(real_ctx._strip)
    for t, s in (strips or {}).items():
        c._strip[c.rid(t)] = s
    if series is not None:
        c.series = lambda t, n=400: list(series.get(t, []))[-n:]
    return c


def test_next_week_star3_first_then_by_date(real_ctx):
    """D5: ★★★ 전부 먼저, 남는 자리는 ★★ 날짜순(≤4) — 보이는 차례는 날짜순. 다음 주 월~금 밖은 뺀다."""
    nxt = weekly.next_week(_ctx(real_ctx, SAT, NEXT), D(2026, 12, 11))
    assert [(e[0].day, e[2], e[3]) for e in nxt] == [(14, compose.short_event("한국 수출입 (확정)"), 2), (15, "미국 PPI", 2),
                                                     (16, "미국 소매판매", 3), (17, compose.short_event("미국 FOMC 회의"), 3)], nxt
    rows = [weekly.event_row(e) for e in nxt]
    assert rows[1] == ("12/15화", "22:30 미국 PPI") and all(board.row_ok(a, b) and len(a) <= 6 for a, b in rows)


# ---------- 조립(briefing.build("weekly")) ----------
def _series():
    def s(*vals, start=D(2026, 12, 1)):
        out, d = [], start
        for v in vals:
            while d.weekday() >= 5:
                d += dt.timedelta(days=1)
            out.append({"date": d.isoformat(), "close": v})
            d += dt.timedelta(days=1)
        return out
    return {"kospi": s(4100, 4120, 4150, 4140, 4130, 4080, 4060, 3940, 4000.07),        # 12/4 4,140 → 12/11 −3.38%
            "sp500": s(7400, 7420, 7450, 7430, 7470, 7490, 7430, 7210, 7195.21),        # 12/4 7,430 → 12/11 −3.16%
            "nasdaq": s(24000, 24100, 24200, 24150, 24300, 24400, 24200, 23470, 23600),
            "usdkrw": s(1400, 1401, 1402, 1403, 1405, 1410, 1412, 1420, 1418)}


def _flows(end=D(2026, 12, 11), n=10, v=-6000.0):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append({"date": d.isoformat(), "foreign": v, "inst": 1500.0, "retail": 4500.0})
        d -= dt.timedelta(days=1)
    return out[::-1]


def _check(out):
    kak = out["kakao"]
    assert len(out["title"]) <= compose.BRIEF_TITLE_MAX and len(out["lines"]) == 3
    assert "건" not in out["title"] and "AI" not in " ".join(out["lines"])
    for s in [out["title"], kak["title"], kak["desc"]] + list(out["lines"]) + [f"{a} {b}" for a, b in kak["rows"]]:
        assert not compose.has_relative_time(s) and "건" not in s, s
    assert compose.width(kak["title"]) <= board.TITLE_W and compose.width(kak["desc"]) <= board.DESC_W
    assert len(kak["rows"]) <= weekly.ROWS_MAX and all(board.row_ok(a, b) for a, b in kak["rows"])
    assert kak["dims"] == cards.WEEK["dims"]
    assert compose.width(out["push"][0]) <= 18 and compose.width(out["push"][1]) <= 20


def test_build_weekly_rows_are_next_week_events(real_ctx, tmp_path):
    ctx = _ctx(real_ctx, SAT, NEXT, _flows(), _series(), strips={"kospi": None, "sp500": None})
    led = Ledger(day=SAT.date(), root=str(tmp_path))
    led.append({"key": "A5:kospi:down:2026-12-11", "event": "A5", "target": "kospi", "dir": "down", "level": "alarm",
                "asOf": "2026-12-11", "title": "코스피 매도 사이드카 발동", "ts": "2026-12-11T13:44:00+09:00",
                "sent": {"push": 1}})
    out = briefing.build("weekly", ctx, led, None)
    kak = out["kakao"]
    assert out["title"] == "12/12(토) 주간 · 코스피 −3.4% · S&P 500 −3.2%", out["title"]
    assert kak["title"].startswith("12/16(수)") and kak["desc"] == "12/11 코스피 매도 사이드카" and kak["png"][:4] == b"\x89PNG"
    assert kak["rows"] == [] and out["push"][0] == "주간 코스피 −3.4%"          # 그림에 다 있어 행은 없음
    assert [a for a, _ in out["items"]] == ["12/14월", "12/15화", "12/16수", "12/17목"]
    assert out["lines"] == ["12/11 코스피 매도 사이드카", "외국인 −3.00조 · 10일째 순매도", "12/14(월) 08:00 " + compose.short_event("한국 수출입 (확정)")], out["lines"]
    assert out["spec"]["head"] == "주간 12/7(월)~12/11(금)" and out["spec"]["tails"] == []
    _check(out)


def test_build_weekly_without_next_events_uses_numbers(real_ctx, tmp_path):
    """다음 주 ★★ 이상 일정이 없으면 행 = 나스닥 · 원달러 주간 + 기관 · 개인 주간 합(「일정 없음」이라고 쓰지 않는다)."""
    ctx = _ctx(real_ctx, SAT, [], _flows(), _series(), strips={"kospi": None, "sp500": None, "nasdaq": None, "usdkrw": None})
    out = briefing.build("weekly", ctx, Ledger(day=SAT.date(), root=str(tmp_path)), None)
    rows = dict(out["items"])
    assert list(rows) == ["나스닥", "원·달러", "기관", "개인"], rows
    assert rows["기관"] == "주간 +7,500억" and rows["나스닥"].startswith("주간 −")
    assert out["kakao"]["title"] == "" and "일정 없음" not in " ".join(out["lines"])
    _check(out)


def test_build_weekly_no_flows_says_counting(real_ctx, tmp_path):
    ctx = _ctx(real_ctx, SAT, NEXT, [], _series(), strips={"kospi": None, "sp500": None})
    out = briefing.build("weekly", ctx, Ledger(day=SAT.date(), root=str(tmp_path)), None)
    assert [b["title"] for b in out["spec"]["bars"]] == ["코스피 요일별"] and out["lines"][1] == "외국인 집계 중"
    _check(out)


def test_build_weekly_image_failure_keeps_numbers(real_ctx, tmp_path, monkeypatch):
    monkeypatch.setattr(cards, "weekly_card_png", lambda spec: (_ for _ in ()).throw(RuntimeError("폰트 없음")))
    ctx = _ctx(real_ctx, SAT, NEXT, _flows(), _series(), strips={"kospi": None, "sp500": None, "usdkrw": None})
    kak = briefing.build("weekly", ctx, Ledger(day=SAT.date(), root=str(tmp_path)), None)["kakao"]
    assert kak["png"] is None and kak["title"].startswith("코스피 주간 −")
    labs = [a for a, _ in kak["rows"]]
    assert labs[:3] == ["S&P", "외국인", "원·달러"] and len(kak["rows"]) == 5 and all(board.row_ok(a, b) for a, b in kak["rows"])


# ---------- W1 중복 발송 방지 마커 ----------
