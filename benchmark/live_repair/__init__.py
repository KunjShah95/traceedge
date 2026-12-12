"""Live verify-then-repair pilot on tau2-bench (airline).

Runs the tau2 agent normally (control), then -- in the repair arm --
evaluates a gold-derived TraceEdge contract against the live final
database state, sends ONE feedback message naming the failed
postconditions, lets the agent make ONE more repair round, and
re-scores with the tau2 reward (db_match).

Wave-2 hardening: ``harness.py`` carries the shared identity helpers
(derived per-episode seeds, sampling/config hashes, config-aware
resume partitioning, OpenRouter provider pinning, endpoint classes,
served-metadata harvesting, infra/budget code mapping); every episode
record is stamped ``code`` + ``oracle="gold-derived"`` and infra /
budget episodes are excluded from headline denominators via
``benchmark.harness_lib.denominator_eligible``.

See README.md in this directory for method, budget caps and results.
"""
