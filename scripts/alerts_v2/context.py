"""판정 문맥 — data.json · bundles · registry · mer_signals · 달력을 한 번 읽고, 값의 단일 원천을 준다.

`value(target)` 는 번들(화면과 같은 값)에서 먼저 찾고, 없으면 레지스트리 dataPath 로 data.json 을 본다.
`series(target, n)` 은 레지스트리 seriesPath(없으면 dataPath) 의 일봉 n개 [{date, close}] 를 준다.
사전 · 레지스트리 밖의 종목(국내 6자리 · 미국 티커 — 사용자 조건의 대상)은 `stock(target)` 이 값을 대고,
같은 다섯 함수가 그것을 그대로 돌려준다(아래 「종목」 절).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import re
import sys
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUNDLE_FILES = ("home", "market-domestic", "market-global", "market-fxrates", "market-commodities",
                "market-macro", "market-flows", "market-realestate", "lens", "meta")

# 사전 대상 id → 레지스트리 id 가 다를 때의 별칭(레지스트리에 없는 번들 칸 포함)
# vix · ff_target 은 레지스트리 id 가 그대로다(vix_us · ff_target_us 라는 행은 없다 — 2026-10-05 실측, 값이 늘 None 이었다).
ALIASES = {
    "btc": "btc", "vix": "vix", "move": "move", "fear_greed": "fear_greed", "vkospi": "vkospi",
    "t10y2y": "t10y2y_us", "ff_target": "ff_target", "gold_premium": "gold_premium",
}
# 메르 렌즈 지표 id → 레지스트리 id. 대부분은 dataPath 비교로 이어지고, 이어지지 않는 것만 적는다.
# 렌즈는 일본 국채를 mer_series.jgb 에서 읽어 경로가 레지스트리(yieldCurve.jp)와 다르다.
LENS_ALIASES = {"jgb10y": "jp10y", "jgb30y": "jp30y"}
# 레지스트리에 행이 없는 대상의 가상 행 — 사전이 쓰는데(C1 기본 켜짐 · C7 대상) build_indicators 가 만들지 않는다.
EXTRA_ROWS = {
    "jp30y": {"id": "jp30y", "label": "일본 국채 30년", "short": "일본 국채 30년", "unit": "%", "decimals": 3,
              "dataPath": "yieldCurve.jp:30Y"},
}
FRESH_STATES = ("live", "prev", "stale", "kept", "missing")    # 번들 신선도 5종(meta.json states)
# 허브(Worker GET /live — LiveHub DO, 데이터 신선도 4b). 공개 · 무키 읽기라 비밀이 없다. peek=1 = 시청자로 세지 않는 읽기.
LIVE_URL = os.environ.get("LIVE_URL", "https://ecom-dashboard-proxy.e-hcg.workers.dev/live")
LIVE_KEYS = ("kospi", "kosdaq", "sp500", "nasdaq", "sox", "btc",      # A1 지수 + 비트코인(A4)
             "nikkei", "hsi", "shanghai",                            # A1 아시아(원천 15분 지연)
             "usdkrw", "gold", "silver", "copper", "wti", "brent", "natgas")   # A2 환율 · A3 원자재(선물 10분 지연)
# 원천이 늦게 주는 칸은 그 지연만큼 나이 한도를 늘린다 — 15분 한도로는 15분 늦은 아시아 지수가 한 번도 못 들어왔다(10-06 뒤 판정 0건)
LIVE_DELAYED_AGE = dt.timedelta(minutes=30)
LIVE_DELAYED = ("nikkei", "hsi", "shanghai", "gold", "silver", "copper", "wti", "brent", "natgas")
LIVE_UNIT_GAP = 0.3          # 허브 값과 묶음 값이 이만큼 넘게 다르면 단위가 다른 것으로 보고 쓰지 않는다
LIVE_MAX_AGE = dt.timedelta(minutes=15)                            # 원천 시각이 이보다 오래된 허브 값은 쓰지 않는다
KR_CODE = re.compile(r"[0-9][0-9A-Z]{5}")         # 국내 종목 코드(check_alerts.KR_CODE 와 같은 꼴 — 신규 ETF 0018Z0)
US_TICKER = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")  # 미국 티커. 사전 · 레지스트리 id 는 소문자라 겹치지 않는다(2026-10-09 127행 실측)


RELEASE_LIGHT_MIN = 35       # 발표 뒤 이만큼은 매분 도는 light 런만 발표 결과를 판정한다(Worker 가 30분까지 매분 깨운다)
DECISION_COUNT_MIN = 3       # 금리 결정 — 나스닥이 발표 직후 몇 분은 결정 전 값을 준다. 1분 간격으로 세면 4회 확인이 4분 만에 찬다


def _minutes(a, b) -> float:
    try:
        return (dt.datetime.fromisoformat(b) - dt.datetime.fromisoformat(a)).total_seconds() / 60
    except (TypeError, ValueError):
        return 1e9


RELEASE_FULL_MIN = 38        # 풀 런은 이 뒤부터 — 3분 틈은 light 런의 원장 커밋이 올라갈 시간


def release_lane(e: dict, now: dt.datetime) -> str:
    """이 일정을 지금 판정할 런 — "light" | "full" | ""(넘겨주는 틈 · 발표 전). 두 런이 서로 다른 원장 사본으로 같은 발표를 두 번
    알리지 않게 시간으로 가른다. 나스닥 일정 표 밖의 일정(한국 고용 · 일본은행 등)은 풀 런만 값을 채우므로 늘 풀 런이다."""
    import consensus
    if e.get("name") not in consensus.CONSENSUS_MAP:
        return "full"
    at = consensus._release_kst(e)
    if at is None:
        return "full"
    age = (now - at).total_seconds() / 60
    return "" if age < 0 else "light" if age <= RELEASE_LIGHT_MIN else "full" if age > RELEASE_FULL_MIN else ""


def is_stock(target) -> bool:
    t = str(target or "")
    return bool(KR_CODE.fullmatch(t) or US_TICKER.fullmatch(t))


def _tenor_row(node, tenor: str):
    """yieldCurve.<나라> 의 만기 행. `series` 가 [{tenor, data:[{date, value}]}] 이고 `current` 는 값만 든 목록이다."""
    if not isinstance(node, dict):
        return None
    for key in ("series", "current"):
        rows = node.get(key)
        if isinstance(rows, list):
            hit = next((r for r in rows if isinstance(r, dict) and r.get("tenor") == tenor), None)
            if hit is not None:
                return hit
    return None


PROVISIONAL_KINDS = ("장중", "참고")   # 공식 속보 · 월 전체 잠정은 알림에 쓴다(규칙 6)


def provisional(leaf) -> bool:
    """알림 문턱에 쓰지 않는 잎 — kind 「장중」 「참고」 「1~N일 잠정」(월 일부 누계), 또는 비공식 표식. 확정값과 공식 속보(Eurostat)·월 전체 잠정(관세청)은 쓴다(점검 규칙 6)."""
    if not isinstance(leaf, dict):
        return False
    k = str(leaf.get("kind") or "")
    return (k in PROVISIONAL_KINDS or (k.startswith("1~") and k.endswith("잠정"))
            or leaf.get("unofficial") is True or leaf.get("official") is False)


def _get(obj, path: str):
    """점 경로 + `a.b:10Y`(만기) 지원. 없으면 None."""
    cur = obj
    for part in path.split("."):
        tenor = None
        if ":" in part:
            part, tenor = part.split(":", 1)
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit():
            cur = cur[int(part)] if int(part) < len(cur) else None
        else:
            return None
        if tenor is not None:
            cur = _tenor_row(cur, tenor)
        if cur is None:
            return None
    return cur


def _check_alerts():
    """옛 종목 알림 모듈 — 종목을 물을 때만 읽는다(판정 · 재생 · 테스트는 네트워크를 안 쓴다)."""
    scripts = os.path.join(ROOT, "scripts")
    if scripts not in sys.path:
        sys.path.append(scripts)
    import check_alerts
    return check_alerts


def _last_point(rows: list):
    """일봉 목록의 끝 값(close 또는 value). 없으면 None."""
    for r in reversed(rows):
        if isinstance(r, dict):
            v = r.get("close", r.get("value"))
            if v is not None:
                return v
    return None


def _yahoo_btc(timeout: float = 6.0) -> dict | None:
    """Yahoo chart 메타 — 비트코인 지금 값 · 소스 시각. 네트워크 실패는 None."""
    import requests
    import quote_base
    r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/BTC-USD?range=5d&interval=30m",
                     headers={"User-Agent": "Mozilla/5.0 (economic-site-bot)"}, timeout=timeout)
    r.raise_for_status()
    q = quote_base.from_chart("BTC-USD", r.json())           # 전일 = 바로 전날(UTC) 끝 값 — 화면 · 허브와 같은 규칙
    return {"price": q["price"], "prev": q["base"], "at": q["at"]} if q else None


def _live_hub(timeout: float = 3.0) -> dict:
    """허브 시장 칸 {대상: {p, c, cp, t(원천 시각), src, closed?}}. 실패는 예외(부르는 쪽이 삼킨다)."""
    import requests
    r = requests.get(LIVE_URL, params={"peek": "1"}, headers={"User-Agent": "economic-site-bot"}, timeout=timeout)
    r.raise_for_status()
    return (r.json() or {}).get("items") or {}


def _drop_marks(s: dict) -> None:
    """실시간 값으로 덮은 띠 — 묶음을 만들 때의 신선도와 의심 표시는 옛 값의 것이다."""
    for k in ("fresh", "suspect", "flag"):
        s.pop(k, None)


def _when(v) -> dt.datetime | None:
    """ISO 시각 → aware datetime(시간대 없으면 KST). 날짜만이거나 못 읽으면 None."""
    s = str(v or "")
    if "T" not in s:
        return None
    try:
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=KST)


@dataclass
class Context:
    now: dt.datetime
    data: dict
    bundles: dict
    registry: dict               # id → 행
    mer: dict
    root: str = ROOT
    _strip: dict = field(default_factory=dict)
    _stocks: dict = field(default_factory=dict)      # 종목 → 값 칸(None = 장 밖 · 휴장 · 조회 실패), 한 런 캐시
    _snaps: dict = field(default_factory=dict)       # 종목 → check_alerts 스냅샷(None = 실패), 한 런 캐시
    _stock_rows: dict | None = None                  # 묶음의 종목 행(값은 오늘 live 칸만) — 처음 물을 때 만든다
    redact_codes: bool = False                       # 참 = 멤버 판정 중 — 종목 조회 실패 로그에 코드를 찍지 않는다(run._pipeline_b)
    release_run: str = ""                            # "light" · "full" = 이 런이 맡은 발표만 판정(release_lane). 빈칸 = 가르지 않음
    hub_err: str = ""                                # 허브 값을 못 받은 까닭(예외 이름) — 런 로그 한 줄용

    @classmethod
    def load(cls, now: dt.datetime | None = None, root: str = ROOT) -> "Context":
        now = now or dt.datetime.now(KST)
        with open(os.path.join(root, "data.json"), encoding="utf-8") as f:
            data = json.load(f)
        bundles = {}
        for name in BUNDLE_FILES:
            p = os.path.join(root, "bundles", f"{name}.json")
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    bundles[name] = json.load(f)
        reg_rows = bundles.get("registry") or []
        if not reg_rows:
            p = os.path.join(root, "bundles", "registry.json")
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    reg_rows = json.load(f)
        if isinstance(reg_rows, dict):
            reg_rows = reg_rows.get("items") or reg_rows.get("rows") or []
        registry = {r["id"]: r for r in reg_rows if isinstance(r, dict) and "id" in r}
        mer = {}
        p = os.path.join(root, "mer_signals.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                mer = json.load(f)
        ctx = cls(now=now, data=data, bundles=bundles, registry=registry, mer=mer, root=root)
        ctx._index_strips()
        return ctx

    # ---- 번들 띠 색인(화면과 같은 값) ----
    def _index_strips(self) -> None:
        """띠(strip)를 먼저, 그다음 보기(views) 안의 같은 모양 행을 색인한다.

        VIX · MOVE · 공포탐욕 · 미 30년 · 장단기 금리차는 띠에 없고 보기 칸에만 있다(2026-10-05 실측 137개 id,
        같은 id 가 두 곳에서 다른 값인 경우 0). 렌즈 묶음의 트리거 행은 state 가 crossed/below 라 걸러진다."""
        for b in self.bundles.values():
            if isinstance(b, dict):
                for s in (b.get("strip") or []):
                    if isinstance(s, dict) and s.get("id"):
                        self._strip.setdefault(s["id"], s)

        def walk(o):
            if isinstance(o, dict):
                if (o.get("id") and "value" in o
                        and (o.get("fresh") or o.get("state")) in FRESH_STATES):
                    self._strip.setdefault(o["id"], o)
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        for name, b in self.bundles.items():
            if isinstance(b, dict) and name != "meta":
                walk(b.get("views"))

    def apply_live_kr(self, quote=None) -> list[str]:
        """코스피 · 코스닥 띠를 네이버 실시간 값으로 바꾼다(결정 D8, 2026-11-20) — 판정 · 브리핑이 매분 같은 값을 본다.

        번들은 10분 묶음이라 급변 경보가 중간값 20분 늦었고(11/13~11/20 7건), 등락이 다른 기준값으로 계산돼 있었다
        (11/20 11:56 코스피 −3.71% vs 실제 −4.70%). 등락률 = 공식 전날 종가 대비. 오늘 09:00 전 값은 state=prev(개장 가드).
        quote(target, now) 를 주입하면 그것을 쓴다(시험). 바꾼 대상 목록을 돌려준다."""
        if quote is None:
            scripts = os.path.join(ROOT, "scripts")
            if scripts not in sys.path:
                sys.path.append(scripts)
            import naver_realtime
            quote = naver_realtime.quote
        done = []
        for t in ("kospi", "kosdaq"):
            try:
                q = quote(t, self.now)
            except Exception:                              # noqa: BLE001 — 실패하면 번들 값 그대로
                q = None
            if not q:
                continue
            s = dict(self.strip(t) or {"id": self.rid(t)})
            s.update(value=q["value"], change=q.get("change"), changePct=q["changePct"], asOf=q["asOf"],
                     state="live" if q.get("live") else "prev", src="naver",
                     srcAt=q["asOf"])                      # 옛 묶음 시각을 남기면 자료 파일이 20분 멈출 때 급변 판정도 멈춘다
            _drop_marks(s)
            self._strip[self.rid(t)] = s
            node = (self.data.get("indices") or {}).get(t.upper())
            if isinstance(node, dict) and q.get("live"):    # data.json 을 읽는 곳(옛 카드 · 휴장 판정)도 같은 값
                node.update(price=q["value"], change=q["changePct"])
            done.append(t)
        return done

    def apply_live_btc(self, quote=None) -> list[str]:
        """비트코인(24시간) 값을 Yahoo 실시간으로 바꾼다 — A4 가 light 런(장외 5분)에서 돌 때 시세가 수집 런(매시)만큼 묵지 않게.

        일봉 끝 봉(UTC 날짜)의 종가를 지금 값으로 고치거나 새 날짜면 봉을 붙이고, 띠를 live 로 세운다(srcAt = 소스 시각).
        quote() -> {"price", "prev", "at"(ISO)} 를 주입하면 그것을 쓴다(시험). 못 받으면 번들 값 그대로 — 바꾼 대상 목록을 돌려준다."""
        try:
            q = (quote or _yahoo_btc)()
        except Exception:                                  # noqa: BLE001 — 실패하면 번들 값 그대로
            q = None
        if not q or not q.get("price") or not q.get("at"):
            return []
        at = dt.datetime.fromisoformat(q["at"])
        if at > self.now + dt.timedelta(minutes=5) or abs(q["price"] / (q.get("prev") or q["price"]) - 1) > 0.5:
            return []                                      # 미래 시각 · 터무니없는 값은 버린다
        row = self.row("btc") or {}
        bars = _get(self.data, row.get("seriesPath") or row.get("dataPath") or "")
        if not isinstance(bars, list):
            return []
        day = at.astimezone(dt.timezone.utc).date().isoformat()
        if bars and isinstance(bars[-1], dict) and bars[-1].get("date") == day:
            bars[-1]["close"] = q["price"]
        elif not bars or str(bars[-1].get("date")) < day:
            bars.append({"date": day, "close": q["price"]})
        prev = q.get("prev") or (bars[-2]["close"] if len(bars) >= 2 else None)   # 일봉은 자정 직후 전날 칸이 빠져 이틀 앞 봉이 잡힌다
        s = dict(self.strip("btc") or {"id": "btc"})
        s.update(value=q["price"], changePct=round((q["price"] / prev - 1) * 100, 2) if prev else None, state="live",
                 asOf=at.astimezone(KST).isoformat(timespec="seconds"), srcAt=at.astimezone(KST).isoformat(timespec="seconds"))
        _drop_marks(s)
        self._strip["btc"] = s
        return ["btc"]

    def apply_live_hub(self, fetch=None) -> list[str]:
        """허브 값(LiveHub — 국내 · 미국 지수 네이버 실시간, 비트코인 Yahoo)을 지금 값보다 새로울 때만 쓴다(데이터 신선도 4b).

        light 런이 apply_live_kr · apply_live_btc 다음에 부른다 — 해외 지수 · 환율 · 원자재는 이것만 분 단위 값이고, 나머지는 직접
        받기가 실패했을 때의 대체다. 쓰는 조건: 장이 열린 칸(closed 아님) · 원천 시각이 15분(늦게 주는 원천은 30분) 안(5분 넘게 앞서지 않음) · 지금 값의
        시각(띠 srcAt · asOf, 잎 srcAt 중 가장 늦은 것)보다 나중. 비트코인은 apply_live_btc 로 넘긴다(A4 는 일봉 끝 봉을 본다).
        임계 · 원장 키는 그대로다 — 같은 런 규칙에 더 새로운 값만 댄다. fetch() -> items 를 주입하면 그것을 쓴다(시험).
        못 받으면 아무것도 안 바꾸고 까닭을 hub_err 에 둔다. 바꾼 대상 목록을 돌려준다."""
        try:
            items = (fetch or _live_hub)()
        except Exception as e:                             # noqa: BLE001 — 허브가 없어도 런은 종전 값으로
            self.hub_err = type(e).__name__
            return []
        if not isinstance(items, dict):
            self.hub_err = "bad_body"
            return []
        done = []
        for t in LIVE_KEYS:
            it = items.get(t)
            if not isinstance(it, dict) or it.get("closed"):
                continue
            p, cp, at = it.get("p"), it.get("cp"), _when(it.get("t"))
            if not isinstance(p, (int, float)) or p <= 0 or not isinstance(cp, (int, float)) or cp <= -100 or at is None:
                continue
            if not -dt.timedelta(minutes=5) <= self.now - at <= (LIVE_DELAYED_AGE if t in LIVE_DELAYED else LIVE_MAX_AGE):
                continue
            s = self.strip(t) or {}
            was = s.get("value")
            if isinstance(was, (int, float)) and was > 0 and abs(p / was - 1) > LIVE_UNIT_GAP:
                continue
            cur = [x for x in (_when(s.get("srcAt")), _when(s.get("asOf")), self.src_at(t)) if x is not None]
            if cur and at <= max(cur):
                continue
            if t == "btc":
                if self.apply_live_btc(lambda: {"price": float(p), "prev": p / (1 + cp / 100), "at": at.isoformat()}):
                    done.append(t)
                continue
            kst = at.astimezone(KST).isoformat(timespec="seconds")
            s = dict(s or {"id": self.rid(t)})
            s.update(value=float(p), change=it.get("c"), changePct=float(cp), asOf=kst, srcAt=kst, state="live",
                     src=str(it.get("src") or "live"))
            _drop_marks(s)
            self._strip[self.rid(t)] = s
            done.append(t)
        return done

    def apply_live_calendar(self, seen: dict | None, fetch=None) -> dict:
        """발표 뒤 30분 안의 일정에 나스닥 발표값을 직접 채운다(light 런, 매분) → 다음 런이 이을 기록 {「날짜|이름」: 행}.

        종전엔 매시 · 발표 깨움 풀 런이 받아 커밋한 값만 판정해 발표에서 알림까지 중앙 17분이 걸렸다. 값을 고르고 확정을 세는 규칙은
        consensus.apply_consensus 그대로다(같은 값을 두 번 이어 받아야 알린다) — seen 이 지난 런의 첫 값을 잇는다. 못 받으면 묶음 값
        그대로 둔다: 풀 런이 먼저 확정한 값이 있으면 그것으로 판정한다."""
        import consensus
        rows = [e for e in self.calendar if release_lane(e, self.now) == "light" and e.get("name") in consensus.CONSENSUS_MAP]
        if not rows:
            return {}
        seen = seen if isinstance(seen, dict) else {}
        key = lambda e: f"{e.get('iso')}|{e.get('name')}"            # noqa: E731
        prev = []
        for e in rows:
            old = seen.get(key(e))
            newer = isinstance(old, dict) and str(old.get("consAt") or "") > str(e.get("consAt") or "")
            prev.append(dict(e, **old) if newer else dict(e))
        hist = (((self.data.get("economicCalendar") or {}).get("consensusHistory") or {}).get("series")) or {}
        try:
            consensus.apply_consensus(rows, prev, now=self.now.astimezone(KST), pause=0, hist=hist,
                                      fetch=fetch or (lambda q: consensus.fetch_day(q, timeout=8)))
        except Exception as e:                             # noqa: BLE001 — 발표값을 못 받아도 급변 판정은 돈다
            print(f"[v2] 발표값 직접 조회 실패: {type(e).__name__}")
        from check_releases import DECISION_NAMES
        for e, old in zip(rows, prev):
            if e.get("actN") == 1 or not old.get("actAt"):
                e["actAt"] = e.get("consAt")
            elif (e.get("actN") or 0) > (old.get("actN") or 0) and e.get("name") in DECISION_NAMES \
                    and _minutes(old["actAt"], e.get("consAt")) < DECISION_COUNT_MIN:
                e["actN"], e["actAt"] = old["actN"], old["actAt"]      # 결정 일정은 매분 물어도 확인 횟수는 3분에 한 번만 센다
            else:
                e["actAt"] = e.get("consAt") if e.get("actN") != old.get("actN") else old["actAt"]
        return {key(e): {k: e[k] for k in ("act", "fore", "prev", "actSrc", "actN", "actAt", "consSrc", "consAt") if e.get(k)} for e in rows}

    def apply_live_tiles(self) -> list[str]:
        """발송 직전 보정(send_kakao_digest.apply_live_quotes)이 data 에 심은 카드 오버레이(_liveTiles)를 번들 띠에 옮긴다.

        지금은 미국 10년(^TNX) 하나 — 번들 값은 FRED 라 S&P 보다 하루 늦었고(11/23~12/11 아침 15통 모두, 「+0bp」 3번),
        보정 값은 data 에만 들어가 띠를 읽는 브리핑에 닿지 않았다(T2, 2026-12-11). 값의 날짜(asOf)를 모르면 옮기지 않는다 —
        새 값에 옛 날짜가 붙으면 꼬리표가 거짓말을 한다. 바꾼 대상 목록을 돌려준다."""
        tile = ((self.data or {}).get("_liveTiles") or {}).get("US10Y") or {}
        v, day = tile.get("value"), str(tile.get("asOf") or "")[:10]
        if not isinstance(v, (int, float)) or not day:
            return []
        s = dict(self.strip("us10y") or {"id": self.rid("us10y"), "unit": "%"})
        if str(s.get("asOf") or "")[:10] > day:
            return []                                      # 번들 값이 더 새롭다
        bp = tile.get("change")
        s.update(value=round(float(v), 3), change=(bp / 100 if isinstance(bp, (int, float)) else None), asOf=day,
                 src="yahoo")
        s.pop("changePct", None)
        self._strip[self.rid("us10y")] = s
        return ["us10y"]

    def src_at(self, target: str):
        """값이 소스에서 매겨진 시각(srcAt, KST aware) — 번들 띠 → data.json 시세 잎 순. 모르면 None(= 가드 없음)."""
        cands = [(self.strip(target) or {}).get("srcAt")]
        row = self.row(target)
        leaf = _get(self.data, row["dataPath"]) if row and row.get("dataPath") else None
        if isinstance(leaf, dict):
            cands.append(leaf.get("srcAt"))
        for c in cands:
            try:
                t = dt.datetime.fromisoformat(str(c)) if c else None
            except ValueError:
                t = None
            if t is not None:
                return t if t.tzinfo else t.replace(tzinfo=KST)
        return None

    def rid(self, target: str) -> str:
        return ALIASES.get(target, target)

    def row(self, target: str) -> dict | None:
        """레지스트리 행(없으면 가상 행 EXTRA_ROWS)."""
        r = self.rid(target)
        return self.registry.get(r) or EXTRA_ROWS.get(r)

    def strip(self, target: str) -> dict | None:
        return self._strip.get(self.rid(target))

    def read_main(self, target: str) -> dict | None:
        """읽는 값의 큰 숫자 칸(scripts/read_values.py read.main) — 번들 칸 → 레지스트리 dataPath 잎. 없으면 None."""
        s = self.strip(target)
        rd = (s or {}).get("read")
        if not isinstance(rd, dict):
            row = self.row(target)
            leaf = _get(self.data, row["dataPath"]) if row and row.get("dataPath") else None
            rd = leaf.get("read") if isinstance(leaf, dict) else None
        m = (rd or {}).get("main") if isinstance(rd, dict) else None
        return m if isinstance(m, dict) and m.get("value") is not None else None

    def value(self, target: str):
        """현재값(화면 값과 같은 원천). 번들 띠 → 레지스트리 dataPath 순."""
        s = self.strip(target)
        if s and s.get("value") is not None:
            return s["value"]
        row = self.row(target)
        if row and row.get("dataPath"):
            v = _get(self.data, row["dataPath"])
            if provisional(v):
                return None
            if isinstance(v, dict):
                if isinstance(v.get("data"), list):            # 만기 행(yieldCurve) — 끝 점
                    return _last_point(v["data"])
                return v.get("value", v.get("price", v.get("rate")))
            if isinstance(v, list):                            # 일봉 목록(가상자산) — 끝 종가
                return _last_point(v)
            return v
        q = self.stock(target)
        return q["value"] if q else None

    def scale(self, target: str):
        """화면 축척 — 화면 값 = 원본 ÷ scale(app lib/format.ts scaled, 예: 엔/원 0.01 → 100엔당 원). 번들 띠 → 레지스트리, 없으면 None."""
        return (self.strip(target) or {}).get("scale") or (self.row(target) or {}).get("scale")

    def change_pct(self, target: str):
        s = self.strip(target)
        if s and s.get("changePct") is not None:
            return s["changePct"]
        q = self.stock(target)
        return q["changePct"] if q else None

    def fresh(self, target: str) -> str:
        """번들 신선도 5종. 번들 칸은 `state` 로 싣는다. 번들에 없고 data.json 에만 값이 있으면 prev(직전 값)."""
        s = self.strip(target)
        if s:
            return s.get("fresh") or s.get("state") or "missing"
        q = self.stock(target)
        if q:
            return q["fresh"]
        return "prev" if self.value(target) is not None else "missing"

    def as_of(self, target: str) -> str:
        """기준 시각. 번들 칸 asOf → data.json 잎의 as_of/period → 일봉 끝 날짜 → 오늘."""
        s = self.strip(target)
        if s and s.get("asOf"):
            return s["asOf"]
        row = self.row(target)
        if row and row.get("dataPath"):
            v = _get(self.data, row["dataPath"])
            if isinstance(v, dict):
                a = v.get("as_of") or v.get("asOf") or v.get("period")
                if a:
                    return str(a)
        q = self.stock(target)
        if q:
            return q["asOf"]
        ser = self.series(target, 1)
        if ser and ser[-1].get("date"):
            return str(ser[-1]["date"])
        return self.now.date().isoformat()

    def series(self, target: str, n: int = 400) -> list[dict]:
        row = self.row(target) or {}
        path = row.get("seriesPath") or row.get("dataPath")
        if not path:
            if not self.stock(target):                     # 장 밖 · 휴장 · 사전 밖 대상이면 비교하지 않는다
                return []
            sn = self._snap(str(target)) or {}
            cl = sn.get("closes") or []
            hi, lo = sn.get("highs") or [], sn.get("lows") or []
            ok = len(hi) == len(lo) == len(cl)             # 장중 고가 · 저가(52주 판정) — 칸이 어긋나면(야후 빈 봉) 종가만
            return [{"date": d, "close": c, "high": hi[i] if ok else None, "low": lo[i] if ok else None}
                    for i, (d, c) in enumerate(zip(sn.get("dates") or [], cl))][-n:]
        v = _get(self.data, path)
        if provisional(v):
            return []
        if isinstance(v, dict) and "data" in v:
            v = v["data"]
        if isinstance(v, dict) and "history" in v:          # economicIndicators 잎: {날짜: 값}
            h = v["history"]
            v = [{"date": k, "close": h[k]} for k in sorted(h)]
        if not isinstance(v, list):
            return []
        out = [{"date": r.get("date"), "close": r.get("close", r.get("value"))} for r in v if isinstance(r, dict)]
        return out[-n:]

    # ---- 종목(국내 6자리 · 미국 티커) — 사전 · 레지스트리 밖 대상. 사용자 조건(U1 · U2 · B1)만 묻는다 ----
    def stock(self, target) -> dict | None:
        """종목의 지금 값 {value, changePct, asOf, fresh, name} 또는 None — 한 런에 종목당 한 번.

        옛 종목 알림(check_alerts._PrefsCtx.quote · 현행 루프)과 같은 규칙: 장 밖(is_market_open)이면 보지 않는다(멈춘 시세),
        휴장(마지막 일봉이 오늘 아님) · 오염(가격 0 이하 · 하루 등락 상한 초과) · 조회 실패면 None.
        값은 직접 조회(지금 값)가 먼저, 그게 없을 때만 묶음의 그 종목 행(오늘 live 칸 — 최대 ~25분 늦다)."""
        t = str(target or "")
        if t in self._stocks:
            return self._stocks[t]
        q = None
        if is_stock(t) and self.strip(t) is None and self.row(t) is None:
            ca = _check_alerts()
            kr = bool(KR_CODE.fullmatch(t))
            if ca.is_market_open("KR" if kr else "US", self.now.astimezone(KST)):
                b = self._bundle_stock(t) if kr else None
                sn = self._snap(t)
                if sn:
                    q = {"value": sn["price"], "changePct": sn.get("pct"), "fresh": "live",
                         "asOf": (sn.get("dates") or [self.now.astimezone(KST).date().isoformat()])[-1]}
                elif b and b["_live"]:
                    q = {"value": b["price"], "changePct": b.get("chgPct"), "asOf": b["_asOf"], "fresh": "live"}
                if q:
                    flows = ((self.data.get("stockFlows") or {}).get("items") or {}).get(t) or {}
                    q["name"] = (b or {}).get("short") or (b or {}).get("name") or flows.get("name") or t
        self._stocks[t] = q
        return q

    def _snap(self, t: str):
        """옛 종목 알림의 시세 길 그대로(check_alerts.get_snapshot: 국내 네이버 → 야후 .KS/.KQ, 미국 야후) — 실패도 기억."""
        if t not in self._snaps:
            ca = _check_alerts()
            kr = bool(KR_CODE.fullmatch(t))
            why = ""
            # 멤버 조건이 묻는 종목이면 시세 길(get_snapshot → yahoo_snapshot → yahoo_prev_bar_ok 「[quote] {종목} …」 등)의
            # 출력을 통째로 버린다 — 공개 Actions 로그에 멤버 종목이 찍히지 않게(아래 요약 한 줄만 남긴다)
            mute = (contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())) \
                if self.redact_codes else (contextlib.nullcontext(), contextlib.nullcontext())
            try:
                with mute[0], mute[1]:
                    sn = ca.get_snapshot("KR" if kr else "US", t, None)
            except Exception as e:                         # noqa: BLE001 — 한 종목의 실패가 다른 판정을 막지 않는다
                sn, why = None, type(e).__name__
            sane = ca.SANE_MOVE_PCT_KR if kr else ca.SANE_MOVE_PCT_US
            if sn and sn.get("fresh") is False:
                sn, why = None, "휴장 · 묵은 시세"
            elif sn and (sn["price"] <= 0 or abs(sn.get("pct") or 0) > sane):
                sn, why = None, f"오염 의심 {sn['price']} {sn.get('pct')}%"
            if sn is None and self.redact_codes:
                # 멤버 조건이 물은 종목 — 공개 Actions 로그에 멤버의 종목 코드 · 가격이 찍히지 않게 코드 · 사유 없이
                print("[v2] 종목 시세 없음 1건(멤버 조건 · 종목 숨김) — 이 종목만 건너뜀")
            elif sn is None:
                print(f"[v2] 종목 시세 없음 {t}({why or '조회 실패'}) — 이 종목만 건너뜀")
            self._snaps[t] = sn
        return self._snaps[t]

    def _bundle_stock(self, code: str) -> dict | None:
        """묶음(순위 · 시가총액 · 52주 …)의 그 종목 행. 값은 `_live`(칸 state 가 live 이고 asOf 가 오늘 KST 이며 liveUntil 이
        지나지 않음)일 때만 쓰고, 아니면 이름만 쓴다. live 행이 있으면 그것이 이긴다. 장중 목록(거래대금 · 등락)은 수집 시각
        기준으로 live 가 되고 15분 뒤 liveUntil 이 지난다 — 묶음이 늦게 갱신돼도 그 뒤 값을 「지금 값」으로 쓰지 않는다."""
        if self._stock_rows is None:
            self._stock_rows = {}
            today = self.now.astimezone(KST).date().isoformat()

            def unexpired(until):
                try:
                    return dt.datetime.fromisoformat(str(until)) >= self.now
                except (TypeError, ValueError):
                    return False

            def walk(o, st, asof, until):
                if isinstance(o, dict):
                    if "state" in o:                      # 칸의 기준은 state · liveUntil 한 벌 — 위 칸의 liveUntil 을 물려받지 않는다
                        until = o.get("liveUntil")
                    st, asof = o.get("state", st), o.get("asOf", asof)
                    c = str(o.get("code") or "")
                    if KR_CODE.fullmatch(c) and o.get("price") is not None:
                        live = st == "live" and str(asof or "")[:10] == today and unexpired(until)
                        if c not in self._stock_rows or (live and not self._stock_rows[c]["_live"]):
                            self._stock_rows[c] = dict(o, _asOf=today, _live=live)
                    for v in o.values():
                        walk(v, st, asof, until)
                elif isinstance(o, list):
                    for v in o:
                        walk(v, st, asof, until)
            walk(self.bundles, None, None, None)
        return self._stock_rows.get(code)

    @property
    def calendar(self) -> list[dict]:
        return ((self.data.get("economicCalendar") or {}).get("events") or [])

    @property
    def kr_open_today(self) -> bool | None:
        cal = self.data.get("marketCalendarKr") or {}
        today = cal.get("today") or {}
        return today.get("open") if today.get("date") == self.now.date().isoformat() else None
