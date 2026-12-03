import os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import fetch_fundamentals as ff


def test_etf_excluded_and_us_loop(tmp_path, monkeypatch):
    cfg = tmp_path / "c.json"
    cfg.write_text('{"tracking":{"items":['
        '{"symbol":"360750","market":"KR","secType":"etf"},'
        '{"symbol":"005930","market":"KR","name":"삼성전자"},'
        '{"symbol":"AAPL","market":"US"}]}}', encoding="utf-8")
    monkeypatch.setattr(ff, "CFG_PATH", str(cfg))
    monkeypatch.setattr(ff, "OUT_PATH", str(tmp_path / "f.json"))
    monkeypatch.setattr(ff, "DART_KEY", "")
    monkeypatch.setattr(ff.time, "sleep", lambda s: None)
    kr, us = ff.load_symbols()
    assert [k["code"] for k in kr] == ["005930"] and us == {"AAPL": "AAPL"}

    class T:
        info = {"trailingPE": 30.5, "returnOnEquity": 0.5}
        calendar = {"Earnings Date": ["2026-10-30"]}
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=lambda s: T()))
    ff.main()
    import json
    out = json.load(open(ff.OUT_PATH, encoding="utf-8"))
    assert out["us"]["AAPL"]["per"] == 30.5 and out["us"]["AAPL"]["earningsDate"] == "2026-10-30"
    assert out["kr"] == {}


def test_zero_targets_keep_previous(tmp_path, monkeypatch):
    """대상 0 런(관심목록 ETF 뿐 + 배당·실적 일정 대상이 빈 런)이 직전 KR 값을 지우지 않는다(10/25~11/4 실측 회귀)."""
    import json
    cfg = tmp_path / "c.json"
    cfg.write_text('{"tracking":{"items":[{"symbol":"360750","market":"KR","secType":"etf"}]}}', encoding="utf-8")
    out_path = tmp_path / "f.json"
    out_path.write_text(json.dumps({"kr": {"005930": {"name": "삼성전자", "eps": 1}},
                                    "corpMap": {"005930": "00126380"}}), encoding="utf-8")
    data_path = tmp_path / "d.json"
    data_path.write_text('{"corpEvents":{"items":[],"targets":0,"corpMap":{}}}', encoding="utf-8")
    monkeypatch.setattr(ff, "CFG_PATH", str(cfg))
    monkeypatch.setattr(ff, "OUT_PATH", str(out_path))
    monkeypatch.setattr(ff, "DATA_PATH", str(data_path))
    monkeypatch.setattr(ff, "DART_KEY", "")
    ff.main()
    out = json.load(open(out_path, encoding="utf-8"))
    assert out["kr"] == {"005930": {"name": "삼성전자", "eps": 1}}
    assert out["corpMap"] == {"005930": "00126380"}


def _row(fs, nm, amt):
    return {"fs_div": fs, "account_nm": nm, "thstrm_amount": amt}


def test_kr_net_income_dart_names(monkeypatch):
    """DART 주요계정 순이익 이름은 「당기순이익(손실)」 — 순이익 · EPS · ROE 가 비던 결함(2026-12-03 실측 8종목 전부 null)."""
    fin = [  # 2025 삼성전자 사업보고서 응답 모양(연결 + 개별, 같은 이름이 두 번, 법인세차감전 순이익이 먼저)
        _row("CFS", "매출액", "333,605,938,000,000"), _row("CFS", "영업이익", "43,601,051,000,000"),
        _row("CFS", "법인세차감전 순이익", "49,481,471,000,000"),
        _row("CFS", "당기순이익(손실)", "45,206,805,000,000"), _row("CFS", "당기순이익(손실)", "45,206,805,000,000"),
        _row("CFS", "자본총계", "436,320,337,000,000"), _row("CFS", "부채총계", "130,621,773,000,000"),
        _row("OFS", "당기순이익(손실)", "33,686,601,000,000"),
    ]

    def fake(endpoint, **p):
        if endpoint == "fnlttSinglAcnt.json":
            return {"list": fin if p["bsns_year"] == "2025" else []}
        if endpoint == "stockTotqySttus.json":
            return {"list": [{"se": "보통주", "distb_stock_co": "5,000,000,000"}]}
        return {"list": [{"se": "주당 현금배당금(원)", "thstrm": "1,446"}]}
    monkeypatch.setattr(ff, "dart_get", fake)
    monkeypatch.setattr(ff.time, "sleep", lambda s: None)
    out = ff.fetch_kr_one("00126380", "005930", "삼성전자", 2026)
    assert out["year"] == 2025 and out["netIncome"] == 45206805000000      # 연결 · 법인세차감전 아님
    assert out["eps"] == round(45206805000000 / 5e9, 2) and out["roe"] == 10.4 and out["dps"] == 1446
    assert ff.pick_account({"당기순손익": 5.0}, "당기순이익", prefix=("당기순이익", "당기순손익")) == 5.0
    assert ff.pick_account({"법인세차감전 순이익": 5.0}, "당기순이익", prefix=("당기순이익",)) is None


def test_rankings_targets_keep_and_recheck(tmp_path, monkeypatch):
    """대상 = 시가총액 · 거래대금 상위 주식(ETF · 우선주 뺌). 빠진 종목은 KEEP_DAYS 안이면 잇고, 며칠 안에 받은 종목은 다시 받지 않는다."""
    import json
    from datetime import datetime
    today = datetime.now(ff.KST).date().isoformat()
    cfg = tmp_path / "c.json"
    cfg.write_text('{"tracking":{"items":[]}}', encoding="utf-8")
    data = {"rankingsKr": {
        "marketCap": {"kospi": [{"code": "005930", "name": "삼성전자", "type": "STOCK"},
                                {"code": "005935", "name": "삼성전자우", "type": "STOCK"}],
                      "kosdaq": [{"code": "247540", "name": "에코프로비엠", "type": "STOCK"}]},
        "tradingAmount": [{"code": "069500", "name": "KODEX 200", "type": "ETF"},
                          {"code": "000660", "name": "SK하이닉스", "type": "STOCK"}]}}
    (tmp_path / "d.json").write_text(json.dumps(data), encoding="utf-8")
    out_p = tmp_path / "f.json"
    out_p.write_text(json.dumps({
        "kr": {"000660": {"name": "SK하이닉스", "netIncome": 1.0, "fetchedAt": today},     # 오늘 받음 → 다시 안 받음
               "111111": {"name": "빠진종목", "fetchedAt": today},                          # 대상 밖이지만 최근 → 잇는다
               "222222": {"name": "오래된종목", "fetchedAt": "2020-01-01"}},                # 오래됨 → 뺀다
        "corpMap": {"005930": "00126380", "000660": "00164779", "247540": "01160363",
                    "111111": "1", "222222": "2"}}), encoding="utf-8")
    monkeypatch.setattr(ff, "CFG_PATH", str(cfg))
    monkeypatch.setattr(ff, "DATA_PATH", str(tmp_path / "d.json"))
    monkeypatch.setattr(ff, "OUT_PATH", str(out_p))
    monkeypatch.setattr(ff, "DART_KEY", "dummy")
    monkeypatch.setattr(ff, "build_corp_map", lambda codes, m: dict(m))
    seen = []
    monkeypatch.setattr(ff, "fetch_kr_one", lambda cc, code, name, year: seen.append(code) or {"name": name, "netIncome": 2.0})

    kr, _ = ff.load_symbols(data)
    assert [k["code"] for k in kr] == ["005930", "005935", "247540", "000660"]   # ETF 뺌 · 우선주는 기업코드 없음으로 건너뜀
    ff.main()
    out = json.load(open(out_p, encoding="utf-8"))
    assert seen == ["005930", "247540"]
    assert sorted(out["kr"]) == ["000660", "005930", "111111", "247540"]
    assert out["kr"]["000660"]["netIncome"] == 1.0
    assert "222222" not in out["corpMap"] and out["corpMap"]["111111"] == "1"
    assert out["corpMap"]["005935"] == ""                    # 기업코드 목록에 없는 종목 — 다음 런에 목록을 다시 받지 않게
