# -*- coding: utf-8 -*-
"""현재가 33종 판정 — 장이 열려 있는 동안만, 원천 시각(srcAt) 나이로 잰다(2026-12-04 점검 2단계).

왜: 판정표는 history 만 봐서 현재가가 19시간 멈춰도 「정상」이었다(미국 장중 11종 멈춤). 닫힌 장은 판정하지 않고,
열린 장은 5분 수집 대상 15분 · 매시 수집 대상 90분을 넘으면 지연(warn), 3시간을 넘으면 멈춤(error)이다.
열린 지 얼마 안 된 때는 장이 연 뒤 지난 시간만 센다(개장 직후 직전 마감 값이 남아 있는 건 정상).
일본 · 중국 · 홍콩 공휴일은 market_dates 의 휴장표를 쓴다(없는 해는 주말만 거른다).
"""
import datetime as dt

try:
    import zoneinfo
    NY = zoneinfo.ZoneInfo("America/New_York")
    TOKYO = zoneinfo.ZoneInfo("Asia/Tokyo")
    SHANGHAI = zoneinfo.ZoneInfo("Asia/Shanghai")
    HK = zoneinfo.ZoneInfo("Asia/Hong_Kong")
except Exception:                                    # noqa: BLE001 — tzdata 가 없으면 고정 오프셋(서머타임 무시)
    NY = dt.timezone(dt.timedelta(hours=-5))
    TOKYO = dt.timezone(dt.timedelta(hours=9))
    SHANGHAI = HK = dt.timezone(dt.timedelta(hours=8))
KST = dt.timezone(dt.timedelta(hours=9))

try:
    import nyse_calendar
except Exception:                                    # noqa: BLE001
    nyse_calendar = None
try:
    import market_dates
except Exception:                                    # noqa: BLE001
    market_dates = None

WARN_FAST_MIN, WARN_HOURLY_MIN, ERROR_MIN = 15, 90, 180
# 5분 수집 대상(fetch_data._LIGHT_*) — 나머지는 매시 수집
FAST = {"indices.KOSPI", "indices.KOSDAQ", "indices.SP500", "indices.NASDAQ",
        "fx.USDKRW", "fx.USDJPY",
        "commodities.WTI", "commodities.Gold", "commodities.Silver", "commodities.Copper",
        "commodities.NatGas", "commodities.Wheat", "commodities.Corn", "commodities.Soybean"}

# 시장 창(현지 분, 시작·끝) — 시작 > 끝이면 자정을 넘는 창. 거래일 달력은 시장마다 다르다.
_KR = ("kr", None, [(9 * 60, 15 * 60 + 30)])
_US = ("ny", None, [(9 * 60 + 30, 16 * 60)])
_GLOBEX = ("ny", None, [(18 * 60, 17 * 60)])
_SOFTS = ("ny", None, [(4 * 60 + 45, 13 * 60)])                       # ICE 미국 소프트(커피 · 설탕 · 코코아)
_GRAINS = ("ny", None, [(20 * 60, 8 * 60 + 45), (9 * 60 + 30, 14 * 60 + 20)])
MARKETS = {
    "indices.KOSPI": _KR, "indices.KOSDAQ": _KR,
    "indices.SP500": _US, "indices.NASDAQ": _US, "indices.SOX": _US,
    "indices.Nikkei": ("jp", TOKYO, [(9 * 60, 11 * 60 + 30), (12 * 60 + 30, 15 * 60 + 30)]),
    "indices.Shanghai": ("cn", SHANGHAI, [(9 * 60 + 30, 11 * 60 + 30), (13 * 60, 15 * 60)]),
    "indices.HSI": ("hk", HK, [(9 * 60 + 30, 12 * 60), (13 * 60, 16 * 60)]),
    "commodities.Coffee": _SOFTS, "commodities.Sugar": _SOFTS, "commodities.Cocoa": _SOFTS,
    "commodities.Wheat": _GRAINS, "commodities.Corn": _GRAINS, "commodities.Soybean": _GRAINS,
    "commodities.Rice": _GRAINS,
}
# 시각 없이 날짜만 있거나(GoldKRW · 두바이유) 원천 시각을 아직 안 싣는 칸(환율 3종) — 판정하지 않고 unknown 으로 드러낸다.


# 하루에 한 번 나오는 값은 분 단위 잣대로 재면 날마다 늦음이 된다.
# 유로/달러: 값은 하루 한 번 갱신되는 환율표(open.er-api)의 것이고 시각도 그 갱신 시각이다 — 하루 + 여유 2시간.
DAILY_MIN = {"fx.EURUSD": 26 * 60}
# 국내 금: 거래일 D 의 종가는 다음 영업일에 공개된다(늦은 쪽 원천 = 금융위 시세정보, 13시 이후) — 14시 전에는 전전 거래일까지 정상.
GOLD_PUBLISHED_HOUR = 14


def _kr_open(d):
    return market_dates.is_open_day("KR", d) if market_dates else d.weekday() < 5


def _gold_due(now):
    """지금 적어도 있어야 하는 국내 금 종가의 거래일."""
    local = now.astimezone(KST)
    # 쉬는 날에는 새 공개가 없지만 직전 거래일 종가의 공개일은 그다음 영업일이므로 전전 거래일까지 정상이다.
    d, need = local.date(), 1 if local.hour >= GOLD_PUBLISHED_HOUR and _kr_open(local.date()) else 2
    while need:
        d -= dt.timedelta(days=1)
        need -= _kr_open(d)
    return d


def _market_for(path):
    if path in MARKETS:
        return MARKETS[path]
    if path.startswith("fx."):
        return ("fx", None, None)
    return _GLOBEX                                    # 나머지 원자재 = 글로벡스 24시간(뉴욕 17~18시 휴식)


def _ny_trading(d):
    return nyse_calendar.is_trading_day(d) if nyse_calendar else d.weekday() < 5


def _asia_trading(kind, d):
    return market_dates.is_open_day(kind.upper(), d) if market_dates else d.weekday() < 5


def window_start(path, now, cal_kr=None):
    """장이 열려 있으면 지금 창이 시작된 시각(aware), 닫혀 있으면 None."""
    kind, tz, windows = _market_for(path)
    if kind == "fx":                                  # 뉴욕 금 17시 ~ 일 17시 닫힘, 매일 17~18시 호가 공백은 판정에서 뺀다
        ny = now.astimezone(NY)
        wd, h = ny.weekday(), ny.hour
        weekend = (wd == 4 and h >= 17) or wd == 5 or (wd == 6 and h < 17)
        if weekend or h == 17:
            return None
        return now.replace(minute=0, second=0, microsecond=0) - dt.timedelta(hours=1)
    if kind == "kr":
        t = (cal_kr or {}).get("today") or {}
        local = now.astimezone(KST)
        open_day = bool(t.get("open")) if t.get("date") == local.date().isoformat() else local.weekday() < 5
        if not open_day:
            return None
        s, e = windows[0]
        hm = local.hour * 60 + local.minute
        return local.replace(hour=s // 60, minute=s % 60, second=0, microsecond=0) if s <= hm < e else None
    local = now.astimezone(NY if kind == "ny" else tz)
    hm, d = local.hour * 60 + local.minute, local.date()
    for s, e in windows:
        if s < e:
            ok = s <= hm < e and (_ny_trading(d) if kind == "ny" else _asia_trading(kind, d))
            start = local.replace(hour=s // 60, minute=s % 60, second=0, microsecond=0)
        elif hm >= s:                                 # 자정 전 저녁 쪽 — 다음 날이 거래일이면 그 세션
            nxt = d + dt.timedelta(days=1)
            ok = _ny_trading(nxt) if kind == "ny" else _asia_trading(kind, nxt)
            start = local.replace(hour=s // 60, minute=s % 60, second=0, microsecond=0)
        elif hm < e:                                  # 자정 뒤 아침 쪽
            ok = _ny_trading(d) if kind == "ny" else _asia_trading(kind, d)
            start = (local - dt.timedelta(days=1)).replace(hour=s // 60, minute=s % 60, second=0, microsecond=0)
        else:
            continue
        if ok:
            return start
    return None


def judge_spot(path, leaf, now, cal_kr=None):
    """현재가 한 칸 → 판정표 항목. 보존(stale 표식)은 호출부가 먼저 처리한다."""
    item = {"path": path, "asOf": None, "ageDays": None, "sla": None, "tier": "important", "spot": True}
    src_at = None
    raw = leaf.get("srcAt")
    if isinstance(raw, str):
        try:
            src_at = dt.datetime.fromisoformat(raw)
            if src_at.tzinfo is None:
                src_at = src_at.replace(tzinfo=KST)
        except ValueError:
            src_at = None
    if src_at is None:
        item.update(state="unknown", reason="원천 시각 없음", asOf=leaf.get("as_of") or None)
        return item
    item["asOf"] = src_at.astimezone(KST).date().isoformat()
    if path == "commodities.GoldKRW":                 # 날짜로 판정(장이 열렸는지와 무관)
        due = _gold_due(now)
        item.update(judged=True)
        if src_at.astimezone(KST).date() >= due:
            item["state"] = "ok"
        else:
            item.update(state="stale", severity="warn", reason=f"{due.isoformat()} 종가가 아직 없음")
        return item
    start = window_start(path, now, cal_kr)
    if start is None:                                 # 닫힌 장 — 판정하지 않는다
        item.update(state="ok", judged=False)
        return item
    age = (now - src_at).total_seconds() / 60
    eff = max(0.0, min(age, (now - start).total_seconds() / 60))   # 연 뒤 지난 시간까지만 센다
    limit, error_at = DAILY_MIN.get(path), ERROR_MIN
    if limit:
        eff, error_at = age, 2 * limit                # 하루 값은 장이 연 뒤가 아니라 값의 나이로 센다
    else:
        limit = WARN_FAST_MIN if path in FAST else WARN_HOURLY_MIN
    item.update(judged=True, ageMin=round(age), slaMin=limit)
    if eff > error_at:
        item.update(state="stale", severity="error")
    elif eff > limit:
        item.update(state="stale", severity="warn")
    else:
        item["state"] = "ok"
    return item


def spot_items(data, now, cal_kr=None):
    out = []
    for top in ("indices", "commodities", "fx"):
        for name, leaf in (data.get(top) or {}).items():
            if isinstance(leaf, dict):
                out.append(judge_spot(f"{top}.{name}", leaf, now, cal_kr))
    return out


def within_share(items):
    """판정한 현재가 중 기준 안 비율 → {judged, within, pct}. 닫힌 장 · 시각 없는 칸은 뺀다."""
    j = [i for i in items if i.get("spot") and i.get("judged")]
    w = sum(1 for i in j if i["state"] == "ok")
    return {"judged": len(j), "within": w, "pct": round(100 * w / len(j), 1) if j else None}
