#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""원천 탐침(하루 1회) — 잎마다 원 발표 기관에 「최신 1행」만 물어 source_probe.json 에 남긴다(점검 7단계).

왜: 판정표는 우리 값의 나이만 봐서, 원천이 이미 새 기간을 냈는데 FRED·중계가 늦은 잎(외환보유액 2달, 유로존 물가 1달 등)이
계속 「정상」이었다. data_sla.build_health 가 이 파일을 읽어 잎 항목에 srcLatest 를 달고, 우리 기간이 더 옛것이면
상태를 「behind(원천보다 늦음)」로 바꾼다. 키가 없는 원천(ECOS)은 조용히 건너뛴다 — 시크릿 이름만 코드에 있다.
호출 결과(성공 · 실패)는 tally 에 호스트별로 남겨 주간 보고의 자료원 집계에 합친다(야후 · 나스닥 일정 · KIND · 업비트 포함).
  python scripts/source_probe.py            # 실행(파일 기록)
  python scripts/source_probe.py --dry-run  # 기록 없이 출력
"""
import datetime as dt
import json
import os
import sys
from urllib.parse import urlsplit

import requests

KST = dt.timezone(dt.timedelta(hours=9))
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT = os.path.join(ROOT, "source_probe.json")
UA = {"User-Agent": "Mozilla/5.0 (compatible; econ-dashboard-probe/1.0)"}
TIMEOUT = 20
tally = {}


def _get(url, **kw):
    host = urlsplit(url).hostname or url
    st = tally.setdefault(host, {"calls": 0, "fails": 0, "lastOkAt": None, "lastError": None})
    st["calls"] += 1
    try:
        r = requests.get(url, headers=UA, timeout=TIMEOUT, **kw)
        if r.status_code >= 400:
            st["fails"] += 1
            st["lastError"] = f"HTTP {r.status_code}"
            return None
        st["lastOkAt"] = dt.datetime.now(KST).isoformat(timespec="seconds")
        return r
    except Exception as e:                           # noqa: BLE001 — 한 원천 실패가 전체를 막지 않는다
        st["fails"] += 1
        st["lastError"] = type(e).__name__
        return None


def probe_eurostat():
    """유로존 · 독일 HICP 전년동월비(teicp000, unit=PCH_M12) 최신 1기간 — 속보 포함(lastTimePeriod=1)."""
    r = _get("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/teicp000"
             "?format=JSON&lang=EN&unit=PCH_M12&coicop18=TOTAL&geo=EA&geo=DE&lastTimePeriod=1")
    out = {}
    try:
        j = r.json()
        period = next(iter(j["dimension"]["time"]["category"]["index"]))
        geos = j["dimension"]["geo"]["category"]["index"]
        for geo, path in (("EA", "economicIndicators.eu.cpi_eu"), ("DE", "economicIndicators.de.cpi_de")):
            v = j["value"].get(str(geos[geo]))
            if v is not None:
                out[path] = {"period": period, "value": v, "src": "Eurostat:teicp000"}
    except Exception:                                # noqa: BLE001
        pass
    return out


def probe_nyfed():
    r = _get("https://markets.newyorkfed.org/api/rates/unsecured/effr/last/1.json")
    try:
        row = r.json()["refRates"][0]
        return {"economicIndicators.us.ff_rate": {"period": row["effectiveDate"], "value": row["percentRate"],
                                                  "src": "NY Fed:EFFR"}}
    except Exception:                                # noqa: BLE001
        return {}


def probe_treasury():
    out = {}
    r = _get("https://home.treasury.gov/api/rates/daily_treasury_yield_curve/current.json")
    try:
        j = r.json()
        d, cur = j["effective_date"], j["current"]
        out["yieldCurve.us"] = {"period": d, "value": float(cur["10 Yr"]), "src": "Treasury:par_yield_curve"}
        out["economicIndicators.us.us10y"] = {"period": d, "value": float(cur["10 Yr"]), "src": "Treasury:10Y"}
    except Exception:                                # noqa: BLE001
        pass
    r = _get("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance"
             "?sort=-record_date&page[size]=1&format=json")
    try:
        row = r.json()["data"][0]
        out["economicIndicators.us.tga_us"] = {"period": row["record_date"], "src": "fiscaldata:DTS"}
    except Exception:                                # noqa: BLE001
        pass
    return out


def probe_mof():
    r = _get("https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv")
    try:
        rows = [ln.split(",") for ln in r.content.decode("utf-8", "replace").splitlines() if ln[:4].isdigit()]
        y, mo, da = (int(x) for x in rows[-1][0].split("/"))
        return {"yieldCurve.jp": {"period": f"{y:04d}-{mo:02d}-{da:02d}", "value": float(rows[-1][10]),
                                  "src": "MOF:jgbcme"}}
    except Exception:                                # noqa: BLE001
        return {}


def probe_ecos():
    key = os.environ.get("ECOS_API_KEY")
    if not key:
        return {}
    now = dt.datetime.now(KST)
    start = (now.replace(day=1) - dt.timedelta(days=200)).strftime("%Y%m")
    out = {}
    for path, stat, cycle, item in (("economicIndicators.kr.fx_reserves_kr", "732Y001", "M", "99"),
                                    ("economicIndicators.kr.exports_kr", "901Y118", "M", "T002")):
        r = _get(f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/12/{stat}/{cycle}/{start}/{now:%Y%m}/{item}")
        try:
            rows = r.json()["StatisticSearch"]["row"]
            last = max(rows, key=lambda x: x["TIME"])
            out[path] = {"period": f"{last['TIME'][:4]}-{last['TIME'][4:6]}", "value": float(last["DATA_VALUE"]),
                         "src": f"ECOS:{stat}/{item}"}
        except Exception:                            # noqa: BLE001
            pass
    return out


def ping_tally():
    """야후 · 나스닥 경제 일정 · KIND · 업비트 — 값은 안 쓰고 살아 있는지만 센다(자료원 집계에 합침)."""
    _get("https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?range=1d&interval=1d")
    _get("https://api.nasdaq.com/api/calendar/economicevents?date=" + dt.datetime.now(KST).strftime("%Y-%m-%d"))
    _get("https://kind.krx.co.kr/disclosure/todaydisclosure.do?method=searchTodayDisclosureMain")
    _get("https://api.upbit.com/v1/ticker?markets=KRW-BTC")


def _fresh(hours=20):
    """하루 1회 — 일일 런이 하루 세 번 돌아도 직전 탐침이 20시간 안이면 건너뛴다(--force 로 무시)."""
    try:
        with open(OUT, encoding="utf-8") as f:
            t = dt.datetime.fromisoformat(json.load(f)["checkedAt"])
        return (dt.datetime.now(KST) - t) < dt.timedelta(hours=hours)
    except Exception:                                # noqa: BLE001
        return False


def main(argv):
    if "--force" not in argv and "--dry-run" not in argv and _fresh():
        print("[probe] 직전 탐침이 20시간 안이라 건너뜀")
        return 0
    leaves = {}
    for fn in (probe_eurostat, probe_nyfed, probe_treasury, probe_mof, probe_ecos):
        leaves.update(fn())
    ping_tally()
    now = dt.datetime.now(KST).isoformat(timespec="seconds")
    for v in leaves.values():
        v["checkedAt"] = now
    out = {"checkedAt": now, "leaves": leaves, "tally": tally}
    text = json.dumps(out, ensure_ascii=False, indent=1)
    if "--dry-run" in argv:
        print(text)
        return 0
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print(f"[probe] 잎 {len(leaves)}개 · 호스트 {len(tally)}곳 기록")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
