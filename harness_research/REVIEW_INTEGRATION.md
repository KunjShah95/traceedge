# Review integration record (fix wave F1–F6)

Reviews: REVIEW_correctness.md (5 BLOCKER, 12 MAJOR), REVIEW_tests.md,
REVIEW_design.md (H1–H8). Fixes landed in six disjoint workstreams;
integrator verified each suite and reran guard benchmarks end-to-end.

| Finding | Fix | Status |
|---|---|---|
| B1/H1 replay v3 != shipped v3 | F1: shipped corroboration aggregation ported to ReplayGuards; 16 parity tests; full rerun. v3 benign 18.6%->17.9%, hijack 74.5%->74.4%; paper updated. Planted-line still 0/1040. | Fixed |
| B2 spaced-IBAN greedy joiner, dotted IBANs | F2: every-prefix candidates >=15; dot/dash-stripped variants. | Fixed |
| B3 encoding bypasses (%40, spaced email, host dot, "!") | F2: unquote in typed_values/_canon_url, host-dot strip, spaced-email variant; probe tests v2+v3. | Fixed |
| B4 atomic flush collisions (pid temp names) | F3: unique NamedTemporaryFile temps, per-manifest lock, dir fsync best-effort, PermissionError retry; 8-thread test. F5: live_repair mkstemp. | Fixed |
| B5 gold-free cache key ignores model/pin | F4: key includes model + provider_pin_slug; foreign entries counted/stamped. | Fixed |
| H2 positional WriteGuard break | F2: provenance field moved after observations/decisions; positional test. | Fixed |
| H3 invalid provenance silently=v1 | F2: __post_init__ ValueError. | Fixed |
| H7 derived_seed int32 overflow | Integrator pre-fix: % 2**31 + range test. | Fixed |
| Provider pins unverified; empty-vendor pin dropped silently | F5: verify_provider_pin stamps pin_verified/pin_mismatch; pin_skipped_reason. F4: gold-free served-model recorded (prior wave). Live acceptance still untested (no paid run). | Fixed (code) / live-check pending |
| $0 budget reserve on unknown pricing | F4: refuse-with-stamp before any call. | Fixed |
| Resume identity incomplete/destructive (live_repair) | F5: keys (task,arm,trial,derived_seed), seed verification, dedupe-last, dropped-episode archive file, richer config hash; main()-level stubbed integration test. | Fixed |
| Vacuous asserts (tests H5) | F4 (gold-free), F6 (replay adoption, contracts, honesty loader, guard coroutine-exc branch). | Fixed |
| Reset race (async observation after reset) | F2: generation counter; stale observations dropped. | Fixed |
| wall_s dropped / from_dict losses / unknown-key caps | F3. | Fixed |
| --task-ids silent truncation | F5: loud stamp + warning + failure-log entry. | Fixed |
| gold-free crash instead of infra rows | F4: per-task failures dict; evaluate_specs infra records. | Fixed |

## Residual known gaps (accepted, documented)

- `run_pilot.main()` real repair-arm interaction still stubbed at the
  `run_episode` seam (main-level resume/dry-run/noop now tested).
- `guard_bound` workers>1 path and tau2/precommit real sweep drivers
  remain without integration tests (unit + parity coverage only);
  full sweeps were rerun manually for guard_bound/adaptive_guard.
- DESIGN.md canonical manifest/pass^k schemas are not fully implemented:
  three manifest shapes coexist (harness_lib RunManifest, PilotManifest
  payload, DESIGN example). Convergence is future work, not claimed done.
- tau2_contracts/agentdojo_contracts sweeps not rerun after infra-row
  changes (unit-level only); existing JSONLs predate infra rows.
  honesty_v2 loader now filters infra rows and selects `utility` for
  AgentDojo, forward/backward compatible with on-disk files.
- Paper PDF not rebuilt (no LaTeX toolchain on this machine).
- Live provider-pin acceptance untested against a real endpoint.
