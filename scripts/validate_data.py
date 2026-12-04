#!/usr/bin/env python3
"""
data.json 무결성 게이트 — fetch_data.py 산출물을 커밋 전에 검증한다.

왜: 외부 API 응답 포맷이 바뀌면 빈 배열/null 이 그대로 배포되어 위젯이 일제히 "—" 가
된다. 여기서 실패(exit 1)하면 워크플로가 커밋 단계 전에 중단되어 직전 정상 data.json 이
유지된다(fail-safe). 검증은 '치명적 결손'만 잡는다 — 개별 지표 일부 누락은 fetch_data.py
의 직전값 보존(preserve) 로직이 처리하므로 여기서 막지 않는다.

워크플로: .github/workflows/fetch-data.yml 의 커밋 step 직전에 실행.
"""
import json
import os
import sys
from datetime import datetime

# 항상 존재해야 하는 최상위 키와 타입 — fetch_data.py build_data() 가 무조건 생성하는 골격
REQUIRED = {
    "lastUpdated": str,
    "fx":          dict,
    "indices":     dict,
    "commodities": dict,
    "history":     dict,
    "news":        dict,
}
MIN_SERIES_LEN = 5   # 핵심 시계열 최소 길이 — 전부 비면 실패 처리


def main():
    # Windows 로컬 실행 시 콘솔이 cp949 라 '—' 등에서 UnicodeEncodeError 로 죽는다.
    # Actions(리눅스 UTF-8)에는 영향 없음.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    errs = []
    try:
        with open("data.json", encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        print(f"❌ data.json 로드 실패: {e}")
        sys.exit(1)

    for k, t in REQUIRED.items():
        if k not in d:
            errs.append(f"missing key: {k}")
        elif not isinstance(d[k], t):
            errs.append(f"type mismatch: {k} (expected {t.__name__}, got {type(d[k]).__name__})")

    # lastUpdated 가 ISO 날짜로 파싱 가능한지
    ts = d.get("lastUpdated")
    if isinstance(ts, str):
        try:
            datetime.fromisoformat(ts)
        except ValueError:
            errs.append(f"lastUpdated not ISO format: {ts!r}")

    # 핵심 시계열 — KOSPI 일별 종가 (대시보드 메인 차트의 근간)
    series = ((d.get("history") or {}).get("indices") or {}).get("KOSPI") or []
    if len(series) < MIN_SERIES_LEN:
        errs.append(f"history.indices.KOSPI too short: {len(series)} (< {MIN_SERIES_LEN})")

    # 환율 — USDKRW 현재가가 존재해야 헤더/티커가 의미를 가진다
    if not (d.get("fx") or {}).get("USDKRW"):
        errs.append("fx.USDKRW missing/empty")

    # data_meta.json(프런트 경량 선조회용) 이 본체와 일치하는지
    try:
        with open("data_meta.json", encoding="utf-8") as f:
            meta = json.load(f)
        if meta.get("lastUpdated") != d.get("lastUpdated"):
            errs.append("data_meta.json lastUpdated mismatch with data.json")
    except (OSError, ValueError):
        errs.append("data_meta.json missing/unreadable (fetch_data.py 가 함께 생성해야 함)")

    # ── [3차-T31] WARN 레벨 정확성 점검 (비차단) ─────────────────────────────
    # 왜: '치명적 결손' 게이트(아래 errs)와 별개로, 배포는 막지 않되 사람이 봐야 할
    # 데이터 품질 신호(오래된 시계열·결측·이상 급변·범위 이탈)를 Actions 로그에 남긴다.
    # 사이트의 '설정 → 시스템 진단'(T28)이 같은 규칙을 브라우저에서 수행해 이중 검증한다.
    warns = []

    def _check_series(label, seq, max_stale_days, jump_pct):
        if not seq:
            warns.append(f"{label}: 시계열 없음")
            return
        last = seq[-1] if isinstance(seq[-1], dict) else {}
        if isinstance(last.get("date"), str):
            try:
                stale = (datetime.now() - datetime.fromisoformat(last["date"])).days
                if stale > max_stale_days:
                    warns.append(f"{label}: 마지막 데이터가 {stale}일 전 ({last['date']})")
            except ValueError:
                warns.append(f"{label}: date 파싱 불가 ({last.get('date')!r})")
        closes = [p.get("close") for p in seq[-10:] if isinstance(p, dict) and isinstance(p.get("close"), (int, float))]
        nulls = sum(1 for p in seq[-30:] if not (isinstance(p, dict) and isinstance(p.get("close"), (int, float))))
        if nulls:
            warns.append(f"{label}: 최근 30포인트 중 결측 {nulls}건")
        for a, b in zip(closes, closes[1:]):
            if a and abs(b / a - 1) * 100 > jump_pct:
                warns.append(f"{label}: 일간 {abs(b / a - 1) * 100:.1f}% 급변 — 수집 오류 여부 확인 ({a} → {b})")
                break

    hist = d.get("history") or {}
    _check_series("history.indices.KOSPI", (hist.get("indices") or {}).get("KOSPI"), 5, 12)
    _check_series("history.indices.SP500", (hist.get("indices") or {}).get("SP500"), 5, 12)
    _check_series("history.fx.USDKRW",     (hist.get("fx") or {}).get("USDKRW"),     5, 6)

    # 절대 범위 sanity — 단위 실수(원↔달러 등)·소스 오염을 조기 감지
    usdkrw = ((d.get("fx") or {}).get("USDKRW") or {}).get("rate")
    if isinstance(usdkrw, (int, float)) and not (800 <= usdkrw <= 2500):
        warns.append(f"fx.USDKRW.rate={usdkrw} — 정상 범위(800~2,500) 이탈")

    # 한국 거시 지표 커버리지 — 비차단 경고. ECOS 통계표 개편으로 StatisticSearch
    # 조합이 조용히 전패하면(gdp/retail/unemployment/exports 등) kr 키가 줄어든다.
    # preserve 로직이 직전값을 유지하므로 배포는 막지 않되 수집 실패 신호를 남긴다.
    kr_ind = (d.get("economicIndicators") or {}).get("kr") or {}
    if isinstance(kr_ind, dict) and len(kr_ind) < 8:
        warns.append(
            f"economicIndicators.kr 지표 {len(kr_ind)}종(<8) — ECOS 수집 실패 가능성, "
            f"현재 키: {sorted(kr_ind.keys())}"
        )

    # ENSO 실측 신선도 — 비차단 경고(배포는 막지 않음)
    enso = (d.get("climate") or {}).get("enso") or {}
    if enso and enso.get("stale", {}).get("oni") is True:
        warns.append("climate.enso.oni: 최신 ONI 수집 실패(직전값 사용 중)")

    # 기후→경제 영향 매핑(climate.impact) 구조 — 비차단 경고(블록이 있을 때만 점검)
    impact = (d.get("climate") or {}).get("impact") or {}
    if impact:
        if impact.get("activePhase") not in ("elnino", "lanina", "neutral"):
            warns.append(f"climate.impact.activePhase 이상값: {impact.get('activePhase')!r}")
        imap = impact.get("map")
        if not isinstance(imap, dict) or not imap.get(impact.get("activePhase")):
            warns.append("climate.impact.map 에 활성 국면 매핑 누락")

    # 시장중단(서킷브레이커·사이드카) — 있으면 형태 점검(비차단 경고).
    # fetch_data.detect_market_halts 가 항상 생성하지만, 누락/형오류는 게이트가 아닌 경고로 남긴다.
    mh_block = d.get("marketHalts")
    if mh_block is not None:
        if not isinstance(mh_block, dict):
            warns.append(f"marketHalts: dict 예상, {type(mh_block).__name__}")
        else:
            for key in ("active", "history"):
                if not isinstance(mh_block.get(key), list):
                    warns.append(f"marketHalts.{key}: list 아님")
            for h in (mh_block.get("active") or []):
                if not (isinstance(h, dict) and h.get("id") and h.get("type") in ("circuit", "sidecar")):
                    warns.append(f"marketHalts.active 형식 오류: {h!r}")
                    break

    # 토스 종목 수급(stockFlows)·랭킹(rankingsKr) — 있으면 형태 점검(비차단 경고).
    # PC 수집기가 꺼져 있으면 필드 자체가 없는 게 정상이라 부재는 경고하지 않는다.
    sf = d.get("stockFlows")
    if sf is not None:
        items = sf.get("items") if isinstance(sf, dict) else None
        if not isinstance(items, dict) or not items:
            warns.append("stockFlows: items dict 아님/비어 있음")
        else:
            for sym, e in list(items.items())[:3]:
                for key in ("investor", "short", "credit", "lending", "program"):
                    rows = e.get(key)
                    if rows is not None and (not isinstance(rows, list) or
                                             any(not r.get("date") for r in rows)):
                        warns.append(f"stockFlows.{sym}.{key}: date 없는 레코드")
                        break
    rk = d.get("rankingsKr")
    if rk is not None and isinstance(rk, dict):
        for key in ("tradingAmount", "tossAmount"):
            rows = rk.get(key)
            if rows is not None and (not isinstance(rows, list) or
                                     any(not (r.get("code") and r.get("price")) for r in rows)):
                warns.append(f"rankingsKr.{key}: code/price 누락 행")
        # KRX 보기 확장(2026-10) — {as_of, kospi:[≤20], kosdaq:[≤20]}. 키 없음·401·52주 축적 중이면 없는 게 정상.
        for key in ("marketCap", "volume", "high52", "low52"):
            node = rk.get(key)
            if node is None:
                continue
            lists = [node.get(m) for m in ("kospi", "kosdaq")] if isinstance(node, dict) else None
            if not lists or not node.get("as_of") or any(
                    x is not None and (not isinstance(x, list) or len(x) > 20
                                       or any(not (r.get("code") and r.get("price")) for r in x)) for x in lists):
                warns.append(f"rankingsKr.{key}: 형태 이상(as_of·시장별 20행·code/price)")

    # 시도 17 매매·전세 시계열(realestate.kr.regionSeries, 2026-10) — {시도코드: {apt|jns: [[YYYYMM, 값]] ≤36}}
    rs = ((d.get("realestate") or {}).get("kr") or {}).get("regionSeries")
    if rs is not None:
        bad = [c for c, n in (rs.items() if isinstance(rs, dict) else [])
               if not (isinstance(n, dict) and any(n.get(k) for k in ("apt", "jns")) and all(
                   isinstance(n.get(k), list) and len(n[k]) <= 36 and all(
                       isinstance(p, list) and len(p) == 2 and len(str(p[0])) == 6 and isinstance(p[1], (int, float))
                       for p in n[k]) and [p[0] for p in n[k]] == sorted(p[0] for p in n[k])
                   for k in ("apt", "jns") if k in n))]
        if not isinstance(rs, dict) or bad:
            warns.append(f"realestate.kr.regionSeries: 형태 이상 시도 {bad[:5] if isinstance(rs, dict) else type(rs).__name__}")

    # 배당·실적 일정(corpEvents, 2026-10) — {asOf, items:[{code, kind, date}]}. 키가 없으면 블록이 없는 게 정상.
    ce = d.get("corpEvents")
    if ce is not None:
        items = ce.get("items") if isinstance(ce, dict) else None
        if not isinstance(items, list) or not ce.get("asOf") or any(
                not (isinstance(e, dict) and e.get("code") and e.get("kind") in ("dividend", "earnings")
                     and len(str(e.get("date") or "")) == 10) for e in items):
            warns.append("corpEvents: 형태 이상(asOf·items[code, kind=dividend|earnings, date YYYY-MM-DD])")

    # 메르 리스크 렌즈 집계(mer_signals.json) — P2 산출물, 있으면 형태만 점검(비차단 경고).
    # 파일이 없으면(P2 미실행) 조용히 통과 — data.json 커밋 게이트와는 무관한 산출물이다.
    mer_path = os.path.join(os.path.dirname(__file__), "..", "mer_signals.json")
    if os.path.exists(mer_path):
        try:
            with open(mer_path, encoding="utf-8") as f:
                mer = json.load(f)
        except (OSError, ValueError) as e:
            warns.append(f"mer_signals.json 파싱 실패: {e}")
            mer = None
        if isinstance(mer, dict):
            for key in ("indicators", "impacts", "graph", "stance", "regime", "lens"):
                if key not in mer:
                    warns.append(f"mer_signals.json: 필수 키 누락 ({key})")
            graph = mer.get("graph") or {}
            node_ids = {n.get("id") for n in graph.get("nodes") or [] if isinstance(n, dict)}
            for n in graph.get("nodes") or []:
                if isinstance(n, dict) and n.get("layer") not in ("cause", "market", "channel", "asset"):
                    warns.append(f"mer_signals.json: graph.nodes layer 이상값 ({n.get('id')}={n.get('layer')!r})")
            for e in graph.get("edges") or []:
                if isinstance(e, dict) and (e.get("from") not in node_ids or e.get("to") not in node_ids):
                    warns.append(f"mer_signals.json: graph.edges from/to 가 nodes 에 없음 ({e.get('from')}→{e.get('to')})")

    # 이력 분리(A14) — history.json(5년 전체)은 data.json(끝 400점)의 짝이다. 비차단 경고만 낸다.
    # data.json 에 historyVersion 이 있을 때만 본다(분리 전·롤아웃 중엔 짝이 아직 없다).
    # data.json 과 같은 자리(cwd)에서 읽는다. 깨진 파일은 커밋 스텝 무결성 루프가 커밋에서 뺀다.
    hv = d.get("historyVersion")
    if hv:
        try:
            with open("history.json", encoding="utf-8") as f:
                hj = json.load(f)
            n = len(((hj.get("history") or {}).get("indices") or {}).get("KOSPI") or [])
            if n < 1000:
                warns.append(f"history.json: KOSPI {n}점 — 5년 이력이 아니다(1,000점 미만)")
            if hj.get("lastUpdated") != hv:
                warns.append(f"history.json: lastUpdated {hj.get('lastUpdated')} ≠ data.json historyVersion {hv}")
        except (OSError, ValueError, AttributeError) as e:
            warns.append(f"history.json 읽기 실패: {e}")

    # ── 신선도 계약(dataHealth) 게이트 ────────────────────────────────────
    # 왜: 위의 WARN 은 Actions 로그에만 남아 아무도 읽지 않았고, 그 사이 일본 CPI 가
    # 2021-06, 영국 GDP 가 2020-07 에서 멈춘 채로 몇 년을 통과했다. tier=critical 만
    # 배포를 막고(대시보드가 무의미해지는 경우), 나머지는 요약을 남겨 화면·알림이 쓴다.
    # 항상 여기서 재계산해 data.json 에 되쓴다. 과거에는 fetch_data.py 가 계산해 실었는데,
    # 그 호출이 실제 수집 대입(economicIndicators/history/news/preserve)보다 앞에 있어
    # 판정 대상이 4개 블록뿐이었고 blocking 게이트는 한 번도 발동할 수 없었다(2026-08 감사).
    # 이 스크립트는 모든 기록자(fetch_data → merblog → ai_briefing)보다 뒤, 커밋 직전에
    # 도는 유일한 지점이라 앞으로 수집 코드가 어디에 추가되든 순서 함정이 재발하지 않는다.
    health = None
    try:
        import data_sla
        health = data_sla.build_health(d, prev_items=data_sla.load_prev_items())   # 직전 커밋 판정표 — 되돌아감 · 이어 씀 시간
        d["dataHealth"] = health
        with open("data.json", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, separators=(",", ":"))   # data.json 기록자 공통 압축 형식(test_history_split 이 고정)
    except Exception as e:
        # 진단 기능이 배포 자체를 막으면 안 된다 — 직전 빌드의 dataHealth 라도 쓴다.
        warns.append(f"dataHealth 계산 불가: {e}")
        health = d.get("dataHealth")
    if health:
        s = health.get("summary") or {}
        print(f"::notice title=데이터 신선도::ok={s.get('ok')} preserved={s.get('preserved')} "
              f"stale={s.get('stale')} failed={s.get('failed')} unknown={s.get('unknown')} "
              f"missing={s.get('missing')} suspect={s.get('suspect')}")
        for it in health.get("items") or []:
            if it.get("state") in ("stale", "failed"):
                warns.append(
                    f"{it['path']}: {it['state']} (as-of {it.get('asOf')}, "
                    f"{it.get('ageDays')}일 경과 / SLA {it.get('sla')}일)"
                )
        # suspect(합리 범위 밖) 는 경고만 — 원천 정의가 확인되기 전엔 배포를 막지 않는다.
        # preserved 도 차단 대상이 아니다(blocking 은 critical 의 stale·failed·unknown 만).
        for it in health.get("items") or []:
            if it.get("state") == "suspect":
                warns.append(f"{it['path']}: suspect — {it.get('reason')}")
        for p in health.get("blocking") or []:
            errs.append(f"critical 지표 신선도 위반: {p}")
        # GitHub Actions Job Summary — 사람이 실제로 보는 자리에 표로 남긴다
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            try:
                with open(summary_path, "a", encoding="utf-8") as fh:
                    fh.write(f"\n### 데이터 신선도\n\n"
                             f"정상 {s.get('ok')} · 보존 {s.get('preserved')} · 지연 {s.get('stale')} · "
                             f"실패 {s.get('failed')} · 미상 {s.get('unknown')}\n\n")
                    bad = [i for i in (health.get("items") or []) if i.get("state") in ("stale", "failed")]
                    if bad:
                        fh.write("| 지표 | 상태 | as-of | 경과 | SLA |\n|---|---|---|---|---|\n")
                        for i in bad[:40]:
                            fh.write(f"| `{i['path']}` | {i['state']} | {i.get('asOf')} | "
                                     f"{i.get('ageDays')}일 | {i.get('sla')}일 |\n")
            except OSError:
                pass

    for w in warns:
        print(f"::warning title=데이터 품질::{w}")

    if errs:
        print("❌ data.json 검증 실패:\n - " + "\n - ".join(errs))
        sys.exit(1)
    print(f"✅ data.json 검증 통과 (lastUpdated={ts}, KOSPI series={len(series)}, 품질경고 {len(warns)}건)")


if __name__ == "__main__":
    main()
