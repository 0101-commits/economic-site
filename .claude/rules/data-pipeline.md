---
paths:
  - "scripts/**"
  - "cloudflare-worker/**"
  - ".github/workflows/**"
  - "/*.json"
  - "app/src/**/quotes*"
  - "js/app1.js"
---

## Data Pipeline Architecture

**시세 등락률의 기준가 = 한 규칙(2026-12-23).** 등락률 = 값 ÷ 마지막으로 끝난 거래일의 종가 − 1. 원본은 `scripts/quote_base.py`,
사본은 `cloudflare-worker/quotebase.js`(허브 · 종목 중계 · 디스코드)와 `js/app1.js` 의 `_quoteBase` 블록(글자까지 같아야 한다),
앱 종목은 `app/src/lib/personal/quotes.ts`. 공용 사례는 `scripts/tests/fixtures/quote_base_cases.json`.
- 기준을 확인하지 못하면 등락은 **null** — 0.0 이나 `chartPreviousClose` 로 메우지 않는다. 그 칸이 맞는 때는 선물의 저녁 거래(미 동부 18시 뒤, 1일 조회)뿐이다.
- 원화 환율은 앞 평일 15:30(30분봉), 비트코인은 전날(UTC) 끝 값(30분봉)이 기준이다.
- 값을 쓰는 곳은 `base` · `baseDate` 를 함께 싣고, 다른 원천이 값을 덮으면 `_put_base` 로 옛 기준을 지운다.
- `scripts/value_rules.py` 가 값 · 기준가 · 등락률의 정합을 본다. 어긴 칸은 화면에 「검증 필요」/「기준일 없음」, 등락 「—」, 알림 판정 제외(저장은 막지 않는다).
- 발표 결과 알림(E2 · E3)은 공식 원천 값이 두 번 같을 때(`check_releases.act_confirmed`) 나가고, 보낸 뒤 바뀌면 정정 한 건이 나간다.

```
GitHub Actions (fetch_data.py)
  → data.json + data_meta.json committed to main
    → ecom-terminal.pages.dev front (cloudflare-pages/_worker.js) serves the data files
      straight from the repo (main head SHA via git info/refs → raw.githubusercontent.com/<sha>/…) — no deploy
    → pages.yml deploys only code (push · Build Frontend · every 6 h) to GitHub Pages, which the front mirrors
      → index.html / app fetch data.json · bundles/ on load
        → Cloudflare Worker proxies browser→API calls blocked by CORS
```

`fetch_data.py` data source priority:
0. **Toss Securities Open API** (`scripts/toss_api.py`, secrets `TOSS_CLIENT_ID`/`TOSS_CLIENT_SECRET`) —
   official OAuth2 source for KOSPI/KOSDAQ indices, KTB yield curve (2/3/5/10/20/30Y),
   gainer/loser rankings, and KOSPI investor flows. Every function returns `None`/`{}`
   when the keys are absent, so the legacy chain below runs unchanged.
   **Caveat: Toss stock candles are an *integrated* session** (pre + regular + after-hours),
   so their close is not the regular-session close that 등락률 is measured against
   (2026-08-14: 005930 08-13 Toss 263 000 vs regular 268 000). Use `rankings()`'s
   `changeRate` (base-price derived) for per-stock moves; never `snapshot()`.
   Indices have no after-hours print, so `snapshot('^KS11'/'^KQ11')` is safe and is what
   `check_alerts`/`check_halts`/`send_kakao_digest` now use.
   **Toss cannot be called from CI.** Each client is bound to an IP allowlist with no
   CIDR or wildcard form, and both GitHub Actions runners and Cloudflare Workers egress
   from dynamic addresses (measured: runner 403, Worker 401 `unidentified-client`).
   `scripts/fetch_toss_snapshot.py` therefore runs on the allowlisted PC, writes
   `toss_snapshot.json` and pushes it; `fetch_data.py` reads that file through
   `_toss_snapshot()` with per-item freshness guards (movers same-day only, yield curve
   96 h, investor series any age since it carries dates). PC off → guards drop the stale
   parts and the chain below runs. See *Local Toss collector* at the end of this file.
   Workflows therefore **do not pass** `TOSS_CLIENT_ID`/`TOSS_CLIENT_SECRET` (2026-09-28) —
   `toss_api.enabled()` is False in CI and every Toss call falls straight through to the
   snapshot/Yahoo chain. The Worker `/toss` relay was deleted the same day (it only ever
   returned 503). Do not re-add either: order-capable credentials in CI buy nothing.
1. **pykrx** (`pykrx==1.2.8` pinned) — KRX official (KOSPI/KOSDAQ/Top10/investor flows)
2. **yfinance** — overseas indices, commodities, FX fallback
3. **FRED API** — US macro indicators
4. **ECOS API** — Bank of Korea data
5. **R-ONE API** — Korean real estate indices
6. **KOSIS API** — Korean statistics
7. **DBnomics** (keyless) — 일본 CPI(`STATJP/CPIm`, 총무성 원본; FRED OECD 계열은 2021 종료) · 일본 실업률(`STATJP/MIm/M.UR.B.PCT.SA`, 15세 이상). 일본 IIP 는 대체 없음(묘비)
   **FRED 의 OECD 중계 계열은 1~3개월 늦다(2026-11-04 점검)** — 그래서 독일 실업률 = Eurostat `une_rt_m`, 일본 실업률 = DBnomics,
   중국 GDP 성장률 = OECD 분기 직접(`intl_sources`), 한국 수출액 = ECOS 관세청 통관 `901Y118/T002`, 미시간 심리 = 미시간대 CSV(FRED 보다 새 달일 때만),
   SCFI·CCFI = SSE `/currentIndex` JSON(HTML 은 값이 JS 로 늦게 채워져 늘 빈다)으로 옮겼다. 옮긴 계열은 FRED 표에서 지웠다 — 남겨 두면 대체 원천이 실패한 런에 늦은 값이 새 값을 덮는다
8. **Twelve Data** (optional key) — 해외지수 6종 2순위·대조(`scripts/twelvedata.py`, 풀 런 1회, 일 800 크레딧)
9. **Naver/yfinance fallbacks** — when primary sources fail

(Alpha Vantage 는 2026-09-30 제거 — 키를 한 번도 등록하지 않았고 일 25건이라 가치가 없었다. `AV_FETCH_FULL` env 는 「일일 런」 표식으로만 남아 있다.)

The script **preserves previous values** on partial failure — individual API errors don't blank the data.

**데이터 신선도 규칙 (2026-09-24 개편, 기획 "데이터 전수 검사·신선도 고도화").**
- **값을 지어내지 않는다.** 하드코딩 폴백 상수(`FALLBACK` 표·프런트 `KR_FALLBACKS`·수익률곡선 상수·
  보간+노이즈 시계열·환율 시가/고가/저가·아연/니켈 합성선)는 전부 삭제됐다. 현재가 수집이 실패하면
  `_prev_spot` 이 직전 값을 `stale:true`·`change:null`·`staleSince` 로 되살리고(4일 상한), 판정표가
  `preserved` 로 드러낸다. 다시 넣지 말 것.
- **as-of 는 소스가 준 날짜만.** 토스 랭킹·등락상위의 `as_of` 는 수집일이 아니라 거래일이고
  (`_kr_session_date`: 캘린더가 휴장이라면 직전 영업일), 스냅샷 소비 가드도 '오늘'이 아니라 '최근 거래일'이다.
- **판정표(`scripts/data_sla.py`)는 주기에서 SLA 를 도출한다** — 경로 규칙의 일수가 `None` 이면
  `infer_cadence`(노드 `cadence` → history 간격 → period 형식)로 월간·분기·연간을 알아내고 **기간
  종료일부터** `CADENCE_SLA` 로 잰다. 새 저빈도 지표에 경로별 일수를 손으로 맞추지 말 것.
  프런트가 읽는데 키째 사라질 수 있는 경로는 `_EXPECTED_TOPS`(점 경로)에 넣어야 missing 으로 잡힌다.
- **호스트 서킷브레이커** — `fetch_data.py` 의 모듈 `requests` 는 `_HostBreaker` 다. 같은 호스트에서
  ConnectTimeout 3회 연속이면 그 런의 나머지 호출은 즉시 실패(ECOS·R-ONE·data.go.kr 동시 장애로
  70분 timeout 이 나던 경로). 차단 호스트는 `diagnostics.deadHosts`.
- **풀 런도 Worker 가 깨운다** — Worker 매분 cron 이 매시 :07(:08 보강) `fetch-data` 를
  `mode` 를 `full` 로, UTC 0·7·13시엔 `daily`(AV·ENSO·메르 추출·펀더멘털)로 넘겨 깨운다.
  GHA schedule 은 7일 실측 의도의 10~20%만 발화해 백업으로만 남겼고, 일일 cron 3개는 중복을 막으려고
  지웠다. 풀·일일 런은 `run-name` 에 `[full]` 이 붙고, Worker 의 경량 과밀 판정(`isLightRun`)은
  경량 런(`[light]` 이 붙은 것, 앞 방식은 표식 없는 dispatch 런)만 센다(풀 런이 경량 5분 런을 굶기지 않게).
- **실패는 산출물에 남긴다(2026-09-30).** `_HostBreaker` 가 호스트별 calls/fails/lastError/lastOkAt 을 세어
  `diagnostics.sourceStatus` 에 쓴다(4xx·5xx 응답도 실패, 이번 런에 안 부른 호스트는 직전 값 유지, `consecutiveFailRuns`
  이월). 100런 연속 전부 실패면 #시스템에 「제외 후보」 1회 알림(`_alert_dead_sources`). 로그에 키 글자를 찍지 않는다.
- **직전 값으로 되살린 잎엔 `preserved: true`·`preservedAt`(처음 못 받은 시각)** 이 붙고, 판정표는 이것을 as-of 나이와
  무관하게 `preserved` 로 센다(종전엔 건강표가 직전 값 12개를 정상으로 셌다). 수집 주기 묶음(아래)이 일부러 건너뛴
  잎은 `preserved_reason: "lane"` 만 붙고 `preserved` 는 아니다 — 화면 칩은 `preserved === true` 만 본다.
- **합리 범위표(`RANGE_RULES`, data_sla.py)** — 범위 밖 값은 `state: suspect`(검증 필요, `reason`)로 두고 저장은 한다.
  validate 는 경고만. 첫 포착 = 「미분양 300,828호·착공 100.44」 — 실측 결과 R-ONE 표 오인(A_2024_00064 는 아파트 평균
  전세가격(천원), A_2024_00057 은 준전세가격지수)이라 `avg_jeonse_price_kr`·`semi_jeonse_idx_kr` 로 개명·정상 판정. 진짜 미분양·착공
  표는 R-ONE 에 없을 수 있다(`[R-ONE-probe]` 일일 로그로 탐색 중, 대체 후보 = 국토부 통계누리 hRsId=32, API 없음). 새 지표는 여기에 하한·상한을 함께 넣는다.
- **수집 주기 묶음(lane).** 매시 풀 런(`mode=full`)은 `FETCH_MACRO=0` 으로 거시·부동산 5묶음(`MACRO_SECTIONS`:
  intl·pmi·ecos·rone·fredre)을 건너뛰고 직전 값을 잇는다. 일일 런 3회(`mode=daily`, `FETCH_MACRO=1`)가 매일 재시도.
  직전 런에서 `preserved: true` 로 남은 잎이 있는 묶음만 매시 다시 받는다. `diagnostics.macroLane={fetched,carried}`.
  왜: 월간 표를 매시 다시 묻다가 ECOS·R-ONE 이 6런 중 3런 통째 차단됐다(2026-09-30 실측).
- **KRX Open API 401 은 승인 문제다** — 키(`KRX_API_KEY`)는 등록돼 있고 서비스별 이용신청(KOSPI 지수·파생상품지수·
  일반상품·ETF)이 승인돼야 한다. 이용신청이 서비스별이므로 401 을 받은 **엔드포인트만** 그 런에 다시 부르지 않는다(`_KRX_DENIED`
  집합 — 전역 플래그로 두면 미승인 /sto/ 401 하나가 /idx/·/gen/·VKOSPI 까지 막는다, 2026-09-30 리뷰).
  ETF 경로는 `/etp/etf_bydd_trd`(`/eto/` 는 404).
- **ECOS 한국 4종의 정식 표** = GDP `200Y102/10111`(실질·계절조정·전기비), 소매 `901Y100/G0/T3`, 실업률
  `901Y027/I61BC/I28A`(원계열), 가계신용 `151Y001/1000000`. ITEM_CODE2 축이 있는 표는 `"G0/T3"` 처럼 두 코드를 붙여
  보내야 같은 시점 행이 섞이지 않는다. 종전 코드는 전부 INFO-200(자료 없음)이라 KeyStatisticList 폴백(최신값 1개)만 타
  history 가 1점이었다.
- **R-ONE 은 날짜 범위(FROM/TO)를 무시한다** — `WRTTIME_IDTFR_ID` 단일 월로 물어야 한다(범위로 물으면 2003년부터 오래된
  순 56,148행). `CLS_FULLNM` 은 `>` 구분자(`서울>강북지역>…`).
- **T 표(국토부 주택 공급 통계)는 분류 코드가 5자리 정수이고 표마다 달라 `CLS_ID=500001` 이 안 먹는다** — 전국 코드는 표별로 적어
  두고(착공·준공 `50019`·인허가 `50023`) 무필터 전체 행은 잘려 쓸 수 없다. R-ONE 은 통계누리보다 1개월 늦다.
  **미분양은 R-ONE 표(T237973129847263)에 2007년 이후 전국 행이 없다**(10/1 일일 런 탐침 202607 90행·전국 0) → KOSIS
  `116/DT_MLTM_2080`(규모별 미분양) 전국 `13102792722A.0001`·부문 총합 `…B.0001`·규모 총합 `…C.0001`·항목 `13103792722T1`
  이 본선(`fetch_kosis_unsold`, 같은 시점 다중행이면 안 싣는다). 착공·준공·인허가 2순위용 KOSIS 코드는 `[KOSIS-probe]` 로그에 있다.
- **수출입은행 API 주소는 `oapi.koreaexim.go.kr`** (옛 www 주소 2026-04-30 종료 — 5개월간 연결 실패로만 남았던 원인).
- **푸시 재시도는 `scripts/merge_newer.py` 로 병합한다** — reset 뒤 풀 런 산출물을 통째로 덮으면 그사이 경량 런이 올린
  최신 시세가 되돌아간다(2026-09-30 실측). 시세 3블록·토스 4블록·history 를 시각 기준으로 합치고 `data_meta.json` 도
  맞춘다. 재시도 백업·재적용은 이번 런이 실제로 바꾼 산출물(`CHANGED`)만.
- **이력은 `history.json` 으로 분리(A14).** `data.json.history` 는 계열마다 끝 400점(`HISTORY_TAIL` — σ 251종가·52주
  365일·BTC 매일봉이 요구하는 최소), 전체는 `history.json`(일일 런에서만 다시 씀, `historyVersion` 으로 캐시 버스팅).
  프런트는 첫 화면을 data.json 만으로 그리고 `loadHistoryData()` 가 나중에 이어 붙인다. data.json 을 쓰는 다섯 곳
  (fetch_data 2·merge_newer·validate_data·ai_briefing)은 전부 `separators=(",", ":")` — 하나만 `indent=2` 로 돌아가면
  파일이 다시 4.8MB 가 된다(`scripts/tests/test_history_split.py` 가 지킨다). 일일 런은 그날 data.json 을 gzip 으로
  Release `snapshots` 에 올린다(400일 보관).
- **토스 수집기는 둘(집 PC + 고정 IP 서버, `scripts/server/`, `docs/TOSS_SERVER.md`)** 이지만 토스는 클라이언트당 토큰이
  1개라 동시에 돌면 서로 끊는다 → 서버 `TOSS_SNAPSHOT_ROLE=primary`, PC 는 `standby`(origin 스냅샷 `host` 가 다르고
  40분 이내면 건너뜀). 스냅샷 `host` 필드는 해시에서 제외.
- **지표 제외(2026-09-30 사용자 결정 D1)**: 풋콜비율·전월세전환율·엘니뇨 공식 예측 확률표는 화면·판정표에서 뺐다(무료 공식
  경로 없음). 버크셔 13F 의 403 은 IP 가 아니라 User-Agent 에 연락처 메일이 없어서였다(2026-11-04 실측: 메일 넣으면 200) — 시크릿 `SEC_CONTACT`(메일)가 있을 때만 부른다. 풋콜비율 수집 코드는 2026-11-04 지웠다(헛호출 1,059런). NAHB 주택시장지수도 제거(FRED 종료, 그 자리에
  MSACSR 이 잘못 표시되고 있었다). 전월세전환율은 수집(R-ONE 카탈로그 검색)도 지웠다 — 옛 data.json·lane·preserve 로
  되살아나지 않게 **묘비 표 `data_sla.TOMBSTONED`**(단일 원천) 에 올렸고, 같은 표를 `fetch_data`(모든 preserve 뒤
  `drop_tombstoned`)·판정표(`_walk_paths`)·지표 레지스트리(`build_indicators`)가 본다. 지표를 뺄 때는 수집 블록 삭제 +
  이 표에 한 줄이다(`scripts/tests/test_tombstone.py`).
- 수급 포털 기준 = 네이버 증권 API(PC 표 `investorDealTrendDay` 는 2026-09-21 410). `_investor_align_portal` 이
  토스 바탕 시계열의 **모든 날짜**를 네이버값으로 바꾸고 `src: "naver"` 를 단다 — 이 행은 다음 런의 토스
  병합이 덮지 못하게 직전 빌드에서 복원한다(종전엔 최근 10일만 바꿔 창을 벗어나면 토스값으로 되돌아갔다).
  최근 10영업일은 매 런 재조회, 남은 토스 행은 런마다 40개씩 백필. 네이버 실패 시 KRX(pykrx) 확정치(`src: "krx"`,
  `investorTrading.krxDaily`) — 알림의 `investor_flows.portal_daily()` 도 같은 순서다.
- **KOSIS 는 통계표선택 방식(`Param/statisticsParameterData.do`)** — `statisticsData.do` 는 사전등록(`userStatsId`) 전용이라
  orgId/tblId 호출이 늘 실패했고 로그에도 안 남았다(2026-10-01). 새 표는 `[KOSIS-probe]` getMeta 로 분류·항목 코드를 먼저 확인한 뒤 붙인다.
- **시도 17 매매·전세 시계열 `realestate.kr.regionSeries`(2026-10)** — R-ONE 표준 지역분류 CLS_ID 500008~500024(`RONE_SIDO_CLS`, 무키 탐침 실측)로 시도마다 한 번 질의해 끝 36개월(아파트 매매 A_2024_00045·아파트 전세 A_2024_00050). 일일 런에서 전국 매매지수 기간보다 뒤처진 시도만 다시 묻는다(새 달 34콜, 평소 0콜). 못 받은 시도엔 preserved 를 달지 않는다(칸 날짜가 낡음을 말한다) — 달면 lane 계획이 R-ONE 묶음을 매시 다시 부르는데 매시 런은 이 시계열을 안 물어 표식이 안 지워진다. 묶음 = `market-realestate` 의 `regions.items[].series`·`capital.*.series`.
- **KRX 보기 확장 `rankingsKr.marketCap·volume·high52·low52`** — A19 와 같은 일별매매정보 두 표(런 캐시라 추가 호출 0), `{as_of, kospi:[20], kosdaq:[20]}`. **`as_of` 는 실은 시장 가운데 이른 날**이고 시장마다의 날짜는 행 `as_of` 다 — 늦은 날로 적으면 앞 값을 이은 시장의 옛 값에 새 날짜가 붙는다(2026-12-29 08:07 코스피). 묶음은 보기와 다른 시장만 `byMarket` 에 싣고 앞 값을 이은 시장엔 `late`(화면 「거래소 응답 늦음」). 목록끼리 날짜를 맞추지 말 것(`_guard_movers` 의 통일은 2026-12-29 뺌). 52주 고저는 일별 표에 없어 종목별 주간 고저를 `.krx_hilo_cache.json`(GHA cache, 커밋 안 함)에 쌓고 일일 런마다 시장별 30평일씩 되짚는다 — 그 시장 창 안 235거래일 미만이면 52주 목록을 싣지 않고 옛 목록도 잇지 않는다. 분할·병합·큰 증자(상장주식수 1.2배)·상장 1년 미만은 뺀다. 판단은 시장 단위(한 표 401 이 다른 시장 축적·목록을 막지 않는다, 못 받은 시장만 직전 행을 preserved 로). `fetch_krx` 는 결과 칸(OutBlock) 없는 200 응답을 휴장일로 담지 않는다. 401 엔드포인트는 `sourceStatus["data-dbg.krx.co.kr"].denied`. `merge_newer` 는 KRX 4목록을 토스 칸과 따로 각자 as_of 로 고른다. 묶음 = `market-domestic.views.marketCap…low52`.
- **미국 발표 일정은 FRED 먼저, 빈 달은 공식 일정표(2026-12-29).** FRED 발표 달력이 이듬해 날짜를 비워 보내 1월 고용 · 물가 일정이 말없이 사라졌다. 이제 `scripts/us_release_dates.py`(미국 예산관리국 연간 표, **해마다 10월쯤 이듬해 한 줄 추가**)가 빈 달을 채우고(`source: "OMB:…"`, 미국 일정 판정은 `_is_us_cal`), 무엇을 못 받았는지는 `diagnostics.calendarUs`(failed · fredEmpty · missing · mismatch)에 남아 #시스템에 문제마다 한 번 알린다. 컨센서스는 나스닥이 빈 칸을 남길 때만 `consensus.fill_forecasts`(포렉스팩토리 이번 주 묶음, 일일 런만, 한국 없음)가 채운다(`foreSrc`).
- **오래 답이 없는 보조 출처는 하루 한 번(`SOURCE_REST_HOSTS`).** 10번 넘게 이어 실패하고 오늘 이미 물었으면 그 런은 부르지도 세지도 않는다(`diagnostics.restingHosts`). 본 원천(KRX · 네이버 · ECOS)은 넣지 말 것 — 하루를 통째로 놓친다. 제외 후보 알림은 100번 또는 3일(`failSince`).
- **배당·실적 일정 `corpEvents`** — OpenDART 공시검색(거래소공시 I, 90일)의 「잠정」실적·「배당결정」 + 배당에 관한 사항(직전 사업보고서 보통주 주당 현금배당). 대상 = 관심목록(ETF 제외) + 거래대금 상위, 30종목 이하. 공시검색은 일일 런(09·16·22시)마다, 배당 표는 KST 하루 1회(`OPENDART_API_KEY` 는 fetch 단계에도 넘긴다). 기업코드 0건·전 종목 실패면 직전 블록을 preserved 로 잇는다. 날짜는 공시 접수일·결산기준일이다 — 앞으로의 실적 발표일은 OpenDART 목록에 없다. 묶음 = `home.schedule`(오늘~7일, `kind`)·`market-domestic.views.corpEvents`.

## 국내 일별 확정치: KRX OpenAPI → 금융위 시세정보 (2026-12)

- KRX OpenAPI ends 2027-01-29. Every daily table goes through `fetch_data.fetch_krx(table, day)`: KRX first, then `scripts/fsc_market.py` (data.go.kr, same row shape). Do not call `data-dbg.krx.co.kr` directly.
- FSC rows appear after 13:00 KST on the next business day; an empty recent day is not a holiday. FSC stock rows have no 소속부, so 관리종목 comes from `kind_notices.admin_names()`; oil has no change (keep `None`).
- `diagnostics.fscCheck` compares both sources once a day (daily run). A `denied` entry means the dataset is not subscribed on data.go.kr.
