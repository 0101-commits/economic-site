# -*- coding: utf-8 -*-
"""시장별 「마지막으로 열린 장 날짜」 — 이력 칸 이름 · 등락 목록 기준일의 단일 기준(점검 판 3 1단계, 결정 2 = 그 시장의 거래일).

종전엔 칸 이름을 한국 날짜(주말만 거름)로 붙여 자정~09시에 「오늘 칸」이 장 열리기 전에 생겼다(코스피 12-04 칸 = 12/2 종가,
뉴욕 12/3 장이 12-03 · 12-04 두 칸, 닛케이 12/3 종가가 「12-04」). 외부 호출 0.
- KR: 서울 날짜, 09:00 전이면 직전 거래일. 휴장일 = worker.js KR_HOLIDAYS(단일 원천, watchdog 과 같은 읽기).
- US: 뉴욕 날짜, 09:30 전이면 직전 거래일. 휴장일 = nyse_calendar.
- JP · CN · HK: 현지 날짜, 개장(09:00 · 09:30 · 09:30) 전이면 직전 평일. 현지 휴장일 = 아래 _ASIA_HOLIDAYS(공식 공지, 없는 해는 평일 규칙).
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
# 시장 → 정규장 마감(현지 시, 분). 일본은 2024-11-05 부터 15:30(종전 15:00). 홍콩은 16:00 뒤 종가 결정 단일가(~16:10)가 있지만
# 마감 판정은 정규장 끝 16:00 으로 잰다 — 이 시각 뒤 값이면 그 장의 마지막 값이다(build_bundles 신선도 판정).
_CLOSE = {"KR": (15, 30), "US": (16, 0), "JP": (15, 30), "CN": (15, 0), "HK": (16, 0)}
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

# ── 아시아 휴장표 (평일 휴장일만 · 공식 거래소 공지에서 받음, 2026-12-04) ─────────────────────────────
# 표에 없는 해는 평일 규칙으로 떨어진다(로그 경고 1줄). 날짜를 기억으로 더하지 말 것 — 공지가 나오면 그 URL 에서 옮긴다.
# JP — JPX(도쿄증권거래소) Market Holidays, 2026-02-06 갱신. 토 · 일 휴장일은 뺐다.
#   https://www.jpx.co.jp/english/corporate/about-jpx/calendar/index.html
# CN — 상하이증권거래소 「关于上海证券交易所2026年部分节假日休市安排的通知」(2025-12-22, 조정 근무일 없음).
#   https://www.sse.com.cn/disclosure/announcement/general/c/c_20251222_10802507.shtml
#   2027 = 국무원 판공청 「关于2027年部分节假日安排的通知」(국판발명전〔2026〕10호, 2026-11-05)의 쉬는 날 중 평일. 거래소는 이 통지의
#   쉬는 날에 휴장하고 주말 조정 근무일엔 열지 않는다(2026 거래소 표 = 2026 국무원 통지의 평일과 같다). 거래소 2027 통지는 보통
#   12월 하순에 나온다 — 나오면 https://www.sse.com.cn/disclosure/dealinstruc/closed/list/ 에서 대조할 것.
#   https://www.gov.cn/zhengce/content/202611/content_7085101.htm
# HK — 홍콩증권거래소 통지 CT/075/2025(2026), CT/077/26(2027, 2026-06-01). 반일장은 휴장이 아니라 뺐다.
#   https://www.hkex.com.hk/Services/Circulars-and-Notices/Participant-and-Members-Circulars/SEHK/2025/SEHK_CT_075_2025?sc_lang=en
#   https://www.hkex.com.hk/Services/Circulars-and-Notices/Participant-and-Members-Circulars/SEHK/2026/SEHK_CT_077_2026Jun01162846?sc_lang=en
def _days(*ds):
    return frozenset(ds)


_ASIA_HOLIDAYS = {
    "JP": {
        2026: _days("2026-01-01", "2026-01-02", "2026-01-12", "2026-02-11", "2026-02-23", "2026-03-20", "2026-04-29",
                    "2026-05-04", "2026-05-05", "2026-05-06", "2026-07-20", "2026-08-11", "2026-09-21", "2026-09-22",
                    "2026-09-23", "2026-10-12", "2026-11-03", "2026-11-23", "2026-12-31"),
        2027: _days("2027-01-01", "2027-01-11", "2027-02-11", "2027-02-23", "2027-03-22", "2027-04-29", "2027-05-03",
                    "2027-05-04", "2027-05-05", "2027-07-19", "2027-08-11", "2027-09-20", "2027-09-23", "2027-10-11",
                    "2027-11-03", "2027-11-23", "2027-12-31"),
    },
    "CN": {
        2026: _days("2026-01-01", "2026-01-02", "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19", "2026-02-20",
                    "2026-02-23", "2026-04-06", "2026-05-01", "2026-05-04", "2026-05-05", "2026-06-19", "2026-09-25",
                    "2026-10-01", "2026-10-02", "2026-10-05", "2026-10-06", "2026-10-07"),
        2027: _days("2027-01-01", "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10", "2027-02-11", "2027-02-12",
                    "2027-04-05", "2027-05-03", "2027-05-04", "2027-05-05", "2027-06-09", "2027-09-15", "2027-10-01",
                    "2027-10-04", "2027-10-05", "2027-10-06", "2027-10-07"),
    },
    "HK": {
        2026: _days("2026-01-01", "2026-02-17", "2026-02-18", "2026-02-19", "2026-04-03", "2026-04-06", "2026-04-07",
                    "2026-05-01", "2026-05-25", "2026-06-19", "2026-07-01", "2026-10-01", "2026-10-19", "2026-12-25"),
        2027: _days("2027-01-01", "2027-02-08", "2027-02-09", "2027-03-26", "2027-03-29", "2027-04-05", "2027-05-13",
                    "2027-06-09", "2027-07-01", "2027-09-16", "2027-10-01", "2027-10-08", "2027-12-27"),
    },
}
_WARNED = set()


def _asia_closed(market, d):
    """JP · CN · HK 공휴일인가. 그 해가 표에 없으면 False(평일 규칙) + 로그 경고 한 줄."""
    years = _ASIA_HOLIDAYS.get(market) or {}
    ds = years.get(d.year)
    if ds is None:
        if (market, d.year) not in _WARNED:
            _WARNED.add((market, d.year))
            print("[market_dates] %s %d 휴장표 없음 — 평일 규칙으로 처리" % (market, d.year))
        return False
    return d.isoformat() in ds


def is_open_day(market, d):
    """그 시장의 거래일인가(주말 · 휴장일 아님). spot_sla 도 같이 쓴다."""
    return _open_day(market, d)


def _open_day(market, d):
    if d.weekday() >= 5:
        return False
    if market == "KR":
        return d.isoformat() not in kr_holidays()
    if market == "US":
        return nyse_calendar.is_trading_day(d)
    return not _asia_closed(market, d)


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


def local_today(market, t):
    """t 시점 그 시장 현지 날짜(date)."""
    return t.astimezone(_OPEN[market][0]).date()


def session_close(market, t):
    """t 시점 「마지막으로 열린 장」의 정규장 마감 시각(aware). 장중이면 오늘 마감 시각(아직 오지 않은 시각)이다."""
    tz = _OPEN[market][0]
    d = dt.date.fromisoformat(session_date(market, t))
    h, m = _CLOSE[market]
    return dt.datetime(d.year, d.month, d.day, h, m, tzinfo=tz)


def step_open_day(market, d, step):
    """d 에서 step(+1 · −1)일씩 움직여 처음 만나는 그 시장 거래일(d 자신은 빼고)."""
    d += dt.timedelta(days=step)
    while not _open_day(market, d):
        d += dt.timedelta(days=step)
    return d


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
