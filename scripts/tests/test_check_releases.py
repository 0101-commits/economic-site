"""A3 releases-calendar 회귀 테스트 (오프라인).

발표 시각 가드(release_due) · 일정표 이름 → 지표 잎 연결 · FRED release_id 표 · 연준 FOMC 일정(KST 변환) ·
act 백필의 기준기간 가드 · slot_line_ok 의 일정표 대조.
실행: python -m pytest scripts/tests/test_check_releases.py
"""
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import ai_briefing as ab  # noqa: E402
import check_releases as cr  # noqa: E402
import fetch_data as fd  # noqa: E402

KST = timezone(timedelta(hours=9))
ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def _json(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return json.load(f)


def _fix(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


def at(d, h, m=0):
    return datetime(2026, 10, d, h, m, tzinfo=KST)


# ── 1. 발표 시각 가드 ──────────────────────────────────────────────────────────
IP = {"iso": "2026-10-02", "dt": "10.02 22:15", "cc": "US", "name": "X", "stars": 3, "act": "+0.4%", "fore": "+0.1%"}


def _sent(ev, now):
    return [e["name"] for e, _ in cr.collect({"economicCalendar": {"events": [ev]}}, ev["iso"], now)]


def test_release_not_sent_before_its_time_2026_10_02_repro():
    # 실측: 일정 22:15 인 결과 알림이 같은 날 00:11 에 나갔다(act 는 발표일 00시부터 직전 관측치로 채워진다)
    assert _sent(IP, at(2, 0, 11)) == []
    assert _sent(IP, at(2, 22, 14)) == []
    assert _sent(IP, at(2, 22, 15)) == ["X"] and _sent(IP, at(2, 22, 16)) == ["X"]


def test_time_approx_waits_30_more_minutes_and_missing_time_waits_for_9am():
    ev = dict(IP, iso="2026-10-22", dt="10.22 09:00", timeApprox=True)
    assert not cr.release_due(ev, at(22, 9, 29)) and cr.release_due(ev, at(22, 9, 30))
    assert cr.release_due(dict(ev, timeApprox=False), at(22, 9, 0))
    nt = dict(IP, iso="2026-10-22", dt="")
    assert not cr.release_due(nt, at(22, 8, 59)) and cr.release_due(nt, at(22, 9, 0))
    assert not cr.release_due(dict(IP, iso="2026-10-03"), at(2, 23, 0))          # 다음 날 일정
    assert cr.release_due(IP, datetime(2026, 10, 2, 22, 16))                     # naive 는 KST 로
    assert cr.release_due(IP, datetime(2026, 10, 2, 13, 16, tzinfo=timezone.utc))
    assert not cr.release_due({"iso": "garbage", "dt": ""}, at(2, 23))           # 못 읽으면 보내지 않는다
    assert cr.release_due({"iso": "2026-10-02T21:30:00+09:00"}, at(2, 21, 31))   # iso 에 시각이 있으면 그것


# ── 2. FRED release_id 표 · 시각 변환 ──────────────────────────────────────────
def test_fred_release_table_matches_the_measured_ids():
    # 2026-10-05 FRED 사이트로 실측: 10 CPI · 50 Employment Situation · 9 Retail · 53 GDP · 54 Personal Income and
    # Outlays · 46 PPI · 13 G.17 · 27 New Residential Construction. 옛 표의 11(=ECI)·14(=G.19)·15(=G.5)·18(=H.15)·151 은 틀렸다.
    t = fd.FRED_KEY_RELEASES
    assert {k: v[1] for k, v in t.items()} == {
        10: "미국 CPI (전월비)", 50: "미국 비농업고용(NFP)", 9: "미국 소매판매", 53: "미국 GDP", 54: "미국 PCE 물가지수",
        46: "미국 PPI", 13: "미국 산업생산", 27: "미국 주택착공 (Housing Starts)"}
    assert not {11, 14, 15, 18, 151} & set(t)


def test_us_et_to_kst_follows_daylight_saving():
    f = fd._us_et_kst
    assert f(date(2026, 10, 2), "08:30") == (date(2026, 10, 2), "21:30")          # EDT
    assert f(date(2026, 11, 6), "08:30") == (date(2026, 11, 6), "22:30")          # EST (11/1 종료)
    assert f(date(2026, 11, 17), "09:15") == (date(2026, 11, 17), "23:15")
    assert f(date(2026, 10, 28), "14:00") == (date(2026, 10, 29), "03:00")        # FOMC — 다음 날 새벽
    assert f(date(2026, 12, 9), "14:00") == (date(2026, 12, 10), "04:00")
    assert not fd._us_dst(date(2026, 3, 7)) and fd._us_dst(date(2026, 3, 8))
    assert fd._us_dst(date(2026, 10, 31)) and not fd._us_dst(date(2026, 11, 1))


def test_fred_events_carry_kst_time_by_release(monkeypatch):
    monkeypatch.setattr(fd, "FRED_API_KEY", "x")
    monkeypatch.setattr(fd, "log", lambda *a, **k: None)
    monkeypatch.setattr(fd, "fetch_fred_release_dates",
                        lambda rid, **k: {50: [{"date": "2026-10-02"}, {"date": "2026-11-06"}], 13: [{"date": "2026-11-17"}]}.get(rid))
    # 지금을 고정한다 — FRED 가 비운 달은 공식 일정표(2027~)가 채우므로 실제 날짜로 돌리면 줄 수가 달라진다
    ev = {(e["name"], e["iso"]): e for e in fd.fetch_economic_calendar(now=fd.datetime(2026, 10, 1, 9, tzinfo=fd.KST))["events"]}
    assert ev[("미국 비농업고용(NFP)", "2026-10-02")]["dt"] == "10.02 21:30"          # NFP 는 10/2(첫 금요일) — 10/30 은 ECI(release 11)였다
    assert ev[("미국 비농업고용(NFP)", "2026-11-06")]["dt"] == "11.06 22:30"          # 서머타임 종료 뒤 1시간 늦다
    assert ev[("미국 산업생산", "2026-11-17")]["dt"] == "11.17 23:15" and len(ev) == 3


def test_fomc_page_parser_gives_kst_dates_and_keeps_us_date():
    ev = fd._parse_fomc(_fix("fomc_calendars.html"))
    assert [e["usDate"] for e in ev] == ["2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29",
                                         "2026-09-16", "2026-10-28", "2026-12-09",
                                         "2027-01-27", "2027-03-17", "2027-04-28"]
    by = {e["usDate"]: e for e in ev}
    assert (by["2026-10-28"]["iso"], by["2026-10-28"]["dt"]) == ("2026-10-29", "10.29 03:00")
    assert (by["2026-12-09"]["iso"], by["2026-12-09"]["dt"]) == ("2026-12-10", "12.10 04:00")
    assert by["2026-03-18"]["dt"] == "03.19 03:00"                                # 3/8 서머타임 시작 뒤
    assert all(e["name"] == "미국 FOMC 회의" and e["cc"] == "US" and e["stars"] == 3 for e in ev)
    assert fd._parse_fomc("<html>no sections</html>") == []
    two = ('<h4><a id="1">2030 FOMC Meetings</a></h4><div class="fomc-meeting__month"><strong>Oct/Nov</strong></div>'
           '<div class="fomc-meeting__date">31-1</div>')
    assert [e["usDate"] for e in fd._parse_fomc(two)] == ["2030-11-01"]            # 달을 넘으면 뒤 달


# ── 3. 일정표 이름 → 지표 잎 ──────────────────────────────────────────────────
# 짝이 되는 잎이 없어 비워 둔 일정 — 2026-11-04 부터 없다(산업활동동향 = 전산업생산 ip_all_kr, 고용동향 = 취업자 employed_kr).
UNPAIRED = set()


def test_every_calendar_name_is_mapped_or_explicitly_unpaired():
    names = {e["name"] for fx, fn in (("bok_mpc_2026.html", fd._parse_bok_mpc), ("ecb_mgcgc.html", fd._parse_ecb_mpm),
                                      ("boj_mpmsche.html", fd._parse_boj_mpm), ("fomc_calendars.html", fd._parse_fomc),
                                      ("kostat_newspln_all.html", fd._parse_kostat_plan)) for e in fn(_fix(fx))}
    assert len(names) == 7, names                                                  # 이름이 늘면 짝을 다시 따져라
    assert {n for n in names if n not in fd.CALENDAR_INDICATOR_MAP} == UNPAIRED
    assert {"한국 소비자물가동향", "한국은행 금통위 (통화정책방향)", "ECB 통화정책 결정",
            "일본은행(BOJ) 금융정책결정회합", "미국 FOMC 회의"} <= set(fd.CALENDAR_INDICATOR_MAP)
    assert set(fd.CAL_DECISION_NAMES) <= set(fd.CALENDAR_INDICATOR_MAP)


def test_mapped_leaves_exist_in_registry_and_economic_indicators():
    reg = {r.get("dataPath") for r in _json("bundles", "registry.json")["rows"]}
    data = _json("data.json")
    for name, (path, fmt, _lower) in fd.CALENDAR_INDICATOR_MAP.items():
        node = fd._get_by_path(data, path)
        assert isinstance(node, dict) and node.get("history"), (name, path)       # 잎이 있고 history 가 있다
        if path.startswith("economicIndicators.") and path not in fd.CAL_ONLY_LEAVES:   # 일정 칸 전용 잎은 화면 카드가 없다
            assert path in reg, (name, path)                                       # 지표 레지스트리에도 있다


# ── 4. 백필 — 기준기간·결정 당월 가드 ──────────────────────────────────────────
def _months(start_y, start_m, n, f):
    out, y, m = {}, start_y, start_m
    for i in range(n):
        out[f"{y}{m:02d}"] = f(i)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _ev(name, iso, **kw):
    return dict({"name": name, "iso": iso, "dt": iso[5:7] + "." + iso[8:] + " 08:00", "act": "", "prev": "", "fore": "",
                 "beat": None}, **kw)


def test_backfill_uses_only_the_reference_month_for_korean_cpi(monkeypatch):
    monkeypatch.setattr(fd, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: datetime(2026, 10, 5, tzinfo=KST))}))
    hist = _months(2025, 8, 14, lambda i: 100.0 + i)                               # 202508 ~ 202609
    ev = _ev("한국 소비자물가동향", "2026-10-02", refPeriod="2026-09")
    fd.backfill_calendar_actuals([ev], {"economicIndicators": {"kr": {"cpi_kr": {"history": hist}}}})
    assert ev["act"] == "+11.9%" and ev["prev"] == "+12.0%"                         # 202609 vs 202509 (전년동월비)
    old = dict(hist)
    del old["202609"]                                                              # 9월분이 아직 안 들어왔다
    ev2 = _ev("한국 소비자물가동향", "2026-10-02", refPeriod="2026-09")
    fd.backfill_calendar_actuals([ev2], {"economicIndicators": {"kr": {"cpi_kr": {"history": old}}}})
    assert ev2["act"] == ""                                                        # 8월분을 9월 실적으로 찍지 않는다


def test_backfill_never_fills_policy_decisions_from_history(monkeypatch):
    """결정 일정은 지표 이력으로 채우지 않는다 — 공식 원천(나스닥 · 한국은행 일별)이 채울 때까지 빈칸(2026-12-12).
    종전 규칙(결정 당월 관측이 있으면 채움)은 결정 전 금리를 통과시켰다: 12/10 04:06 FOMC 행 act 4.00%(DFEDTARU 12/9) →
    「미국 FOMC 회의 4.00% · 예상 밑돎」 경보(실제 4.25% = 예상). 같은 길로 ECB 12/17 = 2.50%(예상 2.75%) · BOJ 12/18 = 1.23%
    (콜금리 월평균, 예상 1.50%)가 채워질 참이었다."""
    monkeypatch.setattr(fd, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: datetime(2026, 10, 23, tzinfo=KST))}))
    name = "한국은행 금통위 (통화정책방향)"
    data = {"economicIndicators": {"kr": {"base_rate_kr": {"history": {"202608": 3.0, "202609": 3.0}}}}}
    ev = _ev(name, "2026-10-22")
    fd.backfill_calendar_actuals([ev], data)
    assert ev["act"] == ""                                                         # 9월 금리를 10/22 결정으로 보이지 않는다
    data["economicIndicators"]["kr"]["base_rate_kr"]["history"]["202610"] = 2.75
    ev = _ev(name, "2026-10-22")
    fd.backfill_calendar_actuals([ev], data)
    assert ev["act"] == "" and ev["beat"] is None                                  # 결정 달 관측이 있어도 이력으로는 안 채운다


def _at_now(monkeypatch, now):
    monkeypatch.setattr(fd, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: now)}))


def test_backfill_fomc_ecb_boj_stay_empty_until_official_value(monkeypatch):
    """12/10 FOMC 재현 + 다음 주 ECB · BOJ — 발표 시각이 지나도 이력의 결정 전 금리를 실제 값으로 쓰지 않는다."""
    daily = lambda last, n=10: {(date(2026, 12, 9) - timedelta(days=i)).isoformat(): last for i in range(n)}   # noqa: E731
    data = {"economicIndicators": {
        "us": {"ff_target": {"history": daily(4.0)}},                              # 04:06 시점 DFEDTARU = 12/9 4.00(결정 전)
        "eu": {"base_rate_eu": {"history": dict(daily(2.5), **{"2026-12-17": 2.5})}},   # 예금금리는 결정 다음 주에 바뀐다
        "jp": {"base_rate_jp": {"history": {"2026-11-01": 1.228, "2026-12-01": 1.228}}}}}   # 콜금리 월평균
    fomc = _ev("미국 FOMC 회의", "2026-12-10", dt="12.10 04:00", fore="4.25%", prev="4.00%")
    _at_now(monkeypatch, datetime(2026, 12, 10, 4, 6, tzinfo=KST))
    fd.backfill_calendar_actuals([fomc], data)
    assert fomc["act"] == "" and fomc["beat"] is None
    data["economicIndicators"]["us"]["ff_target"]["history"]["2026-12-10"] = 4.0   # 같은 날 관측이어도 결정 전 값일 수 있다
    fd.backfill_calendar_actuals([fomc], data)
    assert fomc["act"] == ""
    ecb = _ev("ECB 통화정책 결정", "2026-12-17", dt="12.17 22:15", fore="2.75%", prev="2.50%")
    _at_now(monkeypatch, datetime(2026, 12, 17, 22, 20, tzinfo=KST))
    fd.backfill_calendar_actuals([ecb], data)
    boj = _ev("일본은행(BOJ) 금융정책결정회합", "2026-12-18", dt="12.18 12:00", fore="1.50%", prev="1.25%", timeApprox=True)
    _at_now(monkeypatch, datetime(2026, 12, 18, 13, 0, tzinfo=KST))
    fd.backfill_calendar_actuals([boj], data)
    assert (ecb["act"], boj["act"]) == ("", "")


def test_backfill_carry_keeps_only_official_decision_values(monkeypatch):
    """14일 창 밖 회차 잇기 — 결정 일정은 공식 원천(actSrc)이 채운 값만 잇는다(옛 런이 이력으로 채운 값은 되살리지 않는다)."""
    _at_now(monkeypatch, datetime(2026, 12, 12, 9, 0, tzinfo=KST))
    name = "미국 FOMC 회의"
    prev = [_ev(name, "2026-10-29", act="4.00%", prev="4.25%"),
            _ev(name, "2026-09-17", act="4.25%", prev="4.50%", actSrc="나스닥 경제 일정")]
    evs = [_ev(name, "2026-10-29"), _ev(name, "2026-09-17")]
    fd.backfill_calendar_actuals(evs, {"economicIndicators": {}}, prev)
    assert [e["act"] for e in evs] == ["", "4.25%"]


def test_recheck_beats_after_official_value_overwrites_act():
    """나스닥이 act 를 덮으면 beat 도 다시 센다 — 12/10 FOMC 는 act 4.25% = 예상 4.25% 인데 beat −1 이 남아 있었다."""
    evs = [_ev("미국 FOMC 회의", "2026-12-10", act="4.25%", fore="4.25%", beat=-1, actSrc="나스닥 경제 일정"),
           _ev("미국 CPI (전월비)", "2026-12-10", act="+0.4%", fore="+0.2%", beat=None, actSrc="나스닥 경제 일정"),
           _ev("미국 비농업고용(NFP)", "2026-12-05", act="+120K", fore="+118K", beat=1, actSrc="나스닥 경제 일정"),
           _ev("미국 PPI", "2026-12-10", act="+0.3%", fore="+0.1%", beat=None)]          # 이력으로 채운 행은 백필이 센 그대로
    assert fd.recheck_calendar_beats(evs) == 3
    assert [e["beat"] for e in evs] == [0, -1, 0, None]


def test_releases_collect_waits_for_official_decision_value():
    """옛 경로(check_releases.collect)도 결정 일정은 공식 원천 값만 판정한다."""
    ev = {"iso": "2026-12-10", "dt": "12.10 04:00", "name": "미국 FOMC 회의", "stars": 3, "act": "4.00%", "fore": "4.25%"}
    data = {"economicCalendar": {"events": [ev]}}
    now = datetime(2026, 12, 10, 4, 6, tzinfo=KST)
    assert cr.act_ready(ev) is False and cr.collect(data, now=now) == []
    ev["actSrc"] = "나스닥 경제 일정"
    assert cr.act_ready(ev) is True and [e["name"] for e, _ in cr.collect(data, now=now)] == ["미국 FOMC 회의"]
    assert cr.act_ready({"name": "미국 CPI (전월비)", "act": "+0.3%"}) is True             # 결정 일정이 아니면 그대로
    assert cr.act_ready({"name": "미국 FOMC 회의", "act": "", "actSrc": "나스닥 경제 일정"}) is False
    assert cr.DECISION_NAMES is fd.CAL_DECISION_NAMES                               # 이름 목록은 한 곳


def test_confirmed_needs_official_source_and_two_looks():
    src = "나스닥 경제 일정"
    cpi = {"name": "미국 CPI (전월비)", "act": "+0.3%", "prev": "+0.2%", "fore": "+0.2%"}
    assert cr.act_confirmed(cpi) is False                                            # FRED 이력이 채운 값 — 화면용
    assert cr.act_confirmed({**cpi, "actSrc": src, "actN": 1}) is False
    assert cr.act_confirmed({**cpi, "actSrc": src, "actN": 2}) is True
    assert cr.act_confirmed({"name": "한국 고용동향", "act": "+1.0%"}) is True        # 나스닥에 없는 일정 — 통계청 이력이 공식 값
    fomc = {"name": "미국 FOMC 회의", "act": "4.00%", "prev": "4.00%", "fore": "4.25%", "actSrc": src}
    assert [cr.act_confirmed({**fomc, "actN": n}) for n in (2, 3, 4)] == [False, False, True]


def test_backfill_never_copies_prev_into_fore(monkeypatch):
    # 컨센서스가 없는 일정에 직전 값을 fore 로 복사하고 beat 도 그걸로 셌다 — 「예측」이 거짓(2026-10-12 점검, 4건 전부 fore = prev).
    # 세 갈래(전년비 · 증감 · 수준) 모두. 원천이 준 fore 가 있으면 beat 는 그것으로 센다.
    monkeypatch.setattr(fd, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: datetime(2026, 10, 5, tzinfo=KST))}))
    hist = _months(2025, 8, 14, lambda i: 100.0 + i)
    data = {"economicIndicators": {"kr": {"cpi_kr": {"history": hist}},
                                   "us": {"nfp_us": {"history": {"2026-07-01": 100.0, "2026-08-01": 133.0, "2026-09-01": 29.0}}}}}
    evs = [_ev("한국 소비자물가동향", "2026-10-02", refPeriod="2026-09"), _ev("미국 비농업고용(NFP)", "2026-10-02")]
    fd.backfill_calendar_actuals(evs, data)
    assert [(e["act"] != "", e["prev"] != "", e["fore"], e["beat"]) for e in evs] == [(True, True, "", None)] * 2
    ev = _ev("미국 비농업고용(NFP)", "2026-10-02", fore="-50K")
    fd.backfill_calendar_actuals([ev], data)
    assert ev["act"] == "-104K" and ev["fore"] == "-50K" and ev["beat"] == -1


def test_backfill_fills_only_recent_events(monkeypatch):
    # 달력 창은 62일로 넓어졌지만 실적은 최근 14일 발표만 — '발표일 이하 최신 관측' 규칙이 넓은 창에서
    # 8/13 회차(7월분)에 8월분을 물리고 9/11 회차(8월분)를 비웠다(2026-10-09 실측).
    monkeypatch.setattr(fd, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: datetime(2026, 10, 9, tzinfo=KST))}))
    data = {"economicIndicators": {"us": {"nfp_us": {"history": {"2026-07-01": 100.0, "2026-08-01": 133.0, "2026-09-01": 29.0}}}}}
    evs = [_ev("미국 비농업고용(NFP)", d) for d in ("2026-08-13", "2026-09-24", "2026-10-02")]
    fd.backfill_calendar_actuals(evs, data)
    assert [e["act"] for e in evs[:2]] == ["", ""]                                  # 직전 값이 없으면 14일보다 오래된 회차는 비워 둔다
    assert evs[2]["act"] == "-104K"                                                 # 최근 회차는 종전대로(전월 대비 증감)


def test_backfill_carries_old_events_from_previous_run(monkeypatch):
    # FRED 일정은 매 런 act "" 로 새로 만든다 — 14일 창을 벗어난 회차는 직전 data.json 의 같은 (iso, 이름) 행 값을 잇는다.
    monkeypatch.setattr(fd, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: datetime(2026, 10, 9, tzinfo=KST))}))
    data = {"economicIndicators": {"us": {"nfp_us": {"history": {"2026-07-01": 100.0, "2026-08-01": 133.0, "2026-09-01": 29.0}}}}}
    nfp = "미국 비농업고용(NFP)"
    prev = [_ev(nfp, "2026-09-24", act="+33K", prev="+10K", fore="+20K", beat=1),   # 그 회차가 창 안일 때 채운 값
            _ev(nfp, "2026-08-13"),                                                # 직전에도 비었던 회차
            _ev("미국 CPI (전월비)", "2026-09-24", act="+0.4%")]                     # 이름이 다르면 잇지 않는다
    evs = [_ev(nfp, d) for d in ("2026-08-13", "2026-09-24", "2026-10-02")]
    fd.backfill_calendar_actuals(evs, data, prev)
    # fore · beat 는 잇지 않는다 — 직전 런이 직전 값을 예측으로 복사해 둔 것이라 진짜 예측이 아니다(2026-10-12)
    assert {k: evs[1][k] for k in ("act", "prev", "fore", "beat")} == {"act": "+33K", "prev": "+10K", "fore": "", "beat": None}
    assert evs[0]["act"] == ""
    assert evs[2]["act"] == "-104K"                                                 # 창 안은 직전 값이 아니라 다시 센다
    # 원천이 이번에 진짜 예측을 줬으면 이은 실적으로 beat 를 다시 센다(증감 K 는 허용차 5)
    more = [_ev(nfp, "2026-09-24", fore="+20K"), _ev(nfp, "2026-09-24", fore="+30K"), _ev("미국 CPI (전월비)", "2026-09-24", fore="+0.2%")]
    prev[2] = _ev("미국 CPI (전월비)", "2026-09-24", act="+0.4%", prev="+0.1%")
    fd.backfill_calendar_actuals(more, data, prev)
    assert [(e["act"], e["beat"]) for e in more] == [("+33K", 1), ("+33K", 0), ("+0.4%", -1)]   # CPI 는 낮을수록 좋음


def test_briefing_snapshot_carries_today_and_real_dates(monkeypatch):
    # 홈 브리핑이 「내일 발표되는 미국 CPI」(실제 모레 10/14)라고 썼다 — 오늘 날짜 · 요일, 일정의 실제 날짜, 지수 기준일을 싣는다
    class D(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 10, 12, 11, 7, tzinfo=KST)
    monkeypatch.setattr(ab, "datetime", D)
    d = {"indices": {"KOSPI": {"price": 6479.88, "change": -2.82, "as_of": "2026-10-12"},
                     "SP500": {"price": 7811.54, "change": 0.59, "srcAt": "2026-10-10T05:00:00+09:00"}},   # 뉴욕 10/9(금) 16:00
         "history": {"indices": {"KOSPI": [{"date": "2026-10-12", "close": 6479.88}],
                                 "SP500": [{"date": "2026-10-08", "close": 7765.36}, {"date": "2026-10-09", "close": 7811.54}]}},
         "economicCalendar": {"events": [
             {"iso": "2026-10-14", "dt": "10.14 21:30", "name": "미국 CPI (전월비)", "stars": 3, "act": ""},
             {"iso": "2026-10-20", "dt": "10.20 08:00", "name": "먼 일정", "stars": 3, "act": ""}]}}
    snap = ab.build_snapshot(d)
    assert snap["오늘"] == "2026-10-12(월)" and snap["작성시각"].startswith("11:07 KST")
    assert snap["upcoming"] == ["10/14(수) 21:30 미국 CPI (전월비)"]
    assert snap["S&P500"]["기준일"] == "10/9(금)" and snap["KOSPI"]["기준일"] == "10/12(월)"
    assert snap["NASDAQ"] is None                                                # 없는 지수는 그대로 비운다
    prompt = ab._llm_prompt(snap)
    assert "'내일'·'모레'" in prompt and "내일 확인" not in prompt and "10/14(수)" in prompt
    assert "M월 D일" not in prompt                                               # 날짜 꼴은 자료(「10/14(수)」) 하나로
    assert "주요 일정: 10/14(수) 21:30 미국 CPI (전월비)" in ab.rule_based_lines(snap)[2]


def test_briefing_lines_checked_and_fall_back_to_rule(monkeypatch, tmp_path):
    # 프롬프트의 「내일 · 모레」 금지는 말뿐이었다 — 알림 한 문장(slot_line_ok)과 같은 금지어 · 일정표 대조로 출력도 검사하고,
    # 걸리면 규칙 요약으로 내려간다(2026-10-12 「내일 발표되는 미국 CPI」, 실제 10/14)
    class D(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 10, 12, 11, 7, tzinfo=KST)
    monkeypatch.setattr(ab, "datetime", D)
    cal = {"events": [{"iso": "2026-10-14", "dt": "10.14 21:30", "name": "미국 CPI (전월비)", "stars": 3, "act": ""}]}
    ok = ["코스피가 외국인 매도로 2.8% 내렸다(11:07 기준)", "원·달러는 1,336원으로 내렸다",
          "10/14(수) 21:30 발표되는 미국 CPI 를 확인할 것"]
    assert ab.brief_lines_ok(ok, cal)
    assert not ab.brief_lines_ok(ok[:2] + ["내일 발표되는 미국 CPI 를 확인할 것"], cal)          # 상대 날짜
    assert not ab.brief_lines_ok(ok[:2] + ["10/13(화) 발표되는 미국 CPI 를 확인할 것"], cal)      # 일정표와 다른 날
    assert not ab.brief_lines_ok(ok[:2] + ["지금이 매수 기회다"], cal)                           # 권유
    # 한 줄에 날짜가 여럿(「오늘」 · 지수 기준일 + 일정 날짜)이면 그 지표 일정이 있는 날이 하나라도 있으면 통과 — 날마다
    # 따지면 프롬프트가 요구한 멀쩡한 줄도 버려 AI 요약을 자주 잃었다(2026-10-12 재검토). 틀린 날만 있으면 거부.
    mixed = ["오늘 코스피가 2.8% 급락했다. 10/14(수) 미국 CPI 발표를 지켜볼 일이다.",
             "S&P500은 10/9(금) 0.6% 올랐고 10/14(수) 미국 CPI 발표가 다음 변수다."]
    for line in mixed + ["10/14(수) 21:30 미국 CPI 발표가 금리 기대를 가를 것이다."]:
        assert ab.brief_lines_ok([line], cal), line
    assert not any(ab.slot_line_ok(line, cal) for line in mixed)          # 알림 한 문장(slot_line_ok)은 종전대로 날마다 따진다
    assert not ab.brief_lines_ok(["10/13(화) 미국 CPI 발표를 지켜볼 일이다."], cal)
    assert not ab.brief_lines_ok(["10/14(수) 미국 CPI 가 발표됐다 — 예상보다 높았다."], cal)    # 맞은 날이지만 시제가 틀림
    # 2026-10-14 근거 대조(C3) 뒤로는 문장 단위로 버린다 — 걸린 문장만 빼고 2문장 이상 남으면 AI 요약, 그 아래면 규칙 요약.
    # 근거 = [1] 코스피 · [2] 원/달러 · [3] 일정(미국 CPI). 문장 끝 근거 번호가 없으면 그것만으로 버린다.
    path = tmp_path / "data.json"
    path.write_text(json.dumps({"economicCalendar": cal, "indices": {"KOSPI": {"price": 6479.88, "change": -2.82}},
                                "fx": {"USDKRW": {"rate": 1336.2, "change": -0.3}}}), encoding="utf-8")
    monkeypatch.setattr(ab, "DATA_FILE", str(path))
    monkeypatch.setattr(ab, "try_openai", lambda snap, sources=(): None)
    cited = [ok[0] + " [1]", ok[1] + " [2]", ok[2] + " [3]"]
    bad = "내일 발표되는 미국 CPI 를 확인할 것 [3]"
    monkeypatch.setattr(ab, "try_gemini", lambda snap, sources=(): [cited[0], bad, ok[1]])      # 남는 문장 1
    ab.main()
    got = json.loads(path.read_text(encoding="utf-8"))["aiBriefing"]
    assert got["source"] == "rule" and got["dropped"] == 2
    monkeypatch.setattr(ab, "try_gemini", lambda snap, sources=(): cited[:2] + [bad])
    ab.main()
    got = json.loads(path.read_text(encoding="utf-8"))["aiBriefing"]
    assert got["source"] == "gemini" and got["lines"] == ok[:2] and got["dropped"] == 1
    monkeypatch.setattr(ab, "try_gemini", lambda snap, sources=(): cited)
    ab.main()
    got = json.loads(path.read_text(encoding="utf-8"))["aiBriefing"]
    assert got["source"] == "gemini" and got["lines"] == ok and got["generatedAt"] == "2026-10-12 11:07 KST"
    assert [it["refs"] for it in got["items"]] == [[1], [2], [3]] and got["dropped"] == 0


# ── 5. slot_line_ok — 일정표 대조 ──────────────────────────────────────────────
CAL = {"events": [
    {"iso": "2026-10-14", "dt": "10.14 21:30", "name": "미국 CPI (전월비)", "stars": 3},
    {"iso": "2026-10-16", "dt": "10.16 08:00", "name": "한국 고용동향", "stars": 2},
]}


def test_slot_line_ok_checks_today_and_dated_announcements_against_the_calendar():
    now = at(14, 15)
    assert ab.slot_line_ok("오늘 미국 CPI 발표를 앞두고 달러가 강세다", CAL, now)
    assert not ab.slot_line_ok("오늘 미국 PPI 발표를 앞두고 달러가 강세다", CAL, now)       # 오늘 PPI 일정 없음
    assert not ab.slot_line_ok("오늘 미국 CPI 발표를 앞두고 달러가 강세다", {"events": []}, now)  # 오늘 일정 자체가 없다
    assert not ab.slot_line_ok("10월 15일 미국 CPI 발표를 앞두고 달러가 강세다", CAL, now)    # 날짜가 어긋난다
    assert ab.slot_line_ok("10월 14일 미국 CPI 발표를 앞두고 달러가 강세다", CAL, now)
    assert not ab.slot_line_ok("내일 미국 CPI 발표가 있다 달러가 강세다", CAL, now)           # 상대 시점어는 늘 금지


def test_slot_line_ok_drops_announcements_whose_time_has_already_passed():
    late = at(14, 22, 5)                                                           # 21:30 발표 뒤
    assert not ab.slot_line_ok("오늘 미국 CPI 발표를 앞두고 달러가 강세다", CAL, late)      # 이미 나왔다
    assert ab.slot_line_ok("오늘 발표된 미국 CPI 가 예상보다 높아 달러가 강세다", CAL, late)
    assert not ab.slot_line_ok("오늘 발표된 미국 CPI 가 예상보다 높아 달러가 강세다", CAL, at(14, 15))  # 아직 안 나왔다
    # 일정표를 안 주면 종전 그대로(길이·시점어·권유만)
    assert ab.slot_line_ok("오늘 미국 PPI 발표를 앞두고 달러가 강세다")
    assert ab.slot_line_ok("코스피가 반도체 강세로 2.5% 올랐고 발표 영향은 제한적", CAL, at(14, 15))   # 소수점은 날짜가 아니다
