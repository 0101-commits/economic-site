"""테스트 공통 설정 — 네트워크 차단과 `network` 표식.

GitHub Actions 의 「Run tests」 단계(fetch-data · stock-alerts · kakao-daily)가 이 폴더를 그대로 돌린다.
거기서 시세 서버가 느리거나 막혀 있다는 이유로 발송이 멈추면 안 되고, 그 반대로 실제 서버가 준 값에 따라
통과·실패가 갈려도 안 된다. 그래서 테스트는 **네트워크 없이** 돈다.

① 외부 접속 차단 — 루프백(127.0.0.1 · localhost)만 통한다. 이름 풀이나 연결을 시도하면 곧바로 예외가 난다
   (코드가 예외를 삼키고 폴백으로 가는 경로는 그대로 폴백으로 간다). 실측(2026-10-05): 차단한 채로 505건 전부
   통과했고, 접속을 시도한 건 3곳뿐이었다 — test_card_layout(마감 카드의 수급) · test_kakao_cards(주간 카드의
   수급), 둘 다 m.stock.naver.com 이 안 되면 「집계 중」으로 그리는 경로다.
② `@pytest.mark.network` — 진짜 네트워크가 있어야 뜻이 있는 테스트의 표식. 차단을 풀고 돌리되
   CI(`CI` 환경 변수)에서는 건너뛴다. 지금은 표식이 필요한 테스트가 없다.
"""
import os
import socket
import sys

import pytest

_LOCAL = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "", None}
_ALLOW = [False]                                   # network 표식이 붙은 테스트가 도는 동안만 True

_real_getaddrinfo = socket.getaddrinfo
_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex


def _is_local(address):
    try:
        host = address[0]
    except (TypeError, IndexError):
        return True
    return host in _LOCAL or str(host).startswith("127.")


def _blocked(target):
    return ConnectionRefusedError(f"테스트는 외부 네트워크를 쓰지 않는다: {target} (필요하면 @pytest.mark.network)")


def _getaddrinfo(host, *args, **kwargs):
    if _ALLOW[0] or host in _LOCAL:
        return _real_getaddrinfo(host, *args, **kwargs)
    raise socket.gaierror(socket.EAI_NONAME, f"테스트는 외부 네트워크를 쓰지 않는다: {host}")


def _connect(self, address):
    if _ALLOW[0] or _is_local(address):
        return _real_connect(self, address)
    raise _blocked(address)


def _connect_ex(self, address):
    if _ALLOW[0] or _is_local(address):
        return _real_connect_ex(self, address)
    return 111                                     # ECONNREFUSED — connect_ex 는 예외 대신 오류 번호를 돌려준다


socket.getaddrinfo = _getaddrinfo
socket.socket.connect = _connect
socket.socket.connect_ex = _connect_ex


def pytest_configure(config):
    config.addinivalue_line("markers", "network: 실제 네트워크가 있어야 하는 테스트 — 차단을 풀고 돌리며 CI 에서는 건너뜀")
    config.addinivalue_line("markers", "live_data: 커밋된 data.json · bundles · mer_* 등 봇이 쓰는 자료를 직접 읽어 판정하는 테스트 — PR 시험은 전부 돌고 수집·종목 알림 런의 관문은 `-m \"not live_data\"`")


# 봇이 쓰는 자료 파일을 직접 읽어 판정하는 시험(파일 → 시험 이름, 매개변수 뺀 이름). 수집 중 자료가 한 번 흔들리면 이 시험이
# 떨어지고, 그 자료를 고칠 수집은 시험 관문에 막히는 교착이 난다(2026-12-04 02:15). 그래서 수집 · 종목 알림 런의 관문은
# `-m "not live_data"` 로 이 시험을 빼고, PR 시험(tests.yml)은 전부 돌려 자료 불일치를 여전히 잡는다.
# 새로 자료를 읽는 시험을 만들면 여기에 더한다(찾는 법: 자료 파일을 비운 채 돌려 떨어지는 시험 + open 감사).
LIVE_DATA = {
    "test_a19_collector.py": {"test_a19_builds_three_blocks", "test_calendar_block_marks_fred_outage_preserved"},
    "test_build_bundles.py": {"test_each_bundle_within_200kb", "test_investor_daily_includes_kosdaq_when_collected"},
    "test_build_indicators.py": {"test_generated_registry_is_current"},
    "test_bundle_usage.py": {"test_unread_keys_do_not_grow"},
    "test_card_layout.py": {"test_no_text_overlap_in_any_card"},
    "test_card_links.py": {"test_dashboard_fallback_is_the_same_indicator_screen"},
    "test_check_releases.py": {"test_mapped_leaves_exist_in_registry_and_economic_indicators"},
    "test_discord_card.py": {"test_all_profiles_render_both_shapes", "test_square_survives_missing_hero"},
    "test_fetch_fundamentals.py": {"test_etf_excluded_and_us_loop"},
    "test_health_report.py": {"test_counts_and_text", "test_diff", "test_missing_source_status", "test_weekly_sections_gap_episodes_lane"},
    "test_history_split.py": {"test_consumers_identical_after_split_on_real_data"},
    "test_kakao_cards.py": {"test_weekly_square_exists"},
    "test_legacy_screen_audit.py": {"test_s18_counts_new_screen_bundles_that_exist", "test_s18_no_indicator_is_collected_without_any_screen"},
    "test_mer_aggregate.py": {"test_signals_output_shape"},
    "test_mer_extract_quality.py": {"test_all_quotes_80_chars_or_less", "test_cache_file_present_and_nonempty", "test_date_format_iso", "test_econ_ratio_within_expected_band", "test_impact_direction_is_valid_enum", "test_impact_horizon_is_valid_enum", "test_impact_strength_in_range", "test_no_duplicate_lognos", "test_risk_flags_within_allowed_list", "test_stance_view_is_integer_in_range"},
    "test_new_data_2026_10.py": {"test_bundles_carry_new_fields_within_200kb", "test_health_judges_new_paths"},
    "test_p1_collector.py": {"test_data_sla_counts_only_preserved_true"},
    "test_readability.py": {"test_readability_gates"},
    "test_s5_freshness.py": {"test_gap_falls_back_to_history_end_without_read", "test_gap_when_calendar_act_is_newer_than_read_ref", "test_no_gap_when_act_missing_or_same_period", "test_quarter_leaf_compares_quarters"},
    "test_src_at.py": {"test_collection_time_fallback_without_src_at", "test_live_asof_uses_source_time_when_known", "test_old_source_time_is_not_live", "test_src_at_future_or_garbage_is_ignored"},
    "test_stock_reasons.py": {"test_bundle_usage_gate_excuses_new_keys", "test_data_sla_treats_blocks_as_one_item", "test_home_reasons_today_only"},
    "test_struct_bench_data.py": {"test_home_brief_carries_new_fields", "test_kr_open_close_and_bundle_market", "test_meta_hashes_are_bundle_content"},
    "test_tombstone.py": {"test_health_table_does_not_measure_tombstoned_leaf"},
    "test_v2_briefing.py": {"test_six_slots_dry_run_on_real_data"},
    "test_v2_check_copy.py": {"test_every_event_fits_lock_screen_line"},
    "test_v2_data_fixes.py": {"test_btc_freshness_is_minutes_based_like_a_24h_asset", "test_btc_is_in_global_strip_and_crypto_view", "test_btc_leaves_macro_realestate_lens_registry_bytes_unchanged"},
    "test_v2_members.py": {"test_member_briefing_has_no_owner_personal_rows", "test_member_gets_no_weekly_push_briefing", "test_member_morning_briefing_has_no_owner_personal_rows_ai_fallback", "test_member_noon_close_push_has_no_owner_personal_rows"},
    "test_v2_news_history.py": {"test_run_calls_history_sink_only_in_daily_mode"},
    "test_v2_parity.py": {"test_no_portfolio_money_words_in_templates_or_rows"},
}


def pytest_collection_modifyitems(config, items):
    for item in items:
        if item.originalname in LIVE_DATA.get(os.path.basename(str(item.fspath)), ()):
            item.add_marker(pytest.mark.live_data)
    if not os.environ.get("CI"):
        return
    skip = pytest.mark.skip(reason="network 표식 — CI 에서는 외부 서버를 부르지 않는다")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_light_env(monkeypatch):
    """경량 수집 런(fetch-data.yml)은 잡 전체에 FETCH_LIGHT=1 을 건 채 시험 관문을 돈다. merge_newer.merge 등은 이 값으로
    「경량 런」 몫을 고르므로, 그대로 두면 같은 시험이 PR 시험(값 없음)에선 통과하고 경량 런에선 떨어진다(12-04 02:53,
    test_origin_newer_wins). 시험은 환경과 무관하게 — 경량 런을 보는 시험은 monkeypatch.setenv 로 직접 켠다."""
    monkeypatch.delenv("FETCH_LIGHT", raising=False)


@pytest.fixture(autouse=True)
def _kakao_off(monkeypatch):
    """알림 v2 의 카톡 세션은 런당 한 번 만드는 모듈 전역(deliver._KAKAO_SESSION)이다. 기본은 「꺼짐」({})으로 두고
    테스트가 끝나면 되돌린다 — test_check_halts 가 수집 시점에 심는 가짜 키 · 가짜 send_kakao_digest 로 메모 세션이
    만들어져 다음 테스트로 새면 결과가 수집 순서에 달린다. 카톡 경로를 보는 테스트는 직접 None 으로 되돌려 새로 만든다."""
    scripts = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from alerts_v2 import deliver
    monkeypatch.setattr(deliver, "_KAKAO_SESSION", {})


@pytest.fixture(autouse=True)
def _network_policy(request):
    _ALLOW[0] = request.node.get_closest_marker("network") is not None
    yield
    _ALLOW[0] = False


@pytest.fixture(autouse=True)
def _no_live_hub(monkeypatch):
    """경량 런 시험이 진짜 허브 값을 섞지 않게 한다(허브 시험은 칸을 직접 넣는다)."""
    fd = sys.modules.get("fetch_data")
    if fd is not None and hasattr(fd, "_hub_items"):
        monkeypatch.setattr(fd, "_hub_items", lambda get=None: {})
