#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""화면 묶음(scripts/build_bundles.py) 검사 — 크기·줄임 이름·신선도·이유 한 줄·김치프리미엄·묶음 간 일치.

실행: python scripts/tests/test_build_bundles.py      (pytest 로도 돈다)
저장소의 data.json·mer_signals.json 을 그대로 읽는다(쓰지 않는다). 기준 시각은 data.json 수집 5분 뒤로 고정."""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import build_bundles as bb  # noqa: E402
import one_liners as ol  # noqa: E402

# 저장소 자료는 모듈을 불러올 때가 아니라 처음 쓰는 시험에서 읽는다 — 봇이 쓰는 data.json 이 한 번 깨져도 수집 단계 오류로
# 파일 전체(순수 함수 시험까지)가 멈추지 않게. 자료의 그 순간 상태에 기대는 판정(특정 키가 있어야 하는 것)은 시험 안에서
# 고정값을 넣는다 — KRX 장애로 GoldKRW 가 빠진 5시간 동안 금 시험 2건이 PR 시험을 빨갛게 했다(2026-12-12).
_REPO = {}


def _data():
    if "data" not in _REPO:
        _REPO["data"] = bb.load("data.json")
    return _REPO["data"]


def _mer():
    if "mer" not in _REPO:
        _REPO["mer"] = bb.load("mer_signals.json", {})
    return _REPO["mer"]


def _now():
    return bb._iso_dt(_data()["lastUpdated"]).astimezone(bb.KST) + dt.timedelta(minutes=5)


_B = {}


def bundles():
    if not _B:
        _B.update(bb.build_all(_data(), _mer(), _now(), bb.load("toss_snapshot.json", {})))
    return _B


def _item(bundle, ind_id):
    return next(x for x in bundle["strip"] if x["id"] == ind_id)


def _derived(bundle, ind_id):
    """띠 밖으로 옮긴 옛 전년비 파생 칸(views.derived) — 상세 · 관심 주소(#/i/cpi_kr_yoy)가 찾는 자리."""
    return next(x for x in bundle["views"]["derived"] if x["id"] == ind_id)


def test_each_bundle_within_200kb():
    for name, obj in bundles().items():
        n = len(bb.dumps(obj).encode("utf-8"))
        assert n <= bb.MAX_BYTES, "%s.json %d bytes > %d" % (name, n, bb.MAX_BYTES)
    assert set(bundles()) >= {"registry", "home", "lens", "market-domestic", "market-global", "market-fxrates",
                              "market-commodities", "market-macro", "market-flows", "market-realestate"}


def test_short_names_within_caps():
    bad = [(r["id"], r["short"], r["shortM"]) for r in bundles()["registry"]["rows"]
           if ol.width(r["short"]) > bb.SHORT_PC or ol.width(r["shortM"]) > bb.SHORT_M]
    assert not bad, "줄임 이름 상한 초과 — build_bundles.SHORT 에 한 줄 더할 것: %r" % bad
    assert bb.stock_short("HANARO 코스닥150선물레버리지")[0] == "HANARO 코닥150레버"
    for name in ("SOL SK하이닉스선물단일종목인버스2X", "마이티 신약포커스바이오액티브", "삼성전자", ""):
        pc, m = bb.stock_short(name)
        assert ol.width(pc) <= bb.SHORT_PC and ol.width(m) <= bb.SHORT_M, (name, pc, m)
    # 나라만 다른 같은 이름은 나라가 붙어 갈린다
    shorts = {r["id"]: r["shortM"] for r in bundles()["registry"]["rows"]}
    assert shorts["cpi_kr"] != shorts["cpi_us"] and shorts["unemployment_kr"] != shorts["unemployment"]


def test_freshness_table():
    f = bb.freshness
    assert f(5, True, False) == "live"
    assert f(30, True, False) == "prev"            # 장중이라도 15분 넘으면 실시간이 아니다
    assert f(121, True, False) == "stale"
    assert f(200, False, False) == "prev" and f(241, False, False) == "stale"
    assert f(700, False, True) == "prev" and f(721, False, True) == "stale"
    assert f(1, True, False, kept=True) == "kept"
    assert f(None, True, False) == "missing"


def _states(node, skip=("market", "lens", "triggers", "today", "breach", "watch", "chain")):
    """묶음 안의 모든 신선도 state (장 상태·렌즈 트리거 state 는 다른 말이라 뺀다)."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in skip:
                continue
            if k == "state" and isinstance(v, str):
                yield v
            else:
                yield from _states(v, skip)
    elif isinstance(node, list):
        for v in node:
            yield from _states(v, skip)


def test_freshness_states_are_the_fixed_set():
    for name, obj in bundles().items():
        if name in ("lens", "registry") or name.startswith("_"):
            continue
        got = set(_states(obj))
        assert got and got <= set(bb.STATES), (name, got - set(bb.STATES))


def test_live_during_kr_session_and_prev_on_weekend():
    """장중 3분 전 값 = live(코스피), 같은 시각 미국 장은 닫혀 prev. 토요일 1시간 전 값 = prev(휴장 임계 720분)."""
    data = json.loads(json.dumps(_data()))
    data["marketCalendarKr"] = {"today": {"date": "2026-10-01", "open": True},
                                "previousBusinessDay": {"date": "2026-09-30", "open": True},
                                "nextBusinessDay": {"date": "2026-10-02", "open": True}}
    data["lastUpdated"] = "2026-10-01T09:57:00+09:00"
    b = bb.build_all(data, _mer(), bb._iso_dt("2026-10-01T10:00:00+09:00"))   # 토스 스냅샷 없이 → 시각 = 수집 시각
    assert b["home"]["market"]["state"] == "open"
    assert _item(b["home"], "kospi")["state"] == "live"
    assert _item(b["home"], "sp500")["state"] == "prev"
    data["lastUpdated"] = "2026-10-03T11:00:00+09:00"
    b = bb.build_all(data, _mer(), bb._iso_dt("2026-10-03T12:00:00+09:00"))
    assert b["home"]["market"]["state"] == "holiday" and _item(b["home"], "kospi")["state"] == "prev"
    b = bb.build_all(data, _mer(), bb._iso_dt("2026-10-04T00:01:00+09:00"))   # 13시간 뒤 → 720분 초과
    assert _item(b["home"], "kospi")["state"] == "stale"


def test_us_market_holiday_and_dst():
    """뉴욕 현지 시각으로 잰다 — 추수감사절·서머타임 경계(검토 2026-10-01)."""
    t = bb._iso_dt
    assert bb.us_market(t("2026-11-26T23:45:00+09:00"))[:2] == (False, True)       # 추수감사절 09:45 EST
    assert bb.us_market(t("2026-07-01T05:30:00+09:00"))[0] is False                # 여름 16:30 EDT = 마감 뒤
    assert bb.us_market(t("2026-07-01T22:45:00+09:00"))[0] is True                 # 여름 09:45 EDT
    assert bb.us_market(t("2026-12-01T22:45:00+09:00"))[0] is False                # 겨울 08:45 EST = 개장 전
    assert bb.us_market(t("2026-12-01T23:45:00+09:00"))[0] is True
    assert bb.us_market(t("2026-10-01T10:00:00+09:00"))[2] == "2026-09-30"         # 마지막 세션 날짜
    assert bb.globex_market(t("2026-10-03T12:00:00+09:00"))[:2] == (False, True)   # 토요일 = 주말 휴장
    assert bb.globex_market(t("2026-10-01T17:00:00+09:00"))[0] is True             # 뉴욕 04:00 목


def _fresh_open_data():
    data = json.loads(json.dumps(_data()))
    data["marketCalendarKr"] = {"today": {"date": "2026-10-01", "open": True},
                                "previousBusinessDay": {"date": "2026-09-30", "open": True},
                                "nextBusinessDay": {"date": "2026-10-02", "open": True}}
    data["lastUpdated"] = "2026-10-01T09:57:00+09:00"
    return data


def test_asia_and_krx_gold_are_never_live():
    data = _fresh_open_data()
    # KRX 금은 고정값 — 저장소 data.json 은 KRX 장애 동안 이 키가 없거나 직전 값(stale)일 수 있다
    data["commodities"]["GoldKRW"] = {"price": 182940.0, "change": 0.4, "as_of": "2026-09-30",
                                      "srcAt": "2026-09-30T15:30:00+09:00"}
    b = bb.build_all(data, _mer(), bb._iso_dt("2026-10-01T10:00:00+09:00"))
    g = {x["id"]: x for x in b["market-global"]["views"]["indices"]}
    assert g["kospi"]["state"] == "live" and g["kospi"]["liveUntil"] == "2026-10-01T10:12:00+09:00"
    assert all(g[i]["state"] != "live" for i in ("nikkei", "shanghai", "hsi"))   # 10/1 상하이 국경절 휴장
    gk = next(x for x in b["market-commodities"]["views"]["items"] if x["id"] == "goldkrw")
    assert gk["state"] != "live" and "liveUntil" not in gk


def test_kr_close_is_not_stale_overnight():
    """토스 스냅샷은 값이 그대로면 시각을 올리지 않는다 — 마감 뒤 확인된 종가는 밤새 prev 다."""
    data = json.loads(json.dumps(_data()))
    data["lastUpdated"] = "2026-10-01T21:50:00+09:00"
    toss = {"generatedAt": "2026-10-01T15:30:03+09:00", "indices": {"KOSPI": {"price": data["indices"]["KOSPI"]["price"]}}}
    now = bb._iso_dt("2026-10-01T22:00:00+09:00")
    k = _item(bb.build_all(data, _mer(), now, toss)["home"], "kospi")
    assert k["state"] == "prev" and k["asOf"] == "2026-10-01T15:30:03+09:00"
    toss["generatedAt"] = "2026-10-01T11:00:00+09:00"                    # 장중에 멈춘 스냅샷 = 종가가 아니다
    assert _item(bb.build_all(data, _mer(), now, toss)["home"], "kospi")["state"] == "stale"


def test_scale_and_rate_change_pct():
    reg = {r["id"]: r for r in bundles()["registry"]["rows"]}
    assert reg["exports_kr"]["scale"] == 1e8 and reg["exports_kr"]["unit"] == "억달러"
    assert reg["jpykrw"]["scale"] == 0.01 and reg["jpykrw"]["decimals"] == 2   # 100엔당으로 보인다
    q = {x["id"]: x for x in bundles()["market-macro"]["views"]["topics"]["trade"]}
    assert q["exports_kr"]["value"] == _data()["economicIndicators"]["kr"]["exports_kr"]["value"]   # 값은 원본 그대로
    home = {x["id"]: x for x in bundles()["home"]["strip"]}
    assert home["us10y"]["changePct"] is None and home["us10y"]["change"] is not None
    us = {x["id"]: x for x in bundles()["market-realestate"]["views"]["us"]}
    assert us["mortgage_30y_us"]["changePct"] is None                     # 소스가 준 chg 라도 금리는 싣지 않는다


def test_gold_premium_same_day_when_krx_date_known():
    """KRX 금 기준일의 국제 금 · 달러원 종가로 잰다. 금값 · 그날 종가는 고정값 — 저장소 자료에 기대면 KRX 장애(키 없음)나
    history 400점 창이 그 날짜를 지난 뒤 시험이 깨진다."""
    data = json.loads(json.dumps(_data()))
    d = "2026-09-30"
    data["commodities"]["GoldKRW"] = {"price": 182940.0, "change": 0.4, "as_of": d, "srcAt": d + "T15:30:00+09:00"}
    gold_d, fx_d = 3858.2, 1402.5
    for grp, key, val in (("commodities", "Gold", gold_d), ("fx", "USDKRW", fx_d)):
        hist = data.setdefault("history", {}).setdefault(grp, {})
        hist[key] = [p for p in hist.get(key) or [] if p.get("date") != d] + [{"date": d, "close": val}]
        hist[key].sort(key=lambda p: p["date"])
    gp = bb.build_all(data, _mer(), _now())["market-commodities"]["views"]["goldPremium"]
    assert gp["basis"] == "sameDay" and gp["date"] == d
    assert gp["pct"] == bb.gold_premium(182940.0, gold_d, fx_d)


def test_strips_follow_plan_table():
    """기획안 v4 4장 띠 표 그대로 — 칸 순서·이름 상한."""
    b = bundles()
    assert [x["id"] for x in b["home"]["strip"]] == bb.HOME_STRIP
    for name, ids in bb.STRIPS.items():
        strip = b["market-" + name]["strip"]
        assert [x["id"] for x in strip] == ids, name
        for x in strip:
            assert x["state"] in bb.STATES, (name, x)
            if x.get("short"):
                assert ol.width(x["short"]) <= bb.SHORT_PC and ol.width(x["shortM"]) <= bb.SHORT_M, x
    # 수집하지 않는 「외국인 보유 비중」 칸은 띠에서 뺐다 — 그 자리는 기관 5일 누적(같은 수급 원천)
    inst = [r["inst"] for r in bb.investor_rows(_data())[-5:]]
    assert _item(b["market-flows"], "flow_inst_5d")["value"] == round(sum(inst), 1)


def test_yoy_and_derived_cells():
    b = bundles()
    h = _data()["economicIndicators"]["kr"]["cpi_kr"]["history"]
    k = _data()["economicIndicators"]["kr"]["cpi_kr"]["period"]
    want = round((h[k] / h[str(int(k[:4]) - 1) + k[4:]] - 1) * 100, 2)
    assert _derived(b["market-macro"], "cpi_kr_yoy")["value"] == want
    assert [x["id"] for x in b["market-macro"]["strip"]][:3] == ["cpi_kr", "base_rate_kr", "cpi_us"]   # 띠 = 읽는 값을 실은 원 지표
    assert _item(b["market-macro"], "unemployment")["asOf"] == _data()["economicIndicators"]["us"]["unemployment"]["period"][:7]
    jeonse = _item(b["market-realestate"], "avg_jeonse_price_kr")
    assert jeonse["scale"] == 1e5 and jeonse["unit"] == "억원"               # 천원 → 억원
    top = _item(b["market-domestic"], "top20_amount")
    if (_data().get("rankingsKr") or {}).get("tradingAmount"):             # 주말 · 휴장일 수집분엔 그날 순위가 없다
        assert top["value"] == sum(r["amount"] for r in _data()["rankingsKr"]["tradingAmount"][:20]) and top["scale"] == 1e12
    br = _item(b["market-domestic"], "breadth_kospi")
    assert (br["up"], br["down"]) == (_data()["marketBreadth"]["kospi"]["up"], _data()["marketBreadth"]["kospi"]["down"])
    assert _item(b["market-commodities"], "gold_premium")["value"] == b["market-commodities"]["views"]["goldPremium"]["pct"]
    assert set(b["market-realestate"]["views"]["capital"]) <= set(bb.CAPITAL_AREA)


def test_yoy_guard_over_50pct():
    """전년비가 ±50% 를 넘으면 싣지 않고(null·missing) meta.health.issues 에 한 줄 남긴다 — 팀장 결정 2026-10-01."""
    data = json.loads(json.dumps(_data()))
    leaf = data["economicIndicators"]["kr"]["cpi_kr"]
    k = leaf["period"]
    leaf["history"][str(int(k[:4]) - 1) + k[4:]] = leaf["history"][k] / 1.6          # 전년비 +60% 로 만든다
    b = bb.build_all(data, _mer(), _now())
    cpi = _derived(b["market-macro"], "cpi_kr_yoy")
    assert cpi["value"] is None and cpi["state"] == "missing" and cpi["guarded"] == 60.0
    assert any(i["path"] == "economicIndicators.kr.cpi_kr" and "전년비 60.0%" in i["note"] for i in b["_issues"])
    us = data["economicIndicators"]["us"]["cpi_us"]
    ago = str(int(us["period"][:4]) - 1) + us["period"][4:]
    # 범위 안은 그대로 — 1년 전 지수가 없으면(2025-10 셧다운) 빈 값이 맞다(그 자리에서 깨지던 날짜 의존 단언, 2026-11-15)
    assert (_derived(b["market-macro"], "cpi_us_yoy")["value"] is not None) == (ago in us["history"])
    m = bb.meta(data, _mer(), {}, _now(), b)
    assert any("cpi_kr 전년비 60.0% — 원본 이력 확인 필요" in (i.get("note") or "") for i in m["health"]["issues"])
    # 거시 띠의 수출 칸 = 절대값(억달러·월), 전년비는 note 로만
    settled = _settled_exports(json.loads(json.dumps(_data())))
    ex = _item(bb.build_all(settled, _mer(), _now())["market-macro"], "exports_kr")
    assert ex["value"] == settled["economicIndicators"]["kr"]["exports_kr"]["value"] and ex["scale"] == 1e8
    assert ex["label"] == "한국 수출(억달러·월)" and len(ex["asOf"]) == 7 and "전년비" in ex["note"]


def _settled_exports(data):
    """수출 칸을 마지막 확정 달로 되돌린다. 매달 11일께부터 관세청 「1~10일 잠정」이 period 만 새 달로 올리고
    history 에는 넣지 않는다(direct_sources.merge_customs_exports) — 그 기간엔 이력에 period 가 없어 전년비가 비는 게
    맞는 동작이다. 전년비 가드를 보는 시험이 날짜에 따라 깨지지 않게 시험 사본에서만 확정 달로 맞춘다(2026-12-11)."""
    ex = data["economicIndicators"]["kr"]["exports_kr"]
    hist = ex.get("history") or {}
    if hist and ex.get("period") not in hist:
        k = max(hist)
        ex.update(period=k, value=hist[k])
        for f in ("kind", "final_period"):
            ex.pop(f, None)
    return data


def _exports_case(idx_yoy):
    """수출 전년비 +60% 로 만들고, 같은 달 수출금액지수 전년비를 idx_yoy(%) 로 둔다(None 이면 지수 계열을 지운다)."""
    data = _settled_exports(json.loads(json.dumps(_data())))
    kr = data["economicIndicators"]["kr"]
    ex = kr["exports_kr"]
    k = ex["period"]                                               # 'YYYY-MM-DD'
    ex["history"][str(int(k[:4]) - 1) + k[4:]] = ex["history"][k] / 1.6
    m = k[:4] + k[5:7]                                             # 지수 키는 'YYYYMM'
    if idx_yoy is None:
        kr.pop("exports_idx_kr", None)
    else:
        kr["exports_idx_kr"] = {"value": 200.0, "period": m, "history": {m: 200.0, str(int(m[:4]) - 1) + m[4:]: 200.0 / (1 + idx_yoy / 100)}}
    return data, bb.build_all(data, _mer(), _now())


def test_yoy_guard_cross_check_pass():
    """±50% 를 넘어도 같은 달 수출금액지수 전년비와 10%p 안이면 싣는다 — suspect 없이 health.checks 에 남긴다(팀장 결정 2026-10-02)."""
    data, b = _exports_case(55.0)
    assert _item(b["market-macro"], "exports_kr")["note"] == "전년비 +60.0%"      # 띠의 수출 칸 = 절대값, 전년비는 note
    assert not any(i["path"] == "economicIndicators.kr.exports_kr" for i in b["_issues"])
    m = bb.meta(data, _mer(), {}, _now(), b)
    assert any("대조 통과: 지수 전년비 55.0%" in i["note"] for i in m["health"]["checks"])
    assert not any(i["path"] == "economicIndicators.kr.exports_kr" and i.get("state") == "suspect" for i in m["health"]["issues"])


def test_yoy_guard_cross_check_fail():
    """대조 지수가 10%p 넘게 다르거나 없으면 종전대로 null + suspect."""
    for idx_yoy, tail in ((20.0, "대조 실패: 지수 전년비 20.0%"), (None, "대조할 지수 값 없음")):
        data, b = _exports_case(idx_yoy)
        assert _item(b["market-macro"], "exports_kr")["note"] == "전년비 +60.0% — 원본 이력 확인 필요"
        assert any(i["path"] == "economicIndicators.kr.exports_kr" and i["state"] == "suspect" and tail in i["note"]
                   for i in b["_issues"]), b["_issues"]
        assert not b["_checks"]


def test_lens_node_short_within_mobile_cap():
    lens = bundles()["lens"]
    bad = [(n["id"], n["short"]) for n in lens["nodes"] if not n.get("short") or ol.width(n["short"]) > bb.SHORT_M]
    assert not bad, "렌즈 노드 줄임 이름 8칸 초과 — build_bundles.LENS_SHORT 에 한 줄 더할 것: %r" % bad
    assert lens["coverage"]["posts"] == _mer()["coverage"]["posts"]
    assert bb.node_short({"id": "x", "label": "부동산(전국 주택가격지수)"}) == "부동산"
    assert bb.node_short({"id": "x", "label": "AI 캐펙스·데이터센터"}) == "AI 캐펙스"


def test_lens_quotes_per_post_latest_first():
    """관계·사슬의 인용 — 최신순, 같은 글은 3줄까지, 원천(mer_signals impacts) 인용만."""
    lens = bundles()["lens"]
    assert len(lens["edges"]) == len(_mer()["graph"]["edges"])
    src = [q["q"] for im in _mer().get("impacts") or [] for q in im.get("quotes") or []]
    for x in lens["edges"] + lens["chains"]:
        per = {}
        for q in x["quotes"]:
            assert set(q) == {"logNo", "title", "date", "text"} and len(q["text"]) <= bb.QUOTE_MAX, q
            assert any(s.startswith(q["text"].rstrip("…")) for s in src), q       # 지어내지 않는다
            per[q["logNo"]] = per.get(q["logNo"], 0) + 1
        assert max(per.values(), default=0) <= bb.QUOTES_PER_POST, x.get("id") or (x["from"], x["to"])
        assert [q["date"] for q in x["quotes"]] == sorted((q["date"] for q in x["quotes"]), reverse=True)
    mer = {"graph": {"edges": [{"from": "a", "to": "b", "dir": "+"}]},
           "chains": [{"id": "C", "steps": [{"id": "a"}, {"id": "b"}, {"id": "c"}]}],
           "impacts": [{"from": "a", "to": "b", "dir": "+", "quotes": [
                           {"logNo": "1", "date": "2026-01-01", "q": "옛 글"}, {"logNo": "2", "date": "2026-09-01", "q": "가" * 90}]},
                       {"from": "b", "to": "c", "dir": "-", "quotes": [
                           {"logNo": "2", "date": "2026-09-01", "q": "나"}, {"logNo": "2", "date": "2026-09-01", "q": "다"},
                           {"logNo": "2", "date": "2026-09-01", "q": "라"}]},
                       {"from": "a", "to": "z", "dir": "+", "quotes": [{"logNo": "9", "date": "2026-10-01", "q": "사슬 밖"}]}]}
    qs = bb.edges_with_quote(mer, {"2": "새 글"})[0]["quotes"]
    assert [q["logNo"] for q in qs] == ["2", "1"] and qs[0]["title"] == "새 글" and qs[1]["title"] is None
    assert len(qs[0]["text"]) == bb.QUOTE_MAX and qs[0]["text"].endswith("…")
    cq = bb.chain_quotes(mer, mer["chains"][0], {})
    assert [q["logNo"] for q in cq] == ["2", "2", "2", "1"]          # 사슬 밖(a→z) 제외, 글 2 는 4줄 중 3줄


def test_lens_chain_lognos_capped():
    lens = bundles()["lens"]
    src = {c["id"]: c for c in _mer()["chains"]}
    for c in lens["chains"]:
        assert len(c["logNos"]) <= 10 and c["logNos"] == (src[c["id"]].get("logNos") or [])[:10], c["id"]


def test_commodity_groups_and_korean_names():
    items = bundles()["market-commodities"]["views"]["items"]
    assert all(i["group"] in ("energy", "metal", "agri") for i in items), [i["id"] for i in items if not i.get("group")]
    names = {i["id"]: i["label"] for i in items}
    assert (names["gasoline"], names["heatingoil"], names["dubai"]) == ("휘발유", "난방유", "두바이유")


def test_rates_and_spreads_keep_two_decimals():
    """금리 · 스프레드 · 국채는 2자리 — 거시 자산군 1자리면 기준금리 3.25 가 「3.3」, 변화 0.25 가 「+0.3」으로 보였다(감사 es-app-05).
    지표 레지스트리(js/app0.js)는 옛 화면 것이라 그대로 두고 묶음 표기(bb.DECIMALS_BY_ID)만 덮는다 — 레지스트리 행도 그 값을 따른다."""
    reg = {r["id"]: r for r in bundles()["registry"]["rows"]}
    for i in ("base_rate_kr", "ff_target", "ff_rate", "base_rate_eu", "base_rate_jp", "base_rate_uk",
              "t10y2y_us", "hy_spread", "bond10y_jp", "mortgage_rate_kr"):
        if i in reg:
            assert reg[i]["decimals"] == 2, i
    assert reg["base_rate_kr"]["decimals"] == 2 and reg["hy_spread"]["decimals"] == 2
    money = {x["id"]: x for x in bundles()["market-macro"]["views"]["topics"]["money"]}
    assert money["base_rate_kr"]["decimals"] == 2                        # 화면 칸이 보는 값도 같은 자릿수
    assert reg["unemployment"]["decimals"] == 1                         # 금리가 아닌 거시 행은 그대로


def test_count_units_have_no_decimals():
    reg = {r["id"]: r for r in bundles()["registry"]["rows"]}
    for i in ("unsold_total_kr", "housing_start_kr", "housing_permit_kr", "housing_complete_kr", "trade_count_kr",
              "housing_starts_us", "claims_us"):
        assert reg[i]["decimals"] == 0, i
    assert _item(bundles()["market-realestate"], "unsold_total_kr")["decimals"] == 0
    assert reg["unsold_total_kr"]["unit"] == "호" and reg["trade_count_kr"]["unit"] == "건"   # 레지스트리(app0.js)와 같은 값
    country = {i: reg[i].get("country") for i in ("kospi", "vkospi", "sp500", "sox", "nikkei", "shanghai", "hsi", "move", "fear_greed")}
    assert country == {"kospi": "kr", "vkospi": "kr", "sp500": "us", "sox": "us", "nikkei": "jp",
                       "shanghai": "cn", "hsi": "hk", "move": "us", "fear_greed": "us"}
    assert _item(bundles()["market-domestic"], "breadth_kospi")["decimals"] == 0


def test_change_and_pct_agree_or_both_null():
    """MOVE 는 change 0 · changePct 3.61 로 서로 다른 말을 했다 — 둘이 같은 이야기를 하거나 둘 다 비어야 한다."""
    g = bundles()["market-global"]["views"]
    for q in (g["move"], g["fearGreed"], _item(bundles()["market-domestic"], "vkospi")):
        if q["change"] is None or q["changePct"] is None:
            assert q["change"] is None and q["changePct"] is None, q
            continue
        prev = q["value"] - q["change"]
        assert abs(q["change"] / prev * 100 - q["changePct"]) <= 0.1, q
    data = json.loads(json.dumps(_data()))
    data["sentiment"]["move"]["change"] = 50.0                          # 소스 등락률이 이력과 어긋나면
    mv = bb.build_all(data, _mer(), _now())["market-global"]["views"]["move"]
    assert mv["change"] is None and mv["changePct"] is None             # 둘 다 믿지 않는다


def test_kospi_movers_filtered_and_contamination_logged():
    b = bundles()
    v = b["market-domestic"]["views"]
    assert all(x["market"] == "KOSPI" for x in v["gainers"]["kospi"] + v["losers"]["kospi"])
    assert all(x["market"] == "KOSDAQ" for x in v["gainers"]["kosdaq"] + v["losers"]["kosdaq"])
    bad = sum(1 for r in _data()["stockMovers"]["kospiGainers"] if r.get("market") != "KOSPI")
    logged = [i for i in b["_issues"] if i["path"] == "stockMovers.kospiGainers"]
    assert bool(logged) == bool(bad)                                     # 원천이 오염됐을 때만 기록


def test_is_etf_flag():
    assert bb.is_etf({"name": "삼성전자", "type": "STOCK"}) is False
    assert bb.is_etf({"name": "KODEX 200", "type": "ETF"}) is True
    assert bb.is_etf({"name": "TIGER 미국S&P500"}) is True and bb.is_etf({"name": "SK하이닉스"}) is False
    items = bundles()["market-domestic"]["views"]["amount"]["items"]
    src = {r["code"]: r for r in (_data().get("rankingsKr") or {}).get("tradingAmount") or []}
    assert all(x["isEtf"] == (src[x["code"]].get("type") == "ETF") for x in items)


def test_market_lines_within_caps_and_not_invented():
    for name in bb.STRIPS:
        ln = bundles()["market-" + name]["line"]
        assert set(ln) == {"pc", "mobile"}, name
        assert ln["pc"] is None or ol.width(ln["pc"]) <= ol.PC, (name, ln)
        assert ln["mobile"] is None or ol.width(ln["mobile"]) <= ol.MOBILE, (name, ln)
    empty = bb.build_all({"lastUpdated": _data()["lastUpdated"]}, {}, _now())
    assert all(empty["market-" + n]["line"] == {"pc": None, "mobile": None} for n in bb.STRIPS)
    assert ol.streak([{"foreign": -1.0}, {"foreign": -2.0}, {"foreign": 3.0}])[1] == "외국인 순매수"
    assert ol.streak([{"foreign": 1.0}, {"foreign": -2.0}, {"foreign": -3.0}])[1] == "외국인 2일 연속 순매도"


def test_registry_rows():
    rows = bundles()["registry"]["rows"]
    assert rows and all(r["canonical"] == "/i/" + r["id"] for r in rows)
    assert all({"id", "label", "short", "shortM", "asset", "tier", "dataPath"} <= set(r) for r in rows)


def test_kept_when_value_was_carried_over():
    data = json.loads(json.dumps(_data()))
    data["indices"]["KOSPI"] = dict(data["indices"]["KOSPI"], stale=True, change=None)
    b = bb.build_all(data, _mer(), _now())
    k = _item(b["home"], "kospi")
    assert k["state"] == "kept" and k["changePct"] is None and k["change"] is None


def test_missing_is_null_not_invented():
    data = {"lastUpdated": _data()["lastUpdated"], "indices": {"KOSPI": {"price": None, "change": None}},
            "commodities": {"Gold": {"price": 4000.0, "change": 0.1}}, "fx": {}}
    b = bb.build_all(data, {}, _now())
    k = _item(b["home"], "kospi")
    assert k["value"] is None and k["state"] == "missing"
    us = _item(b["home"], "usdkrw")                 # 키째 없는 지표
    assert us["value"] is None and us["state"] == "missing"
    assert b["market-commodities"]["views"]["goldPremium"]["pct"] is None
    assert b["home"]["todayLine"]["pc"] is None or ol.width(b["home"]["todayLine"]["pc"]) <= ol.PC


def test_reason_lines_within_caps():
    home = bundles()["home"]
    for it in home["strip"]:
        assert it["reason"] is None or ol.width(it["reason"]) <= ol.PC, it
        assert it["reasonShort"] is None or ol.width(it["reasonShort"]) <= ol.MOBILE, it
    t = home["todayLine"]
    assert t["pc"] is None or ol.width(t["pc"]) <= ol.PC
    assert t["mobile"] is None or ol.width(t["mobile"]) <= ol.MOBILE
    # 넘치면 짧은 꼴, 그래도 넘치면 갈래를 덜어낸다
    parts = [("가" * 30, "가" * 10), ("나" * 30, "나" * 10), ("다" * 30, "다" * 10)]
    assert ol.fit(parts, ol.PC) == "가" * 10 + ol.SEP + "나" * 10 + ol.SEP + "다" * 10
    assert ol.fit(parts, ol.MOBILE) == "가" * 10 + ol.SEP + "나" * 10
    assert ol.fit([("가" * 50, "가" * 30)], ol.MOBILE) is None


def test_reason_uses_only_same_session_material():
    """어제 업종 등락을 오늘 코스피의 이유로 붙이지 않는다."""
    ctx = {"sectors": None, "flow": {"foreign": 100.0, "inst": -5.0}, "fxPct": None}
    assert "주도" not in (ol.reason("kospi", ctx)["pc"] or "")
    assert ol.reason("kospi", {})["pc"] is None


def test_gold_premium_formula():
    assert bb.gold_premium(182940.0, 4218.2, 1359.6) == round((182940.0 / (4218.2 * 1359.6 / 31.1035) - 1) * 100, 2)
    assert bb.gold_premium(None, 4218.2, 1359.6) is None
    assert bb.gold_premium(182940.0, 0, 1359.6) is None
    gp = bundles()["market-commodities"]["views"]["goldPremium"]
    c = _data()["commodities"]
    # 묶음이 밝힌 기준의 입력값으로 공식을 다시 잰다. sameDay(KRX 금 기준일의 국제 금·달러원 종가)는 지금 값과
    # 다르다 — 종전 검사는 늘 지금 값과 비교해 KRX 금 기준일 종가가 history 에 있는 날마다 실패했다.
    assert gp["pct"] == bb.gold_premium(gp["krwPerG"], gp["usdPerOz"], gp["usdkrw"])
    assert gp["krwPerG"] == c.get("GoldKRW", {}).get("price")
    if gp["basis"] == "spot":
        assert (gp["usdPerOz"], gp["usdkrw"]) == (c.get("Gold", {}).get("price"), _data()["fx"]["USDKRW"]["rate"])
    else:
        assert gp["basis"] == "sameDay" and gp["date"]


def test_same_indicator_same_value_across_bundles():
    b = bundles()
    home = {x["id"]: x for x in b["home"]["strip"]}
    assert home["kospi"]["value"] == _item(b["market-domestic"], "kospi")["value"] == _data()["indices"]["KOSPI"]["price"]
    assert home["usdkrw"]["value"] == _item(b["market-fxrates"], "usdkrw")["value"] == _data()["fx"]["USDKRW"]["rate"]
    assert _item(b["market-domestic"], "flow_foreign")["value"] == _item(b["market-flows"], "flow_foreign")["value"] \
        == b["home"]["investors"]["today"]["foreign"]
    assert home["us10y"]["value"] == _item(b["market-fxrates"], "us10y")["value"]
    assert home["gold"]["value"] == _item(b["market-commodities"], "gold")["value"]
    assert home["sp500"]["value"] == _item(b["market-global"], "sp500")["value"]
    g = {x["id"]: x for x in b["market-global"]["views"]["indices"]}
    assert g["kospi"]["value"] == home["kospi"]["value"]
    # 큰 차트·7일 차트의 끝점 = 띠의 값
    if home["kospi"]["state"] != "kept" and home["kospi"]["spark"]:
        # 일봉 끝점(원본 4자리)과 띠 값(소수 2자리)은 반올림 차이만 허용
        assert abs(home["kospi"]["spark"][-1] - home["kospi"]["value"]) < 0.01
        assert abs(b["home"]["kospiChart"]["1y"][-1][1] - home["kospi"]["value"]) < 0.01


def test_news_bundle_and_topic_links():
    """news.json = data.json.news 주제 그대로, 지표·자산군이 가리키는 주제는 그 안에 있어야 한다."""
    b = bundles()
    topics = {k for k, v in _data()["news"].items() if isinstance(v, list)}
    assert set(b["news"]["topics"]) == topics and b["news"]["asOf"] == _data()["news"].get("lastFetched")
    assert b["news"]["state"] in bb.STATES
    for rows in b["news"]["topics"].values():
        assert len(rows) <= bb.NEWS_MAX and all({"title", "source", "url", "at"} <= set(r) <= {"title", "source", "url", "at", "tags", "kw"} and r["title"] for r in rows)
    assert {r["news"] for r in b["registry"]["rows"]} <= topics | {None}
    markets = [k for k in b if k.startswith("market-")]
    assert len(markets) == 7 and all(b[k]["newsTopic"] in topics | {None} for k in markets)
    item = lambda i, t: {"title": t, "url": "https://www.x.co.kr/%d" % i, "pubDate": "Wed, 0%d Oct 2026 16:06:00 +0900" % i}
    one = bb.news_bundle({"news": {"lastFetched": "t0", "t": [item(1, "옛것"), item(9, " A&amp;B  &quot;C&quot; "), item(9, "중복")]
                                   + [item(i, "x%d" % i) for i in range(2, 9)]}})
    rows = one["topics"]["t"]
    assert len(rows) == bb.NEWS_MAX and rows[0] == {"title": 'A&B "C"', "source": "x.co.kr", "url": "https://www.x.co.kr/9",
                                                    "at": "2026-10-09T16:06:00+09:00"}
    assert "옛것" not in [r["title"] for r in rows] and "중복" not in [r["title"] for r in rows]
    # http/https 가 아닌 주소(RSS <link> 원문의 javascript: 따위)는 그 기사를 뺀다 — 주제 묶음과 홈 뉴스 둘 다
    bad = [{"title": "나쁨%d" % i, "url": u, "pubDate": "Wed, 09 Oct 2026 16:06:00 +0900"}
           for i, u in enumerate(["javascript:alert(1)", " JavaScript:x", "data:text/html,x", "//x.co.kr/a", "ftp://x/a", None, 3])]
    news = {"news": {"t": bad + [item(1, "좋음"), {**item(2, "대문자"), "url": "HTTPS://X.CO.KR/2"}]}}
    assert [r["title"] for r in bb.news_bundle(news)["topics"]["t"]] == ["대문자", "좋음"]
    assert [r["title"] for r in bb.news_top(news)] == ["대문자", "좋음"]


def test_home_brief_and_mood():
    h = bundles()["home"]
    ai = _data().get("aiBriefing") or {}
    assert h["brief"]["lines"] == (ai.get("lines") or [])[:3] and h["brief"]["source"] == ai.get("source")
    assert bb.kst_stamp("2026-10-07 17:13 KST") == "2026-10-07T17:13:00+09:00" and bb.kst_stamp("어제") is None
    assert [m["id"] for m in h["mood"]] == bb.MOOD and all(m["state"] in bb.STATES for m in h["mood"])
    fg = bundles()["market-global"]["views"]["fearGreed"]
    assert h["mood"][0]["value"] == fg["value"] and h["mood"][0]["asOf"] == fg["asOf"]     # 같은 지표 = 같은 값
    q = {"value": 10.0, "decimals": 0, "asOf": "2026-10-07", "_series": [["2026-09-29", 7.0], ["2026-09-30", 8.0], ["2026-10-06", 9.5]]}
    assert bb.week_change(q) == 2.0
    assert bb.week_change(q | {"_series": [["2026-09-01", 7.0]]}) is None          # 1주 전 점이 2주보다 오래됨 = 이력 구멍
    assert bb.week_change(q | {"value": None}) is None and bb.week_change({}) is None


def test_toss_amount_view_and_stock_flow_cells():
    v = bundles()["market-domestic"]["views"]["tossAmount"]
    # liveUntil 은 한국 장중 · 오늘 목록일 때만 붙는다(list_asof) — CI 런 시각에 따라 갈렸다(2026-11-04)
    assert {"asOf", "state", "items"} <= set(v) <= {"asOf", "state", "items", "liveUntil"}
    assert [r["code"] for r in v["items"]] == [r.get("code") for r in _data()["rankingsKr"].get("tossAmount") or []]
    f = bb.flow_last({"short": [{"date": "d1", "volume": 5.0}, {"date": "d2", "volume": 7.0}],
                      "program": [{"date": "d2", "arb": -3, "nonArb": 10}], "lending": []})
    assert f == {"shortVol": 7.0, "lending": None, "program": 7, "flowDates": {"shortVol": "d2", "lending": None, "program": "d2"}}
    # 프로그램은 차익 · 비차익 둘 다 있을 때만, 마지막 원소가 dict 가 아니거나 칸이 목록이 아니면 그 칸만 null(빌드가 죽지 않게)
    assert bb.flow_last({"program": [{"date": "d2", "arb": 4}]})["program"] is None
    f = bb.flow_last({"short": ["x"], "lending": {"bal": 1}, "program": [None]})
    assert f == {"shortVol": None, "lending": None, "program": None, "flowDates": {"shortVol": None, "lending": None, "program": None}}
    # 5거래일보다 오래된 기록은 값 null · 날짜는 그대로(360750 공매도 5/12 값이 10/12 화면에 떴다)
    s = {"short": [{"date": "2026-05-12", "volume": 148798.0}], "lending": [{"date": "2026-10-06", "bal": 3}],
         "program": [{"date": "2026-09-30", "arb": 1, "nonArb": 2}]}
    assert bb.flow_last(s, "2026-10-02") == {"shortVol": None, "lending": 3, "program": None, "flowDates": {
        "shortVol": "2026-05-12", "lending": "2026-10-06", "program": "2026-09-30"}}
    assert bb.flow_last(s)["shortVol"] == 148798.0                  # since 없이 부르면 거르지 않는다
    few = {"lastUpdated": _data()["lastUpdated"], "history": {"indices": {"KOSPI": [{"date": "2026-10-12", "close": 1.0}]}},
           "stockFlows": {"items": {"360750": {"name": "TIGER 미국S&P500", "short": s["short"]}}}}
    st = bb.build_all(few, {}, _now())["market-flows"]["views"]["stocks"]["items"]["360750"]
    assert st["shortVol"] is None and st["flowDates"]["shortVol"] == "2026-05-12"   # 코스피 일봉 1개뿐 → 달력 7일
    items = bundles()["market-flows"]["views"]["stocks"]["items"]
    cut = bb.Quotes(_data(), bb.bi.build(_data(), _mer())[0], bb.Clock(_now(), _data().get("marketCalendarKr"))).series("kospi")[-5][0]
    for code, s in items.items():
        for k in ("shortVol", "lending"):
            assert s[k] is None or (s["flowDates"][k] or "") >= cut, (code, k, s["flowDates"][k], cut)
    for s in bundles()["market-flows"]["views"]["stocks"]["items"].values():
        assert {"shortVol", "lending", "program", "flowDates"} <= set(s)
        # 줄임 이름(short)을 공매도 칸이 덮지 않는다
        assert s.get("short") is None or isinstance(s["short"], str), s


def _intraday_lists(snap="2026-10-12T10:20:00+09:00", supplied=("rankingsKr", "stockMovers.kospiGainers", "stockMovers.kospiLosers", "etfMovers.etfGainers", "etfMovers.etfLosers")):
    """장중 목록 묶음 재료 — 코스피 등락·거래대금·ETF 는 토스 스냅샷(오늘), 코스닥 등락은 KRX 전일, 수급은 네이버(오늘).
    supplied = 그 런에 토스가 채운 sources 칸(fetch_data.toss_connection_status)."""
    row = lambda code, mk, day, **kw: dict({"name": code, "code": code, "price": 1000.0, "chg": 1.0, "vol": 10.0,
                                            "amount": 1e12, "market": mk, "as_of": day}, **kw)
    t, p = "2026-10-12", "2026-10-08"
    return {"lastUpdated": "2026-10-12T10:27:00+09:00",
            "marketCalendarKr": {"today": {"date": t, "open": True}, "previousBusinessDay": {"date": p, "open": True},
                                 "nextBusinessDay": {"date": "2026-10-13", "open": True}},
            "diagnostics": {"toss": {"generatedAt": snap, "supplied": list(supplied)}},
            "rankingsKr": {"as_of": t, "tradingAmount": [row("A%02d" % i, "KOSPI", t) for i in range(20)],
                           "tossAmount": [row("B1", "KOSPI", t)]},
            "stockMovers": {"kospiGainers": [row("G1", "KOSPI", t)], "kospiLosers": [row("L1", "KOSPI", t)],
                            "kosdaqGainers": [row("G2", "KOSDAQ", p)], "kosdaqLosers": [row("L2", "KOSDAQ", p)]},
            "etfMovers": {"etfGainers": [row("E1", "KOSPI", t)], "etfLosers": [row("E2", "KOSPI", t)]},
            "investorTrading": {"lastFetched": "2026-10-12T10:26:00+09:00", "portalFetchedAt": "2026-10-12T10:25:00+09:00",
                                "unit": "억원", "markets": ["KOSPI"],
                                "daily": [{"date": d, "foreign": 1.0, "inst": 1.0, "retail": -2.0, "src": "naver"}
                                          for d in ("2026-10-02", "2026-10-06", "2026-10-07", p)]
                                         + [{"date": t, "foreign": -5.0, "inst": 3.0, "retail": 2.0, "src": "naver"}]}}


def test_intraday_lists_carry_collection_time():
    """장중 오늘 목록은 data.json 이 아는 수집 시각을 asOf 로, 시세 칸과 같은 freshness() 로 잰다 — 날짜만 실려
    화면이 「종가 10/12」로 읽던 것(2026-10-12 점검). 코스닥 등락(KRX 전일)은 byMarket 에서 따로 전일로 남는다."""
    now = bb._iso_dt("2026-10-12T10:30:00+09:00")
    b = bb.build_all(_intraday_lists(), {}, now)
    v = b["market-domestic"]["views"]
    live = {"asOf": "2026-10-12T10:20:00+09:00", "state": "live", "liveUntil": "2026-10-12T10:35:00+09:00"}
    for k in ("amount", "tossAmount", "etf"):
        assert {x: v[k].get(x) for x in live} == live, k
    assert b["home"]["topAmount"] == v["amount"]
    flows = {"asOf": "2026-10-12T10:25:00+09:00", "state": "live", "liveUntil": "2026-10-12T10:40:00+09:00"}
    for blk in (v["flows"], b["home"]["investors"], b["market-flows"]["views"]["investors"]):
        assert {x: blk.get(x) for x in flows} == flows
    for i in ("flow_foreign", "flow_inst", "flow_retail", "flow_foreign_5d"):
        it = next(x for x in b["market-flows"]["strip"] if x["id"] == i)
        assert (it["state"], it["asOf"], it.get("liveUntil")) == ("live", flows["asOf"], flows["liveUntil"]), i
    top = _item(b["market-domestic"], "top20_amount")
    assert (top["state"], top["asOf"], top["liveUntil"]) == ("live", live["asOf"], live["liveUntil"])
    # 상승 · 하락 — 보기 asOf 는 종전처럼 이른 날, 시장별 기준은 byMarket
    for side in ("gainers", "losers"):
        g = v[side]
        assert g["asOf"] == "2026-10-08" and g["state"] == "prev"
        assert g["byMarket"]["kospi"] == live
        assert g["byMarket"]["kosdaq"] == {"asOf": "2026-10-08", "state": "prev"}

    # 15분이 지나면 prev 로 내리지만 asOf 는 여전히 수집 시각(날짜로 되돌아가지 않는다)
    b = bb.build_all(_intraday_lists(), {}, bb._iso_dt("2026-10-12T10:50:00+09:00"))
    a = b["market-domestic"]["views"]["amount"]
    assert (a["state"], a["asOf"], "liveUntil" in a) == ("prev", "2026-10-12T10:20:00+09:00", False)
    # 장 마감 뒤엔 종전 그대로(날짜)
    b = bb.build_all(_intraday_lists(), {}, bb._iso_dt("2026-10-12T16:00:00+09:00"))
    v = b["market-domestic"]["views"]
    assert (v["amount"]["state"], v["amount"]["asOf"]) == ("prev", "2026-10-12")
    assert v["gainers"]["byMarket"]["kospi"] == {"asOf": "2026-10-12", "state": "prev"}
    # 시각을 모르면(그 런에 토스가 안 채움 = 폴백 · 직전 빌드 보존, 스냅샷 시각 없음, 어제 스냅샷) 지어내지 않고 날짜 그대로
    for d in (_intraday_lists(supplied=()), _intraday_lists(snap=None), _intraday_lists(snap="2026-10-11T15:00:00+09:00")):
        a = bb.build_all(d, {}, now)["market-domestic"]["views"]["amount"]
        assert (a["state"], a["asOf"]) == ("prev", "2026-10-12"), d["diagnostics"]
    # 상승 · 하락 · ETF 는 목록마다 — 코스피 상승만 토스이고 하락은 폴백이면 하락은 날짜 그대로, ETF 는 둘 다 토스일 때만
    v = bb.build_all(_intraday_lists(supplied=("stockMovers.kospiGainers", "etfMovers.etfGainers")), {}, now)["market-domestic"]["views"]
    assert v["gainers"]["byMarket"]["kospi"] == live
    assert v["losers"]["byMarket"]["kospi"] == {"asOf": "2026-10-12", "state": "prev"}
    assert (v["etf"]["state"], v["etf"]["asOf"]) == ("prev", "2026-10-12")
    # 수급 — 네이버 실패로 직전 빌드의 오늘 행(src naver)이 되살아난 런은 portalFetchedAt 이 없다: lastFetched(그 런 시각)로
    # 「방금 받은 값」이라 하지 않는다(2026-10-12 검토). 토스 행(src 없음)도 마찬가지.
    d = _intraday_lists()
    d["investorTrading"].pop("portalFetchedAt")
    f = bb.build_all(d, {}, now)["market-domestic"]["views"]["flows"]
    assert (f["state"], f["asOf"]) == ("prev", "2026-10-12")
    d = _intraday_lists()
    d["investorTrading"]["daily"][-1].pop("src")
    f = bb.build_all(d, {}, now)["market-domestic"]["views"]["flows"]
    assert (f["state"], f["asOf"]) == ("prev", "2026-10-12")


def test_lens_counts_match_source():
    lens = bundles()["lens"]
    assert len(lens["nodes"]) == len(_mer()["graph"]["nodes"]) and len(lens["edges"]) == len(_mer()["graph"]["edges"])
    assert len(lens["chains"]) == len(_mer()["chains"]) and len(lens["triggers"]) == len(_mer()["indicators"])
    assert len(lens["posts"]) <= 3 and all(set(p) == {"logNo", "date", "title"} for p in lens["posts"])


def test_lens_trigger_without_value_or_level_is_unknown_not_crossed():
    """값 없음·임계 없음(범위 게이트 탈락)은 원천이 crossed 라고 적어도 돌파로 세지 않는다 — 돌파 수·breach·사슬 모두.
    값은 있고 임계만 없으면 「자료 없음」이 아니라 「기준선 없음」(nolevel) — 2026-10-12 점검: 29개가 값이 있는데 자료 없음이었다."""
    ind = lambda i, st, v, lv: {"id": i, "label": i, "state": st, "current": {"value": v, "asOf": "2026-10-01"} if v is not None else None,
                                "nearest": {"level": lv, "distancePct": 1.0} if lv is not None else None}
    mer = {"indicators": [ind("ok", "crossed", 5.3, 5.1), ind("noval", "crossed", None, 5.1), ind("nolv", "crossed", 5.3, None),
                          ind("nostate", None, 5.3, 5.1), ind("near", "near", 5.0, 5.1)],
           "chains": [{"id": "C", "steps": [{"id": "noval"}], "hotStep": None, "n": 1}], "lens": {"score": 10}}
    st = {t["id"]: (t["state"], t["stateLabel"]) for t in bb.triggers(mer)}
    assert st == {"ok": ("crossed", "돌파"), "noval": ("unknown", "자료 없음"), "nolv": ("nolevel", "기준선 없음"),
                  "nostate": ("unknown", "자료 없음"), "near": ("near", "주시")}
    mer["graph"] = {"nodes": [{"id": "nolv", "state": "crossed"}, {"id": "ok", "state": "unknown"}, {"id": "idea", "state": "unknown"}]}
    lens = bb.build_lens(mer)
    assert lens["triggerCounts"] == {"crossed": 1, "unknown": 2, "nolevel": 1, "near": 1}
    assert [t["id"] for t in lens["today"]["breach"]] == ["ok"]
    # 지표가 있는 노드는 트리거 상태를 따르고, 지표 없는 개념 노드는 원천 그대로
    assert {n["id"]: n["state"] for n in lens["nodes"]} == {"nolv": "nolevel", "ok": "crossed", "idea": "unknown"}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print("ok  " + t.__name__)
    print("%d개 통과" % len(tests))


def _official_exports(data, period_month, a):
    """경제 일정 공식값에 그 달 한국 수출 전년비 발표값을 둔다(발표 = 다음 달 1일, 기준 달 규칙은 read_values 와 같다)."""
    y, m = int(period_month[:4]), int(period_month[5:7])
    q = "%d-%02d-01" % (y + (m == 12), m % 12 + 1)
    cal = data.setdefault("economicCalendar", {}).setdefault("officialHistory", {}).setdefault("series", {})
    cal["kr_exports_yoy"] = [{"q": q, "a": a, "c": a, "p": a}]


def test_yoy_guard_official_cross_check_passes_real_surge():
    """지수 대조(10%p)가 어긋나도(지수 +107.6% vs 통관 +93.9%) 공식 발표 전년비와 2%p 안이면 실제 값으로 본다."""
    data = _settled_exports(json.loads(json.dumps(_data())))
    kr = data["economicIndicators"]["kr"]
    k = kr["exports_kr"]["period"]
    kr["exports_kr"]["history"][str(int(k[:4]) - 1) + k[4:]] = kr["exports_kr"]["history"][k] / 1.939
    m = k[:4] + k[5:7]
    kr["exports_idx_kr"] = {"value": 200.0, "period": m, "history": {m: 200.0, str(int(m[:4]) - 1) + m[4:]: 200.0 / 2.076}}
    _official_exports(data, k[:7], 93.7)
    b = bb.build_all(data, _mer(), _now())
    assert not any(i["path"] == "economicIndicators.kr.exports_kr" for i in b["_issues"]), b["_issues"]
    assert any("대조 통과: 공식 발표 전년비 93.7%" in c["note"] for c in b["_checks"])
    _official_exports(data, k[:7], 60.0)                      # 공식값이 많이 다르면 종전대로 suspect
    b = bb.build_all(data, _mer(), _now())
    assert any(i["path"] == "economicIndicators.kr.exports_kr" and "공식 발표 전년비 60.0%" in i["note"] for i in b["_issues"])


def test_meta_health_summary_counts_bundle_suspects():
    """묶음 검사 suspect 가 summary 에도 센다 — 설정 화면 「검증 필요」 알약은 summary 만 읽는다."""
    dh = {"summary": {"total": 3, "ok": 2, "stale": 1, "suspect": 0},
          "items": [{"path": "a.ok", "state": "ok"}, {"path": "b.ok", "state": "ok"}, {"path": "c.old", "state": "stale"}]}
    s = bb.health_summary(dh, [{"path": "a.ok", "state": "suspect"}, {"path": "new.path", "state": "suspect"},
                               {"path": "c.old", "state": "stale"}])
    assert s == {"total": 4, "ok": 1, "stale": 1, "suspect": 2}
    assert dh["summary"]["suspect"] == 0                     # 원본은 건드리지 않는다
    data, b = _exports_case(20.0)                            # 대조 실패 = suspect issue
    m = bb.meta(data, _mer(), {}, _now(), b)
    n_issue = sum(1 for i in m["health"]["issues"] if i["state"] == "suspect")
    assert n_issue >= 1 and m["health"]["summary"]["suspect"] == n_issue


def test_market_flows_investor_daily_view():
    """상세 「수급」 화면용 일별 행 — 코스피 최근 260일 + (있을 때만) 코스닥, 단위 · 기준 시각 동반."""
    v = bundles()["market-flows"]["views"]["investorDaily"]
    kp = v["markets"]["KOSPI"]
    assert v["unit"] == "억원" and 0 < len(kp) <= 260
    assert set(kp[-1]) == {"d", "retail", "foreign", "inst"}
    inv = bb.investor_rows(_data())[-1]
    assert (kp[-1]["d"], kp[-1]["foreign"]) == (inv["date"], inv["foreign"])
    assert v["state"] and v["asOf"]
    has_kq = bool(((_data().get("investorTrading") or {}).get("kosdaq") or {}).get("daily"))
    assert ("KOSDAQ" in v["markets"]) == has_kq                # 코스닥 행이 있을 때만 키를 만든다(봇 data.json 상태와 무관하게)


def test_investor_daily_includes_kosdaq_when_collected():
    d = dict(_data(), investorTrading=dict(_data()["investorTrading"], kosdaq={"daily": [
        {"date": "2026-12-02", "foreign": 1.0, "inst": -2.0, "retail": 3.0, "src": "naver"}]}))
    v = bb.build_all(d, _mer(), _now(), bb.load("toss_snapshot.json", {}))["market-flows"]["views"]["investorDaily"]
    assert v["markets"]["KOSDAQ"] == [{"d": "2026-12-02", "retail": 3.0, "foreign": 1.0, "inst": -2.0}]


def test_partial_month_has_no_change():
    """월 중간 잠정치(관세청 1~10일 누계)는 지난 한 달 값과 견주지 않는다 — 12월 1~10일을 10월 한 달과 견줘 −67% 로 실었다."""
    data = json.loads(json.dumps(_data()))
    ex = _settled_exports(data)["economicIndicators"]["kr"]["exports_kr"]
    k = max(ex["history"])
    nxt = "%04d-%02d-01" % ((int(k[:4]) + 1, 1) if k[5:7] == "12" else (int(k[:4]), int(k[5:7]) + 1))
    ex.update(value=ex["history"][k] * 0.33, period=nxt, kind="1~10일 잠정", final_period=k)
    q = bb.Quotes(data, bb.bi.build(data, _mer())[0], bb.Clock(_now(), data.get("marketCalendarKr"))).get("exports_kr")
    assert q["value"] == ex["value"] and q["change"] is None and q["changePct"] is None
    ex.update(kind="잠정")                                          # 한 달 전체 잠정은 그대로 견준다
    ex["history"][nxt] = ex["value"]
    q = bb.Quotes(data, bb.bi.build(data, _mer())[0], bb.Clock(_now(), data.get("marketCalendarKr"))).get("exports_kr")
    assert q["change"] is not None
