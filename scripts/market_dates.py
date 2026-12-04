# -*- coding: utf-8 -*-
"""시장별 「마지막으로 열린 장 날짜」 — 이력 칸 이름 · 등락 목록 기준일의 단일 기준(점검 판 3 1단계, 결정 2 = 그 시장의 거래일).

종전엔 칸 이름을 한국 날짜(주말만 거름)로 붙여 자정~09시에 「오늘 칸」이 장 열리기 전에 생겼다(코스피 12-04 칸 = 12/2 종가,
뉴욕 12/3 장이 12-03 · 12-04 두 칸, 닛케이 12/3 종가가 「12-04」). 외부 호출 0.
- KR: 서울 날짜, 09:00 전이면 직전 거래일. 휴장일 = worker.js KR_HOLIDAYS(단일 원천, watchdog 과 같은 읽기).
- US: 뉴욕 날짜, 09:30 전이면 직전 거래일. 휴장일 = nyse_calendar.
- JP · CN · HK: 현지 날짜, 개장(09:00 · 09:30 · 09:30) 전이면 직전 평일. 현지 휴장일은 모른다 — 그날은 현재가가
  직전 종가와 같아 칸이 생기지 않는다.
- FX: UTC 날짜(야후 외환 일봉 = 런던 날짜와 같은 경계, 서울 외환시장 09:00~02:00 장도 한 칸), 주말은 직전 금요일.
- CMDTY: CME 거래일 — 뉴욕 18:00 뒤 저녁 장은 다음 거래일, 주말은 직전 금요일. 원천마다 경계가 달라
  장 전 칸 지우기는 하지 않는다(ICE 연성 원자재는 저녁 장이 없어 현재가 = 직전 종가 → 칸이 생기지 않는다).
"""
import datetime as dt
import os
import re
import zoneinfo

import nyse_calendar

KST = dt.timezone(dt.timedelta(hours=9))
NY = zoneinfo.ZoneInfo("America/New_York")
_ONE = dt.timedelta(days=1)

# 시장 → (시간대, 개장 시, 분). 이 시장들은 칸 이름을 확실히 알아 장 전 칸을 지운다.
_OPEN = {
    "KR": (KST, 9, 0),
    "US": (NY, 9, 30),
    "JP": (zoneinfo.ZoneInfo("Asia/Tokyo"), 9, 0),
    "CN": (zoneinfo.ZoneInfo("Asia/Shanghai"), 9, 30),
    "HK": (zoneinfo.ZoneInfo("Asia/Hong_Kong"), 9, 30),
}
INDEX_MARKET = {"KOSPI": "KR", "KOSDAQ": "KR", "SP500": "US", "NASDAQ": "US", "SOX": "US",
                "Nikkei": "JP", "Shanghai": "CN", "HSI": "HK"}
_KR_HOLIDAYS = None


def kr_holidays():
    """한국 휴장일(KST 날짜 문자열 집합) — worker.js KR_HOLIDAYS. 못 읽으면 빈 집합(주말만 거른다)."""
    global _KR_HOLIDAYS
    if _KR_HOLIDAYS is None:
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cloudflare-worker", "worker.js"),
                      encoding="utf-8") as f:
                m = re.search(r"KR_HOLIDAYS\s*=\s*new Set\(\[(.*?)\]\)", f.read(), re.S)
            _KR_HOLIDAYS = frozenset(re.findall(r"\d{4}-\d{2}-\d{2}", m.group(1))) if m else frozenset()
        except OSError:
            _KR_HOLIDAYS = frozenset()
    return _KR_HOLIDAYS


def _open_day(market, d):
    if d.weekday() >= 5:
        return False
    if market == "KR":
        return d.isoformat() not in kr_holidays()
    if market == "US":
        return nyse_calendar.is_trading_day(d)
    return True


def market_of(cat, name):
    """이력 갈래 · 이름 → 시장 코드. 지수는 거래소, 환율은 FX, 원자재는 CMDTY."""
    if cat == "indices":
        return INDEX_MARKET.get(name, "US")
    return "FX" if cat == "fx" else "CMDTY"


def session_date(market, t):
    """t(aware datetime) 시점에 「마지막으로 열린 장」의 날짜(YYYY-MM-DD). 장이 열리기 전이면 직전 거래일."""
    if market in _OPEN:
        tz, h, m = _OPEN[market]
        loc = t.astimezone(tz)
        d = loc.date()
        if (loc.hour, loc.minute) < (h, m):
            d -= _ONE
        while not _open_day(market, d):
            d -= _ONE
        return d.isoformat()
    if market == "FX":
        d = t.astimezone(dt.timezone.utc).date()
    else:                                                    # CMDTY — CME 거래일
        ny = t.astimezone(NY)
        d = ny.date() + (_ONE if ny.hour >= 18 and ny.weekday() not in (4, 5) else dt.timedelta(0))
    while d.weekday() >= 5:
        d -= _ONE
    return d.isoformat()


def prunes_future(market):
    """칸 이름을 확실히 아는 시장인가 — 그 시장 거래일보다 뒤 날짜 칸은 가짜(장 열리기 전 칸)라 지운다."""
    return market in _OPEN


def parse_ts(v):
    """ISO 시각 문자열 → aware datetime(시간대 없으면 KST). 못 읽으면 None."""
    try:
        d = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=KST)


_SPOT_SPECS = (("indices", "price"), ("fx", "rate"), ("commodities", "price"))


def reconcile_history(data, now, prev=None):
    """시세 이력 끝 칸을 현재가와 맞춘다 → (고친 계열 수, 지운 장 전 칸 수). fetch_data 풀 런과 merge_newer 가 같이 쓴다.

    칸 이름 = 그 시장의 「마지막으로 열린 장」 날짜. 현재가의 원천 시각(srcAt)이 속한 장에 붙인다 — 자정 넘어 받은 전 거래일
    값이 새 칸이 되지 않는다. srcAt 이 없으면 그 시장이 현지 날짜로 오늘 장일 때만 손댄다(자정~개장 사이 값은 어느 장 것인지 모른다).
    거래소 지수는 그 시장 거래일보다 뒤 날짜 칸(장 열리기 전 칸)을 지우고, 직전 빌드(prev)에만 있는 칸 중 끝 칸과 이번 거래일
    사이 날짜를 되살린다 — 원천 일봉이 하루를 빠뜨려도(닛케이 12/3 칸) 한 번 붙인 칸이 다음 런에 사라지지 않는다."""
    hist = (data or {}).get("history") or {}
    phist = (prev or {}).get("history") or {}
    synced = pruned = 0
    for cat, field in _SPOT_SPECS:
        spot_map = data.get(cat) or {}
        for name, arr in (hist.get(cat) or {}).items():
            if not isinstance(arr, list) or not arr or not isinstance(arr[-1], dict):
                continue
            mk = market_of(cat, name)
            cap = session_date(mk, now)
            if prunes_future(mk):
                while len(arr) > 1 and str(arr[-1].get("date", "")) > cap:
                    arr.pop()                                  # 장 열리기 전 칸
                    pruned += 1
            spot_obj = spot_map.get(name) or {}
            if spot_obj.get("stale"):
                continue   # 직전 값 보존분을 '오늘 점'으로 붙이면 신선도 판정이 속는다
            try:
                spot = float(spot_obj.get(field))
            except (TypeError, ValueError):
                continue
            if spot <= 0:
                continue
            at = parse_ts(spot_obj.get("srcAt"))
            if at and at <= now + dt.timedelta(minutes=5):
                target = min(session_date(mk, at), cap)
            elif mk in _OPEN and now.astimezone(_OPEN[mk][0]).date().isoformat() != cap:
                continue                                       # 시각 모르는 값 + 오늘 장 전 — 어느 장 값인지 모른다
            else:
                target = cap
            last_date = str(arr[-1].get("date", ""))
            if prunes_future(mk) and last_date < target:
                pa = (phist.get(cat) or {}).get(name)
                carry = [p for p in (pa if isinstance(pa, list) else [])
                         if isinstance(p, dict) and last_date < str(p.get("date", "")) < target and p.get("close") is not None]
                if carry:
                    arr.extend(dict(p) for p in carry)         # 원천 일봉이 빠뜨린 칸을 직전 빌드에서 잇는다
                    last_date = str(arr[-1].get("date", ""))
            last = arr[-1]
            try:
                last_close = float(last.get("close"))
            except (TypeError, ValueError):
                continue
            if last_date == target:
                if abs(spot - last_close) > 1e-9:
                    last["close"] = round(spot, 4)
                    synced += 1
            elif last_date and last_date < target:
                # 새 거래일 — 값이 유의미하게(>0.01%) 다를 때만 그 거래일 점 추가(휴장일엔 값이 같아 칸이 안 생긴다)
                if abs(spot - last_close) / (abs(last_close) or 1.0) > 1e-4:
                    arr.append({"date": target, "close": round(spot, 4)})
                    synced += 1
            # last_date > target (원천 시각이 더 옛 장) 는 건드리지 않음
    return synced, pruned
