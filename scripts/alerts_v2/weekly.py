"""주간 브리핑(토 09:00) — 3안 무광 3D 요일 블록 + 카톡 글(2026-12-12 기획 판 2 「ecom 주간 브리핑 개편 기획」 권고안).

그림(cards.weekly_card_png, 1600×800 = 일간 넓은 그림과 같은 2:1):
  맨 위 「주간 12/7(월)~12/11(금)」 — 휴장이 낀 시장은 오른쪽에 「미국 4거래일」
  두 줄(코스피 · S&P 500) = 주간 등락 큰 숫자 + 요일 블록 다섯(높이 = 그날 등락 크기, 두 줄 같은 눈금, 0.0 은 회색, 휴장은 「휴장」)
  맨 아래 「외국인 −5.78조 · 6일째 순매도」(수급이 없으면 「외국인 집계 중」)
카톡 글(카톡은 그림 → 행 → 제목 → 설명 순으로 놓는다):
  행 = 다음 주 ★★ 이상 일정 ≤4(★★★ 먼저 넣고 남는 자리는 날짜순, 보이는 차례는 날짜순 — 이름 「12/15화」 · 값 「22:30 미국 PPI」).
       다음 주 일정이 없으면 숫자 넷(나스닥 · 원달러 주간, 기관 · 개인 주간 합). 「일정 없음」이라고 쓰지 않는다.
  제목(굵은 줄) = 이번 주 가장 큰 사건 + 날짜(서킷 → 사이드카 → 경보 → 발표 결과 경보). 같은 사건이 여러 날이면 묶음
       (「코스피 사이드카 3번, 11/23~25」). 경보가 없으면 주의 첫 건, 그것도 없으면 다음 주 ★★★ 첫 건.
  설명(회색 줄) = 정정(이번 주 나간 발표 알림 값이 지금 일정 칸과 다를 때, W3) → 이번 주 둘째 사건 → 휴장.
  건수 · AI 문장은 쓰지 않는다(W4 — 「알림 113건」은 원장의 경보 · 주의 · 안내를 다 센 것이라 폰 알림 17건의 6.6배였다).
주간 등락은 날짜 기준(W2) — 지난주 마지막 거래일 종가 → 이번 주 마지막 거래일 종가. 종전엔 마지막 종가 6개의 처음과 끝이라
휴장이 낀 주(11/28 S&P 500)는 지난주 목요일을 기준으로 +1.70%(실제 +5.60%)를 보냈다.
원장 title · lines(받은 알림 「시황」)은 숫자 사실만 — 「12/12(토) 주간 · 코스피 −3.4% · S&P 500 −3.2%」.
"""
from __future__ import annotations

import datetime as dt
import re

from . import board, cards, compose
from .context import KST

import market_dates                                # noqa: E402  (briefing 이 scripts/ 를 sys.path 에 올린 뒤 불린다)
import nyse_calendar                               # noqa: E402
import send_kakao_digest as k                      # noqa: E402

WD = "월화수목금토일"
ROWS_MAX = 4                                       # 카톡 행(다음 주 일정)
NEXT_STARS = 2
MARKETS = (("kospi", "코스피", "KR"), ("sp500", "S&P 500", "US"))
TITLE_W, DESC_W = board.TITLE_W, board.DESC_W


def _md(d) -> str:
    return f"{d.month}/{d.day}"


def _sg(v: float, nd: int = 2, unit: str = "%") -> str:
    """부호 붙인 숫자 — 반올림해 0 이면 부호 없이(「0.0」 · 「+0.0」 금지)."""
    if round(v, nd) == 0:
        return f"{0:.{nd}f}{unit}"
    return f"{'+' if v > 0 else compose.MINUS}{abs(v):,.{nd}f}{unit}"


def _minus(s: str) -> str:
    return re.sub(r"(?<![\w.])-(?=\d)", compose.MINUS, str(s or ""))


# ---------- 날짜 ----------
def week_span(now: dt.datetime) -> tuple[dt.date, dt.date]:
    """보내는 날 기준 지난 금요일까지의 한 주(월~금). 토요일 09:00 이면 이번 주 월~금, 수동 실행(금요일)이면 그 주."""
    d = now.astimezone(KST).date()
    fri = d - dt.timedelta(days=(d.weekday() - 4) % 7)
    return fri - dt.timedelta(days=4), fri


def trading_days(market: str, mon: dt.date, fri: dt.date) -> list[dt.date]:
    """그 시장이 열린 평일 — 한국 = worker.js KR_HOLIDAYS, 미국 = NYSE 휴장일(market_dates 한 곳)."""
    return [mon + dt.timedelta(days=i) for i in range((fri - mon).days + 1)
            if market_dates.is_open_day(market, mon + dt.timedelta(days=i))]


def _day(v) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def week_change(ctx, target: str, mon: dt.date, fri: dt.date) -> dict | None:
    """W2 — 날짜 기준 주간 등락 {chg, close, base, last, days{날짜: 그날 등락%}}. 일봉 끝에 띠 값이 더 새 날이면 붙인다
    (토 09:00 에 S&P 금요일 종가가 일봉에 아직 안 들어왔을 수 있다). 이번 주 값이나 지난주 값이 없으면 None."""
    rows = []
    for r in ctx.series(target, 40):
        d = _day(r.get("date"))
        if d and isinstance(r.get("close"), (int, float)):
            rows.append([d, float(r["close"])])
    s = ctx.strip(target) or {}
    sd = _day(s.get("asOf"))
    if isinstance(s.get("value"), (int, float)) and sd and mon <= sd <= fri:
        if rows and rows[-1][0] == sd:
            rows[-1][1] = float(s["value"])
        elif not rows or rows[-1][0] < sd:
            rows.append([sd, float(s["value"])])
    pre = [r for r in rows if r[0] < mon]
    inw = [r for r in rows if mon <= r[0] <= fri]
    if not pre or not inw or not pre[-1][1]:
        return None
    days, prev = {}, pre[-1][1]
    for d, c in inw:
        days[d] = (c / prev - 1) * 100 if prev else None
        prev = c
    return {"chg": (inw[-1][1] / pre[-1][1] - 1) * 100, "close": inw[-1][1], "base": pre[-1][0], "last": inw[-1][0],
            "days": days}


def week_flows(ctx, mon: dt.date, fri: dt.date) -> dict | None:
    """외국인 · 기관 · 개인 주간 합(확정치, 억) + 외국인 연속 일수. 이번 주 값이 하나도 없으면 None."""
    from .judges_flow_cal import _flow, _streak
    out = {}
    for who in ("foreign", "inst", "retail"):
        rows = [(d, v) for d, _r, v in _flow(ctx, who) if d <= fri]
        wk = [v for d, v in rows if d >= mon]
        out[who] = sum(wk) if wk else None
        if who == "foreign":
            if not wk:
                return None
            vals = [v for _d, v in rows]
            out["streak"] = _streak(vals)
            out["word"] = "순매도" if vals[-1] < 0 else "순매수"
            out["buy"], out["sell"] = sum(v > 0 for v in wk), sum(v < 0 for v in wk)
            out["last"] = max(d for d, _v in rows if d >= mon)
    return out


def _flow_subs(f: dict, last_kr: dt.date | None) -> list[str]:
    """외국인 줄 꼬리 — 폭에 맞는 첫 후보를 그림이 고른다. 이번 주 마지막 거래일 값이 아직 없으면 「12/10까지」."""
    if last_kr and f["last"] < last_kr:
        return [f"{_md(f['last'])}까지"]
    if f["streak"] >= 2:
        return [f"{f['streak']}일째 {f['word']}", f"{f['streak']}일째"]
    first = ("매도", f["sell"]) if f["foreign"] < 0 else ("매수", f["buy"])
    return [f"매수 {f['buy']}일, 매도 {f['sell']}일", f"{first[0]} {first[1]}일"]


def eok(v) -> str:
    return board.eok(v)


# ---------- 그림 재료 ----------
def card_spec(ctx, now: dt.datetime) -> dict:
    mon, fri = week_span(now)
    head = f"주간 {_md(mon)}(월)~{_md(fri)}(금)"
    open_days = {m: trading_days(m, mon, fri) for _t, _n, m in MARKETS}
    short = [(m, len(ds)) for m, ds in open_days.items() if len(ds) < 5]
    ko = {"KR": "한국", "US": "미국"}
    tails = []
    if short:
        tails = [", ".join(f"{ko[m]} {n}거래일" for m, n in short), ", ".join(f"{ko[m]} {n}일" for m, n in short)]
    rows, weeks = [], {}
    for target, name, market in MARKETS:
        wk = week_change(ctx, target, mon, fri)
        weeks[target] = wk
        days = []
        for i in range(5):
            d = mon + dt.timedelta(days=i)
            v = (wk or {}).get("days", {}).get(d)
            if isinstance(v, (int, float)):
                v = round(v, 1)
                days.append({"wd": WD[i], "v": v, "txt": _sg(v, 1, "")})
            else:
                days.append({"wd": WD[i], "v": None, "txt": "휴장" if d not in open_days[market] else "—"})
        if wk:
            rows.append({"name": name, "big": _sg(wk["chg"]), "chg": wk["chg"], "days": days})
        else:
            closed = not open_days[market]
            rows.append({"name": name, "big": "휴장" if closed else "—", "chg": None, "gray": True, "days": days})
    f = week_flows(ctx, mon, fri)
    kr_days = open_days["KR"]
    if f:
        foot = {"label": "외국인", "big": board.eok(f["foreign"]), "chg": f["foreign"],
                "subs": _flow_subs(f, kr_days[-1] if kr_days else None)}
    else:
        foot = {"label": "외국인", "big": "집계 중", "chg": None, "subs": []}
    return {"head": head, "tails": tails, "rows": rows, "foot": foot, "_weeks": weeks, "_flows": f, "_open": open_days,
            "_span": (mon, fri)}


# ---------- 이번 주 사건(굵은 줄 · 회색 줄) ----------
def _rung(r: dict) -> bool:
    """폰으로 나간 알림 — 직접 울렸거나(push) 같은 이야기로 접혔거나(folded) 브리핑에 합류(joined)했다.
    받는 사람이 꺼 둔 갈래(필라 반도체 · 비트코인 · 천연가스 …)는 원장에만 있고 아무에게도 안 갔다 — 주간 글에 올리지 않는다."""
    s = r.get("sent") or {}
    return bool(s.get("push") or s.get("folded") or s.get("joined") or s.get("kakao") or s.get("memo"))


def _rank(r: dict) -> int | None:
    """서킷 0 → 사이드카 1 → 경보 2 → 발표 결과 경보 3 → 주의 4. 사건이 아닌 행(일정 예고 E1 · 개인 조건 · 안 나간 알림)은 None.
    코스닥 사이드카 · 서킷은 경보가 아니다(2026-11-20 결정 — 화면 이력에만 남는다)."""
    ev, lv, title = str(r.get("event") or ""), r.get("level"), str(r.get("title") or "")
    if board._personal(r) or ev in ("E1", "E5", "BRIEF", "BUNDLE") or not _rung(r):
        return None
    if ev == "A5":
        if "해제" in title or r.get("target") != "kospi":
            return None
        return 0 if "서킷" in title else 1
    if lv == "alarm":
        return 3 if ev in ("E2", "E3") else 2
    if lv == "alert":
        return 4
    return None


def _ev_day(r: dict) -> dt.date | None:
    """사건 날짜 = 그 시장의 날(asOf 앞 10자 — 미국 장 새벽 알림은 전날), 못 읽으면 알림 시각(KST)."""
    d = _day(r.get("asOf"))
    if d:
        return d
    try:
        return dt.datetime.fromisoformat(str(r.get("ts"))).astimezone(KST).date()
    except ValueError:
        return None


def _range(days: list[dt.date]) -> str:
    a, b = min(days), max(days)
    if a == b:
        return _md(a)
    return f"{_md(a)}~{b.day}" if a.month == b.month else f"{_md(a)}~{_md(b)}"


def _head(r: dict) -> str:
    """사건 이름 — 제목을 한 줄로(「코스피 매도 사이드카 발동」 → 「코스피 매도 사이드카」, 「미국 GDP +3.4% · 예상대로」 →
    「미국 GDP +3.4%, 예상대로」)."""
    t = _minus(r.get("title") or "")
    if r.get("event") not in ("E2", "E3", "E4"):       # 값 꼬리(「· 23,337.88」)는 빼고 사실만 — 발표 결과 · 금리 변경은 뒤 조각까지
        t = t.split(" · ")[0].replace(" 발동", "").strip()
    return ", ".join(x.strip() for x in t.split(" · ") if x.strip())


def events(rows: list[dict], fixed: set) -> list[str]:
    """이번 주 사건 → 굵은 줄 후보 글(차례 = 등급, 같은 등급은 크기 · 시각). 같은 사건은 한 줄 — 사이드카 · 서킷은 대상과
    종류로 묶어 여러 날이면 「코스피 사이드카 3번, 11/23~25」, 그 밖은 같은 이야기(sent.story — 같은 날 같은 시장의 급변 ·
    사이드카)가 한 줄이고 사이드카가 있는 이야기의 급변은 사이드카 줄에 든다. 정정된 발표 알림은 뺀다."""
    groups: dict = {}
    keep = []
    for r in rows:
        rk = _rank(r)
        if rk is None or (r.get("event") in ("E2", "E3") and board._cal_key(r) in fixed):
            continue
        d = _ev_day(r)
        if d is not None:
            keep.append((rk, d, r))
    halt_stories = {(x[2].get("sent") or {}).get("story") for x in keep if x[2].get("event") == "A5"} - {None}
    for rk, d, r in keep:
        story = (r.get("sent") or {}).get("story")
        if r.get("event") == "A5":
            key = ("A5", r.get("target"), rk)
        elif story in halt_stories:
            continue
        else:
            key = ("story", story) if story else (r.get("event"), r.get("target"), d)
        groups.setdefault(key, []).append((rk, d, r))
    cands = []
    for key, g in groups.items():
        rk = min(x[0] for x in g)
        top = max((x for x in g if x[0] == rk),               # 직접 울린 행 → 큰 움직임 → 이른 시각
                  key=lambda x: (bool((x[2].get("sent") or {}).get("push")), abs(x[2].get("chg") or 0),
                                 [-ord(ch) for ch in str(x[2].get("ts"))]))
        days = sorted({x[1] for x in g})
        if key[0] == "A5" and len(days) > 1:
            name = _head(top[2]).split(" ")[0]
            kind = "서킷브레이커" if rk == 0 else "사이드카"
            text = f"{name} {kind} {len(days)}번, {_range(days)}"
        else:
            text = f"{_md(top[1])} {_head(top[2])}"
        first_ts = min(str(x[2].get("ts")) for x in g)
        cands.append((rk, -abs(top[2].get("chg") or 0) if rk < 4 else 0, first_ts, text))
    return [t for *_x, t in sorted(cands)]


def correction_lines(fixes: list[dict]) -> list[str]:
    """정정 회색 줄 후보 — 「정정: FOMC 4.25%, 4.00% 아님」. 이름은 일정 줄임 이름에서 나라 · 「회의」를 덜어 폭에 맞춘다."""
    out = []
    for f in fixes[:1]:
        name = re.sub(r"\s*회의$", "", f["name"])                     # 「미국 FOMC 회의」 → 「미국 FOMC」
        bare = re.sub(r"^(미국|한국|유럽|일본|중국|영국)\s+", "", name)
        for nm in dict.fromkeys((name, bare)):
            out.append(f"정정: {nm} {f['new']}, {f['old']} 아님")
        out.append(f"정정: {bare} {f['new']}")
    return out


def holiday_lines(open_days: dict, mon: dt.date, fri: dt.date) -> list[str]:
    """이번 주 평일 휴장 — 「미국 11/26 휴장(추수감사절)」 · 「한국 12/25 휴장」."""
    out = []
    for market, ko in (("US", "미국"), ("KR", "한국")):
        shut = [mon + dt.timedelta(days=i) for i in range(5) if mon + dt.timedelta(days=i) not in open_days.get(market, [])]
        for d in shut:
            nm = nyse_calendar.holiday_name(d) if market == "US" else None
            out.append(f"{ko} {_md(d)} 휴장" + (f"({nm})" if nm else ""))
    return out


# ---------- 다음 주 일정(행) ----------
def next_week(ctx, fri: dt.date) -> list[tuple[dt.date, str, str, int]]:
    """다음 주 월~금 ★★ 이상 → [(날, 「22:30」, 줄임 이름, 별)] — ★★★ 먼저 넣고 남는 자리는 날짜순(≤4), 보이는 차례는 날짜순."""
    from .briefing import calendar_lines
    start, end = fri + dt.timedelta(days=3), fri + dt.timedelta(days=7)
    out, seen = [], set()
    for line in calendar_lines(ctx, start, end, min_stars=NEXT_STARS, n=50):
        m = re.match(r"(\d+)/(\d+)(?: (\d{2}:\d{2}))? (.+?) (★+)$", line)
        if not m:
            continue
        try:
            d = dt.date(start.year + (int(m[1]) < start.month), int(m[1]), int(m[2]))
        except ValueError:
            continue
        name = compose.short_event(m[4])
        if (d, name) in seen:
            continue
        seen.add((d, name))
        out.append((d, m[3] or "", name, len(m[5])))
    pick = [e for e in out if e[3] >= 3]
    pick += [e for e in out if e[3] < 3][:max(0, ROWS_MAX - len(pick))]
    return sorted(pick[:ROWS_MAX], key=lambda e: (e[0], e[1]))


def event_row(e: tuple) -> tuple[str, str]:
    d, hm, name, _s = e
    return board._fit_row(f"{_md(d)}{WD[d.weekday()]}", " ".join(x for x in (hm, name) if x))


# ---------- 만들기 ----------
def _window_rows(ledger, mon: dt.date, now: dt.datetime) -> list[dict]:
    """이번 주 사건 행 — 월 07:00(지난주 금요일 미국 장이 끝난 뒤) ~ 지금(금요일 미국 장 새벽 알림까지)."""
    from .briefing import _window_rows as rows_in
    t0 = dt.datetime(mon.year, mon.month, mon.day, 7, 0, tzinfo=KST)
    try:
        return rows_in(ledger, t0, now.astimezone(KST))
    except Exception as e:                             # noqa: BLE001 — 원장이 깨져도 주간은 나간다
        print(f"[v2 brief] 주간 원장 행 실패: {type(e).__name__}")
        return []


def kakao_text(evs: list[str], fixes: list[str], hols: list[str], nxt: list[tuple]) -> tuple[str, str]:
    """제목 = 가장 큰 사건(없으면 다음 주 ★★★ 첫 건) · 설명 = 정정 → 둘째 사건 → 휴장(폭에 맞는 첫 후보)."""
    star3 = next((e for e in nxt if e[3] >= 3), None)
    title_src = evs[0] if evs else (f"{_md(star3[0])}({WD[star3[0].weekday()]}) {star3[2]}" if star3 else "")
    title = board._fit_w(title_src, TITLE_W) if title_src else ""
    fix = next((x for x in fixes if compose.width(x) <= DESC_W), board._fit_w(fixes[0], DESC_W) if fixes else "")
    rest = [board._fit_w(x, DESC_W) for x in (evs[1:] + hols)]
    desc = next((x for x in [fix] + rest if x and x != title), "")
    return title, desc


def build(ctx, ledger, base: str, links) -> dict:
    """주간 한 통 → briefing.build 와 같은 모양 + kakao{png, dims, title, desc, rows}(카톡은 이 칸만 쓴다)."""
    now = ctx.now.astimezone(KST)
    spec = card_spec(ctx, now)
    mon, fri = spec["_span"]
    weeks, flows = spec["_weeks"], spec["_flows"]
    rows = _window_rows(ledger, mon, now)
    fixes = board.corrections(ctx, rows)
    evs = events(rows, {f["key"] for f in fixes})
    fix_lines = correction_lines(fixes)
    hols = holiday_lines(spec["_open"], mon, fri)
    nxt = next_week(ctx, fri)
    title_k, desc_k = kakao_text(evs, fix_lines, hols, nxt)
    if nxt:
        krows = [event_row(e) for e in nxt]
    else:                                              # 다음 주 ★★ 이상 일정 없음 — 줄을 빼고 그림에 없는 숫자 넷
        krows = []
        for target, name in (("nasdaq", "나스닥"), ("usdkrw", "원달러")):
            wk = week_change(ctx, target, mon, fri)
            if wk:
                krows.append(board._fit_row(name, f"주간 {_sg(wk['chg'])}"))
        for who, name in (("inst", "기관"), ("retail", "개인")):
            if flows and flows.get(who) is not None:
                krows.append(board._fit_row(name, f"주간 {board.eok(flows[who])}"))
    krows = krows[:ROWS_MAX]
    try:
        png = cards.weekly_card_png({x: v for x, v in spec.items() if not x.startswith("_")})
    except Exception as e:                             # noqa: BLE001 — 그림이 죽어도 주간은 나간다
        print(f"[v2 brief] 주간 그림 실패: {type(e).__name__} {str(e)[:120]}")
        png = None
    kp, sp = weeks.get("kospi"), weeks.get("sp500")
    facts = [f"코스피 {_sg(kp['chg'], 1)}" if kp else "", f"S&P 500 {_sg(sp['chg'], 1)}" if sp else ""]
    title = k._fit(base, [x for x in facts if x])
    foot = spec["foot"]
    flow_txt = " ".join(x for x in (foot["label"], foot["big"]) if x) + (f" · {foot['subs'][0]}" if foot.get("subs") else "")
    first_next = f"{_md(nxt[0][0])}({WD[nxt[0][0].weekday()]}) {' '.join(x for x in nxt[0][1:3] if x)}" if nxt else ""
    lines = [x if x and not compose.has_relative_time(x) else "" for x in (evs[0] if evs else "", flow_txt, first_next)]
    if png is None:                                    # 그림 실패 — 코스피 주간이 주인공, 행에 S&P · 외국인 · 원달러 · 다음 주 둘
        fx = week_change(ctx, "usdkrw", mon, fri)
        items = [r for r in (
            board._fit_row("S&P", f"주간 {_sg(sp['chg'])}") if sp else None,     # 행 이름 6자 — 다이제스트와 같은 줄임
            board._fit_row("외국인", flow_txt.removeprefix("외국인 ")) if flows else None,
            board._fit_row("원달러", f"주간 {_sg(fx['chg'])}") if fx else None) if r]
        items = (items + [event_row(e) for e in nxt[:2]])[:5]
        desc_k = title_k or desc_k
        title_k = board._fit_w(f"코스피 주간 {_sg(kp['chg'])}", TITLE_W) if kp else title_k
    else:
        items = krows
    out_lines = lines
    return {"title": title, "lines": out_lines, "items": items, "card_png": png, "held_rows": [], "changed_rows": [],
            "calendar_lines": [first_next] if first_next else [], "holiday": "", "links": links,
            "caption": out_lines[0], "card_info": [], "public_title": title, "public_lines": out_lines[:2],
            "spec": spec, "kakao": {"png": png, "dims": cards.WIDE["dims"], "title": title_k, "desc": desc_k,
                                    "rows": items, "fixes": fixes, "events": evs, "next": nxt}}
