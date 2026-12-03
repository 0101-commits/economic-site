// 관심 그룹(판 2 과제 3) — 순수 함수만. 저장 · 훅은 lib/watch.ts, 서버 문서 칸은 lib/personal/remote.ts(watchGroups), Worker _sanitizePrefs 가 같은 규칙.
// 그룹 = 이름 + 관심 목록(econ_watch_v1)의 부분집합. 관심 목록이 곧 「기본」 그룹이라 그룹에 넣으면 관심에도 들어 있다 —
// 별 · 발송기(관심 = 별표) · 옛 화면은 그룹을 몰라도 된다. 이름이 곧 열쇠다(같은 이름 둘 없음).
// 이 파일은 타입 표기 외의 TypeScript 전용 문법을 쓰지 않는다. node --test 로 바로 돌린다(watchGroups.test.ts).

export type WatchGroup = { name: string; ids: string[] }
export const GROUP_MAX = 10, NAME_MAX = 20, IDS_MAX = 100

/** 저장본 · 서버 문서 → 그룹 목록. 깨진 칸 · 빈 이름 · 겹친 이름은 빼고 앞 10개. watch 를 주면 그 안의 id 만 남긴다(관심에서 뺀 종목은 그룹에서도 빠진다). */
export function normGroups(raw: unknown, watch?: readonly string[]): WatchGroup[] {
  if (!Array.isArray(raw)) return []
  const inWatch = watch ? new Set(watch) : null
  const out: WatchGroup[] = [], names = new Set<string>()
  for (const g of raw) {
    if (out.length >= GROUP_MAX) break
    if (!g || typeof g !== 'object' || typeof (g as WatchGroup).name !== 'string') continue
    const name = (g as WatchGroup).name.trim().slice(0, NAME_MAX)
    if (!name || names.has(name)) continue
    names.add(name)
    const ids = Array.isArray((g as WatchGroup).ids) ? (g as WatchGroup).ids : []
    out.push({ name, ids: [...new Set(ids.filter((x): x is string => typeof x === 'string' && (!inWatch || inWatch.has(x))))].slice(0, IDS_MAX) })
  }
  return out
}

/** 그룹 이름을 고칠 수 있나 — 안 되면 까닭(화면 문구), 되면 null. old = 바꾸는 그룹(이름 고치기). */
export function nameProblem(groups: readonly WatchGroup[], name: string, old?: string): string | null {
  const n = name.trim()
  if (!n) return '이름을 적어 주세요'
  if (n.length > NAME_MAX) return `이름은 ${NAME_MAX}자까지예요`
  if (n !== old && groups.some(g => g.name === n)) return '같은 이름의 그룹이 있어요'
  if (old == null && groups.length >= GROUP_MAX) return `그룹은 ${GROUP_MAX}개까지 만들 수 있어요`
  return null
}

export const addGroup = (groups: readonly WatchGroup[], name: string): WatchGroup[] =>
  nameProblem(groups, name) ? [...groups] : [...groups, { name: name.trim(), ids: [] }]
export const renameGroup = (groups: readonly WatchGroup[], old: string, name: string): WatchGroup[] =>
  nameProblem(groups, name, old) ? [...groups] : groups.map(g => (g.name === old ? { ...g, name: name.trim() } : g))
export const removeGroup = (groups: readonly WatchGroup[], name: string): WatchGroup[] => groups.filter(g => g.name !== name)
/** 그룹에 넣고 빼기(on 이 없으면 뒤집기). 넣을 때 관심 목록에 없으면 부르는 쪽이 관심에도 넣는다(lib/watch.ts). */
export function setMember(groups: readonly WatchGroup[], name: string, id: string, on?: boolean): WatchGroup[] {
  return groups.map(g => {
    if (g.name !== name) return g
    const has = g.ids.includes(id), want = on ?? !has
    return want === has ? g : { ...g, ids: want ? [...g.ids, id].slice(0, IDS_MAX) : g.ids.filter(x => x !== id) }
  })
}
/** 관심에서 뺀 id 를 모든 그룹에서 뺀다. */
export const dropEverywhere = (groups: readonly WatchGroup[], id: string): WatchGroup[] =>
  groups.map(g => (g.ids.includes(id) ? { ...g, ids: g.ids.filter(x => x !== id) } : g))
