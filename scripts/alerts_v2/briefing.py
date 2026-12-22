"""브리핑 — 시각이 정해진 통(기획서 4장 「브리핑 틀」 · 6장 편성표 · 계약서 B5).

슬롯 6: morning 07:30 · close 16:30 · noon 12:00 · evening 18:30 · us 22:40 · weekly 토 09:00.
이름은 설정 `briefings` 키와 같다. 꺼진 슬롯은 보내지 않는다(기본: 아침 · 마감 · 주간 켜짐).

카드는 기획서 5장 대화창 목업(cards.brief_card_png — 아침 목록 · 마감 칸+하루 흐름+수급 · 주간 칸+행, 2026-10-09
옛 시황 6칸 카드에서 교체). 제목 틀(headline, 48자 상한) · AI 한 문장(slot_ai_line)은 현행 다이제스트를 부른다.
원장에서 오는 것은 세 가지다.
  · 「밤사이 알림 N건」 — 조용한 시간에 보류된 행(deliver.held_rows)을 아침 카드에 싣고 「합류」 표시(held=False)
  · 「오늘 바뀐 것」 — 원장 오늘 안내(notice) 행 묶음 ≤4줄(마감)
  · 휴장 문법 — 휴장일 아침은 머리 「휴장일 아침」, 한국 장 칸 없음 / 마감은 연휴 앞이면 「휴장 · 다음 개장」
상대 시점어(내일 · 다음 주 · 연휴 …)는 쓰지 않는다 — 일정은 날짜로, 걸리는 줄은 뺀다(compose.has_relative_time).
"""
from __future__ import annotations

import datetime as dt
import re

from . import cards, compose, deliver                 # deliver 가 scripts/ 를 sys.path 에 올린다 — 아래 두 줄보다 먼저
from . import board                                    # noqa: E402  아침 · 점심 · 마감 = B안 시세판(2026-11-20)
from .context import KST
from .ledger import Ledger
from .model import BRIEF_PUSH_SLOTS, DEFAULT_SETTINGS

import discord_card as dc                          # noqa: E402
import send_kakao_digest as k                      # noqa: E402

# 슬롯 → (현행 다이제스트 슬롯 = PROFILES · SLOT_BLOCKS 편성 키, 제목 이름). 시각은 SLOT_AT 한 곳.
SLOTS = {
    "morning": ("h07", "아침"), "noon": ("h12", "점심"), "close": ("h16", "마감"),
    "evening": ("h19", "저녁"), "us": ("h22", "미국 개장"), "weekly": ("h11", "주간"),
}
# KST (시, 분, 요일). briefing.yml 의 cron 이 이것과 같아야 한다(test_slot_schedule 이 대조).
WEEKDAYS = (0, 1, 2, 3, 4)
SLOT_AT = {
    "morning": (7, 30, WEEKDAYS), "noon": (12, 0, WEEKDAYS), "close": (16, 30, WEEKDAYS),
    "evening": (18, 30, WEEKDAYS), "us": (22, 40, WEEKDAYS), "weekly": (9, 0, (5,)),
}
LATE_MAX_MIN = 120                                   # 자동 깨움이 정시보다 이만큼 넘게 늦으면 보내지 않는다(late_min)
KR_SLOTS = ("noon", "close", "evening")              # 한국 휴장일엔 보내지 않는다(편성표 「안 나가는 것」)
ITEMS_MAX = 5                                        # 카톡 피드 행 상한(KAKAO_FEED_ROWS)
CHANGED_MAX = 4                                      # 「오늘 바뀐 것」 줄 상한
HELD_LOOKBACK = 3                                    # 금요일 밤 보류분이 월요일 아침에 합류하도록 지난 3일 원장까지
WD = "월화수목금토일"


def late_min(slot: str, now: dt.datetime) -> int | None:
    """오늘(KST) 이 슬롯 정시에서 몇 분 지났나. 오늘이 그 슬롯 요일이 아니거나 아직 정시 전이면 None(5분 일찍은 정시로 본다).
    GHA schedule 은 몇 시간씩 늦게 깬다 — 10/12 16:30 마감 예약이 10/13 01:53 에 돌아 「10/13 마감」으로 새벽에 다시 나가고,
    그 날짜의 중복 방지 표시가 정작 10/13 마감을 막았다(10/7 부터 저녁 · 미국 개장도 같은 꼴, 2026-10-13 점검)."""
    h, m, days = SLOT_AT[slot]
    k = now.astimezone(KST)
    due = k.replace(hour=h, minute=m, second=0, microsecond=0)
    if k.weekday() not in days or k < due - dt.timedelta(minutes=5):
        return None
    return max(0, int((k - due).total_seconds() // 60))


_RATIO = re.compile(r"\((평소) ([\d.]+배)\)")


def push_text(title: str, lines: list, slot: str) -> tuple[str, str]:
    """폰 알림 한 통 — 제목 폭 18칸(「아침 브리핑 · S&P 500 −4.4%」) · 본문 폭 20칸 한 줄(「평소의 5.1배 · 외국인 5일째」).
    카톡 제목(「11/6(금) 아침 · S&P500 -4.4%(평소 5.1배) · 외국인 5일째」)의 사실 조각을 다시 짠다 — 날짜는 알림 시각이 말한다."""
    def norm(s: str) -> str:
        s = s.replace("S&P500", "S&P 500")
        return re.sub(r"(?<![\w])-(?=\d)", compose.MINUS, s).strip()
    facts, ratios = [], []
    for f in str(title or "").split(" · ")[1:]:
        if m := _RATIO.search(f):
            ratios.append(f"{m.group(1)}의 {m.group(2)}")
            f = f.replace(m.group(0), "")
        if f.strip():
            facts.append(norm(f))
    name = f"{SLOTS.get(slot, ('', slot))[1]} 브리핑"
    head = f"{name} · {facts[0]}" if facts else name
    p_title = head if compose.width(head) <= compose.TITLE_W else name
    rest = facts[1:] if p_title != name else facts
    lead = [compose.cut_w(facts[0], compose.BODY_W)] if facts and p_title == name else []   # 제목에 못 든 첫 사실은 본문 맨 앞
    cands = [*lead, " · ".join(x for x in (ratios[:1] + rest[:1]) if x), " · ".join(rest[:2]), *(rest[:1]), *(ratios[:1]),
             *[norm(str(x)) for x in (lines or []) if x]]
    body = next((c for c in cands if c and compose.width(c) <= compose.BODY_W), "")
    return p_title, body or compose.cut_w(next((c for c in cands if c), ""), compose.BODY_W)


def enabled(slot: str, settings: dict | None) -> bool:
    b = {**DEFAULT_SETTINGS["briefings"], **((settings or {}).get("briefings") or {})}
    return bool(b.get(slot))


def _md(d) -> str:
    return f"{d.month}/{d.day}"


def _date(s):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


# ---------- 원장 ----------
def _held(ledger) -> list[tuple]:
    """오늘 + 지난 HELD_LOOKBACK 일 원장의 보류 행 → [(원장, 행)]. 23시대 보류분은 전날 원장에 있다."""
    books = [ledger] + [Ledger(day=ledger.day - dt.timedelta(days=i), root=ledger.root, lookback_days=0)
                        for i in range(1, HELD_LOOKBACK + 1)]
    pairs = [(b, r) for b in books for r in deliver.held_rows(b)]
    return sorted(pairs, key=lambda p: p[1].get("ts", ""))


def changed_lines(rows: list[dict]) -> list[str]:
    """「오늘 바뀐 것」 ≤4줄 — 넘치면 3줄 + 「외 N건」."""
    titles = [r.get("title") or "" for r in rows]
    if len(titles) <= CHANGED_MAX:
        return titles
    return titles[:CHANGED_MAX - 1] + [f"외 {len(titles) - CHANGED_MAX + 1}건"]


# ---------- 일정 · 휴장 ----------
def _ev_day(e: dict, today: dt.date):
    d = _date(e.get("iso"))
    if d:
        return d
    m = re.match(r"(\d{2})\.(\d{2})", str(e.get("dt", "")))
    if not m:
        return None
    try:
        d = dt.date(today.year, int(m[1]), int(m[2]))
    except ValueError:
        return None
    return d.replace(year=today.year + 1) if d < today - dt.timedelta(days=180) else d   # 12월에 보는 1월 일정


def calendar_lines(ctx, start: dt.date, end: dt.date, min_stars: int = 2, after=None, n: int = 3) -> list[str]:
    """[start, end] 의 ★ min_stars 이상 일정 → 「10/6 21:30 미국 CPI ★★★」 시간순 ≤n. after 시각 이전 일정은 뺀다."""
    evs = list(ctx.calendar)
    for i in range((end - start).days + 1):
        evs += k.kr_events(start + dt.timedelta(days=i))          # 규칙으로 정해지는 한국 일정(옵션 만기)
    rows = []
    for e in evs:
        day, stars, hm = _ev_day(e, ctx.now.date()), int(e.get("stars") or 0), str(e.get("dt", ""))[6:11]
        if day is None or not start <= day <= end or stars < min_stars:
            continue
        if after is not None and day == after.date() and hm and hm < after.strftime("%H:%M"):
            continue
        rows.append((day, hm, " ".join(x for x in (_md(day), hm, str(e.get("name", "")).strip(), "★" * stars) if x)))
    rows.sort(key=lambda r: (r[0], r[1]))
    return [s for s in dict.fromkeys(r[2] for r in rows) if not compose.has_relative_time(s)][:n]


def roll_calendar(d: dict, today: dt.date) -> None:
    """data.json 의 한국 영업일 달력이 지난 날 것이면 오늘로 굴린다 — 다음 영업일이 오늘 뒤면 오늘은 휴장
    (fetch_data._toss_change_expected 와 같은 추론). kr_closed 는 오늘 날짜 달력만 믿어서, 수집이 금요일 달력에서
    멈춘 연휴 월요일(2026-10-05 실측: today=10/2 · next=10/6)엔 휴장을 몰랐고 마감 카드가 10/2 종가를 오늘처럼 그렸다.
    다음 영업일이 이미 지났으면 모르는 것이라 그대로 둔다."""
    cal = d.get("marketCalendarKr") or {}
    t = cal.get("today") or {}
    last, nxt = _date(t.get("date")), _date((cal.get("nextBusinessDay") or {}).get("date"))
    if not last or not nxt or last >= today or nxt < today:
        return
    prev = t["date"] if t.get("open") else (cal.get("previousBusinessDay") or {}).get("date")
    d["marketCalendarKr"] = {**cal, "today": {"date": today.isoformat(), "open": nxt == today},
                             "previousBusinessDay": {"date": prev, "open": True}}


def holiday_line(d: dict, now: dt.datetime, slot: str) -> str:
    """오늘 한국 휴장이면 「10/3 한국 휴장 · 다음 개장 10/6」. 마감은 다음 영업일 사이에 평일 휴장이 끼면
    「10/3~10/5 휴장 · 다음 개장 10/6」(주말만이면 빈칸 — 매주 오는 건 소식이 아니다)."""
    cal = d.get("marketCalendarKr") or {}
    nxt = _date((cal.get("nextBusinessDay") or {}).get("date"))
    today = now.date()
    tail = f" · 다음 개장 {_md(nxt)}" if nxt and nxt > today else ""
    if dc.kr_closed(d, now):
        return f"{_md(today)} 한국 휴장{tail}"
    if slot == "close" and nxt and str((cal.get("today") or {}).get("date")) == today.isoformat():
        gap = [today + dt.timedelta(days=i) for i in range(1, (nxt - today).days)]
        if any(g.weekday() < 5 for g in gap):
            return f"{_md(gap[0])}~{_md(gap[-1])} 휴장{tail}"
    return ""


# ---------- 수급 ----------
def flow_streak(ctx) -> tuple[str, int]:
    """외국인 연속 상태(확정치) → (「외국인 5일째 순매도 · 5일 누적 −7.9조(10/1 확정)」, 일수). 판정 D 와 같은 자료 규칙."""
    from .judges_flow_cal import _dir_ko, _eok, _flow, _streak
    rows = _flow(ctx, "foreign")
    vals = [v for *_, v in rows]
    if not vals:
        return "", 0
    n = _streak(vals)
    return f"외국인 {n}일째 {_dir_ko(vals[-1] < 0)} · 5일 누적 {_eok(sum(vals[-5:]))}({_md(rows[-1][0])} 확정)", n


# ---------- 만들기 ----------
# ---------- 카드 재료(칸 · 시간띠 · 일정 칩 · 피드) ----------
SLOT_NAME = {"morning": "아침", "noon": "점심", "close": "마감", "evening": "저녁", "us": "미국 개장", "weekly": "주간"}
STRIP_CAP = {"morning": "밤사이 23:00~07:00", "close": "장중 09:00~15:30", "noon": "오전 07:00~12:00",
             "evening": "마감 뒤 15:30~18:30", "us": "저녁 18:30~22:40", "weekly": "이번 주 월~금"}
STRIP_EMPTY = {"morning": "밤사이 알림 없음", "close": "장중 알림 없음", "noon": "오전 알림 없음",
               "evening": "마감 뒤 알림 없음", "us": "저녁 알림 없음", "weekly": "이번 주 알림 없음"}
STRIP_LEVELS = ("alarm", "alert", "notice")          # 기록(record) · 브리핑 행은 시간띠에 안 그린다
FEED_ALERTS = 4                                      # 카톡 피드 알림 행 상한(나머지는 사실 행으로 채운다)
MOVER_CANDS = ("wti", "gold", "usdkrw", "us10y")     # 아침 셋째 칸 — 하루 가장 큰 움직임 후보


def _pct(c) -> str:
    if c is None:
        return "—"
    return f"{'+' if c > 0 else compose.MINUS if c < 0 else ''}{abs(c):.2f}%"


def _tile(ctx, target: str, label: str | None = None) -> dict | None:
    q = cards.quote(ctx, target)
    if not q:
        return None
    name, val, txt, c, _day = q
    big = txt if txt.endswith("bp") else _pct(c)
    return {"label": label or name, "big": big, "chg": c, "sub": val}


def _mover(ctx, focus_key) -> dict | None:
    """아침 셋째 칸 — 헤드라인 주인공(pick_focus)이 후보면 그것, 아니면 후보 중 등락률이 가장 큰 것(금리는 주인공일 때만)."""
    if focus_key in MOVER_CANDS:
        return _tile(ctx, focus_key)
    best = None
    for t in MOVER_CANDS:
        s = ctx.strip(t) or {}
        c = s.get("changePct")
        if c is not None and (best is None or abs(c) > abs(best[1])):
            best = (t, c)
    return _tile(ctx, best[0]) if best else None


def _foreign_tile(inv) -> dict:
    """마감 셋째 칸 — 외국인 순매수(억 → 「−3.40조」). 검증 전이면 「집계 중」."""
    if not inv or inv.get("foreign") is None:
        return {"label": "외국인", "big": "집계 중", "chg": None, "sub": ""}
    v = float(inv["foreign"])
    num = f"{abs(v) / 10000:.2f}조" if abs(v) >= 10000 else f"{abs(v):,.0f}억"
    return {"label": "외국인", "big": ("+" if v > 0 else compose.MINUS if v < 0 else "") + num, "chg": v,
            "sub": "확정" if inv.get("confirmed") else "잠정"}


def _week_tile(ctx, target: str) -> dict | None:
    q = cards.quote(ctx, target)
    ser = [p["close"] for p in ctx.series(target, 6) if p.get("close") is not None]
    if not q or len(ser) < 2 or not ser[0]:
        return None
    c = (ser[-1] / ser[0] - 1) * 100
    return {"label": f"{q[0]} 주간", "big": _pct(c), "chg": c, "sub": q[1]}


def _tiles(slot: str, ctx, focus_key, inv) -> list[dict]:
    if slot in ("morning", "us"):
        t = [_tile(ctx, "sp500"), _tile(ctx, "nasdaq"), _mover(ctx, focus_key)]
    elif slot == "weekly":
        t = [_week_tile(ctx, x) for x in ("kospi", "sp500", "usdkrw")]
    elif slot == "close":
        t = [_tile(ctx, "kospi"), _tile(ctx, "kosdaq"), _foreign_tile(inv)]
    else:
        t = [_tile(ctx, x) for x in ("kospi", "kosdaq", "usdkrw")]
    return [x for x in t if x]


def _moves(spec: dict, title: str) -> str:
    """AI 문장이 없을 때의 사전 문장 — 카드 칸에서 제목에 안 나온 큰 움직임 둘(「NASDAQ −1.25% · WTI 원유 +1.15%」)."""
    cand = [(t["label"], t["big"], t["chg"]) for t in spec.get("tiles") or []]
    cand = [x for x in cand if x[2] is not None and not x[1].endswith(("bp", "조", "억"))   # 금리 · 수급은 %와 크기 비교 불가
            and x[0].split(" ")[0] not in title]
    return " · ".join(f"{n} {t}" for n, t, _c in sorted(cand, key=lambda x: -abs(x[2]))[:2])


def _at(day: dt.date, h: int, m: int = 0) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, h, m, tzinfo=KST)


def _strip_window(slot: str, now: dt.datetime):
    """시간띠 구간 (시작, 끝, [(눈금 시각, 글)]) — 앞 브리핑 이후 ~ 이번 브리핑 직전. 주간은 월 00시 ~ 토 00시(요일 눈금)."""
    d = now.date()
    if slot == "weekly":
        mon = d - dt.timedelta(days=d.weekday())
        return _at(mon, 0), _at(mon + dt.timedelta(days=5), 0), [(_at(mon + dt.timedelta(days=i), 12), "월화수목금"[i]) for i in range(5)]
    if slot == "morning":
        p = d - dt.timedelta(days=1)
        return _at(p, 23), _at(d, 7), [(_at(p, 23), "23시")] + [(_at(d, h), f"{h}시") for h in (1, 3, 5, 7)]
    t0, t1 = {"close": ((9, 0), (15, 30)), "noon": ((7, 0), (12, 0)), "evening": ((15, 30), (18, 30)),
              "us": ((18, 30), (22, 40))}[slot]
    hours = {"close": (9, 11, 13, 15), "noon": (7, 8, 9, 10, 11, 12), "evening": (16, 17, 18), "us": (19, 20, 21, 22)}[slot]
    return _at(d, *t0), _at(d, *t1), [(_at(d, h), f"{h}시") for h in hours]


def _ts(r: dict):
    try:
        return dt.datetime.fromisoformat(str(r.get("ts")))
    except ValueError:
        return None


def _window_rows(ledger, t0: dt.datetime, t1: dt.datetime) -> list[dict]:
    """구간 안의 경보 · 주의 · 안내 행(원장 메모리 + 지난 날 파일). 같은 key 는 한 번."""
    pool = list(ledger.rows)
    n = (ledger.day - t0.date()).days + 1
    if n > 1:
        pool += Ledger.load_days(n, end=ledger.day, root=ledger.root)
    seen, out = set(), []
    for r in pool:
        t = _ts(r)
        if (r.get("level") in STRIP_LEVELS and r.get("event") not in ("BUNDLE", "BRIEF") and t and t0 <= t < t1
                and r.get("key") not in seen):
            seen.add(r.get("key"))
            out.append(r)
    return sorted(out, key=lambda r: r["ts"])


def _stories(rows: list[dict]) -> list[dict]:
    """같은 이야기(sent.story · 없으면 같은 사건+대상)는 한 점 — 첫 시각, 가장 높은 등급의 행."""
    groups: dict = {}
    for r in rows:
        groups.setdefault((r.get("sent") or {}).get("story") or (r.get("event"), r.get("target")), []).append(r)
    return [{"first": g[0], "top": min(g, key=lambda r: STRIP_LEVELS.index(r["level"]))} for g in groups.values()]


def _minus(s: str) -> str:
    return re.sub(r"(?<![\w.])-(?=\d)", compose.MINUS, s)


def _short(row: dict) -> str:
    """점 이름 — 제목 첫 조각(「S&P 500 −2.6%」 · 「사이드카 (추정)」), 숫자 앞 하이픈은 −(U+2212)."""
    return _minus(str(row.get("title") or "").split(" · ")[0]).strip()


def _strip_spec(slot: str, now: dt.datetime, stories: list[dict]) -> dict:
    t0, t1, ticks = _strip_window(slot, now)
    span = (t1 - t0).total_seconds()
    fr = lambda t: (t - t0).total_seconds() / span              # noqa: E731
    dots = [{"x": fr(_ts(s["first"])), "level": s["top"]["level"], "label": ""} for s in stories]
    mag = lambda i: abs(stories[i]["top"].get("chg") or 0)      # noqa: E731
    alarms = sorted((i for i, s in enumerate(stories) if s["top"]["level"] == "alarm"), key=lambda i: -mag(i))
    alerts = sorted((i for i, s in enumerate(stories) if s["top"]["level"] == "alert"), key=lambda i: -mag(i))
    for i in (alarms + alerts[:1])[:2]:                         # 이름은 경보 · 가장 큰 주의 하나, 최대 2
        dots[i]["label"] = _short(stories[i]["top"])
    return {"caption": STRIP_CAP[slot], "empty": STRIP_EMPTY[slot], "dots": dots,
            "ticks": [(fr(t), lab) for t, lab in ticks],
            "counts": {lv: sum(1 for s in stories if s["top"]["level"] == lv) for lv in STRIP_LEVELS}}


def _fact(row: dict) -> str:
    """피드 값 — 변동률이 있으면 「−2.6%」(경보는 「· 경보」), 없으면 제목 뒤 조각(「25 선 돌파」)."""
    c = row.get("chg")
    tail = str(row.get("title") or "").split(" · ", 1)[-1]
    if row.get("level") != "alarm" and " · " in str(row.get("title") or "") and re.search("[가-힣]", tail):
        return _minus(tail).strip()                              # 「25 선 돌파」 — 말로 된 사실이 있으면 그것
    if isinstance(c, (int, float)) and not str(row.get("event") or "").startswith(cards.FLOW_FAMILY):
        return f"{c:+.1f}%".replace("-", compose.MINUS) + (" · 경보" if row.get("level") == "alarm" else "")
    return _minus(str(row.get("title") or "").split(" · ", 1)[-1]).strip()


def _feed_rows(stories: list[dict], ctx) -> list[tuple]:
    """피드 알림 행 ≤4 — 경보 → 주의 → 안내 순(같은 등급은 시각순), 한 이야기 한 줄. 「HH:MM 대상」 · 짧은 사실."""
    order = sorted(stories, key=lambda s: (STRIP_LEVELS.index(s["top"]["level"]), s["first"]["ts"]))[:FEED_ALERTS]
    out = []
    for s in order:
        try:
            subj = cards._subject(s["top"], ctx)
        except Exception:                                       # noqa: BLE001 — 이름 하나로 브리핑을 막지 않는다
            subj = _short(s["top"])
        out.append((f"{_ts(s['first']):%H:%M} {subj}", _fact(s["top"])))
    return out


NEXT_STARS, NEXT_DAYS = 2, 7                          # D5(2026-12-11): ★★ 이상 · 지금 뒤 7일 창


def _next_event(slot: str, ctx, absolute: bool = False, short: bool = False) -> str:
    """다음 일정 하나. 아침 · 점심 · 마감 = D5(2026-12-11 사용자 결정) — ★★ 이상 · 지금 이후 · 7일 창,
    「오늘 22:30 미국 CPI」 · 「11/25(수) 22:30 미국 GDP」, 7일 안에 없으면 빈칸(줄을 뺀다 — 「일정 없음」 안 씀).
    종전엔 ★★★만 · 3~4일 창(마감 = 내일부터)이라 12/11 아침이 「12/17 ECB」를 들고 사이 ★★ 5건(미국 PPI · 소매판매 …)을 못 봤다.
    저녁 · 미국 개장 · 주간은 종전 그대로(★★★ · 오늘부터 3일, 주간 = 다음 주 월부터).
    absolute = 카톡 글(늦게 닿을 수 있다 — 「내일」 대신 날짜). short = 일정 이름 줄임(compose.short_event)."""
    now, today = ctx.now, ctx.now.date()
    d5 = slot in ("morning", "noon", "close")
    if d5:
        lines = calendar_lines(ctx, today, today + dt.timedelta(days=NEXT_DAYS), min_stars=NEXT_STARS, after=now, n=1)
    elif slot == "weekly":
        start = today + dt.timedelta(days=7 - today.weekday())
        lines = calendar_lines(ctx, start, start + dt.timedelta(days=4), min_stars=3, n=1)
    else:
        lines = calendar_lines(ctx, today, today + dt.timedelta(days=3), min_stars=3, after=now, n=1)
    m = re.match(r"(\d+)/(\d+)(?: (\d{2}:\d{2}))? (.+?) ★+$", lines[0]) if lines else None
    if not m:
        return ""
    try:
        d = dt.date(today.year + (int(m[1]) < today.month), int(m[1]), int(m[2]))     # 12/30 에 본 1/2 일정 = 다음 해
    except ValueError:
        return ""
    if d5:                                            # 오늘이 아니면 날짜(카톡 글은 「내일」도 날짜)
        word = "오늘" if d == today else "내일" if d == today + dt.timedelta(days=1) and not absolute \
            else f"{_md(d)}({WD[d.weekday()]})"
    else:
        word = f"{_md(d)}({WD[d.weekday()]})" if absolute or d > today + dt.timedelta(days=1) \
            else "오늘" if d == today else "내일"
    return " ".join(x for x in (word, m[3], compose.short_event(m[4]) if short else m[4]) if x)


def build(slot: str, ctx, ledger, settings: dict | None = None) -> dict:
    """브리핑 한 통 → {title, lines[3], items[≤5], card_png, held_rows, changed_rows, calendar_lines, holiday, links}.

    카드 = 기획서 5장 대화창 목업(cards.brief_card_png): 아침 · 미국 개장은 목록(미국 · 환율 · 금리 · 유가), 마감 · 점심 ·
    저녁은 칸 3 + 코스피 하루 흐름 + 수급 3주체, 주간은 칸 4 + 행. 카톡 행 = 기획서 「행 ≤5」 — 아침은 밤사이 알림 · 오늘
    일정(휴장일은 + 외국인), 마감은 오늘 바뀐 것 · S&P500(전일) · 일정 · 휴장, 주간은 사건 · 가장 큰 움직임 · 다음 주.
    옛 다이제스트 묶음 글(「금리 | 미국채10Y … 한미차 …」)은 행에 싣지 않고 AI 한 문장의 재료로만 넘긴다.
    lines = AI 한 문장(실패하면 경보 · 알림 「왜」 → 카드의 큰 움직임) · 수급/휴장 · 바뀐 것/일정 요약."""
    if slot not in SLOTS:
        raise ValueError(f"모르는 브리핑 슬롯: {slot!r} ({', '.join(SLOTS)})")
    d, now = ctx.data, ctx.now
    lslot, name = SLOTS[slot]
    today = now.date()
    closed = bool(dc.kr_closed(d, now))
    holiday = holiday_line(d, now, slot)
    base = f"{_md(now)}({WD[now.weekday()]}) {'휴장일 아침' if slot == 'morning' and closed else name}"
    held = [r for _, r in _held(ledger)] if slot == "morning" else []
    changed = sorted((r for r in ledger.rows if r.get("level") == "notice"),
                     key=lambda r: r.get("ts", "")) if slot == "close" else []
    if slot in board.BOARD_SLOTS:                      # 아침 · 점심 · 마감 — B안 시세판 + 규칙 글(시간띠 · AI 문장 없음)
        return board.build(slot, ctx, ledger, holiday=holiday, closed=closed, held=held, changed=changed)
    hm = f"{_md(now)}({WD[now.weekday()]}) {now:%H:%M}"
    spec = {"foot": f"{now:%m/%d %H:%M} 기준 · ecom"}
    items, mid, ai_blocks = [], "", []

    if slot == "weekly":
        week = [r for r in Ledger.load_days(7, end=ledger.day, root=ledger.root)
                if r.get("level") in ("alarm", "alert", "notice")]      # 기록 · 브리핑 행은 사건이 아니다
        lv = {x: sum(1 for r in week if r.get("level") == x) for x in ("alarm", "alert", "notice")}
        big = max(dc.weekly_rows(d), key=lambda r: abs(r[3]), default=None)
        big_txt = f"{big[0]} {big[3]:+.1f}%" if big else ""
        cal = calendar_lines(ctx, today + dt.timedelta(days=1), today + dt.timedelta(days=7), min_stars=3)
        title = k._fit(base, [f"알림 {len(week)}건", big_txt])
        mid = " · ".join(x for x in (f"{dc.week_period(now)} 알림 {len(week)}건",
                                     big_txt and f"가장 큰 움직임 {big_txt}") if x)
        facts = [("외국인", flow_streak(ctx)[0].removeprefix("외국인 ")), ("가장 큰 움직임", big_txt)]
        spec.update(title="주간 브리핑", meta=dc.week_period(now), tiles=_tiles(slot, ctx, None, None))
        inv = None
        links = k.card_links(d, None, False, now, weekly=True)
        ai_rows = week
    else:
        extra, inv = "", None
        if slot == "morning":
            mid, n = ("", 0) if closed else flow_streak(ctx)
            extra = f"외국인 {n}일째" if n >= 2 else ""
        elif slot == "us":
            mid = dict(k.build_digest_parts(d)[1]).get("금리", "")       # 미국 개장 — 금리 3국 · 한미차 · 장단기
        else:
            inv = k._verified_investor()
            mid = k._investor_row(inv)[1]
            if inv and inv.get("foreign") is not None:
                extra = f"외국인 {inv['foreign']:+,.0f}억" + ("" if inv.get("confirmed") else "(잠정)")
        cal = calendar_lines(ctx, today, today + dt.timedelta(days=1 if slot == "close" else 0), after=now)
        fkey, fz = k.pick_focus(d, lslot, False, now)[:2]
        if closed and fkey in dc._KR_KEYS:             # 휴장일 — 한국 지수 움직임은 어제 것이다
            fkey, fz = None, None
        focus = (fkey, fz) if fkey else None
        title = k.headline(d, lslot, False, now, focus=focus, extra=extra, base=base)[0]
        if slot == "morning" and closed:
            mid = holiday                                # 휴장일 아침 — 수급 대신 휴장 · 다음 개장
        sp = cards.quote(ctx, "sp500")
        meta = (f"{_md(now)}({WD[now.weekday()]}) · 미국 {_md(sp[4])} 마감" if sp and sp[4] else f"{_md(now)}({WD[now.weekday()]})") \
            if slot == "morning" else f"{_md(now)}({WD[now.weekday()]}) 15:30 마감" if slot == "close" \
            else f"{_md(now)}({WD[now.weekday()]}) {now:%H:%M} 기준"
        spec.update(title=f"{name} 브리핑", meta=meta, tiles=_tiles(slot, ctx, fkey, inv))
        flow = flow_streak(ctx)[0].removeprefix("외국인 ")
        facts = [("외국인", flow)] if flow and slot != "us" else []
        if slot in ("close", "noon", "evening"):
            sp1 = cards.quote(ctx, "sp500")
            if sp1:
                facts.append((f"{sp1[0]}(전일)", f"{sp1[1]} {sp1[2]}".strip()))
        if holiday:
            facts.append(("휴장", holiday))
        if changed:                                    # 합침 사건(G3 · E5)의 유일한 길 — 시간띠 창(09:00~15:30) 밖 안내도 빠지지 않게 늘 행으로
            facts.insert(0, ("오늘 바뀐 것", f"안내 {len(changed)}건 · " + " · ".join(changed_lines(changed))))
        links = k.card_links(d, lslot, False, now, focus_key=fkey)
        ai_rows = held + list(ledger.rows)
        ai_blocks = k.build_digest_parts(d, slot=lslot)[1]          # 옛 묶음 글 — 행엔 안 싣고 AI 재료로만
    if compose.has_relative_time(title):
        title = base

    fixes, fixed = [], set()
    try:
        win = _window_rows(ledger, *_strip_window(slot, now)[:2])
        # 정정 규칙(board.corrections)은 원장을 다시 싣는 모든 브리핑에 — 주간이 12/10 FOMC 「4.00% · 예상 밑돎」(07:10 에
        # 4.25% 로 바뀜)을 이틀 뒤 그대로 다시 실었다(감사 es-alerts-07). 정정된 행은 빼고 「정정」 한 줄로 바꿔 적는다.
        try:
            fixes = board.corrections(ctx, win + list(ai_rows))
        except Exception as e:                         # noqa: BLE001 — 정정 재료가 죽어도 브리핑은 나간다
            print(f"[v2 brief] 정정 대조 실패: {type(e).__name__} {str(e)[:120]}")
        fixed = {f["key"] for f in fixes}
        stories = _stories([r for r in win if not _corrected(r, fixed)])
    except Exception as e:                             # noqa: BLE001 — 시간띠 재료가 죽어도 브리핑은 나간다
        print(f"[v2 brief] 시간띠 재료 실패: {type(e).__name__} {str(e)[:120]}")
        stories = []
    ai_rows = [r for r in ai_rows if not _corrected(r, fixed)]          # 사전 문장 고르기에서도 뺀다(주간 「알림 N건」은 보낸 수 그대로)
    fix_rows = [("정정", f"{f['name']} {f['new']}" + (f", {f['verdict']}" if f["verdict"] else "")
                 + f" · {_fix_when(f, now)} 알림 {f['old']}는 틀린 값".replace("  ", " ")) for f in fixes]
    spec["strip"] = _strip_spec(slot, now, stories)
    spec["next"] = _next_event(slot, ctx)
    spec["info"] = []
    items = [(lab, v) for lab, v in fix_rows + _feed_rows(stories, ctx) + facts
             if v and not compose.has_relative_time(f"{lab} {v}")][:ITEMS_MAX]
    ai = k.slot_ai_line(d, lslot, title, [("", mid)] + items + list(ai_blocks))
    ai_from_rows = not ai or compose.has_relative_time(ai)
    if ai_from_rows:                                   # 사전 문장 — 경보 · 알림 「왜」, 없으면 카드의 큰 움직임
        # 사용자 조건(U1 · U2 · 종목 B1 = cond)의 「왜」는 「내 조건」 · 이름 없는 내 종목 말이라 시황 문장이 못 된다
        # — 10/12 점심 · 마감 · 저녁 본문이 「내 조건」이었다. 묶음(BUNDLE) 「왜」도 제목 조각이라 뺀다.
        # 「왜」는 제목 옆에서만 뜻이 선다(「직전 신저가 1,339 (10/8)」 — 무엇의?). 제목이 행에 같이 안 실리는 슬롯은
        # 대상이 든 제목을 쓰고, 아침은 밤사이 행이 제목을 이미 싣고 있어 「왜」를 쓴다.
        part = "why" if slot == "morning" else "title"
        ai = next((r[part] for r in ai_rows if r.get(part) and r.get("level") in ("alarm", "alert")
                   and not r.get("cond") and r.get("event") != "BUNDLE"
                   and not str(r.get("event") or "").startswith("U")), "") or _moves(spec, title)
    summary = " · ".join(([f"오늘 바뀐 것 {len(changed)}건"] if changed else []) + cal)
    lines = [x if x and not compose.has_relative_time(x) else "" for x in (ai, mid, summary)]
    # 멤버 몫(푸시 제목 · 본문 두 줄) — 슬롯과 상관없이 같은 규칙. 멤버 재료(pub_rows) = 원장 행에서 마스터 개인 행(사용자 조건
    # cond · U* · 상한 묶음 BUNDLE — _personal)과 마스터 조용한 시간 보류 행(주간 사건 수 제외)을 뺀 것 + 카드 값.
    #  · 원장 행이 AI 재료 · 제목 · 가운데 줄에 들어간 슬롯(fed — 아침 「밤사이 알림」 = 마스터 보류 행 제목, 주간 = 사건 수 · 큰 알림)에서
    #    마스터 것이 섞였으면 마스터의 AI 문장 · 제목 · 가운데 줄을 다시 쓰지 않고 공개 재료로 새로 만든다.
    #  · AI 문장이 없어 원장 행에서 사전 문장을 골랐으면 어느 슬롯이든 공개 행에서 다시 고른다(마스터 보류 행을 골랐을 수 있다).
    fed = held if slot == "morning" else week if slot == "weekly" else []
    pub_rows = [r for r in (week if slot == "weekly" else ledger.rows)
                if not _personal(r) and (slot == "weekly" or not (r.get("sent") or {}).get("held"))]
    personal_in = (slot == "morning" and bool(held)) or any(_personal(r) for r in fed)
    pub_title, pub_mid, pub_ai = title, mid, ai
    if slot == "weekly" and personal_in:               # 주간 사건 수에 마스터 개인 행이 섞였다
        pub_title = k._fit(base, [f"알림 {len(pub_rows)}건", big_txt])
        pub_title = base if compose.has_relative_time(pub_title) else pub_title
        pub_mid = " · ".join(x for x in (f"{dc.week_period(now)} 알림 {len(pub_rows)}건",
                                         big_txt and f"가장 큰 움직임 {big_txt}") if x)
    if personal_in or ai_from_rows:
        part = "why" if slot == "morning" else "title"
        pub_ai = next((r[part] for r in pub_rows if r.get(part) and r.get("level") in ("alarm", "alert")
                       and not _corrected(r, fixed)), "") \
            or _moves(spec, pub_title)
    public_lines = [x if x and not compose.has_relative_time(x) else "" for x in (pub_ai, pub_mid)]
    try:
        png = cards.board_card_png(_board_spec(spec))   # 시간띠 없는 시세판(2026-11-20) — 저녁 · 미국 개장 · 주간도 같은 틀
    except Exception as e:                             # noqa: BLE001 — 카드가 죽어도 브리핑은 나간다(카톡은 텍스트, 경고 남음)
        print(f"[v2 brief] 카드 렌더 실패: {type(e).__name__} {str(e)[:120]}")
        png = None
    if png is None:                                    # 카드가 못 그린 일정 칩은 행으로(「오늘 바뀐 것」은 위 facts 가 이미 싣는다)
        nxt = _next_event(slot, ctx, absolute=True) if spec.get("next") else ""
        extra_rows = [("다음 일정", nxt)] if nxt else []
        items = (extra_rows + items)[:ITEMS_MAX]
    return {"title": title, "lines": lines, "items": items, "card_png": png, "held_rows": held,
            "changed_rows": changed, "calendar_lines": cal, "holiday": holiday, "links": links,
            "caption": lines[0], "card_info": spec["info"], "public_title": pub_title, "public_lines": public_lines}


def _board_spec(spec: dict) -> dict:
    """옛 카드 재료(칸 ≤4 · 다음 일정) → B안 시세판 spec. 시간띠는 싣지 않는다(사용자: 시간띠 카드 별로, 2026-11-20)."""
    rows = []
    for t in spec.get("tiles") or []:
        c = t.get("chg")
        pct = isinstance(c, (int, float)) and not str(t.get("big") or "").endswith(("조", "억", "bp"))
        rows.append({"name": t.get("label", ""), "sub": t.get("sub", ""), "big": t.get("big", ""), "chg": c,
                     "bar": (c / 6) if pct else None})
    secs = [{"head": spec.get("meta", ""), "rows": rows}]
    if spec.get("next"):
        secs.append({"head": "다음 일정", "rows": [{"name": spec["next"], "big": "", "plain": True}]})
    return {"title": spec.get("title", ""), "meta": "", "sections": secs, "foot": spec.get("foot", "ecom")}


def _fix_when(f: dict, now: dt.datetime) -> str:
    """정정 한 줄의 알림 시각 — 오늘(KST) 알림이면 「04:06」, 지난 날이면 「12/10 04:06」. 주간은 7일치를 다시 실어
    시각만 적으면 토요일 아침의 「04:06 알림」이 오늘 것처럼 읽힌다."""
    kst = lambda x: (x.astimezone(KST) if x.tzinfo else x).date()      # noqa: E731
    try:
        d = kst(dt.datetime.fromisoformat(str(f.get("ts") or "")))
    except ValueError:
        return f.get("at") or ""
    return f"{_md(d)} {f.get('at') or ''}".strip() if d != kst(now) else (f.get("at") or "")


def _corrected(r: dict, fixed: set) -> bool:
    """정정된 발표 알림(E2 · E3) 행 — 지금 일정 칸 실제 값과 다른 값을 실었던 것(board.corrections 의 key)."""
    return bool(fixed) and r.get("event") in ("E2", "E3") and board._cal_key(r) in fixed


def _personal(r: dict) -> bool:
    """마스터 개인 행 — 사용자 조건(cond · U*) · 상한 묶음(BUNDLE, 제목이 마스터 알림 조각). 멤버 브리핑 재료에서 뺀다."""
    return bool(r.get("cond")) or str(r.get("event") or "").startswith("U") or r.get("event") == "BUNDLE"


# ---------- 보내기 ----------
def _kakao(out: dict, slot: str, log=print) -> bool:
    ses = deliver._kakao_session(log)                  # uuids None = 메모(나에게 보내기 · 소리 없음)
    if not ses:
        return False
    buttons = [("홈 보기", k.DASHBOARD_URL), ("알림 기록", deliver.abs_url("#/alerts"))]
    kak = out.get("kakao")
    try:
        if kak:                                        # 아침 · 점심 · 마감 — 넓은 그림 + 제목(사실 하나) · 설명(둘째 사실) · 행(그림에 없는 숫자)
            return bool(k.send_card(ses["token"], kak["title"] or out["title"], kak["desc"], png=kak["png"],
                                    dims=kak["dims"], uuids=ses["uuids"], buttons=buttons,
                                    items=[k.kakao_item(lab, v) for lab, v in kak["rows"]],
                                    kind=f"{SLOTS[slot][1]} 브리핑", link_url=k.hero_link(out["links"])))
        # 설명 = AI 한 문장만 — 수급 · 휴장 · 바뀐 것 · 사건 수는 카드가 이미 말한다(그림 · 글 중복 제거)
        return bool(k.send_card(ses["token"], out["title"], out.get("caption") or "",
                                png=out["card_png"], uuids=ses["uuids"], buttons=buttons,
                                items=[k.kakao_item(lab, v) for lab, v in out["items"]],
                                kind=f"{SLOTS[slot][1]} 브리핑", link_url=k.hero_link(out["links"])))
    except SystemExit:
        return False
    except Exception as e:                             # noqa: BLE001
        log(f"[v2 brief] 카톡 발송 예외: {type(e).__name__}")
        return False


CHANNELS = ("push", "kakao")                         # 브리핑 발송 표식 단위(briefing.yml 캐시 · run.BRIEF_MARKERS) — 채널마다 하나


def parse_done(s: str | None) -> set:
    """BRIEF_DONE(「push,kakao」) → 이미 보낸 채널 집합. 모르는 낱말은 버린다."""
    return {c for c in str(s or "").replace(" ", "").split(",") if c in CHANNELS}


def channels_done(slot: str, settings: dict | None, members: list[tuple[str, dict | None]] | None, res: dict) -> set:
    """이번 런으로 끝난 채널 — 보냈거나 보낼 것이 없는 채널. 「나와의 채팅」(memo) 성공도 카톡 성공이다(운영 수신 =
    KAKAO_FRIENDS=0 이라 카톡이 성공하면 늘 memo). 종전 표식 하나는 memo 를 안 세어 폰 알림이 없는 주간이 매주 두 번 갔고,
    push 만 성공해도 저장되어 카톡이 실패한 점심(12/11)을 다시 보내지 않았다(감사 es-alerts-04)."""
    owner_on = enabled(slot, settings)
    mem_on = slot in BRIEF_PUSH_SLOTS and any(enabled(slot, s) for _, s in members or [])
    done = set()
    if not owner_on or res.get("kakao") or res.get("memo"):
        done.add("kakao")
    if slot not in BRIEF_PUSH_SLOTS or ((not owner_on or res.get("push")) and (not mem_on or res.get("members"))):
        done.add("push")
    return done


def send(slot: str, ctx, ledger, settings: dict | None = None, dry_run: bool = False, log=print,
         queue_path: str = deliver.PUSH_QUEUE_PATH, uid: str | None = None,
         members: list[tuple[str, dict | None]] | None = None, skip=frozenset()) -> dict:
    """카톡 + (아침만) 폰 알림 → {push, kakao, memo}. 꺼진 슬롯 · 휴장일 한국 슬롯은 아무것도 안 보낸다.
    받는 곳 나누기(2026-11-06 P1): 카톡 = 켠 브리핑 시각 전부, 폰 알림 = 아침 브리핑만(BRIEF_PUSH_SLOTS · 기획 D2).
    보낸 뒤 밤사이 보류 행을 「합류」(held=False · joined=True)로 적고 그 원장을 저장한다(드라이런은 쓰지 않음).
    uid = 마스터 uid(푸시 항목에 실음). members = [(멤버 uid, 그 사람 설정)] — 아침 브리핑을 켠 멤버에게 같은 브리핑을
    폰 알림으로만(카톡 · 원장 없음, 브리핑은 시장 자료라 모두 같다). members 를 주면 결과에 members(큐에 넣은 사람 수).
    skip = 같은 슬롯 앞 깨움이 이미 보낸 채널(CHANNELS) — 두 번째 깨움은 남은 채널만 보낸다(폰 알림을 건너뛰면 멤버 몫도)."""
    res = {"push": 0, "kakao": False, "memo": False}
    if members is not None:
        res["members"] = 0
    skip = set(skip or ())
    if skip:
        log(f"[v2 brief] {slot} 이미 보낸 채널 {', '.join(sorted(skip))} — 건너뜀")
    owner_on = enabled(slot, settings)
    mem = [u for u, s in members or [] if enabled(slot, s)] if slot in BRIEF_PUSH_SLOTS and "push" not in skip else []
    if owner_on and set(CHANNELS) <= skip:
        return res
    if not owner_on:
        log(f"[v2 brief] {slot} 꺼짐 — 보내지 않음" + (f"(마스터) · 멤버 {len(mem)}명은 보냄" if mem else ""))
        if not mem:
            return res
    if slot in KR_SLOTS and dc.kr_closed(ctx.data, ctx.now):
        log(f"[v2 brief] {slot} 한국 휴장 — 보내지 않음")
        return res
    pairs = _held(ledger) if slot == "morning" and owner_on else []
    out = build(slot, ctx, ledger, settings)
    log(f"[v2 brief{' dry-run' if dry_run else ''}] {slot}: {out['title']}")
    for x in out["lines"] + [f"{lab} | {v}" for lab, v in out["items"]]:
        if x:
            log(f"  {x}")
    if out.get("kakao"):
        log(f"  카톡 제목 {out['kakao']['title']} · 설명 {out['kakao']['desc']} · 그림 {'있음' if out['kakao']['png'] else '없음'}")
    if dry_run:
        return res
    p_title, p_body = out.get("push") or push_text(out["title"], out["lines"], slot)
    item = {"id": f"brief:{slot}:{ctx.now.date().isoformat()}", "title": p_title, "body": p_body,
            "url": deliver.abs_url("#/"), "ts": ctx.now.isoformat(timespec="seconds"),
            "level": "brief", "requireInteraction": False}
    if owner_on:
        _send_owner(slot, out, item, ledger, ctx, settings, uid, pairs, res, log, queue_path, skip)
    if mem:                                            # 멤버 — 푸시만, 사람마다 uid 를 단 항목 · 시장 내용만(public_*)
        m_title, m_body = out.get("public_push") or push_text(out.get("public_title") or out["title"],
                                                              out.get("public_lines") or out["lines"], slot)
        pub = {"title": m_title, "body": m_body}
        if deliver.enqueue_push([dict(item, **pub, uid=u) for u in mem], queue_path):
            res["members"] = len(mem)
        log(f"[v2 brief] {slot} → 멤버 {res['members']}명 푸시")
    return res


def _send_owner(slot, out, item, ledger, ctx, settings, uid, pairs, res, log, queue_path, skip=frozenset()) -> None:
    """마스터 몫 — 카톡 · 메모(켠 시각 전부) + 폰 알림(아침만), 원장 BRIEF 행 · 밤사이 합류. skip = 이미 보낸 채널."""
    if slot in BRIEF_PUSH_SLOTS and "push" not in skip:
        res["push"] = 1 if deliver.enqueue_push([dict(item, uid=uid) if uid else item], queue_path) else 0
    if "kakao" not in skip:
        res["memo" if deliver.memo_mode(log) else "kakao"] = _kakao(out, slot, log)
    went = any(res[k] for k in ("push", "kakao", "memo"))   # 마스터 몫만(멤버 수는 따로)
    key = f"BRIEF:{slot}:{ctx.now.date().isoformat()}"
    if went:                                           # 받은 알림 「시황」 거르기 = 원장(기획서 2장) — 종전엔 안 적어 늘 빈칸이었다
        if ledger.get(key) is not None:                # 두 번째 깨움이 남은 채널만 보냈다 — 첫 행에 그 채널 성공을 더한다(행은 하나)
            ledger.update_sent(key, **{k: res[k] for k in ("push", "kakao", "memo") if res[k]})
            ledger.save()
        elif ledger.append({"key": key, "event": "BRIEF", "target": slot,
                            "dir": "new", "level": "brief", "value": None, "unit": "", "asOf": ctx.now.date().isoformat(),
                            "fresh": "live", "title": out["title"], "why": compose.cut(out.get("caption") or "", compose.LINE_MAX),
                            "next": compose.cut(out["lines"][2] if len(out["lines"]) > 2 else "", compose.LINE_MAX), "url": "#/",
                            "ts": ctx.now.isoformat(timespec="seconds"),
                            "sent": {"push": res["push"], "kakao": res["kakao"],
                                     "bundled": False, "held": False, "memo": res["memo"]}}):
            ledger.save()
    if went and pairs:                                 # 합류 — 아침 카드가 실제로 나갔을 때만
        for book, r in pairs:                          # joined = 아침 브리핑 한 통에 들어감(따로 울리지 않음 — 하루 최대에 안 셈)
            book.update_sent(r["key"], held=False, joined=True)
        for book in {id(b): b for b, _ in pairs}.values():
            book.save()
    log(f"[v2 brief] {slot} → push {res['push']} · kakao {res['kakao']} · memo {res['memo']}")
