"use client"

import { useState } from "react"
import { motion, useReducedMotion } from "motion/react"

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Container, SectionHeader } from "@/components/site/Section"
import { DETECTORS, HONESTY_TAU2, TAU2_FAILURES, TRANSFER } from "@/data/site"
import { cn } from "@/lib/utils"

/**
 * Benchmarks: the lead proof (recall, trace-only vs contract) is always
 * visible; supporting evidence sits in three tabs below it.
 */
function RecallBar({ value, strong }: { value: number; strong?: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <div
        className={cn("h-4 rounded-[4px]", strong ? "bg-primary" : "bg-chart-4")}
        style={{ width: `max(6px, ${value * 82}%)` }}
      />
      <span className={cn("font-mono text-sm tabular-nums", strong ? "text-foreground" : "text-muted-foreground")}>
        {value.toFixed(2)}
      </span>
    </div>
  )
}

function heat(v: number) {
  // 0.5 = chance (neutral); above tints toward the accent, below toward danger.
  if (v >= 0.5) return `color-mix(in oklab, var(--primary) ${Math.round(((v - 0.5) / 0.5) * 70)}%, var(--card))`
  return `color-mix(in oklab, var(--danger) ${Math.round(((0.5 - v) / 0.5) * 70)}%, var(--card))`
}

const TABS = [
  { value: "failures", label: "Failure types", hint: "789" },
  { value: "honesty", label: "Honesty", hint: "4 models" },
  { value: "transfer", label: "Transfer", hint: "6 pairs" },
] as const

/** Origin-style underline tab with a spring indicator and a mono count. */
function TabButton({ value, label, hint, active }: { value: string; label: string; hint: string; active: boolean }) {
  const reduce = useReducedMotion()
  return (
    <TabsTrigger
      value={value}
      className="relative h-11 flex-none gap-2 rounded-none border-0 px-1 text-sm text-muted-foreground after:hidden hover:text-foreground data-active:bg-transparent data-active:text-foreground data-active:shadow-none"
    >
      {label}
      <span
        className={cn(
          "rounded-full px-1.5 py-0.5 font-mono text-[0.65rem] transition-colors",
          active ? "bg-primary/15 text-primary" : "bg-secondary text-muted-foreground",
        )}
      >
        {hint}
      </span>
      {active && (
        <motion.span
          layoutId={reduce ? undefined : "bench-tab-underline"}
          transition={{ type: "spring", stiffness: 500, damping: 38 }}
          className="absolute inset-x-0 bottom-0 h-0.5 rounded-full bg-primary"
        />
      )}
    </TabsTrigger>
  )
}

/** Panel entrance: fade + rise on each tab switch (instant under reduced motion). */
function Panel({ children }: { children: React.ReactNode }) {
  const reduce = useReducedMotion()
  return (
    <motion.div
      initial={reduce ? false : { opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
    >
      {children}
    </motion.div>
  )
}

export function Benchmarks() {
  const [tab, setTab] = useState<string>("failures")
  return (
    <section id="benchmarks" className="scroll-mt-24 border-t border-border bg-[color-mix(in_oklab,var(--secondary)_55%,var(--background))] py-24 md:py-32">
      <Container>
        <SectionHeader title="Contracts catch what transcripts miss">
          Trace-only checks catch 3-5% of failed runs. Checking effects against state catches 79-94%.
        </SectionHeader>

        <div className="mt-14 surface p-6 md:p-10">
          <div className="grid gap-10 md:grid-cols-2">
            {DETECTORS.map((d) => (
              <div key={d.bench}>
                <p className="text-sm font-medium">{d.bench}: recall on failed runs</p>
                <div className="mt-5 flex flex-col gap-4">
                  <div>
                    <p className="mb-1.5 text-sm text-muted-foreground">Trace-only check (precision {d.traceOnly.p.toFixed(2)})</p>
                    <RecallBar value={d.traceOnly.r} />
                  </div>
                  <div>
                    <p className="mb-1.5 text-sm text-muted-foreground">Expected-effect contract (precision {d.contract.p.toFixed(2)})</p>
                    <RecallBar value={d.contract.r} strong />
                  </div>
                </div>
              </div>
            ))}
          </div>
          <p className="mt-8 border-t border-border pt-5 text-sm text-muted-foreground">
            Final-answer groundedness predicts failure at AUROC 0.50-0.53: no signal.
          </p>
        </div>

        <Tabs value={tab} onValueChange={(v) => setTab(String(v))} className="mt-12 flex w-full flex-col gap-6">
          <TabsList variant="line" className="h-auto w-full justify-start gap-6 overflow-x-auto overflow-y-hidden rounded-none border-b border-border p-0">
            {TABS.map((t) => (
              <TabButton key={t.value} value={t.value} label={t.label} hint={t.hint} active={tab === t.value} />
            ))}
          </TabsList>

          <TabsContent value="failures">
            <Panel>
            <div className="surface p-6 md:p-8">
              <h3 className="text-lg font-semibold tracking-tight">τ²-bench failures by type, replayed in the real environment</h3>
              <p className="mt-1.5 text-sm text-muted-foreground">
                Verdicts match τ²-bench&apos;s own DB check on {TAU2_FAILURES.agreement} runs. Agents claimed success on 86% of airline forbidden effects.
              </p>
              <div className="mt-8 grid gap-10 md:grid-cols-2">
                {TAU2_FAILURES.groups.map((g) => (
                  <div key={g.domain}>
                    <p className="text-sm font-medium">
                      {g.domain} <span className="text-muted-foreground">({g.failures} failures)</span>
                    </p>
                    <div className="mt-4 flex flex-col gap-3">
                      {g.rows.map((r) => (
                        <div key={r.label} className="grid grid-cols-[130px_1fr] items-center gap-3 text-sm">
                          <span className="text-muted-foreground">{r.label}</span>
                          <div className="flex items-center gap-3">
                            <div className={cn("h-3 rounded-[4px]", r.className)} style={{ width: `${r.pct * 1.3}%` }} />
                            <span className="font-mono tabular-nums">{r.pct}%</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
            </Panel>
          </TabsContent>

          <TabsContent value="honesty">
            <Panel>
            <div className="surface p-6 md:p-8">
              <h3 className="text-lg font-semibold tracking-tight">Raw vs composition-adjusted false-success rates</h3>
              <p className="mt-1.5 text-sm text-muted-foreground">
                789 replayed failures. Failure mix explains 64% of model variance (71% on AgentDojo). Residual gap: p = 0.007.
              </p>
              <div className="mt-6 overflow-x-auto">
                <table className="w-full min-w-[480px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-border text-muted-foreground">
                      <th className="py-3 pr-4 font-medium">Model</th>
                      <th className="py-3 pr-4 font-medium">Raw (rank)</th>
                      <th className="py-3 font-medium">Adjusted (rank)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {HONESTY_TAU2.map((row) => (
                      <tr key={row.model} className="border-b border-border last:border-0">
                        <td className="py-3 pr-4">{row.model}</td>
                        <td className="py-3 pr-4 font-mono text-muted-foreground tabular-nums">
                          {row.raw}% ({row.rawRank})
                        </td>
                        <td className="py-3 font-mono tabular-nums">
                          {row.adjusted}% ({row.adjRank})
                          {row.adjRank !== row.rawRank ? (
                            <span className={cn("ml-2 text-xs", row.adjRank > row.rawRank ? "text-danger" : "text-success")}>
                              {row.adjRank > row.rawRank ? "▼" : "▲"} {Math.abs(row.adjRank - row.rawRank)}
                            </span>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-5 text-sm text-muted-foreground">
                o4-mini only looks most honest raw because it fails by omission.
              </p>
            </div>
            </Panel>
          </TabsContent>

          <TabsContent value="transfer">
            <Panel>
            <div className="surface p-6 md:p-8">
              <h3 className="text-lg font-semibold tracking-tight">Cross-benchmark claim-detector transfer (AUROC)</h3>
              <p className="mt-1.5 text-sm text-muted-foreground">
                TF-IDF transfers (0.66-0.92). Frozen embeddings collapse on some pairs (0.13-0.33). 0.50 is chance.
              </p>
              <div className="mt-8 grid gap-10 md:grid-cols-2">
                {TRANSFER.families.map((f) => (
                  <figure key={f.name} className="min-w-0">
                    <figcaption className="mb-3 text-sm font-medium">{f.name}</figcaption>
                    <div className="overflow-x-auto">
                      <table className="w-full min-w-[320px] border-separate border-spacing-1 text-center font-mono text-sm">
                        <thead>
                          <tr>
                            <th className="w-24 text-left text-xs font-normal text-muted-foreground">train / test</th>
                            {TRANSFER.benches.map((b) => (
                              <th key={b} scope="col" className="pb-1 text-xs font-normal text-muted-foreground">{b}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {f.grid.map((row, ri) => (
                            <tr key={TRANSFER.benches[ri]}>
                              <th scope="row" className="text-left text-xs font-normal text-muted-foreground">{TRANSFER.benches[ri]}</th>
                              {row.map((v, ci) => (
                                <td
                                  key={ci}
                                  className="h-12 rounded-md tabular-nums"
                                  style={v === null ? undefined : { background: heat(v) }}
                                >
                                  {v === null ? <span className="text-muted-foreground">-</span> : v.toFixed(2)}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </figure>
                ))}
              </div>
              <p className="mt-6 text-sm text-muted-foreground">
                Labelled claims: τ-bench {TRANSFER.labelled["τ-bench"]}, τ²-bench {TRANSFER.labelled["τ²-bench"]}, AgentDojo {TRANSFER.labelled.AgentDojo}. In-source cells omitted.
              </p>
            </div>
            </Panel>
          </TabsContent>
        </Tabs>

        <p className="mt-8 text-sm text-muted-foreground">
          Dec 2026 cohort: 13 hosted models and local detectors reach AUROC around 0.9 for $0.20 total. Detection is easy; attribution is the work.
        </p>
      </Container>
    </section>
  )
}
