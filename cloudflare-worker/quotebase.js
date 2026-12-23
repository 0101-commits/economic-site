// 시세 등락률의 기준가 — scripts/quote_base.py 의 사본. 규칙과 까닭은 그 파일 머리말에 있다.
//   두 파일은 scripts/tests/fixtures/quote_base_cases.json 의 같은 사례를 통과해야 한다(test_quotebase.mjs · test_quote_base.py).
const DAY = 86400_000, KST = 9 * 3600_000, FUT_ROLL_HOUR = 18, KRW_CLOSE_MIN = 15 * 60 + 30, KRW_BAR_MIN = 30;
const pos = v => { const n = v == null || v === '' ? NaN : Number(v); return Number.isFinite(n) && n > 0 ? n : null; };
const dayOf = ms => new Date(ms).toISOString().slice(0, 10);
const dow = day => new Date(day + 'T00:00:00Z').getUTCDay();
const weekend = day => dow(day) === 0 || dow(day) === 6;
const shift = (day, n) => dayOf(Date.parse(day + 'T00:00:00Z') + n * DAY);
const prevWeekday = day => { let d = shift(day, -1); while (weekend(d)) d = shift(d, -1); return d; };
const NONE = { base: null, baseDate: null };

export function kindOf(sym) {
  const s = String(sym || '').toUpperCase();
  return s.endsWith('=F') ? 'futures' : s.endsWith('KRW=X') ? 'krw' : s.endsWith('=X') ? 'fx' : s.endsWith('-USD') ? 'crypto' : 'session';
}

const GRAINS = ['ZW', 'ZC', 'ZS', 'ZL', 'ZM', 'KE'], SOFTS = ['KC', 'SB', 'CC', 'CT', 'OJ'];
const rollHour = sym => { const r = String(sym).toUpperCase().slice(0, -2); return SOFTS.includes(r) ? 99 : GRAINS.includes(r) ? 20 : FUT_ROLL_HOUR; };
const nyHour = now => Number(new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hour: '2-digit', hourCycle: 'h23' }).format(now));
/** 기호 → 조회 범위(요청은 늘 하나). 선물은 미 동부 18시(곡물 20시)부터 자정까지만 1일 조회여야 직전 정산가를 준다. */
export function chartQuery(sym, now) {
  const k = kindOf(sym);
  if (k === 'krw' || k === 'crypto') return { range: '5d', interval: '30m' };
  return { range: k === 'futures' && nyHour(now) >= rollHour(sym) ? '1d' : '5d', interval: '1d' };
}
export const chartUrl = (sym, now) => {
  const q = chartQuery(sym, now);
  return `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(sym)}?range=${q.range}&interval=${q.interval}`;
};

/** chart 응답의 result[0] → {base, baseDate}. 확인하지 못하면 둘 다 null. dayRange = 범위 1일로 물은 응답. */
export function pickBase(sym, res, dayRange) {
  const m = (res && res.meta) || {}, rt = m.regularMarketTime, off = (m.gmtoffset || 0) * 1000, kind = kindOf(sym);
  if (typeof rt !== 'number') return NONE;
  const ts = (res && res.timestamp) || [];
  const closes = (res && res.indicators && res.indicators.quote && res.indicators.quote[0] && res.indicators.quote[0].close) || [];
  if (kind === 'krw') {
    let day = dayOf(rt * 1000 + KST);
    while (weekend(day)) day = shift(day, -1);
    let want = prevWeekday(day), base = null;
    const days = ts.map(t => dayOf(t * 1000 + KST)).filter(d => d < day && !weekend(d)).sort();
    if (days.length && days[days.length - 1] < want) want = days[days.length - 1];   // 봉이 하나도 없는 평일 = 외환 휴장
    ts.forEach((t, i) => {
      const at = new Date(t * 1000 + KST), c = pos(closes[i]), min = at.getUTCHours() * 60 + at.getUTCMinutes();
      if (c != null && dayOf(at) === want && min >= KRW_CLOSE_MIN - 90 && min <= KRW_CLOSE_MIN - KRW_BAR_MIN) base = c;
    });
    return base ? { base, baseDate: want } : NONE;
  }
  if (kind === 'crypto') {
    const want = shift(dayOf(rt * 1000), -1), bars = ts.map((t, i) => [new Date(t * 1000), pos(closes[i])]).filter(b => dayOf(b[0]) === want);
    const good = bars.filter(b => b[1] != null && (bars.length === 1 || b[0].getUTCHours() >= 23));
    return good.length ? { base: good[good.length - 1][1], baseDate: want } : NONE;
  }
  const local = rt * 1000 + off, day = dayOf(local);
  if (kind === 'futures' && new Date(local).getUTCHours() >= FUT_ROLL_HOUR) {
    const base = dayRange ? pos(m.chartPreviousClose) : null;
    return base ? { base, baseDate: weekend(day) ? prevWeekday(day) : day } : NONE;
  }
  const bars = new Map();
  ts.forEach((t, i) => {
    const d = dayOf(t * 1000 + off), c = pos(closes[i]);
    if (d < day && !weekend(d)) bars.set(d, c ?? bars.get(d) ?? null);
  });
  const last = [...bars.keys()].sort().pop();
  if (!last || bars.get(last) == null) return NONE;
  return { base: bars.get(last), baseDate: last };
}
