// 시장 목차(components/market/parts.tsx Toc)의 셈: 지금 켤 칩 하나와 칩 차례. 화면을 모르고 칸의 자리만 받는다.
// 예전에는 조금이라도 보이는 칸의 칩을 모두 켜서 폰에서 한 번에 넷까지 켜졌다(2026-12-29 실측: 70자리 중 55자리에서 둘 이상).

/** 화면에 놓인 차례대로의 칸. key = data-toc, top = 화면 위에서 잰 자리(px) */
export type Spot = { key: string; top: number }

/** 붙은 목차 줄 바닥에서 이만큼 아래 선에 걸린 칸을 지금 칸으로 본다. 칩을 누르면 칸 머리가 줄 바닥에서 폰 46 · PC 48 아래에 서므로 그보다 조금 크다. */
export const TOC_LINE = 52

/**
 * 지금 켤 칸 하나. 선을 지나간 마지막 칸이고, 칩이 없는 칸이면 그 앞의 칩 있는 칸(앞에 없으면 첫 칩).
 * PC 처럼 옆으로 나란한 칸은 그 줄에서 칩이 있는 첫 칸. 화면 맨 아래에 닿으면 마지막 칩.
 */
export function currentToc(spots: readonly Spot[], chips: ReadonlySet<string>, line: number, atEnd = false): string | null {
  const own = spots.filter(s => chips.has(s.key))
  if (!own.length) return null
  if (atEnd) return own[own.length - 1].key
  let last = -1
  spots.forEach((s, i) => { if (s.top <= line) last = i })
  if (last < 0) return own[0].key
  const beside = spots.filter(s => Math.abs(s.top - spots[last].top) < 1 && chips.has(s.key))
  if (beside.length) return beside[0].key
  for (let i = last; i >= 0; i--) if (chips.has(spots[i].key)) return spots[i].key
  return own[0].key
}

/** 칩을 칸이 화면에 놓인 차례(keys)로 늘어놓는다. 같은 칸을 가리키는 칩끼리는 적힌 차례 그대로, 화면에 없는 칸의 칩은 뒤로. */
export function inPageOrder<T>(items: readonly T[], to: (o: T) => string, keys: readonly string[]): T[] {
  const at = (o: T) => { const i = keys.indexOf(to(o)); return i < 0 ? keys.length : i }
  return items.map((o, i) => [o, i] as const).sort((a, b) => at(a[0]) - at(b[0]) || a[1] - b[1]).map(([o]) => o)
}
