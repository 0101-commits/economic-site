"""브리핑 아침 · 점심 · 마감 — 넓은 그림(2:1) + 카톡 글(2026-12-11 사용자 결정 D1~D5 · 명세 구축\SPEC.md).

슬롯 역할(무엇을 어디서 말하나):
  아침 07:30 = 밤사이 · 오늘 — 미국 전날 마감, 어제 수급 확정, 원달러
  점심 12:00 = 오전장 정리 — 코스피 오전, 수급 잠정 12:00, 원달러
  마감 16:30 = 하루 · 내일 — 코스피 마감, 수급 잠정 16:30, 원달러
그림 = 맨 위 날짜 띠 + 칸 셋(이름 · 큰 숫자 · 보조 줄 · 작은 그래프, cards.wide_card_png). 카톡이 실제로 놓는 순서는
그림 → 행 → 제목 → 설명 → 버튼(P0 실기기, 12-11)이라 글은 이렇게 나눈다:
  행 = 그림에 없는 숫자 ≤4(아침 나스닥 · 미국 10년 · 기관 · 개인, 점심 · 마감 코스닥 · 기관 · 개인 — 이름 6자 · 값 25자)
  제목 = 사실 하나(정정 > 경보 · 주의 알림 첫 건 > 미국 휴장 > 한국 휴장 > 다음 일정 > 안내)
  설명 = 둘째 사실 한 줄(한글 20자 안 — 넘으면 카톡이 낱말 중간에서 줄을 바꾼다). 정정이 제목이면 「04:06 알림 4.00%는 틀린 값」.
원장 title · 폰 알림 제목 · 본문은 종전 규칙 그대로다(카톡 글은 kakao 칸에 따로).
"""
from __future__ import annotations

import datetime as dt
import re

from . import cards, compose
from .context import KST

import send_kakao_digest as k                      # noqa: E402  (briefing 이 scripts/ 를 sys.path 에 올린 뒤 불린다)
from check_releases import act_ready               # noqa: E402  결정 일정은 공식 원천이 채운 값만 「발표됨」

BOARD_SLOTS = ("morning", "noon", "close")
SLOT_KO = {"morning": "아침", "noon": "점심", "close": "마감"}
WD = "월화수목금토일"
ROW_LABEL_MAX, ROW_VALUE_MAX = 6, 25               # 카카오 피드 행 규격(이름 6자 · 값 두 줄 25자) — kakao_item 은 20/60 이라 여기서 지킨다
ITEMS_MAX = 5
BAR_CAP = {"kospi": 6, "kosdaq": 6, "sp500": 4, "nasdaq": 4, "usdkrw": 1.5, "vix": 30, "us10y": 30}   # 막대 끝 = 이만큼
WINDOW = {"morning": (-1, 16, 30), "noon": (0, 7, 30), "close": (0, 12, 0)}   # 행 「알림」 구간 시작(앞 브리핑)


def _md(d) -> str:
    return f"{d.month}/{d.day}"


def _signed(x: float, nd: int = 2, unit: str = "%") -> str:
    return f"{'+' if x > 0 else compose.MINUS if x < 0 else ''}{abs(x):,.{nd}f}{unit}"


def eok(v) -> str:
    """억 → 「−7,368억」 · 1조 넘으면 「−1.24조」."""
    v = float(v)
    s = f"{abs(v) / 10000:.2f}조" if abs(v) >= 10000 else f"{abs(v):,.0f}억"
    return ("+" if v > 0 else compose.MINUS if v < 0 else "") + s


def row_ok(label: str, value: str) -> bool:
    return len(label) <= ROW_LABEL_MAX and len(value) <= ROW_VALUE_MAX


def _fit_row(label: str, value: str) -> tuple[str, str]:
    """카카오 행 규격 안으로 — 이름은 6자, 값은 25자(넘치면 「…」)."""
    label = label[:ROW_LABEL_MAX]
    return label, (value if len(value) <= ROW_VALUE_MAX else value[:ROW_VALUE_MAX - 1] + "…")


# ---------- 카드 재료 ----------
def quote_row(ctx, target: str, name: str | None = None) -> dict | None:
    q = cards.quote(ctx, target)
    if not q:
        return None
    nm, val, txt, c, _day = q
    if re.match(r"^[\d,]{6,}\.\d+$", val):           # 1만 넘는 값(나스닥 23,879.84)은 소수 없이 — 칸 폭
        val = val.split(".")[0]
    if c is None:
        return {"key": target, "name": name or nm, "sub": val, "big": "—", "chg": None, "bar": None}
    bp = txt.endswith("bp")
    big = txt.replace("▲", "+").replace("▼", compose.MINUS).replace("■", "") if bp else _signed(c)
    v = c * 100 if bp else c
    return {"key": target, "name": name or nm, "sub": val, "big": big, "chg": v, "bar": v / BAR_CAP.get(target, 5)}


def who_line(vals: dict) -> str:
    """「외국인 · 기관 순매도, 개인 순매수」 — 부호로 묶은 한 문장(숫자 없음 — 숫자는 카드가 말한다)."""
    names = {"foreign": "외국인", "inst": "기관", "retail": "개인"}
    sell = [names[k2] for k2 in names if (vals.get(k2) or 0) < 0]
    buy = [names[k2] for k2 in names if (vals.get(k2) or 0) > 0]
    parts = [f"{' · '.join(sell)} 순매도" if sell else "", f"{' · '.join(buy)} 순매수" if buy else ""]
    return ", ".join(p for p in parts if p)


def actions(ctx) -> list[dict]:
    """오늘 지금까지의 시장 조치 공시(사이드카 · 서킷) — 이번 런의 공시 읽기 + 수집 런의 marketHalts(source krx)."""
    from . import judges_market
    today = ctx.now.astimezone(KST).date().isoformat()
    halts = ctx.data.get("marketHalts") or {}
    pool = list(judges_market._kind_today(ctx) or []) + list(halts.get("active") or []) + list(halts.get("history") or [])
    best: dict = {}                                    # 같은 공시가 여러 길로 온다 — 본문 사실(등락률)이 있는 것을 고른다
    for h in pool:
        if isinstance(h, dict) and h.get("source") == "krx" and str(h.get("triggeredAt") or "")[:10] == today:
            cur = best.get(h.get("id"))
            if cur is None or (cur.get("basePct") is None and h.get("basePct") is not None):
                best[h.get("id")] = h
    out, bodies = [], 0
    for h in sorted(best.values(), key=lambda h: str(h.get("triggeredAt") or "")):
        try:
            at = dt.datetime.fromisoformat(str(h.get("triggeredAt")))
        except ValueError:
            continue
        if at > ctx.now:
            continue
        if h.get("basePct") is None and h.get("acptno") and bodies < 3:   # 목록 시각만 있는 공시 — 본문을 한 번 읽는다
            bodies += 1
            try:
                import kind_notices
                facts = kind_notices.body_facts(h["acptno"])
                if facts.get("pct") is not None:
                    h = dict(h, basePct=facts["pct"])
            except Exception:                          # noqa: BLE001
                pass
        typ = h.get("type")
        kind = (f"{'매도' if h.get('direction') != 'up' else '매수'} 사이드카" if typ == "sidecar"
                else f"서킷브레이커 {h.get('stage') or 1}단계")
        pct = h.get("basePct")
        out.append({"at": at.astimezone(KST).strftime("%H:%M"), "market": h.get("market"), "kind": kind,
                    "pct": pct, "base": "선물" if typ == "sidecar" else "지수"})
    return out


def releases(ctx, hours: int = 14) -> list[dict]:
    """지난 hours 시간 안에 발표된 ★★ 이상 일정 중 실제 값이 찬 것 — 「미국 소매판매 +0.2% · 예상 +0.1%」."""
    now = ctx.now.astimezone(KST)
    out = []
    for e in ctx.calendar:
        if int(e.get("stars") or 0) < 2 or not act_ready(e):     # 결정 일정은 공식 값만(check_releases.act_ready)
            continue
        m = re.match(r"(\d{2})\.(\d{2}) (\d{2}):(\d{2})", str(e.get("dt") or ""))
        if not m:
            continue
        try:
            at = dt.datetime(now.year, int(m[1]), int(m[2]), int(m[3]), int(m[4]), tzinfo=KST)
        except ValueError:
            continue
        if at > now:
            at = at.replace(year=now.year - 1)
        if now - dt.timedelta(hours=hours) <= at <= now:
            out.append({"at": at, "name": compose.short_event(str(e.get("name") or "")).split(" (")[0],
                        "act": str(e["act"]), "fore": str(e.get("fore") or ""), "prev": str(e.get("prev") or "")})
    return sorted(out, key=lambda r: r["at"])


# ---------- 글 ----------
def _pct1(c) -> str:
    return _signed(float(c), 1) if c is not None else ""


def _ledger_rows(ledger, slot: str, now: dt.datetime) -> list[dict]:
    from .briefing import _window_rows
    back, h, m = WINDOW[slot]
    d = now.date() + dt.timedelta(days=back)
    t0 = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=KST)
    try:
        return _window_rows(ledger, t0, now)
    except Exception as e:                             # noqa: BLE001 — 원장이 깨져도 브리핑은 나간다
        print(f"[v2 brief] 원장 행 실패: {type(e).__name__}")
        return []


def _personal(r: dict) -> bool:
    return bool(r.get("cond")) or str(r.get("event") or "").startswith("U") or r.get("event") == "BUNDLE"


def push_lines(title_fact: str, body_cands: list[str], slot: str) -> tuple[str, str]:
    """폰 알림 — 제목 「점심 브리핑 · 코스피 −4.8%」(18칸) · 본문 20칸 첫 후보."""
    name = f"{SLOT_KO[slot]} 브리핑"
    head = f"{name} · {title_fact}" if title_fact else name
    title = head if compose.width(head) <= compose.TITLE_W else name
    body = next((c for c in body_cands if c and compose.width(c) <= compose.BODY_W), "")
    if not body and body_cands:
        body = compose.cut_w(next((c for c in body_cands if c), ""), compose.BODY_W)
    return title, body


def tomorrow_lines(ctx, now: dt.datetime) -> list[str]:
    """마감 폰 알림 본문 — 내일 ★★ 이상 일정 후보(긴 것부터, ★★★ 먼저 고르고 시각순). 「내일 08:00 고용, 22:30 소매판매」.
    21시에 따로 가던 예고(E1)를 대신한다(2026-12-23 결정 5). 토요일은 주간 브리핑이 다음 주를 알린다."""
    day = (now.astimezone(KST).date() + dt.timedelta(days=1)).isoformat()
    evs = [e for e in ctx.calendar if str(e.get("iso") or "")[:10] == day and int(e.get("stars") or 0) >= 2]
    evs = sorted(evs, key=lambda e: -int(e.get("stars") or 0))[:2]
    by: dict = {}                                      # 같은 시각은 한 번만 적는다(「22:30 미국 GDP, PCE」)
    for e in evs:
        m = re.search(r"(\d{2}:\d{2})", str(e.get("dt") or ""))
        by.setdefault(m[1] if m else "", []).append((int(e.get("stars") or 0), compose.short_event(str(e.get("name") or ""))))
    from .weekly import _join
    bare = lambda n: re.sub(r"^(미국|한국)\s+", "", n)   # noqa: E731
    slots = sorted(by.items())
    say = lambda ss, cut=str: "내일 " + ", ".join(" ".join(x for x in (hm, _join([cut(n) for _s, n in ns])) if x) for hm, ns in ss)   # noqa: E731
    top = sorted(slots, key=lambda x: -max(st for st, _n in x[1]))[:1]
    one = [(hm, ns[:1]) for hm, ns in top]
    return [say(x, c) for x in (slots, top, one) for c in (str, bare)] if slots else []


# ---------- 정확성(T3 미국 휴장 · T4 정정) ----------
def _val(x):
    """「4.00%」 · 「−0.1%」 · -0.1 → float(못 읽으면 None). 원장 값과 일정 칸 값을 숫자로 견준다(− 와 - 가 섞인다)."""
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return float(x)
    m = re.search(r"[-+]?\d[\d,]*\.?\d*", str(x or "").replace(compose.MINUS, "-"))
    try:
        return float(m.group(0).replace(",", "")) if m else None
    except ValueError:
        return None


def corrections(ctx, rows: list[dict]) -> list[dict]:
    """T4 — 브리핑에 옮겨 실을 발표 알림(E2 · E3)의 값을 지금 일정 칸 실제 값과 견준다. 다르면 정정 한 건.
    12/10 04:06 FOMC 알림 「4.00% · 예상 밑돎」이 07:11 자료에서 4.25%(예상대로)로 바뀌었는데 07:30 아침이 앞 값을 옮겼다."""
    out, seen = [], set()
    for r in rows:
        if r.get("event") not in ("E2", "E3") or r.get("target") != "calendar":
            continue
        day, _, name = str(r.get("asOf") or "").partition(":")
        if not name or (day, name) in seen:
            continue
        e = next((e for e in ctx.calendar if str(e.get("iso") or "")[:10] == day and e.get("name") == name), None)
        old, new = _val(r.get("value")), _val((e or {}).get("act"))
        if old is None or new is None or abs(old - new) < 1e-9:
            continue
        seen.add((day, name))
        fore = _val(e.get("fore"))
        verdict = "" if fore is None else "예상 웃돎" if new > fore + 1e-9 else "예상 밑돎" if new < fore - 1e-9 else "예상대로"
        out.append({"key": (day, name), "at": cards._hhmm(r.get("ts")), "ts": r.get("ts"), "name": compose.short_event(name),
                    "old": compose._tidy(str(r.get("value"))), "new": compose._tidy(str(e.get("act"))), "verdict": verdict})
    return out


def _cal_key(r: dict) -> tuple:
    day, _, name = str(r.get("asOf") or "").partition(":")
    return (day, name)


def us_closed(now: dt.datetime, sp_day) -> dict | None:
    """T3 — 아침 S&P 기준일이 전날 아침 브리핑이 보냈을 날짜(= 전날 아침 직전 미국 거래일) 이하면 새 값이 없다.
    그 사이 NYSE 휴장일이 있으면 {last, name}(「미국 휴장(추수감사절)」), 없으면 {last, name: ""}(자료가 묵음).
    11/27 아침이 11/26 아침과 같은 「S&P 500 −0.3%」(11/25 값)를 다시 보냈다."""
    import nyse_calendar
    if not sp_day:
        return None
    today = now.date()
    prev_morning = today - dt.timedelta(days=1)
    while prev_morning.weekday() >= 5:
        prev_morning -= dt.timedelta(days=1)
    if sp_day > nyse_calendar.prev_trading_day(prev_morning):
        return None
    names = [nyse_calendar.holiday_name(sp_day + dt.timedelta(days=i)) for i in range(1, (today - sp_day).days)]
    return {"last": sp_day, "name": next((n for n in names if n), "")}


# ---------- 넓은 그림 재료 ----------
def _closes(ctx, target: str, strip_val=None, strip_day=None, n: int = 20) -> list[float]:
    """20일 선 — 일봉 끝 n개, 띠 값이 더 새 날이면 끝에 붙이고 같은 날이면 바꾼다(점심 마지막 점 = 12:00 값)."""
    rows = [r for r in ctx.series(target, n + 1) if isinstance(r.get("close"), (int, float))]
    vals = [float(r["close"]) for r in rows]
    if strip_val is not None and strip_day is not None and rows:
        last = str(rows[-1].get("date") or "")[:10]
        if last == strip_day.isoformat():
            vals[-1] = float(strip_val)
        elif last < strip_day.isoformat():
            vals.append(float(strip_val))
    return vals[-n:]


def _tagged(name: str, day, ref) -> str:
    """D3 — 값의 날짜가 기준 날짜와 다를 때만 「이름 12/9」."""
    return f"{name} {_md(day)}" if day and ref and day != ref else name


def _index_col(ctx, target: str, name: str, today, gray: dict | None = None) -> dict | None:
    q = cards.quote(ctx, target)
    if not q:
        return None
    _nm, val, _txt, c, day = q
    s = ctx.strip(target) or {}
    if gray:                                       # 미국 휴장 · 새 값 없음 — 같은 숫자를 다시 보내지 않는다
        return {"label": name, "big": "휴장" if gray["name"] else "새 값 없음", "chg": None, "gray": True,
                "sub": f"마지막 거래 {_md(gray['last'])}", "sub_alt": f"{_md(gray['last'])} 마감",
                "chart": {"kind": "line", "vals": _closes(ctx, target)}}
    return {"label": _tagged(name, day, today), "big": _signed(c) if c is not None else "—", "chg": c, "sub": val,
            "day": day, "chart": {"kind": "line", "vals": _closes(ctx, target, s.get("value"), day)}}


def _fx_col(ctx, today) -> dict | None:
    q = cards.quote(ctx, "usdkrw")
    if not q:
        return None
    _nm, val, _txt, c, day = q
    s = ctx.strip("usdkrw") or {}
    return {"label": _tagged("원·달러", day, today), "big": val, "chg": None, "sub": _signed(c) if c is not None else "",
            "day": day, "chart": {"kind": "line", "chg": c, "vals": _closes(ctx, "usdkrw", s.get("value"), day)}}


def _streak_txt(vals: list[float]) -> str:
    from .judges_flow_cal import _streak
    if not vals or not vals[-1]:
        return ""
    return f"{_streak(vals)}일째 {'순매도' if vals[-1] < 0 else '순매수'}"


def _flow_col(slot: str, ctx, inv, now, today) -> tuple[dict | None, dict]:
    """가운데 칸(외국인) + 행에 쓸 기관 · 개인 {inst, retail, day}. 수급이 없으면 (None, {})."""
    from .judges_flow_cal import _flow
    fl = _flow(ctx, "foreign")
    hist = [(d, v) for d, _r, v in fl]
    if slot == "morning":
        if not fl:
            return None, {}
        d, r, v = fl[-1]
        vals = [x for _d, x in hist][-10:]
        lab = "외국인 확정" if d == today else f"외국인 {_md(d)} 확정"
        col = {"label": lab, "label_alt": f"외국인 {_md(d)}", "big": eok(v), "chg": v, "sub": _streak_txt(vals),
               "day": d, "chart": {"kind": "bars", "vals": vals}}
        inst = r.get("inst") if r.get("inst") is not None else r.get("institution")
        retail = r.get("retail") if r.get("retail") is not None else r.get("individual")
        return col, {"inst": inst, "retail": retail, "day": d}
    if not inv or inv.get("foreign") is None:
        return None, {}
    v = float(inv["foreign"])
    vals = ([x for d, x in hist if d < today] + [v])[-10:]
    sub = f"{now:%H:%M} 기준" if slot == "noon" else _streak_txt(vals)
    col = {"label": "외국인 확정" if inv.get("confirmed") else "외국인 잠정", "big": eok(v), "chg": v, "sub": sub,
           "day": today, "chart": {"kind": "bars", "vals": vals}}
    return col, {"inst": inv.get("inst"), "retail": inv.get("retail"), "day": today}


def _num_row(ctx, target: str, name: str, ref=None) -> tuple[str, str] | None:
    """행 하나 — 「나스닥 | +0.18% 24,063」, 금리는 「미국 10년 | 5.01% −3bp(12/8 값)」(T2 — 날짜가 주인공과 다르면 꼬리표)."""
    q = cards.quote(ctx, target)
    if not q:
        return None
    _nm, val, txt, c, day = q
    if re.match(r"^[\d,]{6,}\.\d+$", val):        # 1만 넘는 값(나스닥 23,879.84)은 소수 없이
        val = val.split(".")[0]
    if txt.endswith("bp"):
        v = f"{val} {txt}".strip()
    else:
        v = f"{_signed(c)} {val}" if c is not None else val
    if day and ref and day != ref:
        v += f"({_md(day)} 값)"
    return _fit_row(name, v)


# ---------- 글(제목 · 설명) ----------
TITLE_W, DESC_W = 24, 20                           # 카톡 제목(굵게) · 설명(회색) 폭(compose.width — 한글 1 · 그 밖 0.6)


def _fit_w(s: str, w: float) -> str:
    """폭 안으로 — 넘치면 뒤 낱말부터 덜어 「…」(낱말 중간에서 끊지 않는다). 한 낱말도 안 들어가면 compose.cut_w."""
    s = str(s or "").strip()
    if compose.width(s) <= w:
        return s
    words = s.split(" ")
    while len(words) > 1:
        words.pop()
        t = " ".join(words).rstrip(",") + "…"
        if compose.width(t) <= w:
            return t
    return compose.cut_w(s, w)


def _alert_fact(r: dict) -> str:
    head = re.sub(r"(?<![\w.])-(?=\d)", compose.MINUS, str(r.get("title") or "").split(" · ")[0]).strip()
    return f"{cards._hhmm(r.get('ts'))} {head} 알림".strip()


def kakao_text(rows: list[dict], fixes: list[dict], us: dict | None, holiday: str, nxt: str,
               changed: list | None) -> tuple[str, str]:
    """제목 = 사실 하나 · 설명 = 둘째 사실(정정이면 앞 값). 비는 것은 빼고 다음 것으로(「0건」 · 「일정 없음」 안 씀)."""
    fixed = {f["key"] for f in fixes}
    market = [r for r in rows if r.get("level") in ("alarm", "alert") and not _personal(r)
              and not (r.get("event") in ("E2", "E3") and _cal_key(r) in fixed)]
    facts = []
    if fixes:
        f = fixes[0]
        facts.append((f"정정: {f['name']} {f['new']}" + (f", {f['verdict']}" if f["verdict"] else ""),
                      f"{f['at']} 알림 {f['old']}는 틀린 값".strip()))
    seen = set()
    for r in sorted(market, key=lambda r: (r.get("level") != "alarm", r.get("ts", ""))):
        story = (r.get("sent") or {}).get("story") or (r.get("event"), r.get("target"))
        if story not in seen:
            seen.add(story)
            facts.append((_alert_fact(r), ""))
            break
    if us and us.get("name"):
        facts.append((f"미국 휴장({us['name']})", ""))
    if holiday:
        facts.append((holiday, ""))
    if nxt:
        facts.append((nxt, ""))
    if changed:
        facts.append((f"안내 {len(changed)}건, {(changed[0].get('title') or '').split(' · ')[0]}".rstrip(", "), ""))
    facts = [(t, c) for t, c in facts if t and not compose.has_relative_time(t)]
    if not facts:
        return "", ""
    title, companion = facts[0]
    desc = companion or (facts[1][0] if len(facts) > 1 else "")
    return _fit_w(title, TITLE_W), _fit_w(desc, DESC_W)


def kakao_parts(slot: str, ctx, ledger, inv, holiday: str, changed: list | None) -> dict:
    """카톡 한 통 재료 {png, dims, title, desc, rows, spec, flow, us, fixes}. 그림이 실패하면 png=None 이고 행이 그림 칸을 싣는다."""
    from .briefing import _next_event
    now = ctx.now.astimezone(KST)
    today = now.date()
    strip = f"{SLOT_KO[slot]} {_md(now)}({WD[now.weekday()]}) {'15:30' if slot == 'close' else f'{now:%H:%M}'}"
    us = None
    flow_col, flow = _flow_col(slot, ctx, inv, now, today)
    if slot == "morning":
        sp = cards.quote(ctx, "sp500")
        us = us_closed(now, sp[4] if sp else None)
        hero = _index_col(ctx, "sp500", "S&P 500", today, gray=us)
        ref = hero.get("day") if hero else None                    # 행 날짜 꼬리표의 기준 = 주인공(미국 전날 마감)
        side = flow_col or (None if us else _index_col(ctx, "nasdaq", "나스닥", today))
        num_rows = [] if us else [r for r in (None if not flow_col else _num_row(ctx, "nasdaq", "나스닥", ref),
                                              _num_row(ctx, "us10y", "미국 10년", ref)) if r]
    else:
        hero = _index_col(ctx, "kospi", "코스피 오전" if slot == "noon" else "코스피", today)
        ref = today
        side = flow_col or _index_col(ctx, "kosdaq", "코스닥", today)
        num_rows = [r for r in (_num_row(ctx, "kosdaq", "코스닥", ref) if flow_col else None,) if r]
    if flow_col:
        fday = flow.get("day")
        tail = f"({_md(fday)} 확정)" if slot == "morning" and fday and ref and fday != ref else ""
        num_rows += [_fit_row(nm, eok(flow[k2]) + tail) for k2, nm in (("inst", "기관"), ("retail", "개인"))
                     if flow.get(k2) is not None]
    else:
        num_rows.append(("수급", "집계 중"))
    num_rows = num_rows[:4]
    cols = [c for c in (hero, side, _fx_col(ctx, today)) if c]
    spec = {"strip": strip, "cols": [{k2: v for k2, v in c.items() if k2 != "day"} for c in cols]}
    try:
        png = cards.wide_card_png(spec)
    except Exception as e:                                         # noqa: BLE001 — 그림이 죽어도 브리핑은 나간다
        print(f"[v2 brief] 넓은 그림 실패: {type(e).__name__} {str(e)[:120]}")
        png = None
    rows = _ledger_rows(ledger, slot, ctx.now)
    fixes = corrections(ctx, rows)
    nxt = _next_event(slot, ctx, absolute=True, short=True)
    title, desc = kakao_text(rows, fixes, us, holiday, nxt, changed)
    if png is None:                                                # 그림 실패 — 주인공 + 행 다섯(기획서 A안 모양)
        lead = cols[0] if cols else None
        items = [_fit_row(c["label"].split(" ")[0] if len(c["label"]) > 6 else c["label"],
                          " ".join(x for x in (c["big"], c.get("sub") or "") if x)) for c in cols[1:]]
        items = (items + num_rows)[:ITEMS_MAX]
        if lead:
            desc = _fit_w(title, DESC_W) if title else desc
            title = _fit_w(f"{lead['label']} {lead['big']}", TITLE_W)
    else:
        items = num_rows
    return {"png": png, "dims": cards.WIDE["dims"], "title": title, "desc": desc, "rows": items, "spec": spec,
            "flow": bool(flow_col), "us": us, "fixes": fixes, "next": nxt}


# ---------- 만들기 ----------
def build(slot: str, ctx, ledger, holiday: str = "", closed: bool = False, held: list | None = None,
          changed: list | None = None) -> dict:
    """→ briefing.build 와 같은 모양 {title, lines, items, card_png, push, public_push, kakao, …}.
    title · lines · push 는 종전 규칙(원장 · 폰 알림), kakao = 넓은 그림 + 글(카톡만)."""
    from .judges_flow_cal import _flow, _streak
    now = ctx.now.astimezone(KST)
    body, desc = [], ""
    inv = None
    if slot == "morning":
        rows = [quote_row(ctx, t, nm) for t, nm in (("sp500", "S&P 500"), ("nasdaq", "나스닥"), ("usdkrw", "원·달러"),
                                                    ("us10y", "미국 10년"), ("vix", "VIX"))]
        rows = [r for r in rows if r]
        fl = _flow(ctx, "foreign")
        if fl:
            d, r, _v = fl[-1]
            vals = {k2: r.get(k2) for k2 in ("foreign", "inst", "retail")}
            n = _streak([v for *_, v in fl])
            desc = (f"외국인 {n}일째 {'순매도' if fl[-1][2] < 0 else '순매수'} · 5일 누적 "
                    f"{eok(sum(v for *_, v in fl[-5:]))}({_md(d)} 확정)") if n >= 2 else f"{who_line(vals)}({_md(d)} 확정)"
        rels = releases(ctx)
        hero = rows[0] if rows and rows[0]["key"] == "sp500" else None
        fact = f"S&P 500 {_pct1(hero['chg'])}" if hero and hero["chg"] is not None else ""
        others = sorted((r for r in rows[1:] if r["chg"] is not None and r["key"] != "us10y"),
                        key=lambda r: -abs(r["chg"]) / BAR_CAP.get(r["key"], 5))      # 평소 크기 대비 큰 움직임 먼저
        body = [" · ".join(f"{r['name']} {_pct1(r['chg'])}" for r in others[:2]),
                *(f"{r['name']} {_pct1(r['chg'])}" for r in others[:1])]
        if rels:
            r0 = rels[-1]
            body.insert(0, f"{r0['name']} {r0['act']}")
        q = cards.quote(ctx, "sp500")
        us = us_closed(now, q[4] if q else None)
        if us and us.get("name"):                      # 미국 휴장 다음 날 — 지난 숫자를 폰 알림 · 원장 제목에 다시 싣지 않는다(2026-12-11 사용자 결정)
            fact = "미국 휴장"
            body = ([f"{rels[-1]['name']} {rels[-1]['act']}"] if rels else []) + [f"{us['name']} · 마지막 거래 {_md(us['last'])}"]
        title = f"{'휴장일 아침' if closed else '아침'} · {fact}" if fact else ("휴장일 아침" if closed else "아침")
    else:
        kr = [quote_row(ctx, "kospi", "코스피"), quote_row(ctx, "kosdaq", "코스닥"), quote_row(ctx, "usdkrw", "원·달러")]
        kr = [r for r in kr if r]
        inv = k._verified_investor()
        if inv and inv.get("foreign") is not None:
            vals = {k2: inv.get(k2) for k2 in ("foreign", "inst", "retail")}
            tag = "확정" if inv.get("confirmed") else f"잠정 {now:%H:%M}"
            fl = _flow(ctx, "foreign")
            n = _streak([v for *_, v in fl] + [float(vals["foreign"])]) if fl else 0
            desc = who_line(vals) + (f" · 외국인 {n}일째" if n >= 2 else "") + f"({tag})"
        acts = actions(ctx)
        hero = kr[0] if kr and kr[0]["key"] == "kospi" else None
        fact = f"코스피 {_pct1(hero['chg'])}" if hero and hero["chg"] is not None else ""
        title = f"{SLOT_KO[slot]} · {'오전 ' if slot == 'noon' else ''}{fact}" if fact else SLOT_KO[slot]
        kq = next((r for r in kr if r["key"] == "kosdaq"), None)
        f_txt = f"외국인 {eok(inv['foreign'])}" if inv and inv.get("foreign") is not None else ""
        kacts = [a for a in acts if a["market"] == "KOSPI"]
        a_txt = kacts[-1]["kind"] if kacts else ""          # 코스닥 조치는 폰 본문에 안 쓴다(경보에서 뺀 것)
        k_txt = f"코스닥 {_pct1(kq['chg'])}" if kq and kq["chg"] is not None else ""
        body = [*(tomorrow_lines(ctx, now) if slot == "close" else []), " · ".join(x for x in (a_txt, f_txt) if x), " · ".join(x for x in (k_txt, f_txt) if x), f_txt, k_txt]
    kak = kakao_parts(slot, ctx, ledger, inv, holiday, changed)
    nxt = kak["next"]
    p_title, p_body = push_lines(fact, body, slot)
    desc = re.sub(r"(?<![\w.])-(?=\d)", compose.MINUS, desc)
    lines = [desc, "", nxt]
    links = k.card_links(ctx.data, {"morning": "h07", "noon": "h12", "close": "h16"}[slot], False, now)
    return {"title": title, "lines": lines, "items": kak["rows"], "card_png": kak["png"], "held_rows": held or [],
            "changed_rows": list(changed or []), "calendar_lines": [nxt] if nxt else [], "holiday": holiday, "links": links,
            "caption": desc, "card_info": [], "public_title": title, "public_lines": [desc, ""],
            "push": (p_title, p_body), "public_push": (p_title, p_body), "spec": kak["spec"], "kakao": kak}
