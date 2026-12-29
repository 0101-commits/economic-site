// 서버가 작업을 깨우는 두 방식이 같은 일을 하는지 본다. 돌리기: node cloudflare-worker/test_start.mjs
//   앞 방식 = repository_dispatch(코드 쓰기 권한이 필요), 새 방식 = 작업 파일을 바로 부름(Actions 쓰기만). GH_ACTIONS_TOKEN 이 있으면 새 방식.
// 작업 파일의 조건식을 두 방식의 값으로 직접 계산해 견준다: 새 방식은 이벤트 이름이 손으로 돌린 것과 같아서,
// 구분을 빠뜨리면 중복 발송이나 엉뚱한 묶음 실행이 조용히 생긴다.
import fs from 'node:fs';
import { START, V2_DISPATCH, CHORE_DISPATCH, RELEASE_WAKE_PAYLOAD, ghDispatch, isLightRun } from './worker.js';

let bad = 0, n = 0;
const check = (name, got, want) => { n++; const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) { bad++; console.log(`✗ ${name}\n    나온 것 ${JSON.stringify(got)}\n    바란 것 ${JSON.stringify(want)}`); } };
const wf = (f) => fs.readFileSync(new URL(`../.github/workflows/${f}`, import.meta.url), 'utf8').replace(/\r\n/g, '\n');

// 서버가 실제로 보내는 것 모두
const SENT = [
  ['alerts-cron', {}], ['alerts-test', { requestedAt: 'x' }], ['watchdog', {}], ['kakao-send', { cron: '' }],
  ['fetch-data', {}], ['fetch-data', { mode: 'full' }], ['fetch-data', { mode: 'daily' }], ['fetch-data', RELEASE_WAKE_PAYLOAD],
  ...[...V2_DISPATCH, ...CHORE_DISPATCH].map((r) => [r[3], r[4] || {}]),
];

// 1) 표에 다 있고, 보내는 입력이 작업 파일에 적혀 있다(없는 입력을 보내면 GitHub 이 422 로 거절한다)
for (const [event, payload] of SENT) {
  if (!START[event]) { check(`${event}: 깨울 작업 파일이 정해져 있음`, false, true); continue; }
  const [file, inputs] = START[event](payload), t = wf(file), on = t.slice(t.indexOf('\n  workflow_dispatch:'), t.search(/\n(permissions|concurrency|env|jobs):/));
  check(`${event} ${JSON.stringify(payload)}: ${file} 를 손으로도 부를 수 있음`, /\n  workflow_dispatch:/.test(t), true);
  for (const [k, v] of Object.entries(inputs)) {
    const at = on.search(new RegExp(`\\n      ${k}:\\n`)), rest = at < 0 ? '' : on.slice(at + 1).split(/\n {6}\w+:\n/)[0], opts = (rest.match(/options: \[([^\]]+)\]/) || [])[1];
    check(`${event}: ${file} 에 입력 ${k}`, at >= 0, true); check(`${event}: 입력 값은 글`, typeof v, 'string');
    if (opts) check(`${event}: ${k}=${v} 는 고를 수 있는 값`, opts.split(',').map((x) => x.trim()).includes(v), true);
  }
}

// 2) 두 방식으로 깨웠을 때 조건식이 모두 같은 값
const exprs = (t) => t.split('\n').flatMap((l, i) => {
  if (/^\s*#/.test(l)) return [];
  const x = [...l.matchAll(/\$\{\{(.+?)\}\}/g)].map((m) => m[1]), m = l.match(/^\s*(?:- )?if: (?!\$\{\{|[>|])(.+?)(?:\s+#.*)?$/); if (m) x.push(m[1]);
  return x.filter((e) => /github\.event|inputs\./.test(e)).map((e) => ({ line: i + 1, key: (l.match(/^\s*(?:- )?([\w-]+):/) || [])[1], e }));
});
const near = (o) => new Proxy(o, { get: (x, k) => (k in x ? x[k] : undefined) });
const calc = (e, github, inputs) => {
  const steps = new Proxy({}, { get: () => ({ outputs: new Proxy({}, { get: (_, k) => (k === 'proceed' ? 'true' : k === 'ok' ? '1' : '') }), outcome: 'success' }) });
  const f = new Function('github', 'inputs', 'steps', 'env', 'vars', 'startsWith', 'format', 'contains', 'hashFiles', 'always', 'fromJSON', `return (${e.replace(/\.([a-z]+(?:-[a-z]+)+)/g, "['$1']")})`);
  return f(github, near(inputs), steps, {}, { ALERTS_V2: '1' }, (a, b) => String(a || '').startsWith(b), (a, ...b) => a.replace(/\{(\d)\}/g, (_, i) => b[i]), (a, b) => (a || []).includes(b), () => 'h', () => true, JSON.parse);
};
const ctx = (event_name, more) => ({ event_name, workflow: 'W', ref: 'refs/heads/main', run_id: 1, event: { schedule: undefined, action: undefined, inputs: {}, client_payload: {}, workflow_run: {}, ...more } });
const typed = (t, inputs) => Object.fromEntries(Object.entries(inputs).map(([k, v]) => [k, new RegExp(`\\n      ${k}:\\n(?: {8}.*\\n)*? {8}type: boolean`).test(t) ? v === 'true' : v])); // 켜고 끄는 입력은 inputs 에서 참·거짓, github.event.inputs 에서 글
const SAME_AS_HAND = new Set(['DRY_RUN']); // 손으로 돌린 것과 같은 값이면 되는 칸(비어 있음 → false)
for (const [event, payload] of SENT) {
  if (!START[event]) continue;
  const [file, inputs] = START[event](payload), t = wf(file);
  const old = ctx('repository_dispatch', { action: event, client_payload: payload }), now = ctx('workflow_dispatch', { inputs });
  for (const { line, key, e } of exprs(t)) {
    if (key === 'run-name' || key === 'run' || SAME_AS_HAND.has(key) || /^\s*github\.event_name\s*$/.test(e)) continue;
    const as = (v) => (key === 'if' ? !!v : String(v ?? '')); // if 는 참·거짓만 뜻이 있다('1' 과 true 는 같다)
    check(`${event} ${JSON.stringify(payload)} ${file}:${line} ${key}`, as(calc(e, now, typed(t, inputs))), as(calc(e, old, {})));
  }
}
// 손으로 돌린 것은 서버가 깨운 것으로 보이지 않는다(중복 표식을 안 보고 늘 보낸다)
{
  const hand = ctx('workflow_dispatch', { inputs: {} }), at = (f, key, test) => exprs(wf(f)).filter((x) => x.key === key && test.test(x.e)).map((x) => calc(x.e, hand, {}));
  check('브리핑: 손으로 돌리면 중복 표식을 안 봄', at('briefing.yml', 'if', /inputs\.auto/).map(Boolean), [false, false, false, false, false]);
  for (const f of ['briefing.yml', 'health-report.yml']) check(`${f}: 손으로 돌리면 AUTO_RUN 이 빔`, at(f, 'AUTO_RUN', /./), ['']);
  check('카톡: 손으로 돌리면 그대로 돎', at('kakao-daily.yml', 'if', /ALERTS_V2/).map(Boolean), [true]);
  check('카톡: 손으로 돌리면 이벤트 이름 그대로', at('kakao-daily.yml', 'EVENT', /./), ['workflow_dispatch']);
}
// 스크립트가 이벤트 이름으로 자동인지 가리면 AUTO_RUN 도 봐야 한다(빠지면 새 방식에서 같은 글이 두 번 간다)
{
  const dir = new URL('../scripts/', import.meta.url), py = fs.readdirSync(dir, { recursive: true }).map(String).filter((f) => f.endsWith('.py') && !/^tests/.test(f));
  const reads = py.filter((f) => /environ[^\n]*GITHUB_EVENT_NAME/.test(fs.readFileSync(new URL(f.replaceAll('\\', '/'), dir), 'utf8')));
  check('이벤트 이름을 읽는 스크립트', reads.map((f) => f.replaceAll('\\', '/')).sort(), ['alerts_v2/run.py', 'health_report.py']);
  for (const f of reads) check(`${f}: AUTO_RUN 도 봄`, fs.readFileSync(new URL(f.replaceAll('\\', '/'), dir), 'utf8').split('\n').filter((l) => /environ[^\n]*GITHUB_EVENT_NAME/.test(l)).every((l) => /AUTO_RUN/.test(l)), true);
}

// 3) 실행 이름: 서버는 이름으로 가벼운 실행과 큰 실행을 가른다
{
  const t = wf('fetch-data.yml'), name = exprs(t).find((x) => x.key === 'run-name').e, by = (inputs) => calc(name, ctx('workflow_dispatch', { inputs }), typed(t, inputs));
  const run = (event, display_title) => ({ event, display_title });
  check('가벼운 실행 이름', by(START['fetch-data']({})[1]), 'fetch-data [light]');
  check('매시 실행 이름', by(START['fetch-data']({ mode: 'full' })[1]), 'fetch-data [full] full');
  check('하루 실행 이름', by(START['fetch-data']({ mode: 'daily' })[1]), 'fetch-data [full] daily');
  check('손으로 돌린 것은 가벼운 실행으로 세지 않음', isLightRun(run('workflow_dispatch', by({}))), false);
  check('새 방식의 가벼운 실행', isLightRun(run('workflow_dispatch', 'fetch-data [light]')), true);
  check('새 방식의 큰 실행', isLightRun(run('workflow_dispatch', 'fetch-data [full] full')), false);
  check('앞 방식의 가벼운 실행', isLightRun(run('repository_dispatch', 'Market Data Fetch')), true);
}

// 4) 보내는 요청: 새 토큰이 있으면 그것만 쓰고, 없으면 앞 방식 그대로
{
  const real = globalThis.fetch, log = console.error; let calls = []; console.error = () => {};
  const go = async (env, status = 204) => { calls = []; globalThis.fetch = async (u, o) => { calls.push([String(u), o.headers.Authorization, JSON.parse(o.body)]); return new Response(null, { status }); }; return ghDispatch(env, 'fetch-data', { mode: 'full' }, 'ua'); };
  try {
    check('새 방식 성공', await go({ GH_ACTIONS_TOKEN: 'A', GH_DISPATCH_TOKEN: 'D' }), true);
    check('새 방식 요청', calls, [['https://api.github.com/repos/0101-commits/economic-site/actions/workflows/fetch-data.yml/dispatches', 'Bearer A', { ref: 'main', inputs: { mode: 'full' } }]]);
    check('앞 방식 성공', await go({ GH_DISPATCH_TOKEN: 'D' }), true);
    check('앞 방식 요청', calls, [['https://api.github.com/repos/0101-commits/economic-site/dispatches', 'Bearer D', { event_type: 'fetch-data', client_payload: { mode: 'full' } }]]);
    check('권한이 없으면 한 번에 멈추고 실패로 알림', [await go({ GH_ACTIONS_TOKEN: 'A' }, 403), calls.length], [false, 1]);
    check('토큰이 없으면 아무것도 안 보냄', [await go({}), calls.length], [false, 0]);
  } finally { globalThis.fetch = real; console.error = log; }
}

// 4) 상태 응답: 깨우는 토큰이 살아 있는지와 만료일(30분 감시가 읽어 30일 · 7일 전에 알린다). 토큰 자체는 안 나간다
{
  const real = globalThis.fetch; let ask = null;
  const health = async (env, i) => { const w = (await import('./worker.js?health=' + i)).default; return (await w.fetch(new Request('https://w.test/health'), env, { waitUntil() {} })).json(); };
  const answer = (status, exp) => { globalThis.fetch = async (u, o) => { ask = [String(u), o.headers.Authorization]; return new Response('{}', { status, headers: exp ? { 'github-authentication-token-expiration': exp } : {} }); }; };
  try {
    const inDays = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 19).replace('T', ' ') + ' UTC';
    const soon = inDays(30.5);
    answer(200, soon);
    let h = await health({ GH_ACTIONS_TOKEN: 'AAA' }, 1);
    check('만료일이 실림', [h.ghTokenValid, h.ghTokenExpires, ask, JSON.stringify(h).includes('AAA')], [true, soon, ['https://api.github.com/rate_limit', 'Bearer AAA'], false]);
    answer(200, inDays(32)); h = await health({ GH_ACTIONS_TOKEN: 'AAA' }, 6);
    check('아직 멀면 날짜는 안 나감', [h.ghTokenValid, h.ghTokenExpires], [true, 'later']);
    answer(200, soon.replace('UTC', '+0900')); h = await health({ GH_ACTIONS_TOKEN: 'AAA' }, 7);
    check('시간대가 다른 꼴도 읽음', h.ghTokenExpires, soon.replace('UTC', '+0900'));
    answer(200); h = await health({ GH_DISPATCH_TOKEN: 'D' }, 2);
    check('만료가 없는 토큰', [h.ghTokenValid, h.ghTokenExpires], [true, null]);
    answer(401); h = await health({ GH_ACTIONS_TOKEN: 'A' }, 3);
    check('끝난 토큰', [h.ghTokenValid, h.ghTokenExpires], [false, null]);
    globalThis.fetch = async () => { throw new Error('x'); }; h = await health({ GH_ACTIONS_TOKEN: 'A' }, 4);
    check('못 물음', [h.ok, h.ghTokenValid, h.ghTokenExpires], [true, null, null]);
    h = await health({}, 5);
    check('토큰 없음', [h.ok, h.ghTokenValid, h.ghTokenExpires], [true, null, null]);
  } finally { globalThis.fetch = real; }
}
console.log(bad ? `${bad}/${n} 실패` : `작업 깨우기 시험 ${n}개 통과`); process.exit(bad ? 1 : 0);
