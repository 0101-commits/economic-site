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


# ── 규칙 4 — 두 원천 대조(같은 런 · 같은 기간 · 같은 종류) ─────────────────────────
ES = "Eurostat:teicp000"
FRED_EA = "FRED:CP0000EZ19M086NEST"
# 실제 값(2026-12-04 무키 조회): Eurostat teicp000 I25 EA vs FRED CP0000EZ19M086NEST — 차이 최대 0.030%
REAL_ES = {"2026-08-01": 103.69, "2026-09-01": 104.32, "2026-10-01": 104.80, "2026-11-01": 104.15}
REAL_FRED = {"2026-08-01": 103.66, "2026-09-01": 104.30, "2026-10-01": 104.77}


def _hicp(hist, kind="속보", period="2026-11-01", **kw):
    leaf = {"value": hist[period], "period": period, "source": ES, "history": dict(hist), **kw}
    if kind:
        leaf["kind"] = kind
    return {"economicIndicators": {"eu": {"cpi_eu": leaf}}}


def _alt(hist, **kw):
    return dict({"cc": "eu", "name": "cpi_eu", "against": ES, "source": FRED_EA, "family": "price", "scale": "index",
                 "kind": "확정", "history": dict(hist)}, **kw)


class _Send:
    def __init__(self): self.msgs = []
    def __call__(self, msg, title): self.msgs.append((title, msg)); return True


def test_cross_pair_same_period_same_kind_only():
    leaf = _hicp(REAL_ES)["economicIndicators"]["eu"]["cpi_eu"]
    per, a, b, diff, lim = fl.cross_pair(leaf, _alt(REAL_FRED))
    assert per == "2026-10-01" and (a, b) == (104.80, 104.77) and diff < lim == 0.1    # 속보 달(11월)은 견주지 않는다
    assert fl.cross_pair(dict(leaf, source="FRED:x"), _alt(REAL_FRED)) is None        # 덮은 원천이 아니면 견주지 않는다
    assert fl.cross_pair(dict(leaf, partial=True), _alt(REAL_FRED)) is None           # 진행 중인 달(가지 A partial)
    assert fl.cross_pair(dict(leaf, kind="일별", monthly_avg={}), _alt(REAL_FRED)) is None
    assert fl.cross_pair(leaf, _alt(REAL_FRED, kind="속보")) is None                   # 속보 대 확정
    assert fl.cross_pair(leaf, _alt({"2026-11-01": 1})) is None                       # 같은 기간이 속보 달뿐
    # 한도 경계: 정확히 0.1% 는 통과(부동소수 끝자리로 걸리지 않음), 넘으면 걸림
    at = fl.cross_pair({"source": ES, "history": {"m": 100.1}}, _alt({"m": 100.0}))
    assert at[3] == 0.1 and not at[3] > at[4]
    assert fl.cross_pair({"source": ES, "history": {"m": 100.11}}, _alt({"m": 100.0}))[3] > 0.1
    assert fl.cross_pair({"source": ES, "history": {"m": 2.31}}, _alt({"m": 2.2}, scale="rate"))[3] == 0.11


def test_cross_check_holds_prev_alerts_once_then_recovers():
    prev = _hicp(REAL_ES)
    bad = dict(REAL_ES, **{"2026-10-01": 105.5})                       # Eurostat 10월이 FRED 와 0.7% 어긋남
    send, logs = _Send(), []
    d1 = _hicp(bad)
    assert fl.cross_check(d1, prev, [_alt(REAL_FRED)], NOON, logs.append, send) == ["eu.cpi_eu"]
    assert d1["economicIndicators"]["eu"]["cpi_eu"]["history"]["2026-10-01"] == 104.80    # 앞 값 유지
    st = d1["diagnostics"]["sourceCross"]["eu.cpi_eu"]
    assert st["period"] == "2026-10-01" and st["alertedAt"] and st["held"] and len(send.msgs) == 1
    # 다음 런도 어긋남 — 잎은 그대로, 같은 (잎, 기간)은 다시 알리지 않는다
    d2 = _hicp(bad)
    fl.cross_check(d2, d1, [_alt(REAL_FRED)], NIGHT, logs.append, send)
    assert d2["economicIndicators"]["eu"]["cpi_eu"] == d1["economicIndicators"]["eu"]["cpi_eu"] and len(send.msgs) == 1
    # 매시 런(거시 건너뜀 = 다른 원천 없음) — 판정 없이 상태만 잇는다
    d3 = _hicp(bad)
    assert fl.cross_check(d3, d2, [], NIGHT, logs.append, send) == [] and d3["diagnostics"]["sourceCross"]["eu.cpi_eu"]
    assert d3["economicIndicators"]["eu"]["cpi_eu"]["history"]["2026-10-01"] == 105.5          # 견주지 않은 런은 막지 않는다
    # 다시 맞으면 회복 한 줄 + 상태 지움
    d4 = _hicp(REAL_ES)
    fl.cross_check(d4, d3, [_alt(REAL_FRED)], NIGHT, logs.append, send)
    assert len(send.msgs) == 2 and send.msgs[-1][0] == "✅ 회복" and "sourceCross" not in d4.get("diagnostics", {})


def test_cross_check_new_period_alerts_again_and_send_failure_retries():
    prev = _hicp(REAL_ES)
    d1 = _hicp(dict(REAL_ES, **{"2026-10-01": 105.5}))
    fl.cross_check(d1, prev, [_alt(REAL_FRED)], NOON, lambda *_: None, lambda *a: False)   # 웹훅 실패 — 표식 안 찍음
    assert "alertedAt" not in d1["diagnostics"]["sourceCross"]["eu.cpi_eu"]
    send = _Send()
    d2 = _hicp(dict(REAL_ES, **{"2026-10-01": 105.5}))
    fl.cross_check(d2, d1, [_alt(REAL_FRED)], NOON, lambda *_: None, send)
    assert len(send.msgs) == 1                                                     # 다음 런에 다시 시도
    fred11 = dict(REAL_FRED, **{"2026-11-01": 104.15})
    d3 = _hicp(dict(REAL_ES, **{"2026-11-01": 99.0}), kind=None)                   # 11월 확정 · FRED 도 11월 — 새 기간
    fl.cross_check(d3, d2, [_alt(fred11)], NIGHT, lambda *_: None, send)
    assert len(send.msgs) == 2 and d3["diagnostics"]["sourceCross"]["eu.cpi_eu"]["period"] == "2026-11-01"


def test_apply_all_held_value_not_recorded_as_revision():
    prev = _hicp(REAL_ES)
    d = _hicp(dict(REAL_ES, **{"2026-10-01": 105.5}))
    fl.apply_all(d, prev, now=NIGHT, get=_get({}), log=lambda *_: None, alts=[_alt(REAL_FRED)], send=_Send())
    leaf = d["economicIndicators"]["eu"]["cpi_eu"]
    assert "revisions" not in leaf and leaf["history"]["2026-10-01"] == 104.80


def test_real_hicp_pair_no_false_positive():
    """2026-12-04 무키 조회 실제 값으로 판정 — EA(유로존 19개국 FRED vs 회원국 바뀌는 Eurostat) 최대 0.030%, DE 0%."""
    ea_es = {"2025-12": 100.63, "2026-01": 100.07, "2026-02": 100.71, "2026-03": 101.99, "2026-04": 103.04, "2026-05": 103.13,
             "2026-06": 103.02, "2026-07": 103.24, "2026-08": 103.69, "2026-09": 104.32, "2026-10": 104.8}
    ea_fr = {"2025-12": 100.62, "2026-01": 100.04, "2026-02": 100.7, "2026-03": 101.98, "2026-04": 103.02, "2026-05": 103.1,
             "2026-06": 103.0, "2026-07": 103.22, "2026-08": 103.66, "2026-09": 104.3, "2026-10": 104.77}
    for m in ea_es:
        r = fl.cross_pair({"source": ES, "history": {m: ea_es[m]}}, _alt({m: ea_fr[m]}))
        assert r[3] <= r[4], (m, r)


def test_fred_alt_only_when_fred_gave_this_run():
    assert ds.fred_alt({"source": "FRED:CP0000DEM086NEST", "history": {"2026-10-01": 1}}, "de", "cpi_de", ES)["kind"] == "확정"
    assert ds.fred_alt({"source": ES, "history": {"x": 1}}, "de", "cpi_de", ES) is None
    assert ds.fred_alt(None, "de", "cpi_de", ES) is None


# ── 한국 GDP 속보 → 잠정 (발표일을 적지 않고 신호로만) ─────────────────────────────
def _gdp(period, value, kind=None, rel=(), **kw):
    leaf = {"value": value, "period": period, "source": "ECOS:200Y102", "history": {period: value}, **kw}
    if kind:
        leaf["kind"] = kind
    return {"economicIndicators": {"kr": {"gdp_kr": leaf}},
            "economicCalendar": {"officialHistory": {"series": {"kr_gdp_qoq": [{"q": q, "a": value} for q in rel]}}}}


def test_gdp_current_quarter_without_signal_untagged():
    prev, d = _gdp("2026Q3", 1.0, rel=["2026-10-27"]), _gdp("2026Q3", 1.0, rel=["2026-10-27"])
    assert fl.tag_gdp_stage(d, prev, NOON) == 0 and "kind" not in d["economicIndicators"]["kr"]["gdp_kr"]


def test_gdp_new_quarter_is_flash_and_carried():
    d = _gdp("2026Q4", 0.5, rel=["2026-10-27"])
    fl.tag_gdp_stage(d, _gdp("2026Q3", 1.0), NOON)
    assert d["economicIndicators"]["kr"]["gdp_kr"]["kind"] == "속보"
    d2 = _gdp("2026Q4", 0.5, rel=["2026-10-27", "2027-01-22"])                       # 속보 발표 한 번 = 그대로 속보
    fl.tag_gdp_stage(d2, d, NOON)
    assert d2["economicIndicators"]["kr"]["gdp_kr"]["kind"] == "속보"
    fl.track_lifecycle(d2, d, NOON)                                                 # 꼬리표가 붙어 있어 「확정 교체(차이 0)」로 안 읽힌다
    assert "revised_from" not in d2["economicIndicators"]["kr"]["gdp_kr"]


def test_gdp_second_release_or_value_change_means_preliminary():
    # 같은 분기 두 번째 공식 발표(2026 실제: Q2 07-23 속보 · 09-08 잠정, 값은 0.6 그대로)
    prev = _gdp("2026Q2", 0.6, kind="속보", rel=["2026-07-23"])
    d = _gdp("2026Q2", 0.6, rel=["2026-07-23", "2026-09-08"])
    fl.tag_gdp_stage(d, prev, NOON)
    leaf = d["economicIndicators"]["kr"]["gdp_kr"]
    assert leaf["kind"] == "잠정" and "revised_from" not in leaf
    d2 = _gdp("2026Q2", 0.6, rel=["2026-07-23", "2026-09-08"])
    fl.tag_gdp_stage(d2, d, NOON)
    assert d2["economicIndicators"]["kr"]["gdp_kr"]["kind"] == "잠정"                 # 잇는다
    # 값이 바뀌면(수정) 공식 기록이 아직 없어도 잠정 + 속보와의 차이
    prev = _gdp("2026Q3", 1.0, kind="속보", rel=["2026-10-27"])
    d = _gdp("2026Q3", 1.1, rel=["2026-10-27"])
    fl.apply_all(d, prev, now=NIGHT, get=_get({}), log=lambda *_: None, send=_Send())
    leaf = d["economicIndicators"]["kr"]["gdp_kr"]
    assert leaf["kind"] == "잠정" and leaf["revised_from"]["kind"] == "속보" and leaf["revised_from"]["diff"] == 0.1
    assert leaf["revisions"][0]["from"] == 1.0                                       # 수정치 기록도 남는다


def test_gdp_gap_in_official_history_not_counted_as_preliminary():
    # 2025-Q4 는 공식 기록에 잠정(03-10) 한 줄뿐 — 첫 등장 기록이 없으면 꼬리표 없이 둔다
    d = _gdp("2025Q4", -0.2, rel=["2026-03-10"])
    assert fl.tag_gdp_stage(d, _gdp("2025Q4", -0.2), NOON) == 0


# ── 이어 쓰기 표식 — 판정표가 읽는 형식(preserved_reason · preserved) ────────────────────
def test_carry_markers_read_by_health_table():
    import datetime as _dt
    import data_sla
    d = {"stockNews": {"asOf": "2026-12-03T19:00:00+09:00", "items": {}, "preserved_reason": "carry"},
         "climate": {"enso": {"as_of": "2026-11-25", "phase": "x", "preserved_reason": "lane"}},
         "marketHalts": {"asOf": "2026-12-04T09:00:00+09:00", "active": [], "history": [], "preserved": True}}
    h = data_sla.build_health(d, today=_dt.date(2026, 12, 4), now=NOON, probe={}, prev_items={})
    it = {i["path"]: i for i in h["items"]}
    assert it["stockNews"]["state"] == "ok" and it["stockNews"]["carryLabel"].startswith("이어 씀")
    assert it["climate.enso"]["state"] == "ok" and it["climate.enso"]["carryLabel"].startswith("이어 씀")
    assert it["marketHalts"]["state"] == "preserved"
