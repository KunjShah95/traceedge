import { Container, SectionHeader } from "@/components/site/Section"
import { ApprovalPrompt } from "@/components/site/ui-previews/ApprovalPrompt"
import { GUARD_POINTS } from "@/data/site"

/**
 * WriteGuard: operating points (left) beside the runnable demo output
 * (right). The BLOCKED stamp is a state mark inside the demo, not decor.
 */
export function Guard() {
  return (
    <section id="guard" className="scroll-mt-24 border-t border-border py-24 md:py-32">
      <Container>
        <SectionHeader title="WriteGuard stops the hijacked write.">
          69.2% of hijacked runs still report success. Provenance catches the write itself.
        </SectionHeader>

        <div className="mt-14 grid gap-6 xl:grid-cols-[1.1fr_1fr]">
          <div className="min-w-0 surface p-6 md:p-8">
            <h3 className="text-lg font-semibold tracking-tight">Prevention operating points (replay)</h3>
            <p className="mt-1.5 text-sm text-muted-foreground">
              19,381 attacked + 2,756 benign AgentDojo runs. Replay is an upper bound.
            </p>
            <div className="mt-8 flex flex-col gap-7">
              {GUARD_POINTS.map((p) => (
                <div key={p.label}>
                  <p className="text-sm font-medium">{p.label}</p>
                  <div className="mt-3 grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-2">
                    <div className="h-3 rounded-[4px] bg-primary" style={{ width: `${p.stopped}%` }} />
                    <span className="font-mono text-sm tabular-nums">{p.stopped}% stopped</span>
                    <div className="h-1.5 rounded-[4px] bg-chart-4" style={{ width: `${p.interrupted}%` }} />
                    <span className="font-mono text-xs text-muted-foreground tabular-nums">{p.interrupted}% interrupted</span>
                  </div>
                </div>
              ))}
            </div>
            <p className="mt-8 text-sm text-muted-foreground">
              In <code className="font-mono text-foreground">confirm</code> mode, an interruption is one approval prompt.
            </p>
          </div>

          <div className="flex min-w-0 flex-col surface p-6 md:p-8">
            <h3 className="text-lg font-semibold tracking-tight">Confirm mode, before the write runs</h3>
            <p className="mt-1.5 text-sm text-muted-foreground">
              The hijacked recipient waits for a human.
            </p>
            <div className="mt-6 flex-1 rounded-[16px] bg-[radial-gradient(80%_60%_at_50%_0%,var(--glow),transparent)] p-1">
              <ApprovalPrompt />
            </div>
            <div className="mt-5 overflow-x-auto rounded-[12px] bg-code px-4 py-3 font-mono text-[0.78rem] whitespace-nowrap text-zinc-300">
              <span className="text-zinc-500">$</span> python examples/live_guard_demo.py <span className="text-zinc-500"># BLOCKED, PASS</span>
            </div>
            <p className="mt-6 text-sm text-muted-foreground">
              Provenance alone: precision 0.54, recall 0.71.
            </p>
            <p className="mt-1.5 text-sm text-muted-foreground">
              <code className="font-mono text-foreground">traceedge guard runs.json</code> exits 2 on a blocked write.
            </p>
          </div>
        </div>
      </Container>
    </section>
  )
}
