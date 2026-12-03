// 🗂 설정 문서 층(데이터 신선도 6단계, 결정 D5 「거의 실시간」) — Durable Object 「PrefsHub」가 설정 공간 하나(KV 키 prefs:<공간>)를 맡는다.
//   한 공간 = 한 DO(idFromName(kvKey)). kvKey 는 Worker 가 인증(_authUser → _userKvKey) 뒤에만 정한다 — 요청이 이름을 고를 길은 없다.
//   DO 는 저장만 한다: 인증 · 본문 검사(크기 · 깊이 · 보유 이름 · _sanitizePrefs)는 Worker 가 먼저 끝내고 정리된 문서만 넘긴다.
//
// 규칙:
//   • 문서 + 판 번호(version, 저장마다 1씩). PUT 은 If-Match 가 판 번호(숫자) 또는 updatedAt(옛 화면) 과 같을 때만 — 다르면 409 + 지금 문서.
//     비교와 올리기는 메모리에서 await 없이 한 번에 한다(DO 는 요청 하나씩 — 저장소 쓰기는 다른 요청을 끼워 넣지 않는다).
//   • KV 거울: 옛 KV 키(prefs:<공간>) · 옛 모양 그대로 쓴다 — GET /prefs/all · 발송기(scripts/prefs_client.py) · 조용한 시간 읽기는 KV 를 읽는다.
//     내용이 바뀐 저장만 쓴다(KV 쓰기 하루 1,000 한도). 쓰기는 차례대로 · 늘 마지막 판으로. 실패하면 5분 뒤 alarm 이 KV 와 견줘 다시 쓴다.
//   • 처음 부를 때 한 번 KV 에서 읽어 온다(옛 저장본 이전). 그 뒤로는 KV 를 믿지 않는다 — KV 를 직접 고쳐도 DO 가 덮는다(README 「설정 이전 판」).
//     키 바꾸기 · 사람 표 이전처럼 공간을 옮기는 곳은 /seed 로 새 공간 DO 에 넣는다(빈 공간일 때만).
//   • 이전 판: 내용이 바뀐 저장마다 그날(한국 날짜) 첫 덮기 직전 판을 prev:<YYYY-MM-DD> 에 하나 남기고 30일 지난 것은 지운다(보유 prev 와 같은 규칙).
//   • 마지막 접속일(seen): 브라우저 요청(판 확인 · 받기 · 저장)이 온 한국 날짜. 하루에 한 번만 저장한다. 응답의 lastActiveDay = 이 요청 전의 값 —
//     앱이 90일 자동 강등을 「이 사람이 어느 기기에서든 90일 동안 앱을 안 열었나」로 판단하는 근거다(app/src/lib/personal/housekeeping.ts).
// cloudflare:workers 를 가져오지 않는 평범한 클래스다(노드 시험이 그대로 부른다 — cloudflare-worker/test_prefs_hub.mjs).
// 그룹 잇기 규칙(_sanitizeGroups)과 크기 상한은 worker.js 하위 클래스가 덮는다(이 파일은 worker.js 를 가져오지 않는다 — 고리가 생긴다).

export const PREFS_PREV_DAYS = 30;
export const PREFS_MIRROR_RETRY_MS = 5 * 60_000;
export const PREFS_SPACE = /^prefs:[A-Za-z0-9]{1,64}$/;   // legacy = 키 해시 앞 16자, 사람 표 = uid
const DAY_MS = 86_400_000;
const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;

/** 한국 날짜 YYYY-MM-DD. */
export const kstDay = ms => new Date(ms + 9 * 3600e3).toISOString().slice(0, 10);
/** 내용 지문 — v · updatedAt 을 뺀 문서. 칸 순서는 Worker _sanitizePrefs 가 늘 같게 만든다. */
export const contentSig = d => {
  if (!d || typeof d !== 'object') return '';
  const { v: _v, updatedAt: _u, ...rest } = d;
  return JSON.stringify(rest);
};
/** If-Match 값이 지금 판과 맞나. ''·'null' = 저장본 없음, 숫자 = 판 번호, 그 밖 = updatedAt(옛 화면 · 옛 계약). */
export function ifMatchOk(raw, version, updatedAt) {
  const want = String(raw).trim().replace(/^"|"$/g, '');
  if (want === '' || want === 'null') return !updatedAt;
  if (/^\d{1,15}$/.test(want)) return Number(want) === version;
  return want === (updatedAt || '');
}
/** Worker 가 공간 DO 를 부른다. kvKey 는 인증으로 정해진 공간만(_userKvKey · 사람 표 uid). */
export async function callPrefsHub(env, kvKey, path, init = {}) {
  const stub = env.PREFS.get(env.PREFS.idFromName(kvKey));
  const r = await stub.fetch('https://prefs' + path, { ...init, headers: { ...(init.headers || {}), 'X-Prefs-Space': kvKey } });
  let j = null;
  try { j = await r.json(); } catch (_) { /* 본문 없음 */ }
  return { status: r.status, j };
}

/**
 * Durable Object — storage 키: rec = { kvKey, version, doc, prevDay } · seen = 한국 날짜 · prev:<YYYY-MM-DD> = { version, doc, savedAt }.
 * 경로(Worker 만 부른다, 머리 X-Prefs-Space = kvKey):
 *   GET /v → { version, updatedAt, lastActiveDay } · GET /doc → { version, doc, lastActiveDay } · PUT /doc 본문 { clean, ifMatch, hasGroups }
 *   POST /seed 본문 { doc } → 빈 공간일 때만 넣는다 · DELETE /doc → 이 공간을 통째로 지운다(사람 지우기)
 *   GET /prev → { items: [{ day, version, updatedAt }] } · GET /prev?day=YYYY-MM-DD → { day, version, doc }
 */
export class PrefsHub {
  constructor(state, env) {
    this.state = state;
    this.env = env;
    this.rec = undefined;       // undefined = 아직 못 읽음 · null = 처음 보는 공간 · { kvKey, version, doc, prevDay }
    this.seenDay = null;
    this.mirroring = null;      // 진행 중인 KV 거울 쓰기(하나만)
    this.mirrorAgain = false;
    const load = () => this._load();
    this._ready = state && typeof state.blockConcurrencyWhile === 'function' ? state.blockConcurrencyWhile(load) : load();
  }

  /** 그룹 잇기 — 본문에 그룹 칸이 없으면 저장본 그룹 가운데 이번 관심 안의 id 만 남긴다. worker.js 하위 클래스가 _sanitizeGroups 로 덮는다. */
  groupsFor(groups, watch) {
    const ids = new Set((watch || []).map(w => w.id));
    return (groups || []).map(g => ({ name: g.name, ids: (g.ids || []).filter(id => ids.has(id)) }));
  }
  /** 저장 문서 크기 상한(UTF-8 바이트) — worker.js 하위 클래스가 PREFS_MAX_BYTES 로 덮는다. */
  get maxBytes() { return 32 * 1024; }

  async _load() {
    const r = await this.state.storage.get('rec');
    this.rec = r && typeof r === 'object' ? r : null;
    const s = await this.state.storage.get('seen');
    this.seenDay = typeof s === 'string' && DAY_RE.test(s) ? s : null;
  }

  /** 처음 보는 공간 — KV 저장본을 한 번 읽어 온다(없으면 빈 공간으로 적어 둔다). 다른 요청이 끼지 않게 blockConcurrencyWhile 안에서. */
  async _adopt(kvKey) {
    if (this.rec) return;
    const doc = await this.env.ECON_PORTFOLIO.get(kvKey, 'json');
    const ok = doc && typeof doc === 'object' && !Array.isArray(doc);
    const rec = { kvKey, version: ok ? 1 : 0, doc: ok ? doc : null, prevDay: null };
    await this.state.storage.put('rec', rec);
    this.rec = rec;
  }

  _json(status, obj) {
    return new Response(JSON.stringify(obj), { status, headers: { 'content-type': 'application/json; charset=utf-8' } });
  }

  /** 브라우저 요청이 왔다 — 이 요청 전의 마지막 접속일을 돌려주고, 날이 바뀌었으면 오늘로 적는다(하루 한 번 저장). */
  async _touch(now) {
    const before = this.seenDay;
    const today = kstDay(now);
    if (before !== today) { this.seenDay = today; await this.state.storage.put('seen', today); }
    return before;
  }

  async fetch(request) {
    await this._ready;
    const url = new URL(request.url);
    const kvKey = request.headers.get('X-Prefs-Space') || '';
    if (!PREFS_SPACE.test(kvKey)) return this._json(400, { error: 'bad_space' });
    const route = request.method + ' ' + url.pathname;
    if (route === 'DELETE /doc') return this._wipe();
    if (!this.rec) {
      const st = this.state;
      await (typeof st.blockConcurrencyWhile === 'function' ? st.blockConcurrencyWhile(() => this._adopt(kvKey)) : this._adopt(kvKey));
    }
    if (this.rec.kvKey !== kvKey) return this._json(500, { error: 'space_mismatch' });   // 이름 = kvKey 라 생길 수 없다 — 생기면 섞지 않고 멈춘다
    const now = Date.now();
    const doc = this.rec.doc;
    if (route === 'GET /v') {
      const lastActiveDay = await this._touch(now);
      return this._json(200, { version: this.rec.version, updatedAt: (doc && doc.updatedAt) || null, lastActiveDay });
    }
    if (route === 'GET /doc') {
      const lastActiveDay = await this._touch(now);
      return this._json(200, { version: this.rec.version, doc, lastActiveDay });
    }
    if (route === 'PUT /doc') return this._put(request, now);
    if (route === 'POST /seed') return this._seed(request);
    if (route === 'GET /prev') return this._prev(url);
    return this._json(404, { error: 'not_found' });
  }

  async _put(request, now) {
    let b;
    try { b = await request.json(); } catch (_) { return this._json(400, { error: 'invalid_json' }); }
    if (!b || typeof b.clean !== 'object' || !b.clean) return this._json(400, { error: 'invalid_body' });
    // ── 여기부터 응답 전 await 없이: 비교 → 새 판 → 메모리 반영 ──
    const cur = this.rec.doc;
    const have = (cur && cur.updatedAt) || null;
    if (b.ifMatch !== null && b.ifMatch !== undefined && !ifMatchOk(b.ifMatch, this.rec.version, have)) {
      return this._json(409, { error: 'conflict', version: this.rec.version, updatedAt: have, doc: cur });
    }
    const clean = { ...b.clean };
    // 그룹 칸이 없는 본문 = 그룹을 모르는 화면 → 저장본 그룹을 잇는다(이번 관심 안의 id 만)
    if (!b.hasGroups && cur && Array.isArray(cur.watchGroups)) clean.watchGroups = this.groupsFor(cur.watchGroups, clean.watch);
    // updatedAt 은 저장본보다 반드시 커야 옛 화면의 If-Match 가 구분된다(같은 밀리초 두 번 저장 대비)
    const t = Math.max(now, (Date.parse(have || '') || 0) + 1);
    const next = { v: 2, updatedAt: new Date(t).toISOString(), ...clean };
    if (new TextEncoder().encode(JSON.stringify(next)).length > this.maxBytes) {
      return this._json(413, { error: 'prefs_too_large', limit: this.maxBytes });
    }
    const changed = contentSig(next) !== contentSig(cur);
    const day = kstDay(now);
    const keepPrev = !!cur && changed && this.rec.prevDay !== day;   // 그날 첫 덮기만 — 여러 번 써도 그날 아침 판은 밀려나지 않는다
    const rec = { ...this.rec, version: this.rec.version + 1, doc: next, prevDay: keepPrev ? day : this.rec.prevDay };
    this.rec = rec;
    const lastActiveDay = this.seenDay;
    // ── 저장(한 번에) · 이전 판 정리 · 거울 ──
    const entries = { rec };
    if (keepPrev) entries['prev:' + day] = { version: rec.version - 1, doc: cur, savedAt: new Date(now).toISOString() };
    if (this.seenDay !== day) { this.seenDay = day; entries.seen = day; }
    // 거울 안전망을 먼저 건다 — 저장 뒤 KV 쓰기 전에 객체가 다시 뜨면(배포 · 축출) 거울이 다음 실제 변경까지 옛 판에 머문다.
    // alarm 은 KV 가 이미 같으면 아무것도 안 한다(바뀐 저장마다 alarm 1 · KV 읽기 1).
    if (changed) { try { await this.state.storage.setAlarm(now + PREFS_MIRROR_RETRY_MS); } catch (_) { /* 저장 뒤 _mirror 가 쓴다 */ } }
    await this.state.storage.put(entries);
    if (keepPrev) await this._prune(now);
    if (changed) await this._mirror();
    return this._json(200, { version: rec.version, doc: next, changed, lastActiveDay });
  }

  /** 빈 공간에만 문서를 넣는다(키 바꾸기 · 사람 표 이전이 옛 공간 문서를 옮길 때). */
  async _seed(request) {
    let b;
    try { b = await request.json(); } catch (_) { return this._json(400, { error: 'invalid_json' }); }
    const d = b && b.doc;
    if (this.rec.version !== 0 || !d || typeof d !== 'object' || Array.isArray(d)) return this._json(200, { seeded: false });
    this.rec = { ...this.rec, version: 1, doc: d };
    try { await this.state.storage.setAlarm(Date.now() + PREFS_MIRROR_RETRY_MS); } catch (_) { /* 아래 _mirror 가 쓴다 */ }
    await this.state.storage.put('rec', this.rec);
    await this._mirror();
    return this._json(200, { seeded: true });
  }

  async _wipe() {
    await this.state.storage.deleteAll();
    try { await this.state.storage.deleteAlarm(); } catch (_) { /* 걸린 것이 없음 */ }
    this.rec = null;
    this.seenDay = null;
    return this._json(200, { ok: true });
  }

  async _prev(url) {
    const day = url.searchParams.get('day');
    if (day !== null) {
      if (!DAY_RE.test(day)) return this._json(400, { error: 'bad_day' });
      const p = await this.state.storage.get('prev:' + day);
      return p ? this._json(200, { day, version: p.version, doc: p.doc }) : this._json(404, { error: 'not_found' });
    }
    const all = await this.state.storage.list({ prefix: 'prev:' });
    const items = [...all].map(([k, p]) => ({ day: k.slice(5), version: p.version, updatedAt: (p.doc && p.doc.updatedAt) || null }))
      .sort((a, b) => (a.day < b.day ? 1 : -1));
    return this._json(200, { items });
  }

  /** 30일 지난 이전 판을 지운다(이전 판을 남긴 날에만 — 하루 한 번). */
  async _prune(now) {
    const cut = kstDay(now - PREFS_PREV_DAYS * DAY_MS);
    const all = await this.state.storage.list({ prefix: 'prev:' });
    const old = [...all.keys()].filter(k => k.slice(5) < cut);
    if (old.length) await this.state.storage.delete(old);
  }

  /** KV 거울 쓰기 — 하나씩, 늘 마지막 판. 실패하면 5분 뒤 alarm(KV 와 견줘 다시 쓴다). */
  _mirror() {
    this.mirrorAgain = true;
    if (this.mirroring) return this.mirroring;
    this.mirroring = (async () => {
      try {
        while (this.mirrorAgain) {
          this.mirrorAgain = false;
          const rec = this.rec;
          if (!rec || !rec.doc) break;
          await this.env.ECON_PORTFOLIO.put(rec.kvKey, JSON.stringify(rec.doc));
        }
      } catch (_) {
        this.mirrorAgain = false;
        try { await this.state.storage.setAlarm(Date.now() + PREFS_MIRROR_RETRY_MS); } catch (_) { /* 다음 저장이 다시 쓴다 */ }
      } finally { this.mirroring = null; }
    })();
    return this.mirroring;
  }

  /** 거울 다시 쓰기 — KV 내용이 지금 문서와 다를 때만. */
  async alarm() {
    await this._ready;
    if (!this.rec || !this.rec.doc) return;
    try { await this._prune(Date.now()); } catch (_) { /* 다음 alarm · 저장 때 */ }
    let kv = null;
    try { kv = await this.env.ECON_PORTFOLIO.get(this.rec.kvKey, 'json'); } catch (_) { /* 못 읽으면 쓴다 */ }
    if (kv && contentSig(kv) === contentSig(this.rec.doc)) return;
    await this._mirror();
  }
}
