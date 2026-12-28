---
paths:
  - "/*.html"
  - "css/**"
  - "js/**"
  - "app/**"
  - "root-site/**"
  - "parts/**"
  - "tests/**"
  - "scripts/vendor_seed_css.py"
  - "scripts/legacy/astryx/**"
---

## Design system — SEED (당근)

**Since the SEED 개편 (P0–P4, 2026-09-08) the token source is `@seed-design/css@2.7.0`,
vendored at `css/seed/seed.css`.** The astryx *generator* is gone — its 291-token
block and the navy/contrast skins were deleted in P4. What remains of astryx is
its **naming**: the site's internal API is still `--color-*` / `--font-size-*` /
`--c-*`, and a single bridge block defines those names in terms of `--seed-*`:

```
@seed-design/css (css/seed/seed.css)   ← scripts/vendor_seed_css.py 로 갱신
  → SEED 브리지 (index.html, html:root{})  --color-* / --font-size-* → --seed-*
    → 별칭 --c-* 20종                       사용처 3,500곳이 여기만 본다
      → 인라인 style / 클래스 / SEED recipe
```

`scripts/legacy/astryx/`(`econ.theme.ts` + `build_astryx_tokens.py`) is **no longer part of the
pipeline** — do not regenerate that block. Editing colors means editing the
bridge. Chart series colors (9 hues, light/dark) live in the bridge as hex,
because SEED has no categorical palette and its chromatic ramps collide with
brand/market colors.

Rules that follow from this:

- **Colors, sizes, radii, motion come from `--seed-*` — but reference them through
  the existing `--color-*` / `--c-*` names** unless you are writing a new
  `.econ-*` component or overriding a recipe. Only the bridge and `.econ-*`
  definitions touch `--seed-*` directly.
- **Brand is blue, not carrot.** `:root:root{}` + `:root:root[data-seed-color-mode="dark-only"]{}`
  override the 8 brand tokens (light `blue-800 #135fcd` / dark `blue-700 #41a2f9`).
  Both blocks are required — dropping either loses to base.css's own definitions.
- **Market direction uses the palette directly**, never `fg-positive`/`fg-critical`
  (Korea reads red as *up*). Text = 800 (light) / 700 (dark); shapes and chart
  lines = one step stronger (`--c-up-fill` / `--c-down-fill`, `window.CUPF`/`CDNF`).
  `_UPDN`, `_UPDN_FILL`, and the bridge must agree — `vendor_seed_css.py` diffs them.
- **Theme = two attributes in lockstep**: `html.light` (site) and
  `html[data-seed-color-mode="light-only"|"dark-only"]` (SEED). Any place that sets
  one sets the other (FOUC block, `toggleTheme`, `applyStoredTheme`).
- **Component classes are SEED recipes** (`.seed-badge__root--tone_warning-variant_weak`
  등). Size/layout are compound classes; state is one style hook (`[data-checked]`,
  `[aria-selected]`, `[aria-pressed]`, `[data-current]`) plus the matching ARIA.
  `python scripts/check_seed_classes.py` fails the build on a class the vendored
  CSS doesn't define.
- **UI gate before push**: `python -m http.server 8080` then
  `node tests/ui/shots.mjs --page=<page>` — 16 shots (390/768/1280/1440 × light/dark
  × kr/global) plus console-error, brand-token and theme-sync assertions.
- The astryx generated block and the `navy`/`contrast` skins are **deleted** (P4).
  `econ_skin` is removed from localStorage on read; `settingsSetSkin` is a no-op
  that says so once. Light/dark are the only themes.

The three astryx rules below still hold — they are the reason SEED was adopted:

1. **Semantic tokens, never hardcoded values.** Colors come from `var(--color-*)`
   (or the legacy `var(--c-*)` alias layer). No hex literals in CSS or in
   `style=""` attributes.
2. **Color means data.** Surfaces, borders and text are pure grayscale. Hue is
   reserved for market direction (`--c-up`/`--c-down`), status
   (success/warning/error), and chart series (`--color-series-1…9`).
3. **Dense data renders as rows, not cards.** `.widget`/`.kpi-card` are widget
   containers; lists and tables are edge-to-edge rows with dividers and
   32–40 px row height. Don't wrap list items in cards.
4. **Never set `font-size` or `font-weight` by hand.** Use the scale
   (`--font-size-xs` … `--font-size-5xl`), which the bridge maps onto SEED's
   t-scale (xs→t1 11px · sm→t2 12 · base→t4 14 · lg→t6 18 · xl→t7 20 · 2xl→t9 24),
   or a SEED text recipe (`.seed-text--textStyle_t4Bold`). Two scales must not
   coexist. Weights are 400/500/700 only — SEED has no 600, so `semibold` maps
   to bold. Off-scale values (11, 13, 15, 18, 22 px hardcoded) are what made the
   old UI drift by 1–2 px between screens.
5. **Chart colors come from tokens, never literals.** Categorical series use
   `getThemeColors().series` (9 hues); the interactive blue is
   `getThemeColors().accent`. Market up/down (`window.CUP`/`CDN`) must not be
   mixed into a categorical palette — a slice colored red then reads as
   "down" rather than "category 6".

Token pipeline — **there is no generator any more.**

```
@seed-design/css@2.7.0  →  scripts/vendor_seed_css.py  →  css/seed/seed.css
                              (base.css + recipe 41종, 검사 3종)
index.html  html:root{}      브리지 — 사이트 이름을 --seed-* 로 정의(색 53 + 스케일 30)
            :root:root{}     브랜드 8토큰 blue 재매핑(+ dark-only 블록)
```

Editing a color = editing the bridge. `scripts/legacy/astryx/`(`econ.theme.ts`,
`build_astryx_tokens.py`, `patch_astryx*.py`) are **provenance only** — the block
they produced was deleted in P4 (deletion evidence: no name that only that block
defined is still referenced). Do not run them.

Gates (run before any push that touches UI):

```
python -m http.server 8080 --bind 127.0.0.1          # 또는 npm run ui:serve
python scripts/vendor_seed_css.py --check            # 벤더 CSS ↔ _UPDN 팔레트 동기
python scripts/check_seed_classes.py                 # 미정의 seed-* 클래스 = 0
node tests/ui/shots.mjs --page=<id>                  # 16샷 + 콘솔·브랜드·테마 어서션
node tests/ui/interact.mjs                           # SPA 전환·드로어·레일·그룹 기억
node tests/ui/deadcss.mjs                            # 전환기 셀렉터 잔량(0 이면 규칙 삭제 가능)
node tests/ui/important.mjs                          # !important 가 아직 인라인을 이기는지
node tests/ui/gridcheck.mjs                          # 격자·차트높이 클래스의 폭별 계산값 + 가로 넘침
node tests/ui/readability.mjs                        # 데스크톱 1440 가독성 G1~G6
node tests/ui/mobile-readability.mjs                 # 390 모바일 가독성 M1~M7 (10페이지 × 라이트/다크)
node tests/ui/uxgates.mjs                            # G7~G9·M8 (1440·390, 10페이지)
node tests/ui/interaction.mjs                        # G10·G11 조작·전환(유휴 DOM · 보기 전환의 주소 반영·복원)
node tests/ui/structure.mjs                          # S10~S26 구조 통일(표기·화면 머리·탭/고르기 부품·차트 규격·티커 이름)
node tests/ui/components.mjs                         # S27~S36 컴포넌트 규격(제목·도구 차례·버튼/칩/탭·숫자·표·간격·화면 머리)
node tests/ui/readability2.mjs                       # R1~R8 가독성 골격(결론 줄·첫 판정·화면수·글자색/크기·상태색·이름 반복·빈 차트·말 사전)
node tests/ui/firstload.mjs                          # data.json 을 4초 늦춰 딥링크 첫 도착 뒤 차트가 그려지는지(라이브는 늘 늦다 — 로컬에선 재현 안 됨)
python scripts/check_terms.py                        # 화면 금지어(용어 정제 2026-10-30 사전) 0건 — pre-commit 훅에도 걸린다(install_hooks.py)
```

**주소가 화면 상태다 (기획 `docs/superpowers/specs/2026-09-21-interaction-ux-plan-design.md`).**
`js/app1.js` 의 **`ECON_VIEW`** 가 화면별 보기 상태를 한 곳에서 정의한다 — `t`(2차 탭) · `v`(보기 전환) ·
`f`(필터·분류) · `r`(기간). 규칙 셋: **화면 이동 = pushState**(showPage) · **보기 전환 = replaceState**
(`econSetViewParam`) · **순간 UI(오버레이·레일·위젯 접기) = 주소에 안 넣는다**. 새 보기 상태를 만들면
레지스트리에 축을 등록하고(`get`/`apply`/`valid`) 상태를 바꾸는 함수에서 `econSetViewParam` 을 부른다.
정렬(`s`)은 일부러 뺀다 — 표가 화면당 11~15개라 안정된 키가 없다.

**화면 머리는 열 화면 모두 한 벌이다** — 본문 첫 줄이 `nav.page-toc`(= `h2.page-toc-h` 화면 이름 +
섹션 바로가기)다. 새 화면을 만들면 `js/app3.js` 의 **`PAGE_TOC`** 에 등록한다. 화면 이름을
`h2.sr-only` 로만 적지 말 것 — 읽기 도구에만 이름이 있는 화면과 눈에도 있는 화면이 섞이면
"여기가 어디인지"를 확인하는 방법이 화면마다 달라진다(2026-09-22 실측: 10화면 중 5:5). 게이트 S19.

**`.tab-btn` 은 두 부품에 붙는다 — 역할이 부품을 정한다.** 화면 내용을 통째로 바꾸는 2차 탭은
`seed-tabs__trigger` + `role=tab` + `aria-selected`, 차트·목록의 대상·기간을 고르는 칩은
`seed-chip__root` + 부모 `role=group` + `aria-pressed`. 접근성 보강기(`js/app1.js`)는 둘을 가려
장식한다 — 예전엔 칩 묶음까지 tablist 로 만들어 기간 칩이 `aria-pressed` 와 `aria-selected` 를
동시에 달고 있었다. **활성 표시는 `.tab-btn.active` 하나가 단일 원천이다** — 인라인 색을 덧칠하면
부품 규격을 인라인이 이겨 같은 탭이 화면마다 다르게 보인다. 게이트 S20.

**차트 범례는 이름 붙은 계열이 2개 이상이면 켠다.** 메르 렌즈 패널 8개가 계열 3~6개(본선 + 임계
점선 + 글 발행일)인데 범례를 숨겨, 그 점선이 무엇인지 화면 어디에도 없었다. 전역 플러그인으로
옵션을 일괄 수정하지 말 것 — Chart 4.4.1 의 옵션 해석기가 scriptable 옵션 차트에서
`t.startsWith is not a function` 으로 죽는다(실측). 규칙은 게이트 S21 이 강제한다.

**안 열린 화면의 캔버스에는 차트를 만들지 않는다.** `econChartLive(canvasId, redraw)` 로 캔버스를
얻고, 없으면(= 다른 화면) 그냥 반환한다 — `showPage` 끝의 `econChartFlush()` 가 화면을 열 때
밀린 것만 그린다. 종전엔 어느 화면을 열든 차트 7개가 생성됐고, 캔버스가 0개인 분석 노트에서도
살아 있었다. 게이트 S22(부팅 중 홈이 잠깐 활성인 동안 만들어지는 2개까지 허용).

**이름→값 2칸 표의 첫 칸은 `th[scope="row"]`** 다. `<table>` 을 머리 없이 배치용으로만 쓰면
두 번째 칸의 값이 무엇인지 마크업에 안 적힌다. 보이는 머리줄을 새로 세울 때는 화면 길이를 같이
본다 — 렌즈 화면은 표 머리 2줄(66px)만으로 G9(1440 ≤5.5화면)를 넘었다.

**위젯 이름 줄은 `h3`, KPI 카드 라벨은 `.econ-stat__label`** 이다. `.widget-title` 은 두 역할을
겸하는 클래스라 태그로 갈라야 한다 — 위젯 이름을 `div`/`span` 으로 적으면 화면 훑기(heading) 목록에서
그 상자가 통째로 빠진다(실측 2026-09-22: 거시 화면 위젯 16개 중 14개가 목록 밖, 사이트 합계 17개).
KPI 카드 라벨을 `h3` 로 올리는 것도 틀렸다 — 그건 제목이 아니라 큰 숫자의 설명이다. 게이트 S23.

**안 보이는 캔버스에는 차트를 만들지 않는다 — 판정은 `offsetParent` 다.** `.page.active` 만 보면
열린 화면 안의 **닫힌 탭·접힌 칸**을 놓친다(실측: market 금리 탭의 `rateHistoryChart`, 홈 접힌 칸의
`compareChart`). `econChartLive(id, redraw)` 가 미뤄 두고, 칸이 열리는 순간은 `ResizeObserver` 가
알려 `econChartFlush()` 를 부른다. **탭 전환 함수마다 flush 를 부르는 길은 쓰지 말 것** — 새 탭을
만들 때 또 빠뜨리는 종류의 규칙이다. 게이트 S24.

**티커에 뜨는 이름은 `ECON_IND.label(id)` 에서 꺼낸다.** `tickerData` 의 `name` 은 갱신 맵·화면별
범위(`TICKER_SCOPE`)가 쓰는 **내부 키**이고 화면에 쓰는 글자가 아니다. 종전엔 그 키가 그대로 떠서
같은 지표가 티커에서만 다른 이름이었다(실측 12종 중 6종: `BRENT`↔브렌트유 · `금(Gold)`↔금 ·
`미 10년물`↔미국 국채 10Y). 링크·클릭도 이름이 아니라 id → `canonicalOf(id)` 다. 띄는 12종은
레지스트리 **tier 1** 집합과 같아야 한다. 게이트 S25.

**하나만 고르는 버튼은 부품으로 말한다 — 인라인 색으로 칠하지 말 것.** 선택은 `.active` +
`aria-pressed`(칩) 또는 `aria-selected`(탭) 한 쌍이 단일 원천이고, 묶음 전체는 `econChipSelect(sel, btn)`
하나를 쓴다. 인라인으로 칠하면 부품 규격을 인라인이 이겨 같은 역할 버튼의 높이가 화면마다
갈리고(실측 23·24·27·30·32·34·36px), 읽기 도구는 무엇이 골라졌는지 모른다. 색에 **뜻이 있는**
묶음(금리 나라 필터 = 차트 선 색)은 색을 유지하되 `aria-pressed` 를 같이 세운다. 게이트 S26.

**화면은 한 벌의 골격으로 말한다 (가독성 개편, 기획 Claude Docs `c5abb330`, 2026-09-29).** 보고서 규칙을 화면에
옮긴 것이다 — 장표 하나 = 메시지 하나 → 화면(위젯) 하나 = 질문 하나. 차례는 **머리(이름 + 기준시점 꼬리표) →
결론 줄 → 숫자 칸 3~4 → 지금 볼 것 3~5 → 도식 하나 → 접힘 묶음 → 출처**. 실측(2026-09-29 라이브 14화면): 첫
900px 안에 말로 된 결론이 있는 화면이 1개였고, 메르 렌즈는 5.5화면·글자색 10종, 엘니뇨 카드는 45%가 차트·외부 이미지였다.
- **결론 줄 `.econ-lead`** — 상태 한 문장(20~90자). 값과 방향어에만 방향색, 화면당 2곳. 기준시점은 머리줄 꼬리표
  (`.econ-stat__unit`)가 맡고 문장에 안 반복한다. 자료 없으면 「자료 없음 — 마지막 값 M/D」. 문장은 새 수집 없이
  있는 사전 문장(`thresholds[].meaning` · `chains[].note` · 국면 요인)을 조합한다.
- **숫자 칸 `.econ-kpis` > `.econ-kpi`** — 한 줄 3~4칸, 칸마다 큰 숫자(`.econ-num--l`) 하나 · 라벨 위 · 설명 한 줄 아래
  (조건 한 곳만 굵게) · 스파크라인 110×30 허용(축 없음).
- **방향 바 `.econ-dir`**(중앙선, 왼쪽 상승 빨강 · 오른쪽 하락 파랑, 길이 `data-lv` 3단) · **범위 바 `.econ-range--th`**
  (52주 바 확장 — 임계 세로선 + 점, 상태색은 점에만) · **볼 것 카드 `.econ-watch__card`**(이름+배지 / 값+기준시점 /
  범위 바 / 「그래서」 한 줄, 카드 전체가 버튼) · **한 줄 사슬 `.econ-chain`**(칸 4~5, 발동 칸만 `.on`).
- **접힘 묶음 `.econ-fold`** — `econFoldSetup(hostId, page, onOpen)` 를 스크립트 로드 시점에, 알약은 `econFoldHTML`,
  패널은 `.econ-fold__panel`(열리면 `.open`). **열기 전엔 패널 내용을 만들지 않는다**(차트·이미지 포함, S22·S24) —
  `onOpen(id, panel)` 이 그린다. 열린 목록은 주소 `v=` 에 쉼표로 싣는다(`econFoldViewAxis`, ECON_VIEW). 렌더가 끝나면
  `econFoldReapply(hostId)` 로 열려 있던 것을 다시 편다. 상태는 렌더보다 먼저 살아야 딥링크의 `v=` 가 자료 도착 전에도 남는다.
- **말 사전** — 상태어 {돌파 · 주시 · 정상 · 자료 없음}(`MER_LABELS.state`) · 방향어 {상방 · 하방 · 혼조}. 이모지 ·
  한자 등급(高中低) · OW/UW · 호재/악재/혼재 는 쓰지 않는다. 새 화면(`app/src`)의 이름 결정: **앱키**(예비용 = 예비 앱키) ·
  **폰 알림**(구독 · 웹 푸시 아님) · **하루 평가 기록**(스냅샷 아님) · **입출금·배당 기록**(내 자산 원장) · **알림 기록**(알림 원장) ·
  **자료**(데이터 아님) · **옛 화면**(현행 · 이전 화면 아님) · **만약에**(what-if 아님) · 서버 = 「ecom」 또는 문장에서 빼기 ·
  **로그인 · 로그아웃**(앱키로 들어오기 · 이 기기에서 나가기 아님) · **등락 종목 수**(시장 폭 아님) · **총평가액** · **환손익**(환차 아님) ·
  **상승 · 하락**(오름 · 내림 아님) · **대차잔고** · 알림 권한은 **허용 · 차단** · 멤버 계정은 **이용 정지 · 정지 해제** · 알림 본문은 「발표 · 예상 · 직전」 ·
  동기화 · 맞추기 · 연결됨은 쓰지 않는다(`app/src/lib/copy.test.ts` 가 막는다). 금융 용어는 쉬운 이름 + 괄호 원어 1회(「위험 대비 수익(샤프)」). 상태 배지는 SEED badge tone critical/warning/neutral, 화면당 critical ≤3.
- **딥링크 첫 도착** — `applyRealData` 말미가 보이는 원자재 탭을 다시 그린다(`?p=market&t=commodity` 로 곧장 오면
  차트 6개가 비어 있던 버그). `loadRealData` 의 활성 화면 재렌더는 두 번째 갱신부터만 돈다는 걸 기억할 것.
- **화면 결론 줄은 한 함수가 쓴다** — `econLeadsRefresh()`(js/app1.js 끝, 화면별 `_lead*` 빌더 7개)가 목차 바로 아래
  `p.econ-lead--page` 를 만든다. 부르는 곳은 셋뿐: `showPage` 끝 · `applyRealData` 끝 · `econSetViewParam`(보기 전환).
  문장은 그 화면이 이미 계산한 값(KPI 카드 글자 · `eqData` · `macroData` · `fxPairs` · `currentRates` · `globalBonds` ·
  `comData` · `npsHistory` · `realestate` · `calEvents`)에서만 만든다 — 새 수집 0, 값이 없으면 「자료 없음」.
- **셋째 층은 접힘 뒤로** — 거시 `#macroFolds`(전체 지표·뉴스), 원자재 `#comFolds`(섹터 차트 4·LME·금속·운임),
  시장 지표 `#marketFolds`(매매중단 이력, 탭 아래). 이 셋은 주소에 싣지 않는다(macro.v 는 보기 방식, market.v 는 엘니뇨 접힘이 쓴다).
  닫힌 접힘 안의 차트는 만들지 않는다(`sectorChart` 가 `offsetParent` 를 봄) — 열릴 때 onOpen 이 다시 그린다.
  주식시장 `#eqFolds`(ETF 상승·하락 Top10 · 거래대금·체결 Top20)와 경제 일정 `#calFolds`(관련 뉴스)는 주소에 싣는다
  (`ECON_VIEW.equity.v` · `.calendar.v` — 축이 비어 있어서). 토스 랭킹은 당일분만 있으므로 `buildEquityRankings` 가 자료가 없으면
  알약을 숨긴다(빈 알약 금지). **R3(화면수)는 자료에 따라 움직인다** — 9/29 자료에선 ETF 등락 표가 1~2행뿐(206px)이라 3.43 으로 통과했고,
  9/30 자료에서 10행이 차자 495px 로 3.76 이 됐다(코드는 그대로). 표가 자료로 자라는 위젯은 통과선 바로 밑에 두지 말고 접힘 뒤로 보낼 것.
  경제 일정 「오늘」 표식은 SEED 배지(`seed-badge__root--tone_brand-variant_weak`)다 — 흰 글자 인라인 색은 오늘 일정이 있는 날에만 나타나 R4 글자색을
  한 종 늘렸다 — 날짜에 따라 통과·실패가 갈릴 수 있었다. 표 칸 여백은 인라인 `padding:8px` 가 아니라 `.econ-table` 규격(0 4px)에 맡긴다(390 M4).
- 게이트 `tests/ui/readability2.mjs` R1~R8 — 14화면 × 1440/390 전부 통과선(P2·P3, 2026-09-29). R4 는 내용 글자만
  (버튼·탭·칩·아이콘·배지·콜아웃 제외), R5 는 배지 + 방향색 **말**(숫자 등락은 값), R6 는 라벨로 선 이름만, R7 은 보이는
  덧판만, R8 은 외부 링크 글자 제외. 사이트 안 이모지는 전부 걷어냈다(국기만 남김) — 새 위젯에 이모지 제목을 달지 말 것.

**컴포넌트 규격은 부품이 강제한다 (6차, `docs/superpowers/specs/2026-09-24-component-spec-consistency-design.md` §4).**
규칙만 있고 부품이 없으면 위젯 93개가 각자 만든다 — 그게 6차 실측의 갈림(제목 두 벌·도구 차례 31가지·버튼 높이 21가지)이었다.
- **위젯 제목** = `h3.widget-title` 한 규칙(14px/700/`--c-txt`, 대문자·자간·파랑 없음). 제목 줄은 flex 이고
  **도구(별 → 새로고침 → 접기)는 `econOrderTools(title)`(js/app1.js)** 가 끝에 모은다 — 새 도구를 제목에
  붙이면 이 함수를 부른다(멱등이라 옵저버 루프 없음). 도구 아이콘은 28px.
- **새로고침 버튼은 전용 재요청 핸들러가 있는 위젯에만**(`_refreshHandlerMap`·표 맵·AI 요약). 전체 새로고침은
  사이드바 한 곳. 차트 실패 '다시 시도'는 위젯 버튼이 없으면 전체 새로고침으로 떨어진다.
- **실행 버튼** = `seed-action-button` xsmall 32(기본 neutralWeak, 되돌리기 neutralOutline, 화면 주 행동만
  brandSolid). **고르기** = `seed-chip__root` small 32(템플릿은 `CHIP_CLS`·`chipLabel()`). 인라인 style 로
  버튼·칩을 만들지 말 것. **탭** = `seed-tabs__trigger` 라인탭만(박스·필 탭 없음). 같은 표의 행만 바꾸면 칩이다.
- **선택 표시는 `.active` 하나** — `_econMirrorState` 가 aria-pressed/aria-selected·data-checked 를 따라 세운다.
  핸들러에서 `style.background='var(--c-accent)'` 로 칠하지 말 것(6차에 20여 곳 제거). aria-pressed 만 바꾸면
  SEED 칩은 골라진 것을 그리지 않는다(recipe 는 `[data-checked]` 를 본다 — 메르 렌즈 칩 버그의 원인).
- **숫자 블록** = `.econ-num--l/m/s`(24/18/14) + `.econ-num__chg`(값 **아래**). KPI 라벨 `.econ-stat__label` 13/500/dim.
- **카드 상자는 두 벌** — A `.widget`/`.kpi-card`(16·r12), B `.econ-inner`(위젯 안 값 묶음, 8·10·r6).
- **표 빈칸은 `—` 하나**, 표별 머리 CSS 금지(`.econ-table` 한 벌). **간격** = `--gap-w`(1440 16 · ≤480 12),
  `.g-*` 격자가 gap 을 가진다 — 인라인 `gap:12px` 쓰지 말 것. `.pad-14` 폐지.
- **화면 머리** = 목차 + 탭 한 줄(≤117px). 390 에서도 목차를 숨기지 않는다. 좁은 화면에서 탭이 감기면 한 줄 가로 스크롤.

**`role=group` 은 그 부모가 고르기 묶음 그 자체일 때만 붙인다.** `js/app1.js` 의 접근성 보강기는
칩 묶음의 부모를 장식하는데, 그 부모가 차트 도구줄이면 칩과 실행 버튼(`초기화`·`새로고침`)이 섞인다 —
읽기 도구에 "여기 버튼은 전부 고르기"라고 거짓말이 된다. `_isPureChipParent` 로 거른다.

**52주 범위는 `history` 가 없으면 `—` 다.** 정의부 상수로 도피하지 말 것 — 그 상수는 갱신되지 않아
"실측값처럼 보이는 지어낸 값"이 된다. `fxPairs`/`comData` 의 `h52`/`l52` 필드는 2026-09-22 에
전부 지웠다(읽는 곳 0곳). `index.html` 의 초기 표기도 숫자가 아니라 `—` 로 둔다. 게이트 S16.

**화면은 가만히 있어야 한다.** `js/app4.js` 의 마킹 함수들(`econMarkFavorites` 등)은 **멱등**이어야 한다 —
값이 같아도 `textContent` 를 다시 쓰면 텍스트 노드가 교체되고, 그것이 childList 변경이라
같은 파일의 MutationObserver 가 200ms 뒤 다시 그 함수를 부른다(자기 유발 루프). 이 루프가 유휴 20초
DOM 변경 2,884건 중 97.8% 였고, 멱등화 뒤 64건이 됐다. 게이트 = `tests/ui/interaction.mjs` G10.

**값 갱신 하이라이트** = `.econ-flash-up/dn`(0.8s). `js/app4.js` 막필의 옵저버가 숫자가 실제로
달라졌을 때만 붙인다 — class 만 건드리므로(attributes) 스스로를 다시 깨우지 않는다.

**표 정렬 표식은 리터럴 문자로** 적는다(`⇅`/`▲`/`▼`). 예전엔 CSS 이스케이프 `\2191` 이었는데
8진 이스케이프로 해석돼 제어문자 + "91" 이 열 머리에 찍혔다. 좁은 화면에서는 표식을 절대 위치로
겹쳐 놓는다 — 그냥 작게만 하면 6열 표가 390을 9px 넘는다(M4).

**화면을 옮기는 컨트롤은 `<a href="?p=…">`** 이다(티커·브리핑 칩·사이드바·하단 탭바). 핸들러는 그대로
두고 `onclick` 이 `return false` 로 기본 이동만 막는다 — 새 탭·주소 복사·가운데 클릭이 따라온다.

**데스크톱이 모바일보다 작았다 (기획안 `docs/superpowers/specs/2026-09-19-readability-ux-plan-design.md`).**
9/18 에 모바일만 한 칸 올린 결과 1440 본문이 12px/w400 731곳으로 390(14px)보다 작아져 있었다.
브리지의 데스크톱 스케일을 xs 12→13 · sm 13→14 · md 13→14 로 올려 맞췄다(base 14 는 그대로 —
16 으로 올리면 화면이 길어져 G9 와 충돌한다). 표는 셀 t3·머리 t2 로, 11px 를 직접 물고 있던
배지·단위 recipe 는 t2 로 올렸다. 텍스트 위계는 `--c-txt`(gray-1000) / `--c-txt-dim`(gray-900) /
`--c-txt-muted`(gray-800) 세 단이다 — 전에는 dim 과 muted 가 같은 토큰이라 두 단이었다.
`fg-neutral-subtle`(3.42:1)은 여전히 텍스트 금지.

**홈은 3열이다(§C8).** 글로벌 지수 목록은 `homeSecWatch` 가 아니라 **`homeSecMain` 안**에 있다 —
좌 목록(sp-lg-3) · 중 메인 차트(sp-lg-6) · 우 등락 Top10(sp-lg-3), 우측 개인화는 MY 레일.
목록 행 클릭은 페이지 이동이 아니라 `selectGlobalIndex` 로 **중앙 차트만 바꾼다**. 목록의 현재가·
등락률은 한 칸에 값 위·등락 아래(`.econ-numcell`)다 — 좁은 칼럼에서 두 줄로 깨지던 자리다.

`uxgates.mjs` 의 네 기준: **G7** 토큰을 거치지 않은 글자색 0(브라우저 기본 링크색·계열색 리터럴) ·
**G8** 데이터 위젯의 `data-asof` 각인 100% + 시장 상태 배지(표시는 "정상이면 침묵", 확인 수단은 항상) ·
**G9** 화면수 1440 ≤5.5 · 390 ≤4.0(벤치 실측: Npay PC 홈 5.6 · 토스 홈 5.7) ·
**M8** 첫 데이터까지 420px(첫 화면의 절반). 산문 줄은 `.note-line`/`.econ-prose` 가 44em 에서 접는다.
`.econ-data` 는 표도 차트도 아니지만 값이 들어 있는 블록의 표식이다(캘린더 격자) — 게이트가 '데이터'로 센다.

**모바일은 따로 잰다 (기획안 1xWjJ5MM).** `readability.mjs` 는 1440 에서 두 페이지만 보고,
그 둘이 하필 390 에서도 대비 미달 0 인 페이지였다 — 나머지 8페이지의 36곳이 게이트 밖에 있었다.
`mobile-readability.mjs` 가 390×844 에서 10페이지 × 두 테마를 재고, 기준은 일곱이다:
M1a 13px 미만 글자 0 · M1b 본문 글자 중 14px 미만 ≤35% · M2 대비 미달 0 ·
M3 탭 타깃 24px 미만 0 · M4 표의 390 초과폭 0 · M5 문서 ≤4.0화면 · M6 첫 화면 컨트롤 점유 ≤40% ·
M7 가로 넘침 0. **M1b 가 세는 것은 20자 이상 덩어리**다 — 값·꼬리표(13px 이 제자리)와
읽는 글을 가르는 선이고, 컨트롤 안 글자는 빼고 센다.

**모바일 타이포는 브리지 옆 한 블록이 정한다.** `@media (max-width: 480px)` 안에서
`--font-size-xs/sm/md/base` 를 t3/t4/t4/t5(13/14/14/16px)로 재매핑한다 — 사용처가 html 502 +
js 378 곳이라 개별 수정은 불가능하고, 단일 원천이 있으니 필요도 없다. 같은 블록이
t1·t2 에 직접 박힌 자리(`.econ-meta`·`.econ-stat__unit`·§11 텍스트 위계·SEED 배지/태그 recipe)의
바닥을 t3 로 올리고, `input/select/textarea` 를 16px 로 고정한다(그 아래면 iOS Safari 가
포커스 때 화면을 확대하고 되돌리지 않는다). **셀렉터에 `:root` 를 붙여 (0,1,1)로 올려야 한다** —
이 블록은 시트 앞쪽에 있고 원래 정의는 뒤쪽이라, 미디어쿼리만으로는 진다.

**모바일 전용 클래스 셋.** `.note-line`(문장으로 된 안내·출처 블록 — 데스크톱 xs, 모바일 sm) ·
`.c-opt`(≤480 에서 접는 표 열 — **행을 누르면 상세가 열리는 표에서만** 쓴다. 숨긴 값이 어디서도
되살아나지 않으면 그건 접는 게 아니라 잃는 것이다) · `.ctl-sep`(글자 "|" 대신 선으로 그린 구분자) ·
`.ctl-fold__sum`/`.ctl-fold__body`(`econFoldControls` 가 만드는 접힌 컨트롤 묶음).
`econFoldControls`(js/app4.js)는 **선택된 항목이 실제로 있는 묶음만** 접는다 — 버튼 4개 이상이라는
조건만으로는 동작 버튼 줄·링크 목록·값 카드까지 접히고, 그러면 요약 줄이 「지금 고른 것」 자리에
첫 버튼 글자를 날조하게 된다.

**레이아웃은 유틸 클래스로 — `grid-template-columns`·차트 높이를 인라인에 쓰지 않는다.**
P5 에서 인라인 격자 55곳·차트 높이 34곳·카드 여백 7곳을 클래스로 옮겼다.

| 클래스 | 값 | 좁은 화면 |
|---|---|---|
| `.g-2` `.g-3` `.g-4` `.g-5` `.g-7` `.g-12` | n열 균등 | g-3·g-4 → ≤1024 2열, g-4 → ≤480 1열, g-2 → ≤1024 1열 |
| `.g-side` `.g-side-280` `.g-side-320` | 본문 + 우측 패널 | ≤1024 1열 |
| `.g-side-l` `.g-side-l-300` `.g-side-l-340` | 좌측 패널 + 본문 | g-side-l → ≤1024 1열 |
| `.g-2-1` `.g-1-2` `.g-3-2` | 비대칭 2열 | ≤1024 1열 |
| `.g-auto-120…220` | `auto-fit minmax(Npx,1fr)` | 자동 |
| `.h-200…380` `.mh-280…440` | 차트 래퍼 높이 | ≤1024 에서 축소 |
| `.pad-8` `.pad-8-10` `.pad-14` `.pad-36-20` | 카드 여백 예외 | ≤1024·≤480 에서 축소 |

값이 인라인에 없으니 반응형이 `!important` 없이 이긴다 — 옛
`main div[style*="grid-template-columns:1fr 300px"]` 식 **문자열 매칭 셀렉터 48행은
삭제됐다**. 새 격자를 인라인으로 쓰면 그 화면만 반응형에서 빠진다. 카드 여백 예외는
`.widget.pad-14`(두 클래스)로 뒤에 오는 기본 padding 을 이기고, 반응형은
`.widget.widget`(같은 특이성 + 뒤 순서)으로 그것을 다시 덮는다.

**클릭 요소는 처음부터 `<button>`.** `div`/`span` + `onclick` 은 쓰지 않는다. 기존
것은 P5 에서 전부 전환해 `[role="button"]` = **0**(12페이지 실측)이다.
- 모양 유지 리셋 = `class="btn-plain"`(인라인 자리엔 `btn-inline`, flex 자식엔
  `btn-flex`). `:where(.btn-plain)` 로 특이성 0 이라 컴포넌트 클래스(`.ds-item`,
  `.study-drop` …)가 순서와 무관하게 리셋을 이긴다.
- **표의 행은 버튼이 될 수 없다.** `tr[onclick]` 은 대표 칸 내용을
  `<button class="btn-plain btn-inline">` 으로 감싸고 **핸들러를 달지 않는다** —
  click 이 행으로 버블링돼 기존 onclick 이 돈다(마우스=행 전체, 키보드=Tab+Enter).
- 다른 컨트롤을 품은 컨테이너도 버튼이 될 수 없다(버튼 안의 버튼). 전역 보강기
  (`js/app1.js` 접근성 IIFE)가 이제 표 요소·`aria-hidden`·`stopPropagation` 전용
  핸들러·컨트롤을 품은 요소를 건너뛴다.
- 위젯 접기는 제목이 아니라 전용 `.w-toggle-btn`(`aria-expanded`)이 담당한다.
  제목은 마우스 편의용 클릭 영역이다. 헤더 줄 판정은 제목에서 위로 올라가
  위젯의 직계 자식을 찾는다(깊이 고정이 아니다 — 메인 차트카드가 빠져 있었다).

The `astryx layer` section at the end of `<style>` still holds frame/surface/row
rules and must stay last. `!important` 는 174 → 135 로 줄었고, `important.mjs` 로
재면 **인라인을 이기는 선언은 9개**뿐이다: `prefers-reduced-motion` 의
`transition-duration`(정당한 용법), `.tab-btn.active` 색 4벌, 모달 카드 그림자 2벌,
그리고 JS 가 인라인으로 위치를 잡는 `.data-source-popup` 의 좁은 화면 재배치
(이건 인라인을 이겨야 한다). 남은 `!important` 는 인라인과 싸우지 않는다 —
지우려면 규칙마다 무엇을 이기려 했는지 개별 확인이 필요하다.
