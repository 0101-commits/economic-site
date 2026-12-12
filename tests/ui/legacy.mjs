// 옛 화면 검수 게이트(묶음 6, 2026-12-12) — 고친 자리가 다시 깨지지 않는지 화면을 띄워 잰다.
//
//   node tests/ui/legacy.mjs              # 전부
//   node tests/ui/legacy.mjs --only=L1,L2 # 일부
//
// 전제: python -m http.server 8080 --bind 127.0.0.1
//
// L1 되살린 시세(change:null · stale) — 「null」 글자 · 상승색 없이 「—」 + 기준일(#32)
// L2 옛 알림 칸 — 걷어냈고 새 화면 알림 설정을 가리킨다 · 남은 onclick 은 전부 있는 함수를 부른다(#33 · #38)
// L3 옛 주소(0101-commits.github.io)로 들어오면 새 주소 안내 띠(지금 화면 그대로) · 390 서랍에 「새 화면」(#34)
import { chromium } from 'playwright';

const arg = (k, d) => { const hit = process.argv.find(a => a.startsWith(`--${k}=`)); return hit ? hit.slice(k.length + 3) : d; };
const BASE = arg('base', 'http://127.0.0.1:8080');
const ONLY = String(arg('only', '')).split(',').filter(Boolean);
const want = id => !ONLY.length || ONLY.includes(id);

const browser = await chromium.launch();
let failed = 0;
const report = (id, name, bad) => {
  if (bad.length) failed++;
  console.log(`${bad.length ? 'FAIL' : 'PASS'} ${id} ${name}${bad.length ? '\n     ' + bad.join('\n     ') : ''}`);
};

async function open(q, { w = 1440, mutate, init, clock } = {}) {
  const ctx = await browser.newContext({ viewport: { width: w, height: w < 500 ? 844 : 900 }, locale: 'ko-KR', timezoneId: 'Asia/Seoul' });
  await ctx.addInitScript(() => {
    try { sessionStorage.setItem('econLockOk_v1', '1'); sessionStorage.setItem('econLockAt_v1', String(Date.now())); } catch (_) {}
  });
  if (init) await ctx.addInitScript(init);
  const page = await ctx.newPage();
  if (clock) await page.clock.install({ time: clock });
  const errs = [];
  page.on('pageerror', e => { if (!/oapi\.map\.naver|maps\.js/.test(e.stack || '')) errs.push(String(e.message).slice(0, 120)); });
  if (mutate) {
    await page.route('**/data.json*', async route => {
      const resp = await route.fetch();
      const d = await resp.json();
      mutate(d);
      await route.fulfill({ response: resp, json: d });
    });
  }
  await page.goto(`${BASE}/?${q}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForFunction(() => window._lastRealDataTs, null, { timeout: 40000 });
  await page.waitForTimeout(2500);
  return { ctx, page, errs };
}

// ── L1 #32 ──────────────────────────────────────────────────────────────
if (want('L1')) {
  const STALE = { change: null, stale: true, staleSince: '2026-12-11' };
  const mutate = d => {
    for (const [g, ks] of [['indices', ['KOSPI', 'KOSDAQ', 'SP500', 'NASDAQ', 'DOW', 'NIKKEI']], ['fx', ['USDKRW', 'EURKRW', 'JPYKRW']],
      ['commodities', ['WTI', 'BRENT', 'Gold', 'Silver', 'Copper', 'Dubai', 'NatGas']]])
      for (const k of ks) if (d[g] && d[g][k]) { Object.assign(d[g][k], STALE); delete d[g][k].changePct; }
  };
  const bad = [];
  for (const q of ['p=market&t=commodity', 'p=market&t=fx', 'p=dashboard']) {
    const { ctx, page, errs } = await open(q, { mutate });
    const r = await page.evaluate(() => {
      const vis = e => !!e && !!e.offsetParent;
      const txt = [document.getElementById('ticker'), document.querySelector('.page.active')].filter(Boolean).map(e => e.innerText).join('\n');
      const nulls = (txt.match(/[^\n]{0,24}\bnull\b[^\n]{0,8}/g) || []).slice(0, 4);
      // 「—」 등락 칸이 방향색을 달고 있으면 안 된다
      const colored = [...document.querySelectorAll('.up-txt, .down-txt')].filter(e => (vis(e) || e.closest('#ticker')) && /^—/.test(e.textContent.trim())).map(e => e.textContent.trim()).slice(0, 4);
      const head = document.getElementById('comDetailChange');
      const fxHead = document.getElementById('fxDetailChange');
      return { nulls, colored, head: vis(head) ? head.textContent : null, fxHead: vis(fxHead) ? fxHead.textContent : null };
    });
    if (r.nulls.length) bad.push(`${q} 「null」 글자: ${r.nulls.join(' | ')}`);
    if (r.colored.length) bad.push(`${q} 등락 모름(—)에 방향색: ${r.colored.join(' | ')}`);
    for (const h of [r.head, r.fxHead]) if (h != null && /▲|▼/.test(h)) bad.push(`${q} 머리 등락에 화살표: ${h}`);
    if (q === 'p=market&t=commodity' && !(r.head && /12\/1\d 기준/.test(r.head))) bad.push(`${q} 머리 등락에 기준일 꼬리표 없음: ${r.head}`);
    if (errs.length) bad.push(`${q} 콘솔 오류 ${errs[0]}`);
    await ctx.close();
  }
  report('L1', '되살린 시세 = 「—」 · 중립색 · 기준일 (#32)', bad);
}

// ── L2 #33 · #38 ─────────────────────────────────────────────────────────
if (want('L2')) {
  const bad = [];
  for (const q of ['p=settings', 'p=portfolio']) {
    const { ctx, page, errs } = await open(q);
    const r = await page.evaluate(() => {
      const pg = document.querySelector('.page.active');
      const txt = pg.innerText;
      const link = [...pg.querySelectorAll('.econ-alert-moved a')].map(a => a.getAttribute('href'));
      // onclick 안 첫 호출 이름이 전역 함수인지(문자열 안 글자는 빼고 본다) — 「새로고침」이 IIFE 안 함수를 불러 ReferenceError 를 냈다
      const KW = new Set(['if', 'return', 'event', 'this', 'var', 'let', 'const', 'typeof', 'new', 'window', 'document', 'try', 'function']);
      const missing = new Set();
      for (const el of document.querySelectorAll('[onclick]')) {
        const s = el.getAttribute('onclick').replace(/'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`/g, "''");
        for (const m of s.matchAll(/(?:^|[;{(\s!&|?:,])([A-Za-z_$][\w$]*)\s*\(/g))
          if (!KW.has(m[1]) && typeof window[m[1]] !== 'function') missing.add(m[1]);
      }
      return {
        stale: ['테스트 발송', '발송 이력', '카카오톡으로 알려', '재발송'].filter(w => txt.includes(w)),
        modal: !!document.getElementById('pfAlertModal'),
        link, missing: [...missing],
      };
    });
    if (r.stale.length) bad.push(`${q} 옛 알림 글자 남음: ${r.stale.join(', ')}`);
    if (r.modal) bad.push(`${q} pfAlertModal 남음`);
    if (!r.link.includes('./#/alerts?v=cond')) bad.push(`${q} 새 화면 알림 설정 링크 없음`);
    if (r.missing.length) bad.push(`${q} onclick 이 없는 함수를 부름: ${r.missing.join(', ')}`);
    if (errs.length) bad.push(`${q} 콘솔 오류 ${errs[0]}`);
    await ctx.close();
  }
  report('L2', '옛 알림 칸 걷어냄 · 새 화면 안내 · onclick 함수 실재 (#33 · #38)', bad);
}

// ── L3 #34 ───────────────────────────────────────────────────────────────
// 옛 주소를 흉내 낸다 — 그 주소로 가는 요청을 로컬 서버 파일로 돌려준다(주소창 hostname 이 진짜로 옛 주소가 된다).
if (want('L3')) {
  const OLD = 'https://0101-commits.github.io/economic-site';
  const bad = [];
  for (const w of [1440, 390]) {
    const ctx = await browser.newContext({ viewport: { width: w, height: w < 500 ? 844 : 900 }, locale: 'ko-KR', timezoneId: 'Asia/Seoul' });
    await ctx.route(`${OLD}/**`, async route => {
      const u = new URL(route.request().url());
      // 로컬이 아니면 로더가 js/appN.min.js(CI 가 만드는 묶음)를 부른다 — 이 저장소의 원본 js/appN.js 로 돌려준다
      const local = u.pathname.replace(/^\/economic-site/, '').replace(/^(\/js\/app\d)\.min\.js$/, '$1.js');
      const resp = await route.fetch({ url: BASE + local + u.search });
      await route.fulfill({ response: resp });
    });
    const page = await ctx.newPage();
    const errs = [];
    page.on('pageerror', e => { if (!/oapi\.map\.naver|maps\.js/.test(e.stack || '')) errs.push(String(e.message).slice(0, 120)); });
    await page.goto(`${OLD}/?p=macro`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForFunction(() => window._lastRealDataTs, null, { timeout: 40000 });
    await page.waitForTimeout(1500);
    const r = await page.evaluate(() => {
      const band = document.getElementById('econMovedBand');
      const a = document.getElementById('econMovedLink');
      return { shown: !!band && !!band.offsetParent, href: a && a.href, txt: band && band.innerText.trim(),
        over: document.documentElement.scrollWidth - window.innerWidth };
    });
    if (!r.shown) bad.push(`${w} 옛 주소인데 안내 띠가 안 보임`);
    if (r.href !== 'https://ecom-terminal.pages.dev/?p=macro') bad.push(`${w} 새 주소 링크가 지금 화면이 아님: ${r.href}`);
    if (r.over > 0) bad.push(`${w} 띠 때문에 가로 넘침 ${r.over}px`);
    // 화면을 옮긴 뒤 누르면 옮긴 화면으로 간다
    await page.evaluate(() => { showPage('calendar'); });
    await page.waitForTimeout(500);
    const after = await page.evaluate(() => { const a = document.getElementById('econMovedLink'); a.dispatchEvent(new MouseEvent('click', { cancelable: true })); return a.href; });
    if (!/\?p=calendar/.test(after)) bad.push(`${w} 화면을 옮긴 뒤 링크가 옛 화면: ${after}`);
    if (errs.length) bad.push(`${w} 콘솔 오류 ${errs[0]}`);
    await ctx.close();
  }
  // 새 주소 · 로컬에서는 띠가 없다
  { const { ctx, page } = await open('p=macro');
    if (await page.evaluate(() => { const b = document.getElementById('econMovedBand'); return !!b && !!b.offsetParent; })) bad.push('로컬 주소인데 안내 띠가 보임');
    await ctx.close(); }
  // 390 = 머리줄 「새 화면」이 숨는 폭 → 더보기 서랍에 같은 항목, 1440 은 서랍에 없다(머리줄에 있다)
  for (const w of [390, 1440]) {
    const { ctx, page } = await open('p=dashboard', { w });
    const r = await page.evaluate(async (w) => {
      if (w < 768 && typeof toggleSidebar === 'function') toggleSidebar();
      await new Promise(res => setTimeout(res, 400));
      const d = document.querySelector('#sidebar .econ-newui-drawer a');
      const head = document.querySelector('.econ-newui');
      return { drawer: !!d && d.getBoundingClientRect().width > 0, href: d && d.getAttribute('href'),
        head: !!head && getComputedStyle(head).display !== 'none' };
    }, w);
    if (w === 390 && !r.drawer) bad.push('390 서랍에 「새 화면」 없음');
    if (w === 390 && r.href !== './') bad.push(`390 서랍 「새 화면」 주소: ${r.href}`);
    if (w === 1440 && (r.drawer || !r.head)) bad.push(`1440 머리줄 링크 ${r.head} · 서랍 항목 ${r.drawer}`);
    await ctx.close();
  }
  report('L3', '옛 주소 안내 띠 · 390 서랍 「새 화면」 (#34)', bad);
}

await browser.close();
console.log(failed ? `\n${failed}개 기준 실패` : '\n전부 통과');
process.exit(failed ? 1 : 0);
