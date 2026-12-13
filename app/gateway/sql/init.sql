-- ModelPort Lite — PostgreSQL 16 schema + SYNTHETIC seed data
-- Mounted as /docker-entrypoint-initdb.d/01-init.sql (runs once on an empty volume).
--
-- !! Every department, budget and API key below is SYNTHETIC demo data. !!
-- Plaintext demo keys are dummy strings (mp_demo_<dept>_0000000001); only their
-- SHA-256 hashes are stored. Rotate them via POST /admin/keys/{dept_id}/rotate
-- after deploying. audit_logs has NO prompt column: raw prompts are never stored.

BEGIN;

CREATE TABLE IF NOT EXISTS departments (
    dept_id            VARCHAR(16)   PRIMARY KEY,
    display_name       TEXT          NOT NULL,
    monthly_budget_usd NUMERIC(18,9) NOT NULL CHECK (monthly_budget_usd >= 0),
    spent_usd          NUMERIC(18,9) NOT NULL DEFAULT 0 CHECK (spent_usd >= 0),
    reserved_usd       NUMERIC(18,9) NOT NULL DEFAULT 0 CHECK (reserved_usd >= 0),
    is_active          BOOLEAN       NOT NULL DEFAULT TRUE,
    budget_month       CHAR(7)       NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM'),
    updated_at         TIMESTAMPTZ   NOT NULL DEFAULT now(),
    -- Defence in depth: even a buggy client can never commit an overspend.
    CONSTRAINT budget_never_overspent CHECK (spent_usd + reserved_usd <= monthly_budget_usd)
);

CREATE TABLE IF NOT EXISTS api_keys (
    id          BIGSERIAL    PRIMARY KEY,
    dept_id     VARCHAR(16)  NOT NULL REFERENCES departments(dept_id),
    key_hash    CHAR(64)     NOT NULL UNIQUE,          -- SHA-256 hex of the key, never the key
    key_prefix  VARCHAR(24)  NOT NULL,                 -- non-secret display prefix
    is_active   BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ,                           -- optional grace-window expiry for zero-downtime rotation
    revoked_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS api_keys_active_hash_idx ON api_keys (key_hash) WHERE is_active;

-- Tracks every in-flight budget reservation so crash-orphaned holds can be reaped on TTL expiry.
CREATE TABLE IF NOT EXISTS budget_reservations (
    request_id  VARCHAR(64)   PRIMARY KEY,
    dept_id     VARCHAR(16)   NOT NULL REFERENCES departments(dept_id),
    amount_usd  NUMERIC(18,9) NOT NULL CHECK (amount_usd >= 0),
    created_at  TIMESTAMPTZ   NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ   NOT NULL
);
CREATE INDEX IF NOT EXISTS budget_reservations_expiry_idx ON budget_reservations (expires_at);

-- Per-department Idempotency-Key deduplication (atomic claim + payload hash guard).
CREATE TABLE IF NOT EXISTS idempotency_records (
    dept_id       VARCHAR(16)  NOT NULL REFERENCES departments(dept_id),
    idem_key      VARCHAR(128) NOT NULL,
    body_sha256   CHAR(64)     NOT NULL DEFAULT '',
    status        VARCHAR(16)  NOT NULL DEFAULT 'completed' CHECK (status IN ('in_progress', 'completed')),
    status_code   SMALLINT     NOT NULL,
    response_json TEXT         NOT NULL,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    expires_at    TIMESTAMPTZ  NOT NULL,
    PRIMARY KEY (dept_id, idem_key)
);
CREATE INDEX IF NOT EXISTS idempotency_records_expiry_idx ON idempotency_records (expires_at);

CREATE TABLE IF NOT EXISTS audit_logs (
    id                BIGSERIAL     PRIMARY KEY,
    ts                TIMESTAMPTZ   NOT NULL DEFAULT now(),
    request_id        VARCHAR(64)   NOT NULL,
    dept_id           VARCHAR(16)   NOT NULL REFERENCES departments(dept_id),
    event_type        VARCHAR(24)   NOT NULL CHECK (event_type IN
                        ('completion', 'cache_hit', 'pii_blocked', 'budget_blocked',
                         'upstream_failed', 'key_rotated', 'reservation_reaped')),
    model_requested   VARCHAR(16),
    model_used        VARCHAR(16),
    cache_hit         BOOLEAN       NOT NULL DEFAULT FALSE,
    fallback          BOOLEAN       NOT NULL DEFAULT FALSE,
    pii_type          VARCHAR(64),                      -- e.g. 'rrn,phone' — type only, never the value
    prompt_tokens     INTEGER       NOT NULL DEFAULT 0,
    completion_tokens INTEGER       NOT NULL DEFAULT 0,
    reserved_cost_usd NUMERIC(18,9) NOT NULL DEFAULT 0,
    mock_cost_usd     NUMERIC(18,9) NOT NULL DEFAULT 0,
    saved_usd         NUMERIC(18,9) NOT NULL DEFAULT 0,
    status_code       SMALLINT      NOT NULL,
    latency_ms        INTEGER       NOT NULL DEFAULT 0,
    node              VARCHAR(64)
);
-- Also suitable for an existing PostgreSQL database under the migration role.
-- Existing records retain their original values and a "legacy" provenance.
ALTER TABLE audit_logs
    ADD COLUMN IF NOT EXISTS usage_source VARCHAR(20) NOT NULL DEFAULT 'legacy',
    ADD COLUMN IF NOT EXISTS price_source VARCHAR(24) NOT NULL DEFAULT 'legacy',
    ADD COLUMN IF NOT EXISTS estimated_charge_usd NUMERIC(18,9),
    ADD COLUMN IF NOT EXISTS cached_input_tokens INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS cache_created_tokens INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS audit_logs_dept_ts_idx ON audit_logs (dept_id, ts DESC);
CREATE INDEX IF NOT EXISTS audit_logs_event_idx ON audit_logs (event_type, ts DESC);

COMMENT ON TABLE audit_logs IS
    'Append-only audit trail. Contains NO raw prompt / completion text by design (PII policy).';

-- ---------------------------------------------------------------------------
-- SYNTHETIC seed: 4 departments (hr has a deliberately tiny budget for the 429 demo)
-- ---------------------------------------------------------------------------
INSERT INTO departments (dept_id, display_name, monthly_budget_usd) VALUES
    ('mkt', 'Marketing (synthetic)',               50.00),
    ('dev', 'R&D (synthetic)',                    100.00),
    ('fin', 'Finance (synthetic)',                 30.00),
    ('hr',  'HR (synthetic, tight demo budget)',    0.01)
ON CONFLICT (dept_id) DO NOTHING;

-- SYNTHETIC demo keys — dummy values, NOT real credentials. Hash computed in-DB.
INSERT INTO api_keys (dept_id, key_hash, key_prefix) VALUES
    ('mkt', encode(sha256(convert_to('mp_demo_mkt_0000000001', 'UTF8')), 'hex'), 'mp_demo_mkt_'),
    ('dev', encode(sha256(convert_to('mp_demo_dev_0000000001', 'UTF8')), 'hex'), 'mp_demo_dev_'),
    ('fin', encode(sha256(convert_to('mp_demo_fin_0000000001', 'UTF8')), 'hex'), 'mp_demo_fin_'),
    ('hr',  encode(sha256(convert_to('mp_demo_hr_0000000001',  'UTF8')), 'hex'), 'mp_demo_hr_')
ON CONFLICT (key_hash) DO NOTHING;

COMMIT;
