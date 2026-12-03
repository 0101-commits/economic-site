// 관심 목록 — 지표 id(종목은 코드) 배열을 localStorage econ_watch_v1 에 둔다.
// 같은 화면의 별(띠 카드 · 표 행 · 관심 패널)이 한 저장소를 보고, 다른 탭에서 바꿔도 따라온다.
// 관심 그룹(판 2 과제 3)은 econWatchGroups_v1 = [{ name, ids }] — 관심 목록의 부분집합(lib/watchGroups.ts). 칸이 없으면(그룹을 만든 적 없음) 서버 문서에도 안 싣는다.
// 다른 기기와 맞추는 것(/prefs 로 올리고 받기)은 lib/personal/sync.ts 가 두 열쇠를 읽고 쓴다.
import { useSyncExternalStore } from 'react'
import { storeKey } from './personal/who'
import { addGroup, dropEverywhere, normGroups, removeGroup, renameGroup, setMember, type WatchGroup } from './watchGroups'

// 열쇠 이름은 사람마다 갈린다(who.ts storeKey) — 마스터 · 로그아웃은 econ_watch_v1 그대로, 멤버는 econ_watch_v1:uid.
const key = () => storeKey('econ_watch_v1')
const gkey = () => storeKey('econWatchGroups_v1')
const subs = new Set<() => void>()
let cache: string[] | null = null, cacheKey = ''
let gcache: WatchGroup[] | null = null, gcacheKey = ''

function read(): string[] {
  const k = key()
  if (cache && cacheKey === k) return cache   // 사람이 바뀌면 이름이 달라져 다시 읽는다
  cacheKey = k
  try {
    // 현행 화면(js/app4.js MY 레일)의 즐겨찾기 econ_fav_v1 도 같은 지표 id 배열이다 — 새 화면을 처음 열면 이어받는다(같은 origin 이라 저장소가 같다).
    const raw = localStorage.getItem(k) ?? (k === 'econ_watch_v1' ? localStorage.getItem('econ_fav_v1') : null) ?? '[]'   // 옛 즐겨찾기는 마스터(옛 이름)만 이어받는다
    const v = JSON.parse(raw)
    cache = Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []
  } catch { cache = [] }
  return cache
}

/** 그룹(관심 목록 안의 id 만). 그룹을 만든 적 없으면 빈 목록. */
function readGroups(): WatchGroup[] {
  const k = gkey()
  if (gcache && gcacheKey === k) return gcache
  gcacheKey = k
  try { gcache = normGroups(JSON.parse(localStorage.getItem(k) || 'null'), read()) } catch { gcache = [] }
  return gcache
}

const notify = () => subs.forEach(f => f())
function write(ids: string[], groups?: WatchGroup[]) {
  cache = ids; cacheKey = key()
  try { localStorage.setItem(cacheKey, JSON.stringify(ids)) } catch { /* 저장 못 해도 이번 화면엔 남는다 */ }
  if (groups) writeGroupsOnly(groups)
  else gcache = null   // 관심에서 뺀 id 가 그룹 보기에서도 빠지게 다시 읽는다
  notify()
}
function writeGroupsOnly(groups: WatchGroup[]) {
  gcache = groups; gcacheKey = gkey()
  try { localStorage.setItem(gcacheKey, JSON.stringify(groups)) } catch { /* 이번 화면엔 남는다 */ }
}
const writeGroups = (groups: WatchGroup[]) => { writeGroupsOnly(groups); notify() }
const hasGroupsSaved = () => { try { return localStorage.getItem(gkey()) != null } catch { return false } }

window.addEventListener('storage', e => {
  if (!e.key || e.key === key() || e.key === gkey() || e.key === 'econMe_v1') { cache = null; gcache = null; notify() }
})

const subscribe = (f: () => void) => { subs.add(f); return () => { subs.delete(f) } }

export function useWatch() {
  const ids = useSyncExternalStore(subscribe, read)
  return {
    ids,
    has: (id: string) => ids.includes(id),
    // 관심에서 빼면 그룹에서도 뺀다(다시 담았을 때 옛 그룹에 몰래 돌아오지 않게)
    toggle: (id: string) => (ids.includes(id)
      ? write(ids.filter(x => x !== id), hasGroupsSaved() ? dropEverywhere(readGroups(), id) : undefined)
      : write([...ids, id])),
  }
}

/** 관심 그룹 — 목록 · 만들기 · 이름 고치기 · 지우기 · 넣고 빼기(넣으면 관심 목록에도 넣는다). */
export function useWatchGroups() {
  const groups = useSyncExternalStore(subscribe, readGroups)
  return {
    groups,
    add: (name: string) => writeGroups(addGroup(readGroups(), name)),
    rename: (old: string, name: string) => writeGroups(renameGroup(readGroups(), old, name)),
    remove: (name: string) => writeGroups(removeGroup(readGroups(), name)),
    setMember: (name: string, id: string, on?: boolean) => {
      const next = setMember(readGroups(), name, id, on), ids = read()
      if (next.find(g => g.name === name)?.ids.includes(id) && !ids.includes(id)) write([...ids, id], next)
      else writeGroups(next)
    },
  }
}
