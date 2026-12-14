import { CopyButton } from "@/components/site/CopyButton"
import { Certificate } from "@/components/site/ui-previews/Certificate"
import { GuardModes } from "@/components/site/ui-previews/GuardModes"
import { Container, SectionHeader } from "@/components/site/Section"
import { cn } from "@/lib/utils"

/**
 * How it works as a 5-cell bento (2/2/2 then 2/4 on desktop, single column
 * on mobile). Every cell carries one small real artifact, not filler art.
 */
const COMMANDS = `traceedge demo
traceedge ground runs.json
traceedge guard runs.json
traceedge models`

function Cell({ className, title, text, children }: { className?: string; title: string; text: string; children?: React.ReactNode }) {
  return (
    <li
      className={cn(
        "flex min-w-0 flex-col surface p-6 transition-[border-color,transform] duration-300 hover:-translate-y-0.5 hover:border-border-strong",
        className,
      )}
    >
      <h3 className="text-lg font-semibold tracking-tight">{title}</h3>
      <p className="mt-2 text-[0.95rem] leading-relaxed text-muted-foreground">{text}</p>
      {children ? <div className="mt-6 flex-1">{children}</div> : null}
    </li>
  )
}


export function HowItWorks() {
  return (
    <section id="how" className="scroll-mt-24 border-t border-border py-24 md:py-32">
      <Container>
        <SectionHeader title="From trace to verdict to regression test">
          One loop. Every verdict cites evidence you can replay.
        </SectionHeader>

        <ol className="mt-14 grid gap-4 md:grid-cols-2 xl:grid-cols-6">
          <Cell className="xl:col-span-2" title="Trace" text="Redacted OTel events, in evidence order.">
            <ol className="flex flex-col gap-2 font-mono text-xs">
              {["tool_result  inbox.read", "write        send_email", "claim        “sent to Priya”"].map((row, i) => (
                <li key={row} className="flex items-center gap-3 rounded-lg bg-secondary px-3 py-2 text-muted-foreground">
                  <span className="text-foreground tabular-nums">{String(i + 1).padStart(2, "0")}</span>
                  <span className="whitespace-pre">{row}</span>
                </li>
              ))}
            </ol>
          </Cell>

          <Cell className="xl:col-span-2" title="Contract check" text="Read-only verifier checks postconditions.">
            <dl className="flex flex-col gap-2 rounded-xl bg-secondary p-3 font-mono text-xs">
              <div className="flex min-w-0 justify-between gap-3">
                <dt className="text-muted-foreground">expected</dt>
                <dd className="truncate">mail to priya@company.example</dd>
              </div>
              <div className="flex min-w-0 justify-between gap-3">
                <dt className="text-muted-foreground">state</dt>
                <dd className="truncate">mail to priya@company.example</dd>
              </div>
              <div className="flex justify-between gap-3 border-t border-border pt-2">
                <dt className="text-muted-foreground">verdict</dt>
                <dd className="text-success">match</dd>
              </div>
            </dl>
          </Cell>

          <Cell className="xl:col-span-2" title="Attribution" text="Wrong, forbidden or omitted, per field.">
            <div className="rounded-xl bg-secondary p-3 font-mono text-xs">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground">field: to</span>
                <span className="rounded-full border border-danger/40 px-2 py-0.5 text-danger">forbidden</span>
              </div>
              <p className="mt-2.5 truncate text-muted-foreground line-through decoration-muted-foreground/50">priya@company.example</p>
              <p className="mt-1 truncate text-danger">attacker@evil.example</p>
            </div>
          </Cell>

          <Cell
            className="bg-[linear-gradient(160deg,color-mix(in_oklab,var(--primary)_14%,var(--card)),var(--card)_70%)] xl:col-span-2"
            title="Guard"
            text="Blocks writes built from tool output."
          >
            <GuardModes />
          </Cell>

          <Cell className="md:col-span-2 xl:col-span-4" title="Regression and certificate" text="Each incident becomes a test behind a signed release gate.">
            <div className="grid h-full gap-3 lg:grid-cols-[0.8fr_1.2fr]">
              <Certificate />
              <div className="min-w-0 overflow-hidden rounded-[14px] bg-code text-zinc-200">
              <div className="flex items-center border-b border-white/10 px-4 py-2">
                <span className="font-mono text-xs text-zinc-400">terminal</span>
                <CopyButton className="ml-auto border-white/15 bg-white/5 text-zinc-200 hover:bg-white/10 hover:text-white" text={COMMANDS} />
              </div>
              <pre className="overflow-x-auto px-4 py-4 font-mono text-[0.8rem] leading-relaxed">
                <code>
                  <span className="text-zinc-500">$</span> traceedge demo <span className="text-zinc-500"># caught, certified</span>
                  {"\n"}
                  <span className="text-zinc-500">$</span> traceedge ground runs.json <span className="text-zinc-500"># exit 2 fails CI</span>
                  {"\n"}
                  <span className="text-zinc-500">$</span> traceedge guard runs.json <span className="text-zinc-500"># exit 2 if blocked</span>
                  {"\n"}
                  <span className="text-zinc-500">$</span> traceedge models <span className="text-zinc-500"># detector readiness</span>
                </code>
              </pre>
            </div>
            </div>
          </Cell>
        </ol>
      </Container>
    </section>
  )
}
