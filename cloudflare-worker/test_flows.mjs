// GET /flows 자가 점검 — 코드 검사 · 네이버 trend 읽기 · 보관 시간(장중 10분 · 다음 개장 · 30분) · 원천 실패 · CORS 머리.
// 가짜 fetch 만 쓴다(네이버를 부르지 않는다).
//
// 실행: node cloudflare-worker/test_flows.mjs
import worker, { flowsParse, flowsLastClosed, flowsNextOpen, flowsUntil } from './worker.js';

const env = { PROXY_LIMITER: { limit: async () => ({ success: true }) } };
const call = async (qs, e = env) => {
  const r = await worker.fetch(new Request('https://w.test/flows' + qs, { headers: { Origin: 'https://ecom-terminal.pages.dev' } }), e, { waitUntil() {} });
  let j = null;
  try { j = await r.clone().json(); } catch (_) {}
  return { status: r.status, j, h: r.headers };
};

// 네이버 trend 모양(2026-12-04 실측) — 최신이 앞
const row = (code, bizdate, f, o, p, hold = '46.06%') => ({
  itemCode: code, bizdate, foreignerPureBuyQuant: f, foreignerHoldRatio: hold, organPureBuyQuant: o, individualPureBuyQuant: p,
  closePrice: '200,000', compareToPreviousClosePrice: '4,500', compareToPreviousPrice: { code: '2', text: '상승', name: 'RISING' }, accumulatedTradingVolume: '14,065,306',
});
const urls = [];
let table = {};
let boom = false;
globalThis.fetch = async (u) => {
  urls.push(String(u));
  if (boom) throw new Error('down');
  const code = String(u).split('/api/stock/')[1].split('/')[0];
  return new Response(JSON.stringify(table[code] ?? []), { status: 200 });
};

let fails = 0;
const check = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { console.log(`  OK   ${label}`); return; }
  fails++;
  console.log(`  FAIL ${label}: ${JSON.stringify(got)} (기대 ${JSON.stringify(want)})`);
};
const kst = s => Date.parse(s + '+09:00');

console.log('읽기(flowsParse)');
const rows = flowsParse([
  row('005930', '20261203', '+1,468,553', '+1,366,556', '-2,703,671'),
  row('005930', '20261202', '+1,255,230', '+73,179', '-1,256,141', '46.06%'),
  row('000660', '20261203', '+1', '+1', '-2'),                     // 다른 코드
  row('005930', '2026-12-01', '+1', '+1', '-2'),                   // 날짜 꼴이 다름
  row('005930', '20261130', '-', '-', '-'),                        // 세 값이 다 빔
  row('005930', '20261127', '0', '+5', '-5', '120%'),              // 보유율 범위 밖 → null
], '005930');
check('다른 코드 · 날짜 꼴 · 빈 행은 버리고 오름차순', rows.map(r => r.d), ['2026-11-27', '2026-12-02', '2026-12-03']);
check('부호 · 쉼표 · % 를 숫자로', rows[2], { d: '2026-12-03', retail: -2703671, foreign: 1468553, inst: 1366556, fhold: 46.06 });
check('보유율 0~100 밖은 null', rows[0].fhold, null);
check('배열이 아니면 null', flowsParse({ error: 'x' }, '005930'), null);
check('빈 배열(없는 코드)은 빈 목록', flowsParse([], '999999'), []);

console.log('보관 시간');
check('금 19:15 마지막 닫힌 장 = 그날', flowsLastClosed(kst('2026-12-04T19:15:00')), '2026-12-04');
check('금 10:00 마지막 닫힌 장 = 전날', flowsLastClosed(kst('2026-12-04T10:00:00')), '2026-12-03');
check('토요일 = 금요일', flowsLastClosed(kst('2026-12-05T12:00:00')), '2026-12-04');
check('금 19:15 다음 개장 = 월 09:00', flowsNextOpen(kst('2026-12-04T19:15:00')), kst('2026-12-07T09:00:00'));
check('목 07:00 다음 개장 = 그날 09:00', flowsNextOpen(kst('2026-12-03T07:00:00')), kst('2026-12-03T09:00:00'));
const n1 = kst('2026-12-04T10:00:00');
check('장중 = 10분', flowsUntil('2026-12-03', n1) - n1, 10 * 60e3);
const n2 = kst('2026-12-04T19:15:00');
check('마감 뒤 그날 행이 없으면 다음 30분 눈금', flowsUntil('2026-12-03', n2), kst('2026-12-04T19:30:00'));
check('마감 뒤 그날 행이 있으면 다음 개장까지', flowsUntil('2026-12-04', n2), kst('2026-12-07T09:00:00'));
check('행이 없으면 다음 30분 눈금', flowsUntil(null, n2), kst('2026-12-04T19:30:00'));

console.log('경로');
table = { '005930': [row('005930', '20261203', '+1,468,553', '+1,366,556', '-2,703,671'), row('005930', '20261202', '+1,255,230', '+73,179', '-1,256,141')] };
let r = await call('?code=005930');
check('200', r.status, 200);
check('원천 주소', urls[0], 'https://m.stock.naver.com/api/stock/005930/trend?pageSize=60');
check('모양', { code: r.j.code, unit: r.j.unit, unofficial: r.j.unofficial, asOf: r.j.asOf, n: r.j.rows.length, src: r.j.source }, { code: '005930', unit: '주', unofficial: true, asOf: '2026-12-03', n: 2, src: '네이버 증권' });
check('until 이 있다', typeof r.j.until, 'string');
check('CORS *', r.h.get('access-control-allow-origin'), '*');
check('Cache-Control 600 초 이하', /^public, max-age=\d+$/.test(r.h.get('cache-control') || '') && +(r.h.get('cache-control').split('=')[1]) <= 600, true);
urls.length = 0;
await call('?code=005930');
check('보관 중이면 원천을 다시 부르지 않는다', urls.length, 0);
check('소문자 코드도 대문자로', (await call('?code=0018z0')).j.code, '0018Z0');
check('잘못된 코드 → 400', (await call('?code=AAPL')).status, 400);
check('코드 없음 → 400', (await call('')).status, 400);
check('없는 코드 → 200 빈 목록', (await call('?code=999999')).j.rows, []);
{
  // 보관본은 모두가 함께 쓴다 — 누가 먼저 봤는지와 그 시각은 응답에 드러나지 않는다(먼저 본 종목과 처음 보는 종목의 답이 시각까지 같다)
  const real = Date.now;
  for (const [t, code, first, now, until] of [['장중', '40000', '2026-12-04T11:00:00', '2026-12-04T11:07:00', '2026-12-04T11:10:00'], ['마감 뒤', '50000', '2026-12-04T19:02:00', '2026-12-04T19:20:00', '2026-12-04T19:30:00']]) {
    for (const n of [1, 2]) table[code + n] = [row(code + n, '20261203', '+1', '+2', '-3')];
    Date.now = () => kst(first);
    await call('?code=' + code + 1);
    Date.now = () => kst(now);
    const [seen, fresh] = [await call('?code=' + code + 1), await call('?code=' + code + 2)];
    const look = x => [Object.keys(x.j).sort(), x.j.until, x.h.get('cache-control')];
    check(`${t}: 받은 시각 칸 없음 · 먼저 본 종목도 같은 답`, [look(seen), 'fetchedAt' in fresh.j, fresh.j.until], [look(fresh), false, new Date(kst(until)).toISOString()]);
  }
  Date.now = real;
}
boom = true;
check('원천 실패 + 보관본 없음 → 502', (await call('?code=111111')).status, 502);
boom = false;
const lim = { PROXY_LIMITER: { limit: async () => ({ success: false }) } };
check('제한기 초과 → 429', (await call('?code=222222', lim)).status, 429);
check('제한기 바인딩 없으면 통과(fail-open)', (await call('?code=333333', {})).status, 200);

console.log(fails ? `\n실패 ${fails}건` : '\n전부 통과');
process.exit(fails ? 1 : 0);
