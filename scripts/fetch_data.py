"""
매 시간 실행되어 금융 시장 데이터를 수집하고 data.json을 업데이트합니다.

데이터 소스 우선순위:
- 한국 데이터 (KOSPI, KOSDAQ, 채권지수, 금, 석유) : KRX OpenAPI (공식)
- 해외 지수 (S&P, NASDAQ, 닛케이, 상하이)         : yfinance
- 해외 원자재 (Brent, Silver, Copper)             : yfinance
- 환율 (USD/KRW, EUR, JPY 등)                     : open.er-api.com + yfinance
- 미국 경제 지표 (VIX, HY스프레드 등)              : FRED API (무료)
- 한국 경제 지표 (기준금리 등)                     : ECOS API (한국은행)
- 한국 부동산 지수                                 : R-ONE API (한국부동산원)
- 한국 통계 지표                                   : KOSIS API (국가통계포털)

API 키는 모두 GitHub Secrets 에서 환경변수로 주입됩니다.
"""

import hashlib
import json
import os
import re
import html as _html_mod   # 「html」 은 이 파일 곳곳에서 지역 변수 이름이다
import sys
import threading as _threading
import time as _time
import requests as _requests
import yfinance as yf
from datetime import datetime, timezone, timedelta
from datetime import date as date_cls   # 'date' 는 이 파일 곳곳에서 지역 변수 이름이다
from urllib.parse import quote_plus
from xml.etree import ElementTree as ET
import fetch_climate
import climate_impact
import data_sla
import intl_sources
import net_count
import direct_sources
import naver_kr
import flash_lifecycle
import kostat_flash
import opinet_dubai
import release_schedule
import cnbc_quotes
import fsc_market
import quote_base
import stat_jp
import toss_api
import twelvedata
import us_release_dates
from ahead import Ahead

KST = timezone(timedelta(hours=9))

def _scrub_err(e):
    """예외를 공개 data.json 에 실어도 되는 한 줄로 — URL·쿼리(키가 든다)·시크릿을 지운다.
    ECOS 는 키가 URL '경로'에 들어가므로 쿼리만 떼서는 부족하다."""
    s = f"{type(e).__name__}: {e}"
    s = re.sub(r"https?://\S+", "<url>", s)
    s = re.sub(r"(with url: )\S+", r"\1<path>", s)
    s = re.sub(r"\?\S*", "", s)
    for k in _LOG_SECRETS:
        s = s.replace(k, "***")
    return s[:120]


# 200 인데 내용이 오류인 응답 — 호스트마다 오류를 싣는 칸이 다르다. 「자료 없음」(ECOS INFO-200 · KOSIS 30)은 실패가 아니다.
_CONTENT_ERRORS = {
    "oapi.koreaexim.go.kr": re.compile(rb'"result"\s*:\s*([234])\b'),           # 2 코드 오류 · 3 인증 오류 · 4 일일 한도
    "ecos.bok.or.kr": re.compile(rb'"CODE"\s*:\s*"(ERROR-\d+)"'),
    "kosis.kr": re.compile(rb'"err"\s*:\s*"(?!30")(\d+)"'),
    "apis.data.go.kr": re.compile(rb"<returnReasonCode>\s*(\d+)\s*</returnReasonCode>"),
}


def _content_error(host, r):
    pat = _CONTENT_ERRORS.get(host)
    body = getattr(r, "content", None) if pat else None
    m = pat.search(body[:800]) if isinstance(body, bytes) else None
    return f"응답 내용 오류 {m.group(1).decode('ascii', 'replace')}" if m else None


class _HostBreaker:
    """호스트별 서킷브레이커 — 이 모듈의 requests.* 호출만 감싼다(라이브러리 전역 패치 아님).

    왜: 한국 공공 API(ECOS·KOSIS·R-ONE·data.go.kr)가 한꺼번에 미응답이면 호출마다
    timeout 을 기다려 ECOS 한 구간에서만 37분을 썼고, 풀 런이 70분 timeout 으로 통째
    버려졌다(2026-09-24 CI 실측 3런). 같은 호스트에서 연결 실패가 연속 3회면 그 런의
    나머지 호출은 즉시 실패시킨다 — 각 수집 함수의 기존 except·보존 경로가 그대로 받는다.
    연결 · 읽기 시간초과를 센다(읽기 timeout 도 호출마다 상한까지 기다린다) — 연결 끊김 · HTTP 오류는 빨리 끝나므로 세지 않는다.
    """
    CONNECT_LIMIT = 3   # 순간 끊김으로 FRED(50+ 시리즈) 같은 호스트가 통째 막히지 않게 3회

    def __init__(self):
        self.fails, self.dead = {}, set()
        # 호스트별 이번 런 기록 → diagnostics.sourceStatus. 어느 원천이 며칠째 전부 실패하는지
        # 로그를 뒤지지 않고 data.json 만으로 보이게 한다(EXIM 이전·FRED 400 이 몇 달 묻혀 있었다).
        self.stats = {}
        self.rest = set()                             # 이번 런에 쉬는 보조 출처(_resting_hosts) — 부르지도 세지도 않는다
        self.lock = _threading.RLock()                # 묶음을 동시에 받는다(ahead) — 세는 자리만 잠그고 통신은 잠그지 않는다

    def __getattr__(self, name):                      # exceptions, Session 등은 원본 그대로
        return getattr(_requests, name)

    def _call(self, fn, url, *a, **kw):
        from urllib.parse import urlsplit
        host = urlsplit(str(url)).hostname or ""
        if host in self.rest:
            raise _requests.exceptions.ConnectionError(f"[rest] {host} — 오래 답이 없어 하루 한 번만 묻는다")
        with self.lock:
            st = self._stat(host)
            dead = host in self.dead
            if dead:
                st["fails"] += 1
                st["lastError"] = "breaker: 이번 런 차단(연결 실패 연속)"
        if dead:
            raise _requests.exceptions.ConnectionError(f"[breaker] {host} — 이번 런 차단(연결 실패 연속)")
        try:
            r = fn(url, *a, **kw)
        except Exception as e:
            with self.lock:
                st["fails"] += 1
                st["lastError"] = _scrub_err(e)
                if isinstance(e, _requests.exceptions.Timeout):
                    # 차단은 시간초과(연결 · 읽기)만 센다 — 부를 때마다 상한까지 기다리는 상태. RemoteDisconnected·reset 은
                    # R-ONE·EXIM 이 평소에도 내고 재시도로 살아나는 오류라 세면 멀쩡한 호스트를 끊는다.
                    n = self.fails[host] = self.fails.get(host, 0) + 1
                    if n >= self.CONNECT_LIMIT and host not in self.dead:
                        self.dead.add(host)
                        log(f"[breaker] {host} 시간초과 {n}회 연속 — 이번 런 남은 호출 건너뜀")
            raise
        # 응답 객체는 그대로 돌려주지만 4xx·5xx 는 실패로 센다 — KRX 401·FRED 400 은 예외 없이
        # 응답으로 오므로, 예외만 세면 '매 런 전부 거부'가 성공처럼 보인다.
        code = getattr(r, "status_code", 200)
        bad = f"HTTP {code}" if code >= 400 else _content_error(host, r)
        with self.lock:
            self.fails[host] = 0
            if bad:
                st["fails"] += 1
                st["lastError"] = bad
            else:
                st["lastOkAt"] = datetime.now(KST).isoformat(timespec="seconds")
        return r

    def status_snapshot(self):
        with self.lock:
            return {h: dict(st) for h, st in self.stats.items()}

    def dead_snapshot(self):
        with self.lock:                               # 마감을 넘긴 묶음이 아직 돌고 있을 수 있다
            return sorted(self.dead)

    def _stat(self, host):
        """호스트 한 칸을 열고 이번 호출을 센다."""
        st = self.stats.setdefault(host, {"calls": 0, "fails": 0, "lastError": None, "lastOkAt": None})
        st["calls"] += 1
        st["lastCallAt"] = datetime.now(KST).isoformat(timespec="seconds")
        return st

    def note(self, host, ok, err=None, again=False):
        """이 모듈의 requests.* 를 거치지 않는 호출(yfinance · urllib)을 자료원 집계에 센다(2026-12-04 점검 2단계).
        again=True = 이미 센 호출이 뒤늦게 실패(본문 읽기) — 호출 수는 늘리지 않는다."""
        with self.lock:
            st = self.stats.get(host) if again else None
            st = st or self._stat(host)
            if ok:
                st["lastOkAt"] = datetime.now(KST).isoformat(timespec="seconds")
            else:
                st["fails"] += 1
                st["lastError"] = _scrub_err(err) if err else "빈 응답"

    def get(self, url, *a, **kw):
        return self._call(_requests.get, url, *a, **kw)

    def post(self, url, *a, **kw):
        return self._call(_requests.post, url, *a, **kw)

    def head(self, url, *a, **kw):
        return self._call(_requests.head, url, *a, **kw)

    def Session(self):
        """세션으로 부르는 곳도 같은 집계 · 차단을 지난다."""
        s = _requests.Session()
        send = s.request
        s.request = lambda method, url, *a, **kw: self._call(lambda u, *x, **y: send(method, u, *x, **y), url, *a, **kw)
        return s


requests = _HostBreaker()
# 하위 모듈의 호출도 같은 창구로 센다 — requests 를 쓰는 모듈은 창구를 갈아 끼우고, urllib 를 쓰는 모듈은 net_count 로 알린다.
net_count.set_sink(requests.note)
stat_jp.requests = twelvedata.requests = release_schedule.requests = requests

# KIS 토큰 보관 파일 — 24시간 재사용(Actions 캐시에는 두지 않는다)
KIS_TOKEN_FILE = os.environ.get("KIS_TOKEN_FILE", ".kis_token_cache.json")

# ──────────────── API 키 (GitHub Secrets → 환경변수) ────────────────
KRX_API_KEY       = os.environ.get("KRX_API_KEY",       "").strip()
FRED_API_KEY      = os.environ.get("FRED_API_KEY",      "").strip()
ECOS_API_KEY      = os.environ.get("ECOS_API_KEY",      "").strip()
# R-ONE (한국부동산원) — 키는 GitHub Secrets(REALESTATE_API_KEY) 로만 주입한다.
# ⚠️ 코드에 기본값(개인 키) 하드코딩 금지: 공개 저장소라 키가 그대로 유출된다.
#    미설정 시 해당 수집은 건너뛰며(각 함수의 `if not REALESTATE_API_KEY` 가드), 기존 data.json 값이 유지된다.
REALESTATE_API_KEY= os.environ.get("REALESTATE_API_KEY","").strip()
KOSIS_API_KEY     = os.environ.get("KOSIS_API_KEY",     "").strip()
# (삭제 2026-09-30) Alpha Vantage — 키가 등록된 적이 없어 값을 낸 적이 없고 data.json 에도 av_* 가
# 없다. FRED·yfinance 와 겹치는 교차검증용이라 되살릴 이유도 없다. AV_FETCH_FULL 환경변수는
# 이름만 남아 '일일 런' 표식으로 계속 쓴다(주별 HPI·PMI 스크래핑·ENSO 게이트).
# 신규: 공공데이터포털 통합 키 (data.go.kr) — 국토부 실거래가, 금융위 시세, KOTRA, KOSIS 등 50+ 서비스
DATA_GO_KR_API_KEY= os.environ.get("DATA_GO_KR_API_KEY","").strip()
# 신규: 한국수출입은행 환율·금리 (KOREAEXIM)
EXIM_API_KEY      = os.environ.get("EXIM_API_KEY",      "").strip()
# 신규: 한국투자증권 KIS Developers API — Secrets 에 등록된 키만 사용 (하드코딩 금지)
# 잦은 토큰 발급으로 인한 카카오톡 알람 + 한투 측 이용 제한을 막기 위해 KIS_ENABLED=1
# 로 명시 설정된 경우에만 KIS API 를 호출. 기본은 비활성화 (Naver/pykrx 폴백 사용).
KIS_APP_KEY       = os.environ.get("KIS_APP_KEY",       "").strip()
KIS_APP_SECRET    = os.environ.get("KIS_APP_SECRET",    "").strip()
KIS_ENABLED       = os.environ.get("KIS_ENABLED",       "0").strip() in ("1", "true", "True", "yes")
# 네이버 검색 OpenAPI (developers.naver.com) — 뉴스 검색에 사용 (선택)
NAVER_CLIENT_ID   = os.environ.get("NAVER_CLIENT_ID",   "").strip()
NAVER_CLIENT_SECRET= os.environ.get("NAVER_CLIENT_SECRET","").strip()
# OpenDART(금융감독원 전자공시) — 배당·실적 일정(corpEvents). fetch_fundamentals.py 와 같은 시크릿.
OPENDART_API_KEY  = os.environ.get("OPENDART_API_KEY",  "").strip()

# KRX Open API 는 인증키를 헤더(AUTH_KEY)로 받는다 — https 로만 부른다. http 로 부르면 KRX 가 https 로 302 를 돌려주지만
# 첫 요청에 이미 키가 평문으로 실린다(2026-12-12 점검: CI 로그의 port=80).
KRX_BASE     = "https://data-dbg.krx.co.kr/svc/apis"
KIS_BASE     = "https://openapi.koreainvestment.com:9443"
FRED_BASE    = "https://api.stlouisfed.org/fred"
ECOS_BASE    = "https://ecos.bok.or.kr/api"
# R-ONE 공식 OpenAPI 엔드포인트 (2023~ 신 버전)
RONE_BASE    = "https://www.reb.or.kr/r-one/openapi"
# 구 R-ONE 엔드포인트 (legacy, 일부 시리즈만 응답)
# RONE_BASE_LEGACY(openapi.reb.or.kr) 는 2026-11-04 지웠다 — 연결 실패만 남았다
# R-ONE 표준 지역분류 코드: 전국=500001 (500002 수도권, 500003 지방권, 500008 서울 …).
# SttsApiTblData 는 날짜범위를 무시하고 모든 지역을 오래된 순으로 반환하므로, 전국 최신값을
# 얻으려면 반드시 CLS_ID=500001 로 지역을 한정해야 한다 (GHA 프로브로 확인).
RONE_NATIONWIDE_CLS = "500001"
# KOSIS 는 주소가 둘이다 — 자료 조회는 통계표선택 방식(KOSIS_PARAM_BASE), statisticsData.do 는
# 통계설명(getMeta)·자료등록(userStatsId 필수) 전용이라 자료 조회에 쓰면 안 된다(2026-10-01).
KOSIS_BASE   = "https://kosis.kr/openapi/statisticsData.do"
KOSIS_PARAM_BASE = "https://kosis.kr/openapi/Param/statisticsParameterData.do"
DATA_GO_KR_BASE = "https://apis.data.go.kr"
# 수출입은행 OpenAPI 는 oapi 하위 도메인으로 이전했다 — 옛 www 주소는 2026-04-30 종료.
EXIM_BASE       = "https://oapi.koreaexim.go.kr/site/program/financial/exchangeJSON"
BOE_IADB_BASE     = "https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp"

# (삭제) FALLBACK 상수표 — 소스가 전부 실패하면 USDKRW 1490·KOSPI 7600 같은 옛 숫자를
# change 0.0 과 함께 주입했다. 화면은 이것을 실제 값과 구별할 수 없었다(2026-09-24 감사 F11).
# 이제는 직전 빌드 값을 '낡음(stale)' 표시와 함께 되살리고, 그것도 없으면 비운다.
def _prev_spot(prev, group, name):
    """직전 data.json 의 현재가를 되살린다 — 등락률은 오늘 것이 아니므로 None, stale=True."""
    v = ((prev or {}).get(group) or {}).get(name)
    if not isinstance(v, dict) or (v.get("price") is None and v.get("rate") is None):
        return None
    # 나이 상한 — 보존이 매 런 이어지면 몇 주 된 값도 되살아난다. 처음 보존된 날을 적고
    # 4일(주말+연휴 여유)을 넘기면 비운다(화면은 '—', 판정표엔 흔적이 남는다).
    today = datetime.now(KST).strftime("%Y-%m-%d")
    since = v.get("staleSince") if v.get("stale") else today
    if since and (datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(since, "%Y-%m-%d")).days > 4:
        return None
    out = dict(v)
    out["change"] = None
    for k in ("base", "baseDate"):          # 등락을 비웠으니 그 근거도 잇지 않는다
        out.pop(k, None)
    out["stale"] = True
    out["staleSince"] = since
    return out


# 로그 레다크션 대상 시크릿 — ECOS 처럼 키가 URL '경로'에 들어가는 API 는 예외 메시지
# (requests 가 URL 전체를 포함)로 키 원문이 공개 Actions 로그에 유출될 수 있다.
# GitHub 의 Secrets 자동 마스킹에만 의존하지 않고 출력 직전에 직접 치환한다.
# 8자 미만은 제외 — 짧은 문자열은 일반 로그 본문과 우연히 겹쳐 오탐(과다 마스킹) 위험.
_LOG_SECRETS = tuple(
    k for k in (
        KRX_API_KEY, FRED_API_KEY, ECOS_API_KEY, REALESTATE_API_KEY,
        KOSIS_API_KEY, DATA_GO_KR_API_KEY, EXIM_API_KEY,
        KIS_APP_KEY, KIS_APP_SECRET, NAVER_CLIENT_ID, NAVER_CLIENT_SECRET, OPENDART_API_KEY,
        os.environ.get("KRX_PW", "").strip(),
    )
    if k and len(k) >= 8
)


def log(msg):
    # 시크릿 일괄 마스킹 — 마스킹 실패가 로깅 자체를 막으면 안 되므로 방어적으로 처리
    try:
        s = str(msg)
        for k in _LOG_SECRETS:
            if k in s:
                s = s.replace(k, "***")
        msg = s
    except Exception:
        pass
    print(msg, file=sys.stderr)


def _parse_num(s):
    if s is None:
        return None
    try:
        return float(str(s).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


# ============================================================
# KRX OpenAPI 호출 헬퍼
# ============================================================
# 401 을 받은 엔드포인트는 이번 런에 다시 부르지 않는다(가드가 없으면 날짜 되짚기까지 런마다 25콜을 버렸다).
# 엔드포인트별이다 — 이용신청은 서비스마다 따로 승인되므로, 한 곳(예: 승인 전 /sto/ 일별매매)의 401 이
# 승인된 지수·금·유가·ETF 까지 막으면 안 된다. 종전엔 첫 401 하나로 그 런의 KRX 호출을 전부 끊었다.
_KRX_DENIED = set()
# 같은 런 안의 (엔드포인트, 날짜) 응답 — A19 등락 종목 수·업종이 등락상위·지수 폴백과 같은 표를 다시 부르지 않게.
# 빈 응답(아직 안 나온 날짜)도 담는다. 예외·401 은 담지 않는다.
_KRX_ROWS = {}
# 연결 · 읽기 시간 상한(초). 연결은 짧게 — 받는 호스트라면 1초 안에 붙는다.
KRX_TIMEOUT = (6, 20)
# 호스트가 응답을 못 하는 실패(읽기 시간초과 · 연결 오류 · 403 · 429 · 5xx)가 이만큼 이어지면 그 런의 남은 KRX 호출을 건너뛴다.
# _HostBreaker 는 연결 시간초과만 센다 — 12-12 KRX 장애(403 · 읽기 시간초과)엔 한 번도 끊지 않아 같은 표를 호출 지점마다
# 20초씩 다시 기다렸고(읽기 시간초과 61회) 풀 런이 5분에서 24~31분이 됐다. 성공 한 번이면 다시 0 부터 센다.
KRX_TROUBLE_LIMIT = 3
# 같은 런의 실패 기억 — 실패한 (엔드포인트, 날짜)는 이 런에 다시 부르지 않는다(금 시세는 이름을 바꿔 같은 표를 두 번 읽는다).
# 런 캐시(_KRX_ROWS)와 수명을 같이한다: 캐시가 새 dict 로 바뀌면(시험마다 새로 끼운다) 실패 기억도 새로 시작한다.
_KRX_FAIL = {"of": None, "keys": set(), "streak": 0, "cut": None}


def _krx_fail_state():
    if _KRX_FAIL["of"] is not _KRX_ROWS:
        _KRX_FAIL.update(of=_KRX_ROWS, keys=set(), streak=0, cut=None)
    return _KRX_FAIL


def _krx_trouble(st, key, why):
    st["keys"].add(key)
    st["streak"] += 1
    if st["streak"] >= KRX_TROUBLE_LIMIT and not st["cut"]:
        st["cut"] = f"{why} 등 {st['streak']}회 연속"
        log(f"[KRX] 응답 없음 {st['cut']} — 이번 런 남은 KRX 호출 건너뜀")


def _krx_api(endpoint, bas_dd):
    """KRX OpenAPI 한 표의 한 날. 받은 답(휴장의 빈 답 포함)만 런 캐시에 담는다."""
    key = (endpoint, bas_dd)
    if key in _KRX_ROWS:
        return _KRX_ROWS[key]
    if not KRX_API_KEY or endpoint in _KRX_DENIED or KRX_API_OFF or datetime.now(KST).date() > KRX_API_END:
        return None
    st = _krx_fail_state()
    if st["cut"] or key in st["keys"]:
        return None
    try:
        r = requests.get(
            f"{KRX_BASE}{endpoint}",
            params={"basDd": bas_dd},
            headers={"AUTH_KEY": KRX_API_KEY},
            timeout=KRX_TIMEOUT,
        )
        if r.status_code == 401:
            _KRX_DENIED.add(endpoint)
            log(f"[KRX] {endpoint} 인증 거부(401) — 이번 런 이 엔드포인트 호출 중단(서비스 이용신청 승인 필요)")
            return None
        if r.status_code in (403, 429) or r.status_code >= 500:
            log(f"[KRX] {endpoint} {bas_dd}: HTTP {r.status_code}")
            _krx_trouble(st, key, f"HTTP {r.status_code}")
            return None
        r.raise_for_status()
        data = r.json()
        rows = data.get("OutBlock_1") or data.get("OutBlock") or []
        # 결과 칸(OutBlock)이 있는 응답만 담는다 — 200 이라도 칸이 없으면(한도·점검 같은 오류 JSON) 휴장일과 다르다.
        # 종전엔 그것도 '빈 날'로 담겨, 52주 되짚기가 그날을 휴장으로 영구 기록했다(2026-10-02 리뷰).
        if isinstance(data, dict) and ("OutBlock_1" in data or "OutBlock" in data):
            _KRX_ROWS[key] = rows or None
            st["streak"] = 0
        elif not rows:
            st["keys"].add(key)
            log(f"[KRX] {endpoint} {bas_dd}: 결과 칸 없는 응답 — 키={list(data)[:5] if isinstance(data, dict) else type(data).__name__}")
        return rows if rows else None
    except Exception as e:
        log(f"[KRX] {endpoint} 오류: {e}")
        if isinstance(e, (_requests.exceptions.Timeout, _requests.exceptions.ConnectionError)):
            _krx_trouble(st, key, type(e).__name__)
        else:
            st["keys"].add(key)                 # 형식 오류(404 · JSON) — 같은 날을 다시 물어도 같다. 호스트 장애로는 세지 않는다
        return None


# ── KRX OpenAPI 뒤를 잇는 금융위 시세정보(2026-12, 기획 결정 1) ─────────────────────────────
# KRX 가 답하지 못하면(종료 · 거부 · 장애) 같은 날을 금융위에 묻는다. 행 모양이 같아 소비처는 원천을 모른다 — 원천 이름은 _kr_src 로.
KRX_API_OFF = os.environ.get("KRX_API_OFF", "").strip() == "1"      # 종료 대비 시험 — 켜면 오늘부터 금융위 길만으로 모은다
KRX_API_END = date_cls(2027, 1, 29)       # KRX OpenAPI 마지막 날(2026-12-14 공지) — 뒤로는 부르지 않는다
_FSC = {"of": None, "denied": set(), "keys": set(), "streak": 0, "cut": None, "src": set(), "admin": None, "last": {}, "waits": 0}
# 포털은 한 곳에서 10초 남짓 잇달아 물으면 20초쯤 답 없이 끊는다(2026-12-28 실측 — 2초 뒤 다시 물으면 또 끊긴다).
# 묻는 차례가 늘 주식 세 쪽 다음 지수라, 그냥 두면 지수 표만 런마다 같은 자리에서 실패해 업종 등락과 VKOSPI 가 멈춘다.
FSC_RETRY_WAIT = 15      # 끊기면 이만큼 쉬고 다시 묻는다(초)
FSC_RETRY_MAX = 8        # 한 런에 쉬는 횟수 상한(2분) — 포털 장애 때 런이 길어지지 않게


def _fsc_state():
    if _FSC["of"] is not _KRX_ROWS:       # 수명은 런 캐시와 같다(_krx_fail_state 와 같은 규칙)
        _FSC.update(of=_KRX_ROWS, denied=set(), keys=set(), streak=0, cut=None, src=set(), admin=None, last={}, waits=0)
    return _FSC


def _fsc_get(url, params):
    """끊기거나 답이 늦으면 쉬었다 두 번까지 다시 묻는다. 연결 시간초과는 포털이 통째로 안 되는 때라 바로 넘긴다."""
    st = _fsc_state()
    for _ in range(2):
        try:
            return _data_go_kr_get(url, params, timeout=KRX_TIMEOUT)
        # 읽기 시간초과도 같은 끊김이다 — 포털이 끊는 때(20초쯤)와 우리가 기다리는 시간(20초)이 비슷해 어느 쪽이 먼저일지 모른다.
        # 다시 묻지 않으면 그날 표를 건너뛰고 하루 이틀 앞 표를 쓰게 된다(2026-12-28 실측, 세 번 가운데 한 번).
        except (_requests.exceptions.ConnectionError, _requests.exceptions.ReadTimeout) as e:
            if isinstance(e, _requests.exceptions.ConnectTimeout) or st["waits"] >= FSC_RETRY_MAX:
                raise
            st["waits"] += 1
            _time.sleep(FSC_RETRY_WAIT)
    return _data_go_kr_get(url, params, timeout=KRX_TIMEOUT)


def _fsc_admin_names(st):
    """관리종목 이름(KIND 공개 목록) — 금융위 주식 표에는 소속부가 없다. 못 읽으면 빈 집합(런에 한 번만 묻는다)."""
    if st["admin"] is None:
        import kind_notices
        try:
            st["admin"] = kind_notices.admin_names()
        except Exception as e:
            log(f"[KIND] 관리종목 목록을 못 읽음({e}) — 이번 런 순위에서 관리종목을 가려내지 못한다")
            st["admin"] = frozenset()
    return st["admin"]


def _fsc_rows(endpoint, bas_dd):
    """금융위의 그날 표를 KRX 행 모양으로. 못 받거나 아직 안 올라왔으면 None, 휴장으로 확인된 날은 런 캐시에 빈 답으로 담는다."""
    st, key = _fsc_state(), (endpoint, bas_dd)
    table = fsc_market.TABLES.get(endpoint)
    if not DATA_GO_KR_API_KEY or not table or st["cut"] or table[0] in st["denied"] or key in st["keys"]:
        return None
    try:
        raw = fsc_market.fetch_day(table[0], bas_dd, _fsc_get)
        st["streak"] = 0
    except Exception as e:
        st["keys"].add(key)
        if getattr(e, "denied", False):
            st["denied"].add(table[0])
            log(f"[금융위] {table[0]} 거부({e}) — 공공데이터포털 활용신청 확인 필요, 이번 런 이 표 호출 중단")
        else:
            st["streak"] += 1
            log(f"[금융위] {endpoint} {bas_dd}: {type(e).__name__} {str(e)[:80] if isinstance(e, fsc_market.FscError) else ''}")
            if st["streak"] >= KRX_TROUBLE_LIMIT:
                st["cut"] = f"실패 {st['streak']}회 연속"
        return None
    rows = fsc_market.to_krx(endpoint, raw)
    # 한 응답에 두 시장이 같이 온다 — 짝 표도 채워 다시 부르지 않는다
    for ep, t in fsc_market.TABLES.items():
        if ep != endpoint and KRX_API_KEY and ep not in _KRX_DENIED and not _krx_fail_state()["cut"]:
            continue                      # 짝 표는 KRX 가 아직 답할 수 있으면 KRX 에 먼저 묻게 둔다
        if raw and t[0] == table[0] and (ep, bas_dd) not in _KRX_ROWS:
            got = rows if ep == endpoint else fsc_market.to_krx(ep, raw)
            if not got:
                continue
            if ep.startswith("/sto/"):
                admin = _fsc_admin_names(st)
                for x in got:
                    if str(x.get("ISU_NM") or "").strip() in admin:
                        x["SECT_TP_NM"] = "관리종목"
            _KRX_ROWS[(ep, bas_dd)] = got
            st["src"].add((ep, bas_dd))
    if rows:
        return rows
    st["keys"].add(key)
    if not raw:
        st["keys"].update((ep, bas_dd) for ep, t in fsc_market.TABLES.items() if t[0] == table[0])      # 짝 표도 같은 날은 빈다
        import market_dates
        d = datetime.strptime(bas_dd, "%Y%m%d").date()
        if not market_dates.is_open_day("KR", d) or (datetime.now(KST).date() - d).days > fsc_market.SETTLE_DAYS:
            for ep, t in fsc_market.TABLES.items():
                if t[0] == table[0]:
                    _KRX_ROWS.setdefault((ep, bas_dd), None)      # 휴장 — 52주 되짚기가 그날을 다시 묻지 않게
    return None


def fetch_krx(endpoint, bas_dd):
    """KRX 일별 표의 한 날 → KRX 칸 이름의 행. KRX OpenAPI 가 먼저, 답이 없으면 금융위 시세정보."""
    rows = _krx_api(endpoint, bas_dd)
    if rows or (endpoint, bas_dd) in _KRX_ROWS:
        return rows
    return _fsc_rows(endpoint, bas_dd)


def _kr_daily_ready():
    """국내 일별 확정치를 받을 원천이 하나라도 있나."""
    return bool(KRX_API_KEY or DATA_GO_KR_API_KEY)


def _kr_table_dead(endpoint):
    """이 런에서 두 원천 모두 이 표를 줄 수 없나(KRX 거부 + 금융위 키 없음 · 거부)."""
    return endpoint in _KRX_DENIED and (not DATA_GO_KR_API_KEY or fsc_market.TABLES[endpoint][0] in _fsc_state()["denied"])


def _kr_src(endpoint, day):
    """그 표 그날 행의 원천 이름(출처 표시)."""
    hit = (endpoint, str(day or "").replace("-", "")) in _fsc_state()["src"]
    return fsc_market.SOURCE if hit else "KRX OpenAPI"


def _kr_label(*endpoints):
    """이번 런이 그 표들에서 마지막으로 받은 행의 원천 이름 — 둘이면 이어 적는다(금융위는 출처 표시 조건)."""
    last = _fsc_state()["last"]
    return " + ".join(dict.fromkeys(_kr_src(ep, last[ep]) for ep in endpoints if ep in last)) or "KRX OpenAPI"


_KR_FLOOR = {}           # 표 → 직전 빌드가 이미 실은 기준일. fetch_krx_latest 는 이보다 옛 날을 주지 않는다


def _kr_floor_set(prev, today=None):
    """직전 빌드의 기준일을 바닥으로 — 금융위는 KRX 보다 하루 늦어, KRX 가 막힌 날 오전에 하루 앞 값이 새 값을 덮을 수 있다.

    바닥에 걸리면 받지 못한 것과 같아 소비처가 직전 값을 보존한다. 오늘보다 뒤인 날짜는 믿지 않는다."""
    prev, today = prev or {}, (today or datetime.now(KST).date()).isoformat()
    at = lambda node: str((node or {}).get("as_of") or "")[:10] if isinstance(node, dict) else ""
    mb, vk = prev.get("marketBreadth") or {}, (prev.get("sentiment") or {}).get("vkospi")
    from_table = isinstance(vk, dict) and str(vk.get("source") or "").startswith(("KRX OpenAPI", fsc_market.SOURCE))
    days = {"/sto/stk_bydd_trd": at(mb.get("kospi")), "/sto/ksq_bydd_trd": at(mb.get("kosdaq")),
            "/idx/kospi_dd_trd": at(prev.get("sectorMoves")), "/idx/drvprod_dd_trd": at(vk) if from_table else "",
            "/gen/gold_bydd_trd": at((prev.get("commodities") or {}).get("GoldKRW"))}
    _KR_FLOOR.clear()
    _KR_FLOOR.update({k: v for k, v in days.items() if re.fullmatch(r"\d{4}-\d\d-\d\d", v) and v <= today})


FSC_CHECK_BACK = 3       # 금융위는 다음 영업일 13시 뒤에 올라온다 — 달력 3일 앞부터 거슬러 맞댄다


def _fsc_check(prev, now=None):
    """KRX 와 금융위의 같은 날 표를 맞대 본 기록(하루 한 번, 일일 런) → diagnostics.fscCheck. 화면 값은 바꾸지 않는다.

    KRX 종료 전에 칸 뜻 · 이름이 같은지 확인하는 근거이고, 활용신청이 안 된 표는 여기서 「거부」로 드러난다."""
    now = now or datetime.now(KST)
    old = ((prev or {}).get("diagnostics") or {}).get("fscCheck")
    if not DATA_GO_KR_API_KEY or (isinstance(old, dict) and str(old.get("at") or "")[:10] == now.date().isoformat()
                                  and not old.get("denied") and not old.get("pending")):
        return old
    out, d = {"at": now.isoformat(timespec="seconds"), "tables": {}, "denied": []}, now.date() - timedelta(days=FSC_CHECK_BACK)
    import market_dates
    while not market_dates.is_open_day("KR", d):
        d -= timedelta(days=1)
    dd, raw = d.strftime("%Y%m%d"), {}
    out["day"] = d.isoformat()
    for ep, (path, *_rest) in fsc_market.TABLES.items():
        if path not in raw:
            try:
                raw[path] = fsc_market.fetch_day(path, dd, _fsc_get)
            except Exception as e:
                raw[path] = e
        if isinstance(raw[path], Exception):
            e = raw[path]
            out["tables"][ep] = {"error": str(e)[:80] if isinstance(e, fsc_market.FscError) else type(e).__name__}
            if getattr(e, "denied", False) and path not in out["denied"]:
                out["denied"].append(path)
            continue
        if not raw[path]:
            out["pending"] = True             # 다음 영업일 13시 전 — 이날은 아직 안 올라왔다. 다음 일일 런이 다시 맞댄다
            out["tables"][ep] = {"error": "아직 안 올라옴"}
            continue
        got, krx = fsc_market.to_krx(ep, raw[path]), _krx_api(ep, dd)
        out["tables"][ep] = fsc_market.compare(ep, krx, got) if krx else {"krx": None, "fsc": len(got)}
    log(f"[금융위] 대조 {out['day']}: {json.dumps(out['tables'], ensure_ascii=False)[:600]}")
    return out


def fetch_krx_latest(endpoint, max_lookback=7):
    for offset in range(0, max_lookback):
        dt = datetime.now(KST) - timedelta(days=offset)
        if dt.weekday() >= 5:
            continue
        day = dt.strftime("%Y-%m-%d")
        if day < _KR_FLOOR.get(endpoint, ""):
            break
        rows = fetch_krx(endpoint, dt.strftime("%Y%m%d"))
        if rows:
            _fsc_state()["last"][endpoint] = day
            return rows, day
    return None, None


def krx_index(endpoint, name_match):
    rows, basd = fetch_krx_latest(endpoint)
    if not rows:
        return None
    name = lambda row: (row.get("IDX_NM") or row.get("IDX_CLSS") or "").strip()
    exact = [x for x in rows if name(x) == name_match]      # 똑같은 이름이 있으면 그 행만 — 「코스피 200」을 코스피로 읽지 않는다
    for row in exact or rows:
        if name_match in name(row):
            price = _parse_num(row.get("CLSPRC_IDX"))
            chg_pct = _parse_num(row.get("FLUC_RT"))
            if price and price > 0 and chg_pct is not None:
                return {
                    "price": round(price, 2),
                    "change": round(chg_pct, 2),
                    "as_of": basd,
                }
    log(f"[KRX] {endpoint}: '{name_match}' 매칭 행 없음 (총 {len(rows)}개 행)")
    return None


def krx_commodity(endpoint, isu_match):
    rows, basd = fetch_krx_latest(endpoint)
    if not rows:
        return None
    matched = None
    for row in rows:
        nm = (row.get("ISU_NM") or row.get("ISU_CD") or "").strip()
        if isu_match == nm:
            matched = row
            break
    if not matched:
        for row in rows:
            nm = (row.get("ISU_NM") or row.get("ISU_CD") or "").strip()
            if isu_match in nm:
                matched = row
                break
    if not matched:
        return None
    price = _parse_num(matched.get("TDD_CLSPRC")) or _parse_num(matched.get("CLSPRC"))
    chg_pct = _parse_num(matched.get("FLUC_RT"))
    if not price or price <= 0:
        return None
    return {
        "price": round(price, 2),
        "change": round(chg_pct, 2) if chg_pct is not None else None,      # 석유는 원천에 등락이 없다 — 0 을 지어내지 않는다
        "as_of": basd,
        "source": _kr_src(endpoint, basd),
    }


def _krx_gold_oil(data, prev, krx_available):
    """KRX 금(원/g) · 휘발유(원/L) → data.commodities.GoldKRW · OilKR.

    금은 KRX 한 곳에서만 받는다. 종전엔 KRX 가 막히면 키를 아예 쓰지 않아, 다음 풀 런이 KRX 를 받을 때까지 원자재 화면의
    금(KRX) 칸과 금 국내외 가격차가 통째로 빠졌다(2026-12-12 KST 10~15시, 403 · 읽기 시간초과). 이제 다른 현재가와 같은 규칙으로
    직전 값을 잇는다 — _prev_spot(4일 상한, change None · stale · staleSince) + preserved · preservedAt. 기준일(as_of)과 원천
    시각(srcAt)은 그대로 둔다: 금은 전일 확정치라 묶음이 그 날짜로 나이를 재고(daily), 지어낸 새 날짜로 신선해 보이면 안 된다.
    휘발유(OilKR)는 읽는 곳이 없어 잇지 않는다(판정표 기대 목록에도 넣지 않는다 — 넣으면 상시 실종 경고).
    """
    gold = None
    live = ((prev or {}).get("commodities") or {}).get("GoldKRW") or {}
    if live.get("src") != naver_kr.SRC or live.get("stale"):
        live = None
    if krx_available:
        gold = krx_commodity("/gen/gold_bydd_trd", "금 99.99_1Kg")
        if not gold:
            gold = krx_commodity("/gen/gold_bydd_trd", "금")
        oil = krx_commodity("/gen/oil_bydd_trd", "휘발유")
        if oil:
            data["commodities"]["OilKR"] = {
                "price": oil["price"], "change": oil["change"], "as_of": oil.get("as_of")
            }
            log(f"[KRX] 휘발유(원/L): {oil['price']} ({oil['change']}%)")
    if live and gold and str(live.get("as_of")) > str(gold.get("as_of") or ""):
        data["commodities"]["GoldKRW"] = dict(live)      # 경량 런이 받은 더 새 거래일 값 — 그날 확정치가 오면 아래로 간다
        log(f"[KRX] Gold(KRW/g): 네이버 {live['as_of']} 값 유지(거래소 {gold.get('as_of')})")
        return
    if gold:
        # as_of = KRX 기준일(전일 확정치) — 버리면 화면 묶음이 장중 '실시간'으로 오판한다(2026-10-01)
        data["commodities"]["GoldKRW"] = {
            "price": gold["price"], "change": gold["change"], "as_of": gold.get("as_of")
        }
        if gold.get("as_of"):       # 원천 시각 = KRX 금시장 마감(15:30) — 전일 확정치(점검 판 3 6단계, 원천 시각 없는 잎 해소)
            data["commodities"]["GoldKRW"]["srcAt"] = f"{str(gold['as_of'])[:10]}T15:30:00+09:00"
        log(f"[KRX] Gold(KRW/g): {gold['price']} ({gold['change']}%) — {gold.get('source')}")
        return
    fb = _prev_spot(prev, "commodities", "GoldKRW")
    if fb:
        # preservedAt = 처음 못 받은 시각 — 이어진 보존이면 직전 것을 유지한다(_mark_preserved 와 같은 규칙)
        fb["preservedAt"] = ((fb.get("preserved") is True and fb.get("preservedAt"))
                             or datetime.now(KST).isoformat(timespec="seconds"))
        fb["preserved"] = True
        data["commodities"]["GoldKRW"] = fb
    log("[KRX] Gold(KRW/g): 수집 실패 — " + (f"직전 값 보존(기준일 {fb.get('as_of')}, {fb['staleSince']}부터)"
                                         if fb else "직전 값도 없거나 4일 넘음, 생략"))


# ============================================================
# pykrx — KRX 정보데이터시스템 (data.krx.co.kr) 직접 호출 무인증 라이브러리
# ============================================================
# 한국거래소 공식 KRX OpenAPI(data-dbg.krx.co.kr)는 FLUC_RT 가 0 으로 오는 garbage
# 케이스가 있어 등락률 랭킹이 무력화. pykrx 는 일반 공시 페이지(data.krx.co.kr)를
# 직접 호출하므로 GHA 러너 IP 차단도 없고 데이터 품질이 더 안정적.
# 키 없음 = 누구나 호출 가능 = 카카오톡 알람 없음.
# ImportError 외 예외도 잡는다 — pykrx 1.2.x 는 KRX_ID/KRX_PW 가 있으면 import 시점에
# KRX 로그인을 시도하는데, KRX 서버가 점검/차단으로 HTML 을 반환하면 JSONDecodeError 가
# import 문 자체에서 터진다. 그 경우 KRX 섹션만 skip 하고 나머지 수집은 계속한다.
# KRX 로그인 응답 기록 — pykrx 는 실패하면 「자격 증명을 확인하세요」만 찍고 KRX 가 준 오류 코드·문구를 버린다
# (2026-11-04: 브라우저 로그인은 되는데 CI 만 실패, 원인 불명). import 동안만 로그인 POST 응답을 엿봐 코드·문구를 남긴다.
# 아이디·비밀번호는 찍지 않는다(요청 본문은 안 본다).
KRX_LOGIN_TRACE = []


def _krx_login_peek():
    import requests as _rq
    orig = _rq.sessions.Session.post

    def post(self, url, *a, **k):
        r = orig(self, url, *a, **k)
        if str(url).endswith("MDCCOMS001D1.cmd"):
            try:
                j = r.json()
                KRX_LOGIN_TRACE.append((r.status_code, j.get("_error_code"), str(j.get("_error_message") or "")[:120]))
            except Exception:                                      # noqa: BLE001
                KRX_LOGIN_TRACE.append((r.status_code, None, (r.text or "")[:80].replace("\n", " ")))
        return r
    _rq.sessions.Session.post = post
    return lambda: setattr(_rq.sessions.Session, "post", orig)


def _krx_default_timeout(connect=5, read=30):
    """pykrx 는 어떤 요청에도 제한 시간을 주지 않는다 — KRX 가 답을 끊으면 운영체제가 포기할 때까지 약 16분을 섰다
    (2026-12-21 · 12-28 일일 런의 지수 이력, 952 · 953초). 제한 시간 없이 krx.co.kr 로 나가는 요청에만 기본값을 준다."""
    import requests as _rq
    from urllib.parse import urlsplit
    orig = _rq.sessions.Session.request

    def request(self, method, url, *a, **k):
        host = urlsplit(str(url)).hostname or ""
        if len(a) < 7 and k.get("timeout") is None and (host == "krx.co.kr" or host.endswith(".krx.co.kr")):
            k["timeout"] = (connect, read)
        return orig(self, method, url, *a, **k)
    _rq.sessions.Session.request = request
    return lambda: setattr(_rq.sessions.Session, "request", orig)


_krx_default_timeout()
_restore_post = _krx_login_peek()
try:
    from pykrx import stock as _pykrx_stock
    _PYKRX_AVAILABLE = True
except Exception as _pykrx_err:
    print(f"[pykrx] import 실패 — KRX 데이터 skip, 이전 값 유지: {type(_pykrx_err).__name__}: {_pykrx_err}", file=sys.stderr)
    _pykrx_stock = None
    _PYKRX_AVAILABLE = False
finally:
    _restore_post()

# KRX 로그인 가능 여부 — 2026 부터 KRX 정보데이터시스템이 로그인을 요구하기 시작했다.
# pykrx 1.2.x 는 KRX_ID/KRX_PW 환경변수가 있으면 import 시 자동 로그인하며, 없으면
# 익명 접근을 시도하나 KRX 가 거부해 데이터가 비는 경우가 많다(투자자별 순매매가 대표적).
# 워크플로 Secrets(KRX_ID/KRX_PW)에 data.krx.co.kr 무료 계정을 등록하면 정상화된다.
_KRX_LOGIN_AVAILABLE = bool(os.environ.get("KRX_ID", "").strip() and os.environ.get("KRX_PW", "").strip())


def _krx_login_outcome():
    """import 때 로그인 결과를 로그로 남기고, 실패면 이 런의 재시도를 끈다(→ 로그인 상태).

    pykrx 는 세션이 없으면 **조회할 때마다** 환경변수로 다시 로그인한다 — 실패한 계정으로 런마다 5번씩 실패가 쌓였다
    (2026-11-04 실측). 실패를 거듭하면 계정이 잠길 수 있어, 첫 실패 뒤엔 이 프로세스의 KRX_ID/KRX_PW 를 지워 멈춘다."""
    if not (_PYKRX_AVAILABLE and _KRX_LOGIN_AVAILABLE):
        return False
    try:
        from pykrx.website.comm import auth as _krx_auth
        ok = getattr(_krx_auth, "_auth_session", None) is not None
    except Exception:                                              # noqa: BLE001
        ok = bool(KRX_LOGIN_TRACE) and KRX_LOGIN_TRACE[-1][1] == "CD001"
    codes = ", ".join(f"HTTP {s} {c or '-'} {m}".strip() for s, c, m in KRX_LOGIN_TRACE) or "응답 없음"
    if ok:
        log(f"[KRX-login] 로그인 됨 ({codes})")
        return True
    log(f"[KRX-login] 로그인 실패 — KRX 응답: {codes}. 이 런은 재시도하지 않는다(계정 잠금 방지)")
    os.environ.pop("KRX_ID", None)
    os.environ.pop("KRX_PW", None)
    return False


_KRX_LOGGED_IN = _krx_login_outcome()
if _PYKRX_AVAILABLE and not _KRX_LOGIN_AVAILABLE:
    log("[KRX-login] KRX_ID/KRX_PW 미설정 — pykrx 익명 접근 시도(투자자별 순매매 등 일부 데이터가 거부될 수 있음). "
        "data.krx.co.kr 무료 가입 후 Secrets 에 KRX_ID/KRX_PW 등록 권장.")


def _krx_name(fn, ticker):
    """pykrx 종목명 조회 결과를 항상 '스칼라 문자열'로 좁힌다.

    pykrx 의 이름 조회는 내부적으로 `df.loc[ticker, "종목명"]` 이다. ETF/ETN/ELW 를
    concat 한 인덱스에 같은 티커가 두 번 들어오면(= KRX 응답이 깨졌을 때 발생)
    `.loc` 는 스칼라가 아니라 **pandas Series** 를 돌려준다. 그 Series 가 그대로
    movers 리스트에 실리면 마지막 `json.dump(data)` 가
    `TypeError: Object of type Series is not JSON serializable` 로 죽어
    수집 전체(뉴스·지표·시계열 포함)가 버려진다. 여기서 한 번에 막는다.
    """
    try:
        v = fn(ticker)
    except Exception:
        return str(ticker)
    if hasattr(v, "iloc"):          # pandas Series (중복 인덱스) → 첫 값만
        try:
            v = v.iloc[0] if len(v) else ticker
        except Exception:
            return str(ticker)
    if v is None:
        return str(ticker)
    v = str(v).strip()
    return v or str(ticker)


def _last_kr_business_day(max_lookback=14):
    """가장 최근 영업일 찾기 — pykrx 가 데이터를 반환하는 첫 평일."""
    for offset in range(max_lookback):
        dt = datetime.now(KST) - timedelta(days=offset)
        if dt.weekday() >= 5:  # 토(5)/일(6) skip
            continue
        yield dt.strftime("%Y%m%d")


def fetch_pykrx_stock_movers(market="KOSPI", top_n=10):
    """pykrx 로 KOSPI/KOSDAQ 등락률 상위/하위 Top10 조회.

    KRX 정보데이터시스템(data.krx.co.kr)에서 직접 가져와 가장 안정적.
    """
    if not _PYKRX_AVAILABLE:
        return None, None
    market = "KOSDAQ" if market.upper() == "KOSDAQ" else "KOSPI"
    for bd in _last_kr_business_day():
        try:
            df = _pykrx_stock.get_market_price_change(bd, bd, market=market)
            if df is None or df.empty:
                continue
            # df 컬럼: 시가/종가/변동폭/등락률/거래량/거래대금 + index = 종목코드
            # 한글 컬럼 우선, 없으면 영문
            chg_col = "등락률" if "등락률" in df.columns else "Change"
            close_col = "종가" if "종가" in df.columns else "Close"
            vol_col = "거래량" if "거래량" in df.columns else "Volume"
            df = df[df[close_col] > 0].copy()
            if df.empty:
                continue
            # 종목명도 함께 가져오기
            try:
                tickers = list(df.index)
                names = {t: _krx_name(_pykrx_stock.get_market_ticker_name, t) for t in tickers[:200]}
            except Exception:
                names = {}
            parsed = []
            iso_date = f"{bd[:4]}-{bd[4:6]}-{bd[6:8]}"
            for code, row in df.iterrows():
                name = names.get(code) or row.get("종목명") or code
                price = float(row[close_col])
                chg = float(row[chg_col])
                vol = float(row.get(vol_col, 0) or 0)
                parsed.append({
                    "name": str(name), "code": str(code), "price": price,
                    "chg": round(chg, 2), "vol": vol, "as_of": iso_date,
                })
            if not parsed:
                continue
            gainers = sorted(parsed, key=lambda x: x["chg"], reverse=True)[:top_n]
            losers = sorted(parsed, key=lambda x: x["chg"])[:top_n]
            log(f"[pykrx] {market} 영업일={bd} 총={len(parsed)}건 → 상승 Top: "
                f"{gainers[0]['name']} {gainers[0]['chg']:+.2f}% / 하락 Top: "
                f"{losers[0]['name']} {losers[0]['chg']:+.2f}%")
            return gainers, losers
        except Exception as e:
            log(f"[pykrx] {market} {bd} 페치 오류: {e}")
            continue
    log(f"[pykrx] {market} 모든 영업일 시도 실패")
    return None, None


def fetch_pykrx_etf_movers(top_n=10):
    """pykrx 로 ETF 등락률 상위/하위 Top10 조회."""
    if not _PYKRX_AVAILABLE:
        return None, None
    for bd in _last_kr_business_day():
        try:
            # ETF 전체 등락률 — get_etf_ohlcv_by_ticker 가 가장 안정적
            tickers = _pykrx_stock.get_etf_ticker_list(bd)
            if not tickers:
                continue
            parsed = []
            iso_date = f"{bd[:4]}-{bd[4:6]}-{bd[6:8]}"
            # 일괄 조회 — get_etf_ohlcv_by_date (개별 ETF), 또는 get_etf_price_change
            try:
                df = _pykrx_stock.get_etf_price_change_by_ticker(bd, bd)
                if df is None or df.empty:
                    raise ValueError("price_change empty")
                chg_col = "등락률" if "등락률" in df.columns else "Change"
                close_col = "종가" if "종가" in df.columns else "Close"
                vol_col = "거래량" if "거래량" in df.columns else "Volume"
                df = df[df[close_col] > 0].copy()
                # 종목명 매핑
                names = {}
                for t in df.index[:200]:
                    names[t] = _krx_name(_pykrx_stock.get_etf_ticker_name, t)
                for code, row in df.iterrows():
                    parsed.append({
                        "name": str(names.get(code, code)),
                        "code": str(code),
                        "price": float(row[close_col]),
                        "chg": round(float(row[chg_col]), 2),
                        "vol": float(row.get(vol_col, 0) or 0),
                        "as_of": iso_date,
                    })
            except Exception as e:
                log(f"[pykrx] ETF price_change 폴백 → 개별 조회: {e}")
                # 폴백: 개별 ETF OHLCV 로 시계열 변화율 계산
                from_dt = (datetime.strptime(bd, "%Y%m%d") - timedelta(days=10)).strftime("%Y%m%d")
                for t in tickers[:300]:
                    try:
                        d2 = _pykrx_stock.get_etf_ohlcv_by_date(from_dt, bd, t)
                        if d2 is None or len(d2) < 2:
                            continue
                        close = float(d2["NAV"].iloc[-1]) if "NAV" in d2 else float(d2["종가"].iloc[-1])
                        prev = float(d2["NAV"].iloc[-2]) if "NAV" in d2 else float(d2["종가"].iloc[-2])
                        if prev <= 0:
                            continue
                        chg = round((close - prev) / prev * 100, 2)
                        name = _krx_name(_pykrx_stock.get_etf_ticker_name, t)
                        parsed.append({
                            "name": name, "code": str(t), "price": close,
                            "chg": chg, "vol": 0, "as_of": iso_date,
                        })
                    except Exception:
                        continue
            if not parsed:
                continue
            gainers = sorted(parsed, key=lambda x: x["chg"], reverse=True)[:top_n]
            losers = sorted(parsed, key=lambda x: x["chg"])[:top_n]
            log(f"[pykrx-ETF] 영업일={bd} 총={len(parsed)}건 → 상승 Top: "
                f"{gainers[0]['name']} {gainers[0]['chg']:+.2f}% / 하락 Top: "
                f"{losers[0]['name']} {losers[0]['chg']:+.2f}%")
            return gainers, losers
        except Exception as e:
            log(f"[pykrx-ETF] {bd} 페치 오류: {e}")
            continue
    log("[pykrx-ETF] 모든 영업일 시도 실패")
    return None, None


def _fetch_investor_pykrx(lookback_days=400):
    """투자자별(외국인/기관/개인) 일별 순매수 추이 — pykrx 실데이터 (KRX 로그인 시).

    KRX 정보데이터시스템의 '투자자별 거래실적(일별 순매수 거래대금)' 을 **KOSPI 기준**으로
    가져온다. 단위는 억원(1e8 원). **더미/랜덤 데이터는 절대 쓰지 않는다** —
    pykrx 가 없거나 응답이 비면 빈 dict 를 반환하고, 호출자가 Naver 폴백을 시도한다.
    (2026-06 정정: 이전엔 KOSPI+KOSDAQ 합산이라 증권사/네이버의 'KOSPI 투자자별 매매동향'
     수치와 달라 보였음 → 사용자 요청대로 KOSPI 단일 시장 기준으로 통일.)

    Returns: {"daily":[{date, foreign, inst, retail}...], "markets":[...],
              "unit":"억원", "source":..., "lastFetched":...} 또는 {}.
    """
    if not _PYKRX_AVAILABLE:
        log("[투자자] pykrx 미설치 — 투자자별 매매동향 건너뜀")
        return {}
    fn = getattr(_pykrx_stock, "get_market_trading_value_by_date", None)
    if fn is None:
        log("[투자자] pykrx get_market_trading_value_by_date 미지원 — 건너뜀")
        return {}
    now = datetime.now(KST)
    todate = next(iter(_last_kr_business_day()), now.strftime("%Y%m%d"))
    fromdate = (now - timedelta(days=lookback_days)).strftime("%Y%m%d")

    agg = {}            # date -> {foreign, inst, retail} (억원)
    markets_ok = []
    for mkt in ("KOSPI",):   # KOSPI 기준 (KOSDAQ 합산 금지 — 위 docstring 참고)
        try:
            df = fn(fromdate, todate, mkt)
        except Exception as e:
            log(f"[투자자] {mkt} 조회 오류: {e}")
            continue
        if df is None or getattr(df, "empty", True):
            log(f"[투자자] {mkt} 응답 없음/비어있음")
            continue
        cols = [str(c) for c in df.columns]

        def _find_col(*keywords, exclude=()):
            for c in cols:
                if any(k in c for k in keywords) and not any(x in c for x in exclude):
                    return c
            return None
        # KRX 투자자 분류 컬럼: 기관합계 / 기타법인 / 개인 / 외국인합계 / 기타외국인 / 전체
        col_foreign = _find_col("외국인합계") or _find_col("외국인", exclude=("기타외국인",))
        col_inst    = _find_col("기관합계") or _find_col("기관")
        col_retail  = _find_col("개인")
        if not (col_foreign and col_inst and col_retail):
            log(f"[투자자] {mkt} 투자자 컬럼 매칭 실패 — 컬럼={cols}")
            continue

        def _eok(v):
            try:
                return float(v) / 1e8
            except (TypeError, ValueError):
                return 0.0
        n = 0
        for idx, row in df.iterrows():
            try:
                dstr = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else (
                    (lambda s: s[:10] if "-" in s else f"{s[:4]}-{s[4:6]}-{s[6:8]}")(str(idx)))
            except Exception:
                continue
            rec = agg.setdefault(dstr, {"foreign": 0.0, "inst": 0.0, "retail": 0.0})
            rec["foreign"] += _eok(row[col_foreign])
            rec["inst"]    += _eok(row[col_inst])
            rec["retail"]  += _eok(row[col_retail])
            n += 1
        if n:
            markets_ok.append(mkt)
            log(f"[투자자] {mkt} {n}일 수집 (외국인={col_foreign}/기관={col_inst}/개인={col_retail})")

    if not agg or not markets_ok:
        log("[투자자] pykrx 미수집 (KRX 로그인 미설정/응답 없음) — Naver 폴백 시도 예정.")
        return {}
    daily = [{
        "date": d,
        "foreign": round(agg[d]["foreign"], 1),
        "inst":    round(agg[d]["inst"], 1),
        "retail":  round(agg[d]["retail"], 1),
    } for d in sorted(agg.keys())]
    last = daily[-1]
    log(f"[투자자] 완료: {len(daily)}일 ({'+'.join(markets_ok)}) 최근일={last['date']} "
        f"외국인={last['foreign']:+.0f}억 기관={last['inst']:+.0f}억 개인={last['retail']:+.0f}억")
    return {
        "daily": daily,
        "markets": markets_ok,
        "unit": "억원",
        "source": "pykrx KOSPI 투자자별 거래실적 (KRX 정보데이터시스템)",
        "lastFetched": now.isoformat(),
    }


def fetch_naver_investor_trading(lookback_days=400, max_pages=30):
    """투자자별 순매수 — 네이버 금융 무인증 폴백 (KRX 로그인/KIS 키/카카오 알람 불필요).

    finance.naver.com/sise/investorDealTrendDay.naver?bizdate=YYYYMMDD&sosok=01&page=N
    의 '일자별 순매수' 표에서 개인/외국인/기관계 순매수(억원)를 **KOSPI(sosok=01) 기준**으로
    추출한다. 페이지당 10영업일이라 lookback_days 충족까지 page 를 순회한다.
    (2026-06 정정: KOSPI+KOSDAQ 합산 → KOSPI 단일. 합산값이 네이버/증권사 'KOSPI
     투자자별 매매동향'과 달라 보이는 문제의 원인이었음.)
    (이전 경로 sise_index_buyer.naver 는 2026-06 네이버 개편으로 404 삭제 확인 — 교체.)
    HTML 구조 변동에 대비해 표/컬럼을 헤더 키워드로 동적 매핑한다. 단위는 페이지의
    '단위: 억원/백만원' 캡션을 1순위로 읽고, 캡션이 없을 때만 값 크기로 자동 감지한다.
    구조 불일치 시 빈 dict 를 반환(더미 절대 미사용) — CI 로그의 raw 샘플로
    파싱을 점검/보정할 수 있다.
    """
    try:
        from bs4 import BeautifulSoup
    except Exception:
        log("[투자자-Naver] bs4 미설치 — 건너뜀")
        return {}
    import re as _re
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/123.0 Safari/537.36",
        "Referer": "https://finance.naver.com/sise/",
        "Accept-Language": "ko-KR,ko;q=0.9",
    }
    date_re = _re.compile(r"\d{2,4}\.\d{1,2}\.\d{1,2}")
    bizdate = datetime.now(KST).strftime("%Y%m%d")
    # 영업일 기준 페이지 수 — 페이지당 10행(영업일)이므로 약간의 여유를 두고 산출
    need_pages = min(max_pages, (lookback_days * 5 // 7) // 10 + 2)

    def _num(s):
        s = (s or "").replace(",", "").replace("+", "").strip()
        if not s or s in ("-", "—", "·"):
            return None
        try:
            return float(s)
        except ValueError:
            return None

    def _parse_page(soup):
        """표/컬럼 헤더 매핑 후 (date, foreign, inst, retail) 행 목록 반환. 실패 시 None."""
        target, colmap, hdr_text = None, {}, ""
        for tbl in soup.find_all("table"):
            ttext = tbl.get_text(" ", strip=True)
            if not ("개인" in ttext and "외국인" in ttext and "기관" in ttext):
                continue
            for tr in tbl.find_all("tr"):
                cells = [c.get_text(strip=True) for c in tr.find_all(["th", "td"])]
                cm = {}
                for i, ct in enumerate(cells):
                    if "개인" in ct and "retail" not in cm:
                        cm["retail"] = i
                    elif "외국인" in ct and "기타" not in ct and "foreign" not in cm:
                        cm["foreign"] = i
                    elif "기관" in ct and "기타" not in ct and "inst" not in cm:
                        cm["inst"] = i
                if len(cm) == 3:
                    colmap, target, hdr_text = cm, tbl, " | ".join(cells)
                    break
            if target:
                break
        if not target:
            return None, ""
        rows = []
        for tr in target.find_all("tr"):
            cells = [c.get_text(strip=True) for c in tr.find_all(["td", "th"])]
            dcell = next((c for c in cells if date_re.fullmatch(c.replace(" ", ""))), None)
            if not dcell or len(cells) <= max(colmap.values()):
                continue
            f, ins, ret = (_num(cells[colmap["foreign"]]), _num(cells[colmap["inst"]]), _num(cells[colmap["retail"]]))
            if f is None and ins is None and ret is None:
                continue
            p = dcell.replace(" ", "").split(".")
            if len(p) != 3:
                continue
            y = p[0] if len(p[0]) == 4 else ("20" + p[0] if len(p[0]) == 2 else str(datetime.now(KST).year))
            try:
                dstr = f"{int(y):04d}-{int(p[1]):02d}-{int(p[2]):02d}"
            except ValueError:
                continue
            rows.append((dstr, f, ins, ret))
        return rows, hdr_text

    agg, markets_ok, raw_samples = {}, [], []
    unit_label = None     # 페이지 '단위:…' 캡션 (억원/백만원) — 스케일 결정의 1순위 근거
    unit_re = _re.compile(r"단위\s*[:：]?\s*(억\s*원|백만\s*원)")
    for mkt, sosok in (("KOSPI", "01"),):   # KOSPI 기준 (KOSDAQ 합산 금지 — 위 docstring 참고)
        n, seen_dates = 0, set()
        for page in range(1, need_pages + 1):
            url = (f"https://finance.naver.com/sise/investorDealTrendDay.naver"
                   f"?bizdate={bizdate}&sosok={sosok}&page={page}")
            try:
                r = requests.get(url, headers=hdrs, timeout=15)
                r.encoding = "euc-kr"
                soup = BeautifulSoup(r.text, "html.parser")
            except Exception as e:
                log(f"[투자자-Naver] {mkt} p{page} 요청 오류: {e}")
                break
            if unit_label is None:
                mu = unit_re.search(soup.get_text(" ", strip=True))
                if mu:
                    unit_label = mu.group(1).replace(" ", "")
            rows, hdr_text = _parse_page(soup)
            if rows is None:
                log(f"[투자자-Naver] {mkt} p{page} 표/컬럼 매핑 실패 — 중단")
                break
            new_rows = [rw for rw in rows if rw[0] not in seen_dates]
            if not new_rows:
                break  # 마지막 페이지 초과 시 네이버는 같은 표를 반복 반환 → 종료
            for dstr, f, ins, ret in new_rows:
                seen_dates.add(dstr)
                rec = agg.setdefault(dstr, {"foreign": 0.0, "inst": 0.0, "retail": 0.0})
                rec["foreign"] += (f or 0.0); rec["inst"] += (ins or 0.0); rec["retail"] += (ret or 0.0)
                n += 1
                if len(raw_samples) < 4:
                    raw_samples.append((mkt, dstr, f, ins, ret))
            if page == 1 and n:
                log(f"[투자자-Naver] {mkt} 표 매핑 OK (헤더='{hdr_text[:80]}')")
            _time.sleep(0.2)
        if n:
            markets_ok.append(mkt)
            log(f"[투자자-Naver] {mkt} {n}일 수집")
    if not agg:
        log("[투자자-Naver] 수집 실패 — 빈 결과 (프론트 '수집 중')")
        return {}
    # 단위 정규화(→억원) — ① 페이지 '단위:…' 캡션이 1순위(확정적), ② 캡션이 없으면
    # 값 크기(median)로 자동 감지(보조). 백만원 단위면 ÷100 으로 억원 환산.
    allvals = sorted(abs(v) for r in agg.values() for v in r.values() if v)
    median = allvals[len(allvals) // 2] if allvals else 0
    if unit_label == "백만원":
        scale = 0.01
    elif unit_label == "억원":
        scale = 1.0
    else:
        scale = 0.01 if median > 100000 else 1.0
    log(f"[투자자-Naver] 샘플={raw_samples} 캡션단위={unit_label or '미검출'} "
        f"median={median:.0f} scale={scale} → {len(agg)}일")
    daily = [{
        "date": d,
        "foreign": round(agg[d]["foreign"] * scale, 1),
        "inst":    round(agg[d]["inst"] * scale, 1),
        "retail":  round(agg[d]["retail"] * scale, 1),
    } for d in sorted(agg.keys())][-lookback_days:]
    return {
        "daily": daily,
        "markets": markets_ok,
        "unit": "억원",
        "source": "Naver 금융 KOSPI 투자자별 매매동향 (무인증 폴백)",
        "lastFetched": datetime.now(KST).isoformat(),
    }


def fetch_investor_trading(lookback_days=400):
    """투자자별 순매수 — pykrx(KRX 로그인) 우선, 실패 시 Naver 무인증 폴백.

    우선순위: ① pykrx(KRX_ID/KRX_PW 설정 시 — 전체 시계열, 가장 정확)
              ② KIS 한국투자증권 API(KIS_ENABLED=1 시 — 최신 영업일)
              ③ Naver 금융 파싱(무인증·무알람 — 최근 수십일 시계열).
    모두 실패하면 빈 dict (프론트 '수집 중' 안내; 더미 절대 미사용).
    """
    res = _fetch_investor_pykrx(lookback_days)
    if res.get("daily"):
        return res
    # ② KIS — 한국투자증권 OpenAPI (KIS_ENABLED=1 일 때만 토큰 발급/호출)
    try:
        kis = fetch_kis_investor_trading()
        if kis.get("daily"):
            return kis
    except Exception as e:
        log(f"[투자자-KIS] 오류(무시): {e}")
    return fetch_naver_investor_trading(lookback_days)


# 해상 운임지수(운송) — SCFI/CCFI/BDI 등. 네이버 금융 '시장지표 > 운송' 표시 항목.
# 무료·검증 가능한 공개 API가 없어 네이버 신(新) 금융 마켓 API 를 best-effort 로 시도한다.
# (GitHub Actions 러너는 네이버 접근 가능. 엔드포인트/필드는 배포 후 로그로 검증·보정.)
FREIGHT_INDEX_META = [
    # (코드, 표시명, 거래소)
    ("SCFI", "상하이컨테이너 운임지수", "상하이해운거래소(SSE)"),
    ("CCFI", "중국컨테이너 운임지수", "상하이해운거래소(SSE)"),
    ("BDI",  "BDI 건화물선지수",       "발틱해운거래소(BDI)"),
    ("BCI",  "BCI 케이프사이즈지수",   "발틱해운거래소(BDI)"),
    ("BPI",  "BPI 파나막스지수",       "발틱해운거래소(BDI)"),
    ("BSI",  "BSI 수프라막스지수",     "발틱해운거래소(BDI)"),
    ("BHI",  "BHI 핸디사이즈지수",     "발틱해운거래소(BDI)"),
    ("BDTI", "BDTI 원유유조선지수",    "발틱해운거래소(BDI)"),
    ("BCTI", "BCTI 석유제품선지수",    "발틱해운거래소(BDI)"),
]


def _freight_num(v):
    try:
        return float(str(v).replace(",", "").replace("+", "").replace("\xa0", "").strip())
    except (TypeError, ValueError):
        return None


def _freight_from_naver():
    """네이버 신(新) 금융 시장지표 '운송' JSON API 후보들을 시도. {code: item} 반환.
    (엔드포인트가 비공개라 여러 후보를 시도 — 성공 후보는 배포 로그로 확인해 고정.)"""
    hdrs = {
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
        "Accept": "application/json,text/plain,*/*",
        "Accept-Language": "ko-KR,ko;q=0.9",
        "Referer": "https://m.stock.naver.com/",
        "Origin": "https://m.stock.naver.com",
    }
    # 2026-11-04 정리: 후보 6개 중 살아 있는 건 transport 하나(나머지 5개는 늘 404 — sourceStatus 의 api/m.stock.naver.com 실패가 이것).
    candidates = [
        "https://api.stock.naver.com/marketindex/transport",
    ]
    code_kw = [(c, n) for (c, n, _x) in FREIGHT_INDEX_META]
    out = {}
    for url in candidates:
        try:
            r = requests.get(url, headers=hdrs, timeout=12)
            if r.status_code != 200:
                log(f"[운임-Naver] {url} HTTP {r.status_code}")
                continue
            data = r.json()
        except Exception as e:
            log(f"[운임-Naver] {url} 오류: {e}")
            continue
        rows = data if isinstance(data, list) else (
            data.get("result") or data.get("list") or data.get("datas") or data.get("items") or [])
        if not isinstance(rows, list) or not rows:
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = (row.get("indexName") or row.get("name") or row.get("itemName")
                    or row.get("korName") or "").strip()
            price = _freight_num(row.get("closePrice") or row.get("nowVal") or row.get("nowValue")
                                 or row.get("value") or row.get("price"))
            if not name or price is None:
                continue
            code = next((c for (c, kw) in code_kw if kw[:4] in name or c in name.upper()), None)
            if not code:
                continue
            out[code] = {
                "code": code, "price": price,
                "change": _freight_num(row.get("compareToPreviousClosePrice") or row.get("changeVal") or row.get("change")),
                "chgPct": _freight_num(row.get("fluctuationsRatio") or row.get("changeRate") or row.get("chgPct")),
                "date": (str(row.get("localTradedAt") or row.get("tradeDate") or row.get("date") or ""))[:10],
            }
        if out:
            log(f"[운임-Naver] {url} → {len(out)}건 {list(out)}")
            return out
    return out


def _freight_from_stockq():
    """StockQ.org 에서 BDI 현재값/등락 스크래핑(정적 HTML). {code: item}."""
    try:
        from bs4 import BeautifulSoup
    except Exception:
        return {}
    import re as _re
    out = {}
    hdrs = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/123.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9"}
    for code, url in (("BDI", "https://en.stockq.org/index/BDI.php"),):
        try:
            r = requests.get(url, headers=hdrs, timeout=12)
            if r.status_code != 200:
                log(f"[운임-StockQ] {code} HTTP {r.status_code}")
                continue
            soup = BeautifulSoup(r.text, "html.parser")
        except Exception as e:
            log(f"[운임-StockQ] {code} 오류: {e}")
            continue
        # StockQ 지수 페이지: 최신 데이터 행 = [날짜, 지수, 등락, 등락%] (첫 일치 행 채택)
        for tr in soup.find_all("tr"):
            cells = [c.get_text(strip=True) for c in tr.find_all("td")]
            if len(cells) < 2:
                continue
            if _re.match(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", cells[0]) or _re.match(r"\d{1,2}/\d{1,2}", cells[0]):
                nums = [x for x in (_freight_num(c) for c in cells[1:]) if x is not None]
                if nums:
                    out[code] = {
                        "code": code, "price": nums[0],
                        "change": nums[1] if len(nums) > 1 else None,
                        "chgPct": nums[2] if len(nums) > 2 else None,
                        "date": cells[0].replace("/", "-")[:10],
                    }
                    log(f"[운임-StockQ] {code} {nums[0]} ({cells[0]})")
                    break
    return out


_SSE_COMPOSITE = {"SCFI": "Comprehensive Index", "CCFI": "COMPOSITE INDEX"}


def _sse_composite(doc, code):
    """SSE /currentIndex JSON → 종합지수 항목(이번 주 · 직전 주 · 날짜) 또는 None."""
    d = (doc or {}).get("data") or {}
    want = _SSE_COMPOSITE[code].lower()
    for ln in d.get("lineDataList") or []:
        name = str(((ln.get("properties") or {}).get("lineName_EN")) or "").strip().lower()
        cur = ln.get("currentContent")
        if name == want and isinstance(cur, (int, float)):
            last = ln.get("lastContent")
            pct = ln.get("percentage")
            return {"code": code, "price": round(float(cur), 2),
                    "change": round(float(cur) - float(last), 2) if isinstance(last, (int, float)) else None,
                    "chgPct": round(float(pct), 2) if isinstance(pct, (int, float)) else None,
                    "date": str(d.get("currentDate") or "")[:10],
                    "prev": ({"date": str(d.get("lastDate") or "")[:10], "price": round(float(last), 2)}
                             if isinstance(last, (int, float)) and d.get("lastDate") else None)}
    return None


def _freight_from_sse():
    """상하이항운거래소(SSE) SCFI/CCFI 종합지수 — 페이지가 부르는 JSON(/currentIndex)을 직접 받는다.

    종전엔 scfinew.jsp HTML 을 정규식으로 긁었는데 값은 그 페이지 JS 가 나중에 채우므로 늘 '패턴 미일치'였고,
    SCFI 는 1주 늦은 네이버 값만 남았다(2026-11-04 실측: 10/30 공표분 대신 10/23). 이 JSON 은 이번 주와 직전 주를 준다.
    """
    out = {}
    hdrs = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/123.0 Safari/537.36",
            "Accept": "application/json", "Referer": "https://en.sse.net.cn/indices/scfinew.jsp"}
    for code in _SSE_COMPOSITE:
        try:
            r = requests.get(f"https://en.sse.net.cn/currentIndex?indexName={code.lower()}", headers=hdrs, timeout=12)
            if r.status_code != 200:
                log(f"[운임-SSE] {code} HTTP {r.status_code}")
                continue
            it = _sse_composite(r.json(), code)
        except Exception as e:
            log(f"[운임-SSE] {code} 오류: {e}")
            continue
        if it:
            out[code] = it
            log(f"[운임-SSE] {code} {it['price']} ({it['date']})")
        else:
            log(f"[운임-SSE] {code} 종합지수 항목 없음")
    return out


def fetch_freight_indices():
    """해상 운임지수(SCFI/CCFI/BDI 계열) 웹 스크래핑(무료 공개 API 부재 → 다중 소스).

    소스 우선순위: ① 네이버 시장지표(운송, 전 항목) ② StockQ(BDI) ③ SSE(SCFI/CCFI).
    각 소스가 주는 코드만 채우고 병합한다. 표시명/거래소는 FREIGHT_INDEX_META 로 통일.
    반환: {"items":[...], "source", "lastFetched"} / 전부 실패 시 {}.
    """
    meta_name = {c: n for (c, n, _x) in FREIGHT_INDEX_META}
    exch = {c: x for (c, _n, x) in FREIGHT_INDEX_META}
    collected = {}
    for strat in (_freight_from_naver, _freight_from_stockq, _freight_from_sse):
        try:
            got = strat() or {}
        except Exception as e:
            log(f"[운임] {strat.__name__} 오류: {e}")
            got = {}
        for code, it in got.items():
            if it.get("price") is None:
                continue
            # 같은 지수를 여러 곳이 주면 기준일이 늦은 쪽(네이버 SCFI 는 공표처보다 한 주 늦게 올라온다)
            if code not in collected or str(it.get("date") or "") > str(collected[code].get("date") or ""):
                collected[code] = it
    if not collected:
        log("[운임] 전 소스 수집 실패 — 빈 결과")
        return {}
    items = []
    for (c, n, x) in FREIGHT_INDEX_META:
        if c in collected:
            it = collected[c]
            it["name"] = n
            it["exchange"] = x
            items.append(it)
    log(f"[운임] 총 {len(items)}건 수집: {[i['code'] for i in items]}")
    return {
        "items": items,
        "source": "해상운임 스크래핑(네이버/StockQ/SSE)",
        "lastFetched": datetime.now(KST).isoformat(),
    }


# LME 6금속 — Westmetall 이 LME 공식 일일 데이터를 무료 게시(금속당 표 1개, 약 7개월치).
# 프론트(원자재 탭 '금속 재고' 위젯)는 data.lmeInventory.data 를 metalInventory 배열 순서
# (구리→알루미늄→아연→니켈→납→주석)로 인덱스 매칭하므로 이 순서를 바꾸면 안 된다.
_LME_FIELDS = [("Copper", "LME_Cu_cash"), ("Aluminum", "LME_Al_cash"), ("Zinc", "LME_Zn_cash"),
               ("Nickel", "LME_Ni_cash"), ("Lead", "LME_Pb_cash"), ("Tin", "LME_Sn_cash")]


def fetch_lme_inventory():
    """LME 금속 창고 재고 (Westmetall 스크래핑, 톤 단위).

    반환: {"data":[{name, cur, wkChg, m4ago, status}×6], "as_of", "source", "lastFetched"}
    행 필드: cur=최신 재고, wkChg=7일 전 대비 증감, m4ago=약 4개월 전 재고,
             status="up"/"down"/"flat". 일부 금속 실패 시 해당 행은 null 필드(프론트가
             null 은 기존 스냅샷 유지). 전 금속 실패 시 None → 호출부가 직전 빌드 보존.
    """
    from bs4 import BeautifulSoup
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    out, latest_asof, got = [], None, 0
    for name, field in _LME_FIELDS:
        row = {"name": name, "cur": None, "wkChg": None, "m4ago": None, "status": None}
        try:
            r = requests.get("https://www.westmetall.com/en/markdaten.php",
                             params={"action": "table", "field": field},
                             headers=headers, timeout=15)
            r.raise_for_status()
            rows = []
            table = BeautifulSoup(r.text, "lxml").find("table")
            for tr in (table.find_all("tr") if table else []):
                tds = [td.get_text(strip=True) for td in tr.find_all("td")]
                if len(tds) < 4:
                    continue
                try:
                    # 날짜 형식 "03. August 2026" — %B 는 C 로케일(영문) 전제. 4번째 열이 stock.
                    d = datetime.strptime(tds[0], "%d. %B %Y").date()
                    stock = float(tds[3].replace(",", ""))
                except (ValueError, IndexError):
                    continue
                rows.append((d, stock))
            rows.sort(reverse=True)
            if rows:
                d0, cur = rows[0]
                wk = next((s for d, s in rows if d <= d0 - timedelta(days=7)), None)
                m4 = next((s for d, s in rows if d <= d0 - timedelta(days=120)), None)
                wk_chg = round(cur - wk) if wk is not None else None
                row.update({
                    "cur": round(cur), "wkChg": wk_chg,
                    "m4ago": round(m4) if m4 is not None else None,
                    "status": "up" if (wk_chg or 0) > 0 else "down" if (wk_chg or 0) < 0 else "flat",
                })
                got += 1
                if latest_asof is None or d0 > latest_asof:
                    latest_asof = d0
        except Exception as e:
            log(f"[LME] {name} 수집 실패: {e}")
        out.append(row)
    if not got:
        return None
    log(f"[LME] 재고 {got}/6 금속 수집 (기준 {latest_asof})")
    return {
        "data": out,
        "as_of": latest_asof.isoformat() if latest_asof else None,
        "source": "westmetall.com (LME 일일 재고)",
        "lastFetched": datetime.now(KST).isoformat(),
    }


def fetch_krx_stock_movers(market="kospi", top_n=10):
    """KRX에서 주식 등락률 상위/하위 종목 조회 (상승/하락 Top10)."""
    if not _kr_daily_ready():
        log("[KRX] API 키 없음 — 주식 이동자 폴백 시도")
        return fetch_naver_stock_movers(market=market, top_n=top_n)
    endpoint = "/sto/stk_bydd_trd"  # KOSPI 일별 매매
    if market == "kosdaq":
        endpoint = "/sto/ksq_bydd_trd"  # KOSDAQ (정정: /sto/ksq, /cos/ 아님)
    rows, basd = fetch_krx_latest(endpoint)
    if not rows:
        log(f"[KRX] {endpoint} 데이터 없음 — Naver Finance 폴백 시도")
        return fetch_naver_stock_movers(market=market, top_n=top_n)
    gainers, losers = _krx_movers(_krx_stock_rows(rows, basd, market.upper()), top_n)
    if not gainers:
        log(f"[KRX] {endpoint} 파싱 실패 — Naver Finance 폴백 시도")
        return fetch_naver_stock_movers(market=market, top_n=top_n)
    log(f"[KRX] {market.upper()} 상승Top{top_n}: {gainers[0]['name']} +{gainers[0]['chg']}%")
    return gainers, losers


# ── KRX 일별매매정보 행 해석 (A19) ────────────────────────────────────────
# 필드는 KRX OpenAPI 명세(유가증권·코스닥 일별매매정보 OutBlock_1) 그대로: 종목코드 ISU_CD, 거래량
# ACC_TRDVOL, 소속부 SECT_TP_NM. 종전 코드는 ISU_SRT_CD·ACML_VOL(종목기본정보·다른 API 이름)을 읽어
# 코드가 빈칸, 거래량이 0 이었다. 명세에 상·하한가 구분 필드는 없다 — 호가단위로 직접 판정한다.
def _krx_asof(rows, basd):
    """응답의 BAS_DD(기준일자)를 as-of 로. 없으면 요청 날짜."""
    b = str((rows[0] if rows else {}).get("BAS_DD") or "")
    return f"{b[:4]}-{b[4:6]}-{b[6:8]}" if re.fullmatch(r"\d{8}", b) else basd


def _krx_stock_rows(rows, basd, market):
    """일별매매정보 행 → [{name, code, price, chg, vol, market, as_of, sect, base, amount, mktcap, high, low, shares}].
    종가·등락률 없는 행은 버린다. 뒤 다섯 칸(거래대금·시가총액·고가·저가·상장주식수)은 KRX 보기 확장이 읽는다."""
    asof = _krx_asof(rows, basd)
    out = []
    for row in rows or []:
        price = _parse_num(row.get("TDD_CLSPRC") or row.get("CLSPRC"))
        chg = _parse_num(row.get("FLUC_RT"))
        if not price or price <= 0 or chg is None:
            continue
        cmp_ = _parse_num(row.get("CMPPREVDD_PRC"))
        # 기준가 = 종가 − 대비(권리락 등으로 전일 종가와 다를 수 있어 대비가 정확하다). 대비의 부호는 등락률을
        # 따른다(부호 없는 값이 와도 하락 종목 기준가가 뒤집히지 않게). 대비가 없으면 등락률로 역산.
        base = (price - (abs(cmp_) if chg >= 0 else -abs(cmp_)) if cmp_ is not None
                else price / (1 + chg / 100))
        out.append({
            "name": (row.get("ISU_NM") or "").strip(),
            "code": (row.get("ISU_CD") or row.get("ISU_SRT_CD") or "").strip(),
            "price": price, "chg": chg,
            "vol": _parse_num(row.get("ACC_TRDVOL") or row.get("ACML_VOL")) or 0,
            "market": market, "as_of": asof,
            "sect": (row.get("SECT_TP_NM") or "").strip(),
            "base": int(round(base)),
            "amount": _parse_num(row.get("ACC_TRDVAL")),
            "mktcap": _parse_num(row.get("MKTCAP")),
            "high": _parse_num(row.get("TDD_HGPRC")),
            "low": _parse_num(row.get("TDD_LWPRC")),
            "shares": _parse_num(row.get("LIST_SHRS")),
        })
    return out


def _krx_ok(r):
    """순위에 올릴 종목 — 거래 없는 종목·SPAC·관리종목은 뺀다(소속부 SECT_TP_NM·이름으로 판정)."""
    return r["vol"] > 0 and "스팩" not in r["name"] and not any(x in r["sect"] for x in ("SPAC", "관리"))


def _krx_movers(parsed, top_n=10):
    """등락률 상위·하위 top_n. 거래 없는 종목·SPAC·관리종목은 뺀다(_krx_ok)."""
    ok = [r for r in parsed if _krx_ok(r)]
    keep = ("name", "code", "price", "chg", "vol", "market", "as_of")
    trim = lambda rs: [{k: r[k] for k in keep} for r in rs]
    return (trim(sorted(ok, key=lambda x: x["chg"], reverse=True)[:top_n]),
            trim(sorted(ok, key=lambda x: x["chg"])[:top_n]))


def _krx_tick(p):
    """호가가격단위(2023-01-25 부터 코스피·코스닥 공통)."""
    for lim, tick in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if p < lim:
            return tick
    return 1000


def _krx_limits(b):
    """기준가 → (상한가, 하한가). 가격제한폭 = 기준가×0.3 을 기준가의 호가단위 미만 절사, 상한가는 제 가격대
    호가단위로 한 번 더 절사(기준가 9,980 → 폭 2,990 → 상한 12,970 · 하한 6,990). 하한가는 절사가 필요 없다 —
    폭이 기준가 호가단위의 배수이고 아래 가격대 호가단위는 그 약수다. 정수 연산이라 부동소수 오차가 없다."""
    t = _krx_tick(b)
    w = b * 3 // (10 * t) * t
    u = b + w
    return u // _krx_tick(u) * _krx_tick(u), b - w


def _krx_breadth(parsed):
    """상승·하락·보합·상한가·하한가 종목 수. 거래 없는 종목(거래정지 등)은 세지 않는다.

    상·하한가는 종가 = 한도 가격일 때만. 등락률 29.5% 문턱은 100원 미만 종목(기준가 34 → 상한 44 = +29.4%)을
    놓치고, '한도 근처 이상'으로 세면 30% 제한이 없는 신규상장 첫날(60~400%)·정리매매가 상·하한가로 잡힌다.
    """
    out = {"up": 0, "down": 0, "flat": 0, "limitUp": 0, "limitDown": 0}
    for r in parsed:
        if r["vol"] <= 0:
            continue
        c = int(round(r["price"]))
        up, down = _krx_limits(r["base"])
        out["up" if r["chg"] > 0 else "down" if r["chg"] < 0 else "flat"] += 1
        if r["chg"] > 0 and c == up:
            out["limitUp"] += 1
        elif r["chg"] < 0 and c == down:
            out["limitDown"] += 1
    return out


# 코스피 업종지수 — 구 명칭(KSIC 기반)과 가운뎃점 명칭을 함께 둔다. 비교는 공백·가운뎃점을 뺀 글자로.
# 제조업(제조)은 업종 대부분을 묶은 상위 지수라 뺐다. 2026-11 거래소 자체 분류(KRICS) 도입으로 이름이
# 바뀌면 여기 없는 이름이 diagnostics.sectorMovesUnmatched 에 뜬다 — 그걸 보고 목록을 고칠 것.
_KOSPI_SECTOR_NAMES = (
    "음식료품", "섬유의복", "종이목재", "화학", "의약품", "비금속광물", "철강금속", "기계", "전기전자",
    "의료정밀", "운수장비", "유통업", "전기가스업", "건설업", "운수창고업", "통신업", "금융업", "은행",
    "증권", "보험", "서비스업",
    "음식료·담배", "섬유·의류", "종이·목재", "제약", "비금속", "금속", "기계·장비", "의료·정밀기기",
    "운송장비·부품", "유통", "전기·가스", "건설", "운송·창고", "통신", "금융", "IT 서비스", "일반서비스",
    "오락·문화", "부동산",
)
_idx_key = lambda n: re.sub(r"[\s·ㆍ]", "", n or "")
_KOSPI_SECTOR_KEYS = {_idx_key(n) for n in _KOSPI_SECTOR_NAMES}
_KOSPI_SECTOR_SKIP = {_idx_key(n) for n in ("제조업", "제조")}


def _krx_sector_moves(rows, basd):
    """코스피 시리즈 일별시세(/idx/kospi_dd_trd) → ({as_of, items[{name, close, chg_pct}]}, 모르는 이름들).
    업종 행이 하나도 없으면 (None, 모르는 이름들)."""
    items, unknown = [], []
    for row in rows or []:
        nm = (row.get("IDX_NM") or "").strip()
        key = _idx_key(nm)
        if key not in _KOSPI_SECTOR_KEYS:
            if nm and not nm.startswith("코스피") and key not in _KOSPI_SECTOR_SKIP:
                unknown.append(nm)
            continue
        close, chg = _parse_num(row.get("CLSPRC_IDX")), _parse_num(row.get("FLUC_RT"))
        if close and close > 0 and chg is not None:
            items.append({"name": nm, "close": round(close, 2), "chg_pct": round(chg, 2)})
    if not items:
        return None, unknown
    items.sort(key=lambda x: x["chg_pct"], reverse=True)
    return {"as_of": _krx_asof(rows, basd), "items": items}, unknown


def _krx_a19(data, prev):
    """코스닥 등락상위·등락 종목 수(코스피·코스닥)·코스피 업종 등락 — KRX OpenAPI 만(전일 확정치).

    못 받은 칸은 직전 빌드 값을 preserved 표식으로 잇는다(키가 없거나 401 이면 전부 보존).
    코스닥 등락상위는 행마다 preserved 를 단다 — 목록이라 잎 표식을 달 곳이 없고, stockMovers 소스 라벨을
    '보존'으로 바꾸면 토스에서 새로 받은 코스피 목록까지 보존으로 읽힌다.
    """
    prev = prev or {}
    breadth, src = {}, "KRX OpenAPI"
    for mk, ep in (("kospi", "/sto/stk_bydd_trd"), ("kosdaq", "/sto/ksq_bydd_trd")):
        rows, basd = fetch_krx_latest(ep)
        parsed = _krx_stock_rows(rows, basd, mk.upper()) if rows else []
        b = _krx_breadth(parsed)
        if b["up"] + b["down"] + b["flat"]:
            breadth[mk] = {**b, "as_of": parsed[0]["as_of"]}
            src = _kr_src(ep, basd)
        elif parsed:        # 행은 왔는데 거래 있는 종목이 0 — 거래량 칸 이름이 바뀐 것. 0 을 새 값으로 싣지 않는다
            log(f"[KRX] {ep}: 거래 있는 종목 0/{len(parsed)} — 등락 종목 수 미수집 처리")
        if mk == "kosdaq":
            g, l = _krx_movers(parsed) if parsed else ([], [])
            for key, lst in (("kosdaqGainers", g), ("kosdaqLosers", l)):
                if (data["stockMovers"].get(key) or [{}])[0].get("as_of") == _kr_session_date()                         and str(data["sources"].get(f"stockMovers.{key}", "")).startswith(_TOSS_SRC):
                    continue    # 토스 스냅샷(오늘 거래일)이 이미 채움 — KRX 전일 확정치로 덮지 않는다
                # 더 옛 거래일 목록으로 되돌아가지 않는다(점검 판 3 1단계, 12-04 00:13 코스닥 12/2 되돌아감) — 이번 런이 더 새 목록을
                # 이미 실었으면 그대로, 직전 빌드가 더 새 목록이면 아래 직전 값 보존으로
                _krx_day = str((lst or [{}])[0].get("as_of") or "")
                if lst and str((data["stockMovers"].get(key) or [{}])[0].get("as_of") or "") > _krx_day:
                    continue
                if lst and str(((prev.get("stockMovers") or {}).get(key) or [{}])[0].get("as_of") or "") > _krx_day:
                    lst = None
                # 판정표가 이 목록을 코스피 목록의 소스 라벨·FAILED 로 읽지 않게 경로별 소스를 단다
                if _is_valid_mover_list(lst, allow_extreme=True):   # 공식 등락률 — 상한가 과반인 날이 실제로 있다
                    data["stockMovers"][key] = lst
                    data["sources"][f"stockMovers.{key}"] = _kr_src(ep, basd)
                else:
                    old = (prev.get("stockMovers") or {}).get(key)
                    if _is_valid_mover_list(old, allow_extreme=True):
                        at = (old[0].get("preserved") and old[0].get("preservedAt")) or datetime.now(KST).isoformat(timespec="seconds")
                        data["stockMovers"][key] = [dict(r, preserved=True, preservedAt=at) for r in old]
                        data["sources"][f"stockMovers.{key}"] = "이전 빌드 보존 ← KRX OpenAPI"
                        log(f"[KRX] {key}: 이번 런 미수집 — 직전 값 보존")
    pb = prev.get("marketBreadth") or {}
    mb = {"source": f"{src} (일별매매정보, 거래 있는 종목)"}
    for mk in ("kospi", "kosdaq"):
        if mk in breadth:
            mb[mk] = breadth[mk]
            log(f"[KRX] 등락 종목 수 {mk}: {breadth[mk]}")
        elif isinstance(pb.get(mk), dict):
            mb[mk] = _mark_preserved(pb[mk])
    if len(mb) > 1:
        data["marketBreadth"] = mb

    rows, basd = fetch_krx_latest("/idx/kospi_dd_trd")
    sm, unknown = _krx_sector_moves(rows, basd) if rows else (None, [])
    if unknown:
        data.setdefault("diagnostics", {})["sectorMovesUnmatched"] = sorted(set(unknown))[:30]
        log(f"[KRX] 업종 목록에 없는 코스피 지수명 {len(set(unknown))}개: {sorted(set(unknown))[:8]}")
    if sm:
        data["sectorMoves"] = {**sm, "source": f"{_kr_src('/idx/kospi_dd_trd', basd)} (코스피 시리즈 일별시세)"}
        log(f"[KRX] 업종 등락 {len(sm['items'])}개 (기준 {sm['as_of']})")
    elif not rows and isinstance(prev.get("sectorMoves"), dict) and prev["sectorMoves"].get("items"):
        # 못 받았을 때만 잇는다. 받았는데 업종 이름이 하나도 안 맞으면(분류 개편) 옛 목록을 잇지 않고
        # missing 으로 둔다 — 개편 전 업종을 계속 띄우면 그게 곧 틀린 화면이다(sectorMovesUnmatched 가 새 이름).
        data["sectorMoves"] = _mark_preserved(prev["sectorMoves"])


# ── KRX 보기 확장(2026-10, 기획 v4 9장 후보 2) ─────────────────────────────────────────────
# 시가총액·거래량 상위 20 · 52주 신고가·신저가 → rankingsKr.marketCap·volume·high52·low52
#   = {as_of, kospi:[20행], kosdaq:[20행]} (52주 둘은 + count{kospi, kosdaq} = 해당 종목 총수).
# A19 와 같은 일별매매정보 두 표를 읽는다 — 같은 런의 _KRX_ROWS 캐시라 최신일은 추가 호출이 없다.
# 일별 표에는 52주 고저가 없다 → 종목별 주간 칸 [고가, 저가, 상장주식수 최소, 최대]를 캐시 파일(KRX_HILO_FILE,
# GHA cache 가 런 간 보존)에 쌓고, 일일 런마다 지난 평일을 _HILO_BACKFILL 일씩 되짚어 채운다(하루 = 두 표 2콜).
# 키 없음·401(_KRX_DENIED) 이면 그 런엔 호출 없이 직전 목록을 preserved 로 잇는다.
KRX_STOCK_EP = (("kospi", "/sto/stk_bydd_trd"), ("kosdaq", "/sto/ksq_bydd_trd"))
KRX_HILO_FILE = os.environ.get("KRX_HILO_FILE", ".krx_hilo_cache.json")
_HILO_DAYS = 364         # 52주
_HILO_MIN_DAYS = 235     # 창 안에 넣은 거래일이 이보다 적으면 52주 목록을 싣지 않는다(1년 ≈ 245 거래일)
_HILO_BACKFILL = 30      # 일일 런 한 번에 시장마다 되짚는 평일 수 — 일일 런 9번(약 3일)이면 1년이 찬다
_HILO_MAX_EMPTY = 25     # 창 안 휴장 평일이 이보다 많으면 잘못 적힌 것으로 보고 비운다
_RANK_N = 20
_RANK_KEEP = ("name", "code", "price", "chg", "vol", "amount", "mktcap", "market", "as_of")


def _isoweek(d):
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def _hilo_ingest(state, parsed, day):
    """한 거래일 행을 그 주 칸에 접는다. 고가는 최대·저가는 최소라 같은 날을 다시 넣어도 결과가 같다."""
    wk = state.setdefault("weeks", {}).setdefault(_isoweek(date_cls.fromisoformat(day)), {})
    for r in parsed:
        hi, lo, sh = r.get("high"), r.get("low"), int(r.get("shares") or 0)
        if not (hi and lo and r["vol"] > 0):        # 거래 없는 날은 고가·저가가 0 이다
            continue
        hi, lo = int(hi), int(lo)
        c = wk.get(r["code"])
        wk[r["code"]] = ([hi, lo, sh, sh] if not c else
                         [max(c[0], hi), min(c[1], lo), min(c[2] or sh, sh or c[2]), max(c[3], sh)])


def _hilo_days_in(state, mk, day):
    lo = (date_cls.fromisoformat(day) - timedelta(days=_HILO_DAYS)).isoformat()
    return [x for x in state["days"].get(mk, []) if lo <= x <= day]


def _hilo_lists(state, parsed, day, mk, n=_RANK_N):
    """52주 신고가·신저가 → (신고가 행, 신저가 행, 신고가 수, 신저가 수). 그 시장 축적이 모자라면 None.

    그날 고가 ≥ 창 안 최고(그날 포함)면 신고가, 저가 ≤ 최저면 신저가. 창 = 그날부터 364일 전이 든 주까지의
    주 칸이라 최대 6일 넓다(기준이 엄해질 뿐 거짓 신고가는 생기지 않는다). 상장 1년 미만(창 첫 두 주에 칸이 없다)과
    상장주식수가 창 안에서 1.2배 넘게 바뀐 종목(분할·병합·큰 증자 — KRX 가격은 수정주가가 아니다)은 뺀다. 순서 = 시가총액.
    ponytail: 주 단위 근사 — 날 단위가 필요하면 일별 칸을 쌓되 캐시가 약 4배(약 15MB)가 된다. 20% 미만 무상증자의
    권리락은 못 거른다 — 정확히 하려면 수정주가 원천으로 바꿔야 한다.
    """
    d = date_cls.fromisoformat(day)
    have = _hilo_days_in(state, mk, day)
    if len(have) < _HILO_MIN_DAYS or min(have) > (d - timedelta(days=_HILO_DAYS - 7)).isoformat():
        return None
    lo_wk, old_wk, cur_wk = (_isoweek(d - timedelta(days=_HILO_DAYS)),
                             _isoweek(d - timedelta(days=_HILO_DAYS - 7)), _isoweek(d))
    weeks = [w for k, w in state["weeks"].items() if lo_wk <= k <= cur_wk]
    old = [w for k, w in state["weeks"].items() if lo_wk <= k <= old_wk]
    highs, lows = [], []
    for r in parsed:
        if not (_krx_ok(r) and r.get("high") and r.get("low")) or not any(r["code"] in w for w in old):
            continue
        cells = [w[r["code"]] for w in weeks if r["code"] in w]
        sh = r.get("shares") or 0
        if sh and any(c[2] and (c[2] * 1.2 < sh or c[3] > sh * 1.2) for c in cells):
            continue
        if r["high"] >= max(c[0] for c in cells):
            highs.append(r)
        if r["low"] <= min(c[1] for c in cells):
            lows.append(r)
    top = lambda rs: [{**{k: r.get(k) for k in _RANK_KEEP + ("high", "low")}, "type": "STOCK"}
                      for r in sorted(rs, key=lambda r: -(r.get("mktcap") or 0))[:n]]
    return top(highs), top(lows), len(highs), len(lows)


def _hilo_backfill(state, mk, ep, last_day, budget=_HILO_BACKFILL):
    """한 시장(mk, 표 ep)의 last_day 이전 평일을 거슬러 아직 안 넣은 날을 budget 일까지 받는다. Returns: 물어본 날 수.

    결과 칸이 빈 응답(휴장)은 empty 에 적어 다시 묻지 않는다. 오류·거부(결과 칸 없는 응답 포함 — fetch_krx 가 담지
    않는다)면 그날을 적지 않고 멈춘다. 시장마다 따로 센다 — 한 표만 미승인이어도 다른 시장 축적은 이어진다.
    """
    days, empty = state["days"].setdefault(mk, []), state["empty"].setdefault(mk, [])
    known = set(days) | set(empty)
    end = date_cls.fromisoformat(last_day)
    d, n = end, 0
    while n < budget and d > end - timedelta(days=_HILO_DAYS):
        d -= timedelta(days=1)
        iso, dd = d.isoformat(), d.strftime("%Y%m%d")
        if d.weekday() >= 5 or iso in known:
            continue
        n += 1
        was = (ep, dd) in _KRX_ROWS
        rows = fetch_krx(ep, dd)
        cached = (ep, dd) in _KRX_ROWS
        if not was:
            _KRX_ROWS.pop((ep, dd), None)       # 되짚기 행은 이 런에서 다시 안 쓴다 — 30일치가 런 끝까지 남지 않게
        if rows:
            _hilo_ingest(state, _krx_stock_rows(rows, iso, mk.upper()), iso)
            days.append(iso)
        elif cached:
            empty.append(iso)
        else:
            return n
    return n


def _hilo_prune(state, day):
    cut = date_cls.fromisoformat(day) - timedelta(days=_HILO_DAYS + 7)
    state["weeks"] = {k: v for k, v in state["weeks"].items() if k >= _isoweek(cut)}
    for k in ("days", "empty"):
        state[k] = {mk: sorted(x for x in set(v) if x >= cut.isoformat()) for mk, v in state[k].items()}
    for mk, e in state["empty"].items():
        if len(e) > _HILO_MAX_EMPTY:          # 1년 휴장 평일은 15일 안팎 — 넘으면 잘못 적힌 날이 섞였다. 다시 묻는다
            log(f"[KRX-52주] {mk} 휴장으로 적힌 날 {len(e)}일 > {_HILO_MAX_EMPTY} — 비우고 다시 묻는다")
            state["empty"][mk] = []


def _hilo_load():
    """캐시 → {weeks, days{시장: [날]}, empty{시장: [날]}}. 없거나 깨졌거나 모양이 다르면 빈 상태."""
    try:
        with open(KRX_HILO_FILE, encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s = s if isinstance(s, dict) else {}
    return {k: s[k] if isinstance(s.get(k), dict) else {} for k in ("weeks", "days", "empty")}


def _hilo_save(state):
    """임시 파일에 쓰고 바꿔 끼운다 — 쓰다 끊겨도 직전 캐시가 깨지지 않게."""
    tmp = KRX_HILO_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, separators=(",", ":"))
        os.replace(tmp, KRX_HILO_FILE)
    except OSError as e:
        log(f"[KRX-52주] 캐시 저장 실패: {e}")


def _krx_rankings(data, prev, daily=False):
    """rankingsKr 에 KRX 4목록(시가총액·거래량 상위 · 52주 신고가·신저가)을 붙인다.

    시장 단위로 판단한다 — 이번 런에 못 받은 시장은 직전 행을 preserved 로 잇고, 한 목록의 두 시장을 다 못 받으면
    블록에도 표식을 단다. 단 52주 목록은 일별 행을 받았는데 축적이 모자란 시장엔 잇지 않는다(실패가 아니라 아직 셀 수
    없는 것 — 옛 목록을 오늘 것처럼 띄우지 않는다). daily = 일일 런(되짚기 백필).
    """
    prev_rk = (prev or {}).get("rankingsKr") or {}
    got = {k: {} for k in ("marketCap", "volume", "high52", "low52")}
    parsed_by, day, src = {}, None, "KRX OpenAPI"
    # 일별매매정보 두 표는 주식만 담는다(ETF 는 /etp/) — type 을 달아 묶음의 이름 기반 ETF 판정(「HK」 접두 등)을 비켜 간다
    trim = lambda rs: [{**{k: r.get(k) for k in _RANK_KEEP}, "type": "STOCK"} for r in rs[:_RANK_N]]
    for mk, ep in KRX_STOCK_EP:
        rows, basd = fetch_krx_latest(ep)
        parsed = _krx_stock_rows(rows, basd, mk.upper()) if rows else []
        if parsed:
            parsed_by[mk] = parsed
            src = _kr_src(ep, basd)
            got["marketCap"][mk] = trim(sorted((r for r in parsed if r.get("mktcap")), key=lambda r: -r["mktcap"]))
            got["volume"][mk] = trim(sorted((r for r in parsed if r["vol"] > 0), key=lambda r: -r["vol"]))
    if parsed_by:
        state = _hilo_load()
        asked = 0
        for mk, ep in KRX_STOCK_EP:
            if mk not in parsed_by:
                continue
            asof = parsed_by[mk][0]["as_of"]          # 시장마다 제 날짜로 적는다(두 표가 다른 날이어도 구멍이 안 난다)
            _hilo_ingest(state, parsed_by[mk], asof)
            state["days"].setdefault(mk, []).append(asof)
            if daily:                                 # 한 원천이 거부여도 fetch_krx 가 남은 원천에 묻고, 없으면 첫 날에 멈춘다
                asked += _hilo_backfill(state, mk, ep, asof)
        day = max(p[0]["as_of"] for p in parsed_by.values())
        _hilo_prune(state, day)
        _hilo_save(state)
        for mk, parsed in parsed_by.items():
            res = _hilo_lists(state, parsed, parsed[0]["as_of"], mk)
            if res:
                got["high52"][mk], got["low52"][mk] = res[0], res[1]
                got["high52"].setdefault("count", {})[mk] = res[2]
                got["low52"].setdefault("count", {})[mk] = res[3]
        log(f"[KRX-52주] 축적 {[(mk, len(_hilo_days_in(state, mk, day))) for mk in parsed_by]}/{_HILO_MIN_DAYS}거래일"
            f"(이번 되짚기 {asked}일) — {'목록 계산' if got['high52'] else '모자라 싣지 않음'}")
    rk = data.setdefault("rankingsKr", {})
    at = datetime.now(KST).isoformat(timespec="seconds")
    for key, lists in got.items():
        pnode = prev_rk.get(key) if isinstance(prev_rk.get(key), dict) else {}
        # 목록 기준일 = 실은 시장 가운데 이른 날. 늦은 날로 적으면 앞 값을 이은 시장의 옛 값에 새 날짜가 붙는다(2026-12-29 08:07 코스피)
        node = {"as_of": min(parsed_by[mk][0]["as_of"] for mk in lists if mk in parsed_by), **lists} if lists else None
        if pnode.get("src") == naver_kr.SRC and naver_kr.newer(node, pnode) is pnode:
            rk[key] = pnode                               # 경량 런이 받은 오늘 값 — 거래소 확정치가 그날 것으로 오면 바뀐다
            data["sources"][f"rankingsKr.{key}"] = _NAVER_KR_SRC
            continue
        for mk, _ in KRX_STOCK_EP:
            if mk in parsed_by or not pnode.get(mk):      # 받은 시장(52주 축적 중 포함)은 잇지 않는다
                continue
            node = node or {}
            node[mk] = [dict(r, preserved=True, preservedAt=(r.get("preserved") and r.get("preservedAt")) or at)
                        for r in pnode[mk]]
            own = min((r["as_of"] for r in pnode[mk] if r.get("as_of")), default=pnode.get("as_of"))
            node["as_of"] = min((d for d in (node.get("as_of"), own) if d), default=None)
            if (pnode.get("count") or {}).get(mk) is not None:
                node.setdefault("count", {})[mk] = pnode["count"][mk]
        if not node:
            continue
        fresh = any(mk in lists for mk, _ in KRX_STOCK_EP)
        rk[key] = node if fresh else _mark_preserved(dict(node, preserved=pnode.get("preserved"),
                                                          preservedAt=pnode.get("preservedAt")))
        data["sources"][f"rankingsKr.{key}"] = ((f"{src} (일별매매정보, 주간 고저 축적)" if "52" in key
                                                else f"{src} (일별매매정보)") if fresh else "이전 빌드 보존 ← KRX OpenAPI")
    if not rk:
        data.pop("rankingsKr", None)
    if parsed_by:
        log(f"[KRX] 순위 {day}: 실은 목록 {[k for k, v in got.items() if v]}")


# ── 배당·실적 일정(2026-10, 기획 v4 9장 후보 3) — OpenDART ──────────────────────────────────
# 대상 = 관심목록(alerts_config.json tracking, ETF 제외) + 거래대금 상위(rankingsKr.tradingAmount, ETF 제외), 최대 30종목.
# 종목마다 ① 공시검색(list.json, 거래소공시 I, 최근 90일)의 「잠정」실적·「배당결정」 공시 ② 배당에 관한 사항
# (alotMatter.json, 직전 사업보고서)의 보통주 주당 현금배당 → data.json.corpEvents = {asOf, from, items, corpMap}.
# 일일 런에서 KST 하루 1회만 부른다(종목당 2~3콜 — 일 한도 2만 콜의 0.5%). 날짜는 공시 접수일·결산기준일이다 —
# 앞으로의 실적 발표일은 OpenDART 목록에 없다(IR 개최 안내 공시 본문에만 있다).
OPENDART_BASE = "https://opendart.fss.or.kr/api"
CORP_EVENTS_MAX, CORP_EVENTS_DAYS = 30, 90


def _dart_get(endpoint, **params):
    """OpenDART 호출(모듈 requests = 서킷브레이커). status 000 = 정상, 013 = 자료 없음. 그 밖은 예외."""
    r = requests.get(f"{OPENDART_BASE}/{endpoint}", params={"crtfc_key": OPENDART_API_KEY, **params}, timeout=20)
    r.raise_for_status()
    j = r.json()
    if j.get("status") not in ("000", "013"):
        raise RuntimeError(f"DART {endpoint} status={j.get('status')} {j.get('message')}")
    return j


def _corp_targets(data, prev, cfg_path="alerts_config.json"):
    """(종목코드, 이름) — 관심목록 먼저, 다음 거래대금 상위. ETF 는 뺀다(DART 기업코드가 없다)."""
    try:
        with open(cfg_path, encoding="utf-8") as f:
            items = ((json.load(f).get("tracking") or {}).get("items")) or []
    except (OSError, ValueError):
        items = []
    cands = [(str(it.get("symbol") or ""), it.get("name")) for it in items
             if it.get("market") == "KR" and it.get("secType") != "etf"]
    ta = ((data.get("rankingsKr") or {}).get("tradingAmount")
          or ((prev or {}).get("rankingsKr") or {}).get("tradingAmount") or [])
    cands += [(str(r.get("code") or ""), r.get("name")) for r in ta if r.get("type") != "ETF"]
    if not ta:
        # 09시 일일 런엔 오늘 거래대금 순위가 아직 없고(토스 랭킹은 당일분만 잇는다) 직전 빌드도 이미 그것을
        # 떨궜다 — 대상이 0 이 되어 빈 일정 · 빈 펀더멘털이 직전 값을 덮었다(10/25~11/4 7회 실측). 어제 대상을 잇는다.
        pce = (prev or {}).get("corpEvents") or {}
        names = {it.get("code"): it.get("name") for it in pce.get("items") or []}
        cands += [(str(c), names.get(c)) for c, cc in (pce.get("corpMap") or {}).items() if cc]
    out = {}
    for code, name in cands:
        if re.fullmatch(r"[0-9A-Z]{6}", code) and code not in out:
            out[code] = name or code
    return list(out.items())[:CORP_EVENTS_MAX]


def _dart_list_events(rows, code, name):
    """공시검색 행 → 실적·배당 이벤트. 보고서명(공백 제거)에 「잠정」+「실적」 = earnings, 「배당결정」 = dividend.
    자회사 공시(…(자회사의 주요경영사항))는 남의 실적·배당이라 뺀다. 같은 날 정정 공시는 하나로 접는다
    (응답은 최신순이라 남는 접수번호는 정정본이다)."""
    out, seen = [], set()
    for r in rows or []:
        nm = re.sub(r"\s+", "", r.get("report_nm") or "")
        d = str(r.get("rcept_dt") or "")
        kind = "earnings" if "잠정" in nm and "실적" in nm else "dividend" if "배당결정" in nm else None
        if not kind or "자회사" in nm or not re.fullmatch(r"\d{8}", d) or (kind, d) in seen:
            continue
        seen.add((kind, d))
        out.append({"code": code, "name": name, "kind": kind, "date": f"{d[:4]}-{d[4:6]}-{d[6:]}",
                    "title": "잠정실적" if kind == "earnings" else "배당 결정",
                    "detail": re.sub(r"^\[[^\]]*\]", "", nm), "rcpNo": r.get("rcept_no")})
    return out


def _dart_dividend_event(rows, code, name, year):
    """배당에 관한 사항 → 결산 배당 이벤트 1개(보통주 주당 현금배당이 있을 때만). 날짜 = 결산기준일(stlm_dt),
    없으면 사업보고서 접수일(접수번호 앞 8자리)."""
    def pick(key):
        for r in rows or []:
            se = re.sub(r"\s+", "", r.get("se") or "")
            if key in se and "우선" not in se + (r.get("stock_knd") or ""):
                v = _parse_num(r.get("thstrm"))
                if v is not None:
                    return v, r
        return None, None
    dps, row = pick("주당현금배당금")
    if not dps:
        return None
    yld, _ = pick("현금배당수익률")
    stlm, rcp = str(row.get("stlm_dt") or ""), str(row.get("rcept_no") or "")
    date = (stlm if re.fullmatch(r"\d{4}-\d{2}-\d{2}", stlm)
            else f"{rcp[:4]}-{rcp[4:6]}-{rcp[6:8]}" if re.fullmatch(r"\d{14}", rcp) else None)
    if not date:
        return None
    return {"code": code, "name": name, "kind": "dividend", "date": date, "title": f"결산 배당 {dps:,.0f}원",
            "detail": f"{year}년 결산 보통주 주당 현금배당 {dps:,.0f}원" + (f" · 시가배당률 {yld:g}%" if yld else ""),
            "rcpNo": rcp or None, "via": "alotMatter"}


def _corp_events_step(data, prev, daily=False):
    """data.json.corpEvents 를 만든다 — 일일 런(KST 09·16·22시)마다. 그 밖의 런·키 없음은 직전 블록을 그대로 잇는다.

    공시검색(list)은 일일 런마다 다시 본다 — 잠정실적·배당결정은 대개 장중·장 마감 뒤에 나와 09시 한 번으로는 홈의
    「오늘 공시」가 늘 빈다(2026-10-02 리뷰). 배당에 관한 사항(alotMatter)·기업코드 목록은 KST 하루 한 번(첫 일일 런)이다.
    한 종목 실패면 그 종목의 직전 일정만, 전 종목 실패·기업코드 0건이면 직전 블록 전체를 preserved 로 잇는다.
    호출 = 일일 런마다 종목당 1콜 + 하루 한 번 종목당 1~2콜(30종목 → 하루 최대 150콜, 일 한도 2만) + 맵에 없는 종목이
    생긴 런의 기업코드 목록(zip) 1콜.
    """
    pce = (prev or {}).get("corpEvents")
    pce = pce if isinstance(pce, dict) else None
    now = datetime.now(KST)
    today = now.date()
    if not OPENDART_API_KEY or not daily:
        if pce:
            data["corpEvents"] = pce
        if not OPENDART_API_KEY:
            log("[DART] OPENDART_API_KEY 없음 — 배당·실적 일정 건너뜀(직전 값 유지)")
        return
    first = not (pce and pce.get("asOf") == today.isoformat())     # 오늘 첫 일일 런 = 배당 표까지
    targets = _corp_targets(data, prev)
    if not targets:
        if pce:
            data["corpEvents"] = _mark_preserved(pce)
        log("[DART] 대상 0종목(거래대금 순위 · 직전 대상 모두 없음) — 직전 블록 유지")
        return
    cmap = dict((pce or {}).get("corpMap") or {})
    try:   # 맵에 없는 종목이 있을 때만 목록(zip)을 받는다 — 거래대금 상위가 바뀐 16·22시 런도 새 종목을 잡는다
        import fetch_fundamentals as _ff
        cmap = _ff.build_corp_map([c for c, _ in targets], cmap, get=requests.get, key=OPENDART_API_KEY)
        for c, _ in targets:
            cmap.setdefault(c, "")          # 기업코드 목록에 없는 종목(우선주 등) — 다음 런에 다시 받지 않게
    except Exception as e:
        log(f"[DART] 기업코드 목록 실패: {_scrub_err(e)}")
    cmap = {c: cmap[c] for c, _ in targets if c in cmap}         # 이번 대상만 남긴다(공개 파일이 끝없이 불지 않게)
    start = today - timedelta(days=CORP_EVENTS_DAYS)
    year = today.year - 1 if today.month >= 4 else today.year - 2     # 사업보고서는 결산 뒤 3월 말까지 낸다
    prev_items = {}
    for it in (pce or {}).get("items") or []:
        prev_items.setdefault(it.get("code"), []).append(it)
    mapped = [(c, n) for c, n in targets if cmap.get(c)]
    if targets and not mapped:
        if pce:
            data["corpEvents"] = _mark_preserved(pce)
        log(f"[DART] 대상 {len(targets)}종목에 기업코드가 하나도 없다 — 직전 블록 유지(오늘 다음 일일 런이 다시 묻는다)")
        return
    items, failed = [], []
    for code, name in mapped:
        try:
            j = _dart_get("list.json", corp_code=cmap[code], bgn_de=start.strftime("%Y%m%d"),
                          end_de=today.strftime("%Y%m%d"), pblntf_ty="I", page_count=100)
            if (j.get("total_page") or 1) > 1:
                log(f"[DART] {code} 거래소공시 {j.get('total_count')}건 — 첫 100건만 봤다")
            evs = _dart_list_events(j.get("list"), code, name)
            if first:
                for y in (year, year - 1):
                    dv = _dart_dividend_event(_dart_get("alotMatter.json", corp_code=cmap[code], bsns_year=str(y),
                                                        reprt_code="11011").get("list"), code, name, y)
                    if dv:
                        evs.append(dv)
                        break
            else:                            # 오늘 이미 받은 결산 배당은 그대로 잇는다
                evs += [x for x in prev_items.get(code, []) if x.get("via") == "alotMatter"]
            items += evs
        except Exception as e:
            failed.append(code)
            at = now.isoformat(timespec="seconds")
            items += [dict(x, preserved=True, preservedAt=(x.get("preserved") and x.get("preservedAt")) or at)
                      for x in prev_items.get(code, [])]
            log(f"[DART] {code} 오류 — 직전 일정 유지: {_scrub_err(e)}")
    if mapped and len(failed) == len(mapped):
        if pce:
            data["corpEvents"] = _mark_preserved(pce)
        log(f"[DART] {len(mapped)}종목 전부 실패 — 직전 블록 유지")
        return
    data["corpEvents"] = {"asOf": today.isoformat(), "from": start.isoformat(),
                          "source": "OpenDART (공시검색·배당에 관한 사항)",
                          "items": sorted(items, key=lambda x: (x["date"], x["code"]), reverse=True),
                          "targets": len(targets), "corpMap": cmap}
    data["sources"]["corpEvents"] = "OpenDART"
    log(f"[DART] 배당·실적 일정 {len(items)}건 — 대상 {len(targets)}종목(기업코드 {len(mapped)}·실패 {len(failed)}"
        f"{'' if first else '·배당 표는 오늘 첫 런 것'})")


def _naver_session():
    sess = requests.Session()
    sess.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
        "Referer": "https://finance.naver.com/",
        "Connection": "close",
    })
    try:
        sess.get("https://finance.naver.com/", timeout=10)
    except Exception:
        pass
    return sess


def _is_daily_run():
    """일일 런(KST 09·16·22시, workflow 가 AV_FETCH_FULL=1 을 건다)인가. 죽은 예비 경로(중계 Worker · allorigins ·
    kr.investing — 7일 내내 매 런 연속 실패, 2026-12-03 감사)는 여기서만 부른다 — 풀·경량 런은 호출 자체를 하지 않는다."""
    return os.environ.get("AV_FETCH_FULL", "").strip() in ("1", "true", "yes")


def _get_via_proxies(target_url, headers=None, timeout=15, expect_json=True):
    """대상 URL 을 직접 호출하고, 실패 시 저장소 전용 중계를 시도.

    GitHub Actions 러너 IP 가 Naver/TradingEconomics 등에서 차단되는 케이스 회피 목적.
    시세 조회는 저장소 전용 Cloudflare Worker(헤더 주입 · 호스트 화이트리스트)까지만 거친다 — 남의 공개 중계는 쓰지 않는다.
    반환: 응답 JSON (또는 expect_json=False 일 때 raw text).
    """
    headers = headers or {}
    candidates = [target_url]
    if _is_daily_run():        # 중계 Worker 는 일일 런에서만 — 풀 · 경량 런은 매번 헛호출이었다
        candidates.append(f"https://ecom-dashboard-proxy.e-hcg.workers.dev/?url={quote_plus(target_url)}")
    for url in candidates:
        try:
            r = requests.get(url, headers=headers, timeout=timeout)
            if r.status_code != 200:
                continue
            if expect_json:
                try:
                    return r.json()
                except ValueError:
                    continue
            else:
                return r.text
        except Exception:
            continue
    return None


def fetch_naver_stock_movers(market="kospi", top_n=10):
    """네이버 금융 등락률 페이지 폴백.

    finance.naver.com HTML 스크래핑. (m.stock.naver.com 모바일 JSON 경로는 2026-11-12 이후 HTTP 400 만 받아 2026-12-03 삭제)
    """
    import re as _re
    market_lc = "kosdaq" if market == "kosdaq" else "kospi"
    market_uc = "KOSDAQ" if market == "kosdaq" else "KOSPI"
    sosok = "1" if market == "kosdaq" else "0"
    today = datetime.now(KST).strftime("%Y-%m-%d")

    log(f"[Naver] {market_uc} HTML 스크래핑 시도")
    sess = _naver_session()

    def _scrape(url):
        try:
            r = sess.get(url, timeout=15)
            if r.status_code != 200:
                log(f"[Naver] {url} HTTP {r.status_code}")
                return []
            r.encoding = "euc-kr"
            html = r.text
        except Exception as e:
            log(f"[Naver] 스크래핑 오류: {e}")
            return []
        items = []
        # 패턴1: 종목 링크 (코드 포함) + 가격 + 등락률 + 거래량
        # <a href="/item/main.naver?code=NNNNNN" class="tltle">종목명</a>
        # <td class="number">가격</td> <td>...</td> ... <span>±N.NN%</span> ... <td class="number">거래량</td>
        rows_pat = _re.findall(
            r'<a\s+href="/item/main\.naver\?code=(\d+)"[^>]*class="tltle"[^>]*>([^<]+)</a>'
            r'(.*?)</tr>',
            html, _re.DOTALL)
        for code, name, rest in rows_pat:
            # rest 안에서 가격/등락률/거래량 추출
            numbers = _re.findall(r'<td[^>]*class="number"[^>]*>([^<]+)</td>', rest)
            chg_match = _re.search(r'([+\-]?[\d.]+)%', rest)
            if len(numbers) < 2 or not chg_match: continue
            try:
                price = float(numbers[0].replace(",", "").strip())
                chg = float(chg_match.group(1))
                # 거래량은 보통 5번째 number 컬럼 (가격, 전일비, 등락률, 매도호가, 거래량…)
                vol = 0
                for n in numbers[2:]:
                    cleaned = n.replace(",", "").strip()
                    if cleaned.isdigit():
                        v = int(cleaned)
                        if v > 100:  # 의미 있는 거래량(>100주)
                            vol = v
                            break
                items.append({"name": name.strip(), "code": code, "price": price, "chg": chg, "vol": vol, "as_of": today})
            except (ValueError, TypeError):
                continue
        # 패턴2 (구식): <a class="tltle">종목명</a> 만 (코드 없음)
        if not items:
            rows_pat = _re.findall(
                r'<a[^>]*class="tltle"[^>]*>([^<]+)</a>'
                r'(?:.*?<td class="number">([\d,\.]+)</td>)'
                r'(?:.*?<span[^>]*>\s*([+\-]?[\d\.]+)%)',
                html, _re.DOTALL)
            for name, price_str, chg_str in rows_pat:
                try:
                    price = float(price_str.replace(",", ""))
                    chg = float(chg_str)
                    items.append({"name": name.strip(), "code": "", "price": price, "chg": chg, "vol": 0, "as_of": today})
                except (ValueError, TypeError):
                    continue
        return items

    if not gainers:
        gainers = _scrape(f"https://finance.naver.com/sise/sise_rise.naver?sosok={sosok}")[:top_n]
    if not losers:
        losers  = _scrape(f"https://finance.naver.com/sise/sise_fall.naver?sosok={sosok}")[:top_n]

    if gainers:
        log(f"[Naver] {market_uc} 상승Top: {gainers[0]['name']} +{gainers[0]['chg']}% ({len(gainers)}건)")
    else:
        log(f"[Naver] {market_uc} 상승 종목 수집 실패")
    if losers:
        log(f"[Naver] {market_uc} 하락Top: {losers[0]['name']} {losers[0]['chg']}% ({len(losers)}건)")
    else:
        log(f"[Naver] {market_uc} 하락 종목 수집 실패")
    return (gainers or None), (losers or None)


def fetch_krx_etf_movers(top_n=10):
    """KRX ETF 등락률 상위/하위 조회. 실패 또는 모든 등락률 0% 시 Naver Finance 폴백."""
    if _kr_daily_ready():
        rows, basd = fetch_krx_latest("/etp/etf_bydd_trd")   # /eto/ 는 404, /etp/ 가 맞다(2026-09-30 무키 탐침 401)
        if rows:
            parsed = []
            for row in rows:
                name = row.get("ISU_NM") or ""
                code = (row.get("ISU_CD") or row.get("ISU_SRT_CD") or "").strip()   # 명세 = ISU_CD
                price = _parse_num(row.get("TDD_CLSPRC") or row.get("CLSPRC"))
                chg_rt = _parse_num(row.get("FLUC_RT"))
                # FLUC_RT 가 0 또는 누락된 경우 CMPPREVDD_PRC (전일대비)와 가격으로 직접 계산
                if (chg_rt is None or chg_rt == 0) and price:
                    diff = _parse_num(row.get("CMPPREVDD_PRC"))
                    if diff is not None and (price - diff) > 0:
                        chg_rt = round(diff / (price - diff) * 100, 2)
                if price and price > 0 and chg_rt is not None:
                    parsed.append({"name": name, "code": code, "price": price, "chg": chg_rt, "as_of": basd})
            if parsed:
                # 모든 등락률이 0이면 데이터가 오래된 것 — Naver 폴백
                non_zero = [p for p in parsed if p["chg"] != 0]
                if len(non_zero) >= 3:
                    gainers = sorted(parsed, key=lambda x: x["chg"], reverse=True)[:top_n]
                    losers  = sorted(parsed, key=lambda x: x["chg"])[:top_n]
                    log(f"[KRX-ETF] {len(parsed)}건 (비영점 {len(non_zero)}건) - {basd}")
                    return gainers, losers
                else:
                    log(f"[KRX-ETF] 등락률 0% 우세 ({len(non_zero)}/{len(parsed)}) - Naver 폴백")
    # KRX 실패 → Naver ETF 폴백
    return fetch_naver_etf_movers(top_n)


def fetch_naver_etf_movers(top_n=10):
    """Naver Finance ETF 목록(finance.naver.com/api/sise/etfItemList.nhn)에서 등락 상위 조회.

    GHA IP 차단 회피 — 일일 런은 중계 프록시로도 시도(_get_via_proxies).
    m.stock.naver.com 모바일 ETF JSON 두 곳(domesticEtfList · domestic)은 HTTP 400 만 받아(2026-12 확인) 지웠다 —
    남겨 두면 일일 런마다 중계 Worker 가 400 으로 실패 원천에 찍혔다(종목 등락 쪽은 2026-12-03 에 먼저 지움).
    """
    today = datetime.now(KST).strftime("%Y-%m-%d")
    desktop_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
        "Accept": "application/json,text/plain,*/*",
        "Accept-Language": "ko-KR,ko;q=0.9",
        "Referer": "https://finance.naver.com/",
    }

    # 전통 API (직접 + 프록시)
    data = _get_via_proxies(
        "https://finance.naver.com/api/sise/etfItemList.nhn?etfType=0",
        headers=desktop_headers, timeout=15, expect_json=True,
    )
    if data:
        rows = data.get("result", {}).get("etfItemList", [])
        parsed = []
        for row in rows:
            name = row.get("itemname") or ""
            code = (row.get("itemcode") or "").strip()
            price = _parse_num(row.get("nowVal"))
            chg = _parse_num(row.get("changeRate"))
            if chg is None or chg == 0:
                chg_val = _parse_num(row.get("changeVal"))
                if chg_val is not None and price and price > 0:
                    chg = round(chg_val / (price - chg_val) * 100, 2) if (price - chg_val) > 0 else 0.0
            if name and price:
                parsed.append({"name": name.strip(), "code": code, "price": price, "chg": chg or 0.0, "as_of": today})
        if parsed:
            non_zero = [p for p in parsed if p["chg"] != 0]
            if len(non_zero) >= 3:
                gainers = sorted(parsed, key=lambda x: x["chg"], reverse=True)[:top_n]
                losers  = sorted(parsed, key=lambda x: x["chg"])[:top_n]
                log(f"[NaverETF] 성공: {len(parsed)}건 (non-zero {len(non_zero)})")
                return gainers, losers
            log(f"[NaverETF] 등락률 모두 0")

    log(f"[NaverETF] 실패 또는 등락률 0")
    return None, None


# 주요 한국 ETF 30종 (Yahoo Finance 심볼) — pykrx/Naver 모두 실패 시 폴백
# KODEX/TIGER/KBSTAR 주력 ETF 위주, 시가총액·거래대금 상위
# ETF 코드 매핑: data.krx.co.kr 통계 기반 (2026년 5월 기준 상위 ETF)
YF_KR_ETF_FALLBACK = [
    ("069500.KS", "KODEX 200"),
    ("102110.KS", "TIGER 200"),
    ("114800.KS", "KODEX 인버스"),
    ("122630.KS", "KODEX 레버리지"),
    ("233740.KS", "KODEX 코스닥150 레버리지"),
    ("251340.KS", "KODEX 코스닥150선물인버스"),
    ("252670.KS", "KODEX 200선물인버스2X"),
    ("305720.KS", "KODEX 2차전지산업"),
    ("091170.KS", "KODEX 은행"),
    ("091160.KS", "KODEX 반도체"),
    ("139660.KS", "TIGER 200IT"),
    ("117460.KS", "KODEX 에너지화학"),
    ("139260.KS", "TIGER 200 IT"),
    ("305540.KS", "TIGER 2차전지테마"),
    ("371460.KS", "TIGER 차이나전기차SOLACTIVE"),
    ("098560.KS", "TIGER 방송통신"),
    ("228790.KS", "TIGER 화장품"),
    ("228810.KS", "TIGER 미디어컨텐츠"),
    ("117700.KS", "KODEX 철강"),
    ("139220.KS", "TIGER 200건설"),
    ("266150.KS", "KBSTAR 200건설"),
    ("139250.KS", "TIGER 200에너지화학"),
    ("261240.KS", "KODEX 미국S&P500선물(H)"),
    ("133690.KS", "TIGER 미국나스닥100"),
    ("360750.KS", "TIGER 미국S&P500"),
    ("381170.KS", "TIGER 미국필라델피아반도체나스닥"),
    ("114260.KS", "KODEX 국고채3년"),
    ("130680.KS", "TIGER 원유선물Enhanced(H)"),
    ("132030.KS", "KODEX 골드선물(H)"),
    ("139310.KS", "TIGER 200금융"),
]


def fetch_yf_kr_etf_movers(top_n=10):
    """yfinance 로 주요 한국 ETF 30종 일일 등락률 폴백 조회.

    pykrx + Naver 모두 실패 시 마지막 폴백. yfinance 는 globally accessible 하여
    GHA IP 차단 가능성이 가장 낮음. 단, 한국 ETF 30종만 커버하므로 'Top10' 의
    품질은 시장 전체 대비 약간 떨어질 수 있음.
    """
    today = datetime.now(KST).strftime("%Y-%m-%d")
    parsed = []
    for sym, name in YF_KR_ETF_FALLBACK:
        try:
            res = fetch_yf(sym)
            if not res:
                continue
            code = sym.split(".")[0]
            parsed.append({
                "name": name,
                "code": code,
                "price": res.get("price"),
                "chg": res.get("change", 0.0),
                "as_of": today,
            })
        except Exception:
            continue
    if len(parsed) < 5:
        log(f"[YF-ETF] 폴백 데이터 부족 ({len(parsed)}건) — 사용 불가")
        return None, None
    non_zero = [p for p in parsed if p["chg"] != 0]
    if len(non_zero) < 3:
        log(f"[YF-ETF] 등락률이 대부분 0 — 사용 불가")
        return None, None
    gainers = sorted(parsed, key=lambda x: x["chg"] or 0, reverse=True)[:top_n]
    losers = sorted(parsed, key=lambda x: x["chg"] or 0)[:top_n]
    log(f"[YF-ETF] 폴백 성공: {len(parsed)}건 (gainers/losers 각 {top_n})")
    return gainers, losers


# ============================================================
# FRED API (미국 경제 지표)
# ============================================================
def fetch_fred_series(series_id, limit=1, units=None):
    """FRED API에서 시계열 데이터 최신값 조회.

    units: FRED 서버측 변환 — 예) "pc1" = 전년동기비 % (Percent Change from Year Ago).
           레벨 시리즈를 성장률로 받을 때 사용 (별도 계산·계절성 처리 불필요).

    일시적 네트워크/FRED 응답 지연으로 단발 실패하면 그 시리즈(예: VIXCLS)가
    통째로 누락되고, 그 누락이 _preserve_*() 로도 못 막히는 케이스가 있었다.
    (KST 09:00 일일 풀런이 FRED 전체를 한 번에 호출 → 한 번의 블립이 us/uk 의
     FRED 지표 16개를 날렸음.) 짧은 백오프로 최대 3회 재시도하여 전수 손실을 방지.
    """
    if not FRED_API_KEY:
        return None
    last_err = None
    for attempt in range(3):
        try:
            params = {
                "series_id": series_id,
                "api_key": FRED_API_KEY,
                "file_type": "json",
                "limit": limit,
                "sort_order": "desc",
            }
            if units:
                params["units"] = units
            _fred_pace()
            r = requests.get(
                f"{FRED_BASE}/series/observations",
                params=params,
                timeout=20,
            )
            r.raise_for_status()
            obs = r.json().get("observations", [])
            if not obs:
                return None
            vals = []
            for o in obs:
                v = _parse_num(o.get("value"))
                if v is not None:
                    vals.append({"date": o["date"], "value": v})
            return vals if vals else None
        except Exception as e:
            last_err = e
            if attempt < 2:
                # 429(요청 한도 120회/분)는 짧게 기다리면 또 걸린다 — 길게 쉰다(2026-11-04: 94콜 중 8콜 429)
                _time.sleep((6 if "429" in str(e) else 1.5) * (attempt + 1))
    log(f"[FRED] {series_id} 오류(재시도 3회 소진): {last_err}")
    return None


_FRED_LAST = [0.0]
_FRED_LOCK = _threading.Lock()
FRED_MIN_GAP_S = 0.55   # FRED 한도 = 키당 분당 120회 → 0.5초 간격이 상한. 근원 물가 · 일간 국제 계열을 더한 뒤 429 가 났다


def _fred_pace():
    """직전 FRED 요청과 FRED_MIN_GAP_S 이상 띄운다(응답이 빨라 연달아 쏠 때만 실제로 기다린다)."""
    with _FRED_LOCK:                                  # 동시에 부르는 묶음도 한 줄로 세운다(한도는 키 하나에 걸린다)
        wait = _FRED_LAST[0] + FRED_MIN_GAP_S - _time.monotonic()
        if wait > 0:
            _time.sleep(wait)
        _FRED_LAST[0] = _time.monotonic()


def fetch_fred_latest(series_id):
    """FRED 최신값 (float) 반환."""
    obs = fetch_fred_series(series_id)
    if obs:
        return obs[0]["value"]
    return None


def fetch_dubai_crude():
    """두바이 현물유 가격 — FRED POILDUBUSDM (Global price of Dubai Crude, USD/bbl).

    두바이유는 중동·아시아 원유의 핵심 벤치마크지만 무료 '일별 현물' API 가 드물다.
    FRED 의 IMF 기반 시리즈(월간, 약 1~2개월 지연)로 신뢰성 있는 값과 시계열을 확보한다.
    yfinance 에는 두바이 현물/선물 티커가 없어 FRED 가 가장 안정적인 무료 소스.
    Returns: ({"price","change"}, history[{date,close}...] asc) 또는 (None, None).
    """
    obs = fetch_fred_series("POILDUBUSDM", limit=72)  # 최근 6년치 월간 (desc 정렬)
    if not obs:
        return None, None
    # 이상치 제거 — FRED 최신 관측치가 가끔 비정상값으로 들어온다(예: 2026-03 에 126.71 로 +85%).
    # 월간 원유가는 ±45% 넘게 튀지 않으므로, '과거→현재' 순으로 보며 직전 유효값 대비
    # 과도하게 벗어난 점(주로 맨 끝 최신 점)을 버린다.
    asc = [o for o in reversed(obs) if o.get("value") and o["value"] > 0]
    if not asc:
        return None, None
    clean = []
    for o in asc:  # 과거 → 현재
        v = o["value"]
        if clean:
            ref = clean[-1]["value"]  # 직전(더 과거) 유효값
            if ref and abs(v - ref) / ref > 0.45:
                log(f"[FRED] 두바이유 이상치 제외: {o.get('date')}={v} (직전 {ref})")
                continue
        clean.append({"date": o["date"], "value": v})
    latest = clean[-1]["value"]
    prev = clean[-2]["value"] if len(clean) > 1 else latest
    change = ((latest - prev) / prev * 100.0) if prev else 0.0
    hist = [{"date": o["date"], "close": round(o["value"], 2)} for o in clean]
    return {"price": round(latest, 2), "change": round(change, 2)}, hist


def _dubai_source_label(dub):
    """오피넷 일별 값이면 그 표기(비공식 + FRED 월평균 보조)를, 아니면 FRED 월간 표기를 돌려준다."""
    if (dub or {}).get("unofficial"):
        return "오피넷 국제유가 일별(비공식 페이지) + FRED POILDUBUSDM 월평균"
    return "FRED POILDUBUSDM (두바이 현물유, 월간)"


def fetch_fred_economic_indicators():
    """주요 미국 경제 지표 일괄 조회 (최신 값 + 24개 시점 시계열)."""
    if not FRED_API_KEY:
        log("[FRED] API 키 없음 — 건너뜀")
        return {}
    indicators = {
        "vix":         ("VIXCLS",         "VIX 변동성 지수"),
        "ff_rate":     ("FEDFUNDS",        "미국 기준금리"),
        "cpi_us":      ("CPIAUCSL",        "미국 CPI (계절조정)"),
        "pce_us":      ("PCEPI",           "미국 PCE"),
        "unemployment":("UNRATE",          "미국 실업률"),
        "gdp_us":      ("GDP",             "미국 GDP (연환산, 조달러)"),
        # 미국 GDP '성장률' — BEA 헤드라인(실질, 전기비 연율 SAAR). 캘린더용.
        # gdp_us(명목 수준)의 단순 전기비%는 발표치(예: +1.6%)와 다르므로 별도 시리즈 사용.
        "gdp_growth_us":("A191RL1Q225SBEA", "미국 실질GDP 성장률 (전기비 연율, BEA)"),
        "hy_spread":   ("BAMLH0A0HYM2",    "하이일드 스프레드"),
        "us10y":       ("GS10",            "미국 10년 국채"),
        "us2y":        ("GS2",             "미국 2년 국채"),
        # ⚠ DXY 는 FRED 에 없음. 아래는 Broad Dollar Index (참고용, 1월 2006=100 베이스).
        # 실제 DXY (1973=100, ICE 발표) 는 fetch_dxy_from_yf() 가 yfinance 로 별도 페치.
        "broad_dollar":("DTWEXBGS",        "달러 인덱스 (브로드, 2006=100)"),
        "m2_us":       ("M2SL",            "미국 M2 통화량"),
        # 산업생산지수 (월간, 2017=100, 계절조정) — 미국 IP 카드용
        "ip_us":       ("INDPRO",          "미국 산업생산지수 (2017=100, 계절조정)"),
        # PPI — 캘린더의 미국 PPI 이벤트가 잘못 CPI 값을 가져오던 문제 해결.
        # WPSFD4 = "Producer Price Index by Commodity: Final Demand" (월간, 2009.11=100)
        "ppi_us":      ("PPIFIS",          "미국 PPI 최종재 (월간, Final Demand)"),
        # 소매판매 — 캘린더 미국 소매판매 이벤트 백필용
        # 발표 · 컨센서스 기준 = 소매 · 음식점 전체(RSAFS). 음식점 제외(RSXFS)는 9월 +0.72% vs 발표 +0.8% 로 어긋났다(2026-11-15, D4)
        "retail_us":   ("RSAFS",           "미국 소매판매 (소매·음식점 전체, 백만USD)"),
        # 비농업고용 (NFP, 월간 수준, 단위: 천명) — 캘린더 NFP 백필용
        "nfp_us":      ("PAYEMS",          "미국 비농업고용 (PAYEMS, 천명)"),
        # FOMC 목표금리 상한 (일간, 결정 즉시 반영) — FEDFUNDS(실효율)보다 정확
        "ff_target":   ("DFEDTARU",        "미국 기준금리 목표 상한 (FOMC 발표)"),
        # ── 2026-08 신규 ─────────────────────────────────────────────────
        # 대시보드에 주간·일간 빈도의 미국 실물/침체 지표가 없었다. 월간 지표만으로는
        # 한 달에 한 번만 그림이 바뀌어 '최신'이라는 말이 무의미하다.
        "claims_us":   ("ICSA",            "미국 신규 실업수당 청구 (주간, 명)"),
        "t10y2y_us":   ("T10Y2Y",          "미국 장단기 금리차 10Y-2Y (일간, %p)"),
        "sentiment_us":("UMCSENT",         "미국 소비자심리지수 (미시간대)"),
        # 근원 물가(2026-11-04) — 연준·시장이 보는 건 근원인데 헤드라인만 있었다(메르 렌즈 core_cpi_us 가 헤드라인을 쓰던 이유).
        "core_cpi_us": ("CPILFESL",        "미국 근원 CPI (식품·에너지 제외, 계절조정)"),
        "core_pce_us": ("PCEPILFE",        "미국 근원 PCE 물가지수 (식품·에너지 제외)"),
        # ── 2026-09 신규: 유동성 3형제(메르 렌즈 사슬 C3) ────────────────
        # 단위가 서로 다르다 — RRP 는 십억USD, TGA·지준은 백만USD. 여기서는 FRED 원값을
        # 그대로 싣고, 나란히 놓고 읽는 메르 렌즈 쪽 사전이 scale 로 십억USD 로 맞춘다.
        "rrp_us":      ("RRPONTSYD",       "미 역레포 잔액 (일간, 십억USD)"),
        "tga_us":      ("WTREGEN",         "미 재무부 일반계정 TGA (주간, 백만USD)"),
        "reserves_us": ("WRESBAL",         "미 지급준비금 잔액 (주간, 백만USD)"),
    }
    # 시리즈별 빈도에 맞는 limit (분기/연 단위 차트 표시 위해 5년치 이상 확보)
    # daily 시리즈: 1300 (≈5년), monthly: 60 (5년), quarterly: 20 (5년)
    FRED_LIMITS = {
        # daily series
        "vix":         1300,
        "hy_spread":   1300,
        "t10y2y_us":   1300,   # 일간 — 침체 신호 곡선은 5년치가 있어야 의미가 있다
        "claims_us":   260,    # 주간 5년치
        "sentiment_us": 60,    # 월간 5년치
        "rrp_us":      1300,   # 일간 5년치
        "tga_us":      260,    # 주간 5년치
        "reserves_us": 260,    # 주간 5년치
        "us10y":       60,   # GS10 is monthly
        "us2y":        60,
        "ff_rate":     60,
        "ff_target":   1300, # DFEDTARU daily — 5y history for step-chart
        "broad_dollar":1300, # DTWEXBGS is daily — 5y history for chart
        # monthly series
        "cpi_us":      60,
        "pce_us":      60,
        "unemployment":60,
        "m2_us":       60,
        "ip_us":       60,
        "ppi_us":      60,
        "retail_us":   60,
        "nfp_us":      60,
        # quarterly series
        "gdp_us":      20,
        "gdp_growth_us": 24,  # A191RL1Q225SBEA — 분기 성장률 6년치
    }
    result = {}
    for key, (series_id, desc) in indicators.items():
        limit = FRED_LIMITS.get(key, 60)
        obs = fetch_fred_series(series_id, limit=limit)
        if obs:
            history = {o["date"]: o["value"] for o in obs}
            result[key] = {
                "value": obs[0]["value"],
                "period": obs[0]["date"],
                "desc": desc,
                "source": f"FRED:{series_id}",
                "history": history,
            }
            log(f"[FRED] {series_id}: {obs[0]['value']} ({obs[0]['date']}) +{len(history)}점 시계열")
        else:
            log(f"[FRED] {series_id}: 데이터 없음")
    # 미시간대 소비심리 — FRED UMCSENT 는 한 달 늦게 싣는다. 미시간대 CSV 가 더 새 달을 주면 그것으로 바꾼다
    # (같은 지수 · 같은 확정치). 실패하거나 더 새롭지 않으면 FRED 값을 그대로 둔다.
    try:
        um = intl_sources.fetch_umich_sentiment()
        fr = result.get("sentiment_us")
        if um and (not fr or str(um["period"]) > str(fr.get("period") or "")):
            result["sentiment_us"] = um
            log(f"[UMich] 소비심리 {um['value']} ({um['period']}) — FRED({(fr or {}).get('period')})보다 새 달")
    except Exception as e:
        log(f"[UMich] 소비심리 실패(FRED 유지): {e}")
    return result


# ─── FRED 국제 시리즈 (일본/유로존/중국/독일/영국) ──────────────
# FRED 의 international 데이터는 OECD/IMF/Eurostat 가 원본인 경우가 많음.
# 각 시리즈 id 는 fred.stlouisfed.org/searchresults 에서 확인.
FRED_INTL_INDICATORS = {
    # gdp_yoy: 동일 레벨 시리즈를 FRED units=pc1(전년동기비 %)로 받은 성장률.
    #   '주요 경제 지표' GDP 카드가 국가별로 레벨/성장률이 섞여 있던 것을 성장률로 통일하기
    #   위한 키. 기존 gdp(레벨) 키는 캘린더 전기비 계산 등 기존 소비처가 있어 유지한다.
    # ⚠️ 2026-08 감사: FRED 가 OECD MEI 계열(*MINMEI/*MISMEI/LRHUTTTTEZ*)을 전면 폐기했다.
    #    fredgraph.csv 로 원본을 직접 확인한 결과 시리즈 자체가 아래 날짜에서 끝나 있다 —
    #    수집 버그가 아니라 소스 사망이므로, 대체가 있으면 교체하고 없으면 제거했다.
    #      JPNCPIALLMINMEI 2021-06 / JPNPROINDMISMEI 2024-03 / CHNCPIALLMINMEI 2025-04
    #      CHNPROINDMISMEI 없음    / DEUCPIALLMINMEI 2025-03 / GBRCPIALLMINMEI 2025-03
    #      LRHUTTTTEZM156S 2023-01 / CLVMNACSCAB1GQUK 2020-07 / IRSTCB01GBM156N 없음
    #    유로존 실업률·중국 CPI·영국 CPI 는 scripts/intl_sources.py(ECB·OECD)가 담당한다.
    #    일본 CPI·광공업생산과 중국 산업생산은 OECD 도 같은 상류라 끊겨 대체 미확정 —
    #    죽은 시리즈를 계속 불러 2021년 값을 오늘 값처럼 보여주느니 빼는 편이 낫다.
    "jp": {
        "gdp":          ("JPNRGDPEXP",       "일본 실질GDP (분기, 십억엔)"),
        "gdp_yoy":      ("JPNRGDPEXP",       "일본 실질GDP 성장률 (YoY %)", "pc1"),
        # 실업률(unemployment_jp)은 2026-11-04 intl_sources(DBnomics STATJP 노동력조사)로 옮겼다 — FRED OECD 는 1개월 늦다.
        "base_rate":    ("IRSTCI01JPM156N",  "일본 정책금리 (BOJ 무담보 익일물 유도목표)"),
        # 일본 산업생산지수 (OECD 시계열, 2015=100, 계절조정)
        # 일본 10년 국채 수익률 (OECD 장기국채금리, 월별) — 카톡 07·21시 차트용.
        #   ⚠ FRED 에 일본 국채는 월별만 있어 인트라데이/일별이 없다(미국·한국은 일별 yieldCurve 사용).
        #   economicIndicators.jp.bond10y_jp.history(월별)로 저장된다.
        "bond10y":      ("IRLTLT01JPM156N",  "일본 10년 국채 (월별)"),
    },
    "eu": {
        "cpi":          ("CP0000EZ19M086NEST", "유로존 HICP (전체)"),
        "gdp":          ("CLVMNACSCAB1GQEA19", "유로존 실질GDP (백만유로)"),
        "gdp_yoy":      ("CLVMNACSCAB1GQEA19", "유로존 실질GDP 성장률 (YoY %)", "pc1"),
        "base_rate":    ("ECBDFR",            "ECB 예금금리"),
    },
    "cn": {
        "gdp":          ("MKTGDPCNA646NWDB",  "중국 GDP (USD)"),
        # 성장률(gdp_yoy_cn)은 2026-11-04 intl_sources(OECD 분기 실질)로 옮겼다 — 연간 명목 USD 는 1년 가까이 늦다.
    },
    "de": {
        "cpi":          ("CP0000DEM086NEST",  "독일 HICP (전체)"),
        "gdp":          ("CLVMNACSCAB1GQDE",  "독일 실질GDP"),
        "gdp_yoy":      ("CLVMNACSCAB1GQDE",  "독일 실질GDP 성장률 (YoY %)", "pc1"),
        # 실업률(unemployment_de)은 2026-11-04 intl_sources(Eurostat une_rt_m)로 옮겼다 — FRED OECD 는 2개월 늦다.
    },
    # 한국 — ECOS 가 주 소스라 여기엔 ECOS 에 없는 것만 둔다(키는 {key}_kr 로 붙는다).
    "kr": {
        "fx_reserves":  ("TRESEGKRM052N",     "한국 외환보유액 (금 제외, IMF IFS, 백만USD)"),
        # 상품수출액(exports_kr)은 2026-11-04 ECOS 관세청 통관(901Y118)으로 옮겼다 — FRED OECD 중계는 3개월 늦다.
    },
    "uk": {
        "gdp":          ("NGDPRSAXDCGBQ",     "영국 실질GDP (분기, IMF)"),
        "gdp_yoy":      ("NGDPRSAXDCGBQ",     "영국 실질GDP 성장률 (YoY %)", "pc1"),
        "unemployment": ("LRHUTTTTGBM156S",   "영국 실업률"),
    },
}


FRED_INTL_DAILY = {"ECBDFR": 1300}   # 일간 국제 계열 → limit(≈5년)


def fetch_fred_intl_indicators():
    """FRED 의 OECD/Eurostat/IMF 국제 시리즈에서 일본·유로존·중국·독일·영국 핵심 지표 조회 (시계열 포함)."""
    if not FRED_API_KEY:
        return {}
    out = {}
    for cc, ind_map in FRED_INTL_INDICATORS.items():
        cc_data = {}
        for key, spec in ind_map.items():
            series_id, desc = spec[0], spec[1]
            units = spec[2] if len(spec) > 2 else None   # 예: "pc1" = 전년동기비 %
            # 국제 시리즈는 대부분 월간이므로 limit=60 (5년). 일간 계열(ECB 예금금리)은 60점이 두 달이라
            # 차트가 2026-09 부터였다(2026-11-04 실측) — 일간은 5년치.
            obs = fetch_fred_series(series_id, limit=FRED_INTL_DAILY.get(series_id, 60), units=units)
            if obs:
                history = {o["date"]: o["value"] for o in obs}
                cc_data[f"{key}_{cc}"] = {
                    "value": obs[0]["value"],
                    "period": obs[0]["date"],
                    "desc": desc,
                    "source": f"FRED:{series_id}",
                    "history": history,
                }
                log(f"[FRED-INTL:{cc.upper()}] {series_id}: {obs[0]['value']} ({obs[0]['date']}) +{len(history)}점")
            else:
                log(f"[FRED-INTL:{cc.upper()}] {series_id}: 데이터 없음")
        if cc_data:
            out[cc] = cc_data
    return out


def fetch_fred_yield_curve_us():
    """FRED 미국 국채 수익률 곡선 조회 (DGS 시리즈).

    각 만기별 최근 252영업일(약 1년) 관측치를 받아:
    - current: 최신 종가
    - prev_month: 1개월 전 (~21영업일)
    - series: 시계열 [{date, value}, ...] - 채권 차트용
    """
    if not FRED_API_KEY:
        log("[FRED-YC] API 키 없음 — 수익률 곡선 건너뜀")
        return None
    terms = [
        ("1M",  "DGS1MO"),
        ("3M",  "DGS3MO"),
        ("6M",  "DGS6MO"),
        ("1Y",  "DGS1"),
        ("2Y",  "DGS2"),
        ("5Y",  "DGS5"),
        ("7Y",  "DGS7"),
        ("10Y", "DGS10"),
        ("20Y", "DGS20"),
        ("30Y", "DGS30"),
    ]
    current, prev_month = [], []
    series_used = []
    series_data = []  # 각 만기별 시계열
    for label, sid in terms:
        obs = fetch_fred_series(sid, limit=280)  # ~13개월(1년 비교점 확보)
        if not obs:
            current.append(None)
            prev_month.append(None)
            log(f"[FRED-YC] {sid} ({label}): 데이터 없음")
            continue
        cur = obs[0]["value"]
        # ~1개월 전 (영업일 기준 약 21개) — 부족하면 가장 오래된 값 사용
        pm = obs[21]["value"] if len(obs) > 21 else obs[-1]["value"]
        current.append(cur)
        prev_month.append(pm)
        series_used.append(sid)
        # 시계열을 오래된 → 최신 순으로 저장 (차트용)
        series_data.append({
            "tenor": label,
            "label": label,
            "fred_id": sid,
            "data": [{"date": o["date"], "value": o["value"]} for o in reversed(obs)],
        })
        log(f"[FRED-YC] {label}: {cur:.2f}% (1M전 {pm:.2f}%) - {len(obs)}일 시계열")
    if not series_used:
        return None
    return {
        "us": {
            "current": current,
            "prev_month": prev_month,
            "series": series_data,
            "source": "FRED: " + ", ".join(series_used),
        }
    }


_ecos_item_cache = {}


def _ecos_item_map(stat_code, limit=300):
    """ECOS 통계표의 {항목명: 항목코드}. 실패하면 빈 dict.

    항목코드를 소스에 하드코딩해 두면 상류가 번호를 바꿔도 알 길이 없고, 실제로
    817Y002 의 국고채 만기 매핑이 그렇게 어긋나 있었다(2026-08-14 실측). 이름으로
    찾으면 코드가 바뀌어도 따라간다.
    """
    if stat_code in _ecos_item_cache:
        return _ecos_item_cache[stat_code]
    out = {}
    if ECOS_API_KEY:
        try:
            url = f"{ECOS_BASE}/StatisticItemList/{ECOS_API_KEY}/json/kr/1/{limit}/{stat_code}"
            r = requests.get(url, timeout=20)
            r.raise_for_status()
            for row in r.json().get("StatisticItemList", {}).get("row", []):
                name, code = row.get("ITEM_NAME"), row.get("ITEM_CODE")
                if name and code:
                    out[name.strip()] = code
        except Exception as e:
            log(f"[ECOS] 항목목록({stat_code}) 조회 실패: {e}")
    _ecos_item_cache[stat_code] = out
    return out


def _ecos_ktb_code(items, years):
    """'국고채(5년)' 처럼 만기를 이름으로 찾아 항목코드 반환 (없으면 None)."""
    pat = re.compile(rf"국고채.*?(?<!\d){years}\s*년")
    for name, code in items.items():
        if pat.search(name) and "물가" not in name:      # 물가연동국고채 제외
            return code
    return None


def fetch_ecos_yield_curve_kr():
    """한국은행 ECOS API 로 한국 국고채 수익률 곡선 조회.

    시장금리 일별 (817Y002) — 주요 만기:
    - 010190000: 국고채(1년)
    - 010195000: 국고채(3년)
    - 010200000: 국고채(5년)
    - 010210000: 국고채(10년)
    - 010220000: 국고채(20년)
    - 010230000: 국고채(30년)
    - 010300000: 회사채(3년 AA-)
    - 010301000: 회사채(3년 BBB-)

    yieldCurveData.kr 의 terms 인덱스(['1M','3M','6M','1Y','2Y','5Y','7Y','10Y','20Y','30Y'])
    에 맞춰 데이터를 채움. 미수집 만기는 None.

    ⚠ 위 docstring 의 item code ↔ 만기 대응은 **틀렸었다**. 2026-08-14 토스증권 공식
    지표(KR_BOND_*)와 같은 날 값을 대조해 실측한 결과:
        010190000 = 1Y, 010195000 = **2Y**(3.617), 010200000 = **3Y**(3.782),
        010210000 = 10Y(4.297), 010220000 = 20Y(4.624), 010230000 = 30Y(4.686)
    즉 3년물이 '5Y' 슬롯에 들어가 화면의 국고채 5년이 실제로는 3년물이었고(3.781 vs
    실제 4.015), 5년물은 아예 수집되지 않고 있었다. 아래 매핑을 실측대로 고친다.
    5Y 후보 item code 는 확정 근거가 없어 '3Y < 5Y < 10Y' 를 만족할 때만 채택하고,
    아니면 None 으로 둔다(날조 금지).
    """
    if not ECOS_API_KEY:
        log("[ECOS-YC] API 키 없음 — 한국 국채 수익률 곡선 건너뜀")
        return None
    # (yieldCurveData.kr.terms 인덱스, ECOS item_code, label)
    # slot=None 은 '만기축에 칸이 없음' → kr.extra 에만 싣는다(3Y).
    terms_map = [
        (3,    "010190000", "1Y"),
        (4,    "010195000", "2Y"),
        (None, "010200000", "3Y"),   # 축에 3Y 칸 없음 — extra 로만 보관
        (7,    "010210000", "10Y"),
        (8,    "010220000", "20Y"),
        (9,    "010230000", "30Y"),
        # 5Y 는 마지막 — 채택 판정에 3Y·10Y 값이 이미 있어야 한다(순서 의존).
        (5,    "010205000", "5Y"),   # item code 미확정 → 3Y<v<10Y 검증 통과 시에만 채택
    ]
    # 항목코드는 이름으로 다시 확인한다 — 하드코딩 코드가 상류와 어긋난 게 이 버그의 원인.
    _items = _ecos_item_map("817Y002")
    if _items:
        terms_map = [
            (slot, _ecos_ktb_code(_items, label.rstrip("Y")) or code, label)
            for slot, code, label in terms_map
        ]
        log("[ECOS-YC] 항목코드 이름 기반 해석: "
            + ", ".join(f"{lab}={code}" for _s, code, lab in terms_map))
    extra = {}
    # yield curve 10개 슬롯 초기화
    current    = [None] * 10
    prev_month = [None] * 10
    series_data = []
    series_used = []
    # ECOS 시장금리는 일별 (D)
    now = datetime.now(KST)
    end_period = now.strftime("%Y%m%d")
    # 1년치 (약 252 영업일)
    start_period = (now - timedelta(days=400)).strftime("%Y%m%d")
    for slot, item_code, label in terms_map:
        try:
            url = f"{ECOS_BASE}/StatisticSearch/{ECOS_API_KEY}/json/kr/1/600/817Y002/D/{start_period}/{end_period}/{item_code}"
            r = requests.get(url, timeout=20)
            r.raise_for_status()
            rows = r.json().get("StatisticSearch", {}).get("row", [])
            if not rows:
                log(f"[ECOS-YC] {label} (item={item_code}): 데이터 없음")
                continue
            # TIME 오름차순 정렬 (오래된 → 최신)
            rows_sorted = sorted(rows, key=lambda x: x.get("TIME", ""))
            # 최신값
            latest = rows_sorted[-1]
            cur_val = _parse_num(latest.get("DATA_VALUE"))
            # 1개월 전 (영업일 기준 ~21번째 뒤에서부터)
            prev_val = None
            if len(rows_sorted) > 21:
                prev_val = _parse_num(rows_sorted[-22].get("DATA_VALUE"))
            else:
                prev_val = _parse_num(rows_sorted[0].get("DATA_VALUE"))
            if cur_val is None:
                continue
            if label == "3Y":
                # 만기축(10칸)에 3Y 칸이 없다 — 예전엔 5Y 칸에 넣어 화면이 3년물을
                # '5년'으로 표시했다. 이제 extra 로만 보관한다.
                extra["3Y"] = round(cur_val, 3)
                log(f"[ECOS-YC] 3Y: {cur_val:.3f}% (만기축 칸 없음 → extra)")
                continue
            if label == "5Y":
                # item code 미확정 — 3Y 와 10Y 사이가 아니면 다른 만기이므로 버린다.
                lo, hi = extra.get("3Y"), current[7]
                if lo is not None and hi is not None and not (lo < cur_val < hi):
                    log(f"[ECOS-YC] 5Y 후보 {cur_val:.3f}% 가 3Y({lo})~10Y({hi}) 밖 — 폐기")
                    continue
                log(f"[ECOS-YC] 5Y 후보 {cur_val:.3f}% 채택 (3Y~10Y 범위 검증 통과)")
            if slot is None:
                continue
            current[slot]    = round(cur_val, 3)
            prev_month[slot] = round(prev_val, 3) if prev_val is not None else None
            # 시계열 데이터 (차트용)
            ts = []
            for row in rows_sorted[-280:]:  # 최근 1년
                v = _parse_num(row.get("DATA_VALUE"))
                t = row.get("TIME")
                if v is not None and t and len(t) == 8:
                    # YYYYMMDD → YYYY-MM-DD
                    ts.append({"date": f"{t[:4]}-{t[4:6]}-{t[6:8]}", "value": v})
            if ts:
                series_data.append({
                    "tenor": label,
                    "label": label,
                    "ecos_item": item_code,
                    "data": ts,
                })
            series_used.append(f"{label}({item_code})")
            log(f"[ECOS-YC] {label}: {cur_val:.3f}% (1M전 {prev_val if prev_val is None else f'{prev_val:.3f}'}%) — {len(ts)}일 시계열")
        except Exception as e:
            log(f"[ECOS-YC] {label} (item={item_code}) 오류: {e}")
            continue
    if not series_used:
        log("[ECOS-YC] 한국 국채 데이터 없음 — yieldCurve.kr 미갱신")
        return None
    # ── 회사채 수익률 (신용스프레드 재료) ────────────────────────
    # 같은 817Y002 통계표의 회사채 항목. 국고채 만기 축(terms 10칸 슬롯)에 속하지
    # 않으므로 current/prev_month 배열이 아닌 kr.corp 별도 키에 저장한다 —
    # 프론트의 기존 수익률 곡선(terms 배열) 렌더에는 영향 없음.
    # 국고채 3Y(슬롯 4)와의 차가 곧 신용스프레드(AA-/BBB-)가 된다.
    corp_map = [
        ("corp3yAA",  "010300000", "회사채3Y(AA-)"),
        ("corp3yBBB", "010301000", "회사채3Y(BBB-)"),
    ]
    corp = {}
    for key, item_code, label in corp_map:
        try:
            url = f"{ECOS_BASE}/StatisticSearch/{ECOS_API_KEY}/json/kr/1/600/817Y002/D/{start_period}/{end_period}/{item_code}"
            r = requests.get(url, timeout=20)
            r.raise_for_status()
            rows = r.json().get("StatisticSearch", {}).get("row", [])
            if not rows:
                log(f"[ECOS-YC] {label} (item={item_code}): 데이터 없음")
                continue
            rows_sorted = sorted(rows, key=lambda x: x.get("TIME", ""))
            cur_val = _parse_num(rows_sorted[-1].get("DATA_VALUE"))
            if cur_val is None:
                continue
            # 1개월 전 (영업일 기준 ~21번째 뒤에서부터) — 국고채와 동일 규칙
            if len(rows_sorted) > 21:
                prev_val = _parse_num(rows_sorted[-22].get("DATA_VALUE"))
            else:
                prev_val = _parse_num(rows_sorted[0].get("DATA_VALUE"))
            ts = []
            for row in rows_sorted[-280:]:  # 최근 1년
                v = _parse_num(row.get("DATA_VALUE"))
                t = row.get("TIME")
                if v is not None and t and len(t) == 8:
                    ts.append({"date": f"{t[:4]}-{t[4:6]}-{t[6:8]}", "value": v})
            corp[key] = {
                "current": round(cur_val, 3),
                "prev_month": round(prev_val, 3) if prev_val is not None else None,
                "label": label,
                "ecos_item": item_code,
                "data": ts,
            }
            series_used.append(f"{label}({item_code})")
            log(f"[ECOS-YC] {label}: {cur_val:.3f}% — {len(ts)}일 시계열 (corp)")
        except Exception as e:
            # 회사채 실패는 국고채 곡선 반환을 막지 않는다 (preserve 철학)
            log(f"[ECOS-YC] {label} (item={item_code}) 오류: {e}")
            continue
    kr_block = {
        "current": current,
        "prev_month": prev_month,
        "series": series_data,
        "source": "ECOS API (817Y002): " + ", ".join(series_used),
    }
    if extra:
        kr_block["extra"] = extra
    if corp:
        kr_block["corp"] = corp
    return {"kr": kr_block}


# ── 토스증권 Open API 레이어 ────────────────────────────────────────────────
# 국내 시장 데이터의 최우선 소스. 기존 체인(pykrx→KIS→네이버→Yahoo)은 그대로 폴백으로
# 남는다 — 토스 키가 없거나 응답이 비면 아래 함수들이 전부 None/빈값을 돌려주고
# 종전 코드가 그대로 실행된다.
#
# 왜 최우선인가: pykrx 는 KRX 로그인(2026~)에 묶여 있고, 네이버 경로는 개편마다 깨지고,
# Yahoo 국내 시세는 지연·부정확하다. 토스는 공식 인증 + 실시간 KRX 시세다.

# yieldCurve.kr 의 10칸 만기축 ['1M','3M','6M','1Y','2Y','5Y','7Y','10Y','20Y','30Y']
# 위 슬롯 인덱스 ↔ 토스 국고채 심볼. 3Y 는 이 축에 칸이 없어 kr.extra 로 따로 싣는다.
_TOSS_BOND_SLOTS = [(4, "KR_BOND_2Y", "2Y"), (5, "KR_BOND_5Y", "5Y"),
                    (7, "KR_BOND_10Y", "10Y"), (8, "KR_BOND_20Y", "20Y"),
                    (9, "KR_BOND_30Y", "30Y")]


# PC 수집기(scripts/fetch_toss_snapshot.py)가 커밋하는 스냅샷. GitHub Actions 러너는
# 토스 허용 IP 목록에 넣을 수 없으므로(러너 IP 유동), 허용 IP 가 등록된 PC 가 대신 받아
# 이 파일로 넘겨준다. 항목별 신선도 가드를 둬서 낡은 값은 쓰지 않는다.
_TOSS_SNAPSHOT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "toss_snapshot.json")
_toss_snap_cache = {"loaded": False, "data": None}


def _toss_snapshot(max_age_hours=None):
    """스냅샷 로드(프로세스 1회). max_age_hours 를 넘겼으면 None."""
    if not _toss_snap_cache["loaded"]:
        _toss_snap_cache["loaded"] = True
        try:
            with open(_TOSS_SNAPSHOT_PATH, encoding="utf-8") as f:
                _toss_snap_cache["data"] = json.load(f)
            log(f"[TOSS] 스냅샷 로드 (생성 {_toss_snap_cache['data'].get('generatedAt')})")
        except FileNotFoundError:
            log("[TOSS] 스냅샷 없음 — PC 수집기 미실행")
        except Exception as e:
            log(f"[TOSS] 스냅샷 읽기 오류: {e}")
    snap = _toss_snap_cache["data"]
    if not snap or max_age_hours is None:
        return snap
    try:
        age = (datetime.now(KST) - datetime.fromisoformat(snap["generatedAt"])).total_seconds() / 3600
    except Exception:
        return None
    if age > max_age_hours:
        log(f"[TOSS] 스냅샷 {age:.1f}시간 경과 (> {max_age_hours}h) — 해당 항목 미사용")
        return None
    return snap


def _kr_session_date(now=None):
    """한국 증시의 '최근 거래일'(YYYY-MM-DD). 토스 캘린더가 오늘 것이면 그것을 믿고
    (휴장이면 직전 영업일), 없으면 주말만 거른다(공휴일은 캘린더 없이는 모른다).

    왜: 스냅샷 가드가 '오늘 자'만 받으면 휴장일엔 정확히 날짜가 적힌 직전 거래일
    목록까지 버리고, 반대로 수집일을 as_of 로 적던 시절엔 전일 목록이 오늘로 통과했다.
    기준을 '오늘'이 아니라 '최근 거래일'로 두면 둘 다 맞는다.
    09:00 전은 아직 오늘 장이 안 열렸으니 직전 거래일이다(점검 판 3 1단계) — 종전엔 자정이 넘으면 오늘을 돌려
    토스 12/3 코스닥 등락 목록이 「오늘이 아님」으로 버려지고 KRX 12/2 확정치로 되돌아갔다(2026-12-04 00:13 실측),
    토스 상태 문구도 「마지막 거래일 2026-12-04」라고 했다.
    """
    import market_dates
    now = now or datetime.now(KST)
    today = now.strftime("%Y-%m-%d")
    pre_open = now.astimezone(KST).hour < 9
    cal = (_toss_snapshot() or {}).get("marketCalendarKr") or {}
    t = cal.get("today") or {}
    if t.get("date") == today:
        if t.get("open") is False or pre_open:
            return (cal.get("previousBusinessDay") or {}).get("date") or market_dates.session_date("KR", now)
        return today
    return market_dates.session_date("KR", now)


def _kr_last_traded_day(now=None):
    """화면 문구용 「마지막 거래일」(YYYY-MM-DD) — 한국 장이 아직 안 열린 영업일 09:00 전이면 오늘이 아니라 직전 영업일
    (결정 2: 그 시장의 거래일). 가드용 _kr_session_date 는 건드리지 않는다."""
    now = now or datetime.now(KST)
    day = _kr_session_date(now)
    if day == now.strftime("%Y-%m-%d") and now.hour < 9:
        cal = (_toss_snapshot() or {}).get("marketCalendarKr") or {}
        prev = (cal.get("previousBusinessDay") or {}).get("date") if (cal.get("today") or {}).get("date") == day else None
        if prev and prev < day:
            return prev
        d = now - timedelta(days=1)
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        return d.strftime("%Y-%m-%d")
    return day


# 국내 지수 잎의 기준일(as_of) 규칙 — 코스피 · 코스닥은 원천이 넷(토스 · KRX · 네이버 · Yahoo)이고 각자 기준일이 다르다.
# 2026-12-11(금) 장 마감 뒤 커밋마다 등락률이 −5.70 · +1.71 · −5.36% 로 바뀌었다(공식 −5.36%): Yahoo 의 잘못된 기준가,
# 다음 날 아침 KRX 가 아직 그날 확정치를 안 내 하루 앞(12-10) 값을 준 것이 번갈아 덮었다. 그래서
#   · 잎마다 기준일(as_of)을 싣고, 더 오래된 기준일 값은 새 값을 덮지 못한다(경량 런 · 풀 런 keep_newer_leaves · merge_newer).
#   · 장 밖에서는 그 거래일 마감 값(값 시각이 15:30 뒤) 하나만 잇는다 — 다시 받아 덮지 않는다.
_KR_CLOSE = (15, 30)


def _kr_in_session(now=None):
    """한국 정규장 시간인가(거래일 09:00~16:00 KST). 16:00 까지 둔 것은 마감 직후 확정 값이 들어올 틈."""
    now = (now or datetime.now(KST)).astimezone(KST)
    if _kr_session_date(now) != now.strftime("%Y-%m-%d"):
        return False
    return (9, 0) <= (now.hour, now.minute) < (16, 0)


def _kr_leaf_final(leaf, day):
    """잎이 거래일 day 의 마감 값인가 — 기준일이 day 이고 값 시각(srcAt)이 그날 15:30(KST) 뒤, 등락률이 있고 되살린 값이 아니다."""
    import market_dates
    if not isinstance(leaf, dict) or str(leaf.get("as_of") or "")[:10] != day:
        return False
    if leaf.get("change") is None or leaf.get("stale") or leaf.get("preserved"):
        return False
    t = market_dates.parse_ts(leaf.get("srcAt"))
    close = datetime.strptime(day, "%Y-%m-%d").replace(hour=_KR_CLOSE[0], minute=_KR_CLOSE[1], tzinfo=KST)
    return bool(t and t >= close)


def _krx_index_leaf(q, kr_day, name):
    """KRX 지수 일봉 → 잎. 기준일이 최근 거래일(kr_day)보다 앞이면 None — KRX 는 그날 확정치를 다음 날 아침에 내므로
    그 전엔 하루 앞 값을 준다(2026-12-12 07:07 런: 12-10 값 5,351.09 · +1.71% 가 12-11 의 −5.36% 를 덮었다)."""
    if not q or not q.get("as_of"):
        return None
    if str(q["as_of"])[:10] < kr_day:
        log(f"[KRX] {name}: 기준일 {q['as_of']} < 최근 거래일 {kr_day} — 아직 그날 확정치 전, 쓰지 않음")
        return None
    day = str(q["as_of"])[:10]
    return {"price": q["price"], "change": q["change"], "as_of": day,
            "srcAt": f"{day}T{_KR_CLOSE[0]:02d}:{_KR_CLOSE[1]:02d}:00+09:00"}   # 확정치 = 그날 마감 값


def _kr_index_carry(prev, name, now=None):
    """장 밖이고 직전 빌드 잎이 이미 마지막 거래일 마감 값이면 그 잎(사본) — 다시 받지 않고 잇는다. 아니면 None."""
    if _kr_in_session(now):
        return None
    leaf = ((prev or {}).get("indices") or {}).get(name)
    if not _kr_leaf_final(leaf, _kr_session_date(now)):
        return None
    return dict(leaf)


def _md_ko(iso):
    """'2026-12-03' → '12/3'. 못 읽으면 그대로."""
    try:
        d = datetime.strptime(str(iso)[:10], "%Y-%m-%d")
    except ValueError:
        return str(iso)
    return f"{d.month}/{d.day}"


# 스냅샷 신선도가 곧 토스 연결상태다 — 수집기 PC 가 꺼져 있으면 파일이 늙는다.
# LIVE 2시간은 수집기 스케줄(평일 09~20시 매시)보다 한 텀 넉넉하게 잡은 값이고,
# STALE 96시간은 국고채 가드(_toss_snapshot(max_age_hours=96))와 맞춘 것이다.
_TOSS_LIVE_MAX_H = 2
_TOSS_STALE_MAX_H = 96


def _toss_change_expected(snap, now=None):
    """지금 스냅샷이 바뀌고 있어야 하는가 — 한국 영업일 09:10~16:00(장중 + 마감 직후).

    휴장 판정은 스냅샷 캘린더를 쓴다. 오늘 것이면 today.open, 전날 것이면
    nextBusinessDay 가 오늘보다 뒤인지로 본다(PC 가 전날부터 꺼져 있어도 판정된다).
    캘린더가 없으면 주말만 휴장으로 친다.
    """
    now = now or datetime.now(KST)
    today = now.strftime("%Y-%m-%d")
    cal = (snap or {}).get("marketCalendarKr") or {}
    t = cal.get("today") or {}
    nxt = (cal.get("nextBusinessDay") or {}).get("date")
    if t.get("date") == today:
        business = t.get("open") is not False
    elif nxt and t.get("date") and t["date"] < today:
        business = nxt <= today
    else:
        business = now.weekday() < 5
    hm = now.hour * 60 + now.minute
    return business and 9 * 60 + 10 <= hm <= 16 * 60


def toss_connection_status(sources=None, now=None):
    """토스 연결상태 → {state, generatedAt, ageMinutes, supplied, reason}.

    state 는 프론트 배지가 그대로 쓴다.
      LIVE    수집기 정상, 스냅샷 전 항목 유효
      IDLE    휴장·장외라 스냅샷이 안 바뀌는 게 정상(수집기는 변경 없으면 파일을 안 쓴다)
      STALE   바뀌어야 할 시간(영업일 장중)에 늙음 — 수집기 PC 미가동 추정
      OFFLINE 스냅샷 없음/파싱 불가/96시간 초과 — 전 항목 폴백

    supplied 는 이번 수집에서 실제로 토스가 채운 블록. sources 라벨을 그대로 읽으므로
    "토스라고 표시했는데 실은 폴백이었다"가 생기지 않는다.
    """
    snap = _toss_snapshot()
    # 「이전 빌드 보존 ← 토스…」(직전 값 되살림)는 이번 런에 토스가 채운 것이 아니다
    supplied = sorted(
        k for k, v in (sources or {}).items()
        if isinstance(v, str) and "토스" in v and not v.startswith("이전 빌드 보존"))
    base = {"generatedAt": None, "ageMinutes": None, "supplied": supplied}
    if not snap:
        return {**base, "state": "OFFLINE", "reason": "스냅샷 없음 — PC 수집기 미실행"}
    gen = snap.get("generatedAt")
    try:
        delta = (now or datetime.now(KST)) - datetime.fromisoformat(gen)
    except Exception:
        return {**base, "generatedAt": gen, "state": "OFFLINE",
                "reason": f"generatedAt 파싱 불가: {gen!r}"}
    # 수집기 PC 와 러너의 시계가 어긋나면 음수가 나온다. 미래 시각을 신선함으로 읽지 않는다.
    age_min = max(0.0, delta.total_seconds() / 60)
    if age_min <= _TOSS_LIVE_MAX_H * 60:
        state, reason = "LIVE", ""
    elif age_min <= _TOSS_STALE_MAX_H * 60 and not _toss_change_expected(snap, now):
        # 수집기는 내용이 안 바뀌면 파일을 다시 쓰지 않는다(generatedAt 도 그대로). 그래서
        # 휴장일·장외에는 PC 가 멀쩡히 돌아도 스냅샷이 늙는다 — 이것을 'PC 미가동'으로
        # 부르던 것이 2026-09-24 추석 오진이다(수집기 로그는 15분마다 exit 0).
        state = "IDLE"
        reason = f"휴장·장외 — 마지막 거래일 {_md_ko(_kr_last_traded_day(now))} 기준 값 유지"
    elif age_min <= _TOSS_STALE_MAX_H * 60:
        state, reason = "STALE", "수집기 PC 미가동 — 신선도 가드를 통과한 항목만 사용"
    else:
        state, reason = "OFFLINE", f"스냅샷이 {_TOSS_STALE_MAX_H}시간 이상 낡음 — 전 항목 폴백"
    return {**base, "generatedAt": gen, "ageMinutes": round(age_min, 1),
            "state": state, "reason": reason}


def fetch_toss_kr_indices():
    """코스피·코스닥 지수 (토스증권 공식 실시간) → {'KOSPI': {price, change}, …}"""
    if not toss_api.enabled():
        return {}
    out = {}
    for name in ("KOSPI", "KOSDAQ"):
        try:
            q = toss_api.index_quote(name)
        except Exception as e:
            log(f"[TOSS] {name} 지수 오류: {e}")
            continue
        if q and q["price"] > 0:
            out[name] = {"price": q["price"], "change": q["change"]}
            if q.get("asOf"):
                out[name]["as_of"] = str(q["asOf"])[:10]       # 기준일 — 더 오래된 거래일 값이 이 값을 덮지 못하게
            log(f"[TOSS] {name}: {q['price']} ({q['change']:+.2f}%) as_of={q['asOf']}")
    return out


def fetch_toss_stock_movers(top_n=10):
    """코스피 상승/하락 Top N (토스 등락률 순위 + 종목 마스터 조인, toss_api.movers 가 시장별로 가른다).

    토스 rankings 는 marketCountry=KR 단위라 코스피·코스닥이 섞여 온다. 종전엔 보통주를 시장 구분 없이 돌려줘
    kospiGainers 에 코스닥이 섞였다(2026-10-02 실측 8/10). 코스닥 목록은 _krx_a19(KRX 전일 확정치)가 맡는다.
    """
    if not toss_api.enabled():
        return None, None
    # as_of = 목록이 가리키는 거래일(휴장·장전엔 직전 거래일). 수집일을 적으면 전일 랭킹이
    # 오늘 것으로 통과한다(2026-09-24 추석 실측). 수집기 fetch_toss_snapshot 과 같은 규칙.
    today = _kr_session_date()

    def _side(rank_type):
        try:
            return toss_api.movers(rank_type, today, top_n=top_n).get("KOSPI")
        except Exception as e:
            log(f"[TOSS] {rank_type} 오류: {e}")
            return None

    gainers, losers = _side("TOP_GAINERS"), _side("TOP_LOSERS")
    log(f"[TOSS] 코스피 상승 {len(gainers or [])}건 / 하락 {len(losers or [])}건")
    return gainers, losers


def _snapshot_movers(snap, today, market="KOSPI"):
    """PC 스냅샷의 시장별 등락상위 (상승, 하락). 오늘 거래일 목록만, 그 시장 행만 — 2026-10-02 이전 수집기는
    코스닥을 kospi* 에 섞어 담았다(옛 스냅샷이 남아 있을 수 있다). 거른 뒤 모자라면 있는 만큼만."""
    sm = (snap or {}).get("stockMovers") or {}
    mk = market.upper()
    kg, kl = MOVER_MARKETS[mk.lower()]

    def pick(key):
        rows = sm.get(key) or []
        if not rows or not all(r.get("as_of") == today for r in rows):
            return None     # 어제 상한가를 오늘 화면에 올리면 그게 곧 오답이다
        return [r for r in rows if r.get("market") == mk] or None
    return pick(kg), pick(kl)


def _snapshot_kospi_movers(snap, today):
    return _snapshot_movers(snap, today, "KOSPI")


def _investor_align_portal(inv, prev_daily=None, days=10, backfill=40):
    """investorTrading 을 **포털(네이버) 기준값으로 정렬**하고 교차검증을 기록한다.

    왜: 바탕 시계열은 토스인데, 토스 투자자 동향은 **KRX + 넥스트레이드(NXT) 합산**이고
    포털·언론은 KRX 만 센다. NXT 개장(2025-03-04) 전까지 둘은 정확히 같고 그 뒤로 벌어져
    2026-06-02 엔 외국인 −79,246 vs −63,035억이었다(2026-09-29 네이버 날짜별 대조).
    종전엔 최근 10일만 포털값으로 바꿨고, 그 행마저 다음 런에 토스 병합(스냅샷 400일)이
    다시 덮어 10일 창을 벗어나는 순간 토스값으로 되돌아갔다 — 사이트 차트가 10일 전후로
    기준이 갈리고 주·월 합계가 두 기준을 섞었다.

    규칙: 포털값으로 정렬된 행(`src: "naver"`)은 토스가 덮지 못한다(직전 빌드에서 복원).
    최근 `days` 영업일은 매 런 다시 받고(장중 잠정치·사후 정정), 아직 토스값인 행은 런마다
    `backfill` 개씩 최신부터 포털값으로 바꾼다. 네이버 실패 시 최근분만 KRX(pykrx)로
    정렬하고 `src: "krx"` 로 남겨 다음 런에 다시 시도한다. 값을 지우거나 추정하지 않는다.
    """
    import investor_flows
    keys = ("foreign", "inst", "retail")
    daily = [dict(r) for r in (inv.get("daily") or []) if isinstance(r, dict) and r.get("date")]
    base = {r["date"]: dict(r) for r in daily}              # 교차검증용 원본(토스 또는 KRX)
    rows = {r["date"]: r for r in daily}
    restored = 0
    for p in prev_daily or []:
        if isinstance(p, dict) and p.get("src") == "naver" and p.get("date") in rows:
            rows[p["date"]].update({k: p[k] for k in keys}, src="naver")
            restored += 1
    label, src = "네이버 증권(KOSPI 투자자별 매매동향, KRX 기준)", "naver"
    try:
        nav = investor_flows.naver_daily("KOSPI", days=days)
    except Exception as e:                                   # noqa: BLE001
        log(f"[투자자] 네이버 조회 실패: {e} — KRX(pykrx) 확정치로 정렬")
        nav = []
    # 오늘 행의 수집 시각 = 이번 런에 네이버에서 오늘 행을 실제로 받았을 때만. lastFetched 는 늘 이 런 시각이라, 네이버가
    # 실패하고 위에서 직전 빌드의 오늘 행(src naver)이 되살아난 날에도 그 값이 「방금 받은 값」으로 읽혔다(2026-10-12 검토).
    inv.pop("portalFetchedAt", None)
    if any(n.get("date") == datetime.now(KST).strftime("%Y-%m-%d") for n in nav):
        inv["portalFetchedAt"] = datetime.now(KST).isoformat(timespec="seconds")
    # KRX 확정치 — 네이버가 보여주던 값의 원천. 네이버가 2026-09-21 HTTP 410 으로 사라진 뒤
    # 교차검증이 토스 단일로 무너져 있었다. data.json 에 krxDaily 로도 실어 알림 스크립트
    # (pykrx 를 싣지 않는다)가 포털 기준으로 읽게 한다.
    krx = []
    try:
        krx = (_fetch_investor_pykrx(lookback_days=20) or {}).get("daily") or []
        krx = [{k: r[k] for k in ("date", "foreign", "inst", "retail")} for r in krx][-days:]
    except Exception as e:                                   # noqa: BLE001
        log(f"[투자자] KRX(pykrx) 조회 실패: {e}")
    if krx:
        inv["krxDaily"] = krx
    if not nav and krx:
        nav, label, src = krx, "KRX 정보데이터시스템(pykrx, 확정치)", "krx"
    cross = []
    # 대조 상대는 KRX 확정치가 먼저다 — 네이버와 같은 KRX 단독 집계라 같아야 정상이다. 토스는 KRX + 넥스트레이드
    # 합산이라 같은 날 수천억 다른 게 정상이어서, 토스로 대조하던 동안 10일 중 6일이 「총체적 불일치」로 떴다
    # (2026-11-04: KRX 로그인이 되자 네이버 ↔ KRX 는 9일이 1~3% 안, 10/29 하루만 진짜로 어긋남). 토스는 KRX 가 없을 때만.
    krx_by = {} if src == "krx" else {r["date"]: r for r in krx}
    for n in nav:
        ref, old = ("krx", krx_by.get(n["date"])) if n["date"] in krx_by else ("toss", base.get(n["date"]))
        if old is not None and (ref == "krx" or not old.get("src")):   # 복원된 포털 행끼리는 비교하지 않는다
            bad = investor_flows.gross_mismatch(n, old)
            ok, worst = investor_flows.agree(n, old)
            cross.append({"date": n["date"], "ref": ref, "agree": ok,
                          "maxDiffPct": round(worst * 100, 1), "gross": bad})
        elif old is None:
            # 둘째 원천(토스·KRX)에 이 날 행이 없다 — 불일치가 아니라 '검증 불가'로 따로 센다.
            cross.append({"date": n["date"], "verified": "unavailable", "gross": None})
        rows.setdefault(n["date"], {"date": n["date"]}).update({k: n[k] for k in keys}, src=src)
    filled = 0
    if src == "naver" and nav:
        todo = sorted((d for d, r in rows.items() if r.get("src") != "naver"), reverse=True)
        for d in todo[:backfill]:
            try:
                n = investor_flows.naver_day("KOSPI", d.replace("-", ""))
            except Exception as e:                           # noqa: BLE001
                log(f"[투자자] 네이버 백필 중단({d}): {e}")
                break
            if n:
                rows[d].update({k: n[k] for k in keys}, src="naver")
                filled += 1
    if not nav and not restored:
        log("[투자자] 포털·KRX 모두 실패 — 정렬 생략(토스 단독)")
        return inv
    inv["daily"] = [rows[d] for d in sorted(rows)]
    n_portal = sum(1 for r in inv["daily"] if r.get("src") == "naver")
    rest = len(inv["daily"]) - n_portal
    inv["recentSource"] = label
    inv["recentDays"] = len(nav)
    inv["crossCheck"] = cross
    _dis = [c for c in cross if c.get("gross")]
    inv["source"] = ("네이버 증권 KOSPI 투자자별 매매동향(KRX 기준, 넥스트레이드 제외)"
                     + (f" {n_portal}일 + {inv.get('source', '')} {rest}일" if rest else ""))
    log(f"[투자자] 포털 기준 {n_portal}/{len(inv['daily'])}일 (복원 {restored} · 최근 {len(nav)} {src}"
        f" · 백필 {filled}) — 교차검증 불일치 {len(_dis)}건"
        + (f" ({_dis[0]['date']}: {_dis[0]['gross']})" if _dis else ""))
    return inv


def _investor_kosdaq(prev=None, dates=None, days=10, backfill=40, keep=400):
    """코스닥 투자자별 순매수(억원) — 코스피와 같은 네이버 추세 창구(`naver_daily`/`naver_day`).

    최근 `days` 영업일은 매 런 다시 받고(장중 잠정치·사후 정정), 코스피 거래일(`dates`) 중 아직 없는 날은
    런마다 `backfill` 개씩 최신부터 채운다. 실패하면 직전 빌드 행을 그대로 둔다(값을 지우거나 추정하지 않는다).
    받은 행이 하나도 없으면 None — 호출측이 investorTrading.kosdaq 를 건드리지 않는다.
    """
    import investor_flows
    keys = ("foreign", "inst", "retail")
    rows = {r["date"]: dict(r) for r in ((prev or {}).get("daily") or []) if isinstance(r, dict) and r.get("date")}
    try:
        nav = investor_flows.naver_daily("KOSDAQ", days=days)
    except Exception as e:                                   # noqa: BLE001
        log(f"[투자자] 코스닥 네이버 조회 실패: {e} — 직전 행 유지")
        nav = []
    for n in nav:
        rows[n["date"]] = {"date": n["date"], **{k: n[k] for k in keys}, "src": "naver"}
    filled = 0
    if nav:
        todo = sorted((d for d in (dates or []) if d not in rows), reverse=True)
        for d in todo[:backfill]:
            try:
                n = investor_flows.naver_day("KOSDAQ", d.replace("-", ""))
            except Exception as e:                           # noqa: BLE001
                log(f"[투자자] 코스닥 백필 중단({d}): {e}")
                break
            if n:
                rows[d] = {"date": d, **{k: n[k] for k in keys}, "src": "naver"}
                filled += 1
    if not rows:
        return None
    out = dict(prev or {})
    out.update({"daily": [rows[d] for d in sorted(rows)][-keep:], "market": "KOSDAQ", "unit": "억원",
                "src": "네이버 증권 KOSDAQ 투자자별 매매동향(KRX 기준)"})
    if nav:
        out["lastFetched"] = datetime.now(KST).isoformat(timespec="seconds")
    log(f"[투자자] 코스닥 {len(out['daily'])}일 (최근 {len(nav)} · 백필 {filled})")
    return out


def fetch_toss_investor_trading(lookback_days=400, prev_daily=None):
    """코스피 투자자별 순매수(억원) — 토스 공식. 직전 빌드 시계열과 병합해 길이를 유지한다.

    토스는 한 페이지에 10영업일씩 주므로 lookback 을 페이지 수로 환산해 커서를 따라간다.
    """
    if not toss_api.enabled():
        return None
    pages = max(3, min(40, int(lookback_days / 10) + 1))
    try:
        rows = toss_api.index_investor_trading("KOSPI", "1d", max_pages=pages)
    except Exception as e:
        log(f"[TOSS] 투자자 동향 오류: {e}")
        return None
    if not rows:
        return None
    merged = {r["date"]: r for r in (prev_daily or []) if isinstance(r, dict) and r.get("date")}
    merged.update({r["date"]: r for r in rows})
    daily = [merged[d] for d in sorted(merged)][-max(lookback_days, len(rows)):]
    log(f"[TOSS] 투자자 동향 {len(rows)}일 수집 → 병합 {len(daily)}일")
    return {
        "daily": daily,
        "markets": ["KOSPI"],
        "unit": "억원",
        "source": "토스증권 Open API (KOSPI 투자자별 매매동향)",
        "lastFetched": datetime.now(KST).isoformat(),
    }


def fetch_toss_yield_curve_kr():
    """한국 국고채 수익률 곡선 (토스증권 공식) — 2Y/5Y/10Y/20Y/30Y + 3Y.

    ECOS 경로(fetch_ecos_yield_curve_kr)는 817Y002 item code 주석이 실제 만기와
    어긋나 있어 '5Y' 칸에 3년물이 들어가 있었다(2026-08-14 토스 대조로 실측: ECOS
    010200000 = 3.782 = 토스 3Y, 실제 5Y 는 4.015). 만기별 심볼이 명시적인 토스로
    덮어써서 라벨 밀림을 근본에서 없앤다. 1Y·회사채는 토스에 없어 ECOS 값을 그대로 둔다.

    → {'current': [...10], 'prev_month': [...10], 'series': [...], 'extra': {...}}
      (해당 만기 슬롯만 채우고 나머지는 None — 호출측이 ECOS 결과 위에 병합한다.)
    """
    if not toss_api.enabled():
        return None
    current, prev_month, series = [None] * 10, [None] * 10, []
    spot = {}
    try:
        spot = toss_api.indicator_prices(
            [s for _, s, _ in _TOSS_BOND_SLOTS] + ["KR_BOND_3Y"])
    except Exception as e:
        log(f"[TOSS-YC] 현재값 오류: {e}")
    for slot, sym, label in _TOSS_BOND_SLOTS:
        try:
            cs = toss_api.indicator_candles(sym, "1d", 200)
        except Exception as e:
            log(f"[TOSS-YC] {label} 일봉 오류: {e}")
            cs = []
        cur = spot.get(sym) or (cs[-1]["close"] if cs else None)
        if cur is None:
            continue
        current[slot] = round(cur, 3)
        if len(cs) > 21:
            prev_month[slot] = round(cs[-22]["close"], 3)
        elif cs:
            prev_month[slot] = round(cs[0]["close"], 3)
        if cs:
            series.append({"tenor": label, "label": label, "toss_symbol": sym,
                           "data": [{"date": c["date"], "value": c["close"]} for c in cs]})
        log(f"[TOSS-YC] {label}: {current[slot]}% (1M전 {prev_month[slot]}%) — {len(cs)}일")
    if not any(v is not None for v in current):
        return None
    out = {"current": current, "prev_month": prev_month, "series": series}
    if spot.get("KR_BOND_3Y") is not None:      # 만기축에 3Y 칸이 없어 별도 보관
        out["extra"] = {"3Y": round(spot["KR_BOND_3Y"], 3)}
    return out


# yieldCurve 의 10칸 만기축 (프론트 yieldCurveTerms 와 같은 순서)
_YC_TERMS = ["1M", "3M", "6M", "1Y", "2Y", "5Y", "7Y", "10Y", "20Y", "30Y"]

# 유로존 AAA 국채 수익률 곡선 (ECB Data Portal, 일별·무료·키 불필요).
# 프론트의 '독일 2.52%' 같은 값은 소스 없이 하드코딩된 옛 숫자였다 — 실제 곡선으로 대체한다.
# AAA 등급 발행국(사실상 분트 중심) 곡선이라 라벨도 '독일'이 아닌 '유로존(AAA)'으로 적는다.
_ECB_YC = "YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_{}"
# 영국 국채 — BoE IADB 제로쿠폰 수익률(일별). 2Y 계열은 공개 코드가 없어 비워 둔다.
_BOE_YC = {"5Y": "IUDSNZC", "10Y": "IUDMNZC"}


def _ecb_curve_current(prev, now=None):
    """직전 곡선이 이미 ECB 가 낸 마지막 날의 것인가. ECB 는 하루 한 번(유럽 정오 무렵) 전 영업일 값을 낸다."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    day, back = now.date(), 1 if now.hour >= 10 else 2
    while back:
        day -= timedelta(days=1)
        back -= day.weekday() < 5
    last = {s.get("tenor"): ((s.get("data") or [{}])[-1].get("date") or "") for s in (prev or {}).get("series") or []}
    return all(last.get(t, "") >= day.isoformat() for t in _YC_TERMS if t != "1M")


def fetch_ecb_yield_curve_eu(prev=None):
    """유로존 AAA 국고채 곡선 → yieldCurve.eu (10칸 축). 실패 시 None."""
    if _ecb_curve_current(prev):
        log("[ECB-YC] 직전 곡선이 최신 — 그대로 쓴다")
        clean = lambda d: {k: v for k, v in d.items() if not k.startswith("preserved")}   # noqa: E731
        return dict(clean(prev), series=[clean(s) for s in prev["series"]])
    cur, prv, series = [None] * 10, [None] * 10, []
    want = [t for t in _YC_TERMS if t != "1M"]   # ECB 곡선은 3M 부터
    try:                                         # 아홉 만기를 한 번에 — 따로 부르면 런마다 75~182초가 걸렸다(2026-12-23)
        batch = intl_sources.fetch_ecb_many(_ECB_YC.format("+".join(want)), n=300)
    except Exception as e:
        log(f"[ECB-YC] 묶음 조회 오류 — 만기별로 받는다: {type(e).__name__}")
        batch = {}
    fails = 0
    for slot, tenor in enumerate(_YC_TERMS):
        if tenor == "1M":
            continue
        rows = batch.get(f"SR_{tenor}")
        try:
            if not rows and fails < 2:           # 묶음에 없는 만기만 따로. 두 번 이어 실패하면 서버 쪽 문제로 보고 멈춘다
                rows = intl_sources.fetch_ecb(_ECB_YC.format(tenor), n=300)
                fails = 0
        except Exception as e:
            log(f"[ECB-YC] {tenor} 오류: {e}")
            fails += 1
            continue
        if not rows:
            continue
        cur[slot] = round(rows[-1][1], 3)
        prv[slot] = round(rows[-22][1], 3) if len(rows) > 21 else round(rows[0][1], 3)
        series.append({"tenor": tenor, "label": tenor, "ecb_key": _ECB_YC.format(tenor),
                       "data": [{"date": d, "value": round(v, 3)} for d, v in rows[-280:]]})
    if not any(v is not None for v in cur):
        log("[ECB-YC] 유로존 곡선 수집 실패")
        return None
    log(f"[ECB-YC] 유로존 {[f'{t}={v}' for t, v in zip(_YC_TERMS, cur) if v is not None]}")
    return {"current": cur, "prev_month": prv, "series": series,
            "label": "유로존(AAA)", "source": "ECB Data Portal (AAA 국채 수익률 곡선)"}


def fetch_boe_yield_curve_uk():
    """영국 국채 곡선(5Y·10Y) → yieldCurve.uk. 실패 시 None."""
    cur, prv, series = [None] * 10, [None] * 10, []
    now = datetime.now(KST)
    for tenor, code in _BOE_YC.items():
        slot = _YC_TERMS.index(tenor)
        try:
            r = requests.get(BOE_IADB_BASE, timeout=25,
                             headers={"User-Agent": "Mozilla/5.0 (economic-site fetch)"},
                             params={"csv.x": "yes", "Datefrom": (now - timedelta(days=420)).strftime("%d/%b/%Y"),
                                     "Dateto": now.strftime("%d/%b/%Y"), "SeriesCodes": code,
                                     "UsingCodes": "Y", "CSVF": "TT", "VPD": "Y"})
            r.raise_for_status()
            rows = []
            for ln in r.text.strip().splitlines()[1:]:
                parts = ln.split(",")
                if len(parts) < 2:
                    continue
                v = _parse_num(parts[1])
                try:
                    d = datetime.strptime(parts[0].strip().strip('"'), "%d %b %Y")
                except ValueError:
                    continue
                if v is not None:
                    rows.append((d.strftime("%Y-%m-%d"), v))
        except Exception as e:
            log(f"[BOE-YC] {tenor}({code}) 오류: {e}")
            continue
        if not rows:
            continue
        rows.sort()
        cur[slot] = round(rows[-1][1], 3)
        prv[slot] = round(rows[-22][1], 3) if len(rows) > 21 else round(rows[0][1], 3)
        series.append({"tenor": tenor, "label": tenor, "boe_series": code,
                       "data": [{"date": d, "value": round(v, 3)} for d, v in rows[-280:]]})
    if not any(v is not None for v in cur):
        return None
    log(f"[BOE-YC] 영국 {[f'{t}={v}' for t, v in zip(_YC_TERMS, cur) if v is not None]}")
    return {"current": cur, "prev_month": prv, "series": series,
            "label": "영국", "source": "Bank of England IADB (제로쿠폰 국채 수익률)"}


def _merge_toss_yield_curve(kr_block, toss_kr):
    """ECOS 결과(kr_block) 위에 토스 값을 덮어쓴다. 토스가 있는 만기만 교체."""
    if not toss_kr:
        return kr_block
    base = dict(kr_block or {})
    cur = list(base.get("current") or [None] * 10)
    prv = list(base.get("prev_month") or [None] * 10)
    replaced = set()
    for slot, _sym, label in _TOSS_BOND_SLOTS:
        if toss_kr["current"][slot] is not None:
            cur[slot] = toss_kr["current"][slot]
            if toss_kr["prev_month"][slot] is not None:   # 토스가 한 달 전 값을 못 주면 ECOS 값을 지우지 않는다
                prv[slot] = toss_kr["prev_month"][slot]
            replaced.add(label)
    base["current"], base["prev_month"] = cur, prv
    # 시계열도 같은 만기는 토스 것으로 교체하되, 토스 캔들은 200개(약 9개월)가 상한이라
    # 그보다 앞 구간은 ECOS 것을 이어 붙인다 — 1년 전 비교점(prev_1y)이 여기서 나온다.
    # 교체는 토스가 시계열을 준 만기만 — 현재값만 오고 일봉이 빈 만기까지 ECOS 시계열을 지우면
    # 그 만기가 곡선 series 에서 통째로 빠져 지표(kr10y 등)가 「자료 없음」이 된다(2026-10-09 11:00 스냅샷 실측).
    ecos_by_tenor = {s.get("tenor"): s for s in (base.get("series") or [])}
    toss_tenors = {ts.get("tenor") for ts in toss_kr["series"]}
    kept = [s for s in (base.get("series") or []) if s.get("tenor") not in toss_tenors]
    spliced = []
    for ts in toss_kr["series"]:
        tdata = ts.get("data") or []
        first = tdata[0]["date"] if tdata else None
        older = [p for p in ((ecos_by_tenor.get(ts.get("tenor")) or {}).get("data") or [])
                 if first and str(p.get("date", "")) < first]
        spliced.append({**ts, "data": older + tdata})
    base["series"] = kept + spliced
    if toss_kr.get("extra"):
        base["extra"] = {**(base.get("extra") or {}), **toss_kr["extra"]}
    base["source"] = ("토스증권 Open API (국고채 " + ", ".join(sorted(replaced)) + ")"
                      + (" + " + base["source"] if base.get("source") else ""))
    return base


YC_CARRY_MAX_DAYS = 30   # 이 날수보다 오래 못 받은 만기는 더 잇지 않는다(없어진 만기가 좀비로 남지 않게)


def _carry_curve_tenors(blk, prev_blk, now=None):
    """만기 일부만 받은 곡선 — 못 받은 만기만 직전 빌드 값을 잇는다(제자리 수정, 이은 만기 목록 반환).

    왜: 2026-12-04 13:10 KST 한 런에서 ECB 5Y·7Y·10Y·20Y 만 실패했는데 곡선을 통째로 덮어
    yieldCurve.eu 에서 10Y 가 사라졌다(eu10y 「자료 없음」, 지표 레지스트리 시험 실패).
    이은 만기 series 엔 preserved · preservedAt(처음 못 받은 시각 유지), 곡선 블록엔
    preserved_reason "tenor" — 판정표가 「이어 씀(n시간)」으로 읽고, 곡선 기준일은 가장 오래된
    만기 날짜라 오래 이으면 지연으로 드러난다. 이번 런에 받은 만기는 건드리지 않는다.
    """
    if not isinstance(blk, dict) or not isinstance(prev_blk, dict):
        return []
    now = now or datetime.now(KST)
    got = {s.get("tenor") for s in (blk.get("series") or []) if isinstance(s, dict)}
    carried = []
    for ps in prev_blk.get("series") or []:
        t = ps.get("tenor") if isinstance(ps, dict) else None
        if t not in _YC_TERMS or t in got or not ps.get("data"):
            continue
        try:
            last = datetime.strptime(str(ps["data"][-1]["date"])[:10], "%Y-%m-%d").date()
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if (now.date() - last).days > YC_CARRY_MAX_DAYS:
            continue
        i = _YC_TERMS.index(t)
        blk.setdefault("series", []).append(_mark_preserved(ps))
        for k in ("current", "prev_month"):
            cur, pv = blk.get(k), prev_blk.get(k)
            if (isinstance(cur, list) and isinstance(pv, list) and len(cur) == len(pv) == len(_YC_TERMS)
                    and cur[i] is None):
                cur[i] = pv[i]
        carried.append(t)
    if carried:
        blk["preserved_reason"] = "tenor"
    return carried


# 미국 주(State) 코드 — FHFA 주별 주택가격지수(FRED {XX}STHPI) 조회용. DC 포함 51개.
_US_STATE_CODES = [
    "AL","AK","AZ","AR","CA","CO","CT","DE","FL","GA","HI","ID","IL","IN","IA",
    "KS","KY","LA","ME","MD","MA","MI","MN","MS","MO","MT","NE","NV","NH","NJ",
    "NM","NY","NC","ND","OH","OK","OR","PA","RI","SC","SD","TN","TX","UT","VT",
    "VA","WA","WV","WI","WY","DC",
]


def fetch_fred_state_hpi():
    """미국 주(State)별 주택가격지수 — FHFA All-Transactions HPI (FRED {XX}STHPI, 분기).

    Case-Shiller 는 전국+20대 도시만 제공하고 주별 시계열이 없어, 프론트의 '미국 지역별
    Case-Shiller 등락률' 지도에서 주를 클릭하면 차트가 비어 있었다. 주별 가격은 FHFA 지수
    (FRED 표준)가 정답이므로 이를 가져와 지도/차트에 실데이터를 채운다(전분기比 등락률 포함).
    Returns: {CODE: {value, chg, period, source, history{YYYY-MM-DD: val}}, ...}
    """
    out = {}
    for code in _US_STATE_CODES:
        try:
            obs = fetch_fred_series(f"{code}STHPI", limit=24)  # 분기 × 24 ≈ 6년
            if not obs:
                continue
            cur = obs[0]["value"]
            prev = obs[1]["value"] if len(obs) > 1 else None
            chg = round((cur - prev) / prev * 100, 2) if prev and prev != 0 else None
            out[code] = {
                "value":   round(cur, 2),
                "chg":     chg,
                "period":  obs[0]["date"],
                "source":  f"FRED:{code}STHPI (FHFA 주별 HPI)",
                "history": {o["date"]: o["value"] for o in obs},
            }
        except Exception as e:
            log(f"[FRED-STATE] {code}STHPI 오류: {e}")
    log(f"[FRED-STATE] 미국 주별 HPI {len(out)}/{len(_US_STATE_CODES)}개 수집")
    return out


def fetch_fred_realestate_us():
    """미국 부동산 주요 지표 FRED API로 조회.

    각 series_id가 잘못된 경우를 대비해 fallback 후보를 list로 제공.
    """
    if not FRED_API_KEY:
        log("[FRED] API 키 없음 — 미국 부동산 건너뜀")
        return {}
    # (series_ids list, desc) — 첫 번째가 실패하면 다음 후보 시도
    indicators = {
        "case_shiller_national": (["CSUSHPINSA"],                    "Case-Shiller 전국 HPI"),
        "case_shiller_20city":   (["SPCS20RSA", "SPCS20RPSNSA"],     "Case-Shiller 20대도시 HPI"),
        "mortgage_30y":          (["MORTGAGE30US"],                  "30년 고정 모기지 금리 (%)"),
        "mortgage_15y":          (["MORTGAGE15US"],                  "15년 고정 모기지 금리 (%)"),
        "housing_starts":        (["HOUST"],                          "주택착공 (천 호, 연환산)"),
        "building_permits":      (["PERMIT"],                         "건축허가 (천 건, 연환산)"),
        "existing_home_sales":   (["EXHOSLUSM495S", "EXHOSLUSM495N"], "기존주택판매 (백만 건, 연환산)"),
        "new_home_sales":        (["HSN1F", "HSN1FNSA"],              "신규주택판매 (천 건, 연환산)"),
        # (삭제) nahb_index — NAHBMMI 는 FRED 에서 매 런 400(시리즈 없음)이고, 폴백 MSACSR 은
        # '신규주택 재고 개월 수'라 다른 지표였다(8.5 가 'NAHB 주택시장지수'로 표시됐다).
        # 대체 소스가 없어 지표째 뺀다 — 묘비(data_sla.TOMBSTONED)가 preserve 부활을 막는다.
    }
    result = {}
    for key, (series_ids, desc) in indicators.items():
        obs = None
        used_id = None
        # 부동산 지표는 대부분 월간 → 60개월(5년) 시계열
        for sid in series_ids:
            obs = fetch_fred_series(sid, limit=60)
            if obs:
                used_id = sid
                break
            else:
                log(f"[FRED-RE] {sid}: 데이터 없음 (다음 후보 시도)")
        if obs:
            cur = obs[0]["value"]
            prev = obs[1]["value"] if len(obs) > 1 else None
            chg = round((cur - prev) / prev * 100, 2) if prev and prev != 0 else None
            history = {o["date"]: o["value"] for o in obs}
            result[key] = {
                "value": cur,
                "prev": prev,
                "chg": chg,
                "period": obs[0]["date"],
                "desc": desc,
                "source": f"FRED:{used_id}",
                "history": history,
            }
            log(f"[FRED-RE] {used_id}: {cur} ({obs[0]['date']}) chg={chg} +{len(history)}점")
        else:
            log(f"[FRED-RE] {key}: 모든 후보 실패")
    log(f"[FRED-RE] 미국 부동산: {len(result)}/{len(indicators)} 지표 수집됨")
    # 주별 주택가격지수(FHFA) — 지역별 Case-Shiller 지도 클릭 시 차트용 실데이터.
    # 분기 데이터라 매 런(10분 주기)마다 51콜은 과해 FRED rate-limit 위험 → 일일 윈도우
    # (KST 09:00/22:00 = UTC 00/13시) 또는 AV_FETCH_FULL 일 때만 새로 페치하고, 그 외에는
    # 직전 data.json 값을 보존한다(직전 값이 없으면 한 번은 페치해 빈 화면 방지).
    try:
        hour_utc = datetime.now(timezone.utc).hour
        full = os.environ.get("AV_FETCH_FULL", "").strip() in ("1", "true", "yes")
        if hour_utc in (0, 13) or full:
            state_hpi = fetch_fred_state_hpi()
        else:
            prev = _load_prev_data()
            state_hpi = (((prev.get("realestate") or {}).get("us") or {}).get("case_shiller_state")) or {}
            if state_hpi:
                log(f"[FRED-STATE] 직전 빌드 주별 HPI {len(state_hpi)}개 보존 (비-일일윈도우, FRED 콜 절약)")
            else:
                state_hpi = fetch_fred_state_hpi()  # 직전 값 없으면 최초 1회 페치
        if state_hpi:
            result["case_shiller_state"] = state_hpi
    except Exception as e:
        log(f"[FRED-STATE] 주별 HPI 수집 오류: {e}")
    return result


# FRED 가 최근 몇 달만 주는 계열 — 받을 때마다 이력을 통째로 바꾸면 영영 그 길이에 머문다(기존주택판매 = NAR 사용 제한으로
# 13개월, 2026-11-04 실측: 10-05 판도 13점). 직전 이력과 합쳐 쌓는다(같은 달은 새 값 — 개정 반영).
FRED_SHORT_WINDOW = ("existing_home_sales",)


def _accumulate_history(fresh, prev_group, keys, cap=240):
    """fresh[키].history 에 prev_group[키].history 의 더 오래된 달을 더한다(제자리). 새로 못 받은 키는 건드리지 않는다."""
    for k in keys:
        n, p = (fresh or {}).get(k), (prev_group or {}).get(k) or {}
        if isinstance(n, dict) and isinstance(n.get("history"), dict) and isinstance(p.get("history"), dict):
            merged = {**p["history"], **n["history"]}
            n["history"] = {d: merged[d] for d in sorted(merged)[-cap:]}


def fetch_fred_realestate_kr():
    """한국 주거용 부동산 가격지수 — FRED(BIS) 폴백.

    R-ONE / ECOS 가 모두 실패하는 환경(특히 GitHub Actions 러너)에서도 FRED 는
    안정적으로 응답하므로, BIS '한국 주거용 부동산 가격지수' 시리즈로 매매가격지수를
    보강한다. BIS 는 분기 데이터이며 전세(jeonse)는 제공하지 않으므로 매매(주거용)
    지수만 채운다. 명목/실질·코드 변형에 대비해 series_id 후보를 순차 시도하고
    첫 성공을 사용한다 (frontend 는 history 의 YYYYMM 키로 'YY.MM' 라벨을 만든다).
    """
    if not FRED_API_KEY:
        return {}

    def _ym(d):  # 'YYYY-MM-DD' → 'YYYYMM'
        return (d[:4] + d[5:7]) if d and len(d) >= 7 else d

    # BIS Residential Property Prices for Korea (분기, 지수). 명목 우선, 실질·코드변형 폴백.
    candidates = [
        ("QKRN628BIS", "전국 주거용 부동산 가격지수 (BIS 명목, 분기)"),
        ("QKRR628BIS", "전국 주거용 부동산 실질가격지수 (BIS, 분기)"),
        ("QKRN368BIS", "전국 주거용 부동산 가격지수 (BIS 명목, 분기)"),
        ("QKRR368BIS", "전국 주거용 부동산 실질가격지수 (BIS, 분기)"),
    ]
    result = {}
    for sid, desc in candidates:
        obs = fetch_fred_series(sid, limit=40)  # 분기 × 40 ≈ 10년
        if not obs:
            log(f"[FRED-RE-KR] {sid}: 데이터 없음 (다음 후보 시도)")
            continue
        cur = obs[0]["value"]
        prev = obs[1]["value"] if len(obs) > 1 else None
        chg = round((cur - prev) / prev * 100, 2) if prev and prev != 0 else None
        history = {}
        for o in obs:
            history[_ym(o["date"])] = o["value"]
        result["apt_price_idx_kr"] = {
            "value":   round(cur, 2),
            "prev":    round(prev, 2) if prev is not None else None,
            "chg":     chg,
            "period":  _ym(obs[0]["date"]),
            "region":  "전국",
            "desc":    desc,
            "source":  f"FRED:{sid} (BIS)",
            "history": history,
        }
        log(f"[FRED-RE-KR] 매매가격지수 ({sid}): {cur} ({obs[0]['date']}) chg={chg} +{len(history)}점")
        break
    if not result:
        log("[FRED-RE-KR] 한국 주거용 부동산 BIS 시리즈 모든 후보 실패")
    return result


# ============================================================
# 일본 CPI — DBnomics (총무성 통계국 원계열, 무인증)
# ============================================================
# FRED JPNCPIALLMINMEI·OECD 는 같은 상류라 2021-06 에서 함께 끊겼다. DBnomics 가 총무성
# 통계국(STATJP) 월간 CPI 를 그대로 중계한다. 지수 수준만 주므로 전년동월비는 여기서 계산한다.
# observations=1 이 관측치를 켜는 옵션이다(숫자는 개수가 아니다 — 14 를 주면 메타만 온다).
DBNOMICS_JP_CPI = "https://api.db.nomics.world/v22/series/STATJP/CPIm/001?observations=1&format=json"


def _yoy_series(periods, values, n=60):
    """월간 지수 → [(YYYY-MM, 전년동월비 %)] 오래된 순 최근 n개(5년 — 14 이던 때 차트가 1년치뿐이었다). 12칸 앞이 아니라 '같은 달 전년'을
    기간 키로 찾는다 — 중간에 빠진 달이 있어도 엉뚱한 달과 나누지 않는다. 'NA' 같은 비숫자는 버린다."""
    pts = {str(p)[:7]: v for p, v in zip(periods, values)
           if isinstance(v, (int, float)) and not isinstance(v, bool)}
    out = []
    for p in sorted(pts):
        base = pts.get(f"{int(p[:4]) - 1:04d}{p[4:7]}")
        if base:
            out.append((p, round((pts[p] / base - 1) * 100, 1)))
    return out[-n:]


def fetch_dbnomics_cpi_jp():
    """economicIndicators.jp.cpi_jp 노드(intl_sources 와 같은 모양) 또는 None."""
    try:
        r = requests.get(DBNOMICS_JP_CPI, timeout=30)
        r.raise_for_status()
        doc = r.json()["series"]["docs"][0]
        node = intl_sources._node(_yoy_series(doc["period"], doc["value"]),
                                  "일본 CPI 상승률 (전년동월비 %, 총무성)",
                                  "DBnomics STATJP/CPIm(일본 총무성 통계국)")
        if node:
            log(f"[DBnomics] cpi_jp: {node['value']}% ({node['period']}) +{len(node['history'])}점")
        return node
    except Exception as e:
        log(f"[DBnomics] cpi_jp 실패: {e}")
        return None


# ============================================================
# Bank of England — 영국 기준금리 (BOE Bank Rate) 직접 페치 (키 불필요)
# ============================================================
def fetch_boe_bank_rate():
    """BoE IADB API 로 영국 Bank Rate (시리즈 IUMABEDR) 페치.

    1차: FRED OECD 시리즈 IRSTCB01GBM156N (구버전, 일부 시기 누락 가능)
    2차: Bank of England 의 IADB CSV (실시간 정책금리)

    Returns: {"value", "period", "desc", "source", "history"} 또는 None
    """
    # 1차: BoE IADB (가장 신뢰도 높음)
    try:
        now = datetime.now(KST)
        params = {
            "csv.x":       "yes",
            "Datefrom":    "01/Jan/2018",
            "Dateto":      now.strftime("%d/%b/%Y"),
            "SeriesCodes": "IUMABEDR",   # Official Bank Rate
            "UsingCodes":  "Y",
            "CSVF":        "TT",         # TT = Tidy Time-series
            "VPD":         "Y",
        }
        r = requests.get(BOE_IADB_BASE, params=params, timeout=20,
                         headers={"User-Agent": "Mozilla/5.0 (economic-site fetch)"})
        if r.status_code == 200 and r.text and "," in r.text:
            lines = [ln for ln in r.text.strip().splitlines() if ln.strip()]
            history = {}
            for ln in lines[1:]:  # skip header
                parts = ln.split(",")
                if len(parts) < 2: continue
                date_s = parts[0].strip().strip('"')
                val_s  = parts[1].strip().strip('"')
                v = _parse_num(val_s)
                if v is None: continue
                # 'DD Mon YYYY' → 'YYYY-MM-DD'
                try:
                    dt_obj = datetime.strptime(date_s, "%d %b %Y")
                    history[dt_obj.strftime("%Y-%m-%d")] = v
                except ValueError:
                    try:
                        dt_obj = datetime.strptime(date_s, "%d/%m/%Y")
                        history[dt_obj.strftime("%Y-%m-%d")] = v
                    except ValueError:
                        continue
            if history:
                keys = sorted(history.keys())
                latest = keys[-1]
                log(f"[BoE] Bank Rate (IUMABEDR): {history[latest]}% ({latest}) +{len(history)}점")
                return {
                    "value":   history[latest],
                    "period":  latest,
                    "desc":    "영국 BOE 정책금리 (Bank Rate)",
                    "source":  "BoE IADB:IUMABEDR",
                    "history": history,
                }
    except Exception as e:
        log(f"[BoE] IADB 오류: {e}")

    # 2차: FRED OECD 시리즈 (월간 평균, 최신성 떨어질 수 있음)
    try:
        obs = fetch_fred_series("IRSTCB01GBM156N", limit=60)
        if obs:
            history = {o["date"]: o["value"] for o in obs}
            latest = obs[0]
            log(f"[BoE-FRED] 폴백: IRSTCB01GBM156N {latest['value']} ({latest['date']})")
            return {
                "value":   latest["value"],
                "period":  latest["date"],
                "desc":    "영국 BOE 정책금리 (FRED 폴백)",
                "source":  "FRED:IRSTCB01GBM156N",
                "history": history,
            }
    except Exception as e:
        log(f"[BoE-FRED] 폴백 오류: {e}")

    return None


# ============================================================
# PMI 지표 — 국가별 제조업 경기지수 (BCI / BSI / PMI 다중 소스)
# ============================================================
# 실제 S&P Global / ISM PMI 는 유료 데이터. FRED 가 호스팅하는 OECD BSCICP02 시리즈는
# 2024 년 일부 국가 단종, 다른 BSCICP* 시리즈 명명이 혼재. 따라서 국가별로 여러
# 후보 시리즈를 순차 시도하고, 한국은 ECOS BSI (50기준 다이퓨전 인덱스 가까운 형태) 사용.
# 모든 BSCI 계열은 100=중립 (50=중립 PMI 와 다름). 사용자 카드 unit 도 100기준으로 명시.
PMI_FRED_CANDIDATES = {
    "us": [
        ("BSCICP02USM460S", "미국 제조업 BCI (OECD MEI)"),
        ("BSCICP03USM665S", "미국 제조업 BCI (OECD CLI, 진폭조정)"),
        # MANEMP 등의 고용 시리즈는 PMI 대체로 부적합하므로 제외
    ],
    "jp": [
        ("BSCICP03JPM665S", "일본 제조업 BCI (OECD CLI, 진폭조정)"),
    ],
    "eu": [
        ("BSCICP02EZM460S", "유로존 제조업 BCI (OECD MEI)"),
        ("BSCICP03EZM665S", "유로존 제조업 BCI (OECD CLI, 진폭조정)"),
    ],
    "uk": [
        ("BSCICP02GBM460S", "영국 제조업 BCI (OECD MEI)"),
        ("BSCICP03GBM665S", "영국 제조업 BCI (OECD CLI, 진폭조정)"),
    ],
    "de": [
        ("BSCICP02DEM460S", "독일 제조업 BCI (OECD MEI)"),
        ("BSCICP03DEM665S", "독일 제조업 BCI (OECD CLI, 진폭조정)"),
    ],
    "cn": [
        ("BSCICP03CNM665S", "중국 제조업 BCI (OECD CLI, 진폭조정)"),
    ],
    "kr": [
        ("BSCICP02KRM460S", "한국 제조업 BCI (OECD MEI)"),
        ("BSCICP03KRM665S", "한국 제조업 BCI (OECD CLI, 진폭조정)"),
    ],
}


# ── 실 제조업 PMI(50기준) 웹 스크래핑 + 영속 캐시 ────────────────────────────
# OECD BCI(100기준, FRED)는 사용자가 기대하는 'PMI 50기준'과 다른 지표라, 가능하면 실제
# S&P Global / au Jibun Bank 제조업 PMI 를 웹에서 보강한다. FRED/공식 무료 API 가 없는
# 데이터이므로 사용자 요청대로 '웹크롤링을 루틴으로' 사용하되, 아래 안전장치로 오류값 노출을 차단:
#   1) 값 검증 — 제조업 PMI 는 30~75 범위 밖이면 폐기 (BCI 폴백 유지).
#   2) 영속 캐시(.pmi_cache.json, GHA cache 액션이 런 간 보존) — 스크래핑 실패/스킵 시 최근
#      성공값(≤45일)을 재사용해 '값이 사라지거나 BCI 로 깜빡이는' 회귀를 막는다.
#   3) 스크래핑 게이트 — 캐시가 신선(<20h)하면 건너뛰고, 시도 실패 후 3h 는 재시도하지
#      않는다(과호출/차단 위험 최소화). (이전 게이트였던 AV_FETCH_FULL 은 일일 cron 이
#      hourly cron 과 같은 분에 발화하며 GitHub 이 이벤트를 합쳐 schedule 문자열이 일일
#      cron 으로 잡히지 않아 '한 번도 켜진 적이 없었음' — 2026-06-10 런 로그로 확인된
#      '7개국 PMI 데이터 오류(스크래핑 미동작 → 단종 BCI 노출)'의 근본 원인.)
PMI_CACHE_FILE = os.environ.get("PMI_CACHE_FILE", ".pmi_cache.json")
PMI_TE_SLUGS = {
    "us": "united-states", "jp": "japan", "eu": "euro-area", "cn": "china",
    "de": "germany", "uk": "united-kingdom", "kr": "south-korea",
}


def _load_pmi_cache():
    try:
        if os.path.exists(PMI_CACHE_FILE):
            with open(PMI_CACHE_FILE, "r", encoding="utf-8") as f:
                c = json.load(f)
                return c if isinstance(c, dict) else {}
    except Exception:
        pass
    return {}


def _save_pmi_cache(cache):
    try:
        with open(PMI_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
    except Exception as e:
        log(f"[PMI-scrape] 캐시 저장 실패(무시): {e}")


def _scrape_te_pmi(slug):
    """tradingeconomics.com/<slug>/manufacturing-pmi 에서 최신 제조업 PMI(NN.N) 추출.

    페이지 메타설명("Manufacturing PMI in Japan ... to 49.40 ...")에서 NN.N 형식 숫자만
    엄격히 매칭한다. 검증 실패/차단 시 None (BCI 폴백 유지 — 절대 오류값 미노출).
    TE 가 데이터센터 IP 를 차단하는 경우가 있어 직접 호출 실패 시 프록시
    (_get_via_proxies: 전용 CF Worker → 공개 프록시) 로 순차 우회한다.
    """
    url = f"https://tradingeconomics.com/{slug}/manufacturing-pmi"
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    try:
        html = _get_via_proxies(url, headers=hdrs, timeout=12, expect_json=False)
        if not html:
            return None
        m = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']',
                      html, re.I)
        desc = m.group(1) if m else html[:1200]
        if "PMI" not in desc:
            return None
        # 'PMI ... <동사구> ... (to|at|near) NN.N[N]' — TE 메타설명은 '49.40 points' 처럼
        # 소수 2자리가 일반적. (이전 정규식 [0-9]{2}\.[0-9]\b 는 '49.4' 뒤 '0' 때문에
        # \b 가 성립하지 않아 2자리 표기를 영영 못 잡았다 — 스크래핑 0건의 숨은 원인.)
        mv = re.search(
            r"PMI\s+in\s+[A-Za-z ]+?"
            r"(?:increased|decreased|rose|fell|edged up|edged down|was unchanged|"
            r"came in|stood|jumped|dropped|climbed|slipped|ticked up|ticked down|"
            r"held|remained|unchanged|registered|posted|hit|reached)?\s*"
            r"(?:to|at|near)?\s*([0-9]{2}\.[0-9]{1,2})\b", desc, re.I)
        if not mv:
            mv = re.search(r"([0-9]{2}\.[0-9]{1,2})\b", desc)
        if not mv:
            return None
        val = float(mv.group(1))
        if not (30.0 <= val <= 75.0):   # 제조업 PMI 합리 범위 밖 → 폐기
            return None
        # 발표 월 추정 — 설명에 'in <Month>' 가 있으면 사용, 없으면 직전 월.
        period = None
        mm = re.search(r"\bin\s+(January|February|March|April|May|June|July|August|"
                       r"September|October|November|December)\b", desc, re.I)
        months = {"january":1,"february":2,"march":3,"april":4,"may":5,"june":6,"july":7,
                  "august":8,"september":9,"october":10,"november":11,"december":12}
        now = datetime.now(KST)
        if mm:
            mo = months[mm.group(1).lower()]
            yr = now.year if mo <= now.month else now.year - 1
            period = f"{yr:04d}-{mo:02d}-01"
        if not period:
            pm = now.month - 1 or 12
            py = now.year if now.month > 1 else now.year - 1
            period = f"{py:04d}-{pm:02d}-01"
        return {"value": round(val, 1), "period": period}
    except Exception:
        return None


def fetch_real_pmi_scrape():
    """국가별 실 제조업 PMI(50기준) — 웹 스크래핑 + 영속 캐시. 실패 시 빈/캐시값.

    스크래핑 게이트(국가별): 캐시 성공값이 20h 이내면 건너뜀(사실상 일 1회 갱신).
    AV_FETCH_FULL=1 이면 강제 시도. 전체 시도 실패가 반복되지 않도록 마지막 시도
    시각(_lastAttemptAt)을 캐시에 남겨 3h 내 재시도를 막는다(과호출/차단 보호).
    """
    cache = _load_pmi_cache()
    now = datetime.now(KST)
    force = bool(os.environ.get("AV_FETCH_FULL"))

    def _hours_since(iso):
        try:
            return (now - datetime.fromisoformat(iso)).total_seconds() / 3600.0
        except Exception:
            return 1e9
    attempt_ok = force or _hours_since(cache.get("_lastAttemptAt") or "") >= 3.0
    cache_dirty = False
    out = {}
    for cc, slug in PMI_TE_SLUGS.items():
        ent0 = cache.get(cc) or {}
        fresh = _hours_since(ent0.get("scrapedAt") or "") < 20.0
        if attempt_ok and (force or not fresh):
            if not cache_dirty:        # 이번 런에서 실제 스크래핑을 시작 — 시도 시각 기록
                cache["_lastAttemptAt"] = now.isoformat()
                cache_dirty = True
            rec = _scrape_te_pmi(slug)
            if rec:
                hist = ent0.get("history") or {}
                hist[rec["period"]] = rec["value"]
                # 히스토리 최근 36개월만 유지
                hist = dict(sorted(hist.items())[-36:])
                cache[cc] = {"value": rec["value"], "period": rec["period"],
                             "scrapedAt": now.isoformat(), "history": hist}
                log(f"[PMI-scrape:{cc.upper()}] {slug}: {rec['value']} ({rec['period']})")
            else:
                log(f"[PMI-scrape:{cc.upper()}] {slug}: 실패(차단/형식 불일치) — 캐시/BCI 유지")
        ent = cache.get(cc)
        if not ent or ent.get("value") is None:
            continue
        # 캐시 신선도 — 마지막 성공 스크래핑이 45일 이내일 때만 사용.
        try:
            age = (now - datetime.fromisoformat(ent["scrapedAt"])).days
        except Exception:
            age = 999
        if age > 45:
            continue
        out[cc] = {
            **({"preserved_reason": "cache", "cachedAt": ent["scrapedAt"]}
               if _hours_since(ent.get("scrapedAt") or "") >= 20.0 else {}),   # 캐시 이어 씀(최대 45일) 표식
            "value":   ent["value"],
            "period":  ent.get("period"),
            "desc":    "제조업 PMI (S&P Global / au Jibun Bank)",
            "source":  "tradingeconomics.com (웹 스크래핑)",
            "scale":   "pmi50",
            "unit":    "지수 (50=중립, S&P Global PMI)",
            "history": ent.get("history") or {},
            "asof":    ent.get("period"),
        }
    if cache_dirty:
        _save_pmi_cache(cache)
    return out


def fetch_pmi_indicators():
    """국가별 제조업 PMI / BCI / BSI 일괄 페치 — 다중 후보 시리즈 폴백.

    Returns: {cc: {"pmi_cc": {value, period, desc, source, history}}}

    - FRED OECD BSCI 시리즈는 단종/누락이 잦으므로 후보 2개씩 순차 시도.
    - 한국은 위와 별개로 ECOS 511Y003 BSI (실제 50기준 다이퓨전 인덱스) 도 수집.
    - 모든 후보 실패 시 해당 cc 항목은 미생성 (프론트엔드는 '— ' 표시).
    """
    if not FRED_API_KEY:
        log("[PMI] FRED_API_KEY 없음 — PMI 수집 건너뜀")
        return {}
    out = {}
    for cc, candidates in PMI_FRED_CANDIDATES.items():
        # 후보 시리즈를 모두 시도해 '가장 최신' 관측을 가진 시리즈를 채택한다.
        # (과거 결함: 첫 후보(MEI)가 비면 두 번째(CLI)로 넘어가는데, 일본 CLI 는 2023-12 에
        #  단종돼 2년 넘게 묵은 값을 '현재값'으로 노출했다 → 최신 날짜 우선으로 교정.)
        best = None   # (latest_date, obs, series_id, desc)
        for series_id, desc in candidates:
            try:
                obs = fetch_fred_series(series_id, limit=60)
            except Exception as e:
                log(f"[PMI:{cc.upper()}] {series_id} 오류: {e}")
                continue
            if not obs:
                log(f"[PMI:{cc.upper()}] {series_id}: 데이터 없음 — 다음 후보 시도")
                continue
            latest = obs[0]["date"]
            if best is None or latest > best[0]:
                best = (latest, obs, series_id, desc)
        if not best:
            log(f"[PMI:{cc.upper()}] 모든 후보 시리즈 실패 — 해당 국가 PMI 미생성")
            continue
        _, obs, series_id, desc = best
        # 단종 시리즈 컷오프 — '가장 최신' 후보조차 ~13개월 넘게 묵었으면(일본/중국 CLI 처럼
        # FRED 에서 단종) 그 값을 '현재 지표'로 노출하는 것 자체가 데이터 오류다.
        # 미생성으로 두면 ① 아래 실 PMI 웹 보강이 채우거나 ② 프론트가 '—' 표시한다.
        try:
            best_age = (datetime.now(KST).replace(tzinfo=None)
                        - datetime.strptime(obs[0]["date"][:10], "%Y-%m-%d")).days
        except Exception:
            best_age = 0
        if best_age > 400:
            log(f"[PMI:{cc.upper()}] {series_id} 최신 관측이 {best_age}일 전({obs[0]['date']}) — "
                f"단종 시리즈로 보고 폐기 (실 PMI 스크래핑/'—' 표시로 대체)")
            continue
        history = {o["date"]: o["value"] for o in obs}
        out.setdefault(cc, {})[f"pmi_{cc}"] = {
            "value":   obs[0]["value"],
            "period":  obs[0]["date"],
            "desc":    desc,
            "source":  f"FRED:{series_id} (OECD)",
            "history": history,
        }
        log(f"[PMI:{cc.upper()}] {series_id}: {obs[0]['value']:.1f} ({obs[0]['date']}) — 최신 후보 채택")

    # 한국 PMI 보강: ECOS BSI 제조업 (기업경기실사지수)
    # 왜: 종전 후보(511Y003·511Y014·512Y014/AX1AA)는 전부 INFO-200 — 511Y* 는 BSI 표가 아니고, BSI 표는 항목이
    #   둘(업종/지표)이다. 실적표 512Y013, 전망표 512Y014, 업종 C0000=제조업·99988=전산업, 지표 AA=업황 실적·BA=업황 전망.
    #   sample 키 실호출로 2026-09 제조업 업황 실적 79, 전망 81 확인(2026-09-30).
    if ECOS_API_KEY:
        bsi_candidates = [
            ("512Y013", "C0000/AA", "한국 제조업 BSI (업황 실적)"),
            ("512Y014", "C0000/BA", "한국 제조업 BSI (업황 전망)"),
            ("512Y013", "99988/AA", "한국 전산업 BSI (업황 실적)"),
        ]
        for stat, item, desc in bsi_candidates:
            try:
                bsi = _ecos_latest(stat, item, "M", desc, f"ECOS:{stat}/{item}")
                if bsi:
                    # KR pmi_kr 가 비어있으면 ECOS BSI 를 primary 로 사용 (50기준에 더 가까움)
                    if not (out.get("kr", {}).get("pmi_kr") or {}).get("value"):
                        out.setdefault("kr", {})["pmi_kr"] = bsi
                        log(f"[PMI:KR] ECOS BSI ({stat}/{item}) 를 pmi_kr 로 사용: {bsi['value']}")
                    else:
                        # 이미 BCI 가 있으면 별도 키로 추가
                        out.setdefault("kr", {})["pmi_kr_bsi"] = bsi
                        log(f"[PMI:KR-BSI] {stat}/{item}: {bsi['value']} ({bsi['period']})")
                    break
            except Exception as e:
                log(f"[PMI:KR-BSI] {stat}/{item} 오류: {e}")

    # ── BCI 스케일 정규화 (일관된 '100=중립' 경기지수) ──
    # OECD BSCI 시리즈는 두 스케일이 혼재한다:
    #   · MEI(BSCICP02): 순감응(net balance) — 0 중심 (예: 미국 +5.4, 독일 -14.5, 유로존 -6.8)
    #   · CLI(BSCICP03): 진폭조정 지수 — 100 중심 (예: 일본 100.8, 중국 97.7)
    # 카드/차트가 '제조업 PMI(50기준)' 로 오표기되던 문제를 바로잡고 국가 간 비교가 가능하도록,
    # 0중심(순감응) 값을 +100 보정해 모두 '100=중립(장기평균)' 지수로 통일한다.
    # (관측 범위상 |v|<50 이면 순감응, 그 이상이면 이미 지수형 — 안전한 휴리스틱.)
    def _to_index100(v):
        try:
            f = float(v)
        except (TypeError, ValueError):
            return v
        return round(f + 100, 2) if abs(f) < 50 else round(f, 2)
    now_naive = datetime.now(KST).replace(tzinfo=None)
    for cc, node in out.items():
        rec = node.get(f"pmi_{cc}")
        if not rec or rec.get("value") is None:
            continue
        # 한국은 위에서 ECOS BSI(50기준 다이퓨전)를 채택했을 수 있다 — 이 경우 +100 보정 금지.
        if rec.get("source", "").startswith("ECOS"):
            rec["scale"] = "bsi"
            rec["unit"]  = "지수 (50=중립, 한국은행 BSI)"
        else:
            rec["value"] = _to_index100(rec["value"])
            if isinstance(rec.get("history"), dict):
                rec["history"] = {k: _to_index100(v) for k, v in rec["history"].items()}
            rec["scale"] = "index100"
            rec["unit"]  = "지수 (장기평균 100=중립, OECD BCI)"
        # desc 정정 — 실제로는 OECD 기업경기지수(BCI), S&P Global PMI 아님.
        if rec.get("scale") == "index100":
            rec["desc"] = "제조업 경기지수(OECD BCI)"
        # 신선도 검사 — 월간 지표가 ~120일 이상 묵었으면 '갱신 지연' 플래그(프론트가 ⚠ 표시).
        try:
            pd = datetime.strptime(str(rec.get("period", ""))[:10], "%Y-%m-%d")
            age_days = (now_naive - pd).days
            rec["asof"] = rec.get("period")
            if age_days > 120:
                rec["stale"] = True
                log(f"[PMI:{cc.upper()}] ⚠ 데이터 지연 {age_days}일 (period={rec.get('period')})")
        except Exception:
            pass

    # ── 실 제조업 PMI(50기준, S&P Global) 웹 보강 ──────────────────────────
    # OECD BCI(100기준)는 사용자가 기대하는 'PMI 50기준'과 다른 지표다. 가능하면 실제
    # S&P Global / au Jibun Bank 제조업 PMI 를 웹에서 보강해 BCI 대신 노출한다(검증 실패 시 BCI 유지).
    try:
        real = fetch_real_pmi_scrape()
        for cc, rec in (real or {}).items():
            if rec and rec.get("value") is not None:
                out.setdefault(cc, {})[f"pmi_{cc}"] = rec
                log(f"[PMI:{cc.upper()}] 실 PMI 보강 채택: {rec['value']} ({rec.get('period')}) ← {rec.get('source')}")
    except Exception as e:
        log(f"[PMI] 실 PMI 웹 보강 오류(무시, BCI 유지): {e}")
    return out


# ============================================================
# ECOS API (한국은행 경제 통계)
# ============================================================
def fetch_ecos_series(stat_code, item_code="", freq="A", start_period=None, end_period=None, limit=5):
    """ECOS API 시계열 데이터 조회."""
    if not ECOS_API_KEY:
        return None
    now = datetime.now(KST)
    if not start_period:
        if freq == "A":
            start_period = str(now.year - limit)
            end_period   = str(now.year)
        elif freq == "M":
            start_period = (now - timedelta(days=30*limit)).strftime("%Y%m")
            end_period   = now.strftime("%Y%m")
        elif freq == "Q":
            y = now.year; q = (now.month-1)//3 + 1
            start_period = f"{y-limit}Q1"
            end_period   = f"{y}Q{q}"
    try:
        url = f"{ECOS_BASE}/StatisticSearch/{ECOS_API_KEY}/json/kr/1/{limit*12}/{stat_code}/{freq}/{start_period}/{end_period}/{item_code}"
        r = requests.get(url, timeout=15)
        r.raise_for_status()
        data = r.json()
        ss = data.get("StatisticSearch")
        if not ss:
            # 왜: ECOS 는 코드가 틀려도 HTTP 200 + RESULT(INFO-200 등)로 답한다. 여기서 말없이
            # None 을 돌려 4런 내내 폴백 줄만 찍혔다 — 어느 표·항목을 무슨 사유로 거부했는지 한 줄 남긴다.
            res = data.get("RESULT") or {}
            log(f"[ECOS] {stat_code}/{item_code or '-'} StatisticSearch 없음: {res.get('CODE')} {res.get('MESSAGE')}")
            return None
        rows = ss.get("row", [])
        return rows if rows else None
    except Exception as e:
        log(f"[ECOS] {stat_code} 오류: {e}")
        return None


def _exports_from_ecos(r):
    """ECOS 901Y118 T002(천달러, 'YYYYMM') → 화면·번들이 읽는 FRED 모양(USD, 'YYYY-MM-01'). 없으면 None."""
    if not r or not r.get("history") or r.get("value") is None:
        return None
    mk = lambda t: f"{str(t)[:4]}-{str(t)[4:6]}-01"
    return {"value": round(r["value"] * 1000), "period": mk(r["period"]), "desc": r["desc"],
            "source": r["source"], "unit": "USD",
            "history": {mk(t): round(v * 1000) for t, v in r["history"].items()}}


def _ecos_latest(stat_code, item_code, freq, desc, source_id, limit=60, name_filter=None):
    """ECOS 단일 시계열 최신값 + 60개월/분기/연 히스토리 조회 헬퍼.
    limit 60 → 월간이면 5년, 분기면 15년, 연이면 60년 (분기/연 차트 적절 표시).

    name_filter: item_code="" (전체 항목 조회) 처럼 여러 항목이 섞여 오는 경우,
    ITEM_NAME1 에 이 키워드가 포함된 첫 항목의 시계열만 골라낸다. 항목 코드가
    개편되어 명시 코드가 전부 빗나가도 이름으로 찾을 수 있게 하는 안전망.
    """
    rows = fetch_ecos_series(stat_code, item_code, freq, limit=limit)
    if not rows:
        return None
    if name_filter:
        matches = [r for r in rows if name_filter in str(r.get("ITEM_NAME1") or "")]
        if matches:
            first_code = matches[0].get("ITEM_CODE1")
            rows = [r for r in matches if r.get("ITEM_CODE1") == first_code]
        elif item_code == "":
            return None   # 전체 항목 조회인데 이름 매칭 0건 → 엉뚱한 항목 채택 방지
    # 최신값이 가장 뒤일 수도, 앞일 수도 있으므로 TIME 기준 정렬
    rows_sorted = sorted(rows, key=lambda r: r.get("TIME", ""))
    latest = rows_sorted[-1]
    val = _parse_num(latest.get("DATA_VALUE"))
    if val is None:
        return None
    # 히스토리 (모든 관측값)
    history = {}
    for row in rows_sorted:
        t = row.get("TIME")
        v = _parse_num(row.get("DATA_VALUE"))
        if t and v is not None:
            history[t] = v
    return {
        "value": val,
        "period": latest.get("TIME"),
        "desc": desc,
        # 호출부 셋(BSI·부동산 ECOS 폴백 둘)이 'ECOS:…' 를 붙여 넘겨 'ECOS:ECOS:512Y013/…' 가 됐다 — 한 번만 붙인다
        "source": source_id if str(source_id).startswith("ECOS:") else f"ECOS:{source_id}",
        "history": history,
    }


def _ecos_try_multi(stat_codes, items, freq, desc, source_id, name_filter=None):
    """여러 stat_code × item_code 조합을 시도해서 성공한 첫 번째 결과를 반환.
    각 ECOS 시리즈는 시기에 따라 코드 체계가 변경되거나 신·구 코드가 공존함.
    """
    if isinstance(stat_codes, str): stat_codes = [stat_codes]
    if isinstance(items, str): items = [items]
    for stat in stat_codes:
        for item in items:
            r = _ecos_latest(stat, item, freq, desc, source_id, name_filter=name_filter)
            if r:
                return r, stat, item
    return None, None, None


# KeyStatisticList 응답 캐시 — 지표 4~5종이 각자 폴백을 타면 같은 100대 목록을
# 반복 조회하게 되므로 프로세스 생애 1회만 받는다 (실패 시 캐시하지 않음 = 재시도 허용).
_KEYSTAT_CACHE = {"rows": None}


def _ecos_key_statistic(keyword, desc, source_id):
    """ECOS 100대 통계지표(KeyStatisticList)에서 지표명 키워드로 최신값 조회.

    통계표/항목 코드가 개편되어 StatisticSearch 조합이 전부 실패할 때의 최후 폴백.
    코드가 아닌 '지표 이름'으로 찾으므로 개편에 강하다. 최신 1개 값만 제공(히스토리 없음).
    """
    if not ECOS_API_KEY:
        return None
    try:
        rows = _KEYSTAT_CACHE["rows"]
        if rows is None:
            url = f"{ECOS_BASE}/KeyStatisticList/{ECOS_API_KEY}/json/kr/1/100/"
            r = requests.get(url, timeout=15)
            r.raise_for_status()
            rows = (r.json().get("KeyStatisticList") or {}).get("row") or []
            _KEYSTAT_CACHE["rows"] = rows
        for row in rows:
            name = str(row.get("KEYSTAT_NAME") or "")
            if keyword not in name:
                continue
            val = _parse_num(row.get("DATA_VALUE"))
            if val is None:
                continue
            unit = str(row.get("UNIT_NAME") or "")
            # 소비처는 '10억원(=십억원)' 단위를 전제 — 조원 단위로 오면 환산해 일관성 유지
            if "조원" in unit:
                val *= 1000
                unit = "십억원"
            t = str(row.get("CYCLE") or "")
            return {
                "value": val,
                "period": t,
                "desc": f"{desc} — KeyStat:{name}",
                "source": f"ECOS:KeyStatisticList",
                "history": {t: val} if t else {},
            }
    except Exception as e:
        log(f"[ECOS] KeyStatisticList 오류: {e}")
    return None


def fetch_ecos_economic_indicators():
    """주요 한국 경제 지표 일괄 조회 (ECOS).

    각 ECOS 시리즈 ID 는 ECOS 통계지원 > 통계조회 페이지에서 확인. 잘못된 항목 코드는
    데이터 0건으로 회신되므로 정상 응답이 오는 시리즈만 결과에 포함.
    여러 stat × item 조합을 시도하여 ECOS 정책 변경에도 대응.
    """
    if not ECOS_API_KEY:
        log("[ECOS] API 키 없음 — 건너뜀")
        return {}
    result = {}
    # ─── 통화·금리 ───
    r = _ecos_latest("722Y001", "0101000", "M", "한국 기준금리", "722Y001")
    if r: result["base_rate_kr"] = r; log(f"[ECOS] 기준금리: {r['value']} ({r['period']})")

    # ─── 물가 ───
    r = _ecos_latest("901Y009", "0", "M", "한국 소비자물가지수", "901Y009")
    if r: result["cpi_kr"] = r; log(f"[ECOS] CPI: {r['value']} ({r['period']})")

    # PPI - 생산자물가지수 (404Y014) — 총지수 item 코드 후보 여럿 시도
    r, _, used_item = _ecos_try_multi(
        ["404Y014"],
        ["1010000", "*AA", "T00000", "0000", "X1AA", "AA0000"],
        "M", "한국 생산자물가지수", "404Y014",
    )
    if r:
        result["ppi_kr"] = r
        log(f"[ECOS] PPI: {r['value']} ({r['period']}) item={used_item}")

    # ─── 경기 ───
    # GDP 성장률 (전기비 또는 전년동기비)
    # 정식 표 = 200Y102 item 10111 '국내총생산(GDP)(실질, 계절조정, 전기비)' %.
    # 옛 후보(200Y104·200Y005…)는 전부 빈 응답이라 매 런 KeyStatisticList(1점) 폴백이었다(2026-09-30 sample 키 실측).
    r, used_stat, used_item = _ecos_try_multi(
        ["200Y102", "200Y104", "200Y005", "200Y002", "200Y001"],
        ["10111", "10101", "1000", "0000", "AAA", "GDP"],
        "Q", "한국 실질GDP 성장률(전기비)", "GDP",
    )
    if r:
        r["source"] = f"ECOS:{used_stat}"
        result["gdp_kr"] = r
        log(f"[ECOS] GDP: {r['value']} ({r['period']}) stat={used_stat} item={used_item}")
    else:
        # 코드 조합 전패 시 100대 통계지표 이름 매칭 폴백 (가계신용과 동일 패턴).
        # 100대 지표의 공식 명칭은 '경제성장률(실질, 계절조정 전기대비)' — 키워드 부분매칭.
        r = _ecos_key_statistic("경제성장률", "한국 실질GDP 성장률(전기비)", "GDP")
        if r:
            result["gdp_kr"] = r
            log(f"[ECOS] GDP: {r['value']} ({r['period']}) — KeyStatisticList 폴백")
        else:
            log("[ECOS] GDP: StatisticSearch·KeyStatisticList 모두 실패 — 미수집")

    # 산업생산지수 - 901Y033 (광공업생산지수) / 901Y043 (제조업)
    # ECOS 통계기준 변경으로 코드가 자주 바뀌므로 여러 조합 시도
    r, used_stat, used_item = _ecos_try_multi(
        ["901Y033", "901Y055", "901Y034"],
        ["I61BC", "A00", "AAA", "0", "1", "I61B", "I61BC1"],
        "M", "한국 광공업생산지수", "IP",
    )
    if r:
        r["source"] = f"ECOS:{used_stat}"
        result["ip_kr"] = r
        log(f"[ECOS] 산업생산: {r['value']} ({r['period']}) stat={used_stat} item={used_item}")

    # 경제 일정 헤드라인 짝(2026-11-04) — 산업활동동향 = 전산업생산(계절조정) 전월비, 고용동향 = 취업자(원계열) 전년동월 증감.
    # 두 축 표라 "항목/원계열·계절조정" 을 붙여 보낸다(한 시점에 두 줄이 섞이지 않게). 화면 카드는 없고 일정 칸만 쓴다.
    for _key, _item, _desc, _src in (("ip_all_kr", "A00/2", "한국 전산업생산지수 (계절조정, 2020=100)", "901Y033/A00/2"),
                                     ("employed_kr", "I61BA/I28A", "한국 취업자 (원계열, 천명)", "901Y027/I61BA/I28A")):
        r = _ecos_latest(_src.split("/")[0], _item, "M", _desc, _src)
        if r:
            result[_key] = r
            log(f"[ECOS] {_key}: {r['value']} ({r['period']}) +{len(r.get('history') or {})}점")
        else:
            log(f"[ECOS] {_key} 미수집 — 직전 값 유지")

    # 소매판매 - 정식 표 = 901Y100 '소매판매액지수' 총지수(G0) × 계절조정지수(T3), 2020=100.
    # 둘째 축(T1 경상·T2 불변·T3 계절조정)을 안 주면 한 달에 세 줄이 섞이므로 "G0/T3" 로 둘 다 준다.
    r, used_stat, used_item = _ecos_try_multi(
        ["901Y100", "901Y028", "901Y055", "901Y027"],
        ["G0/T3", "I71BC", "RT00", "A00", "AAA", "0", "1", "I71BC1"],
        "M", "한국 소매판매액지수", "RETAIL",
    )
    if r:
        r["source"] = f"ECOS:{used_stat}"
        result["retail_kr"] = r
        log(f"[ECOS] 소매판매: {r['value']} ({r['period']}) stat={used_stat} item={used_item}")
    else:
        # 코드 조합 전패 시 100대 통계지표 이름 매칭 폴백.
        # 명칭 변형 대비 정확한 이름('소매판매액지수')부터 시도, 실패 시 축약 키워드.
        for kw in ("소매판매액지수", "소매판매"):
            r = _ecos_key_statistic(kw, "한국 소매판매액지수", "RETAIL")
            if r:
                result["retail_kr"] = r
                log(f"[ECOS] 소매판매: {r['value']} ({r['period']}) — KeyStatisticList 폴백({kw})")
                break
        else:
            log("[ECOS] 소매판매: StatisticSearch·KeyStatisticList 모두 실패 — 미수집")

    # ─── 고용 ───
    # 실업률 - 901Y027 (경제활동인구).
    # ⚠ 주의: I61EC = 고용률(%) 약 62%, I61G/I61F = 실업률(%) 약 3%
    # 값 범위로 판단하여 실업률만 채택 (0~10% 범위)
    # 후보 item 코드 시도 후 값이 0~15 범위에 들어오는 것만 채택
    # 정식 = I61BC(실업률) × I28A(원계열). 화면의 기존 값(KeyStatisticList 2.0)이 원계열이라 끊김 없이 이어진다.
    candidates = ["I61BC/I28A", "I61G", "I61F", "I61BB", "I61EAA", "I61CA"]
    chosen = None
    for item in candidates:
        _d = "한국 실업률 (원계열)" if item == "I61BC/I28A" else "한국 실업률 (계절조정)"
        r = _ecos_latest("901Y027", item, "M", _d, "UNEMP")
        if r and r.get("value") is not None and 0 < r["value"] < 15:
            chosen = (r, item)
            break
    if chosen:
        r, used_item = chosen
        r["source"] = "ECOS:901Y027"
        result["unemployment_kr"] = r
        log(f"[ECOS] 실업률: {r['value']}% ({r['period']}) item={used_item}")
    else:
        # 백업: 200Y004 (취업·실업·근로) 시리즈
        r = _ecos_latest("200Y004", "1010000", "M", "한국 실업률", "UNEMP")
        if r and 0 < (r.get("value") or 0) < 15:
            result["unemployment_kr"] = r
            log(f"[ECOS] 실업률 (200Y004): {r['value']}%")
        else:
            # 최후 폴백: 100대 통계지표 이름 매칭 — 실업률은 100대 지표에 포함.
            # 값 범위 검증(0~15%)은 동일 적용 (고용률 62% 류 오매칭 차단).
            r = _ecos_key_statistic("실업률", "한국 실업률", "UNEMP")
            if r and 0 < (r.get("value") or 0) < 15:
                result["unemployment_kr"] = r
                log(f"[ECOS] 실업률: {r['value']}% ({r['period']}) — KeyStatisticList 폴백")
            else:
                log("[ECOS] 실업률: StatisticSearch·KeyStatisticList 모두 실패 — 미수집")

    # ─── 무역 ───
    # 경상수지 - 301Y013. item: 000000 (전체)
    r = _ecos_latest("301Y013", "000000", "M", "한국 경상수지 (백만달러)", "301Y013")
    if r: result["current_account_kr"] = r; log(f"[ECOS] 경상수지: {r['value']} ({r['period']})")

    # 수출금액지수(관세청 통관, 2020=100, USD 기준) — 403Y001 총지수(*AA).
    # 종전엔 401Y013·401Y014·401Y015·401Y016·901Y011 을 시도했는데 다섯 표 모두 ECOS 에
    # 존재하지 않아(StatisticTableList INFO-200, 2026-09-24 실측) 매 런 '미수집'이었다.
    # 달러 금액(exports_kr)은 FRED IMTS 가 담당하고(2~3개월 지연), 이 지수가 적시성을 맡는다.
    r = _ecos_latest("403Y001", "*AA", "M", "한국 수출금액지수 (통관, 2020=100)", "403Y001")
    if r:
        r["unit"] = "2020=100"
        result["exports_idx_kr"] = r
        log(f"[ECOS] 수출금액지수: {r['value']} ({r['period']})")
    else:
        log("[ECOS] 수출금액지수(403Y001) 미수집")

    # 수출액(관세청 통관, 천달러) — 901Y118 「수출입 총괄」 T002. 종전 FRED XTEXVA01KRM667S(OECD 중계, 계절조정)는
    # 약 3개월 늦어 2026-11-04 에 8월분이 마지막이었다(통관 9월분은 10월 중순 공표). 통관 원계열이라 언론 수치와
    # 같고 FRED 계열과는 약 2% 다르다(계절조정 · 집계 기준) — 이어 붙이지 않고 계열째 바꾼다. 화면·번들이 FRED
    # 모양(USD · 'YYYY-MM-01' 키)을 읽으므로 그 모양으로 바꿔 싣는다.
    node = _exports_from_ecos(_ecos_latest("901Y118", "T002", "M", "한국 수출액 (관세청 통관, USD)", "901Y118/T002"))
    if node:
        result["exports_kr"] = node
        log(f"[ECOS] 수출액(통관): {node['value'] / 1e8:.1f}억달러 ({node['period']}) +{len(node['history'])}점")
    else:
        log("[ECOS] 수출액(901Y118) 미수집 — 직전 값 유지")

    # 외환보유액(금 제외 아님 — 합계 항목 99, 천달러) — 한은 732Y001 이 FRED(IMF IFS 중계)보다 2개월 빠르다(2026-12-04: 11월말분 발표일에 반영).
    # 화면이 FRED 모양(백만USD · 'YYYY-MM-01')을 읽으므로 천달러 ÷ 1,000 으로 바꿔 싣는다. 실패하면 FRED 노드가 남는다.
    r = _ecos_latest("732Y001", "99", "M", "한국 외환보유액 (한국은행 732Y001, 백만USD)", "732Y001/99")
    if r and r.get("value"):
        mk = lambda t: f"{str(t)[:4]}-{str(t)[4:6]}-01"
        result["fx_reserves_kr"] = {"value": r["value"] / 1000, "period": mk(r["period"]), "desc": r["desc"],
                                    "source": r["source"], "unit": "백만USD",
                                    "history": {mk(t): v / 1000 for t, v in r["history"].items()}}
        log(f"[ECOS] 외환보유액: {r['value'] / 1e5:.1f}억달러 ({r['period']})")
    else:
        log("[ECOS] 외환보유액(732Y001) 미수집 — FRED 값 유지")

    # ─── 부동산 (KR) ──────────────────────────────────────────
    # 주담대 평균금리 - 121Y006 (예금은행 가중평균금리), item: 종류별 코드
    r, used_stat, used_item = _ecos_try_multi(
        ["121Y006", "121Y013"],
        ["BECBLA01", "BECBLA02", "BECBLA0301", "BB001", "BHBLA"],
        "M", "한국 주담대 평균금리 (신규)", "MORT_RATE",
    )
    if r:
        r["source"] = f"ECOS:{used_stat}"
        result["mortgage_rate_kr"] = r
        log(f"[ECOS] 주담대 금리: {r['value']} ({r['period']}) item={used_item}")

    # 가계신용 잔액 - 정식 표 = 151Y001 item 1000000 '가계신용'(십억원, 분기). 151Y005 류는 빈 응답.
    # 명시 항목 코드가 전부 빗나가는 사례가 확인됨(런 로그에 가계신용 줄 자체가 없음) —
    # ① 항목 코드 미지정("")으로 전체 항목을 받아 ITEM_NAME1='가계신용' 을 이름으로 매칭,
    # ② 그래도 실패하면 100대 통계지표(KeyStatisticList)에서 이름으로 최신값 폴백.
    r, used_stat, used_item = _ecos_try_multi(
        ["151Y001", "151Y005", "151Y009", "151Y013"],
        ["1000000", "1100000", "AAA", "1000", "0000", "1A0", ""],
        "Q", "한국 가계신용 잔액 (10억원)", "HOUSEHOLD_DEBT",
        name_filter="가계신용",
    )
    if r:
        r["source"] = f"ECOS:{used_stat}"
        result["household_debt_kr"] = r
        log(f"[ECOS] 가계신용: {r['value']} ({r['period']}) item={used_item or '(이름매칭)'}")
    else:
        r = _ecos_key_statistic("가계신용", "한국 가계신용 잔액 (10억원)", "HOUSEHOLD_DEBT")
        if r:
            result["household_debt_kr"] = r
            log(f"[ECOS] 가계신용: {r['value']} ({r['period']}) — KeyStatisticList 폴백")
        else:
            log("[ECOS] 가계신용: StatisticSearch·KeyStatisticList 모두 실패 — 미수집")

    return result


# ============================================================
# R-ONE API (한국부동산원 부동산 가격지수)
# ============================================================
_RONE_MAX_PSIZE = 1000   # 신 API 한도 — 넘으면 ERROR-336 으로 통째 거부된다


def fetch_rone_stats(stats_id, item_code1=None, item_code2=None, item_code3=None,
                    period_type="M", start_prd=None, end_prd=None, limit=24, page=1):
    """R-ONE 신 OpenAPI (SttsApiTblData) 호출.

    stats_id: 통계 ID (예: A_2024_00026 전국주택가격동향조사 매매가격지수)
    item_code1~3: 분류 코드 (지역, 주택유형 등)
    """
    if not REALESTATE_API_KEY:
        return None
    now = datetime.now(KST)
    if not start_prd:
        if period_type == "M":
            start_prd = (now - timedelta(days=30 * limit)).strftime("%Y%m")
            end_prd   = now.strftime("%Y%m")
        elif period_type == "W":
            start_prd = (now - timedelta(days=7 * limit)).strftime("%Y%m%d")
            end_prd   = now.strftime("%Y%m%d")
        elif period_type == "Q":
            start_prd = f"{now.year - 5}Q1"
            end_prd   = f"{now.year}Q{(now.month - 1) // 3 + 1}"
        else:  # Y
            start_prd = str(now.year - limit)
            end_prd   = str(now.year)
    # R-ONE OpenAPI 의 DTACYCLE_CD 는 2글자 코드를 사용한다 (개발가이드 예: DTACYCLE_CD=YY).
    # 단일 문자("M"/"Q"/"Y"/"W")를 그대로 보내면 모든 STATBL_ID 가 빈 응답을 반환하므로
    # (유효한 통계표 ID 도 동일) 반드시 2글자 코드로 매핑해야 한다.
    cycle_code = {"M": "MM", "Q": "QQ", "Y": "YY", "W": "WK"}.get(period_type, period_type)
    if limit > _RONE_MAX_PSIZE:
        # 시군구 전체 행(limit 6000)을 한 번에 달라고 해 매 런 'ERROR-336 데이터요청은 한번에
        # 최대 1,000건' 으로 거부됐다 → 시도·시군구 지도가 늘 시드값이었다(2026-09-24 CI 실측).
        # 1,000건씩 끝 페이지(1,000 미만)까지 이어 받는다.
        out = []
        for pg in range(1, limit // _RONE_MAX_PSIZE + 2):
            rows = fetch_rone_stats(stats_id, item_code1, item_code2, item_code3, period_type,
                                    start_prd, end_prd, limit=_RONE_MAX_PSIZE, page=pg)
            if not rows:
                break
            out.extend(rows if isinstance(rows, list) else [rows])
            if len(out) >= limit or (isinstance(rows, list) and len(rows) < _RONE_MAX_PSIZE):
                break
        return out or None
    params = {
        "KEY":        REALESTATE_API_KEY,
        "Type":       "json",
        "pIndex":     page,
        "pSize":      limit,
        "STATBL_ID":  stats_id,
        "DTACYCLE_CD": cycle_code,
        "WRTTIME_IDTFR_ID_FROM": start_prd,
        "WRTTIME_IDTFR_ID_TO":   end_prd,
    }
    if start_prd == end_prd:
        # 한 시점은 WRTTIME_IDTFR_ID 로 준다 — 서버는 _FROM/_TO 를 무시하고 2003년부터 전부 준다
        # (키 없이 실측 2026-09-30: 범위 202607~202608 → 56,148행·첫 행 200311, 단일 202608 → 236행).
        del params["WRTTIME_IDTFR_ID_FROM"], params["WRTTIME_IDTFR_ID_TO"]
        params["WRTTIME_IDTFR_ID"] = start_prd
    if item_code1: params["ITM_ID"]    = item_code1
    if item_code2: params["CLS_ID"]    = item_code2
    if item_code3: params["CLS_ID_2"]  = item_code3
    if start_prd == end_prd:
        from urllib.parse import urlencode
        log(f"[R-ONE-new] 요청 {RONE_BASE}/SttsApiTblData.do?{urlencode({k: v for k, v in params.items() if k != 'KEY'})}")
    # 신 API: https://www.reb.or.kr/r-one/openapi/SttsApiTblData.do
    # 응답 구조 케이스:
    #   1) {"SttsApiTblData": [{"head":[...]}, {"row":[...]}]}  → 정상
    #   2) {"SttsApiTblData": [{"head":[{"RESULT":{...}}]}]}    → STATBL_ID 오류 등
    #   3) {"RESULT": {"CODE":"INFO-200","MESSAGE":"해당하는 데이터가 없습니다."}}
    #   4) HTML/일반 텍스트 응답 (서버 점검 등)
    try:
        # R-ONE 은 연속 호출 시 연결을 자주 끊는다(RemoteDisconnected). 호출 간 간격(throttle)을
        # 두면 드롭이 크게 줄어든다. 그래도 끊기면 백오프 재시도(최대 4회).
        _time.sleep(1.0)
        r = None
        for attempt in range(4):
            try:
                r = requests.get(f"{RONE_BASE}/SttsApiTblData.do", params=params, timeout=25,
                                 headers={"User-Agent": "Mozilla/5.0 (economic-site fetch)"})
                break
            except requests.exceptions.RequestException as e:
                if attempt == 3:
                    log(f"[R-ONE-new] {stats_id}: 연결 실패(재시도 소진) {type(e).__name__}")
                    return None
                _time.sleep(2.0 * (attempt + 1))
        if r.status_code != 200:
            log(f"[R-ONE-new] {stats_id}: HTTP {r.status_code}")
            return None
        try:
            data = r.json()
        except ValueError:
            log(f"[R-ONE-new] {stats_id}: JSON 파싱 실패 — 응답 앞 100자: {r.text[:100]}")
            return None
        # 응답 진단 — 어떤 케이스인지 명확히 로그
        if isinstance(data, dict):
            top_result = data.get("RESULT") or {}
            if top_result.get("CODE", "").startswith("INFO-2") or "데이터" in top_result.get("MESSAGE", ""):
                log(f"[R-ONE-new] {stats_id}: {top_result.get('CODE')} {top_result.get('MESSAGE','')[:60]}")
                return None
            rows_envelope = data.get("SttsApiTblData", [])
            if isinstance(rows_envelope, list):
                # head 의 RESULT 코드 확인
                for blk in rows_envelope:
                    if isinstance(blk, dict) and "head" in blk:
                        for h in (blk.get("head") or []):
                            res = (h or {}).get("RESULT") or {}
                            code = res.get("CODE", "")
                            msg  = res.get("MESSAGE", "")
                            if code and not code.startswith("INFO-000"):
                                log(f"[R-ONE-new] {stats_id}: {code} {msg[:60]}")
                                return None
                # row 추출
                for blk in rows_envelope:
                    if isinstance(blk, dict) and "row" in blk:
                        rows = blk["row"]
                        log(f"[R-ONE-new] {stats_id}: {len(rows) if isinstance(rows, list) else 1}행 수집")
                        return rows
        log(f"[R-ONE-new] {stats_id}: 응답 형식 미확인 — 키={list(data.keys()) if isinstance(data, dict) else type(data).__name__}")
        return None
    except Exception as e:
        log(f"[R-ONE-new] {stats_id} 예외: {e}")
        return None


def fetch_rone_table_catalog(name_kw, cycle_code="MM", limit=200):
    """R-ONE 통계표 목록(SttsApiTbl)에서 이름으로 STATBL_ID 를 자동 탐색.

    하드코딩한 STATBL_ID 가 (등록 차수 변경 등으로) 더 이상 유효하지 않을 때
    이름 키워드로 현재 유효한 통계표 ID 를 동적으로 찾아 자가 복구한다.
    응답 구조/네트워크 오류 시 빈 리스트를 반환하므로 빌드를 깨지 않는다.

    Returns: [(STATBL_ID, STATBL_NM), ...] — name_kw 를 STATBL_NM 에 포함한 항목만.
    """
    if not REALESTATE_API_KEY:
        return []
    try:
        r = requests.get(
            f"{RONE_BASE}/SttsApiTbl.do",
            params={"KEY": REALESTATE_API_KEY, "Type": "json", "pIndex": 1, "pSize": limit},
            timeout=20, headers={"User-Agent": "Mozilla/5.0 (economic-site fetch)"},
        )
        if r.status_code != 200:
            log(f"[R-ONE-cat] SttsApiTbl HTTP {r.status_code}")
            return []
        try:
            data = r.json()
        except ValueError:
            log(f"[R-ONE-cat] JSON 파싱 실패 — 앞 100자: {r.text[:100]}")
            return []
        rows = []
        envelope = data.get("SttsApiTbl") if isinstance(data, dict) else None
        if isinstance(envelope, list):
            for blk in envelope:
                if isinstance(blk, dict) and "row" in blk and isinstance(blk["row"], list):
                    rows = blk["row"]
                    break
        out = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            nm = row.get("STATBL_NM", "") or ""
            sid = row.get("STATBL_ID", "") or ""
            cyc = (row.get("DTACYCLE_CD", "") or "").upper()
            if not sid or name_kw not in nm:
                continue
            if cycle_code and cyc and cyc != cycle_code:
                continue
            out.append((sid, nm))
        if out:
            log(f"[R-ONE-cat] '{name_kw}' 매칭 통계표 {len(out)}건: {[s for s,_ in out][:5]}")
        return out
    except Exception as e:
        log(f"[R-ONE-cat] 카탈로그 조회 예외: {e}")
        return []


def _rone_pick_nationwide(rows):
    """R-ONE 통계표 행 리스트에서 '전국' 분류의 최신값/전월값/시계열을 추출.

    통계표는 지역(CLS_NM/CL_NM)·항목(ITM_NM) 차원으로 여러 행을 반환하므로
    그냥 마지막 행을 쓰면 임의 지역값이 잡힌다. '전국' 행만 필터해 사용하고,
    '전국'이 없으면 전체 행을 시점별로 합쳐 최신값을 고른다.

    Returns: dict(value, prev, chg, period, history) 또는 None.
    """
    if not rows:
        return None
    def _is_nationwide(r):
        for f in ("CLS_NM", "CL_NM", "CLS_FULLNM"):
            v = r.get(f)
            if v and "전국" in str(v):
                return True
        # 분류 필드가 아예 없으면 단일 시리즈로 간주 (전국으로 취급)
        return not any(r.get(f) for f in ("CLS_NM", "CL_NM", "CLS_FULLNM"))
    nationwide = [r for r in rows if _is_nationwide(r)]
    target = nationwide if nationwide else rows
    history = {}
    for r in target:
        p = r.get("WRTTIME_IDTFR_ID")
        v = _parse_num(r.get("DTA_VAL"))
        if p and v is not None:
            history[p] = v
    return _rone_latest(history)


def _rone_latest(history):
    """{시점: 값} → 최신값/전월값/전월비/history. 비면 None."""
    if not history:
        return None
    keys = sorted(history.keys())
    val = history[keys[-1]]
    prev = history[keys[-2]] if len(keys) > 1 else None
    chg = round((val - prev) / prev * 100, 2) if prev else None
    return {"value": round(val, 2), "prev": prev, "chg": chg,
            "period": keys[-1], "history": history}


def _rone_monthly_from_cumulative(picked):
    """연간 누계 시계열(1월부터 다시 쌓임) → 월분. 1월은 그대로, 그 외는 당월 − 전월(전월이 없으면 그 달은 뺀다)."""
    cum = picked["history"]
    monthly = {}
    for p, v in cum.items():
        y, m = int(p[:4]), int(p[4:6])
        if m == 1:
            monthly[p] = v
        elif f"{y}{m - 1:02d}" in cum:
            monthly[p] = v - cum[f"{y}{m - 1:02d}"]
    return _rone_latest(monthly)


def _rone_strict_pick(stats_id, rows, limit):
    """전국 코드로 받은 행을 검사해 통과할 때만 값을 고른다 — 아니면 None(사유는 로그).

    T 표(국토부 주택 공급)는 전국 아래 하위 분류(전국>총계·전국>공공부문>소계·전국>단독>…)가 시점마다 여러 행이라
    시점 키로 덮으면 마지막 행이 잡힌다. 항목(ITM)만 세면 10001 하나라 헛통과한다 → (CLS_ID, ITM_ID) 조합으로 센다.
    잘림(행 수 ≥ limit) — 오래된 순이라 최신 시점이 빠진다 / 전국 행 0 / 시점당 조합 2종 이상 → None.
    """
    nat = [r for r in rows if str(r.get("CLS_FULLNM") or "").startswith("전국")]
    names, per_period, recent = {}, {}, {}
    for r in nat:
        c, p = (r.get("CLS_ID"), r.get("ITM_ID")), r.get("WRTTIME_IDTFR_ID")
        names[c] = f"{r.get('CLS_FULLNM')}/{r.get('ITM_NM')}"
        per_period.setdefault(p, set()).add(c)
        v = _parse_num(r.get("DTA_VAL"))
        if p and v is not None:
            recent.setdefault(c, {})[p] = v
    recent = {c: sorted(s.items())[-3:] for c, s in list(recent.items())[:8]}
    latest = max((p for p in per_period if p), default="")
    head = (f"[R-ONE] {stats_id}: 전국 조합 {len(names)}종 {dict(list(names.items())[:8])} · "
            f"최신 {latest} · 행 {len(rows)}")
    if len(rows) >= limit:
        log(f"{head} — {limit}행에서 잘림(오래된 순이라 최신이 빠진다), 값 안 실음")
        return None
    if not nat:
        log(f"{head} — 전국 행 없음, 값 안 실음")
        return None
    if any(len(s) > 1 for s in per_period.values()):
        log(f"{head} — 시점당 조합 2종 이상, 값 안 실음")
        log(f"[R-ONE] {stats_id}: 조합별 최근 3시점 {recent}")
        return None
    log(f"{head} · 최근 3시점 {recent}")
    return _rone_pick_nationwide(nat)


def _rone_probe_nationwide_cls(stats_id):
    """전국 코드를 모르는 표 — 단일 월 무필터 질의(그 달 전체 행, 1,000 이내)로 「전국」 행 후보만 로그한다(값 안 실음).

    지난달부터 4개월을 거슬러 처음 자료가 있는 달을 쓴다(R-ONE 은 통계누리보다 1개월 늦다).
    """
    now = datetime.now(KST)
    for back in range(1, 5):
        y, m = divmod(now.year * 12 + now.month - 1 - back, 12)
        ym = f"{y}{m + 1:02d}"
        rows = fetch_rone_stats(stats_id, period_type="M", start_prd=ym, end_prd=ym, limit=_RONE_MAX_PSIZE)
        if rows:
            cands = [(r.get("CLS_ID"), r.get("CLS_FULLNM"), r.get("ITM_ID"), r.get("ITM_NM"), r.get("DTA_VAL"))
                     for r in rows if str(r.get("CLS_FULLNM") or "").startswith("전국")]
            log(f"[R-ONE] {stats_id}: 전국 후보 {ym} {len(cands)}건 {cands} (행 {len(rows)})")
            return
    log(f"[R-ONE] {stats_id}: 전국 후보 없음 — 최근 4개월 단일 월 질의가 모두 빈 응답")


def fetch_rone_nationwide_latest(stats_id, limit=600, itm_id=None, strict_item=False, cls_id=None):
    """전국(CLS_ID=500001) 월간 시계열을 받아 최신값/전월비/history 를 추출.

    SttsApiTblData 는 날짜범위를 무시하고 모든 지역을 오래된 순으로 주므로, CLS_ID=500001
    로 전국만 한정해야 최신값을 얻는다. limit 은 전국 단일 지역의 전체 월 수(현재 ~270)를
    덮을 만큼 크게 둔다. CLS_ID 필터가 안 먹는(전국 단일 차원) 통계표는 필터 없이 재시도하고
    _rone_pick_nationwide 가 '전국' 행(또는 분류 없는 단일 시리즈)을 골라낸다.

    itm_id: 한 통계표에 여러 항목(예: 거래현황의 동(호)수/면적)이 있을 때 ITM_ID 로 한정.
            미지정 시 _rone_pick_nationwide 가 단일 항목으로 가정하고 처리.
    cls_id: 전국 분류 코드 — 표마다 다르다(T 표는 5자리, 500001 이 안 먹는다). 주면 첫 질의에 쓴다.
    strict_item: True 면 재시도 없이 cls_id 질의 한 번을 _rone_strict_pick 으로 검사한다(무필터 전체 행은
            잘려서 쓸모없다). cls_id 가 없으면 값 대신 전국 후보 탐침 로그만. 기본 False — 기존 호출자 동작 불변.
    """
    if strict_item:
        if not cls_id:
            _rone_probe_nationwide_cls(stats_id)
            return None
        rows = fetch_rone_stats(stats_id, item_code1=itm_id, item_code2=cls_id, period_type="M", limit=limit)
        return _rone_strict_pick(stats_id, rows or [], limit)
    rows = fetch_rone_stats(stats_id, item_code1=itm_id, item_code2=cls_id or RONE_NATIONWIDE_CLS,
                            period_type="M", limit=limit)
    picked = _rone_pick_nationwide(rows) if rows else None
    if picked:
        return picked
    rows = fetch_rone_stats(stats_id, item_code1=itm_id, period_type="M", limit=limit)
    return _rone_pick_nationwide(rows) if rows else None


def fetch_realestate_kr_ecos_fallback():
    """R-ONE API 실패 시 ECOS 의 부동산 시리즈로 폴백.

    ECOS 901Y014 — KB부동산 주택매매가격지수 (월간, 1986.1=100)
                901Y015 — 주택전세가격지수 (KB)
    KB 데이터는 R-ONE 과 약간 다르지만 시장 동향 파악에 충분히 유의미함.
    R-ONE API 키 미설정 케이스에 사용자 화면이 비지 않도록 폴백.
    """
    if not ECOS_API_KEY:
        return {}
    result = {}
    # 매매 시리즈 — KB 부동산 + BOK 종합 + 한국부동산원 매매지수 (ECOS 게재 시리즈)
    sale_candidates = [
        # 한국부동산원 → ECOS 게재본 (가장 사용자 기대에 부합)
        ("098Y001", "0.1.0.1", "전국 종합주택 매매가격지수 (한국부동산원→BOK)"),
        ("098Y001", "0.2.0.1", "전국 아파트 매매가격지수 (한국부동산원→BOK)"),
        ("099Y001", "0.1.0.1", "전국 종합주택 매매가격지수 (한국부동산원, 신코드)"),
        # KB 부동산 폴백
        ("901Y014", "AAA",     "전국 주택매매가격지수 (KB)"),
        ("901Y014", "AAA000",  "전국 주택매매가격지수 (KB)"),
        ("901Y018", "AAA",     "전국 아파트 매매가격지수 (KB)"),
    ]
    for stat, item, desc in sale_candidates:
        try:
            r = _ecos_latest(stat, item, "M", desc, f"ECOS:{stat}")
            if r:
                # R-ONE 과 같은 변동률(%) 표시를 위해 prev 와 chg 계산
                history = r.get("history", {})
                keys = sorted(history.keys())
                if len(keys) >= 2:
                    prev = history[keys[-2]]
                    cur = history[keys[-1]]
                    r["prev"] = prev
                    r["chg"] = round((cur - prev) / prev * 100, 2) if prev else None
                    r["region"] = "전국"
                result["apt_price_idx_kr"] = r
                log(f"[RE-ECOS-fb] 매매가격 ({stat}/{item}): {r['value']}")
                break
        except Exception as e:
            log(f"[RE-ECOS-fb] {stat}/{item} 오류: {e}")
    jns_candidates = [
        # 한국부동산원 → ECOS 게재본
        ("098Y002", "0.1.0.1", "전국 종합주택 전세가격지수 (한국부동산원→BOK)"),
        ("098Y002", "0.2.0.1", "전국 아파트 전세가격지수 (한국부동산원→BOK)"),
        # KB 폴백
        ("901Y015", "AAA",    "전국 주택전세가격지수 (KB)"),
        ("901Y015", "AAA000", "전국 주택전세가격지수 (KB)"),
        ("901Y019", "AAA",    "전국 아파트 전세가격지수 (KB)"),
    ]
    for stat, item, desc in jns_candidates:
        try:
            r = _ecos_latest(stat, item, "M", desc, f"ECOS:{stat}")
            if r:
                history = r.get("history", {})
                keys = sorted(history.keys())
                if len(keys) >= 2:
                    prev = history[keys[-2]]
                    cur = history[keys[-1]]
                    r["prev"] = prev
                    r["chg"] = round((cur - prev) / prev * 100, 2) if prev else None
                    r["region"] = "전국"
                result["jns_price_idx_kr"] = r
                log(f"[RE-ECOS-fb] 전세가격 ({stat}/{item}): {r['value']}")
                break
        except Exception as e:
            log(f"[RE-ECOS-fb] {stat}/{item} 오류: {e}")
    return result


def fetch_realestate_kr():
    """한국부동산원 R-ONE API로 아파트 가격지수 조회.

    R-ONE은 2가지 엔드포인트 운영:
    1) https://www.reb.or.kr/r-one/openapi/SttsApiTblData.do (신 버전, JSON)
    2) http://openapi.reb.or.kr/.../AptPriceIndex/... (legacy, XML)
    먼저 신 버전 시도 → 실패 시 legacy 시도.
    """
    if not REALESTATE_API_KEY:
        log("[R-ONE] API 키 없음 — 건너뜀")
        return {}
    now = datetime.now(KST)
    result = {}

    # ─── 신 API: 전국주택가격동향조사 (월간) ─────────────
    # STATBL_ID 는 reb.or.kr 공식 통계조회 페이지(easyStatPage/{ID}.do)에서 검증한 값을 우선 사용.
    #   A_2024_00045 = (월) 매매가격지수_아파트,  A_2024_00050 = (월) 전세가격지수_아파트
    # 등록 차수 변경에 대비해 구 후보도 폴백으로 유지하고, 모두 실패하면 통계표 목록(SttsApiTbl)
    # 에서 이름으로 동적 탐색(self-healing)한다. '전국' 분류 행만 골라 최신값/전월비를 계산한다.
    def _rone_index_series(candidates, discover_kw, desc, label):
        """candidates(검증 ID 우선) → 실패 시 카탈로그 탐색. 첫 성공의 파싱 결과를 반환."""
        ids = list(candidates)
        tried = {sid for sid, _ in ids}
        for sid, _ in ids:
            try:
                picked = fetch_rone_nationwide_latest(sid)
                if picked:
                    picked.update({"region": "전국", "desc": desc, "source": f"R-ONE:{sid}"})
                    log(f"[R-ONE-new] {label} ({sid}): {picked['value']} ({picked['period']}) chg={picked['chg']}")
                    return picked
            except Exception as e:
                log(f"[R-ONE-new] {sid} 오류: {e}")
        # 하드코딩 ID 전부 실패 → 통계표 목록에서 이름으로 동적 탐색
        for sid, nm in fetch_rone_table_catalog(discover_kw, "MM"):
            if sid in tried:
                continue
            try:
                picked = fetch_rone_nationwide_latest(sid)
                if picked:
                    picked.update({"region": "전국", "desc": desc, "source": f"R-ONE:{sid}(자동탐색)"})
                    log(f"[R-ONE-cat] {label} 자동탐색 성공 ({sid}={nm}): {picked['value']}")
                    return picked
            except Exception as e:
                log(f"[R-ONE-cat] {sid} 오류: {e}")
        return None

    sale = _rone_index_series(
        candidates=[
            ("A_2024_00045", "(월) 매매가격지수_아파트"),   # 공식 페이지 검증
            ("A_2025_00131", "전국 아파트 매매가격지수"),
            ("A_2024_00026", "전국 아파트 매매가격지수"),
            ("A_2022_00026", "전국 아파트 매매가격지수"),
        ],
        discover_kw="매매가격지수", desc="전국주택가격동향조사 아파트 매매가격지수",
        label="매매가격지수")
    if sale:
        result["apt_price_idx_kr"] = sale

    jns = _rone_index_series(
        candidates=[
            ("A_2024_00019", "(월) 전세가격지수_주택종합"),  # 사용자 지정 — 카탈로그 검증
            ("A_2024_00050", "(월) 전세가격지수_아파트"),    # 폴백
        ],
        discover_kw="전세가격지수_주택종합", desc="전국주택가격동향조사 주택종합 전세가격지수",
        label="전세가격지수(주택종합)")
    if jns:
        result["jns_price_idx_kr"] = jns

    # (삭제 2026-11-04) R-ONE 옛 API(openapi.reb.or.kr) 폴백 — 연결 시간 초과만 12런 이상, 성공 기록 없음.

    # ─── R-ONE 추가 시리즈: 미분양 / 인허가 / 착공 / 준공 (전국 집계) ──
    # 모두 전국(CLS_ID=500001) 으로 한정해 최신값을 추출 (가격지수와 동일 메커니즘).
    # 주: '주택 인허가/준공'(permit/complete)은 국토교통부(MOLIT) 통계라 R-ONE OpenAPI 에
    #     존재하지 않아 항상 빈 응답이었다(프론트의 '주택 인허가' 차트가 비어 보이던 원인).
    #     → 인허가·준공은 제거(2026-10-01 정정: R-ONE 목록에 T 표로 있었다 — 아래 4행). (대체로 넣었던 전월세전환율도 2026-09-30 사용자 결정 D1 로 뺐다 — 묘비.)
    # 2026-09-30 정정: 두 표는 미분양·착공이 아니었다. 실측 표 이름 A_2024_00064 =「(월) 평균전세가격_아파트」(천원),
    # A_2024_00057 =「(월) 준전세가격지수_아파트」(2026.06=100) — 그래서 '미분양 300,828호'·'착공 100.44'로 찍혔다.
    # 옛 키(unsold_kr·start_kr)는 묘비(data_sla.TOMBSTONED)가 preserve 부활을 막는다. 진짜 미분양 표는 아래 목록 탐침이 찾는다.
    # 2026-10-01: 목록 탐침이 찾은 T 표 4건(미분양·착공·인허가·준공)을 새 키로 싣는다. T 표는 분류 코드가 5자리이고
    # 표마다 다르다(같은 50019 가 착공에선 전국>총계, 미분양에선 서울>종로구) — 전국 코드(cls)를 표별로 적는다(키 없이 실측).
    # strict=True — cls 질의 한 번을 조합·잘림·전국 행 검사(_rone_strict_pick)로 거른다. cls 가 None 이면 값 대신
    # 단일 월 무필터 질의로 `[R-ONE] T…: 전국 후보` 로그만(미분양 2007년 이후 전국 코드 미확인).
    # cumulative=True(인허가)는 연간 누계 표라 월분으로 차분한다. R-ONE 은 통계누리보다 1개월 늦다.
    extra_stats = [
        # (key,                   desc,                                              statbl_id,          unit,          strict, cls,     cumulative)
        ("avg_jeonse_price_kr", "전국 아파트 평균 전세가격(천원)",                       "A_2024_00064",     "천원",        False,  None,    False),
        ("semi_jeonse_idx_kr",  "전국 아파트 준전세가격지수(2026.06=100)",              "A_2024_00057",     "2026.06=100", False,  None,    False),
        # 미분양(T237973129847263)은 여기 없다 — 2007년 이후 전국 행이 없어 KOSIS DT_MLTM_2080 이 본선(아래 fetch_kosis_unsold).
        ("housing_start_kr",    "전국 주택 착공실적(호)",                               "T233033129823134", "호",          True,   "50019", False),
        ("housing_permit_kr",   "전국 주택건설 인허가실적(호) (월분, 연간 누계 차분)",     "T235263129553687", "호",          True,   "50023", True),
        ("housing_complete_kr", "전국 주택 준공실적(호)",                               "T237273130004614", "호",          True,   "50019", False),
    ]
    for key, desc, statbl_id, unit, strict, cls, cumulative in extra_stats:
        try:
            # strict 는 한 쪽 최대(1,000)로 받는다 — 전국 코드면 전체 이력이 수백 행이라 안에 들고, 1,000행이 차면 잘림으로 본다.
            picked = fetch_rone_nationwide_latest(statbl_id, limit=_RONE_MAX_PSIZE if strict else 300,
                                                  strict_item=strict, cls_id=cls)
            if picked and cumulative:
                picked = _rone_monthly_from_cumulative(picked)
            if not picked:
                log(f"[R-ONE] {statbl_id} ({key}): 응답 없음/전국행 없음{'/검사 불통과·전국 코드 미확인' if strict else ''} — 건너뜀")
                continue
            picked.update({"region": "전국", "desc": desc, "unit": unit, "source": f"R-ONE:{statbl_id}"})
            result[key] = picked
            log(f"[R-ONE] {key} ({statbl_id}): {picked['value']} ({picked['period']})")
        except Exception as e:
            log(f"[R-ONE] {key} ({statbl_id}) 오류: {e}")

    # ─── 착공·준공·인허가: KOSIS 국토부 표가 R-ONE 보다 1개월 빠르다 — R-ONE 과 대조해 맞을 때만 바꾼다 ──
    for key in _KOSIS_SUPPLY:
        try:
            node = _kosis_supply_node(key, result.get(key))
            if node:
                result[key] = node
        except Exception as e:
            log(f"[KOSIS] {key} 오류(R-ONE 유지): {_scrub_err(e)}")

    # ─── 미분양: KOSIS 국토부 규모별 미분양(DT_MLTM_2080) 전국 총합 — R-ONE 표엔 전국 행이 없다(2026-10-01 탐침) ──
    # rone 묶음(realestate.kr) 안에서 같이 받으므로 일일 런 3회·보존 표식 때만 재조회하는 주기가 그대로 적용된다.
    try:
        unsold = fetch_kosis_unsold()
        if unsold:
            result["unsold_total_kr"] = unsold
            log(f"[KOSIS] unsold_total_kr (DT_MLTM_2080): {unsold['value']} ({unsold['period']})")
        else:
            log("[KOSIS] unsold_total_kr: 응답 없음/키 없음 — 건너뜀")
    except Exception as e:
        log(f"[KOSIS] unsold_total_kr 오류: {_scrub_err(e)}")

    # ─── 표 목록 탐침(일일 런 1회) — 진짜 미분양·착공·인허가·준공 표가 R-ONE 에 있는지 CI 로그로 확인 ──
    # 키가 없으면 목록 함수가 빈 목록을 돌려준다. 값은 싣지 않는다(로그만).
    if os.environ.get("AV_FETCH_FULL", "").strip() in ("1", "true", "yes"):
        try:
            hits = [(sid, nm) for sid, nm in fetch_rone_table_catalog("", None, limit=1000)
                    if re.search("미분양|착공|인허가|준공", nm)]
            log(f"[R-ONE-probe] 이름에 미분양·착공·인허가·준공이 든 표 {len(hits)}건: {hits[:40]}")
        except Exception as e:
            log(f"[R-ONE-probe] 표 목록 오류(무시): {e}")

    # ─── 거래량: (월) 행정구역별 아파트거래현황 (A_2024_00549) ──
    # 전국(CLS_ID=500001) + ITM_ID=100001(동(호)수) 로 한정. 면적(100002) 항목과 섞이지 않게 ITM 필수.
    try:
        trade = fetch_rone_nationwide_latest("A_2024_00549", limit=600, itm_id="100001")
        if trade:
            trade.update({"region": "전국", "desc": "한국부동산원 행정구역별 아파트거래현황 (전국·동(호)수)",
                          "source": "R-ONE:A_2024_00549"})
            result["trade_count_kr_rone"] = trade
            log(f"[R-ONE] trade_count_kr_rone (A_2024_00549): {trade['value']} ({trade['period']})")
        else:
            log("[R-ONE] A_2024_00549 (거래현황): 응답 없음 — 건너뜀")
    except Exception as e:
        log(f"[R-ONE] A_2024_00549 (거래현황) 오류: {e}")

    # ─── 시군구별 매매가격지수 변동률 (드릴다운용 region/region_sub) ──
    try:
        breakdown = fetch_rone_sigungu_breakdown()
        if breakdown:
            if breakdown.get("region_sub"):
                result["region_sub"] = breakdown["region_sub"]
            if breakdown.get("region"):
                result["region"] = breakdown["region"]
            log(f"[R-ONE] 지역 드릴다운: 시도 {len(breakdown.get('region',[]))}개, "
                f"region_sub {len(breakdown.get('region_sub',{}))}개 시도")
    except Exception as e:
        log(f"[R-ONE] 시군구 드릴다운 오류: {e}")

    return result


# 시도 이름(부분 문자열) → 프론트엔드 지역 코드. R-ONE 의 긴 명칭(서울특별시/경기도/
# 강원특별자치도/전북특별자치도/충청북도 …)·짧은 명칭 모두 매칭되도록 접두어로 둔다.
RONE_SIDO_CODE = [
    ("서울", "11"), ("부산", "26"), ("대구", "27"), ("인천", "28"), ("광주", "29"),
    ("대전", "30"), ("울산", "31"), ("세종", "36"), ("경기", "41"),
    ("강원", "42"), ("충청북", "43"), ("충북", "43"), ("충청남", "44"), ("충남", "44"),
    ("전라북", "45"), ("전북", "45"), ("전라남", "46"), ("전남", "46"),
    ("경상북", "47"), ("경북", "47"), ("경상남", "48"), ("경남", "48"), ("제주", "50"),
]


_RONE_SIDO_SUFFIX = ("특별자치시", "특별자치도", "특별시", "광역시", "도")


def _rone_classify_region(full_name, short_name):
    """R-ONE 지역 행을 (시도코드, 시군구표시명) 으로 분류.

    full_name(CLS_FULLNM, 전체 경로 예: '수도권 경기 성남시 분당구') 를 우선 사용한다.
    경로 토큰 중 '시도' 토큰을 찾고, 그 뒤를 시군구명으로 구성한다. ('광주광역시' vs
    '경기 광주시' 같은 동음 충돌은 전체 경로가 있어야 정확히 구분된다.)

    Returns: (sido_code, sub_name) — sub_name 이 '' 이면 시도 자체(=광역) 행.
             분류 불가(전국/수도권/지방권 등)면 (None, None).
    """
    path = (full_name or "").strip()
    # CLS_FULLNM 은 '서울>강북지역' 처럼 '>' 로 잇는다(2026-09-30 실측). 공백만 나누면 한 토큰이 되어
    # 모든 행이 '시도 자체'로 분류됐고 region_sub 가 매 런 0개(시드 폴백)였다.
    tokens = [t for t in re.split(r"[>,\s]+", path) if t]
    if not tokens:
        tokens = [(short_name or "").strip()] if short_name else []
    if not tokens:
        return None, None
    # 광역 집계행 제외
    if len(tokens) == 1 and tokens[0] in ("전국", "수도권", "지방권", "6대광역시", "5대광역시", "9개도", "8개도"):
        return None, None
    sido_idx = None
    sido_code = None
    for i, tok in enumerate(tokens):
        for name, code in RONE_SIDO_CODE:
            # 시도명 그대로이거나 공식 접미사로 끝날 때만 시도로 본다 — 접두어만 보면 '경기>광주시'
            # 의 광주시가 광주광역시로, '전남광주>광주' 의 전남광주가 전남으로 잡힌다.
            if tok == name or (tok.startswith(name) and tok.endswith(_RONE_SIDO_SUFFIX)):
                sido_idx, sido_code = i, code
                break
        if sido_code:
            break
    if sido_code is None:
        return None, None
    sub_tokens = tokens[sido_idx + 1:]
    if not sub_tokens:
        return sido_code, ""
    # 권역(강북지역·경부1권·도심권)은 시군구가 아니다 — 끝에서부터 시·군·구로 끝나는 토큰만
    # 이어 붙인다('경기>경부1권>성남시>분당구' → '성남시 분당구', 시드와 같은 표기).
    tail = []
    for t in reversed(sub_tokens):
        if not t.endswith(("시", "군", "구")):
            break
        tail.insert(0, t)
    if not tail:
        return None, None   # 권역 집계행
    return sido_code, " ".join(tail)


def fetch_rone_sigungu_breakdown():
    """R-ONE 아파트 매매가격지수의 시도·시군구별 '전월비 변동률(%)' 산출.

    경기뿐 아니라 모든 시도의 시군구를 동일하게 처리한다. 최근 몇 달만 받아
    (지역 × 월) 행을 시군구별로 모으고 최신월의 전월비 변동률을 계산한다.
    더미 없음 — 실패/불충분하면 빈 dict 반환(프론트는 내장 시드로 폴백).

    Returns: {"region":[{code,label,val}], "region_sub":{code:{period, subs:[{name,val}]}}}.
    """
    if not REALESTATE_API_KEY:
        return {}
    # 매매가격지수_아파트 통계표 후보 (fetch_realestate_kr 와 동일 우선순위)
    sid_candidates = ["A_2024_00045", "A_2025_00131", "A_2024_00026", "A_2022_00026"]
    now = datetime.now(KST)
    end_prd = now.strftime("%Y%m")
    # 7개월 범위 한 번(6,000행) 대신 한 달씩 받는다 — 범위는 서버가 무시해 6,000행이 전부 2003년대였다.
    # 한 달 = 그 달 전 지역(~240행). 공표가 익월 중순이라 이번 달부터 거슬러 값 있는 두 달을 찾는다.
    months = []
    for back in range(4):
        y, m = now.year, now.month - back
        if m <= 0:
            y, m = y - 1, m + 12
        months.append(f"{y}{m:02d}")
    rows = None
    used_sid = None
    for sid in sid_candidates:
        got = []
        for prd in months:
            try:
                r = fetch_rone_stats(sid, period_type="M", start_prd=prd, end_prd=prd, limit=_RONE_MAX_PSIZE)
            except Exception as e:
                log(f"[R-ONE-시군구] {sid} {prd} 오류: {e}")
                continue
            if r:
                got.append(r if isinstance(r, list) else [r])
                if len(got) == 2:
                    break
        if len(got) == 2 and len(got[0]) > 50:  # 한 달 전 지역이면 수백 행
            rows, used_sid = got[0] + got[1], sid
            break
    if not rows:
        log("[R-ONE-시군구] 지역 행 수집 실패 — region_sub 미생성(시드 폴백)")
        return {}
    # 다음 CI 런이 실제 응답 모양을 알려주도록 표본 3행만 남긴다(키 목록 + 지역명 두 필드).
    log(f"[R-ONE-시군구] {used_sid} 행 키={sorted(rows[0].keys())}")
    for row in rows[:3]:
        log(f"[R-ONE-시군구]   표본 CLS_FULLNM={row.get('CLS_FULLNM')!r} CLS_NM={row.get('CLS_NM')!r} "
            f"시점={row.get('WRTTIME_IDTFR_ID')}")

    # (시도코드, 시군구명) → {period: value}
    region_hist = {}     # 시도 자체: code -> {period: value}
    sub_hist = {}        # code -> { sub_name -> {period: value} }
    for row in rows:
        full = row.get("CLS_FULLNM") or row.get("CLS_NM") or row.get("CL_NM") or ""
        short = row.get("CLS_NM") or row.get("CL_NM") or ""
        period = row.get("WRTTIME_IDTFR_ID")
        val = _parse_num(row.get("DTA_VAL"))
        if not period or val is None:
            continue
        code, sub = _rone_classify_region(full, short)
        if code is None:
            continue
        if not sub:  # 시도(광역) 자체
            region_hist.setdefault(code, {})[period] = val
        else:
            sub_hist.setdefault(code, {}).setdefault(sub, {})[period] = val
    # 구가 있는 시(성남시)는 구 행(성남시 분당구…)과 겹친다 — 시드처럼 구 단위만 남긴다.
    for subs in sub_hist.values():
        for nm in list(subs):
            if any(o.startswith(nm + " ") for o in subs):
                subs.pop(nm)

    def _mom_pct(hist):
        ks = sorted(hist.keys())
        if len(ks) < 2:
            return None, ks[-1] if ks else None
        cur, prev = hist[ks[-1]], hist[ks[-2]]
        if prev in (None, 0):
            return None, ks[-1]
        return round((cur - prev) / prev * 100, 2), ks[-1]

    region = []
    for code, hist in region_hist.items():
        chg, period = _mom_pct(hist)
        if chg is not None:
            region.append({"code": code, "val": chg, "period": period})

    region_sub = {}
    period_label = None
    for code, subs in sub_hist.items():
        items = []
        for sub_name, hist in subs.items():
            chg, period = _mom_pct(hist)
            if chg is None:
                continue
            items.append({"name": sub_name, "val": chg})
            period_label = period_label or period
        if len(items) >= 3:  # 시군구 3개 이상 모인 시도만 채택(부분/오류 데이터 배제)
            region_sub[code] = {
                "period": period_label or end_prd,
                "subs": sorted(items, key=lambda x: x["val"], reverse=True),
                "source": f"R-ONE:{used_sid}",
            }
    if not region_sub:
        log("[R-ONE-시군구] 분류 결과 불충분 — region_sub 미생성(시드 폴백)")
        return {}
    log(f"[R-ONE-시군구] used_sid={used_sid} region={len(region)} region_sub={len(region_sub)}개 시도 "
        f"({sum(len(v['subs']) for v in region_sub.values())}개 시군구)")
    return {"region": region, "region_sub": region_sub}


# ── 시도 17 아파트 매매·전세 지수 시계열(2026-10, 기획 v4 9장 후보 1) ────────────────────────────
# region_sub 는 당월 전월비뿐이라 겹침 차트를 못 그린다 → 시도마다 월간 지수 최근 36개월을
# realestate.kr.regionSeries = {시도코드: {apt:[[YYYYMM, 값]], jns:[[…]], period, source}} 로 싣는다.
# 분류 코드 = R-ONE 표준 지역분류(2026-10-02 무키 탐침: 매매 A_2024_00045·전세 A_2024_00050 모두 CLS_ID 500008~500024
# 가 시도 17, 한 분류 질의 = 2003-11 부터 274행·항목 1개, 광주·전남은 「전남광주>광주」 경로). 날짜 범위는 무시되므로
# 시도 하나 = 한 번 질의로 전체 이력을 받아 끝 36개월만 쓴다. 검사는 _rone_strict_pick 과 같은 갈래 —
# 잘림·그 분류 행 없음·다른 분류 행 섞임·시점당 항목 2종 이상·분류 이름이 다른 시도면 그 칸을 버린다.
# 월 1회: 일일 런이고 전국 매매지수 기간이 직전 시계열보다 새로울 때만 부른다(시도 17 × 2표 = 34콜).
RONE_SIDO_CLS = {"11": 500008, "41": 500009, "28": 500010, "26": 500011, "27": 500012, "29": 500013,
                 "30": 500014, "31": 500015, "36": 500016, "42": 500017, "43": 500018, "44": 500019,
                 "45": 500020, "46": 500021, "47": 500022, "48": 500023, "50": 500024}
# 아파트 매매 · 아파트 전세 — 겹침 차트는 같은 주택 유형끼리 그린다(전국 jns_price_idx_kr 은 주택종합 A_2024_00019).
RONE_REGION_TABLES = {"apt": "A_2024_00045", "jns": "A_2024_00050"}
RONE_REGION_MONTHS = 36
_RONE_HOST = "www.reb.or.kr"


def _rone_class_series(rows, cls_id, code, limit=_RONE_MAX_PSIZE, n=RONE_REGION_MONTHS):
    """한 분류(CLS_ID) 질의 응답 → [[YYYYMM, 값]] 최근 n개월. 검사에 걸리면 None(사유는 로그)."""
    rows = rows or []
    mine = [r for r in rows if str(r.get("CLS_ID")) == str(cls_id)]
    why = None
    if len(rows) >= limit:
        why = f"{limit}행에서 잘림"
    elif not mine or len(mine) < len(rows):
        why = f"분류 {cls_id} 행 {len(mine)}/{len(rows)} — 필터가 안 먹었다"
    elif _rone_classify_region(mine[-1].get("CLS_FULLNM") or "", mine[-1].get("CLS_NM") or "") != (code, ""):
        why = f"분류 이름 {mine[-1].get('CLS_FULLNM')!r} 이 시도 {code} 가 아니다"
    else:
        per = {}
        for r in mine:
            per.setdefault(r.get("WRTTIME_IDTFR_ID"), set()).add(r.get("ITM_ID"))
        if any(len(s) > 1 for s in per.values()):
            why = "시점당 항목 2종 이상"
    if why:
        log(f"[R-ONE-시도] {code}({cls_id}): {why} — 칸 버림")
        return None
    pts = {}
    for r in mine:
        v, p = _parse_num(r.get("DTA_VAL")), str(r.get("WRTTIME_IDTFR_ID") or "")
        if v is not None and re.fullmatch(r"\d{6}", p):
            pts[p] = round(v, 3)
    return [[p, pts[p]] for p in sorted(pts)[-n:]] or None


def fetch_rone_region_series(codes=None):
    """시도(기본 17) × (매매·전세) → {시도코드: {apt, jns, period, source}}. 못 받은 칸은 빠진다. 키 없으면 {}."""
    if not REALESTATE_API_KEY:
        return {}
    out = {}
    for kind, sid in RONE_REGION_TABLES.items():
        ok = 0
        for code, cls in RONE_SIDO_CLS.items():
            if codes is not None and code not in codes:
                continue
            if _RONE_HOST in getattr(requests, "dead", ()):   # 차단된 호스트에 재시도 4회씩 34번 기다리지 않는다
                break
            s = _rone_class_series(fetch_rone_stats(sid, item_code2=str(cls), period_type="M", limit=_RONE_MAX_PSIZE),
                                   cls, code)
            if s:
                out.setdefault(code, {})[kind] = s
                ok += 1
        log(f"[R-ONE-시도] {kind} {sid}: {ok}/{len(codes) if codes is not None else len(RONE_SIDO_CLS)}개 시도")
    for node in out.values():
        node["period"] = max(node[k][-1][0] for k in RONE_REGION_TABLES if k in node)
        node["source"] = "R-ONE:" + "·".join(sid for k, sid in RONE_REGION_TABLES.items() if k in node)
    return dict(sorted(out.items()))


def _rone_region_series_step(prev, re_data, daily):
    """이번 런의 regionSeries. 전국 매매지수 기간(period)보다 뒤처진 시도만, 일일 런에서만 다시 받는다.

    - 다 최신 → 직전 값을 표식(lane·preserved) 없이 잇는다(호출 0).
    - 못 받은 시도(일부든 전부든) → 직전 칸을 표식 없이 둔다. 칸의 날짜(period·마지막 점)가 낡음을 말하고, 다음 일일
      런이 뒤처진 시도만 다시 묻는다. preserved 를 달면 lane 계획이 R-ONE 묶음 전체를 매시 다시 부르는데, 매시 런은 이
      시계열을 다시 묻지 않으니 표식을 지울 길이 없어 다음 일일 런까지 R-ONE 을 헛되이 두드린다(2026-10-02 리뷰 재현).
      R-ONE 자체가 안 닿은 런은 이 함수를 부르지 않고 preserve-deep 이 표식을 단다 — 다음에 R-ONE 이 닿는 런(매시 포함)이
      여기서 표식을 걷는다.
    """
    prs = ((((prev or {}).get("realestate") or {}).get("kr") or {}).get("regionSeries")) or {}
    apt = re_data.get("apt_price_idx_kr") or {}
    period = str(apt.get("period") or "") if str(apt.get("source", "")).startswith("R-ONE") else ""
    lag = [c for c in RONE_SIDO_CLS if not isinstance(prs.get(c), dict) or str(prs[c].get("period") or "") < period]
    marks = ("preserved", "preservedAt", "preserved_reason")
    bare = {c: {k: v for k, v in n.items() if k not in marks} for c, n in prs.items() if isinstance(n, dict)}
    if not (period and daily and lag):
        return bare or None
    new = fetch_rone_region_series(lag)
    log(f"[R-ONE-시도] 시계열 {len(new)}/{len(lag)}개 시도 새로 받음(기준 {period})"
        + ("" if new else " — 직전 칸(낡은 날짜 그대로)을 둔다"))
    out = bare
    for c, n in new.items():
        if all(k in n for k in RONE_REGION_TABLES) or c not in out:   # 한 표만 받은 시도는 직전 칸(두 표)을 둔다
            out[c] = n
    return dict(sorted(out.items())) or None


# ============================================================
# KOSIS API (국가통계포털)
# ============================================================
class _KosisConnectionError(Exception):
    """KOSIS 서버 연결 자체 실패(연결 거부/타임아웃) 신호.

    이 오류가 나면 통계표·항목 후보(최대 10개)를 더 시도해도 같은 서버라 똑같이
    실패한다. 후보 반복을 즉시 중단해 GitHub Actions 가 멈추는(Stuck) 것을 막는 용도.
    """
    pass


def fetch_kosis_series(org_id, table_id, item_id="", period_type="M", start_prd=None, end_prd=None,
                       obj_l1="ALL", obj_l2=None, obj_l3=None):
    """KOSIS API 통계 데이터 조회 (통계표선택 방식 — Param/statisticsParameterData.do).

    종전 주소(statisticsData.do)는 사전등록(userStatsId) 방식이라 orgId/tblId 호출이 공식 가이드와
    안 맞았고 성공 기록이 한 번도 없었다(2026-10-01).
    KOSIS 는 오류도 HTTP 200 + {"err","errMsg"} 로 준다 → 그것도 실패(None)로 센다.
    네트워크 예외를 모두 흡수해 스크립트가 죽지 않게 한다:
      · 연결 실패/타임아웃(ConnectTimeout 등) → 경고 로그 후 _KosisConnectionError 발생
        (호출부가 남은 후보 반복을 즉시 멈추도록 하는 '서버 다운' 신호)
      · 그 외 요청 오류(HTTP 4xx/5xx 등)       → 경고 로그 후 None (다음 후보 시도)
      · JSON 파싱 등 기타 오류                  → 경고 로그 후 None
    """
    if not KOSIS_API_KEY:
        return None
    now = datetime.now(KST)
    if not start_prd:
        start_prd = (now - timedelta(days=365)).strftime("%Y%m")
    if not end_prd:
        end_prd = now.strftime("%Y%m")
    params = {
        "method":      "getList",
        "apiKey":      KOSIS_API_KEY,
        "itmId":       item_id,
        "objL1":       obj_l1,
        "format":      "json",
        "jsonVD":      "Y",
        "prdSe":       period_type,
        "startPrdDe":  start_prd,
        "endPrdDe":    end_prd,
        "orgId":       org_id,
        "tblId":       table_id,
    }
    if obj_l2 is not None:
        params["objL2"] = obj_l2
    if obj_l3 is not None:
        params["objL3"] = obj_l3
    try:
        # timeout=(연결 5초, 응답 10초) — KOSIS 서버 지연 시 무한 대기(Stuck) 방지.
        r = requests.get(KOSIS_PARAM_BASE, params=params, timeout=(5, 10))
        r.raise_for_status()
        data = r.json()
        if isinstance(data, dict) and "err" in data:
            log(f"[KOSIS] {org_id}/{table_id} 오류 {data.get('err')}: {data.get('errMsg')}")
            return None
        return data
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
        log(f"[KOSIS] API 호출 실패 - 기존 데이터 유지 (연결/타임아웃: {_scrub_err(e)})")
        raise _KosisConnectionError(str(e))
    except requests.exceptions.RequestException as e:
        log(f"[KOSIS] API 호출 실패 - 기존 데이터 유지 (요청 오류 {org_id}/{table_id}: {_scrub_err(e)})")
        return None
    except Exception as e:
        log(f"[KOSIS] {org_id}/{table_id} 응답 처리 오류: {_scrub_err(e)}")
        return None


# 미분양 2순위 후보 표(국토교통부 통계누리, orgId 116) — 분류·항목 코드를 아직 몰라 getMeta 로 먼저 본다.
_KOSIS_HOUSING_TABLES = (("116", "DT_MLTM_2080"), ("116", "DT_MLTM_5386"),
                         ("116", "DT_MLTM_5372"), ("116", "DT_MLTM_1946"))


def probe_kosis_housing_meta():
    """미분양·착공·준공·인허가 4표의 분류·항목 코드를 일일 런 로그(`[KOSIS-probe]`)로 남긴다 — 값은 싣지 않는다.

    getMeta type=ITM 이 분류(OBJ_ID=A·B…)와 항목(OBJ_ID=ITEM)을 함께 준다. 코드가 확정되면 그때
    objL1(지역=전국 코드)·itmId 를 적어 넣고 값 수집을 붙인다(탐침 전에 ALL/ALL 로 값을 싣지 않는다).
    실패는 로그만 — 빌드를 깨지 않는다.
    """
    if not KOSIS_API_KEY or os.environ.get("AV_FETCH_FULL", "").strip() not in ("1", "true", "yes"):
        return
    for org_id, tbl_id in _KOSIS_HOUSING_TABLES:
        tag = f"{org_id}/{tbl_id}"
        try:
            r = requests.get(KOSIS_BASE, timeout=(5, 10), params={
                "method": "getMeta", "type": "ITM", "apiKey": KOSIS_API_KEY,
                "orgId": org_id, "tblId": tbl_id, "format": "json", "jsonVD": "Y"})
            r.raise_for_status()
            rows = r.json()
            if not isinstance(rows, list):
                log(f"[KOSIS-probe] {tag} 오류 {(rows or {}).get('err')}: {(rows or {}).get('errMsg')}")
                continue
            groups = {}   # OBJ_ID → [OBJ_NM, [(ITM_ID, ITM_NM) …]]
            for row in rows:
                g = groups.setdefault(row.get("OBJ_ID"), [row.get("OBJ_NM"), []])
                g[1].append((row.get("ITM_ID"), row.get("ITM_NM")))
            parts = [f"{oid}({nm}) {len(its)}종 {its[:8]}" for oid, (nm, its) in groups.items()]
            log(f"[KOSIS-probe] {tag} ITM {len(rows)}행 · " + " / ".join(parts))
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            log(f"[KOSIS-probe] 연결/타임아웃 — 탐침 중단 ({_scrub_err(e)})")
            return
        except Exception as e:
            log(f"[KOSIS-probe] {tag} 오류(무시): {_scrub_err(e)}")


# 미분양 — KOSIS 국토부 「규모별 미분양」(DT_MLTM_2080) 전국 · 부문 총합 · 규모 총합 = 통계누리 「전체 미분양」과 같은 수.
# 코드는 2026-10-01 일일 런 [KOSIS-probe] getMeta 실측. R-ONE 미분양 표(T237973129847263)는 2007년 이후 시도 단위부터라
# 전국 행이 없다(같은 날 탐침: 202607 90행·전국 0) → 미분양만 KOSIS 가 본선이다(착공·준공·인허가는 R-ONE).
_KOSIS_UNSOLD = {"org": "116", "tbl": "DT_MLTM_2080", "itm": "13103792722T1",
                 "obj": ("13102792722A.0001", "13102792722B.0001", "13102792722C.0001")}   # 시도=전국 · 부문=총합 · 규모=총합


# 착공·준공·인허가 — KOSIS 국토부 표. R-ONE T 표는 통계누리보다 1개월 늦다(2026-11-04: R-ONE 8월분, 국토부 9월분 공표).
# 코드는 2026-11-03 일일 런 [KOSIS-probe] getMeta 실측 — 분류가 세 단(A 구분 · B 부문명 · C 시도별)이라 셋 다 못 박아야 한다
# (A 만 주면 KOSIS 가 「오류 20: 필수요청변수값 누락(objL)」, 2026-11-04 실측). 월분인지 연간 누계인지는 메타에 없어,
# 겹치는 달을 R-ONE 과 대조해 맞는 해석일 때만 쓴다(_kosis_supply_node).
_KOSIS_SUPPLY = {   # (표, 항목, (A 총계, B 총계, C 전국))
    "housing_permit_kr":   ("DT_MLTM_1946", "13103871089T1",
                            ("13102871089A.0001", "13102871089B.0001", "13102871089C.0001")),   # 인허가실적
    "housing_start_kr":    ("DT_MLTM_5386", "13103766971T1",
                            ("13102766971A.0001", "13102766971B.0001", "13102766971C.0001")),   # 착공실적
    "housing_complete_kr": ("DT_MLTM_5372", "13103766972T1",
                            ("13102766972A.0001", "13102766972B.0001", "13102766972C.0001")),   # 사용검사(준공)실적
}
KOSIS_SUPPLY_MAX_DEV = 0.03   # 겹치는 달(최근 12) 중앙 상대 차 허용치


def _kosis_history(tbl, itm, objs, months=240, label="", org="116"):
    """KOSIS 표 한 계열 → {YYYYMM: 값} 또는 None. objL1~ 을 한 코드씩 못 박아 시점당 1행이어야 한다 — 같은 시점에
    2행 이상이면 분류가 섞인 것이라 싣지 않는다. 연결 실패·오류 응답 = None(직전 값 보존은 호출부 몫)."""
    if not KOSIS_API_KEY:
        return None
    now = datetime.now(KST)
    objs = list(objs) + [None, None, None]
    try:
        data = fetch_kosis_series(org, tbl, itm, "M", (now - timedelta(days=31 * months)).strftime("%Y%m"),
                                  now.strftime("%Y%m"), obj_l1=objs[0], obj_l2=objs[1], obj_l3=objs[2])
    except _KosisConnectionError:
        return None
    if not isinstance(data, list):
        return None
    history, dup = {}, set()
    for r in data:
        p, v = r.get("PRD_DE"), _parse_num(r.get("DT"))
        if not p or v is None:
            continue
        if p in history:
            dup.add(p)
        history[p] = v
    if dup:
        log(f"[KOSIS] {label or tbl} 같은 시점 다중행 {sorted(dup)[:5]} — 분류 섞임, 건너뜀")
        return None
    return history or None


def _kosis_supply_node(key, rone, fetch=None):
    """KOSIS 국토부 착공·준공·인허가 → R-ONE 노드를 대신할 노드 또는 None(R-ONE 유지).

    R-ONE 과 겹치는 최근 12달(6달 이상)의 중앙 상대 차가 3% 안인 해석(월분 그대로 / 연간 누계 차분)만 쓰고,
    KOSIS 최신 달이 R-ONE 보다 뒤일 때만 바꾼다. R-ONE 이 이번 런에 없으면 대조할 수 없어 바꾸지 않는다.
    과거는 R-ONE 이력 위에 KOSIS 값을 얹는다(두 원천이 3% 안에서 같다는 것을 확인한 뒤에만)."""
    tbl, itm, objs = _KOSIS_SUPPLY[key]
    if not rone or not rone.get("history"):
        return None
    hist = (fetch or _kosis_history)(tbl, itm, objs, 240, key)
    if not hist:
        return None
    ref = rone["history"]
    cum = (_rone_monthly_from_cumulative({"history": hist}) or {}).get("history") or {}
    for mode, h in (("월분", hist), ("연간 누계 차분", cum)):
        common = sorted(p for p in set(h) & set(ref) if ref[p])[-12:]
        if len(common) < 6:
            continue
        devs = sorted(abs(h[p] / ref[p] - 1) for p in common)
        med = devs[len(devs) // 2]
        if med > KOSIS_SUPPLY_MAX_DEV:
            log(f"[KOSIS] {key} {tbl} {mode} 해석: R-ONE 과 중앙 차 {med:.1%} — 이 해석은 안 쓴다")
            continue
        if max(h) <= max(ref):
            log(f"[KOSIS] {key} {tbl} ({mode}) 최신 {max(h)} ≤ R-ONE {max(ref)} — R-ONE 유지")
            return None
        node = _rone_latest({**ref, **h})
        node.update({k: rone[k] for k in ("region", "desc", "unit") if k in rone})
        node["source"] = f"KOSIS:116/{tbl} (+{rone.get('source') or 'R-ONE'} 과거)"
        log(f"[KOSIS] {key} {tbl} ({mode}, R-ONE 과 중앙 차 {med:.1%}): {node['value']} ({node['period']})")
        return node
    return None


def fetch_kosis_unsold(months=240):
    """전국 미분양주택(호) 월간 시계열 → {value, prev, chg, period, history, …} 또는 None.
    months=240 — 표가 2007년부터라 한 번에 전체 이력(≈240행)을 받는다(R-ONE 3표와 같은 길이의 「전체」 차트).

    objL1~3 을 전부 한 코드로 못 박아 응답은 시점당 1행이어야 한다 — 같은 시점에 행이 2개 이상이면 분류가
    섞인 것이므로 값을 싣지 않는다(소매 폴백과 같은 규칙). 연결 실패·오류 응답은 None(직전 값 보존은 호출부 몫)."""
    if not KOSIS_API_KEY:
        return None
    now = datetime.now(KST)
    c, (o1, o2, o3) = _KOSIS_UNSOLD, _KOSIS_UNSOLD["obj"]
    try:
        data = fetch_kosis_series(c["org"], c["tbl"], c["itm"], "M", (now - timedelta(days=31 * months)).strftime("%Y%m"),
                                  now.strftime("%Y%m"), obj_l1=o1, obj_l2=o2, obj_l3=o3)
    except _KosisConnectionError:
        return None
    if not isinstance(data, list):
        return None
    history, dup = {}, set()
    for r in data:
        p, v = r.get("PRD_DE"), _parse_num(r.get("DT"))
        if not p or v is None:
            continue
        if p in history:
            dup.add(p)
        history[p] = v
    if dup:
        log(f"[KOSIS] 미분양 같은 시점 다중행 {sorted(dup)[:5]} — 분류 섞임, 건너뜀")
        return None
    if not history:
        return None
    keys = sorted(history)
    val, prev = history[keys[-1]], (history[keys[-2]] if len(keys) > 1 else None)
    return {"value": round(val, 2), "prev": prev, "chg": round((val - prev) / prev * 100, 2) if prev else None,
            "period": keys[-1], "history": history, "region": "전국", "unit": "호",
            "desc": "전국 미분양주택(호) — 국토교통부 미분양주택현황", "source": f"KOSIS:{c['org']}/{c['tbl']}"}


def fetch_kosis_retail_sales():
    """KOSIS 에서 한국 소매판매액지수 (총지수 + 전년동월비) 조회.

    통계표: DT_1JG2105 (서비스업동향조사: 소매판매액지수)
    조직: 101 (통계청)
    아이템:
      - T2 / T20: 소매판매액지수 (총지수, 불변)
      - T6 / T60: 소매판매액지수 (전년동월비, %)
    KOSIS 사이트에서 보여주는 값과 일치하도록 두 시리즈 모두 반환.
    """
    if not KOSIS_API_KEY:
        return None
    # KOSIS 통계표 ID 후보 — 시도 순서대로
    table_candidates = [
        # (orgId, tblId, label)
        ("101", "DT_1JG2105", "서비스업동향조사: 소매판매액지수"),
        ("101", "DT_1KI2017", "도소매업조사: 소매판매액지수"),
    ]
    # 항목코드 후보 — KOSIS 마다 다름
    # "ALL" 은 뺀다 — objL1=ALL 과 겹치면 같은 시점에 항목·분류가 섞인다.
    item_candidates = ["T2", "T20", "13102803005A", "T03"]
    now = datetime.now(KST)
    end_prd = now.strftime("%Y%m")
    start_prd = (now - timedelta(days=400)).strftime("%Y%m")
    for org_id, tbl_id, label in table_candidates:
        for item_id in item_candidates:
            # 1) 네트워크 호출 — 연결 자체가 죽으면 후보 반복을 멈춘다(Stuck 방지).
            try:
                data = fetch_kosis_series(org_id, tbl_id, item_id, "M", start_prd, end_prd)
            except _KosisConnectionError:
                log("[KOSIS] 서버 연결 실패 — 소매판매액지수 후보 탐색 중단")
                return None
            if not data or not isinstance(data, list):
                continue
            # 2) 응답 파싱 — 이 후보만의 문제이므로 실패해도 다음 후보 계속 시도.
            try:
                # 유효한 데이터 행 필터링
                rows = [r for r in data if r.get("DT") and r.get("PRD_DE")]
                if not rows:
                    continue
                # objL1=ALL 이라 같은 시점에 분류가 여럿 섞일 수 있다 — 시점 키로 덮으면 임의 분류가 잡히므로 건너뛴다.
                if len({r["PRD_DE"] for r in rows}) < len(rows):
                    log(f"[KOSIS] {tbl_id}/{item_id}: 같은 시점 행이 여럿(행 {len(rows)}) — 분류 섞임, 건너뜀")
                    continue
                # 최신 PRD_DE 정렬
                rows.sort(key=lambda r: r.get("PRD_DE", ""))
                latest = rows[-1]
                val = _parse_num(latest.get("DT"))
                if val is None or val == 0:
                    continue
                prev = _parse_num(rows[-2].get("DT")) if len(rows) > 1 else None
                history = {}
                for r in rows[-24:]:  # 최근 24개월
                    p = r.get("PRD_DE")
                    v = _parse_num(r.get("DT"))
                    if p and v is not None:
                        history[p] = v
                log(f"[KOSIS] 소매판매액지수: value={val} period={latest.get('PRD_DE')} "
                    f"src={tbl_id}/{item_id}")
                return {
                    "value":  round(val, 2),
                    "prev":   prev,
                    "period": latest.get("PRD_DE"),
                    "desc":   "한국 소매판매액지수 (KOSIS)",
                    "source": f"KOSIS:{tbl_id}/{item_id}",
                    "history": history,
                }
            except Exception as e:
                log(f"[KOSIS] {tbl_id}/{item_id} 파싱 오류: {e}")
                continue
    log("[KOSIS] 소매판매액지수 모든 후보 실패")
    return None


# ============================================================
# 공공데이터포털 (data.go.kr) 통합 API
# ============================================================
def fetch_data_go_kr(service_path, params=None):
    """공공데이터포털 일반 API 호출 헬퍼.

    service_path 예: '/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev'
    (국토부 아파트 매매 실거래가)
    DATA_GO_KR_API_KEY 가 ServiceKey 파라미터로 자동 추가됨.
    """
    if not DATA_GO_KR_API_KEY:
        return None
    try:
        params = dict(params or {})
        # 공공데이터포털은 ServiceKey 쿼리 파라미터를 사용 (디코딩된 키)
        params["serviceKey"] = DATA_GO_KR_API_KEY
        params.setdefault("_type", "json")
        url = f"{DATA_GO_KR_BASE}{service_path}"
        r = requests.get(url, params=params, timeout=20)
        r.raise_for_status()
        # 일부 API는 XML 응답이므로 JSON 파싱 실패 시 XML 처리
        try:
            return r.json()
        except ValueError:
            return {"_xml_text": r.text}
    except Exception as e:
        log(f"[data.go.kr] {service_path} 오류: {e}")
        return None


def _applyhome_region_bucket(area_nm):
    """청약홈 공급지역명 → 프론트 지역 버킷(seoul/gyeonggi/metro/other)."""
    a = area_nm or ""
    if "서울" in a:
        return "seoul"
    if "경기" in a or "인천" in a:
        return "gyeonggi"
    if any(x in a for x in ("부산", "대구", "대전", "광주", "울산")):
        return "metro"
    return "other"


def _data_go_kr_get(url, params, timeout=20):
    """data.go.kr/odcloud GET — serviceKey 이중 인코딩 버그 회피.

    data.go.kr 인증키가 '인코딩 키'(%2B 등 포함)면 requests 가 % 를 다시 인코딩(%25)해 401 이
    난다. 키에 '%' 가 있으면 쿼리스트링을 직접 만들어 raw 로 붙이고(params 재인코딩 회피),
    아니면 평소대로 params 로 전달한다.
    """
    key = DATA_GO_KR_API_KEY
    if "%" in key:
        from urllib.parse import urlencode
        qs = urlencode({k: v for k, v in params.items()})
        full = f"{url}?serviceKey={key}&{qs}"
        return requests.get(full, timeout=timeout)
    p = dict(params)
    p["serviceKey"] = key
    return requests.get(url, params=p, timeout=timeout)


def fetch_applyhome_subscription(max_items=200):
    """청약홈(한국부동산원) 최근 APT 분양정보 — data.go.kr odcloud API.

    프론트 '청약 경쟁률' 지역 드릴다운(Task 4)용 '최근 분양 단지'를 지역 버킷
    (서울/경기인천/지방광역시/기타)으로 묶는다. 여러 엔드포인트 변형을 시도하고, 각 시도의
    상태/응답 일부를 진단 문자열로 모은다(원격 data.json.diagnostics 에 기록 → 사후 점검).
    Returns: (result_dict_or_{}, diag_str).
    """
    if not DATA_GO_KR_API_KEY:
        return {}, "DATA_GO_KR_API_KEY 미설정"
    since = (datetime.now(KST) - timedelta(days=365)).strftime("%Y-%m-%d")
    # 등록 차수/플랫폼에 따라 경로가 달라질 수 있어 후보를 순차 시도.
    candidates = [
        "https://api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1/getAPTLttotPblancDetail",
        "https://api.odcloud.kr/api/ApplyhomeInfoSvc/v1/getAPTLttotPblancDetail",
        "https://api.odcloud.kr/api/15110480/v1/getAPTLttotPblancDetail",
    ]
    diag = []
    for url in candidates:
        tag = url.split("/api/")[-1].split("/")[0]
        for use_cond in (True, False):  # 날짜 필터가 막히면 필터 없이 재시도
            params = {"page": 1, "perPage": max_items}
            if use_cond:
                params["cond[RCRIT_PBLANC_DE::GTE]"] = since
            try:
                r = _data_go_kr_get(url, params)
            except Exception as e:
                diag.append(f"{tag} ERR {type(e).__name__}:{str(e)[:60]}")
                break
            snippet = (r.text or "")[:140].replace("\n", " ").replace("\r", " ")
            if r.status_code != 200:
                diag.append(f"{tag} HTTP{r.status_code} {snippet}")
                continue  # 다음 변형(필터 제거) 또는 다음 후보 URL 시도
            try:
                data = r.json()
            except Exception:
                diag.append(f"{tag} 200 non-JSON {snippet}")
                continue
            rows = data.get("data") if isinstance(data, dict) else None
            if not rows:
                tc = data.get("totalCount") if isinstance(data, dict) else "?"
                diag.append(f"{tag} 200 no-data tc={tc} {snippet}")
                continue
            rows = sorted(rows, key=lambda it: str(it.get("RCRIT_PBLANC_DE") or ""), reverse=True)
            by = {"seoul": [], "gyeonggi": [], "metro": [], "other": []}
            for it in rows:
                name = it.get("HOUSE_NM") or it.get("BSNS_MBY_NM") or ""
                if not name:
                    continue
                area = it.get("SUBSCRPT_AREA_CODE_NM") or it.get("HSSPLY_ADRES") or ""
                date = (str(it.get("RCRIT_PBLANC_DE") or ""))[:10]
                b = _applyhome_region_bucket(area)
                if len(by[b]) >= 15:
                    continue
                by[b].append({"name": name, "area": area, "date": date, "rate": None})
            total = sum(len(v) for v in by.values())
            if not total:
                diag.append(f"{tag} parsed-0/{len(rows)}rows")
                continue
            diag.append(f"OK {tag} {total}건")
            log(f"[청약홈] {total}건 수집 via {tag}")
            return {
                "byRegion": by,
                "source": "청약홈(한국부동산원, data.go.kr) APT 분양정보",
                "lastFetched": datetime.now(KST).isoformat(),
            }, " | ".join(diag)
    log(f"[청약홈] 수집 실패 — {' | '.join(diag)}")
    return {}, " | ".join(diag)


# ============================================================
# 한국수출입은행 환율·금리 API
# ============================================================
def fetch_exim_exchange(target_date=None):
    """한국수출입은행 일별 환율 정보 (KRW 기준).

    target_date: YYYYMMDD (영업일). 미지정 시 어제 자동.
    Returns: list of dicts [{"cur_unit": "USD", "deal_bas_r": "1340.5", ...}, ...]
    """
    if not EXIM_API_KEY:
        return None
    try:
        if not target_date:
            # 영업일 보정: 주말이면 금요일로
            now = datetime.now(KST) - timedelta(days=1)
            while now.weekday() >= 5:
                now -= timedelta(days=1)
            target_date = now.strftime("%Y%m%d")
        r = requests.get(
            EXIM_BASE,
            params={
                "authkey": EXIM_API_KEY,
                "searchdate": target_date,
                "data": "AP01",  # 환율
            },
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, list) or not data:
            return None
        log(f"[EXIM] {target_date}: {len(data)}개 환율 수신")
        return data
    except Exception as e:
        log(f"[EXIM] 환율 오류: {e}")
        return None


def fetch_exim_lending_rate(target_date=None):
    """한국수출입은행 대출금리 정보."""
    if not EXIM_API_KEY:
        return None
    try:
        if not target_date:
            now = datetime.now(KST) - timedelta(days=1)
            while now.weekday() >= 5:
                now -= timedelta(days=1)
            target_date = now.strftime("%Y%m%d")
        r = requests.get(
            EXIM_BASE.replace("exchangeJSON", "newKoreaeximLending"),
            params={"authkey": EXIM_API_KEY, "data": "EX02", "searchdate": target_date},
            timeout=15,
        )
        if r.status_code != 200:
            return None
        data = r.json()
        return data if isinstance(data, list) else None
    except Exception as e:
        log(f"[EXIM] 대출금리 오류: {e}")
        return None


def fetch_exim_intl_rate():
    """한국수출입은행 국제금리 정보."""
    if not EXIM_API_KEY:
        return None
    try:
        r = requests.get(
            EXIM_BASE.replace("exchangeJSON", "newKoreaeximIntRate"),
            params={"authkey": EXIM_API_KEY, "data": "AP05"},
            timeout=15,
        )
        if r.status_code != 200:
            return None
        data = r.json()
        return data if isinstance(data, list) else None
    except Exception as e:
        log(f"[EXIM] 국제금리 오류: {e}")
        return None


# ============================================================
# 국민연금 자산배분 (NPS) — fund.nps.or.kr 공시
# ============================================================
# ============================================================
# 버크셔 해서웨이 13F 보유 종목 (SEC EDGAR — 무료, 키 불필요)
# ============================================================
BERKSHIRE_CIK = "0001067983"
# SEC EDGAR 는 식별 가능한 User-Agent 를 요구한다 (fair access 정책)
# SEC 공정 접근 규정: User-Agent 에 「이름 + 연락처 메일」이 있어야 한다 — 저장소 주소만 적던 때 data.sec.gov 가
# 1,059런 연속 403 이었다(2026-11-04 확인). 메일은 공개 저장소에 적지 않고 시크릿 SEC_CONTACT 로만 받는다.
SEC_CONTACT = os.environ.get("SEC_CONTACT", "").strip()
SEC_HEADERS = {"User-Agent": f"economic-site-dashboard/1.0 {SEC_CONTACT}".strip(),
               "Accept-Encoding": "gzip, deflate"}
# 13F 인포테이블에는 티커가 없고 CUSIP 만 있어, 주요 종목의 표시용 매핑을 둔다.
# 매핑에 없는 종목은 발행사명만 표시된다 (기능 영향 없음).
BERKSHIRE_CUSIP_TICKERS = {
    "037833100": "AAPL",  "025816109": "AXP",   "060505104": "BAC",  "191216100": "KO",
    "166764100": "CVX",   "674599105": "OXY",   "615369105": "MCO",  "500754106": "KHC",
    "23918K108": "DVA",   "172967424": "C",     "501044101": "KR",   "92343E102": "VRSN",
    "023135106": "AMZN",  "14040H105": "COF",   "H1467J104": "CB",   "02079K305": "GOOGL",
    "874054109": "TMUS",  "718546104": "PM",    "863667101": "STZ",  "25754A201": "DPZ",
}


def fetch_berkshire_13f():
    """버크셔 해서웨이 최신 13F-HR 보유 종목 상위 목록 (SEC EDGAR 공시 기반).

    13F 는 분기 종료 후 45일 이내 공시 — '현재 보유'가 아닌 최신 공시 기준 스냅샷이며
    프런트에 보고 기준일(reportDate)을 함께 표기한다. 실패 시 None (직전 값 보존).
    """
    import xml.etree.ElementTree as ET

    def _get_json(url):
        r = requests.get(url, headers=SEC_HEADERS, timeout=20)
        r.raise_for_status()
        return r.json()

    if "@" not in SEC_CONTACT:
        log("[SEC-13F] SEC_CONTACT(연락처 메일) 미설정 — SEC 가 403 을 주므로 부르지 않는다(직전 값 유지)")
        return None
    try:
        sub = _get_json(f"https://data.sec.gov/submissions/CIK{BERKSHIRE_CIK}.json")
        recent = (sub.get("filings") or {}).get("recent") or {}
        forms = recent.get("form") or []
        idx = next((i for i, f in enumerate(forms) if f in ("13F-HR", "13F-HR/A")), None)
        if idx is None:
            log("[SEC-13F] 13F-HR 공시를 찾지 못함")
            return None
        acc = str(recent["accessionNumber"][idx]).replace("-", "")
        report_date = (recent.get("reportDate") or [""])[idx]
        filed_date = (recent.get("filingDate") or [""])[idx]
        base = f"https://www.sec.gov/Archives/edgar/data/{int(BERKSHIRE_CIK)}/{acc}"

        # 인포테이블 XML 파일명은 공시마다 달라 디렉터리 목록에서 찾는다
        items = ((_get_json(f"{base}/index.json").get("directory") or {}).get("item") or [])
        xml_name = None
        for it in items:
            nm = str(it.get("name") or "")
            if nm.lower().endswith(".xml") and "infotable" in nm.lower().replace("_", "").replace("-", ""):
                xml_name = nm
                break
        if not xml_name:
            # 명명 규칙이 다른 경우: primary_doc 을 제외한 가장 큰 XML = 인포테이블
            cands = [it for it in items
                     if str(it.get("name", "")).lower().endswith(".xml")
                     and "primary" not in str(it.get("name", "")).lower()]
            if cands:
                xml_name = max(cands, key=lambda it: int(it.get("size") or 0))["name"]
        if not xml_name:
            log("[SEC-13F] 인포테이블 XML 을 찾지 못함")
            return None

        r = requests.get(f"{base}/{xml_name}", headers=SEC_HEADERS, timeout=30)
        r.raise_for_status()
        root = ET.fromstring(r.content)

        holds = {}
        for node in root.iter():
            if node.tag.split("}")[-1] != "infoTable":
                continue
            row = {ch.tag.split("}")[-1]: (ch.text or "").strip() for ch in node.iter()}
            cusip = row.get("cusip") or ""
            name = row.get("nameOfIssuer") or cusip or "?"
            key = cusip or name
            cur = holds.setdefault(key, {"name": name, "cusip": cusip, "value": 0.0, "shares": 0.0})
            cur["value"] += _parse_num(row.get("value")) or 0.0     # 동일 종목 복수 행(의결권 구분) 합산
            cur["shares"] += _parse_num(row.get("sshPrnamt")) or 0.0
        if not holds:
            log("[SEC-13F] 인포테이블 파싱 결과 0종목")
            return None

        total = sum(h["value"] for h in holds.values())
        # 2023-01 이후 13F 의 value 는 '달러' 단위(이전엔 천달러). 버크셔 포트폴리오는
        # 수천억 달러 규모이므로 합계가 비정상적으로 작으면 천달러 단위로 보고 환산한다.
        if 0 < total < 5e9:
            total *= 1000
            for h in holds.values():
                h["value"] *= 1000

        ranked = sorted(holds.values(), key=lambda h: -h["value"])[:15]
        holdings = [{
            "name": h["name"],
            "ticker": BERKSHIRE_CUSIP_TICKERS.get(h["cusip"]),
            "cusip": h["cusip"],
            "valueUsd": round(h["value"]),
            "shares": round(h["shares"]),
            "pct": round(h["value"] / total * 100, 2) if total else None,
        } for h in ranked]

        log(f"[SEC-13F] Berkshire: {len(holds)}종목, 총 ${total/1e9:,.0f}B (보고일 {report_date}, 공시일 {filed_date})")
        return {
            "investor": "Berkshire Hathaway",
            "cik": BERKSHIRE_CIK,
            "reportDate": report_date,
            "filedDate": filed_date,
            "totalValueUsd": round(total),
            "holdingsCount": len(holds),
            "holdings": holdings,
            "source": "SEC EDGAR 13F-HR",
        }
    except Exception as e:
        log(f"[SEC-13F] Berkshire 조회 실패: {e}")
        return None


def fetch_nps_allocation():
    """국민연금 자산배분 현황 크롤링.

    출처: https://fund.nps.or.kr/oprtprcn/ivsmprcn/getOHED0016M0.do
    JSON 응답이 있으면 사용, 없으면 HTML 파싱.
    """
    try:
        import re as _re
        # NPS는 EVE 형식 (REST POST + body로 paramset)
        url = "https://fund.nps.or.kr/oprtprcn/ivsmprcn/getOHED0016M0.do"
        r = requests.post(
            url,
            data={"paramset": "{}"},
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept": "text/html,application/json",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": "https://fund.nps.or.kr/",
            },
            timeout=20,
        )
        if r.status_code != 200:
            log(f"[NPS] 자산배분 HTTP {r.status_code}")
            return None
        r.encoding = "utf-8"
        # HTML 안에서 자산비중 추출 (테이블 형식)
        html = r.text
        items = []
        # 형식: <td>국내주식</td>... <td>비중(%)</td><td>14.9</td>
        # ⚠ 라벨 뒤 150자 이내의 첫 퍼센트만 인정. 종전의 re.DOTALL + '.*?' 는 내비게이션
        #   영역의 라벨과 문서 첫 숫자를 짝지어 5개 자산군이 전부 같은 값(합계 176%)이
        #   되는 오염을 만들었다(2026-08 감사).
        for asset_name in ("국내주식", "해외주식", "국내채권", "해외채권", "대체투자"):
            m = _re.search(asset_name + r'[\s\S]{0,150}?([\d.]+)\s*%', html)
            if m:
                pct = _parse_num(m.group(1))
                if pct:
                    items.append({"asset": asset_name, "pct": pct})
        if items:
            # sanity — 전부 동일값이거나 합계가 비정상이면 파싱 오류로 보고 폐기(직전값 보존 경로로)
            vals = [i["pct"] for i in items]
            if len(items) >= 3 and len(set(vals)) == 1:
                log(f"[NPS] 자산배분 파싱 의심(전 자산군 {vals[0]}%) — 폐기")
                return None
            if not (40 <= sum(vals) <= 110):
                log(f"[NPS] 자산배분 합계 {sum(vals):.1f}% 비정상 — 폐기")
                return None
            # as-of 는 페이지의 기준일(예: '2026.05월말 기준')이다 — 수집 시각(now)을 as_of 로
            # 찍으면 신선도 판정이 자기 증명이 된다. 기준일을 못 찾으면 as_of 를 싣지 않는다
            # (data_sla 가 unknown 으로 정직하게 보고).
            out = {"allocation": items, "source": "fund.nps.or.kr",
                   "lastFetched": datetime.now(KST).isoformat()}
            md = _re.search(r'(\d{4})\s*[.\-/년]\s*(\d{1,2})\s*월?\s*말?\s*기준', html)
            if md and 1 <= int(md.group(2)) <= 12:
                out["as_of"] = f"{int(md.group(1)):04d}-{int(md.group(2)):02d}-01"
            log(f"[NPS] 자산배분 {len(items)}개 수집" +
                (f" (기준 {out['as_of']})" if "as_of" in out else " (기준일 미상)"))
            return out
        return None
    except Exception as e:
        log(f"[NPS] 자산배분 크롤링 오류: {e}")
        return None


# ============================================================
# VKOSPI (KOSPI200 변동성 지수)
# ============================================================
def _is_valid_vkospi(v, vix=None):
    """VKOSPI 합리적 범위 체크 — 역사적 범위는 약 9(저변동)~89(2008 금융위기)다.
    KOSPI/KOSPI200 지수가 잘못 들어오면 1000~10000+ 이므로 검출되고,
    스크래핑이 페이지의 엉뚱한 숫자를 집어도 대부분 걸러진다.
    (2026-06: investing.com 스크래핑이 86.55 라는 비정상 값을 통과시켜 카카오 시황에
     'VIX 19.9 / VKOSPI 86.5' 로 나간 사례 — 범위를 5~100 으로 좁히고, 발송 측에도
     VIX 대비 교차 검증 가드를 추가했다.)

    2026-08 재확인: 78.3 / VIX 15.99 = 4.9배라 한때 오염값으로 의심했으나, KOSPI 일별
    종가로 실현변동성을 직접 계산하니 20일 100.4% / 60일 80.6% 였다(최근 일간 수익률에
    -10.8%, +17.9% 가 있다). 같은 계산에서 S&P500 은 13.3% 로 VIX 15.99 와 정합한다.
    즉 VKOSPI 78~82 는 **정상값**이고, VIX 대비 배수를 좁히면 진짜 값을 죽인다.
    아래 교차검증(비율 상한 9.0)이 이미 그 교훈으로 넓혀진 것이니 좁히지 말 것.

    vix 인자는 호출부 호환을 위해 받되 범위 판정에는 쓰지 않는다.
    """
    return v is not None and 5 < v < 100


def _stooq_history(symbol, validator=None, max_points=520):
    """Stooq CSV 에서 시계열 데이터 수집. validator(close)->bool 로 합리적 범위 검증.
    Returns: {"YYYY-MM-DD": close, ...} 형태의 dict (최대 max_points 일).
    """
    try:
        r = requests.get(
            f"https://stooq.com/q/d/l/?s={symbol}&i=d&o=1110000",
            timeout=15,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        if r.status_code != 200 or not r.text:
            return {}
        history = {}
        lines = [l for l in r.text.strip().split("\n") if l and not l.startswith("Date")]
        for ln in lines[-max_points:]:
            parts = ln.split(",")
            if len(parts) < 5:
                continue
            dt = parts[0].strip()
            try:
                close = float(parts[4])
            except (ValueError, TypeError):
                continue
            if validator and not validator(close):
                continue
            history[dt] = round(close, 4)
        return history
    except Exception as e:
        log(f"[STOOQ] {symbol} 오류: {e}")
        return {}


def _naver_chart_history(symbol, validator=None, days_back=730):
    """네이버 금융 모바일 차트 API 에서 시계열 데이터 수집.

    엔드포인트: https://m.stock.naver.com/front-api/external/chart/domestic/info
                ?symbol=SYMBOL&requestType=1&startTime=YYYYMMDD&endTime=YYYYMMDD&timeframe=day

    응답: JSON-in-XML 형태 (HTML escaped JSON string) — 정규식으로 파싱.
    symbol 예: VKOSPI, KOSPI, KOSDAQ
    Returns: {"YYYY-MM-DD": close, ...}
    """
    try:
        end_dt = datetime.now(KST)
        start_dt = end_dt - timedelta(days=days_back)
        url = (
            "https://m.stock.naver.com/front-api/external/chart/domestic/info"
            f"?symbol={symbol}"
            "&requestType=1"
            f"&startTime={start_dt.strftime('%Y%m%d')}"
            f"&endTime={end_dt.strftime('%Y%m%d')}"
            "&timeframe=day"
        )
        sess = _naver_session()
        r = sess.get(url, timeout=20)
        if r.status_code != 200:
            log(f"[NaverChart] {symbol} HTTP {r.status_code}")
            return {}
        text = r.text
        # 응답: '...|YYYYMMDD|open|high|low|close|volume|foreign_ratio|...' 형태 또는
        # 'CHARTDATA={...}' / JSON 배열. 다중 포맷 처리.
        import re as _re
        history = {}
        # 패턴 A: '[YYYYMMDD, open, high, low, close, volume]' (배열 in 응답)
        for m in _re.finditer(r'\[\s*"?(\d{8})"?\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)', text):
            dt = m.group(1)
            try:
                close = float(m.group(5))
            except (ValueError, TypeError):
                continue
            if validator and not validator(close):
                continue
            iso = f"{dt[:4]}-{dt[4:6]}-{dt[6:8]}"
            history[iso] = round(close, 4)
        # 패턴 B: 'YYYYMMDD|open|high|low|close|...' (pipe-separated)
        if not history:
            for m in _re.finditer(r'(\d{8})\|[\d.]+\|[\d.]+\|[\d.]+\|([\d.]+)\|', text):
                dt = m.group(1)
                try:
                    close = float(m.group(2))
                except (ValueError, TypeError):
                    continue
                if validator and not validator(close):
                    continue
                iso = f"{dt[:4]}-{dt[4:6]}-{dt[6:8]}"
                history[iso] = round(close, 4)
        return history
    except Exception as e:
        log(f"[NaverChart] {symbol} 오류: {e}")
        return {}


def _vkospi_first(rows):
    """지수 행을 「코스피 200 변동성지수」가 맨 앞에 오게 — 변동성을 이름에 단 전략 지수가 함께 있고, 행 차례는 원천마다 다르다."""
    return sorted(rows or [], key=lambda r: re.sub(r"\s+", "", str(r.get("IDX_NM") or "")) not in ("코스피200변동성지수", "VKOSPI"))


def _vkospi_row_value(rows):
    """KRX 지수 표 행들 → VKOSPI 종가(범위 검사 통과분) 또는 None. fetch_vkospi 의 행 고르기와 같은 규칙."""
    for row in _vkospi_first(rows):
        nm = (row.get("IDX_NM") or "").strip()
        if "변동성" in nm or "VKOSPI" in nm.upper() or "V-KOSPI" in nm.upper():
            val = _parse_num(row.get("CLSPRC_IDX"))
            return round(val, 4) if _is_valid_vkospi(val) else None
    return None


VKOSPI_BACKFILL_PER_RUN = 40


def _vkospi_backfill(hist, today=None, budget=VKOSPI_BACKFILL_PER_RUN, fetch=None):
    """VKOSPI 일별 과거를 KRX /idx/drvprod_dd_trd 날짜별 조회로 거꾸로 채운다 → {YYYY-MM-DD: 값}(새로 받은 날만).

    자가축적이 2026-05 말에 시작해 1년 차트가 반년치였다. 일일 런에서만 부르고 런당 budget 날(평일, 이미 있는 날 제외),
    최근 1년에 235거래일 이상이면 부르지 않는다(그 뒤엔 휴장일만 남아 헛호출이 된다). 401(이용신청 미승인)이면 바로 멈춘다.
    """
    fetch = fetch or fetch_krx
    if fetch is fetch_krx and not _kr_daily_ready():
        return {}
    today = today or datetime.now(KST).date()
    floor = today - timedelta(days=365)
    if sum(1 for k in hist or {} if str(k) >= floor.isoformat()) >= 235:
        return {}
    got, calls, miss, d = {}, 0, 0, today - timedelta(days=1)
    while d >= floor and calls < budget:
        iso = d.isoformat()
        if d.weekday() < 5 and iso not in (hist or {}):
            v = None
            for ep in ("/idx/drvprod_dd_trd", "/idx/kospi_dd_trd"):   # fetch_vkospi 와 같은 차례 — 파생상품지수 표 먼저
                if _kr_table_dead(ep):
                    continue
                calls += 1
                rows = fetch(ep, d.strftime("%Y%m%d"))
                v = _vkospi_row_value(rows)
                if v is not None or not rows:          # 값을 찾았거나 휴장(빈 응답) — 다른 표도 같은 날은 빈다
                    break
            if v is not None:
                got[iso], miss = v, 0
            else:
                miss += 1
            # 두 표 모두 거부(401)거나 평일 8일 연속 못 받으면 멈춘다 — 헛호출로 일일 런을 늘이지 않게
            if miss >= 8 or all(_kr_table_dead(ep) for ep in ("/idx/drvprod_dd_trd", "/idx/kospi_dd_trd")):
                break
        d -= timedelta(days=1)
    if calls:
        log(f"[VKOSPI] KRX 과거 채우기 {calls}일 조회 → {len(got)}일 받음")
    return got


def _vkospi_asof(src_date=None):
    """VKOSPI 기준일 — 원천이 준 날짜가 있으면 그것, 없으면 한국 증시의 최근 거래일(_kr_session_date: 휴장일 ·
    개장 전이면 직전 거래일). 네이버 페이지 · investing.com · yfinance 폴백이 수집일을 적던 동안 토요일 런에
    12-11(금) 종가가 「2026-12-12」로 찍혔다(2026-12-12 감사)."""
    return src_date or _kr_session_date()


def fetch_vkospi():
    """KSVKOSPI (KOSPI 200 변동성지수, 한국거래소 공식) 조회 — 범위(5~100) 검증.

    KRX/네이버 정식 심볼 코드는 KSVKOSPI (V-KOSPI 200 정식 명칭).
    사용자가 네이버에서 보는 시세 페이지(finance.naver.com/sise/sise_index.naver?code=KSVKOSPI)
    와 동일한 값을 우선 가져온다.

    1차: Naver 모바일 차트 API (KSVKOSPI) — 시계열 + 최신값
    2차: KRX OpenAPI /idx/kospi_dd_trd 에서 '변동성지수' 검색
    3차: 네이버 증권 KSVKOSPI 페이지 스크래핑
    4차: yfinance '^VKOSPI' (Yahoo 가 KOSPI 와 혼동하는 케이스 검증)
    Returns: {"value": float, "change": float, "as_of": "YYYY-MM-DD", "history": {...}} or None
    """
    # History 다중 소스 시도 (KSVKOSPI 정식 심볼 우선, VKOSPI 폴백)
    history = _naver_chart_history("KSVKOSPI", validator=_is_valid_vkospi, days_back=730)
    if history:
        log(f"[KSVKOSPI] Naver 차트 시계열: {len(history)}점 수집")
    else:
        # 구 심볼 VKOSPI 도 시도
        history = _naver_chart_history("VKOSPI", validator=_is_valid_vkospi, days_back=730)
        if history:
            log(f"[KSVKOSPI] Naver 차트 (구 심볼) 시계열: {len(history)}점")
    if not history:
        history = _stooq_history("%5Evkospi.kr", validator=_is_valid_vkospi)
        if history:
            log(f"[KSVKOSPI] Stooq 시계열: {len(history)}점 수집")
    # yfinance 시계열 보강 (Naver/Stooq 가 적은 경우)
    if len(history) < 30:
        try:
            yf_hist = fetch_yf_history("^VKOSPI", period="2y", interval="1d")
            if yf_hist:
                added = 0
                for row in yf_hist:
                    if _is_valid_vkospi(row.get("close")):
                        history[row["date"]] = round(row["close"], 4)
                        added += 1
                if added:
                    log(f"[KSVKOSPI] yfinance 시계열 추가: {added}점")
        except Exception as e:
            log(f"[KSVKOSPI] yfinance 시계열 오류: {e}")

    def _attach_history(result):
        if result and history:
            result["history"] = history
        return result

    # 1차: KRX 공식 — VKOSPI 는 '파생상품지수' 계열이라 drvprod 를 먼저 뒤진다.
    # (기존엔 /idx/kospi_dd_trd 만 조회했는데, KOSPI 시리즈 응답에는 변동성지수 row 가
    #  없을 수 있어 키가 등록돼 있어도 못 찾는 구조였다. 두 엔드포인트를 순회한다.)
    if _kr_daily_ready():
        for _ep in ("/idx/drvprod_dd_trd", "/idx/kospi_dd_trd"):
            rows, basd = fetch_krx_latest(_ep)
            for row in _vkospi_first(rows):
                nm = (row.get("IDX_NM") or "").strip()
                if "변동성" in nm or "VKOSPI" in nm.upper() or "V-KOSPI" in nm.upper():
                    val = _parse_num(row.get("CLSPRC_IDX"))
                    chg = _parse_num(row.get("FLUC_RT"))
                    if _is_valid_vkospi(val):
                        # fetch_krx_latest 의 basd 는 'YYYY-MM-DD' 라 종전 8자리 판정이 늘 빗나가 오늘 날짜가 찍혔다
                        iso = _krx_asof(rows, basd)
                        log(f"[KSVKOSPI] KRX {_ep}: {nm} = {val} ({chg}%)")
                        return _attach_history({"value": round(val, 2), "change": round(chg or 0.0, 2), "as_of": iso, "source": _kr_src(_ep, basd), "symbol": "KSVKOSPI"})
                    elif val:
                        log(f"[KSVKOSPI] KRX {_ep} {nm} = {val} → 범위 벗어남, 무시")
    # 2차: 네이버 증권 KSVKOSPI 페이지 스크래핑
    sess = _naver_session()
    for code in ("KSVKOSPI", "VKOSPI"):
        try:
            r = sess.get(f"https://finance.naver.com/sise/sise_index.naver?code={code}", timeout=15)
            if r.status_code != 200:
                continue
            r.encoding = "euc-kr"
            import re as _re
            html = r.text
            m_price = _re.search(r'<em id="now_value">([\d.,]+)</em>', html)
            m_chg = _re.search(r'<em id="change_value_and_rate">.*?([+\-]?[\d.]+)%', html, _re.DOTALL)
            if m_price:
                v = _parse_num(m_price.group(1))
                chg = _parse_num(m_chg.group(1)) if m_chg else 0.0
                if _is_valid_vkospi(v):
                    log(f"[KSVKOSPI] Naver ({code}): {v} ({chg}%)")
                    return _attach_history({"value": round(v, 2), "change": round(chg or 0.0, 2),
                            "as_of": _vkospi_asof(),
                            "source": f"Naver Finance ({code})", "symbol": "KSVKOSPI"})
        except Exception as e:
            log(f"[KSVKOSPI] Naver {code} 폴백 오류: {e}")
    # 3차: investing.com KOSPI Volatility 페이지 — 사용자가 직접 보는 페이지와 동일 값
    #      https://kr.investing.com/indices/kospi-volatility (= https://www.investing.com/indices/kospi-volatility)
    try:
        import re as _re
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "ko,en;q=0.8",
        }
        for url in (("https://kr.investing.com/indices/kospi-volatility",) if _is_daily_run() else ()):   # 영문판은 늘 403 — 뺐다(2026-11-04). 한국판도 늘 403 이라 일일 런에서만
            try:
                r = requests.get(url, headers=headers, timeout=15)
                if r.status_code != 200 or not r.text:
                    continue
                html = r.text
                # 다중 패턴 — investing.com 페이지 구조가 자주 바뀌므로 여러 패턴 시도.
                m = _re.search(r'data-test="instrument-price-last"[^>]*>([0-9,.]+)<', html)
                if not m:
                    m = _re.search(r'id="last_last"[^>]*>([0-9,.]+)<', html)
                if not m:
                    m = _re.search(r'pid-\d+-last[^>]*>([0-9,.]+)<', html)
                # 주의: 과거에 쓰던 r'"last"\s*:' 패턴은 페이지에 내장된 '다른 종목' JSON 의
                # last 값(예: 유가 86.55)까지 집어 잘못된 VKOSPI 가 저장되는 원인이라 제거했다.
                # 위 패턴들은 모두 '이 페이지의 표시 시세' DOM 요소에만 매칭된다.
                if m:
                    v = _parse_num(m.group(1).replace(",", ""))
                    if _is_valid_vkospi(v):
                        # 변화율도 시도
                        chg = 0.0
                        mc = _re.search(r'data-test="instrument-price-change-percent"[^>]*>\(?([+\-]?[0-9.,]+)\s*%', html) \
                             or _re.search(r'"changePercent"\s*:\s*"?([+\-]?[0-9.,]+)', html) \
                             or _re.search(r'pid-\d+-pcp[^>]*>\(?([+\-]?[0-9.,]+)\s*%', html)
                        if mc:
                            chg = _parse_num(mc.group(1).replace(",", "")) or 0.0
                        log(f"[KSVKOSPI] investing.com: {v} ({chg}%)")
                        return _attach_history({
                            "value": round(v, 2), "change": round(chg, 2),
                            "as_of": _vkospi_asof(),
                            "source": "investing.com KOSPI Volatility",
                            "symbol": "KSVKOSPI",
                        })
            except Exception as e:
                log(f"[KSVKOSPI] investing.com 시도 오류 ({url}): {e}")
    except Exception as e:
        log(f"[KSVKOSPI] investing.com 폴백 오류: {e}")
    # 4차: yfinance — 범위 검증으로 KOSPI 잘못 매핑 검출
    try:
        q = fetch_yf("^VKOSPI")
        if q and _is_valid_vkospi(q.get("price")):
            log(f"[KSVKOSPI] yfinance: {q['price']} ({q['change']}%)")
            return _attach_history({"value": q["price"], "change": q["change"], "as_of": _vkospi_asof(q.get("as_of")), "source": "yfinance", "symbol": "KSVKOSPI"})
        elif q and q.get("price"):
            log(f"[KSVKOSPI] yfinance {q['price']} → 범위 벗어남 (KOSPI 오매핑 가능성), 무시")
    except Exception as e:
        log(f"[KSVKOSPI] yfinance 폴백 오류: {e}")
    # 5차: Stooq 만으로 현재값 추출
    if history:
        dates = sorted(history.keys())
        latest = history[dates[-1]]
        prev = history[dates[-2]] if len(dates) > 1 else None
        chg = round((latest - prev) / prev * 100, 2) if prev else 0.0
        log(f"[KSVKOSPI] Stooq fallback: {latest} ({chg}%)")
        return {"value": latest, "change": chg, "as_of": dates[-1], "source": "Stooq ^vkospi.kr", "symbol": "KSVKOSPI", "history": history}
    log("[KSVKOSPI] 데이터 수집 실패")
    return None


def fetch_move_index():
    """ICE BofA MOVE Index (미국채 옵션 내재변동성).
    yfinance 시계열 + Stooq 보강.
    """
    move_validator = lambda v: 10 < v < 500
    # 1차: yfinance history (가장 안정적)
    history = {}
    try:
        yf_hist = fetch_yf_history("^MOVE", period="2y", interval="1d")
        if yf_hist:
            for row in yf_hist:
                if move_validator(row.get("close") or 0):
                    history[row["date"]] = round(row["close"], 4)
            if history:
                log(f"[MOVE] yfinance 시계열: {len(history)}점 수집")
    except Exception as e:
        log(f"[MOVE] yfinance 시계열 오류: {e}")
    # 2차: Stooq 보강
    if len(history) < 30:
        stooq = _stooq_history("%5Emove", validator=move_validator)
        if stooq:
            history.update(stooq)
            log(f"[MOVE] Stooq 시계열 추가: {len(stooq)}점 (총 {len(history)}점)")

    # 현재값 수집
    try:
        q = fetch_yf("^MOVE")
        if q and q.get("price"):
            log(f"[MOVE] yfinance: {q['price']}")
            # as_of = 마지막 일봉 날짜(미국 거래일). 수집일을 적으면 미국 장이 안 열린 월요일 아침(KST)에도 그날로 찍혔다
            # (2026-10-12 점검: 10-09 금 종가가 10-12). 일봉이 없으면 날짜를 모른다(지어내지 않는다).
            result = {"value": q["price"], "change": q["change"],
                    "as_of": max(history) if history else None,
                    "source": "yfinance ^MOVE"}
            if history:
                result["history"] = history
            return result
    except Exception as e:
        log(f"[MOVE] yfinance 오류: {e}")
    # yfinance 현재값 실패 시 history 의 마지막 값 사용
    if history:
        dates = sorted(history.keys())
        latest = history[dates[-1]]
        prev = history[dates[-2]] if len(dates) > 1 else None
        chg = round((latest - prev) / prev * 100, 2) if prev else 0.0
        log(f"[MOVE] history fallback: {latest} ({chg}%)")
        return {"value": latest, "change": chg, "as_of": dates[-1],
                "source": "yfinance ^MOVE (시계열)", "history": history}
    return None


def fetch_cnn_fear_greed():
    """CNN Money 공식 Fear & Greed Index 조회.
    공개 JSON 엔드포인트:
      https://production.dataviz.cnn.io/index/fearandgreed/graphdata
    응답: {"fear_and_greed": {"score": ..., "rating": ..., "previous_close": ...},
           "fear_and_greed_historical": {"data": [{"x": ms, "y": score, "rating": ...}, ...]}}
    Returns: {"value": int, "prev": int|None, "rating": str, "as_of": "YYYY-MM-DD",
              "history": {"YYYY-MM-DD": score}, "source": "CNN Fear & Greed Index"} or None.
    """
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
            "Accept": "application/json",
            "Origin": "https://www.cnn.com",
            "Referer": "https://www.cnn.com/markets/fear-and-greed",
        }
        r = requests.get(
            "https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
            headers=headers, timeout=15,
        )
        if r.status_code != 200 or not r.text:
            log(f"[FNG] HTTP {r.status_code}")
            return None
        j = r.json()
        fg = (j or {}).get("fear_and_greed") or {}
        score = fg.get("score")
        if not isinstance(score, (int, float)) or not (0 <= score <= 100):
            log(f"[FNG] 점수 범위 이상: {score}")
            return None
        prev = fg.get("previous_close")
        rating = fg.get("rating")
        history = {}
        for row in (j.get("fear_and_greed_historical") or {}).get("data", []):
            x = row.get("x"); y = row.get("y")
            if isinstance(y, (int, float)) and 0 <= y <= 100 and isinstance(x, (int, float)):
                try:
                    dt = datetime.fromtimestamp(x/1000, tz=KST).strftime("%Y-%m-%d")
                    history[dt] = round(float(y), 2)
                except Exception:
                    pass
        log(f"[FNG] score={round(score,1)} prev={prev} rating={rating} hist={len(history)}점")
        return {
            "value": round(float(score), 1),
            "prev":  round(float(prev), 1) if isinstance(prev, (int, float)) else None,
            "rating": rating,
            "as_of": datetime.now(KST).strftime("%Y-%m-%d"),
            "history": history,
            "source": "CNN Fear & Greed Index",
        }
    except Exception as e:
        log(f"[FNG] 오류: {e}")
        return None


# ============================================================
# 환율 (open.er-api.com + yfinance 보강)
# ============================================================
def _put_base(node, q):
    """등락률의 근거(기준가 base · 기준일 baseDate)를 값과 함께 싣는다. q 가 없거나 값이 다른 원천이면 옛 근거를 지운다."""
    for k in ("base", "baseDate"):
        if q and q.get(k) is not None:
            node[k] = q[k]
        else:
            node.pop(k, None)


def _fx_cross(fxd, eurkrw_q=None, jpykrw_q=None):
    """교차 환율(EURKRW · JPYKRW)의 값과 원천 시각(srcAt)을 함께 맞춘다(점검 판 3 6단계, 풀 런 · 경량 런 공통).
    EURKRW 는 야후 EURKRW=X 라이브가 있고 교차값과 5% 안이면 그 값 · 시각 — 유로·달러 다리가 er-api 일 1회라
    교차값은 최대 하루 늦다. 아니면 USDKRW × EURUSD, JPYKRW = USDKRW ÷ USDJPY 이고 시각은 두 다리 중 옛 쪽
    (값은 늦은 다리만큼만 새롭다). 다리 시각을 모르면 시각을 싣지 않는다.
    JPYKRW 등락률은 야후 JPYKRW=X(기준 = 앞 평일 15:30)가 교차값과 5% 안이면 그것, 아니면 비운다 — 다리 등락률의 차로 두면
    두 다리의 마지막 봉 세션이 어긋날 때(원·달러만 토요일 봉) 방향이 뒤집혔다(2026-12-11: −0.17 − 0.29 = −0.46%, 실제 +0.37%).
    값은 교차값 그대로(fetch_yf 는 소수 2자리라 엔·원 값에는 거칠다)."""
    import market_dates

    def _leg_at(*keys):
        ts = [(fxd.get(k) or {}).get("srcAt") for k in keys]
        if not all(market_dates.parse_ts(t) for t in ts):
            return None
        return min(ts, key=market_dates.parse_ts)

    def _put(node, rate, at):
        node["rate"] = rate
        if at:
            node["srcAt"] = at
        else:
            node.pop("srcAt", None)

    usdkrw = (fxd.get("USDKRW") or {}).get("rate")
    eurusd = (fxd.get("EURUSD") or {}).get("rate")
    usdjpy = (fxd.get("USDJPY") or {}).get("rate")
    if usdkrw and eurusd and isinstance(fxd.get("EURKRW"), dict):
        cross = round(usdkrw * eurusd, 2)
        q = eurkrw_q or {}
        try:
            live = bool(q.get("price")) and abs(float(q["price"]) / cross - 1) < 0.05
        except (TypeError, ValueError, ZeroDivisionError):
            live = False
        if live:
            _put(fxd["EURKRW"], round(float(q["price"]), 2), q.get("srcAt"))
            fxd["EURKRW"]["change"] = q.get("change")
            _put_base(fxd["EURKRW"], q)
        else:
            _put(fxd["EURKRW"], cross, _leg_at("USDKRW", "EURUSD"))
            fxd["EURKRW"]["change"] = None                # 교차값에는 확인한 기준가가 없다
            _put_base(fxd["EURKRW"], None)
    if usdkrw and usdjpy and isinstance(fxd.get("JPYKRW"), dict):
        cross = round(usdkrw / usdjpy, 4)
        _put(fxd["JPYKRW"], cross, _leg_at("USDKRW", "USDJPY"))
        q = jpykrw_q or {}
        try:
            same = bool(q.get("price")) and abs(float(q["price"]) / cross - 1) < 0.05
        except (TypeError, ValueError, ZeroDivisionError):
            same = False
        fxd["JPYKRW"]["change"] = q.get("change") if same else None   # 값은 교차값이라 기준가(base)는 싣지 않는다


_ERAPI_AT = [None]   # er-api 가 값을 매긴 시각(time_last_update_unix → KST ISO) — 일 1회 갱신이라 이 값으로 지은 잎의 원천 시각


def fetch_fx_spot():
    try:
        r = requests.get("https://open.er-api.com/v6/latest/USD", timeout=15)
        r.raise_for_status()
        data = r.json()
        if data.get("result") != "success":
            return None
        try:
            _ERAPI_AT[0] = datetime.fromtimestamp(int(data["time_last_update_unix"]), tz=timezone.utc).astimezone(KST).isoformat(timespec="seconds")
        except (KeyError, TypeError, ValueError):
            _ERAPI_AT[0] = None
        rates = data["rates"]
        krw = rates["KRW"]
        eur = rates["EUR"]
        jpy = rates["JPY"]
        return {
            "USDKRW": round(krw, 2),
            "EURKRW": round(krw / eur, 2),
            "JPYKRW": round(krw / jpy, 4),
            "EURUSD": round(1.0 / eur, 4),
            "USDJPY": round(jpy, 2),
        }
    except Exception as e:
        log(f"[FX] open.er-api 오류: {e}")
        return None


# ============================================================
# 한국투자증권 KIS Developers API
# ============================================================
# 토큰은 24h 유효 — 메모리 + 파일 캐시(GHA cache) 로 매시간 재발급 방지.
# 잦은 발급 시 한투에서 카카오톡 알람을 보내고 이용 제한이 걸릴 수 있어 1일 1회로 제한한다.
_KIS_TOKEN_CACHE = {"token": None, "expires_at": 0}


def _kis_key_hash():
    """키가 바뀌었는지만 알아보는 표시 — 키의 글자는 파일에 남기지 않는다."""
    return hashlib.sha256(KIS_APP_KEY.encode()).hexdigest()[:16] if KIS_APP_KEY else ""


def _load_kis_token_from_file():
    """디스크에 저장된 KIS 토큰을 로드 (같은 컴퓨터의 다음 실행이 다시 쓴다)."""
    try:
        if not os.path.exists(KIS_TOKEN_FILE):
            return None
        with open(KIS_TOKEN_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        tok = data.get("token")
        exp = float(data.get("expires_at", 0))
        # 키 변경 감지 — 같은 키로 발급된 토큰만 재사용
        saved_key_hash = data.get("appkey_hash") or ""
        cur_key_hash = _kis_key_hash()
        if tok and exp > _time.time() + 60 and saved_key_hash == cur_key_hash:
            log(f"[KIS] 파일 캐시 토큰 재사용 (만료까지 {int(exp - _time.time())}초)")
            return {"token": tok, "expires_at": exp}
    except Exception as e:
        log(f"[KIS] 토큰 캐시 로드 실패: {e}")
    return None


def _save_kis_token_to_file(token, expires_at):
    """KIS 토큰을 디스크에 저장 (다음 런에서 재사용)."""
    try:
        with open(KIS_TOKEN_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "token": token,
                "expires_at": expires_at,
                "appkey_hash": _kis_key_hash(),
                "saved_at": datetime.now(KST).isoformat(),
            }, f)
        log(f"[KIS] 토큰 디스크 저장 완료 ({KIS_TOKEN_FILE})")
    except Exception as e:
        log(f"[KIS] 토큰 디스크 저장 실패: {e}")


def kis_get_token():
    """KIS OAuth 2.0 토큰 발급 — 1일 1회 발급으로 충분 (24h 유효).

    캐시 우선순위:
      1) 메모리 캐시 (_KIS_TOKEN_CACHE)
      2) 파일 캐시 (KIS_TOKEN_FILE)
      3) 신규 발급 (한투에 POST /oauth2/tokenP)

    KIS_ENABLED=1 환경변수가 명시 설정되지 않으면 신규 발급을 건너뛴다.
    이는 한투 카카오톡 알람을 완전히 차단하기 위한 안전 장치 (기본 비활성화).
    """
    if not KIS_APP_KEY or not KIS_APP_SECRET:
        return None
    # 1) 메모리 캐시 확인
    if _KIS_TOKEN_CACHE["token"] and _KIS_TOKEN_CACHE["expires_at"] > _time.time() + 60:
        return _KIS_TOKEN_CACHE["token"]
    # 2) 파일 캐시 확인 (GHA cache로 런 간 보존)
    cached = _load_kis_token_from_file()
    if cached:
        _KIS_TOKEN_CACHE["token"] = cached["token"]
        _KIS_TOKEN_CACHE["expires_at"] = cached["expires_at"]
        return cached["token"]
    # 3) 신규 토큰 발급 — KIS_ENABLED=1 인 경우에만 (한투 카카오톡 알람 차단)
    if not KIS_ENABLED:
        log("[KIS] 캐시 만료 + KIS_ENABLED 비활성 — 토큰 발급 건너뜀 (카카오톡 알람 차단). "
            "신규 토큰이 필요하면 워크플로우에 KIS_ENABLED=1 을 설정하세요.")
        return None
    try:
        r = requests.post(
            f"{KIS_BASE}/oauth2/tokenP",
            json={
                "grant_type": "client_credentials",
                "appkey": KIS_APP_KEY,
                "appsecret": KIS_APP_SECRET,
            },
            timeout=15,
        )
        if r.status_code != 200:
            log(f"[KIS] 토큰 발급 실패: HTTP {r.status_code} {r.text[:200]}")
            return None
        j = r.json()
        tok = j.get("access_token")
        exp = j.get("expires_in", 86400)
        if not tok:
            log(f"[KIS] 토큰 응답에 access_token 없음: {j}")
            return None
        expires_at = _time.time() + int(exp) - 60
        _KIS_TOKEN_CACHE["token"] = tok
        _KIS_TOKEN_CACHE["expires_at"] = expires_at
        _save_kis_token_to_file(tok, expires_at)
        log(f"[KIS] 토큰 신규 발급 성공 (만료까지 {exp}초) — 다음 24시간 동안 재사용")
        return tok
    except Exception as e:
        log(f"[KIS] 토큰 발급 오류: {e}")
        return None


def kis_request(path, tr_id, params=None):
    """KIS API 공통 GET 요청 헬퍼."""
    token = kis_get_token()
    if not token:
        return None
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "authorization": f"Bearer {token}",
        "appkey": KIS_APP_KEY,
        "appsecret": KIS_APP_SECRET,
        "tr_id": tr_id,
        "custtype": "P",
    }
    try:
        r = requests.get(f"{KIS_BASE}{path}", headers=headers, params=params or {}, timeout=15)
        if r.status_code != 200:
            log(f"[KIS] {path} {tr_id} HTTP {r.status_code}: {r.text[:200]}")
            return None
        return r.json()
    except Exception as e:
        log(f"[KIS] {path} 오류: {e}")
        return None


def fetch_kis_investor_trading():
    """KIS(한국투자증권) 시장별 투자자 순매수 — 최신 영업일 **KOSPI 기준**(억원).

    사용자 요청: '투자자별 순매매 동향을 KRX/KIS API 로'. pykrx(KRX) 가 KRX 로그인 미설정으로
    비는 경우 KIS 를 보조 소스로 사용한다. KIS_ENABLED=1 + KIS 키가 있을 때만 동작한다.
    (2026-06 정정: KOSPI+KOSDAQ 합산 → KOSPI 단일 — pykrx/Naver 경로와 동일 기준.)

    안전장치(절대 오류값 미노출): KIS 응답에서 '외국인/기관/개인 순매수 거래대금' 필드를
    명시적으로 식별하지 못하면 빈 dict 를 반환한다(더미/추정 절대 미사용).
    """
    if not (KIS_APP_KEY and KIS_APP_SECRET):
        return {}
    if not kis_get_token():   # KIS_ENABLED 비활성 시 토큰이 없어 안전히 스킵
        return {}
    # 시장별 투자자매매동향(시세) — 최신 누계 순매수. KOSPI 기준(타 경로와 동일).
    markets = {"KOSPI": "0001"}
    agg = {}   # date -> {foreign, inst, retail} (억원)
    for mkt, code in markets.items():
        res = kis_request(
            "/uapi/domestic-stock/v1/quotations/inquire-investor-time-by-market",
            "FHPTJ04040000",
            params={"FID_INPUT_ISCD": code, "FID_COND_MRKT_DIV_CODE": "U",
                    "FID_INPUT_ISCD_1": code},
        )
        if not res or res.get("rt_cd") != "0":
            continue
        rows = res.get("output") or res.get("output1") or res.get("output2") or []
        if isinstance(rows, dict):
            rows = [rows]
        for row in rows:
            if not isinstance(row, dict):
                continue

            # 키 변형(거래대금 frgn_ntby_tr_pbmn / 수량 frgn_ntby_qty 등)에 대비해 부분 매칭.
            def _pick(actor):
                for k, v in row.items():
                    kl = k.lower()
                    if actor in kl and "ntby" in kl and ("pbmn" in kl or "amt" in kl):
                        return _parse_num(v)
                return None
            frgn = _pick("frgn")
            orgn = _pick("orgn")
            prsn = _pick("prsn")
            if frgn is None or orgn is None or prsn is None:
                continue   # 필드 식별 실패 → 안전히 건너뜀 (오류값 미노출)
            dstr_raw = (row.get("stck_bsop_date") or row.get("bsop_date")
                        or datetime.now(KST).strftime("%Y%m%d"))
            dstr_raw = str(dstr_raw)
            dstr = (f"{dstr_raw[:4]}-{dstr_raw[4:6]}-{dstr_raw[6:8]}"
                    if len(dstr_raw) == 8 and dstr_raw.isdigit() else dstr_raw[:10])
            rec = agg.setdefault(dstr, {"foreign": 0.0, "inst": 0.0, "retail": 0.0})
            # KIS 순매수 거래대금 단위는 원 → 억원(1e8). 백만원 단위 응답 대비 자동 보정은
            # 값 검증으로 갈음(억원 환산 후 |값| 이 비현실적이면 폐기).
            rec["foreign"] += frgn / 1e8
            rec["inst"]    += orgn / 1e8
            rec["retail"]  += prsn / 1e8
    if not agg:
        return {}
    daily = [{
        "date": d,
        "foreign": round(agg[d]["foreign"], 1),
        "inst":    round(agg[d]["inst"], 1),
        "retail":  round(agg[d]["retail"], 1),
    } for d in sorted(agg.keys())]
    # 합리성 검사 — 하루 시장 순매수 합계가 수십조(억원 환산 100만↑) 면 단위 오인 → 폐기.
    if any(abs(x[k]) > 1_000_000 for x in daily for k in ("foreign", "inst", "retail")):
        log("[투자자-KIS] 값 범위 비정상 — 폐기(단위 오인 의심)")
        return {}
    last = daily[-1]
    log(f"[투자자-KIS] {len(daily)}일 수집 최근일={last['date']} "
        f"외국인={last['foreign']:+.0f}억 기관={last['inst']:+.0f}억 개인={last['retail']:+.0f}억")
    return {
        "daily": daily,
        "markets": list(markets.keys()),
        "unit": "억원",
        "source": "KIS 한국투자증권 OpenAPI (시장별 투자자매매동향)",
        "lastFetched": datetime.now(KST).isoformat(),
    }


def fetch_kis_index_quote(market_code):
    """KIS API로 KOSPI/KOSDAQ 지수 조회.

    market_code: '0001' (KOSPI), '1001' (KOSDAQ)
    """
    # 국내업종 현재가 조회 (FHPUP02100000): tr_id 'FHPUP02100000'
    res = kis_request(
        "/uapi/domestic-stock/v1/quotations/inquire-index-price",
        "FHPUP02100000",
        params={
            "FID_COND_MRKT_DIV_CODE": "U",
            "FID_INPUT_ISCD": market_code,
        },
    )
    if not res or res.get("rt_cd") != "0":
        return None
    out = res.get("output", {})
    price = _parse_num(out.get("bstp_nmix_prpr"))
    chg_pct = _parse_num(out.get("bstp_nmix_prdy_ctrt"))
    if not price:
        return None
    return {"price": round(price, 2), "change": round(chg_pct or 0.0, 2),
            "as_of": datetime.now(KST).strftime("%Y-%m-%d"),
            "source": "KIS OpenAPI"}


def fetch_kis_stock_quote(stock_code):
    """KIS API로 개별 종목 시세 조회 (6자리 종목코드)."""
    res = kis_request(
        "/uapi/domestic-stock/v1/quotations/inquire-price",
        "FHKST01010100",
        params={
            "FID_COND_MRKT_DIV_CODE": "J",
            "FID_INPUT_ISCD": stock_code,
        },
    )
    if not res or res.get("rt_cd") != "0":
        return None
    out = res.get("output", {})
    return {
        "price":  _parse_num(out.get("stck_prpr")),
        "change": _parse_num(out.get("prdy_ctrt")),
        "volume": _parse_num(out.get("acml_vol")),
        "high":   _parse_num(out.get("stck_hgpr")),
        "low":    _parse_num(out.get("stck_lwpr")),
        "open":   _parse_num(out.get("stck_oprc")),
        "as_of":  datetime.now(KST).strftime("%Y-%m-%d"),
        "source": "KIS OpenAPI",
    }


def fetch_kis_index_dailyprice(market_code, period_days=60):
    """KIS API로 지수 일별 시세 조회 (시계열)."""
    end_dt = datetime.now(KST).strftime("%Y%m%d")
    start_dt = (datetime.now(KST) - timedelta(days=period_days*2)).strftime("%Y%m%d")
    res = kis_request(
        "/uapi/domestic-stock/v1/quotations/inquire-index-daily-price",
        "FHPUP02120000",
        params={
            "FID_COND_MRKT_DIV_CODE": "U",
            "FID_INPUT_ISCD": market_code,
            "FID_INPUT_DATE_1": start_dt,
            "FID_INPUT_DATE_2": end_dt,
            "FID_PERIOD_DIV_CODE": "D",
        },
    )
    if not res or res.get("rt_cd") != "0":
        return None
    out = res.get("output2") or res.get("output") or []
    series = []
    for r in out:
        date = r.get("stck_bsop_date")
        close = _parse_num(r.get("bstp_nmix_prpr") or r.get("clos_prc"))
        if date and close:
            series.append({"date": f"{date[:4]}-{date[4:6]}-{date[6:8]}", "close": close})
    series.sort(key=lambda x: x["date"])
    return series if series else None


def _kis_parse_mover_row(r):
    """KIS 등락률 순위 응답 한 행을 표준 dict 로 변환. 필드명이 응답마다 약간 다르므로 다중 키 시도."""
    # chg 는 양수/음수 모두 % 단위. KIS 는 prdy_ctrt (% 변화율) 또는 prdy_vrss_rate 등을 사용
    chg_raw = r.get("prdy_ctrt") or r.get("prdy_vrss_rate") or r.get("prdy_vrss_ratio") or r.get("ctrt") or "0"
    vol_raw = r.get("acml_vol") or r.get("vol") or r.get("acml_trd_vol") or "0"
    return {
        "name":  (r.get("hts_kor_isnm") or r.get("isnm") or "").strip(),
        "code":  (r.get("stck_shrn_iscd") or r.get("mksc_shrn_iscd") or "").strip(),
        "price": _parse_num(r.get("stck_prpr") or r.get("prpr") or r.get("price")) or 0,
        "chg":   _parse_num(chg_raw) or 0,
        "vol":   _parse_num(vol_raw) or 0,
        "as_of": datetime.now(KST).strftime("%Y-%m-%d"),
    }


def _is_valid_mover_list(items, min_nonzero=3, allow_extreme=False):
    """등락 데이터 검증.

    allow_extreme: 토스 공식 랭킹처럼 chg 가 API 의 changeRate 필드에서 온 경우 True.
    상하한가 과반 규칙은 'KRX 컬럼 어긋남 garbage' 탐지용인데, 코스닥을 포함한 진짜
    상승 Top10 은 상한가가 과반인 날이 실제로 있다(2026-08-20 실측: 6/10) — 공식
    소스에는 이 규칙을 적용하지 않는다(vol≈price 정렬 검사는 그대로 적용).

    - 최소 min_nonzero 개 종목이 chg!=0 이어야 유효 (랭킹 미동작/올-0 garbage 차단).
    - 거래량(vol)이 현재가(price)와 사실상 동일한 행이 과반이면 컬럼 정렬 오류로 보고
      무효 처리한다. (과거 KRX OpenAPI 가 ACML_VOL≈TDD_CLSPRC 로 어긋난 garbage 를
      반환해 'LG전자 +29.9%' 같은 비현실적 상한가 떼가 표시되던 문제의 탐지 신호.
      무효 시 build_data 의 폴백 체인이 pykrx(품질 최고) 로 자동 전환된다.)
    - vol≈price 허용오차는 5% — 과거 0.1% 는 너무 좁아, 가격형 값이 vol 컬럼에
      들어간 KRX garbage(vol 이 price 대비 0~7% 이내)를 통과시켰다
      (실증: 2026-07-03 kospiGainers/Losers 20행 전부 오염인데 리스트당 3행만 검출).
    - |chg| ≥ 29.5 인 행이 과반이면 무효 — 정상 시장에서 상하한가(±30%) 종목이
      리스트 과반을 차지할 수 없다. 컬럼 어긋난 garbage 의 전형 패턴.
    """
    if not items or len(items) < min_nonzero:
        return False
    nonzero = sum(1 for it in items if it.get("chg") and it["chg"] != 0)
    if nonzero < min_nonzero:
        return False
    misaligned = 0
    extreme = 0  # 상하한가(±30%) 패턴 행 수 — garbage 는 chg 가 ±29.9x 로 도배됨
    for it in items:
        try:
            c = abs(float(it.get("chg") or 0))
        except (TypeError, ValueError):
            c = 0.0
        if c >= 29.5:
            extreme += 1
        try:
            p = float(it.get("price") or 0)
            v = float(it.get("vol") or 0)
        except (TypeError, ValueError):
            continue
        if p > 0 and v > 0 and abs(p - v) <= max(1.0, p * 0.05):
            misaligned += 1
    if misaligned >= max(2, len(items) // 2):
        log(f"[검증] vol≈price 정렬 오류 의심 {misaligned}/{len(items)}건 — 무효 처리(pykrx 폴백 트리거)")
        return False
    if extreme > len(items) // 2 and not allow_extreme:
        log(f"[검증] |chg|≥29.5%(상하한가 패턴) {extreme}/{len(items)}건 과반 — 무효 처리(pykrx 폴백 트리거)")
        return False
    return True


# ── 등락 종목 이상치 표시 (알림 v2 A4, 2026-10-05) ──────────────────────────────────────────
# 실측(2026-10-02): 한창 112원 −91.07% · 부산주공 27원 −32.5% 가 코스피 하락 1·2위로 그대로 실렸다 — 기준가 변경
# (감자·액면 조정) 의심.
MOVER_SUSPECT_CHG = 30.0           # 상·하한가 폭 — 이 밖의 등락률은 정상 거래일에 나올 수 없다
MOVER_SUSPECT_PRICE = 1000         # 1원~5원 호가 종목 — 기준가 한 칸 어긋남이 큰 비율로 나온다
MOVER_SUSPECT_RATIO = (0.5, 2.0)   # 종가÷기준가(=1+등락률) — 이 밖이면 액면 분할·병합·재상장 의심
MOVER_MARKETS = {"kospi": ("kospiGainers", "kospiLosers"), "kosdaq": ("kosdaqGainers", "kosdaqLosers")}


def _mover_suspect(r):
    """|등락률| > 30% 이면서 (가격 < 1,000원 이거나 종가÷기준가가 0.5 미만·2.0 초과)."""
    try:
        chg, price = float(r.get("chg")), float(r.get("price"))
    except (TypeError, ValueError):
        return False
    if abs(chg) <= MOVER_SUSPECT_CHG:
        return False
    ratio = 1 + chg / 100
    return price < MOVER_SUSPECT_PRICE or not (MOVER_SUSPECT_RATIO[0] <= ratio <= MOVER_SUSPECT_RATIO[1])


def _guard_movers(data):
    """data["stockMovers"] 를 제자리에서 손본다 — 지우지 않는다. 돌려주는 값 = 표시한 행 [(목록 이름, 행)].

    이상치 행에 suspect: True. 알림·특징주 판정은 이 표식 행을 건너뛴다. 기준일(as_of)은 원천이 준 그대로 둔다 — 같은
    시장의 두 목록을 늦은 날로 맞추던 것은 어제 값에 오늘 날짜를 붙여 뺐다(2026-12-29). 화면은 목록마다 기준일을 따로 싣는다.
    """
    sm = data.get("stockMovers")
    if not isinstance(sm, dict):
        return []
    flagged = []
    for key, rows in sm.items():
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, dict) and _mover_suspect(r):
                r["suspect"] = True
                flagged.append((key, r))
    return flagged


def _kis_fetch_ranking(market_code, sort_code, top_n):
    """KIS 등락률 순위 단일 호출 — sort_code: '0'=상승, '1'=하락"""
    res = kis_request(
        "/uapi/domestic-stock/v1/ranking/fluctuation",
        "FHPST01700000",
        params={
            "fid_cond_mrkt_div_code":  "J",
            "fid_cond_scr_div_code":   "20170",
            "fid_input_iscd":          market_code,
            "fid_rank_sort_cls_code":  sort_code,
            "fid_input_cnt_1":         "0",
            "fid_prc_cls_code":        "1",
            "fid_input_price_1":       "",
            "fid_input_price_2":       "",
            "fid_vol_cnt":             "",
            "fid_trgt_cls_code":       "0",
            "fid_trgt_exls_cls_code":  "0",
            "fid_div_cls_code":        "0",
            "fid_rsfl_rate1":          "",
            "fid_rsfl_rate2":          "",
        },
    )
    if not res or res.get("rt_cd") != "0":
        if res:
            log(f"[KIS-RANK] {market_code} sort={sort_code} rt_cd={res.get('rt_cd')} msg={res.get('msg1','')[:80]}")
        return []
    rows = (res.get("output") or [])[:top_n]
    return [_kis_parse_mover_row(r) for r in rows]


def fetch_kis_stock_movers(top_n=10):
    """KIS API로 KOSPI/KOSDAQ 상승/하락 Top 종목 조회.

    국내주식 등락률 순위 조회 (FHPST01700000)
    여러 market_code 를 순차 시도 (일부 KIS 계정은 0000/0001 만 동작).
    응답 검증: 최소 3개 종목이 chg!=0 이고, 상승/하락 리스트가 동일하지 않아야 유효.
    """
    # KIS 시장코드: 0000=전체 / 0001=KOSPI / 1001=KOSDAQ / 2001=KOSPI200
    # 일부 모의투자 계정은 "0000" 만 동작하지만 등락률 정렬이 안 되는 경우가 있음 → 검증으로 fallback
    for market_code, label in [("0001", "KOSPI"), ("0000", "전체"), ("1001", "KOSDAQ"), ("2001", "KOSPI200")]:
        gainers = _kis_fetch_ranking(market_code, "0", top_n)
        losers  = _kis_fetch_ranking(market_code, "1", top_n)
        # 검증: 상승/하락 리스트가 다르고, chg!=0 인 종목이 충분한지
        if _is_valid_mover_list(gainers) and _is_valid_mover_list(losers):
            # 종목 코드 셋 비교 — 두 리스트가 90% 이상 같으면 랭킹이 작동 안 한 것 (KIS 가 generic list 리턴)
            gset = set(g.get("code") for g in gainers)
            lset = set(l.get("code") for l in losers)
            overlap = len(gset & lset) / max(len(gset), 1)
            if overlap < 0.5:
                log(f"[KIS] {label}(iscd={market_code}) 상승/하락 {len(gainers)}/{len(losers)}건 수집 (검증 통과)")
                return gainers[:top_n], losers[:top_n]
            else:
                log(f"[KIS] {label}(iscd={market_code}) 상승≅하락 ({overlap*100:.0f}% 중복) → 랭킹 미작동, 다음 코드 시도")
        else:
            log(f"[KIS] {label}(iscd={market_code}) chg 값이 모두 0 또는 부족 → 다음 코드 시도")
    log("[KIS] 모든 market_code 실패 — 빈 리스트 반환 (Naver Finance 폴백 트리거)")
    return [], []


def _yf_src_at(ticker, now=None):
    """Yahoo 가 값을 매긴 시각(chart meta regularMarketTime) → KST ISO. 모르거나 미래(시계 어긋남 5분 초과)면 None.
    fast_info 가 이미 받아 둔 메타라 추가 호출이 없다(실패해도 값 수집은 그대로)."""
    try:
        t = ticker.history_metadata.get("regularMarketTime")
        if isinstance(t, (int, float)):
            t = datetime.fromtimestamp(t, tz=timezone.utc)
        if not isinstance(t, datetime):
            return None
        if t.tzinfo is None:
            t = t.replace(tzinfo=KST)
        if t > (now or datetime.now(KST)) + timedelta(minutes=5):
            return None
        return t.astimezone(KST).isoformat(timespec="seconds")
    except Exception:                                      # noqa: BLE001 — 시각을 몰라도 값은 쓴다
        return None


# 등락률의 기준 = 일봉 직전 종가(지수 = 정규장 종가, 선물 = 정산가). 24시간 시장(환율 · 선물)의 「직전 거래일」은 Yahoo 일봉의
# 경계를 그대로 쓴다(환율 = 런던 날짜 봉, CME 선물 = 정산 봉) — 같은 일봉으로 쌓는 이력(history)의 마지막 두 칸과 같은 잣대다.
# 쓰지 않는 것 둘(2026-12-12 점검):
#   · fast_info.previous_close — 1주치 1시간 봉(시간외 포함)을 날짜로 묶은 끝에서 둘째 날 마지막 값. 선물 · 환율은 정산가가 아니고
#     (금 3,672.5 ↔ 정산 3,745.8 → +1.94%, 실제 −0.06% · 은 +1.28% ↔ −1.40% · WTI −3.27% ↔ −5.75%), 코스피는 동시호가 전
#     봉이다(5,370.67 ↔ 공식 5,351.09 → −5.70%, 실제 −5.36%). 경량 런이 5분마다 이 값으로 등락률을 덮었다.
#   · 차트 메타 chartPreviousClose — 조회 범위 시작 직전 종가다(5d 조회의 ^KS11 = 5일 전 5,241.55).
# 국내 지수(_YF_ASOF)는 잎에 세션 날짜(as_of)를 싣는다 — 원천이 여럿(KRX · 네이버 · 토스 · Yahoo)이라 날짜로 줄을 세운다
# (더 오래된 거래일 값이 새 값을 덮지 못하게: 경량 런 · 풀 런 keep_newer_leaves · 재시도 병합 merge_newer 가 이 칸을 본다).
_YF_ASOF = ("^KS11", "^KQ11")
# 기준일(as_of)만 싣는 심볼 — VKOSPI 는 Yahoo 일봉이 며칠씩 멈춰 있을 때가 있어 마지막 봉 날짜를 기준일로 쓴다
# (수집일 · 최근 거래일을 적으면 묵은 값이 오늘 값처럼 보인다). 국내 지수의 전일 봉 검사 · 경량 런 줄 세우기는 하지 않는다.
_YF_DAY = _YF_ASOF + ("^VKOSPI",)
_YF_DAILY_RANGE = "1mo"          # 연휴 · 휴장이 겹쳐도 확정 봉 두 개가 남는 길이(5d 는 Yahoo 에서 거래일 5개)


def _yf_bars(hist):
    """yfinance 일봉 표 → [(거래소 현지 날짜, 종가)] 오래된 순. 빈 종가(NaN) · 0 이하는 뺀다. 같은 날짜가 둘이면 뒤 것."""
    out = []
    if hist is None or getattr(hist, "empty", True) or "Close" not in getattr(hist, "columns", ()):
        return out
    for ts, c in hist["Close"].items():
        try:
            c = float(c)
        except (TypeError, ValueError):
            continue
        if c != c or c <= 0:                                 # NaN · 0
            continue
        day = ts.date() if hasattr(ts, "date") else ts      # 지수(index)는 거래소 시간대로 붙어 온다 → 현지 날짜
        if out and out[-1][0] == day:
            out[-1] = (day, c)
        else:
            out.append((day, c))
    return out


def _kr_prev_open_day(d):
    """한국 거래일 d 의 직전 거래일(주말 · 휴장일 건너뜀)."""
    import market_dates
    d -= timedelta(days=1)
    while not market_dates.is_open_day("KR", d):
        d -= timedelta(days=1)
    return d


def _yf_daily_change(symbol, bars):
    """일봉 [(날짜, 종가)] → (값, 전일 종가, 세션 날짜) 또는 None(등락률을 셈할 수 없음).

    값 = 마지막 봉 종가, 전일 = 그 앞 봉 종가 — 값과 기준이 같은 표에서 나와 세션이 늘 맞다(yfinance 의 last_price ·
    regular_market_previous_close 짝과 같다). 차트 메타의 현재가(regularMarketPrice)는 쓰지 않는다: 선물은 메타가 다른 월물일 때가
    있다(2026-12-12 ZW=F 메타 560.25 ↔ 일봉 534.75). 장 시작 직후 오늘 봉이 아직 없으면 값은 어제 종가 · 어제 등락이고 세션 날짜도
    어제다 — 국내 지수는 그 날짜로 오늘 값(네이버 실시간)을 덮지 않는다.
    국내 지수는 두 봉이 이어진 거래일인지 본다 — 개장 무렵 Yahoo 가 전일 봉을 빼고 그 값을 오늘 날짜로 내면 앞 봉은 그저께 종가다
    (send_kakao_digest.yahoo_prev_bar_ok 와 같은 사고, 2026-07-29 · 08-19). 그때는 None — 가짜 등락률보다 비움."""
    if len(bars) < 2:
        return None
    (prev_day, prev), (day, price) = bars[-2], bars[-1]
    if symbol in _YF_ASOF and prev_day != _kr_prev_open_day(day):
        log(f"[yfinance] {symbol} 기준 봉 {prev_day} ≠ {day} 의 직전 거래일 — 전일 봉 누락 의심, 등락률 보류")
        return None
    return price, prev, day


_YF_MARKET = {"^GSPC": "US", "^IXIC": "US", "^SOX": "US", "^VIX": "US", "^N225": "JP", "000001.SS": "CN", "^HSI": "HK"}


# 직전 거래일 봉이 비어도 값만은 내보내는 지수. 통째로 버리면 며칠 전 값이 화면에 남는다
# (2026-12-23 15:16: 상하이 12-21 종가 3,624.26 ↔ 실제 3,571). 등락이 빈 것은 소비처가 이미 다룬다(_prev_spot 과 같은 꼴).
_YF_PRICE_ONLY = {"^N225", "000001.SS", "^HSI"}


def _yf_skipped_day(symbol, prev_day, day):
    """앞 봉과 끝 봉 사이에 열렸던 거래일이 빠졌나 — yfinance 는 빈 봉을 행째 지워, 그대로 두면 이틀치 등락이 된다."""
    import market_dates
    mk, d = _YF_MARKET.get(symbol), prev_day + timedelta(days=1)
    while mk and d < day:
        if market_dates.is_open_day(mk, d):
            return True
        d += timedelta(days=1)
    return False


def _yf_fill_last(symbol, ticker, hist, bars, src_at):
    """마감 뒤 당일 일봉이 빈칸으로 오는 지수 · 종목 — 메타의 마지막 체결 값을 그 날짜 봉으로 잇는다.
    잇지 않으면 전날 종가가 오늘 체결 시각을 달고 나간다(2026-12-23 08:37: ^HSI 22,214.8 ↔ 실제 22,230.68)."""
    if quote_base.kind_of(symbol) != "session" or not bars or not src_at:
        return bars
    price = quote_base._pos((ticker.history_metadata or {}).get("regularMarketPrice"))
    day = datetime.fromisoformat(src_at).astimezone(hist.index.tz).date()
    return bars + [(day, price)] if price and day > bars[-1][0] else bars


_FUT_LIVE_TOL_PCT = 0.3        # 선물 끝 일봉이 지금 값으로 덮였다고 볼 차이


def _yf_base(symbol, ticker, hist, src_at, prev, prev_day, day, price=None):
    """일봉으로 고른 기준(prev · prev_day)을 자산별 거래일 규칙(quote_base)으로 확정한다 → (기준가, 기준일) 또는 (None, None).

    일봉 앞 봉이 기준이 아닌 자산만 한 번 더 묻는다: 선물은 새 거래일 저녁(미 동부 18~24시)에 1일 조회의 직전 정산가,
    원화 환율은 30분봉의 앞 평일 15:30 값. 시각을 모르면 그 시간대인지 가릴 수 없으므로 두 자산은 비운다."""
    kind = quote_base.kind_of(symbol)
    if kind == "crypto":
        if prev_day == day - timedelta(days=1):
            return prev, prev_day
        if not src_at:
            return None, None
        half = ticker.history(period="5d", interval="30m", auto_adjust=False)      # 자정(UTC) 직후 전날 일봉이 비어 온다
        return quote_base.pick_crypto(datetime.fromisoformat(src_at), [t.timestamp() for t in half.index], list(half["Close"]))
    if kind not in ("futures", "krw"):
        return (None, None) if _yf_skipped_day(symbol, prev_day, day) else (prev, prev_day)
    if not src_at:
        return None, None
    traded = datetime.fromisoformat(src_at)
    if kind == "krw":
        half = ticker.history(period="5d", interval="30m", auto_adjust=False)
        return quote_base.pick_krw(traded, [t.timestamp() for t in half.index], list(half["Close"]))
    traded = traded.astimezone(hist.index.tz)
    if not quote_base.needs_day_range(symbol, traded):
        return prev, prev_day
    # 정산가를 기준으로 쓰는 것은 끝 일봉이 지금 값으로 덮였을 때뿐이다. 거래가 드문 선물은 새 일봉이 비어 옛 만기 값이 남는데,
    # 1일 조회는 새 만기의 정산가라 서로 다른 상품을 나누게 된다(2026-12-28 ALI=F: 일봉 2735.5 ↔ 정산가 2644.5 → +3.44%, 실제 −0.75%).
    live = quote_base._pos((ticker.history_metadata or {}).get("regularMarketPrice"))
    if price and live and day < traded.date() and abs(live / float(price) - 1) * 100 > _FUT_LIVE_TOL_PCT:
        return prev, prev_day
    ticker.history(period="1d", interval="1d", auto_adjust=False)
    return quote_base.pick(kind, traded, [], ticker.history_metadata.get("chartPreviousClose"))


_NAVER_BASE_TOL_PCT = 0.5     # 두 원천의 값이 이보다 벌어지면 다른 시각 · 다른 날의 값으로 본다


def _naver_change(symbol, price, day):
    """직전 거래일 일봉이 비어 등락을 셈할 수 없는 지수 — 네이버 세계 증시의 전일 대비로 (기준가, 등락률). 못 쓰면 None.
    거래일이 같고 값이 가까울 때만 받는다. 기준가 = 네이버 종가 − 전일 대비(기획 12-23 결정 5)."""
    code = _NAVER_WORLD.get(symbol)
    if not code:
        return None
    try:
        d = requests.get(f"https://api.stock.naver.com/index/{code}/basic", headers={"User-Agent": "Mozilla/5.0"}, timeout=10).json()
        num = lambda k: float(str(d[k]).replace(",", ""))      # noqa: E731
        close, diff, pct = num("closePrice"), num("compareToPreviousClosePrice"), num("fluctuationsRatio")
        base = close - diff
        same_day = datetime.fromisoformat(d["localTradedAt"]).date() == day
        if (not same_day or base <= 0 or abs(close / float(price) - 1) * 100 > _NAVER_BASE_TOL_PCT
                or abs((close / base - 1) * 100 - pct) > 0.02):
            return None
        return base, round((float(price) / base - 1) * 100, 2)
    except Exception as e:                                       # noqa: BLE001 — 보조 원천이 실패해도 종전 길로 간다
        log(f"[naver-world] {code} 전일 대비: {type(e).__name__}")
        return None


def _px_digits(symbol):
    """현재가를 남기는 소수 자릿수 — 1 안팎인 유로·달러를 2자리로 깎으면 0.5% 단위로만 움직인다."""
    return 4 if symbol == "EURUSD=X" else 2


def fetch_yf(symbol):
    """Yahoo 현재가 → {price, change(전일 종가 대비 %), base, baseDate, srcAt?, as_of?(국내 지수만)}. 못 받으면 None.

    등락률 기준은 위 머리 주석(일봉 직전 종가). 일봉 한 번만 묻는다(fast_info 의 1년 일봉 + 1주 1시간 봉 두 번을 대신)."""
    try:
        ticker = yf.Ticker(symbol)
        hist = ticker.history(period=_YF_DAILY_RANGE, interval="1d", auto_adjust=False)
        src_at = _yf_src_at(ticker)                    # 소스 시각(srcAt) — 기준을 다시 묻기 전에 읽는다(메타가 바뀐다)
        bars = _yf_fill_last(symbol, ticker, hist, _yf_bars(hist), src_at)
        if quote_base.kind_of(symbol) == "fx":          # 일요일 저녁 봉은 거래일이 아니다 — 기준은 금요일
            bars = [b for b in bars[:-1] if b[0].weekday() < 5] + bars[-1:]
        got = _yf_daily_change(symbol, bars)
        if not got:
            requests.note("query1.finance.yahoo.com", False)
            log(f"[yfinance] {symbol} 등락률을 셈할 수 없음(일봉 두 개 미만 · 기준 봉 의심)")
            return None
        price, prev, day = got
        requests.note("query1.finance.yahoo.com", True)
        prev, prev_day = _yf_base(symbol, ticker, hist, src_at, prev, bars[-2][0], day, price)
        if not prev:
            nv = _naver_change(symbol, price, day) if src_at else None
            if nv:
                import market_dates
                log(f"[yfinance] {symbol} 직전 거래일 일봉이 비어 네이버 전일 대비를 씀({nv[1]:+.2f}%)")
                return {"price": round(float(price), _px_digits(symbol)), "change": nv[1], "base": round(nv[0], 4),
                        "baseDate": market_dates.step_open_day(_YF_MARKET[symbol], day, -1).isoformat(), "srcAt": src_at}
            log(f"[yfinance] {symbol} 직전 거래일 종가를 확인하지 못함 — 등락률 보류")
            if symbol in _YF_PRICE_ONLY and src_at:      # 값은 새것이다 — 등락만 비운다
                return {"price": round(float(price), _px_digits(symbol)), "change": None, "srcAt": src_at}
            return None
        out = {"price": round(float(price), _px_digits(symbol)), "change": round((price - prev) / prev * 100, 2),
               "base": round(float(prev), 4), "baseDate": prev_day.isoformat()}
        if symbol in _YF_DAY:
            out["as_of"] = day.isoformat()
        if src_at:
            out["srcAt"] = src_at
        return out
    except Exception as e:
        requests.note("query1.finance.yahoo.com", False, e)
        log(f"[yfinance] {symbol} 오류: {e}")
        return None


def _vix_catch_up(node):
    """FRED VIXCLS 는 다음 영업일에야 올라온다 — 월요일 아침(KST)엔 목요일 값이라 S&P(금 종가)와 하루 어긋났다
    (2026-10-12 점검: VIX 10-08 · S&P 10-09). yfinance ^VIX 일봉(같은 CBOE 종가)에 FRED 마지막 날짜(period)보다
    새 봉이 있으면 history 에 이어 붙이고 값 · 기준일을 그 끝 봉으로 둔다. node 를 고치고 붙인 봉 수를 돌려준다."""
    newer = {pt["date"]: round(pt["close"], 2) for pt in (fetch_yf_history("^VIX", period="1mo") or [])
             if pt.get("close") and pt["close"] > 0 and pt["date"] > str(node.get("period") or "")}
    if newer:
        last = max(newer)
        node["history"] = {**(node.get("history") or {}), **newer}
        node.update(value=newer[last], period=last, source="FRED:VIXCLS + yfinance ^VIX")
        log(f"[yf-VIX] FRED 마지막 이후 {len(newer)}봉 보강 → {last} {newer[last]}")
    return len(newer)


def fetch_fx_change(pair_symbol):
    try:
        res = fetch_yf(pair_symbol)
        return res["change"] if res else None
    except Exception:
        return None


def fetch_yf_history(symbol, period="5y", interval="1d"):
    """yfinance에서 시계열 데이터(historical close prices)를 가져와
    [{"date":"YYYY-MM-DD","close":NUM}, ...] 형식으로 반환.
    """
    try:
        ticker = yf.Ticker(symbol)
        hist = ticker.history(period=period, interval=interval, auto_adjust=False)
        if hist.empty:
            return None
        out = []
        for idx, row in hist.iterrows():
            close = row.get("Close")
            if close is None or (isinstance(close, float) and (close != close)):  # NaN check
                continue
            try:
                date_str = idx.strftime("%Y-%m-%d")
            except Exception:
                date_str = str(idx)[:10]
            out.append({"date": date_str, "close": round(float(close), 4)})
        return out if out else None
    except Exception as e:
        log(f"[yfinance:hist] {symbol} 오류: {e}")
        return None


# pykrx 지수 티커 — KRX 정보데이터시스템(data.krx.co.kr) 공식 일별 종가.
# yfinance(^KS11/^KQ11)는 한국 지수 일별 종가가 며칠씩 지연되는 고질적 문제가 있어
# (spot 은 당일이지만 history 가 3~5 영업일 전에서 멈춤) 카드 헤더의 숫자와 차트 끝점이
# 어긋난다. pykrx 는 KRX 공식 종가를 지연 없이 제공하므로 한국 지수 시계열의 PRIMARY
# 소스로 사용하고, 실패 시에만 yfinance 로 폴백한다.
_PYKRX_INDEX_TICKER = {"KOSPI": "1001", "KOSDAQ": "2001"}


def fetch_pykrx_index_history(name, years=5):
    """pykrx 로 KOSPI/KOSDAQ 지수의 일별 종가 시계열 조회.
    Returns: [{"date":"YYYY-MM-DD","close":NUM}, ...] (오름차순) 또는 None
    """
    if not _PYKRX_AVAILABLE:
        return None
    ticker = _PYKRX_INDEX_TICKER.get(name)
    if not ticker:
        return None
    today = datetime.now(KST)
    fromdate = (today - timedelta(days=int(years * 365.25) + 5)).strftime("%Y%m%d")
    todate = today.strftime("%Y%m%d")
    # pykrx 버전에 따라 get_index_ohlcv / get_index_ohlcv_by_date 둘 중 하나
    getter = getattr(_pykrx_stock, "get_index_ohlcv", None) or \
             getattr(_pykrx_stock, "get_index_ohlcv_by_date", None)
    if getter is None:
        return None
    try:
        df = getter(fromdate, todate, ticker)
        if df is None or df.empty:
            return None
        close_col = "종가" if "종가" in df.columns else ("Close" if "Close" in df.columns else None)
        if close_col is None:
            return None
        out = []
        for idx, row in df.iterrows():
            try:
                close = float(row[close_col])
            except (TypeError, ValueError):
                continue
            if close <= 0 or close != close:  # 0/음수/NaN 제외
                continue
            try:
                date_str = idx.strftime("%Y-%m-%d")
            except Exception:
                date_str = str(idx)[:10]
            out.append({"date": date_str, "close": round(close, 4)})
        out.sort(key=lambda r: r["date"])
        return out if len(out) >= 50 else None
    except Exception as e:
        log(f"[pykrx:idx-hist] {name}({ticker}) 오류: {e}")
        return None


def fetch_all_historical_data():
    """주요 자산의 5년치 일별 시계열 데이터 일괄 조회.
    data.json 의 history 필드에 저장되어 프런트엔드 차트에서 사용.
    """
    log("[YF-HIST] 시계열 데이터 수집 시작 (5년치 일별 종가)")
    out = {"fx": {}, "indices": {}, "commodities": {}, "crypto": {}}
    fx_map = {
        "USDKRW": "KRW=X",
        "EURKRW": "EURKRW=X",
        "JPYKRW": "JPYKRW=X",
        "EURUSD": "EURUSD=X",
        "USDJPY": "JPY=X",
    }
    for name, sym in fx_map.items():
        h = fetch_yf_history(sym, period="5y")
        if h:
            out["fx"][name] = h
            log(f"[YF-HIST] FX {name}({sym}): {len(h)} bars")
        else:
            log(f"[YF-HIST] FX {name}({sym}): 데이터 없음")
    idx_map = {
        "KOSPI":    "^KS11",
        "KOSDAQ":   "^KQ11",
        "SP500":    "^GSPC",
        "NASDAQ":   "^IXIC",
        "Nikkei":   "^N225",
        "Shanghai": "000001.SS",
        "SOX":      "^SOX",   # 필라델피아 반도체지수 (지수 현재가 목록과 동일 심볼)
        "HSI":      "^HSI",   # 항셍 — 주식 화면 지수 차트
    }
    for name, sym in idx_map.items():
        h = None
        # 한국 지수(KOSPI/KOSDAQ)는 pykrx(KRX 공식)를 우선 사용 — yfinance 지연 회피
        if name in _PYKRX_INDEX_TICKER:
            h = fetch_pykrx_index_history(name)
            if h:
                log(f"[YF-HIST] IDX {name}: pykrx(KRX 공식) {len(h)} bars / 최신 {h[-1]['date']}")
        if not h:
            h = fetch_yf_history(sym, period="5y")
            if h:
                log(f"[YF-HIST] IDX {name}({sym}): yfinance {len(h)} bars / 최신 {h[-1]['date']}")
        if h:
            out["indices"][name] = h
        else:
            log(f"[YF-HIST] IDX {name}({sym}): 데이터 없음")
    com_map = {
        "Gold":      "GC=F",
        "Silver":    "SI=F",
        "Platinum":  "PL=F",
        "Palladium": "PA=F",
        "Copper":    "HG=F",
        "WTI":       "CL=F",
        "Brent":     "BZ=F",
        "NatGas":    "NG=F",
        "Gasoline":   "RB=F",
        "HeatingOil": "HO=F",
        "Aluminum":  "ALI=F",
        # 농산물 (사용자 요청: ZW=F/ZC=F/ZS=F/ZR=F)
        "Wheat":    "ZW=F",
        "Corn":     "ZC=F",
        "Soybean":  "ZS=F",
        "Rice":     "ZR=F",
        # 소프트 원자재 (ICE)
        "Coffee":   "KC=F",
        "Sugar":    "SB=F",
        "Cocoa":    "CC=F",
    }
    for name, sym in com_map.items():
        h = fetch_yf_history(sym, period="5y")
        if h:
            out["commodities"][name] = h
            log(f"[YF-HIST] COM {name}({sym}): {len(h)} bars")
        else:
            log(f"[YF-HIST] COM {name}({sym}): 데이터 없음")
    # 암호화폐 — 메르 렌즈의 crypto 노드가 값 없이 떠 있어 추가(2026-09-16).
    # 24/7 시장이라 주말 봉도 들어온다(주식 계열과 날짜 축이 다르다는 점만 유의).
    for name, sym in {"BTC": "BTC-USD"}.items():
        h = fetch_yf_history(sym, period="5y")
        if h:
            out["crypto"][name] = h
            log(f"[YF-HIST] CRYPTO {name}({sym}): {len(h)} bars")
        else:
            log(f"[YF-HIST] CRYPTO {name}({sym}): 데이터 없음")
    log(f"[YF-HIST] 완료: fx={len(out['fx'])}, indices={len(out['indices'])}, "
        f"commodities={len(out['commodities'])}, crypto={len(out['crypto'])}")
    return out


# data.json 에 남기는 일봉 수. 소비처 최대 요구: σ 251종가(volatility.WINDOW=250),
# 52주 365일(range_pos·econRange52·mer history1y), BTC 는 매일봉이라 365점.
# 400점보다 긴 이력이 필요한 새 소비처는 history.json 을 읽는다(A14).
HISTORY_TAIL = 400


def split_history(d, prev, daily):
    """d["history"](5년)를 history.json(전체) 과 data.json(끝 HISTORY_TAIL점) 으로 나눈다.
    직렬화 직전에 부른다. history.json 은 일일 런·파일 없음·버전 없음일 때만 다시 쓴다."""
    full = d.get("history") or {}
    got = {(c, k) for c, m in full.items() for k, v in m.items() if v}      # 이번 런이 실제로 받은 계열
    cats = set(full)
    hv = (prev or {}).get("historyVersion")
    rewrite = daily or not hv or not os.path.exists("history.json")
    old = {}
    if full:                              # 풀 런마다 읽는다 — 하루 한 번만 이으면 그 사이 런이 짧은 차트를 다시 내보낸다
        try:
            with open("history.json", encoding="utf-8") as f:
                old = json.load(f).get("history") or {}
        except (OSError, ValueError):
            pass
    for c, m in old.items():              # 이번 런에 빠졌거나 크게 짧아진 계열은 직전 파일 유지(5년 차트 보존)
        for k, ov in m.items():
            nv = full.setdefault(c, {}).get(k)
            if not nv or len(nv) < 0.9 * len(ov):
                last = ov[-1]["date"] if ov else ""
                full[c][k] = ov + [pt for pt in (nv or []) if pt["date"] > last]      # 짧게 온 것 가운데 새 날짜만 잇는다
    if full and rewrite:
        hv = d["lastUpdated"]
        # 직렬화 먼저 → 쓰기(부분 기록 방지, data.json 과 같은 이유)
        payload = json.dumps({"lastUpdated": hv, "history": full},
                             ensure_ascii=False, separators=(",", ":"))
        with open("history.json", "w", encoding="utf-8") as f:
            f.write(payload)
    # 자르기는 짧아진 계열을 직전 파일과 이은 뒤에 — 먼저 자르면 data.json 에 점 두어 개만 남는다(2026-12-28 코코아).
    # 이번 런에 아예 빠진 계열은 종전대로 data.json 에 되살리지 않는다.
    tail = {c: {k: v[-HISTORY_TAIL:] for k, v in m.items() if (c, k) in got} for c, m in full.items()}
    d["history"] = {c: m for c, m in tail.items() if m or c in cats}
    if hv:
        d["historyVersion"] = hv


# ============================================================
# 이전 data.json 로드 — 일부 fetch 실패해도 직전 값 보존
# ============================================================
def _load_prev_data(path="data.json"):
    """이전 빌드에서 저장된 data.json 을 로드. 첫 빌드/파일 없음 시 빈 dict.

    매 시간 cron 에서 외부 API 가 일시적으로 실패해도 이전 값을 그대로
    표시할 수 있도록 사용. _preserve_from_prev() 가 머지 정책을 결정.
    """
    try:
        if not os.path.exists(path):
            return {}
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception as e:
        log(f"[prev-data] {path} 로드 실패 (무시): {e}")
        return {}


def _metric_is_empty(v):
    """단일 지표 dict({value, history, ...})가 '실데이터 없음'인지 판정.

    R-ONE/MOLIT 가 빈 응답일 때 value=0·history 전부 0 인 껍데기가 만들어지고,
    이것이 preserve 로 매 빌드 carry-forward 되어 "API 응답 없음" 이 사라지지 않는다.
    그런 0-only 지표를 비어있는 것으로 보아 보존 대상에서 제외한다.

    Returns: True(빈 지표) / False(유효) / None(지표 형태 아님).
    """
    if not isinstance(v, dict) or "value" not in v:
        return None
    val = v.get("value")
    if val is None:
        return True
    if val == 0:
        hist = v.get("history")
        if isinstance(hist, dict) and hist:
            return all(hv in (None, 0) for hv in hist.values())
        return True  # 값 0 + 시계열 없음 → 실데이터 아님
    return False


def _is_effectively_empty(val):
    """preserve 판정용 'effectively empty' 체크.

    None, [], {}, "" 외에도:
    - 뉴스: 모든 카테고리 리스트가 비어있으면 effectively empty
      (단 lastFetched 만 있어도 의미 없음 — 본문 없는 dict 는 빈 것으로 간주).
    - 캘린더: events 가 비어있으면 effectively empty.
    - 지표 컨테이너(realestate.kr 등): 모든 하위 지표가 0-only 면 effectively empty.
    """
    if val is None:
        return True
    if isinstance(val, str):
        return val.strip() == ""
    if isinstance(val, list):
        return len(val) == 0
    if isinstance(val, dict):
        if len(val) == 0:
            return True
        # economicCalendar 형식
        if "events" in val and isinstance(val["events"], list):
            return len(val["events"]) == 0
        # news 형식: 카테고리 리스트 dict (lastFetched/cutoff 등 메타 제외)
        meta_keys = {"lastFetched", "cutoff", "filteredManually", "source"}
        cat_lists = [v for k, v in val.items() if k not in meta_keys and isinstance(v, list)]
        if cat_lists and all(len(lst) == 0 for lst in cat_lists):
            return True
        # stockMovers/etfMovers 형식: kospiGainers/kospiLosers/etfGainers/etfLosers
        movers_keys = ("kospiGainers", "kospiLosers", "etfGainers", "etfLosers")
        if any(k in val for k in movers_keys):
            return all(not val.get(k) for k in movers_keys)
        # 단일 지표 dict (value/history) — 0-only 면 빈 것으로 간주
        single = _metric_is_empty(val)
        if single is not None:
            return single
        # 지표 컨테이너 (realestate.kr / economicIndicators.* 등):
        # 모든 하위 값이 지표 dict 이고 전부 0-only 면 컨테이너도 빈 것으로 간주
        flags = [_metric_is_empty(vv) for vv in val.values()]
        if flags and all(f is not None for f in flags):
            return all(flags)
        return False
    return False


def _mark_preserved(node, reason=None):
    """직전 빌드에서 되살린 값에 preserved 표식을 단다 — 판정표(data_sla)가 '이번 런 미수집'을 읽는다.

    지표 잎(value 보유 dict)엔 직접, 자식이 전부 dict 인 컨테이너(국가·지역)는 내려가 잎마다,
    그 밖의 덩어리(뉴스·캘린더·수익률곡선 블록)엔 덩어리 자체에 단다. 사본을 돌려준다(prev 불변).
    preservedAt 은 처음 되살린 시각을 유지한다 — 매 런 덮으면 '언제부터 못 받았나'가 사라진다.
    이번 런에 새로 받은 잎은 수집 함수가 새 dict 를 만들므로 표식이 붙지 않는다.
    """
    if not isinstance(node, dict) or not node:
        return node
    if "value" not in node and all(isinstance(v, dict) for v in node.values()):
        return {k: _mark_preserved(v, reason) for k, v in node.items()}
    out = dict(node)
    if reason == "lane":
        # 설계상 건너뛴 월간 묶음(FETCH_MACRO=0) — 실패가 아니므로 preserved 를 달지 않는다.
        # data_sla 는 preserved:True 만 '이번 런 미수집'으로 센다. lane 잎이 매시 '보존'으로 뜨면 안 된다.
        out.pop("preserved", None)
        out.pop("preservedAt", None)
        out["preserved_reason"] = "lane"
        return out
    out.pop("preserved_reason", None)   # 일일 런이 못 받아 되살린 lane 잎은 이제 진짜 미수집이다
    out["preserved"] = True
    out["preservedAt"] = ((node.get("preserved") and node.get("preservedAt"))
                          or datetime.now(KST).isoformat(timespec="seconds"))
    return out


def _src_of(v):
    return str(v.get("source", "")) if isinstance(v, dict) else ""


# 월간 거시 묶음(A8). 시간별 풀 런(FETCH_MACRO=0)은 이 묶음들을 건너뛰고 직전 값을
# preserved_reason="lane" 으로 잇는다 — 하루 3회 일일 런(FETCH_MACRO=1)이 새로 받는다.
# 왜: 매시 풀 런이 월간 지표까지 다시 불러 ECOS·R-ONE 이 6런 중 3런 서킷브레이커에 걸렸다.
# 값 = (컨테이너, 그룹(None=전부), 잎 판정) — 이 묶음이 채우는 잎을 고르는 규칙.
# 제외: FRED 미국 지표(VIX·HY 등 일별)·수익률곡선은 매시 필요. ENSO 는 이미 일일 런(AV_FETCH_FULL)
# 에서만 받고 climate_impact 는 네트워크 없는 계산이라 뺐다.
MACRO_SECTIONS = {
    # FRED 국제(OECD/IMF) + ECB·OECD·ONS·BOJ + DBnomics 일본 CPI + BoE 보강. kr 의 FRED 잎도 이 묶음.
    "intl":   ("economicIndicators", ("jp", "eu", "cn", "uk", "de", "kr"),
               lambda g, k, v: not k.startswith("pmi_") and (g != "kr" or _src_of(v).startswith("FRED"))),
    "pmi":    ("economicIndicators", None, lambda g, k, v: k.startswith("pmi_")),        # 국가별 PMI
    "ecos":   ("economicIndicators", ("kr",),                                             # ECOS 거시 + KOSIS 소매
               lambda g, k, v: not k.startswith("pmi_") and not _src_of(v).startswith("FRED")),
    "rone":   ("realestate", ("kr",), lambda g, k, v: True),   # R-ONE 가격지수·시군구 지도 + ECOS/FRED 폴백
    "fredre": ("realestate", ("us",), lambda g, k, v: True),   # FRED 미국 부동산
}


def _macro_leaves(prev, name):
    ck, groups, pred = MACRO_SECTIONS[name]
    for g, leaves in ((prev or {}).get(ck) or {}).items():
        if (groups and g not in groups) or not isinstance(leaves, dict):
            continue
        for k, v in leaves.items():
            if v and pred(g, k, v):
                yield ck, g, k, v


def _release_section(name):
    """일정 이름 → 그 발표가 사는 거시 묶음(없으면 None). 한국 발표만 ecos — ECOS·R-ONE 은 서킷이 걸려서다."""
    path = (CALENDAR_INDICATOR_MAP.get(name) or (None,))[0]
    parts = str(path or "").split(".")
    if len(parts) != 3:
        return None
    ck, g, k = parts
    if ck == "realestate":
        return "fredre" if g == "us" else None      # 한국 부동산(R-ONE)은 발표 깨움으로 안 부른다
    if ck != "economicIndicators" or g == "us":      # 미국 FRED 지표는 매시 풀 런이 이미 받는다
        return None
    if k.startswith("pmi_"):
        return "pmi"
    return "ecos" if g == "kr" else "intl"


def release_macro_sections(prev, now=None, back_min=35):
    """발표 직후 깨움 런(FETCH_MACRO_RELEASE=release)이 받을 거시 묶음 — 직전 일정에서 발표 시각이
    최근 back_min 분 안인 일정의 묶음. 이름이 표에 없거나 묶음을 모르면 아무것도 더하지 않는다(안전)."""
    now = now or datetime.now(KST)
    try:
        from check_releases import release_at
    except Exception:
        return set()
    out = set()
    for ev in ((prev or {}).get("economicCalendar") or {}).get("events") or []:
        if not isinstance(ev, dict):
            continue
        sec = _release_section(ev.get("name"))
        at = release_at(ev) if sec else None
        if at is not None and 0 <= (now - at).total_seconds() <= back_min * 60:
            out.add(sec)
    return out


def _macro_lane_plan(prev):
    """이번 런에 새로 받을 거시 묶음 집합. FETCH_MACRO≠0 이면 전부."""
    if os.environ.get("FETCH_MACRO", "1").strip() != "0":
        return set(MACRO_SECTIONS)
    release_extra = set()
    if os.environ.get("FETCH_MACRO_RELEASE", "").strip() == "release":
        release_extra = release_macro_sections(prev)
        log(f"[lane] 발표 깨움 — 방금 발표된 지표의 묶음: {sorted(release_extra) or '없음'}")
    def marked(v):   # 잎 자체 또는 한 단계 아래(region_sub 의 시도별 칸)에 preserved:True
        return isinstance(v, dict) and (v.get("preserved") is True or any(
            isinstance(c, dict) and c.get("preserved") is True for c in v.values()))
    run = set()
    for name in MACRO_SECTIONS:
        leaves = [v for *_, v in _macro_leaves(prev, name)]
        # 직전에 없거나(첫 런), 일일 런이 못 받아 되살린 잎(preserved:True)이 있으면 이 묶음만 매시 재시도.
        if not leaves or any(marked(v) for v in leaves):
            run.add(name)
    run |= release_extra
    return run


def _carry_lane(data, prev, skipped):
    """건너뛴 묶음의 잎을 직전 빌드에서 lane 표식으로 잇는다(이번 런에 채워진 잎은 그대로). Returns: 잎 수."""
    n = 0
    for name in skipped:
        for ck, g, k, v in _macro_leaves(prev, name):
            grp = data.setdefault(ck, {}).setdefault(g, {})
            if _is_effectively_empty(grp.get(k)):
                grp[k] = _mark_preserved(v, reason="lane")
                n += 1
    return n


def _preserve_from_prev(data, prev, keys, fresh_label=None):
    """현재 빌드 결과가 비어 있을 때 이전 빌드의 값을 보존.

    Args:
        data: 현재 빌드 결과 (mutable)
        prev: 이전 data.json (read-only)
        keys: 보존 후보 key 리스트 — 각 항목은 'top_key' 또는
              'top.sub.path' 형식. effectively empty 일 때 보존.
        fresh_label: 보존 시 sources 에 표시할 라벨 prefix.

    Returns: 보존된 key 개수.
    """
    if not prev:
        return 0
    preserved = 0
    for k in keys:
        try:
            cur = data
            par = None
            parent_key = None
            parts = k.split(".")
            for i, part in enumerate(parts):
                if not isinstance(cur, dict):
                    cur = None
                    break
                if i == len(parts) - 1:
                    par = cur
                    parent_key = part
                    cur = cur.get(part)
                else:
                    nxt = cur.get(part)
                    if nxt is None or not isinstance(nxt, dict):
                        cur = None
                        break
                    cur = nxt
            # 현재 비었음 판정 (effectively empty)
            if not _is_effectively_empty(cur) or par is None:
                continue
            # 이전 값 탐색
            pcur = prev
            for part in parts:
                if not isinstance(pcur, dict):
                    pcur = None
                    break
                pcur = pcur.get(part)
                if pcur is None:
                    break
            # 이전 값도 비어있으면 (또는 effectively empty) 보존할 이유 없음
            if pcur is None or _is_effectively_empty(pcur):
                continue
            par[parent_key] = _mark_preserved(pcur)
            preserved += 1
            # 보존된 소스 메타 라벨링 — 단일 hop 으로만 표기 (무한 누적 방지).
            # 직전 라벨이 이미 "보존 ← 보존 ← … (ts)(ts)" 로 쌓였으면 원본 소스만 추출해 1회만 감싼다.
            try:
                src_key = parts[0]
                prev_src = (prev.get("sources") or {}).get(src_key) or "prev"
                prev_iso = prev.get("lastUpdated") or ""
                orig = prev_src.split(" ← ")[-1]                       # 누적 체인의 원본 소스
                orig = re.sub(r"(\s*\(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}\))+\s*$", "", orig).strip() or "prev"
                label = f"{fresh_label or 'preserved'} ← {orig}"
                if prev_iso:
                    label = f"{label} ({prev_iso[:16]})"
                data.setdefault("sources", {})[src_key] = label
            except Exception:
                pass
            log(f"[preserve] {k}: 현재 비어있어 직전 값 보존")
        except Exception as e:
            log(f"[preserve] {k} 보존 실패 (무시): {e}")
    return preserved


def _restore_missing_metrics(cur_node, prev_node):
    """prev_node 의 개별 지표(metric leaf)를 cur_node 에 '지표 단위'로 채운다.

    배경(중요 버그):
      _preserve_from_prev 는 컨테이너 단위(예: economicIndicators.us)로만
      비어있음을 판정한다. 그런데 FRED 일시 실패로 us={dxy_idx}(yfinance) 처럼
      '일부만 남은' 상태가 되면 컨테이너는 '비어있지 않음'으로 보여 VIX 등
      나머지 16개 FRED 지표가 영구 손실됐다. (실제 2026-05-29 KST 09:00 발생.)

    해결: 컨테이너 내부를 leaf 단위로 순회하여, 현재 빌드에서 누락/빈값인
    지표만 직전 빌드의 유효값으로 복원한다. 신선하게 수집된 지표는 절대
    덮어쓰지 않는다(누락분만 채움).

    구조 차이 자동 처리:
      - economicIndicators: 2단계 (economicIndicators.us.vix.value)
      - sentiment/realestate: 혼합 → metric dict('value' 보유)면 leaf 로,
        그 외 dict 면 한 단계 더 재귀.
    """
    restored = 0
    if not isinstance(prev_node, dict) or not isinstance(cur_node, dict):
        return 0
    for k, pv in prev_node.items():
        cv = cur_node.get(k)
        if isinstance(pv, dict) and "value" in pv:
            # 지표 leaf — 현재 누락/빈값이고 직전이 유효하면 복원
            cur_empty = (k not in cur_node) or _is_effectively_empty(cv)
            if cur_empty and not _is_effectively_empty(pv):
                cur_node[k] = _mark_preserved(pv)
                restored += 1
        elif isinstance(pv, dict):
            # 중첩 컨테이너(국가 등) — 현재에 없으면 통째로, 있으면 한 단계 재귀
            if not isinstance(cv, dict):
                if not _is_effectively_empty(pv):
                    cur_node[k] = _mark_preserved(pv)
                    restored += 1
            else:
                restored += _restore_missing_metrics(cv, pv)
    return restored


def _accumulate_short_histories(data, prev, containers=("economicIndicators",),
                                short=12, cap=60):
    """history 가 `short` 점 미만인 leaf 를 직전 빌드 history 와 합친다(같은 source 일 때만).
    현재 값이 우선, cap 개까지 최신순 유지. Returns: 합친 leaf 수."""
    n = 0
    for ck in containers:
        for grp, leaves in ((data.get(ck) or {}).items()):
            pgrp = ((prev or {}).get(ck) or {}).get(grp) or {}
            if not isinstance(leaves, dict):
                continue
            for key, leaf in leaves.items():
                pleaf = pgrp.get(key)
                if not (isinstance(leaf, dict) and isinstance(pleaf, dict)):
                    continue
                h, ph = leaf.get("history"), pleaf.get("history")
                if not (isinstance(h, dict) and isinstance(ph, dict)) or len(h) >= short:
                    continue
                if leaf.get("source") != pleaf.get("source"):
                    continue
                merged = {**ph, **h}
                if len(merged) > len(h):
                    leaf["history"] = dict(sorted(merged.items())[-cap:])
                    n += 1
    return n


def _preserve_indicators_deep(data, prev, container_keys, fresh_label="이전 빌드 보존(지표)"):
    """지표 컨테이너(economicIndicators 등) 내부를 leaf 단위로 직전 빌드에서 보강.

    _preserve_from_prev(컨테이너 단위) 의 사각지대를 메운다. 컨테이너 전체가
    비면 _preserve_from_prev 가, 일부만 비면 이 함수가 처리한다.

    Returns: 복원된 지표(leaf) 개수.
    """
    if not prev:
        return 0
    total = 0
    for ck in container_keys:
        cur = data.get(ck)
        pcur = prev.get(ck)
        if not isinstance(pcur, dict):
            continue
        if not isinstance(cur, dict):
            # 컨테이너 자체가 통째로 비었으면 직전 것으로 (방어적)
            if not _is_effectively_empty(pcur):
                data[ck] = _mark_preserved(pcur)
                total += 1
            continue
        n = _restore_missing_metrics(cur, pcur)
        if n:
            total += n
            # 소스 라벨에 보강 흔적 남기기 (이미 'preserved' 라벨이면 중복 표기 안 함)
            try:
                src_key = f"{ck}_partial"
                data.setdefault("sources", {}).setdefault(
                    src_key, f"{fresh_label}: {n}개 지표 보강"
                )
            except Exception:
                pass
            log(f"[preserve-deep] {ck}: 누락 지표 {n}개를 직전 빌드 값으로 보강")
    return total


# ============================================================
# 메인 빌드
# ============================================================
def _yield_curve_compare_points(data):
    """수익률곡선 비교점 prev_3m / prev_6m / prev_1y 를 series 에서 계산해 싣는다.

    왜: 화면의 3·6·12개월 비교 버튼은 이 필드가 없어 코드 상수 곡선을 그렸다
    (2026-09-24 감사 F7). series 에 이미 1년치(252점)가 있으니 만들어 넣으면 된다.
    기준은 각 만기의 마지막 관측일에서 N개월 전 이하의 마지막 점. 시계열이 그만큼
    거슬러 올라가지 않으면 None — 없는 점은 비워 둔다(화면이 버튼을 끈다).
    """
    def _back(d, months):
        y, m = d.year, d.month - months
        while m <= 0:
            y, m = y - 1, m + 12
        import calendar as _cal
        return d.replace(year=y, month=m, day=min(d.day, _cal.monthrange(y, m)[1]))

    for cc, yc in (data.get("yieldCurve") or {}).items():
        if not isinstance(yc, dict) or not isinstance(yc.get("series"), list):
            continue
        out = {k: [None] * len(_YC_TERMS) for k in ("prev_3m", "prev_6m", "prev_1y")}
        for srs in yc["series"]:
            t = srs.get("tenor") or srs.get("label")
            if t not in _YC_TERMS:
                continue
            pts = []
            for p in srs.get("data") or []:
                try:
                    pts.append((datetime.strptime(str(p["date"])[:10], "%Y-%m-%d").date(),
                                float(p["value"])))
                except (KeyError, TypeError, ValueError):
                    continue
            pts.sort()
            if len(pts) < 2:
                continue
            last = pts[-1][0]
            for key, months in (("prev_3m", 3), ("prev_6m", 6), ("prev_1y", 12)):
                target = _back(last, months)
                if pts[0][0] > target:
                    continue
                cand = [v for dt, v in pts if dt <= target]
                if cand:
                    out[key][_YC_TERMS.index(t)] = round(cand[-1], 3)
        for k, v in out.items():
            yc[k] = v if any(x is not None for x in v) else None


def _reconcile_history_with_spot(data, now, prev=None):
    """차트 끝점을 실시간 spot 값과 일치시킨다 (공통 보정).

    문제: 카드 헤더의 큰 숫자(spot)와 그 아래/상세 모달의 차트 마지막 점(history close)이
    서로 다른 소스에서 와서 어긋난다. 예) KOSPI spot=8047(KRX 당일)인데 history 마지막은
    7847(yfinance, 며칠 전). 사용자는 "차트와 수치가 맞지 않는다"고 인식한다.

    해결: indices/fx/commodities 모든 시계열의 마지막 점을 그 시장의 거래일 기준으로 spot 과
    동기화. 마지막 점이 그 거래일이면 값 갱신, 더 과거이고 값이 유의미하게 다르면 그 거래일 점 추가.
    칸 이름 = 그 시장의 「마지막으로 열린 장」 날짜(market_dates.session_date, 점검 판 3 1단계 · 결정 2).
    종전엔 한국 날짜(주말만 거름)라 자정~09시에 장 열리기 전 칸이 생겼다(코스피 12-04 칸 = 12/2 종가,
    S&P 12-04 칸 7,373.88 이 뉴욕 12/3 장 두 번째 칸, 닛케이 12/3 종가가 「12-04」 — 2026-12-04 실측).
    - 칸 날짜는 현재가의 원천 시각(srcAt)이 속한 장 — 자정 넘어 받은 전 거래일 값이 새 칸이 되지 않는다.
    - 거래소 지수는 그 시장 거래일보다 뒤 날짜 칸(장 열리기 전 칸)을 지우고, 원천 일봉이 빠뜨린 칸은 직전 빌드에서 잇는다.
      환율 · 원자재는 원천마다 경계가 달라 지우지 않는다. 규칙 본체는 market_dates.reconcile_history(merge_newer 와 공유).
    모든 카드/상세 차트가 data.history 를 공유하므로 이 한 번의 보정이 전 차트에 일괄 적용된다.
    """
    import market_dates
    synced, pruned = market_dates.reconcile_history(data, now, prev)
    if synced or pruned:
        log(f"[reconcile] 차트 끝점 ↔ spot 동기화: {synced}개 시계열, 장 전 칸 {pruned}개 지움 (시장별 거래일)")
        data.setdefault("diagnostics", {})["historySpotSynced"] = synced
    return synced


SOURCE_ALERT_RUNS = 100   # 풀 런 약 3일치 — 이만큼 연달아 전부 실패하면 제외 후보로 한 번 알린다
SOURCE_EARLY_RUNS = 10    # 풀 런 약 반나절 — 이만큼 연달아 전부 실패하고 직전 값으로 이은 잎이 있으면 먼저 한 번 알린다(S5)
# 조기 알림은 거시 · 부동산 잎을 채우는 원천만 — 예비 중계(allorigins · investing · 자체 프록시)는 늘 실패해도 잎이 안 낡는다
SOURCE_EARLY_HOSTS = frozenset({
    "api.stlouisfed.org", "api.db.nomics.world", "ecos.bok.or.kr", "kosis.kr", "www.reb.or.kr", "openapi.reb.or.kr",
    "data-api.ecb.europa.eu", "www.ecb.europa.eu", "ec.europa.eu", "sdmx.oecd.org", "www.ons.gov.uk",
    "www.bankofengland.co.uk", "www.boj.or.jp", "www.stat-search.boj.or.jp", "www.sca.isr.umich.edu",
    "en.sse.net.cn", "mods.go.kr", "oapi.koreaexim.go.kr", "tradingeconomics.com",
})


# 열 번 넘게 이어 실패하면 하루 한 번만 묻는 보조 출처(2026-12-29) — 값이 없어도 화면의 본 값이 낡지 않는 곳만 적는다.
# 나스닥 일정은 부를 때마다 15초씩 네 번 기다렸다. KRX · 네이버 · ECOS 같은 본 원천은 넣지 말 것 — 주말 점검 뒤 월요일 첫 런에
# 한 번 더 실패하면 그날 자료를 통째로 못 받는다.
SOURCE_REST_HOSTS = frozenset({"api.nasdaq.com", "api.allorigins.win", "kr.investing.com"})
SOURCE_ALERT_DAYS = 3     # 하루 한 번만 묻는 출처는 횟수가 느리게 는다 — 날 수로도 제외 후보를 알린다


def _resting_hosts(prev_ss, now):
    """직전 기록에서 SOURCE_EARLY_RUNS 번 넘게 이어 실패했고 오늘(KST) 이미 물은 보조 출처 — 이번 런은 쉰다."""
    out = set()
    for host in SOURCE_REST_HOSTS:
        rec = (prev_ss or {}).get(host) or {}
        if (rec.get("consecutiveFailRuns") or 0) >= SOURCE_EARLY_RUNS \
                and str(rec.get("lastCallAt") or "")[:10] == now.strftime("%Y-%m-%d"):
            out.add(host)
    return out


# 수집에서 뺀 호스트(2026-11-04) — 풋콜비율 CBOE · 늘 실패하던 공개 프록시 둘 · investing 영문판 · R-ONE 옛 API
_RETIRED_HOSTS = {"cdn.cboe.com", "corsproxy.io", "api.codetabs.com", "www.investing.com", "openapi.reb.or.kr"}


def _source_status(snapshot, prev_ss, now=None):
    """호스트별 이번 런 기록 + 연속 전면 실패 런 수(consecutiveFailRuns)와 그 실패가 시작된 때(failSince).

    이번 런에 한 번도 안 부른 호스트(일일 런 전용 등)는 증거가 없으니 직전 기록을 그대로 둔다 —
    0 으로 되돌리면 일일 전용 원천은 영영 누적되지 않는다. alertedAt 은 실패가 이어지는 동안만
    이어받아, 회복 뒤 다시 죽으면 한 번 더 알린다.
    수집 코드에서 뺀 호스트(_RETIRED_HOSTS)는 기록째 지운다 — 안 부르니 직전 기록이 영원히 「1,060런 연속 실패」로 남았다.
    """
    prev_ss = prev_ss if isinstance(prev_ss, dict) else {}
    now_s = (now or datetime.now(KST)).isoformat(timespec="seconds")
    out = {}
    for host in sorted(set(snapshot) | set(prev_ss)):
        if host in _RETIRED_HOSTS:
            continue
        st, p = snapshot.get(host), prev_ss.get(host) or {}
        if not st or not st.get("calls"):
            out[host] = p
            continue
        streak = (p.get("consecutiveFailRuns") or 0) + 1 if st["fails"] >= st["calls"] else 0
        rec = {"calls": st["calls"], "fails": st["fails"],
               "lastCallAt": st.get("lastCallAt"),
               "lastOkAt": st.get("lastOkAt") or p.get("lastOkAt"),
               "lastError": (st.get("lastError") or "")[:120] or None,
               "consecutiveFailRuns": streak}
        if streak:                # 예전 기록엔 시작 때가 없다 — 마지막 성공, 없으면 마지막으로 물은 때로 잡는다(실제보다 늦게 잡힐 뿐 이르지 않다)
            rec["failSince"] = p.get("failSince") or (p.get("consecutiveFailRuns") and (p.get("lastOkAt") or p.get("lastCallAt"))) or now_s
        if streak and p.get("alertedAt"):
            rec["alertedAt"] = p["alertedAt"]
        if streak and p.get("earlyAlertedAt"):
            rec["earlyAlertedAt"] = p["earlyAlertedAt"]
        elif not streak and (p.get("earlyAlertedAt") or p.get("recoverPending")):
            rec["recoverPending"] = p.get("earlyAlertedAt") or p.get("recoverPending")   # 회복 한 줄을 아직 못 냈다
        out[host] = rec
    return out


def _count_preserved(data):
    """직전 값으로 이어 쓴 잎(preserved: true) 수 — 원천이 죽어 값이 낡아 가는 중인지 본다."""
    n = 0
    for ck in ("economicIndicators", "realestate"):
        for leaves in ((data or {}).get(ck) or {}).values():
            if isinstance(leaves, dict):
                n += sum(1 for v in leaves.values() if isinstance(v, dict) and v.get("preserved") is True)
    return n


def _fail_days(rec, now):
    """이어진 실패가 시작된 지 며칠째인가(failSince 가 없으면 0)."""
    try:
        return (now - datetime.fromisoformat(str(rec.get("failSince")))).days
    except (TypeError, ValueError):
        return 0


def _alert_dead_sources(ss, preserved_n=0, now=None):
    """원천 실패를 #시스템 채널로 알린다(웹훅 미설정이면 조용히 넘어가고 다음 런에 다시 시도 — 전송이 성공했을 때만 표식을 찍는다).
    - 연속 전면 실패 SOURCE_EARLY_RUNS(10) 이상 + 직전 값으로 이은 잎이 있으면 먼저 한 번(earlyAlertedAt, 한 번의 연속 실패당).
    - 그 알림을 냈던 원천이 다시 응답하면 「✅ 회복」 한 줄(recoverPending → 보낸 뒤 지움, watchdog check_recovered 와 같은 뜻).
    - SOURCE_ALERT_RUNS(100) 이상이거나, 10번 넘게 이어지며 SOURCE_ALERT_DAYS(3)일이 지났으면 제외 후보 알림(alertedAt)."""
    def send(msg):
        try:
            import notify_discord
            return bool(notify_discord.system(msg))
        except Exception:
            return False
    at = now or datetime.now(KST)
    now = at.isoformat(timespec="seconds")
    for host, rec in ss.items():
        streak = rec.get("consecutiveFailRuns") or 0
        if rec.get("recoverPending") and not streak:
            if send(f"✅ 회복 — 원천 {host} 다시 응답한다"):
                rec.pop("recoverPending", None)
        if (host in SOURCE_EARLY_HOSTS and SOURCE_EARLY_RUNS <= streak and preserved_n > 0
                and not rec.get("earlyAlertedAt")):
            if send(f"원천 {host} 연속 {streak}번 실패 — 직전 값으로 이은 지표 {preserved_n}개 (마지막 오류: {rec.get('lastError') or '—'})"):
                rec["earlyAlertedAt"] = now
        gone = streak >= SOURCE_ALERT_RUNS or (streak >= SOURCE_EARLY_RUNS and _fail_days(rec, at) >= SOURCE_ALERT_DAYS)
        if not gone or rec.get("alertedAt"):
            continue
        if send(f"원천 {host} 3일 이상 연속 실패 — 제외 후보 (마지막 오류: {rec.get('lastError') or '—'})"):
            rec["alertedAt"] = now


def _pykrx_runs(prev_runs, ok):
    """pykrx 가용 누계 {ok, fail} 에 이번 런 1회를 더한다(직전 값이 없거나 깨졌으면 0부터)."""
    p = prev_runs if isinstance(prev_runs, dict) else {}
    return {"ok": int(p.get("ok") or 0) + bool(ok), "fail": int(p.get("fail") or 0) + (not ok)}


# 해외지수 대조 — 네이버 세계 증시의 지수 코드(키 없는 공개 조회)
_NAVER_WORLD = {"^GSPC": ".INX", "^IXIC": ".IXIC", "^N225": ".N225", "000001.SS": ".SSEC",
                "^SOX": ".SOX", "^HSI": ".HSI"}


def _naver_world_quotes(syms):
    """{야후 심볼: {price, change_pct}} — 못 받은 지수는 빠진다."""
    out = {}
    for sym in syms:
        code = _NAVER_WORLD.get(sym)
        if not code:
            continue
        try:
            d = requests.get(f"https://api.stock.naver.com/index/{code}/basic",
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=10).json()
            out[sym] = {"price": float(str(d["closePrice"]).replace(",", "")),
                        "change_pct": float(str(d.get("fluctuationsRatio") or 0).replace(",", ""))}
        except Exception as e:
            log(f"[naver-world] {code}: {type(e).__name__}")
    return out


def _cross_check_indices(data, intl_indices):
    """해외지수 대조(A11) — 네이버 세계 증시와(풀 런) Twelve Data(키가 있을 때)를 화면 값과 견줘 diagnostics.indexCross 에만 싣는다.
    화면에 보이는 지수 값은 채우지 않는다 — 못 받은 지수는 직전 값(stale)이나 빈 칸 그대로다."""
    idx = data.get("indices") or {}
    yq = {sym: idx[name] for name, sym in intl_indices.items() if idx.get(name) and not idx[name].get("stale")}
    cross = twelvedata.cross_check(yq, _naver_world_quotes(yq), key="naver")
    if twelvedata.enabled():          # 무료 일 800크레딧 · 심볼 1개 = 1크레딧, 런당 한 번
        cross += twelvedata.cross_check(yq, twelvedata.quote(list(intl_indices.values()), log=log) or {})
    if cross:
        data.setdefault("diagnostics", {})["indexCross"] = cross


def build_data():
    now = datetime.now(KST)
    prev = _load_prev_data("data.json")
    if prev:
        log(f"[prev-data] 이전 빌드 로드 OK (lastUpdated={prev.get('lastUpdated','')[:16]})")
    _kr_floor_set(prev)
    requests.rest = _resting_hosts(((prev or {}).get("diagnostics") or {}).get("sourceStatus"), now)
    net_count.set_gate(lambda host: host in requests.rest)
    if requests.rest:
        log(f"[rest] 오래 답이 없어 오늘은 더 묻지 않는 출처: {sorted(requests.rest)}")
    _macro = _macro_lane_plan(prev)
    log(f"[lane] 거시 묶음 이번 런 수집: {sorted(_macro) or '없음'} (FETCH_MACRO={os.environ.get('FETCH_MACRO', '1')})")
    data = {
        "lastUpdated": now.isoformat(),
        "sources": {},
        "fx": {},
        "indices": {},
        "commodities": {},
        "stockMovers": {},
        "etfMovers": {},
        "investorTrading": {},
        "freight": {},  # 해상 운임지수 (SCFI/CCFI/BDI 계열)
        "economicIndicators": {},
        "realestate": {},
        "yieldCurve": {},
        "history": {},
        "sentiment": {},  # 시장 분위기 추가 지표 (VKOSPI 등)
    }
    # 다른 구간에 기대지 않는 묶음은 지금 시작해 두고, 값은 아래 종전 자리에서 꺼내 쓴다(실측 2026-12-23: 부동산원만 98초)
    ahead = Ahead(log)
    ahead.start("rone", [fetch_realestate_kr] if "rone" in _macro and REALESTATE_API_KEY else [], 240)
    ahead.start("fred", [fetch_fred_economic_indicators, *([fetch_fred_realestate_us] if "fredre" in _macro else []),
                         fetch_fred_yield_curve_us, *([fetch_fred_intl_indicators] if "intl" in _macro else [])]
                if FRED_API_KEY else [], 240)
    ahead.start("metal", [fetch_freight_indices, fetch_lme_inventory], 90)
    ahead.start("news", [fetch_news_all_feeds], 240)

    # ── 환율 ────────────────────────────────────────────────
    spot = fetch_fx_spot()
    if spot:
        data["sources"]["fx"] = "open.er-api.com + yfinance"
        data["fx"] = {k: {"rate": v, "change": None} for k, v in spot.items()}   # 등락은 기준가를 확인한 쌍만 채운다
        # open.er-api 무료 플랜은 '일 1회' 갱신이라 장중 환율 변동을 반영하지 못한다.
        # (실측 2026-06-11: er-api 1,522.5 vs 실제 장중 1,531 — 대시보드·카카오 본문이
        #  차트/실제와 어긋난 원인.) Yahoo 라이브 시세가 있으면 환율 값 자체도 교체한다.
        for pair, sym in [("USDKRW", "USDKRW=X"), ("EURUSD", "EURUSD=X"), ("USDJPY", "USDJPY=X")]:
            q = fetch_yf(sym)
            chg = q["change"] if q else None
            # 라이브 환율 채택 — er-api 값 대비 ±5% 초과 차이는 심볼 이상치로 보고 유지.
            # 자릿수는 fetch_yf 가 심볼별로 맞춘다(_px_digits — 유로·달러는 소수 4자리).
            live = False
            if q and q.get("price"):
                old = data["fx"][pair].get("rate")
                if old and abs(q["price"] / old - 1) < 0.05:
                    data["fx"][pair]["rate"], live = q["price"], True
            data["fx"][pair]["change"] = chg
            _put_base(data["fx"][pair], q if live else None)
            if live and q.get("srcAt"):
                data["fx"][pair]["srcAt"] = q["srcAt"]   # 값을 Yahoo 로 바꾼 칸만 — er-api 값이 남았으면 Yahoo 시각을 붙이지 않는다
            elif _ERAPI_AT[0] and data["fx"][pair].get("rate") == spot.get(pair):
                data["fx"][pair]["srcAt"] = _ERAPI_AT[0]   # er-api 값이 남은 칸 = er-api 시각(점검 판 3 6단계 — 원천 시각 없는 잎 해소)
            else:
                data["fx"][pair].pop("srcAt", None)
            log(f"[FX] {pair}: {data['fx'][pair]['rate']} ({'—' if chg is None else format(chg, '+.2f') + '%'})")
        # 교차 환율(EURKRW/JPYKRW)도 라이브 USDKRW 기준으로 재계산해 일관성 유지 — 값 · 시각은 아래 _fx_cross
        # (등락률은 그 쌍의 Yahoo 값을 받았을 때만 — 다리 등락률의 합 · 차는 기준 시각이 달라 쓰지 않는다)
        _fx_cross(data["fx"], fetch_yf("EURKRW=X"), fetch_yf("JPYKRW=X"))
    else:
        # 환율 소스 전멸 — 직전 값을 stale 로. 직전도 없으면 비워 두고 validate 가 커밋을 막는다.
        _fx_prev = {k: _prev_spot(prev, "fx", k) for k in ("USDKRW", "EURKRW", "JPYKRW", "EURUSD", "USDJPY")}
        data["fx"] = {k: v for k, v in _fx_prev.items() if v}
        data["sources"]["fx"] = "이전 빌드 보존(환율 소스 전멸)" if data["fx"] else "수집 실패"
    log(f"[FX] USDKRW={data['fx'].get('USDKRW')}")

    # 토스 고시환율 교차검증 — 수집기가 매시간 받아두는데 소비처가 없었다(2026-08-20 감사 A2).
    # 값을 덮지는 않는다(소스 우선순위 유지); 0.5% 이상 벌어지면 진단에 남겨 이상을 드러낸다.
    try:
        _tfx = ((_toss_snapshot(max_age_hours=6) or {}).get("usdkrw") or {}).get("midRate")
        _cur_fx = (data["fx"].get("USDKRW") or {}).get("rate")
        if _tfx and _cur_fx:
            _diff = round((_cur_fx / _tfx - 1) * 100, 2)
            data.setdefault("diagnostics", {})["fxTossCross"] = {
                "toss": _tfx, "site": _cur_fx, "diffPct": _diff}
            if abs(_diff) >= 0.5:
                log(f"[FX] ⚠ 토스 고시환율과 {_diff:+.2f}% 괴리 (토스 {_tfx} vs 채택 {_cur_fx})")
    except Exception as e:
        log(f"[FX] 토스 교차검증 오류(무시): {e}")

    # ── 한국 지수·등락상위 (토스증권 Open API — 최우선) ────────
    # 아래 KRX/pykrx/네이버 체인보다 먼저 채운다. 각 블록은 '이미 값이 있으면 건너뜀'
    # 구조라, 토스가 성공하면 자동으로 하위 소스가 생략되고 실패하면 종전대로 흐른다.
    _tg = _tl = None
    if toss_api.enabled():
        for _name, _q in fetch_toss_kr_indices().items():
            data["indices"][_name] = _q
            data["sources"].setdefault("indices_kr", "토스증권 Open API")
        try:
            _tg, _tl = fetch_toss_stock_movers(top_n=10)
        except Exception as e:
            log(f"[TOSS] 등락상위 오류: {e}")
    # 러너에서 직접 호출이 막히면(허용 IP) PC 수집기 스냅샷의 등락상위를 쓴다.
    # 단 '오늘 자' 목록일 때만 — 어제 상한가를 오늘 화면에 올리면 그게 곧 오답이다.
    if not (_tg or _tl):
        _today = _kr_session_date()
        _tg, _tl = _snapshot_kospi_movers(_toss_snapshot(), _today)
        if _tg or _tl:
            log(f"[TOSS] 등락상위 — PC 스냅샷 사용(거래일 {_today})")
    if _is_valid_mover_list(_tg, allow_extreme=True):
        data["stockMovers"]["kospiGainers"] = _tg
        data["sources"]["stockMovers"] = "토스증권 Open API"
    if _is_valid_mover_list(_tl, allow_extreme=True):
        data["stockMovers"]["kospiLosers"] = _tl
        data["sources"].setdefault("stockMovers", "토스증권 Open API")
    # 코스닥도 같은 스냅샷에서(오늘 거래일 목록만). 안 그러면 _krx_a19 가 KRX 전일 확정치로 채워
    # 장중 내내 전 거래일 목록이 뜬다(2026-12-03 실측). 스냅샷이 없으면 아래 A19 가 종전대로 채운다.
    _kg, _kl = _snapshot_movers(_toss_snapshot(), _kr_session_date(), "KOSDAQ")
    for _key, _rows in (("kosdaqGainers", _kg), ("kosdaqLosers", _kl)):
        if _is_valid_mover_list(_rows, allow_extreme=True):
            data["stockMovers"][_key] = _rows
            data["sources"][f"stockMovers.{_key}"] = _TOSS_SRC
    if not toss_api.enabled():
        log("[TOSS] TOSS_CLIENT_ID/SECRET 미설정 — 기존 소스 체인 사용")

    # 지수 스냅샷 폴백 — movers·국고채·투자자와 달리 지수만 이 폴백이 빠져 있었다
    # (수집기가 매시간 받아둔 토스 공식 값이 소비처 없이 버려짐, 2026-08-20 감사 A1).
    # 등락률(change)의 기준가는 당일이라야 맞으므로 asOf==오늘 + 12시간 이내만 채택.
    if "KOSPI" not in data["indices"] or "KOSDAQ" not in data["indices"]:
        _snap_idx = (_toss_snapshot(max_age_hours=12) or {}).get("indices") or {}
        _today = datetime.now(KST).strftime("%Y-%m-%d")   # 지수 스냅샷은 KST 오늘 것만 — 자정 넘어 직전 거래일 스냅샷(토스 등락 기준)이 공식 체인보다 먼저 서지 않게
        for _name in ("KOSPI", "KOSDAQ"):
            _e = _snap_idx.get(_name)
            if _name not in data["indices"] and _e and _e.get("asOf") == _today \
                    and _e.get("price"):
                data["indices"][_name] = {"price": _e["price"], "change": _e.get("change"), "as_of": _today}
                _snap_at = (_toss_snapshot(max_age_hours=12) or {}).get("generatedAt")
                if _snap_at:
                    data["indices"][_name]["srcAt"] = _snap_at     # 스냅샷을 만든 시각 = 토스 값의 시각
                data["sources"].setdefault("indices_kr", "토스증권 Open API (PC 스냅샷)")
                log(f"[TOSS] {_name} — PC 스냅샷 사용({_e['price']}, {_e.get('change', 0):+.2f}%)")

    # ETF 등락상위 — 토스 랭킹에서 분리 수집한 스냅샷(당일분만). 실패 시 아래
    # KRX/pykrx/네이버 체인이 종전대로 채운다.
    _snap_etf = (_toss_snapshot() or {}).get("etfMovers") or {}
    _today_etf = _kr_session_date()
    _fresh_etf = lambda rows: rows and all(r.get("as_of") == _today_etf for r in rows)
    if _fresh_etf(_snap_etf.get("etfGainers")):
        data["etfMovers"]["etfGainers"] = _snap_etf["etfGainers"]
        data["sources"]["etfMovers"] = "토스증권 Open API"
    if _fresh_etf(_snap_etf.get("etfLosers")):
        data["etfMovers"]["etfLosers"] = _snap_etf["etfLosers"]
        data["sources"].setdefault("etfMovers", "토스증권 Open API")

    # ── 한국 지수 (KRX 공식) ──────────────────────────────────
    krx_available = _kr_daily_ready()
    _krx_idx_ok = False          # 라벨은 '키가 있나'가 아니라 'KRX 가 실제로 채웠나'로 정한다
    if krx_available:
        log("[KRX] 일별 확정치 원천 있음 → 한국 지수·원자재는 KRX OpenAPI, 답이 없으면 금융위 시세정보")
        # ⚠ 토스가 이미 채웠으면 덮어쓰지 않는다 — KRX OpenAPI 는 전일 확정치(일봉)라
        #   장중에는 토스 실시간 값보다 낡다.
        #   또 KRX 는 그날 확정치를 다음 날 아침(08시 무렵)에야 낸다 — 그 전엔 fetch_krx_latest 가 하루 앞 날짜를 준다.
        #   그 값(기준일 < 최근 거래일)은 쓰지 않는다(_krx_index_leaf). 2026-12-12 07:07 런이 12-10 값 5,351.09 · +1.71% 로 그날
        #   −5.36% 를 덮었고, 같은 런의 AI 요약이 「12/11(금) … 상승 마감」이라고 썼다.
        _kr_day = _kr_session_date()
        for _name, _ep, _match in (("KOSPI", "/idx/kospi_dd_trd", "코스피"), ("KOSDAQ", "/idx/kosdaq_dd_trd", "코스닥")):
            if _name in data["indices"]:
                continue
            _leaf = _krx_index_leaf(krx_index(_ep, _match), _kr_day, _name)
            if _leaf:
                data["indices"][_name] = _leaf
                _krx_idx_ok = True
                log(f"[KRX] {_name}: {_leaf['price']} ({_leaf['change']:+.2f}%) 기준일 {_leaf['as_of']}")

        # ── KOSPI 상승/하락 Top10 ──
        # pykrx 를 PRIMARY 로 둔다(품질 최고·무인증). KRX OpenAPI 는 pykrx 실패 시에만 보조.
        # (과거엔 KRX OpenAPI 가 1순위였고, vol≈price 로 어긋난 garbage 가 약한 검증을 통과해
        #  'LG전자 +29.9%' 같은 비현실적 상한가 떼가 그대로 표시됐다 — 이제 pykrx 우선 +
        #  강화된 _is_valid_mover_list 로 차단한다.)
        if data["stockMovers"].get("kospiGainers") and data["stockMovers"].get("kospiLosers"):
            pkg = pkl = None            # 토스가 이미 채움 — pykrx 호출 자체를 생략
        else:
            try:
                pkg, pkl = fetch_pykrx_stock_movers(market="KOSPI", top_n=10)
            except Exception as e:
                log(f"[pykrx] 1순위 주식 movers 오류: {e}")
                pkg, pkl = None, None
        if _is_valid_mover_list(pkg) and not data["stockMovers"].get("kospiGainers"):
            data["stockMovers"]["kospiGainers"] = pkg
            data["sources"]["stockMovers"] = "pykrx (KRX 정보데이터시스템)"
        if _is_valid_mover_list(pkl) and not data["stockMovers"].get("kospiLosers"):
            data["stockMovers"]["kospiLosers"] = pkl
            data["sources"].setdefault("stockMovers", "pykrx (KRX 정보데이터시스템)")
        # pykrx 가 비면 KRX OpenAPI 로 보조 (검증 통과분만 채택)
        if not (data["stockMovers"].get("kospiGainers") and data["stockMovers"].get("kospiLosers")):
            gainers, losers = fetch_krx_stock_movers("kospi", top_n=10)
            if _is_valid_mover_list(gainers) and not data["stockMovers"].get("kospiGainers"):
                data["stockMovers"]["kospiGainers"] = gainers
                data["sources"].setdefault("stockMovers", _kr_label("/sto/stk_bydd_trd"))
            elif gainers and not data["stockMovers"].get("kospiGainers"):
                log(f"[KRX] 상승종목 {len(gainers)}건 garbage — 폴백 트리거")
            if _is_valid_mover_list(losers) and not data["stockMovers"].get("kospiLosers"):
                data["stockMovers"]["kospiLosers"] = losers
                data["sources"].setdefault("stockMovers", _kr_label("/sto/stk_bydd_trd"))
            elif losers and not data["stockMovers"].get("kospiLosers"):
                log(f"[KRX] 하락종목 {len(losers)}건 garbage — 폴백 트리거")

        # ETF 상승/하락 Top10 (KRX OpenAPI — 실패 시 이후 pykrx/Naver 폴백)
        # 토스 스냅샷이 이미 채웠으면 건너뛴다(덮어쓰기 방지).
        if not (data["etfMovers"].get("etfGainers") and data["etfMovers"].get("etfLosers")):
            etf_up, etf_down = fetch_krx_etf_movers(top_n=10)
            if etf_up and not data["etfMovers"].get("etfGainers"):
                data["etfMovers"]["etfGainers"] = etf_up
            if etf_down and not data["etfMovers"].get("etfLosers"):
                data["etfMovers"]["etfLosers"] = etf_down
            if data["etfMovers"].get("etfGainers") or data["etfMovers"].get("etfLosers"):
                data["sources"].setdefault("etfMovers", _kr_label("/etp/etf_bydd_trd"))
    else:
        log("[KRX] API 키 없음 — Naver Finance 폴백 시도")

    # ── 코스닥 등락상위·등락 종목 수·코스피 업종 등락 (A19, KRX OpenAPI 전일 확정치) ──
    # 키가 없거나 승인 전(401)이면 호출 없이 직전 값만 잇는다.
    try:
        _krx_a19(data, prev)
    except Exception as e:
        log(f"[KRX] A19 (코스닥 등락상위·등락 종목 수·업종) 오류: {e}")

    # 주식 상승/하락 Top10 — 다중 폴백 (pykrx → KIS → Naver)
    # 우선순위:
    #   1) pykrx: KRX 정보데이터시스템 직접 호출 — 키 없음·차단 없음·품질 최고
    #   2) KIS (KIS_ENABLED=1 인 경우만): 한투 OpenAPI 등락률 순위
    #   3) Naver Finance: m.stock.naver.com 등 다중 CORS 프록시 시도
    def _stock_movers_valid(key):
        items = data["stockMovers"].get(key, [])
        return _is_valid_mover_list(items) if items else False

    # 1) pykrx PRIMARY — 무인증·안정적
    if not _stock_movers_valid("kospiGainers") or not _stock_movers_valid("kospiLosers"):
        try:
            pkg, pkl = fetch_pykrx_stock_movers(market="KOSPI", top_n=10)
            if _is_valid_mover_list(pkg) and not _stock_movers_valid("kospiGainers"):
                data["stockMovers"]["kospiGainers"] = pkg
                data["sources"]["stockMovers"] = "pykrx (KRX 정보데이터시스템)"
            if _is_valid_mover_list(pkl) and not _stock_movers_valid("kospiLosers"):
                data["stockMovers"]["kospiLosers"] = pkl
                if not data["sources"].get("stockMovers"):
                    data["sources"]["stockMovers"] = "pykrx (KRX 정보데이터시스템)"
        except Exception as e:
            log(f"[pykrx] 주식 movers 조회 오류: {e}")

    # 2) KIS — KIS_ENABLED=1 인 경우에만 (카카오톡 알람 차단을 위해 기본 OFF)
    if not _stock_movers_valid("kospiGainers") or not _stock_movers_valid("kospiLosers"):
        if KIS_ENABLED and KIS_APP_KEY and KIS_APP_SECRET:
            try:
                kis_gainers, kis_losers = fetch_kis_stock_movers(top_n=10)
                if _is_valid_mover_list(kis_gainers) and not _stock_movers_valid("kospiGainers"):
                    data["stockMovers"]["kospiGainers"] = kis_gainers
                    data["sources"]["stockMovers"] = "KIS OpenAPI (한국투자증권)"
                if _is_valid_mover_list(kis_losers) and not _stock_movers_valid("kospiLosers"):
                    data["stockMovers"]["kospiLosers"] = kis_losers
            except Exception as e:
                log(f"[KIS] 상승/하락 종목 조회 오류: {e}")

    # 3) Naver Finance — 마지막 폴백 (다중 CORS 프록시)
    if not _stock_movers_valid("kospiGainers") or not _stock_movers_valid("kospiLosers"):
        gainers, losers = fetch_naver_stock_movers(market="kospi", top_n=10)
        if _is_valid_mover_list(gainers) and not _stock_movers_valid("kospiGainers"):
            data["stockMovers"]["kospiGainers"] = gainers
            data["sources"]["stockMovers"] = "Naver Finance"
        if _is_valid_mover_list(losers) and not _stock_movers_valid("kospiLosers"):
            data["stockMovers"]["kospiLosers"] = losers

    # ETF — pykrx 우선, 실패 시 Naver
    if not data["etfMovers"].get("etfGainers") or not data["etfMovers"].get("etfLosers"):
        try:
            peg, pel = fetch_pykrx_etf_movers(top_n=10)
            if peg and not data["etfMovers"].get("etfGainers"):
                data["etfMovers"]["etfGainers"] = peg
                data["sources"]["etfMovers"] = "pykrx (KRX 정보데이터시스템)"
            if pel and not data["etfMovers"].get("etfLosers"):
                data["etfMovers"]["etfLosers"] = pel
                if not data["sources"].get("etfMovers"):
                    data["sources"]["etfMovers"] = "pykrx (KRX 정보데이터시스템)"
        except Exception as e:
            log(f"[pykrx-ETF] 조회 오류: {e}")
    # pykrx 실패 → Naver 폴백
    if not data["etfMovers"].get("etfGainers") or not data["etfMovers"].get("etfLosers"):
        etf_up, etf_down = fetch_naver_etf_movers(top_n=10)
        if etf_up and not data["etfMovers"].get("etfGainers"):
            data["etfMovers"]["etfGainers"] = etf_up
            data["sources"]["etfMovers"] = "Naver Finance"
        if etf_down and not data["etfMovers"].get("etfLosers"):
            data["etfMovers"]["etfLosers"] = etf_down

    # pykrx + Naver 모두 실패 → yfinance 폴백 (주요 한국 ETF 30종)
    if not data["etfMovers"].get("etfGainers") or not data["etfMovers"].get("etfLosers"):
        try:
            yf_up, yf_down = fetch_yf_kr_etf_movers(top_n=10)
            if yf_up and not data["etfMovers"].get("etfGainers"):
                data["etfMovers"]["etfGainers"] = yf_up
                data["sources"]["etfMovers"] = "yfinance (주요 한국 ETF 30종)"
            if yf_down and not data["etfMovers"].get("etfLosers"):
                data["etfMovers"]["etfLosers"] = yf_down
                if not data["sources"].get("etfMovers"):
                    data["sources"]["etfMovers"] = "yfinance (주요 한국 ETF 30종)"
        except Exception as e:
            log(f"[YF-ETF] 폴백 오류: {e}")

    # ── 투자자별 순매매 동향 (외국인/기관/개인) — pykrx 실데이터 ──
    # 이전: 프론트엔드가 Math.random/sin·cos 로 가짜 데이터를 생성했음(=더미).
    # 이제: KRX 정보데이터시스템의 실제 투자자별 거래실적을 서버에서 수집해 data.json 에 싣고,
    #       프론트엔드는 그것만 사용한다(수집 전에는 '수집 중' 안내, 더미 없음).
    try:
        # 토스 공식 우선 — 직전 빌드 시계열과 병합해 400일 길이를 유지한다.
        _prev_daily = ((prev.get("investorTrading") or {}).get("daily")
                       if isinstance(prev, dict) else None)
        inv = fetch_toss_investor_trading(400, _prev_daily)
        if not (inv and inv.get("daily")):
            # PC 스냅샷 폴백 — 날짜가 명시된 시계열이라 나이 제한 없이 병합해도 안전하다.
            _rows = (_toss_snapshot() or {}).get("investorDaily")
            if _rows:
                _m = {r["date"]: r for r in (_prev_daily or []) if r.get("date")}
                _m.update({r["date"]: r for r in _rows if r.get("date")})
                inv = {"daily": [_m[d] for d in sorted(_m)][-400:], "markets": ["KOSPI"],
                       "unit": "억원",
                       "source": "토스증권 Open API (KOSPI 투자자별 매매동향, PC 스냅샷)",
                       "lastFetched": datetime.now(KST).isoformat()}
                log(f"[TOSS] 투자자 동향 — PC 스냅샷 사용({len(inv['daily'])}일)")
        if not (inv and inv.get("daily")):
            inv = fetch_investor_trading()
        if inv and inv.get("daily"):
            inv = _investor_align_portal(inv, _prev_daily)
            try:                                             # 코스닥 — 실패해도 코스피 수집은 그대로
                _kq = _investor_kosdaq(((prev.get("investorTrading") or {}).get("kosdaq")
                                        if isinstance(prev, dict) else None),
                                       [r["date"] for r in inv["daily"]])
                if _kq:
                    inv["kosdaq"] = _kq
            except Exception as e:                           # noqa: BLE001
                log(f"[투자자] 코스닥 수집 오류: {e}")
            data["investorTrading"] = inv
            data["sources"]["investorTrading"] = inv.get("source", "pykrx")
        else:
            log("[투자자] 실데이터 미수집 — investorTrading 비움 (프론트 '수집 중' 표시)")
    except Exception as e:
        log(f"[투자자] 수집 오류: {e}")

    # ── 토스 스냅샷 신규 블록 (2026-08-20 기획: 종목 수급·랭킹·캘린더) ─────────
    # 전부 스냅샷 전용 — CI 는 토스를 직접 못 부른다(IP 허용목록). 실패/부재 시
    # 해당 필드가 비고 프론트가 위젯을 숨긴다(폴백 소스 없음, 날조 금지).
    try:
        _snap = _toss_snapshot() or {}
        _gen = _snap.get("generatedAt")
        # 종목별 수급(투자자 순매수·공매도·신용·대차·프로그램·경보) — 레코드마다
        # 날짜가 있어 나이 제한 없이 싣는다(투자자 시계열과 같은 논리).
        _flows = _snap.get("stockData")
        if _flows:
            data["stockFlows"] = {"items": _flows, "generatedAt": _gen,
                                  "source": "토스증권 Open API (PC 스냅샷)"}
            data["sources"]["stockFlows"] = "토스증권 Open API (종목별 수급, PC 스냅샷)"
            log(f"[TOSS] 종목 수급 {len(_flows)}종목")
        # 거래대금·토스 체결 랭킹 — 순위는 낡으면 오답이라 당일분만.
        _rk = _snap.get("rankings") or {}
        _today_rk = _kr_session_date()
        _rk_fresh = {k: v for k, v in _rk.items()
                     if v and all(r.get("as_of") == _today_rk for r in v)}
        if _rk_fresh:
            data["rankingsKr"] = {**_rk_fresh, "as_of": _today_rk,
                                  "source": "토스증권 Open API"}
            data["sources"]["rankingsKr"] = "토스증권 Open API (거래대금·토스 체결 랭킹)"
            log(f"[TOSS] 랭킹 {list(_rk_fresh)}")
        # 국내 영업일 캘린더 — 발송 게이트·프론트 참고용. 날짜가 명시돼 있어 그대로 싣는다.
        _cal = _snap.get("marketCalendarKr")
        if _cal:
            data["marketCalendarKr"] = {**_cal, "generatedAt": _gen}
    except Exception as e:
        log(f"[TOSS] 신규 블록 소비 오류: {e}")

    # ── KRX 보기 확장 · 배당·실적 일정(2026-10, 기획 v4 9장 후보 2·3) ─────────────────────
    # 토스 랭킹 블록(위)이 rankingsKr 을 통째로 만든 뒤에 붙여야 덮이지 않는다. 둘 다 보존을 스스로 한다
    # (아래 _preserve_from_prev 목록에 넣지 않는다 — 넣으면 '비어 있음' 판정이 52주 축적 중 빈칸을 옛 목록으로 채운다).
    _daily_run = os.environ.get("AV_FETCH_FULL", "").strip() in ("1", "true", "yes")
    try:
        _krx_rankings(data, prev, daily=_daily_run)
    except Exception as e:
        log(f"[KRX] 순위 확장 오류: {e} — 직전 KRX 목록을 잇는다")
        for _k in ("marketCap", "volume", "high52", "low52"):
            _pv = ((prev or {}).get("rankingsKr") or {}).get(_k)
            if isinstance(_pv, dict) and not (data.get("rankingsKr") or {}).get(_k):
                data.setdefault("rankingsKr", {})[_k] = _mark_preserved(_pv)
    try:
        _corp_events_step(data, prev, daily=_daily_run)
    except Exception as e:
        log(f"[DART] 배당·실적 일정 오류: {_scrub_err(e)} — 직전 블록을 잇는다")
        if isinstance((prev or {}).get("corpEvents"), dict) and "corpEvents" not in data:
            data["corpEvents"] = _mark_preserved(prev["corpEvents"])
    # 종목 「왜 움직였나」(계약 C4) — 만드는 곳은 이 뒤의 scripts/stock_reasons.py(장 서는 날 08~20시 풀 런)다. 여기서는 잇기만 한다:
    # 안 이으면 20시 뒤 · 휴장일 풀 런마다 키가 사라진다. 묶음(home.reasons)은 at 이 오늘인 것만 싣는다.
    # 이어 씀 표식 preserved_reason(설계상 잇기 — 실패 아님, 판정표가 「이어 씀(n시간)」으로 보인다). stock_reasons.py 가 새로 만들면 블록째 바뀌어 표식이 빠진다.
    for _k in ("stockNews", "stockReasons"):
        if isinstance((prev or {}).get(_k), dict):
            data[_k] = dict(prev[_k], preserved_reason="carry")

    # ── 해상 운임지수(운송): SCFI/CCFI/BDI 등 — 네이버 시장지표 best-effort ──
    # 실패 시 직전 빌드의 freight 를 보존(있으면) → 일시 실패에도 마지막 값 유지.
    try:
        fr = ahead.take(fetch_freight_indices)
        if fr and fr.get("items"):
            data["freight"] = fr
            data["sources"]["freight"] = fr.get("source", "Naver 시장지표")
        else:
            prev_fr = (prev.get("freight") or {}) if isinstance(prev, dict) else {}
            if prev_fr.get("items"):
                data["freight"] = _mark_preserved(prev_fr)     # 이어 씀 표식(점검 7단계) — 판정표가 「이어 씀(n시간)」으로 보인다
                log(f"[운임] 신규 수집 실패 — 직전 빌드 보존({len(prev_fr['items'])}건)")
            else:
                log("[운임] 미수집 — freight 비움 (프론트 '수집 중' + 네이버 링크)")
    except Exception as e:
        log(f"[운임] 수집 오류: {e}")

    # LME 금속 창고 재고 — 원자재 탭 '금속 재고' 위젯 소비(data.lmeInventory.data).
    # 종전에는 수집기가 없어 하드코딩 스냅샷 고정이었다(2026-08 감사). freight 와 동일한
    # 직전 빌드 보존 패턴.
    try:
        lme = ahead.take(fetch_lme_inventory)
        if lme and lme.get("data"):
            data["lmeInventory"] = lme
            data["sources"]["lmeInventory"] = lme.get("source", "westmetall.com (LME)")
        else:
            prev_lme = (prev.get("lmeInventory") or {}) if isinstance(prev, dict) else {}
            if prev_lme.get("data"):
                data["lmeInventory"] = _mark_preserved(prev_lme)
                log("[LME] 신규 수집 실패 — 직전 빌드 보존")
            else:
                log("[LME] 미수집 — 프론트는 정적 스냅샷 표시")
    except Exception as e:
        log(f"[LME] 수집 오류: {e}")

    # 진단 정보 — 어떤 소스가 성공/실패했는지 frontend 에서 표시 가능
    data.setdefault("diagnostics", {})
    data["diagnostics"]["stockMoversSource"] = data["sources"].get("stockMovers", "FAILED")
    data["diagnostics"]["etfMoversSource"]   = data["sources"].get("etfMovers",   "FAILED")
    data["diagnostics"]["investorTradingDays"] = len((data.get("investorTrading") or {}).get("daily", []))
    # 포털(네이버) ↔ 토스 교차검증 불일치 일수 — 알림은 불일치일에도 네이버 값을 「검증 안 됨」으로 싣는다(_verified_investor, 2026-12-11 D2).
    _xc = (data.get("investorTrading") or {}).get("crossCheck") or []
    if _xc:
        _ua = sum(1 for c in _xc if c.get("verified") == "unavailable")
        data["diagnostics"]["investorCrossChecked"] = len(_xc) - _ua   # 실제로 대조한 날만 — 일치율 분모
        data["diagnostics"]["investorCrossMismatch"] = sum(1 for c in _xc if c.get("gross"))
        data["diagnostics"]["investorCrossUnavailable"] = _ua
    data["diagnostics"]["kisEnabled"]        = KIS_ENABLED
    data["diagnostics"]["pykrxAvailable"]    = _PYKRX_AVAILABLE
    data["diagnostics"]["krxLoginAvailable"] = _KRX_LOGIN_AVAILABLE
    data["diagnostics"]["krxLoggedIn"] = _KRX_LOGGED_IN            # 계정이 있는 것과 로그인 된 것은 다르다(2026-11-04)
    data["diagnostics"]["krxLoginTrace"] = [list(t) for t in KRX_LOGIN_TRACE][-3:]
    # pykrx 가용률(런 누계, A17) — import 성공은 거의 늘 True 라 신호가 안 된다(KRX 로그인 거부 시
    # 빈 응답). 이번 런에 KRX 확정 수급(krxDaily)을 실제로 받았으면 ok. 직전 누계에 더한다.
    data["diagnostics"]["pykrxRuns"] = _pykrx_runs(
        ((prev or {}).get("diagnostics") or {}).get("pykrxRuns"),
        bool(_PYKRX_AVAILABLE and (data.get("investorTrading") or {}).get("krxDaily")))
    # diagnostics.toss 는 sources 라벨을 스캔하므로 **모든 소스 대입이 끝난 뒤**
    # (build_data 말미)에 계산한다 — 여기서 부르면 이 지점 이후에 설정되는
    # yieldCurve_kr 등이 supplied 에서 영영 빠진다(2026-08-20 감사 B1).

    # 신선도 계약(dataHealth)은 여기서 계산하지 않는다 — validate_data.py 가 커밋 직전에
    # 재계산해 되쓴다. 이 자리(수집 중간)에서 계산했을 때 economicIndicators/history/news/
    # preserve 가 전부 이 뒤에 대입되어 판정 대상이 4개 블록뿐이었다(2026-08 감사).
    # 투자자별 순매매가 비었을 때 프론트가 사용자에게 보여줄 사유.
    # 이제 무인증 Naver 폴백이 있어, 비어있으면 두 소스(KRX/Naver) 모두 일시 실패한 상황.
    if not (data.get("investorTrading") or {}).get("daily"):
        data["diagnostics"]["investorTradingReason"] = (
            "투자자별 순매매 데이터를 실시간으로 불러오는 중입니다… (서버가 차단된 경우 대시보드가 "
            "브라우저에서 네이버 금융을 통해 직접 가져옵니다). 서버측 전체 시계열을 원하면 "
            "Secrets 에 KRX_ID/KRX_PW(무료 data.krx.co.kr 계정, KRX API)를 등록하거나, "
            "한국투자증권 API 사용 시 KIS_APP_KEY/KIS_APP_SECRET 등록 + 변수 KIS_ENABLED=1 로 설정하세요."
        )

    # ── 한국 지수 yfinance 폴백 ───────────────────────────────
    # ⚠️ pykrx·yfinance 동시 실패 시 직전 값을 change=None·stale 로 되살린다(날조 방지 —
    #    SOX 선례와 같은 원칙). 종전처럼 change:0.0 을 그대로 넣으면 market_halts 의 have_index 가
    #    항상 True 가 되어 stale 가드가 영구 사문화된다 — 실제 -10% 폭락 + 수집장애가 겹치면
    #    서킷브레이커 미감지인데 데이터는 멀쩡한 척 위장하는 최악 조합. price 는 프론트 표시용 유지.
    # 장 밖에서는 마지막 거래일 값 하나만 잇는다 — 직전 빌드 잎이 이미 그 거래일(as_of) 값이면 그대로(_kr_index_carry).
    # 종전엔 런마다 원천이 바뀌어(경량 런 Yahoo · 풀 런 KRX · 네이버) 휴장 하루 동안 −5.70 · +1.71 · −5.36% 가 번갈아 떴다.
    _kr_kept = False
    for _name, _sym in (("KOSPI", "^KS11"), ("KOSDAQ", "^KQ11")):
        if _name in data["indices"]:
            continue
        kept = _kr_index_carry(prev, _name)
        if kept:
            data["indices"][_name] = kept
            _kr_kept = True
            log(f"[KR] {_name}: 장 밖 — 마지막 거래일 {kept['as_of']} 값 잇기({kept['price']}, {kept['change']:+.2f}%)")
            continue
        q = fetch_yf(_sym)
        if q:
            data["indices"][_name] = q
            log(f"[yf] {_name}: {q['price']} ({q['change']:+.2f}%) 기준일 {q.get('as_of')}")
        else:
            fb = _prev_spot(prev, "indices", _name)   # change=None → marketHalts.stale
            if fb:
                data["indices"][_name] = fb
            log(f"[yf] {_name}: 수집 실패 — " + ("직전 값 stale 보존" if fb else "직전 값도 없음, 생략"))

    # ── 해외 지수 (yfinance) ──────────────────────────────────
    intl_indices = {
        "SP500":    "^GSPC",
        "NASDAQ":   "^IXIC",
        "Nikkei":   "^N225",
        "Shanghai": "000001.SS",
        "SOX":      "^SOX",   # 필라델피아 반도체지수 — 한국 수출·반도체 사이클 선행 신호
        "HSI":      "^HSI",   # 항셍 — 주식 화면 지수 카드(종전엔 상수 23,500 이 떠 있었다)
    }
    for name, sym in intl_indices.items():
        q = fetch_yf(sym)
        if q:
            data["indices"][name] = q
            log(f"[yf] {name}: {q['price']} ({'등락 보류' if q['change'] is None else format(q['change'], '+.2f') + '%'})")
        else:
            fb = _prev_spot(prev, "indices", name)
            if fb:
                data["indices"][name] = fb
            log(f"[yf] {name}: 수집 실패 — " + ("직전 값 stale 보존" if fb else "생략"))

    _cross_check_indices(data, intl_indices)

    # 출처 라벨 = 실제로 값을 채운 경로. 종전엔 KRX 키 존재만 보고 'KRX OpenAPI' 라 적어,
    # 키가 7일간 전건 401 인데도(2026-09-24 CI 실측) 화면 출처는 KRX 였다.
    _idx_src = ("토스증권 Open API" if data["sources"].get("indices_kr") else
               _kr_label("/idx/kospi_dd_trd", "/idx/kosdaq_dd_trd") if _krx_idx_ok else
               "직전 값(수집 실패)" if (data["indices"].get("KOSPI") or {}).get("stale") else
               "직전 빌드(마지막 거래일 마감 값)" if _kr_kept else "yfinance")
    data["sources"]["indices"] = f"{_idx_src} (KR) + yfinance (해외)"

    # ── 원자재: KRX 금·석유 → yfinance ────────────────────────
    _krx_gold_oil(data, prev, krx_available)

    intl_com = {
        "Gold":      "GC=F",
        "Silver":    "SI=F",
        "Platinum":  "PL=F",
        "Palladium": "PA=F",   # 팔라듐 (NYMEX) — 자동차 촉매 수요 핵심 귀금속
        "Copper":    "HG=F",
        "WTI":       "CL=F",
        "Brent":     "BZ=F",
        "NatGas":    "NG=F",
        # 정유 제품 (NYMEX) — 휘발유/난방유 선물
        "Gasoline":   "RB=F",  # RBOB 휘발유 ($/gal)
        "HeatingOil": "HO=F",  # 난방유 ($/gal)
        # 비철금속 (LME 선물)
        "Aluminum": "ALI=F",
        # 농산물 (시카고 상품거래소 선물) — 사용자 요청에 따라 yfinance ZW=F/ZC=F/ZS=F/ZR=F
        "Wheat":    "ZW=F",
        "Corn":     "ZC=F",
        "Soybean":  "ZS=F",
        "Rice":     "ZR=F",
        # 소프트 원자재 (ICE 선물) — 커피/설탕/코코아
        "Coffee":   "KC=F",    # 커피 (¢/lb)
        "Sugar":    "SB=F",    # 설탕 11호 (¢/lb)
        "Cocoa":    "CC=F",    # 코코아 ($/MT)
    }
    second = _cnbc_second()
    for name, sym in intl_com.items():
        q, why = cnbc_quotes.pick(fetch_yf(sym), second.get(name))
        if why:
            log(f"[CNBC] {name}: {q['price']} ({q['change']:+.2f}%) — {why}")
        if q and q.get("change") is None:               # 값만 있고 등락은 비었다
            data["commodities"][name] = q
            log(f"[yf] {name}: {q['price']} (등락 보류)")
        elif q:
            data["commodities"][name] = q
            log(f"[yf] {name}: {q['price']} ({q['change']:+.2f}%)")
        else:
            fb = _prev_spot(prev, "commodities", name)
            if fb:
                data["commodities"][name] = fb
                log(f"[yf] {name}: 수집 실패 — 직전 값 stale 보존")

    # 출처 라벨 = 이번 런에 실제로 값을 준 원천. 직전 값으로 이은 KRX 금(stale)은 KRX 가 준 값이 아니다.
    _krx_fresh = [k for k in ("GoldKRW", "OilKR") if k in data["commodities"] and not data["commodities"][k].get("stale")]
    data["sources"]["commodities"] = (
        f"{_kr_label('/gen/gold_bydd_trd', '/gen/oil_bydd_trd')} (한국 금·석유) + yfinance (국제·농산물·비철금속)" if _krx_fresh else
        "yfinance (국제·농산물·비철금속) + 한국 금 직전 값(KRX 수집 실패)" if "GoldKRW" in data["commodities"] else
        "yfinance"
    )

    # ── FRED 경제 지표 (미국) ─────────────────────────────────
    if FRED_API_KEY:
        log("[FRED] 미국 경제 지표 수집 시작")
        fred_data = ahead.take(fetch_fred_economic_indicators)
        data["economicIndicators"]["us"] = fred_data
        if "fetch_fred_economic_indicators" not in ahead.late:      # 마감을 넘겼으면 이번 런이 받은 것이 아니다
            data["sources"]["economicIndicators_us"] = "FRED API (stlouisfed.org)"
        # DXY (ICE Dollar Index, 1973=100) — yfinance 로 별도 페치
        # FRED 에는 DXY 가 없고 DTWEXBGS (Broad, 2006=100) 만 있어 값이 다름.
        # 사용자가 마켓에서 보는 "달러 인덱스" 는 DXY 이므로 이를 PRIMARY 로 사용.
        log("[yf-DXY] DXY (DX-Y.NYB) yfinance 페치 시작")
        try:
            dxy_quote = fetch_yf("DX-Y.NYB")
            if dxy_quote and dxy_quote.get("price"):
                # 시계열도 함께
                dxy_hist = fetch_yf_history("DX-Y.NYB", period="5y")
                history_map = {}
                for pt in (dxy_hist or []):
                    history_map[pt["date"]] = pt["close"]
                data["economicIndicators"]["us"]["dxy_idx"] = {
                    "value":  round(dxy_quote["price"], 2),
                    "change": dxy_quote.get("change", 0),
                    # 기간 = 시계열 마지막 날(없을 때만 수집일) — 수집일로 적으면 야후가 멈춰도 판정표가 늘 신선했다
                    "period": (max(history_map) if history_map else datetime.now(KST).strftime("%Y-%m-%d")),
                    "desc":   "달러 인덱스 (DXY, ICE 1973=100)",
                    "source": "yfinance DX-Y.NYB",
                    "history": history_map,
                }
                log(f"[yf-DXY] DXY = {dxy_quote['price']} ({dxy_quote.get('change',0):+.2f}%)")
            else:
                log("[yf-DXY] DX-Y.NYB 응답 없음 — FRED broad_dollar 폴백 유지")
        except Exception as e:
            log(f"[yf-DXY] 오류: {e}")
        # VIX 폴백 — FRED VIXCLS 가 누락/실패한 경우 yfinance ^VIX 로 독립 보강.
        # (VIX 는 사용자가 시장분위기 카드에서 가장 먼저 보는 지표 → 절대 빈 값 방지.)
        # FRED VIXCLS 는 전일 종가(일 1회)라 약간 지연되며, yfinance ^VIX 는 장중
        # 실시간에 가까워 보강값이 더 최신일 수 있다.
        try:
            us_vix = (data["economicIndicators"]["us"].get("vix") or {})
            if us_vix.get("value") is not None:
                _vix_catch_up(us_vix)
            if us_vix.get("value") is None:
                log("[yf-VIX] FRED VIX 누락 → yfinance ^VIX 보강 시도")
                vix_quote = fetch_yf("^VIX")
                if vix_quote and vix_quote.get("price"):
                    vix_hist = fetch_yf_history("^VIX", period="5y")
                    vix_hist_map = {}
                    for pt in (vix_hist or []):
                        if pt.get("close") and pt["close"] > 0:
                            vix_hist_map[pt["date"]] = round(pt["close"], 2)
                    data["economicIndicators"]["us"]["vix"] = {
                        "value":  round(vix_quote["price"], 2),
                        "change": vix_quote.get("change", 0),
                        "period": max(vix_hist_map) if vix_hist_map else None,   # 마지막 일봉 날짜 — 수집일이 아니다
                        "desc":   "VIX 변동성 지수",
                        "source": "yfinance ^VIX",
                        "history": vix_hist_map,
                    }
                    log(f"[yf-VIX] VIX = {vix_quote['price']} ({vix_quote.get('change',0):+.2f}%)")
                else:
                    log("[yf-VIX] ^VIX 응답 없음 — preserve 로 직전 값 복원 예정")
        except Exception as e:
            log(f"[yf-VIX] 오류: {e}")
        # 미국 부동산 지표
        log("[FRED] 미국 부동산 지표 수집 시작")
        re_us_data = ahead.take(fetch_fred_realestate_us) if "fredre" in _macro else {}
        _accumulate_history(re_us_data, (((prev or {}).get("realestate") or {}).get("us") or {}), FRED_SHORT_WINDOW)
        data["realestate"]["us"] = re_us_data
        if "fetch_fred_realestate_us" not in ahead.late:
            data["sources"]["realestate_us"] = "FRED API (stlouisfed.org)"
        # 미국 국채 수익률 곡선 (10년물 외 1M~30Y)
        log("[FRED] 미국 국채 수익률 곡선 수집 시작")
        yc_data = ahead.take(fetch_fred_yield_curve_us)
        if yc_data:
            data["yieldCurve"].update(yc_data)
            data["sources"]["yieldCurve_us"] = "FRED API (DGS1MO~DGS30)"
        # 국제 경제 지표 (일본/유로존/중국/독일/영국 OECD/IMF 시리즈)
        log("[FRED] 국제 경제 지표 수집 시작")
        intl_data = ahead.take(fetch_fred_intl_indicators) if "intl" in _macro else {}
        for cc, ind in intl_data.items():
            data["economicIndicators"].setdefault(cc, {}).update(ind)
        if intl_data:
            data["sources"]["economicIndicators_intl"] = "FRED API (OECD/IMF/Eurostat 시리즈)"

        # FRED 가 폐기한 시리즈의 대체 소스 — ECB Data Portal + OECD SDMX (무인증).
        # 유로존 실업률(FRED 2023-01 사망)·중국 CPI(2025-04)·영국 CPI(2025-03) 담당.
        # FRED 블록 뒤에 병합해, FRED 가 되살아나도 최신 소스가 이기게 한다.
        try:
            alt = intl_sources.fetch_all(log=log) if "intl" in _macro else {}
            for cc, ind in alt.items():
                data["economicIndicators"].setdefault(cc, {}).update(ind)
            if alt:
                data["sources"]["economicIndicators_intl_alt"] = "ECB Data Portal + OECD SDMX + ONS + BOJ"
        except Exception as e:
            log(f"[INTL-ALT] 대체 소스 수집 실패: {e}")

        # (삭제) BOJ 정책금리 확정값 오버라이드(_BOJ_KNOWN) — 코드 안 결정표가 FRED 값을 항상
        # 덮어써 사람이 표를 고치지 않으면 갱신되지 않았다. 이제 intl_sources 가 BOJ 시계열
        # API(무담보 콜 익일물 일별)로 직접 싣는다. 그것도 실패하면 FRED 값이 stale 로 드러난다.

        # ── FOMC 목표금리 ff_target 보정 — DFEDTARU 지연 보완 ────────
        # DFEDTARU 는 결정 즉시 반영되므로 지연이 없지만, 가끔 fetch 실패 시
        # 아래 확정값으로 폴백. 또한 ff_rate(월평균 실효금리)를 FOMC 캘린더에
        # 사용하지 않도록 ff_target 필드를 보장한다.
        # FOMC 목표금리 상한 확정값 — FEDFUNDS(실효율) 시계열에서 역산.
        # 실효율 ≈ 목표상한 − 0.12pp 로 추정.
        #   Aug 25: 4.33% eff → 4.50% 상한 (hold)
        #   Sep 25: 4.22% eff → Sep 17 회의 −25bp → 4.25% 상한
        #   Oct 25: 4.09% eff → Oct 29 회의 −25bp → 4.00% 상한
        #   Nov 25: 3.88% eff → hold 4.00%
        #   Dec 25: 3.72% eff (월평균, 12/10 인하 반영) → 3.75% 상한
        #   Jan-May 26: 3.63% eff → 3.75% 상한 hold
        _FOMC_KNOWN = {  # YYYY-MM-DD : 목표 상한(%)
            "2024-09-19": 5.00,   # −50bp: 5.50→5.00
            "2024-11-07": 4.75,   # −25bp: 5.00→4.75
            "2024-12-19": 4.50,   # −25bp: 4.75→4.50
            "2025-01-29": 4.50,   # hold
            "2025-03-19": 4.50,   # hold
            "2025-05-07": 4.50,   # hold
            "2025-06-18": 4.50,   # hold
            "2025-07-30": 4.50,   # hold
            "2025-09-17": 4.25,   # −25bp: 4.50→4.25
            "2025-10-29": 4.00,   # −25bp: 4.25→4.00
            "2025-12-10": 3.75,   # −25bp: 4.00→3.75
            "2026-01-29": 3.75,   # hold
            "2026-03-18": 3.75,   # hold
            "2026-04-29": 3.75,   # hold
            "2026-06-10": 3.75,   # hold (캘린더 '06.11 02:00 KST' = Jun 10 EDT)
        }
        try:
            us_node = data.get("economicIndicators", {}).get("us", {})
            tgt_node = us_node.get("ff_target", {})
            if tgt_node:
                hist = dict(tgt_node.get("history") or {})
                fred_latest = max(hist.keys()) if hist else "0000-00-00"
                known_latest = max(_FOMC_KNOWN.keys())
                if known_latest > fred_latest:
                    for k, v in _FOMC_KNOWN.items():
                        hist[k] = v
                    tgt_node["value"] = _FOMC_KNOWN[known_latest]
                    tgt_node["period"] = known_latest
                    tgt_node["history"] = dict(sorted(hist.items(), reverse=True))
                    log(f"[FOMC] ff_target 오버라이드: {tgt_node['value']}% (period={known_latest})")
            else:
                known_latest = max(_FOMC_KNOWN.keys())
                data["economicIndicators"].setdefault("us", {})["ff_target"] = {
                    "value": _FOMC_KNOWN[known_latest],
                    "period": known_latest,
                    "desc": "미국 기준금리 목표 상한 (FOMC 발표)",
                    "source": "FRED:DFEDTARU + FOMC confirmed decisions",
                    "history": dict(sorted(_FOMC_KNOWN.items(), reverse=True)),
                }
                log(f"[FOMC] ff_target 신규 생성: {_FOMC_KNOWN[known_latest]}% (FRED 없음)")
        except Exception as _fomc_err:
            log(f"[FOMC] ff_target 오버라이드 오류: {_fomc_err}")

        # PMI 지표 — 국가별 제조업 PMI (OECD BSCICP02 via FRED)
        log("[PMI] 국가별 제조업 PMI 수집 시작")
        try:
            pmi_data = fetch_pmi_indicators() if "pmi" in _macro else {}
            for cc, ind in pmi_data.items():
                data["economicIndicators"].setdefault(cc, {}).update(ind)
            if pmi_data:
                data["sources"]["pmi"] = "S&P Global PMI(웹) 우선 + FRED OECD BCI 폴백 + ECOS BSI(한국)"
        except Exception as e:
            log(f"[PMI] 수집 오류: {e}")

        # UK BOE Bank Rate 보강 (FRED IRSTCB01GBM156N 가 누락된 경우)
        try:
            uk_node = data["economicIndicators"].get("uk", {}) or {}
            if "intl" in _macro and not (uk_node.get("base_rate_uk") or {}).get("value"):
                log("[BoE] UK base_rate_uk 누락 → Bank of England IADB 직접 페치")
                boe = fetch_boe_bank_rate()
                if boe:
                    data["economicIndicators"].setdefault("uk", {})["base_rate_uk"] = boe
                    data["sources"]["uk_base_rate"] = boe.get("source", "BoE IADB")
        except Exception as e:
            log(f"[BoE] 보강 오류: {e}")
    else:
        log("[FRED] API 키 없음 — 미국 지표 건너뜀")

    # 일본 CPI — 무인증 소스라 FRED 키 게이트 밖에 둔다. 실패하면 preserve-deep 이 직전 값을 되살린다.
    # 일본 물가·실업률 — 통계국 공식 파일(무키)이 1순위, 실패하면 DBnomics(총무성 2020 기준 계열 — 2025 기준 개편 전 값이라 0.2%p 높다).
    _cpi_jp = None
    if "intl" in _macro:
        try:
            _sj = stat_jp.fetch_cpi_jp(log=log)
        except Exception as _e:
            _sj = None
            log(f"[stat_jp] 물가 실패: {_e}")
        if _sj:
            _cpi_jp = _sj["all"]
            data["economicIndicators"].setdefault("jp", {})["cpi_core_jp"] = _sj["core"]
            _tk = stat_jp.fetch_cpi_tokyo(log=log)
            if _tk:
                data["economicIndicators"].setdefault("jp", {})["cpi_tokyo_jp"] = _tk
        else:
            _cpi_jp = fetch_dbnomics_cpi_jp()
        try:
            _ur = stat_jp.fetch_unemployment_jp(log=log)
            if _ur:
                _old = (data["economicIndicators"].get("jp") or {}).get("unemployment_jp") or {}
                if str(_ur["period"]) >= str(_old.get("period") or ""):
                    data["economicIndicators"].setdefault("jp", {})["unemployment_jp"] = _ur
        except Exception as _e:
            log(f"[stat_jp] 실업률 실패(DBnomics 값 유지): {_e}")
    if _cpi_jp:
        data["economicIndicators"].setdefault("jp", {})["cpi_jp"] = _cpi_jp


    # ── ECOS 경제 지표 (한국은행) ─────────────────────────────
    if ECOS_API_KEY:
        log("[ECOS] 한국 경제 지표 수집 시작")
        ecos_data = fetch_ecos_economic_indicators() if "ecos" in _macro else {}
        # 병합(update)이어야 한다 — 통째 대입은 위에서 채운 pmi_kr(7개국 PMI 패널의 한국값)을
        # 지워 '한국 PMI 가 항상 — 로 비는' 버그가 됐었다 (2026-06-10 데이터로 확인).
        data["economicIndicators"].setdefault("kr", {}).update(ecos_data)
        data["sources"]["economicIndicators_kr"] = "ECOS API (ecos.bok.or.kr)"
        # 소매판매액지수가 ECOS 에서 누락되면 KOSIS API 로 보강.
        # KOSIS 가 실패(서버 다운/타임아웃/빈 응답)하면 직전 data.json 의 retail_kr 을
        # 그대로 유지(Fallback)해, ECOS 등 먼저 수집한 지표가 정상 커밋되도록 한다.
        if "ecos" in _macro and not (ecos_data.get("retail_kr") or {}).get("value") and KOSIS_API_KEY:
            log("[KOSIS] retail_kr 누락 → KOSIS 보강 시도")
            kosis_retail = None
            try:
                kosis_retail = fetch_kosis_retail_sales()
            except Exception as e:
                log(f"[KOSIS] 소매판매액지수 보강 오류: {e}")
            if kosis_retail:
                data["economicIndicators"]["kr"]["retail_kr"] = kosis_retail
                data["sources"]["retail_kr_kosis"] = "KOSIS API (101: 통계청)"
            else:
                # Fallback — 직전 빌드(data.json)에 저장돼 있던 KOSIS 소매판매액지수를 복원.
                prev_retail = None
                if isinstance(prev, dict):
                    prev_retail = ((prev.get("economicIndicators") or {}).get("kr") or {}).get("retail_kr")
                if isinstance(prev_retail, dict) and prev_retail.get("value") is not None:
                    data["economicIndicators"]["kr"]["retail_kr"] = _mark_preserved(prev_retail)
                    data["sources"]["retail_kr_kosis"] = "KOSIS API (101: 통계청) — 직전 값 유지"
                    log("[KOSIS] API 호출 실패 - 기존 데이터 유지 (직전 retail_kr 복원)")
                else:
                    log("[KOSIS] API 호출 실패 - 기존 데이터 유지 (직전 retail_kr 없음 → 건너뜀)")
        # 미분양 2순위(KOSIS) 표의 분류·항목 코드 탐침 — 소매판매 폴백 여부와 무관, 일일 런만, 로그만.
        if "ecos" in _macro:
            probe_kosis_housing_meta()
        # 한국 국채 수익률 곡선 (1Y/3Y/5Y/10Y/20Y/30Y)
        log("[ECOS-YC] 한국 국채 수익률 곡선 수집 시작")
        try:
            kr_yc = fetch_ecos_yield_curve_kr()
            if kr_yc:
                data["yieldCurve"].update(kr_yc)
                data["sources"]["yieldCurve_kr"] = "ECOS API (817Y002: 시장금리 일별)"
        except Exception as e:
            log(f"[ECOS-YC] 오류: {e}")
    else:
        log("[ECOS] API 키 없음 — 한국 지표 건너뜀")

    # 국고채 만기별 값은 토스로 덮어쓴다 (ECOS item code 라벨 밀림 교정 + 5Y 결측 보충)
    try:
        _toss_yc = fetch_toss_yield_curve_kr()
        if not _toss_yc:
            # 러너 직접 호출이 막힌 경우 PC 스냅샷으로. 금리는 하루 몇 bp라 4일까지는
            # 만기 라벨을 바로잡는 값이 틀린 라벨보다 낫다.
            _toss_yc = (_toss_snapshot(max_age_hours=96) or {}).get("yieldCurveKr")
            if _toss_yc:
                log("[TOSS-YC] PC 스냅샷 사용")
        if _toss_yc:
            data["yieldCurve"]["kr"] = _merge_toss_yield_curve(
                data["yieldCurve"].get("kr"), _toss_yc)
            data["sources"]["yieldCurve_kr"] = data["yieldCurve"]["kr"].get("source")
    except Exception as e:
        log(f"[TOSS-YC] 오류: {e}")

    # ── 유로존·영국 국채 곡선 ──────────────────────────────────
    # 프론트의 독일·영국 국채 금리는 소스 없는 하드코딩 값이었다(2026-08-14 발견).
    # ECB·BoE 의 공개 일별 곡선으로 대체한다. 실패하면 해당 국가는 값 없음으로 두고
    # 화면이 '—' 를 표시한다 — 옛 숫자를 현재값인 척 보여주는 것보다 낫다.
    for _cc, _fn in (("eu", fetch_ecb_yield_curve_eu), ("uk", fetch_boe_yield_curve_uk)):
        try:
            _blk = _fn(((prev or {}).get("yieldCurve") or {}).get("eu")) if _cc == "eu" else _fn()
        except Exception as e:
            log(f"[YC-{_cc}] 오류: {e}")
            _blk = None
        if _blk:
            data["yieldCurve"][_cc] = _blk
            data["sources"][f"yieldCurve_{_cc}"] = _blk["source"]

    # 일본 — 재무성(MOF) 일별 JGB 1/10/30Y 를 쓴다. fetch_mer_series.py 가 매 풀 런
    # mer_series.json 에 쌓고 있었는데(400점) 곡선은 FRED 월별 10년물 한 점만 써서
    # SLA 6일에 상시 '지연'이었다(2026-09-24 감사 F4). 파일이 없으면 종전 FRED 월별.
    _jgb = {}
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "mer_series.json"), encoding="utf-8") as _f:
            _jgb = (json.load(_f) or {}).get("jgb") or {}
    except Exception as _e:
        log(f"[YC-jp] mer_series.json 읽기 실패: {_e} — FRED 월별로 폴백")
    _jgb = {t: [p for p in v if isinstance(p, dict) and p.get("value") is not None]
            for t, v in _jgb.items() if t in _YC_TERMS and isinstance(v, list)}
    _jgb = {t: v for t, v in _jgb.items() if len(v) >= 22}
    if _jgb:
        _jp_cur, _jp_prv = [None] * 10, [None] * 10
        for _t, _pts in _jgb.items():
            _i = _YC_TERMS.index(_t)
            _jp_cur[_i] = round(float(_pts[-1]["value"]), 3)
            _jp_prv[_i] = round(float(_pts[-22]["value"]), 3)   # 약 1개월(21영업일) 전
        data["yieldCurve"]["jp"] = {
            "current": _jp_cur, "prev_month": _jp_prv,
            "series": [{"tenor": t, "label": t, "data": _jgb[t]}
                       for t in _YC_TERMS if t in _jgb],
            "label": "일본",
            "source": "재무성(MOF) 국채 금리 일별 (jgbcm)",
        }
        data["sources"]["yieldCurve_jp"] = "재무성(MOF) 국채 금리 일별 (jgbcm)"
        log(f"[YC-jp] 일본 {sorted(_jgb)} 일별 (마지막 {max(v[-1]['date'] for v in _jgb.values())})")
    else:
        _jp10 = ((data.get("economicIndicators") or {}).get("jp") or {}).get("bond10y_jp") or {}
        _jp10v = _jp10.get("value")
        if _jp10v is not None:
            _jp_cur = [None] * 10
            _jp_cur[_YC_TERMS.index("10Y")] = round(float(_jp10v), 3)
            _hist = sorted((_jp10.get("history") or {}).items())
            data["yieldCurve"]["jp"] = {
                "current": _jp_cur, "prev_month": [None] * 10,
                "series": ([{"tenor": "10Y", "label": "10Y",
                             "data": [{"date": k, "value": v} for k, v in _hist]}] if _hist else []),
                "label": "일본",
                "source": _jp10.get("source") or "FRED (일본 10년 국채, 월별)",
                "cadence": "monthly",
            }
            log(f"[YC-jp] 일본 10Y={_jp_cur[_YC_TERMS.index('10Y')]} (월별 폴백)")

    # 만기 일부만 받은 곡선은 못 받은 만기만 직전 값으로 잇는다(통째 덮기 금지 — _carry_curve_tenors).
    # 일본은 mer_series.json 이 만기별로 쌓아 두는 파일이라 한 런 실패로 만기가 빠지지 않아 뺀다.
    for _cc in ("us", "kr", "eu", "uk"):
        _got = _carry_curve_tenors(data["yieldCurve"].get(_cc),
                                   ((prev or {}).get("yieldCurve") or {}).get(_cc))
        if _got:
            log(f"[YC-{_cc}] 이번 런에 못 받은 만기 {_got} — 직전 값 이어 씀")

    # ── 직접 원천(3·5단계): Eurostat HICP · 일별 금리 카드 · EFFR · TGA · 관세청 수출 ──
    # ECOS 수출 노드(exports_kr)가 채워진 뒤에 얹어야 한다(관세청 잠정은 확정 노드 위에 얹힌다).
    _alts = []      # 덮기 전 다른 원천(규칙 4 두 원천 대조) — 아래 flash_lifecycle.apply_all 이 견준다
    try:
        _alts = direct_sources.apply_all(data, prev, _macro, log=log, service_key=DATA_GO_KR_API_KEY,
                                         get=requests.get) or []
    except Exception as _e:
        log(f"[직접원천] 오류(기존 값 유지): {_e}")

    # ── R-ONE 부동산 지표 (한국부동산원) ─────────────────────
    # R-ONE 우선 → 실패/키없음이면 ECOS KB 시리즈로 폴백 (사용자 화면 비지 않도록)
    re_data = {}
    re_diag = {"rone_tried": False, "rone_ok": False, "ecos_tried": False, "ecos_ok": False,
               "fred_tried": False, "fred_ok": False}
    _rone_on = "rone" in _macro
    if not _rone_on:
        log("[R-ONE] 이번 런은 월간 묶음 건너뜀(FETCH_MACRO=0) — 직전 값을 lane 으로 잇는다")
    elif REALESTATE_API_KEY:
        log("[R-ONE] 한국 부동산 지표 수집 시작")
        re_diag["rone_tried"] = True
        re_data = ahead.take(fetch_realestate_kr) or {}
        if re_data.get("apt_price_idx_kr") or re_data.get("jns_price_idx_kr"):
            data["sources"]["realestate_kr"] = "R-ONE API (reb.or.kr)"
            re_diag["rone_ok"] = True
            log(f"[R-ONE] 성공: {list(re_data.keys())}")
            # 시도 17 매매·전세 시계열 — 새 달이 나온 일일 런만 부른다(못 받으면 뒤 preserve-deep 이 직전 값을 잇는다)
            try:
                _rs = _rone_region_series_step(prev, re_data,
                                               os.environ.get("AV_FETCH_FULL", "").strip() in ("1", "true", "yes"))
                if _rs:
                    re_data["regionSeries"] = _rs
            except Exception as e:
                log(f"[R-ONE-시도] 시계열 오류: {e}")
        else:
            log("[R-ONE] 매매/전세 가격지수 미수집 — ECOS 폴백 시도")
    else:
        log("[R-ONE] API 키 없음 — ECOS 폴백 시도")
    # ECOS 폴백: 매매/전세 가격지수가 모두 비어있을 때만
    # R-ONE 이 이번 런에 안 닿으면(호스트 차단 등) 같은 기준(R-ONE)의 직전 값을 먼저 유지한다.
    # 종전엔 곧장 ECOS·FRED 폴백으로 내려가 더 낡고 기준도 다른 값(2026-01 KB)이 직전
    # R-ONE 값(2026-08)을 덮어썼다(2026-09-24 첫 운영 런 실측).
    if _rone_on and not re_diag["rone_ok"]:
        _prev_re = ((prev or {}).get("realestate") or {}).get("kr") or {}
        _kept = [k for k, v in _prev_re.items() if k not in re_data and isinstance(v, dict)
                 and str(v.get("source", "")).startswith("R-ONE")]
        for k in _kept:
            re_data[k] = _mark_preserved(_prev_re[k])
        if _kept:
            data["sources"]["realestate_kr"] = "이전 빌드 보존 ← R-ONE (이번 런 연결 실패)"
            log(f"[R-ONE] 연결 실패 — 직전 R-ONE 값 {len(_kept)}개 유지: {_kept}")
    if _rone_on and ((not re_data.get("apt_price_idx_kr")) or (not re_data.get("jns_price_idx_kr"))):
        re_diag["ecos_tried"] = True
        try:
            ecos_fb = fetch_realestate_kr_ecos_fallback()
            for k, v in ecos_fb.items():
                if not re_data.get(k):
                    re_data[k] = v
            if ecos_fb:
                re_diag["ecos_ok"] = True
                if not data["sources"].get("realestate_kr"):
                    data["sources"]["realestate_kr"] = "ECOS API (KB/BOK 부동산 시계열 폴백)"
                log(f"[RE-FB] ECOS 폴백 성공: {list(ecos_fb.keys())}")
            else:
                log("[RE-FB] ECOS 폴백도 응답 없음 — 모든 시리즈 후보 실패")
        except Exception as e:
            log(f"[RE-FB] 오류: {e}")
    # FRED(BIS) 폴백: 매매가격지수가 여전히 비어있으면 BIS 한국 주거용 부동산 지수로 보강.
    # R-ONE/ECOS 가 모두 실패하는 환경에서도 FRED 는 안정적이라 사용자 화면이 비지 않도록 함.
    if _rone_on and not re_data.get("apt_price_idx_kr"):
        re_diag["fred_tried"] = True
        try:
            fred_fb = fetch_fred_realestate_kr()
            for k, v in fred_fb.items():
                if not re_data.get(k):
                    re_data[k] = v
            if fred_fb.get("apt_price_idx_kr"):
                re_diag["fred_ok"] = True
                if not data["sources"].get("realestate_kr"):
                    data["sources"]["realestate_kr"] = "FRED(BIS) 한국 주거용 부동산 가격지수 폴백"
                log(f"[RE-FB] FRED(BIS) 폴백 성공: {list(fred_fb.keys())}")
            else:
                log("[RE-FB] FRED(BIS) 폴백도 응답 없음")
        except Exception as e:
            log(f"[RE-FB] FRED 폴백 오류: {e}")
    # 0-only 껍데기 지표 제거 — "API 응답 없음"이 매 빌드 carry-forward 되는 것을 차단.
    re_data = {k: v for k, v in re_data.items() if _metric_is_empty(v) is not True}
    data["realestate"]["kr"] = re_data
    # 진단 노드에 미수집 사유 기록 — 프론트엔드/사용자가 어떤 단계가 실패했는지 확인 가능
    data.setdefault("diagnostics", {})["realestate_kr"] = re_diag

    # 건너뛴 월간 묶음은 여기서(거시 구간 끝, 캘린더 백필·보존 단계 전) 직전 값을 lane 으로 잇는다 —
    # 뒤의 보존 단계가 비었다고 보고 preserved:True 를 달기 전에 채워 둔다.
    _lane_n = _carry_lane(data, prev, set(MACRO_SECTIONS) - _macro)
    data["diagnostics"]["macroLane"] = {"fetched": sorted(_macro), "carried": _lane_n,
                                         "releaseWake": os.environ.get("FETCH_MACRO_RELEASE", "").strip() == "release"}
    if _lane_n:
        log(f"[lane] 건너뛴 묶음 잎 {_lane_n}개를 직전 값으로 이음")

    # ── VKOSPI (KOSPI200 변동성 지수) — 시장 분위기 ────────
    try:
        vk = fetch_vkospi()
        if vk:
            data["sentiment"]["vkospi"] = vk
            data["sources"]["vkospi"] = vk.get("source", "KRX/yfinance")
    except Exception as e:
        log(f"[VKOSPI] 오류: {e}")

    # ── VKOSPI × VIX 교차검증: 스크래핑 오염값 거부 ────────
    # VKOSPI/VIX 비율로 명백한 소스 오염(엉뚱한 종목값)만 거른다. 상한은 9.0 —
    # 한국 변동성은 미국 VIX 의 수 배까지 정당하게 벌어질 수 있다.
    # (2026-06 국면: KOSPI 8천선 + VKOSPI 95대 / VIX 17대 → 비율 5.5 는 '정상'.
    #  과거 4.0 상한이 이 진짜값을 매 런 None 처리해 헤드라인 수치가 79.76 에 동결됐다 —
    #  사용자 'KSVKOSPI 업데이트 안 됨' 의 원인. VKOSPI 52주 범위 18~98 / VIX 12~ →
    #  최악의 정당 비율 ≈ 8 이므로 9.0 으로 둔다. 값 자체의 합리성은 _is_valid_vkospi(5~100)
    #  가 1차로 보장한다.)
    try:
        _vk = data["sentiment"].get("vkospi") or {}
        _vk_val = _vk.get("value")
        _vix_val = ((data.get("economicIndicators") or {}).get("us") or {}).get("vix", {}).get("value")
        if _vk_val and _vix_val and _vix_val > 0:
            _ratio = _vk_val / _vix_val
            if _ratio > 9.0 or _ratio < 0.3:
                _src = _vk.get("source", "알 수 없음")
                log(f"[VKOSPI] 교차검증 이상 — VKOSPI({_vk_val:.2f}) / VIX({_vix_val:.2f}) = {_ratio:.2f} (정상 0.3~9.0), 소스={_src}")
                _hist = _vk.get("history") or {}
                if _hist:
                    _dates = sorted(_hist.keys())
                    _latest_h = _hist[_dates[-1]]
                    _prev_h = _hist[_dates[-2]] if len(_dates) > 1 else None
                    _chg_h = round((_latest_h - _prev_h) / _prev_h * 100, 2) if _prev_h else 0.0
                    if _is_valid_vkospi(_latest_h) and _latest_h / _vix_val <= 9.0:
                        data["sentiment"]["vkospi"] = {**_vk, "value": _latest_h, "change": _chg_h,
                                                        "as_of": _dates[-1], "source": f"History ({_src} 교차검증 실패)"}
                        data["sources"]["vkospi"] = f"History ({_src} 교차검증 실패)"
                        log(f"[VKOSPI] 히스토리 최신값으로 대체: {_latest_h}")
                    else:
                        data["sentiment"]["vkospi"]["value"] = None
                        log(f"[VKOSPI] 히스토리값도 의심, value=None 처리")
                else:
                    data["sentiment"]["vkospi"]["value"] = None
                    log(f"[VKOSPI] 히스토리 없어 교차검증 실패값 null 처리")
    except Exception as e:
        log(f"[VKOSPI] 교차검증 오류: {e}")

    # ── VKOSPI history 자가축적 ───────────────────────────
    # 외부 시계열 소스(네이버 차트·yfinance·Stooq)가 모두 죽어 history 가 비어도,
    # 매 런의 검증된 일별값을 이전 빌드 history 에 누적해 추이 차트를 유지한다.
    # (2026-06: 네이버 차트 API 가 KSVKOSPI/VKOSPI 심볼에 빈 응답, yfinance ^VKOSPI 상장폐지,
    #  Stooq 차단 → 시계열 전멸. investing.com 현재값만 살아있어 누적 방식으로 차트 복구.)
    try:
        _vk = data["sentiment"].get("vkospi") or {}
        _merged = {}
        _prev_vk = ((prev or {}).get("sentiment") or {}).get("vkospi") or {}
        if isinstance(_prev_vk.get("history"), dict):
            _merged.update(_prev_vk["history"])
        if isinstance(_vk.get("history"), dict):
            _merged.update(_vk["history"])
        _vk_val = _vk.get("value")
        _asof_key = _vk.get("as_of") or now.strftime("%Y-%m-%d")
        if len(_asof_key) == 8 and _asof_key.isdigit():
            _asof_key = f"{_asof_key[:4]}-{_asof_key[4:6]}-{_asof_key[6:8]}"

        def _bday_iso(k):
            """ISO 날짜이면서 평일인 키만 통과. 주말엔 장이 없으므로 —
            소스가 as_of=오늘 로 반환한 값이 토·일 키로 쌓이면 가짜 평평한
            구간이 생긴다 (2026-08-08/09 실측 오염). 과거 오염분도 여기서 청소."""
            try:
                return datetime.strptime(k, "%Y-%m-%d").weekday() < 5
            except (ValueError, TypeError):
                return False

        if _vk_val and _is_valid_vkospi(_vk_val) and _bday_iso(_asof_key):
            _merged[_asof_key] = round(_vk_val, 4)
        if _vk and os.environ.get("AV_FETCH_FULL", "").strip() in ("1", "true", "yes"):   # 일일 런만 — 과거 채우기
            for _k, _v in _vkospi_backfill(_merged).items():
                _merged.setdefault(_k, _v)
        # 오염 방지: 범위 밖 값·주말 키 제거 후 최근 520거래일만 유지
        _merged = {k: v for k, v in _merged.items() if _is_valid_vkospi(v) and _bday_iso(k)}
        if _merged and _vk:
            _keys = sorted(_merged.keys())[-520:]
            _vk["history"] = {k: _merged[k] for k in _keys}
            data["sentiment"]["vkospi"] = _vk
            log(f"[VKOSPI] history 누적: {len(_vk['history'])}점 (최신 {_keys[-1]})")
    except Exception as e:
        log(f"[VKOSPI] history 누적 오류: {e}")

    # ── MOVE Index (미국채 옵션 변동성) ────────
    try:
        mv = fetch_move_index()
        if mv:
            data["sentiment"]["move"] = mv
            data["sources"]["move"] = mv.get("source", "yfinance")
    except Exception as e:
        log(f"[MOVE] 오류: {e}")

    # (삭제 2026-11-04) Put/Call Ratio — 2026-09-30 결정(D1)으로 화면·판정표에서 뺐는데 수집은 남아 매 런
    #   Stooq 404 · CBOE 403 을 1,059런 연속 찍었다. 무료 공식 경로가 생기면 되살린다.

    # ── CNN Fear & Greed Index (시장 심리 종합 지표) ────────
    try:
        fg = fetch_cnn_fear_greed()
        if fg:
            data["sentiment"]["fear_greed"] = fg
            data["sources"]["fear_greed"] = fg.get("source", "CNN Money")
    except Exception as e:
        log(f"[FNG] 오류: {e}")

    # ── 월간 거래량: 한국부동산원 '행정구역별 아파트거래현황'(R-ONE) 1차 → 국토부 실거래(MOLIT) 보강 ──
    # 국토부 실거래가는 당월 신고 lag 으로 0 만 반환하는 경우가 잦아(=API 로 실데이터 확보 불가),
    # 부동산원 API 에서 확인되는 '행정구역별 아파트거래현황'(전국·동(호)수) 을 기본 거래량 소스로 쓴다.
    re_kr = data["realestate"].setdefault("kr", {})
    if re_kr.get("trade_count_kr_rone") and _metric_is_empty(re_kr["trade_count_kr_rone"]) is not True:
        rone_trade = dict(re_kr["trade_count_kr_rone"])
        rone_trade.setdefault("desc", "한국부동산원 행정구역별 아파트거래현황 (전국·동(호)수)")
        data["realestate"]["kr"]["trade_count_kr"] = rone_trade
        data["sources"]["realestate_kr_trade"] = "R-ONE 행정구역별 아파트거래현황 (reb.or.kr)"
        log(f"[거래량] R-ONE 행정구역별 아파트거래현황 사용: {rone_trade.get('period')} {rone_trade.get('value')}")
    # (삭제) MOLIT 실거래 보강 — 시도 2자리 LAWD_CD 로 불러(API 는 시군구 5자리 요구) 연결돼도
    # 항상 0건이었고, 미응답일 땐 102회 × 20초 = 34분을 써서 풀 런 70분 타임아웃의 주원인이었다
    # (2026-09-24 CI 실측 9/29 런). 성공 분기는 직전 data.json 을 담은 prev 변수까지 덮어썼다.

    # ── 청약홈 분양정보 (지역별 드릴다운용) ──────────────────
    # 프론트 '청약 경쟁률' 지역 클릭 시 최근 분양 단지를 지역별로 보여주기 위함.
    # 진단 문자열을 항상 data.json.diagnostics.subscription 에 기록 → 원격에서 실패 원인 점검.
    try:
        subs, sub_diag = fetch_applyhome_subscription()
        data.setdefault("diagnostics", {})["subscription"] = sub_diag
        if subs and subs.get("byRegion"):
            data["subscription"] = subs
            data["sources"]["subscription"] = subs.get("source", "청약홈(data.go.kr)")
    except Exception as e:
        log(f"[청약홈] 수집 오류: {e}")
        data.setdefault("diagnostics", {})["subscription"] = f"EXC {type(e).__name__}:{str(e)[:80]}"

    # ── 한국수출입은행 EXIM: 환율/금리 검증용 ────────────────
    if EXIM_API_KEY:
        try:
            exim_rates = fetch_exim_exchange()
            if exim_rates:
                # USD/KRW 등 주요 통화 추출 (open.er-api 와 cross-check)
                exim_map = {}
                # 왜: 새 주소(oapi)는 오류·한도 초과를 [{"result": 2|3|4}] 한 건으로 준다(cur_unit 없음).
                #   2026-09-30 실측 — 이 레코드에 .upper() 를 걸어 매 런 "'NoneType' … 'upper'" 로 죽었다.
                rc = next((r.get("result") for r in exim_rates if r.get("cur_unit") is None), None)
                if rc not in (None, 1):
                    log(f"[EXIM] 응답 코드 result={rc} (2=DATA 코드 오류·3=인증 오류·4=일일 한도 초과) — 검증 건너뜀")
                for r in exim_rates:
                    cur = (r.get("cur_unit") or "").upper()
                    bas = _parse_num((r.get("deal_bas_r") or "").replace(",", ""))
                    if cur and bas:
                        # cur_unit 이 'JPY(100)' 등 100엔 단위로 오는 경우 환산
                        if "(100)" in cur:
                            exim_map[cur.replace("(100)", "")] = bas / 100
                        else:
                            exim_map[cur] = bas
                if exim_map:
                    data["sources"]["fx_verify"] = "한국수출입은행 EXIM (검증)"
                    log(f"[EXIM] 환율 검증 데이터: USD={exim_map.get('USD')}, EUR={exim_map.get('EUR')}, JPY={exim_map.get('JPY')}")
        except Exception as e:
            log(f"[EXIM] 환율 오류: {e}")

    # ── 국민연금 자산배분 (NPS) ──────────────────────
    try:
        log("[NPS] 자산배분 크롤링 시작")
        nps_data = fetch_nps_allocation()
        if nps_data:
            data["nps"] = nps_data
            data["sources"]["nps"] = nps_data.get("source", "fund.nps.or.kr")
    except Exception as e:
        log(f"[NPS] 오류: {e}")

    # ── 버크셔 해서웨이 13F 보유 종목 (SEC EDGAR) ──────────────────
    # '주요 투자자' 페이지 표시용. 13F 는 분기 공시라 일시 실패 시 직전 값을 보존.
    try:
        bk = fetch_berkshire_13f()
        if bk:
            data["berkshire"] = bk
            data["sources"]["berkshire"] = bk.get("source", "SEC EDGAR 13F-HR")
        elif isinstance(prev, dict) and prev.get("berkshire"):
            data["berkshire"] = prev["berkshire"]
            data["sources"]["berkshire"] = "SEC EDGAR 13F-HR (직전 값 보존)"
    except Exception as e:
        log(f"[SEC-13F] 오류: {e}")

    # ── 시계열 데이터 (FX/지수/원자재 5년치) ──────────────────
    # 프런트엔드 차트가 더미(genSeries) 대신 실제 데이터를 사용하기 위함
    try:
        hist = fetch_all_historical_data()
        if hist:
            data["history"] = hist
            data["sources"]["history"] = "yfinance (FX/Indices/Commodities 5Y daily)"
    except Exception as e:
        log(f"[YF-HIST] 전체 수집 오류: {e}")

    # ── VKOSPI 보조: 신선도(stale) + KOSPI 실현변동성(자체 계산) ────────
    # 2026-08 실측: VKOSPI 무료 소스 전멸(네이버 지수 페이지 폐지→코스피 오반환,
    # investing.com 403 차단, yfinance ^VKOSPI 상장폐지, KRX 정보데이터시스템 로그인 필수)
    # 로 값이 preserve 로만 연명하는 상황이 생긴다.
    # ① as_of 가 4일+ 과거면 stale=True → 프론트/알림이 "지연" 표기 가능.
    # ② KOSPI 종가 20일 로그수익률 표준편차 × √252 = 실현변동성(연율 %) 을 realized20d 로
    #    병기. VKOSPI(내재변동성)와는 다른 지표라 value 를 대체하지 않고 별도 필드로만
    #    제공한다(날조 금지 원칙). data["history"] 세팅 직후라 최신 시계열 사용 가능.
    try:
        _vk = (data.get("sentiment") or {}).get("vkospi")
        if not (isinstance(_vk, dict) and _vk):
            # 소스 전멸로 이번 런 수집이 실패하면 이 시점엔 vkospi 가 아예 없다.
            # 후반 _preserve_from_prev(6550~) 는 이 블록보다 뒤라서, 여기서 직전 빌드
            # 값을 선복원하지 않으면 stale/realized 부착·주말 청소가 영영 스킵된다
            # (2026-08-11 라이브 런 실측). 선복원해두면 후반 preserve 는 '이미 있음'
            # 으로 건너뛰므로 이중 복원 없음.
            _vk_prev = ((prev or {}).get("sentiment") or {}).get("vkospi")
            if isinstance(_vk_prev, dict) and _vk_prev:
                _vk = _mark_preserved(_vk_prev)
                data.setdefault("sentiment", {})["vkospi"] = _vk
                data.setdefault("sources", {})["vkospi"] = f"{_vk.get('source', '?')} (직전 값 보존)"
                log("[VKOSPI] 수집 실패 — 직전 빌드 값 선복원 (보조지표 부착용)")
        if isinstance(_vk, dict) and _vk:
            # 주말 키 청소 — 자가축적 블록은 '이번 런 수집 성공' 시에만 돌므로,
            # 실패 런에 preserve 로 실려온 과거 오염분은 여기서 걷어낸다.
            _h = _vk.get("history")
            if isinstance(_h, dict):
                def _bday2(k):
                    try:
                        return datetime.strptime(k, "%Y-%m-%d").weekday() < 5
                    except (ValueError, TypeError):
                        return False
                _cleaned = {k: v for k, v in _h.items() if _is_valid_vkospi(v) and _bday2(k)}
                if len(_cleaned) != len(_h):
                    log(f"[VKOSPI] history 주말/오염 키 {len(_h) - len(_cleaned)}건 청소")
                    _vk["history"] = _cleaned
            _asof = str(_vk.get("as_of") or "")
            if len(_asof) == 8 and _asof.isdigit():
                _asof = f"{_asof[:4]}-{_asof[4:6]}-{_asof[6:8]}"
                _vk["as_of"] = _asof
            try:
                _age = (now.date() - datetime.strptime(_asof, "%Y-%m-%d").date()).days
            except (ValueError, TypeError):
                _age = None
            _vk["stale"] = bool(_age is None or _age >= 4)
            _series = (((data.get("history") or (prev or {}).get("history") or {})
                        .get("indices") or {}).get("KOSPI") or [])
            _closes = [r.get("close") for r in _series
                       if isinstance(r, dict) and isinstance(r.get("close"), (int, float)) and r.get("close") > 0]
            if len(_closes) >= 21:
                import math as _math
                _tail = _closes[-21:]
                _rets = [_math.log(_tail[i] / _tail[i - 1]) for i in range(1, len(_tail))]
                _mean = sum(_rets) / len(_rets)
                _var = sum((x - _mean) ** 2 for x in _rets) / (len(_rets) - 1)
                _vk["realized20d"] = round(_math.sqrt(_var) * _math.sqrt(252) * 100, 1)
                _vk["realized_asof"] = (_series[-1].get("date") if isinstance(_series[-1], dict) else None)
                log(f"[VKOSPI] 보조지표 — stale={_vk['stale']}, KOSPI 실현변동성(20D) {_vk['realized20d']}% (기준 {_vk['realized_asof']})")
    except Exception as e:
        log(f"[VKOSPI] 보조지표 오류: {e}")

    # ── 두바이 현물유 (FRED POILDUBUSDM) ─────────────────────
    # data["history"] 가 위에서 세팅된 뒤 실행해야 history.commodities.Dubai 가 보존된다.
    if FRED_API_KEY:
        try:
            dub, dub_hist = fetch_dubai_crude()
            # 오피넷 일별(비공식 페이지, 키 없음) — 두바이-브렌트 15$ 가드를 통과한 값만. 월평균(FRED)은 차트 보조 줄로 남긴다.
            try:
                _op = opinet_dubai.fetch_opinet_dubai(get=lambda u, **kw: requests.post(u, **kw))   # POST 전용 페이지
            except Exception as _e:
                _op = None
                log(f"[오피넷] 두바이유 실패: {_e}")
            if _op and dub and abs(_op["price"] - dub["price"]) <= dub["price"] * 0.5:   # 범위 가드: 월평균과 50% 넘게 벌어지면 거부
                _rows = ((prev or {}).get("history") or {}).get("commodities") or {}
                _month = {"value": dub["price"], "period": dub_hist[-1]["date"][:7]} if dub_hist else None
                dub = {"price": _op["price"], "change": _op["change"], "asof": _op["date"], "as_of": _op["date"], "kind": "일별",
                       "unofficial": True, **{k: _op[k] for k in ("base", "baseDate") if k in _op},
                       **({"monthly_avg": _month} if _month else {})}
                daily = opinet_dubai.daily_series(_op["history"], _rows.get("Dubai"), dub_hist)
                log(f"[오피넷] 두바이유 {_op['price']} ({_op['date']})")
            elif dub:
                # 일별을 못 받은 날 — 월평균을 일별 자리에 올리지 않는다. 직전 일별이 있으면 그 값(등락은 비움), 없으면 월평균이라고 적는다.
                kept = _prev_spot(prev, "commodities", "Dubai")
                if kept and kept.get("kind") == "일별":
                    dub = kept
                    _rows = ((prev or {}).get("history") or {}).get("commodities") or {}
                    daily = opinet_dubai.daily_series([], _rows.get("Dubai"), dub_hist)
                else:
                    dub = {**dub, "kind": "월평균", **({"as_of": dub_hist[-1]["date"]} if dub_hist else {})}
                    daily = None
            if dub:
                data.setdefault("commodities", {})["Dubai"] = dub
                _hc = data.setdefault("history", {}).setdefault("commodities", {})   # 일별과 월평균은 다른 칸이다
                if daily or dub_hist:
                    _hc["Dubai"] = daily or dub_hist
                if dub_hist:
                    _hc["DubaiMonthly"] = dub_hist
                data["sources"]["commodity_Dubai"] = _dubai_source_label(dub)
                log(f"[두바이] {dub.get('kind')} ${dub['price']} ({dub.get('change')}%)")
            else:
                log("[FRED] 두바이유(POILDUBUSDM) 응답 없음 — 프론트 폴백값 유지")
        except Exception as e:
            log(f"[FRED] 두바이유 오류: {e}")

    # ── 뉴스 기사 (Google News RSS) ──────────────────
    # 클라이언트 CORS 프록시 의존도를 줄이기 위해 서버측에서 미리 가져와
    # data.json 에 저장. 프론트엔드는 이를 우선 사용하고, 실패 시 클라이언트 페치로 폴백.
    try:
        log("[News] Google News RSS 카테고리별 기사 수집 시작")
        news_data = ahead.take(fetch_news_all_feeds)
        if news_data:
            data["news"] = news_data
            data["sources"]["news"] = "Google News RSS + Bing News + Naver (서버측 페치)"
            total = sum(len(v) for v in news_data.values()) - 1  # exclude 'lastFetched' field
            log(f"[News] 총 {total}건 기사 수집 완료")
    except Exception as e:
        log(f"[News] 수집 오류: {e}")

    # ── 경제 캘린더 (FRED Release Dates) ──────────────────
    # 매일 09:00 / 22:00 KST 트리거 — 오늘 발표될 지표를 자동 백필.
    # 프런트엔드 calEvents (하드코드) 와 머지되어 UI 에 표시됨.
    try:
        log("[Calendar] 경제 캘린더 수집 시작 (FRED release dates)")
        _prev_ev = ((prev or {}).get("economicCalendar") or {}).get("events") or []
        cal_data = fetch_economic_calendar(_prev_ev) or {"events": [], "lastFetched": now.isoformat(), "source": "FRED"}
        _us_st = cal_data.pop("us", None)
        if _us_st:
            data.setdefault("diagnostics", {})["calendarUs"] = _alert_us_calendar(
                _us_st, ((prev or {}).get("diagnostics") or {}).get("calendarUs"))
        # 비미국 일정(A19) — 금통위·ECB·BOJ·국가데이터처 공식 페이지. 일일 런에서만 새로 받는다.
        try:
            _intl, _cst = fetch_intl_calendar(
                _prev_ev, os.environ.get("AV_FETCH_FULL", "").strip() in ("1", "true", "yes"))
            data.setdefault("diagnostics", {})["calendarIntl"] = _cst
            log(f"[Calendar] 비미국 일정 {len(_intl)}건 {_cst}")
        except Exception as e:
            log(f"[Calendar] 비미국 일정 오류: {e} — 직전 비미국 일정을 보존 표식으로 잇는다")
            _lo = (now.date() - timedelta(days=_CAL_BACK)).isoformat()
            _intl = [dict(x, preserved=True, preservedAt=x.get("preservedAt") or now.isoformat(timespec="seconds"))
                     for x in _prev_ev if not _is_us_cal(x)
                     and (x.get("iso") or "") >= _lo]
        _calendar_block(cal_data, _intl, _prev_ev)
        if cal_data:
            # 서버측 자동 백필 — 과거 이벤트의 prev/fore/act 값을 economicIndicators 에서 채움
            try:
                events = cal_data.get("events", []) or []
                filled = backfill_calendar_actuals(events, data, _prev_ev)
                cal_data["events"] = events
                cal_data["backfilled"] = filled
            except Exception as e:
                log(f"[Calendar] 백필 오류: {e}")
            # 컨센서스 · 공식 발표값 — 나스닥 경제 일정(scripts/consensus.py). FRED 로 채운 act 를 같은 자료원 값으로 덮는다
            # (컨센서스와 견줄 값은 같은 곳에서 — FRED 지수로 직접 계산한 CPI 전월비가 반올림으로 0.1%p 어긋났다).
            try:
                from consensus import apply_consensus, update_history, update_official
                _full = os.environ.get("AV_FETCH_FULL", "").strip() in ("1", "true", "yes")
                _days = {}
                # 지난 회차 기록(평소 어긋나는 폭) — 직전 기록을 잇고, 일일 런은 1년치를 거꾸로 조금씩 훑어 채운다.
                # 같은 이름이 한 줄만 온 날(2026-11-10 미국 CPI)의 판별에도 이 기록을 쓴다.
                _prev_hist = ((prev or {}).get("economicCalendar") or {}).get("consensusHistory")
                _cst = apply_consensus(cal_data.get("events", []) or [], _prev_ev, full=_full, days_out=_days,
                                       hist=(_prev_hist or {}).get("series"))
                _prev_off = ((prev or {}).get("economicCalendar") or {}).get("officialHistory")
                if not _cst.get("blocked"):
                    # 두 기록은 서로의 조회일을 견줘 한쪽에만 빠진 날을 다시 묻는다(실패한 날 다시 묻기 — consensus._retry_*)
                    cal_data["consensusHistory"], _cst["history"] = update_history(
                        _prev_hist, _days, full=_full, peer=(_prev_off or {}).get("series"))
                    # 공식 발표값 기록 — 읽는 값(scripts/read_values.py)의 큰 숫자. 일일 런은 최근 10일 다시 훑기 + 1년 채우기
                    cal_data["officialHistory"], _cst["official"] = update_official(
                        _prev_off, _days, full=_full, peer=cal_data["consensusHistory"].get("series"))
                else:
                    if _prev_hist:
                        cal_data["consensusHistory"] = _prev_hist
                    if _prev_off:
                        cal_data["officialHistory"] = _prev_off
                data.setdefault("diagnostics", {})["calendarConsensus"] = _cst
                log(f"[Calendar] 컨센서스 {_cst}")
            except Exception as e:
                log(f"[Calendar] 컨센서스 오류: {e}")
                for _hk in ("consensusHistory", "officialHistory"):
                    _ph = ((prev or {}).get("economicCalendar") or {}).get(_hk)
                    if _ph and isinstance(cal_data, dict) and _hk not in cal_data:
                        cal_data[_hk] = _ph
            try:                                     # 나스닥이 비운 컨센서스 칸을 예비 출처로(발표값은 채우지 않는다)
                from consensus import fill_forecasts
                _fcst = fill_forecasts(cal_data.get("events", []) or [], _prev_ev, full=_daily_run)
                data.setdefault("diagnostics", {})["calendarForecast"] = _fcst
                log(f"[Calendar] 컨센서스 예비 출처 {_fcst}")
            except Exception as e:
                log(f"[Calendar] 컨센서스 예비 출처 오류: {type(e).__name__}")
            try:
                _kq = fill_kostat_cpi_act(cal_data.get("events", []) or [], _prev_ev)
                if _kq:
                    data.setdefault("diagnostics", {})["calendarKostat"] = {"filled": _kq}
            except Exception as e:
                log(f"[KOSTAT] 빠른 채움 오류: {e}")
            try:
                _fq = fill_fred_act(cal_data.get("events", []) or [])
                if _fq:
                    data.setdefault("diagnostics", {})["calendarFred"] = {"filled": _fq}
            except Exception as e:
                log(f"[FRED-ACT] 오류: {type(e).__name__}")
            if os.environ.get("BOK_FAST_ACT", "").strip() in ("1", "true", "yes"):
                try:
                    _bk = fill_bok_rate_act(cal_data.get("events", []) or [], _prev_ev)
                    if _bk:
                        data.setdefault("diagnostics", {})["calendarBok"] = {"filled": _bk}
                except Exception as e:
                    log(f"[BOK] 빠른 채움 오류: {e}")
            try:
                _bj = fill_boj_rate_act(cal_data.get("events", []) or [], _prev_ev)
                if _bj:
                    data.setdefault("diagnostics", {})["calendarBoj"] = {"filled": _bj}
            except Exception as e:
                log(f"[BOJ] 결정값 채움 오류: {e}")
            try:                                     # 발표값을 다 채운 뒤 — 다음 회차의 빈 「직전」 칸을 바로 앞 발표값으로
                from consensus import fill_last_value
                fill_last_value(cal_data.get("events", []) or [])
            except Exception as e:
                log(f"[Calendar] 직전 값 채움 오류: {type(e).__name__}")
            try:                                     # 공식 값이 act 를 덮었으면 beat 도 그 값으로(앞 값으로 센 판정을 남기지 않는다)
                recheck_calendar_beats(cal_data.get("events", []) or [])
            except Exception as e:
                log(f"[Calendar] beat 다시 세기 오류: {e}")
            data["economicCalendar"] = cal_data
            data["sources"]["economicCalendar"] = cal_data.get("source", "FRED")
            log(f"[Calendar] 수집 완료: {len(cal_data.get('events', []))}건 (백필 {cal_data.get('backfilled',0)})")
    except Exception as e:
        log(f"[Calendar] 수집 오류: {e}")

    # ── 이전 데이터 보존 (직전 빌드 머지) ─────────────────────
    # 외부 API 가 일시적으로 실패해도 사용자 화면이 비지 않도록,
    # 현재 빌드에서 비어 있는 주요 필드만 직전 data.json 의 값으로 복원.
    # 비어있지 않은 필드는 그대로 새 값 사용.
    #
    # 단, 등락 종목/ETF 는 보존 전에 재검증 — 직전 빌드가 검증 강화 이전에 통과한
    # 오염본(vol≈price 컬럼 어긋남, ±29.9% 상하한가 떼)일 수 있어, 그대로 보존하면
    # garbage 가 빌드를 넘어 무한 연명한다. 오염이면 빈 리스트로 비워
    # preserve 를 건너뛰게 하고 프론트가 '—' 처리하도록 한다.
    try:
        for topk in ("stockMovers", "etfMovers"):
            node = (prev or {}).get(topk)
            if not isinstance(node, dict):
                continue
            for lk, lst in list(node.items()):
                if isinstance(lst, list) and lst and not _is_valid_mover_list(lst):
                    node[lk] = []
                    log(f"[preserve] {topk}.{lk}: 직전 빌드 값이 오염(검증 실패) — 보존하지 않음")
    except Exception as e:
        log(f"[preserve] movers 재검증 오류 (무시): {e}")
    try:
        preserved = _preserve_from_prev(
            data, prev,
            keys=[
                # 등락 종목/ETF — KRX/pykrx/Naver 모두 실패 시 직전 값 유지
                "stockMovers.kospiGainers",
                "stockMovers.kospiLosers",
                "etfMovers.etfGainers",
                "etfMovers.etfLosers",
                # A19 — 칸별 보존은 _krx_a19 가 한다. 여기는 그 함수가 예외로 블록째 못 만든 경우의 안전망.
                "marketBreadth",
                "sectorMoves",
                # 뉴스 — Google/Naver/Bing 모두 실패 시 직전 값 유지
                "news",
                # 경제 캘린더 — FRED 실패 시 직전 값 유지
                "economicCalendar",
                # 부동산 — R-ONE/KOSIS 실패 시 직전 값 유지
                "realestate.kr",
                "realestate.us",
                # 시장심리 VKOSPI — 모든 소스 실패(예: investing.com 의 클라우드 IP 차단) 시
                # 직전 값+history 유지. history 자가축적과 함께 추이 차트가 비지 않게 한다.
                "sentiment.vkospi",
                # 거시 지표 (서브 카테고리별로 보존 — 한 국가만 실패해도 다른 국가 유지)
                "economicIndicators.kr",
                "economicIndicators.us",
                "economicIndicators.eu",
                "economicIndicators.jp",
                "economicIndicators.cn",
                "economicIndicators.uk",
                "economicIndicators.de",
            ],
            fresh_label="이전 빌드 보존",
        )
        if preserved:
            log(f"[preserve] 총 {preserved}개 필드를 직전 빌드 값으로 복원")
            data.setdefault("diagnostics", {})["preservedFields"] = preserved
    except Exception as e:
        log(f"[preserve] 머지 오류 (무시): {e}")

    # ── leaf 단위 지표 보강 (컨테이너 단위 보존의 사각지대 메우기) ──────
    # FRED 일시 실패로 economicIndicators.us 가 {dxy_idx} 처럼 '일부만 남으면'
    # 위 _preserve_from_prev 는 '비어있지 않음'으로 보고 건너뛴다 → VIX 등 손실.
    # 여기서 누락된 개별 지표만 직전 빌드 값으로 채워 전수 손실을 방지한다.
    try:
        deep = _preserve_indicators_deep(
            data, prev,
            container_keys=["economicIndicators", "realestate", "sentiment", "yieldCurve"],
        )
        if deep:
            log(f"[preserve-deep] 총 {deep}개 지표(leaf)를 직전 빌드 값으로 보강")
            dg = data.setdefault("diagnostics", {})
            dg["preservedMetricsDeep"] = deep
    except Exception as e:
        log(f"[preserve-deep] 머지 오류 (무시): {e}")

    # ── 한 점짜리 history 누적 ────────────────────────────────────────
    # ECOS KeyStatisticList(GDP·소매판매·실업률·가계신용)와 PMI 스크래핑은 응답이 '최신값
    # 하나'라 매 런 history 를 1점으로 덮어써 추세 차트를 그릴 수 없었다(2026-08 감사 S10,
    # 2026-09-24 재확인). 같은 소스일 때만 직전 빌드 history 와 합친다 — 소스가 바뀌면
    # 키 형식(YYYY-MM-01 / YYYYMM / YYYYQn)이 섞일 수 있어 합치지 않는다.
    try:
        _acc = _accumulate_short_histories(data, prev)
        if _acc:
            log(f"[history-acc] 한 점짜리 history {_acc}개 지표를 직전 빌드와 합침")
    except Exception as e:
        log(f"[history-acc] 오류 (무시): {e}")

    # 한국 물가 · 고용 · 산업활동 — 통계(ECOS)가 오기 전까지 보도자료 값을 「속보」로 싣는다
    for _flash in (kostat_flash.apply, kostat_flash.apply_cn):
        try:
            _flash(data, prev, _cal_get, log=log)
        except Exception as e:
            log(f"[속보] {_flash.__name__} 오류 (무시): {e!r}")

    # ── 8단계: 장중 시장 폭 · 속보→확정 교체 기록 · 수정치 · 한 카드 두 기간 표식 ──
    flash_lifecycle.apply_all(data, prev, now=now, get=requests.get, log=log, alts=_alts)

    # ── 단종/초장기 지연 PMI 정리 (preserve 부활 차단) ─────────────────
    # fetch_pmi_indicators 가 단종 시리즈(일본/중국 CLI 등, 400일+ 지연)를 폐기해도,
    # 위 preserve 단계가 직전 data.json 의 묵은 pmi_* 를 '누락 지표'로 보고 되살린다.
    # 여기서(preserve 이후) 한 번 더 걸러 묵은 값이 화면에 '현재값'으로 남지 않게 한다.
    try:
        now_naive = now.replace(tzinfo=None) if getattr(now, "tzinfo", None) else now
        dropped = []
        for cc, node in (data.get("economicIndicators") or {}).items():
            if not isinstance(node, dict):
                continue
            for mk in [k for k in node if k.startswith("pmi_")]:
                rec = node.get(mk) or {}
                try:
                    pd_ = datetime.strptime(str(rec.get("period", ""))[:10], "%Y-%m-%d")
                except (TypeError, ValueError):
                    continue
                if (now_naive - pd_).days > 400:
                    node.pop(mk, None)
                    dropped.append(f"{cc}.{mk}({rec.get('period')})")
        if dropped:
            log(f"[PMI] 단종/초장기 지연 지표 제거: {', '.join(dropped)} — 프론트는 '—' 표시")
    except Exception as e:
        log(f"[PMI] 묵은 지표 정리 오류 (무시): {e}")

    # ── 폐기(tombstone) 지표 정리 — preserve 부활 차단 ─────────────────
    # FRED 폐기로 FRED_INTL_INDICATORS 표에서 제거된 지표는 수집 소스가 없다. 그런데 위
    # preserve-deep 이 '현재 빌드에 없고 prev 에 있는 leaf'를 무조건 복원하므로, 표에서
    # 지워도 직전 data.json 의 묵은 값(일본 CPI 2021-06 등)이 매 런 되살아난다(재현 확인,
    # 2026-08 감사). 모든 preserve 이후인 여기서 명시적으로 제거한다.
    # 목록은 data_sla.TOMBSTONED — 판정표·지표 레지스트리도 같은 표를 본다(대체 소스가 생기면 거기서 뺀다).
    try:
        removed = data_sla.drop_tombstoned(data)
        if removed:
            log(f"[tombstone] 폐기 지표 제거: {', '.join(removed)} — 프론트는 '—' 표시")
    except Exception as e:
        log(f"[tombstone] 정리 오류 (무시): {e}")

    # ── 읽는 값(read) — 지수 · 금액 원값을 전년비 · 전월비 · 증감으로(기획서 3qh6Z7rw). 모든 preserve 뒤라야
    # 직전 값으로 이은 잎도 같은 규칙으로 다시 계산된다. 공식 발표값은 economicCalendar.officialHistory.
    try:
        import read_values
        _rv = read_values.attach(data)
        data.setdefault("diagnostics", {})["readValues"] = _rv
        log(f"[read] 읽는 값 {_rv['filled']}개(공식 {_rv['official']}) · 대조 어긋남 {len(_rv['mismatch'])}")
    except Exception as e:
        log(f"[read] 읽는 값 오류 (무시): {e}")

    # ── 등락 종목 이상치 표시 — 모든 preserve 가 끝난 뒤(보존 목록도 같은 규칙) ──
    try:
        for _k, _r in _guard_movers(data):
            log(f"[movers] suspect {_k} {_r.get('name')}({_r.get('code')}) {_r.get('price')}원 {_r.get('chg')}% — 기준가 변경 의심")
    except Exception as e:
        log(f"[movers] 이상치 표시 오류 (무시): {e}")

    # ── 차트 끝점 ↔ 실시간 spot 동기화 (소스 불일치 보정) ──────────
    # 모든 카드/상세 모달 차트가 data.history 를 공유하므로 한 번의 보정으로
    # 헤더 숫자와 차트 끝점 불일치(예: KOSPI 차트가 며칠 전에서 멈추는 문제)를 일괄 해결.
    # ── 시세 잎이 직전 빌드보다 옛 원천 시각으로 되돌아가지 않게(점검 판 3 1 · 6단계, 같은 기간이면 더 새 시각만 덮음) ──
    # 코스피 원천 시각이 자정 넘어 23:58 20:15:00 → 00:01 20:05:40 으로 거꾸로 갔다(2026-12-04). 직전 빌드 잎(경량 런이
    # 그사이 올린 것 포함)이 기간 · 원천 시각으로 더 새로우면 그 잎을 잇는다. 시각을 모르는 잎은 이 런 것 그대로.
    try:
        import merge_newer
        _back = merge_newer.keep_newer_leaves(data, prev or {}, "full", strict=True)
        if _back:
            log(f"[spot] 직전 빌드가 더 새 원천 시각 — 잎 {len(_back)}개 이음: {', '.join(f'{c}.{n}' for c, n in _back)}")
    except Exception as e:
        log(f"[spot] 잎 시각 비교 오류 (무시): {e}")
    try:
        _reconcile_history_with_spot(data, now, prev)
    except Exception as e:
        log(f"[reconcile] 오류 (무시): {e}")
    try:
        _yield_curve_compare_points(data)
    except Exception as e:
        log(f"[YC] 비교점 계산 오류: {e}")

    # 토스가 채운 등락 목록을 목록마다 적는다 — 「stockMovers」 · 「etfMovers」 출처 글자는 상승 · 하락 공용이라 한쪽만
    # 토스여도 둘 다 토스로 읽혔다(2026-10-12 검토). 최종 목록이 토스에서 받은 바로 그 객체일 때만(뒤 폴백이 갈아 끼웠거나
    # 직전 빌드 보존이면 아님). 묶음(build_bundles.toss_time)은 이 칸이 supplied 에 있을 때만 스냅샷 시각을 쓴다.
    for _blk, _k, _v in (("stockMovers", "kospiGainers", _tg), ("stockMovers", "kospiLosers", _tl),
                         ("etfMovers", "etfGainers", _snap_etf.get("etfGainers")),
                         ("etfMovers", "etfLosers", _snap_etf.get("etfLosers"))):
        if _v and (data.get(_blk) or {}).get(_k) is _v:
            data["sources"][f"{_blk}.{_k}"] = "토스증권 Open API"
    # 토스 연결상태 — sources 대입이 전부 끝난 마지막에 계산해야 supplied 가 정확하다.
    data.setdefault("diagnostics", {})["toss"] = toss_connection_status(data.get("sources"))
    if ahead.late:
        data["diagnostics"]["lateGroups"] = ahead.late        # 마감을 넘겨 직전 값을 이은 수집 함수
    dead_hosts = requests.dead_snapshot()
    if dead_hosts:
        data["diagnostics"]["deadHosts"] = dead_hosts
    if requests.rest:
        data["diagnostics"]["restingHosts"] = sorted(requests.rest)
    try:
        _ss = _source_status(requests.status_snapshot(),
                             ((prev or {}).get("diagnostics") or {}).get("sourceStatus"))
        _alert_dead_sources(_ss, _count_preserved(data))
        # KRX 는 이용신청이 서비스별이라 호스트 실패 수만으로는 어느 표가 미승인인지 모른다 — 401 엔드포인트를 적는다
        if _KRX_DENIED and isinstance(_ss.get("data-dbg.krx.co.kr"), dict):
            _ss["data-dbg.krx.co.kr"]["denied"] = sorted(_KRX_DENIED)
        _fc = _fsc_check(prev) if _daily_run else ((prev or {}).get("diagnostics") or {}).get("fscCheck")
        if _fc:
            data["diagnostics"]["fscCheck"] = _fc
        # 응답 없음이 이어져 이번 런 남은 KRX 호출을 건너뛰었으면 그 사실도 적는다(실패 수가 적어 보여도 끊긴 런이다)
        if _krx_fail_state()["cut"] and isinstance(_ss.get("data-dbg.krx.co.kr"), dict):
            _ss["data-dbg.krx.co.kr"]["cut"] = _krx_fail_state()["cut"]
        data["diagnostics"]["sourceStatus"] = _ss
    except Exception as e:
        log(f"[sourceStatus] 기록 오류 (무시): {e}")

    return data


# ============================================================
# Google News RSS — 카테고리별 기사 사전 페치
# ============================================================
# 카테고리 키 = 프론트엔드 newsItems/commodityNewsItems/macroNewsItems/calendarNewsItems
# 의 item.cat 필드와 1:1 매칭. 갱신 시 cat 별로 최대 5건씩 가져와 frontend 에 주입.
# ⚠ 쿼리는 감이 아니라 실측으로 고른다. 2026-09-21 Bing 실측: 같은 주제라도
# "금 시세 골드"는 최근 15일 기사가 3건인데 "금값 국제 금시세"는 9건, "LME 구리 가격
# 동향"은 7건인데 "구리 가격"은 10건이었다. 전문어·혼합어를 넣을수록 결과가 옛것으로
# 밀린다. 쿼리를 바꿀 때는 '최근 15일 통과 건수'를 세어 보고 바꿀 것.
NEWS_CATEGORY_QUERIES = {
    "채권":       "한국 국채 금리 동향",
    "외환":       "원달러 환율 시황",
    "주식":       "코스피 코스닥 시황",
    "원자재":     "WTI 국제유가 동향",
    "원유":       "WTI Brent 국제유가",
    "귀금속":     "금값 국제 금시세",
    "비철금속":   "구리 가격",
    "한국GDP":    "한국 GDP 성장률",
    "미국CPI":    "미국 CPI 인플레이션",
    "중국경기":   "중국 경기 PMI",
    "일본경기":   "일본 경기 BOJ",
    "독일경기":   "독일 경기 ZEW",
    "영국경기":   "영국 경기 BOE",
    "유로존":     "유로존 인플레이션 ECB",
    "한국수출":   "한국 수출 무역수지",
    "한국은행":   "한국은행 금통위 기준금리",
}

# ── 무키 직행 RSS 풀 폴백 ────────────────────────────────────────────
# Google/Bing 이 혼합어·전문어 쿼리(예: 'LME 구리 가격 동향', '영국 경기 BOE')에서 전패해
# 6개 카테고리가 빈 배열로 배포되던 문제(2026-08 감사). 발행사 직행 RSS 는 키·프록시가
# 필요 없고 GHA 러너 차단 사례가 없어 최후 폴백으로 쓴다. 풀은 런당 1회만 페치.
# 아래 3종은 2026-09-21 실측으로 추가했다 — 기존 5종 389건에 금속·일본 기사가
# 0건이라 귀금속·비철금속·일본경기가 폴백으로도 못 채워졌다. 후보를 재보고 실제로
# 해당 주제를 주는 것만 넣었다(머니투데이·이데일리·서울경제는 403/404/차단).
_KEYLESS_RSS_FEEDS = (
    "https://www.yna.co.kr/rss/economy.xml",
    "https://www.yna.co.kr/rss/international.xml",
    "https://www.yna.co.kr/rss/industry.xml",        # 비철·산업(실측 비철 1건)
    "https://www.yna.co.kr/rss/news.xml",            # 종합(실측 일본 3건)
    "https://www.mk.co.kr/rss/30100041/",
    "https://www.hankyung.com/feed/economy",
    "https://www.hankyung.com/feed/finance",
    "https://www.hankyung.com/feed/international",   # 국제(실측 일본 2건)
)
# 카테고리별 제목 매칭 키워드 (any-match). 풀이 일반 경제기사라 변별력 있는 단어만.
_KEYLESS_CATEGORY_KEYWORDS = {
    "채권":     ("국채", "채권", "금리"),
    "외환":     ("환율", "달러"),
    "주식":     ("코스피", "코스닥", "증시"),
    "원자재":   ("유가", "원자재", "WTI", "원유"),
    "원유":     ("유가", "원유", "WTI", "브렌트"),
    "귀금속":   ("금값", "금 시세", "금시세", "귀금속", "금괴", "골드바", "금 가격"),
    "비철금속": ("구리", "구리값", "니켈", "알루미늄", "아연", "LME", "비철", "광물", "제련"),
    "한국GDP":  ("GDP", "성장률"),
    "미국CPI":  ("미국 물가", "CPI", "인플레이션", "연준", "파월", "연방준비", "물가"),
    "중국경기": ("중국",),
    "일본경기": ("일본", "BOJ", "엔화", "엔저", "닛케이", "일본은행"),
    "독일경기": ("독일",),
    "영국경기": ("영국", "BOE", "파운드", "영란은행"),
    "유로존":   ("유로", "ECB"),
    "한국수출": ("수출", "무역수지", "통관"),
    "한국은행": ("한국은행", "기준금리", "금통위"),
}
# 오탐 차단 — 위 키워드는 부분 문자열 매칭이라 다른 단어 안에 들어가면 그대로 걸린다.
# 실측(2026-09-21): "고인 보험금, 유가족이 찾고 받기 쉬워졌다"가 '유가'에 걸려 원유
# 기사로 배포됐고, 그것이 이례 알림의 '왜 움직였나' 자리에 붙었다 — 없느니만 못하다.
# (키워드, 그 키워드가 들어간 오탐 어휘들). 제목에 오탐 어휘가 있으면 그 키워드는 무효.
# 오탐 표·판정은 scripts/kwmatch.py 단일 원천 — send_kakao_digest.focus_news 도 같은 것을 쓴다
# (종전엔 두 곳이 각자 `k in title` 이라 한쪽만 고쳐도 다른 쪽에서 같은 오탐이 계속 났다).
import kwmatch as _kwmatch

_KEYWORD_FALSE_FRIENDS = _kwmatch.FALSE_FRIENDS


def _kw_hit(title, kws):
    """제목이 키워드 중 하나에 실제로 걸리는지 — 오탐 어휘는 제외하고 판정."""
    return _kwmatch.hit(title, kws)


_keyless_pool_cache = None


def fetch_keyless_rss_pool(timeout=10):
    """발행사 직행 RSS 5종을 합쳐 {title, url, isoDate, pubDate} 풀 반환 (런당 1회 캐시)."""
    global _keyless_pool_cache
    if _keyless_pool_cache is not None:
        return _keyless_pool_cache
    pool, seen = [], set()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
               "Accept": "application/rss+xml,application/xml,text/xml,*/*"}
    for feed in _KEYLESS_RSS_FEEDS:
        try:
            r = requests.get(feed, timeout=timeout, headers=headers)
            if r.status_code != 200:
                log(f"[KeylessRSS] {feed} HTTP {r.status_code}")
                continue
            root = ET.fromstring(r.content)
            for item in root.iter("item"):
                def _t(tag):
                    el = item.find(tag)
                    return (el.text or "").strip() if el is not None and el.text else ""
                title, url, pub = _t("title"), _t("link"), _t("pubDate")
                iso = ""
                if pub:
                    try:
                        from email.utils import parsedate_to_datetime
                        iso = parsedate_to_datetime(pub).strftime("%Y-%m-%d")
                    except Exception:
                        iso = ""
                if title and url and url not in seen:
                    seen.add(url)
                    pool.append({"title": title, "url": url, "isoDate": iso, "pubDate": pub})
        except Exception as e:
            log(f"[KeylessRSS] {feed} 실패: {e}")
    _keyless_pool_cache = pool
    log(f"[KeylessRSS] 풀 {len(pool)}건 확보 (피드 {len(_KEYLESS_RSS_FEEDS)}종)")
    return pool


def _decode_gnews_url(g_url):
    """Google News RSS 의 base64 인코딩된 article URL 에서 원본 URL 추출."""
    try:
        m = re.search(r"/articles/([A-Za-z0-9_-]+)", g_url or "")
        if not m:
            return None
        b64 = m.group(1).replace("-", "+").replace("_", "/")
        b64 += "=" * (-len(b64) % 4)
        import base64
        raw = base64.b64decode(b64, validate=False).decode("latin-1", errors="ignore")
        idx = raw.find("http")
        if idx < 0:
            return None
        end = idx
        while end < len(raw) and 0x20 <= ord(raw[end]) < 0x7f:
            end += 1
        decoded = raw[idx:end]
        if re.match(r"^https?://[a-z0-9.\-]+\.[a-z]{2,}/", decoded, re.I):
            return decoded
    except Exception:
        pass
    return None


def _resolve_redirect(url, timeout=8):
    """Google News redirect URL 을 따라가 최종 publisher URL 획득.

    Google News URL 형식이 점진적으로 변하여 base64 디코드가 실패하는 케이스 보강.
    HTTP HEAD/GET 으로 redirect chain 을 따라가 r.url 의 최종 URL 을 반환.
    """
    try:
        # HEAD 가 redirect 정보를 더 빨리 줌
        r = requests.head(url, timeout=timeout, allow_redirects=True,
                          headers={"User-Agent": "Mozilla/5.0"})
        if r.url and "news.google.com" not in r.url:
            return r.url
        # HEAD 가 차단되면 GET 으로 재시도 (stream=True 로 본문 받지 않음)
        r = requests.get(url, timeout=timeout, allow_redirects=True, stream=True,
                         headers={"User-Agent": "Mozilla/5.0"})
        r.close()
        if r.url and "news.google.com" not in r.url:
            return r.url
    except Exception:
        pass
    return None


def _is_publisher_home(url):
    """URL 이 publisher 홈페이지인지 판정 — 경로 없거나 단순 슬래시일 때 True.

    예: https://www.yna.co.kr → True (홈페이지)
         https://www.yna.co.kr/view/AKR20260522 → False (기사)
    홈페이지 URL 은 기사 링크로 부적합하므로 다음 우선순위로 폴백해야 함.
    """
    if not url:
        return True
    try:
        from urllib.parse import urlparse
        p = urlparse(url)
        path = (p.path or "").strip("/")
        if not path or path in ("", "index.html", "main.html", "home", "main"):
            return True
        # 경로가 너무 짧으면 (예: /m, /news) 카테고리 페이지일 가능성 — 5자 미만이면 의심
        if len(path) < 5 and "?" not in url and "#" not in url:
            return True
        return False
    except Exception:
        return False


def _gnews_resolve_via_html(g_url, timeout=8):
    """Google News 기사 URL 을 HTML 페이지에서 redirect URL 추출.

    `news.google.com/articles/...` 페이지는 JS-based redirect 인 경우가 많아
    HTTP HEAD/GET 의 allow_redirects 로는 따라갈 수 없음. HTML 본문에서
    `data-n-au="<URL>"` 또는 meta refresh URL 을 직접 추출한다.
    """
    try:
        r = requests.get(
            g_url, timeout=timeout, allow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0 Safari/537.36"},
        )
        # 최종 redirect 가 news.google.com 외부면 그것이 publisher URL
        if r.url and "news.google.com" not in r.url:
            return r.url
        html = r.text or ""
        # 패턴 1: data-n-au="https://..."
        m = re.search(r'data-n-au="(https?://[^"]+)"', html)
        if m and "news.google.com" not in m.group(1):
            return m.group(1)
        # 패턴 2: <meta http-equiv="refresh" content="0;URL=https://...">
        m = re.search(r'http-equiv="refresh"[^>]*content="[^"]*URL=(https?://[^"]+)"', html, re.I)
        if m and "news.google.com" not in m.group(1):
            return m.group(1)
        # 패턴 3: JS 변수 안의 URL — "url":"https://..."
        m = re.search(r'"(https?://(?!news\.google\.com)[^"]+\.(?:html|do|asp|php|jsp|nhn|naver|kr/[^"]+))"', html)
        if m:
            return m.group(1)
    except Exception:
        pass
    return None


def _extract_real_url(item_xml):
    """RSS item XML 에서 실제 기사 URL 추출.

    우선순위 (publisher 홈페이지가 아닌 실제 기사 URL 을 얻는 데 최적화):
      1) description 내 외부 사이트 링크 (경로 있는 기사 URL)
      2) Google News URL base64 디코드 (성공 시 publisher 기사 URL)
      3) Google News URL HTML 페이지에서 redirect URL 추출 (JS-based redirect 회피)
      4) Google News URL HTTP redirect 추적 (HEAD/GET)
      5) source url 속성 — 단, publisher 홈페이지가 아닐 때만
      6) Google News URL 원본 (최후 — 브라우저가 클릭 시 redirect)
    """
    desc = ""
    link = ""
    guid = ""
    src_url = ""
    for child in item_xml:
        tag = child.tag.split("}")[-1]
        if tag == "description":
            desc = child.text or ""
        elif tag == "link":
            link = child.text or ""
        elif tag == "guid":
            guid = child.text or ""
        elif tag == "source":
            src_url = child.attrib.get("url", "")
    # 1) description 안의 외부 링크 (google news 외) — 가장 신뢰성 있는 기사 URL
    m = re.search(r'href="(https?://(?!news\.google\.com)[^"]+)"', desc)
    if m and not _is_publisher_home(m.group(1)):
        return m.group(1)
    # 2) Google News URL → base64 디코드
    for cand in (link, guid):
        if cand and "news.google.com" in cand:
            decoded = _decode_gnews_url(cand)
            if decoded and not _is_publisher_home(decoded):
                return decoded
    # 3) Google News HTML 페이지에서 redirect URL 추출 (JS-based)
    for cand in (link, guid):
        if cand and "news.google.com" in cand:
            resolved = _gnews_resolve_via_html(cand)
            if resolved and not _is_publisher_home(resolved):
                return resolved
    # 4) HTTP redirect 추적
    for cand in (link, guid):
        if cand and "news.google.com" in cand:
            resolved = _resolve_redirect(cand)
            if resolved and not _is_publisher_home(resolved):
                return resolved
    # 5) source url 속성 — publisher 홈페이지만 가능하므로 마지막 폴백
    if src_url and "news.google.com" not in src_url and not _is_publisher_home(src_url):
        return src_url
    # 6) 원본 Google News URL — 브라우저가 클릭 시 redirect 처리
    return link or guid or ""


def fetch_news_articles(query, count=5, timeout=10):
    """Google News RSS 에서 query 에 매칭되는 최신 기사 리스트 반환.

    GHA 러너 IP가 Google News에 차단되는 케이스 회피 — 직접 → CORS 프록시 폴백.

    ⚠ 알려진 손실(2026-09-21 실측): Google 이 RSS 링크를 `news.google.com/rss/articles/
    CBMi…` 형식으로 바꾼 뒤 _extract_real_url 의 1~3단계가 전부 실패한다 — description
    에 외부 링크가 없고, base64 디코드가 안 되며, HTTP 리다이렉트를 따라가도 원문이
    아니라 google 페이지가 나온다(JS 기반 이동). 그래서 여기서 15건을 수집해도
    _is_good_article_url 이 전량 버린다. **모든 카테고리가 이 손실을 겪고 있고**,
    Bing·키리스 RSS 가 잘 잡히는 주제만 티가 안 났을 뿐이다.
    원문 복원에는 Google 내부 batchexecute API 가 필요한데 비공식이라 자주 깨지고
    기사당 요청이 하나씩 더 붙는다(런당 80~240회). 그래서 복원하지 않고, 쿼리·소스
    다변화로 메운다. 이 전제가 바뀌면(디코드가 다시 되면) 커버리지가 크게 는다.

    반환: [{"title": str, "url": str, "isoDate": "YYYY-MM-DD", "pubDate": str}]
    """
    rss_url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=ko&gl=KR&ceid=KR:ko"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
        "Accept": "application/rss+xml,application/xml,text/xml,*/*",
    }
    xml_text = None
    candidates = [rss_url]
    if _is_daily_run():        # allorigins 는 일일 런에서만(풀·경량 런은 매번 시간 초과) — corsproxy · codetabs 는 2026-11-04 뺐다
        candidates.append(f"https://api.allorigins.win/raw?url={quote_plus(rss_url)}")
    for url in candidates:
        try:
            r = requests.get(url, timeout=timeout, headers=headers)
            if r.status_code == 200 and r.text and len(r.text) > 100:
                xml_text = r.text
                break
            else:
                continue
        except Exception:
            continue
    if not xml_text:
        log(f"[News] '{query}' 모든 시도 실패 (Google News 차단)")
        return []
    try:
        root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    except Exception as e:
        log(f"[News] '{query}' RSS XML 파싱 실패: {e}")
        return []
    out = []
    for item in root.iter("item"):
        title_el = item.find("title")
        pub_el = item.find("pubDate")
        title = (title_el.text or "").strip() if title_el is not None else ""
        # Google News 가 "제목 - 출처" 형식으로 붙이는 suffix 제거
        title = re.sub(r"\s*-\s*[^-]+$", "", title).strip()
        pub_date = (pub_el.text or "").strip() if pub_el is not None else ""
        iso_date = None
        if pub_date:
            try:
                from email.utils import parsedate_to_datetime
                iso_date = parsedate_to_datetime(pub_date).strftime("%Y-%m-%d")
            except Exception:
                iso_date = None
        url = _extract_real_url(item)
        if title and url:
            out.append({"title": title, "url": url, "isoDate": iso_date or "", "pubDate": pub_date})
        if len(out) >= count:
            break
    if out:
        log(f"[News] '{query}' {len(out)}건 수집 (1위: {out[0]['title'][:30]}…)")
    else:
        log(f"[News] '{query}' 기사 없음")
    return out


def fetch_naver_search_news(query, count=5, timeout=8):
    """네이버 검색 OpenAPI 로 뉴스 검색 — 공식 API, 안정적이고 실제 기사 URL 반환.

    NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 가 secrets 에 설정된 경우에만 동작.
    Google News 가 실패한 카테고리 보강용.
    """
    if not (NAVER_CLIENT_ID and NAVER_CLIENT_SECRET):
        return []
    try:
        r = requests.get(
            "https://openapi.naver.com/v1/search/news.json",
            params={"query": query, "display": count, "sort": "date"},
            headers={
                "X-Naver-Client-Id": NAVER_CLIENT_ID,
                "X-Naver-Client-Secret": NAVER_CLIENT_SECRET,
                "User-Agent": "economic-site/1.0",
            },
            timeout=timeout,
        )
        if r.status_code != 200:
            log(f"[NaverSearch] '{query}' HTTP {r.status_code} {r.text[:200]}")
            return []
        items = r.json().get("items", [])
    except Exception as e:
        log(f"[NaverSearch] '{query}' 오류: {e}")
        return []
    out = []
    for it in items[:count]:
        # 네이버 검색 API 는 HTML 엔티티/태그를 포함해 반환 → 제거
        title = re.sub(r"<[^>]+>", "", it.get("title", "")).replace("&quot;", '"') \
                  .replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").strip()
        # originallink 가 publisher 의 원본 기사 URL (네이버 link 보다 우선)
        url = (it.get("originallink") or it.get("link") or "").strip()
        pub_date = it.get("pubDate", "")
        iso_date = ""
        if pub_date:
            try:
                from email.utils import parsedate_to_datetime
                iso_date = parsedate_to_datetime(pub_date).strftime("%Y-%m-%d")
            except Exception:
                iso_date = ""
        if title and url:
            out.append({"title": title, "url": url, "isoDate": iso_date, "pubDate": pub_date})
    if out:
        log(f"[NaverSearch] '{query}' {len(out)}건 수집 (1위: {out[0]['title'][:30]}…)")
    return out


def fetch_bing_news_articles(query, count=5, timeout=10):
    """Bing News RSS — Google News 차단 시 대체 소스.

    Bing News RSS 는 한국어 쿼리도 지원하며 GHA 러너에서 차단 사례가 거의 없음.
    URL 형식이 publisher 직접 링크 (redirect 없음) 라 _is_publisher_home 검증 통과율 ↑.
    """
    rss_url = (
        f"https://www.bing.com/news/search?q={quote_plus(query)}"
        f"&format=rss&setmkt=ko-KR&setlang=ko"
    )
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
        "Accept": "application/rss+xml,application/xml,text/xml,*/*",
    }
    candidates = [rss_url]
    if _is_daily_run():        # allorigins 는 일일 런에서만 — corsproxy 는 2026-11-04 뺐다
        candidates.append(f"https://api.allorigins.win/raw?url={quote_plus(rss_url)}")
    xml_text = None
    for url in candidates:
        try:
            r = requests.get(url, timeout=timeout, headers=headers)
            if r.status_code == 200 and r.text and len(r.text) > 100:
                xml_text = r.text
                break
        except Exception:
            continue
    if not xml_text:
        return []
    try:
        root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    except Exception:
        return []
    out = []
    for item in root.iter("item"):
        title_el = item.find("title")
        link_el = item.find("link")
        pub_el = item.find("pubDate")
        title = (title_el.text or "").strip() if title_el is not None else ""
        url = (link_el.text or "").strip() if link_el is not None else ""
        pub_date = (pub_el.text or "").strip() if pub_el is not None else ""
        iso_date = None
        if pub_date:
            try:
                from email.utils import parsedate_to_datetime
                iso_date = parsedate_to_datetime(pub_date).strftime("%Y-%m-%d")
            except Exception:
                iso_date = None
        # Bing 의 URL 은 종종 https://www.bing.com/news/apiclick.aspx?...&url=<encoded> 형태
        # 실제 기사 URL 추출
        m_url = re.search(r"[?&]url=(https?[^&]+)", url)
        if m_url:
            try:
                from urllib.parse import unquote
                url = unquote(m_url.group(1))
            except Exception:
                pass
        if title and url and "bing.com" not in url:
            out.append({"title": title, "url": url, "isoDate": iso_date or "", "pubDate": pub_date})
        if len(out) >= count:
            break
    if out:
        log(f"[BingNews] '{query}' {len(out)}건 수집 (1위: {out[0]['title'][:30]}…)")
    return out


def fetch_news_all_feeds():
    """모든 카테고리 별로 최대 5건씩 페치하여 카테고리→[articles] 매핑 반환.

    페치 순서 (publisher 홈페이지가 아닌 실제 기사 URL 우선):
      1) Naver Search API (originallink = publisher 직접 기사 URL, NAVER_CLIENT_ID/SECRET 있을 때)
      2) Google News RSS (직접 + CORS 프록시 폴백, URL 검증 통과한 것만)
      3) Bing News RSS (Google 차단 케이스 보강 — publisher 직접 링크)
      4) 결과 합쳐 최대 5건 (publisher 홈페이지 URL 은 제외, 중복 url 제거)

    실패한 카테고리는 빈 리스트로 채우고, 나머지는 전부 시도.
    """
    result = {"lastFetched": datetime.now(KST).isoformat()}
    naver_available = bool(NAVER_CLIENT_ID and NAVER_CLIENT_SECRET)
    if naver_available:
        log("[News] 네이버 검색 OpenAPI 활성 (PRIMARY)")
    else:
        log("[News] NAVER_CLIENT_ID/SECRET 미설정 — Google News RSS 만 사용 (publisher 홈페이지 URL 회귀 위험 ↑)")

    # 사용자 요구: 최근 15일 이내 기사만 표시. iso 날짜가 오늘-15일 보다 오래된 기사 제외.
    now_kst = datetime.now(KST)
    cutoff_iso = (now_kst - timedelta(days=15)).strftime("%Y-%m-%d")
    today_iso  = now_kst.strftime("%Y-%m-%d")
    log(f"[News] 15일 cutoff: {cutoff_iso} ~ {today_iso} 사이 기사만 채택 (미래 발행일 거부)")

    def _is_good_article_url(u):
        """기사 URL 검증 — 빈 값, google news 직링크, publisher 홈페이지/검색결과는 제외."""
        if not u or u == "#":
            return False
        if "news.google.com" in u:
            return False  # 디코드 실패한 raw google URL 은 클릭해도 redirect 안 따라가므로 제외
        # 검색결과 페이지 / 일반 검색 호스트 제외 (사용자가 "신문사 홈페이지" 로 인식)
        SEARCH_HOSTS = ("search.naver.com", "m.search.naver.com",
                        "search.daum.net", "www.bing.com", "google.com")
        try:
            from urllib.parse import urlparse
            host = (urlparse(u).hostname or "").lower()
            if any(host == h or host.endswith("." + h) for h in SEARCH_HOSTS):
                return False
        except Exception:
            pass
        if _is_publisher_home(u):
            return False
        return True

    def _is_recent(article):
        """isoDate 가 15일 이내인지 검사. isoDate 가 없거나 미래/과거 범위 밖이면 거부."""
        iso = (article.get("isoDate") or "").strip()
        # isoDate 없으면 pubDate 에서 재파싱 시도
        if not iso:
            pub = (article.get("pubDate") or "").strip()
            if pub:
                try:
                    from email.utils import parsedate_to_datetime
                    iso = parsedate_to_datetime(pub).strftime("%Y-%m-%d")
                    article["isoDate"] = iso  # 후속 처리를 위해 저장
                except Exception:
                    iso = ""
        if not iso:
            # 사용자 요구: 15일 이내 실제 기사만. 날짜 미상은 거부.
            return False
        # 미래 발행일 (RSS 가 가끔 잘못된 미래 날짜를 주는 케이스) 거부
        if iso > today_iso:
            return False
        return iso >= cutoff_iso

    def _filter_keep(article):
        return _is_good_article_url(article.get("url")) and _is_recent(article)

    for cat, query in NEWS_CATEGORY_QUERIES.items():
        articles = []
        seen_urls = set()
        # 1) Naver Search 우선 — originallink 가 publisher 직접 기사 URL, sort=date 로 최신순
        if naver_available:
            try:
                for na in fetch_naver_search_news(query, count=10):
                    if _filter_keep(na) and na["url"] not in seen_urls:
                        articles.append(na)
                        seen_urls.add(na["url"])
                        if len(articles) >= 5:
                            break
            except Exception as e:
                log(f"[NaverSearch] '{cat}' 예외: {e}")
        # 2) Google News RSS 로 부족분 보강
        if len(articles) < 5:
            try:
                for ga in fetch_news_articles(query, count=15):
                    if _filter_keep(ga) and ga["url"] not in seen_urls:
                        articles.append(ga)
                        seen_urls.add(ga["url"])
                        if len(articles) >= 5:
                            break
            except Exception as e:
                log(f"[News] Google '{cat}' 예외: {e}")
        # 3) Bing News RSS 로 추가 보강 — Google/Naver 모두 실패한 케이스 회복
        if len(articles) < 5:
            try:
                for ba in fetch_bing_news_articles(query, count=10):
                    if _filter_keep(ba) and ba["url"] not in seen_urls:
                        articles.append(ba)
                        seen_urls.add(ba["url"])
                        if len(articles) >= 5:
                            break
            except Exception as e:
                log(f"[BingNews] '{cat}' 예외: {e}")
        # 3.5) 무키 직행 RSS 풀 폴백 — Google/Bing 전패 카테고리(빈 배열 배포) 회복
        if len(articles) < 3:
            kws = _KEYLESS_CATEGORY_KEYWORDS.get(cat) or (query.split()[0],)
            try:
                for pa in fetch_keyless_rss_pool():
                    if _kw_hit(pa["title"], kws) and _filter_keep(pa) \
                            and pa["url"] not in seen_urls:
                        articles.append(pa)
                        seen_urls.add(pa["url"])
                        if len(articles) >= 5:
                            break
            except Exception as e:
                log(f"[KeylessRSS] '{cat}' 폴백 예외: {e}")
        # 4) 그래도 부족하면 Naver Search 키워드를 좀 더 일반화해서 재시도
        if len(articles) < 3 and naver_available:
            try:
                for na in fetch_naver_search_news(query.split()[0], count=10):
                    if _filter_keep(na) and na["url"] not in seen_urls:
                        articles.append(na)
                        seen_urls.add(na["url"])
                        if len(articles) >= 5:
                            break
            except Exception:
                pass
        if articles:
            log(f"[News] '{cat}' 최종 {len(articles)}건 (15일 cutoff {cutoff_iso} 적용)")
        else:
            log(f"[News] '{cat}' 15일 이내 기사 0건 — 빈 카테고리")
        result[cat] = articles[:5]
        _time.sleep(0.3)  # rate-limit 회피
    return result


# ============================================================
# 경제 캘린더 (Economic Calendar) — 매일 09:00/22:00 KST 갱신
# ============================================================
# 사용자 요구: 오늘 8시 이후 발표되는 지표를 매일 오전 9시 / 오후 10시에 갱신.
# FRED 의 release dates 와 ECOS 의 발표 시리즈를 활용해 미·한 주요 발표 일정을 가져옴.
# 프론트엔드 calEvents (하드코드) 와 머지될 수 있도록 동일 스키마 사용:
#   {dt: 'MM.DD HH:MM', cc, name, stars, prev, fore, act, beat}

# FRED 주요 release_id → (cc, 한국어 지표명, 중요도, 발표 시각 KST)
# FRED Release IDs: https://api.stlouisfed.org/fred/releases?api_key=...
# ⚠ 데이터 정합성 원칙: 각 release_id 의 '발표일' 만 빌리고 '실제값' 은 아래
# CALENDAR_INDICATOR_MAP 이 가리키는 FRED 시리즈에서 백필한다. 따라서 라벨(지표명)은
# 반드시 그 값의 출처와 일치해야 한다. (과거 결함: 라벨과 값 출처가 어긋나
#  'ISM PMI = 5.4'(실제 OECD BCI), '주택지표(NAR) = 1465'(실제 주택착공) 처럼 표시됨.)
# FRED 에 없거나(ISM·ADP=민간 독점), 우리 데이터셋에 매칭 시리즈가 없는(미시간 심리·주간
# 실업수당) 지표는 잘못된 값을 보여주므로 캘린더에서 제외한다.
#
# ⚠ release_id → 이름은 2026-10-05 에 FRED 사이트(release?rid=N · series 페이지의 'Series from …')로 실측해 고쳤다.
#   옛 표는 id 가 거의 다 어긋나 있었다: 11=Employment Cost Index 를 NFP 로(그래서 NFP 가 분기말 10/30 에 찍혔다),
#   50=Employment Situation(진짜 NFP) 을 산업생산으로, 53=GDP 를 주택착공으로, 13=G.17 산업생산을 소매판매로,
#   14=G.19 소비자신용을 GDP 로, 15=G.5 환율을 PCE 로, 18=H.15 금리(매일)를 PPI 로, 151=Personal Income by State
#   (연·분기 몇 건)를 FOMC 로 적었다. FOMC 는 FRED 가 아니라 연준 공식 일정(_parse_fomc)에서 받는다(아래 _cal_sources).
# 시각은 미국 동부 현지(ET) — KST 변환은 서머타임(3월 둘째 일요일~11월 첫 일요일)을 따라 _us_et_kst 가 한다.
FRED_KEY_RELEASES = {
    10:  ("US", "미국 CPI (전월비)",          3, "08:30"),   # Consumer Price Index
    50:  ("US", "미국 비농업고용(NFP)",       3, "08:30"),   # Employment Situation
    9:   ("US", "미국 소매판매",              2, "08:30"),   # Advance Monthly Sales for Retail and Food Services
    53:  ("US", "미국 GDP",                  3, "08:30"),   # Gross Domestic Product
    54:  ("US", "미국 PCE 물가지수",          3, "08:30"),   # Personal Income and Outlays
    46:  ("US", "미국 PPI",                  2, "08:30"),   # Producer Price Index
    13:  ("US", "미국 산업생산",              2, "09:15"),   # G.17 Industrial Production and Capacity Utilization
    27:  ("US", "미국 주택착공 (Housing Starts)", 2, "08:30"),  # New Residential Construction · FRED:HOUST (천 호, 연환산)
}


def _us_dst(d):
    """미국 서머타임(EDT) 여부 — 3월 둘째 일요일 ~ 11월 첫 일요일 전날."""
    mar, nov = date_cls(d.year, 3, 1), date_cls(d.year, 11, 1)
    return (mar + timedelta(days=(6 - mar.weekday()) % 7 + 7)) <= d < (nov + timedelta(days=(6 - nov.weekday()) % 7))


def _us_et_kst(d, hhmm):
    """미국 동부 현지 날짜·시각 → (KST 날짜, 'HH:MM'). EDT+13h · EST+14h — 14:00 ET 의 FOMC 는 다음 날 새벽이 된다."""
    k = datetime(d.year, d.month, d.day, int(hhmm[:2]), int(hhmm[3:5])) + timedelta(hours=13 if _us_dst(d) else 14)
    return k.date(), k.strftime("%H:%M")

# 캘린더 이벤트 → data["economicIndicators"] 경로 매핑.
# 서버측 자동 백필 (auto-backfill calendar actuals) 에서 사용.
# 각 항목: (dotted-path, "fmt" 함수, lower_is_positive?)
# - fmt: "pct1" = "%.1f%%", "pct2" = "%.2f%%", "raw1" = "%.1f", "k" = "%dK"
# - lower_is_positive: True 면 act < fore 가 긍정 (CPI/실업률), False/None 이면 act > fore
# 일정 칸만 쓰는 잎 — 화면 카드(지표 레지스트리)가 없다. test_check_releases 가 레지스트리 대조에서 뺀다.
CAL_ONLY_LEAVES = {"economicIndicators.kr.ip_all_kr", "economicIndicators.kr.employed_kr"}

CALENDAR_INDICATOR_MAP = {
    # 한국 — 대부분 발표 형식이 % 변화율 (전월비/전년비)
    "한국은행 금통위 회의":   ("economicIndicators.kr.base_rate_kr", "pct2", False),
    "한국 소비자물가지수(CPI)": ("economicIndicators.kr.cpi_kr", "yoy1", True),  # 전년비
    "한국 5월 소비자물가(CPI)": ("economicIndicators.kr.cpi_kr", "yoy1", True),
    "한국 1분기 GDP (확정)":  ("economicIndicators.kr.gdp_kr", "mom1", False),
    "한국 수출입 동향":       ("economicIndicators.kr.exports_kr", "yoy1", False),
    "한국 5월 수출입 동향":   ("economicIndicators.kr.exports_kr", "yoy1", False),
    "한국 산업생산지수":      ("economicIndicators.kr.ip_kr", "mom1", False),
    "한국 제조업 PMI":        ("economicIndicators.kr.pmi_kr", "raw1", False),
    # 일정표(A19 공식 페이지)가 실제로 내는 이름 — 2026-10-05. 산업활동동향(전산업생산)·고용동향(취업자 증감)은 짝이 되는
    # 잎이 없어 비워 뒀다(ip_kr 은 광공업생산, unemployment_kr 은 실업률이라 헤드라인이 다르다 — 라벨↔값 정합성).
    # 2026-11-04 헤드라인과 같은 잎을 따로 받는다(#178) — 전산업생산지수 계절조정 전월비 · 취업자(원계열) 전년동월 증감.
    # 두 잎은 화면 카드 없이 이 칸만 쓴다(CAL_ONLY_LEAVES). 잎이 data.json 에 생긴 뒤에 이었다 — 표의 잎이 data.json 에
    # 있어야 한다는 시험(test_check_releases)이 수집 앞 관문이라, 한 커밋에 넣으면 수집이 막힌다.
    "한국 산업활동동향":      ("economicIndicators.kr.ip_all_kr", "mom1", False),
    "한국 고용동향":          ("economicIndicators.kr.employed_kr", "ykd", False),
    "한국 소비자물가동향":    ("economicIndicators.kr.cpi_kr", "yoy1", True),     # 전년동월비 = 헤드라인 그대로, refPeriod 월 관측만
    "한국은행 금통위 (통화정책방향)": ("economicIndicators.kr.base_rate_kr", "pct2", False),
    # 미국 — CPI/PPI/소매/산업생산은 전월비 % 발표가 표준
    # ⚠ 각 라벨은 FRED 시리즈와 일치해야 한다(라벨↔값 정합성). ISM(독점)·ADP(독점)·
    #   미시간 심리·주간 실업수당 청구는 매칭 시리즈가 없어 제거했다(잘못된 값 표시 방지).
    "미국 CPI (전월비)":      ("economicIndicators.us.cpi_us", "mom1", True),
    "미국 CPI (전년비)":      ("economicIndicators.us.cpi_us", "yoy1", True),
    "미국 PCE 물가지수":      ("economicIndicators.us.pce_us", "mom1", True),
    "미국 실업률":            ("economicIndicators.us.unemployment", "raw1", True),  # 실업률은 %p 그 자체
    # FOMC 결정 = 목표금리 상한(DFEDTARU, 일간·결정 즉시 반영) — 월평균 실효금리 ff_rate 는 결정 당월에 안 바뀐다.
    "미국 FOMC 회의":         ("economicIndicators.us.ff_target", "pct2", False),
    # GDP 는 명목 수준의 전기비%가 아니라 BEA 실질 성장률(전기비 연율) 시리즈를 그대로 표시.
    "미국 1분기 GDP (2차)":   ("economicIndicators.us.gdp_growth_us", "pct1", False),
    "미국 GDP":               ("economicIndicators.us.gdp_growth_us", "pct1", False),
    # NFP 는 PAYEMS '수준' 이 아니라 '전월 대비 증감(천명)' 이 발표 헤드라인 — kd(delta) 사용.
    "미국 비농업고용(NFP)":   ("economicIndicators.us.nfp_us", "kd", False),
    "미국 PPI":               ("economicIndicators.us.ppi_us", "mom1", True),
    "미국 소매판매":          ("economicIndicators.us.retail_us", "mom1", False),
    "미국 산업생산":          ("economicIndicators.us.ip_us", "mom1", False),
    # 주택착공(HOUST) — 천 호(연환산). 과거 '주택지표(NAR)' 오라벨 수정.
    "미국 주택착공 (Housing Starts)": ("realestate.us.housing_starts", "raw1", False),
    # 유로존
    "유로존 CPI (전년비)":    ("economicIndicators.eu.cpi_eu", "yoy1", True),
    "ECB 통화정책회의":       ("economicIndicators.eu.base_rate_eu", "pct2", False),
    "ECB 통화정책 결정":      ("economicIndicators.eu.base_rate_eu", "pct2", False),   # 일정표 실제 이름(예금금리)
    "유로존 제조업 PMI":      ("economicIndicators.eu.pmi_eu", "raw1", False),
    # 일본
    "일본 GDP (전기비)":      ("economicIndicators.jp.gdp_jp", "mom1", False),
    "일본 BOJ 금리결정":      ("economicIndicators.jp.base_rate_jp", "pct2", False),
    # 일정표 실제 이름. base_rate_jp 는 무담보 콜 익일물 '월평균'이라 결정 당일 정책금리와 다를 수 있는 근사다.
    "일본은행(BOJ) 금융정책결정회합": ("economicIndicators.jp.base_rate_jp", "pct2", False),
    "일본 제조업 PMI":        ("economicIndicators.jp.pmi_jp", "raw1", False),
    # 중국
    "중국 CPI (전년비)":      ("economicIndicators.cn.cpi_cn", "yoy1", True),
    "중국 제조업 PMI":        ("economicIndicators.cn.pmi_cn", "raw1", False),
    # 영국
    "영국 BOE 금리결정":      ("economicIndicators.uk.base_rate_uk", "pct2", False),
    "영국 CPI (전년비)":      ("economicIndicators.uk.cpi_uk", "yoy1", True),
    "영국 제조업 PMI":        ("economicIndicators.uk.pmi_uk", "raw1", False),
    # 독일
    "독일 CPI":               ("economicIndicators.de.cpi_de", "yoy1", True),
    "독일 제조업 PMI":        ("economicIndicators.de.pmi_de", "raw1", False),
}


# 회의 '결정' 일정 — 값은 공식 원천(나스닥 발표값 · 한국은행 일별 표, actSrc)만 채운다. 지표 이력으로는 채우지 않는다
# (backfill_calendar_actuals — 결정 전 금리가 실제 값이 된다, 2026-12-10 FOMC). 이름 목록은 check_releases 한 곳.
from check_releases import DECISION_NAMES as CAL_DECISION_NAMES  # noqa: E402


def _fmt_indicator(val, fmt):
    """캘린더용 값 포맷터.

    fmt 코드:
      pct1: "+2.5%" / "-1.3%"   (signed, 1 decimal)
      pct2: "3.50%"             (rate, 2 decimal)
      raw1: "49.7"              (1 decimal, no unit)
      raw2: "120.50"            (2 decimal, no unit)
      k:    "177K"              (thousands)
      mom1: "+0.2%"             (MoM % 변화율, signed, 1 decimal — pre-computed)
      yoy1: "+2.4%"             (YoY % 변화율, signed, 1 decimal — pre-computed)
    """
    if val is None:
        return ""
    try:
        if fmt in ("pct1", "mom1", "yoy1"):
            sign = "+" if val >= 0 else ""
            return f"{sign}{val:.1f}%"
        if fmt == "pct2":
            return f"{val:.2f}%"
        if fmt == "raw1":
            return f"{val:.1f}"
        if fmt == "raw2":
            return f"{val:.2f}"
        if fmt == "k":
            return f"{int(round(val))}K"
        if fmt == "kd":  # 전월 대비 증감(천명), signed — 예: "+158K" (NFP 헤드라인)
            sign = "+" if val >= 0 else ""
            return f"{sign}{int(round(val))}K"
        if fmt == "ykd":  # 전년동월 대비 증감, 값은 천명 → 만명 표기 — 예: "+19.3만명" (한국 고용동향 헤드라인)
            sign = "+" if val >= 0 else ""
            return f"{sign}{val / 10:.1f}만명"
        return f"{val}"
    except (ValueError, TypeError):
        return ""


def _compute_change(history, key, mode="mom"):
    """history 에서 key 시점의 전월비/전년비 %변화율 계산.

    mode='mom': 직전 키 대비 % 변화 (월간 시리즈에서 직전 월)
    mode='yoy': 12개월 전 키 대비 % 변화

    Returns: float (예: 0.2 = +0.2%) 또는 None.
    """
    if not history or not key:
        return None
    keys_sorted = sorted(history.keys())
    try:
        idx = keys_sorted.index(key)
    except ValueError:
        return None
    cur = history.get(key)
    if cur is None or cur == 0:
        return None
    # 비교 기간은 날짜로 찾는다 — 칸 순서로 12칸 전을 세면 빠진 달(2025-10 미국 CPI, 셧다운)이 있을 때 13개월 전과
    # 비교했다. 반올림은 소수 첫째 자리로 한 번만(사사오입) — 둘째 자리로 먼저 자르면 0.649 → 0.65 → +0.7% 로
    # 공식 0.6% 와 어긋났다(2026-11-15 점검).
    import read_values
    ref = read_values.ref_of_key(key, "M")
    if not ref:
        return None
    want = read_values.shift(ref, "M", -1 if mode == "mom" else -12)
    prev_val = next((history[k] for k in keys_sorted if read_values.ref_of_key(k, "M") == want), None)
    if prev_val is None or prev_val == 0:
        return None
    return read_values.rnd((cur - prev_val) / prev_val * 100, 1)


def _get_by_path(obj, path):
    """dotted path 로 중첩 dict 접근."""
    if not obj: return None
    cur = obj
    for k in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(k)
        else:
            return None
        if cur is None:
            return None
    return cur


_CAL_LOWER_BETTER = ("CPI", "PPI", "물가", "실업", "미분양")


def _cal_num(s):
    """일정표 표기(「+0.3%」 · 「-104K」 · 「2.75%」) → 수. 비었거나 못 읽으면 None."""
    return _parse_num(str(s or "").replace("%", "").replace("+", "").replace("K", ""))


def _cal_month_no(k):
    """기간 키(「2026-08-01」 · 「202608」 · 「2026-08」) → 연 × 12 + 월. 달 간격을 세는 데만 쓴다. 다른 꼴(「2026Q1」)은 None."""
    m = re.match(r"(\d{4})-?(\d{2})", str(k))
    return int(m.group(1)) * 12 + int(m.group(2)) if m else None


def _cal_beat(name, act, fore, tol=0.05):
    """실제치 대 예측 — 0 부합(차 < tol) · 1 좋음 · −1 나쁨(물가 · 실업 · 미분양은 낮을수록 좋음). 둘 중 하나라도 없으면 None."""
    if act is None or fore is None:
        return None
    if abs(act - fore) < tol:
        return 0
    return 1 if ((act < fore) if any(x in name for x in _CAL_LOWER_BETTER) else (act > fore)) else -1


def recheck_calendar_beats(events):
    """공식 원천(actSrc)이 채운 act 로 beat 를 다시 센다. 반환 = 바꾼 행 수.
    왜: 나스닥이 act 를 덮어도 앞 값(이력)으로 센 beat 가 그대로 남았다 — 2026-12-10 FOMC act 4.25% = 예상 4.25% 인데 beat −1.
    beat 는 실제 · 예상 둘 다 있을 때만, 증감 K 표기는 천 명 단위라 허용차 5(백필과 같은 규칙)."""
    n = 0
    for ev in events or []:
        if not ev.get("actSrc"):
            continue
        act = str(ev.get("act") or "")
        b = _cal_beat(ev.get("name", ""), _cal_num(act), _cal_num(ev.get("fore")), 5 if "K" in act else 0.05)
        if ev.get("beat") != b:
            ev["beat"] = b
            n += 1
    return n


def backfill_calendar_actuals(events, data, prev_events=None):
    """서버측 캘린더 백필 — 과거 발표 이벤트의 prev/fore/act 자동 채움.

    각 이벤트 (iso 날짜) 에 대해 CALENDAR_INDICATOR_MAP 으로 지표 노드를 찾고,
    history 에서 발표일 ≤ ISO 인 가장 최근 값을 act, 그 직전을 prev 로 채움.
    fmt_id 가 'mom1'/'yoy1' 이면 history 에서 직접 변화율을 계산해 채움
    (인덱스 레벨이 아닌 발표 형식과 일치하도록 — 예: CPI 332.4 → 전월비 +0.2%).
    """
    if not events or not data:
        return 0
    from check_releases import release_due      # 발표 시각 판정 한 곳(알림 · AI 요약과 같은 함수)
    now = datetime.now(KST)
    today_iso = now.strftime("%Y-%m-%d")
    # 실적은 최근 _CAL_FILL_BACK 일 발표만 채운다 — 아래 '발표일 이하 최신 관측' 규칙은 창이 넓으면 뒤 회차의 관측을 앞 회차에
    # 물린다(실측 2026-10-09: 8/13 미국 CPI 에 8월분 +0.4% 가 찍히고 9/11 회차가 비었다). 그보다 오래된 일정은 실적 칸을 비워 둔다.
    fill_from = (datetime.now(KST).date() - timedelta(days=_CAL_FILL_BACK)).isoformat()
    # 창보다 오래된 회차는 직전 data.json 의 같은 (iso, 이름) 행 값을 잇는다 — FRED 일정은 매 런 act "" 로 새로 만들어
    # 이어받지 않으면 14일 지난 회차의 실적이 사라지고, 달력 뒤 창(62일)의 나머지도 빈칸이 된다.
    carry = {(e.get("iso"), e.get("name")): e for e in prev_events or [] if e.get("act")}
    filled = 0
    # 지표별로 '이미 어떤 관측치를 실적으로 소비했는지' 기록한다.
    # 왜: history 에서 '발표일 이하의 가장 최근 관측'을 고르는 규칙은, 아직 공표되지 않은
    # 회차에도 직전 회차의 관측치를 그대로 물려준다. 실측(2026-08-04)에서 미국 PPI 가
    # 07-21·08-03 두 날짜에 똑같이 act=-0.3% / fore=+0.6% 로 찍혔다 — FRED PPIFIS 의
    # 최신 관측이 2026-06 하나뿐이라 두 회차가 같은 값을 집은 것이다.
    # 서로 다른 두 발표가 같은 관측치를 낼 수는 없다. 먼저 온 회차가 가져가고, 뒤 회차는
    # 값을 비워 '아직 발표 전'으로 남긴다 — 없는 실적을 지어내는 것보다 낫다.
    # (events 는 iso 오름차순 정렬돼 있어 앞선 회차가 먼저 청구한다.)
    claimed_obs = {}
    for ev in events:
        try:
            if ev.get("act"):
                continue
            iso = ev.get("iso", "")
            if not iso:
                continue
            if iso < fill_from and (iso, ev.get("name")) in carry:
                old = carry[(iso, ev.get("name"))]
                if ev.get("name") in CAL_DECISION_NAMES and not old.get("actSrc"):
                    continue          # 결정 값은 공식 원천이 채운 것만 잇는다(옛 런이 이력으로 채운 결정 전 금리를 되살리지 않는다)
                # fore · beat 는 잇지 않는다 — 예전 런이 직전 값을 예측으로 복사해 둔 것이라(아래 주석) 진짜 예측이 아니다.
                # 원천이 이번에 준 진짜 fore 가 있으면 이은 실적으로 beat 를 다시 센다(증감 K 표기는 천 명 단위라 허용차 5).
                ev.update({k: old.get(k) for k in ("act", "prev")})
                b = _cal_beat(ev.get("name", ""), _cal_num(ev.get("act")), _cal_num(ev.get("fore")),
                              5 if "K" in str(ev.get("act")) else 0.05)
                if b is not None:
                    ev["beat"] = b
                continue
            if iso > today_iso or iso < fill_from:
                continue  # 미래 이벤트는 그대로, 직전 값도 없는 오래된 일정은 비워 둔다
            # 날짜만 보면 오늘 21:30 발표가 00시부터 실적을 받는다 — 그 값은 아직 직전 회차 관측(8월분 +0.4%)이었다
            # (2026-10-14 실측: 14:35 묶음의 미국 CPI act +0.4%, 그 때문에 AI 요약 일정 목록에서 CPI 가 빠졌다). 발표 시각 전이면 비워 둔다.
            if not release_due(ev, now):
                continue
            name = ev.get("name", "")
            if name in CAL_DECISION_NAMES:
                # 정책금리 결정은 지표 이력으로 채우지 않는다 — 결정 당일의 일별 · 월간 관측은 결정 전 금리다(2026-12-10 04:06
                # FOMC 행 act 4.00% = 결정 전 DFEDTARU → 「예상 밑돎」 경보, 실제 4.25% = 예상). ECB 예금금리는 결정 다음 주에야
                # 바뀌고 BOJ 칸은 콜금리 월평균이다. 공식 원천(apply_consensus · fill_bok_rate_act)이 채울 때까지 비워 둔다.
                continue
            mp = CALENDAR_INDICATOR_MAP.get(name)
            if not mp:
                continue
            path, fmt_id, _lower_pos = mp
            node = _get_by_path(data, path)
            if not node or not isinstance(node, dict):
                continue
            if kostat_flash.is_press(node):          # 새로 읽는 보도자료 값 — 두 번의 발표에서 맞는지 본 뒤 알림에 쓴다(결정 3)
                continue
            history = node.get("history") or {}
            if not history:
                v = node.get("value")
                # 변화율·증감 형식은 이력 없이 못 만든다 — 수준 값을 그 형식으로 찍으면 「+29,266만명」 같은 거짓이 된다
                if v is not None and fmt_id not in ("mom1", "yoy1", "kd", "ykd"):
                    ev["act"] = _fmt_indicator(v, fmt_id)
                    filled += 1
                continue
            # history 키 정렬 후 발표일 이전(이하) 의 최근 키 = act, 그 전 = prev
            keys_sorted = sorted(history.keys())
            iso_yyyy_mm = iso[:7]
            recent_keys = [k for k in keys_sorted
                           if k <= iso or k <= iso_yyyy_mm or k.replace("-","") <= iso.replace("-","")]
            if not recent_keys:
                continue
            # 원천이 아직 안 따라온 회차에 지난달 값이 실적으로 찍히지 않게(A19 가 이름을 이 표 밖에 둔 이유):
            #  · refPeriod(「9월분」)가 적힌 통계는 그 달 관측만 act 가 된다.
            #  · 정책금리 결정은 위에서 이미 걸렀다(이력으로 채우지 않는다).
            ym = lambda k: k.replace("-", "")[:6]
            if ev.get("refPeriod"):
                hit = [k for k in keys_sorted if ym(k) == ev["refPeriod"].replace("-", "")]
                if not hit:
                    continue
                recent_keys = keys_sorted[:keys_sorted.index(hit[-1]) + 1]
            elif len(recent_keys) >= 2 and None not in (mk := [_cal_month_no(k) for k in (recent_keys[-2], recent_keys[-1], iso)]) \
                    and mk[1] - mk[0] == 1 and mk[1] < mk[2] - 1:
                # 월간 계열은 발표 달의 전달(또는 그 달) 관측이 그 회차 실적이다. 그보다 오래된 관측만 있으면 원천(FRED)이
                # 아직 이번 회차를 내지 않은 것 — 발표 시각이 지났어도 직전 회차 값(8월분)을 10/14 회차에 물리지 않는다.
                # 직전 회차가 14일 창 밖이라 아래 claimed_obs 가 그 관측을 청구하지 못해 생긴 구멍이다.
                continue
            act_key = recent_keys[-1]
            prev_key = recent_keys[-2] if len(recent_keys) >= 2 else None

            # 앞선 회차가 이미 이 관측치를 실적으로 가져갔으면 이번 회차는 아직 발표 전이다.
            claim = (name, act_key)
            if claim in claimed_obs:
                continue
            claimed_obs[claim] = iso

            # mom1/yoy1: 인덱스 레벨이 아닌 변화율 계산
            if fmt_id in ("mom1", "yoy1"):
                mode = "mom" if fmt_id == "mom1" else "yoy"
                act_chg = _compute_change(history, act_key, mode)
                prev_chg = _compute_change(history, prev_key, mode) if prev_key else None
                if act_chg is None:
                    continue
                ev["act"] = _fmt_indicator(act_chg, fmt_id)
                if not ev.get("prev") and prev_chg is not None:
                    ev["prev"] = _fmt_indicator(prev_chg, fmt_id)
                # fore 는 원천이 준 컨센서스만 — 직전 값을 예측 칸에 복사하면 「예측」이 거짓이 되고 beat 도 그걸로 셌다
                # (2026-10-12 점검: 일정 4건 전부 fore = prev). beat 는 진짜 fore 가 있을 때만 센다.
                b = _cal_beat(name, act_chg, _cal_num(ev.get("fore")))
                if b is not None:
                    ev["beat"] = b
                filled += 1
                continue

            # ykd: '수준' 의 전년동월 대비 증감 — 한국 고용동향 헤드라인(취업자 증감, 원계열)
            if fmt_id == "ykd":
                def _yd(k):
                    if not k or history.get(k) is None:
                        return None
                    kk = k.replace("-", "")
                    base = next((history[c] for c in keys_sorted if c.replace("-", "")[:6] == f"{int(kk[:4]) - 1}{kk[4:6]}"), None)
                    return None if base is None else history[k] - base
                a_d, p_d = _yd(act_key), _yd(prev_key)
                if a_d is None:
                    continue
                ev["act"] = _fmt_indicator(a_d, "ykd")
                if not ev.get("prev") and p_d is not None:
                    ev["prev"] = _fmt_indicator(p_d, "ykd")
                filled += 1
                continue

            # kd: '수준' 의 전월 대비 증감(천명) — NFP 헤드라인(PAYEMS 레벨이 아닌 증감)
            if fmt_id == "kd":
                prev_prev_key = recent_keys[-3] if len(recent_keys) >= 3 else None
                a, p = history.get(act_key), history.get(prev_key)
                if a is None or p is None:
                    continue
                act_delta = a - p
                ev["act"] = _fmt_indicator(act_delta, "kd")
                if prev_prev_key is not None:
                    pp = history.get(prev_prev_key)
                    if pp is not None:
                        prev_delta = p - pp
                        if not ev.get("prev"):
                            ev["prev"] = _fmt_indicator(prev_delta, "kd")
                b = _cal_beat(name, act_delta, _cal_num(ev.get("fore")), tol=5)
                if b is not None:
                    ev["beat"] = b
                filled += 1
                continue

            # 그 외 (pct2, raw1, raw2, k): 인덱스 레벨을 그대로 표시
            act_v = history.get(act_key)
            prev_v = history.get(prev_key) if prev_key else None
            if act_v is not None:
                ev["act"] = _fmt_indicator(act_v, fmt_id)
                if not ev.get("prev") and prev_v is not None:
                    ev["prev"] = _fmt_indicator(prev_v, fmt_id)
                b = _cal_beat(name, _parse_num(act_v), _cal_num(ev.get("fore")))
                if b is not None:
                    ev["beat"] = b
                filled += 1
        except Exception as e:
            log(f"[Cal-Backfill] {ev.get('name','?')} 오류: {e}")
            continue
    if filled:
        log(f"[Cal-Backfill] {filled}/{len(events)}개 이벤트 prev/act 자동 채움 완료")
    return filled


def fetch_fred_release_dates(release_id, days_back=7, days_forward=30, now=None, st=None):
    """FRED Release Dates API — 특정 release_id 의 최근/예정 발표일 조회.

    Returns: [{"release_id": int, "date": "YYYY-MM-DD"}, ...] (두 구간 다 못 받으면 None)
    st 를 주면 무엇을 답했는지 적는다 — error(거절 · 오류 사유), ahead(오늘 이후 날짜 수). 종전엔 거절도 빈 답도 말없이 지나가
    1월 미국 일정이 통째로 빠진 까닭을 알 수 없었다(2026-12-29).

    구간별 include_release_dates_with_no_data 정책 (중요 — 2026-07 감사 반영):
      - 과거 구간(~오늘): 반드시 false. true 면 실제 발표가 없는 날짜
        (매일/매주 기본 schedule)까지 모두 반환되어 캘린더에
        "매일 PPI 발표" 같은 가짜 이벤트가 무더기로 생성됨.
      - 미래 구간(오늘~): 반드시 true. FRED 는 false 일 때 '데이터가 이미
        붙은(=발표 완료된) 날짜'만 반환하므로, false 로만 조회하면 미래
        발표 예정일이 원천 배제되어 캘린더 미래 이벤트가 0건이 되는 버그가
        있었음. 미래분의 schedule 노이즈는 아래 월별 dedup 으로 제거.
    """
    if not FRED_API_KEY:
        return None
    st = {} if st is None else st

    def _call(start, end, include_no_data):
        """단일 구간 조회 — 실패 시 None (다른 구간 결과와 독립적으로 병합)."""
        try:
            r = requests.get(
                f"{FRED_BASE}/release/dates",
                params={
                    "release_id": release_id,
                    "api_key": FRED_API_KEY,
                    "file_type": "json",
                    "realtime_start": start,
                    "realtime_end": end,
                    "include_release_dates_with_no_data": include_no_data,
                    "sort_order": "asc",
                    "limit": 100,
                },
                timeout=15,
            )
            if r.status_code != 200:
                st["error"] = f"HTTP {r.status_code}"
                log(f"[FRED-Cal] release_id={release_id} ({start}~{end}) {st['error']}")
                return None
            return r.json().get("release_dates", []) or []
        except Exception as e:
            st["error"] = type(e).__name__
            log(f"[FRED-Cal] release_id={release_id} ({start}~{end}) 오류: {_scrub_err(e)}")
            return None

    try:
        now = now or datetime.now(KST)
        today_s = now.strftime("%Y-%m-%d")
        start = (now - timedelta(days=days_back)).strftime("%Y-%m-%d")
        end = (now + timedelta(days=days_forward)).strftime("%Y-%m-%d")
        past = _call(start, today_s, "false")   # 발표 완료분 — 노이즈 없는 실측만
        future = _call(today_s, end, "true")    # 발표 예정분 — true 아니면 항상 0건
        st["ahead"] = sum(1 for d in future or [] if str(d.get("date") or "") >= today_s)
        if past is None and future is None:
            return None
        # 병합 + 날짜 단위 dedup (오늘 날짜는 두 구간에 모두 걸릴 수 있음)
        dates = []
        seen_days = set()
        for d in (past or []) + (future or []):
            ds = d.get("date", "")
            if not ds or ds in seen_days:
                continue
            seen_days.add(ds)
            dates.append(d)
        dates.sort(key=lambda d: d.get("date", ""))
        # 추가 안전장치: 동일 (YYYY-MM, release_id) 키 기준으로 첫번째만 유지
        # 일부 release 는 같은 달 안에 preliminary + revision 으로 2~3건 반환됨 → 첫 발표만.
        # 미래(schedule) 구간의 '매일 발표' 노이즈도 같은 dedup 으로 함께 제거됨.
        # 단, 월 2회 이상 발표가 정상인 release 는 release_id 별 정책 적용. (FOMC 는 FRED 가 아니라 연준 일정에서 받는다.)
        MULTI_PER_MONTH_OK = {23}  # 신규실업수당청구(주간)
        if int(release_id) in MULTI_PER_MONTH_OK:
            # 월별 dedup 은 건너뛰되, 미래 schedule 이 '매일'로 오는 극단 케이스만
            # ISO 주 단위로 압축 (주간 발표 cadence 는 유지, 일간 노이즈만 차단).
            deduped = []
            seen_weeks = set()
            for d in dates:
                ds = d.get("date", "")
                if len(ds) >= 10 and ds > today_s:
                    try:
                        wk = datetime.strptime(ds, "%Y-%m-%d").strftime("%G-W%V")
                    except ValueError:
                        continue
                    if wk in seen_weeks:
                        continue
                    seen_weeks.add(wk)
                deduped.append(d)
            return deduped
        seen_months = set()
        deduped = []
        for d in dates:
            ds = d.get("date", "")
            if not ds or len(ds) < 7:
                continue
            ym = ds[:7]  # YYYY-MM
            if ym in seen_months:
                continue
            seen_months.add(ym)
            deduped.append(d)
        return deduped
    except Exception as e:
        log(f"[FRED-Cal] release_id={release_id} 오류: {e}")
        return None


_US_CAL_AHEAD = 45                        # 미국 일정은 앞으로 45일
_US_CAL_SRC = ("FRED:", "OMB:")           # 미국 발표 일정 줄의 출처 머리 — FRED 달력 · 공식 일정표(us_release_dates)


def _is_us_cal(ev):
    return str(ev.get("source", "")).startswith(_US_CAL_SRC)


def _us_dates(rid, name, got, answer, prev_events, now, st):
    """한 지표의 발표일 [(미국 날짜, 출처)] 과 직전에서 이은 줄. FRED 날짜가 먼저고, FRED 에 없는 달만 공식 일정표로 채운다.
    st = 진단(제자리 수정): failed(거절 · 오류) · fredEmpty(답했으나 앞으로의 날짜가 없음) · filled · mismatch · missing."""
    lo, hi = ((now + timedelta(days=n)).strftime("%Y-%m-%d") for n in (-_CAL_BACK, _US_CAL_AHEAD))
    today = now.strftime("%Y-%m-%d")
    out = [(d["date"], f"FRED:release_id={rid}") for d in got or [] if d.get("date")]
    have, kept = {d[:7] for d, _ in out}, []
    if answer.get("error"):
        st.setdefault("failed", {})[name] = answer["error"]
        for e in prev_events or []:            # 못 받은 달은 직전 일정을 잇는다 — 한 지표만 거절돼도 말없이 사라졌다
            iso = e.get("iso") or ""
            if e.get("name") == name and _is_us_cal(e) and iso >= lo and iso[:7] not in have:
                kept.append(dict(e, preserved=True, preservedAt=e.get("preservedAt") or now.isoformat(timespec="seconds")))
        have |= {e["iso"][:7] for e in kept}
    # FRED 가 답했는데 지난 날짜가 없으면 발표가 밀린 것이다 — 하루 넘게 지난 예정일은 채우지 않는다
    since = lo if answer.get("error") else (now - timedelta(days=1)).strftime("%Y-%m-%d")
    official = us_release_dates.between(rid, since, hi)
    new = [d for d in official if d[:7] not in have]
    out += [(d, f"OMB:release_id={rid}") for d in new]
    st["filled"] = st.get("filled", 0) + len(new)
    if new and not answer.get("error") and not answer.get("ahead"):
        st.setdefault("fredEmpty", []).append(name)
    by_month = {d[:7]: d for d in official}
    for d, src in list(out):
        o = by_month.get(d[:7])
        if src.startswith("FRED:") and o and o != d and max(d, o) >= today:
            st.setdefault("mismatch", []).append({"name": name, "fred": d, "official": o})
    # 창 안에 통째로 든 달에는 날짜가 하나는 있어야 한다(여덟 지표 모두 달마다 나온다)
    m = date_cls(now.year, now.month, 1)
    while m.isoformat() <= hi:
        nxt = date_cls(m.year + m.month // 12, m.month % 12 + 1, 1)
        if m.isoformat() >= today and (nxt - timedelta(days=1)).isoformat() <= hi:
            if not any(d[:7] == m.isoformat()[:7] for d, _ in out) and m.isoformat()[:7] not in have:
                st.setdefault("missing", []).append(f"{name} {m.isoformat()[:7]}")
        m = nxt
    return sorted(out), kept


US_CAL_FAIL_RUNS = 3      # 한 번 끊긴 것으로는 알리지 않는다 — 이만큼 이어지면(약 세 시간) 알린다


def _alert_us_calendar(st, prev_st, now=None):
    """미국 발표 일정의 빈틈을 #시스템 채널로 문제마다 한 번 알린다 → 진단에 실을 st(제자리 수정).
    alerted = 알린 문제와 때. 문제가 풀리면 지워, 다시 생기면 또 알린다. 전송이 실패하면 적지 않아 다음 런에 다시 보낸다."""
    prev_st = prev_st or {}
    now_s = (now or datetime.now(KST)).isoformat(timespec="seconds")
    st["failRuns"] = int(prev_st.get("failRuns") or 0) + 1 if st.get("failed") else 0

    def some(xs):
        xs = list(xs)
        return ", ".join(xs[:4]) + (f" 외 {len(xs) - 4}개" if len(xs) > 4 else "")
    say = {}
    if st.get("fredEmpty"):
        say["fredEmpty"] = f"FRED 발표 달력에 앞으로의 날짜가 비어 있음 — 미국 공식 일정표로 {st.get('filled', 0)}건 채움: {some(st['fredEmpty'])}"
    if st["failRuns"] >= US_CAL_FAIL_RUNS:
        say["failed"] = (f"FRED 가 발표 일정을 {st['failRuns']}번 이어 주지 않음 — 직전 일정과 공식 일정표로 이음: "
                         + some(f"{k}({v})" for k, v in st["failed"].items()))
    if st.get("missing"):
        say["missing"] = (f"미국 발표 일정이 비어 있음: {some(st['missing'])} — FRED 와 공식 일정표에 모두 없음. "
                          "scripts/us_release_dates.py 에 그해 일정을 더해야 함")
    if st.get("mismatch"):
        say["mismatch"] = "미국 발표일이 서로 다름(화면은 FRED 날짜): " + some(
            f"{x['name']} FRED {x['fred']}, 공식 {x['official']}" for x in st["mismatch"])
    old, st["alerted"] = prev_st.get("alerted") or {}, {}
    for k, msg in say.items():
        if old.get(k):
            st["alerted"][k] = old[k]
            continue
        try:
            import notify_discord
            if notify_discord.system(msg):
                st["alerted"][k] = now_s
        except Exception:
            pass
    return st


def fetch_economic_calendar(prev_events=None, now=None):
    """경제 캘린더 — FRED 의 release dates 로부터 향후/최근 발표일 수집(빈 달은 미국 공식 일정표로 채운다 — _us_dates).

    매일 09:00/22:00 KST 에 갱신되어 프론트엔드 calEvents 와 머지됨.
    prev_events = 직전 일정(FRED 가 거절한 지표를 잇는다).
    Returns: {"events": [{dt, cc, name, stars, ...}], "lastFetched": iso, "us": 진단}
    """
    now = now or datetime.now(KST)
    events, us_st = [], {"filled": 0}
    if not FRED_API_KEY:
        log("[Calendar] FRED_API_KEY 없음 — 경제 캘린더 수집 건너뜀")
        return {"events": [], "lastFetched": datetime.now(KST).isoformat(),
                "source": "none (FRED_API_KEY 필요)"}
    log("[Calendar] FRED release dates 수집 시작")
    # 다층 중복 제거:
    #   1차 dt+name: 동일 표시일·이름 중복 방지 (당연 사항).
    #   2차 (cc, name, YYYY-MM): 동일 지표가 같은 달 안에 여러 일자로 들어오는 케이스 제거
    #        — FRED API 가 release_dates_with_no_data=false 무시하고 schedule date 반환하는
    #          극단 케이스에 대응. 단 FOMC/주간실업수당 같이 월 다회 발표 정상인 ID 제외.
    seen = set()
    seen_name_month = set()
    MULTI_PER_MONTH_NAMES = {"미국 FOMC 회의", "미국 신규 실업수당청구"}
    for rid, (cc, name, stars, time_et) in FRED_KEY_RELEASES.items():
        answer = {}
        got = fetch_fred_release_dates(rid, days_back=_CAL_BACK, days_forward=_US_CAL_AHEAD, now=now, st=answer)   # 뒤 범위는 비미국 일정과 같은 창
        dates, kept = _us_dates(rid, name, got, answer, prev_events, now, us_st)
        events += kept
        # release_id 단위 month dedup 도 한 번 더 적용 (API 응답 신뢰도 보강)
        multi_ok = (name in MULTI_PER_MONTH_NAMES)
        for date_str, src in dates:
            try:
                # FRED 날짜 = 미국 현지 발표일 → KST 날짜·시각('MM.DD HH:MM')으로
                kst_d, time_kst = _us_et_kst(datetime.strptime(date_str, "%Y-%m-%d").date(), time_et)
                dt_disp = f"{kst_d.month:02d}.{kst_d.day:02d} {time_kst}"
                key = (dt_disp, name)
                if key in seen:
                    continue
                nm_key = (cc, name, date_str[:7])  # YYYY-MM
                if not multi_ok and nm_key in seen_name_month:
                    continue
                seen.add(key)
                seen_name_month.add(nm_key)
                events.append({
                    "dt": dt_disp,
                    "cc": cc,
                    "name": name,
                    "stars": stars,
                    "prev": "", "fore": "", "act": "", "beat": None,
                    "source": src,
                    "iso": kst_d.isoformat(),
                })
            except Exception:
                continue
    events.sort(key=lambda e: e.get("iso", ""))
    log(f"[Calendar] FRED release 수집 완료: {len(events)}건 (dedup 적용) {us_st}")
    return {
        "events": events,
        "lastFetched": datetime.now(KST).isoformat(),
        "source": "FRED release dates API" + (f" + {us_release_dates.SOURCE}" if us_st["filled"] else ""),
        "us": us_st,
    }


# ── 비미국 경제 일정 (A19) — 각 기관 공식 일정 페이지(무키 HTML) ─────────────────────────
# 일일 런에서만 다시 받는다(연간 일정이라 거의 안 바뀐다). 매시 런은 직전 값을 잇되, 직전에 없거나
# 보존(preserved) 표식이 남은 원천만 다시 묻는다(거시 lane 과 같은 규칙).
# 백필 표(CALENDAR_INDICATOR_MAP)는 '발표일 이하 최신 관측'을 실적으로 쓰는데, 원천이 아직 안 따라온 회차에 지난달
# 값이 실적으로 찍힌다 — 그래서 처음엔 이 이름들을 표 밖에 뒀다. 2026-10-05 부터는 짝이 있는 이름(소비자물가동향·
# 금통위·ECB·BOJ)을 표에 올리되 backfill_calendar_actuals 가 refPeriod(그 달 관측만)로 그 문제를 막고, CAL_DECISION_NAMES
# (결정 일정)는 이력으로 아예 채우지 않는다 — 공식 원천(나스닥 · 한국은행 일별)만(2026-12-12, 결정 당월 비교로는 결정 전
# 금리가 통과했다). 산업활동동향·고용동향은 짝이 되는 잎이 없어 계속 표 밖이다.
# 시각: ECB 결정은 14:15 CET/CEST 고정 공표. BOJ 는 고정 공표 시각이 없어 timeApprox=True
# (BOJ = 통상 정오 전후). 금통위 = 결정문 10:00 KST 고정(아래 _parse_bok_mpc).
# 뒤로 62일 = 월말에도 지난달 1일까지(31일 + 30일) — 달력 보기가 지난달을 넘겨 볼 때 초순이 비지 않게(2026-10-09, 종전 14).
_CAL_BACK, _CAL_AHEAD = 62, 75      # 회의는 6~8주 간격 — FRED(45일)보다 멀리 봐야 다음 회의가 보인다
_CAL_FILL_BACK = 14                 # 실적 자동 채움은 이 안의 발표만(backfill_calendar_actuals — 종전 창과 같은 14일)
_CAL_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/121.0 Safari/537.36"}
_BOK_MPC_URL = "https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do?mtgSe=A&menuNo=200755"
_ECB_MPM_URL = "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"
_BOJ_MPM_URL = "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm"
_FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"   # 연준 FOMC 연간 회의 일정(무키 HTML)
_KOSTAT_URL = "https://mods.go.kr/newsPln.es?mid=a10305000000&oa_mm=ALL"   # 국가데이터처(옛 통계청) 연간 보도계획
# 보도자료명 → (이름, 별). '2026년 8월 소비자물가동향'·'2025년 12월 및 연간 고용동향' 꼴만 잡는다.
_KOSTAT_PICK = {"소비자물가동향": ("한국 소비자물가동향", 3), "고용동향": ("한국 고용동향", 2),
                "산업활동동향": ("한국 산업활동동향", 2)}
_EN_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _cal_event(cc, name, stars, d, hhmm, source, **extra):
    return {"dt": f"{d.month:02d}.{d.day:02d} {hhmm}", "cc": cc, "name": name, "stars": stars,
            "prev": "", "fore": "", "act": "", "beat": None, "source": source, "iso": d.isoformat(), **extra}


def _ecb_kst(d):
    """ECB 결정 공표 14:15 CET(+8h) / CEST(+7h) → KST. 유럽 서머타임 = 3월·10월 마지막 일요일 사이."""
    last_sun = lambda m: date_cls(d.year, m, 31) - timedelta(days=(date_cls(d.year, m, 31).weekday() + 1) % 7)
    return "21:15" if last_sun(3) <= d < last_sun(10) else "22:15"


def _parse_bok_mpc(html_text, source=_BOK_MPC_URL):
    """한국은행 통화정책방향 회의 연간 일정 — 연도 = 선택된 <option>, 행 = '<th scope=row>01월 15일(목)'."""
    y = re.search(r'<option value="(\d{4})"\s*selected', html_text)
    if not y:
        return []
    # 시각 10:00 — 결정문은 회의 직후 10:00 KST(= 01:00 GMT)에 공표된다. 09:00 은 회의 시작이라 발표 알림 기준(release_due)이 50분 이르고
    # 「09:30」(approx +30분) 에 실제 값 대신 직전 금리가 찍힐 수 있었다. 근거: FXStreet 「BoK Interest Rate Decision」 기사 타임스탬프 202511270100 ·
    # 202602260059(UTC ≈ 01:00), InvestingLive 11/26/2026 아시아 일정 「BoK ~0100 GMT」, MetaTrader 경제 캘린더 「01:00 GMT」(한국은행 자체 일정 페이지엔 시각이 없다).
    # 고정 관행이라 timeApprox 는 끈다(+30분 지연 없이 10:00 부터 판정 · 깨움 +1 · +3 · +6 · +12 · +29분).
    return [_cal_event("KR", "한국은행 금통위 (통화정책방향)", 3, date_cls(int(y.group(1)), int(m), int(dd)),
                       "10:00", source)
            for m, dd in re.findall(r'<th scope="row">\s*(\d{1,2})월\s*(\d{1,2})일', html_text)]


def _parse_ecb_mpm(html_text):
    """ECB 이사회 일정 <dt>dd/mm/yyyy</dt><dd>…</dd> — 통화정책 회의 중 기자회견이 있는 날(결정 공표일)."""
    out = []
    for dd, mm, yy, txt in re.findall(r"<dt>\s*(\d{2})/(\d{2})/(\d{4})\s*</dt>\s*<dd>(.*?)</dd>", html_text, re.S):
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", txt)).lower()
        if "monetary policy meeting" in t and "non-monetary" not in t and "press conference" in t:
            d = date_cls(int(yy), int(mm), int(dd))
            out.append(_cal_event("EU", "ECB 통화정책 결정", 3, d, _ecb_kst(d), _ECB_MPM_URL))
    return out


def _parse_boj_mpm(html_text):
    """BOJ 금융정책결정회합 — <h2 id="p2026"> 뒤 표의 각 행 첫 칸 'Apr. 27 (Mon.), 28 (Tues.)' 의 마지막 날(결정일)."""
    out = []
    parts = re.split(r'<h2 id="p(\d{4})">', html_text)
    for year, body in zip(parts[1::2], parts[2::2]):
        tbl = re.search(r"<tbody>(.*?)</tbody>", body, re.S)
        for tr in re.findall(r"<tr>(.*?)</tr>", tbl.group(1) if tbl else "", re.S):
            td = re.search(r"<td[^>]*>(.*?)</td>", tr, re.S)
            cell = re.sub(r"\[PDF[^\]]*\]", "", re.sub(r"<[^>]+>", " ", td.group(1))) if td else ""
            mon, last = None, None
            for mname, day in re.findall(r"(?:([A-Z][a-z]{2,4})\.?\s+)?(\d{1,2})\s*\(", cell):
                mon = _EN_MONTHS.get(mname[:3].lower(), mon) if mname else mon
                last = (mon, int(day))
            if last and last[0]:
                out.append(_cal_event("JP", "일본은행(BOJ) 금융정책결정회합", 3,
                                      date_cls(int(year), last[0], last[1]), "12:00", _BOJ_MPM_URL, timeApprox=True))
    return out


def _parse_fomc(html_text):
    """연준 FOMC 일정 — '<h4>2026 FOMC Meetings</h4>' 아래 행 'fomc-meeting__month'(October) + 'fomc-meeting__date'(27-28*).
    결정·성명은 마지막 날 14:00 ET → KST 로는 다음 날 새벽(03:00 EDT / 04:00 EST)이라 iso·dt 는 KST 날짜, 미국 현지 결정일은 usDate."""
    out = []
    parts = re.split(r'<h4><a id="\d+">(\d{4}) FOMC Meetings</a></h4>', html_text)
    for year, body in zip(parts[1::2], parts[2::2]):
        for mon, days in re.findall(
                r'fomc-meeting__month[^>]*><strong>([^<]+)</strong>\s*</div>\s*'
                r'<div class="[^"]*fomc-meeting__date[^"]*">([^<]+)</div>', body):
            m = _EN_MONTHS.get((["", *re.findall(r"[A-Za-z]+", mon)][-1])[:3].lower())   # 'Oct/Nov' 처럼 달을 넘으면 뒤 달
            dd = re.findall(r"\d+", days)
            if m and dd:
                us = date_cls(int(year), m, int(dd[-1]))
                kd, hhmm = _us_et_kst(us, "14:00")
                out.append(_cal_event("US", "미국 FOMC 회의", 3, kd, hhmm, _FOMC_URL, usDate=us.isoformat()))
    return out


def _parse_kostat_plan(html_text):
    """국가데이터처 연간 보도계획 표 — 보도일자 'MM.DD.(요일)'·보도시간·보도자료명. 소비자물가·고용·산업활동만."""
    y = re.search(r"<h3>\s*(\d{4})년 [^<]*보도계획\s*</h3>", html_text)
    if not y:
        return []
    out = []
    for mm, dd, hhmm, title in re.findall(
            r"<td[^>]*>\s*(\d{2})\.(\d{2})\.\([^)]*\)\s*</td>\s*<td[^>]*>\s*(\d{2}:\d{2})\s*</td>\s*<td[^>]*>(.*?)</td>",
            html_text, re.S):
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", title)).strip()
        m = re.fullmatch(r"(\d{4})년 (\d{1,2})월 (?:및 연간 )?(소비자물가동향|고용동향|산업활동동향)", t)
        if m:
            name, stars = _KOSTAT_PICK[m.group(3)]
            out.append(_cal_event("KR", name, stars, date_cls(int(y.group(1)), int(mm), int(dd)), hhmm,
                                  _KOSTAT_URL, refPeriod=f"{m.group(1)}-{int(m.group(2)):02d}"))
    return out


def _cal_get(url):
    r = requests.get(url, headers=_CAL_UA, timeout=25)
    r.raise_for_status()
    return r.content.decode("utf-8", "replace")


# ── 한국 소비자물가 발표값 빠른 채움(알림 개편 P4, 2026-11-06) ─────────────────────────────
# 나스닥 경제 일정은 08:00 발표값을 12:07 에야 올렸고(11/3 실측) ECOS 901Y009 는 발표일 안에 새 달이 안 들어왔다 — 그래서
# 발표 결과 알림이 4시간 늦었다. 국가데이터처 물가 보도자료 게시판(무키 HTML)은 08:00 에 글이 올라오고 본문 첫 줄이
# 「10월 소비자물가지수는 전월대비 0.2%, 전년동월대비 2.8% 각각 상승」이다. 그날 발표가 지났고 act 가 비어 있을 때만
# 그 줄의 전년동월비를 act 로 쓴다(나스닥 값이 오면 다음 런의 apply_consensus 가 같은 자료원 값으로 덮는다).
_KOSTAT_CPI_BOARD = "https://mods.go.kr/board.es?mid=a10301040100&bid=213"
_KOSTAT_CPI_NAME = "한국 소비자물가동향"
KOSTAT_ACT_SRC = "국가데이터처 보도자료"


def _kostat_yoy(text):
    """보도자료 본문 → 전년동월비(float) · 없으면 None. 「각각 상승」 · 「2.0% 상승」 · 「1.1% 하락」 · 「보합」 꼴."""
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _html_mod.unescape(text or "")))
    m = re.search(r"소비자물가지수는[^□]{0,80}?전년동월(?:대비|비)\s*(보합|(\d+(?:\.\d+)?)\s*%\s*(?:각각\s*)?(상승|하락))", t)
    if not m:
        return None
    if m.group(1) == "보합":
        return 0.0
    return float(m.group(2)) * (-1 if m.group(3) == "하락" else 1)


def fill_kostat_cpi_act(events, prev_events=None, now=None, get=None):
    """오늘 발표된 한국 소비자물가동향 행의 빈 act 를 보도자료 전년동월비로 채운다. 반환 = 채운 행 수.
    직전 런이 이미 보도자료로 채웠으면 다시 묻지 않고 잇는다(풀 런마다 게시판을 두 번씩 부르지 않게)."""
    from check_releases import release_due
    now = now or datetime.now(KST)
    get = get or _cal_get
    today = now.astimezone(KST).date().isoformat()
    carry = {(e.get("iso"), e.get("name")): e for e in prev_events or []
             if e.get("actSrc") == KOSTAT_ACT_SRC and e.get("act")}
    n = 0
    for ev in events or []:
        if ev.get("name") != _KOSTAT_CPI_NAME or ev.get("iso") != today or str(ev.get("act") or "").strip():
            continue
        if not ev.get("refPeriod") or not release_due(ev, now):
            continue
        old = carry.get((ev.get("iso"), ev.get("name")))
        if old:
            ev["act"], ev["actSrc"] = old["act"], KOSTAT_ACT_SRC
            n += 1
            continue
        y, mo = ev["refPeriod"].split("-")[:2]
        title = f"{int(y)}년 {int(mo)}월 소비자물가동향"
        try:
            board = get(_KOSTAT_CPI_BOARD)
            hit = re.search(r"act=view&(?:amp;)?list_no=(\d+)[^>]*>(?:(?!</a>).)*?" + re.escape(title), board, re.S)
            if not hit:
                log(f"[KOSTAT] {title} 보도자료 아직 없음")
                continue
            yoy = _kostat_yoy(get(f"{_KOSTAT_CPI_BOARD}&act=view&list_no={hit.group(1)}"))
        except Exception as e:                       # noqa: BLE001 — 빠른 길이 막혀도 나스닥 · ECOS 길은 그대로 돈다
            log(f"[KOSTAT] 보도자료 조회 실패: {type(e).__name__}")
            continue
        if yoy is None or abs(yoy) > 30:
            log(f"[KOSTAT] {title} 전년동월비를 못 읽음")
            continue
        ev["act"] = f"{'+' if yoy > 0 else ''}{yoy:.1f}%"
        ev["actSrc"] = KOSTAT_ACT_SRC
        n += 1
        log(f"[KOSTAT] {title} 전년동월비 {ev['act']}")
    return n


from consensus import FRED_ACT_SRC  # noqa: E402
# 미국 발표 일정 → (FRED 시리즈, 서버 변환, 표기). 표기는 consensus.CONSENSUS_MAP 과 같다.
_FRED_ACT = {
    "미국 CPI (전월비)":              ("CPIAUCSL", "pch", "pct1"),
    "미국 CPI (전년비)":              ("CPIAUCNS", "pc1", "pct1"),
    "미국 PPI":                      ("PPIFIS", "pch", "pct1"),
    "미국 소매판매":                  ("RSAFS", "pch", "pct1"),
    "미국 GDP":                      ("A191RL1Q225SBEA", None, "pct1"),
    "미국 PCE 물가지수":              ("PCEPI", "pch", "pct1"),
    "미국 비농업고용(NFP)":           ("PAYEMS", "chg", "kd"),
    "미국 산업생산":                  ("INDPRO", "pch", "pct1"),
    "미국 주택착공 (Housing Starts)":  ("HOUST", None, "raw1k"),
}


def _fred_vintage(series_id):
    """이 시리즈가 마지막으로 갱신된 날(미국 날짜, YYYY-MM-DD). 못 받으면 None."""
    _fred_pace()
    r = requests.get(f"{FRED_BASE}/series/vintagedates", timeout=15,
                     params={"series_id": series_id, "api_key": FRED_API_KEY, "file_type": "json", "limit": 1, "sort_order": "desc"})
    r.raise_for_status()
    return (r.json().get("vintage_dates") or [None])[0]


def fill_fred_act(events, now=None, vintage=None, series=None):
    """나스닥이 답하지 않을 때 — 최근 하루 안에 발표된 미국 지표의 발표값을 FRED 로 채운다. 반환 = 채운 행 수.

    왜: 나스닥 경제 일정이 2026-12-17 밤부터 답하지 않아, 그 값만 기다리는 발표 결과 알림이 갈 수 없었다(2026-12-23 확인).
    FRED 는 갱신 전에는 지난달 값을 준다 — 시리즈가 발표일(미국 날짜) 당일이나 그 뒤에 갱신된 것을 확인한 값만 쓴다."""
    from check_releases import CONFIRM_N, act_confirmed, release_at
    import consensus
    if not FRED_API_KEY and vintage is None:
        return 0
    now = now or datetime.now(KST)
    vintage, series, n = vintage or _fred_vintage, series or fetch_fred_series, 0
    for ev in events or []:
        spec = _FRED_ACT.get(ev.get("name"))
        first = ev.get("actSrc") == consensus.SOURCE and not act_confirmed(ev)      # 나스닥 값을 한 번만 받았다
        at = release_at(ev) if spec and (first or not ev.get("actSrc")) else None
        if at is None or not timedelta(0) <= now - at <= timedelta(hours=24):
            continue
        sid, units, how = spec
        us_day = (at.astimezone(KST) - timedelta(hours=14)).date().isoformat()
        try:
            got = vintage(sid)
            if not got or got < us_day:
                log(f"[FRED-ACT] {ev['name']} 아직 갱신 전(마지막 {got})")
                continue
            obs = series(sid, limit=1, units=units)
        except Exception as e:                       # noqa: BLE001 — 예비 길이 막혀도 나머지는 그대로 돈다
            log(f"[FRED-ACT] {ev['name']} 조회 실패: {type(e).__name__}")
            continue
        if not obs:
            continue
        act = consensus._fmt(obs[0]["value"], "", how)
        if first:                # 두 원천이 같으면 확정. 다르면 나스닥이 10분 넘게 다시 답하지 않을 때만 FRED 값으로 바꾼다
            if act == ev.get("act"):
                ev["actN"] = max(CONFIRM_N, int(ev.get("actN") or 1))
                n += 1
                continue
            if str(ev.get("consAt") or "") > (now - timedelta(minutes=10)).astimezone(KST).isoformat(timespec="minutes"):
                continue
        ev["act"], ev["actSrc"] = act, FRED_ACT_SRC
        ev.pop("actN", None)
        n += 1
        log(f"[FRED-ACT] {ev['name']} {ev['act']} (관측 {obs[0]['date']}, 갱신 {got})")
    return n


BOK_MPC_NAME = "한국은행 금통위 (통화정책방향)"
BOK_ACT_SRC = "한국은행 ECOS 일별"


BOJ_MPM_NAME = "일본은행(BOJ) 금융정책결정회합"
BOJ_ACT_SRC = "일본은행 발표문"
_BOJ_STATEMENT = "https://www.boj.or.jp/en/mopo/mpmdeci/mpr_{y}/k{ymd}a.pdf"


def _parse_boj_statement(text, day):
    """발표문 글 → 익일물 금리 유도목표(%) 또는 None. 문서 머리의 날짜가 결정일과 다르면 버린다."""
    t = re.sub(r"\s+", " ", text or "")
    if f"{day:%B} {day.day}, {day.year}" not in t[:200]:
        return None
    m = re.search(r"overnight call rate to remain at around (\d+(?:\.\d+)?) percent", t)
    val = float(m.group(1)) if m else None
    return val if val is not None and 0 <= val <= 20 else None


def _boj_statement(day):
    """결정일의 발표문 PDF → 첫 두 쪽 글. 아직 안 올라왔으면(404) 빈 글."""
    import io
    import pypdf
    r = requests.get(_BOJ_STATEMENT.format(y=day.year, ymd=day.strftime("%y%m%d")), headers=_CAL_UA, timeout=25)
    if r.status_code == 404:
        return ""
    r.raise_for_status()
    return " ".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(r.content)).pages[:2])


def fill_boj_rate_act(events, prev_events=None, now=None, statement=None):
    """지난 60일 일본은행 결정 행에 공식 원천 값이 없으면 발표문의 유도목표로 채운다. 반환 = 채운 행 수.

    왜(2026-12-23): 나스닥이 12/18 결정값을 끝내 안 올려, 화면에 콜금리 월평균(1.23% → 1.25%)이 남고 결과 알림도 없었다
    (실제 1.50% 인상). 「이전」도 같은 월평균이라, 앞 회차에 공식 값이 있으면 그것으로 바꾼다.
    한 번 채운 값은 앞 자료에서 잇는다(다시 받지 않음). statement(날짜) → 글 을 주입할 수 있다(시험)."""
    from check_releases import release_due
    now = now or datetime.now(KST)
    today = now.astimezone(KST).date()
    carry = {e.get("iso"): e["act"] for e in prev_events or []
             if e.get("name") == BOJ_MPM_NAME and e.get("actSrc") == BOJ_ACT_SRC and e.get("act")}
    n, before = 0, None
    for ev in sorted((e for e in events or [] if e.get("name") == BOJ_MPM_NAME and e.get("iso")), key=lambda e: e["iso"]):
        day = date_cls.fromisoformat(ev["iso"][:10])
        if day > today:
            break
        if not ev.get("actSrc") and (today - day).days <= 60 and release_due(ev, now):
            act = carry.get(ev["iso"])
            if not act:
                try:
                    val = _parse_boj_statement((statement or _boj_statement)(day), day)
                except Exception as e:               # noqa: BLE001 — 막혀도 나스닥 길은 그대로 돈다
                    log(f"[BOJ] 발표문 조회 실패: {type(e).__name__}")
                    val = None
                act = _fmt_indicator(val, "pct2") if val is not None else ""
            if act:
                ev["act"], ev["actSrc"] = act, BOJ_ACT_SRC
                n += 1
                log(f"[BOJ] 발표문 결정값 {ev['iso']} {act}")
                if before:
                    ev["prev"] = before
        before = ev.get("act") if ev.get("actSrc") else None
    return n


def fill_bok_rate_act(events, prev_events=None, now=None, rows=None):
    """오늘 열린 금통위 행의 빈 act 를 ECOS 722Y001(한국은행 기준금리, 일별) 「오늘 날짜 행」으로 채운다. 반환 = 채운 행 수.

    왜(2026-12-03 감사): 11/26 금통위 결과 알림이 12:13 에 울렸다 — 나스닥이 발표값을 늦게 올렸다(발표 10:00 KST). 월간 ECOS 계열은 다음 달에야 새 값이 온다.
    일별 표는 결정 당일 행이 생기면 그것이 가장 이른 공식 값이다. 오늘 날짜(TIME == 오늘) 행이 없으면 채우지 않는다 — 어제까지의 금리를 결정 값으로 내면
    인상 · 인하 날 거짓 결과가 나간다. 나스닥 값이 오면 다음 런이 덮는다(consensus 가 act 를 덮는다).
    ⚠ 켜기 전 확인 필요: 환경변수 BOK_FAST_ACT=1 일 때만 부른다 — ECOS 일별 행이 결정 당일 몇 시에 생기는지 키 없이 확인하지 못했다
    (확인 방법: 결정일 10:30 KST 에 `…/StatisticSearch/<키>/json/kr/1/5/722Y001/D/<오늘>/<오늘>/0101000` 가 행을 주는지).
    rows(start, end) → ECOS 행 목록을 주입할 수 있다(시험)."""
    from check_releases import release_due
    now = now or datetime.now(KST)
    today = now.astimezone(KST).date()
    ymd = today.strftime("%Y%m%d")
    carry = {(e.get("iso"), e.get("name")): e for e in prev_events or []
             if e.get("actSrc") == BOK_ACT_SRC and e.get("act")}
    n = 0
    for ev in events or []:
        if ev.get("name") != BOK_MPC_NAME or ev.get("iso") != today.isoformat() or str(ev.get("act") or "").strip():
            continue
        if not release_due(ev, now):
            continue
        old = carry.get((ev.get("iso"), ev.get("name")))
        if old:
            ev["act"], ev["actSrc"] = old["act"], BOK_ACT_SRC
            n += 1
            continue
        try:
            got = rows(ymd, ymd) if rows else fetch_ecos_series("722Y001", "0101000", "D", start_period=ymd, end_period=ymd, limit=1)
        except Exception as e:                       # noqa: BLE001 — 빠른 길이 막혀도 나스닥 길은 그대로 돈다
            log(f"[BOK] 기준금리 일별 조회 실패: {type(e).__name__}")
            continue
        val = None
        for r in got or []:
            if str(r.get("TIME")) == ymd:
                val = _parse_num(r.get("DATA_VALUE"))
        if val is None or not 0 <= val <= 20:
            log("[BOK] 기준금리 일별 오늘 행 아직 없음")
            continue
        ev["act"], ev["actSrc"] = _fmt_indicator(val, "pct2"), BOK_ACT_SRC
        n += 1
        log(f"[BOK] 기준금리 일별 {ev['act']}")
    return n


def _meta_wake_times(now, path="data_meta.json", back_min=185):
    """직전 data_meta.json 의 발표 시각 가운데 아직 쓸 것(지난 지 back_min 분 안). 못 읽으면 []."""
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f).get("releaseAt") or []
        lo = (now - timedelta(minutes=back_min)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        return [t for t in old if isinstance(t, str) and t >= lo]
    except (OSError, ValueError, AttributeError):
        return []


def calendar_wake_times(data, now=None, light=False):
    """data_meta.json releaseAt — Worker 가 발표 +1 · +3 · +6 · +12 · +29분에 풀 런을 깨운다(check_releases.wake_times).
    light(경량 런)면 잎별 일정을 원천에 다시 묻지 않고 직전 풀 런이 적은 목록을 잇는다 — 저장 직전에 FRED · 영국 통계청 · 연준을
    차례로 불러 시세가 그만큼 늦게 나갔다(2026-12-28 15:00 런 105초)."""
    try:
        from check_releases import wake_times
        from consensus import CONSENSUS_MAP
        evs = ((data or {}).get("economicCalendar") or {}).get("events") or []
        base = wake_times(evs, now or datetime.now(KST), set(CALENDAR_INDICATOR_MAP) | set(CONSENSUS_MAP))
        try:                                         # 잎별 확실한 일정(FRED · ONS · 연준) — 일정 이름 표 밖의 거시 잎도 깨운다
            if light:
                more = _meta_wake_times(now or datetime.now(KST))
            else:
                import release_schedule
                more = release_schedule.leaf_wake_times(data, now or datetime.now(KST))
            base = sorted(set(base) | set(more))[:48]
        except Exception as e2:                      # noqa: BLE001
            log(f"[meta] 잎별 발표 시각 실패: {type(e2).__name__}")
        return base
    except Exception as e:                           # noqa: BLE001 — 메타 파일은 늘 쓴다
        log(f"[meta] 발표 시각 목록 실패: {type(e).__name__}")
        return []


def _cal_sources(today):
    """(원천 키, 이벤트 source 접두사, 가져오기 함수). 금통위는 연말이 창에 걸리면 이듬해 쪽도 본다(비어 있어도 됨)."""
    def bok():
        evs = _parse_bok_mpc(_cal_get(_BOK_MPC_URL))
        if (today + timedelta(days=_CAL_AHEAD)).year > today.year:
            try:
                nxt = f"{_BOK_MPC_URL}&pYear={today.year + 1}"
                evs += _parse_bok_mpc(_cal_get(nxt), source=nxt)
            except Exception as e:
                log(f"[Calendar] 금통위 {today.year + 1} 일정 오류(무시): {e}")
        return evs
    return (("bok", _BOK_MPC_URL, bok),
            ("ecb", _ECB_MPM_URL, lambda: _parse_ecb_mpm(_cal_get(_ECB_MPM_URL))),
            ("boj", _BOJ_MPM_URL, lambda: _parse_boj_mpm(_cal_get(_BOJ_MPM_URL))),
            ("fomc", _FOMC_URL, lambda: _parse_fomc(_cal_get(_FOMC_URL))),
            ("kostat", _KOSTAT_URL, lambda: _parse_kostat_plan(_cal_get(_KOSTAT_URL))))


def fetch_intl_calendar(prev_events, daily, today=None):
    """비미국 일정 → (events, status). status[원천] = 건수 | 'carried'(이번 런 안 물음) | 'failed'·'empty'(보존)."""
    today = today or datetime.now(KST).date()
    lo = (today - timedelta(days=_CAL_BACK)).isoformat()
    hi = (today + timedelta(days=_CAL_AHEAD)).isoformat()
    in_win = lambda e: lo <= (e.get("iso") or "") <= hi
    events, status = [], {}
    for key, prefix, get in _cal_sources(today):
        old = [e for e in prev_events or [] if str(e.get("source", "")).startswith(prefix) and in_win(e)]
        if not daily and old and not any(e.get("preserved") for e in old):
            events += old
            status[key] = "carried"
            continue
        try:
            fresh = [e for e in get() if in_win(e)]
            status[key] = len(fresh) or "empty"
        except Exception as e:
            log(f"[Calendar] {key} 일정 오류: {e}")
            fresh, status[key] = [], "failed"
        if fresh:
            # 지난 회의는 이어 둔다 — ECB 페이지는 앞으로의 일정만 싣는다(지난 결정일이 뒤 창(_CAL_BACK)에서 사라지지 않게).
            # 지난 일정은 바뀌지 않으므로 보존 표식을 떼고 잇는다(표식이 남으면 매시 재조회가 창을 벗어날 때까지 돈다).
            got = {(e.get("iso"), e.get("name")) for e in fresh}
            events += fresh + [{k: v for k, v in e.items() if k not in ("preserved", "preservedAt")}
                               for e in old if (e.get("iso") or "") < today.isoformat()
                               and (e.get("iso"), e.get("name")) not in got]
        else:   # 창 안에 회의·발표가 늘 있다 — 0건은 페이지 구조가 바뀐 것. 직전 값을 보존 표식으로 잇는다.
            at = datetime.now(KST).isoformat(timespec="seconds")
            events += [dict(e, preserved=True, preservedAt=e.get("preservedAt") or at) for e in old]
    return events, status


def _merge_calendar(fred_events, intl_events, prev_events, today=None):
    """FRED(미국) + 비미국 일정 합치기. FRED 가 비면 직전 FRED 일정을 보존 표식으로 잇는다(비미국만 남아
    블록이 '비어 있지 않음'이 되면 블록째 보존이 안 돌아 미국 일정이 사라진다). (iso, 이름) 중복 제거."""
    if not fred_events:
        today = today or datetime.now(KST).date()
        lo = (today - timedelta(days=_CAL_BACK)).isoformat()
        at = datetime.now(KST).isoformat(timespec="seconds")
        fred_events = [dict(e, preserved=True, preservedAt=e.get("preservedAt") or at)
                       for e in prev_events or []
                       if _is_us_cal(e) and (e.get("iso") or "") >= lo]
    seen, out = set(), []
    for e in list(fred_events) + list(intl_events):
        k = (e.get("iso"), e.get("name"))
        if k not in seen:
            seen.add(k)
            out.append(e)
    out.sort(key=lambda e: (e.get("iso") or "", e.get("dt") or ""))
    return out


def _calendar_block(cal_data, intl_events, prev_events, today=None):
    """FRED 캘린더 블록(cal_data)에 비미국 일정을 합친다(제자리 수정).

    미국 일정(블록의 본체)을 직전 값으로 이었으면 블록째 preserved 를 단다 — 판정표는 캘린더를 한 덩어리로 보고
    블록 표식만 읽는다. 비미국 일정만 새로 받아 블록이 '비어 있지 않음'이 되면 종전의 블록째 보존이 안 돌아
    FRED 장애가 ok 로 보였다."""
    cal_data["events"] = _merge_calendar(cal_data.get("events") or [], intl_events, prev_events, today)
    if intl_events:
        cal_data["source"] = f"{cal_data.get('source') or 'FRED'} + 연준·한국은행·ECB·BOJ·국가데이터처 공식 일정"
    kept = [e for e in cal_data["events"] if e.get("preserved") and _is_us_cal(e)]
    if kept:
        cal_data["preserved"], cal_data["preservedAt"] = True, kept[0]["preservedAt"]
    return cal_data


# ── 경량(라이트) 빌드 — 장중 고빈도 '시세 전용' 경로 (2026-07 고도화) ──────────────
# 풀 빌드(build_data)는 뉴스·지표·부동산·이력까지 전부 수집해 12~57분이 걸려, 10분 주기
# 스케줄과 겹치며 concurrency 대기열 교체 취소(→ 취소 알림 메일)를 양산했고 장중 시세 반영도
# 런 소요에 묶였다(2026-07 감사: 7일간 취소 76건, 커밋 공백 최대 3.4h). 직전 data.json 을
# 그대로 두고 야후 라이브 시세(지수·환율·원자재)와 서킷브레이커 감지만 ~1분에 덮어쓰는 경량
# 경로를 분리한다 — 무거운 수집은 시간별/일일 풀 런 담당. 트리거: FETCH_LIGHT=1
# (fetch-data.yml 이 Worker dispatch·장중 백업 스케줄에 설정).
# 필라델피아 반도체(SOX)는 알림 판정 대상이라 5분 몫(점검 판 3 2단계) — 매시 몫이던 12-03 밤 화면 ▼2.58%(07:15 값) ↔ 알림 ▲3.3% 가 갈렸다.
_LIGHT_INDICES = (("KOSPI", "^KS11"), ("KOSDAQ", "^KQ11"), ("SP500", "^GSPC"), ("NASDAQ", "^IXIC"), ("SOX", "^SOX"))
_LIGHT_FX = (("USDKRW", "USDKRW=X"), ("EURUSD", "EURUSD=X"), ("USDJPY", "USDJPY=X"))
_LIGHT_COMMODITIES = (("WTI", "CL=F"), ("Gold", "GC=F"), ("Silver", "SI=F"), ("Copper", "HG=F"),
                      ("NatGas", "NG=F"), ("Wheat", "ZW=F"), ("Corn", "ZC=F"), ("Soybean", "ZS=F"))


_TOSS_SRC = "토스증권 Open API"
_KRX_RANK_KEYS = ("marketCap", "volume", "high52", "low52")   # rankingsKr 안의 KRX 목록 — 토스 칸과 따로 산다


def _light_toss(data):
    """경량 런도 PC · 서버 수집기의 토스 스냅샷(15분 주기)을 받는다 → 바꾼 칸 수. 종전엔 매시 풀 런만 읽어 장중
    거래대금 · 체결 · 등락 · ETF · 종목 수급 목록이 최대 1시간 늦었다(2026-10-13 점검 「10:00 기준」이 10:50 에도).
    규칙은 풀 런 그대로 — 등락 · ETF · 랭킹은 오늘 거래일 목록만(오늘 것이 아닌 토스 랭킹 칸은 지운다), 종목 수급은 레코드
    날짜가 있어 그대로. 직전 빌드가 읽은 스냅샷(diagnostics.toss.generatedAt)보다 새것일 때만 받는다(같거나 옛것 = 수집기
    두 대의 시계 어긋남이면 그대로). 이번 스냅샷에서 못 받은 목록이 토스 출처로 남아 있으면 「이전 빌드 보존 ←」을 붙인다 —
    묶음(build_bundles.toss_time)이 옛 목록에 새 스냅샷 시각을 찍지 않게. 묶음 출처(sources["stockMovers"] 등)는 두 목록이
    다 이번에 토스로 왔을 때만 토스로 바꾼다 — 한쪽이 보존이면 판정표가 보존으로 보게."""
    snap = _toss_snapshot() or {}
    gen = snap.get("generatedAt")
    seen = ((data.get("diagnostics") or {}).get("toss") or {}).get("generatedAt")
    if not gen:
        return 0
    try:
        old_snap = bool(seen) and datetime.fromisoformat(gen) <= datetime.fromisoformat(seen)
    except (TypeError, ValueError):
        old_snap = gen == seen
    if old_snap:
        return 0
    src = data.setdefault("sources", {})
    today = _kr_session_date()
    n = 0

    def _put(blk, key, rows):
        nonlocal n
        lab = f"{blk}.{key}"
        if rows:
            data.setdefault(blk, {})[key] = rows
            src[lab] = _TOSS_SRC
            n += 1
        elif str(src.get(lab, "")).startswith(_TOSS_SRC):
            src[lab] = "이전 빌드 보존 ← " + src[lab]

    tg, tl = _snapshot_kospi_movers(snap, today)
    _put("stockMovers", "kospiGainers", tg if _is_valid_mover_list(tg, allow_extreme=True) else None)
    _put("stockMovers", "kospiLosers", tl if _is_valid_mover_list(tl, allow_extreme=True) else None)
    kg, kl = _snapshot_movers(snap, today, "KOSDAQ")
    _put("stockMovers", "kosdaqGainers", kg if _is_valid_mover_list(kg, allow_extreme=True) else None)
    _put("stockMovers", "kosdaqLosers", kl if _is_valid_mover_list(kl, allow_extreme=True) else None)
    etf = snap.get("etfMovers") or {}
    for key in ("etfGainers", "etfLosers"):
        rows = etf.get(key)
        _put("etfMovers", key, rows if rows and all(r.get("as_of") == today for r in rows) else None)
    for blk, keys in (("stockMovers", ("kospiGainers", "kospiLosers")), ("etfMovers", ("etfGainers", "etfLosers"))):
        if all(src.get(f"{blk}.{k}") == _TOSS_SRC for k in keys):
            src[blk] = _TOSS_SRC
    rk = {k: v for k, v in (snap.get("rankings") or {}).items() if v and all(r.get("as_of") == today for r in v)}
    old = data.get("rankingsKr") or {}
    if rk:                                           # 풀 런처럼 토스 칸은 통째로
        data["rankingsKr"] = {**{k: old[k] for k in _KRX_RANK_KEYS if k in old}, **rk, "as_of": today, "source": _TOSS_SRC}
        src["rankingsKr"] = "토스증권 Open API (거래대금·토스 체결 랭킹)"
        n += 1
    else:
        for k in [k for k, v in old.items() if k not in _KRX_RANK_KEYS and isinstance(v, list)
                  and not all(isinstance(r, dict) and r.get("as_of") == today for r in v)]:
            old.pop(k)                               # 자정 넘어 남은 어제 순위 — 풀 런도 싣지 않는다
        if not any(isinstance(v, list) for k, v in old.items() if k not in _KRX_RANK_KEYS):
            old.pop("as_of", None)                   # 토스 칸이 없으면 머리 날짜 · 출처도 없다(풀 런 모양)
            old.pop("source", None)
            if not old:
                data.pop("rankingsKr", None)
        if str(src.get("rankingsKr", "")).startswith(_TOSS_SRC):
            src["rankingsKr"] = "이전 빌드 보존 ← " + src["rankingsKr"]
    if snap.get("stockData"):
        data["stockFlows"] = {"items": snap["stockData"], "generatedAt": gen, "source": "토스증권 Open API (PC 스냅샷)"}
        src["stockFlows"] = "토스증권 Open API (종목별 수급, PC 스냅샷)"
        n += 1
    if n:
        _guard_movers(data)
        dg = data.setdefault("diagnostics", {})
        dg["toss"] = toss_connection_status(src)
        dg["stockMoversSource"] = src.get("stockMovers", "FAILED")   # 풀 런 진단과 같은 칸(빈 표 안내 문구가 읽는다)
        dg["etfMoversSource"] = src.get("etfMovers", "FAILED")
        log(f"[light-toss] 스냅샷 {gen} — {n}칸 갱신")
    return n


def _src_goes_back(node, new_at):
    """새 값의 원천 시각이 지금 잎의 원천 시각보다 옛 것이면 True — 그 값으로 덮지 않는다(점검 판 3 1단계 2-8)."""
    import market_dates
    old_t, new_t = market_dates.parse_ts((node or {}).get("srcAt")), market_dates.parse_ts(new_at)
    return bool(old_t and new_t and new_t < old_t)


def _kr_light_takes(node, q, sym="", now=None):
    """경량 런이 Yahoo 국내 지수 값(q)으로 잎(node)을 덮어도 되나.

    · 기준일이 지금 잎보다 앞이면 덮지 않는다 — 장 시작 직후 Yahoo 에 오늘 봉이 아직 없으면 어제 날짜 값이 온다.
    · 장 밖에서 잎이 이미 그 거래일 마감 값이면 덮지 않는다 — 마지막 거래일 값 하나만 잇는다(2026-12-11 장 마감 뒤
      커밋마다 −5.70 · +1.71 · −5.36% 로 바뀌었다). 잎이 장중 값(15:30 전 시각)이면 마감 값으로 바꾼다."""
    new_day, old_day = str(q.get("as_of") or "")[:10], str(node.get("as_of") or "")[:10]
    if new_day and old_day and new_day < old_day:
        log(f"[light] {sym} 기준일 {new_day} < 잎 기준일 {old_day} — 유지")
        return False
    if new_day and not _kr_in_session(now) and _kr_leaf_final(node, new_day):
        return False
    return True


_HUB_KEY = {"^GSPC": "sp500", "^IXIC": "nasdaq", "^SOX": "sox", "USDKRW=X": "usdkrw", "CL=F": "wti", "GC=F": "gold",
            "SI=F": "silver", "HG=F": "copper", "NG=F": "natgas"}
_HUB_MAX_AGE_MIN = 20       # 선물은 원천이 10분 늦다


def _hub_items(get=None):
    """허브(/live?peek=1, 키 없음)의 칸들. 못 받으면 {} — 그러면 모두 종전처럼 Yahoo 에 묻는다."""
    try:
        r = (get or requests.get)("https://ecom-dashboard-proxy.e-hcg.workers.dev/live", params={"peek": "1"},
                                  headers={"User-Agent": "economic-site-bot"}, timeout=4)
        r.raise_for_status()
        items = (r.json() or {}).get("items")
        return items if isinstance(items, dict) else {}
    except Exception as e:                           # noqa: BLE001 — 허브가 없어도 경량 런은 종전 길로 돈다
        log(f"[light-hub] 못 받음: {type(e).__name__}")
        return {}


def _hub_quote(sym, items, now=None):
    """허브 칸 → fetch_yf 와 같은 꼴 {price, change, base, baseDate, srcAt}. 장이 닫혔거나 늦거나 근거(기준가)를 모르면 None."""
    import market_dates
    it = items.get(_HUB_KEY.get(sym)) if isinstance(items, dict) else None
    if not isinstance(it, dict) or it.get("closed"):
        return None
    p, cp, at = it.get("p"), it.get("cp"), market_dates.parse_ts(it.get("t"))
    if not all(isinstance(x, (int, float)) for x in (p, cp)) or p <= 0 or cp <= -100 or at is None:
        return None
    if not -2 <= ((now or datetime.now(KST)) - at).total_seconds() / 60 <= _HUB_MAX_AGE_MIN:
        return None
    base, day = it.get("b"), it.get("bd")
    if it.get("src") == "naver" and isinstance(it.get("c"), (int, float)):      # 미국 지수 — 네이버는 전일 대비만 준다
        base, day = p - it["c"], market_dates.step_open_day("US", date_cls.fromisoformat(market_dates.session_date("US", at)), -1).isoformat()
    if not isinstance(base, (int, float)) or base <= 0 or not day or abs((p / base - 1) * 100 - cp) > 0.02:
        return None
    return {"price": round(float(p), 2), "change": round((p / base - 1) * 100, 2), "base": round(float(base), 4), "baseDate": day,
            "srcAt": at.astimezone(KST).isoformat(timespec="seconds"),
            **({"source": cnbc_quotes.SOURCE} if it.get("src") == "cnbc" else {})}      # 허브가 월물을 바로잡은 값


def _cnbc_second():
    """원자재 둘째 원천(풀 · 경량 런 공용). 없어도 Yahoo 로 그대로 간다."""
    try:
        return cnbc_quotes.fetch(requests.get)
    except Exception as e:                              # noqa: BLE001
        log(f"[CNBC] 원자재 오류: {type(e).__name__}")
        return {}


_NEWS_EVERY_MIN = 20       # 장중 뉴스 간격(2026-12-28 갱신 속도 4단계) — 종전엔 매시 풀 런만 받았다


def _news_due(data, now=None):
    """평일 08:30~16:00(KST)이고 받은 지 20분이 지났으면 True."""
    import market_dates
    now = now or datetime.now(KST)
    if now.weekday() >= 5 or not (8, 30) <= (now.hour, now.minute) < (16, 0):
        return False
    at = market_dates.parse_ts((data.get("news") or {}).get("lastFetched"))
    return at is None or (now - at).total_seconds() / 60 >= _NEWS_EVERY_MIN


def _light_news(data, ahead):
    """미리 받기 시작한 뉴스를 싣는다. 주제가 하나라도 줄면(원천 일부 실패) 싣지 않고 직전 뉴스를 둔다. → 실었으면 1."""
    got = ahead.take(fetch_news_all_feeds)
    topics = lambda n: {k for k, v in (n or {}).items() if isinstance(v, list) and v}     # noqa: E731
    if not got or topics(data.get("news")) - topics(got):
        log("[light-news] 받지 못한 주제가 있어 직전 뉴스 유지")
        return 0
    data["news"] = {**got, "by": "light"}
    log(f"[light-news] 주제 {len(topics(got))}개 갱신")
    return 1


def build_light_data():
    """직전 data.json 위에 라이브 시세만 갱신 → (data, 갱신 건수). prev 없으면 (None, 0).

    lastUpdated 는 '시세가 1건이라도 실제 갱신됐을 때만' 새로 스탬프한다 — 전량 실패 런이
    옛값을 '방금 갱신됨'으로 위장하지 않게(정직화). 이상치(±20% 급변)는 프록시 글리치로 보고
    기존 값을 유지한다(apply_live_quotes 와 동일 원칙 — 오염 값이 저장소에 커밋되는 것 방지)."""
    prev = _load_prev_data("data.json")
    if not prev:
        return None, 0
    data = prev
    ahead = Ahead(log)
    news_due = bool(NAVER_CLIENT_ID and NAVER_CLIENT_SECRET) and _news_due(data)
    if news_due:                                     # 시세와 동시에 받는다 — 시세 저장이 뉴스를 기다리는 것은 길어야 40초
        ahead.start("news", [fetch_news_all_feeds], 40)
    updated, hub, from_hub = [0], _hub_items(), []

    def _apply(node, field, sym, price_too=True, second=None):
        q = _hub_quote(sym, hub)
        if q and node.get("srcAt") and not _src_goes_back(node, q["srcAt"]):     # 지금 값보다 옛것이거나 견줄 시각이 없으면 Yahoo 로
            from_hub.append(sym)
        else:
            q = fetch_yf(sym)
        q, why = cnbc_quotes.pick(q, second)
        if why:
            log(f"[CNBC] {sym}: {q['price']} ({q['change']:+.2f}%) — {why}")
        if not q or not q.get("price"):
            return
        if price_too and sym not in _YF_ASOF and _src_goes_back(node, q.get("srcAt")):   # 코스피 · 코스닥 시각은 원천이 섞여(토스 수집 시각 · 네이버 체결 시각) 비교 안 함
            log(f"[light] {sym} 원천 시각 거꾸로({node.get('srcAt')} → {q.get('srcAt')}) — 유지")
            return
        if sym in _YF_ASOF and not _kr_light_takes(node, q, sym):    # 코스피 · 코스닥은 시각 대신 기준일로 줄 세운다
            return
        old = node.get(field)
        try:
            if old and abs(float(q["price"]) / float(old) - 1) > 0.20:
                log(f"[light] {sym} 이상치 의심({old} → {q['price']}) — 유지")
                return
        except (TypeError, ValueError, ZeroDivisionError):
            pass
        if price_too:
            node[field] = q["price"]
        node["change"] = q["change"]
        _put_base(node, q if price_too else None)
        if q.get("srcAt") and price_too:
            node["srcAt"] = q["srcAt"]
        elif price_too:
            node.pop("srcAt", None)      # 새 값인데 시각을 모르면 옛 시각을 남기지 않는다
        if q.get("as_of"):
            node["as_of"] = q["as_of"]
        node.pop("stale", None)          # 새 시세가 들어왔다 — 풀 런이 남긴 '직전 값 보존' 표식 해제
        node.pop("staleSince", None)
        if q.get("source"):
            node["source"] = q["source"]
        elif node.get("source") == cnbc_quotes.SOURCE:
            node.pop("source")           # Yahoo 로 돌아왔다
        updated[0] += 1

    for key, sym in _LIGHT_INDICES:
        _apply(data.setdefault("indices", {}).setdefault(key, {}), "price", sym)
    for key, sym in _LIGHT_FX:
        _apply(data.setdefault("fx", {}).setdefault(key, {}), "rate", sym)
    # 교차 환율(EURKRW/JPYKRW) 재계산 — build_data 와 동일 규칙(값 · 원천 시각 일관성 유지)
    _fx_cross(data.get("fx") or {}, fetch_yf("EURKRW=X"), fetch_yf("JPYKRW=X"))
    second = _cnbc_second()              # 풀 런이 바로잡은 월물을 5분마다 Yahoo 값으로 되덮지 않게
    for key, sym in _LIGHT_COMMODITIES:
        _apply(data.setdefault("commodities", {}).setdefault(key, {}), "price", sym, second=second.get(key))
    quotes = updated[0]
    log(f"[light-hub] 허브 값 {len(from_hub)}개: {', '.join(from_hub) or '없음'} · 나머지는 Yahoo")
    try:
        updated[0] += _light_toss(data)
    except Exception as e:                           # 토스 목록이 실패해도 시세 갱신은 나간다
        log(f"[light-toss] 오류(무시): {e!r}")
    try:
        updated[0] += _light_flows(data)
    except Exception as e:                           # noqa: BLE001 — 수급이 실패해도 시세 갱신은 나간다
        log(f"[light-flows] 오류(무시): {e!r}")
    try:
        updated[0] += _light_kr_live(data)
    except Exception as e:                           # noqa: BLE001 — 순위가 실패해도 시세 갱신은 나간다
        log(f"[light-kr] 오류(무시): {e!r}")
    if news_due:
        try:
            updated[0] += _light_news(data, ahead)
        except Exception as e:                       # noqa: BLE001 — 뉴스가 실패해도 시세 갱신은 나간다
            log(f"[light-news] 오류(무시): {e!r}")
    if quotes:                                       # 시각은 시세가 움직였을 때만 — 묶음 · 화면이 이 시각으로 지수 · 환율 · 원자재를 「실시간」으로 잰다
        data["lastUpdated"] = datetime.now(KST).isoformat()
    # KRX 로그인은 import 때 경량 런도 한다 — 직전 빌드 값을 그대로 이으면 계정을 고친 뒤에도 몇 런 동안 「실패」로 보였다(2026-11-04)
    if _KRX_LOGIN_AVAILABLE:
        dg = data.setdefault("diagnostics", {})
        dg["krxLoggedIn"] = _KRX_LOGGED_IN
        dg["krxLoginTrace"] = [list(t) for t in KRX_LOGIN_TRACE][-3:]
    return data, updated[0]


_NAVER_KEEP_MIN = 20       # Yahoo 국내 지수는 약 20분 늦다 — 직전 네이버 값이 이보다 새로우면 그쪽이 낫다


def _keep_naver_index(ind, name, prev=None, now=None):
    """네이버를 못 받은 런 — 직전 빌드의 네이버 값이 20분 안이면 그것을 잇는다. 아니면 이번 런의 Yahoo 값(원천 시각이 20분쯤 늦어
    화면이 「지연」으로 보인다)을 쓴다. 되돌렸으면 True."""
    import market_dates
    prev = _load_prev_data("data.json") if prev is None else prev
    old = ((prev or {}).get("indices") or {}).get(name)
    cur = ind.get(name) if isinstance(ind.get(name), dict) else {}
    at = market_dates.parse_ts((old or {}).get("srcAt")) if isinstance(old, dict) and old.get("src") == "naver" else None
    cur_at = market_dates.parse_ts(cur.get("srcAt"))
    age = ((now or datetime.now(KST)) - at).total_seconds() / 60 if at else None
    if age is not None and 0 <= age <= _NAVER_KEEP_MIN and not (cur_at and cur_at > at):
        ind[name] = dict(old)
        log(f"[naver-rt] {name} 못 받음 — 직전 네이버 값 유지({old.get('srcAt')})")
        return True
    if cur.get("src") == "naver" and cur_at != at:
        cur.pop("src", None)
    return False


_FLOW_EVERY_MIN = 8        # 장중 수급 화면 갱신 간격
_KR_LIVE_EVERY_MIN = 8     # 장중 국내 순위 · 국내 금 갱신 간격(전 종목 목록 약 50쪽)
_NAVER_KR_SRC = "네이버 증권 (장중 값, 다음 거래일 거래소 확정치로 교체)"


def _light_kr_live(data, now=None):
    """장중 시가총액 · 거래량 순위와 국내 금을 네이버에서 받는다 → 바꾼 칸 수. 못 받으면 직전 값 그대로."""
    import market_dates
    now = now or datetime.now(KST)
    if not _kr_in_session(now):
        return 0
    rk, n = data.get("rankingsKr") if isinstance(data.get("rankingsKr"), dict) else {}, 0
    at = market_dates.parse_ts((rk.get("marketCap") or {}).get("at"))
    if not (at and 0 <= (now - at).total_seconds() < _KR_LIVE_EVERY_MIN * 60):
        try:
            for key, node in naver_kr.rankings(now, requests.get).items():
                data.setdefault("rankingsKr", {})[key] = node
                data.setdefault("sources", {})[f"rankingsKr.{key}"] = _NAVER_KR_SRC
                n += 1
        except Exception as e:                       # noqa: BLE001 — 한 시장이라도 못 받으면 순위는 직전 값
            log(f"[light-kr] 순위 못 받음: {type(e).__name__} {str(e)[:80]}")
    try:
        g = naver_kr.gold(now, requests.get)
    except Exception as e:                           # noqa: BLE001
        g = None
        log(f"[light-kr] 국내 금 못 받음: {type(e).__name__}")
    old = (data.get("commodities") or {}).get("GoldKRW") or {}
    if g and naver_kr.newer(old, g) is g and not (old.get("price") and abs(g["price"] / old["price"] - 1) > 0.20):
        data.setdefault("commodities", {})["GoldKRW"] = g
        n += 1
    log(f"[light-kr] 국내 순위 · 금 {n}칸 갱신")
    return n


def _light_flows(data, now=None):
    """장중 오늘 수급 행(코스피 · 코스닥)만 네이버에서 다시 받는다 → 바꾼 시장 수. 지난 날 행 · 대조는 매시 런 몫.

    lastFetched 는 올리지 않는다 — merge_newer 가 이 시각으로 블록 주인을 고르므로, 올리면 매시 런이 새로 받은 지난 날 행을 되돌린다."""
    now = now or datetime.now(KST)
    inv = data.get("investorTrading")
    if not isinstance(inv, dict) or not inv.get("daily") or not _kr_in_session(now):
        return 0
    import investor_flows
    import market_dates
    at = market_dates.parse_ts(inv.get("portalFetchedAt"))
    if at and 0 <= (now - at).total_seconds() < _FLOW_EVERY_MIN * 60:
        return 0
    day, n = now.strftime("%Y-%m-%d"), 0
    for market, blk in (("KOSPI", inv), ("KOSDAQ", inv.get("kosdaq"))):
        rows = blk.get("daily") if isinstance(blk, dict) else None
        if not rows:
            continue
        try:
            r = investor_flows.naver_day(market, day.replace("-", ""), timeout=6)
        except Exception as e:                       # noqa: BLE001 — 못 받으면 직전 행 그대로
            log(f"[light-flows] {market} 못 받음: {type(e).__name__}")
            continue
        if not r:
            continue
        row = {**r, "src": "naver"}
        if rows[-1].get("date") == day:
            rows[-1] = {**rows[-1], **row}
        elif str(rows[-1].get("date")) < day:
            rows.append(row)
        else:
            continue
        n += 1
        if market == "KOSPI":
            inv["portalFetchedAt"] = now.isoformat(timespec="seconds")
    return n


def _apply_naver_kr_indices(d):
    """코스피 · 코스닥 값 · 등락을 네이버 실시간(공식 전날 종가 대비)으로 맞춘다 — 오늘 09:00 뒤 값일 때만.

    왜(2026-11-20, 기획 4ioDhgSA ② · 결정 D8): 11:56 화면 코스피가 다른 기준값(5,084.76)으로 −3.71% 였다(실제 전날 5,137.89
    대비 −4.70%). 네이버 등락률은 거래소 공시 기준가와 같은 공식 전날 종가 기준이다. 09:00 전 · 휴장일 값(= 전날 종가)은
    건드리지 않는다(개장 가드). 실패하면 그대로 둔다."""
    try:
        import naver_realtime
    except Exception as e:                                 # noqa: BLE001
        log(f"[naver-rt] 모듈 없음: {e}")
        return
    ind = d.setdefault("indices", {})
    for t, name in (("kospi", "KOSPI"), ("kosdaq", "KOSDAQ")):
        q = naver_realtime.quote(t)
        if not q:
            _keep_naver_index(ind, name)
            continue
        if not q.get("live"):
            if isinstance(ind.get(name), dict):
                ind[name].pop("src", None)           # 이 값은 네이버 장중 값이 아니다 — 다음 실패 때 이어받지 않게
            continue
        node = ind.get(name) if isinstance(ind.get(name), dict) else {}
        day = str(q.get("asOf") or "")[:10]
        if day and str(node.get("as_of") or "")[:10] > day:   # 더 새 거래일 값이 이미 있다(일어날 일은 없지만 날짜로 막는다)
            continue
        old = node.get("change")
        node.update({"price": round(q["value"], 2), "change": round(q["changePct"], 2), "src": "naver"})
        _put_base(node, {"base": q.get("prevClose")})          # 옛 원천의 기준가를 남기지 않는다(등락과 어긋난다)
        if q.get("asOf"):
            node["srcAt"] = q["asOf"]                          # 네이버 localTradedAt(KST) — 번들 live asOf 가 수집 시각 대신 쓴다
            node["as_of"] = day                                # 기준일 = 체결 시각의 날짜(live 는 오늘 09:00 뒤 값만)
        else:
            node.pop("srcAt", None)
        node.pop("stale", None)                                # 실시간 값이 들어왔다 — 되살린 값 표식 해제
        node.pop("staleSince", None)
        ind[name] = node
        d.setdefault("sources", {})["indices_kr_live"] = "네이버 증권 실시간(공식 전날 종가 대비)"
        if old is not None and abs(float(old) - q["changePct"]) > 0.3:
            log(f"[naver-rt] {name} 등락 {old:+.2f}% → {q['changePct']:+.2f}% (전날 종가 {q.get('prevClose')})")


def _kind_watch(d, prev, now=None):
    """거래소 공시 읽기 실패 · 회복을 #시스템에 한 줄씩(2026-11-20, 기획 4ioDhgSA ⑦).

    장중(평일 08:50~18:00)에 marketHalts.kindRead 가 15분 넘게 fail 이면 한 번 알리고(사이드카 경보가 멈춘 상태 — 서킷은 지수
    추정으로 간다), 다시 ok 가 되면 「회복」 한 줄. 상태는 data.json diagnostics.kindRead 가 잇는다(런마다 같은 경고 반복 금지)."""
    now = now or datetime.now(KST)
    read = (d.get("marketHalts") or {}).get("kindRead")
    st = dict((((prev or {}).get("diagnostics") or {}).get("kindRead")) or {})
    if read == "ok":
        if st.get("alerted"):
            try:
                import notify_discord
                notify_discord.system("거래소 공시(사이드카 · 서킷) 다시 읽힘 — 경보 정상", title="✅ 회복")
            except Exception:                                  # noqa: BLE001
                pass
        st = {"ok": True, "lastOkAt": now.isoformat(timespec="seconds")}
    elif read == "fail":
        st["ok"] = False
        st.setdefault("failSince", now.isoformat(timespec="seconds"))
        try:
            since = datetime.fromisoformat(st["failSince"])
        except ValueError:
            since = now
        if not st.get("alerted") and (now - since).total_seconds() >= 15 * 60:
            try:
                import notify_discord
                notify_discord.system(f"거래소 공시 목록을 {since.astimezone(KST):%H:%M}부터 못 읽음 — 사이드카 경보 멈춤, "
                                      "서킷은 실시간 지수로 「추정」 경보", title="⚙️ 거래소 공시 읽기 실패")
            except Exception:                                  # noqa: BLE001
                pass
            st["alerted"] = True
    else:
        return
    d.setdefault("diagnostics", {})["kindRead"] = st


def run_light_build():
    """FETCH_LIGHT=1 진입점 — 경량 빌드 + 서킷브레이커 감지 + 파일 쓰기. 항상 exit 0.

    갱신 0건이면 data.json 을 건드리지 않고 종료한다(커밋 스텝이 '변경 없음'으로 스킵 →
    빈 커밋·거짓 lastUpdated 없음). prev 자체가 없으면 풀 런이 채울 때까지 무변경 종료."""
    log("=== FETCH_LIGHT=1 — 경량(시세 전용) 빌드 ===")
    d, updated = build_light_data()
    if d is None:
        log("[light] 이전 data.json 없음 — 경량 빌드 불가(무변경 종료, 풀 런이 먼저 필요)")
        return
    if not updated:
        log("[light] 갱신된 시세 0건 — data.json 미변경 종료(커밋 없음, lastUpdated 유지)")
        return
    # 서킷브레이커·사이드카 감지 — 경량 런이 장중 최빈 경로이므로 프론트 배너 신선도도 여기서 확보.
    # (카카오 발송 소유권은 stock-alerts.yml/check_halts.py — 여기서는 data.json 갱신만.)
    _apply_naver_kr_indices(d)
    try:
        import market_halts
        d["marketHalts"] = market_halts.detect_market_halts(d, _load_prev_data("data.json"))
        _mh = d["marketHalts"]
        _kind_watch(d, _load_prev_data("data.json"))
        log(f"[light-halts] active={len(_mh.get('active', []))} history={len(_mh.get('history', []))}")
    except Exception as _e:
        print(f"[light-halts] 감지 skipped: {_e}")
    # 직렬화를 먼저 끝내고 쓴다 — 중간에 TypeError 가 나도 기존 data.json 이 반쯤 잘린
    # 채로 남지 않는다(스트리밍 json.dump 는 파일을 이미 잘라놓은 뒤 죽는다).
    _payload = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    with open("data.json", "w", encoding="utf-8") as f:
        f.write(_payload)
    import merge_newer
    merge_newer.write_part(d)                        # 경량 런 몫만 — 저장이 겹치면 이 몫을 원격 본 위에 얹는다
    meta = {"lastUpdated": d["lastUpdated"], "bytes": os.path.getsize("data.json"), "releaseAt": calendar_wake_times(d, light=True)}
    with open("data_meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    log(f"=== 경량 빌드 완료: 시세 {updated}건 갱신 → data.json ===")


if __name__ == "__main__":
    if os.environ.get("FETCH_LIGHT", "").strip() in ("1", "true", "yes"):
        run_light_build()
        sys.exit(0)
    log("=== 시장 데이터 수집 시작 ===")
    for name, key in [
        ("KRX",         KRX_API_KEY),
        ("FRED",        FRED_API_KEY),
        ("ECOS",        ECOS_API_KEY),
        ("R-ONE",       REALESTATE_API_KEY),
        ("KOSIS",       KOSIS_API_KEY),
        ("data.go.kr",  DATA_GO_KR_API_KEY),
        ("EXIM",        EXIM_API_KEY),
        ("KIS",         KIS_APP_KEY),
        ("NaverSearch", NAVER_CLIENT_ID),
        ("OpenDART",    OPENDART_API_KEY),
    ]:
        if key:
            log(f"[{name}] API 키 설정됨")
        else:
            log(f"[{name}] API 키 없음")
    # 추가 상태 로그 — 어떤 데이터 소스가 활성/비활성인지 명확히
    log(f"[STATE] pykrx 가용: {_PYKRX_AVAILABLE} (False 면 pip install pykrx 필요)")
    log(f"[STATE] KIS_ENABLED={KIS_ENABLED} (False 면 KIS 토큰 발급 안함 = 카카오톡 알람 없음)")
    d = build_data()
    # 🌊 ENSO(엘니뇨·라니냐) 실측 — 일일 런에서만 갱신(과호출 방지). 실패 시 직전 블록 보존.
    try:
        _is_daily = os.environ.get("AV_FETCH_FULL", "").strip() in ("1", "true", "yes")
        if _is_daily:
            _enso = fetch_climate.fetch_enso()
            if _enso is not None:
                d["climate"] = {"enso": _enso}
            # _enso is None → 기존 d["climate"] 유지(아래 보존 로직)
        # 비일일 런 또는 미수집 시: 직전 data.json 의 climate 를 보존
        if "climate" not in d:
            try:
                with open("data.json", encoding="utf-8") as _f:
                    _prev = json.load(_f)
                if isinstance(_prev.get("climate"), dict):
                    d["climate"] = _prev["climate"]
                    if isinstance(d["climate"].get("enso"), dict):      # 통째 복사 — 이어 씀 표식(판정표 climate.enso)
                        # 일일 런이 못 받은 것 = 미수집(preserved), 매시 런의 복사 = 설계상 잇기(lane — 판정표 「이어 씀」, 보존 아님).
                        # 직전이 이미 미수집이면 그 표식을 매시 런이 지우지 않는다.
                        _e0 = d["climate"]["enso"]
                        d["climate"] = dict(d["climate"], enso=_mark_preserved(
                            _e0, None if (_is_daily or _e0.get("preserved")) else "lane"))
            except (OSError, ValueError):
                pass
        # 🌊 기후→경제 영향 매핑(IMF WP/15/89, 2015) — 실측 enso 국면에서 파생.
        # 매번 재계산(정적 매핑 + 실측 국면 포인터). enso 가 없으면 생략(값 날조 금지).
        if isinstance(d.get("climate"), dict) and isinstance(d["climate"].get("enso"), dict):
            d["climate"]["impact"] = climate_impact.build_impact(d["climate"]["enso"])
    except Exception as _e:
        print(f"[climate] skipped: {_e}")
    # 🚨 시장중단(서킷브레이커·사이드카) 감지 — data.json.marketHalts 생성.
    # 디스크의 직전 data.json(아직 미갱신)을 읽어 active 를 이월. 실패해도 직전 블록 보존(날조 금지).
    _apply_naver_kr_indices(d)
    try:
        import market_halts
        d["marketHalts"] = market_halts.detect_market_halts(d, _load_prev_data("data.json"))
        _mh = d["marketHalts"]
        _kind_watch(d, _load_prev_data("data.json"))
        log(f"[halts] active={len(_mh.get('active', []))} history={len(_mh.get('history', []))}")
    except Exception as _e:
        print(f"[halts] 감지 skipped: {_e}")
        _prev_mh = (_load_prev_data("data.json") or {}).get("marketHalts")
        if isinstance(_prev_mh, dict):
            d["marketHalts"] = _mark_preserved(_prev_mh)     # 감지 실패 — 직전 블록을 잇되 판정표가 보존으로 센다
    # 📚 이력 분리(A14) — 모든 preserve/merge·끝점 동기화가 끝난 뒤, 직렬화 직전.
    # data.json 엔 계열마다 끝 HISTORY_TAIL점, 5년 전체는 history.json(일일 런에서만 재작성).
    split_history(d, _load_prev_data("data.json"),
                  os.environ.get("AV_FETCH_FULL", "").strip() in ("1", "true", "yes"))
    output_path = "data.json"
    # 직렬화 → 쓰기 순서 (위 run_light_build 와 동일 이유: 부분 기록 방지)
    _payload = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(_payload)
    # 경량 메타 파일(~100B) — 프런트 loadRealData() 가 이것만 선조회해 lastUpdated 가 그대로면
    # 3.6MB 본체 재다운로드를 생략한다 (자동 갱신 주기마다 전량 재수신하던 트래픽 절감).
    meta = {"lastUpdated": d["lastUpdated"], "bytes": os.path.getsize(output_path), "releaseAt": calendar_wake_times(d)}
    with open("data_meta.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    log(f"=== 완료: {d['lastUpdated']} → {output_path} ===")
    log(f"[RESULT] stockMovers: {d['diagnostics'].get('stockMoversSource','-')}")
    log(f"[RESULT] etfMovers:   {d['diagnostics'].get('etfMoversSource','-')}")
    news = d.get("news", {})
    total_news = sum(len(v) for k, v in news.items() if k != "lastFetched" and isinstance(v, list))
    log(f"[RESULT] news:        {total_news}건 ({len([v for v in news.values() if isinstance(v, list) and v])}/16 카테고리)")
