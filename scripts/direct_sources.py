"""직접 원천(2026-12-04 점검 3단계·5단계) — 중계(FRED)보다 빠른 발표 기관 경로. 모두 무키(관세청만 서비스키).

보수적 채택 규칙(BUILD_SPEC 3절)을 지킨다: 더 새 기간만 덮고, 범위 가드를 넘으면 거부하고, 속보·잠정은 꼬리표(kind)를 단다.
모든 fetch_* 는 실패하면 None 을 돌려준다(예외 없음) — 호출부는 None 이면 기존 값을 그대로 둔다.
"""
import re
import xml.etree.ElementTree as ET

import requests

_UA = {"User-Agent": "economic-site/1.0 (+https://github.com/0101-commits/economic-site)"}
_TIMEOUT = 25

EUROSTAT_HICP = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/teicp000"
                 "?format=JSON&lang=EN&geo=EA&geo=DE&coicop18=TOTAL&unit=I25&sinceTimePeriod=2025-01")
NYFED_EFFR = "https://markets.newyorkfed.org/api/rates/unsecured/effr/last/3.json"
TGA_URL = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance"
           "?filter=account_type:eq:Treasury%20General%20Account%20(TGA)%20Closing%20Balance"
           "&sort=-record_date&page%5Bsize%5D=3&fields=record_date,open_today_bal")
TREASURY_CURVE = "https://home.treasury.gov/api/rates/daily_treasury_yield_curve/current.json"
CUSTOMS_URL = "https://apis.data.go.kr/1220000/prlstMmUtPrviExpAcrs/getPrlstMmUtPrviExpAcrs"

FLASH = "속보"
YC_TERMS = ["1M", "3M", "6M", "1Y", "2Y", "5Y", "7Y", "10Y", "20Y", "30Y"]
_TREASURY_KEY = {"1M": "1 Mo", "3M": "3 Mo", "6M": "6 Mo", "1Y": "1 Yr", "2Y": "2 Yr",
                 "5Y": "5 Yr", "7Y": "7 Yr", "10Y": "10 Yr", "20Y": "20 Yr", "30Y": "30 Yr"}
RATE_JUMP_LIMIT = 1.0   # 금리 직전 값 대비 ±1%p 초과는 거부(규칙 5)


def _get_json(url, get=requests.get):
    r = get(url, headers=_UA, timeout=_TIMEOUT)
    r.raise_for_status()
    return r.json()


# ── 유로존·독일 HICP (Eurostat teicp000, 속보 포함) ──────────────────────────
def parse_eurostat_hicp(doc):
    """JSON-stat → {geo: {"obs": [(YYYY-MM, 지수)] 오래된 순, "flash": {속보 달}}}. status 'e'(estimated) = 속보."""
    geos = doc["dimension"]["geo"]["category"]["index"]
    times = doc["dimension"]["time"]["category"]["index"]
    values, status = doc.get("value") or {}, doc.get("status") or {}
    out = {}
    for g, gi in geos.items():
        obs, flash = [], set()
        for t, ti in times.items():
            pos = str(gi * len(times) + ti)   # geo 다음 차원이 time — 나머지 차원은 크기 1
            v = values.get(pos)
            if isinstance(v, (int, float)):
                obs.append((t, v))
                if status.get(pos) == "e":
                    flash.add(t)
        out[g] = {"obs": sorted(obs), "flash": flash}
    return out


def fetch_eurostat_hicp(get=requests.get):
    try:
        return parse_eurostat_hicp(_get_json(EUROSTAT_HICP, get))
    except Exception:
        return None


def merge_hicp_node(base, geo, prev, desc):
    """Eurostat 지수를 FRED 노드(base, 없으면 None) 위에 얹는다. 차트 = 2025-12 이전은 FRED 그대로, 이후는 Eurostat.
    속보 달이면 kind=속보. 직전 빌드(prev)가 같은 달을 속보로 갖고 있었는데 값이 바뀌었으면 revised_from 에 차이를 남긴다."""
    obs = (geo or {}).get("obs") or []
    if not obs:
        return None
    mk = lambda t: f"{t}-01"
    hist = dict((base or {}).get("history") or {})
    for t, v in obs:
        hist[mk(t)] = v
    last_t, last_v = obs[-1]
    if base and str(base.get("period") or "") > mk(last_t):   # 더 새 기간만 덮는다
        return None
    node = {"value": last_v, "period": mk(last_t), "desc": desc,
            "source": "Eurostat:teicp000", "history": dict(sorted(hist.items(), reverse=True))}
    if last_t in geo["flash"]:
        node["kind"] = FLASH
    p = prev or {}
    if p.get("period") == node["period"]:
        if p.get("kind") == FLASH and node.get("kind") != FLASH and p.get("value") != last_v:
            node["revised_from"] = {"kind": FLASH, "value": p["value"], "diff": round(last_v - p["value"], 2)}
        elif p.get("revised_from") and "kind" not in node:
            node["revised_from"] = p["revised_from"]
    return node


# ── 미국 일별 금리·TGA ───────────────────────────────────────────────────────
def parse_effr(doc):
    rows = [(r["effectiveDate"], float(r["percentRate"])) for r in doc.get("refRates", [])
            if r.get("type") == "EFFR" and r.get("percentRate") is not None]
    return sorted(rows) or None


def fetch_effr(get=requests.get):
    try:
        return parse_effr(_get_json(NYFED_EFFR, get))
    except Exception:
        return None


def parse_tga(doc):
    """DTS 마감 잔액 [(date, 백만달러)] 오래된 순. 이 표는 마감 행의 값이 open_today_bal 열에 실린다."""
    rows = []
    for r in doc.get("data", []):
        try:
            rows.append((r["record_date"], float(r["open_today_bal"])))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(rows) or None


def fetch_tga(get=requests.get):
    try:
        return parse_tga(_get_json(TGA_URL, get))
    except Exception:
        return None


def parse_treasury_curve(doc):
    """(date 'YYYY-MM-DD', {tenor: 값}) 또는 None. 곡선이 불완전(complete 거짓)하면 None."""
    if doc.get("complete") is False:
        return None
    cur = doc["current"]
    m, d, y = cur["Date"].split("/")
    vals = {t: float(cur[k]) for t, k in _TREASURY_KEY.items() if cur.get(k) not in (None, "")}
    return (f"{y}-{m}-{d}", vals) if vals else None


def fetch_treasury_curve(get=requests.get):
    try:
        return parse_treasury_curve(_get_json(TREASURY_CURVE, get))
    except Exception:
        return None


def extend_us_curve(curve, today):
    """yieldCurve.us(FRED DGS, 하루 늦음)에 재무부 당일 곡선을 붙인다. 더 새 날짜만, 직전 대비 ±1%p 안만. 바뀌면 True."""
    if not curve or not today:
        return False
    date, vals = today
    changed = False
    for s in curve.get("series") or []:
        t, pts = s.get("tenor"), s.get("data") or []
        v = vals.get(t)
        if v is None or not pts or str(pts[-1].get("date")) >= date:
            continue
        if abs(v - pts[-1]["value"]) > RATE_JUMP_LIMIT:
            continue
        pts.append({"date": date, "value": v})
        if t in YC_TERMS and (curve.get("current") or [None] * 10)[YC_TERMS.index(t)] is not None:
            curve["current"][YC_TERMS.index(t)] = v
        changed = True
    if changed:
        curve["source"] = (curve.get("source") or "") + " + 미 재무부 일별"
    return changed


def _last_point(curve, tenor):
    for s in (curve or {}).get("series") or []:
        if s.get("tenor") == tenor and s.get("data"):
            p = s["data"][-1]
            return p["date"], p["value"]
    return None


def daily_rate_node(node, date, value, source, label):
    """월평균 노드(node)의 큰 숫자를 일별 끝 값으로. 월평균은 monthly_avg 로 남고 history(월별)는 차트 보조 줄로 그대로.
    직전 값 대비 ±1%p 초과이거나 더 옛 기간이면 None(거부)."""
    node = dict(node or {})
    old_v, old_p = node.get("value"), str(node.get("period") or "")
    if old_p and date < old_p[:10]:
        return None
    if isinstance(old_v, (int, float)) and abs(value - old_v) > RATE_JUMP_LIMIT * 2:   # 월평균과 일별 끝 값의 정상 폭 여유
        return None
    if "monthly_avg" not in node and old_v is not None:
        node["monthly_avg"] = {"value": old_v, "period": node.get("period")}
    node.update({"value": value, "period": date, "kind": "일별", "source": source})
    node.setdefault("desc", label)
    return node


# ── 한국 수출 잠정 (관세청 공공데이터 API) ───────────────────────────────────
def _num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def parse_customs_exports(xml_text):
    """관세청 10대 품목 수출 XML → 가장 새 항목 {"year","month","day_to","total"(천달러),"items":[...]} 또는 None.
    day_to: 조회일자(priodDt)에서 읽은 끝 일(10·20·월말). 읽지 못하면 None(→ 월 전체 잠정으로 보지 않고 부분으로도 안 씀)."""
    if "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text:   # XML 폭탄 · 외부 개체 거부
        return None
    root = ET.fromstring(xml_text)
    if (root.findtext(".//resultCode") or "00") not in ("00", "0"):
        return None
    best = None
    for it in root.iter("item"):
        y, m = (it.findtext("priodYear") or "").strip(), (it.findtext("priodMon") or "").strip()
        m = re.sub(r"\D", "", m)[-2:]   # 실응답은 「2026.11」 꼴 — 연도까지 붙은 숫자를 월로 읽으면 202611 월이 된다
        if m.isdigit() and not 1 <= int(m) <= 12:
            continue
        if not (y.isdigit() and m.isdigit()):
            continue
        dt = it.findtext("priodDt") or ""
        days = [int(d) for d in re.findall(r"(?<!\d)(\d{1,2})(?!\d)", dt) if 1 <= int(d) <= 31]
        day_to = days[-1] if days else None
        total = _num(it.findtext("itemUsdAmt00"))
        if total is None:
            continue
        key = (int(y), int(m), day_to or 0)
        if best is None or key > best[0]:
            best = (key, {"year": int(y), "month": int(m), "day_to": day_to, "total": total,
                          "items": [_num(it.findtext(f"itemUsdAmt{i:02d}")) for i in range(1, 11)]})
    return best[1] if best else None


def fetch_customs_exports(service_key, ym_from, ym_to, get=requests.get):
    if not service_key:
        return None
    try:
        r = get(CUSTOMS_URL, params={"serviceKey": service_key, "strtYymm": ym_from, "endYymm": ym_to},
                headers=_UA, timeout=_TIMEOUT)
        r.raise_for_status()
        return parse_customs_exports(r.text)
    except Exception:
        return None


def merge_customs_exports(node, c):
    """ECOS 확정 노드(node, FRED 모양 USD)에 관세청 잠정을 얹는다. 더 새 달일 때만. 월 전체면 chart 에 점을 더하고,
    1~10일·1~20일이면 값(누계)만 큰 숫자로 두고 chart 에는 안 넣는다. ECOS 확정이 같은 달이면 그대로 둔다."""
    if not node or not c:
        return node
    period = f"{c['year']:04d}-{c['month']:02d}-01"
    ok = lambda k: re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(k)) is not None
    if not ok(node.get("period")) or any(not ok(k) for k in node.get("history") or {}):
        # 옛 파서가 남긴 오염(「2026-202611-01」)은 지우고 직전 확정 달로 되돌린다 — 두면 새 달이 영영 더 새롭지 않다
        hist = {k: v for k, v in (node.get("history") or {}).items() if ok(k)}
        node = dict(node, history=hist, period=max(hist) if hist else "", kind=None, final_period=None)
        node = {k: v for k, v in node.items() if v is not None}
    if period <= str(node.get("period") or ""):
        return node
    day_to = c.get("day_to")
    full = day_to is not None and day_to >= 28
    if day_to is None:
        return node   # 어느 구간인지 모르면 큰 숫자로 쓰지 않는다
    out = dict(node)
    out.update({"value": round(c["total"] * 1000), "period": period, "source": "관세청 공공데이터 prlstMmUtPrviExpAcrs",
                "kind": "잠정" if full else f"1~{day_to}일 잠정", "final_period": node.get("period")})
    if full:
        out["history"] = {**(node.get("history") or {}), period: round(c["total"] * 1000)}
    return out


# ── 한 번에 얹기 (fetch_data.main 이 거시 수집 뒤 한 번 부른다) ──────────────
def fred_alt(base, cc, name, against, family="price", scale="index"):
    """덮기 전 FRED 노드 → 두 원천 대조(flash_lifecycle.cross_check, 규칙 4)가 견줄 다른 원천 한 줄. 이번 런에 FRED 가 실제로
    준 노드(원천 이름 FRED:…)만 — 직전 빌드에서 되살린 값은 이 시점엔 아직 없다(보존 단계는 이 뒤). 아니면 None."""
    if not isinstance(base, dict) or not str(base.get("source") or "").startswith("FRED:") or not base.get("history"):
        return None
    return {"cc": cc, "name": name, "against": against, "source": base["source"], "family": family, "scale": scale,
            "kind": "확정", "history": dict(base["history"])}


def carry_us_curve(curve, old):
    """직전 빌드 곡선(old)에만 있는 더 새 점을 이번 곡선 끝에 잇는다 — 재무부를 못 받은 런이 FRED 의 옛 날짜로 되돌리지 않게.
    FRED 가 그 날짜를 따라잡으면 이을 점이 없어져 FRED 값으로 바뀐다. 바뀌면 True."""
    dates = sorted({str(p.get("date")) for s in (old or {}).get("series") or [] for p in s.get("data") or []})[-10:]
    changed = False
    for d in dates:
        vals = {s.get("tenor"): p["value"] for s in old["series"] for p in (s.get("data") or [])[-10:]
                if str(p.get("date")) == d and isinstance(p.get("value"), (int, float))}
        changed = extend_us_curve(curve, (d, vals)) or changed
    return changed


def _daily_from_curve(data, ei, rows, log):
    for cc, name, curve, tenor in rows:
        lp = _last_point((data.get("yieldCurve") or {}).get(curve), tenor)
        if lp:
            n = daily_rate_node(ei.get(cc, {}).get(name), lp[0], lp[1], f"일별 국채 금리(yieldCurve.{curve})", name)
            if n:
                ei.setdefault(cc, {})[name] = n


def _apply_us_daily(data, ei, pei, prev, log, get):
    """미국 일별 금리(재무부 곡선 · EFFR)와 TGA. 원천을 못 받은 런은 직전 빌드의 더 새 값을 잇는다(날짜가 뒤로 가지 않게)."""
    yc, us, pus = (data.get("yieldCurve") or {}).get("us"), ei.get("us") or {}, pei.get("us") or {}
    if carry_us_curve(yc, ((prev or {}).get("yieldCurve") or {}).get("us")):
        log("[Treasury] FRED 보다 새 직전 곡선 점을 이음")
    today = fetch_treasury_curve(get)
    if extend_us_curve(yc, today):
        log(f"[Treasury] 미국 곡선 당일분 {today[0]} 추가")
    # 이번 런에 FRED 가 못 준 잎은 만들지 않는다 — 이력 없는 잎이 뒤 단계의 직전 값 보존을 막는다
    _daily_from_curve(data, ei, [r for r in (("us", "us10y", "us", "10Y"), ("us", "us2y", "us", "2Y")) if us.get(r[1])], log)
    if us.get("ff_rate"):
        effr, old = fetch_effr(get), pus.get("ff_rate") or {}
        pts = [(effr[-1][0], effr[-1][1], "NY Fed EFFR")] if effr else []
        if old.get("kind") == "일별" and isinstance(old.get("value"), (int, float)):
            pts.append((str(old.get("period")), old["value"], old.get("source")))
        if pts:
            d, v, src = max(pts, key=lambda p: p[0])
            n = daily_rate_node(us["ff_rate"], d, v, src, "실효 기준금리")
            if n:
                us["ff_rate"] = n
                log(f"[NYFed] EFFR {n['value']} ({n['period']})")
    tga, old = dict(fetch_tga(get) or []), us.get("tga_us") or {}
    kept = pus.get("tga_us") or {}
    if kept.get("kind") == "일별":
        tga = {**{d: v for d, v in (kept.get("history") or {}).items() if d > str(old.get("period") or "")}, **tga}
    if tga and max(tga) > str(old.get("period") or ""):
        d = max(tga)
        ei.setdefault("us", {})["tga_us"] = {
            "value": tga[d], "period": d, "desc": "미 재무부 일반계정 TGA (일별, 백만USD)",
            "source": "fiscaldata DTS", "kind": "일별",
            "history": dict(sorted({**(old.get("history") or {}), **tga}.items(), reverse=True))}
        log(f"[DTS] TGA {tga[d]} ({d})")


def apply_all(data, prev, macro, log=print, service_key="", get=requests.get):
    """data(수집 결과)에 직접 원천을 얹는다. 각 원천은 독립이고 실패하면 건너뛴다(기존 값 유지).
    macro = 이번 런 거시 묶음 집합 — HICP · 일본 10년은 intl, 관세청은 ecos 일 때만. 미국 일별 금리 · TGA 는 묶음과 무관하게
    늘 얹는다(FRED 미국 지표와 곡선을 매시 새로 받으므로, 건너뛰면 하루 이틀 옛 FRED 값이 새 값을 덮는다).
    → 덮어쓴 다른 원천 목록(규칙 4 두 원천 대조용, 같은 런에 둘 다 받은 것만). 같은 정의 · 같은 종류인 쌍은 HICP 지수
    (FRED Eurostat 중계 vs Eurostat 직접) 둘뿐이다 — 외환보유액(FRED 금 제외 vs 한은 합계)과 수출(관세청 잠정 vs 통관 확정)은
    종류가 달라 넣지 않는다."""
    ei = data.setdefault("economicIndicators", {})
    pei = (prev or {}).get("economicIndicators") or {}
    alts = []
    if "intl" in macro:
        hicp = fetch_eurostat_hicp(get)
        for cc, geo, name in (("eu", "EA", "cpi_eu"), ("de", "DE", "cpi_de")):
            base = ei.get(cc, {}).get(name)
            node = merge_hicp_node(base, (hicp or {}).get(geo), (pei.get(cc) or {}).get(name),
                                   {"eu": "유로존 HICP (전체, Eurostat)", "de": "독일 HICP (전체, Eurostat)"}[cc])
            if node:
                alt = fred_alt(base, cc, name, node["source"])
                if alt:
                    alts.append(alt)
                ei.setdefault(cc, {})[name] = node
                log(f"[Eurostat] {name}: {node['value']} ({node['period']}) {node.get('kind', '확정')}")
        _daily_from_curve(data, ei, (("jp", "bond10y_jp", "jp", "10Y"),), log)
    _apply_us_daily(data, ei, pei, prev, log, get)
    if "ecos" in macro and service_key:
        node = ei.get("kr", {}).get("exports_kr")
        if node:
            import datetime as _dt
            now = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=9)))
            ym = lambda d: d.strftime("%Y%m")
            c = fetch_customs_exports(service_key, ym(now - _dt.timedelta(days=45)), ym(now), get)
            merged = merge_customs_exports(node, c)
            if merged is not node:
                ei["kr"]["exports_kr"] = merged
                log(f"[관세청] 수출 {merged['kind']} {merged['value'] / 1e8:.1f}억달러 ({merged['period']})")
    return alts
