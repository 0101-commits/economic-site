#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""토스증권 스냅샷 수집기 — **사용자 PC 에서** 실행한다.

왜 PC 인가
----------
토스 Open API 는 클라이언트마다 '허용 IP 목록'을 두고, 목록 밖 IP 의 호출을 막는다
(2026-08-14 실측: 집 IP 통과, GitHub Actions 러너 403, Cloudflare Worker 401
`unidentified-client`). GitHub Actions·Cloudflare 는 출구 IP 가 유동이라 등록 자체가
불가능하다. 그래서 **허용 IP 가 등록된 PC** 에서 이 스크립트가 토스 데이터를 받아
`toss_snapshot.json` 으로 저장·커밋하고, 클라우드의 fetch_data.py 가 그 파일을 읽는다.

PC 가 꺼져 있으면 스냅샷이 낡을 뿐이고, fetch_data.py 의 신선도 가드가 낡은 값을
버리고 기존 소스(pykrx/네이버/Yahoo) 로 그대로 흐른다 — 파이프라인은 멈추지 않는다.

무엇을 담는가
  · indices        코스피·코스닥 (공식 실시간)
  · yieldCurveKr   국고채 2/3/5/10/20/30Y — ECOS 만기 라벨 밀림을 교정하는 근거
  · stockMovers    국내주식 상승/하락 Top10 — 시장별(kospi*·kosdaq*), 기준가 기반 등락률
  · etfMovers      ETF 상승/하락 Top10 (같은 랭킹 응답에서 분리 — 추가 호출 0)
  · rankings       거래대금 상위 + 토스증권 체결 상위(리테일 인기 프록시)
  · investorDaily  코스피 투자자별 순매수(억원)
  · stockData      트래킹 종목별 수급 — 투자자 순매수(주)/공매도/신용/대차/프로그램/경보
  · marketCalendarKr 전일/당일/익영업일 (휴장 판정 정본)
  · usdkrw         토스 고시 환율 (교차검증용)

사용
  python scripts/fetch_toss_snapshot.py            # 수집 후 파일만 갱신
  python scripts/fetch_toss_snapshot.py --push     # 갱신 + 커밋·푸시 (스케줄러용)
환경변수: TOSS_CLIENT_ID, TOSS_CLIENT_SECRET (없으면 아무것도 하지 않고 종료)
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import toss_api                                              # noqa: E402

KST = timezone(timedelta(hours=9))
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT = os.path.join(ROOT, "toss_snapshot.json")

# yieldCurve.kr 10칸 만기축의 슬롯 ↔ 토스 심볼 (fetch_data._TOSS_BOND_SLOTS 와 동일)
BOND_SLOTS = [(4, "KR_BOND_2Y", "2Y"), (5, "KR_BOND_5Y", "5Y"),
              (7, "KR_BOND_10Y", "10Y"), (8, "KR_BOND_20Y", "20Y"),
              (9, "KR_BOND_30Y", "30Y")]


def log(msg):
    print(f"[toss-snap] {msg}", flush=True)


def _session_from_calendar(cal, today):
    """캘린더로 최근 거래일을 고른다 — 오늘이 휴장이면 직전 영업일."""
    t = (cal or {}).get("today") or {}
    if t.get("date") == today and t.get("open") is False:
        return ((cal.get("previousBusinessDay") or {}).get("date")) or today
    return today


def collect():
    """실패한 항목은 넣지 않는다 — 부분 성공도 그대로 쓸모가 있다(날조 금지)."""
    today = datetime.now(KST).strftime("%Y-%m-%d")
    # host: 어느 수집기가 만든 파일인지(pc/oracle). _HASHED_KEYS 밖이라 해시에 안 들어간다.
    snap = {"generatedAt": datetime.now(KST).isoformat(), "source": "토스증권 Open API",
            "host": os.environ.get("TOSS_SNAPSHOT_HOST", "pc")}
    log(f"host={snap['host']}")

    idx = {}
    for name in ("KOSPI", "KOSDAQ"):
        q = toss_api.index_quote(name)
        if q:
            idx[name] = {"price": q["price"], "change": q["change"], "asOf": q["asOf"]}
    if idx:
        snap["indices"] = idx
        log(f"지수 {list(idx)}")

    # 랭킹·등락상위의 as_of = 그 목록이 가리키는 거래일. 종전엔 수집일(today)을 적어
    # 휴장일·장전 런에 전일 랭킹이 '오늘 것'으로 표시됐다(2026-09-24 추석 실측:
    # indices.asOf=09-23 인데 stockMovers.as_of=09-24). 지수 asOf 가 거래소가 준 날짜라
    # 가장 정확하고, 없으면 캘린더(휴장이면 직전 영업일), 그것도 없으면 today.
    cal = toss_api.market_calendar_kr()
    session = (idx.get("KOSPI") or {}).get("asOf") or _session_from_calendar(cal, today)

    spot = toss_api.indicator_prices([s for _, s, _ in BOND_SLOTS] + ["KR_BOND_3Y"])
    if spot:
        cur, prv, series = [None] * 10, [None] * 10, []
        for slot, sym, label in BOND_SLOTS:
            cs = toss_api.indicator_candles(sym, "1d", 200)
            v = spot.get(sym) or (cs[-1]["close"] if cs else None)
            if v is None:
                continue
            cur[slot] = round(v, 3)
            if len(cs) > 21:
                prv[slot] = round(cs[-22]["close"], 3)
            elif cs:
                prv[slot] = round(cs[0]["close"], 3)
            if cs:
                series.append({"tenor": label, "label": label, "toss_symbol": sym,
                               "data": [{"date": c["date"], "value": c["close"]} for c in cs]})
        if any(v is not None for v in cur):
            yc = {"current": cur, "prev_month": prv, "series": series}
            if spot.get("KR_BOND_3Y") is not None:
                yc["extra"] = {"3Y": round(spot["KR_BOND_3Y"], 3)}
            snap["yieldCurveKr"] = yc
            log(f"국고채 {[v for v in cur if v is not None]}")

    # 등락상위 — 한 랭킹 응답을 코스피·코스닥·ETF 로 갈라 담는다(kospi*/kosdaq*/etf*).
    # 종전엔 보통주를 시장 구분 없이 kospiGainers 에 담아 코스피 목록이 코스닥으로 오염됐다(2026-10-02 실측 8/10).
    movers, etf_movers = {}, {}
    for side, rank_type in (("Gainers", "TOP_GAINERS"), ("Losers", "TOP_LOSERS")):
        got = toss_api.movers(rank_type, session)
        for mk in ("KOSPI", "KOSDAQ"):
            if got.get(mk):
                movers[mk.lower() + side] = got[mk]
        if got.get("ETF"):
            etf_movers["etf" + side] = got["ETF"]
    if movers:
        snap["stockMovers"] = movers
        log("등락상위 " + ", ".join(f"{k} {len(v)}건" for k, v in movers.items()))
    if etf_movers:
        snap["etfMovers"] = etf_movers
        log("ETF등락 " + ", ".join(f"{k} {len(v)}건" for k, v in etf_movers.items()))

    # 거래대금 상위 + 토스증권 체결 상위(국내 유일한 리테일 브로커 체결 랭킹)
    rankings = {}
    for key, rank_type in (("tradingAmount", "MARKET_TRADING_AMOUNT"),
                           ("tossAmount", "TOSS_SECURITIES_TRADING_AMOUNT")):
        rows = toss_api.rankings(rank_type, "KR", "1d", limit=20)
        if not rows:
            continue
        meta = toss_api.stocks([r["code"] for r in rows])
        out = []
        for r in rows:
            m = meta.get(r["code"]) or {}
            out.append({"name": m.get("name") or r["code"], "code": r["code"],
                        "price": r["price"], "chg": r["chg"], "amount": r["amount"],
                        "market": m.get("market"), "type": m.get("type"), "as_of": session})
        rankings[key] = out
    if rankings:
        snap["rankings"] = rankings
        log("랭킹 " + ", ".join(f"{k} {len(v)}건" for k, v in rankings.items()))

    inv = toss_api.index_investor_trading("KOSPI", "1d", max_pages=40)
    if inv:
        snap["investorDaily"] = inv
        log(f"투자자 동향 {len(inv)}일 ({inv[0]['date']} ~ {inv[-1]['date']})")

    sd = collect_stock_data()
    if sd:
        snap["stockData"] = sd
        log(f"종목 수급 {len(sd)}종목")

    if cal:
        snap["marketCalendarKr"] = cal
        log(f"캘린더 today={cal.get('today')}")

    fx = toss_api.exchange_rate("USD", "KRW")
    if fx:
        snap["usdkrw"] = fx
        log(f"USDKRW {fx['midRate']}")
    return snap


def _tracking_symbols():
    """alerts_config.json 트래킹 목록의 KR 심볼(공개 파일 — 보유정보 없음)."""
    try:
        with open(os.path.join(ROOT, "alerts_config.json"), encoding="utf-8") as f:
            items = (json.load(f).get("tracking") or {}).get("items") or []
    except Exception:                                        # noqa: BLE001
        return []
    return [t["symbol"] for t in items
            if t.get("symbol") and (t.get("market") or "KR").upper() == "KR"]


def collect_stock_data(days=20):
    """트래킹 종목별 수급 5종 + 경보 + 마스터(시총 재료).

    수급 엔드포인트는 전부 KR 전용. ETF 는 커버리지가 갈린다(2026-08-20 실측:
    investor·credit 은 실데이터, lending·program 은 빈 records) — 빈 항목은
    넣지 않고, 프론트가 없는 항목의 칸을 숨긴다(날조 금지).
    """
    syms = _tracking_symbols()
    if not syms:
        return {}
    meta = toss_api.stocks(syms)
    out = {}
    for sym in syms:
        entry = {}
        m = meta.get(sym) or {}
        if m.get("name"):
            entry["name"], entry["market"] = m["name"], m.get("market")
            entry["secType"] = m.get("type")
            if m.get("shares"):
                entry["shares"] = m["shares"]
        try:
            inv = toss_api.stock_investor_trading(sym, max_pages=2)[-days:]
            if inv:
                entry["investor"] = inv
            short = toss_api.stock_short_selling(sym)[-days:]
            if short:
                entry["short"] = short
            credit = toss_api.stock_credit_trades(sym)[-days:]
            if credit:
                entry["credit"] = credit
            lend = toss_api.stock_securities_lending(sym)[-days:]
            if lend:
                entry["lending"] = lend
            prog = toss_api.stock_program_trades(sym)[-days:]
            if prog:
                entry["program"] = prog
            warn = toss_api.stock_warnings(sym)
            if warn is not None:                 # []=경보 없음(유의미), None=조회 실패
                entry["warnings"] = warn
        except Exception as e:                                # noqa: BLE001
            log(f"수급 {sym} 오류: {e}")
        if any(k in entry for k in ("investor", "short", "credit", "lending",
                                    "program", "warnings")):
            out[sym] = entry
    return out


_LAST_PAYLOAD = ""   # 마지막으로 저장한 스냅샷 본문 — rebase 충돌 복구 때 다시 쓴다


def _git(*args, cwd=None):
    # ⚠ encoding 을 명시한다. text=True 만 주면 파이썬이 **로케일 인코딩(cp949)** 으로
    #   디코드하는데 git 출력은 UTF-8 이라(커밋 메시지에 한글) 리더 스레드가
    #   UnicodeDecodeError 로 죽고 stdout 이 None 이 된다 — 스케줄러 실행에서 실측된 버그.
    try:
        return subprocess.run(["git", *args], cwd=cwd or ROOT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=180)
    except subprocess.TimeoutExpired:                        # 네트워크가 멎어도 배경 작업이 매달리지 않게
        return subprocess.CompletedProcess(["git", *args], 124, "", "timeout")


# ── 수집기 전용 작업 폴더(이 PC) ─────────────────────────────────────────────
# 이 PC 의 저장소 폴더(ROOT)는 사람이 코드를 고치는 곳이다. 수집기가 거기서 pull --autostash · reset --hard 를 하면
# 커밋 전 수정이 통째로 사라진다(2026-11-04 13:53 실측: 수정 6파일 소실, stash 도 없음). 그래서 Windows · 맥에선 전용
# worktree(파일을 펼치지 않는 --no-checkout, 스냅샷 한 파일만 꺼낸다)에서만 커밋·푸시하고 ROOT 는 fetch 만 한다.
# 서버(Linux)는 저장소 자체가 수집기 전용이라 종전 경로 그대로다. TOSS_PUSH_DIR 로 어디서든 켤 수 있다.
def push_dir():
    d = os.environ.get("TOSS_PUSH_DIR", "").strip()
    if d:
        return d
    if os.name == "nt":
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.dirname(ROOT), "economic-site-toss-push")
    if sys.platform == "darwin":                             # 맥도 사람이 쓰는 PC — 저장소 폴더를 건드리지 않는다
        return os.path.expanduser("~/Library/Application Support/economic-site-toss-push")
    return None


def _prepare_push_dir(d):
    """전용 worktree 를 origin/main 으로 맞추고 그 안의 toss_snapshot.json 경로를 돌려준다(실패 = None).
    파일 트리는 펼치지 않는다 — 인덱스만 origin/main 으로 두고 스냅샷 한 파일만 꺼낸다(commit --only 가 그 파일만 담는다)."""
    _git("fetch", "-q", "origin", "main")
    if not os.path.exists(os.path.join(d, ".git")):
        _git("worktree", "prune")
        r = _git("worktree", "add", "-q", "--no-checkout", "--detach", d, "origin/main")
        if r.returncode != 0:
            log(f"전용 작업 폴더 만들기 실패 — 푸시 중단: {(r.stderr or '').strip()[:200]}")
            return None
        log(f"전용 작업 폴더 만듦: {d}")
    for args in (("reset", "-q", "origin/main"), ("checkout", "origin/main", "--", "toss_snapshot.json")):
        r = _git(*args, cwd=d)
        if r.returncode != 0:
            log(f"전용 작업 폴더 맞추기 실패({args[0]}) — 푸시 중단: {(r.stderr or '').strip()[:200]}")
            return None
    return os.path.join(d, "toss_snapshot.json")


def _push_from(d, stamp):
    """전용 worktree 에서 스냅샷만 커밋해 origin main 으로 올린다. 거절되면 origin 을 다시 받아 그 위에 다시 커밋."""
    for attempt in range(3):
        if attempt:
            _git("fetch", "-q", "origin", "main", cwd=d)
            _git("reset", "-q", "origin/main", cwd=d)
            with open(os.path.join(d, "toss_snapshot.json"), "w", encoding="utf-8") as f:
                f.write(_LAST_PAYLOAD)
        _git("add", "toss_snapshot.json", cwd=d)
        c = _git("commit", "-q", "-o", "toss_snapshot.json", "-m", f"data: 토스 스냅샷 {stamp}", cwd=d)
        if c.returncode != 0:
            log(f"커밋 실패 — 푸시 중단: {((c.stdout or '') + (c.stderr or '')).strip()[:200]}")
            return False
        r = _git("push", "-q", "origin", "HEAD:main", cwd=d)
        if r.returncode == 0:
            log("푸시 완료(전용 작업 폴더)")
            return True
        log(f"푸시 실패({attempt + 1}/3): {(r.stderr or '').strip()[:200]}")
    return False


def _safe_ff_root():
    """사람 폴더(ROOT)를 origin/main 으로 빨리감기 — **수정 중인 파일이 없고 main 브랜치일 때만**.
    종전엔 수집기의 pull 이 ROOT(와 이 스크립트 자신)를 최신으로 유지했다. 그 일을 지우지 않는 방식으로만 이어 간다:
    추적 파일 변경이 하나라도 있거나 다른 브랜치면 손대지 않고, 빨리감기가 안 되는 경우(로컬 커밋)도 건너뛴다."""
    if (_git("rev-parse", "--abbrev-ref", "HEAD").stdout or "").strip() != "main":
        return False
    if (_git("status", "--porcelain", "--untracked-files=no").stdout or "").strip():
        return False
    return _git("merge", "-q", "--ff-only", "origin/main").returncode == 0


def git_push():
    """toss_snapshot.json 만 커밋·푸시. 봇 커밋과 충돌해도 rebase 로 흡수된다."""
    d = push_dir()
    if d:
        if not (_git("status", "--porcelain", "--", "toss_snapshot.json", cwd=d).stdout or "").strip():
            log("변경 없음 — 푸시 생략")
            ok = True
        else:
            ok = _push_from(d, datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"))
        _git("fetch", "-q", "origin", "main")
        if _safe_ff_root():
            log("저장소 폴더 최신화(빨리감기)")
        return ok

    def run(*args):
        return _git(*args[1:])

    # `git diff --quiet` 는 **추적되지 않는 파일을 '변경 없음'으로 본다** — 최초 실행에서
    # 스냅샷이 영원히 푸시되지 않는 함정. status --porcelain 으로 신규/변경을 함께 본다.
    if not (run("git", "status", "--porcelain", "--", "toss_snapshot.json").stdout or "").strip():
        log("변경 없음 — 푸시 생략")
        return True
    run("git", "add", "toss_snapshot.json")
    stamp = datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")
    # ⚠ 경로를 명시한다(`-o` = --only). 경로 없는 `git commit` 은 **이미 스테이징된
    #   다른 변경까지 함께** 커밋한다 — 사람이 `git add` 해 둔 작업이 배경 스케줄러의
    #   "data: 토스 스냅샷" 커밋에 딸려 들어가 그대로 푸시된 사고가 실제로 있었다
    #   (2026-09-08, SEED 개편 P0). --only 는 인덱스 상태와 무관하게 이 파일만 담는다.
    c = run("git", "commit", "-o", "toss_snapshot.json", "-m", f"data: 토스 스냅샷 {stamp}")
    if c.returncode != 0:
        log(f"커밋 실패 — 푸시 중단: {((c.stdout or '') + (c.stderr or '')).strip()[:200]}")
        return False
    for attempt in range(3):
        # --autostash: 다른 작업으로 워킹트리가 더러워도 rebase 가 멈추지 않게 한다.
        # (이 스크립트는 PC 가 켜질 때마다 배경에서 돌아 — 사람이 편집 중일 수 있다.)
        pr = run("git", "pull", "--rebase", "--autostash", "-q")
        if pr.returncode != 0:
            # 왜: rebase 충돌(같은 파일을 다른 수집기가 먼저 푸시)은 사람이 풀 일이 아니다 — 원격을 이기게 두고
            #   방금 만든 스냅샷을 그 위에 다시 커밋한다. 방치하면 detached HEAD 로 남아 이후 실행이 전부 실패한다.
            run("git", "rebase", "--abort"); run("git", "checkout", "-q", "-f", "main")
            run("git", "fetch", "-q", "origin", "main"); run("git", "reset", "-q", "--hard", "origin/main")
            with open(OUT, "w", encoding="utf-8") as f:
                f.write(_LAST_PAYLOAD)
            run("git", "add", "toss_snapshot.json")
            run("git", "commit", "-o", "toss_snapshot.json", "-m", f"data: 토스 스냅샷 {stamp}")
        r = run("git", "push", "-q")
        if r.returncode == 0:
            log("푸시 완료")
            return True
        log(f"푸시 실패({attempt + 1}/3): {(r.stderr or '').strip()[:200]}")
    return False


# 커밋 스팸 방지 — 이 스크립트는 로그온·매시간 등 자주 돌지만, 장 마감 뒤·주말엔
# 값이 하나도 안 바뀐다. fetch_data.py 가 **실제로 소비하는 항목**만 해시해서 같으면
# 파일을 아예 건드리지 않는다(=커밋 없음). usdkrw 는 24시간 미세하게 흔들리는데
# 소비처가 없어 해시에서 뺀다 — 넣으면 매 실행이 새 커밋이 된다.
_HASHED_KEYS = ("indices", "yieldCurveKr", "stockMovers", "etfMovers", "rankings",
                "investorDaily", "stockData", "marketCalendarKr")


def _payload_hash(snap):
    import hashlib
    body = {k: snap.get(k) for k in _HASHED_KEYS if k in snap}
    return hashlib.sha256(
        json.dumps(body, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":")).encode()).hexdigest()


def _prev_hash():
    try:
        with open(OUT, encoding="utf-8") as f:
            return json.load(f).get("payloadHash")
    except Exception:                                        # noqa: BLE001
        return None


# 수집이 0건이면 디스코드로 알린다. 하루 1회로 묶어 두는 이유: 이 작업은 로그온·매시간
# 돌기 때문에 IP 가 빠진 동안 알림이 수십 개 쌓인다.
_NOTIFY = r"C:\Users\cgpar\AI_CLI\scripts\discord-notify.js"
if not os.path.exists(_NOTIFY):                              # 맥 등: 홈 폴더에 받아 둔 AI_CLI
    _NOTIFY = os.path.expanduser("~/AI_CLI/scripts/discord-notify.js")
_NOTIFY_STAMP = os.path.join(os.environ.get("TEMP") or os.environ.get("TMPDIR", ROOT), "toss_snapshot_notified.txt")


def _notify_failure():
    today = datetime.now(KST).strftime("%Y-%m-%d")
    try:
        if os.path.exists(_NOTIFY_STAMP) and open(_NOTIFY_STAMP).read().strip() == today:
            return
        if not os.path.exists(_NOTIFY):
            return
        r = subprocess.run(
            ["node", _NOTIFY, "error", "토스 스냅샷 수집 실패",
             "토스 API 가 한 건도 응답하지 않았습니다. 이 PC 의 공인 IP 가 바뀌어 "
             "허용 IP 목록에서 빠졌을 가능성이 큽니다 — 토스증권 PC웹 → 설정 → "
             "Open API → 허용 IP 관리에서 현재 IP 를 등록하세요. "
             "그 동안 사이트는 기존 소스로 계속 동작합니다."],
            cwd=ROOT, capture_output=True, timeout=30)
        if r.returncode:                                     # 표시를 안 남겨 다음 실행이 다시 보낸다
            log(f"실패 알림 못 보냄(알리미 종료 코드 {r.returncode})")
            return
        with open(_NOTIFY_STAMP, "w") as f:
            f.write(today)
        log("실패 알림 발송")
    except Exception as e:                                   # noqa: BLE001
        log(f"실패 알림 불가(무시): {e}")


# 토스는 client 당 토큰 1개라 두 수집기가 번갈아 재발급하면 서로의 토큰을 죽인다.
# standby 역할은 다른 수집기의 스냅샷이 신선하면(40분 이내) 아예 호출하지 않고 물러난다.
STANDBY_FRESH_MIN = 40


def _other_collector_alive():
    """origin/main 의 스냅샷이 '다른 host' 가 만든 40분 이내 것이면 True."""
    try:
        subprocess.run(["git", "fetch", "-q", "origin"], cwd=ROOT, capture_output=True, timeout=60)
        r = subprocess.run(["git", "show", "origin/main:toss_snapshot.json"], cwd=ROOT,
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        d = json.loads(r.stdout)
        me = os.environ.get("TOSS_SNAPSHOT_HOST", "pc")
        age = datetime.now(KST) - datetime.fromisoformat(d["generatedAt"])
        return d.get("host") not in (None, me) and age < timedelta(minutes=STANDBY_FRESH_MIN)
    except Exception:                                        # noqa: BLE001
        return False                                         # 판단 불가면 평소대로 수집


def main():
    global OUT
    if not toss_api.enabled():
        log("TOSS_CLIENT_ID/SECRET 미설정 — 종료")
        return 1
    if os.environ.get("TOSS_SNAPSHOT_ROLE", "primary") == "standby" and _other_collector_alive():
        log("다른 수집기 가동 중 — 건너뜀")
        return 0
    if "--push" in sys.argv and push_dir():
        # 스냅샷 파일도 전용 작업 폴더에 쓴다 — ROOT 의 toss_snapshot.json 은 건드리지 않는다(사람이 pull 할 때 충돌 없게).
        # 직전 해시도 origin/main 판에서 읽어 서버 수집기가 올린 판과 견준다.
        out = _prepare_push_dir(push_dir())
        if not out:
            return 3
        OUT = out
    snap = collect()
    payload_keys = [k for k in snap if k not in ("generatedAt", "source", "host")]
    if not payload_keys:
        log("수집 0건 — 파일 미갱신 (허용 IP 목록에 이 PC 의 공인 IP 가 있는지 확인)")
        # 배경 작업이라 아무도 로그를 안 본다. 가장 흔한 원인(공인 IP 변경으로 허용 목록
        # 이탈)은 조용히 계속 실패하므로 한 번은 알린다.
        _notify_failure()
        return 2
    snap["payloadHash"] = _payload_hash(snap)
    if snap["payloadHash"] == _prev_hash() and "--force" not in sys.argv:
        # generatedAt 을 일부러 갱신하지 않는다. 새 데이터가 없는데 시각만 새로 찍으면
        # fetch_data 의 신선도 가드가 '방금 받은 값'으로 오인한다(정직성 우선).
        log("데이터 변동 없음 — 파일 재작성 생략")
    else:
        global _LAST_PAYLOAD
        _LAST_PAYLOAD = json.dumps(snap, ensure_ascii=False, separators=(",", ":"))
        with open(OUT, "w", encoding="utf-8") as f:
            f.write(_LAST_PAYLOAD)
        log(f"저장 {OUT} ({os.path.getsize(OUT) // 1024}KB, 항목 {payload_keys})")
    # 푸시 여부는 해시가 아니라 **git 상태**가 정한다. 해시로 파일 재작성을 건너뛰었더라도
    # 직전 실행이 푸시에 실패했으면 워킹트리가 dirty 인 채로 남아 있고, 그걸 계속
    # 방치하면 영영 커밋되지 않는다. git_push() 는 HEAD 와 같으면 스스로 no-op 한다.
    if "--push" in sys.argv:
        return 0 if git_push() else 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
