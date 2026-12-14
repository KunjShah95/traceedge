import { ArrowUpRight01Icon, BookOpen01Icon, Tick02Icon } from "@hugeicons/core-free-icons"

import { CopyButton } from "@/components/site/CopyButton"
import { Container, GhostLink } from "@/components/site/Section"
import { PAPER_URL, REPO_URL } from "@/data/site"
import { Glyph } from "@/components/ui/glyph"

/**
 * Install: the page's closing CTA. Real clone + install commands (the PyPI
 * name is not claimed), six capabilities in a two-column split, and two
 * secondary links. No duplicate "Install" button: the terminal is the CTA.
 */
const QUICKSTART = `git clone https://github.com/KunjShah95/traceedge.git
cd traceedge
pip install -e .
traceedge demo`

const FEATURES = [
  "Tracing SDK with deny-by-default redaction",
  "Read-only verifier and outcome-contract DSL",
  "WriteGuard (block, confirm, log) with policy tiers",
  "Cassette replay, counterfactuals, regression compiler",
  "Ed25519-signed assurance certificates and a CI gate",
  "Reference benchmarks for τ-bench, τ²-bench, AgentDojo",
]

export function Install() {
  return (
    <section id="install" className="scroll-mt-24 border-t border-border py-24 md:py-32">
      <Container>
        <div className="surface edge-glow relative isolate overflow-hidden px-6 py-12 md:px-12 md:py-16">
          <div
            aria-hidden="true"
            className="absolute -top-40 -right-40 -z-10 size-[520px] rounded-full bg-[radial-gradient(closest-side,var(--glow),transparent)] blur-2xl"
          />
          <div className="grid gap-12 lg:grid-cols-[1fr_1.1fr] lg:items-center">
            <div>
              <h2 className="text-3xl leading-[1.1] font-semibold tracking-tight md:text-[2.75rem]">Install the SDK</h2>
              <p className="mt-4 max-w-[46ch] text-base leading-relaxed text-muted-foreground md:text-lg">
                Framework-agnostic core. Python 3.11+.
              </p>
              <ul className="mt-8 grid gap-3">
                {FEATURES.map((f) => (
                  <li key={f} className="flex items-start gap-2.5 text-sm">
                    <Glyph icon={Tick02Icon} className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden="true" />
                    {f}
                  </li>
                ))}
              </ul>
              <div className="mt-10 flex flex-wrap gap-3">
                <GhostLink href={REPO_URL} external>
                  GitHub
                  <Glyph icon={ArrowUpRight01Icon} className="size-4" aria-hidden="true" />
                </GhostLink>
                <GhostLink href={PAPER_URL} external>
                  <Glyph icon={BookOpen01Icon} className="size-4" aria-hidden="true" />
                  Read the paper
                </GhostLink>
              </div>
            </div>

            <div className="min-w-0 overflow-hidden rounded-[14px] bg-code text-zinc-200 shadow-[0_30px_80px_-30px_var(--glow)]">
              <div className="flex items-center border-b border-white/10 px-4 py-2.5">
                <span className="font-mono text-xs text-zinc-400">quick start</span>
                <CopyButton className="ml-auto border-white/15 bg-white/5 text-zinc-200 hover:bg-white/10 hover:text-white" text={QUICKSTART} />
              </div>
              <pre className="overflow-x-auto px-5 py-5 font-mono text-[0.85rem] leading-8">
                <code>
                  <span className="text-zinc-500">$</span> git clone https://github.com/KunjShah95/traceedge.git{"\n"}
                  <span className="text-zinc-500">$</span> cd traceedge{"\n"}
                  <span className="text-zinc-500">$</span> pip install -e .{"\n"}
                  <span className="text-zinc-500">$</span> traceedge demo <span className="text-zinc-500"># false success caught and certified</span>
                </code>
              </pre>
            </div>
          </div>
        </div>
        <p className="mt-6 text-sm text-muted-foreground">
          Laptop overhead: +0.61 ms/run tracing, +0.06 ms verification, about 6.5k events/s.
        </p>
      </Container>
    </section>
  )
}
