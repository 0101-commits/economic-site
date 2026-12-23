// 칸 꼬리표 모음 — 묶음 칸(scripts/build_bundles.py Quotes.item)이 싣는 자료 상태를 화면 글로 바꾼다(점검 판 3 · 4, 7단계).
// 값이 없으면 아무것도 적지 않는다(옛 묶음 · 일부 칸만 가진 묶음도 그대로 그린다).
import { kindTag } from './read.ts'

export type TagInfo = {
  kind?: string | null; revisedFrom?: unknown; unofficial?: boolean | null; flag?: string | null; carry?: string | null
  monthlyAvg?: { value: number; period?: string | null } | null
}

const FLAGS = new Set(['원천보다 늦음', '두 기간 섞임', '되돌아감', '검증 필요', '기준일 없음'])

/** 큰 숫자 옆 꼬리표 글 목록: 종류(속보 · 잠정 · 수정) · 비공식 · 판정 상태 · 이어 씀. 주의가 필요한 것(warn)은 따로 표시한다. */
export function itemTags(it: TagInfo | null | undefined): { text: string; warn: boolean }[] {
  if (!it) return []
  const out: { text: string; warn: boolean }[] = []
  const k = kindTag(it.kind) ?? (it.revisedFrom ? '수정' : null)
  if (k) out.push({ text: k, warn: false })
  if (it.unofficial) out.push({ text: '비공식', warn: true })
  if (it.flag && FLAGS.has(it.flag)) out.push({ text: it.flag, warn: true })
  if (it.carry && /^이어 씀\(\d+시간\)$/.test(it.carry)) out.push({ text: it.carry, warn: true })
  return out
}

/** 월평균 보조선: 「11월 평균」 값. 기간을 못 읽으면 「월평균」. */
export function monthAvgRef(it: TagInfo | null | undefined): { value: number; label: string } | null {
  const m = it?.monthlyAvg
  if (!m || typeof m.value !== 'number' || !Number.isFinite(m.value)) return null
  const mm = /^\d{4}-(\d{2})/.exec(String(m.period ?? ''))
  return { value: m.value, label: mm ? `${+mm[1]}월 평균` : '월평균' }
}
