// 옛 주소(0101-commits.github.io)로 들어온 기기를 새 주소로 보낸다 — 새 화면과 legacy.html 이 머리에서 가장 먼저 부른다.
// 까닭: 옛 주소는 다른 앱(맛핀 등)과 브라우저 저장소를 함께 쓴다. 로그인 재료와 보유 자료를 그곳에 남기지 않는다(2026-12-23 보안 개편 결정 4).
//   ① 로그인 재료(앱키 해시, 보유 재료)는 들어오는 즉시 지운다.
//   ② 사람이 넣은 자료(보유, 관심, 알림 조건, 노트, 스터디 …)가 있으면 내려받을 기회를 먼저 준다. 로그인한 기기라도 묻는다 —
//      예비 앱키로 들어왔거나 아직 못 올린 수정이 있으면 서버에 없을 수 있고, 여기서는 그것을 확실히 가릴 수 없다.
//   ③ 없으면 ecom 항목만 지우고 바로 옮긴다. 같은 주소를 쓰는 다른 앱의 항목은 이름으로 가려 건드리지 않는다.
// 폰 알림 구독은 끊지 않는다 — 새 주소에서 다시 켜기 전에 알림이 조용히 끊기면 안 된다.
// 옛 화면(legacy.html, 2026-12-23 닫음)도 이 파일을 쓴다 — 옛 화면에만 있던 기록(노트, 스터디)을 내려받게 할 뿐, 아무것도 지우지 않는다.
// 시험: node tests/ui/moved.mjs
(function () {
  'use strict';
  var OLD = location.hostname === '0101-commits.github.io';
  var CLOSED = !OLD && /\/legacy\.html$/.test(location.pathname);
  if (!OLD && !CLOSED) return;
  var TO = 'https://ecom-terminal.pages.dev' + (location.pathname.replace(/^\/economic-site(?=\/|$)/, '') || '/') + location.search + location.hash;
  if (CLOSED) TO = './' + location.search;
  var OURS = /^(econ|portfolioV1|pf(Snapshots|Ledger|Indicators|HoldingsPass|SyncKey)|cfProxyBase$|realtimeBoost$|newsClientFetch$|newsFeed$)/;
  var SECRET = /^(econSyncHash|econHoldKey|econMe_|econLockOk|pfSyncKey|pfHoldingsPass)/;
  var stores = [];
  try { stores = [localStorage, sessionStorage]; } catch (e) { /* 막힌 저장소 = 지울 것도 없다 */ }
  var ls = stores[0];

  function keys(s, re) { var out = []; for (var i = 0; i < s.length; i++) { var k = s.key(i); if (re.test(k)) out.push(k); } return out; }
  function wipe(re) { stores.forEach(function (s) { keys(s, re).forEach(function (k) { s.removeItem(k); }); }); }
  // 못 읽는 값은 「있다」로 본다 — 지우기 전에 사람이 고르게
  function filled(k) {
    var raw = ls.getItem(k);
    if (!raw) return false;
    try {
      var v = JSON.parse(raw);
      if (!v || typeof v !== 'object') return false;
      return Array.isArray(v) ? v.length > 0 : Object.keys(v).some(function (n) { return Array.isArray(v[n]) && v[n].length > (n === 'groups' && v.items ? 1 : 0); });   // 보유의 기본 그룹 하나는 빈 것
    } catch (e) { return true; }
  }

  var mine = ls ? keys(ls, /^(portfolioV1|pfSnapshotsV1|pfLedgerV1|econ_watch_v1|econWatchGroups_v1|econPrefsV1|econ_scenarios_v1|econ_fav_v1|econ_notes|econ_study_v1)/).filter(filled) : [];
  if (CLOSED) mine = ls ? keys(ls, /^econ_(notes|study_v1)/).filter(function (k) { return !/^(|\[\]|\{\}|null)$/.test(ls.getItem(k) || ''); }) : [];
  if (OLD) wipe(SECRET);

  // 나머지 화면은 부르지 않는다
  window.stop();
  document.documentElement.innerHTML =
    '<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>ecom 주소가 바뀌었습니다</title><style>' +
    'body{margin:0;background:#fff;color:#191f28;font:16px/1.6 -apple-system,"Malgun Gothic",sans-serif}main{max-width:480px;margin:0 auto;padding:48px 20px}h1{font-size:22px;margin:0 0 8px}p{margin:0 0 16px;color:#4e5968}' +
    'button,a.b{display:block;box-sizing:border-box;width:100%;min-height:48px;margin:0 0 8px;padding:11px 16px;border:0;border-radius:10px;font:inherit;font-weight:600;text-align:center;text-decoration:none;cursor:pointer}' +
    '.p{background:#0b6b4f;color:#fff}.s{background:#f2f4f6;color:#333d4b}input{box-sizing:border-box;width:100%;min-height:48px;margin:0 0 8px;padding:0 14px;border:1px solid #d1d6db;border-radius:10px;font:inherit}li{margin:0 0 6px}[hidden]{display:none!important}' +
    '</style></head><body><main><h1 id="h">ecom 주소가 바뀌었습니다</h1><p id="m"></p><div id="keep" hidden>' +
    '<form id="f"><input id="pin" type="password" inputmode="numeric" autocomplete="off" aria-label="잠금 PIN" placeholder="잠금 PIN" hidden><button class="p" id="get">이 기기 자료 내려받기</button></form>' +
    '<p id="s" role="status"></p><ul id="files"></ul></div><a class="b s" id="go">새 주소로 이동</a>' +
    '<p id="icon">홈 화면 아이콘과 폰 알림은 새 주소에서 다시 만들어 주세요.</p></main></body>';
  var $ = function (id) { return document.getElementById(id); };
  $('go').href = TO;
  if (CLOSED) {
    document.title = $('h').textContent = '옛 화면은 닫았습니다';
    $('go').textContent = '새 화면으로 이동';
    $('icon').hidden = true;
  } else $('m').textContent = '새 주소 ecom-terminal.pages.dev에서 앱키로 다시 로그인해 주세요.';

  function study(fn) {   // 스터디 파일(영상, 문서)은 IndexedDB 에 따로 있다. 없는 저장소를 새로 만들지 않는다
    return new Promise(function (done) {
      try {
        var r = indexedDB.open('econStudyDB');
        r.onupgradeneeded = function () { r.transaction.abort(); };
        r.onerror = function (e) { e.preventDefault(); done(null); };
        r.onsuccess = function () {
          var db = r.result;
          if (!db.objectStoreNames.contains('files')) { db.close(); return done(null); }
          var q = fn(db.transaction('files').objectStore('files'));
          q.onsuccess = function () { db.close(); done(q.result); };
          q.onerror = function () { db.close(); done(null); };
        };
      } catch (e) { done(null); }
    });
  }
  function leave() {
    if (CLOSED && !location.search) { $('m').textContent = '이 기기에는 옛 화면에서 쓴 노트나 스터디가 없습니다.'; return; }
    if (CLOSED) return location.replace(TO);
    wipe(OURS);
    try { indexedDB.deleteDatabase('econStudyDB'); } catch (e) { /* 없음 */ }
    location.replace(TO);
  }
  function ask(files) {
    var pin = null, saved = false;
    try { pin = JSON.parse(ls.getItem('econLockPin_v2') || 'null'); } catch (e) { /* 깨진 PIN = 아래에서 막는다 */ pin = {}; }
    $('m').textContent = '이 기기에 ecom 자료가 남아 있습니다. 앱키로 로그인해 쓰던 자료는 새 주소에서 로그인하면 이어집니다. 이동하면 이 주소에 남은 자료를 지우니, 필요하면 먼저 내려받으세요.';
    if (CLOSED) $('m').textContent = '이 기기에 옛 화면에서 쓴 노트나 스터디가 남아 있습니다. 새 화면에서는 볼 수 없으니 필요하면 파일로 받아 두세요.';
    else $('go').textContent = '자료를 지우고 새 주소로 이동';
    $('keep').hidden = false;
    $('pin').hidden = !pin;
    if (OLD) $('go').addEventListener('click', function (e) {
      e.preventDefault();
      if (saved || $('go').dataset.sure) return leave();
      $('go').dataset.sure = '1';
      $('go').textContent = '내려받지 않고 지우기. 한 번 더 누르면 이동합니다';
    });
    $('f').addEventListener('submit', async function (e) {
      e.preventDefault();
      if (pin && !(await pinOk(pin, $('pin').value))) return;
      var data = {};
      keys(ls, OURS).forEach(function (k) { if (!/^(econLock|cfProxyBase$)/.test(k) && !SECRET.test(k)) data[k] = ls.getItem(k); });
      var f = new File([JSON.stringify({ schema: 'econ-terminal-backup', version: 1, exportedAt: new Date().toISOString(), origin: location.origin, data: data }, null, 2)], 'econ-terminal-backup.json', { type: 'application/json' });
      // 아이폰 홈 화면 앱은 내려받기가 안 될 수 있어 공유 창(파일에 저장)으로 준다
      if (navigator.standalone && navigator.canShare && navigator.canShare({ files: [f] })) {
        try { await navigator.share({ files: [f] }); } catch (err) { $('s').textContent = '저장하지 않았습니다. 다시 눌러 주세요.'; return; }
      } else link(f, f.name).click();
      saved = true;
      $('s').textContent = '파일이 받아졌는지 확인한 뒤 이동하세요. 보유와 하루 평가 기록은 새 화면의 설정 「내 데이터」에서 다시 넣을 수 있습니다. 남에게 보내지 마세요.';
      if (files) {
        $('s').textContent += ' 스터디 파일 ' + files + '개는 아래에서 하나씩 받아 따로 보관하세요. 새 주소에 다시 넣을 수는 없습니다.';
        $('files').textContent = '';
        ((await study(function (s) { return s.getAll(); })) || []).forEach(function (f) {
          var li = document.createElement('li'), a = link(f.blob || new Blob([]), f.name || '스터디 파일');
          a.textContent = f.name || '스터디 파일';
          li.appendChild(a); $('files').appendChild(li);
        });
      }
    });
  }
  function link(blob, name) { var a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; return a; }

  // 잠금 PIN — app/src/lib/pin.ts 와 같은 저장 형식과 실패 대기(5번째부터 30초, 10번째부터 5분)
  async function pinOk(p, typed) {
    var fail = { n: 0, until: 0 };
    try { fail = JSON.parse(ls.getItem('econLockFail_v1')) || fail; } catch (e) { /* 처음 */ }
    if (fail.until > Date.now()) { $('s').textContent = 'PIN을 여러 번 틀렸습니다. ' + Math.ceil((fail.until - Date.now()) / 1000) + '초 뒤에 다시 입력하세요.'; return false; }
    var n = (fail.n || 0) + 1;
    ls.setItem('econLockFail_v1', JSON.stringify({ n: n, until: n >= 10 ? Date.now() + 300000 : n >= 5 ? Date.now() + 30000 : 0 }));
    var hex = '';
    try {
      var key = await crypto.subtle.importKey('raw', new TextEncoder().encode(typed), 'PBKDF2', false, ['deriveBits']);
      var bits = await crypto.subtle.deriveBits({ name: 'PBKDF2', salt: new Uint8Array(p.salt.match(/../g).map(function (h) { return parseInt(h, 16); })), iterations: p.iter, hash: 'SHA-256' }, key, 256);
      hex = Array.from(new Uint8Array(bits), function (b) { return b.toString(16).padStart(2, '0'); }).join('');
    } catch (e) { /* 못 견주면 틀린 것으로 */ }
    if (hex && hex === p.hash) { ls.removeItem('econLockFail_v1'); return true; }
    $('s').textContent = 'PIN이 맞지 않습니다. 다시 입력하세요.';
    return false;
  }

  study(function (s) { return s.count(); }).then(function (n) { if (mine.length || n) ask(n || 0); else leave(); });
})();
