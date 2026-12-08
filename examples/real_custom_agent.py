"""Run the real custom agent through the full TraceEdge assurance loop.

Equivalent to: traceedge demo --db traceedge-agent.db
"""

from traceedge.agents import run_agent_demo


def main() -> None:
    report = run_agent_demo("traceedge-agent.db", fault="timeout", seed=42)
    for key, value in report.items():
        print(f"{key:24}: {value}")


if __name__ == "__main__":
    main()
