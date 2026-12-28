// GET /live · LiveHub(DO) 자가 점검 — 원천 파서(네이버 · 업비트 · Yahoo, 2026-12-03 실측 응답을 줄인 견본) · 장 닫힌 뒤 시각 내리기 ·
// 갱신 간격 · 코드 거르기 · 304 · 요청한 코드만 싣기 · 네이버 3번 실패 → Yahoo · 5분 뒤 다시 네이버 · 저장 1분 상한 · 다시 깨어날 때 복원 ·
// Worker 경로(CORS · ETag 노출 · no-store · 503) · 즉시 깨움(넘은 단계 · 비트코인 단계 · 다시 깨어나도 한 번 · 하루 상한 · 사이 ·
// 토큰 없으면 안 부름 · 실패 → 헬스 + 한 번만 다시 · 대기 런 · 예산) · peek(사람 아닌 읽기).
// 가짜 fetch · 가짜 storage 만 쓴다(바깥을 부르지 않는다).
//
// 실행: node cloudflare-worker/test_live.mjs
import worker, { LiveHub } from './worker.js';
import { liveWho, liveNet,
  naverTime, parseNaver, parseNaverRow, parseUpbit, parseYahoo, parseCnbc, parseCnbcOnly, fixRoll, asiaWindow, LIVE_WEEKDAY_MS, liveNextDelay, liveCodes, NAVER_KR, NAVER_US,
  LIVE_FAST_MS, LIVE_FAST_SLOW_MS, LIVE_OPEN_MS, LIVE_IDLE_MS,
  liveCrossings, btcWakeLevel, LIVE_WAKE_TIERS, LIVE_WAKE_DAY_MAX, LIVE_WAKE_GAP_MS,
} from './live.js';

let fails = 0;
const check = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { console.log(`  OK   ${label}`); return; }
  fails++;
  console.log(`  FAIL ${label}: ${JSON.stringify(got)} (기대 ${JSON.stringify(want)})`);
};

// ── 견본(실측 응답 줄임) ─────────────────────────────
const KS = { code: 'KS', zoneId: 'Asia/Seoul', delayTime: 0, startTime: '0900', endTime: '1530' };
const NAVER_KR_CLOSED = { pollingInterval: 70000, datas: [
  { itemCode: 'KOSPI', stockExchangeType: KS, closePriceRaw: '5518.27', compareToPreviousClosePriceRaw: '169.41', fluctuationsRatioRaw: '3.17', marketStatus: 'CLOSE', localTradedAt: '2026-12-03T20:15:00+09:00' },
  { itemCode: 'KOSDAQ', stockExchangeType: { ...KS, code: 'KQ' }, closePriceRaw: '756.13', compareToPreviousClosePriceRaw: '23.93', fluctuationsRatioRaw: '3.27', marketStatus: 'CLOSE', localTradedAt: '2026-12-03T20:15:00+09:00' },
  { itemCode: 'FUT', stockExchangeType: KS, closePriceRaw: '859.00', compareToPreviousClosePriceRaw: '28.20', fluctuationsRatioRaw: '3.39', marketStatus: 'CLOSE', localTradedAt: '2026-12-03T15:34:59+09:00' },   // 선물도 끝 1530(12-11 실측)
] };
const NAVER_KR_OPEN = { datas: [
  { itemCode: 'KOSPI', stockExchangeType: KS, closePriceRaw: '5501.10', compareToPreviousClosePriceRaw: '-17.17', fluctuationsRatioRaw: '-0.31', marketStatus: 'OPEN', localTradedAt: '2026-12-04T11:00:07+09:00' },
  { itemCode: 'KOSDAQ', stockExchangeType: KS, closePriceRaw: '760.00', compareToPreviousClosePriceRaw: '3.87', fluctuationsRatioRaw: '0.51', marketStatus: 'OPEN', localTradedAt: '2026-12-04T11:00:07+09:00' },
] };
const NYS = { code: 'NYS', zoneId: 'EST5EDT', delayTime: 0, startTime: '0930', endTime: '1600' };
const NAVER_US_CLOSED = { datas: [
  { reutersCode: '.INX', stockExchangeType: NYS, closePriceRaw: '7401.26', compareToPreviousClosePriceRaw: '-2.94', fluctuationsRatioRaw: '-0.04', marketStatus: 'CLOSE', localTradedAt: '2026-12-02T16:29:45-05:00' },
  { reutersCode: '.IXIC', stockExchangeType: NYS, closePriceRaw: '24689.01', compareToPreviousClosePriceRaw: '-111.03', fluctuationsRatioRaw: '-0.45', marketStatus: 'CLOSE', localTradedAt: '2026-12-02T17:15:59-05:00' },
  { reutersCode: '.DJI', stockExchangeType: NYS, closePriceRaw: '51257.32', compareToPreviousClosePriceRaw: '321.99', fluctuationsRatioRaw: '0.63', marketStatus: 'CLOSE', localTradedAt: '2026-12-02T16:30:11-05:00' },
  { reutersCode: '.SOX', stockExchangeType: NYS, closePriceRaw: '9626.80', compareToPreviousClosePriceRaw: '-256.39', fluctuationsRatioRaw: '-2.59', marketStatus: 'CLOSE', localTradedAt: '2026-12-02T17:15:59-05:00' },
] };
const stockRow = (code, price, pct, at, status = 'OPEN', ex = 'KS') => ({
  itemCode: code, stockExchangeType: { ...KS, code: ex }, closePriceRaw: String(price), compareToPreviousClosePriceRaw: String(Math.round(price * pct / 100)),
  fluctuationsRatioRaw: String(pct), marketStatus: status, localTradedAt: at,
});
const UPBIT = [{ market: 'KRW-BTC', trade_price: 72330000, signed_change_price: -7235000, signed_change_rate: -0.0909319424, trade_timestamp: 1796298110609, timestamp: 1796298110661 }];
// 앞 날짜 봉(06:00Z = 15:00 KST, 30분봉의 원화 기준 봉과도 맞는다)에 전일 종가를 싣는다 — 기준가는 메타가 아니라 날짜로 찾은 봉이다
const yahoo = (meta) => {
  const t = meta.regularMarketTime, prevDay = t - (t % 86400) - 86400 + 6 * 3600;
  return { chart: { result: [{ meta, timestamp: [prevDay, t], indicators: { quote: [{ close: [meta.chartPreviousClose, meta.regularMarketPrice] }] } }] } };
};
const DAY = 1796256000;   // 2026-12-03 00:00Z
const Y_CL = yahoo({ regularMarketPrice: 85.31, chartPreviousClose: 86.99, regularMarketTime: 1796297553, exchangeName: 'NYM', instrumentType: 'FUTURE', currentTradingPeriod: { regular: { start: 1796274000, end: 1796360340 } } });
const Y_KS11 = yahoo({ regularMarketPrice: 5518.27, chartPreviousClose: 5348.86, regularMarketTime: 1796295940, exchangeName: 'KSC', instrumentType: 'INDEX', currentTradingPeriod: { regular: { start: DAY, end: DAY + 6.5 * 3600 } } });
const Y_TNX = yahoo({ regularMarketPrice: 5.076, chartPreviousClose: 5.054, regularMarketTime: 1796241594, exchangeName: 'CGI', instrumentType: 'INDEX', currentTradingPeriod: { regular: { start: 1796304000, end: 1796328000 } } });

console.log('네이버 시각 — 장이 닫히면 정규장 끝으로 내린다');
check('코스피 CLOSE 20:15 → 15:30 KST', new Date(naverTime(NAVER_KR_CLOSED.datas[0]).ms).toISOString(), '2026-12-03T06:30:00.000Z');
check('선물 CLOSE 15:34:59 (끝 15:30 뒤) → 15:30 KST', new Date(naverTime(NAVER_KR_CLOSED.datas[2]).ms).toISOString(), '2026-12-03T06:30:00.000Z');
check('CLOSE 인데 끝 전 시각이면 그대로', new Date(naverTime({ ...NAVER_KR_CLOSED.datas[2], localTradedAt: '2026-12-03T15:20:00+09:00' }).ms).toISOString(), '2026-12-03T06:20:00.000Z');
check('나스닥 CLOSE 17:15:59-05:00 → 16:00-05:00', new Date(naverTime(NAVER_US_CLOSED.datas[1]).ms).toISOString(), '2026-12-02T21:00:00.000Z');
check('OPEN 은 그대로 + open', naverTime(NAVER_KR_OPEN.datas[0]), { ms: Date.parse('2026-12-04T11:00:07+09:00'), open: true });
check('시각 못 읽음 → null', naverTime({ localTradedAt: 'x' }), null);

console.log('네이버 파서');
const kr = parseNaver(NAVER_KR_CLOSED, r => NAVER_KR[r.itemCode]);
check('국내 지수 칸 이름', Object.keys(kr), ['kospi', 'kosdaq', 'kospi200f']);
check('코스피 칸', kr.kospi, { p: 5518.27, c: 169.41, cp: 3.17, t: '2026-12-03T06:30:00.000Z', src: 'naver', closed: true });
const us = parseNaver(NAVER_US_CLOSED, r => NAVER_US[r.reutersCode]);
check('미국 지수 칸 이름', Object.keys(us), ['sp500', 'nasdaq', 'dji', 'sox']);
check('S&P 500 = 7401.26 · −0.04% · 16:00 ET', [us.sp500.p, us.sp500.cp, us.sp500.t, us.sp500.closed], [7401.26, -0.04, '2026-12-02T21:00:00.000Z', true]);
check('부호 없는 변화량은 등락률 쪽으로', parseNaverRow({ closePrice: '1,000', compareToPreviousClosePrice: '50', fluctuationsRatio: '-4.76', marketStatus: 'OPEN', localTradedAt: '2026-12-04T10:00:00+09:00' }).c, -50);
check('값 없음 → null', parseNaverRow({ fluctuationsRatioRaw: '1', localTradedAt: '2026-12-04T10:00:00+09:00' }), null);
check('모르는 줄은 건너뜀', Object.keys(parseNaver({ datas: [{ itemCode: 'XXX' }, null] }, r => NAVER_KR[r.itemCode])), []);

console.log('업비트 · Yahoo 파서');
check('업비트 KRW-BTC', parseUpbit(UPBIT), { btc_krw: { p: 72330000, c: -7235000, cp: -9.093194, t: new Date(1796298110609).toISOString(), src: 'upbit' } });
check('업비트 빈 응답', parseUpbit({ error: 1 }), {});
const now1 = Date.parse('2026-12-03T11:42:36Z');
const cl = parseYahoo(Y_CL, now1, { delayMin: 10 });
check('WTI: 원천 시각 = regularMarketTime · 등락률 계산 · delayMin', [cl.p, cl.c, cl.cp, cl.t, cl.delayMin, cl.closed], [85.31, -1.68, -1.931256, '2026-12-03T11:32:33.000Z', 10, undefined]);
check('WTI: 등락의 근거(기준가 · 기준일)를 함께 싣는다', [Math.round((cl.b + cl.c - cl.p) * 1e6), /^\d{4}-\d{2}-\d{2}$/.test(cl.bd)], [0, true]);
const fut = last => ({ chart: { result: [{ meta: { ...Y_CL.chart.result[0].meta, gmtoffset: -18000 }, timestamp: [1796187600, 1796274000], indicators: { quote: [{ close: [86.99, last] }] } }] } });
const futOk = parseYahoo(fut(85.31), now1, { sym: 'CL=F' }), futOff = parseYahoo(fut(83.1), now1, { sym: 'CL=F' });
check('선물: 지금 값이 일봉과 같으면 근거를 싣고, 다른 월물처럼 어긋나면 빼기', [futOk.b, futOk.bd, futOff.b, futOff.p], [86.99, '2026-12-02', undefined, 85.31]);
const ks = parseYahoo(Y_KS11, now1);
check('^KS11 20:05 체결 → 정규장 끝 06:30Z + closed', [ks.t, ks.closed], ['2026-12-03T06:30:00.000Z', true]);
const tnx = parseYahoo(Y_TNX, now1, { rate: true });
check('미 10년: 등락률 없음 · 변화 %p', [tnx.cp, tnx.c, tnx.closed], [null, 0.022, true]);
check('거래소 표식 틀림 → null', parseYahoo(Y_CL, now1, { exchange: 'KSC' }), null);
check('meta 없음 → null', parseYahoo({ chart: { result: null } }, now1), null);
check('체결 시각 없음 → null(받은 시각으로 찍지 않는다)', parseYahoo(yahoo({ regularMarketPrice: 1 }), now1), null);

console.log('CNBC — 원자재 월물 어긋남');
{
  const at = Date.parse('2026-12-23T13:20:00Z');
  const row = (symbol, last, prev, last_time = '2026-12-23T08:17:48.000-0500') => ({ symbol, last, previous_day_closing: prev, last_time, settlePrice: prev, settleDate: '2026-12-22' });
  const c = parseCnbc({ FormattedQuoteResult: { FormattedQuote: [row('@NG.1', '3.541', '3.579'), row('@HG.1', '5.45', '5.454'), row('@CL.1', '81.90', '84.34'),
    row('@GC.1', 'NaN', '3,607.3'), row('@SI.1', '41.4', '41.3', '2026-12-22')] } }, at);
  check('쓸 수 있는 줄만', Object.keys(c), ['natgas', 'copper', 'wti']);
  check('값 · 시각', [c.natgas.p, c.natgas.cp, c.natgas.t], [3.541, -1.061749, '2026-12-23T13:17:48.000Z']);
  check('빈 응답', parseCnbc(null, at), {});
  const only = (...rows) => parseCnbcOnly({ FormattedQuoteResult: { FormattedQuote: rows } }, at);
  const o = only(row('@PL.1', '1,390.10', '1,383.30'), row('@CL.1', '81.90', '84.34'), { ...row('@PA.1', '932', '929.6'), settlePrice: '900' },
    { symbol: 'GB10Y-GB', last: '5.0325%', previous_day_closing: '5.036%', last_time: '2026-12-23T12:01:23.000+0000' },
    { symbol: 'DE10Y-DE', last: '9.2%', previous_day_closing: '3.2%', last_time: '2026-12-23T12:01:23.000+0000' },
    { symbol: 'JP10Y-JP', last: '2.7%', previous_day_closing: '2.7%', last_time: '2026-12-10T12:01:23.000+0900' });
  check('CNBC 단독 칸 — 정산가 다른 줄 · 크게 튄 금리 · 옛 시각은 버림', Object.keys(o), ['platinum', 'm10y_uk']);
  check('백금', [o.platinum.p, o.platinum.c, o.platinum.delayMin], [1390.1, 6.8, 10]);
  check('영국 10년 — 변화 %p 만', [o.m10y_uk.p, o.m10y_uk.c, o.m10y_uk.cp, o.m10y_uk.t], [5.0325, -0.0035, null, '2026-12-23T12:01:23.000Z']);
  const y = { natgas: { p: 3.169, cp: -11.46, b: 3.579, bd: '2026-12-22', src: 'yahoo', delayMin: 10 }, copper: { p: 5.449, cp: 1.12, b: 5.3885, bd: '2026-12-22', src: 'yahoo' },
    wti: { p: 81.92, cp: -2.87, b: 84.34, bd: '2026-12-22', src: 'yahoo' }, brent: { p: 88.96, cp: -5.26, b: 93.9, src: 'yahoo' } };
  const f = fixRoll(y, c);
  check('천연가스 — 전일 종가 같고 지금 값이 다음 월물', [f.natgas.p, f.natgas.src, f.natgas.bd, f.natgas.delayMin], [3.541, 'cnbc', '2026-12-22', 10]);
  check('구리 — 지금 값 같고 전일 종가가 앞 월물', [f.copper.b, f.copper.src], [5.454, 'cnbc']);
  check('기준일이 다르면 견주지 않음', fixRoll({ copper: { ...y.copper, bd: '2026-12-23' } }, c).copper.src, 'yahoo');
  check('비슷하면 Yahoo, CNBC 에 없으면 그대로', [f.wti, f.brent], [y.wti, y.brent]);
}

console.log('갱신 간격');
const T = Date.parse('2026-12-04T02:00:00Z');
check('2분 안 시청자 → 15초', liveNextDelay(T, T - 60_000, 1000, false), LIVE_FAST_MS);
check('시청자 + 오늘 DO 요청 5만 넘음 → 30초', liveNextDelay(T, T - 1000, 50_001, true), LIVE_FAST_SLOW_MS);
check('시청자 없음 + 장 창 → 60초', liveNextDelay(T, T - 3 * 60_000, 0, true), LIVE_OPEN_MS);
check('시청자 없음 + 평일 장 밖 → 2분', liveNextDelay(T, 0, 0, false), LIVE_WEEKDAY_MS);
check('시청자 없음 + 주말 → 5분', liveNextDelay(Date.parse('2026-12-05T03:00:00Z'), 0, 0, false), LIVE_IDLE_MS);
check('아시아 창: 평일 KST 09:00 · 17:30 참, 17:31 · 토요일 거짓', ['2026-12-03T00:00Z', '2026-12-03T08:30Z', '2026-12-03T08:31Z', '2026-12-05T03:00Z'].map(x => asiaWindow(new Date(x))), [true, true, false, false]);
const N225 = (o = {}) => ({ reutersCode: '.N225', closePrice: '60,721.70', compareToPreviousClosePrice: '-291.90', fluctuationsRatio: '-0.48', localTradedAt: '2026-12-23T10:23:26+09:00', marketStatus: 'OPEN', stockExchangeType: { delayTime: 15, endTime: '1530' }, ...o });
check('닛케이 = 네이버 공식 전일 대비 · 15분 지연 표시', parseNaverRow(N225()), { p: 60721.7, c: -291.9, cp: -0.48, t: '2026-12-23T01:23:26.000Z', src: 'naver', delayMin: 15 });
check('개장 전 0% 줄(어제 종가 + 오늘 시각)은 버린다', parseNaverRow(N225({ marketStatus: 'PREOPEN', fluctuationsRatio: '0.00', compareToPreviousClosePrice: '0.00' })), null);
const hub0 = new LiveHub({ storage: {} }, {});
check('장 창(worker.js): 목 11:00 KST = 국내', hub0.windows(new Date('2026-12-03T02:00:00Z')), { kr: true, us: false });
check('장 창: 목 23:40 KST = 미국', hub0.windows(new Date('2026-12-03T14:40:00Z')), { kr: false, us: true });
check('장 창: 12/25 휴장 국내 창 닫힘', hub0.windows(new Date('2026-12-25T02:00:00Z')), { kr: false, us: false });
check('장 창: 토요일 닫힘', hub0.windows(new Date('2026-12-05T02:00:00Z')), { kr: false, us: false });

console.log('마감 확정 값 합치기 — 같은 날이면 시각이 앞서도 장중 값을 덮는다');
{
  const hm = new LiveHub({ storage: {} }, {});
  const FUT = { itemCode: 'FUT', stockExchangeType: KS, closePriceRaw: '771.80', compareToPreviousClosePriceRaw: '-47.30', fluctuationsRatioRaw: '-5.77' };
  const open = parseNaverRow({ ...FUT, closePriceRaw: '770.10', fluctuationsRatioRaw: '-5.98', marketStatus: 'OPEN', localTradedAt: '2026-12-11T15:34:30+09:00' });
  const close = parseNaverRow({ ...FUT, marketStatus: 'CLOSE', localTradedAt: '2026-12-11T15:34:59+09:00' });
  check('견본: 장중 15:34:30 · 마감 값은 15:30 으로 내림', [open.t, open.closed, close.t, close.closed], ['2026-12-11T06:34:30.000Z', undefined, '2026-12-11T06:30:00.000Z', true]);
  hm._merge({ kospi200f: open }, Date.parse('2026-12-11T06:34:40Z'));
  check('OPEN 먼저 → CLOSE: 마감 값이 이긴다', [hm._merge({ kospi200f: close }, Date.parse('2026-12-11T06:35:10Z')), hm.items.kospi200f.p, hm.items.kospi200f.closed], [1, 771.8, true]);
  check('마감 뒤 늦게 온 장중 값(더 이른 시각)은 덮지 못함', [hm._merge({ kospi200f: parseNaverRow({ ...FUT, closePriceRaw: '769', marketStatus: 'OPEN', localTradedAt: '2026-12-11T15:29:00+09:00' }) }, 0), hm.items.kospi200f.p], [0, 771.8]);
  const old = parseNaverRow({ ...FUT, closePriceRaw: '819.10', fluctuationsRatioRaw: '1.10', marketStatus: 'CLOSE', localTradedAt: '2026-12-10T15:34:59+09:00' });
  check('이미 마감 값이 있으면 옛날 마감 값은 덮지 못함', [hm._merge({ kospi200f: old }, 0), hm.items.kospi200f.p], [0, 771.8]);
  hm._merge({ kospi200f: parseNaverRow({ ...FUT, closePriceRaw: '775', fluctuationsRatioRaw: '0.42', marketStatus: 'OPEN', localTradedAt: '2026-12-14T09:01:00+09:00' }) }, 0);
  check('다음 날 장중 값을 전날 마감 값이 덮지 못함', [hm._merge({ kospi200f: close }, 0), hm.items.kospi200f.p], [0, 775]);
}

console.log('코드 거르기');
check('중복 · 틀린 꼴 빼고 정렬 · 대문자', liveCodes('005930, 000660,005930,abc,12345,0001a0,AAPL'), ['0001A0', '000660', '005930']);
check('61개 → 60개', liveCodes(Array.from({ length: 61 }, (_, i) => String(100000 + i)).join(',')).length, 60);
check('없음 → []', liveCodes(null), []);

// ── DO: 가짜 storage · 가짜 fetch · 가짜 시계 ─────────────
let clock = Date.parse('2026-12-04T02:00:07Z');   // 금 11:00:07 KST — 국내 장중
Date.now = () => clock;
function fakeState(data = new Map()) {
  const st = { data, puts: 0, gets: 0, alarm: null, setAlarms: [], ready: null };
  st.storage = {
    get: async k => { st.gets++; return data.has(k) ? structuredClone(data.get(k)) : undefined; },
    put: async (k, v) => { st.puts++; data.set(k, structuredClone(v)); },
    getAlarm: async () => st.alarm,
    setAlarm: async t => { st.alarm = t; st.setAlarms.push(t); },
  };
  st.blockConcurrencyWhile = fn => { st.ready = fn(); return st.ready; };
  return st;
}
const calls = [];
const posted = [];   // [주소, 본문] — dispatch 확인용
let route = {};   // 주소 앞부분 → 응답 본문 | 숫자(상태) | 함수
globalThis.fetch = async (u, init) => {
  const url = String(u);
  calls.push(url);
  if (init && init.body) posted.push([url, String(init.body)]);
  const key = Object.keys(route).find(k => url.startsWith(k));
  let v = key ? route[key] : 404;
  if (typeof v === 'function') v = v(url);
  if (typeof v === 'number') return new Response(v === 204 ? null : '{}', { status: v });
  return new Response(JSON.stringify(v), { status: 200 });
};
const Y = 'https://query1.finance.yahoo.com/v8/finance/chart/';
const yq = (sym, price, prev, t, extra = {}) => yahoo({ regularMarketPrice: price, chartPreviousClose: prev, regularMarketTime: t, exchangeName: 'X', currentTradingPeriod: { regular: { start: DAY, end: DAY + 3 * 86400 } }, ...extra });
const tsec = Math.floor(clock / 1000) - 5;
const baseRoute = () => ({
  'https://polling.finance.naver.com/api/realtime/domestic/index/': NAVER_KR_OPEN,
  'https://polling.finance.naver.com/api/realtime/worldstock/index/': NAVER_US_CLOSED,
  'https://polling.finance.naver.com/api/realtime/domestic/stock/': url => ({ datas: url.split('/stock/')[1].split(',').filter(c => c !== '999990')
    .map(c => stockRow(c, 70000, 1.2, '2026-12-04T11:00:05+09:00', 'OPEN', c === '247540' ? 'KQ' : 'KS')) }),
  'https://api.upbit.com/': UPBIT,
  [Y + encodeURIComponent('KRW=X')]: yq('KRW=X', 1322.48, 1326.3, tsec),
  [Y + encodeURIComponent('CL=F')]: yq('CL=F', 85.31, 86.99, tsec - 600),
  [Y + encodeURIComponent('GC=F')]: yq('GC=F', 3760.8, 3679.5, tsec - 600),
  [Y + encodeURIComponent('^VIX')]: yq('^VIX', 20.3, 18.38, tsec - 900),
  [Y + encodeURIComponent('DX-Y.NYB')]: yq('DX', 104.842, 104.836, tsec - 600),
  [Y + encodeURIComponent('^TNX')]: yq('TNX', 5.076, 5.054, tsec - 3600),
  [Y + encodeURIComponent('BTC-USD')]: yq('BTC', 52798.01, 58868.29, tsec),
});
route = baseRoute();
const req = (k, inm) => new Request('https://live/live' + (k ? '?k=' + k : ''), { headers: inm ? { 'If-None-Match': inm } : {} });

console.log('DO — 첫 요청 · alarm · 304');
let st = fakeState();
let hub = new LiveHub(st, {});
await st.ready;
let r = await hub.fetch(req('005930,000660'));
let j = await r.json();
check('첫 응답 200 · 값 없음 · stale', [r.status, Object.keys(j.items).length, j.stale, j.at], [200, 0, true, null]);
check('처음이라 곧바로 갱신(alarm ≈ 지금 + 0.2초)', st.alarm - clock, 200);
check('storage 를 매 요청 부르지 않는다(getAlarm 은 메모리)', (await hub.fetch(req('005930,000660')), st.setAlarms.length), 1);
calls.length = 0;
await hub.alarm();
check('한 번 갱신 하위 요청 ≤ 20(국내 · 미국 · 아시아 지수 3 + 종목 1 + 업비트 1 + Yahoo 11 + CNBC 1)', calls.length, 17);
check('다음 alarm = 15초(시청자 있음)', st.alarm - clock, LIVE_FAST_MS);
r = await hub.fetch(req('005930,000660'));
j = await r.json();
const etag = r.headers.get('ETag');
check('갱신 뒤 stale 아님 · at = 갱신 시각', [j.stale, j.at], [false, new Date(clock).toISOString()]);
check('시장 칸 + 물은 코드', Object.keys(j.items).sort(), ['000660', '005930', 'btc', 'btc_krw', 'dji', 'dxy_idx', 'gold', 'kosdaq', 'kospi', 'nasdaq', 'sox', 'sp500', 'us10y', 'usdkrw', 'vix', 'wti']);
check('코스피 = 네이버 장중 값 · 원천 시각', [j.items.kospi.p, j.items.kospi.t, j.items.kospi.src, j.items.kospi.closed], [5501.1, '2026-12-04T02:00:07.000Z', 'naver', undefined]);
check('WTI = Yahoo · 원천 시각(10분 전) · delayMin', [j.items.wti.t, j.items.wti.delayMin], [new Date((tsec - 600) * 1000).toISOString(), 10]);
check('BTC 는 달러(앱 칸과 같은 단위) · 원화는 btc_krw', [j.items.btc.p, j.items.btc_krw.p], [52798.01, 72330000]);
check('ETag 있음', typeof etag === 'string' && etag.length > 2, true);
r = await hub.fetch(req('005930,000660', etag));
check('같은 ETag → 304 · 본문 없음', [r.status, await r.text()], [304, '']);
r = await hub.fetch(req('005930', etag));
check('코드 묶음이 다르면 ETag 도 다르다 → 200', r.status, 200);

console.log('DO — 다른 사람이 물은 코드는 안 싣는다 · 헬스에 코드 없음');
r = await hub.fetch(req('035720'));
clock += 6_000;
await hub.alarm();
j = await (await hub.fetch(req('035720'))).json();
check('035720 만 · 005930 은 없음', ['035720', '005930', '000660'].map(c => c in j.items), [true, false, false]);
const health = await (await hub.fetch(new Request('https://live/health'))).json();
check('헬스: 코드 글자 없음', /0059|0006|0357/.test(JSON.stringify(health)), false);
check('헬스: 셈 · 원천', [health.sources.naverKr.mode, health.cadenceSec, typeof health.counts.fetches], ['naver', 15, 'number']);
check('헬스: 종목 수 · 하위 요청 수는 내보내지 않는다', ['codes' in health, 'subrequests' in health.counts], [false, false]);
{
  // 요청 수가 같으면 누가 무엇을 보든 헬스는 글자까지 같다
  const many = ['005930', ...Array.from({ length: 29 }, (_, i) => String(300010 + i * 10))].join(',');
  const run = async (first, many) => {
    const s = fakeState(), h = new LiveHub(s, {}); await s.ready;
    const ask = (k, who) => h.fetch(new Request('https://live/live?k=' + k, { headers: { 'X-Live-Who': who, 'X-Live-Net': 'net-' + who } }));
    const out = [], look = async () => out.push(await (await h.fetch(new Request('https://live/health'))).text());
    const t0 = clock;
    await ask(first, 'A');
    clock += 20_000; await h.alarm();
    await ask(many, 'B'); await look();
    for (let i = 0; i < 4; i++) { clock += 20_000; await h.alarm(); await look(); }
    clock = t0;
    return out;
  };
  for (const [t, ask] of [['30개', many], ['하나만', '005930']]) {
    const same = await run('005930', ask), other = await run('000660', ask);
    check(`헬스: 누가 무엇을 보든 같다(${t} 묻고 바로 · 갱신 4번)`, same.map((x, i) => x === other[i]), [true, true, true, true, true]);
  }
}

console.log('DO — 사람마다 따로(보안 검토): 남이 묻던 코드라도 내가 물은 뒤 받아 온 값만 · 남의 코드를 밀어내지 않음');
{
  const s3 = fakeState(); const h3 = new LiveHub(s3, {}); await s3.ready;
  const rw = (k, who) => new Request('https://live/live?k=' + k, { headers: { 'X-Live-Who': who, 'X-Live-Net': 'net-' + who } });
  await h3.fetch(rw('005930', 'A'));
  clock += 20_000; await h3.alarm();
  clock += 1_000;
  const ja = await (await h3.fetch(rw('005930', 'A'))).json();
  let jb = await (await h3.fetch(rw('005930', 'B'))).json();
  check('A 는 값 · B 는 처음 물은 응답에 값 없음(남의 관심 종목이 드러나지 않음)', ['005930' in ja.items, '005930' in jb.items], [true, false]);
  check('B 가 처음 물으면 다음 갱신 15초 안(새 코드와 같은 대우)', s3.alarm - clock <= LIVE_FAST_MS, true);
  clock += 20_000; await h3.alarm();
  clock += 1_000;
  jb = await (await h3.fetch(rw('005930', 'B'))).json();
  check('갱신 뒤엔 B 도 값', '005930' in jb.items, true);
  const batch = (start) => Array.from({ length: 60 }, (_, i) => String(start + i)).join(',');
  await h3.fetch(rw(batch(100000), 'C'));
  await h3.fetch(rw(batch(200000), 'C'));
  check('한 사람 상한 60 — 넘는 새 코드는 무시', h3.callers.get([...h3.callers.keys()].find(k => h3.callers.get(k).has('100000'))).size, 60);
  await h3.fetch(rw(batch(300000), 'D'));
  await h3.fetch(rw(batch(400000), 'E'));
  await h3.fetch(rw(batch(300000), 'D'));
  await h3.fetch(rw(batch(400000), 'E'));
  check('모두 나누는 상한 없음: 각자 60 까지 받고 남(A · C)의 코드는 그대로', [h3.codes.has('005930'), h3.codes.has('100059'), h3.codes.has('400059')], [true, true, true]);
  calls.length = 0;
  clock += 20_000; await h3.alarm();
  const stockCalls = calls.filter(u => u.includes('/domestic/stock/')).length;
  check('한 번 갱신의 종목 네이버 요청은 4묶음까지(코드 181개여도)', stockCalls <= 4, true);
  calls.length = 0;
  clock += 20_000; await h3.alarm();
  const got = [...h3.codes.keys()].filter(c => (h3.fetched.get(c) || 0) > 0).length;
  check('오래 못 받은 코드부터 돌아가며 받는다(두 번째 갱신 뒤 181개 모두 한 번 이상)', got, h3.codes.size);
  // 차례: 아직 안 물어본 코드는 「물은 시각」 순 — 남이 먼저 묻던 코드(005930)도 처음 보는 코드(999990)도 같은 줄에 선다
  clock += 1_000;
  await h3.fetch(rw('999990', 'G'));          // 원천이 답하지 않는 코드(경로가 999990 을 빼고 답함)
  clock += 1_000;
  await h3.fetch(rw('005930', 'H'));          // A · B 가 이미 묻던 코드
  const order = h3._stockOrder([...h3.codes.keys()]);
  check('안 물어본 코드는 물은 시각 순으로 맨 앞(남이 묻던 코드라고 뒤로 밀리지 않음)', order.slice(0, 2), ['999990', '005930']);
  clock += 20_000; await h3.alarm();
  check('답 안 하는 코드도 물어본 때가 찍혀 맨 앞을 비킨다', h3._stockOrder([...h3.codes.keys()])[0] !== '999990', true);
}

check('지문: IPv6 /64 · IPv4 그대로 / 망: IPv6 /48 · IPv4 /24', [liveWho('2001:db8:aa:bb:1:2:3:4'), liveWho('2001:db8::1'), liveWho('1.2.3.4'), liveNet('2001:db8:aa:bb::9'), liveNet('1.2.3.4')],
  ['2001:0db8:00aa:00bb::/64', '2001:0db8:0000:0000::/64', '1.2.3.4', '2001:0db8:00aa::/48', '1.2.3.0/24']);
{
  // 한 망은 자리 4개까지 · 자리가 다 차도 보고 있는(2분 안에 온) 사람은 밀려나지 않는다
  const h5 = new LiveHub(fakeState(), {});
  const rq = (k, who, net) => new Request('https://live/live?k=' + k, { headers: { 'X-Live-Who': who, 'X-Live-Net': net } });
  for (let i = 0; i < 6; i++) await h5.fetch(rq('005930', 'n' + i, 'oneNet'));
  check('한 망에서 주소를 바꿔도 자리 4개까지', h5.callers.size, 4);
  for (let i = 0; i < 996; i++) await h5.fetch(rq('005930', 'w' + i, 'net' + i));
  await h5.fetch(rq('000660', 'late', 'lateNet'));
  check('자리 1000 이 차고 모두 방금 옴 → 새 사람은 코드 없이(기존 자리 그대로)', [h5.callers.size, h5.codes.has('000660')], [1000, false]);
  clock += 3 * 60_000;
  for (let i = 1; i < 996; i++) await h5.fetch(rq('005930', 'w' + i, 'net' + i));
  for (let i = 0; i < 4; i++) await h5.fetch(rq('005930', 'n' + i, 'oneNet'));
  await h5.fetch(rq('000660', 'late', 'lateNet'));
  check('2분 넘게 안 온 사람(w0)만 비우고 새 사람을 받음', [h5.callers.size, h5.codes.has('000660')], [1000, true]);
}

console.log('DO — 저장: 1분에 한 번 이하 · 시장 칸만');
check('alarm 두 번(6초 사이) → 저장 한 번', st.puts, 1);
const saved = st.data.get('live');
check('저장본에 종목 코드 없음', Object.keys(saved.items).some(k => /^\d/.test(k)), false);
clock += 61_000;
await hub.alarm();
check('1분 지나면 다시 저장', st.puts, 2);

console.log('DO — 다시 깨어날 때 복원');
const st2 = fakeState(st.data);
const hub2 = new LiveHub(st2, {});
await st2.ready;
check('시장 칸 복원 · 코드 없음', [hub2.items.kospi && hub2.items.kospi.p, Object.keys(hub2.items).some(k => /^\d/.test(k)), hub2.codes.size], [5501.1, false, 0]);
check('그날 셈 복원', hub2.stats.alarms >= 2, true);

console.log('DO — 네이버 3번 실패 → Yahoo, 5분 뒤 다시 네이버');
st = fakeState();
hub = new LiveHub(st, {});
await st.ready;
route = { ...baseRoute(), 'https://polling.finance.naver.com/api/realtime/domestic/index/': 500,
  [Y + encodeURIComponent('^KS11')]: yq('KS11', 5490, 5518.27, tsec), [Y + encodeURIComponent('^KQ11')]: yq('KQ11', 758, 756.13, tsec) };
await hub.fetch(req(''));
for (let i = 0; i < 2; i++) { clock += 15_000; await hub.alarm(); }
check('두 번 실패: 아직 네이버 · 폴백 안 함', [hub.src.naverKr.fails, hub.src.naverKr.mode, hub.items.kospi], [2, undefined, undefined]);
clock += 15_000; calls.length = 0;
await hub.alarm();
check('세 번째 실패 → yahoo · 코스피 = ^KS11', [hub.src.naverKr.mode, hub.items.kospi && hub.items.kospi.src, calls.some(u => u.includes(encodeURIComponent('^KS11')))], ['yahoo', 'yahoo', true]);
clock += 15_000; calls.length = 0;
await hub.alarm();
check('5분 안: 네이버 국내 지수를 다시 부르지 않는다', calls.some(u => u.includes('/domestic/index/')), false);
route['https://polling.finance.naver.com/api/realtime/domestic/index/'] = NAVER_KR_OPEN;
clock += 5 * 60_000; calls.length = 0;
await hub.alarm();
check('5분 뒤 네이버 다시 → 되면 naver 로', [calls.some(u => u.includes('/domestic/index/')), hub.src.naverKr.mode, hub.src.naverKr.fails], [true, 'naver', 0]);
check('폴백 값보다 앞선 원천 시각은 덮지 않는다(네이버 11:00:07 < Yahoo 값 시각이면 Yahoo 그대로)',
  hub.items.kospi.src, Date.parse(NAVER_KR_OPEN.datas[0].localTradedAt) >= Date.parse(new Date(tsec * 1000).toISOString()) ? 'naver' : 'yahoo');

console.log('DO — 종목 폴백 · 하위 요청 상한');
st = fakeState();
hub = new LiveHub(st, {});
await st.ready;
route = { ...baseRoute(), 'https://polling.finance.naver.com/api/realtime/domestic/stock/': 503 };
const many = Array.from({ length: 60 }, (_, i) => String(100000 + i));
await hub.fetch(req(many.join(',')));
hub.src.naverStock = { fails: 2 };
calls.length = 0;
await hub.alarm();
check('종목 네이버 3번째 실패 → Yahoo 폴백, 한 번 갱신 하위 요청 ≤ 45', [hub.src.naverStock.mode, calls.length <= 45], ['yahoo', true]);
check('없는 코드만 물어도(빈 목록) 네이버 실패로 세지 않는다', await (async () => {
  const s = fakeState(); const h = new LiveHub(s, {}); await s.ready;
  route = baseRoute();
  await h.fetch(req('999990')); await h.alarm();
  return [h.src.naverStock.fails, h.src.naverStock.mode];
})(), [0, 'naver']);

console.log('DO — 고리가 끊기지 않는다 · 장 밖 간격');
st = fakeState();
hub = new LiveHub(st, {});
await st.ready;
route = {};   // 전부 404
await hub.fetch(req(''));
await hub.alarm();
check('원천 전부 실패해도 다음 alarm 이 걸린다', st.alarm > clock, true);
check('원천 전부 실패 → 오류 셈', hub.stats.err >= 4, true);
clock += 3 * 60_000;   // 시청자 2분 넘음, 금 11:04 KST = 국내 장 창
await hub.alarm();
check('시청자 없음 + 장 창 → 60초', st.alarm - clock, LIVE_OPEN_MS);
clock = Date.parse('2026-12-05T03:00:00Z');   // 토요일
await hub.alarm();
check('시청자 없음 + 장 밖 → 5분', st.alarm - clock, LIVE_IDLE_MS);
hub.lastSeen = clock; hub.stats.req = 50_001;
await hub.alarm();
check('오늘 DO 요청 5만 넘음 → 15초 대신 30초', st.alarm - clock, LIVE_FAST_SLOW_MS);
clock = Date.parse('2026-12-04T02:00:07Z');

console.log('Worker 경로');
const seen = [];
const stubEnv = (resp) => ({
  PROXY_LIMITER: { limit: async () => ({ success: true }) },
  LIVE: { idFromName: n => 'id:' + n, get: id => ({ fetch: async (u, init) => { seen.push([id, String(u), init && init.headers]); return resp(); } }) },
});
const wcall = (path, env, headers = {}) => worker.fetch(new Request('https://w.test' + path, { headers: { Origin: 'https://ecom-terminal.pages.dev', ...headers } }), env, { waitUntil() {} });
let wr = await wcall('/live?k=005930,bad,005930', stubEnv(() => new Response('{"items":{}}', { status: 200, headers: { ETag: '"e1-0"' } })));
check('DO 로 넘긴 주소: 깨끗한 코드만', seen[0][1], 'https://live/live?k=005930');
check('DO 이름 main', seen[0][0], 'id:main');
check('CORS * · ETag 노출 · no-store · ETag', [wr.status, wr.headers.get('Access-Control-Allow-Origin'), wr.headers.get('Access-Control-Expose-Headers'), wr.headers.get('Cache-Control'), wr.headers.get('ETag'), wr.headers.get('X-Content-Type-Options')],
  [200, '*', 'ETag', 'no-store', '"e1-0"', 'nosniff']);
wr = await wcall('/live', stubEnv(() => new Response(null, { status: 304, headers: { ETag: '"e1-0"' } })), { 'If-None-Match': '"e1-0"' });
check('If-None-Match 를 DO 로 넘김 · 접속 주소 지문 재료', seen[1][2], { 'X-Live-Who': '', 'X-Live-Net': '', 'If-None-Match': '"e1-0"' });
check('304 에도 CORS · ETag', [wr.status, wr.headers.get('Access-Control-Allow-Origin'), wr.headers.get('ETag')], [304, '*', '"e1-0"']);
wr = await wcall('/live/health?k=005930', stubEnv(() => new Response('{}', { status: 200 })));
check('헬스는 코드를 넘기지 않는다', seen[2][1], 'https://live/health');
wr = await wcall('/live', { PROXY_LIMITER: { limit: async () => ({ success: true }) } });
check('바인딩 없음 → 503 + CORS', [wr.status, wr.headers.get('Access-Control-Allow-Origin'), (await wr.json()).error], [503, '*', 'live_unavailable']);
wr = await wcall('/live', stubEnv(() => { throw new Error('boom'); }));
check('DO 실패 → 503', wr.status, 503);
wr = await wcall('/live', { ...stubEnv(() => new Response('{}')), PROXY_LIMITER: { limit: async () => ({ success: false }) } });
check('PROXY_LIMITER 초과 → 429', wr.status, 429);
wr = await worker.fetch(new Request('https://w.test/live', { method: 'OPTIONS', headers: { Origin: 'https://ecom-terminal.pages.dev', 'Access-Control-Request-Headers': 'if-none-match' } }), {}, { waitUntil() {} });
check('미리 묻기(OPTIONS) → 204 · 머리 * 허용(If-None-Match)', [wr.status, wr.headers.get('Access-Control-Allow-Headers'), wr.headers.get('Access-Control-Allow-Origin')], [204, '*', '*']);
seen.length = 0;
await wcall('/live?peek=1&k=005930', stubEnv(() => new Response('{}', { status: 200 })));
check('peek 은 코드 없이 peek 만 넘김', seen[0][1], 'https://live/live?peek=1');

console.log('즉시 깨움 — 넘은 단계 · 비트코인 단계(순수 함수)');
const AT = Date.parse('2026-12-04T02:00:00Z');
const itm = (cp, t = AT, extra = {}) => ({ p: 1, c: 0, cp, t: new Date(t).toISOString(), src: 'naver', ...extra });
check('코스피 −3.4% → 3% 하락 · 거래일 KST', liveCrossings({ kospi: itm(-3.4) }, LIVE_WAKE_TIERS, AT + 5000), ['kospi:3:down:2026-12-04']);
check('S&P 500 +3.1% → 2 · 3% 상승 · 거래일 UTC', liveCrossings({ sp500: itm(3.1, Date.parse('2026-12-04T15:00:00Z')) }, LIVE_WAKE_TIERS, Date.parse('2026-12-04T15:00:30Z')),
  ['sp500:2:up:2026-12-04', 'sp500:3:up:2026-12-04']);
check('미국 장중 KST 자정을 넘어도 거래일은 그대로(UTC)', liveCrossings({ nasdaq: itm(-2.2, Date.parse('2026-12-04T15:30:00Z')) }, LIVE_WAKE_TIERS, Date.parse('2026-12-04T15:30:00Z')),
  ['nasdaq:2:down:2026-12-04']);
check('국내는 KST 날짜(UTC 15:10 = 다음 날 00:10 KST)', liveCrossings({ kospi: itm(3, Date.parse('2026-12-03T15:10:00Z')) }, LIVE_WAKE_TIERS, Date.parse('2026-12-03T15:10:00Z')),
  ['kospi:3:up:2026-12-04']);
check('닫힌 칸 · 15분 넘은 칸 · 등락률 없음 · 단계 아래 · 표 밖(다우) → 없음',
  liveCrossings({ kospi: itm(-3.4, AT, { closed: true }), kosdaq: itm(-6, AT - 16 * 60_000), sp500: itm(null), nasdaq: itm(1.9), dji: itm(-9) }, LIVE_WAKE_TIERS, AT), []);
check('비트코인은 넘겨 준 그날 단계로', liveCrossings({ btc: itm(-10.3) }, { btc: [4.08] }, AT), ['btc:4.08:down:2026-12-04']);
const BTC_N = 300, BTC_DAY0 = Date.parse('2026-12-04T00:00:00Z') / 1000;
const btcY = { chart: { result: [{
  timestamp: Array.from({ length: BTC_N + 1 }, (_, i) => BTC_DAY0 - (BTC_N - i) * 86400),        // 끝 = 오늘 봉
  indicators: { quote: [{ close: Array.from({ length: BTC_N + 1 }, (_, i) => (i < BTC_N ? Math.round(100 * (1 + 0.03 * Math.sin(i)) * 1e4) / 1e4 : 1e9)) }] },
}] } };
// 기대값 4.08 = python: vol.clamp_threshold(vol.sigma([round(100*(1+0.03*sin(i)),4) for i in range(300)], exclude_last=False), 2.0, 0.5, 8.0)
check('비트코인 단계 = 파이썬 volatility.sigma 와 같은 식(2σ → 4.08) · 오늘 봉(1e9)은 뺌', btcWakeLevel(btcY, AT), 4.08);
const btcShort = { chart: { result: [{ timestamp: btcY.chart.result[0].timestamp.slice(-50), indicators: { quote: [{ close: btcY.chart.result[0].indicators.quote[0].close.slice(-50) }] } }] } };
check('표본 60 미만 · 빈 응답 → null', [btcWakeLevel(btcShort, AT), btcWakeLevel({}, AT)], [null, null]);

console.log('즉시 깨움 — DO(worker.js 하위 클래스 = 매분 cron 과 같은 dispatch 길)');
{
  const GH = 'https://api.github.com/repos/0101-commits/economic-site/';
  const KRX = 'https://polling.finance.naver.com/api/realtime/domestic/index/';
  const krRows = (kospi, kosdaq = 0.51) => ({ datas: [
    { ...NAVER_KR_OPEN.datas[0], fluctuationsRatioRaw: String(kospi), compareToPreviousClosePriceRaw: String(kospi * 50), localTradedAt: new Date(clock - 3000).toISOString() },
    { ...NAVER_KR_OPEN.datas[1], fluctuationsRatioRaw: String(kosdaq), compareToPreviousClosePriceRaw: String(kosdaq * 7), localTradedAt: new Date(clock - 3000).toISOString() },
  ] });
  const wakeRoute = (extra = {}) => ({ [Y + 'BTC-USD?range=1y']: btcY, ...baseRoute(), [KRX]: () => krRows(-3.4),
    [GH + 'actions/']: { total_count: 0, workflow_runs: [] }, [GH + 'dispatches']: 204, ...extra });
  const disp = () => posted.filter(([u]) => u === GH + 'dispatches');
  const health = async h => (await (await h.fetch(new Request('https://live/health'))).json());
  const ENV = { GH_DISPATCH_TOKEN: 'tok-SECRET-123' };
  clock = Date.parse('2026-12-04T02:00:10Z');
  route = wakeRoute();

  const s0 = fakeState(); const h0 = new LiveHub(s0, {}); await s0.ready;
  calls.length = 0; posted.length = 0;
  await h0.alarm();
  check('토큰 없음 → GitHub · 1년 일봉 안 부름 · wake 저장 없음(코스피 −3.4% · 비트코인 −10% 인데도)',
    [calls.some(u => u.startsWith(GH) || u.includes('range=1y')), s0.data.has('wake'), (await health(h0)).wake.enabled], [false, false, false]);

  const sw = fakeState(); let hw = new LiveHub(sw, ENV); await sw.ready;
  calls.length = 0; posted.length = 0;
  await hw.alarm();
  check('첫 갱신: dispatch 1건 = 매분 cron 과 같은 event_type · payload', disp().map(([, b]) => JSON.parse(b)), [{ event_type: 'alerts-cron', client_payload: {} }]);
  check('대기 런 조회 2(queued · pending) · 1년 일봉 1', [calls.filter(u => u.startsWith(GH + 'actions/')).length, calls.filter(u => u.includes('range=1y')).length], [2, 1]);
  check('한 dispatch 가 새로 넘은 열쇠 전부를 덮는다(코스피 3% · 비트코인 4.08%) · storage 에 남김',
    Object.keys(sw.data.get('wake').seen).sort(), ['btc:4.08:down:2026-12-04', 'kospi:3:down:2026-12-04']);
  let hh = (await health(hw)).wake;
  check('헬스: 켜짐 · 시도 1 · 결과 sent · 비트코인 단계 · 토큰 글자 없음',
    [hh.enabled, hh.tries, hh.last.res, hh.btcLevelPct, JSON.stringify(hh).includes('SECRET')], [true, 1, 'sent', 4.08, false]);

  clock += 15_000; posted.length = 0; calls.length = 0;
  await hw.alarm();
  check('같은 단계 다시 → dispatch 없음 · 1년 일봉 다시 안 부름', [disp().length, calls.some(u => u.includes('range=1y'))], [0, false]);
  route[KRX] = () => krRows(-5.2);
  clock += 5_000; posted.length = 0;
  await hw.alarm();
  check('새 단계(5%)라도 사이 60초 안 → 미룸(기록 안 함)', [disp().length, (await health(hw)).wake.skipped, 'kospi:5:down:2026-12-04' in hw.wake.seen], [0, 'gap', false]);
  clock += LIVE_WAKE_GAP_MS; posted.length = 0;
  await hw.alarm();
  check('사이가 지나면 그 단계로 깨움', [disp().length, 'kospi:5:down:2026-12-04' in sw.data.get('wake').seen, sw.data.get('wake').n], [1, true, 2]);

  const s2 = fakeState(sw.data); hw = new LiveHub(s2, ENV); await s2.ready;
  clock += LIVE_WAKE_GAP_MS; posted.length = 0; calls.length = 0;
  await hw.alarm();
  check('다시 깨어난 DO(기록 복원) → 같은 단계로 다시 안 깨움 · 그날 단계도 복원', [disp().length, hw.wake.n, calls.some(u => u.includes('range=1y'))], [0, 2, false]);
  route[KRX] = () => krRows(-2.9);
  clock += LIVE_WAKE_GAP_MS; await hw.alarm();
  route[KRX] = () => krRows(-3.1);
  clock += LIVE_WAKE_GAP_MS; posted.length = 0;
  await hw.alarm();
  check('값이 오르내려도(−2.9 → −3.1) 이미 넘은 단계라 조용', disp().length, 0);

  hw.wake.n = LIVE_WAKE_DAY_MAX;
  route[KRX] = () => krRows(-3.1, -3.5);
  clock += LIVE_WAKE_GAP_MS; posted.length = 0;
  await hw.alarm();
  hh = (await health(hw)).wake;
  check('하루 상한(12) → 새 단계(코스닥 3%)라도 미룸', [disp().length, hh.skipped, hh.tries], [0, 'cap', LIVE_WAKE_DAY_MAX]);
  clock = Date.parse('2026-12-04T15:05:00Z');   // 00:05 KST — 셈은 KST 날짜로 다시
  posted.length = 0;
  await hw.alarm();
  check('다음 KST 날 → 셈 0 부터 · 코스닥 새 거래일 열쇠로 깨움', [disp().length, hw.wake.n, 'kosdaq:3:down:2026-12-05' in hw.wake.seen], [1, 1, true]);

  clock = Date.parse('2026-12-04T02:00:10Z');
  route = wakeRoute({ [GH + 'dispatches']: 401 });
  const sf = fakeState(); const hf = new LiveHub(sf, ENV); await sf.ready;
  posted.length = 0;
  await hf.alarm();
  let hf1 = await health(hf);
  check('실패 → 헬스 last.res failed · 다시 시도 대기 2(코스피 · 비트코인)', [disp().length, hf1.wake.last.res, hf1.wake.retrying], [1, 'failed', 2]);
  check('헬스에 토큰 글자 없음', JSON.stringify(hf1).includes('SECRET'), false);
  check('실패 기록도 storage 에(다시 깨어나도 이어 셈)', Object.values(sf.data.get('wake').fails), [1, 1]);
  clock += 15_000; posted.length = 0;
  await hf.alarm();
  check('다음 갱신이 사이 60초 안 → 기다림', disp().length, 0);
  clock += LIVE_WAKE_GAP_MS; posted.length = 0;
  await hf.alarm();
  hf1 = (await health(hf)).wake;
  check('한 번만 다시 → 또 실패 → 포기(대기 0 · 시도 2)', [disp().length, hf1.retrying, hf1.tries, hf1.last.res], [1, 0, 2, 'failed']);
  clock += LIVE_WAKE_GAP_MS; posted.length = 0;
  await hf.alarm();
  check('포기한 단계로는 더 깨우지 않음', disp().length, 0);

  const sg = fakeState(); const hg = new LiveHub(sg, ENV); await sg.ready;
  posted.length = 0;
  await hg.alarm();
  route[GH + 'dispatches'] = 204;
  clock += LIVE_WAKE_GAP_MS; posted.length = 0;
  await hg.alarm();
  check('실패 뒤 다시 시도가 되면 sent · 대기 0', [disp().length, hg.wake.last.res, Object.keys(hg.wake.fails).length], [1, 'sent', 0]);

  route = wakeRoute({ [GH + 'actions/']: () => ({ total_count: 1, workflow_runs: [{ created_at: new Date(clock - 60_000).toISOString() }] }) });
  const sq = fakeState(); const hq = new LiveHub(sq, ENV); await sq.ready;
  posted.length = 0;
  await hq.alarm();
  check('stock-alerts 대기 런 있음 → dispatch 안 함(그 런이 새 값을 읽는다) · 열쇠 끝남',
    [disp().length, hq.wake.last.res, 'kospi:3:down:2026-12-04' in hq.wake.seen], [0, 'queued', true]);

  route = wakeRoute({ [Y + 'BTC-USD?range=1y']: 500 });
  const sy = fakeState(); let hy = new LiveHub(sy, ENV); await sy.ready;
  await hy.alarm();
  const sy2 = fakeState(sy.data); hy = new LiveHub(sy2, ENV); await sy2.ready;
  clock += 5 * 60_000; calls.length = 0;
  await hy.alarm();
  const yTry1 = calls.filter(u => u.includes('range=1y')).length;
  clock += 26 * 60_000; calls.length = 0;
  await hy.alarm();
  check('비트코인 단계 받기 실패 → 다시 깨어나도 30분 안엔 안 부르고(시도 시각 storage), 30분 뒤 한 번',
    [yTry1, calls.filter(u => u.includes('range=1y')).length, hy.wake.btc], [0, 1, null]);

  const sb = fakeState(); const hb = new LiveHub(sb, ENV); await sb.ready;
  hb.items.kospi = { p: 1, c: -1, cp: -3.4, t: new Date(clock).toISOString(), src: 'naver' };
  hb.wake.btc = { day: '2026-12-04', thr: 4.08 };
  posted.length = 0;
  await hb._wake(clock, { left: 4 });
  check('갱신이 하위 요청을 다 써 5개 미만 남음 → 미룸(무료 50 상한)', [disp().length, hb.wakeSkip], [0, 'budget']);

  const sp = fakeState(); const hp = new LiveHub(sp, {}); await sp.ready;
  const rp = await hp.fetch(new Request('https://live/live?peek=1&k=005930'));
  check('peek: 시청자로 안 셈 · 코드 안 받음 · 갱신 안 당김(평소 간격) · 시장 칸 응답',
    [rp.status, hp.lastSeen, hp.codes.size, sp.alarm - clock >= LIVE_OPEN_MS], [200, 0, 0, true]);
}

console.log(fails ? `\n실패 ${fails}건` : '\n모두 통과');
process.exit(fails ? 1 : 0);
