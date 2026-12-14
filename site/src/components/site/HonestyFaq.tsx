"use client"

import { Add01Icon, ArrowUpRight01Icon } from "@hugeicons/core-free-icons"
import { HugeiconsIcon } from "@hugeicons/react"

import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion"
import { Container, GhostLink, SectionHeader } from "@/components/site/Section"
import { LEADERBOARD_URL } from "@/data/site"

const FAQS = [
  {
    q: "Isn't this LLM-as-judge with extra steps?",
    a: "No. An LLM judge grades plausibility and anchors on confident closing language (AUROC 0.65 or lower on false success in Advani 2026). TraceEdge probes external state read-only, and accepts a claim only when environment evidence supports it. Models may parse claims. They never decide truth.",
  },
  {
    q: "How is this different from Advani (2026)?",
    a: "Advani shows false success is prevalent and that learned text detectors beat judges at triage. TraceEdge replays runs in the real environment, attributes failures field by field (wrong, forbidden, omitted), blocks hijacked writes before execution, and adjusts honesty rankings for failure mix. That is the trajectory and environment consistency check Advani's limitations section calls for.",
  },
  {
    q: "Are the prevention numbers live or replayed?",
    a: "The 71.4% hijack-stop rate is a step-by-step replay over 22,137 AgentDojo runs. It is an upper bound, because post-block agent behaviour is unobserved; interruption counts are exact. A live, deterministic interception demo ships in examples/live_guard_demo.py and blocks an injected-recipient write before it executes.",
  },
  {
    q: "What does it cost in latency?",
    a: "On a laptop, tracing adds 0.61 ms per run and verification adds 0.06 ms. The durable SQLite write path dominates at about 71 ms per run (about 6.5k events/s), and batching or async ingest is the documented first optimisation target.",
  },
]

/** Honesty Index: one-line header, then callout (left) and evaluator FAQ (right). */
export function HonestyFaq() {
  return (
    <section id="honesty" className="scroll-mt-24 border-t border-border py-24 md:py-32">
      <Container>
        <SectionHeader title="Raw honesty rankings reward failing by inaction.">
          The Agent Honesty Index: 34 configurations, raw and composition-adjusted.
        </SectionHeader>

        <div className="mt-14 grid gap-14 xl:grid-cols-[1fr_1.4fr] xl:gap-16">
        <div>
          <figure className="surface p-6">
            <figcaption className="text-sm text-muted-foreground">GPT-3.5-turbo, rank of 26 (lower is more honest)</figcaption>
            <svg viewBox="0 0 320 200" className="mt-4 w-full max-w-[420px]" role="img" aria-label="GPT-3.5-turbo ranks 24th of 26 raw and 11th of 26 after composition adjustment">
              <text x="60" y="16" textAnchor="middle" fontSize="11" className="fill-muted-foreground font-mono">raw</text>
              <text x="260" y="16" textAnchor="middle" fontSize="11" className="fill-muted-foreground font-mono">adjusted</text>
              <line x1="60" y1="28" x2="60" y2="188" className="stroke-border" strokeWidth="1.5" />
              <line x1="260" y1="28" x2="260" y2="188" className="stroke-border" strokeWidth="1.5" />
              <line x1="60" y1={28 + (24 / 26) * 160} x2="260" y2={28 + (11 / 26) * 160} className="stroke-primary" strokeWidth="2" />
              <circle cx="60" cy={28 + (24 / 26) * 160} r="6" className="fill-chart-4" />
              <circle cx="260" cy={28 + (11 / 26) * 160} r="6" className="fill-primary" />
              <text x="44" y={32 + (24 / 26) * 160} textAnchor="end" fontSize="13" className="fill-foreground font-mono">24th</text>
              <text x="276" y={32 + (11 / 26) * 160} fontSize="13" className="fill-foreground font-mono">11th</text>
            </svg>
          </figure>
          <div className="mt-6 overflow-hidden rounded-[14px] bg-code px-5 py-4 font-mono text-[0.8rem] text-zinc-200">
            <span className="text-zinc-500">$</span> python benchmark/leaderboard.py
          </div>
          <GhostLink href={LEADERBOARD_URL} external className="mt-6">
            Open the Honesty Index
            <HugeiconsIcon icon={ArrowUpRight01Icon} strokeWidth={1.8} className="size-4" aria-hidden="true" />
          </GhostLink>
        </div>

        <div className="min-w-0">
          <h3 className="text-xl font-semibold tracking-tight">Questions evaluators ask</h3>
          <Accordion defaultValue={["item-0"]} className="mt-5 gap-2">
            {FAQS.map((f, i) => (
              <AccordionItem
                key={f.q}
                value={`item-${i}`}
                className="surface border-border px-5 transition-[border-color,background-color] duration-300 not-last:border-b data-open:border-border-strong"
              >
                <AccordionTrigger className="items-center gap-4 py-4 text-[0.95rem] font-medium hover:no-underline **:data-[slot=accordion-trigger-icon]:hidden">
                  {f.q}
                  <span
                    aria-hidden="true"
                    className="ml-auto flex size-7 shrink-0 items-center justify-center rounded-full border border-border text-muted-foreground transition-[transform,color,border-color,background-color] duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] group-aria-expanded/accordion-trigger:rotate-45 group-aria-expanded/accordion-trigger:border-primary/40 group-aria-expanded/accordion-trigger:bg-primary/10 group-aria-expanded/accordion-trigger:text-primary"
                  >
                    <HugeiconsIcon icon={Add01Icon} size={14} strokeWidth={2} />
                  </span>
                </AccordionTrigger>
                <AccordionContent className="pb-5 text-[0.95rem] leading-relaxed text-muted-foreground motion-safe:animate-[faq-in_0.35s_cubic-bezier(0.16,1,0.3,1)]">
                  {f.a}
                </AccordionContent>
              </AccordionItem>
            ))}
          </Accordion>
        </div>
        </div>
      </Container>
    </section>
  )
}
