import { test } from 'node:test'
import assert from 'node:assert/strict'
import { allArticles, keywordArticles, watchArticles } from './newsView.ts'
import type { NewsBundle } from './bundle.ts'

const b: NewsBundle = {
  topics: {
    주식: [
      { title: '삼성전자 7% 급등', url: 'u1', at: '2026-12-03T14:00:00+09:00', tags: ['005930'], kw: ['AI'] },
      { title: '코스피 상승', url: 'u2', at: '2026-12-03T15:00:00+09:00', tags: ['kospi'] },
    ],
    외환: [
      { title: '삼성전자 7% 급등', url: 'u1', at: '2026-12-03T14:00:00+09:00', tags: ['usdkrw'] },
      { title: '시각 없는 기사', url: 'u3', kw: ['AI'] },
    ],
  },
  byCode: { '000660': [{ title: 'SK하이닉스 신고가', url: 'u4', at: '2026-12-03T13:00:00+09:00', tags: ['kospi'] }] },
}

test('뉴스: 주제끼리 겹친 기사는 한 번 · 칩은 합친다 · 최신순(시각 없으면 뒤)', () => {
  const got = allArticles(b)
  assert.deepEqual(got.map(x => x.url), ['u2', 'u1', 'u3'])
  assert.deepEqual(got[1].tags, ['005930', 'usdkrw'])
  assert.deepEqual(allArticles(null), [])
})

test('뉴스: 관심 종목 기사 = 종목별 기사 + 칩이 겹치는 주제 기사, 관심 칩이 앞', () => {
  const got = watchArticles(b, ['000660', 'usdkrw'])
  assert.deepEqual(got.map(x => x.url), ['u1', 'u4'])
  assert.deepEqual(got[0].tags, ['usdkrw', '005930'])
  assert.deepEqual(got[1].tags, ['000660', 'kospi'])
  assert.deepEqual(watchArticles(b, []), [])
  assert.deepEqual(watchArticles(b, ['035720']), [])
})

test('뉴스: 키워드 기사는 수집기가 단 kw 로만', () => {
  assert.deepEqual(keywordArticles(b, 'AI').map(x => x.url), ['u1', 'u3'])
  assert.deepEqual(keywordArticles(b, '없음'), [])
})
