// 기준가 규칙의 Worker 사본이 공용 사례를 통과하는가. 실행: node cloudflare-worker/test_quotebase.mjs
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { pickBase, chartQuery } from './quotebase.js';

const cases = JSON.parse(fs.readFileSync(new URL('../scripts/tests/fixtures/quote_base_cases.json', import.meta.url), 'utf8'));
for (const c of cases) {
  const g = pickBase(c.symbol, c.chart.chart.result[0], c.range === '1d');
  assert.equal(g.baseDate, c.baseDate, c.name);
  if (c.base == null) assert.equal(g.base, null, c.name);
  else assert.ok(Math.abs(g.base / c.base - 1) < 1e-5, c.name);
}
// 옛 화면 사본은 원본과 글자까지 같다
const src = fs.readFileSync(new URL('./quotebase.js', import.meta.url), 'utf8').replace(/\r\n/g, '\n');
const old = fs.readFileSync(new URL('../js/app1.js', import.meta.url), 'utf8').replace(/\r\n/g, '\n');
assert.ok(old.includes(src.slice(src.indexOf('const DAY')).replaceAll('export ', '').trimEnd()), 'js/app1.js 의 기준가 사본이 원본과 다르다');
const at = s => Date.parse(s);
assert.equal(chartQuery('CL=F', at('2026-12-22T23:30:00Z')).range, '1d');   // 미 동부 18:30
assert.equal(chartQuery('CL=F', at('2026-12-22T22:30:00Z')).range, '5d');   // 17:30
assert.equal(chartQuery('CL=F', at('2026-07-22T22:30:00Z')).range, '1d');   // 서머타임 18:30
assert.equal(chartQuery('KRW=X', 0).interval, '30m');
assert.equal(chartQuery('BTC-USD', 0).interval, '30m');
assert.equal(chartQuery('ZW=F', at('2026-12-22T23:30:00Z')).range, '5d');   // 곡물 저녁 거래는 20시부터
assert.equal(chartQuery('ZW=F', at('2026-12-23T01:30:00Z')).range, '1d');
assert.equal(chartQuery('^VIX', at('2026-12-22T23:30:00Z')).range, '5d');
console.log(`OK 기준가 공용 사례 ${cases.length}건`);
