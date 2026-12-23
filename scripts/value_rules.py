"""시세 값의 정합 규칙 — 값 · 기준가 · 등락률이 서로 맞는가. data_sla.build_health 가 부른다(저장을 막지 않는다).

어긴 칸은 판정표에서 suspect 가 되고, 화면은 꼬리표와 함께 등락을 「—」로 두며, 알림은 그 칸을 판정하지 않는다.
  1 등락률 = 값 ÷ 기준가 − 1 (차이 0.05%p + 저장 자릿수의 반올림 몫 안)
  2 기준일 = 값의 거래일 바로 앞 거래일(달력을 아는 시장만 정확히, 그 밖은 순서와 간격만)
  3 등락률은 있는데 기준일 · 자료일 · 원천 시각이 모두 없으면 「기준일 없음」
  4 시계열에 0 이나 음수 칸이 없다 — 시계열 줄만 표시하고 등락은 둔다
견주는 두 값의 기간이 같은지는 data_sla(mixed)와 read_values.partial_span 이 본다.
"""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import nyse_calendar

CHANGE_TOL = 0.05          # %p
MAX_BASE_GAP = 11          # 일 — 가장 긴 연휴(설 · 추석 · 춘절)와 주말
NO_DATE = "기준일 없음"
UNVERIFIED = "검증 필요"
_KST = timezone(timedelta(hours=9))
_US = ("SP500", "NASDAQ", "SOX")
_KR = ("KOSPI", "KOSDAQ")


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _day(v):
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _base_day_problem(name, leaf, cal_kr):
    base_day = _day(leaf.get("baseDate"))
    if base_day is None:
        return None
    try:
        at = datetime.fromisoformat(str(leaf.get("srcAt")))
    except ValueError:
        at = None
    if name in _US and at is not None and at.tzinfo:
        want = nyse_calendar.prev_trading_day(at.astimezone(ZoneInfo("America/New_York")).date())
        return None if base_day == want else f"기준일 {base_day} ≠ 직전 거래일 {want}"
    traded = _day(leaf.get("as_of")) or (at.astimezone(_KST).date() if at is not None and at.tzinfo else None)
    if name in _KR and traded and ((cal_kr or {}).get("today") or {}).get("date") == traded.isoformat():
        want = _day((cal_kr.get("previousBusinessDay") or {}).get("date"))
        if want and base_day != want:
            return f"기준일 {base_day} ≠ 직전 거래일 {want}"
    if traded and not 0 < (traded - base_day).days <= MAX_BASE_GAP:
        return f"기준일 {base_day} 이 값의 날짜 {traded} 의 앞 거래일이 아님"
    return None


def check(data):
    """{경로: (사유, 꼬리표)} — indices · fx · commodities 의 현재가와 그 시계열."""
    bad = {}
    cal_kr = data.get("marketCalendarKr") if isinstance(data.get("marketCalendarKr"), dict) else {}
    for top in ("indices", "fx", "commodities"):
        for name, leaf in (data.get(top) or {}).items():
            chg = _num(leaf.get("change")) if isinstance(leaf, dict) else None
            if chg is None:
                continue
            price = _num(leaf.get("price", leaf.get("rate")))
            base = _num(leaf.get("base"))
            why = None
            # 값은 소수 2자리로 저장된다 — 천연가스 3.45 는 반올림만으로 0.15%p 가 어긋난다
            if price and base and abs((price / base - 1) * 100 - chg) > CHANGE_TOL + 0.5 / base:
                why = f"등락률 {chg:+.2f}% ≠ 값 ÷ 기준가 {(price / base - 1) * 100:+.2f}%"
            why = why or _base_day_problem(name, leaf, cal_kr)
            if why:
                bad[f"{top}.{name}"] = (why, UNVERIFIED)
            elif not any(leaf.get(k) for k in ("baseDate", "as_of", "asOf", "asof", "srcAt")):
                bad[f"{top}.{name}"] = ("값의 날짜를 모름", NO_DATE)
        for name, rows in (((data.get("history") or {}).get(top)) or {}).items():
            n = sum(1 for r in rows if isinstance(r, dict) and _num(r.get("close")) is not None and r["close"] <= 0) if isinstance(rows, list) else 0
            if n:
                bad[f"history.{top}.{name}"] = (f"시계열에 0 이하 칸 {n}개", UNVERIFIED)
    return bad
