"""네이버 장중 값 — 국내 시가총액 · 거래량 순위와 국내 금(2026-12-28 갱신 속도 개편 2단계, 사용자 결정 1).

한국거래소 일별매매정보는 다음 거래일 아침에야 올라온다. 장중과 마감 뒤에는 네이버의 전 종목 목록으로 순위를 만들고, 다음 날
거래소 확정치가 오면 그것으로 바꾼다(newer). 업종 등락은 네이버와 거래소의 분류가 달라 여기서 만들지 않는다.
목록은 일부만 받으면 쓰지 않는다 — 빠진 쪽의 종목이 순위에서 조용히 사라진다.
"""
import datetime as dt

KST = dt.timezone(dt.timedelta(hours=9))
LIST = "https://m.stock.naver.com/api/stocks/marketValue/{market}?page={page}&pageSize=100"
GOLD = "https://api.stock.naver.com/marketindex/metals/M04020000"
UA = {"User-Agent": "Mozilla/5.0"}
MIN_STOCKS = {"KOSPI": 700, "KOSDAQ": 1300}     # 실측 2026-12-28: 코스피 936 — 크게 모자라면 응답이 바뀐 것
MAX_PAGES = 40
KEYS = ("marketCap", "volume")                  # 네이버로 만드는 순위
SRC = "naver"


def _num(s):
    try:
        return float(str(s).replace(",", "").replace("+", ""))
    except (TypeError, ValueError):
        return None


def parse_rows(stocks, market, day):
    """목록 행 → 거래소 순위 행과 같은 꼴(거래대금 · 시가총액은 원). ETF · ETN, 오늘 값이 아닌 행, 값이 빈 행은 버린다."""
    out = []
    for s in stocks:
        price, chg, cap = _num(s.get("closePrice")), _num(s.get("fluctuationsRatio")), _num(s.get("marketValue"))
        if (s.get("stockEndType") != "stock" or not price or price <= 0 or chg is None
                or str(s.get("localTradedAt") or "")[:10] != day):
            continue
        amount = _num(s.get("accumulatedTradingValue"))
        out.append({"name": str(s.get("stockName") or "").strip(), "code": str(s.get("itemCode") or ""), "price": price, "chg": chg,
                    "vol": _num(s.get("accumulatedTradingVolume")) or 0, "amount": None if amount is None else amount * 1e6,
                    "mktcap": None if cap is None else cap * 1e8, "market": market, "as_of": day, "type": "STOCK"})
    return out


def fetch_market(market, day, get, timeout=8):
    """한 시장 전 종목 행. 한 쪽이라도 못 받거나 종목 수가 모자라면 예외."""
    stocks, total = [], None
    for page in range(1, MAX_PAGES + 1):
        r = get(LIST.format(market=market, page=page), headers=UA, timeout=timeout)
        r.raise_for_status()
        j = r.json()
        part, total = j.get("stocks") or [], j.get("totalCount") or total
        stocks += part
        if not part or (total and len(stocks) >= total):
            break
    codes = {s.get("itemCode") for s in stocks}
    if not total or len(codes) < total * 0.98:             # 받는 사이 순위가 바뀌어 한두 종목이 겹치는 것은 넘긴다
        raise ValueError(f"{market} {len(codes)}/{total}건만 받음")
    rows = list({r["code"]: r for r in parse_rows(stocks, market, day)}.values())
    if len(rows) < MIN_STOCKS[market]:
        raise ValueError(f"{market} 오늘 값 {len(rows)}종목뿐")
    return rows


def rankings(now, get, n=20):
    """{"marketCap": 칸, "volume": 칸}. 두 시장을 다 받아야 만든다(한 표에 다른 날짜가 섞이지 않게)."""
    now = now.astimezone(KST)
    day, at = now.date().isoformat(), now.isoformat(timespec="seconds")
    out = {k: {"as_of": day, "at": at, "src": SRC} for k in KEYS}
    for market in ("KOSPI", "KOSDAQ"):
        rows = fetch_market(market, day, get)
        out["marketCap"][market.lower()] = sorted((r for r in rows if r["mktcap"]), key=lambda r: -r["mktcap"])[:n]
        out["volume"][market.lower()] = sorted((r for r in rows if r["vol"] > 0), key=lambda r: -r["vol"])[:n]
    return out


def gold(now, get, timeout=8):
    """국내 금(원/g) 잎. 오늘 체결이 아니면 None."""
    r = get(GOLD, headers=UA, timeout=timeout)
    r.raise_for_status()
    j = r.json()
    price, chg, at = _num(j.get("closePrice")), _num(j.get("fluctuationsRatio")), str(j.get("localTradedAt") or "")
    if j.get("unit") != "원/g" or not price or price <= 0 or chg is None or at[:10] != now.astimezone(KST).date().isoformat():
        return None
    return {"price": price, "change": chg, "as_of": at[:10], "srcAt": at, "src": SRC}


def newer(a, b):
    """두 칸(순위 또는 금) 가운데 쓸 것. 기준일이 늦은 쪽, 같은 날이면 거래소 확정치, 둘 다 네이버면 늦게 받은 쪽."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return a if isinstance(a, dict) else b
    key = lambda x: (str(x.get("as_of") or "")[:10], x.get("src") != SRC, str(x.get("at") or x.get("srcAt") or ""))
    return b if key(b) > key(a) else a
