// 요청 모양 자가 점검 — 본문은 상한까지만 읽는다(AI · 앱키 바꾸기 · 보유 저장 · 시험 발송 · 디스코드) · 디스코드는 서명 머리부터 본다 ·
// 시세 중계 주소에 포트 · 사용자 이름은 받지 않는다 · 블로그 검색 한 번이 불러오는 바깥 글 수.
// 가짜 키 · 가짜 fetch 만 쓴다(바깥을 부르지 않는다).
//
// 실행: node cloudflare-worker/test_requests.mjs
import worker from './worker.js';
import { createHash } from 'crypto';

let fails = 0;
const check = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`  ${ok ? 'OK  ' : 'FAIL'} ${label}${ok ? '' : `: ${JSON.stringify(got)} (기대 ${JSON.stringify(want)})`}`);
  if (!ok) fails++;
};
const sha = s => createHash('sha256').update(s).digest('hex');
const lim = { limit: async () => ({ success: true }) };
const env = {
  ALERTS_SYNC_KEY: 'fake-secret-for-test', GH_DISPATCH_TOKEN: 'fake-token', AI_LIMITER: lim, USER_LIMITER: lim, PROXY_LIMITER: lim,
  ECON_PORTFOLIO: { get: async () => null, put: async () => {}, delete: async () => {} },
};
let route = () => new Response('{}', { status: 200 });
const urls = [];
globalThis.fetch = async (u, init) => { urls.push(String(u)); return route(String(u), init); };
globalThis.caches = { default: { match: async () => undefined, put: async () => {} } };
const send = async (path, body, headers = {}) => {
  const r = await worker.fetch(new Request('https://w.test' + path, { method: 'POST', body, duplex: 'half', headers: { 'content-type': 'application/json', ...headers } }), env, { waitUntil() {} });
  return { status: r.status, text: await r.text() };
};

console.log('본문 크기 — 상한을 넘는 본문을 끝까지 받지 않는다');
{
  const KB64 = 65536, SIGN = { 'X-Signature-Ed25519': 'ab'.repeat(64), 'X-Signature-Timestamp': '1' };
  // 달라는 만큼만 내주는 6.4MB 본문 — 몇 조각을 가져갔는지 센다
  const big = () => {
    const s = { n: 0 };
    s.body = new ReadableStream({ pull(c) { if (++s.n > 100) c.close(); else c.enqueue(new Uint8Array(KB64).fill(97)); } }, { highWaterMark: 0 });
    return s;
  };
  for (const [path, max, headers] of [['/ai', 180000], ['/sync-key', 3000], ['/portfolio', 360000], ['/portfolio/test', 12000], ['/discord', KB64, SIGN]]) {
    let s = big();
    let r = await send(path, s.body, { ...headers, 'content-length': String(100 * KB64) });
    check(`${path}: 적힌 길이가 넘으면 읽지 않고 413`, [r.status, s.n], [413, 0]);
    s = big();
    r = await send(path, s.body, headers);
    check(`${path}: 길이가 안 적혔으면 넘는 순간 그만 읽고 413`, [r.status, s.n <= Math.floor(max / KB64) + 1], [413, true]);
  }
  const ko = n => { const body = t => JSON.stringify({ keyHash: sha('wrong'), t }); return body('가'.repeat(n - body('').length)); };
  check('한글로 가득한 60000자 AI 요청은 그대로 받는다(인증 단계까지)', [ko(60000).length, (await send('/ai', ko(60000))).status, (await send('/ai', ko(60001))).status], [60000, 401, 413]);
}

console.log('디스코드 — 서명 머리 없으면 본문을 읽기 전에 401');
{
  const { publicKey, privateKey } = await crypto.subtle.generateKey({ name: 'Ed25519' }, true, ['sign', 'verify']);
  const hex = b => Buffer.from(b).toString('hex');
  env.DISCORD_PUBLIC_KEY = hex(await crypto.subtle.exportKey('raw', publicKey));
  const ping = JSON.stringify({ type: 1 }), ts = '1766600000';
  const sig = hex(await crypto.subtle.sign('Ed25519', privateKey, new TextEncoder().encode(ts + ping)));
  let read = 0;
  const watched = text => new ReadableStream({ pull(c) { read++; c.enqueue(new TextEncoder().encode(text)); c.close(); } }, { highWaterMark: 0 });
  check('서명 머리 없음 → 401 · 안 읽음', [(await send('/discord', watched(ping))).status, read], [401, 0]);
  check('시각 머리만 없음 → 401 · 안 읽음', [(await send('/discord', watched(ping), { 'X-Signature-Ed25519': sig })).status, read], [401, 0]);
  check('서명이 틀림 → 401', (await send('/discord', ping, { 'X-Signature-Ed25519': 'ab'.repeat(64), 'X-Signature-Timestamp': ts })).status, 401);
  const ok = await send('/discord', watched(ping), { 'X-Signature-Ed25519': sig, 'X-Signature-Timestamp': ts });
  check('맞는 서명이면 길이가 안 적혀 있어도 받는다', [ok.status, JSON.parse(ok.text)], [200, { type: 1 }]);
}

console.log('시세 중계 — 허용한 사이트라도 포트 · 사용자 이름이 붙은 주소는 받지 않는다');
{
  const relay = async target => { urls.length = 0; const r = await worker.fetch(new Request('https://w.test/?url=' + encodeURIComponent(target)), env, { waitUntil() {} }); return [r.status, urls.length]; };
  check('보통 주소 200', await relay('https://finance.naver.com/sise/'), [200, 1]);
  check('443 은 https 의 원래 포트라 그대로', await relay('https://finance.naver.com:443/sise/'), [200, 1]);
  check('다른 포트 400 · 안 부름', await relay('https://finance.naver.com:8443/sise/'), [400, 0]);
  check('사용자 이름 · 암호 400 · 안 부름', [await relay('https://a@finance.naver.com/'), await relay('https://a:b@finance.naver.com/')], [[400, 0], [400, 0]]);
  for (const [t, to, want] of [['포트', 'https://finance.naver.com:8443/x', [400, 1]], ['사용자 이름', 'https://a@finance.naver.com/x', [400, 1]], ['허용한 보통 주소', 'https://m.stock.naver.com/x', [200, 2]]]) {
    route = u => (u.endsWith('/go') ? new Response(null, { status: 302, headers: { Location: to } }) : new Response('{}', { status: 200 }));
    check(`넘겨받은 주소: ${t}`, await relay('https://finance.naver.com/go'), want);
  }
}

console.log('블로그 검색 — 검색어 100자 · 원문은 요청 하나에 5개(번호로 물으면 10개)까지');
{
  const post = i => ({ logNo: String(1000 + i), title: 't' + i });
  route = u => (u.includes('/search/post') ? new Response(JSON.stringify({ result: { totalCount: 30, list: Array.from({ length: 30 }, (_, i) => post(i)) } }), { status: 200 }) : new Response('<html></html>', { status: 200 }));
  const get = async qs => { urls.length = 0; const r = await worker.fetch(new Request('https://w.test/merblog?' + qs), env, { waitUntil() {} }); return r.json(); };
  let j = await get('q=' + encodeURIComponent('금'.repeat(500)) + '&size=30&full=1&fullK=20');
  const [search, ...rest] = urls;
  const logs = new Set(rest.map(u => (u.match(/\b10\d\d\b/) || [])[0]));
  check('검색어는 100자로 자른다', [new URL(search).searchParams.get('query').length, j.query.length], [100, 100]);
  check('원문은 5개까지 · 목록은 그대로 30개', [logs.size, j.count], [5, 30]);
  j = await get('ids=' + Array.from({ length: 30 }, (_, i) => 1000 + i).join(','));
  check('번호로 물으면 10개까지(화면이 묻는 만큼)', j.count, 10);
  check('10개는 모두 받는다', (await get('ids=' + Array.from({ length: 10 }, (_, i) => 1000 + i).join(','))).count, 10);
}

if (fails) { console.log(`\n${fails}건 실패`); process.exit(1); }
console.log('\n전부 통과');
