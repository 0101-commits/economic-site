"""시세 등락률의 기준가(전일 종가) 규칙 — 단일 원천.

등락률 = 값 ÷ 「마지막으로 끝난 거래일의 종가」 − 1. 기준을 확인하지 못하면 등락은 None(0.0 을 지어내지 않는다).
같은 규칙의 사본: cloudflare-worker/quotebase.js(허브 · 시세 중계), app/src/lib/personal/quotes.ts(종목),
js/app1.js · js/app2.js(옛 화면). 사본은 scripts/tests/fixtures/quote_base_cases.json 의 사례로 맞춘다.

원천은 Yahoo 일봉이고, 자산마다 거래일이 다르다(2026-12-23 08:30 KST 실측):
  session  지수 · 종목 · 금리. 거래일 = 체결 시각의 거래소 날짜. 기준 = 그보다 앞선 마지막 일봉.
           조회 범위 1일의 chartPreviousClose 는 쓰지 않는다 — 장 시작 전 ^KQ11 · ^HSI · ^VIX 가 이틀 앞 종가를 줬다.
  futures  선물(=F). 미 동부 18시에 다음 거래일이 시작되는데, 18~24시에는 Yahoo 가 그날 일봉을 새 거래일 값으로 덮는다
           (CL=F 12-22 봉 84.24 = 지금 값, 정산가 84.34 는 일봉에 없다). 이때만 1일 조회의 chartPreviousClose 가 정산가다.
           18시 전에는 앞 일봉이 기준이다(장이 끝난 곡물은 chartPreviousClose 가 그날 정산가로 바뀌어 있다).
  fx       환율(=X). 거래일 = 런던 날짜(일봉 경계).
  krw      원화 환율. 기준 = 앞 평일 15:30(KST) 값 — 30분봉으로 찾는다.
  crypto   24시간 자산. 기준 = 바로 전날(UTC) 끝 값 — 30분봉의 마지막 봉으로 찾는다. 일봉은 자정 직후 전날 칸이 빈칸으로 오고
           (2026-12-23 00:05Z), 그때 chartPreviousClose 는 이틀 앞 값이다.
"""
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
FUT_ROLL_HOUR = 18            # 미 동부 — CME · ICE 선물의 새 거래일 시작
_GRAINS = ("ZW", "ZC", "ZS", "ZL", "ZM", "KE")      # 시카고 곡물 — 저녁 거래는 20시부터
_SOFTS = ("KC", "SB", "CC", "CT", "OJ")             # 뉴욕 커피 · 설탕 · 코코아 · 면화 — 저녁 거래가 없다
KRW_CLOSE_MIN = 15 * 60 + 30  # 원화 기준 시각(KST)
KRW_BAR_MIN = 30


def kind_of(symbol):
    s = str(symbol or "").upper()
    if s.endswith("=F"):
        return "futures"
    if s.endswith("KRW=X") or s == "KRW=X":
        return "krw"
    if s.endswith("=X"):
        return "fx"
    if s.endswith("-USD"):
        return "crypto"
    return "session"


def _pos(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v == v and 0 < v < float("inf") else None


def _prev_weekday(d):
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def needs_day_range(symbol, now_local):
    """그 선물의 새 거래일 저녁인가 — 참이면 1일 조회(chartPreviousClose = 직전 정산가)가 필요하다."""
    root = str(symbol or "").upper()[:-2]
    if kind_of(symbol) != "futures" or root in _SOFTS:
        return False
    return now_local.hour >= (20 if root in _GRAINS else FUT_ROLL_HOUR)


def chart_query(symbol, now=None):
    """기호 → (range, interval). 요청은 늘 하나다. quotebase.js chartQuery 와 같다."""
    from zoneinfo import ZoneInfo
    kind = kind_of(symbol)
    if kind in ("krw", "crypto"):
        return "5d", "30m"
    ny = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    return ("1d" if needs_day_range(symbol, ny) else "5d"), "1d"


def day_bars(stamps, closes, offset):
    """[(거래소 날짜, 종가 또는 None)] 오래된 순. 같은 날짜가 둘이면 뒤의 값을 쓰되 빈칸이 값을 지우지 않는다."""
    tz, out = timezone(timedelta(seconds=offset or 0)), []
    for t, c in zip(stamps or [], closes or []):
        d, c = datetime.fromtimestamp(t, tz).date(), _pos(c)
        if out and out[-1][0] == d:
            out[-1] = (d, c if c is not None else out[-1][1])
        else:
            out.append((d, c))
    return out


def pick(kind, traded, bars, day_prev=None):
    """(기준가, 기준일) 또는 (None, None). traded = 체결 시각(거래소 시간대가 붙은 datetime), bars = day_bars 꼴,
    day_prev = 범위 1일로 물었을 때의 chartPreviousClose(다른 범위의 값은 넣지 않는다)."""
    if traded is None:
        return None, None
    day = traded.date()
    if kind == "futures" and traded.hour >= FUT_ROLL_HOUR:
        base = _pos(day_prev)
        settled = day if day.weekday() < 5 else _prev_weekday(day)      # 일요일 저녁 = 금요일 정산가
        return (base, settled) if base else (None, None)
    before = [(d, c) for d, c in bars if d < day and d.weekday() < 5]
    if not before:
        return None, None
    d, c = before[-1]
    if c is None:                                    # 직전 거래일 봉이 비었다 — 더 앞 봉을 쓰면 이틀치 등락이 된다
        return None, None
    return c, d


def pick_krw(traded, stamps, closes):
    """원화 환율의 (기준가, 기준일). stamps · closes = 30분봉(시작 시각, UTC 초)."""
    if traded is None:
        return None, None
    day = traded.astimezone(KST).date()
    while day.weekday() >= 5:                        # 토요일 새벽 거래는 금요일 거래일
        day -= timedelta(days=1)
    want = _prev_weekday(day)
    bars = [(datetime.fromtimestamp(t, KST), _pos(c)) for t, c in zip(stamps or [], closes or [])]
    traded_days = [at.date() for at, _ in bars if at.date() < day and at.weekday() < 5]
    if traded_days and max(traded_days) < want:      # 봉이 하나도 없는 평일 = 외환 휴장(성탄절 · 새해) — 그 앞 거래일로
        want = max(traded_days)
    base = None
    for at, c in bars:
        m = at.hour * 60 + at.minute
        if c is not None and at.date() == want and KRW_CLOSE_MIN - 90 <= m <= KRW_CLOSE_MIN - KRW_BAR_MIN:
            base = c                                 # 15:30 에 끝나는 봉까지, 비면 그 앞 한 시간 안의 봉
    return (base, want) if base else (None, None)


def pick_crypto(traded, stamps, closes):
    """24시간 자산의 (기준가, 기준일) — 전날(UTC)의 마지막 봉. 30분봉이면 23시 뒤에 시작한 봉이라야 한다."""
    if traded is None:
        return None, None
    want = traded.astimezone(timezone.utc).date() - timedelta(days=1)
    bars = [(datetime.fromtimestamp(t, timezone.utc), _pos(c)) for t, c in zip(stamps or [], closes or [])]
    day = [(at, c) for at, c in bars if at.date() == want]
    good = [(at, c) for at, c in day if c is not None and (len(day) == 1 or at.hour >= 23)]
    return (good[-1][1], want) if good else (None, None)


def change_pct(price, base):
    price, base = _pos(price), _pos(base)
    return (price / base - 1) * 100 if price and base else None


def from_chart(symbol, chart, day_range=False):
    """Yahoo v8 chart 응답 → {price, change, base, baseDate, at} 또는 None(값 없음)."""
    res = (((chart or {}).get("chart") or {}).get("result") or [None])[0] or {}
    meta = res.get("meta") or {}
    price, rt, off = _pos(meta.get("regularMarketPrice")), meta.get("regularMarketTime"), meta.get("gmtoffset") or 0
    if not price or not isinstance(rt, (int, float)):
        return None
    kind = kind_of(symbol)
    traded = datetime.fromtimestamp(rt, timezone(timedelta(seconds=off)))
    stamps = res.get("timestamp") or []
    closes = (((res.get("indicators") or {}).get("quote") or [{}])[0] or {}).get("close") or []
    if kind == "krw":
        base, day = pick_krw(traded, stamps, closes)
    elif kind == "crypto":
        base, day = pick_crypto(traded, stamps, closes)
    else:
        base, day = pick(kind, traded, day_bars(stamps, closes, off), meta.get("chartPreviousClose") if day_range else None)
    return {"price": price, "change": change_pct(price, base), "base": base,
            "baseDate": day.isoformat() if isinstance(day, date) else None,
            "at": datetime.fromtimestamp(rt, timezone.utc).isoformat()}
