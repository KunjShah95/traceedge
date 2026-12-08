# TraceEdge deployable stack (v0.2 scale hardening)

Docker Desktop start hone par:

```powershell
cd deploy
docker compose up -d
docker compose ps
```

| Service | Port | Purpose |
|---|---|---|
| otel-collector | 4317/4318 | OTLP ingest, redaction, tail sampling |
| redpanda | 9092 | durable Kafka-compatible event log |
| clickhouse | 8123 (HTTP), 9000 (native) | hot traces/spans |
| postgres | 55432 | contracts, evaluations, regressions, certificates + RLS |
| seaweedfs | 8333 (S3 API), 9333 (master UI) | S3-compatible local evidence store |

Verify from the project venv:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_scale_integration.py -v
```

Integration tests skip automatically when a service is not reachable; with the stack up they run a real ClickHouse round-trip and an S3 evidence round-trip.

## Evidence storage

Local stack uses SeaweedFS (S3 API on 8333) or the built-in `LocalEvidenceStore`:

```text
traceedge/{tenant}/evidence/{sha256[:2]}/{sha256}.bin
```

Keys are content-addressed and immutable by convention. **WORM/object-lock** requires production object storage (S3 with Object Lock, or MinIO with `--with-lock`); configure a retention period (e.g. 7 years) and legal-hold flags there. The local stack does not emulate object lock.

## SDK paths into this stack

- **OTel-native agents:** `otel_export.build_provider()` → OTLP to the collector → Redpanda + ClickHouse.
- **Structured AgentEvents:** `ClickHouseStorage` writes directly to the `events` table.
- **Evidence blobs:** `S3EvidenceStore` (needs `boto3`, `S3_ENDPOINT_URL=http://localhost:8333`).
- **Metadata:** `deploy/postgres/init.sql` with row-level security keyed on `traceedge.tenant_id`.

Optional dependencies:

```powershell
uv pip install --python ".venv\Scripts\python.exe" -e ".[scale]"
```
