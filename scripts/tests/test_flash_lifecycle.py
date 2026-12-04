"""8단계 — 장중 시장 폭 · 속보/잠정 교체 · 수정치 · 두 기간 표식 + 보수적 채택 규칙 7개(실제 코드 경로 기준). 실호출 없음."""
import copy
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import direct_sources as ds  # noqa: E402
import flash_lifecycle as fl  # noqa: E402

KST = timezone(timedelta(hours=9))
NOON = datetime(2026, 12, 4, 11, 0, tzinfo=KST)          # 금요일 장중
NIGHT = datetime(2026, 12, 4, 20, 0, tzinfo=KST)
NAVER = {"upDownStockInfo": {"upperCount": "2", "riseCount": "350", "lowerCount": "0", "fallCount": "511", "steadyCount": "43"}}


class _R:
    def __init__(self, doc): self.doc = doc
    def raise_for_status(self): pass
    def json(self): return self.doc


def _get(doc=NAVER):
    return lambda url, **kw: _R(doc)


# ── 장중 시장 폭 ──
def test_parse_breadth_and_guard():
    b = fl.parse_naver_breadth(NAVER)
    assert b == {"up": 352, "down": 511, "flat": 43, "limitUp": 2, "limitDown": 0}
    bad = {"upDownStockInfo": {"upperCount": "0", "riseCount": "99999", "lowerCount": "0", "fallCount": "1", "steadyCount": "1"}}
    assert fl.parse_naver_breadth(bad) is None                      # 규칙 5 범위 가드
    assert fl.parse_naver_breadth({}) is None


def test_intraday_only_in_hours_and_tagged():
    d = {}
    assert fl.apply_intraday_breadth(d, NIGHT, _get(), lambda *_: None) is None and "marketBreadthIntraday" not in d
    fl.apply_intraday_breadth(d, NOON, _get(), lambda *_: None)
    k = d["marketBreadthIntraday"]["kospi"]
    assert k["kind"] == "장중" and k["as_of"] == "2026-12-04" and k["source"].endswith("(비공식)")   # 규칙 7


def test_intraday_dropped_when_exchange_final_arrives_and_not_overriding_final():
    d = {"marketBreadth": {"kospi": {"up": 1, "down": 1, "flat": 1, "as_of": "2026-12-04"}}}
    fl.apply_intraday_breadth(d, NOON, _get(), lambda *_: None)
    assert "kospi" not in d.get("marketBreadthIntraday", {})         # 같은 날 확정이 있으면 장중 값 안 씀(규칙 1·2)
    d = {"marketBreadth": {"kospi": {"as_of": "2026-12-03"}}, "marketBreadthIntraday": {"kospi": {"as_of": "2026-12-03", "up": 1}}}
    fl.apply_intraday_breadth(d, NIGHT, _get(), lambda *_: None)
    assert "marketBreadthIntraday" not in d                          # 다음 날 거래소 확정이 오면 교체(폐기)


def test_alert_judges_never_read_intraday():                         # 규칙 6
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    for f in ("check_alerts.py", "check_swings.py", "alerts_v2/judges_market.py", "alerts_v2/judges_flow_cal.py",
              "alerts_v2/context.py", "alerts_v2/history_sink.py"):
        assert "marketBreadthIntraday" not in open(os.path.join(root, f), encoding="utf-8").read(), f


def test_alert_judge_skips_partial_month_and_reference():
    from alerts_v2.context import provisional
    assert provisional({"kind": "1~10일 잠정"}) and provisional({"kind": "장중"})
    assert not provisional({"kind": "속보"}) and not provisional({"kind": "잠정"})   # 공식 속보 · 월 전체 잠정은 알림에 쓴다
    import stat_jp
    csv_text = chr(10).join(["類・品目,総合", "Group/Item,All items", "code,0001", "202501,100", "202601,102.8"])
    assert provisional(stat_jp.build_tokyo_node(csv_text))
    assert not provisional({"kind": "일별", "value": 1})


# ── 속보 → 확정 교체와 수정치 ──
def _data(**leaf):
    return {"economicIndicators": {"eu": {"cpi_eu": leaf}}}


def test_flash_replaced_by_final_records_diff_rule3():
    prev = _data(value=3.7, period="2026-11-01", kind="속보", source="Eurostat")
    d = _data(value=3.6, period="2026-11-01", source="Eurostat")
    assert fl.track_lifecycle(d, prev, NOON) == 0
    rf = d["economicIndicators"]["eu"]["cpi_eu"]["revised_from"]
    assert rf["kind"] == "속보" and rf["value"] == 3.7 and rf["diff"] == -0.1 and rf["at"].startswith("2026-12-04T11:00")


def test_partial_month_customs_not_compared_to_final():
    prev = _data(value=100, period="2026-11-01", kind="1~20일 잠정", source="x")
    d = _data(value=300, period="2026-11-01", source="x")
    fl.track_lifecycle(d, prev, NOON)
    assert "revised_from" not in d["economicIndicators"]["eu"]["cpi_eu"]


def test_revisions_same_period_capped_and_source_change_ignored():
    prev = _data(value=2.0, period="2026-Q3", source="a", history={"2026-Q2": 1.0, "2026-Q3": 2.0})
    d = _data(value=2.1, period="2026-Q3", source="a", history={"2026-Q2": 1.1, "2026-Q3": 2.1})
    assert fl.track_lifecycle(d, prev, NOON) == 1
    revs = d["economicIndicators"]["eu"]["cpi_eu"]["revisions"]
    assert {r["period"] for r in revs} == {"2026-Q3", "2026-Q2"} and revs[0]["from"] == 2.0
    d2 = _data(value=2.1, period="2026-Q3", source="b", history={"2026-Q3": 2.1})
    fl.track_lifecycle(d2, prev, NOON)
    assert "revisions" not in d2["economicIndicators"]["eu"]["cpi_eu"]          # 기준 개편 오인 방지
    d3 = copy.deepcopy(d)
    for i in range(10):
        p = copy.deepcopy(d3)
        d3 = _data(value=2.1 + i, period="2026-Q3", source="a", history={"2026-Q3": 2.1 + i})
        d3["economicIndicators"]["eu"]["cpi_eu"]["value"] = 2.1 + i * 0.01
        d3["economicIndicators"]["eu"]["cpi_eu"]["history"]["2026-Q3"] = 2.1 + i * 0.01
        fl.track_lifecycle(d3, p, NOON)
    assert len(d3["economicIndicators"]["eu"]["cpi_eu"]["revisions"]) <= fl.REVISION_CAP


def test_wild_change_not_a_revision_rule5():
    prev = _data(value=2.0, period="2026-11-01", source="a")
    d = _data(value=50.0, period="2026-11-01", source="a")
    fl.track_lifecycle(d, prev, NOON)
    assert "revisions" not in d["economicIndicators"]["eu"]["cpi_eu"]


# ── 한 카드 두 기간 ──
def test_chart_period_gap_flag():
    assert fl.chart_period_gap({"period": "2026-11-01", "history": {"2026-10-01": 1, "2026-09-01": 2}}) is True
    assert fl.chart_period_gap({"period": "2026-11-01", "history": {"2026-11-01": 1}}) is False
    d = _data(value=1, period="2026-11-01", history={"2026-10-01": 1})
    fl.flag_chart_gaps(d)
    assert d["economicIndicators"]["eu"]["cpi_eu"]["chartPeriodGap"] is True


# ── 보수적 채택 규칙 7개 (기존 코드 경로) ──
def test_rule1_2_older_period_rejected_and_same_month_keeps_final():
    assert ds.merge_hicp_node({"period": "2027-01-01"}, {"obs": [("2026-11", 1)], "flash": set()}, None, "x") is None
    node = {"value": 5, "period": "2026-11-01"}
    assert ds.merge_customs_exports(node, {"year": 2026, "month": 11, "day_to": 30, "total": 9}) is node


def test_rule3_flash_tag():
    g = {"obs": [("2026-11", 104.15)], "flash": {"2026-11"}}
    assert ds.merge_hicp_node(None, g, None, "x")["kind"] == "속보"


def test_rule5_rate_jump_guard():
    c = {"current": [None] * 10, "series": [{"tenor": "10Y", "data": [{"date": "2026-12-02", "value": 5.07}]}]}
    assert ds.extend_us_curve(c, ("2026-12-03", {"10Y": 9.0})) in (False, None, 0)


def test_rule7_period_and_kind_labels_present():
    n = ds.merge_customs_exports({"value": 1, "period": "2026-10-01", "history": {}}, {"year": 2026, "month": 11, "day_to": 10, "total": 1})
    assert n["kind"] == "1~10일 잠정" and n["period"] == "2026-11-01"


# ── 기간 되돌림 막기(보수적 규칙 2, 12-04 외환보유액 11월 → 9월) ──────────────────────
def _ei(cc, name, period, source, value=1.0):
    return {"economicIndicators": {cc: {name: {"value": value, "period": period, "source": source}}}}


def test_keep_newer_periods_blocks_older_period():
    from datetime import datetime
    import flash_lifecycle as fl
    now = datetime(2026, 12, 4, 12, 10, tzinfo=fl.KST)
    prev = _ei("kr", "fx_reserves_kr", "2026-11-01", "ECOS:732Y001/99", 449255.974)
    data = _ei("kr", "fx_reserves_kr", "2026-09-01", "FRED TRESEGKRM052N", 434554.6)
    assert fl.keep_newer_periods(data, prev, now) == ["kr.fx_reserves_kr 2026-09-01<2026-11-01"]
    leaf = data["economicIndicators"]["kr"]["fx_reserves_kr"]
    assert leaf["period"] == "2026-11-01" and leaf["source"] == "ECOS:732Y001/99"


def test_keep_newer_periods_allows_newer_same_and_future_fix():
    from datetime import datetime
    import flash_lifecycle as fl
    now = datetime(2026, 12, 4, 12, 10, tzinfo=fl.KST)
    # 더 새 기간 · 같은 기간은 그대로 덮는다
    for new_p in ("2026-12-02", "2026-11-01"):
        data = _ei("us", "ff_rate", new_p, "NY Fed EFFR")
        assert fl.keep_newer_periods(data, _ei("us", "ff_rate", "2026-11-01", "FRED FEDFUNDS"), now) == []
        assert data["economicIndicators"]["us"]["ff_rate"]["period"] == new_p
    # 직전 기간이 미래(틀린 값)면 고쳐지게 둔다
    data = _ei("jp", "base_rate_jp", "2026-11-01", "BOJ")
    assert fl.keep_newer_periods(data, _ei("jp", "base_rate_jp", "2027-01-01", "BOJ"), now) == []
    # 기간 꼴이 다르면(분기 표기) 비교하지 않는다
    data = _ei("cn", "gdp_cn", "2026Q2", "OECD")
    assert fl.keep_newer_periods(data, _ei("cn", "gdp_cn", "2026Q3", "OECD"), now) == []
    # 같은 원천은 막지 않는다(실시간 값의 기간 = 수집일)
    data = _ei("us", "dxy_idx", "2026-12-03", "yfinance DX-Y.NYB")
    assert fl.keep_newer_periods(data, _ei("us", "dxy_idx", "2026-12-04", "yfinance DX-Y.NYB"), now) == []
    # 직전에 없던 잎 · prev 없음
    assert fl.keep_newer_periods(_ei("kr", "x", "2026-01-01", "a"), {}, now) == []
