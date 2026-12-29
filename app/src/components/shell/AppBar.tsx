// 폰 앱 바(Top app bar, 기획 판 1 2-4 · 목업 m01): 높이 56 = 로고(24) + 「종목 검색」 알약(34) + 메뉴(≡ 24).
// 알림 · 내 자산 · 설정 · 화면 모드는 아래 탭과 메뉴 시트가 맡는다(머리 아이콘은 없앴다).
import { Link } from 'react-router-dom'
import { Menu, Search } from 'lucide-react'
import { BrandLockup } from '../Brand'
import { openSearch } from '../../lib/search'

export function AppBar({ menuOpen, onMenu, dot }: { menuOpen: boolean; onMenu: () => void; /** 메뉴 안 설정에 볼 것이 있다(자료 실패) */ dot?: string }) {
  return (
    <div className="app-bar h-(--h-appbar) flex items-center gap-2 pl-(--pad-x) pr-3">
      <Link to="/" aria-label="ECOM 홈" className="shrink-0 inline-flex items-center text-brand-logo no-underline"><BrandLockup className="h-6 w-auto" /></Link>
      <button type="button" onClick={openSearch}
        className="ml-auto min-w-0 h-[34px] pl-3 pr-3.5 inline-flex items-center gap-1.5 rounded-chip border-0 bg-fill text-14 font-medium text-ink-3 text-left cursor-pointer">
        <Search size={18} aria-hidden className="shrink-0" /><span className="ellipsis-ok">검색</span>
      </button>
      <button type="button" onClick={onMenu} aria-label={dot ? `메뉴, ${dot}` : '메뉴'} aria-haspopup="dialog" aria-expanded={menuOpen}
        className="relative shrink-0 size-10 inline-flex items-center justify-center rounded-btn border-0 bg-transparent text-ink-1 cursor-pointer">
        <Menu size={24} aria-hidden />
        {dot && <span aria-hidden className="absolute top-1.5 right-1.5 size-1.5 rounded-full bg-warn" />}
      </button>
    </div>
  )
}
