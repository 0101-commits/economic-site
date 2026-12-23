// watchdog 깨움 칸 — 국내 장중 5분, 그 밖 30분.
import assert from 'node:assert/strict';
import { watchSlot } from './worker.js';

const at = (s) => new Date(s + '+09:00');
const hourly = (day, hour) => new Set(Array.from({ length: 60 }, (_, m) => watchSlot(at(`${day}T${hour}:${String(m).padStart(2, '0')}:00`))).filter(Boolean));

assert.equal(hourly('2026-12-23', '10').size, 12, '장중은 5분마다');
assert.equal(hourly('2026-12-23', '20').size, 2, '장 밖은 30분마다');
assert.equal(hourly('2026-12-25', '10').size, 2, '휴장일은 30분마다');
assert.equal(hourly('2026-12-26', '10').size, 2, '주말은 30분마다');
assert.equal(watchSlot(at('2026-12-23T10:05:00')), null);
assert.equal(watchSlot(at('2026-12-23T10:03:00')), watchSlot(at('2026-12-23T10:04:00')), ':04 는 :03 의 보강');
console.log('watch tick 통과');
