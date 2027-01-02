// 📡 근실시간 값 층(기획 단계 3) — Durable Object 「LiveHub」 하나(idFromName('main'))가 원천 시각이 붙은 마지막 값을
//   메모리에 들고 있고, Worker 는 GET /live · /live/health 를 그 DO 로 넘긴다(handleLive).
//
// 원천(무키, Cloudflare 가장자리에서 2026-12-03 실측 200):
//   • 네이버 증권 폴링 — 국내 지수(KOSPI · KOSDAQ · FUT 한 번에) · 미국 지수(.INX · .IXIC · .DJI · .SOX 한 번에) ·
//     국내 종목(쉼표 목록, 30개씩). 지연 0초(stockExchangeType.delayTime 0). scripts/naver_realtime.py 와 같은 칸을 읽는다.
//   • 업비트 KRW-BTC — 서버에서만(브라우저 Origin 이 붙으면 10초에 1번으로 묶인다).
//   • Yahoo v8 chart(범위 · 기준가는 quotebase.js, 기호마다 요청 하나) — 달러원(실시간) · WTI · 금 · 달러 인덱스(약 10분 늦음) · VIX(약 15분) · 미 10년 · BTC(달러).
// 칸 이름은 앱 묶음(bundles/*.json) id 를 그대로 쓴다 — 앱 BTC 칸은 달러라 업비트 원화 값은 따로 btc_krw 다.
//
// 규칙:
//   • 값 시각 t 는 원천이 준 시각이다. 받은 시각을 값 시각으로 찍지 않는다. 시각이 없는 값은 버린다.
//     장이 닫힌 뒤 네이버 localTradedAt(20:15 등) · Yahoo regularMarketTime(^KS11 20:05)은 체결 시각이 아니라서
//     정규장 끝(endTime · currentTradingPeriod.regular.end)으로 내리고 closed 를 단다.
//   • 갱신 간격(liveNextDelay): 2분 안에 본 사람이 있으면 15초(그날 DO 요청이 5만을 넘으면 30초) · 아니면 국내 · 미국 정규장
//     창이면 60초 · 그 밖 평일 2분 · 주말 5분. 장 창은 worker.js 하위 클래스가 inMarketHours(KR_HOLIDAYS 반영)로 정한다(이 파일은 worker.js 를
//     가져오지 않는다 — 가져오면 고리가 생긴다).
//   • 원천마다 따로 try/catch · 연속 실패 수. 네이버가 3번 내리 실패하면 그 칸들은 Yahoo(^KS11 · ^KQ11 · ^GSPC · ^IXIC ·
//     ^DJI · ^SOX · 코드.KS/.KQ)로 받고, 5분마다 네이버를 다시 시도해 되면 돌아간다.
//   • 한 번 갱신의 하위 요청은 45개 상한(무료 요금제 50). 보통 19개 안쪽.
//   • 저장(DO storage)은 1분에 한 번 이하 · 키 하나(행 하나). 시장 칸 · 원천 상태 · 그날 셈만 — 종목 코드와 종목 값은
//     저장하지 않는다(누군가의 관심 · 보유 목록이 드러난다). 코드는 메모리에만 10분, 60개까지.
//   • /live 응답에는 시장 칸 + 그 요청이 물은 코드만 싣는다(다른 사람이 물은 코드는 안 보인다). /live/health 는 셈 · 원천 상태만 —
//     누가 무엇을 보든 같아야 하므로 종목 코드 수와 하위 요청 수는 싣지 않는다.
//   • ?peek=1 = 사람 아닌 읽기(알림 light 런) — 시청자로 세지 않고(15초 간격으로 안 바꿈) 코드도 받지 않는다. 시장 칸만.
//   • 즉시 깨움(데이터 신선도 4b, 사용자 결정 D2): 갱신마다 시장 칸을 알림 급변 단계(A1 지수 · A4 비트코인)에 대 보고, 그날 처음
//     넘은 단계가 있으면 alerts-cron 을 한 번 깨운다(dispatch 는 worker.js 하위 클래스의 wakeAlerts — 매분 cron 과 같은 길).
//     [대상:단계:방향:거래일]마다 한 번 · 하루 LIVE_WAKE_DAY_MAX 번 · 사이 LIVE_WAKE_GAP_MS · 실패는 한 번만 다시. 기록은 storage 'wake'.
//     깨울 토큰(GH_ACTIONS_TOKEN)이 없으면(시험 · 로컬) 아무것도 하지 않는다. 울릴지는 여전히 알림 런(원장 키)이 정한다.
// 자가 점검: node cloudflare-worker/test_live.mjs

import { chartQuery, chartUrl, pickBase } from './quotebase.js';

export const LIVE_CODE = /^[0-9][0-9A-Z]{5}$/;   // 앱 watchKind 국내 꼴과 같다(신형 영숫자 코드 포함)
export const LIVE_CODES_MAX = 60;          // 한 사람(접속 주소 지문)이 묻는 코드 상한
export const LIVE_CALLERS_MAX = 1000;
export const LIVE_CALLERS_PER_NET = 4;     // 한 망(IPv4 /24 · IPv6 /48)이 차지할 수 있는 사람 자리
export const LIVE_STOCK_BATCHES = 4;       // 한 번 갱신에 종목 네이버 요청 상한(30개씩) — 오래 못 받은 코드부터 돌아가며
export const LIVE_STOCK_YAHOO_MAX = 20;    // 네이버가 막혔을 때 종목 Yahoo 요청 상한
export const LIVE_CALLER_IDLE_MS = 2 * 60_000;   // 이만큼 안 온 사람만 비울 수 있다(보고 있는 사람은 밀려나지 않는다)
export const LIVE_CODE_TTL_MS = 10 * 60_000;
export const LIVE_VIEWER_MS = 2 * 60_000;
export const LIVE_FAST_MS = 15_000;
export const LIVE_FAST_SLOW_MS = 30_000;
export const LIVE_OPEN_MS = 60_000;
export const LIVE_IDLE_MS = 5 * 60_000;
export const LIVE_WEEKDAY_MS = 2 * 60_000;  // 평일 장 밖 — 환율 · 원자재 · 아시아 지수가 움직인다(알림 런이 5분마다 읽는다)
export const LIVE_DO_REQ_SOFT = 50_000;
const NAVER_FAIL_MAX = 3;
const NAVER_RETRY_MS = 5 * 60_000;
const CLOSED_REFRESH_MS = 5 * 60_000;   // 장 밖 네이버 지수 · 종목은 5분에 한 번이면 된다
const PERSIST_MS = 60_000;
const FETCH_TIMEOUT_MS = 5_000;
const SUB_BUDGET = 45;
const MIN_GAP_MS = 15_000;              // 새 사람 · 새 코드가 당겨도 갱신 사이는 이만큼 둔다(빠른 주기와 같게 — 새 코드로 원천을 두드리지 못하게)
const STALE_MS = 60_000;
const NAVER_STOCK_BATCH = 30;

// 즉시 깨움 — 단계는 scripts/alerts_v2/events.yml 과 같아야 한다(scripts/tests/test_live_wake.py 가 대조).
//   A1 지수 급변 params.tiers 중 허브가 드는 대상만(닛케이 · 항셍 · 상하이는 허브에 없다, 필라 반도체 = default).
export const LIVE_WAKE_TIERS = { kospi: [3, 5], kosdaq: [3, 5], sp500: [2, 3, 5], nasdaq: [2, 3, 5], sox: [3, 5] };
//   A4 비트코인 급변 = min(max(sigma × σ, clamp[0]), clamp[1]) — σ = 오늘 전 250개 일간 수익률의 표준편차(volatility.sigma, 표본 60 미만이면 없음).
export const LIVE_WAKE_BTC = { sigma: 2.0, clamp: [0.5, 8.0], window: 250, min: 60 };
export const LIVE_WAKE_DAY_MAX = 12;           // 하루(KST) 깨움 시도 상한 — 다시 시도도 센다
export const LIVE_WAKE_GAP_MS = 60_000;        // 깨움 사이 — 값이 오르내려도 dispatch 를 쏟아내지 못하게
export const LIVE_WAKE_FRESH_MS = 15 * 60_000; // 원천 시각이 이보다 오래된 칸으로는 깨우지 않는다
const WAKE_SUB = 5;                            // 깨움 한 번의 하위 요청 상한(대기 런 조회 2 + dispatch 최대 3) — 갱신 예산 45 안에서 센다
const WAKE_KST = new Set(['kospi', 'kosdaq']); // 거래일 = KST 날짜. 그 밖은 UTC 날짜(원장 키 날짜와 같은 규칙 — judges_market._day_of)
const BTC_LEVEL_RETRY_MS = 30 * 60_000;
const BTC_DAILY_URL = 'https://query1.finance.yahoo.com/v8/finance/chart/BTC-USD?range=1y&interval=1d';

const NAVER_HEAD = {
  'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36',
  'Accept': 'application/json',
  'Referer': 'https://finance.naver.com/',
};
const YAHOO_HEAD = { 'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json' };
const NAVER_KR_URL = 'https://polling.finance.naver.com/api/realtime/domestic/index/KOSPI,KOSDAQ,FUT';
const NAVER_US_URL = 'https://polling.finance.naver.com/api/realtime/worldstock/index/.INX,.IXIC,.DJI,.SOX';
const NAVER_ASIA_URL = 'https://polling.finance.naver.com/api/realtime/worldstock/index/.N225,.HSI,.SSEC';
const NAVER_STOCK_URL = 'https://polling.finance.naver.com/api/realtime/domestic/stock/';
const UPBIT_URL = 'https://api.upbit.com/v1/ticker?markets=KRW-BTC';

export const NAVER_KR = { KOSPI: 'kospi', KOSDAQ: 'kosdaq', FUT: 'kospi200f' };
export const NAVER_ASIA = { '.N225': 'nikkei', '.HSI': 'hsi', '.SSEC': 'shanghai' };
export const NAVER_US = { '.INX': 'sp500', '.IXIC': 'nasdaq', '.DJI': 'dji', '.SOX': 'sox' };
const YAHOO_KR_IDX = [{ key: 'kospi', sym: '^KS11' }, { key: 'kosdaq', sym: '^KQ11' }];
const YAHOO_ASIA_IDX = [{ key: 'nikkei', sym: '^N225' }, { key: 'hsi', sym: '^HSI' }, { key: 'shanghai', sym: '000001.SS' }];
const YAHOO_US_IDX = [{ key: 'sp500', sym: '^GSPC' }, { key: 'nasdaq', sym: '^IXIC' }, { key: 'dji', sym: '^DJI' }, { key: 'sox', sym: '^SOX' }];
// delayMin = 거래소가 밝힌 지연(정보용) — 배지 글은 앱이 원천 시각과 지금의 차이로 만든다.
export const YAHOO_MACRO = [
  { key: 'usdkrw', sym: 'KRW=X' },
  { key: 'wti', sym: 'CL=F', delayMin: 10 },
  { key: 'gold', sym: 'GC=F', delayMin: 10 },
  { key: 'vix', sym: '^VIX', delayMin: 15 },
  { key: 'dxy_idx', sym: 'DX-Y.NYB', delayMin: 10 },
  { key: 'us10y', sym: '^TNX', rate: true },   // 금리 — 등락률 없이 변화(%p)만(묶음 us10y 와 같다)
  { key: 'btc', sym: 'BTC-USD' },              // 앱 BTC 칸은 달러
  // 알림 대상 지수 · 원자재(점검 판 3 6단계) — 화면 · 요약 · 알림이 같은 실시간 값을 읽게. 필라델피아 반도체는 위 미국 지수 줄에 있다.
  //   닛케이 · 항셍 · 상하이는 네이버(NAVER_ASIA, 약 15분 늦음)가 본선이다 — Yahoo 는 전일 일봉이 빠지는 날 등락을 못 냈다(2026-12-23).
  { key: 'silver', sym: 'SI=F', delayMin: 10 },
  { key: 'copper', sym: 'HG=F', delayMin: 10 },
  { key: 'natgas', sym: 'NG=F', delayMin: 10 },
  { key: 'brent', sym: 'BZ=F' },
];

// 원자재 둘째 원천 — Yahoo 연속 선물은 월물이 바뀌는 무렵 지금 값과 전일 종가가 다른 월물이라 등락률이 틀어진다
// (2026-12-23 천연가스 -11.5%, 실제 -1.1%). CNBC 는 한 월물의 값과 전일 종가를 함께 준다. 규칙 = scripts/cnbc_quotes.py pick.
export const CNBC_SYM = { '@CL.1': 'wti', '@GC.1': 'gold', '@SI.1': 'silver', '@HG.1': 'copper', '@NG.1': 'natgas', '@LCO.1': 'brent' };
// CNBC 로만 채우는 칸(2026-12-28 갱신 속도 4단계) — 위와 같은 요청 하나에 이름만 더한다. 종전엔 매시 풀 런 값뿐이었다.
export const CNBC_ONLY = { '@PL.1': 'platinum', '@PA.1': 'palladium', '@RB.1': 'gasoline', '@HO.1': 'heatingoil', '@KC.1': 'coffee' };
// 10년 시장 금리(사용자 결정 2) — 공식 곡선과 계산 방식이 달라 묶음 칸(us10y …)에 얹지 않고 따로 보인다.
export const CNBC_10Y = { US10Y: 'm10y_us', 'KR10Y-KR': 'm10y_kr', 'JP10Y-JP': 'm10y_jp', 'DE10Y-DE': 'm10y_de', 'GB10Y-GB': 'm10y_uk' };
const CNBC_URL = 'https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?requestMethod=itv&noform=1&output=json&symbols='
  + [...Object.keys(CNBC_SYM), ...Object.keys(CNBC_ONLY), ...Object.keys(CNBC_10Y)].map(encodeURIComponent).join('%7C');
const CNBC_BASE = 0.003, CNBC_PRICE = 0.005, CNBC_GAP = 1.0;
const CNBC_EVERY_MS = 60_000, CNBC_KEEP_MS = 10 * 60_000;   // 1분에 한 번만 묻고, 못 받으면 10분까지 앞 값으로 견준다

export function parseCnbc(j, now) {
  const rows = j && j.FormattedQuoteResult && j.FormattedQuoteResult.FormattedQuote;
  const out = {};
  for (const q of Array.isArray(rows) ? rows : rows ? [rows] : []) {
    const key = CNBC_SYM[q && q.symbol], p = num(q && q.last), b = num(q && q.previous_day_closing);
    const m = /^(\d{4}-\d\d-\d\dT[\d:.]+[+-]\d\d):?(\d\d)$/.exec(String(q && q.last_time));
    const t = m ? Date.parse(m[1] + ':' + m[2]) : NaN;
    if (!key || !(p > 0) || !(b > 0) || !(t <= now + 10 * 60_000) || now - t > 30 * 3600_000) continue;
    const cp = (p / b - 1) * 100;
    // 전일 종가가 어느 날 정산가인지 아는 줄만 — 기준일이 같을 때만 Yahoo 와 견준다(정산 뒤 저녁에는 바뀌는 때가 다를 수 있다)
    const s = num(q.settlePrice), bd = /^\d{4}-\d\d-\d\d$/.test(String(q.settleDate)) ? q.settleDate : null;
    if (Math.abs(cp) <= 25 && bd && s > 0 && Math.abs(s - b) / b < 1e-4) out[key] = { p, b, bd, c: r6(p - b), cp: r6(cp), t: iso(t) };
  }
  return out;
}

/** CNBC 로만 채우는 칸 — 원자재(월물 하나의 값과 전일 정산가)와 10년 금리(변화 %p). */
export function parseCnbcOnly(j, now) {
  const rows = j && j.FormattedQuoteResult && j.FormattedQuoteResult.FormattedQuote;
  const out = {};
  for (const q of Array.isArray(rows) ? rows : rows ? [rows] : []) {
    const fut = CNBC_ONLY[q && q.symbol], bond = CNBC_10Y[q && q.symbol];
    if (!fut && !bond) continue;
    const pct = v => num(typeof v === 'string' ? v.replace(/%$/, '') : v);
    const p = pct(q.last), b = pct(q.previous_day_closing);
    const m = /^(\d{4}-\d\d-\d\dT[\d:.]+[+-]\d\d):?(\d\d)$/.exec(String(q.last_time));
    const t = m ? Date.parse(m[1] + ':' + m[2]) : NaN;
    if (p == null || b == null || !(t <= now + 10 * 60_000) || now - t > 100 * 3600_000) continue;   // 연휴 뒤 첫 거래 전까지는 앞 값
    if (bond) {
      if (p > 0 && p < 30 && Math.abs(p - b) <= 1) out[bond] = { p, c: r6(p - b), cp: null, t: iso(t), src: 'cnbc' };
      continue;
    }
    const s = num(q.settlePrice);
    if (!(p > 0) || !(b > 0) || !(s > 0) || Math.abs(s - b) / b >= 1e-4 || Math.abs(p / b - 1) > 0.25) continue;
    out[fut] = { p, c: r6(p - b), cp: r6((p / b - 1) * 100), t: iso(t), src: 'cnbc', delayMin: 10 };
  }
  return out;
}

/** Yahoo 칸들에서 월물이 어긋난 원자재만 CNBC 값으로 바꾼다(지연 표시는 그대로). */
export function fixRoll(items, cnbc) {
  const out = { ...items };
  for (const [k, q] of Object.entries(cnbc || {})) {
    const y = items[k];
    if (!y || y.cp == null || !(y.b > 0) || y.bd !== q.bd) continue;
    const sameBase = Math.abs(y.b - q.b) / q.b <= CNBC_BASE, samePrice = Math.abs(y.p - q.p) / q.p <= CNBC_PRICE;
    if (sameBase ? Math.abs(y.cp - q.cp) > CNBC_GAP : samePrice) out[k] = { ...y, ...q, src: 'cnbc' };
  }
  return out;
}

const num = v => {
  if (v == null || v === '') return null;
  const n = typeof v === 'number' ? v : Number(String(v).replace(/,/g, ''));
  return Number.isFinite(n) ? n : null;
};
const r6 = v => (v == null ? null : Math.round(v * 1e6) / 1e6);
const iso = ms => new Date(ms).toISOString();
const utcDay = ms => iso(ms).slice(0, 10);   // 무료 요금제 한도는 UTC 0시에 다시 센다

/**
 * 네이버 값 시각. 장이 닫혔으면(marketStatus ≠ OPEN) localTradedAt 이 정규장 끝(stockExchangeType.endTime)보다 늦어도
 * 값은 그 끝의 종가라서 끝 시각으로 내린다(2026-12-03 실측: 코스피 CLOSE · 20:15, 종목 20:00:00, 나스닥 17:15:59-05:00).
 * 반환 {ms, open} — 시각을 못 읽으면 null.
 */
export function naverTime(r) {
  const s = String((r && r.localTradedAt) || '');
  const ms = Date.parse(s);
  if (!Number.isFinite(ms)) return null;
  const open = r.marketStatus === 'OPEN';
  const end = String((r.stockExchangeType && r.stockExchangeType.endTime) || '');
  if (!open && /^\d{4}$/.test(end)) {
    const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::[\d.]+)?(Z|[+-]\d{2}:?\d{2})$/.exec(s);
    if (m && m[2] + m[3] > end) {
      const t = Date.parse(`${m[1]}T${end.slice(0, 2)}:${end.slice(2)}:00${m[4]}`);
      if (Number.isFinite(t)) return { ms: t, open };
    }
  }
  return { ms, open };
}

const kstDay = t => iso(Date.parse(t) + 9 * 3600_000).slice(0, 10);

/**
 * 같은 날(KST) 장 마감 확정 값(closed)이 장중 값(old)보다 시각이 앞서도 덮는가. 마감 값은 시각을 정규장 끝으로 내리므로
 * (naverTime · parseYahoo) 끝 시각 뒤에 찍힌 장중 값(선물 15:34 OPEN · 동시호가 직후)보다 이르다 — 시각만 보면 마감 값을 버려
 * 장중 값이 그날 밤까지 남았다. 다른 날 마감 값 · 이미 마감 값이 있을 때는 시각 규칙 그대로.
 */
export function closesSameDay(old, it) {
  return !!(it && it.closed && old && !old.closed && kstDay(old.t) === kstDay(it.t));
}

/** 네이버 한 줄 → 칸 {p, c, cp, t, src, closed?}. 값 · 등락률 · 시각 중 하나라도 없으면 null. */
export function parseNaverRow(r) {
  if (!r || typeof r !== 'object') return null;
  // 개장 전: 네이버가 어제 종가에 오늘 시각 · 등락 0 을 붙여 준다(항셍 09:23 PREOPEN 실측) — 어제 등락을 0 으로 덮지 않게 버린다
  if (NAVER_ASIA[r.reutersCode] && r.marketStatus === 'PREOPEN' && num(r.fluctuationsRatioRaw ?? r.fluctuationsRatio) === 0) return null;
  const delayMin = num(r.stockExchangeType && r.stockExchangeType.delayTime);
  const p = num(r.closePriceRaw ?? r.closePrice);
  const cp = num(r.fluctuationsRatioRaw ?? r.fluctuationsRatio);
  let c = num(r.compareToPreviousClosePriceRaw ?? r.compareToPreviousClosePrice);
  const t = naverTime(r);
  if (p == null || p <= 0 || cp == null || !t) return null;
  if (c != null && cp !== 0 && Math.sign(c) !== Math.sign(cp)) c = -c;   // 부호 없는 글 칸으로 왔을 때 등락률 쪽에 맞춘다
  return { p, c, cp, t: iso(t.ms), src: 'naver', ...(delayMin ? { delayMin } : {}), ...(t.open ? {} : { closed: true }) };
}

/** 네이버 응답 {datas:[…]} → {칸 이름: 칸}. keyOf(줄) 가 칸 이름(없으면 건너뜀). */
export function parseNaver(j, keyOf) {
  const out = {};
  for (const r of (j && Array.isArray(j.datas) ? j.datas : [])) {
    const k = r && keyOf(r);
    if (!k) continue;
    const it = parseNaverRow(r);
    if (it) out[k] = it;
  }
  return out;
}

/** 업비트 ticker 응답 → {btc_krw}. 값 시각 = trade_timestamp(체결, ms). */
export function parseUpbit(j) {
  const out = {};
  for (const r of (Array.isArray(j) ? j : [])) {
    if (!r || r.market !== 'KRW-BTC') continue;
    const p = num(r.trade_price), rate = num(r.signed_change_rate), ts = num(r.trade_timestamp);
    if (p == null || p <= 0 || rate == null || ts == null) continue;
    out.btc_krw = { p, c: num(r.signed_change_price), cp: r6(rate * 100), t: iso(ts), src: 'upbit' };
  }
  return out;
}

/**
 * Yahoo v8 chart → 칸. 전일 종가 = quotebase.pickBase(확인하지 못하면 등락은 null). 체결 시각이 정규장 끝(currentTradingPeriod.regular.end)을
 * 넘으면 끝으로 내린다. 지금이 정규장 밖이면 closed. opt.exchange(국내 종목) = 거래소 표식 검사(worker.js _quotesParse 와 같다).
 */
export function parseYahoo(j, now, opt = {}) {
  const res = j && j.chart && j.chart.result && j.chart.result[0];
  const m = res && res.meta;
  if (!m) return null;
  if (opt.exchange && (m.exchangeName !== opt.exchange || m.instrumentType === 'MUTUALFUND')) return null;
  const got = pickBase(opt.sym, res, chartQuery(opt.sym, now).range === '1d'), prev = got.base;
  const last = ((((res.indicators || {}).quote || [])[0] || {}).close || []).filter(v => v != null).pop();
  const p = num(m.regularMarketPrice), rt = num(m.regularMarketTime);
  if (p == null || p <= 0 || rt == null) return null;
  const reg = m.currentTradingPeriod && m.currentTradingPeriod.regular;
  const start = num(reg && reg.start), end = num(reg && reg.end);
  let ts = rt * 1000;
  if (end != null && ts > end * 1000) ts = end * 1000;
  const closed = start != null && end != null && (now < start * 1000 || now >= end * 1000);
  return {
    p, c: prev ? r6(p - prev) : null, cp: opt.rate || !prev ? null : r6((p / prev - 1) * 100), t: iso(ts), src: 'yahoo',
    // 선물 메타는 월물이 바뀔 때 일봉과 다른 월물 값일 때가 있다(2026-12-12 ZW=F) — 0.5% 넘게 어긋나면 근거를 싣지 않는다
    ...(prev && got.baseDate && (!/=F$/.test(opt.sym || '') || (last > 0 && Math.abs(p / last - 1) <= 0.005)) ? { b: r6(prev), bd: got.baseDate } : {}),      // 등락의 근거 — 경량 수집이 값과 함께 싣는다
    ...(opt.delayMin ? { delayMin: opt.delayMin } : {}), ...(closed ? { closed: true } : {}),
  };
}

/**
 * 다음 갱신까지(ms). lastSeen = 마지막으로 /live 를 부른 때, doReq = 오늘(UTC) DO 요청 수(fetch + alarm),
 * open = 국내 또는 미국 정규장 창. 그 밖은 평일 2분 · 주말 5분(무료 한도: DO 하나가 하루 내내 깨어 있어도 10,800 GB-s < 13,000).
 */
export function liveNextDelay(now, lastSeen, doReq, open) {
  if (lastSeen && now - lastSeen < LIVE_VIEWER_MS) return doReq > LIVE_DO_REQ_SOFT ? LIVE_FAST_SLOW_MS : LIVE_FAST_MS;
  if (open) return LIVE_OPEN_MS;
  const day = new Date(now).getUTCDay();
  return day >= 1 && day <= 5 ? LIVE_WEEKDAY_MS : LIVE_IDLE_MS;
}

/** 아시아 지수 장 창 — 도쿄 09:00 ~ 홍콩 17:00(KST), 원천이 15분 늦어 끝을 30분 넓힌다. UTC 평일 00:00~08:30. */
export function asiaWindow(d) {
  const day = d.getUTCDay(), m = d.getUTCHours() * 60 + d.getUTCMinutes();
  return day >= 1 && day <= 5 && m <= 8 * 60 + 30;
}

/** 장 창 기본값(휴장일 모름) — worker.js 의 LiveHub 하위 클래스가 inMarketHours 로 덮는다. 국내 KST 평일 09~16시 · 미국 UTC 평일 13~22시. */
export function liveWindowsPlain(d) {
  const day = d.getUTCDay(), h = d.getUTCHours();
  const wk = day >= 1 && day <= 5;
  return { kr: wk && h <= 6, us: wk && h >= 13 && h <= 21 };
}

/** ?k= → 국내 코드 목록(대문자 · 중복 없음 · 정렬 · 60개까지). 꼴이 틀린 코드는 조용히 뺀다 — 이상한 코드 하나로 전체 응답을 막지 않는다. */
export function liveCodes(raw) {
  const set = new Set(String(raw || '').split(',').map(s => s.trim().toUpperCase()).filter(c => LIVE_CODE.test(c)));
  return [...set].sort().slice(0, LIVE_CODES_MAX);
}

function v6Groups(s) {
  const [head, tail = ''] = s.split('::');
  const h = head ? head.split(':') : [], t = tail ? tail.split(':') : [];
  const full = s.includes('::') ? [...h, ...Array(Math.max(0, 8 - h.length - t.length)).fill('0'), ...t] : h;
  return full.map(x => (x || '0').padStart(4, '0'));
}
/** 사람 가르기 지문(값을 누구에게 줄지): IPv4 는 주소 그대로, IPv6 는 앞 64비트(기기 하나의 흔한 단위). */
export function liveWho(ip) {
  const s = String(ip || '').trim().toLowerCase();
  return s.includes(':') ? v6Groups(s).slice(0, 4).join(':') + '::/64' : s;
}
/** 망 지문(자리 상한만): IPv4 /24, IPv6 /48 — 주소를 바꿔 가며 자리를 채우지 못하게. */
export function liveNet(ip) {
  const s = String(ip || '').trim().toLowerCase();
  if (s.includes(':')) return v6Groups(s).slice(0, 3).join(':') + '::/48';
  const p = s.split('.');
  return p.length === 4 ? p.slice(0, 3).join('.') + '.0/24' : s;
}

/**
 * 넘은 단계 → 깨움 열쇠 목록 「대상:단계:방향:거래일」. 장이 닫힌 칸 · 등락률 없는 칸 · 원천 시각이 15분보다 오래됐거나
 * 5분 넘게 앞선 칸은 보지 않는다(닫힌 종가가 날이 바뀐 뒤 다시 「넘음」이 되지 않게). levels = {대상: [단계 %]}.
 */
export function liveCrossings(items, levels, now) {
  const out = [];
  for (const [key, lv] of Object.entries(levels || {})) {
    const it = items && items[key];
    if (!it || it.closed || typeof it.cp !== 'number' || !it.cp) continue;
    const t = Date.parse(it.t);
    if (!Number.isFinite(t) || now - t > LIVE_WAKE_FRESH_MS || t - now > 5 * 60_000) continue;
    const day = iso(t + (WAKE_KST.has(key) ? 9 * 3600_000 : 0)).slice(0, 10);
    for (const x of lv) if (Math.abs(it.cp) >= x) out.push(`${key}:${x}:${it.cp > 0 ? 'up' : 'down'}:${day}`);
  }
  return out;
}

/** Yahoo BTC-USD 1년 일봉 → 오늘(UTC) 비트코인 급변 단계(%, 소수 2자리) — A4 와 같은 식. 표본이 모자라면 null. */
export function btcWakeLevel(j, now) {
  const res = j && j.chart && j.chart.result && j.chart.result[0];
  const ts = res && res.timestamp;
  const q = res && res.indicators && res.indicators.quote && res.indicators.quote[0];
  if (!Array.isArray(ts) || !q || !Array.isArray(q.close)) return null;
  const today = utcDay(now), xs = [];
  for (let i = 0; i < ts.length; i++) {
    const c = num(q.close[i]);
    if (c != null && c > 0 && utcDay(ts[i] * 1000) < today) xs.push(c);   // 오늘 봉(지금 값)은 기준에서 뺀다
  }
  const w = xs.slice(-(LIVE_WAKE_BTC.window + 1)), r = [];
  for (let i = 0; i + 1 < w.length; i++) r.push((w[i + 1] / w[i] - 1) * 100);
  if (r.length < LIVE_WAKE_BTC.min) return null;
  const m = r.reduce((a, b) => a + b, 0) / r.length;
  const sd = Math.sqrt(r.reduce((a, b) => a + (b - m) ** 2, 0) / r.length);   // 모표준편차(statistics.pstdev)
  const [lo, hi] = LIVE_WAKE_BTC.clamp;
  return Math.round(Math.min(Math.max(LIVE_WAKE_BTC.sigma * sd, lo), hi) * 100) / 100;
}

/** 짧은 지문(FNV-1a 32비트) — ETag 용. */
function fnv(s) {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193); }
  return (h >>> 0).toString(36);
}
/** 오류 → 짧은 말(주소 · 코드를 싣지 않는다). */
const errWord = e => (e && e.name === 'TimeoutError' ? 'timeout' : e && /^(http \d+|empty|budget)$/.test(e.message) ? e.message : 'error');
const isMarketKey = k => !LIVE_CODE.test(k);
const newStats = day => ({ day, req: 0, alarms: 0, sub: 0, err: 0 });
// 깨움 기록(storage 'wake') — day/n = KST 날짜 · 그날 시도 수, at = 마지막 시도, seen = 끝난 열쇠(깨움 · 대기 런 · 포기),
//   fails = 실패한 열쇠의 시도 수, btc = {day(UTC), thr} 그날 비트코인 단계, last = 마지막 결과(헬스용)
const newWake = () => ({ v: 1, day: '', n: 0, at: 0, seen: {}, fails: {}, btc: null, btcTry: 0, last: null });
const SOURCES = ['naverKr', 'naverUs', 'naverAsia', 'naverStock', 'upbit', 'yahoo'];

/**
 * Durable Object — 메모리에 마지막 값. 저장(storage 키 'live')은 시장 칸 · 원천 상태 · 그날 셈만, 1분에 한 번 이하.
 * state = DurableObjectState(storage · blockConcurrencyWhile). cloudflare:workers 를 가져오지 않는 평범한 클래스(노드 시험이 그대로 부른다).
 */
export class LiveHub {
  constructor(state, env) {
    this.state = state;
    this.env = env;
    this.items = {};              // 칸 이름(시장 id · 국내 코드) → {p, c, cp, t, src, delayMin?, closed?}
    this.codes = new Map();       // 코드 → 만료 ms(메모리만) — 모든 사람이 묻는 코드의 합
    this.callers = new Map();     // 접속 주소 지문 → Map(코드 → {added, exp}) — 메모리만, 주소 원문은 두지 않는다
    this.callerSeen = new Map();  // 지문 → 마지막 요청 ms
    this.callerNet = new Map();   // 지문 → 망 지문(자리 상한용)
    this.fetched = new Map();     // 코드 → 그 종목 값을 마지막으로 받아 온 ms(값을 줄지 가르는 데만)
    this.tried = new Map();       // 코드 → 마지막으로 원천에 물어본 갱신 시작 ms(차례 정하기 — 원천이 답 안 하는 코드도 차례가 넘어간다)
    this.salt = Math.random().toString(36).slice(2);
    this.exch = new Map();        // 코드 → 'KS' | 'KQ'(네이버가 알려 준 시장, Yahoo 폴백 접미사 — 메모리만)
    this.src = Object.fromEntries(SOURCES.map(k => [k, { fails: 0 }]));
    this.stats = newStats(utcDay(Date.now()));
    this.lastSeen = 0;            // 마지막 /live(시청자)
    this.lastRun = 0;             // 마지막 갱신 시작
    this.lastOk = 0;              // 마지막으로 원천 하나라도 받은 갱신
    this.persistedAt = 0;
    this.alarmAt = undefined;     // 걸어 둔 alarm(ms) · null = 없음 · undefined = 아직 모름(storage 에 물어본다)
    this.wake = newWake();
    this.wakeSkip = null;         // 마지막으로 깨움을 미룬 까닭(cap · gap · budget, 메모리만 — 헬스용)
    if (state && typeof state.blockConcurrencyWhile === 'function') state.blockConcurrencyWhile(() => this._load());
  }

  /** 장 창 { kr, us } — worker.js 하위 클래스가 덮는다. */
  windows(d) { return liveWindowsPlain(d); }

  /** 알림 런 깨우기 — worker.js 하위 클래스가 덮는다(alerts-cron dispatch). true = 깨움 · 'queued' = 이미 대기 런 · false = 실패. */
  async wakeAlerts() { return false; }

  async _load() {
    try {
      const w = await this.state.storage.get('wake');
      if (w && w.v === 1) this.wake = { ...newWake(), ...w };
    } catch (_) { /* 못 읽으면 빈 기록 — 원장이 겹침을 막는다 */ }
    try {
      const s = await this.state.storage.get('live');
      if (!s || s.v !== 1) return;
      if (s.items && typeof s.items === 'object') for (const [k, v] of Object.entries(s.items)) if (isMarketKey(k)) this.items[k] = v;
      if (s.src && typeof s.src === 'object') for (const k of SOURCES) if (s.src[k]) this.src[k] = { fails: 0, ...s.src[k] };
      this.lastOk = s.lastOk || 0;
      this.lastRun = s.lastRun || 0;
      if (s.stats && s.stats.day === this.stats.day) this.stats = { ...this.stats, ...s.stats };
    } catch (_) { /* 못 읽으면 빈 채로 — 다음 갱신이 채운다 */ }
  }

  _count(k, n = 1) {
    const d = utcDay(Date.now());
    if (this.stats.day !== d) this.stats = newStats(d);
    this.stats[k] += n;
  }
  _doReq() { return this.stats.req + this.stats.alarms; }
  _open(now) { const w = this.windows(new Date(now)); return { ...w, any: !!(w.kr || w.us) }; }
  _delay(now) { return liveNextDelay(now, this.lastSeen, this._doReq(), this._open(now).any); }

  async fetch(request) {
    const now = Date.now();
    this._count('req');
    const url = new URL(request.url);
    if (url.pathname === '/health') return this._json(this._health(now), 200);
    const peek = url.searchParams.get('peek') === '1';   // 사람 아닌 읽기 — 시청자 아님 · 코드 없음 · 갱신을 당기지 않음
    if (!peek) this.lastSeen = now;
    const codes = peek ? [] : liveCodes(url.searchParams.get('k'));
    this._expire(now);
    // 사람마다 따로 센다: 남이 이미 묻던 코드라도 이 사람이 처음 물었으면 「새 코드」 — 값은 이 사람이 물은 뒤에 받아 온 것만 준다.
    //   그래야 응답 유무 · 시각 · 걸리는 시간으로 다른 사람의 관심 종목을 알아낼 수 없다(보안 검토 2026-12-03).
    const who = fnv(this.salt + (request.headers.get('X-Live-Who') || 'anon'));
    const net = fnv(this.salt + (request.headers.get('X-Live-Net') || 'anon'));
    let mine = this.callers.get(who);
    if (!mine && codes.length && this._netCount(net) < LIVE_CALLERS_PER_NET) {
      // 자리가 다 차면 2분 넘게 안 온 사람만 비운다 — 보고 있는 사람은 밀려나지 않는다. 비울 사람이 없으면 새 사람은 시장 칸만.
      //   한 망이 차지하는 자리는 4개까지라 주소를 바꿔 가며 자리를 채우려면 수백 개의 망이 필요하다.
      if (this.callers.size >= LIVE_CALLERS_MAX) this._dropCaller(this._stalestCaller(now));
      if (this.callers.size < LIVE_CALLERS_MAX) { mine = new Map(); this.callers.set(who, mine); this.callerNet.set(who, net); }
    }
    if (mine) this.callerSeen.set(who, now);
    // 받을지는 이 사람 자신의 코드 수(60)만 보고 정한다 — 모두가 나누는 표가 없으니 남을 밀어낼 일도, 남의 관심을 알아낼 길도 없다.
    let added = false;
    for (const c of mine ? codes : []) {
      const e = mine.get(c);
      if (e) { e.exp = now + LIVE_CODE_TTL_MS; this.codes.set(c, Math.max(this.codes.get(c) || 0, e.exp)); continue; }
      if (mine.size >= LIVE_CODES_MAX) continue;
      mine.set(c, { added: now, exp: now + LIVE_CODE_TTL_MS });
      this.codes.set(c, Math.max(this.codes.get(c) || 0, now + LIVE_CODE_TTL_MS));
      added = true;
    }
    // 오래 비어 있던 뒤 첫 사람 · 이 사람이 처음 묻는 코드 → 다음 갱신을 당긴다(갱신 사이 MIN_GAP_MS, 하루 요청이 많으면 당기지 않음)
    const soon = !peek && ((added && this._doReq() < LIVE_DO_REQ_SOFT) || now - this.lastRun > 2 * liveNextDelay(now, now, this._doReq(), true));
    try { await this._arm(now, soon); } catch (_) { this.alarmAt = undefined; }
    const items = {};
    for (const [k, v] of Object.entries(this.items)) if (isMarketKey(k)) items[k] = v;
    for (const c of codes) {
      const e = mine && mine.get(c);
      if (e && this.items[c] && (this.fetched.get(c) || 0) >= e.added) items[c] = this.items[c];
    }
    const stale = !this.lastOk || now - this.lastOk > STALE_MS;
    const etag = `"${fnv(JSON.stringify(items))}-${stale ? 1 : 0}"`;
    if (request.headers.get('If-None-Match') === etag) return new Response(null, { status: 304, headers: { ETag: etag } });
    const body = { at: this.lastOk ? iso(this.lastOk) : null, items, stale };
    return this._json(body, 200, { ETag: etag });
  }

  _json(obj, status, extra) {
    return new Response(JSON.stringify(obj), { status, headers: { 'content-type': 'application/json; charset=utf-8', ...(extra || {}) } });
  }

  _dropCode(c) { this.codes.delete(c); delete this.items[c]; this.exch.delete(c); this.fetched.delete(c); this.tried.delete(c); }
  _expire(now) {
    for (const [who, m] of this.callers) {
      for (const [c, e] of m) if (e.exp <= now) m.delete(c);
      if (!m.size) { this.callers.delete(who); this.callerSeen.delete(who); this.callerNet.delete(who); }
    }
    for (const [c, exp] of this.codes) if (exp <= now) this._dropCode(c);
  }
  _codeHeld(c) { for (const m of this.callers.values()) if (m.has(c)) return true; return false; }
  _dropCaller(who) {
    const m = who != null && this.callers.get(who);
    if (!m) return;
    this.callers.delete(who); this.callerSeen.delete(who); this.callerNet.delete(who);
    for (const c of m.keys()) if (!this._codeHeld(c)) this._dropCode(c);
  }
  _stalestCaller(now) {
    let best = null, bt = now - LIVE_CALLER_IDLE_MS;
    for (const who of this.callers.keys()) { const t = this.callerSeen.get(who) || 0; if (t <= bt) { bt = t; best = who; } }
    return best;
  }
  /**
   * 종목을 물을 차례. ① 누군가 물은 뒤 아직 한 번도 원천에 묻지 않은 코드 — 그 사람이 물은 시각 순(남이 먼저 묻던 코드든
   * 처음 보는 코드든 똑같이 「물은 시각」만 본다 → 기다리는 시간으로 남의 관심을 알 수 없다). ② 나머지는 마지막으로 물어본 때가
   * 오래된 순(원천이 답하지 않는 코드도 물어본 때가 찍혀 뒤로 간다 → 죽은 코드가 앞자리를 차지하지 못한다).
   */
  _stockOrder(codes) {
    const pend = new Map();
    for (const m of this.callers.values()) for (const [c, e] of m) {
      if (e.added > (this.tried.get(c) || 0) && !(pend.get(c) <= e.added)) pend.set(c, e.added);
    }
    const key = c => (pend.has(c) ? [0, pend.get(c)] : [1, this.tried.get(c) || 0]);
    return [...codes].sort((a, b) => { const x = key(a), y = key(b); return x[0] - y[0] || x[1] - y[1] || (a < b ? -1 : 1); });
  }
  _netCount(net) { let n = 0; for (const v of this.callerNet.values()) if (v === net) n++; return n; }
  /** 누군가 물은 뒤로 아직 한 번도 받아 오지 않은 코드가 있나 — 있으면 장 밖이어도 종목을 받는다(기다린 시간으로 남의 관심을 짐작하지 못하게). */
  _pendingCodes() {
    for (const m of this.callers.values()) for (const [c, e] of m) if ((this.tried.get(c) || 0) < e.added) return true;
    return false;
  }

  /** alarm 을 건다 — 없거나, 원하는 때보다 늦게 걸려 있으면 당긴다. 걸린 때는 메모리에 둬 /live 마다 storage 를 부르지 않는다. */
  async _arm(now, soon) {
    if (this.alarmAt === undefined) this.alarmAt = (await this.state.storage.getAlarm()) ?? null;
    const want = soon ? Math.max(now + 200, this.lastRun + MIN_GAP_MS) : now + this._delay(now);
    if (this.alarmAt == null || this.alarmAt > want) {
      await this.state.storage.setAlarm(want);
      this.alarmAt = want;
    }
  }

  async alarm() {
    const now = Date.now();
    this.alarmAt = null;            // 지금 도는 alarm 은 런타임이 지웠다
    this._count('alarms');
    try {
      this._expire(now);
      await this._refresh(now);
    } catch (_) {
      this._count('err');
    } finally {
      try { await this._persist(Date.now()); } catch (_) { /* 다음 분에 다시 */ }
      // 고리가 끊기지 않게 — 여기서 못 걸면 다음 /live 가 _arm 으로 다시 건다
      try { const at = Date.now() + this._delay(Date.now()); await this.state.storage.setAlarm(at); this.alarmAt = at; } catch (_) { this.alarmAt = undefined; }
    }
  }

  async _persist(now) {
    if (now - this.persistedAt < PERSIST_MS) return;
    this.persistedAt = now;
    const items = {};
    for (const [k, v] of Object.entries(this.items)) if (isMarketKey(k)) items[k] = v;
    await this.state.storage.put('live', { v: 1, items, src: this.src, lastOk: this.lastOk, lastRun: this.lastRun, stats: this.stats });
  }

  async _get(url, budget, headers) {
    if (budget.left <= 0) throw new Error('budget');
    budget.left--;
    this._count('sub');
    const r = await fetch(url, { headers, signal: AbortSignal.timeout(FETCH_TIMEOUT_MS) });
    if (!r.ok) throw new Error('http ' + r.status);
    return r.json();
  }

  /** 받은 칸을 얹는다. 원천 시각이 지금 칸보다 앞서는 값(폴백이 더 늦은 값을 줄 때)은 받지 않는다. */
  _merge(got, at) {
    let n = 0;
    for (const [k, it] of Object.entries(got)) {
      if (!isMarketKey(k)) this.fetched.set(k, at);   // 갱신 「시작」 시각 — 갱신 도중에 처음 물은 사람은 다음 갱신 값부터 받는다(보안 검토 2차)
      const old = this.items[k];
      if (old && Date.parse(old.t) > Date.parse(it.t) && !closesSameDay(old, it)) continue;
      this.items[k] = it;
      n++;
    }
    return n;
  }

  /**
   * 원천 하나: 받으면 ok · 실패 수 0, 못 받으면 실패 수 +1. allowEmpty = 응답은 왔는데 칸이 0개여도 실패로 세지 않는다
   * (종목 — 없는 코드만 물었을 때 네이버가 빈 목록을 준다. 그걸로 네이버를 폴백으로 넘기지 않게).
   */
  async _run(name, now, fn, allowEmpty) {
    const st = this.src[name];
    try {
      const got = await fn();
      if (!got || (!allowEmpty && !Object.keys(got).length)) throw new Error('empty');
      this._merge(got, now);
      st.ok = now; st.got = now; st.fails = 0; st.err = null;
      return true;
    } catch (e) {
      st.fails = (st.fails || 0) + 1; st.err = errWord(e);
      this._count('err');
      return false;
    }
  }

  /**
   * 네이버 쪽 시도. 네이버가 3번 내리 실패하면 mode = yahoo 로 두고 5분마다(retryAt) 네이버를 다시 본다.
   * 돌려주는 값 = 이번에 Yahoo 폴백을 돌려야 하는가.
   */
  async _naverTry(name, now, viaNaver, allowEmpty) {
    const st = this.src[name];
    if (st.mode === 'yahoo' && now < (st.retryAt || 0)) return true;
    if (await this._run(name, now, viaNaver, allowEmpty)) { st.mode = 'naver'; st.retryAt = 0; return false; }
    if (st.fails < NAVER_FAIL_MAX) return false;
    st.mode = 'yahoo'; st.retryAt = now + NAVER_RETRY_MS;
    return true;
  }

  /** Yahoo 폴백 결과를 얹는다. 폴백도 이 원천의 칸을 채운 것으로 본다(got) — 장 밖 5분 규칙이 폴백 값으로도 돈다. */
  async _fallback(name, now, viaYahoo) {
    const st = this.src[name];
    try {
      const got = await viaYahoo();
      if (!got || !Object.keys(got).length) throw new Error('empty');
      this._merge(got, now);
      st.got = now; st.fbOk = now; st.fbErr = null;
    } catch (e) {
      st.fbErr = errWord(e);
      this._count('err');
    }
  }

  /** 네이버 원천 하나 + 필요하면 곧바로 Yahoo 폴백(지수). */
  async _naver(name, now, viaNaver, viaYahoo) {
    if (await this._naverTry(name, now, viaNaver)) await this._fallback(name, now, viaYahoo);
  }

  /** 원자재 둘째 원천(CNBC) — 1분에 한 번. */
  async _cnbc(now, budget) {
    const had = this.cnbc;
    if (had && now - had.at < CNBC_EVERY_MS) return had.items;
    try {
      const j = await this._get(CNBC_URL, budget, YAHOO_HEAD), items = parseCnbc(j, now), only = parseCnbcOnly(j, now);
      if (Object.keys(items).length || Object.keys(only).length) this.cnbc = { at: now, items, only };
    } catch (_) { /* 둘째 원천 — 없어도 Yahoo 로 그대로 간다 */ }
    return this.cnbc && now - this.cnbc.at < CNBC_KEEP_MS ? this.cnbc.items : {};
  }

  /** Yahoo 기호 여럿(따로따로 — 하나가 실패해도 나머지는 받는다). 하나도 못 받으면 빈 칸. */
  async _yahooMany(list, now, budget) {
    const out = {};
    await Promise.all(list.map(async x => {
      try {
        const it = parseYahoo(await this._get(chartUrl(x.sym, now), budget, YAHOO_HEAD), now, x);
        if (it) out[x.key] = it;
      } catch (_) { /* 이 기호만 빠진다 */ }
    }));
    return out;
  }

  async _naverStocks(all, budget) {
    const out = {};
    // 한 번에 LIVE_STOCK_BATCHES 묶음까지 — 코드가 아무리 많아도 원천을 두드리는 양은 같다
    const codes = this._stockOrder(all).slice(0, LIVE_STOCK_BATCHES * NAVER_STOCK_BATCH);
    for (const c of codes) this.tried.set(c, this.lastRun);
    for (let i = 0; i < codes.length; i += NAVER_STOCK_BATCH) {
      const j = await this._get(NAVER_STOCK_URL + codes.slice(i, i + NAVER_STOCK_BATCH).join(','), budget, NAVER_HEAD);
      for (const r of (j && Array.isArray(j.datas) ? j.datas : [])) {
        const code = r && String(r.itemCode || '');
        if (!this.codes.has(code)) continue;
        const ex = r.stockExchangeType && r.stockExchangeType.code;
        if (ex === 'KS' || ex === 'KQ') this.exch.set(code, ex);
        const it = parseNaverRow(r);
        if (it) out[code] = it;
      }
    }
    return out;
  }

  /** 종목 Yahoo 폴백 — 남은 하위 요청 안에서, 오래된 값부터. 시장을 모르면 .KS 다음 .KQ(거래소 표식 검사). */
  async _yahooStocks(codes, now, budget) {
    const out = {};
    let n = 0;
    for (const c of this._stockOrder(codes)) {
      if (budget.left <= 0 || n++ >= LIVE_STOCK_YAHOO_MAX) break;
      this.tried.set(c, this.lastRun);
      const ex = this.exch.get(c);
      const tries = ex === 'KQ' ? [['.KQ', 'KOE']] : ex === 'KS' ? [['.KS', 'KSC']] : [['.KS', 'KSC'], ['.KQ', 'KOE']];
      for (const [suf, exchange] of tries) {
        if (budget.left <= 0) break;
        try {
          const it = parseYahoo(await this._get(chartUrl(c + suf, now), budget, YAHOO_HEAD), now, { exchange, sym: c + suf });
          if (it) { out[c] = it; this.exch.set(c, suf === '.KQ' ? 'KQ' : 'KS'); break; }
        } catch (_) { /* 다음 접미사 */ }
      }
    }
    return out;
  }

  /** 한 번 갱신 — 원천마다 따로. 장 밖 네이버 지수 · 종목은 5분에 한 번(새 코드가 있으면 바로). */
  async _refresh(now) {
    this.lastRun = now;
    const budget = { left: SUB_BUDGET };
    const w = this._open(now);
    const codes = [...this.codes.keys()];
    const due = (name, open) => open || !this.src[name].got || now - this.src[name].got >= CLOSED_REFRESH_MS;
    const stockDue = codes.length > 0 && (due('naverStock', w.kr) || codes.some(c => !this.items[c]) || this._pendingCodes());
    const jobs = [
      this._run('upbit', now, async () => parseUpbit(await this._get(UPBIT_URL, budget, { 'Accept': 'application/json' }))),
      this._run('yahoo', now, async () => {
        const [got, second] = await Promise.all([this._yahooMany(YAHOO_MACRO, now, budget), this._cnbc(now, budget)]);
        return { ...fixRoll(got, second), ...((this.cnbc && this.cnbc.at === now && this.cnbc.only) || {}) };
      }),
    ];
    if (due('naverKr', w.kr)) jobs.push(this._naver('naverKr', now,
      async () => parseNaver(await this._get(NAVER_KR_URL, budget, NAVER_HEAD), r => NAVER_KR[r.itemCode]),
      () => this._yahooMany(YAHOO_KR_IDX, now, budget)));
    if (due('naverUs', w.us)) jobs.push(this._naver('naverUs', now,
      async () => parseNaver(await this._get(NAVER_US_URL, budget, NAVER_HEAD), r => NAVER_US[r.reutersCode]),
      () => this._yahooMany(YAHOO_US_IDX, now, budget)));
    // 개장 전에는 세 지수가 모두 버려져(PREOPEN) 빈 칸이 정상이다 — 실패로 세지 않는다(allowEmpty)
    if (due('naverAsia', asiaWindow(new Date(now)))) jobs.push(this._naverTry('naverAsia', now,
      async () => parseNaver(await this._get(NAVER_ASIA_URL, budget, NAVER_HEAD), r => NAVER_ASIA[r.reutersCode]), true)
      .then(fb => (fb ? this._fallback('naverAsia', now, () => this._yahooMany(YAHOO_ASIA_IDX, now, budget)) : null)));
    // 종목: 네이버는 다른 원천과 함께, Yahoo 폴백은 남은 예산을 쓰므로 맨 뒤에
    let stockFallback = false;
    if (stockDue) jobs.push(this._naverTry('naverStock', now, () => this._naverStocks(codes, budget), true).then(fb => { stockFallback = fb; }));
    await Promise.all(jobs);
    if (stockFallback) await this._fallback('naverStock', now, () => this._yahooStocks(codes, now, budget));
    if (SOURCES.some(k => this.src[k].got === now)) this.lastOk = now;
    try { await this._wake(now, budget); } catch (_) { this._count('err'); }   // 깨움 오류가 갱신을 망치지 않게
  }

  /**
   * 즉시 깨움 — 이번 갱신 값으로 그날 처음 넘은 단계가 있으면 alerts-cron 을 한 번 깨운다. 한 번의 dispatch 가 그때 새로 넘은
   * 모든 열쇠를 덮는다. 상한 · 사이 · 예산에 걸린 열쇠는 기록하지 않아 다음 갱신에 다시 본다. 시도 전에 기록을 먼저 남긴다
   * (dispatch 도중 DO 가 내려가도 같은 열쇠를 쏟아내지 않게). 실패한 열쇠는 다음 갱신(사이를 지킨 뒤)에 한 번만 다시 — 그 뒤엔 포기.
   */
  async _wake(now, budget) {
    if (!(this.env && (this.env.GH_ACTIONS_TOKEN || this.env.GH_DISPATCH_TOKEN))) return;            // 시험 · 로컬: 원천 · storage · dispatch 아무것도 안 부른다
    const w = this.wake;
    const kday = iso(now + 9 * 3600_000).slice(0, 10);
    if (w.day !== kday) { w.day = kday; w.n = 0; }
    const dirty = await this._btcLevel(now, budget);
    const levels = { ...LIVE_WAKE_TIERS, ...(w.btc && w.btc.thr ? { btc: [w.btc.thr] } : {}) };
    const due = liveCrossings(this.items, levels, now).filter(k => !(k in w.seen));
    const skip = !due.length ? null : w.n >= LIVE_WAKE_DAY_MAX ? 'cap' : now - w.at < LIVE_WAKE_GAP_MS ? 'gap' : budget.left < WAKE_SUB ? 'budget' : null;
    if (!due.length || skip) {
      this.wakeSkip = skip;                                              // 남은 열쇠가 없으면 null
      if (dirty) await this.state.storage.put('wake', w);
      return;
    }
    budget.left -= WAKE_SUB;
    w.n++; w.at = now;
    for (const k of due) w.fails[k] = (w.fails[k] || 0) + 1;          // 끝나기 전까지는 실패로 센다
    await this.state.storage.put('wake', w);
    let res = false;
    try { res = await this.wakeAlerts(due); } catch (_) { res = false; }
    for (const k of due) {
      if (res || w.fails[k] >= 2) { w.seen[k] = now; delete w.fails[k]; }
    }
    w.last = { at: now, keys: due, res: res === true ? 'sent' : res === 'queued' ? 'queued' : 'failed' };
    this.wakeSkip = null;
    const keep = iso(now - 3 * 86400_000).slice(0, 10);                  // 사흘 지난 열쇠는 버린다(거래일은 열쇠 끝)
    for (const m of [w.seen, w.fails]) for (const k of Object.keys(m)) if (k.slice(-10) < keep) delete m[k];
    await this.state.storage.put('wake', w);
  }

  /**
   * 그날(UTC) 비트코인 단계 — Yahoo 1년 일봉 한 번(실패하면 30분 뒤 다시 — 시도 시각도 storage 에 남겨 DO 가 내려갔다 깨어나도
   * 갱신마다 다시 부르지 않게). 기록이 바뀌었으면 true(저장할 것).
   */
  async _btcLevel(now, budget) {
    const day = utcDay(now), w = this.wake;
    if ((w.btc && w.btc.day === day) || now - (w.btcTry || 0) < BTC_LEVEL_RETRY_MS || budget.left < 1 + WAKE_SUB) return false;
    w.btcTry = now;
    try {
      const thr = btcWakeLevel(await this._get(BTC_DAILY_URL, budget, YAHOO_HEAD), now);
      if (thr != null) w.btc = { day, thr };                              // null = 표본 부족 · 빈 응답(그날 비트코인은 안 깨움), 30분 뒤 다시
    } catch (_) {
      this._count('err');
    }
    return true;
  }

  /** /live/health — 셈 · 원천 상태만(코드 · 비밀 없음). 바깥에는 종목 수와 하위 요청 수를 내보내지 않는다. */
  _health(now) {
    const ageSec = ms => (ms ? Math.round((now - ms) / 1000) : null);
    const w = this._open(now);
    return {
      at: iso(now),
      day: this.stats.day,
      counts: { doRequests: this._doReq(), fetches: this.stats.req, alarms: this.stats.alarms, errors: this.stats.err },
      doRequestSoftLimit: LIVE_DO_REQ_SOFT,
      cadenceSec: Math.round(this._delay(now) / 1000),
      nextAlarmInSec: this.alarmAt ? Math.round((this.alarmAt - now) / 1000) : null,
      lastRefreshAgeSec: ageSec(this.lastRun),
      lastOkAgeSec: ageSec(this.lastOk),
      viewerAgeSec: ageSec(this.lastSeen),
      marketOpen: { kr: !!w.kr, us: !!w.us },
      marketItems: Object.keys(this.items).filter(isMarketKey).length,
      sources: Object.fromEntries(SOURCES.map(k => {
        const s = this.src[k];
        return [k, { mode: s.mode || 'direct', okAgeSec: ageSec(s.ok), gotAgeSec: ageSec(s.got), fails: s.fails || 0, err: s.err || null, fallbackErr: s.fbErr || null }];
      })),
      wake: {
        enabled: !!(this.env && (this.env.GH_ACTIONS_TOKEN || this.env.GH_DISPATCH_TOKEN)),         // 값은 싣지 않는다 — 있고 없음만
        day: this.wake.day || null,
        tries: this.wake.n,
        cap: LIVE_WAKE_DAY_MAX,
        lastAgeSec: ageSec(this.wake.at),
        last: this.wake.last ? { ageSec: ageSec(this.wake.last.at), keys: this.wake.last.keys, res: this.wake.last.res } : null,
        retrying: Object.keys(this.wake.fails).length,
        skipped: this.wakeSkip,
        btcLevelPct: this.wake.btc ? this.wake.btc.thr : null,
      },
    };
  }
}

/**
 * Worker 쪽 GET /live · /live/health — DO 로 넘긴다. baseHeaders = worker.js 의 GET_CORS + 보안 헤더.
 * 늘 Cache-Control: no-store · ETag 를 화면 JS 가 읽게 Access-Control-Expose-Headers. 304 에도 CORS 를 붙인다.
 * 코드는 여기서 걸러(liveCodes) 깨끗한 주소로만 넘긴다. DO 바인딩이 없거나 DO 가 실패하면 503(앱은 묶음 값으로 계속).
 */
export async function handleLive(request, env, url, baseHeaders) {
  const h = { ...(baseHeaders || {}), 'Cache-Control': 'no-store', 'Access-Control-Expose-Headers': 'ETag' };
  const json = (status, obj) => new Response(JSON.stringify(obj), { status, headers: { ...h, 'content-type': 'application/json; charset=utf-8' } });
  if (!env || !env.LIVE) return json(503, { error: 'live_unavailable' });
  const target = new URL(url.pathname === '/live/health' ? 'https://live/health' : 'https://live/live');
  // 사람 가르기용 지문 재료(DO 가 소금을 섞어 메모리에서만 쓴다, 저장 · 기록 안 함)
  const ip = request.headers.get('CF-Connecting-IP') || '';
  const who = liveWho(ip), net = liveNet(ip);
  const codes = liveCodes(url.searchParams.get('k'));
  if (url.pathname === '/live' && url.searchParams.get('peek') === '1') target.searchParams.set('peek', '1');   // 알림 런 — 시장 칸만
  else if (codes.length && url.pathname === '/live') target.searchParams.set('k', codes.join(','));
  try {
    const stub = env.LIVE.get(env.LIVE.idFromName('main'));
    const inm = request.headers.get('If-None-Match');
    const fh = { 'X-Live-Who': who, 'X-Live-Net': net };
    if (inm) fh['If-None-Match'] = inm;
    const r = await stub.fetch(target.toString(), { headers: fh });
    const etag = r.headers.get('ETag');
    if (r.status === 304) return new Response(null, { status: 304, headers: { ...h, ...(etag ? { ETag: etag } : {}) } });
    const text = await r.text();
    return new Response(text, { status: r.status, headers: { ...h, 'content-type': 'application/json; charset=utf-8', ...(etag ? { ETag: etag } : {}) } });
  } catch (_) {
    return json(503, { error: 'live_unavailable' });
  }
}
