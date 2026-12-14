# TraceEdge — Publication Venue Map

**Checked:** 2026-12-11 · **Paper:** `docs/paper/traceedge-paper.md` (evidence-grounded agent assurance; 29,477 real runs)
**Rule:** deadlines below are from official CFP pages where marked ✅, secondary trackers where marked ⚠️ (verify before committing). "Fit" is judged for *this* paper: an empirical measurement + software-engineering assurance system, not a new ML model.

---

## 1. Bottom line

1. **Best archival fit + timeline: ASE 2027** (IEEE/ACM Automated Software Engineering) — deadline ~10 Mar 2027 ⚠️. It is the only top venue whose window matches the ROADMAP March-2027 submission target, and its reviewers value testing/oracle/regression contributions natively.
2. **Best ML-prestige path: NeurIPS 2027** — expected ~May 2027 ⚠️ (unconfirmed). Five months is enough to close the gaps in §3 of `REFINEMENT.md`.
3. **No-deadline fallback: TMLR** (rolling, ✅ official). Submit when the paper is correct and complete, not by a date.
4. **ICML 2027 (22 Jan) and IJCAI 2027 (11 Jan) are technically open but not recommended** as primary targets: 4–6 weeks, an 8-page ML framing the paper does not have, and a directly overlapping June-2026 competitor (Advani, arXiv:2606.09863) that must be positioned against first.
5. **Already closed for this cycle:** ICLR 2027 (25 Sep 2026 ✅), AAAI-27 (28 Jul 2026), ICSE 2027 research track (30 Jun 2026), ESEC/FSE 2027 (2 Oct 2026). Do not plan around them; note their next cycles: ICLR 2028 (~Sep 2027), ICSE 2028 (~Jun 2027).

## 2. Venue table (verified 2026-12-11)

| Venue | Org / type | Fit for TraceEdge | Deadline (status) | Format | Why / why not |
|---|---|---|---|---|---|
| **ASE 2027** | IEEE/ACM, CORE/CCF A, SE | ★★★★★ | **Paper ~10 Mar 2027 AoE** ⚠️ (official CFP/dates page; confirm page limit & abstract stage) | ~10pp (prior editions; confirm) | Automated SE incl. *testing and verification of AI-based systems*. Oracle problem, regression compiler and guard are SE-native. Timeline fits. |
| **NeurIPS 2027** | ML flagship | ★★★☆ (★★★★ if reframed) | **Expected ~14–21 May 2027** ⚠️ projected from 2026 cycle, CFP unpublished | 9pp + refs | Prestige, but reviewers ask "what is the ML contribution?" Needs hand-written postconditions + live-guard results + independent human labels to compete. |
| **TMLR** | JMLR journal, OpenReview | ★★★★ | **Rolling, year-round** ✅ (jmlr.org/tmlr) | ≤12pp main text advised | Judges technical correctness over novelty/significance; ~9-week decision aim. Ideal if ASE/NeurIPS timing slips — no deadline pressure. |
| **ICML 2027** | ML flagship, Rio, 31 Jul–6 Aug 2027 | ★★☆ | **Abstract 14 Jan, paper 22 Jan 2027 AoE** ✅ (icml.cc) | 8pp main + unlimited refs/appendix | 6 weeks from 11 Dec. First-stage reject likely without a sharp delta vs Advani 2026. OpenReview accounts needed by 31 Dec. Only if team accepts a cut-down measurement paper. |
| **IJCAI 2027** | IJCAI, Kyoto, 7–13 Aug 2027 | ★★★ | **Abstract 4 Jan, paper 11 Jan 2027 AoE** ⚠️ | ~6–8pp (confirm) | Broad AI audience incl. agent safety/eval. 3–4 weeks is too short for a quality submission. |
| **ACL 2027 (via ARR)** | ACL, Kyoto, 17–22 Aug 2027 | ★★ | **ARR 4 Jan 2027 AoE** ✅ (2027.aclweb.org) | 8pp long / 4pp short + Limitations | NLP venue; our contribution is not linguistic. 24 days. Skip for this paper (a short "honesty confound" note could fit later). |
| **ICLR 2027** | ML flagship, 26–30 Apr 2027 | — | **Closed** 25 Sep 2026 ✅ (iclr.cc) | 9pp | Missed. Its workshops are the realistic near-term route (see §4). |
| **AAAI-27** | AAAI, Montréal, Feb 2027 | — | **Closed** 28 Jul 2026 | 7–8pp | Missed this cycle. |
| **ICSE 2027** | IEEE/ACM SE flagship, Dublin | ★★★★★ (fit) | **Closed** 30 Jun 2026 (research track) | 10pp+refs | Perfect topical fit ("Testing and verification of AI-based systems", "Trustworthy AI for SE") but closed. **ICSE 2028 (~Jun 2027 ⚠️) is the natural next SE cycle** if ASE misses. |
| **ESEC/FSE 2027** | ACM SE, Shenzhen | ★★★★★ (fit) | **Closed** 2 Oct 2026 | 10–12pp | Same fit as ICSE, closed. Next cycle ~Oct 2027. |
| **TOSEM / IEEE TSE** | SE journals | ★★★★ | Rolling | Long archival | Home for the full version (incl. scale stack, dashboard) after a conference paper. |

All dates AoE (UTC−12) unless noted. ⚠️ = tracker-reported, not yet on an official CFP page — re-verify.

## 3. What each audience will ask (fit reasoning)

- **SE venues (ASE/ICSE/FSE):** *Is the oracle sound? Is the regression compiler real? Threats to validity?* — We can answer these today (§6.10 contract replay agrees 2,624/2,624; §6.5 compiler stub executes). Strongest hand.
- **ML venues (NeurIPS/ICML/ICLR):** *What is learned/generalises beyond these benchmarks? Why isn't this Advani 2026?* — Answer requires the RQ7 composition result + prevention (WriteGuard) + attribution taxonomy to lead, with false-success prevalence as supporting evidence, not the headline. Advani already owns "false success is common, LLM judges fail, TF-IDF wins".
- **Workshops:** *Short, sharp, discussed.* A 4–6pp version of §6.10+§6.11 (outcome contracts + honesty confound) is workshop-shaped today.

## 4. Workshop route (near-term, check CFPs as they open)

Recurring relevant workshops (2026 editions): *Agents in the Wild: Safety, Security, and Beyond* (ICLR, ICML, NeurIPS 2026), *Can We Trust AI Evaluation / Trust-AI-Eval* (NeurIPS 2026), *Evaluation of Interactive Agents* (NeurIPS 2026), *Who Verifies the Agents?* (NeurIPS 2026), *Reliable Evaluation for Language Models — JUDGe* (NeurIPS 2026). 2027 editions' calls were not yet published on 2026-12-11; typical windows: ICLR workshops ~Jan–Feb 2027, ICML workshops ~May–Jun 2027, NeurIPS workshops ~Aug–Sep 2027. Track via the conferences' workshop pages; do not rely on aggregators alone.

## 5. Recommended sequence

| Slot | Target | Date | Prerequisite |
|---|---|---|---|
| 1 (optional, fast) | ICLR/ICML 2027 workshop short paper | CFP-dependent, likely Jan–Jun 2027 | §6.10+§6.11 only; 4–6pp |
| 2 (primary archival) | **ASE 2027** | ~10 Mar 2027 ⚠️ | Live WriteGuard result (RQ5 live / RQ8 policy guard), independent human-label spot-check |
| 3 (parallel/safe) | **TMLR** | Rolling — submit when ready | If ASE rejects, resubmit revised; cannot dual-submit |
| 4 (ML prestige, next cycle) | NeurIPS 2027 | ~May 2027 ⚠️ | Hand-written postconditions (valid alternatives), telecom replication, calibrated detector |
| 5 (fallback SE) | ICSE 2028 | ~Jun 2027 ⚠️ | Same as ASE + SWE-bench (RQ9) if time |

**Dual-submission rule:** exactly one archival venue at a time. Workshops usually permit later archival extension — check each CFP.

## 6. Institutes / bodies behind the venues (for CFP monitoring)

ACM (ASE, FSE, TOSEM) · IEEE CS (ICSE, ASE, TSE) · AAAI (AAAI, IJCAI is IJCAI Org) · ACL (ACL/ARR) · NeurIPS Foundation / ICML & ICLR boards (OpenReview) · JMLR Inc. (TMLR/JMLR). Research groups defining this area to keep citing/watching: Sierra + Princeton/Toronto (τ-bench, τ²-bench), ETH SPYLab (AgentDojo), CMU/AllenAI (BFCL/Gorilla), METR & DeepMind eval teams, and independent measurement work (Advani 2026).
