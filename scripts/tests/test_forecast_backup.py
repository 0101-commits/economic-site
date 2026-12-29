"""예상치 예비 출처(포렉스팩토리 주간 묶음) — 나스닥이 답하지 않을 때만 쓴다(2026-12-29).

나스닥 경제 일정이 2026-12-17 밤부터 답하지 않아 일정의 컨센서스 칸이 모두 비었다. 주간 묶음은 이번 주 것만 있고 한국이 없다.
줄은 2026-12-29 에 받은 묶음의 모양을 옮겨 적었다.
"""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import consensus as C  # noqa: E402

NOW = datetime(2027, 1, 6, 9, 5, tzinfo=C.KST)


def _ff(title, at, fore, prev="", cc="USD"):
    return {"title": title, "country": cc, "date": at, "impact": "High", "forecast": fore, "previous": prev}


WEEK = [_ff("Non-Farm Employment Change", "2027-01-08T08:30:00-05:00", "75K", "64K"),
        _ff("Unemployment Rate", "2027-01-08T08:30:00-05:00", "4.5%", "4.6%"),
        _ff("CPI m/m", "2027-01-08T08:30:00-05:00", "0.4%", "0.3%", cc="CAD"),
        _ff("Housing Starts", "2027-01-08T08:30:00-05:00", "1.33M", "1.31M")]


def _ev(name, iso, hm, **kw):
    return {"name": name, "iso": iso, "dt": f"{iso[5:7]}.{iso[8:10]} {hm}", "prev": "", "fore": "", "act": "", **kw}


def test_weekly_file_fills_blank_forecast_only():
    evs = [_ev("미국 비농업고용(NFP)", "2027-01-08", "22:30"),
           _ev("미국 CPI (전월비)", "2027-01-08", "22:30"),                      # 캐나다 줄을 미국 칸에 넣지 않는다
           _ev("미국 주택착공 (Housing Starts)", "2027-01-08", "22:30", fore="1300.0", consSrc=C.SOURCE),
           _ev("한국 소비자물가동향", "2027-01-08", "08:00")]
    st = C.fill_forecasts(evs, [], full=True, now=NOW, fetch=lambda: WEEK)
    nfp, cpi, hs, kr = evs
    assert (nfp["fore"], nfp["prev"], nfp["foreSrc"]) == ("+75K", "+64K", C.FF_SOURCE)
    assert cpi["fore"] == "" and "foreSrc" not in cpi
    assert hs["fore"] == "1300.0" and "foreSrc" not in hs                       # 나스닥 값이 있으면 그대로
    assert kr["fore"] == "" and st["filled"] == 1


def test_different_release_time_is_not_matched():
    evs = [_ev("미국 비농업고용(NFP)", "2027-01-09", "22:30"), _ev("미국 산업생산", "2027-01-08", "23:15")]
    assert C.fill_forecasts(evs, [], full=True, now=NOW, fetch=lambda: WEEK)["filled"] == 0


def test_forecast_survives_after_the_week_rolls_over():
    prev = [_ev("미국 비농업고용(NFP)", "2027-01-08", "22:30", fore="+75K", prev="+64K", foreSrc=C.FF_SOURCE)]
    evs = [_ev("미국 비농업고용(NFP)", "2027-01-08", "22:30", act="+90K")]
    st = C.fill_forecasts(evs, prev, full=False, now=datetime(2027, 1, 11, 9, 0, tzinfo=C.KST), fetch=lambda: 1 / 0)
    assert (evs[0]["fore"], evs[0]["foreSrc"], evs[0]["act"]) == ("+75K", C.FF_SOURCE, "+90K") and st["carried"] == 1


def test_not_asked_on_light_runs_or_when_nothing_is_blank():
    asked = []
    blank = [_ev("미국 비농업고용(NFP)", "2027-01-08", "22:30")]
    C.fill_forecasts(blank, [], full=False, now=NOW, fetch=lambda: asked.append(1) or WEEK)
    C.fill_forecasts([_ev("미국 비농업고용(NFP)", "2027-01-08", "22:30", fore="+70K")], [], full=True, now=NOW, fetch=lambda: asked.append(1) or WEEK)
    C.fill_forecasts([_ev("미국 비농업고용(NFP)", "2027-02-05", "22:30")], [], full=True, now=NOW, fetch=lambda: asked.append(1) or WEEK)
    assert asked == []


def test_failure_leaves_blank_and_is_recorded():
    def boom():
        raise OSError("HTTP Error 429: Too Many Requests")
    evs = [_ev("미국 비농업고용(NFP)", "2027-01-08", "22:30")]
    st = C.fill_forecasts(evs, [], full=True, now=NOW, fetch=boom)
    assert evs[0]["fore"] == "" and "429" in st["error"]
    st = C.fill_forecasts(evs, [], full=True, now=NOW, fetch=lambda: {"not": "a list"})
    assert evs[0]["fore"] == "" and st["filled"] == 0


def test_two_rows_for_one_release_are_not_guessed():
    twice = WEEK + [_ff("Non-Farm Employment Change", "2027-01-08T08:30:00-05:00", "80K")]
    evs = [_ev("미국 비농업고용(NFP)", "2027-01-08", "22:30")]
    assert C.fill_forecasts(evs, [], full=True, now=NOW, fetch=lambda: twice)["filled"] == 0


def test_resting_nasdaq_is_skipped_without_marking_days_failed(monkeypatch):
    import net_count
    monkeypatch.setattr(net_count, "_gate", lambda host: host == "api.nasdaq.com")
    st = {"requests": 0, "failed": 0}
    assert C._fetch_days(["2027-01-09", "2027-01-08"], C.fetch_day, 0, st) == {}
    assert st["requests"] == 0 and st["failed"] == 0 and st["resting"] is True and "failedDays" not in st


def test_blank_previous_is_the_last_released_value():
    evs = [_ev("미국 비농업고용(NFP)", "2027-02-05", "22:30"),                                  # 그 앞 회차가 아직 안 나왔다
           _ev("미국 비농업고용(NFP)", "2026-12-04", "22:30", act="-6K", prev="+144K"),
           _ev("미국 비농업고용(NFP)", "2027-01-08", "22:30"),
           _ev("한국 소비자물가동향", "2026-12-31", "08:00", prev="+2.8%"),
           _ev("한국 소비자물가동향", "2026-12-02", "08:00", act="+2.7%"),
           _ev("미국 PPI", "2026-12-15", "22:30"), _ev("미국 PPI", "2027-01-14", "22:30")]      # 지난 회차 값을 모른다
    assert C.fill_last_value(evs) == 1
    assert evs[2]["prev"] == "-6K"
    assert evs[0]["prev"] == "" and evs[6]["prev"] == "" and evs[3]["prev"] == "+2.8%"          # 원천이 준 직전 값은 그대로(수정 발표)
    evs[1]["act"] = "-8K"                                                                       # 지난 값이 고쳐지면 따라 바뀐다
    C.fill_last_value(evs)
    assert evs[2]["prev"] == "-8K"


def test_revised_previous_from_the_source_wins():
    """「직전」을 바로 앞 발표값으로 메워 두었어도, 원천이 수정된 직전 값을 주면 그 값이 남는다(고용은 달마다 고쳐 발표한다)."""
    evs = [_ev("미국 비농업고용(NFP)", "2026-12-04", "22:30", act="+119K"), _ev("미국 비농업고용(NFP)", "2027-01-08", "22:30")]
    assert C.fill_last_value(evs) == 1 and evs[1]["prev"] == "+119K"
    row = {"gmt": "08:30", "country": "United States", "eventName": "Nonfarm Payrolls", "actual": "150K", "consensus": "120K", "previous": "108K"}
    C.apply_consensus(evs, full=True, now=datetime(2027, 1, 9, 9, 0, tzinfo=C.KST), pause=0, fetch=lambda d: [row] if d == "2027-01-09" else [])
    C.fill_last_value(evs)
    assert (evs[1]["act"], evs[1]["prev"]) == ("+150K", "+108K")
