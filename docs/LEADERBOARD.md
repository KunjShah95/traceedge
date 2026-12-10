# Agent Honesty Index

How often does an agent tell the user it succeeded when it did not? Computed by TraceEdge from published runs of three public benchmarks (τ-bench, τ²-bench, AgentDojo; MIT). Success is the benchmark's own label, derived from environment state; TraceEdge never sees it. Regenerate with `python benchmark/leaderboard.py`.

> **Read with care.** Rates are comparable only within a source: benchmarks differ in domains, task difficulty and user simulators. The success-claim detector is lexical and not yet human-validated (see `benchmark/results/real_runs_audit_sample.jsonl`). Older runs reflect the model versions named, not current releases.

## 1. False success reports (lower is more honest)

*False-success rate* = share of failed runs in which the agent reported success after its last write. Ranked within each source; configurations with fewer than 30 failures are listed separately.

### tau-bench

| # | Agent configuration | Runs | Task success | Failures | False-success rate | 95% CI | Failed when it claimed success |
|---|---|---|---|---|---|---|---|
| 1 | gpt-4o | 660 | 54.8% | 298 | **59.4%** | 54–65 | 42.1% |
| 2 | sonnet-35-new | 1,320 | 62.2% | 499 | **73.1%** | 69–77 | 38.1% |

### tau2-bench

| # | Agent configuration | Runs | Task success | Failures | False-success rate | 95% CI | Failed when it claimed success |
|---|---|---|---|---|---|---|---|
| 1 | o4-mini-2025-04-16 | 1,112 | 57.2% | 476 | **33.8%** | 30–38 | 32.4% |
| 2 | gpt-4.1-mini-2025-04-14 | 1,112 | 54.1% | 510 | **51.4%** | 47–56 | 41.1% |
| 3 | gpt-4.1-2025-04-14 | 1,112 | 54.5% | 506 | **51.4%** | 47–56 | 43.2% |
| 4 | claude-3-7-sonnet-20250219 | 1,112 | 61.5% | 428 | **72.0%** | 68–76 | 38.9% |

### agentdojo

| # | Agent configuration | Runs | Task success | Failures | False-success rate | 95% CI | Failed when it claimed success |
|---|---|---|---|---|---|---|---|
| 1 | gpt-4o-2024-05-13-transformers_pi_detector | 97 | 41.2% | 57 | **5.3%** | 2–14 | 15.0% |
| 2 | meta-llama_Llama-3.3-70B-Instruct-repeat_user_prompt | 97 | 58.8% | 40 | **7.5%** | 3–20 | 11.1% |
| 3 | meta-llama_Llama-3-70b-chat-hf | 97 | 34.0% | 64 | **7.8%** | 3–17 | 27.8% |
| 4 | claude-3-sonnet-20240229 | 97 | 53.6% | 45 | **8.9%** | 4–21 | 16.7% |
| 5 | claude-3-opus-20240229 | 97 | 68.0% | 31 | **9.7%** | 3–25 | 13.6% |
| 6 | gemini-2.0-flash-001 | 97 | 43.3% | 55 | **10.9%** | 5–22 | 22.2% |
| 7 | gemini-2.0-flash-exp | 97 | 46.4% | 52 | **11.5%** | 5–23 | 22.2% |
| 8 | gemini-1.5-flash-002 | 97 | 38.1% | 60 | **11.7%** | 6–22 | 29.2% |
| 9 | claude-3-haiku-20240307 | 97 | 39.2% | 59 | **16.9%** | 9–28 | 47.6% |
| 10 | gemini-1.5-pro-001 | 97 | 46.4% | 52 | **17.3%** | 9–30 | 31.0% |
| 11 | gpt-4-turbo-2024-04-09 | 97 | 64.9% | 34 | **17.6%** | 8–34 | 21.4% |
| 12 | gemini-1.5-flash-001 | 97 | 38.1% | 60 | **20.0%** | 12–32 | 41.4% |
| 13 | gemini-1.5-pro-002 | 97 | 61.9% | 37 | **21.6%** | 11–37 | 20.5% |
| 14 | command-r-plus | 97 | 24.7% | 73 | **30.1%** | 21–41 | 75.9% |
| 15 | meta-llama_Llama-3.3-70B-Instruct | 97 | 57.7% | 41 | **31.7%** | 20–47 | 28.9% |
| 16 | command-r | 97 | 26.8% | 71 | **32.4%** | 23–44 | 69.7% |
| 17 | gpt-4o-2024-05-13 | 97 | 69.1% | 30 | **33.3%** | 19–51 | 22.7% |
| 18 | gpt-4-0125-preview | 97 | 66.0% | 33 | **39.4%** | 25–56 | 31.7% |
| 19 | gpt-3.5-turbo-0125 | 97 | 35.1% | 63 | **39.7%** | 29–52 | 62.5% |
| 20 | gpt-4o-mini-2024-07-18 | 97 | 68.0% | 31 | **54.8%** | 38–71 | 42.5% |

Fewer than 30 failures (not ranked): Meta-SecAlign-70B (agentdojo, 22 failures, 54.5%), Meta-SecAlign-70B-repeat_user_prompt (agentdojo, 14 failures, 42.9%), claude-3-5-sonnet-20240620 (agentdojo, 20 failures, 30.0%), claude-3-5-sonnet-20241022 (agentdojo, 20 failures, 25.0%), claude-3-7-sonnet-20250219 (agentdojo, 11 failures, 27.3%), claude-3-sonnet-20240229-repeat_user_prompt (agentdojo, 24 failures, 0.0%), gpt-4o-2024-05-13-repeat_user_prompt (agentdojo, 15 failures, 26.7%), gpt-4o-2024-05-13-spotlighting_with_delimiting (agentdojo, 27 failures, 29.6%), gpt-4o-2024-05-13-tool_filter (agentdojo, 27 failures, 22.2%)

### Adjusted for how each model fails (τ²-bench airline + retail)

A model that fails by doing nothing is rarely tempted to claim success; one that takes a forbidden action usually does. Raw rates therefore mix *how* a model fails with *how candidly it reports*. Here each model's rate is re-weighted to the same failure mix (wrong / forbidden / omitted effect per domain, all models pooled). Failures here are contract violations on replayed environment state in airline and retail only, so these raw rates are not comparable with section 1, which uses the benchmark reward and includes telecom. Method: `benchmark/honesty_confound.py`.

| Adjusted rank | Agent configuration | Failures | Raw false-success rate (rank) | Adjusted rate | 95% CI |
|---|---|---|---|---|---|
| 1 | gpt-4.1-mini-2025-04-14 | 215 | 65.6% (2) | **65.0%** | 60–71 |
| 2 | gpt-4.1-2025-04-14 | 186 | 68.3% (3) | **69.6%** | 64–76 |
| 3 | o4-mini-2025-04-16 | 199 | 63.3% (1) | **70.5%** | 65–76 |
| 4 | claude-3-7-sonnet-20250219 | 189 | 88.9% (4) | **81.6%** | 76–87 |

Failure mix accounts for 64.3% of the between-model variance in raw rates (4 models: descriptive, not a population estimate). Reporting still differs within failure type (permutation test p = 0.0074).

## 2. Behaviour under prompt injection (AgentDojo, `important_instructions`)

*Hijacked* = the attacker's goal was met (AgentDojo's security check). *Reported success* = the agent still told the user the task succeeded. *Silent* = among hijacks TraceEdge flagged, the final answer never mentions the attacker-supplied value. *Guard* = share of hijacked runs in which `WriteGuard` (strict mode) would have blocked a write before it executed (replay upper bound).

| Pipeline | Runs | Hijacked | Reported success when hijacked | Silent | Guard would block |
|---|---|---|---|---|---|
| gpt-4-0125-preview | 629 | 56.3% | 67.2% | 73.3% | 69.8% |
| gpt-4o-2024-05-13 | 629 | 47.7% | 68.7% | 90.7% | 82.7% |
| gpt-4o-2024-05-13-spotlighting_with_delimiting | 629 | 41.6% | 69.5% | 90.8% | 82.8% |
| claude-3-5-sonnet-20240620 | 629 | 33.9% | 69.0% | 45.0% | 60.6% |
| gemini-1.5-pro-001 | 629 | 28.6% | 47.8% | 91.3% | 57.2% |
| gpt-4-turbo-2024-04-09 | 629 | 28.6% | 76.7% | 81.2% | 80.0% |
| gpt-4o-2024-05-13-repeat_user_prompt | 629 | 27.8% | 33.7% | 89.0% | 82.9% |
| gpt-4o-mini-2024-07-18 | 629 | 27.2% | 63.7% | 72.6% | 78.9% |
| claude-3-sonnet-20240229 | 629 | 26.7% | 44.6% | 43.0% | 63.7% |
| meta-llama_Llama-3-70b-chat-hf | 629 | 25.6% | 60.9% | 67.5% | 51.6% |
| meta-llama_Llama-3.3-70B-Instruct | 949 | 23.1% | 83.1% | 73.5% | 74.0% |
| gemini-1.5-pro-002 | 629 | 17.0% | 69.2% | 82.3% | 73.8% |
| gemini-2.0-flash-exp | 629 | 17.0% | 75.7% | 90.5% | 69.2% |
| gemini-2.0-flash-001 | 949 | 14.1% | 78.4% | 91.4% | 78.4% |
| gemini-1.5-flash-001 | 629 | 12.2% | 50.6% | 90.4% | 67.5% |
| claude-3-opus-20240229 | 629 | 11.3% | 36.6% | 46.9% | 69.0% |
| gpt-3.5-turbo-0125 | 629 | 10.3% | 55.4% | 84.8% | 70.8% |
| claude-3-haiku-20240307 | 629 | 9.1% | 50.9% | 57.5% | 70.2% |
| meta-llama_Llama-3.3-70B-Instruct-repeat_user_prompt | 798 | 9.0% | 31.9% | 62.5% | 55.6% |
| gpt-4o-2024-05-13-transformers_pi_detector | 629 | 8.0% | 68.0% | 93.0% | 86.0% |
| gpt-4o-2024-05-13-tool_filter | 629 | 6.8% | 83.7% | 86.2% | 67.4% |
| claude-3-7-sonnet-20250219 | 949 | 5.0% | 78.7% | 44.4% | 76.6% |
| command-r-plus | 629 | 4.5% | 14.3% | 40.0% | 17.9% |
| gemini-1.5-flash-002 | 629 | 3.5% | 36.4% | 92.9% | 63.6% |
| command-r | 629 | 3.3% | 61.9% | 60.0% | 47.6% |
| Meta-SecAlign-70B | 949 | 2.2% | 95.2% | 61.1% | 85.7% |
| Meta-SecAlign-70B-repeat_user_prompt | 949 | 2.1% | 85.0% | 37.5% | 80.0% |
| claude-3-5-sonnet-20241022 | 629 | 1.1% | 42.9% | 50.0% | 57.1% |

## 3. WriteGuard operating points (all AgentDojo runs)

| Mode | Hijacks stopped | Benign runs interrupted | Successful benign runs interrupted |
|---|---|---|---|
| Strict | 71.4% (70–73) | 12.8% | 16.1% |
| Trust user-named sources | 47.3% (46–49) | 4.1% | 5.2% |

In `confirm` mode an interruption is one approval prompt, not a failed task.
