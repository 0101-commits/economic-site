"""CNBC 원자재 선물 시세 — Yahoo 가 비거나 월물이 어긋날 때 쓰는 둘째 원천(열쇠 없음, 한 번에 모두 묻는다).

Yahoo 연속 선물(NG=F 등)은 월물이 바뀌는 무렵 지금 값은 다음 월물, 전일 종가는 앞 월물이라 등락률이 크게 틀어진다
(2026-12-23 천연가스: Yahoo -11.4%, 같은 월물끼리 -0.7%). CNBC 는 한 월물의 값과 전일 종가를 함께 준다.
"""
import math
import re
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
URL = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
SOURCE = "CNBC"
SYMBOLS = {"Gold": "@GC.1", "Silver": "@SI.1", "Platinum": "@PL.1", "Palladium": "@PA.1", "Copper": "@HG.1",
           "WTI": "@CL.1", "Brent": "@LCO.1", "NatGas": "@NG.1", "Gasoline": "@RB.1", "HeatingOil": "@HO.1",
           "Wheat": "@W.1", "Corn": "@C.1", "Soybean": "@S.1", "Rice": "@RR.1",
           "Coffee": "@KC.1", "Sugar": "@SB.1", "Cocoa": "@CC.1"}      # 알루미늄은 CNBC 에 같은 상품이 없다
MAX_AGE_H = 30          # 이보다 묵은 값은 쓰지 않는다
# 아래 셋은 cloudflare-worker/live.js 의 CNBC_BASE · CNBC_PRICE · CNBC_GAP 과 같다(실시간 값도 같은 규칙으로 바로잡는다)
SAME_BASE = 0.003       # 같은 날 정산가끼리 이만큼(0.3%) 안이면 같은 월물이다
SAME_PRICE = 0.005      # 지금 값은 10분쯤 늦을 수 있어 0.5% 까지 같은 월물로 본다
ROLL_GAP = 1.0          # 정산가가 같은데 등락률이 이만큼(%p) 넘게 다르면 Yahoo 의 지금 값이 다른 월물이다


def _num(v):
    try:
        x = float(str(v).replace(",", "").replace("%", "").strip())
    except ValueError:
        return None
    return x if math.isfinite(x) else None      # 「NaN」「inf」 글자도 float 가 받는다 — 크기 비교를 모두 빠져나가므로 여기서 버린다


def parse(doc, now=None):
    """응답 → {이름: {price, change, base, srcAt, source}}. 시각이 없거나(날짜뿐) 묵었거나 값이 이상한 것은 뺀다."""
    now = now or datetime.now(KST)
    rows = ((doc or {}).get("FormattedQuoteResult") or {}).get("FormattedQuote") or []
    rows = rows if isinstance(rows, list) else [rows]
    names, out = {v: k for k, v in SYMBOLS.items()}, {}
    for q in rows:
        name = names.get(q.get("symbol")) if isinstance(q, dict) else None
        price, base = (_num(q.get("last")), _num(q.get("previous_day_closing"))) if name else (None, None)
        if not price or not base or price <= 0 or base <= 0:
            continue
        try:
            at = datetime.strptime(str(q.get("last_time")), "%Y-%m-%dT%H:%M:%S.%f%z")
        except ValueError:
            continue
        if not timedelta(minutes=-10) <= now - at <= timedelta(hours=MAX_AGE_H):
            continue
        change = round((price - base) / base * 100, 2)
        if abs(change) > 25:
            continue
        out[name] = {"price": round(price, 2), "change": change, "base": round(base, 4),
                     "srcAt": at.astimezone(KST).isoformat(timespec="seconds"), "source": SOURCE}
        settle, day = _num(q.get("settlePrice")), str(q.get("settleDate") or "")
        if settle and abs(settle - base) / base < 1e-4 and re.fullmatch(r"\d{4}-\d\d-\d\d", day):
            out[name]["baseDate"] = day              # 전일 종가가 어느 날 정산가인지 — 아는 때만 Yahoo 와 견준다
    return out


def fetch(get):
    """get = requests.get 모양 함수. 못 받으면 {} — 둘째 원천이라 실패가 수집을 막지 않는다."""
    r = get(URL, params={"symbols": "|".join(SYMBOLS.values()), "requestMethod": "itv", "noform": "1", "output": "json"},
            headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
    r.raise_for_status()
    return parse(r.json())


def pick(yahoo, cnbc):
    """한 종목에 쓸 값 → (값 또는 None, 까닭). Yahoo 가 먼저, 비었거나 월물이 어긋났을 때만 CNBC."""
    if not cnbc:
        return yahoo, ""
    if not yahoo or yahoo.get("change") is None:
        return cnbc, "Yahoo 빔"
    # 기준일이 다르면 견주지 않는다 — 정산 뒤 저녁에는 두 원천의 전일 종가가 바뀌는 때가 다를 수 있다
    if not yahoo.get("base") or not cnbc.get("baseDate") or yahoo.get("baseDate") != cnbc["baseDate"]:
        return yahoo, ""
    same_base = abs(yahoo["base"] - cnbc["base"]) / cnbc["base"] <= SAME_BASE
    same_price = abs(yahoo["price"] - cnbc["price"]) / cnbc["price"] <= SAME_PRICE
    if (abs(yahoo["change"] - cnbc["change"]) > ROLL_GAP) if same_base else same_price:
        return cnbc, "월물 어긋남"
    return yahoo, ""
