"""투자자별 순매수(외국인·기관·개인) — 알림용 단일 창구 + 두 소스 교차검증.

왜 필요한가
-----------
알림의 수급 숫자가 "실제 값"과 어긋난다는 신고(2026-09-11)를 추적한 결과:

1. 단위·스케일 버그는 없었다. 토스 원시 응답(`buyAmount-sellAmount`)을 1e8 로 나눈
   억원 값이 맞고, 4주체 합도 0 으로 닫힌다.
2. **같은 날 두 소스가 다른 값을 낸다**(억원, 토스 `updatedAt` 20:00 이후 실측):

   | 날짜 | 항목 | 토스 | 네이버 | 차 |
   |---|---|---|---|---|
   | 09-11 | 외국인 | -24,361 | -22,915 | -1,446 |
   | 09-11 | 기관 | -16,539 | -12,253 | -4,286 |
   | 09-10 | 개인 | +12,524 | +3,802 | +8,722 |
   | 09-10 | 기관 | -134 | +5,744 | -5,878 |

   KOSDAQ 도 수백억씩 어긋난다. 집계 유니버스/정의 차이이지 타이밍 문제가 아니다.
   (2026-09-29 특정: **토스 = KRX + 넥스트레이드(NXT) 합산, 포털·언론 = KRX 만.** 넥스트레이드
   개장일 2025-03-04 전까지는 두 값이 정확히 같다 — 2025-02-26~28 차 0, 03-04 부터 차 발생.)
3. 알림은 `data.json` 의 investorTrading 마지막 행을 **날짜 검증 없이** 그대로 썼다.
   묵은 수집본이면 어제 수급이 오늘 카드에 실린다.

그래서 이 모듈의 계약
---------------------
* **표시값 = 네이버(포털·언론 기준)**. 사용자가 눈으로 대조하는 값이 그것이므로
  "알림 ≠ 실제 값"은 여기서 근본적으로 사라진다.
* **토스는 교차검증용**. 차이가 크면(부호 뒤집힘·`GROSS_PCT` 초과) 숫자를 아예
  내보내지 않는다 — 추정·보정 금지, 생략이 기본값.
* **오늘 날짜 행만** 오늘 카드에 쓴다. 날짜가 다르면 None.
* 엄격 일치 여부는 값을 죽이지 않고 `agree`/`maxDiffPct` 로 함께 돌려준다.
  (`TOL_ABS`/`TOL_PCT` 한 줄만 바꾸면 "완전 일치만 표기" 정책으로 조일 수 있다.)

네이버 창구는 `naver_day`/`naver_daily` 하나다 — `fetch_data._investor_align_portal` 도 이것으로
사이트 시계열을 정렬·백필한다. 알림 스크립트가 `fetch_data` 를 import 하면 pykrx·KRX 로그인까지
끌려와 6초+ 걸린다.
"""

import datetime
import re
import urllib.request

import net_count

KST = datetime.timezone(datetime.timedelta(hours=9))

# 엄격 일치 판정(표시 여부를 좌우하지 않는 참고 플래그).
TOL_ABS = 200.0      # 억원
TOL_PCT = 0.05
# 총체적 오류(= 표시 차단) 임계. 부호 뒤집힘 또는 상대차 초과면 숫자를 내보내지 않는다.
GROSS_PCT = 0.35
GROSS_ABS = 1000.0          # 절대차가 이 미만(억원)이면 상대차가 커도 오류로 보지 않는다
GROSS_SIGN_FLOOR = 1000.0   # 이 미만(억원)은 부호 뒤집힘을 오류로 보지 않는다(0 근처 노이즈)

# 확정치 판정 — KRX 확정은 18시 이후 공표, 토스 updatedAt 은 20:00 고정 크론.
CONFIRM_TOSS_HOUR = 18      # 토스 updatedAt 이 이 시각 이후면 확정
CONFIRM_CLOCK_HOUR = 19     # updatedAt 이 없어도(스냅샷 경로) 이 시각 이후면 확정

_NAVER_MARKETS = ("KOSPI", "KOSDAQ")
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

_KEYS = ("foreign", "inst", "retail")


def log(msg):
    print(f"[수급검증] {msg}")


def _num(s):
    s = re.sub(r"[,\s ]", "", s or "")
    if not s or s in ("-", "--"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def naver_day(market, bizdate, timeout=10):
    """네이버 증권 하루치 투자자별 순매수(억원) → {date, foreign, inst, retail} / 휴장일·형태 변동 None.

    `m.stock.naver.com/api/index/{KOSPI|KOSDAQ}/trend?bizdate=YYYYMMDD` — PC 표
    (investorDealTrendDay)가 2026-09-21 HTTP 410 으로 사라진 뒤 Npay 증권 앱·웹이 쓰는 창구.
    단위 억원(2026-09-29 실측: 09-28 개인 +26,467 · 외국인 −32,682 · 기관 −10,169 = KRX 확정치).
    휴장일·주말에도 200 을 주고 값이 0·0·0 이라 그것을 '없음'으로 읽는다.
    """
    import json
    url = f"https://m.stock.naver.com/api/index/{market}/trend?bizdate={bizdate}"
    req = urllib.request.Request(url, headers={"User-Agent": _UA,
                                               "Accept-Language": "ko-KR,ko;q=0.9"})
    j = json.loads(net_count.urlopen(req, timeout=timeout).read())
    if not isinstance(j, dict) or j.get("bizdate") != bizdate:
        return None
    vals = [_num(j.get(k)) for k in ("foreignValue", "institutionalValue", "personalValue")]
    if any(v is None for v in vals) or not any(vals):
        return None
    f, i, p = vals
    return {"date": f"{bizdate[:4]}-{bizdate[4:6]}-{bizdate[6:]}",
            "foreign": f, "inst": i, "retail": p}


def naver_daily(market="KOSPI", bizdate=None, days=10, timeout=10):
    """네이버 증권 최근 `days` 영업일 → [{date, foreign, inst, retail}] 오름차순.

    하루 한 번 호출이라 주말은 부르지 않고, 휴장일(0·0·0)은 건너뛰며 거슬러 올라간다.
    통신 오류는 그대로 올린다 — 호출측(portal_daily)이 KRX 확정치로 폴백한다.
    """
    if market not in _NAVER_MARKETS:
        return []
    d = datetime.datetime.strptime(
        bizdate or datetime.datetime.now(KST).strftime("%Y%m%d"), "%Y%m%d").date()
    rows = []
    for _ in range(days * 2 + 7):                  # 추석·설 연휴(평일 3일) 여유
        if len(rows) >= days:
            break
        if d.weekday() < 5:
            r = naver_day(market, d.strftime("%Y%m%d"), timeout)
            if r:
                rows.append(r)
        d -= datetime.timedelta(days=1)
    return rows[::-1]


def _krx_daily_from_data(market="KOSPI"):
    """fetch-data 가 pykrx(KRX 로그인)로 받아 data.json 에 실은 KRX 확정 수급 → 같은 형태.

    네이버 조회가 실패할 때의 포털 기준 대체다 — 네이버가 보여주는 값이 곧 KRX 집계라
    기준이 같다(외국인합계 정의 차로 ±수십억, 드물게 수천억 어긋난다). 알림 스크립트에 pykrx·로그인을
    끌어오지 않으려고(6초+) 파이프라인이 이미 받아 둔 행을 읽는다. KOSPI 만.
    """
    if market != "KOSPI":
        return []
    import json
    import os
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data.json")
    try:
        with open(path, encoding="utf-8") as f:
            rows = ((json.load(f).get("investorTrading") or {}).get("krxDaily")) or []
    except Exception as e:                                   # noqa: BLE001
        log(f"data.json KRX 수급 읽기 실패: {e}")
        return []
    return sorted((r for r in rows if isinstance(r, dict) and r.get("date")
                   and all(isinstance(r.get(k), (int, float)) for k in _KEYS)),
                  key=lambda r: r["date"])


def portal_daily(market="KOSPI", bizdate=None):
    """포털·언론 기준 일별 수급 — 네이버 → (실패·빈 응답) KRX 확정치(data.json). (rows, 출처)."""
    try:
        rows = naver_daily(market, bizdate=bizdate)
        if rows:
            return rows, "naver"
    except Exception as e:                                   # noqa: BLE001
        log(f"네이버 조회 실패: {e} — KRX 확정치(data.json)로")
    return _krx_daily_from_data(market), "krx"


def _toss_snapshot_daily(market="KOSPI", days=10):
    """PC 수집기가 커밋한 `toss_snapshot.json` 의 investorDaily → 같은 형태.

    **CI 에서 교차검증이 살아 있게 하는 경로다.** 토스 Open API 는 클라이언트별 허용 IP
    목록에 묶여 GitHub Actions 러너에서 403 이 떨어진다(CLAUDE.md 'Local Toss collector').
    그래서 라이브 호출이 비면 허용 IP PC 가 15분마다 갱신·커밋하는 스냅샷을 대신 읽는다.
    코스닥 시계열은 스냅샷에 없으므로 KOSPI 만 지원한다.
    """
    if market != "KOSPI":
        return []
    import json
    import os
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "toss_snapshot.json")
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f).get("investorDaily") or []
    except Exception as e:                                   # noqa: BLE001
        log(f"토스 스냅샷 읽기 실패: {e}")
        return []
    out = [{"date": r["date"], "updatedAt": None, "foreign": r.get("foreign"),
            "inst": r.get("inst"), "retail": r.get("retail")}
           for r in rows if isinstance(r, dict) and r.get("date")
           and all(isinstance(r.get(k), (int, float)) for k in _KEYS)]
    out.sort(key=lambda r: r["date"])
    return out[-days:]


def toss_daily(market="KOSPI"):
    """토스 투자자별 매매동향 최근 10영업일 → 같은 형태(+updatedAt).

    라이브 API(허용 IP PC) → 실패/키 없음이면 PC 스냅샷 파일. 둘 다 없으면 [].
    """
    try:
        import toss_api
    except ImportError:
        return _toss_snapshot_daily(market)
    if not toss_api.enabled():
        return _toss_snapshot_daily(market)
    try:
        res = toss_api.get(f"/api/v1/market-indicators/{market}/investor-trading",
                           {"interval": "1d"})
    except Exception as e:                                   # noqa: BLE001
        log(f"토스 라이브 조회 실패({e}) — PC 스냅샷으로 교차검증")
        return _toss_snapshot_daily(market)
    rows = []

    def _net(node):
        try:
            return (int(node["buyAmount"]) - int(node["sellAmount"])) / 1e8
        except (KeyError, TypeError, ValueError):
            return None

    for r in (res or {}).get("records") or []:
        vals = {"foreign": _net(r.get("foreigner") or {}),
                "inst": _net(r.get("institution") or {}),
                "retail": _net(r.get("individual") or {}),
                "other": _net(r.get("otherCorporation") or {})}
        if not r.get("date") or any(vals[k] is None for k in _KEYS):
            continue
        rows.append({"date": r["date"], "updatedAt": r.get("updatedAt"), **vals})
    rows.sort(key=lambda r: r["date"])
    return rows or _toss_snapshot_daily(market)


def _diff_pct(a, b):
    scale = max(abs(a), abs(b))
    return abs(a - b) / scale if scale else 0.0


def agree(a, b, tol_abs=TOL_ABS, tol_pct=TOL_PCT):
    """3주체 전부 허용오차 안인가 → (bool, 최대 상대차). 허용 = 절대 tol_abs 또는 상대 tol_pct."""
    worst = 0.0
    ok = True
    for k in _KEYS:
        av, bv = a.get(k), b.get(k)
        if av is None or bv is None:
            return False, 1.0
        worst = max(worst, _diff_pct(av, bv))
        if abs(av - bv) > max(tol_abs, tol_pct * max(abs(av), abs(bv))):
            ok = False
    return ok, worst


def gross_mismatch(a, b, gross_pct=GROSS_PCT):
    """총체적 오류(표시 차단 사유) → 사유 문자열, 없으면 None.

    부호 뒤집힘(양쪽 모두 GROSS_SIGN_FLOOR 이상), 또는 절대차 GROSS_ABS 초과 + 상대차 gross_pct 초과.
    """
    for k in _KEYS:
        av, bv = a.get(k), b.get(k)
        if av is None or bv is None:
            return f"{k} 결측"
        if (av > 0) != (bv > 0) and min(abs(av), abs(bv)) >= GROSS_SIGN_FLOOR:
            return f"{k} 부호 불일치({av:+,.0f} vs {bv:+,.0f})"
        # 0 근처에서는 상대차가 쉽게 100% 를 넘는다(+120 vs -130억) — 그건 표시값을
        # 틀리게 만들지 않으므로 절대차 문턱을 함께 요구한다.
        if abs(av - bv) > GROSS_ABS and _diff_pct(av, bv) > gross_pct:
            return f"{k} 상대차 {_diff_pct(av, bv) * 100:.0f}% (>{gross_pct * 100:.0f}%)"
    return None


def verified_latest(market="KOSPI", today=None, now=None):
    """오늘자 검증 통과 수급 → dict, 아니면 None.

    반환: {date, foreign, inst, retail, primary, cross, agree, maxDiffPct, verified, confirmed, reason}
    - 값은 **네이버(포털·언론 기준)**. 토스는 교차검증용.
    - verified: 둘째 원천과 대조해 통과하면 True, 둘째 원천이 없으면 문자열 "unavailable"(검증 불가),
      총체적 불일치면 False + note 「검증 안 됨」 + mismatch(사유). 값은 그래도 네이버다(2026-12-11 사용자 결정 D2 —
      종전엔 None 이라 「집계 중」이 나갔다. 11/23~12/10 점심 · 마감 14통이 전부 이 길이었고, 차이는 토스 = KRX + 넥스트레이드,
      네이버 = KRX 만이라 생기는 것이지 네이버 값이 틀린 게 아니었다). 사유는 런 기록에만 남긴다.
    - 오늘 날짜 행이 네이버 · 토스 둘 다 없을 때만 None(= 묵은 값 금지, 화면은 「집계 중」).
    - 토스 키가 없어 교차검증이 불가하면 agree=None 으로 통과시킨다(네이버 단독값은
      사용자가 대조하는 그 값이라 '틀린 값'이 아니다).
    """
    now = now or datetime.datetime.now(KST)
    today = today or now.strftime("%Y-%m-%d")
    nrows, psrc = portal_daily(market, bizdate=today.replace("-", ""))
    nav = next((r for r in reversed(nrows) if r["date"] == today), None)
    if not nav:
        log(f"포털 기준({psrc})에 {today} 행 없음")
    trows = toss_daily(market)
    tos = next((r for r in reversed(trows) if r["date"] == today), None)
    if not nav:
        # 네이버 단독 실패로 수급을 통째로 버리지 않는다. 2026-09-21 실측: 네이버
        # investorDealTrendDay 가 HTTP 410(Gone) 으로 제거됐다(.naver·.nhn·레퍼러 모두
        # 동일). 그대로 두면 수급 줄이 영영 안 뜨는데, 그 침묵은 '수급이 없는 날'과
        # 구별되지 않는다. 토스가 오늘 행을 가지고 있으면 그 값을 쓰되, 교차검증을
        # 못 했다는 사실을 primary/cross/agree 에 남겨 카드·본문이 그대로 밝히게 한다.
        if not tos:
            log("네이버·토스 모두 오늘 행 없음 — 수급 표기 생략")
            return None
        out = {"date": today, "primary": "toss", "cross": None, "agree": None,
               "maxDiffPct": None, "verified": "unavailable", "confirmed": False, "reason": ""}
        out.update({k: tos[k] for k in _KEYS})
        upd = str(tos.get("updatedAt") or "")
        m = re.match(r"^\d{4}-\d\d-\d\dT(\d\d):", upd)
        out["confirmed"] = bool(m and int(m.group(1)) >= CONFIRM_TOSS_HOUR) or (
            today == now.strftime("%Y-%m-%d") and now.hour >= CONFIRM_CLOCK_HOUR)
        out["reason"] = ("확정" if out["confirmed"] else "잠정") + " · 토스 단독"
        log(f"{market} {today} 토스 단독 외국인 {out['foreign']:+,.0f} "
            f"기관 {out['inst']:+,.0f}억 ({out['reason']})")
        return out
    out = {"date": today, "primary": psrc, "cross": "toss" if tos else None,
           "agree": None, "maxDiffPct": None, "verified": True if tos else "unavailable",
           "confirmed": False, "reason": ""}
    out.update({k: nav[k] for k in _KEYS})
    if tos:
        bad = gross_mismatch(nav, tos)
        ok, worst = agree(nav, tos)
        out["agree"], out["maxDiffPct"] = ok, round(worst * 100, 1)
        if bad:                                       # 숫자는 싣는다(D2) — 「검증 안 됨」 표시만 단다
            log(f"교차검증 실패({bad}) — 네이버 값을 잠정으로 싣음(검증 안 됨)")
            out.update(verified=False, agree=False, note="검증 안 됨", mismatch=bad)
    # 확정 판정은 **시계가 기본**이고 토스 updatedAt 은 그것을 앞당기는 보조 신호다.
    # (CI 에선 토스 라이브가 403 이라 교차검증이 스냅샷 경로를 타는데, 스냅샷 행에는
    #  updatedAt 이 없다. 판정이 updatedAt 에만 매달려 있으면 20시에도 '잠정'이 되어
    #  확정 수급 줄이 프로덕션에서 영영 안 뜬다 — 2026-09-11 20시 런 실측.)
    upd = str((tos or {}).get("updatedAt") or "")
    m = re.match(r"^\d{4}-\d\d-\d\dT(\d\d):", upd)
    out["confirmed"] = bool(m and int(m.group(1)) >= CONFIRM_TOSS_HOUR) or (
        today == now.strftime("%Y-%m-%d") and now.hour >= CONFIRM_CLOCK_HOUR)
    out["reason"] = ("확정" if out["confirmed"] else "잠정")
    log(f"{market} {today} 외국인 {out['foreign']:+,.0f} 기관 {out['inst']:+,.0f} "
        f"개인 {out['retail']:+,.0f}억 ({out['reason']}, 일치={out['agree']}, "
        f"최대차={out['maxDiffPct']}%)")
    return out


def week_sum(market="KOSPI", days=5):
    """최근 `days` 영업일 외국인·기관 순매수 합 → {from, to, days, foreign, inst} / 실패 시 None.

    주간 카드용. 일별 표시와 **같은 소스(네이버)** 를 쓴다 — 종전엔 주간 합계는 토스
    시계열, 일별 타일은 다른 값이라 같은 카드 안에서 기준이 갈렸다.
    """
    rows = portal_daily(market)[0][-days:]
    if len(rows) < days:
        # 네이버가 죽어 있을 때(2026-09-21 HTTP 410) 주간 합계까지 사라지지 않게.
        # 일별 표시도 같은 상황이면 토스를 쓰므로 소스가 갈리지 않는다.
        rows = toss_daily(market)[-days:]
    if len(rows) < days:
        return None
    return {"from": rows[0]["date"], "to": rows[-1]["date"], "days": len(rows),
            "foreign": sum(r["foreign"] for r in rows),
            "inst": sum(r["inst"] for r in rows)}


def asof_label(inv, lang_ko=True):
    """카드 타일용 as-of 라벨 — '09-11 확정' / '09-11 잠정'."""
    if not inv:
        return ""
    d = str(inv.get("date") or "")[5:]
    tail = inv.get("reason") or ""
    if not lang_ko:
        tail = {"확정": "final", "잠정": "provisional"}.get(tail, tail)
    return f"{d} {tail}".strip()


if __name__ == "__main__":                                   # 수동 점검
    import sys
    sys.path.insert(0, __file__.rsplit("\\", 1)[0] if "\\" in __file__ else ".")
    for mkt in ("KOSPI", "KOSDAQ"):
        n = {r["date"]: r for r in naver_daily(mkt)}
        t = {r["date"]: r for r in toss_daily(mkt)}
        print(f"== {mkt}")
        for d in sorted(set(n) & set(t), reverse=True)[:5]:
            ok, worst = agree(n[d], t[d])
            print(f"  {d} 네이버 외인{n[d]['foreign']:+9,.0f} 토스{t[d]['foreign']:+9,.0f} "
                  f"| 일치={ok} 최대차={worst * 100:.1f}% | gross={gross_mismatch(n[d], t[d])}")
        print(f"  verified_latest → {verified_latest(mkt)}")
