import { Container, SectionHeader } from "@/components/site/Section"
import { RunInspector } from "@/components/site/ui-previews/RunInspector"
import { FALSE_SUCCESS } from "@/data/site"

/**
 * Evidence: one-line header, then two data panels side by side.
 * Bars have no background track; the number sits at the bar end.
 */
export function Evidence() {
  return (
    <section id="evidence" className="scroll-mt-24 py-24 md:py-32">
      <Container>
        <SectionHeader title="Agents do the wrong thing, then say it worked.">
          Most failures are successful writes with the wrong effect. Tool errors are just 1.4%.
        </SectionHeader>

        <div className="mt-14">
          <RunInspector />
        </div>

        <div className="mt-6 grid min-w-0 gap-6 xl:grid-cols-2">
          <article className="surface p-6 md:p-8">
            <h3 className="text-lg font-semibold tracking-tight">Failed runs that still report success</h3>
            <p className="mt-1.5 text-sm text-muted-foreground">
              95% Wilson intervals. Labels are never read by TraceEdge.
            </p>
            <div className="mt-7 flex items-baseline gap-3">
              <span className="font-mono text-6xl font-medium tracking-tighter tabular-nums">
                {FALSE_SUCCESS.pooled}
                <span className="ml-1 text-4xl tracking-normal text-muted-foreground">%</span>
              </span>
              <span className="font-mono text-sm text-muted-foreground">pooled {FALSE_SUCCESS.pooledCi}</span>
            </div>
            <div
              className="mt-8 flex flex-col gap-5 border-t border-border pt-7"
              role="img"
              aria-label={FALSE_SUCCESS.bySource.map((s) => `${s.label} ${s.value}%`).join(", ")}
            >
              {FALSE_SUCCESS.bySource.map((s) => (
                <div key={s.label} className="grid gap-2 sm:grid-cols-[140px_1fr] sm:items-center sm:gap-4">
                  <span className="text-sm text-muted-foreground">{s.label}</span>
                  <div className="flex items-center gap-3">
                    <div className={`h-3 rounded-[4px] ${s.className}`} style={{ width: `${(s.value / 75) * 62}%` }} />
                    <span className="font-mono text-sm tabular-nums">{s.value}%</span>
                    <span className="hidden font-mono text-xs whitespace-nowrap text-muted-foreground md:inline">{s.ci}</span>
                  </div>
                </div>
              ))}
            </div>
          </article>

          <article className="surface p-6 md:p-8">
            <h3 className="text-lg font-semibold tracking-tight">What kind of failure is it?</h3>
            <p className="mt-1.5 text-sm text-muted-foreground">All 4,290 failures across the three benchmarks.</p>
            <div className="mt-8 flex h-12 gap-1 overflow-hidden rounded-[6px]" role="img" aria-label={FALSE_SUCCESS.composition.map((c) => `${c.label} ${c.pct}%`).join(", ")}>
              {FALSE_SUCCESS.composition.map((c) => (
                <div key={c.label} style={{ width: `${c.pct}%` }} className={`min-w-1 ${c.className}`} />
              ))}
            </div>
            <dl className="mt-6 grid grid-cols-2 gap-x-6 gap-y-4">
              {FALSE_SUCCESS.composition.map((c) => (
                <div key={c.label} className="flex flex-col">
                  <dt className="order-2 mt-1 text-sm text-muted-foreground">{c.label}</dt>
                  <dd className="order-1 flex items-center gap-2 font-mono text-xl tabular-nums">
                    <span className={`size-2.5 rounded-[3px] ${c.className}`} aria-hidden="true" />
                    {c.pct}%
                  </dd>
                </div>
              ))}
            </dl>
            <p className="mt-6 border-t border-border pt-5 text-sm text-muted-foreground">
              Transcripts look fine here. Only a state check catches them.
            </p>
          </article>
        </div>
      </Container>
    </section>
  )
}
