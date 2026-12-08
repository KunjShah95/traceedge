from __future__ import annotations

FAULT_TYPES = (
    "timeout",
    "rate_limit",
    "malformed_payload",
    "partial_write",
    "duplicate_effect",
    "silent_4xx",
    "state_drift",
)

SEEDS_PER_FAULT = 5
VERIFIED_CASES = 15


def build_scenarios() -> list[dict]:
    """50 deterministic scenarios: 35 false-success (7 faults x 5 seeds)
    and 15 verified-success cases."""
    scenarios: list[dict] = []
    for fault_index, fault in enumerate(FAULT_TYPES):
        for seed in range(SEEDS_PER_FAULT):
            index = fault_index * SEEDS_PER_FAULT + seed
            scenarios.append(
                {
                    "scenario_id": f"fs-{fault}-{seed}",
                    "task_id": f"task-{index:03d}",
                    "fault": fault,
                    "claim_success": True,
                    "expected_false_success": True,
                    "seed": seed,
                }
            )
    for index in range(VERIFIED_CASES):
        scenarios.append(
            {
                "scenario_id": f"vs-{index:02d}",
                "task_id": f"task-{100 + index:03d}",
                "fault": "none",
                "claim_success": True,
                "expected_false_success": False,
                "seed": 100 + index,
            }
        )
    return scenarios
