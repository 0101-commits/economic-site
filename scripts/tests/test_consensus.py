"""컨센서스 붙이기(scripts/consensus.py) — 나스닥 하루 묶음의 함정(날짜 +1 · 동부 시각 · 같은 이름 두 줄 · 빈 칸)을 지킨다.

묶음은 2026-10-30 에 실제로 받은 줄을 옮겨 적었다(네트워크 없이 돈다).
"""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from consensus import KST, apply_consensus, pick_row, query_date  # noqa: E402


def _row(country, name, act, cons, prev, gmt="08:30"):
    return {"country": country, "eventName": name, "actual": act, "consensus": cons, "previous": prev, "gmt": gmt}


DAYS = {
    # 2026-10-14 08:30 ET 미국 CPI → 조회일 10-15. 같은 이름 두 줄(전월 0.6 · 전년 3.7)
    "2026-10-15": [_row("United States", "CPI", "3.7%", "3.6%", "3.4%"),
                   _row("United States", "CPI", "0.6%", "0.6%", "0.4%"),
                   _row("United States", "Core CPI", "0.3%", "0.2%", "0.3%")],
    # 2026-10-01 19:00 ET = 10-02 08:00 KST 한국 CPI → 조회일 10-02
    "2026-10-02": [_row("South Korea", "CPI", "2.9%", "2.9%", "3.1%", "19:00"),
                   _row("South Korea", "CPI", "0.3%", "0.4%", "0.2%", "19:00")],
    # 주택착공 — 수준 줄(M)과 % 줄
    "2026-10-21": [_row("United States", "Housing Starts", "1.221M", "1.300M", "1.288M"),
                   _row("United States", "Housing Starts", "-5.2%", "1.9%", "-5.9%")],
    # 앞으로의 회차 — 발표값 빈 칸, 컨센서스도 아직
    "2026-11-03": [_row("South Korea", "CPI", "&nbsp;", " ", "2.9%", "19:00"),
                   _row("South Korea", "CPI", "&nbsp;", " ", "0.3%", "19:00")],
    # FOMC 14:00 ET 10-28 → 10-29 03:00 KST · 조회일 10-29
    "2026-10-29": [_row("United States", "Fed Interest Rate Decision", "4.00%", "4.00%", "4.00%", "14:00")],
    # NFP
    "2026-10-03": [_row("United States", "Nonfarm Payrolls", "29K", "89K", "133K")],
}


def _fetch(q):
    return DAYS.get(q, [])


def _ev(name, iso, hm):
    return {"name": name, "iso": iso, "dt": f"{iso[5:7]}.{iso[8:10]} {hm}", "prev": "", "fore": "", "act": ""}


def test_query_date_is_us_eastern_day_plus_one():
    assert query_date(_ev("미국 CPI (전월비)", "2026-10-14", "21:30")) == "2026-10-15"
    assert query_date(_ev("한국 소비자물가동향", "2026-10-02", "08:00")) == "2026-10-02"
    assert query_date(_ev("미국 FOMC 회의", "2026-10-29", "03:00")) == "2026-10-29"
    # 서머타임이 끝난 뒤(11월 둘째 주) — 22:30 KST = 08:30 EST
    assert query_date(_ev("미국 CPI (전월비)", "2026-11-10", "22:30")) == "2026-11-11"


def test_same_name_two_rows_split_by_previous_size():
    rows = DAYS["2026-10-15"]
    assert (pick_row(rows, "United States", "cpi", "short") or {}).get("actual") == "0.6%"
    assert (pick_row(rows, "United States", "cpi", "long") or {}).get("actual") == "3.7%"
    # 한 줄만 왔으면 가르지 않는다 — 지어내지 않는다
    assert pick_row(rows[:1], "United States", "cpi", "short") is None
    assert (pick_row(DAYS["2026-10-21"], "United States", "housing starts", "level") or {}).get("actual") == "1.221M"


def test_apply_full_run_fills_and_formats():
    now = datetime(2026, 10, 30, 9, 5, tzinfo=KST)
    evs = [_ev("미국 CPI (전월비)", "2026-10-14", "21:30"),
           _ev("한국 소비자물가동향", "2026-10-02", "08:00"),
           _ev("미국 주택착공 (Housing Starts)", "2026-10-20", "21:30"),
           _ev("미국 FOMC 회의", "2026-10-29", "03:00"),
           _ev("미국 비농업고용(NFP)", "2026-10-02", "21:30"),
           _ev("한국 소비자물가동향", "2026-11-03", "08:00"),
           _ev("한국 고용동향", "2026-10-16", "08:00")]          # 짝 없는 일정은 건드리지 않는다
    evs[0]["act"] = "+0.7%"                                       # FRED 직접 계산값 → 공식 발표값으로 바뀐다
    st = apply_consensus(evs, [], full=True, now=now, fetch=_fetch, pause=0)
    cpi, kr, hs, fomc, nfp, kr_next, emp = evs
    assert (cpi["prev"], cpi["fore"], cpi["act"]) == ("+0.4%", "+0.6%", "+0.6%")
    assert (kr["prev"], kr["fore"], kr["act"]) == ("+3.1%", "+2.9%", "+2.9%")
    assert (hs["fore"], hs["act"]) == ("1300.0", "1221.0")
    assert (fomc["fore"], fomc["act"]) == ("4.00%", "4.00%")
    assert (nfp["prev"], nfp["fore"], nfp["act"]) == ("+133K", "+89K", "+29K")
    assert kr_next["act"] == "" and kr_next["fore"] == "" and kr_next["prev"] == "+2.9%"
    assert "consSrc" not in emp and emp["fore"] == ""
    assert cpi["consSrc"] == "나스닥 경제 일정" and cpi["actSrc"] == "나스닥 경제 일정"
    assert st["failed"] == 0 and st["filled"] == 6


def test_light_run_fetches_only_recent_and_carries_the_rest():
    now = datetime(2026, 10, 29, 4, 0, tzinfo=KST)        # FOMC(03:00) 한 시간 뒤의 일반 런
    prev = [dict(_ev("미국 CPI (전월비)", "2026-10-14", "21:30"), prev="+0.4%", fore="+0.6%", act="+0.6%",
                 consSrc="나스닥 경제 일정", actSrc="나스닥 경제 일정", consAt="2026-10-29T22:05+09:00")]
    evs = [_ev("미국 CPI (전월비)", "2026-10-14", "21:30"), _ev("미국 FOMC 회의", "2026-10-29", "03:00")]
    evs[0]["act"] = "+0.7%"
    calls = []
    st = apply_consensus(evs, prev, full=False, now=now, fetch=lambda q: calls.append(q) or _fetch(q), pause=0)
    assert calls == ["2026-10-29"]                     # 6시간 안의 FOMC 만 새로 받는다
    assert (evs[0]["fore"], evs[0]["act"]) == ("+0.6%", "+0.6%")   # 나머지는 직전 값을 잇는다
    assert evs[1]["fore"] == "4.00%" and st["carried"] == 1


def test_first_value_is_asked_again_until_it_repeats():
    """첫 값은 다음 런이 다시 묻고(actN 1 → 2), 확정 뒤엔 한 시간에 한 번만. 값이 바뀌면 1 로 돌아간다."""
    base = datetime(2026, 10, 29, 3, 10, tzinfo=KST)
    calls, prev = [], []

    def run(minutes, prev, fetch=_fetch):
        evs = [_ev("미국 FOMC 회의", "2026-10-29", "03:00")]
        apply_consensus(evs, prev, full=False, now=base + timedelta(minutes=minutes), fetch=lambda q: calls.append(minutes) or fetch(q), pause=0)
        return evs
    prev = run(0, prev)
    assert prev[0]["actN"] == 1
    prev = run(10, prev)
    assert prev[0]["actN"] == 2 and calls == [0, 10]
    prev = run(20, prev)
    assert prev[0]["actN"] == 2 and calls == [0, 10]            # 확정 — 이어받기
    prev = run(70, prev)
    assert calls == [0, 10, 70] and prev[0]["actN"] == 3
    prev[0]["act"] = "4.25%"                                     # 원천이 값을 고쳤다
    assert run(130, prev)[0]["actN"] == 1


def test_fetch_failure_stops_and_keeps_carry():
    now = datetime(2026, 10, 30, 9, 5, tzinfo=KST)

    def boom(_q):
        raise OSError("403 Forbidden")
    evs = [_ev("미국 CPI (전월비)", "2026-10-14", "21:30")]
    st = apply_consensus(evs, [], full=True, now=now, fetch=boom, pause=0)
    assert st["failed"] == 1 and st["requests"] == 1 and "403" in st["error"]
    assert evs[0]["fore"] == ""


def test_blocked_stops_but_timeout_skips_and_newest_first():
    now = datetime(2026, 10, 30, 9, 5, tzinfo=KST)
    evs = [_ev("미국 CPI (전월비)", "2026-10-14", "21:30"), _ev("한국 소비자물가동향", "2026-10-02", "08:00")]
    calls = []

    def flaky(q):
        calls.append(q)
        if q == "2026-10-15":
            raise TimeoutError("timed out")
        return _fetch(q)
    st = apply_consensus(evs, [], full=True, now=now, fetch=flaky, pause=0)
    assert calls == ["2026-10-15", "2026-10-02"]          # 새 날짜부터 · 시간 초과는 건너뛰고 이어 간다
    assert evs[1]["fore"] == "+2.9%" and st["failed"] == 1
    calls.clear()

    def blocked(q):
        calls.append(q)
        raise OSError("HTTP Error 429: Too Many Requests")
    apply_consensus([_ev("미국 CPI (전월비)", "2026-10-14", "21:30"), _ev("한국 소비자물가동향", "2026-10-02", "08:00")],
                    [], full=True, now=now, fetch=blocked, pause=0)
    assert calls == ["2026-10-15"]                         # 막히면 그 런은 멈춘다


def test_blank_consensus_keeps_previous_and_tie_is_not_guessed():
    now = datetime(2026, 11, 2, 9, 5, tzinfo=KST)
    prev = [dict(_ev("한국 소비자물가동향", "2026-11-03", "08:00"), fore="+2.7%", consSrc="나스닥 경제 일정")]
    evs = [_ev("한국 소비자물가동향", "2026-11-03", "08:00")]
    apply_consensus(evs, prev, full=True, now=now, fetch=_fetch, pause=0)
    assert evs[0]["fore"] == "+2.7%" and evs[0]["prev"] == "+2.9%"
    tie = [_row("United States", "CPI", "0.3%", "0.3%", "0.3%"), _row("United States", "CPI", "0.3%", "0.2%", "0.3%")]
    assert pick_row(tie, "United States", "cpi", "short") is None


def test_history_harvest_stats_and_backfill_cursor():
    from consensus import update_history
    now = datetime(2026, 10, 30, 9, 5, tzinfo=KST)
    # 일반 런: 받은 묶음에서만 거둔다(거꾸로 훑기 없음)
    hist, st = update_history(None, {"2026-10-15": DAYS["2026-10-15"]}, full=False, now=now, fetch=_fetch, pause=0)
    s = hist["series"]
    assert [x["a"] for x in s["미국 CPI (전월비)"]] == [0.6] and [x["c"] for x in s["미국 CPI (전년비)"]] == [3.6]
    assert hist["stats"]["미국 CPI (전년비)"] == {"n": 1, "meanAbs": 0.1, "above": 1, "same": 0, "below": 0, "unit": "%"}
    assert hist["scannedTo"] is None and st["requests"] == 0
    # 일일 런: 오늘부터 거꾸로 120일을 훑고, 다음 일일 런은 그 아래부터 잇는다
    calls = []
    hist2, st2 = update_history(hist, {}, full=True, now=now, fetch=lambda q: calls.append(q) or _fetch(q), pause=0)
    assert calls[0] == "2026-10-30" and len(calls) == 120 and hist2["scannedTo"] == calls[-1]
    assert [x["q"] for x in hist2["series"]["한국 소비자물가동향"]] == ["2026-10-02"]
    assert hist2["series"]["미국 비농업고용(NFP)"][0]["a"] == 29 and hist2["series"]["미국 주택착공 (Housing Starts)"][0]["a"] == 1221
    calls.clear()
    hist3, _ = update_history(hist2, {}, full=True, now=now, fetch=lambda q: calls.append(q) or [], pause=0)
    assert calls[0] < hist2["scannedTo"] and hist3["series"]["미국 CPI (전월비)"][0]["q"] == "2026-10-15"   # 기록은 남는다
    # 1년 넘게 훑었으면 더 묻지 않는다
    done = dict(hist3, scannedTo="2025-09-01")
    calls.clear()
    update_history(done, {}, full=True, now=now, fetch=lambda q: calls.append(q) or [], pause=0)
    assert calls == []


def test_kostat_filled_act_keeps_asking_nasdaq_on_light_runs():
    """보도자료 빠른 채움(P4)으로 받은 회차는 일반 런에서도 나스닥을 계속 묻는다 — 나스닥 값이 오면 같은 자료원 값으로 바뀐다."""
    now = datetime(2026, 10, 2, 9, 7, tzinfo=KST)         # 08:00 한국 CPI 한 시간 뒤의 일반 런
    prev = [dict(_ev("한국 소비자물가동향", "2026-10-02", "08:00"), fore="+2.9%", act="+2.9%",
                 consSrc="나스닥 경제 일정", actSrc="국가데이터처 보도자료")]
    evs = [_ev("한국 소비자물가동향", "2026-10-02", "08:00")]
    calls = []
    apply_consensus(evs, prev, full=False, now=now, fetch=lambda q: calls.append(q) or _fetch(q), pause=0)
    assert calls == ["2026-10-02"] and evs[0]["actSrc"] == "나스닥 경제 일정" and evs[0]["act"] == "+2.9%"


# ── 같은 이름 두 줄 — 지난 회차와 이어지는 쪽으로(2026-12-12 검수: 유로 GDP · 한국 광공업생산 뒤바뀜) ─────────────
def _two(country, name, a, b):
    """나스닥 묶음 두 줄 — a · b = (실제, 컨센서스, 이전)."""
    return [_row(country, name, *a), _row(country, name, *b)]


def test_pair_split_follows_last_release_not_size():
    """한국 광공업생산 10-30(9월분): 두 줄 (1.2, 이전 −1.7) · (9.0, 이전 −4.6). 예전 규칙(이전 값 크기)은 1.2 를 전월비로
    골랐지만, 9-30 회차 전월비 −4.8 · 전년비 −2.2 와 이어지는 쪽은 9.0(이전 −4.6 ≈ −4.8)이 전월비다."""
    from consensus import memory_for, OFFICIAL_MAP
    rows = _two("South Korea", "Industrial Production", ("1.2%", "", "-1.7%"), ("9.0%", "", "-4.6%"))
    series = {"kr_ip_mom": [{"q": "2026-09-30", "a": -4.8, "c": 0.5, "p": 0.5}],
              "kr_ip_yoy": [{"q": "2026-09-30", "a": -2.2, "c": 4.0, "p": 4.0}]}
    mem = memory_for(series, OFFICIAL_MAP, "kr_ip_mom", "2026-10-30")
    assert mem["fresh"] is True and (mem["short"], mem["long"]) == (-4.8, -2.2)
    assert pick_row(rows, "South Korea", "industrial production", "short", mem)["actual"] == "9.0%"
    assert pick_row(rows, "South Korea", "industrial production", "long", mem)["actual"] == "1.2%"
    # 기억이 없으면 크기로 — 이 날은 컨센서스가 비어 있고 이전 값(1.7 · 4.6)으로 가른다(그래서 기억이 필요하다)
    assert pick_row(rows, "South Korea", "industrial production", "short")["actual"] == "1.2%"


def test_pair_split_same_period_rerelease_uses_actual():
    """유로존 GDP 12-08(3분기 확정치): (0.4, 0.4, 이전 0.7) · (1.3, 1.3, 이전 0.5). 같은 분기를 다시 발표한 것이라
    「실제」가 11-14 잠정치(전기비 0.4 · 전년비 1.3)와 이어진다 — 전기비 0.4. 예전 규칙은 이전 0.5 < 0.7 로 1.3 을 골랐다."""
    rows = _two("Euro Zone", "GDP", ("0.4%", "0.4%", "0.7%"), ("1.3%", "1.3%", "0.5%"))
    mem = {"short": 0.4, "long": 1.3, "fresh": True}
    assert pick_row(rows, "Euro Zone", "gdp", "short", mem)["actual"] == "0.4%"
    assert pick_row(rows, "Euro Zone", "gdp", "long", mem)["actual"] == "1.3%"
    # 기억 없이도 컨센서스 크기(0.4 · 1.3)가 먼저다 — 이전 값 크기로 가르지 않는다
    assert pick_row(rows, "Euro Zone", "gdp", "short")["actual"] == "0.4%"


def test_pair_split_refuses_when_neither_reading_fits():
    """두 해석이 다 지난 회차와 안 이어지면 고르지 않는다(크기로 도피하지 않는다)."""
    rows = _two("South Korea", "Industrial Production", ("1.2%", "0.3%", "-1.7%"), ("9.0%", "6.0%", "-4.6%"))
    far = {"short": 12.0, "long": -15.0, "fresh": True}
    assert pick_row(rows, "South Korea", "industrial production", "short", far) is None
    assert pick_row(rows, "South Korea", "industrial production", "long", far) is None


def test_pair_split_ambiguous_or_stale_memory_falls_back_to_size():
    """기억이 두 해석에 똑같이 맞거나(전월 · 전년 값이 같음) 오래됐으면(fresh 아님) 크기로 가른다."""
    from consensus import memory_for, OFFICIAL_MAP
    near = _two("United Kingdom", "CPI", ("0.5%", "0.3%", "0.5%"), ("0.6%", "3.0%", "0.6%"))   # 두 줄 값이 붙어 있다
    tie = {"short": 0.55, "long": 0.55, "fresh": True}
    assert pick_row(near, "United Kingdom", "cpi", "short", tie)["actual"] == "0.5%"           # 컨센서스 0.3 < 3.0
    rows = DAYS["2026-10-15"][:2]                                   # 미국 CPI 3.7(전년) · 0.6(전월)
    series = {"us_cpi_mom": [{"q": "2026-08-01", "a": 3.4, "p": 3.4}], "us_cpi_yoy": [{"q": "2026-08-01", "a": 0.4, "p": 0.4}]}
    stale = memory_for(series, OFFICIAL_MAP, "us_cpi_mom", "2026-10-15")      # 75일 전 회차 — 바로 앞 회차가 아니다
    assert stale["fresh"] is False
    assert pick_row(rows, "United States", "cpi", "short", stale)["actual"] == "0.6%"


def _swapped_history():
    """2026-12-12 data.json 의 officialHistory 에서 옮긴 회차 — 예전 크기 규칙이 뒤바꾼 채 저장된 기록."""
    ip = [  # (조회일, 전월비 기록 (a, c, p), 전년비 기록 (a, c, p))
        ("2026-03-04", (7.1, 2.2, 1.4), (-1.9, 0.5, 1.5)), ("2026-03-31", (5.4, 1.8, -2.4), (-2.2, 6.0, 6.8)),
        ("2026-04-30", (3.6, 3.8, -2.3), (0.3, 0.2, 5.3)), ("2026-05-29", (-0.7, 0.3, 0.6), (1.5, 2.2, 3.9)),
        ("2026-06-30", (-3.0, None, -0.7), (-0.9, None, 1.5)), ("2026-07-31", (5.8, 2.5, -1.1), (6.4, 3.0, -2.9)),
        ("2026-08-31", (3.6, None, 6.0), (0.2, None, 6.7)), ("2026-09-30", (-4.8, 0.5, 0.5), (-2.2, 4.0, 4.0)),
        ("2026-10-30", (1.2, None, -1.7), (9.0, None, -4.6)), ("2026-11-30", (16.1, 14.1, 1.2), (-3.6, 0.1, 9.0))]
    gdp = [("2026-09-08", (0.6, 0.4, -0.2), (0.5, 1.0, 0.3)), ("2026-10-31", (0.4, 0.2, 0.6), (1.3, 1.1, 1.2)),
           ("2026-11-14", (0.4, 0.4, 0.6), (1.3, 1.3, 1.2)), ("2026-12-08", (1.3, 1.3, 0.5), (0.4, 0.4, 0.7))]
    rec = lambda q, t: {"q": q, "a": t[0], "c": t[1], "p": t[2]}
    return {"kr_ip_mom": [rec(q, s) for q, s, _l in ip], "kr_ip_yoy": [rec(q, l) for q, _s, l in ip],
            "eu_gdp_qoq": [rec(q, s) for q, s, _l in gdp], "eu_gdp_yoy": [rec(q, l) for q, _s, l in gdp]}


def test_relabel_fixes_swapped_history_in_place():
    """다음 수집 런이 저장된 기록을 바로잡는다(data.json 을 손으로 고치지 않는다): 사슬로 잇고 다수결로 이름표를 단다."""
    from consensus import OFFICIAL_MAP, relabel
    s = _swapped_history()
    n = relabel(s, OFFICIAL_MAP)
    mom = {x["q"]: x["a"] for x in s["kr_ip_mom"]}
    yoy = {x["q"]: x["a"] for x in s["kr_ip_yoy"]}
    assert (mom["2026-11-30"], yoy["2026-11-30"]) == (-3.6, 16.1)     # 10월분 전월비 −3.6 · 전년비 +16.1(추석 기저)
    assert (mom["2026-10-30"], yoy["2026-10-30"]) == (9.0, 1.2)
    assert (mom["2026-09-30"], yoy["2026-09-30"]) == (-4.8, -2.2)    # 원래 맞던 회차는 그대로
    assert [mom[q] for q in sorted(mom)] == [-1.9, 5.4, 0.3, -0.7, -3.0, 6.4, 0.2, -4.8, 9.0, -3.6]
    qoq = {x["q"]: x for x in s["eu_gdp_qoq"]}
    assert qoq["2026-12-08"]["a"] == 0.4 and qoq["2026-12-08"]["p"] == 0.7 and qoq["2026-11-14"]["a"] == 0.4
    assert next(x for x in s["eu_gdp_yoy"] if x["q"] == "2026-12-08")["a"] == 1.3
    assert n == 6 + 1
    assert relabel(s, OFFICIAL_MAP) == 0                               # 같은 자료로 다시 돌려도 그대로


def test_update_official_relabels_and_next_release_follows():
    """update_official 이 저장 기록을 바로잡은 뒤 새 회차를 그 기억으로 가른다 — 12월 말 11월분이 와도 뒤집히지 않는다."""
    from consensus import update_official
    now = datetime(2026, 12, 31, 9, 0, tzinfo=KST)
    day = {"2026-12-30": _two("South Korea", "Industrial Production", ("2.5%", "1.0%", "-3.4%"), ("7.0%", "6.0%", "15.8%"))}
    off, st = update_official({"series": _swapped_history(), "scannedTo": "2025-11-01"}, day, full=False, now=now,
                              fetch=lambda q: [], pause=0)
    mom = {x["q"]: x["a"] for x in off["series"]["kr_ip_mom"]}
    yoy = {x["q"]: x["a"] for x in off["series"]["kr_ip_yoy"]}
    assert (mom["2026-12-30"], yoy["2026-12-30"]) == (2.5, 7.0) and mom["2026-11-30"] == -3.6
    assert st["relabeled"] == 7


# ── 실패한 조회일 다시 묻기(감사 2026-12 — 미국 CPI 4월분 2026-05-13 이 공식값 기록에서 빠졌다) ─────────────
# 거꾸로 채우기 표식(scannedTo)은 예외로 실패한 날도 지나가 그 날을 다시 묻는 길이 없었다.
_CPI_0513 = [_row("United States", "CPI", "3.8%", "3.7%", "3.3%"), _row("United States", "CPI", "0.6%", "0.6%", "0.9%")]


def _cpi_fetch(fail=(), calls=None, empty=()):
    def f(q):
        if calls is not None:
            calls.append(q)
        if q in fail:
            raise TimeoutError("timed out")
        if q in empty:
            return []
        return _CPI_0513 if q == "2026-05-13" else []
    return f


def test_official_failed_backfill_day_is_asked_again_next_daily_run():
    from consensus import update_official
    now = datetime(2026, 12, 12, 9, 0, tzinfo=KST)
    prev = {"series": {}, "scannedTo": "2026-05-15"}
    off, st = update_official(prev, {}, full=True, now=now, fetch=_cpi_fetch(fail={"2026-05-13"}), pause=0)
    assert "us_cpi_mom" not in off["series"]
    assert off["scannedTo"] < "2026-05-13"                        # 표식은 그 날을 지나간다
    assert off["retry"] == {"2026-05-13": 1} and st["failed"] == 1
    assert "failedDays" not in st                                 # 진단엔 목록 대신 수만
    calls = []
    off2, st2 = update_official(off, {}, full=True, now=now, fetch=_cpi_fetch(calls=calls), pause=0)
    assert "2026-05-13" in calls
    assert [(x["q"], x["a"]) for x in off2["series"]["us_cpi_mom"]] == [("2026-05-13", 0.6)]
    assert [(x["q"], x["a"]) for x in off2["series"]["us_cpi_yoy"]] == [("2026-05-13", 3.8)]
    assert st2["retried"] == 1 and st2["refilled"] == 1
    calls.clear()
    update_official(off2, {}, full=True, now=now, fetch=_cpi_fetch(calls=calls), pause=0)
    assert "2026-05-13" not in calls                              # 받은 날은 다시 묻지 않는다


def test_retry_only_on_daily_runs_and_capped():
    from consensus import _RETRY_MAX, update_official
    now = datetime(2026, 12, 12, 9, 0, tzinfo=KST)
    off = {"series": {}, "scannedTo": "2025-11-01", "retry": {"2026-05-13": 1}}
    calls = []
    hourly, _ = update_official(off, {}, full=False, now=now, fetch=_cpi_fetch(calls=calls), pause=0)
    assert calls == [] and hourly["retry"] == {"2026-05-13": 1}  # 매시 런은 묻지 않는다(다음 일일 런)
    for n in range(2, _RETRY_MAX + 1):
        off, st = update_official(off, {}, full=True, now=now, fetch=_cpi_fetch(fail={"2026-05-13"}), pause=0)
        assert off["retry"]["2026-05-13"] == n
    assert st["gaveUp"] == 1
    calls.clear()
    off, st = update_official(off, {}, full=True, now=now, fetch=_cpi_fetch(calls=calls), pause=0)
    assert "2026-05-13" not in calls and st["retryPending"] == 0  # 상한에 닿으면 더 묻지 않는다(매일 예산을 먹지 않게)
    later = datetime(2027, 6, 30, 9, 0, tzinfo=KST)
    off, _ = update_official(off, {}, full=True, now=later, fetch=lambda q: [], pause=0)
    assert off["retry"] == {}                                     # 1년 창 밖은 버린다


def test_empty_day_and_blocked_day_are_not_retried():
    """빈 묶음으로 답한 날(발표 없는 날)은 실패가 아니다. 막힘(403 · 429)으로 멈춘 런은 다시 묻기도 하지 않는다."""
    from consensus import update_official
    now = datetime(2026, 12, 12, 9, 0, tzinfo=KST)
    off, _ = update_official({"series": {}, "scannedTo": "2026-05-15"}, {}, full=True, now=now,
                             fetch=_cpi_fetch(empty={"2026-05-13"}), pause=0)
    assert off.get("retry") == {}
    calls = []

    def blocked(q):
        calls.append(q)
        raise OSError("HTTP Error 429: Too Many Requests")
    off2, st2 = update_official({"series": {}, "scannedTo": "2025-11-01", "retry": {"2026-05-13": 1}}, {}, full=True,
                                now=now, fetch=blocked, pause=0)
    assert len(calls) == 1 and off2["retry"] == {"2026-05-13": 1} and st2.get("blocked")


def test_history_failed_day_is_retried_too():
    """지난 회차 기록(consensusHistory)도 같은 구멍 — 2026-08-13 미국 CPI 가 빠졌다."""
    from consensus import update_history
    now = datetime(2026, 12, 12, 9, 0, tzinfo=KST)
    h, _ = update_history({"series": {}, "scannedTo": "2026-05-15"}, {}, full=True, now=now,
                          fetch=_cpi_fetch(fail={"2026-05-13"}), pause=0)
    assert h["retry"] == {"2026-05-13": 1}
    h2, st2 = update_history(h, {}, full=True, now=now, fetch=_cpi_fetch(), pause=0)
    assert [x["q"] for x in h2["series"]["미국 CPI (전월비)"]] == ["2026-05-13"] and st2["refilled"] == 1


def test_peer_history_gap_seeds_retry():
    """이미 빠진 회차(이 고침 전에 생긴 구멍)는 다른 기록에 그 조회일이 있으면 다시 묻는다 — 한 번만."""
    from consensus import update_history, update_official
    now = datetime(2026, 12, 12, 9, 0, tzinfo=KST)
    cons = {"미국 CPI (전월비)": [{"q": "2026-05-13", "a": 0.6, "c": 0.6, "p": 0.9}]}
    calls = []
    off, st = update_official({"series": {}, "scannedTo": "2025-11-01"}, {}, full=True, now=now,
                              fetch=_cpi_fetch(calls=calls), pause=0, peer=cons)
    assert "2026-05-13" in calls and st["peerGap"] == 1
    assert [x["q"] for x in off["series"]["us_cpi_mom"]] == ["2026-05-13"]
    # 받았는데도 그 회차가 없으면(나스닥 묶음에 없음) 다시 씨 뿌리지 않는다
    calls.clear()
    off2, _ = update_official({"series": {}, "scannedTo": "2025-11-01"}, {}, full=True, now=now,
                              fetch=_cpi_fetch(calls=calls, empty={"2026-05-13"}), pause=0, peer=cons)
    calls.clear()
    update_official(off2, {}, full=True, now=now, fetch=_cpi_fetch(calls=calls), pause=0, peer=cons)
    assert "2026-05-13" not in calls
    # 거꾸로 — 공식값에만 있는 조회일은 지난 회차 기록이 다시 묻는다
    calls.clear()
    h, st = update_history({"series": {}, "scannedTo": "2025-11-01"}, {}, full=True, now=now,
                           fetch=_cpi_fetch(calls=calls), pause=0,
                           peer={"us_cpi_mom": [{"q": "2026-05-13", "a": 0.6, "c": 0.6, "p": 0.9}]})
    assert "2026-05-13" in calls and [x["q"] for x in h["series"]["미국 CPI (전년비)"]] == ["2026-05-13"]
