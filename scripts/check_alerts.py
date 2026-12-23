#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""주식/ETF 카카오톡 알림 — alerts_config.json 의 조건을 평가해 충족 시 카카오톡으로 발송한다.

흐름:
  '투자 현황' 페이지에서 설정한 알림 조건을 Cloudflare Worker(POST /portfolio)가
  저장소 alerts_config.json 에 커밋 → 본 스크립트가 GitHub Actions(stock-alerts.yml,
  장중 매분 — Worker cron dispatch, GHA schedule 5분은 폴백)에서 실행되어
  조건 충족 알림을 카카오톡으로 발송한다. (조건 충족→도착 최악 ~2분)

지원 조건(type):
  price_above / price_below — 목표 가격 도달(이상/이하)
  pct_change               — 전일 종가 대비 등락률 도달(양수=상승, 음수=하락)
  z_move                   — 그 종목의 평소 하루 움직임(최근 250거래일 σ) 대비 value 배
                             (고정 %는 종목마다 드물기가 천차만별 — 보유 ETF 10종의 σ가
                              0.83%~5.07%로 6배 차이다. 상장 초기라 σ를 못 내면 ±5% 폴백)
  high52 / low52           — 52주 신고가/신저가 도달
  vol_surge                — 당일 거래량이 전일 거래량의 value%(기본 300) 이상
  golden_cross/dead_cross  — 이동평균선(maShort/maLong) 골든/데드크로스 발생일

도배 방지(필수 예외 처리 — PRD):
  가격 기준선(price_below/price_above) — '교차 시 1회 + 재무장':
    미충족→충족으로 전환되는 순간(기준선 돌파)에만 1회 발송하고, 가격이 기준선
    아래(이하 알림)/위(이상 알림)에 머무는 동안은 침묵한다. 가격이 기준선 반대편으로
    회복하면 재무장되어 다음 돌파에서 다시 발송한다. 각 알림의 직전 충족 여부는
    alerts_state.json 의 met 필드에 매 런 기록된다(발송 여부와 무관).
  이벤트형(pct_change/high52/low52/vol_surge/golden_cross/dead_cross):
    limit="daily"  → 같은 알림은 하루(KST) 1회만 발송
    limit="cool60" → 발송 후 1시간 동안 같은 알림 재발송 금지(z_move 는 예외 — 늘 하루 1회)
  종목당 1줄 — 한 종목에서 여러 조건이 동시 충족되면 현재가에 '가장 근접한' 1건만
    발송한다(가격 사다리 동시 충족 시 폭주 방지). 미발송 건도 이력(met/date/ts)은 갱신.
  발송 이력은 alerts_state.json 에 기록되고 워크플로가 커밋해 런 간 보존된다.

데이터 소스(무료·수분 지연 가능):
  한국: 네이버 모바일 API(현재가/등락률) + 네이버 일봉 차트(MA/52주/거래량) — 신규 상장 ETF 포함
  미국: Yahoo Finance 차트 API (러너 IP 차단 대비 전용 Worker/공개 프록시 폴백)
  → 모든 알림 메시지에 시세 지연 고지 문구를 포함한다(PRD 필수). 소스 자체는 실시간급이지만
    무료 API 라 보장이 없어 보수적으로 고지한다. (구 문구 "15분 지연"은 실측과 달라 완화 —
    실제 병목은 평가 주기였고 2026-07-03 매분 평가로 단축됨.)

새 화면(app/) 조건(2026-10-02):
  Worker KV /prefs 의 alerts 를 매 런 받아(scripts/prefs_client.py, 시크릿 PUSH_READ_KEY — 읽기 전용) 현행 조건과 같은
  런에서 따로 판정한다. 발송은 디스코드 #종목-알림 + 푸시 큐(scripts/push_queue.json → send_push.py).
  반복은 조건의 repeat(once/daily), 이력은 alerts_state.json "_prefs". 자세한 규칙은 _check_prefs 위 주석.

필요한 GitHub Secrets: KAKAO_REST_API_KEY, KAKAO_REFRESH_TOKEN (시황 다이제스트와 공용), PUSH_READ_KEY · ALERTS_STATE_SALT(새 화면 조건)
"""
import os
import re
import json
import datetime

# 카카오 발송/토큰 유틸은 시황 다이제스트와 공용 (scripts/ 가 sys.path[0])
import send_kakao_digest as kakao
import app_url as _au
import quote_base
import toss_api

KST = datetime.timezone(datetime.timedelta(hours=9))
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
CONFIG_PATH = os.path.join(ROOT, "alerts_config.json")
STATE_PATH = os.path.join(ROOT, "alerts_state.json")
TEXT_LIMIT = 200          # 카카오 텍스트 템플릿 길이 제한
MAX_MSGS = 3              # 1회 실행당 최대 발송 통수(폭주 방지)
GIVE_UP_TRIES = 3         # 발송 실패 재시도 상한 — 이 횟수 넘게 실패하면 이력 확정(무한 재시도·크래시 스팸 방지)
DELAY_NOTICE = "※ 무료 시세 기준(지연 가능)"
# z_move 알림이 σ 를 못 구할 때(상장 60거래일 미만) 쓰는 고정 임계. 폴백이 없으면
# 그 종목 알림이 조용히 영영 안 울린다 — 토스증권의 가격 변동 알림 기준과 같은 5%.
Z_FALLBACK_PCT = 5.0
# 시세 오염 방어 — 무료 프록시가 0/오종목/캐시된 이상치를 돌려줄 수 있다.
# 전일 종가 대비 이 %를 넘게 벌어진 스냅샷은 오염 의심으로 폐기한다. 단 '상·하한폭'이 시장마다
# 다르다: 국내(KR)는 ±30% 제한이 있어 50%면 충분하지만, 미국(US)은 상·하한이 없어 바이오·소형주가
# FDA/M&A 로 하루 +60~150% 급등하는 게 정상이다. 이걸 오염으로 폐기하면 '가장 받고 싶은 큰 알림'을
# 오히려 놓친다(2026-07 감사). → 시장별로 임계값을 분리한다.
SANE_MOVE_PCT_KR = 50.0
SANE_MOVE_PCT_US = 400.0  # 미국 무제한 — 명백한 프록시 글리치(수백 % 초과)만 폐기

# 🔔 테스트 발송 모드 — 프런트 '테스트 발송' 버튼 → Worker /portfolio/test →
# repository_dispatch(alerts-test) 로 실행된 런. 설정 검증이 목적이므로
# 장중/쿨다운 가드를 무시하고 평가하며, 발송 이력(state)은 갱신하지 않아
# 이후 정규 cron 의 실제 알림 1일 1회 한도를 소모하지 않는다.
# ⚠️ repository_dispatch 전체가 아니라 'alerts-test' 액션만 테스트로 본다 — Worker cron 의
#    정시성 보강용 'alerts-cron' dispatch 는 정규 런(가드·이력 갱신 적용)이어야 하기 때문.
#    워크플로가 ALERTS_TEST=true/false 를 명시 전달한다(stock-alerts.yml).
IS_TEST = os.environ.get("ALERTS_TEST") == "true"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36")
WORKER = "https://ecom-dashboard-proxy.e-hcg.workers.dev"


def _now():
    return datetime.datetime.now(KST)


def _http_get_json(url, mobile=False):
    """GET JSON — 직접 호출 실패 시 전용 Worker → 공개 프록시 순 폴백(러너 IP 차단 대비)."""
    try:
        import requests
        from urllib.parse import quote_plus
    except Exception:
        return None
    headers = {"User-Agent": UA, "Accept": "application/json,text/plain,*/*"}
    if mobile:
        headers["Referer"] = "https://m.stock.naver.com/"
    candidates = [
        url,
        f"{WORKER}/?url={quote_plus(url)}",
        f"https://api.allorigins.win/raw?url={quote_plus(url)}",
        f"https://api.codetabs.com/v1/proxy/?quest={quote_plus(url)}",
    ]
    for u in candidates:
        try:
            r = requests.get(u, headers=headers, timeout=15)
            if r.status_code != 200:
                continue
            j = r.json()
            if j:
                return j
        except Exception:
            continue
    return None


def _http_get_text(url):
    try:
        import requests
        from urllib.parse import quote_plus
    except Exception:
        return None
    headers = {"User-Agent": UA, "Referer": "https://m.stock.naver.com/"}
    candidates = [
        url,
        f"{WORKER}/?url={quote_plus(url)}",
        f"https://api.allorigins.win/raw?url={quote_plus(url)}",
        f"https://api.codetabs.com/v1/proxy/?quest={quote_plus(url)}",
    ]
    for u in candidates:
        try:
            r = requests.get(u, headers=headers, timeout=15)
            if r.status_code == 200 and r.text and len(r.text) > 50:
                return r.text
        except Exception:
            continue
    return None


# ── 시세 스냅샷 ──────────────────────────────────────────────────────────────
def yahoo_snapshot(symbol):
    """Yahoo 1y 일봉 → {price, pct, closes, highs, lows, vol_today, vol_prev, fresh}.

    ⚠ pct(전일比)는 '일봉 배열의 직전 확정 종가' 대비로 계산한다 — 종전의 meta.chartPreviousClose 는
    '요청 구간(range=1y) 첫 봉 직전 종가'(≈1년 전)라 pct 가 사실상 연 수익률이 되어, pct_change
    알림 오발송·메시지 등락률 오표기·오염 가드(50%)의 정상 스냅샷 오폐기를 낳았다(2026-07 감사).
    fresh 는 '마지막 봉이 거래소 현지 기준 오늘인가' — 호출측이 휴장(공휴일)/스테일 판정에 쓴다.

    ⚠ 국내 지수(^KS11/^KQ11)는 토스증권 공식 시세를 먼저 쓴다 — Yahoo 국내 지수는 지연·결측이
    잦아 알림 숫자가 사이트 값과 어긋났다. 토스 실패 시 아래 Yahoo 경로로 그대로 흐른다."""
    if symbol in toss_api.YAHOO_INDEX_MAP:
        snap = toss_api.snapshot(symbol)
        if snap:
            return snap
    j = _http_get_json("https://query1.finance.yahoo.com/v8/finance/chart/"
                       f"{symbol}?range=1y&interval=1d")
    res = (((j or {}).get("chart") or {}).get("result") or [None])[0]
    if not res:
        return None
    meta = res.get("meta") or {}
    quote = (((res.get("indicators") or {}).get("quote") or [{}])[0]) or {}
    ts = res.get("timestamp") or []
    rows = [(t, o, h, l, c, v) for t, o, h, l, c, v in zip(
        ts, quote.get("open") or [], quote.get("high") or [], quote.get("low") or [],
        quote.get("close") or [], quote.get("volume") or []) if c is not None]
    if len(rows) < 2:
        return None
    price = meta.get("regularMarketPrice")
    if price is None:
        price = rows[-1][4]
    # 거래소 현지 날짜로 '마지막 봉 = 오늘' 여부 판정 — gmtoffset 은 야후 meta 가 준다.
    gmtoff = int(meta.get("gmtoffset") or 0)
    _day = lambda epoch: datetime.datetime.fromtimestamp(
        int(epoch) + gmtoff, datetime.timezone.utc).date()
    today = _day(datetime.datetime.now(datetime.timezone.utc).timestamp())
    fresh = _day(rows[-1][0]) == today
    # 전일 종가: 마지막 봉이 오늘 라이브 봉이면 그 직전 봉, 아니면(장전·휴장) 마지막 확정 봉
    # (이때 price 도 그 종가라 pct=0 — 장전 스테일 데이터로 등락률 알림이 서지 않게).
    # 직전 봉이 직전 영업일이 아니면(개장 무렵 전일 봉 누락) 스냅샷 없음 — 가짜 급변보다 누락.
    if fresh and not kakao.yahoo_prev_bar_ok(symbol, [_day(r[0]) for r in rows[-2:]], today):
        return None
    prev = rows[-2][4] if fresh else rows[-1][4]
    # 선물은 미 동부 18시부터 당일 봉이 새 거래일 값으로 덮인다 — 앞 봉 대비는 이틀치 등락이다(quote_base).
    rng, step = quote_base.chart_query(symbol)
    if fresh and quote_base.kind_of(symbol) == "futures" and rng == "1d":
        q = quote_base.from_chart(symbol, {"chart": {"result": [kakao._yahoo_chart_result(symbol, rng, step)]}}, True)
        if not q or not q["base"]:
            return None
        price, prev = q["price"], q["base"]
    closes = [r[4] for r in rows]
    closes[-1] = float(price)  # 마지막 봉은 '현재가' 기준 (장중 라이브 반영)
    return {
        "price": float(price),
        "pct": (float(price) / float(prev) - 1) * 100 if prev else 0.0,
        "closes": closes,
        "highs": [r[2] for r in rows if r[2] is not None],
        "lows": [r[3] for r in rows if r[3] is not None],
        "vol_today": float(rows[-1][5] or 0) or None,
        "vol_prev": float(rows[-2][5] or 0) or None,
        "fresh": fresh,
        "dates": [_day(r[0]).isoformat() for r in rows],   # closes 와 같은 길이(거래소 현지 날짜) — 알림 v2 의 52주 판정용
    }


def naver_snapshot(code):
    """네이버(국내) — basic API 현재가 + 일봉 차트 1년. 신규 상장 ETF(Yahoo 미등록)도 동작."""
    basic = _http_get_json(f"https://m.stock.naver.com/api/stock/{code}/basic", mobile=True)
    price = pct = None
    if basic:
        try:
            price = float(str(basic.get("closePrice", "")).replace(",", ""))
            pct = float(str(basic.get("fluctuationsRatio", "")).replace(",", ""))
        except (TypeError, ValueError):
            price = pct = None

    fmt = lambda d: d.strftime("%Y%m%d")
    end = _now()
    start = end - datetime.timedelta(days=400)
    txt = _http_get_text(
        "https://m.stock.naver.com/front-api/external/chart/domestic/info"
        f"?symbol={code}&requestType=1&startTime={fmt(start)}&endTime={fmt(end)}&timeframe=day")
    rows = []
    if txt:
        for m in re.finditer(
                r'\[\s*"?(\d{8})"?\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)', txt):
            rows.append((m.group(1), float(m.group(2)), float(m.group(3)),
                         float(m.group(4)), float(m.group(5)), float(m.group(6))))
    if not rows and price is None:
        return None
    closes = [r[4] for r in rows]
    highs = [r[2] for r in rows]
    lows = [r[3] for r in rows]
    vol_today = vol_prev = None
    today = fmt(end)
    if rows:
        if rows[-1][0] == today:                       # 마지막 행이 '당일' → 라이브 봉
            vol_today = rows[-1][5] or None
            vol_prev = rows[-2][5] if len(rows) >= 2 else None
            if price is not None:
                closes[-1] = price
        elif price is not None:                        # 당일 행 없음 → 현재가를 덧붙임
            closes.append(price)
            highs.append(price)
            lows.append(price)
            vol_prev = rows[-1][5] or None
    if price is None and closes:
        price = closes[-1]
        if len(closes) >= 2 and pct is None:
            pct = (closes[-1] / closes[-2] - 1) * 100
    if price is None:
        return None
    return {
        "price": float(price), "pct": float(pct or 0.0),
        "closes": closes, "highs": highs, "lows": lows,
        "vol_today": vol_today, "vol_prev": vol_prev,
        # 마지막 일봉이 오늘이 아니면 휴장(공휴일)/스테일 — 호출측이 평가를 건너뛴다.
        # (차트가 아예 없고 basic 현재가만 있으면 판정 불가 → fresh 로 간주해 과차단을 피한다.)
        "fresh": (not rows) or rows[-1][0] == today,
        # closes 와 같은 길이 — 현재가를 덧붙였으면 끝이 오늘(알림 v2 의 52주 판정용)
        "dates": ([f"{r[0][:4]}-{r[0][4:6]}-{r[0][6:]}" for r in rows] + [end.date().isoformat()])[:len(closes)],
    }


def get_snapshot(market, symbol, yahoo_sym):
    # ⚠ 개별 종목은 토스를 쓰지 않는다 — 토스 일봉은 장전·정규장·시간외를 합친
    #   '통합 세션'이라 종가가 정규장 종가와 다르다(2026-08-14 실측: 삼성전자 08-13
    #   토스 일봉 263,000 vs 정규장 268,000). 등락률의 분모인 '기준가'는 정규장 종가라,
    #   토스 일봉으로 pct 를 내면 앱·네이버 표시(+2.23%)와 어긋난다(+4.2%로 부풀음).
    #   지수(^KS11/^KQ11)는 시간외 산출이 없어 이 문제가 없다 → yahoo_snapshot 안에서만 대체.
    if market == "KR":
        snap = naver_snapshot(symbol)
        if snap:
            return snap
        for suf in (".KS", ".KQ"):
            snap = yahoo_snapshot(yahoo_sym or (symbol + suf))
            if snap:
                return snap
        return None
    return yahoo_snapshot(yahoo_sym or symbol)


# ── 조건 평가 ────────────────────────────────────────────────────────────────
def _sma(arr, n, end=None):
    """arr[:end] 의 마지막 n 개 단순평균 (데이터 부족 시 None)."""
    a = arr if end is None else arr[:end]
    if n <= 0 or len(a) < n:
        return None
    return sum(a[-n:]) / n


def _fmt_price(v, market):
    if market == "KR":
        return f"{v:,.0f}원"
    return f"${v:,.2f}"


def evaluate(alert, snap):
    """충족 시 메시지 한 줄 반환, 아니면 None."""
    t = alert.get("type")
    v = alert.get("value")
    market = alert.get("market", "KR")
    price, pct = snap["price"], snap["pct"]
    head = f"{alert.get('name') or alert.get('symbol')} {_fmt_price(price, market)}({pct:+.1f}%)"

    if t == "price_above" and v is not None and price >= v:
        return f"{head} 목표가 {_fmt_price(v, market)} 이상 도달"
    if t == "price_below" and v is not None and price <= v:
        return f"{head} 지정가 {_fmt_price(v, market)} 이하 하락"
    if t == "pct_change" and v:
        if (v > 0 and pct >= v) or (v < 0 and pct <= v):
            return f"{head} 등락률 {v:+g}% 도달"
        return None
    if t == "z_move":
        # 그 종목의 평소 하루 움직임(σ) 대비 몇 배인가(기획안 P6). 고정 %를 쓰면
        # 종목마다 드물기가 천차만별이라, 변동성 큰 ETF 는 매주 울리고 잔잔한 ETF 는
        # 영영 안 울렸다. 보유 ETF 10종에 걸려 있던 pct_change −10% 는 2개월간
        # 한 번도 발동하지 않은 사실상 죽은 규칙이었다.
        import volatility as vol
        thr = abs(v) if v else 2.0
        z = vol.zscore(pct, snap.get("closes"))
        if z is None:
            # 표본 부족(상장 60거래일 미만)이면 σ 를 못 낸다. 여기서 그냥 None 을
            # 돌려주면 그 종목의 알림이 '조용히 영영 안 울리는' 상태가 된다 —
            # pct_change −10% 가 죽어 있던 것과 같은 실패다. 고정 %로 폴백한다.
            # 5% 는 토스증권의 가격 변동 알림 기준과 같다.
            return (f"{head} {Z_FALLBACK_PCT:g}% 이상 움직임(상장 초기 — 변동성 표본 부족)"
                    if abs(pct) >= Z_FALLBACK_PCT else None)
        if abs(z) < thr:
            return None
        ph = vol.rank_phrase(pct, snap.get("closes"))
        return f"{head} 평소의 {abs(z):.1f}배 움직임" + (f" · {ph}" if ph else "")
    if t == "high52":
        highs = snap["highs"]
        if len(highs) >= 60 and price >= max(highs[:-1]):
            return f"{head} 52주 신고가"
        return None
    if t == "low52":
        lows = snap["lows"]
        if len(lows) >= 60 and price <= min(lows[:-1]):
            return f"{head} 52주 신저가"
        return None
    if t == "vol_surge":
        ratio_req = (v or 300) / 100.0
        vt, vp = snap.get("vol_today"), snap.get("vol_prev")
        if vt and vp and vt >= vp * ratio_req:
            return f"{head} 거래량 전일比 {vt / vp * 100:,.0f}% 폭증"
        return None
    if t in ("golden_cross", "dead_cross"):
        s, l = int(alert.get("maShort") or 20), int(alert.get("maLong") or 60)
        closes = snap["closes"]
        ms_now, ml_now = _sma(closes, s), _sma(closes, l)
        ms_prev, ml_prev = _sma(closes, s, -1), _sma(closes, l, -1)
        if None in (ms_now, ml_now, ms_prev, ml_prev):
            return None
        if t == "golden_cross" and ms_prev <= ml_prev and ms_now > ml_now:
            return f"{head} 골든크로스(MA{s}/{l}) 발생"
        if t == "dead_cross" and ms_prev >= ml_prev and ms_now < ml_now:
            return f"{head} 데드크로스(MA{s}/{l}) 발생"
        return None
    return None


# ── 도배 방지(발송 제한) ────────────────────────────────────────────────────
def _daily_key(market, now):
    """'하루 1회' 도배방지의 날짜 키 — KR 은 KST 달력일, US 는 세션 기준일(KST-9h).

    미국 세션(KST 22:30~익일 06:10)은 KST 자정을 걸치므로 KST 달력일을 그대로 쓰면
    같은 세션 안에서 날짜가 바뀌어 daily 가드가 풀려 동일 알림이 세션당 2번 발송됐다(2026-07 감사)."""
    base = now if market == "KR" else now - datetime.timedelta(hours=9)
    return base.strftime("%Y%m%d")


def should_send(alert, state, now):
    """이벤트형(52주/크로스/등락률/거래량) 쿨다운 가드. 가격 기준선은 교차감지로 별도 처리."""
    rec = state.get(alert["id"]) or {}
    # z_move 는 '오늘 등락률'이라 한번 넘으면 그날 내내 참이다 — cool60 이면 같은 종목·같은
    # 문구가 매시간 반복됐다(2026-09-22 RISE 버크셔 10:40~14:43 5통, 실측). 하루 1회로 고정.
    if alert.get("limit") == "cool60" and alert.get("type") != "z_move":
        return (now.timestamp() - float(rec.get("ts") or 0)) >= 3600
    return rec.get("date") != _daily_key(alert.get("market", "KR"), now)   # 기본: 하루 1회


PRICE_TYPES = ("price_below", "price_above")


def _price_met(t, price, v, snap=None):
    """가격 기준선 충족 여부 — 이하/이상.

    cron 이 한두 분 드롭돼 교차 순간을 지나쳐도 놓치지 않도록, 순간 현재가가 아니라
    '당일 장중 고가/저가'(마지막 일봉의 high/low)를 기준으로 판정한다. 하루 안에서 한 번이라도
    기준선을 넘었으면 충족으로 본다(met 는 회복 시 재무장 — 일봉이 갱신되는 다음 날 자연 리셋)."""
    if v is None:
        return False
    if t == "price_below":
        low = price
        if snap and snap.get("lows"):
            low = min(low, snap["lows"][-1])
        return low <= v
    high = price
    if snap and snap.get("highs"):
        high = max(high, snap["highs"][-1])
    return high >= v


def _price_line(alert, snap):
    """가격 기준선 발송 문구 — 판정(_price_met: 당일 저가/고가 포함)과 '같은 근거'로 만든다.

    종전엔 fire=True 뒤 evaluate(현재가만 검사)를 재호출해 문구를 만들었는데, 장중에 기준선을
    찍고 반등(터치-회복)한 경우 evaluate 가 None → 발송 후보에서 빠진 채 met=True 만 기록되어
    '메시지 0통 + 그날 재발송 영구 차단'이 됐다(2026-07 감사). 판정 근거(당일 저가/고가)로
    문구까지 만들어 fire=True 면 반드시 발송 라인이 나오게 한다."""
    t, v, market = alert.get("type"), alert.get("value"), alert.get("market", "KR")
    price, pct = snap["price"], snap["pct"]
    head = f"{alert.get('name') or alert.get('symbol')} {_fmt_price(price, market)}({pct:+.1f}%)"
    if t == "price_below":
        if price <= v:
            return f"{head} 지정가 {_fmt_price(v, market)} 이하 하락"
        low = min(x for x in (price, (snap.get("lows") or [None])[-1]) if x is not None)
        return f"{head} 장중 {_fmt_price(low, market)} — 지정가 {_fmt_price(v, market)} 이하 터치"
    if price >= v:
        return f"{head} 목표가 {_fmt_price(v, market)} 이상 도달"
    high = max(x for x in (price, (snap.get("highs") or [None])[-1]) if x is not None)
    return f"{head} 장중 {_fmt_price(high, market)} — 목표가 {_fmt_price(v, market)} 이상 터치"


# 종목당 1줄 — 한 종목에서 여러 조건이 동시 충족되면 가장 의미 있는 1건만 남긴다.
# 가격 사다리(이하/이상)는 현재가에 '가장 근접한' 기준선을 채택하고, 그 외 이벤트는
# 가격 기준선이 없을 때만 고정 우선순위로 채택한다.
_EVENT_RANK = {"low52": 0, "high52": 0, "dead_cross": 1, "golden_cross": 1,
               "pct_change": 2, "vol_surge": 3}


def _dedup_per_symbol(triggered, snaps):
    """[(alert, line)] → 종목당 현재가 최근접 1건만. 입력 순서 보존."""
    by_sym, order = {}, []
    for a, line in triggered:
        key = (a.get("market", "KR"), a.get("symbol"))
        if key not in by_sym:
            by_sym[key] = []
            order.append(key)
        by_sym[key].append((a, line))

    def score(item):
        a = item[0]
        v = a.get("value")
        snap = snaps.get((a.get("market", "KR"), a.get("symbol")))
        price = snap["price"] if snap else None
        if v is not None and price is not None:           # 가격 기준선 → 현재가 최근접
            return (0, abs(price - v))
        return (1, _EVENT_RANK.get(a.get("type"), 9))     # 이벤트 → 고정 우선순위

    out = []
    for key in order:
        winner = min(by_sym[key], key=score)
        out.append(winner)
    return out


def _check_toss_warnings(state):
    """트래킹 종목의 시장 지정(투자경고·단기과열·정리매매·VI 등) **변화**만 통보 (P3-2).

    소스 = data.json.stockFlows(토스 PC 스냅샷, fetch-data 가 실음 — 이 워크플로의
    체크아웃에 이미 있는 파일이라 네트워크 0). 직전 관측을 alerts_state 의 '_tossWarnings'
    키에 두고 diff 한다. 첫 관측 종목은 기준선만 기록(재도입 때 기존 지정을 '신규'로
    도배하지 않기 위함). 스냅샷 주기 특성상 실시간 경보가 아니라 상태 변화 통보다.
    상태가 바뀌었으면 True(호출측이 _write_state 로 확정)."""
    try:
        with open(os.path.join(ROOT, "data.json"), encoding="utf-8") as f:
            items = ((json.load(f).get("stockFlows") or {}).get("items")) or {}
    except (OSError, ValueError):
        return False
    cur = {}
    for sym, e in items.items():
        w = e.get("warnings")
        if not isinstance(w, list):
            continue                      # 누락 = 그 종목 조회 실패 → 판단 보류(해제 오통보 방지)
        labels = sorted({str((x or {}).get("name") or (x or {}).get("type") or x)
                         for x in w if x})
        cur[sym] = {"labels": labels, "name": e.get("name") or sym}
    if not cur:
        return False
    prev = state.get("_tossWarnings") or {}
    msgs = []
    for sym, e in cur.items():
        if sym not in prev:
            continue                      # 첫 관측 — 기준선만
        old, new = set((prev[sym] or {}).get("labels") or []), set(e["labels"])
        for t in sorted(new - old):
            msgs.append(f"⚠ {e['name']}: {t} 지정")
        for t in sorted(old - new):
            msgs.append(f"✅ {e['name']}: {t} 해제")
    new_state = {s: {"labels": e["labels"]} for s, e in cur.items()}
    changed = new_state != prev
    state["_tossWarnings"] = new_state
    if msgs:
        try:
            import notify_discord
            notify_discord.send(
                "\n".join(msgs[:10]),
                title="🚧 종목 시장 지정 변경 (투자경고·과열 등)",
                url=_au.app_link("?p=portfolio"),
                color=notify_discord.COLOR_ALERT, timestamp=True,
                footer="토스증권 Open API · PC 스냅샷 경유(시간 지연 가능)",
                env="DISCORD_WEBHOOK_ALERTS")
        except Exception as e:                                # noqa: BLE001
            print(f"[alerts] 지정 변경 통보 실패(무시): {e}")
    return changed


def _write_state(state, alerts, now):
    """유효 알림만 남겨 alerts_state.json 기록(삭제된 알림 이력 정리).

    '_' 로 시작하는 키는 다른 소유자의 상태(check_swings 의 _swings 등)라 정리 대상에서 제외 —
    여기서 지우면 급변 속보 쿨다운이 매 런 리셋돼 같은 급변이 반복 발송된다."""
    valid_ids = {a["id"] for a in alerts}
    _save_state({k: v for k, v in state.items() if k in valid_ids or k.startswith("_")})


def _save_state(state):
    """정리 없이 그대로 기록 — 현행 조건 목록을 모르는 경로(새 화면 조건만 바뀐 런)가 쓴다."""
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")


def is_market_open(market, now):
    """장중 판정(KST) — 장외 시간엔 가격이 멈춰 stale 데이터로 쿨다운 알림이 반복 발송될 수
    있으므로(특히 cool60), 해당 시장 장중에만 조건을 평가한다."""
    wd, t = now.weekday(), now.hour * 60 + now.minute
    if market == "KR":
        # 평일 09:00 ~ 15:40
        return wd < 5 and (9 * 60) <= t <= (15 * 60 + 40)
    # 미국: KST 밤 22:30 ~ 익일 06:10 (서머타임 22:30 / 표준시 23:30 개장 — 넉넉히 포함)
    if t >= (22 * 60 + 30):
        return wd < 5                  # 월~금 밤 (미국 당일 개장)
    if t <= (6 * 60 + 10):
        return 1 <= wd <= 5            # 화~토 새벽 (미국 전일 세션 마감 전)
    return False


PORTFOLIO_URL = _au.app_link("?p=portfolio")


# 시장 대비의 기준 지수 — 종목 알림이 '그 종목의 사건'인지 '시장이 다 오른 날'인지 가르는 재료.
BENCH = {"KR": ("^KS11", "코스피"), "US": ("^GSPC", "S&P")}


def _bench_pcts(markets):
    """{시장: 지수 등락%} — 조회 실패한 시장은 빠진다(문구도 빠진다)."""
    out = {}
    for m in sorted(set(markets)):
        sym = (BENCH.get(m) or (None,))[0]
        if not sym:
            continue
        try:
            snap = yahoo_snapshot(sym)
            if snap and snap.get("pct") is not None:
                out[m] = float(snap["pct"])
        except Exception as e:                                # noqa: BLE001
            print(f"[alerts] 기준 지수 조회 실패({sym}): {e}")
    return out


def _next_level(a, alerts, price):
    """같은 종목·같은 방향의 다음 가격 알림 값 — 가격이 아직 닿지 않은 가장 가까운 것."""
    t = a.get("type")
    if t not in PRICE_TYPES or price is None:
        return None
    vs = [b.get("value") for b in (alerts or [])
          if b is not a and b.get("symbol") == a.get("symbol") and b.get("type") == t
          and isinstance(b.get("value"), (int, float))]
    if t == "price_above":
        vs = [v for v in vs if v > price]
        return min(vs) if vs else None
    vs = [v for v in vs if v < price]
    return max(vs) if vs else None


def _alert_lines(to_send, snaps, state, now, bench=None, alerts=None):
    """발동 줄 + 컨텍스트('목표 대비 %', '이번 달 n번째') — 두 채널이 같은 문구를 쓴다.

    2026-09-24 B8 — 두 조각을 더한다. 「코스피 대비 +2.3%p」(bench = {시장: 지수 등락%})는
    시장이 같이 오른 날의 종목 알림을 가려내고, 「다음 85,000원 (+3.2%)」(alerts = 전체 설정)은
    다음에 무엇이 울릴지 알려준다. 재료가 없으면 조각을 생략한다."""
    mon = now.strftime("%Y%m")
    out = []
    for a, ln in to_send:
        extra = []
        snap = snaps.get((a.get("market", "KR"), a.get("symbol")))
        v = a.get("value")
        if snap and isinstance(v, (int, float)) and v and a.get("type") in PRICE_TYPES:
            extra.append(f"목표 대비 {(snap['price'] / v - 1) * 100:+.1f}%")
        m = a.get("market", "KR")
        if snap and snap.get("pct") is not None and (bench or {}).get(m) is not None:
            extra.append(f"{BENCH[m][1]} 대비 {float(snap['pct']) - bench[m]:+.1f}%p")
        nxt = _next_level(a, alerts, (snap or {}).get("price"))
        if nxt is not None:
            extra.append(f"다음 {_fmt_price(nxt, m)} ({(nxt / snap['price'] - 1) * 100:+.1f}%)")
        n = sum(1 for d in ((state.get(a["id"]) or {}).get("hist") or [])
                if str(d).startswith(mon)) + 1
        if n > 1:
            extra.append(f"이번 달 {n}번째")
        out.append(ln + (" · " + " · ".join(extra) if extra else ""))
    return out


def _cond_short(a, brief=False):
    """발동 조건만 한 조각으로 — 종목명·현재가·등락률은 카드 타일이 이미 들고 있다.

    brief=True 는 기준선 값을 뺀 유형만("목표가"·"신고가"). 나머지 종목 타일은 한 칸이
    10자 남짓이라 값까지 넣으면 그 칸에서 조건이 잘린다 — 기준선 값이 필요한 건 대표
    종목뿐이고, 그건 캡션과 목표선이 맡는다.

    발송 문구(_alert_lines)는 '이름 가격(등락) 조건' 한 줄이라 카드가 그 문장을 다시
    쪼개 쓰면 등락률·조건이 타일 폭에서 잘려 나갔다(2026-09-18 실측: 나머지 종목 칸이
    '412,000원(+5…' / '52주' 만 남았다). 카드는 문장이 아니라 이 조각을 받는다."""
    t, v, m = a.get("type"), a.get("value"), a.get("market", "KR")
    if t == "price_above":
        return "목표가" if (brief or v is None) else f"목표가 {_fmt_price(v, m)}"
    if t == "price_below":
        return "지정가" if (brief or v is None) else f"지정가 {_fmt_price(v, m)}"
    if t == "pct_change":
        return "등락률" if (brief or v is None) else f"등락률 {v:+g}%"
    if brief:
        return {"high52": "신고가", "low52": "신저가", "vol_surge": "거래량",
                "golden_cross": "골든크로스", "dead_cross": "데드크로스"}.get(t, "")
    return {"high52": "52주 신고가", "low52": "52주 신저가", "vol_surge": "거래량 급증",
            "golden_cross": "골든크로스", "dead_cross": "데드크로스"}.get(t, "")


def _other_row(a, snap, brief=True):
    """종목 한 건 → (이름, 가격문자열, 등락률, 조건). 카드 타일·피드 행이 함께 쓴다.

    가격이 없으면 None — 한 종목의 결측이 카드 전체를 텍스트 폴백으로 떨어뜨리지 않게
    (이 함수를 부르는 쪽의 try 범위가 카드 전체다)."""
    px, pct = (snap or {}).get("price"), (snap or {}).get("pct")
    if not isinstance(px, (int, float)):
        return None
    return (str(a.get("name") or a.get("symbol")), _fmt_price(px, a.get("market", "KR")),
            pct if isinstance(pct, (int, float)) else None, _cond_short(a, brief=brief))


def _alert_hero(to_send, snaps):
    """카드 히어로와 **같은 기준**(|등락| 최대)으로 고른 대표 종목 → (이름, 네이버 URL).

    사진·제목을 눌렀을 때 갈 곳의 단일 원천이다(2026-09-22). 카드가 A 종목을 크게
    그려 놓고 링크는 B 로 가면 그건 다른 알림을 말하는 것이다. 국내 6자리 코드만
    네이버 페이지가 있으므로 미국 종목이면 (이름, None) 이다."""
    try:
        import notify_discord
        cands = [a for a, _ln in to_send if snaps.get((a.get("market", "KR"), a.get("symbol")))]
        if not cands:
            return "", None
        ha = max(cands, key=lambda a: abs(
            (snaps.get((a.get("market", "KR"), a.get("symbol"))) or {}).get("pct") or 0))
        nm = str(ha.get("name") or ha.get("symbol") or "")
        return nm, (notify_discord.naver_stock_url(ha.get("symbol"))
                    if ha.get("market", "KR") == "KR" else None)
    except Exception:                                    # noqa: BLE001
        return "", None


def _alert_card(to_send, snaps, now, shape="wide"):
    """카드 E 재료 구성 + 렌더. shape="square" = 카카오 피드용 정사각(기획 v3 I1).

    재료는 판정에 쓴 snap 그대로 — 추가 API 호출 0. 실패 시 None(호출측이 텍스트 폴백).
    나머지 종목은 **구조화 튜플**로 넘긴다(이름·가격·등락률·조건) — 문자열로 만들었다가
    카드가 공백으로 되쪼개던 경로를 없앴다. 등락률을 같이 넘기므로 방향색도 살아난다."""
    try:
        import discord_card

        def _snap_of(a):
            return snaps.get((a.get("market", "KR"), a.get("symbol")))

        cands = [(a, ln) for a, ln in to_send if _snap_of(a)]
        if not cands:
            return None
        ha, _hln = max(cands, key=lambda t: abs(_snap_of(t[0]).get("pct") or 0))
        hs = _snap_of(ha)
        hero = {"name": ha.get("name") or ha.get("symbol"), "cond": _cond_short(ha),
                "price": hs.get("price"), "pct": hs.get("pct"),
                "target": ha.get("value") if ha.get("type") in PRICE_TYPES else None,
                "closes": hs.get("closes"), "vol_today": hs.get("vol_today"),
                "vol_prev": hs.get("vol_prev"), "market": ha.get("market", "KR")}
        # 정사각(카톡)은 한 칸이 11자라 조건을 약어로, 가로(디스코드)는 줄이 카드 전폭을
        # 쓰므로 조건을 그대로 적는다("신고가" vs "52주 신고가").
        others = [o for o in (_other_row(a, _snap_of(a), brief=(shape == "square"))
                              for a, _ in cands if a is not ha) if o]
        return discord_card.stock_alert(hero, others, now, shape=shape)
    except Exception as e:
        print(f"[alerts] 카드 렌더 예외({e}) — 텍스트만 발송")
        return None


def _pack_messages(items, header):
    """[(alert, line)] → (packs=[(msg, ids)] ≤MAX_MSGS, packed_ids).

    카카오 텍스트 한도(200자) 내 여러 통으로 분할하되, MAX_MSGS 초과분은 packed_ids 에서
    제외한다 — 호출측이 '실제 발송된 알림'만 이력 확정하고, 초과분은 미확정으로 남겨 다음 런에
    재시도하게 한다(과거엔 초과분도 '발송됨'으로 스탬프돼 그날 영영 안 오던 버그 — 2026-07 감사).
    폭락장에 수십 종목이 동시 충족될 때 앞쪽만 오고 뒤쪽이 조용히 사라지는 것을 막는다.
    통(msg)별 알림 id 집합을 함께 돌려줘, 다통 발송 중 일부만 성공했을 때 '배달된 통'만
    확정할 수 있게 한다(런 단위 all-or-nothing 확정이 낳던 부분 실패 시 전량 재발송 중복 방지)."""
    packs, cur, cur_ids, packed_ids = [], header, [], set()
    budget = TEXT_LIMIT - len(DELAY_NOTICE) - 1

    def flush():
        nonlocal cur, cur_ids
        if cur != header and len(packs) < MAX_MSGS:
            packs.append((cur + "\n" + DELAY_NOTICE, set(cur_ids)))
            packed_ids.update(cur_ids)
        cur, cur_ids = header, []

    for a, ln in items:
        add = "\n" + ln
        if len(cur) + len(add) > budget and cur != header:
            flush()
            if len(packs) >= MAX_MSGS:
                break                                  # 한도 도달 — 남은 줄은 미확정(다음 런 재시도)
        if len(cur) + len(add) <= budget:
            cur += add
        else:                                          # 한 줄이 그 자체로 너무 긴 경우 자름
            # max(0, …) 없이 쓰면 남은 자리가 음수일 때 add[:-n] 이 되어 '뒤에서 n자를
            # 뺀 거의 전체 줄'이 붙는다 — 자르려던 자리에서 오히려 한도를 넘긴다.
            cur += add[:max(0, budget - len(cur))]
        cur_ids.append(a["id"])
    if len(packs) < MAX_MSGS:
        flush()
    dropped = len(items) - len(packed_ids)
    if dropped > 0:
        print(f"::warning title=알림 통수 초과::{MAX_MSGS}통 한도 초과 — {dropped}건 이번 발송 보류"
              f"(미확정, 다음 런 재시도)")
    return packs, packed_ids


def _finalize_alerts(state, to_finalize, fired_price_ids, now, delivered_syms):
    """발송 결과를 이력에 반영한다.

    '그 알림의 종목이 담긴 통이 실제 배달됐거나'(delivered_syms) 재시도 상한(GIVE_UP_TRIES) 도달 시에만
    이력을 '확정'(date/ts + 가격교차 met)해 재발화를 억제한다. 실패면 미확정으로 남겨 다음 런에서 다시
    발송한다(전송 실패로 필요한 알림이 영영 안 오던 문제 방지 — 2026-07 감사). 배달 여부를 런 단위가
    아니라 통 단위로 보는 이유: 3통 중 1통만 성공한 런을 통째로 미확정하면 이미 받은 통이 다음 런에
    재발송(중복)되기 때문. tries 는 발송 前에 이미 +1 되어 있으므로 상한 도달을 여기서 판정한다."""
    ts = int(now.timestamp())
    for a, _ in to_finalize:
        rec = state.get(a["id"]) or {}
        delivered = (a.get("market", "KR"), a.get("symbol")) in delivered_syms
        give_up = int(rec.get("tries", 0)) >= GIVE_UP_TRIES
        if delivered or give_up:
            rec["date"] = _daily_key(a.get("market", "KR"), now)
            rec["ts"] = ts
            # 발동 이력(E4) — 디스코드 "이번 달 n번째" 표기용. 최근 40건만 유지(파일 비대 방지).
            hist = rec.get("hist") or []
            hist.append(rec["date"])
            rec["hist"] = hist[-40:]
            if a["id"] in fired_price_ids:
                rec["met"] = True                      # 가격 교차 발송 확정 → 회복 전까지 재무장 안 함
            rec["tries"] = 0
            if give_up and not delivered:
                print(f"::warning title=알림 재시도 포기::{a.get('symbol')} {GIVE_UP_TRIES}회 발송 실패 "
                      f"— 이력 확정(중복 방지)")
        # else: 미확정 유지 — 다음 런 재시도
        state[a["id"]] = rec


# ── 새 화면(/prefs) 조건 ────────────────────────────────────────────────────
# 새 화면(app/)에서 만든 조건은 공개 파일이 아니라 Worker KV /prefs 에 있다(기획안 v4 보안 위험 3).
# 현행 발송이 끝난 뒤 한 번 받아 현행 재료(국내 종목 시세·data.json·묶음·mer_signals)로 판정하고 디스코드
# #종목-알림과 푸시 큐로 보낸다. 카카오·종목당 1줄·가격 교차 재무장은 타지 않는다.
# 반복 규칙(2026-10-02 결정):
#   once  — price·pct·high52·lens 는 한 번 울리면 끝(fired=true, 화면은 「발동됨 · 다시 켜기」).
#           다시 켜기 = 화면이 cond.armedAt 을 마지막 발동 뒤로 찍는다(_rearmed). 조건 id·기록 규칙은
#           app/src/lib/personal/alertStatus.ts 머리 주석 한 곳에 적는다.
#           event 는 일정 건마다 한 번, flow 는 전환 건마다 한 번(같은 방향 재발동은 24시간 쿨다운).
#   daily — 종류와 무관하게 하루 한 번, 같은 발생(같은 기준일 값·같은 일정)은 날이 바뀌어도 다시 안 보냄.
# 상태는 alerts_state.json 의 "_prefs" 아래 조건 id 별로 둔다. 밑줄 키라 _write_state 가 지우지 않는다.
# 이 파일과 Actions 로그는 공개(저장소·Pages)다 — 대상·문구·값은 어디에도 적지 않는다. 기록은 source·type·
# 날짜·시각·해시뿐이고, 로그는 조건 id·종류·예외 종류 이름뿐이다. 화면은 기기의 econPrefsV1 에서 id 로 이름을 찾는다.
APP_URL = _au.APP_URL   # 새 화면(2026-10-02 부터 사이트 첫 주소. 옛 next/ 는 사본)
PUSH_QUEUE_PATH = os.path.join(ROOT, "scripts", "push_queue.json")   # send_push.py 가 읽고 지운다. 커밋하지 않는다.
PUSH_SENT_PATH = os.path.join(ROOT, "scripts", "push_sent.json")     # send_push.py 가 실제로 보낸 큐 id. --confirm-push 가 읽고 지운다.
ONCE_FOREVER = ("price", "pct", "high52", "lens")    # once 가 「한 번 울리면 끝」인 종류 — event·flow 는 건마다
FLOW_COOLDOWN = 24 * 3600                            # 수급: 같은 방향 재발동 금지 시간(초)
KRX_FINAL_HOUR = 18                                  # 수급: 이 시각(KST) 전의 오늘 행은 장중 잠정치라 판정에 안 쓴다
KR_CODE = re.compile(r"[0-9][0-9A-Z]{5}")           # 국내 종목 코드 — 신규 ETF 는 0018Z0 처럼 영문이 섞인다
WHO = {"foreign": "외국인", "inst": "기관", "retail": "개인"}
LENS_LABEL = {"crossed": "돌파", "near": "주시 진입"}
COUNTRY_WORDS = ("미국 ", "한국 ", "일본 ", "중국 ", "유로 ", "독일 ", "영국 ")


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None                      # NaN 거름


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _pskip(a, why):
    """매핑할 수 없는 조건 — 로그만 남기고 건너뛴다."""
    print(f"[prefs] 건너뜀 {a.get('id')}({a.get('type')}): {why}")
    return None


def _state_salt():
    """공개 기록용 HMAC 비밀(시크릿 ALERTS_STATE_SALT). 없으면 None — 그러면 _check_prefs 가 통째로 건너뛴다."""
    return os.environ.get("ALERTS_STATE_SALT", "").strip().encode("utf-8") or None


def _kh(key):
    """발생 키는 해시로만 남긴다 — 일정 이름 같은 평문이 공개 이력에서 조건을 드러내지 않게.
    소금 없는 해시는 공개 data.json 의 일정표(이름·날짜)를 넣어 보면 되짚히므로 ALERTS_STATE_SALT 로 HMAC 한다.
    동기화 키(Worker 시크릿 ALERTS_SYNC_KEY)를 쓰면 안 된다 — 원문(날짜·asOf·일정)은 누구나 아니까 공개 해시가 그 키의 오프라인 대입 창구가 된다.
    소금을 바꾸면 지난 발생 키와 안 맞아 같은 발생이 한 번 더 갈 수 있다(바꿀 때 한 번뿐)."""
    import hashlib
    import hmac
    salt = _state_salt()
    if not salt:
        raise RuntimeError("ALERTS_STATE_SALT 없음")             # 평문 해시로 조용히 되돌아가지 않는다
    return hmac.new(salt, str(key).encode("utf-8"), hashlib.sha256).hexdigest()[:12]


class _PrefsCtx:
    """한 런의 판정 재료. 파일은 체크아웃에 이미 있는 것을 한 번만 읽는다(네트워크 0).
    네트워크는 국내 종목 시세(get_snapshot)뿐이다. 현행 루프가 이미 받은 snaps 를 다시 쓰고,
    실패(None)는 snaps 에 넣지 않는다 — 이 런 안에서 다시 묻지 않도록 따로(self.miss) 센다."""

    def __init__(self, now, snaps, cfg):
        self.now, self.snaps, self.miss = now, snaps, set()
        self.data = _load_json(os.path.join(ROOT, "data.json")) or {}
        self.mer_doc = _load_json(os.path.join(ROOT, "mer_signals.json")) or {}
        self.mer = {i.get("id"): i for i in (self.mer_doc.get("indicators") or []) if isinstance(i, dict)}
        bdir = os.path.join(ROOT, "bundles")
        self.reg = {r["id"]: r for r in ((_load_json(os.path.join(bdir, "registry.json")) or {}).get("rows") or [])
                    if isinstance(r, dict) and r.get("id")}
        # 지표 id → 값 칸. app/src/lib/bundle.ts findItem 과 같은 규칙: 홈·시장 묶음만, 시계열 있는 칸 우선.
        self.items = {}

        def walk(o):
            if isinstance(o, dict):
                i = o.get("id")
                if i in self.reg and "value" in o and (i not in self.items or (
                        not self.items[i].get("series") and o.get("series"))):
                    self.items[i] = o
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        try:
            names = ["home.json"] + sorted(n for n in os.listdir(bdir) if n.startswith("market-"))
        except OSError:
            names = []
        for n in names:
            walk(_load_json(os.path.join(bdir, n)))
        # 국내 종목 이름 — 현행 조건·관심 목록·토스 스냅샷(전부 체크아웃의 파일)
        self.stock_names = {}
        c = cfg or {}
        for e in (c.get("alerts") or []) + ((c.get("tracking") or {}).get("items") or []):
            if isinstance(e, dict) and e.get("symbol") and e.get("name"):
                self.stock_names.setdefault(str(e["symbol"]), str(e["name"]))
        for sym, e in (((self.data.get("stockFlows") or {}).get("items")) or {}).items():
            if isinstance(e, dict) and e.get("name"):
                self.stock_names.setdefault(sym, e["name"])
        self._rows = None

    def rows(self):
        """지표 레지스트리 원본 행(merLens·별칭·키워드) — 일정·렌즈 조건이 있을 때만 만든다."""
        if self._rows is None:
            try:
                import build_indicators as bi
                rows, datasets, _ = bi.build(self.data, self.mer_doc)
                self._rows = {r["id"]: r for r in rows + datasets if r.get("id")}
            except Exception as e:                            # noqa: BLE001
                print(f"[prefs] 지표 레지스트리를 만들지 못함: {type(e).__name__}")
                self._rows = {}
        return self._rows

    def name(self, target):
        r = self.reg.get(target)
        if r:
            return r.get("short") or r.get("label") or target
        return self.stock_names.get(target) or target

    def url(self, target):
        return f"#/i/{target}" if target in self.reg else "#/market?a=kr&m=all"

    def _series(self, reg, it, asof):
        """비교용 과거 값 — registry seriesPath(data.json history, 400점) 우선, 없으면 묶음 칸 시계열. 기준일 미만만."""
        node = self.data
        for p in (reg.get("seriesPath") or "").split(".") if reg.get("seriesPath") else []:
            node = node.get(p) if isinstance(node, dict) else None
        pts = node if isinstance(node, list) and node else (it.get("series") or [])
        out = []
        for p in pts:
            if isinstance(p, dict):
                d, c = p.get("date"), p.get("close", p.get("value"))
            elif isinstance(p, (list, tuple)) and len(p) >= 2:
                d, c = p[0], p[1]
            else:
                continue
            c = _num(c)
            if c is not None and (not asof or str(d)[:10] < asof):
                out.append(c)
        return out

    def quote(self, a):
        """대상의 지금 값 → {name, value, pct, highs, lows, fmt, url, key} 또는 None(이번 런은 판정 보류)."""
        target = str(a.get("target") or "")
        if KR_CODE.fullmatch(target):
            if not is_market_open("KR", self.now):
                return None                           # 장 밖 — 현행 루프와 같은 이유(멈춘 시세)로 보지 않는다
            k = ("KR", target)
            s = self.snaps.get(k)
            if not s and k not in self.miss:
                s = get_snapshot("KR", target, None)
                if s:
                    self.snaps[k] = s
                else:
                    self.miss.add(k)
            if not s or s["price"] <= 0 or abs(s.get("pct") or 0) > SANE_MOVE_PCT_KR or s.get("fresh") is False:
                return None
            return {"name": self.name(target), "value": s["price"], "pct": s.get("pct"),
                    "highs": (s.get("highs") or [])[:-1][-250:], "lows": (s.get("lows") or [])[:-1][-250:],
                    "fmt": lambda v: _fmt_price(v, "KR"), "url": self.url(target),
                    "key": self.now.strftime("%Y%m%d")}
        reg = self.reg.get(target)
        if not reg:
            return _pskip(a, "지표 사전에도 없고 국내 종목 코드도 아님")
        it = self.items.get(target) or {}
        sc = _num(it.get("scale") or reg.get("scale")) or 1.0     # 화면 값 = 원본 ÷ scale (묶음 규칙)
        v = _num(it.get("value"))
        if v is None:
            return None
        asof = str(it.get("asOf") or "")[:10]
        past = [x / sc for x in self._series(reg, it, asof)][-250:]
        dec = int(_num(it.get("decimals", reg.get("decimals"))) or 0)
        return {"name": self.name(target), "value": v / sc, "pct": _num(it.get("changePct")),
                "highs": past, "lows": past, "fmt": lambda x, d=dec: f"{x:,.{d}f}",
                "url": self.url(target), "key": asof or self.now.strftime("%Y%m%d")}

    def match_names(self, target):
        """일정 이름에서 찾을 이름들 — 줄임 이름·별칭·키워드, 괄호 안팎과 나라 이름을 뗀 꼴까지."""
        r, rr = self.reg.get(target) or {}, self.rows().get(target) or {}
        base = [r.get("short"), r.get("shortM"), r.get("label") or rr.get("label")]
        base += list(rr.get("aliases") or []) + list(rr.get("keywords") or [])
        if not r:
            base.append(self.stock_names.get(target))
        out = set()
        for n in base:
            n = str(n or "").strip()
            for x in (n, re.sub(r"\s*\(.*?\)", "", n), *re.findall(r"\((.*?)\)", n)):
                for w in COUNTRY_WORDS:
                    x = x[len(w):] if x.startswith(w) else x
                if len(x.strip()) >= 2:
                    out.add(x.strip())
            if len(n) >= 2:
                out.add(n)
        return out

    def events(self):
        out = []
        for e in ((self.data.get("economicCalendar") or {}).get("events") or []):
            if not isinstance(e, dict) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(e.get("iso") or "")):
                continue
            m = re.search(r"(\d{2}):(\d{2})\s*$", str(e.get("dt") or ""))
            h, mi = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
            y, mo, d = (int(x) for x in e["iso"].split("-"))
            out.append(dict(e, when=datetime.datetime(y, mo, d, h, mi, tzinfo=KST)))
        return sorted(out, key=lambda e: e["when"])

    def flow_rows(self, target):
        """수급 일별 행과 단위 — 코스피는 investorTrading(억원), 국내 종목은 stockFlows 의 그 종목(주식 수 — 토스에 금액 칸이 없다)."""
        if target == "kospi":
            it = self.data.get("investorTrading") or {}
            return it.get("daily"), str(it.get("unit") or "")
        if KR_CODE.fullmatch(target):
            return ((((self.data.get("stockFlows") or {}).get("items")) or {}).get(target) or {}).get("investor"), "주"
        return None, ""

    def lens(self, target):
        if target in self.mer:
            return self.mer[target]
        return self.mer.get((self.rows().get(target) or {}).get("merLens"))


def _prefs_eval(a, ctx, rec):
    """조건 하나 → (제목, 본문, 딥링크, 발생 키, 확정 때 기록할 것) 또는 None.

    현행 조건 형식과의 대응: price → price_above/below(op), pct → pct_change, high52 → high52/low52(side).
    event·flow·lens 는 현행에 짝이 없어 여기서 새로 판정한다. 발생 키가 이미 기록돼 있으면 다시 보내지 않는다
    (주말을 넘긴 월요일에 금요일 등락·수급으로 또 울리지 않게).
    rec 는 읽기만 한다 — 렌즈의 '안 울릴 때 기준선 갱신'만 예외다. 울릴 때의 새 상태는 다섯째 값에 담아,
    발송이 확정된 뒤에만 기록한다(발송이 실패했는데 기준선이 먼저 바뀌면 그 알림이 영영 사라진다)."""
    t, target, c = a.get("type"), str(a.get("target") or ""), a.get("cond")
    if not isinstance(c, dict):
        return _pskip(a, "cond 모양이 다름")
    seen = rec.get("keys") or []
    if t in ("price", "pct", "high52"):
        q = ctx.quote(a)
        if not q:
            return None
        nm, v, f = q["name"], q["value"], q["fmt"]
        if t == "price":
            lvl, op = _num(c.get("value")), c.get("op")
            if lvl is None or op not in (">=", "<="):
                return _pskip(a, "가격 조건(op·value) 없음")
            if (v >= lvl) if op == ">=" else (v <= lvl):
                return (f"{nm} {f(lvl)} {'이상' if op == '>=' else '이하'} 도달", f"지금 {f(v)}", q["url"], q["key"], {})
            return None
        if t == "pct":
            p = _num(c.get("value", c.get("pct")))
            if not p:
                return _pskip(a, "등락률(value) 없음")
            cur = q["pct"]
            if cur is not None and ((p > 0 and cur >= p) or (p < 0 and cur <= p)):
                return (f"{nm} 하루 {p:+g}% 도달", f"지금 {f(v)} ({cur:+.2f}%)", q["url"], q["key"], {})
            return None
        low = c.get("side") == "low"
        ref = q["lows"] if low else q["highs"]
        if len(ref) < 60:
            return None                                       # 비교할 1년 치가 모자람 — 판정하지 않는다
        edge = min(ref) if low else max(ref)
        if (v <= edge) if low else (v >= edge):
            return (f"{nm} 52주 {'최저 이탈' if low else '최고 돌파'}",
                    f"지금 {f(v)} · 직전 52주 {'최저' if low else '최고'} {f(edge)}", q["url"], q["key"], {})
        return None

    if t == "event":
        names = ctx.match_names(target)
        if not names:
            return _pskip(a, "일정에서 찾을 이름이 없음")
        before = _num(c.get("daysBefore"))
        before = 1 if before is None else max(0, int(before))
        country = ((ctx.reg.get(target) or {}).get("country") or ("kr" if KR_CODE.fullmatch(target) else "")).lower()
        for e in ctx.events():
            when = e["when"]
            # N일 전 21:00 부터 발표 전까지. 0 이면 그날 0시부터(21:00 은 발표 뒤일 수 있다).
            start = (when - datetime.timedelta(days=before)).replace(hour=21 if before else 0, minute=0)
            key = f"{e['iso']} {e.get('name')}"
            if not (start <= ctx.now < when) or _kh(key) in seen:
                continue
            if country and e.get("cc") and str(e["cc"]).lower() != country:
                continue
            if not any(n in str(e.get("name") or "") for n in names):
                continue
            gap = (when.date() - ctx.now.date()).days
            day = "오늘" if gap == 0 else "내일" if gap == 1 else f"{when.month}/{when.day}"
            return (f"{day} {when:%H:%M} {e.get('name')}", f"{ctx.name(target)} 관련 발표 일정",
                    ctx.url(target), key, {})
        return None

    if t == "flow":
        who = c.get("who")
        if who not in WHO:
            return _pskip(a, "누구(who) 없음")
        rows, unit = ctx.flow_rows(target)
        if not isinstance(rows, list):
            return _pskip(a, "수급 자료가 없는 대상(코스피·토스 스냅샷 종목만)")
        today = ctx.now.date().isoformat()
        provisional = ctx.now.hour < KRX_FINAL_HOUR           # 18시 KRX 확정 전 오늘 행 = 장중 잠정치
        vals = sorted((str(r.get("date") or "")[:10], _num(r.get(who))) for r in rows if isinstance(r, dict))
        vals = [(d, x) for d, x in vals if d and x and not (provisional and d >= today)]   # 0·결측은 부호가 없어 뺀다
        n = int(_num(c.get("days")) or 0)                     # 2 이상이면 「n일 연속」, 아니면 「전환」
        if len(vals) < max(n, 1) + 1:
            return None
        try:
            if (ctx.now.date() - datetime.date.fromisoformat(vals[-1][0])).days > 7:
                return None                                   # 수집이 멎은 낡은 자료로 울리지 않는다
        except ValueError:
            return None
        up = vals[-1][1] > 0
        if n >= 2:
            if any((x > 0) != up for _, x in vals[-n:]) or (vals[-n - 1][1] > 0) == up:
                return None
            head = f"{n}일 연속 순{'매수' if up else '매도'}"
        elif (vals[-2][1] > 0) == up:
            return None
        else:
            head = f"순{'매수' if up else '매도'} 전환"
        side = "buy" if up else "sell"
        if rec.get("flowDir") == side and ctx.now.timestamp() - float(rec.get("flowTs") or 0) < FLOW_COOLDOWN:
            return None                                       # 같은 방향 재발동은 24시간 쉬었다가
        return (f"{ctx.name(target)} {WHO[who]} {head}",
                f"{vals[-1][0]} {vals[-1][1]:+,.0f}{unit} (직전 {vals[-2][1]:+,.0f}{unit})",
                ctx.url(target), vals[-1][0], {"flowDir": side})

    if t == "lens":
        want = c.get("state")
        if want not in LENS_LABEL:
            return _pskip(a, "언제(state) 없음")
        ind = ctx.lens(target)
        if not ind:
            return _pskip(a, "렌즈에 없는 대상")
        cur, prev = ind.get("state"), rec.get("lensState")
        if prev is None or cur != want or prev == want:
            rec["lensState"] = cur                            # 안 울릴 때만 기준선을 바로 옮긴다(첫 관측 = 기준선)
            return None
        cv, nr = ind.get("current") or {}, ind.get("nearest") or {}
        body = f"지금 {cv.get('value')}{ind.get('unit') or ''}"
        if nr.get("level") is not None:
            body += f" · 기준 {nr['level']}{ind.get('unit') or ''}"
        return (f"렌즈 {LENS_LABEL[want]} · {ind.get('label') or target}", body,
                f"#/lens?s={ind.get('id')}", f"{cur} {cv.get('asOf')}", {"lensState": cur})

    return _pskip(a, "모르는 종류")


def _enqueue_push(items):
    """푸시 채널 — 큐 파일에 덧붙이기만 한다. 같은 잡의 다음 스텝(send_push.py)이 보내고 지운다."""
    q = _load_json(PUSH_QUEUE_PATH)
    try:
        with open(PUSH_QUEUE_PATH, "w", encoding="utf-8") as f:
            json.dump((q if isinstance(q, list) else []) + items, f, ensure_ascii=False)
        return True
    except OSError as e:
        print(f"[prefs] 푸시 큐 기록 실패: {type(e).__name__}")
        return False


def _deliver_prefs(fired, now):
    """디스코드 #종목-알림 한 통 + 푸시 큐. → (디스코드 성공, 큐 적재 성공)."""
    dc = [h for a, h in fired if "discord" in (a.get("channels") or [])]
    pq = [(a, h) for a, h in fired if "push" in (a.get("channels") or [])]
    d_ok = q_ok = False
    if dc:
        try:
            import notify_discord
            d_ok = bool(notify_discord.send(
                "\n".join(f"{h[0]} — {h[1]}" for h in dc),
                title=f"{now.month}/{now.day} {now.hour:02d}:{now.minute:02d} 내 조건 알림",
                url=APP_URL + "#/alerts", color=notify_discord.COLOR_ALERT,
                footer="새 화면에서 만든 조건 · " + DELAY_NOTICE, timestamp=True,
                env="DISCORD_WEBHOOK_ALERTS", mention="role:종목알림"))
        except Exception as e:                                # noqa: BLE001
            print(f"[prefs] 디스코드 발송 예외: {type(e).__name__}")
    if pq:
        ts = int(now.timestamp())
        q_ok = _enqueue_push([{"id": str(a["id"]), "title": h[0], "body": h[1], "url": h[2], "ts": ts}
                              for a, h in pq])
    return d_ok, q_ok


def _rearmed(a, rec, now):
    """끝난 once 조건의 「다시 켜기」 — 마지막 발동(ts) < cond.armedAt ≤ 지금. armedAt 은 비공개 /prefs 에만 있고 기록하지 않는다.
    fired 관문만 연다 — 같은 발생 거름(keys)은 그대로라 새 발생에서만 다시 울린다.
    미래 시각(시계가 앞선 기기)은 그때까지 기다린다. 다시 울리면 ts ≥ armedAt 이 되어 저절로 다시 끝난다(되풀이 없음)."""
    c = a.get("cond")
    try:
        t = datetime.datetime.fromisoformat(str(c.get("armedAt")).replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return False
    return t.tzinfo is not None and int(rec.get("ts") or 0) < int(t.timestamp()) <= int(now.timestamp())


def _settle(rec, typ, repeat, khash, extra, today, ts):
    """발송이 확정된 조건 하나를 기록한다 — 바로 확정(디스코드)과 푸시 확정(--confirm-push)이 같이 쓴다."""
    rec.pop("pend", None)
    rec.update(source="prefs", type=typ, date=today, ts=ts)
    rec.update(extra or {})
    if typ == "flow":
        rec["flowTs"] = ts
    if repeat != "daily" and typ in ONCE_FOREVER:
        rec["fired"] = True                                  # 화면: 「발동됨 · 다시 켜기」
    rec["hist"] = ((rec.get("hist") or []) + [today])[-40:]
    rec["keys"] = ((rec.get("keys") or []) + [khash])[-10:]


def _check_prefs(state, now, snaps, cfg):
    """새 화면 조건을 평가·발송하고 state["_prefs"] 를 고친다. 바뀌었으면 True.

    /prefs 를 받지 못했거나 저장본이 없다는 빈 문서(updatedAt 없음 — 키를 바꾼 직후의 빈 칸)면 아무것도
    바꾸지 않는다. 그런 런이 기록을 지우면 같은 id 로 다시 올라온 once 조건이 또 울린다.
    디스코드가 성공한 조건은 바로 기록한다. 푸시로만 나간 조건은 「대기(pend)」로만 두고, send_push.py 가
    실제로 보낸 것을 --confirm-push 가 확정한다(조용한 시간·구독 0대로 버려진 것은 다음 런에 다시 쌓인다).
    기록 모양은 현행 최상위 기록과 같다(date·ts = 'YYYYMMDD'·초, hist = 날짜 문자열 최근 40개)."""
    if not _state_salt():
        print("[prefs] ALERTS_STATE_SALT 없음 — /prefs 조건 평가 건너뜀")
        return False
    import prefs_client
    doc = prefs_client.fetch(WORKER)
    if doc is None:
        return False
    if doc.get("updatedAt") is None:
        print("[prefs] 저장된 조건 없음(빈 문서) — 기록을 그대로 둡니다")
        return False
    conds = [a for a in doc["alerts"] if isinstance(a, dict) and a.get("id")]
    prev = state.get("_prefs") or {}
    ids = {str(a["id"]) for a in conds}
    # 지운 조건의 기록만 정리한다. 꺼 둔 조건은 남긴다 — 껐다 켠다고 once 가 다시 울리지 않게.
    # ⚠ 마스터 조건 id 만 남긴다 — 멤버 기록(키 = HMAC(uid:조건 id), 알림 v2 subscribe.state_key)도 여기서 지워진다.
    #   이 경로는 ALERTS_V2 != '1' 일 때만 돈다(stock-alerts.yml). ALERTS_V2=0 으로 되돌리면 멤버의 넘는 순간 쪽 · 「한 번」
    #   멈춤 · 하루 울림 수가 사라져, 다시 1 로 켰을 때 멤버 U1 은 첫 관측(무음)부터, 「한 번」 조건은 다시 울릴 수 있다.
    st = {k: dict(v) for k, v in prev.items() if k in ids and isinstance(v, dict)}
    today = _daily_key("KR", now)
    live = [a for a in conds if a.get("enabled") is True]
    mute = [a for a in live if not (a.get("channels") or [])]
    if mute:
        print(f"[prefs] 받을 채널이 없는 조건 {len(mute)}개 — 평가하지 않음")
    live = [a for a in live if a.get("channels")]
    ctx = _PrefsCtx(now, snaps, cfg) if live else None
    fired = []
    for a in live:
        rec = st.setdefault(str(a["id"]), {})
        rec.pop("pend", None)                                 # 지난 런의 확정 안 된 대기는 이번 판정으로 다시 정한다
        if a.get("repeat") == "daily":
            if rec.get("date") == today:
                continue
        elif rec.get("fired") and not _rearmed(a, rec, now):  # once(모르는 값도 once 로 — 덜 울리는 쪽)
            continue
        try:
            hit = _prefs_eval(a, ctx, rec)
        except Exception as e:                                # noqa: BLE001 — 한 조건의 오류가 나머지를 막지 않게
            print(f"[prefs] 평가 오류 {a.get('id')}({a.get('type')}): {type(e).__name__}")
            continue
        if hit and _kh(hit[3]) not in (rec.get("keys") or []):   # 다시 켠 조건도 같은 발생(주말의 금요일 값)은 다시 안 보낸다
            fired.append((a, hit))
            print(f"[prefs] 조건 충족 {a['id']}({a.get('type')})")
    if fired:
        d_ok, q_ok = _deliver_prefs(fired, now)
        ts = int(now.timestamp())
        for a, (_t, _b, _u, key, extra) in fired:
            ch, rec = a.get("channels") or [], st[str(a["id"])]
            if "discord" in ch and d_ok:
                _settle(rec, a.get("type"), a.get("repeat"), _kh(key), extra, today, ts)
            elif "push" in ch and q_ok:
                rec["pend"] = {"type": a.get("type"), "repeat": a.get("repeat"), "k": _kh(key),
                               "x": extra, "d": today, "ts": ts}
            else:
                print(f"[prefs] 발송 실패 — 기록하지 않음(다음 런 재시도): {a['id']}")
    st = {k: v for k, v in st.items() if v}                   # 한 번도 울리지 않은 빈 기록은 남기지 않는다
    if st == prev:
        return False
    state["_prefs"] = st
    return True


def confirm_push():
    """send_push.py 뒤에 돈다(같은 잡). 실제로 보낸 큐 id 의 대기만 확정하고, 나머지 대기는 지운다
    (다음 런이 조건을 다시 보고 다시 쌓는다). 상태가 바뀌었으면 기록한다."""
    sent = _load_json(PUSH_SENT_PATH)
    sent = {str(x) for x in sent} if isinstance(sent, list) else set()
    try:
        os.remove(PUSH_SENT_PATH)
    except OSError:
        pass
    state = _load_json(STATE_PATH)
    if not isinstance(state, dict) or not isinstance(state.get("_prefs"), dict):
        return
    done = drop = 0
    for aid, rec in state["_prefs"].items():
        p = rec.get("pend") if isinstance(rec, dict) else None
        if not isinstance(p, dict):
            continue
        if aid in sent:
            _settle(rec, p.get("type"), p.get("repeat"), p.get("k"), p.get("x"), p.get("d"), p.get("ts"))
            done += 1
        else:
            rec.pop("pend", None)
            drop += 1
    if done or drop:
        state["_prefs"] = {k: v for k, v in state["_prefs"].items() if v}
        _save_state(state)
        print(f"[prefs] 푸시 확정 {done}건 · 미발송 대기 해제 {drop}건")


def main():
    """현행 조건(alerts_config.json) 판정·발송 → 끝난 뒤 새 화면(/prefs) 조건.

    새 화면 조건이 뒤에 도는 이유: 그쪽 네트워크(Worker·종목 시세)가 느리거나 막혀도 현행 알림이 늦지 않게.
    전역 OFF 면 둘 다 보내지 않고, 테스트 런(이력 미갱신이 약속)이면 새 화면 조건은 돌지 않는다."""
    now = _now()
    snaps = {}              # 종목별 스냅샷 — 현행 루프가 채우고 새 화면 조건이 다시 쓴다(같은 종목 1회 조회)
    if _main_alerts(now, snaps) is False or IS_TEST:
        return
    try:
        state = _load_json(STATE_PATH)                    # 현행 경로가 방금 저장한 것(정리까지 끝난 상태)
        state = state if isinstance(state, dict) else {}
        if _check_prefs(state, now, snaps, _load_json(CONFIG_PATH)):
            _save_state(state)
    except Exception as e:                                # noqa: BLE001 — 새 화면 조건의 어떤 실패도 잡을 죽이지 않는다
        print(f"[prefs] 처리 오류(무시): {type(e).__name__}")


def _main_alerts(now, snaps):
    """현행 조건 판정·발송(종전 main 본문 그대로). 전역 OFF 로 멈췄으면 False."""
    # 설정 파일 없음/알림 없음 → 조용히 종료(아직 설정 전 — 실패 알림 메일 방지)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        print("[alerts] alerts_config.json 없음 — '투자 현황' 페이지에서 알림을 저장하면 생성됩니다.")
        return
    # [3차-T26] 전역 알림 설정 — 사이트 '설정' 페이지에서 저장한 settings 블록 반영.
    # 구버전 파일(settings 없음)은 ON + daily 로 동작한다(하위 호환).
    settings = cfg.get("settings") or {}
    if settings.get("enabled") is False and not IS_TEST:
        print("[alerts] 전역 알림 OFF (설정 페이지에서 비활성화) — 평가 건너뜀")
        return False
    default_limit = "cool60" if settings.get("defaultLimit") == "cool60" else "daily"
    alerts = [a for a in (cfg.get("alerts") or []) if isinstance(a, dict) and a.get("enabled", True)]
    if not alerts:
        print("[alerts] 활성 알림 0개 — 종료")
        return
    for a in alerts:
        if not a.get("limit"):
            a["limit"] = default_limit   # [3차-T26] 개별 미지정 시 전역 기본 도배방지 주기 적용

    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}

    # 시장 지정(투자경고 등) 변화 통보 — 시세 평가와 독립, 실패해도 본류 무영향.
    if not IS_TEST:
        try:
            if _check_toss_warnings(state):
                _write_state(state, alerts, now)
        except Exception as e:                                # noqa: BLE001
            print(f"[alerts] 지정 변화 점검 오류(무시): {e}")

    # 종목별 스냅샷 1회 조회 (알림 여러 개가 같은 종목을 공유 — snaps 는 main 이 넘긴 것)
    triggered = []          # (alert, line) — 충족·발송 후보 (종목당1줄 축약 전)
    met_now = {}            # alert id -> 현재 가격조건 충족 여부 (재무장 판정용, 매 런 기록)
    for a in alerts:
        market = a.get("market", "KR")
        # 테스트 발송은 즉시 검증이 목적 — 장중/쿨다운/교차 가드를 건너뛰고 무조건 평가
        if not IS_TEST and not is_market_open(market, now):
            continue
        t = a.get("type")
        is_price = t in PRICE_TYPES
        # 이벤트형은 기존 쿨다운(daily/cool60) 가드 유지. 가격 기준선은 교차감지로 별도 판정.
        if not is_price and not IS_TEST and not should_send(a, state, now):
            continue
        key = (market, a.get("symbol"))
        if key not in snaps:
            snaps[key] = get_snapshot(market, a.get("symbol"), a.get("yahoo"))
        snap = snaps[key]
        if not snap:
            print(f"[alerts] 시세 조회 실패: {a.get('symbol')} ({market}) — 건너뜀")
            continue
        # 시세 오염 가드 — 0/음수·비정상 급변 스냅샷은 폐기해 헛알림 방지. 임계값은 시장별로 다르다
        # (KR ±30% 제한 위 50%, US 무제한이라 400% — 진짜 급등 알림을 오폐기하지 않게).
        sane = SANE_MOVE_PCT_KR if market == "KR" else SANE_MOVE_PCT_US
        if snap["price"] <= 0 or abs(snap.get("pct") or 0.0) > sane:
            print(f"::warning title=시세 이상::{a.get('symbol')}({market}) 가격 {snap['price']} "
                  f"전일比 {snap.get('pct')}% — 오염 의심, 건너뜀")
            continue
        # 🛡 휴장/스테일 가드 — 마지막 일봉이 '오늘'(거래소 현지)이 아니면 공휴일 휴장 또는
        #    지연 데이터다. is_market_open 은 요일·시각만 보므로, 공휴일에 전일 종가로
        #    daily 이벤트 알림이 재발송되던 문제를 여기서 막는다(2026-07 감사).
        if not IS_TEST and snap.get("fresh") is False:
            print(f"[alerts] 스테일 시세({a.get('symbol')} {market}) — 휴장(공휴일) 추정, 건너뜀")
            continue

        if is_price:
            m = _price_met(t, snap["price"], a.get("value"), snap)
            met_now[a["id"]] = m                          # 매 런 기록 → 회복 시 재무장
            prev = (state.get(a["id"]) or {}).get("met")
            # 교차 시 1회: 미충족→충족 전환에서만 발송. 충족 지속 중엔 침묵.
            fire = m if IS_TEST else (m and prev is not True)
            # [재알림 옵션 — 2026-07 고도화] refire=true 인 가격 알림은 '충족 지속' 중에도
            # 도배방지 주기(limit: daily=하루 1회 / cool60=1시간)에 따라 반복 알림한다 —
            # UI 가 약속하던 '하루 1회/1시간 쿨다운'을 가격형에서도 실제로 지원(옵트인).
            # 기본(refire 미설정)은 종전대로 교차 시 1회 — 기존 알림 동작 불변.
            if not fire and not IS_TEST and m and prev is True and a.get("refire"):
                fire = should_send(a, state, now)
            if not fire:
                continue
            # 가격형은 판정과 같은 근거(당일 저가/고가)로 문구 생성 — evaluate(현재가만) 재검사로
            # 터치-반등 건이 무음 disarm 되던 버그 수정(_price_line docstring 참고).
            line = _price_line(a, snap)
            triggered.append((a, line))
            print(f"[alerts] 조건 충족: {line}")
            continue
        try:
            line = evaluate(a, snap)
        except Exception as e:
            print(f"[alerts] 평가 오류({a.get('id')}): {e}")
            continue
        if line:
            triggered.append((a, line))
            print(f"[alerts] 조건 충족: {line}")

    # 종목당 1줄 — 동시 충족(사다리/이벤트)을 현재가 최근접 1건으로 축약
    to_send = _dedup_per_symbol(triggered, snaps)
    # 기준 지수 등락(B8) — 두 채널 문구가 같은 값을 쓰도록 한 번만 조회한다.
    _bench = _bench_pcts(a.get("market", "KR") for a, _ in to_send) if to_send else {}

    # 디스코드 병행 발송 — 카카오 시크릿/토큰 상태와 무관하게 도달(채널 이중화). 실패·미설정 무시.
    # 카카오 쪽 이력(met/date/ts) 확정에는 관여하지 않는다 — 도배 방지 기준은 카카오 경로 그대로.
    # 테스트 발송도 병행한다(테스트 버튼이 두 채널 경로를 함께 검증) — [테스트] 접두로 구분.
    if to_send:
        try:
            import notify_discord
            _pre = "[테스트] " if IS_TEST else ""
            # 컨텍스트 강화(E4) — '목표 대비 %'와 '이번 달 n번째'. 기획 v3 I3 이후로는
            # 카카오 캡션도 같은 줄을 쓴다(문구 단일 원천 = _alert_lines).
            _lines = _alert_lines(to_send, snaps, state, now, bench=_bench, alerts=alerts)
            # 카드 E(기획 5154773b P1) — 대표 종목(|등락| 최대) 히어로 + 30일 일봉 +
            # 목표선 + 발동점. 렌더 실패 시 None → 텍스트 embed 그대로(종전).
            _png = _alert_card(to_send, snaps, now)
            # v3 버튼 — 발동 종목의 네이버 증권(국내 6자리 코드만, 미국 종목은 미배선).
            # 웹훅 폴백 시 notify_discord 가 링크 필드로 자동 변환.
            # 순서를 뒤집었다(2026-09-22) — 발동 종목이 앞, 투자현황(대시보드)이 뒤.
            # 알림을 받고 가장 먼저 하는 일은 그 종목을 보는 것이다.
            _btns = []
            for a, _ in to_send:
                if a.get("market", "KR") == "KR":
                    _u = notify_discord.naver_stock_url(a.get("symbol"))
                    if _u:
                        _btns.append(((f"N {a.get('name') or a.get('symbol')}")[:80], _u))
            # 종목 2 + 투자현황 — 종전엔 종목 3개가 [:3] 을 다 먹어 투자현황이 빠졌다(2026-09-24).
            _btns = _btns[:2] + [("투자현황", PORTFOLIO_URL)]
            _hnm, _hurl = _alert_hero(to_send, snaps)
            notify_discord.send(
                "\n".join(_lines), png=_png,
                title=(f"{_pre}🔔 {now.month}/{now.day} {now.hour:02d}:{now.minute:02d} 종목 알림"
                       + (f" — {_hnm} 시세 보기" if _hurl else " — 투자 현황 보기")),
                # 제목 클릭 = 카드가 크게 그린 그 종목의 네이버 증권. 투자현황은 버튼.
                url=_hurl or _au.app_link("?p=portfolio"),
                color=notify_discord.COLOR_TEST if IS_TEST else notify_discord.COLOR_ALERT,
                footer=DELAY_NOTICE, timestamp=True, env="DISCORD_WEBHOOK_ALERTS",
                # 도달 티어 T2(E1) — @종목알림 역할 멘션(셀프 구독형). 테스트는 무멘션.
                mention=None if IS_TEST else "role:종목알림",
                # v4 버튼 다이어트(기획 ed0e5496) — 1행 3개 상한(투자현황 + 종목 2).
                buttons=_btns[:3])
        except Exception as _dce:
            print(f"[discord] 병행 발송 예외 무시: {_dce}")

    # 재무장 상태(met) 보존 — 회복/미충족(m=False)은 즉시 기록해 다음 교차 재발송을 보장한다.
    # 단 '이번에 새로 발동한 가격 알림'의 met=True 는 미리 쓰지 않는다 — 발송이 성공해야 확정한다.
    #   (토큰 만료·5xx 로 발송이 실패했는데 미리 disarm 하면, 그 가격 교차 알림이 회복·재교차 전까지
    #    영영 안 오던 버그 — 2026-07 감사. met=True 확정은 _finalize_alerts 가 발송 성공 후 담당.)
    fired_price_ids = {a["id"] for a, _ in triggered if a.get("type") in PRICE_TYPES}
    if not IS_TEST:
        for aid, m in met_now.items():
            if aid in fired_price_ids and m:
                continue                              # 발송 성공 후 확정
            rec = state.get(aid) or {}
            rec["met"] = m
            state[aid] = rec

    if not triggered and not IS_TEST:
        _write_state(state, alerts, now)
        print(f"[alerts] 평가 {len(alerts)}건 — 발송 0건(미충족/충족지속) — 재무장 상태만 저장")
        return

    rest_key = os.environ.get("KAKAO_REST_API_KEY", "").strip()
    refresh_token = os.environ.get("KAKAO_REFRESH_TOKEN", "").strip()
    if not rest_key or not refresh_token:
        print("::warning title=Kakao 미설정::KAKAO_REST_API_KEY/KAKAO_REFRESH_TOKEN 시크릿이 없어 "
              "알림 발송을 건너뜁니다 (docs/KAKAO_SETUP.md 참고).")
        if not IS_TEST:
            _write_state(state, alerts, now)          # 재무장 상태만 저장(발송분은 미확정 → 다음 런 재시도)
        return

    # 토큰 재발급 실패는 '매분' 실행에선 job 실패 메일 폭탄으로 이어지므로, 한 번만 크게 경고하고
    # exit 0 로 끝낸다(메일 스팸 방지). ⚠ 이때 발송분을 '발송됨'으로 확정하면 안 된다 — 아무 메시지도
    # 나가지 않았으므로 중복 위험이 0이고, 미확정으로 두어야 토큰 복구 후 다음 런이 그 알림을 재발송한다.
    #   (과거엔 여기서 이력을 확정해 토큰 만료 창의 가격 교차 알림을 영영 잃었다 — 2026-07 감사.)
    try:
        access_token = kakao.refresh_access_token(rest_key, refresh_token)
    except (SystemExit, Exception) as e:   # SystemExit(응답오류) + 네트워크예외(URLError/timeout — _retry_status 소진 시 원예외 그대로 raise)
        print(f"::error title=Kakao 토큰 재발급 실패::{e} — 이번 발송 건너뜀(다음 런 재시도)")
        if not IS_TEST:
            _write_state(state, alerts, now)          # 재무장 상태만 저장(발송분 미확정)
        return
    friends = kakao.get_friends(access_token) if kakao._friends_enabled() else []
    uuids = [f["uuid"] for f in friends]
    if uuids:
        print(f"[alerts] 수신: 친구 {len(uuids)}명")
    else:
        print("::warning title=푸시 미도달 가능::수신 친구 0명 → '나에게 보내기(메모)'로 발송합니다. "
              "메모는 푸시 알림이 울리지 않습니다(friends scope 필요 — docs/KAKAO_SETUP.md ⑤).")

    prefix = "[테스트] " if IS_TEST else ""
    header = f"{prefix}🔔 {now.month}/{now.day} {now.hour:02d}:{now.minute:02d} 종목 알림"
    if IS_TEST and settings.get("enabled") is False:
        header += "\n⚠ 전역 알림이 OFF 상태입니다 — 정규 알림은 발송되지 않습니다 (테스트만 동작)"
    if IS_TEST and not triggered:
        # 테스트인데 충족 알림이 없어도 확인 메시지 1통은 보낸다 — '파이프라인 정상' 즉시 검증이 목적.
        # send_card 는 최후 텍스트 폴백까지 실패하면 SystemExit 를 던진다 — 정규 발송(아래)처럼
        # 삼켜 job 을 죽이지 않는다(테스트 발송 실패가 workflow 실패로 이어지는 것 방지).
        _test_msg = f"{header}\n알림 {len(alerts)}건 평가 — 현재 충족 조건 없음 (설정·발송 경로 정상)\n{DELAY_NOTICE}"
        try:
            import notify_discord
            notify_discord.send(_test_msg, title="[테스트] 종목 알림 경로 확인",
                                color=notify_discord.COLOR_TEST, timestamp=True,
                                env="DISCORD_WEBHOOK_ALERTS")  # 테스트 버튼이 디스코드 경로도 함께 검증
        except Exception as _dce:
            print(f"[discord] 병행 발송 예외 무시: {_dce}")
        try:
            # 상태형 카드(기획 v3 I1) — 차트가 없는 통지도 사진으로. 렌더 실패 시 텍스트.
            _kpng = None
            try:
                import discord_card
                _kpng = discord_card.status(
                    "종목 알림 경로 확인", "정상",
                    f"알림 {len(alerts)}건 평가 · 현재 충족 조건 없음",
                    timeline=[("설정 읽기", True), ("시세 조회", True), ("발송", True)],
                    tiles=[("평가", f"{len(alerts)}", "건", None),
                           ("충족", "0", "건", None),
                           ("전역 알림", "OFF" if settings.get("enabled") is False else "ON",
                            "", None)],
                    now=now, tone="info")
            except Exception as _ce:
                print(f"[alerts] 테스트 카드 예외({_ce}) — 텍스트 폴백")
            kakao.send_card(access_token, "[테스트] 종목 알림 경로 확인", _test_msg,
                            png=_kpng, uuids=uuids, kind="종목 알림 테스트",
                            buttons=[("투자현황", PORTFOLIO_URL)])
            print(f"[alerts] 테스트 발송 — 평가 {len(alerts)}건, 충족 0건 (확인 메시지 발송)")
        except SystemExit as e:
            print(f"::warning title=테스트 발송 실패::{e} — 토큰/발송 문제 추정(docs/KAKAO_SETUP.md 참고)")
        return

    # 발송 통 구성 — MAX_MSGS 초과분은 packed_ids 에서 빠져 미확정으로 남는다(다음 런 재시도).
    # 통 쪼개기는 이제 '확정 대상 산정'에만 쓴다 — 발송은 카드 한 통(기획 v3 I1).
    _packs, packed_ids = _pack_messages(to_send, header)
    sent_syms = {(a.get("market", "KR"), a.get("symbol")) for a, _ in to_send if a["id"] in packed_ids}
    # 확정 대상 = 발송 시도한 종목의 트리거 전부(대표 1줄 + 같은 종목 동시충족 탈락분까지 함께 확정 —
    #   '종목당 1줄' 이력 일관성). 발송 안 된 종목은 확정하지 않아 다음 런에 다시 발송된다.
    to_finalize = [(a, ln) for a, ln in triggered
                   if (a.get("market", "KR"), a.get("symbol")) in sent_syms]

    # 🛡 발송 '전' 시도 카운터만 디스크 확정 → 러너 크래시 시 무한 재발송을 GIVE_UP_TRIES 로 상한.
    #    실제 이력(date/ts/met)은 발송 성공 후 _finalize_alerts 가 확정한다(실패 시 다음 런 재시도).
    if not IS_TEST:
        for a, _ in to_finalize:
            rec = state.get(a["id"]) or {}
            rec["tries"] = int(rec.get("tries", 0)) + 1
            state[a["id"]] = rec
        _write_state(state, alerts, now)

    # 카카오 발송(기획 v3 I1·I3) — 카드 한 통이 본문. 200자 한도 때문에 여러 통으로
    # 쪼개던 텍스트 대신, 발동 줄을 캡션 1줄 + 항목 행(최대 5)에 담아 사진 한 장으로 보낸다.
    # 카드가 합본(대표 + 나머지 종목 타일)이라 통 수를 늘릴 이유가 없다.
    # packs/packed_ids 는 그대로 '이번 런에 확정할 대상' 기준으로 쓴다(도배 상한 유지).
    _klines = _alert_lines(to_send, snaps, state, now, bench=_bench, alerts=alerts)
    _kpng = _alert_card(to_send, snaps, now, shape="square")
    # 행도 구조화 데이터로 만든다 — 발동 줄을 공백으로 쪼개던 종전 방식은 이름이 '첫
    # 공백 토큰'이 되어, 공백을 품은 ETF 이름이 전부 'PLUS'/'TIGER'/'RISE' 로 나갔고
    # 실제 종목명은 값 앞머리에 묻혔다(2026-09-18 리뷰 지적, 등록 알림 10건 전부 해당).
    # 표기는 카카오 규격 창구(kakao.kakao_item) 한 곳에서만 자른다.
    _krows = [r for r in (_other_row(a, snaps.get((a.get("market", "KR"), a.get("symbol"))),
                                     brief=True) for a, _ in to_send[1:6]) if r]
    # 값 표기는 발동 줄과 같은 모양 — "412,000원(+5.1%) 신고가"
    _kitems = [kakao.kakao_item(
        nm, " ".join(x for x in (px + (f"({pct:+.1f}%)" if pct is not None else ""), cond) if x))
        for nm, px, pct, cond in _krows]
    # 사진 탭 = 카드가 크게 그린 그 종목의 네이버 증권, 투자현황은 버튼(2026-09-22).
    # 카카오 버튼은 최대 2개라 [대표 종목, 투자현황] 순 — 앞이 더 자주 눌린다.
    _khnm, _khurl = _alert_hero(to_send, snaps)
    _kbtns = ([(_khnm[:8], _khurl)] if _khurl else []) + [("투자현황", PORTFOLIO_URL)]
    sent, delivered_ids, ok = 0, set(), True
    try:
        kakao.send_card(access_token, header, _klines[0] if _klines else "",
                        png=_kpng, uuids=uuids, items=_kitems, buttons=_kbtns,
                        kind="종목 알림", link_url=_khurl)
        sent = 1
        delivered_ids.update(packed_ids)
    except (SystemExit, Exception) as e:   # SystemExit(응답오류) + 전송예외(URLError/timeout)
        # 발송 실패는 job 을 죽이지 않는다(매분 실패 메일·커밋 스텝 스킵 방지) — 미확정으로
        # 남겨 다음 런이 재시도한다.
        ok = False
        print(f"::warning title=알림 발송 실패::{e} — 미확정으로 남김(다음 런 재시도)")

    if IS_TEST:
        print(f"[alerts] 테스트 발송 완료 — 충족 {len(triggered)}건 / 발송 {len(to_send)}건 (이력 미갱신)")
        return

    # 발송 결과 확정 — '배달된 통'의 종목(또는 재시도 상한 도달분)만 이력 확정, 실패분은 미확정(다음 런 재시도).
    delivered_syms = {(a.get("market", "KR"), a.get("symbol"))
                      for a, _ in to_send if a["id"] in delivered_ids}
    _finalize_alerts(state, to_finalize, fired_price_ids, now, delivered_syms)
    _write_state(state, alerts, now)
    print(f"[alerts] 발송 {'성공' if ok else '일부 실패'} — 충족 {len(triggered)}건 / {sent}통 발송 / "
          f"확정 대상 {len(to_finalize)}건")


if __name__ == "__main__":
    import sys
    # --confirm-push: 같은 잡에서 send_push.py 뒤에 — 푸시로만 나간 새 화면 조건을 확정한다.
    if "--confirm-push" in sys.argv[1:]:
        confirm_push()
    else:
        main()
