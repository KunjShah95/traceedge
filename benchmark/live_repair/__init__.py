"""Live verify-then-repair pilot on tau2-bench (airline).

Runs the tau2 agent normally (control), then -- in the repair arm --
evaluates a gold-derived TraceEdge contract against the live final
database state, sends ONE feedback message naming the failed
postconditions, lets the agent make ONE more repair round, and
re-scores with the tau2 reward (db_match).

See README.md in this directory for method, budget caps and results.
"""
