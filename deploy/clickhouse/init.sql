CREATE DATABASE IF NOT EXISTS traceedge;

CREATE TABLE IF NOT EXISTS traceedge.events (
    event_id String,
    trace_id String,
    span_id String,
    parent_span_id Nullable(String),
    event_type LowCardinality(String),
    timestamp DateTime64(6, 'UTC'),
    ingested_at DateTime64(6, 'UTC'),
    status LowCardinality(String),
    duration_ms Nullable(Float64),
    payload String,
    content_hash String,
    schema_version UInt8,
    tenant_id LowCardinality(String)
) ENGINE = MergeTree
PARTITION BY (tenant_id, toDate(timestamp))
ORDER BY (trace_id, timestamp, event_id)
TTL toDateTime(timestamp) + INTERVAL 30 DAY;

CREATE TABLE IF NOT EXISTS traceedge.evaluations (
    evaluation_id String,
    trace_id String,
    contract_version UInt32,
    evaluator_version LowCardinality(String),
    model_version LowCardinality(String),
    claimed_success UInt8,
    actual_success UInt8,
    false_success UInt8,
    classification LowCardinality(String),
    confidence Float32,
    evidence_hashes Array(String),
    created_at DateTime64(6, 'UTC'),
    tenant_id LowCardinality(String)
) ENGINE = MergeTree
PARTITION BY (tenant_id, toDate(created_at))
ORDER BY (trace_id, created_at)
TTL toDateTime(created_at) + INTERVAL 365 DAY;

CREATE TABLE IF NOT EXISTS traceedge.regressions (
    case_id String,
    source_trace_id String,
    contract_version UInt32,
    cassette_hash String,
    expected_classification LowCardinality(String),
    generated_test String,
    created_at DateTime64(6, 'UTC'),
    tenant_id LowCardinality(String)
) ENGINE = MergeTree
ORDER BY (tenant_id, created_at);

CREATE TABLE IF NOT EXISTS traceedge.certificates (
    certificate_id String,
    agent_version String,
    verdict LowCardinality(String),
    metrics_json String,
    evidence_hashes String,
    signature String,
    created_at DateTime64(6, 'UTC'),
    tenant_id LowCardinality(String)
) ENGINE = MergeTree
ORDER BY (tenant_id, agent_version, created_at);
