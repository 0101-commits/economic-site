// 지금 이 기기를 쓰는 사람 — account.ts 가 남기는 econMe_v1 을 읽기만 한다(순환 import 를 피하려고 따로 둔 얇은 층).
// 사람마다 기기 저장 이름이 갈린다: 마스터(owner) · 로그아웃 상태는 옛 이름 그대로(옛 화면이 직접 읽는다), 멤버는 이름 + ':' + uid.
const ME_KEY = 'econMe_v1'

// 앞 여섯 = 자료(보유 · 스냅샷 · 원장 · 관심 · 설정 · 시나리오), 뒤 다섯 = 편의 기록(보유 맞춘 기록 · 옛 범위 기록(읽지 않음, 지우기만) ·
// 설정 맞춘 기록 · 최근 본 것 · 보유 시세 캐시 — 종목 목록 · 맞춘 때가 드러나므로 사람마다 가른다).
export type ScopedBase = 'portfolioV1' | 'pfSnapshotsV1' | 'pfLedgerV1' | 'econ_watch_v1' | 'econPrefsV1' | 'econ_scenarios_v1'
  | 'econHoldSync_v1' | 'econSyncScope_v1' | 'econPrefsSync_v1' | 'econSearchRecentV1' | 'econHoldQuotes_v1' | 'econSnapSync_v1' | 'econSearchHist_v1' | 'econWatchGroups_v1'

/** viaBackup = 예비 앱키로 들어옴(보유를 열 수 없으니 올리지 않는다 — holdSync.ts). */
type Person = { uid: string; role: 'owner' | 'member'; viaBackup?: boolean; k?: string }
/** 사람 기록이 어느 앱키의 것인지 적어 두는 표시(k) — 앱키 해시 앞 12자. */
export const keyTag = (hash: string) => hash.slice(0, 12)

/** 지금 사람 — 없으면 null. 이 기기 저장 이름은 이 사람이 정하고 서버 칸은 앱키 해시가 정하므로, 자료를 맞출 때는 k 가 그 해시의 것인지 본다(sync.ts syncHash). */
export function currentPerson(): Person | null {
  try {
    const j = JSON.parse(localStorage.getItem(ME_KEY) || 'null')
    if (!j || typeof j.uid !== 'string' || !j.uid || (j.role !== 'owner' && j.role !== 'member')) return null
    return { uid: j.uid, role: j.role, viaBackup: j.viaBackup === true, ...(typeof j.k === 'string' ? { k: j.k } : {}) }
  } catch { return null }
}

// 이 화면을 연 사람(uid, 로그아웃이면 null) — sync.ts 가 앱을 열 때 · 로그인할 때 · 로그아웃할 때 적는다. 적기 전에는 undefined.
let page: string | null | undefined
export const setPage = (uid: string | null): void => { page = uid }
/** 다른 탭에서 로그인한 사람이 바뀌었는데 이 화면은 앞사람 것이다(곧 새로 열린다 — sync.ts follow). 그때까지 이 화면은 이 기기에 아무것도 저장하지 않는다. */
export const stalePage = (): boolean => page !== undefined && page !== (currentPerson()?.uid ?? null)

/** 이 사람의 기기 저장 이름. owner · 없음 = base 그대로, member = base:uid. */
export function storeKey(base: ScopedBase): string {
  const p = currentPerson()
  return p && p.role === 'member' ? `${base}:${p.uid}` : base
}
