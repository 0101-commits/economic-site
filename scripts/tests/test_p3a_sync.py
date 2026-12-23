"""점검 판 3 1 · 2 · 6단계 — 시장별 거래일 칸 이름 · 잎 단위 병합 · 주인 표 회귀 시험.

재현: 시세 11종 멈춤(새 브렌트 90.5 → 91.33), 코스피 가짜 12-04 칸(12/2 종가 5,348.86), S&P 「12-04」 7,373.88 고정,
닛케이 12/3 칸 사라짐, 코스닥 등락 00:13 12/2 되돌아감, 코스피 자정 원천 시각 거꾸로(토스 수집 시각 ↔ 네이버 체결 시각).
고정 시각 00:30 · 08:59 · 09:01 · 23:40 KST (2026-12-04 금).
"""
import copy
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import fetch_data as fd  # noqa: E402
import market_dates as md  # noqa: E402
import merge_newer as mn  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))


def at(day, hm):
    h, m = map(int, hm.split(":"))
    return dt.datetime(2026, 12, day, h, m, tzinfo=KST)


@pytest.mark.parametrize("hm, want", [
    #          KR            US            JP            CN            HK            FX            CMDTY
    ("00:30", ("2026-12-03", "2026-12-03", "2026-12-03", "2026-12-03", "2026-12-03", "2026-12-03", "2026-12-03")),
    ("08:59", ("2026-12-03", "2026-12-03", "2026-12-03", "2026-12-03", "2026-12-03", "2026-12-03", "2026-12-04")),
    ("09:01", ("2026-12-04", "2026-12-03", "2026-12-04", "2026-12-03", "2026-12-03", "2026-12-04", "2026-12-04")),
    ("23:40", ("2026-12-04", "2026-12-04", "2026-12-04", "2026-12-04", "2026-12-04", "2026-12-04", "2026-12-04")),
])
def test_session_date_fixed_clocks(hm, want):
    got = tuple(md.session_date(m, at(4, hm)) for m in ("KR", "US", "JP", "CN", "HK", "FX", "CMDTY"))
    assert got == want


def test_session_date_holidays_and_weekend():
    assert md.session_date("KR", at(25, "10:00")) == "2026-12-24"            # 성탄절 휴장(worker.js KR_HOLIDAYS)
    assert md.session_date("US", at(26, "10:00")) == "2026-12-24"            # 뉴욕 12/25 휴장 · 토요일
    assert md.session_date("CMDTY", at(6, "09:00")) == "2026-12-04"          # 토요일 19:00 ET = 직전 금요일
    assert md.session_date("CMDTY", at(7, "09:00")) == "2026-12-07"          # 일요일 19:00 ET(18:00 뒤) = 월요일 거래일
    assert md.session_date("FX", at(6, "08:00")) == "2026-12-04"             # 주말 = 직전 금요일


def _kospi(hist, spot):
    return {"indices": {"KOSPI": spot}, "fx": {}, "commodities": {}, "history": {"indices": {"KOSPI": hist}}}


def test_no_fake_kospi_cell_after_midnight():
    hist = [{"date": "2026-12-02", "close": 5348.86}, {"date": "2026-12-03", "close": 5518.27}]
    # 자정 넘어 야후가 준 12/2 종가(원천 시각 12/2) — 칸을 만들지도, 12/3 종가를 덮지도 않는다
    d = _kospi(copy.deepcopy(hist), {"price": 5348.86, "change": 1.22, "srcAt": "2026-12-02T15:30:00+09:00"})
    fd._reconcile_history_with_spot(d, at(4, "00:12"))
    assert d["history"]["indices"]["KOSPI"] == hist
    # 원천 시각을 모르는 값도 장 전엔 건드리지 않는다
    d = _kospi(copy.deepcopy(hist), {"price": 5348.86, "change": 1.22})
    fd._reconcile_history_with_spot(d, at(4, "00:12"))
    assert d["history"]["indices"]["KOSPI"] == hist
    # 이미 붙은 가짜 12-04 칸은 장 전에 지운다, 09:01 뒤 새 값은 12-04 칸
    d = _kospi(copy.deepcopy(hist) + [{"date": "2026-12-04", "close": 5348.86}], {"price": 5518.27, "change": 3.45})
    fd._reconcile_history_with_spot(d, at(4, "08:59"))
    assert d["history"]["indices"]["KOSPI"][-1] == {"date": "2026-12-03", "close": 5518.27}
    d = _kospi(copy.deepcopy(hist), {"price": 5600.0, "change": 1.5, "srcAt": "2026-12-04T09:00:40+09:00"})
    fd._reconcile_history_with_spot(d, at(4, "09:01"))
    assert d["history"]["indices"]["KOSPI"][-1] == {"date": "2026-12-04", "close": 5600.0}


def test_us_session_one_cell_at_2340_and_overnight():
    hist = [{"date": "2026-12-02", "close": 7401.26}, {"date": "2026-12-03", "close": 7395.36}]
    d = {"indices": {"SP500": {"price": 7408.0, "change": 0.1, "srcAt": "2026-12-04T01:05:00+09:00"}},
         "history": {"indices": {"SP500": copy.deepcopy(hist)}}}
    fd._reconcile_history_with_spot(d, at(4, "01:10"))                       # 뉴욕 12/3 장중 = 12-03 칸 하나
    assert [p["date"] for p in d["history"]["indices"]["SP500"]] == ["2026-12-02", "2026-12-03"]
    assert d["history"]["indices"]["SP500"][-1]["close"] == 7408.0
    d["indices"]["SP500"].update(price=7420.0, srcAt="2026-12-04T23:39:00+09:00")
    fd._reconcile_history_with_spot(d, at(4, "23:40"))                       # 뉴욕 12/4 09:40 = 새 칸
    assert d["history"]["indices"]["SP500"][-1] == {"date": "2026-12-04", "close": 7420.0}


def test_asia_cells_by_local_session_and_carry():
    fresh = [{"date": "2026-12-01", "close": 60355.85}, {"date": "2026-12-02", "close": 60632.73}]
    run1 = {"indices": {"Nikkei": {"price": 61500.0, "change": 1.4, "srcAt": "2026-12-03T15:45:00+09:00"}},
            "history": {"indices": {"Nikkei": copy.deepcopy(fresh)}}}
    fd._reconcile_history_with_spot(run1, at(4, "00:30"))
    assert run1["history"]["indices"]["Nikkei"][-1] == {"date": "2026-12-03", "close": 61500.0}
    # 다음 런 — 원천 일봉이 12/3 을 또 빠뜨려도 직전 빌드 칸을 잇고 12/4 칸을 붙인다
    run2 = {"indices": {"Nikkei": {"price": 62095.84, "change": 0.76, "srcAt": "2026-12-04T09:59:00+09:00"}},
            "history": {"indices": {"Nikkei": copy.deepcopy(fresh)}}}
    fd._reconcile_history_with_spot(run2, at(4, "10:00"), prev=run1)
    assert [p["date"] for p in run2["history"]["indices"]["Nikkei"]] == ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
    # 상하이 12/3 종가가 「12-04」로 붙은 칸 — 상하이 09:22(장 전)엔 지우고 12-03 칸으로
    sh = {"indices": {"Shanghai": {"price": 3664.02, "change": -0.16, "srcAt": "2026-12-03T16:00:29+09:00"}},
          "history": {"indices": {"Shanghai": [{"date": "2026-12-02", "close": 3667.75}, {"date": "2026-12-04", "close": 3664.02}]}}}
    fd._reconcile_history_with_spot(sh, at(4, "10:22"))
    assert sh["history"]["indices"]["Shanghai"][-1] == {"date": "2026-12-03", "close": 3664.02}


def _doc(ts, brent, extra=None):
    d = {"lastUpdated": ts, "indices": {}, "fx": {}, "commodities": {"Brent": brent},
         "history": {"commodities": {"Brent": [{"date": "2026-12-02", "close": 92.0}, {"date": "2026-12-03", "close": brent["price"]}]}}}
    d.update(extra or {})
    return d


def test_brent_freeze_full_run_keeps_new_quote():
    """매시 런(주인) 새 브렌트 90.5 가 경량 런이 실어 나른 옛 91.33 으로 바뀌지 않는다(12-03 21:30~07:12 멈춤)."""
    run = _doc("2026-12-03T22:07:00+09:00", {"price": 90.5, "change": -1.0, "srcAt": "2026-12-03T22:08:00+09:00"})
    origin = _doc("2026-12-03T22:30:00+09:00", {"price": 91.33, "change": 0.1, "srcAt": "2026-12-03T21:30:00+09:00"})
    out = mn.merge(run, origin, this_run="full", now=at(3, "22:31"))
    assert out["commodities"]["Brent"]["price"] == 90.5
    assert out["history"]["commodities"]["Brent"][-1]["close"] == 90.5
    assert out["lastUpdated"] == "2026-12-03T22:30:00+09:00"


def test_brent_light_retry_takes_owner_value():
    run = _doc("2026-12-03T22:40:00+09:00", {"price": 91.33, "change": 0.1, "srcAt": "2026-12-03T21:30:00+09:00"})
    origin = _doc("2026-12-03T22:07:00+09:00", {"price": 90.5, "change": -1.0, "srcAt": "2026-12-03T22:08:00+09:00"})
    assert mn.merge(run, origin, this_run="light", now=at(3, "22:41"))["commodities"]["Brent"]["price"] == 90.5
    # 원천 시각이 없어도 — 경량 런은 브렌트의 주인도 보조도 아니라 origin(매시 런이 올린 값)을 따른다
    run = _doc("2026-12-03T22:40:00+09:00", {"price": 91.33, "change": 0.1})
    origin = _doc("2026-12-03T22:07:00+09:00", {"price": 90.5, "change": -1.0})
    assert mn.merge(run, origin, this_run="light", now=at(3, "22:41"))["commodities"]["Brent"]["price"] == 90.5
    # 매시 런(주인)이 재시도하면 시각을 몰라도 제 값을 지킨다
    run, origin = origin, run
    assert mn.merge(run, origin, this_run="full", now=at(3, "22:41"))["commodities"]["Brent"]["price"] == 90.5


def test_sp500_stuck_cell_not_revived_by_merge():
    """origin 이력 끝 「12-04」 7,373.88(장 전 칸) 이 병합으로 다시 늘지 않고, 끝 칸 = 이긴 현재가."""
    hist_o = [{"date": "2026-12-02", "close": 7401.26}, {"date": "2026-12-03", "close": 7395.36}, {"date": "2026-12-04", "close": 7373.88}]
    hist_r = [{"date": "2026-12-02", "close": 7401.26}, {"date": "2026-12-03", "close": 7400.0}]
    run = {"lastUpdated": "2026-12-04T01:07:00+09:00", "indices": {"SP500": {"price": 7400.0, "change": 0.0, "srcAt": "2026-12-04T00:50:00+09:00"}},
           "fx": {}, "commodities": {}, "history": {"indices": {"SP500": hist_r}}}
    origin = {"lastUpdated": "2026-12-04T01:20:00+09:00", "indices": {"SP500": {"price": 7408.0, "change": 0.1, "srcAt": "2026-12-04T01:19:00+09:00"}},
              "fx": {}, "commodities": {}, "history": {"indices": {"SP500": hist_o}}}
    out = mn.merge(run, origin, this_run="full", now=at(4, "01:21"))
    assert out["indices"]["SP500"]["price"] == 7408.0
    assert out["history"]["indices"]["SP500"][-1] == {"date": "2026-12-03", "close": 7408.0}


def test_owner_table_matches_light_run():
    for cat, keys in (("indices", fd._LIGHT_INDICES), ("fx", fd._LIGHT_FX), ("commodities", fd._LIGHT_COMMODITIES)):
        light = {k for k, _ in keys}
        assert light <= set(mn.LIGHT_OWNED[cat])
        assert set(mn.LIGHT_OWNED[cat]) - light <= {"EURKRW", "JPYKRW"}      # 경량 런이 다시 계산하는 교차 환율
    assert "SOX" in mn.LIGHT_OWNED["indices"] and mn.owner("commodities", "Brent") == ("full", None)


def test_kospi_midnight_cross_source_keeps_official():
    """23:58 토스 스냅샷(수집 시각 20:15:00, +3.17%) ↔ 00:01 네이버(체결 20:05:40, +3.45% 공식 기준) — 시각만으로 고르지 않는다."""
    data = {"lastUpdated": "2026-12-04T00:01:00+09:00", "fx": {}, "commodities": {},
            "indices": {"KOSPI": {"price": 5518.27, "change": 3.45, "srcAt": "2026-12-03T20:05:40+09:00"}}}
    prev = {"lastUpdated": "2026-12-03T23:58:00+09:00", "fx": {}, "commodities": {},
            "indices": {"KOSPI": {"price": 5518.27, "change": 3.17, "srcAt": "2026-12-03T20:15:00+09:00"}}}
    assert mn.keep_newer_leaves(data, prev, "full", strict=True) == []
    assert data["indices"]["KOSPI"]["change"] == 3.45


def test_strict_keep_uses_same_source_time():
    data = {"lastUpdated": "2026-12-04T10:07:00+09:00", "fx": {}, "commodities": {},
            "indices": {"SOX": {"price": 9900.0, "change": 1.0, "srcAt": "2026-12-04T06:00:00+09:00"}}}
    prev = {"lastUpdated": "2026-12-04T10:05:00+09:00", "fx": {}, "commodities": {},
            "indices": {"SOX": {"price": 10002.29, "change": 3.92, "srcAt": "2026-12-04T07:15:59+09:00"}}}
    assert mn.keep_newer_leaves(data, prev, "full", strict=True) == [("indices", "SOX")]
    assert data["indices"]["SOX"]["price"] == 10002.29


def test_kr_session_date_before_open(monkeypatch):
    cal = {"marketCalendarKr": {"today": {"date": "2026-12-04", "open": True}, "previousBusinessDay": {"date": "2026-12-03"}}}
    monkeypatch.setattr(fd, "_toss_snapshot", lambda *a, **k: cal)
    assert fd._kr_session_date(at(4, "00:13")) == "2026-12-03"               # 토스 12/3 코스닥 목록이 「오늘」로 통과
    assert fd._kr_session_date(at(4, "09:01")) == "2026-12-04"
    monkeypatch.setattr(fd, "_toss_snapshot", lambda *a, **k: None)
    assert fd._kr_session_date(at(4, "08:59")) == "2026-12-03"


def test_fx_cross_source_times():
    fxd = {"USDKRW": {"rate": 1315.18, "srcAt": "2026-12-04T10:22:16+09:00"},
           "EURUSD": {"rate": 1.0821, "srcAt": "2026-12-04T09:02:31+09:00"},
           "USDJPY": {"rate": 160.96, "srcAt": "2026-12-04T10:22:10+09:00"},
           "EURKRW": {"rate": 1.0, "change": 0.0}, "JPYKRW": {"rate": 1.0, "change": 0.0}}
    fd._fx_cross(fxd, None)                                                   # 야후 유로·원 없음 → 교차값 + 옛 다리 시각
    assert fxd["EURKRW"] == {"rate": round(1315.18 * 1.0821, 2), "change": None, "srcAt": "2026-12-04T09:02:31+09:00"}
    assert fxd["JPYKRW"]["srcAt"] == "2026-12-04T10:22:10+09:00"
    fd._fx_cross(fxd, {"price": 1424.0, "change": -0.2, "srcAt": "2026-12-04T10:21:00+09:00"})
    assert fxd["EURKRW"] == {"rate": 1424.0, "change": -0.2, "srcAt": "2026-12-04T10:21:00+09:00"}


def test_origin_newer_merge_independent_of_clock():
    """시각 없는 잎 + 장 전 · 주말 시각에도 origin 현재가를 이력 끝 칸에 옮긴다(시계에 따라 결과가 갈리지 않게)."""
    def doc(ts, v):
        return {"lastUpdated": ts, "indices": {"KOSPI": {"price": v, "change": 0.1}}, "fx": {}, "commodities": {},
                "history": {"indices": {"KOSPI": [{"date": "2026-12-02", "close": 1.0}, {"date": "2026-12-03", "close": v}]}}}
    for now in (at(5, "12:00"), at(4, "08:30"), at(4, "11:00")):
        out = mn.merge(doc("2026-12-04T10:08:00+09:00", 100.0), doc("2026-12-04T10:26:00+09:00", 200.0), this_run="full", now=now)
        assert out["indices"]["KOSPI"]["price"] == 200.0 and out["history"]["indices"]["KOSPI"][-1]["close"] == 200.0


def test_index_snapshot_fallback_kst_today_only(monkeypatch):
    """자정 넘어 12/3 20:15 토스 지수 스냅샷(+3.17%)이 「직전 거래일」로 통과해 공식 체인을 막지 않는다."""
    snap = {"generatedAt": "2026-12-03T20:15:00+09:00",
            "indices": {"KOSPI": {"price": 5518.27, "change": 3.17, "asOf": "2026-12-03"}}}
    src = open(os.path.join(os.path.dirname(__file__), "..", "fetch_data.py"), encoding="utf-8").read()
    i = src.index("_snap_idx = (_toss_snapshot(max_age_hours=12)")
    assert 'datetime.now(KST).strftime("%Y-%m-%d")' in src[i:i + 300]
    assert snap["indices"]["KOSPI"]["asOf"] != at(4, "00:30").strftime("%Y-%m-%d")


def test_light_retry_keeps_full_owned_top_level(tmp_path, monkeypatch):
    """일일 런(11:35:54)이 넣은 도쿄 물가 · 장중 시장 폭 · 두바이 출처가 그 뒤 경량 런(옛 바탕, lastUpdated 11:38:47) 재시도로
    지워지지 않는다(2026-12-04 72b7e7b1e → c8e34c2d8). 경량 런 몫(시세 · 등락 목록 · 그 출처)은 경량 런 것."""
    import json
    base = {"lastUpdated": "2026-12-04T11:20:00+09:00", "indices": {"KOSPI": {"price": 5600.0, "change": 1.0}},
            "fx": {}, "commodities": {}, "history": {},
            "economicIndicators": {"jp": {"cpi_jp": {"value": 2.3}}},
            "oldOnly": {"x": 1},
            "stockMovers": {"kospiGainers": [{"code": "000001", "as_of": "2026-12-04"}]},
            "sources": {"commodity_Dubai": "FRED POILDUBUSDM (두바이 현물유, 월간)", "stockMovers.kospiGainers": "옛"},
            "diagnostics": {"toss": {"generatedAt": "2026-12-04T11:00:00+09:00"}, "readValues": {"filled": 1}}}
    daily = json.loads(json.dumps(base))
    daily.update(lastUpdated="2026-12-04T11:35:54+09:00", marketBreadthIntraday={"kospi": {"up": 318, "down": 534}})
    daily["economicIndicators"]["jp"]["cpi_tokyo_jp"] = {"value": 2.1, "kind": "속보"}
    daily["sources"]["commodity_Dubai"] = "오피넷 국제유가 일별(비공식 페이지) + FRED POILDUBUSDM 월평균"
    daily["diagnostics"]["readValues"] = {"filled": 2}
    daily.pop("oldOnly")
    light = json.loads(json.dumps(base))
    light.update(lastUpdated="2026-12-04T11:38:47+09:00")
    light["indices"]["KOSPI"] = {"price": 5610.0, "change": 1.2, "srcAt": "2026-12-04T11:38:30+09:00"}
    light["stockMovers"]["kospiGainers"] = [{"code": "000002", "as_of": "2026-12-04"}]
    light["sources"]["stockMovers.kospiGainers"] = "토스증권 Open API"
    light["diagnostics"]["toss"] = {"generatedAt": "2026-12-04T11:30:00+09:00"}
    rp, op, out = (tmp_path / n for n in ("r.json", "o.json", "out.json"))
    rp.write_text(json.dumps(light), encoding="utf-8")
    op.write_text(json.dumps(daily), encoding="utf-8")
    monkeypatch.setenv("FETCH_LIGHT", "1")
    mn.main(str(rp), str(op), str(out))
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got["economicIndicators"]["jp"]["cpi_tokyo_jp"] == {"value": 2.1, "kind": "속보"}
    assert got["marketBreadthIntraday"] == {"kospi": {"up": 318, "down": 534}}
    assert "oldOnly" not in got                                                # origin 이 뺀 칸은 뺀다
    assert got["sources"]["commodity_Dubai"].startswith("오피넷")
    assert got["diagnostics"]["readValues"] == {"filled": 2}
    # 경량 런 몫은 경량 런 것
    assert got["indices"]["KOSPI"]["price"] == 5610.0 and got["lastUpdated"] == "2026-12-04T11:38:47+09:00"
    assert got["stockMovers"]["kospiGainers"][0]["code"] == "000002"
    assert got["sources"]["stockMovers.kospiGainers"] == "토스증권 Open API"
    assert got["diagnostics"]["toss"]["generatedAt"] == "2026-12-04T11:30:00+09:00"


def test_light_top_matches_light_build(tmp_path, monkeypatch):
    """경량 빌드를 실제로 돌려 바뀐 맨 위 칸 · 출처 · 진단 항목이 주인 표(LIGHT_TOP · SHARED) 안인지."""
    import json
    import types
    D = "2026-12-04"
    rows = lambda mk, s: [{"name": f"종목{i}", "code": f"00000{i}", "price": 1000.0 + i, "chg": s * (1.0 + i),
                           "vol": 50000.0 + i, "market": mk, "as_of": D} for i in range(5)]
    snap = {"generatedAt": "2026-12-04T11:30:00+09:00",
            "stockMovers": {"kospiGainers": rows("KOSPI", 1), "kospiLosers": rows("KOSPI", -1),
                            "kosdaqGainers": rows("KOSDAQ", 1), "kosdaqLosers": rows("KOSDAQ", -1)},
            "etfMovers": {"etfGainers": rows("ETF", 1), "etfLosers": rows("ETF", -1)},
            "rankings": {"tradingAmount": [{"name": "A", "code": "000660", "amount": 4.9e12, "as_of": D}]},
            "stockData": [{"code": "005930"}]}
    prev = {"lastUpdated": "2026-12-04T11:00:00+09:00", "historyVersion": "2026-12-04T09:05:00+09:00",
            "indices": {k: {"price": 100.0, "change": 0.0} for k, _ in fd._LIGHT_INDICES},
            "fx": {k: {"rate": 100.0, "change": 0.0} for k in ("USDKRW", "EURUSD", "USDJPY", "EURKRW", "JPYKRW")},
            "commodities": {k: {"price": 100.0, "change": 0.0} for k, _ in fd._LIGHT_COMMODITIES},
            "history": {}, "economicIndicators": {"jp": {}}, "yieldCurve": {}, "news": [1],
            "sources": {"commodity_Dubai": "FRED", "fx": "er-api"}, "diagnostics": {"readValues": {}},
            "marketHalts": {"active": [], "history": [], "kindRead": "ok"}}
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data.json").write_text(json.dumps(prev), encoding="utf-8")
    monkeypatch.setattr(fd, "fetch_yf", lambda sym: {"price": 101.0, "change": 1.0, "srcAt": "2026-12-04T11:39:00+09:00"})
    monkeypatch.setattr(fd, "_toss_snap_cache", {"loaded": True, "data": snap})
    monkeypatch.setattr(fd, "_kr_session_date", lambda now=None: D)
    monkeypatch.setitem(sys.modules, "naver_realtime", types.SimpleNamespace(
        quote=lambda t: {"value": 5600.0, "changePct": 1.1, "asOf": "2026-12-04T11:39:00+09:00", "live": True}))
    monkeypatch.setitem(sys.modules, "market_halts", types.SimpleNamespace(
        detect_market_halts=lambda d, p: {"active": [], "history": [], "kindRead": "ok"}))
    fd.run_light_build()
    out = json.loads((tmp_path / "data.json").read_text(encoding="utf-8"))
    part = json.loads((tmp_path / "parts" / "light.json").read_text(encoding="utf-8"))
    assert mn.with_light(prev, part) == out                    # 경량 런 몫 파일만으로 같은 본이 된다
    changed = {k for k in set(out) | set(prev) if out.get(k) != prev.get(k)}
    assert changed - set(mn.SHARED) <= mn.LIGHT_TOP | set(mn.SPOT) | set(mn.SNAP) | {"lastUpdated"}, changed
    assert {"stockMovers", "etfMovers", "indices", "lastUpdated"} <= changed                 # 시험이 경량 경로를 실제로 탔다
    for blk, owned in mn.SHARED.items():
        diff = {e for e in set(out.get(blk, {})) | set(prev.get(blk, {})) if out.get(blk, {}).get(e) != prev.get(blk, {}).get(e)}
        assert diff and all(owned(e) for e in diff), (blk, diff)
