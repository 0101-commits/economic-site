"""push 재시도 시 origin 의 더 새로운 시세를 되돌리지 않도록 data.json 을 병합한다.

사용: python scripts/merge_newer.py <run.json> <origin.json> <out.json> [<run data_meta.json>]
규칙: run.json 이 기준. 시세 잎(indices/fx/commodities)은 잎마다 (기간 as_of, 원천 시각 srcAt) 로 비교한다(점검 판 3 6단계).
  - 둘 다 기간이 있고 다르면 새 기간, 아니면 둘 다 원천 시각이 있으면 새 시각 쪽(같으면 run). origin 이 stale 이면 run 유지.
  - 시각을 모르는 잎은 주인 표(LIGHT_OWNED)로 — 이 런이 그 잎의 주인이면 run, 아니면 origin.lastUpdated 가 더 새로울 때 origin.
    종전엔 origin.lastUpdated 가 새로우면 stale 아닌 잎을 통째 origin 것으로 바꿔, 매시 런만 받는 시세 11종(브렌트 등)의
    새 값이 경량 런이 실어 나른 옛 값으로 되돌아갔다(12-03 21:30~12-04 07:12 멈춤, 메모리 시험 새 브렌트 90.5 → 91.33).
  - history: 끝 칸 종가는 시세 잎을 이긴 쪽을 따른다. origin 의 더 뒤 날짜 칸은 그 시장 거래일(market_dates) 이하만 잇는다 —
    장 열리기 전 칸(S&P 「12-04」 7,373.88 이 00:10~06:10 고정)을 다시 늘리지 않는다. 거래소 지수는 run 의 장 전 칸도 지운다.
  - lastUpdated = 둘 중 큰 값, data_meta.json(out 옆)도 맞춰 다시 쓴다
토스 스냅샷 블록은 잎 단위가 아니라 자기 타임스탬프가 더 큰 쪽을 채택한다.
어떤 예외에도 run.json 을 그대로 out 에 쓰고 exit 0 (푸시가 막히면 안 된다).
"""
import copy
import json
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone

import market_dates
import naver_kr

SPOT = ("indices", "fx", "commodities")
HIST_SPOT = ("indices", "fx", "commodities")
# 블록 → 타임스탬프 필드 (토스 스냅샷 유래 + 종목 기사 · 이유 줄 — 경량 런 재시도가 풀 런의 새 이유 줄을 옛것으로 되돌리지 않게)
SNAP = {"stockFlows": "generatedAt", "rankingsKr": "as_of",
        "marketCalendarKr": "generatedAt", "investorTrading": "lastFetched",
        "stockNews": "asOf", "stockReasons": "asOf",
        # AI 요약 — 경량 런 재시도가 풀 런의 새 회차를 옛 요약으로 되돌리면 briefs/ 와 home.brief 가 갈린다(PR #170 검토)
        "aiBriefing": "generatedAt",
        "news": "lastFetched"}          # 풀 런과 장중 경량 런(20분마다)이 함께 쓴다 — 더 새로 받은 쪽
# rankingsKr 안의 KRX 4목록(2026-10) — 토스 칸과 원천·날짜가 달라 맨 위 as_of(토스 거래일)로 같이 고르면 안 된다
KRX_RANK = ("marketCap", "volume", "high52", "low52")
# 잎 주인 표(점검 판 3 6단계) — 시세 잎마다 주인 수집 하나 + 보조 하나. 경량 런(5분)이 주인인 잎 = 아래(fetch_data._LIGHT_* 와
# 교차 환율), 보조 = 매시 풀 런. 나머지 시세 잎은 매시 풀 런이 주인이고 보조가 없다 — 경량 런은 직전 data.json 의 그 잎을
# 실어 나를 뿐 쓰지 않는다(재시도 병합에서 주인 아닌 쪽 값이 이기면 안 된다). test_merge_newer 가 fetch_data 와 같은지 본다.
LIGHT_OWNED = {
    "indices": ("KOSPI", "KOSDAQ", "SP500", "NASDAQ", "SOX"),
    "fx": ("USDKRW", "EURUSD", "USDJPY", "EURKRW", "JPYKRW"),
    "commodities": ("WTI", "Gold", "Silver", "Copper", "NatGas", "Wheat", "Corn", "Soybean"),
}


# 맨 위 칸 주인 표(점검 판 3 6단계) — 경량 런(fetch_data.build_light_data · _light_toss · run_light_build)이 실제로 쓰는 칸.
# 시세 3블록(SPOT) · 토스 블록(SNAP) · lastUpdated 밖에서 경량 런이 쓰는 칸은 이것뿐이다(test_p3a_sync 가 경량 빌드를 돌려 확인).
# 나머지 맨 위 칸(economicIndicators · yieldCurve · marketBreadthIntraday · 뉴스 …)의 주인은 풀 · 일일 런 — 경량 런 재시도는
# 그 칸을 origin 에서 받는다. 종전엔 run 을 바탕으로 해, 일일 런(11:35:54)이 넣은 일본 도쿄 물가 · 장중 시장 폭이 그 뒤 경량 런
# (옛 data.json 으로 시작, lastUpdated 11:38:47)의 재시도 병합으로 지워졌다(2026-12-04 72b7e7b1e → c8e34c2d8).
LIGHT_TOP = frozenset({"stockMovers", "etfMovers", "marketHalts"})
# 나눠 쓰는 사전 — 경량 런 몫 항목만 run, 나머지는 origin
LIGHT_SOURCES = ("stockMovers", "etfMovers", "rankingsKr", "stockFlows", "indices_kr_live")   # 이름 그대로 또는 「이름.」 으로 시작
LIGHT_DIAG = frozenset({"toss", "stockMoversSource", "etfMoversSource", "krxLoggedIn", "krxLoginTrace", "kindRead"})
SHARED = {"sources": lambda k: any(k == p or k.startswith(p + ".") for p in LIGHT_SOURCES),
          "diagnostics": lambda k: k in LIGHT_DIAG}


def take_full_owned(run, origin):
    """경량 런 재시도 — 주인이 풀 · 일일 런인 맨 위 칸을 origin 것으로(origin 에만 있는 칸은 더하고, origin 이 뺀 칸은 뺀다).
    origin 은 이 런이 시작할 때 받은 data.json 위에 그 뒤 푸시가 쌓인 것이라 경량 런이 쓰지 않는 칸은 늘 origin 이 같거나 새롭다
    (lastUpdated 로 가르지 않는다 — 경량 런의 시세 시각이 일일 런보다 늦어도 일일 런 칸은 일일 런 것이 맞다). → 바꾼 칸 목록."""
    keep = set(SPOT) | set(SNAP) | LIGHT_TOP | set(SHARED) | {"history", "lastUpdated", "historyVersion"}
    changed = []
    for k in set(run) | set(origin):
        if k in keep:
            continue
        if k in origin:
            if run.get(k) != origin[k]:
                run[k] = origin[k]
                changed.append(k)
        elif k in run:
            run.pop(k)
            changed.append(k)
    for k, light_owned in SHARED.items():
        r, o = run.get(k), origin.get(k)
        if not isinstance(o, dict):
            continue
        r = r if isinstance(r, dict) else {}
        merged = {e: v for e, v in o.items() if not light_owned(e)}
        merged.update({e: v for e, v in r.items() if light_owned(e)})
        if merged != r:
            changed.append(k)
        run[k] = merged
    oh = origin.get("history")
    if isinstance(oh, dict) and run.get("history") != oh:
        run["history"] = json.loads(json.dumps(oh))          # 이력도 경량 런은 쓰지 않는다 — 끝 칸은 아래 reconcile 이 시세로 맞춘다
        changed.append("history")
    return sorted(changed)


def fresher_flow_today(kept, other):
    """오늘 수급 행만은 포털에서 더 늦게 받은 쪽(portalFetchedAt)의 것을 쓴다 → 새 블록(바꿀 것이 없으면 kept 그대로).

    블록 주인은 lastFetched 로 고르는데, 경량 런은 오늘 행만 새로 받고 그 시각을 올리지 않는다. 그래서 전체 런이 끝날 때마다
    오늘 수급이 몇 분 전 값으로 되돌아갔다. 지난 날 행은 그대로 블록 주인 것이다."""
    at = other.get("portalFetchedAt")
    if not _newer(at, kept.get("portalFetchedAt")):
        return kept
    day, out, n = str(at)[:10], dict(kept), 0
    for name in (None, "kosdaq"):
        k, o = (kept, other) if name is None else (kept.get(name), other.get(name))
        if not isinstance(k, dict) or not isinstance(o, dict) or not k.get("daily") or not o.get("daily"):
            continue
        last, new = k["daily"][-1], o["daily"][-1]
        if new.get("date") != day or str(last.get("date")) > day:
            continue
        rows = (k["daily"][:-1] if last.get("date") == day else k["daily"]) + [new]
        if name is None:
            out["daily"] = rows
            n += 1
        else:
            out[name] = dict(k, daily=rows)
    if n:
        out["portalFetchedAt"] = at
    return out


PART = os.path.join("parts", "light.json")     # 경량 런 몫만 담은 파일(저장소 상대 경로)
_LIGHT_BLOCKS = ("stockFlows", "marketCalendarKr", *sorted(LIGHT_TOP))      # 경량 런이 통째로 쓰는 칸


def _kr_live(d):
    """경량 런이 네이버로 채운 국내 순위 · 국내 금(naver_kr) — 거래소 칸과 섞이지 않게 따로 싣는다."""
    rk = d.get("rankingsKr") if isinstance(d.get("rankingsKr"), dict) else {}
    out = {k: rk[k] for k in naver_kr.KEYS if (rk.get(k) or {}).get("src") == naver_kr.SRC}
    g = (d.get("commodities") or {}).get("GoldKRW") or {}
    return {**out, **({"GoldKRW": g} if g.get("src") == naver_kr.SRC and not g.get("stale") else {})}


def light_part(d):
    """data.json 에서 경량 런이 주인인 것만 → 작성자별 파일(parts/light.json) 내용. with_light 의 반대."""
    part = {"at": d.get("lastUpdated")}
    for cat, syms in LIGHT_OWNED.items():
        part[cat] = {s: d[cat][s] for s in syms if s in (d.get(cat) or {})}
    part.update({k: d[k] for k in _LIGHT_BLOCKS if k in d})
    if isinstance(d.get("rankingsKr"), dict):
        part["rankingsKr"] = {k: v for k, v in d["rankingsKr"].items() if k not in KRX_RANK}
    if _kr_live(d):
        part["krLive"] = _kr_live(d)
    for k, mine in SHARED.items():
        part[k] = {e: v for e, v in (d.get(k) or {}).items() if mine(e)}
    inv = d.get("investorTrading") or {}
    news = d.get("news")
    if isinstance(news, dict) and news.get("by") == "light":      # 풀 런이 받은 뉴스는 싣지 않는다(파일만 커진다)
        part["news"] = news
    if inv.get("portalFetchedAt") and inv.get("daily"):
        part["investorTrading"] = {"portalFetchedAt": inv["portalFetchedAt"], "daily": inv["daily"][-1:],
                                   "kosdaq": {"daily": ((inv.get("kosdaq") or {}).get("daily") or [])[-1:]}}
    return part


def with_light(base, part):
    """전체 런 본 위에 경량 런 몫을 얹은 새 본. 경량 런이 쓰지 않는 칸은 base 그대로다."""
    out = copy.deepcopy(base)
    for cat in LIGHT_OWNED:
        out.setdefault(cat, {}).update(part.get(cat) or {})
    out.update({k: part[k] for k in _LIGHT_BLOCKS if k in part})
    if isinstance(part.get("rankingsKr"), dict):
        krx = {k: v for k, v in (out.get("rankingsKr") or {}).items() if k in KRX_RANK}
        out["rankingsKr"] = {**part["rankingsKr"], **krx}
    for k, v in (part.get("krLive") or {}).items():          # 기준일이 늦은 쪽, 같은 날이면 거래소 확정치
        blk = out.setdefault("commodities" if k == "GoldKRW" else "rankingsKr", {})
        blk[k] = naver_kr.newer(blk.get(k), v)
    for k, mine in SHARED.items():
        if k in part:
            out[k] = {**{e: v for e, v in (out.get(k) or {}).items() if not mine(e)}, **part[k]}
    if isinstance(out.get("investorTrading"), dict) and isinstance(part.get("investorTrading"), dict):
        out["investorTrading"] = fresher_flow_today(out["investorTrading"], part["investorTrading"])
    if isinstance(part.get("news"), dict) and _newer(part["news"].get("lastFetched"), (out.get("news") or {}).get("lastFetched")):
        out["news"] = part["news"]
    if part.get("at"):
        out["lastUpdated"] = part["at"]
    return out


def write_part(d, root="."):
    path = os.path.join(root, PART)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = json.dumps(light_part(d), ensure_ascii=False, separators=(",", ":"))
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _read_part(root):
    try:
        with open(os.path.join(root, PART), encoding="utf-8") as f:
            part = json.load(f)
        return part if isinstance(part, dict) and part.get("at") else None
    except (OSError, ValueError):
        return None


_UNDATED = ("stockMovers", "etfMovers", "marketHalts")


def merge_parts(run, origin, part, this_run):
    """재시도 병합 — 경량 런은 원격 본 위에 자기 몫만 얹고, 전체 런은 종전 병합 뒤 원격의 경량 몫을 한 번 더 견준다.
    part 가 없거나 이 런 것이 아니면(옛 코드가 만든 커밋) 종전 병합 그대로."""
    if this_run == "light":
        if part and part["at"] == run.get("lastUpdated"):
            if _newer(origin.get("lastUpdated"), part["at"]):      # 늦게 저장하는 옛 런 — 시각이 없는 통째 칸은 원격이 새것이다
                part = {k: v for k, v in part.items() if k not in _UNDATED}
                if isinstance(part.get("sources"), dict):
                    part["sources"] = {**part["sources"], **{k: v for k, v in (origin.get("sources") or {}).items()
                                                             if k.split(".")[0] in _UNDATED}}
            run = with_light(origin, part)
        return merge(run, origin, "light")
    out = merge(run, origin, "full")
    return merge(out, with_light(out, part), "full") if part else out


def owner(cat, sym):
    """시세 잎의 (주인, 보조) 수집."""
    return ("light", "full") if sym in LIGHT_OWNED.get(cat, ()) else ("full", None)


def _ts(v):
    try:
        s = str(v)
        if s.endswith(" KST"):                            # aiBriefing.generatedAt 「2026-10-14 14:22 KST」
            s = s[:-4]
        d = datetime.fromisoformat(s)
        return d.timestamp() if d.tzinfo else d.replace(tzinfo=None).timestamp() - 9 * 3600  # KST 가정
    except Exception:
        return None


def _newer(a, b):
    """a 가 b 보다 확실히 새로우면 True."""
    ta, tb = _ts(a), _ts(b)
    return ta is not None and (tb is None or ta > tb)


def _leaf_key(leaf):
    """잎 비교 열쇠 (기간, 원천 시각 epoch). 모르면 None."""
    t = market_dates.parse_ts(leaf.get("srcAt"))
    return (str(leaf["as_of"])[:10] if leaf.get("as_of") else None), (t.timestamp() if t else None)


# 원천 시각이 원천마다 뜻이 달라(토스 스냅샷 = 수집 시각, 네이버 · 야후 = 체결 시각) 시각끼리 비교하면 안 되는 잎.
# 2026-12-04 코스피 23:58 「20:15:00 · +3.17%」(토스 수집 시각) → 00:01 「20:05:40 · +3.45%」(네이버, 공식 전날 종가 기준)는
# 시각만 보면 거꾸로지만 값은 뒤의 것이 맞았다 — 이 잎은 주인 표로만 고른다(원천 순서는 수집기가 네이버 > 토스로 정한다).
MIXED_SRC = {("indices", "KOSPI"), ("indices", "KOSDAQ")}


def origin_leaf_wins(r, o, origin_newer, this_run, cat, sym, strict=False):
    """시세 잎 하나 — origin 잎을 채택할지. 기간 → 원천 시각 → 주인 표 순(점검 판 3 2 · 6단계).
    strict = 기간 · 원천 시각으로 확실히 더 새로울 때만(주인 표 폴백 없음) — 풀 런이 직전 data.json 과 비교할 때."""
    if not isinstance(o, dict) or o.get("stale"):
        return False
    if not isinstance(r, dict):
        return origin_newer and not strict
    (rp, rt), (op, ot) = _leaf_key(r), _leaf_key(o)
    if rp and op and rp != op:
        return op > rp
    if rt is not None and ot is not None and (cat, sym) not in MIXED_SRC:
        return ot > rt
    if strict:
        return False
    own, backup = owner(cat, sym)
    if this_run == own:
        return False                  # 주인 런의 값 — 이 런이 막 받은 것
    if this_run == backup:
        return origin_newer           # 보조 런 — 그사이 주인 런이 올린 값이면 그것
    return True                       # 주인도 보조도 아님 — 직전 data.json 을 실어 나른 것이라 origin(주인이 올린 값)이 옳다


def keep_newer_leaves(run, origin, this_run="full", strict=False):
    """시세 잎만 잎 단위로 고른다 → origin 에서 가져온 (갈래, 이름) 목록. 풀 런이 직전 data.json 과 비교할 때도 쓴다
    (strict — 같은 원천 시각으로 더 새로운 직전 잎만 잇는다)."""
    origin_newer = _newer(origin.get("lastUpdated"), run.get("lastUpdated"))
    took = []
    for k in SPOT:
        r, o = run.get(k), origin.get(k)
        if isinstance(r, dict) and isinstance(o, dict):
            for sym, leaf in o.items():
                if sym in r and origin_leaf_wins(r[sym], leaf, origin_newer, this_run, k, sym, strict):
                    r[sym] = leaf
                    took.append((k, sym))
    return took


def _merge_history(run, origin, origin_newer, now, took=()):
    """이력 — origin 의 더 뒤 날짜 칸은 그 시장 거래일 이하만 잇고, 끝 칸 종가는 병합된 시세 잎으로 다시 맞춘다
    (market_dates.reconcile_history — 풀 런과 같은 규칙). origin 이력 끝 종가를 그대로 옮기면 경량 런은 이력을 안 고치므로
    옛 종가가 매 재시도마다 되살아났다(S&P 끝 칸 7,373.88 이 00:10~06:10 고정, 현재가 7,408)."""
    rh, oh = run.get("history"), origin.get("history")
    if not (isinstance(rh, dict) and isinstance(oh, dict)):
        return
    for k in HIST_SPOT:
        for sym, oarr in (oh.get(k) or {}).items():
            rarr = (rh.get(k) or {}).get(sym)
            if not (isinstance(rarr, list) and rarr and isinstance(oarr, list) and oarr):
                continue
            mk = market_dates.market_of(k, sym)
            cap = market_dates.session_date(mk, now) if market_dates.prunes_future(mk) else "9999"
            ol, rl = oarr[-1], rarr[-1]
            if ol.get("date", "") == rl.get("date", ""):
                leaf = (run.get(k) or {}).get(sym)
                val = leaf.get("rate" if k == "fx" else "price") if isinstance(leaf, dict) else None
                if (k, sym) in took and isinstance(val, (int, float)) and val > 0:
                    rl["close"] = round(float(val), 4)             # 같은 날 끝 칸 = origin 에서 가져온 현재가(시각 몰라도)
                elif origin_newer and not isinstance(leaf, dict):
                    rl["close"] = ol.get("close", rl.get("close"))  # 시세 잎이 없는 계열만 종전 규칙
            elif ol.get("date", "") > rl.get("date", "") and origin_newer:
                rarr.extend(p for p in oarr if rl.get("date", "") < p.get("date", "") <= cap)
    market_dates.reconcile_history(run, now)


def merge(run, origin, this_run=None, now=None):
    this_run = this_run or ("light" if os.environ.get("FETCH_LIGHT", "").strip() in ("1", "true", "yes") else "full")
    now = now or datetime.now(timezone(timedelta(hours=9)))
    origin_newer = _newer(origin.get("lastUpdated"), run.get("lastUpdated"))
    took = set(keep_newer_leaves(run, origin, this_run))
    if this_run == "light":
        take_full_owned(run, origin)
    _merge_history(run, origin, origin_newer, now, took)
    if origin_newer:
        run["lastUpdated"] = origin["lastUpdated"]
    # historyVersion 은 history.json(일일 런이 다시 쓴다)의 짝 — 둘 중 새 쪽을 남긴다. 종전엔 run 것만 남아,
    # 일일 런 푸시 18초 뒤 경량 런(옛 data.json 으로 시작)이 재시도 병합으로 옛 버전을 다시 올려 validate 가
    # 매 런 「history.json lastUpdated ≠ historyVersion」을 냈다(2026-10-05 실측 bc32c43b → 648c7700).
    if _newer(origin.get("historyVersion"), run.get("historyVersion")):
        run["historyVersion"] = origin["historyVersion"]
    for k, f in SNAP.items():
        r, o = run.get(k), origin.get(k)
        if k == "investorTrading" and isinstance(r, dict) and isinstance(o, dict):
            run[k] = fresher_flow_today(o, r) if _newer(o.get(f), r.get(f)) else fresher_flow_today(r, o)
            continue
        if isinstance(r, dict) and isinstance(o, dict) and _newer(o.get(f), r.get(f)):
            if k == "rankingsKr":
                # KRX 목록은 각자 as_of 로 고르고, 이 런이 일부러 안 실은 목록(52주 축적 중)은 origin 에서 되살리지 않는다
                o = {x: v for x, v in o.items() if x not in KRX_RANK}
                for x in KRX_RANK:
                    if isinstance(r.get(x), dict):
                        o[x] = naver_kr.newer(r[x], origin[k].get(x))
            run[k] = o
    return run


def _release_at(paths):
    """메타 파일들에서 처음 찾은 releaseAt(발표 직후 풀 런 깨우기 시각 목록). 없으면 None."""
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                rel = json.load(f).get("releaseAt")
        except Exception:                                  # noqa: BLE001 — 파일 없음 · 깨짐은 다음 후보로
            continue
        if isinstance(rel, list):
            return rel
    return None


def main(run_p, origin_p, out_p, run_meta_p=None):
    """run_meta_p = 이번 런이 쓴 data_meta.json 사본(재시도 루프의 /tmp/data_meta.json.run)."""
    meta_p = os.path.join(os.path.dirname(os.path.abspath(out_p)), "data_meta.json")
    try:
        with open(run_p, encoding="utf-8") as f:
            run = json.load(f)
        with open(origin_p, encoding="utf-8") as f:
            origin = json.load(f)
        before = run.get("lastUpdated")
        this_run = "light" if os.environ.get("FETCH_LIGHT", "").strip() in ("1", "true", "yes") else "full"
        merged = merge_parts(run, origin, _read_part(os.path.dirname(os.path.abspath(out_p))), this_run)
        payload = json.dumps(merged, ensure_ascii=False, separators=(",", ":"))
        with open(out_p, "w", encoding="utf-8") as f:
            f.write(payload)
        meta = {"lastUpdated": merged.get("lastUpdated"), "bytes": os.path.getsize(out_p)}
        # releaseAt(Worker 가 발표 직후 풀 런을 깨우는 시각 목록)을 잇는다 — 이번 런 것, 없으면 원격(지금 자리의 data_meta.json) 것.
        # 종전엔 {lastUpdated, bytes} 만 써서 재시도 병합이 일어날 때마다 그 목록이 지워졌다(다음 풀 런까지 깨우기 없음).
        rel = _release_at([p for p in (run_meta_p, meta_p) if p])
        if rel is not None:
            meta["releaseAt"] = rel
        with open(meta_p, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        print(f"[merge_newer] 병합 완료 lastUpdated {before} → {merged.get('lastUpdated')}")
    except Exception as e:
        print(f"[merge_newer] 병합 실패 — run 산출물 그대로 사용: {e!r}")
        try:
            if os.path.abspath(run_p) != os.path.abspath(out_p):
                shutil.copyfile(run_p, out_p)
            if run_meta_p and os.path.exists(run_meta_p):
                shutil.copyfile(run_meta_p, meta_p)        # 메타도 그 산출물 것(lastUpdated · releaseAt 짝)
        except Exception as e2:
            print(f"[merge_newer] 복사도 실패: {e2!r}")


if __name__ == "__main__":
    main(*sys.argv[1:5])
    sys.exit(0)
