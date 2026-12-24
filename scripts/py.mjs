// npm 스크립트의 파이썬 실행기 — Windows 는 종전대로 python, 맥 · 리눅스는 python3(맥에는 python 이 없다).
// Windows 는 종전처럼 cmd 를 거친다(python.bat 같은 연결 파일도 그대로 찾게).
import { spawnSync } from 'node:child_process';

const args = process.argv.slice(2);
const opts = { stdio: 'inherit' };
// cmd 가 특수문자로 읽는 글자(& · ^ · 빈칸 …)와 끝 역슬래시는 npm 이 하던 그대로 감싼다
const quote = (a) => (/[\s"]/.test(a) || !a ? `"${a.replace(/(\\*)("|$)/g, (_, b, q) => b + b + (q && '\\"'))}"` : a).replace(/[ !%^&()<>|"]/g, '^$&');
const r = process.platform === 'win32'
  ? spawnSync(['python', ...args.map(quote)].join(' '), { ...opts, shell: true })
  : spawnSync('python3', args, opts);
if (r.error) console.error(r.error.message);
process.exit(r.status ?? 1);
