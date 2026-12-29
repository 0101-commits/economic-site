---
paths:
  - "scripts/**/*kakao*"
  - "scripts/**/*alert_redesign*"
  - "scripts/discord_card.py"
  - "scripts/notify_discord.py"
  - ".github/workflows/kakao-daily.yml"
---

## KakaoTalk Integration

- `KAKAO_REST_API_KEY` + `KAKAO_REFRESH_TOKEN` secrets required
- **발송 토큰은 `send_kakao_digest.refresh_access_token()` 하나로 받는다**: 서버(Worker `POST /kakao/token`, 머리 `X-Push-Write-Key`) 먼저, 안 되면 카카오에 직접(2026-12-29). 갱신 토큰은 서버 KV `kakao:token` 이 보관하고, 카카오가 새것을 주면(만료 한 달 전부터) 서버가 바꿔 둔다. 카톡을 보내는 단계에는 `PUSH_WRITE_KEY` 를 함께 준다(빠지면 `test_kakao_token.py` 가 잡는다)
- Cloudflare Worker cron (`:02 UTC` each slot) starts `kakao-daily.yml` (event `kakao-send`)
- Duplicate-send guard: GHA cache marker keyed by `date + slot`; a manual run always bypasses it. The server's runs carry the input `auto` (same event name as a manual run), so they do not bypass
- Charts use `matplotlib`. 피드 이미지는 슬롯 편성(`discord_card.PROFILES`) 기반 정사각 카드가 1순위이고, `SLOT_CHARTS_WEEKDAY`(슬롯별 2티커 라인 차트)는 그 폴백으로 남아 있다 — 카드가 안정될 때까지 삭제하지 말 것
- **카카오 발송은 전부 카드(사진)가 본문이다**(기획 v3 — 정기 시황·주간·종목·급변·서킷 발동/해제·테스트·장 마감). 새 발송을 추가할 때는 `kakao.send_card()` 를 쓰고 정사각 카드를 함께 만들 것 — `send_memo` 직접 호출은 `scripts/tests/test_kakao_cards.py` 가 실패시킨다
- 수신 모드는 “나와의 채팅”으로 유지한다(변수 `KAKAO_FRIENDS=0`). 푸시가 필요하면 `docs/KAKAO_SETUP.md ⑤`(보조 계정 + `friends` 재동의)를 따라야 하고, 그때까지 **카톡 무음은 버그가 아니다**. 실시간 울림은 웹앱 푸시가 담당(2026-10-13, 디스코드는 운영 경고만)
- **알림 글의 역할 분담(2026-09-24 개편, 게이트 `scripts/tests/test_alert_redesign.py`)** — 카드 = 얼마나 움직였나, 글 = 카드가 못 하는 말. 규칙:
  - **제목은 `send_kakao_digest.headline()` 하나**(정기·마감, 두 채널 공통): `M/D 슬롯이름 · 이례 1건 · 주인공 · 두 번째 움직임`, `TITLE_MAX`=48자. 제목에 시각(`18시 시황`)을 쓰지 않는다. 이례는 `discord_card.market_anomalies()`(카드 키 + MOVE·VKOSPI·미/한 10Y) — 주인공 후보(`anomalies()`, 인트라데이 가능한 키만)보다 넓다. 같은 날 같은 이례는 `repeat_hit()` 로 한 번만(`.kakao_focus.json` 에 제목 이례도 기록)
  - **카톡 사진 아래 두 줄 = `slot_ai_line()`(그 카드 숫자로 Gemini 한 문장, `kakao-daily.yml` 에 `GEMINI_API_KEY`) + 이유(메르 사슬) 또는 슬롯 주제 뉴스(`slot_news`)**. 지표 블록은 전부 행으로. AI 문장은 `ai_briefing.slot_line_ok` 가 상대 시점어(내일·연휴·다음 주)·권유를 거른다 — 실패하면 문장 없이 보낸다
  - **표기 단일 원천은 `discord_card`**: `stale_tag`(기준일 꼬리표 — 본문 `_stale_tag` 도 이걸 부른다) · `period_label`/`week_period`(기간) · `kr_closed`(휴장 = `marketCalendarKr.today.open is False`) · `tile_asof`(금리 FRED 지연·휴장 지수 타일에 `·9/22` 꼬리표). 묵은 값의 변화는 제목에 올리지 않는다(`■0bp` 방지)
  - 디스코드 지표 버튼 라벨은 **방향 이모지 + 이름만**(등락률은 카드가 한 번만 말한다), 유틸 버튼 2개(대시보드·지금 시세). 카톡 버튼 라벨은 `quote_btn_title()`(8자 — 급변 경로 포함)
  - 수급은 12시 슬롯만 잠정으로 싣는다(`PROVISIONAL_FLOW_SLOTS`, 꼬리표는 `investor_flows` 판정 그대로). 교차검증 실패도 네이버 값을 싣는다(2026-12-11 D2), 오늘 행이 없을 때만 생략. 마감 특징주는 `_kospi_movers()`(±30% 초과 = 상장 첫날·코스닥 제외)
