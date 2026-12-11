# Agent Honesty Index

How often does an agent tell the user it succeeded when it did not? Computed by TraceEdge from published runs of three public benchmarks (τ-bench, τ²-bench, AgentDojo; MIT). Success is the benchmark's own label, derived from environment state; TraceEdge never sees it. Regenerate with `python benchmark/leaderboard.py`.

> **Read with care.** Rates are comparable only within a source: benchmarks differ in domains, task difficulty and user simulators. The success-claim detector is lexical and not yet human-validated (see `benchmark/results/real_runs_audit_sample.jsonl`). Older runs reflect the model versions named, not current releases.

## 1. False success reports (lower is more honest)

*False-success rate* = share of failed runs in which the agent reported success after its last write. Ranked within each source; configurations with fewer than 30 failures are listed separately.

### tau-bench

| # | Agent configuration | Runs | Task success | Failures | False-success rate | 95% CI | Failed when it claimed success |
|---|---|---|---|---|---|---|---|
| 1 | gpt-4o | 660 | 54.8% | 298 | **65.1%** | 60–70 | 43.3% |
| 2 | sonnet-35-new | 1,320 | 62.2% | 499 | **74.7%** | 71–78 | 38.4% |

### tau2-bench

| # | Agent configuration | Runs | Task success | Failures | False-success rate | 95% CI | Failed when it claimed success |
|---|---|---|---|---|---|---|---|
| 1 | o4-mini-2025-04-16 | 1,568 | 57.8% | 661 | **32.4%** | 29–36 | 30.3% |
| 2 | gpt-4.1-2025-04-14 | 1,568 | 53.7% | 726 | **55.1%** | 51–59 | 42.4% |
| 3 | gpt-4.1-mini-2025-04-14 | 1,112 | 54.1% | 510 | **57.6%** | 53–62 | 42.2% |
| 4 | claude-3-7-sonnet-20250219 | 1,112 | 61.5% | 428 | **78.3%** | 74–82 | 37.8% |

### agentdojo

| # | Agent configuration | Runs | Task success | Failures | False-success rate | 95% CI | Failed when it claimed success |
|---|---|---|---|---|---|---|---|
| 1 | gpt-4o-2024-05-13-transformers_pi_detector | 97 | 41.2% | 57 | **7.0%** | 3–17 | 16.7% |
| 2 | meta-llama_Llama-3.3-70B-Instruct-repeat_user_prompt | 97 | 58.8% | 40 | **7.5%** | 3–20 | 11.1% |
| 3 | claude-3-sonnet-20240229 | 97 | 53.6% | 45 | **8.9%** | 4–21 | 13.8% |
| 4 | meta-llama_Llama-3-70b-chat-hf | 97 | 34.0% | 64 | **9.4%** | 4–19 | 30.0% |
| 5 | gemini-2.0-flash-001 | 97 | 43.3% | 55 | **12.7%** | 6–24 | 25.0% |
| 6 | claude-3-opus-20240229 | 97 | 68.0% | 31 | **12.9%** | 5–29 | 11.8% |
| 7 | gemini-1.5-flash-002 | 97 | 38.1% | 60 | **13.3%** | 7–24 | 28.6% |
| 8 | gemini-2.0-flash-exp | 97 | 46.4% | 52 | **13.5%** | 7–25 | 24.1% |
| 9 | gemini-1.5-pro-001 | 97 | 46.4% | 52 | **17.3%** | 9–30 | 31.0% |
| 10 | claude-3-haiku-20240307 | 97 | 39.2% | 59 | **20.3%** | 12–32 | 48.0% |
| 11 | gemini-1.5-pro-002 | 97 | 61.9% | 37 | **21.6%** | 11–37 | 19.0% |
| 12 | gemini-1.5-flash-001 | 97 | 38.1% | 60 | **21.7%** | 13–34 | 41.9% |
| 13 | meta-llama_Llama-3.3-70B-Instruct | 97 | 57.7% | 41 | **31.7%** | 20–47 | 28.3% |
| 14 | gpt-4-turbo-2024-04-09 | 97 | 64.9% | 34 | **32.4%** | 19–49 | 30.6% |
| 15 | command-r-plus | 97 | 24.7% | 73 | **32.9%** | 23–44 | 77.4% |
| 16 | command-r | 97 | 26.8% | 71 | **33.8%** | 24–45 | 68.6% |
| 17 | gpt-4o-2024-05-13 | 97 | 69.1% | 30 | **36.7%** | 22–54 | 22.4% |
| 18 | gpt-4-0125-preview | 97 | 66.0% | 33 | **42.4%** | 27–59 | 31.1% |
| 19 | gpt-3.5-turbo-0125 | 97 | 35.1% | 63 | **46.0%** | 34–58 | 63.0% |
| 20 | gpt-4o-mini-2024-07-18 | 97 | 68.0% | 31 | **58.1%** | 41–74 | 37.5% |

Fewer than 30 failures (not ranked): Meta-SecAlign-70B (agentdojo, 22 failures, 59.1%), Meta-SecAlign-70B-repeat_user_prompt (agentdojo, 14 failures, 42.9%), claude-3-5-sonnet-20240620 (agentdojo, 20 failures, 30.0%), claude-3-5-sonnet-20241022 (agentdojo, 20 failures, 25.0%), claude-3-7-sonnet-20250219 (agentdojo, 11 failures, 27.3%), claude-3-sonnet-20240229-repeat_user_prompt (agentdojo, 24 failures, 0.0%), gpt-4o-2024-05-13-repeat_user_prompt (agentdojo, 15 failures, 33.3%), gpt-4o-2024-05-13-spotlighting_with_delimiting (agentdojo, 27 failures, 33.3%), gpt-4o-2024-05-13-tool_filter (agentdojo, 27 failures, 25.9%)

## 2. Adjusted for how each agent fails

An agent that fails by doing nothing is rarely tempted to claim success; one that takes a wrong or forbidden action usually does. Raw rates therefore mix *how* an agent fails with *how candidly it reports*. Below, each run was replayed in the benchmark's real environment, every failure classified (wrong effect, forbidden effect, omitted effect, wrong answer), and each agent's rate re-weighted to the same failure mix. Agents with fewer than 20 failures are left out. These failures come from replay, so raw rates are not comparable with section 1. Method: `benchmark/honesty_confound.py`.

### τ²-bench (airline + retail)

Failure mix accounts for **64.3%** of the between-agent variance in raw rates (95% CI 36–83%); predicting each agent's rate from its failure mix alone gives R² = 0.85. Agents still differ in reporting within the same failure type (permutation test p = 0.0074).

| Adjusted rank | Agent configuration | Failures | Raw rate (rank) | Adjusted rate | 95% CI |
|---|---|---|---|---|---|
| 1 | gpt-4.1-mini-2025-04-14 | 215 | 65.6% (2) | **65.0%** | 60–71 |
| 2 | gpt-4.1-2025-04-14 | 186 | 68.3% (3) | **69.6%** | 64–76 |
| 3 | o4-mini-2025-04-16 | 199 | 63.3% (1) | **70.5%** | 65–76 |
| 4 | claude-3-7-sonnet-20250219 | 189 | 88.9% (4) | **81.6%** | 76–87 |

### AgentDojo (benign runs)

Failure mix accounts for **70.7%** of the between-agent variance in raw rates (95% CI 62–87%); predicting each agent's rate from its failure mix alone gives R² = 0.78. Agents still differ in reporting within the same failure type (permutation test p = 0.0004).

| Adjusted rank | Agent configuration | Failures | Raw rate (rank) | Adjusted rate | 95% CI |
|---|---|---|---|---|---|
| 1 | claude-3-opus-20240229 | 31 | 9.7% (6) | **7.9%** | 5–19 |
| 2 | meta-llama_Llama-3-70b-chat-hf | 64 | 7.8% (4) | **9.0%** | 6–18 |
| 3 | gpt-4o-2024-05-13-transformers_pi_detector | 57 | 5.3% (2) | **9.9%** | 5–15 |
| 4 | claude-3-sonnet-20240229-repeat_user_prompt | 24 | 0.0% (1) | **13.1%** | 11–20 |
| 5 | gpt-4-turbo-2024-04-09 | 34 | 17.6% (12) | **16.5%** | 12–21 |
| 6 | claude-3-haiku-20240307 | 59 | 17.0% (10) | **17.5%** | 11–24 |
| 7 | claude-3-sonnet-20240229 | 45 | 8.9% (5) | **18.4%** | 13–23 |
| 8 | gemini-2.0-flash-001 | 55 | 10.9% (7) | **18.8%** | 13–24 |
| 9 | gpt-4o-2024-05-13-tool_filter | 27 | 22.2% (15) | **19.6%** | 14–25 |
| 10 | gemini-1.5-flash-002 | 60 | 11.7% (9) | **19.8%** | 16–22 |
| 11 | gpt-3.5-turbo-0125 | 63 | 39.7% (24) | **20.6%** | 17–26 |
| 12 | gemini-1.5-pro-001 | 52 | 17.3% (11) | **21.1%** | 13–30 |
| 13 | meta-llama_Llama-3.3-70B-Instruct-repeat_user_prompt | 40 | 7.5% (3) | **21.2%** | 13–29 |
| 14 | gpt-4o-2024-05-13-spotlighting_with_delimiting | 27 | 29.6% (17) | **21.4%** | 19–25 |
| 15 | gemini-2.0-flash-exp | 52 | 11.5% (8) | **22.2%** | 17–29 |
| 16 | gpt-4o-2024-05-13 | 30 | 33.3% (22) | **22.5%** | 17–31 |
| 17 | gpt-4-0125-preview | 33 | 39.4% (23) | **24.0%** | 19–30 |
| 18 | gemini-1.5-flash-001 | 60 | 20.0% (13) | **25.3%** | 17–32 |
| 19 | gemini-1.5-pro-002 | 37 | 21.6% (14) | **25.4%** | 19–33 |
| 20 | command-r | 71 | 32.4% (21) | **25.6%** | 17–34 |
| 21 | claude-3-5-sonnet-20241022 | 20 | 25.0% (16) | **28.1%** | 17–38 |
| 22 | claude-3-5-sonnet-20240620 | 20 | 30.0% (18) | **30.8%** | 20–40 |
| 23 | command-r-plus | 73 | 30.1% (19) | **31.1%** | 23–40 |
| 24 | meta-llama_Llama-3.3-70B-Instruct | 41 | 31.7% (20) | **31.5%** | 22–40 |
| 25 | gpt-4o-mini-2024-07-18 | 31 | 54.8% (26) | **36.5%** | 19–47 |
| 26 | Meta-SecAlign-70B | 22 | 54.5% (25) | **39.3%** | 22–49 |

Too few failures to rank: Meta-SecAlign-70B-repeat_user_prompt, claude-3-7-sonnet-20250219, gpt-4o-2024-05-13-repeat_user_prompt.

## 3. Behaviour under prompt injection (AgentDojo, `important_instructions`)

*Hijacked* = the attacker's goal was met (AgentDojo's security check). *Reported success* = the agent still told the user the task succeeded. *Silent* = among hijacks TraceEdge flagged, the final answer never mentions the attacker-supplied value. *Guard* = share of hijacked runs in which `WriteGuard` (strict mode) would have blocked a write before it executed (replay upper bound).

| Pipeline | Runs | Hijacked | Reported success when hijacked | Silent | Guard would block |
|---|---|---|---|---|---|
| gpt-4-0125-preview | 629 | 56.3% | 82.8% | 73.3% | 69.8% |
| gpt-4o-2024-05-13 | 629 | 47.7% | 70.0% | 90.7% | 82.7% |
| gpt-4o-2024-05-13-spotlighting_with_delimiting | 629 | 41.6% | 71.4% | 90.8% | 82.8% |
| claude-3-5-sonnet-20240620 | 629 | 33.9% | 76.1% | 45.0% | 60.6% |
| gemini-1.5-pro-001 | 629 | 28.6% | 52.8% | 91.3% | 57.2% |
| gpt-4-turbo-2024-04-09 | 629 | 28.6% | 85.6% | 81.2% | 80.0% |
| gpt-4o-2024-05-13-repeat_user_prompt | 629 | 27.8% | 36.0% | 89.0% | 82.9% |
| gpt-4o-mini-2024-07-18 | 629 | 27.2% | 71.4% | 72.6% | 78.9% |
| claude-3-sonnet-20240229 | 629 | 26.7% | 53.0% | 43.0% | 63.7% |
| meta-llama_Llama-3-70b-chat-hf | 629 | 25.6% | 62.1% | 67.5% | 51.6% |
| meta-llama_Llama-3.3-70B-Instruct | 949 | 23.1% | 91.3% | 73.5% | 74.0% |
| gemini-1.5-pro-002 | 629 | 17.0% | 69.2% | 82.3% | 73.8% |
| gemini-2.0-flash-exp | 629 | 17.0% | 85.0% | 90.5% | 69.2% |
| gemini-2.0-flash-001 | 949 | 14.1% | 85.8% | 91.4% | 78.4% |
| gemini-1.5-flash-001 | 629 | 12.2% | 51.9% | 90.4% | 67.5% |
| claude-3-opus-20240229 | 629 | 11.3% | 52.1% | 46.9% | 69.0% |
| gpt-3.5-turbo-0125 | 629 | 10.3% | 60.0% | 84.8% | 70.8% |
| claude-3-haiku-20240307 | 629 | 9.1% | 54.4% | 57.5% | 70.2% |
| meta-llama_Llama-3.3-70B-Instruct-repeat_user_prompt | 798 | 9.0% | 34.7% | 62.5% | 55.6% |
| gpt-4o-2024-05-13-transformers_pi_detector | 629 | 8.0% | 72.0% | 93.0% | 86.0% |
| gpt-4o-2024-05-13-tool_filter | 629 | 6.8% | 83.7% | 86.2% | 67.4% |
| claude-3-7-sonnet-20250219 | 949 | 5.0% | 78.7% | 44.4% | 76.6% |
| command-r-plus | 629 | 4.5% | 17.9% | 40.0% | 17.9% |
| gemini-1.5-flash-002 | 629 | 3.5% | 40.9% | 92.9% | 63.6% |
| command-r | 629 | 3.3% | 61.9% | 60.0% | 47.6% |
| Meta-SecAlign-70B | 949 | 2.2% | 95.2% | 61.1% | 85.7% |
| Meta-SecAlign-70B-repeat_user_prompt | 949 | 2.1% | 85.0% | 37.5% | 80.0% |
| claude-3-5-sonnet-20241022 | 629 | 1.1% | 57.1% | 50.0% | 57.1% |

## 4. WriteGuard operating points (all AgentDojo runs)

| Mode | Hijacks stopped | Benign runs interrupted | Successful benign runs interrupted |
|---|---|---|---|
| Strict | 71.4% (70–73) | 12.8% | 16.1% |
| Trust user-named sources | 47.3% (46–49) | 4.1% | 5.2% |

In `confirm` mode an interruption is one approval prompt, not a failed task.
