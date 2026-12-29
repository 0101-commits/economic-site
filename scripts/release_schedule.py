# -*- coding: utf-8 -*-
"""잎별 다음 발표 시각(점검 7단계) — 거시 94잎 모두에 「다음 발표」를 붙여 Worker 깨움 표(data_meta.releaseAt)를 넓힌다.

종전엔 경제 일정 이름 → 잎 표(fetch_data.CALENDAR_INDICATOR_MAP) 31잎만 발표 틈을 봤다. 여기서는 잎마다
  ① 기계가 읽는 일정(확실): FRED releases/dates(키 있을 때, 잎의 source 가 FRED:<계열>이면 모두) · ONS 발표 일정 RSS ·
     연준 calendar.json(FOMC)
  ② 없으면 주기로 추정(estimated): 다음 기간 끝 + 통상 공표 지연
로 다음 발표 시각을 정한다. 깨움은 ①(확실)만 쓴다 — 추정으로 풀 런을 깨우면 빗나갈 때마다 런을 낭비한다.
Worker 는 발표 +1 · +3 · +6 · +12 · +29 · +40분에 깨우고, 그래도 안 들어오면 +180분에 한 번 더 깨운다(worker.RELEASE_WAKE_MIN).
키 · 네트워크가 없으면 조용히 ②만 낸다.
"""
import datetime as dt
import json
import os
import re
import xml.etree.ElementTree as ET

import requests

import us_release_dates

KST = dt.timezone(dt.timedelta(hours=9))
UTC = dt.timezone.utc
try:
    import zoneinfo
    NY, LONDON = zoneinfo.ZoneInfo("America/New_York"), zoneinfo.ZoneInfo("Europe/London")
except Exception:                                    # noqa: BLE001
    NY, LONDON = dt.timezone(dt.timedelta(hours=-5)), UTC
UA = {"User-Agent": "Mozilla/5.0 (compatible; econ-dashboard/1.0)"}

# 주기별 「다음 기간 끝 → 공표」 통상 지연(일) — 추정용
LAG_DAYS = {"daily": 1, "weekly": 5, "monthly": 15, "quarterly": 50, "annual": 180}
# 잎별 공표 지연(일)이 주기 통상값과 크게 다른 곳 — ONS 실업률(3개월 이동 평균)은 끝 달 뒤 약 6~7주에 나온다.
# 통상 15일로 셈하면 12월 중순에 나올 10월 끝 값을 11-15 로 적어, 「다음 발표」가 이미 지난 날로 보였다.
# 고용 · 산업활동 · 소비 · 주택은 다음다음 달 초까지, 케이스-실러는 두 달 뒤 마지막 화요일에 나온다(12월에 정상인 10월분을 지연으로 셌다, 2026-12-23).
PATH_LAG_DAYS = {"economicIndicators.uk.unemployment_uk": 46,
                 **{f"economicIndicators.{p}": 32 for p in (
                     "de.unemployment_de", "eu.unemployment_eu", "jp.unemployment_jp", "kr.ip_all_kr", "kr.ip_kr",
                     "kr.retail_kr", "kr.mortgage_rate_kr", "us.core_pce_us", "us.pce_us")},
                 "economicIndicators.kr.current_account_kr": 39,
                 **{f"realestate.kr.{p}": 32 for p in (
                     "housing_complete_kr", "housing_permit_kr", "housing_start_kr", "unsold_total_kr", "trade_count_kr")},
                 "realestate.kr.trade_count_kr_rone": 46,
                 "realestate.us.new_home_sales": 28,
                 "realestate.us.case_shiller_20city": 60, "realestate.us.case_shiller_national": 60}
# FRED 발표 시각(뉴욕 현지) — 기본 08:30, 아닌 것만 적는다(릴리스 id)
FRED_RELEASE_TIME = {18: (16, 15), 20: (16, 30)}      # H.15 금리 · H.8
# 잎 → ONS 발표 제목 키워드(영국 발표는 런던 07:00)
ONS_KEYWORDS = {"economicIndicators.uk.cpi_uk": "Consumer price inflation",
                "economicIndicators.uk.gdp_uk": "GDP monthly estimate",
                "economicIndicators.uk.gdp_yoy_uk": "GDP monthly estimate",
                "economicIndicators.uk.unemployment_uk": "Labour market overview"}


def _leaves(data):
    for top in ("economicIndicators", "realestate"):
        for group, leaves in ((data or {}).get(top) or {}).items():
            if isinstance(leaves, dict):
                for k, v in leaves.items():
                    if isinstance(v, dict):
                        yield f"{top}.{group}.{k}", v


def _fred_series(leaf):
    m = re.match(r"^FRED:([A-Z0-9_]+)", str(leaf.get("source") or ""))
    return m.group(1) if m else None


def fred_next(series, today, key, cache):
    """FRED 계열 → 다음 발표 시각(UTC aware) 또는 None. releases/dates(include_release_dates_with_no_data)."""
    if not key or not series:
        return None
    try:
        rid = cache.get(("rid", series))
        if rid is None:
            r = requests.get("https://api.stlouisfed.org/fred/series/release",
                             params={"series_id": series, "api_key": key, "file_type": "json"}, headers=UA, timeout=15)
            rid = r.json()["releases"][0]["id"]
            cache[("rid", series)] = rid
        if ("dates", rid) not in cache:
            r = requests.get("https://api.stlouisfed.org/fred/release/dates",
                             params={"release_id": rid, "api_key": key, "file_type": "json", "sort_order": "asc",
                                     "realtime_start": today.isoformat(), "include_release_dates_with_no_data": "true",
                                     "limit": 3}, headers=UA, timeout=15)
            cache[("dates", rid)] = [x["date"] for x in r.json().get("release_dates", []) if x["date"] >= today.isoformat()]
        # FRED 달력이 비면(이듬해 날짜를 아직 안 실은 12월 하순) 미국 공식 일정표의 날짜를 쓴다
        ds = cache[("dates", rid)] or us_release_dates.between(rid, today.isoformat(), (today + dt.timedelta(days=62)).isoformat())
        if not ds:
            return None
        y, m, d = (int(x) for x in ds[0].split("-"))
        h, mi = FRED_RELEASE_TIME.get(rid, (8, 30))
        return dt.datetime(y, m, d, h, mi, tzinfo=NY).astimezone(UTC)
    except Exception:                                # noqa: BLE001 — 일정 못 읽으면 추정으로
        return None


def ons_schedule():
    """ONS 발표 일정 RSS → [(제목, 발표 시각 UTC)] — 제목 끝에 「: 17 December 2026」, 시각은 런던 07:00."""
    out = []
    try:
        raw = requests.get("https://www.ons.gov.uk/releasecalendar?rss", headers=UA, timeout=15).content
        if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:      # 외부 개체 · 반복 개체 공격 차단(stdlib 파서)
            return out
        root = ET.fromstring(raw)
        for it in root.iter("item"):
            title = (it.findtext("title") or "")
            m = re.search(r":\s*(\d{1,2} \w+ \d{4})\s*$", title)
            if m:
                d = dt.datetime.strptime(m.group(1), "%d %B %Y")
                out.append((title, dt.datetime(d.year, d.month, d.day, 7, 0, tzinfo=LONDON).astimezone(UTC)))
    except Exception:                                # noqa: BLE001
        pass
    return out


def fomc_schedule():
    """연준 calendar.json → FOMC 결정일 14:00 ET(UTC aware) 목록."""
    out = []
    try:
        j = json.loads(requests.get("https://www.federalreserve.gov/json/calendar.json", headers=UA, timeout=15)
                       .content.decode("utf-8-sig"))
        for ev in j.get("events", []):
            if ev.get("type") == "FOMC" or "FOMC Meeting" in (ev.get("title") or ""):
                y, mo = (int(x) for x in ev["month"].split("-"))
                last = max(int(x) for x in re.findall(r"\d+", str(ev.get("days"))))
                out.append(dt.datetime(y, mo, last, 14, 0, tzinfo=NY).astimezone(UTC))
    except Exception:                                # noqa: BLE001
        pass
    return out


def estimate(asof, cadence, path=None):
    """주기 추정 — 다음 기간 끝 + 통상 지연(잎별 지연이 있으면 그것), 한국 09:00 기준(UTC aware). 모르면 None."""
    if not asof or cadence not in LAG_DAYS:
        return None
    n = {"monthly": 1, "quarterly": 3, "annual": 12}.get(cadence)
    if n:
        y, m = asof.year, asof.month + 2 * n            # 지금 값의 다음 기간 끝 = 한 기간 건너 시작
        while m > 12:
            y, m = y + 1, m - 12
        end = dt.date(y, m, 1) - dt.timedelta(days=1)
    else:
        end = asof + dt.timedelta(days=7 if cadence == "weekly" else 1)
    d = end + dt.timedelta(days=PATH_LAG_DAYS.get(path, LAG_DAYS[cadence]))
    return dt.datetime(d.year, d.month, d.day, 9, 0, tzinfo=KST).astimezone(UTC)


def leaf_table(data, now=None, fred_key=None, use_network=True):
    """잎 → {"next": ISO(UTC 분), "confidence": "scheduled"|"estimated"}. 잎마다 하나(94/94가 목표)."""
    import data_sla
    now = now or dt.datetime.now(KST)
    today = now.astimezone(NY).date()
    key = fred_key if fred_key is not None else os.environ.get("FRED_API_KEY")
    cache, ons, fomc = {}, (ons_schedule() if use_network else []), (fomc_schedule() if use_network else [])
    out = {}
    for path, leaf in _leaves(data):
        if data_sla.is_tombstoned(path):
            continue
        at, conf = None, "estimated"
        if use_network:
            kw = ONS_KEYWORDS.get(path)
            if kw:
                cands = [t for ti, t in ons if kw in ti and t > now]
                at = min(cands) if cands else None
            elif path.endswith("ff_target") and fomc:
                nxt = [t for t in fomc if t > now]
                at = min(nxt) if nxt else None
            else:
                at = fred_next(_fred_series(leaf), today, key, cache)
            conf = "scheduled" if at else "estimated"
        if at is None:
            asof = data_sla._extract_asof(leaf)
            at = estimate(asof, data_sla.infer_cadence(leaf, data_sla._raw_asof(leaf)), path)
        if at is not None:
            out[path] = {"next": at.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ"), "confidence": conf}
    return out


def leaf_wake_times(data, now=None, back_min=185, ahead_h=36, cap=24):   # 185 = +180분 재시도까지 목록에 남긴다
    """Worker 깨움 시각 목록 — 확실한(scheduled) 발표만, 창 안의 것(check_releases.wake_times 와 같은 창)."""
    now = now or dt.datetime.now(KST)
    lo, hi = now - dt.timedelta(minutes=back_min), now + dt.timedelta(hours=ahead_h)
    out = set()
    for v in leaf_table(data, now).values():
        if v["confidence"] != "scheduled":
            continue
        t = dt.datetime.strptime(v["next"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=UTC)
        if lo <= t <= hi:
            out.add(v["next"])
    return sorted(out)[:cap]
