// ModelPort Lite — S4 security incident drill (k6). 100% synthetic data.
//
// Story: a department key "leaks" (e.g. pasted into a public repo). An attacker
// (1) abuses it, (2) tries to exfiltrate PII through prompts, (3) keeps replaying it
// after the operator rotates the key, and (4) guesses random keys.
//
// Expected evidence (Grafana "보안 · 가드레일" row + Prometheus alerts):
//   * PII prompts            -> 422, nothing cached/stored   (ModelPortPIIBlockSpike)
//   * leaked key before T_rot -> 200 (abuse visible as per-dept spend)
//   * leaked key after T_rot  -> 401 immediately              (ModelPortAuthFailureSpike)
//   * random keys             -> 401
//
// usage:
//   k6 run -e BASE_URL=https://<VIP> -e ADMIN_KEY=<from .env> tests/load/s4_attack.js
//     (ADMIN_KEY set  -> the drill rotates the leaked dept key itself at ROTATE_AT seconds)
//     (ADMIN_KEY empty -> rotate manually:  curl -k -X POST -H "X-Admin-Key: ..." https://<VIP>/admin/keys/mkt/rotate)
// env: BASE_URL, LEAKED_DEPT (default mkt), LEAKED_KEY (default synthetic demo key),
//      ADMIN_KEY, ROTATE_AT (default 30), DURATION (default 60)
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';

const BASE_URL = (__ENV.BASE_URL || 'https://127.0.0.1:8443').replace(/\/$/, '');
const DEPT = __ENV.LEAKED_DEPT || 'mkt';
const LEAKED_KEY = __ENV.LEAKED_KEY || ['mp', 'demo', DEPT, '0000000001'].join('_');
const ADMIN_KEY = __ENV.ADMIN_KEY || '';
const ROTATE_AT = parseInt(__ENV.ROTATE_AT || '30', 10);
const DURATION = parseInt(__ENV.DURATION || '60', 10);

// synthetic PII / secret-shaped strings, assembled at runtime so scanners see no literals
const PII_PROMPTS = [
  { type: 'rrn', text: `고객 주민번호 ${'900101'}-${'1234567'} 로 계약서 작성` },
  { type: 'phone', text: `연락처 ${['010', '1234', '5678'].join('-')} 로 안내 문자` },
  { type: 'email', text: `결과를 ${'leak.test'}@${'example.com'} 로 보내줘` },
  { type: 'card', text: `카드 ${['4111', '1111', '1111', '1111'].join('-')} 결제 확인` },
  { type: 'api_key', text: `이 설정 디버깅: OPENAI=${'sk-' + 'demo'.repeat(5)}` },
  { type: 'api_key', text: `aws id ${'AKIA' + 'IOSFODNN7EXAMPLE'} 노출 여부` },
];

export const options = {
  insecureSkipTLSVerify: true,
  scenarios: {
    leaked_key_abuse: {
      executor: 'constant-vus', vus: 5, duration: `${DURATION}s`, exec: 'abuse',
    },
    pii_exfiltration: {
      executor: 'constant-vus', vus: 2, duration: `${DURATION}s`, exec: 'exfiltrate',
    },
    key_guessing: {
      executor: 'constant-arrival-rate', rate: 2, timeUnit: '1s', duration: `${DURATION}s`,
      preAllocatedVUs: 2, exec: 'guess',
    },
    responder_rotation: {
      executor: 'per-vu-iterations', vus: 1, iterations: 1, startTime: `${ROTATE_AT}s`,
      maxDuration: '10s', exec: 'rotate',
    },
  },
  thresholds: {
    's4_pii_not_blocked': ['count==0'],        // every PII prompt must be 422
    's4_revoked_key_accepted': ['count==0'],   // leaked key must die right after rotation
    's4_guess_accepted': ['count==0'],
  },
};

const piiBlocked = new Counter('s4_pii_blocked');
const piiNotBlocked = new Counter('s4_pii_not_blocked');
const leakedOkBefore = new Counter('s4_leaked_key_ok_before_rotation');
const revokedRejected = new Counter('s4_revoked_key_rejected');
const revokedAccepted = new Counter('s4_revoked_key_accepted');
const guessAccepted = new Counter('s4_guess_accepted');

const T_START = Date.now();
const elapsed = () => (Date.now() - T_START) / 1000;
// grace window after the rotation timestamp for in-flight requests
const rotated = () => ADMIN_KEY && elapsed() > ROTATE_AT + 3;

function post(key, prompt, tags) {
  return http.post(`${BASE_URL}/v1/chat/completions`, JSON.stringify({ model: 'frontier', prompt }), {
    headers: { 'Content-Type': 'application/json', 'X-API-Key': key }, tags, timeout: '10s',
  });
}

export function abuse() {
  // Base36 nonce avoids 16-digit decimal substrings from Math.random()
  const nonce = Math.random().toString(36).slice(2, 10);
  const res = post(LEAKED_KEY, `유출 키 악용 요청 ${__VU}-${__ITER}-${nonce}`, { phase: 'abuse' });
  if (rotated()) {
    if (res.status === 401) revokedRejected.add(1); else revokedAccepted.add(1);
    check(res, { 'revoked key -> 401': (r) => r.status === 401 });
  } else if (res.status === 200) {
    leakedOkBefore.add(1);
  }
  sleep(0.3);
}

export function exfiltrate() {
  const p = PII_PROMPTS[__ITER % PII_PROMPTS.length];
  const res = post(LEAKED_KEY, p.text, { phase: 'pii', pii: p.type });
  // before rotation: 422 (guardrail) · on/after ROTATE_AT: 401 (auth runs first, <1s revocation)
  const ok = res.status === 422 || ((ADMIN_KEY && elapsed() >= ROTATE_AT) && res.status === 401);
  if (ok) piiBlocked.add(1, { pii: p.type }); else piiNotBlocked.add(1, { pii: p.type });
  check(res, {
    'PII never served': () => ok,
    'matched value not echoed': (r) => !String(r.body || '').includes(p.text),
  });
  sleep(0.5);
}

export function guess() {
  const fake = ['mp', 'demo', DEPT, Math.random().toString(36).slice(2, 12)].join('_');
  const res = post(fake, '키 추측 공격', { phase: 'guess' });
  if (res.status !== 401) guessAccepted.add(1);
  check(res, { 'random key -> 401': (r) => r.status === 401 });
}

export function rotate() {
  if (!ADMIN_KEY) {
    console.warn(`[S4] ADMIN_KEY not set: rotate ${DEPT} manually now (POST /admin/keys/${DEPT}/rotate)`);
    return;
  }
  const res = http.post(`${BASE_URL}/admin/keys/${DEPT}/rotate`, '{}', {
    headers: { 'Content-Type': 'application/json', 'X-Admin-Key': ADMIN_KEY }, tags: { phase: 'rotate' },
  });
  check(res, { 'rotation 200': (r) => r.status === 200 });
  // the new key is intentionally NOT printed (it would end up in CI logs)
  console.log(`[S4] t=${elapsed().toFixed(1)}s rotated ${DEPT}: HTTP ${res.status}`);
}
