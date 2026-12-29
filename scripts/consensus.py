"""경제 일정 컨센서스 — 나스닥 경제 일정에서 발표값 · 컨센서스 · 직전 값을 받아 일정 행에 붙인다.

왜 나스닥인가(2026-10-30 실측, 기획서 EiKJcHkR 2-2): 한국(CPI · 기준금리 · GDP · 수출)과 미국 주요 지표의
컨센서스를 날짜별로 주고, 2024년까지 지난 회차도 조회된다. GitHub 서버에서도 받아졌다(임시 가지 시험).
ForexFactory 주간 묶음은 이번 주만 있고 한국이 없다. Investing.com 은 403, Trading Economics 는 유료.

발표값도 여기서 받는다 — 컨센서스와 견줄 값은 같은 자료원이어야 한다. FRED 물가지수로 직접 계산한 미국 CPI
전월비는 2026-10 회차를 +0.7% 로 냈지만 공식 발표와 컨센서스는 0.6% 였다(반올림 차이로 「높음」 오판).
긴 추이 그래프는 지금처럼 FRED 를 쓴다.

나스닥 자료의 함정:
  · 조회일(date=) = 미국 동부 발표일 + 1일. 시각 칸(`gmt`)도 실제로는 미국 동부 시각이다
    (한국 CPI 08:00 KST 가 전날 「19:00」 으로 온다).
  · 같은 이름이 두 줄이다 — 「CPI」 아래 전월 대비와 전년 대비. 지난 회차 발표값과 이어지는 쪽으로 가른다
    (split_pair — 「직전 값이 작은 쪽 = 전월」 규칙은 유로 GDP · 한국 광공업생산에서 뒤집혔다).
  · 앞으로의 컨센서스는 발표 며칠 전에야 채워진다 — 일일 런마다 다시 받는다.
  · 빈 칸은 "" · " " · "&nbsp;" 로 온다.
"""
import json
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone

import net_count

KST = timezone(timedelta(hours=9))
NASDAQ_URL = "https://api.nasdaq.com/api/calendar/economicevents?date={}"
_NASDAQ_HOST = "api.nasdaq.com"
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36",
       "Accept": "application/json"}
SOURCE = "나스닥 경제 일정"
FRED_ACT_SRC = "FRED 발표값"      # 나스닥이 답하지 않을 때의 예비(fetch_data.fill_fred_act)

# 일정 이름 → (나스닥 나라, 나스닥 지표 이름(소문자), 고르기, 표기)
#   고르기: "short" = 같은 이름 두 줄 중 전월 · 전기 대비 · "long" = 전년 대비(split_pair 가 가른다)
#           "level" = % 가 아닌 줄(주택착공 1.221M) · None = 한 줄뿐
#   표기는 fetch_data._fmt_indicator 와 같은 꼴 — 캘린더의 기존 값과 나란히 놓인다.
CONSENSUS_MAP = {
    "미국 CPI (전월비)":                ("United States", "cpi", "short", "pct1"),
    "미국 CPI (전년비)":                ("United States", "cpi", "long", "pct1"),
    "미국 PPI":                        ("United States", "ppi", "short", "pct1"),
    "미국 소매판매":                    ("United States", "retail sales", "short", "pct1"),
    "미국 GDP":                        ("United States", "gdp", None, "pct1"),
    "미국 PCE 물가지수":                ("United States", "pce price index", "short", "pct1"),
    "미국 비농업고용(NFP)":             ("United States", "nonfarm payrolls", None, "kd"),
    "미국 FOMC 회의":                  ("United States", "fed interest rate decision", None, "pct2"),
    "미국 산업생산":                    ("United States", "industrial production", "short", "pct1"),
    "미국 주택착공 (Housing Starts)":    ("United States", "housing starts", "level", "raw1k"),
    "한국 소비자물가동향":              ("South Korea", "cpi", "long", "pct1"),
    "한국은행 금통위 (통화정책방향)":     ("South Korea", "interest rate decision", None, "pct2"),
    "ECB 통화정책 결정":                ("Euro Zone", "deposit facility rate", None, "pct2"),
    "일본은행(BOJ) 금융정책결정회합":     ("Japan", "boj interest rate decision", None, "pct2"),
}

_FULL_BACK = 62      # 일일 런: 이만큼 지난 회차까지 다시 받는다(캘린더 뒤 창과 같은 폭)
_FULL_AHEAD = 10     # 일일 런: 앞으로 이만큼(컨센서스가 들어오는 구간)
_RECENT_H = 6        # 일반 런: 발표 시각이 최근 이 안에 지난 회차만 받는다(10분 주기 런의 요청 수를 줄인다)


def _us_dst(d):
    """미국 서머타임 — 3월 둘째 일요일 ~ 11월 첫 일요일 전날 (fetch_data._us_dst 와 같은 규칙)."""
    mar, nov = d.replace(month=3, day=1), d.replace(month=11, day=1)
    return (mar + timedelta(days=(6 - mar.weekday()) % 7 + 7)) <= d < (nov + timedelta(days=(6 - nov.weekday()) % 7))


def _release_kst(ev):
    """일정 행의 발표 시각(KST). dt = 'MM.DD HH:MM'(앞에 ~ 가 붙기도 함), iso = KST 날짜."""
    iso = ev.get("iso") or ""
    hm = str(ev.get("dt") or "").replace("~", "").split()[-1:] or ["00:00"]
    try:
        h, m = (int(x) for x in hm[0].split(":"))
    except ValueError:
        h, m = 0, 0
    try:
        y, mo, d = (int(x) for x in iso.split("-"))
        return datetime(y, mo, d, h, m, tzinfo=KST)
    except ValueError:
        return None


def query_date(ev):
    """일정 행 → 나스닥 조회일. 발표 시각을 미국 동부로 바꾼 날짜 + 1일."""
    k = _release_kst(ev)
    if k is None:
        return None
    naive = k.replace(tzinfo=None)
    et = naive - timedelta(hours=13)
    if not _us_dst(et.date()):
        et = naive - timedelta(hours=14)
    return (et.date() + timedelta(days=1)).isoformat()


def _num(s):
    """'0.6%' · '-5.2%' · '29K' · '1.221M' · '6,368.6B' → (값, 단위). 빈 칸이면 (None, '')."""
    t = str(s or "").replace("&nbsp;", "").replace(",", "").strip()
    if not t:
        return None, ""
    unit = t[-1] if t[-1] in "%KMB" else ""
    try:
        return float(t.rstrip("%KMB")), unit
    except ValueError:
        return None, ""


def _fmt(val, unit, how):
    if val is None:
        return ""
    if how == "pct1":
        return f"{'+' if val >= 0 else ''}{val:.1f}%"
    if how == "pct2":
        return f"{val:.2f}%"
    if how == "kd":       # 천 명 증감 — 나스닥은 'K' 단위로 준다
        v = val * 1000 if unit == "M" else val
        return f"{'+' if v >= 0 else ''}{int(round(v))}K"
    if how == "raw1k":    # 천 호 — 나스닥은 '1.221M'
        return f"{val * 1000 if unit == 'M' else val:.1f}"
    if how == "bn":       # 십억 단위 금액 — 나스닥은 '61.46B'
        return f"{val:.2f}B"
    return str(val)


def _single_is(row, how, memory):
    """같은 이름이 한 줄만 온 날 — 그 줄이 how(short/long) 기준인지. 직전 값이 그 기준의 지난 발표값과 맞고(0.15 안)
    다른 기준의 지난 발표값과는 멀 때(0.3 넘게)만 그렇다고 본다. 둘 중 하나라도 모르면 고르지 않는다(지어내지 않는다).
    2026-11-10 미국 CPI: 1년 전(2025-10) 지수가 셧다운으로 없어 전년비 줄이 빠지고 전월비 한 줄(0.4%, 직전 0.6%)만 왔다 —
    두 줄을 기다리던 고르기가 실패해 그 회차 발표값을 끝내 못 받았다."""
    v = _num(row.get("previous"))[0]
    same = (memory or {}).get(how)
    other = (memory or {}).get("long" if how == "short" else "short")
    if v is None or same is None or other is None:
        return False
    return abs(v - same) <= 0.15 and abs(v - other) > 0.3


# ── 같은 이름 두 줄 가르기 ─────────────────────────────────────────────────────
# 예전 규칙은 「직전 값 절댓값이 작은 쪽 = 전월(전기)비」 하나였다. 두 값 크기가 비슷하거나 변동이 큰 달엔 틀린다 —
# 유로존 GDP 12-08(전기비 0.4 · 직전 0.7 / 전년비 1.3 · 직전 0.5)을 뒤집어 전기비 1.3% 로 적었고, 한국 광공업생산은
# 2026-03~11 아홉 회차 중 다섯을 뒤집었다(11-30 전월비 −3.6 · 전년비 +16.1 → 전월비 +16.1). 이제 지난 회차 발표값과
# 이어지는 쪽으로 가른다(_by_memory). 새 기간이면 이번 줄의 「이전」이 지난 회차 그 기준 발표값과, 같은 기간을 다시
# 발표하면(속보 → 잠정 → 확정) 이번 「실제」가 지난 회차 발표값과 이어진다. 두 해석이 다 안 맞으면 고르지 않는다.
# 지난 회차가 없거나 오래됐을 때만 크기로 가른다(_by_size, 컨센서스 → 직전 값 → 발표값 차례로 뚜렷할 때만).
_LINK_DAYS = 45           # 월간 짝: 이 안의 지난 회차만 「바로 앞 회차」로 본다(두 회차 전과 견주면 우연히 맞는다)
_LINK_DAYS_Q = 100        # 분기 짝(GDP): 지난 분기 확정치 → 이번 분기 속보가 50~97일
_FIT = 0.6                # 연속성 허용 폭(두 줄 거리 합, %p) = 0.6 + 기억 값 크기 합의 10% — 수정 발표(−2.2 → −1.7)를 받는다
_FIT_REL = 0.1
_MARGIN = 0.3             # 맞는 해석이 다른 해석보다 이만큼, 그리고 두 배 넘게 가까워야 가른다


def _link_days(nm):
    return _LINK_DAYS_Q if "gdp" in str(nm).lower() else _LINK_DAYS


def _gap(q0, q1):
    try:
        return (date_from(q1) - date_from(q0)).days
    except (TypeError, ValueError):
        return None


def _cont(x, y, mem):
    """x 를 전월(전기)비, y 를 전년비로 볼 때 지난 회차와의 거리 — 새 기간(이번 「이전」 ≈ 지난 발표값)과
    같은 기간 다시 발표(이번 「실제」 ≈ 지난 발표값) 중 가까운 쪽. 견줄 값이 없으면 None."""
    out = []
    for k in ("previous", "actual"):
        xv, yv = _num(x.get(k))[0], _num(y.get(k))[0]
        if xv is not None and yv is not None:
            out.append(abs(xv - mem["short"]) + abs(yv - mem["long"]))
    return min(out) if out else None


def _by_memory(a, b, mem):
    """지난 회차와 이어지는 쪽으로 가른다 → (전월비 줄, 전년비 줄) · "none"(두 해석 다 안 맞음 — 고르지 않는다) ·
    None(둘 다 비슷하게 맞음 — 기억으로는 가를 수 없다)."""
    d1, d2 = _cont(a, b, mem), _cont(b, a, mem)
    if d1 is None or d2 is None:
        return None
    best, other = min(d1, d2), max(d1, d2)
    if best > _FIT + _FIT_REL * (abs(mem["short"]) + abs(mem["long"])):
        return "none"
    if other - best < _MARGIN or other < 2 * best:
        return None
    return (a, b) if d1 < d2 else (b, a)


def _by_size(a, b):
    """기억 없이 크기로 가른다 — 작은 쪽이 전월(전기)비. 컨센서스 → 직전 값 → 발표값 차례로, 한쪽이 뚜렷이
    (1.5배 + 0.05) 작을 때만. 모두 비슷하면 None(지어내지 않는다)."""
    for k in ("consensus", "previous", "actual"):
        x, y = _num(a.get(k))[0], _num(b.get(k))[0]
        if x is None or y is None:
            continue
        x, y = abs(x), abs(y)
        if max(x, y) >= min(x, y) * 1.5 + 0.05:
            return (a, b) if x < y else (b, a)
    return None


def split_pair(a, b, memory=None):
    """같은 이름 두 줄 → (전월(전기)비 줄, 전년비 줄) 또는 None. memory 가 바로 앞 회차(fresh)면 연속성으로,
    연속성이 둘 다 맞으면(가를 수 없음) 크기로, 둘 다 안 맞으면 None."""
    m = memory or {}
    if m.get("fresh") and m.get("short") is not None and m.get("long") is not None:
        r = _by_memory(a, b, m)
        if r == "none":
            return None
        if r:
            return r
    return _by_size(a, b)


def pick_row(rows, country, name, how, memory=None):
    """하루 묶음에서 그 지표 줄을 고른다. 고를 수 없으면 None(지어내지 않는다).
    memory = memory_for() — {"short": 지난 전월(전기)비 발표값, "long": 지난 전년비 발표값, "fresh": 둘 다 바로 앞 회차인지}.
    한 줄만 온 날의 판별(_single_is)과 두 줄 가르기(split_pair)에 쓴다."""
    cand = [r for r in rows if r.get("country") == country and str(r.get("eventName", "")).strip().lower() == name]
    if how == "level":
        cand = [r for r in cand if _num(r.get("actual") or r.get("previous"))[1] != "%"]
        return cand[0] if len(cand) == 1 else None
    if how is None:
        return cand[0] if len(cand) == 1 else None
    if len(cand) == 1 and memory:
        return cand[0] if _single_is(cand[0], how, memory) else None
    if len(cand) != 2:     # 전월 · 전년 두 줄이 다 와야 가를 수 있다
        return None
    pair = split_pair(cand[0], cand[1], memory)
    if pair is None:
        return None
    return pair[0] if how == "short" else pair[1]


def fetch_day(q, timeout=15):
    """나스닥 하루 묶음. 실패하면 예외(호출부가 세고 멈춘다)."""
    req = urllib.request.Request(NASDAQ_URL.format(q), headers=_UA)
    with net_count.urlopen(req, timeout=timeout) as r:
        body = json.load(r)
    return ((body or {}).get("data") or {}).get("rows") or []


SILENT_STOP = 2      # 시간초과가 이만큼 이어지면 그 묶음 조회를 멈춘다


def _fetch_days(qs, fetch, pause, st, budget_s=None):
    """조회일 목록을 받는다. 새 날짜부터 · 막힘(403 · 429)이면 그 자리에서 멈추고 나머지 실패는 그 날짜만 건너뛴다
    (건너뛴 날은 st["failedDays"] 에 적는다 — _retry_close 가 다시 묻기 목록에 올린다. 빈 묶음으로 답한 날은 실패가 아니다).
    budget_s 가 있으면 그 초를 넘기는 순간 멈춘다(나스닥이 요청당 2~7초로 느려지는 때가 있다 — 2026-10-30 저녁 실측)."""
    days = {}
    if fetch is fetch_day and net_count.resting(_NASDAQ_HOST):
        st["resting"] = True          # 오래 답이 없어 하루 한 번만 묻는다 — 안 물은 날을 실패로 적지 않는다(다시 묻기 횟수를 까먹지 않게)
        return days
    silent = 0            # 이어진 무응답 수 — 2026-12-17 밤부터 나스닥이 답하지 않아 일일 런이 20번 × 15초를 기다렸다
    t0 = time.monotonic()
    for q in sorted((d for d in qs if d), reverse=True):
        if budget_s is not None and time.monotonic() - t0 > budget_s:
            st["budgetHit"] = True
            break
        try:
            st["requests"] += 1
            days[q] = fetch(q)
            silent = 0
        except Exception as e:
            st["failed"] += 1
            st["error"] = f"{q}: {str(e)[:120]}"
            if getattr(e, "code", None) in (403, 429) or re.search(r"\b(403|429)\b", str(e)):
                st["blocked"] = True
                break
            st.setdefault("failedDays", []).append(q)   # 예외(네트워크 · 5xx)로 못 받은 날 — 다시 묻기 목록 후보
            silent = silent + 1 if "timed out" in str(e) or isinstance(e, TimeoutError) else 0
            if silent >= SILENT_STOP:
                st["silent"] = True                      # 서버가 답하지 않는다 — 나머지 날짜는 다음 런에 묻는다
                break
            continue
        if pause:
            time.sleep(pause)
    return days


def _settled(row, now):
    """확정된 발표값이고 마지막 조회가 55분 안인가."""
    from check_releases import act_confirmed
    if not act_confirmed(row):
        return False
    try:
        return now - datetime.fromisoformat(str(row.get("consAt"))) < timedelta(minutes=55)
    except (TypeError, ValueError):
        return False


def apply_consensus(events, prev_events=None, full=False, now=None, fetch=fetch_day, pause=0.4, days_out=None, hist=None):
    """일정 행에 fore(컨센서스) · act(발표값) · prev(직전)를 나스닥 값으로 채운다.

    full=True(일일 런)면 지난 62일 ~ 앞으로 10일을 다시 받고, 아니면 최근 6시간 안에 발표된 회차만 받는다.
    이번에 안 받은 회차는 직전 data.json 의 같은 (iso, 이름) 행에서 나스닥 값을 잇는다.
    hist = 직전 consensusHistory.series — 같은 이름이 한 줄만 온 날의 판별(memory_for)에 쓴다.
    반환: 진단 dict (요청 수 · 실패 · 채운 행 수).
    """
    from check_releases import act_confirmed
    now = now or datetime.now(KST)
    # 두 줄 가르기의 기억 — 직전 기록을 다시 가른 사본(기록 자체는 update_history 가 고친다)
    hist = {k: [dict(x) for x in v] for k, v in (hist or {}).items() if isinstance(v, list)}
    relabel(hist)
    carry = {(e.get("iso"), e.get("name")): e for e in prev_events or [] if e.get("consSrc") or e.get("actSrc") == FRED_ACT_SRC}
    lo, hi = now - timedelta(days=_FULL_BACK), now + timedelta(days=_FULL_AHEAD)
    want = {}
    for ev in events:
        if ev.get("name") not in CONSENSUS_MAP:
            continue
        k = _release_kst(ev)
        if k is None:
            continue
        due = lo <= k <= hi if full else (now - timedelta(hours=_RECENT_H)) <= k <= now + timedelta(minutes=10)
        old = carry.get((ev.get("iso"), ev.get("name"))) or {}
        if not full and old.get("actSrc") == SOURCE and old.get("act") and k <= now <= k + timedelta(hours=24) and not act_confirmed(old):
            due = True       # 첫 값만 받았거나 늦게 고쳐진 회차 — 창(6시간)을 넘겨도 확인될 때까지 묻는다
        if due and not full and old.get("actSrc") == SOURCE and old.get("act") and _settled(old, now):
            due = False      # 같은 값을 이어 받아 확정된 회차 — 한 시간에 한 번만 다시 묻는다(그사이는 이어받기, 고쳐지면 정정 알림).
            # 다른 자료원(국가데이터처 보도자료 빠른 채움)으로 채운 회차는 계속 묻는다 — 나스닥 값 · 컨센서스로 바꿔 끼워야 한다
        if due:
            want.setdefault(query_date(ev), []).append(ev)
    st = {"requests": 0, "failed": 0, "filled": 0, "carried": 0, "full": bool(full)}
    # 새 날짜부터 받는다 — 앞으로의 컨센서스가 가장 쓸모 있다.
    days = _fetch_days(want, fetch, pause, st)
    if days_out is not None:
        days_out.update(days)
    stamp = now.isoformat(timespec="minutes")
    for ev in events:
        mp = CONSENSUS_MAP.get(ev.get("name"))
        if not mp:
            continue
        country, name, how, fmt = mp
        q = query_date(ev)
        row = pick_row(days[q], country, name, how, memory_for(hist or {}, CONSENSUS_MAP, ev.get("name"), q)) if q in days else None
        if row is None:
            old = carry.get((ev.get("iso"), ev.get("name")))
            if old:
                for f in ("fore", "act", "prev"):
                    if old.get(f) and (f == "fore" or old.get("actSrc")):
                        ev[f] = old[f]
                ev["consSrc"] = old.get("consSrc")
                if old.get("actSrc"):
                    ev["actSrc"] = old["actSrc"]
                    if old.get("actN"):
                        ev["actN"] = old["actN"]
                ev["consAt"] = old.get("consAt")
                st["carried"] += 1
            continue
        a, cons, p = (_num(row.get(k)) for k in ("actual", "consensus", "previous"))
        if cons[0] is not None:
            ev["fore"] = _fmt(cons[0], cons[1], fmt)
        if a[0] is not None:
            ev["act"] = _fmt(a[0], a[1], fmt)
            ev["actSrc"] = SOURCE
            if p[0] is not None:
                ev["prev"] = _fmt(p[0], p[1], fmt)
        elif p[0] is not None and not ev.get("prev"):
            ev["prev"] = _fmt(p[0], p[1], fmt)
        old = carry.get((ev.get("iso"), ev.get("name"))) or {}
        if a[0] is not None:               # 같은 값을 이어 받은 횟수 — 바뀌면 다시 1(check_releases.act_confirmed 가 읽는다)
            same = old.get("actSrc") == SOURCE and old.get("act") == ev["act"]
            ev["actN"] = min(int(old.get("actN") or 1) + 1, 9) if same else 1
        if not ev.get("fore") and old.get("fore"):
            ev["fore"] = old["fore"]       # 나스닥이 이번엔 컨센서스 칸을 비워 보냈다 — 지난번 값을 잇는다
        ev["consSrc"] = SOURCE
        ev["consAt"] = stamp
        st["filled"] += 1
    return st


# ── 컨센서스 예비 출처 ────────────────────────────────────────────────
# 나스닥이 2026-12-17 밤부터 답하지 않아 일정의 컨센서스 칸이 모두 비었다. 포렉스팩토리가 달력 화면에서 내려받기로 내주는
# 주간 묶음(이번 주 것만 · 발표값 없음 · 한국 없음)으로 빈 칸만 채운다. 정의가 다른 것은 넣지 않는다 — PCE 는 근원만 있고,
# ECB 는 예금금리가 아니라 주요재융자금리, BOJ 는 「<0.75%」처럼 부등호로 온다.
FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
FF_SOURCE = "포렉스팩토리 주간 일정"
FF_MAP = {                                   # 일정 이름 → (나라, 제목들(소문자), 표기)
    "미국 CPI (전월비)":                ("USD", ("cpi m/m",), "pct1"),
    "미국 CPI (전년비)":                ("USD", ("cpi y/y",), "pct1"),
    "미국 PPI":                        ("USD", ("ppi m/m",), "pct1"),
    "미국 소매판매":                    ("USD", ("retail sales m/m",), "pct1"),
    "미국 GDP":                        ("USD", ("advance gdp q/q", "prelim gdp q/q", "final gdp q/q"), "pct1"),
    "미국 비농업고용(NFP)":             ("USD", ("non-farm employment change",), "kd"),
    "미국 FOMC 회의":                  ("USD", ("federal funds rate",), "pct2"),
    "미국 산업생산":                    ("USD", ("industrial production m/m",), "pct1"),
    "미국 주택착공 (Housing Starts)":    ("USD", ("housing starts",), "raw1k"),
}


def fetch_week(timeout=15):
    """이번 주 묶음 [{title, country, date, impact, forecast, previous}, …]. 실패하면 예외."""
    req = urllib.request.Request(FF_URL, headers=_UA)
    with net_count.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _ff_row(week, ev, at):
    """그 발표의 줄 — 나라 · 제목이 같고 시각이 두 시간 안인 줄이 하나일 때만(둘이면 고르지 않는다)."""
    cc, titles, _ = FF_MAP[ev["name"]]
    hit = []
    for r in week if isinstance(week, list) else []:
        try:
            if (r["country"] == cc and str(r["title"]).strip().lower() in titles
                    and abs(datetime.fromisoformat(r["date"]) - at) <= timedelta(hours=2)):
                hit.append(r)
        except (KeyError, TypeError, ValueError):
            continue
    return hit[0] if len(hit) == 1 else None


def fill_forecasts(events, prev_events=None, full=False, now=None, fetch=fetch_week):
    """빈 컨센서스 칸을 이번 주 묶음으로 채운다(제자리 수정) → 진단. 나스닥 값이 있는 칸은 건드리지 않는다.
    일일 런만 묻고(하루 세 번), 앞으로 7일 안에 빈 칸이 있을 때만 묻는다. 묶음은 주가 바뀌면 지난 줄이 사라지므로
    한 번 채운 값은 직전 자료에서 잇는다."""
    now = now or datetime.now(KST)
    carry = {(e.get("iso"), e.get("name")): e for e in prev_events or [] if e.get("foreSrc") == FF_SOURCE and e.get("fore")}
    st, want = {"filled": 0, "carried": 0}, []
    for ev in events or []:
        if ev.get("name") not in FF_MAP:
            continue
        old = carry.get((ev.get("iso"), ev.get("name")))
        if old and ev.get("fore") in (None, "", old["fore"]):
            ev["fore"], ev["foreSrc"] = old["fore"], FF_SOURCE
            if not ev.get("prev") and old.get("prev"):
                ev["prev"] = old["prev"]
            st["carried"] += 1
        at = _release_kst(ev)
        if at and now < at <= now + timedelta(days=7) and (not ev.get("fore") or ev.get("foreSrc")):
            want.append((ev, at))
    if not full or not want:
        return st
    try:
        week = fetch()
    except Exception as e:                           # noqa: BLE001 — 예비 길이 막혀도 일정은 그대로 나간다
        st["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        return st
    for ev, at in want:
        row = _ff_row(week, ev, at)
        how = FF_MAP[ev["name"]][2]
        val, unit = _num((row or {}).get("forecast"))
        if val is None:
            continue
        ev["fore"], ev["foreSrc"] = _fmt(val, unit, how), FF_SOURCE
        p, pu = _num(row.get("previous"))
        if p is not None and not ev.get("prev"):
            ev["prev"] = _fmt(p, pu, how)
        st["filled"] += 1
    return st


def fill_last_value(events):
    """빈 「직전」 칸 = 같은 일정의 바로 앞 회차 발표값(제자리 수정) → 채운 수. 원천이 준 직전 값이 있으면 그대로 둔다(수정 발표를 담는다).
    바로 앞 회차가 아직 안 나왔거나 값을 모르면 비워 둔다."""
    last, n = {}, 0
    for ev in sorted(events or [], key=lambda e: (e.get("iso") or "", str(e.get("dt") or ""))):
        before, last[ev.get("name")] = last.get(ev.get("name")), ev
        ours = (ev.get("prev") or None) == ev.get("prevFill")      # 빈칸이거나 지난번에 메운 값 그대로 — 그 뒤 원천이 다른 값을 썼으면 그 값이 남는다
        if before is None or not before.get("act") or not ours:
            continue
        ev["prev"] = ev["prevFill"] = before["act"]
        n += 1
    return n


# ── 지난 회차 기록(P2) ─────────────────────────────────────────────────────────
# 지표마다 최근 1년 「발표값 · 컨센서스 · 직전」을 모아 「평소 어긋나는 폭」(컨센서스 대비 차이의 절댓값 평균)을 낸다.
# 같은 0.2%p 라도 미국 CPI(평소 0.07%p)에선 매우 큰 차이고 미국 GDP(평소 0.5%p)에선 보통이다(2026-10-30 실측).
# 기록은 data.json economicCalendar.consensusHistory 에 둔다. 처음엔 비어 있으므로 일일 런마다 하루 묶음을
# _BACKFILL_PER_RUN 개씩 거꾸로 훑어 1년을 채우고(scannedTo = 거기까지 훑은 가장 오랜 조회일), 그 뒤로는
# 일정 행을 채우며 받은 묶음에서 새 회차를 거둔다.
_HIST_DAYS = 400          # 이만큼 지난 회차까지 둔다(1년 + 여유)
_STATS_DAYS = 370         # 평소 폭은 최근 1년으로 잰다
_BACKFILL_PER_RUN = 120   # 일일 런 한 번에 거꾸로 훑는 날 수(3번이면 1년)
_BACKFILL_BUDGET_S = 300  # 거꾸로 훑기는 런마다 이 초 안에서만 — 느린 날 일일 런이 늘어지지 않게
_UNIT = {"pct1": "%", "pct2": "%", "kd": "K", "raw1k": "", "bn": "B"}
# 다시 묻기 목록(retry = {조회일: 물은 횟수}) — 거꾸로 채우기 표식(scannedTo)은 예외로 실패한 날도 지나가므로, 그 날을 여기
# 적어 두었다가 다음 일일 런에서 다시 묻는다(2026-12 감사: 미국 CPI 4월분 2026-05-13 이 공식값 기록에서 빠져 있었다).
# 받은 날 · 상한에 닿은 날은 _RETRY_MAX 로 두고 더 묻지 않는다(목록에 남겨야 짝 기록과의 차이로 다시 올라오지 않는다).
_RETRY_MAX = 3            # 한 조회일을 묻는 상한(처음 실패 포함) — 영구 실패 날짜가 매일 예산을 먹지 않게
_RETRY_PER_RUN = 30       # 일일 런 한 번에 다시 묻는 날 수
_RETRY_BUDGET_S = 60


def _retry_book(prev, floor):
    """직전 기록의 다시 묻기 목록 — 1년 창 밖은 버린다."""
    r = prev.get("retry")
    if not isinstance(r, dict):
        return {}
    return {q: min(int(n), _RETRY_MAX) for q, n in r.items()
            if isinstance(q, str) and q >= floor and isinstance(n, (int, float)) and n >= 0}


def _peer_seed(book, series, table, peer, peer_table, floor, scanned_to, today, st):
    """짝 기록(공식값 ↔ 지난 회차)에는 있는데 이 기록에 없는 조회일을 목록에 올린다 — 이 고침 전에 이미 생긴 구멍을 메운다.
    거꾸로 채우기가 아직 닿지 않은 날(scannedTo 앞쪽)은 그 채우기가 묻는다."""
    if not isinstance(peer, dict) or not scanned_to:
        return
    inv = {}
    for k, v in peer_table.items():
        inv.setdefault(v[:3], []).append(k)
    gap = set()
    for name, v in table.items():
        own = {x.get("q") for x in series.get(name) or []}
        for pk in inv.get(v[:3], []):
            for x in peer.get(pk) or []:
                q = x.get("q") if isinstance(x, dict) else None
                if (isinstance(q, str) and x.get("a") is not None and max(floor, scanned_to) <= q <= today
                        and q not in own):
                    gap.add(q)
    st["peerGap"] = len(gap)
    for q in gap:
        book.setdefault(q, 0)


def _retry_run(book, got, fetch, pause, st, full):
    """일일 런이면 목록에서 아직 못 받은 날을 새 날부터 다시 묻는다(이번 런에 이미 받았거나 방금 실패한 날은 빼고)."""
    if not full or st.get("blocked") or st.get("silent"):
        return
    failed_now = set(st.get("failedDays") or [])
    due = sorted((q for q, n in book.items() if n < _RETRY_MAX and q not in got and q not in failed_now),
                 reverse=True)[:_RETRY_PER_RUN]
    if not due:
        return
    before = len(st.get("failedDays") or [])
    res = _fetch_days(due, fetch, pause, st, budget_s=_RETRY_BUDGET_S)
    if st.pop("budgetHit", None):
        st["retryBudgetHit"] = True        # 거꾸로 채우기 표식 계산(budgetHit)과 섞이지 않게 따로 적는다
    got.update(res)
    st["retried"] += len(res) + len(st.get("failedDays") or []) - before
    st["refilled"] += len(res)


def _retry_close(book, got, st, scanned_to, floor):
    """런 끝 — 받은 날은 끝(_RETRY_MAX), 또 실패한 날은 횟수 + 1, 표식이 지나간 새 실패는 목록에 올린다. 창 밖은 버린다."""
    for q in list(book):
        if q < floor:
            del book[q]
        elif q in got:
            book[q] = _RETRY_MAX
    for q in st.pop("failedDays", None) or []:
        if q < floor:
            continue
        if q in book:
            if book[q] < _RETRY_MAX:
                book[q] += 1
                if book[q] >= _RETRY_MAX:
                    st["gaveUp"] += 1
        elif scanned_to and q >= scanned_to:
            book[q] = 1
    st["retryPending"] = sum(1 for n in book.values() if n < _RETRY_MAX)
    return dict(sorted(book.items()))


def _val(n, how):
    """나스닥 (값, 단위) → 기록용 숫자. 표기 규칙(_fmt)과 같은 배율."""
    v, unit = n
    if v is None:
        return None
    if how in ("kd", "raw1k") and unit == "M":
        v *= 1000
    return round(v, 4)


def _pairs(table):
    """(나라, 이름) → {"short": 열쇠, "long": 열쇠} — 같은 이름 두 줄을 나눠 받는 짝."""
    out = {}
    for k, (country, nm, how, _fmt) in table.items():
        if how in ("short", "long"):
            out.setdefault((country, nm), {})[how] = k
    return out


def _last(lst, q):
    """기록에서 조회일 q 보다 앞선 가장 늦은 회차."""
    best = None
    for x in lst or []:
        if x.get("a") is not None and str(x.get("q", "")) < q and (best is None or x["q"] > best["q"]):
            best = x
    return best


def _last_a(lst, q):
    """기록에서 조회일 q 보다 앞선 가장 늦은 발표값."""
    best = _last(lst, q)
    return best["a"] if best else None


def memory_for(series, table, key, q):
    """그 열쇠의 판별용 기억 — 짝(전월 · 전년)의 조회일 q 앞 발표값 + fresh(둘 다 바로 앞 회차 — 월간 45일 · 분기 100일 안).
    한 줄만 온 날의 판별(_single_is)은 오래된 기억도 쓰고, 두 줄 가르기(split_pair)는 fresh 일 때만 연속성을 본다."""
    country, nm, how, _fmt = table[key]
    if how not in ("short", "long"):
        return None
    pair = _pairs(table).get((country, nm)) or {}
    last = {h: _last(series.get(k), q) for h, k in pair.items()}
    mem = {h: (x["a"] if x else None) for h, x in last.items()}
    gaps = [_gap(x["q"], q) for x in last.values() if x]
    mem["fresh"] = (len(gaps) == 2 and len(last) == 2 and all(g is not None and 0 < g <= _link_days(nm) for g in gaps))
    return mem


def _as_row(rec):
    """기록 한 회차({q, a, c, p}) → 나스닥 줄 모양(가르기 함수가 읽는 꼴)."""
    s = lambda v: "" if v is None else repr(float(v))
    return {"actual": s(rec.get("a")), "consensus": s(rec.get("c")), "previous": s(rec.get("p"))}


def relabel(series, table=None):
    """저장된 짝 기록(같은 이름 두 줄)을 다시 가른다 — 예전 크기 규칙으로 뒤바뀐 회차를 다음 런이 바로잡는다.

    1) 두 기록이 다 있는 회차를 오름차순으로 사슬로 잇는다: 바로 앞 회차(fresh)와 연속성(_by_memory)이 한쪽으로
       뚜렷하면 같은 사슬, 아니면 새 사슬. 사슬 안에서는 각 회차의 두 줄이 어느 갈래(A · B)를 잇는지가 정해진다.
    2) 사슬마다 어느 갈래가 전월(전기)비인지 회차별 크기 판정(_by_size)의 다수결로 정한다(같은 줄을 두 조회일에
       받은 회차는 한 번만 센다). 동수면 그 사슬은 건드리지 않는다.
    한 회차의 크기 판정은 틀릴 수 있어도 사슬 전체의 다수결은 맞는다 — 2026-12 실측: 한국 광공업생산 2026-03~11 사슬
    8:2(예전 이름표는 6:6 으로 반반이었다), 한국 GDP 사슬 7:0(2025-12-03 한 회차만 뒤바뀌어 있었다).
    반환 = 바꾼 회차 수. series 를 그 자리에서 고친다(같은 자료로 두 번 돌려도 그대로)."""
    table = table or CONSENSUS_MAP
    fixed = 0
    for (country, nm), pk in _pairs(table).items():
        sk, lk = pk.get("short"), pk.get("long")
        if not sk or not lk:
            continue
        S = {x["q"]: x for x in series.get(sk) or [] if x.get("q") and x.get("a") is not None}
        L = {x["q"]: x for x in series.get(lk) or [] if x.get("q") and x.get("a") is not None}
        for ch in _chains(S, L, nm):
            vote, seen = 0, None
            for _q, ra, rb in ch:
                key = tuple(r.get(f) for r in (ra, rb) for f in ("a", "c", "p"))
                if key == seen:
                    continue                  # 같은 줄을 이틀 조회일에 받은 회차(09-29 · 09-30)는 한 번만 센다
                seen = key
                xa, xb = _as_row(ra), _as_row(rb)
                s = _by_size(xa, xb)
                if s is not None:
                    vote += 1 if s[0] is xa else -1
            if vote == 0:
                continue
            for q, ra, rb in ch:
                want_s, want_l = (ra, rb) if vote > 0 else (rb, ra)
                if want_s is S[q]:
                    continue
                vs, vl = dict(want_s), dict(want_l)
                S[q].clear()
                S[q].update(vs)
                L[q].clear()
                L[q].update(vl)
                fixed += 1
    return fixed


def _chains(S, L, nm):
    """두 기록이 다 있는 회차를 사슬로 잇는다 → [[(q, 갈래 A 기록, 갈래 B 기록), …], …]. 첫 회차는 지금 이름표대로
    (A = 전월비 기록), 다음 회차는 바로 앞 회차와 연속성이 뚜렷한 쪽으로 A · B 를 맞춘다. 못 이으면 새 사슬."""
    chains, cur = [], []
    for q in sorted(set(S) & set(L)):
        x, y = S[q], L[q]
        if cur:
            pq, pa, pb = cur[-1]
            g = _gap(pq, q)
            rx, ry = _as_row(x), _as_row(y)
            r = (_by_memory(rx, ry, {"short": pa["a"], "long": pb["a"]})
                 if g is not None and 0 < g <= _link_days(nm) else None)
            if isinstance(r, tuple):
                cur.append((q, x, y) if r[0] is rx else (q, y, x))
                continue
            chains.append(cur)
        cur = [(q, x, y)]
    if cur:
        chains.append(cur)
    return chains


def harvest(days, series, table=None):
    """하루 묶음들에서 짝 지표의 발표된 회차를 series[이름] 에 넣는다(조회일 q 가 같으면 새 값으로 바꾼다).
    조회일 오름차순으로 넣는다 — 한 줄만 온 날의 판별(memory)이 그 앞 회차 값을 본다."""
    table = table or CONSENSUS_MAP
    added = 0
    for q in sorted(days):
        rows = days[q]
        for name, (country, nm, how, fmt) in table.items():
            r = pick_row(rows, country, nm, how, memory_for(series, table, name, q))
            if r is None:
                continue
            a = _val(_num(r.get("actual")), fmt)
            if a is None:
                continue                      # 아직 발표 전
            item = {"q": q, "a": a, "c": _val(_num(r.get("consensus")), fmt), "p": _val(_num(r.get("previous")), fmt)}
            lst = series.setdefault(name, [])
            old = next((x for x in lst if x.get("q") == q), None)
            if old is None:
                lst.append(item)
                added += 1
            else:
                old.update(item)
    return added


def history_stats(series, today, table=None):
    """지표별 최근 1년 통계 — n(컨센서스 있는 회차) · meanAbs(평소 어긋나는 폭) · 높음/같음/낮음 횟수 · 단위."""
    table = table or CONSENSUS_MAP
    lo = (today - timedelta(days=_STATS_DAYS)).isoformat()
    out = {}
    for name, lst in series.items():
        both = [x for x in lst if x.get("q", "") >= lo and x.get("a") is not None and x.get("c") is not None]
        if not both:
            continue
        d = [round(x["a"] - x["c"], 4) for x in both]
        out[name] = {"n": len(d), "meanAbs": round(sum(abs(v) for v in d) / len(d), 4),
                     "above": sum(1 for v in d if v > 1e-9), "same": sum(1 for v in d if abs(v) <= 1e-9),
                     "below": sum(1 for v in d if v < -1e-9), "unit": _UNIT.get(table[name][3], "")}
    return out


def update_history(prev_hist, days, full=False, now=None, fetch=fetch_day, pause=0.4, peer=None):
    """직전 기록 + 이번 런이 받은 묶음 (+ 일일 런이면 다시 묻기 · 거꾸로 훑기) → (새 기록, 진단).
    peer = 공식값 기록(officialHistory.series) — 거기만 있는 조회일을 다시 묻기 목록에 올린다."""
    now = now or datetime.now(KST)
    today = now.date()
    prev_hist = prev_hist if isinstance(prev_hist, dict) else {}
    series = {k: [dict(x) for x in v] for k, v in (prev_hist.get("series") or {}).items()
              if k in CONSENSUS_MAP and isinstance(v, list)}
    st = {"requests": 0, "failed": 0, "added": 0, "retried": 0, "refilled": 0, "gaveUp": 0}
    st["relabeled"] = relabel(series)          # 예전 크기 규칙으로 뒤바뀐 회차를 먼저 바로잡아 기억(memory)이 맞게
    floor = (today - timedelta(days=_HIST_DAYS)).isoformat()
    scanned_to = prev_hist.get("scannedTo")
    book = _retry_book(prev_hist, floor)
    _peer_seed(book, series, CONSENSUS_MAP, peer, OFFICIAL_MAP, floor, scanned_to, today.isoformat(), st)
    days = dict(days)
    _retry_run(book, days, fetch, pause, st, full)
    st["added"] += harvest(days, series)
    if full and not st.get("blocked") and not st.get("silent") and (not scanned_to or scanned_to > floor):
        start = date_from(scanned_to) - timedelta(days=1) if scanned_to else today
        qs = []
        d = start
        while len(qs) < _BACKFILL_PER_RUN and d.isoformat() >= floor:
            if d.isoformat() not in days:
                qs.append(d.isoformat())
            d -= timedelta(days=1)
        got = _fetch_days(qs, fetch, pause, st, budget_s=_BACKFILL_BUDGET_S)
        st["added"] += harvest(got, series)
        if got:
            # 막혀서 중간에 멈췄으면 실제로 받은 가장 오랜 날까지만 훑은 것으로 친다(빈 구멍이 남지 않게)
            scanned_to = min(got) if (st.get("blocked") or st.get("silent") or st.get("budgetHit")) else min(qs)
        days.update(got)
    st["relabeled"] += relabel(series)
    for k in series:
        series[k] = sorted((x for x in series[k] if x.get("q", "") >= floor), key=lambda x: x["q"])
    hist = {"series": series, "stats": history_stats(series, today), "scannedTo": scanned_to,
            "retry": _retry_close(book, days, st, scanned_to, floor),
            "source": SOURCE, "updatedAt": now.isoformat(timespec="minutes")}
    st["scannedTo"] = scanned_to
    st["series"] = sum(1 for v in series.values() if v)
    return hist, st


def date_from(iso):
    y, m, d = (int(x) for x in str(iso)[:10].split("-"))
    return datetime(y, m, d).date()


# ── 공식 발표값 기록(읽는 값 개편, 기획서 3qh6Z7rw) ────────────────────────────
# 화면 카드의 큰 숫자(전월비 · 전년비 · 증감)를 발표 기관 값으로 쓰려고, 일정 행과 따로 지표별 발표 회차를 모은다.
# 일정에 없는 발표일(유로 GDP · 한국 광공업생산 등)도 받도록 일일 런마다 최근 _RECENT_SCAN 일을 다시 훑고,
# 처음엔 1년을 거꾸로 채운다(consensusHistory 와 같은 방식). 열쇠 = read_values.RULES 의 off 이름.
OFFICIAL_MAP = {
    "kr_cpi_yoy": ("South Korea", "cpi", "long", "pct1"), "kr_cpi_mom": ("South Korea", "cpi", "short", "pct1"),
    "kr_ppi_yoy": ("South Korea", "ppi", "long", "pct1"), "kr_ppi_mom": ("South Korea", "ppi", "short", "pct1"),
    "kr_ip_yoy": ("South Korea", "industrial production", "long", "pct1"),
    "kr_ip_mom": ("South Korea", "industrial production", "short", "pct1"),
    "kr_retail_mom": ("South Korea", "retail sales", None, "pct1"),
    "kr_gdp_yoy": ("South Korea", "gdp", "long", "pct1"), "kr_gdp_qoq": ("South Korea", "gdp", "short", "pct1"),
    "kr_exports_yoy": ("South Korea", "exports", None, "pct1"),
    "kr_ca": ("South Korea", "current account", None, "bn"),
    "kr_rate": ("South Korea", "interest rate decision", None, "pct2"),
    "us_cpi_mom": ("United States", "cpi", "short", "pct1"), "us_cpi_yoy": ("United States", "cpi", "long", "pct1"),
    "us_core_cpi_mom": ("United States", "core cpi", "short", "pct1"),
    "us_core_cpi_yoy": ("United States", "core cpi", "long", "pct1"),
    "us_pce_mom": ("United States", "pce price index", "short", "pct1"),
    "us_pce_yoy": ("United States", "pce price index", "long", "pct1"),
    "us_core_pce_mom": ("United States", "core pce price index", "short", "pct1"),
    "us_core_pce_yoy": ("United States", "core pce price index", "long", "pct1"),
    "us_ppi_mom": ("United States", "ppi", "short", "pct1"), "us_ppi_yoy": ("United States", "ppi", "long", "pct1"),
    "us_retail_mom": ("United States", "retail sales", "short", "pct1"),
    "us_retail_yoy": ("United States", "retail sales", "long", "pct1"),
    "us_ip_mom": ("United States", "industrial production", "short", "pct1"),
    "us_ip_yoy": ("United States", "industrial production", "long", "pct1"),
    "us_nfp": ("United States", "nonfarm payrolls", None, "kd"),
    "us_unemp": ("United States", "unemployment rate", None, "pct1"),
    "us_gdp": ("United States", "gdp", None, "pct1"),
    "us_fed": ("United States", "fed interest rate decision", None, "pct2"),
    "eu_cpi_yoy": ("Euro Zone", "cpi", "long", "pct1"), "eu_cpi_mom": ("Euro Zone", "cpi", "short", "pct1"),
    "eu_gdp_yoy": ("Euro Zone", "gdp", "long", "pct1"), "eu_gdp_qoq": ("Euro Zone", "gdp", "short", "pct1"),
    "eu_unemp": ("Euro Zone", "unemployment rate", None, "pct1"),
    "de_hicp_yoy": ("Germany", "german hicp", "long", "pct1"), "de_hicp_mom": ("Germany", "german hicp", "short", "pct1"),
    "de_gdp_yoy": ("Germany", "german gdp", "long", "pct1"), "de_gdp_qoq": ("Germany", "german gdp", "short", "pct1"),
    "uk_cpi_yoy": ("United Kingdom", "cpi", "long", "pct1"), "uk_cpi_mom": ("United Kingdom", "cpi", "short", "pct1"),
    "uk_unemp": ("United Kingdom", "unemployment rate", None, "pct1"),
    "jp_cpi_yoy": ("Japan", "national cpi", "long", "pct1"), "jp_cpi_mom": ("Japan", "national cpi", "short", "pct1"),
    "jp_unemp": ("Japan", "unemployment rate", None, "pct1"),
    "jp_boj": ("Japan", "boj interest rate decision", None, "pct2"),
    "cn_cpi_yoy": ("China", "cpi", "long", "pct1"), "cn_cpi_mom": ("China", "cpi", "short", "pct1"),
    "cn_gdp_yoy": ("China", "gdp", "long", "pct1"), "cn_gdp_qoq": ("China", "gdp", "short", "pct1"),
}
_RECENT_SCAN = 10         # 일일 런마다 다시 훑는 최근 날 수 — 일정에 없는 발표일을 놓치지 않게
_BACKFILL_HOURLY = 20     # 1년을 다 채우기 전엔 매시 풀 런도 이만큼 거꾸로 훑는다(60초 예산 — 다 채우면 0건)
_BACKFILL_HOURLY_S = 60


def update_official(prev_off, days, full=False, now=None, fetch=fetch_day, pause=0.4, peer=None):
    """직전 공식값 기록 + 이번 런이 받은 묶음 (+ 일일 런: 최근 10일 다시 훑기 · 다시 묻기 · 1년 거꾸로 채우기)
    → (새 기록, 진단). peer = 지난 회차 기록(consensusHistory.series) — 거기만 있는 조회일을 다시 묻기 목록에 올린다."""
    now = now or datetime.now(KST)
    today = now.date()
    prev_off = prev_off if isinstance(prev_off, dict) else {}
    series = {k: [dict(x) for x in v] for k, v in (prev_off.get("series") or {}).items()
              if k in OFFICIAL_MAP and isinstance(v, list)}
    st = {"requests": 0, "failed": 0, "added": 0, "retried": 0, "refilled": 0, "gaveUp": 0}
    st["relabeled"] = relabel(series, OFFICIAL_MAP)   # 예전 크기 규칙으로 뒤바뀐 회차(유로 GDP 12-08 · 한국 광공업생산)
    got = dict(days)
    floor = (today - timedelta(days=_HIST_DAYS)).isoformat()
    scanned_to = prev_off.get("scannedTo")
    book = _retry_book(prev_off, floor)
    _peer_seed(book, series, OFFICIAL_MAP, peer, CONSENSUS_MAP, floor, scanned_to, today.isoformat(), st)
    if full:
        recent = [(today - timedelta(days=i)).isoformat() for i in range(_RECENT_SCAN + 1)]
        got.update(_fetch_days([q for q in recent if q not in got], fetch, pause, st))
    _retry_run(book, got, fetch, pause, st, full)
    if not st.get("blocked") and not st.get("silent") and (not scanned_to or scanned_to > floor):
        # 1년 채우기 — 일일 런은 120일(300초), 매시 풀 런은 20일(60초). 다 채우면 이 가지는 돌지 않는다
        per, budget = (_BACKFILL_PER_RUN, _BACKFILL_BUDGET_S) if full else (_BACKFILL_HOURLY, _BACKFILL_HOURLY_S)
        start = date_from(scanned_to) - timedelta(days=1) if scanned_to else today
        qs, d = [], start
        while len(qs) < per and d.isoformat() >= floor:
            if d.isoformat() not in got:
                qs.append(d.isoformat())
            d -= timedelta(days=1)
        if qs:
            back = _fetch_days(qs, fetch, pause, st, budget_s=budget)
            got.update(back)
            if back:
                scanned_to = min(back) if (st.get("blocked") or st.get("silent") or st.get("budgetHit")) else min(qs)
    st["added"] += harvest(got, series, OFFICIAL_MAP)
    st["relabeled"] += relabel(series, OFFICIAL_MAP)
    for k in series:
        series[k] = sorted((x for x in series[k] if x.get("q", "") >= floor), key=lambda x: x["q"])
    off = {"series": series, "stats": history_stats(series, today, OFFICIAL_MAP), "scannedTo": scanned_to,
           "retry": _retry_close(book, got, st, scanned_to, floor),
           "source": SOURCE, "updatedAt": now.isoformat(timespec="minutes")}
    st["scannedTo"] = scanned_to
    st["series"] = sum(1 for v in series.values() if v)
    return off, st
