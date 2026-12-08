CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS tenants (
    tenant_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS contracts (
    contract_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    name TEXT NOT NULL,
    version INTEGER NOT NULL,
    definition_sha256 TEXT NOT NULL,
    predicate TEXT NOT NULL,
    probe_budget_ms INTEGER NOT NULL DEFAULT 50,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, name, version)
);

CREATE TABLE IF NOT EXISTS evaluations (
    evaluation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    trace_id TEXT NOT NULL,
    contract_id UUID REFERENCES contracts(contract_id),
    evaluator_version TEXT NOT NULL,
    model_version TEXT NOT NULL,
    claimed_success BOOLEAN NOT NULL,
    actual_success BOOLEAN NOT NULL,
    false_success BOOLEAN NOT NULL,
    classification TEXT NOT NULL,
    confidence REAL NOT NULL,
    evidence_hashes TEXT[] NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS regressions (
    case_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    source_trace_id TEXT NOT NULL,
    contract_version INTEGER NOT NULL,
    cassette_hash TEXT NOT NULL,
    expected_classification TEXT NOT NULL,
    generated_test TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS certificates (
    certificate_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    agent_version TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('pass', 'fail')),
    metrics_json JSONB NOT NULL,
    evidence_hashes TEXT[] NOT NULL DEFAULT '{}',
    signature TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS assurance_runs (
    run_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id TEXT NOT NULL REFERENCES tenants(tenant_id),
    certificate_id UUID NOT NULL REFERENCES certificates(certificate_id),
    case_id UUID NOT NULL REFERENCES regressions(case_id),
    passed BOOLEAN NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE contracts ENABLE ROW LEVEL SECURITY;
ALTER TABLE evaluations ENABLE ROW LEVEL SECURITY;
ALTER TABLE regressions ENABLE ROW LEVEL SECURITY;
ALTER TABLE certificates ENABLE ROW LEVEL SECURITY;
ALTER TABLE assurance_runs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_isolation_contracts ON contracts;
CREATE POLICY tenant_isolation_contracts ON contracts
    USING (tenant_id = current_setting('traceedge.tenant_id', true));

DROP POLICY IF EXISTS tenant_isolation_evaluations ON evaluations;
CREATE POLICY tenant_isolation_evaluations ON evaluations
    USING (tenant_id = current_setting('traceedge.tenant_id', true));

DROP POLICY IF EXISTS tenant_isolation_regressions ON regressions;
CREATE POLICY tenant_isolation_regressions ON regressions
    USING (tenant_id = current_setting('traceedge.tenant_id', true));

DROP POLICY IF EXISTS tenant_isolation_certificates ON certificates;
CREATE POLICY tenant_isolation_certificates ON certificates
    USING (tenant_id = current_setting('traceedge.tenant_id', true));

DROP POLICY IF EXISTS tenant_isolation_assurance_runs ON assurance_runs;
CREATE POLICY tenant_isolation_assurance_runs ON assurance_runs
    USING (tenant_id = current_setting('traceedge.tenant_id', true));

CREATE INDEX IF NOT EXISTS idx_eval_false ON evaluations (tenant_id, false_success, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_cert_version ON certificates (tenant_id, agent_version, created_at DESC);

-- Non-superuser application role: row-level security applies to it.
-- (The bootstrap user is a superuser and would bypass RLS.)
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'traceedge_app') THEN
        CREATE ROLE traceedge_app LOGIN PASSWORD 'traceedge_app';
    END IF;
END
$$;

-- Idempotent: also fixes a role created earlier without a password.
ALTER ROLE traceedge_app PASSWORD 'traceedge_app';
GRANT USAGE ON SCHEMA public TO traceedge_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO traceedge_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO traceedge_app;
