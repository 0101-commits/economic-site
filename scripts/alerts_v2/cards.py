"""카톡 카드 — 사건 카드 · 묶음 카드(기획서 5장). 1080×1080, discord_card 정사각 골격 재사용.

deliver.py 가 `event_card_png(row, ctx)` · `bundle_card_png(rows, ctx)` 로 부른다. 실패하면 **예외**를 던진다 —
deliver 가 잡아 텍스트로 내려간다(조용한 None 으로 빈 카드가 나가지 않게). 한글 폰트가 없을 때도 마찬가지다
(행 글자가 한국어라 영문 강등이 안 되고, 두부(□) 카드를 보내느니 텍스트가 낫다).

판독 규격(CLAUDE.md): 카톡은 카드를 약 270px 로 줄여 보인다 → 모든 글자는 discord_card.SQ_MIN_FS(13pt) 이상,
긴 글은 글자수가 아니라 렌더 폭으로 자른다(_clip). 색은 등락색 2(UP · DN) + 검정 + 회색뿐, 이모지 없음.
"""
from __future__ import annotations

import datetime as dt
import io
import os
import sys

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import discord_card as dc  # noqa: E402

LEVEL_KO = {"alarm": "경보", "alert": "주의", "notice": "안내", "record": "기록"}
FRESH_KO = {"live": "지금", "prev": "전일", "stale": "묵음", "kept": "이전 값", "missing": "없음"}
UP_DIRS, DOWN_DIRS = ("up", "buy"), ("down", "sell")
FS_TITLE, FS_PILL = 22, 15
FS_WHY, FS_LABEL = 23, 16
TOP_Y = 0.955                      # _head 의 제목 기준선
CHART_BOX = [0.03, 0.285, 0.94, 0.26]
BUNDLE_MAX = 6


def _plt():
    plt, ko = dc._setup()
    if not ko:
        raise RuntimeError("한글 폰트 없음 — 카드 대신 텍스트로 보낸다")
    return plt


def _new(plt):
    fig = plt.figure(figsize=dc.SQ, dpi=dc.SQ_DPI)
    fig.patch.set_facecolor(dc.BG)
    return fig


def _png(fig) -> bytes:
    try:
        buf = io.BytesIO()
        fig.savefig(buf, format="png", facecolor=dc.BG)
        return buf.getvalue()
    finally:
        dc._STATE["plt"].close(fig)


def _hhmm(ts) -> str:
    try:
        return dt.datetime.fromisoformat(str(ts)).strftime("%H:%M")
    except ValueError:
        return ""


def _md(as_of) -> str:
    s = str(as_of or "")
    try:
        d = dt.date.fromisoformat(s[:10])
        return f"{d.month}/{d.day}"
    except ValueError:
        return s


def _value_text(row: dict) -> str:
    v = row.get("value")
    if isinstance(v, str) and v:
        return v                                         # 글자 그대로
    if v is not None and v != "":
        from .compose import fmt_num                     # 숫자는 문구 틀과 같은 한 벌 표기(−2,040억)
        return fmt_num(v, row.get("unit") or "")
    tail = str(row["title"]).split(" · ", 1)
    return tail[1] if len(tail) > 1 else "—"


def _dir_color(d) -> str:
    return dc.UP if d in UP_DIRS else dc.DN if d in DOWN_DIRS else dc.INK


def _pill(fig, level: str, x: float) -> None:
    """등급 알약 — 경보만 검정 채움 흰 글자, 알림 · 안내 · 기록은 테두리."""
    from matplotlib.patches import FancyBboxPatch
    label = LEVEL_KO.get(level, str(level))
    fs = dc._fs(FS_PILL, True)
    w, h, cy = dc._text_w(fig, label, fs, "bold") + 0.036, 0.044, TOP_Y + 0.0145
    solid = level == "alarm"
    fig.patches.append(FancyBboxPatch(
        (x, cy - h / 2), w, h, boxstyle="round,pad=0,rounding_size=0.012", transform=fig.transFigure,
        fc=dc.INK if solid else dc.BG, ec=dc.INK, lw=1.6))
    fig.text(x + w / 2, cy, label, color=dc.BG if solid else dc.INK, fontsize=fs, fontweight="bold",
             ha="center", va="center")


def _big(fig, text: str, color: str) -> None:
    """큰 숫자 하나 — 폭이 모자라면 글자를 줄이고, 그래도 안 들어가면 렌더 폭으로 자른다."""
    fs = 80.0
    while dc._text_w(fig, text, fs, "bold") > 0.94 and fs > 40:
        fs *= 0.92
    fig.text(0.03, 0.79, dc._clip(fig, text, 0.94, fs, "bold"), color=color, fontsize=fs, fontweight="bold")


def _line(fig, label: str, text: str, y: float) -> None:
    """「왜」 · 「다음」 한 줄 — 왼쪽에 작은 이름표, 오른쪽에 본문."""
    if not text:
        return
    fig.text(0.03, y, label, color=dc.MUT, fontsize=dc._fs(FS_LABEL, True), fontweight="bold")
    fs = dc._fs(FS_WHY, True)
    fig.text(0.13, y, dc._clip(fig, text, 0.97 - 0.13, fs), color=dc.INK, fontsize=fs)


def _chart(row: dict, ctx):
    """(xs, ys) 7점. 3점 미만이면 (None, []) — 차트 자리는 칸 3 이 쓴다."""
    fn = getattr(ctx, "series", None)
    pts = [p for p in (fn(row["target"], 7) if fn and row.get("target") else []) if p.get("close") is not None][-7:]
    ys = [float(p["close"]) for p in pts]
    if len(ys) < 3:
        return None, []
    try:
        xs = [dt.datetime.fromisoformat(str(p["date"])) for p in pts]
    except (KeyError, ValueError):
        xs = None
    return xs, ys


def _source(row: dict, ctx) -> str:
    reg = getattr(ctx, "registry", None) or {}
    rid = getattr(ctx, "rid", None) or (lambda t: t)
    return str((reg.get(rid(row.get("target"))) or {}).get("source") or "")


def _guarded(draw, *args):
    """그리다 실패하면 그림을 닫고 예외를 다시 던진다(런 하나에 수십 장 — 열린 채 쌓이지 않게)."""
    plt = _plt()
    fig = _new(plt)
    try:
        draw(plt, fig, *args)
    except BaseException:
        plt.close(fig)
        raise
    return fig


def _event_fig(row: dict, ctx):
    return _guarded(_draw_event, row, ctx)


def _bundle_fig(rows: list[dict], ctx):
    return _guarded(_draw_bundle, list(rows), ctx)


# 숫자가 주인공이 아닌 사건 — 카드 대신 사진 없는 피드로 보낸다(deliver.photo_worthy). 큰 숫자 자리에 「3」(휴장 일수) ·
# 「1」(새 글 수) · 「잠정실적」 같은 글자가 박히던 카드였다(2026-10-11 사용자: 「그림과 텍스트가 중복」).
TEXT_EVENTS = {"D5", "E1", "E5", "F1", "F2", "F3", "F4", "G1", "G2", "G3", "G5", "H2", "H4"}   # D5 = 종목 수급(주 수)
FLOW_FAMILY = "D"


def photo_worthy(row: dict) -> bool:
    """카드(사진)를 그릴 사건인가 — 값이 숫자이고 글자 사건이 아니면."""
    v = row.get("value")
    return (isinstance(v, (int, float)) and not isinstance(v, bool)
            and str(row.get("event") or "") not in TEXT_EVENTS)


def _event_name(row: dict) -> str:
    try:
        from . import schema
        return str(schema.by_id(schema.load_events()).get(row.get("event"), {}).get("name") or row.get("event") or "")
    except Exception:                                        # noqa: BLE001
        return str(row.get("event") or "")


def _subject(row: dict, ctx) -> str:
    """카드 둘째 줄 = 무엇(대상). 수급 사건은 대상 id 가 시장(kospi)이라 「코스피 외국인」."""
    if str(row.get("event") or "").startswith(FLOW_FAMILY):
        return "코스피 외국인" if row.get("target") in ("kospi", None, "") else str(row.get("target"))
    reg = getattr(ctx, "registry", None) or {}
    rid = getattr(ctx, "rid", None) or (lambda t: t)
    r = reg.get(rid(row.get("target"))) or {}
    from .context import is_stock
    if not r and is_stock(str(row.get("target") or "")) and callable(getattr(ctx, "stock", None)):
        try:                                           # 종목 — 제목은 30자에서 이름을 줄이므로 온전한 이름은 시세 조회(런 안 캐시)에서
            nm = ((ctx.stock(row.get("target")) or {}).get("name") or "").strip()
        except Exception:                              # noqa: BLE001 — 카드 둘째 줄 하나로 발송을 막지 않는다
            nm = ""
        if nm:
            return nm
    return str(r.get("short") or r.get("label") or str(row.get("title") or "").split(" · ")[0])


def _big_text(row: dict, ctx) -> str:
    from .compose import fmt_num
    reg = getattr(ctx, "registry", None) or {}
    rid = getattr(ctx, "rid", None) or (lambda t: t)
    r = reg.get(rid(row.get("target"))) or {}
    unit = row.get("unit") or r.get("unit") or ""
    s = fmt_num(row.get("value"), unit, None if unit == "억" else r.get("decimals"))
    if unit == "억" and isinstance(row.get("value"), (int, float)) and row["value"] > 0:
        s = "+" + s
    return s.replace("−", "-")                               # 카드 글꼴에 U+2212 가 없을 수 있다


def _chg_text(row: dict) -> str:
    c = row.get("chg")
    if not isinstance(c, (int, float)) or str(row.get("event") or "").startswith(FLOW_FAMILY):
        return ""
    return f"{'▲' if c > 0 else '▼' if c < 0 else '■'}{abs(c):.2f}%"


def _flow_series(ctx, as_of=None) -> list[tuple]:
    """수급 사건의 작은 막대 — 사건 기준일까지 외국인 7영업일(판정과 같은 자료 규칙). 끝 막대 = 그 사건의 날."""
    try:
        from .judges_flow_cal import _flow
        end = dt.date.fromisoformat(str(as_of)[:10]) if as_of else None
        return [(d, v) for d, _r, v in _flow(ctx, "foreign") if end is None or d <= end][-7:]
    except Exception:                                        # noqa: BLE001
        return []


def _flow_bars(plt, fig, pts, box) -> None:
    from .compose import fmt_num
    ax = fig.add_axes(box)
    ax.set_facecolor(dc.TILE)
    vals = [v for _d, v in pts]
    ax.bar(range(len(vals)), vals, color=[dc.UP if v > 0 else dc.DN for v in vals], width=0.6)
    ax.axhline(0, color=dc.FAINT, lw=1.0)
    ax.set_xticks(range(len(pts)))
    ax.set_xticklabels([f"{d.month}/{d.day}" for d, _v in pts], color=dc.FAINT, fontsize=dc._fs(14, True))
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.tick_params(length=0)
    ax.text(0.012, 1.045, "최근 영업일 외국인 순매수(억 원)", transform=ax.transAxes, color=dc.MUT,
            fontsize=dc._fs(16, True), va="bottom")
    lo, hi = min(vals + [0]), max(vals + [0])
    pad = (hi - lo) * 0.18 or 1.0
    ax.set_ylim(lo - pad, hi + pad)
    ax.text(len(vals) - 1, vals[-1], fmt_num(vals[-1], "억").replace("−", "-"), color=dc.INK, fontweight="bold",
            fontsize=dc._fs(15, True), ha="center", va="bottom" if vals[-1] >= 0 else "top")


def _draw_event(plt, fig, row: dict, ctx) -> None:
    """사건 카드(기획서 5장) — 사전 이름 + 등급 + 시각 / 대상 / 큰 숫자 + 등락 / 작은 차트(임계 점선) / 칸 / 꼬리.
    「왜 · 다음」은 카드에 그리지 않는다 — 카톡은 카드를 약 270px 로 줄여 보이므로 문장은 카드 아래 글(본래 크기)이
    맡는다. 같은 줄이 그림과 글에 두 번 나오던 중복을 없앤다(2026-10-11)."""
    name = _event_name(row) or str(row["title"]).split(" · ")[0]
    stale = row.get("fresh") not in ("live", None, "")
    meta = " · ".join(x for x in (_hhmm(row.get("ts")), f"{_md(row.get('asOf'))} 기준" if stale else "") if x)
    dc._head(fig, name, meta, fs_t=FS_TITLE)
    shown = dc._clip(fig, name, 0.62, dc._fs(FS_TITLE, True), "bold")
    _pill(fig, row["level"], 0.03 + dc._text_w(fig, shown, dc._fs(FS_TITLE, True), "bold") + 0.015)
    fs_sub = dc._fs(26, True)
    fig.text(0.03, 0.855, dc._clip(fig, _subject(row, ctx), 0.94, fs_sub), color=dc.MUT, fontsize=fs_sub)
    color = _dir_color(row.get("dir"))
    big, chg = _big_text(row, ctx), _chg_text(row)
    fs = 80.0
    while dc._text_w(fig, big, fs, "bold") > (0.62 if chg else 0.94) and fs > 40:
        fs *= 0.92
    fig.text(0.03, 0.70, dc._clip(fig, big, 0.94, fs, "bold"), color=color, fontsize=fs, fontweight="bold")
    if chg:
        fc = dc._fs(34, True)
        fig.text(0.03 + dc._text_w(fig, big, fs, "bold") + 0.025, 0.70, chg, color=color, fontsize=fc, fontweight="bold")

    cells = []
    if isinstance(row.get("z"), (int, float)):
        cells.append(dc._cell("세기", f"{abs(row['z']):.1f}σ", "평소 변동의 배수"))
    if isinstance(row.get("line"), (int, float)):
        cells.append(dc._cell("기준선", dc._fmt(row["line"])))
    if stale:
        cells.append(dc._cell("기준", _md(row.get("asOf"))))
    top = 0.60                                       # 큰 숫자(기준선 0.70) 아래로 차트 제목이 붙지 않게
    box_h = (top - (0.23 if cells else 0.09)) - 0.06
    if str(row.get("event") or "").startswith(FLOW_FAMILY):
        pts = _flow_series(ctx, row.get("asOf"))
        if len(pts) >= 3:
            _flow_bars(plt, fig, pts, [0.03, top - box_h, 0.94, box_h])
    else:
        xs, ys = _chart(row, ctx)
        if ys:
            up = row.get("dir") in UP_DIRS or (row.get("dir") not in DOWN_DIRS and ys[-1] >= ys[0])
            lines = [(row["line"], color if color != dc.INK else dc.MUT, dc._fmt(row["line"]))]                 if isinstance(row.get("line"), (int, float)) else []
            dc._sq_panel(fig, [0.03, top - box_h, 0.94, box_h], ys, xs=xs, up=up, label=f"최근 {len(ys)}영업일",
                         lines=lines)
    if cells:
        dc._draw_cells(fig, [cells], (0.03, 0.065, 0.94, 0.15), (18, 26, 15), square=True)
    src = _source(row, ctx)
    fig.text(0.03, 0.022, " · ".join(x for x in (f"출처 {src}" if src else "",) if x),
             color=dc.FAINT, fontsize=dc._fs(13, True))


def _draw_bundle(plt, fig, rows: list[dict], ctx) -> None:
    if not rows:
        raise ValueError("묶음 카드: 행이 없다")
    dc._head(fig, f"하루 한도 넘은 알림 {len(rows)}건", _hhmm(max(str(r.get("ts") or "") for r in rows)), fs_t=FS_TITLE)
    fs, fl = dc._fs(24, True), dc._fs(FS_LABEL, True)
    for i, r in enumerate(rows[:BUNDLE_MAX]):
        y = 0.84 - i * 0.125
        fig.text(0.03, y, LEVEL_KO.get(r.get("level"), ""), color=dc.MUT, fontsize=fl, fontweight="bold")
        fig.text(0.14, y, dc._clip(fig, str(r["title"]), 0.97 - 0.14, fs), color=dc.INK, fontsize=fs)
        fig.add_artist(plt.Line2D([0.03, 0.97], [y - 0.034] * 2, transform=fig.transFigure, color=dc.FAINT,
                                  lw=0.8, alpha=0.35))
    if len(rows) > BUNDLE_MAX:
        fig.text(0.03, 0.095, f"+{len(rows) - BUNDLE_MAX}", color=dc.MUT, fontsize=dc._fs(26, True), fontweight="bold")
    fig.text(0.03, 0.022, "ecom · 알림 기록에서 전체 보기", color=dc.FAINT, fontsize=dc._fs(13, True))


# ---------- 브리핑 카드 ----------
# 정사각 한 장 = ① 칸 3(이름 · 큰 등락 · 값) ② 알림 시간띠(점 · 건수) ③ 다음 주요 일정 칩. 글 문장 없음 —
# 칸 · 시간띠 · 일정을 만드는 쪽은 briefing.build(spec).
def quote(ctx, target: str):
    """번들 띠(화면과 같은 값) → (이름, 값 글자, 등락 글자, 등락값, 기준일 date|None). 값이 없으면 None.
    금리(단위 %)의 등락은 bp, 나머지는 %."""
    from .compose import MINUS, fmt_num
    fn = getattr(ctx, "strip", None)
    s = fn(target) if fn else None
    if not s or s.get("value") is None:
        return None
    unit = s.get("unit") or ""
    val = fmt_num(s["value"], unit if unit in ("%", "$") else "", s.get("decimals"))
    if unit == "%":
        c = s.get("change")
        txt = "" if c is None else f"{'+' if c >= 0 else MINUS}{abs(c) * 100:.0f}bp"
    else:
        c = s.get("changePct")
        txt = "" if c is None else f"{'▲' if c > 0 else '▼' if c < 0 else '■'}{abs(c):.2f}%"
    try:
        day = dt.date.fromisoformat(str(s.get("asOf"))[:10])
    except ValueError:
        day = None
    return str(s.get("short") or s.get("label") or target), val, txt, c, day


def _chg_color(c) -> str:
    return dc.UP_TXT if (c or 0) > 0 else dc.DN_TXT if (c or 0) < 0 else dc.MUT


AMBER = "#D98A00"                  # 주의 점 — 경보(상승색) · 안내(회색)와 갈리는 유일한 따뜻한 색
AMBER_TXT = "#8A5A00"              # 주의 글자(흰 바탕 6:1)
LV_ORDER = ("alarm", "alert", "notice")
LV_DOT = {"alarm": (dc.UP, 17), "alert": (AMBER, 12), "notice": (dc.FAINT, 8)}      # (색, 점 크기 pt)
LV_TXT = {"alarm": dc.UP_TXT, "alert": AMBER_TXT, "notice": dc.MUT}
FS_TILE = (20, 38, 20)             # 칸 이름표 · 큰 등락 · 값
FS_STRIP, FS_TICK = 20, 14
X0, X1 = 0.06, 0.94                # 시간띠 양끝(점이 캔버스 가장자리에 안 닿게 안쪽)
Y_FLOOR = 0.07                     # 꼬리(0.022) 위로 남길 자리


def _fit_fs(fig, s: str, max_w: float, fs: float, weight: str = "normal") -> float:
    """폭 max_w 안에 들어갈 때까지 글자 크기를 줄인다(하한 SQ_MIN_FS)."""
    fs = float(fs)
    while fs > dc.SQ_MIN_FS and dc._text_w(fig, s, fs, weight) > max_w:
        fs -= 1
    return max(fs, dc.SQ_MIN_FS)


def _tile_color(c) -> str:
    return dc.UP_TXT if (c or 0) > 0 else dc.DN_TXT if (c or 0) < 0 else dc.INK


def _tiles(fig, tiles: list[dict], top: float, h: float) -> None:
    """칸 ≤3 한 줄 — 이름표(회색) · 큰 등락(상승 빨강 · 하락 파랑) · 아래 작은 값."""
    from matplotlib.patches import FancyBboxPatch
    gap = 0.02
    w = (0.94 - gap * (len(tiles) - 1)) / len(tiles)
    fl, fb, fv = (dc._fs(f, True) for f in FS_TILE)
    for i, t in enumerate(tiles):
        x = 0.03 + i * (w + gap)
        fig.patches.append(FancyBboxPatch((x, top - h), w, h, boxstyle="round,pad=0,rounding_size=0.015",
                                          transform=fig.transFigure, fc=dc.TILE, ec="none"))
        cx, inner = x + w / 2, w - 0.04
        lab = dc._clip(fig, t.get("label", ""), inner, fl, "bold")
        fig.text(cx, top - 0.065, lab, color=dc.MUT, fontsize=fl, fontweight="bold", ha="center")
        big = str(t.get("big") or "")
        fs = _fit_fs(fig, big, inner, fb, "bold")
        fig.text(cx, top - 0.155, big, color=_tile_color(t.get("chg")), fontsize=fs, fontweight="bold", ha="center")
        sub = dc._clip(fig, t.get("sub", ""), inner, fv)
        if sub:
            fig.text(cx, top - 0.22, sub, color=dc.MUT, fontsize=fv, ha="center")


def _strip(fig, plt, strip: dict) -> None:
    """시간띠 — 가로선 위 점(등급별 색 · 크기), 이름은 경보 · 가장 큰 주의만(≤2), 아래 눈금 · 등급별 건수."""
    fig.text(0.03, 0.585, strip.get("caption", ""), color=dc.INK, fontsize=dc._fs(19, True), fontweight="bold")
    dots = strip.get("dots") or []
    if not dots:
        fig.text(0.5, 0.43, strip.get("empty") or "알림 없음", color=dc.MUT, fontsize=dc._fs(24, True), ha="center")
        return
    ya = 0.40
    X = lambda f: X0 + (X1 - X0) * min(max(f, 0.0), 1.0)                     # noqa: E731
    fig.add_artist(plt.Line2D([X0, X1], [ya] * 2, transform=fig.transFigure, color=dc.FAINT, lw=2.0))
    fk = dc._fs(FS_TICK, True)
    for f, lab in strip.get("ticks") or []:
        fig.add_artist(plt.Line2D([X(f)] * 2, [ya - 0.012, ya + 0.012], transform=fig.transFigure, color=dc.FAINT, lw=1.2))
        fig.text(X(f), ya - 0.06, lab, color=dc.MUT, fontsize=fk, ha="center")
    for lv in reversed(LV_ORDER):                                            # 작은 점 먼저 — 큰 점이 위에
        col, ms = LV_DOT[lv]
        for d in dots:
            if d["level"] == lv:
                fig.add_artist(plt.Line2D([X(d["x"])], [ya], transform=fig.transFigure, marker="o", markersize=ms,
                                          color=col, markeredgecolor=dc.BG, markeredgewidth=1.5, linestyle="none"))
    fs, placed = dc._fs(FS_STRIP, True), [[], []]
    for d in [d for d in dots if d.get("label")][:2]:
        s = dc._clip(fig, d["label"], 0.46, fs, "bold")
        w = dc._text_w(fig, s, fs, "bold")
        x0 = min(max(X(d["x"]) - w / 2, 0.03), 0.97 - w)
        tier = 1 if any(x0 < b + 0.012 and x0 + w > a - 0.012 for a, b in placed[0]) else 0
        placed[tier].append((x0, x0 + w))
        fig.text(x0, 0.465 + 0.05 * tier, s, color=LV_TXT[d["level"]], fontsize=fs, fontweight="bold")
    # 건수 한 줄 — 「● 경보 1  ● 주의 3  ● 안내 4」
    counts = strip.get("counts") or {}
    items = [(lv, f"{LEVEL_KO[lv]} {counts.get(lv, 0)}") for lv in LV_ORDER]
    fc, dot_w, gap = dc._fs(19, True), 0.026, 0.045
    total = sum(dot_w + dc._text_w(fig, s, fc, "bold") for _, s in items) + gap * (len(items) - 1)
    x = 0.5 - total / 2
    for lv, s in items:
        fig.add_artist(plt.Line2D([x + 0.007], [0.2925], transform=fig.transFigure, marker="o", markersize=10,
                                  color=LV_DOT[lv][0], linestyle="none"))
        fig.text(x + dot_w, 0.285, s, color=dc.INK, fontsize=fc, fontweight="bold")
        x += dot_w + dc._text_w(fig, s, fc, "bold") + gap


def _draw_brief(plt, fig, spec: dict) -> None:
    """spec = {title, meta, tiles:[{label, big, chg, sub}], strip:{caption, dots:[{x, level, label}], ticks:[(x, 글)],
    counts:{등급: 건수}, empty}, next, foot}. 세 구역 — ① 칸 3 ② 시간띠 ③ 다음 일정 칩. 빈 구역은 짧은 회색 글로 대신한다."""
    from matplotlib.patches import FancyBboxPatch
    dc._head(fig, spec["title"], spec.get("meta", ""), fs_t=24, y=0.935)
    tiles = (spec.get("tiles") or [])[:3]
    if tiles:
        _tiles(fig, tiles, 0.895, 0.25)
    else:
        fig.text(0.5, 0.77, "시세 집계 중", color=dc.MUT, fontsize=dc._fs(24, True), ha="center")
    _strip(fig, plt, spec.get("strip") or {})
    fig.text(0.03, 0.215, "다음 일정", color=dc.MUT, fontsize=dc._fs(18, True), fontweight="bold")
    fig.patches.append(FancyBboxPatch((0.03, 0.09), 0.94, 0.095, boxstyle="round,pad=0,rounding_size=0.015",
                                      transform=fig.transFigure, fc=dc.TILE, ec="none"))
    nxt = spec.get("next") or "예정된 주요 일정 없음"
    fs = _fit_fs(fig, nxt, 0.88, 28, "bold")
    fig.text(0.5, 0.118, nxt, color=dc.INK if spec.get("next") else dc.MUT, fontsize=fs, fontweight="bold", ha="center")
    fig.text(0.03, 0.022, spec.get("foot") or "ecom", color=dc.FAINT, fontsize=dc._fs(13, True))


def brief_card_png(spec: dict) -> bytes:
    """브리핑 카드 1080² PNG — 제목줄 · ① 칸 3 · ② 알림 시간띠 · ③ 다음 일정 칩 · 꼬리."""
    return _png(_guarded(_draw_brief, spec))


def event_card_png(row: dict, ctx) -> bytes:
    """사건 카드 1080² PNG — 제목줄(이름 · 등급 · 시각) · 큰 숫자 · 왜 · 다음 · 작은 차트 · 칸 3 · 꼬리."""
    return _png(_event_fig(row, ctx))


def bundle_card_png(rows: list[dict], ctx) -> bytes:
    """「알림 N건 더」 카드 1080² PNG — 제목줄 + 행 ≤6(넘치면 +N) + 꼬리."""
    return _png(_bundle_fig(rows, ctx))


# ---------- B안 시세판(브리핑 아침 · 점심 · 마감, 2026-11-20 사용자 결정 D9=B · 기획 4ioDhgSA ④) ----------
PXF = 72 / dc.SQ_DPI               # 1080px 카드의 1px = 0.48pt — 시안(card_proto) 의 px 치수를 그대로 쓴다
BOARD_TOP, BOARD_FLOOR = 0.815, 0.085


def _bt(fig, x, y, s, px, color=None, weight="normal", ha="left"):
    return fig.text(x, y, s, fontsize=max(px * PXF, dc.SQ_MIN_FS), color=color or dc.INK, fontweight=weight,
                    ha=ha, va="baseline")


def _bpill(fig, x, y, s, px=26):
    from matplotlib.patches import FancyBboxPatch
    fs = max(px * PXF, dc.SQ_MIN_FS)
    w = dc._text_w(fig, s, fs, "bold") + 0.03
    fig.patches.append(FancyBboxPatch((x, y - 0.016), w, 0.05, boxstyle="round,pad=0,rounding_size=0.025",
                                      transform=fig.transFigure, fc=dc.BG, ec="#D5DAE1", lw=1.2))
    fig.text(x + 0.015, y, s, fontsize=fs, color=dc.MUT, fontweight="bold", va="baseline")


def _bbar(fig, yc, frac, chg) -> None:
    """가운데 선 기준 막대 — 오름 오른쪽(빨강) · 내림 왼쪽(파랑), 길이 = |frac|(1 = 끝)."""
    from matplotlib.patches import Rectangle
    cx, half = 0.885, 0.055
    fig.patches.append(Rectangle((cx - 0.001, yc - 0.03), 0.002, 0.06, transform=fig.transFigure, fc="#C9CFD7"))
    if not chg:
        return
    w = max(0.004, min(1.0, abs(frac)) * half)
    fig.patches.append(Rectangle((cx if chg > 0 else cx - w, yc - 0.017), w, 0.034, transform=fig.transFigure,
                                 fc=dc.UP if chg > 0 else dc.DN))


def _draw_board(plt, fig, spec: dict) -> None:
    """spec = {title, meta, sections:[{head, tag?, rows:[{name, sub?, big, chg?, bar?, plain?}]}], foot}.

    구역 머리(회색 굵게 · 꼬리표 알약) → 행(이름 · 값 · 등락 · 막대). 행이 적으면 행 간격을 넓혀 아래 빈 띠를 줄이고,
    많으면 좁힌다(구역 · 행이 넘치면 뒤 구역부터 뺀다 — 카드는 숫자, 나머지는 글 행이 맡는다)."""
    _bt(fig, 0.06, 0.905, spec.get("title", ""), 52, weight="bold")
    _bt(fig, 0.94, 0.905, spec.get("meta", ""), 30, dc.FAINT, ha="right")
    secs = [s for s in spec.get("sections") or [] if s.get("rows")]
    head_h, gap = 0.072, 0.012
    while secs:
        n = sum(len(s["rows"]) for s in secs)
        room = BOARD_TOP - BOARD_FLOOR - len(secs) * head_h - (len(secs) - 1) * gap
        row_h = min(0.085, room / max(n, 1))
        if row_h >= 0.058:
            break
        secs = secs[:-1]
    y = BOARD_TOP
    for sec in secs:
        _bt(fig, 0.06, y, sec["head"], 30, dc.MUT, "bold")
        if sec.get("tag"):
            _bpill(fig, 0.06 + dc._text_w(fig, sec["head"], max(30 * PXF, dc.SQ_MIN_FS), "bold") + 0.02, y, sec["tag"])
        y -= head_h
        for r in sec["rows"]:
            big = str(r.get("big") or ("" if r.get("plain") else "—"))
            fb = max((40 if r.get("plain") else 44) * PXF, dc.SQ_MIN_FS)
            bw = dc._text_w(fig, big, fb, "normal" if r.get("plain") else "bold")
            wide = bool(r.get("wide") and r.get("sub"))      # 발표 결과 — 이름 위 · 예상 · 이전 아래 작은 줄(세 칸)
            right = 0.42 if (r.get("sub") and not wide) else 0.80 - bw - 0.03
            name = dc._clip(fig, str(r.get("name") or ""), right - 0.06, max(42 * PXF, dc.SQ_MIN_FS))
            _bt(fig, 0.06, y + (0.012 if wide else 0), name, 42)
            if wide:
                _bt(fig, 0.06, y - 0.03, dc._clip(fig, str(r["sub"]), right - 0.06, max(28 * PXF, dc.SQ_MIN_FS)), 28,
                    dc.FAINT)
            elif r.get("sub"):
                _bt(fig, 0.60, y, dc._clip(fig, str(r["sub"]), 0.19, max(40 * PXF, dc.SQ_MIN_FS)), 40, dc.FAINT,
                    ha="right")
            color = _chg_color(r.get("chg")) if r.get("chg") is not None else dc.INK
            _bt(fig, 0.80, y, big, 40 if r.get("plain") else 44, color, "normal" if r.get("plain") else "bold", ha="right")
            if r.get("bar") is not None:
                _bbar(fig, y + 0.013, r["bar"], r.get("chg"))
            y -= row_h
        y -= gap
    _bt(fig, 0.06, 0.028, spec.get("foot") or "ecom", 26, dc.FAINT)


def board_card_png(spec: dict) -> bytes:
    """브리핑 B안 시세판 1080² PNG."""
    return _png(_guarded(_draw_board, spec))


# ---------- 넓은 그림(브리핑 아침 · 점심 · 마감, 2026-12-11 사용자 결정 D1 = B안 · 명세 구축\SPEC.md) ----------
# 크기는 이 한 곳에서 정한다(폰 확인 뒤 바꿀 수 있게). 길이는 800 폭 기준 px — 그림은 그 2배(1600×800)로 그린다.
# 카톡 말풍선은 그림을 약 270칸 폭으로 보인다 → 화면 글자 높이 = 원본 px × 270 ÷ 그림 폭. 하한 9px 은 800 기준 27px 이고,
# 시험 발송(P0, 12-11 10:48) 뒤 띠 · 칸 이름 · 보조 줄을 34px 로 올렸다(30~32px 이 폰에서 작게 보였다). 큰 숫자는 52px,
# 칸이 좁으면 큰 숫자만 줄인다(34px 아래로는 안 간다).
WIDE = {"base": 800, "scale": 2, "dpi": 200, "dims": (800, 400), "show": 270,
        "strip": 34, "label": 34, "big": 52, "sub": 34, "floor": 34,
        "pad_x": 8, "div": 2, "strip_top": 16, "col_top": 64, "gap": 3, "chart_gap": 12, "bottom": 16, "line_w": 5}
WIDE_LINE = "#E3E7EB"              # 칸 사이 세로선
WIDE_ZERO = "#C9D0D7"              # 막대 0선


def _wpt(px: float) -> float:
    """800 기준 px → 그림 pt(2배 그림 · dpi 200)."""
    return px * WIDE["scale"] * 72 / WIDE["dpi"]


def _wide_color(c, gray=False, text=True) -> str:
    if gray:
        return dc.FAINT
    if not c:
        return dc.INK if text else dc.FAINT
    return (dc.UP_TXT if text else dc.UP) if c > 0 else (dc.DN_TXT if text else dc.DN)


def _wide_chart(fig, box, chart: dict, chg, gray: bool) -> None:
    """칸 아래 작은 그래프 — line(20일 선 · 마지막 점) 또는 bars(10일 막대, 마지막 막대만 진하게). 축 · 눈금 · 글자 없음."""
    vals = [float(v) for v in (chart.get("vals") or []) if isinstance(v, (int, float))]
    if len(vals) < 2:
        return
    ax = fig.add_axes(box)
    ax.set_axis_off()
    ax.set_xticks([])
    ax.set_yticks([])                                  # 눈금 글자 자체를 만들지 않는다(겹침 검사가 숨은 눈금도 센다)
    n = len(vals)
    lw = _wpt(WIDE["line_w"])
    if chart.get("kind") == "bars":
        neg, pos = any(v < 0 for v in vals), any(v > 0 for v in vals)
        ax.axhline(0, color=WIDE_ZERO, lw=lw * 0.4, zorder=1)
        for i, v in enumerate(vals):
            ax.bar(i, v, width=0.62, color=dc.UP if v >= 0 else dc.DN, alpha=1.0 if i == n - 1 else 0.38, zorder=2)
        top = max(abs(v) for v in vals) or 1
        ax.set_ylim(-top * 1.05 if neg else 0, top * 1.05 if pos else 0)
        ax.set_xlim(-0.6, n - 0.4)
        return
    color = _wide_color(chg, gray, text=False)
    xs = list(range(n))
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.08 or abs(hi) * 0.01 or 1
    ax.fill_between(xs, vals, lo - pad, color=color, alpha=0.10, lw=0)
    ax.plot(xs, vals, color=color, lw=lw, solid_joinstyle="round", solid_capstyle="round")
    ax.plot([xs[-1]], [vals[-1]], "o", color=color, ms=lw * 2.6, mec=dc.BG, mew=lw * 0.6, clip_on=False)
    ax.set_ylim(lo - pad, hi + pad)
    ax.set_xlim(-0.3, n - 0.45)                        # 마지막 점이 칸 오른쪽 끝에 잘리지 않게


def _draw_wide(fig, spec: dict) -> None:
    """spec = {strip, cols:[{label, label_alt?, big, sub, sub_alt?, chg, gray?, chart:{kind, vals}}]}(칸 셋).

    맨 위 날짜 띠 → 칸마다 이름(회색) · 큰 숫자(등락색) · 보조 줄(회색) · 작은 그래프. 칸 폭은 글자 폭 + 남는 자리를 고르게 —
    「외국인 12/9 확정」 · 「마지막 거래 11/25」 같은 긴 이름이 34px 를 지키며 들어가게. 그래도 넘치면 큰 숫자를 줄이고,
    그다음 짧은 이름(label_alt · sub_alt)으로 바꾼다. 숫자는 자르지 않는다."""
    W, base = WIDE, WIDE["base"]
    H = base * fig.get_figheight() / fig.get_figwidth()
    fx = lambda px: px / base                                  # noqa: E731  800 기준 px → 그림 비율(가로)
    fy = lambda px: 1 - px / H                                 # noqa: E731  위에서 px → 그림 비율(세로)
    tw = lambda s, px, wt="normal": dc._text_w(fig, s, _wpt(px), wt) * base   # noqa: E731
    cols = [dict(c) for c in spec.get("cols") or []][:3]
    if not cols:
        raise ValueError("넓은 그림에 칸이 없다")
    fig.text(fx(W["pad_x"]), fy(W["strip_top"]), spec.get("strip", ""), fontsize=_wpt(W["strip"]),
             fontweight="bold", color=dc.INK, va="top")
    room = base - (len(cols) - 1) * W["div"] - len(cols) * 2 * W["pad_x"]
    big_px = W["big"]

    def need(c, bp):
        return max(tw(c["label"], W["label"]), tw(c["big"], bp, "bold"), tw(c.get("sub") or "", W["sub"]))
    while sum(need(c, big_px) for c in cols) > room and big_px > W["floor"]:
        big_px -= 2
    for key in ("label", "sub"):                               # 그래도 넘치면 짧은 이름
        for c in cols:
            if sum(need(x, big_px) for x in cols) > room and c.get(f"{key}_alt"):
                c[key] = c[f"{key}_alt"]
    widths = [need(c, big_px) for c in cols]
    extra = max(0.0, room - sum(widths)) / len(cols)
    x = 0.0
    lab_h, big_h, sub_h = W["label"] * 1.22, big_px * 1.18, W["sub"] * 1.22
    chart_top = W["col_top"] + lab_h + W["gap"] + big_h + W["gap"] + sub_h + W["chart_gap"]
    for i, c in enumerate(cols):
        cw = widths[i] + extra
        x0 = x + W["pad_x"]
        gray = bool(c.get("gray"))
        y = W["col_top"]
        fig.text(fx(x0), fy(y), c["label"], fontsize=_wpt(W["label"]), color=dc.MUT, va="top")
        y += lab_h + W["gap"]
        fig.text(fx(x0), fy(y), c["big"], fontsize=_wpt(big_px), fontweight="bold",
                 color=dc.MUT if gray else _wide_color(c.get("chg")), va="top")
        y += big_h + W["gap"]
        if c.get("sub"):
            fig.text(fx(x0), fy(y), c["sub"], fontsize=_wpt(W["sub"]), color=dc.MUT, va="top")
        ch = H - W["bottom"] - chart_top
        if c.get("chart") and ch > 20:
            _wide_chart(fig, [fx(x0), 1 - (chart_top + ch) / H, fx(cw), ch / H], c["chart"],
                        c["chart"].get("chg", c.get("chg")), gray)      # 원달러 = 큰 숫자는 값(검정), 선 색은 등락
        x += cw + 2 * W["pad_x"]
        if i < len(cols) - 1:
            from matplotlib.patches import Rectangle
            fig.patches.append(Rectangle((fx(x), fy(H - W["bottom"])), fx(W["div"]), (H - W["bottom"] - W["col_top"]) / H,
                                         transform=fig.transFigure, fc=WIDE_LINE, lw=0))
            x += W["div"]


def wide_fig(spec: dict):
    """넓은 그림 figure(시험이 글자 상자를 재려고 쓴다 — 닫는 것은 부른 쪽)."""
    plt = _plt()
    w, h = WIDE["dims"]
    fig = plt.figure(figsize=(w * WIDE["scale"] / WIDE["dpi"], h * WIDE["scale"] / WIDE["dpi"]), dpi=WIDE["dpi"])
    fig.patch.set_facecolor(dc.BG)
    try:
        _draw_wide(fig, spec)
    except BaseException:
        plt.close(fig)
        raise
    return fig


def wide_card_png(spec: dict) -> bytes:
    """브리핑 넓은 그림 1600×800 PNG(카톡 dims = WIDE["dims"])."""
    return _png(wide_fig(spec))


# ---------- 주간 그림(토 09:00, 2026-12-12 기획 판 2 「ecom 주간 브리핑 개편 기획」 3안 무광 3D 요일 블록) ----------
# 색은 앱 디자인 판 3 토큰(app/src/styles/tokens.css 밝은 화면) 그대로 — 카톡에서 누르면 가는 앱과 같은 색(결정 D7).
# 값을 바꾸면 tokens.css 와 같이 바꾼다(test_v2_brief_weekly 가 대조한다). 일간 넓은 그림은 아직 discord_card 색이다(D6 = 12/19 확인 뒤).
APP = {"card": "#FFFFFF", "fill": "#F6F8FA", "ink-1": "#1E1E23", "ink-2": "#404048", "ink-3": "#767678",
       "faint": "#BCBDBF", "line": "#EDEFF2", "seg": "#E8ECEF", "accent": "#006F3A", "flat": "#B0B4B9",
       "up": "#F73631", "up-fill": "#ED3738", "down": "#007EFF", "down-fill": "#097DF3"}
WEEK = {"head": 34, "name": 34, "big": 52, "block": 34, "day": 34, "foot": 34, "floor": 34,
        "pad_x": 16, "head_top": 12, "row_top": 54, "row_pitch": 122, "base": 116,
        "bx": 282, "bw": 62, "pitch": 98, "max_h": 50, "dx": 16, "dy": 10, "slab_th": 7,
        "big_w": 240, "foot_top": 350}
SLAB = ("#E9ECF0", "#D9DEE4", "#C9CFD6")             # 받침 윗면 · 앞면 · 옆면(무광 회색 세 단)
_PRET: dict = {}


def pret_font() -> str | None:
    """Pretendard(앱 판 3 글꼴) 등록 → 글꼴 이름. PRET_FONT_PATH(정적 OTF 폴더 — briefing.yml 이 캐시로 받는다)가
    없거나 못 읽으면 None — 그때 주간 그림은 지금 한글 글꼴(Noto)로 그린다(글자 폭이 달라도 칸 맞춤이 다시 잰다)."""
    if "name" not in _PRET:
        name = None
        fp = os.path.expanduser(os.environ.get("PRET_FONT_PATH", "").strip())
        if fp and os.path.isdir(fp):
            try:
                from matplotlib import font_manager
                for n in sorted(os.listdir(fp)):
                    if n.lower().startswith("pretendard") and n.lower().endswith((".otf", ".ttf")):
                        f1 = os.path.join(fp, n)
                        font_manager.fontManager.addfont(f1)
                        name = font_manager.FontProperties(fname=f1).get_name()
            except Exception as e:                     # noqa: BLE001
                print(f"[card] PRET_FONT_PATH 등록 실패({type(e).__name__}) — 한글 기본 글꼴로 그림")
                name = None
        _PRET["name"] = name
    return _PRET["name"]


def _mix(hexc: str, other: str, t: float) -> str:
    a = [int(hexc[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(a, b))


def week_text_color(v) -> str:
    """글자 — 상승 · 하락 앱 글자색, 0(반올림 뒤)은 검정."""
    if v is None or abs(v) < 1e-9:
        return APP["ink-1"]
    return APP["up"] if v > 0 else APP["down"]


def week_fill_color(v) -> str:
    """블록 — 상승 · 하락 앱 도형색, 0 은 보합 회색."""
    if v is None or abs(v) < 1e-9:
        return APP["flat"]
    return APP["up-fill"] if v > 0 else APP["down-fill"]


class _WeekCanvas:
    """800×400 좌표(위 → 아래) 위에 그린다 — 그림은 그 2배(1600×800). 글자는 800 기준 px(34px 하한은 시험이 잰다)."""

    def __init__(self, plt):
        w, h = WIDE["dims"]
        self.fig = plt.figure(figsize=(w * WIDE["scale"] / WIDE["dpi"], h * WIDE["scale"] / WIDE["dpi"]), dpi=WIDE["dpi"])
        self.fig.patch.set_facecolor(APP["card"])
        ax = self.fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, w)
        ax.set_ylim(h, 0)
        ax.set_xticks([])                              # 눈금 글자 없음(축을 꺼도 눈금 글자는 남아 겹침 검사에 잡힌다)
        ax.set_yticks([])
        ax.set_axis_off()
        self.ax, self.w, self.h = ax, w, h
        self.font = pret_font()
        self.r = self.fig.canvas.get_renderer()

    def _kw(self, weight: str) -> dict:
        if self.font:
            return {"fontfamily": self.font, "fontweight": weight}
        return {"fontweight": "bold" if weight == "bold" else "normal"}   # Noto 정적 글꼴은 Regular · Bold 둘뿐

    def text(self, x, y, s, px, color, weight="normal", ha="left", va="top", z=9):
        return self.ax.text(x, y, s, fontsize=_wpt(px), color=color, ha=ha, va=va, zorder=z, **self._kw(weight))

    def width(self, s, px, weight="normal") -> float:
        t = self.ax.text(0, 0, s, fontsize=_wpt(px), **self._kw(weight))
        try:
            return t.get_window_extent(self.r).width / (self.fig.dpi * self.fig.get_figwidth()) * self.w
        finally:
            t.remove()

    def fit(self, s, px, room, weight="bold", floor=None) -> float:
        floor = WEEK["floor"] if floor is None else floor
        while px > floor and self.width(s, px, weight) > room:
            px -= 1
        return px

    def poly(self, pts, fc, z=2):
        from matplotlib.patches import Polygon
        self.ax.add_patch(Polygon(pts, closed=True, fc=fc, lw=0, zorder=z))

    def rect(self, x, y, wd, ht, fc, z=2):
        from matplotlib.patches import Rectangle
        self.ax.add_patch(Rectangle((x, y), wd, ht, fc=fc, lw=0, zorder=z))


def _week_block(c: _WeekCanvas, x, base, h, colr) -> None:
    """무광 블록 — 면 셋(앞 · 윗면 밝게 · 옆면 어둡게)을 명암 세 단으로만. 그러데이션 · 반사광 · 그림자 없음."""
    W = WEEK
    wd, dx, dy, h = W["bw"], W["dx"], W["dy"], max(h, 3)
    c.poly([(x, base - h), (x + dx, base - h - dy), (x + wd + dx, base - h - dy), (x + wd, base - h)], _mix(colr, "#FFFFFF", 0.38), 3)
    c.poly([(x + wd, base - h), (x + wd + dx, base - h - dy), (x + wd + dx, base - dy), (x + wd, base)], _mix(colr, "#000000", 0.16), 3)
    c.rect(x, base - h, wd, h, colr, 3)


def _week_slab(c: _WeekCanvas, base) -> None:
    W = WEEK
    x, wd, dx, dy, th = W["bx"], W["pitch"] * 4 + W["bw"], W["dx"], W["dy"], W["slab_th"]
    c.poly([(x - 8, base), (x - 8 + dx, base - dy), (x + wd + dx + 8, base - dy), (x + wd + 8, base)], SLAB[0], 2)
    c.rect(x - 8, base, wd + 16, th, SLAB[1], 2)
    c.poly([(x + wd + 8, base), (x + wd + dx + 8, base - dy), (x + wd + dx + 8, base - dy + th), (x + wd + 8, base + th)], SLAB[2], 2)


def _draw_week(c: _WeekCanvas, spec: dict) -> None:
    """spec = {head, tails:[…], rows:[{name, big, chg, gray?, days:[{wd, v|None, txt}]×5}]×2, foot:{label, big, chg, subs:[…]}}.

    맨 위 「주간 12/7(월)~12/11(금)」(+ 오른쪽 「미국 4거래일」 — 폭에 맞는 첫 후보, 없으면 뺌) → 두 줄(이름 · 주간 큰 숫자 ·
    요일 블록 다섯: 높이 = |그날 등락| ÷ 두 줄 가장 큰 움직임, 숫자는 블록 위) → 요일 글자 → 맨 아래 외국인 한 줄."""
    W = WEEK
    rows = list(spec.get("rows") or [])[:2]
    if not rows:
        raise ValueError("주간 그림에 줄이 없다")
    x0, right = W["pad_x"], c.w - W["pad_x"]
    c.text(x0, W["head_top"], spec.get("head", ""), W["head"], APP["ink-1"], "bold")
    head_w = c.width(spec.get("head", ""), W["head"], "bold")
    tail = next((t for t in spec.get("tails") or [] if head_w + 24 + c.width(t, W["head"], "medium") <= right - x0), "")
    if tail:
        c.text(right, W["head_top"], tail, W["head"], APP["ink-3"], "medium", ha="right")
    vals = [abs(d["v"]) for r in rows for d in r.get("days") or [] if isinstance(d.get("v"), (int, float))]
    top = max(vals, default=0) or 1
    for i, r in enumerate(rows):
        y0 = W["row_top"] + i * W["row_pitch"]
        base = y0 + W["base"]
        c.text(x0, y0 + 6, r["name"], W["name"], APP["ink-2"], "medium")
        big_px = c.fit(r["big"], W["big"], W["big_w"])
        c.text(x0, y0 + 50, r["big"], big_px, APP["ink-3"] if r.get("gray") else week_text_color(r.get("chg")), "bold")
        _week_slab(c, base)
        for j, d in enumerate((r.get("days") or [])[:5]):
            x = W["bx"] + j * W["pitch"]
            mid = x + W["bw"] / 2 + W["dx"] / 2
            v = d.get("v")
            if not isinstance(v, (int, float)):           # 휴장 · 값 없음 — 블록 없이 그 자리에 글자
                c.text(mid, base - 14, d.get("txt") or "—", W["block"], APP["ink-3"], "medium", ha="center", va="bottom")
                continue
            h = abs(v) / top * W["max_h"]
            _week_block(c, x, base, h, week_fill_color(v))
            c.text(mid, base - h - 14, d["txt"], W["block"], week_text_color(v), "bold", ha="center", va="bottom")
    days = (rows[0].get("days") or [])[:5]
    day_y = W["row_top"] + W["row_pitch"] + W["base"] + 14
    for j, d in enumerate(days):
        c.text(W["bx"] + j * W["pitch"] + W["bw"] / 2, day_y, d.get("wd", ""), W["day"], APP["ink-3"], "medium", ha="center")
    foot = spec.get("foot") or {}
    if foot.get("label"):
        x = x0
        parts = [(foot["label"] + " ", APP["ink-2"], "medium"), (foot.get("big") or "", week_text_color(foot.get("chg")), "bold")]
        used = sum(c.width(t, W["foot"], wt) for t, _c, wt in parts)
        sub = next((s for s in foot.get("subs") or [] if used + c.width(" · " + s, W["foot"], "medium") <= right - x0), "")
        if sub:
            parts.append((" · " + sub, APP["ink-3"], "medium"))
        for t, col, wt in parts:
            if t:
                c.text(x, W["foot_top"], t, W["foot"], col, wt)
                x += c.width(t, W["foot"], wt)


def weekly_fig(spec: dict):
    """주간 그림 figure(시험이 글자 상자를 재려고 쓴다 — 닫는 것은 부른 쪽)."""
    c = _WeekCanvas(_plt())
    try:
        _draw_week(c, spec)
    except BaseException:
        dc._STATE["plt"].close(c.fig)
        raise
    return c.fig


def weekly_card_png(spec: dict) -> bytes:
    """주간 브리핑 그림 1600×800 PNG(카톡 dims = WIDE["dims"] — 일간 넓은 그림과 같은 2:1)."""
    fig = weekly_fig(spec)
    try:
        buf = io.BytesIO()
        fig.savefig(buf, format="png", facecolor=APP["card"])
        return buf.getvalue()
    finally:
        dc._STATE["plt"].close(fig)
