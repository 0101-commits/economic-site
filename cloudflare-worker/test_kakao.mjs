// POST /kakao/token 검사 — 카카오와 KV 는 가짜. 실행: node cloudflare-worker/test_kakao.mjs
//   갱신 토큰은 서버만 보관하고, 작업에는 발송 토큰만 준다. 카카오가 새 갱신 토큰을 주면 서버가 저장한다.
import worker from './worker.js';

const kv = new Map();
const KV = { get: async (k, t) => { const v = kv.get(k); return v == null ? null : (t === 'json' ? JSON.parse(v) : v); }, put: async (k, v) => { kv.set(k, v); } };
const goodGet = KV.get, goodPut = KV.put;
const env = { ECON_PORTFOLIO: KV, PUSH_WRITE_KEY: 'ab'.repeat(32) };
const saved = () => JSON.parse(kv.get('kakao:token') || 'null');
let asked = [], answers = {};                       // 갱신 토큰 → 카카오의 답 [상태, 본문]
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, init = {}) => {
  if (String(url) !== 'https://kauth.kakao.com/oauth/token') throw new Error('뜻밖의 요청 ' + url);
  const f = new URLSearchParams(init.body); asked.push([f.get('grant_type'), f.get('client_id'), f.get('refresh_token')]);
  const [status, body] = answers[f.get('refresh_token')] || [400, { error: 'invalid_grant', error_code: 'KOE322' }];
  return new Response(JSON.stringify(body), { status });
};
const said = []; for (const k of ['log', 'warn', 'error']) { const was = console[k]; console[k] = (...a) => { said.push(a.join(' ')); if (k === 'log') was(...a); }; }
const call = async (body, { method = 'POST', key = env.PUSH_WRITE_KEY } = {}) => {
  asked = [];
  const r = await worker.fetch(new Request('https://w.test/kakao/token', { method, headers: key ? { 'X-Push-Write-Key': key } : {}, ...(method === 'POST' ? { body: body === undefined ? '' : JSON.stringify(body) } : {}) }), env, { waitUntil() {} });
  return { status: r.status, j: await r.json(), cache: r.headers.get('Cache-Control'), cors: r.headers.get('Access-Control-Allow-Origin') };
};
let fails = 0;
const check = (label, got, want) => { const ok = JSON.stringify(got) === JSON.stringify(want); console.log(`  ${ok ? 'OK  ' : 'FAIL'} ${label}${ok ? '' : `: ${JSON.stringify(got)} (기대 ${JSON.stringify(want)})`}`); if (!ok) fails++; };
const good = (n, extra) => [200, { access_token: 'ACCESS-' + n, expires_in: 21599, ...extra }];

console.log('① 문');
check('열쇠 없음 · 틀림 → 403, 카카오에 안 물음', [(await call({ rest: 'R', refresh: 'S1' }, { key: '' })).status, (await call({ rest: 'R', refresh: 'S1' }, { key: 'cd'.repeat(32) })).status, asked.length], [403, 403, 0]);
check('GET → 405', (await call(undefined, { method: 'GET' })).status, 405);
let r = await call({});
check('맡긴 것도 실려 온 것도 없음 → 503', [r.status, r.j.error, asked.length], [503, 'kakao_not_configured', 0]);

console.log('② 처음 — 작업이 들고 온 것을 맡아 둠');
answers = { S1: good(1) };
r = await call({ rest: 'R', refresh: 'S1' });
check('발송 토큰만 줌(갱신 토큰 없음)', [r.status, r.j, r.cache, r.cors], [200, { ok: true, access_token: 'ACCESS-1', expires_in: 21599, saved: true }, 'no-store', null]);
check('카카오에 물은 것', asked, [['refresh_token', 'R', 'S1']]);
check('맡아 둠', [saved().rest, saved().refresh], ['R', 'S1']);

console.log('③ 카카오가 새 갱신 토큰을 줌 → 서버가 바꿔 둠');
answers = { S1: good(2, { refresh_token: 'S2' }) };
r = await call({ rest: 'R', refresh: 'S1' });
check('답에는 새 갱신 토큰이 없음', [r.status, JSON.stringify(r.j).includes('S2'), saved().refresh], [200, false, 'S2']);
answers = { S2: good(3) };
r = await call({ rest: 'R', refresh: 'S1' });
check('작업이 옛것을 계속 들고 와도 맡아 둔 것으로', [r.j.access_token, asked.map((x) => x[2]), saved().refresh], ['ACCESS-3', ['S2'], 'S2']);
r = await call({});
check('아무것도 안 들고 와도 됨', [r.status, r.j.access_token], [200, 'ACCESS-3']);

console.log('④ 다시 로그인하거나 계정을 바꿈 → 작업의 비밀값이 달라짐');
answers = { S2: good(4), N1: good(5) };
r = await call({ rest: 'R', refresh: 'N1' });
check('맡아 둔 것이 살아 있어도 새것을 씀', [r.j.access_token, asked.map((x) => x[2]), saved().refresh], ['ACCESS-5', ['N1'], 'N1']);
answers = { N1: good(6) };
r = await call({ rest: 'R', refresh: 'BAD' });
check('새것이 틀렸으면 맡아 둔 것으로', [r.j.access_token, asked.map((x) => x[2]), saved().refresh], ['ACCESS-6', ['BAD', 'N1'], 'N1']);
r = await call({ rest: 'R', refresh: 'BAD' });
check('틀린 것은 다시 묻지 않음', asked.map((x) => x[2]), ['N1']);

console.log('⑤ 안 될 때');
answers = {};
const was = kv.get('kakao:token');
r = await call({});
check('카카오가 거절 → 까닭과 함께 502, 맡아 둔 것은 그대로', [r.status, r.j, kv.get('kakao:token')], [502, { error: 'kakao_refused', status: 400, error_code: 'KOE322' }, was]);
answers = { N1: [500, {}], N9: good(9) };
r = await call({ rest: 'R', refresh: 'N9' });
check('새것으로 됨', [r.status, saved().refresh], [200, 'N9']);
answers = { N9: [503, {}] };
r = await call({});
check('카카오가 멈춤 → 502, 그대로', [r.status, r.j.status, saved().refresh], [502, 503, 'N9']);
answers = { T1: [503, {}], N9: good(10) };
r = await call({ rest: 'R', refresh: 'T1' });
answers = { T1: good(11), N9: good(10) };
const again = await call({ rest: 'R', refresh: 'T1' });
check('새것을 묻다 멈췄으면 다음에 다시 물음', [r.j.access_token, again.j.access_token, saved().refresh], ['ACCESS-10', 'ACCESS-11', 'T1']);
KV.get = async () => { throw new Error('kv'); };
r = await call({ rest: 'R', refresh: 'T1' });
check('KV 를 못 읽음 → 503, 카카오에 안 물음(옛것으로 덮지 않게)', [r.status, asked.length], [503, 0]);
KV.get = goodGet;
answers = { T1: good(12, { refresh_token: 'T2' }) };
let puts = 0; const failPuts = (n) => { puts = 0; KV.put = async (k, v) => { if (++puts <= n) throw new Error('kv'); return goodPut(k, v); }; };
const realTimer = globalThis.setTimeout, waits = []; globalThis.setTimeout = (f, ms) => { waits.push(ms); return realTimer(f, 0); };
failPuts(9);
r = await call({});
check('새 갱신 토큰을 세 번 다 못 씀 → 발송은 되고 잃었다고 알림', [r.status, r.j.access_token, r.j.saved, r.j.lost, puts, waits.every((ms) => ms > 1000), saved().refresh], [200, 'ACCESS-12', false, true, 3, true, 'T1']);
failPuts(1);
r = await call({});
check('한 번 못 써도 다시 써서 맡음', [r.j.saved, r.j.lost, puts, saved().refresh], [true, undefined, 2, 'T2']);
failPuts(9); answers = { T2: good(12), W1: good(12) };
r = await call({ rest: 'R', refresh: 'W1' });
check('바뀐 토큰이 없으면 못 맡아도 잃은 것은 아님', [r.j.saved, r.j.lost, saved().refresh], [false, undefined, 'T2']);
globalThis.setTimeout = realTimer; KV.put = goodPut; await goodPut('kakao:token', JSON.stringify({ ...saved(), refresh: 'T1' }));
answers = { T1: good(13) };
check('본문이 이상해도 맡아 둔 것으로', [(await call({ rest: 1, refresh: { a: 1 } })).status, (await call('x')).status], [200, 200]);
check('기록에 토큰이 없음', said.filter((x) => !/^ {2}(OK|FAIL)|^[①-⑤]/.test(x)).some((x) => /ACCESS-|\b[SNT]\d\b|ab{8}/.test(x)), false);

globalThis.fetch = realFetch;
console.log(fails ? `\n실패 ${fails}건` : '\n전부 통과');
process.exit(fails ? 1 : 0);
