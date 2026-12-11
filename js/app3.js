// ════════════════════════════════════════════════════════════════════════════
// 대시보드 확장 기능 모음
//  · 🤖 오늘의 매크로 3줄 요약 배너 (Task 4.2 — scripts/ai_briefing.py 산출물 렌더)
//  · 경제 캘린더 ★★★ 이벤트 발표 알림 (Task 2.3 — Notification API)
//  · 🔀 이중축 지표 비교 차트 (Task 3.1)
//  · ↕ 대시보드 홈 위젯 드래그 정렬 (Task 2.2 — localStorage 저장)
// ════════════════════════════════════════════════════════════════════════════

// ── 공통: 인페이지 토스트 ───────────────────────────────────────────────────
// 정의는 index.html <head> 의 window.showToast 하나뿐이다(다형 시그니처·하단 중앙·
// #toastHost·.toast CSS). 여기 있던 두 번째 정의가 그것을 덮어 showToast(msg,'ok')
// 호출 3곳이 즉시 사라지고 .toast 규칙이 죽은 코드였다 — 제거했다.

// ── 🤖 오늘의 매크로 3줄 요약 배너 ─────────────────────────────────────────
function renderAiBriefing(b) {
  const box = document.getElementById('aiBriefingBanner');
  if(!box) return;
  const lines = (b && Array.isArray(b.lines)) ? b.lines.filter(s => s && String(s).trim()) : [];
  if(!lines.length) { box.hidden = true; return; }
  document.getElementById('aiBriefingLines').innerHTML = lines.slice(0, 3).map((s, i) =>
    `<span class="ai-brief-line"><span class="ai-brief-line__no">${i + 1}</span><span style="min-width:0;">${escapeHtml(String(s))}</span></span>`).join('');
  const srcLabel = b.source === 'rule' ? '규칙 기반 요약'
                 : b.source === 'client-rule' ? '실시간 규칙 요약'
                 : (b.source === 'gemini' ? 'Gemini' : b.source === 'openai' ? 'OpenAI' : 'AI');
  // 면책 상시 노출 + 생성일이 오늘(KST)이 아니면 스테일 경고 — 파이프라인이 며칠 멈춰도
  // 이전 날짜 요약이 '오늘의' 제목으로 최신처럼 보이는 문제 방지.
  const _kstToday = new Date(Date.now() + 9*36e5).toISOString().slice(0,10);
  const _isOld = typeof b.date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(b.date) && b.date < _kstToday;
  // 생성 시각까지 표기 — 요약 속 수치는 이 시점의 스냅샷이라 실시간 KPI 와 다를 수 있다.
  // (첫 화면에서 KOSPI 가 요약/칩/티커 세 값으로 다르게 보이던 혼란의 표기 해소 — 감사 A3)
  let _asofTxt = String(b.date || '');
  if(typeof b.generatedAt === 'string' && b.generatedAt.length >= 16) {
    const _t = b.generatedAt.slice(11, 16);
    if(/^\d{2}:\d{2}$/.test(_t)) _asofTxt += ` ${_t}`;
  }
  document.getElementById('aiBriefingMeta').innerHTML =
    (_isOld ? `<span style="color:var(--c-warn);font-weight:var(--font-weight-semibold);">${escapeHtml(_asofTxt)} 생성 (오늘 아님)</span>` : escapeHtml(_asofTxt))
    + ` 기준 스냅샷 · ${srcLabel} · 참고용, 투자 조언 아님`;
  // 스테일이면 Callout tone 을 magic → warning 으로. 색 하나가 아니라 톤 전체가 바뀐다.
  const callout = document.getElementById('aiBriefingCallout');
  if(callout) {
    const from = _isOld ? 'magic' : 'warning', to = _isOld ? 'warning' : 'magic';
    ['root', 'title', 'description'].forEach(part => {
      const el = part === 'root' ? callout : callout.querySelector('.seed-callout__' + part);
      if(!el) return;
      el.classList.remove('seed-callout__' + part + '--tone_' + from);
      el.classList.add('seed-callout__' + part + '--tone_' + to);
    });
  }
  box.hidden = false;
}

// 3줄 요약을 '지금 화면의 최신 값'으로 직접 조립 — scripts/ai_briefing.py 의 규칙 기반
// 라인과 동일한 구성. 서버 요약은 GitHub Actions 주기에만 갱신되어, 새로고침을 눌러도
// 수치가 그대로인 문제(클라이언트 실시간 보강값 미반영)를 해소한다.
function composeClientBriefingLines() {
  const d = (typeof _latestDataForIndicators !== 'undefined' && _latestDataForIndicators) ? _latestDataForIndicators : {};
  const idx = d.indices || {}, fx = d.fx || {}, com = d.commodities || {};
  const eiUs = (d.economicIndicators || {}).us || {};
  // 티커와 같은 자릿수 표를 본다 — 종전엔 여기만 trailing zero 를 지워서
  // 원/달러가 티커 1,385.00 / 요약 1,385 로 갈렸다.
  const num = (v, kind) => _bsNum(v, kind);
  const chg = v => (typeof fmtChgText === 'function') ? fmtChgText(v)
    : ((v == null || isNaN(+v)) ? '—' : `${+v >= 0 ? '▲' : '▼'} ${Math.abs(+v).toFixed(2)}%`);
  const k = idx.KOSPI || {}, s = idx.SP500 || {}, n = idx.NASDAQ || {};
  const line1 = `증시. KOSPI ${num(k.price,'index')} (${chg(k.change)}), S&P500 ${num(s.price,'index')} (${chg(s.change)}), 나스닥 ${num(n.price,'index')} (${chg(n.change)})`;
  const u = fx.USDKRW || {};
  let line2 = `환율·금리. 원·달러 ${num(u.rate,'fx')}원 (${chg(u.change)})`;
  const ff = eiUs.ff_rate && eiUs.ff_rate.value;
  const vix = eiUs.vix && eiUs.vix.value;
  if(ff != null) line2 += `, 미국 기준금리 ${num(ff,'rate')}%`;
  if(vix != null) line2 += `, VIX ${num(vix,'ratio')}`;
  const w = com.WTI || {}, g = com.Gold || {};
  let line3 = `원자재·심리. WTI $${num(w.price,'oil')} (${chg(w.change)}), 금 $${num(g.price,'gold')} (${chg(g.change)})`;
  const fg = (d.sentiment || {}).fear_greed || {};
  if(fg.value != null) line3 += `, 공포·탐욕 ${num(fg.value, 'count')}(${fg.rating || '—'})`;
  return [line1, line2, line3];
}

// 3줄 요약 전용 새로고침 — data.json 재페치(최대 10초 대기) 후 클라이언트에서 즉시 재조립.
// 항상 짧게 종료되므로 '⟳ 갱신중…' 고착이 없다.
async function refreshAiBriefing(btn) {
  _refreshFeedback(btn, 'loading');
  try {
    await Promise.race([
      (typeof loadRealData === 'function' ? loadRealData() : Promise.resolve()).catch(() => {}),
      new Promise(res => setTimeout(res, 10000)),
    ]);
    const lines = composeClientBriefingLines();
    renderAiBriefing({ date: new Date().toISOString().slice(0, 10), lines, source: 'client-rule' });
    _refreshFeedback(btn, 'success', '요약 갱신');
  } catch(_) {
    _refreshFeedback(btn, 'error', '갱신 실패');
  }
}

// ── 시장 리스크 신호등 + 오늘의 브리핑 스트립 ─────────────────────────
// 8개 구성 지표를 0~100 위험 점수로 합성 — 고정 임계값 대신 각 지표의 자기 이력
// 백분위(가용 창 기준)를 사용해 수집 소스의 척도 변화에 강건하다. 결측 지표는
// 가중치 재정규화로 제외 (VKOSPI 는 이력 30일·척도 비표준이라 산식에서 의도적 제외).
let _riskLast = null;

function _pctRank(vals, cur) {
  const v = vals.filter(Number.isFinite);
  if(!v.length || !Number.isFinite(cur)) return null;
  return 100 * v.filter(x => x <= cur).length / v.length;
}
// 20일 실현변동성(연율화 %) 롤링 시계열 — 마지막 원소가 현재 값
function _rollingVol20(closes) {
  const c = closes.filter(Number.isFinite);
  if(c.length < 60) return null;
  const rets = [];
  for(let i = 1; i < c.length; i++) { if(c[i] > 0 && c[i-1] > 0) rets.push(Math.log(c[i] / c[i-1])); }
  const win = 20, out = [];
  for(let i = win; i <= rets.length; i++) {
    const w = rets.slice(i - win, i), m = w.reduce((a, b) => a + b, 0) / win;
    const sd = Math.sqrt(w.reduce((a, r) => a + (r - m) ** 2, 0) / (win - 1));
    out.push(sd * Math.sqrt(252) * 100);
  }
  return out.length ? out : null;
}
function _histVals(h) { return Object.values(h || {}).map(Number).filter(Number.isFinite); }

function computeRiskScore(d) {
  if(!d) return null;
  const clamp = x => Math.max(0, Math.min(100, x));
  const comps = [];
  const add = (name, raw, fmt, score, w, win) => {
    if(score != null && Number.isFinite(score)) comps.push({ name, raw, fmt, score: clamp(score), w, win });
  };
  const eiUs = (d.economicIndicators || {}).us || {};
  const sent = d.sentiment || {};
  try { const v = eiUs.vix;
        if(v && v.value != null) add('VIX (미국 주식 변동성)', +v.value, (+v.value).toFixed(1), _pctRank(_histVals(v.history), +v.value), 0.15, '5년 백분위'); } catch(_) {}
  try { const rv = _rollingVol20(((d.history || {}).indices || {}).KOSPI ? d.history.indices.KOSPI.map(p => +p.close) : []);
        if(rv) add('KOSPI 20일 실현변동성', rv[rv.length-1], rv[rv.length-1].toFixed(1) + '%', _pctRank(rv, rv[rv.length-1]), 0.20, '5년 백분위'); } catch(_) {}
  try { const fg = sent.fear_greed;
        if(fg && fg.value != null) add('공포·탐욕 지수 (역방향)', +fg.value, (+fg.value).toFixed(0) + ' (' + (fg.rating || '—') + ')', 100 - (+fg.value), 0.15, '0~100 원척도'); } catch(_) {}
  try { const m = sent.move;
        if(m && m.value != null) add('MOVE (미 채권 변동성)', +m.value, (+m.value).toFixed(1), _pctRank(_histVals(m.history), +m.value), 0.10, '2년 백분위'); } catch(_) {}
  try { const yk = d.yieldCurve && d.yieldCurve.kr;
        const aa = yk && yk.corp && yk.corp.corp3yAA && yk.corp.corp3yAA.current;
        const ktb3 = yk && Array.isArray(yk.current) ? yk.current[4] : null;   // slot4 = 국고 3Y
        const sp = (aa != null && ktb3 != null) ? (+aa - +ktb3) : null;
        if(sp != null && Number.isFinite(sp)) add('한국 신용스프레드 (회사채AA- − 국고3Y)', sp, sp.toFixed(2) + '%p', (sp - 0.3) / 1.5 * 100, 0.15, '고정구간 0.3~1.8%p'); } catch(_) {}
  try { const yu = d.yieldCurve && d.yieldCurve.us;
        const slope = (yu && Array.isArray(yu.current) && yu.current[7] != null && yu.current[4] != null) ? (+yu.current[7] - +yu.current[4]) : null;
        if(slope != null && Number.isFinite(slope)) add('미국 10년−2년 기울기', slope, (slope >= 0 ? '+' : '') + slope.toFixed(2) + '%p', (1.0 - slope) / 2.0 * 100, 0.10, '고정구간 ±1.0%p'); } catch(_) {}
  try { const rv = _rollingVol20(((d.history || {}).fx || {}).USDKRW ? d.history.fx.USDKRW.map(p => +p.close) : []);
        if(rv) add('원·달러 20일 실현변동성', rv[rv.length-1], rv[rv.length-1].toFixed(1) + '%', _pctRank(rv, rv[rv.length-1]), 0.10, '5년 백분위'); } catch(_) {}
  try { const hy = eiUs.hy_spread;
        if(hy && hy.value != null) add('미 하이일드 스프레드', +hy.value, (+hy.value).toFixed(2) + '%p', _pctRank(_histVals(hy.history), +hy.value), 0.05, '3년 백분위'); } catch(_) {}
  if(!comps.length) return null;
  const wSum = comps.reduce((a, c) => a + c.w, 0);
  const score = Math.round(comps.reduce((a, c) => a + c.score * c.w, 0) / wSum * 10) / 10;
  const light = score < 35 ? 'g' : score <= 65 ? 'y' : 'r';
  return { score, light, comps };
}

const _RISK_LABELS = { g: '안정', y: '주의', r: '경계' };
const _RISK_DESC = {
  g: '시장 안정: 위험선호 국면', y: '중립·주의: 일부 위험 신호 감지', r: '경계: 복수 지표가 위험 신호',
};

function renderRiskLight(d) {
  const dot = document.getElementById('riskDot'), lbl = document.getElementById('riskLabel'), chip = document.getElementById('riskLightChip');
  if(!dot || !lbl) return;
  const r = computeRiskScore(d);
  _riskLast = r;
  if(!r) { dot.className = 'risk-dot'; lbl.textContent = '—'; return; }
  dot.className = 'risk-dot ' + r.light;
  lbl.textContent = `${_RISK_LABELS[r.light]} ${Math.round(r.score)}`;
  // Callout tone = 신호등 색. 점(fg-*)은 그대로 두고 면 톤만 바꾼다.
  if(chip) {
    const TONE = { g: 'positive', y: 'warning', r: 'critical' };
    const want = TONE[r.light] || 'neutral';
    ['root', 'title', 'description'].forEach(part => {
      const el = part === 'root' ? chip : chip.querySelector('.seed-callout__' + part);
      if(!el) return;
      ['neutral', 'positive', 'warning', 'critical'].forEach(t =>
        el.classList.remove('seed-callout__' + part + '--tone_' + t));
      el.classList.add('seed-callout__' + part + '--tone_' + want);
    });
  }
  if(chip) {
    chip.title = `${_RISK_DESC[r.light]} · 종합 ${r.score}점 (0 안정 ~ 100 위험). 누르면 산출 근거`;
    chip.setAttribute('aria-label', `시장 리스크 신호등: 현재 ${_RISK_LABELS[r.light]}, 종합 ${Math.round(r.score)}점. 누르면 산출 근거를 표시합니다`);
  }
  // 메르 리스크 렌즈 칩(P4-2, app7.js) — 시장 실측 신호등과 병렬 표기, 합산하지 않는다.
  try { if(typeof _merRenderMriChip === 'function') _merRenderMriChip(); } catch(_) {}
}

function showRiskDetail() {
  if(!_riskLast || !_riskLast.comps || !_riskLast.comps.length) {
    showToast('리스크 점수를 계산할 데이터가 아직 없습니다.', 4000);
    return;
  }
  const r = _riskLast;
  // 점 색은 .risk-dot CSS 클래스 재사용 — 색상관습 토글과 무관한 고정 의미색 유지
  const dot = (st, sz) => `<span class="risk-dot ${st}" style="display:inline-block;width:${sz}px;height:${sz}px;margin-right:5px;"></span>`;
  const td = 'padding:5px 8px;border-bottom:1px solid var(--c-border-weak,var(--c-border));font-size:11.5px;';
  const rows = r.comps.map(c => {
    const st = c.score < 35 ? 'g' : c.score <= 65 ? 'y' : 'r';
    return `<tr>
      <td style="${td}">${c.name}</td>
      <td style="${td}text-align:right;font-family:var(--font-num);">${c.fmt}</td>
      <td style="${td}text-align:right;">${dot(st, 8)}${Math.round(c.score)}</td>
      <td style="${td}color:var(--c-txt-dim);">${c.win}</td>
      <td style="${td}text-align:right;color:var(--c-txt-dim);">${Math.round(c.w * 100)}%</td>
    </tr>`;
  }).join('');
  openInfoModal('시장 리스크 신호등',
    `${dot(r.light, 9)}종합 <b>${r.score}점</b> · ${_RISK_DESC[r.light]}`,
    `<table class="econ-table" style="margin-bottom:10px;">
       <thead><tr>
         <th style="${td}text-align:left;color:var(--c-txt-dim);font-weight:var(--font-weight-semibold);">구성 지표</th>
         <th style="${td}text-align:right;color:var(--c-txt-dim);font-weight:var(--font-weight-semibold);">현재값</th>
         <th style="${td}text-align:right;color:var(--c-txt-dim);font-weight:var(--font-weight-semibold);">위험점수</th>
         <th style="${td}text-align:left;color:var(--c-txt-dim);font-weight:var(--font-weight-semibold);">정규화 기준</th>
         <th style="${td}text-align:right;color:var(--c-txt-dim);font-weight:var(--font-weight-semibold);">가중치</th>
       </tr></thead><tbody>${rows}</tbody></table>
     <div style="font-size:10.5px;color:var(--c-txt-dim);line-height:1.6;">
       각 지표를 자기 이력 백분위(또는 고정구간)로 0~100 위험점수화한 뒤 가중 평균합니다.
       결측 지표는 가중치를 재정규화해 제외합니다. 판정: 35 미만 🟢 안정 · 35~65 🟡 주의 · 65 초과 🔴 경계.<br>
       ※ VKOSPI 는 수집 이력이 짧아(30일) 산식에서 제외. 시장 분위기 카드에서 참고용으로 확인하세요. 본 점수는 투자 조언이 아닙니다.
     </div>`);
}

// ── 오늘의 브리핑 스트립 ────────────────────────────────────────────────
// 자릿수는 app1 의 INDICATOR_DECIMALS 가 정한다(단일 원천). app1 이 아직 없으면
// 종전 동작으로 떨어진다 — 로더가 파일별 독립 스크립트라 순서를 가정하지 않는다.
function _bsNum(v, kind) {
  if (typeof fmtIndicator === 'function') return fmtIndicator(v, kind);
  return (v == null || isNaN(+v)) ? '—' : (+v).toLocaleString('ko-KR', { maximumFractionDigits: 2 });
}
function _bsChgHtml(v) {
  if(v == null || isNaN(+v)) return '';
  // 표기 규칙은 app1 의 fmtChgText 가 정한다(방향은 ▲▼ 하나만). 없으면 종전 동작.
  const body = (typeof fmtChgText === 'function')
    ? fmtChgText(v)
    : `${+v >= 0 ? '▲' : '▼'} ${Math.abs(+v).toFixed(2)}%`;
  return `<span class="${+v >= 0 ? 'up-txt' : 'down-txt'}" style="font-size:var(--font-size-sm);">${body}</span>`;
}
// 다음 예정 이벤트 — 서버 병합 포함 calEvents 에서 실적(act) 없는 미래 이벤트 중 가장 임박한 것.
// 동일 날짜에 여러 건이면 중요도(★) 높은 쪽 우선.
function _bsNextEvent() {
  if(typeof calEvents === 'undefined' || !Array.isArray(calEvents)) return null;
  const now = new Date();
  const cands = [];
  calEvents.forEach(e => {
    if(!e || !e.name || (e.act && String(e.act).trim())) return;
    let ms = null;
    const m = String(e.dt || '').match(/(\d{2})\.(\d{2})(?:\s+(\d{2}):(\d{2}))?/);
    if(e.iso && /^\d{4}-\d{2}-\d{2}$/.test(e.iso)) {
      ms = new Date(e.iso + 'T' + (m && m[3] ? `${m[3]}:${m[4]}` : '23:59') + ':00').getTime();
    } else if(m) {
      const yr = now.getFullYear(), mo = parseInt(m[1], 10);
      // 연말 경계: 현재 11~12월인데 이벤트가 1~2월이면 익년으로 해석
      const y2 = (now.getMonth() + 1 >= 11 && mo <= 2) ? yr + 1 : yr;
      ms = new Date(y2, mo - 1, parseInt(m[2], 10), m[3] ? parseInt(m[3], 10) : 23, m[4] ? parseInt(m[4], 10) : 59).getTime();
    }
    if(ms != null && ms >= now.getTime() - 6 * 3600 * 1000) cands.push({ e, ms });
  });
  if(!cands.length) return null;
  cands.sort((a, b) => a.ms - b.ms);
  const firstDay = new Date(cands[0].ms).toDateString();
  const sameDay = cands.filter(c => new Date(c.ms).toDateString() === firstDay);
  sameDay.sort((a, b) => (b.e.stars || 0) - (a.e.stars || 0) || a.ms - b.ms);
  return sameDay[0];
}

function renderBriefStrip(d) {
  const host = document.getElementById('briefChips');
  if(!host || !d) return;
  const chips = [];
  // 칩 = seed-chip(outlineWeak·small). 복합 클래스 3개가 다 필요하다 —
  // --size_small(높이) + --size_small-layout_withText(min-width) + __label--size_small.
  const CHIP = 'seed-chip__root seed-chip__root--variant_outlineWeak seed-chip__root--size_small seed-chip__root--size_small-layout_withText brief-chip';
  const CHIP_LBL = 'seed-chip__label seed-chip__label--size_small seed-chip__label--variant_outlineWeak';
  // 화면을 옮기는 칩은 링크로 낸다(기획 2026-09-21 C11) — 버튼이면 새 탭·주소 복사가 안 된다.
  // 같은 자리에서 패널만 여는 칩(showSentimentDetail 등)은 버튼 그대로다.
  const chip = (onclick, lbl, valHtml, title, aria) => {
    // 화면을 옮기는 두 어법 — showPage('x') 와 navigateToDetail('x')(= market 화면의 해당 탭).
    const m = /^showPage\('([a-z]+)'/.exec(onclick || '')
           || (/^navigateToDetail\(/.test(onclick || '') ? [null, 'market'] : null);
    const inner = `<span class="${CHIP_LBL}"><span class="brief-lbl">${lbl}</span>${valHtml}</span>`;
    const attrs = `class="${CHIP}" title="${escapeHtml(title || '')}" aria-label="${escapeHtml(aria || title || lbl)}"`;
    chips.push(m
      ? `<a href="?p=${m[1]}" ${attrs} onclick="${onclick};return false;">${inner}</a>`
      : `<button type="button" ${attrs} onclick="${onclick}">${inner}</button>`);
  };
  // 데이터 신선도 칩 — 사이드바가 오프캔버스인 모바일에서도 "이 숫자가 언제 것인지" 노출
  try {
    const ts = window._lastServerDataTs || d.lastUpdated || window._lastRealDataTs;
    if(ts) {
      const ageH = (Date.now() - new Date(ts).getTime()) / 36e5;
      if(isFinite(ageH) && ageH >= 0) {
        // 신선도는 '지속 상태'라 Badge 다(Snackbar 금지). 라벨 ≤10자.
        const rel = ageH < 1 ? Math.max(1, Math.round(ageH * 60)) + '분 전' : ageH < 48 ? Math.round(ageH) + '시간 전' : Math.round(ageH / 24) + '일 전';
        const tone = ageH <= 2 ? 'neutral' : ageH <= 26 ? 'warning' : 'critical';
        chips.push(`<span class="seed-badge__root seed-badge__root--size_medium seed-badge__root--tone_${tone}-variant_weak" title="${escapeHtml('서버 데이터 기준: ' + new Date(ts).toLocaleString('ko-KR') + ' · 시세 최대 15분 지연')}" aria-label="데이터 ${rel} 갱신">${rel}${ageH > 26 ? ' · 지연' : ''}</span>`);
      }
    }
  } catch(_) {}
  const idx = d.indices || {}, fx = d.fx || {}, sent = d.sentiment || {};
  // KOSPI·USD/KRW 값 칩은 없다 — 바로 아래 KPI 타일이 같은 숫자를 더 크게 보여준다.
  // (fold 안에서 KOSPI 가 5회 등장하고 값이 서로 달랐던 문제의 절반이 이 칩이었다.
  //  USD/KRW 칩은 같은 이유로 2026-09-18 에 뺐다 — 칩과 타일이 세로로 맞붙어
  //  1,384.98 ▲ 0.35% 가 두 줄 연속으로 보였다.)
  // 이 줄에는 KPI 타일에 없는 것만 남긴다: 급변·공포탐욕·수급·다음 일정.
  // 변동 슬롯 — 자기 이력 z-score 2 이상만 '급변'으로 올린다. 없으면 비운다.
  // (변화율 상위 3 랭킹은 단위가 다른 지표를 한 줄에 세워 비교 불가였다)
  try {
    const zc = _bsZScoreEvent(d);
    if(zc) chip(zc.onclick, zc.label,
      `<span class="brief-val">${zc.valTxt}</span><span class="brief-val ${zc.dir > 0 ? 'up-txt' : 'down-txt'}">${zc.dir > 0 ? '▲' : '▼'}급변</span>`,
      `${zc.title}. 최근 1년 분포에서 ${zc.z.toFixed(1)}σ`, `${zc.label} 급변, ${zc.z.toFixed(1)} 시그마`);
  } catch(_) {}
  const fg = sent.fear_greed;
  if(fg && fg.value != null) chip("showSentimentDetail('fear_greed')", '공포·탐욕',
    `<span class="brief-val">${_bsNum(fg.value,'count')}</span><span style="font-size:var(--font-size-xs);color:var(--c-txt-dim);">${escapeHtml(String(fg.rating || ''))}</span>`,
    'CNN 공포·탐욕 지수. 누르면 자세히 봅니다', `공포·탐욕 지수 ${_bsNum(fg.value,'count')} ${String(fg.rating || '')}`);
  try {
    const daily = (d.investorTrading || {}).daily || [];
    const last = daily[daily.length - 1];
    if(last && last.foreign != null) {
      const f = +last.foreign;
      const fmt = Math.abs(f) >= 10000 ? (f / 10000).toFixed(1) + '조' : _bsNum(f,'count') + '억';
      chip("showPage('investor', menuItemFor('investor'))", '외국인',
        `<span class="brief-val ${f >= 0 ? 'up-txt' : 'down-txt'}">${f >= 0 ? '+' : ''}${fmt}</span>`,
        `외국인 KOSPI 순매매 ${last.date || ''} (원). 누르면 주요 투자자`, `외국인 순매매 ${f >= 0 ? '순매수' : '순매도'} ${fmt}원`);
    }
  } catch(_) {}
  const nx = _bsNextEvent();
  if(nx) {
    const dLeft = Math.max(0, Math.round((new Date(nx.ms).setHours(0,0,0,0) - new Date().setHours(0,0,0,0)) / 86400000));
    const dTxt = dLeft === 0 ? '오늘' : dLeft === 1 ? '내일' : `D-${dLeft}`;
    chip("showPage('calendar', menuItemFor('calendar'))", '다음 일정',
      `<span class="brief-val" style="max-width:200px;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(`${nx.e.flag || ''} ${dTxt} · ${nx.e.name}`)}</span>`,
      `${calDtText(nx.e)} ${nx.e.name} ${'★'.repeat(nx.e.stars || 0)}. 누르면 경제 일정`, `다음 경제 일정: ${dTxt} ${nx.e.name}`);
  }
  if(chips.length) host.innerHTML = chips.join('');
}

// 변동 슬롯의 근거 — 지표별 일간 변화율을 자기 이력(최대 1년) 분포로 표준화해
// |z| ≥ 2 인 것 중 가장 큰 하나만 돌려준다. 없으면 null(슬롯을 비운다).
function _bsZScoreEvent(d) {
  const H = d.history || {};
  const CAND = [
    { label: 'KOSPI',    hist: (H.indices || {}).KOSPI,   cur: (d.indices || {}).KOSPI,  onclick: "navigateToDetail('equity')", title: 'KOSPI 일간 변화' },
    { label: 'S&P500',   hist: (H.indices || {}).SP500,   cur: (d.indices || {}).SP500,  onclick: "navigateToDetail('equity')", title: 'S&P 500 일간 변화' },
    { label: 'USD/KRW',  hist: (H.fx || {}).USDKRW,       cur: (d.fx || {}).USDKRW,      onclick: "navigateToDetail('fx')",     title: '원·달러 일간 변화' },
    { label: 'WTI',      hist: (H.commodities || {}).WTI, cur: (d.commodities || {}).WTI, onclick: "navigateToDetail('commodity')", title: 'WTI 일간 변화' },
  ];
  let best = null;
  CAND.forEach(c => {
    const closes = (c.hist || []).map(p => +p.close).filter(Number.isFinite).slice(-260);
    if(closes.length < 60) return;
    const rets = [];
    for(let i = 1; i < closes.length; i++) if(closes[i - 1]) rets.push((closes[i] / closes[i - 1] - 1) * 100);
    if(rets.length < 50) return;
    const mean = rets.reduce((a, b) => a + b, 0) / rets.length;
    const sd = Math.sqrt(rets.reduce((a, b) => a + (b - mean) * (b - mean), 0) / rets.length);
    if(!(sd > 0)) return;
    const chg = c.cur && (c.cur.change != null ? +c.cur.change : null);
    if(chg == null || !Number.isFinite(chg)) return;
    const z = (chg - mean) / sd;
    if(Math.abs(z) < 2) return;
    if(!best || Math.abs(z) > Math.abs(best.z)) {
      best = { label: c.label, onclick: c.onclick, title: c.title, z,
               dir: chg >= 0 ? 1 : -1, valTxt: (chg >= 0 ? '+' : '') + chg.toFixed(2) + '%' };
    }
  });
  return best;
}

// ── 📐 KPI 5년 백분위 배지 — 현재 값이 최근 5년 일별 분포에서 차지하는 위치 ──
function renderKpiPctBadges(d) {
  if(!d || !d.history) return;
  const defs = [
    { card: 'kpi-kospi', hist: (d.history.indices || {}).KOSPI, cur: d.indices && d.indices.KOSPI && d.indices.KOSPI.price },
    { card: 'kpi-fx',    hist: (d.history.fx || {}).USDKRW,     cur: d.fx && d.fx.USDKRW && d.fx.USDKRW.rate },
    { card: 'kpi-wti',   hist: (d.history.commodities || {}).WTI, cur: d.commodities && d.commodities.WTI && d.commodities.WTI.price },
  ];
  defs.forEach(def => {
    try {
      const arr = (def.hist || []).map(p => +p.close).filter(Number.isFinite);
      if(arr.length < 250 || def.cur == null || !Number.isFinite(+def.cur)) return;
      const pct = Math.round(_pctRank(arr, +def.cur));
      const title = document.querySelector(`#${def.card} .widget-title`);
      if(!title) return;
      let badge = title.querySelector('.kpi-pct-badge');
      if(!badge) { badge = document.createElement('span'); badge.className = 'kpi-pct-badge'; title.appendChild(badge); }
      badge.textContent = `5Y ${pct}%`;
      const yrs = Math.round(arr.length / 252 * 10) / 10;
      badge.title = `최근 ${yrs}년 일별 분포에서 현재 값의 백분위 ${pct}%. 100%에 가까울수록 5년 내 고점권`;
    } catch(_) {}
  });
}

// ── AI 브리핑 대화형 질문 — Worker /ai question 모드 (동기화 키 보유 기기 전용) ──
let _aiQaBusy = false, _aiQaLastTs = 0;

function updateAiQaVisibility() {
  const box = document.getElementById('aiQaBox');
  if(!box) return;
  box.hidden = !((typeof pfHasSyncKey === 'function') && pfHasSyncKey());   // 키 해시는 탭 저장소(app2.js _pfSecret)
}

// 당일 시장 컨텍스트 스냅샷 — scripts/ai_briefing.py build_snapshot 과 동일 구성 원칙:
// 값 없는 키는 아예 생략(환각 억제), 외부 텍스트(뉴스 제목·종목명)는 백틱/제어문자 제거 + 길이 캡.
function buildQaSnapshot() {
  const d = (typeof _latestDataForIndicators !== 'undefined' && _latestDataForIndicators) ? _latestDataForIndicators : {};
  const clean = s => String(s == null ? '' : s).replace(/[`\u0000-\u001f]/g, ' ').slice(0, 120);
  const px = o => (o && o.price != null) ? { price: +o.price, change: o.change != null ? +o.change : undefined } : undefined;
  const snap = { asOf: d.lastUpdated };
  const b = d.aiBriefing;
  if(b && Array.isArray(b.lines) && b.lines.length) snap.briefing = b.lines.map(clean);
  const idx = d.indices || {};
  const idxOut = {};
  ['KOSPI','KOSDAQ','SP500','NASDAQ','Nikkei','SOX'].forEach(kk => { const v = px(idx[kk]); if(v) idxOut[kk] = v; });
  if(Object.keys(idxOut).length) snap.indices = idxOut;
  const u = (d.fx || {}).USDKRW;
  if(u && u.rate != null) snap.fx = { USDKRW: { rate: +u.rate, change: u.change != null ? +u.change : undefined } };
  const com = d.commodities || {};
  const comOut = {};
  ['WTI','Gold'].forEach(kk => { const v = px(com[kk]); if(v) comOut[kk] = v; });
  if(Object.keys(comOut).length) snap.commodities = comOut;
  const eiUs = (d.economicIndicators || {}).us || {}, eiKr = (d.economicIndicators || {}).kr || {};
  const rates = {};
  if(eiUs.ff_rate && eiUs.ff_rate.value != null) rates['미국기준금리'] = +eiUs.ff_rate.value;
  if(eiKr.base_rate_kr && eiKr.base_rate_kr.value != null) rates['한국기준금리'] = +eiKr.base_rate_kr.value;
  if(eiUs.vix && eiUs.vix.value != null) rates['VIX'] = +eiUs.vix.value;
  if(eiUs.hy_spread && eiUs.hy_spread.value != null) rates['하이일드스프레드'] = +eiUs.hy_spread.value;
  if(eiUs.us10y && eiUs.us10y.value != null) rates['미국채10년'] = +eiUs.us10y.value;
  if(Object.keys(rates).length) snap.rates = rates;
  const fg = (d.sentiment || {}).fear_greed;
  if(fg && fg.value != null) snap.sentiment = { 공포탐욕: +fg.value, 등급: clean(fg.rating), 전일: fg.prev != null ? +fg.prev : undefined };
  try {
    const daily = (d.investorTrading || {}).daily || [];
    if(daily.length) snap['외국인순매매_최근5일_억원'] = daily.slice(-5).reduce((a, r) => a + (+r.foreign || 0), 0);
  } catch(_) {}
  try {
    const mv = d.stockMovers || {};
    const top3 = arr => (arr || []).slice(0, 3).map(m => ({ name: clean(m.name), chg: m.chg != null ? +m.chg : undefined }));
    const up3 = top3(mv.kospiGainers), dn3 = top3(mv.kospiLosers);
    if(up3.length || dn3.length) snap.movers = { 상승: up3, 하락: dn3 };
  } catch(_) {}
  try {
    const all = [];
    Object.values(d.news || {}).forEach(list => { if(Array.isArray(list)) list.forEach(a => { if(a && a.title) all.push(a); }); });
    all.sort((a, b) => String(b.isoDate || '').localeCompare(String(a.isoDate || '')));
    if(all.length) snap.news = all.slice(0, 8).map(a => clean(a.title));
  } catch(_) {}
  try {
    const evs = ((d.economicCalendar || {}).events || []);
    const today = new Date(); const lo = new Date(today.getTime() - 7 * 86400000), hi = new Date(today.getTime() + 3 * 86400000);
    const sel = evs.filter(e => e && e.iso && (e.stars || 0) >= 2 && new Date(e.iso) >= lo && new Date(e.iso) <= hi)
      .slice(0, 10).map(e => ({ name: clean(e.name), iso: e.iso, stars: e.stars, 컨센서스: clean(e.fore), 발표값: clean(e.act), 직전: clean(e.prev) }));
    if(sel.length) snap.calendar = sel;
  } catch(_) {}
  if(_riskLast && _riskLast.score != null) snap['리스크점수_0안정_100위험'] = _riskLast.score;
  return JSON.parse(JSON.stringify(snap));   // undefined 필드 제거
}

async function aiQaAsk() {
  const input = document.getElementById('aiQaInput'), btn = document.getElementById('aiQaSendBtn'),
        out = document.getElementById('aiQaAnswer'), meta = document.getElementById('aiQaMeta');
  if(!input || !out || _aiQaBusy) return;
  const q = (input.value || '').trim();
  if(!q) { input.focus(); return; }
  const now = Date.now();
  if(now - _aiQaLastTs < 6000) {   // /ai 는 /portfolio 저장과 분당 10회 IP 레이트리밋을 공유 — 과소비 방지
    if(meta) meta.textContent = '⏳ 6초에 한 번 보낼 수 있습니다. 잠시 후 다시 질문해 주세요 · ※ 투자 조언이 아닙니다';
    return;
  }
  const keyHash = await pfGetSyncKeyHash();
  if(!keyHash) {
    out.style.display = 'block';
    out.textContent = '동기화 키가 필요합니다. ⚙ 설정 페이지의 [동기화 키] 버튼으로 등록하세요.';
    return;
  }
  _aiQaBusy = true; _aiQaLastTs = now;
  btn.disabled = true; input.disabled = true;
  const prevTxt = btn.textContent; btn.textContent = '⟳';
  out.style.display = 'block'; out.textContent = '⟳ 답변 생성 중…';
  try {
    const r = await fetch(_cfProxyBase() + '/ai', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ keyHash, question: q.slice(0, 300), snapshot: buildQaSnapshot() }),
      signal: AbortSignal.timeout(30000),
    });
    const j = await r.json().catch(() => ({}));
    if(r.ok && j && j.ok && j.summary) {
      let a = String(j.summary).trim();
      if(!/투자\s*조언이?\s*아닙니다/.test(a)) a += '\n※ 투자 조언이 아닙니다';
      out.textContent = a;
      if(meta) meta.textContent = `엔진 ${j.engine || 'AI'}${j.model ? ' · ' + j.model : ''} · ※ AI 답변은 참고용이며 투자 조언이 아닙니다`;
    } else {
      const code = j && j.error;
      const msgMap = {
        rate_limited: '요청이 많습니다. 1분 후 질문해 주세요.',
        unauthorized: '동기화 키가 서버와 일치하지 않습니다. 키를 확인하세요.',
        sync_key_not_configured: '알림 서버 설정이 필요해 사용할 수 없습니다. 관리자에게 문의해 주세요',
        no_ai_available: 'AI 엔진 설정이 필요해 사용할 수 없습니다. 관리자에게 문의해 주세요',
        forbidden_origin: '이 주소에서는 사용할 수 없습니다 (기본 사이트 주소에서 이용하세요).',
      };
      out.textContent = '' + (msgMap[code] || '일시적으로 사용할 수 없습니다. 잠시 후 질문해 주세요.');
    }
  } catch(_) {
    out.textContent = '네트워크 오류. 잠시 후 질문해 주세요.';
  } finally {
    _aiQaBusy = false;
    btn.disabled = false; input.disabled = false; btn.textContent = prevTxt;
    input.focus();
  }
}

// ═══════════════════════════════════════════════════════════════════════════
// 스터디 기록 (page-study)
//   설계: 메타데이터(제목·참석자·회의록·액션아이템)는 localStorage,
//         업로드 파일(영상·음성·문서) 실체는 IndexedDB blob 으로 분리 저장한다.
//         localStorage 는 5MB 한도라 미디어를 담을 수 없고, IndexedDB 는 수 GB 까지
//         가능하지만 JSON 직렬화가 번거로워 메타만 LS 에 두는 하이브리드 구조.
//   외부 전송 없음 — 모든 파일은 이 브라우저에만 남는다(내보내기로 이관).
// ═══════════════════════════════════════════════════════════════════════════
const STUDY_LS_KEY  = 'econ_study_v1';
const STUDY_DB_NAME = 'econStudyDB';
const STUDY_DB_STORE = 'files';
const STUDY_FILE_WARN = 300 * 1024 * 1024;   // 단일 파일 300MB 초과 시 경고(브라우저 쿼터 보호)

var _styState = {
  year: 0, month: 0,        // 캘린더가 보고 있는 연/월
  selDate: '',              // 선택된 날짜 YYYY-MM-DD
  curId: '',                // 열려 있는 세션 id
  objUrl: '',               // 재생 중 blob URL (해제 대상)
  playFid: '',              // 재생 중 파일 id
  saveTimer: null, pending: null,          // 필드 편집 디바운스 — 여러 필드를 한 패치로 병합
  actionTimer: null, pendingActions: null, // 액션아이템 편집 디바운스 (필드와 분리)
  inited: false,
};

/* ── 날짜 유틸 (KST 기준) ── */
function _styTodayStr() {
  try { return new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 10); }
  catch(_) { return new Date().toISOString().slice(0, 10); }
}
function _styUid(p) { return (p || 'x') + Date.now().toString(36) + Math.random().toString(36).slice(2, 7); }
function _styFmtSize(b) {
  if(b == null) return '';
  if(b < 1024) return b + ' B';
  if(b < 1048576) return (b / 1024).toFixed(0) + ' KB';
  if(b < 1073741824) return (b / 1048576).toFixed(1) + ' MB';
  return (b / 1073741824).toFixed(2) + ' GB';
}
function _styKind(type, name) {
  const t = String(type || '').toLowerCase(), n = String(name || '').toLowerCase();
  if(t.startsWith('video/') || /\.(mp4|webm|mov|mkv|avi)$/.test(n)) return 'video';
  if(t.startsWith('audio/') || /\.(mp3|m4a|wav|ogg|aac|flac)$/.test(n)) return 'audio';
  if(t.startsWith('image/') || /\.(png|jpe?g|gif|webp|svg|bmp)$/.test(n)) return 'image';
  return 'doc';
}
function _styKindIcon(k) { return k === 'video' ? '🎬' : k === 'audio' ? '🎧' : k === 'image' ? '🖼' : '📄'; }

/* ── IndexedDB (파일 blob) ───────────────────────────────────────────────── */
function _styIdb() {
  return new Promise(function(resolve, reject) {
    let req;
    try { req = indexedDB.open(STUDY_DB_NAME, 1); }
    catch(e) { reject(e); return; }
    req.onupgradeneeded = function() {
      const db = req.result;
      if(!db.objectStoreNames.contains(STUDY_DB_STORE)) {
        const os = db.createObjectStore(STUDY_DB_STORE, { keyPath: 'fid' });
        os.createIndex('sessionId', 'sessionId', { unique: false });
      }
    };
    req.onsuccess = function() { resolve(req.result); };
    req.onerror = function() { reject(req.error); };
  });
}
function _styIdbTx(mode, fn) {
  return _styIdb().then(function(db) {
    return new Promise(function(resolve, reject) {
      const tx = db.transaction(STUDY_DB_STORE, mode);
      const store = tx.objectStore(STUDY_DB_STORE);
      let out;
      try { out = fn(store); } catch(e) { reject(e); return; }
      // IDBRequest 는 결과를 result 로 돌려준다. 없는 키의 get 은 result === undefined 이므로
      // '값이 없음'을 undefined 로 정확히 전달해야 한다 — 예전엔 이때 request 객체 자체를
      // 돌려줘서 호출부의 `if(rec)` 가 항상 참이 되는 함정이 있었다.
      tx.oncomplete = function() { db.close(); resolve((out instanceof IDBRequest) ? out.result : out); };
      tx.onerror = function() { db.close(); reject(tx.error); };
      tx.onabort = function() { db.close(); reject(tx.error); };
    });
  });
}
function styIdbPut(rec)  { return _styIdbTx('readwrite', function(s) { return s.put(rec); }); }
function styIdbGet(fid)  { return _styIdbTx('readonly',  function(s) { return s.get(fid); }); }
function styIdbDel(fid)  { return _styIdbTx('readwrite', function(s) { return s.delete(fid); }); }

/* ── 저장소 (메타) ───────────────────────────────────────────────────────── */
function styLoad() {
  try {
    const raw = localStorage.getItem(STUDY_LS_KEY);
    if(!raw) return { v: 1, sessions: [] };
    const o = JSON.parse(raw);
    if(!o || !Array.isArray(o.sessions)) return { v: 1, sessions: [] };
    return o;
  } catch(_) { return { v: 1, sessions: [] }; }
}
function stySave(store, quiet) {
  try {
    localStorage.setItem(STUDY_LS_KEY, JSON.stringify(store));
    if(!quiet) _stySaveState('저장됨 · ' + new Date().toLocaleTimeString('ko-KR'));
    return true;
  } catch(e) {
    _stySaveState('저장 실패. 브라우저 저장 공간이 부족할 수 있습니다');
    if(typeof showToast === 'function') showToast('스터디 기록 저장 실패. 저장 공간을 확인하세요.');
    return false;
  }
}
function _stySaveState(msg) {
  const el = document.getElementById('stySaveState');
  if(el) el.textContent = msg;
}
function styCur() {
  if(!_styState.curId) return null;
  return styLoad().sessions.find(function(s) { return s.id === _styState.curId; }) || null;
}
function styUpdate(id, patch, quiet) {
  const store = styLoad();
  const i = store.sessions.findIndex(function(s) { return s.id === id; });
  if(i < 0) return null;
  Object.assign(store.sessions[i], patch, { updatedAt: Date.now() });
  stySave(store, quiet);
  return store.sessions[i];
}

/* ── 렌더: 캘린더 ────────────────────────────────────────────────────────── */
function styRenderCalendar() {
  const grid = document.getElementById('styCalGrid'), title = document.getElementById('styCalTitle');
  if(!grid) return;
  const y = _styState.year, m = _styState.month;
  if(title) title.textContent = y + '년 ' + m + '월';

  const sessions = styLoad().sessions;
  const byDate = {};
  sessions.forEach(function(s) { if(s.date) byDate[s.date] = (byDate[s.date] || 0) + 1; });

  const first = new Date(y, m - 1, 1).getDay();
  const days = new Date(y, m, 0).getDate();
  const today = _styTodayStr();

  let html = ['일','월','화','수','목','금','토'].map(function(d, i) {
    const c = i === 0 ? 'var(--c-down)' : i === 6 ? 'var(--c-accent)' : 'var(--c-txt-muted)';
    return '<div class="study-dow" style="color:' + c + '">' + d + '</div>';
  }).join('');
  for(let i = 0; i < first; i++) html += '<div class="study-day is-empty" aria-hidden="true"></div>';
  for(let d = 1; d <= days; d++) {
    const ds = y + '-' + String(m).padStart(2, '0') + '-' + String(d).padStart(2, '0');
    const n = byDate[ds] || 0;
    const cls = ['study-day'];
    if(ds === today) cls.push('is-today');
    if(ds === _styState.selDate) cls.push('is-selected');
    if(n) cls.push('has-log');
    html += '<div class="' + cls.join(' ') + '" role="gridcell" tabindex="0"' +
            ' onclick="stySelectDate(\'' + ds + '\')"' +
            ' onkeydown="if(event.key===\'Enter\'||event.key===\' \'){event.preventDefault();this.click();}"' +
            ' aria-label="' + ds + (n ? (' 스터디 ' + n + '건') : '') + '" title="' + ds + (n ? (' · ' + n + '건') : '') + '">' +
            '<span class="study-daynum">' + d + '</span></div>';
  }
  grid.innerHTML = html;
}

/* ── 렌더: 통계 ──────────────────────────────────────────────────────────── */
function styRenderStats() {
  const el = document.getElementById('styStats');
  if(!el) return;
  const ss = styLoad().sessions;
  let mins = 0, openActions = 0;
  ss.forEach(function(s) {
    if(s.start && s.end) {
      const a = s.start.split(':'), b = s.end.split(':');
      const d = (+b[0] * 60 + +b[1]) - (+a[0] * 60 + +a[1]);
      if(d > 0) mins += d;
    }
    (s.actions || []).forEach(function(x) { if(!x.done) openActions++; });
  });
  // 연속 주차 — 이번 주부터 거슬러 올라가며 스터디가 있는 주가 몇 주 이어지는지
  const weekKeys = {};
  ss.forEach(function(s) {
    if(!s.date) return;
    const dt = new Date(s.date + 'T00:00:00');
    if(isNaN(dt)) return;
    const th = new Date(dt); th.setDate(th.getDate() - ((th.getDay() + 6) % 7));   // 월요일 기준
    weekKeys[th.toISOString().slice(0, 10)] = 1;
  });
  let streak = 0;
  const cur = new Date(_styTodayStr() + 'T00:00:00');
  cur.setDate(cur.getDate() - ((cur.getDay() + 6) % 7));
  while(weekKeys[cur.toISOString().slice(0, 10)]) { streak++; cur.setDate(cur.getDate() - 7); }

  const chips = [
    ['총 ' + ss.length + '회', ''],
    ['누적 ' + (mins >= 60 ? (mins / 60).toFixed(1) + 'h' : mins + '분'), ''],
    ['연속 ' + streak + '주', ''],
  ];
  if(openActions) chips.push(['미완료 액션 ' + openActions, 'warn']);
  el.innerHTML = chips.map(function(c) {
    const st = c[1] === 'warn' ? ' style="background:color-mix(in srgb,var(--c-warn) 22%,transparent);color:var(--c-warn);"' : '';
    return '<span class="study-badge"' + st + '>' + escapeHtml(c[0]) + '</span>';
  }).join('');
}

/* ── 렌더: 목록 ──────────────────────────────────────────────────────────── */
function styRenderList() {
  const el = document.getElementById('styList');
  if(!el) return;
  const q = ((document.getElementById('stySearch') || {}).value || '').trim().toLowerCase();
  let ss = styLoad().sessions.slice().sort(function(a, b) { return String(b.date).localeCompare(String(a.date)); });
  if(q) {
    ss = ss.filter(function(s) {
      const hay = [s.title, s.place, s.notes, (s.tags || []).join(' '), (s.members || []).join(' '), s.date].join(' ').toLowerCase();
      return hay.indexOf(q) >= 0;
    });
  }
  if(!ss.length) {
    el.innerHTML = '<div class="study-empty" style="padding:12px;">' + (q ? '검색 결과가 없습니다.' : '아직 기록이 없습니다.') + '</div>';
    return;
  }
  el.innerHTML = ss.map(function(s) {
    const nFile = (s.files || []).length + (s.links || []).length;
    const open = (s.actions || []).filter(function(a) { return !a.done; }).length;
    return '<button type="button" class="study-list-item' + (s.id === _styState.curId ? ' active' : '') + ' btn-plain"' +
      ' onclick="styOpen(\'' + s.id + '\')"' +
      '>' +
      '<span style="display:block;font-size:var(--font-size-sm);font-weight:var(--font-weight-semibold);color:var(--c-txt);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' +
        escapeHtml(s.title || '(제목 없음)') + '</span>' +
      '<span style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">' +
        '<span style="font-size:var(--font-size-xs);color:var(--c-txt-muted);">' + escapeHtml(s.date || '') + '</span>' +
        (nFile ? '<span class="study-badge">' + nFile + '</span>' : '') +
        (open ? '<span class="study-badge" style="background:color-mix(in srgb,var(--c-warn) 22%,transparent);color:var(--c-warn);">☐ ' + open + '</span>' : '') +
        (s.tags || []).slice(0, 2).map(function(t) { return '<span class="study-badge">#' + escapeHtml(t) + '</span>'; }).join('') +
      '</span></button>';
  }).join('');
}

/* ── 렌더: 상세 ──────────────────────────────────────────────────────────── */
function styRenderDetail() {
  const empty = document.getElementById('styEmpty'), body = document.getElementById('styBody');
  const s = styCur();
  if(!s) {
    if(empty) empty.style.display = '';
    if(body) body.style.display = 'none';
    return;
  }
  if(empty) empty.style.display = 'none';
  if(body) body.style.display = 'flex';

  const all = styLoad().sessions.slice().sort(function(a, b) { return String(a.date).localeCompare(String(b.date)); });
  const round = all.findIndex(function(x) { return x.id === s.id; }) + 1;
  const rb = document.getElementById('styRoundBadge');
  if(rb) rb.textContent = round > 0 ? (round + '회차') : '—';

  const setv = function(id, v) { const e = document.getElementById(id); if(e && e.value !== v) e.value = v; };
  setv('styTitle', s.title || '');
  setv('styDate', s.date || '');
  setv('styStart', s.start || '');
  setv('styEnd', s.end || '');
  setv('styPlace', s.place || '');
  setv('styMembers', (s.members || []).join(', '));
  setv('styTags', (s.tags || []).join(', '));
  setv('styNotes', s.notes || '');

  styRenderFiles();
  styRenderActions();
  if(((document.getElementById('styNotesView') || {}).style || {}).display !== 'none') styNoteTab('view');
}

function styRenderFiles() {
  const el = document.getElementById('styFileList');
  const s = styCur();
  if(!el || !s) return;
  const files = s.files || [], links = s.links || [];
  if(!files.length && !links.length) {
    el.innerHTML = '<div class="study-empty" style="padding:10px;">등록된 자료가 없습니다.</div>';
    return;
  }
  let html = files.map(function(f) {
    const playable = f.kind === 'video' || f.kind === 'audio';
    return '<div class="study-file' + (_styState.playFid === f.fid ? ' playing' : '') + '">' +
      '<span aria-hidden="true">' + _styKindIcon(f.kind) + '</span>' +
      '<span class="study-file-name" title="' + escapeHtml(f.name) + '">' + escapeHtml(f.name) + '</span>' +
      '<span style="font-size:var(--font-size-xs);color:var(--c-txt-muted);white-space:nowrap;">' + _styFmtSize(f.size) + '</span>' +
      (playable ? '<button class="study-btn" onclick="styPlayFile(\'' + f.fid + '\')" title="재생">▶</button>' : '') +
      (f.kind === 'image' ? '<button class="study-btn" onclick="styPreviewImage(\'' + f.fid + '\')" title="미리보기">👁</button>' : '') +
      '<button class="study-btn" onclick="styDownloadFile(\'' + f.fid + '\')" title="다운로드">↓</button>' +
      '<button class="study-btn danger" onclick="styRemoveFile(\'' + f.fid + '\')" title="삭제">×</button>' +
      '</div>';
  }).join('');
  html += links.map(function(l) {
    return '<div class="study-file">' +
      '<span aria-hidden="true"></span>' +
      '<a class="study-file-name" href="' + escapeHtml(l.url) + '" target="_blank" rel="noopener noreferrer"' +
      ' title="' + escapeHtml(l.url) + '" style="color:var(--c-accent);">' + escapeHtml(l.label || l.url) + '</a>' +
      '<button class="study-btn danger" onclick="styRemoveLink(\'' + l.lid + '\')" title="삭제">×</button>' +
      '</div>';
  }).join('');
  el.innerHTML = html;
}

function styRenderActions() {
  const el = document.getElementById('styActions');
  const s = styCur();
  if(!el || !s) return;
  const acts = s.actions || [];
  if(!acts.length) {
    el.innerHTML = '<div class="study-empty" style="padding:10px;">액션 아이템이 없습니다. 다음 스터디까지 할 일을 적어두세요.</div>';
    return;
  }
  el.innerHTML = acts.map(function(a) {
    return '<div class="study-action-row' + (a.done ? ' done' : '') + '">' +
      '<input type="checkbox" ' + (a.done ? 'checked' : '') + ' onchange="styToggleAction(\'' + a.aid + '\',this.checked)"' +
      ' aria-label="완료 표시" style="margin-top:6px;"/>' +
      '<input class="study-field study-action-text" style="flex:2;min-width:120px;" value="' + escapeHtml(a.text || '') + '"' +
      ' placeholder="할 일" oninput="styPatchAction(\'' + a.aid + '\',\'text\',this.value)"/>' +
      '<input class="study-field" style="width:88px;" value="' + escapeHtml(a.owner || '') + '"' +
      ' placeholder="담당" oninput="styPatchAction(\'' + a.aid + '\',\'owner\',this.value)"/>' +
      '<input class="study-field" style="width:132px;" type="date" value="' + escapeHtml(a.due || '') + '"' +
      ' onchange="styPatchAction(\'' + a.aid + '\',\'due\',this.value)" aria-label="기한"/>' +
      '<button class="study-btn danger" onclick="styDelAction(\'' + a.aid + '\')" title="삭제">×</button>' +
      '</div>';
  }).join('');
}

function styRenderQuota() {
  const el = document.getElementById('styQuota');
  if(!el) return;
  const nFiles = styLoad().sessions.reduce(function(n, s) { return n + (s.files || []).length; }, 0);
  if(navigator.storage && navigator.storage.estimate) {
    navigator.storage.estimate().then(function(e) {
      const used = _styFmtSize(e.usage || 0), quota = _styFmtSize(e.quota || 0);
      el.textContent = '업로드 파일 ' + nFiles + '개 · 사용 ' + used + ' / 가용 ' + quota;
    }).catch(function() { el.textContent = '업로드 파일 ' + nFiles + '개'; });
  } else {
    el.textContent = '업로드 파일 ' + nFiles + '개';
  }
}

function styRenderAll() { styRenderCalendar(); styRenderStats(); styRenderList(); styRenderDetail(); styRenderQuota(); }

/* ── 캘린더 조작 ─────────────────────────────────────────────────────────── */
function styMonthMove(d) {
  _styState.month += d;
  if(_styState.month < 1) { _styState.month = 12; _styState.year--; }
  if(_styState.month > 12) { _styState.month = 1; _styState.year++; }
  styRenderCalendar();
}
function styMonthToday() {
  const t = _styTodayStr();
  _styState.year = +t.slice(0, 4); _styState.month = +t.slice(5, 7);
  _styState.selDate = t;
  styRenderCalendar();
}
function stySelectDate(ds) {
  styFlushAll();
  _styState.selDate = ds;
  // 그 날짜의 기록이 있으면 바로 연다 (없으면 선택만)
  const hit = styLoad().sessions.filter(function(s) { return s.date === ds; })
    .sort(function(a, b) { return (a.start || '').localeCompare(b.start || ''); })[0];
  if(hit) { styOpen(hit.id); return; }
  styRenderCalendar(); styRenderList();
}

/* ── 세션 CRUD ───────────────────────────────────────────────────────────── */
function styCreateForSelected() {
  styFlushAll();
  const date = _styState.selDate || _styTodayStr();
  const store = styLoad();
  const s = {
    id: _styUid('s'), date: date, title: '', start: '', end: '', place: '',
    members: [], tags: [], files: [], links: [], notes: '', actions: [],
    createdAt: Date.now(), updatedAt: Date.now(),
  };
  store.sessions.push(s);
  if(!stySave(store)) return;
  _styState.curId = s.id;
  styRenderAll();
  const t = document.getElementById('styTitle'); if(t) t.focus();
  if(typeof showToast === 'function') showToast(date + ' 스터디 기록을 만들었습니다.', 2500);
}
function styOpen(id) {
  styFlushAll();          // 편집 중이던 내용을 잃지 않도록 먼저 확정
  styClosePlayer();
  _styState.curId = id;
  const s = styCur();
  if(s && s.date) {
    _styState.selDate = s.date;
    _styState.year = +s.date.slice(0, 4); _styState.month = +s.date.slice(5, 7);
  }
  styRenderAll();
}
function styDelete() {
  styFlushAll();
  const s = styCur();
  if(!s) return;
  if(!confirm('이 스터디 기록과 업로드한 파일을 모두 삭제합니다. 되돌릴 수 없습니다.\n\n' + (s.title || '(제목 없음)') + ' · ' + (s.date || ''))) return;
  const fids = (s.files || []).map(function(f) { return f.fid; });
  Promise.all(fids.map(function(fid) { return styIdbDel(fid).catch(function() {}); })).then(function() {
    const store = styLoad();
    store.sessions = store.sessions.filter(function(x) { return x.id !== s.id; });
    stySave(store, true);
    styClosePlayer();
    _styState.curId = '';
    styRenderAll();
    if(typeof showToast === 'function') showToast('삭제했습니다.', 2000);
  });
}
function styDuplicate() {
  styFlushAll();
  const s = styCur();
  if(!s) return;
  const store = styLoad();
  const c = JSON.parse(JSON.stringify(s));
  c.id = _styUid('s');
  c.title = (s.title || '(제목 없음)') + ' (복제)';
  c.date = _styState.selDate || _styTodayStr();
  c.files = [];                       // 파일 blob 은 공유하지 않는다 (중복 저장 방지)
  c.actions = (c.actions || []).map(function(a) { return Object.assign({}, a, { aid: _styUid('a'), done: false }); });
  c.createdAt = c.updatedAt = Date.now();
  store.sessions.push(c);
  stySave(store);
  _styState.curId = c.id;
  styRenderAll();
  if(typeof showToast === 'function') showToast('복제했습니다 (업로드 파일 제외).', 2500);
}

/* ── 필드 편집 (디바운스 자동저장) ───────────────────────────────────────── */
//   여러 입력칸을 연달아 고칠 때 타이머 하나를 공유하면 마지막 필드만 저장되므로,
//   대기 중인 변경을 하나의 patch 로 병합했다가 한 번에 flush 한다.
function styPatchField(field, value) {
  const id = _styState.curId;
  if(!id) return;
  let v = value;
  if(field === 'members' || field === 'tags') {
    v = String(value).split(',').map(function(x) { return x.trim(); }).filter(Boolean);
  }
  if(!_styState.pending || _styState.pending.id !== id) _styState.pending = { id: id, patch: {} };
  _styState.pending.patch[field] = v;
  _stySaveState('입력 중…');
  clearTimeout(_styState.saveTimer);
  _styState.saveTimer = setTimeout(styFlushPatch, 500);
}
function styFlushPatch() {
  clearTimeout(_styState.saveTimer);
  const p = _styState.pending;
  if(!p) return;
  _styState.pending = null;
  const dateChanged = Object.prototype.hasOwnProperty.call(p.patch, 'date');
  styUpdate(p.id, p.patch);
  if(dateChanged) styOpen(p.id);
  else { styRenderList(); styRenderStats(); }
}
function styFlushAll() { styFlushPatch(); styFlushActions(); }

/* ── 파일 업로드 / 링크 ──────────────────────────────────────────────────── */
function styAddFiles(fileList) {
  styFlushAll();
  const s = styCur();
  if(!s) { if(typeof showToast === 'function') showToast('먼저 스터디 기록을 선택하거나 만들어 주세요.'); return; }
  const arr = Array.from(fileList || []);
  if(!arr.length) return;
  const big = arr.filter(function(f) { return f.size > STUDY_FILE_WARN; });
  if(big.length && !confirm('300MB가 넘는 파일이 ' + big.length + '개 있습니다. 브라우저 저장 공간을 많이 쓰고 느려질 수 있습니다. 계속할까요?')) return;

  let done = 0;
  const metas = [];
  Promise.all(arr.map(function(f) {
    const rec = { fid: _styUid('f'), sessionId: s.id, name: f.name, type: f.type || '', size: f.size, blob: f };
    return styIdbPut(rec).then(function() {
      done++;
      metas.push({ fid: rec.fid, name: rec.name, type: rec.type, size: rec.size, kind: _styKind(rec.type, rec.name), addedAt: Date.now() });
    }).catch(function(e) {
      console.warn('study file save', e);
      if(typeof showToast === 'function') showToast('“' + f.name + '” 저장 실패. 저장 공간이 부족할 수 있습니다.');
    });
  })).then(function() {
    if(!metas.length) return;
    const cur = styCur();
    styUpdate(s.id, { files: (cur.files || []).concat(metas) });
    styRenderFiles(); styRenderList(); styRenderQuota();
    if(typeof showToast === 'function') showToast(done + '개 파일을 저장했습니다 (이 브라우저에만 보관).', 2500);
  });
}
function styAddLink() {
  styFlushAll();
  const s = styCur();
  if(!s) { if(typeof showToast === 'function') showToast('먼저 스터디 기록을 선택하거나 만들어 주세요.'); return; }
  const uEl = document.getElementById('styLinkUrl'), lEl = document.getElementById('styLinkLabel');
  let url = ((uEl || {}).value || '').trim();
  if(!url) { if(uEl) uEl.focus(); return; }
  if(!/^https?:\/\//i.test(url)) url = 'https://' + url;
  try { new URL(url); } catch(_) { if(typeof showToast === 'function') showToast('올바른 URL이 아닙니다.'); return; }
  const link = { lid: _styUid('l'), url: url, label: ((lEl || {}).value || '').trim(), addedAt: Date.now() };
  styUpdate(s.id, { links: (s.links || []).concat([link]) });
  if(uEl) uEl.value = ''; if(lEl) lEl.value = '';
  styRenderFiles(); styRenderList();
}
function styRemoveFile(fid) {
  const s = styCur();
  if(!s) return;
  const f = (s.files || []).find(function(x) { return x.fid === fid; });
  if(!confirm('“' + ((f && f.name) || '파일') + '” 을(를) 삭제합니다.')) return;
  if(_styState.playFid === fid) styClosePlayer();
  styIdbDel(fid).catch(function() {}).then(function() {
    const cur = styCur();
    styUpdate(s.id, { files: (cur.files || []).filter(function(x) { return x.fid !== fid; }) });
    styRenderFiles(); styRenderList(); styRenderQuota();
  });
}
function styRemoveLink(lid) {
  const s = styCur();
  if(!s) return;
  styUpdate(s.id, { links: (s.links || []).filter(function(x) { return x.lid !== lid; }) });
  styRenderFiles(); styRenderList();
}
function styDownloadFile(fid) {
  styIdbGet(fid).then(function(rec) {
    if(!rec || !rec.blob) { if(typeof showToast === 'function') showToast('파일을 찾을 수 없습니다.'); return; }
    const url = URL.createObjectURL(rec.blob);
    const a = document.createElement('a');
    a.href = url; a.download = rec.name || 'file';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function() { URL.revokeObjectURL(url); }, 4000);
  });
}
function styPreviewImage(fid) {
  styIdbGet(fid).then(function(rec) {
    if(!rec || !rec.blob) return;
    const url = URL.createObjectURL(rec.blob);
    if(typeof openInfoModal === 'function') {
      openInfoModal(rec.name || '이미지', _styFmtSize(rec.size),
        '<img src="' + url + '" alt="' + escapeHtml(rec.name || '') + '" style="max-width:100%;border-radius:var(--r-sm);"/>');
      setTimeout(function() { URL.revokeObjectURL(url); }, 60000);
    }
  });
}

/* ── 미디어 플레이어 + 타임스탬프 ────────────────────────────────────────── */
function _styMediaEl() {
  const v = document.getElementById('styVideo'), a = document.getElementById('styAudio');
  if(v && v.style.display !== 'none' && v.src) return v;
  if(a && a.style.display !== 'none' && a.src) return a;
  return null;
}
function styPlayFile(fid) {
  const s = styCur();
  if(!s) return;
  const meta = (s.files || []).find(function(x) { return x.fid === fid; });
  if(!meta) return;
  styIdbGet(fid).then(function(rec) {
    if(!rec || !rec.blob) { if(typeof showToast === 'function') showToast('파일을 찾을 수 없습니다.'); return; }
    styClosePlayer();
    const url = URL.createObjectURL(rec.blob);
    _styState.objUrl = url; _styState.playFid = fid;
    const wrap = document.getElementById('styPlayerWrap'),
          v = document.getElementById('styVideo'), a = document.getElementById('styAudio'),
          nm = document.getElementById('styPlayerName');
    if(nm) nm.textContent = _styKindIcon(meta.kind) + ' ' + meta.name;
    if(meta.kind === 'video') { v.src = url; v.style.display = ''; a.style.display = 'none'; a.removeAttribute('src'); }
    else { a.src = url; a.style.display = ''; v.style.display = 'none'; v.removeAttribute('src'); }
    if(wrap) wrap.style.display = '';
    stySetRate((document.getElementById('styRate') || {}).value || '1');
    styRenderFiles();
    const el = _styMediaEl(); if(el) el.play().catch(function() {});
  });
}
function styClosePlayer() {
  const v = document.getElementById('styVideo'), a = document.getElementById('styAudio'),
        wrap = document.getElementById('styPlayerWrap');
  try { if(v) { v.pause(); v.removeAttribute('src'); v.load(); v.style.display = 'none'; } } catch(_) {}
  try { if(a) { a.pause(); a.removeAttribute('src'); a.load(); a.style.display = 'none'; } } catch(_) {}
  if(wrap) wrap.style.display = 'none';
  if(_styState.objUrl) { try { URL.revokeObjectURL(_styState.objUrl); } catch(_) {} _styState.objUrl = ''; }
  _styState.playFid = '';
  styRenderFiles();
}
function stySetRate(r) { const el = _styMediaEl(); if(el) el.playbackRate = parseFloat(r) || 1; }
function _styFmtTs(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  return (h ? h + ':' + String(m).padStart(2, '0') : String(m)) + ':' + String(s).padStart(2, '0');
}
function styStampNote() {
  const el = _styMediaEl();
  if(!el) { if(typeof showToast === 'function') showToast('먼저 녹화/녹음 파일을 재생하세요.'); return; }
  const ta = document.getElementById('styNotes');
  if(!ta) return;
  const stamp = '[' + _styFmtTs(el.currentTime) + '] ';
  const pos = ta.selectionStart != null ? ta.selectionStart : ta.value.length;
  const before = ta.value.slice(0, pos), after = ta.value.slice(pos);
  const nl = (before && !/\n$/.test(before)) ? '\n' : '';
  ta.value = before + nl + stamp + after;
  const np = (before + nl + stamp).length;
  ta.focus(); ta.setSelectionRange(np, np);
  styPatchField('notes', ta.value);
}
function stySeek(sec) {
  const el = _styMediaEl();
  if(!el) { if(typeof showToast === 'function') showToast('해당 녹화/녹음 파일을 먼저 재생하세요.'); return; }
  try { el.currentTime = +sec || 0; el.play().catch(function() {}); } catch(_) {}
}

/* ── 회의록 (마크다운 lite + 타임스탬프 링크) ────────────────────────────── */
const STUDY_TEMPLATE = [
  '# 안건',
  '- ',
  '',
  '# 핵심 논의',
  '- ',
  '',
  '# 결론',
  '- ',
  '',
  '# 다음 스터디',
  '- 일시: ',
  '- 준비물: ',
  '',
].join('\n');

function styInsertTemplate() {
  const ta = document.getElementById('styNotes');
  if(!ta) return;
  if(ta.value.trim() && !confirm('현재 작성 내용 위에 템플릿을 덧붙입니다. 계속할까요?')) return;
  ta.value = (ta.value.trim() ? ta.value.replace(/\s+$/, '') + '\n\n' : '') + STUDY_TEMPLATE;
  styPatchField('notes', ta.value);
  ta.focus();
}
function styNoteTab(mode) {
  const ta = document.getElementById('styNotes'), view = document.getElementById('styNotesView'),
        bw = document.getElementById('styTabWrite'), bv = document.getElementById('styTabView');
  if(!ta || !view) return;
  if(mode === 'view') {
    view.innerHTML = _styRenderNotes(ta.value);
    view.style.display = ''; ta.style.display = 'none';
    if(bw) bw.classList.remove('active'); if(bv) bv.classList.add('active');
  } else {
    view.style.display = 'none'; ta.style.display = '';
    if(bv) bv.classList.remove('active'); if(bw) bw.classList.add('active');
  }
}
function _styRenderNotes(txt) {
  const lines = String(txt || '').split('\n');
  let html = '', inList = false;
  const close = function() { if(inList) { html += '</ul>'; inList = false; } };
  lines.forEach(function(ln) {
    // AI/규칙 요약이 남기는 출처 태그 `<!-- … -->` — 원문(textarea·내보내기)에는 그대로 두고
    // 보기 탭에서만 배지로 렌더한다(주석 기호가 본문처럼 보이던 문제).
    const tag = /^\s*<!--\s*([\s\S]*?)\s*-->\s*$/.exec(ln);
    if(tag) {
      close();
      html += '<div style="margin:14px 0 6px;"><span class="study-badge" style="background:var(--c-card-hi);' +
              'color:var(--c-txt-muted);border:1px solid var(--c-border);">' + escapeHtml(tag[1]) + '</span></div>';
      return;
    }
    let e = escapeHtml(ln);
    // [mm:ss] / [h:mm:ss] → 클릭 시 해당 시점으로 이동
    e = e.replace(/\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]/g, function(_m, a, b, c) {
      const sec = c != null ? (+a * 3600 + (+b) * 60 + (+c)) : ((+a) * 60 + (+b));
      const lbl = c != null ? (a + ':' + b + ':' + c) : (a + ':' + b);
      // 실제 버튼이라 onkeydown 을 두지 않는다 — Enter 는 브라우저가 click 으로 낸다
      return '<button type="button" class="study-ts btn-plain btn-inline" onclick="stySeek(' + sec + ')"' +
             ' title="이 시점으로 이동">[' + lbl + ']</button>';
    });
    e = e.replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');
    if(/^#{2}\s+/.test(ln))      { close(); html += '<div style="font-size:var(--font-size-sm);font-weight:var(--font-weight-bold);margin:10px 0 4px;color:var(--c-txt-dim);">' + e.replace(/^##\s+/, '') + '</div>'; }
    else if(/^#\s+/.test(ln))    { close(); html += '<div style="font-size:var(--font-size-base);font-weight:var(--font-weight-bold);margin:14px 0 6px;color:var(--c-txt);border-left:3px solid var(--c-accent);padding-left:8px;">' + e.replace(/^#\s+/, '') + '</div>'; }
    else if(/^\s*[-•*]\s+/.test(ln)) { if(!inList) { html += '<ul style="margin:4px 0 4px 18px;padding:0;">'; inList = true; } html += '<li style="margin:2px 0;">' + e.replace(/^\s*[-•*]\s+/, '') + '</li>'; }
    else if(!ln.trim())          { close(); html += '<div style="height:8px;"></div>'; }
    else                         { close(); html += '<div>' + e + '</div>'; }
  });
  close();
  return html || '<div class="study-empty">작성된 내용이 없습니다.</div>';
}

/* ── 액션 아이템 ─────────────────────────────────────────────────────────── */
function styAddAction() {
  styFlushAll();
  const s = styCur();
  if(!s) return;
  styUpdate(s.id, { actions: (s.actions || []).concat([{ aid: _styUid('a'), text: '', owner: '', due: '', done: false }]) });
  styRenderActions(); styRenderStats(); styRenderList();
}
function styToggleAction(aid, done) {
  styFlushAll();
  const s = styCur();
  if(!s) return;
  styUpdate(s.id, { actions: (s.actions || []).map(function(a) { return a.aid === aid ? Object.assign({}, a, { done: !!done }) : a; }) });
  styRenderActions(); styRenderStats(); styRenderList();
}
function styPatchAction(aid, field, value) {
  const s = styCur();
  if(!s) return;
  if(!_styState.pendingActions || _styState.pendingActions.id !== s.id) _styState.pendingActions = { id: s.id, map: {} };
  const m = _styState.pendingActions.map;
  if(!m[aid]) m[aid] = {};
  m[aid][field] = value;
  clearTimeout(_styState.actionTimer);
  _styState.actionTimer = setTimeout(styFlushActions, 500);
}
function styFlushActions() {
  clearTimeout(_styState.actionTimer);
  const p = _styState.pendingActions;
  if(!p) return;
  _styState.pendingActions = null;
  const store = styLoad();
  const s = store.sessions.find(function(x) { return x.id === p.id; });
  if(!s) return;
  s.actions = (s.actions || []).map(function(a) { return p.map[a.aid] ? Object.assign({}, a, p.map[a.aid]) : a; });
  s.updatedAt = Date.now();
  stySave(store);
  styRenderStats(); styRenderList();
}
function styDelAction(aid) {
  styFlushAll();
  const s = styCur();
  if(!s) return;
  styUpdate(s.id, { actions: (s.actions || []).filter(function(a) { return a.aid !== aid; }) });
  styRenderActions(); styRenderStats(); styRenderList();
}

/* ── AI 요약 초안 (Worker /ai, 실패 시 로컬 규칙 요약 폴백) ──────────────── */
var _styAiBusy = false, _styAiLastTs = 0;

function _styLocalSummary(s) {
  const bullets = String(s.notes || '').split('\n')
    .map(function(l) { return l.replace(/^\s*[-•*]\s+/, '').trim(); })
    .filter(function(l) { return l && !/^#/.test(l); });
  const acts = (s.actions || []).filter(function(a) { return a.text; });
  const mats = (s.files || []).map(function(f) { return f.name; })
    .concat((s.links || []).map(function(l) { return l.label || l.url; }));
  const out = ['# 요약 (자동 정리 · 규칙 기반)'];
  out.push('- 일시: ' + (s.date || '') + (s.start ? ' ' + s.start : '') + (s.end ? '~' + s.end : ''));
  if((s.members || []).length) out.push('- 참석: ' + s.members.join(', '));
  if(mats.length) out.push('- 자료: ' + mats.slice(0, 8).join(' · '));
  out.push('');
  out.push('# 핵심 논의');
  if(bullets.length) bullets.slice(0, 12).forEach(function(b) { out.push('- ' + b); });
  else out.push('- (메모가 비어 있어 정리할 내용이 없습니다)');
  out.push('');
  out.push('# 액션 아이템');
  if(acts.length) acts.forEach(function(a) { out.push('- ' + (a.done ? '[완료] ' : '') + a.text + (a.owner ? ' (' + a.owner + ')' : '') + (a.due ? ' ~' + a.due : '')); });
  else out.push('- (등록된 액션 아이템 없음)');
  return out.join('\n');
}

async function styAiSummarize() {
  styFlushAll();
  const s = styCur();
  if(!s) return;
  const btn = document.getElementById('styAiBtn'), ta = document.getElementById('styNotes');
  if(!ta || _styAiBusy) return;
  const now = Date.now();
  if(now - _styAiLastTs < 6000) { if(typeof showToast === 'function') showToast('요청 간격 6초. 잠시 후 다시 시도하세요.'); return; }

  const src = String(ta.value || '').trim();
  if(!src) { if(typeof showToast === 'function') showToast('먼저 메모를 조금이라도 작성하면 더 좋은 요약이 나옵니다.'); }

  const apply = function(text, tag) {
    const body = String(text || '').trim();
    if(!body) return;
    ta.value = (ta.value.replace(/\s+$/, '') + '\n\n' + '<!-- ' + tag + ' -->\n' + body + '\n').replace(/^\n+/, '');
    styPatchField('notes', ta.value);
    styNoteTab('view');
  };

  _styAiBusy = true; _styAiLastTs = now;
  if(btn) { btn.disabled = true; btn.textContent = '⟳ 생성 중…'; }
  try {
    let keyHash = null;
    try { keyHash = (typeof pfGetSyncKeyHash === 'function') ? await pfGetSyncKeyHash() : null; } catch(_) {}
    if(!keyHash) {
      apply(_styLocalSummary(s), 'AI 미사용 · 규칙 기반 자동 정리');
      if(typeof showToast === 'function') showToast('동기화 키가 없어 규칙 기반으로 정리했습니다. (⚙ 설정 → 동기화 키 등록 시 AI 사용)', 5000);
      return;
    }
    const snapshot = {
      유형: '스터디_회의록_요약_요청',
      제목: s.title || '', 일시: (s.date || '') + ' ' + (s.start || '') + '~' + (s.end || ''),
      장소: s.place || '', 참석자: s.members || [], 태그: s.tags || [],
      자료: (s.files || []).map(function(f) { return f.name; }).slice(0, 20)
        .concat((s.links || []).map(function(l) { return l.label || l.url; }).slice(0, 20)),
      메모원문: src.slice(0, 12000),
      기존_액션아이템: (s.actions || []).map(function(a) { return a.text; }).filter(Boolean).slice(0, 20),
    };
    // mode:'study' → Worker 가 회의록 전용 서버 고정 프롬프트를 쓴다(권장 경로).
    // question 은 mode 를 모르는 구버전 Worker 폴백용 — 신버전은 mode 를 우선해 이 문장을 무시한다.
    const question = '아래 snapshot 은 시장 데이터가 아니라 스터디 모임 메모입니다. 메모원문만 근거로 ' +
      '한국어 회의록을 작성하세요. 형식: "# 안건", "# 핵심 논의", "# 결론", "# 액션 아이템"(담당자/기한 포함) ' +
      '네 개 섹션의 불릿(-) 목록. 메모에 없는 내용은 만들어내지 마세요.';
    const r = await fetch(_cfProxyBase() + '/ai', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ keyHash: keyHash, mode: 'study', question: question, snapshot: snapshot }),
      signal: AbortSignal.timeout(45000),
    });
    const j = await r.json().catch(function() { return {}; });
    if(r.ok && j && j.ok && j.summary) {
      apply(String(j.summary).replace(/※\s*투자\s*조언이?\s*아닙니다\.?/g, '').trim(),
            'AI 초안 · ' + (j.engine || 'AI') + (j.model ? ' / ' + j.model : '') + ' · 사실 확인 필요');
      if(typeof showToast === 'function') showToast('AI 초안을 회의록 아래에 추가했습니다. 내용을 검토·수정하세요.', 4000);
    } else {
      apply(_styLocalSummary(s), 'AI 호출 실패 · 규칙 기반 자동 정리');
      if(typeof showToast === 'function') showToast('AI를 사용할 수 없어 규칙 기반으로 정리했습니다.', 4000);
    }
  } catch(_) {
    apply(_styLocalSummary(s), 'AI 호출 실패 · 규칙 기반 자동 정리');
    if(typeof showToast === 'function') showToast('네트워크 오류. 규칙 기반으로 정리했습니다.', 4000);
  } finally {
    _styAiBusy = false;
    if(btn) { btn.disabled = false; btn.textContent = '✨ AI 요약 초안'; }
  }
}

/* ── 내보내기 / 가져오기 ─────────────────────────────────────────────────── */
function _styBlobToDataUrl(blob) {
  return new Promise(function(resolve) {
    const fr = new FileReader();
    fr.onload = function() { resolve(String(fr.result || '')); };
    fr.onerror = function() { resolve(''); };
    fr.readAsDataURL(blob);
  });
}
async function styExport(withFiles) {
  styFlushAll();
  const store = styLoad();
  const payload = { schema: 'econ-study-backup', v: 1, exportedAt: new Date().toISOString(), withFiles: !!withFiles, sessions: store.sessions };
  if(withFiles) {
    const total = store.sessions.reduce(function(n, s) { return n + (s.files || []).reduce(function(m, f) { return m + (f.size || 0); }, 0); }, 0);
    if(total > 500 * 1024 * 1024 && !confirm('첨부 파일 총 ' + _styFmtSize(total) + ' 를 포함합니다. 파일이 매우 커지고 시간이 걸립니다. 계속할까요?')) return;
    if(typeof showToast === 'function') showToast('파일을 변환하는 중… 잠시 기다려 주세요.', 6000);
    payload.blobs = {};
    for(const s of store.sessions) {
      for(const f of (s.files || [])) {
        try {
          const rec = await styIdbGet(f.fid);
          if(rec && rec.blob) payload.blobs[f.fid] = await _styBlobToDataUrl(rec.blob);
        } catch(_) {}
      }
    }
  }
  const blob = new Blob([JSON.stringify(payload)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = 'study-log-' + _styTodayStr() + (withFiles ? '-full' : '') + '.json';
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(function() { URL.revokeObjectURL(url); }, 4000);
  if(typeof showToast === 'function') showToast('내보내기 완료.', 2500);
}
// data:<mime>;base64,<payload> → Blob.
//   fetch(dataUrl) 로 복원하면 CSP 의 connect-src 가 data: 스킴을 차단해(“Refused to connect”)
//   파일 포함 백업의 가져오기가 항상 실패한다. media-src 만 열어둔 정책을 넓히지 않기 위해
//   여기서 직접 디코드한다. 실패 시 null → 호출부가 건수를 세어 사용자에게 알린다.
function _styDataUrlToBlob(durl) {
  const m = /^data:([^;,]*)(;base64)?,([\s\S]*)$/.exec(String(durl || ''));
  if(!m) return null;
  const mime = m[1] || 'application/octet-stream', body = m[3] || '';
  try {
    if(!m[2]) return new Blob([decodeURIComponent(body)], { type: mime });
    const bin = atob(body), buf = new Uint8Array(bin.length);
    for(let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
    return new Blob([buf], { type: mime });
  } catch(_) { return null; }
}
function styImport(input) {
  const file = (input && input.files && input.files[0]) || null;
  if(!file) return;
  const fr = new FileReader();
  fr.onload = async function() {
    input.value = '';
    let p;
    try { p = JSON.parse(String(fr.result || '')); } catch(_) { alert('백업 파일(JSON)을 읽을 수 없습니다. 스터디 기록 백업 파일이 맞는지 확인하세요.'); return; }
    if(!p || p.schema !== 'econ-study-backup' || !Array.isArray(p.sessions)) { alert('스터디 기록 백업 파일이 아닙니다.'); return; }
    if(!confirm('기록 ' + p.sessions.length + '건을 가져옵니다. 이미 있는 기록은 덮어쓰고 새 기록은 추가합니다. 계속할까요?')) return;
    const store = styLoad();
    const idx = {};
    store.sessions.forEach(function(s, i) { idx[s.id] = i; });
    p.sessions.forEach(function(s) {
      if(idx[s.id] != null) store.sessions[idx[s.id]] = s; else store.sessions.push(s);
    });
    let fileOk = 0, fileFail = 0;
    if(p.blobs) {
      for(const s of p.sessions) {
        for(const f of (s.files || [])) {
          const durl = p.blobs[f.fid];
          if(!durl) { fileFail++; continue; }        // 텍스트만 내보낸 백업을 되살릴 때도 여기로 온다
          const b = _styDataUrlToBlob(durl);
          if(!b) { fileFail++; continue; }
          try {
            await styIdbPut({ fid: f.fid, sessionId: s.id, name: f.name, type: f.type, size: f.size, blob: b });
            fileOk++;
          } catch(e) { fileFail++; console.warn('study import blob', f.name, e); }
        }
      }
    } else {
      fileFail = p.sessions.reduce(function(n, s) { return n + (s.files || []).length; }, 0);
    }
    stySave(store, true);
    styRenderAll();
    if(typeof showToast === 'function') {
      // 파일 복원 실패를 조용히 넘기면 사용자는 기기 이관 후 첨부가 사라진 것을 뒤늦게 발견한다.
      showToast('가져오기 완료: 기록 ' + p.sessions.length + '건' +
                (fileOk ? ' · 파일 ' + fileOk + '개' : '') +
                (fileFail ? ' · 파일 ' + fileFail + '개 복원 실패(백업에 파일이 없거나 손상)' : '') + '.',
                fileFail ? 6000 : 3000);
    }
  };
  fr.readAsText(file);
}

/* ── 초기화 ──────────────────────────────────────────────────────────────── */
function initStudyPage() {
  if(!_styState.year) {
    const t = _styTodayStr();
    _styState.year = +t.slice(0, 4); _styState.month = +t.slice(5, 7); _styState.selDate = t;
  }
  if(!_styState.inited) {
    _styState.inited = true;
    const drop = document.getElementById('styDrop');
    if(drop) {
      ['dragenter', 'dragover'].forEach(function(ev) {
        drop.addEventListener(ev, function(e) { e.preventDefault(); e.stopPropagation(); drop.classList.add('dragover'); });
      });
      ['dragleave', 'drop'].forEach(function(ev) {
        drop.addEventListener(ev, function(e) { e.preventDefault(); e.stopPropagation(); drop.classList.remove('dragover'); });
      });
      drop.addEventListener('drop', function(e) {
        if(e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) styAddFiles(e.dataTransfer.files);
      });
    }
    const linkUrl = document.getElementById('styLinkUrl');
    if(linkUrl) linkUrl.addEventListener('keydown', function(e) { if(e.key === 'Enter') { e.preventDefault(); styAddLink(); } });
    // 다른 페이지로 이동하면 재생 중인 미디어를 정리해 blob URL 누수를 막는다
    window.addEventListener('beforeunload', function() { try { styFlushAll(); } catch(_) {} styClosePlayer(); });
  }
  styRenderAll();
}

// ── 경제 캘린더 ★★★ 이벤트 발표 알림 ──────────────────────────────────
const CAL_ALERTS_LS_KEY = 'econ_cal_alerts_v1';

function _calAlertsLoad() {
  try { return JSON.parse(localStorage.getItem(CAL_ALERTS_LS_KEY) || '{}') || {}; } catch(_) { return {}; }
}
function _calAlertsSave(subs) {
  try { localStorage.setItem(CAL_ALERTS_LS_KEY, JSON.stringify(subs)); } catch(_) {}
}
// 구독 키 — 정적 calEvents 에는 iso 가 없고 data.json 이벤트에는 있어, 양쪽에 공통인
// dt 의 'MM.DD' 접두사 + 이벤트명으로 매칭한다.
function _calAlertKey(e) { return `${String(e.dt || e.iso || '').slice(0, 5)}|${e.name}`; }

function calAlertSubscribed(e) {
  return !!_calAlertsLoad()[_calAlertKey(e)];
}

function toggleCalAlert(calIdx, btn) {
  const e = (typeof calEvents !== 'undefined') ? calEvents[calIdx] : null;
  if(!e) return;
  const subs = _calAlertsLoad();
  const key = _calAlertKey(e);
  if(subs[key]) {
    delete subs[key];
    _calAlertsSave(subs);
    showToast(`🔕 '${e.name}' 알림을 해제했습니다.`, 3000);
  } else {
    subs[key] = { name: e.name, iso: e.iso || '', lastAct: e.act || '', addedAt: Date.now() };
    _calAlertsSave(subs);
    // 브라우저 알림 권한 — 최초 구독 시 요청. 거부/미지원 시 인페이지 토스트로 폴백.
    if(typeof Notification !== 'undefined') {
      if(Notification.permission === 'default') {
        Notification.requestPermission().then(p => {
          if(p !== 'granted') showToast('브라우저 알림이 차단되어 페이지 내 토스트로 알려드립니다.');
        }).catch(() => {});
      } else if(Notification.permission === 'denied') {
        showToast('브라우저 알림이 차단되어 페이지 내 토스트로 알려드립니다.');
      }
    }
    showToast(`'${e.name}' 발표 시 알림을 보냅니다. (페이지가 열려 있는 동안)`, 4000);
  }
  // 벨 상태 갱신 — 캘린더 페이지가 활성일 때만 재렌더
  try {
    const pg = document.getElementById('page-calendar');
    if(pg && pg.classList.contains('active') && typeof buildCalendar === 'function') buildCalendar();
  } catch(_) {}
}

function _calNotify(title, body) {
  if(typeof Notification !== 'undefined' && Notification.permission === 'granted') {
    try { new Notification(title, { body, tag: title }); return; } catch(_) {}
  }
  showToast(`${title}. ${body}`, 10000);
}

// data.json 적용 시마다 호출 — 구독 이벤트의 실제값(act)이 새로 채워지거나 바뀌면 알림
function checkCalendarAlerts(d) {
  const subs = _calAlertsLoad();
  const keys = Object.keys(subs);
  if(!keys.length) return;
  const events = (d && d.economicCalendar && Array.isArray(d.economicCalendar.events)) ? d.economicCalendar.events : [];
  let changed = false;
  const now = Date.now();
  keys.forEach(key => {
    const sub = subs[key];
    // 90일 지난 구독은 자동 정리
    if(sub.addedAt && now - sub.addedAt > 90 * 24 * 3600 * 1000) { delete subs[key]; changed = true; return; }
    const ev = events.find(e => _calAlertKey(e) === key);
    if(!ev || !ev.act) return;
    // 한 번 알린 발표는 다시 울리지 않는다 — 발표값이 FRED 계산값에서 공식 발표값(나스닥)으로 고쳐질 때 두 번 울렸다
    if(!sub.lastAct) {
      const v = (typeof _calVsCons === 'function') ? _calVsCons(ev) : null;
      const nm = (typeof calNameText === 'function') ? calNameText(ev) : ev.name;
      _calNotify(`${nm} 발표`, `발표값 ${ev.act} · 컨센서스 ${ev.fore || '—'} · 직전 ${ev.prev || '—'}${v && v.dir !== 'eq' ? ' (' + v.text + ')' : ''}`);
      sub.lastAct = ev.act;
      changed = true;
    }
  });
  if(changed) _calAlertsSave(subs);
}

// ── 🔀 이중축 지표 비교 차트 ───────────────────────────────────────────────
const CMP_LS_KEY = 'econ_cmp_sel_v1';
const CMP_COLOR_A = getThemeColors().accent, CMP_COLOR_B = '#f5a623';
// B 시리즈 색 테마 getter — CMP_COLOR_B(#f5a623)는 라이트 흰 배경에서 2.0:1 로 판독 불가.
// 반드시 hex 리터럴 반환 (CB+'22' 알파 결합 때문에 var() 사용 금지).
function cmpColorB() { return document.documentElement.classList.contains('light') ? '#b45309' : CMP_COLOR_B; }
// 기본 b 를 ei.us.ff_rate(월간·희소 시계열)로 두면 일간 축에 null 이 대부분이라
// 첫 화면 비교차트가 사실상 빈 선이었다(감사 A2) — 밀도가 같은 일간 지수로.
let _cmpState = { a: 'idx.KOSPI', b: 'idx.SP500', period: '1Y', norm: true };
let _cmpInited = false, _cmpLastTs = null;

// 표기는 레지스트리(js/app0.js)가 단일 원천이다 — 여기 따로 두던 라벨 24종은
// 'WTI 유가' vs 'WTI 원유' 처럼 화면마다 이름이 갈리던 원인이었다(IA v3 P0).
function _cmpLabel(key, fallback) {
  const row = window.ECON_IND && window.ECON_IND.get(String(key).toLowerCase());
  return (row && row.label) || fallback || key;
}

// 선택 가능한 지표 카탈로그 — data.json 의 일별 시계열 + 경제지표 history 맵
function _cmpCatalog() {
  const d = _latestDataForIndicators;
  if(!d) return [];
  const out = [];
  const hist = d.history || {};
  Object.keys(hist.indices || {}).forEach(k => out.push({ key: 'idx.' + k, label: _cmpLabel(k), group: '주가지수' }));
  Object.keys(hist.fx || {}).forEach(k => out.push({ key: 'fx.' + k, label: _cmpLabel(k), group: '환율' }));
  Object.keys(hist.commodities || {}).forEach(k => out.push({ key: 'com.' + k, label: _cmpLabel(k), group: '원자재' }));
  const ei = d.economicIndicators || {};
  const ccName = { us: '🇺🇸', kr: '🇰🇷', jp: '🇯🇵', eu: '🇪🇺', cn: '🇨🇳', de: '🇩🇪', uk: '🇬🇧' };
  Object.keys(ei).forEach(cc => {
    Object.keys(ei[cc] || {}).forEach(k => {
      const ind = ei[cc][k];
      if(ind && ind.history && typeof ind.history === 'object' && Object.keys(ind.history).length >= 6) {
        out.push({ key: `ei.${cc}.${k}`, label: `${ccName[cc] || cc} ${ind.desc || k}`, group: '경제지표' });
      }
    });
  });
  return out;
}

// 키로 [{d:'YYYY-MM-DD', v:number}] 시계열 추출 (날짜 오름차순)
function _cmpSeries(key) {
  const d = _latestDataForIndicators;
  if(!d || !key) return [];
  const [type, ...rest] = key.split('.');
  if(type === 'idx' || type === 'fx' || type === 'com') {
    const grp = type === 'idx' ? 'indices' : type === 'fx' ? 'fx' : 'commodities';
    const arr = ((d.history || {})[grp] || {})[rest[0]] || [];
    return arr.filter(p => p && p.date && p.close != null).map(p => ({ d: p.date, v: +p.close }));
  }
  if(type === 'ei') {
    const ind = ((d.economicIndicators || {})[rest[0]] || {})[rest[1]];
    if(!ind || !ind.history) return [];
    return Object.entries(ind.history)
      .filter(([, v]) => v != null && isFinite(+v))
      .map(([dt, v]) => ({ d: dt, v: +v }))
      .sort((a, b) => a.d < b.d ? -1 : 1);
  }
  return [];
}

function _cmpLabelOf(key) {
  const c = _cmpCatalog().find(m => m.key === key);
  return c ? c.label : key;
}

function _cmpFillSelect(sel, catalog, value) {
  const groups = {};
  catalog.forEach(m => { (groups[m.group] = groups[m.group] || []).push(m); });
  sel.innerHTML = Object.keys(groups).map(g =>
    `<optgroup label="${g}">` + groups[g].map(m => `<option value="${m.key}">${escapeHtml(m.label)}</option>`).join('') + '</optgroup>').join('');
  if(catalog.some(m => m.key === value)) sel.value = value;
}

function initCompareTool() {
  const selA = document.getElementById('cmpSelA');
  if(!selA || !_latestDataForIndicators) return;
  const ts = _latestDataForIndicators.lastUpdated || null;
  if(_cmpInited && ts === _cmpLastTs) return;   // 데이터 변동 없으면 재렌더 생략 (1~3분 폴링 플리커 방지)
  _cmpLastTs = ts;
  const catalog = _cmpCatalog();
  if(!catalog.length) return;
  if(!_cmpInited) {
    try {
      const saved = JSON.parse(localStorage.getItem(CMP_LS_KEY) || 'null');
      if(saved && saved.a && saved.b) _cmpState = { ..._cmpState, ...saved };
    } catch(_) {}
    _cmpInited = true;
    // 저장된 기간 버튼 상태 복원
    document.querySelectorAll('#cmpPeriodBtns .tab-btn').forEach(b => {
      const act = b.dataset.p === _cmpState.period;
      b.classList.toggle('active', act);
      b.style.background = act ? getThemeColors().accent : 'transparent';
      b.style.color = act ? 'var(--c-on-accent)' : 'var(--c-txt-dim)';
    });
    _cmpSyncNormBtn();
  }
  // 상태값 검증 후 채우기 — 종전에는 '옵션을 채운 뒤 select.value 를 상태로 되읽어',
  // 카탈로그가 아직 부분(실시간 전용 1차 로드)일 때 첫 옵션(KOSPI)으로 떨어진 값이
  // 상태·저장까지 오염돼 'KOSPI vs KOSPI'가 나왔다(감사 A2). 이제 상태가 기준이고,
  // 무효하면 밀도 있는 기본 쌍(a≠b 보장)으로 교정한다.
  const _has = k => catalog.some(m => m.key === k);
  const _dense = k => { try { return _cmpSeries(k).length >= 30; } catch(_) { return false; } };
  if(!_has(_cmpState.a)) _cmpState.a = ['idx.KOSPI', 'idx.SP500'].find(k => _has(k) && _dense(k)) || catalog[0].key;
  if(!_has(_cmpState.b) || _cmpState.b === _cmpState.a) {
    _cmpState.b = ['idx.SP500', 'fx.USDKRW', 'idx.KOSDAQ'].find(k => _has(k) && _dense(k) && k !== _cmpState.a)
      || (catalog.find(m => m.key !== _cmpState.a && _dense(m.key)) || catalog.find(m => m.key !== _cmpState.a) || catalog[0]).key;
  }
  _cmpFillSelect(selA, catalog, _cmpState.a);
  _cmpFillSelect(document.getElementById('cmpSelB'), catalog, _cmpState.b);
  cmpRender();
}

function cmpOnSelectChange() {
  _cmpState.a = document.getElementById('cmpSelA').value;
  _cmpState.b = document.getElementById('cmpSelB').value;
  try { localStorage.setItem(CMP_LS_KEY, JSON.stringify(_cmpState)); } catch(_) {}
  cmpRender();
}

function cmpSwap() {
  [_cmpState.a, _cmpState.b] = [_cmpState.b, _cmpState.a];
  const sa = document.getElementById('cmpSelA'), sb = document.getElementById('cmpSelB');
  if(sa) sa.value = _cmpState.a;
  if(sb) sb.value = _cmpState.b;
  try { localStorage.setItem(CMP_LS_KEY, JSON.stringify(_cmpState)); } catch(_) {}
  cmpRender();
}

// 추천 조합 프리셋 — 카탈로그에 실존하는 키 쌍만 적용 (데이터 미수집 시 무시)
function cmpApplyPreset(a, b) {
  const cat = _cmpCatalog();
  if(!cat.some(m => m.key === a) || !cat.some(m => m.key === b)) return;
  _cmpState.a = a; _cmpState.b = b;
  const sa = document.getElementById('cmpSelA'), sb = document.getElementById('cmpSelB');
  if(sa) sa.value = a;
  if(sb) sb.value = b;
  try { localStorage.setItem(CMP_LS_KEY, JSON.stringify(_cmpState)); } catch(_) {}
  cmpRender();
}

function cmpSetPeriod(p, btn) {
  _cmpState.period = p;
  try { localStorage.setItem(CMP_LS_KEY, JSON.stringify(_cmpState)); } catch(_) {}
  document.querySelectorAll('#cmpPeriodBtns .tab-btn').forEach(b => {
    b.classList.remove('active');
  });
  if(btn) { btn.classList.add('active'); }
  cmpRender();
}

// 지수화 토글 (UX 4.1) — 두 지표의 시작점을 100으로 환산해 단일 축으로 등락률만 비교.
// 이중축은 시작 스케일 차이로 기울기 착시가 생기기 쉬워, 순수 변화율 비교 모드를 제공한다.
function _cmpSyncNormBtn() {
  const btn = document.getElementById('cmpNormBtn');
  if(!btn) return;
  const on = !!_cmpState.norm;
  // seed-toggle-button — .active 하나가 aria-pressed 를 따라 세운다(인라인 칠하기 금지, 6차 C3)
  btn.classList.toggle('active', on);
  btn.setAttribute('aria-pressed', on ? 'true' : 'false');
}
function cmpToggleNorm() {
  _cmpState.norm = !_cmpState.norm;
  try { localStorage.setItem(CMP_LS_KEY, JSON.stringify(_cmpState)); } catch(_) {}
  _cmpSyncNormBtn();
  cmpRender();
}

function _cmpCutoff(period) {
  if(period === 'ALL') return null;
  const months = { '3M': 3, '6M': 6, '1Y': 12, '3Y': 36 }[period] || 12;
  const dt = new Date();
  dt.setMonth(dt.getMonth() - months);
  return dt.toISOString().slice(0, 10);
}

function cmpRender() {
  if(typeof Chart === 'undefined') return;
  // 안 열린 화면의 캔버스면 미뤄 둔다(구조 통일 U10) — 비교 차트는 홈에만 있는데
  // 어느 화면을 열어도 258개 라벨로 다시 그려지고 있었다.
  const canvas = (typeof econChartLive === 'function')
    ? econChartLive('compareChart', cmpRender)
    : document.getElementById('compareChart');
  if(!canvas) return;
  const cutoff = _cmpCutoff(_cmpState.period);
  const filt = s => cutoff ? s.filter(p => p.d >= cutoff) : s;
  const A = filt(_cmpSeries(_cmpState.a)), B = filt(_cmpSeries(_cmpState.b));
  const labels = [...new Set([...A.map(p => p.d), ...B.map(p => p.d)])].sort();
  const mapA = Object.fromEntries(A.map(p => [p.d, p.v]));
  const mapB = Object.fromEntries(B.map(p => [p.d, p.v]));
  const labA = _cmpLabelOf(_cmpState.a), labB = _cmpLabelOf(_cmpState.b);
  const tc = (typeof getThemeColors === 'function') ? getThemeColors() : { txt: '#8d90a2', grid: '#2a2e3d55' };
  // 지수화 모드 — 표시 구간 내 첫 유효값을 100으로 환산 (단일 축, 순수 변화율 비교)
  const norm = !!_cmpState.norm;
  const rebase = map => {
    const base = labels.map(d => map[d]).find(v => v != null && isFinite(v) && v !== 0);
    if(base == null) return labels.map(() => null);
    return labels.map(d => map[d] != null ? map[d] / base * 100 : null);
  };
  const dataA = norm ? rebase(mapA) : labels.map(d => mapA[d] ?? null);
  const dataB = norm ? rebase(mapB) : labels.map(d => mapB[d] ?? null);
  const CB = cmpColorB();   // 테마별 B 색 — 라이트에서 판독 가능한 갈색으로
  if(charts['compareChart']) { try { charts['compareChart'].destroy(); } catch(_) {} }
  charts['compareChart'] = new Chart(canvas, {
    type: 'line',
    data: {
      labels,
      datasets: [
        { label: labA, data: dataA, yAxisID: 'yA',
          borderColor: CMP_COLOR_A, backgroundColor: CMP_COLOR_A + '22',
          borderWidth: 2, pointRadius: 0, pointHitRadius: 6, tension: 0.3, spanGaps: true },
        { label: labB, data: dataB, yAxisID: norm ? 'yA' : 'yB',
          borderColor: CB, backgroundColor: CB + '22',
          borderWidth: 2, pointRadius: 0, pointHitRadius: 6, tension: 0.3, spanGaps: true },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: true, labels: { color: tc.txt, usePointStyle: true, pointStyle: 'line', font: { size: 11 } } },
        ...(norm ? { tooltip: { callbacks: { label: c =>
          `${c.dataset.label}: ${c.parsed.y == null ? '-' : c.parsed.y.toFixed(2)} (첫날 = 100, ${(c.parsed.y - 100) >= 0 ? '+' : ''}${(c.parsed.y - 100).toFixed(2)}%)` } } } : {}),
      },
      // 축 타이틀에 지표명 명기 — 축-시리즈 매칭이 색상 단독 의존에서 벗어남 (색각 이상·인쇄 대응)
      scales: norm ? {
        x: { ticks: { color: tc.txt, maxTicksLimit: 10, font: { size: 10 } }, grid: { color: tc.grid } },
        yA: { position: 'left', ticks: { color: tc.txt, font: { size: 10 } }, grid: { color: tc.grid },
              title: { display: true, text: '지수화 (첫날 = 100)', color: tc.txt, font: { size: 10 } } },
      } : {
        x: { ticks: { color: tc.txt, maxTicksLimit: 10, font: { size: 10 } }, grid: { color: tc.grid } },
        // _fixedTickColor — 테마 전환(rebuildChartsForTheme) 시에도 데이터셋과 같은 색 유지
        yA: { position: 'left',  ticks: { color: CMP_COLOR_A, font: { size: 10 } }, grid: { color: tc.grid }, _fixedTickColor: CMP_COLOR_A,
              title: { display: true, text: labA, color: CMP_COLOR_A, font: { size: 10 } } },
        yB: { position: 'right', ticks: { color: CB, font: { size: 10 } }, grid: { drawOnChartArea: false }, _fixedTickColor: CB,
              title: { display: true, text: labB, color: CB, font: { size: 10 } } },
      },
    },
  });
  try { canvas.setAttribute('aria-label', `${labA} · ${labB} 지표 비교 차트${norm ? ' (첫날 = 100)' : ' (왼쪽, 오른쪽 축)'}`); } catch(_) {}
  // YoY — 주 시리즈 A(dataset 0)만 전년 오버레이. 지수화(norm) 모드에서는 스케일이 달라 비활성.
  { if(!norm){ const _fa = _cmpSeries(_cmpState.a) || [];
      registerYoY('compareChart', { mode:'date', dispDates:labels, fullDates:_fa.map(p=>p.d), fullValues:_fa.map(p=>p.v), tol:10, primary:0, color:CMP_COLOR_A, tension:0.3 });
    } else registerYoY('compareChart', null);
    applyYoY('compareChart'); }
  const last = s => s.length ? s[s.length - 1] : null;
  const la = last(A), lb = last(B), fmt = v => (+v).toLocaleString('ko-KR', { maximumFractionDigits: 2 });
  const info = document.getElementById('cmpInfo');
  if(info) {
    if(!(la && lb)) info.textContent = '선택한 지표의 기간별 데이터가 아직 없습니다.';
    else if(norm) {
      const lastIdx = arr => { for(let i = arr.length - 1; i >= 0; i--) if(arr[i] != null) return arr[i]; return null; };
      const na = lastIdx(dataA), nb = lastIdx(dataB);
      const chg = v => v == null ? '-' : `${(v - 100) >= 0 ? '+' : ''}${(v - 100).toFixed(2)}%`;
      info.innerHTML = `⚖ 지수화 모드 (첫날 = 100). <span style="color:${CMP_COLOR_A};">● ${escapeHtml(labA)}</span> ${chg(na)} &nbsp;·&nbsp; <span style="color:${CB};">● ${escapeHtml(labB)}</span> ${chg(nb)}`;
    } else {
      info.innerHTML = `<span style="color:${CMP_COLOR_A};">● ${escapeHtml(labA)}</span> ${fmt(la.v)} (${la.d}) &nbsp;·&nbsp; <span style="color:${CB};">● ${escapeHtml(labB)}</span> ${fmt(lb.v)} (${lb.d})`;
    }
  }
}

// ── ↕ 대시보드 홈 위젯 드래그 정렬 + 표시/숨김 (UX 2.1) ─────────────────────
const DND_KPI_LS_KEY = 'econ_home_kpi_order_v1';
// 섹션 순서 — v2 로 이행(신설 watch 를 kpi 뒤에 끼워 넣고 미지 id 제거).
// 초기화가 아니라 이행이다: 사용자가 정렬해 둔 순서를 버리지 않는다.
const DND_SEC_LS_KEY = 'econ_home_sec_order_v2';
(function migrateSecOrderV2(){
  try {
    if(localStorage.getItem(DND_SEC_LS_KEY)) return;
    const old = JSON.parse(localStorage.getItem('econ_home_sec_order_v1') || 'null');
    if(!Array.isArray(old) || !old.length) return;
    const KNOWN = ['brief','kpi','watch','main','compare','bottom'];
    const next = old.filter(s => KNOWN.indexOf(s) >= 0);
    const at = next.indexOf('kpi');
    if(next.indexOf('watch') < 0) next.splice(at >= 0 ? at + 1 : next.length, 0, 'watch');
    localStorage.setItem(DND_SEC_LS_KEY, JSON.stringify(next));
    localStorage.removeItem('econ_home_sec_order_v1');
  } catch(_) {}
})();
const SEC_HIDDEN_LS_KEY = 'econ_home_hidden_v1';
const SEC_NAMES = { brief: '오늘의 브리핑', kpi: '핵심 지표 KPI', main: '주요 차트', compare: '지표 비교 차트', bottom: '등락 Top10 · 뉴스' };
let _dndEl = null, _dndType = null;

function _getHiddenSecs() {
  try { const a = JSON.parse(localStorage.getItem(SEC_HIDDEN_LS_KEY) || '[]'); return Array.isArray(a) ? a : []; } catch(_) { return []; }
}
function _setHiddenSecs(arr) { try { localStorage.setItem(SEC_HIDDEN_LS_KEY, JSON.stringify(arr)); } catch(_) {} }

function hideHomeSec(key) {
  const el = document.querySelector(`#page-dashboard .home-sec[data-sec="${key}"]`);
  if(el) el.style.display = 'none';
  const hidden = _getHiddenSecs();
  if(!hidden.includes(key)) { hidden.push(key); _setHiddenSecs(hidden); }
  renderHiddenSecBar();
}
function restoreHomeSec(key) {
  const el = document.querySelector(`#page-dashboard .home-sec[data-sec="${key}"]`);
  if(el) el.style.display = '';
  _setHiddenSecs(_getHiddenSecs().filter(k => k !== key));
  renderHiddenSecBar();
  // 다시 보이게 된 캔버스 차트가 0px 로 그려져 있을 수 있어 리사이즈 트리거
  try { window.dispatchEvent(new Event('resize')); } catch(_) {}
}
// 숨긴 위젯 복원 바 — 숨긴 섹션이 있을 때만 대시보드 상단에 표시
function renderHiddenSecBar() {
  const page = document.getElementById('page-dashboard');
  if(!page) return;
  let bar = document.getElementById('hiddenSecBar');
  const hidden = _getHiddenSecs();
  if(!hidden.length) { if(bar) bar.remove(); return; }
  if(!bar) {
    bar = document.createElement('div');
    bar.id = 'hiddenSecBar';
    bar.style.cssText = 'display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:var(--font-size-xs);color:var(--c-txt-dim,#a4a8bc);margin-bottom:10px;';
    page.insertBefore(bar, page.firstChild);
  }
  bar.innerHTML = '<span>숨긴 필드:</span>' + hidden.map(k =>
    `<button onclick="restoreHomeSec('${k}')" title="필드 다시 표시" style="font-size:var(--font-size-sm);padding:2px 10px;border:1px dashed var(--c-border);border-radius:var(--r-full);background:transparent;color:var(--c-primary);cursor:pointer;">👁 ${SEC_NAMES[k] || k}</button>`).join('');
}

function applyHomeLayout() {
  try {
    const secOrder = JSON.parse(localStorage.getItem(DND_SEC_LS_KEY) || 'null');
    if(Array.isArray(secOrder) && secOrder.length) {
      const page = document.getElementById('page-dashboard');
      secOrder.forEach(k => {
        const el = page.querySelector(`.home-sec[data-sec="${k}"]`);
        if(el) page.appendChild(el);
      });
    }
  } catch(_) {}
  try {
    const kpiOrder = JSON.parse(localStorage.getItem(DND_KPI_LS_KEY) || 'null');
    if(Array.isArray(kpiOrder) && kpiOrder.length) {
      const grid = document.getElementById('homeKpiGrid');
      kpiOrder.forEach(id => {
        const el = document.getElementById(id);
        if(el && grid && el.parentNode === grid) grid.appendChild(el);
      });
    }
  } catch(_) {}
  // 숨긴 섹션 적용 (2.1)
  try {
    _getHiddenSecs().forEach(k => {
      const el = document.querySelector(`#page-dashboard .home-sec[data-sec="${k}"]`);
      if(el) el.style.display = 'none';
    });
    renderHiddenSecBar();
  } catch(_) {}
}

function _dndSaveOrders() {
  try {
    localStorage.setItem(DND_SEC_LS_KEY, JSON.stringify(
      [...document.querySelectorAll('#page-dashboard .home-sec')].map(s => s.dataset.sec)));
    localStorage.setItem(DND_KPI_LS_KEY, JSON.stringify(
      [...document.querySelectorAll('#homeKpiGrid .kpi-card')].map(c => c.id)));
  } catch(_) {}
}

function initHomeDnd() {
  // 섹션 드래그 — 우상단 ⠿ 핸들을 잡았을 때만 draggable 활성화 (내부 버튼/차트 조작과 충돌 방지)
  document.querySelectorAll('#page-dashboard .home-sec').forEach(sec => {
    const h = document.createElement('div');
    h.className = 'sec-drag-handle';
    h.title = '드래그하여 섹션 순서 변경';
    h.textContent = '⠿';
    h.addEventListener('mousedown', () => { sec.draggable = true; });
    h.addEventListener('mouseup',   () => { sec.draggable = false; });
    sec.appendChild(h);
    // 위젯 숨김 토글 (2.1) — 안 보는 섹션은 숨겨 정보 밀도를 낮춘다 (상단 복원 바로 되돌리기)
    const hide = document.createElement('button');
    hide.className = 'sec-hide-btn';
    hide.title = `'${SEC_NAMES[sec.dataset.sec] || '이 필드'}' 숨기기 (상단 복원 바에서 다시 표시)`;
    hide.textContent = '✕';
    hide.addEventListener('click', ev => { ev.stopPropagation(); hideHomeSec(sec.dataset.sec); });
    sec.appendChild(hide);
    sec.addEventListener('dragstart', ev => {
      if(!sec.draggable) { ev.preventDefault(); return; }
      _dndEl = sec; _dndType = 'sec';
      sec.classList.add('dnd-dragging');
      ev.dataTransfer.effectAllowed = 'move';
      try { ev.dataTransfer.setData('text/plain', 'sec'); } catch(_) {}
    });
    sec.addEventListener('dragend', () => {
      sec.classList.remove('dnd-dragging');
      sec.draggable = false;
      _dndEl = null; _dndType = null;
      _dndSaveOrders();
    });
    sec.addEventListener('dragover', ev => {
      if(_dndType !== 'sec' || !_dndEl || _dndEl === sec) return;
      ev.preventDefault();
      const r = sec.getBoundingClientRect();
      sec.parentNode.insertBefore(_dndEl, ev.clientY < r.top + r.height / 2 ? sec : sec.nextSibling);
    });
  });
  // KPI 카드 드래그 — 카드 전체를 잡아 좌우 재배열
  document.querySelectorAll('#homeKpiGrid .kpi-card').forEach(card => {
    card.draggable = true;
    card.addEventListener('dragstart', ev => {
      _dndEl = card; _dndType = 'kpi';
      card.classList.add('dnd-dragging');
      ev.dataTransfer.effectAllowed = 'move';
      try { ev.dataTransfer.setData('text/plain', 'kpi'); } catch(_) {}
    });
    card.addEventListener('dragend', () => {
      card.classList.remove('dnd-dragging');
      _dndEl = null; _dndType = null;
      _dndSaveOrders();
    });
    card.addEventListener('dragover', ev => {
      if(_dndType !== 'kpi' || !_dndEl || _dndEl === card) return;
      ev.preventDefault();
      const r = card.getBoundingClientRect();
      card.parentNode.insertBefore(_dndEl, ev.clientX < r.left + r.width / 2 ? card : card.nextSibling);
    });
  });
}

// ── ● 지연 데이터 글로벌 상태 칩 (UX 2.4) ──────────────────────────────────
// 카드마다 흩어져 있던 '15분 지연' 경고문을 단일 상시 표시 칩으로 일원화.
// 좌하단 플로팅이 본문을 가린다는 피드백으로 사이드바 정적 마크업으로 이전됨 —
// 이 함수는 마크업 누락 시에만 사이드바에 보강 삽입하는 안전망.
/* ── 시장 상태 배지(기획안 §C4) ────────────────────────────────────────
   왜: 우리 화면의 숫자는 소스마다 갱신 주기가 다르다(10분·1시간·일 1회·PC 스냅샷).
   "지금 보는 값이 어느 장의 것인가"를 먼저 말해야 나머지 as-of 표기가 의미를 갖는다.
   휴장 판정은 data.json.marketCalendarKr(KRX 확정) 를 먼저 믿고, 날짜가 오늘이
   아니면 주말만 걸러낸다(Nager 폴백은 여기 두지 않는다 — 배지 하나가 네트워크를
   부르지 않게). KRX 정규장 09:00~15:30, 애프터마켓은 20:00 까지(2026 확대). */
function econMarketStatus(now) {
  var d = new Date(now || Date.now());
  // KST 고정 — 로컬 시간대가 무엇이든 한국장 기준으로 읽는다
  var kst = new Date(d.getTime() + (d.getTimezoneOffset() * 60000) + (9 * 3600000));
  var dow = kst.getDay(), hm = kst.getHours() * 60 + kst.getMinutes();
  var ymd = kst.getFullYear() + '-' + String(kst.getMonth() + 1).padStart(2, '0') + '-' + String(kst.getDate()).padStart(2, '0');
  var holiday = false;
  try {
    var cal = (typeof econData === 'function' ? econData() : null);
    var t = cal && cal.marketCalendarKr && cal.marketCalendarKr.today;
    if (t && t.date === ymd) holiday = (t.open === false);
  } catch (_) {}
  if (dow === 0 || dow === 6 || holiday) return { label: '휴장', open: false, hint: '주말·공휴일: 직전 거래일 종가' };
  if (hm >= 540 && hm <= 930)  return { label: 'KRX 정규장', open: true,  hint: '09:00~15:30 · 시세 최대 15분 지연' };
  if (hm > 930 && hm <= 1200)  return { label: '애프터마켓', open: true,  hint: '15:40~20:00 시간외 단일가' };
  if (hm > 1200 || hm < 540)   return { label: '장마감', open: false, hint: '정규장 종료: 종가 기준' };
  return { label: '장마감', open: false, hint: '' };
}
function renderMarketStatus() {
  var el = document.getElementById('mktStatus');
  if (!el) return;
  var s = econMarketStatus();
  el.textContent = s.label;
  el.hidden = false;
  el.dataset.open = s.open ? '1' : '0';
  el.title = s.label + (s.hint ? ': ' + s.hint : '');
}

function initGlobalDelayChip() {
  if(document.getElementById('globalDelayChip')) return;
  const sb = document.getElementById('sidebar');
  if(!sb) return;
  const chip = document.createElement('div');
  chip.id = 'globalDelayChip';
  chip.title = '이 화면의 시세는 최대 15분 늦게 반영됩니다.\n무료 시세 출처를 쓰므로 현재가가 최대 15분까지 지연될 수 있습니다.\n(카카오톡 종목 알림은 장중 1분마다 확인해 보통 1~2분 안에 보냅니다)';
  chip.innerHTML = '<span class="dot"></span>Market Data 15m Delayed';
  sb.appendChild(chip);
}

/* ═══ Phase 3 (2026-08) — 위젯 접기 · 페이지 목차 칩 · 위젯 신선도 칩 ═══
   원칙: 홈 home-sec 시스템(숨김/정렬)의 완성된 패턴을 재사용한다 — 상태는 localStorage,
   다시 보일 때 resize 디스패치로 0px 캔버스 소생(restoreHomeSec 와 동일). */

// ── 1) 위젯 접기 — .widget-title 클릭으로 본문만 접힘/펼침 ──────────────
// 3상태 접힘 — unset / collapsed / expanded.
// unset 이 필요한 이유: '기본 접힘' 위젯(지표 비교)을 사용자가 펼친 것과, 아직
// 아무 선택도 없는 상태를 구분해야 새 기본값이 사용자의 선택을 덮지 않는다.
var WCOLLAPSE_LS = 'econ_widget_collapse_v2';
// 메르 렌즈의 '이벤트·재고'·'민감도 매트릭스'는 2026-09-29 개편으로 접힘 묶음(.econ-fold) 뒤로 갔다 —
// 접힘을 열었는데 그 안의 위젯이 또 접혀 있으면 두 번 눌러야 하므로 여기서 뺐다.
var WCOLLAPSE_DEFAULT_COLLAPSED = ['지표 비교 차트'];   // 제목 부분일치(모든 폭)
// 모바일(<768)에서만 기본 접힘 — L3(차트·등락·뉴스)은 '왜·어떻게'를 묻는 층이라
// 첫 스크롤에서 답할 필요가 없다. 사용자가 펼치면 그 선택은 저장된다.
// L2(지수표·분위기)까지 넣은 이유: 390 폭에서 L1+L2 만으로 1,600px 를 써서 홈이
// 3.7 화면이었다. 값 자체는 상단 브리핑 스트립·KPI 4카드가 이미 한 줄로 보여준다.
// 이 목록은 '제목 텍스트 부분일치'로 위젯을 고른다 — 제목을 고치면 여기도 고쳐야 한다
// (IA v3 P1 에서 'KOSPI 지수'→'KOSPI 추이', '글로벌 주요 지수'→'글로벌 지수'로 바뀌었고,
//  그때 이 목록을 빠뜨려 390 홈이 1,763 → 3,696px 로 부풀었다).
var WCOLLAPSE_DEFAULT_COLLAPSED_NARROW = ['KOSPI 추이', '등락 Top10', '최신 경제 뉴스',
                                          '글로벌 지수', '시장 분위기',
                                          // (메르 렌즈 무거운 4블록은 접힘 묶음이 맡는다 — 2026-09-29)
                                          // 2026-09-29 가독성 P2·P3 — 390 화면수 ≤3.0(R3). 주식 Top10 4표(486px×4) ·
                                          // 투자자 성과 요약(514) · 부동산 하위 3위젯 · 원자재 섹터 차트 4·LME·금속·운임.
                                          'Top10', '연도별 성과 요약', '주택담보대출', '주택 거래', '대출 규제', '지역별 등락률',
                                          '원자재 현물 가격',   // 원자재 탭 390 = 3.4화면 → 표(400px)를 접어 3.0 아래로. 값은 WTI 차트 머리와 결론 줄이 말한다
                                          // 주식시장은 표 6개 83행이 한 화면에 이어졌다 — 대표 2표만 펼친다
                                          'ETF 상승', 'ETF 하락', '거래대금 Top20', '토스증권 체결',
                                          '업종 등락',   // KRX 전일 업종 10줄(≈360px) — 390 화면수 상한을 지키려 접어 둔다
                                          // §C6(2026-09-19) — 390 에서 거시 4.5화면 · 부동산 4.2화면(M5 기준 4.0).
                                          // 뉴스 625px · 청약 299px · 공급 213px 는 '왜·어떻게' 층이라 첫 스크롤에서
                                          // 답할 필요가 없다. 펼친 선택은 그대로 저장된다.
                                          '거시경제 관련 뉴스', '청약 경쟁률', '전세·주택 공급 지표',   // 2026-10-01 공급 4행이 들며 개명
                                          // 구조 통일 S5(2026-09-21) — 수집만 하던 지표 15건을 이 표에 올리면서
                                          // 카드가 47→62 로 늘어 390 거시가 4.05화면이 됐다(M5 상한 4.0).
                                          // 값은 위 국가·주제 차트가 이미 보여준다 — 전체 목록은 펼쳐서 본다.
                                          '전체 지표'];
function _wcLoadMap(){
  try { return JSON.parse(localStorage.getItem(WCOLLAPSE_LS) || '{}') || {}; } catch(_) { return {}; }
}
function _wcSaveMap(m){ try { localStorage.setItem(WCOLLAPSE_LS, JSON.stringify(m)); } catch(_) {} }
(function migrateCollapseV2(){
  try {
    if(localStorage.getItem(WCOLLAPSE_LS)) return;
    const old = JSON.parse(localStorage.getItem('econ_widget_collapse_v1') || 'null');
    if(!Array.isArray(old)) return;
    const m = {};
    old.forEach(k => { m[k] = 'collapsed'; });
    localStorage.setItem(WCOLLAPSE_LS, JSON.stringify(m));
    localStorage.removeItem('econ_widget_collapse_v1');
  } catch(_) {}
})();
// 옛 Set 기반 호출부와의 호환 — 읽기는 map, 쓰기는 상태값
function _wcLoad(){
  const m = _wcLoadMap();
  return new Set(Object.keys(m).filter(k => m[k] === 'collapsed'));
}
function _wcSave(s){
  const m = _wcLoadMap();
  Object.keys(m).forEach(k => { if(m[k] === 'collapsed' && !s.has(k)) m[k] = 'expanded'; });
  s.forEach(k => { m[k] = 'collapsed'; });
  _wcSaveMap(m);
}
// 제목 텍스트 — 안에 든 아이콘 버튼('refresh' 리거처) 텍스트는 뺀다
function _wcLabel(t){
  try {
    var c = t.cloneNode(true);
    c.querySelectorAll('button,a,select,input,.w-fresh-chip').forEach(function(x){ x.remove(); });
    return (c.textContent || '').trim().slice(0, 30);
  } catch(_) { return (t.textContent || '').trim().slice(0, 30); }
}
function _wcSetState(w, t, collapsed){
  w.classList.toggle('w-collapsed', collapsed);
  // aria-expanded 는 실제 버튼(.w-toggle-btn)에 둔다 — 제목 div 가 아니라.
  var btn = t.querySelector('.w-toggle-btn');
  if(btn){
    btn.setAttribute('aria-expanded', String(!collapsed));
    btn.setAttribute('aria-label', (collapsed ? '펼치기: ' : '접기: ') + _wcLabel(t));
  }
  // 접혀 있던 동안 0px 로 그려진 Chart.js 캔버스 소생 — restoreHomeSec 패턴
  if(!collapsed){ try { window.dispatchEvent(new Event('resize')); } catch(_) {} }
}
function initWidgetCollapse(){
  var saved = _wcLoad();
  document.querySelectorAll('#mainContent .widget').forEach(function(w){
    // 제외: 클릭 내비게이션 카드, <details> 위젯(네이티브 토글 보유)
    if(w.hasAttribute('onclick') || w.tagName === 'DETAILS') return;
    var t = w.querySelector('.widget-title');
    if(!t || t.closest('.widget') !== w) return;
    // 헤더 줄 = 타이틀에서 위로 올라가 위젯의 직계 자식이 되는 첫 요소.
    // 깊이 2로 고정돼 있던 탓에 .widget > .econ-head > .econ-head__main > .widget-title
    // 구조(메인 차트카드)가 빠져 홈 최대 위젯 770px 이 접히지 않았다.
    var head = null;
    for(var n = t; n && n !== w; n = n.parentElement){
      if(n.parentElement === w){ head = n; break; }
    }
    if(!head) return;
    // 헤더가 위젯의 유일한 자식이면 접어도 감출 게 없다 — 클릭만 되고 아무 일도
    // 일어나지 않는 가짜 토글이 생긴다(AI 브리핑 Callout).
    if(w.children.length < 2) return;
    head.classList.add('w-head');
    t.classList.add('w-toggle');
    // 제목 자체를 role="button" 으로 만들면, 제목 안에 든 새로고침 버튼·신선도
    // 버튼이 '버튼 안의 버튼'이 된다(접근성 트리 파손). 전용 토글 버튼을 하나
    // 붙이고 제목은 마우스 편의용 클릭 영역으로만 남긴다(P5).
    var tgBtn = document.createElement('button');
    tgBtn.type = 'button';
    tgBtn.className = 'w-toggle-btn btn-plain btn-inline';
    tgBtn.setAttribute('aria-controls', w.id || '');
    if(!w.id){ tgBtn.removeAttribute('aria-controls'); }
    var key = (w.closest('.page') ? w.closest('.page').id : 'x') + '|' + (t.textContent || '').trim().slice(0, 40);
    // 미선택(unset) 기본값 — 기본 접힘 목록에 해당하면 접은 상태로 시작한다
    var state = _wcLoadMap()[key];
    var narrow = (window.innerWidth || 1024) < 768;
    var defaults = WCOLLAPSE_DEFAULT_COLLAPSED.concat(narrow ? WCOLLAPSE_DEFAULT_COLLAPSED_NARROW : []);
    var startCollapsed = state ? state === 'collapsed'
      : defaults.some(function(m){ return (t.textContent || '').indexOf(m) >= 0; });
    t.appendChild(tgBtn);
    if(window.econOrderTools) window.econOrderTools(t);
    tgBtn.addEventListener('click', function(ev){ ev.stopPropagation(); onToggle(ev); });
    _wcSetState(w, t, startCollapsed);
    function onToggle(ev){
      // 타이틀 안의 인터랙티브 요소(신선도 칩·링크·버튼)는 통과
      if(ev.target !== tgBtn && ev.target.closest('button,a,select,input,label,.w-fresh-chip')) return;
      var willCollapse = !w.classList.contains('w-collapsed');
      _wcSetState(w, t, willCollapse);
      var s = _wcLoad(); willCollapse ? s.add(key) : s.delete(key); _wcSave(s);
    }
    t.addEventListener('click', onToggle);
  });
}

// ── 2) 페이지 목차 칩 — 긴 페이지 상단에 섹션 바로가기 (h2 로 문서 아웃라인 복구) ──
// 대상은 title 텍스트 부분일치로 찾는다 — id 하드코딩보다 마크업 변경에 강하다.
// 화면 머리는 열 곳 모두 같은 한 줄이다(구조 통일 S6). 실측에서 10화면이 정확히 반반으로
// 갈려 있었다 — 다섯은 여기 등록돼 화면 이름이 눈에 보였고, 나머지 다섯은 `h2.sr-only` 라
// 읽기 도구에만 이름이 있었다. 화면을 옮겼을 때 "여기가 어디인지"를 눈으로 확인할 수 있는
// 화면과 없는 화면이 섞여 있던 것이 '화면마다 시작이 다르다'의 실체였다.
var PAGE_TOC = {
  'page-dashboard':  { title: '대시보드 홈', items: [
    { label: '핵심 지표',   sel: '#homeSecKpi' },
    { label: 'AI 브리핑',   sel: '#homeSecBrief' },
    { label: '시장 분위기', sel: '#homeSecWatch' },
    { label: '지수·등락',   sel: '#homeSecMain' },
    { label: '지표 비교',   sel: '#homeSecCompare' },
    { label: '뉴스',        sel: '#homeSecBottom' } ] },
  'page-equity':     { title: '주식시장', items: [
    { label: '글로벌 지수', m: '글로벌 지수 현황' },
    { label: '수급',        m: '투자자별 순매매' },
    { label: '등락 Top10',  m: 'KOSPI 상승 Top10' },
    { label: 'ETF',         m: 'ETF 상승 Top10' },
    { label: '거래대금',    m: '거래대금 Top20' },
    { label: '체결 Top20',  m: '토스증권 체결 Top20' } ] },
  'page-calendar':   { title: '경제 일정', items: [
    { label: '캘린더',   m: '캘린더' },
    { label: '일정 표',  m: '경제 이벤트 일정' },
    { label: '관련 뉴스', m: '경제 이벤트 관련 뉴스' } ] },
  'page-notes':      { title: '분석 노트', items: [
    { label: '저장된 노트', m: '저장된 노트' },
    { label: '전체 요약',   m: '전체 요약' },
    { label: '세부 메모',   m: '세부 주제별 메모' } ] },
  'page-study':      { title: '스터디 기록', items: [
    { label: '기록 목록',   m: '기록 목록' },
    { label: '데이터 관리', m: '데이터 관리' } ] },
  'page-market':     { title: '시장 지표', items: [
    { label: 'LME 재고',   m: 'LME 금속 창고 재고', tabText: '원자재' },
    { label: '금속 심층',  m: 'Heavy Metal Stats',  tabText: '원자재' },
    { label: '해상운임',   m: '운송 운임지수',       tabText: '원자재' },
    { label: '기후 ENSO',  sel: '#ensoCard',        tabText: '원자재' } ] },
  'page-macro':      { title: '거시경제', items: [
    { label: '국가·주제 차트', sel: '#macroContent' },
    { label: '전체 지표',      m: '주요 경제 지표 전체' } ] },
  'page-realestate': { title: '부동산', items: [
    { label: '가격지수',    m: '아파트 가격지수 추이' },
    { label: '지역 등락',   m: '지역별 등락률' },
    { label: '대출 규제',   m: '대출 규제 현황' },
    { label: '청약 경쟁률', m: '청약 경쟁률' },
    { label: '🇺🇸 미국',     m: '미국 지역별 Case-Shiller', tabText: '미국' } ] },
  'page-investor':   { title: '주요 투자자', items: [
    { label: '교차 비교',  m: '글로벌 연기금 자산배분' },
    { label: '수익률',     m: '연도별 수익률' },
    { label: '자산 배분',  m: '자산 배분 현황' },
    { label: '보유 종목',  m: '국내주식 Top 10' } ] },
  // 2026-09-29 가독성 개편 — 무거운 블록 7개는 접힘 묶음 뒤로 갔다. 목차는 첫 화면의 네 층만 가리킨다.
  'page-merlens':    { title: '메르 렌즈', items: [
    { label: '오늘의 결론', sel: '#merlensLead' },
    { label: '지금 볼 것',  sel: '#merlensWatch' },
    { label: '전이 경로',   sel: '#merlensChain' },
    { label: '전체 자료',   sel: '#merlensFolds' } ] },
};
function _tocTarget(page, it){
  if(it.sel) return page.querySelector(it.sel);
  var ts = page.querySelectorAll('.widget-title');
  for(var i = 0; i < ts.length; i++){
    if((ts[i].textContent || '').indexOf(it.m) !== -1) return ts[i].closest('.widget') || ts[i];
  }
  return null;
}
function _tocClickTab(page, txt){
  var btns = page.querySelectorAll('.tab-btn');
  for(var i = 0; i < btns.length; i++){
    if((btns[i].textContent || '').indexOf(txt) !== -1){ btns[i].click(); return; }
  }
}
function buildPageTocs(){
  Object.keys(PAGE_TOC).forEach(function(pid){
    var page = document.getElementById(pid);
    if(!page || page.querySelector('.page-toc')) return;
    var cfg = PAGE_TOC[pid];
    var bar = document.createElement('nav');
    bar.className = 'page-toc';
    bar.setAttribute('aria-label', cfg.title + ' 섹션 바로가기');
    var h = document.createElement('h2');
    h.className = 'page-toc-h'; h.textContent = cfg.title;
    bar.appendChild(h);
    cfg.items.forEach(function(it){
      var a = document.createElement('a');
      a.textContent = it.label; a.href = '#';
      a.addEventListener('click', function(ev){
        ev.preventDefault();
        try {
          if(it.tabText) _tocClickTab(page, it.tabText);   // 숨은 탭 안이면 먼저 활성화
          requestAnimationFrame(function(){
            var el = _tocTarget(page, it);
            if(!el) return;
            // 접힘 묶음(.econ-fold) 안이면 먼저 편다 — 알약(aria-controls)을 눌러 주소 v= 도 따라간다
            var panel = el.closest ? el.closest('.econ-fold__panel') : null;
            if(panel && !panel.classList.contains('open') && panel.id){
              var pill = page.querySelector('.econ-fold__btn[aria-controls="' + panel.id + '"]'); if(pill) pill.click();
            }
            // 접힌 위젯이면 펼치고 이동
            if(el.classList && el.classList.contains('w-collapsed')){
              var tg = el.querySelector('.w-toggle'); if(tg) tg.click();
            }
            el.classList.add('w-anchor-target');
            el.scrollIntoView({ behavior: 'smooth', block: 'start' });
          });
        } catch(_) {}
      });
      bar.appendChild(a);
    });
    page.insertBefore(bar, page.firstElementChild);
    // 같은 이름을 읽기 도구에만 적어 두던 숨은 제목은 걷어낸다 — 이제 목차 머리가
    // 그 이름을 눈에도 적는다. 둘 다 두면 한 화면에 제목이 두 번 들린다.
    var srH = page.querySelector('h2.sr-only');
    if(srH && (srH.textContent || '').trim() === cfg.title) srH.remove();
  });
}

// ── 3) 위젯 신선도 칩 — dataHealth 를 '그 지표를 보여주는 제목' 옆에 붙인다 ──────
// 옛 방식은 (페이지, 제목 문자열, 경로 접두) 7쌍을 손으로 적어둔 표였다. 지표 레지스트리가
// 생기면서 그 표가 필요 없어졌다 — 제목이 어떤 지표인지 레지스트리가 알고, 그 지표의
// data 경로가 dataHealth 항목과 맞으면 칩을 단다(IA v3 P3). 정상이면 아무 것도 안 붙인다.
// 판정표 항목이 이 지표 경로에 해당하는가. 현재가(indices.KOSPI 등)는 판정표에서
// history.indices.KOSPI 로 판정되므로 그 경로도 같은 지표로 본다(2026-09-24 — 종전엔
// 현재가 위젯이 판정과 영영 매칭되지 않아 기준일이 늘 '수집 시각'이었다).
function _healthHit(p, dataPath){
  var cands = [dataPath, 'history.' + dataPath];
  return cands.some(function(dp){
    return p === dp || dp.indexOf(p + '.') === 0 || dp.indexOf(p + ':') === 0
        || p.indexOf(dp + '.') === 0 || p.indexOf(dp + ':') === 0;
  });
}
function _healthItemsFor(dataPath){
  var h = window._dataHealth;
  if(!h || !Array.isArray(h.items) || h.items.length < 5 || !dataPath) return [];
  return h.items.filter(function(it){ return _healthHit(it.path || '', dataPath); });
}
function _healthWorstFor(dataPath){
  var worst = null;
  var items = _healthItemsFor(dataPath);
  items.forEach(function(it){
    if(it.state !== 'stale' && it.state !== 'failed' && it.state !== 'missing') return;
    if(!worst || (it.ageDays || 9999) > (worst.ageDays || 9999)) worst = it;
  });
  if(worst) return worst;
  // 늦거나 깨진 것이 없어도 값 자체가 의심스럽거나(범위 밖) 직전 값이면 알린다 —
  // 숫자는 멀쩡해 보여서 사용자가 스스로는 알 수 없다. 검증 필요가 이전 값보다 먼저.
  return items.filter(function(it){ return it.state === 'suspect'; })[0]
      || items.filter(function(it){ return it.state === 'preserved' || it.preserved === true; })[0]
      || null;
}
/* 판정표 항목 → 칩 문구·툴팁·색. 정상이면 null(침묵). suspect=범위 밖 값(reason 이 툴팁),
   preserved=이번 수집이 실패해 직전 값을 보여주는 중. 색은 기존 경고 토큰만 쓴다. */
function _healthChipSpec(it){
  if(!it) return null;
  var warn = 'var(--c-warn,#f0c75e)', bad = 'var(--ind-neg)';
  if(it.state === 'suspect') return { text: '검증 필요', color: warn, tip: (it.reason || '범위 밖 값') };
  if(it.state === 'stale')   return { text: '지연 ' + it.ageDays + '일', color: warn, tip: '' };
  if(it.state === 'failed')  return { text: '갱신 실패', color: bad, tip: '' };
  if(it.state === 'missing') return { text: '데이터 없음', color: bad, tip: '' };
  if(it.state === 'preserved' || it.preserved === true) return { text: '이전 값', color: warn, tip: '데이터 갱신에 실패해 이전 값 표시 중' };
  return null;
}
function _healthChipEl(it, cls){
  var sp = _healthChipSpec(it);
  if(!sp) return null;
  var chip = document.createElement('button');
  chip.type = 'button';
  chip.className = cls + ' btn-plain btn-inline';
  chip.style.color = sp.color;
  chip.textContent = sp.text;
  chip.title = (sp.tip ? sp.tip + ': ' : '') + it.path + '. 기준일 ' + (it.asOf || '알 수 없음') + ' · 누르면 시스템 진단';
  chip.addEventListener('click', function(ev){
    ev.stopPropagation();
    try { showPage('settings'); setTimeout(runDiagnostics, 300); } catch(_) {}
  });
  return chip;
}
// 제목이 아니라 값 칸(id)이 지표 하나인 자리 — 값 칸 → 판정표 경로. 칩은 그 칸의 부모 끝에 붙는다
// (부동산 카드 · 주식시장 KOSDAQ 등락 기준일 꼬리표 · 시장 폭 줄 · 업종 등락 기준일 꼬리표).
var _ID_HEALTH = { krReAptSaleVal:'realestate.kr.apt_price_idx_kr', krReAptJnsVal:'realestate.kr.jns_price_idx_kr',
  krReTradeCnt:'realestate.kr.trade_count_kr', krReAvgJeonse:'realestate.kr.avg_jeonse_price_kr',
  krReSemiJeonse:'realestate.kr.semi_jeonse_idx_kr', krReUnsold:'realestate.kr.unsold_total_kr',
  krReStart:'realestate.kr.housing_start_kr', krRePermit:'realestate.kr.housing_permit_kr',
  krReComplete:'realestate.kr.housing_complete_kr',
  equityMoverAsOf:'stockMovers.kosdaqGainers', equityBreadthKospi:'marketBreadth.kospi',
  equityBreadthKosdaq:'marketBreadth.kosdaq', equitySectorAsOf:'sectorMoves' };
function applyIdHealthChips(){
  Object.keys(_ID_HEALTH).forEach(function(id){
    var el = document.getElementById(id);
    if(!el) return;
    var old = el.parentNode.querySelector('.w-fresh-chip[data-for="' + id + '"]');
    if(old) old.remove();
    var it = _healthWorstFor(_ID_HEALTH[id]);
    var chip = it ? _healthChipEl(it, 'w-fresh-chip') : null;
    if(!chip) return;
    chip.dataset['for'] = id;
    el.parentNode.appendChild(chip);
  });
}
/* 정상인 지표의 데이터 기준일 — 판정표가 준 as-of 중 가장 늦은 것. 없으면 null
   (그때만 전역 수집 시각으로 내려간다). */
function _healthAsOfFor(dataPath){
  var best = null;
  _healthItemsFor(dataPath).forEach(function(it){
    if(it.asOf && (!best || it.asOf > best)) best = it.asOf;
  });
  return best;
}
/* 이 위젯이 보여주는 값의 기준 시점 — 지표별 as_of 가 있으면 그것, 없으면
   파이프라인 갱신 시각. 화면에는 띄우지 않고 data-asof/title 로만 남긴다(§C4).
   "정상이면 침묵" 원칙과 "언제 것인지 알 수 있어야 한다"를 동시에 만족시키는 방법:
   눈에 보이는 경고는 이상할 때만, 확인 수단(툴팁·게이트)은 항상. */
function _globalAsOf(){
  try {
    var d = (typeof econData === 'function') ? econData() : null;
    return (d && (d.lastUpdated || d.generatedAt)) ||
           (window._lastServerDataTs || window._lastRealDataTs || '');
  } catch(_) { return ''; }
}
function _stampAsOf(t, asof, note){
  if(!t) return;
  // data-asof-own = 위젯이 자기 자료의 기준일을 이미 아는 경우(전일 확정치 등) — 수집 시각보다 그것을 쓴다
  var v = asof || t.dataset.asofOwn || _globalAsOf();
  if(!v) return;
  t.dataset.asof = String(v);
  var txt = '기준 시점 ' + String(v).replace('T', ' ').slice(0, 16);
  t.title = note ? (txt + ' · ' + note) : txt;
}
function applyWidgetFreshChips(root){
  var scope = root || document;
  scope.querySelectorAll('.widget-title').forEach(function(t){
    var name = (typeof econTitleText === 'function') ? econTitleText(t) : (t.textContent || '').trim();
    var row = (window.ECON_IND && name && name.length <= 24) ? window.ECON_IND.find(name) : null;
    var old = t.querySelector('.w-fresh-chip');
    if(old) old.remove();
    var worst = row ? _healthWorstFor(row.data) : null;
    // 정상일 때는 침묵한다 — 늘 떠 있는 칩은 경고가 아니다. 대신 기준일은 수집 시각이 아니라
    // 그 지표의 as-of 로 새긴다(툴팁·data-asof).
    if(!worst) { _stampAsOf(t, row ? _healthAsOfFor(row.data) : null, row ? '데이터 기준일' : ''); return; }
    _stampAsOf(t, worst.asOf, worst.state === 'stale' ? ('지연 ' + worst.ageDays + '일') : worst.state);
    var chip = _healthChipEl(worst, 'w-fresh-chip');
    if(!chip) { _stampAsOf(t, row ? _healthAsOfFor(row.data) : null, '데이터 기준일'); return; }
    t.appendChild(chip);
  });
  try { applyIdHealthChips(); } catch(_) {}  // 부동산 카드·시장 폭 등은 제목이 아니라 값 칸 기준
}


// ── 4) 홈 메인차트 저빈도 컨트롤 서랍(⋯) 토글 ──────────────────────────
function toggleMainChartMore(btn){
  var row = document.getElementById('mainChartMoreRow');
  if(!row) return;
  var open = row.hidden;                       // hidden 이 열림/닫힘의 단일 계약
  row.hidden = !open;
  btn.setAttribute('aria-expanded', String(open));
}

window.addEventListener('load', () => {
  try { applyHomeLayout(); } catch(_) {}
  try { initHomeDnd(); } catch(_) {}
  try { initWidgetCollapse(); } catch(_) {}   // Phase 3 — 위젯 접기
  try { buildPageTocs(); } catch(_) {}        // Phase 3 — 페이지 목차 칩
  try { initGlobalDelayChip(); } catch(_) {}
  try { renderMarketStatus(); setInterval(renderMarketStatus, 60000); } catch(_) {}   // §C4 시장 상태
  // data.json 이 이미 적용된 경우(applyRealData 가 먼저 돈 경우) 비교 차트 즉시 초기화
  try { initCompareTool(); } catch(_) {}
  // 브리핑 스트립 — 데이터 도착 전에도 '다음 일정' 칩은 정적 calEvents 로 선표시
  try { renderBriefStrip(_latestDataForIndicators || {}); } catch(_) {}
  try { renderRiskLight(_latestDataForIndicators); } catch(_) {}
  try { updateAiQaVisibility(); } catch(_) {}
});
