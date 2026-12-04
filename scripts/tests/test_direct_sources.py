"""3·5단계 직접 원천 — Eurostat 속보 · 일별 금리 · 관세청 잠정(문서 모양 고정본으로 파서 고정). 실호출 없음."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import direct_sources as ds  # noqa: E402

DOC = {"dimension": {"geo": {"category": {"index": {"EA": 0, "DE": 1}}},
                     "time": {"category": {"index": {"2026-10": 0, "2026-11": 1}}}},
       "value": {"0": 104.8, "1": 104.15, "2": 103.84, "3": 103.24}, "status": {"1": "e", "3": "e"}}


def test_hicp_flash_tag_and_chart():
    g = ds.parse_eurostat_hicp(DOC)
    assert g["EA"]["obs"][-1] == ("2026-11", 104.15) and g["EA"]["flash"] == {"2026-11"}
    base = {"period": "2026-10-01", "history": {"2025-01-01": 99.0, "2026-10-01": 104.77}}
    n = ds.merge_hicp_node(base, g["EA"], None, "x")
    assert n["kind"] == "속보" and n["period"] == "2026-11-01" and n["history"]["2025-01-01"] == 99.0


def test_hicp_final_replaces_flash_and_keeps_diff():
    geo = {"obs": [("2026-11", 104.2)], "flash": set()}
    prev = {"period": "2026-11-01", "value": 104.15, "kind": "속보"}
    n = ds.merge_hicp_node(None, geo, prev, "x")
    assert "kind" not in n and n["revised_from"]["diff"] == 0.05


def test_hicp_older_than_base_rejected():
    assert ds.merge_hicp_node({"period": "2027-01-01"}, {"obs": [("2026-11", 1)], "flash": set()}, None, "x") is None


def test_effr_tga_curve_parsers():
    assert ds.parse_effr({"refRates": [{"effectiveDate": "2026-12-02", "type": "EFFR", "percentRate": 3.89}]}) == [("2026-12-02", 3.89)]
    assert ds.parse_tga({"data": [{"record_date": "2026-12-02", "open_today_bal": "944665"}]}) == [("2026-12-02", 944665.0)]
    d, v = ds.parse_treasury_curve({"current": {"Date": "12/03/2026", "10 Yr": "5.08", "2 Yr": "4.86"}})
    assert d == "2026-12-03" and v["10Y"] == 5.08


def test_extend_curve_newer_only_and_jump_guard():
    c = {"current": [None] * 10, "series": [{"tenor": "10Y", "data": [{"date": "2026-12-02", "value": 5.07}]},
                                            {"tenor": "2Y", "data": [{"date": "2026-12-02", "value": 3.5}]}]}
    assert ds.extend_us_curve(c, ("2026-12-03", {"10Y": 5.08, "2Y": 4.86}))
    assert c["series"][0]["data"][-1]["value"] == 5.08 and len(c["series"][1]["data"]) == 1   # 2Y 는 1.36%p 점프 → 거부


XML = """<response><header><resultCode>00</resultCode></header><body><items>
<item><priodYear>2026</priodYear><priodMon>11</priodMon><priodDt>2026.11.01~2026.11.20</priodDt>
<itemUsdAmt00>77,400,000</itemUsdAmt00><itemUsdAmt01>1000</itemUsdAmt01></item>
<item><priodYear>2026</priodYear><priodMon>10</priodMon><priodDt>2026.10.01~2026.10.31</priodDt>
<itemUsdAmt00>115409957</itemUsdAmt00></item></items></body></response>"""


def test_customs_partial_and_full():
    c = ds.parse_customs_exports(XML)
    assert (c["month"], c["day_to"], c["total"]) == (11, 20, 77400000.0)
    node = {"value": 115409957000, "period": "2026-10-01", "history": {"2026-10-01": 115409957000}}
    out = ds.merge_customs_exports(node, c)
    assert out["kind"] == "1~20일 잠정" and out["period"] == "2026-11-01" and "2026-11-01" not in out["history"]
    full = dict(c, day_to=30)
    assert ds.merge_customs_exports(node, full)["history"]["2026-11-01"] == 77400000000
    same = dict(c, month=10)
    assert ds.merge_customs_exports(node, same) is node   # 같은 달은 ECOS 확정 유지


def test_customs_rejects_entities_and_no_key():
    assert ds.parse_customs_exports("<!DOCTYPE x [<!ENTITY a 'b'>]><r/>") is None
    assert ds.fetch_customs_exports("", "202611", "202611") is None


def test_customs_month_with_year_prefix():
    """실응답 priodMon 이 「2026.11」 꼴이어도 월 11 로 읽는다(202611 월 → history 키 「2026-202611-01」 오염 방지)."""
    x = ("<response><header><resultCode>00</resultCode></header><body><items><item><priodYear>2026</priodYear>"
         "<priodMon>2026.11</priodMon><priodDt>2026.11.01 ~ 2026.11.20</priodDt><itemUsdAmt00>1,000</itemUsdAmt00></item></items></body></response>")
    c = ds.parse_customs_exports(x)
    assert c["year"] == 2026 and c["month"] == 11 and c["day_to"] == 20


def test_customs_repairs_polluted_node():
    bad = {"value": 1, "period": "2026-202611-01", "kind": "잠정", "final_period": "2026-10-01",
           "history": {"2026-09-01": 5, "2026-10-01": 6, "2026-202611-01": 7}}
    out = ds.merge_customs_exports(bad, {"year": 2026, "month": 11, "day_to": 20, "total": 9})
    assert out["period"] == "2026-11-01" and "2026-202611-01" not in out["history"]


def test_dubai_source_label_keeps_opinet():
    import fetch_data as fd
    assert "오피넷" in fd._dubai_source_label({"price": 88, "unofficial": True})
    assert fd._dubai_source_label({"price": 111}).startswith("FRED POILDUBUSDM")
