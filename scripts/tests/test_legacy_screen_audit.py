# -*- coding: utf-8 -*-
"""옛 화면(index.html · js/app*.js) 검수 묶음 6 — 다시 생기지 않게 막는 시험(2026-12-12).

브라우저 없이 돈다: 진짜 js 파일에서 함수 본문을 잘라 node vm 에 올리거나, 소스 글자를 본다.
화면 전체를 띄워 재는 쪽은 tests/ui/legacy.mjs(UI 게이트)다.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
JS = os.path.join(ROOT, "js")
INDEX = os.path.join(ROOT, "index.html")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _app(n):
    return _read(os.path.join(JS, f"app{n}.js"))


def _func(src, name):
    """`function name(` 부터 짝 맞는 `}` 까지 잘라 낸다(문자열 · 정규식 안 괄호는 이 함수들에 없다)."""
    m = re.search(r"(?m)^\s*(?:async\s+)?function\s+" + re.escape(name) + r"\s*\(", src)
    assert m, f"{name} 정의 없음"
    i = src.index("{", m.end())
    depth = 0
    for j in range(i, len(src)):
        c = src[j]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return src[m.start():j + 1]
    raise AssertionError(f"{name} 끝 못 찾음")


def _node(code, payload=None, env=None):
    exe = shutil.which("node")
    if not exe:
        pytest.skip("node 없음")
    r = subprocess.run([exe, "-e", code], input=json.dumps(payload or {}), capture_output=True,
                       text=True, encoding="utf-8", timeout=60, env={**os.environ, **(env or {})})
    assert r.returncode == 0, r.stderr[-600:]
    return json.loads(r.stdout)


# ── #32 되살린 시세(change:null · stale)의 등락 칸 ─────────────────────────────
HELPERS = ["fmtChgText", "econUpOf", "econDirCls", "econStaleTag", "econChgCell"]


def _helpers_src():
    src = _app(1)
    return "\n".join(_func(src, n) for n in HELPERS)


def test_null_change_is_dash_not_null_and_has_no_direction():
    code = r"""
const vm = require('vm');
const ctx = { Math, String, isNaN };
vm.createContext(ctx);
vm.runInContext(process.env.SRC, ctx);
const run = s => vm.runInContext(s, ctx);
process.stdout.write(JSON.stringify({
  staleCell: run("econChgCell({price: 5064.3, change: null, stale: true, staleSince: '2026-12-11'})"),
  staleAsOf: run("econChgCell({price: 70.1, change: null, stale: true, as_of: '2026-12-10', staleSince: '2026-12-11'})"),
  plainNull: run("econChgCell({price: 1, change: null})"),
  noRec: run("econChgCell(null)"),
  up: run("econChgCell({change: 1.234})"),
  down: run("econChgCell({change: -0.5})"),
  zero: run("econChgCell({change: 0})"),
  upOfNull: run("econUpOf(null)"),
  upOfStr: run("econUpOf('-1.2')"),
  clsNull: run("econDirCls(econUpOf(null))"),
  clsUp: run("econDirCls(econUpOf(0.1))"),
  clsDn: run("econDirCls(econUpOf(-0.1))"),
}));
"""
    r = _node(code, env={"SRC": _helpers_src()})
    assert r["staleCell"] == "— · 12/11 기준"
    assert r["staleAsOf"] == "— · 12/10 기준"          # 값이 잡힌 날이 먼저
    assert r["plainNull"] == "—" and r["noRec"] == "—"
    assert r["up"] == "▲ 1.23%" and r["down"] == "▼ 0.50%" and r["zero"] == "▲ 0.00%"
    assert r["upOfNull"] is None and r["upOfStr"] is False
    assert r["clsNull"] == "" and r["clsUp"] == "up-txt" and r["clsDn"] == "down-txt"
    assert all("null" not in str(v) for v in r.values() if isinstance(v, str))


def _apply_real_data_src():
    src = _app(1)
    return _func(src, "applyRealData")


def test_spot_maps_do_not_read_null_change_as_up():
    """티커 · 원자재 · 환율 맵이 `x.change >= 0` 을 직접 쓰면 null 이 상승(true)이 된다 — chgOf/econUpOf 로만."""
    body = _apply_real_data_src()
    bad = re.findall(r"[\w\]\)]\.change\s*>=\s*0", body)
    assert not bad, f"null 을 상승으로 읽는 비교: {bad[:5]}"
    assert "fmtPct(" not in body or "const fmtPct = v => fmtChgText(v)" in body
    assert "(월간)" in body and "c.up == null ? c.chg" in body   # 두바이: 모르는 등락엔 꼬리를 안 붙인다


def test_realtime_fx_refresh_does_not_turn_unknown_change_into_zero_up():
    """실시간 환율 보강(loadRealtimeFx)이 실패하면 fxPairs 의 pct 는 되살린 값의 null 그대로다 — 종전엔 `pct || 0` 으로
    KPI 카드 「▲ 0.00%」 · 티커 「+0.00%」 상승색을 지어내, applyRealData 가 세운 「— · 기준일」을 1~5분마다 덮었다."""
    body = _func(_app(1), "loadRealtimeFx")
    assert not re.search(r"\.pct\s*\|\|\s*0", body), "모르는 등락(null)을 0 으로 바꿔 상승으로 칠한다"
    assert "econUpOf(" in body


def test_main_chart_header_for_index_with_unknown_change_is_dash():
    """홈 메인 차트 머리 — 등락을 모르는 지수(되살린 값)를 고르면 앞서 고른 지수의 등락이 그대로 남았다."""
    body = _func(_app(1), "selectGlobalIndex")
    assert not re.search(r"d\.chg\s*>=\s*0\s*\?\s*'up-txt'", body), "등락 판정은 econUpOf/econDirCls 로"
    assert "econUpOf(d.chg)" in body and "staleTag" in body
    assert "staleTag: econStaleTag(" in _apply_real_data_src()


# ── #33 · #38 옛 화면 알림 칸 ──────────────────────────────────────────────
GONE = ["loadAlertHistory", "pfTestAlerts", "pfPullAlerts", "pfOpenAlerts", "pfAlertModal",
        "settingsToggleNotif", "settingsSetDefaultLimit", "alertHistoryList", "pfRenderAlertSummary"]


def test_legacy_alert_section_is_gone():
    html = _read(INDEX)
    js = "\n".join(_app(n) for n in range(1, 8))
    for name in GONE:
        assert name not in html, f"index.html 에 {name} 가 남음"
        # 함수 정의 · 호출이 남으면 안 된다(설명 주석에 이름이 나오는 것은 괜찮다)
        assert not re.search(r"(?<![\w.'\"])" + name + r"\s*\(", js), f"js 에 {name}( 호출 · 정의가 남음"
    visible = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    assert "카카오톡으로 알려" not in visible and "테스트 발송" not in visible and "발송 이력" not in visible


def test_settings_points_to_new_alert_settings():
    html = _read(INDEX)
    s = html.index('id="page-settings"')
    block = html[s:s + 40000]
    assert './#/alerts?v=cond' in block, "설정 화면에 새 화면 알림 설정 링크가 없음"
    assert "브리핑만" in block


def test_unsaved_label_names_a_button_that_still_exists():
    """관심 종목을 바꾸면 뜨는 「변경됨 …」 줄이 누를 단추를 가리켜야 한다 — 알림 칸과 함께 「☁ 서버에 저장」 단추가
    사라졌는데 이 줄은 그 이름을 그대로 적고 있었다. 지금 저장 단추는 「☁ 목록 저장」(pfSyncTracking)이다."""
    body = _func(_app(2), "pfMarkDirty")
    m = re.search(r"'변경됨\. (☁ [^']+?) 필요'", body)
    assert m, body
    assert f">{m.group(1)}</span></button>" in _read(INDEX), f"「{m.group(1)}」 단추가 화면에 없음"


# ── #34 옛 주소 안내 띠 · 390 서랍 「새 화면」 ───────────────────────────────
def test_moved_info_matches_new_app_rule():
    src = _app(1)
    m_host = re.search(r"var ECON_OLD_HOST = '([^']+)'", src)
    m_new = re.search(r"var ECON_NEW_ORIGIN = '([^']+)'", src)
    assert m_host and m_new
    moved_ts = _read(os.path.join(ROOT, "app", "src", "lib", "moved.ts"))
    assert f"OLD_HOST = '{m_host.group(1)}'" in moved_ts           # 새 화면 띠와 같은 옛 주소
    assert f"NEW_URL = '{m_new.group(1)}/'" in moved_ts            # 같은 새 주소
    code = r"""
const vm = require('vm');
const ctx = { String };
vm.createContext(ctx);
vm.runInContext(process.env.SRC, ctx);
const f = (...a) => vm.runInContext('econMovedInfo(' + a.map(x => JSON.stringify(x)).join(',') + ')', ctx);
process.stdout.write(JSON.stringify({
  legacy: f('0101-commits.github.io', '/economic-site/legacy.html', '?p=macro&t=kr', ''),
  root: f('0101-commits.github.io', '/economic-site/', '?p=calendar', '#x'),
  bare: f('0101-commits.github.io', '/economic-site', '', ''),
  newHost: f('ecom-terminal.pages.dev', '/legacy.html', '?p=macro', ''),
  local: f('127.0.0.1', '/', '?p=macro', ''),
}));
"""
    body = "\n".join(re.findall(r"(?m)^var ECON_(?:OLD_HOST|NEW_ORIGIN) = .*$", src)) + "\n" + _func(src, "econMovedInfo")
    r = _node(code, env={"SRC": body})
    assert r["legacy"] == {"show": True, "newUrl": "https://ecom-terminal.pages.dev/legacy.html?p=macro&t=kr"}
    assert r["root"] == {"show": True, "newUrl": "https://ecom-terminal.pages.dev/?p=calendar#x"}
    assert r["bare"] == {"show": True, "newUrl": "https://ecom-terminal.pages.dev/"}
    assert r["newHost"]["show"] is False and r["local"]["show"] is False


def test_moved_band_and_drawer_item_in_markup():
    html = _read(INDEX)
    assert 'id="econMovedBand"' in html and re.search(r'id="econMovedBand"[^>]*\bhidden\b', html)
    assert ".econ-moved[hidden] { display: none; }" in html          # recipe 의 display:flex 가 hidden 을 이기지 않게
    s = html.index('id="sidebarContent"')
    nav = html[s:html.index("</nav>", s)]
    assert 'econ-newui-drawer' in nav and 'href="./"' in nav
    # 머리줄 링크가 숨는 폭(≤480)과 서랍 항목이 보이는 폭이 같은 규칙 안에 있다
    assert re.search(r"@media \(max-width: 480px\) \{ \.econ-newui \{ display: none; \} \.econ-sidenav \.econ-newui-drawer \{ display: flex; \} \}", html)


# ── #35 거시 나라별 빈 차트 · #37 수출 값 레이블 ──────────────────────────────────
def _macro_src_block():
    src = _app(1)
    m = re.search(r"(?m)^const MACRO_SRC = \{.*?^\};", src, re.S)
    assert m, "MACRO_SRC 표 없음"
    return m.group(0) + "\n" + _func(src, "macroCollected")


def test_macro_collected_table_says_which_charts_have_no_source():
    code = r"""
const vm = require('vm');
const ctx = {};
vm.createContext(ctx);
vm.runInContext(process.env.SRC.replace('const MACRO_SRC', 'var MACRO_SRC'), ctx);
const ccs = ['kr','us','eu','cn','jp','de','uk'];
const out = {};
for (const k of ['gdp','cpi','unemp','trade']) out[k] = ccs.filter(c => vm.runInContext(`macroCollected('${c}','${k}')`, ctx));
process.stdout.write(JSON.stringify(out));
"""
    got = _node(code, env={"SRC": _macro_src_block()})
    assert got["trade"] == ["kr"], got           # 수출은 한국만 모은다
    assert "cn" not in got["unemp"], got        # 중국 실업률은 모으지 않는다
    assert len(got["gdp"]) == 7 and len(got["cpi"]) == 7, got


def test_macro_empty_chart_is_a_reason_line_not_blank_axes():
    body = _func(_app(1), "initMacroPage")
    # 값이 없으면 캔버스 대신 「자료 없음 — 이유」 한 줄, 차트는 만들지 않는다
    assert "econ-chart-empty" in body and "<b>자료 없음</b> — ${why[k]}" in body
    assert "수집하지 않습니다" in body and "값을 아직 받지 못했습니다" in body
    for k, cid in (("gdp", "gdpMacro"), ("cpi", "cpiMacro"), ("unemp", "unempMacro"), ("trade", "tradeMacro")):
        assert re.search(r"if\s*\(\s*!why\." + k + r"\s*\)\s*charts\['" + cid + r"'\]\s*=", body), cid


def test_trade_value_labels_use_theme_text_and_token_size():
    src = _app(1)
    i = src.index("id:'tradeValueLabels'")
    plug = src[i:src.index("ctx.restore()", i)]
    plug = re.sub(r"(?m)^\s*//.*$", "", plug)        # 주석(옛 값 설명)은 빼고 코드만 본다
    assert "getThemeColors().txt" in plug
    assert "econTokFontPx('--font-size-xs'" in plug
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", plug), "값 레이블에 색 글자(hex)가 남아 있다"
    assert not re.search(r"\b600\b", plug), "SEED 에 없는 굵기 600"
    assert not re.search(r"\d+px\s", plug.replace("${econTokFontPx", "")), "글자 크기를 직접 적었다"


# ── #36 거시 「전체 지표」 묶음 — 나라 수는 고유 나라로, 같은 나라가 두 번이면 칸에 지표 이름 ─────
def test_macro_group_counts_unique_countries_and_names_repeated_cells():
    src = _app(1)
    body = _func(src, "_macroGroupMeta") + "\n" + _func(src, "_macroCellName")
    code = r"""
const vm = require('vm');
const rows = [
  {id:'exports_kr', label:'수출', data:'economicIndicators.kr.exports_kr'},
  {id:'exports_idx_kr', label:'수출금액지수', data:'economicIndicators.kr.exports_idx_kr'},
  {id:'us10y', label:'미국 국채 10Y', data:'yieldCurve.us:10Y', alsoData:['economicIndicators.us.us10y']},
  {id:'us2y', label:'미국 국채 2Y', data:'yieldCurve.us:2Y', alsoData:['economicIndicators.us.us2y']},
];
const ECON_IND = { rows, label: (id, fb) => (rows.find(r => r.id === id) || {}).label || fb };
const ctx = { window: { ECON_IND }, Set, String };
vm.createContext(ctx);
vm.runInContext(process.env.SRC, ctx);
const KR = '\u{1F1F0}\u{1F1F7}', US = '\u{1F1FA}\u{1F1F8}', JP = '\u{1F1EF}\u{1F1F5}';
ctx.exp = [{cc:KR, name:'수출', dataPath:'economicIndicators.kr.exports_kr'}, {cc:KR, name:'수출금액지수', dataPath:'economicIndicators.kr.exports_idx_kr'}];
ctx.bond = [{cc:US, name:'10년 국채', dataPath:'economicIndicators.us.us10y'}, {cc:US, name:'2년 국채', dataPath:'economicIndicators.us.us2y'}, {cc:JP, name:'국채 10년 (월평균)', dataPath:'economicIndicators.jp.bond10y_jp'}];
ctx.gdp = [{cc:KR, name:'GDP 성장률'}, {cc:US, name:'GDP 성장률'}];
const run = s => vm.runInContext(s, ctx);
process.stdout.write(JSON.stringify({
  exp: run('_macroGroupMeta(exp)'), bond: run('_macroGroupMeta(bond)'), gdp: run('_macroGroupMeta(gdp)'),
  names: run('bond.map(_macroCellName).concat(exp.map(_macroCellName))'),
}));
"""
    got = _node(code, env={"SRC": body})
    assert got["exp"]["countries"] == 1 and got["exp"]["named"] is True, got
    assert got["bond"]["countries"] == 2 and got["bond"]["named"] is True, got
    assert got["gdp"] == {"countries": 2, "named": False, "tail": "2개국"}, got
    assert "2개국" not in got["exp"]["tail"] and "1개국" in got["exp"]["tail"], got
    # 레지스트리 이름에서 앞의 나라 이름만 뺀다 — 레지스트리에 없으면 지표 원래 이름
    assert got["names"] == ["국채 10Y", "국채 2Y", "국채 10년 (월평균)", "수출", "수출금액지수"], got


def test_macro_group_header_uses_unique_count():
    body = _func(_app(1), "buildMacroIndicatorTable")
    assert "${items.length}개국" not in body, "같은 나라 두 지표를 2개국으로 센다"
    assert "_macroGroupMeta(items)" in body and "_macroCellName(r)" in body


# ── #39 「오늘」은 한국 날짜 — toISOString() 은 UTC 라 한국 00~09시엔 어제가 된다 ──────────
_UTC_TODAY = re.compile(r"new Date\(\)\.toISOString\(\)\.(?:slice|substring)\(0,\s*10\)")
_KST_INLINE = re.compile(r"new Date\(Date\.now\(\)\s*\+\s*(?:9\s*\*\s*36|8\s*\*\s*86400)[^)]*\)\.toISOString\(\)\.slice\(0,\s*10\)")


def test_kst_today_is_korean_calendar_day_whatever_the_device_zone():
    code = r"""
const vm = require('vm');
const out = {};
for (const [tz, now] of [['UTC', '2026-12-11T23:30:00Z'], ['America/New_York', '2026-12-11T23:30:00Z'], ['Asia/Seoul', '2026-12-12T14:59:00Z'], ['UTC', '2026-12-12T15:00:00Z']]) {
  const fixed = Date.parse(now);
  const D = class extends Date { constructor(...a) { a.length ? super(...a) : super(fixed); } static now() { return fixed; } };
  const ctx = { Date: D };
  vm.createContext(ctx);
  vm.runInContext(process.env.SRC, ctx);
  out[tz + ' ' + now] = [vm.runInContext('kstToday()', ctx), vm.runInContext('kstToday(8)', ctx), vm.runInContext('kstToday(-1)', ctx)];
}
process.stdout.write(JSON.stringify(out));
"""
    got = _node(code, env={"SRC": _func(_app(1), "kstToday")})
    assert got["UTC 2026-12-11T23:30:00Z"] == ["2026-12-12", "2026-12-20", "2026-12-11"], got   # 한국 08:30
    assert got["America/New_York 2026-12-11T23:30:00Z"][0] == "2026-12-12", got
    assert got["Asia/Seoul 2026-12-12T14:59:00Z"][0] == "2026-12-12", got                    # 한국 23:59
    assert got["UTC 2026-12-12T15:00:00Z"][0] == "2026-12-13", got                          # 한국 자정


def test_no_utc_date_used_as_today_in_legacy_screen():
    bad = []
    for n in range(1, 8):
        src = _app(n)
        body = _func(src, "kstToday") if n == 1 else ""
        for i, line in enumerate(src.splitlines(), 1):
            if "utc-ok" in line or (body and line.strip() and line in body):
                continue
            if _UTC_TODAY.search(line) or _KST_INLINE.search(line):
                bad.append(f"app{n}.js:{i}: {line.strip()[:110]}")
    assert not bad, "「오늘」을 kstToday() 로:\n" + "\n".join(bad)


# ── #40 네이버 옛 주소 — 2026-12-12 실측 410(exchangeList · interestDailyQuote · investorDealTrendDay) · 404(bondList) ──
DEAD_NAVER = ("exchangeList.naver", "interestDailyQuote.naver", "investorDealTrendDay.naver", "bondList.naver")


def _legacy_sources():
    yield "index.html", _read(INDEX)
    for n in range(0, 10):
        p = os.path.join(JS, f"app{n}.js")
        if os.path.exists(p):
            yield f"js/app{n}.js", _read(p)


def test_no_dead_naver_address_on_legacy_screen():
    bad = [f"{name}: {path}" for name, src in _legacy_sources() for path in DEAD_NAVER if path in src]
    assert not bad, "네이버가 410/404 로 닫은 주소가 남아 있다:\n" + "\n".join(bad)


def test_dead_investor_client_fallback_is_removed():
    # investorDealTrendDay 를 긁던 브라우저 보강 경로 — 원천이 410 이라 늘 빈손이었고, 실패를 「응답 없음」으로만 남겼다.
    for name, src in _legacy_sources():
        assert "fetchNaverInvestorTradingClient" not in src, name
        assert "_investorClientTried" not in src, name


def test_market_tab_links_point_to_current_naver_pages():
    src = _app(1)
    m = re.search(r"const NAVER_MARKET_LINKS = \{(.*?)\};", src, re.S)
    assert m
    links = dict(re.findall(r"(\w+):\s*'([^']+)'", m.group(1)))
    assert set(links) >= {"fx", "rate", "bond", "commodity"}, links
    for k, u in links.items():
        assert u.startswith(("https://stock.naver.com/", "https://m.stock.naver.com/")), (k, u)
    # 화면에 처음 찍히는 링크(외환 탭)도 같은 주소여야 한다 — 탭을 누르기 전까지 index.html 의 href 가 보인다
    html = _read(INDEX)
    hm = re.search(r'<a id="naverMarketLink" href="([^"]+)"', html)
    assert hm and hm.group(1) == links["fx"], (hm and hm.group(1), links["fx"])


# ── #41 UI 게이트 두 개(화면 없는 지표 · 390 화면수)가 지금 자료로 실패 ─────────────────────
STRUCTURE = os.path.join(ROOT, "tests", "ui", "structure.mjs")
BUNDLES = os.path.join(ROOT, "bundles")


def _registry_rows():
    rows = []
    for line in _read(os.path.join(JS, "app0.js")).splitlines():
        t = line.strip()
        if t.startswith('{"id":'):
            rows.append(json.loads(t.rstrip(",")))
    assert rows, "js/app0.js 에서 레지스트리 행을 못 읽음"
    return rows


def _s18_bundles():
    m = re.search(r"const S18_SCREEN_BUNDLES = \[(.*?)\];", _read(STRUCTURE), re.S)
    assert m, "structure.mjs 에 S18_SCREEN_BUNDLES 가 없다 — S18 이 새 화면 묶음을 안 센다"
    return re.findall(r"'([^']+)'", m.group(1))


def test_s18_bundle_tests_are_marked_live_data():
    """S18 두 시험은 봇이 런마다 다시 쓰는 bundles/ 를 읽는다 — live_data 로 묶지 않으면 수집 런의 시험 관문
    (`-m "not live_data"`)이 자료 한 번 흔들림에 떨어져, 그 자료를 고칠 수집이 막힌다(conftest 의 교착 설명)."""
    from conftest import LIVE_DATA
    assert {"test_s18_counts_new_screen_bundles_that_exist", "test_s18_no_indicator_is_collected_without_any_screen"} \
        <= LIVE_DATA.get(os.path.basename(__file__), set())


def test_s18_counts_new_screen_bundles_that_exist():
    names = _s18_bundles()
    # 화면 묶음 다섯 갈래(홈 · 렌즈 · 시장 7)는 빠짐없이 — 하나라도 빠지면 그 화면에만 있는 지표가 「화면 없음」이 된다
    assert {"home", "lens"} <= set(names), names
    assert {n for n in names if n.startswith("market-")} == {
        os.path.splitext(f)[0] for f in os.listdir(BUNDLES) if f.startswith("market-") and f.endswith(".json")}, names
    for n in names:
        assert os.path.exists(os.path.join(BUNDLES, n + ".json")), n
    # 레지스트리 전체 목록 · 종목 목록은 화면이 아니다 — 세면 모든 지표가 「화면 있음」이 된다
    assert "registry" not in names and "stocks-kr" not in names, names


def test_s18_no_indicator_is_collected_without_any_screen():
    # structure.mjs S18 과 같은 셈: 옛 화면에 없고(onScreen:false · collectOnly 아님) 새 화면 묶음에도 없는 지표 = 0
    on_new = set()

    def walk(v):
        if isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, dict):
            if isinstance(v.get("id"), str):
                on_new.add(v["id"])
            for x in v.values():
                walk(x)

    for n in _s18_bundles():
        with open(os.path.join(BUNDLES, n + ".json"), encoding="utf-8") as f:
            walk(json.load(f))
    hidden = [r["id"] for r in _registry_rows()
              if r.get("onScreen") is False and not r.get("collectOnly") and r["id"] not in on_new]
    assert not hidden, f"수집만 하고 어느 화면에도 없는 지표: {hidden}"


def test_commodity_lead_has_no_pointer_tail():
    # 「원자재 방향은 아래 엘니뇨·라니냐 카드」 — 바로 아래 카드가 같은 말을 한다. 390 에서 결론 줄을 세 줄로 늘렸다.
    body = "\n".join(l for l in _func(_app(1), "_leadMarket").splitlines() if not l.strip().startswith("//"))
    assert "원자재 방향은 아래" not in body
    assert "' 진행 중'" in body   # 국면 한 마디는 남긴다


def test_market_tab_row_stays_one_line_on_narrow_screens():
    html = _read(INDEX)
    m = re.search(r"@media \(max-width: 480px\) \{\s*:root \{ --gap-w: 12px; \}(.*?)\n\}", html, re.S)
    assert m, "390 화면 머리 블록을 못 찾음"
    block = re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S)
    rule = re.search(r"([^{}]*#marketMainTabs[^{}]*)\{([^}]*)\}", block)
    assert rule and "nowrap" in rule.group(2) and "overflow-x: auto" in rule.group(2), \
        "#marketMainTabs 가 좁은 화면 한 줄 가로 스크롤 규칙에 없다"


def test_merlens_fired_chains_capped_on_narrow_screens():
    body = _func(_app(7), "_merChainHTML")
    assert re.search(r"\.slice\(0,\s*_merNarrow\(\)\s*\?\s*2\s*:\s*3\)", body), "좁은 화면 사슬 상한(2)이 없다"
    # 줄인 만큼은 「나머지 전이 경로 N개(발동 M 포함)」 줄이 전이 경로 맵으로 보낸다
    assert "나머지 전이 경로" in body


# ── 백업 파일은 남이 만든 것일 수 있다 (2026-12-23 보안 개편) ─────────────────────
def test_backup_restore_takes_only_known_names():
    src = _app(4)
    keys = re.search(r"var ECON_BACKUP_KEYS = \[.*?\];", src, re.S).group(0)
    names = ["econ_notes", "econ_notes_bak1", "portfolioV1", "portfolioV1:u1", "pfLedgerV1:u1", "econ_watch_v1", "econPrefsV1:u1",
             "cfProxyBase", "econSyncHashKeep_v1", "econMe_v1", "pfSyncKeyHash", "econLockPin_v2", "matpin-visits", "__proto__"]
    r = _node("eval(process.env.SRC + '; process.stdout.write(JSON.stringify(JSON.parse(process.env.K).filter(_backupKeyOk)))')",
              env={"SRC": keys + "\n" + _func(src, "_backupKeyOk"), "K": json.dumps(names)})
    assert r == names[:7]
    assert "_backupKeyOk(k)" in _func(src, "importAllUserData") if "function importAllUserData" in src else "_backupKeyOk(k)) {" in src


def test_notes_from_a_file_are_text_not_code():
    src = _app(1)
    clean = re.search(r"const cleanNotes = .*?;\n", src, re.S).group(0)
    code = r"""
const vm = require('vm');
const el = { innerHTML: '' };
const ctx = { document: { getElementById: () => el }, curNoteId: null, String, Array, Date };
vm.createContext(ctx);
vm.runInContext(process.env.SRC, ctx);
const evil = '<img src=x onerror=alert(1)>';
ctx.arr = [{ id: "x');alert(1);('", title: evil, date: evil, tag: evil, author: evil }, null, 3, { id: 'note_1', title: '정상' }];
vm.runInContext('var notes = cleanNotes(arr); renderNoteList()', ctx);
process.stdout.write(JSON.stringify({ html: el.innerHTML, ids: vm.runInContext('notes.map(n => n.id)', ctx) }));
"""
    r = _node(code, env={"SRC": _func(src, "safeIds") + "\n" + clean + _func(src, "escapeHtml") + "\n" + _func(src, "renderNoteList")})
    assert "<img" not in r["html"] and "x')" not in r["html"]
    assert len(r["ids"]) == 2 and r["ids"][1] == "note_1" and "'" not in r["ids"][0]


def test_safe_ids_keep_links_and_drop_code():
    code = """const f = eval('(' + process.env.SRC + ')');
process.stdout.write(JSON.stringify(f({ groups: [{ id: "g');x('" }], items: [{ id: 'i1', gid: "g');x('", avg: '<b>', qty: '3', name: "it's" }, { id: 'i2', avg: ['<b>'], qty: null, fxBuy: { a: 1 } }], n: null, fid: { a: 1 } })))"""
    r = _node(code, env={"SRC": _func(_app(1), "safeIds")})
    assert r["groups"][0]["id"] == r["items"][0]["gid"] == "g_);x(_"
    assert r["items"][1] == {"id": "i2", "avg": None, "qty": None, "fxBuy": None}
    assert r["items"][0]["avg"] is None and r["items"][0]["qty"] == 3 and r["items"][0]["name"] == "it's" and r["fid"] == ""
