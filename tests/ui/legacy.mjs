// 옛 화면 검수 게이트(묶음 6, 2026-12-12) — 고친 자리가 다시 깨지지 않는지 화면을 띄워 잰다.
//
//   node tests/ui/legacy.mjs              # 전부
//   node tests/ui/legacy.mjs --only=L1,L2 # 일부
//
// 전제: python -m http.server 8080 --bind 127.0.0.1
//
// L1 되살린 시세(change:null · stale) — 「null」 글자 · 상승색 없이 「—」 + 기준일(#32) · 실시간 환율 보강이 실패해도 ·
//    홈 메인 차트 머리에서 다른 지수를 골라도 그대로
// L2 옛 알림 칸 — 걷어냈고 새 화면 알림 설정을 가리킨다 · 남은 onclick 은 전부 있는 함수를 부른다(#33 · #38)
// L3 옛 주소(0101-commits.github.io)로 들어오면 새 주소 안내 띠(지금 화면 그대로) · 390 서랍에 「새 화면」(#34)
// L4 거시 나라별 차트 — 값이 없는 차트는 빈 축 대신 「자료 없음 — 이유」 한 줄(#35) · 수출 값 레이블은 테마 글자색 · 토큰 크기(#37)
// L5 거시 「전체 지표」 묶음 — 머리의 「N개국」 = 고유 국기 수, 같은 국기가 두 칸이면 칸마다 지표 이름(#36)
// L6 한국 아침 08:00(UTC 전날 23:00)에도 「오늘」이 한국 날짜 — 오른쪽 「오늘 일정」 · 입출금 기본 날짜(#39)
// L7 390 화면 길이(R3) 원인 셋이 돌아오지 않는다 — 시장 지표 탭 줄 한 줄 · 원자재 결론 줄의 「아래 카드」 꼬리 없음 ·
//    메르 렌즈 발동 사슬 좁은 화면 2줄(넓은 화면 3줄) + 나머지는 전이 경로 맵 안내(#41)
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

async function open(q, { w = 1440, mutate, init, clock, offline } = {}) {
  const ctx = await browser.newContext({ viewport: { width: w, height: w < 500 ? 844 : 900 }, locale: 'ko-KR', timezoneId: 'Asia/Seoul' });
  await ctx.addInitScript(() => {
    try { sessionStorage.setItem('econLockOk_v1', '1'); sessionStorage.setItem('econLockAt_v1', String(Date.now())); } catch (_) {}
  });
  if (init) await ctx.addInitScript(init);
  const page = await ctx.newPage();
  if (clock) await page.clock.install({ time: clock });
  // offline: 이 서버 · 글꼴 · 라이브러리 CDN 밖은 끊는다 — 실시간 보강을 켠 시험이 Worker · 공개 프록시를 부르지 않고,
  // 실시간 조회가 실패한 경우(값은 data.json 그대로)를 그대로 재현한다.
  if (offline) await page.route(u => !u.href.startsWith(BASE) && !/jsdelivr|cdnjs|unpkg|fonts\./.test(u.href), r => r.abort());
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
  // 실시간 환율 보강(브라우저 기본 켬)이 실패해도 「—」 가 「▲ 0.00%」 상승색으로 바뀌지 않는다 — 보강은 webdriver 에서 꺼지므로
  // 켜고(localStorage realtimeBoost) 밖 주소를 끊은 채 loadRealtimeFx 를 직접 부른다.
  {
    const { ctx, page, errs } = await open('p=dashboard', { mutate, offline: true, init: () => { try { localStorage.setItem('realtimeBoost', '1'); } catch (_) {} } });
    const r = await page.evaluate(async () => {
      const n = await loadRealtimeFx();
      const k = document.getElementById('kpi-fx-chg');
      const tick = [...document.querySelectorAll('#ticker .ticker-item')].filter(a => /USD\/KRW|EUR\/KRW|원·달러|유로/.test(a.innerText))
        .map(a => ({ t: a.innerText.replace(/\s+/g, ' '), st: (a.children[2] && a.children[2].getAttribute('style')) || '' }));
      return { n, kpi: k ? { cls: k.className, t: k.textContent } : null, tick };
    });
    if (r.n !== 0) bad.push(`실시간 환율 경우: 밖 주소를 끊었는데 ${r.n}개 갱신됨(재현 실패)`);
    if (!r.kpi || /up-txt|down-txt/.test(r.kpi.cls) || /▲|▼/.test(r.kpi.t)) bad.push(`실시간 환율 실패 뒤 KPI 등락: ${JSON.stringify(r.kpi)}`);
    if (!r.tick.length) bad.push('실시간 환율 경우: 티커에 환율 칸 없음');
    for (const x of r.tick) if (/[+▲▼]\s?0\.00|▲|▼/.test(x.t) || /--c-up|--c-down/.test(x.st)) bad.push(`실시간 환율 실패 뒤 티커: ${x.t} [${x.st}]`);
    if (errs.length) bad.push(`실시간 환율 경우 콘솔 오류 ${errs[0]}`);
    await ctx.close();
  }
  // 홈 메인 차트 머리 — 등락을 아는 지수(상하이)를 고른 뒤 모르는 지수(S&P 500)를 고르면 앞 지수의 등락이 남지 않는다.
  {
    const { ctx, page, errs } = await open('p=dashboard', { mutate });
    const r = await page.evaluate(() => {
      const at = n => globalIndices.findIndex(g => g.name === n);
      const head = () => { const e = document.getElementById('mainChartChangeVal'); return { cls: e.className, t: e.textContent }; };
      selectGlobalIndex(at('상하이')); const a = head();
      selectGlobalIndex(at('S&P 500')); const b = head();
      return { a, b };
    });
    if (!/▲|▼/.test(r.a.t)) bad.push(`메인 차트 머리 경우: 상하이 등락이 숫자가 아님(재현 실패) ${r.a.t}`);
    if (/▲|▼/.test(r.b.t) || /up-txt|down-txt/.test(r.b.cls)) bad.push(`등락 모르는 S&P 500 머리에 앞 지수 등락이 남음: ${r.b.t} [${r.b.cls}]`);
    if (!/12\/1\d 기준/.test(r.b.t)) bad.push(`등락 모르는 S&P 500 머리에 기준일 없음: ${r.b.t}`);
    if (errs.length) bad.push(`메인 차트 경우 콘솔 오류 ${errs[0]}`);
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

// ── L4 #35 · #37 ─────────────────────────────────────────────────────────
if (want('L4')) {
  const bad = [];
  const CCS = ['kr', 'us', 'eu', 'cn', 'jp', 'de', 'uk'];
  for (const theme of ['light', 'dark']) {
    const { ctx, page, errs } = await open('p=macro', {
      init: `(() => { try { localStorage.setItem('econ_theme', '${theme}'); } catch (_) {}
        const orig = CanvasRenderingContext2D.prototype.fillText;
        window.__ft = [];
        CanvasRenderingContext2D.prototype.fillText = function (t, x, y, m) {
          // 값 레이블만 — 점 위 가운데(baseline bottom)에 숫자. 축 눈금(baseline middle)은 뺀다
          if (this.canvas && this.canvas.id === 'tradeMacro' && this.textBaseline === 'bottom' && /^-?[0-9.,]+$/.test(String(t))) window.__ft.push({ fill: String(this.fillStyle), font: this.font });
          return orig.call(this, t, x, y, m);
        };
      })()`,
    });
    for (const cc of CCS) {
      await page.evaluate(cc => { const b = [...document.querySelectorAll('#macroCountryTabs .tab-btn')].find(x => (x.getAttribute('onclick') || '').includes(`'${cc}'`)); if (b) b.click(); window.__ft = []; }, cc);
      await page.waitForTimeout(700);
      const r = await page.evaluate(() => {
        const mc = document.getElementById('macroContent');
        const val = v => (v && typeof v === 'object') ? v.y : v;
        const zero = [...mc.querySelectorAll('canvas')].filter(c => { const ch = Chart.getChart(c); return ch && !ch.data.datasets.some(ds => (ds.data || []).some(v => val(v) != null)); }).map(c => c.id);
        const empties = [...mc.querySelectorAll('.econ-chart-empty')].map(e => e.dataset.chart + ':' + e.textContent.trim());
        const tc = getThemeColors();
        return { zero, empties, canvases: [...mc.querySelectorAll('canvas')].map(c => c.id), ft: window.__ft.slice(0, 3), txt: tc.txt,
          xs: (() => { const e = document.createElement('span'); e.style.fontSize = 'var(--font-size-xs)'; document.body.appendChild(e); const v = parseFloat(getComputedStyle(e).fontSize); e.remove(); return v; })() };
      });
      if (r.zero.length) bad.push(`${theme} ${cc} 값 없는 빈 축 차트: ${r.zero.join(',')}`);
      for (const e of r.empties) if (!/:자료 없음 — \S/.test(e)) bad.push(`${theme} ${cc} 빈 차트 줄이 「자료 없음 — 이유」가 아님: ${e}`);
      if (cc !== 'kr' && !r.empties.some(e => e.startsWith('tradeMacro:자료 없음 — ') && e.includes('수출은 수집하지 않습니다'))) bad.push(`${theme} ${cc} 수출 「수집하지 않습니다」 줄 없음: ${r.empties.join(' | ')}`);
      if (cc === 'cn' && !r.empties.some(e => e.includes('중국 실업률은 수집하지 않습니다'))) bad.push(`${theme} cn 실업률 줄 없음: ${r.empties.join(' | ')}`);
      if (cc === 'kr') {
        if (!r.canvases.includes('tradeMacro')) bad.push(`${theme} kr 수출 차트가 없음`);
        else if (!r.ft.length) bad.push(`${theme} kr 수출 값 레이블이 안 그려짐`);
        for (const f of r.ft) {
          if (f.fill.toLowerCase() !== String(r.txt).toLowerCase()) bad.push(`${theme} 수출 값 레이블 색 ${f.fill} ≠ 테마 글자색 ${r.txt}`);
          if (!/^(400|500|700|normal|bold) /.test(f.font) && !/^\d+px/.test(f.font)) bad.push(`${theme} 수출 값 레이블 굵기 규격 밖: ${f.font}`);
          if (!f.font.includes(`${r.xs}px`)) bad.push(`${theme} 수출 값 레이블 크기가 토큰(--font-size-xs ${r.xs}px)이 아님: ${f.font}`);
        }
      }
    }
    if (errs.length) bad.push(`${theme} 콘솔 오류 ${errs[0]}`);
    await ctx.close();
  }
  report('L4', '거시 빈 차트 「자료 없음 — 이유」 · 수출 값 레이블 토큰색 (#35 · #37)', [...new Set(bad)]);
}

// ── L5 #36 ───────────────────────────────────────────────────────────────
if (want('L5')) {
  const bad = [];
  for (const w of [1440, 390]) {
    const { ctx, page, errs } = await open('p=macro', { w });
    await page.evaluate(() => { econFoldToggle('macroFolds', 'all', true); setMacroCatFilter('all'); macroShowAllCards(); });
    await page.waitForTimeout(1200);
    const groups = await page.evaluate(() => {
      const flag = t => (String(t).match(/^\p{RI}{2}/u) || [''])[0];
      return [...document.querySelectorAll('#macroIndCardsRoot .g-2')].map(g => {
        const cells = [...g.children].filter(c => c.matches('button.econ-inner'));
        if (cells.length < 2) return null;
        const head = g.previousElementSibling ? g.previousElementSibling.textContent.replace(/\s+/g, ' ').trim() : '';
        const names = cells.map(c => (c.querySelector('span') || c).textContent.trim());
        return { head, names, flags: names.map(flag) };
      }).filter(Boolean);
    });
    if (!groups.length) bad.push(`${w} 묶음을 못 찾음(접힘이 안 열렸나)`);
    let repeated = 0;
    for (const g of groups) {
      const uniq = new Set(g.flags).size;
      const m = g.head.match(/· (\d+)개국/);
      if (!m) { bad.push(`${w} 묶음 머리에 나라 수 없음: ${g.head}`); continue; }
      if (+m[1] !== uniq) bad.push(`${w} 「${g.head}」 — 국기는 ${uniq}종인데 ${m[1]}개국으로 셈`);
      if (uniq < g.flags.length) {
        repeated++;
        if (!g.head.includes(`지표 ${g.names.length}개`)) bad.push(`${w} 「${g.head}」 — 지표 수가 머리에 없음`);
        if (g.names.some((n, i) => n === g.flags[i])) bad.push(`${w} 「${g.head}」 — 같은 국기 칸에 지표 이름이 없음: ${g.names.join(' / ')}`);
        if (new Set(g.names).size < g.names.length) bad.push(`${w} 「${g.head}」 — 칸 이름이 겹침: ${g.names.join(' / ')}`);
      } else if (g.names.some((n, i) => n !== g.flags[i])) bad.push(`${w} 「${g.head}」 — 나라가 다 다른 묶음은 국기만: ${g.names.join(' / ')}`);
    }
    if (!repeated) bad.push(`${w} 같은 나라가 두 번 서는 묶음이 없다 — 시험 자료가 바뀌었으면 이 기준을 고칠 것`);
    if (errs.length) bad.push(`${w} 콘솔 오류 ${errs[0]}`);
    await ctx.close();
  }
  report('L5', '거시 묶음 나라 수 = 고유 국기 · 겹치는 칸 지표 이름 (#36)', [...new Set(bad)]);
}

// ── L6 #39 ───────────────────────────────────────────────────────────────
if (want('L6')) {
  const bad = [];
  const KST_AM = '2026-12-12T08:00:00+09:00';        // = 2026-12-11T23:00Z — UTC 로 세면 「오늘」이 12-11
  const evs = [
    { name: '시험 일정 어제', iso: '2026-12-11T10:00:00+09:00', date: '2026-12-11', dt: '12/11 10:00', stars: 2 },
    { name: '시험 일정 오늘', iso: '2026-12-12T22:30:00+09:00', date: '2026-12-12', dt: '12/12 22:30', stars: 2 },
  ];
  {
    const { ctx, page, errs } = await open('p=dashboard', { clock: KST_AM, mutate: d => { d.economicCalendar = { ...(d.economicCalendar || {}), events: evs }; } });
    const today = await page.evaluate(() => typeof kstToday === 'function' ? kstToday() : '(kstToday 없음)');
    if (today !== '2026-12-12') bad.push(`kstToday() = ${today}, 한국 날짜 2026-12-12 이어야`);
    await page.click('#econRail .econ-rail__btn[data-rail="cal"]');
    await page.waitForTimeout(500);
    const txt = await page.evaluate(() => (document.getElementById('econRailPanel') || {}).textContent || '');
    if (!txt.includes('시험 일정 오늘')) bad.push(`오른쪽 「오늘 일정」에 오늘 일정이 없음: ${txt.slice(0, 120)}`);
    if (txt.includes('시험 일정 어제')) bad.push('오른쪽 「오늘 일정」에 한국 날짜로 어제인 일정이 섞임(UTC 날짜로 셈)');
    if (errs.length) bad.push(`콘솔 오류 ${errs[0]}`);
    await ctx.close();
  }
  {
    const { ctx, page, errs } = await open('p=portfolio', { clock: KST_AM });
    await page.evaluate(() => { try { pfRiskRender(); } catch (_) {} });
    await page.waitForTimeout(500);
    const v = await page.evaluate(() => { const e = document.getElementById('pfLedDate'); return e ? e.value : null; });
    if (v == null) bad.push('입출금 기록 날짜 칸(#pfLedDate)을 못 찾음');
    else if (v !== '2026-12-12') bad.push(`입출금 기본 날짜 ${v} — 한국 날짜 2026-12-12 이어야`);
    if (errs.length) bad.push(`portfolio 콘솔 오류 ${errs[0]}`);
    await ctx.close();
  }
  report('L6', '한국 아침에도 「오늘」 = 한국 날짜 (#39)', bad);
}

// ── L7 #41 ───────────────────────────────────────────────────────────────
if (want('L7')) {
  const bad = [];
  {
    const { ctx, page, errs } = await open('p=market&t=commodity', { w: 390 });
    const r = await page.evaluate(() => {
      const t = document.getElementById('marketMainTabs'), a = document.getElementById('naverMarketLink');
      const tab = t && t.querySelector('[role="tab"], .tab-btn');
      const lead = document.querySelector('.page.active .econ-lead--page');
      return {
        h: t ? Math.round(t.getBoundingClientRect().height) : null,
        dy: (a && tab) ? Math.round(Math.abs(a.getBoundingClientRect().top + a.getBoundingClientRect().height / 2 - (tab.getBoundingClientRect().top + tab.getBoundingClientRect().height / 2))) : null,
        lead: lead ? lead.textContent : '',
      };
    });
    if (r.h == null) bad.push('시장 지표 탭 줄(#marketMainTabs)을 못 찾음');
    else if (r.dy == null || r.dy > 8) bad.push(`390 에서 「네이버 시장지표」 링크가 탭과 다른 줄(세로 차 ${r.dy}px, 줄 높이 ${r.h}px)`);
    if (/아래 엘니뇨·라니냐 카드/.test(r.lead)) bad.push(`원자재 결론 줄에 「아래 카드」 꼬리가 돌아옴: ${r.lead.slice(0, 90)}`);
    if (errs.length) bad.push(`commodity 콘솔 오류 ${errs[0]}`);
    await ctx.close();
  }
  for (const [w, cap] of [[390, 2], [1440, 3]]) {
    const { ctx, page, errs } = await open('p=merlens', { w });
    await page.waitForSelector('#merlensChain h4', { timeout: 30000 }).catch(() => {});
    const r = await page.evaluate(() => {
      const box = document.getElementById('merlensChain');
      if (!box) return null;
      const head = (box.querySelector('h4') || {}).textContent || '';
      const m = head.match(/발동 중인 전이 경로 ([0-9]+)개/);
      return { n: box.querySelectorAll('.econ-chain').length, hot: m ? +m[1] : 0, rest: /나머지 전이 경로/.test(box.textContent) };
    });
    if (!r) bad.push(`${w} 메르 렌즈 사슬 칸(#merlensChain)을 못 찾음`);
    else {
      if (r.n > cap) bad.push(`${w} 발동 사슬 ${r.n}줄 — 상한 ${cap}`);
      if (r.hot > r.n && !r.rest) bad.push(`${w} 발동 ${r.hot}개 중 ${r.n}줄만 폈는데 「나머지 전이 경로」 안내가 없음`);
      if (w === 1440 && r.hot >= 3 && r.n < 2) bad.push(`1440 발동 ${r.hot}개인데 사슬이 ${r.n}줄 — 넓은 화면까지 줄었다`);
    }
    if (errs.length) bad.push(`${w} merlens 콘솔 오류 ${errs[0]}`);
    await ctx.close();
  }
  report('L7', '390 화면 길이 원인(탭 줄 · 결론 줄 꼬리 · 사슬 수) (#41)', bad);
}

await browser.close();
console.log(failed ? `\n${failed}개 기준 실패` : '\n전부 통과');
process.exit(failed ? 1 : 0);
