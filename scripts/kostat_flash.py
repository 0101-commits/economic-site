# -*- coding: utf-8 -*-
"""국가데이터처 보도자료 → 한국 거시 잎의 「속보」 (갱신 속도 3단계, 2026-12-28 결정 3).

한국은행 통계(ECOS)는 발표 다음 날에야 새 달이 들어온다(소비자물가 · 고용 · 산업활동 모두 약 25시간, 2026-11~12 실측).
보도자료 게시판 본문은 발표 시각에 올라오므로 그 값을 kind=속보 로 먼저 싣고, ECOS 가 오면 확정값으로 바뀐다.
  • 취업자 · 실업률 = 본문 숫자 그대로.
  • 소비자물가 = 지난해 같은 달 지수 × (1 + 전년동월비). 전월비로 셈한 값과 0.15% 넘게 다르면 싣지 않는다.
  • 전산업생산 · 소매판매 = 지난달 지수 × (1 + 전월비).
본문에는 지수 수준이 없다. 직전 이력에 곱하므로 지수 기준년이 바뀐 발표에서도 수준이 튀지 않는다.
알림: 여기서 넣은 값은 일정 행의 실제 값으로 쓰지 않는다(fetch_data.backfill_calendar_actuals 가 is_press 로 거른다).
첫 두 번의 발표에서 맞는지 본 뒤에 켠다.
"""
import copy
import html
import re
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
SOURCE = "국가데이터처 보도자료"
CN_SOURCE = "중국 국가통계국 보도자료"
CN_LIST = "https://www.stats.gov.cn/english/PressRelease/"
FLASH = "속보"
BOARD = "https://mods.go.kr/board.es?mid={mid}&bid={bid}"
BOARDS = {"소비자물가동향": ("a10301040100", 213), "고용동향": ("a10301030200", 210), "산업활동동향": ("a10301080300", 216)}
KEEP_DAYS = 5                # 발표 뒤 이만큼 지나도 ECOS 가 안 오면 더 찾지 않는다
_NUM = r"(\d+(?:\.\d+)?)"


def _plain(text):
    t = re.sub(r"<!--.*?-->|<script.*?</script>", " ", text or "", flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t)))


def _change(t, label):
    """「전월대비 0.3% 하락」 · 「전월대비 0.2%, 전년동월대비 2.8% 각각 상승」 · 「보합」 → 부호 있는 %. 못 읽으면 None."""
    m = re.search(label + r"\s*(?:대비|비)\s*(?:(보합)|" + _NUM + r"\s*%)([^□▣]{0,40})", t)
    if not m:
        return None
    if m.group(1):
        return 0.0
    d = re.search(r"상승|하락|증가|감소", m.group(3))
    return None if not d else float(m.group(2)) * (1 if d.group(0) in ("상승", "증가") else -1)


def parse(kind, text):
    """본문 → {잎: 값 또는 등락률}. 하나라도 못 읽은 항목은 뺀다."""
    t, out = _plain(text), {}
    if kind == "소비자물가동향":
        m = re.search(r"소비자물가지수는([^□]{0,120})", t)
        if m:
            out = {"mom": _change(m.group(1), "전월"), "yoy": _change(m.group(1), "전년동월")}
    elif kind == "고용동향":
        m = re.search(r"▣\s*실업률은\s*" + _NUM + r"\s*%", t)
        e = re.search(r"▣\s*(?:\d{4}년\s*\d{1,2}월\s*)?취업자는\s*([\d,]+)\s*천\s*명", t)
        out = {"unemployment_kr": float(m.group(1)) if m else None,
               "employed_kr": float(e.group(1).replace(",", "")) if e else None}
    else:
        for leaf, head in (("ip_all_kr", r"전산업\s*생산은"), ("retail_kr", r"소매판매는")):
            m = re.search(head + r"([^□]{0,200})", t)
            out[leaf] = _change(m.group(1), "전월") if m else None
    return {k: v for k, v in out.items() if v is not None}


def _shift(ym, months):
    n = int(ym[:4]) * 12 + int(ym[4:6]) - 1 + months
    return f"{n // 12:04d}{n % 12 + 1:02d}"


def values(kind, got, hists, ref):
    """읽은 것 → {잎: 새 값}. ref = 'YYYYMM'. 직전 달이 이력에 없거나 범위를 벗어나면 뺀다."""
    out = {}
    prev = lambda leaf, back=-1: (hists.get(leaf) or {}).get(_shift(ref, back))     # noqa: E731
    if kind == "소비자물가동향":
        a, b = prev("cpi_kr"), prev("cpi_kr", -12)
        if a and b and "mom" in got and "yoy" in got and abs(got["yoy"]) <= 30:
            v = b * (1 + got["yoy"] / 100)
            if abs(v / (a * (1 + got["mom"] / 100)) - 1) <= 0.0015:
                out["cpi_kr"] = round(v, 2)
    elif kind == "고용동향":
        u, e = prev("unemployment_kr"), prev("employed_kr")
        if u is not None and "unemployment_kr" in got and abs(got["unemployment_kr"] - u) <= 2.5:
            out["unemployment_kr"] = got["unemployment_kr"]
        if e and "employed_kr" in got and abs(got["employed_kr"] / e - 1) <= 0.05:
            out["employed_kr"] = got["employed_kr"]
    else:
        for leaf in ("ip_all_kr", "retail_kr"):
            a = prev(leaf)
            if a and leaf in got and abs(got[leaf]) <= 15:
                out[leaf] = round(a * (1 + got[leaf] / 100), 1)
    return out


LEAVES = {"소비자물가동향": ("cpi_kr",), "고용동향": ("unemployment_kr", "employed_kr"), "산업활동동향": ("ip_all_kr", "retail_kr")}


def is_press(leaf):
    return isinstance(leaf, dict) and leaf.get("kind") == FLASH and leaf.get("source") in (SOURCE, CN_SOURCE)


def _body(kind, ref, get):
    """그 달 보도자료 본문. 아직 없으면 None."""
    mid, bid = BOARDS[kind]
    url = BOARD.format(mid=mid, bid=bid)
    title = rf"{int(ref[:4])}년 {int(ref[4:])}월 (?:및 연간 )?{kind}"
    for m in re.finditer(r"list_no=(\d+)[^>]*>(.*?)</a>", get(url), re.S):
        if re.search(rf"(?:^|\s){title}\s*$", _plain(m.group(2))):
            return get(f"{url}&act=view&list_no={m.group(1)}")
    return None


def apply(data, prev, get, now=None, log=print):
    """발표가 지난 일정마다 아직 새 달이 없는 잎에 속보를 싣는다. → 실은 잎 이름 목록."""
    from check_releases import release_due
    now = now or datetime.now(KST)
    today = now.astimezone(KST).date()
    kr = (data.get("economicIndicators") or {}).get("kr") or {}
    old = ((prev or {}).get("economicIndicators") or {}).get("kr") or {}
    done = []
    for name in {x for xs in LEAVES.values() for x in xs}:                 # 확정값이 왔으면 속보와의 차이를 남긴다
        p, leaf = old.get(name), kr.get(name)
        if is_press(p) and isinstance(leaf, dict) and not is_press(leaf) and leaf.get("period") == p.get("period") \
                and leaf.get("value") != p.get("value") and abs(leaf["value"] - p["value"]) <= abs(p["value"]) * 0.02:
            leaf["revised_from"] = {"kind": FLASH, "value": p["value"], "diff": round(leaf["value"] - p["value"], 4)}
    for ev in ((data.get("economicCalendar") or {}).get("events")) or []:
        kind = str(ev.get("name") or "").removeprefix("한국 ")
        if kind not in LEAVES or not ev.get("refPeriod") or not release_due(ev, now):
            continue
        if not 0 <= (today - datetime.strptime(ev["iso"][:10], "%Y-%m-%d").date()).days <= KEEP_DAYS:
            continue
        ref = ev["refPeriod"].replace("-", "")[:6]
        want = [n for n in LEAVES[kind] if isinstance(kr.get(n), dict) and str(kr[n].get("period") or "") < ref]
        for n in [n for n in want if is_press(old.get(n)) and old[n].get("period") == ref]:   # 앞 런이 읽은 것은 다시 묻지 않는다
            kr[n] = copy.deepcopy(old[n])
            want.remove(n)
            done.append(n)
        if not want:
            continue
        try:
            text = _body(kind, ref, get)
        except Exception as e:                       # noqa: BLE001 — 막혀도 ECOS 길은 그대로 돈다
            log(f"[속보] {kind} {ref} 조회 실패: {type(e).__name__}")
            continue
        if text is None:
            log(f"[속보] {kind} {ref} 보도자료 아직 없음")
            continue
        new = values(kind, parse(kind, text), {n: kr[n].get("history") or {} for n in LEAVES[kind] if isinstance(kr.get(n), dict)}, ref)
        for n in want:
            if n not in new:
                log(f"::warning::[속보] {n} {ref} 를 못 읽음 — 통계를 기다린다")
                continue
            leaf = {k: v for k, v in kr[n].items() if k not in ("read", "revised_from", "revisions")}
            kr[n] = {**leaf, "value": new[n], "period": ref, "kind": FLASH, "source": SOURCE, "history": {**(leaf.get("history") or {}), ref: new[n]}}
            done.append(n)
            log(f"[속보] {n} {ref} = {new[n]}")
    return done


_CN_MON = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def parse_cn(text, year, month):
    """영문 본문 → 그 달 소비자물가 전년동월비(%). 누계(From January to …) 문장은 읽지 않는다."""
    m = re.search(rf"In {_CN_MON[month - 1]} {year}, China.{{1,3}}s Consumer Price Index \(CPI\) "
                  rf"(?:(increased|decreased|rose|fell|went up|went down) by {_NUM}%|(remained unchanged|was flat))\s*,?\s*year on year", _plain(text))
    if not m:
        return None
    return 0.0 if m.group(3) else float(m.group(2)) * (1 if m.group(1) in ("increased", "rose", "went up") else -1)


def apply_cn(data, prev, get, now=None, log=print):
    """중국 소비자물가 전년비. OECD 를 거치면 발표 사흘 뒤(12-10 → 12-13)라 국가통계국 영문 글을 먼저 읽는다. 매달 9~20일에만 묻는다."""
    now = (now or datetime.now(KST)).astimezone(KST)
    leaf = ((data.get("economicIndicators") or {}).get("cn") or {}).get("cpi_cn")
    old = (((prev or {}).get("economicIndicators") or {}).get("cn") or {}).get("cpi_cn")
    y, mo = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
    ref = f"{y:04d}-{mo:02d}-01"
    if not isinstance(leaf, dict) or str(leaf.get("period") or "") >= ref or not 9 <= now.day <= 20:
        return False
    if is_press(old) and old.get("period") == ref:
        data["economicIndicators"]["cn"]["cpi_cn"] = copy.deepcopy(old)
        return True
    title = f"Consumer Price Index in {_CN_MON[mo - 1]} {y}"
    link = next((u for u, t in re.findall(r'<a[^>]*href="\./(\d{6}/t\d+_\d+\.html)"[^>]*>(.*?)</a>', get(CN_LIST), re.S) if title in _plain(t)), None)
    if not link:
        log(f"[속보] 중국 소비자물가 {ref[:7]} 글 아직 없음")
        return False
    v = parse_cn(get(CN_LIST + link), y, mo)
    if v is None or abs(v - leaf["value"]) > 3:
        log(f"::warning::[속보] 중국 소비자물가 {ref[:7]} 를 못 읽음({v}) — OECD 를 기다린다")
        return False
    base = {k: x for k, x in leaf.items() if k not in ("read", "revised_from", "revisions")}
    data["economicIndicators"]["cn"]["cpi_cn"] = {**base, "value": v, "period": ref, "kind": FLASH, "source": CN_SOURCE,
                                                  "history": {**(leaf.get("history") or {}), ref: v}}
    log(f"[속보] 중국 소비자물가 {ref[:7]} = {v}")
    return True
