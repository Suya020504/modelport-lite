// ModelPort Lite — W13 staged load test (k6): 10 -> 30 -> 60 VU
//
// Traffic mix: REPEAT_RATIO (default 0.35) of requests reuse a fixed prompt pool
// (exact-match cache candidates); the rest are unique prompts (always MISS).
//
// Cache OFF vs ON comparison (same traffic, compare p95 / cost / RPS):
//   1) gateway CACHE_ENABLED=false  -> k6 run ... (header X-ModelPort-Cache: OFF)
//   2) gateway CACHE_ENABLED=true   -> k6 run ...
//   (or keep cache on and compare REPEAT_RATIO=0 vs REPEAT_RATIO=0.35)
//
// usage:
//   k6 run -e BASE_URL=https://<VIP> tests/load/k6_load.js
//   k6 run -e BASE_URL=https://127.0.0.1:8443 -e MODE=short -e SUMMARY_PATH=/tmp/k6.json tests/load/k6_load.js
// env:
//   BASE_URL      gateway entry (nginx VIP, https; self-signed cert accepted)
//   API_KEYS      "mkt=<key>,dev=<key>"   (default: synthetic demo keys mp_demo_<dept>_0000000001)
//   DEPTS         departments to spread load over (default mkt,dev,fin — hr has a tiny demo budget)
//   MODEL         frontier | sllm (default frontier)
//   REPEAT_RATIO  0..1 (default 0.35)
//   MODE          full (10->30->60 VU closed, ~1m50s) | short (30->60 VU) | open (15->35->55 req/s Open-Model arrival rate)
//   SUMMARY_PATH  optional JSON summary output file
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter, Rate, Trend } from 'k6/metrics';

const BASE_URL = (__ENV.BASE_URL || 'https://127.0.0.1:8443').replace(/\/$/, '');
const MODE = __ENV.MODE || 'full';
const MODEL = __ENV.MODEL || 'frontier';
const REPEAT_RATIO = parseFloat(__ENV.REPEAT_RATIO || '0.35');
const DEPTS = (__ENV.DEPTS || 'mkt,dev,fin').split(',').map((d) => d.trim()).filter(Boolean);

// synthetic demo keys are assembled at runtime (dummy values documented in app/gateway/README.md)
const demoKey = (dept) => ['mp', 'demo', dept, '0000000001'].join('_');
const KEYS = {};
DEPTS.forEach((d) => { KEYS[d] = demoKey(d); });
(__ENV.API_KEYS || '').split(',').filter((p) => p.includes('=')).forEach((p) => {
  const i = p.indexOf('=');
  KEYS[p.slice(0, i).trim()] = p.slice(i + 1).trim();
});

const PROMPT_POOL = [
  '분기 매출 보고서 요약 템플릿을 작성해줘',
  '신규 입사자 온보딩 체크리스트 10개',
  '고객 문의 응대 이메일 초안 (배송 지연)',
  '사내 보안 교육 퀴즈 5문항',
  '마케팅 캠페인 KPI 정의 예시',
  '주간 회의록 정리 양식',
  'Python 로그 파싱 코드 리뷰 포인트',
  '클라우드 비용 절감 아이디어 7가지',
  '장애 보고서(포스트모템) 목차',
  'SQL 인덱스 튜닝 체크리스트',
  '제품 릴리스 노트 초안',
  '채용 공고 문구 다듬기',
  '데이터 시각화 대시보드 구성안',
  'API 문서 작성 가이드',
  '연간 교육 계획 표',
  '협력사 계약 검토 체크포인트',
  'FAQ 10개 생성 (사내 메신저)',
  '프로젝트 일정 리스크 목록',
  '고객 만족도 설문 문항',
  '기술 부채 정리 우선순위 기준',
];

const STAGES = {
  full: [
    { duration: '10s', target: 10 }, { duration: '20s', target: 10 },
    { duration: '10s', target: 30 }, { duration: '20s', target: 30 },
    { duration: '10s', target: 60 }, { duration: '30s', target: 60 },
    { duration: '10s', target: 0 },
  ],
  short: [
    { duration: '10s', target: 30 }, { duration: '20s', target: 30 },
    { duration: '10s', target: 60 }, { duration: '25s', target: 60 },
    { duration: '10s', target: 0 },
  ],
  cpu_bench: [
    { duration: '5s', target: 60 },
    { duration: '25s', target: 60 },
    { duration: '5s', target: 0 },
  ],
  s1_drill: [
    { duration: '5s', target: 20 },
    { duration: '45s', target: 20 },
    { duration: '5s', target: 0 },
  ],
};

export const options = MODE === 'open'
  ? {
      // W13 Open-Model (ramping-arrival-rate): eliminates Coordinated Omission to measure true saturation knee point
      scenarios: {
        open_arrival: {
          executor: 'ramping-arrival-rate',
          startRate: 15,
          timeUnit: '1s',
          preAllocatedVUs: 30,
          maxVUs: 120,
          stages: [
            { duration: '20s', target: 15 },
            { duration: '30s', target: 35 },
            { duration: '30s', target: 55 },
            { duration: '15s', target: 0 },
          ],
        },
      },
      insecureSkipTLSVerify: true,
      thresholds: {
        'http_req_duration{expected_response:true}': ['p(95)<500'],
        http_req_failed: ['rate<0.005'],
        checks: ['rate>0.99'],
      },
      summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
    }
  : {
      stages: STAGES[MODE] || STAGES.full,
      insecureSkipTLSVerify: true, // self-signed lab certificate (W07)
      thresholds: {
        'http_req_duration{expected_response:true}': ['p(95)<500'], // SLO p95 < 0.5s
        http_req_failed: ['rate<0.005'],                           // SLO 99.5%
        checks: ['rate>0.99'],
      },
      summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
    };

http.setResponseCallback(http.expectedStatuses(200));

const cacheHit = new Rate('modelport_cache_hit_rate');
const fallback = new Counter('modelport_fallback');
const mockCost = new Trend('modelport_mock_cost_usd');
const status429 = new Counter('modelport_status_429');
const status5xx = new Counter('modelport_status_5xx');

export default function () {
  const dept = DEPTS[(__VU + __ITER) % DEPTS.length];
  const repeated = Math.random() < REPEAT_RATIO;
  const prompt = repeated
    ? PROMPT_POOL[Math.floor(Math.random() * PROMPT_POOL.length)]
    : `부하 테스트 고유 요청 vu=${__VU} iter=${__ITER} r=${Math.random().toString(36).slice(2, 10)}`;

  const res = http.post(`${BASE_URL}/v1/chat/completions`, JSON.stringify({ model: MODEL, prompt }), {
    headers: { 'Content-Type': 'application/json', 'X-API-Key': KEYS[dept] },
    tags: { dept, kind: repeated ? 'repeat' : 'unique' },
    timeout: '15s',
  });

  check(res, {
    'status 200': (r) => r.status === 200,
    'has cache header': (r) => !!r.headers['X-Modelport-Cache'],
  });
  const cache = res.headers['X-Modelport-Cache'] || '';
  cacheHit.add(cache === 'HIT', { dept });
  if (res.headers['X-Modelport-Fallback'] === 'true') fallback.add(1, { dept });
  const cost = parseFloat(res.headers['X-Modelport-Cost-Usd'] || '0');
  if (!Number.isNaN(cost)) mockCost.add(cost, { dept });
  if (res.status === 429) status429.add(1, { dept });
  if (res.status >= 500) status5xx.add(1, { dept });

  if (MODE !== 'open' && MODE !== 'cpu_bench') {
    sleep(0.5 + Math.random() * 0.5);
  }
}

function fmt(v, digits = 2) { return (v === undefined || v === null) ? '-' : Number(v).toFixed(digits); }

export function handleSummary(data) {
  const m = data.metrics;
  const dur = m.http_req_duration ? m.http_req_duration.values : {};
  const reqs = m.http_reqs ? m.http_reqs.values : {};
  const lines = [
    '',
    '=== ModelPort Lite k6 summary ===',
    `target            : ${BASE_URL}  mode=${MODE}  model=${MODEL}  repeat_ratio=${REPEAT_RATIO}`,
    `requests          : ${fmt(reqs.count, 0)}  (${fmt(reqs.rate)} req/s)`,
    `dropped iters     : ${fmt(m.dropped_iterations ? m.dropped_iterations.values.count : 0, 0)}`,
    `latency ms        : avg ${fmt(dur.avg)}  p90 ${fmt(dur['p(90)'])}  p95 ${fmt(dur['p(95)'])}  p99 ${fmt(dur['p(99)'])}  max ${fmt(dur.max)}`,
    `failed (non-200)  : ${fmt(m.http_req_failed ? m.http_req_failed.values.rate * 100 : 0)} %`,
    `cache hit rate    : ${fmt(m.modelport_cache_hit_rate ? m.modelport_cache_hit_rate.values.rate * 100 : 0)} %`,
    `fallbacks         : ${fmt(m.modelport_fallback ? m.modelport_fallback.values.count : 0, 0)}`,
    `429 / 5xx         : ${fmt(m.modelport_status_429 ? m.modelport_status_429.values.count : 0, 0)} / ${fmt(m.modelport_status_5xx ? m.modelport_status_5xx.values.count : 0, 0)}`,
    `mock cost/request : avg $${fmt(m.modelport_mock_cost_usd ? m.modelport_mock_cost_usd.values.avg : 0, 6)}`,
    `thresholds        : ${Object.entries(data.metrics).filter(([, v]) => v.thresholds).map(([k, v]) => `${k}=${Object.values(v.thresholds).every((t) => t.ok) ? 'PASS' : 'FAIL'}`).join('  ')}`,
    '',
  ];
  const out = { stdout: lines.join('\n') };
  if (__ENV.SUMMARY_PATH) out[__ENV.SUMMARY_PATH] = JSON.stringify(data, null, 2);
  return out;
}
