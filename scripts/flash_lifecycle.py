"""8단계 — 장중 시장 폭, 속보·잠정 → 확정 교체 기록, 수정치 추적, 한 카드 두 기간 표식, 두 원천 대조(규칙 4), 한국 GDP 속보·잠정.

보수적 채택 규칙(BUILD_SPEC 3절)을 지킨다: 장중 집계는 알림 문턱에 쓰지 않고(별도 최상위 칸 marketBreadthIntraday,
알림 판정은 읽지 않는다), 거래소 확정이 오면 버리고, 범위 가드를 넘으면 거부한다. 모든 fetch_* 는 실패하면 None.
"""
import re
from datetime import datetime, timedelta, timezone

import requests

KST = timezone(timedelta(hours=9))
NAVER_BREADTH = "https://m.stock.naver.com/api/index/{mk}/integration"
_UA = {"User-Agent": "Mozilla/5.0 (economic-site fetch)"}
BREADTH_MAX = 3000          # 시장 하나 상장 종목 수 상한 — 넘으면 거부(규칙 5)
INTRADAY = "장중"
FLASH_KINDS = ("속보", "잠정")      # 확정이 오면 교체하고 차이를 남기는 꼬리표('1~N일 잠정'은 누계라 비교하지 않는다)
REVISION_CAP = 5
REVISION_KEEP_DAYS = 90
REVISION_REL_LIMIT = 0.2    # 같은 기간 값이 20% 넘게 바뀌면 수정이 아니라 기준 개편·단위 변경으로 보고 기록하지 않는다
CROSS_LIMIT = {"price": 0.1, "amount": 0.5}   # 규칙 4 한도 — 물가 0.1(율은 %p, 지수는 같은 달 수준 차 %), 금액 0.5%
CROSS_STATE = "sourceCross"                   # diagnostics 안 칸 — (잎, 기간)당 #시스템 알림 1회(kindRead 와 같은 방식)
# 한국 GDP 는 한 분기를 속보 → 잠정 두 번 낸다. (나라, 잎, 공식 발표 기록 열쇠 = consensus.OFFICIAL_MAP)
GDP_STAGE = (("kr", "gdp_kr", "kr_gdp_qoq"),)


def in_krx_hours(now):
    """평일 09:00~15:30 KST. 공휴일은 모른다 — 휴장일엔 네이버 값이 직전 마감 그대로라 같은 날짜가 찍히는 쪽이 안전하다."""
    n = now.astimezone(KST)
    return n.weekday() < 5 and (9, 0) <= (n.hour, n.minute) <= (15, 30)


# ── 시장 폭 장중 (네이버 비공식) ─────────────────────────────────────────────
def parse_naver_breadth(doc):
    """integration JSON → {up, down, flat, limitUp, limitDown} 또는 None. 값 모양이 이상하면 None."""
    info = (doc or {}).get("upDownStockInfo")
    if not isinstance(info, dict):
        return None
    try:
        g = lambda k: int(str(info[k]).replace(",", ""))
        out = {"up": g("riseCount") + g("upperCount"), "down": g("fallCount") + g("lowerCount"), "flat": g("steadyCount"),
               "limitUp": g("upperCount"), "limitDown": g("lowerCount")}
    except (KeyError, ValueError):
        return None
    total = out["up"] + out["down"] + out["flat"]
    if min(out["up"], out["down"], out["flat"]) < 0 or not 0 < total <= BREADTH_MAX:
        return None
    return out


def fetch_naver_breadth(mk, get=requests.get):
    try:
        r = get(NAVER_BREADTH.format(mk=mk), timeout=15, headers=_UA)
        r.raise_for_status()
        return parse_naver_breadth(r.json())
    except Exception:
        return None


def apply_intraday_breadth(data, now=None, get=requests.get, log=print):
    """장중(평일 09:00~15:30)에만 marketBreadthIntraday 를 채운다. 거래소 확정(marketBreadth)의 기준일이 장중 집계일 이상이면
    장중 칸을 지운다. 장 밖에서는 새로 받지 않는다. 알림 판정은 이 칸을 읽지 않는다(규칙 6)."""
    now = now or datetime.now(KST)
    today = now.astimezone(KST).strftime("%Y-%m-%d")
    final = data.get("marketBreadth") or {}
    old = data.get("marketBreadthIntraday") or {}
    if old and any(str((final.get(mk) or {}).get("as_of") or "") >= str(v.get("as_of") or "9")
                   for mk, v in old.items() if isinstance(v, dict)):
        data.pop("marketBreadthIntraday", None)     # 확정이 같은 날 이상으로 왔다 — 장중 값 폐기
        old = {}
    if not in_krx_hours(now):
        return None
    out = {}
    for mk in ("kospi", "kosdaq"):
        b = fetch_naver_breadth(mk.upper(), get)
        if b and str((final.get(mk) or {}).get("as_of") or "") < today:
            out[mk] = {**b, "as_of": today, "kind": INTRADAY, "source": "네이버 증권(비공식)",
                       "at": now.astimezone(KST).isoformat(timespec="minutes")}
    if out:
        data["marketBreadthIntraday"] = out
        log("[네이버] 장중 등락 종목 수 " + ", ".join("%s %d/%d" % (k, v["up"], v["down"]) for k, v in out.items()))
    return out or None


# ── 속보·잠정 교체와 수정치 추적 (경제 지표 잎 일괄) ─────────────────────────
def _leaves(data):
    for cc, block in ((data or {}).get("economicIndicators") or {}).items():
        if isinstance(block, dict):
            for name, leaf in block.items():
                if isinstance(leaf, dict) and "value" in leaf:
                    yield cc, name, leaf


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _rel_ok(a, b):
    return a is not None and b is not None and (a == b or (a != 0 and abs(b - a) / abs(a) <= REVISION_REL_LIMIT))


def _revision_entries(prev_leaf, leaf, at):
    """같은 기간 값이 달라진 경우만. 마지막 기간(value)과 history 의 최근 3개 기간(고용 전월 수정 등)."""
    out = []
    ph, nh = prev_leaf.get("history"), leaf.get("history")
    pairs = []
    # 진행 중인 달(partial: BOJ 콜금리 이번 달 평균)은 매 런 값이 움직인다 — 수정이 아니다. 직전이 진행 중이던 달은 확정값으로 바뀌어도 같다.
    skip = {p for p in (prev_leaf.get("period") if prev_leaf.get("partial") else None,
                        leaf.get("period") if leaf.get("partial") else None) if p}
    if prev_leaf.get("period") == leaf.get("period") and leaf.get("period") not in skip:
        pairs.append((leaf.get("period"), _num(prev_leaf.get("value")), _num(leaf.get("value"))))
    if isinstance(ph, dict) and isinstance(nh, dict):
        for k in sorted(nh)[-3:]:
            if k in ph and k != leaf.get("period") and k not in skip:
                pairs.append((k, _num(ph[k]), _num(nh[k])))
    for per, a, b in pairs:
        if a is not None and b is not None and a != b and _rel_ok(a, b):
            out.append({"period": per, "from": a, "to": b, "at": at})
    return out


_YM = re.compile(r"^\d{4}-\d{2}")


def keep_newer_periods(data, prev, now=None):
    """보수적 규칙 2 — 거시 잎의 기간이 직전 빌드보다 앞이면 직전 잎을 그대로 잇는다(더 새 기간만 덮는다).
    한은 ECOS 는 일일 런에만 도는데 매시 런이 FRED 국제 계열(IMF 중계 외환보유액 9월)을 받아 ECOS 가 실은 11월을
    덮었다(12-04 12:10 KST). 대체 원천이 빠진 런의 늦은 값(EFFR 대신 FEDFUNDS, 속보 대신 FRED 확정)도 같은 길이다.
    원천이 다를 때만 막는다 — 같은 원천의 실시간 값은 기간 표기가 수집일이라 하루씩 오락가락한다(달러 인덱스 12-03 ↔ 12-04).
    두 기간이 모두 'YYYY-MM…' 꼴이고 직전 기간이 오늘 이하일 때만 막는다(미래 기간은 틀린 값이라 고쳐지게 둔다).
    data.json 에 새 칸을 만들지 않는다 — 막은 잎 이름 목록을 돌려주고 로그만 남긴다."""
    today = (now or datetime.now(KST)).astimezone(KST).strftime("%Y-%m-%d")
    pei = (prev or {}).get("economicIndicators") or {}
    kept = []
    for cc, name, leaf in list(_leaves(data)):
        p = (pei.get(cc) or {}).get(name)
        if not isinstance(p, dict) or "value" not in p:
            continue
        np_, op = str(leaf.get("period") or ""), str(p.get("period") or "")
        if leaf.get("source") != p.get("source") and _YM.match(np_) and _YM.match(op) and np_ < op <= today:
            data["economicIndicators"][cc][name] = p
            kept.append("%s.%s %s<%s" % (cc, name, np_, op))
    return kept


# ── 규칙 4 — 두 원천 대조 ─────────────────────────────────────────────────────
def cross_pair(leaf, alt):
    """잎과 같은 런에 받은 다른 원천(alt) 한 쌍 → (기간, 잎 값, 다른 원천 값, 차이, 한도) 또는 None(견줄 것 없음 — 조용히 통과).
    같은 기간 + 같은 종류만: 잎의 원천이 alt 가 견주려던 원천(against)이어야 하고, 꼬리표 달린 큰 숫자 기간(속보 · 잠정)과
    진행 중인 달(partial), 일별 값(월평균 노드 위 일별 끝 값)은 확정 원천과 견주지 않는다. 비교 기간 = 둘 다 가진 가장 새 기간."""
    if (not isinstance(leaf, dict) or leaf.get("source") != alt.get("against") or leaf.get("partial")
            or leaf.get("kind") == "일별" or "monthly_avg" in leaf or alt.get("kind") not in (None, "확정")):
        return None
    lh, ah = leaf.get("history") or {}, alt.get("history") or {}
    if not isinstance(lh, dict) or not isinstance(ah, dict):
        return None
    skip = leaf.get("period") if leaf.get("kind") else None
    common = [k for k in lh if k in ah and k != skip and _num(lh[k]) is not None and _num(ah[k]) is not None]
    if not common:
        return None
    per = max(common)
    a, b = _num(lh[per]), _num(ah[per])
    if alt.get("scale") == "rate":
        diff = abs(a - b)                       # 율끼리 = %p
    elif b:
        diff = abs(a / b - 1) * 100             # 지수 수준 · 금액 = 상대 %
    else:
        return None
    return per, a, b, round(diff, 4), CROSS_LIMIT[alt.get("family") or "price"]   # 부동소수 끝자리로 한도에 걸리지 않게 반올림 뒤 비교


def _system(msg, title):
    try:
        import notify_discord
        return bool(notify_discord.system(msg, title=title))
    except Exception:
        return False


def cross_check(data, prev, alts, now=None, log=print, send=None):
    """보수적 규칙 4 — 같은 런에 두 원천을 모두 받은 잎만 같은 기간 값을 견준다. 한도를 넘으면 직전 빌드 잎을 그대로 잇고
    (앞 값 유지) #시스템에 알린다. 같은 (잎, 기간)은 한 번만 알리고, 다시 맞으면 「회복」 한 줄. 상태는 diagnostics.sourceCross
    (새 자료 파일 없음). alts = 수집 쪽이 덮기 전에 남긴 다른 원천 [{cc, name, against, source, family, scale, kind, history}].
    이번 런에 견줄 쌍이 없으면(매시 런은 거시를 건너뛴다) 아무것도 판정하지 않고 직전 상태를 잇는다. → 앞 값을 유지한 잎 목록."""
    now = now or datetime.now(KST)
    at = now.astimezone(KST).isoformat(timespec="minutes")
    send = send or _system
    ei = data.setdefault("economicIndicators", {})
    pei = (prev or {}).get("economicIndicators") or {}
    cutoff = (now - timedelta(days=REVISION_KEEP_DAYS)).astimezone(KST).isoformat(timespec="minutes")
    st = {k: v for k, v in ((((prev or {}).get("diagnostics") or {}).get(CROSS_STATE)) or {}).items()
          if isinstance(v, dict) and str(v.get("at") or "") >= cutoff}
    held = []
    for alt in alts or []:
        cc, name = alt.get("cc"), alt.get("name")
        key = "%s.%s" % (cc, name)
        leaf = (ei.get(cc) or {}).get(name)
        r = cross_pair(leaf, alt)
        if r is None:
            continue
        per, a, b, diff, lim = r
        unit = "%p" if alt.get("scale") == "rate" else "%"
        rec = st.get(key)
        if diff <= lim:
            if rec and rec.get("alertedAt"):
                send("%s %s 두 원천이 다시 맞음 (%s %s, %s %s)" % (key, per[:7], leaf.get("source"), a, alt.get("source"), b),
                     "✅ 회복")
            st.pop(key, None)
            continue
        p = (pei.get(cc) or {}).get(name)
        if isinstance(p, dict) and "value" in p:
            ei[cc][name] = p
            held.append(key)
        if not rec or rec.get("period") != per:
            rec = {"period": per, "since": at}
        rec.update({"a": a, "b": b, "srcA": leaf.get("source"), "srcB": alt.get("source"), "diff": diff,
                    "limit": lim, "unit": unit, "at": at, "held": key in held})
        log("[규칙4] %s %s 두 원천 차이 %s%s > 한도 %s%s (%s %s, %s %s)%s" % (
            key, per[:7], diff, unit, lim, unit, rec["srcA"], a, rec["srcB"], b, " — 직전 값 유지" if key in held else ""))
        if not rec.get("alertedAt") and send(
                "%s %s 같은 기간 값이 두 원천에서 다름: %s %s, %s %s (차이 %s%s, 한도 %s%s). %s" % (
                    key, per[:7], rec["srcA"], a, rec["srcB"], b, diff, unit, lim, unit,
                    "직전 값을 유지합니다." if key in held else "직전 값이 없어 새 값을 둡니다."),
                "⚙️ 두 원천 대조 어긋남"):
            rec["alertedAt"] = at
        st[key] = rec
    if st:
        data.setdefault("diagnostics", {})[CROSS_STATE] = st
    return held


# ── 한국 GDP 속보 → 잠정 ─────────────────────────────────────────────────────
def _official_releases(data, key, ref):
    """공식 발표 기록(economicCalendar.officialHistory)에서 그 분기(ref)로 매겨지는 발표일 목록(오름차순).
    발표일 → 기준 분기 규칙은 read_values.ref_of_release(발표 10일 전까지 끝난 마지막 분기)를 그대로 쓴다 — 발표일을 코드에 적지 않는다."""
    import read_values
    rows = ((((data.get("economicCalendar") or {}).get("officialHistory") or {}).get("series") or {}).get(key)) or []
    out = []
    for o in rows:
        try:
            if read_values.ref_of_release(o["q"], "Q", 0, "South Korea", key) == ref:
                out.append(str(o["q"])[:10])
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(out)


def tag_gdp_stage(data, prev, now=None):
    """한국 GDP 잎에 kind 속보 · 잠정을 단다(ECOS 는 발표 단계를 주지 않는다). 발표일을 적어 두지 않고 확인 가능한 신호만 쓴다:
    - 잠정: 공식 발표 기록에 같은 분기 발표가 두 번 이상 있음(두 번째 = 잠정) · 같은 기간 값이 바뀜(수정) · 직전이 이미 잠정.
    - 속보: 같은 원천에서 새 분기가 처음 나타남 · 직전이 속보이고 신호 없음.
    - 그 밖(첫 등장 기록이 없는 분기, 직전 빌드 없음): 꼬리표 없음.
    속보 → 잠정에서 값이 바뀌었으면 revised_from{kind 속보}. track_lifecycle 앞에서 돌아야 한다 — ECOS 가 매 런 꼬리표 없는 새 잎을
    만들어, 그대로 두면 직전 속보와 견줘 「확정 교체(차이 0)」로 잘못 기록한다. → 꼬리표를 단 잎 수."""
    import read_values
    at = (now or datetime.now(KST)).astimezone(KST).isoformat(timespec="minutes")
    n = 0
    for cc, name, key in GDP_STAGE:
        leaf = ((data.get("economicIndicators") or {}).get(cc) or {}).get(name)
        p = ((((prev or {}).get("economicIndicators") or {}).get(cc)) or {}).get(name)
        if not isinstance(leaf, dict) or "value" not in leaf:
            continue
        ref = read_values.ref_of_key(leaf.get("period") or "", "Q")
        pref = read_values.ref_of_key(p.get("period") or "", "Q") if isinstance(p, dict) else None
        if not ref:
            continue
        src_same = isinstance(p, dict) and p.get("source") == leaf.get("source")
        same = src_same and pref == ref
        pk = p.get("kind") if same else None
        a, b = (_num(p.get("value")), _num(leaf.get("value"))) if same else (None, None)
        changed = a is not None and b is not None and a != b
        if len(_official_releases(data, key, ref)) >= 2 or changed or pk == "잠정":
            kind = "잠정"
        elif (src_same and pref and pref < ref) or pk == "속보":
            kind = "속보"
        else:
            continue
        leaf["kind"] = kind
        if kind == "잠정" and pk == "속보" and changed and _rel_ok(a, b) and "revised_from" not in leaf:
            leaf["revised_from"] = {"kind": "속보", "value": p["value"], "diff": round(b - a, 4), "at": at}
        n += 1
    return n


def track_lifecycle(data, prev, now=None):
    """직전 빌드(prev)와 비교해 잎마다 (1) 속보·잠정 → 확정 교체 시 revised_from, (2) 같은 기간 값 변경 시 revisions 를 남긴다.
    원천(source)이 바뀐 잎은 비교하지 않는다(기준 개편 오인 방지). 바뀐 잎 수를 돌려준다."""
    at = (now or datetime.now(KST)).astimezone(KST).isoformat(timespec="minutes")
    cutoff = ((now or datetime.now(KST)) - timedelta(days=REVISION_KEEP_DAYS)).astimezone(KST).isoformat(timespec="minutes")
    pei = (prev or {}).get("economicIndicators") or {}
    changed = 0
    for cc, name, leaf in _leaves(data):
        p = (pei.get(cc) or {}).get(name)
        if not isinstance(p, dict) or "value" not in p:
            continue
        keep = [r for r in (p.get("revisions") or []) if str(r.get("at") or "") >= cutoff]
        new = []
        if p.get("source") == leaf.get("source"):
            new = [r for r in _revision_entries(p, leaf, at) if r not in keep]
            pk = p.get("kind")
            if (pk in FLASH_KINDS and p.get("period") == leaf.get("period") and leaf.get("kind") not in FLASH_KINDS
                    and "revised_from" not in leaf):
                a, b = _num(p.get("value")), _num(leaf.get("value"))
                if _rel_ok(a, b):
                    leaf["revised_from"] = {"kind": pk, "value": p["value"], "diff": round(b - a, 4), "at": at}
                    new = []    # 속보 → 확정은 revised_from 이 기록한다 — 수정 목록에 또 넣지 않는다
        if "revised_from" not in leaf and p.get("revised_from") and p.get("period") == leaf.get("period"):
            leaf["revised_from"] = p["revised_from"]
        revs = (keep + new)[-REVISION_CAP:]
        if revs:
            leaf["revisions"] = revs
        changed += bool(new)
    return changed


# ── 한 카드 두 기간 ──────────────────────────────────────────────────────────
def chart_period_gap(leaf):
    """큰 숫자 기간(period)과 차트 마지막 칸 기간이 다르면 True — 화면이 마지막 칸을 점선으로 그리는 신호."""
    hist = leaf.get("history") if isinstance(leaf, dict) else None
    if not isinstance(hist, dict) or not hist or not leaf.get("period"):
        return False
    return str(leaf["period"])[:7] != max(str(k) for k in hist)[:7]


def flag_chart_gaps(data):
    n = 0
    for _cc, _name, leaf in _leaves(data):
        if chart_period_gap(leaf):
            leaf["chartPeriodGap"] = True
            n += 1
        else:
            leaf.pop("chartPeriodGap", None)
    return n


def apply_all(data, prev, now=None, get=requests.get, log=print, alts=None, send=None):
    """fetch_data.main 이 거시 병합이 끝난 뒤 한 번 부른다. 각 단계는 독립이며 실패해도 기존 값을 건드리지 않는다.
    차례: 기간 되돌림 막기 → 두 원천 대조(앞 값 유지) → GDP 단계 꼬리표 → … → 속보·수정 추적. 앞 두 단계가 직전 잎을 되살리므로
    추적보다 먼저 돌아야 되살린(거부한) 값이 수정 기록에 들어가지 않는다. alts = direct_sources.apply_all 이 돌려준 다른 원천."""
    for fn, label in ((lambda: [log(f"[8단계] 기간 되돌림 막음(직전 잎 유지): {k}") for k in keep_newer_periods(data, prev, now)],
                       "기간 되돌림 막기"),
                      (lambda: cross_check(data, prev, alts, now, log, send), "두 원천 대조"),
                      (lambda: tag_gdp_stage(data, prev, now), "GDP 속보·잠정"),
                      (lambda: apply_intraday_breadth(data, now, get, log), "장중 시장 폭"),
                      (lambda: track_lifecycle(data, prev, now), "속보·수정 추적"),
                      (lambda: flag_chart_gaps(data), "두 기간 표식")):
        try:
            fn()
        except Exception as e:
            log(f"[8단계] {label} 오류(건너뜀): {e}")
